"""Hash-chained audit log.

The chain detects edits, deletions in the middle and reordering. It does not by itself stop an attacker who
can rewrite the whole log: the signed head in each receipt (or an externally stored copy of it) is what makes
a full rewrite or a truncated tail detectable, and only while the signing key is not compromised.
"""
from __future__ import annotations

import json
import time
from typing import Any

from .canonical import sha256, sign, verify_signature
from .store import Store

GENESIS = "0" * 64


def event_hash(workflow_id: str, seq: int, etype: str, payload: Any, ts: float, prev: str) -> str:
    return sha256({"workflow_id": workflow_id, "seq": seq, "type": etype, "payload": payload,
                   "ts": round(ts, 6), "prev_hash": prev})


def append(store: Store, workflow_id: str, etype: str, payload: dict[str, Any]) -> dict[str, Any]:
    payload = json.loads(json.dumps(payload))
    with store.tx() as c:
        last = c.execute("SELECT seq, hash FROM events WHERE workflow_id=? ORDER BY seq DESC LIMIT 1",
                         (workflow_id,)).fetchone()
        seq, prev = (last["seq"] + 1, last["hash"]) if last else (1, GENESIS)
        ts = round(time.time(), 6)
        digest = event_hash(workflow_id, seq, etype, payload, ts, prev)
        c.execute("INSERT INTO events VALUES(?,?,?,?,?,?,?)",
                  (workflow_id, seq, etype, json.dumps(payload), ts, prev, digest))
    return {"workflow_id": workflow_id, "seq": seq, "type": etype, "payload": payload, "ts": ts,
            "prev_hash": prev, "hash": digest}


def events(store: Store, workflow_id: str, after: int = 0) -> list[dict[str, Any]]:
    rows = store.all("SELECT * FROM events WHERE workflow_id=? AND seq>? ORDER BY seq", workflow_id, after)
    for r in rows:
        r["payload"] = json.loads(r["payload"])
    return rows


def verify_chain(chain: list[dict[str, Any]], expected_head: str | None = None) -> dict[str, Any]:
    """Recompute every link. Pure function: needs no database, key or trust in the producer."""
    prev = GENESIS
    for i, e in enumerate(chain, start=1):
        if e["seq"] != i:
            return {"valid": False, "checked": i - 1, "error": f"expected event {i}, found {e['seq']}"}
        if e["prev_hash"] != prev:
            return {"valid": False, "checked": i - 1, "error": f"event {i} does not link to event {i - 1}"}
        if event_hash(e["workflow_id"], e["seq"], e["type"], e["payload"], e["ts"], prev) != e["hash"]:
            return {"valid": False, "checked": i - 1, "error": f"event {i} content does not match its hash"}
        prev = e["hash"]
    if expected_head is not None and prev != expected_head:
        return {"valid": False, "checked": len(chain), "error": "chain head differs from the signed head"}
    return {"valid": True, "checked": len(chain), "head": prev, "error": None}


def receipt(store: Store, secret: bytes, workflow_id: str) -> dict[str, Any]:
    wf = store.workflow(workflow_id)
    if wf is None:
        raise KeyError(workflow_id)
    chain = events(store, workflow_id)
    actions = []
    for e in chain:
        if e["type"] in ("action.executed", "action.blocked", "action.failed"):
            actions.append({**e["payload"], "event_seq": e["seq"], "previous_event_hash": e["prev_hash"],
                            "event_hash": e["hash"]})
    body = {"workflow_id": workflow_id, "state": wf["state"], "configuration": wf["config"]["id"],
            "provider": wf["provider"], "events": len(chain), "head": chain[-1]["hash"] if chain else GENESIS,
            "usage": wf["ctx"].get("usage", {}), "actions": actions}
    return {"receipt": body, "signature": sign(secret, body), "algorithm": "HMAC-SHA256", "chain": chain}


def verify_receipt(secret: bytes, doc: dict[str, Any]) -> dict[str, Any]:
    if not verify_signature(secret, doc["receipt"], doc["signature"]):
        return {"valid": False, "checked": 0, "error": "receipt signature is invalid"}
    return verify_chain(doc["chain"], doc["receipt"]["head"])
