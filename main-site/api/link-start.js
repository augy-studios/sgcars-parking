// POST /api/link-start
// Body: { session_id, favourites?, label? }
// Returns a one time deep link the browser sends the user to.

import { randomBytes } from 'node:crypto';
import {
    TABLES, cleanFavourites, fail, methodGuard, minutesFromNow, readBody,
    requireSessionId, sb,
} from './_supabase.js';

const BOT_USERNAME = (process.env.TELEGRAM_BOT_USERNAME || 'uwusgcarpark_bot')
    .replace(/^@/, '');
const TOKEN_TTL_MINUTES = 15;

function newToken() {
    return randomBytes(24).toString('base64url');
}

export default async function handler(req, res) {
    if (!methodGuard(req, res, ['POST'])) return;

    try {
        const body = await readBody(req);
        const sessionId = requireSessionId(body.session_id);
        const favourites = cleanFavourites(body.favourites);
        const label = String(body.label || '').trim().slice(0, 60) || null;
        const token = newToken();
        const expiresAt = minutesFromNow(TOKEN_TTL_MINUTES);

        // Drop any token this browser was still holding so only the newest works.
        await sb('DELETE', TABLES.linkTokens, {
            params: { session_id: `eq.${sessionId}`, consumed_at: 'is.null' },
            prefer: 'return=minimal',
        });

        await sb('POST', TABLES.linkTokens, {
            body: {
                token,
                session_id: sessionId,
                label,
                pending_favourites: favourites,
                expires_at: expiresAt,
            },
            prefer: 'return=minimal',
        });

        res.status(200).json({
            url: `https://t.me/${BOT_USERNAME}?start=${token}`,
            expires_at: expiresAt,
            carried_favourites: favourites.length,
        });
    } catch (error) {
        fail(res, error);
    }
}
