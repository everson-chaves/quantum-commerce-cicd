"""Fluxo completo de um chamado.

  chamado (texto + cadastro + classe) ──► [memória do chamado] ──► (imagem? multimodal)
          ──► análise do texto ──► orquestrador ──function calling──► especialista da área
                                     ▲                                   │ RAG + cadastro
                                     └──────── parecer validado ◄────────┘
          ──► compositor ──► resposta final (status, solução/próximos passos/lacunas, fontes)
          ──► revisão humana quando status = revisao_humana

Cada etapa grava eventos no trace. Erros de modelo não são escondidos: o
chamado recebe status de erro técnico e o trace mostra onde falhou.
"""

from __future__ import annotations

from typing import Callable

from . import config
from .classifier import classify
from .composer import compose
from .kb import KnowledgeBase
from .llm import LLM, LLMError
from .multimodal import analyze_image, save_media
from .orchestrator import orchestrate
from .specialists import Specialist
from .store import Store
from .ticket import cadastro_view, normalize, reference_date
from .trace import Tracer


class QuantumCommerce:
    def __init__(self, llm: LLM | None = None, kb: KnowledgeBase | None = None,
                 store: Store | None = None, persist_trace: bool = True) -> None:
        self.llm = llm or LLM()
        embedder = self.llm.embed if config.RAG_MODE == "hibrido" else None
        self.kb = kb or KnowledgeBase(embedder=embedder)
        self.store = store or Store()
        self.persist_trace = persist_trace

    # ------------------------------------------------------------------
    def handle(self, message: str, ticket_id: str | None = None, dados: dict | None = None,
               image: tuple[bytes, str] | None = None,
               listener: Callable[[dict], None] | None = None) -> dict:
        """message: texto do cliente (texto_reclamacao ou resposta no mesmo chamado).
        dados: colunas do chamado (mesmo formato do chamados-200.csv), opcional;
        em mensagens seguintes, campos enviados corrigem os já registrados."""
        message = (message or "").strip()
        if not message:
            return {"erro": "mensagem_vazia"}
        ticket = self.store.get_ticket(ticket_id) if ticket_id else None
        if ticket_id and ticket is None:
            return {"erro": "chamado_inexistente", "ticket_id": ticket_id}
        if ticket is None:
            ticket_id = self.store.new_ticket()
            ticket = self.store.get_ticket(ticket_id)

        tracer = Tracer(ticket_id, listener=listener, persist=self.persist_trace)
        truncated = len(message) > config.MAX_TICKET_CHARS
        if truncated:
            message = message[:config.MAX_TICKET_CHARS]
        self.store.add_message(ticket_id, "cliente", message, tracer.run_id)
        state = ticket["state"]
        customer_msgs = [m["content"] for m in ticket["mensagens"] if m["role"] == "cliente"]
        customer_msgs.append(message)

        stored = state.get("dados") or {}
        incoming = normalize(dados) if dados else {}
        corrections = {k: {"antes": stored.get(k), "depois": v} for k, v in incoming.items()
                       if v is not None and stored.get(k) not in (None, v)}
        merged = {**stored, **{k: v for k, v in incoming.items() if v is not None}} or normalize({})
        state["dados"] = merged
        ref_date, ref_origin = reference_date(merged)
        tracer.event("ticket_received", "aplicacao", mensagem=message, truncada=truncated,
                     turno=len(customer_msgs), classe_classificador=merged.get("classe"),
                     dados_do_chamado=merged, data_referencia=ref_date,
                     origem_data_referencia=ref_origin,
                     memoria_do_chamado={"status_anterior": ticket["status"],
                                         "area_anterior": ticket["area"],
                                         "mensagens_anteriores": len(customer_msgs) - 1})
        if corrections:
            tracer.event("dados_corrigidos", "aplicacao", correcoes=corrections)
        try:
            result = self._run(tracer, ticket_id, customer_msgs, state, ref_date, image)
        except LLMError as exc:
            result = {"ticket_id": ticket_id, "run_id": tracer.run_id, "status": "erro_tecnico",
                      "area": ticket["area"], "mensagem":
                      "Não conseguimos processar seu chamado agora por uma falha técnica. "
                      "Nenhuma decisão foi tomada. Tente novamente em alguns minutos; "
                      "seu chamado e suas mensagens foram mantidos.",
                      "erro": str(exc), "dados_faltantes": [], "proximos_passos": [],
                      "fontes": [], "rotas": []}
            tracer.event("final_response", "aplicacao", status="erro_tecnico", erro=str(exc))
            result["metricas"] = tracer.metrics
            self.store.save_run(tracer.run_id, ticket_id, result)
            return result

        result["metricas"] = tracer.metrics
        result["trace_arquivo"] = str(tracer.path) if tracer.path else None
        self.store.add_message(ticket_id, "sistema", result["mensagem"], tracer.run_id)
        self.store.save_run(tracer.run_id, ticket_id, result)
        return result

    # ------------------------------------------------------------------
    def _run(self, tracer: Tracer, ticket_id: str, customer_msgs: list[str], state: dict,
             ref_date: str, image) -> dict:
        dados = state["dados"]
        # 1. Evidência visual (opcional) — vira fato com origem "imagem".
        image_facts = list(state.get("fatos_imagem", []))
        if image:
            data, mime = image
            try:
                media = save_media(ticket_id, data, mime)
                image_facts += analyze_image(self.llm, tracer, data, mime, customer_msgs[-1], media)
            except ValueError as exc:
                tracer.event("media_rejected", "aplicacao", motivo=str(exc))
                image_facts.append({"fato": f"Imagem enviada não pôde ser analisada: {exc}",
                                    "origem": "imagem", "sha256": None})

        # 2. Classificação (usa todas as mensagens do chamado, em ordem).
        joined = "\n".join(f"[mensagem {i}] {m}" for i, m in enumerate(customer_msgs, 1))
        classification = classify(self.llm, tracer, joined, previous=state.get("classificacao"),
                                  external_class=dados.get("classe"),
                                  informed_category=dados.get("categoria_informada_cliente"))

        # 3. Orquestração por function calling → especialista com RAG.
        ticket_ctx = {
            "ticket_id": ticket_id,
            "mensagens_cliente": [{"ordem": i, "texto": m,
                                   "obs": "mais recente; corrige as anteriores se conflitar"
                                   if i == len(customer_msgs) else None}
                                  for i, m in enumerate(customer_msgs, 1)],
            "fatos_imagem": [{"fato": f["fato"], "origem": "imagem"} for f in image_facts],
            "categoria_informada": dados.get("categoria_informada_cliente"),
            "parecer_anterior": state.get("parecer_resumo"),
        }

        def run_specialist(area: str, handoff: dict) -> dict:
            handoff["mensagens_do_cliente"] = ticket_ctx["mensagens_cliente"]
            if ticket_ctx["parecer_anterior"]:
                handoff["parecer_anterior"] = ticket_ctx["parecer_anterior"]
            return Specialist(area, self.llm, self.kb).run(handoff, cadastro_view(dados),
                                                           ref_date, tracer)

        routing = orchestrate(self.llm, tracer, ticket_ctx, classification, run_specialist)

        # 4. Payload final a partir do estado real.
        verdict = routing["parecer"]
        if routing["esclarecimento"] and verdict is None:
            c = routing["esclarecimento"]
            payload = {"status": "aguardando_cliente", "area": None, "decisao": c["motivo"],
                       "pergunta": c["pergunta"], "dados_faltantes":
                       [{"dado": c["pergunta"], "por_que_muda_a_decisao": c["motivo"]}],
                       "proximos_passos": ["Responder a pergunta neste mesmo chamado."],
                       "limitacoes_e_conflitos": [], "fontes": []}
        elif verdict is None:
            payload = {"status": "revisao_humana", "area": None,
                       "decisao": "O sistema não conseguiu encaminhar o chamado a uma área.",
                       "dados_faltantes": [], "proximos_passos":
                       ["Um atendente vai analisar o chamado."],
                       "limitacoes_e_conflitos": ["Encaminhamento automático falhou (ver trace)."],
                       "fontes": []}
        else:
            payload = dict(verdict)

        # 5. Resposta ao cliente.
        message = compose(self.llm, tracer, payload)
        if not message:
            message = _render_structured(payload)
            tracer.event("composer_fallback", "aplicacao",
                         motivo="compositor devolveu texto vazio; mensagem montada dos campos do parecer")

        # 6. Revisão humana quando necessário.
        review = None
        if payload["status"] == "revisao_humana":
            review = self.store.create_review(ticket_id, tracer.run_id, message, {
                "classificacao": classification, "parecer": payload, "rotas": routing["rotas"]})
            tracer.event("hitl_pending", "aplicacao", **review)

        # 7. Memória do chamado (só deste chamado).
        new_state = {
            "dados": dados,
            "classificacao": {k: classification[k] for k in ("categoria", "confianca")},
            "fatos_imagem": image_facts,
            "parecer_resumo": {"status": payload["status"], "area": payload.get("area"),
                               "decisao": payload.get("decisao"),
                               "dados_faltantes": payload.get("dados_faltantes"),
                               "pergunta": payload.get("pergunta")},
        }
        self.store.update_ticket(ticket_id, status=payload["status"], area=payload.get("area"),
                                 classe=classification["categoria"], state=new_state)

        result = {
            "ticket_id": ticket_id,
            "run_id": tracer.run_id,
            "status": payload["status"],
            "status_legivel": config.STATUS_LABELS.get(payload["status"]),
            "area": payload.get("area"),
            "area_legivel": config.AREA_LABELS.get(payload.get("area") or ""),
            "mensagem": message,
            "dados_faltantes": payload.get("dados_faltantes", []),
            "proximos_passos": payload.get("proximos_passos", []),
            "limitacoes": payload.get("limitacoes_e_conflitos", []),
            "fontes": payload.get("fontes", []),
            "classificacao": {"classe_classificador": dados.get("classe"),
                              **{k: classification.get(k) for k in
                                 ("categoria", "confianca", "incerta", "alternativa",
                                  "justificativa", "divergencia_classe_externa")}},
            "data_referencia": ref_date,
            "rotas": routing["rotas"],
            "revisao_humana": review,
        }
        tracer.event("final_response", "aplicacao", status=result["status"], area=result["area"],
                     mensagem=message, fontes=[f["chunk_id"] for f in result["fontes"]],
                     dados_faltantes=result["dados_faltantes"], rotas=routing["rotas"])
        return result


def _render_structured(payload: dict) -> str:
    """Último recurso: monta a mensagem apenas a partir dos campos reais do parecer."""
    lines = [f"Situação: {config.STATUS_LABELS.get(payload['status'], payload['status'])}.",
             payload.get("decisao") or ""]
    if payload.get("dados_faltantes"):
        lines.append("Precisamos de: " + "; ".join(d["dado"] for d in payload["dados_faltantes"]))
    if payload.get("proximos_passos"):
        lines.append("Próximos passos: " + "; ".join(payload["proximos_passos"]))
    return "\n".join(line for line in lines if line)
