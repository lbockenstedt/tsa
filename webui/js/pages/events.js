import { apiGet, apiPost, apiPatch, apiDelete, esc, fmtDate, levelLabel, toIsoLocal } from '../api.js';
import { mountSampleBanner } from '../sample_panel.js';

export async function renderEvents(container, { user, navigate }) {
  const [states, events, sessions] = await Promise.all([
    apiGet('/states'),
    apiGet('/events'),
    apiGet('/sessions'),
  ]);

  const stateOptions = '<option value="">All states</option>' + states.map(state => `<option value="${state.id}">${esc(state.name)}</option>`).join('');
  const levelOptions = ['All levels', 'STATE', 'REGIONAL', 'CHAPTER', 'NATIONAL'].map(level => `<option value="${level}">${esc(level)}</option>`).join('');
  const sessionTypeOptions = ['All types', 'COMPETITION', 'INTERVIEW'].map(type => `<option value="${type}">${esc(type)}</option>`).join('');

  const filterBar = `
    <div class="filter-bar">
      <input type="search" id="session-search" placeholder="Search competitions & interviews (e.g. Graphics Design)...">
      <label><input type="checkbox" id="only-open-judge"> Only show sessions with open judge slots</label>
      <select id="state-filter">${stateOptions}</select>
      <select id="level-filter">${levelOptions}</select>
      <select id="session-type-filter">${sessionTypeOptions}</select>
    </div>
  `;

  const adminButtons = user.role === 'ADMIN' ? `
    <div class="admin-buttons">
      <button id="new-event-btn">+ New Event (State/Regional)</button>
      <button id="new-session-btn">+ New Competition / Interview Session</button>
    </div>
  ` : '';

  const onboardingCard = user.isSuperAdmin && states.length === 0 ? `
    <div class="onboarding-card">
      <p>No states configured yet. Start by creating a State (e.g. Kansas, Missouri) on the <a href="#/admin/states">States page</a>.</p>
    </div>
  ` : '';

  function renderEventCards(eventsToRender, { searchQuery = '', onlyOpenJudge = false } = {}) {
    return eventsToRender.map(event => {
      const eventSessions = sessions.filter(session => session.eventId === event.id);
      const eventMatchesSearch = !searchQuery ||
        (event.name || '').toLowerCase().includes(searchQuery) ||
        (event.description || '').toLowerCase().includes(searchQuery) ||
        (event.details || '').toLowerCase().includes(searchQuery) ||
        (event.location || '').toLowerCase().includes(searchQuery);

      const filteredSessions = eventSessions.filter(session => {
        const matchesSearch = eventMatchesSearch ||
          (session.name || '').toLowerCase().includes(searchQuery) ||
          (session.description || '').toLowerCase().includes(searchQuery) ||
          (session.details || '').toLowerCase().includes(searchQuery) ||
          (session.location || '').toLowerCase().includes(searchQuery);
        const matchesOpenJudge = !onlyOpenJudge || (session.status === 'OPEN' && session.openJudgeSlots > 0);
        return matchesSearch && matchesOpenJudge;
      });

      if (onlyOpenJudge && filteredSessions.length === 0) return '';
      if (searchQuery && !eventMatchesSearch && filteredSessions.length === 0) return '';

      const sessionsList = filteredSessions.map(session => {
        const sessionType = session.sessionType === 'INTERVIEW' ? 'Interview (1 per slot)' : 'Competition';
        const participationMode = session.participationMode === 'BOTH' ? 'Individual/Team' : session.participationMode;
        const status = session.status || 'OPEN';
        const timeSlots = (session.timeSlots || [])
          .filter(sl => sl.judgeRemaining > 0)
          .map(sl => `<div>${fmtDate(sl.startsAt)} – ${fmtDate(sl.endsAt)}, Room: ${esc(sl.room)}, ${sl.judgeRemaining} judge slot(s) open</div>`)
          .join('');
        return `
          <li>
            <a href="#/sessions/${session.id}">${esc(session.name)} (${sessionType})</a>
            ${(session.category || 'PUBLIC') === 'RESTRICTED' ? '<span class="badge restricted">Restricted (Admin Only)</span>' : ''}
            <span class="badge">${esc(participationMode)}</span>
            <span class="badge">${esc(status)}</span>
            ${timeSlots}
          </li>
        `;
      }).join('');

      const catBadge = (event.category || 'PUBLIC') === 'RESTRICTED'
        ? '<span class="badge restricted">Restricted (Admin Only)</span>'
        : '<span class="badge">Public</span>';

      const adminControls = user.role === 'ADMIN' ? `
        <a class="btn btn-small secondary" href="#/admin/documents/${event.id}">Documents</a>
        <button type="button" data-edit-event="${event.id}">Edit</button>
        <button type="button" data-delete-event="${event.id}">Delete</button>
        <div class="inline-edit-form" data-inline-edit-event="${event.id}" style="display:none;">
          <label for="inline-event-desc-${event.id}">Short Description:</label>
          <input type="text" id="inline-event-desc-${event.id}" maxlength="250" value="${esc(event.description || '')}">
          <label for="inline-event-details-${event.id}">Details:</label>
          <textarea id="inline-event-details-${event.id}" rows="5">${esc(event.details || '')}</textarea>
          <div class="inline-edit-actions">
            <button type="button" data-save-event="${event.id}">Save</button>
            <button type="button" class="secondary" data-cancel-edit-event="${event.id}">Cancel</button>
          </div>
          <div class="inline-edit-error" data-inline-edit-error="${event.id}"></div>
        </div>
      ` : '';

      return `
        <div class="event-card">
          <h3>${esc(event.name)} (${levelLabel(event.level)}) ${catBadge}</h3>
          <p>Location: ${esc(event.location)}</p>
          <p>Dates: ${fmtDate(event.startsAt)} to ${fmtDate(event.endsAt)}</p>
          ${event.description ? `<p class="event-short-desc">${esc(event.description)}</p>` : ''}
          ${event.details ? `<div class="event-details">${esc(event.details)}</div>` : ''}
          ${adminControls}
          <ul>${sessionsList}</ul>
        </div>
      `;
    }).join('');
  }

  function wireEventCardActions() {
    container.querySelectorAll('[data-delete-event]').forEach(button => {
      button.addEventListener('click', async () => {
        const eventId = button.getAttribute('data-delete-event');
        if (confirm('Are you sure you want to delete this event?')) {
          await apiDelete(`/events/${eventId}`);
          renderEvents(container, { user, navigate });
        }
      });
    });

    container.querySelectorAll('[data-edit-event]').forEach(button => {
      button.addEventListener('click', () => {
        const eventId = button.getAttribute('data-edit-event');
        const form = container.querySelector(`[data-inline-edit-event="${eventId}"]`);
        if (form) {
          form.style.display = form.style.display === 'none' ? 'block' : 'none';
        }
      });
    });

    container.querySelectorAll('[data-cancel-edit-event]').forEach(button => {
      button.addEventListener('click', () => {
        const eventId = button.getAttribute('data-cancel-edit-event');
        const form = container.querySelector(`[data-inline-edit-event="${eventId}"]`);
        if (form) {
          form.style.display = 'none';
        }
      });
    });

    container.querySelectorAll('[data-save-event]').forEach(button => {
      button.addEventListener('click', async () => {
        const eventId = button.getAttribute('data-save-event');
        const descInput = container.querySelector(`#inline-event-desc-${eventId}`);
        const detailsInput = container.querySelector(`#inline-event-details-${eventId}`);
        const errorDiv = container.querySelector(`[data-inline-edit-error="${eventId}"]`);

        try {
          await apiPatch(`/events/${eventId}`, {
            description: descInput.value.trim(),
            details: detailsInput.value.trim()
          });
          renderEvents(container, { user, navigate });
        } catch (error) {
          errorDiv.textContent = error.message || 'Failed to save changes. Please try again.';
        }
      });
    });
  }

  container.innerHTML = `
    <div id="sample-banner-host"></div>
    ${filterBar}
    ${adminButtons}
    ${onboardingCard}
    <div class="event-list">
      ${renderEventCards(events)}
    </div>
  `;

  mountSampleBanner(container.querySelector('#sample-banner-host'), {
    user,
    onChange: () => renderEvents(container, { user, navigate }),
  });

  document.getElementById('state-filter').addEventListener('change', () => filterEvents());
  document.getElementById('level-filter').addEventListener('change', () => filterEvents());
  document.getElementById('session-type-filter').addEventListener('change', () => filterEvents());
  document.getElementById('session-search').addEventListener('input', () => filterEvents());
  document.getElementById('only-open-judge').addEventListener('change', () => filterEvents());

  wireEventCardActions();

  document.getElementById('new-event-btn')?.addEventListener('click', () => navigate('#/admin/event-new'));
  document.getElementById('new-session-btn')?.addEventListener('click', () => navigate('#/admin/session-new'));

  function filterEvents() {
    const searchQuery = document.getElementById('session-search').value.trim().toLowerCase();
    const onlyOpenJudge = document.getElementById('only-open-judge').checked;
    const stateFilter = document.getElementById('state-filter').value;
    const levelFilter = document.getElementById('level-filter').value;
    const sessionTypeFilter = document.getElementById('session-type-filter').value;

    const filteredEvents = events.filter(event => {
      const matchesState = !stateFilter || stateFilter === 'All states' || event.stateId === Number(stateFilter);
      const matchesLevel = !levelFilter || levelFilter === 'All levels' || event.level === levelFilter;
      const eventSessions = sessions.filter(session => session.eventId === event.id);
      const matchesSessionType = !sessionTypeFilter || sessionTypeFilter === 'All types' || eventSessions.some(session => session.sessionType === sessionTypeFilter);

      return matchesState && matchesLevel && matchesSessionType;
    });

    container.querySelector('.event-list').innerHTML = renderEventCards(filteredEvents, { searchQuery, onlyOpenJudge });
    wireEventCardActions();
  }
}

