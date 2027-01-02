import { apiGet, apiPost, apiDelete, esc, fmtDate, showConfirmModal } from '../api.js';
import { renderDocItemsHtml } from './admin_email_docs.js';

export async function renderMySignups(container, { user }) {
  container.innerHTML = '<p>Loading…</p>';
  const [signups, assignments] = await Promise.all([
    apiGet('/sessions/me/signups'),
    apiGet('/sessions/me/assignments')
  ]);

  let html = '';

  // --- My Signups table ---
  html += '<h2>My Signups</h2>';
  if (!signups.length) {
    html += '<p>No signups yet.</p>';
  } else {
    const isJudgeUser = user?.role === 'JUDGE';
    html += '<table class="data-table"><thead><tr>' +
      '<th>Session</th><th>Event / State</th>' +
      (isJudgeUser ? '' : '<th>Role</th><th>Team / Chapter</th>') +
      '<th>Time Window</th><th class="actions-col"></th></tr></thead><tbody>';
    for (const s of signups) {
      const timeStart = fmtDate(s.timeSlot?.startsAt);
      const timeEnd = fmtDate(s.timeSlot?.endsAt);
      html += '<tr>' +
        `<td><a href="#/sessions/${encodeURIComponent(s.sessionId)}">${esc(s.session?.name ?? '')}</a></td>` +
        `<td>${esc(s.eventName ?? '')} / ${esc(s.stateName ?? '')}</td>` +
        (isJudgeUser ? '' : `<td>${esc(s.role ?? '')}</td><td>${esc(s.teamName ?? s.chapterName ?? '')}</td>`) +
        `<td>${timeStart} – ${timeEnd}</td>` +
        '<td class="actions-col">';
      if (s.session?.status === 'OPEN') {
        html += `<button type="button" class="btn-danger btn-small" data-cancel-signup="${esc(String(s.id))}" ` +
          `data-session-id="${esc(String(s.sessionId))}">Cancel</button>`;
      }
      html += '</td></tr>';
    }
    html += '</tbody></table>';
  }

  // --- My Competitor Schedule table (hidden for JUDGE accounts) ---
  if (!user || user.role !== 'JUDGE') {
  const compAssignments = assignments.asCompetitor || [];
  html += '<h2>My Competitor Schedule</h2>';
  if (!compAssignments.length) {
    html += '<p>No competitor assignments yet.</p>';
  } else {
    html += '<table class="data-table"><thead><tr>' +
      '<th>Session</th><th>Event</th><th>Room</th><th>Time Window</th><th>Assigned Judge</th></tr></thead><tbody>';
    for (const a of compAssignments) {
      const timeStart = fmtDate(a.timeSlot?.startsAt);
      const timeEnd = fmtDate(a.timeSlot?.endsAt);
      html += '<tr>' +
        `<td>${esc(a.session?.name ?? '')}</td>` +
        `<td>${esc(a.eventName ?? '')}</td>` +
        `<td>${esc(a.room ?? a.timeSlot?.room ?? '')}</td>` +
        `<td>${timeStart} – ${timeEnd}</td>` +
        `<td>${esc(a.assignedJudgeName ?? 'Unassigned')}</td>` +
        '</tr>';
    }
    html += '</tbody></table>';
  }
  }

  container.innerHTML = html;

  // Wire cancel buttons
  container.querySelectorAll('[data-cancel-signup]').forEach(btn => {
    btn.addEventListener('click', async () => {
      if (!(await showConfirmModal('Are you sure you want to remove this signup?'))) return;
      const signupId = btn.getAttribute('data-cancel-signup');
      const sessionId = btn.getAttribute('data-session-id');
      await apiDelete('/sessions/' + encodeURIComponent(sessionId) + '/signups/' + encodeURIComponent(signupId));
      await renderMySignups(container, { user });
    });
  });
}

