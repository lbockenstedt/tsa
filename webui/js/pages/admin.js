import { apiGet, apiPost, apiPatch, apiPut, apiDelete, esc } from '../api.js';
import { mountSampleDataCard } from '../sample_panel.js';

export async function renderAdminStates(container, { user }) {
  if (!user.isSuperAdmin) {
    container.innerHTML = '<p>Access denied.</p>';
    return;
  }

  const states = await apiGet('/states');
  container.innerHTML = `
    <h2>Admin States</h2>
    <form id="add-state-form">
      <label for="state-name">Name:</label>
      <input type="text" id="state-name" name="name" required>
      <label for="state-code">Code:</label>
      <input type="text" id="state-code" name="code" required>
      <button type="submit">Add State</button>
    </form>
    <table id="states-table">
      <thead>
        <tr>
          <th>Name</th>
          <th>Code</th>
          <th>Event Count</th>
          <th>Actions</th>
        </tr>
      </thead>
      <tbody>
        ${states.map(s => `
          <tr>
            <td>${esc(s.name)}</td>
            <td>${esc(s.code)}</td>
            <td>${s.eventCount}</td>
            <td>
              <button data-delete-state="${s.id}">Delete</button>
            </td>
          </tr>
        `).join('')}
      </tbody>
    </table>
  `;

  document.getElementById('add-state-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const name = document.getElementById('state-name').value;
    const code = document.getElementById('state-code').value;
    await apiPost('/states', { name, code });
    renderAdminStates(container, { user });
  });

  document.querySelectorAll('#states-table button[data-delete-state]').forEach(button => {
    button.addEventListener('click', async () => {
      const stateId = button.getAttribute('data-delete-state');
      if (!confirm('Are you sure you want to delete this state?')) return;
      await apiDelete(`/states/${stateId}`);
      renderAdminStates(container, { user });
    });
  });
}

