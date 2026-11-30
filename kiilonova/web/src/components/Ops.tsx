import { useMemo, useRef, useState } from "react";
import { Download, FileUp, Play, ShieldAlert, UploadCloud, X, CheckCircle2, XCircle } from "lucide-react";
import type { AprobacionCliente, RunDoc, RunEvent } from "../types";
import { BRAND, fmtElapsed, isNarrative, sha256Hex } from "../lib/replay";
import { agentLabel } from "./Terminal";

export type ArchivoMeta = { nombre: string; tamano: number; tipo: string; sha256: string };

const ACEPTADOS = ".pdf,.docx,.xlsx,.csv,.txt,.json,.xml,.png,.jpg,.jpeg,.sql,.log";

export function Launcher({ onRun, onLoadJson, busy, error }: {
  onRun: (p: { archivos: ArchivoMeta[]; descripcion: string; skus: number }) => void;
  onLoadJson: (f: File) => void; busy: boolean; error: string | null;
}) {
  const [open, setOpen] = useState(false);
  const [archivos, setArchivos] = useState<ArchivoMeta[]>([]);
  const [hashing, setHashing] = useState(false);
  const [descripcion, setDescripcion] = useState("");
  const [skus, setSkus] = useState(1);
  const [drag, setDrag] = useState(false);
  const jsonRef = useRef<HTMLInputElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  async function agregar(fs: FileList | null) {
    if (!fs) return;
    setHashing(true);
    const nuevos: ArchivoMeta[] = [];
    for (const f of Array.from(fs).slice(0, 20)) nuevos.push({ nombre: f.name, tamano: f.size, tipo: f.type, sha256: await sha256Hex(f) });
    setArchivos((a) => [...a, ...nuevos].slice(0, 20));
    setHashing(false);
  }

  return (
    <section className="flex flex-col items-center text-center py-10 md:py-16 px-4">
      <p className="text-xs tracking-[.3em] text-mute mb-3">AUTONOMOUS DATA INTELLIGENCE & GOVERNANCE NETWORK</p>
      <h1 className="text-3xl md:text-5xl font-extrabold tracking-tight">
        Un botón. Un problema de datos. <span className="text-pass">Una investigación auditable.</span>
      </h1>
      <p className="max-w-2xl text-mute mt-4">
        Los agentes recorren curación, integración y gobierno MDM sobre 4 bases de {BRAND.toLowerCase() === "liverpool" ? "Liverpool" : BRAND} y
        muestran inicio y final de cada una. Cada línea del terminal es un evento real del motor.
      </p>
      <button onClick={() => setOpen(true)} disabled={busy}
        className="pulse-go mt-8 bg-pass hover:bg-emerald-400 disabled:opacity-60 text-[#04120c] font-extrabold text-xl md:text-2xl tracking-wide px-10 md:px-14 py-5 rounded-2xl transition-colors">
        {busy ? "EJECUTANDO MOTOR…" : `ANALIZAR ${BRAND}`}
      </button>
      <button onClick={() => jsonRef.current?.click()} className="mt-4 text-sm text-mute hover:text-ink underline underline-offset-4">
        o cargar un resultados_v2.json existente para replay
      </button>
      <input ref={jsonRef} type="file" accept=".json,application/json" className="hidden"
        onChange={(e) => e.target.files?.[0] && onLoadJson(e.target.files[0])} />
      {error && <p className="mt-4 text-anom text-sm max-w-xl">{error}</p>}

      {open && (
        <div className="fixed inset-0 z-40 bg-black/70 backdrop-blur-sm flex items-center justify-center p-3" onClick={() => setOpen(false)}>
          <div className="panel w-full max-w-2xl text-left p-5 md:p-6" onClick={(e) => e.stopPropagation()}>
            <div className="flex justify-between items-center mb-4">
              <h2 className="text-lg font-bold">Nuevo expediente</h2>
              <button onClick={() => setOpen(false)} className="p-1 rounded hover:bg-white/10" aria-label="Cerrar"><X size={18} /></button>
            </div>
            <div onDragOver={(e) => { e.preventDefault(); setDrag(true); }} onDragLeave={() => setDrag(false)}
              onDrop={(e) => { e.preventDefault(); setDrag(false); agregar(e.dataTransfer.files); }}
              onClick={() => fileRef.current?.click()}
              className={`border-2 border-dashed rounded-xl p-6 text-center cursor-pointer transition-colors ${drag ? "border-pass bg-pass/5" : "border-line hover:border-mute"}`}>
              <UploadCloud className="mx-auto text-mute" />
              <p className="mt-2 text-sm">Arrastra evidencia del incidente o haz clic</p>
              <p className="text-xs text-mute mt-1">PDF, DOCX, XLSX, CSV, TXT, JSON, XML, SQL, logs, PNG, JPG · se calcula SHA-256 en tu navegador</p>
              <input ref={fileRef} type="file" multiple accept={ACEPTADOS} className="hidden" onChange={(e) => agregar(e.target.files)} />
            </div>
            {(archivos.length > 0 || hashing) && (
              <ul className="mt-3 space-y-1 text-xs font-mono max-h-32 overflow-y-auto scroll-thin">
                {archivos.map((a) => <li key={a.sha256 + a.nombre} className="flex justify-between gap-2"><span className="truncate">{a.nombre}</span><span className="text-mute">{a.sha256.slice(0, 12)}…</span></li>)}
                {hashing && <li className="text-mute">calculando hash…</li>}
              </ul>
            )}
            <p className="text-[11px] text-alert mt-2">Los archivos se registran en el expediente con su hash. La extracción OCR/PLN (AG-02/AG-03) no está implementada: el motor analiza el dataset sintético.</p>
            <label className="block text-sm mt-4 mb-1 text-mute">Descripción del incidente (opcional)</label>
            <textarea value={descripcion} onChange={(e) => setDescripcion(e.target.value)} maxLength={2000} rows={2}
              placeholder="Ej.: catálogo y WMS muestran pesos y piezas distintas tras el batch nocturno"
              className="w-full bg-s2 border border-line rounded-lg p-2 text-sm" />
            <div className="flex items-center justify-between mt-4 gap-3 flex-wrap">
              <label className="text-sm text-mute flex items-center gap-2">SKU por escenario
                <select value={skus} onChange={(e) => setSkus(Number(e.target.value))} className="bg-s2 border border-line rounded px-2 py-1 text-ink font-mono">
                  {[1, 2, 3, 4, 5].map((n) => <option key={n} value={n}>{n} ({n * 6} casos)</option>)}
                </select>
              </label>
              <button disabled={busy || hashing} onClick={() => { setOpen(false); onRun({ archivos, descripcion, skus }); }}
                className="bg-pass text-[#04120c] font-bold px-5 py-2.5 rounded-lg flex items-center gap-2 disabled:opacity-60">
                <Play size={16} /> Ejecutar corrida
              </button>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}

export function ApprovalCard({ events, aprobacion, setAprobacion }: {
  events: RunEvent[]; aprobacion: AprobacionCliente | null; setAprobacion: (a: AprobacionCliente) => void;
}) {
  const req = events.find((e) => e.event_type === "approval_required");
  const [nombre, setNombre] = useState("");
  const [motivo, setMotivo] = useState("");
  if (!req) return null;
  const decidir = (decision: AprobacionCliente["decision"]) =>
    setAprobacion({
      decision, aprobador: nombre.trim(), motivo: motivo.trim(), timestamp: new Date().toISOString(),
      alcance: `Promoción L3 de ${String(req.metadata.cambios_sandbox)} cambio(s) validados en sandbox`,
      nota: "Registro en el navegador. No ejecuta despliegue productivo: la demo no tiene nivel L3.",
    });
  return (
    <div className="panel p-4 border-alert/50 rise">
      <div className="flex items-center gap-2 mb-1"><ShieldAlert size={18} className="text-alert" /><h3 className="font-semibold">AG-31 · Aprobación humana requerida</h3></div>
      <p className="text-sm text-mute">{req.message}</p>
      {aprobacion ? (
        <p className={`mt-3 text-sm flex items-center gap-2 ${aprobacion.decision === "APROBADA" ? "text-pass" : "text-anom"}`}>
          {aprobacion.decision === "APROBADA" ? <CheckCircle2 size={16} /> : <XCircle size={16} />}
          {aprobacion.decision} por <b>{aprobacion.aprobador}</b> · {new Date(aprobacion.timestamp).toLocaleString()} · {aprobacion.nota}
        </p>
      ) : (
        <div className="mt-3 grid sm:grid-cols-[1fr_1fr_auto_auto] gap-2">
          <input value={nombre} onChange={(e) => setNombre(e.target.value)} placeholder="Nombre del aprobador" className="bg-s2 border border-line rounded px-2 py-1.5 text-sm" />
          <input value={motivo} onChange={(e) => setMotivo(e.target.value)} placeholder="Motivo" className="bg-s2 border border-line rounded px-2 py-1.5 text-sm" />
          <button disabled={!nombre.trim()} onClick={() => decidir("APROBADA")} className="bg-pass/90 text-[#04120c] font-semibold rounded px-3 py-1.5 text-sm disabled:opacity-40">Aprobar</button>
          <button disabled={!nombre.trim()} onClick={() => decidir("RECHAZADA")} className="bg-anom/80 text-white font-semibold rounded px-3 py-1.5 text-sm disabled:opacity-40">Rechazar</button>
        </div>
      )}
    </div>
  );
}

function descargar(nombre: string, contenido: string, tipo: string) {
  const url = URL.createObjectURL(new Blob([contenido], { type: tipo }));
  const a = document.createElement("a");
  a.href = url;
  a.download = nombre;
  a.click();
  URL.revokeObjectURL(url);
}

export function ExportBar({ doc, aprobacion }: { doc: RunDoc; aprobacion: AprobacionCliente | null }) {
  const csv = useMemo(() => {
    const h = ["sku", "estado_motor", "diagnostico", "causa_raiz", "veredicto_externo", "matriz", "escenario_real"];
    const filas = doc.casos.map((c) => {
      const e = doc.evaluacion_externa.casos.find((x) => x.sku === c.sku);
      return [c.sku, c.estado_caso, c.diagnostico?.escenario_detectado ?? "", c.diagnostico?.causa_raiz_sistema ?? "", e?.veredicto ?? "", e?.matriz ?? "", e?.gt_escenario ?? ""];
    });
    return [h, ...filas].map((r) => r.join(",")).join("\n");
  }, [doc]);
  const id = doc.run_id.slice(0, 8);
  const btn = "flex items-center gap-1.5 text-xs px-3 py-1.5 rounded-md border border-line hover:border-mute";
  return (
    <div className="flex flex-wrap gap-2">
      <button className={btn} onClick={() => descargar(`resultados_v2_${id}.json`, JSON.stringify({ ...doc, aprobaciones_cliente: aprobacion ? [aprobacion] : [] }, null, 2), "application/json")}><Download size={14} />resultados_v2.json</button>
      <button className={btn} onClick={() => descargar(`resumen_comparativo_${id}.csv`, csv, "text/csv")}><Download size={14} />resumen.csv</button>
      <button className={btn} onClick={() => descargar(`expediente_auditoria_${id}.json`, JSON.stringify({ run_id: doc.run_id, auditoria: doc.casos.map((c) => ({ sku: c.sku, registros: c.auditoria })), aprobaciones: aprobacion ? [aprobacion] : [] }, null, 2), "application/json")}><Download size={14} />expediente_auditoria.json</button>
      {doc.grafo.mermaid && <button className={btn} onClick={() => descargar(`grafo_mermaid_${id}.txt`, doc.grafo.mermaid!, "text/plain")}><FileUp size={14} />grafo_mermaid.txt</button>}
    </div>
  );
}

/** Teléfono del MODO PRESENTACIÓN VC: refleja exactamente los mismos eventos que el dashboard. */
export function Phone({ doc, events, scale = 1 }: { doc: RunDoc; events: RunEvent[]; scale?: number }) {
  const narr = events.filter(isNarrative);
  const ultimos = narr.slice(-7);
  const casos = new Set(events.filter((e) => e.event_type === "case_started").map((e) => e.sku)).size;
  const evalFinal = events.find((e) => e.event_type === "evaluation_completed" && !e.sku);
  const v = doc.evaluacion_externa.veredicto_global;
  return (
    <div className="mx-auto" style={{ height: `min(${70 * scale}vh, ${860 * scale}px)`, aspectRatio: "9 / 19.5" }}>
      <div className="h-full w-full rounded-[3rem] bg-[#0b0f19] border-[10px] border-[#1c2436] shadow-[0_30px_80px_-20px_rgba(139,92,246,.45)] relative overflow-hidden flex flex-col">
        <div className="absolute top-2 left-1/2 -translate-x-1/2 w-28 h-6 bg-black rounded-full z-10" />
        <div className="pt-10 px-5 pb-3 border-b border-line">
          <div className="text-[11px] tracking-[.25em] text-mute">KIILONOVA · {BRAND}</div>
          <div className="text-lg font-bold mt-1">Corrida {doc.run_id.slice(0, 8)}</div>
          <div className="flex items-center gap-2 mt-2">
            <div className="h-2 flex-1 bg-s2 rounded-full overflow-hidden"><div className="h-full bg-pass transition-all" style={{ width: `${(casos / Math.max(1, doc.skus.length)) * 100}%` }} /></div>
            <span className="font-mono text-sm">{casos}/{doc.skus.length}</span>
          </div>
          <div className="text-[10px] text-alert mt-1">SIMULACIÓN · REPLAY de eventos reales</div>
        </div>
        <div className="flex-1 overflow-hidden px-4 py-3 flex flex-col justify-end gap-2">
          {ultimos.map((e) => (
            <div key={e.event_id} className="rise bg-s2/80 rounded-2xl px-3 py-2">
              <div className="flex justify-between text-[12px] font-mono"><span className="text-agent font-semibold">{agentLabel(e)}</span><span className="text-mute">{fmtElapsed(e.elapsed_ms)}</span></div>
              <div className="text-[15px] leading-snug mt-0.5">{e.sku && <span className="font-mono text-golden mr-1">{e.sku}</span>}{e.message}</div>
            </div>
          ))}
        </div>
        <div className="px-5 py-4 border-t border-line">
          {evalFinal ? (
            <div className={`text-center font-extrabold text-2xl ${v === "PASS" ? "text-pass" : v === "FAIL" ? "text-anom" : "text-alert"}`}>{v.replace("_", " ")}</div>
          ) : (
            <div className="text-center text-mute text-sm">agentes trabajando…</div>
          )}
        </div>
      </div>
    </div>
  );
}
