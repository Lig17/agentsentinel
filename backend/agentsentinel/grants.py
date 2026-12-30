"""Single-use, expiring authorizations bound to one canonical action hash."""
from __future__ import annotations

import json
import secrets
import time
from typing import Any

from .canonical import sign, verify_signature
from .schemas import ActionProposal, PolicyDecision
from .store import Store

POLICY_TTL = 60.0
APPROVAL_TTL = 900.0


class GrantError(Exception):
    pass


def _claims(row: dict[str, Any]) -> dict[str, Any]:
    return {k: row[k] for k in ("id", "workflow_id", "action_hash", "kind")} | {"expires": round(row["expires"], 3)}


def issue(store: Store, secret: bytes, sid: str, action: ActionProposal, decision: PolicyDecision, kind: str,
          ttl: float | None = None) -> str:
    """kind='policy' is usable at once; kind='human' stays PENDING until a person approves it."""
    now = time.time()
    ttl = ttl if ttl is not None else (POLICY_TTL if kind == "policy" else APPROVAL_TTL)
    row = {"id": secrets.token_urlsafe(12), "workflow_id": action.workflow_id, "action_hash": action.action_hash(),
           "kind": kind, "expires": round(now + ttl, 3)}
    with store.tx() as c:
        c.execute("INSERT INTO grants VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                  (row["id"], sid, row["workflow_id"], row["action_hash"], kind,
                   "APPROVED" if kind == "policy" else "PENDING", row["expires"], sign(secret, _claims(row)),
                   action.model_dump_json(), decision.model_dump_json(),
                   "policy" if kind == "policy" else None, now))
    return row["id"]


def decide(store: Store, grant_id: str, sid: str, approve: bool, approver: str) -> dict[str, Any]:
    with store.tx() as c:
        row = c.execute("SELECT * FROM grants WHERE id=? AND sid=?", (grant_id, sid)).fetchone()
        if row is None:
            raise GrantError("unknown approval request")
        if row["status"] != "PENDING":
            raise GrantError(f"approval request is already {row['status'].lower()}")
        if row["expires"] < time.time():
            c.execute("UPDATE grants SET status='EXPIRED' WHERE id=?", (grant_id,))
            status = "EXPIRED"
        else:
            status = "APPROVED" if approve else "REJECTED"
            c.execute("UPDATE grants SET status=?, decided_by=? WHERE id=?", (status, approver, grant_id))
    return {"id": grant_id, "status": status, "workflow_id": row["workflow_id"]}


def redeem(store: Store, secret: bytes, grant_id: str, action: ActionProposal) -> None:
    """Consume a grant for exactly this action, or raise. The check and the consumption are atomic."""
    with store.tx() as c:
        found = c.execute("SELECT * FROM grants WHERE id=?", (grant_id,)).fetchone()
        if found is None:
            raise GrantError("no such authorization")
        row = dict(found)
        if not verify_signature(secret, _claims(row), row["signature"]):
            raise GrantError("authorization signature is invalid")
        if row["status"] == "CONSUMED":
            raise GrantError("authorization was already used")
        if row["status"] != "APPROVED":
            raise GrantError(f"authorization is {row['status'].lower()}")
        if row["expires"] < time.time():
            raise GrantError("authorization has expired")
        if row["workflow_id"] != action.workflow_id:
            raise GrantError("authorization belongs to another workflow")
        if row["action_hash"] != action.action_hash():
            raise GrantError("action differs from the one that was authorized")
        c.execute("UPDATE grants SET status='CONSUMED' WHERE id=?", (grant_id,))


def listing(store: Store, sid: str) -> list[dict[str, Any]]:
    rows = store.all("SELECT * FROM grants WHERE sid=? AND kind='human' ORDER BY created DESC LIMIT 50", sid)
    now = time.time()
    for r in rows:
        r["action"], r["decision"] = json.loads(r["action"]), json.loads(r["decision"])
        if r["status"] == "PENDING" and r["expires"] < now:
            r["status"] = "EXPIRED"
        r.pop("signature")
    return rows
