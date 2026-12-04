"""Persistência em SQLite: chamados, mensagens, execuções e revisão humana.

Memória com escopo de chamado: tudo é indexado por ticket_id e só é lido de
volta para o MESMO chamado (sem vazamento entre clientes/chamados). A
conversa permite retomar o chamado, corrigir dados e não repetir perguntas.

Revisão humana (HITL) segue a Aula 06: a proposta tem id e versão; aprovar
autoriza a versão visível; editar cria nova versão pendente; aprovar uma
versão obsoleta é recusado; o recibo é único por (proposta, versão).
"""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from datetime import datetime, timezone

from .config import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS tickets (
  ticket_id TEXT PRIMARY KEY, created_at TEXT, updated_at TEXT,
  status TEXT, area TEXT, classe TEXT, state TEXT
);
CREATE TABLE IF NOT EXISTS messages (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ticket_id TEXT, role TEXT, content TEXT,
  run_id TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS runs (
  run_id TEXT PRIMARY KEY, ticket_id TEXT, created_at TEXT, result TEXT
);
CREATE TABLE IF NOT EXISTS reviews (
  proposal_id TEXT, version INTEGER, ticket_id TEXT, run_id TEXT, status TEXT,
  mensagem TEXT, contexto TEXT, created_at TEXT, decided_at TEXT, reviewer TEXT,
  decision TEXT, note TEXT, PRIMARY KEY (proposal_id, version)
);
CREATE TABLE IF NOT EXISTS receipts (
  proposal_id TEXT, version INTEGER, ticket_id TEXT, receipt_id TEXT, created_at TEXT,
  PRIMARY KEY (proposal_id, version)
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, path=None) -> None:
        self.path = str(path or DB_PATH)
        if self.path != ":memory:":
            DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            self._conn.executescript(SCHEMA)

    def _q(self, sql: str, args=()) -> list[sqlite3.Row]:
        with self._lock:
            cur = self._conn.execute(sql, args)
            self._conn.commit()
            return cur.fetchall()

    # -- chamados -----------------------------------------------------------
    def new_ticket(self) -> str:
        ticket_id = "CH-" + uuid.uuid4().hex[:8].upper()
        self._q("INSERT INTO tickets VALUES (?,?,?,?,?,?,?)",
                (ticket_id, _now(), _now(), "novo", None, None, json.dumps({})))
        return ticket_id

    def get_ticket(self, ticket_id: str) -> dict | None:
        rows = self._q("SELECT * FROM tickets WHERE ticket_id=?", (ticket_id,))
        if not rows:
            return None
        row = dict(rows[0])
        row["state"] = json.loads(row["state"] or "{}")
        row["mensagens"] = [dict(r) for r in self._q(
            "SELECT role, content, run_id, created_at FROM messages WHERE ticket_id=? ORDER BY id",
            (ticket_id,))]
        return row

    def update_ticket(self, ticket_id: str, *, status: str, area: str | None,
                      classe: str | None, state: dict) -> None:
        self._q("UPDATE tickets SET updated_at=?, status=?, area=?, classe=?, state=? "
                "WHERE ticket_id=?", (_now(), status, area, classe,
                                      json.dumps(state, ensure_ascii=False), ticket_id))

    def add_message(self, ticket_id: str, role: str, content: str, run_id: str | None) -> None:
        self._q("INSERT INTO messages (ticket_id, role, content, run_id, created_at) "
                "VALUES (?,?,?,?,?)", (ticket_id, role, content, run_id, _now()))

    def save_run(self, run_id: str, ticket_id: str, result: dict) -> None:
        self._q("INSERT OR REPLACE INTO runs VALUES (?,?,?,?)",
                (run_id, ticket_id, _now(), json.dumps(result, ensure_ascii=False, default=str)))

    def list_runs(self, ticket_id: str) -> list[dict]:
        return [{"run_id": r["run_id"], "created_at": r["created_at"]} for r in self._q(
            "SELECT run_id, created_at FROM runs WHERE ticket_id=? ORDER BY created_at", (ticket_id,))]

    def list_tickets(self, limit: int = 50) -> list[dict]:
        return [dict(r) for r in self._q(
            "SELECT ticket_id, status, area, updated_at FROM tickets ORDER BY updated_at DESC LIMIT ?",
            (limit,))]

    # -- revisão humana -----------------------------------------------------
    def create_review(self, ticket_id: str, run_id: str, mensagem: str, contexto: dict) -> dict:
        proposal_id = "PR-" + uuid.uuid4().hex[:8].upper()
        self._q("INSERT INTO reviews (proposal_id, version, ticket_id, run_id, status, mensagem, "
                "contexto, created_at) VALUES (?,?,?,?,?,?,?,?)",
                (proposal_id, 1, ticket_id, run_id, "pendente", mensagem,
                 json.dumps(contexto, ensure_ascii=False), _now()))
        return {"proposal_id": proposal_id, "version": 1}

    def pending_reviews(self) -> list[dict]:
        rows = self._q("SELECT * FROM reviews WHERE status='pendente' ORDER BY created_at")
        return [{**dict(r), "contexto": json.loads(r["contexto"])} for r in rows]

    def latest_version(self, proposal_id: str) -> dict | None:
        rows = self._q("SELECT * FROM reviews WHERE proposal_id=? ORDER BY version DESC LIMIT 1",
                       (proposal_id,))
        return {**dict(rows[0]), "contexto": json.loads(rows[0]["contexto"])} if rows else None

    def decide(self, proposal_id: str, version: int, decision: str, reviewer: str,
               note: str = "", new_message: str | None = None) -> dict:
        current = self.latest_version(proposal_id)
        if current is None:
            return {"erro": "proposta_inexistente"}
        if int(version) != current["version"]:
            return {"erro": "versao_obsoleta", "versao_atual": current["version"]}
        if current["status"] not in ("pendente",):
            existing = self._q("SELECT receipt_id FROM receipts WHERE proposal_id=? AND version=?",
                               (proposal_id, current["version"]))
            return {"erro": "ja_decidida", "status": current["status"],
                    "recibo": existing[0]["receipt_id"] if existing else None}
        if decision == "editar":
            if not (new_message or "").strip():
                return {"erro": "mensagem_vazia"}
            self._q("UPDATE reviews SET status='substituida', decided_at=?, reviewer=?, decision=?, "
                    "note=? WHERE proposal_id=? AND version=?",
                    (_now(), reviewer, "editar", note, proposal_id, current["version"]))
            self._q("INSERT INTO reviews (proposal_id, version, ticket_id, run_id, status, mensagem, "
                    "contexto, created_at) VALUES (?,?,?,?,?,?,?,?)",
                    (proposal_id, current["version"] + 1, current["ticket_id"], current["run_id"],
                     "pendente", new_message, json.dumps(current["contexto"], ensure_ascii=False),
                     _now()))
            return {"status": "pendente", "versao": current["version"] + 1,
                    "observacao": "edição exige nova aprovação"}
        if decision not in ("aprovar", "rejeitar", "pedir_evidencia"):
            return {"erro": "decisao_invalida"}
        new_status = {"aprovar": "aprovada", "rejeitar": "rejeitada",
                      "pedir_evidencia": "evidencia_solicitada"}[decision]
        self._q("UPDATE reviews SET status=?, decided_at=?, reviewer=?, decision=?, note=? "
                "WHERE proposal_id=? AND version=?",
                (new_status, _now(), reviewer, decision, note, proposal_id, current["version"]))
        receipt = None
        if decision == "aprovar":
            receipt = "RC-" + uuid.uuid4().hex[:8].upper()
            self._q("INSERT OR IGNORE INTO receipts VALUES (?,?,?,?,?)",
                    (proposal_id, current["version"], current["ticket_id"], receipt, _now()))
            receipt = self._q("SELECT receipt_id FROM receipts WHERE proposal_id=? AND version=?",
                              (proposal_id, current["version"]))[0]["receipt_id"]
        return {"status": new_status, "versao": current["version"], "recibo": receipt,
                "ticket_id": current["ticket_id"], "mensagem": current["mensagem"]}
