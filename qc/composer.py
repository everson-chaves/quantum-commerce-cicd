"""Compositor da resposta ao cliente.

Recebe somente o que o cliente precisa saber (status, decisão, passos, dados
faltantes, limitações, títulos das fontes) — não recebe prompts internos,
scores, trechos brutos nem a conversa entre agentes. O status mostrado ao
cliente vem do parecer validado pela aplicação, não do texto gerado.
"""

from __future__ import annotations

import json

from . import config
from .llm import LLM
from .trace import Tracer

SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["mensagem"],
    "properties": {"mensagem": {"type": "string"}},
}

SYSTEM = """Você escreve a resposta final ao cliente da Quantum Commerce, em português claro,
cordial e direto (até ~180 palavras).

Use SOMENTE as informações do parecer recebido. Estrutura:
1. Uma frase dizendo a situação do chamado (coerente com o status).
2. A solução final OU o que o cliente precisa enviar para seguir OU a razão de não ser possível.
3. Os próximos passos em lista curta.
4. Se faltarem dados, peça cada um e diga por que ele é necessário; explique que basta
   responder neste mesmo chamado para corrigir ou completar as informações.

Não invente prazos, valores ou promessas. Não omita limitações ou conflitos informados.
Não mencione agentes, ferramentas, RAG, scores ou ids internos."""


def compose(llm: LLM, tracer: Tracer, payload: dict) -> str:
    view = {
        "status": payload["status"],
        "status_legivel": config.STATUS_LABELS.get(payload["status"], payload["status"]),
        "area": config.AREA_LABELS.get(payload.get("area") or "", "Atendimento"),
        "decisao": payload.get("decisao"),
        "proximos_passos": payload.get("proximos_passos", []),
        "dados_faltantes": payload.get("dados_faltantes", []),
        "limitacoes": payload.get("limitacoes_e_conflitos", []),
        "politicas_consultadas": sorted({f"{f['titulo']}"
                                         for f in payload.get("fontes", [])}),
        "pergunta_de_esclarecimento": payload.get("pergunta"),
    }
    tracer.event("composer_input", "compositor", visao_do_cliente=view)
    out = llm.structured(agent="compositor", tracer=tracer, schema=SCHEMA,
                         schema_name="resposta_cliente",
                         messages=[{"role": "system", "content": SYSTEM},
                                   {"role": "user", "content": json.dumps(view, ensure_ascii=False)}])
    message = (out.get("mensagem") or "").strip()
    if not message:
        tracer.event("composer_empty", "aplicacao")
    return message
