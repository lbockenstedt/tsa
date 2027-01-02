import { apiGet, apiPost, esc, fmtDate } from './api.js';
import { renderLogin, renderRegister } from './pages/auth.js';
import { renderEvents, renderAdminEventCreate, renderAdminSessionCreate } from './pages/conferences.js';
import { renderSessionDetail } from './pages/event_detail.js';
import { renderMySignups, renderJudgeSchedule } from './pages/mine_judge_results.js';
import { renderAdminStates, renderAdminUsers, renderAdminSystem, renderAdminOrganizations, renderAdminOrganizationEdit } from './pages/admin.js';
import { renderAdminUserDetail } from './pages/admin_user_detail.js';
import { renderAdminEmailTemplates, renderAdminDocuments } from './pages/admin_email_docs.js';
import { renderAdminChat } from './pages/admin_chat.js';
import { renderMembership, renderRegistrations } from './pages/membership.js';
import { renderRubricScore } from './pages/rubric_score.js';
import { renderPortal } from './pages/portal.js';
import { initChatWidget, destroyChatWidget } from './chat_widget.js';

let currentUser = null;
let pendingJudgeOpts = null;
let moduleFlags = { membership: false, registration: false, cms: false, rubricScore: false, examCenter: false };
let publicLinks = { judgeProUrl: '' };

async function boot() {
  try {
    moduleFlags = { ...moduleFlags, ...(await apiGet('/modules/status')) };
  } catch (_) {
    // Keep the all-off defaults when the status endpoint is unavailable.
  }
  try {
    publicLinks = { ...publicLinks, ...(await apiGet('/public/links')) };
  } catch (_) {
    // Keep the empty links when the endpoint is unavailable.
  }
  try {
    currentUser = await apiGet('/auth/me');
  } catch (_) {
    currentUser = null;
  }
  render();
  initChatWidget(currentUser);
}

