"""Políticas DETERMINISTAS (sin LLM): integración (ex Agente 3), gobierno MDM (ex Agente 4),
invariantes de negocio (AG-17) y verificación de coincidencia entre capas.

`bloquear_sobrescritura_legacy` nunca depende de salida libre de un LLM.
"""
from __future__ import annotations

from typing import Dict, List, Tuple

from .config import (
    ALLOWLIST_ETL,
    ALLOWLIST_SYS_A,
    ALLOWLIST_SYS_B,
    CATEGORIA_PLACEHOLDER,
    CONTRATO_CATEGORIAS,
    CONTRATOS_VERSION,
    DIVISOR_VOLUMETRICO,
    ESTADOS_VALIDOS,
    JOB_STD_ETL,
    POLITICA_SURVIVORSHIP,
    RANGO_DIMENSION_CM,
    RANGO_PIEZAS,
    REGLA_STD_SYS_A,
    SCHEMA_STD_SYS_B,
    SOURCE_OF_TRUTH,
)


def plan_integracion(regla_a: str, schema_b: str, job_etl: str) -> dict:
    """Sustituye cualquier componente fuera de allowlist por el estándar del contrato demo."""
    return {
        "contratos_version": CONTRATOS_VERSION,
        "nueva_regla_sys_a": None if regla_a in ALLOWLIST_SYS_A else REGLA_STD_SYS_A,
        "nuevo_schema_sys_b": None if schema_b in ALLOWLIST_SYS_B else SCHEMA_STD_SYS_B,
        "nuevo_job_etl": None if job_etl in ALLOWLIST_ETL else JOB_STD_ETL,
        "estado_actual": {"regla_sistema_a": regla_a, "schema_sistema_b": schema_b, "job_etl": job_etl},
    }


def politica_gobierno(sku: str, golden_record: dict) -> dict:
    return {
        "politica_id": f"MDM-POL-{sku}",
        "version": CONTRATOS_VERSION,
        "source_of_truth_por_atributo": {
            a: SOURCE_OF_TRUTH for a in ("peso_kg", "dimensiones_cm", "piezas_por_empaque", "categoria", "estado")
        },
        "regla_survivorship": POLITICA_SURVIVORSHIP,
        "bloquear_sobrescritura_legacy": True,
        "guardias_validacion": [
            "categoria ∈ contrato de categorías",
            "peso_kg dentro del rango físico de la categoría",
            f"dimensiones en [{RANGO_DIMENSION_CM[0]},{RANGO_DIMENSION_CM[1]}] cm",
            "piezas Catálogo == piezas WMS",
            "escrituras batch legacy no sobrescriben atributos curados",
        ],
        "golden_record": dict(golden_record),
    }


def invariantes_negocio(gr: dict) -> Tuple[bool, List[str]]:
    """Reglas independientes del Golden Record propuesto (no usan el GR como oráculo de sí mismo)."""
    fallos: List[str] = []
    cat = gr.get("categoria")
    if cat == CATEGORIA_PLACEHOLDER or cat not in CONTRATO_CATEGORIAS:
        fallos.append(f"categoria '{cat}' fuera del contrato")
    else:
        lo, hi = CONTRATO_CATEGORIAS[cat]
        if not (lo <= float(gr["peso_kg"]) <= hi):
            fallos.append(f"peso_kg={gr['peso_kg']} fuera de rango [{lo},{hi}] para {cat}")
    for k in ("largo_cm", "ancho_cm", "alto_cm"):
        if not (RANGO_DIMENSION_CM[0] <= int(gr[k]) <= RANGO_DIMENSION_CM[1]):
            fallos.append(f"{k}={gr[k]} fuera de rango {RANGO_DIMENSION_CM}")
    if not (RANGO_PIEZAS[0] <= int(gr["piezas_por_empaque"]) <= RANGO_PIEZAS[1]):
        fallos.append(f"piezas={gr['piezas_por_empaque']} fuera de rango")
    if gr.get("estado") not in ESTADOS_VALIDOS:
        fallos.append(f"estado {gr.get('estado')} inválido")
    return not fallos, fallos


