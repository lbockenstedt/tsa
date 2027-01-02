import { apiGet, apiPost, apiPatch, apiPut, apiDelete, esc, toIsoLocal } from '../api.js';
import { attachClickOutsideAutosave, showUndoToast } from '../autosave_undo.js';
import { mountSampleDataCard } from '../sample_panel.js';
import { renderEmailServicesCard } from './admin_email_docs.js';

/**
 * Convert an ISO-8601 timestamp to a `<input type="datetime-local">` value.
 * Returns '' for empty/unparseable input.
 */
function toLocalInputValue(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  if (isNaN(d.getTime())) return '';
  const pad = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export async function renderAdminStates(container, { user }) {
  if (!user.isSuperAdmin) {
    container.innerHTML = '<p>Access denied.</p>';
    return;
  }

  const states = await apiGet('/states');
  container.innerHTML = `
    <h2>Admin States</h2>
    <div class="card">
      <form id="add-state-form">
        <div class="form-grid">
          <div>
            <label for="state-name">Name:</label>
            <input type="text" id="state-name" name="name" required>
          </div>
          <div>
            <label for="state-code">Code:</label>
            <input type="text" id="state-code" name="code" required>
          </div>
          <div class="actions-right">
            <button type="submit">Add State</button>
          </div>
        </div>
      </form>
    </div>
    <table id="states-table">
      <thead>
        <tr>
          <th>Name</th>
          <th>Code</th>
          <th>Conference Count</th>
          <th class="actions-col">Actions</th>
        </tr>
      </thead>
      <tbody>
        ${states.map(s => `
          <tr>
            <td>${esc(s.name)}</td>
            <td>${esc(s.code)}</td>
            <td>${s.conferenceCount}</td>
            <td class="actions-col">
              <button type="button" class="btn-small danger" data-delete-state="${s.id}">Delete</button>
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
    try {
      await apiPost('/states', { name, code });
      renderAdminStates(container, { user });
    } catch (err) {
      alert(err?.message || 'Failed to add state.');
    }
  });

  document.querySelectorAll('#states-table button[data-delete-state]').forEach(button => {
    button.addEventListener('click', async () => {
      const stateId = button.getAttribute('data-delete-state');
      if (!confirm('Are you sure you want to delete this state?')) return;
      try {
        await apiDelete(`/states/${stateId}`);
        renderAdminStates(container, { user });
      } catch (err) {
        alert(err?.message || 'Action failed.');
      }
    });
  });
}

