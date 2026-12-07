import { describe, it, expect, vi, beforeEach } from 'vitest';
import request from 'supertest';
import express from 'express';
import cookieParser from 'cookie-parser';
import { signToken, SESSION_COOKIE } from '../../src/server/auth/jwt.js';
import { signupRouter } from '../../src/server/routes/signup.routes.js';
import { eventRouter } from '../../src/server/routes/event.routes.js';
import { loadSession } from '../../src/server/auth/session.js';
import { errorHandler } from '../../src/server/middleware/error.js';

const mockPrisma = vi.hoisted(() => ({
  user: { findUnique: vi.fn() },
  event: { findUnique: vi.fn(), update: vi.fn(), delete: vi.fn() },
  timeSlot: { findUnique: vi.fn() },
  signup: { count: vi.fn(), create: vi.fn(), findUnique: vi.fn(), delete: vi.fn() },
}));

vi.mock('../../src/server/prisma.js', () => ({ prisma: mockPrisma }));
vi.mock('../../src/server/services/notification.service.js', () => ({ sendSignupConfirmation: vi.fn() }));

const app = express();
app.use(express.json());
app.use(cookieParser());
app.use(loadSession);
app.use('/api/signups', signupRouter);
app.use('/api/events', eventRouter);
app.use(errorHandler);

beforeEach(() => {
  vi.clearAllMocks();
});

