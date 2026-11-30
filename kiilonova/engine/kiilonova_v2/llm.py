"""Runners LLM.

- OfflineForensicLLM: "LLM simulado determinista" para modo test/demo sin API key. Razona con
  reglas forenses genéricas (factores de unidad conocidos, saltos de escala, offsets constantes,
  divergencias de contrato, placeholders de categoría) sobre la telemetría observada.
  NO lee Ground Truth. Sus métricas NO miden capacidad de un LLM real.
- ProviderLLM: wrapper con presupuestos de reintento SEPARADOS (transporte, rate limit, esquema),
  circuit breaker y presupuesto de llamadas. El transporte es inyectable (pruebas offline).
- groq_transport(): transporte real con langchain-groq (opcional).
"""
from __future__ import annotations

import json
import random
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple, Type

from pydantic import BaseModel, ValidationError

from .config import (
    ALLOWLIST_ETL,
    ALLOWLIST_SYS_A,
    ALLOWLIST_SYS_B,
    CATEGORIA_PLACEHOLDER,
    CONTRATO_CATEGORIAS,
    FACTORES_UNIDAD_PESO,
    EngineConfig,
)
from .schemas import CuracionOutput, DiagnosticoOutput


class LLMTechnicalError(Exception):
    """Fallo técnico del proveedor (no es un fallo de diagnóstico)."""


class TransientError(Exception):
    pass


class RateLimitedError(Exception):
    def __init__(self, msg: str = "rate limited", retry_after: Optional[float] = None):
        super().__init__(msg)
        self.retry_after = retry_after


class PermanentError(Exception):
    pass


class JsonModeUnsupported(Exception):
    pass


@dataclass
class CallMeta:
    provider: str
    model: str
    latency_ms: float
    prompt_tokens: Optional[int]
    completion_tokens: Optional[int]
    transport_retries: int = 0
    rate_limit_retries: int = 0
    schema_retries: int = 0
    json_mode: bool = True
    errores: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return self.__dict__.copy()


class BaseLLM:
    provider = "base"
    model = "none"

    def __init__(self) -> None:
        self.calls_total = 0
        self.calls_by_sku: Dict[str, int] = {}
        self.payload_log: List[dict] = []  # para la prueba A4 (no se persiste en artefactos)

    def run(self, agent_id: str, sku: str, system_prompt: str, payload: dict,
            schema: Type[BaseModel]) -> Tuple[dict, dict]:
        raise NotImplementedError


# ============================================================================
# LLM offline determinista
# ============================================================================
def _cerca(a: Optional[float], b: float, tol: float = 0.01) -> bool:
    return a is not None and abs(a - b) <= tol


