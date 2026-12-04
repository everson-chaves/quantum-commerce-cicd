"""Trace (rastreio) auditável de cada execução.

Cada execução de um chamado gera um arquivo JSONL em runtime/traces/<ticket>/
com um evento por linha: entradas, chamadas de modelo, function calls, buscas
no RAG (consulta, trechos, scores), validações, divergências e a resposta final.
O trace guarda o que aconteceu; não guarda chaves nem variáveis de ambiente.
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from .config import TRACE_DIR


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class Tracer:
    def __init__(self, ticket_id: str, run_id: str | None = None,
                 listener: Callable[[dict], None] | None = None,
                 persist: bool = True) -> None:
        self.ticket_id = ticket_id
        self.run_id = run_id or uuid.uuid4().hex[:10]
        self.events: list[dict] = []
        self.listener = listener
        self.persist = persist
        self._lock = threading.Lock()
        self._t0 = time.monotonic()
        self.metrics = {"model_calls": 0, "tool_calls": 0, "rag_searches": 0,
                        "input_tokens": 0, "output_tokens": 0}
        self.path: Path | None = None
        if persist:
            folder = TRACE_DIR / ticket_id
            folder.mkdir(parents=True, exist_ok=True)
            self.path = folder / f"{self.run_id}.jsonl"

    def event(self, kind: str, agent: str, **data: Any) -> dict:
        record = {
            "seq": len(self.events) + 1,
            "ts": _now(),
            "elapsed_ms": int((time.monotonic() - self._t0) * 1000),
            "ticket_id": self.ticket_id,
            "run_id": self.run_id,
            "agent": agent,
            "kind": kind,
            **data,
        }
        with self._lock:
            self.events.append(record)
            if self.path:
                with self.path.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
        if self.listener:
            self.listener(record)
        return record

    def count(self, name: str, amount: int = 1) -> None:
        with self._lock:
            self.metrics[name] = self.metrics.get(name, 0) + amount


def load_trace(ticket_id: str, run_id: str) -> list[dict]:
    path = TRACE_DIR / ticket_id / f"{run_id}.jsonl"
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]
