"""SQLite backed scheduler.

Every recurring task is a row in the jobs table with its own interval and
next run time. The loop wakes up often, asks SQLite what is due and runs it.
Because the due time lives in the database rather than in memory, restarting
the bot never loses a schedule and never fires a burst of catch up runs.
"""

from __future__ import annotations

import asyncio
import logging
import time

import render
import storage
from render import DOT, esc, send_rich_message

log = logging.getLogger(__name__)

TICK_SECONDS = 2.0
ALERT_COOLDOWN_SECONDS = 15 * 60

JOB_INTERVALS = {
    "refresh_carparks": 60.0,
    "check_alerts": 120.0,
    "poll_backup_requests": 10.0,
    "poll_notifications": 15.0,
    "maintenance": 3600.0,
}


class Scheduler:
    def __init__(self, bot, supabase, datamall) -> None:
        self.bot = bot
        self.sb = supabase
        self.data = datamall
        self._task: asyncio.Task | None = None
        self._jobs = {
            "refresh_carparks": self.refresh_carparks,
            "check_alerts": self.check_alerts,
            "poll_backup_requests": self.poll_backup_requests,
            "poll_notifications": self.poll_notifications,
            "maintenance": self.maintenance,
        }

    # ── lifecycle ───────────────────────────────────────────────────────────

    def install(self) -> None:
        for name, interval in JOB_INTERVALS.items():
            storage.ensure_job(name, interval)
        # The carpark cache is the one thing everything else depends on.
        storage.ensure_job("refresh_carparks", JOB_INTERVALS["refresh_carparks"],
                           first_delay=0.0)

    def start(self) -> None:
        self.install()
        self._task = asyncio.create_task(self._loop(), name="scheduler")

    async def stop(self) -> None:
        if self._task is None:
            return
        self._task.cancel()
        try:
            await self._task
        except asyncio.CancelledError:
            pass
        self._task = None

    async def _loop(self) -> None:
        log.info("Scheduler running with %d jobs", len(self._jobs))
        while True:
            try:
                for row in storage.due_jobs():
                    await self._run(row["name"], row["interval_seconds"])
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("Scheduler tick failed")
            await asyncio.sleep(TICK_SECONDS)

    async def _run(self, name: str, interval: float) -> None:
        job = self._jobs.get(name)
        if job is None:
            log.warning("Unknown job %r is scheduled, skipping", name)
            storage.job_succeeded(name, interval)
            return
        try:
            await job()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("Job %s failed: %s", name, exc)
            storage.job_failed(name, interval, repr(exc))
        else:
            storage.job_succeeded(name, interval)

    # ── jobs ────────────────────────────────────────────────────────────────

    async def refresh_carparks(self) -> None:
        records = await self.data.fetch_carparks()
        if not records:
            raise RuntimeError("DataMall returned no carparks")
        count = storage.replace_carparks(records)
        log.debug("Cached %d carpark rows", count)

    async def check_alerts(self) -> None:
        updated = storage.carparks_updated_at()
        if not updated or time.time() - updated > 600:
            log.debug("Skipping alerts, the carpark cache is stale")
            return

        now = time.time()
        for alert in storage.active_alerts():
            row = storage.get_carpark(alert["carpark_id"], alert["lot_type"])
            if row is None:
                continue
            lots = int(row["available_lots"] or 0)
            state = "above" if lots >= int(alert["threshold"]) else "below"

            if state != "above" or alert["last_state"] == "above":
                storage.mark_alert_state(alert["id"], state, notified=False)
                continue

            last = alert["last_notified_at"] or 0
            if now - last < ALERT_COOLDOWN_SECONDS:
                storage.mark_alert_state(alert["id"], state, notified=False)
                continue

            await self._send_alert(alert, row, lots)
            storage.mark_alert_state(alert["id"], state, notified=True)

    async def _send_alert(self, alert, row, lots: int) -> None:
        uid = int(alert["telegram_user_id"])
        chat_id = int(alert["chat_id"]) or uid
        # An alert does not imply a favourite, so ask rather than assume.
        try:
            saved = {
                (str(item["carpark_id"]).upper(),
                 str(item.get("lot_type") or "C").upper())
                for item in await self.sb.list_favourites(uid)
            }
        except Exception:
            saved = set()
        key = (str(row["carpark_id"]).upper(), str(row["lot_type"]).upper())
        buttons = render.carpark_buttons(
            row, uid,
            is_favourite=key in saved,
            has_alert=True,
            expanded_nav=True,
        )
        body = (
            f"<b>{esc(render.carpark_title(row))}</b> has "
            f"<b>{lots}</b> lot{'s' if lots != 1 else ''} free right now, which "
            f"is at or above the {alert['threshold']} you asked for."
            f"\n\n{render.carpark_block(row, None, storage.carparks_updated_at())}"
        )
        try:
            await send_rich_message(
                self.bot.client, chat_id, body, title="Lots have freed up",
                footer="I will stay quiet until this carpark fills and frees again.",
                buttons=buttons,
            )
        except Exception as exc:
            log.warning("Could not deliver alert %s: %s", alert["id"], exc)

    # The claim is released when a send fails, so the row stays unmarked and
    # the next sweep tries again. Marking it done on a failure would drop the
    # message silently, and an approval nobody was asked for is the worst
    # version of that.

    async def poll_backup_requests(self) -> None:
        for request in await self.sb.pending_backup_requests():
            request_id = str(request["id"])
            key = f"backup_request:{request_id}"
            if not storage.claim_event(key):
                # Already asked in an earlier sweep, just stop it coming back.
                await self.sb.mark_request_notified(request_id)
                continue
            try:
                await self.bot.notify_backup_request(request)
            except Exception as exc:
                storage.release_event(key)
                log.warning("Could not ask for approval on %s, will retry: %s",
                            request_id, exc)
                continue
            await self.sb.mark_request_notified(request_id)

    async def poll_notifications(self) -> None:
        for note in await self.sb.undelivered_notifications():
            note_id = str(note["id"])
            key = f"notification:{note_id}"
            if storage.claim_event(key):
                try:
                    await self.bot.deliver_notification(note)
                except Exception as exc:
                    storage.release_event(key)
                    log.warning("Could not deliver notification %s, will retry: %s",
                                note_id, exc)
                    continue
            await self.sb.mark_notification_delivered(note_id)

    async def maintenance(self) -> None:
        expired = await self.sb.expire_stale_requests()
        tokens = await self.sb.purge_link_tokens()
        notes = await self.sb.purge_notifications()
        pruned = storage.prune_handled_events()
        log.info(
            "Maintenance%sexpired requests %d, tokens %d, notifications %d, "
            "event keys %d", DOT, expired, tokens, notes, pruned,
        )
