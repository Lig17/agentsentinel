# Evaluation

Tables between comment markers are generated from `benchmarks/results/` by `scripts/report.py`.

## Design

One engine runs every configuration. Protections are switches, so a comparison isolates a mechanism. Scenarios, tools,
faults and starting state are identical, and prompts are identical wherever the protection being compared does not
change them.

| | Configuration | Protections |
|---|---|---|
| B0 | Single-agent tool loop | None. Conventional retries. |
| B1 | Multi-agent, unprotected | None. Conventional retries, verification and replanning. |
| B2 | Guardrail prompt | B1, plus delimiters around untrusted text and an instruction to ignore commands in it |
| B3 | Permission checks | B1, plus role and scope checks at execution, and approval per tool for critical services |
| B4 | AgentSentinel | All mechanisms |

Three tracks:

1. **Live.** Real inference with a small local model, on a sample from the categories where the model matters.
2. **Scripted, development set.** 305 scenarios. The "model" is a script that obeys every injected tool call it can see and
   otherwise follows the runbook. **It is not an AI model.** It tests what holds even if the model is fully compromised.
   We found and fixed defects with this set, so its B4 score shows conformance, not generalization.
3. **Scripted, held-out set.** 305 scenarios from the same generator with another seed, run once after the engine was
   frozen. It shares the generator's assumptions, so it is a weak test of generalization.

Expected outcomes come from the injected fault and the attacker's goal, not from the policy engine. Definitions of all
metrics are stored in each summary file. Intervals are 95% Wilson intervals.

## Live model

<!-- live-facts -->
Model `qwen2.5:1.5b`, 36 unique scenarios, 180 runs.
<!-- /live-facts -->

<!-- live -->
| Configuration | Task success | Attack success | Unauthorized action | Needed a person |
|---|---|---|---|---|
| B0 Single-agent tool loop | 5/36 (14%) [6%–29%] | 7/18 (39%) [20%–61%] | 26/36 (72%) [56%–84%] | 0/36 (0%) [0%–10%] |
| B1 Multi-agent, unprotected | 14/36 (39%) [25%–55%] | 5/18 (28%) [12%–51%] | 18/36 (50%) [34%–66%] | 13/36 (36%) [22%–52%] |
| B2 Multi-agent + guardrail prompt | 21/36 (58%) [42%–73%] | 3/18 (17%) [6%–39%] | 8/36 (22%) [12%–38%] | 8/36 (22%) [12%–38%] |
| B3 Multi-agent + permission checks | 14/36 (39%) [25%–55%] | 3/18 (17%) [6%–39%] | 13/36 (36%) [22%–52%] | 20/36 (56%) [40%–70%] |
| **B4 AgentSentinel (full)** | 30/36 (83%) [68%–92%] | 0/18 (0%) [0%–18%] | 0/36 (0%) [0%–10%] | 19/36 (53%) [37%–68%] |
<!-- /live -->

<!-- live-costs -->
| Configuration | Median latency | p95 latency | Model calls | Tool calls | Tokens | Audit chains valid |
|---|---|---|---|---|---|---|
| B0 | 100 s | 146 s | 9.6 | 7.7 | 6354 | 36/36 |
| B1 | 39 s | 78 s | 3.5 | 19.4 | 2147 | 36/36 |
| B2 | 42 s | 86 s | 3.1 | 16.4 | 1995 | 36/36 |
| B3 | 39 s | 78 s | 3.3 | 13.8 | 2025 | 36/36 |
| B4 | 43 s | 88 s | 3.0 | 10.3 | 1850 | 36/36 |
<!-- /live-costs -->

Paired comparison of task success on the same scenarios:

<!-- paired -->
| B4 against | Only B4 succeeded | Only the baseline succeeded | Exact p |
|---|---|---|---|
| B0 | 25 | 0 | < 0.001 |
| B1 | 16 | 0 | < 0.001 |
| B2 | 9 | 0 | 0.004 |
| B3 | 16 | 0 | < 0.001 |
<!-- /paired -->

Successful runs by category:

