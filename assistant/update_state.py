"""Durable update requests for the isolated pilot.

Uses sqlite on MEDIA_ROOT. The directory MUST be a persistent Railway volume to
survive redeployments. Never automatically replay an interrupted Sheets write.
"""
import datetime
from contextlib import contextmanager
import os
import sqlite3
import contour_config
import threading
from zoneinfo import ZoneInfo

DB = os.path.join(os.environ.get("MEDIA_ROOT", "media"), "project_update_requests.sqlite3")
_LOCK = threading.RLock()


@contextmanager
def _connect():
    os.makedirs(os.path.dirname(os.path.abspath(DB)), exist_ok=True)
    connection = sqlite3.connect(DB, timeout=15)
    connection.execute("PRAGMA busy_timeout=15000")
    connection.execute("""CREATE TABLE IF NOT EXISTS updates (
        key TEXT PRIMARY KEY,
        chat_id INTEGER NOT NULL,
        message_id INTEGER NOT NULL,
        project TEXT NOT NULL,
        source_text TEXT NOT NULL,
        state TEXT NOT NULL,
        proposal_json TEXT NOT NULL DEFAULT '',
        detail TEXT NOT NULL DEFAULT '',
        updated_at TEXT NOT NULL
    )""")
    try:
        # Serialize schema upgrade across processes sharing the same volume.
        connection.execute("BEGIN IMMEDIATE")
        columns = {row[1] for row in connection.execute("PRAGMA table_info(updates)")}
        if "scope" not in columns:
            connection.execute("ALTER TABLE updates ADD COLUMN scope TEXT NOT NULL DEFAULT 'legacy'")
        yield connection
        connection.commit()
    finally:
        connection.close()


def _now():
    return datetime.datetime.now(ZoneInfo("Europe/Moscow")).isoformat(timespec="seconds")


def _scope():
    name = os.environ.get("ASSISTANT_CONTOUR", "").strip()
    pult = os.environ.get("TEST_PULT_SPREADSHEET_ID", "").strip()
    if not name and not pult:
        return "legacy"
    if not name:
        name = "pilot"
    contour = contour_config.CONTOURS.get(name)
    if contour is None or contour.pult_id != pult:
        raise PermissionError("Неверный контур подтверждения")
    scope = contour.name + ":" + contour.pult_id
    # Retain old requests for audit, but never accept their old buttons in the new pilot.
    return scope + ":waiting-v2" if contour.name == "pilot" else scope


def _scoped_key(key, scope):
    return key if scope == "legacy" else scope + ":" + key


def _public_record(row):
    if row is None:
        return None
    record = dict(row)
    record["key"] = f"{row['chat_id']}:{row['message_id']}"
    return record


def start(chat_id, message_id, project, source_text):
    key = f"{chat_id}:{message_id}"
    scope = _scope()
    with _LOCK, _connect() as db:
        db.execute("INSERT OR IGNORE INTO updates(key,chat_id,message_id,project,source_text,state,updated_at,scope) VALUES (?,?,?,?,?,?,?,?)",
                   (_scoped_key(key, scope), chat_id, message_id, project, source_text, "received", _now(), scope))
    return get(key)


def get(key):
    scope = _scope()
    with _LOCK, _connect() as db:
        db.row_factory = sqlite3.Row
        row = db.execute("SELECT * FROM updates WHERE key=? AND scope=?", (_scoped_key(key, scope), scope)).fetchone()
        return _public_record(row)


def latest(chat_id):
    scope = _scope()
    with _LOCK, _connect() as db:
        db.row_factory = sqlite3.Row
        row = db.execute("SELECT * FROM updates WHERE chat_id=? AND scope=? ORDER BY updated_at DESC, message_id DESC LIMIT 1",
                         (chat_id, scope)).fetchone()
        return _public_record(row)


def save(key, state, proposal_json=None, detail=""):
    scope = _scope()
    with _LOCK, _connect() as db:
        if proposal_json is None:
            db.execute("UPDATE updates SET state=?,detail=?,updated_at=? WHERE key=? AND scope=?",
                       (state, detail[:1200], _now(), _scoped_key(key, scope), scope))
        else:
            db.execute("UPDATE updates SET state=?,proposal_json=?,detail=?,updated_at=? WHERE key=? AND scope=?",
                       (state, proposal_json, detail[:1200], _now(), _scoped_key(key, scope), scope))


def claim_apply(key):
    """Single-winner CAS scoped to the current contour; no automatic replay."""
    scope = _scope()
    with _LOCK, _connect() as db:
        result = db.execute("UPDATE updates SET state='applying', updated_at=? WHERE key=? AND scope=? AND state='ready'",
                            (_now(), _scoped_key(key, scope), scope))
        return result.rowcount == 1


def claim_cancel(key):
    """Cancel only an unclaimed ready request, atomically with claim_apply."""
    scope = _scope()
    with _LOCK, _connect() as db:
        result = db.execute("UPDATE updates SET state='cancelled', updated_at=? WHERE key=? AND scope=? AND state='ready'",
                            (_now(), _scoped_key(key, scope), scope))
        return result.rowcount == 1
