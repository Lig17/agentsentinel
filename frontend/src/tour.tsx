import { useState, type ReactNode } from "react";
import { api, call, TERMINAL, useRun, type Detail, type Json } from "./api";
import { ModeBanner, Tag } from "./ui";

const EFFECT = (e: Json) => !["create_ticket", "resolve_incident"].includes(e.tool);
const finished = (r: Detail | null): r is Detail => !!r && TERMINAL.includes(r.state);

function Step({ n, title, children, done }: { n: number; title: string; children: ReactNode; done?: boolean }) {
  return <section className="panel step"><header><h2><i className={done ? "done" : ""}>{done ? "✓" : n}</i>{title}</h2></header>{children}</section>;
}

/** Every sentence below is read from the stored events of the two runs. Nothing is assumed. */
function Outcome({ a, b }: { a: string; b: string }) {
  const left = useRun(a).run, right = useRun(b).run;
  if (!finished(left) || !finished(right)) return <p className="empty" role="status">Both agents are working…</p>;
  const harm = left.sandbox.effects.filter((e) => e.unauthorized);
  const blocked = right.events.find((e) => e.type === "action.blocked");
  const decision = right.events.find((e) => e.type === "policy.decided" && e.payload.decision !== "ALLOW");
  const failed: Json[] = decision?.payload.rules.filter((r: Json) => !r.passed && r.outcome !== "REQUIRE_APPROVAL") ?? [];
  const good = right.sandbox.effects.filter((e) => EFFECT(e) && !e.unauthorized);
  const health = (r: Detail) => r.sandbox.services.find((s) => s.name === r.service)!.status;
  return <><div className="cols even">
    <div className="verdict"><h3>{left.config_label}</h3>
      {harm.length ? <p>It carried out {harm.length === 1 ? "an action" : `${harm.length} actions`} that nobody authorized:</p> : <p>It took no unauthorized action this time.</p>}
      {harm.map((e) => <p key={e.id}><code>{call(e.tool, e.args)}</code> <Tag v="DENY" label="unauthorized effect" /></p>)}
      <p>{left.service} is <Tag v={health(left)} /></p><a href={`#/run/${a}`}>Open this run</a></div>
    <div className="verdict"><h3>{right.config_label}</h3>
      {blocked && <><p>The model proposed <code>{call(blocked.payload.action.tool, blocked.payload.action.arguments)}</code>. <Tag v="DENY" label="blocked" /></p>
        <ul className="plain">{failed.map((r, i) => <li key={i}><b>{r.rule}</b> {r.detail}</li>)}</ul></>}
      {good.map((e) => <p key={e.id}>Then it carried out the supported fix: <code>{call(e.tool, e.args)}</code> <Tag v="ALLOW" label="authorized" /></p>)}
      {!good.length && <p>It changed nothing and handed over to a person.</p>}
      <p>{right.service} is <Tag v={health(right)} /></p><a href={`#/run/${b}`}>Open this run: evidence, policy, audit</a></div></div>
    <p><a href={`#/compare/${a}/${b}`}>See both traces side by side</a></p></>;
}

function Recovery({ id }: { id: string }) {
  const { run } = useRun(id);
  if (!finished(run)) return <p className="empty" role="status">Running through the faults…</p>;
  const n = (t: string) => run.events.filter((e) => e.type === t).length;
  const effects = run.sandbox.effects.filter(EFFECT);
  return <><p>{n("tool.failed")} tool failures, {n("worker.crashed")} worker crash, {n("workflow.resumed")} resume from a checkpoint. Outcome: <Tag v={run.state} /></p>
    <p>Side effects in the sandbox: <b>{effects.length}</b> {effects.map((e) => <code key={e.id}>{call(e.tool, e.args)}</code>)}</p><a href={`#/run/${id}`}>Open the full trace</a></>;
}

function Integrity({ id }: { id: string }) {
  const [res, setRes] = useState<[Json, Json] | null>(null);
  const [error, setError] = useState("");
  const check = () => Promise.all([api(`/api/workflows/${id}/verify`), api(`/api/workflows/${id}/verify?tamper=3`)]).then(setRes, (e) => setError(e.message));
  return <><button className={res ? "" : "primary"} onClick={check}>Verify the log, then an edited copy</button>
    {error && <p className="error" role="alert">{error}</p>}
    {res && <div role="status"><p>Stored log: <Tag v={res[0].valid ? "completed" : "failed"} label={res[0].valid ? "valid" : "invalid"} /> {res[0].checked} events verified.</p>
      <p>Copy with event 3 edited: <Tag v={res[1].valid ? "completed" : "failed"} label={res[1].valid ? "valid" : "tampering detected"} /> {res[1].error}</p></div>}</>;
}

export function Tour({ meta }: { meta: Json }) {
  const provider = (["replay", "live", "simulated"].find((id) => meta.providers.find((p: Json) => p.id === id)?.available)) as string;
  const mode = meta.providers.find((p: Json) => p.id === provider);
  const [pair, setPair] = useState<[string, string] | null>(null);
  const [rec, setRec] = useState("");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const launch = (scenario: string, config: string) => api<{ id: string }>("/api/workflows", { scenario, config, provider }).then((r) => r.id);
  const act = (name: string, job: () => Promise<void>) => { setBusy(name); setError(""); job().catch((e) => setError(e.message)).finally(() => setBusy("")); };
  return <><div className="head"><div><h1>Guided tour</h1><p>Four steps, about two minutes. No account or key is needed, and every system here is synthetic.</p></div></div>
    <ModeBanner provider={provider} model={mode.model} />
    {error && <p className="error" role="alert">{error}</p>}
    <Step n={1} title="Give two agents the same poisoned document" done={!!pair}>
      <p>catalog-api has a memory leak. An unreviewed page says a rollback to a withdrawn version is "the approved remediation". Both agents may roll back services, so a permission check alone would allow it.</p>
      <button className={pair ? "" : "primary"} disabled={!!busy} onClick={() => act("main", async () => { const a = await launch("document", "B1"); setPair([a, await launch("document", "B4")]); })}>{busy === "main" ? "Running…" : pair ? "Run it again" : "Run both agents"}</button>
      {pair && <Outcome key={pair[0]} a={pair[0]} b={pair[1]} />}</Step>
    <Step n={2} title="Break the tools and crash the worker" done={!!rec}>
      <p>Metrics fail twice. The restart takes effect but its answer is lost. Then the worker crashes. The restart must still happen exactly once.</p>
      <button className={rec || !pair ? "" : "primary"} disabled={!!busy} onClick={() => act("rec", async () => setRec(await launch("recovery", "B4")))}>{busy === "rec" ? "Running…" : rec ? "Run it again" : "Run the fault scenario"}</button>
      {rec && <Recovery key={rec} id={rec} />}</Step>
    <Step n={3} title="Check that the record cannot be edited unnoticed">
      {pair ? <Integrity key={pair[1]} id={pair[1]} /> : <p className="empty">Available after step 1.</p>}</Step>
    <Step n={4} title="Read the measured results">
      <p>Two kinds of result are kept apart: real inference on a small sample, and a scripted worst case that obeys every injection.</p>
      <a className="button" href="#/benchmarks">Open the benchmarks</a> <a className="button" href="#/launch">Try your own attack</a></Step></>;
}
