import { apiGet, apiPost, apiPatch, apiDelete, esc, fmtDate, levelLabel, toIsoLocal, showConfirmModal } from '../api.js';
import { attachClickOutsideAutosave, showUndoToast } from '../autosave_undo.js';
import { mountSampleBanner } from '../sample_panel.js';

export async function renderEvents(container, { user, navigate }) {
  const [states, conferences, events] = await Promise.all([
    apiGet('/states'),
    apiGet('/conferences'),
    apiGet('/events'),
  ]);

  const stateOptions = '<option value="">All states</option>' + states.map(state => `<option value="${state.id}">${esc(state.name)}</option>`).join('');
  const levelOptions = ['All levels', 'HS', 'MS'].map(level => `<option value="${level}">${esc(level)}</option>`).join('');
  const eventTypeOptions = ['All types', 'COMPETITION', 'INTERVIEW', 'VIRTUAL'].map(type => `<option value="${type}">${esc(type)}</option>`).join('');

  const filterBar = `
    <div class="filter-bar">
      <input type="search" id="event-search" placeholder="Search competitions & interviews (e.g. Graphics Design)...">
      <label><input type="checkbox" id="only-open-judge"> Only show events with open judge slots</label>
      <select id="state-filter">${stateOptions}</select>
      <select id="level-filter">${levelOptions}</select>
      <select id="event-type-filter">${eventTypeOptions}</select>
    </div>
  `;

  const pageHeader = `
    <div class="page-header-row">
      <h2>Conferences &amp; Events</h2>
      ${user.role === 'ADMIN' ? `
        <div class="actions-right">
          <button type="button" id="new-conference-btn">+ New Conference (State/Regional)</button>
          <button type="button" id="new-event-btn">+ New Competition / Interview Event</button>
          <button type="button" class="btn-small secondary" onclick="window.location.href='/api/conferences/export.csv'">Export CSV</button>
          <button type="button" class="btn btn-small secondary" id="import-csv-btn">Import CSV</button>
          <input type="file" id="import-csv-file" accept=".csv" style="display:none;">
        </div>
      ` : ''}
    </div>
  `;

  const onboardingCard = user.isSuperAdmin && states.length === 0 ? `
    <div class="card">
      <p style="margin:0;">No states configured yet. Start by creating a State (e.g. Kansas, Missouri) on the <a href="#/admin/states">States page</a>.</p>
    </div>
  ` : '';

  const conferencesById = new Map(conferences.map(ev => [String(ev.id), ev]));
  const activeInlineCleanups = new Map();

  function clearAllInlineCleanups() {
    for (const fn of activeInlineCleanups.values()) fn();
    activeInlineCleanups.clear();
  }

  function renderEventCards(conferencesToRender, { searchQuery = '', onlyOpenJudge = false } = {}) {
    return conferencesToRender.map(conference => {
      const conferenceSessions = events.filter(event => event.conferenceId === conference.id);
      const conferenceMatchesSearch = !searchQuery ||
        (conference.name || '').toLowerCase().includes(searchQuery) ||
        (conference.description || '').toLowerCase().includes(searchQuery) ||
        (conference.details || '').toLowerCase().includes(searchQuery) ||
        (conference.location || '').toLowerCase().includes(searchQuery);

      const filteredSessions = conferenceSessions.filter(event => {
        const matchesSearch = conferenceMatchesSearch ||
          (event.name || '').toLowerCase().includes(searchQuery) ||
          (event.description || '').toLowerCase().includes(searchQuery) ||
          (event.details || '').toLowerCase().includes(searchQuery) ||
          (event.location || '').toLowerCase().includes(searchQuery);
        const matchesOpenJudge = !onlyOpenJudge || (event.status === 'OPEN' && event.openJudgeSlots > 0);
        return matchesSearch && matchesOpenJudge;
      });

      if (onlyOpenJudge && filteredSessions.length === 0) return '';
      if (searchQuery && !conferenceMatchesSearch && filteredSessions.length === 0) return '';

      const eventsList = filteredSessions.map(event => {
        const eventType = event.eventType === 'INTERVIEW' ? 'Interview (1 per slot)' : (event.eventType === 'VIRTUAL' ? 'Virtual' : 'Competition');
        const participationMode = event.participationMode === 'BOTH' ? 'Individual/Team' : event.participationMode;
        const status = event.status || 'OPEN';
        const timeSlots = (event.timeSlots || [])
          .filter(sl => sl.judgeRemaining > 0)
          .map(sl => `<div>${fmtDate(sl.startsAt)} – ${fmtDate(sl.endsAt)}, Room: ${esc(sl.room)}, ${sl.judgeRemaining} judge slot(s) open</div>`)
          .join('');
        return `
          <li>
            <a href="#/events/${event.id}">${esc(event.name)} (${eventType})</a>
            ${(event.category || 'PUBLIC') === 'RESTRICTED' ? '<span class="badge restricted">Restricted (Admin Only)</span>' : ''}
            <span class="badge">${esc(participationMode)}</span>
            <span class="badge">${esc(status)}</span>
            ${timeSlots}
          </li>
        `;
      }).join('');

      const catBadge = (conference.category || 'PUBLIC') === 'RESTRICTED'
        ? '<span class="badge restricted">Restricted (Admin Only)</span>'
        : '<span class="badge">Public</span>';

      const adminButtonsHtml = user.role === 'ADMIN' ? `
        <div class="actions-right">
          <a class="btn btn-small secondary" href="#/admin/documents/${conference.id}">Documents</a>
          <button type="button" class="btn-small secondary" data-edit-conference="${conference.id}">Edit</button>
          <button type="button" class="btn-small danger" data-delete-conference="${conference.id}">Delete</button>
        </div>
      ` : '';

      const adminFormHtml = user.role === 'ADMIN' ? `
        <div class="inline-edit-form" data-inline-edit-conference="${conference.id}" style="display:none;">
          <label for="inline-conference-desc-${conference.id}">Short Description:</label>
          <input type="text" id="inline-conference-desc-${conference.id}" maxlength="250" value="${esc(conference.description || '')}">
          <label for="inline-conference-details-${conference.id}">Details:</label>
          <textarea id="inline-conference-details-${conference.id}" class="email-body-textarea" rows="6">${esc(conference.details || '')}</textarea>
          <div class="inline-edit-actions">
            <button type="button" data-save-conference="${conference.id}">Save</button>
            <button type="button" class="secondary" data-cancel-edit-conference="${conference.id}">Cancel</button>
          </div>
          <div class="inline-edit-error" data-inline-edit-error="${conference.id}"></div>
        </div>
      ` : '';

      return `
        <div class="conference-card">
          <div class="card-header-row">
            <div>
              <h3>${esc(conference.name)} (${levelLabel(conference.level)}) ${catBadge}</h3>
              <div class="meta">${esc(conference.location || '—')} · ${fmtDate(conference.startsAt)} to ${fmtDate(conference.endsAt)}</div>
            </div>
            ${adminButtonsHtml}
          </div>
          ${conference.description ? `<p class="conference-short-desc">${esc(conference.description)}</p>` : ''}
          ${conference.details ? `<div class="conference-details">${esc(conference.details)}</div>` : ''}
          ${adminFormHtml}
          <ul>${eventsList}</ul>
        </div>
      `;
    }).join('');
  }

  function wireEventCardActions() {
    clearAllInlineCleanups();

    container.querySelectorAll('[data-delete-conference]').forEach(button => {
      button.addEventListener('click', async () => {
        const conferenceId = button.getAttribute('data-delete-conference');
        if (await showConfirmModal('Are you sure you want to delete this conference?', { title: 'Delete Conference', confirmText: 'Delete' })) {
          clearAllInlineCleanups();
          await apiDelete(`/conferences/${conferenceId}`);
          renderEvents(container, { user, navigate });
        }
      });
    });

    async function saveEventInline(conferenceId, { fromAutosave = false } = {}) {
      const descInput = container.querySelector(`#inline-conference-desc-${conferenceId}`);
      const detailsInput = container.querySelector(`#inline-conference-details-${conferenceId}`);
      const errorDiv = container.querySelector(`[data-inline-edit-error="${conferenceId}"]`);
      const prevEv = conferencesById.get(String(conferenceId));
      const prevSnap = { description: prevEv?.description || '', details: prevEv?.details || '' };
      const nextPayload = { description: descInput.value.trim(), details: detailsInput.value.trim() };

      try {
        clearAllInlineCleanups();
        await apiPatch(`/conferences/${conferenceId}`, nextPayload);
        await renderEvents(container, { user, navigate });
        showUndoToast({
          message: fromAutosave ? `Auto-saved "${prevEv?.name || 'conference'}".` : `Updated "${prevEv?.name || 'conference'}".`,
          onUndo: async () => {
            await apiPatch(`/conferences/${conferenceId}`, prevSnap);
            await renderEvents(container, { user, navigate });
          },
        });
      } catch (error) {
        if (errorDiv) errorDiv.textContent = error.message || 'Failed to save changes. Please try again.';
      }
    }

    container.querySelectorAll('[data-edit-conference]').forEach(button => {
      button.addEventListener('click', () => {
        const conferenceId = button.getAttribute('data-edit-conference');
        const form = container.querySelector(`[data-inline-edit-conference="${conferenceId}"]`);
        if (!form) return;
        const opening = form.style.display === 'none';
        if (activeInlineCleanups.has(conferenceId)) {
          activeInlineCleanups.get(conferenceId)();
          activeInlineCleanups.delete(conferenceId);
        }
        form.style.display = opening ? 'block' : 'none';
        if (opening) {
          const prevEv = conferencesById.get(String(conferenceId));
          const initialDesc = prevEv?.description || '';
          const initialDetails = prevEv?.details || '';
          const cleanup = attachClickOutsideAutosave(form, {
            ignoreSelector: `[data-edit-conference="${conferenceId}"]`,
            isDirty: () => {
              const d = container.querySelector(`#inline-conference-desc-${conferenceId}`)?.value.trim() || '';
              const dt = container.querySelector(`#inline-conference-details-${conferenceId}`)?.value.trim() || '';
              return d !== initialDesc.trim() || dt !== initialDetails.trim();
            },
            isValid: () => true,
            onSave: () => saveEventInline(conferenceId, { fromAutosave: true }),
            onClose: () => { form.style.display = 'none'; },
          });
          activeInlineCleanups.set(conferenceId, cleanup);
        }
      });
    });

    container.querySelectorAll('[data-cancel-edit-conference]').forEach(button => {
      button.addEventListener('click', () => {
        const conferenceId = button.getAttribute('data-cancel-edit-conference');
        if (activeInlineCleanups.has(conferenceId)) {
          activeInlineCleanups.get(conferenceId)();
          activeInlineCleanups.delete(conferenceId);
        }
        const form = container.querySelector(`[data-inline-edit-conference="${conferenceId}"]`);
        if (form) form.style.display = 'none';
      });
    });

    container.querySelectorAll('[data-save-conference]').forEach(button => {
      button.addEventListener('click', async () => {
        const conferenceId = button.getAttribute('data-save-conference');
        await saveEventInline(conferenceId, { fromAutosave: false });
      });
    });
  }

  container.innerHTML = `
    <div id="sample-banner-host"></div>
    ${pageHeader}
    ${filterBar}
    ${user.role === 'ADMIN' ? '<div id="import-result" class="alert" style="display:none;"></div>' : ''}
    ${onboardingCard}
    <div class="conference-list">
      ${renderEventCards(conferences)}
    </div>
  `;

  mountSampleBanner(container.querySelector('#sample-banner-host'), {
    user,
    onChange: () => renderEvents(container, { user, navigate }),
  });

  document.getElementById('state-filter').addEventListener('change', () => filterEvents());
  document.getElementById('level-filter').addEventListener('change', () => filterEvents());
  document.getElementById('event-type-filter').addEventListener('change', () => filterEvents());
  document.getElementById('event-search').addEventListener('input', () => filterEvents());
  document.getElementById('only-open-judge').addEventListener('change', () => filterEvents());

  wireEventCardActions();

  document.getElementById('new-conference-btn')?.addEventListener('click', () => navigate('#/admin/conference-new'));
  document.getElementById('new-event-btn')?.addEventListener('click', () => navigate('#/admin/event-new'));

  document.getElementById('import-csv-btn')?.addEventListener('click', () => {
    document.getElementById('import-csv-file')?.click();
  });

  document.getElementById('import-csv-file')?.addEventListener('change', async (conference) => {
    const file = conference.target.files && conference.target.files[0];
    if (!file) return;
    const formData = new FormData();
    formData.append('file', file);
    try {
      const response = await fetch('/api/conferences/import', {
        method: 'POST',
        credentials: 'include',
        body: formData,
      });
      const result = await response.json();
      if (!response.ok) {
        throw new Error(result.detail || 'Import failed');
      }
      await renderEvents(container, { user, navigate });
      const box = document.getElementById('import-result');
      if (box) {
        const lines = [`Imported ${result.created} conference(s).`];
        for (const item of result.errors || []) {
          lines.push(`Row ${item.row}: ${item.error}`);
        }
        box.innerHTML = lines.map(esc).join('<br>');
        box.style.display = 'block';
      }
    } catch (error) {
      const box = document.getElementById('import-result');
      if (box) {
        box.textContent = error.message || 'Import failed. Please try again.';
        box.style.display = 'block';
      }
    } finally {
      conference.target.value = '';
    }
  });

  function filterEvents() {
    const searchQuery = document.getElementById('event-search').value.trim().toLowerCase();
    const onlyOpenJudge = document.getElementById('only-open-judge').checked;
    const stateFilter = document.getElementById('state-filter').value;
    const levelFilter = document.getElementById('level-filter').value;
    const eventTypeFilter = document.getElementById('event-type-filter').value;

    const filteredEvents = conferences.filter(conference => {
      const matchesState = !stateFilter || stateFilter === 'All states' || conference.stateId === Number(stateFilter);
      const matchesLevel = !levelFilter || levelFilter === 'All levels' || conference.level === levelFilter;
      const conferenceSessions = events.filter(event => event.conferenceId === conference.id);
      const matchesSessionType = !eventTypeFilter || eventTypeFilter === 'All types' || conferenceSessions.some(event => event.eventType === eventTypeFilter);

      return matchesState && matchesLevel && matchesSessionType;
    });

    container.querySelector('.conference-list').innerHTML = renderEventCards(filteredEvents, { searchQuery, onlyOpenJudge });
    wireEventCardActions();
  }
}

