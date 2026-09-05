// POST /api/recover
// Body: { session_id, code }
//
// The way back in when Telegram is out of reach. A valid backup code
// attaches this browser to the favourites it belongs to. Each code works
// once, and the owner is told in Telegram that it happened.

import { normalise, split, verifySecret } from './_codes.js';
import {
    TABLES, HttpError, fail, favouritesFor, methodGuard, notifyBot, nowIso,
    readBody, requireSessionId, sb,
} from './_supabase.js';

const MAX_ATTEMPTS_PER_HOUR = 8;

async function recordAttempt(sessionId, selector, success) {
    try {
        await sb('POST', TABLES.recoveryAttempts, {
            body: { session_id: sessionId, selector, success },
            prefer: 'return=minimal',
        });
    } catch (error) {
        console.error('Could not record a recovery attempt', error);
    }
}

export default async function handler(req, res) {
    if (!methodGuard(req, res, ['POST'])) return;

    try {
        const body = await readBody(req);
        const sessionId = requireSessionId(body.session_id);

        const since = new Date(Date.now() - 60 * 60_000).toISOString();
        const recent = await sb('GET', TABLES.recoveryAttempts, {
            params: {
                select: 'id',
                session_id: `eq.${sessionId}`,
                attempted_at: `gt.${since}`,
                limit: String(MAX_ATTEMPTS_PER_HOUR + 1),
            },
        });
        if (recent.length >= MAX_ATTEMPTS_PER_HOUR) {
            throw new HttpError(429, 'Too many tries. Please wait an hour and try again');
        }

        const code = normalise(body.code);
        if (!code) {
            await recordAttempt(sessionId, null, false);
            throw new HttpError(400, 'That does not look like a backup code');
        }

        const { selector, secret } = split(code);
        const rows = await sb('GET', TABLES.backupCodes, {
            params: {
                select: '*',
                selector: `eq.${selector}`,
                used_at: 'is.null',
            },
        });
        const record = rows[0];
        const ok = record ? await verifySecret(secret, record.verifier_hash) : false;
        if (!ok) {
            await recordAttempt(sessionId, selector, false);
            throw new HttpError(401, 'That code is not valid or has been used already');
        }

        const spent = await sb('PATCH', TABLES.backupCodes, {
            params: { id: `eq.${record.id}`, used_at: 'is.null' },
            body: { used_at: nowIso(), used_by_session: sessionId },
            prefer: 'return=representation',
        });
        if (!spent.length) {
            await recordAttempt(sessionId, selector, false);
            throw new HttpError(409, 'That code was just used somewhere else');
        }

        await sb('POST', TABLES.links, {
            body: {
                session_id: sessionId,
                telegram_user_id: record.telegram_user_id,
                linked_at: nowIso(),
                last_seen_at: nowIso(),
                label: 'Recovered with a backup code',
            },
            prefer: 'resolution=merge-duplicates,return=minimal',
        });

        const remaining = await sb('GET', TABLES.backupCodes, {
            params: {
                select: 'id',
                telegram_user_id: `eq.${record.telegram_user_id}`,
                used_at: 'is.null',
            },
        });

        await recordAttempt(sessionId, selector, true);
        await notifyBot(record.telegram_user_id, 'backup_code_used', {
            session_id: sessionId,
            remaining: remaining.length,
        });

        res.status(200).json({
            linked: true,
            remaining_codes: remaining.length,
            favourites: await favouritesFor(record.telegram_user_id),
        });
    } catch (error) {
        fail(res, error);
    }
}
