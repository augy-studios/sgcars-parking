import crypto from 'node:crypto';
import { createSigningKey } from '../../lib/uwu-request-signing-server.js';

const GUEST_TTL_MS = 10 * 60 * 1000;

export default async function handler(req, res) {
    const origin = req.headers.origin;
    if (origin) {
        const allowed = (process.env.ALLOWED_ORIGINS || '').split(',').map((o) => o.trim()).filter(Boolean);
        if (!allowed.includes(origin)) return res.status(403).json({ error: 'Origin not allowed' });
    }
    res.setHeader('Access-Control-Allow-Origin', origin || '*');
    res.setHeader('Access-Control-Allow-Methods', 'GET, OPTIONS');
    if (req.method === 'OPTIONS') return res.status(200).end();
    if (req.method !== 'GET') return res.status(405).json({ error: 'Method not allowed' });

    const appId = (req.query.app || 'unknown-app').toString();
    const sessionToken = crypto.randomUUID();

    try {
        const { signingKey, keyId } = await createSigningKey({
            sessionToken,
            isGuest: true,
            appId,
            ttlMs: GUEST_TTL_MS
        });
        return res.status(200).json({ key_id: keyId, signing_key: signingKey });
    } catch (err) {
        return res.status(500).json({ error: err.message });
    }
}
