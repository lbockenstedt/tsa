import { apiGet, apiPost, apiPut, apiDelete, esc, fmtDate } from '../api.js';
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
  return '<div class="doc-item-list">' + docs.map(doc => {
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
    return `
      <div class="doc-item-row">
        <div class="doc-item-info">
          <strong>${esc(doc.title)}</strong>
          ${doc.description ? `<div class="doc-desc">${esc(doc.description)}</div>` : ''}
          <div class="doc-meta">${esc(metaParts.join(' · '))}</div>
        </div>
        <div class="doc-item-actions">
          ${actionBtn}
          ${canDelete ? `<button type="button" class="danger btn-small" data-delete-doc="${esc(String(doc.id))}">Delete</button>` : ''}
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
      <div class="doc-form-grid">
        <div>
          <label>Type</label>
          <select name="kind" data-doc-kind="${k}">
            <option value="FILE">Upload File (PDF, Doc, Sheet, Image, Zip)</option>
            <option value="LINK">External URL Link (https://...)</option>
          </select>
        </div>
        <div>
          <label>Title</label>
          <input type="text" name="title" placeholder="e.g. Judge Rubric / Rulebook" required maxlength="200">
        </div>
        <div>
          <label>Description (optional)</label>
          <input type="text" name="description" placeholder="Brief note for judges" maxlength="500">
        </div>
        <div data-doc-file-wrap="${k}">
          <label>File (max 10 MB, stored encrypted)</label>
          <input type="file" name="file">
        </div>
        <div data-doc-url-wrap="${k}" style="display:none;">
          <label>URL (https://...)</label>
          <input type="url" name="url" placeholder="https://example.org/rubric.pdf" maxlength="2000">
        </div>
      </div>
      <div class="doc-form-actions">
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

// Render the Email Services (SMTP & IMAP) configuration card for super admins.
function renderEmailServicesCardHtml(emailCfg, userEmail) {
  const smtp = emailCfg.smtp || {};
  const imap = emailCfg.imap || {};
  const sourceLabel = emailCfg.effectiveSmtpSource === 'stored'
    ? 'Configured via Admin UI'
    : (emailCfg.effectiveSmtpSource === 'env' ? 'Using .env SMTP Settings' : 'Not Configured (Dev Log Mode)');
  return `
    <h2>Email Services (SMTP &amp; IMAP)</h2>
    <div class="card" id="email-services-card">
      <p>Configure outbound SMTP delivery and inbound IMAP mailbox processing. Passwords and vault references (<code>kv:&lt;secret&gt;</code>) are encrypted at rest.
        <span class="badge ${emailCfg.smtpConfigured ? 'ok' : 'warn'}">${esc(sourceLabel)}</span>
      </p>
      <form id="email-services-form">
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
    </div>
  `;
}

// Read current SMTP and IMAP form inputs into the API payload shape.
function readEmailServicesForm(rootEl) {
  return {
    smtp: {
      enabled: rootEl.querySelector('#smtp-enabled').checked,
      host: rootEl.querySelector('#smtp-host').value.trim(),
      port: Number(rootEl.querySelector('#smtp-port').value || 587),
      security: rootEl.querySelector('#smtp-security').value,
      username: rootEl.querySelector('#smtp-username').value.trim(),
      password: rootEl.querySelector('#smtp-password').value,
      clearPassword: rootEl.querySelector('#smtp-clear-pw').checked,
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
      mailbox: rootEl.querySelector('#imap-mailbox').value.trim() || 'INBOX',
      pollIntervalSeconds: Number(rootEl.querySelector('#imap-poll').value || 300),
      timeoutSeconds: Number(rootEl.querySelector('#imap-timeout').value || 15),
    },
  };
}

export async function renderAdminEmailTemplates(container, { user }) {
  if (!user || user.role !== 'ADMIN') {
    container.innerHTML = '<p>Access denied.</p>';
    return;
  }

  container.innerHTML = '<p>Loading judge email settings…</p>';
  const states = user.isSuperAdmin
    ? await apiGet('/states')
    : [{ id: user.stateId, name: user.stateName, code: '' }];

  let selectedScope = user.isSuperAdmin ? 'global' : 'state';
  let selectedStateId = user.isSuperAdmin ? (states[0]?.id ?? '') : (user.stateId ?? '');

  async function loadAndRender(notice = '') {
    const query = selectedScope === 'state' && selectedStateId
      ? '?stateId=' + encodeURIComponent(String(selectedStateId))
      : '';
    const [data, emailCfg] = await Promise.all([
      apiGet('/admin/email-templates/judge-signup' + query),
      user.isSuperAdmin ? apiGet('/admin/email-config') : Promise.resolve(null),
    ]);

    const stateOverride = selectedStateId
      ? (data.stateOverrides?.[String(selectedStateId)] || null)
      : null;

    const currentSubject = selectedScope === 'global'
      ? data.global.subject
      : (stateOverride?.subject || data.global.subject);
    const currentBody = selectedScope === 'global'
      ? data.global.body
      : (stateOverride?.body || data.global.body);

    const scopeControls = user.isSuperAdmin
      ? `
        <div class="row">
          <div>
            <label for="email-scope">Template Scope</label>
            <select id="email-scope">
              <option value="global" ${selectedScope === 'global' ? 'selected' : ''}>Global Default (All States)</option>
              ${states.length ? `<option value="state" ${selectedScope === 'state' ? 'selected' : ''}>State Override</option>` : ''}
            </select>
          </div>
          ${selectedScope === 'state' && states.length ? `
            <div>
              <label for="email-state-id">State</label>
              <select id="email-state-id">
                ${states.map(s => `<option value="${s.id}" ${String(s.id) === String(selectedStateId) ? 'selected' : ''}>${esc(s.name)}</option>`).join('')}
              </select>
            </div>
          ` : ''}
        </div>
      `
      : `<p class="muted">Configuring State override for <strong>${esc(user.stateName || 'your state')}</strong>. ${stateOverride ? 'A custom state template is active.' : 'Currently inheriting the Global Default template.'}</p>`;

    const placeholderChips = (data.placeholders || []).map(p => (
      `<button type="button" class="secondary btn-small placeholder-chip" data-insert-token="${esc(p.token)}" title="${esc(p.description)}">${esc(p.token)}</button>`
    )).join('');

    container.innerHTML = `
      ${emailCfg ? renderEmailServicesCardHtml(emailCfg, user.email) : ''}
      <h2>Judge Signup Confirmation Email</h2>
      <div class="card">
        <p>Judges receive this email as soon as they sign up (multi-slot signups send one combined email).
          <span class="badge ${data.smtpConfigured ? 'ok' : 'warn'}">${data.smtpConfigured ? 'SMTP Configured' : 'SMTP Dev Log Mode'}</span>
        </p>
        ${notice ? `<div class="notice">${esc(notice)}</div>` : ''}
        ${scopeControls}
        <form id="judge-email-template-form">
          <label for="email-tpl-subject">Email Subject</label>
          <input type="text" id="email-tpl-subject" value="${esc(currentSubject)}" required maxlength="300">
          <label for="email-tpl-body">Email Body</label>
          <textarea id="email-tpl-body" rows="11" required maxlength="20000">${esc(currentBody)}</textarea>
          <div class="placeholder-section">
            <span class="muted">Click a placeholder to insert into body:</span>
            <div class="placeholder-chips">${placeholderChips}</div>
          </div>
          <div class="muted-btn-row">
            <button type="submit" class="btn-primary">Save Template</button>
            <button type="button" id="btn-preview-email" class="secondary">Preview Sample</button>
            <button type="button" id="btn-restore-builtin" class="secondary">Load Built-in Default</button>
            ${selectedScope === 'state' && stateOverride ? '<button type="button" id="btn-reset-state-email" class="danger">Reset State to Global Default</button>' : ''}
          </div>
        </form>
        <div class="email-test-row">
          <label for="email-test-to">Send Test Email To</label>
          <div class="row">
            <input type="email" id="email-test-to" value="${esc(user.email || '')}" placeholder="you@example.org">
            <button type="button" id="btn-send-test-email" class="secondary">Send Test Email</button>
          </div>
        </div>
        <div id="email-template-msg"></div>
        <div id="email-preview-host"></div>
      </div>
      <div id="email-rules-host"></div>
    `;

    if (emailCfg) {
      const svcMsg = container.querySelector('#email-services-msg');
      const imapHost = container.querySelector('#imap-messages-host');

      container.querySelector('#email-services-form').addEventListener('submit', async (e) => {
        e.preventDefault();
        svcMsg.innerHTML = '';
        try {
          await apiPut('/admin/email-config', readEmailServicesForm(container));
          await loadAndRender('Email service settings saved.');
        } catch (err) {
          svcMsg.innerHTML = `<div class="error">${esc(err.message || 'Failed to save email services')}</div>`;
        }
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
    }

    const msgEl = container.querySelector('#email-template-msg');
    const previewHost = container.querySelector('#email-preview-host');
    const subjectEl = container.querySelector('#email-tpl-subject');
    const bodyEl = container.querySelector('#email-tpl-body');

    container.querySelector('#email-scope')?.addEventListener('change', (e) => {
      selectedScope = e.target.value;
      if (selectedScope === 'state' && !selectedStateId && states.length) {
        selectedStateId = states[0].id;
      }
      loadAndRender();
    });

    container.querySelector('#email-state-id')?.addEventListener('change', (e) => {
      selectedStateId = e.target.value;
      loadAndRender();
    });

    container.querySelectorAll('[data-insert-token]').forEach(btn => {
      btn.addEventListener('click', () => {
        const token = btn.getAttribute('data-insert-token');
        const start = bodyEl.selectionStart ?? bodyEl.value.length;
        const end = bodyEl.selectionEnd ?? bodyEl.value.length;
        bodyEl.value = bodyEl.value.slice(0, start) + token + bodyEl.value.slice(end);
        bodyEl.focus();
        bodyEl.selectionStart = bodyEl.selectionEnd = start + token.length;
      });
    });

    container.querySelector('#btn-restore-builtin').addEventListener('click', () => {
      subjectEl.value = data.defaults.subject;
      bodyEl.value = data.defaults.body;
      msgEl.innerHTML = '<div class="notice">Loaded built-in default text. Click Save Template to persist.</div>';
    });

    container.querySelector('#judge-email-template-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      msgEl.innerHTML = '';
      try {
        await apiPut('/admin/email-templates/judge-signup', {
          scope: selectedScope,
          stateId: selectedScope === 'state' ? Number(selectedStateId) : null,
          subject: subjectEl.value,
          body: bodyEl.value,
        });
        await loadAndRender('Email template saved.');
      } catch (err) {
        msgEl.innerHTML = `<div class="error">${esc(err.message || 'Save failed')}</div>`;
      }
    });

    container.querySelector('#btn-reset-state-email')?.addEventListener('click', async () => {
      if (!selectedStateId) return;
      await apiDelete(`/admin/email-templates/judge-signup/state/${encodeURIComponent(String(selectedStateId))}`);
      await loadAndRender('State override cleared — now inheriting Global Default.');
    });

    container.querySelector('#btn-preview-email').addEventListener('click', async () => {
      msgEl.innerHTML = '';
      try {
        const res = await apiPost('/admin/email-templates/judge-signup/preview', {
          subject: subjectEl.value,
          body: bodyEl.value,
          stateId: selectedScope === 'state' && selectedStateId ? Number(selectedStateId) : null,
        });
        previewHost.innerHTML = `
          <div class="email-preview-box">
            <h4>Preview</h4>
            <div><strong>Subject:</strong> ${esc(res.subject)}</div>
            <pre>${esc(res.body)}</pre>
          </div>
        `;
      } catch (err) {
        msgEl.innerHTML = `<div class="error">${esc(err.message || 'Preview failed')}</div>`;
      }
    });

    container.querySelector('#btn-send-test-email').addEventListener('click', async () => {
      msgEl.innerHTML = '';
      const toEmail = container.querySelector('#email-test-to').value.trim();
      try {
        const res = await apiPost('/admin/email-templates/judge-signup/test', {
          toEmail: toEmail || undefined,
          subject: subjectEl.value,
          body: bodyEl.value,
          stateId: selectedScope === 'state' && selectedStateId ? Number(selectedStateId) : null,
        });
        const modeNote = res.smtpConfigured
          ? (res.delivered ? 'Delivered via SMTP.' : 'SMTP send failed — check server logs.')
          : 'SMTP_HOST not set (logged in dev mode).';
        msgEl.innerHTML = `<div class="notice">Test email processed for ${esc(res.to)}. ${esc(modeNote)}</div>`;
      } catch (err) {
        msgEl.innerHTML = `<div class="error">${esc(err.message || 'Test send failed')}</div>`;
      }
    });

    await mountEmailRulesSection(container.querySelector('#email-rules-host'), { user, states });
  }

  await loadAndRender();
}

export async function renderAdminDocuments(container, { user, initialEventId = '' }) {
  if (!user || user.role !== 'ADMIN') {
    container.innerHTML = '<p>Access denied.</p>';
    return;
  }

  container.innerHTML = '<p>Loading event document repositories…</p>';
  const [events, sessions] = await Promise.all([
    apiGet('/events'),
    apiGet('/sessions'),
  ]);

  if (!events.length) {
    container.innerHTML = `
      <h2>Event Document Repository</h2>
      <div class="card"><p>No events exist yet. Create an event first before uploading judge documents.</p></div>
    `;
    return;
  }

  let selectedEventId = initialEventId && events.some(e => String(e.id) === String(initialEventId))
    ? String(initialEventId)
    : String(events[0].id);

  async function renderSelectedEvent() {
    const ev = events.find(e => String(e.id) === selectedEventId) || events[0];
    const evSessions = sessions.filter(s => String(s.eventId) === String(ev.id));

    const [evRepo, ...sessRepos] = await Promise.all([
      apiGet(`/documents/events/${ev.id}`),
      ...evSessions.map(s => apiGet(`/documents/sessions/${s.id}`)),
    ]);

    container.innerHTML = `
      <h2>Event Document Repository</h2>
      <p class="muted">Documents added here are encrypted at rest and visible only to logged-in judges signed up for the corresponding conference or individual event.</p>
      <div class="card">
        <label for="doc-event-select">Conference / Event</label>
        <select id="doc-event-select">
          ${events.map(e => `<option value="${e.id}" ${String(e.id) === String(ev.id) ? 'selected' : ''}>${esc(e.name)} (${esc(e.level)} · ${esc(e.stateName || '')})</option>`).join('')}
        </select>
      </div>

      <div class="card doc-repo-card">
        <h3>Conference-Level Documents — ${esc(ev.name)}</h3>
        <p class="muted">Available to any logged-in judge signed up for at least one session in this conference.</p>
        ${renderDocItemsHtml(evRepo.documents, { canDelete: true, emptyText: 'No conference-level documents yet.' })}
        ${renderAddDocFormHtml('event-' + ev.id, 'Add Conference Document or Link')}
      </div>

      <h3>Individual Event (Session) Documents</h3>
      ${evSessions.length === 0 ? '<div class="card"><p class="muted">No individual event sessions in this conference yet.</p></div>' : ''}
      ${evSessions.map((sess, idx) => {
        const repo = sessRepos[idx];
        return `
          <div class="card doc-repo-card">
            <h4>${esc(sess.name)} <span class="badge">${esc(sess.sessionType)}</span></h4>
            <p class="muted">Available only to logged-in judges signed up specifically for ${esc(sess.name)}.</p>
            ${renderDocItemsHtml(repo.sessionDocuments, { canDelete: true, emptyText: 'No documents for this individual event yet.' })}
            ${renderAddDocFormHtml('session-' + sess.id, 'Add Document or Link to ' + sess.name)}
          </div>
        `;
      }).join('')}
    `;

    container.querySelector('#doc-event-select').addEventListener('change', (e) => {
      selectedEventId = e.target.value;
      renderSelectedEvent();
    });

    wireAddDocForm(container, 'event-' + ev.id, `/documents/events/${ev.id}`, renderSelectedEvent);
    for (const sess of evSessions) {
      wireAddDocForm(container, 'session-' + sess.id, `/documents/sessions/${sess.id}`, renderSelectedEvent);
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
