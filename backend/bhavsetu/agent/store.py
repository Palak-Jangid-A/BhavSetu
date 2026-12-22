"""SQLite storage: contacts, messages, case checkpoints and the audit trace.

Every case write appends a checkpoint row, so the full history of each case
is kept and the latest version can be reloaded after a restart."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime
from pathlib import Path

from .models import Contact, OutMessage, PurchaseCase, QuoteCase, TraceEvent

SCHEMA = """
CREATE TABLE IF NOT EXISTS contacts (
  id TEXT PRIMARY KEY, role TEXT, name TEXT, phone TEXT, lang TEXT, channel TEXT, profile TEXT);
CREATE TABLE IF NOT EXISTS messages (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, contact_id TEXT, direction TEXT, kind TEXT,
  text TEXT, en TEXT, buttons TEXT, payload TEXT, case_id TEXT);
CREATE TABLE IF NOT EXISTS cases (
  id TEXT PRIMARY KEY, kind TEXT, state TEXT, version INTEGER, data TEXT, updated TEXT);
CREATE TABLE IF NOT EXISTS case_checkpoints (
  case_id TEXT, version INTEGER, state TEXT, data TEXT, ts TEXT, PRIMARY KEY (case_id, version));
CREATE TABLE IF NOT EXISTS trace (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, case_id TEXT, agent TEXT, action TEXT,
  detail TEXT, kind TEXT, data TEXT);
