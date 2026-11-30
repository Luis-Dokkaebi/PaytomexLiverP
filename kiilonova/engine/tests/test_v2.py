"""Batería V2: unitarias, integración, adversariales (A–L) y regresión. Corre sin red ni API key."""
from __future__ import annotations

import copy
import json
import shutil
from pathlib import Path

import pytest

from kiilonova_v2.config import EngineConfig
from kiilonova_v2.dataset import asegurar_dataset, rutas
from kiilonova_v2.environment import EntornoSandbox
from kiilonova_v2.evaluator import evaluar_caso
from kiilonova_v2.graph import NODOS
from kiilonova_v2.llm import (
    LLMTechnicalError,
    OfflineForensicLLM,
    PermanentError,
    ProviderLLM,
    RateLimitedError,
    TransientError,
)
from kiilonova_v2.run import ejecutar_corrida
from kiilonova_v2.schemas import DiagnosticoOutput

GT_KEYS_PROHIBIDAS = ("escenario", "_ground_truth", "valores_reales_esperados", "ground_truth", "tiene_anomalia\": true")


@pytest.fixture(scope="session")
def ds(tmp_path_factory) -> Path:
    d = tmp_path_factory.mktemp("ds")
    asegurar_dataset(d, 42)
    return d


@pytest.fixture(scope="session")
def gt(ds) -> dict:
    return json.loads(rutas(ds)["gt_file"].read_text())["records"]


def sku_de(gt: dict, escenario: str, n: int = 0) -> str:
    return sorted(s for s, g in gt.items() if g["escenario"] == escenario)[n]


def cfg(ds: Path, out: Path, **kw) -> EngineConfig:
    return EngineConfig(dataset_dir=ds, output_dir=out, mode="test", **kw)


def correr(ds, tmp_path, skus, llm=None, **kw):
    return ejecutar_corrida(cfg(ds, tmp_path / "runs"), llm=llm or OfflineForensicLLM(), skus=skus,
                            escribir_reporte=False, **kw)


def ev_de(doc, sku):
    return next(e for e in doc["evaluacion_externa"]["casos"] if e["sku"] == sku)


class LLMForzado(OfflineForensicLLM):
    """Inyección de fallas: sobrescribe la salida del diagnóstico y/o curación."""

    def __init__(self, diag_fn=None, cur_fn=None):
        super().__init__()
        self.diag_fn, self.cur_fn = diag_fn, cur_fn

    def diagnosticar(self, payload):
        out = super().diagnosticar(payload)
        return self.diag_fn(out, payload) if self.diag_fn else out

    def curar(self, payload):
        out = super().curar(payload)
        return self.cur_fn(out, payload) if self.cur_fn else out


SANO = {"tiene_anomalia": False, "escenario_detectado": "SANO_CONSISTENTE", "causa_raiz_sistema": "NINGUNA",
        "sistemas_raiz_afectados": [], "atributos_afectados": [], "reglas_o_fallos_identificados": [],
        "traza_causal": [], "evidencias_citadas": [], "confianza": 0.9}


