import { Router } from 'express';
import { prisma } from '../prisma.js';
import { requireAuth } from '../auth/session.js';
import { requireRole } from '../auth/roles.js';
import { HttpError } from '../middleware/error.js';
import { runAssignment } from '../services/assignment.service.js';
import { sendAssignmentNotification } from '../services/notification.service.js';
import { validateBody } from '../middleware/validate.js';
import { toCsv } from '../utils/csv.js';
import { z } from 'zod';

export const assignmentRouter = Router();

// Run auto-assignment for an event (admin only). Persists assignments + emails participants.
assignmentRouter.post('/event/:eventId/run', requireAuth, requireRole('ADMIN'), async (req, res, next) => {
  try {
    const eventId = Number(req.params.eventId);
    const rows = await runAssignment(eventId);

    // Email each participant their assignment summary (best-effort).
    const event = await prisma.event.findUnique({ where: { id: eventId } });
    const users = await prisma.user.findMany({
      where: { id: { in: rows.map((r) => r.competitorUserId).concat(rows.map((r) => r.judgeUserId)) } },
    });
    const userMap = new Map(users.map((u) => [u.id, u]));

    if (event) {
      // Competitor summaries
      const byCompetitor = new Map<number, string[]>();
      for (const r of rows) {
        const arr = byCompetitor.get(r.competitorUserId) ?? [];
        arr.push(`Room ${r.room}`);
        byCompetitor.set(r.competitorUserId, arr);
      }
      for (const [uid, rooms] of byCompetitor) {
        const u = userMap.get(uid);
        if (u) void sendAssignmentNotification({ email: u.email, name: u.name, eventName: event.name, details: `You will compete in: ${Array.from(new Set(rooms)).join(', ')}` });
      }
      // Judge summaries
      const byJudge = new Map<number, string[]>();
      for (const r of rows) {
        const arr = byJudge.get(r.judgeUserId) ?? [];
        arr.push(`Room ${r.room}`);
        byJudge.set(r.judgeUserId, arr);
      }
      for (const [uid, rooms] of byJudge) {
        const u = userMap.get(uid);
        if (u) void sendAssignmentNotification({ email: u.email, name: u.name, eventName: event.name, details: `You will judge in: ${Array.from(new Set(rooms)).join(', ')}` });
      }
    }

    res.json({ count: rows.length, status: 'ASSIGNED' });
  } catch (err) {
    next(err);
  }
});

// List assignments for an event.
assignmentRouter.get('/event/:eventId', requireAuth, async (req, res, next) => {
  try {
    const eventId = Number(req.params.eventId);

    const [assignments, competitorSignups] = await Promise.all([
      prisma.assignment.findMany({
        where: { eventId },
        include: {
          competitor: { select: { id: true, name: true } },
          judge: { select: { id: true, name: true } },
          timeSlot: true,
        },
      }),
      prisma.signup.findMany({
        where: { eventId, role: 'COMPETITOR' },
        select: { userId: true, isTeam: true, teamName: true, teamMembers: true, chapter: true },
      }),
    ]);

    const signupMap = new Map(competitorSignups.map((s) => [s.userId, s]));

    const enriched = assignments.map((a) => ({
      ...a,
      signup: signupMap.get(a.competitorUserId) ?? null,
    }));

    res.json(enriched);
  } catch (err) {
    next(err);
  }
});

// Assignments for the current user (judge sees what to score; competitor sees their placement).
assignmentRouter.get('/me', requireAuth, async (req, res, next) => {
  try {
    const userId = req.user!.sub;
    const [asCompetitor, asJudge] = await Promise.all([
      prisma.assignment.findMany({
        where: { competitorUserId: userId },
        include: { event: true, timeSlot: true, judge: { select: { name: true } } },
      }),
      prisma.assignment.findMany({
        where: { judgeUserId: userId },
        include: { event: true, timeSlot: true, competitor: { select: { id: true, name: true } }, scores: true },
      }),
    ]);

    // Collect all unique (eventId, competitorUserId) pairs from both lists
    const pairs = new Set<string>();
    for (const a of asCompetitor) {
      pairs.add(`${a.eventId}:${a.competitorUserId}`);
    }
    for (const a of asJudge) {
      pairs.add(`${a.eventId}:${a.competitorUserId}`);
    }

    // Query matching competitor Signup rows
    let signupMap = new Map<string, { isTeam: boolean; teamName: string | null; teamMembers: string[]; chapter: string | null }>();
    if (pairs.size > 0) {
      const parsedPairs = Array.from(pairs).map((p) => {
        const [evId, compId] = p.split(':').map(Number);
        return { eventId: evId, competitorUserId: compId };
      });

      // Build where clauses for each pair
      const orClauses = parsedPairs.map((p) => ({
        eventId: p.eventId,
        userId: p.competitorUserId,
        role: 'COMPETITOR' as const,
      }));

      const signups = await prisma.signup.findMany({
        where: { OR: orClauses },
        select: { eventId: true, userId: true, isTeam: true, teamName: true, teamMembers: true, chapter: true },
      });

      signupMap = new Map(
        signups.map((s) => [`${s.eventId}:${s.userId}`, s]),
      );
    }

    // Enrich asCompetitor assignments with signup info
    const enrichedAsCompetitor = asCompetitor.map((a) => ({
      ...a,
      signup: signupMap.get(`${a.eventId}:${a.competitorUserId}`) ?? null,
    }));

    // Enrich asJudge assignments with competitor's signup info
    const enrichedAsJudge = asJudge.map((a) => ({
      ...a,
      signup: signupMap.get(`${a.eventId}:${a.competitorUserId}`) ?? null,
    }));

    res.json({ asCompetitor: enrichedAsCompetitor, asJudge: enrichedAsJudge });
  } catch (err) {
    next(err);
  }
});