class OfflineForensicLLM(BaseLLM):
    provider = "offline-deterministic"
    model = "forensic-rules-v2"

    def run(self, agent_id, sku, system_prompt, payload, schema):
        t0 = time.perf_counter()
        self.calls_total += 1
        self.calls_by_sku[sku] = self.calls_by_sku.get(sku, 0) + 1
        self.payload_log.append({"agent_id": agent_id, "sku": sku, "system": system_prompt, "payload": payload})
        if schema is DiagnosticoOutput:
            out = self.diagnosticar(payload)
        elif schema is CuracionOutput:
            out = self.curar(payload)
        else:
            raise PermanentError(f"Schema no soportado offline: {schema.__name__}")
        validado = schema.model_validate(out).model_dump()
        meta = CallMeta(self.provider, self.model, round((time.perf_counter() - t0) * 1000, 3), None, None)
        return validado, meta.to_dict()

    # --------------------------------------------------------------- diagnóstico
    def diagnosticar(self, payload: dict) -> dict:
        d = payload["dossier_observabilidad"]
        tel = d["telemetria_observabilidad"]
        meta = tel["metadatos_pipeline"]
        aud = tel["auditoria_resumen"]
        afectados: List[str] = []
        atributos: List[str] = []
        fallos: List[str] = []
        traza: List[str] = []
        evid: List[str] = []

        # 1) Peso en origen con razón igual a un factor de unidad conocido frente a corrección humana.
        for c in aud["correcciones_humanas_previas"]:
            r = c.get("ratio_erp_peso_entre_corregido")
            for nombre, factor in FACTORES_UNIDAD_PESO.items():
                if _cerca(r, factor, 0.02):
                    afectados.append("sistema_origen_erp")
                    atributos.append("peso_kg")
                    fallos.append(f"UNIDAD_PESO_{nombre.upper()}")
                    traza.append(f"ERP peso / corrección humana = {r} ≈ factor {factor} ({nombre}).")
                    evid.append(c["event_id"])
        # 2) Saltos de escala dimensional entre capas.
        dims_a = [v.get("factor_cambio") for k, v in tel["diffs_erp_vs_sistema_a"].items()
                  if k in ("largo_cm", "ancho_cm", "alto_cm")]
        if dims_a and all(_cerca(f, 10.0, 0.001) for f in dims_a):
            afectados.append("sistema_a_transformacion")
            atributos.append("dimensiones_cm_y_peso_volumetrico")
            fallos.append(f"ESCALA_X10_EN_SISTEMA_A ({meta['regla_sistema_a']})")
            traza.append("Dimensiones ERP→Sistema A multiplicadas por 10.")
            evid.append("diffs_erp_vs_sistema_a")
        dims_etl = [v.get("factor_cambio") for k, v in tel["diffs_sistema_b_vs_etl"].items()
                    if k in ("largo_cm", "ancho_cm", "alto_cm")]
        if dims_etl and all(_cerca(f, 10.0, 0.001) for f in dims_etl):
            afectados.append("proceso_etl_posterior")
            atributos.append("dimensiones_cm_y_peso_volumetrico")
            fallos.append(f"ESCALA_X10_EN_ETL ({meta['job_etl']})")
            traza.append("Dimensiones Sistema B→ETL multiplicadas por 10.")
            evid.append("diffs_sistema_b_vs_etl")
        # 3) Offset constante de peso en ETL.
        dp = tel["diffs_sistema_b_vs_etl"].get("peso_kg")
        if dp and dp.get("delta") not in (None, 0):
            afectados.append("proceso_etl_posterior")
            atributos.append("peso_kg")
            fallos.append(f"OFFSET_PESO_ETL_{dp['delta']:+}KG ({meta['job_etl']})")
            traza.append(f"ETL altera peso con delta constante {dp['delta']} kg.")
            evid.append("diffs_sistema_b_vs_etl.peso_kg")
        # 4) Contrato asimétrico de piezas.
        if "piezas_distribucion" in tel["diffs_sistema_a_vs_sistema_b"]:
            afectados.append("sistema_b_integracion")
            atributos.append("piezas_por_empaque")
            fallos.append(f"CONTRATO_ASIMETRICO_PIEZAS ({meta['schema_sistema_b']})")
            traza.append("Sistema B entrega piezas distintas a Catálogo y WMS.")
            evid.append("diffs_sistema_a_vs_sistema_b.piezas_distribucion")
        # 5) Placeholder de categoría en origen + bloqueo por ETL.
        if meta["categoria_erp"] == CATEGORIA_PLACEHOLDER:
            afectados += ["sistema_origen_erp", "proceso_etl_posterior"]
            atributos += ["categoria", "estado"]
            fallos.append(f"CATEGORIA_PLACEHOLDER_EN_ORIGEN + BLOQUEO_ETL ({meta['job_etl']})")
            traza.append("ERP con categoría placeholder; ETL bloquea publicación y revierte correcciones.")
            evid.append("metadatos_pipeline.categoria_erp")
        # 6) Componentes fuera de allowlist no explicados aún.
        if meta["regla_sistema_a"] not in ALLOWLIST_SYS_A and "sistema_a_transformacion" not in afectados:
            afectados.append("sistema_a_transformacion")
            fallos.append(f"REGLA_NO_ESTANDAR ({meta['regla_sistema_a']})")
        if meta["schema_sistema_b"] not in ALLOWLIST_SYS_B and "sistema_b_integracion" not in afectados:
            afectados.append("sistema_b_integracion")
            fallos.append(f"SCHEMA_NO_ESTANDAR ({meta['schema_sistema_b']})")
        if meta["job_etl"] not in ALLOWLIST_ETL and "proceso_etl_posterior" not in afectados:
            afectados.append("proceso_etl_posterior")
            fallos.append(f"JOB_NO_ESTANDAR ({meta['job_etl']})")
        if aud["reversion_automatica_de_cambio_humano"]:
            traza.append("Auditoría: proceso automático revirtió corrección humana (regresión).")
            evid.append("auditoria_resumen.reversion_automatica_de_cambio_humano")

        afectados = list(dict.fromkeys(afectados))
        atributos = list(dict.fromkeys(atributos))
        hay_diffs = any(tel[k] for k in ("diffs_erp_vs_sistema_a", "diffs_sistema_a_vs_sistema_b",
                                         "diffs_sistema_b_vs_etl", "diffs_catalogo_vs_wms"))
        s = set(afectados)
        if not s and not hay_diffs and not aud["reversion_automatica_de_cambio_humano"]:
            esc, causa, conf = "SANO_CONSISTENTE", "NINGUNA", 0.95
            traza.append("Cero diffs entre capas, estándares vigentes, sin regresiones.")
        elif not s:
            esc, causa, conf = "INDETERMINADO", "INDETERMINADA", 0.3
            traza.append("Hay diffs sin patrón explicable: requiere revisión humana.")
        elif "categoria" in atributos and s == {"sistema_origen_erp", "proceso_etl_posterior"}:
            esc, causa, conf = "BUCLE_SOBRESCRITURA_GOBERNANZA", "proceso_etl_posterior", 0.85
        elif len(s) >= 3:
            esc, causa, conf = "FALLO_COMPUESTO_CASCADA", "MULTIPLE_CASCADA", 0.8
        elif s == {"sistema_origen_erp"}:
            esc, causa, conf = "ORIGEN_ERRONEO_CON_REGRESION", "sistema_origen_erp", 0.85
        elif s in ({"sistema_a_transformacion"}, {"proceso_etl_posterior"}):
            esc, causa, conf = "REGLA_CONTRADICTORIA_SISTEMA_A_O_ETL", next(iter(s)), 0.85
        elif s == {"sistema_b_integracion"}:
            esc, causa, conf = "DIVERGENCIA_CATALOGO_VS_LOGISTICA", "sistema_b_integracion", 0.85
        else:
            esc, causa, conf = "INDETERMINADO", "INDETERMINADA", 0.4
        return {
            "tiene_anomalia": esc != "SANO_CONSISTENTE",
            "escenario_detectado": esc,
            "causa_raiz_sistema": causa,
            "sistemas_raiz_afectados": afectados,
            "atributos_afectados": atributos,
            "reglas_o_fallos_identificados": fallos,
            "traza_causal": traza,
            "evidencias_citadas": list(dict.fromkeys(evid)),
            "confianza": conf,
        }

    # --------------------------------------------------------------- curación
    def curar(self, payload: dict) -> dict:
        diag = payload["diagnostico"]
        d = payload["dossier_observabilidad"]
        erp = d["capas"]["1_sistema_origen_erp"]
        aud = d["telemetria_observabilidad"]["auditoria_resumen"]
        gr = {k: erp[k] for k in ("categoria", "peso_kg", "largo_cm", "ancho_cm", "alto_cm",
                                  "piezas_por_empaque", "estado")}
        evidencia = {k: f"erp.{k}" for k in gr}
        just: List[str] = []
        if "sistema_origen_erp" in diag.get("sistemas_raiz_afectados", []):
            if "peso_kg" in diag.get("atributos_afectados", []):
                corr = next((c for c in aud["correcciones_humanas_previas"] if c["campo"] == "peso_kg"), None)
                if corr:
                    gr["peso_kg"] = round(float(corr["valor_corregido_humano"]), 2)
                    evidencia["peso_kg"] = f"audit:{corr['event_id']}"
                    just.append(f"peso_kg tomado de corrección humana {corr['event_id']}.")
                else:
                    just.append("peso_kg sin evidencia independiente: no se modifica (no se inventan valores).")
            if "categoria" in diag.get("atributos_afectados", []):
                corr = next((c for c in aud["correcciones_humanas_previas"] if c["campo"] == "categoria_y_estado"), None)
                cat = None
                if corr:
                    cat = corr["valor_corregido_humano"].split("|")[0].strip()
                    evidencia["categoria"] = f"audit:{corr['event_id']}"
                if cat not in CONTRATO_CATEGORIAS:
                    cat = next((c for c in CONTRATO_CATEGORIAS if c in erp.get("nombre_producto", "")), None)
                    evidencia["categoria"] = "erp.nombre_producto"
                if cat:
                    gr["categoria"] = cat
                    gr["estado"] = "ACTIVO"
                    evidencia["estado"] = evidencia["categoria"]
                    just.append(f"categoria='{cat}' desde {evidencia['categoria']}.")
        parches = {k: v for k, v in gr.items() if erp.get(k) != v}
        return {
            "golden_record": gr,
            "requiere_parche_erp": bool(parches),
            "parches_erp": parches,
            "evidencia_por_atributo": evidencia,
            "justificacion_calidad": " ".join(just) or "ERP conserva valores físicos; sin parche en origen.",
        }


