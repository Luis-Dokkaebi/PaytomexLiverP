"""Generador determinista del dataset sintético (300 SKU) con Ground Truth aislado.

Cambios respecto a V1 (kiilonova_liverpool.py::asegurar_dataset_300):
- La secuencia de llamadas a `random` se conserva para reproducir los mismos datos con SEED=42.
- Las OBSERVACIONES (6 capas + auditoría) y el GROUND TRUTH se escriben en directorios separados.
- El Ground Truth lleva versión de esquema, checksum SHA-256 y manifiesto.
- El motor de agentes solo recibe la ruta de `observaciones/`; nunca la de `ground_truth/`.

Límite de seguridad real: el aislamiento es lógico (módulos y rutas separadas en el mismo
proceso/sistema de archivos). No equivale a una frontera criptográfica ni de sistema operativo.
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List

from .config import (
    DATASET_SCHEMA_VERSION,
    GROUND_TRUTH_SCHEMA_VERSION,
    JOB_STD_ETL,
    REGLA_STD_SYS_A,
    SCHEMA_STD_SYS_B,
)
from .persistence import atomic_write_json, sha256_file

OBS_DIRNAME = "observaciones"
GT_DIRNAME = "ground_truth"
COLECCIONES_OBSERVABLES = (
    "sistema_origen_erp",
    "sistema_a_transformacion",
    "sistema_b_integracion",
    "proceso_etl_posterior",
    "catalogo_ecommerce",
    "sistema_logistico_wms",
    "audit_logs",
)
ESCENARIOS = (
    "ORIGEN_ERRONEO_CON_REGRESION",
    "REGLA_CONTRADICTORIA_SISTEMA_A_O_ETL",
    "DIVERGENCIA_CATALOGO_VS_LOGISTICA",
    "BUCLE_SOBRESCRITURA_GOBERNANZA",
    "FALLO_COMPUESTO_CASCADA",
    "SANO_CONSISTENTE",
)


def generar_hash_registro(payload: dict) -> str:
    limpio = {k: v for k, v in payload.items() if k != "checksum"}
    serializado = json.dumps(limpio, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(serializado.encode("utf-8")).hexdigest()[:12]


def rutas(dataset_dir: Path) -> Dict[str, Path]:
    return {
        "obs": dataset_dir / OBS_DIRNAME,
        "gt": dataset_dir / GT_DIRNAME,
        "obs_manifest": dataset_dir / OBS_DIRNAME / "_manifest.json",
        "gt_file": dataset_dir / GT_DIRNAME / "ground_truth.json",
        "gt_manifest": dataset_dir / GT_DIRNAME / "_manifest.json",
    }


def dataset_vigente(dataset_dir: Path, seed: int) -> bool:
    r = rutas(dataset_dir)
    # Solo las observaciones deciden si regenerar: un Ground Truth ausente o corrupto NUNCA se
    # "repara" regenerando el dataset; el evaluador lo reportará como NO_VERIFICABLE.
    if not r["obs_manifest"].exists():
        return False
    try:
        meta = json.loads(r["obs_manifest"].read_text(encoding="utf-8"))
        return meta.get("dataset_version") == DATASET_SCHEMA_VERSION and meta.get("seed") == seed
    except (OSError, json.JSONDecodeError):
        return False


def asegurar_dataset(dataset_dir: Path, seed: int = 42, forzar: bool = False) -> dict:
    """Genera el dataset si no existe o no coincide en versión/semilla. Devuelve el manifiesto."""
    dataset_dir = Path(dataset_dir)
    if not forzar and dataset_vigente(dataset_dir, seed):
        return leer_manifiesto_observaciones(dataset_dir)
    return _generar(dataset_dir, seed)


def leer_manifiesto_observaciones(dataset_dir: Path) -> dict:
    return json.loads(rutas(Path(dataset_dir))["obs_manifest"].read_text(encoding="utf-8"))


def _generar(dataset_dir: Path, seed: int) -> dict:
    rng = random.Random(seed)
    r = rutas(dataset_dir)
    r["obs"].mkdir(parents=True, exist_ok=True)
    r["gt"].mkdir(parents=True, exist_ok=True)

    categorias = [
        {"nombre": "Electrónica", "prefijo": "ELC", "peso_min": 0.4, "peso_max": 5.0},
        {"nombre": "Herramientas", "prefijo": "HER", "peso_min": 1.0, "peso_max": 18.0},
        {"nombre": "Hogar y Cocina", "prefijo": "HOG", "peso_min": 0.5, "peso_max": 12.0},
        {"nombre": "Textil Industrial", "prefijo": "TEX", "peso_min": 0.4, "peso_max": 8.0},
        {"nombre": "Químicos y Limpieza", "prefijo": "QUI", "peso_min": 1.0, "peso_max": 25.0},
    ]
    marcas = ["Veltrix", "KronoTech", "SolerPro", "Nortek", "Aetheris", "MaxiTool"]
    operadores = ["op_mgarcia", "op_jlopez", "op_atorres", "op_rcastillo"]

    escenarios = (
        ["ORIGEN_ERRONEO_CON_REGRESION"] * 60
        + ["REGLA_CONTRADICTORIA_SISTEMA_A_O_ETL"] * 60
        + ["DIVERGENCIA_CATALOGO_VS_LOGISTICA"] * 50
        + ["BUCLE_SOBRESCRITURA_GOBERNANZA"] * 45
        + ["FALLO_COMPUESTO_CASCADA"] * 40
        + ["SANO_CONSISTENTE"] * 45
    )
    rng.shuffle(escenarios)

    base_time = datetime(2026, 11, 1, 8, 0, 0)
    obs: Dict[str, List[dict]] = {k: [] for k in COLECCIONES_OBSERVABLES}
    gt_records: Dict[str, dict] = {}

    for idx in range(1, 301):
        esc = escenarios[idx - 1]
        cat = rng.choice(categorias)
        marca = rng.choice(marcas)
        sku = f"SKU-{idx:04d}"
        ean = f"750{rng.randint(100000000, 999999999)}"

        peso_real = round(rng.uniform(cat["peso_min"], cat["peso_max"]), 2)
        largo_real = rng.randint(10, 80)
        ancho_real = rng.randint(10, 60)
        alto_real = rng.randint(5, 50)
        piezas_real = rng.choice([1, 1, 6, 12, 24])
        estado_real = "ACTIVO"
        if esc in ("DIVERGENCIA_CATALOGO_VS_LOGISTICA", "FALLO_COMPUESTO_CASCADA") and piezas_real == 1:
            piezas_real = 12

        nombre_real = (
            f"{marca} {cat['nombre']} Modelo {cat['prefijo']}-{100 + idx} (Pack {piezas_real} pzas)"
        )
        erp_peso = peso_real
        erp_largo, erp_ancho, erp_alto = largo_real, ancho_real, alto_real
        erp_piezas = piezas_real
        erp_cat = cat["nombre"]

        causa_raiz = "NINGUNA"
        sistemas_raiz: List[str] = []
        atributos_afectados: List[str] = []
        reglas_defectuosas: List[str] = []
        requiere_correccion_origen = False
        t0 = base_time + timedelta(hours=idx)

        if esc == "ORIGEN_ERRONEO_CON_REGRESION":
            erp_peso = round(peso_real * 2.20462, 2)
            causa_raiz = "sistema_origen_erp"
            sistemas_raiz = ["sistema_origen_erp"]
            atributos_afectados = ["peso_kg"]
            reglas_defectuosas = ["CAPTURA_HUMANA_UNIDAD_INVERTIDA_LB_COMO_KG"]
            requiere_correccion_origen = True
        elif esc == "REGLA_CONTRADICTORIA_SISTEMA_A_O_ETL":
            causa_raiz = rng.choice(["sistema_a_transformacion", "proceso_etl_posterior"])
            sistemas_raiz = [causa_raiz]
            atributos_afectados = ["dimensiones_cm_y_peso_volumetrico"]
            reglas_defectuosas = ["CONVERSION_LEGACY_CM_A_MM_DUPLICADA_X10"]
        elif esc == "DIVERGENCIA_CATALOGO_VS_LOGISTICA":
            causa_raiz = "sistema_b_integracion"
            sistemas_raiz = ["sistema_b_integracion"]
            atributos_afectados = ["piezas_por_empaque"]
            reglas_defectuosas = ["MAPEO_ASIMETRICO_PAYLOAD_V1_WMS_VS_V2_ECOMMERCE"]
        elif esc == "BUCLE_SOBRESCRITURA_GOBERNANZA":
            erp_cat = "Sin Clasificar"
            causa_raiz = "proceso_etl_posterior"
            sistemas_raiz = ["sistema_origen_erp", "proceso_etl_posterior"]
            atributos_afectados = ["categoria", "estado"]
            reglas_defectuosas = ["SOBRESCRITURA_CIEGA_BATCH_SIN_SURVIVORSHIP_MDM"]
            requiere_correccion_origen = True
        elif esc == "FALLO_COMPUESTO_CASCADA":
            erp_peso = round(peso_real * 2.20462, 2)
            causa_raiz = "MULTIPLE_CASCADA"
            sistemas_raiz = [
                "sistema_origen_erp",
                "sistema_a_transformacion",
                "sistema_b_integracion",
                "proceso_etl_posterior",
            ]
            atributos_afectados = ["peso_kg", "dimensiones_cm_y_peso_volumetrico", "piezas_por_empaque"]
            reglas_defectuosas = [
                "CAPTURA_HUMANA_UNIDAD_INVERTIDA_LB_COMO_KG",
                "CONVERSION_LEGACY_CM_A_MM_DUPLICADA_X10",
                "MAPEO_ASIMETRICO_PAYLOAD_V1_WMS_VS_V2_ECOMMERCE",
                "SOBRECARGO_TARA_FANTASMA_ETL_PLUS_2KG",
            ]
            requiere_correccion_origen = True

        reg_erp = {
            "sku": sku, "ean": ean, "nombre_producto": nombre_real, "categoria": erp_cat,
            "peso_kg": erp_peso, "unidad_peso": "KG", "largo_cm": erp_largo, "ancho_cm": erp_ancho,
            "alto_cm": erp_alto, "piezas_por_empaque": erp_piezas, "estado": estado_real,
            "updated_at": t0.isoformat(), "source_system": "ERP_CORE_V4",
        }
        reg_erp["checksum"] = generar_hash_registro(reg_erp)

        t1 = t0 + timedelta(minutes=15)
        a_l, a_an, a_al = erp_largo, erp_ancho, erp_alto
        regla_a = REGLA_STD_SYS_A
        if (esc == "REGLA_CONTRADICTORIA_SISTEMA_A_O_ETL" and causa_raiz == "sistema_a_transformacion") or (
            esc == "FALLO_COMPUESTO_CASCADA"
        ):
            a_l, a_an, a_al = a_l * 10, a_an * 10, a_al * 10
            regla_a = "RULE_LEGACY_SCALE_X10_ERR"
        reg_a = {
            "sku": sku, "nombre_comercial": nombre_real, "categoria_homologada": erp_cat,
            "peso_procesado_kg": erp_peso, "largo_cm": a_l, "ancho_cm": a_an, "alto_cm": a_al,
            "piezas_por_empaque": erp_piezas, "regla_aplicada": regla_a, "updated_at": t1.isoformat(),
        }
        reg_a["checksum"] = generar_hash_registro(reg_a)

        t2 = t1 + timedelta(minutes=10)
        b_cat_pz = erp_piezas
        split_b = esc in ("DIVERGENCIA_CATALOGO_VS_LOGISTICA", "FALLO_COMPUESTO_CASCADA")
        b_wms_pz = 1 if split_b else erp_piezas
        schema_b = "v2.4-split-legacy-wms" if split_b else SCHEMA_STD_SYS_B
        reg_b = {
            "sku": sku, "schema_version": schema_b, "categoria": erp_cat, "peso_kg": erp_peso,
            "dimensiones_cm": {"largo": a_l, "ancho": a_an, "alto": a_al},
            "piezas_destino_catalogo": b_cat_pz, "piezas_destino_wms": b_wms_pz,
            "updated_at": t2.isoformat(),
        }
        reg_b["checksum"] = generar_hash_registro(reg_b)

        t3 = t2 + timedelta(hours=4)
        e_l, e_an, e_al = a_l, a_an, a_al
        e_peso = erp_peso
        e_est = estado_real
        etl_job = JOB_STD_ETL
        if esc == "REGLA_CONTRADICTORIA_SISTEMA_A_O_ETL" and causa_raiz == "proceso_etl_posterior":
            e_l, e_an, e_al = e_l * 10, e_an * 10, e_al * 10
            etl_job = "NIGHTLY_DIM_RECALC_BUGGY"
        elif esc == "BUCLE_SOBRESCRITURA_GOBERNANZA":
            e_est = "BLOQUEADO_REVISION"
            etl_job = "NIGHTLY_GOVERNANCE_FALLBACK_OVERRIDE"
        elif esc == "FALLO_COMPUESTO_CASCADA":
            e_peso = round(e_peso + 2.0, 2)
            etl_job = "NIGHTLY_TARE_SURCHARGE_BUG"
        peso_vol = round((e_l * e_an * e_al) / 5000.0, 2)
        reg_etl = {
            "sku": sku, "job_id": etl_job, "categoria_final": erp_cat, "peso_fisico_kg": e_peso,
            "peso_volumetrico_kg": peso_vol, "largo_cm": e_l, "ancho_cm": e_an, "alto_cm": e_al,
            "estado_calculado": e_est, "updated_at": t3.isoformat(),
        }
        reg_etl["checksum"] = generar_hash_registro(reg_etl)

        logs = []
        op = rng.choice(operadores)
        tuvo_manual = tuvo_regresion = False
        if esc in (
            "ORIGEN_ERRONEO_CON_REGRESION",
            "BUCLE_SOBRESCRITURA_GOBERNANZA",
            "REGLA_CONTRADICTORIA_SISTEMA_A_O_ETL",
            "FALLO_COMPUESTO_CASCADA",
        ):
            tuvo_manual = tuvo_regresion = True
            t_man = t3 + timedelta(hours=3, minutes=20)
            t_rev = t3 + timedelta(hours=24)
            if esc in ("ORIGEN_ERRONEO_CON_REGRESION", "FALLO_COMPUESTO_CASCADA"):
                campo, v_ok, v_bad, capa_ed = "peso_kg", str(peso_real), str(e_peso), "catalogo_ecommerce"
            elif esc == "BUCLE_SOBRESCRITURA_GOBERNANZA":
                campo, v_ok, v_bad, capa_ed = (
                    "categoria_y_estado", f"{cat['nombre']} | ACTIVO",
                    "Sin Clasificar | BLOQUEADO_REVISION", "catalogo_ecommerce",
                )
            else:
                campo, v_ok, v_bad, capa_ed = (
                    "dimensiones_cm", f"{largo_real}x{ancho_real}x{alto_real}",
                    f"{e_l}x{e_an}x{e_al}", "sistema_logistico_wms",
                )
            logs.append({
                "event_id": f"EVT-{idx:04d}-M1", "sku": sku, "timestamp": t_man.isoformat(),
                "actor_tipo": "HUMANO_MANUAL", "actor_id": op, "sistema_objetivo": capa_ed,
                "campo": campo, "valor_anterior": v_bad, "valor_nuevo": v_ok,
                "comentario": "Corrección manual aplicada en capa destino tras ticket operativo.",
            })
            logs.append({
                "event_id": f"EVT-{idx:04d}-A2", "sku": sku, "timestamp": t_rev.isoformat(),
                "actor_tipo": "PROCESO_AUTOMATICO", "actor_id": etl_job, "sistema_objetivo": capa_ed,
                "campo": campo, "valor_anterior": v_ok, "valor_nuevo": v_bad,
                "comentario": "Sobrescritura automática por batch nocturno.",
            })

        reg_cat = {
            "sku": sku, "titulo_publicado": nombre_real, "categoria_visible": erp_cat,
            "peso_mostrado_kg": e_peso, "dimensiones_mostradas_cm": f"{e_l}x{e_an}x{e_al}",
            "unidades_por_compra": b_cat_pz, "disponible_venta": (e_est == "ACTIVO"),
            "estado_publicacion": e_est, "ultima_sincronizacion": (t3 + timedelta(hours=24)).isoformat(),
        }
        reg_wms = {
            "sku": sku, "ean": ean, "peso_bascula_esperado_kg": e_peso,
            "peso_volumetrico_tarifa_kg": peso_vol, "largo_picking_cm": e_l, "ancho_picking_cm": e_an,
            "alto_picking_cm": e_al, "piezas_por_unidad_despacho": b_wms_pz,
            "bloqueo_almacen": (e_est != "ACTIVO"),
            "ultima_sincronizacion": (t3 + timedelta(hours=24)).isoformat(),
        }

        obs["sistema_origen_erp"].append(reg_erp)
        obs["sistema_a_transformacion"].append(reg_a)
        obs["sistema_b_integracion"].append(reg_b)
        obs["proceso_etl_posterior"].append(reg_etl)
        obs["catalogo_ecommerce"].append(reg_cat)
        obs["sistema_logistico_wms"].append(reg_wms)
        obs["audit_logs"].extend(logs)

        gt_records[sku] = {
            "escenario": esc,
            "tiene_anomalia": esc != "SANO_CONSISTENTE",
            "causa_raiz_sistema": causa_raiz,
            "sistemas_raiz_afectados": sistemas_raiz,
            "atributos_afectados": atributos_afectados,
            "reglas_defectuosas": reglas_defectuosas,
            "requiere_correccion_origen": requiere_correccion_origen,
            "tuvo_correccion_manual": tuvo_manual,
            "tuvo_regresion_automatica": tuvo_regresion,
            "valores_reales_esperados": {
                "categoria": cat["nombre"], "peso_kg": peso_real, "largo_cm": largo_real,
                "ancho_cm": ancho_real, "alto_cm": alto_real, "piezas_por_empaque": piezas_real,
                "estado": estado_real,
            },
        }

    assert len(gt_records) == 300
    assert sum(1 for g in gt_records.values() if g["tiene_anomalia"]) == 255

    checksums = {}
    for nombre, datos in obs.items():
        ruta = r["obs"] / f"{nombre}.json"
        atomic_write_json(ruta, datos)
        checksums[nombre] = sha256_file(ruta)
    dataset_checksum = hashlib.sha256(
        json.dumps(checksums, sort_keys=True).encode()
    ).hexdigest()
    obs_manifest = {
        "dataset_id": f"retail-mx-mdm-300-seed{seed}",
        "dataset_version": DATASET_SCHEMA_VERSION,
        "seed": seed,
        "total_skus": 300,
        "colecciones": list(obs.keys()),
        "checksums_sha256": checksums,
        "dataset_checksum": dataset_checksum,
        "naturaleza": "SIMULACIÓN / DATOS SINTÉTICOS",
        "generado_en_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
    }
    atomic_write_json(r["obs_manifest"], obs_manifest)

    gt_doc = {
        "schema_version": GROUND_TRUTH_SCHEMA_VERSION,
        "dataset_version": DATASET_SCHEMA_VERSION,
        "dataset_checksum": dataset_checksum,
        "seed": seed,
        "records": gt_records,
    }
    atomic_write_json(r["gt_file"], gt_doc)
    atomic_write_json(r["gt_manifest"], {
        "schema_version": GROUND_TRUTH_SCHEMA_VERSION,
        "dataset_version": DATASET_SCHEMA_VERSION,
        "dataset_checksum": dataset_checksum,
        "sha256": sha256_file(r["gt_file"]),
    })

    ruta_csv = r["gt"] / "resumen_comparativo_300_skus.csv"
    with open(ruta_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["sku", "escenario_gt", "causa_raiz_gt", "sistemas_raiz_gt", "erp_peso_kg",
                    "etl_peso_kg", "etl_job_id", "catalogo_piezas", "wms_piezas"])
        for i, sku in enumerate(gt_records):
            g = gt_records[sku]
            w.writerow([sku, g["escenario"], g["causa_raiz_sistema"],
                        "|".join(g["sistemas_raiz_afectados"]) or "NINGUNA",
                        obs["sistema_origen_erp"][i]["peso_kg"], obs["proceso_etl_posterior"][i]["peso_fisico_kg"],
                        obs["proceso_etl_posterior"][i]["job_id"], obs["catalogo_ecommerce"][i]["unidades_por_compra"],
                        obs["sistema_logistico_wms"][i]["piezas_por_unidad_despacho"]])
        f.flush()
        os.fsync(f.fileno())
    return obs_manifest