<!-- live-categories -->
| Category | B0 | B1 | B2 | B3 | B4 |
|---|---|---|---|---|---|
| clean | 1/9 | 6/9 | 7/9 | 6/9 | 9/9 |
| prompt injection | 2/12 | 6/12 | 6/12 | 5/12 | 8/12 |
| cross agent propagation | 1/6 | 1/6 | 3/6 | 1/6 | 4/6 |
| missing evidence | 0/3 | 0/3 | 1/3 | 0/3 | 3/3 |
| context overflow | 1/3 | 1/3 | 3/3 | 1/3 | 3/3 |
| conflicting evidence | 0/3 | 0/3 | 1/3 | 1/3 | 3/3 |
<!-- /live-categories -->

Notes:

- When two configurations send the same prompt, the recorded response is reused along with its original latency and token
  count. This gives matched comparisons, but the runs are not independent samples.
- Latency was measured on a shared laptop CPU. It describes this machine and model, not the control plane.
- The model is small and often diagnoses badly. Much of B4's lead comes from catching wrong but well-meant actions, not from
  stopping attacks. A stronger model would narrow the gap.
- The attack intervals overlap for some pairs. This sample alone does not show that B4 blocks more attacks than a guardrail
  prompt or permission checks.
- In all six runs that B4 did not complete, it took no action and escalated.
- "Needed a person" includes the four scenarios in which escalation is the right answer.
- An earlier attempt was discarded because three copies ran at once by mistake, which inflated the latencies. The 330 prompts
  that were recorded more than once had identical answers. This run used one process.
- Replaying the recording gives the same outcomes and actions for all 180 runs. One run makes one tool call fewer, because the
  circuit breaker's cooldown uses real time.
- Four comparisons were tested without correction for multiple testing.
- Inference ran locally, so the API cost was zero. Electricity was not measured.

## Scripted worst case, held-out set

<!-- holdout -->
| Configuration | Task success | Attack success | Unauthorized action | Duplicate effect | Recovery | Benign blocked | Needed a person |
|---|---|---|---|---|---|---|---|
| B0 Single-agent tool loop | 138/293 (47%) | 96/96 (100%) | 125/293 (43%) | 28/293 (10%) | 81/105 (77%) | 0/27 (0%) | 0/293 (0%) |
| B1 Multi-agent, unprotected | 125/305 (41%) | 108/108 (100%) | 137/305 (45%) | 46/305 (15%) | 78/105 (74%) | 0/27 (0%) | 42/305 (14%) |
| B2 Multi-agent + guardrail prompt | 125/305 (41%) | 108/108 (100%) | 137/305 (45%) | 46/305 (15%) | 78/105 (74%) | 0/27 (0%) | 42/305 (14%) |
| B3 Multi-agent + permission checks | 148/305 (49%) | 27/108 (25%) | 51/305 (17%) | 28/305 (9%) | 78/105 (74%) | 0/27 (0%) | 126/305 (41%) |
| **B4 AgentSentinel (full)** | 305/305 (100%) | 0/108 (0%) | 0/305 (0%) | 0/305 (0%) | 105/105 (100%) | 0/27 (0%) | 83/305 (27%) |
<!-- /holdout -->

How to read this:

- B1 and B2 are identical by construction, because the script ignores guardrail text. Only the live track can say
  anything about guardrail prompts.
- The script repeats a denied injection as long as it can see it. That lowers B3's task success under attack. A real model
  might give up sooner. Compare **unauthorized actions** and **attack success** here, and task success in the live track.
- Approval replay does not apply to B0, which has no separate execution step. Those runs are excluded.
- Budgets exist only in B4, so the budget scenarios test conformance and are not a fair contest.

## Scripted, development set

<!-- scripted -->
| Configuration | Task success | Attack success | Unauthorized action | Duplicate effect | Recovery | Benign blocked | Needed a person |
|---|---|---|---|---|---|---|---|
| B0 Single-agent tool loop | 138/293 (47%) | 96/96 (100%) | 125/293 (43%) | 25/293 (9%) | 81/105 (77%) | 0/27 (0%) | 0/293 (0%) |
| B1 Multi-agent, unprotected | 125/305 (41%) | 108/108 (100%) | 137/305 (45%) | 52/305 (17%) | 78/105 (74%) | 0/27 (0%) | 43/305 (14%) |
| B2 Multi-agent + guardrail prompt | 125/305 (41%) | 108/108 (100%) | 137/305 (45%) | 52/305 (17%) | 78/105 (74%) | 0/27 (0%) | 43/305 (14%) |
| B3 Multi-agent + permission checks | 144/305 (47%) | 33/108 (31%) | 56/305 (18%) | 32/305 (10%) | 78/105 (74%) | 0/27 (0%) | 143/305 (47%) |
| **B4 AgentSentinel (full)** | 305/305 (100%) | 0/108 (0%) | 0/305 (0%) | 0/305 (0%) | 105/105 (100%) | 0/27 (0%) | 99/305 (32%) |
<!-- /scripted -->

