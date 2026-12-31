import { StrictMode, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { usePoll, type Json } from "./api";
import { Approvals, AuditIndex, Benchmarks, Command, Launch } from "./pages";
import { Compare, RunPage } from "./run";
import { Tour } from "./tour";
import { Empty } from "./ui";
import "./style.css";

const NAV = [["", "Command center"], ["tour", "Guided tour"], ["launch", "Start a workflow"], ["approvals", "Approvals"], ["audit", "Audit"], ["benchmarks", "Benchmarks"]];

function App() {
  const read = () => location.hash.replace(/^#\/?/, "").split("/");
  const [route, setRoute] = useState(read);
  useEffect(() => {
    const on = () => { setRoute(read()); window.scrollTo(0, 0); };
    addEventListener("hashchange", on);
    return () => removeEventListener("hashchange", on);
  }, []);
  const { data: meta, error } = usePoll<Json>("/api/meta");
  const { data: waiting } = usePoll<Json[]>(meta ? "/api/approvals" : null, 4000);
  const n = waiting?.filter((g) => g.status === "PENDING").length ?? 0;
  const [page, a, b] = route;
  return <div className="app"><nav aria-label="Main"><a className="brand" href="#/"><img src="/icon.svg" alt="" width="26" height="26" />AgentSentinel</a>
    {NAV.map(([id, label]) => <a key={id} href={`#/${id}`} aria-current={page === id ? "page" : undefined}>{label}{id === "approvals" && n > 0 && <em>{n}</em>}</a>)}
    <small>Sandbox demo with synthetic data. Policy {meta?.policy.version ?? "…"}</small></nav>
    <main>{!meta ? <Empty>{error ? `The server did not answer: ${error}` : "Loading…"}</Empty>
      : page === "tour" ? <Tour meta={meta} /> : page === "launch" ? <Launch meta={meta} /> : page === "run" ? <RunPage key={a} id={a} /> : page === "compare" ? <Compare key={a + b} a={a} b={b} />
      : page === "approvals" ? <Approvals /> : page === "audit" ? <AuditIndex /> : page === "benchmarks" ? <Benchmarks /> : <Command />}</main></div>;
}
createRoot(document.getElementById("root")!).render(<StrictMode><App /></StrictMode>);
