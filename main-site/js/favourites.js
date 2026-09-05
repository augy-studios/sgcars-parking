// Favourites store.
//
// Local storage is the source of truth until this browser is linked to
// Telegram. Once linked, the server holds the list and local storage becomes
// a cache so the list still renders offline and inside the installed app.
//
// Anything that changes the list fires a favourites:changed event on window,
// which is what makes the cards and the counter redraw.
(function () {
    'use strict';

    const APP_KEY = 'sgcarparking';
    const KEY_FAVOURITES = `${APP_KEY}.favourites`;
    const KEY_SESSION = `${APP_KEY}.sessionId`;
    const KEY_PENDING = `${APP_KEY}.pendingWrites`;

    let items = [];
    let linked = false;
    let linkedAt = null;
    let ready = false;

    // ── identity ────────────────────────────────────────────────────────────

    function newSessionId() {
        const bytes = new Uint8Array(24);
        crypto.getRandomValues(bytes);
        return btoa(String.fromCharCode(...bytes))
            .replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
    }

    function sessionId() {
        let id = localStorage.getItem(KEY_SESSION);
        if (!id || id.length < 16) {
            id = newSessionId();
            localStorage.setItem(KEY_SESSION, id);
        }
        return id;
    }

    // ── shape helpers ───────────────────────────────────────────────────────

    function keyOf(carparkId, lotType) {
        return `${String(carparkId || '').toUpperCase()}:${String(lotType || 'C').toUpperCase()}`;
    }

    function fromCarpark(cp) {
        return {
            carpark_id: String(cp.CarParkID || cp.carpark_id || '').toUpperCase(),
            lot_type: String(cp.LotType || cp.lot_type || 'C').toUpperCase(),
            agency: cp.Agency || cp.agency || null,
            development: cp.Development || cp.development || null,
        };
    }

    function dedupe(list) {
        const seen = new Set();
        const out = [];
        (list || []).forEach((raw) => {
            if (!raw || !raw.carpark_id) return;
            const item = {
                carpark_id: String(raw.carpark_id).toUpperCase(),
                lot_type: String(raw.lot_type || 'C').toUpperCase(),
                agency: raw.agency || null,
                development: raw.development || null,
            };
            const key = keyOf(item.carpark_id, item.lot_type);
            if (seen.has(key)) return;
            seen.add(key);
            out.push(item);
        });
        return out;
    }

    // ── persistence ─────────────────────────────────────────────────────────

    function readLocal() {
        try {
            return dedupe(JSON.parse(localStorage.getItem(KEY_FAVOURITES) || '[]'));
        } catch {
            return [];
        }
    }

    function writeLocal() {
        try {
            localStorage.setItem(KEY_FAVOURITES, JSON.stringify(items));
        } catch {
            // Private mode or a full quota. The list still works for this visit.
        }
    }

    function announce() {
        writeLocal();
        window.dispatchEvent(new CustomEvent('favourites:changed', {
            detail: { count: items.length, linked },
        }));
    }

    async function api(path, options) {
        const response = await fetch(path, options);
        const payload = await response.json().catch(() => ({}));
        if (!response.ok) {
            const error = new Error(payload.error || `Request failed (${response.status})`);
            error.status = response.status;
            throw error;
        }
        return payload;
    }

    // ── pending writes ──────────────────────────────────────────────────────
    // Once this browser is linked the server is the authority, so a refresh
    // takes its list as final. A write that failed on the way up would be
    // erased by that, so failed writes are queued and replayed first.

    function readPending() {
        try {
            const queue = JSON.parse(localStorage.getItem(KEY_PENDING) || '[]');
            return Array.isArray(queue) ? queue : [];
        } catch {
            return [];
        }
    }

    function writePending(queue) {
        try {
            localStorage.setItem(KEY_PENDING, JSON.stringify(queue.slice(-100)));
        } catch {
            // Nothing to be done. The write is lost, not the whole list.
        }
    }

    function queueWrite(op, item) {
        const key = keyOf(item.carpark_id, item.lot_type);
        // The newest intent for a carpark replaces any older one.
        const queue = readPending().filter(
            (entry) => keyOf(entry.item.carpark_id, entry.item.lot_type) !== key
        );
        queue.push({ op, item });
        writePending(queue);
    }

    function sendWrite(op, item) {
        const payload = op === 'add'
            ? { session_id: sessionId(), favourite: item }
            : {
                session_id: sessionId(),
                carpark_id: item.carpark_id,
                lot_type: item.lot_type,
            };
        return api('/api/favourites', {
            method: op === 'add' ? 'POST' : 'DELETE',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
        });
    }

    async function push(op, item) {
        if (!linked) return;
        try {
            await sendWrite(op, item);
        } catch {
            queueWrite(op, item);
        }
    }

    async function flushPending() {
        const queue = readPending();
        if (!queue.length) return;
        const failed = [];
        for (const entry of queue) {
            try {
                await sendWrite(entry.op, entry.item);
            } catch {
                failed.push(entry);
            }
        }
        writePending(failed);
    }

    // ── sync ────────────────────────────────────────────────────────────────

    async function refresh() {
        const status = await api(`/api/link-status?session_id=${encodeURIComponent(sessionId())}`);
        linked = Boolean(status.linked);
        linkedAt = status.linked_at || null;

        if (!linked) {
            announce();
            return { linked };
        }

        await flushPending();
        const synced = await api(`/api/favourites?session_id=${encodeURIComponent(sessionId())}`);
        items = dedupe(synced.favourites);
        announce();
        return { linked, linkedAt };
    }

    // Merging is deliberate and rare: it happens when a browser joins an
    // existing list, either at linking time or through a backup code. The
    // normal link flow merges on the bot side, from the token payload.
    async function mergeUp(list) {
        const incoming = dedupe(list);
        if (incoming.length) {
            await api('/api/favourites', {
                method: 'PUT',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ session_id: sessionId(), favourites: incoming }),
            });
        }
        return refresh();
    }

    async function init() {
        items = readLocal();
        ready = true;
        announce();
        try {
            await refresh();
        } catch {
            // Offline or the sync service is down. Local storage carries on.
        }
    }

    // ── public surface ──────────────────────────────────────────────────────

    function list() {
        return items.slice();
    }

    function has(carparkId, lotType) {
        const key = keyOf(carparkId, lotType);
        return items.some((item) => keyOf(item.carpark_id, item.lot_type) === key);
    }

    async function add(cp) {
        const item = fromCarpark(cp);
        if (!item.carpark_id || has(item.carpark_id, item.lot_type)) return false;
        items = items.concat([item]);
        announce();
        await push('add', item);
        return true;
    }

    async function remove(cp) {
        const item = fromCarpark(cp);
        const key = keyOf(item.carpark_id, item.lot_type);
        const before = items.length;
        items = items.filter((entry) => keyOf(entry.carpark_id, entry.lot_type) !== key);
        if (items.length === before) return false;
        announce();
        await push('remove', item);
        return true;
    }

    async function toggle(cp) {
        const item = fromCarpark(cp);
        if (has(item.carpark_id, item.lot_type)) {
            await remove(item);
            return false;
        }
        await add(item);
        return true;
    }

    function replaceAll(list) {
        items = dedupe(list);
        announce();
    }

    function setLinked(value, at) {
        linked = Boolean(value);
        linkedAt = at || null;
        // Queued writes belong to the link that made them.
        if (!linked) writePending([]);
        announce();
    }

    window.Favourites = {
        init,
        refresh,
        mergeUp,
        list,
        has,
        add,
        remove,
        toggle,
        replaceAll,
        setLinked,
        api,
        sessionId,
        get count() { return items.length; },
        get linked() { return linked; },
        get linkedAt() { return linkedAt; },
        get ready() { return ready; },
    };
})();
