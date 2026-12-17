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
  STATE: 'State Event',
  REGIONAL: 'Regional Event',
  CHAPTER: 'Chapter Event',
  NATIONAL: 'National Event',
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
