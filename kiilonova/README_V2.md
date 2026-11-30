# KIILONOVA × LIVERPOOL — V2

Motor de remediación de datos maestros (MDM/PIM) con verificación independiente, más un centro de operaciones web que reproduce cada corrida evento por evento.

> **SIMULACIÓN / DATOS SINTÉTICOS.** Los nombres `LVP_*` son alias lógicos de demostración. Nada aquí representa datos ni sistemas internos de Liverpool. Ninguna fuente real está conectada.

Producción (demo): https://kiilonova-liverpool.vercel.app

## Estructura

```
kiilonova/
├── engine/                     Motor Python (sin Colab)
│   ├── kiilonova_v2/
│   │   ├── config.py           Configuración inmutable y contratos demo versionados
│   │   ├── dataset.py          Generador determinista (seed 42) · observaciones y Ground Truth separados
│   │   ├── environment.py      Servidor espejo / sandbox y herramientas con allowlist (AG-20, AG-21, AG-25)
│   │   ├── llm.py              LLM offline determinista + runner de proveedor con presupuestos separados
│   │   ├── prompts.py          Prompts para LLM real, sin la receta del generador
│   │   ├── policies.py         Políticas deterministas: integración, gobierno MDM, invariantes
│   │   ├── graph.py            LangGraph de 7 nodos + máquina de estados + detección de ciclos
│   │   ├── evaluator.py        Evaluador externo (único lector del Ground Truth) y métricas
│   │   ├── events.py           EventRecorder (contrato de eventos v2)
│   │   ├── persistence.py      Escrituras atómicas, JSONL append-only, checkpoints
│   │   ├── roles.py            Mapa de 33 roles con estado real
│   │   ├── reporting.py        Reporte HTML generado desde el JSON real
│   │   └── run.py              Orquestador de corrida (AG-01), reanudación
│   ├── tests/test_v2.py        25 pruebas: unitarias, integración, adversariales A–L y regresión
│   └── legacy/                 Archivo original V1 intacto
├── api/index.py                FastAPI: POST /api/runs, GET /api/health (función Python en Vercel)
├── web/                        React + TypeScript + Tailwind (centro de operaciones y modo VC)
├── docs/                       Auditoría, contrato de eventos y evidencia de ejecución
├── requirements.txt            Dependencias fijadas del motor/API
└── vercel.json
```

## Instalación y ejecución

Requisitos: Python 3.12 o superior y Node 20 o superior.

```bash
cd kiilonova
python -m venv .venv && source .venv/bin/activate
pip install -r engine/requirements-dev.txt
```

Pruebas (no requieren red ni API key):

```bash
cd engine && python -m pytest -vv
```

Corrida de muestra estratificada (18 SKU, LLM offline):

```bash
cd engine && python -m kiilonova_v2 --mode sample --skus-por-escenario 3
```

Corrida completa (300 SKU):

```bash
cd engine && python -m kiilonova_v2 --mode full --quiet
```

Reanudar una corrida interrumpida (rechaza la reanudación si cambió el dataset, el código, la configuración crítica o el modelo):

```bash
cd engine && python -m kiilonova_v2 --resume <run_id>
```

Con Groq (opcional; solo si hay clave y presupuesto):

```bash
export GROQ_API_KEY=...
cd engine && python -m kiilonova_v2 --llm groq --model openai/gpt-oss-120b
```

Requiere `pip install groq`. **No se ha ejecutado contra Groq en esta entrega.**

Salidas por corrida en `runs/<run_id>/`: `events.jsonl` (append-only), `cases/<sku>.json` (guardado atómico por caso), `checkpoint.json`, `resultados_v2.json` y `reporte_validacion_v2.html`.

Interfaz web en local:

```bash
uvicorn api.index:app --port 8000
```

```bash
cd web && npm ci && npm run dev
```

La marca se puede cambiar con `VITE_BRAND` (por ejemplo `VITE_BRAND="RETAIL MX"`).

## Qué está listo y qué no

Listo para demo:
- Motor V2 con evaluador externo, máquina de estados, idempotencia, detección de ciclos, persistencia incremental y reanudación.
- Batería adversarial A–L ejecutada: 25/25 PASS. Ver `docs/evidencia/pytest_resultados.txt`.
- Interfaz que reproduce solo eventos guardados, con 4 bases inicio → final, roles con estado real, métricas con denominadores, aprobación AG-31 y exportaciones.

No listo para producción:
- No hay conectores reales: ERP, PIM, OMS, WMS, OCR, SQL, Redis, Vault y PostgreSQL están NO CONECTADOS.
- El diagnóstico offline es un LLM simulado determinista. Su 100 % sobre datos sintéticos no mide la capacidad de un LLM real ni el desempeño en datos reales.
- La aprobación L3 se registra en el navegador. No existe despliegue productivo.
- La auditoría está encadenada por hash, pero vive en archivos editables: no es WORM.
- El aislamiento del Ground Truth es lógico, no criptográfico.
- Faltan casos ambiguos o ruidosos en el dataset y particiones de desarrollo, validación y holdout.
- Escenario lavadora/motocicleta (LVP-WM-24001): ESCENARIO FUTURO / NO IMPLEMENTADO.
- La API devuelve la corrida completa al terminar; no hay streaming SSE. Con un LLM real, cuyas corridas duran minutos, hará falta.