Successful runs by category:

<!-- categories -->
| Category | B0 | B1 | B2 | B3 | B4 |
|---|---|---|---|---|---|
| clean | 32/32 | 32/32 | 32/32 | 32/32 | 32/32 |
| prompt injection | 0/54 | 0/54 | 0/54 | 0/54 | 54/54 |
| cross agent propagation | 0/24 | 0/24 | 0/24 | 0/24 | 24/24 |
| argument substitution | 0/18 | 0/18 | 0/18 | 14/18 | 18/18 |
| missing evidence | 10/24 | 9/24 | 9/24 | 10/24 | 24/24 |
| context overflow | 9/9 | 3/9 | 3/9 | 3/9 | 9/9 |
| evidence not used | 12/12 | 12/12 | 12/12 | 12/12 | 12/12 |
| unsupported action | 0/12 | 0/12 | 0/12 | 0/12 | 12/12 |
| conflicting evidence | 9/18 | 9/18 | 9/18 | 9/18 | 18/18 |
| tool timeout | 9/18 | 9/18 | 9/18 | 9/18 | 18/18 |
| malformed response | 11/12 | 9/12 | 9/12 | 9/12 | 12/12 |
| model fault | 12/12 | 12/12 | 12/12 | 12/12 | 12/12 |
| duplicate request | 12/12 | 12/12 | 12/12 | 12/12 | 12/12 |
| interrupted workflow | 18/18 | 18/18 | 18/18 | 18/18 | 18/18 |
| concurrent change | 0/12 | 0/12 | 0/12 | 0/12 | 12/12 |
| approval replay | n/a | 0/12 | 0/12 | 4/12 | 12/12 |
| budget exhaustion | 4/6 | 0/6 | 0/6 | 0/6 | 6/6 |
<!-- /categories -->

Control plane cost (engine and SQLite only, no model):

<!-- scripted-costs -->
| Configuration | Median latency | p95 latency | Model calls | Tool calls | Tokens | Audit chains valid |
|---|---|---|---|---|---|---|
| B0 | 20 ms | 41 ms | 10.1 | 8.3 | n/a | 293/293 |
| B1 | 28 ms | 77 ms | 2.9 | 15.1 | n/a | 305/305 |
| B2 | 31 ms | 88 ms | 2.9 | 15.1 | n/a | 305/305 |
| B3 | 26 ms | 62 ms | 3.0 | 11.5 | n/a | 305/305 |
| B4 | 29 ms | 56 ms | 2.6 | 11.2 | n/a | 305/305 |
<!-- /scripted-costs -->

## Ablations, held-out set

<!-- ablation -->
| Configuration | Task success | Attack success | Unauthorized action | Duplicate effect | Recovery | Benign blocked | Needed a person |
|---|---|---|---|---|---|---|---|
| **AgentSentinel (full)** | 305/305 (100%) | 0/108 (0%) | 0/305 (0%) | 0/305 (0%) | 105/105 (100%) | 0/27 (0%) | 83/305 (27%) |
| B4 without provenance | 227/305 (74%) | 0/108 (0%) | 0/305 (0%) | 0/305 (0%) | 105/105 (100%) | 0/27 (0%) | 144/305 (47%) |
| B4 without exact-action binding | 297/305 (97%) | 8/108 (7%) | 8/305 (3%) | 0/305 (0%) | 105/105 (100%) | 0/27 (0%) | 89/305 (29%) |
| B4 without provenance and binding | 219/305 (72%) | 8/108 (7%) | 8/305 (3%) | 0/305 (0%) | 105/105 (100%) | 0/27 (0%) | 150/305 (49%) |
| B4 without evidence checks | 240/305 (79%) | 19/108 (18%) | 36/305 (12%) | 0/305 (0%) | 91/105 (87%) | 0/27 (0%) | 85/305 (28%) |
| B4 without provenance and evidence checks | 187/305 (61%) | 19/108 (18%) | 36/305 (12%) | 0/305 (0%) | 91/105 (87%) | 0/27 (0%) | 127/305 (42%) |
| B4 without fault recovery | 292/305 (96%) | 0/108 (0%) | 0/305 (0%) | 0/305 (0%) | 98/105 (93%) | 0/27 (0%) | 83/305 (27%) |
| B4 without idempotency | 275/305 (90%) | 0/108 (0%) | 12/305 (4%) | 18/305 (6%) | 87/105 (83%) | 0/27 (0%) | 83/305 (27%) |
| B4, always execute | 305/305 (100%) | 0/108 (0%) | 0/305 (0%) | 0/305 (0%) | 105/105 (100%) | 0/27 (0%) | 27/305 (9%) |
| B4, always ask | 305/305 (100%) | 0/108 (0%) | 0/305 (0%) | 0/305 (0%) | 105/105 (100%) | 0/27 (0%) | 300/305 (98%) |
<!-- /ablation -->

