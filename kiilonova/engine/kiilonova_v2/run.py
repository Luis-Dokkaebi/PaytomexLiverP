"""Orquestador de corrida (AG-01): selección, ejecución por caso, persistencia incremental,
congelamiento de resultados y evaluación externa posterior."""
from __future__ import annotations

import logging
import os
import random
import time
import traceback
import uuid
from pathlib import Path
from typing import Callable, Dict, List, Optional

from .config import (
    CONTRATOS_VERSION,
    DATASET_SCHEMA_VERSION,
    ENGINE_VERSION,
    EVENT_SCHEMA_VERSION,
    NIVEL_MAXIMO_DEMO,
    RUN_SCHEMA_VERSION,
    EngineConfig,
)
from .dataset import ESCENARIOS, asegurar_dataset, rutas
from .environment import EntornoSandbox
from .evaluator import evaluar_corrida
from .events import Event, EventRecorder, utc_now_iso
from .graph import NODOS, Ctx, construir_grafo, nodos_registrados
from .llm import BaseLLM, LLMTechnicalError, OfflineForensicLLM, ProviderLLM, groq_transport
from .persistence import atomic_write_json, iter_case_files, load_json, read_jsonl, sha256_obj
from .roles import NOMBRES, ROLES, estado_roles

log = logging.getLogger("kiilonova")

LIMITACIONES = [
    "SIMULACIÓN / DATOS SINTÉTICOS: no representa datos ni sistemas internos de Liverpool.",
    "Los nombres LVP_* son alias lógicos de demostración.",
    "Todas las escrituras ocurren en un sandbox en memoria; no hay conexión a ERP, PIM, OMS, WMS ni bases reales.",
    "El aislamiento del Ground Truth es lógico (módulos/rutas), no criptográfico ni de sistema operativo.",
    "En modo offline el diagnóstico lo produce un LLM simulado determinista (reglas forenses); sus métricas no miden un LLM real.",
    "El registro de auditoría está encadenado por hash, pero es un archivo editable: no es almacenamiento WORM.",
    "La aprobación humana L3 se solicita pero no existe despliegue productivo en esta demo.",
    "OCR, PLN, SQL forense, conectores reales y el escenario lavadora/motocicleta: NO IMPLEMENTADOS.",
]


def crear_llm(cfg: EngineConfig) -> BaseLLM:
    if cfg.llm_provider == "offline":
        return OfflineForensicLLM()
    if cfg.llm_provider == "groq":
        key = os.environ.get("GROQ_API_KEY")
        if not key:
            raise SystemExit("GROQ_API_KEY no definido. Usa --llm offline o exporta la variable.")
        return ProviderLLM(groq_transport(key, cfg.model_id), cfg, provider="groq")
    raise SystemExit(f"Proveedor LLM desconocido: {cfg.llm_provider}")


def seleccionar_skus(cfg: EngineConfig) -> dict:
    """Muestreo estratificado reproducible. Lado del EXPERIMENTADOR: lee etiquetas de escenario
    del Ground Truth solo para estratificar; al motor solo llega la lista de SKU."""
    gt = load_json(rutas(cfg.dataset_dir)["gt_file"])["records"]
    if cfg.mode == "full":
        skus = sorted(gt)
        return {"metodo": "COMPLETO", "skus": skus, "distribucion": _dist(gt, skus)}
    rng = random.Random(cfg.sample_seed)
    por_esc: Dict[str, List[str]] = {e: [] for e in ESCENARIOS}
    for sku, g in sorted(gt.items()):
        por_esc[g["escenario"]].append(sku)
    skus: List[str] = []
    for esc in ESCENARIOS:
        skus += sorted(rng.sample(por_esc[esc], min(cfg.skus_por_escenario, len(por_esc[esc]))))
    rng.shuffle(skus)  # el orden de proceso no revela el estrato
    return {"metodo": f"ESTRATIFICADO_ALEATORIO_{cfg.skus_por_escenario}_POR_ESCENARIO",
            "sample_seed": cfg.sample_seed, "skus": skus, "distribucion": _dist(gt, skus)}


def _dist(gt: dict, skus: List[str]) -> Dict[str, int]:
    d: Dict[str, int] = {}
    for s in skus:
        d[gt[s]["escenario"]] = d.get(gt[s]["escenario"], 0) + 1
    return d


