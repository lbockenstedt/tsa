import { useEffect, useState, useRef, useCallback } from 'react';
import { apiGet, apiPost } from '../api.js';

interface UpdateStatus {
  localCommit: string;
  remoteCommit: string;
  branch: string;
  updateAvailable: boolean;
  maintenanceWindowActive: boolean;
  forceRequested: boolean;
  lastGoodCommit: string;
  watchdogActive: boolean;
}

export function AdminSystem() {
  const [status, setStatus] = useState<UpdateStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [restarting, setRestarting] = useState(false);
  const pollTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const pollIntervalRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const fetchStatus = useCallback(async () => {
    try {
      const data = await apiGet<UpdateStatus>('/admin/update/status');
      setStatus(data);
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    }
  }, []);

  useEffect(() => {
    fetchStatus();
    const id = setInterval(fetchStatus, 15_000);
    return () => clearInterval(id);
  }, [fetchStatus]);

  const startHealthPoll = useCallback((initialBootId: string | null) => {
    setRestarting(true);
    let sawDown = false;
    const startedAt = Date.now();

    pollTimeoutRef.current = setTimeout(() => {
      const tick = async () => {
        if (Date.now() - startedAt > 150_000) {
          if (pollIntervalRef.current) clearInterval(pollIntervalRef.current);
          pollIntervalRef.current = null;
          setRestarting(false);
          setError('Update restart timed out after 150s. Refresh the page or check server logs.');
          return;
        }

        try {
          const res = await fetch('/api/health', {
            method: 'GET',
            signal: AbortSignal.timeout(4_000),
          });

          if (res.ok) {
            let data: { bootId?: string } | null = null;
            try {
              data = await res.json();
            } catch {
              // ignore parse errors
            }

            const shouldReload = sawDown ||
              (initialBootId !== null && typeof data?.bootId === 'string' && data.bootId !== initialBootId);

            if (shouldReload) {
              if (pollIntervalRef.current) clearInterval(pollIntervalRef.current);
              pollIntervalRef.current = null;
              setRestarting(false);
              window.location.reload();
              return;
            }
          } else {
            sawDown = true;
          }
        } catch {
          sawDown = true;
        }
      };

      tick();
      pollIntervalRef.current = setInterval(tick, 2_000);
    }, 3_000);
  }, []);

  useEffect(() => {
    return () => {
      if (pollTimeoutRef.current) clearTimeout(pollTimeoutRef.current);
      if (pollIntervalRef.current) clearInterval(pollIntervalRef.current);
    };
  }, []);

  const handleCheck = async () => {
    setBusy(true);
    setError(null);
    try {
      await fetchStatus();
    } finally {
      setBusy(false);
    }
  };

  const handleUpdate = async () => {
    if (!confirm('Apply update now? The service will restart.')) return;
    setBusy(true);
    setError(null);
    try {
      let initialBootId: string | null = null;
      try {
        const res = await fetch('/api/health', {
          method: 'GET',
          signal: AbortSignal.timeout(4_000),
        });
        if (res.ok) {
          const data = await res.json() as { ok?: boolean; bootId?: string };
          if (data.ok && typeof data.bootId === 'string') {
            initialBootId = data.bootId;
          }
        }
      } catch {
        // proceed with null bootId — will rely on sawDown detection
      }

      await apiPost('/admin/update/apply', { force: true });
      startHealthPoll(initialBootId);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div>
      <h2>System &amp; Updates</h2>
      <p className="subtle">Manage automated nightly updates (02:00–03:00) and service watchdog health.</p>

      {error && <p className="error">{error}</p>}

      {restarting && (
        <div className="card">
          <p className="meta">
            ⏳ Service is restarting… polling health endpoint. The page will automatically reload once healthy.
            Note: updates triggered via the systemd watchdog timer can take up to 60 seconds to begin.
          </p>
        </div>
      )}

      {status && (
        <div className="card">
          <h3>Update Status</h3>
          <div className="col" style={{ gap: '0.75rem', marginTop: '0.5rem' }}>
            <div className="row" style={{ justifyContent: 'space-between', alignItems: 'center' }}>
              <span className="meta">Git Branch:</span>
              <span className="badge">{status.branch}</span>
            </div>

            <div className="row" style={{ justifyContent: 'space-between', alignItems: 'center' }}>
              <span className="meta">Installed Commit:</span>
              <code>{status.localCommit.slice(0, 10)}</code>
            </div>

            <div className="row" style={{ justifyContent: 'space-between', alignItems: 'center' }}>
              <span className="meta">Remote Origin Commit:</span>
              <code>{status.remoteCommit.slice(0, 10)}</code>
            </div>

            <div className="row" style={{ justifyContent: 'space-between', alignItems: 'center' }}>
              <span className="meta">Last-Known-Good Commit:</span>
              <code>{status.lastGoodCommit ? status.lastGoodCommit.slice(0, 10) : 'None recorded yet'}</code>
            </div>

            <div className="row" style={{ justifyContent: 'space-between', alignItems: 'center' }}>
              <span className="meta">Update Available:</span>
              <span className={`badge ${status.updateAvailable ? 'error' : ''}`}>
                {status.updateAvailable ? 'UPDATE AVAILABLE' : 'Up to date'}
              </span>
            </div>

            <div className="row" style={{ justifyContent: 'space-between', alignItems: 'center' }}>
              <span className="meta">Nightly Maintenance Window (02:00–03:00):</span>
              <span className="badge">{status.maintenanceWindowActive ? 'Active' : 'Inactive'}</span>
            </div>

            <div className="row" style={{ justifyContent: 'space-between', alignItems: 'center' }}>
              <span className="meta">Restart Sentinel:</span>
              <span className="badge">{status.forceRequested ? 'Force pending' : 'Clear'}</span>
            </div>

            <div className="row" style={{ justifyContent: 'space-between', alignItems: 'center' }}>
              <span className="meta">Systemd Watchdog Timer:</span>
              <span className={`badge ${status.watchdogActive ? 'ok' : ''}`}>
                {status.watchdogActive ? 'Active (60s timer)' : 'Uninstalled / Standalone'}
              </span>
            </div>

            <div className="muted-btn-row" style={{ marginTop: '1rem' }}>
              <button onClick={handleCheck} disabled={busy || restarting}>
                Check for updates
              </button>
              <button
                className="secondary"
                onClick={handleUpdate}
                disabled={busy || restarting || !status.updateAvailable}
              >
                Update now
              </button>
            </div>
          </div>
        </div>
      )}

      {!status && !error && <p className="subtle">Loading system status…</p>}
    </div>
  );
}
