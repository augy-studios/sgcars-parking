// Backup code verification.
//
// This is the reading half of the scheme written in telegram-bot/codes.py.
// The bot mints codes and stores the hashes, the website only ever checks
// them. Keep the alphabet, the split and the hash format identical in both
// files or existing codes stop verifying.

import { pbkdf2, timingSafeEqual } from 'node:crypto';

export const ALPHABET = 'ABCDEFGHJKMNPQRSTUVWXYZ23456789';
export const SELECTOR_LENGTH = 5;
export const SECRET_LENGTH = 11;
export const CODE_LENGTH = SELECTOR_LENGTH + SECRET_LENGTH;

export function normalise(code) {
    const cleaned = String(code || '')
        .toUpperCase()
        .split('')
        .filter((ch) => ALPHABET.includes(ch))
        .join('');
    return cleaned.length === CODE_LENGTH ? cleaned : null;
}

export function split(code) {
    return {
        selector: code.slice(0, SELECTOR_LENGTH),
        secret: code.slice(SELECTOR_LENGTH),
    };
}

function derive(secret, salt, iterations) {
    return new Promise((resolve, reject) => {
        pbkdf2(secret, salt, iterations, 32, 'sha256', (error, key) => {
            if (error) reject(error);
            else resolve(key);
        });
    });
}

export async function verifySecret(secret, stored) {
    const parts = String(stored || '').split('$');
    if (parts.length !== 4 || parts[0] !== 'pbkdf2_sha256') return false;

    const iterations = Number.parseInt(parts[1], 10);
    if (!Number.isFinite(iterations) || iterations < 1000) return false;

    let salt;
    let expected;
    try {
        salt = Buffer.from(parts[2], 'base64');
        expected = Buffer.from(parts[3], 'base64');
    } catch {
        return false;
    }

    const candidate = await derive(secret, salt, iterations);
    if (candidate.length !== expected.length) return false;
    return timingSafeEqual(candidate, expected);
}
