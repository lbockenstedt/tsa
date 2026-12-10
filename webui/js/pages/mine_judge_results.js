import { apiGet, apiPost, apiDelete, esc, fmtDate } from '../api.js';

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
    html += '<table class="data-table"><thead><tr>' +
      '<th>Session</th><th>Event / State</th><th>Role</th><th>Status</th>' +
      '<th>Team / Chapter</th><th>Time Window</th><th></th></tr></thead><tbody>';
    for (const s of signups) {
      const timeStart = fmtDate(s.timeSlot?.startsAt);
      const timeEnd = fmtDate(s.timeSlot?.endsAt);
      html += '<tr>' +
        `<td>${esc(s.session?.name ?? '')}</td>` +
        `<td>${esc(s.eventName ?? '')} / ${esc(s.stateName ?? '')}</td>` +
        `<td>${esc(s.role ?? '')}</td>` +
        `<td>${s.approved ? 'APPROVED' : 'PENDING'}</td>` +
        `<td>${esc(s.teamName ?? s.chapterName ?? '')}</td>` +
        `<td>${timeStart} – ${timeEnd}</td>` +
        '<td>';
      if (s.session?.status === 'OPEN') {
        html += `<button class="btn-danger" data-cancel-signup="${esc(String(s.id))}" ` +
          `data-session-id="${esc(String(s.sessionId))}">Cancel</button>`;
      }
      html += '</td></tr>';
    }
    html += '</tbody></table>';
  }

  // --- My Competitor Schedule table ---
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

  container.innerHTML = html;

  // Wire cancel buttons
  container.querySelectorAll('[data-cancel-signup]').forEach(btn => {
    btn.addEventListener('click', async () => {
      const signupId = btn.getAttribute('data-cancel-signup');
      const sessionId = btn.getAttribute('data-session-id');
      await apiDelete('/sessions/' + encodeURIComponent(sessionId) + '/signups/' + encodeURIComponent(signupId));
      await renderMySignups(container, { user });
    });
  });
}

