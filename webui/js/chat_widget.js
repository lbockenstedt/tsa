// webui/js/chat_widget.js — In-app Live Support chat bubble bridged to a Teams channel.
import { apiGet, apiPost, apiDelete, esc, fmtDate } from './api.js';

const WIDGET_ID = 'live-support-widget';
const POLL_MS = 5000;

let pollTimer = null;

function stopPolling() {
  if (pollTimer) {
    clearInterval(pollTimer);
    pollTimer = null;
  }
}

/** Remove any existing widget instance and stop polling (logout / re-init). */
export function destroyChatWidget() {
  stopPolling();
  const existing = document.getElementById(WIDGET_ID);
  if (existing) existing.remove();
}

function renderMessages(listEl, messages) {
  listEl.innerHTML = (messages || []).map((m) => {
    const mine = m.sender === 'user';
    return `
      <div style="display:flex;justify-content:${mine ? 'flex-end' : 'flex-start'};margin:0.3rem 0;">
        <div style="max-width:80%;padding:0.4rem 0.6rem;border-radius:10px;font-size:0.85rem;
          background:${mine ? '#dbeafe' : '#e5e7eb'};color:#111827;text-align:left;">
          <div style="font-size:0.72rem;font-weight:600;color:#111827;margin-bottom:0.15rem;">${esc(mine ? 'You' : (m.sender || 'Support'))}</div>
          <div>${esc(m.text)}</div>
          <div style="font-size:0.7rem;opacity:0.75;margin-top:0.15rem;">${esc(fmtDate(m.createdAt))}</div>
        </div>
      </div>`;
  }).join('');
  listEl.scrollTop = listEl.scrollHeight;
}

function buildWidget() {
  const root = document.createElement('div');
  root.id = WIDGET_ID;
  root.style.cssText = window.innerWidth <= 900
    ? 'position:relative;order:3;margin:0.75rem 1rem -1.25rem 1rem;z-index:120;font-family:inherit;display:flex;flex-direction:column;align-items:flex-end;'
    : 'position:fixed;right:1rem;bottom:1.75rem;z-index:120;font-family:inherit;';

  const panel = document.createElement('div');
  panel.style.cssText = 'display:none;flex-direction:column;width:340px;max-width:92vw;height:60vh;' +
    'background:#fff;border:1px solid #e5e7eb;border-radius:12px;box-shadow:0 8px 24px rgba(0,0,0,0.15);overflow:hidden;margin-bottom:0.5rem;';
  panel.innerHTML = `
    <div style="padding:0.6rem 0.9rem;background:#1d4ed8;color:#fff;font-weight:600;display:flex;justify-content:space-between;align-items:center;">
      <span>Live Support</span>
      <span style="display:flex;gap:0.5rem;align-items:center;">
        <button type="button" data-chat-clear style="background:none;border:none;color:#fff;font-size:0.75rem;font-weight:400;cursor:pointer;line-height:1;" aria-label="Clear chat messages">Clear</button>
        <button type="button" data-chat-close style="background:none;border:none;color:#fff;font-size:1.1rem;cursor:pointer;line-height:1;" aria-label="Close live support chat">×</button>
      </span>
    </div>
    <div data-chat-messages style="flex:1;overflow-y:auto;padding:0.6rem;display:flex;flex-direction:column;background:#f9fafb;"></div>
    <div data-chat-error style="display:none;color:#dc2626;font-size:0.8rem;padding:0 0.6rem;"></div>
    <div style="display:flex;gap:0.4rem;padding:0.5rem;border-top:1px solid #e5e7eb;">
      <input type="text" data-chat-input placeholder="Type a message…" style="flex:1;padding:0.45rem 0.6rem;border:1px solid #d1d5db;border-radius:8px;font-size:0.9rem;" />
      <button type="button" data-chat-send style="padding:0.45rem 0.9rem;background:#2563eb;color:#fff;border:none;border-radius:8px;font-weight:600;cursor:pointer;">Send</button>
    </div>`;

  const toggle = document.createElement('button');
  toggle.type = 'button';
  toggle.textContent = 'Live Support';
  toggle.style.cssText = 'display:block;margin-left:auto;padding:0.55rem 1.1rem;background:var(--tsa-red,#dc2626);color:#fff;' +
    'border:none;border-radius:999px;font-weight:600;font-size:0.9rem;cursor:pointer;box-shadow:0 4px 12px rgba(0,0,0,0.2);';

  root.appendChild(panel);
  root.appendChild(toggle);
  const footer = document.querySelector('.footer');
  if (window.innerWidth <= 900 && footer && footer.parentNode) {
    footer.parentNode.insertBefore(root, footer);
  } else {
    document.body.appendChild(root);
  }

  const messagesEl = panel.querySelector('[data-chat-messages]');
  const inputEl = panel.querySelector('[data-chat-input]');
  const errorEl = panel.querySelector('[data-chat-error]');
  const sendBtn = panel.querySelector('[data-chat-send]');
  const closeBtn = panel.querySelector('[data-chat-close]');
  const clearBtn = panel.querySelector('[data-chat-clear]');

  function showError(msg) {
    errorEl.textContent = msg || '';
    errorEl.style.display = msg ? 'block' : 'none';
  }

  async function refreshMessages() {
    try {
      const data = await apiGet('/chat/messages');
      renderMessages(messagesEl, data && data.messages);
      showError('');
    } catch (err) {
      showError(err && err.message ? err.message : 'Failed to load chat');
    }
  }

  function setOpen(open) {
    panel.style.display = open ? 'flex' : 'none';
    if (open) {
      refreshMessages();
      stopPolling();
      pollTimer = setInterval(refreshMessages, POLL_MS);
      inputEl.focus();
    } else {
      stopPolling();
    }
  }

  toggle.addEventListener('click', () => setOpen(panel.style.display === 'none'));
  closeBtn.addEventListener('click', () => setOpen(false));

  async function send() {
    const text = (inputEl.value || '').trim();
    if (!text) return;
    sendBtn.disabled = true;
    try {
      await apiPost('/chat/send', { text });
      inputEl.value = '';
      await refreshMessages();
    } catch (err) {
      showError(err && err.message ? err.message : 'Failed to send message');
    } finally {
      sendBtn.disabled = false;
      inputEl.focus();
    }
  }

  async function clearChat() {
    clearBtn.disabled = true;
    try {
      await apiDelete('/chat/messages');
      await refreshMessages();
    } catch (err) {
      showError(err && err.message ? err.message : 'Failed to clear chat');
    } finally {
      clearBtn.disabled = false;
    }
  }

  sendBtn.addEventListener('click', send);
  clearBtn.addEventListener('click', clearChat);
  inputEl.addEventListener('keydown', (ev) => {
    if (ev.key === 'Enter') {
      ev.preventDefault();
      send();
    }
  });
}

/**
 * Show the Live Support bubble for a logged-in user when chat is enabled.
 * Passing a falsy user (logout) tears the widget down. Safe to call repeatedly.
 */
export async function initChatWidget(user) {
  destroyChatWidget();
  if (!user) return;
  let status = null;
  try {
    status = await apiGet('/chat/status');
  } catch (_) {
    status = null;
  }
  if (!(status && status.enabled)) return;
  buildWidget();
}