"""Grafo LangGraph V2: 7 nodos registrados (5 agentes numerados + 2 de soporte) con máquina de
estados explícita, control de ciclos e idempotencia. El estado NO contiene Ground Truth.
"""
from __future__ import annotations

import operator
import time
from dataclasses import dataclass
from typing import Annotated, Any, Dict, List, Optional, TypedDict

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

from .config import NIVEL_MAXIMO_DEMO, EngineConfig
from .environment import ATRIBUTO_A_CAMPOS_ERP, EntornoSandbox
from .events import EventRecorder
from .llm import BaseLLM, LLMTechnicalError
from .persistence import sha256_obj
from .policies import (
    errores_de_integracion,
    invariantes_negocio,
    plan_integracion,
    politica_gobierno,
    verificar_6_capas,
)
from .prompts import PROMPT_CURACION, PROMPT_DIAGNOSTICO
from .roles import NOMBRES
from .schemas import CuracionOutput, DiagnosticoOutput

NODOS = (
    "nodo_observabilidad",
    "agente_1_diagnostico",
    "nodo_bypass_sano",
    "agente_2_curacion",
    "agente_3_integracion",
    "agente_4_gobierno_mdm",
    "agente_5_verificador",
)
ESTADOS_TERMINALES = ("COMPLETED", "FAILED", "ESCALATED", "NO_VERIFICABLE", "NEEDS_HUMAN_APPROVAL")


class MDMGraphState(TypedDict, total=False):
    case_id: str
    sku: str
    estado_caso: str
    ultimo_nodo: str
    snapshot_antes: dict
    dossier_inicial: dict
    diagnostico: dict
    golden_record: dict
    evidencia_golden: dict
    plan_remediacion: dict
    reparacion_integracion: dict
    politica_mdm: dict
    verificacion: dict
    feedback_verificador: Optional[dict]
    falla_tipo: Optional[str]
    ciclos_verificacion: int
    ciclos_diagnostico: int
    ciclos_remediacion: int
    snapshot_t24: dict
    snapshot_t48: dict
    motivo_terminal: Optional[str]
    historial_estados: Annotated[List[dict], operator.add]
    hipotesis_descartadas: Annotated[List[dict], operator.add]
    firmas_accion: Annotated[List[str], operator.add]
    acciones: Annotated[List[dict], operator.add]
    traza_agentes: Annotated[List[dict], operator.add]


@dataclass
class Ctx:
    cfg: EngineConfig
    llm: BaseLLM
    env: EntornoSandbox
    rec: EventRecorder


