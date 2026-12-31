# Submission checklist and ledger

Deadline: 31 December 2026, 20:45 IST. Aim to submit by 17:45.

VERIFIED means that it was run and checked for this release. [TEST_REPORT.md](TEST_REPORT.md) has the measurements.

| Item | Status | Evidence |
|---|---|---|
| Fresh clone installs, builds, starts and passes tests | VERIFIED | TEST_REPORT.md |
| Continuous integration | VERIFIED | GitHub Actions on the release commit |
| Container with a read-only filesystem and no capabilities | VERIFIED | TEST_REPORT.md |
| Public demo, seven scenarios, approvals, audit, session isolation | VERIFIED | Checked from fresh sessions; final deployment in the release notes |
| Live benchmark, `qwen2.5:1.5b` | VERIFIED | 36 scenarios, 180 runs, replays identically |
| Live benchmark, `qwen2.5:3b` | VERIFIED | 36 scenarios, 144 runs |
| Scripted benchmarks | VERIFIED | 8,540 runs reproduce |
| Challenge set 1 | VERIFIED | First run 33/40. After fixes 40/40, which is a regression check |
| Challenge set 2 | VERIFIED | First and only run 26/28 |
| Stress, race and process-kill tests | VERIFIED | `stress.json`, `restart.json` |
| Read-only GitHub issue adapter | VERIFIED | Real retrieval on the public site |
| Hosted live inference, code and limits | VERIFIED | Tests, and a run against a local OpenAI-compatible server |
| Hosted live inference on the public site | BLOCKED | Needs a provider key from the entrant. The site offers replay and scripted modes |
| Deployment on Render | NOT RUN | `render.yaml` is untested |
| AgentDojo | NOT RUN | Needs rules for each of its task areas and a stronger model |
| Review by an outside person | NOT RUN | The challenge authors were AI agents |
| Official rules read | BLOCKED | The entrant must check eligibility, AI tool rules, video length and required fields |
| Video recorded and uploaded | BLOCKED | The entrant records it with [VIDEO.md](VIDEO.md) |
| Devpost form submitted | BLOCKED | The entrant submits it with [DEVPOST.md](DEVPOST.md) |

## Reduced scope

Customer support and procurement workflows and PostgreSQL were not built. They were optional in the plan.
