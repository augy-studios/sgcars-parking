// Shared helpers for the Telegram sync endpoints.
//
// Files whose name starts with an underscore are not routed by Vercel, so
// this module is importable but never reachable over HTTP.
//
// Every call uses the service role key, which bypasses row level security.
// Nothing in here may ever be shipped to the browser.

const BASE_URL = (process.env.SUPABASE_URL || '').replace(/\/$/, '');
const SERVICE_KEY = process.env.SUPABASE_SERVICE_KEY || '';

export const TABLES = {
    linkTokens: 'sgcarpark_link_tokens',
    links: 'sgcarpark_links',
    favourites: 'sgcarpark_favourites',
    backupCodes: 'sgcarpark_backup_codes',
    backupRequests: 'sgcarpark_backup_requests',
    recoveryAttempts: 'sgcarpark_recovery_attempts',
    notifications: 'sgcarpark_bot_notifications',
};

export function isConfigured() {
    return Boolean(BASE_URL && SERVICE_KEY);
}

export async function sb(method, table, { params = {}, body, prefer } = {}) {
    if (!isConfigured()) {
        throw new HttpError(503, 'Favourites sync is not configured on this deployment');
    }
    const url = new URL(`${BASE_URL}/rest/v1/${table}`);
    for (const [key, value] of Object.entries(params)) {
        if (value !== undefined && value !== null) url.searchParams.set(key, value);
    }

    const headers = {
        apikey: SERVICE_KEY,
        Authorization: `Bearer ${SERVICE_KEY}`,
        'Content-Type': 'application/json',
    };
    if (prefer) headers.Prefer = prefer;

    const response = await fetch(url, {
        method,
        headers,
        body: body === undefined ? undefined : JSON.stringify(body),
    });

    if (!response.ok) {
        const detail = await response.text();
        console.error(`Supabase ${method} ${table} ${response.status}: ${detail.slice(0, 300)}`);
        throw new HttpError(502, 'The sync service rejected that request');
    }

    const text = await response.text();
    if (!text) return [];
    const parsed = JSON.parse(text);
    return Array.isArray(parsed) ? parsed : [parsed];
}

export class HttpError extends Error {
    constructor(status, message) {
        super(message);
        this.status = status;
    }
}

// ── request plumbing ────────────────────────────────────────────────────────

export function methodGuard(req, res, allowed) {
    res.setHeader('Cache-Control', 'no-store');
    res.setHeader('Vary', 'Origin');
    if (req.method === 'OPTIONS') {
        res.setHeader('Allow', allowed.join(', '));
        res.status(204).end();
        return false;
    }
    if (!allowed.includes(req.method)) {
        res.setHeader('Allow', allowed.join(', '));
        res.status(405).json({ error: 'Method not allowed' });
        return false;
    }
    // These endpoints carry a session id, so keep them same origin only.
    const origin = req.headers.origin;
    if (origin && req.method !== 'GET') {
        let originHost;
        try {
            originHost = new URL(origin).host;
        } catch {
            originHost = null;
        }
        if (originHost && originHost !== req.headers.host) {
            res.status(403).json({ error: 'Cross origin requests are not allowed' });
            return false;
        }
    }
    return true;
}

export async function readBody(req) {
    if (req.body && typeof req.body === 'object') return req.body;
    if (typeof req.body === 'string' && req.body) {
        try {
            return JSON.parse(req.body);
        } catch {
            throw new HttpError(400, 'The request body is not valid JSON');
        }
    }
    const chunks = [];
    for await (const chunk of req) chunks.push(chunk);
    if (!chunks.length) return {};
    try {
        return JSON.parse(Buffer.concat(chunks).toString('utf8'));
    } catch {
        throw new HttpError(400, 'The request body is not valid JSON');
    }
}

export function fail(res, error) {
    if (error instanceof HttpError) {
        res.status(error.status).json({ error: error.message });
        return;
    }
    console.error(error);
    res.status(500).json({ error: 'Something went wrong' });
}

// ── validation ──────────────────────────────────────────────────────────────

const SESSION_PATTERN = /^[A-Za-z0-9_-]{16,128}$/;

export function requireSessionId(value) {
    const session = String(value || '').trim();
    if (!SESSION_PATTERN.test(session)) {
        throw new HttpError(400, 'A valid session id is required');
    }
    return session;
}

export function cleanFavourite(item) {
    if (!item || typeof item !== 'object') return null;
    const carparkId = String(item.carpark_id || item.carparkId || '')
        .trim().toUpperCase().slice(0, 32);
    if (!carparkId) return null;
    const lotType = (String(item.lot_type || item.lotType || 'C')
        .trim().toUpperCase().slice(0, 2)) || 'C';
    const text = (value) => {
        const clean = String(value || '').trim().slice(0, 120);
        return clean || null;
    };
    return {
        carpark_id: carparkId,
        lot_type: lotType,
        agency: text(item.agency),
        development: text(item.development),
    };
}

export function cleanFavourites(list, cap = 300) {
    if (!Array.isArray(list)) return [];
    const seen = new Set();
    const out = [];
    for (const raw of list) {
        const item = cleanFavourite(raw);
        if (!item) continue;
        const key = `${item.carpark_id}:${item.lot_type}`;
        if (seen.has(key)) continue;
        seen.add(key);
        out.push(item);
        if (out.length >= cap) break;
    }
    return out;
}

export function nowIso() {
    return new Date().toISOString();
}

export function minutesFromNow(minutes) {
    return new Date(Date.now() + minutes * 60_000).toISOString();
}

// ── shared lookups ──────────────────────────────────────────────────────────

export async function linkForSession(sessionId) {
    const rows = await sb('GET', TABLES.links, {
        params: { select: '*', session_id: `eq.${sessionId}` },
    });
    return rows[0] || null;
}

export async function requireLink(sessionId) {
    const link = await linkForSession(sessionId);
    if (!link) {
        throw new HttpError(404, 'This browser is not linked to Telegram');
    }
    return link;
}

export async function favouritesFor(telegramUserId) {
    return sb('GET', TABLES.favourites, {
        params: {
            select: 'carpark_id,lot_type,agency,development,created_at',
            telegram_user_id: `eq.${telegramUserId}`,
            order: 'created_at.asc',
        },
    });
}

export async function touchSession(sessionId) {
    try {
        await sb('PATCH', TABLES.links, {
            params: { session_id: `eq.${sessionId}` },
            body: { last_seen_at: nowIso() },
            prefer: 'return=minimal',
        });
    } catch (error) {
        console.error('Could not touch session', error);
    }
}

export async function notifyBot(telegramUserId, kind, payload = {}) {
    try {
        await sb('POST', TABLES.notifications, {
            body: { telegram_user_id: telegramUserId, kind, payload },
            prefer: 'return=minimal',
        });
    } catch (error) {
        console.error('Could not queue a bot notification', error);
    }
}
