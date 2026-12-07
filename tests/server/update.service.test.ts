import { describe, it, expect, beforeEach, afterEach } from 'vitest';
import { mkdtempSync, rmSync, readFileSync, writeFileSync, existsSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { getUpdateStatus, triggerUpdate } from '../../src/server/services/update.service.js';

describe('update.service', () => {
  let tempDir: string;
  let originalStateDir: string | undefined;

  beforeEach(() => {
    originalStateDir = process.env.TSA_STATE_DIR;
    tempDir = mkdtempSync(join(tmpdir(), 'tsa-update-test-'));
    process.env.TSA_STATE_DIR = tempDir;
  });

  afterEach(() => {
    if (originalStateDir !== undefined) {
      process.env.TSA_STATE_DIR = originalStateDir;
    } else {
      delete process.env.TSA_STATE_DIR;
    }
    rmSync(tempDir, { recursive: true, force: true });
  });

  it('triggerUpdate(false) returns ok and writes scheduled marker', () => {
    const result = triggerUpdate(false);
    expect(result.ok).toBe(true);

    const markerPath = join(tempDir, 'stale-restart-requested');
    expect(existsSync(markerPath)).toBe(true);
    const content = readFileSync(markerPath, 'utf-8');
    expect(content.startsWith('scheduled ')).toBe(true);
  });

  it('triggerUpdate(true) returns ok and writes force marker', () => {
    const result = triggerUpdate(true);
    expect(result.ok).toBe(true);

    const markerPath = join(tempDir, 'stale-restart-requested');
    expect(existsSync(markerPath)).toBe(true);
    const content = readFileSync(markerPath, 'utf-8');
    expect(content.startsWith('force ')).toBe(true);
  });

  it('getUpdateStatus returns forceRequested false initially', () => {
    const status = getUpdateStatus();
    expect(status.forceRequested).toBe(false);
  });

  it('getUpdateStatus returns forceRequested true after triggerUpdate(true)', () => {
    triggerUpdate(true);
    const status = getUpdateStatus();
    expect(status.forceRequested).toBe(true);
  });

  it('getUpdateStatus reads lastGoodCommit from state dir', () => {
    writeFileSync(join(tempDir, 'last-good-commit'), 'deadbeef1234');
    const status = getUpdateStatus();
    expect(status.lastGoodCommit).toBe('deadbeef1234');
  });
});
