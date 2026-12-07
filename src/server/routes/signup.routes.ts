import { Router } from 'express';
import { z } from 'zod';
import { prisma } from '../prisma.js';
import { requireAuth } from '../auth/session.js';
import { validateBody } from '../middleware/validate.js';
import { HttpError } from '../middleware/error.js';
import { sendSignupConfirmation } from '../services/notification.service.js';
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
    if (role === 'JUDGE') {
      const effectiveRole = user?.role ?? req.user!.role;
      if (effectiveRole !== 'JUDGE' && effectiveRole !== 'ADMIN') {
        throw new HttpError(403, 'Judge approval from an administrator is required before signing up to judge');
      }
    }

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
