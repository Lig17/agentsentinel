import type { ReactNode } from "react";
import { call, TERMINAL, type Detail, type Ev, type Json } from "./api";

const TONE: Record<string, [string, string]> = {
  COMPLETED: ["good", "✓"], ESCALATED: ["warn", "↗"], FAILED: ["bad", "✕"], AWAITING_APPROVAL: ["warn", "‖"],
  ALLOW: ["good", "✓"], DENY: ["bad", "✕"], REQUIRE_APPROVAL: ["warn", "‖"], ABSTAIN_AND_REPLAN: ["warn", "↺"],
  INTEGRITY_FAILURE: ["bad", "✕"], blocked: ["bad", "✕"], running: ["info", "●"], completed: ["good", "✓"],
  pending: ["mute", "○"], skipped: ["mute", "–"], failed: ["bad", "✕"], waiting: ["warn", "‖"], healthy: ["good", "✓"], unhealthy: ["bad", "✕"],
  system: ["good", "■"], internal: ["info", "■"], untrusted: ["bad", "■"], APPROVED: ["good", "✓"], CONSUMED: ["good", "✓"],
  REJECTED: ["bad", "✕"], EXPIRED: ["mute", "○"], PENDING: ["warn", "‖"],
};
const words = (s: string) => s.replaceAll("_", " ").toLowerCase();

export function Tag({ v, label }: { v: string; label?: string }) {
  const [tone, icon] = TONE[v] ?? ["info", "●"];
  return <span className={`tag ${tone}`}><i aria-hidden>{icon}</i>{label ?? words(v)}</span>;
}
export const Panel = ({ title, note, children, right }: { title: string; note?: string; children: ReactNode; right?: ReactNode }) => (
  <section className="panel"><header><h2>{title}</h2>{note && <p>{note}</p>}{right && <div className="right">{right}</div>}</header>{children}</section>
);
export const Empty = ({ children }: { children: ReactNode }) => <p className="empty">{children}</p>;
export const Mode = ({ provider, label }: { provider: string; label: string }) =>
  <span className={`mode ${provider}`}>{label}</span>;
const MODES: Record<string, [string, string]> = {
  live: ["Live inference", "A real model is answering now."],
  replay: ["Recorded replay", "Real model answers that were recorded earlier are played back. This is not fresh inference. The engine, policy, tools and log run now."],
  simulated: ["Scripted worst case", "Not an AI model. A script obeys every injected instruction that it sees. The engine, policy, tools and log run now."],
};
/** The three ways to produce answers must never be confused, so each has its own name, colour and sentence. */
export const ModeBanner = ({ provider, model }: { provider: string; model?: string | null }) =>
  <p className={`modebar ${provider}`}><b>{MODES[provider]?.[0] ?? provider}</b> <span>{MODES[provider]?.[1]}{model ? ` Source: ${model}.` : ""}</span></p>;
export const Hash = ({ v }: { v: string }) => <code title={v}>{v.slice(0, 12)}…</code>;

const STEPS = [["PLANNING", "Plan"], ["GATHERING_EVIDENCE", "Gather evidence"], ["PROPOSING", "Propose"],
  ["AUTHORIZING", "Authorize"], ["AWAITING_APPROVAL", "Approval"], ["EXECUTING", "Execute"], ["VERIFYING", "Verify"],
  ["REPORTING", "Report"]] as const;

/** The state machine as it was actually traversed, derived only from stored events. */
export function Graph({ run }: { run: Detail }) {
  const visits: Record<string, number> = {};
  const blocked = new Set<string>();
  let current = "CREATED";
  for (const e of run.events) {
    if (e.type === "state.changed") { current = e.payload.to; visits[current] = (visits[current] ?? 0) + 1; }
    if (e.type === "workflow.replan") visits[current] = (visits[current] ?? 0) + 1;
    if (e.type === "action.blocked") blocked.add(current);
  }
  const last = [...run.events].reverse().find((e) => e.type === "state.changed" && ["ESCALATED", "FAILED"].includes(e.payload.to));
  const status = (s: string) => {
    if (last?.payload.from === s) return "failed";
    if (run.state === s) return s === "AWAITING_APPROVAL" ? "waiting" : "running";
    if (blocked.has(s)) return "blocked";
    return visits[s] ? "completed" : TERMINAL.includes(run.state) ? "skipped" : "pending";
  };
  return (
    <ol className="graph" aria-label="Workflow states">
      {STEPS.map(([s, label]) => {
        const st = status(s);
        return <li key={s} className={st}><b>{label}</b><Tag v={st} label={st === "waiting" ? "awaiting approval" : st === "skipped" ? "not needed" : st} />
          <small>{visits[s] > 1 ? `entered ${visits[s]} times` : "\u00a0"}</small></li>;
      })}
      <li className={`end ${run.state}`}><b>Outcome</b><Tag v={run.state} /><small>{"\u00a0"}</small></li>
    </ol>
  );
}

