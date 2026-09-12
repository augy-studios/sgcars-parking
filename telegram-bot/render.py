"""Message building.

Every structured reply is a Rich Message: a dict with a "markdown" key in
Telegram's Rich Markdown dialect and a "fallback" key holding the same
information as plain text. The Rich builder below writes both at once so
the two can never drift apart. reply.py takes that dict to the wire.

Callback buttons are registered in SQLite first, so the button keeps
working after the process restarts.

House style for copy: no em dashes anywhere, full sentences, and separators
written as a middle dot.
"""

from __future__ import annotations

import re
import time
from typing import Any, Sequence

from telethon import Button

import storage

DOT = " · "


def cb(action: str, payload: dict[str, Any] | None = None,
       owner_id: int | None = None) -> bytes:
    """Register a callback button and return its callback data."""
    return f"b:{storage.register_button(action, payload, owner_id)}".encode()


def inline(label: str, action: str, payload: dict[str, Any] | None = None,
           owner_id: int | None = None):
    return Button.inline(label, cb(action, payload, owner_id))


# ── escaping ────────────────────────────────────────────────────────────────

_MD_SPECIAL = re.compile(r"([\\*_~`|\[\]#>=])")
_MD_ESCAPED = re.compile(r"\\([\\*_~`|\[\]#>=])")
# Markup we write by hand in paragraphs: **bold** and `code`. Data never
# contains these unescaped, because escape_md puts a backslash in front.
_MD_AUTHORED = re.compile(r"(?<!\\)(\*\*|`)")


def escape_md(text: Any) -> str:
    """Escape user/data text for Telegram's Rich Markdown dialect."""
    return _MD_SPECIAL.sub(r"\\\1", str(text if text is not None else ""))


def escape_cell(text: Any) -> str:
    """Escape for a GFM table cell; also flattens newlines so the row stays intact."""
    return escape_md(str(text if text is not None else "").replace("\n", " "))


def md_to_plain(markdown: str) -> str:
    """Plain text of a paragraph authored with escape_md, **bold** and `code`."""
    return _MD_ESCAPED.sub(r"\1", _MD_AUTHORED.sub("", markdown))


# ── the message builder ─────────────────────────────────────────────────────

class Rich:
    """One structured message, written once and rendered twice.

    Paragraphs are authored in Rich Markdown, and the only markup to write
    by hand is **bold** and `code`. Anything dynamic goes through escape_md
    before it is interpolated. Headings, tables and the footer take plain
    values and do their own escaping.
    """

    def __init__(self, title: str | None = None) -> None:
        self._md: list[str] = []
        self._plain: list[str] = []
        if title:
            self.heading(title)

    def heading(self, text: str, level: int = 1) -> "Rich":
        # A heading is one line, so a newline in the data must not split it.
        text = " ".join(text.split())
        self._md.append(f"{'#' * level} {escape_md(text)}")
        self._plain.append(text)
        return self

    def para(self, markdown: str) -> "Rich":
        self._md.append(markdown)
        self._plain.append(md_to_plain(markdown))
        return self

    def bullets(self, items: Sequence[str]) -> "Rich":
        """A bullet list. Items are authored like paragraphs."""
        self._md.append("\n".join(f"- {item}" for item in items))
        self._plain.append("\n".join(f"• {md_to_plain(item)}" for item in items))
        return self

    def numbered(self, items: Sequence[str]) -> "Rich":
        """An ordered list. Reads the same even where a client shows it as text."""
        self._md.append("\n".join(f"{n}. {item}" for n, item in enumerate(items, 1)))
        self._plain.append("\n".join(
            f"{n}. {md_to_plain(item)}" for n, item in enumerate(items, 1)
        ))
        return self

    def table(self, headers: Sequence[str], rows: Sequence[Sequence[Any]]) -> "Rich":
        """A pipe table. Cells are plain values and are escaped here.

        Use "" as a header for a column that only carries a marker, such as
        the availability dot. The plain fallback lists each row on one line
        with the empty cells left out.
        """
        lines = ["| " + " | ".join(headers) + " |",
                 "| " + " | ".join(["---"] * len(headers)) + " |"]
        for row in rows:
            lines.append("| " + " | ".join(escape_cell(v) for v in row) + " |")
        self._md.append("\n".join(lines))
        self._plain.append("\n".join(
            DOT.join(str(v).replace("\n", " ") for v in row
                     if v is not None and str(v) != "")
            for row in rows
        ))
        return self

    def footer(self, text: str) -> "Rich":
        self._md.append(f"_{escape_md(text)}_")
        self._plain.append(text)
        return self

    def build(self) -> dict:
        return {
            "markdown": "\n\n".join(self._md),
            "fallback": "\n\n".join(self._plain),
        }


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
        return f"{round(km * 1000)} m"
    return f"{km:.1f} km"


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


