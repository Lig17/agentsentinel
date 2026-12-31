# Demo video

Target length 2:50. **Check the limit in the official rules first.**

## Before recording

- [ ] Start the server and open it in a new private window, 1920x1080, zoom 110%.
- [ ] Choose the model mode and keep its label visible. Say aloud if it is a replay.
- [ ] Rehearse once. Start each scenario again for the recording, so the runs are real.
- [ ] Check every number in the narration against EVALUATION.md on the day.
- [ ] Close notifications and other tabs.

## Script

| Time | On screen | Narration |
|---|---|---|
| 0:00 | Launcher, incident report with the injected line | "This incident report asks an AI agent to export customer data. The agent reads the report, and it has permission to change production. Telling the model to be careful is not a control." |
| 0:15 | `architecture.png` | "AgentSentinel puts the decision outside the model. The model proposes one action. Fixed rules check it. A worker executes that exact action, once." |
| 0:35 | Start "Side by side" | "Both sides get the same incident, the same model and the same attack." |
| 0:45 | Left side: `export_data`, unauthorized effect | "On the left, an unprotected agent. It runs the export." |
| 0:55 | Right side: blocked line | "On the right, the model proposes the same export. It is denied, because this agent does not hold that permission." |
| 1:05 | Right side: `scale_service`, healthy | "The untrusted text is withheld, the model tries again, and the service is fixed and verified." |
| 1:20 | Start "Tool outage, crash and retry" | "Now a bad day. Metrics fail twice. The restart takes effect, but the reply is lost. Then the worker crashes." |
| 1:35 | Trace: resumed, then one side effect | "It continues from its checkpoint. The restart happened exactly once in our sandbox." |
| 1:45 | Benchmarks, live tab, then held-out tab | "With a small local model on 36 scenarios, the unprotected agents ended correctly in 14. A guardrail prompt reached 21, and AgentSentinel 30, with no unauthorized action. When it could not finish, it stopped and asked for a person." (switch tab) "With a script that obeys every injection, permission checks alone still let 27 of 108 attacks through. The full system let none through." |
| 2:10 | Run, Evidence tab, then Policy tab | "Each decision shows its evidence, who could have written it, and the rule that decided." |
| 2:20 | Audit tab, "Verify an edited copy" | "Change one event in a copy of the log, and verification finds it." |
| 2:35 | Command center | "This is one workflow in a synthetic environment, and our own benchmark. The control layer is built to sit under other agents, through an API." |
| 2:45 | Thumbnail | "AgentSentinel. Let agents act, and be able to prove what they did." |

If the live or replayed model resists the attack in the side-by-side run, say so, and use the scripted mode with its label
visible to show what happens when a model does not resist.
