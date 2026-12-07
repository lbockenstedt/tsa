import { describe, it, expect, vi, beforeEach } from 'vitest';
import express from 'express';
import cookieParser from 'cookie-parser';
import request from 'supertest';
import { signToken, SESSION_COOKIE } from '../../src/server/auth/jwt.js';
import { escapeCsvCell, toCsv } from '../../src/server/utils/csv.js';

const mockPrisma = vi.hoisted(() => ({
  user: { findUnique: vi.fn() },
  event: { findUnique: vi.fn() },
  timeSlot: { findUnique: vi.fn() },
  signup: { findMany: vi.fn() },
  assignment: { findUnique: vi.fn(), findMany: vi.fn(), update: vi.fn() },
  score: { findUnique: vi.fn(), findMany: vi.fn(), update: vi.fn() },
  result: { findMany: vi.fn() },
}));

vi.mock('../../src/server/prisma.js', () => ({ prisma: mockPrisma }));

const { loadSession } = await import('../../src/server/auth/session.js');
const { errorHandler } = await import('../../src/server/middleware/error.js');
const { assignmentRouter } = await import('../../src/server/routes/assignment.routes.js');
const { scoreRouter } = await import('../../src/server/routes/score.routes.js');
const { resultsRouter } = await import('../../src/server/routes/results.routes.js');

const app = express();
app.use(express.json());
app.use(cookieParser());
app.use(loadSession);
app.use('/api/assignments', assignmentRouter);
app.use('/api/scores', scoreRouter);
app.use('/api/results', resultsRouter);
app.use(errorHandler);

describe('Phase 4: CSV escaping, assignment reassignment, score override, and team results', () => {
  const adminCookie = `${SESSION_COOKIE}=${signToken({ sub: 1, role: 'ADMIN', email: 'admin@tsa.local', name: 'Admin' })}`;
  const competitorCookie = `${SESSION_COOKIE}=${signToken({ sub: 2, role: 'COMPETITOR', email: 'student@tsa.local', name: 'Student' })}`;

  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('escapeCsvCell neutralizes spreadsheet formulas and escapes quotes/commas', () => {
    expect(escapeCsvCell('=cmd()')).toBe("'=cmd()");
    expect(escapeCsvCell('+1+1')).toBe("'+1+1");
    expect(escapeCsvCell('-2')).toBe("'-2");
    expect(escapeCsvCell('@SUM(A1)')).toBe("'@SUM(A1)");
    expect(escapeCsvCell('Hello, World!')).toBe('"Hello, World!"');
    expect(escapeCsvCell('He said "Hi"')).toBe('"He said ""Hi"""');
    expect(toCsv(['Name', 'Score'], [['Alice', 95], ['Bob', 88]])).toBe('Name,Score\r\nAlice,95\r\nBob,88\r\n');
  });

  it('PATCH /api/assignments/1 rejects competitor with 403', async () => {
    const res = await request(app)
      .patch('/api/assignments/1')
      .set('Cookie', competitorCookie)
      .send({ timeSlotId: 2, judgeUserId: 3 });
    expect(res.status).toBe(403);
  });

  it('PATCH /api/assignments/1 rejects unauthorized judge with 400', async () => {
    mockPrisma.assignment.findUnique.mockResolvedValue({ id: 1, eventId: 1 });
    mockPrisma.user.findUnique.mockResolvedValue({ id: 3, role: 'COMPETITOR' });
    const res = await request(app)
      .patch('/api/assignments/1')
      .set('Cookie', adminCookie)
      .send({ judgeUserId: 3 });
    expect(res.status).toBe(400);
  });

  it('PATCH /api/assignments/1 lets admin reassign time slot and judge', async () => {
    mockPrisma.assignment.findUnique.mockResolvedValue({ id: 1, eventId: 1 });
    mockPrisma.timeSlot.findUnique.mockResolvedValue({ id: 2, eventId: 1, room: 'Room B' });
    mockPrisma.user.findUnique.mockResolvedValue({ id: 3, role: 'JUDGE' });
    mockPrisma.assignment.update.mockResolvedValue({
      id: 1,
      eventId: 1,
      timeSlotId: 2,
      room: 'Room B',
      judgeUserId: 3,
    });
    const res = await request(app)
      .patch('/api/assignments/1')
      .set('Cookie', adminCookie)
      .send({ timeSlotId: 2, judgeUserId: 3 });
    expect(res.status).toBe(200);
    expect(res.body.timeSlotId).toBe(2);
    expect(res.body.judgeUserId).toBe(3);
  });

  it('PATCH /api/scores/1 rejects score above rubric maxScore with 400', async () => {
    mockPrisma.score.findUnique.mockResolvedValue({
      id: 1,
      criteriaName: 'Design',
      assignment: {
        event: {
          rubric: { criteria: [{ name: 'Design', maxScore: 5, weight: 1 }] },
        },
      },
    });
    const res = await request(app)
      .patch('/api/scores/1')
      .set('Cookie', adminCookie)
      .send({ score: 6 });
    expect(res.status).toBe(400);
  });

  it('PATCH /api/scores/1 updates score for admin with 200', async () => {
    mockPrisma.score.findUnique.mockResolvedValue({
      id: 1,
      criteriaName: 'Design',
      assignment: {
        event: {
          rubric: { criteria: [{ name: 'Design', maxScore: 10, weight: 1 }] },
        },
      },
    });
    mockPrisma.score.update.mockResolvedValue({ id: 1, criteriaName: 'Design', score: 8.5 });
    const res = await request(app)
      .patch('/api/scores/1')
      .set('Cookie', adminCookie)
      .send({ score: 8.5 });
    expect(res.status).toBe(200);
    expect(res.body.score).toBe(8.5);
  });

  it('GET /api/results/event/1 returns team-enriched results and export.csv works for admin', async () => {
    mockPrisma.event.findUnique.mockResolvedValue({ id: 1, name: 'Robotics' });
    mockPrisma.result.findMany.mockResolvedValue([
      { id: 1, competitorUserId: 2, rank: 1, totalScore: 92.5, competitor: { id: 2, name: 'Sam Student' } },
    ]);
    mockPrisma.signup.findMany.mockResolvedValue([
      { userId: 2, isTeam: true, teamName: 'Cyber Hawks', teamMembers: ['Sam Student', 'Alex Rivera'], chapter: 'Westside High' },
    ]);

    const res = await request(app).get('/api/results/event/1').set('Cookie', adminCookie);
    expect(res.status).toBe(200);
    expect(res.body[0].signup.teamName).toBe('Cyber Hawks');
    expect(res.body[0].signup.chapter).toBe('Westside High');

    const forbidden = await request(app).get('/api/results/event/1/export.csv').set('Cookie', competitorCookie);
    expect(forbidden.status).toBe(403);

    const csvRes = await request(app).get('/api/results/event/1/export.csv').set('Cookie', adminCookie);
    expect(csvRes.status).toBe(200);
    expect(csvRes.headers['content-type']).toContain('text/csv');
    expect(csvRes.text).toContain('Cyber Hawks');
    expect(csvRes.text).toContain('Westside High');
  });
});
