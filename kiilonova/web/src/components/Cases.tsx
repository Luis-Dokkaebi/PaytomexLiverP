import { useMemo, useState } from "react";
import { X } from "lucide-react";
import type { Capas, Caso, EvalCaso, GoldenRecord, RunDoc, RunEvent } from "../types";

type Row = { sku: string; diag?: string; causa?: string; estado?: string; veredicto?: string; matriz?: string };

export function CasesTable({ doc, events, onOpen }: { doc: RunDoc; events: RunEvent[]; onOpen: (sku: string) => void }) {
  const rows = useMemo(() => {
    const m = new Map<string, Row>();
    for (const e of events) {
      if (!e.sku) continue;
      const r = m.get(e.sku) || { sku: e.sku };
      if (e.agent_id === "AG-18" && e.event_type === "agent_completed") {
        const d = e.metadata.diagnostico as Caso["diagnostico"];
        r.diag = d?.escenario_detectado;
        r.causa = d?.causa_raiz_sistema;
      }
      if (e.event_type === "case_completed" || e.event_type === "case_failed") r.estado = e.message.split("estado ")[1]?.split(" ")[0] || e.event_type;
      if (e.event_type === "evaluation_completed") {
        const ev = doc.evaluacion_externa.casos.find((x) => x.sku === e.sku);
        r.veredicto = ev?.veredicto;
        r.matriz = ev?.matriz;
      }
      m.set(e.sku, r);
    }
    return Array.from(m.values());
  }, [events, doc]);

  return (
    <div className="panel p-4">
      <h3 className="text-sm font-semibold tracking-wide text-mute mb-2">CASOS · FORENSIC WORKSPACE</h3>
      <div className="overflow-x-auto scroll-thin">
        <table className="w-full text-[12.5px] min-w-[640px]">
          <thead className="text-mute text-left">
            <tr className="border-b border-line">
              <th className="py-1.5 font-medium">SKU</th><th className="font-medium">Diagnóstico (agente)</th><th className="font-medium">Causa raíz</th>
              <th className="font-medium">Estado motor</th><th className="font-medium">Evaluador externo</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.sku} onClick={() => onOpen(r.sku)} className="border-b border-white/[.04] hover:bg-white/[.03] cursor-pointer rise">
                <td className="py-1.5 font-mono text-golden">{r.sku}</td>
                <td className={r.diag === "SANO_CONSISTENTE" ? "text-pass" : "text-anom"}>{r.diag || "…"}</td>
                <td className="font-mono text-mute">{r.causa || ""}</td>
                <td className="font-mono">{r.estado || "en curso"}</td>
                <td><Verdict v={r.veredicto} extra={r.matriz} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export function Verdict({ v, extra }: { v?: string; extra?: string }) {
  if (!v) return <span className="text-mute">pendiente</span>;
  const c = v === "PASS" ? "bg-pass/15 text-pass" : v === "FAIL" ? "bg-anom/15 text-anom" : "bg-alert/15 text-alert";
  return <span className={`font-mono text-[11px] px-2 py-0.5 rounded ${c}`}>{v.replace("_", " ")}{extra ? ` · ${extra}` : ""}</span>;
}

const CAMPOS: Array<[string, string]> = [["categoria", "Categoría"], ["peso_kg", "Peso kg"], ["dims", "Dimensiones cm"], ["piezas", "Piezas"], ["estado", "Estado / regla"]];

function extraer(capa: string, r: Record<string, any>) {
  const d = (l: any, a: any, h: any) => `${l}x${a}x${h}`;
  switch (capa) {
    case "1_sistema_origen_erp": return { categoria: r.categoria, peso_kg: r.peso_kg, dims: d(r.largo_cm, r.ancho_cm, r.alto_cm), piezas: r.piezas_por_empaque, estado: r.estado };
    case "2_sistema_a_transformacion": return { categoria: r.categoria_homologada, peso_kg: r.peso_procesado_kg, dims: d(r.largo_cm, r.ancho_cm, r.alto_cm), piezas: r.piezas_por_empaque, estado: r.regla_aplicada };
    case "3_sistema_b_integracion": return { categoria: r.categoria, peso_kg: r.peso_kg, dims: d(r.dimensiones_cm.largo, r.dimensiones_cm.ancho, r.dimensiones_cm.alto), piezas: `${r.piezas_destino_catalogo}/${r.piezas_destino_wms}`, estado: r.schema_version };
    case "4_proceso_etl_posterior": return { categoria: r.categoria_final, peso_kg: r.peso_fisico_kg, dims: d(r.largo_cm, r.ancho_cm, r.alto_cm), piezas: "—", estado: `${r.estado_calculado} · ${r.job_id}` };
    case "5_catalogo_ecommerce": return { categoria: r.categoria_visible, peso_kg: r.peso_mostrado_kg, dims: r.dimensiones_mostradas_cm, piezas: r.unidades_por_compra, estado: r.estado_publicacion };
    default: return { categoria: "—", peso_kg: r.peso_bascula_esperado_kg, dims: d(r.largo_picking_cm, r.ancho_picking_cm, r.alto_picking_cm), piezas: r.piezas_por_unidad_despacho, estado: r.bloqueo_almacen ? "BLOQUEADO" : "LIBRE" };
  }
}

const NOMBRE_CAPA: Record<string, string> = {
  "1_sistema_origen_erp": "ERP · PRODUCT_MASTER", "2_sistema_a_transformacion": "Sistema A", "3_sistema_b_integracion": "Sistema B",
  "4_proceso_etl_posterior": "ETL", "5_catalogo_ecommerce": "Catálogo", "6_sistema_logistico_wms": "WMS",
};

function difiere(campo: string, v: any, gr: GoldenRecord | null | undefined) {
  if (!gr || v === "—" || v === undefined) return false;
  if (campo === "categoria") return v !== gr.categoria;
  if (campo === "peso_kg") return Math.abs(Number(v) - gr.peso_kg) > 0.05;
  if (campo === "dims") return v !== `${gr.largo_cm}x${gr.ancho_cm}x${gr.alto_cm}`;
  if (campo === "piezas") return String(v).split("/").some((x) => Number(x) !== gr.piezas_por_empaque);
  return false;
}

function TablaCapas({ capas, gr, titulo }: { capas?: Capas | null; gr?: GoldenRecord | null; titulo: string }) {
  if (!capas) return <p className="text-mute text-sm">{titulo}: no disponible.</p>;
  return (
    <div>
      <h4 className="text-xs uppercase tracking-wider text-mute mb-1">{titulo}</h4>
      <div className="overflow-x-auto scroll-thin">
        <table className="w-full text-[12px] font-mono min-w-[560px]">
          <thead><tr className="text-mute text-left">{["Capa", ...CAMPOS.map((c) => c[1])].map((h) => <th key={h} className="py-1 font-medium">{h}</th>)}</tr></thead>
          <tbody>
            {Object.keys(NOMBRE_CAPA).map((k) => {
              const x: Record<string, any> = extraer(k, capas[k] as Record<string, any>);
              return (
                <tr key={k} className="border-t border-white/[.05]">
                  <td className="py-1 text-mute font-sans">{NOMBRE_CAPA[k]}</td>
                  {CAMPOS.map(([c]) => (
                    <td key={c} className={difiere(c, x[c], gr) ? "text-anom" : "text-ink"}>{String(x[c])}</td>
                  ))}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export function CaseDetail({ doc, sku, onClose }: { doc: RunDoc; sku: string; onClose: () => void }) {
  const caso = doc.casos.find((c) => c.sku === sku);
  const ev = doc.evaluacion_externa.casos.find((c) => c.sku === sku) as EvalCaso | undefined;
  const [tab, setTab] = useState<"capas" | "golden" | "acciones" | "auditoria" | "eval">("capas");
  if (!caso) return null;
  const gr = caso.golden_record;
  return (
    <div className="fixed inset-0 z-50 bg-black/70 backdrop-blur-sm flex items-start md:items-center justify-center p-2 md:p-6" onClick={onClose}>
      <div className="panel w-full max-w-5xl max-h-[92vh] flex flex-col" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between px-5 py-3 border-b border-line gap-3">
          <div className="min-w-0">
            <div className="font-mono text-golden text-lg">{sku}</div>
            <div className="text-xs text-mute truncate">case_id {caso.case_id} · estado motor {caso.estado_caso}{caso.motivo_terminal ? ` (${caso.motivo_terminal})` : ""}</div>
          </div>
          <div className="flex items-center gap-3"><Verdict v={ev?.veredicto} extra={ev?.matriz} />
            <button onClick={onClose} className="p-1 rounded hover:bg-white/10" aria-label="Cerrar"><X size={18} /></button></div>
        </div>
        <div className="flex gap-1 px-4 pt-3 flex-wrap">
          {(["capas", "golden", "acciones", "auditoria", "eval"] as const).map((t) => (
            <button key={t} onClick={() => setTab(t)} className={`px-3 py-1.5 rounded-md text-sm ${tab === t ? "bg-agent/20 text-ink" : "text-mute hover:text-ink"}`}>
              {{ capas: "6 capas antes/después", golden: "Golden Record", acciones: "Acciones", auditoria: "Auditoría", eval: "Evaluación externa" }[t]}
            </button>
          ))}
        </div>
        <div className="overflow-y-auto scroll-thin p-5 space-y-5">
          {tab === "capas" && <>
            <p className="text-xs text-mute">En rojo: valores que difieren del Golden Record propuesto. La verdad la decide el evaluador externo (pestaña Evaluación).</p>
            <TablaCapas titulo="Inicio (snapshot antes)" capas={caso.snapshot_antes} gr={gr} />
            <TablaCapas titulo="T+24h · batch sin compuerta MDM" capas={caso.snapshot_t24} gr={gr} />
            <TablaCapas titulo="T+48h · ataque legacy + MDM Guard (final)" capas={caso.snapshot_t48} gr={gr} />
          </>}
          {tab === "golden" && gr && <div className="grid md:grid-cols-2 gap-4">
            <div className="panel-2 p-4">
              <h4 className="text-xs uppercase tracking-wider text-golden mb-2">Golden Record propuesto</h4>
              <dl className="grid grid-cols-[130px_1fr] gap-y-1 text-sm">
                {Object.entries(gr).map(([k, v]) => (
                  <div key={k} className="contents">
                    <dt className="text-mute">{k}</dt>
                    <dd className="font-mono">{String(v)} <span className="text-mute text-[11px]">← {caso.evidencia_golden?.[k] || "—"}</span></dd>
                  </div>
                ))}
              </dl>
            </div>
            <div className="panel-2 p-4 text-sm space-y-1">
              <h4 className="text-xs uppercase tracking-wider text-agent mb-2">Diagnóstico</h4>
              <p><span className="text-mute">Escenario:</span> {caso.diagnostico?.escenario_detectado}</p>
              <p><span className="text-mute">Causa raíz:</span> <span className="font-mono">{caso.diagnostico?.causa_raiz_sistema}</span></p>
              <p><span className="text-mute">Sistemas:</span> <span className="font-mono">{caso.diagnostico?.sistemas_raiz_afectados.join(", ") || "—"}</span></p>
              <ul className="list-disc ml-5 text-mute">{caso.diagnostico?.traza_causal.map((t, i) => <li key={i}>{t}</li>)}</ul>
              <p className="text-[11px] text-mute">Evidencias: <span className="font-mono">{caso.diagnostico?.evidencias_citadas.join(" · ")}</span></p>
            </div>
          </div>}
          {tab === "acciones" && <pre className="text-[11.5px] font-mono bg-bg p-3 rounded overflow-x-auto scroll-thin">{JSON.stringify(caso.acciones, null, 2)}</pre>}
          {tab === "auditoria" && <table className="w-full text-[11.5px] font-mono">
            <tbody>{(caso.auditoria || []).map((a: any) => (
              <tr key={a.event_id} className="border-b border-white/[.04] align-top">
                <td className="py-1 pr-2 text-mute whitespace-nowrap">{a.event_id}</td><td className="pr-2">{a.actor_tipo}</td>
                <td className="pr-2 text-agent">{a.actor_id}</td><td className="pr-2">{a.campo}</td>
                <td className="pr-2 text-anom">{a.valor_anterior}</td><td className="pr-2 text-pass">{a.valor_nuevo}</td>
                <td className="text-mute">{a.hash ? `#${a.hash}` : "(dataset)"}</td>
              </tr>))}</tbody>
          </table>}
          {tab === "eval" && ev && <div className="grid md:grid-cols-2 gap-3 text-sm">
            {Object.entries(ev.condiciones || {}).map(([k, v]) => (
              <div key={k} className="panel-2 px-3 py-2 flex justify-between"><span className="text-mute">{k.replaceAll("_", " ")}</span>
                <span className={`font-mono ${v === true ? "text-pass" : v === false ? "text-anom" : "text-alert"}`}>{v === null ? "NO VERIFICABLE" : v ? "OK" : "FALLA"}</span></div>
            ))}
            <p className="md:col-span-2 text-xs text-mute">Escenario real: {ev.gt_escenario} · causa raíz real: {ev.gt_causa_raiz}. Solo el evaluador externo accede a esta referencia.</p>
          </div>}
        </div>
      </div>
    </div>
  );
}