export async function renderAdminUsers(container, { user, notice = '' }) {
  const [users, states] = await Promise.all([apiGet('/admin/users'), apiGet('/states')]);
  container.innerHTML = `
    <h2>Admin Users</h2>
    ${notice ? `<div class="notice">${esc(notice)}</div>` : ''}
    <form id="create-user-form">
      <label for="user-name">Name:</label>
      <input type="text" id="user-name" name="name" required>
      <label for="user-email">Email:</label>
      <input type="email" id="user-email" name="email" required>
      <label for="user-password">Password:</label>
      <input type="password" id="user-password" name="password" required minlength="8">
      ${user.isSuperAdmin ? `
        <label for="user-vault-secret">Vault Secret Ref:</label>
        <input type="text" id="user-vault-secret" name="vaultSecretRef">
      ` : ''}
      <label for="user-role">Role:</label>
      <select id="user-role" name="role" required>
        ${user.isSuperAdmin ? `
          <option value="ADMIN">ADMIN</option>
        ` : ''}
        <option value="JUDGE">JUDGE</option>
        <option value="COMPETITOR">COMPETITOR</option>
        <option value="CHECKIN">CHECKIN</option>
      </select>
      <label for="user-state">State:</label>
      <select id="user-state" name="state" required>
        ${user.isSuperAdmin ? `
          <option value="">Global / Super Admin</option>
        ` : ''}
        ${states.map(s => `
          <option value="${s.id}" ${user.stateName === s.name ? 'selected' : ''}>${esc(s.name)}</option>
        `).join('')}
      </select>
      <label for="user-chapter">Chapter:</label>
      <input type="text" id="user-chapter" name="chapter">
      <button type="submit">Create User</button>
    </form>
    <h3>Pending Judge Approvals</h3>
    <ul id="pending-judge-approvals">
      ${users.filter(u => u.judgeRequested).map(u => `
        <li>
          ${esc(u.name)} (${esc(u.email)})
          <button data-approve-user="${u.id}">Approve as Judge</button>
          <button data-reject-user="${u.id}">Reject</button>
        </li>
      `).join('')}
    </ul>
    <h3>Users</h3>
    <table id="users-table">
      <thead>
        <tr>
          <th>Name</th>
          <th>Email</th>
          <th>State</th>
          <th>Chapter</th>
          <th>Role</th>
          <th>Actions</th>
        </tr>
      </thead>
      <tbody>
        ${users.map(u => `
          <tr>
            <td>${esc(u.name)}</td>
            <td>${esc(u.email)}</td>
            <td>${esc(u.stateName)}</td>
            <td>${esc(u.chapter)}</td>
            <td>
              <select data-role-user="${u.id}" ${u.id === user.id || (u.role === 'ADMIN' && !user.isSuperAdmin) ? 'disabled' : ''}>
                ${user.isSuperAdmin || u.role === 'ADMIN' ? `<option value="ADMIN" ${u.role === 'ADMIN' ? 'selected' : ''}>ADMIN</option>` : ''}
                <option value="JUDGE" ${u.role === 'JUDGE' ? 'selected' : ''}>JUDGE</option>
                <option value="COMPETITOR" ${u.role === 'COMPETITOR' ? 'selected' : ''}>COMPETITOR</option>
                <option value="CHECKIN" ${u.role === 'CHECKIN' ? 'selected' : ''}>CHECKIN</option>
              </select>
            </td>
            <td>
              <button data-delete-user="${u.id}">Delete</button>
            </td>
          </tr>
        `).join('')}
      </tbody>
    </table>
  `;

  document.getElementById('create-user-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const name = document.getElementById('user-name').value;
    const email = document.getElementById('user-email').value;
    const password = document.getElementById('user-password').value;
    const role = document.getElementById('user-role').value;
    const stateVal = document.getElementById('user-state').value;
    const chapter = document.getElementById('user-chapter').value;
    const vaultSecretRef = user.isSuperAdmin ? document.getElementById('user-vault-secret').value : null;
    try {
      await apiPost('/admin/users', { name, email, password: password || null, role, stateId: stateVal ? Number(stateVal) : null, chapter, vaultPasswordSecret: vaultSecretRef });
      renderAdminUsers(container, { user });
    } catch (error) {
      const errorBanner = document.createElement('div');
      errorBanner.style.color = 'red';
      errorBanner.innerText = `Error: ${esc(error.message)}`;
      container.insertBefore(errorBanner, container.firstChild);
    }
  });

  document.querySelectorAll('#pending-judge-approvals button[data-approve-user]').forEach(button => {
    button.addEventListener('click', async () => {
      const userId = button.getAttribute('data-approve-user');
      await apiPost(`/admin/users/${userId}/approve-judge`);
      renderAdminUsers(container, { user });
    });
  });

  document.querySelectorAll('#pending-judge-approvals button[data-reject-user]').forEach(button => {
    button.addEventListener('click', async () => {
      const userId = button.getAttribute('data-reject-user');
      await apiPost(`/admin/users/${userId}/reject-judge`);
      renderAdminUsers(container, { user });
    });
  });

  const usersById = new Map(users.map(u => [String(u.id), u]));
  document.querySelectorAll('#users-table select[data-role-user]').forEach(select => {
    const rowUser = usersById.get(select.getAttribute('data-role-user'));
    if (rowUser) select.value = rowUser.role;
    select.addEventListener('change', async (e) => {
      const userId = select.getAttribute('data-role-user');
      const nextRole = e.target.value;
      select.disabled = true;
      try {
        const updated = await apiPatch('/admin/users/' + userId + '/role', { role: nextRole });
        await renderAdminUsers(container, { user, notice: `Updated ${updated.name} role to ${updated.role}.` });
      } catch (error) {
        await renderAdminUsers(container, { user });
        const errorBanner = document.createElement('div');
        errorBanner.className = 'error';
        errorBanner.textContent = `Failed to update role: ${error.message || String(error)}`;
        container.insertBefore(errorBanner, container.firstChild);
      }
    });
  });

  document.querySelectorAll('#users-table button[data-delete-user]').forEach(button => {
    button.addEventListener('click', async () => {
      const userId = button.getAttribute('data-delete-user');
      if (!confirm('Are you sure you want to delete this user?')) return;
      await apiDelete(`/admin/users/${userId}`);
      renderAdminUsers(container, { user });
    });
  });
}

