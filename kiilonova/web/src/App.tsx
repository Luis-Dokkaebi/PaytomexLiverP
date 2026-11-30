import { useEffect, useState } from "react";
import { FastForward, Maximize2, Pause, Play, RotateCcw, SkipForward, Smartphone, X, ZoomIn, ZoomOut } from "lucide-react";
import type { AprobacionCliente, RunDoc } from "./types";
import { BRAND, useReplay, validarRunDoc } from "./lib/replay";
import { GraphPanel } from "./components/GraphPanel";
import { Terminal } from "./components/Terminal";
import { DatabasesPanel, MetricsPanel, RolesPanel } from "./components/Panels";
import { CaseDetail, CasesTable } from "./components/Cases";
import { ApprovalCard, ArchivoMeta, ExportBar, Launcher, Phone } from "./components/Ops";

type VCMode = "off" | "solo" | "grafo" | "full";

export default function App() {
  const [doc, setDoc] = useState<RunDoc | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [caso, setCaso] = useState<string | null>(null);
  const [vc, setVc] = useState<VCMode>("off");
  const [zoom, setZoom] = useState(1);
  const [aprobacion, setAprobacion] = useState<AprobacionCliente | null>(null);
  const [origen, setOrigen] = useState<"api" | "archivo">("api");
  const r = useReplay(doc);

  async function ejecutar(p: { archivos: ArchivoMeta[]; descripcion: string; skus: number }) {
    setBusy(true);
    setError(null);
    try {
      const res = await fetch("/api/runs", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ skus_por_escenario: p.skus, archivos: p.archivos, descripcion: p.descripcion || null }),
      });
      if (!res.ok) throw new Error(`El motor respondió ${res.status}: ${(await res.text()).slice(0, 200)}`);
      setAprobacion(null);
      setOrigen("api");
      setDoc(validarRunDoc(await res.json()));
    } catch (e) {
      setError(`No se pudo ejecutar el motor. ${(e as Error).message} Puedes cargar un resultados_v2.json para replay.`);
    } finally {
      setBusy(false);
    }
  }

  async function cargar(f: File) {
    try {
      setDoc(validarRunDoc(JSON.parse(await f.text())));
      setOrigen("archivo");
      setAprobacion(null);
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") { setVc("off"); setCaso(null); } };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const estado = !doc ? "EN ESPERA" : r.done ? "CORRIDA CERRADA" : r.playing ? "EN EJECUCIÓN (REPLAY)" : "PAUSADO";

  return (
    <div className="min-h-full flex flex-col">
      <TopBar doc={doc} estado={estado} onVC={() => setVc("grafo")} />
      <div className="bg-alert/10 border-b border-alert/30 text-alert text-[12px] px-4 py-1.5 text-center">
        SIMULACIÓN / DATOS SINTÉTICOS · los nombres LVP_* son alias lógicos de demostración · no representa datos ni sistemas internos de {BRAND === "LIVERPOOL" ? "Liverpool" : BRAND} · FUENTES REALES: NO CONECTADAS
      </div>

      {!doc ? (
        <main className="flex-1">
          <Launcher onRun={ejecutar} onLoadJson={cargar} busy={busy} error={error} />
          <Explicacion />
        </main>
      ) : (
        <main className="flex-1 p-3 md:p-4 space-y-3 md:space-y-4 max-w-[1800px] w-full mx-auto">
          <Controles r={r} origen={origen} onNueva={() => { setDoc(null); setVc("off"); }} onVC={() => setVc("grafo")} />
          {doc.descripcion_incidente && <p className="text-sm text-mute panel px-4 py-2">Incidente: {doc.descripcion_incidente}</p>}
          <div className="grid gap-3 md:gap-4 xl:grid-cols-[minmax(0,1.55fr)_minmax(340px,1fr)]">
            <div className="space-y-3 md:space-y-4 min-w-0">
              <div className="h-[300px] md:h-[380px]"><GraphPanel events={r.visible} registrados={doc.grafo.nodos_registrados} /></div>
              <div className="h-[440px]"><Terminal events={r.visible} /></div>
            </div>
            <div className="space-y-3 md:space-y-4 min-w-0">
              <DatabasesPanel doc={doc} events={r.visible} />
              <MetricsPanel doc={doc} events={r.visible} />
            </div>
          </div>
          <ApprovalCard events={r.visible} aprobacion={aprobacion} setAprobacion={setAprobacion} />
          <CasesTable doc={doc} events={r.visible} onOpen={setCaso} />
          <RolesPanel doc={doc} events={r.visible} done={r.done} />
          <Detalles doc={doc} aprobacion={aprobacion} />
        </main>
      )}

      {doc && vc !== "off" && (
        <div className="fixed inset-0 z-40 bg-bg flex flex-col">
          <div className="flex items-center justify-between px-3 py-2 border-b border-line gap-2 flex-wrap">
            <span className="text-sm font-semibold tracking-wide">MODO PRESENTACIÓN VC <span className="text-alert text-xs ml-2">REPLAY · timestamps originales</span></span>
            <div className="flex items-center gap-1 flex-wrap">
              {(["solo", "grafo", "full"] as const).map((m) => (
                <button key={m} onClick={() => setVc(m)} className={`text-xs px-2.5 py-1.5 rounded ${vc === m ? "bg-agent/25" : "hover:bg-white/5 text-mute"}`}>
                  {{ solo: "Solo teléfono", grafo: "Teléfono + grafo", full: "Pantalla completa" }[m]}
                </button>
              ))}
              <IconBtn onClick={() => r.setPlaying(!r.playing)} label={r.playing ? "Pausar" : "Reanudar"}>{r.playing ? <Pause size={16} /> : <Play size={16} />}</IconBtn>
              <IconBtn onClick={r.stepAgent} label="Paso a paso"><SkipForward size={16} /></IconBtn>
              <IconBtn onClick={() => setZoom((z) => Math.max(0.7, z - 0.1))} label="Alejar"><ZoomOut size={16} /></IconBtn>
              <IconBtn onClick={() => setZoom((z) => Math.min(1.3, z + 0.1))} label="Acercar"><ZoomIn size={16} /></IconBtn>
              <IconBtn onClick={() => document.documentElement.requestFullscreen?.()} label="Fullscreen"><Maximize2 size={16} /></IconBtn>
              <IconBtn onClick={() => setVc("off")} label="Salir"><X size={16} /></IconBtn>
            </div>
          </div>
          {/* Móvil real: feed a ancho completo, sin teléfono dentro del teléfono */}
          <div className="md:hidden flex-1 min-h-0 p-2"><Terminal events={r.visible} big /></div>
          <div className="hidden md:flex flex-1 min-h-0 p-4 gap-4">
            {vc === "solo" && <div className="flex-1 flex items-center justify-center"><Phone doc={doc} events={r.visible} scale={1.25 * zoom} /></div>}
            {vc !== "solo" && (
              <div className="flex-1 grid grid-rows-[1fr_auto] gap-4 min-h-0">
                <div className={`grid gap-4 min-h-0 ${vc === "full" ? "grid-cols-[1fr_auto_1fr]" : "grid-cols-[1.2fr_auto]"}`}>
                  <div className="min-h-0"><GraphPanel events={r.visible} registrados={doc.grafo.nodos_registrados} /></div>
                  <div className="flex items-center"><Phone doc={doc} events={r.visible} scale={zoom} /></div>
                  {vc === "full" && <div className="overflow-y-auto scroll-thin space-y-3 min-h-0"><DatabasesPanel doc={doc} events={r.visible} /><MetricsPanel doc={doc} events={r.visible} /></div>}
                </div>
                {vc === "full" && <div className="h-[22vh] min-h-0"><Terminal events={r.visible} /></div>}
              </div>
            )}
          </div>
        </div>
      )}
      {doc && caso && <CaseDetail doc={doc} sku={caso} onClose={() => setCaso(null)} />}
    </div>
  );
}

function IconBtn({ onClick, label, children }: { onClick: () => void; label: string; children: React.ReactNode }) {
  return <button onClick={onClick} title={label} aria-label={label} className="p-2 rounded hover:bg-white/10 text-ink">{children}</button>;
}

function TopBar({ doc, estado, onVC }: { doc: RunDoc | null; estado: string; onVC: () => void }) {
  return (
    <header className="border-b border-line bg-s1/80 backdrop-blur sticky top-0 z-30">
      <div className="flex items-center gap-x-4 gap-y-1 px-4 py-2.5 flex-wrap text-[12.5px]">
        <span className="font-extrabold tracking-wide text-[15px]">KIILONOVA <span className="text-pass">{BRAND}</span></span>
        <span className="text-mute hidden sm:inline">33 AUTONOMOUS AGENTS</span>
        <span className={`font-mono ${estado.startsWith("EN EJEC") ? "text-agent" : estado.startsWith("CORRIDA") ? "text-pass" : "text-mute"}`}>● {estado}</span>
        <span className="font-mono text-alert">ENTORNO: SANDBOX</span>
        {doc && <span className="font-mono text-mute">run_id <span className="text-ink">{doc.run_id.slice(0, 8)}</span></span>}
        {doc && <span className="font-mono text-mute hidden md:inline">LLM <span className="text-ink">{doc.llm.provider}</span></span>}
        <span className="font-mono text-mute hidden lg:inline">conectores: 0/11 · seguridad L2 máx</span>
        {doc && <button onClick={onVC} className="ml-auto flex items-center gap-1.5 bg-agent/20 hover:bg-agent/30 px-3 py-1.5 rounded-md text-[12.5px]"><Smartphone size={14} />MODO PRESENTACIÓN VC</button>}
      </div>
    </header>
  );
}

function Controles({ r, origen, onNueva, onVC }: { r: ReturnType<typeof useReplay>; origen: string; onNueva: () => void; onVC: () => void }) {
  return (
    <div className="panel px-4 py-2.5 flex items-center gap-3 flex-wrap">
      <button onClick={() => r.setPlaying(!r.playing)} className="flex items-center gap-1.5 text-sm bg-s2 px-3 py-1.5 rounded-md hover:bg-white/10">
        {r.playing ? <><Pause size={15} />Pausar</> : <><Play size={15} />{r.done ? "Fin" : "Reanudar"}</>}
      </button>
      <button onClick={r.stepAgent} className="flex items-center gap-1.5 text-sm bg-s2 px-3 py-1.5 rounded-md hover:bg-white/10"><SkipForward size={15} />Paso</button>
      <button onClick={r.finish} className="flex items-center gap-1.5 text-sm bg-s2 px-3 py-1.5 rounded-md hover:bg-white/10"><FastForward size={15} />Ir al final</button>
      <button onClick={r.restart} className="flex items-center gap-1.5 text-sm bg-s2 px-3 py-1.5 rounded-md hover:bg-white/10"><RotateCcw size={15} />Replay</button>
      <label className="text-xs text-mute flex items-center gap-2">velocidad
        <input type="range" min={10} max={400} step={10} value={410 - r.msPerEvent} onChange={(e) => r.setMsPerEvent(410 - Number(e.target.value))} />
      </label>
      <div className="flex-1 min-w-[120px] h-1.5 bg-s2 rounded-full overflow-hidden"><div className="h-full bg-agent transition-all" style={{ width: `${(r.cursor / Math.max(1, r.total)) * 100}%` }} /></div>
      <span className="font-mono text-xs text-mute">{r.cursor}/{r.total} eventos</span>
      <span className="text-[11px] text-alert">REPLAY {origen === "api" ? "de corrida recién ejecutada" : "desde archivo"} · velocidad de presentación, timestamps originales</span>
      <button onClick={onVC} className="md:hidden text-xs bg-agent/20 px-2 py-1 rounded">VC</button>
      <button onClick={onNueva} className="text-sm text-pass hover:underline">Nueva corrida</button>
    </div>
  );
}

function Detalles({ doc, aprobacion }: { doc: RunDoc; aprobacion: AprobacionCliente | null }) {
  return (
    <div className="grid gap-3 md:gap-4 lg:grid-cols-3">
      <div className="panel p-4 text-sm space-y-1">
        <h3 className="text-sm font-semibold tracking-wide text-mute mb-2">CORRIDA</h3>
        <Kv k="run_id" v={doc.run_id} />
        <Kv k="modo" v={`${doc.execution_mode} · ${doc.seleccion.metodo}`} />
        <Kv k="dataset" v={`${doc.dataset.dataset_version} · seed ${doc.dataset.seed}`} />
        <Kv k="checksum" v={doc.dataset.dataset_checksum.slice(0, 20) + "…"} />
        <Kv k="motor" v={`v${doc.motor.version} · ${doc.motor.framework}`} />
        <Kv k="LLM" v={`${doc.llm.provider} / ${doc.llm.model} · ${doc.llm.llamadas_totales} llamadas`} />
        <Kv k="duración real" v={`${doc.duration_ms.toFixed(0)} ms`} />
        <div className="pt-2"><ExportBar doc={doc} aprobacion={aprobacion} /></div>
      </div>
      <div className="panel p-4 text-sm">
        <h3 className="text-sm font-semibold tracking-wide text-mute mb-2">MATRIZ DE CONECTIVIDAD</h3>
        <ul className="space-y-1">
          {doc.conectividad.map((c) => (
            <li key={c.sistema} className="flex justify-between gap-2"><span>{c.sistema}</span>
              <span className={`font-mono text-[11px] ${c.estado === "CONECTADO" ? "text-pass" : "text-alert"}`}>{c.estado.replace("_", " ")}</span></li>
          ))}
        </ul>
      </div>
      <div className="panel p-4 text-sm">
        <h3 className="text-sm font-semibold tracking-wide text-mute mb-2">LIMITACIONES</h3>
        <ul className="list-disc ml-4 space-y-1 text-mute text-[12.5px]">{doc.advertencias_y_limitaciones.map((l) => <li key={l}>{l}</li>)}</ul>
      </div>
    </div>
  );
}

function Kv({ k, v }: { k: string; v: string }) {
  return <div className="grid grid-cols-[110px_1fr] gap-2"><span className="text-mute">{k}</span><span className="font-mono text-[12px] break-all">{v}</span></div>;
}

function Explicacion() {
  const pasos = [
    ["Observa", "AG-04/AG-07 leen las 6 capas y la auditoría; perfilan diferencias y reconstruyen linaje."],
    ["Diagnostica", "AG-18 separa síntoma de causa raíz y cita evidencia. Sin evidencia: INDETERMINADO."],
    ["Cura", "AG-09 propone el Golden Record; AG-25 parchea el ERP solo en el servidor espejo."],
    ["Integra", "AG-15/AG-16/AG-23 sustituyen reglas, contratos y jobs fuera de allowlist (determinista)."],
    ["Gobierna", "AG-09 activa survivorship MDM_CURATED_WINS_OVER_LEGACY_BATCH: el batch legacy no vuelve a escribir."],
    ["Verifica", "AG-26 prueba T+24h, AG-27 ataca en T+48h, y un evaluador externo compara contra Ground Truth aislado."],
  ];
  return (
    <section className="max-w-6xl mx-auto px-4 pb-16 grid sm:grid-cols-2 lg:grid-cols-3 gap-3">
      {pasos.map(([t, d], i) => (
        <div key={t} className="panel p-4">
          <div className="font-mono text-xs text-agent">0{i + 1}</div>
          <div className="font-bold mt-1">{t}</div>
          <p className="text-sm text-mute mt-1">{d}</p>
        </div>
      ))}
    </section>
  );
}
