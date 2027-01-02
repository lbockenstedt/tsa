// webui/js/pages/membership.js — Chapters / Membership & Conference Registration pages
import { apiGet, apiPost, esc } from '../api.js';

function moduleDisabledNotice(flag, label) {
  return `<div class="alert alert-error">The ${esc(label)} module is disabled. An administrator can enable it under Admin → System → Feature Modules.</div>`;
}

async function fetchModuleStatus() {
  try {
    return await apiGet('/modules/status');
  } catch (_) {
    return { membership: false, registration: false, cms: false, rubricScore: false, examCenter: false };
  }
}

// ── Chapters / Membership ───────────────────────────────────────────────────

export async function renderMembership(container, { user }) {
  const flags = await fetchModuleStatus();
  if (!flags.membership) {
    container.innerHTML = `<h2>Chapters / Membership</h2>${moduleDisabledNotice('membership', 'Membership Management')}`;
    return;
  }

  const isAdmin = user && user.role === 'ADMIN';
  if (!isAdmin) {
    container.innerHTML = '<h2>Chapters / Membership</h2><p>Access denied.</p>';
    return;
  }

  const [chapters, members] = await Promise.all([apiGet('/chapters'), apiGet('/members')]);
  container.innerHTML = `
    <h2>Chapters / Membership</h2>
    <div class="card-grid">
      <div class="card">
        <h3>Chapters (${chapters.length})</h3>
        ${chapters.length ? `
          <table class="data-table">
            <thead><tr><th>Name</th><th>President</th><th>Email</th><th>State</th></tr></thead>
            <tbody>
              ${chapters.map((c) => `
                <tr>
                  <td>${esc(c.name)}</td>
                  <td>${esc(c.presidentName || '—')}</td>
                  <td>${esc(c.email || '—')}</td>
                  <td>${c.stateId ?? '—'}</td>
                </tr>`).join('')}
            </tbody>
          </table>` : '<p class="subtle">No chapters yet.</p>'}
        <div class="form-grid" style="margin-top:0.75rem;">
          <div><label for="ch-name">Chapter name:</label><input type="text" id="ch-name"></div>
          <div><label for="ch-president">President:</label><input type="text" id="ch-president"></div>
          <div><label for="ch-email">Email:</label><input type="email" id="ch-email"></div>
        </div>
        <div class="actions-right" style="margin-top:0.5rem;">
          <button type="button" id="btn-add-chapter">Add Chapter</button>
        </div>
        <p id="chapter-feedback"></p>
      </div>

      <div class="card">
        <h3>Members (${members.length})</h3>
        ${members.length ? `
          <table class="data-table">
            <thead><tr><th>Name</th><th>Email</th><th>Type</th><th>Status</th><th>Chapter</th></tr></thead>
            <tbody>
              ${members.map((m) => {
                const chapter = chapters.find((c) => c.id === m.chapterId);
                return `
                <tr>
                  <td>${esc(m.name)}</td>
                  <td>${esc(m.email)}</td>
                  <td>${esc(m.membershipType || 'STUDENT')}</td>
                  <td>${esc(m.status || 'ACTIVE')}</td>
                  <td>${esc(chapter ? chapter.name : '—')}</td>
                </tr>`;
              }).join('')}
            </tbody>
          </table>` : '<p class="subtle">No members yet.</p>'}
        <div class="form-grid" style="margin-top:0.75rem;">
          <div><label for="mem-name">Member name:</label><input type="text" id="mem-name"></div>
          <div><label for="mem-email">Email:</label><input type="email" id="mem-email"></div>
          <div>
            <label for="mem-chapter">Chapter:</label>
            <select id="mem-chapter">
              <option value="">— none —</option>
              ${chapters.map((c) => `<option value="${c.id}">${esc(c.name)}</option>`).join('')}
            </select>
          </div>
        </div>
        <div class="actions-right" style="margin-top:0.5rem;">
          <button type="button" id="btn-add-member">Add Member</button>
        </div>
        <p id="member-feedback"></p>
        <h3 style="margin-top:1rem;">CSV Import</h3>
        <p class="subtle">Columns: <code>name,email,chapter,stateId</code></p>
        <input type="file" id="mem-csv-file" accept=".csv,text/csv">
        <div class="actions-right" style="margin-top:0.5rem;">
          <button type="button" id="btn-import-members" class="secondary">Import CSV</button>
        </div>
        <p id="import-feedback"></p>
      </div>
    </div>
  `;

  document.getElementById('btn-add-chapter').addEventListener('click', async () => {
    const fb = document.getElementById('chapter-feedback');
    try {
      await apiPost('/chapters', {
        name: document.getElementById('ch-name').value,
        presidentName: document.getElementById('ch-president').value,
        email: document.getElementById('ch-email').value,
      });
      fb.innerText = 'Chapter added.';
      renderMembership(container, { user });
    } catch (err) {
      fb.innerText = err.message || 'Failed to add chapter.';
    }
  });

  document.getElementById('btn-add-member').addEventListener('click', async () => {
    const fb = document.getElementById('member-feedback');
    const chapterId = document.getElementById('mem-chapter').value;
    try {
      await apiPost('/members', {
        name: document.getElementById('mem-name').value,
        email: document.getElementById('mem-email').value,
        chapterId: chapterId ? Number(chapterId) : null,
      });
      fb.innerText = 'Member added.';
      renderMembership(container, { user });
    } catch (err) {
      fb.innerText = err.message || 'Failed to add member.';
    }
  });

  document.getElementById('btn-import-members').addEventListener('click', async () => {
    const fb = document.getElementById('import-feedback');
    const input = document.getElementById('mem-csv-file');
    if (!input.files || !input.files.length) {
      fb.innerText = 'Choose a CSV file first.';
      return;
    }
    const formData = new FormData();
    formData.append('file', input.files[0]);
    try {
      const res = await fetch('/api/members/import', {
        method: 'POST',
        credentials: 'include',
        body: formData,
      });
      const body = await res.json().catch(() => null);
      if (!res.ok) throw new Error((body && (body.error || body.detail)) || 'Import failed');
      fb.innerText = `Imported ${body.imported}, skipped ${body.skipped}.`;
      renderMembership(container, { user });
    } catch (err) {
      fb.innerText = err.message || 'Import failed.';
    }
  });
}