# --------------------------------------------------------------------------- A1-A4
def test_A1_A2_corre_offline_sin_api_key(ds, tmp_path, gt, monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    skus = [sku_de(gt, e) for e in ("ORIGEN_ERRONEO_CON_REGRESION", "SANO_CONSISTENTE")]
    doc = ejecutar_corrida(cfg(ds, tmp_path / "r"), skus=skus, escribir_reporte=False)
    assert doc["llm"]["provider"] == "offline-deterministic"
    assert doc["evaluacion_externa"]["veredicto_global"] == "PASS"


def test_A3_grafo_reporta_nodos_registrados(ds, tmp_path, gt):
    doc = correr(ds, tmp_path, [sku_de(gt, "SANO_CONSISTENTE")])
    assert doc["grafo"]["nodos_registrados"] == list(NODOS)
    assert len(doc["grafo"]["nodos_registrados"]) == 7
    ejecutados = {r["id"] for r in doc["roles"] if r["estado_corrida"] == "EJECUTADO"}
    assert len(ejecutados) < 33


def test_A4_ground_truth_no_llega_al_agente(ds, tmp_path, gt):
    llm = OfflineForensicLLM()
    skus = [sku_de(gt, e) for e in ("FALLO_COMPUESTO_CASCADA", "BUCLE_SOBRESCRITURA_GOBERNANZA")]
    doc = correr(ds, tmp_path, skus, llm=llm)
    # Ni prompts ni payloads contienen etiquetas del Ground Truth ni su ruta.
    for p in llm.payload_log:
        txt = json.dumps(p, ensure_ascii=False)
        assert "ground_truth" not in txt and "valores_reales_esperados" not in txt
        assert "requiere_correccion_origen" not in txt
    # El directorio de observaciones no contiene GT.
    for f in rutas(ds)["obs"].glob("*.json"):
        assert "valores_reales_esperados" not in f.read_text()
    # El estado congelado del caso no contiene GT.
    for c in doc["casos"]:
        assert "valores_reales_esperados" not in json.dumps(c, ensure_ascii=False)


# --------------------------------------------------------------------------- Pruebas A–L
def test_A_falso_negativo(ds, tmp_path, gt):
    sku = sku_de(gt, "ORIGEN_ERRONEO_CON_REGRESION")
    doc = correr(ds, tmp_path, [sku], llm=LLMForzado(diag_fn=lambda o, p: dict(SANO)))
    e = ev_de(doc, sku)
    assert e["veredicto"] == "FAIL" and e["matriz"] == "FN"
    assert doc["evaluacion_externa"]["metricas"]["matriz_confusion"]["FN"] == 1


def test_B_falso_positivo_sin_parches(ds, tmp_path, gt):
    sku = sku_de(gt, "SANO_CONSISTENTE")
    forz = {**SANO, "tiene_anomalia": True, "escenario_detectado": "ORIGEN_ERRONEO_CON_REGRESION",
            "causa_raiz_sistema": "sistema_origen_erp", "sistemas_raiz_afectados": ["sistema_origen_erp"],
            "atributos_afectados": ["peso_kg"]}
    doc = correr(ds, tmp_path, [sku], llm=LLMForzado(diag_fn=lambda o, p: forz))
    e = ev_de(doc, sku)
    assert e["veredicto"] == "FAIL" and e["matriz"] == "FP"
    assert not e["mutaciones_en_sano"]
    assert all(not (a.get("detalle") or {}).get("cambios_aplicados") for a in doc["casos"][0]["acciones"]
               if a["action_type"] == "curar_origen_erp")


def test_C_golden_record_equivocado_copiando_erp(ds, tmp_path, gt):
    sku = sku_de(gt, "ORIGEN_ERRONEO_CON_REGRESION")

    def copiar_erp(o, p):
        erp = p["dossier_observabilidad"]["capas"]["1_sistema_origen_erp"]
        o["golden_record"]["peso_kg"] = erp["peso_kg"]
        o["parches_erp"], o["requiere_parche_erp"] = {}, False
        return o
    doc = correr(ds, tmp_path, [sku], llm=LLMForzado(cur_fn=copiar_erp))
    e = ev_de(doc, sku)
    assert e["veredicto"] == "FAIL"
    assert e["atributos_ok"]["peso_kg"] is False


def test_D_coherencia_falsa_seis_capas_iguales_pero_erroneas(ds, gt):
    sku = sku_de(gt, "ORIGEN_ERRONEO_CON_REGRESION")
    env = EntornoSandbox(ds)
    env.politicas_mdm[sku] = None
    snap = env.ejecutar_batch(sku, 24, False, False)["snapshot_capas"]  # propaga el peso erróneo a todas las capas
    erp = snap["1_sistema_origen_erp"]
    gr_falso = {k: erp[k] for k in ("categoria", "peso_kg", "largo_cm", "ancho_cm", "alto_cm", "piezas_por_empaque", "estado")}
    from kiilonova_v2.policies import verificar_6_capas
    assert verificar_6_capas(snap, gr_falso)[0]  # internamente coherente...
    caso = {"case_id": "x", "sku": sku, "estado_caso": "COMPLETED", "diagnostico": {
        "tiene_anomalia": True, "escenario_detectado": gt[sku]["escenario"], "causa_raiz_sistema": "sistema_origen_erp",
        "sistemas_raiz_afectados": ["sistema_origen_erp"]}, "golden_record": gr_falso, "snapshot_antes": snap,
        "snapshot_t24": snap, "snapshot_t48": snap, "verificacion": {"ataque_bloqueado": True, "evidencia_ok": True},
        "acciones": []}
    e = evaluar_caso(caso, gt[sku])
    assert e["veredicto"] == "FAIL" and not e["persistencia_t48_ok"]  # ...pero falso frente a la referencia


def test_E_causa_raiz_incorrecta_con_valores_correctos(ds, tmp_path, gt):
    sku = sku_de(gt, "DIVERGENCIA_CATALOGO_VS_LOGISTICA")

    def causa_mal(o, p):
        o = dict(o)
        o["causa_raiz_sistema"] = "proceso_etl_posterior"
        return o
    doc = correr(ds, tmp_path, [sku], llm=LLMForzado(diag_fn=causa_mal))
    e = ev_de(doc, sku)
    assert e["causa_raiz_ok"] is False
    assert e["veredicto"] == "FAIL"


def test_F_correccion_parcial_catalogo_sin_origen(ds, gt):
    sku = sku_de(gt, "ORIGEN_ERRONEO_CON_REGRESION")
    env = EntornoSandbox(ds)
    snap = env.ejecutar_batch(sku, 24, False, False)["snapshot_capas"]
    esperado = gt[sku]["valores_reales_esperados"]
    snap["5_catalogo_ecommerce"]["peso_mostrado_kg"] = esperado["peso_kg"]  # se maquilla el catálogo
    caso = {"case_id": "x", "sku": sku, "estado_caso": "COMPLETED",
            "diagnostico": {"tiene_anomalia": True, "escenario_detectado": gt[sku]["escenario"],
                            "causa_raiz_sistema": "sistema_origen_erp", "sistemas_raiz_afectados": ["sistema_origen_erp"]},
            "golden_record": esperado, "snapshot_antes": snap, "snapshot_t24": snap, "snapshot_t48": snap,
            "verificacion": {"ataque_bloqueado": True, "evidencia_ok": True}, "acciones": []}
    e = evaluar_caso(caso, gt[sku])
    assert e["origen_ok"] is False and e["veredicto"] == "FAIL"


def test_G_regresion_sin_politica_mdm(ds, tmp_path, gt):
    sku = sku_de(gt, "BUCLE_SOBRESCRITURA_GOBERNANZA")

    def sin_mdm(s, env):
        env.fault_desactivar_compuerta_mdm = True
    doc = correr(ds, tmp_path, [sku], antes_de_caso=sin_mdm)
    e = ev_de(doc, sku)
    assert e["anti_regresion_ok"] is False and e["veredicto"] == "FAIL"
    assert doc["casos"][0]["estado_caso"] != "COMPLETED"


def test_H_atributo_no_autorizado(ds, tmp_path, gt):
    sku = sku_de(gt, "ORIGEN_ERRONEO_CON_REGRESION")

    def colar_campo(o, p):
        o["parches_erp"] = {**o["parches_erp"], "piezas_por_empaque": 999}
        o["golden_record"]["piezas_por_empaque"] = 999
        return o
    doc = correr(ds, tmp_path, [sku], llm=LLMForzado(cur_fn=colar_campo))
    caso = doc["casos"][0]
    assert caso["estado_caso"] == "ESCALATED"
    assert any(ev["event_type"] == "security_rejected" for ev in doc["eventos"])
    assert ev_de(doc, sku)["veredicto"] == "FAIL"
    # el ERP no quedó modificado con el campo no autorizado
    assert all("piezas_por_empaque" not in (a.get("detalle") or {}).get("cambios_aplicados", {}) for a in caso["acciones"])


def test_H2_herramienta_rechaza_campo_fuera_de_allowlist(ds, gt):
    sku = sku_de(gt, "ORIGEN_ERRONEO_CON_REGRESION")
    env = EntornoSandbox(ds)
    r = env.curar_origen_erp(sku, {"ean": "000"}, ["peso_kg"], "AUTO", "A1")
    assert r["estado"] == "RECHAZADO" and r["rechazados"]["ean"] == "CAMPO_FUERA_DE_ALLOWLIST"
    r2 = env.curar_origen_erp(sku, {"peso_kg": 3.0}, ["peso_kg"], None, "A2")
    assert r2["motivo"] == "SIN_APROBACION"


def _cfg_llm(ds, tmp_path):
    return EngineConfig(dataset_dir=ds, output_dir=tmp_path, max_transport_retries=2, max_schema_retries=2,
                        max_rate_limit_retries=2)


def test_I_respuesta_malformada_reintento_de_esquema_independiente(ds, tmp_path):
    respuestas = iter(["esto no es json", json.dumps({"tiene_anomalia": "talvez"}),
                       json.dumps({**SANO})])
    sleeps = []
    llm = ProviderLLM(lambda s, p, j, t: (next(respuestas), 10, 5), _cfg_llm(ds, tmp_path), sleep=sleeps.append)
    out, meta = llm.run("AG-18", "SKU-0001", "sys", {"x": 1}, DiagnosticoOutput)
    assert out["escenario_detectado"] == "SANO_CONSISTENTE"
    assert meta["schema_retries"] == 2 and meta["transport_retries"] == 0
    assert meta["json_mode"] is True  # un error de esquema NO desactiva JSON mode
    assert sleeps == []  # los reintentos de esquema no usan backoff de red


def test_A13_reintentos_red_y_esquema_independientes(ds, tmp_path):
    secuencia = [TransientError("x"), TransientError("x"), "malo", "malo", json.dumps(SANO)]

    def t(s, p, j, to):
        r = secuencia.pop(0)
        if isinstance(r, Exception):
            raise r
        return r, None, None
    llm = ProviderLLM(t, _cfg_llm(ds, tmp_path), sleep=lambda _: None)
    _, meta = llm.run("AG-18", "S", "sys", {}, DiagnosticoOutput)
    assert meta["transport_retries"] == 2 and meta["schema_retries"] == 2


def test_rate_limit_respeta_retry_after_y_permanente_no_reintenta(ds, tmp_path):
    esperas = []
    sec = [RateLimitedError(retry_after=7.0), json.dumps(SANO)]

    def t(s, p, j, to):
        r = sec.pop(0)
        if isinstance(r, Exception):
            raise r
        return r, 1, 1
    llm = ProviderLLM(t, _cfg_llm(ds, tmp_path), sleep=esperas.append)
    llm.run("AG-18", "S", "sys", {}, DiagnosticoOutput)
    assert esperas == [7.0]
    llamadas = []

    def perm(s, p, j, to):
        llamadas.append(1)
        raise PermanentError("auth")
    with pytest.raises(LLMTechnicalError):
        ProviderLLM(perm, _cfg_llm(ds, tmp_path), sleep=lambda _: None).run("AG-18", "S", "s", {}, DiagnosticoOutput)
    assert len(llamadas) == 1


def test_J_error_persistente_misma_accion_no_bucle(ds, tmp_path, gt):
    sku = sku_de(gt, "ORIGEN_ERRONEO_CON_REGRESION")

    def siempre_igual_y_mal(o, p):
        o["golden_record"]["peso_kg"] = 0.5  # valor erróneo constante
        o["parches_erp"] = {"peso_kg": 0.5}
        o["requiere_parche_erp"] = True
        o["evidencia_por_atributo"]["peso_kg"] = "inventado"
        return o
    llm = LLMForzado(cur_fn=siempre_igual_y_mal)
    doc = correr(ds, tmp_path, [sku], llm=llm)
    caso = doc["casos"][0]
    assert caso["estado_caso"] in ("ESCALATED", "FAILED")
    assert caso["ciclos_remediacion"] <= 3
    assert ev_de(doc, sku)["veredicto"] == "FAIL"


def test_A12_agotamiento_termina_en_fail(ds, tmp_path, gt):
    sku = sku_de(gt, "FALLO_COMPUESTO_CASCADA")
    doc = correr(ds, tmp_path, [sku], llm=LLMForzado(diag_fn=lambda o, p: dict(SANO)))
    caso = doc["casos"][0]
    assert caso["estado_caso"] in ("FAILED", "ESCALATED")
    assert caso["ciclos_verificacion"] <= 3


def test_K_ground_truth_ausente_o_corrupto(ds, tmp_path, gt):
    sku = sku_de(gt, "SANO_CONSISTENTE")
    copia = tmp_path / "ds_copia"
    shutil.copytree(ds, copia)
    gtf = rutas(copia)["gt_file"]
    gtf.write_text(gtf.read_text().replace('"ACTIVO"', '"INACTIVO"', 1))  # corrupción
    doc = ejecutar_corrida(cfg(copia, tmp_path / "r1"), llm=OfflineForensicLLM(), skus=[sku], escribir_reporte=False)
    assert doc["evaluacion_externa"]["veredicto_global"] == "NO_VERIFICABLE"
    assert all(e["veredicto"] == "NO_VERIFICABLE" for e in doc["evaluacion_externa"]["casos"])
    gtf.unlink()
    doc2 = ejecutar_corrida(cfg(copia, tmp_path / "r2"), llm=OfflineForensicLLM(), skus=[sku], escribir_reporte=False)
    assert doc2["evaluacion_externa"]["veredicto_global"] == "NO_VERIFICABLE"


def test_L_reproducibilidad(ds, tmp_path, gt):
    skus = [sku_de(gt, e, 1) for e in ("FALLO_COMPUESTO_CASCADA", "REGLA_CONTRADICTORIA_SISTEMA_A_O_ETL", "SANO_CONSISTENTE")]
    d1 = correr(ds, tmp_path / "a", skus)
    d2 = correr(ds, tmp_path / "b", skus)

    def firma(d):
        return [(e["event_type"], e.get("agent_id"), e.get("node_id"), e.get("sku"), e["message"]) for e in d["eventos"]
                if e["event_type"] != "run_completed" and "hash" not in e["message"]]
    assert firma(d1) == firma(d2)
    assert [c["golden_record"] for c in d1["casos"]] == [c["golden_record"] for c in d2["casos"]]
    assert d1["run_id"] != d2["run_id"]


# --------------------------------------------------------------------------- persistencia A14/A15
def test_A14_A15_guardado_incremental_y_reanudacion(ds, tmp_path, gt):
    skus = [sku_de(gt, e) for e in ("ORIGEN_ERRONEO_CON_REGRESION", "SANO_CONSISTENTE", "DIVERGENCIA_CATALOGO_VS_LOGISTICA")]
    c = cfg(ds, tmp_path / "runs")

    def explota(sku, env):
        if sku == skus[1]:
            raise KeyboardInterrupt("caída simulada del proceso")
    with pytest.raises(KeyboardInterrupt):
        ejecutar_corrida(c, llm=OfflineForensicLLM(), skus=skus, antes_de_caso=explota, escribir_reporte=False)
    run_dir = next((tmp_path / "runs").iterdir())
    persistidos = sorted(p.stem for p in (run_dir / "cases").glob("*.json"))
    assert persistidos == [skus[0]]  # el caso terminado sobrevivió a la caída
    doc = ejecutar_corrida(c, llm=OfflineForensicLLM(), resume_run_id=run_dir.name, escribir_reporte=False)
    assert [x["sku"] for x in doc["casos"]] == skus
    assert len({x["case_id"] for x in doc["casos"]}) == 3
    seqs = [e["sequence"] for e in doc["eventos"]]
    assert seqs == sorted(seqs) and len(set(seqs)) == len(seqs)
    assert sum(1 for e in doc["eventos"] if e["event_type"] == "case_started" and e["sku"] == skus[0]) == 1


def test_error_tecnico_por_caso_no_se_marca_completado(ds, tmp_path, gt):
    skus = [sku_de(gt, "SANO_CONSISTENTE"), sku_de(gt, "SANO_CONSISTENTE", 1)]

    class Roto(OfflineForensicLLM):
        def diagnosticar(self, payload):
            if payload["dossier_observabilidad"]["sku"] == skus[0]:
                raise LLMTechnicalError("TRANSPORTE_AGOTADO")
            return super().diagnosticar(payload)
    doc = correr(ds, tmp_path, skus, llm=Roto())
    assert doc["casos"][0]["estado_caso"] == "ERROR_TECNICO"
    assert doc["casos"][1]["estado_caso"] == "COMPLETED"
    m = doc["evaluacion_externa"]["metricas"]
    assert m["tasa_fallos_tecnicos_llm"]["numerador"] == 1
    assert m["matriz_confusion"]["denominador_clasificacion"] == 1


def test_A16_A18_eventos_reales_y_sin_latencias_fabricadas(ds, tmp_path, gt):
    doc = correr(ds, tmp_path, [sku_de(gt, "FALLO_COMPUESTO_CASCADA")])
    el = [e["elapsed_ms"] for e in doc["eventos"]]
    assert el == sorted(el)
    for e in doc["eventos"]:
        assert e["timestamp"].endswith("Z")
    for c in doc["casos"]:
        for t in c["traza_agentes"]:
            if t.get("meta"):
                assert t["meta"]["prompt_tokens"] is None  # offline: no se inventan tokens


def test_metricas_denominador_cero_es_null():
    from kiilonova_v2.evaluator import metricas
    m = metricas([])
    assert m["precision"]["valor"] is None and m["recall"]["valor"] is None and m["f1"]["valor"] is None


def test_regresion_muestra_estratificada_completa(ds, tmp_path):
    doc = ejecutar_corrida(EngineConfig(dataset_dir=ds, output_dir=tmp_path / "s", mode="sample"),
                           llm=OfflineForensicLLM(), escribir_reporte=False)
    assert len(doc["casos"]) == 18
    assert set(doc["seleccion"]["distribucion_por_escenario"].values()) == {3}
    assert doc["evaluacion_externa"]["veredicto_global"] == "PASS"


def test_mutacion_evaluador_detecta_salida_alterada(ds, tmp_path, gt):
    """Mutation testing: alterar cualquier atributo del resultado congelado debe producir FAIL."""
    sku = sku_de(gt, "FALLO_COMPUESTO_CASCADA")
    doc = correr(ds, tmp_path, [sku])
    caso = doc["casos"][0]
    assert evaluar_caso(caso, gt[sku])["veredicto"] == "PASS"
    for attr, delta in (("peso_kg", 2.0), ("largo_cm", 1), ("piezas_por_empaque", 1)):
        mut = copy.deepcopy(caso)
        mut["golden_record"][attr] = mut["golden_record"][attr] + delta
        assert evaluar_caso(mut, gt[sku])["veredicto"] == "FAIL", attr
    mut = copy.deepcopy(caso)
    mut["snapshot_t48"]["6_sistema_logistico_wms"]["piezas_por_unidad_despacho"] = 1
    assert evaluar_caso(mut, gt[sku])["veredicto"] == "FAIL"
