import { Router } from 'express';
import { z } from 'zod';
import { prisma } from '../prisma.js';
import { requireAuth } from '../auth/session.js';
import { requireRole } from '../auth/roles.js';
import { validateBody } from '../middleware/validate.js';
import { HttpError } from '../middleware/error.js';
import { sendSignupConfirmation, sendJudgeApprovalRequest, sendJudgeAuthorizationDecision } from '../services/notification.service.js';
import { toCsv } from '../utils/csv.js';
import type { SignupRole } from '@prisma/client';

export const signupRouter = Router();

const signupSchema = z.object({
  eventId: z.number().int().positive(),
  role: z.enum(['JUDGE', 'COMPETITOR']),
  timeSlotId: z.number().int().positive().optional(),
  isTeam: z.boolean().default(false),
  teamName: z.string().trim().max(120).optional(),
  teamMembers: z.array(z.string().trim().min(1).max(100)).max(20).optional(),
  chapter: z.string().trim().max(120).optional(),
});

// Sign up for an event as judge or competitor.
// Competitors must pick a time slot; judges do not.
signupRouter.post('/', requireAuth, validateBody(signupSchema), async (req, res, next) => {
  try {
    const { eventId, role, timeSlotId, isTeam, teamName, teamMembers, chapter } = req.body as z.infer<typeof signupSchema>;
    const userId = req.user!.sub;

    const user = await prisma.user.findUnique({ where: { id: userId } });

    // Enforce Admin Judge Approval
    const effectiveRole = user?.role ?? req.user!.role;
    const isAuthorizedJudge = effectiveRole === 'JUDGE' || effectiveRole === 'ADMIN';
    const approved = role === 'JUDGE' ? isAuthorizedJudge : true;

    const event = await prisma.event.findUnique({ where: { id: eventId } });
    if (!event) throw new HttpError(404, 'Event not found');
    if (event.status !== 'OPEN') throw new HttpError(409, 'Signups are closed for this event');
    if (new Date() > event.signupClosesAt) throw new HttpError(409, 'Signup deadline has passed');

    let cleanedMembers: string[] = [];

    if (role === 'COMPETITOR') {
      // Enforce participationMode
      if (event.participationMode === 'INDIVIDUAL' && isTeam) {
        throw new HttpError(400, 'This event accepts individual entries only');
      }
      if (event.participationMode === 'TEAM' && !isTeam) {
        throw new HttpError(400, 'This event requires a team entry');
      }

      // Team validation
      if (isTeam) {
        if (!teamName || teamName.trim().length === 0) {
          throw new HttpError(400, 'Team name is required for team signups');
        }
        cleanedMembers = (teamMembers ?? []).map((m) => m.trim()).filter(Boolean);
        if (cleanedMembers.length > event.maxTeamSize) {
          throw new HttpError(400, `Team size exceeds maximum of ${event.maxTeamSize}`);
        }
      }

      // Time slot validation
      if (!timeSlotId) throw new HttpError(400, 'Competitors must choose a time slot');
      const slot = await prisma.timeSlot.findUnique({ where: { id: timeSlotId } });
      if (!slot || slot.eventId !== eventId) throw new HttpError(400, 'Invalid time slot');
      const taken = await prisma.signup.count({ where: { eventId, role: 'COMPETITOR', timeSlotId } });
      if (taken >= slot.capacity) throw new HttpError(409, 'That time slot is full');
    }

    const signup = await prisma.signup.create({
      data: {
        eventId,
        userId,
        role: role as SignupRole,
        timeSlotId: role === 'COMPETITOR' ? timeSlotId : null,
        isTeam: role === 'COMPETITOR' ? isTeam : false,
        teamName: role === 'COMPETITOR' && isTeam ? teamName : null,
        teamMembers: role === 'COMPETITOR' && isTeam ? cleanedMembers : [],
        chapter: chapter || user?.chapter || null,
        approved,
      },
    });

    // Fire-and-forget email; failures are logged, never thrown.
    if (user) {
      void sendSignupConfirmation({
        email: user.email,
        name: user.name,
        eventName: event.name,
        role: role === 'JUDGE' ? 'judge' : 'competitor',
      });
    }

    if (role === 'JUDGE' && !approved) {
      if (typeof prisma.user.update === 'function') {
        await prisma.user.update({ where: { id: userId }, data: { judgeRequested: true } }).catch(() => {});
      }
      const admins = typeof prisma.user.findMany === 'function' ? await prisma.user.findMany({ where: { role: 'ADMIN' }, select: { email: true } }).catch(() => []) : [];
      void sendJudgeApprovalRequest({ adminEmails: admins.map((a) => a.email), applicantName: user?.name ?? req.user!.name, applicantEmail: user?.email ?? req.user!.email, eventName: event.name });
    }

    res.status(201).json(signup);
  } catch (err) {
    // Prisma unique-constraint violation => double signup.
    if (err && typeof err === 'object' && 'code' in err && err.code === 'P2002') {
      next(new HttpError(409, 'You are already signed up for this role'));
      return;
    }
    next(err);
  }
});