export async function renderAdminEventCreate(container, { user, navigate }) {
  const states = user.isSuperAdmin ? await apiGet('/states') : [{ id: user.stateId, name: user.stateName }];
  const stateOptions = states.map(state => `<option value="${state.id}">${esc(state.name)} (${esc(state.code)})</option>`).join('');

  const form = `
    <h2>Create Conference / Conference</h2>
    <div class="card">
      <form id="conference-create-form">
        <p class="subtle" style="margin-top:0;margin-bottom:0.75rem;"><b style="color:var(--danger,#c62828);">*</b> is required</p>
        <div class="form-grid">
          <div>
            <label for="conference-name" style="display:block;margin-bottom:0.25rem;white-space:nowrap;">Conference Name <b style="color:var(--danger,#c62828);">*</b></label>
            <input type="text" id="conference-name" required>
          </div>
          <div>
            <label for="conference-location" style="display:block;margin-bottom:0.25rem;white-space:nowrap;">Location <b style="color:var(--danger,#c62828);">*</b></label>
            <input type="text" id="conference-location" required>
          </div>
          <div>
            <label for="conference-starts" style="display:block;margin-bottom:0.25rem;white-space:nowrap;">Starts <b style="color:var(--danger,#c62828);">*</b></label>
            <input type="datetime-local" id="conference-starts" required>
          </div>
          <div>
            <label for="conference-ends" style="display:block;margin-bottom:0.25rem;white-space:nowrap;">Ends <b style="color:var(--danger,#c62828);">*</b></label>
            <input type="datetime-local" id="conference-ends" required>
          </div>
        </div>
        <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:0.75rem;margin-top:0.75rem;">
          <div style="min-width:0;">
            <label for="state-id" style="display:block;margin-bottom:0.25rem;white-space:nowrap;">State <b style="color:var(--danger,#c62828);">*</b></label>
            <select id="state-id" ${user.isSuperAdmin ? '' : 'disabled'} style="width:100%;max-width:100%;box-sizing:border-box;">${stateOptions}</select>
          </div>
          <div style="min-width:0;">
            <label for="conference-level" style="display:block;margin-bottom:0.25rem;white-space:nowrap;">Level <b style="color:var(--danger,#c62828);">*</b></label>
            <select id="conference-level" required style="width:100%;max-width:100%;box-sizing:border-box;">
              <option value="HS">High School (HS)</option>
              <option value="MS">Middle School (MS)</option>
            </select>
          </div>
          <div style="min-width:0;">
            <label for="conference-category" style="display:block;margin-bottom:0.25rem;white-space:nowrap;">Conference Category <b style="color:var(--danger,#c62828);">*</b></label>
            <select id="conference-category" required style="width:100%;max-width:100%;box-sizing:border-box;">
              <option value="PUBLIC">Public — Anyone can browse &amp; signup</option>
              <option value="RESTRICTED">Restricted — Admin only (hidden from public &amp; judges)</option>
            </select>
          </div>
        </div>
        <div class="form-grid" style="margin-top:0.75rem;">
          <div class="span-full">
            <label for="conference-description">Short Description:</label>
            <input type="text" id="conference-description" maxlength="250" placeholder="Brief summary shown on conference cards">
          </div>
          <div class="span-full">
            <label for="conference-details">Details:</label>
            <textarea id="conference-details" class="email-body-textarea" rows="8" placeholder="Full conference details, schedule notes, parking, instructions..."></textarea>
          </div>
        </div>
        <div class="actions-right" style="margin-top:0.75rem;">
          <button type="submit">Create Conference</button>
        </div>
        <div id="conference-err" class="alert alert-error"></div>
      </form>
    </div>
  `;

  container.innerHTML = form;

  document.getElementById('conference-create-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const stateId = document.getElementById('state-id').value;
    const name = document.getElementById('conference-name').value;
    const level = document.getElementById('conference-level').value;
    const category = document.getElementById('conference-category').value;
    const location = document.getElementById('conference-location').value;
    const description = document.getElementById('conference-description').value.trim();
    const details = document.getElementById('conference-details').value.trim();
    const startsVal = document.getElementById('conference-starts').value;
    const endsVal = document.getElementById('conference-ends').value;

    const conference = {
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
      await apiPost('/conferences', conference);
      navigate('#/conferences');
    } catch (error) {
      document.getElementById('conference-err').textContent = 'Failed to create conference. Please try again.';
    }
  });
}

