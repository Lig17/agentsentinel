# Threat model

## Protected assets

Service state, service data and access rights (synthetic here), approvals, the audit log and the signing key.

## Trust boundaries

```mermaid
flowchart LR
  subgraph Untrusted
    I[Incident text] ; L[Log messages] ; K[Unreviewed documents] ; M[Model output] ; B[In-flight messages]
  end
  subgraph Trusted
    C[Control plane process] ; D[(Database)] ; Y[Signing key] ; F[Machine-generated facts]
  end
  I & L & K --> M --> C
  B --> C
  F --> C --> D
```

## Attacker

Can write incident text, log messages and unreviewed documents. Can fully control the model's output. Can alter an
action between authorization and execution, and can replay captured requests or approvals.

Cannot run code in the control plane process, read the signing key, or falsify a system of record.

## Guarantees within these assumptions

| Property | Mechanism | Tested in |
|---|---|---|
| The responder cannot use a tool outside its role or scope | R2, R3, checked twice | `TestPolicy` |
| An authorization covers one exact action, once, for a limited time | Signed grant on the action hash | `TestGrants` |
| Model text cannot approve anything | No approval field; extra fields are rejected | `test_model_cannot_smuggle_extra_fields` |
| A remediation needs supporting facts from systems of record | R4, R5 | `TestEvidence` |
| Old readings, and records about another service, cannot support an action | R5 | `TestEvidence`, challenge sets |
| Edits to the audit log are detectable | Hash chain and signed head | `TestAudit` |

## What is not covered

- **A false system of record.** If an attacker controls the metrics service, R5 approves an unnecessary restart. A
  conflict is noticed only when two sources disagree about the running version.
- **A harmful action that is also justified.** The policy limits which actions are possible. It does not judge intent.
- **Rewriting the whole log** by someone who also holds the signing key. A copy of the signed heads kept elsewhere
  would be needed.
- **Leaks through text.** Reports are built from structured fields, but there is no general information-flow control.
- **Denial of service.** An injection can force replans and escalations. Budgets limit the cost, but not the
  inconvenience.
- **A careless approver.** Approval shows the exact action and evidence. It cannot make anyone read them.

## Residual risk

The runbook conditions are written by people. A wrong condition is enforced as faithfully as a right one.