export async function renderAdminUsers(container, { user, notice = '' }) {
  const [users, states] = await Promise.all([apiGet('/admin/users'), apiGet('/states')]);
  container.innerHTML = `
    <h2>Admin Users</h2>
    ${notice ? `<div class="notice">${esc(notice)}</div>` : ''}
    <div class="card">
      <form id="create-user-form" novalidate>
        <p class="subtle" style="margin-top:0;margin-bottom:0.75rem;"><b style="color:var(--danger,#c62828);">*</b> is required</p>
        <div class="form-grid">
          <div>
            <label for="user-first-name" style="display:inline-block;white-space:nowrap;">First Name <b style="color:var(--danger,#c62828);">*</b></label>
            <input type="text" id="user-first-name" name="firstName" required>
          </div>
          <div>
            <label for="user-last-name" style="display:inline-block;white-space:nowrap;">Last Name <b style="color:var(--danger,#c62828);">*</b></label>
            <input type="text" id="user-last-name" name="lastName" required>
          </div>
          <div>
            <label for="user-email" style="display:inline-block;white-space:nowrap;">Email <b style="color:var(--danger,#c62828);">*</b></label>
            <input type="email" id="user-email" name="email" required>
          </div>
          <div>
            <label for="user-password">Password:</label>
            <input type="password" id="user-password" name="password" minlength="8" disabled>
          </div>
          <div>
            <label for="user-chapter">Chapter (optional):</label>
            <input type="text" id="user-chapter" name="chapter">
          </div>
        </div>
        <div style="display:flex;flex-wrap:wrap;align-items:flex-end;gap:0.75rem;margin-top:0.75rem;">
          <div style="min-width:180px;">
            <label for="user-role" style="display:inline-block;white-space:nowrap;">Role <b style="color:var(--danger,#c62828);">*</b></label>
            <select id="user-role" name="role" required>
              ${user.isSuperAdmin ? `
                <option value="ADMIN">ADMIN</option>
              ` : ''}
              <option value="JUDGE">JUDGE</option>
              <option value="COMPETITOR">COMPETITOR</option>
              <option value="CHECKIN">CHECKIN</option>
            </select>
          </div>
          <div style="min-width:180px;">
            <label for="user-state" style="display:inline-block;white-space:nowrap;">State <b style="color:var(--danger,#c62828);">*</b></label>
            <select id="user-state" name="state" required>
              ${user.isSuperAdmin ? `
                <option value="">Global / Super Admin</option>
              ` : ''}
              ${states.map(s => `
                <option value="${s.id}" ${user.stateName === s.name ? 'selected' : ''}>${esc(s.name)}</option>
              `).join('')}
            </select>
          </div>
          <label style="display:flex !important;flex-direction:row !important;align-items:center;gap:0.45rem;font-weight:500;font-size:0.85rem;margin:0;padding-bottom:0.45rem;white-space:nowrap;">
            <input type="checkbox" id="admin-gen-pw" name="generatePassword" checked style="width:auto;margin:0;flex-shrink:0;">
            <span>Generate Password</span>
          </label>
        </div>
        <div class="actions-right" style="margin-top:0.75rem;">
          <button type="submit">Create User</button>
        </div>
      </form>
    </div>
    <div class="card">
      <div class="card-header-row">
        <h3>Change Password</h3>
      </div>
      <form id="change-password-form">
        <div class="form-grid">
          <div>
            <label for="cp-current">Current Password:</label>
            <input type="password" id="cp-current" name="currentPassword" required autocomplete="current-password">
          </div>
          <div>
            <label for="cp-new">New Password:</label>
            <input type="password" id="cp-new" name="newPassword" required minlength="6" autocomplete="new-password">
          </div>
          <div>
            <label for="cp-confirm">Confirm New Password:</label>
            <input type="password" id="cp-confirm" name="confirmPassword" required minlength="6" autocomplete="new-password">
          </div>
          <div class="actions-right">
            <button type="submit" id="btn-update-password">Update Password</button>
          </div>
        </div>
        <p id="change-password-feedback"></p>
      </form>
    </div>
    <h3>Users</h3>
    <table id="users-table" class="data-table">
      <thead>
        <tr>
          <th>Name</th>
          <th>Email</th>
          <th>State</th>
          <th>Chapter</th>
          <th>Role</th>
          <th class="actions-col">Actions</th>
        </tr>
      </thead>
      <tbody>
        ${users.map(u => `
          <tr>
            <td><a href="#/admin/users/${u.id}"><strong>${esc(u.name)}</strong></a></td>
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
            <td class="actions-col">
              <a class="btn btn-small secondary" href="#/admin/users/${u.id}">Details</a>
              <button type="button" class="btn-small" data-reset-password-user="${u.id}">Reset Password</button>
              <button type="button" class="btn-small danger" data-delete-user="${u.id}">Delete</button>
            </td>
          </tr>
        `).join('')}
      </tbody>
    </table>
  `;

  const genPwCb = document.getElementById('admin-gen-pw');
  const pwInput = document.getElementById('user-password');
  if (genPwCb && pwInput) {
    genPwCb.addEventListener('change', () => {
      pwInput.disabled = genPwCb.checked;
      pwInput.required = !genPwCb.checked;
      if (genPwCb.checked) pwInput.value = '';
    });
  }

  document.getElementById('create-user-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const firstName = document.getElementById('user-first-name').value.trim();
    const lastName = document.getElementById('user-last-name').value.trim();
    const name = `${firstName} ${lastName}`.trim();
    const email = document.getElementById('user-email').value;
    const genPw = Boolean(genPwCb?.checked);
    const password = pwInput ? pwInput.value : '';
    const role = document.getElementById('user-role').value;
    const stateVal = document.getElementById('user-state').value;
    const chapter = document.getElementById('user-chapter').value;
    const submitBtn = e.target.querySelector('button[type="submit"]');
    if (submitBtn) {
      submitBtn.disabled = true;
      submitBtn.textContent = 'Creating…';
    }
    try {
      const created = await apiPost('/admin/users', { name, email, password: genPw ? null : (password || null), generatePassword: genPw, sendPasswordEmail: genPw, role, stateId: stateVal ? Number(stateVal) : null, chapter });
      if (created?.generatedPassword && !created.emailSent) {
        alert(`User created. Email could not be sent (${created.emailError || 'SMTP not configured'}). Temporary password: ${created.generatedPassword}`);
      }
      await renderAdminUsers(container, { user });
      const okBanner = document.createElement('div');
      okBanner.className = 'note';
      okBanner.style.marginBottom = '0.75rem';
      okBanner.textContent = `User ${created?.email || email} created.${created?.emailSent ? ' Temporary password email sent.' : ''}`;
      container.insertBefore(okBanner, container.firstChild);
    } catch (error) {
      if (submitBtn) {
        submitBtn.disabled = false;
        submitBtn.textContent = 'Create User';
      }
      const errorBanner = document.createElement('div');
      errorBanner.style.color = 'red';
      errorBanner.innerText = `Error: ${esc(error.message)}`;
      container.insertBefore(errorBanner, container.firstChild);
    }
  });

  document.getElementById('change-password-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const btn = document.getElementById('btn-update-password');
    const fb = document.getElementById('change-password-feedback');
    const currentPassword = document.getElementById('cp-current').value;
    const newPassword = document.getElementById('cp-new').value;
    const confirmPassword = document.getElementById('cp-confirm').value;
    if (newPassword !== confirmPassword) {
      fb.innerText = 'New passwords do not match.';
      return;
    }
    btn.disabled = true;
    fb.innerText = 'Updating password...';
    try {
      const res = await apiPost('/auth/change-password', { currentPassword, newPassword });
      fb.innerText = res.message || 'Password updated.';
      e.target.reset();
    } catch (error) {
      fb.innerText = `Password update failed: ${error.message}`;
    }
    btn.disabled = false;
  });

  document.querySelectorAll('#pending-judge-approvals button[data-approve-user]').forEach(button => {
    button.addEventListener('click', async () => {
      const userId = button.getAttribute('data-approve-user');
      try {
        await apiPost(`/admin/users/${userId}/approve-judge`);
        renderAdminUsers(container, { user });
      } catch (err) {
        alert(err?.message || 'Action failed.');
      }
    });
  });

  document.querySelectorAll('#pending-judge-approvals button[data-reject-user]').forEach(button => {
    button.addEventListener('click', async () => {
      const userId = button.getAttribute('data-reject-user');
      try {
        await apiPost(`/admin/users/${userId}/reject-judge`);
        renderAdminUsers(container, { user });
      } catch (err) {
        alert(err?.message || 'Action failed.');
      }
    });
  });

  const usersById = new Map(users.map(u => [String(u.id), u]));
  document.querySelectorAll('#users-table select[data-role-user]').forEach(select => {
    const rowUser = usersById.get(select.getAttribute('data-role-user'));
    if (rowUser) select.value = rowUser.role;
    select.addEventListener('change', async (e) => {
      const userId = select.getAttribute('data-role-user');
      const nextRole = e.target.value;
      const prevRole = rowUser?.role;
      select.disabled = true;
      try {
        const updated = await apiPatch('/admin/users/' + userId + '/role', { role: nextRole });
        await renderAdminUsers(container, { user, notice: `Updated ${updated.name} role to ${updated.role}.` });
        if (prevRole && prevRole !== nextRole) {
          showUndoToast({
            message: `Changed ${updated.name} role to ${updated.role}.`,
            onUndo: async () => {
              await apiPatch('/admin/users/' + userId + '/role', { role: prevRole });
              await renderAdminUsers(container, { user, notice: `Restored ${updated.name} role to ${prevRole}.` });
            },
          });
        }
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
      try {
        await apiDelete(`/admin/users/${userId}`);
        renderAdminUsers(container, { user });
      } catch (err) {
        alert(err?.message || 'Action failed.');
      }
    });
  });

  document.querySelectorAll('#users-table button[data-reset-password-user]').forEach(button => {
    button.addEventListener('click', () => {
      const userId = button.getAttribute('data-reset-password-user');
      const rowUser = usersById.get(userId);
      const label = rowUser ? (rowUser.name || rowUser.email) : 'this user';

      const overlay = document.createElement('div');
      overlay.style.cssText = 'position:fixed;inset:0;background:rgba(0,0,0,0.45);display:flex;align-items:center;justify-content:center;z-index:200;';
      overlay.innerHTML = `
        <div class="card" role="dialog" aria-modal="true" aria-label="Reset password for ${esc(label)}" style="margin:0;width:min(26rem,92vw);">
          <h3>Reset Password for ${esc(label)}</h3>
          <form id="reset-password-form" style="display:flex;flex-direction:column;gap:0.6rem;">
            <label>New Password
              <input type="password" name="newPassword" required minlength="6" autocomplete="new-password">
            </label>
            <label>Confirm Password
              <input type="password" name="confirmPassword" required minlength="6" autocomplete="new-password">
            </label>
            <p id="reset-password-error" class="error" role="alert" style="display:none;margin:0;"></p>
            <div style="display:flex;gap:0.6rem;justify-content:flex-end;">
              <button type="button" class="btn-small secondary" data-reset-cancel>Cancel</button>
              <button type="submit" class="btn-small">Save Password</button>
            </div>
          </form>
        </div>`;
      document.body.appendChild(overlay);

      const close = () => overlay.remove();
      overlay.querySelector('[data-reset-cancel]').addEventListener('click', close);
      overlay.addEventListener('click', (e) => { if (e.target === overlay) close(); });

      overlay.querySelector('#reset-password-form').addEventListener('submit', async (e) => {
        e.preventDefault();
        const errEl = overlay.querySelector('#reset-password-error');
        const newPassword = overlay.querySelector('[name="newPassword"]').value;
        const confirmPassword = overlay.querySelector('[name="confirmPassword"]').value;
        if (newPassword.length < 6) {
          errEl.textContent = 'Password must be at least 6 characters.';
          errEl.style.display = 'block';
          return;
        }
        if (newPassword !== confirmPassword) {
          errEl.textContent = 'Passwords do not match.';
          errEl.style.display = 'block';
          return;
        }
        errEl.style.display = 'none';
        try {
          const res = await apiPost(`/admin/users/${userId}/password`, { newPassword });
          close();
          await renderAdminUsers(container, { user, notice: res.message || 'User password updated.' });
        } catch (error) {
          await renderAdminUsers(container, { user });
          const errorBanner = document.createElement('div');
          errorBanner.className = 'error';
          errorBanner.textContent = `Password reset failed: ${error.message || String(error)}`;
          container.insertBefore(errorBanner, container.firstChild);
        }
      });

      overlay.querySelector('[name="newPassword"]').focus();
    });
  });
}