def ejecutar_corrida(
    cfg: EngineConfig,
    llm: Optional[BaseLLM] = None,
    skus: Optional[List[str]] = None,
    on_event: Optional[Callable[[dict], None]] = None,
    archivos_cliente: Optional[List[dict]] = None,
    resume_run_id: Optional[str] = None,
    antes_de_caso: Optional[Callable[[str, EntornoSandbox], None]] = None,
    escribir_reporte: bool = True,
) -> dict:
    manifest = asegurar_dataset(cfg.dataset_dir, cfg.seed)
    ds_checksum = manifest["dataset_checksum"]
    fingerprint = cfg.fingerprint_critico(ds_checksum)
    llm = llm or crear_llm(cfg)

    run_id = resume_run_id or str(uuid.uuid4())
    run_dir = Path(cfg.output_dir) / run_id
    casos_dir = run_dir / "cases"
    ckpt_path = run_dir / "checkpoint.json"
    completados: Dict[str, dict] = {}
    start_seq = 0
    created_at = utc_now_iso()
    if resume_run_id:
        if not ckpt_path.exists():
            raise SystemExit(f"No existe checkpoint para run {run_id}")
        ckpt = load_json(ckpt_path)
        if ckpt["fingerprint"] != fingerprint:
            raise SystemExit("Reanudación incompatible: cambió dataset, código, configuración crítica o modelo. "
                             "Crea un nuevo run_id.")
        created_at = ckpt["created_at"]
        for p in iter_case_files(casos_dir):
            c = load_json(p)
            if c.get("estado_persistencia") == "FINAL":
                completados[c["sku"]] = c
        previos = read_jsonl(run_dir / "events.jsonl")
        start_seq = previos[-1]["sequence"] if previos else 0
        skus = ckpt["skus"]
        seleccion = ckpt["seleccion"]
    else:
        seleccion = {"metodo": "LISTA_EXPLICITA", "skus": skus} if skus else seleccionar_skus(cfg)
        skus = seleccion["skus"]

    rec = EventRecorder(run_id, run_dir / "events.jsonl", on_event, start_sequence=start_seq)
    t_run = time.perf_counter()
    started_at = utc_now_iso()

    def persist_ckpt(estado: str) -> None:
        atomic_write_json(ckpt_path, {"run_id": run_id, "fingerprint": fingerprint, "created_at": created_at,
                                      "skus": skus, "seleccion": seleccion, "estado": estado,
                                      "completados": sorted(completados), "actualizado": utc_now_iso()})

    if resume_run_id:
        rec.emit("run_created", f"Corrida reanudada: {len(completados)}/{len(skus)} casos ya persistidos se omiten.",
                 agent_id="AG-01", agent_name=NOMBRES["AG-01"], status="info",
                 metadata={"reanudacion": True, "omitidos": sorted(completados)})
    else:
        rec.emit("run_created", f"Corrida creada · modo {cfg.mode} · {len(skus)} casos · SIMULACIÓN / DATOS SINTÉTICOS.",
                 agent_id="AG-01", agent_name=NOMBRES["AG-01"], status="info",
                 metadata={"engine_version": ENGINE_VERSION, "dataset_checksum": ds_checksum, "fingerprint": fingerprint})
    persist_ckpt("EN_CURSO")

    for f in archivos_cliente or []:
        rec.emit("file_received", f"Archivo registrado: {f.get('nombre')} ({f.get('tamano', '?')} bytes) "
                 f"sha256 {str(f.get('sha256', ''))[:12]}…", agent_id="AG-01", agent_name=NOMBRES["AG-01"],
                 status="info", evidence_refs=[f"file:{f.get('sha256', '')}"], metadata=f)
        rec.emit("agent_skipped", "Extracción OCR/PLN NO IMPLEMENTADA: el archivo queda en expediente sin parsear.",
                 agent_id="AG-02", agent_name=NOMBRES["AG-02"], status="skipped")

    rec.emit("agent_completed", f"6 fuentes inventariadas desde manifiesto ({manifest['dataset_id']}, "
             f"{manifest['dataset_version']}). Checksum {ds_checksum[:12]}…", agent_id="AG-05",
             agent_name=NOMBRES["AG-05"], status="ok", metadata={"colecciones": manifest["colecciones"]})

    env = EntornoSandbox(cfg.dataset_dir)
    rec.emit("agent_completed", f"Servidor espejo listo: snapshot aislado de {len(env.erp)} registros "
             f"(hash {env.snapshot_hash_inicial[:12]}…). Producción no se toca.", agent_id="AG-20",
             agent_name=NOMBRES["AG-20"], status="ok")
    app = construir_grafo(Ctx(cfg, llm, env, rec))
    nodos = nodos_registrados(app)
    try:
        mermaid = app.get_graph().draw_mermaid()
    except Exception:  # pragma: no cover
        mermaid = None
    implementados = [r[0] for r in ROLES if r[2] == "IMPLEMENTADO"]
    rec.emit("plan_created", f"Plan: grafo de {len(nodos)} nodos registrados; {len(implementados)} de 33 roles "
             f"implementados; nivel máximo {NIVEL_MAXIMO_DEMO} (sandbox).", agent_id="AG-01",
             agent_name=NOMBRES["AG-01"], status="info",
             metadata={"nodos": nodos, "roles_implementados": implementados, "criterios_exito": [
                 "detección correcta", "causa raíz correcta", "atributos críticos = referencia independiente",
                 "corrección en origen", "persistencia T+24h", "anti-regresión T+48h", "evidencia trazable"]})

    def on_security(sku: str, info: dict) -> None:
        rec.emit("security_rejected", f"Herramienta {info['herramienta']} rechazó operación: {info['motivo']}",
                 sku=sku, agent_id="AG-21", agent_name=NOMBRES["AG-21"], status="failed", metadata=info)

    env.on_security = on_security

    for i, sku in enumerate(skus, 1):
        if sku in completados:
            continue
        case_id = str(uuid.uuid4())
        rec.emit("case_started", f"Caso {i}/{len(skus)} · {sku}", case_id=case_id, sku=sku, agent_id="AG-01",
                 agent_name=NOMBRES["AG-01"], status="running")
        t_case = time.perf_counter()
        calls_antes = llm.calls_total
        try:
            if antes_de_caso:
                antes_de_caso(sku, env)
            final = app.invoke({"case_id": case_id, "sku": sku, "estado_caso": "CREATED", "ultimo_nodo": "START",
                                "historial_estados": [], "hipotesis_descartadas": [], "firmas_accion": [],
                                "acciones": [], "traza_agentes": []},
                               config={"configurable": {"thread_id": f"{run_id}:{sku}"}, "recursion_limit": 60})
            caso = _caso_desde_estado(final, env, case_id, sku)
            ok = final.get("estado_caso") == "COMPLETED"
            rec.emit("case_completed" if ok else "case_failed",
                     f"{sku}: estado {final.get('estado_caso')}" + (f" ({final.get('motivo_terminal')})"
                                                                   if final.get("motivo_terminal") else ""),
                     case_id=case_id, sku=sku, agent_id="AG-01", agent_name=NOMBRES["AG-01"],
                     status="ok" if ok else "failed")
        except Exception as e:  # captura a nivel caso: se registra, no se oculta, no se marca completado
            tipo = "LLM_TECNICO" if isinstance(e, LLMTechnicalError) else type(e).__name__
            caso = {"case_id": case_id, "sku": sku, "estado_caso": "ERROR_TECNICO",
                    "error": {"tipo": tipo, "mensaje": str(e)[:500],
                              "stack": _stack_sanitizado(e)}}
            rec.emit("case_failed", f"{sku}: error {tipo}: {str(e)[:160]}", case_id=case_id, sku=sku,
                     agent_id="AG-01", agent_name=NOMBRES["AG-01"], status="failed", metadata=caso["error"])
        llamadas = [t.get("meta") for t in caso.get("traza_agentes", []) if isinstance(t.get("meta"), dict)]
        caso["metricas_ejecucion"] = {
            "duracion_ms": round((time.perf_counter() - t_case) * 1000, 3),
            "llamadas_llm": llm.calls_total - calls_antes,
            "prompt_tokens": _sum_or_none([m.get("prompt_tokens") for m in llamadas]),
            "completion_tokens": _sum_or_none([m.get("completion_tokens") for m in llamadas]),
            "latencia_llm_ms": round(sum(m.get("latency_ms", 0) for m in llamadas), 3),
        }
        caso["estado_persistencia"] = "FINAL"
        atomic_write_json(casos_dir / f"{sku}.json", caso)
        completados[sku] = caso
        rec.sync()
        persist_ckpt("EN_CURSO")

    casos = [completados[s] for s in skus if s in completados]
    congelado_hash = sha256_obj([{k: c.get(k) for k in ("sku", "diagnostico", "golden_record", "snapshot_t24",
                                                        "snapshot_t48", "estado_caso")} for c in casos])
    rec.emit("validation_started", f"Resultados congelados (hash {congelado_hash[:12]}…). Inicia evaluador externo "
             "con Ground Truth aislado.", agent_id=None, agent_name="EVALUADOR EXTERNO", status="running")
    evaluacion = evaluar_corrida(casos, cfg.dataset_dir, ds_checksum)
    for ev in evaluacion["casos"]:
        rec.emit("evaluation_completed", f"{ev['sku']}: {ev['veredicto']}" + (
            f" · matriz {ev['matriz']}" if ev.get("matriz") else ""), sku=ev["sku"], case_id=ev["case_id"],
            agent_name="EVALUADOR EXTERNO", status="ok" if ev["veredicto"] == "PASS" else
            ("warning" if ev["veredicto"] == "NO_VERIFICABLE" else "failed"))
    met = evaluacion["metricas"]
    mc = met["matriz_confusion"]
    rec.emit("evaluation_completed", f"Evaluación externa: {evaluacion['veredicto_global']} · corrección integral "
             f"{met['tasa_correccion_integral']['numerador']}/{met['tasa_correccion_integral']['denominador']} · "
             f"TP {mc['TP']} FP {mc['FP']} TN {mc['TN']} FN {mc['FN']}", agent_name="EVALUADOR EXTERNO",
             status="ok" if evaluacion["veredicto_global"] == "PASS" else "warning")

    cambios = sum(1 for c in casos for a in c.get("acciones", []) if (a.get("detalle") or {}).get("cambios_aplicados")
                  or a.get("result") == "APLICADO")
    rec.emit("agent_completed", f"Auditoría: {sum(len(c.get('auditoria', [])) for c in casos)} registros encadenados "
             "por hash en el expediente (demo, no WORM).", agent_id="AG-32", agent_name=NOMBRES["AG-32"], status="ok")
    rec.emit("approval_required", f"Promoción a producción (L3) requiere aprobación humana: {cambios} cambio(s) "
             "validados solo en sandbox. No existe despliegue productivo en esta demo.", agent_id="AG-31",
             agent_name=NOMBRES["AG-31"], status="pending", metadata={"cambios_sandbox": cambios, "nivel_requerido": "L3"})
    finished_at = utc_now_iso()
    duracion = round((time.perf_counter() - t_run) * 1000, 3)
    rec.emit("run_completed", f"Corrida cerrada en {duracion:.0f} ms de ejecución real. Veredicto externo: "
             f"{evaluacion['veredicto_global']}.", agent_id="AG-01", agent_name=NOMBRES["AG-01"],
             status="ok" if evaluacion["veredicto_global"] == "PASS" else "warning")
    rec.close()

    eventos = read_jsonl(run_dir / "events.jsonl")
    for e in eventos:
        Event.model_validate(e)
    resumen = {
        "casos": len(casos),
        "completed": sum(1 for c in casos if c.get("estado_caso") == "COMPLETED"),
        "fallidos": sum(1 for c in casos if c.get("estado_caso") in ("FAILED", "ESCALATED", "NEEDS_HUMAN_APPROVAL")),
        "errores_tecnicos": sum(1 for c in casos if c.get("estado_caso") == "ERROR_TECNICO"),
        "pendientes": len(skus) - len(casos),
        "no_verificables": sum(1 for e in evaluacion["casos"] if e["veredicto"] == "NO_VERIFICABLE"),
        "pass_externo": sum(1 for e in evaluacion["casos"] if e["veredicto"] == "PASS"),
    }
    doc = {
        "schema_version": RUN_SCHEMA_VERSION,
        "event_schema_version": EVENT_SCHEMA_VERSION,
        "run_id": run_id,
        "created_at": created_at,
        "started_at": started_at,
        "finished_at": finished_at,
        "duration_ms": duracion,
        "execution_mode": cfg.mode,
        "naturaleza": "SIMULACIÓN / DATOS SINTÉTICOS",
        "entorno": "SANDBOX",
        "motor": {"version": ENGINE_VERSION, "framework": "LangGraph StateGraph + Pydantic",
                  "contratos": CONTRATOS_VERSION, "fingerprint": fingerprint},
        "llm": {"provider": llm.provider, "model": llm.model, "llamadas_totales": llm.calls_total,
                "nota": "LLM simulado determinista (reglas forenses), sin red." if llm.provider.startswith("offline")
                else "Proveedor real."},
        "dataset": {"dataset_id": manifest["dataset_id"], "dataset_version": DATASET_SCHEMA_VERSION,
                    "seed": cfg.seed, "dataset_checksum": ds_checksum, "total_registros": manifest["total_skus"]},
        "seleccion": {k: v for k, v in seleccion.items() if k != "distribucion"} | {
            "distribucion_por_escenario": seleccion.get("distribucion")},
        "config": cfg.to_public_dict(),
        "grafo": {"nodos_registrados": nodos, "nodos_esperados": list(NODOS), "mermaid": mermaid},
        "roles": estado_roles(eventos),
        "skus": skus,
        "resultados_congelados_hash": congelado_hash,
        "resumen": resumen,
        "casos": casos,
        "evaluacion_externa": evaluacion,
        "eventos": eventos,
        "aprobaciones": [e for e in eventos if e["event_type"].startswith("approval_")],
        "rollbacks": [e for e in eventos if e["event_type"].startswith("rollback_")],
        "advertencias_y_limitaciones": LIMITACIONES,
        "conectividad": [
            {"sistema": s, "estado": "NO_CONECTADO", "evidencia": "sin integración ni prueba reproducible"}
            for s in ("SAP/ERP", "PIM", "CommerceTools", "OMS", "WMS", "Azure OCR", "AWS Textract",
                      "Redis", "Vault", "PostgreSQL", "Supabase")
        ] + [{"sistema": "Groq LLM", "estado": "CONECTADO" if llm.provider == "groq" else "NO_EJECUTADO",
              "evidencia": "corrida con proveedor real" if llm.provider == "groq" else "modo offline"}],
    }
    _validar_documento(doc)
    atomic_write_json(run_dir / "resultados_v2.json", doc)
    persist_ckpt("FINALIZADA")
    if escribir_reporte:
        from .reporting import generar_html
        generar_html(doc, run_dir / "reporte_validacion_v2.html")
    return doc


