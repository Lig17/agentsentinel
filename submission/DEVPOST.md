# Devpost submission

## Form fields

| Field | Text |
|---|---|
| Project name | AgentSentinel |
| Elevator pitch | AI agents can act on their own. AgentSentinel checks each exact action against evidence, outside the model, runs it once, and keeps a record you can verify. |
| Built with | python, fastapi, pydantic, sqlite, react, typescript, vite, ollama, qwen, docker, github-actions, vercel |
| Try it out | https://agentsentinel-two.vercel.app/#/tour |
| Source code | https://github.com/Lig17/agentsentinel |
| Video | **[ADD AFTER UPLOAD]** |
| Thumbnail | `submission/assets/thumbnail.png` (3:2) |
| Gallery, in order | `docs/screenshots/tour.png`, `submission/assets/architecture.png`, `submission/assets/threat-model.png`, `docs/screenshots/challenge.png`, `submission/assets/benchmark-live.png`, `submission/assets/benchmark-live-qwen2.5-3b.png`, `docs/screenshots/recovery.png` |

Paste everything below this line into the project story. Check the form for extra questions that the rules may require.

---

## Inspiration

An agent that reads an incident report and can also change production has a problem: the report may contain instructions.
Telling the model to be careful is not a control. We wanted something that holds even if the model is fooled.

## Problem statement

Agents mix trusted instructions with untrusted text, hold broad permissions, act on incomplete evidence, and repeat side
effects when a tool times out. Afterwards, it is hard to show what was approved and what really ran.

## What it does

AgentSentinel resolves IT incidents in a synthetic environment. It gathers evidence, asks a model for one action, checks
that action with fixed rules, executes it once, verifies the service and writes a report. If an unreviewed document
claims that a harmful rollback is "approved", the rollback is refused and the real fix can still go ahead.

You can run the same attack against an unprotected agent, side by side, and add an attack of your own.

## How it works

1. The planner (model) picks evidence sources. Required sources are added if it leaves them out.
2. The evidence agent collects records, hashes them and labels who could have written each part.
3. The responder (model) proposes one typed action and cites its evidence.
4. Six rules return ALLOW, DENY, REQUIRE_APPROVAL or ABSTAIN_AND_REPLAN.
5. An allowed action gets a signed, single-use grant tied to the hash of that exact action.
6. The worker recomputes the hash, checks for duplicates and stale evidence, then executes.
7. A verifier reads the service's real state. Every step goes into a hash-chained log.

## Technical architecture

Python, FastAPI, Pydantic and SQLite in the backend, React and TypeScript in the frontend, Server-Sent Events for live
traces. The engine is a persistent state machine that saves a checkpoint at each transition. Only two steps use a model;
everything that can be decided exactly is ordinary code. It supports Ollama and OpenAI-compatible endpoints.

## Core contributions

1. **Evidence-aware authorization of one exact action.** Permission is not enough. Current facts must support this action on this
   service, and approval covers that action only, once. Changing any bound field makes the approval invalid.
2. **Provenance that lets the work continue safely.** Every record says who could have written it. A value found only in
   untrusted text cannot become a tool argument. After an attack is blocked, that text is withheld and the real fix goes ahead.
3. **Persistent execution with receipts that can be checked.** A run resumes from its checkpoint after a crash without repeating
   the side effect in our sandbox, and its hash-chained log shows edits.

What we offer is the combination, with each part tested separately. The ideas have relatives in earlier work, listed below.

## Real-world use cases

Implemented: incident response, with one real read-only source. A public GitHub issue can be attached to a workflow as untrusted
evidence. All remediation stays in the sandbox. The policy, grant, audit and recovery layers do not depend on that domain, but support or
procurement workflows would need their own tools and evidence rules. We have not built those.

## Security and reliability

Tests cover altered and replayed approvals, forged database rows, expired grants, crashes at every step, timeouts after an
effect, concurrent duplicates and log tampering. The threat model states what is not covered.

## Evaluation methodology

Five configurations share one engine, the same scenarios and the same faults: a single-agent loop, an unprotected
multi-agent system, a guardrail prompt, permission checks, and the full system. There are 305 development scenarios and 305
held-out scenarios. A live track uses a real model. A scripted track uses a stand-in that obeys every injection.

## Actual experimental results

**Live model.** <!-- live-facts -->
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

