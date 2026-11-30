import { useEffect, useMemo, useRef, useState } from "react";
import type { RunEvent } from "../types";
import { fmtElapsed, isNarrative, STATUS_COLOR } from "../lib/replay";

export function agentLabel(e: RunEvent) {
  if (e.agent_id) return e.agent_id;
  if (e.agent_name) return e.agent_name === "EVALUADOR EXTERNO" ? "EVAL-EXT" : e.agent_name;
  if (e.event_type === "approval_granted") return "POLÍTICA L2";
  return "MOTOR";
}

export function Terminal({ events, big = false, maxHeight }: { events: RunEvent[]; big?: boolean; maxHeight?: string }) {
  const [transiciones, setTransiciones] = useState(false);
  const [filtroSku, setFiltroSku] = useState("");
  const ref = useRef<HTMLDivElement>(null);
  const skus = useMemo(() => Array.from(new Set(events.map((e) => e.sku).filter(Boolean))) as string[], [events]);
  const rows = useMemo(
    () => events.filter((e) => (transiciones || isNarrative(e)) && (!filtroSku || e.sku === filtroSku || !e.sku)),
    [events, transiciones, filtroSku],
  );
  useEffect(() => {
    const el = ref.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [rows.length]);

  return (
    <div className="panel flex flex-col min-h-0 h-full">
      <div className="flex items-center justify-between gap-2 px-4 py-2 border-b border-line flex-wrap">
        <h3 className="text-sm font-semibold tracking-wide text-mute">TERMINAL CRONOLÓGICO · eventos reales del motor</h3>
        <div className="flex items-center gap-3 text-xs text-mute">
          <select value={filtroSku} onChange={(e) => setFiltroSku(e.target.value)}
            className="bg-s2 border border-line rounded px-2 py-1 font-mono text-ink" aria-label="Filtrar por SKU">
            <option value="">todos los SKU</option>
            {skus.map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
          <label className="flex items-center gap-1 cursor-pointer">
            <input type="checkbox" checked={transiciones} onChange={(e) => setTransiciones(e.target.checked)} />
            transiciones
          </label>
        </div>
      </div>
      <div ref={ref} className="overflow-y-auto scroll-thin px-3 py-2 min-h-0 flex-1" style={{ maxHeight }}>
        {rows.length === 0 && <p className="text-mute text-sm p-3">Sin eventos todavía.</p>}
        {rows.map((e) => (
          <div key={e.event_id} className={`rise grid ${big ? "grid-cols-[88px_96px_1fr] text-[15px] py-1.5" : "grid-cols-[92px_92px_78px_1fr] text-[12.5px] py-[3px]"} gap-2 items-baseline border-b border-white/[.03]`}>
            <span className="font-mono text-mute">{fmtElapsed(e.elapsed_ms)}</span>
            <span className={`font-mono font-semibold truncate ${e.agent_id ? "text-agent" : e.agent_name === "EVALUADOR EXTERNO" ? "text-golden" : "text-mute"}`}
              title={e.agent_name || ""}>{agentLabel(e)}</span>
            {!big && <span className="font-mono text-mute/80 truncate">{e.sku || ""}</span>}
            <span className={`${STATUS_COLOR[e.status] === "text-anom" ? "text-anom" : "text-ink"} leading-snug`}>
              <span className={`inline-block w-1.5 h-1.5 rounded-full mr-2 align-middle ${dot(e.status)}`} />
              {big && e.sku ? <span className="font-mono text-mute mr-1">{e.sku}</span> : null}
              {e.message}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}

function dot(s: string) {
  return { ok: "bg-pass", warning: "bg-alert", failed: "bg-anom", running: "bg-agent", skipped: "bg-mute", pending: "bg-alert", info: "bg-golden" }[s] || "bg-mute";
}
