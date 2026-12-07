import { Router } from 'express';
import { z } from 'zod';
import { prisma } from '../prisma.js';
import { requireAuth } from '../auth/session.js';
import { requireRole } from '../auth/roles.js';
import { validateBody } from '../middleware/validate.js';
import { HttpError } from '../middleware/error.js';

export const eventRouter = Router();

const criterionSchema = z.object({
  name: z.string().min(1),
  maxScore: z.number().positive(),
  weight: z.number().min(0),
});

const timeSlotSchema = z.object({
  startsAt: z.string().datetime(),
  endsAt: z.string().datetime(),
  capacity: z.number().int().positive().default(1),
  room: z.string().min(1).default('Main'),
});

const createEventSchema = z.object({
  name: z.string().min(1),
  description: z.string().default(''),
  location: z.string().default(''),
  startsAt: z.string().datetime(),
  endsAt: z.string().datetime(),
  signupClosesAt: z.string().datetime(),
  participationMode: z.enum(['INDIVIDUAL', 'TEAM', 'BOTH']).default('BOTH'),
  maxTeamSize: z.number().int().min(1).max(20).default(4),
  rubric: z.array(criterionSchema).min(1),
  timeSlots: z.array(timeSlotSchema).min(1),
});

const updateEventSchema = z.object({
  name: z.string().min(1).optional(),
  description: z.string().optional(),
  location: z.string().optional(),
  startsAt: z.string().datetime().optional(),
  endsAt: z.string().datetime().optional(),
  signupClosesAt: z.string().datetime().optional(),
  participationMode: z.enum(['INDIVIDUAL', 'TEAM', 'BOTH']).optional(),
  maxTeamSize: z.number().int().min(1).max(20).optional(),
  status: z.enum(['OPEN', 'CLOSED', 'ASSIGNED', 'SCORED', 'FINALIZED']).optional(),
});

// List all events (any authenticated user).
eventRouter.get('/', requireAuth, async (_req, res, next) => {
  try {
    const events = await prisma.event.findMany({
      orderBy: { startsAt: 'asc' },
      include: { _count: { select: { signups: true } } },
    });
    res.json(events);
  } catch (err) {
    next(err);
  }
});

eventRouter.get('/:id', requireAuth, async (req, res, next) => {
  try {
    const event = await prisma.event.findUnique({
      where: { id: Number(req.params.id) },
      include: { rubric: true, timeSlots: { orderBy: { startsAt: 'asc' } } },
    });
    if (!event) throw new HttpError(404, 'Event not found');
    res.json(event);
  } catch (err) {
    next(err);
  }
});

// Create an event with rubric + time slots (admin only).
eventRouter.post('/', requireAuth, requireRole('ADMIN'), validateBody(createEventSchema), async (req, res, next) => {
  try {
    const { rubric, timeSlots, startsAt, endsAt, signupClosesAt, ...rest } = req.body as z.infer<
      typeof createEventSchema
    >;
    const event = await prisma.event.create({
      data: {
        ...rest,
        startsAt: new Date(startsAt),
        endsAt: new Date(endsAt),
        signupClosesAt: new Date(signupClosesAt),
        rubric: { create: { criteria: rubric } },
        timeSlots: {
          create: timeSlots.map((s) => ({
            startsAt: new Date(s.startsAt),
            endsAt: new Date(s.endsAt),
            capacity: s.capacity,
            room: s.room,
          })),
        },
      },
      include: { rubric: true, timeSlots: true },
    });
    res.status(201).json(event);
  } catch (err) {
    next(err);
  }
});

// Close signups for an event (admin only).
eventRouter.patch('/:id/close', requireAuth, requireRole('ADMIN'), async (req, res, next) => {
  try {
    const event = await prisma.event.update({
      where: { id: Number(req.params.id) },
      data: { status: 'CLOSED' },
    });
    res.json(event);
  } catch (err) {
    next(err);
  }
});

// Partial update an event (admin only).
eventRouter.patch('/:id', requireAuth, requireRole('ADMIN'), validateBody(updateEventSchema), async (req, res, next) => {
  try {
    const id = Number(req.params.id);
    if (!Number.isInteger(id)) throw new HttpError(400, 'Invalid event id');

    const existing = await prisma.event.findUnique({ where: { id } });
    if (!existing) throw new HttpError(404, 'Event not found');

    const body = req.body as z.infer<typeof updateEventSchema>;
    const data: Record<string, unknown> = {};

    if (body.name !== undefined) data.name = body.name;
    if (body.description !== undefined) data.description = body.description;
    if (body.location !== undefined) data.location = body.location;
    if (body.startsAt !== undefined) data.startsAt = new Date(body.startsAt);
    if (body.endsAt !== undefined) data.endsAt = new Date(body.endsAt);
    if (body.signupClosesAt !== undefined) data.signupClosesAt = new Date(body.signupClosesAt);
    if (body.participationMode !== undefined) data.participationMode = body.participationMode;
    if (body.maxTeamSize !== undefined) data.maxTeamSize = body.maxTeamSize;
    if (body.status !== undefined) data.status = body.status;

    const event = await prisma.event.update({
      where: { id },
      data,
      include: { rubric: true, timeSlots: true },
    });
    res.json(event);
  } catch (err) {
    next(err);
  }
});

// Delete an event (admin only).
eventRouter.delete('/:id', requireAuth, requireRole('ADMIN'), async (req, res, next) => {
  try {
    const id = Number(req.params.id);
    if (!Number.isInteger(id)) throw new HttpError(400, 'Invalid event id');

    const existing = await prisma.event.findUnique({ where: { id } });
    if (!existing) throw new HttpError(404, 'Event not found');

    await prisma.event.delete({ where: { id } });
    res.status(204).end();
  } catch (err) {
    next(err);
  }
});

export type CreateEventInput = z.infer<typeof createEventSchema>;