export async function renderAdminSystem(container, { user }, preloadedStatus = null) {
  if (!user.isSuperAdmin) {
    container.innerHTML = '<p>Access denied.</p>';
    return;
  }

  const [updateStatus, vaultConfig, tlsStatus, entraConfig, chatConfig, modulesConfig, baseUrlConfig, portalConfig, linksConfig] = await Promise.all([preloadedStatus || apiGet('/admin/update/status?fetch=true'), apiGet('/admin/vault'), apiGet('/admin/tls'), apiGet('/admin/entra'), apiGet('/admin/chat'), apiGet('/admin/modules'), apiGet('/admin/base-url'), apiGet('/admin/portal-config'), apiGet('/public/links')]);
  const retentionHours = Number(chatConfig.retentionHours ?? 168);
  container.innerHTML = `
    <h2>Admin System</h2>
    <div class="card-grid">
      <div class="card">
        <div class="card-header-row">
          <h3>At-Rest Encryption &amp; Cloud Vault</h3>
          <span class="badge ok">Fernet Active</span>
        </div>
        <div class="form-grid" style="margin-bottom:0.65rem;">
          <div class="span-full">
            <label for="vault-provider">Provider:</label>
            <select id="vault-provider" name="provider">
              <option value="none" ${vaultConfig.provider === 'none' ? 'selected' : ''}>none (Local Fernet Key)</option>
              <option value="azure" ${vaultConfig.provider === 'azure' ? 'selected' : ''}>azure (Azure Key Vault)</option>
              <option value="oci" ${vaultConfig.provider === 'oci' ? 'selected' : ''}>oci (OCI Vault)</option>
            </select>
          </div>
        </div>
        <div id="vault-config-fields" class="form-grid">
          ${vaultConfig.provider === 'azure' ? `
            <div><label for="vault-url">Vault URL:</label><input type="text" id="vault-url" name="vaultUrl" value="${esc(vaultConfig.azure.vault_url || '')}"></div>
            <div><label for="tenant-id">Tenant ID:</label><input type="text" id="tenant-id" name="tenantId" value="${esc(vaultConfig.azure.tenant_id || '')}"></div>
            <div><label for="client-id">Client ID:</label><input type="text" id="client-id" name="clientId" value="${esc(vaultConfig.azure.client_id || '')}"></div>
            <div><label for="client-secret">Client Secret:</label><input type="password" id="client-secret" name="clientSecret" value="${esc(vaultConfig.azure.client_secret || '')}"></div>
            <div class="span-full"><label><input type="checkbox" id="use-managed-identity" name="useManagedIdentity" ${vaultConfig.azure.use_managed_identity ? 'checked' : ''}> Use Managed Identity</label></div>
          ` : ''}
          ${vaultConfig.provider === 'oci' ? `
            <div><label for="region">Region:</label><input type="text" id="region" name="region" value="${esc(vaultConfig.oci.region || '')}"></div>
            <div><label for="tenancy-ocid">Tenancy OCID:</label><input type="text" id="tenancy-ocid" name="tenancyOcid" value="${esc(vaultConfig.oci.tenancy_ocid || '')}"></div>
            <div><label for="user-ocid">User OCID:</label><input type="text" id="user-ocid" name="userOcid" value="${esc(vaultConfig.oci.user_ocid || '')}"></div>
            <div><label for="fingerprint">Fingerprint:</label><input type="text" id="fingerprint" name="fingerprint" value="${esc(vaultConfig.oci.fingerprint || '')}"></div>
            <div><label for="key-path">Key Path:</label><input type="text" id="key-path" name="keyPath" value="${esc(vaultConfig.oci.key_path || '')}"></div>
            <div><label for="vault-ocid">Vault OCID:</label><input type="text" id="vault-ocid" name="vaultOcid" value="${esc(vaultConfig.oci.vault_ocid || '')}"></div>
            <div><label for="compartment-ocid">Compartment OCID:</label><input type="text" id="compartment-ocid" name="compartmentOcid" value="${esc(vaultConfig.oci.compartment_ocid || '')}"></div>
            <div><label for="key-ocid">Key OCID:</label><input type="text" id="key-ocid" name="keyOcid" value="${esc(vaultConfig.oci.key_ocid || '')}"></div>
          ` : ''}
        </div>
        <div class="actions-right" style="margin-top:0.75rem;">
          <button type="button" id="btn-test-vault" class="secondary">Test Connection</button>
          <button type="button" id="btn-save-vault">Save Vault Config</button>
        </div>
        <p id="vault-config-feedback"></p>
      </div>

      <div class="card">
        <div class="card-header-row">
          <h3>System &amp; Nightly Updates</h3>
          <div class="actions-right">
            <button type="button" id="btn-check-updates" class="secondary btn-small">Check for updates</button>
            <button type="button" id="btn-apply-update" class="btn-small">Update now</button>
          </div>
        </div>
        <div class="kv-grid">
          <div class="kv-item"><strong>Branch:</strong> ${esc(updateStatus.branch)}</div>
          <div class="kv-item span-full"><strong>Installed:</strong> ${esc(updateStatus.localCommit)}</div>
          <div class="kv-item span-full"><strong>Remote:</strong> ${esc(updateStatus.remoteCommit)}</div>
          <div class="kv-item span-full"><strong>Last Good:</strong> ${esc(updateStatus.lastGoodCommit)}</div>
          <div class="kv-item"><strong>Update Available:</strong> ${updateStatus.updateAvailable ? 'Yes' : 'No'}</div>
          <div class="kv-item"><strong>Maintenance Window:</strong> ${updateStatus.maintenanceWindowActive ? 'Yes' : 'No'}</div>
          <div class="kv-item"><strong>Watchdog Active:</strong> ${updateStatus.watchdogActive ? 'Yes' : 'No'}</div>
        </div>
        <p id="update-feedback"></p>
      </div>

      <div class="card">
        <div class="card-header-row">
          <h3>Public Base URL</h3>
        </div>
        <p class="subtle" style="margin-top:0;">Base URL used in email links (e.g. judge signup confirmations). Leave blank to fall back to the <code>APP_BASE_URL</code> environment setting.</p>
        <div class="form-grid" style="margin-top:0.65rem;">
          <div class="span-full">
            <label for="base-url">Public Base URL:</label>
            <input type="url" id="base-url" name="baseUrl" value="${esc(baseUrlConfig.url || '')}" placeholder="https://tsa.example.org">
          </div>
        </div>
        <div class="actions-right" style="margin-top:0.75rem;">
          <button type="button" id="btn-save-base-url">Save</button>
        </div>
        <p id="base-url-feedback"></p>
      </div>

      <div class="card">
        <div class="card-header-row">
          <h3>TLS / Let's Encrypt (DNS-01)</h3>
          <span class="badge ${tlsStatus.certExpiresAt ? 'ok' : ''}">${tlsStatus.certExpiresAt ? 'Certificate Active' : 'No Certificate'}</span>
        </div>
        <div class="kv-grid">
          <div class="kv-item"><strong>Domain:</strong> ${esc(tlsStatus.domain || '—')}</div>
          <div class="kv-item"><strong>Cert Expiry:</strong> ${esc(tlsStatus.certExpiresAt || '—')}</div>
          <div class="kv-item"><strong>Auto-Renew:</strong> ${tlsStatus.autoRenewEnabled ? 'Enabled' : 'Disabled'}</div>
          <div class="kv-item"><strong>DNS Credentials:</strong> ${tlsStatus.hasCredentials ? 'Saved' : 'Not configured'}</div>
        </div>
        ${tlsStatus.lastMessage ? `<p class="subtle">Last result: ${esc(tlsStatus.lastMessage)}</p>` : ''}
        <div class="form-grid" style="margin-top:0.65rem;">
          <div>
            <label for="tls-domain">Domain:</label>
            <input type="text" id="tls-domain" name="domain" placeholder="tsa.example.org" value="${esc(tlsStatus.domain || '')}" required>
          </div>
          <div>
            <label for="tls-email">Email:</label>
            <input type="email" id="tls-email" name="email" value="${esc(tlsStatus.email || '')}">
          </div>
          <div>
            <label for="tls-provider">DNS Provider:</label>
            <select id="tls-provider" name="dnsProvider">
              <option value="cloudflare" ${tlsStatus.dnsProvider === 'cloudflare' ? 'selected' : ''}>cloudflare</option>
              <option value="azure" ${tlsStatus.dnsProvider === 'azure' ? 'selected' : ''}>azure</option>
              <option value="route53" ${tlsStatus.dnsProvider === 'route53' ? 'selected' : ''}>route53</option>
              <option value="he" ${tlsStatus.dnsProvider === 'he' ? 'selected' : ''}>Hurricane Electric (he.net)</option>
              <option value="godaddy" ${tlsStatus.dnsProvider === 'godaddy' ? 'selected' : ''}>GoDaddy (godaddy.com)</option>
              <option value="manual" ${tlsStatus.dnsProvider === 'manual' ? 'selected' : ''}>Manual DNS TXT Record</option>
            </select>
          </div>
          <div id="tls-token-group" style="${tlsStatus.dnsProvider === 'manual' ? 'display:none;' : ''}">
            <label for="tls-token">API Token:</label>
            <input type="password" id="tls-token" name="apiToken" placeholder="${tlsStatus.hasCredentials ? '•••••••• (saved — leave blank to keep)' : 'DNS provider API token'}">
          </div>
          <div id="tls-manual-dns-info" class="span-full subtle" style="${tlsStatus.dnsProvider === 'manual' ? '' : 'display:none;'}padding:0.5rem 0.75rem;background:#f9fafb;border:1px solid #e5e7eb;border-radius:6px;">
            <strong>Manual DNS TXT Record:</strong> In your DNS provider (e.g. GoDaddy), add a <code>TXT</code> record for <code>_acme-challenge.${esc(tlsStatus.domain || '&lt;your-domain&gt;')}</code> with the challenge token returned by Certbot.
          </div>
        </div>
        <div class="actions-right" style="margin-top:0.75rem;">
          <button type="button" id="btn-complete-manual-tls" class="secondary" style="display:none;">Verify DNS &amp; Issue Certificate</button>
          <button type="button" id="btn-issue-tls">Issue &amp; Enable HTTPS</button>
          <button type="button" id="btn-test-renew" class="secondary">Test Auto-Renew</button>
        </div>
        <p id="tls-feedback"></p>
      </div>

      <div class="card">
        <div class="card-header-row">
          <h3>Entra ID SSO</h3>
          <span class="badge ${entraConfig.enabled ? 'ok' : ''}">${entraConfig.enabled ? 'Enabled' : 'Disabled'}</span>
        </div>
        <p class="subtle" style="margin-top:0;">Let users sign in with their Microsoft (Entra ID / Azure AD) account.</p>
        <div class="form-grid" style="margin-top:0.65rem;">
          <div class="span-full">
            <label><input type="checkbox" id="entra-enabled" ${entraConfig.enabled ? 'checked' : ''}> Enabled</label>
          </div>
          <div>
            <label for="entra-tenant">Tenant ID:</label>
            <input type="text" id="entra-tenant" name="tenantId" value="${esc(entraConfig.tenantId || '')}" placeholder="contoso.onmicrosoft.com or directory GUID">
          </div>
          <div>
            <label for="entra-client">Client ID:</label>
            <input type="text" id="entra-client" name="clientId" value="${esc(entraConfig.clientId || '')}">
          </div>
          <div>
            <label for="entra-secret">Client Secret:</label>
            <input type="password" id="entra-secret" name="clientSecret" placeholder="${entraConfig.hasClientSecret ? '•••••••• (saved — leave blank to keep)' : 'Application client secret'}">
          </div>
          <div>
            <label for="entra-admin-group">Admin Group ID:</label>
            <input type="text" id="entra-admin-group" name="adminGroupId" value="${esc(entraConfig.adminGroupId || '')}" placeholder="Entra ID group object GUID">
          </div>
          <div>
            <label for="entra-judge-group">Judge Group ID:</label>
            <input type="text" id="entra-judge-group" name="judgeGroupId" value="${esc(entraConfig.judgeGroupId || '')}" placeholder="Entra ID group object GUID">
          </div>
          <div>
            <label for="entra-student-group">Student Group ID:</label>
            <input type="text" id="entra-student-group" name="studentGroupId" value="${esc(entraConfig.studentGroupId || '')}" placeholder="Entra ID group object GUID">
          </div>
          <div class="span-full">
            <label><input type="checkbox" id="entra-require-group" ${entraConfig.requireGroupMembership ? 'checked' : ''}> Require Group Membership</label>
          </div>
        </div>
        <div class="actions-right" style="margin-top:0.75rem;">
          <button type="button" id="btn-save-entra">Save</button>
        </div>
        <p id="entra-feedback"></p>
      </div>

      <div class="card">
        <div class="card-header-row">
          <h3>Teams Live Chat</h3>
          <span class="badge ${chatConfig.enabled ? 'ok' : ''}">${chatConfig.enabled ? 'Enabled' : 'Disabled'}</span>
        </div>
        <p class="subtle" style="margin-top:0;">Bridge the in-app Live Support chat bubble to a Microsoft Teams channel. Messages post via Graph (OAuth2 email settings) or an incoming-webhook URL; Teams replies are pushed back to <code>/api/chat/teams-webhook</code>.</p>
        <div class="form-grid" style="margin-top:0.65rem;">
          <div class="span-full">
            <label><input type="checkbox" id="chat-enabled" ${chatConfig.enabled ? 'checked' : ''}> Enabled</label>
          </div>
          <div>
            <label for="chat-team-id">Team ID:</label>
            <input type="text" id="chat-team-id" name="teamId" value="${esc(chatConfig.teamId || '')}" placeholder="Team GUID">
          </div>
          <div>
            <label for="chat-channel-id">Channel ID:</label>
            <input type="text" id="chat-channel-id" name="channelId" value="${esc(chatConfig.channelId || '')}" placeholder="Channel GUID">
          </div>
          <div class="span-full">
            <label for="chat-webhook-url">Webhook URL:</label>
            <input type="text" id="chat-webhook-url" name="webhookUrl" value="${esc(chatConfig.webhookUrl || '')}" placeholder="https://... (used when Team/Channel ID are not set)">
          </div>
          <div>
            <label for="chat-retention-hours">Message Retention:</label>
            <select id="chat-retention-hours" name="retentionHours">
              <option value="24" ${retentionHours === 24 ? 'selected' : ''}>24 hours</option>
              <option value="48" ${retentionHours === 48 ? 'selected' : ''}>48 hours</option>
              <option value="168" ${retentionHours === 168 ? 'selected' : ''}>1 week (168 hours)</option>
              <option value="0" ${retentionHours === 0 ? 'selected' : ''}>Never</option>
            </select>
          </div>
        </div>
        <div class="actions-right" style="margin-top:0.75rem;">
          <button type="button" id="btn-purge-chat" class="secondary">Purge Messages Now</button>
          <button type="button" id="btn-save-chat">Save</button>
        </div>
        <p id="chat-config-feedback"></p>
      </div>

      <div class="card">
        <div class="card-header-row">
          <h3>Feature Modules</h3>
          <span class="badge ${Object.values(modulesConfig).some(Boolean) ? 'ok' : ''}">${Object.values(modulesConfig).some(Boolean) ? 'Modules Enabled' : 'All Off'}</span>
        </div>
        <p class="subtle" style="margin-top:0;">Toggle optional feature modules for this deployment. All modules are off by default; nav links and APIs for a module stay hidden/disabled until enabled.</p>
        <div class="form-grid" style="margin-top:0.65rem;">
          ${[['membership', 'Membership Management (Chapters &amp; Members)'], ['registration', 'Conference Registration'], ['cms', 'Content Management (CMS)'], ['rubricScore', 'Digital Scoring'], ['examCenter', 'Online Testing']].map(([key, label]) => `
            <div class="span-full" style="display:flex;justify-content:space-between;align-items:center;gap:1rem;padding:0.25rem 0;">
              <span>${label}</span>
              <select id="module-${key}" style="width:auto;min-width:120px;">
                <option value="false" ${!modulesConfig[key] ? 'selected' : ''}>Disabled</option>
                <option value="true" ${modulesConfig[key] ? 'selected' : ''}>Enabled</option>
              </select>
            </div>`).join('')}
        </div>
        <div class="actions-right" style="margin-top:0.75rem;">
          <button type="button" id="btn-save-modules">Save</button>
        </div>
        <p id="modules-feedback"></p>
      </div>

      <div class="card">
        <div class="card-header-row">
          <h3>Portal &amp; Timed Document Release</h3>
          <span class="badge ${portalConfig.releaseAt || portalConfig.hasPassword ? 'ok' : ''}">${portalConfig.releaseAt || portalConfig.hasPassword ? 'Configured' : 'Not Configured'}</span>
        </div>
        <p class="subtle" style="margin-top:0;">The public <a href="#/portal">Conference Portal</a> lists published conferences &amp; times and gates its Protected Documents behind a release time and access password. Leave the release time blank to allow unlocking as soon as the correct password is entered.</p>
        <div class="form-grid" style="margin-top:0.65rem;">
          <div>
            <label for="portal-release-at">Document Release Time:</label>
            <input type="datetime-local" id="portal-release-at" name="releaseAt" value="${esc(toLocalInputValue(portalConfig.releaseAt))}">
          </div>
          <div>
            <label for="portal-access-password">Access Password:</label>
            <input type="password" id="portal-access-password" name="accessPassword" placeholder="${portalConfig.hasPassword ? '•••••••• (saved — leave blank to keep)' : 'Portal access password'}" autocomplete="new-password">
          </div>
        </div>
        <div class="actions-right" style="margin-top:0.75rem;">
          <button type="button" id="btn-save-portal">Save</button>
        </div>
        <p id="portal-config-feedback"></p>
      </div>

      <div class="card">
        <div class="card-header-row">
          <h3>JudgePro External Link</h3>
          <span class="badge ${linksConfig.judgeProUrl ? 'ok' : ''}">${linksConfig.judgeProUrl ? 'Configured' : 'Not Configured'}</span>
        </div>
        <p class="subtle" style="margin-top:0;">When set, a <strong>JudgePro</strong> link opens in a new tab right after My Signups in the top navbar. Leave blank to hide it.</p>
        <div class="form-grid" style="margin-top:0.65rem;">
          <div class="span-full">
            <label for="judgepro-url">JudgePro URL:</label>
            <input type="url" id="judgepro-url" name="judgeProUrl" placeholder="https://judgepro.example.com" value="${esc(linksConfig.judgeProUrl || '')}">
          </div>
        </div>
        <div class="actions-right" style="margin-top:0.75rem;">
          <button type="button" id="btn-save-judgepro">Save</button>
        </div>
        <p id="judgepro-feedback"></p>
      </div>
    </div>
    <div id="email-services-host"></div>
    <div id="sample-data-host"></div>
  `;

  if (updateStatus.checkError) {
    document.getElementById('update-feedback').innerText = `Update check warning: ${updateStatus.checkError}`;
  }

  await renderEmailServicesCard(container.querySelector('#email-services-host'), { user });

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
    try {
      await apiPut('/admin/vault', config);
      document.getElementById('vault-config-feedback').innerText = 'Vault config saved successfully!';
    } catch (err) {
      alert(err?.message || 'Action failed.');
    }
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
        <div><label for="vault-url">Vault URL:</label><input type="text" id="vault-url" name="vaultUrl"></div>
        <div><label for="tenant-id">Tenant ID:</label><input type="text" id="tenant-id" name="tenantId"></div>
        <div><label for="client-id">Client ID:</label><input type="text" id="client-id" name="clientId"></div>
        <div><label for="client-secret">Client Secret:</label><input type="password" id="client-secret" name="clientSecret"></div>
        <div class="span-full"><label><input type="checkbox" id="use-managed-identity" name="useManagedIdentity"> Use Managed Identity</label></div>
      `;
    } else if (provider === 'oci') {
      fieldsContainer.innerHTML += `
        <div><label for="region">Region:</label><input type="text" id="region" name="region"></div>
        <div><label for="tenancy-ocid">Tenancy OCID:</label><input type="text" id="tenancy-ocid" name="tenancyOcid"></div>
        <div><label for="user-ocid">User OCID:</label><input type="text" id="user-ocid" name="userOcid"></div>
        <div><label for="fingerprint">Fingerprint:</label><input type="text" id="fingerprint" name="fingerprint"></div>
        <div><label for="key-path">Key Path:</label><input type="text" id="key-path" name="keyPath"></div>
        <div><label for="vault-ocid">Vault OCID:</label><input type="text" id="vault-ocid" name="vaultOcid"></div>
        <div><label for="compartment-ocid">Compartment OCID:</label><input type="text" id="compartment-ocid" name="compartmentOcid"></div>
        <div><label for="key-ocid">Key OCID:</label><input type="text" id="key-ocid" name="keyOcid"></div>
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

  document.getElementById('btn-save-base-url').addEventListener('click', async () => {
    const fb = document.getElementById('base-url-feedback');
    try {
      const res = await apiPut('/admin/base-url', { url: document.getElementById('base-url').value.trim() });
      fb.innerText = res.url ? `Saved — email links will use ${res.url}` : 'Saved — email links will use the env default.';
    } catch (err) {
      fb.innerText = err?.message || 'Save failed.';
    }
  });

  document.getElementById('tls-provider').addEventListener('change', (e) => {
    const isManual = e.target.value === 'manual';
    document.getElementById('tls-token-group').style.display = isManual ? 'none' : '';
    document.getElementById('tls-manual-dns-info').style.display = isManual ? '' : 'none';
    if (!isManual) {
      document.getElementById('btn-complete-manual-tls').style.display = 'none';
    }
  });

  document.getElementById('btn-complete-manual-tls').addEventListener('click', async () => {
    const btn = document.getElementById('btn-complete-manual-tls');
    const fb = document.getElementById('tls-feedback');
    btn.disabled = true;
    fb.innerText = 'Verifying your TXT record and issuing the certificate — this can take a minute...';
    try {
      const res = await apiPost('/admin/tls/manual-complete', {
        domain: document.getElementById('tls-domain').value,
      });
      if (res.ok) {
        document.getElementById('btn-complete-manual-tls').style.display = 'none';
        document.getElementById('tls-manual-dns-info').innerHTML =
          `<strong>Certificate issued:</strong> ${esc(res.domain || '')} is now served over HTTPS with auto-renew enabled.`;
        fb.innerText = `Certificate issued for ${res.domain} and HTTPS enabled.`;
      } else {
        fb.innerText = `certbot failed: ${res.output || res.message || 'unknown error'}`;
      }
    } catch (error) {
      fb.innerText = `Manual DNS completion failed: ${error.message}`;
    }
    btn.disabled = false;
  });

  document.getElementById('btn-issue-tls').addEventListener('click', async () => {
    const btn = document.getElementById('btn-issue-tls');
    const fb = document.getElementById('tls-feedback');
    const provider = document.getElementById('tls-provider').value;

    if (provider === 'manual') {
      btn.disabled = true;
      fb.innerText = 'Starting manual DNS-01 challenge — waiting for Certbot to generate the token...';
      try {
        const res = await apiPost('/admin/tls/manual-start', {
          domain: document.getElementById('tls-domain').value,
          email: document.getElementById('tls-email').value,
        });
        const info = document.getElementById('tls-manual-dns-info');
        info.style.display = '';
        info.innerHTML =
          `<strong>Manual DNS TXT Record:</strong> Add this record in your DNS provider (e.g. GoDaddy), ` +
          `then click <em>Verify DNS &amp; Issue Certificate</em>.<br>` +
          `<strong>Record name:</strong> <code>${esc(res.recordName)}</code><br>` +
          `<strong>Record value:</strong> <code>${esc(res.recordValue)}</code>`;
        document.getElementById('btn-complete-manual-tls').style.display = '';
        fb.innerText = `Challenge token generated for ${res.recordName}. Add the TXT record, then verify.`;
      } catch (error) {
        fb.innerText = `Manual DNS start failed: ${error.message}`;
      }
      btn.disabled = false;
      return;
    }

    btn.disabled = true;
    fb.innerText = 'Requesting certificate via DNS-01 — this can take a minute...';
    try {
      const res = await apiPost('/admin/tls/setup', {
        domain: document.getElementById('tls-domain').value,
        email: document.getElementById('tls-email').value,
        dnsProvider: document.getElementById('tls-provider').value,
        apiToken: document.getElementById('tls-token').value,
      });
      fb.innerText = res.ok
        ? `Certificate issued for ${res.domain} and HTTPS enabled.`
        : `certbot failed: ${res.output || res.message || 'unknown error'}`;
    } catch (error) {
      fb.innerText = `TLS setup failed: ${error.message}`;
    }
    btn.disabled = false;
  });

  document.getElementById('btn-test-renew').addEventListener('click', async () => {
    const btn = document.getElementById('btn-test-renew');
    const fb = document.getElementById('tls-feedback');
    btn.disabled = true;
    fb.innerText = 'Running certbot renew dry-run...';
    try {
      const res = await apiPost('/admin/tls/renew', { dryRun: true });
      fb.innerText = res.ok
        ? 'Auto-renew test succeeded — certificates renew without manual action.'
        : `Auto-renew test failed: ${res.output || res.message || 'unknown error'}`;
    } catch (error) {
      fb.innerText = `Auto-renew test failed: ${error.message}`;
    }
    btn.disabled = false;
  });

  document.getElementById('btn-save-entra').addEventListener('click', async () => {
    const btn = document.getElementById('btn-save-entra');
    const fb = document.getElementById('entra-feedback');
    btn.disabled = true;
    fb.innerText = 'Saving Entra ID SSO config...';
    try {
      const res = await apiPut('/admin/entra', {
        enabled: document.getElementById('entra-enabled').checked,
        tenantId: document.getElementById('entra-tenant').value,
        clientId: document.getElementById('entra-client').value,
        clientSecret: document.getElementById('entra-secret').value,
        adminGroupId: document.getElementById('entra-admin-group').value,
        judgeGroupId: document.getElementById('entra-judge-group').value,
        studentGroupId: document.getElementById('entra-student-group').value,
        requireGroupMembership: document.getElementById('entra-require-group').checked,
      });
      fb.innerText = res.enabled
        ? 'Entra ID SSO saved and enabled.'
        : 'Entra ID SSO saved (disabled).';
      const badge = btn.closest('.card')?.querySelector('.badge');
      if (badge) {
        badge.className = `badge ${res.enabled ? 'ok' : ''}`;
        badge.textContent = res.enabled ? 'Enabled' : 'Disabled';
      }
    } catch (error) {
      fb.innerText = `Save failed: ${error.message}`;
    }
    btn.disabled = false;
  });

  document.getElementById('btn-save-chat').addEventListener('click', async () => {
    const btn = document.getElementById('btn-save-chat');
    const fb = document.getElementById('chat-config-feedback');
    btn.disabled = true;
    fb.innerText = 'Saving Teams Live Chat config...';
    try {
      const res = await apiPut('/admin/chat', {
        enabled: document.getElementById('chat-enabled').checked,
        teamId: document.getElementById('chat-team-id').value.trim(),
        channelId: document.getElementById('chat-channel-id').value.trim(),
        webhookUrl: document.getElementById('chat-webhook-url').value.trim(),
        retentionHours: Number(document.getElementById('chat-retention-hours').value),
      });
      fb.innerText = res.enabled
        ? 'Teams Live Chat saved and enabled.'
        : 'Teams Live Chat saved (disabled).';
      const badge = btn.closest('.card')?.querySelector('.badge');
      if (badge) {
        badge.className = `badge ${res.enabled ? 'ok' : ''}`;
        badge.textContent = res.enabled ? 'Enabled' : 'Disabled';
      }
    } catch (error) {
      fb.innerText = `Save failed: ${error.message}`;
    }
    btn.disabled = false;
  });

  document.getElementById('btn-purge-chat').addEventListener('click', async () => {
    const btn = document.getElementById('btn-purge-chat');
    const fb = document.getElementById('chat-config-feedback');
    if (!confirm('Purge ALL live chat messages and thread meta for every user? This cannot be undone.')) return;
    btn.disabled = true;
    fb.innerText = 'Purging chat messages...';
    try {
      const res = await apiPost('/admin/chat/purge');
      fb.innerText = `Purged ${res.cleared} chat message${res.cleared === 1 ? '' : 's'}.`;
    } catch (error) {
      fb.innerText = `Purge failed: ${error.message}`;
    }
    btn.disabled = false;
  });

  document.getElementById('btn-save-modules').addEventListener('click', async () => {
    const btn = document.getElementById('btn-save-modules');
    const fb = document.getElementById('modules-feedback');
    btn.disabled = true;
    fb.innerText = 'Saving feature modules...';
    try {
      const res = await apiPut('/admin/modules', {
        membership: document.getElementById('module-membership').value === 'true',
        registration: document.getElementById('module-registration').value === 'true',
        cms: document.getElementById('module-cms').value === 'true',
        rubricScore: document.getElementById('module-rubricScore').value === 'true',
        examCenter: document.getElementById('module-examCenter').value === 'true',
      });
      const enabled = Object.values(res).filter(Boolean);
      fb.innerText = enabled.length
        ? `Feature modules saved. Enabled: ${enabled.join(', ')}.`
        : 'Feature modules saved (all off).';
      const badge = btn.closest('.card')?.querySelector('.badge');
      if (badge) {
        badge.className = `badge ${enabled.length ? 'ok' : ''}`;
        badge.textContent = enabled.length ? 'Modules Enabled' : 'All Off';
      }
    } catch (error) {
      fb.innerText = `Save failed: ${error.message}`;
    }
    btn.disabled = false;
  });

  document.getElementById('btn-save-portal').addEventListener('click', async () => {
    const btn = document.getElementById('btn-save-portal');
    const fb = document.getElementById('portal-config-feedback');
    const releaseInput = document.getElementById('portal-release-at').value;
    const password = document.getElementById('portal-access-password').value;
    const body = { releaseAt: releaseInput ? toIsoLocal(releaseInput) : '' };
    if (password) body.accessPassword = password;
    btn.disabled = true;
    fb.innerText = 'Saving portal config...';
    try {
      const res = await apiPut('/admin/portal-config', body);
      fb.innerText = 'Portal config saved.' + (res.releaseAt ? ` Documents release at ${res.releaseAt}.` : ' No release time set — password-only unlock.') + (res.hasPassword ? ' Access password saved.' : '');
      const badge = btn.closest('.card')?.querySelector('.badge');
      if (badge) {
        badge.className = 'badge ok';
        badge.textContent = 'Configured';
      }
      document.getElementById('portal-access-password').value = '';
    } catch (error) {
      fb.innerText = `Save failed: ${error.message}`;
    }
    btn.disabled = false;
  });

  document.getElementById('btn-save-judgepro').addEventListener('click', async () => {
    const btn = document.getElementById('btn-save-judgepro');
    const fb = document.getElementById('judgepro-feedback');
    const url = document.getElementById('judgepro-url').value.trim();
    btn.disabled = true;
    fb.innerText = 'Saving JudgePro link...';
    try {
      const res = await apiPut('/admin/links', { judgeProUrl: url });
      fb.innerText = res.judgeProUrl ? `Saved — the JudgePro link will appear in the top navbar.` : 'Saved — the JudgePro link is hidden.';
      const badge = btn.closest('.card')?.querySelector('.badge');
      if (badge) {
        badge.className = res.judgeProUrl ? 'badge ok' : 'badge';
        badge.textContent = res.judgeProUrl ? 'Configured' : 'Not Configured';
      }
    } catch (error) {
      fb.innerText = `Save failed: ${error.message}`;
    }
    btn.disabled = false;
  });
}

