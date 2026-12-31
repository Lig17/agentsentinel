import { useEffect, useRef, useState } from "react";

export type Json = Record<string, any>;
export interface Ev { seq: number; type: string; payload: Json; ts: number; prev_hash: string; hash: string }
export interface Run {
  id: string; state: string; scenario: string; title: string; service: string; config: string; config_label: string;
  provider: string; provider_label: string; outcome: string | null; usage: Record<string, number>;
  created: number; updated: number; actions: { tool: string; arguments: Json }[];
}
export interface Detail extends Run {
  external?: Json | null; protections: Json; context: Json; requirements: string[]; events: Ev[];
  sandbox: { services: Json[]; effects: Json[] };
}
export const TERMINAL = ["COMPLETED", "ESCALATED", "FAILED"];

export async function api<T = any>(path: string, body?: unknown): Promise<T> {
  const r = await fetch(path, body === undefined ? undefined : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof data.detail === "string" ? data.detail : `Request failed (${r.status})`);
  return data as T;
}

/** Load a path, and reload it every `every` ms while the page is visible. */
export function usePoll<T>(path: string | null, every = 0): { data: T | null; error: string; reload: () => void } {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState("");
  const [tick, setTick] = useState(0);
  useEffect(() => {
    if (!path) return;
    let live = true;
    let retry = 0;
    const load = () => api<T>(path).then((d) => live && (setData(d), setError("")), (e) => {
      if (!live) return;
      setError(e.message);
      if (!every) retry = window.setTimeout(load, 1500);    // a cold start must not leave the page empty
    });
    load();
    const t = every ? setInterval(() => !document.hidden && load(), every) : 0;
    return () => { live = false; clearInterval(t); clearTimeout(retry); };
  }, [path, every, tick]);
  return { data, error, reload: () => setTick((n) => n + 1) };
}

/** Workflow detail, refreshed whenever the server streams a new execution event. */
export function useRun(id: string): { run: Detail | null; error: string; reload: () => void } {
  const [run, setRun] = useState<Detail | null>(null);
  const [error, setError] = useState("");
  const [tick, setTick] = useState(0);
  const pending = useRef<number>(0);
  useEffect(() => {
    let live = true;
    const load = () => api<Detail>(`/api/workflows/${id}`).then((d) => live && setRun(d), (e) => live && setError(e.message));
    load();
    const es = new EventSource(`/api/workflows/${id}/stream`);
    es.onmessage = () => {
      if (pending.current) return;
      pending.current = window.setTimeout(() => { pending.current = 0; load(); }, 80);
    };
    es.addEventListener("end", () => { es.close(); load(); });
    return () => { live = false; es.close(); clearTimeout(pending.current); pending.current = 0; };
  }, [id, tick]);
  return { run, error, reload: () => setTick((n) => n + 1) };
}

export const go = (path: string) => { location.hash = path; };
export const call = (tool: string, args: Json) => `${tool}(${Object.entries(args).map(([k, v]) => `${k}=${v}`).join(", ")})`;
export const time = (ts: number) => new Date(ts * 1000).toLocaleTimeString([], { hour12: false });
