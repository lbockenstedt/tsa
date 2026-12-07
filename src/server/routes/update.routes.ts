import { Router } from 'express';
import { requireAuth } from '../auth/session.js';
import { requireRole } from '../auth/roles.js';
import { getUpdateStatus, triggerUpdate } from '../services/update.service.js';

export const updateRouter = Router();

// GET /api/admin/update/status – admin only
updateRouter.get('/status', requireAuth, requireRole('ADMIN'), (_req, res) => {
  try {
    const status = getUpdateStatus();
    res.json(status);
  } catch (err) {
    res.status(500).json({ error: (err as Error).message });
  }
});

// POST /api/admin/update/apply – admin only
updateRouter.post('/apply', requireAuth, requireRole('ADMIN'), (req, res) => {
  const force = req.body?.force === true;
  try {
    const result = triggerUpdate(force);
    if (!result.ok) {
      res.status(500).json(result);
      return;
    }
    res.json(result);
  } catch (err) {
    res.status(500).json({ error: (err as Error).message });
  }
});
