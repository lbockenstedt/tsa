// webui/js/pages/admin_chat.js — Admin → Live Chat inbox: view and reply to user live chat threads.
import { apiGet, apiPost, esc, fmtDate } from '../api.js';

const POLL_MS = 5000;

let pollTimer = null;

function stopPolling() {
  if (pollTimer) {
    clearInterval(pollTimer);
    pollTimer = null;
  }
}

function senderLabel(sender) {
  if (sender === 'user') return 'User';
  if (sender === 'teams') return 'Teams';
  return sender || 'Admin';
}

function renderMessageBubbles(messages) {
  return (messages || []).map((m) => {
    // On the admin side, anything that is not the user's or Teams' message is our own reply.
    const mine = m.sender !== 'user' && m.sender !== 'teams';
    return `
      <div style="display:flex;justify-content:${mine ? 'flex-end' : 'flex-start'};margin:0.3rem 0;">
        <div style="max-width:80%;padding:0.4rem 0.6rem;border-radius:10px;font-size:0.85rem;
          background:${mine ? '#2563eb' : '#e5e7eb'};color:${mine ? '#fff' : '#111827'};text-align:left;">
          <div style="font-size:0.7rem;opacity:0.75;margin-bottom:0.15rem;">${esc(senderLabel(m.sender))}</div>
          <div>${esc(m.text)}</div>
          <div style="font-size:0.7rem;opacity:0.75;margin-top:0.15rem;">${esc(fmtDate(m.createdAt))}</div>
        </div>
      </div>`;
  }).join('');
}

/** Render the Admin → Live Chat inbox with thread list, conversation pane, reply box, and 5s auto-refresh. */
export async function renderAdminChat(container, { user }) {
  if (!user || !user.isSuperAdmin) {
    container.innerHTML = '<p>Access denied.</p>';
    return;
  }
  stopPolling();

  let selectedUserId = null;
  let threads = [];

  container.innerHTML = `
    <h2>Live Chat</h2>
    <div style="display:flex;gap:1rem;align-items:flex-start;">
      <div id="chat-thread-list" style="width:260px;flex-shrink:0;display:flex;flex-direction:column;gap:0.4rem;max-height:70vh;overflow-y:auto;"></div>
      <div id="chat-conversation" style="flex:1;display:flex;flex-direction:column;background:#fff;border:1px solid #e5e7eb;border-radius:10px;min-height:60vh;">
        <div style="padding:0.6rem 0.9rem;border-bottom:1px solid #e5e7eb;font-weight:600;" id="chat-peer-label">Select a user thread</div>
        <div id="chat-messages" style="flex:1;overflow-y:auto;padding:0.6rem;display:flex;flex-direction:column;background:#f9fafb;max-height:50vh;"></div>
        <div id="chat-error" style="display:none;color:#dc2626;font-size:0.8rem;padding:0 0.6rem;"></div>
        <div style="display:flex;gap:0.4rem;padding:0.5rem;border-top:1px solid #e5e7eb;">
          <input type="text" id="chat-reply-input" placeholder="Type a reply…" style="flex:1;padding:0.45rem 0.6rem;border:1px solid #d1d5db;border-radius:8px;font-size:0.9rem;" ${selectedUserId ? '' : 'disabled'} />
          <button type="button" id="chat-send-btn" style="padding:0.45rem 0.9rem;background:#2563eb;color:#fff;border:none;border-radius:8px;font-weight:600;cursor:pointer;" ${selectedUserId ? '' : 'disabled'}>Send</button>
        </div>
      </div>
    </div>
  `;

  const listEl = container.querySelector('#chat-thread-list');
  const messagesEl = container.querySelector('#chat-messages');
  const peerLabelEl = container.querySelector('#chat-peer-label');
  const errorEl = container.querySelector('#chat-error');
  const inputEl = container.querySelector('#chat-reply-input');
  const sendBtn = container.querySelector('#chat-send-btn');

  function showError(msg) {
    errorEl.textContent = msg || '';
    errorEl.style.display = msg ? 'block' : 'none';
  }

  function renderThreadList() {
    if (!threads.length) {
      listEl.innerHTML = '<p class="muted" style="padding:0.4rem;">No active chat threads.</p>';
      return;
    }
    listEl.innerHTML = threads.map((t) => `
      <button type="button" data-thread-id="${esc(t.userId)}"
        style="text-align:left;padding:0.5rem 0.6rem;border:1px solid ${String(t.userId) === String(selectedUserId) ? '#2563eb' : '#e5e7eb'};
          border-radius:8px;background:${String(t.userId) === String(selectedUserId) ? '#eff6ff' : '#fff'};cursor:pointer;">
        <div style="font-weight:600;font-size:0.85rem;color:#111827;">${esc(t.userName)}</div>
        <div style="font-size:0.75rem;color:#6b7280;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:220px;">${esc(t.lastMessage)}</div>
        <div style="font-size:0.7rem;color:#9ca3af;">${esc(fmtDate(t.updatedAt))}</div>
      </button>
    `).join('');
    listEl.querySelectorAll('button[data-thread-id]').forEach((btn) => {
      btn.addEventListener('click', () => {
        selectedUserId = btn.getAttribute('data-thread-id');
        showError('');
        renderThreadList();
        renderConversation();
      });
    });
  }

  function renderConversation() {
    const thread = threads.find((t) => String(t.userId) === String(selectedUserId));
    if (!thread) {
      peerLabelEl.textContent = 'Select a user thread';
      messagesEl.innerHTML = '';
      inputEl.disabled = true;
      sendBtn.disabled = true;
      return;
    }
    peerLabelEl.textContent = `${thread.userName} · ${thread.userEmail}`;
    messagesEl.innerHTML = renderMessageBubbles(thread.messages);
    messagesEl.scrollTop = messagesEl.scrollHeight;
    inputEl.disabled = false;
    sendBtn.disabled = false;
    inputEl.focus();
  }

  async function loadThreads() {
    try {
      const body = await apiGet('/admin/chat/threads');
      threads = body.threads || [];
      renderThreadList();
      renderConversation();
    } catch (err) {
      showError(err?.message || 'Failed to load chat threads.');
    }
  }

  async function sendReply() {
    const text = (inputEl.value || '').trim();
    if (!text || !selectedUserId) return;
    showError('');
    try {
      await apiPost(`/admin/chat/threads/${encodeURIComponent(selectedUserId)}/reply`, { text });
      inputEl.value = '';
      await loadThreads();
    } catch (err) {
      showError(err?.message || 'Failed to send reply.');
    }
  }

  sendBtn.addEventListener('click', sendReply);
  inputEl.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') {
      e.preventDefault();
      sendReply();
    }
  });

  await loadThreads();

  // 5s auto-refresh; stop when this view is replaced by another page.
  pollTimer = setInterval(() => {
    if (!document.body.contains(container)) {
      stopPolling();
      return;
    }
    const draft = inputEl.value;
    loadThreads().then(() => {
      inputEl.value = draft;
    });
  }, POLL_MS);
}