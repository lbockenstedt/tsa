import { describe, it, expect, vi, beforeEach } from 'vitest';
import request from 'supertest';
import { signToken, SESSION_COOKIE } from '../../src/server/auth/jwt.js';
import { errorHandler } from '../../src/server/middleware/error.js';
import { adminUsersRouter } from '../../src/server/routes/admin.users.routes.js';

// Mock Prisma
const mockUser = vi.hoisted(() => ({
  findMany: vi.fn(),
  findUnique: vi.fn(),
  update: vi.fn(),
}));
vi.mock('../../src/server/prisma.js', () => ({ prisma: { user: mockUser } }));

const { createApp } = await import('../../src/server/app.js');
const app = createApp();

// Add adminUsersRouter to the app
app.use('/api/admin/users', adminUsersRouter);
app.use(errorHandler);

beforeEach(() => {
  vi.clearAllMocks();
});

describe('admin users routes', () => {
  const adminCookie = `${SESSION_COOKIE}=${signToken({ sub: 1, role: 'ADMIN', email: 'admin@tsa.local', name: 'Admin' })}`;
  const competitorCookie = `${SESSION_COOKIE}=${signToken({ sub: 2, role: 'COMPETITOR', email: 'student@tsa.local', name: 'Student' })}`;

  it('GET /api/admin/users returns 403 for competitor cookie', async () => {
    const res = await request(app)
      .get('/api/admin/users')
      .set('Cookie', competitorCookie);
    expect(res.status).toBe(403);
  });

  it('GET /api/admin/users returns 200 for admin cookie', async () => {
    mockUser.findMany.mockResolvedValue([]);
    const res = await request(app)
      .get('/api/admin/users')
      .set('Cookie', adminCookie);
    expect(res.status).toBe(200);
    expect(res.body).toEqual([]);
  });

  it('POST /api/admin/users/2/approve-judge returns 200 and updates user role to JUDGE', async () => {
    mockUser.findUnique.mockResolvedValue({ id: 2, role: 'COMPETITOR', judgeRequested: true });
    mockUser.update.mockResolvedValue({ id: 2, role: 'JUDGE', judgeRequested: false });
    const res = await request(app)
      .post('/api/admin/users/2/approve-judge')
      .set('Cookie', adminCookie);
    expect(res.status).toBe(200);
    expect(mockUser.update).toHaveBeenCalledWith(expect.objectContaining({
      where: { id: 2 },
      data: { role: 'JUDGE', judgeRequested: false },
    }));
  });

  it('POST /api/admin/users/2/reject-judge returns 200 and clears judgeRequested', async () => {
    mockUser.findUnique.mockResolvedValue({ id: 2, role: 'COMPETITOR', judgeRequested: true });
    mockUser.update.mockResolvedValue({ id: 2, role: 'COMPETITOR', judgeRequested: false });
    const res = await request(app)
      .post('/api/admin/users/2/reject-judge')
      .set('Cookie', adminCookie);
    expect(res.status).toBe(200);
    expect(mockUser.update).toHaveBeenCalledWith(expect.objectContaining({
      where: { id: 2 },
      data: { judgeRequested: false },
    }));
  });

  it('PATCH /api/admin/users/1/role with { role: "COMPETITOR" } by admin id=1 returns 400 (cannot demote self)', async () => {
    const res = await request(app)
      .patch('/api/admin/users/1/role')
      .set('Cookie', adminCookie)
      .send({ role: 'COMPETITOR' });
    expect(res.status).toBe(400);
  });

  it('PATCH /api/admin/users/3/role with { role: "JUDGE" } by admin id=1 returns 200', async () => {
    mockUser.findUnique.mockResolvedValue({ id: 3, role: 'COMPETITOR', judgeRequested: false });
    mockUser.update.mockResolvedValue({ id: 3, role: 'JUDGE', judgeRequested: false });
    const res = await request(app)
      .patch('/api/admin/users/3/role')
      .set('Cookie', adminCookie)
      .send({ role: 'JUDGE' });
    expect(res.status).toBe(200);
    expect(mockUser.update).toHaveBeenCalledWith(expect.objectContaining({
      where: { id: 3 },
      data: { role: 'JUDGE', judgeRequested: false },
    }));
  });
});