export async function renderAdminEventCreate(container, { user, navigate }) {
  const states = user.isSuperAdmin ? await apiGet('/states') : [{ id: user.stateId, name: user.stateName }];
  const stateOptions = states.map(state => `<option value="${state.id}">${esc(state.name)} (${esc(state.code)})</option>`).join('');

  const form = `
    <form id="event-create-form">
      <label for="state-id">State:</label>
      <select id="state-id" ${user.isSuperAdmin ? '' : 'disabled'}>${stateOptions}</select>
      <label for="event-name">Event Name:</label>
      <input type="text" id="event-name" required>
      <label for="event-level">Level:</label>
      <select id="event-level" required>
        <option value="STATE">State Event</option>
        <option value="REGIONAL">Regional Event</option>
        <option value="CHAPTER">Chapter Event</option>
        <option value="NATIONAL">National Event</option>
      </select>
      <label for="event-category">Event Category:</label>
      <select id="event-category" required>
        <option value="PUBLIC">Public — Anyone can browse &amp; sign up</option>
        <option value="RESTRICTED">Restricted — Admin only (hidden from public &amp; judges)</option>
      </select>
      <label for="event-location">Location:</label>
      <input type="text" id="event-location" required>
      <label for="event-description">Short Description:</label>
      <input type="text" id="event-description" maxlength="250" placeholder="Brief summary shown on event cards">
      <label for="event-details">Details:</label>
      <textarea id="event-details" rows="5" placeholder="Full event details, schedule notes, parking, instructions..."></textarea>
      <label for="event-starts">Starts:</label>
      <input type="datetime-local" id="event-starts" required>
      <label for="event-ends">Ends:</label>
      <input type="datetime-local" id="event-ends" required>
      <button type="submit">Create Event</button>
      <div id="event-err" class="alert alert-error"></div>
    </form>
  `;

  container.innerHTML = form;

  document.getElementById('event-create-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const stateId = document.getElementById('state-id').value;
    const name = document.getElementById('event-name').value;
    const level = document.getElementById('event-level').value;
    const category = document.getElementById('event-category').value;
    const location = document.getElementById('event-location').value;
    const description = document.getElementById('event-description').value.trim();
    const details = document.getElementById('event-details').value.trim();
    const startsVal = document.getElementById('event-starts').value;
    const endsVal = document.getElementById('event-ends').value;

    const event = {
      stateId: Number(stateId),
      name,
      level,
      category,
      location,
      description,
      details,
      startsAt: toIsoLocal(startsVal),
      endsAt: toIsoLocal(endsVal),
    };

    try {
      await apiPost('/events', event);
      navigate('#/events');
    } catch (error) {
      document.getElementById('event-err').textContent = 'Failed to create event. Please try again.';
    }
  });
}

