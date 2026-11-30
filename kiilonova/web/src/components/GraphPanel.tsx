import { useMemo } from "react";
import type { RunEvent } from "../types";

type P = { x: number; y: number };
const POS: Record<string, P> = {
  START: { x: 36, y: 190 },
  nodo_observabilidad: { x: 160, y: 190 },
  agente_1_diagnostico: { x: 345, y: 190 },
  agente_2_curacion: { x: 525, y: 80 },
  agente_3_integracion: { x: 710, y: 80 },
  agente_4_gobierno_mdm: { x: 895, y: 80 },
  nodo_bypass_sano: { x: 640, y: 305 },
  agente_5_verificador: { x: 930, y: 255 },
  END: { x: 1080, y: 255 },
};
const LABEL: Record<string, [string, string, string]> = {
  nodo_observabilidad: ["Observabilidad", "soporte", "AG-04 · AG-07"],
  agente_1_diagnostico: ["Agente 1 · Diagnóstico", "LLM", "AG-18"],
  agente_2_curacion: ["Agente 2 · Curación", "LLM + herramienta", "AG-09 · AG-24 · AG-25"],
  agente_3_integracion: ["Agente 3 · Integración", "determinista", "AG-15 · AG-16 · AG-23"],
  agente_4_gobierno_mdm: ["Agente 4 · Gobierno", "determinista", "AG-09"],
  nodo_bypass_sano: ["Bypass sano", "soporte", "0 mutaciones"],
  agente_5_verificador: ["Agente 5 · Verificador", "T+24h / T+48h", "AG-26 · AG-27 · AG-17 · AG-33"],
};
const EDGES: Array<[string, string, "main" | "retry" | "end"]> = [
  ["START", "nodo_observabilidad", "main"],
  ["nodo_observabilidad", "agente_1_diagnostico", "main"],
  ["agente_1_diagnostico", "agente_2_curacion", "main"],
  ["agente_1_diagnostico", "nodo_bypass_sano", "main"],
  ["agente_2_curacion", "agente_3_integracion", "main"],
  ["agente_3_integracion", "agente_4_gobierno_mdm", "main"],
  ["agente_4_gobierno_mdm", "agente_5_verificador", "main"],
  ["nodo_bypass_sano", "agente_5_verificador", "main"],
  ["agente_5_verificador", "END", "main"],
  ["agente_5_verificador", "agente_1_diagnostico", "retry"],
  ["agente_5_verificador", "agente_2_curacion", "retry"],
];
const W = 172, H = 56;

function path(a: string, b: string, kind: string) {
  const p = POS[a], q = POS[b];
  if (kind === "retry") {
    const dy = b === "agente_1_diagnostico" ? 140 : -120;
    return `M ${p.x} ${p.y + (dy > 0 ? H / 2 : -H / 2)} C ${p.x - 60} ${p.y + dy}, ${q.x + 60} ${q.y + dy}, ${q.x} ${q.y + (dy > 0 ? H / 2 : -H / 2)}`;
  }
  const x1 = p.x + (a === "START" ? 14 : W / 2), x2 = q.x - (b === "END" ? 14 : W / 2);
  const mx = (x1 + x2) / 2;
  return `M ${x1} ${p.y} C ${mx} ${p.y}, ${mx} ${q.y}, ${x2} ${q.y}`;
}