describe('signup routes', () => {
  const adminCookie = `${SESSION_COOKIE}=${signToken({ sub: 1, role: 'ADMIN', email: 'admin@tsa.local', name: 'Admin' })}`;
  const competitorCookie = `${SESSION_COOKIE}=${signToken({ sub: 2, role: 'COMPETITOR', email: 'student@tsa.local', name: 'Student' })}`;
  const judgeCookie = `${SESSION_COOKIE}=${signToken({ sub: 3, role: 'JUDGE', email: 'judge@tsa.local', name: 'Judge' })}`;

  beforeEach(() => {
    mockPrisma.user.findUnique.mockResolvedValue({
      id: 1,
      role: 'ADMIN',
      email: 'admin@tsa.local',
      name: 'Admin',
    });

    mockPrisma.event.findUnique.mockResolvedValue({
      id: 1,
      name: 'Test Event',
      status: 'OPEN',
      signupClosesAt: new Date(Date.now() + 86_400_000),
      participationMode: 'BOTH',
      maxTeamSize: 4,
    });

    mockPrisma.timeSlot.findUnique.mockResolvedValue({
      id: 1,
      eventId: 1,
      startsAt: new Date(),
      endsAt: new Date(Date.now() + 3600_000),
      capacity: 10,
      room: 'Main',
    });
  });

  it('POST /api/signups as unapproved COMPETITOR trying role: JUDGE -> 403', async () => {
    mockPrisma.user.findUnique.mockResolvedValue({ id: 2, role: 'COMPETITOR', email: 'student@tsa.local', name: 'Student', chapter: null });
    const res = await request(app)
      .post('/api/signups')
      .set('Cookie', competitorCookie)
      .send({
        eventId: 1,
        role: 'JUDGE',
      });
    expect(res.status).toBe(403);
  });

  it('POST /api/signups as approved JUDGE -> 201', async () => {
    mockPrisma.user.findUnique.mockResolvedValue({ id: 3, role: 'JUDGE', email: 'judge@tsa.local', name: 'Judge', chapter: null });
    mockPrisma.signup.create.mockResolvedValue({ id: 1, eventId: 1, userId: 3, role: 'JUDGE' });
    const res = await request(app)
      .post('/api/signups')
      .set('Cookie', judgeCookie)
      .send({
        eventId: 1,
        role: 'JUDGE',
      });
    expect(res.status).toBe(201);
  });

  it('POST /api/signups on participationMode: TEAM, maxTeamSize: 3: isTeam: false -> 400', async () => {
    mockPrisma.event.findUnique.mockResolvedValue({
      id: 1,
      name: 'Test Event',
      status: 'OPEN',
      signupClosesAt: new Date(Date.now() + 86_400_000),
      participationMode: 'TEAM',
      maxTeamSize: 3,
    });

    const res = await request(app)
      .post('/api/signups')
      .set('Cookie', competitorCookie)
      .send({
        eventId: 1,
        role: 'COMPETITOR',
        isTeam: false,
      });
    expect(res.status).toBe(400);
  });

  it('POST /api/signups on participationMode: TEAM, maxTeamSize: 3: missing teamName -> 400', async () => {
    mockPrisma.event.findUnique.mockResolvedValue({
      id: 1,
      name: 'Test Event',
      status: 'OPEN',
      signupClosesAt: new Date(Date.now() + 86_400_000),
      participationMode: 'TEAM',
      maxTeamSize: 3,
    });

    const res = await request(app)
      .post('/api/signups')
      .set('Cookie', competitorCookie)
      .send({
        eventId: 1,
        role: 'COMPETITOR',
        isTeam: true,
      });
    expect(res.status).toBe(400);
  });

  it('POST /api/signups on participationMode: TEAM, maxTeamSize: 3: 4 teamMembers -> 400', async () => {
    mockPrisma.event.findUnique.mockResolvedValue({
      id: 1,
      name: 'Test Event',
      status: 'OPEN',
      signupClosesAt: new Date(Date.now() + 86_400_000),
      participationMode: 'TEAM',
      maxTeamSize: 3,
    });

    const res = await request(app)
      .post('/api/signups')
      .set('Cookie', competitorCookie)
      .send({
        eventId: 1,
        role: 'COMPETITOR',
        isTeam: true,
        teamName: 'Hawks',
        teamMembers: ['Alice', 'Bob', 'Charlie', 'David'],
      });
    expect(res.status).toBe(400);
  });

  it('POST /api/signups on participationMode: TEAM, maxTeamSize: 3: valid team -> 201', async () => {
    mockPrisma.event.findUnique.mockResolvedValue({
      id: 1,
      name: 'Test Event',
      status: 'OPEN',
      signupClosesAt: new Date(Date.now() + 86_400_000),
      participationMode: 'TEAM',
      maxTeamSize: 3,
    });
    mockPrisma.signup.count.mockResolvedValue(0);
    mockPrisma.signup.create.mockResolvedValue({ id: 2, eventId: 1, userId: 2, role: 'COMPETITOR', timeSlotId: 1, isTeam: true, teamName: 'Hawks', teamMembers: ['Alice', 'Bob'] });

    const res = await request(app)
      .post('/api/signups')
      .set('Cookie', competitorCookie)
      .send({
        eventId: 1,
        role: 'COMPETITOR',
        isTeam: true,
        teamName: 'Hawks',
        teamMembers: ['Alice', 'Bob'],
        timeSlotId: 1,
      });
    expect(res.status).toBe(201);
  });

  it('POST /api/signups on participationMode: INDIVIDUAL with isTeam: true -> 400', async () => {
    mockPrisma.event.findUnique.mockResolvedValue({
      id: 1,
      name: 'Test Event',
      status: 'OPEN',
      signupClosesAt: new Date(Date.now() + 86_400_000),
      participationMode: 'INDIVIDUAL',
      maxTeamSize: 3,
    });

    const res = await request(app)
      .post('/api/signups')
      .set('Cookie', competitorCookie)
      .send({
        eventId: 1,
        role: 'COMPETITOR',
        isTeam: true,
        teamName: 'Hawks',
        teamMembers: ['Alice', 'Bob'],
      });
    expect(res.status).toBe(400);
  });

  it('DELETE /api/signups/10: owner while OPEN -> 204', async () => {
    mockPrisma.signup.findUnique.mockResolvedValue({
      id: 10,
      userId: 2,
      eventId: 1,
      role: 'COMPETITOR',
      isTeam: false,
      teamName: null,
      teamMembers: [],
      chapter: null,
      event: { id: 1, status: 'OPEN' },
    });

    const res = await request(app)
      .delete('/api/signups/10')
      .set('Cookie', competitorCookie);
    expect(res.status).toBe(204);
  });

  it('DELETE /api/signups/10: non-owner competitor -> 403', async () => {
    mockPrisma.signup.findUnique.mockResolvedValue({
      id: 10,
      userId: 3,
      eventId: 1,
      role: 'COMPETITOR',
      isTeam: false,
      teamName: null,
      teamMembers: [],
      chapter: null,
      event: { id: 1, status: 'OPEN' },
    });

    const res = await request(app)
      .delete('/api/signups/10')
      .set('Cookie', competitorCookie);
    expect(res.status).toBe(403);
  });

  it('DELETE /api/signups/10: owner while CLOSED -> 409', async () => {
    mockPrisma.event.findUnique.mockResolvedValue({
      id: 1,
      name: 'Test Event',
      status: 'CLOSED',
      signupClosesAt: new Date(Date.now() + 86_400_000),
      participationMode: 'BOTH',
      maxTeamSize: 4,
    });

    mockPrisma.signup.findUnique.mockResolvedValue({
      id: 10,
      userId: 2,
      eventId: 1,
      role: 'COMPETITOR',
      isTeam: false,
      teamName: null,
      teamMembers: [],
      chapter: null,
      event: { id: 1, status: 'CLOSED' },
    });

    const res = await request(app)
      .delete('/api/signups/10')
      .set('Cookie', competitorCookie);
    expect(res.status).toBe(409);
  });

  it('DELETE /api/events/1: competitor -> 403', async () => {
    const res = await request(app)
      .delete('/api/events/1')
      .set('Cookie', competitorCookie);
    expect(res.status).toBe(403);
  });

  it('DELETE /api/events/1: admin -> 204', async () => {
    const res = await request(app)
      .delete('/api/events/1')
      .set('Cookie', adminCookie);
    expect(res.status).toBe(204);
  });
});
