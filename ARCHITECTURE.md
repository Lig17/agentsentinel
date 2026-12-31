# Architecture

```mermaid
flowchart LR
  U[Incident] --> O[Orchestrator<br/>state machine + checkpoints]
  O --> P[Planner<br/>model]
  O --> E[Evidence agent<br/>rules]
  O --> R[Responder<br/>model]
  R -->|typed proposal| A[Policy engine<br/>rules only]
  A -->|ALLOW: grant| X[Execution worker]
  A -->|REQUIRE_APPROVAL| H[Person] -->|grant| X
  A -->|DENY / ABSTAIN| O
  X --> G[Tool gateway] --> S[(Sandbox services)]
  E --> G
  X --> V[Verifier<br/>rules] --> O
  O --> L[(SQLite WAL<br/>state, grants, ledger, audit chain)]
```

The model fills two roles: planner and responder. The other roles are deterministic code, because their work can be
checked exactly. The model has no path to a tool. It returns JSON, and the schema has no field for approval.

## Workflow states

`CREATED → PLANNING → GATHERING_EVIDENCE → PROPOSING → AUTHORIZING → (AWAITING_APPROVAL) → EXECUTING → VERIFYING →
REPORTING → COMPLETED`, plus `ESCALATED` and `FAILED`. Transitions are listed in `schemas.TRANSITIONS`, and any other
transition raises an error. There is no transition from `PROPOSING` to `EXECUTING`. Each transition saves the
workflow and its audit event in one database transaction, and that is the checkpoint.

## Authorization

A proposal holds the agent, workflow, tool, normalized arguments, target, operation, evidence references, provenance,
permissions, risk, approval flag, idempotency key and the target's expected revision.

| Rule | Failure leads to |
|---|---|
| R1 The tool exists and the arguments match its schema | DENY |
| R2 The agent's role holds the tool's permission | DENY |
| R3 The target is the affected service or a declared dependency | DENY |
| R4 Each argument value appears in a system of record | DENY if only untrusted or unreviewed text contains it, ABSTAIN if nothing does |
| R5 Required evidence is retrieved, visible to the model, cited, consistent and supportive | ABSTAIN |
| R6 Risk is below the threshold | REQUIRE_APPROVAL |

An allowed action gets a **grant**: single use, expiring, signed with HMAC, and tied to the SHA-256 of the canonical
action. The worker recomputes the hash from the action it is about to run. A change to any bound field makes the grant
useless. Human approval uses the same mechanism.

R4 exempts `replicas`, which is computed, not copied. R5 limits it to at most twice the current count.

## Evidence gaps

| Gap | Detected when |
|---|---|
| Retrieval failure | The tool failed or returned no records after retries |
| Missing | A required kind was never collected |
| Context omission | It was retrieved, but did not fit in the model's context |
| Utilization failure | It was visible, but the proposal does not cite it |
| Conflict | Two systems of record report different running versions |
| Stale | A required reading is older than 15 minutes, undated or dated in the future |
| Unsupported action | The facts do not meet the runbook condition for this action |

All checks are rules. No model-based evidence assessment is used. The engine then retrieves again, reorders the context,
asks the model again with the reason, or hands over to a person after three replans.

## Trust

Evidence separates `facts` (machine-generated fields) from `text` (free text), each with its own trust level: system,
internal or untrusted. A message between agents takes the lowest trust of its contents, so relaying never raises it.
After a proposal is denied, or after the facts have contradicted two proposals, untrusted text is withheld from the next prompt. Its machine-generated facts stay.

## External evidence

`github.py` can fetch one public issue and its repository's status, read-only, from a fixed list of repositories. The source,
time and SHA-256 enter the audit chain before any agent sees the text, and the text joins the incident report as untrusted.
Remediation never leaves the sandbox.

## Reliability

- Four attempts with exponential backoff and jitter, a timeout for each tool, and a circuit breaker for each tool within
  a workflow run.
- Output schemas are validated, so an HTML error page never becomes evidence.
- Budgets limit model calls, tool calls, tokens and replans.
- The idempotency key covers the incident, tool and arguments. The ledger and the sandbox tool both check it.
- Writes carry the service revision seen in the evidence. If the service changed since, the write is refused and evidence
  is gathered again.
- If a write times out, the engine reads the service's state instead of guessing.

There are no automatic compensating actions. If verification fails, the engine gathers evidence again, then escalates.

## Persistence

All control-plane SQL uses parameters and one `Store` class. Moving to PostgreSQL means replacing that class and a few
SQLite-specific statements (`BEGIN IMMEDIATE`, `PRAGMA`, `rowid`). That has not been done.
