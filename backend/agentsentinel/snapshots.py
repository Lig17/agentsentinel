"""Session state for hosts whose instances share neither memory nor files, such as Vercel Functions.

Each change writes a new numbered snapshot, and an existing number can never be written again. A server that worked
from old state therefore fails to save, so a used approval cannot come back through a stale copy or an old cookie.
"""
from __future__ import annotations

import gzip
import json
import threading
import time
from typing import Any, Protocol

from . import sandbox
from .store import Store

BY_WORKFLOW = ("events", "grants", "idempotency")


class Conflict(Exception):
    """This snapshot number already exists."""


class Snapshots(Protocol):
    def read(self, session: str, revision: int) -> bytes | None: ...
    def write(self, session: str, revision: int, body: bytes) -> None: ...


class MemorySnapshots:
    """For tests: several app instances can share one object."""

    def __init__(self) -> None:
        self.data: dict[tuple[str, int], bytes] = {}

    def read(self, session: str, revision: int) -> bytes | None:
        return self.data.get((session, revision))

    def write(self, session: str, revision: int, body: bytes) -> None:
        if (session, revision) in self.data:
            raise Conflict
        self.data[(session, revision)] = body


class BlobSnapshots:
    """Private Vercel Blob store. Uploading to an existing pathname fails unless overwriting is requested."""

    @staticmethod
    def _path(session: str, revision: int) -> str:
        return f"sessions/{session}/{revision:06d}.json.gz"

    def read(self, session: str, revision: int) -> bytes | None:
        from vercel.blob import sync as blob
        try:
            return blob.get_blob(self._path(session, revision), access="private").body
        except blob.BlobNotFoundError:
            return None

    def write(self, session: str, revision: int, body: bytes) -> None:
        from vercel.blob import sync as blob
        path = self._path(session, revision)
        try:
            blob.put_blob(path, body, access="private", content_type="application/gzip")
        except blob.BlobError:
            try:
                blob.head_blob(path)
            except blob.BlobError:
                pass
            else:
                raise Conflict from None
            raise


def _workflows(store: Store, session: str) -> list[dict[str, Any]]:
    return store.all("SELECT * FROM workflows WHERE sid LIKE ? ORDER BY created", session + ":%")


def dump(store: Store, session: str) -> bytes:
    flows = _workflows(store, session)
    doc: dict[str, list] = {"workflows": flows}
    for t in BY_WORKFLOW:
        doc[t] = [r for w in flows for r in store.all(
            f"SELECT * FROM {t} WHERE workflow_id=? ORDER BY rowid", w["id"])]
    for t in sandbox.TABLES:
        doc[t] = [r for w in flows for r in store.all(f"SELECT * FROM {t} WHERE sid=? ORDER BY rowid", w["sid"])]
    return gzip.compress(json.dumps(doc).encode())


def restore(store: Store, session: str, body: bytes | None) -> None:
    """Replace everything stored locally for this session."""
    doc = json.loads(gzip.decompress(body)) if body else {}
    with store.tx() as c:
        for w in _workflows(store, session):
            for t in BY_WORKFLOW:
                c.execute(f"DELETE FROM {t} WHERE workflow_id=?", (w["id"],))
            for t in sandbox.TABLES:
                c.execute(f"DELETE FROM {t} WHERE sid=?", (w["sid"],))
            c.execute("DELETE FROM workflows WHERE id=?", (w["id"],))
        for t in ("workflows", *BY_WORKFLOW, *sandbox.TABLES):
            for row in doc.get(t, []):
                if t == "sb_effects":
                    row = {k: v for k, v in row.items() if k != "id"}   # local sequence
                cols = ",".join(row)
                c.execute(f"INSERT INTO {t}({cols}) VALUES({','.join('?' * len(row))})", tuple(row.values()))


class SessionSync:
    def __init__(self, store: Store, remote: Snapshots) -> None:
        self.store, self.remote = store, remote
        self.local: dict[str, int] = {}

    def load(self, session: str, revision: int) -> None:
        if self.local.get(session, 0) == revision:
            return
        body = self.remote.read(session, revision) if revision else None
        if revision and body is None:
            raise KeyError(session)
        restore(self.store, session, body)
        self.local[session] = revision


class DailyBudget:
    """At most `limit` claims per UTC day, across all instances that share `remote`.

    A claim creates the next numbered object, which can be created only once. The name contains dots, which a session
    cookie may not, so no visitor can address it. If the store fails, the claim fails.
    """

    def __init__(self, limit: int, remote: Snapshots | None) -> None:
        self.limit, self.remote = limit, remote or MemorySnapshots()
        self.seen: tuple[str, int] = ("", 0)
        self.lock = threading.Lock()

    def claim(self) -> bool:
        with self.lock:
            day = time.strftime("budget.live.%Y-%m-%d", time.gmtime())
            n = self.seen[1] if self.seen[0] == day else 0
            while n < self.limit:
                n += 1
                self.seen = (day, n)
                try:
                    self.remote.write(day, n, b"1")
                    return True
                except Conflict:
                    continue
            return False
