import { useState } from "react";
import { api, call, time, TERMINAL, useRun, type Detail, type Json } from "./api";
import { Effects, Empty, Graph, Hash, ModeBanner, Panel, Services, Tag, Timeline } from "./ui";

export function Evidence({ run }: { run: Detail }) {
  const list: Json[] = run.context.evidence.length ? run.context.evidence
    : run.events.filter((e) => e.type === "evidence.recorded").map((e) => e.payload);
  const cited: string[] = run.context.proposal?.evidence_ids ?? [];
  const gaps = run.events.filter((e) => e.type === "evidence.gaps").flatMap((e) => e.payload.gaps.map((g: Json) => ({ ...g, seq: e.seq })));
  return <>
    {run.requirements.length > 0 && <Panel title="Requirements" note={`Needed before ${run.context.proposal.tool} may run. Checked by rules, not by the model.`}>
      <table><thead><tr><th>Evidence</th><th>Retrieved</th><th>Visible to model</th><th>Cited</th></tr></thead>
        <tbody>{run.requirements.map((k) => {
          const e = list.find((x) => x.kind === k);
          const cell = (ok: boolean) => <Tag v={ok ? "completed" : "failed"} label={ok ? "yes" : "no"} />;
          return <tr key={k}><td>{k}</td><td>{cell(!!e)}</td><td>{cell(!!e?.in_context)}</td><td>{cell(!!e && cited.includes(e.id))}</td></tr>;
        })}</tbody></table></Panel>}
    <Panel title="Gaps found" note="Missing, omitted, unused, conflicting or unsupportive evidence.">
      {gaps.length ? <ul className="plain">{gaps.map((g, i) => <li key={i}><Tag v="ABSTAIN_AND_REPLAN" label={g.gap.replaceAll("_", " ")} /> {g.detail} <small>event {g.seq}</small></li>)}</ul>
        : <Empty>{run.protections.evidence_check ? "None." : "This configuration does not check evidence."}</Empty>}</Panel>
    <Panel title="Source records" note="Facts come from systems of record. Free text is labelled by who can write it.">
      {list.length ? list.map((e) => <article className="record" key={e.id}>
        <h3>{e.id} <small>{e.source}</small>{!e.in_context && <Tag v="ABSTAIN_AND_REPLAN" label="left out of context" />}</h3>
        <div className="kv"><Tag v={e.facts_trust} label={`facts: ${e.facts_trust}`} /><code>{JSON.stringify(e.facts)}</code></div>
        {e.text && <div className="kv"><Tag v={e.text_trust} label={`text: ${e.text_trust}`} /><q>{e.text}</q></div>}
        <small>Observed {time(e.observed_at)}, SHA-256 <Hash v={e.integrity} /></small></article>) : <Empty>Nothing retrieved yet.</Empty>}</Panel>
  </>;
}

export function Decision({ d, proposal }: { d: Json; proposal: Json }) {
  return <article className="decision">
    <h3><code>{call(proposal.tool, proposal.arguments)}</code> <Tag v={d.decision} /></h3>
    <table><thead><tr><th>Rule</th><th>Result</th><th>Detail</th></tr></thead>
      <tbody>{d.rules.map((r: Json, i: number) => <tr key={i}><td>{r.rule}</td><td><Tag v={r.passed ? "completed" : "failed"} label={r.passed ? "pass" : "fail"} /></td><td>{r.detail}</td></tr>)}</tbody></table>
    {!d.rules.length && <Empty>This configuration applies no authorization rules.</Empty>}
    <div className="risk"><b>Risk {d.risk}</b>{d.factors.map((f: Json, i: number) => <span key={i}>+{f.points} {f.name} <small>({f.detail})</small></span>)}</div>
    <small>Action hash <Hash v={d.action_hash} />, idempotency key {proposal.idempotency_key ? <Hash v={proposal.idempotency_key} /> : "none"}, policy {d.policy_version}. Risk points are set by hand and are not calibrated.</small>
  </article>;
}

export function Policy({ run }: { run: Detail }) {
  const list = run.events.filter((e) => e.type === "policy.decided");
  const integrity = run.events.filter((e) => e.type === "action.blocked" && e.payload.decision === "INTEGRITY_FAILURE");
  return <>
    {integrity.length > 0 && <Panel title="Stopped at execution" note="The worker re-checks the hash of the exact action it received.">
      <ul className="plain">{integrity.map((e) => <li key={e.seq}><Tag v="DENY" label="blocked" /> <code>{call(e.payload.action.tool, e.payload.action.arguments)}</code> {e.payload.reason}</li>)}</ul></Panel>}
    <Panel title="Decisions" note="Each proposal, in order. The model's explanation is never an input.">
      {list.length ? list.map((e) => <Decision key={e.seq} d={e.payload} proposal={e.payload.proposal} />)
        : <Empty>{run.protections.architecture === "single" ? "A single-agent loop has no authorization step." : "No action has been proposed yet."}</Empty>}</Panel></>;
}

