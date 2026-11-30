"""API HTTP del motor KIILONOVA V2 (FastAPI). En Vercel corre como función Python.

POST /api/runs   ejecuta una corrida REAL del motor (LLM offline determinista) y devuelve el JSON completo.
GET  /api/health estado y versión.
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from typing import List, Literal, Optional

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "engine"))

from fastapi import FastAPI, HTTPException  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

from kiilonova_v2.config import ENGINE_VERSION, EngineConfig  # noqa: E402
from kiilonova_v2.run import ejecutar_corrida  # noqa: E402

TMP = Path(os.environ.get("KIILONOVA_TMP", tempfile.gettempdir())) / "kiilonova"

app = FastAPI(title="KIILONOVA V2 API", version=ENGINE_VERSION)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET", "POST"], allow_headers=["*"])


class ArchivoCliente(BaseModel):
    nombre: str = Field(max_length=200)
    tamano: int = Field(ge=0)
    tipo: str = Field(default="", max_length=100)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class RunRequest(BaseModel):
    skus_por_escenario: int = Field(default=3, ge=1, le=5)
    archivos: List[ArchivoCliente] = Field(default_factory=list, max_length=20)
    descripcion: Optional[str] = Field(default=None, max_length=2000)
    llm: Literal["offline"] = "offline"


@app.get("/api/health")
def health() -> dict:
    return {"ok": True, "engine_version": ENGINE_VERSION, "llm_disponible": ["offline"],
            "groq_configurado": bool(os.environ.get("GROQ_API_KEY")), "naturaleza": "SIMULACIÓN / DATOS SINTÉTICOS"}


@app.post("/api/runs")
def crear_corrida(req: RunRequest) -> dict:
    cfg = EngineConfig(dataset_dir=TMP / "dataset", output_dir=TMP / "runs", mode="sample",
                       skus_por_escenario=req.skus_por_escenario, llm_provider=req.llm)
    try:
        doc = ejecutar_corrida(cfg, archivos_cliente=[a.model_dump() for a in req.archivos], escribir_reporte=False)
    except Exception as e:  # pragma: no cover
        raise HTTPException(status_code=500, detail=f"{type(e).__name__}: {str(e)[:300]}") from e
    doc["descripcion_incidente"] = req.descripcion
    return doc
