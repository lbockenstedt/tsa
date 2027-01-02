import { apiGet, apiPatch, apiDelete, esc, fmtDate } from '../api.js';
import { attachClickOutsideAutosave, showUndoToast } from '../autosave_undo.js';

function formatPhoneValue(raw) {
  const digits = String(raw || '').replace(/\D/g, '').slice(0, 10);
  if (digits.length > 6) return `${digits.slice(0, 3)}-${digits.slice(3, 6)}-${digits.slice(6)}`;
  if (digits.length > 3) return `${digits.slice(0, 3)}-${digits.slice(3)}`;
  return digits;
}

export async function renderAdminUserDetail(container, { id, user, navigate }) {
  if (!user || user.role !== 'ADMIN') {
    container.innerHTML = '<p>Access denied.</p>';
    return;
  }

  container.innerHTML = '<p>Loading user details…</p>';
  let profile;
  try {
    profile = await apiGet('/admin/users/' + encodeURIComponent(String(id)));
  } catch (err) {
    container.innerHTML = `
      <div class="page-header-row">
        <h2>User Details</h2>
        <div class="actions-right">
          <a class="btn btn-small secondary" href="#/admin/users">Back to Users</a>
        </div>
      </div>
      <div class="card error">${esc(err?.message || 'Failed to load user details')}</div>
    `;
    return;
  }

  let cleanupAutosave = null;

  function renderProfileView(current, notice = '') {
    if (cleanupAutosave) {
      cleanupAutosave();
      cleanupAutosave = null;
    }

    const signups = current.signups || [];
    const signupRows = signups.length
      ? `
        <table>
          <thead>
            <tr>
              <th>Conference</th>
              <th>Event</th>
              <th>Role</th>
              <th>Status</th>
              <th>Room</th>
              <th>Time Window</th>
            </tr>
          </thead>
          <tbody>
            ${signups.map(su => `
              <tr>
                <td>${esc(su.conferenceName || '—')}</td>
                <td><a href="#/events/${esc(String(su.eventId))}">${esc(su.eventName || ('Event #' + su.eventId))}</a></td>
                <td><span class="badge">${esc(su.role || '')}</span></td>
                <td>${su.approved ? '<span class="badge ok">Approved</span>' : '<span class="badge warn">Pending</span>'}</td>
                <td>${esc(su.room || '—')}</td>
                <td>${fmtDate(su.startsAt)} – ${fmtDate(su.endsAt)}</td>
              </tr>
            `).join('')}
          </tbody>
        </table>
      `
      : '<p class="muted" style="margin:0;">This user has not signed up for any conferences or events yet.</p>';

    container.innerHTML = `
      <div class="page-header-row">
        <div>
          <h2>${esc(current.name)}</h2>
          <div class="meta">
            <span class="badge">${esc(current.role)}</span>
            ${current.stateName ? ` · ${esc(current.stateName)}` : ' · Global'}
            ${current.chapter ? ` · ${esc(current.chapter)}` : ''}
          </div>
        </div>
        <div class="actions-right">
          <a class="btn btn-small secondary" href="#/admin/users">Back to Users</a>
          <button type="button" id="ud-header-save" class="btn-small">Save Changes</button>
          <button type="button" id="ud-delete-user" class="btn-small btn-danger">Delete User</button>
        </div>
      </div>

      ${notice ? `<div class="notice">${esc(notice)}</div>` : ''}

      <div class="card" id="user-detail-card">
        <form id="user-detail-form">
          <div class="form-grid">
            <div>
              <label for="ud-first-name">First Name</label>
              <input type="text" id="ud-first-name" value="${esc(current.firstName || '')}" required maxlength="120">
            </div>
            <div>
              <label for="ud-last-name">Last Name</label>
              <input type="text" id="ud-last-name" value="${esc(current.lastName || '')}" maxlength="120">
            </div>
            <div>
              <label for="ud-phone">Phone Number</label>
              <input type="tel" id="ud-phone" value="${esc(current.phone || '')}" placeholder="555-444-1234" pattern="^\\d{3}-\\d{3}-\\d{4}$" maxlength="12">
            </div>
            <div>
              <label for="ud-email">Email Address</label>
              <input type="email" id="ud-email" value="${esc(current.email || '')}" required maxlength="255">
            </div>
            <div>
              <label for="ud-heard-from">Where They Heard From Us</label>
              <input type="text" id="ud-heard-from" value="${esc(current.heardFrom || '')}" placeholder="e.g. Chapter advisor, email, colleague..." maxlength="300">
            </div>
            <div>
              <label for="ud-chapter">Chapter / School</label>
              <input type="text" id="ud-chapter" value="${esc(current.chapter || '')}" maxlength="200">
            </div>
            <div>
              <label for="ud-org">Company</label>
              <select id="ud-org">
                <option value="">— None —</option>
              </select>
            </div>
            <div>
              <label for="ud-state">State</label>
              <select id="ud-state" ${user.isSuperAdmin ? '' : 'disabled'}>
                <option value="">— Global / None —</option>
              </select>
            </div>
          </div>

          <h3 style="margin-top:0.9rem;">Judge Checklist</h3>
          <div class="checklist-grid">
            <label><input type="checkbox" id="ud-returning-judge" ${current.returningJudge ? 'checked' : ''}> Returning Judge</label>
            <label><input type="checkbox" id="ud-initial-email" ${current.initialEmailConfirmation ? 'checked' : ''}> Initial Email Confirmation</label>
            <label><input type="checkbox" id="ud-has-laptop" ${current.hasLaptop ? 'checked' : ''}> Has Laptop</label>
            <label><input type="checkbox" id="ud-final-confirm" ${current.finalConfirmation ? 'checked' : ''}> Final Confirmation</label>
            <label><input type="checkbox" id="ud-judging-complete" ${current.judgingComplete ? 'checked' : ''}> Judging Complete</label>
          </div>

          <div class="email-composer-fields">
            <label for="ud-general-notes">General Notes</label>
            <textarea id="ud-general-notes" class="email-body-textarea" rows="8" placeholder="Add notes about this judge/participant..." maxlength="10000">${esc(current.generalNotes || '')}</textarea>
          </div>

          <div class="actions-right" style="margin-top:0.75rem;">
            <button type="submit">Save Changes</button>
          </div>
          <div id="ud-msg"></div>
        </form>
      </div>

      <div class="card">
        <div class="card-header-row">
          <h3>Conference &amp; Event Signups</h3>
          <span class="badge">${signups.length} signup(s)</span>
        </div>
        ${signupRows}
      </div>
    `;

    const phoneEl = container.querySelector('#ud-phone');
    phoneEl?.addEventListener('input', () => {
      const formatted = formatPhoneValue(phoneEl.value);
      if (phoneEl.value !== formatted) phoneEl.value = formatted;
    });

    const orgSel = container.querySelector('#ud-org');
    if (orgSel) {
      apiGet('/auth/organizations').then((orgs) => {
        if (!Array.isArray(orgs)) return;
        for (const o of orgs) {
          const opt = document.createElement('option');
          opt.value = String(o.id);
          opt.textContent = o.name;
          if (current.organizationId != null && Number(current.organizationId) === Number(o.id)) {
            opt.selected = true;
          }
          orgSel.appendChild(opt);
        }
      }).catch(() => {});
    }

    const stateSel = container.querySelector('#ud-state');
    if (stateSel) {
      const statesPromise = user.isSuperAdmin
        ? apiGet('/states').catch(() => [])
        : Promise.resolve(user.stateId ? [{ id: user.stateId, name: user.stateName || `State ${user.stateId}` }] : []);
      statesPromise.then(states => {
        if (!Array.isArray(states)) return;
        for (const s of states) {
          const opt = document.createElement('option');
          opt.value = String(s.id);
          opt.textContent = s.name;
          if (current.stateId != null && Number(current.stateId) === Number(s.id)) {
            opt.selected = true;
          }
          stateSel.appendChild(opt);
        }
      }).catch(() => {});
    }

    const readPayload = () => ({
      firstName: container.querySelector('#ud-first-name').value.trim(),
      lastName: container.querySelector('#ud-last-name').value.trim(),
      phone: container.querySelector('#ud-phone').value.trim(),
      email: container.querySelector('#ud-email').value.trim(),
      heardFrom: container.querySelector('#ud-heard-from').value.trim(),
      chapter: container.querySelector('#ud-chapter').value.trim(),
      organizationId: container.querySelector('#ud-org').value ? Number(container.querySelector('#ud-org').value) : null,
      stateId: container.querySelector('#ud-state')?.value ? Number(container.querySelector('#ud-state').value) : null,
      returningJudge: container.querySelector('#ud-returning-judge').checked,
      initialEmailConfirmation: container.querySelector('#ud-initial-email').checked,
      hasLaptop: container.querySelector('#ud-has-laptop').checked,
      finalConfirmation: container.querySelector('#ud-final-confirm').checked,
      judgingComplete: container.querySelector('#ud-judging-complete').checked,
      generalNotes: container.querySelector('#ud-general-notes').value,
    });

    const prevSnapshot = {
      firstName: current.firstName || '',
      lastName: current.lastName || '',
      phone: current.phone || '',
      email: current.email || '',
      heardFrom: current.heardFrom || '',
      chapter: current.chapter || '',
      returningJudge: Boolean(current.returningJudge),
      initialEmailConfirmation: Boolean(current.initialEmailConfirmation),
      hasLaptop: Boolean(current.hasLaptop),
      finalConfirmation: Boolean(current.finalConfirmation),
      judgingComplete: Boolean(current.judgingComplete),
      generalNotes: current.generalNotes || '',
    };
    const initialSnapStr = JSON.stringify(readPayload());

    const isPayloadValid = (p) => {
      if (!p.firstName && !p.lastName) return false;
      if (!p.email || !p.email.includes('@')) return false;
      if (p.phone && !/^\d{3}-\d{3}-\d{4}$/.test(p.phone)) return false;
      return true;
    };

    async function saveProfile({ fromAutosave = false } = {}) {
      const msgEl = container.querySelector('#ud-msg');
      msgEl.innerHTML = '';
      const payload = readPayload();
      if (!isPayloadValid(payload)) {
        msgEl.innerHTML = '<div class="error">Please enter a valid name, email address, and phone (555-444-1234 if provided).</div>';
        return;
      }
      try {
        if (cleanupAutosave) { cleanupAutosave(); cleanupAutosave = null; }
        const updated = await apiPatch('/admin/users/' + encodeURIComponent(String(id)), payload);
        renderProfileView(updated, fromAutosave ? 'User details auto-saved.' : 'User details saved.');
        showUndoToast({
          message: fromAutosave ? `Auto-saved "${updated.name}".` : `Updated "${updated.name}".`,
          onUndo: async () => {
            const reverted = await apiPatch('/admin/users/' + encodeURIComponent(String(id)), prevSnapshot);
            renderProfileView(reverted, 'Changes undone.');
          },
        });
      } catch (err) {
        msgEl.innerHTML = `<div class="error">${esc(err?.message || 'Failed to save user details')}</div>`;
      }
    }

    container.querySelector('#user-detail-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      await saveProfile({ fromAutosave: false });
    });

    container.querySelector('#ud-delete-user')?.addEventListener('click', async () => {
      if (!confirm(`Delete user ${current.name || current.email}? This cannot be undone.`)) return;
      try {
        await apiDelete(`/admin/users/${encodeURIComponent(id)}`);
        location.hash = '#/admin/users';
      } catch (err) {
        alert(err.message || 'Failed to delete user.');
      }
    });
    container.querySelector('#ud-header-save').addEventListener('click', async () => {
      await saveProfile({ fromAutosave: false });
    });

    cleanupAutosave = attachClickOutsideAutosave(container.querySelector('#user-detail-card'), {
      ignoreSelector: '#ud-header-save',
      isDirty: () => JSON.stringify(readPayload()) !== initialSnapStr,
      isValid: () => isPayloadValid(readPayload()),
      onSave: () => saveProfile({ fromAutosave: true }),
    });
  }

  renderProfileView(profile);
}
