"""EventRecorder central: cada evento se emite desde el punto real de ejecución.

- timestamp: reloj UTC real.
- elapsed_ms: reloj monotónico desde el inicio de la corrida.
- sequence: orden total dentro de la corrida.
Nunca se fabrican timestamps ni latencias.
"""
from __future__ import annotations

import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from .config import EVENT_SCHEMA_VERSION
from .persistence import JsonlAppender

EventType = Literal[
    "run_created", "case_started", "file_received", "file_parsed", "plan_created",
    "agent_configured", "agent_started", "agent_progress", "agent_completed", "agent_failed",
    "agent_skipped", "edge_activated", "state_changed", "validation_started", "validation_passed",
    "validation_failed", "security_rejected", "approval_required", "approval_granted",
    "approval_rejected", "rollback_started", "rollback_completed", "evaluation_completed",
    "case_completed", "case_failed", "run_completed", "run_failed",
]
EventStatus = Literal["info", "running", "ok", "warning", "failed", "skipped", "pending"]


class Event(BaseModel):
    schema_version: str = EVENT_SCHEMA_VERSION
    event_id: str
    run_id: str
    case_id: Optional[str] = None
    sku: Optional[str] = None
    sequence: int = Field(ge=1)
    timestamp: str
    elapsed_ms: float = Field(ge=0)
    agent_id: Optional[str] = None
    agent_name: Optional[str] = None
    node_id: Optional[str] = None
    event_type: EventType
    status: EventStatus = "info"
    message: str
    input_refs: List[str] = Field(default_factory=list)
    output_refs: List[str] = Field(default_factory=list)
    evidence_refs: List[str] = Field(default_factory=list)
    attempt: int = 1
    correlation_id: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class EventRecorder:
    def __init__(
        self,
        run_id: str,
        jsonl_path: Optional[Path] = None,
        on_event: Optional[Callable[[dict], None]] = None,
        start_sequence: int = 0,
    ):
        self.run_id = run_id
        self._t0 = time.perf_counter()
        self._seq = start_sequence
        self._sink = JsonlAppender(jsonl_path) if jsonl_path else None
        self._on_event = on_event
        self.events: List[dict] = []

    def emit(self, event_type: str, message: str, **kw: Any) -> dict:
        self._seq += 1
        ev = Event(
            event_id=str(uuid.uuid4()),
            run_id=self.run_id,
            sequence=self._seq,
            timestamp=utc_now_iso(),
            elapsed_ms=round((time.perf_counter() - self._t0) * 1000, 3),
            event_type=event_type,
            message=message,
            **kw,
        ).model_dump()
        self.events.append(ev)
        if self._sink:
            self._sink.append(ev)
        if self._on_event:
            self._on_event(ev)
        return ev

    def sync(self) -> None:
        if self._sink:
            self._sink.sync()

    def close(self) -> None:
        if self._sink:
            self._sink.close()

    @property
    def elapsed_ms(self) -> float:
        return round((time.perf_counter() - self._t0) * 1000, 3)
