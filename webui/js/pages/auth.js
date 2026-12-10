import { apiPost, esc } from '../api.js';

export function renderLogin(container, { onAuth, navigate }) {
  container.innerHTML = `
    <div class="card">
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
        <div class="form-group">
          <div id="error" class="error"></div>
        </div>
        <button type="submit">Log in</button>
        <p>Don't have an account? <a href="#/register">Create an account</a></p>
        <p><a href="#/judge">Browse Judge Schedule without logging in</a></p>
      </form>
    </div>
  `;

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
    }
  });
}

export function renderRegister(container, { onAuth, navigate }) {
  container.innerHTML = `
    <div class="card">
      <h2>Register</h2>
      <form id="registerForm">
        <div class="form-group">
          <label for="name">Name</label>
          <input type="text" id="name" name="name" required>
        </div>
        <div class="form-group">
          <label for="email">Email</label>
          <input type="email" id="email" name="email" required>
        </div>
        <div class="form-group">
          <label for="password">Password</label>
          <input type="password" id="password" name="password" minlength="8" required>
        </div>
        <div class="form-group">
          <label for="chapter">School / Chapter</label>
          <input type="text" id="chapter" name="chapter">
        </div>
        <div class="form-group">
          <label for="role">I want to…</label>
          <select id="role" name="role" required>
            <option value="COMPETITOR">Compete (individual or team captain)</option>
            <option value="JUDGE">Volunteer to Judge / Interview (auto-approved)</option>
          </select>
        </div>
        <div class="form-group">
          <div id="judgeNote" class="note" style="display: none;">
            <p>Judge accounts are automatically approved. Admins can review the schedule and update approvals if needed.</p>
          </div>
        </div>
        <div class="form-group">
          <div id="error" class="error"></div>
        </div>
        <button type="submit">Register</button>
        <p><a href="#/judge">Browse Judge Schedule without logging in</a></p>
      </form>
    </div>
  `;

  const form = document.getElementById('registerForm');
  const roleSelect = document.getElementById('role');
  const judgeNote = document.getElementById('judgeNote');

  roleSelect.addEventListener('change', () => {
    judgeNote.style.display = roleSelect.value === 'JUDGE' ? 'block' : 'none';
  });

  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    const name = form.name.value;
    const email = form.email.value;
    const password = form.password.value;
    const chapter = form.chapter.value;
    const role = roleSelect.value;

    try {
      const user = await apiPost('/auth/register', { email, password, name, requestJudge: role === 'JUDGE', chapter: chapter || undefined });
      onAuth(user);
      navigate('/events');
    } catch (error) {
      const errorDiv = document.getElementById('error');
      errorDiv.textContent = error.message || 'Request failed';
    }
  });
}
