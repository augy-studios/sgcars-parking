// Theme system: 7 brand colour swatches + light/dark/time-based mode.
// Default is always light + classic (#ccffcc), regardless of OS preference.
// Once the user picks something, it is persisted.
(function () {
    'use strict';

    const APP_KEY = 'sgcarparking';

    const COLOR_THEMES = [
        { id: 'classic', label: 'Classic', hex: '#ccffcc' },
        { id: 'not-green-1', label: 'Not green 1', hex: '#ffcccc' },
        { id: 'not-green-2', label: 'Not green 2', hex: '#ccccff' },
        { id: 'not-green-3', label: 'Not green 3', hex: '#ffffcc' },
        { id: 'not-green-4', label: 'Not green 4', hex: '#ffccff' },
        { id: 'not-green-5', label: 'Not green 5', hex: '#ccffff' },
        { id: 'really-light-green', label: 'Really really light green', hex: '#ffffff' },
    ];

    const STORAGE_KEY_COLOR = `${APP_KEY}.colorTheme`;
    const STORAGE_KEY_MODE = `${APP_KEY}.mode`;

    // What the user picked. `time` resolves to light or dark by the clock;
    // data-mode on the document is only ever the resolved `light`/`dark`.
    const MODE_PREFERENCES = ['light', 'dark', 'time'];
    // Local hours, [from, until). Mirrored in the pre-paint script in index.html.
    const LIGHT_FROM_HOUR = 7;
    const LIGHT_UNTIL_HOUR = 19;

    let modeTimer = null;

    // Pre-namespace key, single flat theme id, no mode axis.
    const LEGACY_KEY = 'sg-cp-theme';
    const LEGACY_COLOR_IDS = {
        classic: 'classic',
        notgreen1: 'not-green-1',
        notgreen2: 'not-green-2',
        notgreen3: 'not-green-3',
        notgreen4: 'not-green-4',
        notgreen5: 'not-green-5',
        ultralight: 'really-light-green',
    };

    function hexToRgb(hex) {
        const n = parseInt(hex.replace('#', ''), 16);
        return `${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}`;
    }

    function migrateLegacyTheme() {
        const legacy = localStorage.getItem(LEGACY_KEY);
        if (!legacy) return;
        if (!localStorage.getItem(STORAGE_KEY_COLOR) && LEGACY_COLOR_IDS[legacy]) {
            localStorage.setItem(STORAGE_KEY_COLOR, LEGACY_COLOR_IDS[legacy]);
        }
        localStorage.removeItem(LEGACY_KEY);
    }

    function getStoredColorTheme() {
        return localStorage.getItem(STORAGE_KEY_COLOR) || 'classic';
    }

    function getModePreference() {
        const stored = localStorage.getItem(STORAGE_KEY_MODE);
        return MODE_PREFERENCES.includes(stored) ? stored : 'light';
    }

    function isDaylightHours(now = new Date()) {
        const hour = now.getHours();
        return hour >= LIGHT_FROM_HOUR && hour < LIGHT_UNTIL_HOUR;
    }

    function resolveMode(preference) {
        if (preference === 'time') return isDaylightHours() ? 'light' : 'dark';
        return preference === 'dark' ? 'dark' : 'light';
    }

    // The resolved mode, always `light` or `dark`.
    function getStoredMode() {
        return resolveMode(getModePreference());
    }

    function applyColorTheme(id) {
        const theme = COLOR_THEMES.find((t) => t.id === id) || COLOR_THEMES[0];
        document.documentElement.setAttribute('data-color-theme', theme.id);
        document.documentElement.style.setProperty('--brand', theme.hex);
        document.documentElement.style.setProperty('--brand-rgb', hexToRgb(theme.hex));
        localStorage.setItem(STORAGE_KEY_COLOR, theme.id);
        const meta = document.querySelector('meta[name="theme-color"]');
        if (meta) meta.setAttribute('content', theme.hex);
        return theme;
    }

    // Takes a preference, stores the preference, and writes the resolved mode.
    function applyMode(preference) {
        const pref = MODE_PREFERENCES.includes(preference) ? preference : 'light';
        const resolved = resolveMode(pref);
        document.documentElement.setAttribute('data-mode', resolved);
        document.documentElement.setAttribute('data-mode-preference', pref);
        localStorage.setItem(STORAGE_KEY_MODE, pref);
        scheduleModeCheck();
        return resolved;
    }

    // Local-time setHours, so a DST shift lands on the real boundary.
    function msUntilNextBoundary(now = new Date()) {
        const next = new Date(now);
        const hour = now.getHours();
        if (hour < LIGHT_FROM_HOUR) {
            next.setHours(LIGHT_FROM_HOUR, 0, 0, 0);
        } else if (hour < LIGHT_UNTIL_HOUR) {
            next.setHours(LIGHT_UNTIL_HOUR, 0, 0, 0);
        } else {
            next.setDate(next.getDate() + 1);
            next.setHours(LIGHT_FROM_HOUR, 0, 0, 0);
        }
        return next - now;
    }

    function scheduleModeCheck() {
        clearTimeout(modeTimer);
        modeTimer = null;
        if (getModePreference() !== 'time') return;
        // A second past the boundary, so the hour check is unambiguous.
        modeTimer = setTimeout(refreshTimeMode, msUntilNextBoundary() + 1000);
    }

    function refreshTimeMode() {
        if (getModePreference() !== 'time') return;
        const resolved = resolveMode('time');
        const current = document.documentElement.getAttribute('data-mode');
        if (resolved !== current) {
            document.documentElement.setAttribute('data-mode', resolved);
            document.dispatchEvent(new CustomEvent('uwu:modechange', {
                detail: { mode: resolved, preference: 'time' },
            }));
        }
        scheduleModeCheck();
    }

    // Timers are throttled or frozen in background tabs and on a sleeping
    // device, so re-check whenever the tab comes back.
    document.addEventListener('visibilitychange', () => {
        if (document.visibilityState === 'visible') refreshTimeMode();
    });

    function initTheme() {
        migrateLegacyTheme();
        applyColorTheme(getStoredColorTheme());
        applyMode(getModePreference());
    }

    function buildThemeModal() {
        const grid = document.getElementById('swatchGrid');
        grid.innerHTML = COLOR_THEMES.map(
            (t) => `
      <button class="swatch" data-theme-id="${t.id}" style="--swatch-color:${t.hex}" type="button" aria-label="${t.label}">
        <span class="swatch-dot"></span>
        <span class="swatch-label">${t.label}</span>
      </button>`
        ).join('');

        syncThemeModalState();

        grid.addEventListener('click', (e) => {
            const btn = e.target.closest('[data-theme-id]');
            if (!btn) return;
            applyColorTheme(btn.dataset.themeId);
            syncThemeModalState();
        });

        document.getElementById('modeToggle').addEventListener('click', (e) => {
            const btn = e.target.closest('[data-mode]');
            if (!btn) return;
            applyMode(btn.dataset.mode);
            syncThemeModalState();
        });

        // A time-based switch while the modal is open, or while the tab was away.
        document.addEventListener('uwu:modechange', syncThemeModalState);
    }

    function formatHour(hour) {
        const h = hour % 12 || 12;
        return `${h}${hour < 12 ? 'am' : 'pm'}`;
    }

    function syncThemeModalState() {
        const activeTheme = getStoredColorTheme();
        const activePreference = getModePreference();
        const resolvedMode = resolveMode(activePreference);
        document.querySelectorAll('#swatchGrid .swatch').forEach((el) => {
            el.classList.toggle('active', el.dataset.themeId === activeTheme);
        });
        document.querySelectorAll('#modeToggle .mode-btn').forEach((el) => {
            el.classList.toggle('active', el.dataset.mode === activePreference);
            el.setAttribute('aria-pressed', String(el.dataset.mode === activePreference));
        });
        const note = document.getElementById('modeNote');
        if (note) {
            note.hidden = activePreference !== 'time';
            note.textContent = `Light from ${formatHour(LIGHT_FROM_HOUR)} to ${formatHour(LIGHT_UNTIL_HOUR)}, `
                + `dark otherwise. It's ${resolvedMode} right now.`;
        }
        updateThemeButtonIcon();
    }

    function updateThemeButtonIcon() {
        const span = document.querySelector('#themeBtn [data-icon]');
        span.setAttribute('data-icon', getStoredMode() === 'dark' ? 'moon' : 'sun');
        window.hydrateIcons(document.getElementById('themeBtn'));
    }

    function wireModals() {
        document.querySelectorAll('[data-close-modal]').forEach((btn) => {
            btn.addEventListener('click', () => window.closeModal(btn.dataset.closeModal));
        });
        document.querySelectorAll('.modal-backdrop').forEach((backdrop) => {
            backdrop.addEventListener('click', (e) => {
                if (e.target === backdrop) window.closeModal(backdrop.id);
            });
        });
        document.getElementById('themeBtn').addEventListener('click', () => window.openModal('themeModal'));
    }

    function boot() {
        initTheme();
        window.hydrateIcons();
        updateThemeButtonIcon();
        buildThemeModal();
        wireModals();
    }

    window.initTheme = initTheme;
    window.applyColorTheme = applyColorTheme;
    window.applyMode = applyMode;
    window.getStoredColorTheme = getStoredColorTheme;
    window.getStoredMode = getStoredMode;
    window.getModePreference = getModePreference;
    window.resolveMode = resolveMode;
    window.COLOR_THEMES = COLOR_THEMES;

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', boot);
    } else {
        boot();
    }
})();