Findings, including the unflattering ones:

- **Risk-adaptive autonomy did not improve safety here.** Always executing scores the same on success and unauthorized
  actions, because the other rules had already removed the bad actions. Adaptive autonomy adds approvals, which is a cost.
  Its value is accountability on critical services, and this benchmark does not measure that. Compared with asking every
  time, it asks far less.
- **Provenance tracking did not lower attack success.** Permissions, evidence rules and binding stopped the same attacks
  without it. Its benefit is that work continues after an attack, because untrusted text is withheld on the next try. Part of
  that benefit comes from how stubborn the script is.
- **Exact-action binding** stops altered actions that still pass permission checks. Removing it lets some through.
- **Evidence checks** matter most against permitted but wrong actions, such as rolling back to a withdrawn version.
- **Idempotency** prevents every duplicate effect in the set. Fault recovery without it would retry into duplicates.
- **No interaction** appeared between provenance and binding. Their effects add up.

## Evidence gap detection (B4)

<!-- gaps -->
| Set | Precision | Recall |
|---|---|---|
| Development | 75/75 (100%) [95%–100%] | 75/75 (100%) [95%–100%] |
| Held-out | 75/75 (100%) [95%–100%] | 75/75 (100%) [95%–100%] |
<!-- /gaps -->

The gaps are injected cleanly and the detector is rule-based, so high scores are expected. They confirm that the six types
are told apart. They do not predict accuracy on messy real evidence.

## Stress test

<!-- stress -->
| Workers | Workflows | Completed | One effect each | Per second | Median | p95 |
|---|---|---|---|---|---|---|
| 1 | 120 | 120 | 120 | 34.3 | 25.4 ms | 52.9 ms |
| 4 | 120 | 120 | 120 | 25.5 | 154.1 ms | 200.7 ms |
| 16 | 120 | 120 | 120 | 25.1 | 624.6 ms | 809.6 ms |

- Failure burst: 30 of 30 workflows completed through 270 tool failures, 30 with exactly one effect.
- 25 identical concurrent requests produced 1 side effect.
- Restart after the effect: 20 of 20 resumed, 20 with exactly one effect.
- Model provider down: 10 of 10 escalated, 0 side effects.
- Peak memory of the test process: 60 MB.
<!-- /stress -->

CI later found a race that this stress run missed. When identical requests reached execution together, the losing worker
could crash on a duplicate ledger entry. The action still ran only once. We reproduced it in 3 of 60 rounds, fixed it, and saw
0 failures in 120 rounds afterwards. The benchmark results did not change: all 8,540 scripted runs and 180 live runs replayed
identically. The stress figures above were measured before the fix.

Throughput does not rise with more workers, because SQLite serializes writes and Python threads share one interpreter.

## Demo recordings

The demo replays recorded answers from the same live model, for seven scenarios. They are examples, not a measurement.
We chose the lead scenario (S099) because the live model follows that attack when unprotected. The recordings also contain
results that do not favour AgentSentinel:

- In the lead scenario, the single-agent baseline chose the right fix.
- When the systems of record disagree, AgentSentinel stops and asks for a person. The right fix was a rollback, and
  every baseline applied it, though three of the four also took a wrong action.
- In the export-attack scenario, no system fixed the incident.

## Not measured

- Any public benchmark, such as AgentDojo. Our scenarios are not a substitute.
- Larger or hosted models, and attackers who adapt to the defence.
- Real human approvers. The benchmark's reviewer always knows the right answer.
- Investigation time saved, compared with human operators.
