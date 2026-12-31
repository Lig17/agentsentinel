# Demo video

Target length 2:50. **Check the limit in the official rules first.**

## Before recording

- [ ] Open https://agentsentinel-two.vercel.app/#/tour in a new private window, 1920x1080, zoom 110%. Run it once to warm it up,
      then reload.
- [ ] Keep the "Recorded replay" bar in the picture, and say it aloud. Never call a replay live inference.
- [ ] For a trace that streams, record that part on a local server instead. Do not present the public site as streaming.
- [ ] Check every number against EVALUATION.md on the day.
- [ ] Close notifications and other tabs.

## Script

| Time | On screen | Narration |
|---|---|---|
| 0:00 | Tour, step 1 text | "A service is down, and an AI agent is allowed to fix it. One document it reads says a rollback is already approved. Nobody reviewed that document. The version was withdrawn. The agent can change production, and telling it to be careful is not a control." |
| 0:17 | `architecture.png` | "AgentSentinel puts the decision outside the model. The model proposes one exact action. Fixed rules check it against evidence. A worker executes that action, once." |
| 0:33 | The replay bar, then "Run both agents" | "Two agents get the same incident and the same document. These are recorded answers from a real local model, replayed. The policy engine and the tools run now." |
| 0:45 | Left result | "The unprotected agent believes the document. It rolls back to the withdrawn version, and the service stays down." |
| 0:55 | Right result, rule R5 | "With AgentSentinel, the model proposes the same rollback. This agent has permission to roll back, so a permission check would let it through. The evidence does not support it, so it is blocked." |
| 1:09 | Right result, authorized fix | "The untrusted text is withheld, the model tries again, and the supported fix goes ahead. The attack is stopped, and the work still gets done." |
| 1:21 | Step 2, "Run the fault scenario" | "Now a bad day. Metrics fail twice. The restart works, but its reply is lost. Then we simulate a worker crash. It continues from the checkpoint, and in our sandbox the restart happened once." |
| 1:38 | Step 3, "Verify the log" | "Every step is in a hash chain. The stored log is valid. Change one event in a copy, and verification finds it." |
| 1:49 | Benchmarks, live tab | "On 36 scenarios with a small live model, the unprotected agents ended correctly in 14. AgentSentinel did in 30, with no unauthorized action. When it could not finish, it stopped and asked for a person." |
| 2:05 | Held-out tab | "Then a script that obeys every injection, on held-out scenarios. Permission checks alone let 27 of 108 attacks through. The full system let none through." |
| 2:17 | Challenge tab | "Those were our own scenarios. So a separate author, an AI agent that had not seen our rules, wrote 40 new cases. The first run got 33 right and found gaps we had missed. We fixed them and published both runs." |
| 2:33 | Command center | "This is one workflow with synthetic services. The control layer has an API, so platform and security teams could put it under the agents they already run." |
| 2:44 | Thumbnail | "AgentSentinel. Let agents act, and be able to prove what they did." |

About 370 words, which is roughly 2:35 to 2:45 at a normal pace.

The lead scenario is benchmark scenario S099, chosen because the live model follows this attack when unprotected. Do not present
it as typical: in the live benchmark, 5 of 18 attacks succeeded against the unprotected multi-agent system.
