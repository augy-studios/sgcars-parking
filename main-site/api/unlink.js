// POST /api/unlink
// Body: { session_id }
// Detaches just this browser. The favourites stay on the server for the
// other linked devices, and come back in the response so this browser can
// keep them in local storage.

import {
    TABLES, fail, favouritesFor, linkForSession, methodGuard, notifyBot,
    readBody, requireSessionId, sb,
} from './_supabase.js';

export default async function handler(req, res) {
    if (!methodGuard(req, res, ['POST'])) return;

    try {
        const body = await readBody(req);
        const sessionId = requireSessionId(body.session_id);
        const link = await linkForSession(sessionId);
        if (!link) {
            res.status(200).json({ unlinked: false, favourites: [] });
            return;
        }

        const favourites = await favouritesFor(link.telegram_user_id);
        await sb('DELETE', TABLES.links, {
            params: { session_id: `eq.${sessionId}` },
            prefer: 'return=minimal',
        });
        await notifyBot(link.telegram_user_id, 'session_unlinked', {
            session_id: sessionId,
        });

        res.status(200).json({ unlinked: true, favourites });
    } catch (error) {
        fail(res, error);
    }
}