export async function renderAdminSystem(container, { user }, preloadedStatus = null) {
  if (!user.isSuperAdmin) {
    container.innerHTML = '<p>Access denied.</p>';
    return;
  }

  const [updateStatus, vaultConfig] = await Promise.all([preloadedStatus || apiGet('/admin/update/status?fetch=true'), apiGet('/admin/vault')]);
  container.innerHTML = `
    <h2>Admin System</h2>
    <h3>At-Rest Encryption & Cloud Vault</h3>
    <p>Fernet At-Rest PII Encryption: Active</p>
    <label for="vault-provider">Provider:</label>
    <select id="vault-provider" name="provider">
      <option value="none" ${vaultConfig.provider === 'none' ? 'selected' : ''}>none (Local Fernet Key)</option>
      <option value="azure" ${vaultConfig.provider === 'azure' ? 'selected' : ''}>azure (Azure Key Vault)</option>
      <option value="oci" ${vaultConfig.provider === 'oci' ? 'selected' : ''}>oci (OCI Vault)</option>
    </select>
    <div id="vault-config-fields">
      ${vaultConfig.provider === 'azure' ? `
        <label for="vault-url">Vault URL:</label>
        <input type="text" id="vault-url" name="vaultUrl" value="${esc(vaultConfig.azure.vault_url || '')}">
        <label for="use-managed-identity">Use Managed Identity:</label>
        <input type="checkbox" id="use-managed-identity" name="useManagedIdentity" ${vaultConfig.azure.use_managed_identity ? 'checked' : ''}>
        <label for="tenant-id">Tenant ID:</label>
        <input type="text" id="tenant-id" name="tenantId" value="${esc(vaultConfig.azure.tenant_id || '')}">
        <label for="client-id">Client ID:</label>
        <input type="text" id="client-id" name="clientId" value="${esc(vaultConfig.azure.client_id || '')}">
        <label for="client-secret">Client Secret:</label>
        <input type="password" id="client-secret" name="clientSecret" value="${esc(vaultConfig.azure.client_secret || '')}">
      ` : ''}
      ${vaultConfig.provider === 'oci' ? `
        <label for="region">Region:</label>
        <input type="text" id="region" name="region" value="${esc(vaultConfig.oci.region || '')}">
        <label for="tenancy-ocid">Tenancy OCID:</label>
        <input type="text" id="tenancy-ocid" name="tenancyOcid" value="${esc(vaultConfig.oci.tenancy_ocid || '')}">
        <label for="user-ocid">User OCID:</label>
        <input type="text" id="user-ocid" name="userOcid" value="${esc(vaultConfig.oci.user_ocid || '')}">
        <label for="fingerprint">Fingerprint:</label>
        <input type="text" id="fingerprint" name="fingerprint" value="${esc(vaultConfig.oci.fingerprint || '')}">
        <label for="key-path">Key Path:</label>
        <input type="text" id="key-path" name="keyPath" value="${esc(vaultConfig.oci.key_path || '')}">
        <label for="vault-ocid">Vault OCID:</label>
        <input type="text" id="vault-ocid" name="vaultOcid" value="${esc(vaultConfig.oci.vault_ocid || '')}">
        <label for="compartment-ocid">Compartment OCID:</label>
        <input type="text" id="compartment-ocid" name="compartmentOcid" value="${esc(vaultConfig.oci.compartment_ocid || '')}">
        <label for="key-ocid">Key OCID:</label>
        <input type="text" id="key-ocid" name="keyOcid" value="${esc(vaultConfig.oci.key_ocid || '')}">
      ` : ''}
    </div>
    <button id="btn-save-vault">Save Vault Config</button>
    <button id="btn-test-vault">Test Connection</button>
    <p id="vault-config-feedback"></p>
    <h3>System & Nightly Updates</h3>
    <p>Git Branch: ${esc(updateStatus.branch)}</p>
    <p>Installed Commit: ${esc(updateStatus.localCommit)}</p>
    <p>Remote Commit: ${esc(updateStatus.remoteCommit)}</p>
    <p>Last-Known-Good Commit: ${esc(updateStatus.lastGoodCommit)}</p>
    <p>Update Available: ${updateStatus.updateAvailable ? 'Yes' : 'No'}</p>
    <p>Maintenance Window Active: ${updateStatus.maintenanceWindowActive ? 'Yes' : 'No'}</p>
    <p>Watchdog Active: ${updateStatus.watchdogActive ? 'Yes' : 'No'}</p>
    <button id="btn-check-updates">Check for updates</button>
    <button id="btn-apply-update">Update now</button>
    <p id="update-feedback"></p>
    <h3>Email Services (SMTP &amp; IMAP)</h3>
    <p>Configure outbound SMTP, inbound IMAP processing, and judge confirmation templates on the <a href="#/admin/email">Email page</a>.</p>
    <div id="sample-data-host"></div>
  `;

  if (updateStatus.checkError) {
    document.getElementById('update-feedback').innerText = `Update check warning: ${updateStatus.checkError}`;
  }

  mountSampleDataCard(container.querySelector('#sample-data-host'));

  document.getElementById('vault-provider').addEventListener('change', () => {
    renderVaultConfigFields();
  });

  document.getElementById('btn-save-vault').addEventListener('click', async () => {
    const provider = document.getElementById('vault-provider').value;
    const config = {
      provider,
    };
    if (provider === 'azure') {
      config.azure = {
        vault_url: document.getElementById('vault-url').value,
        use_managed_identity: document.getElementById('use-managed-identity').checked,
        tenant_id: document.getElementById('tenant-id').value,
        client_id: document.getElementById('client-id').value,
        client_secret: document.getElementById('client-secret').value,
      };
    } else if (provider === 'oci') {
      config.oci = {
        region: document.getElementById('region').value,
        tenancy_ocid: document.getElementById('tenancy-ocid').value,
        user_ocid: document.getElementById('user-ocid').value,
        fingerprint: document.getElementById('fingerprint').value,
        key_path: document.getElementById('key-path').value,
        vault_ocid: document.getElementById('vault-ocid').value,
        compartment_ocid: document.getElementById('compartment-ocid').value,
        key_ocid: document.getElementById('key-ocid').value,
      };
    }
    await apiPut('/admin/vault', config);
    document.getElementById('vault-config-feedback').innerText = 'Vault config saved successfully!';
  });

  document.getElementById('btn-test-vault').addEventListener('click', async () => {
    try {
      const res = await apiPost('/admin/vault/test');
      document.getElementById('vault-config-feedback').innerText = res.message || (res.ok ? 'OK' : 'Failed');
    } catch (error) {
      document.getElementById('vault-config-feedback').innerText = `Connection test failed: ${esc(error.message)}`;
    }
  });

  function renderVaultConfigFields() {
    const provider = document.getElementById('vault-provider').value;
    const fieldsContainer = document.getElementById('vault-config-fields');
    fieldsContainer.innerHTML = '';
    if (provider === 'azure') {
      fieldsContainer.innerHTML += `
        <label for="vault-url">Vault URL:</label>
        <input type="text" id="vault-url" name="vaultUrl">
        <label for="use-managed-identity">Use Managed Identity:</label>
        <input type="checkbox" id="use-managed-identity" name="useManagedIdentity">
        <label for="tenant-id">Tenant ID:</label>
        <input type="text" id="tenant-id" name="tenantId">
        <label for="client-id">Client ID:</label>
        <input type="text" id="client-id" name="clientId">
        <label for="client-secret">Client Secret:</label>
        <input type="password" id="client-secret" name="clientSecret">
      `;
    } else if (provider === 'oci') {
      fieldsContainer.innerHTML += `
        <label for="region">Region:</label>
        <input type="text" id="region" name="region">
        <label for="tenancy-ocid">Tenancy OCID:</label>
        <input type="text" id="tenancy-ocid" name="tenancyOcid">
        <label for="user-ocid">User OCID:</label>
        <input type="text" id="user-ocid" name="userOcid">
        <label for="fingerprint">Fingerprint:</label>
        <input type="text" id="fingerprint" name="fingerprint">
        <label for="key-path">Key Path:</label>
        <input type="text" id="key-path" name="keyPath">
        <label for="vault-ocid">Vault OCID:</label>
        <input type="text" id="vault-ocid" name="vaultOcid">
        <label for="compartment-ocid">Compartment OCID:</label>
        <input type="text" id="compartment-ocid" name="compartmentOcid">
        <label for="key-ocid">Key OCID:</label>
        <input type="text" id="key-ocid" name="keyOcid">
      `;
    }
  }

  document.getElementById('btn-check-updates').addEventListener('click', async () => {
    const btn = document.getElementById('btn-check-updates');
    const fb = document.getElementById('update-feedback');
    btn.disabled = true;
    fb.innerText = 'Checking GitHub for updates...';
    try {
      const fresh = await apiPost('/admin/update/check');
      renderAdminSystem(container, { user }, fresh);
    } catch (error) {
      fb.innerText = `Update check failed: ${error.message}`;
      btn.disabled = false;
    }
  });

  document.getElementById('btn-apply-update').addEventListener('click', async () => {
    const btn = document.getElementById('btn-apply-update');
    const fb = document.getElementById('update-feedback');
    btn.disabled = true;
    fb.innerText = 'Requesting update — waiting for watchdog to apply update and restart TSA (up to 2 minutes)...';
    try {
      const initialHealth = await apiGet('/health');
      const initialBootId = initialHealth && initialHealth.bootId;
      await apiPost('/admin/update/apply', { force: true });
      for (let attempts = 0; attempts < 90; attempts++) {
        await new Promise(resolve => setTimeout(resolve, 2000));
        try {
          const health = await apiGet('/health');
          if (health && health.bootId && health.bootId !== initialBootId) {
            fb.innerText = 'TSA restarted with the new version — reloading...';
            location.reload();
            return;
          }
        } catch (_) {
          fb.innerText = 'TSA is restarting... waiting for service to come back online...';
        }
      }
      fb.innerText = 'Update did not finish restarting within 3 minutes. Check /var/log/tsa-watchdog.log and /var/log/tsa-update-restart.log on the VM.';
      btn.disabled = false;
    } catch (error) {
      fb.innerText = `Update failed: ${error.message}`;
      btn.disabled = false;
    }
  });
}

