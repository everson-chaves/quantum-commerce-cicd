"""Contrato do agente da Quantum Commerce usado pela esteira.

    atender(texto, categoria=None) -> {"resposta": "...", "categoria": "...", ...}

- texto: texto do chamado (e-mail/reclamação do cliente).
- categoria: categoria que chegou junto com o chamado (marcada pelo cliente ou
  vinda de um sistema anterior). É só um indício: o classificador decide.
  No provedor simulado ela vira a resposta do stub.

Fluxo: classificador (prompt versionado no GitOps; canary opcional)
       -> resposta:
          * multiagente do grupo (qc/: roteador + 5 subagentes com RAG), quando
            a feature flag `multiagente_ativado` está ligada e há um modelo com
            function calling;
          * senão, resposta curta com o trecho de política mais relevante
            recuperado pelo RAG (TF-IDF, sem LLM).
Campos extras (versao_prompt, variante, ambiente, modo_resposta...) servem
para métricas e evidências; o contrato mínimo são `resposta` e `categoria`.
"""

from __future__ import annotations

import logging
import os
import time
from datetime import date
from functools import lru_cache

from . import canary
from .classificador import classificar
from .config_ativa import carregar, ler_prompt, params_multiagente
from .provedores import ProvedorSimulado, criar_provedor

log = logging.getLogger("agente")

ABERTURAS = {
    "entrega": "Sentimos pelo transtorno com a entrega do seu pedido.",
    "divergente_defeito": "Sentimos muito que o produto tenha chegado diferente do anunciado ou com defeito.",
    "fraude_vendedor": "Obrigado por nos avisar. Tratamos suspeitas de má-fé de vendedores com prioridade.",
    "falsificado": "Obrigado pela denúncia. Produtos falsificados não são permitidos na Quantum Commerce.",
    "artigo_proibido": "Obrigado pela denúncia. Vamos analisar o anúncio citado.",
    "devolucao_ressarcimento": "Vamos ajudar com a sua devolução ou ressarcimento.",
    "outros": "Recebemos a sua solicitação.",
    "nao_sei": "Não conseguimos identificar o assunto do seu chamado.",
}


# Termos que puxam a busca para a política da área certa (o texto do cliente sozinho
# às vezes recupera uma política vizinha, ex.: estorno quando o assunto é golpe).
TERMOS_DA_AREA = {
    "entrega": "atraso entrega prazo extravio rastreamento",
    "divergente_defeito": "produto divergente defeito garantia troca",
    "fraude_vendedor": "golpe vendedor má-fé pagamento fora da plataforma disputa segurança",
    "falsificado": "produto falsificado réplica autenticidade original",
    "artigo_proibido": "artigos proibidos anúncio denúncia itens não permitidos",
    "devolucao_ressarcimento": "devolução reembolso estorno ressarcimento arrependimento",
    "outros": "atendimento cobrança pagamento cupom",
}


@lru_cache(maxsize=1)
def _kb():
    from qc.kb import KnowledgeBase
    return KnowledgeBase()


@lru_cache(maxsize=8)
def _provedor(provedor: str, modelo: str):
    return criar_provedor({"provedor": provedor, "modelo": modelo})


def _resposta_rag(texto: str, categoria: str) -> tuple[str, list[dict]]:
    abertura = ABERTURAS.get(categoria, ABERTURAS["outros"])
    if categoria == "nao_sei":
        return (abertura + " Pode descrever o problema com o pedido (produto, data da compra e o que aconteceu)?",
                [])
    try:
        achados = _kb().search(f"{TERMOS_DA_AREA.get(categoria, '')} {texto}", ref_date=date.today().isoformat(), k=2)
        trechos = achados.get("trechos", [])
    except Exception as exc:  # base indisponível não derruba o atendimento
        log.warning("RAG indisponível: %s", exc)
        trechos = []
    if not trechos:
        return abertura + " Um atendente vai analisar o seu caso.", []
    t = trechos[0]
    trecho = " ".join(t["texto"].split())[:420]
    resposta = (f"{abertura} Pela política vigente ({t['titulo']}): {trecho}... "
                "Se precisar, responda este chamado com o número do pedido e fotos.")
    fontes = [{"doc_id": x["doc_id"], "titulo": x["titulo"], "chunk_id": x["chunk_id"]} for x in trechos]
    return resposta, fontes


