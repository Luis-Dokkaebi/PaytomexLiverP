"""Contratos Pydantic de salida de los agentes LLM (diagnóstico y curación)."""
from __future__ import annotations

from typing import Any, Dict, List, Literal

from pydantic import BaseModel, Field, field_validator

SistemaRaiz = Literal[
    "sistema_origen_erp",
    "sistema_a_transformacion",
    "sistema_b_integracion",
    "proceso_etl_posterior",
]
Escenario = Literal[
    "ORIGEN_ERRONEO_CON_REGRESION",
    "REGLA_CONTRADICTORIA_SISTEMA_A_O_ETL",
    "DIVERGENCIA_CATALOGO_VS_LOGISTICA",
    "BUCLE_SOBRESCRITURA_GOBERNANZA",
    "FALLO_COMPUESTO_CASCADA",
    "SANO_CONSISTENTE",
    "INDETERMINADO",
]
CausaRaiz = Literal[
    "sistema_origen_erp",
    "sistema_a_transformacion",
    "sistema_b_integracion",
    "proceso_etl_posterior",
    "MULTIPLE_CASCADA",
    "NINGUNA",
    "INDETERMINADA",
]


class DiagnosticoOutput(BaseModel):
    tiene_anomalia: bool
    escenario_detectado: Escenario
    causa_raiz_sistema: CausaRaiz
    sistemas_raiz_afectados: List[SistemaRaiz] = Field(default_factory=list)
    atributos_afectados: List[str] = Field(default_factory=list)
    reglas_o_fallos_identificados: List[str] = Field(default_factory=list)
    traza_causal: List[str] = Field(default_factory=list)
    evidencias_citadas: List[str] = Field(default_factory=list)
    confianza: float = Field(default=0.5, ge=0.0, le=1.0)

    @field_validator("sistemas_raiz_afectados")
    @classmethod
    def deduplicar(cls, v: List[str]) -> List[str]:
        return list(dict.fromkeys(v))


class GoldenRecord(BaseModel):
    categoria: str = Field(min_length=2)
    peso_kg: float = Field(gt=0)
    largo_cm: int = Field(gt=0)
    ancho_cm: int = Field(gt=0)
    alto_cm: int = Field(gt=0)
    piezas_por_empaque: int = Field(gt=0)
    estado: Literal["ACTIVO", "INACTIVO", "BLOQUEADO_REVISION"] = "ACTIVO"

    @field_validator("peso_kg")
    @classmethod
    def redondear(cls, v: float) -> float:
        return round(float(v), 2)


class CuracionOutput(BaseModel):
    golden_record: GoldenRecord
    requiere_parche_erp: bool
    parches_erp: Dict[str, Any] = Field(default_factory=dict)
    evidencia_por_atributo: Dict[str, str] = Field(default_factory=dict)
    justificacion_calidad: str