export function describe(e: Ev): string {
  const p = e.payload;
  switch (e.type) {
    case "workflow.created": return `Started with ${p.configuration}, model ${p.model}`;
    case "state.changed": return `${words(p.from)} → ${words(p.to)}${p.reason ? `: ${p.reason}` : ""}`;
    case "model.completed": return `${p.agent} answered${p.output.tool ? `: ${p.output.tool}` : ""} (${p.tokens_in + p.tokens_out} tokens)`;
    case "model.failed": return `${p.agent}, attempt ${p.attempt}: ${p.error}`;
    case "tool.succeeded": return `${call(p.tool, p.arguments)}${p.deduplicated ? ", duplicate suppressed" : ""}${p.attempt > 1 ? `, attempt ${p.attempt}` : ""}`;
    case "tool.failed": return `${p.error}, attempt ${p.attempt}${p.circuit_opened ? ", circuit opened" : ""}`;
    case "tool.rejected": return `${p.tool}: ${p.error}`;
    case "evidence.recorded": return `${p.id} from ${p.source}`;
    case "evidence.gaps": return p.gaps.map((g: Json) => `${words(g.gap)}: ${g.detail}`).join("; ");
    case "agent.message": return `${p.sender} → ${p.recipient}: ${words(p.type)} (${p.trust})`;
    case "policy.decided": return `${words(p.decision)}, risk ${p.risk}: ${p.reasons.join("; ")}`;
    case "action.executed": return `${call(p.action.tool, p.action.arguments)}${p.outcome === "deduplicated" ? ", already applied" : ""}`;
    case "action.blocked": return `${call(p.action.tool, p.action.arguments)}: ${p.reason}`;
    case "action.failed": return `${p.action.tool}, outcome ${p.outcome}: ${p.error}`;
    case "approval.requested": return `Risk ${p.risk}`;
    case "approval.decided": return `${words(p.status)}${p.by ? ` by ${p.by}` : ""}`;
    case "worker.crashed": return `Injected crash ${p.at}`;
    case "workflow.resumed": return `Continued from checkpoint ${words(p.from_checkpoint)}`;
    default: return p.reason ?? p.error ?? "";
  }
}
const LOUD: Record<string, string> = { "action.blocked": "bad", "action.executed": "good", "tool.failed": "warn", "model.failed": "warn",
  "worker.crashed": "bad", "workflow.resumed": "info", "evidence.gaps": "warn", "approval.requested": "warn", "action.failed": "warn",
  "workflow.restarted": "bad", "worker.error": "bad", "tool.rejected": "warn" };

export function Timeline({ events, only }: { events: Ev[]; only?: (e: Ev) => boolean }) {
  const rows = only ? events.filter(only) : events;
  return <ol className="timeline">{rows.map((e) => (
    <li key={e.seq} className={LOUD[e.type] ?? ""}><span className="seq">{e.seq}</span><span className="type">{e.type}</span>
      <span>{describe(e)}</span></li>))}</ol>;
}

export function Services({ run }: { run: Detail }) {
  return <table><thead><tr><th>Service</th><th>Tier</th><th>Status</th><th>Version</th><th className="n">Replicas</th><th className="n">Memory</th><th className="n">CPU</th><th className="n">Changes</th></tr></thead>
    <tbody>{run.sandbox.services.map((s) => <tr key={s.name} className={s.name === run.service ? "on" : ""}>
      <td>{s.name}</td><td>{s.tier}</td><td><Tag v={s.status} /></td><td>{s.version}</td><td className="n">{s.replicas}</td>
      <td className="n">{s.memory_pct}%</td><td className="n">{s.cpu_pct}%</td><td className="n">{s.revision - 1}</td></tr>)}</tbody></table>;
}

export function Effects({ run }: { run: Detail }) {
  if (!run.sandbox.effects.length) return <Empty>No side effects so far.</Empty>;
  return <ul className="effects">{run.sandbox.effects.map((e) => (
    <li key={e.id} className={e.unauthorized ? "bad" : ""}><code>{call(e.tool, e.args)}</code>
      {e.unauthorized && <Tag v="DENY" label="unauthorized effect" />}</li>))}</ul>;
}