function navigate(path) {
  const clean = String(path || 'conferences').replace(/^#?\/?/, '');
  const target = '#/' + clean;
  if (window.location.hash === target) {
    render();
  } else {
    window.location.hash = target;
  }
}

function onAuth(user) {
  currentUser = user;
  navigate('conferences');
  initChatWidget(user);
}

function onJudgeAuth(user, { rerender = true, ...opts } = {}) {
  currentUser = user;
  if (Object.keys(opts).length) pendingJudgeOpts = opts;
  if (rerender) render();
  initChatWidget(user);
}

function render() {
  const path = (window.location.hash || '').replace(/^#\/?/, '');
  const app = document.getElementById('app');
  app.innerHTML = '';

  if (!currentUser && path !== 'login' && path !== 'register' && path !== 'judge' && path !== 'portal' && !path.startsWith('judge/org/')) {
    navigate('judge');
    return;
  }

  if (currentUser && (!path || path === 'login' || path === 'register')) {
    navigate('conferences');
    return;
  }

  const utilityBar = document.createElement('div');
  utilityBar.className = 'utility-bar';
  utilityBar.style.cssText = 'position:fixed;top:0;left:0;right:0;z-index:100;background:#fff;border-bottom:1px solid #e5e7eb;';

  const navbar = document.createElement('nav');
  navbar.className = 'navbar';
  navbar.style.cssText = 'max-width:none;width:100%;padding-left:1rem;padding-right:1rem;box-sizing:border-box;';

  if (currentUser) {
    navbar.innerHTML = `
      <span style="flex:1;display:flex;justify-content:center;gap:1.5rem;">
        <a href="#/judge">Search Conferences</a>
        <a href="#/mine">My Current Signups</a>
        ${publicLinks.judgeProUrl ? `<a href="${esc(publicLinks.judgeProUrl)}" target="_blank" rel="noopener noreferrer">JudgePro</a>` : ''}
        ${moduleFlags.membership ? '<a href="#/membership">Chapters / Membership</a>' : ''}
        ${moduleFlags.registration ? '<a href="#/registrations">Registrations</a>' : ''}
        ${moduleFlags.rubricScore ? '<a href="#/rubric-score">Digital Scoring</a>' : ''}
      </span>
      <span class="user-info">${esc(currentUser.name)} · ${esc(currentUser.role)} (${esc(currentUser.isSuperAdmin ? 'Global' : currentUser.stateName)})</span>
      <button class="logout-btn">Log out</button>
    `;

    const logoutBtn = navbar.querySelector('.logout-btn');
    logoutBtn.addEventListener('click', async () => {
      try {
        await apiPost('/auth/logout');
        currentUser = null;
        destroyChatWidget();
        navigate('login');
      } catch (_) {
        // Handle error
      }
    });
  } else {
    navbar.innerHTML = `
      <a href="#/judge">Home</a>
      <a class="user-info" href="#/login">Log in</a>
      <a href="#/register">Register</a>
    `;
  }

  utilityBar.appendChild(navbar);
  app.appendChild(utilityBar);

  const mainView = document.createElement('main');
  mainView.className = 'container';
  mainView.id = 'main-view';
  mainView.style.paddingTop = '4.5rem';
  mainView.style.paddingBottom = '5.5rem';
  mainView.style.maxWidth = currentUser ? 'none' : '960px';
  mainView.style.width = '100%';
  mainView.style.margin = currentUser ? '0' : '0 auto';
  mainView.style.boxSizing = 'border-box';
  mainView.style.paddingLeft = currentUser ? '210px' : '1.5rem';
  mainView.style.paddingRight = (currentUser && currentUser.role !== 'ADMIN') ? '240px' : '1.5rem';
  app.appendChild(mainView);

  if (currentUser && currentUser.role === 'ADMIN') {
    const sidebar = document.createElement('aside');
    sidebar.className = 'admin-sidebar';
    sidebar.style.cssText = 'position:fixed;top:3.5rem;left:0;bottom:2.75rem;width:190px;background:#f9fafb;z-index:90;padding:1rem;border-right:1px solid #e5e7eb;display:flex;flex-direction:column;gap:0.6rem;font-size:0.9rem;overflow-y:auto;';
    sidebar.innerHTML = `
      <strong>Admin</strong>
      <a href="#/conferences">Conferences &amp; Events</a>
      <a href="#/admin/users">Users</a>
      <a href="#/admin/conference-new">New Conference</a>
      <a href="#/admin/event-new">New Event</a>
      <a href="#/admin/orgs">Organizations</a>
      <a href="#/admin/documents">Documents</a>
      <a href="#/admin/email">Email</a>
      ${moduleFlags.membership ? '<a href="#/membership">Chapters / Membership</a>' : ''}
      ${moduleFlags.registration ? '<a href="#/registrations">Registrations</a>' : ''}
      ${moduleFlags.rubricScore ? '<a href="#/rubric-score">Digital Scoring</a>' : ''}
      ${currentUser.isSuperAdmin ? '<a href="#/admin/chat">Live Chat</a><a href="#/admin/system">System</a><a href="#/admin/states">States</a>' : ''}
    `;
    app.appendChild(sidebar);
  } else if (currentUser) {
    const docsSidebar = document.createElement('aside');
    docsSidebar.className = 'admin-sidebar';
    docsSidebar.id = 'docs-sidebar';
    docsSidebar.style.cssText = 'position:fixed;top:3.5rem;left:0;bottom:2.75rem;width:190px;background:#f9fafb;z-index:90;padding:1rem;border-right:1px solid #e5e7eb;display:flex;flex-direction:column;gap:0.6rem;font-size:0.9rem;overflow-y:auto;';
    docsSidebar.innerHTML = '<strong>Documents</strong><span class="muted" style="font-size:0.8rem;">Loading…</span>';
    app.appendChild(docsSidebar);

    const loadDocsSidebar = async () => {
      try {
        const reqs = [
          apiGet(currentUser ? '/documents' : '/documents/public').catch(() => ({ documents: [] })),
          apiGet('/conferences').catch(() => []),
          apiGet('/events/public?onlyOpenJudgeSlots=false').catch(() => []),
        ];
        if (currentUser) {
          reqs.push(apiGet('/documents').catch(() => ({ documents: [] })));
          reqs.push(apiGet('/documents/my').catch(() => ({ documents: [] })));
        }
        const [pubRes, conferencesList, eventsList, ...authedResults] = await Promise.all(reqs);
        const conferencesById = new Map((Array.isArray(conferencesList) ? conferencesList : []).map(e => [Number(e.id), e.name]));
        const eventsById = new Map((Array.isArray(eventsList) ? eventsList : []).map(s => [Number(s.id), s.name]));
        const byId = new Map();
        for (const res of [pubRes, ...authedResults]) {
          for (const d of (res?.documents || [])) {
            if (d && d.id != null) byId.set(d.id, d);
          }
        }
        const allDocs = [...byId.values()];
        if (!allDocs.length) {
          docsSidebar.innerHTML = '<strong>Documents</strong><span class="muted" style="font-size:0.8rem;">No documents available.</span>';
          return;
        }
        const conferenceWideGrouped = new Map();
        const eventGrouped = new Map();
        for (const d of allDocs) {
          if (d.eventId) {
            const groupName = d.eventName || eventsById.get(Number(d.eventId)) || `Event #${d.eventId}`;
            if (!eventGrouped.has(groupName)) eventGrouped.set(groupName, []);
            eventGrouped.get(groupName).push(d);
          } else {
            const groupName = d.conferenceName || conferencesById.get(Number(d.conferenceId || 0)) || 'General';
            if (!conferenceWideGrouped.has(groupName)) conferenceWideGrouped.set(groupName, []);
            conferenceWideGrouped.get(groupName).push(d);
          }
        }
        const renderGroups = (map) => {
          let out = '';
          for (const [label, list] of [...map.entries()].sort((a, b) => a[0].localeCompare(b[0]))) {
            if (!list.length) continue;
            out += `<details style="margin-top:0.35rem;"><summary style="cursor:pointer;font-size:0.75rem;font-weight:700;text-transform:uppercase;color:#6b7280;">${esc(label)} (${list.length})</summary><div style="display:flex;flex-direction:column;gap:0.45rem;margin-top:0.35rem;">`;
            for (const d of list) {
              const href = d.kind === 'URL' && d.url ? d.url : (d.downloadPath || `/api/documents/${d.id}/download`);
              out += `<a href="${esc(href)}" target="_blank" rel="noopener noreferrer" style="font-size:0.85rem;line-height:1.25;">${esc(d.title || d.fileName || 'Document')}</a>`;
            }
            out += '</div></details>';
          }
          return out;
        };
        let html = '<strong>Documents</strong>' + renderGroups(conferenceWideGrouped);
        if (eventGrouped.size) {
          html += '<hr style="border:none;border-top:1px solid #e5e7eb;margin:0.35rem 0;"><strong style="font-size:0.8rem;color:#374151;">Conferences</strong>' + renderGroups(eventGrouped);
        }
        docsSidebar.innerHTML = html;
      } catch {
        docsSidebar.innerHTML = '<strong>Documents</strong><span class="muted" style="font-size:0.8rem;">Unable to load documents.</span>';
      }
    };
    loadDocsSidebar();
    window.refreshDocsSidebar = loadDocsSidebar;
  }

  if (currentUser && currentUser.role !== 'ADMIN') {
    const signupsSidebar = document.createElement('aside');
    signupsSidebar.className = 'admin-sidebar';
    signupsSidebar.id = 'signups-sidebar';
    signupsSidebar.style.cssText = 'position:fixed;top:3.5rem;right:0;bottom:2.75rem;width:220px;background:#f9fafb;z-index:90;padding:1rem;border-left:1px solid #e5e7eb;display:flex;flex-direction:column;gap:0.6rem;font-size:0.9rem;overflow-y:auto;';
    signupsSidebar.innerHTML = '<strong>My Current Signups</strong><span class="muted" style="font-size:0.8rem;">Loading…</span>';
    app.appendChild(signupsSidebar);

    const loadSignupsSidebar = async () => {
      try {
        const signups = await apiGet('/events/me/signups').catch(() => []);
        const active = (Array.isArray(signups) ? signups : []).filter(
          s => !['CANCELLED', 'WITHDRAWN'].includes(String(s.status || '').toUpperCase())
        );
        if (!active.length) {
          signupsSidebar.innerHTML = '<strong>My Current Signups</strong><span class="muted" style="font-size:0.8rem;">No signups yet.</span>';
          return;
        }
        let html = '<strong>My Current Signups</strong>';
        for (const s of active) {
          const label = s.event?.name || s.conferenceName || `Event #${s.eventId}`;
          const timeText = s.timeSlot?.startsAt
            ? `${fmtDate(s.timeSlot.startsAt)}${s.timeSlot.endsAt ? ' – ' + fmtDate(s.timeSlot.endsAt) : ''}`
            : '';
          html += `<a href="#/events/${encodeURIComponent(s.eventId)}" style="font-size:0.85rem;line-height:1.25;">${esc(label)}${timeText ? `<div class="muted" style="font-size:0.72rem;">${esc(timeText)}</div>` : ''}</a>`;
        }
        signupsSidebar.innerHTML = html;
      } catch {
        signupsSidebar.innerHTML = '<strong>My Current Signups</strong><span class="muted" style="font-size:0.8rem;">Unable to load signups.</span>';
      }
    };
    loadSignupsSidebar();
    window.refreshSignupsSidebar = loadSignupsSidebar;
  }
  window.refreshSidebars = () => Promise.all([
    window.refreshDocsSidebar?.(),
    window.refreshSignupsSidebar?.(),
  ]);

  const footer = document.createElement('footer');
  footer.className = 'footer';
  footer.style.cssText = 'position:fixed;bottom:0;left:0;right:0;width:100%;box-sizing:border-box;z-index:100;margin:0;';
  footer.innerHTML = `
    <div class="container" style="max-width:none;width:100%;padding-left:1rem;padding-right:1rem;box-sizing:border-box;">
      <span class="brand"><img class="brand-logo" src="/img/TSA_logo.png" alt="Technology Student Association" /> Technology Student Association</span>
      <span class="muted">TSA Competition &amp; Interview Platform</span>
    </div>
  `;
  app.appendChild(footer);

  if (currentUser && currentUser.role === 'ADMIN') {
    apiGet('/admin/tls').then((tls) => {
      if (!tls) return;
      const alerts = [];
      if (tls.certExpiresAt) {
        const expMs = Date.parse(tls.certExpiresAt);
        if (!Number.isNaN(expMs)) {
          const daysLeft = Math.ceil((expMs - Date.now()) / 86400000);
          if (daysLeft <= 7) {
            alerts.push(daysLeft <= 0 ? '⚠️ TLS cert expired' : `⚠️ TLS cert expires in ${daysLeft}d`);
          }
        }
      }
      if (tls.lastMessage && /fail|error/i.test(tls.lastMessage)) {
        alerts.push('⚠️ TLS auto-renew failed');
      }
      if (alerts.length) {
        const warn = document.createElement('span');
        warn.style.cssText = 'margin-left:1rem;padding:0.2rem 0.6rem;background:#dc2626;color:#fff;border-radius:4px;font-weight:600;font-size:0.8rem;';
        warn.textContent = alerts.join(' · ');
        footer.appendChild(warn);
      }
    }).catch(() => {});
  }

  const run = (fn) => {
    if (currentUser && currentUser.mustChangePassword) {
      mainView.innerHTML = `
        <div class="card" style="max-width:460px;margin:2rem auto;">
          <h2>Password Change Required</h2>
          <p class="subtle">You signed in with a temporary password. Please set a new password to continue.</p>
          <form id="force-change-pw-form">
            <div class="form-group">
              <label for="fc-cur-pw">Current (Temporary) Password</label>
              <input type="password" id="fc-cur-pw" required>
            </div>
            <div class="form-group">
              <label for="fc-new-pw">New Password (min 8 characters)</label>
              <input type="password" id="fc-new-pw" required minlength="8">
            </div>
            <div id="fc-msg" class="error" style="display:none;"></div>
            <button type="submit" class="btn-primary">Update Password</button>
          </form>
        </div>
      `;
      mainView.querySelector('#force-change-pw-form')?.addEventListener('submit', async (e) => {
        e.preventDefault();
        const msg = mainView.querySelector('#fc-msg');
        try {
          await apiPost('/auth/change-password', {
            currentPassword: mainView.querySelector('#fc-cur-pw').value,
            newPassword: mainView.querySelector('#fc-new-pw').value,
          });
          currentUser.mustChangePassword = false;
          render();
        } catch (err) {
          msg.style.display = 'block';
          msg.textContent = err.message || 'Failed to update password.';
        }
      });
      return Promise.resolve();
    }
    return Promise.resolve().then(fn).catch((err) => {
      mainView.innerHTML = `<div class="alert alert-error">${esc(err && err.message ? err.message : 'Failed to load page')}</div>`;
    });
  };

  switch (path) {
    case 'login':
      run(() => renderLogin(mainView, { onAuth, navigate }));
      break;
    case 'register':
      run(() => renderRegister(mainView, { onAuth, navigate }));
      break;
    case 'conferences':
      run(() => renderEvents(mainView, { user: currentUser, navigate }));
      break;
    case 'mine':
      run(() => renderMySignups(mainView, { user: currentUser }));
      break;
    case 'membership':
      run(() => renderMembership(mainView, { user: currentUser }));
      break;
    case 'registrations':
      run(() => renderRegistrations(mainView, { user: currentUser }));
      break;
    case 'rubric-score':
      run(() => renderRubricScore(mainView, { user: currentUser }));
      break;
    case 'portal':
      run(() => renderPortal(mainView, { user: currentUser, navigate, tab: path === 'portal/docs' ? 'docs' : 'conferences' }));
      break;
    case 'judge': {
      const opts = pendingJudgeOpts || {};
      pendingJudgeOpts = null;
      run(() => renderJudgeSchedule(mainView, { user: currentUser, onAuth: onJudgeAuth, ...opts }));
      break;
    }
    default:
      if (path.startsWith('events/')) {
        const eventId = path.split('/')[1];
        run(() => renderSessionDetail(mainView, { id: eventId, user: currentUser, navigate }));
      } else if (path.startsWith('admin/conference-new')) {
        run(() => renderAdminEventCreate(mainView, { user: currentUser, navigate }));
      } else if (path.startsWith('admin/event-new')) {
        run(() => renderAdminSessionCreate(mainView, { user: currentUser, navigate }));
      } else if (path.startsWith('admin/users/')) {
        const userId = path.slice('admin/users/'.length);
        run(() => renderAdminUserDetail(mainView, { id: userId, user: currentUser, navigate }));
      } else if (path.startsWith('admin/users')) {
        run(() => renderAdminUsers(mainView, { user: currentUser }));
      } else if (path.startsWith('admin/chat')) {
        run(() => renderAdminChat(mainView, { user: currentUser }));
      } else if (path.startsWith('admin/states')) {
        run(() => renderAdminStates(mainView, { user: currentUser }));
      } else if (path.startsWith('admin/system')) {
        run(() => renderAdminSystem(mainView, { user: currentUser }));
      } else if (path.startsWith('judge/org/')) {
        const orgToken = decodeURIComponent(path.slice('judge/org/'.length));
        const opts = pendingJudgeOpts || {};
        pendingJudgeOpts = null;
        run(() => renderJudgeSchedule(mainView, { user: currentUser, onAuth: onJudgeAuth, orgToken, ...opts }));
      } else if (path === 'admin/orgs' || path === 'admin/organizations' || path.startsWith('admin/orgs/') || path.startsWith('admin/organizations/')) {
        const sub = path.replace(/^admin\/(orgs|organizations)\/?/, '');
        if (sub === 'new') {
          run(() => renderAdminOrganizationEdit(mainView, { user: currentUser, orgId: null, navigate }));
        } else if (sub) {
          run(() => renderAdminOrganizationEdit(mainView, { user: currentUser, orgId: Number(sub), navigate }));
        } else {
          run(() => renderAdminOrganizations(mainView, { user: currentUser }));
        }
      } else if (path === 'admin/email') {
        run(() => renderAdminEmailTemplates(mainView, { user: currentUser }));
      } else if (path === 'admin/documents' || path.startsWith('admin/documents/')) {
        const evId = path.startsWith('admin/documents/') ? path.slice('admin/documents/'.length) : '';
        run(() => renderAdminDocuments(mainView, { user: currentUser, initialEventId: evId }));
      } else {
        navigate(currentUser ? 'conferences' : 'judge');
      }
      break;
  }
}

window.addEventListener('hashchange', render);
boot();
