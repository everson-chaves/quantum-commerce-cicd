"""Contrato de entrada do chamado.

Um chamado chega como texto + dados cadastrais (mesmas colunas do
chamados-200.csv). Este módulo normaliza os campos e monta o "cadastro" que os
especialistas consultam por ferramenta. Nada aqui decide área ou resposta.

Campos usados e por quê (o resto do CSV não circula pelos agentes):
- tipo_cliente, preco ............ teto e faixa de ressarcimento
- categoria_produto, tipo_vendedor  garantia por categoria; prazo de investigação
- data_compra, data_abertura ...... prazos e VIGÊNCIA da política (data de referência)
- nome/descricao_produto, vendedor  identificação do caso
- classe .......................... classificador da plataforma (orienta o roteamento)
- categoria_informada_cliente ..... indício fraco (o cliente erra com frequência)
Não usados: tags_sistema (critério de atribuição desconhecido), avaliacao_produto
e ids (não mudam regra), para não espalhar dado irrelevante.
"""

from __future__ import annotations

from datetime import date

from . import config

CADASTRO_FIELDS = ("id_reclamacao", "tipo_cliente", "nome_produto", "descricao_produto",
                   "categoria_produto", "preco", "vendedor", "tipo_vendedor",
                   "data_compra", "data_abertura")


def _parse_price(value) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(str(value).replace("R$", "").replace(".", "").replace(",", ".").strip())
    except ValueError:
        return None


def _parse_date(value) -> str | None:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value).strip()[:10]).isoformat()
    except ValueError:
        return None


def normalize(dados: dict | None) -> dict:
    dados = {k: (str(v).strip() if v is not None else "") for k, v in (dados or {}).items()}
    out = {k: dados.get(k) or None for k in CADASTRO_FIELDS}
    out["preco"] = _parse_price(dados.get("preco"))
    out["data_compra"] = _parse_date(dados.get("data_compra"))
    out["data_abertura"] = _parse_date(dados.get("data_abertura"))
    out["classe"] = dados.get("classe") or None
    out["categoria_informada_cliente"] = dados.get("categoria_informada_cliente") or None
    return out


def reference_date(dados: dict) -> tuple[str, str]:
    """Data usada para a vigência das políticas e a origem dessa data."""
    if dados.get("data_abertura"):
        return dados["data_abertura"], "data_abertura do chamado"
    return config.DEFAULT_REF_DATE, "data atual (chamado sem data_abertura)"


def cadastro_view(dados: dict) -> dict:
    """O que a ferramenta consultar_cadastro_chamado devolve ao especialista."""
    view = {k: dados.get(k) for k in CADASTRO_FIELDS if k != "id_reclamacao"}
    view["preco_formatado"] = (f"R$ {dados['preco']:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
                               if dados.get("preco") is not None else None)
    if dados.get("data_compra") and dados.get("data_abertura"):
        view["dias_entre_compra_e_abertura"] = (date.fromisoformat(dados["data_abertura"]) -
                                                date.fromisoformat(dados["data_compra"])).days
    missing = [k for k, v in view.items() if v is None]
    view = {k: v for k, v in view.items() if v is not None}
    view["campos_nao_informados"] = missing
    return view
