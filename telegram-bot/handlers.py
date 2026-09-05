"""Command, message and callback handlers."""

from __future__ import annotations

import logging
from typing import Any

from telethon import Button, events

import codes as backup_codes
import render
import storage
from datamall import haversine_km
from render import DOT, esc, inline, send_rich_message
from supabase_api import SupabaseError

log = logging.getLogger(__name__)

RESULT_LIMIT = 6
ALERT_THRESHOLDS = (1, 10, 30, 50)

COMMAND_HELP = [
    ("/start", "What this bot does and the full command list"),
    ("/link", "Link this Telegram account to your portal account to sync favourites"),
    ("/unlink", "Remove the link"),
    ("/fav", "View and manage your saved carparks"),
    ("/alerts", "Get notified when a saved carpark frees up"),
    ("/help", "Show this command list again"),
]

ABOUT = (
    "I watch live carpark availability across Singapore and keep your saved "
    "carparks in step with the web app.\n\n"
    "Availability comes straight from LTA DataMall and refreshes every minute. "
    "HDB carparks are island wide. LTA and URA carparks cover Orchard, Marina, "
    "HarbourFront and Jurong Lake District."
)

USAGE_TIPS = (
    "<b>Without any command</b>\n"
    "Send a carpark code, a building name or a road name and I will look it up.\n"
    "Share your location and I will list the closest carparks to you."
)


def command_lines() -> list[str]:
    """The command list as shown in /start and /help.

    Each command is left as plain text on purpose. Telegram turns a bare
    /command into a tappable link, and wrapping it in a code tag would take
    that away and turn it into something you can only copy.
    """
    return [f"{esc(cmd)}{DOT}{esc(desc)}" for cmd, desc in COMMAND_HELP]