def verificar_6_capas(capas: dict, ref: dict) -> Tuple[bool, List[str]]:
    """Compara las 6 capas contra una referencia (GR propuesto o Ground Truth, según quién llame)."""
    e: List[str] = []
    erp, sa, sb = capas["1_sistema_origen_erp"], capas["2_sistema_a_transformacion"], capas["3_sistema_b_integracion"]
    etl, cat, wms = capas["4_proceso_etl_posterior"], capas["5_catalogo_ecommerce"], capas["6_sistema_logistico_wms"]
    dims = (int(ref["largo_cm"]), int(ref["ancho_cm"]), int(ref["alto_cm"]))
    dstr = f"{dims[0]}x{dims[1]}x{dims[2]}"
    peso, pz, c_ref, est = float(ref["peso_kg"]), int(ref["piezas_por_empaque"]), ref["categoria"], ref["estado"]
    vol = round(dims[0] * dims[1] * dims[2] / DIVISOR_VOLUMETRICO, 2)

    def neq(a: float, b: float) -> bool:
        return abs(float(a) - b) > 0.05

    if erp["categoria"] != c_ref: e.append(f"ERP.categoria={erp['categoria']}≠{c_ref}")
    if neq(erp["peso_kg"], peso): e.append(f"ERP.peso_kg={erp['peso_kg']}≠{peso}")
    if (erp["largo_cm"], erp["ancho_cm"], erp["alto_cm"]) != dims: e.append("ERP.dimensiones≠ref")
    if int(erp["piezas_por_empaque"]) != pz: e.append(f"ERP.piezas={erp['piezas_por_empaque']}≠{pz}")
    if erp["estado"] != est: e.append(f"ERP.estado={erp['estado']}≠{est}")

    if sa["regla_aplicada"] != REGLA_STD_SYS_A: e.append(f"SysA.regla={sa['regla_aplicada']}")
    if sa["categoria_homologada"] != c_ref: e.append("SysA.categoria≠ref")
    if neq(sa["peso_procesado_kg"], peso): e.append(f"SysA.peso={sa['peso_procesado_kg']}≠{peso}")
    if (sa["largo_cm"], sa["ancho_cm"], sa["alto_cm"]) != dims: e.append("SysA.dimensiones≠ref")
    if int(sa["piezas_por_empaque"]) != pz: e.append("SysA.piezas≠ref")

    db = sb["dimensiones_cm"]
    if sb["schema_version"] != SCHEMA_STD_SYS_B: e.append(f"SysB.schema={sb['schema_version']}")
    if sb["categoria"] != c_ref: e.append("SysB.categoria≠ref")
    if neq(sb["peso_kg"], peso): e.append(f"SysB.peso={sb['peso_kg']}≠{peso}")
    if (db["largo"], db["ancho"], db["alto"]) != dims: e.append("SysB.dimensiones≠ref")
    if int(sb["piezas_destino_catalogo"]) != pz or int(sb["piezas_destino_wms"]) != pz:
        e.append(f"SysB.piezas cat/wms={sb['piezas_destino_catalogo']}/{sb['piezas_destino_wms']}≠{pz}")

    if etl["job_id"] != JOB_STD_ETL: e.append(f"ETL.job={etl['job_id']}")
    if etl["categoria_final"] != c_ref or etl["estado_calculado"] != est:
        e.append(f"ETL.cat/est={etl['categoria_final']}/{etl['estado_calculado']}")
    if neq(etl["peso_fisico_kg"], peso): e.append(f"ETL.peso={etl['peso_fisico_kg']}≠{peso}")
    if neq(etl["peso_volumetrico_kg"], vol): e.append(f"ETL.peso_vol={etl['peso_volumetrico_kg']}≠{vol}")
    if (etl["largo_cm"], etl["ancho_cm"], etl["alto_cm"]) != dims: e.append("ETL.dimensiones≠ref")

    if cat["categoria_visible"] != c_ref or cat["estado_publicacion"] != est:
        e.append(f"Catálogo.cat/est={cat['categoria_visible']}/{cat['estado_publicacion']}")
    if cat["disponible_venta"] != (est == "ACTIVO"): e.append("Catálogo.disponible_venta incoherente")
    if neq(cat["peso_mostrado_kg"], peso): e.append(f"Catálogo.peso={cat['peso_mostrado_kg']}≠{peso}")
    if cat["dimensiones_mostradas_cm"] != dstr: e.append(f"Catálogo.dim={cat['dimensiones_mostradas_cm']}≠{dstr}")
    if int(cat["unidades_por_compra"]) != pz: e.append(f"Catálogo.piezas={cat['unidades_por_compra']}≠{pz}")

    if neq(wms["peso_bascula_esperado_kg"], peso): e.append(f"WMS.peso={wms['peso_bascula_esperado_kg']}≠{peso}")
    if neq(wms["peso_volumetrico_tarifa_kg"], vol): e.append(f"WMS.peso_vol={wms['peso_volumetrico_tarifa_kg']}≠{vol}")
    if (wms["largo_picking_cm"], wms["ancho_picking_cm"], wms["alto_picking_cm"]) != dims: e.append("WMS.dimensiones≠ref")
    if int(wms["piezas_por_unidad_despacho"]) != pz: e.append(f"WMS.piezas={wms['piezas_por_unidad_despacho']}≠{pz}")
    if wms["bloqueo_almacen"] != (est != "ACTIVO"): e.append("WMS.bloqueo_almacen incoherente")
    return not e, e


def errores_de_integracion(errores: List[str]) -> List[str]:
    return [x for x in errores if x.startswith(("SysA.regla", "SysB.schema", "ETL.job"))]


def capas_origen(errores: List[str]) -> List[str]:
    return [x for x in errores if x.startswith("ERP.")]


def discrepancias_por_bd(capas: dict, ref: Dict) -> Dict[str, List[str]]:
    """Agrupa errores en las 4 bases lógicas mostradas en la UI."""
    _, errs = verificar_6_capas(capas, ref)
    grupos = {"LVP_PRODUCT_MASTER": [], "LVP_INTEGRATION_HUB": [], "LVP_ECOMMERCE_CATALOG": [], "LVP_WAREHOUSE_WMS": []}
    for x in errs:
        if x.startswith("ERP."):
            grupos["LVP_PRODUCT_MASTER"].append(x)
        elif x.startswith(("SysA", "SysB", "ETL")):
            grupos["LVP_INTEGRATION_HUB"].append(x)
        elif x.startswith("Catálogo"):
            grupos["LVP_ECOMMERCE_CATALOG"].append(x)
        else:
            grupos["LVP_WAREHOUSE_WMS"].append(x)
    return grupos
