"""Vercel entrypoint. Elsewhere, run `uvicorn --factory agentsentinel.api:create_app` instead."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "backend"))
os.environ.setdefault("AGENTSENTINEL_DB", "/tmp/agentsentinel.db")
os.environ.setdefault("AGENTSENTINEL_WEB", str(ROOT / "public"))

from agentsentinel.api import create_app

if os.environ.get("VERCEL") and not os.environ.get("AGENTSENTINEL_SECRET"):
    raise RuntimeError("AGENTSENTINEL_SECRET must be set, because instances have to share one signing key")

app = create_app()
