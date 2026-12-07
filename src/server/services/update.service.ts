import { execFileSync, spawn } from 'node:child_process';
import { existsSync, writeFileSync, readFileSync, rmSync, mkdirSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

const SAFE_BRANCH_RE = /^[A-Za-z0-9._/-]+$/;
const RESTART_HELPER = '/usr/local/bin/tsa-update-restart';

function getStateDir(): string {
  return process.env.TSA_STATE_DIR ?? '/var/lib/tsa/state';
}

function getForceSentinel(): string {
  return join(getStateDir(), 'stale-restart-requested');
}

function resolveRepoDir(): string {
  if (process.env.REPO_DIR && existsSync(process.env.REPO_DIR)) {
    return process.env.REPO_DIR;
  }
  let dir = fileURLToPath(new URL('.', import.meta.url));
  for (let i = 0; i < 10; i++) {
    if (existsSync(join(dir, '.git'))) return dir;
    dir = join(dir, '..');
  }
  return '/opt/tsa';
}

const REPO_DIR = resolveRepoDir();

export interface UpdateStatus {
  localCommit: string;
  remoteCommit: string;
  branch: string;
  updateAvailable: boolean;
  maintenanceWindowActive: boolean;
  forceRequested: boolean;
  lastGoodCommit: string;
  watchdogActive: boolean;
}

function git(args: string[]): string {
  return execFileSync('git', args, {
    cwd: REPO_DIR,
    encoding: 'utf-8',
    timeout: 15_000,
  }).trim();
}

function isMaintenanceWindow(): boolean {
  const h = new Date().getHours();
  return h === 2; // 02:00 – 02:59 local time
}

export function getUpdateStatus(): UpdateStatus {
  let localCommit = 'unknown';
  let remoteCommit = 'unknown';
  let branch = 'main';
  let lastGoodCommit = '';

  try {
    branch = git(['rev-parse', '--abbrev-ref', 'HEAD']);
    if (branch === 'HEAD') branch = 'main';
    localCommit = git(['rev-parse', 'HEAD']);

    // Validate branch name to prevent shell injection via execFileSync args
    const safeBranch = SAFE_BRANCH_RE.test(branch) ? branch : 'main';
    const remoteOutput = git(['ls-remote', 'origin', `refs/heads/${safeBranch}`]);
    remoteCommit = remoteOutput.split('\n')[0]?.split('\t')[0] ?? 'unknown';
  } catch {
    // git not available or detached
  }

  try {
    lastGoodCommit = readFileSync(join(getStateDir(), 'last-good-commit'), 'utf-8').trim();
  } catch {
    // file may not exist yet
  }

  let watchdogActive = false;
  try {
    execFileSync('systemctl', ['is-active', '--quiet', 'tsa-watchdog.timer'], { stdio: 'ignore' });
    watchdogActive = true;
  } catch {
    // timer not installed
  }

  return {
    localCommit,
    remoteCommit,
    branch,
    updateAvailable: localCommit !== 'unknown' && remoteCommit !== 'unknown' && localCommit !== remoteCommit,
    maintenanceWindowActive: isMaintenanceWindow(),
    forceRequested: existsSync(getForceSentinel()),
    lastGoodCommit,
    watchdogActive,
  };
}

export function triggerUpdate(force: boolean = false): { ok: boolean; message: string } {
  try {
    const stateDir = getStateDir();
    if (!existsSync(stateDir)) {
      mkdirSync(stateDir, { recursive: true });
    }

    const payload = force ? `force ${Date.now()}` : `scheduled ${Date.now()}`;
    writeFileSync(getForceSentinel(), payload, { mode: 0o644 });

    // Only spawn the root helper directly when running as root and force is true.
    // When non-root (e.g., svc_tsa on Linux/Azure VM) or force === false, leave the
    // sentinel for the root tsa-watchdog.timer to pick up within 60 seconds.
    const isRoot = typeof process.getuid === 'function' && process.getuid() === 0;

    if (force && existsSync(RESTART_HELPER) && isRoot) {
      const child = spawn(RESTART_HELPER, [], {
        detached: true,
        stdio: 'ignore',
        env: { ...process.env, REPO_DIR },
      });
      child.unref();
      return { ok: true, message: `Update triggered (force=true). Helper spawned (PID ${child.pid}).` };
    }

    if (!force) {
      return { ok: true, message: 'Scheduled update requested. Watchdog sentinel armed.' };
    }

    // force === true but not root or helper missing — leave sentinel for watchdog timer
    return { ok: true, message: 'Force update requested. Sentinel armed; watchdog will pick up within 60s.' };
  } catch (err) {
    try {
      rmSync(getForceSentinel(), { force: true });
    } catch {
      // ignore cleanup error
    }
    return { ok: false, message: `Failed to trigger update: ${(err as Error).message}` };
  }
}