def _resposta_multiagente(texto: str, categoria: str, categoria_informada: str | None,
                          cfg: dict) -> dict:
    from qc.llm import LLM
    from qc.pipeline import QuantumCommerce
    from qc.store import Store

    modelo = cfg["subagentes"]["orquestrador"].get("modelo") or cfg["llm"]["modelo"]
    sistema = QuantumCommerce(llm=LLM(model=os.getenv("LLM_MODELO") or modelo,
                                      params_por_agente=params_multiagente(cfg)),
                              kb=_kb(), store=Store(":memory:"), persist_trace=False)
    dados = {"texto_reclamacao": texto, "classe": categoria if categoria not in ("nao_sei",) else None,
             "categoria_informada_cliente": categoria_informada}
    return sistema.handle(texto, dados=dados)


def atender(texto: str, categoria: str | None = None, *, chave: str | None = None,
            cfg: dict | None = None, gerar_resposta: bool = True,
            usar_multiagente: bool = True) -> dict:
    cfg = cfg or carregar()
    inicio = time.perf_counter()
    variante, versao_prompt = canary.escolher_variante(cfg, chave)
    cls_cfg = cfg["subagentes"]["classificador"]
    provedor = _provedor(os.getenv("LLM_PROVEDOR") or cfg["llm"]["provedor"],
                         os.getenv("LLM_MODELO") or cls_cfg.get("modelo") or cfg["llm"]["modelo"])
    if isinstance(provedor, ProvedorSimulado):
        provedor.dica = categoria
    erro = False
    try:
        rotulo, bruta = classificar(texto, provedor, ler_prompt(versao_prompt),
                                    cls_cfg.get("decodificacao", {}), categoria_informada=categoria)
    except Exception as exc:
        log.exception("falha no classificador")
        rotulo, bruta, erro = "nao_sei", f"erro: {type(exc).__name__}", True

    saida = {"categoria": rotulo, "resposta": "", "versao_prompt": versao_prompt,
             "variante": variante, "ambiente": cfg["ambiente"], "versao_config": cfg["versao_config"],
             "provedor": provedor.nome, "modelo": provedor.modelo, "saida_bruta": bruta[:200],
             "modo_resposta": None, "status": None, "fontes": []}

    if gerar_resposta:
        flags = cfg["feature_flags"]
        usar_multi = (usar_multiagente and flags.get("multiagente_ativado")
                      and provedor.nome == "openai_compativel"
                      and os.getenv("MULTIAGENTE_HABILITADO", "1") == "1" and rotulo != "nao_sei")
        if usar_multi:
            try:
                r = _resposta_multiagente(texto, rotulo, categoria, cfg)
                if r.get("status") == "erro_tecnico" or not r.get("mensagem"):
                    raise RuntimeError(r.get("erro") or "multiagente sem mensagem")
                saida.update(resposta=r["mensagem"], modo_resposta="multiagente",
                             status=r.get("status"), area=r.get("area"),
                             fontes=[{"chunk_id": f.get("chunk_id"), "titulo": f.get("titulo")}
                                     for f in r.get("fontes", [])])
            except Exception as exc:
                log.warning("multiagente falhou, usando resposta RAG: %s", exc)
                usar_multi = False
                saida["fallback"] = f"multiagente indisponível: {type(exc).__name__}: {str(exc)[:160]}"
        if not usar_multi:
            resposta, fontes = _resposta_rag(texto, rotulo)
            saida.update(resposta=resposta, fontes=fontes, modo_resposta="rag_simples",
                         status="aguardando_cliente" if rotulo == "nao_sei" else "encaminhado")

    saida["latencia_ms"] = round((time.perf_counter() - inicio) * 1000, 1)
    canary.registrar(variante, rotulo, saida["latencia_ms"], erro=erro)
    return saida
