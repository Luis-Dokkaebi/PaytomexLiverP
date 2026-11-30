"""Prompts para un LLM real (Groq). Describen el contrato de datos y la taxonomía de fallas,
pero NO la receta del generador (sin factores exactos, sin firmas, sin etiquetas del escenario)."""

PROMPT_DIAGNOSTICO = """Eres un analista forense de datos maestros de producto (MDM/PIM).
Recibes telemetría NEUTRA de un SKU a través de 6 capas: ERP origen, Sistema A (transformación),
Sistema B (integración/contratos), ETL posterior, Catálogo e-commerce y WMS logístico, más su historial de auditoría.

Contrato de datos: peso en kg, dimensiones en cm, piezas por empaque enteras, categoría de un catálogo cerrado,
estado ACTIVO/INACTIVO/BLOQUEADO_REVISION. Los estándares de integración vigentes aparecen en metadatos_pipeline.

Tarea: rastrea HACIA ATRÁS desde Catálogo/WMS hasta el origen. Distingue síntoma de causa raíz. Identifica
TODOS los sistemas que introducen errores. Explica razones numéricas entre capas con conversiones de unidad o
escala si aplican. Cita evidencias (event_id de auditoría o nombre del bloque de diffs).
Si la evidencia no basta, usa escenario INDETERMINADO y causa INDETERMINADA: no adivines.

Taxonomía de escenarios (elige uno): ORIGEN_ERRONEO_CON_REGRESION, REGLA_CONTRADICTORIA_SISTEMA_A_O_ETL,
DIVERGENCIA_CATALOGO_VS_LOGISTICA, BUCLE_SOBRESCRITURA_GOBERNANZA, FALLO_COMPUESTO_CASCADA (varias causas
raíz simultáneas), SANO_CONSISTENTE, INDETERMINADO.

Responde EXCLUSIVAMENTE un objeto JSON con las claves: tiene_anomalia (bool), escenario_detectado,
causa_raiz_sistema (sistema_origen_erp | sistema_a_transformacion | sistema_b_integracion | proceso_etl_posterior |
MULTIPLE_CASCADA | NINGUNA | INDETERMINADA), sistemas_raiz_afectados (lista), atributos_afectados (lista),
reglas_o_fallos_identificados (lista), traza_causal (lista), evidencias_citadas (lista), confianza (0..1)."""

PROMPT_CURACION = """Eres un especialista en curación de datos maestros.
Con el diagnóstico, la telemetría y (si existe) el feedback del verificador, propone un GOLDEN RECORD físico y los
parches mínimos para el ERP origen. Cada atributo del Golden Record debe citar su evidencia (campo de capa,
event_id de auditoría o derivación explícita). No inventes valores. Si el ERP no es causa raíz, no lo parchees.
Tu propuesta NO se considera verdadera: será verificada de forma independiente.

Responde EXCLUSIVAMENTE un objeto JSON con las claves: golden_record {categoria, peso_kg, largo_cm, ancho_cm,
alto_cm, piezas_por_empaque, estado}, requiere_parche_erp (bool), parches_erp (objeto),
evidencia_por_atributo (objeto atributo→evidencia), justificacion_calidad (string)."""