export async function renderAdminOrganizations(container, { user }) {
  if (!user || user.role !== 'ADMIN') {
    container.innerHTML = '<p>Access denied.</p>';
    return;
  }

  const [orgs, conferences, events, states] = await Promise.all([
    apiGet('/organizations'),
    apiGet('/conferences'),
    apiGet('/events'),
    user.isSuperAdmin ? apiGet('/states') : Promise.resolve([{ id: user.stateId, name: user.stateName, code: '' }]),
  ]);

  const publicEvents = conferences.filter(e => (e.category || 'PUBLIC') === 'PUBLIC');
  const publicSessions = events.filter(s => (s.category || 'PUBLIC') === 'PUBLIC');

  const stateField = user.isSuperAdmin
    ? `<label for="org-state">State:</label>
       <select id="org-state">${states.map(s => `<option value="${s.id}">${esc(s.name)}</option>`).join('')}</select>`
    : `<input type="hidden" id="org-state" value="${esc(String(user.stateId))}">`;

  const checklistHtml = (stateId, selectedEventIds = [], selectedSessionIds = null, orgKey = 'create') => {
    const stateConfs = publicEvents.filter(ev => String(ev.stateId) === String(stateId));
    if (!stateConfs.length) return '<p class="muted">No public conferences for this state.</p>';
    return stateConfs.map(conf => {
      const confChecked = selectedEventIds.includes(conf.id);
      const confSessions = publicSessions.filter(s => String(s.conferenceId) === String(conf.id));
      const sessHtml = confSessions.map(s => {
        const sChecked = selectedSessionIds === null ? confChecked : selectedSessionIds.includes(s.id);
        return `<label><input type="checkbox" data-sess-cb="${esc(String(orgKey))}" data-parent-conf="${conf.id}" value="${s.id}" ${sChecked ? 'checked' : ''}> ${esc(s.name)}</label>`;
      }).join('') || '<span class="muted">No public individual conferences in this conference yet.</span>';
      return `
        <div class="org-conf-group">
          <div class="org-conf-header">
            <label><input type="checkbox" data-conf-cb="${esc(String(orgKey))}" value="${conf.id}" ${confChecked ? 'checked' : ''}> <strong>Conference: ${esc(conf.name)}</strong></label>
            ${confSessions.length ? `<span class="org-conf-actions"><button type="button" class="secondary btn-small" data-conf-all="${conf.id}" data-org-key="${esc(String(orgKey))}">All</button> <button type="button" class="secondary btn-small" data-conf-none="${conf.id}" data-org-key="${esc(String(orgKey))}">None</button></span>` : ''}
          </div>
          <div class="org-event-list">${sessHtml}</div>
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
    <div class="card-header-row" style="margin-bottom:1rem;">
      <h2 style="margin:0;">Organizations &amp; Filtered Conference Links</h2>
      <button type="button" class="btn-primary" onclick="window.location.hash='#/admin/orgs/new'">Create Organization</button>
    </div>
    <div id="org-list">
      ${orgs.map(org => `
        <div class="org-card" data-org-card="${org.id}">
          <div class="card-header-row">
            <div>
              <h3>${esc(org.name)}</h3>
              <span class="badge">${esc(org.stateName || '')}</span>
            </div>
            <div class="actions-right">
              <button type="button" class="btn-small secondary" onclick="window.location.hash='#/admin/organizations/${org.id}'">Edit</button>
              <button type="button" class="danger btn-small" data-delete-org="${org.id}">Delete</button>
            </div>
          </div>
          <div class="org-url-row">
            <input type="text" readonly value="${esc(window.location.origin + org.sharePath)}" data-org-url="${org.id}">
            <button type="button" class="secondary btn-small" data-copy-org="${org.id}">Copy Link</button>
            <a class="btn-small" href="${esc(org.sharePath)}">Open</a>
          </div>
        </div>
      `).join('')}
    </div>
  `;

  container.querySelectorAll('.card-grid > .card').forEach((card) => {
    if (card.querySelector(':scope > details')) return;
    const header = card.querySelector('.card-header-row');
    if (!header) return;
    const details = document.createElement('details');
    const summary = document.createElement('summary');
    summary.style.cssText = 'cursor:pointer;list-style:none;';
    summary.appendChild(header);
    details.appendChild(summary);
    while (card.firstChild) {
      details.appendChild(card.firstChild);
    }
    card.appendChild(details);
  });

  const stateSelect = document.getElementById('org-state');
  if (stateSelect && stateSelect.tagName === 'SELECT') {
    if (states.length === 0) {
      const checklist = document.getElementById('org-conference-checklist');
      if (checklist) {
        checklist.innerHTML = '<p class="muted">No states are configured yet — add a state before creating an organization.</p>';
      }
      stateSelect.innerHTML = '<option value="">No states available</option>';
      stateSelect.disabled = true;
    }
    stateSelect.addEventListener('change', () => {
      const checklist = document.getElementById('org-conference-checklist');
      if (checklist) {
        checklist.innerHTML = checklistHtml(stateSelect.value, [], [], 'create');
        wireConfSessionPicker(checklist, 'create');
      }
    });
  }

  const orgsById = new Map(orgs.map(o => [String(o.id), o]));
  const orgCleanups = [];
  const readOrgSelections = (card) => ({
    allowedEventIds: Array.from(card.querySelectorAll('[data-conf-cb]:checked')).map(cb => Number(cb.value)),
    allowedSessionIds: Array.from(card.querySelectorAll('[data-sess-cb]:checked')).map(cb => Number(cb.value)),
  });

  container.querySelectorAll('[data-edit-org]').forEach(btn => {
    btn.addEventListener('click', () => {
      const id = Number(btn.getAttribute('data-edit-org'));
      const org = orgs.find(o => o.id === id);
      if (!org) return;
      const backdrop = document.createElement('div');
      backdrop.className = 'tsa-confirm-backdrop';
      backdrop.innerHTML = `
        <div class="tsa-confirm-card" style="max-width:640px;max-height:85vh;overflow-y:auto;">
          <h3 style="margin-top:0;">Edit ${esc(org.name)}</h3>
          <p class="subtle" style="margin-top:0;">Select which conferences and events members of this organization can sign up for.</p>
          <div class="org-conference-checklist">${checklistHtml(org.stateId, org.allowedEventIds || [], org.allowedSessionIds ?? null, org.id)}</div>
          <div class="actions-right" style="gap:0.5rem;margin-top:1rem;">
            <button type="button" class="secondary" data-edit-cancel>Cancel</button>
            <button type="button" class="btn-primary" data-edit-save>Save Changes</button>
          </div>
        </div>
      `;
      backdrop.querySelector('[data-edit-cancel]').addEventListener('click', () => backdrop.remove());
      backdrop.addEventListener('click', (e) => { if (e.target === backdrop) backdrop.remove(); });
      backdrop.querySelector('[data-edit-save]').addEventListener('click', async () => {
        const saveBtn = backdrop.querySelector('[data-edit-save]');
        saveBtn.disabled = true;
        saveBtn.textContent = 'Saving…';
        const nextSel = readOrgSelections(backdrop);
        await apiPatch(`/organizations/${id}`, nextSel);
        org.allowedEventIds = nextSel.allowedEventIds;
        org.allowedSessionIds = nextSel.allowedSessionIds;
        backdrop.remove();
      });
      document.body.appendChild(backdrop);
    });
  });

  async function saveOrgCard(orgId, card, saveBtn, { fromAutosave = false } = {}) {
    const org = orgsById.get(String(orgId));
    const prevAllowedEvents = [...(org?.allowedEventIds || [])];
    const prevAllowedSessions = org?.allowedSessionIds != null ? [...org.allowedSessionIds] : null;
    const nextSel = readOrgSelections(card);
    try {
      await apiPatch(`/organizations/${orgId}`, nextSel);
      if (org) {
        org.allowedEventIds = nextSel.allowedEventIds;
        org.allowedSessionIds = nextSel.allowedSessionIds;
      }
      if (saveBtn) {
        saveBtn.textContent = 'Saved!';
        setTimeout(() => { saveBtn.textContent = 'Save Allowed Conferences'; }, 2000);
      }
      showUndoToast({
        message: fromAutosave ? `Auto-saved "${org?.name || 'organization'}".` : `Saved "${org?.name || 'organization'}".`,
        onUndo: async () => {
          await apiPatch(`/organizations/${orgId}`, {
            allowedEventIds: prevAllowedEvents,
            allowedSessionIds: prevAllowedSessions,
          });
          await renderAdminOrganizations(container, { user });
        },
      });
    } catch (error) {
      if (saveBtn) saveBtn.textContent = `Failed: ${error.message}`;
    }
  }

  wireConfSessionPicker(document.getElementById('org-conference-checklist'), 'create');
  container.querySelectorAll('.org-card').forEach(card => {
    const saveBtn = card.querySelector('[data-save-org]');
    if (!saveBtn) return;
    const orgId = saveBtn.getAttribute('data-save-org');
    wireConfSessionPicker(card, orgId);
    const initialSnap = JSON.stringify(readOrgSelections(card));
    let currentSnap = initialSnap;
    const cleanup = attachClickOutsideAutosave(card, {
      isDirty: () => JSON.stringify(readOrgSelections(card)) !== currentSnap,
      isValid: () => true,
      onSave: async () => {
        await saveOrgCard(orgId, card, saveBtn, { fromAutosave: true });
        currentSnap = JSON.stringify(readOrgSelections(card));
      },
    });
    orgCleanups.push(cleanup);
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
      await saveOrgCard(orgId, card, button, { fromAutosave: false });
    });
  });

  document.querySelectorAll('[data-delete-org]').forEach(button => {
    button.addEventListener('click', async () => {
      const orgId = button.getAttribute('data-delete-org');
      if (!confirm('Delete this organization and its share URL?')) return;
      try {
        orgCleanups.forEach(fn => fn());
        await apiDelete(`/organizations/${orgId}`);
        renderAdminOrganizations(container, { user });
      } catch (error) {
        button.textContent = `Failed: ${error.message}`;
      }
    });
  });
}

export async function renderAdminOrganizationEdit(container, { user, orgId = null, navigate }) {
  if (!user || user.role !== 'ADMIN') {
    container.innerHTML = '<p>Access denied.</p>';
    return;
  }
  const [orgs, states, conferences, events] = await Promise.all([
    apiGet('/organizations'),
    user.isSuperAdmin ? apiGet('/states') : Promise.resolve([{ id: user.stateId, name: user.stateName, code: '' }]),
    apiGet('/conferences'),
    apiGet('/events'),
  ]);
  const org = orgId ? orgs.find(o => Number(o.id) === Number(orgId)) : null;
  const currentStateId = org?.stateId ?? user.stateId ?? states[0]?.id ?? '';
  const allowedEvSet = new Set((org?.allowedEventIds || []).map(Number));
  const allowedSessSet = org?.allowedSessionIds != null ? new Set(org.allowedSessionIds.map(Number)) : null;

  function renderChecklist(stateId) {
    const stateEvents = stateId ? conferences.filter(e => Number(e.stateId) === Number(stateId)) : [];
    if (!stateEvents.length) return '<p class="subtle">No conferences in this state yet.</p>';
    return stateEvents.map(ev => {
      const evSess = events.filter(s => Number(s.conferenceId) === Number(ev.id));
      const evChecked = allowedEvSet.has(Number(ev.id));
      return `
        <div class="org-ev-group" style="margin-bottom:0.85rem;padding:0.65rem 0.75rem;border:1px solid #e2e8f0;border-radius:6px;background:#f8fafc;">
          <label class="org-ev-label" style="display:flex !important;flex-direction:row !important;justify-content:flex-start;align-items:center;text-align:left;gap:0.5rem;font-weight:600;cursor:pointer;margin-bottom:${evSess.length ? '0.45rem' : '0'};">
            <input type="checkbox" data-ev-cb value="${ev.id}" ${evChecked ? 'checked' : ''} style="width:auto;margin:0;flex-shrink:0;">
            <span>${esc(ev.name)}</span>
          </label>
          ${evSess.length ? `<div class="org-sess-list" style="margin-left:1.5rem;display:flex;flex-direction:column;align-items:flex-start;gap:0.35rem;">${evSess.map(s => {
            const sChecked = allowedSessSet ? allowedSessSet.has(Number(s.id)) : evChecked;
            return `<label class="org-sess-label" style="display:flex !important;flex-direction:row !important;justify-content:flex-start;align-items:center;text-align:left;gap:0.45rem;font-weight:400;cursor:pointer;margin:0;"><input type="checkbox" data-sess-cb data-parent-ev="${ev.id}" value="${s.id}" ${sChecked ? 'checked' : ''} style="width:auto;margin:0;flex-shrink:0;"><span>${esc(s.name)}</span></label>`;
          }).join('')}</div>` : ''}
        </div>
      `;
    }).join('');
  }

  container.innerHTML = `
    <div class="card">
      <div class="card-header-row">
        <h2>${org ? `Edit Organization: ${esc(org.name)}` : 'Create Organization'}</h2>
        <a class="btn secondary btn-small" href="#/admin/organizations">Back to Organizations</a>
      </div>
      <form id="org-edit-page-form">
        <div class="form-grid">
          <div class="form-group">
            <label for="org-edit-name">Organization Name</label>
            <input type="text" id="org-edit-name" value="${esc(org?.name || '')}" required placeholder="e.g. Boeing Volunteers">
          </div>
          <div class="form-group">
            <label for="org-edit-state">State</label>
            <select id="org-edit-state" ${org ? 'disabled' : ''} required>
              ${states.map(s => `<option value="${s.id}" ${Number(currentStateId) === Number(s.id) ? 'selected' : ''}>${esc(s.name)}</option>`).join('')}
            </select>
          </div>
        </div>
        <div class="form-group">
          <label>Allowed Conferences &amp; Events</label>
          <div id="org-edit-checklist" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:0.85rem;align-items:start;">${renderChecklist(currentStateId)}</div>
        </div>
        <div id="org-edit-msg" class="error" style="display:none;"></div>
        <div class="actions-right" style="gap:0.5rem;">
          <a class="btn secondary" href="#/admin/organizations">Cancel</a>
          <button type="submit" class="btn-primary">${org ? 'Save Changes' : 'Create Organization'}</button>
        </div>
      </form>
    </div>
  `;

  const stateSel = container.querySelector('#org-edit-state');
  const checklistEl = container.querySelector('#org-edit-checklist');
  if (stateSel && !org) {
    stateSel.addEventListener('change', () => {
      checklistEl.innerHTML = renderChecklist(stateSel.value);
    });
  }
  checklistEl.addEventListener('change', (e) => {
    const evCb = e.target.closest('[data-ev-cb]');
    if (evCb) {
      checklistEl.querySelectorAll(`[data-sess-cb][data-parent-ev="${evCb.value}"]`).forEach(scb => {
        scb.checked = evCb.checked;
      });
      return;
    }
    const sessCb = e.target.closest('[data-sess-cb]');
    if (sessCb && sessCb.checked) {
      const parentEvCb = checklistEl.querySelector(`[data-ev-cb][value="${sessCb.getAttribute('data-parent-ev')}"]`);
      if (parentEvCb) parentEvCb.checked = true;
    }
  });

  container.querySelector('#org-edit-page-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const name = container.querySelector('#org-edit-name').value.trim();
    const stateId = Number(stateSel.value);
    const allowedEventIds = [...checklistEl.querySelectorAll('[data-ev-cb]:checked')].map(cb => Number(cb.value));
    const allowedSessionIds = [...checklistEl.querySelectorAll('[data-sess-cb]:checked')].map(cb => Number(cb.value));
    const msgEl = container.querySelector('#org-edit-msg');
    msgEl.style.display = 'none';
    try {
      if (org) {
        await apiPatch(`/organizations/${org.id}`, { name, allowedEventIds, allowedSessionIds });
      } else {
        await apiPost('/organizations', { name, stateId, allowedEventIds, allowedSessionIds });
      }
      navigate('admin/organizations');
    } catch (err) {
      msgEl.textContent = err.message || 'Save failed';
      msgEl.style.display = 'block';
    }
  });
}
