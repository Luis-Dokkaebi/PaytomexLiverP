"""CLI: python -m kiilonova_v2 [opciones]"""
from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path

from .config import EngineConfig


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="kiilonova_v2", description="Motor de remediación MDM/PIM KIILONOVA V2")
    p.add_argument("--dataset-dir", type=Path, default=Path("dataset_mdm_300"))
    p.add_argument("--output-dir", type=Path, default=Path("runs"))
    p.add_argument("--mode", choices=["sample", "full", "test"], default="sample")
    p.add_argument("--skus-por-escenario", type=int, default=3)
    p.add_argument("--llm", choices=["offline", "groq"], default="offline")
    p.add_argument("--model", default="openai/gpt-oss-120b")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--sample-seed", type=int, default=4242)
    p.add_argument("--max-ciclos", type=int, default=3)
    p.add_argument("--resume", metavar="RUN_ID")
    p.add_argument("--quiet", action="store_true")
    a = p.parse_args(argv)
    logging.basicConfig(level=logging.WARNING if a.quiet else logging.INFO,
                        format='{"ts":"%(asctime)s","lvl":"%(levelname)s","msg":"%(message)s"}')
    cfg = EngineConfig(dataset_dir=a.dataset_dir, output_dir=a.output_dir, mode=a.mode,
                       skus_por_escenario=a.skus_por_escenario, llm_provider=a.llm, model_id=a.model,
                       seed=a.seed, sample_seed=a.sample_seed, max_ciclos_verificacion=a.max_ciclos)
    from .run import ejecutar_corrida

    def imprimir(ev: dict) -> None:
        if not a.quiet:
            print(f"{ev['elapsed_ms']/1000:8.3f}s  {(ev.get('agent_id') or ev.get('agent_name') or '·'):<18} "
                  f"{(ev.get('sku') or ''):<9} {ev['message']}")

    doc = ejecutar_corrida(cfg, on_event=imprimir, resume_run_id=a.resume)
    out = cfg.output_dir / doc["run_id"]
    print(json.dumps({"run_id": doc["run_id"], "veredicto_externo": doc["evaluacion_externa"]["veredicto_global"],
                      "resumen": doc["resumen"], "resultados": str(out / "resultados_v2.json"),
                      "reporte": str(out / "reporte_validacion_v2.html")}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
