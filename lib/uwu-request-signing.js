// Shared client-side request signing helpers for UwU Apps PWAs.
(function (global) {
    'use strict';

    const STORAGE_KEY = 'uwu_signing_key';

    function storeSigningKey(signingKey, keyId, persistent) {
        const payload = JSON.stringify({ signingKey, keyId });
        if (persistent) {
            localStorage.setItem(STORAGE_KEY, payload);
            sessionStorage.removeItem(STORAGE_KEY);
        } else {
            sessionStorage.setItem(STORAGE_KEY, payload);
            localStorage.removeItem(STORAGE_KEY);
        }
    }

    function readStored(storage) {
        try {
            const raw = storage.getItem(STORAGE_KEY);
            return raw ? JSON.parse(raw) : null;
        } catch (_) {
            return null;
        }
    }

    function getSigningKey() {
        return readStored(localStorage) || readStored(sessionStorage);
    }

    function clearSigningKey() {
        localStorage.removeItem(STORAGE_KEY);
        sessionStorage.removeItem(STORAGE_KEY);
    }

    async function initGuestKey(appId) {
        if (getSigningKey()) return; // already have a key, persistent or active
        const res = await fetch(`/api/auth/guest-key?app=${encodeURIComponent(appId)}`);
        if (!res.ok) throw new Error('uwu-request-signing: failed to obtain guest key');
        const data = await res.json();
        storeSigningKey(data.signing_key, data.key_id, false);
    }

    function toHex(buffer) {
        return Array.from(new Uint8Array(buffer)).map((b) => b.toString(16).padStart(2, '0')).join('');
    }

    async function hmacHex(key, message) {
        const enc = new TextEncoder();
        const cryptoKey = await crypto.subtle.importKey(
            'raw', enc.encode(key), { name: 'HMAC', hash: 'SHA-256' }, false, ['sign']
        );
        const sig = await crypto.subtle.sign('HMAC', cryptoKey, enc.encode(message));
        return toHex(sig);
    }

    async function signedFetch(url, options) {
        options = options || {};
        const key = getSigningKey();
        if (!key) throw new Error('uwu-request-signing: no signing key in storage, call initGuestKey() or log in first');

        const method = (options.method || 'GET').toUpperCase();
        const path = new URL(url, location.origin).pathname;
        const ts = Date.now().toString();

        let bodyStr = '';
        if (options.body) {
            bodyStr = typeof options.body === 'string' ? options.body : JSON.stringify(options.body);
        }
        const isEmptyBody = !bodyStr || bodyStr === '{}';
        const bodyHash = isEmptyBody ? 'empty' : await hmacHex(key.signingKey, bodyStr);

        const message = `${ts}:${method}:${path}:${bodyHash}`;
        const token = await hmacHex(key.signingKey, message);

        const headers = new Headers(options.headers || {});
        headers.set('X-Request-Token', token);
        headers.set('X-Request-TS', ts);
        headers.set('X-Key-ID', key.keyId);

        return fetch(url, Object.assign({}, options, { headers }));
    }

    global.storeSigningKey = storeSigningKey;
    global.getSigningKey = getSigningKey;
    global.clearSigningKey = clearSigningKey;
    global.initGuestKey = initGuestKey;
    global.signedFetch = signedFetch;
})(window);
