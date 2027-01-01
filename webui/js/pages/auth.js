import { apiGet, apiPost, esc } from '../api.js';

export function renderLogin(container, { onAuth, navigate }) {
  container.innerHTML = `
    <div class="auth-card" style="margin-bottom:0.75rem;">
      <button type="button" onclick="location.hash='#/judge'" style="width:100%;padding:0.85rem 1rem;font-size:1.05rem;font-weight:600;">Browse Event Schedule (No Login Required)</button>
    </div>
    <div class="card auth-card">
      <h2>Log in</h2>
      <form id="loginForm">
        <div class="form-group">
          <label for="email">Email</label>
          <input type="email" id="email" name="email" required>
        </div>
        <div class="form-group">
          <label for="password">Password</label>
          <input type="password" id="password" name="password" required>
        </div>
        <div id="error" class="error" style="display:none;"></div>
        <div class="actions-right">
          <button type="submit">Log in</button>
        </div>
        <p class="subtle">Don't have an account? <a href="#/register">Create an account</a></p>
        <div id="entra-sso-slot" style="margin-top:0.75rem;display:flex;justify-content:flex-start;"></div>
      </form>
    </div>
  `;

  // Show the Microsoft SSO button when Entra ID login is enabled.
  apiGet('/auth/entra/status')
    .then(status => {
      if (!status || !status.enabled) return;
      const slot = document.getElementById('entra-sso-slot');
      if (!slot) return;
      slot.innerHTML = `
        <a class="btn" href="/api/auth/entra/login" style="display:inline-flex;align-items:center;gap:0.45rem;background:#fff;color:#5e5e5e;border:1px solid #8c8c8c;font-weight:600;font-size:0.85rem;padding:0.4rem 0.75rem;">
          <svg xmlns="http://www.w3.org/2000/svg" width="15" height="15" viewBox="0 0 21 21" aria-hidden="true"><rect x="1" y="1" width="9" height="9" fill="#f25022"/><rect x="11" y="1" width="9" height="9" fill="#7fba00"/><rect x="1" y="11" width="9" height="9" fill="#00a4ef"/><rect x="11" y="11" width="9" height="9" fill="#ffb900"/></svg>
          Admin: Sign in with Microsoft
        </a>
      `;
    })
    .catch(() => { /* SSO unavailable — silently keep the password form */ });

  const form = document.getElementById('loginForm');
  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    const email = form.email.value;
    const password = form.password.value;

    try {
      const user = await apiPost('/auth/login', { email, password });
      onAuth(user);
      navigate('/events');
    } catch (error) {
      const errorDiv = document.getElementById('error');
      errorDiv.textContent = error.message || 'Request failed';
      errorDiv.style.display = 'block';
    }
  });
}

