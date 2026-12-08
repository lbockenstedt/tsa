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

export async function renderJudgeSchedule(container, { user, initialQuery = '' }) {
  container.innerHTML = '<p>Loading…</p>';

  // --- Section 1: Find & Sign Up to Judge an Event ---
  let html = '';
  html += '<h2>Find &amp; Sign Up to Judge an Event</h2>';
  html += `<input type="search" id="judge-event-search" placeholder="Search events (e.g. Graphics Design)..." value="${esc(initialQuery)}">`;
  html += '<div id="judge-search-msg"></div>';
  html += '<div id="judge-search-results"><p>Type to search for open judge slots.</p></div>';

  // --- Section 2: My Judge Signups & Assigned Schedule ---
  const [allSignups, assignments] = await Promise.all([
    apiGet('/sessions/me/signups'),
    apiGet('/sessions/me/assignments')
  ]);
  const judgeSignups = allSignups.filter(s => s.role === 'JUDGE');
  const judgeAssignments = assignments.asJudge || [];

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

  // Wire print button
  const printBtn = container.querySelector('#print-schedule-btn');
  if (printBtn) {
    printBtn.addEventListener('click', () => window.print());
  }

  // Wire cancel buttons in judge signups section
  container.querySelectorAll('[data-cancel-signup]').forEach(btn => {
    btn.addEventListener('click', async () => {
      const signupId = btn.getAttribute('data-cancel-signup');
      const sessionId = btn.getAttribute('data-session-id');
      await apiDelete('/sessions/' + encodeURIComponent(sessionId) + '/signups/' + encodeURIComponent(signupId));
      await renderJudgeSchedule(container, { user, initialQuery: searchInput.value });
    });
  });

  // --- Debounced search for open judge slots ---
  let searchTimeout = null;
  const searchInput = container.querySelector('#judge-event-search');
  const resultsDiv = container.querySelector('#judge-search-results');
  const msgDiv = container.querySelector('#judge-search-msg');

  async function refreshJudgeSections() {
    await renderJudgeSchedule(container, { user, initialQuery: searchInput.value });
  }

  searchInput.addEventListener('input', () => {
    clearTimeout(searchTimeout);
    searchTimeout = setTimeout(async () => {
      const query = searchInput.value.trim();
      if (!query) {
        resultsDiv.innerHTML = '<p>Type to search for open judge slots.</p>';
        return;
      }
      msgDiv.textContent = 'Searching…';
      try {
        const sessions = await apiGet('/sessions?onlyOpenJudgeSlots=true&q=' + encodeURIComponent(query));
        if (!sessions.length) {
          resultsDiv.innerHTML = '<p>No open judge slots found.</p>';
          msgDiv.textContent = '';
          return;
        }
        let rHtml = '';
        for (const s of sessions) {
          const openSlots = (s.timeSlots || []).filter(sl => (sl.judgeRemaining ?? 0) > 0);
          if (!openSlots.length) continue;
          rHtml += `<div class="search-result-card"><h3>${esc(s.name)}</h3>` +
            `<p>Event: ${esc(s.eventName)} | State: ${esc(s.stateName)} | Location: ${esc(s.location ?? '')}</p>`;
          for (const sl of openSlots) {
            rHtml += '<div class="slot-row">' +
              `<span>${fmtDate(sl.startsAt)} – ${fmtDate(sl.endsAt)}</span> ` +
              `<span>Room: ${esc(sl.room ?? '')}</span> ` +
              `<strong>${sl.judgeRemaining} slot(s) available</strong>` +
              `<button class="btn-primary" data-signup-session="${esc(String(s.id))}" ` +
              `data-slot-id="${esc(String(sl.id))}">Sign Up for This Slot</button></div>`;
          }
          rHtml += '</div>';
        }
        resultsDiv.innerHTML = rHtml || '<p>No open judge slots found.</p>';
        msgDiv.textContent = '';

        // Wire sign-up buttons
        resultsDiv.querySelectorAll('[data-signup-session]').forEach(btn => {
          btn.addEventListener('click', async () => {
            const sid = btn.getAttribute('data-signup-session');
            const slotId = Number(btn.getAttribute('data-slot-id'));
            await apiPost('/sessions/' + encodeURIComponent(sid) + '/signups', {
              role: 'JUDGE',
              timeSlotId: slotId
            });
            msgDiv.textContent = 'Signed up successfully!';
            await refreshJudgeSections();
          });
        });
      } catch (err) {
        msgDiv.textContent = 'Search failed: ' + esc(err.message || String(err));
      }
    }, 300);
  });

  // Run initial search if initialQuery is provided
  if (initialQuery) {
    searchInput.dispatchEvent(new Event('input'));
  }
}