export async function renderAdminOrganizations(container, { user }) {
  if (!user || user.role !== 'ADMIN') {
    container.innerHTML = '<p>Access denied.</p>';
    return;
  }

  const [orgs, events, sessions, states] = await Promise.all([
    apiGet('/organizations'),
    apiGet('/events'),
    apiGet('/sessions'),
    user.isSuperAdmin ? apiGet('/states') : Promise.resolve([{ id: user.stateId, name: user.stateName, code: '' }]),
  ]);

  const publicEvents = events.filter(e => (e.category || 'PUBLIC') === 'PUBLIC');
  const publicSessions = sessions.filter(s => (s.category || 'PUBLIC') === 'PUBLIC');

  const stateField = user.isSuperAdmin
    ? `<label for="org-state">State:</label>
       <select id="org-state">${states.map(s => `<option value="${s.id}">${esc(s.name)}</option>`).join('')}</select>`
    : `<input type="hidden" id="org-state" value="${esc(String(user.stateId))}">`;

  const checklistHtml = (stateId, selectedEventIds = [], selectedSessionIds = null, orgKey = 'create') => {
    const stateConfs = publicEvents.filter(ev => String(ev.stateId) === String(stateId));
    if (!stateConfs.length) return '<p class="muted">No public conferences for this state.</p>';
    return stateConfs.map(conf => {
      const confChecked = selectedEventIds.includes(conf.id);
      const confSessions = publicSessions.filter(s => String(s.eventId) === String(conf.id));
      const sessHtml = confSessions.map(s => {
        const sChecked = selectedSessionIds === null ? confChecked : selectedSessionIds.includes(s.id);
        return `<label><input type="checkbox" data-sess-cb="${esc(String(orgKey))}" data-parent-conf="${conf.id}" value="${s.id}" ${sChecked ? 'checked' : ''}> ${esc(s.name)}</label>`;
      }).join('') || '<span class="muted">No public individual events in this conference yet.</span>';
      return `
        <div class="org-conf-group">
          <div class="org-conf-header">
            <label><input type="checkbox" data-conf-cb="${esc(String(orgKey))}" value="${conf.id}" ${confChecked ? 'checked' : ''}> <strong>Conference: ${esc(conf.name)}</strong></label>
            ${confSessions.length ? `<span class="org-conf-actions"><button type="button" class="secondary btn-small" data-conf-all="${conf.id}" data-org-key="${esc(String(orgKey))}">All</button> <button type="button" class="secondary btn-small" data-conf-none="${conf.id}" data-org-key="${esc(String(orgKey))}">None</button></span>` : ''}
          </div>
          <div class="org-session-list">${sessHtml}</div>
        </div>`;
    }).join('');
  };

  const wireConfSessionPicker = (rootEl, orgKey) => {
    if (!rootEl) return;
    rootEl.querySelectorAll('[data-conf-cb]').forEach(cb => {
      cb.addEventListener('change', () => {
        const confId = cb.value;
        const childCbs = Array.from(rootEl.querySelectorAll(`[data-sess-cb][data-parent-conf="${confId}"]`));
        if (!cb.checked) {
          childCbs.forEach(c => { c.checked = false; });
        } else if (childCbs.length && !childCbs.some(c => c.checked)) {
          childCbs.forEach(c => { c.checked = true; });
        }
      });
    });
    rootEl.querySelectorAll('[data-sess-cb]').forEach(cb => {
      cb.addEventListener('change', () => {
        if (!cb.checked) return;
        const confId = cb.getAttribute('data-parent-conf');
        const confCb = rootEl.querySelector(`[data-conf-cb][value="${confId}"]`);
        if (confCb) confCb.checked = true;
      });
    });
    rootEl.querySelectorAll('[data-conf-all]').forEach(btn => {
      btn.addEventListener('click', () => {
        const confId = btn.getAttribute('data-conf-all');
        const confCb = rootEl.querySelector(`[data-conf-cb][value="${confId}"]`);
        if (confCb) confCb.checked = true;
        rootEl.querySelectorAll(`[data-sess-cb][data-parent-conf="${confId}"]`).forEach(c => { c.checked = true; });
      });
    });
    rootEl.querySelectorAll('[data-conf-none]').forEach(btn => {
      btn.addEventListener('click', () => {
        const confId = btn.getAttribute('data-conf-none');
        const confCb = rootEl.querySelector(`[data-conf-cb][value="${confId}"]`);
        if (confCb) confCb.checked = false;
        rootEl.querySelectorAll(`[data-sess-cb][data-parent-conf="${confId}"]`).forEach(c => { c.checked = false; });
      });
    });
  };

  const initialStateId = user.isSuperAdmin ? (states[0]?.id ?? '') : (user.stateId ?? '');

  container.innerHTML = `
    <h2>Organizations &amp; Filtered Event Links</h2>
    <div class="card">
      <form id="create-org-form">
        ${stateField}
        <input type="text" id="org-name" placeholder="Organization name (e.g. Acme Engineering)" required>
        <div id="org-event-checklist" class="org-event-checklist">${checklistHtml(initialStateId, [], [], 'create')}</div>
        <button type="submit">Create Organization &amp; Generate URL</button>
        <div id="org-form-msg"></div>
      </form>
    </div>
    <div id="org-list">
      ${orgs.map(org => `
        <div class="org-card">
          <h3>${esc(org.name)}</h3> <span>${esc(org.stateName || '')}</span>
          <div class="org-url-row">
            <input type="text" readonly value="${esc(window.location.origin + org.sharePath)}" data-org-url="${org.id}">
            <button type="button" class="secondary btn-small" data-copy-org="${org.id}">Copy Link</button>
            <a class="btn-small" href="${esc(org.sharePath)}">Open</a>
          </div>
          <div class="org-event-checklist">
            ${checklistHtml(org.stateId, org.allowedEventIds || [], org.allowedSessionIds ?? null, org.id)}
          </div>
          <button type="button" class="btn-small" data-save-org="${org.id}">Save Allowed Events</button>
          <button type="button" class="danger btn-small" data-delete-org="${org.id}">Delete</button>
        </div>
      `).join('')}
    </div>
  `;

  const stateSelect = document.getElementById('org-state');
  if (stateSelect && stateSelect.tagName === 'SELECT') {
    if (states.length === 0) {
      const checklist = document.getElementById('org-event-checklist');
      if (checklist) {
        checklist.innerHTML = '<p class="muted">No states are configured yet — add a state before creating an organization.</p>';
      }
      stateSelect.innerHTML = '<option value="">No states available</option>';
      stateSelect.disabled = true;
    }
    stateSelect.addEventListener('change', () => {
      const checklist = document.getElementById('org-event-checklist');
      if (checklist) {
        checklist.innerHTML = checklistHtml(stateSelect.value, [], [], 'create');
        wireConfSessionPicker(checklist, 'create');
      }
    });
  }

  wireConfSessionPicker(document.getElementById('org-event-checklist'), 'create');
  container.querySelectorAll('.org-card').forEach(card => {
    const saveBtn = card.querySelector('[data-save-org]');
    if (saveBtn) wireConfSessionPicker(card, saveBtn.getAttribute('data-save-org'));
  });

  document.getElementById('create-org-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const msg = document.getElementById('org-form-msg');
    const stateId = Number(document.getElementById('org-state').value);
    const name = document.getElementById('org-name').value;
    const allowedEventIds = Array.from(document.querySelectorAll('#org-event-checklist [data-conf-cb]:checked')).map(cb => Number(cb.value));
    const allowedSessionIds = Array.from(document.querySelectorAll('#org-event-checklist [data-sess-cb]:checked')).map(cb => Number(cb.value));
    try {
      await apiPost('/organizations', { stateId, name, allowedEventIds, allowedSessionIds });
      renderAdminOrganizations(container, { user });
    } catch (error) {
      msg.textContent = `Failed to create organization: ${error.message}`;
    }
  });

  document.querySelectorAll('[data-copy-org]').forEach(button => {
    button.addEventListener('click', async () => {
      const orgId = button.getAttribute('data-copy-org');
      const input = container.querySelector(`[data-org-url="${orgId}"]`);
      const url = input.value;
      try {
        await navigator.clipboard?.writeText(url);
        button.textContent = 'Copied!';
      } catch (_) {
        input.select();
        button.textContent = 'Selected — press Ctrl/Cmd+C';
      }
      setTimeout(() => { button.textContent = 'Copy Link'; }, 2000);
    });
  });

  document.querySelectorAll('[data-save-org]').forEach(button => {
    button.addEventListener('click', async () => {
      const orgId = button.getAttribute('data-save-org');
      const card = button.closest('.org-card');
      const allowedEventIds = Array.from(card.querySelectorAll('[data-conf-cb]:checked')).map(cb => Number(cb.value));
      const allowedSessionIds = Array.from(card.querySelectorAll('[data-sess-cb]:checked')).map(cb => Number(cb.value));
      try {
        await apiPatch(`/organizations/${orgId}`, { allowedEventIds, allowedSessionIds });
        button.textContent = 'Saved!';
        setTimeout(() => { button.textContent = 'Save Allowed Events'; }, 2000);
      } catch (error) {
        button.textContent = `Failed: ${error.message}`;
      }
    });
  });

  document.querySelectorAll('[data-delete-org]').forEach(button => {
    button.addEventListener('click', async () => {
      const orgId = button.getAttribute('data-delete-org');
      if (!confirm('Delete this organization and its share URL?')) return;
      try {
        await apiDelete(`/organizations/${orgId}`);
        renderAdminOrganizations(container, { user });
      } catch (error) {
        button.textContent = `Failed: ${error.message}`;
      }
    });
  });
}
