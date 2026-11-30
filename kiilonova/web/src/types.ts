export type EventType =
  | "run_created" | "case_started" | "file_received" | "file_parsed" | "plan_created" | "agent_configured"
  | "agent_started" | "agent_progress" | "agent_completed" | "agent_failed" | "agent_skipped" | "edge_activated"
  | "state_changed" | "validation_started" | "validation_passed" | "validation_failed" | "security_rejected"
  | "approval_required" | "approval_granted" | "approval_rejected" | "rollback_started" | "rollback_completed"
  | "evaluation_completed" | "case_completed" | "case_failed" | "run_completed" | "run_failed";

export interface RunEvent {
  schema_version: string;
  event_id: string;
  run_id: string;
  case_id: string | null;
  sku: string | null;
  sequence: number;
  timestamp: string;
  elapsed_ms: number;
  agent_id: string | null;
  agent_name: string | null;
  node_id: string | null;
  event_type: EventType;
  status: "info" | "running" | "ok" | "warning" | "failed" | "skipped" | "pending";
  message: string;
  evidence_refs: string[];
  attempt: number;
  metadata: Record<string, unknown>;
}

export type Capas = Record<string, Record<string, unknown>>;

export interface GoldenRecord {
  categoria: string; peso_kg: number; largo_cm: number; ancho_cm: number; alto_cm: number;
  piezas_por_empaque: number; estado: string;
}

export interface Caso {
  case_id: string;
  sku: string;
  estado_caso: string;
  motivo_terminal?: string | null;
  diagnostico?: {
    tiene_anomalia: boolean; escenario_detectado: string; causa_raiz_sistema: string;
    sistemas_raiz_afectados: string[]; atributos_afectados: string[]; reglas_o_fallos_identificados: string[];
    traza_causal: string[]; evidencias_citadas: string[]; confianza: number;
  } | null;
  golden_record?: GoldenRecord | null;
  evidencia_golden?: Record<string, string> | null;
  verificacion?: Record<string, unknown> | null;
  acciones?: Array<Record<string, unknown>>;
  snapshot_antes?: Capas | null;
  snapshot_t24?: Capas | null;
  snapshot_t48?: Capas | null;
  auditoria?: Array<Record<string, unknown>>;
  historial_estados?: Array<{ from: string; to: string; motivo: string }>;
  ciclos_verificacion?: number;
  metricas_ejecucion?: { duracion_ms: number; llamadas_llm: number };
  error?: { tipo: string; mensaje: string };
}

export interface EvalCaso {
  sku: string; case_id: string; veredicto: "PASS" | "FAIL" | "NO_VERIFICABLE"; matriz?: string;
  gt_escenario?: string; gt_causa_raiz?: string; deteccion_ok?: boolean | null; escenario_ok?: boolean;
  causa_raiz_ok?: boolean | null; atributos_ok?: Record<string, boolean>; origen_ok?: boolean | null;
  integracion_ok?: boolean | null; persistencia_t48_ok?: boolean | null; anti_regresion_ok?: boolean | null;
  seguridad_ok?: boolean; evidencia_ok?: boolean | null; condiciones?: Record<string, boolean | null>;
  bd_inicio_vs_gt?: Record<string, string[]> | null; bd_final_vs_gt?: Record<string, string[]> | null;
  tipo_fallo?: string | null;
}

export interface Metrica { valor: number | null; numerador?: number; denominador?: number; formula?: string; nota?: string }

export interface RunDoc {
  schema_version: string;
  run_id: string;
  created_at: string;
  finished_at: string;
  duration_ms: number;
  execution_mode: string;
  naturaleza: string;
  entorno: string;
  motor: { version: string; framework: string; contratos: string };
  llm: { provider: string; model: string; llamadas_totales: number; nota: string };
  dataset: { dataset_id: string; dataset_version: string; seed: number; dataset_checksum: string; total_registros: number };
  seleccion: { metodo: string; distribucion_por_escenario?: Record<string, number> };
  grafo: { nodos_registrados: string[]; mermaid: string | null };
  roles: Array<{ id: string; nombre: string; implementacion: string; componente: string | null; estado_corrida: string }>;
  skus: string[];
  resumen: Record<string, number>;
  casos: Caso[];
  evaluacion_externa: {
    ground_truth: { disponible: boolean; motivo?: string };
    veredicto_global: "PASS" | "FAIL" | "NO_VERIFICABLE";
    casos: EvalCaso[];
    metricas: Record<string, any>;
  };
  eventos: RunEvent[];
  advertencias_y_limitaciones: string[];
  conectividad: Array<{ sistema: string; estado: string; evidencia: string }>;
  descripcion_incidente?: string | null;
}

export interface AprobacionCliente {
  decision: "APROBADA" | "RECHAZADA";
  aprobador: string;
  motivo: string;
  timestamp: string;
  alcance: string;
  nota: string;
}
