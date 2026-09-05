// POST /api/backup-request
// Body: { session_id }
//
// Opens an approval request. Nothing is generated here. The bot polls for
// pending rows, asks the owner in Telegram, and only writes codes once the
// owner has tapped Approve.

import {
    TABLES, fail, methodGuard, minutesFromNow, nowIso, readBody, requireLink,
    requireSessionId, sb,
} from './_supabase.js';

const REQUEST_TTL_MINUTES = 10;

export default async function handler(req, res) {
    if (!methodGuard(req, res, ['POST'])) return;

    try {
        const body = await readBody(req);
        const sessionId = requireSessionId(body.session_id);
        const link = await requireLink(sessionId);

        // Reuse a request that is still open so a double tap does not spam
        // the owner with two approval messages.
        const open = await sb('GET', TABLES.backupRequests, {
            params: {
                select: 'id,expires_at',
                session_id: `eq.${sessionId}`,
                status: 'eq.pending',
                expires_at: `gt.${nowIso()}`,
                order: 'created_at.desc',
                limit: '1',
            },
        });
        if (open.length) {
            res.status(200).json({
                request_id: open[0].id,
                expires_at: open[0].expires_at,
                reused: true,
            });
            return;
        }

        const created = await sb('POST', TABLES.backupRequests, {
            body: {
                session_id: sessionId,
                telegram_user_id: link.telegram_user_id,
                status: 'pending',
                expires_at: minutesFromNow(REQUEST_TTL_MINUTES),
            },
            prefer: 'return=representation',
        });

        res.status(201).json({
            request_id: created[0].id,
            expires_at: created[0].expires_at,
            reused: false,
        });
    } catch (error) {
        fail(res, error);
    }
}
