// GET /api/link-status?session_id=...
// The browser polls this while the user is away in Telegram, then keeps
// using it on load to decide between synced mode and local storage mode.

import {
    fail, favouritesFor, linkForSession, methodGuard, requireSessionId,
    touchSession,
} from './_supabase.js';

export default async function handler(req, res) {
    if (!methodGuard(req, res, ['GET'])) return;

    try {
        const sessionId = requireSessionId(req.query.session_id);
        const link = await linkForSession(sessionId);
        if (!link) {
            res.status(200).json({ linked: false });
            return;
        }

        const favourites = await favouritesFor(link.telegram_user_id);
        await touchSession(sessionId);

        res.status(200).json({
            linked: true,
            linked_at: link.linked_at,
            favourites,
        });
    } catch (error) {
        fail(res, error);
    }
}
