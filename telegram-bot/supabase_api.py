"""Thin PostgREST client for the shared Supabase tables.

Only state that both the bot and the website need lives here: the link
tokens, the session links, the synced favourites, the backup codes and the
approval requests. Everything is reached with the service key, which
bypasses row level security, so this module must never run in a browser.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

log = logging.getLogger(__name__)

TABLE_LINK_TOKENS = "sgcarpark_link_tokens"
TABLE_LINKS = "sgcarpark_links"
TABLE_FAVOURITES = "sgcarpark_favourites"
TABLE_BACKUP_CODES = "sgcarpark_backup_codes"
TABLE_BACKUP_REQUESTS = "sgcarpark_backup_requests"
TABLE_NOTIFICATIONS = "sgcarpark_bot_notifications"


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def in_minutes(minutes: float) -> str:
    return (datetime.now(timezone.utc) + timedelta(minutes=minutes)).isoformat()


def favourite_key(item: dict[str, Any]) -> tuple[str, str]:
    return (
        str(item.get("carpark_id") or "").strip().upper(),
        str(item.get("lot_type") or "C").strip().upper() or "C",
    )


class SupabaseError(RuntimeError):
    pass


class Supabase:
    def __init__(self, url: str, service_key: str) -> None:
        self._base = f"{url.rstrip('/')}/rest/v1"
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(20.0),
            headers={
                "apikey": service_key,
                "Authorization": f"Bearer {service_key}",
                "Content-Type": "application/json",
            },
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    # ── low level ───────────────────────────────────────────────────────────

    async def _request(self, method: str, table: str, *, params: dict | None = None,
                       json: Any = None, prefer: str | None = None) -> list[dict]:
        headers = {"Prefer": prefer} if prefer else None
        try:
            response = await self._client.request(
                method, f"{self._base}/{table}", params=params, json=json,
                headers=headers,
            )
        except httpx.HTTPError as exc:
            raise SupabaseError(f"{method} {table} failed: {exc}") from exc
        if response.status_code >= 400:
            raise SupabaseError(
                f"{method} {table} returned {response.status_code}: {response.text[:300]}"
            )
        if not response.content:
            return []
        payload = response.json()
        return payload if isinstance(payload, list) else [payload]

    async def select(self, table: str, params: dict) -> list[dict]:
        return await self._request("GET", table, params=params)

    async def insert(self, table: str, rows: Any, prefer: str = "return=representation") -> list[dict]:
        return await self._request("POST", table, json=rows, prefer=prefer)

    async def update(self, table: str, params: dict, patch: dict) -> list[dict]:
        return await self._request(
            "PATCH", table, params=params, json=patch, prefer="return=representation"
        )

    async def delete(self, table: str, params: dict) -> list[dict]:
        return await self._request(
            "DELETE", table, params=params, prefer="return=representation"
        )

    # ── link tokens ─────────────────────────────────────────────────────────

    async def claim_link_token(self, token: str, telegram_user_id: int) -> dict | None:
        """Consume a token if it is still valid, returning the stored row."""
        rows = await self.update(
            TABLE_LINK_TOKENS,
            {
                "token": f"eq.{token}",
                "consumed_at": "is.null",
                "expires_at": f"gt.{now_iso()}",
            },
            {"consumed_at": now_iso(), "telegram_user_id": telegram_user_id},
        )
        return rows[0] if rows else None

    async def purge_link_tokens(self) -> int:
        rows = await self.delete(
            TABLE_LINK_TOKENS, {"expires_at": f"lt.{in_minutes(-60)}"}
        )
        return len(rows)

    # ── links ───────────────────────────────────────────────────────────────

    async def attach_session(self, session_id: str, telegram_user_id: int,
                             label: str | None = None) -> dict | None:
        rows = await self.insert(
            TABLE_LINKS,
            {
                "session_id": session_id,
                "telegram_user_id": telegram_user_id,
                "label": label,
                "linked_at": now_iso(),
                "last_seen_at": now_iso(),
            },
            prefer="resolution=merge-duplicates,return=representation",
        )
        return rows[0] if rows else None

    async def list_sessions(self, telegram_user_id: int) -> list[dict]:
        return await self.select(TABLE_LINKS, {
            "select": "session_id,label,linked_at,last_seen_at",
            "telegram_user_id": f"eq.{telegram_user_id}",
            "order": "linked_at.desc",
        })

    async def detach_all_sessions(self, telegram_user_id: int) -> int:
        rows = await self.delete(
            TABLE_LINKS, {"telegram_user_id": f"eq.{telegram_user_id}"}
        )
        return len(rows)

    # ── favourites ──────────────────────────────────────────────────────────

    async def list_favourites(self, telegram_user_id: int) -> list[dict]:
        return await self.select(TABLE_FAVOURITES, {
            "select": "carpark_id,lot_type,agency,development,created_at",
            "telegram_user_id": f"eq.{telegram_user_id}",
            "order": "created_at.asc",
        })

    async def add_favourite(self, telegram_user_id: int, item: dict) -> bool:
        carpark_id, lot_type = favourite_key(item)
        if not carpark_id:
            return False
        rows = await self.insert(
            TABLE_FAVOURITES,
            {
                "telegram_user_id": telegram_user_id,
                "carpark_id": carpark_id,
                "lot_type": lot_type,
                "agency": item.get("agency"),
                "development": item.get("development"),
            },
            prefer="resolution=ignore-duplicates,return=representation",
        )
        return bool(rows)

    async def remove_favourite(self, telegram_user_id: int, carpark_id: str,
                               lot_type: str) -> bool:
        rows = await self.delete(TABLE_FAVOURITES, {
            "telegram_user_id": f"eq.{telegram_user_id}",
            "carpark_id": f"eq.{carpark_id}",
            "lot_type": f"eq.{lot_type}",
        })
        return bool(rows)

    async def merge_favourites(self, telegram_user_id: int,
                               incoming: list[dict]) -> int:
        """Add whatever is missing and report how many rows were new."""
        if not incoming:
            return 0
        existing = {
            favourite_key(row) for row in await self.list_favourites(telegram_user_id)
        }
        payload = []
        seen = set(existing)
        for item in incoming:
            key = favourite_key(item)
            if not key[0] or key in seen:
                continue
            seen.add(key)
            payload.append({
                "telegram_user_id": telegram_user_id,
                "carpark_id": key[0],
                "lot_type": key[1],
                "agency": item.get("agency"),
                "development": item.get("development"),
            })
        if not payload:
            return 0
        rows = await self.insert(
            TABLE_FAVOURITES, payload,
            prefer="resolution=ignore-duplicates,return=representation",
        )
        return len(rows)

    async def clear_favourites(self, telegram_user_id: int) -> int:
        rows = await self.delete(
            TABLE_FAVOURITES, {"telegram_user_id": f"eq.{telegram_user_id}"}
        )
        return len(rows)

    # ── backup codes ────────────────────────────────────────────────────────

    async def replace_backup_codes(self, telegram_user_id: int,
                                   batch: list[dict]) -> None:
        await self.delete(
            TABLE_BACKUP_CODES, {"telegram_user_id": f"eq.{telegram_user_id}"}
        )
        await self.insert(
            TABLE_BACKUP_CODES,
            [
                {
                    "telegram_user_id": telegram_user_id,
                    "selector": entry["selector"],
                    "verifier_hash": entry["verifier_hash"],
                }
                for entry in batch
            ],
            prefer="return=minimal",
        )

    async def count_unused_codes(self, telegram_user_id: int) -> int:
        rows = await self.select(TABLE_BACKUP_CODES, {
            "select": "id",
            "telegram_user_id": f"eq.{telegram_user_id}",
            "used_at": "is.null",
        })
        return len(rows)

    # ── backup code approval requests ───────────────────────────────────────

    async def pending_backup_requests(self) -> list[dict]:
        return await self.select(TABLE_BACKUP_REQUESTS, {
            "select": "*",
            "status": "eq.pending",
            "notified_at": "is.null",
            "expires_at": f"gt.{now_iso()}",
            "order": "created_at.asc",
            "limit": "20",
        })

    async def mark_request_notified(self, request_id: str) -> None:
        await self.update(
            TABLE_BACKUP_REQUESTS, {"id": f"eq.{request_id}"},
            {"notified_at": now_iso()},
        )

    async def get_backup_request(self, request_id: str) -> dict | None:
        rows = await self.select(
            TABLE_BACKUP_REQUESTS, {"select": "*", "id": f"eq.{request_id}"}
        )
        return rows[0] if rows else None

    async def resolve_backup_request(self, request_id: str, status: str,
                                     codes: list[str] | None = None,
                                     codes_ttl_minutes: float = 10.0) -> dict | None:
        patch: dict[str, Any] = {"status": status, "resolved_at": now_iso()}
        if status == "approved":
            patch["codes"] = codes or []
            patch["codes_expire_at"] = in_minutes(codes_ttl_minutes)
        rows = await self.update(
            TABLE_BACKUP_REQUESTS,
            {"id": f"eq.{request_id}", "status": "eq.pending"},
            patch,
        )
        return rows[0] if rows else None

    async def expire_stale_requests(self) -> int:
        rows = await self.update(
            TABLE_BACKUP_REQUESTS,
            {"status": "eq.pending", "expires_at": f"lt.{now_iso()}"},
            {"status": "expired", "resolved_at": now_iso()},
        )
        wiped = await self.update(
            TABLE_BACKUP_REQUESTS,
            {"status": "eq.approved", "codes_expire_at": f"lt.{now_iso()}"},
            {"status": "expired", "codes": None},
        )
        return len(rows) + len(wiped)

    # ── outbound notifications written by the website ───────────────────────

    async def undelivered_notifications(self) -> list[dict]:
        return await self.select(TABLE_NOTIFICATIONS, {
            "select": "*",
            "delivered_at": "is.null",
            "order": "created_at.asc",
            "limit": "25",
        })

    async def mark_notification_delivered(self, notification_id: str) -> None:
        await self.update(
            TABLE_NOTIFICATIONS, {"id": f"eq.{notification_id}"},
            {"delivered_at": now_iso()},
        )

    async def purge_notifications(self, older_than_hours: float = 72.0) -> int:
        rows = await self.delete(TABLE_NOTIFICATIONS, {
            "delivered_at": f"lt.{in_minutes(-60 * older_than_hours)}",
        })
        return len(rows)
