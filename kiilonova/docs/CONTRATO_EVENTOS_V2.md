# Contrato de ejecución V2

Versión del documento de corrida: `kiilonova.run/2.0`. Versión de eventos: `kiilonova.events/2.0`.
Implementación de referencia: `engine/kiilonova_v2/events.py` (modelo Pydantic `Event`) y `run.py::_validar_documento`.

## Evento

| Campo | Tipo | Regla |
|---|---|---|
| schema_version | string | `kiilonova.events/2.0` |
| event_id | UUID | único |
| run_id | UUID | corrida |
| case_id | UUID o null | caso (un SKU) |
| sku | string o null | |
| sequence | int ≥ 1 | orden total, estrictamente creciente en la corrida |
| timestamp | ISO-8601 UTC con `Z` | reloj real |
| elapsed_ms | float ≥ 0 | reloj monotónico desde el inicio del proceso de la corrida; se reinicia en una reanudación |
| agent_id | `AG-NN` o null | rol que ejecutó la operación real |
| agent_name | string o null | `EVALUADOR EXTERNO` para el evaluador |
| node_id | string o null | nodo LangGraph registrado |
| event_type | enum | ver tipos |
| status | `info`, `running`, `ok`, `warning`, `failed`, `skipped` o `pending` | |
| message | string | descripción factual |
| input_refs / output_refs / evidence_refs | string[] | referencias estables (event_id de auditoría, bloque de diffs, `file:<sha256>`) |
| attempt | int | ciclo o intento |
| correlation_id | string o null | |
| metadata | object | detalle estructurado (diagnóstico, plan, verificación, etc.) |

Tipos: `run_created`, `case_started`, `file_received`, `file_parsed`, `plan_created`, `agent_configured`, `agent_started`, `agent_progress`, `agent_completed`, `agent_failed`, `agent_skipped`, `edge_activated`, `state_changed`, `validation_started`, `validation_passed`, `validation_failed`, `security_rejected`, `approval_required`, `approval_granted`, `approval_rejected`, `rollback_started`, `rollback_completed`, `evaluation_completed`, `case_completed`, `case_failed`, `run_completed`, `run_failed`.

Solo se emite un evento si el hecho ocurrió. `edge_activated.metadata` lleva `{from, to}` y `state_changed.metadata` lleva `{from, to, motivo}`.

## Máquina de estados por caso

`CREATED → OBSERVED → DIAGNOSED → PLAN_PROPOSED → PREVALIDATED → APPLIED_IN_SANDBOX → INDEPENDENTLY_VERIFIED → ANTI_REGRESSION_TESTED → COMPLETED`

Excepciones: `VERIFICATION_FAILED` (intermedio), `NEEDS_REDIAGNOSIS`, `NEEDS_HUMAN_APPROVAL` (diagnóstico INDETERMINADO), `ESCALATED` (ciclo de acción, prevalidación fallida, parche rechazado, integración no corregida), `FAILED` (ciclos agotados), `ERROR_TECNICO` (excepción capturada a nivel caso). `NO_VERIFICABLE` es un veredicto del evaluador externo, no un estado del motor.

## Acción de remediación

`action_id, case_id, action_type, target_system, target_record, attributes_changed, atributos_autorizados, before_hash, proposed_after_hash, parameters_hash, evidence_refs, approval_id, attempt_number, strategy_version, result, detalle, rollback_reference`.

Clave de idempotencia: `sha256(sku, tipo, parches)`. Firma anti-ciclo: `parameters_hash : sha256(feedback)`.

## Documento de corrida (`resultados_v2.json`)

Campos de nivel superior: `schema_version, event_schema_version, run_id, created_at, started_at, finished_at, duration_ms, execution_mode, naturaleza, entorno, motor, llm, dataset, seleccion, config, grafo{nodos_registrados, nodos_esperados, mermaid}, roles[33], skus, resultados_congelados_hash, resumen, casos[], evaluacion_externa{ground_truth, veredicto_global, casos[], metricas}, eventos[], aprobaciones, rollbacks, advertencias_y_limitaciones, conectividad`.

La API añade `descripcion_incidente`. La UI añade `aprobaciones_cliente` al exportar.

Estados de rol: `IMPLEMENTADO`, `NO_IMPLEMENTADO` o `NO_CONECTADO` (estático). Por corrida: `EJECUTADO`, `DISPONIBLE_NO_EJECUTADO` o `FALLIDO`.

Veredicto externo por caso: `PASS` solo si se cumplen a la vez detección, causa raíz (si aplica), atributos críticos, origen e integración en T+24, persistencia en T+48, anti-regresión (si aplica), seguridad, evidencia y estado `COMPLETED`. Si falta una condición crítica sin que haya un fallo explícito, el veredicto es `NO_VERIFICABLE`.

## Las 4 bases de la UI

| Base lógica | Capas |
|---|---|
| LVP_PRODUCT_MASTER | 1 ERP origen |
| LVP_INTEGRATION_HUB | 2 Sistema A, 3 Sistema B, 4 ETL |
| LVP_ECOMMERCE_CATALOG | 5 Catálogo |
| LVP_WAREHOUSE_WMS | 6 WMS |
| LVP_MDM_GOVERNANCE | Golden Records y políticas (destino de gobierno) |

"Inicio → final" cuenta los registros con discrepancia frente al Ground Truth en `snapshot_antes` y `snapshot_t48`, según `evaluacion_externa.casos[].bd_inicio_vs_gt` y `bd_final_vs_gt`.

## Replay

La UI reconstruye la actividad exclusivamente desde `eventos[]`. Un nodo solo se dibuja como visitado si existe su `edge_activated`. La velocidad de reproducción es configurable; los timestamps y los `elapsed_ms` mostrados son los originales.