export async function renderJudgeSchedule(container, { user, initialQuery = '', initialEventId = '', initialDate = '', initialSchedule = '', initialOnlyOpen = false } = {}) {
  container.innerHTML = '<p>Loading…</p>';

  // --- Fetch events, signups, and assignments concurrently ---
  const [events, allSignups, assignments] = await Promise.all([
    apiGet('/events'),
    apiGet('/sessions/me/signups'),
    apiGet('/sessions/me/assignments')
  ]);
  const judgeSignups = allSignups.filter(s => s.role === 'JUDGE');
  const judgeAssignments = assignments.asJudge || [];

  // --- Section 1: Find & Sign Up to Judge an Event ---
  let html = '';
  html += '<h2>Find &amp; Sign Up to Judge an Event</h2>';
  html += '<div class="judge-filter-bar"><div class="judge-filter-grid">';
  html += '<div class="judge-filter-field"><label for="judge-event-search">Event Search</label>' +
    `<input type="search" id="judge-event-search" placeholder="Search by event name, level, session, or location..." value="${esc(initialQuery)}"></div>`;
  html += '<div class="judge-filter-field"><label for="judge-event-select">Event</label>' +
    '<select id="judge-event-select"><option value="">All Events</option>';
  const sortedEvents = [...events].sort((a, b) => String(a.name || '').localeCompare(String(b.name || '')));
  for (const ev of sortedEvents) {
    const label = `${ev.name}${ev.level ? ' (' + ev.level + ')' : ''}`;
    html += `<option value="${esc(String(ev.id))}">${esc(label)}</option>`;
  }
  html += '</select></div>';
  html += '<div class="judge-filter-field"><label for="judge-schedule-date">Schedule Date</label>' +
    `<input type="date" id="judge-schedule-date" value="${esc(initialDate)}"></div>`;
  html += '<div class="judge-filter-field"><label for="judge-schedule-search">Schedule Search</label>' +
    `<input type="search" id="judge-schedule-search" placeholder="Search schedule (date, time, or room)..." value="${esc(initialSchedule)}"></div>`;
  html += '</div><div class="judge-filter-actions">';
  html += '<label class="judge-only-open-label"><input type="checkbox" id="judge-only-open"> Only events with open judge slots</label>';
  html += '<button id="judge-clear-filters" class="secondary">Clear Filters</button>';
  html += '</div></div>';
  html += '<div id="judge-results-summary" class="judge-results-summary"></div>';
  html += '<div id="judge-search-msg"></div>';
  html += '<div id="judge-search-results"></div>';

  // --- Section 2: My Judge Signups & Assigned Schedule ---

  html += '<h2>My Judge Signups</h2>';
  if (!judgeSignups.length) {
    html += '<p>No judge signups yet.</p>';
  } else {
    html += '<table class="data-table"><thead><tr>' +
      '<th>Session</th><th>Event / State</th><th>Status</th><th>Time Window</th><th></th></tr></thead><tbody>';
    for (const s of judgeSignups) {
      const timeStart = fmtDate(s.timeSlot?.startsAt);
      const timeEnd = fmtDate(s.timeSlot?.endsAt);
      html += '<tr>' +
        `<td>${esc(s.session?.name ?? '')}</td>` +
        `<td>${esc(s.eventName ?? '')} / ${esc(s.stateName ?? '')}</td>` +
        `<td>${s.approved ? 'APPROVED' : 'PENDING'}</td>` +
        `<td>${timeStart} – ${timeEnd}</td><td>`;
      if (s.session?.status === 'OPEN') {
        html += `<button class="btn-danger" data-cancel-signup="${esc(String(s.id))}" ` +
          `data-session-id="${esc(String(s.sessionId))}">Cancel</button>`;
      }
      html += '</td></tr>';
    }
    html += '</tbody></table>';
  }

  html += '<h2>My Judge Schedule</h2>';
  if (!judgeAssignments.length) {
    html += '<p>No judge assignments yet.</p>';
  } else {
    html += '<button id="print-schedule-btn" class="btn-primary">Print Schedule</button>';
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

  container.innerHTML = html;

  // --- Declare ALL DOM element refs BEFORE wiring any listeners (fixes TDZ bug) ---
  const searchInput = container.querySelector('#judge-event-search');
  const eventSelect = container.querySelector('#judge-event-select');
  const scheduleDate = container.querySelector('#judge-schedule-date');
  const scheduleSearch = container.querySelector('#judge-schedule-search');
  const onlyOpenCheck = container.querySelector('#judge-only-open');
  const clearBtn = container.querySelector('#judge-clear-filters');
  const resultsDiv = container.querySelector('#judge-search-results');
  const msgDiv = container.querySelector('#judge-search-msg');
  const summaryDiv = container.querySelector('#judge-results-summary');

  // Preserve initial values
  eventSelect.value = initialEventId || '';
  onlyOpenCheck.checked = Boolean(initialOnlyOpen);

  function currentFilterState() {
    return {
      initialQuery: searchInput.value,
      initialEventId: eventSelect.value,
      initialDate: scheduleDate.value,
      initialSchedule: scheduleSearch.value,
      initialOnlyOpen: onlyOpenCheck.checked
    };
  }

  async function refreshJudgeSections() {
    await renderJudgeSchedule(container, { user, ...currentFilterState() });
  }

  // --- Wire print button ---
  const printBtn = container.querySelector('#print-schedule-btn');
  if (printBtn) {
    printBtn.addEventListener('click', () => window.print());
  }

  // --- Wire cancel buttons in judge signups section (preserves all filters) ---
  container.querySelectorAll('[data-cancel-signup]').forEach(btn => {
    btn.addEventListener('click', async () => {
      const signupId = btn.getAttribute('data-cancel-signup');
      const sessionId = btn.getAttribute('data-session-id');
      await apiDelete('/sessions/' + encodeURIComponent(sessionId) + '/signups/' + encodeURIComponent(signupId));
      await refreshJudgeSections();
    });
  });

  // --- Load & browse open judge sessions (no empty-query early return) ---
  async function loadJudgeEvents() {
    const query = searchInput.value.trim();
    const eventIdFilter = eventSelect.value;
    const dateFilter = scheduleDate.value.trim();
    const scheduleFilter = scheduleSearch.value.trim();
    const onlyOpen = onlyOpenCheck.checked;

    msgDiv.textContent = 'Loading…';
    try {
      const params = new URLSearchParams();
      params.set('onlyOpenJudgeSlots', 'true');
      if (eventIdFilter) params.set('eventId', eventIdFilter);
      if (dateFilter) params.set('date', dateFilter);
      if (scheduleFilter) params.set('schedule', scheduleFilter);
      const sessions = await apiGet('/sessions?' + params.toString());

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
        if (eventIdFilter && String(ev.id) !== eventIdFilter) return false;
        const evSessions = sessionsByEvent[String(ev.id)] || [];
        const eventMatches = q && (
          String(ev.name || '').toLowerCase().includes(q) ||
          String(ev.level || '').toLowerCase().includes(q) ||
          String(ev.stateName || '').toLowerCase().includes(q) ||
          String(ev.location || '').toLowerCase().includes(q) ||
          evSessions.some(s =>
            String(s.name || '').toLowerCase().includes(q) ||
            String(s.location || '').toLowerCase().includes(q) ||
            String(s.description || '').toLowerCase().includes(q)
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
          let openSlots = (s.timeSlots || []).filter(sl => (sl.judgeRemaining ?? 0) > 0);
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
          sessionHtml += `<div class="search-result-card"><h3>${esc(s.name)}</h3>` +
            `<p>Event: ${esc(s.eventName)} | State: ${esc(s.stateName)} | Location: ${esc(s.location ?? '')}</p>`;
          for (const sl of openSlots) {
            sessionHtml += '<div class="slot-row">' +
              `<span>${fmtDate(sl.startsAt)} – ${fmtDate(sl.endsAt)}</span> ` +
              `<span>Room: ${esc(sl.room ?? '')}</span> ` +
              `<strong>${sl.judgeRemaining} slot(s) available</strong>` +
              `<button class="btn-primary" data-signup-session="${esc(String(s.id))}" ` +
              `data-slot-id="${esc(String(sl.id))}">Sign Up for This Slot</button></div>`;
          }
          sessionHtml += '</div>';
        }
        totalOpen += eventOpenCount;
        const badge = eventOpenCount > 0
          ? `<span class="judge-badge-open">${eventOpenCount} open judge slot(s)</span>`
          : '<span class="judge-badge-none">No open judge slots</span>';
        rHtml += '<div class="judge-event-group">';
        rHtml += '<div class="judge-event-header"><h3>' + esc(ev.name) + '</h3>' +
          `<div class="judge-event-meta">${esc(ev.level || '')}${ev.stateName ? ' · ' + esc(ev.stateName) : ''}` +
          `${ev.location ? ' · ' + esc(ev.location) : ''}</div>${badge}</div>`;
        rHtml += sessionHtml || '<p class="judge-event-empty">No open judge slots for this event right now.</p>';
        rHtml += '</div>';
      }

      if (!filteredEvents.length) {
        rHtml = '<p>No events match your filters.</p>';
      }
      resultsDiv.innerHTML = rHtml;
      summaryDiv.textContent = `${filteredEvents.length} event(s) shown · ${totalOpen} open judge slot(s)`;
      msgDiv.textContent = '';

      // Wire sign-up buttons
      resultsDiv.querySelectorAll('[data-signup-session]').forEach(btn => {
        btn.addEventListener('click', async () => {
          const sid = btn.getAttribute('data-signup-session');
          const slotId = Number(btn.getAttribute('data-slot-id'));
          try {
            await apiPost('/sessions/' + encodeURIComponent(sid) + '/signups', {
              role: 'JUDGE',
              timeSlotId: slotId
            });
            msgDiv.textContent = 'Signed up successfully!';
            await refreshJudgeSections();
          } catch (err) {
            msgDiv.textContent = 'Sign up failed: ' + (err.message || String(err));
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
  eventSelect.addEventListener('change', loadJudgeEvents);
  scheduleDate.addEventListener('change', loadJudgeEvents);
  onlyOpenCheck.addEventListener('change', loadJudgeEvents);
  clearBtn.addEventListener('click', () => {
    searchInput.value = '';
    eventSelect.value = '';
    scheduleDate.value = '';
    scheduleSearch.value = '';
    onlyOpenCheck.checked = false;
    loadJudgeEvents();
  });

  // --- Initial load: browse ALL events on page load ---
  await loadJudgeEvents();
}