CREATE TABLE IF NOT EXISTS counters (name TEXT PRIMARY KEY, value INTEGER);
CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS wa_seen (wa_id TEXT PRIMARY KEY, ts TEXT);
CREATE TABLE IF NOT EXISTS wa_map (wa_id TEXT PRIMARY KEY, message_id INTEGER);
"""

# Columns added after the first release; created on start-up if an older database is opened.
MESSAGE_COLUMNS = {"status": "TEXT", "error": "TEXT"}
STATUS_RANK = {"queued": 0, "sent": 1, "delivered": 2, "read": 3}


class Store:
    def __init__(self, path: str) -> None:
        self.path = path
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        self.version = 0                  # bumped on every write; the console long-polls on it
        with self._lock:
            self._db.executescript(SCHEMA)
            have = {r["name"] for r in self._db.execute("PRAGMA table_info(messages)").fetchall()}
            for col, kind in MESSAGE_COLUMNS.items():
                if col not in have:
                    self._db.execute(f"ALTER TABLE messages ADD COLUMN {col} {kind}")
            self._db.commit()

    def _bump(self) -> None:
        self.version += 1

    def wipe(self) -> None:
        """Clear the demo world. Settings, phone links and WhatsApp bookkeeping (kv, wa_*) are kept."""
        with self._lock:
            for table in ("contacts", "messages", "cases", "case_checkpoints", "trace", "counters", "wa_map"):
                self._db.execute(f"DELETE FROM {table}")
            # per-case notes belong to the old world (case numbers restart after a reset)
            self._db.execute("DELETE FROM kv WHERE key = 'owner_pending' OR key LIKE 'priced:%'")
            self._db.commit()
            self._bump()

    # ---------- key-value settings (survive a demo reset) ----------
    def kv_get(self, key: str, default: str | None = None) -> str | None:
        with self._lock:
            row = self._db.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default

    def kv_set(self, key: str, value: str | None) -> None:
        with self._lock:
            if value is None:
                self._db.execute("DELETE FROM kv WHERE key=?", (key,))
            else:
                self._db.execute("INSERT OR REPLACE INTO kv VALUES (?, ?)", (key, value))
            self._db.commit()
            self._bump()

    def kv_json(self, key: str, default=None):
        raw = self.kv_get(key)
        return json.loads(raw) if raw else default

    # ---------- WhatsApp bookkeeping ----------
    def mark_seen(self, wa_id: str) -> bool:
        """True the first time a WhatsApp message id is seen (Meta retries webhooks)."""
        with self._lock:
            try:
                self._db.execute("INSERT INTO wa_seen VALUES (?, ?)", (wa_id, datetime.now().isoformat()))
                self._db.commit()
                return True
            except sqlite3.IntegrityError:
                return False

    def set_delivery(self, message_id: int, status: str, wa_ids: list[str] | None = None,
                     error: str | None = None) -> None:
        """Record how far a message got. Statuses only move forward, except 'failed' and 'queued'."""
        with self._lock:
            row = self._db.execute("SELECT status FROM messages WHERE id=?", (message_id,)).fetchone()
            if not row:
                return
            current = row["status"]
            if status in ("sent", "delivered", "read") and current in STATUS_RANK and current != "queued" \
                    and STATUS_RANK[status] < STATUS_RANK[current]:
                return
            self._db.execute("UPDATE messages SET status=?, error=? WHERE id=?", (status, error, message_id))
            for wa_id in wa_ids or []:
                self._db.execute("INSERT OR REPLACE INTO wa_map VALUES (?, ?)", (wa_id, message_id))
            self._db.commit()
            self._bump()

    def message_for_wa(self, wa_id: str) -> dict | None:
        with self._lock:
            row = self._db.execute("SELECT m.* FROM wa_map w JOIN messages m ON m.id = w.message_id "
                                   "WHERE w.wa_id=?", (wa_id,)).fetchone()
        return self._message(row) if row else None

    def message(self, message_id: int) -> dict | None:
        with self._lock:
            row = self._db.execute("SELECT * FROM messages WHERE id=?", (message_id,)).fetchone()
        return self._message(row) if row else None

    def queued(self, contact_id: str) -> list[dict]:
        with self._lock:
            rows = self._db.execute("SELECT * FROM messages WHERE contact_id=? AND direction='out' "
                                    "AND status='queued' ORDER BY id", (contact_id,)).fetchall()
        return [self._message(r) for r in rows]

    @staticmethod
    def _message(row: sqlite3.Row) -> dict:
        d = dict(row)
        d["buttons"] = json.loads(d["buttons"] or "[]")
        d["payload"] = json.loads(d["payload"] or "{}")
        return d

    # ---------- counters ----------
    def next_number(self, name: str) -> int:
        with self._lock:
            row = self._db.execute("SELECT value FROM counters WHERE name=?", (name,)).fetchone()
            value = (row["value"] if row else 0) + 1
            self._db.execute("INSERT OR REPLACE INTO counters VALUES (?, ?)", (name, value))
            self._db.commit()
            return value

    # ---------- contacts ----------
    def upsert_contact(self, c: Contact) -> None:
        with self._lock:
            self._db.execute(
                "INSERT OR REPLACE INTO contacts VALUES (?,?,?,?,?,?,?)",
                (c.id, c.role, c.name, c.phone, c.lang, c.channel, json.dumps(c.profile)),
            )
            self._db.commit()
            self._bump()

    def contact(self, contact_id: str) -> Contact | None:
        with self._lock:
            row = self._db.execute("SELECT * FROM contacts WHERE id=?", (contact_id,)).fetchone()
        return self._contact(row) if row else None

    def contact_by_phone(self, phone: str) -> Contact | None:
        digits = "".join(ch for ch in phone if ch.isdigit())
        for c in self.contacts():
            if c.phone and "".join(ch for ch in c.phone if ch.isdigit())[-10:] == digits[-10:]:
                return c
        return None

    def contact_by_telegram(self, chat_id: str) -> Contact | None:
        for c in self.contacts():
            if c.channel == "telegram" and str(c.profile.get("telegram_chat_id", "")) == str(chat_id):
                return c
        return None

    def contacts(self, role: str | None = None) -> list[Contact]:
        with self._lock:
            if role:
                rows = self._db.execute("SELECT * FROM contacts WHERE role=? ORDER BY id", (role,)).fetchall()
            else:
                rows = self._db.execute("SELECT * FROM contacts ORDER BY role, id").fetchall()
        return [self._contact(r) for r in rows]

    @staticmethod
    def _contact(row: sqlite3.Row) -> Contact:
        return Contact(id=row["id"], role=row["role"], name=row["name"], phone=row["phone"],
                       lang=row["lang"], channel=row["channel"], profile=json.loads(row["profile"]))

    # ---------- messages ----------
    def add_message(self, ts: datetime, contact_id: str, direction: str, kind: str, text: str,
                    en: str | None = None, buttons: list | None = None, payload: dict | None = None,
                    case_id: str | None = None) -> int:
        with self._lock:
            cur = self._db.execute(
                "INSERT INTO messages (ts, contact_id, direction, kind, text, en, buttons, payload, case_id)"
                " VALUES (?,?,?,?,?,?,?,?,?)",
                (ts.isoformat(), contact_id, direction, kind, text, en,
                 json.dumps(buttons or []), json.dumps(payload or {}, default=str), case_id),
            )
            self._db.commit()
            self._bump()
            return int(cur.lastrowid)

    def add_out(self, ts: datetime, msg: OutMessage) -> int:
        return self.add_message(ts, msg.contact_id, "out", msg.kind, msg.text, msg.en,
                                [b.model_dump() for b in msg.buttons], msg.payload, msg.case_id)

    def messages(self, contact_id: str | None = None, limit: int = 400) -> list[dict]:
        with self._lock:
            if contact_id:
                rows = self._db.execute(
                    "SELECT * FROM messages WHERE contact_id=? ORDER BY id DESC LIMIT ?", (contact_id, limit)
                ).fetchall()
            else:
                rows = self._db.execute("SELECT * FROM messages ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [self._message(r) for r in reversed(rows)]

    # ---------- cases (checkpointed) ----------
    def save_case(self, case: PurchaseCase | QuoteCase, ts: datetime) -> int:
        data = case.model_dump_json()
        with self._lock:
            row = self._db.execute("SELECT version FROM cases WHERE id=?", (case.id,)).fetchone()
            version = (row["version"] if row else 0) + 1
            self._db.execute("INSERT OR REPLACE INTO cases VALUES (?,?,?,?,?,?)",
                             (case.id, case.kind, case.state, version, data, ts.isoformat()))
            self._db.execute("INSERT INTO case_checkpoints VALUES (?,?,?,?,?)",
                             (case.id, version, case.state, data, ts.isoformat()))
            self._db.commit()
            self._bump()
        return version

    def load_case(self, case_id: str) -> PurchaseCase | QuoteCase | None:
        with self._lock:
            row = self._db.execute("SELECT kind, data FROM cases WHERE id=?", (case_id,)).fetchone()
        if not row:
            return None
        model = PurchaseCase if row["kind"] == "purchase" else QuoteCase
        return model.model_validate_json(row["data"])

    def cases(self, kind: str | None = None, open_only: bool = False) -> list[PurchaseCase | QuoteCase]:
        with self._lock:
            rows = self._db.execute("SELECT kind, data, state FROM cases ORDER BY updated DESC").fetchall()
        result = []
        for r in rows:
            if kind and r["kind"] != kind:
                continue
            if open_only and r["state"] in ("closed", "rejected", "cancelled", "won"):
                continue
            model = PurchaseCase if r["kind"] == "purchase" else QuoteCase
            result.append(model.model_validate_json(r["data"]))
        return result

    def checkpoints(self, case_id: str) -> list[dict]:
        with self._lock:
            rows = self._db.execute(
                "SELECT version, state, ts FROM case_checkpoints WHERE case_id=? ORDER BY version", (case_id,)
            ).fetchall()
        return [dict(r) for r in rows]

    # ---------- trace ----------
    def add_trace(self, ev: TraceEvent) -> int:
        with self._lock:
            cur = self._db.execute(
                "INSERT INTO trace (ts, case_id, agent, action, detail, kind, data) VALUES (?,?,?,?,?,?,?)",
                (ev.ts.isoformat(), ev.case_id, ev.agent, ev.action, ev.detail, ev.kind,
                 json.dumps(ev.data, default=str)),
            )
            self._db.commit()
            self._bump()
            return int(cur.lastrowid)

    def trace(self, since_id: int = 0, case_id: str | None = None, limit: int = 300) -> list[dict]:
        with self._lock:
            if case_id:
                rows = self._db.execute(
                    "SELECT * FROM trace WHERE id>? AND case_id=? ORDER BY id DESC LIMIT ?",
                    (since_id, case_id, limit)).fetchall()
            else:
                rows = self._db.execute(
                    "SELECT * FROM trace WHERE id>? ORDER BY id DESC LIMIT ?", (since_id, limit)).fetchall()
        out = []
        for r in reversed(rows):
            d = dict(r)
            d["data"] = json.loads(d["data"] or "{}")
            out.append(d)
        return out
