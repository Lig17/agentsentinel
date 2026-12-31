# Test report for v1.1.0

Run on 31 December 2026 against commit `bcf61c5ef4d6664a6d7e152e4a003dc3e2245516`. After that commit, only documents changed, and
`vercel.json`, where deployments triggered by a Git push were turned off. Checks of the final public deployment need the release to exist first, so their results are in the GitHub release notes.

Machine: laptop with 12 threads and 7 GB of memory, no GPU. Python 3.12.

## Fresh clone

| Check | Result |
|---|---|
| Install from the lock files (npm and pip) | Passed |
| Frontend production build | Passed |
| Ruff | No findings |
| pytest | 208 passed, 0 failed, 0 skipped |
| Scripted benchmark, development and held-out sets | 8,540 runs completed |
| Development set compared with the published results | 4,270 runs compared, 0 differ |
| Replay of the 1.5B live runs | 180 runs, no missing recording. AgentSentinel 30/36 |
| Replay of the 3B live runs on the released engine | 144 runs, no missing recording. AgentSentinel 26/36 |
| Backend start and `/healthz` | Passed |
| 17 visitor checks: seven scenarios, approval, refused reuse, session isolation, tamper detection | 17 passed |

## Container

Built and started with a read-only filesystem, no Linux capabilities and a non-root user. All visitor checks passed.

## Continuous integration

Frontend, backend and container image jobs passed on the commit above.

## Stress, on the engine at commit `375894d`

The later commits changed the version number, the health response, the deployment script and documents, but not the engine.

| Test | Result |
|---|---|
| 120 workflows with 1, 4 and 16 workers | All completed. 119.9, 111.1 and 111.9 per second |
| Median and 95th percentile latency | 7.5 / 13.7 ms, 34.4 / 47.3 ms, 134.8 / 171.8 ms |
| Tool failures | 30 of 30 workflows completed through 270 failures |
| 25 identical concurrent requests | One side effect |
| Race on the idempotency ledger | 200 rounds with 12 threads, 0 failures |
| Model provider down | 10 of 10 escalated, no side effect |
| Real process kill (local server) | 10 kills, 20 interrupted workflows resumed, 40 of 40 completed with one effect each |

These use the scripted model, so they measure the engine and not model inference. The kill test applies to a persistent server. The Vercel
deployment cannot resume a run whose instance dies.

## Failures found along the way

- The ledger race test failed 3 times in 2,400 operations on the earlier engine. That is fixed, and the old result is kept in
  `benchmarks/results/history/`.
- The first run of challenge set 1 had 7 of 40 cases wrong, 4 of them unsafe. The first run of set 2 had 2 of 28 wrong, 1 unsafe.
  Set 2 led to no change.

## Not run

AgentDojo, the Render deployment, hosted live inference on the public site, and a review by an outside person.
