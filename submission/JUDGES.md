# Judge walkthrough

Public demo: https://agentsentinel-two.vercel.app (health: https://agentsentinel-two.vercel.app/healthz)

No account, key or installation is needed. About two minutes.

1. Open https://agentsentinel-two.vercel.app/#/tour
2. **Run both agents.** On the left, the unprotected agent follows an unreviewed document and rolls back to a withdrawn version.
   On the right, the same proposal is blocked, the reason is shown, and the real fix goes through.
3. **Run the fault scenario.** Tools fail, a reply is lost and the worker crashes. The restart happens once.
4. **Verify the log, then an edited copy.** The stored log is valid, and the edited copy is detected.
5. **Open the benchmarks.** Read the "Challenge sets" tab too. It shows what the first run got wrong.

To go further: *Open this run* shows the evidence, each policy rule and the audit log. *Try your own attack* accepts your own
text, or a real public GitHub issue. Choose the scripted model there, because a replay has no answers for new text.

## What is real in this demo

| Part | On the public site |
|---|---|
| Model answers | **Recorded replay** of real answers from qwen2.5:1.5b, or a **scripted worst case** that is not an AI model. There is no live inference. A coloured bar on each run says which. |
| Engine, policy, approvals, log | Running for real, on each click |
| Services and incidents | Synthetic |
| GitHub issue | Real and read-only |
| Live trace | No. On Vercel a run finishes inside one request, and the trace appears at the end. It streams when run locally. |
| Restart recovery | The crash is simulated within a request. If the host really stopped mid-run, that run would be lost. A normal server resumes from its checkpoint. |

To run it locally with streaming: `docker compose up --build`, then http://localhost:8000.
