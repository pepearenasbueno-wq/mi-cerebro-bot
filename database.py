import os
import sqlite3
import json
from datetime import datetime
from contextlib import contextmanager

DB_PATH = os.getenv("DB_PATH", "cerebro.db")


@contextmanager
def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db():
    with get_conn() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                message_id INTEGER,
                type TEXT NOT NULL,
                raw_content TEXT,
                processed_content TEXT,
                status TEXT DEFAULT 'pending',
                reminder_sent_at TEXT,
                second_reminder_sent_at TEXT,
                archived_at TEXT,
                reappear_at TEXT,
                created_at TEXT DEFAULT (datetime('now')),
                updated_at TEXT DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY,
                username TEXT,
                first_name TEXT,
                created_at TEXT DEFAULT (datetime('now'))
            );

            CREATE INDEX IF NOT EXISTS idx_items_user_id ON items(user_id);
            CREATE INDEX IF NOT EXISTS idx_items_status ON items(status);
            CREATE INDEX IF NOT EXISTS idx_items_reappear ON items(reappear_at);
        """)


def upsert_user(user_id: int, username: str, first_name: str):
    with get_conn() as conn:
        conn.execute("""
            INSERT INTO users (id, username, first_name)
            VALUES (?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                username = excluded.username,
                first_name = excluded.first_name
        """, (user_id, username, first_name))


def save_item(user_id: int, message_id: int, item_type: str, raw_content: str) -> int:
    with get_conn() as conn:
        cursor = conn.execute("""
            INSERT INTO items (user_id, message_id, type, raw_content, status)
            VALUES (?, ?, ?, ?, 'pending')
        """, (user_id, message_id, item_type, raw_content))
        return cursor.lastrowid


def update_processed(item_id: int, processed_content: dict):
    with get_conn() as conn:
        conn.execute("""
            UPDATE items SET
                processed_content = ?,
                updated_at = datetime('now')
            WHERE id = ?
        """, (json.dumps(processed_content), item_id))


def get_pending_items_to_remind():
    """Items procesados que aún no recibieron primer recordatorio."""
    with get_conn() as conn:
        rows = conn.execute("""
            SELECT * FROM items
            WHERE status = 'pending'
              AND processed_content IS NOT NULL
              AND reminder_sent_at IS NULL
        """).fetchall()
        return [dict(r) for r in rows]


def get_items_for_second_reminder(hours_threshold: int = 4):
    """Items con primer recordatorio enviado hace más de X horas sin reacción."""
    with get_conn() as conn:
        rows = conn.execute("""
            SELECT * FROM items
            WHERE status = 'pending'
              AND reminder_sent_at IS NOT NULL
              AND second_reminder_sent_at IS NULL
              AND datetime(reminder_sent_at, '+' || ? || ' hours') <= datetime('now')
        """, (hours_threshold,)).fetchall()
        return [dict(r) for r in rows]


def get_items_to_reappear():
    """Items archivados cuya fecha de reaparición ya llegó."""
    with get_conn() as conn:
        rows = conn.execute("""
            SELECT * FROM items
            WHERE status = 'archived'
              AND reappear_at IS NOT NULL
              AND datetime(reappear_at) <= datetime('now')
        """).fetchall()
        return [dict(r) for r in rows]


def mark_reminder_sent(item_id: int):
    with get_conn() as conn:
        conn.execute("""
            UPDATE items SET
                reminder_sent_at = datetime('now'),
                status = 'reminded',
                updated_at = datetime('now')
            WHERE id = ?
        """, (item_id,))


def mark_second_reminder_sent(item_id: int):
    with get_conn() as conn:
        conn.execute("""
            UPDATE items SET
                second_reminder_sent_at = datetime('now'),
                updated_at = datetime('now')
            WHERE id = ?
        """, (item_id,))


def mark_done(item_id: int):
    with get_conn() as conn:
        conn.execute("""
            UPDATE items SET
                status = 'done',
                updated_at = datetime('now')
            WHERE id = ?
        """, (item_id,))


def mark_later(item_id: int, days: int = 2):
    with get_conn() as conn:
        conn.execute("""
            UPDATE items SET
                status = 'pending',
                reminder_sent_at = NULL,
                second_reminder_sent_at = NULL,
                reappear_at = datetime('now', '+' || ? || ' days'),
                updated_at = datetime('now')
            WHERE id = ?
        """, (days, item_id))


def mark_ignored(item_id: int, reappear_days: int):
    with get_conn() as conn:
        conn.execute("""
            UPDATE items SET
                status = 'archived',
                archived_at = datetime('now'),
                reappear_at = datetime('now', '+' || ? || ' days'),
                updated_at = datetime('now')
            WHERE id = ?
        """, (reappear_days, item_id))


def reactivate_item(item_id: int):
    with get_conn() as conn:
        conn.execute("""
            UPDATE items SET
                status = 'pending',
                reminder_sent_at = NULL,
                second_reminder_sent_at = NULL,
                archived_at = NULL,
                reappear_at = NULL,
                updated_at = datetime('now')
            WHERE id = ?
        """, (item_id,))


def get_last_reminded_item(user_id: int) -> dict | None:
    """Devuelve el último item recordado al usuario (para procesar respuestas)."""
    with get_conn() as conn:
        row = conn.execute("""
            SELECT * FROM items
            WHERE user_id = ?
              AND status IN ('reminded', 'pending')
              AND reminder_sent_at IS NOT NULL
            ORDER BY reminder_sent_at DESC
            LIMIT 1
        """, (user_id,)).fetchone()
        return dict(row) if row else None


def get_item_by_id(item_id: int) -> dict | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        return dict(row) if row else None
