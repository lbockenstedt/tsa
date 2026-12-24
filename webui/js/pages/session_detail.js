import { apiGet, apiPost, apiPatch, apiDelete, esc, fmtDate, levelLabel } from '../api.js';
import { renderDocItemsHtml, renderAddDocFormHtml, wireAddDocForm } from './admin_email_docs.js';

export async function renderSessionDetail(container, { id, user, navigate }) {
    try {
        const session = await apiGet('/sessions/' + id);
        container.innerHTML = '';

        // ── 1. Session Header Card ──────────────────────────────────────────────
        const headerCard = document.createElement('div');
        headerCard.className = 'card';
        headerCard.innerHTML = `
            <h2>${esc(session.name)}</h2>
            <div class="badge">${esc(levelLabel(session.level))}</div>
            ${session.event ? `<p><strong>Event:</strong> ${esc(session.event.name || session.event)}</p>` : ''}
            ${session.state ? `<p><strong>State:</strong> ${esc(session.state)}</p>` : ''}
            <p><strong>Type:</strong> ${esc(session.sessionType)}</p>
            <p><strong>Participation Mode:</strong> ${esc(session.participationMode)}</p>
            <p><strong>Status:</strong> ${esc(session.status)}</p>
            <p><strong>Location:</strong> ${esc(session.location || '—')}</p>
            <p><strong>Dates:</strong> ${fmtDate(session.startsAt)} – ${fmtDate(session.endsAt)}</p>
            ${session.description ? `<p class="event-short-desc"><strong>Short Description:</strong> ${esc(session.description)}</p>` : ''}
            ${session.details ? `<div class="event-details"><strong>Details:</strong><div class="event-details-body">${esc(session.details)}</div></div>` : ''}
            ${user.role === 'ADMIN' ? `
              <div class="inline-edit-form" data-inline-edit-session="true" style="display:none;">
                <label for="inline-session-desc">Short Description:</label>
                <input type="text" id="inline-session-desc" maxlength="250" value="${esc(session.description || '')}">
                <label for="inline-session-details">Details:</label>
                <textarea id="inline-session-details" rows="5">${esc(session.details || '')}</textarea>
                <div class="inline-edit-actions">
                  <button type="button" data-save-session="true">Save</button>
                  <button type="button" class="secondary" data-cancel-edit-session="true">Cancel</button>
                </div>
              </div>
              <button type="button" class="btn btn-small secondary" data-toggle-edit-session="true">Edit Description &amp; Details</button>
            ` : ''}
            <div id="session-msg"></div>
        `;
        container.appendChild(headerCard);

        if (user.role === 'ADMIN') {
          const toggleBtn = headerCard.querySelector('[data-toggle-edit-session]');
          const editForm = headerCard.querySelector('[data-inline-edit-session]');
          toggleBtn?.addEventListener('click', () => {
            if (editForm) {
              editForm.style.display = editForm.style.display === 'none' ? 'block' : 'none';
            }
          });

          const cancelBtn = headerCard.querySelector('[data-cancel-edit-session]');
          cancelBtn?.addEventListener('click', () => {
            if (editForm) {
              editForm.style.display = 'none';
            }
          });

          const saveBtn = headerCard.querySelector('[data-save-session]');
          saveBtn?.addEventListener('click', async () => {
            const descInput = headerCard.querySelector('#inline-session-desc');
            const detailsInput = headerCard.querySelector('#inline-session-details');
            const msgDiv = headerCard.querySelector('#session-msg');

            try {
              await apiPatch(`/sessions/${id}`, {
                description: descInput.value.trim(),
                details: detailsInput.value.trim()
              });
              renderSessionDetail(container, { id, user, navigate });
            } catch (error) {
              msgDiv.textContent = error.message || 'Failed to save changes. Please try again.';
            }
          });
        }

        // ── 2. Competitor / Interview Signup Card ───────────────────────────────
        if (session.status === 'OPEN') {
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
                        <label for="timeSlotId">Time Slot:</label>
                        <select name="timeSlotId" required>
                            ${openCompSlots.map(sl => `
                                <option value="${sl.id}">${fmtDate(sl.startsAt)} – ${fmtDate(sl.endsAt)}, Room ${esc(sl.room || '—')}, ${sl.competitorRemaining ?? sl.capacity ?? 1} spot(s) remaining</option>
                            `).join('')}
                        </select>
                        ${bothMode ? `
                            <fieldset>
                                <legend>Entry Type:</legend>
                                <label><input type="radio" name="entryType" value="COMPETITOR" checked> Competitor</label>
                                <label><input type="radio" name="entryType" value="INTERVIEWER"> Interviewer</label>
                            </fieldset>
                        ` : ''}
                        <label for="teamName">Team Name:</label>
                        <input type="text" name="teamName">
                        <label for="teamMembers">Team Members (comma-separated):</label>
                        <input type="text" name="teamMembers">
                        <label for="chapter">Chapter:</label>
                        <input type="text" name="chapter">
                        <button type="submit">Sign Up</button>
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

            // ── 3. Judge Slot Signup Card ───────────────────────────────────────
            const openJudgeSlots = (session.timeSlots || []).filter(sl => (sl.judgeRemaining ?? 0) > 0);
            const judgeCard = document.createElement('div');
            judgeCard.className = 'card';

            if (openJudgeSlots.length === 0) {
                judgeCard.innerHTML = '<h3>Judge Signup</h3><p>All judge slots for this session are filled.</p>';
            } else {
                judgeCard.innerHTML = `
                    <h3>Judge Signup</h3>
                    ${openJudgeSlots.map(sl => `
                        <div class="judge-slot">
                            <strong>${fmtDate(sl.startsAt)} – ${fmtDate(sl.endsAt)}, Room ${esc(sl.room || '—')}</strong>
                            <span>${sl.judgeRemaining} of ${sl.judgeCapacity ?? 0} judge slot(s) available</span>
                            <button class="btn btn-small" data-judge-slot="${sl.id}">Sign Up to Judge</button>
                        </div>
                    `).join('')}
                `;

                judgeCard.querySelectorAll('[data-judge-slot]').forEach(btn => {
                    btn.addEventListener('click', async () => {
                        const slotId = Number(btn.getAttribute('data-judge-slot'));
                        await apiPost(`/sessions/${id}/signups`, { role: 'JUDGE', timeSlotId: slotId });
                        renderSessionDetail(container, { id, user, navigate });
                    });
                });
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
                <h3>Signups</h3>
                <a href="/api/sessions/${id}/signups/export.csv" class="btn btn-small">Export Signups CSV</a>
                <table>
                    <thead><tr>
                        <th>User</th><th>Phone</th><th>Role</th><th>Approved</th><th>Team / Chapter</th><th>Time Window</th><th>Actions</th>
                    </tr></thead>
                    <tbody>
                        ${signups.map(s => `
                            <tr>
                                <td>${esc(s.user?.name || s.userId || '—')}</td>
                                <td>${esc(s.phone || s.user?.phone || '—')}</td>
                                <td>${esc(s.role)}</td>
                                <td>${s.approved ? '<span class="badge badge-ok">Approved</span>' : '<span class="badge badge-pending">Pending</span>'}</td>
                                <td>${esc([s.teamName, s.chapter].filter(Boolean).join(' / ') || '—')}</td>
                                <td>${fmtDate(s.timeSlot?.startsAt)} – ${fmtDate(s.timeSlot?.endsAt)}</td>
                                <td>
                                    ${s.role === 'JUDGE' ? (
                                      !s.approved
                                        ? `<button class="btn btn-small" data-approve="${s.id}">Approve</button>
                                           <button class="btn btn-small danger" data-reject="${s.id}">Deny</button>`
                                        : `<button class="btn btn-small danger" data-reject="${s.id}">Deny Approval</button>`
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
            const isAdmin = user.role === 'ADMIN';

            asCard.innerHTML = `
                <h3>Assignments Schedule</h3>
                <button id="btn-print-schedule" class="btn btn-small">Print Schedule</button>
                <a href="/api/sessions/${id}/assignments/export.csv" class="btn btn-small">Export Schedule CSV</a>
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
                                <td>${esc(a.teamName || a.user?.name || '—')}</td>
                                <td>${esc(a.chapter || '—')}</td>
                                <td>${esc(a.judgeUser?.name || (a.judgeUserId ? '' : 'Unassigned'))}</td>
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
                <h3>Admin Controls</h3>
                <button id="btn-close-signups" class="btn btn-small">Close Signups</button>
                <button id="btn-run-assign" class="btn btn-small">Run Auto-Assignment</button>
                <button id="btn-delete-session" class="btn btn-small btn-danger">Delete Session</button>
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
