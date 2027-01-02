import { apiGet, apiPost, apiPatch, apiDelete, esc, fmtDate, toIsoLocal } from '../api.js';
import { attachClickOutsideAutosave, showUndoToast } from '../autosave_undo.js';
import { fetchAttachableDocuments, readDocAttachmentPickerIds, renderDocAttachmentPickerHtml } from './admin_email_docs.js';

function toLocalDatetimeInput(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  const pad = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function formatTriggerSummary(rule) {
  if (rule.triggerType === 'ON_SIGNUP') return 'Immediate: Sign Up for Event';
  if (rule.triggerType === 'ON_UNREGISTER') return 'Immediate: Drop / Unregister Event';
  if (rule.triggerType === 'ON_JUDGE_REMOVED') return 'Immediate: Judge Removed by Admin';
  if (rule.triggerType === 'ON_NEW_USER_PASSWORD') return 'Immediate: New User Temporary Password';
  if (false) {
    return 'On Signup (Immediate)';
  }
  if (rule.triggerType === 'SPECIFIC_DATE') {
    return `Specific Date: ${fmtDate(rule.scheduledAt) || rule.scheduledAt || '—'}`;
  }
  const val = rule.offsetValue ?? 0;
  const unit = (rule.offsetUnit || 'DAYS').toLowerCase();
  const dir = (rule.offsetDirection || 'BEFORE').toLowerCase();
  const ref = rule.referencePoint === 'EVENT_END' ? 'event end' : 'event start';
  return `${val} ${unit} ${dir} ${ref}`;
}

function formatScopeLabel(rule) {
  if (rule.scope === 'GLOBAL') return 'Global (All States & Events)';
  if (rule.scope === 'STATE') return `State: ${rule.stateName || rule.stateId || '—'}`;
  return `Event: ${rule.eventName || rule.eventId || '—'}`;
}

export async function mountEmailRulesSection(hostEl, { user, states = [] }) {
  if (!hostEl || !user || user.role !== 'ADMIN') return;

  let editingRuleId = null;
  let formVisible = false;
  let activeTokenTarget = 'body';
  let cleanupRuleAutosave = null;

  async function renderRules(notice = '') {
    if (cleanupRuleAutosave) {
      cleanupRuleAutosave();
      cleanupRuleAutosave = null;
    }
    const [rulesRes, events, deliveriesRes, attachableDocs] = await Promise.all([
      apiGet('/admin/email-rules'),
      apiGet('/events'),
      apiGet('/admin/email-rules/deliveries?limit=50'),
      fetchAttachableDocuments(),
    ]);

    const rules = rulesRes.rules || [];
    const placeholders = rulesRes.placeholders || [];
    const defaults = rulesRes.defaults || {};
    const smtpConfigured = Boolean(rulesRes.smtpConfigured);
    const deliveries = deliveriesRes.deliveries || [];
    const editingRule = editingRuleId ? rules.find(r => r.id === editingRuleId) || null : null;
    const isEditingBuiltinJudgeRule = Boolean(editingRule && String(editingRule.systemKey || '').startsWith('judge_signup_'));

    const defaultStateId = user.isSuperAdmin
      ? (editingRule?.stateId ?? states[0]?.id ?? '')
      : (user.stateId ?? '');
    const defaultScope = editingRule?.scope || 'EVENT';
    const defaultTrigger = editingRule?.triggerType || 'RELATIVE_TO_EVENT';
    const selectedRoles = new Set(editingRule?.recipientRoles || ['JUDGE']);

    const ruleRows = rules.length
      ? `
        <table class="email-rules-table">
          <thead>
            <tr>
              <th>Rule</th>
              <th>Scope</th>
              <th>Audience</th>
              <th>Trigger</th>
              <th>Status</th>
              <th class="actions-col">Actions</th>
            </tr>
          </thead>
          <tbody>
            ${rules.map(r => {
              const sysKey = String(r.systemKey || '');
              const isBuiltin = sysKey.startsWith('judge_signup_');
              const isGlobalBuiltin = sysKey === 'judge_signup_global';
              const isStateBuiltin = sysKey.startsWith('judge_signup_state_');
              const isReadOnly = Boolean(r.readOnly);
              const badgeHtml = r.inherited
                ? ' <span class="badge warn">Inherited from Global</span>'
                : (isBuiltin ? ' <span class="badge">Built-in</span>' : '');
              const actionsHtml = isReadOnly
                ? `
                  <button type="button" class="btn-small" data-customize-judge-rule>Customize for State</button>
                  <button type="button" class="btn-small secondary" data-test-rule="${esc(String(r.id))}">Test</button>
                `
                : `
                  <button type="button" class="btn-small secondary" data-edit-rule="${esc(String(r.id))}">Edit</button>
                  <button type="button" class="btn-small secondary" data-test-rule="${esc(String(r.id))}">Test</button>
                  ${!isBuiltin ? `<button type="button" class="btn-small" data-send-rule-now="${esc(String(r.id))}">Send Now</button>` : ''}
                  ${!isGlobalBuiltin ? `<button type="button" class="btn-small danger" data-delete-rule="${esc(String(r.id))}">${isStateBuiltin ? 'Reset to Global' : 'Delete'}</button>` : ''}
                `;
              return `
                <tr>
                  <td>
                    <strong>${esc(r.name)}</strong>${badgeHtml}
                    <div class="doc-meta">${esc(r.subject)}</div>
                  </td>
                  <td>${esc(formatScopeLabel(r))}</td>
                  <td>
                    <div>${(r.recipientRoles || []).map(role => `<span class="badge">${esc(role)}</span>`).join(' ')}</div>
                    <div class="doc-meta">${r.recipientScope === 'STATE_USERS' ? 'All matching users in state' : 'Signed-up users'}</div>
                  </td>
                  <td>${esc(formatTriggerSummary(r))}</td>
                  <td>
                    ${isReadOnly
                      ? `<span class="badge ${r.enabled ? 'ok' : 'warn'}">${r.enabled ? 'Enabled' : 'Paused'}</span>`
                      : `<button type="button" class="btn-small secondary" data-toggle-rule="${esc(String(r.id))}">${r.enabled ? 'Enabled' : 'Paused'}</button>`
                    }
                  </td>
                  <td class="actions-col">${actionsHtml}</td>
                </tr>
              `;
            }).join('')}
          </tbody>
        </table>
      `
      : '<p class="muted">No scheduled or event email rules configured yet. Click "+ New Email Rule" to create one.</p>';

    const placeholderChips = placeholders.map(p => (
      `<button type="button" class="secondary btn-small placeholder-chip" data-rule-token="${esc(p.token)}" title="${esc(p.description)}">${esc(p.token)}</button>`
    )).join('');

    const formCardHtml = formVisible ? `
      <div class="card email-rule-form" id="email-rule-form-card">
        <h3>${editingRule ? 'Edit Email Rule' : 'New Email Rule'}</h3>
        ${isEditingBuiltinJudgeRule ? '<p class="muted">Built-in Judge Signup Confirmation rule: fires immediately when a judge signs up (combining multi-slot signups into one email). Scope, audience, and trigger are fixed; edit the name, status, subject, or message below.</p>' : ''}
        <form id="email-rule-form">
          <div class="doc-form-grid">
            <div>
              <label for="rule-name">Rule Name</label>
              <input type="text" id="rule-name" value="${esc(editingRule?.name || '')}" placeholder="e.g. 3-Day Judge Reminder" required maxlength="200">
            </div>
            <div>
              <label for="rule-scope">Target Scope</label>
              <select id="rule-scope" ${isEditingBuiltinJudgeRule ? 'disabled' : ''}>
                <option value="EVENT" ${defaultScope === 'EVENT' ? 'selected' : ''}>Specific Event / Conference</option>
                <option value="STATE" ${defaultScope === 'STATE' ? 'selected' : ''}>All Events in State</option>
                ${user.isSuperAdmin ? `<option value="GLOBAL" ${defaultScope === 'GLOBAL' ? 'selected' : ''}>Global (All States &amp; Events)</option>` : ''}
              </select>
            </div>
            <div id="rule-state-wrap">
              <label for="rule-state-id">State</label>
              <select id="rule-state-id" ${(user.isSuperAdmin && !isEditingBuiltinJudgeRule) ? '' : 'disabled'}>
                ${states.map(s => `<option value="${esc(String(s.id))}" ${String(s.id) === String(defaultStateId) ? 'selected' : ''}>${esc(s.name)}</option>`).join('')}
              </select>
            </div>
            <div id="rule-event-wrap">
              <label for="rule-event-id">Event / Conference</label>
              <select id="rule-event-id" ${isEditingBuiltinJudgeRule ? 'disabled' : ''}>
                ${events.map(ev => `<option value="${esc(String(ev.id))}" ${String(ev.id) === String(editingRule?.eventId ?? '') ? 'selected' : ''}>${esc(ev.name)}${ev.stateName ? ' (' + esc(ev.stateName) + ')' : ''}</option>`).join('')}
              </select>
            </div>
          </div>

          <div class="doc-form-grid">
            <div>
              <label>Recipient User Types</label>
              <div class="role-checkbox-group">
                <label><input type="checkbox" name="ruleRole" value="JUDGE" ${selectedRoles.has('JUDGE') ? 'checked' : ''} ${isEditingBuiltinJudgeRule ? 'disabled' : ''}> Judges</label>
                <label><input type="checkbox" name="ruleRole" value="STUDENT" ${selectedRoles.has('STUDENT') ? 'checked' : ''} ${isEditingBuiltinJudgeRule ? 'disabled' : ''}> Students</label>
                <label><input type="checkbox" name="ruleRole" value="ADMIN" ${selectedRoles.has('ADMIN') ? 'checked' : ''} ${isEditingBuiltinJudgeRule ? 'disabled' : ''}> Admins</label>
              </div>
            </div>
            <div>
              <label for="rule-recipient-scope">Who Receives It</label>
              <select id="rule-recipient-scope" ${isEditingBuiltinJudgeRule ? 'disabled' : ''}>
                <option value="EVENT_SIGNUPS" ${(editingRule?.recipientScope || 'EVENT_SIGNUPS') === 'EVENT_SIGNUPS' ? 'selected' : ''}>Users signed up for the event (plus admins if selected)</option>
                <option value="STATE_USERS" ${editingRule?.recipientScope === 'STATE_USERS' ? 'selected' : ''}>All users of selected role(s) in the state</option>
              </select>
            </div>
            <div>
              <label for="rule-trigger-type">When to Send</label>
              <select id="rule-trigger-type" ${isEditingBuiltinJudgeRule ? 'disabled' : ''}>
                <option value="RELATIVE_TO_EVENT" ${defaultTrigger === 'RELATIVE_TO_EVENT' ? 'selected' : ''}>Relative to Event Start / End</option>
                <option value="SPECIFIC_DATE" ${defaultTrigger === 'SPECIFIC_DATE' ? 'selected' : ''}>Specific Date &amp; Time</option>
                <option value="ON_SIGNUP" ${defaultTrigger === 'ON_SIGNUP' ? 'selected' : ''}>Immediate: Sign Up for Event</option>
                <option value="ON_UNREGISTER" ${defaultTrigger === 'ON_UNREGISTER' ? 'selected' : ''}>Immediate: Drop / Unregister Event</option>
                <option value="ON_JUDGE_REMOVED" ${defaultTrigger === 'ON_JUDGE_REMOVED' ? 'selected' : ''}>Immediate: Judge Removed by Admin</option>
                <option value="ON_NEW_USER_PASSWORD" ${defaultTrigger === 'ON_NEW_USER_PASSWORD' ? 'selected' : ''}>Immediate: New User Temporary Password</option>
              </select>
            </div>
            <div>
              <label><input type="checkbox" id="rule-enabled" ${editingRule ? (editingRule.enabled ? 'checked' : '') : 'checked'}> Rule Enabled</label>
            </div>
          </div>

          <div id="rule-relative-wrap" class="doc-form-grid">
            <div>
              <label for="rule-offset-val">Amount of Time</label>
              <input type="number" id="rule-offset-val" min="0" max="36500" value="${esc(String(editingRule?.offsetValue ?? 3))}">
            </div>
            <div>
              <label for="rule-offset-unit">Unit</label>
              <select id="rule-offset-unit">
                <option value="MINUTES" ${editingRule?.offsetUnit === 'MINUTES' ? 'selected' : ''}>Minutes</option>
                <option value="HOURS" ${editingRule?.offsetUnit === 'HOURS' ? 'selected' : ''}>Hours</option>
                <option value="DAYS" ${(editingRule?.offsetUnit || 'DAYS') === 'DAYS' ? 'selected' : ''}>Days</option>
              </select>
            </div>
            <div>
              <label for="rule-offset-dir">Direction</label>
              <select id="rule-offset-dir">
                <option value="BEFORE" ${(editingRule?.offsetDirection || 'BEFORE') === 'BEFORE' ? 'selected' : ''}>Before</option>
                <option value="AFTER" ${editingRule?.offsetDirection === 'AFTER' ? 'selected' : ''}>After</option>
              </select>
            </div>
            <div>
              <label for="rule-ref-point">Reference Point</label>
              <select id="rule-ref-point">
                <option value="EVENT_START" ${(editingRule?.referencePoint || 'EVENT_START') === 'EVENT_START' ? 'selected' : ''}>Event Start</option>
                <option value="EVENT_END" ${editingRule?.referencePoint === 'EVENT_END' ? 'selected' : ''}>Event End</option>
              </select>
            </div>
          </div>

          <div id="rule-specific-wrap">
            <label for="rule-scheduled-at">Send At (Date &amp; Time)</label>
            <input type="datetime-local" id="rule-scheduled-at" value="${esc(toLocalDatetimeInput(editingRule?.scheduledAt))}">
          </div>

          <div id="rule-signup-hint" class="muted" style="display:none;margin:0.5rem 0;">
            Fires automatically as soon as a matching user signs up (and notifies Admins if selected).
          </div>

          <div class="email-composer-fields">
            <label for="rule-subject">Email Subject</label>
            <input type="text" id="rule-subject" value="${esc(editingRule?.subject || '')}" placeholder="e.g. Reminder: {event_name} starts soon!" required maxlength="300">
          </div>

          <div class="email-composer-fields">
            <label for="rule-custom-emails">Custom To Emails (optional)</label>
            <input type="text" id="rule-custom-emails" value="${esc(editingRule?.customEmails || '')}" placeholder="Comma-separated emails (e.g. admin@example.com, lead@example.com)">
          </div>
          <div class="email-composer-fields">
            <label for="rule-cc">CC (optional)</label>
            <input type="text" id="rule-cc" value="${esc(editingRule?.cc || '')}" placeholder="Comma-separated emails">
            <div style="margin-top:4px;">
              <select id="rule-cc-user" aria-label="Insert a user email into CC">
                <option value="">— Insert Office 365 user… —</option>
              </select>
            </div>
          </div>

          <div class="email-composer-fields">
            <label for="rule-body">Email Body</label>
            <textarea id="rule-body" class="email-body-textarea" rows="14" placeholder="Hello {recipient_name},&#10;&#10;Thank you reminder for {event_name} ({event_starts_at})..." required maxlength="20000">${esc(editingRule?.body || '')}</textarea>
          </div>

          <div class="email-composer-fields" id="rule-attachments-wrap">
            <label>Document Attachments (optional)</label>
            ${renderDocAttachmentPickerHtml(attachableDocs, editingRule?.attachmentDocIds || [])}
            <p class="muted" style="margin:4px 0 0;">Attached uploaded documents are sent along with the email (HTML body when it contains tags, otherwise plain text with line breaks).</p>
          </div>

          <div class="placeholder-section">
            <span class="muted">Click a variable to insert into subject or body:</span>
            <div class="placeholder-chips">${placeholderChips}</div>
          </div>

          <div class="muted-btn-row">
            <button type="submit" class="btn-primary">${editingRule ? 'Update Rule' : 'Create Rule'}</button>
            <button type="button" id="btn-preview-rule" class="secondary">Preview Rendered Email</button>
            ${isEditingBuiltinJudgeRule ? '<button type="button" id="btn-restore-judge-default" class="secondary">Load Built-in Default</button>' : ''}
            <button type="button" id="btn-cancel-rule" class="secondary">Cancel</button>
          </div>
        </form>
        <div id="email-rule-preview-host"></div>
      </div>
    ` : '';

    const deliveryRows = deliveries.length
      ? `
        <table class="delivery-log-table">
          <thead>
            <tr>
              <th>Sent</th>
              <th>Rule</th>
              <th>Event</th>
              <th>Recipient</th>
              <th>Role</th>
              <th>Trigger</th>
              <th>Subject</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            ${deliveries.map(d => `
              <tr>
                <td>${esc(fmtDate(d.sentAt))}</td>
                <td>${esc(d.ruleName || ('#' + d.ruleId))}</td>
                <td>${esc(d.eventName || '—')}</td>
                <td>${esc(d.recipientEmail)}</td>
                <td><span class="badge">${esc(d.recipientRole || '')}</span></td>
                <td>${esc(d.triggerType || '')}</td>
                <td>${esc(d.subject || '')}</td>
                <td><span class="badge ${d.delivered ? 'ok' : 'warn'}">${d.delivered ? 'Delivered' : 'Dev Log / Failed'}</span></td>
              </tr>
            `).join('')}
          </tbody>
        </table>
      `
      : '<p class="muted">No automated emails have been sent yet.</p>';

    hostEl.innerHTML = `
      <div class="section-header-row">
        <div>
          <h2>Email Automations &amp; Templates</h2>
          <p class="subtle" style="margin:0;">Manage all automated emails in one place — built-in Judge Signup Confirmation plus scheduled reminders, specific-date blasts, and signup triggers.
            <span class="badge ${smtpConfigured ? 'ok' : 'warn'}">${smtpConfigured ? 'SMTP Configured' : 'SMTP Dev Log Mode'}</span>
          </p>
        </div>
        <div class="actions-right">
          <button type="button" id="btn-new-email-rule" class="btn-primary">+ New Email Rule</button>
          <button type="button" id="btn-run-due-rules" class="secondary">Run Due Emails Now</button>
        </div>
      </div>
      <div class="card">
        <div id="email-rules-msg">${notice ? `<div class="notice">${esc(notice)}</div>` : ''}</div>
        ${formCardHtml}
        <div class="doc-section">
          <h3>Configured Email Rules</h3>
          ${ruleRows}
        </div>
        <div class="doc-section">
          <h3>Recent Automated Email Deliveries</h3>
          ${deliveryRows}
        </div>
      </div>
    `;

    const msgEl = hostEl.querySelector('#email-rules-msg');
    const showErr = (err) => {
      msgEl.innerHTML = `<div class="error">${esc(err?.message || String(err))}</div>`;
    };

    hostEl.querySelector('#btn-new-email-rule').addEventListener('click', () => {
      editingRuleId = null;
      formVisible = true;
      renderRules();
    });

    hostEl.querySelector('#btn-run-due-rules').addEventListener('click', async () => {
      msgEl.innerHTML = '<p class="muted">Evaluating due email rules…</p>';
      try {
        const res = await apiPost('/admin/email-rules/run-due', {});
        await renderRules(`Processed ${res.processedRules} rule(s): ${res.sentCount} sent (${res.deliveredCount} delivered via SMTP, ${res.skippedCount} already sent).`);
      } catch (err) {
        showErr(err);
      }
    });

    hostEl.querySelectorAll('[data-customize-judge-rule]').forEach(btn => {
      btn.addEventListener('click', async () => {
        try {
          const created = await apiPost('/admin/email-rules/judge-signup/customize', {
            stateId: user.stateId ?? null,
          });
          editingRuleId = created.id;
          formVisible = true;
          await renderRules('Created state override for Judge Signup Confirmation. Edit and click Update Rule to customize.');
        } catch (err) {
          showErr(err);
        }
      });
    });

    hostEl.querySelectorAll('[data-toggle-rule]').forEach(btn => {
      btn.addEventListener('click', async () => {
        const id = Number(btn.getAttribute('data-toggle-rule'));
        const rule = rules.find(r => r.id === id);
        if (!rule) return;
        try {
          await apiPatch(`/admin/email-rules/${id}`, { enabled: !rule.enabled });
          await renderRules(`Rule "${rule.name}" ${!rule.enabled ? 'enabled' : 'paused'}.`);
        } catch (err) {
          showErr(err);
        }
      });
    });

    hostEl.querySelectorAll('[data-edit-rule]').forEach(btn => {
      btn.addEventListener('click', () => {
        editingRuleId = Number(btn.getAttribute('data-edit-rule'));
        formVisible = true;
        renderRules();
      });
    });

    hostEl.querySelectorAll('[data-test-rule]').forEach(btn => {
      btn.addEventListener('click', async () => {
        const id = Number(btn.getAttribute('data-test-rule'));
        const target = prompt('Send test email to:', user.email || '');
        if (target === null) return;
        try {
          const res = await apiPost(`/admin/email-rules/${id}/test`, { toEmail: target.trim() || undefined });
          await renderRules(`Test email processed for ${res.to} (${res.delivered ? 'Delivered via SMTP' : 'Logged in dev mode'}).`);
        } catch (err) {
          showErr(err);
        }
      });
    });

    hostEl.querySelectorAll('[data-send-rule-now]').forEach(btn => {
      btn.addEventListener('click', async () => {
        const id = Number(btn.getAttribute('data-send-rule-now'));
        const rule = rules.find(r => r.id === id);
        if (!confirm(`Send "${rule?.name || 'this rule'}" immediately to all matching recipients?`)) return;
        try {
          const res = await apiPost(`/admin/email-rules/${id}/send-now`, {});
          await renderRules(`Sent "${rule?.name || 'rule'}" to ${res.sentCount} recipient(s).`);
        } catch (err) {
          showErr(err);
        }
      });
    });

    hostEl.querySelectorAll('[data-delete-rule]').forEach(btn => {
      btn.addEventListener('click', async () => {
        const id = Number(btn.getAttribute('data-delete-rule'));
        const rule = rules.find(r => r.id === id);
        const isStateBuiltin = String(rule?.systemKey || '').startsWith('judge_signup_state_');
        if (!confirm(isStateBuiltin ? 'Reset Judge Signup Confirmation back to the Global Default?' : 'Delete this email rule?')) return;
        try {
          await apiDelete(`/admin/email-rules/${id}`);
          if (editingRuleId === id) {
            editingRuleId = null;
            formVisible = false;
          }
          await renderRules(isStateBuiltin ? 'State override cleared — now inheriting Global Default.' : 'Email rule deleted.');
        } catch (err) {
          showErr(err);
        }
      });
    });

    if (formVisible) {
      const formEl = hostEl.querySelector('#email-rule-form');
      const scopeEl = hostEl.querySelector('#rule-scope');
      const stateWrap = hostEl.querySelector('#rule-state-wrap');
      const eventWrap = hostEl.querySelector('#rule-event-wrap');
      const triggerEl = hostEl.querySelector('#rule-trigger-type');
      const relWrap = hostEl.querySelector('#rule-relative-wrap');
      const specWrap = hostEl.querySelector('#rule-specific-wrap');
      const signupHint = hostEl.querySelector('#rule-signup-hint');
      const subjectEl = hostEl.querySelector('#rule-subject');
      const bodyEl = hostEl.querySelector('#rule-body');
      const ccEl = hostEl.querySelector('#rule-cc');
      const ccUserEl = hostEl.querySelector('#rule-cc-user');
      const previewHost = hostEl.querySelector('#email-rule-preview-host');

      // Populate the CC user dropdown from Office 365 tenant users (best-effort: stays
      // empty with a hint when the endpoint is unavailable, e.g. SMTP not OAuth2-configured).
      if (ccUserEl) {
        apiGet('/admin/email/o365-users')
          .then(users => {
            const list = Array.isArray(users) ? users : [];
            if (!list.length) {
              ccUserEl.innerHTML = '<option value="">— No Office 365 users available —</option>';
              return;
            }
            ccUserEl.innerHTML = '<option value="">— Insert Office 365 user… —</option>' +
              list.map(u => {
                const label = u.displayName ? `${u.displayName} (${u.email})` : u.email;
                return `<option value="${esc(u.email)}">${esc(label)}</option>`;
              }).join('');
          })
          .catch(() => {
            ccUserEl.innerHTML = '<option value="">— Office 365 users unavailable —</option>';
          });
        ccUserEl.addEventListener('change', () => {
          const email = ccUserEl.value;
          if (!email) return;
          const existing = String(ccEl.value || '').split(',').map(s => s.trim()).filter(Boolean);
          if (!existing.some(e => e.toLowerCase() === email.toLowerCase())) {
            ccEl.value = existing.length ? `${existing.join(', ')}, ${email}` : email;
          }
          ccUserEl.value = '';
          ccEl.dispatchEvent(new Event('input', { bubbles: true }));
        });
      }

      const syncFormVisibility = () => {
        const sc = scopeEl.value;
        stateWrap.style.display = sc === 'STATE' ? 'block' : 'none';
        eventWrap.style.display = sc === 'EVENT' ? 'block' : 'none';
        const tr = triggerEl.value;
        relWrap.style.display = tr === 'RELATIVE_TO_EVENT' ? 'grid' : 'none';
        specWrap.style.display = tr === 'SPECIFIC_DATE' ? 'block' : 'none';
        signupHint.style.display = tr.startsWith('ON_') ? 'block' : 'none';
      };
      syncFormVisibility();
      scopeEl.addEventListener('change', syncFormVisibility);
      triggerEl.addEventListener('change', syncFormVisibility);

      subjectEl.addEventListener('focus', () => { activeTokenTarget = 'subject'; });
      bodyEl.addEventListener('focus', () => { activeTokenTarget = 'body'; });

      hostEl.querySelectorAll('[data-rule-token]').forEach(chip => {
        chip.addEventListener('click', () => {
          const token = chip.getAttribute('data-rule-token');
          const targetEl = activeTokenTarget === 'subject' ? subjectEl : bodyEl;
          const start = targetEl.selectionStart ?? targetEl.value.length;
          const end = targetEl.selectionEnd ?? targetEl.value.length;
          targetEl.value = targetEl.value.slice(0, start) + token + targetEl.value.slice(end);
          targetEl.focus();
          targetEl.selectionStart = targetEl.selectionEnd = start + token.length;
        });
      });

      hostEl.querySelector('#btn-restore-judge-default')?.addEventListener('click', () => {
        subjectEl.value = defaults.judgeSignupSubject || '';
        bodyEl.value = defaults.judgeSignupBody || '';
        msgEl.innerHTML = '<div class="notice">Loaded built-in default text. Click Update Rule to save.</div>';
      });

      hostEl.querySelector('#btn-cancel-rule').addEventListener('click', () => {
        if (cleanupRuleAutosave) { cleanupRuleAutosave(); cleanupRuleAutosave = null; }
        editingRuleId = null;
        formVisible = false;
        renderRules();
      });

      hostEl.querySelector('#btn-preview-rule').addEventListener('click', async () => {
        try {
          const roles = Array.from(formEl.querySelectorAll('input[name="ruleRole"]:checked')).map(c => c.value);
          const res = await apiPost('/admin/email-rules/preview', {
            subject: subjectEl.value,
            body: bodyEl.value,
            eventId: scopeEl.value === 'EVENT' && hostEl.querySelector('#rule-event-id').value ? Number(hostEl.querySelector('#rule-event-id').value) : null,
            stateId: scopeEl.value === 'STATE' && hostEl.querySelector('#rule-state-id').value ? Number(hostEl.querySelector('#rule-state-id').value) : null,
            recipientRole: roles[0] || 'JUDGE',
          });
          previewHost.innerHTML = `
            <div class="email-preview-box">
              <h4>Preview</h4>
              <div><strong>Subject:</strong> ${esc(res.subject)}</div>
              <pre>${esc(res.body)}</pre>
            </div>
          `;
        } catch (err) {
          showErr(err);
        }
      });

      const readRulePayload = () => {
        const recipientRoles = isEditingBuiltinJudgeRule
          ? ['JUDGE']
          : Array.from(formEl.querySelectorAll('input[name="ruleRole"]:checked')).map(c => c.value);
        const scope = scopeEl.value;
        const triggerType = triggerEl.value;
        return isEditingBuiltinJudgeRule
          ? {
              name: hostEl.querySelector('#rule-name').value.trim(),
              enabled: hostEl.querySelector('#rule-enabled').checked,
              subject: subjectEl.value.trim(),
              body: bodyEl.value,
              cc: ccEl ? ccEl.value.trim() : '',
              customEmails: (hostEl.querySelector('#rule-custom-emails')?.value || '').trim(),
              attachmentDocIds: readDocAttachmentPickerIds(formEl),
            }
          : {
              name: hostEl.querySelector('#rule-name').value.trim(),
              enabled: hostEl.querySelector('#rule-enabled').checked,
              attachmentDocIds: readDocAttachmentPickerIds(formEl),
              scope,
              stateId: scope === 'STATE' ? Number(hostEl.querySelector('#rule-state-id').value) : null,
              eventId: scope === 'EVENT' ? Number(hostEl.querySelector('#rule-event-id').value) : null,
              recipientRoles,
              recipientScope: hostEl.querySelector('#rule-recipient-scope').value,
              triggerType,
              offsetValue: triggerType === 'RELATIVE_TO_EVENT' ? Number(hostEl.querySelector('#rule-offset-val').value || 0) : null,
              offsetUnit: triggerType === 'RELATIVE_TO_EVENT' ? hostEl.querySelector('#rule-offset-unit').value : null,
              offsetDirection: triggerType === 'RELATIVE_TO_EVENT' ? hostEl.querySelector('#rule-offset-dir').value : null,
              referencePoint: triggerType === 'RELATIVE_TO_EVENT' ? hostEl.querySelector('#rule-ref-point').value : null,
              scheduledAt: triggerType === 'SPECIFIC_DATE' ? toIsoLocal(hostEl.querySelector('#rule-scheduled-at').value) : null,
              subject: subjectEl.value.trim(),
              body: bodyEl.value,
              cc: ccEl ? ccEl.value.trim() : '',
              customEmails: (hostEl.querySelector('#rule-custom-emails')?.value || '').trim(),
            };
      };

      const isRulePayloadValid = (p) => {
        if (!p.name || !p.subject || !String(p.body || '').trim()) return false;
        if (!isEditingBuiltinJudgeRule) {
          if (!p.recipientRoles || !p.recipientRoles.length) return false;
          if (p.triggerType === 'SPECIFIC_DATE' && !p.scheduledAt) return false;
        }
        return true;
      };

      const initialRuleSnap = JSON.stringify(readRulePayload());
      const prevRuleSnapshot = editingRule
        ? (isEditingBuiltinJudgeRule
            ? { name: editingRule.name, enabled: editingRule.enabled, subject: editingRule.subject, body: editingRule.body, cc: editingRule.cc || '', attachmentDocIds: editingRule.attachmentDocIds || [] }
            : {
                name: editingRule.name,
                enabled: editingRule.enabled,
                attachmentDocIds: editingRule.attachmentDocIds || [],
                scope: editingRule.scope,
                stateId: editingRule.stateId ?? null,
                eventId: editingRule.eventId ?? null,
                recipientRoles: editingRule.recipientRoles || ['JUDGE'],
                recipientScope: editingRule.recipientScope || 'EVENT_SIGNUPS',
                triggerType: editingRule.triggerType,
                offsetValue: editingRule.offsetValue ?? null,
                offsetUnit: editingRule.offsetUnit ?? null,
                offsetDirection: editingRule.offsetDirection ?? null,
                referencePoint: editingRule.referencePoint ?? null,
                scheduledAt: editingRule.scheduledAt ?? null,
                subject: editingRule.subject,
                body: editingRule.body,
                cc: editingRule.cc || '',
              })
        : null;

      async function saveRule({ fromAutosave = false } = {}) {
        const payload = readRulePayload();
        if (!isEditingBuiltinJudgeRule && (!payload.recipientRoles || !payload.recipientRoles.length)) {
          showErr('Select at least one recipient user type (Judges, Students, or Admins).');
          return;
        }
        try {
          if (cleanupRuleAutosave) { cleanupRuleAutosave(); cleanupRuleAutosave = null; }
          if (editingRule) {
            const targetId = editingRule.id;
            await apiPatch(`/admin/email-rules/${targetId}`, payload);
            editingRuleId = null;
            formVisible = false;
            await renderRules(fromAutosave ? 'Email rule auto-saved.' : 'Email rule updated.');
            showUndoToast({
              message: fromAutosave ? `Auto-saved "${payload.name}".` : `Updated "${payload.name}".`,
              onUndo: async () => {
                await apiPatch(`/admin/email-rules/${targetId}`, prevRuleSnapshot);
                await renderRules('Email rule changes undone.');
              },
            });
          } else {
            const created = await apiPost('/admin/email-rules', payload);
            editingRuleId = null;
            formVisible = false;
            await renderRules(fromAutosave ? 'New email rule auto-saved.' : 'Email rule created.');
            showUndoToast({
              message: fromAutosave ? `Auto-saved "${created.name}".` : `Created "${created.name}".`,
              onUndo: async () => {
                await apiDelete(`/admin/email-rules/${created.id}`);
                await renderRules('New email rule removed.');
              },
            });
          }
        } catch (err) {
          showErr(err);
        }
      }

      formEl.addEventListener('submit', async (e) => {
        e.preventDefault();
        await saveRule({ fromAutosave: false });
      });

      const formCardEl = hostEl.querySelector('#email-rule-form-card');
      cleanupRuleAutosave = attachClickOutsideAutosave(formCardEl, {
        ignoreSelector: '#btn-new-email-rule, [data-edit-rule]',
        isDirty: () => JSON.stringify(readRulePayload()) !== initialRuleSnap,
        isValid: () => isRulePayloadValid(readRulePayload()),
        onSave: () => saveRule({ fromAutosave: true }),
        onClose: () => {
          editingRuleId = null;
          formVisible = false;
          renderRules();
        },
      });
    }
  }

  await renderRules();

  const sysCard = document.createElement('div');
  sysCard.className = 'card';
  sysCard.style.marginTop = '1rem';
  sysCard.innerHTML = '<h3>System Email Templates</h3><p class="subtle">Customize automated emails for new user passwords, admin judge removals, and user unregistrations.</p><div id="sys-email-templates-list">Loading…</div>';
  hostEl.appendChild(sysCard);
  try {
    const sysRes = await apiGet('/admin/system-email-templates');
    const tpls = sysRes?.templates || {};
    const listEl = sysCard.querySelector('#sys-email-templates-list');
    listEl.innerHTML = Object.values(tpls).map(t => `
      <form class="sys-tpl-form" data-tpl-key="${esc(t.key)}" style="border-top:1px solid #e2e8f0;padding-top:0.75rem;margin-top:0.75rem;">
        <h4 style="margin:0 0 0.25rem;">${esc(t.label)}</h4>
        <p class="muted" style="margin:0 0 0.5rem;font-size:0.8rem;">Placeholders: ${(t.placeholders || []).map(p => `<code>${esc(p)}</code>`).join(', ')}</p>
        <div class="form-group"><label>Subject</label><input type="text" name="subject" value="${esc(t.subject || '')}" required></div>
        <div class="form-group"><label>Body</label><textarea name="body" rows="4" required>${esc(t.body || '')}</textarea></div>
        <div class="actions-right"><span class="sys-tpl-msg muted" style="margin-right:0.75rem;"></span><button type="submit" class="btn-small">Save Template</button></div>
      </form>
    `).join('');
    listEl.querySelectorAll('.sys-tpl-form').forEach(f => {
      f.addEventListener('submit', async (e) => {
        e.preventDefault();
        const key = f.getAttribute('data-tpl-key');
        const msg = f.querySelector('.sys-tpl-msg');
        msg.textContent = 'Saving…';
        try {
          await apiPut(`/admin/system-email-templates/${encodeURIComponent(key)}`, {
            subject: f.subject.value,
            body: f.body.value,
          });
          msg.textContent = 'Saved!';
        } catch (err) {
          msg.textContent = 'Error: ' + (err.message || String(err));
        }
      });
    });
  } catch (_) {}
}
