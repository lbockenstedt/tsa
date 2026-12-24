import { esc } from './api.js';

let _activeToastTimer = null;

/**
 * Show a bottom-right toast with a right-pinned Undo button for auto-saved or inline changes.
 */
export function showUndoToast({ message, onUndo, durationMs = 12000 }) {
  const existing = document.getElementById('tsa-undo-toast');
  if (existing) existing.remove();
  if (_activeToastTimer) {
    clearTimeout(_activeToastTimer);
    _activeToastTimer = null;
  }

  const toast = document.createElement('div');
  toast.id = 'tsa-undo-toast';
  toast.className = 'tsa-undo-toast';
  toast.setAttribute('role', 'status');
  toast.setAttribute('aria-live', 'polite');

  const msgSpan = document.createElement('span');
  msgSpan.className = 'tsa-undo-toast-msg';
  msgSpan.textContent = String(message || 'Saved.');
  toast.appendChild(msgSpan);

  const actions = document.createElement('div');
  actions.className = 'actions-right';

  if (typeof onUndo === 'function') {
    const undoBtn = document.createElement('button');
    undoBtn.type = 'button';
    undoBtn.className = 'btn-small secondary';
    undoBtn.textContent = 'Undo';
    undoBtn.addEventListener('click', async () => {
      if (_activeToastTimer) {
        clearTimeout(_activeToastTimer);
        _activeToastTimer = null;
      }
      undoBtn.disabled = true;
      undoBtn.textContent = 'Undoing…';
      try {
        await onUndo();
        msgSpan.textContent = 'Changes undone.';
        undoBtn.remove();
        _activeToastTimer = setTimeout(() => toast.remove(), 2200);
      } catch (err) {
        msgSpan.innerHTML = `<span class="error">${esc(err?.message || 'Undo failed')}</span>`;
        undoBtn.disabled = false;
        undoBtn.textContent = 'Undo';
      }
    });
    actions.appendChild(undoBtn);
  }

  const closeBtn = document.createElement('button');
  closeBtn.type = 'button';
  closeBtn.className = 'btn-small tsa-toast-close';
  closeBtn.setAttribute('aria-label', 'Dismiss');
  closeBtn.innerHTML = '&times;';
  closeBtn.addEventListener('click', () => dismiss());
  actions.appendChild(closeBtn);

  toast.appendChild(actions);
  document.body.appendChild(toast);

  function dismiss() {
    if (_activeToastTimer) {
      clearTimeout(_activeToastTimer);
      _activeToastTimer = null;
    }
    toast.remove();
  }

  if (durationMs > 0) {
    _activeToastTimer = setTimeout(dismiss, durationMs);
  }

  return { dismiss };
}

/**
 * Attach a click-outside handler that auto-saves when dirty & valid, or closes quietly when clean.
 */
export function attachClickOutsideAutosave(el, { isDirty, isValid, onSave, onClose, ignoreSelector = '' }) {
  if (!el) return () => {};
  let saving = false;
  let cleaned = false;

  const onMouseDown = async (e) => {
    if (cleaned || !el.isConnected) {
      cleanup();
      return;
    }
    if (el.offsetParent === null) return;
    const target = e.target;
    if (!target || el.contains(target)) return;
    if (target.closest?.('#tsa-undo-toast')) return;
    if (ignoreSelector && target.closest?.(ignoreSelector)) return;
    if (saving) return;

    const dirty = typeof isDirty === 'function' ? Boolean(isDirty()) : false;
    const valid = typeof isValid === 'function' ? Boolean(isValid()) : true;

    if (dirty && valid && typeof onSave === 'function') {
      saving = true;
      try {
        await onSave();
        cleanup();
      } finally {
        saving = false;
      }
    } else if (!dirty && typeof onClose === 'function') {
      cleanup();
      onClose();
    }
  };

  const timerId = setTimeout(() => {
    if (!cleaned) {
      document.addEventListener('mousedown', onMouseDown, true);
    }
  }, 0);

  function cleanup() {
    if (cleaned) return;
    cleaned = true;
    clearTimeout(timerId);
    document.removeEventListener('mousedown', onMouseDown, true);
  }

  return cleanup;
}
