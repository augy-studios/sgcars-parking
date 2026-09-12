"""Command, message and callback handlers."""

from __future__ import annotations

import logging
from typing import Any

from telethon import Button, events

import codes as backup_codes
import render
import storage
from datamall import haversine_km
from render import CARPARK_COLUMNS, DOT, Rich, escape_md, inline
from reply import edit_rich_message, send_rich_message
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
    "carparks in step with the web app."
)

COVERAGE = (
    "Availability comes straight from LTA DataMall and refreshes every minute. "
    "HDB carparks are island wide. LTA and URA carparks cover Orchard, Marina, "
    "HarbourFront and Jurong Lake District."
)

USAGE_TIPS = [
    "Send a carpark code, a building name or a road name and I will look it up.",
    "Share your location and I will list the closest carparks to you.",
]


def command_rows() -> list[list[str]]:
    """The command list as table rows for /start and /help.

    Each command is left as plain text on purpose. Telegram turns a bare
    /command into a tappable link, and wrapping it in code markup would take
    that away and turn it into something you can only copy.
    """
    return [[cmd, desc] for cmd, desc in COMMAND_HELP]


def usage_section(doc: Rich) -> Rich:
    doc.heading("Without any command", 2)
    return doc.bullets(USAGE_TIPS)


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

    async def _deliver(self, event, rich: dict, buttons=None, edit=None) -> None:
        """Send a rich message, or redraw the message a callback came from."""
        if edit is not None:
            await edit_rich_message(self.client, edit, rich, buttons)
        else:
            await send_rich_message(self.client, event.chat_id, rich, buttons)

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

    @staticmethod
    def _open_button(row: Any, owner_id: int, starred: bool = True):
        star = "⭐ " if starred else "☆ "
        return inline(
            star + render.short_label(render.carpark_title(row)), "show",
            {"carpark_id": row["carpark_id"], "lot_type": row["lot_type"]}, owner_id,
        )

    # ── views ───────────────────────────────────────────────────────────────

    async def build_result_list(self, uid: int, rows: list[tuple[Any, float | None]],
                                title: str, footer: str | None = None
                                ) -> tuple[dict, list]:
        """A table of carparks with a button to open each one."""
        favourites = await self._favourite_keys(uid)
        with_distance = any(distance is not None for _, distance in rows)
        headers = [*CARPARK_COLUMNS, *(["Away"] if with_distance else [])]

        table, buttons = [], []
        for row, distance in rows:
            key = (str(row["carpark_id"]).upper(), str(row["lot_type"]).upper())
            starred = key in favourites
            table.append(render.carpark_row(row, distance, starred, with_distance))
            buttons.append([self._open_button(row, uid, starred)])

        doc = Rich(title).table(headers, table)
        notes = [f"Updated {render.time_ago(storage.carparks_updated_at())}."]
        if footer:
            notes.append(footer)
        doc.footer(" ".join(notes))
        return doc.build(), buttons

    async def build_carpark(self, uid: int, row: Any, expanded_nav: bool = False
                            ) -> tuple[dict, list]:
        favourites = await self._favourite_keys(uid)
        key = (str(row["carpark_id"]).upper(), str(row["lot_type"]).upper())
        buttons = render.carpark_buttons(
            row, uid,
            is_favourite=key in favourites,
            has_alert=storage.has_alert(uid, row["carpark_id"], row["lot_type"]),
            expanded_nav=expanded_nav,
        )
        doc = render.carpark_card(Rich(), row, None, storage.carparks_updated_at())
        return doc.build(), buttons

    async def _result_list(self, event, rows: list[tuple[Any, float | None]],
                           title: str, footer: str | None = None,
                           edit=None) -> None:
        rich, buttons = await self.build_result_list(event.sender_id, rows, title, footer)
        await self._deliver(event, rich, buttons, edit)

    async def _show_carpark(self, event, carpark_id: str, lot_type: str,
                            expanded_nav: bool = False, edit=None) -> bool:
        row = storage.get_carpark(carpark_id, lot_type)
        if row is None:
            return False
        rich, buttons = await self.build_carpark(event.sender_id, row, expanded_nav)
        await self._deliver(event, rich, buttons, edit)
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
            await self._deliver(event, Rich("Sync is unavailable").para(
                "The sync service did not answer just now. Your carpark lookups "
                "still work, so please try the sync part again in a moment."
            ).build())
        except Exception:
            log.exception("Handler crashed on %r", text[:80])
            await event.respond(
                "Something went wrong on my side. Please try that again.",
                parse_mode=None,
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
            await event.respond(
                f"I do not know the command /{command}. "
                "Send /help to see everything I can do.",
                parse_mode=None,
            )
            return
        await handler(event)

    # ── commands ────────────────────────────────────────────────────────────

    async def cmd_start(self, event, argument: str = "") -> None:
        if argument:
            await self.consume_link_token(event, argument)
            return

        doc = Rich("SG Car Parking Finder").para(ABOUT).para(COVERAGE)
        doc.heading("Commands", 2).table(["Command", "What it does"], command_rows())
        usage_section(doc)

        buttons = [
            [Button.url("\U0001f17f Open the web app", self.config.webapp_url)],
            [Button.url("☕ Buy Augy a coffee", self.config.donation_url)],
            [inline("⭐ My favourites", "fav_list", {}, event.sender_id)],
        ]
        await self._deliver(event, doc.build(), buttons)

    async def cmd_help(self, event) -> None:
        doc = Rich("How to use me")
        doc.heading("Commands", 2).table(["Command", "What it does"], command_rows())
        usage_section(doc)
        buttons = [
            [Button.url("\U0001f17f Open the web app", self.config.webapp_url)],
            [Button.url("☕ Buy Augy a coffee", self.config.donation_url)],
        ]
        await self._deliver(event, doc.build(), buttons)

    async def cmd_link(self, event) -> None:
        uid = event.sender_id
        sessions = await self.sb.list_sessions(uid)
        favourites = await self.sb.list_favourites(uid)

        doc = Rich("Sync your favourites")
        if sessions:
            doc.para(
                f"You have **{len(sessions)}** browser session"
                f"{'s' if len(sessions) != 1 else ''} linked and "
                f"**{len(favourites)}** saved carpark"
                f"{'s' if len(favourites) != 1 else ''} in sync."
            ).para(
                "To add another device, open the web app on it and choose "
                "Link Telegram. Every linked device shares the same favourites."
            )
        else:
            doc.para(
                "Linking is started from the web app so that the browser you "
                "want to sync is the one that gets connected."
            ).numbered([
                "Open the web app on the device you want to sync.",
                "Open the settings menu and choose Link Telegram.",
                "Tap the link it gives you and I will finish the job.",
            ]).para(
                "Favourites already saved on that device and any saved here are "
                "merged together, with no duplicates."
            )
        buttons = [[Button.url("\U0001f517 Open the web app", self.config.webapp_url)]]
        if sessions:
            buttons.append([inline("Remove the link", "unlink_prompt", {}, uid)])
        await self._deliver(event, doc.build(), buttons)

    async def consume_link_token(self, event, token: str) -> None:
        uid = event.sender_id
        row = await self.sb.claim_link_token(token.strip(), uid)
        if row is None:
            doc = Rich("Link expired").para(
                "That link is no longer valid. Links expire after a short while "
                "and can only be used once. Please start again from the web app."
            )
            await self._deliver(event, doc.build(), [
                [Button.url("Open the web app", self.config.webapp_url)],
            ])
            return

        incoming = row.get("pending_favourites") or []
        merged = await self.sb.merge_favourites(uid, incoming)
        await self.sb.attach_session(row["session_id"], uid, row.get("label"))
        total = len(await self.sb.list_favourites(uid))
        sessions = len(await self.sb.list_sessions(uid))

        doc = Rich("Linked").para(
            "This device now shares your favourites with Telegram."
        ).table(["Summary", "Count"], [
            ["Carried over from the browser", f"{merged} new"],
            ["Total saved carparks", total],
            ["Linked devices", sessions],
        ]).footer("Favourites you save here appear on every linked device.")
        await self._deliver(event, doc.build(), [
            [inline("⭐ View my favourites", "fav_list", {}, uid)],
        ])

    async def cmd_unlink(self, event) -> None:
        await self._unlink_prompt(event)

    async def _unlink_prompt(self, event, edit=None) -> None:
        uid = event.sender_id
        sessions = await self.sb.list_sessions(uid)
        favourites = await self.sb.list_favourites(uid)
        if not sessions:
            doc = Rich("Nothing to unlink").para(
                "No browser sessions are linked to this account right now."
            )
            await self._deliver(event, doc.build(), edit=edit)
            return
        doc = Rich("Remove the link").para(
            f"**{len(sessions)}** browser session"
            f"{'s are' if len(sessions) != 1 else ' is'} linked to you, sharing "
            f"**{len(favourites)}** saved carpark"
            f"{'s' if len(favourites) != 1 else ''}."
        ).para(
            "Removing the link stops the sync. Choose whether your saved "
            "carparks should stay on the server for later, or go away with it."
        )
        buttons = [
            [inline("Unlink devices, keep favourites", "unlink_do",
                    {"wipe": 0}, uid)],
            [inline("Unlink and delete everything", "unlink_do", {"wipe": 1}, uid)],
            [inline("Cancel", "dismiss", {}, uid)],
        ]
        await self._deliver(event, doc.build(), buttons, edit)

    async def build_fav_list(self, uid: int) -> tuple[dict, list]:
        rows = await self.sb.list_favourites(uid)
        if not rows:
            doc = Rich("No favourites yet").para(
                "You have not saved any carparks yet."
            ).para(
                "Send me a carpark code or a place name, then tap Favourite on "
                "the result. Anything you save on a linked device shows up here "
                "as well."
            )
            return doc.build(), [[Button.url("Open the web app", self.config.webapp_url)]]

        table, buttons = [], []
        missing = 0
        for item in rows:
            cached = storage.get_carpark(
                str(item["carpark_id"]), str(item.get("lot_type") or "C")
            )
            if cached is None:
                missing += 1
                continue
            table.append(render.carpark_row(cached))
            buttons.append([self._open_button(cached, uid)])

        doc = Rich(f"Your favourites ({len(rows)})")
        if table:
            doc.table(list(CARPARK_COLUMNS), table)
        else:
            doc.para(
                "Your saved carparks are not in the current availability feed. "
                "They may be outside the covered areas at the moment."
            )
        notes = [f"Updated {render.time_ago(storage.carparks_updated_at())}."]
        if missing:
            notes.append(f"{missing} saved carpark(s) are not reporting availability now.")
        doc.footer(" ".join(notes))
        buttons.append([inline("\U0001f504 Refresh", "fav_list", {}, uid)])
        return doc.build(), buttons

    async def cmd_fav(self, event, edit=None) -> None:
        rich, buttons = await self.build_fav_list(event.sender_id)
        await self._deliver(event, rich, buttons, edit)

    def build_alert_list(self, uid: int) -> tuple[dict, list]:
        rows = storage.list_alerts(uid)
        if not rows:
            doc = Rich("No alerts set").para(
                "You have no alerts set."
            ).para(
                "Open any carpark and tap Alert me. I will send one message as "
                "soon as it has lots free again, then stay quiet until it fills "
                "up and frees up once more."
            )
            return doc.build(), [[inline("⭐ My favourites", "fav_list", {}, uid)]]

        table, buttons = [], []
        for row in rows:
            cached = storage.get_carpark(row["carpark_id"], row["lot_type"])
            lots = int(cached["available_lots"]) if cached is not None else None
            name = row["development"] or row["carpark_id"]
            state = f"{lots} free now" if lots is not None else "no live data"
            table.append(["\U0001f514", name, f"{row['threshold']}+ lots", state])
            buttons.append([inline(
                f"\U0001f515 Stop {render.short_label(name, 22)}", "alert_toggle",
                {"carpark_id": row["carpark_id"], "lot_type": row["lot_type"]}, uid,
            )])

        doc = Rich(f"Your alerts ({len(rows)})")
        doc.table(["", "Carpark", "Tell me at", "Lots"], table)
        doc.footer("Alerts are checked every two minutes.")
        return doc.build(), buttons

    async def cmd_alerts(self, event, edit=None) -> None:
        rich, buttons = self.build_alert_list(event.sender_id)
        await self._deliver(event, rich, buttons, edit)

    async def cmd_nearby(self, event, lat: float, lng: float) -> None:
        nearest = self._nearest(lat, lng)
        if not nearest:
            doc = Rich("Nothing to show yet").para(
                "I have no carpark positions cached yet. Please try again in a "
                "minute while I pull the latest feed."
            )
            await self._deliver(event, doc.build())
            return
        await self._result_list(
            event, nearest, title="Closest carparks to you",
            footer="Distances are straight line, not driving distance.",
        )

    # ── free text search ────────────────────────────────────────────────────

    async def search(self, event, term: str) -> None:
        term = term.strip()
        if len(term) < 2:
            await event.respond(
                "Please send at least two characters, or share your location "
                "to see what is nearby.",
                parse_mode=None,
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
            doc = Rich("No match").para(
                f"I could not find anything for **{escape_md(term)}**."
            ).para(
                "Try a carpark code such as `HE12`, a building name, "
                "or share your location instead."
            )
            await self._deliver(event, doc.build())
            return

        place = places[0]
        nearest = self._nearest(place["lat"], place["lng"])
        if not nearest:
            await event.respond(
                "I found the place but have no carpark data cached yet. Please "
                "try again shortly.",
                parse_mode=None,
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
        doc = Rich("Set an alert").para(
            f"How free should **{escape_md(render.carpark_title(row))}** be "
            "before I message you?"
        )
        await self._deliver(event, doc.build(), buttons, edit=event)

    async def _do_unlink(self, event, wipe: bool) -> None:
        uid = event.sender_id
        removed = await self.sb.detach_all_sessions(uid)
        doc = Rich("Link removed")
        if wipe:
            cleared = await self.sb.clear_favourites(uid)
            for row in storage.list_alerts(uid):
                storage.delete_alert(uid, row["carpark_id"], row["lot_type"])
            doc.para(
                f"Unlinked **{removed}** browser session"
                f"{'s' if removed != 1 else ''} and deleted "
                f"**{cleared}** saved carpark"
                f"{'s' if cleared != 1 else ''} along with your alerts."
            ).para("Anything still stored in a browser stays on that device only.")
        else:
            doc.para(
                f"Unlinked **{removed}** browser session"
                f"{'s' if removed != 1 else ''}."
            ).para(
                "Your saved carparks are still here, so linking a device again "
                "brings them straight back."
            )
        await event.answer("Done.")
        await self._deliver(event, doc.build(), edit=event)

    # ── backup code approval ────────────────────────────────────────────────

    async def notify_backup_request(self, request: dict) -> None:
        """Ask the owner to approve a backup code batch requested on the site."""
        uid = int(request["telegram_user_id"])
        chat_id = storage.chat_id_for(uid) or uid
        request_id = str(request["id"])
        session = str(request.get("session_id") or "")
        doc = Rich("Approve new backup codes?").para(
            "A browser session that is linked to you has asked for a new set of "
            "backup codes."
        ).para(
            f"Session{DOT}`{escape_md(session[:8])}`…"
        ).para(
            "Backup codes let someone reconnect a browser to your saved carparks "
            "without opening Telegram. Approve this only if it was you."
        ).para(
            "Approving replaces any codes you were given before."
        ).footer("This request expires on its own if you ignore it.")
        buttons = [[
            inline("✅ Approve", "backup_approve", {"request_id": request_id}, uid),
            inline("⛔ Not me", "backup_deny", {"request_id": request_id}, uid),
        ]]
        await send_rich_message(self.client, chat_id, doc.build(), buttons)

    async def _approve_backup(self, event, request_id: str) -> None:
        uid = event.sender_id
        request = await self.sb.get_backup_request(request_id)
        if request is None or int(request["telegram_user_id"]) != uid:
            await event.answer("That request is not yours.", alert=True)
            return
        if request["status"] != "pending":
            await event.answer(f"Already {request['status']}.", alert=True)
            doc = Rich("Nothing to do").para(
                "This request was already handled, so nothing changed. Status: "
                f"**{escape_md(request['status'])}**."
            )
            await self._deliver(event, doc.build(), edit=event)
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
        doc = Rich("Codes generated").para(
            f"**{len(batch)}** new backup codes are ready. Go back to the web "
            "app and they will appear there for you to save."
        ).para(
            "They are shown once and only on the site, so they never sit in your "
            "Telegram history. Any codes from before this no longer work."
        ).para(
            "If the page has closed already, ask for a new set and approve it "
            "again."
        ).footer("The site has about ten minutes to collect them.")
        await self._deliver(event, doc.build(), edit=event)

    async def _deny_backup(self, event, request_id: str) -> None:
        uid = event.sender_id
        request = await self.sb.get_backup_request(request_id)
        if request is None or int(request["telegram_user_id"]) != uid:
            await event.answer("That request is not yours.", alert=True)
            return
        await self.sb.resolve_backup_request(request_id, "denied")
        await event.answer("Denied.")
        doc = Rich("Request denied").para(
            "No codes were made and your existing codes are untouched."
        ).para(
            "If this was not you, use /unlink to disconnect every browser "
            "session, then link the devices you trust again."
        )
        await self._deliver(event, doc.build(), edit=event)

    # ── notifications written by the website ────────────────────────────────

    async def deliver_notification(self, note: dict) -> None:
        uid = int(note["telegram_user_id"])
        chat_id = storage.chat_id_for(uid) or uid
        kind = str(note.get("kind") or "")
        payload = note.get("payload") or {}

        if kind == "backup_code_used":
            remaining = payload.get("remaining")
            doc = Rich("Backup code used").para(
                "A backup code was just used to reconnect a browser to your "
                "saved carparks."
            ).para(
                f"Codes left{DOT}"
                f"**{escape_md(remaining if remaining is not None else 'unknown')}**"
            ).para(
                "If that was not you, remove the link now and generate a fresh "
                "set of codes from the web app."
            )
            buttons = [[inline("Remove the link", "unlink_prompt", {}, uid)]]
            await send_rich_message(self.client, chat_id, doc.build(), buttons)
        elif kind == "session_unlinked":
            doc = Rich("Device unlinked").para(
                "A browser session was unlinked from the web app. Your saved "
                "carparks are untouched."
            )
            await send_rich_message(self.client, chat_id, doc.build())
        elif kind == "message":
            title = payload.get("title")
            text = str(payload.get("text") or "")
            if not text and not title:
                log.info("Ignoring empty message notification %s", note.get("id"))
                return
            if not title:
                # A bare line of text is not structured, so it goes as is.
                await self.client.send_message(chat_id, text, parse_mode=None)
                return
            doc = Rich(str(title))
            if text:
                doc.para(escape_md(text))
            await send_rich_message(self.client, chat_id, doc.build())
        else:
            log.info("Ignoring unknown notification kind %r", kind)