// Approve a judge signup (admin).
signupRouter.post('/:id/approve', requireAuth, requireRole('ADMIN'), async (req, res, next) => {
  try {
    const id = Number(req.params.id);
    if (!Number.isInteger(id) || id <= 0) throw new HttpError(400, 'Invalid signup id');

    const signup = await prisma.signup.findUnique({
      where: { id },
      include: { user: { select: { id: true, name: true, email: true, role: true } }, event: { select: { id: true, name: true } } },
    });
    if (!signup) throw new HttpError(404, 'Signup not found');

    if (signup.role !== 'JUDGE') throw new HttpError(400, 'Only judge signups require authorization');

    await prisma.signup.update({
      where: { id },
      data: { approved: true },
    });

    if (signup.user.role !== 'ADMIN' && typeof prisma.user.update === 'function') {
      await prisma.user.update({
        where: { id: signup.userId },
        data: { role: 'JUDGE', judgeRequested: false },
      }).catch(() => {});
    }

    if (typeof prisma.signup.updateMany === 'function') {
      await prisma.signup.updateMany({
        where: { userId: signup.userId, approved: false },
        data: { approved: true },
      }).catch(() => {});
    }

    void sendJudgeAuthorizationDecision({
      email: signup.user.email,
      name: signup.user.name,
      approved: true,
      eventName: signup.event.name,
    });

    res.status(200).json(signup);
  } catch (err) {
    next(err);
  }
});

// Reject a judge signup (admin).
signupRouter.post('/:id/reject', requireAuth, requireRole('ADMIN'), async (req, res, next) => {
  try {
    const id = Number(req.params.id);
    if (!Number.isInteger(id) || id <= 0) throw new HttpError(400, 'Invalid signup id');

    const signup = await prisma.signup.findUnique({
      where: { id },
      include: { user: { select: { id: true, name: true, email: true } }, event: { select: { id: true, name: true } } },
    });
    if (!signup) throw new HttpError(404, 'Signup not found');

    if (signup.role !== 'JUDGE') throw new HttpError(400, 'Only judge signups can be rejected');

    await prisma.signup.delete({ where: { id } });

    if (typeof prisma.signup.count === 'function' && typeof prisma.user.update === 'function') {
      const pendingSignupsCount = await prisma.signup.count({ where: { userId: signup.userId, approved: false } }).catch(() => 0);
      if (pendingSignupsCount === 0) {
        await prisma.user.update({
          where: { id: signup.userId },
          data: { judgeRequested: false },
        }).catch(() => {});
      }
    }

    void sendJudgeAuthorizationDecision({
      email: signup.user.email,
      name: signup.user.name,
      approved: false,
      eventName: signup.event.name,
    });

    res.status(204).end();
  } catch (err) {
    next(err);
  }
});

// Export signups for an event as CSV (admin).
signupRouter.get('/event/:eventId/export.csv', requireAuth, requireRole('ADMIN'), async (req, res, next) => {
  try {
    const eventId = Number(req.params.eventId);
    if (!Number.isInteger(eventId) || eventId <= 0) throw new HttpError(400, 'Invalid event id');

    const event = await prisma.event.findUnique({ where: { id: eventId } });
    if (!event) throw new HttpError(404, 'Event not found');

    const signups = await prisma.signup.findMany({
      where: { eventId },
      include: { user: { select: { id: true, name: true, email: true, chapter: true } }, timeSlot: { select: { room: true, startsAt: true } } },
    });

    const rows = signups.map((signup) => [
      signup.role,
      signup.approved,
      signup.user.name,
      signup.user.email,
      signup.user.chapter,
      signup.isTeam ? 'Team' : 'Individual',
      signup.teamName,
      signup.teamMembers.join(', '),
      signup.timeSlot?.room,
      signup.timeSlot?.startsAt,
      signup.createdAt,
    ]);

    const csv = toCsv(['Role', 'Approved', 'Name', 'Email', 'Chapter', 'Entry Type', 'Team Name', 'Team Members', 'Room', 'Slot Start', 'Signed Up At'], rows);

    res.setHeader('Content-Type', 'text/csv; charset=utf-8');
    res.setHeader('Content-Disposition', `attachment; filename="signups-event-${eventId}.csv"`);
    res.send(csv);
  } catch (err) {
    next(err);
  }
});

// Cancel a signup (owner or admin).
signupRouter.delete('/:id', requireAuth, async (req, res, next) => {
  try {
    const id = Number(req.params.id);
    if (!Number.isInteger(id) || id <= 0) throw new HttpError(400, 'Invalid signup id');

    const signup = await prisma.signup.findUnique({
      where: { id },
      include: { event: true },
    });
    if (!signup) throw new HttpError(404, 'Signup not found');

    // Authorize: admin or the owner of the signup
    if (req.user!.role !== 'ADMIN' && signup.userId !== req.user!.sub) {
      throw new HttpError(403, 'You are not authorized to cancel this signup');
    }

    // Non-admins can only cancel while signups are open
    if (req.user!.role !== 'ADMIN' && signup.event.status !== 'OPEN') {
      throw new HttpError(409, 'Cannot cancel signup after signups have closed');
    }

    await prisma.signup.delete({ where: { id } });
    res.status(204).end();
  } catch (err) {
    next(err);
  }
});

// List signups for an event (admin/organizer view).
signupRouter.get('/event/:eventId', requireAuth, async (req, res, next) => {
  try {
    const signups = await prisma.signup.findMany({
      where: { eventId: Number(req.params.eventId) },
      include: { user: { select: { id: true, name: true, email: true } }, timeSlot: true },
      orderBy: { createdAt: 'asc' },
    });
    res.json(signups);
  } catch (err) {
    next(err);
  }
});

// My signups (current user).
signupRouter.get('/me', requireAuth, async (req, res, next) => {
  try {
    const signups = await prisma.signup.findMany({
      where: { userId: req.user!.sub },
      include: { event: true, timeSlot: true },
      orderBy: { createdAt: 'desc' },
    });
    res.json(signups);
  } catch (err) {
    next(err);
  }
});