// ── Conference Registrations ────────────────────────────────────────────────

export async function renderRegistrations(container, { user }) {
  const flags = await fetchModuleStatus();
  if (!flags.registration) {
    container.innerHTML = `<h2>Conference Registration</h2>${moduleDisabledNotice('registration', 'Conference Registration')}`;
    return;
  }

  const isAdmin = user && user.role === 'ADMIN';
  const conferences = await apiGet('/conferences');
  let registrations = [];
  if (isAdmin) {
    try {
      registrations = await apiGet('/registrations');
    } catch (_) {
      registrations = [];
    }
  }

  container.innerHTML = `
    <h2>Conference Registration</h2>
    <div class="card-grid">
      <div class="card">
        <h3>Register for a Conference</h3>
        <div class="form-grid" style="margin-top:0.5rem;">
          <div class="span-full">
            <label for="reg-conference">Conference:</label>
            <select id="reg-conference">
              ${conferences.map((ev) => `<option value="${ev.id}">${esc(ev.name)}</option>`).join('')}
            </select>
          </div>
          <div><label for="reg-name">Registrant name:</label><input type="text" id="reg-name"></div>
          <div><label for="reg-email">Email:</label><input type="email" id="reg-email" value="${esc(user && user.email ? user.email : '')}"></div>
        </div>
        <div class="actions-right" style="margin-top:0.75rem;">
          <button type="button" id="btn-register">Register</button>
        </div>
        <p id="registration-feedback"></p>
        <p class="subtle">Fees are calculated automatically; chapter members receive a discount.</p>
      </div>

      ${isAdmin ? `
      <div class="card">
        <h3>Registrations (${registrations.length})</h3>
        ${registrations.length ? `
          <table class="data-table">
            <thead><tr><th>Invoice</th><th>Conference</th><th>Registrant</th><th>Fee</th><th>Status</th></tr></thead>
            <tbody>
              ${registrations.map((r) => `
                <tr>
                  <td>${esc(r.invoiceNumber || '—')}</td>
                  <td>${esc(r.conferenceName || r.conferenceId)}</td>
                  <td>${esc(r.name)} (${esc(r.email)})</td>
                  <td>$${Number(r.feeTotal ?? 0).toFixed(2)}${r.chapterMemberDiscount ? ' <span class="badge ok">member discount</span>' : ''}</td>
                  <td>${esc(r.status || 'CONFIRMED')}</td>
                </tr>`).join('')}
            </tbody>
          </table>` : '<p class="subtle">No registrations yet.</p>'}
      </div>` : ''}
    </div>
  `;

  const registerBtn = document.getElementById('btn-register');
  if (registerBtn) {
    registerBtn.addEventListener('click', async () => {
      const fb = document.getElementById('registration-feedback');
      const conferenceId = Number(document.getElementById('reg-conference').value);
      if (!conferenceId) {
        fb.innerText = 'Choose a conference first.';
        return;
      }
      try {
        const reg = await apiPost('/registrations', {
          conferenceId,
          name: document.getElementById('reg-name').value,
          email: document.getElementById('reg-email').value,
        });
        fb.innerText = `Registered — invoice ${reg.invoiceNumber}, total $${Number(reg.feeTotal).toFixed(2)}.`;
        if (isAdmin) renderRegistrations(container, { user });
      } catch (err) {
        fb.innerText = err.message || 'Registration failed.';
      }
    });
  }
}