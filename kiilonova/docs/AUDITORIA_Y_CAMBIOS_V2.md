# Auditoría y cambios V2

Fuente auditada: `engine/legacy/kiilonova_liverpool_v1_original.py` (2321 líneas, export de Colab). Se conserva intacto.
Las referencias de línea apuntan a ese archivo. La columna Prueba nombra el test de `engine/tests/test_v2.py` que demuestra el cambio. Resultados completos en `docs/evidencia/pytest_resultados.txt` (25/25 PASS).

| # | Hallazgo | Evidencia exacta (V1) | Severidad | Cambio V2 | Prueba | Resultado |
|---|---|---|---|---|---|---|
| 1 | Script no ejecutable fuera de Colab | L10 `!pip install …`; L64 `google.colab.userdata`; L69 `getpass` | Alta | Paquete `kiilonova_v2` con CLI `python -m kiilonova_v2`, `requirements.txt` fijado, sin magia de notebook | `test_A1_A2_corre_offline_sin_api_key` | PASS |
| 2 | Ground Truth en el mismo archivo maestro que el entorno podía leer | L432-464 `dataset_completo_con_ground_truth` con `_ground_truth_evaluacion`; L2201 lo carga el flujo principal | Crítica | `observaciones/` y `ground_truth/` separados; GT con versión, checksum y manifiesto; solo `evaluator.py` y el muestreo del experimentador lo abren | `test_A4_ground_truth_no_llega_al_agente` | PASS |
| 3 | El prompt de diagnóstico revelaba la receta del generador | L1308-1322: ratio 2.2046, ×10, +2.0 kg, "Sin Clasificar" | Crítica | `prompts.py` describe contrato y taxonomía sin factores ni firmas. El LLM offline usa conocimiento forense genérico (tabla de factores de unidad) | `test_A4…` (payloads) | PASS |
| 4 | Verificador usa el Golden Record propuesto como oráculo | L1735, L1745 `_verificar_coincidencia_6_capas(snap, gr)` con `gr` del agente | Crítica | El veredicto interno se rotula "consistencia + invariantes, no verdad". Se añaden invariantes de negocio independientes y la evaluación externa contra GT decide | `test_C`, `test_D` | PASS |
| 5 | Evaluador externo sin rechazo de NO_VERIFICABLE | L1851-1886: no valida GT ni su integridad | Alta | `cargar_ground_truth` verifica sha256, versión y checksum del dataset; si falla, NO_VERIFICABLE | `test_K_ground_truth_ausente_o_corrupto` | PASS |
| 6 | Reintento ciego de remediación | L1806-1813 `reintentar_remediacion` sin exigir evidencia nueva | Alta | Firma de acción (hash de parámetros + hash de evidencia). Una repetición escala; los ciclos tienen límite y terminan en FAILED/ESCALATED | `test_J_…`, `test_A12_…` | PASS |
| 7 | Contador de intentos compartido entre tipos de error; desactiva JSON mode ante error de esquema | L706 `for intento in range(5)`; L748-749 `usar_json_mode = False` por ValidationError | Alta | `ProviderLLM`: presupuestos separados (transporte, rate limit, esquema), respeta Retry-After, no reintenta errores permanentes, JSON mode solo se apaga si el proveedor lo declara incompatible, circuit breaker y presupuesto de llamadas por SKU y por corrida | `test_I_…`, `test_A13_…`, `test_rate_limit_…` | PASS |
| 8 | Retries de ChatGroq sumados a un bucle externo sin máximo real | L669/L677 `max_retries=2` más el bucle de 5 de L706 | Media | El transporte Groq usa `max_retries=0`. El máximo real por llamada lógica es `1 + transporte + rate_limit + esquema` | revisión de código | — |
| 9 | Latencias fabricadas | L1566 `latency_ms: 0.1`; L1612 `0.0`; L1799 `0.6` | Alta | Todas las latencias se miden con `perf_counter`. Los tokens son `null` cuando el proveedor no los reporta | `test_A16_A18_…` | PASS |
| 10 | Agentes 3 y 4 controlados por LLM, incluida `bloquear_sobrescritura_legacy` | L1665, L1698; L616 `bloquear_sobrescritura_legacy: bool` | Alta | `policies.plan_integracion` y `policies.politica_gobierno` son deterministas; el bloqueo siempre es `True` | `test_G_regresion_sin_politica_mdm` | PASS |
| 11 | `tool_curar_origen_erp` sin allowlist de plan, enums ni rangos | L1150-1190: acepta cualquier categoría o estado y cualquier campo del conversor | Alta | Allowlist de campos, campos limitados al plan aprobado, enums y rangos, aprobación obligatoria (L2 sandbox), idempotencia, before/after hash y rollback | `test_H_…`, `test_H2_…` | PASS |
| 12 | Muestreo sesgado por orden | L2208-2212 `lista[:SKUS_POR_ESCENARIO_MUESTRA]` | Media | Muestreo estratificado aleatorio con semilla independiente (`sample_seed`) y orden barajado | `test_regresion_muestra_estratificada_completa` | PASS |
| 13 | Sin persistencia incremental; una excepción pierde toda la corrida | L2214-2260: acumula en memoria y escribe al final | Alta | Guardado atómico por caso, JSONL append-only, checkpoint y reanudación compatible por huella | `test_A14_A15_…` | PASS |
| 14 | Excepciones por SKU detienen la corrida | L2217 `app.invoke` sin try por caso | Media | Captura por caso: `ERROR_TECNICO`, stack sanitizado; nunca se marca completado; métrica separada de fallos técnicos | `test_error_tecnico_por_caso_…` | PASS |
| 15 | Métrica mal nombrada "precision" de causa raíz | Resumen V1 (`precision_causa_raiz_pct`) | Media | `exactitud_causa_raiz` con numerador/denominador; precision/recall/F1/specificity correctos; `null` con denominador 0 | `test_metricas_denominador_cero_es_null` | PASS |
| 16 | Una corrección solo en catálogo podía pasar si las capas coincidían | `evaluar_contra_ground_truth` no separaba origen | Alta | Condiciones separadas: origen (ERP), integración, persistencia T+48 y anti-regresión | `test_F_…` | PASS |
| 17 | Reporte HTML con plantilla fija | L1888 `HTML_TEMPLATE` | Media | `reporting.py` genera el HTML exclusivamente desde `resultados_v2.json` | evidencia `reporte_validacion_v2.html` | Generado |
| 18 | Timestamps mezclados (dataset, batch simulado, ejecución) | L798 `datetime.now()` local; L976 fecha fija del batch | Media | Eventos y auditoría usan UTC real (`Z`); el batch devuelve `tiempo_simulado` rotulado | `test_A16_A18_…` | PASS |
| 19 | Un GT ausente regeneraba el dataset en silencio (bug introducido y corregido durante V2) | `dataset_vigente` exigía GT | Alta | Solo las observaciones deciden la regeneración; un GT ausente queda NO_VERIFICABLE | `test_K_…` | PASS |
| 20 | Curación offline inventaba el peso sin evidencia ante un falso positivo (bug detectado por la Prueba B y corregido) | derivación `erp/2.20462` sin corrección humana | Alta | Sin evidencia independiente no se modifica el atributo | `test_B_falso_positivo_sin_parches` | PASS |

