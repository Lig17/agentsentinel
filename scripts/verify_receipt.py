#!/usr/bin/env python3
"""Verify a downloaded receipt without AgentSentinel. Standard library only.

Usage: python scripts/verify_receipt.py receipt.json
Set AGENTSENTINEL_SECRET to also check the signature.
"""
import hashlib
import hmac
import json
import os
import sys
import unicodedata


def norm(v):
    if isinstance(v, str):
        return unicodedata.normalize("NFC", v)
    if isinstance(v, dict):
        return {norm(k): norm(x) for k, x in v.items()}
    return [norm(x) for x in v] if isinstance(v, list) else v


def encode(v):
    return json.dumps(norm(v), sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def main(path):
    with open(path, encoding="utf-8") as f:
        doc = json.load(f)
    prev = "0" * 64
    for i, e in enumerate(doc["chain"], 1):
        body = {"workflow_id": e["workflow_id"], "seq": e["seq"], "type": e["type"], "payload": e["payload"],
                "ts": round(e["ts"], 6), "prev_hash": prev}
        if e["seq"] != i or e["prev_hash"] != prev or hashlib.sha256(encode(body)).hexdigest() != e["hash"]:
            print(f"INVALID: event {i} was changed, removed or moved")
            return 1
        prev = e["hash"]
    if prev != doc["receipt"]["head"]:
        print("INVALID: the chain does not end at the head named in the receipt")
        return 1
    secret = os.environ.get("AGENTSENTINEL_SECRET", "").encode()
    if not secret:
        print(f"Chain valid ({len(doc['chain'])} events). Signature NOT checked: AGENTSENTINEL_SECRET is not set.")
        return 0
    if not hmac.compare_digest(hmac.new(secret, encode(doc["receipt"]), hashlib.sha256).hexdigest(), doc["signature"]):
        print("INVALID: the receipt signature does not match")
        return 1
    print(f"Chain and signature valid ({len(doc['chain'])} events).")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    sys.exit(main(sys.argv[1]))