class Bot:
    """Holds the shared clients and implements every handler."""

    def __init__(self, client, config, supabase, datamall) -> None:
        self.client = client
        self.config = config
        self.sb = supabase
        self.data = datamall

    # ── registration ────────────────────────────────────────────────────────

    def register(self) -> None:
        self.client.add_event_handler(self.on_message, events.NewMessage(incoming=True))
        self.client.add_event_handler(self.on_callback, events.CallbackQuery())

    # ── small helpers ───────────────────────────────────────────────────────

    @staticmethod
    def _remember(event) -> None:
        """Record where to reach someone, private chats only.

        Approval prompts and backup code warnings are sent to the chat id
        recorded here, so a group must never be allowed to land in this
        table. The bot has Allow Groups switched off in BotFather as well,
        and this is the second lock on the same door.
        """
        sender = event.sender_id
        if sender is None or not event.is_private:
            return
        user = getattr(event, "_sender", None)
        storage.remember_chat(
            sender, event.chat_id,
            getattr(user, "username", None), getattr(user, "first_name", None),
        )

    async def _favourite_keys(self, telegram_user_id: int) -> set[tuple[str, str]]:
        try:
            rows = await self.sb.list_favourites(telegram_user_id)
        except SupabaseError as exc:
            log.warning("Could not read favourites for %s: %s", telegram_user_id, exc)
            return set()
        return {
            (str(r["carpark_id"]).upper(), str(r.get("lot_type") or "C").upper())
            for r in rows
        }

    @staticmethod
    def _nearest(lat: float, lng: float, limit: int = RESULT_LIMIT,
                 lot_type: str | None = None) -> list[tuple[Any, float]]:
        scored = []
        for row in storage.all_carparks():
            if row["lat"] is None or row["lng"] is None:
                continue
            if lot_type and row["lot_type"] != lot_type:
                continue
            scored.append((row, haversine_km(lat, lng, row["lat"], row["lng"])))
        scored.sort(key=lambda pair: pair[1])
        return scored[:limit]

    async def _result_list(self, event, rows: list[tuple[Any, float | None]],
                           title: str, footer: str | None = None,
                           edit=None) -> None:
        """Render a set of carparks with a button to open each one."""
        uid = event.sender_id
        favourites = await self._favourite_keys(uid)
        updated = storage.carparks_updated_at()

        blocks, buttons = [], []
        for row, distance in rows:
            key = (str(row["carpark_id"]).upper(), str(row["lot_type"]).upper())
            star = "⭐ " if key in favourites else ""
            blocks.append(star + render.carpark_block(row, distance, updated))
            label = render.carpark_title(row)
            if len(label) > 26:
                label = label[:25].rstrip() + "…"
            buttons.append([inline(
                f"{star or '☆ '}{label}", "show",
                {"carpark_id": row["carpark_id"], "lot_type": row["lot_type"]}, uid,
            )])

        await send_rich_message(
            self.client, event.chat_id, "\n\n".join(blocks), title=title,
            footer=footer, buttons=buttons, edit=edit,
        )

    async def _show_carpark(self, event, carpark_id: str, lot_type: str,
                            expanded_nav: bool = False, edit=None) -> bool:
        row = storage.get_carpark(carpark_id, lot_type)
        if row is None:
            return False
        uid = event.sender_id
        favourites = await self._favourite_keys(uid)
        key = (str(row["carpark_id"]).upper(), str(row["lot_type"]).upper())
        buttons = render.carpark_buttons(
            row, uid,
            is_favourite=key in favourites,
            has_alert=storage.has_alert(uid, row["carpark_id"], row["lot_type"]),
            expanded_nav=expanded_nav,
        )
        await send_rich_message(
            self.client, event.chat_id,
            render.carpark_block(row, None, storage.carparks_updated_at()),
            buttons=buttons, edit=edit,
        )
        return True

    # ── message router ──────────────────────────────────────────────────────

    async def on_message(self, event) -> None:
        text = (event.raw_text or "").strip()
        geo = getattr(event.message, "geo", None)

        # The bot is a one to one tool. Anything outside a private chat is
        # ignored outright rather than half answered.
        if not event.is_private:
            return
        self._remember(event)

        try:
            if geo is not None:
                await self.cmd_nearby(event, geo.lat, geo.long)
                return
            if text.startswith("/"):
                head, _, rest = text.partition(" ")
                command = head[1:].split("@")[0].lower()
                await self._dispatch(command, rest.strip(), event)
                return
            if text:
                await self.search(event, text)
        except SupabaseError:
            log.exception("Supabase call failed")
            await send_rich_message(
                self.client, event.chat_id,
                "The sync service did not answer just now. Your carpark lookups "
                "still work, so please try the sync part again in a moment.",
                title="Sync is unavailable",
            )
        except Exception:
            log.exception("Handler crashed on %r", text[:80])
            await send_rich_message(
                self.client, event.chat_id,
                "Something went wrong on my side. Please try that again.",
            )

    async def _dispatch(self, command: str, argument: str, event) -> None:
        # start is the only command that carries an argument, the link token
        # Telegram appends when someone opens the deep link.
        if command == "start":
            await self.cmd_start(event, argument)
            return

        handlers = {
            "help": self.cmd_help,
            "link": self.cmd_link,
            "unlink": self.cmd_unlink,
            "fav": self.cmd_fav,
            "favourites": self.cmd_fav,
            "alerts": self.cmd_alerts,
        }
        handler = handlers.get(command)
        if handler is None:
            await send_rich_message(
                self.client, event.chat_id,
                f"I do not know the command <code>{esc('/' + command)}</code>. "
                "Send /help to see everything I can do.",
            )
            return
        await handler(event)

    # ── commands ────────────────────────────────────────────────────────────

    async def cmd_start(self, event, argument: str = "") -> None:
        if argument:
            await self.consume_link_token(event, argument)
            return

        lines = [ABOUT, "", "<b>Commands</b>"]
        lines += command_lines()
        lines += ["", USAGE_TIPS]

        buttons = [
            [Button.url("\U0001f17f Open the web app", self.config.webapp_url)],
            [Button.url("☕ Buy Augy a coffee", self.config.donation_url)],
            [inline("⭐ My favourites", "fav_list", {}, event.sender_id)],
        ]
        await send_rich_message(
            self.client, event.chat_id, "\n".join(lines),
            title="SG Car Parking Finder", buttons=buttons,
        )

    async def cmd_help(self, event) -> None:
        lines = ["<b>Commands</b>"]
        lines += command_lines()
        lines += ["", USAGE_TIPS]
        buttons = [
            [Button.url("\U0001f17f Open the web app", self.config.webapp_url)],
            [Button.url("☕ Buy Augy a coffee", self.config.donation_url)],
        ]
        await send_rich_message(
            self.client, event.chat_id, "\n".join(lines), title="How to use me",
            buttons=buttons,
        )

    async def cmd_link(self, event) -> None:
        uid = event.sender_id
        sessions = await self.sb.list_sessions(uid)
        favourites = await self.sb.list_favourites(uid)

        if sessions:
            body = (
                f"You have <b>{len(sessions)}</b> browser session"
                f"{'s' if len(sessions) != 1 else ''} linked and "
                f"<b>{len(favourites)}</b> saved carpark"
                f"{'s' if len(favourites) != 1 else ''} in sync.\n\n"
                "To add another device, open the web app on it and choose "
                "Link Telegram. Every linked device shares the same favourites."
            )
        else:
            body = (
                "Linking is started from the web app so that the browser you "
                "want to sync is the one that gets connected.\n\n"
                "<b>1.</b> Open the web app on the device you want to sync.\n"
                "<b>2.</b> Open the settings menu and choose Link Telegram.\n"
                "<b>3.</b> Tap the link it gives you and I will finish the job.\n\n"
                "Favourites already saved on that device and any saved here are "
                "merged together, with no duplicates."
            )
        buttons = [[Button.url("\U0001f517 Open the web app", self.config.webapp_url)]]
        if sessions:
            buttons.append([inline("Remove the link", "unlink_prompt", {}, uid)])
        await send_rich_message(
            self.client, event.chat_id, body, title="Sync your favourites",
            buttons=buttons,
        )

    async def consume_link_token(self, event, token: str) -> None:
        uid = event.sender_id
        row = await self.sb.claim_link_token(token.strip(), uid)
        if row is None:
            await send_rich_message(
                self.client, event.chat_id,
                "That link is no longer valid. Links expire after a short while "
                "and can only be used once. Please start again from the web app.",
                title="Link expired",
                buttons=[[Button.url("Open the web app", self.config.webapp_url)]],
            )
            return

        incoming = row.get("pending_favourites") or []
        merged = await self.sb.merge_favourites(uid, incoming)
        await self.sb.attach_session(row["session_id"], uid, row.get("label"))
        total = len(await self.sb.list_favourites(uid))
        sessions = len(await self.sb.list_sessions(uid))

        body = (
            "This device now shares your favourites with Telegram.\n\n"
            f"Carried over from the browser{DOT}<b>{merged}</b> new\n"
            f"Total saved carparks{DOT}<b>{total}</b>\n"
            f"Linked devices{DOT}<b>{sessions}</b>"
        )
        await send_rich_message(
            self.client, event.chat_id, body, title="Linked",
            footer="Favourites you save here appear on every linked device.",
            buttons=[[inline("⭐ View my favourites", "fav_list", {}, uid)]],
        )

    async def cmd_unlink(self, event) -> None:
        await self._unlink_prompt(event)

    async def _unlink_prompt(self, event, edit=None) -> None:
        uid = event.sender_id
        sessions = await self.sb.list_sessions(uid)
        favourites = await self.sb.list_favourites(uid)
        if not sessions:
            await send_rich_message(
                self.client, event.chat_id,
                "No browser sessions are linked to this account right now.",
                title="Nothing to unlink", edit=edit,
            )
            return
        body = (
            f"<b>{len(sessions)}</b> browser session"
            f"{'s are' if len(sessions) != 1 else ' is'} linked to you, sharing "
            f"<b>{len(favourites)}</b> saved carpark"
            f"{'s' if len(favourites) != 1 else ''}.\n\n"
            "Removing the link stops the sync. Choose whether your saved "
            "carparks should stay on the server for later, or go away with it."
        )
        buttons = [
            [inline("Unlink devices, keep favourites", "unlink_do",
                    {"wipe": 0}, uid)],
            [inline("Unlink and delete everything", "unlink_do", {"wipe": 1}, uid)],
            [inline("Cancel", "dismiss", {}, uid)],
        ]
        await send_rich_message(
            self.client, event.chat_id, body, title="Remove the link",
            buttons=buttons, edit=edit,
        )

    async def cmd_fav(self, event, edit=None) -> None:
        uid = event.sender_id
        rows = await self.sb.list_favourites(uid)
        if not rows:
            await send_rich_message(
                self.client, event.chat_id,
                "You have not saved any carparks yet.\n\n"
                "Send me a carpark code or a place name, then tap Favourite on "
                "the result. Anything you save on a linked device shows up here "
                "as well.",
                title="No favourites yet",
                buttons=[[Button.url("Open the web app", self.config.webapp_url)]],
                edit=edit,
            )
            return

        updated = storage.carparks_updated_at()
        blocks, buttons = [], []
        missing = 0
        for item in rows:
            cached = storage.get_carpark(
                str(item["carpark_id"]), str(item.get("lot_type") or "C")
            )
            if cached is None:
                missing += 1
                continue
            blocks.append(render.carpark_block(cached, None, updated))
            label = render.carpark_title(cached)
            if len(label) > 26:
                label = label[:25].rstrip() + "…"
            buttons.append([inline(
                f"⭐ {label}", "show",
                {"carpark_id": cached["carpark_id"], "lot_type": cached["lot_type"]},
                uid,
            )])

        if not blocks:
            blocks.append(
                "Your saved carparks are not in the current availability feed. "
                "They may be outside the covered areas at the moment."
            )
        footer = None
        if missing:
            footer = f"{missing} saved carpark(s) are not reporting availability now."
        buttons.append([inline("\U0001f504 Refresh", "fav_list", {}, uid)])

        await send_rich_message(
            self.client, event.chat_id, "\n\n".join(blocks),
            title=f"Your favourites ({len(rows)})", footer=footer,
            buttons=buttons, edit=edit,
        )

    async def cmd_alerts(self, event, edit=None) -> None:
        uid = event.sender_id
        rows = storage.list_alerts(uid)
        if not rows:
            await send_rich_message(
                self.client, event.chat_id,
                "You have no alerts set.\n\n"
                "Open any carpark and tap Alert me. I will send one message as "
                "soon as it has lots free again, then stay quiet until it fills "
                "up and frees up once more.",
                title="No alerts set",
                buttons=[[inline("⭐ My favourites", "fav_list", {}, uid)]],
                edit=edit,
            )
            return

        lines, buttons = [], []
        for row in rows:
            cached = storage.get_carpark(row["carpark_id"], row["lot_type"])
            lots = int(cached["available_lots"]) if cached is not None else None
            name = row["development"] or row["carpark_id"]
            state = f"{lots} lots free now" if lots is not None else "no live data"
            lines.append(
                f"\U0001f514 <b>{esc(name)}</b>\n"
                f"Tell me when at least <b>{row['threshold']}</b> lot"
                f"{'s are' if row['threshold'] != 1 else ' is'} free"
                f"{DOT}{esc(state)}"
            )
            label = name if len(name) <= 22 else name[:21].rstrip() + "…"
            buttons.append([inline(
                f"\U0001f515 Stop {label}", "alert_toggle",
                {"carpark_id": row["carpark_id"], "lot_type": row["lot_type"]}, uid,
            )])

        await send_rich_message(
            self.client, event.chat_id, "\n\n".join(lines),
            title=f"Your alerts ({len(rows)})",
            footer="Alerts are checked every two minutes.",
            buttons=buttons, edit=edit,
        )

    async def cmd_nearby(self, event, lat: float, lng: float) -> None:
        nearest = self._nearest(lat, lng)
        if not nearest:
            await send_rich_message(
                self.client, event.chat_id,
                "I have no carpark positions cached yet. Please try again in a "
                "minute while I pull the latest feed.",
                title="Nothing to show yet",
            )
            return
        await self._result_list(
            event, nearest, title="Closest carparks to you",
            footer="Distances are straight line, not driving distance.",
        )

    # ── free text search ────────────────────────────────────────────────────

    async def search(self, event, term: str) -> None:
        term = term.strip()
        if len(term) < 2:
            await send_rich_message(
                self.client, event.chat_id,
                "Please send at least two characters, or share your location "
                "to see what is nearby.",
            )
            return

        exact = storage.carparks_by_id(term.upper())
        if exact:
            if len(exact) == 1:
                await self._show_carpark(event, exact[0]["carpark_id"],
                                         exact[0]["lot_type"])
                return
            await self._result_list(
                event, [(row, None) for row in exact],
                title=f"Carpark {term.upper()}",
            )
            return

        matches = storage.search_carparks(term, limit=RESULT_LIMIT)
        if matches:
            await self._result_list(
                event, [(row, None) for row in matches],
                title=f"Matches for {term}",
                footer="Tap a carpark for navigation, alerts and favourites.",
            )
            return

        places = await self.data.geocode(term, limit=1)
        if not places:
            await send_rich_message(
                self.client, event.chat_id,
                f"I could not find anything for <b>{esc(term)}</b>.\n\n"
                "Try a carpark code such as <code>HE12</code>, a building name, "
                "or share your location instead.",
                title="No match",
            )
            return

        place = places[0]
        nearest = self._nearest(place["lat"], place["lng"])
        if not nearest:
            await send_rich_message(
                self.client, event.chat_id,
                "I found the place but have no carpark data cached yet. Please "
                "try again shortly.",
            )
            return
        await self._result_list(
            event, nearest, title=f"Near {place['label']}",
            footer="Distances are straight line, not driving distance.",
        )

    # ── callbacks ───────────────────────────────────────────────────────────

    async def on_callback(self, event) -> None:
        raw = (event.data or b"").decode(errors="ignore")
        if not raw.startswith("b:"):
            await event.answer("That button is not one of mine.", alert=True)
            return
        record = storage.get_button(raw[2:])
        if record is None:
            await event.answer(
                "That button is no longer on file. Send /start to begin again.",
                alert=True,
            )
            return
        owner = record["owner_id"]
        if owner is not None and event.sender_id != owner:
            await event.answer("That button belongs to someone else.", alert=True)
            return

        self._remember(event)
        try:
            await self._run_callback(event, record["action"], record["payload"])
        except SupabaseError:
            log.exception("Supabase call failed in callback")
            await event.answer(
                "The sync service did not answer. Please try again shortly.",
                alert=True,
            )
        except Exception:
            log.exception("Callback %s crashed", record["action"])
            await event.answer("Something went wrong. Please try again.", alert=True)

    async def _run_callback(self, event, action: str, payload: dict) -> None:
        uid = event.sender_id
        carpark_id = payload.get("carpark_id")
        lot_type = payload.get("lot_type", "C")

        if action == "noop":
            await event.answer()

        elif action == "dismiss":
            await event.answer()
            await event.edit("Cancelled. Nothing was changed.", buttons=None)

        elif action == "show":
            await event.answer()
            found = await self._show_carpark(event, carpark_id, lot_type)
            if not found:
                await event.answer("That carpark is not in the live feed now.",
                                   alert=True)

        elif action == "nav":
            row = storage.get_carpark(carpark_id, lot_type)
            if row is None:
                await event.answer("That carpark is not in the live feed now.",
                                   alert=True)
                return
            await event.answer("Pick your navigation app.")
            await self._show_carpark(event, carpark_id, lot_type,
                                     expanded_nav=True, edit=event)

        elif action == "fav_toggle":
            await self._toggle_favourite(event, carpark_id, lot_type)

        elif action == "alert_toggle":
            await self._toggle_alert(event, carpark_id, lot_type)

        elif action == "alert_threshold":
            storage.upsert_alert(
                uid, event.chat_id, carpark_id, lot_type,
                payload.get("development"), int(payload.get("threshold", 1)),
            )
            await event.answer("Alert saved.")
            await self.cmd_alerts(event, edit=event)

        elif action == "fav_list":
            await event.answer()
            await self.cmd_fav(event)

        elif action == "unlink_prompt":
            await event.answer()
            await self._unlink_prompt(event, edit=event)

        elif action == "unlink_do":
            await self._do_unlink(event, bool(payload.get("wipe")))

        elif action == "backup_approve":
            await self._approve_backup(event, str(payload.get("request_id")))

        elif action == "backup_deny":
            await self._deny_backup(event, str(payload.get("request_id")))

        else:
            await event.answer("That action is no longer supported.", alert=True)

    async def _toggle_favourite(self, event, carpark_id: str, lot_type: str) -> None:
        uid = event.sender_id
        row = storage.get_carpark(carpark_id, lot_type)
        keys = await self._favourite_keys(uid)
        is_saved = (str(carpark_id).upper(), str(lot_type).upper()) in keys

        if is_saved:
            await self.sb.remove_favourite(uid, carpark_id, lot_type)
            await event.answer("Removed from your favourites.")
        else:
            await self.sb.add_favourite(uid, {
                "carpark_id": carpark_id,
                "lot_type": lot_type,
                "agency": row["agency"] if row is not None else None,
                "development": row["development"] if row is not None else None,
            })
            await event.answer("Saved. It will show on every linked device.")

        if row is not None:
            await self._show_carpark(event, carpark_id, lot_type, edit=event)

    async def _toggle_alert(self, event, carpark_id: str, lot_type: str) -> None:
        uid = event.sender_id
        if storage.has_alert(uid, carpark_id, lot_type):
            storage.delete_alert(uid, carpark_id, lot_type)
            await event.answer("Alert removed.")
            await self._show_carpark(event, carpark_id, lot_type, edit=event)
            return

        row = storage.get_carpark(carpark_id, lot_type)
        if row is None:
            await event.answer("That carpark is not in the live feed now.", alert=True)
            return
        await event.answer()
        buttons = [[
            inline(
                f"{value}+ lots", "alert_threshold",
                {"carpark_id": carpark_id, "lot_type": lot_type,
                 "development": row["development"], "threshold": value}, uid,
            ) for value in ALERT_THRESHOLDS
        ], [inline("Cancel", "dismiss", {}, uid)]]
        await send_rich_message(
            self.client, event.chat_id,
            f"How free should <b>{esc(render.carpark_title(row))}</b> be before "
            "I message you?",
            title="Set an alert", buttons=buttons, edit=event,
        )

    async def _do_unlink(self, event, wipe: bool) -> None:
        uid = event.sender_id
        removed = await self.sb.detach_all_sessions(uid)
        if wipe:
            cleared = await self.sb.clear_favourites(uid)
            for row in storage.list_alerts(uid):
                storage.delete_alert(uid, row["carpark_id"], row["lot_type"])
            body = (
                f"Unlinked <b>{removed}</b> browser session"
                f"{'s' if removed != 1 else ''} and deleted "
                f"<b>{cleared}</b> saved carpark"
                f"{'s' if cleared != 1 else ''} along with your alerts.\n\n"
                "Anything still stored in a browser stays on that device only."
            )
        else:
            body = (
                f"Unlinked <b>{removed}</b> browser session"
                f"{'s' if removed != 1 else ''}.\n\n"
                "Your saved carparks are still here, so linking a device again "
                "brings them straight back."
            )
        await event.answer("Done.")
        await send_rich_message(
            self.client, event.chat_id, body, title="Link removed", edit=event,
        )

    # ── backup code approval ────────────────────────────────────────────────

    async def notify_backup_request(self, request: dict) -> None:
        """Ask the owner to approve a backup code batch requested on the site."""
        uid = int(request["telegram_user_id"])
        chat_id = storage.chat_id_for(uid) or uid
        request_id = str(request["id"])
        session = str(request.get("session_id") or "")
        body = (
            "A browser session that is linked to you has asked for a new set of "
            "backup codes.\n\n"
            f"Session{DOT}<code>{esc(session[:8])}…</code>\n\n"
            "Backup codes let someone reconnect a browser to your saved carparks "
            "without opening Telegram. Approve this only if it was you.\n\n"
            "Approving replaces any codes you were given before."
        )
        buttons = [[
            inline("✅ Approve", "backup_approve", {"request_id": request_id}, uid),
            inline("⛔ Not me", "backup_deny", {"request_id": request_id}, uid),
        ]]
        await send_rich_message(
            self.client, chat_id, body, title="Approve new backup codes?",
            footer="This request expires on its own if you ignore it.",
            buttons=buttons,
        )

    async def _approve_backup(self, event, request_id: str) -> None:
        uid = event.sender_id
        request = await self.sb.get_backup_request(request_id)
        if request is None or int(request["telegram_user_id"]) != uid:
            await event.answer("That request is not yours.", alert=True)
            return
        if request["status"] != "pending":
            await event.answer(f"Already {request['status']}.", alert=True)
            await send_rich_message(
                self.client, event.chat_id,
                f"This request was already handled, so nothing changed. Status: "
                f"<b>{esc(request['status'])}</b>.",
                title="Nothing to do", edit=event,
            )
            return

        batch = backup_codes.generate_batch()
        await self.sb.replace_backup_codes(uid, batch)
        resolved = await self.sb.resolve_backup_request(
            request_id, "approved", [entry["plaintext"] for entry in batch]
        )
        if resolved is None:
            await event.answer("That request just expired.", alert=True)
            return

        await event.answer("Approved.")
        await send_rich_message(
            self.client, event.chat_id,
            f"<b>{len(batch)}</b> new backup codes are ready. Go back to the web "
            "app and they will appear there for you to save.\n\n"
            "They are shown once and only on the site, so they never sit in your "
            "Telegram history. Any codes from before this no longer work.\n\n"
            "If the page has closed already, ask for a new set and approve it "
            "again.",
            title="Codes generated",
            footer="The site has about ten minutes to collect them.",
            edit=event,
        )

    async def _deny_backup(self, event, request_id: str) -> None:
        uid = event.sender_id
        request = await self.sb.get_backup_request(request_id)
        if request is None or int(request["telegram_user_id"]) != uid:
            await event.answer("That request is not yours.", alert=True)
            return
        await self.sb.resolve_backup_request(request_id, "denied")
        await event.answer("Denied.")
        await send_rich_message(
            self.client, event.chat_id,
            "No codes were made and your existing codes are untouched.\n\n"
            "If this was not you, use /unlink to disconnect every browser "
            "session, then link the devices you trust again.",
            title="Request denied", edit=event,
        )

    # ── notifications written by the website ────────────────────────────────

    async def deliver_notification(self, note: dict) -> None:
        uid = int(note["telegram_user_id"])
        chat_id = storage.chat_id_for(uid) or uid
        kind = str(note.get("kind") or "")
        payload = note.get("payload") or {}

        if kind == "backup_code_used":
            remaining = payload.get("remaining")
            body = (
                "A backup code was just used to reconnect a browser to your "
                "saved carparks.\n\n"
                f"Codes left{DOT}<b>{esc(remaining if remaining is not None else 'unknown')}</b>\n\n"
                "If that was not you, remove the link now and generate a fresh "
                "set of codes from the web app."
            )
            buttons = [[inline("Remove the link", "unlink_prompt", {}, uid)]]
            await send_rich_message(
                self.client, chat_id, body, title="Backup code used",
                buttons=buttons,
            )
        elif kind == "session_unlinked":
            await send_rich_message(
                self.client, chat_id,
                "A browser session was unlinked from the web app. Your saved "
                "carparks are untouched.",
                title="Device unlinked",
            )
        elif kind == "message":
            await send_rich_message(
                self.client, chat_id, esc(payload.get("text") or ""),
                title=payload.get("title"),
            )
        else:
            log.info("Ignoring unknown notification kind %r", kind)
