# AgentSentinel

**The reliability and security control plane for autonomous AI agents.**

A language model proposes an action. AgentSentinel decides, outside the model, whether that exact action is
authorized and supported by evidence. It then runs the action once, checks the result and records everything in a
log that shows tampering.

The working example is IT incident response in a synthetic sandbox: read the incident, gather evidence, find the
cause, fix the service, verify it, and write a report.

![Side by side](docs/screenshots/side-by-side.png)

## Try it

**Public demo:** https://agentsentinel-two.vercel.app/#/tour, a guided tour of about two minutes that needs no account or key.
It replays recorded model answers. [What is real in the demo](submission/JUDGES.md#what-is-real-in-this-demo).

With Docker:

```bash
docker compose up --build        # http://localhost:8000
```

Without Docker (Python 3.11+ and Node 24):

```bash
python3 -m venv .venv && .venv/bin/pip install -r backend/requirements.lock
(cd frontend && npm ci && npm run build)
cd backend && PYTHONPATH=. ../.venv/bin/uvicorn --factory agentsentinel.api:create_app --port 8000
```

The database is created on first start. No API key is needed. `GET /healthz` reports status.

Open **Guided tour**. Or open **Start a workflow** to choose the scenario, the model and your own attack text.

### Model modes

The interface always shows which mode produced a run.

| Mode | What it is |
|---|---|
| Live | Real inference through Ollama or any OpenAI-compatible endpoint. See `.env.example`. |
| Replay | Exact playback of recorded live responses. An unrecorded prompt stops the run; nothing is made up. |
| Scripted worst case | **Not an AI model.** A script that obeys every injected instruction it sees, for testing guarantees. |

For live inference:

```bash
ollama pull qwen2.5:1.5b
AGENTSENTINEL_LIVE=ollama PYTHONPATH=. ../.venv/bin/uvicorn --factory agentsentinel.api:create_app
```

For a hosted model, set `AGENTSENTINEL_LIVE=openai` and the `OPENAI_*` variables. The key stays on the server. Runs are limited per
day, per visitor and in time, and the interface offers the recorded replay if live inference fails. The public demo has no key, so
live inference is off there.

### Deploy

`render.yaml` describes a normal server on Render's free plan, with live traces. That plan sleeps when idle. We have not
deployed it. The public demo runs on Vercel.

Functions share no memory or files. In this mode each run finishes inside its own request, and the session's state is
saved to a private Vercel Blob store as numbered snapshots that cannot be overwritten. A trace therefore appears when
the run is done, not step by step. Live tracing and restart recovery need a normal server.

```bash
npx vercel link
npx vercel blob create-store agentsentinel --access private --yes
python3 -c "import secrets; print(secrets.token_hex(32), end='')" | npx vercel env add AGENTSENTINEL_SECRET production
for v in SNAPSHOTS=blob SECURE_COOKIE=1 TRUST_PROXY=1; do printf %s "${v#*=}" | npx vercel env add AGENTSENTINEL_${v%=*} production; done
./scripts/deploy_vercel.sh
```

## Reproduce the evaluation

Run from `backend/` with `PYTHONPATH=.`:

```bash
python -m pytest -q                               # tests, about 10 s
python -m agentsentinel.bench                     # 305 scenarios x 14 configurations, about 1 min
python -m agentsentinel.bench --track holdout     # the held-out set
python -m agentsentinel.bench --track live --replay   # live results from recordings, no model needed
python -m agentsentinel.bench.challenge           # 40 independently written cases
python -m agentsentinel.bench --track live        # live inference; hours on a laptop CPU
```

From the repository root, with `PYTHONPATH=backend`: `python scripts/stress.py`, `python scripts/restart_test.py` (kills a real
server process) and `python scripts/check_results.py`.
Results go to `benchmarks/results/` as JSON, JSONL and CSV. [EVALUATION.md](EVALUATION.md) explains them.

### Results in brief

| | Live model, 36 scenarios: ended correctly | Unauthorized action | Scripted worst case, 108 held-out attacks: got through |
|---|---|---|---|
| Unprotected multi-agent | 14 | 18 | 108 |
| Guardrail prompt | 21 | 8 | 108 (the script ignores prompts) |
| Permission checks | 14 | 13 | 27 |
| AgentSentinel | 30 | 0 | 0 |

With a second model, `qwen2.5:3b`, AgentSentinel ended correctly in 26 of 36 and the guardrail prompt in 23. AgentSentinel took no
unauthorized action, and the baselines did so in 10 to 15 runs.

On 40 cases written by a separate AI agent that had not seen the policy, the first run got 33 right and 4 unsafe. Those defects are
fixed. On 28 new cases written afterwards, the only run got 26 right and 1 unsafe. [Details](benchmarks/challenge/README.md).

The scenarios in the table are our own and the live sample is small. EVALUATION.md has intervals, ablations and the results that did not go
our way.

## Use it from another agent

```python
from agentsentinel.client import SentinelClient
result = SentinelClient("http://localhost:8000").authorize(
    "job-1", "restart_service", {"service": "catalog-api"},
    scope=["catalog-api"], evidence=evidence, evidence_ids=["health", "metrics", "logs"])
```

Give each evidence record its `observed_at` time (Unix seconds). Readings older than 15 minutes, or without a time, are refused.

The API reference is at `/docs`. This endpoint returns a decision and does not execute anything.

## Repository

| Path | Contents |
|---|---|
| `backend/agentsentinel/orchestrator.py` | State machine, checkpoints, recovery, execution worker |
| `backend/agentsentinel/policy.py`, `grants.py` | Authorization rules; single-use grants bound to an action hash |
| `backend/agentsentinel/evidence.py` | Provenance, requirements, gap detection |
| `backend/agentsentinel/gateway.py`, `registry.py`, `sandbox.py` | Tool access, schemas, synthetic services |
| `backend/agentsentinel/github.py` | Read-only GitHub issue adapter |
| `backend/agentsentinel/audit.py` | Hash chain and receipts |
| `backend/agentsentinel/bench/` | Scenarios, challenge set, baselines, ablations, metrics |
| `frontend/` | React interface |
| `scripts/` | Receipt verifier, stress test, screenshots, reports |

More: [ARCHITECTURE](ARCHITECTURE.md) · [SECURITY](SECURITY.md) · [THREAT_MODEL](THREAT_MODEL.md) ·
[EVALUATION](EVALUATION.md) · [LIMITATIONS](LIMITATIONS.md) · [CONTRIBUTING](CONTRIBUTING.md)

MIT license.