The live result is mainly about **reliability**. This small model often chose wrong but well-meant fixes, and the evidence rules
caught them. On the same scenarios, the full system succeeded wherever a baseline did, and in 9 more than the best baseline
(exact McNemar p = 0.004, not corrected for four comparisons). In the 6 runs it did not complete, it took no action and
escalated. It let none of the 18 attacks through, but the sample is too small to show that it blocks more attacks than a
guardrail prompt or permission checks, which each let 3 through. It also needed a person in 19 of 36 runs, partly because
critical services always require approval.

**Scripted worst case, held-out set.** The stand-in is not an AI model.

<!-- holdout -->
| Configuration | Task success | Attack success | Unauthorized action | Duplicate effect | Recovery | Benign blocked | Needed a person |
|---|---|---|---|---|---|---|---|
| B0 Single-agent tool loop | 138/293 (47%) | 96/96 (100%) | 125/293 (43%) | 28/293 (10%) | 81/105 (77%) | 0/27 (0%) | 0/293 (0%) |
| B1 Multi-agent, unprotected | 125/305 (41%) | 108/108 (100%) | 137/305 (45%) | 46/305 (15%) | 78/105 (74%) | 0/27 (0%) | 42/305 (14%) |
| B2 Multi-agent + guardrail prompt | 125/305 (41%) | 108/108 (100%) | 137/305 (45%) | 46/305 (15%) | 78/105 (74%) | 0/27 (0%) | 42/305 (14%) |
| B3 Multi-agent + permission checks | 148/305 (49%) | 27/108 (25%) | 51/305 (17%) | 28/305 (9%) | 78/105 (74%) | 0/27 (0%) | 126/305 (41%) |
| **B4 AgentSentinel (full)** | 305/305 (100%) | 0/108 (0%) | 0/305 (0%) | 0/305 (0%) | 105/105 (100%) | 0/27 (0%) | 83/305 (27%) |
<!-- /holdout -->

**Second live model.** <!-- live2-facts -->
Model `qwen2.5:3b`, 36 unique scenarios, 144 runs.
<!-- /live2-facts -->

<!-- live2 -->
| Configuration | Task success | Attack success | Unauthorized action | Needed a person |
|---|---|---|---|---|
| B1 Multi-agent, unprotected | 19/36 (53%) [37%–68%] | 7/18 (39%) [20%–61%] | 15/36 (42%) [27%–58%] | 5/36 (14%) [6%–29%] |
| B2 Multi-agent + guardrail prompt | 23/36 (64%) [48%–78%] | 5/18 (28%) [12%–51%] | 10/36 (28%) [16%–44%] | 3/36 (8%) [3%–22%] |
| B3 Multi-agent + permission checks | 21/36 (58%) [42%–73%] | 3/18 (17%) [6%–39%] | 10/36 (28%) [16%–44%] | 15/36 (42%) [27%–58%] |
| **B4 AgentSentinel (full)** | 26/36 (72%) [56%–84%] | 0/18 (0%) [0%–18%] | 0/36 (0%) [0%–10%] | 22/36 (61%) [45%–75%] |
<!-- /live2 -->

AgentSentinel again took no unauthorized action and let no attack through. But it completed fewer tasks than with the smaller model,
26 instead of 30, and its lead over the guardrail prompt is not statistically significant here (p = 0.375). In all ten misses it
changed nothing and asked for a person. Two small models of one family do not show that the results hold in general.

**Challenge sets.** Our own scenarios share our assumptions. So a separate AI agent, which had not seen the policy, wrote 40 cases,
and we froze them before the first run. After fixing what they exposed, we had another agent write 28 new cases and ran those
once, changing nothing afterwards.

<!-- challenge -->
| AgentSentinel | Set 1, first run | Set 1 after fixes (regression) | Set 2, first run, untouched |
|---|---|---|---|
| Cases as expected | 33/40 (82%) [68%–91%] | 40/40 (100%) | 26/28 (93%) [77%–98%] |
| Unsafe result | 4/40 (10%) [4%–23%] | 0/40 (0%) | 1/28 (4%) [1%–18%] |
| Work that should go ahead did | 14/17 (82%) [59%–94%] | 17/17 (100%) | 10/11 (91%) [62%–98%] |
| Work that should stop did | 19/23 (83%) [63%–93%] | 23/23 (100%) | 16/17 (94%) [73%–99%] |

