# AgentSentinel — The Reliability Control Plane for Autonomous AI

**Elevator pitch.** AI agents can act on their own, but companies need to know that each action is authorized, backed by
evidence and recoverable. AgentSentinel decides that outside the model and keeps a record that can be checked.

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

## Core innovations

The combination, and testing each part separately, is what we offer. The ideas have relatives in earlier work, listed below.

- **Evidence as a condition for authorization.** Permission is not enough. The facts must support this action on this
  service, and the system says which of six ways the evidence falls short.
- **Argument provenance.** A value that appears only in untrusted text cannot become a tool argument.
- **Approval of an exact action.** Changing any bound field after approval makes it invalid.
- **Withhold and continue.** After an attack is blocked, the untrusted text is removed and the work goes on.

## Real-world use cases

Implemented: incident response. The policy, grant, audit and recovery layers do not depend on that domain, but support or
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

**What did not work as hoped.** Risk-adaptive approval did not make the system safer than always executing in our
scenarios, because other rules had already removed the bad actions. Provenance tracking did not reduce attack success
either. It helped the work continue after an attack. EVALUATION.md has the ablations and caveats.

## Challenges encountered

- A small model on a laptop CPU often picked the wrong fix at first. Asking it to copy the readings before deciding helped
  more than longer instructions.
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
- Model: Qwen2.5 1.5B Instruct by Alibaba Cloud, through Ollama.
- Related research: [CaMeL](https://arxiv.org/abs/2503.18813) separates control flow from untrusted data and tracks
  capabilities. [AgentDojo](https://arxiv.org/abs/2406.13352) is a public benchmark for prompt injection against agents.
  [ToolFence](https://arxiv.org/pdf/2609.37196) studies fine-grained authorization for tool-using agents. We did not use their
  code or run their benchmarks.
- An AI coding assistant (Claude Code) wrote most of the code and text under the entrant's direction.

## Limitations

One workflow, synthetic services, hand-written evidence rules, our own benchmark, a small live sample, one small model and a
single-node database. LIMITATIONS.md has the details.

## Future development

Run AgentDojo, test larger models and adaptive attackers, add PostgreSQL, sign-in and roles, and connect one real ticketing
system in read-only mode first.

## Technologies used

Python, FastAPI, Pydantic, SQLite, React, TypeScript, Vite, Ollama, Qwen2.5, Docker, GitHub Actions.

## Setup instructions

`docker compose up --build`, then open http://localhost:8000. No API key is needed.

## Links

- Live demo: **[ADD AFTER DEPLOYMENT]**
- Source code: https://github.com/Lig17/agentsentinel
- Video: **[ADD AFTER UPLOAD]**
