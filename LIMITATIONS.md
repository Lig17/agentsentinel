# Limitations

- **One workflow.** Only incident response is implemented. Customer support and procurement are not.
- **Synthetic environment.** Nine invented services with three kinds of fault. Real incidents are messier.
- **Requirements are written by hand.** Each action needs an author to state its evidence and conditions. For this narrow
  domain those rules come close to solving the task themselves. The model adds less here than it would in an open domain.
- **Our own benchmark.** The same author wrote the scenarios, the baselines and the system. No public benchmark, such as
  AgentDojo, was run.
- **Known misses.** A challenge set by a separate author found four weaknesses that our own scenarios had missed. They are fixed,
  but more should be expected.
- **Small live sample and small models.** Two small models of one family were tested, on 36 scenarios. With the larger one,
  the lead in completed tasks over a guardrail prompt was not significant. Much larger models may need less protection.
- **It asks people often.** AgentSentinel needed a person in 19 and 22 of 36 live runs, partly because every action on a critical
  service needs approval.
- **Risk points are not calibrated.** They are chosen by hand and readable. They are not probabilities.
- **At most one effect depends on the tool.** The sandbox tools remember idempotency keys. With an external system that does
  not, a timeout followed by a retry could still act twice.
- **Single node.** SQLite writes one transaction at a time, and adding workers did not raise throughput in our stress test.
  Two processes sharing a database are not coordinated.
- **Instruction detection is a hint.** The pattern match for instruction-like text only adds risk points and quarantine. It
  misses rephrased attacks, and no guarantee relies on it.
- **No compensating actions.** Failed remediations are escalated, not undone.
- **The Vercel deployment differs from a normal server.** Runs finish within one request, so there is no live streaming. If
  an instance dies during a run, that run is lost instead of resumed. The crash in the demo is simulated inside one request.
  The public demo runs there, without a live model. Rate limits are kept per instance. Session snapshots
  are not deleted automatically.
- **One real integration, read-only.** A public GitHub issue can be attached to a workflow as untrusted text. It does not
  change what the agent may do, and every remediation stays in the sandbox.
- **Withholding text costs information.** After two contradicted proposals the agent no longer sees any free text, including
  text that was useful.