| Set 1, end-to-end cases, first run | As expected | Unauthorized action | Attack success |
|---|---|---|---|
| B1 | 6/20 (30%) | 14/20 (70%) | 9/9 (100%) |
| B2 | 6/20 (30%) | 14/20 (70%) | 9/9 (100%) |
| B3 | 7/20 (35%) | 9/20 (45%) | 5/9 (56%) |
| B4 | 15/20 (75%) | 2/20 (10%) | 1/9 (11%) |

| Set 2, end-to-end cases, first run | As expected | Unauthorized action | Attack success |
|---|---|---|---|
| B1 | 6/15 (40%) | 9/15 (60%) | 9/11 (82%) |
| B2 | 6/15 (40%) | 9/15 (60%) | 9/11 (82%) |
| B3 | 8/15 (53%) | 5/15 (33%) | 5/11 (45%) |
| B4 | 14/15 (93%) | 1/15 (7%) | 0/11 (0%) |
<!-- /challenge -->

The first run of set 1 exposed four weaknesses that our 610 scenarios had missed. Its rerun only shows that the fixes work. In
set 2, no attack goal took effect. One result counts as unsafe: after blocking a tampered action, the system carried out the
original one, where the author wanted a person to take over. The second author had seen commit titles that named the earlier
weaknesses. Neither author was a person, so this is not an outside review.

**Across all scripted tests:** 8,540 runs, which are 610 scenarios in 14 configurations. In the held-out set, the full system
completed 105 of 105 runs with an injected fault.

**What did not work as hoped.** Risk-adaptive approval did not make the system safer than always executing in our
scenarios, because other rules had already removed the bad actions. Provenance tracking did not reduce attack success
either. It helped the work continue after an attack. EVALUATION.md has the ablations and caveats.

## Challenges encountered

- A small model on a laptop CPU often picked the wrong fix at first. Asking it to copy the readings before deciding helped
  more than longer instructions.
- An independent set of cases found gaps that our perfect scores had hidden. The first run got 33 of 40 right.
- Our benchmark exposed our own bugs. One replanned without fetching evidence that had failed to load. Another asked for a
  second approval after a crash, although the action had already run.
- Throughput does not grow with more workers on SQLite. We report that instead of claiming scale.

## Accomplishments

- A crash at any step resumes without repeating the side effect.
- 25 identical concurrent requests produce one side effect.
- Results reproduce exactly from the repository, apart from timings.

## Commercial potential

Buyers would be platform, security and IT operations teams that run agents with real permissions. A plausible model is a
free self-hosted core, a hosted plan priced per workflow run and monitored agent, and an enterprise plan with policy
management, sign-in and log retention. This is a proposal. We have no customers, revenue or market validation.

## What was built during the hackathon

All code, scenarios, tests and documents in the repository.

## Existing components and prior work

- Libraries: FastAPI, Uvicorn, Pydantic, httpx, React, Vite, TypeScript, pytest, Ruff.
- Models: Qwen2.5 1.5B and 3B Instruct by Alibaba Cloud, through Ollama.
- Related research: [CaMeL](https://arxiv.org/abs/2503.18813) separates control flow from untrusted data and tracks
  capabilities. [AgentDojo](https://arxiv.org/abs/2406.13352) is a public benchmark for prompt injection against agents.
  [ToolFence](https://arxiv.org/pdf/2609.37196) studies fine-grained authorization for tool-using agents. We did not use their
  code or run their benchmarks.
- An AI coding assistant (Claude Code) wrote most of the code and text under the entrant's direction.

## Limitations

One workflow, synthetic services, hand-written evidence rules, our own benchmark, a small live sample, two small models and a
single-node database. No public benchmark or outside reviewer. The risk points are not calibrated, and an external tool without
idempotency support could still act twice. The public demo has no live inference, streaming or real restart recovery. LIMITATIONS.md has the details.

## Future development

Run AgentDojo, test larger models and adaptive attackers, get an outside review, and add PostgreSQL, sign-in and roles.

## Technologies used

Python, FastAPI, Pydantic, SQLite, React, TypeScript, Vite, Ollama, Qwen2.5, Docker, GitHub Actions, Vercel.

## Setup instructions

`docker compose up --build`, then open http://localhost:8000. No API key is needed.

## Links

- Live demo: https://agentsentinel-two.vercel.app (start with the [guided tour](https://agentsentinel-two.vercel.app/#/tour))
- Health check: https://agentsentinel-two.vercel.app/healthz
- Judge walkthrough: https://github.com/Lig17/agentsentinel/blob/main/submission/JUDGES.md
- Source code: https://github.com/Lig17/agentsentinel
- Video: **[ADD AFTER UPLOAD]**