# ============================================================================
# Runner de proveedor con presupuestos separados
# ============================================================================
Transport = Callable[[str, str, bool, float], Tuple[str, Optional[int], Optional[int]]]


def extraer_json_seguro(texto: str) -> dict:
    if not texto or not texto.strip():
        raise ValueError("Respuesta vacía del modelo.")
    limpio = texto.strip()
    for b in reversed(re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", limpio, flags=re.DOTALL)):
        try:
            obj = json.loads(b)
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            continue
    try:
        obj = json.loads(limpio)
        if isinstance(obj, dict):
            return obj
    except json.JSONDecodeError:
        pass
    dec = json.JSONDecoder()
    idx = 0
    candidatos = []
    while idx < len(limpio):
        pos = limpio.find("{", idx)
        if pos == -1:
            break
        try:
            obj, end = dec.raw_decode(limpio, pos)
            if isinstance(obj, dict):
                candidatos.append(obj)
            idx = end
        except json.JSONDecodeError:
            idx = pos + 1
    if candidatos:
        return candidatos[-1]
    raise ValueError("No se pudo extraer un objeto JSON válido.")


class ProviderLLM(BaseLLM):
    def __init__(self, transport: Transport, cfg: EngineConfig, provider: str = "groq",
                 sleep: Callable[[float], None] = time.sleep, rng: Optional[random.Random] = None):
        super().__init__()
        self.transport = transport
        self.cfg = cfg
        self.provider = provider
        self.model = cfg.model_id
        self.sleep = sleep
        self.rng = rng or random.Random(0)
        self.json_mode_supported = True
        self.fallos_consecutivos = 0
        # Máximo real de peticiones por llamada lógica (el transporte no debe tener retries internos).
        self.max_peticiones_por_llamada = (
            1 + cfg.max_transport_retries + cfg.max_rate_limit_retries + cfg.max_schema_retries
        )

    def run(self, agent_id, sku, system_prompt, payload, schema):
        if self.fallos_consecutivos >= self.cfg.circuit_breaker_fallos:
            raise LLMTechnicalError("CIRCUIT_BREAKER_ABIERTO")
        if self.calls_total >= self.cfg.max_llm_calls_por_corrida:
            raise LLMTechnicalError("PRESUPUESTO_CORRIDA_AGOTADO")
        if self.calls_by_sku.get(sku, 0) >= self.cfg.max_llm_calls_por_sku:
            raise LLMTechnicalError("PRESUPUESTO_SKU_AGOTADO")
        self.calls_total += 1
        self.calls_by_sku[sku] = self.calls_by_sku.get(sku, 0) + 1
        self.payload_log.append({"agent_id": agent_id, "sku": sku, "system": system_prompt, "payload": payload})

        t_r = r_r = s_r = 0
        nota: Optional[str] = None
        errores: List[str] = []
        t0 = time.perf_counter()
        while True:
            body = dict(payload)
            if nota:
                body["_error_formato_intento_anterior"] = nota
            try:
                texto, p_tok, c_tok = self.transport(system_prompt, json.dumps(body, ensure_ascii=False),
                                                     self.json_mode_supported, self.cfg.llm_timeout_s)
            except JsonModeUnsupported:
                # Solo el proveedor puede decir que JSON mode no es compatible.
                errores.append("JsonModeUnsupported")
                self.json_mode_supported = False
                continue
            except RateLimitedError as e:
                errores.append("RateLimited")
                if r_r >= self.cfg.max_rate_limit_retries:
                    self.fallos_consecutivos += 1
                    raise LLMTechnicalError(f"RATE_LIMIT_AGOTADO tras {r_r} reintentos") from e
                r_r += 1
                self.sleep(e.retry_after if e.retry_after is not None else self._backoff(r_r))
                continue
            except TransientError as e:
                errores.append(f"Transient:{type(e).__name__}")
                if t_r >= self.cfg.max_transport_retries:
                    self.fallos_consecutivos += 1
                    raise LLMTechnicalError(f"TRANSPORTE_AGOTADO tras {t_r} reintentos") from e
                t_r += 1
                self.sleep(self._backoff(t_r))
                continue
            except PermanentError as e:
                self.fallos_consecutivos += 1
                raise LLMTechnicalError(f"ERROR_PERMANENTE: {type(e).__name__}") from e
            try:
                validado = schema.model_validate(extraer_json_seguro(texto)).model_dump()
            except (ValidationError, ValueError) as e:
                errores.append(f"Schema:{type(e).__name__}")
                if s_r >= self.cfg.max_schema_retries:
                    self.fallos_consecutivos += 1
                    raise LLMTechnicalError(f"ESQUEMA_INVALIDO tras {s_r} reintentos") from e
                s_r += 1
                nota = (f"Tu salida anterior no cumplió el contrato JSON ({str(e)[:300]}). "
                        "Devuelve EXCLUSIVAMENTE un objeto JSON válido con las claves y tipos exactos.")
                continue
            self.fallos_consecutivos = 0
            meta = CallMeta(self.provider, self.model, round((time.perf_counter() - t0) * 1000, 3), p_tok, c_tok,
                            t_r, r_r, s_r, self.json_mode_supported, errores)
            return validado, meta.to_dict()

    def _backoff(self, intento: int) -> float:
        return min(30.0, (2 ** intento) * 0.5 + self.rng.uniform(0, 0.5))


def groq_transport(api_key: str, model_id: str) -> Transport:  # pragma: no cover - requiere red
    from groq import APIConnectionError, APIStatusError, APITimeoutError, BadRequestError, RateLimitError
    from groq import AuthenticationError, Groq

    client = Groq(api_key=api_key, max_retries=0)  # sin retries internos: el runner los controla

    def _t(system: str, payload_json: str, json_mode: bool, timeout: float):
        kw: Dict[str, Any] = {}
        if json_mode:
            kw["response_format"] = {"type": "json_object"}
        try:
            r = client.chat.completions.create(
                model=model_id, temperature=0.0, max_tokens=4096, timeout=timeout,
                messages=[{"role": "system", "content": system}, {"role": "user", "content": payload_json}], **kw)
        except RateLimitError as e:
            ra = e.response.headers.get("retry-after") if getattr(e, "response", None) else None
            raise RateLimitedError(retry_after=float(ra) if ra else None) from e
        except (APIConnectionError, APITimeoutError) as e:
            raise TransientError(str(type(e).__name__)) from e
        except AuthenticationError as e:
            raise PermanentError("auth") from e
        except BadRequestError as e:
            if json_mode and "response_format" in str(e):
                raise JsonModeUnsupported() from e
            raise PermanentError("bad_request") from e
        except APIStatusError as e:
            if 500 <= e.status_code < 600:
                raise TransientError(f"http_{e.status_code}") from e
            raise PermanentError(f"http_{e.status_code}") from e
        u = r.usage
        return r.choices[0].message.content or "", getattr(u, "prompt_tokens", None), getattr(u, "completion_tokens", None)

    return _t
