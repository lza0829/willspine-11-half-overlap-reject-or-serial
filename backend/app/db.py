from __future__ import annotations
import sqlite3
from contextlib import contextmanager
from app.config import DB_PATH


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    return conn


@contextmanager
def db():
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS devices (
          id INTEGER PRIMARY KEY,
          name TEXT NOT NULL,
          site TEXT NOT NULL,
          active TEXT NOT NULL DEFAULT '是'
        );
        CREATE TABLE IF NOT EXISTS sessions (
          id INTEGER PRIMARY KEY,
          device_id INTEGER NOT NULL,
          client_id TEXT NOT NULL,
          state TEXT NOT NULL DEFAULT '在线',
          attached_will_id INTEGER,
          opened_at TEXT NOT NULL,
          closed_at TEXT
        );
        CREATE TABLE IF NOT EXISTS wills (
          id INTEGER PRIMARY KEY,
          device_id INTEGER NOT NULL,
          session_id INTEGER,
          topic TEXT NOT NULL,
          payload TEXT NOT NULL,
          qos INTEGER NOT NULL DEFAULT 1,
          retain TEXT NOT NULL DEFAULT '否',
          state TEXT NOT NULL DEFAULT '已附着',
          at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS deliveries (
          id INTEGER PRIMARY KEY,
          will_id INTEGER NOT NULL,
          session_id INTEGER NOT NULL,
          device_id INTEGER NOT NULL,
          topic TEXT NOT NULL,
          payload TEXT NOT NULL,
          state TEXT NOT NULL DEFAULT '待投',
          reason TEXT NOT NULL DEFAULT '',
          at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS receipts (
          id INTEGER PRIMARY KEY,
          delivery_id INTEGER NOT NULL,
          code TEXT NOT NULL,
          detail TEXT NOT NULL DEFAULT '',
          at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS policy (
          id INTEGER PRIMARY KEY CHECK (id = 1),
          ttl_sec INTEGER NOT NULL,
          auto_fire TEXT NOT NULL DEFAULT '是',
          void_on_reconnect TEXT NOT NULL DEFAULT '否',
          freeze TEXT NOT NULL DEFAULT '否',
          half_occupy_listen TEXT NOT NULL DEFAULT '',
          reflush_id_listen TEXT NOT NULL DEFAULT '',
          void_scope_listen TEXT NOT NULL DEFAULT '',
          topic_replay_listen TEXT NOT NULL DEFAULT '',
          pend_gate_listen TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS inflight (
          id INTEGER PRIMARY KEY,
          session_id INTEGER NOT NULL,
          kind TEXT NOT NULL,
          target TEXT NOT NULL,
          state TEXT NOT NULL,
          policy_snap TEXT NOT NULL DEFAULT '',
          prev_state TEXT NOT NULL DEFAULT '',
          occ_ledger TEXT NOT NULL DEFAULT '',
          at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS events (
          id INTEGER PRIMARY KEY,
          device_id INTEGER NOT NULL,
          kind TEXT NOT NULL,
          detail TEXT NOT NULL DEFAULT '',
          at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS verify_proj (
          id INTEGER PRIMARY KEY,
          device_id INTEGER NOT NULL,
          kind TEXT NOT NULL,
          projection TEXT NOT NULL,
          at TEXT NOT NULL
        );
        """
    )
    # 旧库迁移：inflight 补「起手前廊态」与「占用账归属」两列，幂等。
    cols = {r[1] for r in conn.execute("PRAGMA table_info(inflight)").fetchall()}
    if "prev_state" not in cols:
        conn.execute("ALTER TABLE inflight ADD COLUMN prev_state TEXT NOT NULL DEFAULT ''")
    if "occ_ledger" not in cols:
        conn.execute("ALTER TABLE inflight ADD COLUMN occ_ledger TEXT NOT NULL DEFAULT ''")
