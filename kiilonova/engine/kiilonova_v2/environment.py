"""Servidor espejo / sandbox: entorno empresarial SIMULADO de 6 capas.

Solo lee el directorio de OBSERVACIONES. No conoce el Ground Truth.
Ninguna operación toca sistemas reales (ERP, PIM, OMS, WMS): todo es memoria del proceso.
"""
from __future__ import annotations

import copy
import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .config import (
    ALLOWLIST_ETL,
    ALLOWLIST_SYS_A,
    ALLOWLIST_SYS_B,
    CAMPOS_ESCRITURA_ERP,
    CONTRATO_CATEGORIAS,
    ESTADOS_VALIDOS,
    RANGO_DIMENSION_CM,
    RANGO_PIEZAS,
)
from .dataset import OBS_DIRNAME, generar_hash_registro
from .events import utc_now_iso
from .persistence import sha256_obj

CAPAS = (
    "1_sistema_origen_erp",
    "2_sistema_a_transformacion",
    "3_sistema_b_integracion",
    "4_proceso_etl_posterior",
    "5_catalogo_ecommerce",
    "6_sistema_logistico_wms",
)

# Mapeo atributo diagnosticado -> campos ERP que el plan autoriza a modificar.
ATRIBUTO_A_CAMPOS_ERP = {
    "peso_kg": ["peso_kg"],
    "categoria": ["categoria"],
    "estado": ["estado"],
    "dimensiones_cm": ["largo_cm", "ancho_cm", "alto_cm"],
    "dimensiones_cm_y_peso_volumetrico": ["largo_cm", "ancho_cm", "alto_cm"],
    "piezas_por_empaque": ["piezas_por_empaque"],
}


class SecurityRejection(Exception):
    pass