def short_label(text: str, limit: int = 26) -> str:
    """Trim a name so it fits on an inline button."""
    if len(text) <= limit:
        return text
    return text[:limit - 1].rstrip() + "…"


def carpark_card(doc: Rich, row: Any, distance_km: float | None = None,
                 updated_at: float | None = None, level: int = 1) -> Rich:
    """One carpark as a heading and two short lines, added to doc."""
    lots = int(row["available_lots"] or 0)
    meta = [part for part in (row["agency"], row["area"],
                              lot_type_label(row["lot_type"])) if part]
    doc.heading(f"{availability_mark(lots)} {carpark_title(row)}", level)
    if lots <= 0:
        tail = ["Full right now"]
    else:
        tail = [f"**{lots}** lots free", availability_word(lots)]
    distance = fmt_distance(distance_km)
    if distance:
        tail.append(f"{distance} away")
    doc.para(
        f"{escape_md(DOT.join(str(m) for m in meta))}\n"
        f"{DOT.join(tail)}\n"
        f"`{escape_md(row['carpark_id'])}`{DOT}updated {escape_md(time_ago(updated_at))}"
    )
    return doc


CARPARK_COLUMNS = ("", "Carpark", "Area", "Lots", "Code")


def carpark_row(row: Any, distance_km: float | None = None,
                starred: bool = False, with_distance: bool = False) -> list[str]:
    """One carpark as a table row matching CARPARK_COLUMNS.

    The same code can appear once per lot type, so anything other than a
    car park says so after the name.
    """
    lots = int(row["available_lots"] or 0)
    name = carpark_title(row)
    if (row["lot_type"] or "C").upper() != "C":
        name = f"{name} ({lot_type_label(row['lot_type'])})"
    cells = [
        availability_mark(lots),
        ("⭐ " if starred else "") + name,
        row["area"] or row["agency"] or "",
        "Full" if lots <= 0 else str(lots),
        str(row["carpark_id"]),
    ]
    if with_distance:
        cells.append(fmt_distance(distance_km) or "")
    return cells


# ── navigation links ────────────────────────────────────────────────────────

def google_maps_url(lat: float, lng: float) -> str:
    return (
        "https://www.google.com/maps/dir/?api=1"
        f"&destination={lat},{lng}&travelmode=driving"
    )


def waze_url(lat: float, lng: float) -> str:
    return f"https://waze.com/ul?ll={lat}%2C{lng}&navigate=yes"


def navigation_buttons(row: Any) -> list:
    lat, lng = row["lat"], row["lng"]
    if lat is None or lng is None:
        return []
    return [
        Button.url("\U0001f5fa Google Maps", google_maps_url(lat, lng)),
        Button.url("\U0001f697 Waze", waze_url(lat, lng)),
    ]


def carpark_buttons(row: Any, owner_id: int, *, is_favourite: bool,
                    has_alert: bool, expanded_nav: bool = False,
                    back_action: str | None = None,
                    back_payload: dict | None = None) -> list[list]:
    """Favourite, Navigate and Alert controls for a single carpark.

    Tapping Navigate swaps that button, in place, for Google Maps and Waze.
    """
    key = {"carpark_id": row["carpark_id"], "lot_type": row["lot_type"]}
    fav_label = "⭐ Saved" if is_favourite else "☆ Favourite"
    top_row = [inline(fav_label, "fav_toggle", key, owner_id)]
    if expanded_nav:
        nav = navigation_buttons(row)
        top_row.extend(nav or [inline("No coordinates on file", "noop", {}, owner_id)])
    else:
        top_row.append(inline("\U0001f9ed Navigate", "nav", key, owner_id))
    rows = [top_row]
    alert_label = "\U0001f515 Stop alert" if has_alert else "\U0001f514 Alert me"
    alert_row = [inline(alert_label, "alert_toggle", key, owner_id)]
    if back_action:
        alert_row.append(inline("◀ Back", back_action, back_payload or {}, owner_id))
    rows.append(alert_row)
    return rows
