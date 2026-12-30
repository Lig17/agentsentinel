"""Canonical serialization, hashing and signing. Everything that binds an approval to an action uses this."""
from __future__ import annotations

import hashlib
import hmac
import json
import unicodedata
from typing import Any


def _normalize(value: Any) -> Any:
    if isinstance(value, str):
        return unicodedata.normalize("NFC", value)
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError("canonical objects require string keys")
            norm = unicodedata.normalize("NFC", key)
            if norm in out:
                raise ValueError(f"duplicate key after normalization: {norm!r}")
            out[norm] = _normalize(item)
        return out
    if isinstance(value, (list, tuple)):
        return [_normalize(v) for v in value]
    if value is None or isinstance(value, (bool, int, float)):
        return value
    raise TypeError(f"cannot canonicalize {type(value).__name__}")


def canonical_json(value: Any) -> str:
    return json.dumps(_normalize(value), sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False)


def sha256(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode()).hexdigest()


def sign(secret: bytes, value: Any) -> str:
    return hmac.new(secret, canonical_json(value).encode(), hashlib.sha256).hexdigest()


def verify_signature(secret: bytes, value: Any, signature: str) -> bool:
    return hmac.compare_digest(sign(secret, value), signature)
