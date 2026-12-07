import { describe, it, expect, vi } from 'vitest';
import request from 'supertest';
import { signToken, SESSION_COOKIE } from '../../src/server/auth/jwt.js';
import { getUpdateStatus, triggerUpdate } from '../../src/server/services/update.service.js';

// Mock update.service
vi.mock('../../src/server/services/update.service.js', () => ({
  getUpdateStatus: vi.fn(() => ({
    localCommit: 'abc1234567',
    remoteCommit: 'def7890123',
    branch: 'dev',
    updateAvailable: true,
    maintenanceWindowActive: false,
    forceRequested: false,
    lastGoodCommit: 'abc1234567',
    watchdogActive: true,
  })),
  triggerUpdate: vi.fn((force: boolean) => ({
    ok: true,
    message: `Update triggered (force=${force})`,
  })),
}));

// Mock Prisma for app import
vi.mock('../../src/server/prisma.js', () => ({
  prisma: {
    user: {
      findUnique: vi.fn(),
      create: vi.fn(),
    },
  },
}));

const { createApp } = await import('../../src/server/app.js');
const app = createApp();

describe('update routes', () => {
  const adminCookie = `${SESSION_COOKIE}=${signToken({ sub: 1, role: 'ADMIN', email: 'admin@tsa.local', name: 'Admin' })}`;
  const competitorCookie = `${SESSION_COOKIE}=${signToken({ sub: 2, role: 'COMPETITOR', email: 'student@tsa.local', name: 'Student' })}`;
  const judgeCookie = `${SESSION_COOKIE}=${signToken({ sub: 3, role: 'JUDGE', email: 'judge@tsa.local', name: 'Judge' })}`;

  it('rejects unauthenticated request to /api/admin/update/status', async () => {
    const res = await request(app).get('/api/admin/update/status');
    expect(res.status).toBe(401);
  });

  it('rejects competitor request to /api/admin/update/status with 403', async () => {
    const res = await request(app)
      .get('/api/admin/update/status')
      .set('Cookie', competitorCookie);
    expect(res.status).toBe(403);
  });

  it('rejects judge request to /api/admin/update/status with 403', async () => {
    const res = await request(app)
      .get('/api/admin/update/status')
      .set('Cookie', judgeCookie);
    expect(res.status).toBe(403);
  });

  it('allows admin request to /api/admin/update/status and returns status', async () => {
    const res = await request(app)
      .get('/api/admin/update/status')
      .set('Cookie', adminCookie);
    expect(res.status).toBe(200);
    expect(res.body.localCommit).toBe('abc1234567');
    expect(res.body.branch).toBe('dev');
    expect(res.body.updateAvailable).toBe(true);
    expect(res.body.watchdogActive).toBe(true);
  });

  it('rejects non-admin request to /api/admin/update/apply with 403', async () => {
    const res = await request(app)
      .post('/api/admin/update/apply')
      .set('Cookie', competitorCookie)
      .send({ force: true });
    expect(res.status).toBe(403);
  });

  it('allows admin request to /api/admin/update/apply and triggers update with force=true', async () => {
    const res = await request(app)
      .post('/api/admin/update/apply')
      .set('Cookie', adminCookie)
      .send({ force: true });
    expect(res.status).toBe(200);
    expect(res.body.ok).toBe(true);
    expect(res.body.message).toContain('force=true');
  });

  it('GET /api/health returns 200 with ok and bootId', async () => {
    const res = await request(app).get('/api/health');
    expect(res.status).toBe(200);
    expect(res.body.ok).toBe(true);
    expect(typeof res.body.bootId).toBe('string');
    expect(res.body.bootId.length).toBeGreaterThan(0);
  });

  it('POST /api/admin/update/apply with force=false passes false to triggerUpdate and returns 200', async () => {
    const mockedTrigger = vi.mocked(triggerUpdate);
    mockedTrigger.mockClear();

    const res = await request(app)
      .post('/api/admin/update/apply')
      .set('Cookie', adminCookie)
      .send({ force: false });

    expect(res.status).toBe(200);
    expect(mockedTrigger).toHaveBeenCalledWith(false);
  });

  it('POST /api/admin/update/apply returns 500 when triggerUpdate fails', async () => {
    const mockedTrigger = vi.mocked(triggerUpdate);
    mockedTrigger.mockReturnValueOnce({ ok: false, message: 'disk full' });

    const res = await request(app)
      .post('/api/admin/update/apply')
      .set('Cookie', adminCookie)
      .send({ force: true });

    expect(res.status).toBe(500);
    expect(res.body.ok).toBe(false);
    expect(res.body.message).toBe('disk full');
  });
});
