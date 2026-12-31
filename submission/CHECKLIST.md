# Submission checklist and ledger

Deadline: 31 December 2026, 20:45 IST. Aim to submit by 17:45.

## Quality gates

| Gate | Status | Evidence |
|---|---|---|
| Fresh clone installs, builds and passes tests | Done | Clean clone, lock files only |
| Container starts with a read-only filesystem and no capabilities | Done | Two workflows run inside, receipts verified |
| Unauthorized actions are blocked by rules | Done | `TestPolicy`, both scripted tracks |
| A changed argument invalidates approval | Done | `TestGrants`, eight kinds of change |
| Missing evidence leads to recovery or abstention | Done | `TestRecovery`, `missing_evidence` scenarios |
| Failures trigger bounded recovery | Done | `TestRecovery`, stress test |
| Duplicates cause no second effect | Done | Thread test, stress test |
| Log tampering is detected | Done | `TestAudit`, standalone verifier |
| Benchmark reproduces | Done | `scripts/check_results.py`: 0 of 4,270 runs differ |
| No secrets in the repository | Done | Pattern scan of tracked files |
| Primary workflow completes with real inference | Done | 9 of 9 clean live scenarios |
| Live benchmark results | Done | 36 scenarios, 180 runs, `live_summary.json` |
| Replay recordings and final screenshots | Done | 35 demo runs (7 scenarios, 5 configurations) replay without a model and match the recordings |
| Public repository | Done | https://github.com/Lig17/agentsentinel, CI passes |
| Public demo, checked from outside | **Open** | Vercel setup is ready. Needs the entrant's login. Blob storage is untested on Vercel. |
| Official rules read | **Open** | The page blocks automated access. Check eligibility, AI tool rules, video length and required fields. |
| Video recorded and uploaded | **Open** | `VIDEO.md` |

## Reduced scope

Customer support and procurement workflows, a real external integration, a public benchmark and PostgreSQL were not built.
They were optional in the plan, and the core came first.

## Self-assessment against the rubric

An estimate by the builders, not a prediction.

| Criterion | Estimate | For | Against |
|---|---|---|---|
| Architecture and depth (35) | 29 | Checkpointed engine, bound grants, idempotency, tested crash recovery | Single node, no sign-in |
| Innovation (25) | 17 | Evidence as an authorization condition, argument provenance, ablations | Close to published research such as CaMeL |
| Utility and scalability (25) | 15 | Clear problem, API for other agents | One synthetic workflow, throughput limited by SQLite |
| Execution and demo (15) | 11 | Side-by-side demo with real state changes | Depends on the video and a stable public demo |