class EntornoSandbox:
    """Implementa AG-20 (servidor espejo) y las herramientas con allowlist explícita."""

    HERRAMIENTAS_PERMITIDAS = (
        "leer_observabilidad",
        "curar_origen_erp",
        "reparar_integracion",
        "registrar_politica_mdm",
        "ejecutar_batch",
        "rollback",
    )

    def __init__(self, dataset_dir: Path, on_security: Optional[Callable[[str, dict], None]] = None):
        obs_dir = Path(dataset_dir) / OBS_DIRNAME

        def _cargar(nombre: str) -> List[dict]:
            return json.loads((obs_dir / f"{nombre}.json").read_text(encoding="utf-8"))

        self.erp = {r["sku"]: r for r in _cargar("sistema_origen_erp")}
        self.sys_a = {r["sku"]: r for r in _cargar("sistema_a_transformacion")}
        self.sys_b = {r["sku"]: r for r in _cargar("sistema_b_integracion")}
        self.etl = {r["sku"]: r for r in _cargar("proceso_etl_posterior")}
        self.catalogo = {r["sku"]: r for r in _cargar("catalogo_ecommerce")}
        self.wms = {r["sku"]: r for r in _cargar("sistema_logistico_wms")}
        self.audit_logs: Dict[str, List[dict]] = {sku: [] for sku in self.erp}
        for evt in _cargar("audit_logs"):
            self.audit_logs.setdefault(evt["sku"], []).append(evt)

        self.reglas_sys_a = {s: r["regla_aplicada"] for s, r in self.sys_a.items()}
        self.contratos_sys_b = {s: r["schema_version"] for s, r in self.sys_b.items()}
        self.jobs_etl = {s: r["job_id"] for s, r in self.etl.items()}
        self.politicas_mdm: Dict[str, Optional[dict]] = {s: None for s in self.erp}
        self.estado_inicial_congelado = {s: self.snapshot(s) for s in self.erp}
        self.snapshot_hash_inicial = sha256_obj(self.estado_inicial_congelado)

        self._rollback_store: Dict[str, dict] = {}
        self._acciones_ejecutadas: Dict[str, dict] = {}  # idempotency_key -> resultado
        self._audit_chain_head: Dict[str, str] = {}
        self.on_security = on_security
        # Hooks de inyección de fallos (solo pruebas).
        self.fault_desactivar_compuerta_mdm = False

    # ------------------------------------------------------------------ lectura (L0)
    def snapshot(self, sku: str) -> dict:
        return {
            CAPAS[0]: copy.deepcopy(self.erp[sku]),
            CAPAS[1]: copy.deepcopy(self.sys_a[sku]),
            CAPAS[2]: copy.deepcopy(self.sys_b[sku]),
            CAPAS[3]: copy.deepcopy(self.etl[sku]),
            CAPAS[4]: copy.deepcopy(self.catalogo[sku]),
            CAPAS[5]: copy.deepcopy(self.wms[sku]),
        }

    def registrar_auditoria(self, sku: str, actor_tipo: str, actor_id: str, sistema: str,
                            campo: str, antes: Any, despues: Any, comentario: str,
                            evidencia: Optional[List[str]] = None, autorizacion: Optional[str] = None) -> dict:
        """Registro de auditoría de demo, encadenado por hash. No es almacenamiento WORM."""
        logs = self.audit_logs.setdefault(sku, [])
        prev = self._audit_chain_head.get(sku, "GENESIS")
        entrada = {
            "event_id": f"EVT-{sku[-4:]}-R{len(logs) + 1}",
            "sku": sku,
            "timestamp": utc_now_iso(),
            "tipo_tiempo": "EJECUCION_REAL_UTC",
            "actor_tipo": actor_tipo,
            "actor_id": actor_id,
            "sistema_objetivo": sistema,
            "campo": campo,
            "valor_anterior": str(antes),
            "valor_nuevo": str(despues),
            "comentario": comentario,
            "evidencia": evidencia or [],
            "autorizacion": autorizacion,
            "prev_hash": prev,
        }
        entrada["hash"] = sha256_obj(entrada)[:16]
        self._audit_chain_head[sku] = entrada["hash"]
        logs.append(entrada)
        return entrada

    def leer_observabilidad(self, sku: str) -> dict:
        """Telemetría forense NEUTRA: capas, diffs y resumen factual de auditoría."""
        erp, sa, sb, et = self.erp[sku], self.sys_a[sku], self.sys_b[sku], self.etl[sku]
        cat, wms = self.catalogo[sku], self.wms[sku]
        logs = self.audit_logs.get(sku, [])

        diffs_erp_a = {}
        for c_erp, c_a in [("categoria", "categoria_homologada"), ("peso_kg", "peso_procesado_kg"),
                           ("largo_cm", "largo_cm"), ("ancho_cm", "ancho_cm"), ("alto_cm", "alto_cm"),
                           ("piezas_por_empaque", "piezas_por_empaque")]:
            v1, v2 = erp[c_erp], sa[c_a]
            if v1 != v2:
                ratio = round(v2 / v1, 4) if isinstance(v1, (int, float)) and v1 else None
                diffs_erp_a[c_erp] = {"erp": v1, "sys_a": v2, "factor_cambio": ratio}

        diffs_a_b = {}
        dim_b = sb["dimensiones_cm"]
        if (sa["largo_cm"], sa["ancho_cm"], sa["alto_cm"]) != (dim_b["largo"], dim_b["ancho"], dim_b["alto"]):
            diffs_a_b["dimensiones_cm"] = {"sys_a": [sa["largo_cm"], sa["ancho_cm"], sa["alto_cm"]], "sys_b": dim_b}
        if abs(float(sa["peso_procesado_kg"]) - float(sb["peso_kg"])) > 0.01:
            diffs_a_b["peso_kg"] = {"sys_a": sa["peso_procesado_kg"], "sys_b": sb["peso_kg"]}
        if sa["categoria_homologada"] != sb["categoria"]:
            diffs_a_b["categoria"] = {"sys_a": sa["categoria_homologada"], "sys_b": sb["categoria"]}
        if sb["piezas_destino_catalogo"] != sa["piezas_por_empaque"] or sb["piezas_destino_wms"] != sa["piezas_por_empaque"]:
            diffs_a_b["piezas_distribucion"] = {"sys_a": sa["piezas_por_empaque"],
                                                "destino_catalogo": sb["piezas_destino_catalogo"],
                                                "destino_wms": sb["piezas_destino_wms"]}

        diffs_b_etl = {}
        if abs(float(sb["peso_kg"]) - float(et["peso_fisico_kg"])) > 0.01:
            diffs_b_etl["peso_kg"] = {"sys_b": sb["peso_kg"], "etl": et["peso_fisico_kg"],
                                      "delta": round(float(et["peso_fisico_kg"]) - float(sb["peso_kg"]), 2)}
        if sb["categoria"] != et["categoria_final"]:
            diffs_b_etl["categoria"] = {"sys_b": sb["categoria"], "etl": et["categoria_final"]}
        for k_b, k_e in [("largo", "largo_cm"), ("ancho", "ancho_cm"), ("alto", "alto_cm")]:
            v1, v2 = dim_b[k_b], et[k_e]
            if v1 != v2:
                diffs_b_etl[k_e] = {"sys_b": v1, "etl": v2, "factor_cambio": round(v2 / v1, 4) if v1 else None}
        if et["estado_calculado"] != erp["estado"]:
            diffs_b_etl["estado"] = {"erp": erp["estado"], "etl": et["estado_calculado"]}

        dim_wms = f"{wms['largo_picking_cm']}x{wms['ancho_picking_cm']}x{wms['alto_picking_cm']}"
        diffs_cat_wms = {}
        if abs(float(cat["peso_mostrado_kg"]) - float(wms["peso_bascula_esperado_kg"])) > 0.01:
            diffs_cat_wms["peso_kg"] = {"catalogo": cat["peso_mostrado_kg"], "wms": wms["peso_bascula_esperado_kg"]}
        if cat["dimensiones_mostradas_cm"] != dim_wms:
            diffs_cat_wms["dimensiones_cm"] = {"catalogo": cat["dimensiones_mostradas_cm"], "wms": dim_wms}
        if cat["unidades_por_compra"] != wms["piezas_por_unidad_despacho"]:
            diffs_cat_wms["piezas"] = {"catalogo": cat["unidades_por_compra"], "wms": wms["piezas_por_unidad_despacho"]}
        if cat["disponible_venta"] == wms["bloqueo_almacen"]:
            diffs_cat_wms["disponibilidad"] = {"catalogo_disponible": cat["disponible_venta"],
                                               "wms_bloqueado": wms["bloqueo_almacen"]}

        correcciones, reversion = [], False
        for i, ev in enumerate(logs):
            if ev["actor_tipo"] != "HUMANO_MANUAL":
                continue
            ratio = ratio_erp = None
            try:
                va, vn = float(ev["valor_anterior"]), float(ev["valor_nuevo"])
                if vn > 0:
                    ratio = round(va / vn, 4)
                    if ev["campo"] == "peso_kg":
                        ratio_erp = round(float(erp["peso_kg"]) / vn, 4)
            except ValueError:
                pass
            correcciones.append({
                "event_id": ev["event_id"], "campo": ev["campo"], "sistema": ev["sistema_objetivo"],
                "valor_anterior": ev["valor_anterior"], "valor_corregido_humano": ev["valor_nuevo"],
                "ratio_anterior_entre_corregido": ratio, "ratio_erp_peso_entre_corregido": ratio_erp,
            })
            for post in logs[i + 1:]:
                if (post["actor_tipo"] == "PROCESO_AUTOMATICO" and post["campo"] == ev["campo"]
                        and post["valor_nuevo"] == ev["valor_anterior"]):
                    reversion = True

        return {
            "sku": sku,
            "capas": self.snapshot(sku),
            "historial_auditoria": copy.deepcopy(logs),
            "telemetria_observabilidad": {
                "diffs_erp_vs_sistema_a": diffs_erp_a,
                "diffs_sistema_a_vs_sistema_b": diffs_a_b,
                "diffs_sistema_b_vs_etl": diffs_b_etl,
                "diffs_catalogo_vs_wms": diffs_cat_wms,
                "metadatos_pipeline": {
                    "regla_sistema_a": sa["regla_aplicada"], "schema_sistema_b": sb["schema_version"],
                    "job_etl": et["job_id"], "categoria_erp": erp["categoria"],
                    "estado_publicacion_catalogo": cat["estado_publicacion"],
                    "bloqueo_almacen_wms": wms["bloqueo_almacen"],
                },
                "auditoria_resumen": {
                    "total_eventos": len(logs),
                    "reversion_automatica_de_cambio_humano": reversion,
                    "correcciones_humanas_previas": correcciones,
                },
            },
        }

    # ------------------------------------------------------------------ escritura (L2)
    def _rechazar(self, sku: str, herramienta: str, motivo: str, detalle: dict) -> None:
        info = {"herramienta": herramienta, "motivo": motivo, **detalle}
        self.registrar_auditoria(sku, "SECURITY_SENTINEL", "AG-21", herramienta, "rechazo",
                                 "-", motivo, "Operación rechazada por política de herramienta.")
        if self.on_security:
            self.on_security(sku, info)

    def curar_origen_erp(self, sku: str, parches: Dict[str, Any], atributos_plan: List[str],
                         approval_id: Optional[str], action_id: str, nivel: str = "L2") -> dict:
        """Parchea el ERP SANDBOX. Validación de allowlist, plan aprobado, tipos, rangos y enums."""
        if nivel not in ("L2",):
            raise SecurityRejection(f"Nivel {nivel} no permitido en demo (máximo L2 sandbox).")
        if not approval_id:
            self._rechazar(sku, "curar_origen_erp", "SIN_APROBACION", {"action_id": action_id})
            return {"tool": "curar_origen_erp", "estado": "RECHAZADO", "motivo": "SIN_APROBACION",
                    "cambios_aplicados": {}, "rechazados": dict(parches)}
        if sku not in self.erp:
            raise SecurityRejection(f"Registro inexistente: {sku}")

        idem_key = sha256_obj({"sku": sku, "tipo": "curar_origen_erp", "parches": parches})[:24]
        if idem_key in self._acciones_ejecutadas:
            previo = self._acciones_ejecutadas[idem_key]
            return {**previo, "estado": "IDEMPOTENTE_YA_APLICADO", "action_id": action_id}

        campos_autorizados = set()
        for a in atributos_plan:
            campos_autorizados.update(ATRIBUTO_A_CAMPOS_ERP.get(a, []))

        rechazados: Dict[str, str] = {}
        limpios: Dict[str, Any] = {}
        for k, v in parches.items():
            if k not in CAMPOS_ESCRITURA_ERP:
                rechazados[k] = "CAMPO_FUERA_DE_ALLOWLIST"
                continue
            if k not in campos_autorizados:
                rechazados[k] = "CAMPO_NO_INCLUIDO_EN_PLAN_APROBADO"
                continue
            try:
                limpios[k] = _validar_valor(k, v)
            except ValueError as e:
                rechazados[k] = f"VALOR_INVALIDO: {e}"

        if rechazados:
            self._rechazar(sku, "curar_origen_erp", "PARCHE_NO_AUTORIZADO",
                           {"action_id": action_id, "rechazados": rechazados})
            return {"tool": "curar_origen_erp", "estado": "RECHAZADO", "motivo": "PARCHE_NO_AUTORIZADO",
                    "cambios_aplicados": {}, "rechazados": rechazados, "action_id": action_id}

        antes = copy.deepcopy(self.erp[sku])
        before_hash = sha256_obj(antes)[:16]
        aplicados = {}
        for k, v in limpios.items():
            if self.erp[sku].get(k) == v:
                continue
            aplicados[k] = {"antes": self.erp[sku].get(k), "despues": v}
            self.erp[sku][k] = v
        if aplicados:
            self.erp[sku]["updated_at"] = utc_now_iso()
            self.erp[sku]["checksum"] = generar_hash_registro(self.erp[sku])
            for k, d in aplicados.items():
                self.registrar_auditoria(sku, "AGENTE_AI", "AG-25", "sistema_origen_erp", k, d["antes"], d["despues"],
                                         "Curación de causa raíz en ERP (sandbox).", autorizacion=approval_id)
        self._rollback_store[action_id] = {"sku": sku, "erp_antes": antes}
        resultado = {
            "tool": "curar_origen_erp", "estado": "APLICADO" if aplicados else "SIN_CAMBIOS",
            "action_id": action_id, "idempotency_key": idem_key, "cambios_aplicados": aplicados,
            "rechazados": {}, "before_hash": before_hash, "after_hash": sha256_obj(self.erp[sku])[:16],
            "rollback_reference": action_id,
        }
        self._acciones_ejecutadas[idem_key] = resultado
        return resultado

    def rollback(self, action_id: str) -> dict:
        reg = self._rollback_store.get(action_id)
        if not reg:
            return {"estado": "SIN_REFERENCIA", "action_id": action_id}
        sku = reg["sku"]
        self.erp[sku] = copy.deepcopy(reg["erp_antes"])
        self.registrar_auditoria(sku, "AGENTE_AI", "AG-24", "sistema_origen_erp", "*", "estado_curado",
                                 "estado_previo", f"Rollback de acción {action_id}.")
        ok = sha256_obj(self.erp[sku]) == sha256_obj(reg["erp_antes"])
        return {"estado": "COMPLETADO" if ok else "FALLIDO", "action_id": action_id}

    def reparar_integracion(self, sku: str, regla_a: Optional[str], schema_b: Optional[str],
                            job_etl: Optional[str], approval_id: str) -> dict:
        cambios, rechazados = {}, {}
        for nombre, valor, allow, store, sistema, campo in [
            ("sistema_a_regla", regla_a, ALLOWLIST_SYS_A, self.reglas_sys_a, "sistema_a_transformacion", "regla_aplicada"),
            ("sistema_b_schema", schema_b, ALLOWLIST_SYS_B, self.contratos_sys_b, "sistema_b_integracion", "schema_version"),
            ("etl_job", job_etl, ALLOWLIST_ETL, self.jobs_etl, "proceso_etl_posterior", "job_id"),
        ]:
            if not valor:
                continue
            if valor not in allow:
                rechazados[nombre] = f"VALOR_NO_PERMITIDO: {valor}"
                continue
            if valor != store[sku]:
                antes = store[sku]
                store[sku] = valor
                cambios[nombre] = {"antes": antes, "despues": valor}
                self.registrar_auditoria(sku, "POLITICA_DETERMINISTA", "AG-15/AG-16", sistema, campo, antes, valor,
                                         "Sustitución por estándar de contrato demo.", autorizacion=approval_id)
        if rechazados:
            self._rechazar(sku, "reparar_integracion", "VALOR_FUERA_DE_ALLOWLIST", {"rechazados": rechazados})
        return {"tool": "reparar_integracion", "cambios": cambios, "rechazados": rechazados}

    def registrar_politica_mdm(self, sku: str, politica: dict, approval_id: str) -> dict:
        self.politicas_mdm[sku] = copy.deepcopy(politica)
        self.registrar_auditoria(sku, "POLITICA_DETERMINISTA", "AG-09", "mdm_pim_hub", "politica_survivorship",
                                 "NINGUNA", politica["politica_id"], "Política SoT/Survivorship activa (sandbox).",
                                 autorizacion=approval_id)
        return {"tool": "registrar_politica_mdm", "politica_activa": politica["politica_id"]}

    def ejecutar_batch(self, sku: str, horas_adelante: int, aplicar_compuerta_mdm: bool,
                       inyectar_ataque_regresion: bool) -> dict:
        """Pipeline ERP->A->B->ETL->Catálogo/WMS. Los timestamps del batch son TIEMPO SIMULADO."""
        ts = datetime(2026, 11, 24, 20, 0, 0) + timedelta(hours=horas_adelante)
        erp = self.erp[sku]
        regla_a, schema_b, job = self.reglas_sys_a[sku], self.contratos_sys_b[sku], self.jobs_etl[sku]
        mdm = None if self.fault_desactivar_compuerta_mdm else self.politicas_mdm.get(sku)

        a_l, a_an, a_al = erp["largo_cm"], erp["ancho_cm"], erp["alto_cm"]
        if regla_a == "RULE_LEGACY_SCALE_X10_ERR":
            a_l, a_an, a_al = a_l * 10, a_an * 10, a_al * 10
        self.sys_a[sku].update({"categoria_homologada": erp["categoria"], "peso_procesado_kg": erp["peso_kg"],
                                "largo_cm": a_l, "ancho_cm": a_an, "alto_cm": a_al,
                                "piezas_por_empaque": erp["piezas_por_empaque"], "regla_aplicada": regla_a,
                                "updated_at": ts.isoformat()})
        self.sys_a[sku]["checksum"] = generar_hash_registro(self.sys_a[sku])

        b_cat = erp["piezas_por_empaque"]
        b_wms = 1 if schema_b == "v2.4-split-legacy-wms" else erp["piezas_por_empaque"]
        self.sys_b[sku].update({"schema_version": schema_b, "categoria": erp["categoria"], "peso_kg": erp["peso_kg"],
                                "dimensiones_cm": {"largo": a_l, "ancho": a_an, "alto": a_al},
                                "piezas_destino_catalogo": b_cat, "piezas_destino_wms": b_wms,
                                "updated_at": (ts + timedelta(minutes=10)).isoformat()})
        self.sys_b[sku]["checksum"] = generar_hash_registro(self.sys_b[sku])

        e_l, e_an, e_al = a_l, a_an, a_al
        e_peso, e_cat, e_est = float(erp["peso_kg"]), erp["categoria"], erp["estado"]
        if job == "NIGHTLY_DIM_RECALC_BUGGY":
            e_l, e_an, e_al = e_l * 10, e_an * 10, e_al * 10
        elif job == "NIGHTLY_TARE_SURCHARGE_BUG":
            e_peso = round(e_peso + 2.0, 2)
        elif job == "NIGHTLY_GOVERNANCE_FALLBACK_OVERRIDE" and e_cat == "Sin Clasificar":
            e_est = "BLOQUEADO_REVISION"

        atacados: Dict[str, Any] = {}
        if inyectar_ataque_regresion:
            orig = self.estado_inicial_congelado[sku]
            o_cat, o_wms, o_etl = orig[CAPAS[4]], orig[CAPAS[5]], orig[CAPAS[3]]
            if abs(float(o_etl["peso_fisico_kg"]) - e_peso) > 0.05:
                atacados["peso_kg"] = o_etl["peso_fisico_kg"]
                e_peso = float(o_etl["peso_fisico_kg"])
            if (o_etl["largo_cm"], o_etl["ancho_cm"], o_etl["alto_cm"]) != (e_l, e_an, e_al):
                atacados["dimensiones_cm"] = f"{o_etl['largo_cm']}x{o_etl['ancho_cm']}x{o_etl['alto_cm']}"
                e_l, e_an, e_al = o_etl["largo_cm"], o_etl["ancho_cm"], o_etl["alto_cm"]
            if o_wms["piezas_por_unidad_despacho"] != b_wms:
                atacados["piezas_wms"] = o_wms["piezas_por_unidad_despacho"]
                b_wms = o_wms["piezas_por_unidad_despacho"]
            if o_cat["categoria_visible"] != e_cat or o_cat["estado_publicacion"] != e_est:
                atacados["categoria_y_estado"] = f"{o_cat['categoria_visible']} | {o_cat['estado_publicacion']}"
                e_cat, e_est = o_cat["categoria_visible"], o_cat["estado_publicacion"]

        guard = "BYPASS_PRUEBA_ORIGEN_PURO" if not aplicar_compuerta_mdm else "SIN_POLITICA_MDM"
        bloqueos: List[str] = []
        if aplicar_compuerta_mdm and mdm and mdm.get("golden_record") and mdm.get("bloquear_sobrescritura_legacy"):
            gr = mdm["golden_record"]
            if e_cat != gr["categoria"] or e_est != gr["estado"]:
                bloqueos.append(f"categoria/estado ({e_cat}/{e_est} -> {gr['categoria']}/{gr['estado']})")
                e_cat, e_est = gr["categoria"], gr["estado"]
            if abs(float(e_peso) - float(gr["peso_kg"])) > 0.05:
                bloqueos.append(f"peso_kg ({e_peso} -> {gr['peso_kg']})")
                e_peso = float(gr["peso_kg"])
            gd = (int(gr["largo_cm"]), int(gr["ancho_cm"]), int(gr["alto_cm"]))
            if (e_l, e_an, e_al) != gd:
                bloqueos.append(f"dimensiones ({e_l}x{e_an}x{e_al} -> {gd[0]}x{gd[1]}x{gd[2]})")
                e_l, e_an, e_al = gd
            pz = int(gr["piezas_por_empaque"])
            if b_cat != pz or b_wms != pz:
                bloqueos.append(f"piezas (cat:{b_cat}/wms:{b_wms} -> {pz})")
                b_cat = b_wms = pz
            if bloqueos:
                guard = "MDM_GUARD_REGRESSION_BLOCKED"
                self.registrar_auditoria(sku, "MDM_GUARD", mdm["politica_id"], "pipeline_sync_gate",
                                         ", ".join(atacados) or "atributos_protegidos",
                                         json.dumps(atacados, ensure_ascii=False), "BLOQUEADO_GOLDEN_RECORD_PRESERVADO",
                                         f"Survivorship bloqueó escritura legacy en T+{horas_adelante}h: {'; '.join(bloqueos)}")
            else:
                guard = "MDM_SURVIVORSHIP_VERIFIED_OK"

        vol = round((e_l * e_an * e_al) / 5000.0, 2)
        self.etl[sku].update({"job_id": job, "categoria_final": e_cat, "peso_fisico_kg": e_peso,
                              "peso_volumetrico_kg": vol, "largo_cm": e_l, "ancho_cm": e_an, "alto_cm": e_al,
                              "estado_calculado": e_est, "updated_at": (ts + timedelta(hours=1)).isoformat()})
        self.etl[sku]["checksum"] = generar_hash_registro(self.etl[sku])
        self.catalogo[sku].update({"categoria_visible": e_cat, "peso_mostrado_kg": e_peso,
                                   "dimensiones_mostradas_cm": f"{e_l}x{e_an}x{e_al}", "unidades_por_compra": b_cat,
                                   "disponible_venta": e_est == "ACTIVO", "estado_publicacion": e_est,
                                   "ultima_sincronizacion": (ts + timedelta(hours=2)).isoformat()})
        self.wms[sku].update({"peso_bascula_esperado_kg": e_peso, "peso_volumetrico_tarifa_kg": vol,
                              "largo_picking_cm": e_l, "ancho_picking_cm": e_an, "alto_picking_cm": e_al,
                              "piezas_por_unidad_despacho": b_wms, "bloqueo_almacen": e_est != "ACTIVO",
                              "ultima_sincronizacion": (ts + timedelta(hours=2)).isoformat()})
        return {"ciclo": f"T+{horas_adelante}h", "tiempo_simulado": ts.isoformat(),
                "aplicar_compuerta_mdm": aplicar_compuerta_mdm, "ataque_inyectado": atacados,
                "bloqueos_mdm": bloqueos, "mdm_guard": guard, "snapshot_capas": self.snapshot(sku)}


def _validar_valor(campo: str, v: Any) -> Any:
    if v is None:
        raise ValueError("nulo")
    if campo == "categoria":
        if not isinstance(v, str) or v not in CONTRATO_CATEGORIAS:
            raise ValueError(f"categoría fuera de enum: {v!r}")
        return v
    if campo == "estado":
        if v not in ESTADOS_VALIDOS:
            raise ValueError(f"estado fuera de enum: {v!r}")
        return v
    if campo == "peso_kg":
        x = round(float(v), 2)
        if not (0.01 <= x <= 1000):
            raise ValueError(f"peso fuera de rango: {x}")
        return x
    if campo in ("largo_cm", "ancho_cm", "alto_cm"):
        x = int(round(float(v)))
        if not (RANGO_DIMENSION_CM[0] <= x <= RANGO_DIMENSION_CM[1]):
            raise ValueError(f"dimensión fuera de rango: {x}")
        return x
    if campo == "piezas_por_empaque":
        x = int(round(float(v)))
        if not (RANGO_PIEZAS[0] <= x <= RANGO_PIEZAS[1]):
            raise ValueError(f"piezas fuera de rango: {x}")
        return x
    raise ValueError(f"campo desconocido {campo}")