export function GraphPanel({ events, registrados, compact = false }: { events: RunEvent[]; registrados: string[]; compact?: boolean }) {
  const { visits, edgeCount, lastEdge, activeNode, activeSku } = useMemo(() => {
    const visits: Record<string, number> = {};
    const edgeCount: Record<string, number> = {};
    let lastEdge = "", activeNode = "", activeSku = "";
    for (const e of events) {
      if (e.event_type === "edge_activated") {
        const from = String(e.metadata.from), to = String(e.metadata.to);
        visits[to] = (visits[to] || 0) + 1;
        if (from === "START") edgeCount["START>nodo_observabilidad"] = (edgeCount["START>nodo_observabilidad"] || 0) + 1;
        else edgeCount[`${from}>${to}`] = (edgeCount[`${from}>${to}`] || 0) + 1;
        lastEdge = from === "START" ? "START>nodo_observabilidad" : `${from}>${to}`;
        activeNode = to;
        activeSku = e.sku || "";
      }
      if (e.event_type === "case_completed" || e.event_type === "case_failed") {
        edgeCount["agente_5_verificador>END"] = (edgeCount["agente_5_verificador>END"] || 0) + 1;
        lastEdge = "agente_5_verificador>END";
        activeNode = "END";
      }
    }
    return { visits, edgeCount, lastEdge, activeNode, activeSku };
  }, [events]);

  return (
    <div className={`panel ${compact ? "p-2" : "p-4"} h-full flex flex-col`}>
      {!compact && (
        <div className="flex items-baseline justify-between mb-2 gap-2 flex-wrap">
          <h3 className="text-sm font-semibold tracking-wide text-mute">GRAFO LANGGRAPH · {registrados.length} NODOS REGISTRADOS</h3>
          <span className="font-mono text-xs text-golden">{activeSku ? `procesando ${activeSku}` : "en espera"}</span>
        </div>
      )}
      <svg viewBox="0 0 1110 400" className="w-full h-full min-h-0" role="img" aria-label="Grafo de agentes">
        <defs>
          <marker id="arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
            <path d="M 0 0 L 10 5 L 0 10 z" fill="rgba(148,163,184,.6)" />
          </marker>
          <marker id="arr-on" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
            <path d="M 0 0 L 10 5 L 0 10 z" fill="#10B981" />
          </marker>
        </defs>
        {EDGES.map(([a, b, k]) => {
          const key = `${a}>${b}`;
          const n = edgeCount[key] || 0;
          const live = key === lastEdge;
          return (
            <g key={key}>
              <path d={path(a, b, k)} fill="none" stroke={live ? "#10B981" : n ? "rgba(139,92,246,.75)" : "rgba(148,163,184,.18)"}
                strokeWidth={live ? 3 : n ? 2 : 1.2} strokeDasharray={k === "retry" && !live ? "5 5" : undefined}
                className={live ? "edge-live" : ""} markerEnd={`url(#${live ? "arr-on" : "arr"})`} />
              {n > 0 && !compact && (() => {
                const p = POS[a], q = POS[b];
                const x = k === "retry" ? (p.x + q.x) / 2 : (p.x + q.x) / 2;
                const y = k === "retry" ? (b === "agente_1_diagnostico" ? 345 : 0) : (p.y + q.y) / 2 - 8;
                return <text x={x} y={y + 14} textAnchor="middle" className="font-mono" fontSize="12" fill="#94A3B8">×{n}</text>;
              })()}
            </g>
          );
        })}
        {(["START", "END"] as const).map((k) => (
          <g key={k}>
            <circle cx={POS[k].x} cy={POS[k].y} r={14} fill={activeNode === k ? "#10B981" : "#131C31"} stroke="rgba(148,163,184,.4)" />
            <text x={POS[k].x} y={POS[k].y + 34} textAnchor="middle" fontSize="12" fill="#94A3B8" className="font-mono">{k}</text>
          </g>
        ))}
        {Object.entries(LABEL).map(([id, [title, kind, roles]]) => {
          const p = POS[id];
          const seen = (visits[id] || 0) > 0;
          const active = activeNode === id;
          const registered = registrados.includes(id);
          return (
            <g key={id} transform={`translate(${p.x - W / 2} ${p.y - H / 2})`} opacity={seen ? 1 : 0.32}
              style={{ transition: "opacity .4s" }}>
              <rect width={W} height={H} rx={10} fill={active ? "rgba(16,185,129,.14)" : "#131C31"}
                stroke={active ? "#10B981" : seen ? "rgba(139,92,246,.8)" : "rgba(148,163,184,.3)"} strokeWidth={active ? 2.5 : 1.3} />
              <text x={10} y={19} fontSize="13" fontWeight={700} fill="#E2E8F0">{title}</text>
              <text x={10} y={35} fontSize="10.5" fill="#94A3B8">{kind}{!registered ? " · NO REGISTRADO" : ""}</text>
              <text x={10} y={48} fontSize="10" fill="#8B5CF6" className="font-mono">{roles}</text>
              {seen && <text x={W - 8} y={19} textAnchor="end" fontSize="11" fill="#10B981" className="font-mono">×{visits[id]}</text>}
            </g>
          );
        })}
      </svg>
    </div>
  );
}
