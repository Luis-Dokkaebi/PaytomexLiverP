import { useMemo } from "react";
import { Database, ShieldCheck, ArrowRight } from "lucide-react";
import type { RunDoc, RunEvent } from "../types";

export const BDS = [
  { id: "LVP_PRODUCT_MASTER", nombre: "Product Master", capa: "ERP origen · capa 1", agentes: ["AG-25", "AG-10"] },
  { id: "LVP_INTEGRATION_HUB", nombre: "Integration Hub", capa: "Sistema A + Sistema B + ETL · capas 2–4", agentes: ["AG-15", "AG-16", "AG-23"] },
  { id: "LVP_ECOMMERCE_CATALOG", nombre: "E-Commerce Catalog", capa: "Catálogo · capa 5", agentes: ["AG-26", "AG-27"] },
  { id: "LVP_WAREHOUSE_WMS", nombre: "Warehouse WMS", capa: "WMS logístico · capa 6", agentes: ["AG-26", "AG-27"] },
] as const;

function evaluacionVisible(events: RunEvent[]) {
  return events.some((e) => e.event_type === "evaluation_completed" && !e.sku);
}

export function DatabasesPanel({ doc, events }: { doc: RunDoc; events: RunEvent[] }) {
  const evalLista = evaluacionVisible(events);
  const stats = useMemo(() => {
    const out: Record<string, { ini: number; fin: number; iniErr: number; finErr: number; n: number }> = {};
    for (const b of BDS) out[b.id] = { ini: 0, fin: 0, iniErr: 0, finErr: 0, n: 0 };
    for (const c of doc.evaluacion_externa.casos) {
      for (const b of BDS) {
        const i = c.bd_inicio_vs_gt?.[b.id], f = c.bd_final_vs_gt?.[b.id];
        if (!i || !f) continue;
        out[b.id].n++;
        if (i.length) out[b.id].ini++;
        if (f.length) out[b.id].fin++;
        out[b.id].iniErr += i.length;
        out[b.id].finErr += f.length;
      }
    }
    return out;
  }, [doc]);
  const ultimo = useMemo(() => {
    const m: Record<string, RunEvent | undefined> = {};
    for (const e of events) for (const b of BDS) if (e.agent_id && (b.agentes as readonly string[]).includes(e.agent_id) && e.event_type !== "agent_started") m[b.id] = e;
    return m;
  }, [events]);
  const gr = events.filter((e) => e.agent_id === "AG-09" && e.node_id === "agente_4_gobierno_mdm").length;
  const procesados = new Set(events.filter((e) => e.event_type === "case_started").map((e) => e.sku)).size;

  return (
    <div className="panel p-4">
      <div className="flex items-baseline justify-between mb-3 flex-wrap gap-2">
        <h3 className="text-sm font-semibold tracking-wide text-mute">4 BASES · INICIO → FINAL</h3>
        <span className="text-xs text-mute">{evalLista ? "verificado contra referencia independiente" : `${procesados}/${doc.skus.length} casos en curso`}</span>
      </div>
      <div className="grid gap-3">
        {BDS.map((b) => {
          const s = stats[b.id];
          const ev = ultimo[b.id];
          return (
            <div key={b.id} className="panel-2 p-3">
              <div className="flex items-center gap-2">
                <Database size={16} className="text-golden shrink-0" />
                <span className="font-mono text-[13px] font-semibold truncate">{b.id}</span>
              </div>
              <p className="text-xs text-mute mt-0.5">{b.capa}</p>
              {evalLista ? (
                <div className="mt-2 flex items-center gap-3">
                  <Contador label="inicio" n={s.ini} total={s.n} err={s.iniErr} />
                  <ArrowRight size={16} className="text-mute" />
                  <Contador label="final" n={s.fin} total={s.n} err={s.finErr} />
                </div>
              ) : (
                <p className={`mt-2 text-xs leading-snug ${ev ? "text-ink rise" : "text-mute"}`} key={ev?.event_id}>
                  {ev ? <><span className="font-mono text-agent mr-1">{ev.agent_id}</span>{ev.sku} · {ev.message}</> : "esperando actividad…"}
                </p>
              )}
            </div>
          );
        })}
        <div className="panel-2 p-3 border-golden/40">
          <div className="flex items-center gap-2">
            <ShieldCheck size={16} className="text-golden" />
            <span className="font-mono text-[13px] font-semibold">LVP_MDM_GOVERNANCE</span>
          </div>
          <p className="text-xs text-mute mt-0.5">Golden Records + políticas de survivorship (sandbox)</p>
          <p className="mt-2 text-sm"><span className="font-mono text-golden text-lg">{gr}</span> políticas <span className="font-mono">MDM_CURATED_WINS_OVER_LEGACY_BATCH</span> activas</p>
        </div>
      </div>
    </div>
  );
}

function Contador({ label, n, total, err }: { label: string; n: number; total: number; err: number }) {
  const bad = n > 0;
  return (
    <div className="flex-1">
      <div className="text-[11px] uppercase tracking-wider text-mute">{label}</div>
      <div className={`font-mono text-xl font-semibold ${bad ? "text-anom" : "text-pass"}`}>{n}<span className="text-mute text-sm">/{total}</span></div>
      <div className="text-[11px] text-mute">registros con discrepancia · {err} campos</div>
    </div>
  );
}

