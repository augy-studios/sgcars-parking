// GET /api/backup-status?request_id=...&session_id=...
//
// The page polls this while the owner decides in Telegram. When the answer
// is yes, the codes come back exactly once and are wiped from the row in the
// same breath, so a second poll returns nothing but the delivered status.

import {
    TABLES, HttpError, fail, methodGuard, nowIso, requireSessionId, sb,
} from './_supabase.js';

const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export default async function handler(req, res) {
    if (!methodGuard(req, res, ['GET'])) return;

    try {
        const sessionId = requireSessionId(req.query.session_id);
        const requestId = String(req.query.request_id || '').trim();
        if (!UUID_PATTERN.test(requestId)) {
            throw new HttpError(400, 'A valid request id is required');
        }

        const rows = await sb('GET', TABLES.backupRequests, {
            params: {
                select: '*',
                id: `eq.${requestId}`,
                session_id: `eq.${sessionId}`,
            },
        });
        const request = rows[0];
        if (!request) throw new HttpError(404, 'That request no longer exists');

        if (request.status !== 'approved') {
            res.status(200).json({ status: request.status });
            return;
        }

        const expired = request.codes_expire_at
            && new Date(request.codes_expire_at).getTime() < Date.now();
        if (expired || !Array.isArray(request.codes) || !request.codes.length) {
            res.status(200).json({ status: 'expired' });
            return;
        }

        // Hand the codes over and clear them in one shot.
        const claimed = await sb('PATCH', TABLES.backupRequests, {
            params: { id: `eq.${requestId}`, status: 'eq.approved' },
            body: { status: 'delivered', codes: null, resolved_at: nowIso() },
            prefer: 'return=representation',
        });
        if (!claimed.length) {
            res.status(200).json({ status: 'delivered' });
            return;
        }

        res.status(200).json({ status: 'approved', codes: request.codes });
    } catch (error) {
        fail(res, error);
    }
}
