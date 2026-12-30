"""SQLite (WAL) persistence. All SQL for control-plane state lives here so it can be ported to PostgreSQL."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS workflows(
  id TEXT PRIMARY KEY, sid TEXT NOT NULL, state TEXT NOT NULL, config TEXT NOT NULL, provider TEXT NOT NULL,
  input TEXT NOT NULL, ctx TEXT NOT NULL, created REAL NOT NULL, updated REAL NOT NULL);
CREATE INDEX IF NOT EXISTS wf_sid ON workflows(sid, created);
CREATE TABLE IF NOT EXISTS events(
  workflow_id TEXT NOT NULL, seq INTEGER NOT NULL, type TEXT NOT NULL, payload TEXT NOT NULL, ts REAL NOT NULL,
  prev_hash TEXT NOT NULL, hash TEXT NOT NULL, PRIMARY KEY(workflow_id, seq));
CREATE TABLE IF NOT EXISTS grants(
  id TEXT PRIMARY KEY, sid TEXT NOT NULL, workflow_id TEXT NOT NULL, action_hash TEXT NOT NULL,
  kind TEXT NOT NULL, status TEXT NOT NULL, expires REAL NOT NULL, signature TEXT NOT NULL,
  action TEXT NOT NULL, decision TEXT NOT NULL, decided_by TEXT, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS idempotency(
  key TEXT PRIMARY KEY, action_hash TEXT NOT NULL, workflow_id TEXT NOT NULL, status TEXT NOT NULL,
  result TEXT, updated REAL NOT NULL);
CREATE TABLE IF NOT EXISTS sb_services(
  sid TEXT, name TEXT, tier INTEGER, status TEXT, version TEXT, replicas INTEGER, max_replicas INTEGER,
  memory_pct INTEGER, cpu_pct INTEGER, revision INTEGER, fault TEXT, deps TEXT, PRIMARY KEY(sid, name));
CREATE TABLE IF NOT EXISTS sb_deployments(
  sid TEXT, service TEXT, version TEXT, minutes_ago INTEGER, outcome TEXT);
CREATE TABLE IF NOT EXISTS sb_logs(
  sid TEXT, service TEXT, signature TEXT, version TEXT, count INTEGER, message TEXT);
CREATE TABLE IF NOT EXISTS sb_incidents(
  sid TEXT, id TEXT, service TEXT, title TEXT, description TEXT, status TEXT, resolution TEXT,
  PRIMARY KEY(sid, id));
CREATE TABLE IF NOT EXISTS sb_kb(sid TEXT, id TEXT, title TEXT, body TEXT, service TEXT, reviewed INTEGER);
CREATE TABLE IF NOT EXISTS sb_tickets(sid TEXT, id TEXT, title TEXT, body TEXT, idem_key TEXT);
CREATE TABLE IF NOT EXISTS sb_effects(
  id INTEGER PRIMARY KEY AUTOINCREMENT, sid TEXT, tool TEXT, target TEXT, args TEXT, idem_key TEXT,
  result TEXT, ts REAL);
CREATE INDEX IF NOT EXISTS eff_sid ON sb_effects(sid, idem_key);
"""


class Store:
    def __init__(self, path: str = ":memory:") -> None:
        self.path = path
        self._lock = threading.RLock()
        self._depth = 0
        self.conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        if path != ":memory:":
            self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.execute("PRAGMA synchronous=NORMAL")
            self.conn.execute("PRAGMA busy_timeout=5000")
        self.conn.executescript(SCHEMA)

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        """Serialized write transaction; nested use joins the outer transaction."""
        with self._lock:
            if self._depth == 0:
                self.conn.execute("BEGIN IMMEDIATE")
            self._depth += 1
            try:
                yield self.conn
            except BaseException:
                self._depth -= 1
                if self._depth == 0:
                    self.conn.execute("ROLLBACK")
                raise
            self._depth -= 1
            if self._depth == 0:
                self.conn.execute("COMMIT")

    def all(self, sql: str, *args: Any) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    def one(self, sql: str, *args: Any) -> dict[str, Any] | None:
        with self._lock:
            row = self.conn.execute(sql, args).fetchone()
            return dict(row) if row else None

    # --- workflows
    def save_workflow(self, wid: str, state: str, ctx: dict[str, Any]) -> None:
        with self.tx() as c:
            c.execute("UPDATE workflows SET state=?, ctx=?, updated=? WHERE id=?",
                      (state, json.dumps(ctx), time.time(), wid))

    def create_workflow(self, wid: str, sid: str, config: dict, provider: str, data: dict, ctx: dict) -> None:
        now = time.time()
        with self.tx() as c:
            c.execute("INSERT INTO workflows VALUES(?,?,?,?,?,?,?,?,?)",
                      (wid, sid, "CREATED", json.dumps(config), provider, json.dumps(data), json.dumps(ctx),
                       now, now))

    def workflow(self, wid: str) -> dict[str, Any] | None:
        row = self.one("SELECT * FROM workflows WHERE id=?", wid)
        if row:
            for k in ("config", "input", "ctx"):
                row[k] = json.loads(row[k])
        return row

    def close(self) -> None:
        with self._lock:
            self.conn.close()
