// webui/js/api.js — Vanilla ES module, zero dependencies

/**
 * Core fetch wrapper for /api endpoints.
 */
export async function api(path, options = {}) {
  const res = await fetch('/api' + path, {
    method: options.method || 'GET',
    credentials: 'include',
    cache: 'no-store',
    headers: {
      'Content-Type': 'application/json',
      ...(options.headers || {}),
    },
    ...(options.body !== undefined && !['GET', 'HEAD'].includes(options.method || 'GET')
      ? { body: typeof options.body === 'string' ? options.body : JSON.stringify(options.body) }
      : {}),
  });

  if (!res.ok) {
    let body;
    try {
      body = await res.json();
    } catch (_) {
      body = null;
    }
    throw new Error((body && (body.error || body.detail)) || 'Request failed');
  }

  if (res.status === 204) return undefined;
  return res.json();
}

/** GET convenience */
export function apiGet(path) {
  return api(path, { method: 'GET' });
}

/** POST convenience */
export function apiPost(path, body) {
  return api(path, { method: 'POST', body });
}

/** PATCH convenience */
export function apiPatch(path, body) {
  return api(path, { method: 'PATCH', body });
}

/** PUT convenience */
export function apiPut(path, body) {
  return api(path, { method: 'PUT', body });
}

/** DELETE convenience */
export function apiDelete(path) {
  return api(path, { method: 'DELETE' });
}

// ─── XSS-safe HTML escaping ────────────────────────────────────────────────

const _escMap = {
  '&': '&amp;',
  '<': '&lt;',
  '>': '&gt;',
  '"': '&quot;',
  "'": '&#39;',
};

/**
 * Escape a value for safe insertion into innerHTML.
 * Handles &, <, >, ", ' → HTML entities.
 */
export function formatEventName(ev) {
  const name = String(ev?.name || '').trim();
  if (!name) return '';
  if (String(ev?.level || '').toUpperCase() === 'MS' && !/\(ms\)\s*$/i.test(name)) {
    return `${name} (MS)`;
  }
  return name;
}

export function esc(val) {
  if (val == null) return '';
  return String(val).replace(/[&<>"']/g, (ch) => _escMap[ch]);
}

// ─── Date / label helpers ──────────────────────────────────────────────────

/**
 * Format an ISO date string for display. Returns '' if falsy.
 */
export function fmtDate(iso) {
  if (!iso) return '';
  try {
    return new Date(iso).toLocaleString();
  } catch (_) {
    return '';
  }
}

/**
 * Map a level constant to a human-readable label.
 */
const _levelLabels = {
  STATE: 'State Conference',
  REGIONAL: 'Regional Conference',
  CHAPTER: 'Chapter Conference',
  NATIONAL: 'National Conference',
};

export function levelLabel(level) {
  return _levelLabels[level] || level;
}

/**
 * Convert a `<input type="datetime-local">` value (e.g. "2024-06-15T09:30")
 * to an ISO 8601 UTC string (e.g. "2024-06-15T09:30:00.000Z").
 * Returns '' if the input is falsy or unparseable.
 */
export function toIsoLocal(val) {
  if (!val) return '';
  const d = new Date(val);
  if (isNaN(d.getTime())) return '';
  return d.toISOString();
}

export function showConfirmModal(message, { title = 'Confirm', confirmText = 'Confirm', danger = true } = {}) {
  return new Promise(resolve => {
    const backdrop = document.createElement('div');
    backdrop.className = 'tsa-confirm-backdrop';
    backdrop.innerHTML = `
      <div class="tsa-confirm-card">
        <h3 style="margin-top:0;">${esc(title)}</h3>
        <p>${esc(message)}</p>
        <div class="actions-right" style="gap:0.5rem;margin-top:1rem;">
          <button type="button" class="secondary" data-confirm-no>Cancel</button>
          <button type="button" class="${danger ? 'btn-danger' : 'btn-primary'}" data-confirm-yes>${esc(confirmText)}</button>
        </div>
      </div>
    `;
    const close = (val) => { backdrop.remove(); resolve(val); };
    backdrop.querySelector('[data-confirm-no]').addEventListener('click', () => close(false));
    backdrop.querySelector('[data-confirm-yes]').addEventListener('click', () => close(true));
    backdrop.addEventListener('click', (e) => { if (e.target === backdrop) close(false); });
    document.body.appendChild(backdrop);
  });
}
