"""Mapa conceptual de 33 roles. Estado estático de implementación + estado por corrida.

El grafo LangGraph registra 7 nodos. Los roles IMPLEMENTADO son funciones reales del motor
que emiten eventos; el resto se muestran como NO_IMPLEMENTADO o NO_CONECTADO.
"""
from __future__ import annotations

from typing import Dict, List

# (id, nombre, implementacion, nodo/componente real que lo implementa)
ROLES: List[tuple] = [
    ("AG-01", "Root Orchestrator", "IMPLEMENTADO", "orquestador de corrida (run.py)"),
    ("AG-02", "OCR & Document Ingestion", "NO_CONECTADO", "requiere proveedor OCR"),
    ("AG-03", "NLP & Document Understanding", "NO_IMPLEMENTADO", None),
    ("AG-04", "Data Profiler", "IMPLEMENTADO", "nodo_observabilidad (diffs entre capas)"),
    ("AG-05", "Source Discovery", "IMPLEMENTADO", "manifiesto de observaciones (6 fuentes)"),
    ("AG-06", "SQL Forensics", "NO_CONECTADO", "requiere conexión SQL de solo lectura"),
    ("AG-07", "Data Lineage", "IMPLEMENTADO", "nodo_observabilidad (ruta ERP→A→B→ETL→Cat/WMS)"),
    ("AG-08", "Entity Resolution", "NO_IMPLEMENTADO", None),
    ("AG-09", "MDM & Golden Record", "IMPLEMENTADO", "agente_2_curacion + agente_4_gobierno_mdm"),
    ("AG-10", "PIM & Product Semantics", "IMPLEMENTADO", "agente_2_curacion (categoría desde evidencia)"),
    ("AG-11", "Inventory & WMS", "NO_CONECTADO", "requiere WMS real"),
    ("AG-12", "Order Management", "NO_CONECTADO", "requiere OMS real"),
    ("AG-13", "Logistics Optimizer", "NO_IMPLEMENTADO", "escenario lavadora/motocicleta: FUTURO"),
    ("AG-14", "Customer / Supplier Governance", "NO_IMPLEMENTADO", None),
    ("AG-15", "ETL / ELT Auditor", "IMPLEMENTADO", "agente_3_integracion (regla Sistema A, job ETL)"),
    ("AG-16", "API & Event Integration", "IMPLEMENTADO", "agente_3_integracion (contrato Sistema B)"),
    ("AG-17", "Data Quality Rule Engine", "IMPLEMENTADO", "agente_5_verificador (invariantes)"),
    ("AG-18", "Root Cause Analysis", "IMPLEMENTADO", "agente_1_diagnostico"),
    ("AG-19", "Anomaly & Drift Detector", "NO_IMPLEMENTADO", None),
    ("AG-20", "Mirror Server / Digital Twin", "IMPLEMENTADO", "EntornoSandbox"),
    ("AG-21", "Security Sentinel", "IMPLEMENTADO", "allowlists de herramientas"),
    ("AG-22", "Privacy & Compliance", "NO_IMPLEMENTADO", None),
    ("AG-23", "Data Contract & Schema Validator", "IMPLEMENTADO", "agente_3_integracion (allowlist de contratos)"),
    ("AG-24", "Remediation Planner", "IMPLEMENTADO", "agente_2_curacion (plan + rollback)"),
    ("AG-25", "Autonomous Engineer", "IMPLEMENTADO", "herramienta curar_origen_erp (solo sandbox)"),
    ("AG-26", "Test & Regression Engine", "IMPLEMENTADO", "agente_5_verificador (T+24h)"),
    ("AG-27", "Adversarial Auditor", "IMPLEMENTADO", "agente_5_verificador (ataque legacy T+48h)"),
    ("AG-28", "ML Experiment Evaluator", "NO_IMPLEMENTADO", None),
    ("AG-29", "Business Impact Analyst", "NO_IMPLEMENTADO", None),
    ("AG-30", "Self-Evolution Engine", "NO_IMPLEMENTADO", "sin aprendizaje controlado ni promoción"),
    ("AG-31", "Human Governance", "IMPLEMENTADO", "solicitud de aprobación L3 (registro en cliente)"),
    ("AG-32", "Audit & Provenance", "IMPLEMENTADO", "auditoría encadenada por hash (demo, no WORM)"),
    ("AG-33", "Master Supervisor / Final Verifier", "IMPLEMENTADO", "agente_5_verificador (veredicto interno)"),
]
NOMBRES: Dict[str, str] = {r[0]: r[1] for r in ROLES}


def estado_roles(eventos: List[dict]) -> List[dict]:
    ejecutados, fallidos = set(), set()
    for ev in eventos:
        a = ev.get("agent_id")
        if not a:
            continue
        if ev["event_type"] in ("agent_completed", "agent_progress", "security_rejected", "approval_required"):
            ejecutados.add(a)
        if ev["event_type"] == "agent_failed":
            fallidos.add(a)
    salida = []
    for rid, nombre, impl, comp in ROLES:
        if impl != "IMPLEMENTADO":
            estado = impl
        elif rid in fallidos:
            estado = "FALLIDO"
        elif rid in ejecutados:
            estado = "EJECUTADO"
        else:
            estado = "DISPONIBLE_NO_EJECUTADO"
        salida.append({"id": rid, "nombre": nombre, "implementacion": impl, "componente": comp, "estado_corrida": estado})
    return salida
