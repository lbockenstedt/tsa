import { apiGet, apiPost, apiPatch, apiDelete, esc, fmtDate, levelLabel, toIsoLocal, formatEventName } from '../api.js';
import { attachClickOutsideAutosave, showUndoToast } from '../autosave_undo.js';
import { renderDocItemsHtml, renderAddDocFormHtml, wireAddDocForm } from './admin_email_docs.js';

function toLocalDatetimeInput(iso) {
    if (!iso) return '';
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return '';
    const pad = (n) => String(n).padStart(2, '0');
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export async function renderSessionDetail(container, { id, user, navigate }) {
    try {
        const [event, mySignups] = await Promise.all([
            apiGet('/events/' + id),
            apiGet('/events/me/signups').catch(() => []),
        ]);
        container.innerHTML = '';
        const isAdmin = user.role === 'ADMIN';
        const isJudge = user.role === 'JUDGE';
        const myActiveJudgeSignups = (Array.isArray(mySignups) ? mySignups : []).filter(
            s => Number(s.eventId) === Number(id) && s.role === 'JUDGE' && !['CANCELLED', 'WITHDRAWN'].includes(String(s.status || '').toUpperCase())
        );
        const alreadySignedUpSession = myActiveJudgeSignups.length > 0;

        // ── 1. Event Header Card ──────────────────────────────────────────────
        const headerCard = document.createElement('div');
        headerCard.className = 'card';
        headerCard.innerHTML = `
            <div class="card-header-row">
                <div>
                    <h2>${esc(formatEventName(event))}</h2>
                    <span class="badge">${esc(levelLabel(event.conferenceLevel || event.level || event.eventType))}</span>
                </div>
                ${user.role === 'ADMIN' ? `<div class="actions-right"><button type="button" class="btn btn-small secondary" data-toggle-edit-event="true">Edit Event</button></div>` : ''}
            </div>
            <div class="kv-grid">
                ${(event.conferenceName || event.conference) ? `<div class="kv-item"><strong>Conference:</strong> ${esc(event.conferenceName || event.conference?.name || event.conference)}</div>` : ''}
                ${(event.stateName || event.state) ? `<div class="kv-item"><strong>State:</strong> ${esc(event.stateName || event.state)}</div>` : ''}
                <div class="kv-item"><strong>Type:</strong> ${esc(event.eventType)}</div>
                <div class="kv-item"><strong>Mode:</strong> ${esc(event.participationMode)}</div>
                <div class="kv-item"><strong>Status:</strong> ${esc(event.status)}</div>
                <div class="kv-item"><strong>Location:</strong> ${esc(event.location || '—')}</div>
                <div class="kv-item span-full"><strong>Dates:</strong> ${fmtDate(event.startsAt)} – ${fmtDate(event.endsAt)}</div>
            </div>
            ${event.description ? `<p class="conference-short-desc"><strong>Short Description:</strong> ${esc(event.description)}</p>` : ''}
            ${event.details ? `<div class="conference-details"><strong>Details:</strong><div class="conference-details-body">${esc(event.details)}</div></div>` : ''}
            ${user.role === 'ADMIN' ? `
              <div class="inline-edit-form" data-inline-edit-event="true" style="display:none;">
                <div class="form-grid">
                  <div>
                    <label for="inline-event-name">Event Name:</label>
                    <input type="text" id="inline-event-name" value="${esc(event.name || '')}" required>
                  </div>
                  <div>
                    <label for="inline-event-location">Location:</label>
                    <input type="text" id="inline-event-location" value="${esc(event.location || '')}">
                  </div>
                  <div>
                    <label for="inline-event-max-team">Max Team Size:</label>
                    <input type="number" id="inline-event-max-team" min="1" max="20" value="${Number(event.maxTeamSize || 4)}">
                  </div>
                </div>
                <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:0.75rem;margin-top:0.75rem;">
                  <div style="min-width:0;">
                    <label for="inline-event-type" style="display:block;margin-bottom:0.25rem;white-space:nowrap;">Event Type:</label>
                    <select id="inline-event-type" style="width:100%;max-width:100%;box-sizing:border-box;">
                      <option value="COMPETITION" ${event.eventType === 'COMPETITION' ? 'selected' : ''}>Competition</option>
                      <option value="INTERVIEW" ${event.eventType === 'INTERVIEW' ? 'selected' : ''}>Interview</option>
                      <option value="VIRTUAL" ${event.eventType === 'VIRTUAL' ? 'selected' : ''}>Virtual</option>
                    </select>
                  </div>
                  <div style="min-width:0;">
                    <label for="inline-event-level" style="display:block;margin-bottom:0.25rem;white-space:nowrap;">Level:</label>
                    <select id="inline-event-level" style="width:100%;max-width:100%;box-sizing:border-box;">
                      <option value="HS" ${(event.level || 'HS') === 'HS' ? 'selected' : ''}>High School (HS)</option>
                      <option value="MS" ${event.level === 'MS' ? 'selected' : ''}>Middle School (MS)</option>
                    </select>
                  </div>
                  <div style="min-width:0;">
                    <label for="inline-event-mode" style="display:block;margin-bottom:0.25rem;white-space:nowrap;">Participation Mode:</label>
                    <select id="inline-event-mode" style="width:100%;max-width:100%;box-sizing:border-box;">
                      <option value="INDIVIDUAL" ${event.participationMode === 'INDIVIDUAL' ? 'selected' : ''}>Individual</option>
                      <option value="TEAM" ${event.participationMode === 'TEAM' ? 'selected' : ''}>Team</option>
                      <option value="BOTH" ${!event.participationMode || event.participationMode === 'BOTH' ? 'selected' : ''}>Both</option>
                    </select>
                  </div>
                  <div style="min-width:0;">
                    <label for="inline-event-status" style="display:block;margin-bottom:0.25rem;white-space:nowrap;">Status:</label>
                    <select id="inline-event-status" style="width:100%;max-width:100%;box-sizing:border-box;">
                      <option value="OPEN" ${event.status === 'OPEN' ? 'selected' : ''}>OPEN</option>
                      <option value="CLOSED" ${event.status === 'CLOSED' ? 'selected' : ''}>CLOSED</option>
                      <option value="ASSIGNED" ${event.status === 'ASSIGNED' ? 'selected' : ''}>ASSIGNED</option>
                    </select>
                  </div>
                  <div style="min-width:0;">
                    <label for="inline-event-category" style="display:block;margin-bottom:0.25rem;white-space:nowrap;">Category:</label>
                    <select id="inline-event-category" style="width:100%;max-width:100%;box-sizing:border-box;">
                      <option value="PUBLIC" ${(event.category || 'PUBLIC') === 'PUBLIC' ? 'selected' : ''}>PUBLIC</option>
                      <option value="RESTRICTED" ${event.category === 'RESTRICTED' ? 'selected' : ''}>RESTRICTED</option>
                    </select>
                  </div>
                </div>
                <label for="inline-event-desc">Short Description:</label>
                <input type="text" id="inline-event-desc" maxlength="250" value="${esc(event.description || '')}">
                <label for="inline-event-details">Details:</label>
                <textarea id="inline-event-details" class="email-body-textarea" rows="6">${esc(event.details || '')}</textarea>
                <div class="inline-edit-actions">
                  <button type="button" data-save-event="true">Save</button>
                  <button type="button" class="secondary" data-cancel-edit-event="true">Cancel</button>
                </div>
              </div>
            ` : ''}
            <div id="event-msg"></div>
        `;
        container.appendChild(headerCard);

        if (user.role === 'ADMIN') {
          const toggleBtn = headerCard.querySelector('[data-toggle-edit-event]');
          const editForm = headerCard.querySelector('[data-inline-edit-event]');
          let cleanupSessionAutosave = null;
          const prevSessionSnap = {
            name: event.name || '',
            location: event.location || '',
            eventType: event.eventType || 'COMPETITION',
            level: event.level || 'HS',
            participationMode: event.participationMode || 'BOTH',
            maxTeamSize: Number(event.maxTeamSize || 4),
            status: event.status || 'OPEN',
            category: event.category || 'PUBLIC',
            description: event.description || '',
            details: event.details || '',
          };

          async function saveSessionInline({ fromAutosave = false } = {}) {
            const msgDiv = headerCard.querySelector('#event-msg');
            const nextPayload = {
              name: headerCard.querySelector('#inline-event-name').value.trim(),
              location: headerCard.querySelector('#inline-event-location').value.trim(),
              eventType: headerCard.querySelector('#inline-event-type').value,
              level: headerCard.querySelector('#inline-event-level').value,
              participationMode: headerCard.querySelector('#inline-event-mode').value,
              maxTeamSize: Number(headerCard.querySelector('#inline-event-max-team').value) || 4,
              status: headerCard.querySelector('#inline-event-status').value,
              category: headerCard.querySelector('#inline-event-category').value,
              description: headerCard.querySelector('#inline-event-desc').value.trim(),
              details: headerCard.querySelector('#inline-event-details').value.trim(),
            };

            try {
              if (cleanupSessionAutosave) { cleanupSessionAutosave(); cleanupSessionAutosave = null; }
              await apiPatch(`/events/${id}`, nextPayload);
              await renderSessionDetail(container, { id, user, navigate });
              showUndoToast({
                message: fromAutosave ? `Auto-saved "${event.name}".` : `Updated "${event.name}".`,
                onUndo: async () => {
                  await apiPatch(`/events/${id}`, prevSessionSnap);
                  await renderSessionDetail(container, { id, user, navigate });
                },
              });
            } catch (error) {
              msgDiv.textContent = error.message || 'Failed to save changes. Please try again.';
            }
          }

          toggleBtn?.addEventListener('click', () => {
            if (!editForm) return;
            const opening = editForm.style.display === 'none';
            if (cleanupSessionAutosave) { cleanupSessionAutosave(); cleanupSessionAutosave = null; }
            editForm.style.display = opening ? 'block' : 'none';
            if (opening) {
              cleanupSessionAutosave = attachClickOutsideAutosave(editForm, {
                ignoreSelector: '[data-toggle-edit-event]',
                isDirty: () => {
                  const d = headerCard.querySelector('#inline-event-desc')?.value.trim() || '';
                  const dt = headerCard.querySelector('#inline-event-details')?.value.trim() || '';
                  return d !== prevSessionSnap.description.trim() || dt !== prevSessionSnap.details.trim();
                },
                isValid: () => true,
                onSave: () => saveSessionInline({ fromAutosave: true }),
                onClose: () => { editForm.style.display = 'none'; },
              });
            }
          });

          const cancelBtn = headerCard.querySelector('[data-cancel-edit-event]');
          cancelBtn?.addEventListener('click', () => {
            if (cleanupSessionAutosave) { cleanupSessionAutosave(); cleanupSessionAutosave = null; }
            if (editForm) editForm.style.display = 'none';
          });

          const saveBtn = headerCard.querySelector('[data-save-event]');
          saveBtn?.addEventListener('click', () => saveSessionInline({ fromAutosave: false }));
        }

        // ── 2. Competitor / Interview Signup Card ───────────────────────────────
        if (event.status === 'OPEN' && !isJudge) {
            const openCompSlots = (event.timeSlots || []).filter(
                sl => (sl.competitorRemaining ?? sl.capacity ?? 1) > 0
            );

            const compCard = document.createElement('div');
            compCard.className = 'card';

            if (openCompSlots.length === 0) {
                compCard.innerHTML = '<h3>Competitor / Interview Signup</h3><p>All competitor/interview slots are full.</p>';
            } else {
                const bothMode = event.participationMode === 'BOTH';
                compCard.innerHTML = `
                    <h3>Competitor / Interview Signup</h3>
                    <form id="signup-form">
                        <div class="form-grid">
                            <div class="span-full">
                                <label for="timeSlotId">Time Slot:</label>
                                <select name="timeSlotId" required>
                                    ${openCompSlots.map(sl => `
                                        <option value="${sl.id}">${fmtDate(sl.startsAt)} – ${fmtDate(sl.endsAt)}, Room ${esc(sl.room || '—')}, ${sl.competitorRemaining ?? sl.capacity ?? 1} spot(s) remaining</option>
                                    `).join('')}
                                </select>
                            </div>
                            ${bothMode ? `
                                <fieldset class="span-full">
                                    <legend>Entry Type:</legend>
                                    <label><input type="radio" name="entryType" value="COMPETITOR" checked> Competitor</label>
                                    <label><input type="radio" name="entryType" value="INTERVIEWER"> Interviewer</label>
                                </fieldset>
                            ` : ''}
                            <div><label for="teamName">Team Name:</label><input type="text" name="teamName"></div>
                            <div><label for="teamMembers">Team Members (comma-separated):</label><input type="text" name="teamMembers"></div>
                            <div><label for="chapter">Chapter:</label><input type="text" name="chapter"></div>
                        </div>
                        <div class="actions-right" style="margin-top:0.65rem;">
                            <button type="submit">Signup</button>
                        </div>
                    </form>
                `;

                const form = compCard.querySelector('#signup-form');
                form.addEventListener('submit', async (e) => {
                    e.preventDefault();
                    const fd = new FormData(form);
                    const role = bothMode ? fd.get('entryType') : 'COMPETITOR';
                    const isTeam = role === 'COMPETITOR' && !!fd.get('teamName');
                    await apiPost(`/events/${id}/signups`, {
                        role,
                        isTeam,
                        teamName: fd.get('teamName') || undefined,
                        teamMembers: fd.get('teamMembers') || undefined,
                        chapter: fd.get('chapter') || undefined,
                        timeSlotId: Number(fd.get('timeSlotId')),
                    });
                    renderSessionDetail(container, { id, user, navigate });
                });
            }
            container.appendChild(compCard);
        }

        // ── 3. Judge Slot Signup Card (ADMIN can edit judge capacity) ──────────
        const allJudgeSlots = event.timeSlots || [];
        const openJudgeSlots = allJudgeSlots.filter(sl => (sl.judgeRemaining ?? 0) > 0);
        // Admins see every time slot so judge capacity can be edited even when
        // slots are full or signups are closed; everyone else only sees open
        // slots while the event accepts signups.
        const judgeSlots = isAdmin ? allJudgeSlots : (event.status === 'OPEN' ? openJudgeSlots : []);

        if ((!alreadySignedUpSession || isAdmin) && (judgeSlots.length > 0 || event.status === 'OPEN')) {
            const judgeCard = document.createElement('div');
            judgeCard.className = 'card';

            if (judgeSlots.length === 0) {
                judgeCard.innerHTML = '<h3>Judge Signup</h3><p>All judge slots for this event are filled.</p>';
            } else {
                judgeCard.innerHTML = `
                    <h3>Judge Signup</h3>
                    ${judgeSlots.map(sl => {
                        const alreadySignedUp = alreadySignedUpSession;
                        const canSignup = event.status === 'OPEN' && (sl.judgeRemaining ?? 0) > 0 && !alreadySignedUp;
                        return `
                        <div class="judge-slot">
                            <div class="judge-slot-info">
                                <strong>${fmtDate(sl.startsAt)} – ${fmtDate(sl.endsAt)}, Room ${esc(sl.room || '—')}</strong>
                                <span>${sl.judgeRemaining ?? 0} of ${sl.judgeCapacity ?? 0} judge slot(s) available</span>
                                ${isAdmin ? `
                                    <div class="judge-capacity-edit" data-slot-edit="${sl.id}">
                                        <label for="slot-start-${sl.id}">Start:</label>
                                        <input type="datetime-local" id="slot-start-${sl.id}" value="${esc(toLocalDatetimeInput(sl.startsAt))}" data-slot-start="${sl.id}">
                                        <label for="slot-end-${sl.id}">End:</label>
                                        <input type="datetime-local" id="slot-end-${sl.id}" value="${esc(toLocalDatetimeInput(sl.endsAt))}" data-slot-end="${sl.id}">
                                        <label for="slot-room-${sl.id}">Room:</label>
                                        <input type="text" id="slot-room-${sl.id}" value="${esc(sl.room || '')}" data-slot-room="${sl.id}">
                                        <label for="slot-cap-${sl.id}">Competitor Capacity:</label>
                                        <input type="number" id="slot-cap-${sl.id}" min="1" step="1" value="${sl.capacity ?? 1}" data-slot-cap="${sl.id}">
                                        <label for="judge-cap-${sl.id}">Judge Capacity:</label>
                                        <input type="number" id="judge-cap-${sl.id}" min="0" step="1" value="${sl.judgeCapacity ?? 0}" data-judge-cap="${sl.id}">
                                        <button type="button" class="btn btn-small secondary" data-slot-save="${sl.id}">Save</button>
                                    </div>
                                ` : ''}
                            </div>
                            ${alreadySignedUp ? `
                                <div class="actions-right">
                                    <span class="badge">Signed Up</span>
                                </div>
                            ` : canSignup ? `
                                <div class="actions-right">
                                    <button type="button" class="btn btn-small" data-judge-slot="${sl.id}">Signup to Judge</button>
                                </div>
                            ` : ''}
                        </div>`;
                    }).join('')}
                    ${isAdmin ? '<div id="judge-cap-msg" class="muted" role="status"></div>' : ''}
                `;

                judgeCard.querySelectorAll('[data-judge-slot]').forEach(btn => {
                    btn.addEventListener('click', async () => {
                        const slotId = Number(btn.getAttribute('data-judge-slot'));
                        await apiPost(`/events/${id}/signups`, { role: 'JUDGE', timeSlotId: slotId });
                        window.refreshSidebars?.();
                        renderSessionDetail(container, { id, user, navigate });
                    });
                });

                if (isAdmin) {
                    const capMsg = judgeCard.querySelector('#judge-cap-msg');
                    judgeCard.querySelectorAll('[data-slot-save]').forEach(btn => {
                        btn.addEventListener('click', async () => {
                            const slotId = btn.getAttribute('data-slot-save');
                            const startsAt = toIsoLocal(judgeCard.querySelector(`[data-slot-start="${slotId}"]`)?.value || '');
                            const endsAt = toIsoLocal(judgeCard.querySelector(`[data-slot-end="${slotId}"]`)?.value || '');
                            const room = (judgeCard.querySelector(`[data-slot-room="${slotId}"]`)?.value || '').trim();
                            const capacity = Number(judgeCard.querySelector(`[data-slot-cap="${slotId}"]`)?.value);
                            const judgeCapacity = Number(judgeCard.querySelector(`[data-judge-cap="${slotId}"]`)?.value);
                            if (!startsAt || !endsAt) {
                                capMsg.textContent = 'Start and end times are required.';
                                return;
                            }
                            if (!Number.isInteger(capacity) || capacity < 1) {
                                capMsg.textContent = 'Competitor capacity must be a whole number of 1 or more.';
                                return;
                            }
                            if (!Number.isInteger(judgeCapacity) || judgeCapacity < 0) {
                                capMsg.textContent = 'Judge capacity must be a whole number of 0 or more.';
                                return;
                            }
                            btn.disabled = true;
                            try {
                                await apiPatch(`/events/${id}/slots/${slotId}`, { startsAt, endsAt, room, capacity, judgeCapacity });
                                renderSessionDetail(container, { id, user, navigate });
                            } catch (error) {
                                capMsg.textContent = error.message || 'Failed to update time slot.';
                                btn.disabled = false;
                            }
                        });
                    });
                }
            }
            container.appendChild(judgeCard);
        }

        // ── 4. Conference Document Repository (Signed-up Judges & Admins) ───────────
        let docRepo = null;
        try {
            docRepo = await apiGet(`/documents/events/${id}?includeEventDocs=true`);
        } catch (_) {
            docRepo = null;
        }
        if (docRepo) {
            const docCard = document.createElement('div');
            docCard.className = 'card doc-repo-card';
            const canManage = Boolean(docRepo.canManage);
            docCard.innerHTML = `
                <h3>Conference Document Repository</h3>
                <div class="doc-section">
                    <h4>${esc(docRepo.eventName || event.name)} Documents</h4>
                    ${renderDocItemsHtml(docRepo.eventDocuments, { canDelete: canManage, emptyText: 'No documents uploaded for this individual conference yet.' })}
                    ${canManage ? renderAddDocFormHtml('detail-sess-' + id, 'Add Event Document or Link') : ''}
                </div>
                <div class="doc-section">
                    <h4>Conference Documents (${esc(docRepo.conferenceName || 'Conference')})</h4>
                    ${renderDocItemsHtml(docRepo.conferenceDocuments, { canDelete: canManage, emptyText: 'No conference-wide documents uploaded yet.' })}
                </div>
            `;
            container.appendChild(docCard);
            if (canManage) {
                wireAddDocForm(docCard, 'detail-sess-' + id, `/documents/events/${id}`, () => renderSessionDetail(container, { id, user, navigate }));
                docCard.querySelectorAll('[data-delete-doc]').forEach(btn => {
                    btn.addEventListener('click', async () => {
                        if (!confirm('Delete this document?')) return;
                        await apiDelete(`/documents/${encodeURIComponent(btn.getAttribute('data-delete-doc'))}`);
                        renderSessionDetail(container, { id, user, navigate });
                    });
                });
            }
        } else if (user.role === 'JUDGE') {
            const noteCard = document.createElement('div');
            noteCard.className = 'card';
            noteCard.innerHTML = '<h3>Conference Document Repository</h3><p class="muted">Documents for this conference are available once you are signed up to judge it.</p>';
            container.appendChild(noteCard);
        }

        // ── 5. Signups Table (ADMIN) ───────────────────────────────────────────
        if (user.role === 'ADMIN') {
            const signups = event.signups || [];
            const suCard = document.createElement('div');
            suCard.className = 'card';
            suCard.innerHTML = `
                <div class="card-header-row">
                    <h3>Signups</h3>
                    <div class="actions-right">
                        <a href="/api/events/${id}/signups/export.csv" class="btn btn-small">Export Signups CSV</a>
                    </div>
                </div>
                <table>
                    <thead><tr>
                        <th>User</th><th>Phone</th><th>Role</th><th>Approved</th><th>Team / Chapter</th><th>Time Window</th><th class="actions-col">Actions</th>
                    </tr></thead>
                    <tbody>
                        ${signups.map(s => `
                            <tr>
                                <td>${s.userId ? `<a href="#/admin/users/${s.userId}"><strong>${esc(s.user?.name || s.userId || '—')}</strong></a>` : esc(s.user?.name || '—')}</td>
                                <td>${esc(s.phone || s.user?.phone || '—')}</td>
                                <td>${esc(s.role)}</td>
                                <td>${s.approved ? '<span class="badge badge-ok">Approved</span>' : '<span class="badge badge-pending">Pending</span>'}</td>
                                <td>${esc([s.teamName, s.chapter].filter(Boolean).join(' / ') || '—')}</td>
                                <td>${fmtDate(s.timeSlot?.startsAt)} – ${fmtDate(s.timeSlot?.endsAt)}</td>
                                <td class="actions-col">
                                    ${s.role === 'JUDGE' ? (
                                      !s.approved
                                        ? `<button type="button" class="btn btn-small" data-approve="${s.id}">Approve</button>
                                           <button type="button" class="btn btn-small danger" data-reject="${s.id}">Deny</button>`
                                        : `<button type="button" class="btn btn-small danger" data-reject="${s.id}">Deny Approval</button>`
                                    ) : ''}
                                </td>
                            </tr>
                        `).join('')}
                    </tbody>
                </table>
            `;
            container.appendChild(suCard);

            suCard.querySelectorAll('[data-approve]').forEach(btn => {
                btn.addEventListener('click', async () => {
                    await apiPost(`/events/${id}/signups/${btn.getAttribute('data-approve')}/approve`);
                    renderSessionDetail(container, { id, user, navigate });
                });
            });
            suCard.querySelectorAll('[data-reject]').forEach(btn => {
                btn.addEventListener('click', async () => {
                    await apiPost(`/events/${id}/signups/${btn.getAttribute('data-reject')}/reject`);
                    renderSessionDetail(container, { id, user, navigate });
                });
            });
        }

        // ── 5. Assignments Schedule Table ──────────────────────────────────────
        const assignments = event.assignments || [];
        if (assignments.length > 0) {
            const asCard = document.createElement('div');
            asCard.className = 'card';

            asCard.innerHTML = `
                <div class="card-header-row">
                    <h3>Assignments Schedule</h3>
                    <div class="actions-right">
                        <button type="button" id="btn-print-schedule" class="btn btn-small secondary">Print Schedule</button>
                        <a href="/api/events/${id}/assignments/export.csv" class="btn btn-small">Export Schedule CSV</a>
                    </div>
                </div>
                <table>
                    <thead><tr>
                        <th>Room</th><th>Time Window</th><th>Competitor / Team</th><th>Chapter</th><th>Assigned Judge</th>
                        ${isAdmin ? '<th>Reassign Judge</th>' : ''}
                    </tr></thead>
                    <tbody>
                        ${assignments.map(a => `
                            <tr>
                                <td>${esc(a.timeSlot?.room || '—')}</td>
                                <td>${fmtDate(a.timeSlot?.startsAt)} – ${fmtDate(a.timeSlot?.endsAt)}</td>
                                <td>${isAdmin && (a.competitorUserId || a.signup?.userId) ? `<a href="#/admin/users/${a.competitorUserId || a.signup?.userId}">${esc(a.signup?.teamName || a.competitor?.name || a.teamName || a.user?.name || '—')}</a>` : esc(a.signup?.teamName || a.competitor?.name || a.teamName || a.user?.name || '—')}</td>
                                <td>${esc(a.signup?.chapter || a.chapter || '—')}</td>
                                <td>${isAdmin && a.judgeUserId ? `<a href="#/admin/users/${a.judgeUserId}">${esc(a.judge?.name || a.judgeUser?.name || 'Judge')}</a>` : esc(a.judge?.name || a.judgeUser?.name || (a.judgeUserId ? '' : 'Unassigned'))}</td>
                                ${isAdmin ? `
                                    <td>
                                        <select data-aid="${a.id}">
                                            <option value="">Unassign</option>
                                            ${(event.signups || []).filter(s => s.role === 'JUDGE' && s.approved).map(s => `
                                                <option value="${s.user?.id}" ${String(s.user?.id) === String(a.judgeUserId) ? 'selected' : ''}>${esc(s.user?.name)}</option>
                                            `).join('')}
                                        </select>
                                    </td>
                                ` : ''}
                            </tr>
                        `).join('')}
                    </tbody>
                </table>
            `;
            container.appendChild(asCard);

            asCard.querySelector('#btn-print-schedule').addEventListener('click', () => window.print());

            if (isAdmin) {
                asCard.querySelectorAll('[data-aid]').forEach(sel => {
                    sel.addEventListener('change', async () => {
                        const aid = sel.getAttribute('data-aid');
                        await apiPatch(`/events/${id}/assignments/${aid}`, { judgeUserId: sel.value || null });
                        renderSessionDetail(container, { id, user, navigate });
                    });
                });
            }
        }

        // ── 6. Admin Controls Card ─────────────────────────────────────────────
        if (user.role === 'ADMIN') {
            const adminCard = document.createElement('div');
            adminCard.className = 'card';
            adminCard.innerHTML = `
                <div class="card-header-row">
                    <h3>Admin Controls</h3>
                    <div class="actions-right">
                        <button type="button" id="btn-close-signups" class="btn btn-small secondary">Close Signups</button>
                        <button type="button" id="btn-run-assign" class="btn btn-small">Run Auto-Assignment</button>
                        <button type="button" id="btn-delete-event" class="btn btn-small danger">Delete Event</button>
                    </div>
                </div>
            `;
            container.appendChild(adminCard);

            adminCard.querySelector('#btn-close-signups').addEventListener('click', async () => {
                await apiPatch(`/events/${id}/close`);
                renderSessionDetail(container, { id, user, navigate });
            });

            adminCard.querySelector('#btn-run-assign').addEventListener('click', async () => {
                await apiPost(`/events/${id}/assignments/run`);
                renderSessionDetail(container, { id, user, navigate });
            });

            adminCard.querySelector('#btn-delete-event').addEventListener('click', async () => {
                if (!confirm('Delete this event permanently?')) return;
                await apiDelete(`/events/${id}`);
                navigate('conferences');
            });
        }
    } catch (error) {
        container.innerHTML = `<div class="card error">Failed to load event: ${esc(error.message)}</div>`;
    }
}
