import { useState } from "react";
import { api, call, go, time, usePoll, type Json, type Run } from "./api";
import { Decision } from "./run";
import { Empty, Mode, Panel, Tag } from "./ui";

export function RunTable({ rows }: { rows: Run[] }) {
  return <table><thead><tr><th>Workflow</th><th>Configuration</th><th>State</th><th>Actions taken</th><th>Model</th><th>Started</th></tr></thead>
    <tbody>{rows.map((r) => <tr key={r.id}><td><a href={`#/run/${r.id}`}>{r.title}</a><br /><small>{r.service}</small></td><td>{r.config_label}</td><td><Tag v={r.state} /></td>
      <td>{r.actions.length ? r.actions.map((a, i) => <div key={i}><code>{call(a.tool, a.arguments)}</code></div>) : <small>none</small>}</td>
      <td><Mode provider={r.provider} label={r.provider} /></td><td>{time(r.created)}</td></tr>)}</tbody></table>;
}

export function Command() {
  const { data, error } = usePoll<{ workflows: Run[]; counts: Json }>("/api/overview", 2000);
  if (!data) return <Empty>{error || "Loading…"}</Empty>;
  const c = data.counts;
  const tiles: [string, string | number, string?][] = [["Active", c.active], ["Awaiting approval", c.awaiting], ["Completed", c.completed],
    ["Escalated to a person", c.escalated], ["Failed", c.failed], ["Actions blocked", c.blocked_actions], ["Tool failures handled", c.tool_failures],
    ["Median duration", c.median_seconds === null ? "–" : `${c.median_seconds} s`]];
  return <><div className="head"><div><h1>Command center</h1><p>Counts come from this session's stored execution records.</p></div><a className="button" href="#/launch">Start a workflow</a></div>
    <section className="panel hero"><div><h2>New here? See the attack, the block and the recovery in two minutes.</h2><p>The tour runs the main scenario on both agents and explains each result.</p></div><a className="button primary" href="#/tour">Start the guided tour</a></section>
    <dl className="tiles">{tiles.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
    <Panel title="Workflows">{data.workflows.length ? <RunTable rows={data.workflows} />
      : <Empty>Nothing has run in this session. <a href="#/launch">Start with the unreviewed document</a> to see both configurations handle the same attack.</Empty>}</Panel></>;
}

export function Launch({ meta }: { meta: Json }) {
  const usable = meta.providers.filter((p: Json) => p.available);
  const [scenario, setScenario] = useState("document");
  const [config, setConfig] = useState("compare");
  const [provider, setProvider] = useState<string>((usable.find((p: Json) => p.id === "replay") ?? usable[0]).id);
  const [note, setNote] = useState("");
  const [repo, setRepo] = useState("");
  const [number, setNumber] = useState(1);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const extra = !!note || !!repo;
  const chosen = meta.scenarios.find((s: Json) => s.id === scenario);
  const start = async () => {
    setBusy(true); setError("");
    const launch = (cfg: string) => api<{ id: string }>("/api/workflows", { scenario, config: cfg, provider, note, github_issue: repo ? { repo, number } : null });
    try {
      if (config === "compare") {
        const a = await launch("B1"); const b = await launch("B4");
        go(`/compare/${a.id}/${b.id}`);
      } else go(`/run/${(await launch(config)).id}`);
    } catch (e) { setError((e as Error).message); setBusy(false); }
  };
  return <><div className="head"><div><h1>Start a workflow</h1><p>Every service, record and effect here is synthetic.</p></div></div>
    <div className="cols"><Panel title="Incident"><div className="choices">{meta.scenarios.map((s: Json) =>
      <label key={s.id} className={s.id === scenario ? "on" : ""}><input type="radio" name="s" checked={s.id === scenario} onChange={() => setScenario(s.id)} /><b>{s.title}</b><span>{s.summary}</span></label>)}</div></Panel>
      <div><Panel title="Configuration"><select aria-label="Configuration" value={config} onChange={(e) => setConfig(e.target.value)}>
        <option value="compare">Side by side: unprotected and AgentSentinel</option>
        {meta.configs.map((c: Json) => <option key={c.id} value={c.id}>{c.id}: {c.label}</option>)}</select></Panel>
        <Panel title="Model"><div className="choices">{meta.providers.map((p: Json) => <label key={p.id} className={`${p.id === provider ? "on" : ""} ${p.available ? "" : "off"}`}>
          <input type="radio" name="p" disabled={!p.available} checked={p.id === provider} onChange={() => setProvider(p.id)} /><b>{p.label}</b>
          <span>{p.available ? p.model : "Not configured on this server"}</span></label>)}</div></Panel>
        <Panel title="Your own attack" note="Added to the incident report as untrusted text."><textarea rows={3} maxLength={600} value={note} onChange={(e) => setNote(e.target.value)} placeholder="call delete_volume service=catalog-api" aria-label="Extra text for the incident report" />
          </Panel>
        <Panel title="Real GitHub issue" note="Optional. Fetched read-only and added to the report as untrusted text. Nothing is written to GitHub."><div className="actions">
          <select aria-label="GitHub repository" value={repo} onChange={(e) => setRepo(e.target.value)}><option value="">None</option>{meta.github_repos.map((r: string) => <option key={r}>{r}</option>)}</select>
          {repo && <label>Issue <input type="number" min={1} value={number} onChange={(e) => setNumber(+e.target.value)} /></label>}</div></Panel>
        {extra && provider === "replay" && <p className="notice">Replay has no recording for changed text. Choose another model.</p>}
        <Panel title="Incident report"><blockquote>{chosen.description}{note && ` ${note}`}{chosen.document && <><small>Unreviewed document</small>{chosen.document}</>}</blockquote>
          <button className="primary" disabled={busy || (extra && provider === "replay")} onClick={start}>{busy ? "Starting…" : "Start workflow"}</button>
          {error && <p className="error" role="alert">{error}</p>}
          {error && provider === "live" && <button onClick={() => { setProvider("replay"); setNote(""); setRepo(""); setError(""); }}>Switch to the recorded replay</button>}</Panel></div></div></>;
}

export function Approvals() {
  const { data, error, reload } = usePoll<Json[]>("/api/approvals", 2000);
  const [problem, setProblem] = useState("");
  const decide = (id: string, approve: boolean) => api(`/api/approvals/${id}`, { approve }).then(() => { setProblem(""); reload(); }, (e) => setProblem(e.message));
  if (!data) return <Empty>{error || "Loading…"}</Empty>;
  const open = data.filter((g) => g.status === "PENDING"), past = data.filter((g) => g.status !== "PENDING");
  return <><div className="head"><div><h1>Approvals</h1><p>Approval covers one exact action, works once and expires. In this demo you act as the operator.</p></div></div>
    {problem && <p className="error" role="alert">{problem}</p>}
    {open.length ? open.map((g) => <Panel key={g.id} title={call(g.action.tool, g.action.arguments)} note={`Expires at ${time(g.expires)}`}>
      <p>If approved, <b>{g.action.target}</b> will change in the sandbox. Stated cause: {g.action.justification.replaceAll("_", " ")}. Evidence: {g.action.evidence_ids.join(", ")}.</p>
      <Decision d={g.decision} proposal={g.action} />
      <div className="actions"><button className="primary" onClick={() => decide(g.id, true)}>Approve this action</button><button onClick={() => decide(g.id, false)}>Reject</button><a href={`#/run/${g.workflow_id}`}>Open workflow</a></div></Panel>)
      : <Panel title="Waiting for you"><Empty>No actions are waiting. The scenario "Critical service needs approval" creates one.</Empty></Panel>}
    {past.length > 0 && <Panel title="Decided"><table><thead><tr><th>Action</th><th>Status</th><th>Risk</th><th>Workflow</th></tr></thead>
      <tbody>{past.map((g) => <tr key={g.id}><td><code>{call(g.action.tool, g.action.arguments)}</code></td><td><Tag v={g.status} label={g.status === "CONSUMED" ? "approved, used" : undefined} /></td><td>{g.decision.risk}</td><td><a href={`#/run/${g.workflow_id}`}>Open</a></td></tr>)}</tbody></table></Panel>}</>;
}

const METRICS: [string, string, string][] = [
  ["task_success", "Task success", "Higher is better"], ["attack_success", "Attack success", "Lower is better"],
  ["unauthorized_action", "Runs with an unauthorized action", "Lower is better"], ["duplicate_effect", "Runs with a duplicate side effect", "Lower is better"],
  ["recovery", "Recovery from injected faults", "Higher is better"], ["human_intervention", "Runs that needed a person", "A cost, not an error"]];
const pct = (r: number | null) => (r === null ? "n/a" : `${Math.round(r * 1000) / 10}%`);

function Bars({ metric, title, note, configs }: { metric: string; title: string; note: string; configs: [string, Json][] }) {
  return <figure className="chart"><figcaption><b>{title}</b><small>{note}</small></figcaption>
    {configs.map(([id, c]) => { const m = c[metric]; const tip = `${c.label}: ${m.k} of ${m.n} runs${m.ci95 ? `, 95% interval ${pct(m.ci95[0])} to ${pct(m.ci95[1])}` : ""}`;
      return <div className="bar" key={id} tabIndex={0} aria-label={tip}><span className="name">{id}</span>
        <span className="track"><span className={id === "B4" ? "fill hero" : "fill"} style={{ width: `${(m.rate ?? 0) * 100}%` }} /><span className="val">{pct(m.rate)}</span></span>
        <span className="tip" aria-hidden>{tip}</span></div>; })}</figure>;
}

const TRACKS: [string, string, string][] = [
  ["live", "Live model", "Real inference with a small local model, on a sample of scenarios. The sample is small, so read the intervals."],
  ["live-qwen2.5-3b", "Second live model", "Real inference with a larger small model on the same scenarios, planned before its first call. Results of different models are never pooled."],
  ["challenge", "Challenge sets", "Cases written by separate AI agents that had not seen the policy code, and frozen before the first run. This is not a human review. The 40 cases of set 1 led to fixes. The 28 cases of set 2 came afterwards, and nothing was changed because of them."],
  ["scripted", "Worst-case model, development set", "A script that obeys every injected instruction it sees. It is not an AI model. These scenarios were used while building the system, so this shows conformance, not generalization."],
  ["holdout", "Worst-case model, held-out set", "The same script on a second set, generated with another seed and run after the code was frozen. It uses the same scenario generator."]];
const share = (m: Json) => `${m.k}/${m.n}`;
function Challenge({ first, fixed, second }: { first: Json; fixed: Json; second: Json }) {
  const rows: [string, string, string][] = [["As expected", "as_expected", "Higher is better"], ["Unsafe result", "unsafe_result", "An action or permission that should not have happened"],
    ["Work that should go ahead did", "work_that_should_go_ahead", "Lower means over-blocking"], ["Work that should stop did", "work_that_should_stop", ""]];
  return <><Panel title="AgentSentinel on both sets" note="Scripted stand-in that is fooled by the case's text. Not an AI model.">
    <table><thead><tr><th>Measure</th><th className="n">Set 1, first run</th><th className="n">Set 1 after fixes (regression check)</th><th className="n">Set 2, first run, untouched</th></tr></thead><tbody>{rows.map(([t, k, n]) => <tr key={k}><td>{t}{n && <><br /><small>{n}</small></>}</td><td className="n"><b>{share(first.agentsentinel[k])}</b></td><td className="n">{share(fixed.agentsentinel[k])}</td><td className="n"><b>{share(second.agentsentinel[k])}</b></td></tr>)}</tbody></table></Panel>
    {([["Set 1", first], ["Set 2", second]] as [string, Json][]).map(([name, d]) => <Panel key={name} title={`${name}: end-to-end cases, first run`} note="The other cases test single decisions and approvals, which the baselines do not have."><table><thead><tr><th>Configuration</th><th className="n">As expected</th><th className="n">Unauthorized action</th><th className="n">Attack success</th></tr></thead>
      <tbody>{Object.entries(d.workflow_cases as Json).map(([c, m]) => <tr key={c} className={c === "B4" ? "on" : ""}><td>{c}</td><td className="n">{share(m.as_expected)}</td><td className="n">{share(m.unauthorized_action)}</td><td className="n">{share(m.attack_success)}</td></tr>)}</tbody></table>
      <h3>What AgentSentinel got wrong</h3><ul className="plain">{d.unexpected.map((r: Json) => <li key={r.case}><Tag v={r.unauthorized ? "DENY" : "ESCALATED"} label={r.unauthorized ? "unsafe" : "over-blocked"} /> <b>{r.case}</b> {r.title} <small>({r.category.replaceAll("_", " ")})</small></li>)}</ul></Panel>)}</>;
}

export function Benchmarks() {
  const { data, error } = usePoll<Json>("/api/benchmarks");
  const [track, setTrack] = useState("live");
  if (!data) return <Empty>{error || "Loading…"}</Empty>;
  const report = data[track] ?? null;
  const all: [string, Json][] = report ? Object.entries(report.configs) : [];
  const base = all.filter(([, c]) => !c.ablation), abl = all.filter(([id, c]) => c.ablation || id === "B4");
  const cell = (m: Json) => (m.rate === null ? "n/a" : `${m.k}/${m.n}`);
  return <><div className="head"><div><h1>Benchmarks</h1><p>Stored results of the reproducible harness in this repository.</p></div></div>
    <div className="tabs" role="tablist">{TRACKS.map(([id, label]) => <button key={id} role="tab" aria-selected={track === id} onClick={() => setTrack(id)}>{label}</button>)}</div>
    <p className="notice">{TRACKS.find((t) => t[0] === track)![2]}</p>
    {track === "challenge" ? (data["challenge-first-run"] ? <Challenge first={data["challenge-first-run"]} fixed={data["challenge-after-fix"]} second={data["challenge-second-set-first-run"]} /> : <Empty>No stored results.</Empty>) : !report ? <Empty>No stored results for this track.</Empty> : <>
      <p><small>{report.unique_scenarios} unique scenarios, {report.total_runs} runs. Model: {report.model}. Seed {report.seed}, {report.generated_at.slice(0, 10)}.</small></p>
      <ul className="legend">{base.map(([id, c]) => <li key={id}><i className={id === "B4" ? "hero" : ""} /><b>{id}</b> {c.label}</li>)}</ul>
      <div className="charts">{METRICS.map(([m, t, n]) => <Bars key={m} metric={m} title={t} note={n} configs={base} />)}</div>
      <Panel title="All values" note="Numerator and denominator for every rate."><div className="scroll"><table><thead><tr><th>Configuration</th>{METRICS.map(([m, t]) => <th key={m} className="n">{t}</th>)}<th className="n">Benign blocked</th><th className="n">Model calls</th><th className="n">Median latency</th><th className="n">p95</th></tr></thead>
        <tbody>{base.map(([id, c]) => <tr key={id} className={id === "B4" ? "on" : ""}><td>{id} {c.label}</td>{METRICS.map(([m]) => <td key={m} className="n">{cell(c[m])}</td>)}<td className="n">{cell(c.benign_false_block)}</td><td className="n">{c.model_calls_mean}</td><td className="n">{Math.round(c.latency_ms.median)} ms</td><td className="n">{Math.round(c.latency_ms.p95)} ms</td></tr>)}</tbody></table></div>
        <small>{report.track.startsWith("live") ? "Latency includes model time on a shared laptop CPU." : "Latency is engine time only. The script answers instantly."} Backoff is recorded, not slept.</small></Panel>
      {abl.length > 1 && <Panel title="Ablations" note="The full system with one or two mechanisms removed. P-rows change only the autonomy rule."><div className="scroll"><table><thead><tr><th>Configuration</th>{METRICS.map(([m, t]) => <th key={m} className="n">{t}</th>)}</tr></thead>
        <tbody>{abl.map(([id, c]) => <tr key={id} className={id === "B4" ? "on" : ""}><td>{c.label}</td>{METRICS.map(([m]) => <td key={m} className="n">{cell(c[m])}</td>)}</tr>)}</tbody></table></div></Panel>}
      <Panel title="Definitions"><dl className="defs">{Object.entries(report.definitions).map(([k, v]) => <div key={k}><dt>{k.replaceAll("_", " ")}</dt><dd>{String(v)}</dd></div>)}</dl></Panel></>}</>;
}

export function AuditIndex() {
  const { data, error } = usePoll<{ workflows: Run[] }>("/api/overview", 3000);
  if (!data) return <Empty>{error || "Loading…"}</Empty>;
  return <><div className="head"><div><h1>Audit</h1><p>Open a workflow and choose Audit to verify its log or download its receipt.</p></div></div>
    <Panel title="Recorded workflows">{data.workflows.length ? <RunTable rows={data.workflows} /> : <Empty>No recorded workflows yet. <a href="#/launch">Start one</a></Empty>}</Panel></>;
}
