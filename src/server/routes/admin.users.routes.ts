import { Router } from 'express';
import { z } from 'zod';
import { prisma } from '../prisma.js';
import { requireAuth } from '../auth/session.js';
import { requireRole } from '../auth/roles.js';
import { validateBody } from '../middleware/validate.js';
import { HttpError } from '../middleware/error.js';
import { sendJudgeAuthorizationDecision } from '../services/notification.service.js';
import type { Role } from '@prisma/client';

export const adminUsersRouter = Router();

// All routes on this router require an authenticated ADMIN.
adminUsersRouter.use(requireAuth, requireRole('ADMIN'));

const userSelect = {
  id: true,
  email: true,
  name: true,
  role: true,
  judgeRequested: true,
  chapter: true,
  createdAt: true,
} as const;

// GET / — list users, optionally filtered to pending judge requests.
adminUsersRouter.get('/', async (req, res, next) => {
  try {
    const pendingJudges = req.query.pendingJudges === 'true';

    const where = pendingJudges ? { judgeRequested: true } : undefined;

    const users = await prisma.user.findMany({
      where,
      select: userSelect,
      orderBy: [{ judgeRequested: 'desc' }, { createdAt: 'desc' }],
    });

    res.json(users);
  } catch (err) {
    next(err);
  }
});

// POST /:id/approve-judge — promote a pending judge request to JUDGE role.
adminUsersRouter.post('/:id/approve-judge', async (req, res, next) => {
  try {
    const id = Number(req.params.id);
    if (!Number.isInteger(id) || id <= 0) throw new HttpError(400, 'Invalid user id');

    const user = await prisma.user.findUnique({ where: { id } });
    if (!user) throw new HttpError(404, 'User not found');

    let updated;
    if (user.role === 'ADMIN') {
      // Do not downgrade an admin; just clear the pending flag.
      updated = await prisma.user.update({
        where: { id },
        data: { judgeRequested: false },
        select: userSelect,
      });
    } else {
      updated = await prisma.user.update({
        where: { id },
        data: { role: 'JUDGE' as Role, judgeRequested: false },
        select: userSelect,
      });
    }

    if (prisma.signup && typeof prisma.signup.updateMany === 'function') {
      await prisma.signup.updateMany({
        where: { userId: id, role: 'JUDGE', approved: false },
        data: { approved: true },
      });
    }

    void sendJudgeAuthorizationDecision({ email: updated.email, name: updated.name, approved: true });

    res.json(updated);
  } catch (err) {
    next(err);
  }
});

// POST /:id/reject-judge — clear the pending judge request without changing role.
adminUsersRouter.post('/:id/reject-judge', async (req, res, next) => {
  try {
    const id = Number(req.params.id);
    if (!Number.isInteger(id) || id <= 0) throw new HttpError(400, 'Invalid user id');

    const user = await prisma.user.findUnique({ where: { id } });
    if (!user) throw new HttpError(404, 'User not found');

    const updated = await prisma.user.update({
      where: { id },
      data: { judgeRequested: false },
      select: userSelect,
    });

    void sendJudgeAuthorizationDecision({ email: updated.email, name: updated.name, approved: false });

    res.json(updated);
  } catch (err) {
    next(err);
  }
});

// PATCH /:id/role — change a user's role.
const patchRoleSchema = z.object({
  role: z.enum(['ADMIN', 'JUDGE', 'COMPETITOR', 'CHECKIN']),
});

adminUsersRouter.patch('/:id/role', validateBody(patchRoleSchema), async (req, res, next) => {
  try {
    const id = Number(req.params.id);
    if (!Number.isInteger(id) || id <= 0) throw new HttpError(400, 'Invalid user id');

    const { role } = req.body as z.infer<typeof patchRoleSchema>;

    // Prevent an admin from demoting their own account.
    if (id === req.user!.sub && role !== 'ADMIN') {
      throw new HttpError(400, 'Cannot demote your own admin account');
    }

    const user = await prisma.user.findUnique({ where: { id } });
    if (!user) throw new HttpError(404, 'User not found');

    const updated = await prisma.user.update({
      where: { id },
      data: {
        role: role as Role,
        judgeRequested: role === 'JUDGE' || role === 'ADMIN' ? false : user.judgeRequested,
      },
      select: userSelect,
    });

    res.json(updated);
  } catch (err) {
    next(err);
  }
});

