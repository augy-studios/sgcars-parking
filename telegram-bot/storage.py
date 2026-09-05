"""SQLite storage for the bot.

Everything that only the bot needs lives here: the persistent inline button
registry, the scheduler queue, carpark availability cache, alert
subscriptions and the chat directory. Shared state that the website also
reads lives in Supabase instead, see supabase_api.py.

The button registry is the reason this database matters most. Telegram
callback data is capped at 64 bytes, so every button we send stores its real
payload in the buttons table under a short id. Rows are never deleted, which
is what keeps a button pressed months later still working after a restart.
"""

from __future__ import annotations

import json
import secrets
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Iterable

_lock = threading.RLock()
_conn: sqlite3.Connection | None = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS buttons (
    id            TEXT PRIMARY KEY,
    action        TEXT NOT NULL,
    payload       TEXT NOT NULL DEFAULT '{}',
    owner_id      INTEGER,
    created_at    REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_buttons_action ON buttons(action);

CREATE TABLE IF NOT EXISTS chats (
    telegram_user_id INTEGER PRIMARY KEY,
    chat_id          INTEGER NOT NULL,
    username         TEXT,
    first_name       TEXT,
    first_seen_at    REAL NOT NULL,
    last_seen_at     REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS carparks (
    carpark_id      TEXT NOT NULL,
    lot_type        TEXT NOT NULL,
    agency          TEXT,
    development     TEXT,
    area            TEXT,
    lat             REAL,
    lng             REAL,
    available_lots  INTEGER NOT NULL DEFAULT 0,
    updated_at      REAL NOT NULL,
    PRIMARY KEY (carpark_id, lot_type)
);
CREATE INDEX IF NOT EXISTS idx_carparks_dev ON carparks(development);

CREATE TABLE IF NOT EXISTS alerts (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    telegram_user_id  INTEGER NOT NULL,
    chat_id           INTEGER NOT NULL,
    carpark_id        TEXT NOT NULL,
    lot_type          TEXT NOT NULL DEFAULT 'C',
    development       TEXT,
    threshold         INTEGER NOT NULL DEFAULT 1,
    last_state        TEXT NOT NULL DEFAULT 'unknown',
    last_notified_at  REAL,
    created_at        REAL NOT NULL,
    active            INTEGER NOT NULL DEFAULT 1,
    UNIQUE (telegram_user_id, carpark_id, lot_type)
);
CREATE INDEX IF NOT EXISTS idx_alerts_active ON alerts(active);

CREATE TABLE IF NOT EXISTS jobs (
    name              TEXT PRIMARY KEY,
    interval_seconds  REAL NOT NULL,
    run_at            REAL NOT NULL,
    active            INTEGER NOT NULL DEFAULT 1,
    last_run_at       REAL,
    last_ok_at        REAL,
    last_error        TEXT,
    runs              INTEGER NOT NULL DEFAULT 0,
    failures          INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS handled_events (
    key         TEXT PRIMARY KEY,
    created_at  REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS meta (
    key    TEXT PRIMARY KEY,
    value  TEXT
);
"""


# ── connection ──────────────────────────────────────────────────────────────

def connect(path: Path) -> sqlite3.Connection:
    global _conn
    with _lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        _conn = sqlite3.connect(str(path), check_same_thread=False)
        _conn.row_factory = sqlite3.Row
        _conn.execute("PRAGMA journal_mode=WAL")
        _conn.execute("PRAGMA synchronous=NORMAL")
        _conn.execute("PRAGMA foreign_keys=ON")
        _conn.executescript(SCHEMA)
        _conn.commit()
        return _conn


def conn() -> sqlite3.Connection:
    if _conn is None:
        raise RuntimeError("storage.connect() must be called before use")
    return _conn


def close() -> None:
    global _conn
    with _lock:
        if _conn is not None:
            _conn.commit()
            _conn.close()
            _conn = None


def _execute(sql: str, params: Iterable[Any] = ()) -> sqlite3.Cursor:
    with _lock:
        cur = conn().execute(sql, tuple(params))
        conn().commit()
        return cur


def _query(sql: str, params: Iterable[Any] = ()) -> list[sqlite3.Row]:
    with _lock:
        return conn().execute(sql, tuple(params)).fetchall()


def _query_one(sql: str, params: Iterable[Any] = ()) -> sqlite3.Row | None:
    rows = _query(sql, params)
    return rows[0] if rows else None


# ── persistent inline buttons ───────────────────────────────────────────────

def register_button(action: str, payload: dict[str, Any] | None = None,
                    owner_id: int | None = None) -> str:
    """Store a button payload and return the short id used as callback data."""
    button_id = secrets.token_hex(8)
    _execute(
        "INSERT INTO buttons (id, action, payload, owner_id, created_at)"
        " VALUES (?, ?, ?, ?, ?)",
        (button_id, action, json.dumps(payload or {}, separators=(",", ":")),
         owner_id, time.time()),
    )
    return button_id


def get_button(button_id: str) -> dict[str, Any] | None:
    row = _query_one("SELECT * FROM buttons WHERE id = ?", (button_id,))
    if row is None:
        return None
    return {
        "id": row["id"],
        "action": row["action"],
        "payload": json.loads(row["payload"] or "{}"),
        "owner_id": row["owner_id"],
        "created_at": row["created_at"],
    }


def button_count() -> int:
    row = _query_one("SELECT COUNT(*) AS n FROM buttons")
    return int(row["n"]) if row else 0


# ── chats ───────────────────────────────────────────────────────────────────

def remember_chat(telegram_user_id: int, chat_id: int, username: str | None,
                  first_name: str | None) -> None:
    now = time.time()
    _execute(
        "INSERT INTO chats (telegram_user_id, chat_id, username, first_name,"
        " first_seen_at, last_seen_at) VALUES (?, ?, ?, ?, ?, ?)"
        " ON CONFLICT(telegram_user_id) DO UPDATE SET chat_id = excluded.chat_id,"
        " username = excluded.username, first_name = excluded.first_name,"
        " last_seen_at = excluded.last_seen_at",
        (telegram_user_id, chat_id, username, first_name, now, now),
    )


def chat_id_for(telegram_user_id: int) -> int | None:
    row = _query_one(
        "SELECT chat_id FROM chats WHERE telegram_user_id = ?", (telegram_user_id,)
    )
    return int(row["chat_id"]) if row else None


# ── carpark cache ───────────────────────────────────────────────────────────

def replace_carparks(records: list[dict[str, Any]]) -> int:
    now = time.time()
    rows = [
        (
            r["carpark_id"], r["lot_type"], r.get("agency"), r.get("development"),
            r.get("area"), r.get("lat"), r.get("lng"),
            int(r.get("available_lots") or 0), now,
        )
        for r in records
    ]
    with _lock:
        conn().executemany(
            "INSERT INTO carparks (carpark_id, lot_type, agency, development, area,"
            " lat, lng, available_lots, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)"
            " ON CONFLICT(carpark_id, lot_type) DO UPDATE SET"
            " agency = excluded.agency, development = excluded.development,"
            " area = excluded.area, lat = excluded.lat, lng = excluded.lng,"
            " available_lots = excluded.available_lots, updated_at = excluded.updated_at",
            rows,
        )
        conn().commit()
    set_meta("carparks_updated_at", str(now))
    return len(rows)


def all_carparks() -> list[sqlite3.Row]:
    return _query("SELECT * FROM carparks")


def get_carpark(carpark_id: str, lot_type: str = "C") -> sqlite3.Row | None:
    return _query_one(
        "SELECT * FROM carparks WHERE carpark_id = ? AND lot_type = ?",
        (carpark_id, lot_type),
    )


def carparks_by_id(carpark_id: str) -> list[sqlite3.Row]:
    return _query(
        "SELECT * FROM carparks WHERE carpark_id = ? ORDER BY lot_type", (carpark_id,)
    )


def search_carparks(term: str, limit: int = 40) -> list[sqlite3.Row]:
    like = f"%{term.strip()}%"
    return _query(
        "SELECT * FROM carparks WHERE development LIKE ? OR carpark_id LIKE ?"
        " OR area LIKE ? ORDER BY available_lots DESC LIMIT ?",
        (like, like, like, limit),
    )


def carparks_updated_at() -> float | None:
    raw = get_meta("carparks_updated_at")
    return float(raw) if raw else None


# ── alerts ──────────────────────────────────────────────────────────────────

def upsert_alert(telegram_user_id: int, chat_id: int, carpark_id: str,
                 lot_type: str, development: str | None, threshold: int) -> None:
    _execute(
        "INSERT INTO alerts (telegram_user_id, chat_id, carpark_id, lot_type,"
        " development, threshold, last_state, created_at, active)"
        " VALUES (?, ?, ?, ?, ?, ?, 'unknown', ?, 1)"
        " ON CONFLICT(telegram_user_id, carpark_id, lot_type) DO UPDATE SET"
        " threshold = excluded.threshold, chat_id = excluded.chat_id,"
        " development = excluded.development, active = 1, last_state = 'unknown'",
        (telegram_user_id, chat_id, carpark_id, lot_type, development, threshold,
         time.time()),
    )


def delete_alert(telegram_user_id: int, carpark_id: str, lot_type: str) -> bool:
    cur = _execute(
        "DELETE FROM alerts WHERE telegram_user_id = ? AND carpark_id = ?"
        " AND lot_type = ?",
        (telegram_user_id, carpark_id, lot_type),
    )
    return cur.rowcount > 0


def list_alerts(telegram_user_id: int) -> list[sqlite3.Row]:
    return _query(
        "SELECT * FROM alerts WHERE telegram_user_id = ? AND active = 1"
        " ORDER BY created_at",
        (telegram_user_id,),
    )


def has_alert(telegram_user_id: int, carpark_id: str, lot_type: str) -> bool:
    return _query_one(
        "SELECT 1 FROM alerts WHERE telegram_user_id = ? AND carpark_id = ?"
        " AND lot_type = ? AND active = 1",
        (telegram_user_id, carpark_id, lot_type),
    ) is not None


def active_alerts() -> list[sqlite3.Row]:
    return _query("SELECT * FROM alerts WHERE active = 1")


def mark_alert_state(alert_id: int, state: str, notified: bool) -> None:
    if notified:
        _execute(
            "UPDATE alerts SET last_state = ?, last_notified_at = ? WHERE id = ?",
            (state, time.time(), alert_id),
        )
    else:
        _execute("UPDATE alerts SET last_state = ? WHERE id = ?", (state, alert_id))


# ── scheduler queue ─────────────────────────────────────────────────────────

def ensure_job(name: str, interval_seconds: float, first_delay: float = 0.0) -> None:
    _execute(
        "INSERT INTO jobs (name, interval_seconds, run_at, active)"
        " VALUES (?, ?, ?, 1)"
        " ON CONFLICT(name) DO UPDATE SET interval_seconds = excluded.interval_seconds,"
        " active = 1",
        (name, interval_seconds, time.time() + first_delay),
    )


def due_jobs(now: float | None = None) -> list[sqlite3.Row]:
    return _query(
        "SELECT * FROM jobs WHERE active = 1 AND run_at <= ? ORDER BY run_at",
        (now if now is not None else time.time(),),
    )


def job_succeeded(name: str, interval_seconds: float) -> None:
    now = time.time()
    _execute(
        "UPDATE jobs SET run_at = ?, last_run_at = ?, last_ok_at = ?,"
        " last_error = NULL, runs = runs + 1 WHERE name = ?",
        (now + interval_seconds, now, now, name),
    )


def job_failed(name: str, interval_seconds: float, error: str) -> None:
    now = time.time()
    _execute(
        "UPDATE jobs SET run_at = ?, last_run_at = ?, last_error = ?,"
        " runs = runs + 1, failures = failures + 1 WHERE name = ?",
        (now + interval_seconds, now, error[:500], name),
    )


def job_rows() -> list[sqlite3.Row]:
    return _query("SELECT * FROM jobs ORDER BY name")


# ── one shot event de-duplication ───────────────────────────────────────────

def claim_event(key: str) -> bool:
    """Return True the first time a key is seen, False on every repeat."""
    try:
        _execute(
            "INSERT INTO handled_events (key, created_at) VALUES (?, ?)",
            (key, time.time()),
        )
        return True
    except sqlite3.IntegrityError:
        return False


def release_event(key: str) -> None:
    """Give a claim back so the next sweep can try again.

    Used when the work a claim was taken for failed. Without this a send
    that threw would leave the key claimed and the row marked done, and the
    message would be lost for good.
    """
    _execute("DELETE FROM handled_events WHERE key = ?", (key,))


def prune_handled_events(max_age_seconds: float = 7 * 24 * 3600) -> int:
    cur = _execute(
        "DELETE FROM handled_events WHERE created_at < ?",
        (time.time() - max_age_seconds,),
    )
    return cur.rowcount


# ── meta ────────────────────────────────────────────────────────────────────

def set_meta(key: str, value: str) -> None:
    _execute(
        "INSERT INTO meta (key, value) VALUES (?, ?)"
        " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )


def get_meta(key: str) -> str | None:
    row = _query_one("SELECT value FROM meta WHERE key = ?", (key,))
    return row["value"] if row else None
