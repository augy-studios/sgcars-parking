"""Message building.

Every outgoing message goes through send_rich_message so the bot has one
voice: an optional bold title, an HTML body, an optional muted footer and
inline buttons. Callback buttons are registered in SQLite first, so the
button keeps working after the process restarts.

House style for copy: no em dashes anywhere, full sentences, and separators
written as a middle dot.
"""

from __future__ import annotations

import html
import time
from typing import Any, Sequence
from urllib.parse import quote

from telethon import Button

import storage

DOT = " · "


def esc(value: Any) -> str:
    return html.escape(str(value if value is not None else ""), quote=False)


def cb(action: str, payload: dict[str, Any] | None = None,
       owner_id: int | None = None) -> bytes:
    """Register a callback button and return its callback data."""
    return f"b:{storage.register_button(action, payload, owner_id)}".encode()


def inline(label: str, action: str, payload: dict[str, Any] | None = None,
           owner_id: int | None = None):
    return Button.inline(label, cb(action, payload, owner_id))


# ── formatting helpers ──────────────────────────────────────────────────────

LOT_TYPE_LABELS = {"C": "Cars", "Y": "Motorcycles", "H": "Heavy vehicles"}


def lot_type_label(lot_type: str | None) -> str:
    return LOT_TYPE_LABELS.get((lot_type or "C").upper(), "Cars")


def availability_word(lots: int) -> str:
    if lots <= 0:
        return "Full"
    if lots < 10:
        return "Almost full"
    if lots <= 50:
        return "Getting limited"
    return "Plenty of space"


def availability_mark(lots: int) -> str:
    """Same thresholds as the coloured pins and pills on the website."""
    if lots < 10:
        return "\U0001f534"
    if lots <= 50:
        return "\U0001f7e1"
    return "\U0001f7e2"


def fmt_distance(km: float | None) -> str | None:
    if km is None:
        return None
    if km < 1:
        return f"{round(km * 1000)} m away"
    return f"{km:.1f} km away"


def time_ago(timestamp: float | None) -> str:
    if not timestamp:
        return "unknown"
    seconds = max(0, int(time.time() - timestamp))
    if seconds < 5:
        return "just now"
    if seconds < 60:
        return f"{seconds} seconds ago"
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes} minute{'s' if minutes != 1 else ''} ago"
    hours = minutes // 60
    return f"{hours} hour{'s' if hours != 1 else ''} ago"


def carpark_title(row: Any) -> str:
    return str(row["development"] or row["carpark_id"])


def carpark_block(row: Any, distance_km: float | None = None,
                  updated_at: float | None = None) -> str:
    """One carpark rendered as a compact block of HTML."""
    lots = int(row["available_lots"] or 0)
    meta = [part for part in (row["agency"], row["area"],
                              lot_type_label(row["lot_type"])) if part]
    lines = [
        f"{availability_mark(lots)} <b>{esc(carpark_title(row))}</b>",
        esc(DOT.join(str(m) for m in meta)),
    ]
    headline = "Full right now" if lots <= 0 else f"<b>{lots}</b> lots free"
    distance = fmt_distance(distance_km)
    tail = [headline, availability_word(lots)]
    if distance:
        tail.append(distance)
    lines.append(DOT.join(tail))
    lines.append(
        f"<code>{esc(row['carpark_id'])}</code>"
        f"{DOT}updated {esc(time_ago(updated_at))}"
    )
    return "\n".join(lines)


# ── navigation links ────────────────────────────────────────────────────────

def google_maps_url(lat: float, lng: float) -> str:
    return (
        "https://www.google.com/maps/dir/?api=1"
        f"&destination={lat},{lng}&travelmode=driving"
    )


def citymapper_url(lat: float, lng: float, name: str) -> str:
    return (
        "https://citymapper.com/directions"
        f"?endcoord={lat}%2C{lng}&endname={quote(name)}"
    )


def navigation_buttons(row: Any) -> list:
    lat, lng = row["lat"], row["lng"]
    if lat is None or lng is None:
        return []
    name = carpark_title(row)
    return [
        Button.url("\U0001f5fa Google Maps", google_maps_url(lat, lng)),
        Button.url("\U0001f687 Citymapper", citymapper_url(lat, lng, name)),
    ]


def carpark_buttons(row: Any, owner_id: int, *, is_favourite: bool,
                    has_alert: bool, expanded_nav: bool = False,
                    back_action: str | None = None,
                    back_payload: dict | None = None) -> list[list]:
    """Favourite, Navigate and Alert controls for a single carpark."""
    key = {"carpark_id": row["carpark_id"], "lot_type": row["lot_type"]}
    fav_label = "⭐ Saved" if is_favourite else "☆ Favourite"
    rows = [[
        inline(fav_label, "fav_toggle", key, owner_id),
        inline("\U0001f9ed Navigate", "nav", key, owner_id),
    ]]
    if expanded_nav:
        nav = navigation_buttons(row)
        if nav:
            rows.append(nav)
        else:
            rows.append([inline("No coordinates on file", "noop", {}, owner_id)])
    alert_label = "\U0001f515 Stop alert" if has_alert else "\U0001f514 Alert me"
    alert_row = [inline(alert_label, "alert_toggle", key, owner_id)]
    if back_action:
        alert_row.append(inline("◀ Back", back_action, back_payload or {}, owner_id))
    rows.append(alert_row)
    return rows


# ── the one sender ──────────────────────────────────────────────────────────

async def send_rich_message(client, entity, body: str, *, title: str | None = None,
                            footer: str | None = None,
                            buttons: Sequence[Sequence] | None = None,
                            reply_to: int | None = None,
                            link_preview: bool = False,
                            edit=None):
    """Send, or edit, a formatted message. Returns the Telegram message."""
    parts: list[str] = []
    if title:
        parts.append(f"<b>{esc(title)}</b>")
    parts.append(body.strip())
    if footer:
        parts.append(f"<i>{footer}</i>")
    text = "\n\n".join(part for part in parts if part)

    if edit is not None:
        return await edit.edit(
            text, parse_mode="html", buttons=buttons, link_preview=link_preview
        )
    return await client.send_message(
        entity, text, parse_mode="html", buttons=buttons,
        reply_to=reply_to, link_preview=link_preview,
    )
