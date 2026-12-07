import { describe, it, expect, vi, beforeEach } from 'vitest';
import request from 'supertest';

// In-memory user store so auth routes can be exercised without a real database.
const users = new Map<number, { id: number; email: string; passwordHash: string; name: string; role: string; judgeRequested: boolean; chapter: string | null }>();
let nextId = 1;

vi.mock('../../src/server/prisma.js', () => ({
  prisma: {
    user: {
      findUnique: vi.fn(({ where }: { where: { email?: string; id?: number } }) => {
        if (where.email) {
          for (const u of users.values()) if (u.email === where.email) return u;
          return null;
        }
        if (where.id != null) return users.get(where.id) ?? null;
        return null;
      }),
      create: vi.fn(({ data }: { data: { email: string; passwordHash: string; name: string; role: string; judgeRequested?: boolean; chapter?: string | null } }) => {
        const user = { id: nextId++, judgeRequested: false, chapter: null, ...data };
        users.set(user.id, user);
        return user;
      }),
    },
  },
}));

// Import after env + prisma mock are in place.
const { createApp } = await import('../../src/server/app.js');

const app = createApp();

beforeEach(() => {
  users.clear();
  nextId = 1;
});

describe('auth routes', () => {
  it('registers a new user and returns it', async () => {
    const res = await request(app)
      .post('/api/auth/register')
      .send({ email: 'new@test.local', password: 'password123', name: 'New User', role: 'COMPETITOR' });
    expect(res.status).toBe(201);
    expect(res.body.email).toBe('new@test.local');
    expect(res.body.role).toBe('COMPETITOR');
    expect(res.headers['set-cookie']).toBeDefined();
  });

  it('rejects duplicate registration', async () => {
    await request(app)
      .post('/api/auth/register')
      .send({ email: 'dup@test.local', password: 'password123', name: 'Dup', role: 'JUDGE' });
    const res = await request(app)
      .post('/api/auth/register')
      .send({ email: 'dup@test.local', password: 'password123', name: 'Dup', role: 'JUDGE' });
    expect(res.status).toBe(409);
  });

  it('logs in with valid credentials and authenticates /me', async () => {
    await request(app)
      .post('/api/auth/register')
      .send({ email: 'login@test.local', password: 'password123', name: 'Login', role: 'COMPETITOR' });

    const loginRes = await request(app)
      .post('/api/auth/login')
      .send({ email: 'login@test.local', password: 'password123' });
    expect(loginRes.status).toBe(200);

    const cookie = loginRes.headers['set-cookie']?.[0]?.split(';')[0];
    const meRes = await request(app).get('/api/auth/me').set('Cookie', cookie ?? '');
    expect(meRes.status).toBe(200);
    expect(meRes.body.email).toBe('login@test.local');
  });

  it('rejects login with wrong password', async () => {
    await request(app)
      .post('/api/auth/register')
      .send({ email: 'wrong@test.local', password: 'password123', name: 'Wrong', role: 'COMPETITOR' });
    const res = await request(app)
      .post('/api/auth/login')
      .send({ email: 'wrong@test.local', password: 'nope' });
    expect(res.status).toBe(401);
  });

  it('requires auth for /me', async () => {
    const res = await request(app).get('/api/auth/me');
    expect(res.status).toBe(401);
  });

  it('self-registering with role JUDGE creates a COMPETITOR with judgeRequested true', async () => {
    const res = await request(app)
      .post('/api/auth/register')
      .send({ email: 'judge@test.local', password: 'password123', name: 'Judge Person', role: 'JUDGE' });
    expect(res.status).toBe(201);
    expect(res.body.role).toBe('COMPETITOR');
    expect(res.body.judgeRequested).toBe(true);

    // Verify the store also reflects this.
    const stored = users.get(1)!;
    expect(stored.role).toBe('COMPETITOR');
    expect(stored.judgeRequested).toBe(true);
  });

  it('self-registering with requestJudge true creates a COMPETITOR with judgeRequested true', async () => {
    const res = await request(app)
      .post('/api/auth/register')
      .send({ email: 'reqjudge@test.local', password: 'password123', name: 'Req Judge', role: 'COMPETITOR', requestJudge: true });
    expect(res.status).toBe(201);
    expect(res.body.role).toBe('COMPETITOR');
    expect(res.body.judgeRequested).toBe(true);

    const stored = users.get(1)!;
    expect(stored.role).toBe('COMPETITOR');
    expect(stored.judgeRequested).toBe(true);
  });

  it('registering with chapter returns that chapter', async () => {
    const res = await request(app)
      .post('/api/auth/register')
      .send({ email: 'chapter@test.local', password: 'password123', name: 'Chapter User', role: 'COMPETITOR', chapter: 'Central High TSA' });
    expect(res.status).toBe(201);
    expect(res.body.chapter).toBe('Central High TSA');

    const stored = users.get(1)!;
    expect(stored.chapter).toBe('Central High TSA');
  });

  it('GET /api/auth/me reflects role updates after admin promotes user in store', async () => {
    // Register a competitor.
    await request(app)
      .post('/api/auth/register')
      .send({ email: 'promote@test.local', password: 'password123', name: 'Promote Me', role: 'COMPETITOR' });

    // Login to get cookie.
    const loginRes = await request(app)
      .post('/api/auth/login')
      .send({ email: 'promote@test.local', password: 'password123' });
    expect(loginRes.status).toBe(200);
    const cookie = loginRes.headers['set-cookie']?.[0]?.split(';')[0];

    // Verify initial role is COMPETITOR.
    let meRes = await request(app).get('/api/auth/me').set('Cookie', cookie ?? '');
    expect(meRes.status).toBe(200);
    expect(meRes.body.role).toBe('COMPETITOR');

    // Simulate admin promotion by mutating the in-memory store directly.
    const userId = 1;
    users.get(userId)!.role = 'JUDGE';

    // /me should now reflect the updated role and set a refreshed cookie.
    meRes = await request(app).get('/api/auth/me').set('Cookie', cookie ?? '');
    expect(meRes.status).toBe(200);
    expect(meRes.body.role).toBe('JUDGE');
    expect(meRes.headers['set-cookie']).toBeDefined();
  });
});
