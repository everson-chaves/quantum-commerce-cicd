"""Cliente falso da API, SOMENTE para testes automatizados offline.

Simula o protocolo (tool calls, saída estruturada, uso de tokens) para testar
a mecânica do sistema: roteamento, execução das funções, RAG, validações,
trace, memória e HITL. Não é usado pela aplicação.
"""

from __future__ import annotations

import json
from types import SimpleNamespace as NS


class FakeClient:
    def __init__(self, area="entrega", confidence=0.9, cite="first", status="resolvido",
                 route=None, clarify=False, order_query=True, out_of_scope_once=False,
                 composer_text="Mensagem ao cliente."):
        self.area, self.confidence, self.cite, self.status = area, confidence, cite, status
        self.route = route or area
        self.clarify, self.order_query = clarify, order_query
        self.out_of_scope_once = out_of_scope_once
        self.composer_text = composer_text
        self.calls: list[dict] = []
        self.chat = NS(completions=NS(create=self.create))

    # -- helpers --------------------------------------------------------
    @staticmethod
    def _msg(content=None, tool_calls=None):
        tcs = None
        if tool_calls:
            tcs = [NS(id=f"call_{i}", function=NS(name=n, arguments=json.dumps(a)))
                   for i, (n, a) in enumerate(tool_calls)]
        return NS(choices=[NS(message=NS(content=content, tool_calls=tcs), finish_reason="stop")],
                  usage=NS(prompt_tokens=10, completion_tokens=5))

    def create(self, **kw):
        self.calls.append(kw)
        msgs = kw["messages"]
        system = msgs[0]["content"] if isinstance(msgs[0]["content"], str) else ""
        fmt = (kw.get("response_format") or {}).get("json_schema", {}).get("name")

        if fmt == "classificacao":
            return self._msg(json.dumps({
                "categoria": self.area, "confianca": self.confidence, "justificativa": "teste",
                "alternativa": None, "ambiguidade": None,
                "entidades": {"pedido_id": None, "produto": None, "relato_principal": "x",
                              "evidencias_citadas": []}}))
        if fmt == "resposta_cliente":
            return self._msg(json.dumps({"mensagem": self.composer_text}))
        if system.startswith("Você é o orquestrador"):
            tool_msgs = [m for m in msgs if m.get("role") == "tool"]
            if self.clarify and not tool_msgs:
                return self._msg(tool_calls=[("solicitar_esclarecimento", {
                    "pergunta": "O produto é diferente do comprado ou está com defeito?",
                    "motivo": "muda a área", "areas_em_duvida": ["divergente", "defeito"]})])
            last = json.loads(tool_msgs[-1]["content"]) if tool_msgs else None
            if last is None:
                return self._msg(tool_calls=[(f"encaminhar_{self.route}", self._handoff(msgs))])
            if last.get("fora_do_escopo") and last.get("area_sugerida") and len(tool_msgs) == 1:
                return self._msg(tool_calls=[(f"encaminhar_{last['area_sugerida']}",
                                              self._handoff(msgs))])
            return self._msg("concluido")
        if "especialista" in system:
            if fmt == "parecer":
                return self._msg(json.dumps(self._verdict(msgs, system)))
            tool_msgs = [m for m in msgs if m.get("role") == "tool"]
            if not tool_msgs:
                return self._msg(tool_calls=[("buscar_politicas", {"consulta": self._query(msgs)})])
            consulted = any("campos_nao_informados" in m["content"] for m in tool_msgs)
            if self.order_query and not consulted:
                return self._msg(tool_calls=[("consultar_cadastro_chamado", {})])
            return self._msg("ok")
        raise AssertionError(f"chamada inesperada: {system[:60]}")

    @staticmethod
    def _handoff(msgs):
        ctx = json.loads(msgs[1]["content"])
        text = " ".join(m["texto"] for m in ctx["mensagens_do_cliente"]) if "mensagens_do_cliente" in ctx \
            else " ".join(m["texto"] for m in ctx.get("mensagens_cliente", []))
        return {"resumo_caso": text[:200], "fatos_informados": [{"fato": text[:100], "origem": "cliente"}],
                "justificativa_rota": "teste"}

    @staticmethod
    def _query(msgs):
        handoff = json.loads(msgs[1]["content"].split("\n", 1)[1])
        return handoff["resumo_caso"]

    def _verdict(self, msgs, system):
        retrieved = []
        for m in msgs:
            if m.get("role") == "tool":
                data = json.loads(m["content"])
                retrieved += [t["chunk_id"] for t in data.get("trechos", [])]
        cites = {"first": retrieved[:1], "none": [], "fake": ["XXX-C9"]}[self.cite]
        oos = self.out_of_scope_once and "(área: entrega)" in system
        self.last_cadastro = next((json.loads(m["content"]) for m in msgs if m.get("role") == "tool"
                                   and "campos_nao_informados" in m["content"]), None)
        return {"status": self.status, "decisao": "decisão de teste",
                "fundamentacao": [{"afirmacao": "regra", "chunk_ids": cites}],
                "dados_faltantes": [] if self.status != "aguardando_cliente" else
                [{"dado": "número do pedido", "por_que_muda_a_decisao": "teste"}],
                "proximos_passos": ["passo"], "limitacoes_e_conflitos": [],
                "fatos_verificados": [], "fora_do_escopo": oos,
                "area_sugerida": "defeito" if oos else None}
