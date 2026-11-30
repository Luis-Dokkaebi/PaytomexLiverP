"""Configuración explícita e inmutable del motor KIILONOVA V2.

No hay variables globales mutables de configuración: todo pasa por EngineConfig.
Las constantes de contrato (allowlists, enums, rangos) son contratos DEMO versionados,
no estándares reales de Liverpool.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict, FrozenSet, Tuple

ENGINE_VERSION = "2.0.0"
DATASET_SCHEMA_VERSION = "v3.0-cascada-4capas"
GROUND_TRUTH_SCHEMA_VERSION = "kiilonova.gt/1.0"
EVENT_SCHEMA_VERSION = "kiilonova.events/2.0"
RUN_SCHEMA_VERSION = "kiilonova.run/2.0"

# ---------------------------------------------------------------------------
# Contratos demo de integración (allowlists). Versionados aquí; no son de Liverpool.
# ---------------------------------------------------------------------------
CONTRATOS_VERSION = "contratos-demo/2026.11"
REGLA_STD_SYS_A = "RULE_STD_NORMALIZE_V2"
SCHEMA_STD_SYS_B = "v2.4-unified"
JOB_STD_ETL = "NIGHTLY_SYNC_JOB_01"

ALLOWLIST_SYS_A: FrozenSet[str] = frozenset({REGLA_STD_SYS_A})
ALLOWLIST_SYS_B: FrozenSet[str] = frozenset({SCHEMA_STD_SYS_B})
ALLOWLIST_ETL: FrozenSet[str] = frozenset({JOB_STD_ETL})

POLITICA_SURVIVORSHIP = "MDM_CURATED_WINS_OVER_LEGACY_BATCH"
SOURCE_OF_TRUTH = "MDM_GOLDEN_RECORD"

# Contrato de datos de producto (demo): categorías válidas y rango físico plausible.
CONTRATO_CATEGORIAS: Dict[str, Tuple[float, float]] = {
    "Electrónica": (0.4, 5.0),
    "Herramientas": (1.0, 18.0),
    "Hogar y Cocina": (0.5, 12.0),
    "Textil Industrial": (0.4, 8.0),
    "Químicos y Limpieza": (1.0, 25.0),
}
CATEGORIA_PLACEHOLDER = "Sin Clasificar"
ESTADOS_VALIDOS: FrozenSet[str] = frozenset({"ACTIVO", "INACTIVO", "BLOQUEADO_REVISION"})
RANGO_DIMENSION_CM = (1, 150)
RANGO_PIEZAS = (1, 1000)
DIVISOR_VOLUMETRICO = 5000.0

# Factores de conversión de unidades conocidos (conocimiento general de forense de datos,
# no firma del generador): se usan para explicar razones observadas entre valores.
FACTORES_UNIDAD_PESO = {"lb_registrada_como_kg": 2.20462, "g_registrado_como_kg": 1000.0}
FACTORES_ESCALA_DIMENSION = {"cm_a_mm_duplicado": 10.0, "cm_a_m_invertido": 0.01}

# Atributos que la herramienta de curación de ERP puede tocar (allowlist de escritura).
CAMPOS_ESCRITURA_ERP: FrozenSet[str] = frozenset(
    {"categoria", "peso_kg", "largo_cm", "ancho_cm", "alto_cm", "piezas_por_empaque", "estado"}
)

# Niveles de permiso: política real aplicada por las herramientas.
NIVELES_PERMISO = {
    "L0": "lectura",
    "L1": "análisis y propuesta",
    "L2": "cambios en sandbox",
    "L3": "cambio productivo con aprobación humana y controles",
    "L4": "automatización productiva restringida",
}
NIVEL_MAXIMO_DEMO = "L2"


@dataclass(frozen=True)
class EngineConfig:
    dataset_dir: Path
    output_dir: Path
    seed: int = 42
    sample_seed: int = 4242
    mode: str = "sample"  # sample | full | test
    skus_por_escenario: int = 3
    llm_provider: str = "offline"  # offline | groq
    model_id: str = "openai/gpt-oss-120b"
    auditar_sanos_con_llm: bool = True
    max_ciclos_verificacion: int = 3
    max_transport_retries: int = 3
    max_rate_limit_retries: int = 4
    max_schema_retries: int = 2
    llm_timeout_s: float = 60.0
    max_llm_calls_por_sku: int = 12
    max_llm_calls_por_corrida: int = 2000
    circuit_breaker_fallos: int = 5

    def fingerprint_critico(self, dataset_checksum: str) -> str:
        """Huella de lo que hace incompatible una reanudación."""
        critico = {
            "engine": ENGINE_VERSION,
            "dataset_checksum": dataset_checksum,
            "seed": self.seed,
            "sample_seed": self.sample_seed,
            "mode": self.mode,
            "skus_por_escenario": self.skus_por_escenario,
            "llm_provider": self.llm_provider,
            "model_id": self.model_id,
            "max_ciclos_verificacion": self.max_ciclos_verificacion,
            "contratos": CONTRATOS_VERSION,
        }
        return hashlib.sha256(json.dumps(critico, sort_keys=True).encode()).hexdigest()[:16]

    def to_public_dict(self) -> dict:
        d = asdict(self)
        d["dataset_dir"] = str(self.dataset_dir.name)  # nunca rutas absolutas en artefactos
        d["output_dir"] = str(self.output_dir.name)
        return d