def construir_grafo(ctx: Ctx):
    cfg, llm, env, rec = ctx.cfg, ctx.llm, ctx.env, ctx.rec

    def emit(state: dict, tipo: str, msg: str, agent: Optional[str] = None, node: Optional[str] = None, **kw):
        return rec.emit(tipo, msg, case_id=state.get("case_id"), sku=state.get("sku"), agent_id=agent,
                        agent_name=NOMBRES.get(agent) if agent else None, node_id=node, **kw)

    def entrar(state: dict, nodo: str) -> None:
        emit(state, "edge_activated", f"{state.get('ultimo_nodo', 'START')} → {nodo}", node=nodo,
             metadata={"from": state.get("ultimo_nodo", "START"), "to": nodo})

    def transicion(state: dict, nuevo: str, motivo: str = "") -> dict:
        previo = state.get("estado_caso", "CREATED")
        emit(state, "state_changed", f"{previo} → {nuevo}{(': ' + motivo) if motivo else ''}",
             metadata={"from": previo, "to": nuevo, "motivo": motivo})
        return {"estado_caso": nuevo, "historial_estados": [{"from": previo, "to": nuevo, "motivo": motivo}]}

    def llamar_llm(state, agent, node, prompt, payload, schema, intento):
        try:
            return llm.run(agent, state["sku"], prompt, payload, schema)
        except LLMTechnicalError as e:
            emit(state, "agent_failed", f"Fallo técnico del LLM: {e}", agent, node, status="failed",
                 attempt=intento, metadata={"tipo": "TECNICO", "error": str(e)})
            raise

    # ------------------------------------------------------------------ nodos
    def nodo_observabilidad(state: MDMGraphState) -> dict:
        n = "nodo_observabilidad"
        entrar(state, n)
        t0 = time.perf_counter()
        emit(state, "agent_started", "Leyendo 6 capas y auditoría del SKU (L0 lectura).", "AG-07", n, status="running")
        dossier = env.leer_observabilidad(state["sku"])
        tel = dossier["telemetria_observabilidad"]
        n_diffs = {k: len(tel[k]) for k in ("diffs_erp_vs_sistema_a", "diffs_sistema_a_vs_sistema_b",
                                             "diffs_sistema_b_vs_etl", "diffs_catalogo_vs_wms")}
        total = sum(n_diffs.values())
        lat = round((time.perf_counter() - t0) * 1000, 3)
        emit(state, "agent_completed", f"Perfilado: {total} diferencias entre capas "
             f"(ERP→A {n_diffs['diffs_erp_vs_sistema_a']}, A→B {n_diffs['diffs_sistema_a_vs_sistema_b']}, "
             f"B→ETL {n_diffs['diffs_sistema_b_vs_etl']}, Catálogo↔WMS {n_diffs['diffs_catalogo_vs_wms']}).",
             "AG-04", n, status="warning" if total else "ok", metadata={"diffs": n_diffs, "latency_ms": lat},
             output_refs=[f"dossier:{state['sku']}"])
        aud = tel["auditoria_resumen"]
        emit(state, "agent_completed", f"Linaje ERP→Sistema A→Sistema B→ETL→Catálogo/WMS reconstruido. "
             f"{aud['total_eventos']} eventos de auditoría; reversión automática de corrección humana: "
             f"{'SÍ' if aud['reversion_automatica_de_cambio_humano'] else 'no'}.", "AG-07", n,
             status="warning" if aud["reversion_automatica_de_cambio_humano"] else "ok",
             evidence_refs=[c["event_id"] for c in aud["correcciones_humanas_previas"]])
        upd = {
            "snapshot_antes": dossier["capas"], "dossier_inicial": dossier, "ultimo_nodo": n,
            "ciclos_verificacion": 0, "ciclos_diagnostico": 0, "ciclos_remediacion": 0,
            "feedback_verificador": None,
        }
        upd.update(transicion(state, "OBSERVED"))
        return upd

    def nodo_agente_1_diagnostico(state: MDMGraphState) -> dict:
        n = "agente_1_diagnostico"
        entrar(state, n)
        intento = state.get("ciclos_diagnostico", 0) + 1
        fb = state.get("feedback_verificador")
        emit(state, "agent_started", "Diagnóstico de causa raíz" + (" con feedback del verificador." if fb else "."),
             "AG-18", n, status="running", attempt=intento)
        payload: Dict[str, Any] = {"dossier_observabilidad": state["dossier_inicial"]}
        if fb:
            payload["feedback_verificador"] = fb
            payload["hipotesis_descartadas"] = state.get("hipotesis_descartadas", [])
        out, meta = llamar_llm(state, "AG-18", n, PROMPT_DIAGNOSTICO, payload, DiagnosticoOutput, intento)
        raices = ", ".join(out["sistemas_raiz_afectados"]) or "ninguno"
        msg = (f"{'ANÓMALO' if out['tiene_anomalia'] else 'SANO'} · escenario {out['escenario_detectado']} · "
               f"causa raíz {out['causa_raiz_sistema']} · sistemas: {raices} · "
               f"atributos: {', '.join(out['atributos_afectados']) or '—'} · confianza {out['confianza']:.2f}")
        emit(state, "agent_completed", msg, "AG-18", n, status="warning" if out["tiene_anomalia"] else "ok",
             attempt=intento, evidence_refs=out.get("evidencias_citadas", []),
             metadata={"diagnostico": out, "llm": meta})
        upd: Dict[str, Any] = {
            "diagnostico": out, "ciclos_diagnostico": intento, "ultimo_nodo": n,
            "traza_agentes": [{"nodo": n, "agente": "AG-18", "intento": intento, "output": out, "meta": meta}],
        }
        previo = state.get("diagnostico")
        if previo and previo != out:
            upd["hipotesis_descartadas"] = [{"hipotesis": previo, "motivo": fb}]
        if out["escenario_detectado"] == "INDETERMINADO":
            upd.update(transicion(state, "NEEDS_HUMAN_APPROVAL", "evidencia insuficiente para diagnóstico"))
            upd["motivo_terminal"] = "DIAGNOSTICO_INDETERMINADO"
        else:
            upd.update(transicion(state, "DIAGNOSED"))
        return upd

    def nodo_bypass_sano(state: MDMGraphState) -> dict:
        n = "nodo_bypass_sano"
        entrar(state, n)
        erp = state["snapshot_antes"]["1_sistema_origen_erp"]
        gr = {k: erp[k] for k in ("categoria", "peso_kg", "largo_cm", "ancho_cm", "alto_cm", "piezas_por_empaque", "estado")}
        for a in ("AG-09", "AG-24", "AG-25", "AG-15", "AG-16"):
            emit(state, "agent_skipped", "Bypass por diagnóstico SANO: cero mutaciones.", a, n, status="skipped")
        upd = {"golden_record": gr, "evidencia_golden": {k: f"erp.{k}" for k in gr},
               "reparacion_integracion": {"requiere_cambio": False}, "politica_mdm": {}, "ultimo_nodo": n,
               "traza_agentes": [{"nodo": n, "agente": "bypass", "output": {"mutaciones": 0}}]}
        upd.update(transicion(state, "PREVALIDATED", "bypass sano"))
        return upd

    def nodo_agente_2_curacion(state: MDMGraphState) -> dict:
        n = "agente_2_curacion"
        entrar(state, n)
        sku = state["sku"]
        intento = state.get("ciclos_remediacion", 0) + 1
        fb = state.get("feedback_verificador")
        emit(state, "agent_started", "Construyendo Golden Record propuesto con procedencia.", "AG-09", n,
             status="running", attempt=intento)
        payload: Dict[str, Any] = {"diagnostico": state["diagnostico"], "dossier_observabilidad": state["dossier_inicial"]}
        if fb:
            payload["feedback_verificador"] = fb
            payload["estado_actual_capas"] = env.snapshot(sku)
        out, meta = llamar_llm(state, "AG-09", n, PROMPT_CURACION, payload, CuracionOutput, intento)
        gr = out["golden_record"]
        ev = out.get("evidencia_por_atributo", {})
        emit(state, "agent_completed",
             f"Golden Record PROPUESTO: {gr['categoria']} · {gr['peso_kg']} kg · "
             f"{gr['largo_cm']}x{gr['ancho_cm']}x{gr['alto_cm']} cm · {gr['piezas_por_empaque']} pzas · {gr['estado']}. "
             "Pendiente de verificación independiente.", "AG-09", n, status="ok", attempt=intento,
             evidence_refs=sorted(set(ev.values())), metadata={"golden_record": gr, "evidencia": ev, "llm": meta})
        if "categoria" in out["parches_erp"]:
            emit(state, "agent_completed", f"Categoría '{gr['categoria']}' respaldada por {ev.get('categoria', 'sin evidencia')}.",
                 "AG-10", n, status="ok", evidence_refs=[ev.get("categoria", "")])

        upd: Dict[str, Any] = {"golden_record": gr, "evidencia_golden": ev, "ciclos_remediacion": intento,
                               "ultimo_nodo": n,
                               "traza_agentes": [{"nodo": n, "agente": "AG-09", "intento": intento, "output": out, "meta": meta}]}
        upd.update(transicion(state, "PLAN_PROPOSED"))

        # --- Plan (AG-24) con detección de ciclos e idempotencia
        atributos_plan = [a for a in state["diagnostico"].get("atributos_afectados", []) if a in ATRIBUTO_A_CAMPOS_ERP]
        parametros_hash = sha256_obj({"gr": gr, "parches": out["parches_erp"]})[:16]
        evidencia_hash = sha256_obj(fb)[:16] if fb else "sin-feedback"
        firma = f"{parametros_hash}:{evidencia_hash}"
        action_id = f"ACT-{sku}-{intento}"
        plan = {"action_id": action_id, "case_id": state["case_id"], "action_type": "curar_origen_erp",
                "target_system": "sistema_origen_erp", "target_record": sku,
                "attributes_changed": sorted(out["parches_erp"]), "atributos_autorizados": atributos_plan,
                "before_hash": sha256_obj(env.erp[sku])[:16],
                "proposed_after_hash": sha256_obj({**env.erp[sku], **out["parches_erp"]})[:16],
                "parameters_hash": parametros_hash, "evidence_refs": sorted(set(ev.values())),
                "attempt_number": intento, "strategy_version": "curacion-v2", "nivel": NIVEL_MAXIMO_DEMO}
        if firma in state.get("firmas_accion", []):
            emit(state, "validation_failed", "Acción idéntica ya intentada sin evidencia nueva: se detiene y escala.",
                 "AG-24", n, status="failed", metadata={"firma": firma})
            upd.update(transicion(state, "ESCALATED", "ciclo detectado: misma acción y misma evidencia"))
            upd["motivo_terminal"] = "CICLO_ACCION_REPETIDA"
            upd["acciones"] = [{**plan, "result": "NO_EJECUTADA_CICLO", "rollback_reference": None}]
            return upd
        upd["firmas_accion"] = [firma]
        emit(state, "agent_completed", f"Plan {action_id}: modificar {plan['attributes_changed'] or 'ningún campo'} en ERP "
             f"(sandbox {NIVEL_MAXIMO_DEMO}); rollback disponible.", "AG-24", n, status="ok", metadata={"plan": plan})

        ok_inv, fallos_inv = invariantes_negocio(gr)
        emit(state, "validation_started", "Prevalidación del Golden Record contra contrato de datos.", "AG-17", n)
        if not ok_inv:
            emit(state, "validation_failed", f"Prevalidación fallida: {'; '.join(fallos_inv)}", "AG-17", n, status="failed")
            upd.update(transicion(state, "ESCALATED", "Golden Record viola contrato de datos"))
            upd["motivo_terminal"] = "PREVALIDACION_FALLIDA"
            upd["acciones"] = [{**plan, "result": "RECHAZADA_PREVALIDACION", "rollback_reference": None}]
            return upd
        emit(state, "validation_passed", "Golden Record cumple contrato de datos.", "AG-17", n, status="ok")
        upd.update(transicion({**state, **upd}, "PREVALIDATED"))

        resultado = {"estado": "SIN_CAMBIOS", "cambios_aplicados": {}}
        if out["requiere_parche_erp"] and out["parches_erp"]:
            approval_id = f"AUTO-L2-SANDBOX-{action_id}"
            emit(state, "approval_granted", "Aprobación automática por política L2: solo sandbox, sin efecto productivo.",
                 None, n, status="ok", metadata={"approval_id": approval_id, "aprobador": "POLITICA_L2_SANDBOX"})
            resultado = env.curar_origen_erp(sku, out["parches_erp"], atributos_plan, approval_id, action_id)
            plan["approval_id"] = approval_id
            if resultado["estado"] == "RECHAZADO":
                upd.update(transicion({**state, **upd}, "ESCALATED", "parche rechazado por política de herramienta"))
                upd["motivo_terminal"] = "PARCHE_RECHAZADO_SEGURIDAD"
                upd["acciones"] = [{**plan, "result": "RECHAZADO", "detalle": resultado, "rollback_reference": None}]
                return upd
            cambios = ", ".join(f"{k}: {v['antes']}→{v['despues']}" for k, v in resultado["cambios_aplicados"].items())
            emit(state, "agent_completed", f"Parche aplicado en servidor espejo: {cambios or 'sin cambios (idempotente)'}. "
                 "Producción intacta.", "AG-25", n, status="ok", metadata={"resultado": resultado})
        else:
            emit(state, "agent_completed", "ERP no es causa raíz: sin parche en origen.", "AG-25", n, status="ok")
        upd["acciones"] = [{**plan, "result": resultado["estado"], "detalle": resultado,
                            "rollback_reference": resultado.get("rollback_reference")}]
        upd.update(transicion({**state, **upd}, "APPLIED_IN_SANDBOX"))
        return upd

    def nodo_agente_3_integracion(state: MDMGraphState) -> dict:
        n = "agente_3_integracion"
        entrar(state, n)
        sku = state["sku"]
        plan = plan_integracion(env.reglas_sys_a[sku], env.contratos_sys_b[sku], env.jobs_etl[sku])
        emit(state, "agent_started", f"Validando reglas/contratos/jobs contra allowlist {plan['contratos_version']} "
             "(política determinista, sin LLM).", "AG-23", n, status="running")
        res = env.reparar_integracion(sku, plan["nueva_regla_sys_a"], plan["nuevo_schema_sys_b"], plan["nuevo_job_etl"],
                                      approval_id=f"AUTO-L2-SANDBOX-INT-{sku}")
        c = res["cambios"]
        if "sistema_a_regla" in c or "etl_job" in c:
            partes = [f"{k}: {v['antes']}→{v['despues']}" for k, v in c.items() if k in ("sistema_a_regla", "etl_job")]
            emit(state, "agent_completed", "Transformación corregida: " + "; ".join(partes), "AG-15", n, status="ok")
        if "sistema_b_schema" in c:
            v = c["sistema_b_schema"]
            emit(state, "agent_completed", f"Contrato Sistema B homologado: {v['antes']}→{v['despues']} (Catálogo y WMS "
                 "reciben el mismo payload).", "AG-16", n, status="ok")
        emit(state, "agent_completed", f"{len(c)} componente(s) sustituido(s) por estándar; "
             f"{len(res['rechazados'])} rechazado(s).", "AG-23", n, status="ok" if not res["rechazados"] else "warning")
        return {"reparacion_integracion": {**plan, **res}, "ultimo_nodo": n,
                "acciones": [{"action_id": f"INT-{sku}", "case_id": state["case_id"], "action_type": "reparar_integracion",
                              "target_system": "sistema_a/sistema_b/etl", "target_record": sku,
                              "attributes_changed": sorted(c), "parameters_hash": sha256_obj(plan)[:16],
                              "result": "APLICADO" if c else "SIN_CAMBIOS", "strategy_version": "integracion-determinista-v2",
                              "rollback_reference": None}],
                "traza_agentes": [{"nodo": n, "agente": "determinista", "output": res}]}

    def nodo_agente_4_gobierno_mdm(state: MDMGraphState) -> dict:
        n = "agente_4_gobierno_mdm"
        entrar(state, n)
        pol = politica_gobierno(state["sku"], state["golden_record"])
        env.registrar_politica_mdm(state["sku"], pol, approval_id=f"AUTO-L2-SANDBOX-MDM-{state['sku']}")
        emit(state, "agent_completed", f"Política {pol['politica_id']} activa: Source of Truth = MDM_GOLDEN_RECORD por "
             f"atributo; survivorship {pol['regla_survivorship']}; bloqueo legacy = activo (determinista).",
             "AG-09", n, status="ok", metadata={"politica": {k: v for k, v in pol.items() if k != 'golden_record'}})
        return {"politica_mdm": pol, "ultimo_nodo": n,
                "traza_agentes": [{"nodo": n, "agente": "determinista", "output": pol}]}

    def nodo_agente_5_verificador(state: MDMGraphState) -> dict:
        n = "agente_5_verificador"
        entrar(state, n)
        sku = state["sku"]
        gr = state["golden_record"]
        ciclo = state.get("ciclos_verificacion", 0) + 1
        es_anomalo = bool(state["diagnostico"].get("tiene_anomalia"))
        t0 = time.perf_counter()

        emit(state, "agent_started", "Batch simulado T+24h SIN compuerta MDM: prueba que origen e integraciones "
             "quedaron curados.", "AG-26", n, status="running", attempt=ciclo)
        t24 = env.ejecutar_batch(sku, 24, False, False)
        ok24, e24 = verificar_6_capas(t24["snapshot_capas"], gr)
        emit(state, "validation_passed" if ok24 else "validation_failed",
             f"T+24h: 6 capas {'coinciden' if ok24 else 'NO coinciden'} con el Golden Record propuesto"
             + ("" if ok24 else f" ({len(e24)} discrepancias)"), "AG-26", n,
             status="ok" if ok24 else "failed", attempt=ciclo, metadata={"errores": e24})

        emit(state, "agent_started", "Batch simulado T+48h " + ("CON inyección de sobrescritura legacy." if es_anomalo
             else "sin ataque (registro sano)."), "AG-27" if es_anomalo else "AG-26", n, status="running", attempt=ciclo)
        t48 = env.ejecutar_batch(sku, 48, es_anomalo, es_anomalo)
        ok48, e48 = verificar_6_capas(t48["snapshot_capas"], gr)
        bloqueado = None
        if es_anomalo:
            bloqueado = bool(t48["ataque_inyectado"]) and t48["mdm_guard"] == "MDM_GUARD_REGRESSION_BLOCKED"
            emit(state, "validation_passed" if bloqueado else "validation_failed",
                 f"T+48h: ataque legacy sobre {list(t48['ataque_inyectado']) or 'ningún campo'} · MDM Guard: "
                 f"{t48['mdm_guard']}", "AG-27", n, status="ok" if bloqueado else "failed", attempt=ciclo,
                 metadata={"ataque": t48["ataque_inyectado"], "bloqueos": t48["bloqueos_mdm"]})

        ok_inv, f_inv = invariantes_negocio(gr)
        emit(state, "validation_passed" if ok_inv else "validation_failed",
             "Invariantes de negocio " + ("OK" if ok_inv else "FALLIDAS: " + "; ".join(f_inv)), "AG-17", n,
             status="ok" if ok_inv else "failed")

        erp0 = state["snapshot_antes"]["1_sistema_origen_erp"]
        ev = state.get("evidencia_golden", {})
        sin_evid = [k for k, v in gr.items() if erp0.get(k) != v and not ev.get(k)]
        evid_ok = not sin_evid

        c24, c48 = t24["snapshot_capas"], t48["snapshot_capas"]
        estable = (c24["5_catalogo_ecommerce"] == {**c48["5_catalogo_ecommerce"],
                                                  "ultima_sincronizacion": c24["5_catalogo_ecommerce"]["ultima_sincronizacion"]}
                   and c24["6_sistema_logistico_wms"] == {**c48["6_sistema_logistico_wms"],
                                                         "ultima_sincronizacion": c24["6_sistema_logistico_wms"]["ultima_sincronizacion"]})
        ok = ok24 and ok48 and ok_inv and evid_ok and estable and (bloqueado if es_anomalo else True)

        falla = None
        if not ok:
            if not es_anomalo or not ok_inv:
                falla = "DIAGNOSTICO"
            elif errores_de_integracion(e24):
                falla = "INTEGRACION"
            else:
                falla = "REMEDIACION"
        verif = {"ciclo": ciclo, "t24_ok": ok24, "t24_errores": e24, "t48_ok": ok48, "t48_errores": e48,
                 "t48_ataque": t48["ataque_inyectado"], "t48_mdm_guard": t48["mdm_guard"],
                 "t48_bloqueos": t48["bloqueos_mdm"], "ataque_bloqueado": bloqueado, "invariantes_ok": ok_inv,
                 "invariantes_fallos": f_inv, "evidencia_ok": evid_ok, "atributos_sin_evidencia": sin_evid,
                 "estabilidad_24_48": estable, "veredicto_interno": "PASS" if ok else "FAIL", "falla_tipo": falla,
                 "latency_ms": round((time.perf_counter() - t0) * 1000, 3),
                 "nota": "Veredicto interno = consistencia + invariantes. NO es prueba de verdad; decide el evaluador externo."}
        emit(state, "agent_completed", f"Veredicto interno ciclo {ciclo}: {'PASS' if ok else 'FAIL'}"
             + (f" ({falla})" if falla else "") + ". El evaluador externo decide contra Ground Truth.",
             "AG-33", n, status="ok" if ok else "failed", attempt=ciclo, metadata={"verificacion": verif})

        upd: Dict[str, Any] = {"verificacion": verif, "ciclos_verificacion": ciclo, "falla_tipo": falla,
                               "snapshot_t24": c24, "snapshot_t48": c48, "ultimo_nodo": n,
                               "feedback_verificador": None if ok else {"ciclo": ciclo, "falla_tipo": falla,
                                                                         "errores_t24": e24[:12], "errores_t48": e48[:12],
                                                                         "invariantes": f_inv},
                               "traza_agentes": [{"nodo": n, "agente": "AG-33", "intento": ciclo, "output": verif}]}
        upd.update(transicion(state, "INDEPENDENTLY_VERIFIED" if (ok24 and ok_inv) else "VERIFICATION_FAILED"))
        if ok:
            upd.update(transicion({**state, **upd}, "ANTI_REGRESSION_TESTED"))
            upd.update(transicion({**state, **upd}, "COMPLETED"))
        elif ciclo >= cfg.max_ciclos_verificacion:
            upd.update(transicion({**state, **upd}, "FAILED", "presupuesto de ciclos agotado"))
            upd["motivo_terminal"] = "CICLOS_AGOTADOS"
        elif falla == "INTEGRACION":
            upd.update(transicion({**state, **upd}, "ESCALATED", "regla determinista no corrigió integración"))
            upd["motivo_terminal"] = "INTEGRACION_NO_CORREGIDA"
        elif falla == "DIAGNOSTICO":
            upd.update(transicion({**state, **upd}, "NEEDS_REDIAGNOSIS"))
        return upd

    # ------------------------------------------------------------------ rutas
    def ruta_diag(state: MDMGraphState) -> str:
        if state.get("estado_caso") in ESTADOS_TERMINALES:
            return "terminar"
        return "remediar" if state["diagnostico"]["tiene_anomalia"] else "sano_bypass"

    def ruta_curacion(state: MDMGraphState) -> str:
        return "terminar" if state.get("estado_caso") in ESTADOS_TERMINALES else "continuar"

    def ruta_verif(state: MDMGraphState) -> str:
        if state.get("estado_caso") in ESTADOS_TERMINALES:
            return "terminar"
        return "reintentar_diagnostico" if state.get("falla_tipo") == "DIAGNOSTICO" else "reintentar_remediacion"

    b = StateGraph(MDMGraphState)
    b.add_node("nodo_observabilidad", nodo_observabilidad)
    b.add_node("agente_1_diagnostico", nodo_agente_1_diagnostico)
    b.add_node("nodo_bypass_sano", nodo_bypass_sano)
    b.add_node("agente_2_curacion", nodo_agente_2_curacion)
    b.add_node("agente_3_integracion", nodo_agente_3_integracion)
    b.add_node("agente_4_gobierno_mdm", nodo_agente_4_gobierno_mdm)
    b.add_node("agente_5_verificador", nodo_agente_5_verificador)
    b.add_edge(START, "nodo_observabilidad")
    b.add_edge("nodo_observabilidad", "agente_1_diagnostico")
    b.add_conditional_edges("agente_1_diagnostico", ruta_diag,
                            {"sano_bypass": "nodo_bypass_sano", "remediar": "agente_2_curacion", "terminar": END})
    b.add_edge("nodo_bypass_sano", "agente_5_verificador")
    b.add_conditional_edges("agente_2_curacion", ruta_curacion, {"continuar": "agente_3_integracion", "terminar": END})
    b.add_edge("agente_3_integracion", "agente_4_gobierno_mdm")
    b.add_edge("agente_4_gobierno_mdm", "agente_5_verificador")
    b.add_conditional_edges("agente_5_verificador", ruta_verif,
                            {"reintentar_diagnostico": "agente_1_diagnostico",
                             "reintentar_remediacion": "agente_2_curacion", "terminar": END})
    return b.compile(checkpointer=MemorySaver())


def nodos_registrados(app) -> List[str]:
    return [n for n in app.get_graph().nodes if n not in ("__start__", "__end__")]
