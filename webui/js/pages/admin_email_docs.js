import { apiGet, apiPost, apiPut, apiDelete, esc, fmtDate } from '../api.js';
import { attachClickOutsideAutosave, showUndoToast } from '../autosave_undo.js';
import { mountEmailRulesSection } from './admin_email_rules.js';

const MAX_DOC_BYTES = 10 * 1024 * 1024;

export function safeExternalUrl(raw) {
  if (!raw) return '';
  const trimmed = String(raw).trim();
  return /^https?:\/\//i.test(trimmed) ? trimmed : '';
}

export function formatBytes(bytes) {
  if (bytes == null || Number.isNaN(Number(bytes))) return '';
  const n = Number(bytes);
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / (1024 * 1024)).toFixed(2)} MB`;
}

export function renderDocItemsHtml(docs, { canDelete = false, emptyText = 'No documents uploaded yet.' } = {}) {
  if (!docs || !docs.length) {
    return `<p class="muted">${esc(emptyText)}</p>`;
  }
  return '<div class="doc-item-list" style="display:flex;flex-direction:column;gap:0.5rem;overflow-x:auto;">' + docs.map(doc => {
    const isFile = doc.kind === 'FILE';
    const extUrl = !isFile ? safeExternalUrl(doc.url) : '';
    const actionBtn = isFile
      ? `<a class="btn btn-small" href="/api/documents/${encodeURIComponent(String(doc.id))}/download">Download</a>`
      : (extUrl
          ? `<a class="btn btn-small secondary" href="${esc(extUrl)}" target="_blank" rel="noopener noreferrer">Open Link</a>`
          : '');
    const metaParts = [
      isFile ? 'File' : 'Link',
      doc.fileName || '',
      doc.sizeBytes ? formatBytes(doc.sizeBytes) : '',
      doc.createdAt ? fmtDate(doc.createdAt) : '',
    ].filter(Boolean);
    const isPrivate = doc.visibility === 'JUDGE_SIGNED_UP' || doc.visibility === 'COMPETITOR_SIGNED_UP';
    const visBadge = isPrivate
      ? '<span class="badge" title="Only signed-up judges can view this document">Private</span>'
      : '<span class="badge" title="Visible to anyone">Public</span>';
    return `
      <div class="doc-item-row" style="display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:0.75rem;">
        <div class="doc-item-info" style="flex:1 1 260px;min-width:0;overflow-wrap:anywhere;">
          <strong>${esc(doc.title)}</strong> ${visBadge}
          ${doc.description ? `<div class="doc-desc">${esc(doc.description)}</div>` : ''}
          <div class="doc-meta">${esc(metaParts.join(' · '))}</div>
        </div>
        <div class="doc-item-actions" style="display:flex;flex-wrap:wrap;align-items:center;justify-content:flex-end;gap:0.5rem;margin-left:auto;">
          ${actionBtn}
          ${canDelete ? `<button type="button" class="btn btn-small danger" data-delete-doc="${esc(String(doc.id))}">Delete</button>` : ''}
        </div>
      </div>
    `;
  }).join('') + '</div>';
}

export function readFileAsBase64(file) {
  return new Promise((resolve, reject) => {
    if (!file) {
      reject(new Error('Please select a file to upload.'));
      return;
    }
    if (file.size > MAX_DOC_BYTES) {
      reject(new Error('File exceeds the 10 MB maximum size limit.'));
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      const result = String(reader.result || '');
      const commaIdx = result.indexOf(',');
      resolve(commaIdx >= 0 ? result.slice(commaIdx + 1) : result);
    };
    reader.onerror = () => reject(new Error('Failed to read file.'));
    reader.readAsDataURL(file);
  });
}

export function renderAddDocFormHtml(formKey, heading = 'Add Document or Link') {
  const k = esc(String(formKey));
  return `
    <form class="doc-add-form" data-doc-form="${k}">
      <div class="doc-form-heading"><strong>${esc(heading)}</strong></div>
      <div class="doc-form-grid" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:0.75rem;align-items:end;">
        <div style="min-width:0;">
          <label>Type</label>
          <select name="kind" data-doc-kind="${k}" style="width:100%;box-sizing:border-box;">
            <option value="FILE">Upload File (PDF, Doc, Sheet, Image, Zip)</option>
            <option value="LINK">External URL Link (https://...)</option>
          </select>
        </div>
        <div style="min-width:0;">
          <label>Title</label>
          <input type="text" name="title" placeholder="e.g. Judge Rubric / Rulebook" required maxlength="200" style="width:100%;box-sizing:border-box;">
        </div>
        <div style="min-width:0;">
          <label>Description (optional)</label>
          <input type="text" name="description" placeholder="Brief note for judges" maxlength="500" style="width:100%;box-sizing:border-box;">
        </div>
        <div style="min-width:0;">
          <label>Visibility</label>
          <select name="visibility" style="width:100%;box-sizing:border-box;">
            ${String(formKey).startsWith('event') ? '' : '<option value="PUBLIC">Public (Anyone)</option>'}
            <option value="JUDGE_SIGNED_UP">Private (Signed-up Judges Only)</option>
            <option value="COMPETITOR_SIGNED_UP">Private (Signed-up Competitors Only)</option>
          </select>
        </div>
        <div style="min-width:0;">
          <label>Repository</label>
          <select name="repo" style="width:100%;box-sizing:border-box;">
            <option value="GENERAL">General / Judge Documents</option>
            <option value="PORTAL">Protected Documents (Portal)</option>
          </select>
        </div>
        <div data-doc-file-wrap="${k}" style="min-width:0;">
          <label>File (max 10 MB, stored encrypted)</label>
          <input type="file" name="file" style="width:100%;box-sizing:border-box;">
        </div>
        <div data-doc-url-wrap="${k}" style="display:none;min-width:0;">
          <label>URL (https://...)</label>
          <input type="url" name="url" placeholder="https://example.org/rubric.pdf" maxlength="2000" style="width:100%;box-sizing:border-box;">
        </div>
      </div>
      <div class="doc-form-actions" style="display:flex;flex-wrap:wrap;align-items:center;justify-content:flex-end;gap:0.75rem;margin-top:0.75rem;">
        <button type="submit" class="btn btn-small">Add to Repository</button>
        <span class="doc-form-msg" data-doc-msg="${k}"></span>
      </div>
    </form>
  `;
}

export function wireAddDocForm(rootEl, formKey, postEndpoint, onDone) {
  const form = rootEl.querySelector(`[data-doc-form="${formKey}"]`);
  if (!form) return;
  const kindSel = form.querySelector(`[data-doc-kind="${formKey}"]`);
  const fileWrap = form.querySelector(`[data-doc-file-wrap="${formKey}"]`);
  const urlWrap = form.querySelector(`[data-doc-url-wrap="${formKey}"]`);
  const msgEl = form.querySelector(`[data-doc-msg="${formKey}"]`);

  kindSel.addEventListener('change', () => {
    const isFile = kindSel.value === 'FILE';
    fileWrap.style.display = isFile ? 'block' : 'none';
    urlWrap.style.display = isFile ? 'none' : 'block';
  });

  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    msgEl.textContent = '';
    const fd = new FormData(form);
    const kind = String(fd.get('kind') || 'FILE');
    const title = String(fd.get('title') || '').trim();
    const description = String(fd.get('description') || '').trim();
    const rawVis = fd.get('visibility');
    const visibility = ['JUDGE_SIGNED_UP', 'COMPETITOR_SIGNED_UP'].includes(rawVis) ? rawVis : 'PUBLIC';
    const repo = fd.get('repo') || 'GENERAL';
    if (!title) {
      msgEl.textContent = 'Title is required.';
      return;
    }

    const submitBtn = form.querySelector('button[type="submit"]');
    submitBtn.disabled = true;
    try {
      if (kind === 'FILE') {
        const fileInput = form.querySelector('input[type="file"]');
        const file = fileInput?.files?.[0];
        if (!file) {
          throw new Error('Please choose a file to upload.');
        }
        const contentBase64 = await readFileAsBase64(file);
        await apiPost(postEndpoint, {
          kind: 'FILE',
          title,
          description,
          visibility,
          repo,
          fileName: file.name,
          contentType: file.type || 'application/octet-stream',
          contentBase64,
        });
      } else {
        const url = String(fd.get('url') || '').trim();
        if (!safeExternalUrl(url)) {
          throw new Error('Please enter a valid http:// or https:// URL.');
        }
        await apiPost(postEndpoint, {
          kind: 'LINK',
          title,
          description,
          visibility,
          repo,
          url,
        });
      }
      await onDone();
    } catch (err) {
      msgEl.textContent = err.message || 'Upload failed.';
      submitBtn.disabled = false;
    }
  });
}

// Fetch the uploaded file documents an admin may attach to an email rule.
export async function fetchAttachableDocuments() {
  try {
    const res = await apiGet('/admin/email-rules/available-documents');
    return (res && res.documents) || [];
  } catch {
    return [];
  }
}

// Render a checkbox picker for attaching uploaded documents to an email rule.
export function renderDocAttachmentPickerHtml(docs, selectedIds = []) {
  if (!docs || !docs.length) {
    return '<p class="muted">No uploaded file documents are available to attach yet.</p>';
  }
  const selected = new Set((selectedIds || []).map(String));
  return `<details style="border:1px solid #cbd5e1;border-radius:6px;padding:0.4rem 0.65rem;background:#fff;"><summary style="cursor:pointer;font-weight:600;">Select Document Attachments (${docs.length} available, ${selected.size} selected)</summary><div class="doc-attachment-picker" style="max-height:220px;overflow-y:auto;margin-top:0.5rem;">` + docs.map(doc => {
    const labelParts = [doc.title || doc.fileName || ('Document #' + doc.id), doc.conferenceName || ''].filter(Boolean);
    return `
      <label class="doc-attachment-option">
        <input type="checkbox" name="ruleAttachmentDoc" value="${esc(String(doc.id))}" ${selected.has(String(doc.id)) ? 'checked' : ''}>
        ${esc(labelParts.join(' · '))}${doc.fileName ? ` <span class="muted">(${esc(doc.fileName)})</span>` : ''}
      </label>
    `;
  }).join('') + '</div></details>';
}

// Read the checked attachment document IDs from the email rule form.
export function readDocAttachmentPickerIds(rootEl) {
  return Array.from(rootEl.querySelectorAll('input[name="ruleAttachmentDoc"]:checked'))
    .map(cb => Number(cb.value))
    .filter(id => Number.isFinite(id));
}

// Known mail provider presets: SMTP host/port/security + IMAP host/port/security.
const EMAIL_PRESETS = {
  gmail: {
    smtpHost: 'smtp.gmail.com', smtpPort: 587, smtpSecurity: 'starttls',
    imapHost: 'imap.gmail.com', imapPort: 993, imapSecurity: 'ssl',
  },
  yahoo: {
    smtpHost: 'smtp.mail.yahoo.com', smtpPort: 587, smtpSecurity: 'starttls',
    imapHost: 'imap.mail.yahoo.com', imapPort: 993, imapSecurity: 'ssl',
  },
  office365: {
    smtpHost: 'smtp.office365.com', smtpPort: 587, smtpSecurity: 'starttls',
    imapHost: 'outlook.office365.com', imapPort: 993, imapSecurity: 'ssl',
  },
};

// Render the Email Services (SMTP & IMAP) configuration card for super admins.
// Collapsed by default; the caller persists the open state across re-renders.
function renderEmailServicesCardHtml(emailCfg, userEmail, { open = false } = {}) {
  const smtp = emailCfg.smtp || {};
  const imap = emailCfg.imap || {};
  const sourceLabel = emailCfg.effectiveSmtpSource === 'stored'
    ? 'Configured via Admin UI'
    : (emailCfg.effectiveSmtpSource === 'env' ? 'Using .env SMTP Settings' : 'Not Configured (Dev Log Mode)');
  return `
    <details class="card" id="email-services-card"${open ? ' open' : ''}>
      <summary>
        <strong>Email Services (SMTP &amp; IMAP)</strong>
        <span class="badge ${emailCfg.smtpConfigured ? 'ok' : 'warn'}">${esc(sourceLabel)}</span>
      </summary>
      <p class="subtle" style="margin-top:0;">Configure outbound SMTP delivery and inbound IMAP mailbox processing. Passwords and vault references (<code>kv:&lt;secret&gt;</code>) are encrypted at rest.</p>
      <form id="email-services-form">
        <div class="preset-btn-row" id="email-preset-row" style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-bottom:8px;">
          <span class="muted" style="margin-right:4px;">Quick presets:</span>
          <button type="button" class="secondary" data-email-preset="gmail">Gmail</button>
          <button type="button" class="secondary" data-email-preset="yahoo">Yahoo</button>
          <button type="button" class="secondary" data-email-preset="office365">Office 365</button>
        </div>
        <div class="doc-section" id="email-auth-section" style="margin-bottom:8px;">
          <h3>Authentication</h3>
          <label for="email-auth-type">Auth Type</label>
          <select id="email-auth-type">
            <option value="basic" ${smtp.authType !== 'oauth2' ? 'selected' : ''}>Basic (Username / Password)</option>
            <option value="oauth2" ${smtp.authType === 'oauth2' ? 'selected' : ''}>Office 365 OAuth2 (Microsoft Graph)</option>
          </select>
          <div id="email-oauth2-fields" style="display:${smtp.authType === 'oauth2' ? 'block' : 'none'};">
            <label for="email-tenant-id">Tenant ID</label>
            <input type="text" id="email-tenant-id" value="${esc(smtp.tenantId || '')}" placeholder="e.g. contoso.onmicrosoft.com or GUID">
            <label for="email-client-id">Client ID</label>
            <input type="text" id="email-client-id" value="${esc(smtp.clientId || '')}" placeholder="App registration client (application) ID">
            <label for="email-client-secret">Client Secret (or <code>kv:&lt;secret&gt;</code>)</label>
            <input type="password" id="email-client-secret" data-account-password value="${esc(smtp.hasClientSecret ? '***' : '')}" placeholder="Leave blank to keep unchanged" autocomplete="new-password">
            <p class="muted" style="margin:4px 0 0;">Used for both outbound (Graph sendMail) and inbound (Graph messages) when Basic Authentication is disabled on the tenant.</p>
            <div id="email-o365-sender-wrap" style="margin-top:8px;">
              <label for="email-default-from-user">Default Sender (Office 365 User)</label>
              <div style="display:flex;gap:8px;align-items:center;">
                <select id="email-default-from-user" style="flex:1;">
                  <option value="">— Use SMTP Username —</option>
                  ${smtp.defaultFromUser ? `<option value="${esc(smtp.defaultFromUser)}" selected>${esc(smtp.defaultFromUser)}</option>` : ''}
                </select>
                <button type="button" class="secondary" id="btn-load-o365-users">Load Office 365 Users</button>
              </div>
              <p class="muted" style="margin:4px 0 0;">Optional. Selects which Office 365 mailbox sends mail when using Microsoft Graph. Leave blank to send as the SMTP Username.</p>
            </div>
          </div>
        </div>
        <div class="doc-form-grid">
          <div class="doc-section">
            <h3>Outbound SMTP</h3>
            <label><input type="checkbox" id="smtp-enabled" ${smtp.enabled ? 'checked' : ''}> Enable Stored SMTP Settings</label>
            <label for="smtp-host">SMTP Host</label>
            <input type="text" id="smtp-host" value="${esc(smtp.host || '')}" placeholder="smtp.office365.com">
            <label for="smtp-port">SMTP Port</label>
            <input type="number" id="smtp-port" min="1" max="65535" value="${esc(String(smtp.port ?? 587))}">
            <label for="smtp-security">Security</label>
            <select id="smtp-security">
              <option value="starttls" ${smtp.security === 'starttls' ? 'selected' : ''}>STARTTLS (587)</option>
              <option value="ssl" ${smtp.security === 'ssl' ? 'selected' : ''}>SSL/TLS (465)</option>
              <option value="none" ${smtp.security === 'none' ? 'selected' : ''}>None (Plain)</option>
            </select>
            <label for="smtp-username">SMTP Username</label>
            <input type="text" id="smtp-username" value="${esc(smtp.username || '')}" autocomplete="username">
            <label for="smtp-password">SMTP Password (or <code>kv:&lt;secret&gt;</code>)</label>
            <input type="password" id="smtp-password" data-account-password value="${esc(smtp.hasPassword ? '***' : '')}" placeholder="Leave blank to keep unchanged" autocomplete="new-password">
            <label><input type="checkbox" id="smtp-clear-pw"> Clear saved SMTP password</label>
            <label for="smtp-from">From Address</label>
            <input type="text" id="smtp-from" value="${esc(smtp.fromAddress || 'TSA <no-reply@example.org>')}" placeholder="TSA <no-reply@example.org>">
            <label for="smtp-reply-to">Reply-To Address (optional)</label>
            <input type="text" id="smtp-reply-to" value="${esc(smtp.replyTo || '')}" placeholder="judges@example.org">
            <label for="smtp-timeout">Timeout (seconds)</label>
            <input type="number" id="smtp-timeout" min="3" max="120" value="${esc(String(smtp.timeoutSeconds ?? 15))}">
          </div>

          <div class="doc-section">
            <h3>Inbound IMAP (Email Processing)</h3>
            <label><input type="checkbox" id="imap-enabled" ${imap.enabled ? 'checked' : ''}> Enable Inbound IMAP</label>
            <label for="imap-host">IMAP Host</label>
            <input type="text" id="imap-host" value="${esc(imap.host || '')}" placeholder="outlook.office365.com">
            <label for="imap-port">IMAP Port</label>
            <input type="number" id="imap-port" min="1" max="65535" value="${esc(String(imap.port ?? 993))}">
            <label for="imap-security">Security</label>
            <select id="imap-security">
              <option value="ssl" ${imap.security === 'ssl' ? 'selected' : ''}>SSL/TLS (993)</option>
              <option value="starttls" ${imap.security === 'starttls' ? 'selected' : ''}>STARTTLS (143)</option>
              <option value="none" ${imap.security === 'none' ? 'selected' : ''}>None (Plain)</option>
            </select>
            <label for="imap-username">IMAP Username</label>
            <input type="text" id="imap-username" value="${esc(imap.username || '')}" autocomplete="username">
            <label for="imap-password">IMAP Password (or <code>kv:&lt;secret&gt;</code>)</label>
            <input type="password" id="imap-password" data-account-password value="${esc(imap.hasPassword ? '***' : '')}" placeholder="Leave blank to keep unchanged" autocomplete="new-password">
            <label><input type="checkbox" id="imap-clear-pw"> Clear saved IMAP password</label>
            <label for="imap-mailbox">Mailbox Folder</label>
            <input type="text" id="imap-mailbox" value="${esc(imap.mailbox || 'INBOX')}" placeholder="INBOX">
            <label for="imap-poll">Poll Interval (seconds)</label>
            <input type="number" id="imap-poll" min="30" max="86400" value="${esc(String(imap.pollIntervalSeconds ?? 300))}">
            <label for="imap-timeout">Timeout (seconds)</label>
            <input type="number" id="imap-timeout" min="3" max="120" value="${esc(String(imap.timeoutSeconds ?? 15))}">
          </div>
        </div>
        <div class="muted-btn-row">
          <button type="submit" class="btn-primary">Save Email Services</button>
          <button type="button" id="btn-test-smtp" class="secondary">Test SMTP Connection</button>
          <button type="button" id="btn-test-imap" class="secondary">Test IMAP Connection</button>
          <button type="button" id="btn-fetch-imap" class="secondary">Check Recent Inbox Messages</button>
        </div>
      </form>
      <div class="email-test-row">
        <label for="smtp-test-recipient">Optional SMTP Test Recipient (leave blank to only test login/handshake)</label>
        <input type="email" id="smtp-test-recipient" value="${esc(userEmail || '')}" placeholder="you@example.org">
      </div>
      <div id="email-services-msg"></div>
      <div id="imap-messages-host"></div>
    </details>
  `;
}

// Read current SMTP and IMAP form inputs into the API payload shape.
// The single Auth Type selector + OAuth2 fields apply to both SMTP and IMAP.
function readEmailServicesForm(rootEl) {
  const authType = rootEl.querySelector('#email-auth-type').value;
  const oauthFields = {
    authType,
    tenantId: rootEl.querySelector('#email-tenant-id').value.trim(),
    clientId: rootEl.querySelector('#email-client-id').value.trim(),
    clientSecret: rootEl.querySelector('#email-client-secret').value,
  };
  return {
    smtp: {
      enabled: rootEl.querySelector('#smtp-enabled').checked,
      host: rootEl.querySelector('#smtp-host').value.trim(),
      port: Number(rootEl.querySelector('#smtp-port').value || 587),
      security: rootEl.querySelector('#smtp-security').value,
      username: rootEl.querySelector('#smtp-username').value.trim(),
      password: rootEl.querySelector('#smtp-password').value,
      clearPassword: rootEl.querySelector('#smtp-clear-pw').checked,
      ...oauthFields,
      defaultFromUser: rootEl.querySelector('#email-default-from-user')?.value || '',
      fromAddress: rootEl.querySelector('#smtp-from').value.trim(),
      replyTo: rootEl.querySelector('#smtp-reply-to').value.trim(),
      timeoutSeconds: Number(rootEl.querySelector('#smtp-timeout').value || 15),
    },
    imap: {
      enabled: rootEl.querySelector('#imap-enabled').checked,
      host: rootEl.querySelector('#imap-host').value.trim(),
      port: Number(rootEl.querySelector('#imap-port').value || 993),
      security: rootEl.querySelector('#imap-security').value,
      username: rootEl.querySelector('#imap-username').value.trim(),
      password: rootEl.querySelector('#imap-password').value,
      clearPassword: rootEl.querySelector('#imap-clear-pw').checked,
      ...oauthFields,
      mailbox: rootEl.querySelector('#imap-mailbox').value.trim() || 'INBOX',
      pollIntervalSeconds: Number(rootEl.querySelector('#imap-poll').value || 300),
      timeoutSeconds: Number(rootEl.querySelector('#imap-timeout').value || 15),
    },
  };
}

// Render the Email Services (SMTP & IMAP) configuration card into the given
// container: fetches the current config, wires up save/click-outside autosave,
// provider presets, and the connection-test buttons, and re-renders itself
// (card only) after each save so badges stay current.
export async function renderEmailServicesCard(container, { user }) {
  if (!container) {
    return;
  }
  if (!user || !user.isSuperAdmin) {
    container.innerHTML = '';
    return;
  }

  let cleanupSvcAutosave = null;
  let servicesCardOpen = false;

  async function loadAndRender(notice = '') {
    if (cleanupSvcAutosave) {
      cleanupSvcAutosave();
      cleanupSvcAutosave = null;
    }
    const emailCfg = await apiGet('/admin/email-config');

    container.innerHTML = `
      ${notice ? `<div class="notice">${esc(notice)}</div>` : ''}
      ${emailCfg ? renderEmailServicesCardHtml(emailCfg, user.email, { open: servicesCardOpen }) : '<p class="muted">Email services are not available.</p>'}
    `;

    if (emailCfg) {
      const svcMsg = container.querySelector('#email-services-msg');
      const imapHost = container.querySelector('#imap-messages-host');
      const svcCard = container.querySelector('#email-services-card');
      svcCard.addEventListener('toggle', () => { servicesCardOpen = svcCard.open; });
      const initialSvcSnap = JSON.stringify(readEmailServicesForm(container));
      const prevSvcPayload = {
        smtp: {
          enabled: Boolean(emailCfg.smtp?.enabled),
          host: emailCfg.smtp?.host || '',
          port: Number(emailCfg.smtp?.port ?? 587),
          security: emailCfg.smtp?.security || 'starttls',
          username: emailCfg.smtp?.username || '',
          password: emailCfg.smtp?.hasPassword ? '***' : '',
          clearPassword: false,
          authType: emailCfg.smtp?.authType || 'basic',
          tenantId: emailCfg.smtp?.tenantId || '',
          clientId: emailCfg.smtp?.clientId || '',
          clientSecret: emailCfg.smtp?.hasClientSecret ? '***' : '',
          defaultFromUser: emailCfg.smtp?.defaultFromUser || '',
          fromAddress: emailCfg.smtp?.fromAddress || 'TSA <no-reply@example.org>',
          replyTo: emailCfg.smtp?.replyTo || '',
          timeoutSeconds: Number(emailCfg.smtp?.timeoutSeconds ?? 15),
        },
        imap: {
          enabled: Boolean(emailCfg.imap?.enabled),
          host: emailCfg.imap?.host || '',
          port: Number(emailCfg.imap?.port ?? 993),
          security: emailCfg.imap?.security || 'ssl',
          username: emailCfg.imap?.username || '',
          password: emailCfg.imap?.hasPassword ? '***' : '',
          clearPassword: false,
          authType: emailCfg.imap?.authType || 'basic',
          tenantId: emailCfg.imap?.tenantId || '',
          clientId: emailCfg.imap?.clientId || '',
          clientSecret: emailCfg.imap?.hasClientSecret ? '***' : '',
          mailbox: emailCfg.imap?.mailbox || 'INBOX',
          pollIntervalSeconds: Number(emailCfg.imap?.pollIntervalSeconds ?? 300),
          timeoutSeconds: Number(emailCfg.imap?.timeoutSeconds ?? 15),
        },
      };

      async function saveServices({ fromAutosave = false } = {}) {
        svcMsg.innerHTML = '';
        try {
          if (cleanupSvcAutosave) { cleanupSvcAutosave(); cleanupSvcAutosave = null; }
          await apiPut('/admin/email-config', readEmailServicesForm(container));
          await loadAndRender(fromAutosave ? 'Email service settings auto-saved.' : 'Email service settings saved.');
          showUndoToast({
            message: fromAutosave ? 'Auto-saved Email Services config.' : 'Saved Email Services config.',
            onUndo: async () => {
              await apiPut('/admin/email-config', prevSvcPayload);
              await loadAndRender('Email service settings restored.');
            },
          });
        } catch (err) {
          svcMsg.innerHTML = `<div class="error">${esc(err.message || 'Failed to save email services')}</div>`;
        }
      }

      container.querySelector('#email-services-form').addEventListener('submit', async (e) => {
        e.preventDefault();
        await saveServices({ fromAutosave: false });
      });

      // Quick-preset buttons: fill host/port/security so the admin only needs
      // username + password. The Office 365 preset also selects OAuth2 auth,
      // since Microsoft has disabled SMTP/IMAP basic auth on most tenants.
      const authTypeSel = container.querySelector('#email-auth-type');
      const oauth2Fields = container.querySelector('#email-oauth2-fields');
      const syncAuthTypeVisibility = () => {
        oauth2Fields.style.display = authTypeSel.value === 'oauth2' ? 'block' : 'none';
      };
      authTypeSel.addEventListener('change', syncAuthTypeVisibility);

      container.querySelectorAll('[data-email-preset]').forEach((btn) => {
        btn.addEventListener('click', () => {
          const preset = EMAIL_PRESETS[btn.dataset.emailPreset];
          if (!preset) { return; }
          container.querySelector('#smtp-host').value = preset.smtpHost;
          container.querySelector('#smtp-port').value = String(preset.smtpPort);
          container.querySelector('#smtp-security').value = preset.smtpSecurity;
          container.querySelector('#imap-host').value = preset.imapHost;
          container.querySelector('#imap-port').value = String(preset.imapPort);
          container.querySelector('#imap-security').value = preset.imapSecurity;
          if (btn.dataset.emailPreset === 'office365') {
            authTypeSel.value = 'oauth2';
            syncAuthTypeVisibility();
          }
          svcMsg.innerHTML = `<p class="muted">Applied the ${esc(btn.textContent.trim())} preset. Enter your username and password, then click Save.</p>`;
        });
      });

      cleanupSvcAutosave = attachClickOutsideAutosave(svcCard, {
        ignoreSelector: '#btn-test-smtp, #btn-test-imap, #btn-fetch-imap, #smtp-test-recipient, #btn-load-o365-users, #email-default-from-user',
        isDirty: () => JSON.stringify(readEmailServicesForm(container)) !== initialSvcSnap,
        isValid: () => true,
        onSave: () => saveServices({ fromAutosave: true }),
      });

      container.querySelector('#btn-test-smtp').addEventListener('click', async () => {
        svcMsg.innerHTML = '<p class="muted">Testing SMTP connection…</p>';
        try {
          const payload = readEmailServicesForm(container);
          const sendTestTo = container.querySelector('#smtp-test-recipient').value.trim();
          const res = await apiPost('/admin/email-config/test-smtp', {
            smtp: payload.smtp,
            sendTestTo: sendTestTo || undefined,
          });
          svcMsg.innerHTML = `<div class="${res.ok ? 'notice' : 'error'}">${esc(res.message)}</div>`;
        } catch (err) {
          svcMsg.innerHTML = `<div class="error">${esc(err.message || 'SMTP test failed')}</div>`;
        }
      });

      container.querySelector('#btn-test-imap').addEventListener('click', async () => {
        svcMsg.innerHTML = '<p class="muted">Testing IMAP connection…</p>';
        try {
          const payload = readEmailServicesForm(container);
          const res = await apiPost('/admin/email-config/test-imap', { imap: payload.imap });
          svcMsg.innerHTML = `<div class="${res.ok ? 'notice' : 'error'}">${esc(res.message)}</div>`;
        } catch (err) {
          svcMsg.innerHTML = `<div class="error">${esc(err.message || 'IMAP test failed')}</div>`;
        }
      });

      container.querySelector('#btn-fetch-imap').addEventListener('click', async () => {
        svcMsg.innerHTML = '<p class="muted">Fetching recent IMAP messages…</p>';
        imapHost.innerHTML = '';
        try {
          const res = await apiGet('/admin/email-config/imap/messages?limit=15');
          svcMsg.innerHTML = `<div class="${res.ok ? 'notice' : 'error'}">${esc(res.message)}</div>`;
          if (res.ok && res.messages && res.messages.length) {
            imapHost.innerHTML = `
              <table>
                <thead><tr><th>Subject</th><th>From</th><th>Date</th></tr></thead>
                <tbody>
                  ${res.messages.map(m => `
                    <tr>
                      <td>${esc(m.subject)}</td>
                      <td>${esc(m.from)}</td>
                      <td>${esc(m.date)}</td>
                    </tr>
                  `).join('')}
                </tbody>
              </table>
            `;
          } else if (res.ok) {
            imapHost.innerHTML = '<p class="muted">Mailbox is empty.</p>';
          }
        } catch (err) {
          svcMsg.innerHTML = `<div class="error">${esc(err.message || 'Failed to read IMAP mailbox')}</div>`;
        }
      });

      const loadO365Btn = container.querySelector('#btn-load-o365-users');
      if (loadO365Btn) {
        loadO365Btn.addEventListener('click', async () => {
          const sel = container.querySelector('#email-default-from-user');
          if (!sel) { return; }
          const prevVal = sel.value;
          svcMsg.innerHTML = '<p class="muted">Loading Office 365 users…</p>';
          loadO365Btn.disabled = true;
          try {
            const users = await apiGet('/admin/email/o365-users');
            const list = Array.isArray(users) ? users : [];
            sel.innerHTML = '<option value="">— Use SMTP Username —</option>' +
              list.map(u => {
                const label = u.displayName ? `${u.displayName} (${u.email})` : u.email;
                return `<option value="${esc(u.email)}">${esc(label)}</option>`;
              }).join('');
            if (prevVal && list.some(u => u.email === prevVal)) {
              sel.value = prevVal;
            }
            svcMsg.innerHTML = `<p class="muted">Loaded ${list.length} Office 365 user(s).</p>`;
          } catch (err) {
            svcMsg.innerHTML = `<div class="error">${esc(err.message || 'Failed to load Office 365 users')}</div>`;
          } finally {
            loadO365Btn.disabled = false;
          }
        });
      }
    }
  }

  await loadAndRender();
}

export async function renderAdminEmailTemplates(container, { user }) {
  if (!user || user.role !== 'ADMIN') {
    container.innerHTML = '<p>Access denied.</p>';
    return;
  }

  container.innerHTML = '<p>Loading email settings…</p>';
  const states = user.isSuperAdmin
    ? await apiGet('/states')
    : [{ id: user.stateId, name: user.stateName, code: '' }];

  container.innerHTML = '<div id="email-rules-host"></div>';
  await mountEmailRulesSection(container.querySelector('#email-rules-host'), { user, states });
}

export async function renderAdminDocuments(container, { user, initialEventId = '' }) {
  if (!user || user.role !== 'ADMIN') {
    container.innerHTML = '<p>Access denied.</p>';
    return;
  }

  container.innerHTML = '<p>Loading conference document repositories…</p>';
  const [conferences, events] = await Promise.all([
    apiGet('/conferences'),
    apiGet('/events'),
  ]);

  if (!conferences.length) {
    container.innerHTML = `
      <h2>Conference Document Repository</h2>
      <div class="card"><p>No conferences exist yet. Create an conference first before uploading judge documents.</p></div>
    `;
    return;
  }

  let selectedEventId = initialEventId && conferences.some(e => String(e.id) === String(initialEventId))
    ? String(initialEventId)
    : String(conferences[0].id);

  async function renderSelectedEvent() {
    const ev = conferences.find(e => String(e.id) === selectedEventId) || conferences[0];
    const evSessions = events.filter(s => String(s.conferenceId) === String(ev.id));

    const [evRepo, ...sessRepos] = await Promise.all([
      apiGet(`/documents/conferences/${ev.id}`),
      ...evSessions.map(s => apiGet(`/documents/events/${s.id}`)),
    ]);

    container.innerHTML = `
      <div class="section-header-row">
        <div>
          <h2>Conference Document Repository</h2>
          <p class="subtle" style="margin:0;">Documents added here are encrypted at rest. Public documents are visible to anyone; Private documents are visible only to logged-in judges signed up for the corresponding conference.</p>
        </div>
      </div>
      <div class="card form-grid" style="gap:0.75rem;">
        <div style="min-width:0;">
          <label for="doc-conference-select">Conference / Conference</label>
          <select id="doc-conference-select" style="width:100%;box-sizing:border-box;">
            ${conferences.map(e => `<option value="${e.id}" ${String(e.id) === String(ev.id) ? 'selected' : ''}>${esc(e.name)} (${esc(e.level)} · ${esc(e.stateName || '')})</option>`).join('')}
          </select>
        </div>
      </div>

      <div class="card doc-repo-card">
        <h3>Conference-Level Documents — ${esc(ev.name)}</h3>
        <p class="muted">Public documents are available to anyone; Private documents to any logged-in judge signed up for at least one event in this conference.</p>
        ${renderDocItemsHtml(evRepo.documents, { canDelete: true, emptyText: 'No conference-level documents yet.' })}
        ${renderAddDocFormHtml('conference-' + ev.id, 'Add Conference Document or Link')}
      </div>

      <h3>Individual Conference (Event) Documents</h3>
      ${evSessions.length === 0 ? '<div class="card"><p class="muted">No individual conference events in this conference yet.</p></div>' : ''}
      ${evSessions.map((sess, idx) => {
        const repo = sessRepos[idx];
        return `
          <div class="card doc-repo-card">
            <h4>${esc(sess.name)} <span class="badge">${esc(sess.eventType)}</span></h4>
            <p class="muted">Public documents are available to anyone; Private documents only to logged-in judges signed up specifically for ${esc(sess.name)}.</p>
            ${renderDocItemsHtml(repo.eventDocuments, { canDelete: true, emptyText: 'No documents for this individual conference yet.' })}
            ${renderAddDocFormHtml('event-' + sess.id, 'Add Document or Link to ' + sess.name)}
          </div>
        `;
      }).join('')}
    `;

    container.querySelector('#doc-conference-select').addEventListener('change', (e) => {
      selectedEventId = e.target.value;
      renderSelectedEvent();
    });

    wireAddDocForm(container, 'conference-' + ev.id, `/documents/conferences/${ev.id}`, renderSelectedEvent);
    for (const sess of evSessions) {
      wireAddDocForm(container, 'event-' + sess.id, `/documents/events/${sess.id}`, renderSelectedEvent);
    }

    container.querySelectorAll('[data-delete-doc]').forEach(btn => {
      btn.addEventListener('click', async () => {
        const docId = btn.getAttribute('data-delete-doc');
        if (!confirm('Delete this document from the repository?')) return;
        await apiDelete(`/documents/${encodeURIComponent(docId)}`);
        await renderSelectedEvent();
      });
    });
  }

  await renderSelectedEvent();
}
