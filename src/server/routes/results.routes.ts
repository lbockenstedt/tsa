import { Router } from 'express';
import { prisma } from '../prisma.js';
import { requireAuth } from '../auth/session.js';
import { requireRole } from '../auth/roles.js';
import { HttpError } from '../middleware/error.js';
import { runResults } from '../services/results.service.js';
import { toCsv } from '../utils/csv.js';

export const resultsRouter = Router();

// Compute & persist results for an event (admin only). Returns ranked results.
resultsRouter.post('/event/:eventId/compute', requireAuth, requireRole('ADMIN'), async (req, res, next) => {
  try {
    const results = await runResults(Number(req.params.eventId));
    res.json(results);
  } catch (err) {
    next(err);
  }
});

// View published results for an event (any authenticated user).
resultsRouter.get('/event/:eventId', requireAuth, async (req, res, next) => {
  try {
    const event = await prisma.event.findUnique({ where: { id: Number(req.params.eventId) } });
    if (!event) throw new HttpError(404, 'Event not found');
    const results = await prisma.result.findMany({
      where: { eventId: event.id },
      include: { competitor: { select: { id: true, name: true } } },
      orderBy: { rank: 'asc' },
    });

    const signups = await prisma.signup.findMany({
      where: { eventId: event.id, role: 'COMPETITOR' },
      select: { userId: true, isTeam: true, teamName: true, teamMembers: true, chapter: true },
    });

    const signupMap = new Map(signups.map((signup) => [signup.userId, signup]));

    const enrichedResults = results.map((r) => ({
      ...r,
      signup: signupMap.get(r.competitorUserId) ?? null,
    }));

    res.json(enrichedResults);
  } catch (err) {
    next(err);
  }
});

// Export results for an event as CSV (admin only).
resultsRouter.get('/event/:eventId/export.csv', requireAuth, requireRole('ADMIN'), async (req, res, next) => {
  try {
    const eventId = Number(req.params.eventId);
    if (isNaN(eventId)) throw new HttpError(400, 'Invalid event ID');

    const event = await prisma.event.findUnique({ where: { id: eventId } });
    if (!event) throw new HttpError(404, 'Event not found');

    const results = await prisma.result.findMany({
      where: { eventId: event.id },
      include: { competitor: { select: { id: true, name: true } } },
      orderBy: { rank: 'asc' },
    });

    const signups = await prisma.signup.findMany({
      where: { eventId: event.id, role: 'COMPETITOR' },
      select: { userId: true, isTeam: true, teamName: true, teamMembers: true, chapter: true },
    });

    const signupMap = new Map(signups.map((signup) => [signup.userId, signup]));

    const enrichedResults = results.map((r) => ({
      ...r,
      signup: signupMap.get(r.competitorUserId) ?? null,
    }));

    const headers = ['Rank', 'Entry Type', 'Team Name', 'Competitor', 'Chapter', 'Team Members', 'Total Score'];
    const rows = enrichedResults.map((r) => [
      r.rank,
      r.signup?.isTeam ? 'Team' : 'Individual',
      r.signup?.teamName || '',
      r.competitor.name,
      r.signup?.chapter || '',
      r.signup?.teamMembers ? r.signup.teamMembers.join('; ') : '',
      r.totalScore,
    ]);

    const csv = toCsv(headers, rows);

    res.setHeader('Content-Type', 'text/csv; charset=utf-8');
    res.setHeader('Content-Disposition', `attachment; filename="results-event-${eventId}.csv"`);
    res.send(csv);
  } catch (err) {
    next(err);
  }
});