export async function renderAdminSessionCreate(container, { user, navigate }) {
  const events = await apiGet('/events');
  const eventOptions = events.map(event => `<option value="${event.id}">${esc(event.stateName)} — ${esc(event.name)} (${levelLabel(event.level)})</option>`).join('');

  const form = `
    <form id="session-create-form">
      <label for="parent-event">Parent Event:</label>
      <select id="parent-event" required>${eventOptions}</select>
      <label for="session-name">Session Name:</label>
      <input type="text" id="session-name" required>
      <label for="session-description">Short Description:</label>
      <input type="text" id="session-description" maxlength="250" placeholder="Brief summary of this competition/interview">
      <label for="session-details">Details:</label>
      <textarea id="session-details" rows="5" placeholder="Full judging criteria, rules overview, room notes..."></textarea>
      <label for="session-location">Location:</label>
      <input type="text" id="session-location" required>
      <label for="session-starts">Starts:</label>
      <input type="datetime-local" id="session-starts" required>
      <label for="session-ends">Ends:</label>
      <input type="datetime-local" id="session-ends" required>
      <label for="session-signups-close">Signups Close:</label>
      <input type="datetime-local" id="session-signups-close" required>
      <label for="session-type">Session Type:</label>
      <select id="session-type" required>
        <option value="COMPETITION">Competition</option>
        <option value="INTERVIEW">Interview</option>
      </select>
      <label for="session-category">Event Category:</label>
      <select id="session-category" required>
        <option value="PUBLIC">Public — Anyone can browse &amp; sign up</option>
        <option value="RESTRICTED">Restricted — Admin only (hidden from public &amp; judges)</option>
      </select>
      <label for="participation-mode">Participation Mode:</label>
      <select id="participation-mode" required>
        <option value="BOTH">Individual/Team</option>
        <option value="INDIVIDUAL">Individual</option>
        <option value="TEAM">Team</option>
      </select>
      <label for="max-team-size">Max Team Size:</label>
      <input type="number" id="max-team-size" min="1" value="4" required>
      <div id="time-slots">
        <h4>Time Slots / Interview Windows</h4>
        <button type="button" id="add-time-slot">Add Time Slot</button>
        <ul id="time-slots-list"></ul>
        <div id="interview-window-generator">
          <h5>Quick Interview Window Generator</h5>
          <label for="start-time">Start:</label>
          <input type="datetime-local" id="start-time">
          <label for="end-time">End:</label>
          <input type="datetime-local" id="end-time">
          <label for="interval-minutes">Interval Minutes:</label>
          <input type="number" id="interval-minutes" min="1" value="15">
          <label for="judge-slots-per-window">Judge Slots per Window:</label>
          <input type="number" id="judge-slots-per-window" min="0" value="2">
          <button type="button" id="generate-interview-windows">Generate Windows</button>
        </div>
      </div>
      <button type="submit">Create Session</button>
      <div id="session-err" class="alert alert-error"></div>
    </form>
  `;

  container.innerHTML = form;

  function toLocalInputValue(date) {
    const pad = (n) => String(n).padStart(2, '0');
    return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
  }

  function addTimeSlot({ room = 'Room 101', startsAt = '', endsAt = '', capacity = 10, judgeCapacity = 2 } = {}) {
    const sessionType = document.getElementById('session-type').value;
    const isInterview = sessionType === 'INTERVIEW';
    const list = document.getElementById('time-slots-list');
    const li = document.createElement('li');
    li.className = 'slot-row';
    li.innerHTML = `
      <input type="text" class="slot-room" placeholder="Room" value="${esc(room)}" required>
      <input type="datetime-local" class="slot-start" value="${esc(startsAt)}" required>
      <input type="datetime-local" class="slot-end" value="${esc(endsAt)}" required>
      <label>Competitor Cap <input type="number" class="slot-capacity" min="1" value="${isInterview ? 1 : capacity}" ${isInterview ? 'readonly' : ''} required></label>
      <label>Judge Slots <input type="number" class="slot-judge-cap" min="0" value="${judgeCapacity}" required></label>
      <button type="button" class="btn btn-small slot-remove">Remove</button>
    `;
    li.querySelector('.slot-remove').addEventListener('click', () => li.remove());
    list.appendChild(li);
  }

  document.getElementById('session-create-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const errBox = document.getElementById('session-err');
    errBox.textContent = '';
    const eventId = parseInt(document.getElementById('parent-event').value, 10);
    const name = document.getElementById('session-name').value.trim();
    const description = document.getElementById('session-description').value.trim();
    const details = document.getElementById('session-details').value.trim();
    const location = document.getElementById('session-location').value.trim();
    const startsAt = toIsoLocal(document.getElementById('session-starts').value);
    const endsAt = toIsoLocal(document.getElementById('session-ends').value);
    const signupClosesAt = toIsoLocal(document.getElementById('session-signups-close').value);
    const sessionType = document.getElementById('session-type').value;
    const participationMode = document.getElementById('participation-mode').value;
    const maxTeamSize = parseInt(document.getElementById('max-team-size').value, 10) || 4;

    const timeSlots = Array.from(document.querySelectorAll('#time-slots-list li.slot-row')).map((li) => ({
      room: li.querySelector('.slot-room').value.trim() || 'Main',
      startsAt: toIsoLocal(li.querySelector('.slot-start').value),
      endsAt: toIsoLocal(li.querySelector('.slot-end').value),
      capacity: sessionType === 'INTERVIEW' ? 1 : (parseInt(li.querySelector('.slot-capacity').value, 10) || 1),
      judgeCapacity: parseInt(li.querySelector('.slot-judge-cap').value, 10) || 0,
    }));

    if (timeSlots.length === 0) {
      errBox.textContent = 'Add at least one time slot before creating the session.';
      return;
    }

    const session = {
      eventId,
      name,
      description,
      details,
      location,
      startsAt,
      endsAt,
      signupClosesAt,
      sessionType,
      category: document.getElementById('session-category').value,
      participationMode,
      maxTeamSize,
      timeSlots,
    };

    try {
      await apiPost('/sessions', session);
      navigate('events');
    } catch (error) {
      errBox.textContent = error.message || 'Failed to create session. Please try again.';
    }
  });

  document.getElementById('session-type').addEventListener('change', () => updateSessionType());
  document.getElementById('participation-mode').addEventListener('change', () => updateParticipationMode());

  document.getElementById('add-time-slot').addEventListener('click', () => addTimeSlot());
  document.getElementById('generate-interview-windows').addEventListener('click', () => generateInterviewWindows());

  function updateSessionType() {
    const isInterview = document.getElementById('session-type').value === 'INTERVIEW';
    document.querySelectorAll('#time-slots-list .slot-capacity').forEach((inp) => {
      if (isInterview) {
        inp.value = 1;
        inp.readOnly = true;
      } else {
        inp.readOnly = false;
      }
    });
  }

  function updateParticipationMode() {
    const participationMode = document.getElementById('participation-mode').value;
    const maxTeamSizeInput = document.getElementById('max-team-size');
    maxTeamSizeInput.disabled = participationMode === 'INDIVIDUAL';
    if (participationMode === 'INDIVIDUAL') {
      maxTeamSizeInput.value = 1;
    }
  }

  function generateInterviewWindows() {
    const startTime = document.getElementById('start-time').value;
    const endTime = document.getElementById('end-time').value;
    const intervalMinutes = parseInt(document.getElementById('interval-minutes').value, 10);
    const judgeSlotsPerWindow = parseInt(document.getElementById('judge-slots-per-window').value, 10) || 0;

    if (startTime && endTime && intervalMinutes > 0) {
      const start = new Date(startTime);
      const end = new Date(endTime);
      const interval = intervalMinutes * 60 * 1000;
      let cursor = new Date(start.getTime());

      while (cursor < end) {
        const slotEnd = new Date(cursor.getTime() + interval);
        if (slotEnd <= end) {
          addTimeSlot({
            room: 'Interview Room',
            startsAt: toLocalInputValue(cursor),
            endsAt: toLocalInputValue(slotEnd),
            capacity: 1,
            judgeCapacity: judgeSlotsPerWindow,
          });
        }
        cursor = slotEnd;
      }
    }
  }
}
