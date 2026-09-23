// Service worker registration and the update bar. The only place the site
// registers /sw.js. A new worker never activates on its own: it installs,
// waits, and is promoted only when the reader presses Reload.
(function () {
    'use strict';

    const SW_URL = '/sw.js';

    const COPY = {
        label: 'Update',
        ready: 'A new version of SG Car Parking Finder is ready.',
        reload: 'Reload',
        later: 'Not now',
    };

    let registration = null;
    let waitingWorker = null;
    let reloading = false;
    // This page view only. Never stored: "Not now" means not now.
    let dismissed = false;

    function escapeHtml(str) {
        return String(str).replace(/[&<>"']/g, (ch) => ({
            '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
        })[ch]);
    }

    function render() {
        const existing = document.querySelector('.update-notice');

        if (!waitingWorker || dismissed) {
            existing?.remove();
            return;
        }

        const bar = existing ?? document.createElement('div');
        bar.className = 'update-notice';
        bar.setAttribute('role', 'status');
        bar.setAttribute('aria-label', COPY.label);
        bar.innerHTML = `
      <div class="update-notice-inner">
        <p>${escapeHtml(COPY.ready)}</p>
        <button type="button" class="primary-btn" data-sw-update>${escapeHtml(COPY.reload)}</button>
        <button type="button" class="outline-btn" data-sw-later>${escapeHtml(COPY.later)}</button>
      </div>`;

        bar.querySelector('[data-sw-update]').addEventListener('click', () => {
            // The only place anything asks for skipWaiting. The reload happens
            // on controllerchange, not here, or it races the worker.
            waitingWorker?.postMessage('skip-waiting');
        });

        bar.querySelector('[data-sw-later]').addEventListener('click', () => {
            dismissed = true;
            render();
        });

        if (!existing) document.body.prepend(bar);
    }

    function watchForUpdate() {
        if (!registration) return;

        // Already waiting when the page opened: the usual case, on the next
        // visit after a deploy.
        if (registration.waiting && navigator.serviceWorker.controller) {
            waitingWorker = registration.waiting;
            render();
        }

        registration.addEventListener('updatefound', () => {
            const installing = registration.installing;
            if (!installing) return;

            installing.addEventListener('statechange', () => {
                // No controller means a first install: nothing on screen to replace.
                if (installing.state === 'installed' && navigator.serviceWorker.controller) {
                    waitingWorker = registration.waiting ?? installing;
                    render();
                }
            });
        });

        // The browser only checks for a new worker on navigation, and an
        // installed app can sit resumed-from-background for days. Offline,
        // the check just fails quietly.
        document.addEventListener('visibilitychange', () => {
            if (document.visibilityState === 'visible') registration.update().catch(() => {});
        });
    }

    function registerWorker() {
        if (!('serviceWorker' in navigator)) return;

        navigator.serviceWorker
            .register(SW_URL)
            .then((reg) => {
                registration = reg;
                watchForUpdate();
            })
            .catch((cause) => {
                // Private browsing in some browsers, and non-localhost http.
                console.warn('service worker registration failed:', cause);
            });

        // Guarded: controllerchange can fire more than once, and a second
        // reload mid-navigation is a reload loop.
        navigator.serviceWorker.addEventListener('controllerchange', () => {
            if (reloading) return;
            reloading = true;
            window.location.reload();
        });
    }

    // On load, so precaching doesn't compete with the page's own first fetches.
    if (document.readyState === 'complete') registerWorker();
    else window.addEventListener('load', registerWorker, { once: true });
})();
