// /api/favourites
//
//   GET    ?session_id=...            list the synced favourites
//   POST   { session_id, favourite }  add one
//   PUT    { session_id, favourites } merge a whole list in, no duplicates
//   DELETE { session_id, carpark_id, lot_type }
//
// Only a linked browser reaches this. An unlinked one keeps its favourites
// in local storage and never calls here.

import {
    TABLES, cleanFavourite, cleanFavourites, fail, favouritesFor, HttpError,
    methodGuard, readBody, requireLink, requireSessionId, sb, touchSession,
} from './_supabase.js';

export default async function handler(req, res) {
    if (!methodGuard(req, res, ['GET', 'POST', 'PUT', 'DELETE'])) return;

    try {
        const body = req.method === 'GET' ? {} : await readBody(req);
        const sessionId = requireSessionId(
            req.method === 'GET' ? req.query.session_id : body.session_id
        );
        const link = await requireLink(sessionId);
        const owner = link.telegram_user_id;

        if (req.method === 'POST') {
            const item = cleanFavourite(body.favourite || body);
            if (!item) throw new HttpError(400, 'A carpark id is required');
            await sb('POST', TABLES.favourites, {
                body: { telegram_user_id: owner, ...item },
                prefer: 'resolution=ignore-duplicates,return=minimal',
            });
        } else if (req.method === 'PUT') {
            const incoming = cleanFavourites(body.favourites);
            if (incoming.length) {
                await sb('POST', TABLES.favourites, {
                    body: incoming.map((item) => ({ telegram_user_id: owner, ...item })),
                    prefer: 'resolution=ignore-duplicates,return=minimal',
                });
            }
        } else if (req.method === 'DELETE') {
            const item = cleanFavourite(body);
            if (!item) throw new HttpError(400, 'A carpark id is required');
            await sb('DELETE', TABLES.favourites, {
                params: {
                    telegram_user_id: `eq.${owner}`,
                    carpark_id: `eq.${item.carpark_id}`,
                    lot_type: `eq.${item.lot_type}`,
                },
                prefer: 'return=minimal',
            });
        }

        await touchSession(sessionId);
        res.status(200).json({ favourites: await favouritesFor(owner) });
    } catch (error) {
        fail(res, error);
    }
}
