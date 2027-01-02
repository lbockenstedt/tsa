import { apiGet, apiPost, esc, fmtDate, levelLabel } from '../api.js';

// ─── Countdown helper ───────────────────────────────────────────────────────

/**
 * Format a millisecond delta as "DDd HHh MMm SSs". Clamps negatives to zero.
 */
function formatCountdown(ms) {
  const total = Math.max(0, Math.floor(ms / 1000));
  const days = Math.floor(total / 86400);
  const hours = Math.floor((total % 86400) / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const seconds = total % 60;
  const pad = (n) => String(n).padStart(2, '0');
  return `${pad(days)}d ${pad(hours)}h ${pad(minutes)}m ${pad(seconds)}s`;
}

/**
 * Render the public Conference Portal: public conferences & event times plus a
 * Protected Documents section gated by a timed release and access password.
 */
export async function renderPortal(container, { user, navigate, tab = 'conferences' } = {}) {
  const overview = await apiGet('/portal/overview');
  const conferences = overview.conferences || [];
  const releaseAt = overview.releaseAt || '';
  const isTimeReached = Boolean(overview.isTimeReached);

  const conferencesHtml = conferences.length
    ? conferences.map((conference) => {
        const eventsHtml = (conference.events || []).length
          ? `<ul style="margin:0.35rem 0 0;padding-left:1.25rem;">${(conference.events || []).map((sess) => `
              <li>
                ${esc(sess.name)}${sess.eventType ? ` (${esc(sess.eventType)})` : ''} —
                ${esc(fmtDate(sess.startsAt))}${sess.endsAt ? ` – ${esc(fmtDate(sess.endsAt))}` : ''}
              </li>`).join('')}</ul>`
          : '<p class="subtle" style="margin:0.35rem 0 0;">No events scheduled yet.</p>';
        return `
          <div class="card" style="margin-bottom:0.75rem;">
            <div class="card-header-row">
              <h3 style="margin:0;">${esc(conference.name)}</h3>
              <span class="badge">${esc(levelLabel(conference.level) || conference.level || '')}</span>
            </div>
            <p class="subtle" style="margin:0.25rem 0 0;">
              ${esc(conference.stateName || '')}${conference.location ? ` · ${esc(conference.location)}` : ''} ·
              ${esc(fmtDate(conference.startsAt))}${conference.endsAt ? ` – ${esc(fmtDate(conference.endsAt))}` : ''}
            </p>
            ${eventsHtml}
          </div>
        `;
      }).join('')
    : '<div class="card"><p style="margin:0;">No public conferences have been published yet.</p></div>';

  const releaseMs = releaseAt ? Date.parse(releaseAt) : NaN;
  const hasCountdown = !Number.isNaN(releaseMs) && releaseMs > Date.now();

  container.innerHTML = `
    <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:0.75rem;margin-bottom:1rem;">
      <h2 style="margin:0;">Conference Portal</h2>
      <div style="display:flex;gap:0.5rem;">
        <button type="button" class="${tab === 'conferences' ? '' : 'secondary'}" onclick="location.hash='#/portal'">Conferences &amp; Times</button>
        <button type="button" class="${tab === 'docs' ? '' : 'secondary'}" onclick="location.hash='#/portal/docs'">Protected Documents</button>
      </div>
    </div>

    ${tab === 'docs' ? `
      <h3>Protected Documents</h3>
      <div class="card" id="portal-protected-card">
        ${releaseAt ? `
          <p class="subtle" style="margin-top:0;">
            Protected documents unlock at <strong>${esc(fmtDate(releaseAt))}</strong>.
          </p>
          <div id="portal-countdown" style="font-size:1.4rem;font-weight:700;letter-spacing:0.05em;margin:0.35rem 0;">
            ${hasCountdown ? formatCountdown(releaseMs - Date.now()) : 'Release time reached'}
          </div>
        ` : '<p class="subtle" style="margin-top:0;">No release time is configured; documents unlock with the correct password.</p>'}
        <div id="portal-unlock-area"></div>
        <div id="portal-documents"></div>
      </div>
    ` : `
      <h3>Conferences &amp; Times</h3>
      ${conferencesHtml}
    `}
  `;

  // ── Live countdown to the release time ────────────────────────────────────
  let countdownTimer = null;
  const countdownEl = container.querySelector('#portal-countdown');
  if (hasCountdown && countdownEl) {
    countdownTimer = setInterval(() => {
      if (!document.getElementById('portal-countdown')) {
        clearInterval(countdownTimer);
        return;
      }
      const remaining = releaseMs - Date.now();
      if (remaining <= 0) {
        clearInterval(countdownTimer);
        countdownEl.textContent = 'Release time reached';
        renderUnlockArea();
        return;
      }
      countdownEl.textContent = formatCountdown(remaining);
    }, 1000);
  }

  // ── Password unlock form (shown once the release time is reached) ─────────
  function renderUnlockArea() {
    const area = container.querySelector('#portal-unlock-area');
    if (!area) return;
    const unlockedNow = isTimeReached || (!Number.isNaN(releaseMs) && releaseMs <= Date.now());
    if (!unlockedNow) {
      area.innerHTML = '';
      return;
    }
    area.innerHTML = `
      <div style="display:flex;gap:0.5rem;align-items:center;flex-wrap:wrap;margin-top:0.5rem;">
        <input type="password" id="portal-password" placeholder="Access password" autocomplete="current-password"
               style="flex:1;min-width:12rem;padding:0.4rem 0.6rem;">
        <button type="button" id="btn-portal-unlock">Unlock Documents</button>
      </div>
      <p id="portal-unlock-feedback" class="subtle" style="margin:0.35rem 0 0;"></p>
    `;
    const submit = async () => {
      const password = container.querySelector('#portal-password').value;
      const feedback = container.querySelector('#portal-unlock-feedback');
      const btn = container.querySelector('#btn-portal-unlock');
      if (!password) {
        feedback.textContent = 'Enter the portal access password.';
        return;
      }
      btn.disabled = true;
      feedback.textContent = 'Unlocking...';
      try {
        const res = await apiPost('/portal/unlock', { password });
        const docs = (res && res.documents) || [];
        container.querySelector('#portal-documents').innerHTML = docs.length
          ? `<h4>Protected Documents</h4><ul>${docs.map((doc) => `
              <li>
                ${doc.downloadPath ? `<a href="${esc(doc.downloadPath)}">${esc(doc.title)}</a>` : esc(doc.title)}
                ${doc.url ? ` · <a href="${esc(doc.url)}" target="_blank" rel="noopener">External link</a>` : ''}
                ${doc.conferenceName ? `<span class="subtle"> — ${esc(doc.conferenceName)}</span>` : ''}
                ${doc.description ? `<div class="subtle">${esc(doc.description)}</div>` : ''}
              </li>`).join('')}</ul>`
          : '<p class="subtle">No protected documents are available yet.</p>';
        feedback.textContent = `Unlocked — ${docs.length} document${docs.length === 1 ? '' : 's'} available.`;
        btn.textContent = 'Unlocked';
      } catch (err) {
        feedback.textContent = err?.message || 'Unlock failed.';
        btn.disabled = false;
      }
    };
    container.querySelector('#btn-portal-unlock').addEventListener('click', submit);
    container.querySelector('#portal-password').addEventListener('keydown', (e) => {
      if (e.key === 'Enter') submit();
    });
  }

  if (isTimeReached) {
    renderUnlockArea();
  }
}