function showConfirmModal(message) {
  return new Promise(resolve => {
    const backdrop = document.createElement('div');
    backdrop.className = 'modal-backdrop';
    backdrop.style.cssText = 'position:fixed !important;inset:0 !important;z-index:2000 !important;background:transparent !important;display:flex !important;align-items:center !important;justify-content:center !important;padding:1rem !important;';
    backdrop.innerHTML = `
      <div class="modal-card" style="max-width:420px;background:#f5f3ec;padding:1.25rem 1.5rem;box-shadow:0 10px 30px rgba(0,0,0,0.22);border:2px solid #004f9e;">
        <h3 style="margin-top:0;">Confirm Removal</h3>
        <p>${esc(message)}</p>
        <div class="actions-right" style="gap:0.5rem;margin-top:1rem;">
          <button type="button" class="secondary" data-confirm-no>Cancel</button>
          <button type="button" class="btn-danger" data-confirm-yes>Remove Signup</button>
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

function getHoldToken() {
  const KEY = 'tsa_judge_hold_token';
  try {
    let tok = sessionStorage.getItem(KEY);
    if (tok && tok.length >= 8) return tok;
    tok = (window.crypto && crypto.randomUUID)
      ? crypto.randomUUID()
      : ('hold-' + Math.random().toString(36).slice(2) + Date.now().toString(36));
    sessionStorage.setItem(KEY, tok);
    return tok;
  } catch (_) {
    return 'hold-' + Math.random().toString(36).slice(2) + Date.now().toString(36);
  }
}

function formatCountdown(ms) {
  const totalSec = Math.max(0, Math.floor(ms / 1000));
  const mins = Math.floor(totalSec / 60);
  const secs = totalSec % 60;
  return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
}

const PHONE_REGEX = /^\d{3}-\d{3}-\d{4}$/;
function formatPhoneValue(raw) {
  const digits = String(raw || '').replace(/\D/g, '').slice(0, 10);
  if (digits.length > 6) return `${digits.slice(0, 3)}-${digits.slice(3, 6)}-${digits.slice(6)}`;
  if (digits.length > 3) return `${digits.slice(0, 3)}-${digits.slice(3)}`;
  return digits;
}
function attachPhoneAutoFormat(inputEl) {
  if (!inputEl) return;
  inputEl.addEventListener('input', () => {
    const formatted = formatPhoneValue(inputEl.value);
    if (inputEl.value !== formatted) inputEl.value = formatted;
  });
}

export async function renderJudgeSchedule(container, { user = null, onAuth = null, orgToken = '', initialQuery = '', initialEventId = '', initialDate = '', initialSchedule = '', initialOnlyOpen = true, initialNotice = '' } = {}) {
  if (container._judgeHoldInterval) { clearInterval(container._judgeHoldInterval); container._judgeHoldInterval = null; }
  const holdToken = getHoldToken();
  container.innerHTML = '<p>Loading…</p>';

  const isAuthed = Boolean(user);
  const isAdmin = Boolean(user && user.role === 'ADMIN');

  // --- Resolve organization context (invite link token or user's org) ---
  let orgInfo = null;
  if (orgToken) {
    try {
      orgInfo = await apiGet('/organizations/by-token/' + encodeURIComponent(orgToken));
    } catch (_) {
      container.innerHTML = '<div class="card"><h2>Organization Link Not Found</h2><p class="error">This organization judge signup link is invalid or no longer active.</p><p><a href="#/judge">Browse public Judge Schedule</a></p></div>';
      return;
    }
  } else if (user && user.organizationName) {
    orgInfo = { id: user.organizationId, name: user.organizationName };
  }

  // --- Multi-slot selection state (persists across filter changes) ---
  const selectedSlots = new Map();

  // --- Fetch data (public endpoints when logged out) ---
  let events, allSignups, assignments, myDocRepo, searchEventDocs;
  if (isAuthed) {
    [events, allSignups, assignments, myDocRepo, searchEventDocs] = await Promise.all([
      apiGet('/events'),
      apiGet('/sessions/me/signups'),
      apiGet('/sessions/me/assignments'),
      apiGet('/documents/my').catch(() => ({ conferences: [] })),
      apiGet('/documents/search-events').catch(() => ({ documents: [] })),
    ]);
  } else {
    const eventsUrl = orgToken ? '/events/public?orgToken=' + encodeURIComponent(orgToken) : '/events/public';
    events = await apiGet(eventsUrl);
    allSignups = [];
    assignments = { asJudge: [] };
    myDocRepo = { conferences: [] };
    searchEventDocs = await apiGet('/documents/search-events').catch(() => ({ documents: [] }));
  }
  const judgeSignups = allSignups.filter(s => s.role === 'JUDGE');
  const judgeAssignments = assignments.asJudge || [];

  let html = '';

  // --- Section 1: Find & Sign Up to Judge an Event ---
  html += '<h2>Find &amp; Sign Up to Judge an Event</h2>';
  if (orgInfo) {
    html += `<div class="judge-org-banner">Organization View: <strong>${esc(orgInfo.name)}</strong> — Showing events available for this organization.</div>`;
  }
  html += '<div class="judge-filter-bar"><div class="judge-filter-grid">';
  html += '<div class="judge-filter-field"><label for="judge-event-search">Event Search</label>' +
    `<input type="search" id="judge-event-search" placeholder="Search by event name, level, session, or location..." value="${esc(initialQuery)}"></div>`;
  html += '<div class="judge-filter-field"><label for="judge-location-select">Location</label>' +
    '<select id="judge-location-select"><option value="">All Locations</option>';
  const sortedEvents = [...events].sort((a, b) => String(a.name || '').localeCompare(String(b.name || '')));
  const uniqueLocations = [...new Set(events.map(ev => String(ev.location || '').trim()).filter(Boolean))].sort((a, b) => a.localeCompare(b));
  for (const loc of uniqueLocations) {
    html += `<option value="${esc(loc)}">${esc(loc)}</option>`;
  }
  html += '</select></div>';
  html += '<div class="judge-filter-field"><label for="judge-division-select">Level</label>' +
    '<select id="judge-division-select"><option value="">All Levels</option>' +
    '<option value="HS">High School (HS)</option>' +
    '<option value="MS">Middle School (MS)</option></select></div>';
  html += '<div class="judge-filter-field"><label for="judge-schedule-date">Schedule Date</label>' +
    `<input type="date" id="judge-schedule-date" value="${esc(initialDate)}"></div>`;
  html += '<div class="judge-filter-field"><label for="judge-schedule-search">Schedule Search</label>' +
    `<input type="search" id="judge-schedule-search" placeholder="Search schedule (date, time, or room)..." value="${esc(initialSchedule)}"></div>`;
  html += '</div><div class="judge-filter-actions">';
  html += '<label class="judge-only-open-label"><input type="checkbox" id="judge-only-open" checked> Only events with open judge slots</label>';
  html += '<button id="judge-clear-filters" class="secondary">Clear Filters</button>';
  html += '</div></div>';
  html += '<div id="judge-results-summary" class="judge-results-summary"></div>';
  html += '<div id="judge-search-msg"></div>';
  const submitBarHtml = (id) => (
    `<div id="${id}" class="judge-submit-bar">` +
    '<div class="judge-submit-summary">' +
    '<span data-selection-summary>Select one or more judge slots below, then click Submit My Signups.</span>' +
    '<button type="button" class="secondary btn-small judge-clear-selection" data-clear-selection style="display:none;">Clear Selection</button>' +
    '<span class="judge-hold-timer" data-hold-banner style="display:none;"></span>' +
    '</div>' +
    '<button type="button" class="btn-primary judge-submit-btn" data-submit-signups disabled>Submit My Signups</button>' +
    '</div>'
  );
  html += submitBarHtml('judge-submit-bar-top');
  html += '<div id="judge-search-results"></div>';
  html += submitBarHtml('judge-submit-bar-bottom');
  html += '<button type="button" id="floatingJudgeSubmitBtn" class="btn-primary judge-submit-btn" data-submit-signups style="display:none;position:fixed;bottom:76px;left:50%;transform:translateX(-50%);z-index:900;box-shadow:0 4px 14px rgba(0,0,0,0.25);padding:0.75rem 1.5rem;font-weight:700;border-radius:999px;" disabled>Finish Sign Up</button>';

  // --- Section 2: Assigned Schedule (authed only) ---
  if (isAuthed) {

    if (judgeAssignments.length) {
      html += '<div class="section-header-row"><h2>My Judge Schedule</h2><div class="actions-right"><button type="button" id="print-schedule-btn" class="btn-primary btn-small">Print Schedule</button></div></div>';
      html += '<table class="data-table"><thead><tr>' +
        '<th>Session</th><th>Room</th><th>Time Window</th><th>Competitor / Team</th>' +
        '<th>Chapter</th><th>Members</th></tr></thead><tbody>';
      for (const a of judgeAssignments) {
        const timeStart = fmtDate(a.timeSlot?.startsAt);
        const timeEnd = fmtDate(a.timeSlot?.endsAt);
        html += '<tr>' +
          `<td>${esc(a.sessionName ?? '')}</td>` +
          `<td>${esc(a.room ?? a.timeSlot?.room ?? '')}</td>` +
          `<td>${timeStart} – ${timeEnd}</td>` +
          `<td>${esc(a.signup?.isTeam ? a.signup.teamName : (a.competitor?.name ?? ''))}</td>` +
          `<td>${esc(a.signup?.chapter ?? '')}</td>` +
          `<td>${esc((a.signup?.teamMembers || []).join(', '))}</td>` +
          '</tr>';
      }
      html += '</tbody></table>';
    }
  } else {
    html += '<div class="card"><p class="subtle">Log in or create an account when signing up for a slot to view and manage your judge schedule and access event documents.</p></div>';
  }

  container.innerHTML = html;

  // --- Declare ALL DOM element refs BEFORE wiring any listeners (fixes TDZ bug) ---
  const searchInput = container.querySelector('#judge-event-search');
  const locationSelect = container.querySelector('#judge-location-select');
  const divisionSelect = container.querySelector('#judge-division-select');
  const scheduleDate = container.querySelector('#judge-schedule-date');
  const scheduleSearch = container.querySelector('#judge-schedule-search');
  const onlyOpenCheck = container.querySelector('#judge-only-open');
  const clearBtn = container.querySelector('#judge-clear-filters');
  const resultsDiv = container.querySelector('#judge-search-results');
  const msgDiv = container.querySelector('#judge-search-msg');
  const summaryDiv = container.querySelector('#judge-results-summary');

  // Preserve initial values
  locationSelect.value = initialEventId || '';
  onlyOpenCheck.checked = Boolean(initialOnlyOpen);

  function currentFilterState() {
    return {
      orgToken,
      initialQuery: searchInput.value,
      initialEventId: locationSelect.value,
      initialDate: scheduleDate.value,
      initialSchedule: scheduleSearch.value,
      initialOnlyOpen: onlyOpenCheck.checked
    };
  }

  async function refreshJudgeSections(notice = '') {
    window.refreshSidebars?.();
    await renderJudgeSchedule(container, { user, onAuth, ...currentFilterState(), initialNotice: notice });
  }

  // --- Submit bar state sync ---
  function findSelectedOverlap() {
    const items = [...selectedSlots.values()];
    for (let i = 0; i < items.length; i++) {
      const a = items[i];
      const aStart = Date.parse(a.startsAt);
      const aEnd = Date.parse(a.endsAt);
      if (!Number.isFinite(aStart) || !Number.isFinite(aEnd)) continue;
      for (let j = i + 1; j < items.length; j++) {
        const b = items[j];
        const bStart = Date.parse(b.startsAt);
        const bEnd = Date.parse(b.endsAt);
        if (!Number.isFinite(bStart) || !Number.isFinite(bEnd)) continue;
        if (aStart < bEnd && bStart < aEnd) return [a, b];
      }
    }
    return null;
  }

  function updateSubmitBars() {
    const count = selectedSlots.size;
    const overlap = count > 1 ? findSelectedOverlap() : null;
    container.querySelectorAll('[data-selection-summary]').forEach(span => {
      if (overlap) {
        span.textContent = `Time conflict between selected slots (${overlap[0].sessionName} & ${overlap[1].sessionName}) — deselect one to submit.`;
        span.style.color = '#991b1b';
        span.style.fontWeight = '700';
      } else {
        span.style.color = '';
        span.style.fontWeight = '';
        span.textContent = count === 0
          ? 'Select one or more judge slots below, then click Submit My Signups.'
          : `${count} slot(s) selected for signup`;
      }
    });
    container.querySelectorAll('[data-clear-selection]').forEach(btn => {
      btn.style.display = count > 0 ? 'inline-block' : 'none';
    });
    container.querySelectorAll('[data-submit-signups]').forEach(btn => {
      btn.disabled = count === 0 || Boolean(overlap);
      if (btn.id === 'floatingJudgeSubmitBtn') {
        btn.style.display = count > 0 ? 'inline-block' : 'none';
        btn.textContent = count > 0 ? `Finish Sign Up (${count})` : 'Finish Sign Up';
      } else {
        btn.textContent = count > 0 ? `Submit My Signups (${count})` : 'Submit My Signups';
      }
    });
    const selList = Array.from(selectedSlots.values());
    container.querySelectorAll('.slot-row[data-slot-start]').forEach(row => {
      const st = Date.parse(row.getAttribute('data-slot-start') || '');
      const en = Date.parse(row.getAttribute('data-slot-end') || '');
      const key = row.getAttribute('data-slot-key') || '';
      const isSel = selectedSlots.has(key);
      const conflictsSel = !isSel && !Number.isNaN(st) && !Number.isNaN(en) && selList.some(s => {
        const sSt = Date.parse(s.startsAt || '');
        const sEn = Date.parse(s.endsAt || '');
        return !Number.isNaN(sSt) && !Number.isNaN(sEn) && st < sEn && en > sSt;
      });
      let badge = row.querySelector('.sel-conflict-badge');
      const cb = row.querySelector('input[type="checkbox"]');
      const actionEl = row.querySelector('.slot-action');
      if (conflictsSel) {
        row.style.border = '1px solid #dc2626';
        row.style.background = '#fef2f2';
        if (cb) cb.disabled = true;
        if (actionEl) { actionEl.style.opacity = '0.5'; actionEl.style.pointerEvents = 'none'; }
        if (!badge) {
          badge = document.createElement('span');
          badge.className = 'badge sel-conflict-badge';
          badge.style.cssText = 'background:#dc2626;color:#fff;margin-left:0.5rem;';
          badge.textContent = 'Time Conflict';
          if (actionEl) actionEl.appendChild(badge);
        }
      } else {
        if (badge) badge.remove();
        if (cb && !row.hasAttribute('data-assigned-conflict')) cb.disabled = false;
        if (actionEl && !row.hasAttribute('data-assigned-conflict')) { actionEl.style.opacity = ''; actionEl.style.pointerEvents = ''; }
        if (!row.hasAttribute('data-assigned-conflict')) {
          row.style.border = '';
          row.style.background = '';
        }
      }
    });
  }

  let handlingHoldExpiry = false;
  function syncHoldTimers() {
    const now = Date.now();
    let earliestMs = null;
    const expiredKeys = [];
    for (const [key, item] of selectedSlots.entries()) {
      if (!item.holdExpiresAt) continue;
      const expMs = Date.parse(item.holdExpiresAt);
      if (Number.isNaN(expMs)) continue;
      const rem = expMs - now;
      if (rem <= 0) {
        expiredKeys.push(key);
      } else {
        if (earliestMs === null || rem < earliestMs) earliestMs = rem;
        const badge = container.querySelector(`[data-slot-timer="${CSS.escape ? CSS.escape(key) : key}"]`);
        if (badge) badge.textContent = `⏱ Held: ${formatCountdown(rem)}`;
      }
    }
    if (expiredKeys.length && !handlingHoldExpiry) {
      handlingHoldExpiry = true;
      for (const key of expiredKeys) {
        selectedSlots.delete(key);
      }
      updateSubmitBars();
      msgDiv.textContent = 'Your 15-minute reservation expired. Please re-select the slot if it is still available.';
      loadJudgeEvents({ keepMsg: true }).finally(() => { handlingHoldExpiry = false; });
      return;
    }
    const bannerText = earliestMs !== null
      ? `⏱ Last slot reserved — complete signup within ${formatCountdown(earliestMs)}`
      : '';
    container.querySelectorAll('[data-hold-banner]').forEach(el => {
      el.textContent = bannerText;
      el.style.display = bannerText ? 'inline-block' : 'none';
    });
    const modalTimer = document.getElementById('judge-modal-hold-timer');
    if (modalTimer) {
      modalTimer.textContent = bannerText;
      modalTimer.style.display = bannerText ? 'block' : 'none';
    }
  }
  container._judgeHoldInterval = setInterval(() => {
    if (!document.body.contains(container)) {
      clearInterval(container._judgeHoldInterval);
      container._judgeHoldInterval = null;
      return;
    }
    syncHoldTimers();
  }, 1000);

  // --- Wire phone auto-format + sync across top & bottom inputs ---
  const phoneInputs = [...container.querySelectorAll('[data-judge-phone]')];
  phoneInputs.forEach(inp => {
    attachPhoneAutoFormat(inp);
    inp.addEventListener('input', () => {
      phoneInputs.forEach(other => { if (other !== inp) other.value = inp.value; });
    });
  });

  async function submitSelectedSlots(phone = '') {
    const entries = [...selectedSlots.entries()];
    if (!entries.length) return { succeededCount: 0, failedMessages: [] };
    const items = entries.map(([, item]) => ({
      sessionId: Number(item.sessionId),
      timeSlotId: Number(item.slotId),
      holdToken,
    }));
    try {
      const res = await apiPost('/sessions/judge-signups/batch', {
        items,
        ...(phone ? { phone } : {}),
        ...(orgToken ? { orgToken } : {}),
        ...(orgInfo?.name ? { chapter: orgInfo.name } : {}),
      });
      const succeededSet = new Set(
        (res.signups || []).map(su => `${su.sessionId}:${su.timeSlotId}`)
      );
      for (const [key] of entries) {
        if (succeededSet.has(key)) selectedSlots.delete(key);
      }
      const failedMessages = (res.failed || []).map(f => {
        const match = entries.find(([, it]) => Number(it.sessionId) === Number(f.sessionId) && Number(it.slotId) === Number(f.timeSlotId));
        const label = match ? match[1].sessionName : `Session ${f.sessionId}`;
        return `${label}: ${f.detail}`;
      });
      return { succeededCount: (res.signups || []).length, failedMessages };
    } catch (err) {
      return {
        succeededCount: 0,
        failedMessages: [err.message || String(err)],
      };
    }
  }

  // --- Wire clear-selection buttons (once) ---
  container.querySelectorAll('[data-clear-selection]').forEach(btn => {
    btn.addEventListener('click', async () => {
      await Promise.all([...selectedSlots.values()].filter(i => i.holdExpiresAt).map(i => apiPost('/sessions/' + encodeURIComponent(i.sessionId) + '/judge-holds/release', { timeSlotId: Number(i.slotId), holdToken }).catch(() => {})));
      selectedSlots.clear();
      container.querySelectorAll('[data-select-slot]').forEach(cb => {
        cb.checked = false;
        const box = cb.closest('.slot-select-box');
        if (box) {
          box.classList.remove('selected');
          const label = box.querySelector('.slot-select-label');
          if (label) label.textContent = 'Sign Up';
        }
        const row = cb.closest('.slot-row');
        if (row) {
          row.classList.remove('slot-selected');
          const badge = row.querySelector('.slot-hold-badge');
          if (badge) badge.remove();
        }
      });
      updateSubmitBars();
      syncHoldTimers();
    });
  });

  // --- Wire submit buttons (top & bottom, once) ---
  container.querySelectorAll('[data-submit-signups]').forEach(btn => {
    btn.addEventListener('click', async () => {
      if (selectedSlots.size === 0) return;
      if (!isAuthed) {
        openAuthModal([...selectedSlots.values()]);
        return;
      }
      const phoneInput = container.querySelector('[data-judge-phone]');
      const phoneVal = (phoneInput ? phoneInput.value.trim() : (user?.phone || '')).trim();
      if (phoneVal && !PHONE_REGEX.test(phoneVal)) {
        msgDiv.textContent = 'Please enter a valid telephone number formatted as 555-444-1234.';
        if (phoneInput) phoneInput.focus();
        return;
      }
      container.querySelectorAll('[data-submit-signups]').forEach(b => { b.disabled = true; });
      msgDiv.textContent = 'Submitting signups…';
      try {
        const { succeededCount, failedMessages } = await submitSelectedSlots(phoneVal);
        const notice = failedMessages.length
          ? `${succeededCount} succeeded; Failed: ${failedMessages.join('; ')}`
          : `Signed up for ${succeededCount} slot(s)!`;
        await refreshJudgeSections(notice);
        const m = container.querySelector('#judge-search-msg');
        if (m) {
          if (failedMessages.length) {
            m.style.cssText = 'border:2px solid #dc2626;background:#fef2f2;color:#991b1b;font-weight:700;padding:0.9rem 1rem;border-radius:8px;margin:0.75rem 0;';
          } else {
            m.style.cssText = 'border:2px solid #16a34a;background:#f0fdf4;color:#166534;font-weight:700;padding:0.9rem 1rem;border-radius:8px;margin:0.75rem 0;';
          }
          m.scrollIntoView({ behavior: 'smooth', block: 'center' });
        }
      } catch (err) {
        msgDiv.textContent = 'Submit failed: ' + (err.message || String(err));
        updateSubmitBars();
      }
    });
  });

  // --- Wire print button ---
  const printBtn = container.querySelector('#print-schedule-btn');
  if (printBtn) {
    printBtn.addEventListener('click', () => window.print());
  }

  // --- Wire cancel buttons in judge signups section (preserves all filters) ---
  container.querySelectorAll('[data-cancel-signup]').forEach(btn => {
    btn.addEventListener('click', async () => {
      if (!(await showConfirmModal('Are you sure you want to remove this signup?'))) return;
      const signupId = btn.getAttribute('data-cancel-signup');
      const sessionId = btn.getAttribute('data-session-id');
      await apiDelete('/sessions/' + encodeURIComponent(sessionId) + '/signups/' + encodeURIComponent(signupId));
      await refreshJudgeSections();
    });
  });

  // --- Load & browse open judge sessions (no empty-query early return) ---
  async function loadJudgeEvents({ keepMsg = false } = {}) {
    const query = searchInput.value.trim();
    const locationFilter = locationSelect.value;
    const divisionFilter = divisionSelect ? divisionSelect.value : '';
    const dateFilter = scheduleDate.value.trim();
    const scheduleFilter = scheduleSearch.value.trim();
    const onlyOpen = onlyOpenCheck.checked;

    if (!keepMsg) msgDiv.textContent = 'Loading…';
    try {
      const params = new URLSearchParams();
      params.set('onlyOpenJudgeSlots', (!isAdmin || onlyOpen) ? 'true' : 'false');
      params.set('holdToken', holdToken);
      if (!isAuthed && orgToken) params.set('orgToken', orgToken);
      if (dateFilter) params.set('date', dateFilter);
      if (scheduleFilter) params.set('schedule', scheduleFilter);
      const sessionsEndpoint = isAuthed ? '/sessions' : '/sessions/public';
      const sessions = await apiGet(sessionsEndpoint + '?' + params.toString());

      // Group open sessions by eventId
      const sessionsByEvent = {};
      for (const s of sessions) {
        const key = String(s.eventId);
        if (!sessionsByEvent[key]) sessionsByEvent[key] = [];
        sessionsByEvent[key].push(s);
      }

      // Filter events client-side (browse ALL events when no filters set)
      const q = query.toLowerCase();
      const filteredEvents = sortedEvents.filter(ev => {
        if (locationFilter && String(ev.location || '').trim() !== locationFilter) return false;
        if (divisionFilter) {
          const evLvl = String(ev.division || ev.level || '').toUpperCase();
          const hasSessLvl = (ev.sessions || []).some(s => String(s.level || '').toUpperCase() === divisionFilter);
          if (evLvl !== divisionFilter && !hasSessLvl) return false;
        }
        const evSessions = sessionsByEvent[String(ev.id)] || [];
        const eventMatches = q && (
          String(ev.name || '').toLowerCase().includes(q) ||
          String(ev.level || '').toLowerCase().includes(q) ||
          String(ev.stateName || '').toLowerCase().includes(q) ||
          String(ev.location || '').toLowerCase().includes(q) ||
          String(ev.description || '').toLowerCase().includes(q) ||
          String(ev.details || '').toLowerCase().includes(q) ||
          evSessions.some(s =>
            String(s.name || '').toLowerCase().includes(q) ||
            String(s.location || '').toLowerCase().includes(q) ||
            String(s.description || '').toLowerCase().includes(q) ||
            String(s.details || '').toLowerCase().includes(q)
          )
        );
        if (q && !eventMatches) return false;
        if (dateFilter || scheduleFilter || onlyOpen) {
          const hasOpenSlot = evSessions.some(s => (s.timeSlots || []).some(sl => (sl.judgeRemaining ?? 0) > 0));
          if (!hasOpenSlot) return false;
        }
        return true;
      });

      let rHtml = '';
      let totalOpen = 0;
      for (const ev of filteredEvents) {
        const evSessions = sessionsByEvent[String(ev.id)] || [];
        let eventOpenCount = 0;
        let sessionHtml = '';
        for (const s of evSessions) {
          let openSlots = (!isAdmin || onlyOpen)
            ? (s.timeSlots || []).filter(sl => (sl.judgeRemaining ?? 0) > 0)
            : (s.timeSlots || []);
          if (dateFilter || scheduleFilter) {
            openSlots = openSlots.filter(sl => {
              if (dateFilter) {
                const sd = String(sl.startsAt || '').slice(0, 10);
                const ed = String(sl.endsAt || '').slice(0, 10);
                if (!(sd === dateFilter || ed === dateFilter || (sd && ed && sd <= dateFilter && dateFilter <= ed))) return false;
              }
              if (scheduleFilter) {
                const sf = scheduleFilter.toLowerCase();
                const candidates = [
                  String(sl.startsAt || ''), String(sl.endsAt || ''), String(sl.room || ''),
                  fmtDate(sl.startsAt), fmtDate(sl.endsAt)
                ].map(c => c.toLowerCase());
                if (!candidates.some(c => c.includes(sf))) return false;
              }
              return true;
            });
          }
          if (!openSlots.length) continue;
          eventOpenCount += openSlots.reduce((n, sl) => n + (sl.judgeRemaining ?? 0), 0);
          sessionHtml += `<div class="search-result-card"><h3>${esc(s.name)}${s.level ? ` <span class="badge">${esc(s.level)}</span>` : ''}${isAdmin && (s.category || 'PUBLIC') === 'RESTRICTED' ? ' <span class="badge restricted">Restricted (Admin Only)</span>' : ''}</h3>` +
            `<p>Event: ${esc(s.eventName)} | State: ${esc(s.stateName)} | Location: ${esc(s.location ?? '')}</p>`;
          if (s.description) {
            sessionHtml += `<p class="event-short-desc">${esc(s.description)}</p>`;
          }
          if (s.details) {
            sessionHtml += `<div class="event-details">${esc(s.details)}</div>`;
          }
          for (const sl of openSlots) {
            const slotKey = `${s.id}:${sl.id}`;
            if (sl.heldByMe && sl.holdExpiresAt) {
              if (!selectedSlots.has(slotKey)) {
                selectedSlots.set(slotKey, {
                  sessionId: String(s.id),
                  slotId: String(sl.id),
                  stateId: String(s.stateId ?? ev.stateId ?? ''),
                  sessionName: String(s.name || ev.name || ''),
                  timeLabel: `${fmtDate(sl.startsAt)} – ${fmtDate(sl.endsAt)}`,
                  startsAt: sl.startsAt,
                  endsAt: sl.endsAt,
                  room: sl.room ?? '',
                  holdExpiresAt: sl.holdExpiresAt
                });
              } else {
                selectedSlots.get(slotKey).holdExpiresAt = sl.holdExpiresAt;
              }
            }
            const isSelected = selectedSlots.has(slotKey);
            const alreadySignedUpSession = judgeSignups.some(
              js => Number(js.sessionId) === Number(s.id) && !['CANCELLED', 'WITHDRAWN'].includes(String(js.status || '').toUpperCase())
            );
            const slotStart = Date.parse(sl.startsAt);
            const slotEnd = Date.parse(sl.endsAt);
            const hasTimeConflict = !alreadySignedUpSession && judgeSignups.some(js => {
              if (['CANCELLED', 'WITHDRAWN'].includes(String(js.status || '').toUpperCase())) return false;
              if (Number(js.sessionId) === Number(s.id)) return false;
              const exStart = Date.parse(js.timeSlot?.startsAt);
              const exEnd = Date.parse(js.timeSlot?.endsAt);
              return Number.isFinite(slotStart) && Number.isFinite(slotEnd) && Number.isFinite(exStart) && Number.isFinite(exEnd)
                && slotStart < exEnd && exStart < slotEnd;
            });
            sessionHtml += `<div class="slot-row${isSelected ? ' slot-selected' : ''}" data-slot-key="${s.id}:${sl.id}" data-slot-start="${esc(sl.startsAt || '')}" data-slot-end="${esc(sl.endsAt || '')}"${hasTimeConflict ? ' data-assigned-conflict="1" style="border:1px solid #dc2626;background:#fef2f2;color:#991b1b;border-radius:6px;padding:0.5rem;"' : ''}>` +
              '<div class="slot-info">' +
              `<span>${fmtDate(sl.startsAt)} – ${fmtDate(sl.endsAt)}</span>` +
              `<span>Room: ${esc(sl.room ?? '')}</span>` +
              `<strong>${sl.judgeRemaining} slot(s) available</strong>` +
              (isSelected && selectedSlots.get(slotKey)?.holdExpiresAt
                ? ` <span class="slot-hold-badge" data-slot-timer="${esc(slotKey)}">⏱ Held: ${formatCountdown(Date.parse(selectedSlots.get(slotKey).holdExpiresAt) - Date.now())}</span>`
                : (sl.heldByOther && !sl.heldByMe && (sl.judgeRemaining ?? 0) === 0
                  ? ' <span class="slot-held-other">Temporarily held by another volunteer</span>'
                  : '')) +
              '</div>';
            if (alreadySignedUpSession) {
              sessionHtml += '<div class="slot-action"><span class="badge">Already Signed Up</span></div>';
            } else if (hasTimeConflict) {
              sessionHtml += '<div class="slot-action"><span class="badge" style="background:#dc2626;color:#fff;">Time Conflict</span></div>';
            } else if ((sl.judgeRemaining ?? 0) > 0) {
              sessionHtml += '<div class="slot-action">' +
                `<label class="slot-select-box${isSelected ? ' selected' : ''}">` +
                `<input type="checkbox" data-select-slot="${esc(slotKey)}" ` +
                `data-signup-session="${esc(String(s.id))}" ` +
                `data-slot-id="${esc(String(sl.id))}" ` +
                `data-state-id="${esc(String(s.stateId ?? ev.stateId ?? ''))}" ` +
                `data-session-name="${esc(String(s.name || ev.name || ''))}" ` +
                `data-time-label="${esc(fmtDate(sl.startsAt) + ' – ' + fmtDate(sl.endsAt))}" ` +
                `data-starts-at="${esc(sl.startsAt || '')}" ` +
                `data-ends-at="${esc(sl.endsAt || '')}" ` +
                `data-room="${esc(sl.room ?? '')}" ` +
                `${isSelected ? 'checked' : ''}>` +
                `<span class="slot-select-label">${isSelected ? 'Selected' : 'Sign Up'}</span>` +
                '</label></div>';
            }
            sessionHtml += '</div>';
            if (isAdmin) {
              const slotJudges = (s.judgeSignups || []).filter(js => String(js.timeSlotId ?? '') === String(sl.id));
              if (slotJudges.length) {
                sessionHtml += '<div class="judge-admin-signups">';
                for (const js of slotJudges) {
                  sessionHtml += '<div class="judge-admin-signup-row">' +
                    `<span>${js.userId ? `<a href="#/admin/users/${esc(String(js.userId))}"><strong>${esc(js.userName || js.userEmail)}</strong></a>` : esc(js.userName || js.userEmail)}${js.userPhone ? ' · ' + esc(js.userPhone) : ''} ` +
                    `<span class="judge-badge-${js.approved ? 'open' : 'none'}">${js.approved ? 'APPROVED' : 'PENDING'}</span></span>` +
                    `<button type="button" class="danger btn-small" data-deny-session="${esc(String(s.id))}" ` +
                    `data-deny-signup="${esc(String(js.id))}">Deny Approval</button>` +
                    '</div>';
                }
                sessionHtml += '</div>';
              }
            }
          }
          sessionHtml += '</div>';
        }
        totalOpen += eventOpenCount;
        const badge = eventOpenCount > 0
          ? `<span class="judge-badge-open">${eventOpenCount} open judge slot(s)</span>`
          : '<span class="judge-badge-none">No open judge slots</span>';
        rHtml += '<div class="judge-event-group">';
        rHtml += '<div class="judge-event-header"><h3>' + esc(ev.name) +
          (isAdmin && (ev.category || 'PUBLIC') === 'RESTRICTED' ? ' <span class="badge restricted">Restricted (Admin Only)</span>' : '') +
          '</h3>' +
          `<div class="judge-event-meta">${esc(ev.level || '')}${ev.stateName ? ' · ' + esc(ev.stateName) : ''}` +
          `${ev.location ? ' · ' + esc(ev.location) : ''}</div>${badge}</div>`;
        if (ev.description) {
          rHtml += `<p class="event-short-desc">${esc(ev.description)}</p>`;
        }
        if (ev.details) {
          rHtml += `<div class="event-details">${esc(ev.details)}</div>`;
        }
        rHtml += sessionHtml || '<p class="judge-event-empty">No open judge slots for this event right now.</p>';
        rHtml += '</div>';
      }

      if (!filteredEvents.length) {
        rHtml = '<p>No events match your filters.</p>';
      }
      resultsDiv.innerHTML = rHtml;
      summaryDiv.textContent = `${filteredEvents.length} event(s) shown · ${totalOpen} open judge slot(s)`;
      if (!keepMsg) msgDiv.textContent = '';
      updateSubmitBars();
      syncHoldTimers();

      // Wire slot selection checkboxes (multi-slot selection with 15-minute hold lock)
      resultsDiv.querySelectorAll('[data-select-slot]').forEach(cb => {
        cb.addEventListener('change', async () => {
          const key = cb.getAttribute('data-select-slot');
          const sid = cb.getAttribute('data-signup-session');
          const slotId = cb.getAttribute('data-slot-id');
          if (cb.checked) {
            cb.disabled = true;
            try {
              const res = await apiPost('/sessions/' + encodeURIComponent(sid) + '/judge-holds', { timeSlotId: Number(slotId), holdToken });
              selectedSlots.set(key, {
                sessionId: sid,
                slotId,
                stateId: cb.getAttribute('data-state-id'),
                sessionName: cb.getAttribute('data-session-name'),
                timeLabel: cb.getAttribute('data-time-label'),
                startsAt: cb.getAttribute('data-starts-at'),
                endsAt: cb.getAttribute('data-ends-at'),
                room: cb.getAttribute('data-room'),
                holdExpiresAt: res.locked ? res.expiresAt : null
              });
              const box = cb.closest('.slot-select-box');
              if (box) {
                box.classList.add('selected');
                const label = box.querySelector('.slot-select-label');
                if (label) label.textContent = 'Selected';
              }
              const row = cb.closest('.slot-row');
              if (row) {
                row.classList.add('slot-selected');
                if (res.locked && res.expiresAt) {
                  const info = row.querySelector('.slot-info');
                  if (info && !info.querySelector('.slot-hold-badge')) {
                    const badge = document.createElement('span');
                    badge.className = 'slot-hold-badge';
                    badge.setAttribute('data-slot-timer', key);
                    badge.textContent = `⏱ Held: ${formatCountdown(Date.parse(res.expiresAt) - Date.now())}`;
                    info.appendChild(badge);
                  }
                }
              }
              updateSubmitBars();
              syncHoldTimers();
            } catch (err) {
              cb.checked = false;
              selectedSlots.delete(key);
              msgDiv.textContent = err.message || 'Slot is currently held by another volunteer.';
              await loadJudgeEvents({ keepMsg: true });
            } finally {
              cb.disabled = false;
            }
          } else {
            const prev = selectedSlots.get(key);
            selectedSlots.delete(key);
            const box = cb.closest('.slot-select-box');
            if (box) {
              box.classList.remove('selected');
              const label = box.querySelector('.slot-select-label');
              if (label) label.textContent = 'Sign Up';
            }
            const row = cb.closest('.slot-row');
            if (row) {
              row.classList.remove('slot-selected');
              const badge = row.querySelector('.slot-hold-badge');
              if (badge) badge.remove();
            }
            updateSubmitBars();
            syncHoldTimers();
            if (prev && prev.holdExpiresAt) {
              apiPost('/sessions/' + encodeURIComponent(prev.sessionId) + '/judge-holds/release', { timeSlotId: Number(prev.slotId), holdToken }).catch(() => {});
            }
          }
        });
      });

      // Wire admin deny-approval buttons
      resultsDiv.querySelectorAll('[data-deny-signup]').forEach(btn => {
        btn.addEventListener('click', async () => {
          const sid = btn.getAttribute('data-deny-session');
          const signupId = btn.getAttribute('data-deny-signup');
          try {
            await apiPost('/sessions/' + encodeURIComponent(sid) + '/signups/' + encodeURIComponent(signupId) + '/reject');
            await refreshJudgeSections('Judge approval denied and slot freed.');
          } catch (err) {
            msgDiv.textContent = 'Deny failed: ' + (err.message || String(err));
          }
        });
      });
    } catch (err) {
      msgDiv.textContent = 'Search failed: ' + (err.message || String(err));
    }
  }

  // --- Debounced input handlers (200ms) ---
  let searchTimeout = null;
  let scheduleTimeout = null;
  searchInput.addEventListener('input', () => {
    clearTimeout(searchTimeout);
    searchTimeout = setTimeout(loadJudgeEvents, 200);
  });
  scheduleSearch.addEventListener('input', () => {
    clearTimeout(scheduleTimeout);
    scheduleTimeout = setTimeout(loadJudgeEvents, 200);
  });

  // --- Immediate change handlers ---
  locationSelect.addEventListener('change', loadJudgeEvents);
  if (divisionSelect) divisionSelect.addEventListener('change', loadJudgeEvents);
  scheduleDate.addEventListener('change', loadJudgeEvents);
  onlyOpenCheck.addEventListener('change', loadJudgeEvents);
  clearBtn.addEventListener('click', () => {
    searchInput.value = '';
    locationSelect.value = '';
    if (divisionSelect) divisionSelect.value = '';
    scheduleDate.value = '';
    scheduleSearch.value = '';
    onlyOpenCheck.checked = true;
    loadJudgeEvents();
  });

  // --- Initial load: browse ALL events on page load (preserve initial notice) ---
  msgDiv.textContent = initialNotice || '';
  await loadJudgeEvents({ keepMsg: Boolean(initialNotice) });

  // --- Frictionless auth modal for logged-out visitors ---
  function openAuthModal(items) {
    if (window.innerWidth <= 900) {
      location.hash = '#/register';
      return;
    }
    const existing = document.getElementById('judge-auth-modal');
    if (existing) existing.remove();

    const count = items.length;
    const firstStateId = (items.find(i => i.stateId) || {}).stateId || '';

    const backdrop = document.createElement('div');
    backdrop.id = 'judge-auth-modal';
    backdrop.className = 'judge-modal-backdrop';
    backdrop.innerHTML = `
      <div class="judge-modal" role="dialog" aria-modal="true" aria-labelledby="judge-modal-title">
        <div class="judge-modal-header">
          <h3 id="judge-modal-title">Sign Up to Judge</h3>
          <button type="button" class="judge-modal-close" aria-label="Close">&times;</button>
        </div>
        <p class="judge-modal-context">Selected ${count} judge slot(s): ${esc(items.map(i => i.sessionName).join(', '))}</p>
        <div id="judge-modal-hold-timer" class="judge-hold-timer" style="display:none;"></div>
        <div class="judge-modal-tabs">
          <button type="button" class="judge-modal-tab active" data-tab="login">Log In</button>
          <button type="button" class="judge-modal-tab" data-tab="register">Create Account</button>
        </div>
        <div data-panel="login">
          <form id="judge-modal-login-form">
            <div class="form-group">
              <label for="modal-login-email">Email</label>
              <input type="email" id="modal-login-email" required>
            </div>
            <div class="form-group">
              <label for="modal-login-password">Password</label>
              <input type="password" id="modal-login-password" required>
            </div>
            <div class="form-group"><label for="modal-login-phone">Telephone Number (555-444-1234)</label><input type="tel" id="modal-login-phone" placeholder="555-444-1234 (required if not on file)" pattern="^\\d{3}-\\d{3}-\\d{4}$" maxlength="12"></div>
            <div class="actions-right"><button type="submit" class="btn-primary">Log In &amp; Sign Up</button></div>
          </form>
        </div>
        <div data-panel="register" style="display:none;">
          <form id="judge-modal-register-form">
            <p class="subtle" style="margin-top:0;margin-bottom:0.5rem;"><span style="color:var(--danger,#c62828);">*</span> Required field</p>
            <div class="form-grid" style="grid-template-columns:1fr 1fr;">
            <div class="form-group">
              <label for="modal-reg-first-name" style="display:inline-block;white-space:nowrap;">First Name <span style="color:var(--danger,#c62828);">*</span></label>
              <input type="text" id="modal-reg-first-name" required>
            </div>
            <div class="form-group">
              <label for="modal-reg-last-name" style="display:inline-block;white-space:nowrap;">Last Name <span style="color:var(--danger,#c62828);">*</span></label>
              <input type="text" id="modal-reg-last-name" required>
            </div>
            <div class="form-group">
              <label for="modal-reg-email" style="display:inline-block;white-space:nowrap;">Email <span style="color:var(--danger,#c62828);">*</span></label>
              <input type="email" id="modal-reg-email" required>
            </div>
            <div class="form-group">
              <label for="modal-reg-password" style="display:inline-block;white-space:nowrap;">Password <span style="color:var(--danger,#c62828);">*</span></label>
              <input type="password" id="modal-reg-password" minlength="8" required>
            </div>
            <div class="form-group"><label for="modal-reg-phone" style="display:inline-block;white-space:nowrap;">Telephone <span style="color:var(--danger,#c62828);">*</span></label><input type="tel" id="modal-reg-phone" placeholder="555-444-1234" pattern="^\\d{3}-\\d{3}-\\d{4}$" maxlength="12" required></div>
            <div class="form-group">
              <label for="modal-reg-chapter">School / Organization (optional)</label>
              <input type="text" id="modal-reg-chapter" value="${esc(orgInfo ? orgInfo.name : '')}"${orgInfo ? ' readonly' : ''}>
              ${orgInfo ? '<span class="hint">Auto-filled from your organization invite link.</span>' : ''}
            </div>
            <div class="form-group span-full">
              <label for="modal-reg-heard-from">Where did you hear about us? (optional)</label>
              <input type="text" id="modal-reg-heard-from" placeholder="e.g. Chapter advisor, colleague, email...">
            </div>
            </div>
            <div class="checklist-grid">
            </div>
            <div class="actions-right"><button type="submit" class="btn-primary">Create Account &amp; Sign Up</button></div>
          </form>
        </div>
        <div id="judge-modal-error" class="error" style="display:none;"></div>
      </div>
    `;
    document.body.appendChild(backdrop);
    window.scrollTo(0, 0);

    const errorBox = backdrop.querySelector('#judge-modal-error');
    let authCompleted = null;

    attachPhoneAutoFormat(backdrop.querySelector('#modal-login-phone'));
    attachPhoneAutoFormat(backdrop.querySelector('#modal-reg-phone'));

    const showError = (message) => {
      errorBox.textContent = message || '';
      errorBox.style.display = message ? 'block' : 'none';
    };

    const closeModal = () => {
      backdrop.remove();
      if (authCompleted && onAuth) onAuth(authCompleted, { rerender: true });
    };

    backdrop.querySelector('.judge-modal-close').addEventListener('click', closeModal);
    backdrop.addEventListener('click', (e) => {
      if (e.target === backdrop) closeModal();
    });

    backdrop.querySelectorAll('.judge-modal-tab').forEach(tab => {
      tab.addEventListener('click', () => {
        backdrop.querySelectorAll('.judge-modal-tab').forEach(t => t.classList.toggle('active', t === tab));
        const name = tab.getAttribute('data-tab');
        backdrop.querySelectorAll('[data-panel]').forEach(p => {
          p.style.display = p.getAttribute('data-panel') === name ? 'block' : 'none';
        });
        showError('');
      });
    });

    const completeAuth = async (authedUser, phone) => {
      user = authedUser;
      if (onAuth) onAuth(authedUser, { rerender: false });
      const { succeededCount, failedMessages } = await submitSelectedSlots(phone);
      if (failedMessages.length === 0) {
        backdrop.remove();
        if (onAuth) {
          onAuth(authedUser, {
            rerender: true,
            ...currentFilterState(),
            initialNotice: `Signed up for ${succeededCount} slot(s)!`
          });
        } else {
          window.refreshSidebars?.();
          await renderJudgeSchedule(container, {
            user: authedUser,
            onAuth,
            ...currentFilterState(),
            initialNotice: `Signed up for ${succeededCount} slot(s)!`
          });
        }
      } else {
        authCompleted = authedUser;
        updateSubmitBars();
        showError(`${succeededCount ? succeededCount + ' succeeded; ' : ''}Failed: ${failedMessages.join('; ')}`);
      }
    };

    backdrop.querySelector('#judge-modal-login-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      showError('');
      const typedPhone = backdrop.querySelector('#modal-login-phone').value.trim();
      if (typedPhone && !PHONE_REGEX.test(typedPhone)) {
        showError('Telephone number must be formatted as 555-444-1234.');
        return;
      }
      try {
        let authedUser;
        if (!authCompleted) {
          authedUser = await apiPost('/auth/login', {
            email: backdrop.querySelector('#modal-login-email').value,
            password: backdrop.querySelector('#modal-login-password').value
          });
        } else {
          authedUser = authCompleted;
        }
        const effectivePhone = typedPhone || authedUser.phone || '';
        if (!PHONE_REGEX.test(effectivePhone)) {
          authCompleted = authedUser;
          if (onAuth) onAuth(authedUser, { rerender: false });
          showError('Please enter your telephone number formatted as 555-444-1234 to complete judge signup.');
          backdrop.querySelector('#modal-login-phone').focus();
          return;
        }
        await completeAuth(authedUser, effectivePhone);
      } catch (err) {
        showError(err.message || 'Log in failed');
      }
    });

    backdrop.querySelector('#judge-modal-register-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      showError('');
      const regPhone = backdrop.querySelector('#modal-reg-phone').value.trim();
      if (!PHONE_REGEX.test(regPhone)) {
        showError('Please enter a valid telephone number formatted as 555-444-1234.');
        return;
      }
      try {
        const authedUser = await apiPost('/auth/register', {
          name: `${backdrop.querySelector('#modal-reg-first-name').value.trim()} ${backdrop.querySelector('#modal-reg-last-name').value.trim()}`.trim(),
          email: backdrop.querySelector('#modal-reg-email').value,
          password: backdrop.querySelector('#modal-reg-password').value,
          role: 'JUDGE',
          stateId: firstStateId ? Number(firstStateId) : undefined,
          requestJudge: true,
          orgToken: orgToken || undefined,
          chapter: (orgInfo ? orgInfo.name : backdrop.querySelector('#modal-reg-chapter').value) || undefined,
          phone: regPhone,
          heardFrom: (backdrop.querySelector('#modal-reg-heard-from')?.value || '').trim() || undefined,
          returningJudge: Boolean(backdrop.querySelector('#modal-reg-returning')?.checked),
          hasLaptop: Boolean(backdrop.querySelector('#modal-reg-laptop')?.checked),
        });
        await completeAuth(authedUser, regPhone);
      } catch (err) {
        showError(err.message || 'Registration failed');
      }
    });
  }
}
