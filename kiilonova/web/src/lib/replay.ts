import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { RunDoc, RunEvent } from "../types";

/** Replay fiel: solo reproduce eventos guardados. Cambia la velocidad, nunca los timestamps. */
export function useReplay(doc: RunDoc | null) {
  const events = doc?.eventos ?? [];
  const [cursor, setCursor] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [msPerEvent, setMsPerEvent] = useState(90);
  const timer = useRef<number | null>(null);

  useEffect(() => {
    setCursor(0);
    setPlaying(!!doc);
  }, [doc]);

  useEffect(() => {
    if (!playing || cursor >= events.length) {
      if (cursor >= events.length) setPlaying(false);
      return;
    }
    const ev = events[cursor];
    // Eventos de transición interna corren más rápido para no saturar la presentación.
    const fast = ev.event_type === "edge_activated" || ev.event_type === "state_changed";
    timer.current = window.setTimeout(() => setCursor((c) => c + 1), fast ? msPerEvent / 3 : msPerEvent);
    return () => {
      if (timer.current) window.clearTimeout(timer.current);
    };
  }, [playing, cursor, events, msPerEvent]);

  const visible = useMemo(() => events.slice(0, cursor), [events, cursor]);
  const step = useCallback(() => {
    setPlaying(false);
    setCursor((c) => Math.min(events.length, c + 1));
  }, [events.length]);
  const stepAgent = useCallback(() => {
    setPlaying(false);
    setCursor((c) => {
      let i = c;
      while (i < events.length && !isNarrative(events[i])) i++;
      return Math.min(events.length, i + 1);
    });
  }, [events]);
  const finish = useCallback(() => {
    setPlaying(false);
    setCursor(events.length);
  }, [events.length]);
  const restart = useCallback(() => {
    setCursor(0);
    setPlaying(true);
  }, []);

  return {
    visible, cursor, total: events.length, playing, setPlaying, step, stepAgent, finish, restart,
    msPerEvent, setMsPerEvent, done: cursor >= events.length && events.length > 0,
  };
}

export function isNarrative(e: RunEvent) {
  return e.event_type !== "edge_activated" && e.event_type !== "state_changed";
}

export function fmtElapsed(ms: number) {
  const m = Math.floor(ms / 60000);
  const s = Math.floor((ms % 60000) / 1000);
  const r = Math.floor(ms % 1000);
  return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}.${String(r).padStart(3, "0")}`;
}

export const STATUS_COLOR: Record<string, string> = {
  ok: "text-pass", warning: "text-alert", failed: "text-anom", running: "text-agent",
  skipped: "text-mute", pending: "text-alert", info: "text-golden",
};

export async function sha256Hex(file: File): Promise<string> {
  const buf = await file.arrayBuffer();
  const h = await crypto.subtle.digest("SHA-256", buf);
  return Array.from(new Uint8Array(h)).map((b) => b.toString(16).padStart(2, "0")).join("");
}

export function validarRunDoc(x: unknown): RunDoc {
  const d = x as RunDoc;
  if (!d || typeof d !== "object" || !String(d.schema_version || "").startsWith("kiilonova.run/2")) {
    throw new Error("JSON no es una corrida KIILONOVA V2 (schema_version kiilonova.run/2.x).");
  }
  for (const k of ["run_id", "eventos", "casos", "evaluacion_externa", "grafo"] as const) {
    if (!(k in d)) throw new Error(`Falta el campo obligatorio '${k}'.`);
  }
  const seq = d.eventos.map((e) => e.sequence);
  if (seq.some((s, i) => i > 0 && s <= seq[i - 1])) throw new Error("Eventos fuera de orden.");
  return d;
}

export const BRAND = (import.meta.env.VITE_BRAND as string | undefined) || "LIVERPOOL";