// Manual reassignment of an assignment
const updateAssignmentSchema = z.object({
  timeSlotId: z.number().int().positive().optional(),
  room: z.string().trim().min(1).max(100).optional(),
  judgeUserId: z.number().int().positive().optional(),
}).refine((v) => v.timeSlotId !== undefined || v.room !== undefined || v.judgeUserId !== undefined, {
  message: 'Provide at least one field to update'
});

assignmentRouter.patch('/:id', requireAuth, requireRole('ADMIN'), validateBody(updateAssignmentSchema), async (req, res, next) => {
  try {
    const id = Number(req.params.id);
    if (isNaN(id)) {
      throw new HttpError(400, 'Invalid assignment ID');
    }

    const assignment = await prisma.assignment.findUnique({ where: { id } });
    if (!assignment) {
      throw new HttpError(404, 'Assignment not found');
    }

    const { timeSlotId, room, judgeUserId } = req.body;
    const data: { timeSlotId?: number; room?: string; judgeUserId?: number } = {};

    if (timeSlotId !== undefined) {
      const slot = await prisma.timeSlot.findUnique({ where: { id: timeSlotId } });
      if (!slot || slot.eventId !== assignment.eventId) {
        throw new HttpError(400, 'Invalid time slot for this event');
      }
      data.timeSlotId = slot.id;
      if (room === undefined) {
        data.room = slot.room;
      }
    }

    if (room !== undefined) {
      data.room = room;
    }

    if (judgeUserId !== undefined) {
      const user = await prisma.user.findUnique({ where: { id: judgeUserId } });
      if (!user || !(user.role === 'JUDGE' || user.role === 'ADMIN')) {
        throw new HttpError(400, 'Selected user is not an authorized judge');
      }
      data.judgeUserId = user.id;
    }

    const updatedAssignment = await prisma.assignment.update({
      where: { id },
      data,
      include: {
        competitor: { select: { id: true, name: true } },
        judge: { select: { id: true, name: true } },
        timeSlot: true,
      },
    });

    res.json(updatedAssignment);
  } catch (err) {
    next(err);
  }
});

// CSV export of assignments for an event
assignmentRouter.get('/event/:eventId/export.csv', requireAuth, requireRole('ADMIN'), async (req, res, next) => {
  try {
    const eventId = Number(req.params.eventId);
    if (isNaN(eventId)) {
      throw new HttpError(400, 'Invalid event ID');
    }

    const event = await prisma.event.findUnique({ where: { id: eventId } });
    if (!event) {
      throw new HttpError(404, 'Event not found');
    }

    const [assignments, competitorSignups] = await Promise.all([
      prisma.assignment.findMany({
        where: { eventId },
        include: {
          competitor: { select: { id: true, name: true } },
          judge: { select: { id: true, name: true } },
          timeSlot: true,
        },
      }),
      prisma.signup.findMany({
        where: { eventId, role: 'COMPETITOR' },
        select: { userId: true, isTeam: true, teamName: true, teamMembers: true, chapter: true },
      }),
    ]);

    const signupMap = new Map(competitorSignups.map((s) => [s.userId, s]));

    const rows = assignments.map((a) => {
      const signup = signupMap.get(a.competitorUserId) ?? { isTeam: false, teamName: null, teamMembers: [], chapter: null };
      return [
        a.room,
        a.timeSlot?.startsAt?.toISOString() ?? '',
        a.timeSlot?.endsAt?.toISOString() ?? '',
        signup.isTeam ? 'Team' : 'Individual',
        signup.teamName ?? '',
        a.competitor?.name ?? '',
        signup.chapter ?? '',
        signup.teamMembers.join(', ') ?? '',
        a.judge?.name ?? '',
      ];
    });

    const csv = toCsv(['Room', 'Slot Start', 'Slot End', 'Entry Type', 'Team Name', 'Competitor', 'Chapter', 'Team Members', 'Judge'], rows);

    res.setHeader('Content-Type', 'text/csv; charset=utf-8');
    res.setHeader('Content-Disposition', `attachment; filename="assignments-event-${eventId}.csv"`);
    res.send(csv);
  } catch (err) {
    next(err);
  }
});