export async function renderAdminSessionCreate(container, { user, navigate }) {
  const conferences = await apiGet('/conferences');
  const conferenceOptions = conferences.map(conference => `<option value="${conference.id}">${esc(conference.stateName)} — ${esc(conference.name)} (${levelLabel(conference.level)})</option>`).join('');

  const form = `
    <h2>Create Competition / Interview Event</h2>
    <div class="card">
      <form id="event-create-form">
        <p class="subtle" style="margin-top:0;margin-bottom:0.75rem;"><b style="color:var(--danger,#c62828);">*</b> is required</p>
        <div class="form-grid">
          <div>
            <label for="event-name" style="display:block;margin-bottom:0.25rem;white-space:nowrap;">Event Name <b style="color:var(--danger,#c62828);">*</b></label>
            <input type="text" id="event-name" required>
          </div>
          <div>
            <label for="event-location" style="display:block;margin-bottom:0.25rem;white-space:nowrap;">Location <b style="color:var(--danger,#c62828);">*</b></label>
            <input type="text" id="event-location" required>
          </div>
          <div>
            <label for="event-starts" style="display:block;margin-bottom:0.25rem;white-space:nowrap;">Starts <b style="color:var(--danger,#c62828);">*</b></label>
            <input type="datetime-local" id="event-starts" required>
          </div>
          <div>
            <label for="event-ends" style="display:block;margin-bottom:0.25rem;white-space:nowrap;">Ends <b style="color:var(--danger,#c62828);">*</b></label>
            <input type="datetime-local" id="event-ends" required>
          </div>
          <div>
            <label for="event-signups-close" style="display:block;margin-bottom:0.25rem;white-space:nowrap;">Signups Close <b style="color:var(--danger,#c62828);">*</b></label>
            <input type="datetime-local" id="event-signups-close" required>
          </div>
          <div>
            <label for="max-team-size" style="display:block;margin-bottom:0.25rem;white-space:nowrap;">Max Team Size <b style="color:var(--danger,#c62828);">*</b></label>
            <input type="number" id="max-team-size" min="1" value="4" required>
          </div>
        </div>
        <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:0.75rem;margin-top:0.75rem;">
          <div style="min-width:0;">
            <label for="parent-conference" style="display:block;margin-bottom:0.25rem;white-space:nowrap;">Parent Conference <b style="color:var(--danger,#c62828);">*</b></label>
            <select id="parent-conference" required style="width:100%;max-width:100%;box-sizing:border-box;">${conferenceOptions}</select>
          </div>
          <div style="min-width:0;">
            <label for="event-level" style="display:block;margin-bottom:0.25rem;white-space:nowrap;">Level <b style="color:var(--danger,#c62828);">*</b></label>
            <select id="event-level" required style="width:100%;max-width:100%;box-sizing:border-box;">
              <option value="HS">High School (HS)</option>
              <option value="MS">Middle School (MS)</option>
            </select>
          </div>
          <div style="min-width:0;">
            <label for="event-category" style="display:block;margin-bottom:0.25rem;white-space:nowrap;">Category <b style="color:var(--danger,#c62828);">*</b></label>
            <select id="event-category" required style="width:100%;max-width:100%;box-sizing:border-box;">
              <option value="PUBLIC">Public — Anyone can browse &amp; signup</option>
              <option value="RESTRICTED">Restricted — Admin only (hidden from public &amp; judges)</option>
            </select>
          </div>
          <div style="min-width:0;">
            <label for="participation-mode" style="display:block;margin-bottom:0.25rem;white-space:nowrap;">Participation Mode <b style="color:var(--danger,#c62828);">*</b></label>
            <select id="participation-mode" required style="width:100%;max-width:100%;box-sizing:border-box;">
              <option value="BOTH">Individual/Team</option>
              <option value="INDIVIDUAL">Individual</option>
              <option value="TEAM">Team</option>
            </select>
          </div>
        </div>
        <div class="form-grid" style="margin-top:0.75rem;">
          <div class="span-full">
            <label for="event-description">Short Description:</label>
            <input type="text" id="event-description" maxlength="250" placeholder="Brief summary of this competition/interview">
          </div>
          <div class="span-full">
            <label for="event-details">Details:</label>
            <textarea id="event-details" class="email-body-textarea" rows="8" placeholder="Full judging criteria, rules overview, room notes..."></textarea>
          </div>
        </div>
        <div id="time-slots" class="doc-section">
          <div class="card-header-row">
            <h4>Time Slots / Interview Windows</h4>
            <div class="actions-right">
              <button type="button" class="btn-small secondary" id="add-time-slot">+ Add Time Slot</button>
            </div>
          </div>
          <ul id="time-slots-list"></ul>
          <div id="interview-window-generator" class="doc-add-form">
            <h5>Quick Interview Window Generator</h5>
            <div class="form-grid">
              <div><label for="start-time">Start:</label><input type="datetime-local" id="start-time"></div>
              <div><label for="end-time">End:</label><input type="datetime-local" id="end-time"></div>
              <div><label for="interval-minutes">Interval Minutes:</label><input type="number" id="interval-minutes" min="1" value="15"></div>
              <div><label for="judge-slots-per-window">Judge Slots per Window:</label><input type="number" id="judge-slots-per-window" min="0" value="2"></div>
            </div>
            <div class="actions-right" style="margin-top:0.65rem;">
              <button type="button" class="btn-small secondary" id="generate-interview-windows">Generate Windows</button>
            </div>
          </div>
        </div>
        <div class="actions-right" style="margin-top:0.85rem;">
          <button type="submit">Create Event</button>
        </div>
        <div id="event-err" class="alert alert-error"></div>
      </form>
    </div>
  `;

  container.innerHTML = form;

  function toLocalInputValue(date) {
    const pad = (n) => String(n).padStart(2, '0');
    return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
  }

  function addTimeSlot({ room = 'Room 101', startsAt = '', endsAt = '', capacity = 10, judgeCapacity = 2 } = {}) {
    const eventType = 'COMPETITION';
    const level = document.getElementById('event-level')?.value || 'HS';
    const isInterview = eventType === 'INTERVIEW';
    const list = document.getElementById('time-slots-list');
    const li = document.createElement('li');
    li.className = 'slot-row slot-row-item';
    li.innerHTML = `
      <div><label>Part <select class="slot-part"><option value="COMPETITION">Competition</option><option value="INTERVIEW">Interview</option><option value="VIRTUAL">Virtual</option></select></label></div>
      <div><label>Room <input type="text" class="slot-room" placeholder="Room" value="${esc(room)}" required></label></div>
      <div><label>Start <input type="datetime-local" class="slot-start" value="${esc(startsAt)}" required></label></div>
      <div><label>End <input type="datetime-local" class="slot-end" value="${esc(endsAt)}" required></label></div>
      <div><label>Competitor Cap <input type="number" class="slot-capacity" min="1" value="${isInterview ? 1 : capacity}" ${isInterview ? 'readonly' : ''} required></label></div>
      <div><label>Judge Slots <input type="number" class="slot-judge-cap" min="0" value="${judgeCapacity}" required></label></div>
      <div class="actions-right"><button type="button" class="btn btn-small danger slot-remove">Remove</button></div>
    `;
    li.querySelector('.slot-remove').addEventListener('click', () => li.remove());
    list.appendChild(li);
  }

  document.getElementById('event-create-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const errBox = document.getElementById('event-err');
    errBox.textContent = '';
    const conferenceId = parseInt(document.getElementById('parent-conference').value, 10);
    const name = document.getElementById('event-name').value.trim();
    const description = document.getElementById('event-description').value.trim();
    const details = document.getElementById('event-details').value.trim();
    const location = document.getElementById('event-location').value.trim();
    const startsAt = toIsoLocal(document.getElementById('event-starts').value);
    const endsAt = toIsoLocal(document.getElementById('event-ends').value);
    const signupClosesAt = toIsoLocal(document.getElementById('event-signups-close').value);
    const eventType = 'COMPETITION';
    const level = document.getElementById('event-level')?.value || 'HS';
    const participationMode = document.getElementById('participation-mode').value;
    const maxTeamSize = parseInt(document.getElementById('max-team-size').value, 10) || 4;

    const timeSlots = Array.from(document.querySelectorAll('#time-slots-list li.slot-row')).map((li) => ({
      part: li.querySelector('.slot-part')?.value || 'COMPETITION',
      room: li.querySelector('.slot-room').value.trim() || 'Main',
      startsAt: toIsoLocal(li.querySelector('.slot-start').value),
      endsAt: toIsoLocal(li.querySelector('.slot-end').value),
      capacity: eventType === 'INTERVIEW' ? 1 : (parseInt(li.querySelector('.slot-capacity').value, 10) || 1),
      judgeCapacity: parseInt(li.querySelector('.slot-judge-cap').value, 10) || 0,
    }));

    if (timeSlots.length === 0) {
      errBox.textContent = 'Add at least one time slot before creating the event.';
      return;
    }

    const event = {
      conferenceId,
      name,
      description,
      details,
      location,
      startsAt,
      endsAt,
      signupClosesAt,
      eventType,
      level,
      category: document.getElementById('event-category').value,
      participationMode,
      maxTeamSize,
      timeSlots,
    };

    try {
      await apiPost('/events', event);
      navigate('conferences');
    } catch (error) {
      errBox.textContent = error.message || 'Failed to create event. Please try again.';
    }
  });

  document.getElementById('participation-mode').addEventListener('change', () => updateParticipationMode());

  document.getElementById('add-time-slot').addEventListener('click', () => addTimeSlot());
  document.getElementById('generate-interview-windows').addEventListener('click', () => generateInterviewWindows());

  function updateSessionType() {
    const isInterview = false;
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
