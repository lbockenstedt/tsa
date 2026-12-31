import { apiGet, apiPost, apiPatch, apiDelete, esc, fmtDate, levelLabel, toIsoLocal } from '../api.js';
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
        const [session, mySignups] = await Promise.all([
            apiGet('/sessions/' + id),
            apiGet('/sessions/me/signups').catch(() => []),
        ]);
        container.innerHTML = '';
        const isAdmin = user.role === 'ADMIN';
        const isJudge = user.role === 'JUDGE';
        const myActiveJudgeSignups = (Array.isArray(mySignups) ? mySignups : []).filter(
            s => Number(s.sessionId) === Number(id) && s.role === 'JUDGE' && !['CANCELLED', 'WITHDRAWN'].includes(String(s.status || '').toUpperCase())
        );
        const alreadySignedUpSession = myActiveJudgeSignups.length > 0;

        // ── 1. Session Header Card ──────────────────────────────────────────────
        const headerCard = document.createElement('div');
        headerCard.className = 'card';
        headerCard.innerHTML = `
            <div class="card-header-row">
                <div>
                    <h2>${esc(session.name)}</h2>
                    <span class="badge">${esc(levelLabel(session.eventLevel || session.level || session.sessionType))}</span>
                </div>
                ${user.role === 'ADMIN' ? `<div class="actions-right"><button type="button" class="btn btn-small secondary" data-toggle-edit-session="true">Edit Description &amp; Details</button></div>` : ''}
            </div>
            <div class="kv-grid">
                ${(session.eventName || session.event) ? `<div class="kv-item"><strong>Event:</strong> ${esc(session.eventName || session.event?.name || session.event)}</div>` : ''}
                ${(session.stateName || session.state) ? `<div class="kv-item"><strong>State:</strong> ${esc(session.stateName || session.state)}</div>` : ''}
                <div class="kv-item"><strong>Type:</strong> ${esc(session.sessionType)}</div>
                <div class="kv-item"><strong>Mode:</strong> ${esc(session.participationMode)}</div>
                <div class="kv-item"><strong>Status:</strong> ${esc(session.status)}</div>
                <div class="kv-item"><strong>Location:</strong> ${esc(session.location || '—')}</div>
                <div class="kv-item span-full"><strong>Dates:</strong> ${fmtDate(session.startsAt)} – ${fmtDate(session.endsAt)}</div>
            </div>
            ${session.description ? `<p class="event-short-desc"><strong>Short Description:</strong> ${esc(session.description)}</p>` : ''}
            ${session.details ? `<div class="event-details"><strong>Details:</strong><div class="event-details-body">${esc(session.details)}</div></div>` : ''}
            ${user.role === 'ADMIN' ? `
              <div class="inline-edit-form" data-inline-edit-session="true" style="display:none;">
                <label for="inline-session-desc">Short Description:</label>
                <input type="text" id="inline-session-desc" maxlength="250" value="${esc(session.description || '')}">
                <label for="inline-session-details">Details:</label>
                <textarea id="inline-session-details" class="email-body-textarea" rows="6">${esc(session.details || '')}</textarea>
                <div class="inline-edit-actions">
                  <button type="button" data-save-session="true">Save</button>
                  <button type="button" class="secondary" data-cancel-edit-session="true">Cancel</button>
                </div>
              </div>
            ` : ''}
            <div id="session-msg"></div>
        `;
        container.appendChild(headerCard);

        if (user.role === 'ADMIN') {
          const toggleBtn = headerCard.querySelector('[data-toggle-edit-session]');
          const editForm = headerCard.querySelector('[data-inline-edit-session]');
          let cleanupSessionAutosave = null;
          const prevSessionSnap = { description: session.description || '', details: session.details || '' };

          async function saveSessionInline({ fromAutosave = false } = {}) {
            const descInput = headerCard.querySelector('#inline-session-desc');
            const detailsInput = headerCard.querySelector('#inline-session-details');
            const msgDiv = headerCard.querySelector('#session-msg');
            const nextPayload = { description: descInput.value.trim(), details: detailsInput.value.trim() };

            try {
              if (cleanupSessionAutosave) { cleanupSessionAutosave(); cleanupSessionAutosave = null; }
              await apiPatch(`/sessions/${id}`, nextPayload);
              await renderSessionDetail(container, { id, user, navigate });
              showUndoToast({
                message: fromAutosave ? `Auto-saved "${session.name}".` : `Updated "${session.name}".`,
                onUndo: async () => {
                  await apiPatch(`/sessions/${id}`, prevSessionSnap);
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
                ignoreSelector: '[data-toggle-edit-session]',
                isDirty: () => {
                  const d = headerCard.querySelector('#inline-session-desc')?.value.trim() || '';
                  const dt = headerCard.querySelector('#inline-session-details')?.value.trim() || '';
                  return d !== prevSessionSnap.description.trim() || dt !== prevSessionSnap.details.trim();
                },
                isValid: () => true,
                onSave: () => saveSessionInline({ fromAutosave: true }),
                onClose: () => { editForm.style.display = 'none'; },
              });
            }
          });

          const cancelBtn = headerCard.querySelector('[data-cancel-edit-session]');
          cancelBtn?.addEventListener('click', () => {
            if (cleanupSessionAutosave) { cleanupSessionAutosave(); cleanupSessionAutosave = null; }
            if (editForm) editForm.style.display = 'none';
          });

          const saveBtn = headerCard.querySelector('[data-save-session]');
          saveBtn?.addEventListener('click', () => saveSessionInline({ fromAutosave: false }));
        }

        // ── 2. Competitor / Interview Signup Card ───────────────────────────────
        if (session.status === 'OPEN' && !isJudge) {
            const openCompSlots = (session.timeSlots || []).filter(
                sl => (sl.competitorRemaining ?? sl.capacity ?? 1) > 0
            );

            const compCard = document.createElement('div');
            compCard.className = 'card';

            if (openCompSlots.length === 0) {
                compCard.innerHTML = '<h3>Competitor / Interview Signup</h3><p>All competitor/interview slots are full.</p>';
            } else {
                const bothMode = session.participationMode === 'BOTH';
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
                            <button type="submit">Sign Up</button>
                        </div>
                    </form>
                `;

                const form = compCard.querySelector('#signup-form');
                form.addEventListener('submit', async (e) => {
                    e.preventDefault();
                    const fd = new FormData(form);
                    const role = bothMode ? fd.get('entryType') : 'COMPETITOR';
                    const isTeam = role === 'COMPETITOR' && !!fd.get('teamName');
                    await apiPost(`/sessions/${id}/signups`, {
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
        const allJudgeSlots = session.timeSlots || [];
        const openJudgeSlots = allJudgeSlots.filter(sl => (sl.judgeRemaining ?? 0) > 0);
        // Admins see every time slot so judge capacity can be edited even when
        // slots are full or signups are closed; everyone else only sees open
        // slots while the session accepts signups.
        const judgeSlots = isAdmin ? allJudgeSlots : (session.status === 'OPEN' ? openJudgeSlots : []);

        if ((!alreadySignedUpSession || isAdmin) && (judgeSlots.length > 0 || session.status === 'OPEN')) {
            const judgeCard = document.createElement('div');
            judgeCard.className = 'card';

            if (judgeSlots.length === 0) {
                judgeCard.innerHTML = '<h3>Judge Signup</h3><p>All judge slots for this session are filled.</p>';
            } else {
                judgeCard.innerHTML = `
                    <h3>Judge Signup</h3>
                    ${judgeSlots.map(sl => {
                        const alreadySignedUp = alreadySignedUpSession;
                        const canSignup = session.status === 'OPEN' && (sl.judgeRemaining ?? 0) > 0 && !alreadySignedUp;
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
                                    <button type="button" class="btn btn-small" data-judge-slot="${sl.id}">Sign Up to Judge</button>
                                </div>
                            ` : ''}
                        </div>`;
                    }).join('')}
                    ${isAdmin ? '<div id="judge-cap-msg" class="muted" role="status"></div>' : ''}
                `;

                judgeCard.querySelectorAll('[data-judge-slot]').forEach(btn => {
                    btn.addEventListener('click', async () => {
                        const slotId = Number(btn.getAttribute('data-judge-slot'));
                        await apiPost(`/sessions/${id}/signups`, { role: 'JUDGE', timeSlotId: slotId });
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
                                await apiPatch(`/sessions/${id}/slots/${slotId}`, { startsAt, endsAt, room, capacity, judgeCapacity });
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

        // ── 4. Event Document Repository (Signed-up Judges & Admins) ───────────
        let docRepo = null;
        try {
            docRepo = await apiGet(`/documents/sessions/${id}?includeEventDocs=true`);
        } catch (_) {
            docRepo = null;
        }
        if (docRepo) {
            const docCard = document.createElement('div');
            docCard.className = 'card doc-repo-card';
            const canManage = Boolean(docRepo.canManage);
            docCard.innerHTML = `
                <h3>Event Document Repository</h3>
                <div class="doc-section">
                    <h4>${esc(docRepo.sessionName || session.name)} Documents</h4>
                    ${renderDocItemsHtml(docRepo.sessionDocuments, { canDelete: canManage, emptyText: 'No documents uploaded for this individual event yet.' })}
                    ${canManage ? renderAddDocFormHtml('detail-sess-' + id, 'Add Session Document or Link') : ''}
                </div>
                <div class="doc-section">
                    <h4>Conference Documents (${esc(docRepo.eventName || 'Conference')})</h4>
                    ${renderDocItemsHtml(docRepo.eventDocuments, { canDelete: canManage, emptyText: 'No conference-wide documents uploaded yet.' })}
                </div>
            `;
            container.appendChild(docCard);
            if (canManage) {
                wireAddDocForm(docCard, 'detail-sess-' + id, `/documents/sessions/${id}`, () => renderSessionDetail(container, { id, user, navigate }));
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
            noteCard.innerHTML = '<h3>Event Document Repository</h3><p class="muted">Documents for this event are available once you are signed up to judge it.</p>';
            container.appendChild(noteCard);
        }

        // ── 5. Signups Table (ADMIN) ───────────────────────────────────────────
        if (user.role === 'ADMIN') {
            const signups = session.signups || [];
            const suCard = document.createElement('div');
            suCard.className = 'card';
            suCard.innerHTML = `
                <div class="card-header-row">
                    <h3>Signups</h3>
                    <div class="actions-right">
                        <a href="/api/sessions/${id}/signups/export.csv" class="btn btn-small">Export Signups CSV</a>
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
                    await apiPost(`/sessions/${id}/signups/${btn.getAttribute('data-approve')}/approve`);
                    renderSessionDetail(container, { id, user, navigate });
                });
            });
            suCard.querySelectorAll('[data-reject]').forEach(btn => {
                btn.addEventListener('click', async () => {
                    await apiPost(`/sessions/${id}/signups/${btn.getAttribute('data-reject')}/reject`);
                    renderSessionDetail(container, { id, user, navigate });
                });
            });
        }

        // ── 5. Assignments Schedule Table ──────────────────────────────────────
        const assignments = session.assignments || [];
        if (assignments.length > 0) {
            const asCard = document.createElement('div');
            asCard.className = 'card';

            asCard.innerHTML = `
                <div class="card-header-row">
                    <h3>Assignments Schedule</h3>
                    <div class="actions-right">
                        <button type="button" id="btn-print-schedule" class="btn btn-small secondary">Print Schedule</button>
                        <a href="/api/sessions/${id}/assignments/export.csv" class="btn btn-small">Export Schedule CSV</a>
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
                                            ${(session.signups || []).filter(s => s.role === 'JUDGE' && s.approved).map(s => `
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
                        await apiPatch(`/sessions/${id}/assignments/${aid}`, { judgeUserId: sel.value || null });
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
                        <button type="button" id="btn-delete-session" class="btn btn-small danger">Delete Session</button>
                    </div>
                </div>
            `;
            container.appendChild(adminCard);

            adminCard.querySelector('#btn-close-signups').addEventListener('click', async () => {
                await apiPatch(`/sessions/${id}/close`);
                renderSessionDetail(container, { id, user, navigate });
            });

            adminCard.querySelector('#btn-run-assign').addEventListener('click', async () => {
                await apiPost(`/sessions/${id}/assignments/run`);
                renderSessionDetail(container, { id, user, navigate });
            });

            adminCard.querySelector('#btn-delete-session').addEventListener('click', async () => {
                if (!confirm('Delete this session permanently?')) return;
                await apiDelete(`/sessions/${id}`);
                navigate('events');
            });
        }
    } catch (error) {
        container.innerHTML = `<div class="card error">Failed to load session: ${esc(error.message)}</div>`;
    }
}