## Criterios de aceptación A1–A25

| Criterio | Estado | Evidencia |
|---|---|---|
| A1 corre fuera de Colab | Cumplido | CLI y tests |
| A2 modo test sin API key | Cumplido | `test_A1_A2…` |
| A3 grafo = nodos registrados | Cumplido | `test_A3…`; `_validar_documento` |
| A4 GT fuera de estado, prompt y herramientas | Cumplido (aislamiento lógico) | `test_A4…` |
| A5 rechaza falsos negativos | Cumplido | `test_A_falso_negativo` |
| A6 rechaza falsos positivos | Cumplido | `test_B_falso_positivo_sin_parches` |
| A7 Golden Record equivocado no aprueba | Cumplido | `test_C…` |
| A8 coherencia falsa no aprueba | Cumplido | `test_D…` |
| A9 corrección parcial no aprueba | Cumplido | `test_F…` |
| A10 causa raíz incorrecta = fallo | Cumplido | `test_E…` |
| A11 sin repetición infinita | Cumplido | `test_J…` |
| A12 agotamiento termina en FAIL/ESCALATED | Cumplido | `test_A12…` |
| A13 retries de red y de esquema independientes | Cumplido | `test_A13…`, `test_I…` |
| A14 guardado incremental | Cumplido | `test_A14_A15…` |
| A15 reanudación sin duplicar | Cumplido | `test_A14_A15…` |
| A16 cada evento proviene de una operación real | Cumplido | `EventRecorder` en los puntos de ejecución; `test_A16_A18…` |
| A17 replay solo desde JSON | Cumplido | `web/src/lib/replay.ts` consume `eventos[]`; carga de archivo validada |
| A18 sin latencias ni timestamps fabricados | Cumplido | `test_A16_A18…` |
| A19 TP/FP/TN/FN con denominadores | Cumplido | `evaluator.metricas` |
| A20 sin GT, NO_VERIFICABLE | Cumplido | `test_K…` |
| A21 agentes 3 y 4 sin control LLM | Cumplido | `policies.py` |
| A22 parches con allowlist, tipos, rangos y aprobación | Cumplido | `test_H…`, `test_H2…` |
| A23 HTML desde resultados reales | Cumplido | `reporting.py` |
| A24 límites visibles | Cumplido | banner UI, matriz de conectividad, `advertencias_y_limitaciones` |
| A25 batería adversarial ejecutada | Cumplido | `docs/evidencia/pytest_resultados.txt` |

## No ejecutado

- Corrida con Groq: NO EJECUTADA (sin clave en este entorno).
- Type checker de Python (mypy): no ejecutado. Ruff (E, F, W, B): sin hallazgos. TypeScript `tsc` estricto: sin errores.