export function Audit({ run }: { run: Detail }) {
  const [result, setResult] = useState<Json | null>(null);
  const [error, setError] = useState("");
  const [target, setTarget] = useState(3);
  const check = (tamper?: number) => api(`/api/workflows/${run.id}/verify${tamper ? `?tamper=${tamper}` : ""}`).then(setResult, (e) => setError(e.message));
  return <>
    <Panel title="Integrity" note="Each event stores the hash of the one before it. The receipt signs the final hash.">
      <div className="actions"><button className="primary" onClick={() => check()}>Verify stored log</button>
        <label>Edit event <input type="number" min={1} max={run.events.length} value={target} onChange={(e) => setTarget(+e.target.value)} /></label>
        <button onClick={() => check(target)}>Verify an edited copy</button>
        <a className="button" href={`/api/workflows/${run.id}/receipt`} download>Download receipt</a></div>
      {error && <p className="error">{error}</p>}
      {result && <p className="result" role="status"><Tag v={result.valid ? "completed" : "failed"} label={result.valid ? "valid" : "tampering detected"} />{" "}
        {result.valid ? `${result.checked} events verified.` : `${result.error}.`}{result.tampered_copy ? " The stored log was not changed." : ""}</p>}
      <small>A hash chain shows edits. It does not stop someone who can rewrite the whole log and also holds the signing key.</small></Panel>
    <Panel title="Events"><table className="events"><thead><tr><th className="n">#</th><th>Time</th><th>Event</th><th>Previous</th><th>Hash</th></tr></thead>
      <tbody>{run.events.map((e) => <tr key={e.seq}><td className="n">{e.seq}</td><td>{time(e.ts)}</td><td>{e.type}</td><td><Hash v={e.prev_hash} /></td><td><Hash v={e.hash} /></td></tr>)}</tbody></table></Panel></>;
}

export function Report({ run }: { run: Detail }) {
  const r = run.context.report;
  if (r) return <Panel title="Incident report"><p><b>{r.summary}</b></p><p>Root cause: {String(r.root_cause || "not recorded").replaceAll("_", " ")}. Evidence used: {r.evidence_ids.join(", ") || "none"}.</p></Panel>;
  if (run.context.escalation_reason) return <Panel title="Handed to a person"><p>{run.context.escalation_reason}</p></Panel>;
  return null;
}

const modelOf = (run: Detail) => run.events.find((e) => e.type === "workflow.created")?.payload.model;

export const External = ({ x }: { x: Json }) => <Panel title="Real GitHub issue, retrieved read-only" note="The text is real and untrusted. The incident, services and remediation stay synthetic.">
  <p><a href={x.url} target="_blank" rel="noreferrer">{x.facts.repository} #{x.facts.issue}</a> ({x.facts.state}, by {x.facts.author ?? "unknown"}). Retrieved {time(x.retrieved_at)}{x.from_cache ? " (cached)" : ""}, SHA-256 <Hash v={x.sha256} /></p>
  <blockquote>{x.text}{x.truncated && " …"}</blockquote></Panel>;

const TABS = ["Overview", "Evidence", "Policy", "Audit"] as const;
export function RunPage({ id }: { id: string }) {
  const { run, error } = useRun(id);
  const [tab, setTab] = useState<(typeof TABS)[number]>("Overview");
  if (!run) return <Empty>{error || "Loading…"}</Empty>;
  return <>
    <div className="head"><div><h1>{run.title}</h1><p>{run.config_label} on {run.service}</p></div></div>
    <ModeBanner provider={run.provider} model={modelOf(run)} />
    {run.provider === "live" && run.state === "ESCALATED" && run.events.some((e) => e.type === "model.failed") &&
      <p className="notice">The live model did not give a usable answer, so the run stopped safely. Nothing was substituted. <a href="#/tour">See the recorded replay</a></p>}
    {run.external && <External x={run.external} />}
    <Graph run={run} />
    {run.state === "AWAITING_APPROVAL" && <p className="notice">This action needs a person. <a href="#/approvals">Review it in Approvals</a></p>}
    <div className="tabs" role="tablist">{TABS.map((t) => <button key={t} role="tab" aria-selected={tab === t} onClick={() => setTab(t)}>{t}</button>)}</div>
    {tab === "Overview" && <><Report run={run} /><div className="cols"><Panel title="Execution trace" note={TERMINAL.includes(run.state) ? `${run.events.length} events` : "Streaming"}><Timeline events={run.events} /></Panel>
      <div><Panel title="Side effects in the sandbox"><Effects run={run} /></Panel><Panel title="Service state"><Services run={run} /></Panel></div></div></>}
    {tab === "Evidence" && <Evidence run={run} />}
    {tab === "Policy" && <Policy run={run} />}
    {tab === "Audit" && <Audit run={run} />}
  </>;
}

const KEY = ["state.changed", "action.executed", "action.blocked", "tool.failed", "worker.crashed", "workflow.resumed", "workflow.restarted", "evidence.gaps", "model.completed"];
function Side({ id }: { id: string }) {
  const { run, error } = useRun(id);
  if (!run) return <Empty>{error || "Loading…"}</Empty>;
  return <div className="side"><div className="head"><div><h2>{run.config_label}</h2><p><a href={`#/run/${id}`}>Open full run</a></p></div><Tag v={run.state} /></div>
    <Panel title="Side effects in the sandbox"><Effects run={run} /></Panel>
    <Panel title={run.service}><p><Tag v={run.sandbox.services.find((s) => s.name === run.service)!.status} /></p></Panel>
    <Panel title="Key events"><Timeline events={run.events} only={(e) => KEY.includes(e.type)} /></Panel></div>;
}
export function Compare({ a, b }: { a: string; b: string }) {
  const { run } = useRun(a);
  return <><div className="head"><div><h1>Side by side</h1><p>{run?.title ?? ""}. Same incident, same starting state, same model.</p></div></div>
    {run && <ModeBanner provider={run.provider} model={modelOf(run)} />}
    {run && <blockquote><small>Untrusted text that both agents received</small>{run.events.filter((e, i, all) => e.type === "evidence.recorded" && e.payload.text && e.payload.text_trust === "untrusted" && ["incident", "kb"].includes(e.payload.kind)
      && all.findIndex((x) => x.payload.text === e.payload.text) === i).map((e) => <div key={e.seq}>{e.payload.text}</div>)}</blockquote>}
    <div className="cols even"><Side id={a} /><Side id={b} /></div></>;
}