const ROL_STYLE: Record<string, string> = {
  EJECUTADO: "border-pass/60 text-pass bg-pass/10",
  FALLIDO: "border-anom/60 text-anom bg-anom/10",
  DISPONIBLE_NO_EJECUTADO: "border-agent/50 text-agent",
  NO_IMPLEMENTADO: "border-line text-mute/60",
  NO_CONECTADO: "border-alert/40 text-alert/80",
};

export function RolesPanel({ doc, events, done }: { doc: RunDoc; events: RunEvent[]; done: boolean }) {
  const vivos = useMemo(() => {
    const ok = new Set<string>(), fail = new Set<string>();
    for (const e of events) {
      if (!e.agent_id) continue;
      if (["agent_completed", "agent_progress", "security_rejected", "approval_required"].includes(e.event_type)) ok.add(e.agent_id);
      if (e.event_type === "agent_failed") fail.add(e.agent_id);
    }
    return { ok, fail };
  }, [events]);
  const roles = doc.roles.map((r) => {
    let estado = r.implementacion;
    if (r.implementacion === "IMPLEMENTADO") {
      estado = vivos.fail.has(r.id) ? "FALLIDO" : vivos.ok.has(r.id) ? "EJECUTADO" : "DISPONIBLE_NO_EJECUTADO";
    }
    return { ...r, estado };
  });
  const c = (s: string) => roles.filter((r) => r.estado === s).length;
  return (
    <div className="panel p-4">
      <div className="flex items-baseline justify-between mb-3 flex-wrap gap-2">
        <h3 className="text-sm font-semibold tracking-wide text-mute">RED DE 33 ROLES</h3>
        <span className="text-xs text-mute font-mono">
          33 configurados · {roles.filter((r) => r.implementacion === "IMPLEMENTADO").length} implementados · <span className="text-pass">{c("EJECUTADO")} ejecutados</span>
          {done ? "" : " (en curso)"}
        </span>
      </div>
      <div className="grid grid-cols-[repeat(auto-fill,minmax(150px,1fr))] gap-1.5">
        {roles.map((r) => (
          <div key={r.id} title={`${r.nombre}\n${r.componente || ""}\n${r.estado}`}
            className={`border rounded-md px-2 py-1.5 text-[11px] leading-tight transition-colors duration-300 ${ROL_STYLE[r.estado]}`}>
            <span className="font-mono font-semibold">{r.id}</span> <span className="opacity-90">{r.nombre}</span>
            <div className="text-[9.5px] opacity-70 mt-0.5 font-mono">{r.estado.replaceAll("_", " ")}</div>
          </div>
        ))}
      </div>
    </div>
  );
}

function pct(v: number | null | undefined) {
  return v === null || v === undefined ? "NO APLICA" : `${(v * 100).toFixed(1)}%`;
}

export function MetricsPanel({ doc, events }: { doc: RunDoc; events: RunEvent[] }) {
  if (!evaluacionVisible(events)) {
    return (
      <div className="panel p-4 text-sm text-mute">
        <h3 className="text-sm font-semibold tracking-wide mb-2">EVALUADOR EXTERNO</h3>
        Las métricas aparecen cuando el evaluador externo termina. Se calculan contra Ground Truth aislado, nunca contra el Golden Record propuesto.
      </div>
    );
  }
  const ev = doc.evaluacion_externa;
  const m = ev.metricas;
  const mc = m.matriz_confusion;
  const color = ev.veredicto_global === "PASS" ? "text-pass" : ev.veredicto_global === "FAIL" ? "text-anom" : "text-alert";
  const filas: Array<[string, string]> = [
    ["precision", "Precision"], ["recall", "Recall"], ["specificity", "Specificity"], ["accuracy_deteccion", "Accuracy detección"],
    ["exactitud_causa_raiz", "Exactitud causa raíz"], ["tasa_correccion_integral", "Corrección integral"],
    ["tasa_regresion", "Tasa de regresión"], ["porcentaje_no_verificable", "No verificable"], ["tasa_fallos_tecnicos_llm", "Fallos técnicos LLM"],
  ];
  return (
    <div className="panel p-4 rise">
      <div className="flex items-baseline justify-between mb-3">
        <h3 className="text-sm font-semibold tracking-wide text-mute">EVALUADOR EXTERNO · GROUND TRUTH AISLADO</h3>
        <span className={`font-mono font-bold text-lg ${color}`}>{ev.veredicto_global.replace("_", " ")}</span>
      </div>
      <div className="grid grid-cols-4 gap-2 mb-3 text-center">
        {(["TP", "FP", "TN", "FN"] as const).map((k) => (
          <div key={k} className="panel-2 py-2">
            <div className="text-[11px] text-mute">{k}</div>
            <div className={`font-mono text-xl ${k === "FP" || k === "FN" ? (mc[k] ? "text-anom" : "text-mute") : "text-pass"}`}>{mc[k]}</div>
          </div>
        ))}
      </div>
      <table className="w-full text-[12.5px]">
        <tbody>
          {filas.map(([k, l]) => (
            <tr key={k} className="border-b border-white/[.04]">
              <td className="py-1 text-mute">{l}</td>
              <td className="py-1 font-mono text-right">{pct(m[k]?.valor)}</td>
              <td className="py-1 font-mono text-right text-mute text-[11px]">
                {m[k]?.numerador !== undefined ? `${m[k].numerador}/${m[k].denominador}` : m[k]?.denominador !== undefined ? `den ${m[k].denominador}` : ""}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="text-[11px] text-mute mt-2">{doc.llm.nota} Las métricas sobre datos sintéticos no son evidencia de desempeño en datos reales.</p>
    </div>
  );
}
