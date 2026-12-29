import { apiGet, apiPost, esc } from './api.js';
import { renderLogin, renderRegister } from './pages/auth.js';
import { renderEvents, renderAdminEventCreate, renderAdminSessionCreate } from './pages/events.js';
import { renderSessionDetail } from './pages/session_detail.js';
import { renderMySignups, renderJudgeSchedule } from './pages/mine_judge_results.js';
import { renderAdminStates, renderAdminUsers, renderAdminSystem, renderAdminOrganizations } from './pages/admin.js';
import { renderAdminUserDetail } from './pages/admin_user_detail.js';
import { renderAdminEmailTemplates, renderAdminDocuments } from './pages/admin_email_docs.js';

let currentUser = null;
let pendingJudgeOpts = null;

async function boot() {
  try {
    currentUser = await apiGet('/auth/me');
  } catch (_) {
    currentUser = null;
  }
  render();
}

function navigate(path) {
  const clean = String(path || 'events').replace(/^#?\/?/, '');
  const target = '#/' + clean;
  if (window.location.hash === target) {
    render();
  } else {
    window.location.hash = target;
  }
}

function onAuth(user) {
  currentUser = user;
  navigate('events');
}

function onJudgeAuth(user, { rerender = true, ...opts } = {}) {
  currentUser = user;
  if (Object.keys(opts).length) pendingJudgeOpts = opts;
  if (rerender) render();
}

function render() {
  const path = (window.location.hash || '').replace(/^#\/?/, '');
  const app = document.getElementById('app');
  app.innerHTML = '';

  if (!currentUser && path !== 'login' && path !== 'register' && path !== 'judge' && !path.startsWith('judge/org/')) {
    navigate('login');
    return;
  }

  if (currentUser && (!path || path === 'login' || path === 'register')) {
    navigate('events');
    return;
  }

  const utilityBar = document.createElement('div');
  utilityBar.className = 'utility-bar';

  const navbar = document.createElement('nav');
  navbar.className = 'navbar';

  if (currentUser) {
    navbar.innerHTML = `
      <span class="brand"><img class="brand-logo" src="/img/TSA_logo.png" alt="Technology Student Association" /></span>
      <span style="flex:1;display:flex;justify-content:center;gap:1.5rem;">
        <a href="#/events">Events</a>
        <a href="#/mine">My signups</a>
        <a href="#/judge">Judge Schedule</a>
      </span>
      <span class="user-info">${esc(currentUser.name)} · ${esc(currentUser.role)} (${esc(currentUser.isSuperAdmin ? 'Global' : currentUser.stateName)})</span>
      <button class="logout-btn">Log out</button>
    `;

    const logoutBtn = navbar.querySelector('.logout-btn');
    logoutBtn.addEventListener('click', async () => {
      try {
        await apiPost('/auth/logout');
        currentUser = null;
        navigate('login');
      } catch (_) {
        // Handle error
      }
    });
  } else {
    navbar.innerHTML = `
      <span class="brand"><img class="brand-logo" src="/img/TSA_logo.png" alt="Technology Student Association" /></span>
      <a href="#/judge">Judge Schedule</a>
      <a class="user-info" href="#/login">Log in</a>
      <a href="#/register">Register</a>
    `;
  }

  utilityBar.appendChild(navbar);
  app.appendChild(utilityBar);

  const mainView = document.createElement('main');
  mainView.className = 'container';
  mainView.id = 'main-view';
  if (currentUser && currentUser.role === 'ADMIN') {
    mainView.style.marginLeft = '200px';
  }
  app.appendChild(mainView);

  if (currentUser && currentUser.role === 'ADMIN') {
    const sidebar = document.createElement('aside');
    sidebar.className = 'admin-sidebar';
    sidebar.style.cssText = 'position:fixed;top:3.5rem;left:0;bottom:2.75rem;width:190px;background:#f9fafb;z-index:90;padding:1rem;border-right:1px solid #e5e7eb;display:flex;flex-direction:column;gap:0.6rem;font-size:0.9rem;overflow-y:auto;';
    sidebar.innerHTML = `
      <strong>Admin</strong>
      <a href="#/admin/event-new">New Event</a>
      <a href="#/admin/session-new">New Session</a>
      <a href="#/admin/users">Users</a>
      <a href="#/admin/orgs">Organizations</a>
      <a href="#/admin/email">Email</a>
      <a href="#/admin/documents">Documents</a>
      ${currentUser.isSuperAdmin ? '<a href="#/admin/states">States</a><a href="#/admin/system">System</a>' : ''}
    `;
    app.appendChild(sidebar);
  }

  const footer = document.createElement('footer');
  footer.className = 'site-footer';
  footer.style.cssText = 'position:fixed;bottom:0;left:0;right:0;background:#fff;z-index:100;padding:0.65rem 1.5rem;border-top:1px solid #e5e7eb;text-align:center;font-size:0.85rem;color:#6b7280;';
  footer.textContent = 'Technology Student Association · Conference Platform';
  app.appendChild(footer);

  const footer = document.createElement('footer');
  footer.className = 'footer';
  footer.innerHTML = `
    <div class="container">
      <span class="brand"><img class="brand-logo" src="/img/TSA_logo.png" alt="Technology Student Association" /> Technology Student Association</span>
      <span class="muted">TSA Competition &amp; Interview Platform</span>
    </div>
  `;
  app.appendChild(footer);

  const run = (fn) => Promise.resolve().then(fn).catch((err) => {
    mainView.innerHTML = `<div class="alert alert-error">${esc(err && err.message ? err.message : 'Failed to load page')}</div>`;
  });

  switch (path) {
    case 'login':
      run(() => renderLogin(mainView, { onAuth, navigate }));
      break;
    case 'register':
      run(() => renderRegister(mainView, { onAuth, navigate }));
      break;
    case 'events':
      run(() => renderEvents(mainView, { user: currentUser, navigate }));
      break;
    case 'mine':
      run(() => renderMySignups(mainView, { user: currentUser }));
      break;
    case 'judge': {
      const opts = pendingJudgeOpts || {};
      pendingJudgeOpts = null;
      run(() => renderJudgeSchedule(mainView, { user: currentUser, onAuth: onJudgeAuth, ...opts }));
      break;
    }
    default:
      if (path.startsWith('sessions/')) {
        const sessionId = path.split('/')[1];
        run(() => renderSessionDetail(mainView, { id: sessionId, user: currentUser, navigate }));
      } else if (path.startsWith('admin/event-new')) {
        run(() => renderAdminEventCreate(mainView, { user: currentUser, navigate }));
      } else if (path.startsWith('admin/session-new')) {
        run(() => renderAdminSessionCreate(mainView, { user: currentUser, navigate }));
      } else if (path.startsWith('admin/users/')) {
        const userId = path.slice('admin/users/'.length);
        run(() => renderAdminUserDetail(mainView, { id: userId, user: currentUser, navigate }));
      } else if (path.startsWith('admin/users')) {
        run(() => renderAdminUsers(mainView, { user: currentUser }));
      } else if (path.startsWith('admin/states')) {
        run(() => renderAdminStates(mainView, { user: currentUser }));
      } else if (path.startsWith('admin/system')) {
        run(() => renderAdminSystem(mainView, { user: currentUser }));
      } else if (path.startsWith('judge/org/')) {
        const orgToken = decodeURIComponent(path.slice('judge/org/'.length));
        const opts = pendingJudgeOpts || {};
        pendingJudgeOpts = null;
        run(() => renderJudgeSchedule(mainView, { user: currentUser, onAuth: onJudgeAuth, orgToken, ...opts }));
      } else if (path === 'admin/orgs') {
        run(() => renderAdminOrganizations(mainView, { user: currentUser }));
      } else if (path === 'admin/email') {
        run(() => renderAdminEmailTemplates(mainView, { user: currentUser }));
      } else if (path === 'admin/documents' || path.startsWith('admin/documents/')) {
        const evId = path.startsWith('admin/documents/') ? path.slice('admin/documents/'.length) : '';
        run(() => renderAdminDocuments(mainView, { user: currentUser, initialEventId: evId }));
      } else {
        navigate(currentUser ? 'events' : 'login');
      }
      break;
  }
}

window.addEventListener('hashchange', render);
boot();