export function renderRegister(container, { onAuth, navigate }) {
  container.innerHTML = `
    <div class="card auth-card">
      <h2>Sign Up</h2>
      <p class="subtle" style="margin-top:-0.25rem;margin-bottom:0.75rem;"><span style="color:var(--danger,#c62828);">*</span> Required field</p>
      <form id="registerForm" novalidate>
        <div class="form-grid">
          <div class="form-group">
            <label for="firstName" style="display:inline-block;white-space:nowrap;">First Name <span style="color:var(--danger,#c62828);">*</span></label>
            <input type="text" id="firstName" name="firstName" required>
          </div>
          <div class="form-group">
            <label for="lastName" style="display:inline-block;white-space:nowrap;">Last Name <span style="color:var(--danger,#c62828);">*</span></label>
            <input type="text" id="lastName" name="lastName" required>
          </div>
          <div class="form-group span-full">
            <label for="email" style="display:inline-block;white-space:nowrap;">Email <span style="color:var(--danger,#c62828);">*</span></label>
            <input type="email" id="email" name="email" required>
          </div>
          <div class="form-group">
            <label for="password" style="display:inline-block;white-space:nowrap;">Password <span style="color:var(--danger,#c62828);">*</span></label>
            <input type="password" id="password" name="password" minlength="8" required>
          </div>
          <div class="form-group">
            <label for="phone" style="display:inline-block;white-space:nowrap;">Telephone Number <span style="color:var(--danger,#c62828);">*</span></label>
            <input type="tel" id="phone" name="phone" placeholder="555-444-1234" pattern="^\\d{3}-\\d{3}-\\d{4}$" maxlength="12" required>
          </div>
          <div class="form-group span-full">
            <label for="role" style="display:inline-block;white-space:nowrap;">I want to… <span style="color:var(--danger,#c62828);">*</span></label>
            <select id="role" name="role" required>
              <option value="" selected disabled>— Select one —</option>
              <option value="COMPETITOR">Compete (individual or team captain)</option>
              <option value="JUDGE">Volunteer to Judge / Interview (auto-approved)</option>
            </select>
          </div>
          <div class="form-group">
            <label for="chapter">School / Chapter (optional)</label>
            <input type="text" id="chapter" name="chapter">
          </div>
          <div class="form-group">
            <label for="organizationId">Company (optional)</label>
            <select id="organizationId" name="organizationId">
              <option value="">— None —</option>
            </select>
          </div>
          <div class="form-group span-full">
            <label for="heardFrom">Where did you hear about us? (optional)</label>
            <input type="text" id="heardFrom" name="heardFrom" placeholder="e.g. Chapter advisor, colleague, website...">
          </div>
        </div>
        <div id="judgeNote" class="note" style="display: none;">
          <div class="checklist-grid">
          </div>
          <p class="subtle" style="margin:0.25rem 0 0;">Judge accounts are automatically approved. Admins can review the schedule and update approvals if needed.</p>
        </div>
        <div id="error" class="error" style="display:none;"></div>
        <div class="actions-right">
          <button type="submit">Sign Up</button>
        </div>
        <p class="subtle"><a href="#/judge">Browse Judge Schedule without logging in</a></p>
      </form>
    </div>
    <button type="button" id="floatingFinishSignupBtn" style="position:fixed;bottom:16px;left:50%;transform:translateX(-50%);z-index:900;box-shadow:0 4px 14px rgba(0,0,0,0.25);padding:0.75rem 1.5rem;font-weight:700;border-radius:999px;">Finish Sign Up</button>
  `;

  const form = document.getElementById('registerForm');
  const floatingFinishBtn = document.getElementById('floatingFinishSignupBtn');
  if (floatingFinishBtn) {
    floatingFinishBtn.addEventListener('click', () => form.requestSubmit());
  }
  const roleSelect = document.getElementById('role');
  const orgSelect = document.getElementById('organizationId');
  const orgToken = new URLSearchParams((location.hash.split('?')[1] || '')).get('orgToken')
    || new URLSearchParams((location.hash.split('?')[1] || '')).get('org')
    || '';
  apiGet('/auth/organizations').then((orgs) => {
    if (!Array.isArray(orgs) || !orgSelect) return;
    for (const o of orgs) {
      const opt = document.createElement('option');
      opt.value = String(o.id);
      opt.textContent = o.name;
      orgSelect.appendChild(opt);
    }
  }).catch(() => {});
  const judgeNote = document.getElementById('judgeNote');
  const phoneInput = document.getElementById('phone');

  const PHONE_REGEX = /^\d{3}-\d{3}-\d{4}$/;
  phoneInput.addEventListener('input', () => {
    const digits = phoneInput.value.replace(/\D/g, '').slice(0, 10);
    let formatted = digits;
    if (digits.length > 6) formatted = `${digits.slice(0, 3)}-${digits.slice(3, 6)}-${digits.slice(6)}`;
    else if (digits.length > 3) formatted = `${digits.slice(0, 3)}-${digits.slice(3)}`;
    if (phoneInput.value !== formatted) phoneInput.value = formatted;
  });

  const syncPhoneRequired = () => {
    phoneInput.required = roleSelect.value === 'JUDGE';
  };
  roleSelect.addEventListener('change', () => {
    judgeNote.style.display = roleSelect.value === 'JUDGE' ? 'block' : 'none';
    syncPhoneRequired();
  });
  syncPhoneRequired();

  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    const errorDiv = document.getElementById('error');
    errorDiv.style.display = 'none';
    const firstName = form.firstName.value.trim();
    const lastName = form.lastName.value.trim();
    const email = form.email.value.trim();
    const password = form.password.value;
    const chapter = form.chapter.value;
    const role = roleSelect.value;
    const phoneVal = phoneInput.value.trim();

    const missing = [];
    if (!firstName) missing.push('First Name');
    if (!lastName) missing.push('Last Name');
    if (!email) missing.push('Email');
    if (!password) missing.push('Password');
    if (!phoneVal) missing.push('Telephone Number');
    if (!role) missing.push('I want to… (Judge or Compete)');
    if (missing.length) {
      errorDiv.textContent = `Please fill in all required fields: ${missing.join(', ')}.`;
      errorDiv.style.display = 'block';
      return;
    }
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
      errorDiv.textContent = 'Please enter a valid email address.';
      errorDiv.style.display = 'block';
      return;
    }
    if (password.length < 8) {
      errorDiv.textContent = 'Password must be at least 8 characters.';
      errorDiv.style.display = 'block';
      return;
    }

    const name = `${firstName} ${lastName}`.trim();

    if (role === 'JUDGE' || phoneVal !== '') {
      if (!PHONE_REGEX.test(phoneVal)) {
        const errorDiv = document.getElementById('error');
        errorDiv.textContent = 'Please enter a valid telephone number formatted as 555-444-1234.';
        errorDiv.style.display = 'block';
        return;
      }
    }

    const submitBtn = form.querySelector('button[type="submit"]');
    if (submitBtn) { submitBtn.disabled = true; submitBtn.textContent = 'Creating account…'; }
    if (floatingFinishBtn) { floatingFinishBtn.disabled = true; floatingFinishBtn.textContent = 'Creating account…'; }
    try {
      const organizationId = orgSelect && orgSelect.value ? Number(orgSelect.value) : undefined;
      const user = await apiPost('/auth/register', {
        email,
        password,
        name,
        requestJudge: role === 'JUDGE',
        chapter: chapter || undefined,
        phone: phoneVal || undefined,
        heardFrom: (document.getElementById('heardFrom')?.value || '').trim() || undefined,
        organizationId,
        orgToken: orgToken || undefined,
        returningJudge: role === 'JUDGE' && Boolean(document.getElementById('reg-returning-judge')?.checked),
        hasLaptop: role === 'JUDGE' && Boolean(document.getElementById('reg-has-laptop')?.checked),
      });
      onAuth(user);
      navigate('/events');
    } catch (error) {
      const errorDiv = document.getElementById('error');
      errorDiv.textContent = error.message || 'Request failed';
      errorDiv.style.display = 'block';
    }
  });
}
