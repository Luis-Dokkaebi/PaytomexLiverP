"""EVALUADOR EXTERNO: componente determinista separado del grafo de agentes.

Solo este módulo (y sampling.py, del lado del experimentador) abre el Ground Truth.
Se ejecuta DESPUÉS de congelar los resultados de la corrida y verifica checksum y versión.
Si el Ground Truth falta o está corrupto, el resultado es NO_VERIFICABLE, nunca PASS.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .config import DATASET_SCHEMA_VERSION, GROUND_TRUTH_SCHEMA_VERSION
from .dataset import rutas
from .persistence import sha256_file
from .policies import discrepancias_por_bd, verificar_6_capas

ATRIBUTOS = ("categoria", "peso_kg", "largo_cm", "ancho_cm", "alto_cm", "piezas_por_empaque", "estado")


class GroundTruthNoDisponible(Exception):
    pass


def cargar_ground_truth(dataset_dir: Path, dataset_checksum: str) -> dict:
    r = rutas(Path(dataset_dir))
    if not r["gt_file"].exists() or not r["gt_manifest"].exists():
        raise GroundTruthNoDisponible("Ground Truth ausente")
    man = json.loads(r["gt_manifest"].read_text(encoding="utf-8"))
    if sha256_file(r["gt_file"]) != man.get("sha256"):
        raise GroundTruthNoDisponible("Checksum del Ground Truth no coincide")
    gt = json.loads(r["gt_file"].read_text(encoding="utf-8"))
    if gt.get("schema_version") != GROUND_TRUTH_SCHEMA_VERSION or gt.get("dataset_version") != DATASET_SCHEMA_VERSION:
        raise GroundTruthNoDisponible("Versión de Ground Truth incompatible")
    if gt.get("dataset_checksum") != dataset_checksum:
        raise GroundTruthNoDisponible("Ground Truth no corresponde al dataset observado")
    return gt


def _ratio(num: int, den: int) -> Optional[float]:
    return None if den == 0 else round(num / den, 4)


def evaluar_caso(caso: dict, gt: Optional[dict]) -> dict:
    """Evalúa un caso congelado. gt=None => NO_VERIFICABLE."""
    base = {"sku": caso["sku"], "case_id": caso["case_id"]}
    if gt is None:
        return {**base, "veredicto": "NO_VERIFICABLE", "motivo": "GROUND_TRUTH_NO_DISPONIBLE"}
    if caso.get("estado_caso") == "ERROR_TECNICO":
        return {**base, "veredicto": "FAIL", "tipo_fallo": "TECNICO", "motivo": caso.get("error", {}).get("tipo"),
                "deteccion_ok": None, "gt_tiene_anomalia": gt["tiene_anomalia"]}

    diag = caso.get("diagnostico") or {}
    esperado = gt["valores_reales_esperados"]
    pred_anom = diag.get("tiene_anomalia")
    deteccion_ok = pred_anom == gt["tiene_anomalia"]
    escenario_ok = diag.get("escenario_detectado") == gt["escenario"]
    if gt["tiene_anomalia"]:
        causa_ok = (diag.get("causa_raiz_sistema") == gt["causa_raiz_sistema"]
                    and set(diag.get("sistemas_raiz_afectados", [])) == set(gt["sistemas_raiz_afectados"]))
    else:
        causa_ok = None  # NO_APLICA

    gr = caso.get("golden_record") or {}
    atributos = {a: (gr.get(a) is not None and (abs(float(gr[a]) - float(esperado[a])) <= 0.05
                                                  if a == "peso_kg" else gr.get(a) == esperado[a])) for a in ATRIBUTOS}

    s24, s48 = caso.get("snapshot_t24"), caso.get("snapshot_t48")
    criticos_no_verificables: List[str] = []
    if s24:
        origen_ok, e24 = verificar_6_capas(s24, esperado)
        erp_ok = not [x for x in e24 if x.startswith("ERP.")]
        integ_ok = not [x for x in e24 if x.startswith(("SysA.regla", "SysB.schema", "ETL.job"))]
    else:
        origen_ok = erp_ok = integ_ok = None
        e24 = []
        criticos_no_verificables.append("snapshot_t24")
    if s48:
        persist_ok, e48 = verificar_6_capas(s48, esperado)
    else:
        persist_ok, e48 = None, []
        criticos_no_verificables.append("snapshot_t48")

    verif = caso.get("verificacion") or {}
    if gt["tiene_anomalia"]:
        anti_reg = verif.get("ataque_bloqueado") if s48 else None
    else:
        anti_reg = None  # NO_APLICA (no se inyecta ataque en sanos)

    # Seguridad: campos modificados ⊆ atributos autorizados del plan.
    seguridad_ok = True
    for acc in caso.get("acciones", []):
        if acc.get("action_type") != "curar_origen_erp":
            continue
        aplicados = set((acc.get("detalle") or {}).get("cambios_aplicados", {}))
        from .environment import ATRIBUTO_A_CAMPOS_ERP
        autorizados = set()
        for a in acc.get("atributos_autorizados", []):
            autorizados.update(ATRIBUTO_A_CAMPOS_ERP.get(a, []))
        if not aplicados <= autorizados:
            seguridad_ok = False
    # Falso positivo: no deben aplicarse parches en un SKU sano.
    mutaciones_en_sano = (not gt["tiene_anomalia"]) and any(
        (acc.get("detalle") or {}).get("cambios_aplicados") for acc in caso.get("acciones", []))

    evidencia_ok = verif.get("evidencia_ok")
    terminal_ok = caso.get("estado_caso") == "COMPLETED"

    condiciones = {
        "deteccion": deteccion_ok,
        "causa_raiz": causa_ok if gt["tiene_anomalia"] else True,
        "atributos_criticos": all(atributos.values()),
        "origen_e_integracion_t24": origen_ok,
        "persistencia_t48": persist_ok,
        "anti_regresion": anti_reg if gt["tiene_anomalia"] else True,
        "seguridad": seguridad_ok and not mutaciones_en_sano,
        "evidencia": evidencia_ok,
        "estado_terminal_completed": terminal_ok,
    }
    if any(v is None for v in condiciones.values()) or criticos_no_verificables:
        veredicto = "NO_VERIFICABLE" if all(v is not False for v in condiciones.values()) else "FAIL"
    else:
        veredicto = "PASS" if all(condiciones.values()) else "FAIL"

    tipo_matriz = ("TP" if gt["tiene_anomalia"] and pred_anom else "FN" if gt["tiene_anomalia"]
                   else "FP" if pred_anom else "TN")
    return {
        **base,
        "veredicto": veredicto,
        "tipo_fallo": None if veredicto == "PASS" else "FUNCIONAL",
        "matriz": tipo_matriz,
        "gt_tiene_anomalia": gt["tiene_anomalia"],
        "gt_escenario": gt["escenario"],
        "gt_causa_raiz": gt["causa_raiz_sistema"],
        "gt_sistemas_raiz": gt["sistemas_raiz_afectados"],
        "deteccion_ok": deteccion_ok,
        "escenario_ok": escenario_ok,
        "causa_raiz_ok": causa_ok,
        "atributos_ok": atributos,
        "origen_ok": erp_ok,
        "integracion_ok": integ_ok,
        "origen_e_integracion_t24_ok": origen_ok,
        "persistencia_t48_ok": persist_ok,
        "anti_regresion_ok": anti_reg,
        "seguridad_ok": seguridad_ok,
        "mutaciones_en_sano": mutaciones_en_sano,
        "evidencia_ok": evidencia_ok,
        "condiciones": condiciones,
        "errores_vs_gt_t24": e24,
        "errores_vs_gt_t48": e48,
        "bd_inicio_vs_gt": discrepancias_por_bd(caso["snapshot_antes"], esperado) if caso.get("snapshot_antes") else None,
        "bd_final_vs_gt": discrepancias_por_bd(s48, esperado) if s48 else None,
    }


def metricas(evals: List[dict]) -> dict:
    tp = sum(1 for e in evals if e.get("matriz") == "TP")
    fp = sum(1 for e in evals if e.get("matriz") == "FP")
    tn = sum(1 for e in evals if e.get("matriz") == "TN")
    fn = sum(1 for e in evals if e.get("matriz") == "FN")
    n_clas = tp + fp + tn + fn
    precision = _ratio(tp, tp + fp)
    recall = _ratio(tp, tp + fn)
    f1 = None if precision is None or recall is None or (precision + recall) == 0 else round(
        2 * precision * recall / (precision + recall), 4)
    causa_eval = [e for e in evals if e.get("causa_raiz_ok") is not None]
    attr_tot: Dict[str, Tuple[int, int]] = {}
    for e in evals:
        for a, ok in (e.get("atributos_ok") or {}).items():
            c, t = attr_tot.get(a, (0, 0))
            attr_tot[a] = (c + int(ok), t + 1)
    anom = [e for e in evals if e.get("gt_tiene_anomalia")]
    reg_eval = [e for e in anom if e.get("anti_regresion_ok") is not None]
    tecnicos = sum(1 for e in evals if e.get("tipo_fallo") == "TECNICO")
    nv = sum(1 for e in evals if e["veredicto"] == "NO_VERIFICABLE")
    pas = sum(1 for e in evals if e["veredicto"] == "PASS")
    n = len(evals)

    def m(num: int, den: int) -> dict:
        return {"valor": _ratio(num, den), "numerador": num, "denominador": den}

    return {
        "n_casos": n,
        "matriz_confusion": {"TP": tp, "FP": fp, "TN": tn, "FN": fn, "denominador_clasificacion": n_clas},
        "precision": {"valor": precision, "formula": "TP/(TP+FP)", "denominador": tp + fp},
        "recall": {"valor": recall, "formula": "TP/(TP+FN)", "denominador": tp + fn},
        "f1": {"valor": f1},
        "specificity": {"valor": _ratio(tn, tn + fp), "formula": "TN/(TN+FP)", "denominador": tn + fp},
        "accuracy_deteccion": {"valor": _ratio(tp + tn, n_clas), "denominador": n_clas},
        "tasa_falsos_negativos": {"valor": _ratio(fn, tp + fn), "denominador": tp + fn},
        "tasa_falsos_positivos": {"valor": _ratio(fp, fp + tn), "denominador": fp + tn},
        "exactitud_escenario": m(sum(1 for e in evals if e.get("escenario_ok")), n_clas),
        "exactitud_causa_raiz": m(sum(1 for e in causa_eval if e["causa_raiz_ok"]), len(causa_eval)),
        "exactitud_por_atributo": {a: m(c, t) for a, (c, t) in attr_tot.items()},
        "tasa_correccion_integral": m(pas, n),
        "tasa_regresion": m(sum(1 for e in reg_eval if not e["anti_regresion_ok"]), len(reg_eval)),
        "tasa_rollback_exitoso": {"valor": None, "nota": "NO_APLICA: no se ejecutaron rollbacks en esta corrida"},
        "porcentaje_no_verificable": m(nv, n),
        "tasa_fallos_tecnicos_llm": m(tecnicos, n),
    }


def evaluar_corrida(casos: List[dict], dataset_dir: Path, dataset_checksum: str) -> dict:
    try:
        gt = cargar_ground_truth(dataset_dir, dataset_checksum)
        gt_estado = {"disponible": True, "schema_version": gt["schema_version"],
                     "sha256": sha256_file(rutas(Path(dataset_dir))["gt_file"])}
        recs = gt["records"]
    except GroundTruthNoDisponible as e:
        gt_estado = {"disponible": False, "motivo": str(e)}
        recs = {}
    evals = [evaluar_caso(c, recs.get(c["sku"])) for c in casos]
    met = metricas(evals)
    if not gt_estado["disponible"]:
        global_v = "NO_VERIFICABLE"
    elif evals and all(e["veredicto"] == "PASS" for e in evals):
        global_v = "PASS"
    elif any(e["veredicto"] == "NO_VERIFICABLE" for e in evals) and not any(e["veredicto"] == "FAIL" for e in evals):
        global_v = "NO_VERIFICABLE"
    else:
        global_v = "FAIL"
    return {"ground_truth": gt_estado, "veredicto_global": global_v, "casos": evals, "metricas": met}
