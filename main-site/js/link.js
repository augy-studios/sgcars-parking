// The Telegram sync panel.
//
// Drives the whole flow the user sees: linking this browser, unlinking it,
// asking for backup codes and approving them in Telegram, and getting back
// in with a code when Telegram is out of reach.
(function () {
    'use strict';

    const LINK_POLL_MS = 2500;
    const LINK_POLL_LIMIT = 72;      // three minutes
    const CODE_POLL_MS = 2500;
    const CODE_POLL_LIMIT = 144;     // six minutes

    let body = null;
    let linkTimer = null;
    let codeTimer = null;

    const esc = (value) => String(value === undefined || value === null ? '' : value)
        .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;');

    function stopPolling() {
        if (linkTimer) clearInterval(linkTimer);
        if (codeTimer) clearInterval(codeTimer);
        linkTimer = null;
        codeTimer = null;
    }

    function fmtDate(value) {
        if (!value) return '';
        try {
            return new Date(value).toLocaleDateString(undefined, {
                day: 'numeric', month: 'short', year: 'numeric',
            });
        } catch {
            return '';
        }
    }

    function note(message, tone) {
        const el = document.getElementById('syncNote');
        if (!el) return;
        el.textContent = message || '';
        el.className = `sync-note${tone ? ` ${tone}` : ''}`;
        el.hidden = !message;
    }

    // ── panels ──────────────────────────────────────────────────────────────

    function render() {
        body = document.getElementById('syncBody');
        if (!body) return;
        stopPolling();
        const linked = window.Favourites.linked;
        body.innerHTML = linked ? linkedPanel() : unlinkedPanel();
        window.hydrateIcons(body);
        wire();
    }

    function unlinkedPanel() {
        const count = window.Favourites.count;
        return `
      <p class="sync-lead">
        Link this browser to Telegram and your saved carparks follow you to
        every device you link, plus the bot itself.
      </p>
      <p class="sync-lead muted">
        ${count > 0
            ? `The ${count} carpark${count === 1 ? '' : 's'} saved on this device will be merged in, with no duplicates.`
            : 'Nothing is saved on this device yet, so there is nothing to merge.'}
      </p>
      <button class="primary-btn large full" id="syncLinkBtn" type="button">
        Link Telegram
      </button>
      <div class="sync-divider"><span>or</span></div>
      <p class="sync-lead muted">Cannot open Telegram? Use one of your backup codes.</p>
      <div class="sync-code-row">
        <input type="text" id="syncCodeInput" placeholder="ABCDE-FGHJK-MNPQRS"
               autocomplete="off" autocapitalize="characters" spellcheck="false"
               maxlength="24" />
        <button class="outline-btn" id="syncRecoverBtn" type="button">Restore</button>
      </div>
      <p class="sync-note" id="syncNote" hidden></p>
    `;
    }

    function linkedPanel() {
        const count = window.Favourites.count;
        const since = fmtDate(window.Favourites.linkedAt);
        return `
      <div class="sync-status ok">
        <span class="sync-dot"></span>
        <div>
          <strong>Linked to Telegram</strong>
          <span class="muted">${count} saved carpark${count === 1 ? '' : 's'}${since ? ` &middot; since ${esc(since)}` : ''}</span>
        </div>
      </div>
      <p class="sync-lead muted">
        Saving a carpark here, on another linked device or in the bot updates
        all of them.
      </p>
      <div class="sync-actions">
        <button class="outline-btn full" id="syncCodesBtn" type="button">
          Generate backup codes
        </button>
        <button class="outline-btn full danger" id="syncUnlinkBtn" type="button">
          Unlink this browser
        </button>
      </div>
      <p class="sync-lead muted small">
        Backup codes are your way back to these favourites if you lose access
        to Telegram. Asking for a set sends an approval message to your
        Telegram first, and a new set replaces any older one.
      </p>
      <p class="sync-note" id="syncNote" hidden></p>
    `;
    }

    function codesPanel(codes) {
        const list = codes.map((code) => `<li><code>${esc(code)}</code></li>`).join('');
        return `
      <div class="sync-status warn">
        <span class="sync-dot"></span>
        <div>
          <strong>Save these now</strong>
          <span class="muted">They are shown once and never again.</span>
        </div>
      </div>
      <ol class="sync-codes">${list}</ol>
      <div class="sync-actions">
        <button class="primary-btn full" id="syncCopyBtn" type="button">Copy all</button>
        <button class="outline-btn full" id="syncDoneBtn" type="button">I have saved them</button>
      </div>
      <p class="sync-lead muted small">
        Each code works once. Enter one on this page after choosing Restore to
        bring a browser back to these favourites.
      </p>
      <p class="sync-note" id="syncNote" hidden></p>
    `;
    }

    // ── actions ─────────────────────────────────────────────────────────────

    function wire() {
        const on = (id, handler) => {
            const el = document.getElementById(id);
            if (el) el.addEventListener('click', handler);
        };
        on('syncLinkBtn', startLink);
        on('syncRecoverBtn', recover);
        on('syncCodesBtn', requestCodes);
        on('syncUnlinkBtn', unlink);
        on('syncCopyBtn', copyCodes);
        on('syncDoneBtn', render);

        const input = document.getElementById('syncCodeInput');
        if (input) {
            input.addEventListener('keydown', (e) => {
                if (e.key === 'Enter') recover();
            });
        }
    }

    async function startLink() {
        const button = document.getElementById('syncLinkBtn');
        button.disabled = true;
        button.textContent = 'Preparing…';
        note('');

        try {
            const result = await window.Favourites.api('/api/link-start', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    session_id: window.Favourites.sessionId(),
                    favourites: window.Favourites.list(),
                    label: navigator.platform || 'Browser',
                }),
            });

            window.open(result.url, '_blank', 'noopener');
            body.innerHTML = `
        <p class="sync-lead">Telegram should be opening now. Press Start there and
        come back to this page.</p>
        <p class="sync-lead"><a class="sync-deeplink" href="${esc(result.url)}"
           target="_blank" rel="noopener noreferrer">Open the link again</a></p>
        <div class="sync-waiting"><div class="spinner small"></div><span>Waiting for Telegram…</span></div>
        <button class="outline-btn full" id="syncDoneBtn" type="button">Cancel</button>
        <p class="sync-note" id="syncNote" hidden></p>
      `;
            wire();
            pollForLink();
        } catch (error) {
            button.disabled = false;
            button.textContent = 'Link Telegram';
            note(error.message, 'bad');
        }
    }

    function pollForLink() {
        let ticks = 0;
        linkTimer = setInterval(async () => {
            ticks += 1;
            if (ticks > LINK_POLL_LIMIT) {
                stopPolling();
                note('That took a while. Please try linking again.', 'bad');
                return;
            }
            try {
                const status = await window.Favourites.refresh();
                if (status.linked) {
                    stopPolling();
                    render();
                    note('Linked. Your favourites are in sync.', 'ok');
                }
            } catch {
                // Keep waiting, the next tick tries again.
            }
        }, LINK_POLL_MS);
    }

    async function unlink() {
        const button = document.getElementById('syncUnlinkBtn');
        button.disabled = true;
        note('');
        try {
            const result = await window.Favourites.api('/api/unlink', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ session_id: window.Favourites.sessionId() }),
            });
            // Keep a copy on the device so nothing appears to vanish.
            if (Array.isArray(result.favourites) && result.favourites.length) {
                window.Favourites.replaceAll(result.favourites);
            }
            window.Favourites.setLinked(false);
            render();
            note('Unlinked. Your saved carparks stay on this device.', 'ok');
        } catch (error) {
            button.disabled = false;
            note(error.message, 'bad');
        }
    }

    async function requestCodes() {
        const button = document.getElementById('syncCodesBtn');
        button.disabled = true;
        button.textContent = 'Asking Telegram…';
        note('');

        try {
            const request = await window.Favourites.api('/api/backup-request', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ session_id: window.Favourites.sessionId() }),
            });

            body.innerHTML = `
        <p class="sync-lead">Open Telegram and approve the request I just sent you.
        Nothing is generated until you do.</p>
        <div class="sync-waiting"><div class="spinner small"></div><span>Waiting for your approval…</span></div>
        <button class="outline-btn full" id="syncDoneBtn" type="button">Cancel</button>
        <p class="sync-note" id="syncNote" hidden></p>
      `;
            wire();
            pollForCodes(request.request_id);
        } catch (error) {
            button.disabled = false;
            button.textContent = 'Generate backup codes';
            note(error.message, 'bad');
        }
    }

    function pollForCodes(requestId) {
        let ticks = 0;
        const query = `request_id=${encodeURIComponent(requestId)}`
            + `&session_id=${encodeURIComponent(window.Favourites.sessionId())}`;

        codeTimer = setInterval(async () => {
            ticks += 1;
            if (ticks > CODE_POLL_LIMIT) {
                stopPolling();
                render();
                note('No answer came back in time. You can ask again.', 'bad');
                return;
            }
            try {
                const status = await window.Favourites.api(`/api/backup-status?${query}`);
                if (status.status === 'approved' && Array.isArray(status.codes)) {
                    stopPolling();
                    body.innerHTML = codesPanel(status.codes);
                    wire();
                } else if (status.status === 'denied') {
                    stopPolling();
                    render();
                    note('You declined the request in Telegram, so nothing changed.', 'bad');
                } else if (status.status === 'expired' || status.status === 'delivered') {
                    stopPolling();
                    render();
                    note('That request is no longer open. Please ask again.', 'bad');
                }
            } catch {
                // Keep waiting, the next tick tries again.
            }
        }, CODE_POLL_MS);
    }

    function copyCodes() {
        const codes = Array.from(document.querySelectorAll('.sync-codes code'))
            .map((el) => el.textContent).join('\n');
        const done = () => note('Copied. Keep them somewhere safe.', 'ok');
        if (navigator.clipboard && navigator.clipboard.writeText) {
            navigator.clipboard.writeText(codes).then(done)
                .catch(() => note('Copying was blocked. Select the codes by hand.', 'bad'));
        } else {
            note('Copying is not available here. Select the codes by hand.', 'bad');
        }
    }

    async function recover() {
        const input = document.getElementById('syncCodeInput');
        const button = document.getElementById('syncRecoverBtn');
        if (!input || !input.value.trim()) {
            note('Enter one of your backup codes first.', 'bad');
            return;
        }
        button.disabled = true;
        note('');
        try {
            const result = await window.Favourites.api('/api/recover', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    session_id: window.Favourites.sessionId(),
                    code: input.value,
                }),
            });
            // Carry whatever this browser had into the list it just rejoined.
            const localBefore = window.Favourites.list();
            window.Favourites.replaceAll(
                localBefore.concat(result.favourites || [])
            );
            window.Favourites.setLinked(true);
            await window.Favourites.mergeUp(localBefore).catch(() => null);
            render();
            note(
                `Restored. ${result.remaining_codes} backup code`
                + `${result.remaining_codes === 1 ? '' : 's'} left.`,
                'ok'
            );
        } catch (error) {
            button.disabled = false;
            note(error.message, 'bad');
        }
    }

    // ── boot ────────────────────────────────────────────────────────────────

    function open() {
        window.openModal('syncModal');
        render();
        // The state may have changed on another device since the page loaded
        const wasLinked = window.Favourites.linked;
        window.Favourites.refresh()
            .then(() => {
                if (window.Favourites.linked !== wasLinked) render();
            })
            .catch(() => null);
    }

    function boot() {
        const trigger = document.getElementById('syncBtn');
        if (trigger) trigger.addEventListener('click', open);

        const modal = document.getElementById('syncModal');
        if (modal) {
            modal.addEventListener('click', (e) => {
                if (e.target === modal) stopPolling();
            });
        }
        document.querySelectorAll('[data-close-modal="syncModal"]').forEach((el) => {
            el.addEventListener('click', stopPolling);
        });

        window.addEventListener('favourites:changed', () => {
            const badge = document.getElementById('syncBtn');
            if (badge) {
                badge.classList.toggle('is-linked', window.Favourites.linked);
                badge.title = window.Favourites.linked
                    ? 'Telegram sync is on'
                    : 'Sync favourites with Telegram';
            }
        });

        window.Favourites.init();
    }

    window.TelegramLink = { open, render };

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', boot);
    } else {
        boot();
    }
})();
