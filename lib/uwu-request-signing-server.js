// Shared server-side request signing helpers for UwU Apps PWAs (Vercel functions).
import crypto from 'node:crypto';

const SUPABASE_URL = process.env.SUPABASE_URL;
const SUPABASE_SERVICE_KEY = process.env.SUPABASE_SERVICE_KEY;
const TS_WINDOW_MS = 30 * 1000;

function hmacHex(key, message) {
    return crypto.createHmac('sha256', key).update(message).digest('hex');
}

function timingSafeEqualHex(a, b) {
    const bufA = Buffer.from(a, 'utf8');
    const bufB = Buffer.from(b, 'utf8');
    if (bufA.length !== bufB.length) return false;
    return crypto.timingSafeEqual(bufA, bufB);
}

async function sbRequest(path, options) {
    return fetch(`${SUPABASE_URL}/rest/v1/${path}`, Object.assign({}, options, {
        headers: Object.assign({
            apikey: SUPABASE_SERVICE_KEY,
            Authorization: `Bearer ${SUPABASE_SERVICE_KEY}`,
            'Content-Type': 'application/json'
        }, (options && options.headers) || {})
    }));
}

// Vercel sets req.body = {} for GET/DELETE even with no body sent - treat that as no body.
function getBodyString(req) {
    if (!req.body) return null;
    if (typeof req.body === 'string') return req.body === '' ? null : req.body;
    if (Object.keys(req.body).length === 0) return null;
    return JSON.stringify(req.body);
}

export async function createSigningKey({ sessionToken, isGuest, appId, ttlMs }) {
    const signingKey = crypto.randomBytes(32).toString('hex');
    const expiresAt = new Date(Date.now() + ttlMs).toISOString();
    const res = await sbRequest('uwu_signing_keys', {
        method: 'POST',
        headers: { Prefer: 'return=minimal' },
        body: JSON.stringify({
            session_token: sessionToken,
            signing_key: signingKey,
            is_guest: !!isGuest,
            app_id: appId,
            expires_at: expiresAt
        })
    });
    if (!res.ok) throw new Error('Failed to create signing key');
    return { signingKey, keyId: sessionToken, expiresAt };
}

export async function verifySignedRequest(req) {
    const token = req.headers['x-request-token'];
    const ts = req.headers['x-request-ts'];
    const authHeader = req.headers['authorization'] || '';
    const keyId = req.headers['x-key-id'] || authHeader.replace(/^Bearer\s+/i, '');

    if (!token || !ts || !keyId) return { valid: false, reason: 'missing signing headers' };

    const tsNum = Number(ts);
    if (!Number.isFinite(tsNum) || Math.abs(Date.now() - tsNum) > TS_WINDOW_MS) {
        return { valid: false, reason: 'timestamp out of range' };
    }

    const keyRes = await sbRequest(
        `uwu_signing_keys?session_token=eq.${encodeURIComponent(keyId)}&select=signing_key,expires_at`
    );
    if (!keyRes.ok) return { valid: false, reason: 'signing key lookup failed' };
    const keyRows = await keyRes.json();
    const keyRow = keyRows[0];
    if (!keyRow) return { valid: false, reason: 'unknown signing key' };
    if (new Date(keyRow.expires_at).getTime() < Date.now()) return { valid: false, reason: 'signing key expired' };

    const signingKey = keyRow.signing_key;
    const bodyStr = getBodyString(req);
    const bodyHash = bodyStr === null ? 'empty' : hmacHex(signingKey, bodyStr);

    const method = req.method.toUpperCase();
    const path = (req.url || '').split('?')[0];
    const message = `${ts}:${method}:${path}:${bodyHash}`;
    const expectedToken = hmacHex(signingKey, message);

    if (!timingSafeEqualHex(token, expectedToken)) return { valid: false, reason: 'signature mismatch' };

    const usedRes = await sbRequest(`uwu_used_request_tokens?token=eq.${encodeURIComponent(token)}&select=token`);
    if (usedRes.ok) {
        const usedRows = await usedRes.json();
        if (usedRows.length) return { valid: false, reason: 'replayed token' };
    }

    await sbRequest('uwu_used_request_tokens', {
        method: 'POST',
        headers: { Prefer: 'return=minimal' },
        body: JSON.stringify({ token, session_token: keyId, used_at: new Date().toISOString() })
    });

    return { valid: true, reason: 'ok' };
}