def _caso_desde_estado(final: dict, env: EntornoSandbox, case_id: str, sku: str) -> dict:
    claves = ("estado_caso", "motivo_terminal", "diagnostico", "golden_record", "evidencia_golden",
              "reparacion_integracion", "politica_mdm", "verificacion", "acciones", "historial_estados",
              "hipotesis_descartadas", "snapshot_antes", "snapshot_t24", "snapshot_t48",
              "ciclos_verificacion", "ciclos_diagnostico", "ciclos_remediacion")
    caso = {"case_id": case_id, "sku": sku, **{k: final.get(k) for k in claves}}
    caso["traza_agentes"] = [{k: t.get(k) for k in ("nodo", "agente", "intento", "meta")} for t in final.get("traza_agentes", [])]
    caso["auditoria"] = env.audit_logs.get(sku, [])
    return caso


def _sum_or_none(vals: List[Optional[int]]) -> Optional[int]:
    v = [x for x in vals if x is not None]
    return sum(v) if v else None


def _stack_sanitizado(e: Exception) -> List[str]:
    lineas = traceback.format_exception(type(e), e, e.__traceback__)[-6:]
    home = str(Path.home())
    return [ln.replace(home, "~").strip()[:300] for ln in lineas]


def _validar_documento(doc: dict) -> None:
    obligatorias = ("run_id", "created_at", "started_at", "finished_at", "duration_ms", "execution_mode", "dataset",
                    "llm", "grafo", "roles", "casos", "eventos", "evaluacion_externa", "advertencias_y_limitaciones")
    faltan = [k for k in obligatorias if k not in doc]
    if faltan:
        raise ValueError(f"Documento de corrida inválido, faltan: {faltan}")
    seqs = [e["sequence"] for e in doc["eventos"]]
    if seqs != sorted(seqs) or len(set(seqs)) != len(seqs):
        raise ValueError("Eventos fuera de orden o con sequence duplicado")
    if doc["grafo"]["nodos_registrados"] != doc["grafo"]["nodos_esperados"]:
        raise ValueError("El grafo reportado no coincide con los nodos registrados")
