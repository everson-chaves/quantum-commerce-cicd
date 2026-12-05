"""Classificador da esteira: texto do chamado -> uma das categorias oficiais.

O prompt é versionado (agente/prompts/classificador/vN.md) e a versão ativa
vem do GitOps. A saída do LLM passa por `interpretar`, que aceita variações
comuns de modelos pequenos (maiúsculas, acento, pontuação, sinônimos) e cai em
"nao_sei" quando não reconhece nada — nunca inventa uma categoria.
"""

from __future__ import annotations

import re
import unicodedata

from .config_ativa import ROTULOS

MAX_CHARS = 4000

SINONIMOS = {
    "divergente": "divergente_defeito",
    "defeito": "divergente_defeito",
    "fraude": "fraude_vendedor",
    "golpe": "fraude_vendedor",
    "falso": "falsificado",
    "replica": "falsificado",
    "proibido": "artigo_proibido",
    "devolucao": "devolucao_ressarcimento",
    "reembolso": "devolucao_ressarcimento",
    "ressarcimento": "devolucao_ressarcimento",
    "atraso": "entrega",
    "outro": "outros",
    "outras": "outros",
    "outra": "outros",
    "naosei": "nao_sei",
}


def _normalizar(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode()
    return texto.lower().strip()


def interpretar(saida: str) -> str:
    """Extrai o rótulo da resposta do modelo."""
    s = _normalizar(saida).replace("-", "_")
    s = re.sub(r"^(resposta|categoria|rotulo)\s*:\s*", "", s)
    tokens = re.findall(r"[a-z_]+", s)
    for tok in tokens:                       # rótulo exato primeiro
        if tok in ROTULOS:
            return tok
    juntos = s.replace(" ", "_")
    for rot in sorted(ROTULOS, key=len, reverse=True):
        if rot in juntos:
            return rot
    for tok in tokens:
        if tok.replace("_", "") in SINONIMOS:
            return SINONIMOS[tok.replace("_", "")]
        if tok in SINONIMOS:
            return SINONIMOS[tok]
    return "nao_sei"


def montar_mensagem(texto: str, categoria_informada: str | None = None) -> str:
    """A categoria marcada pelo cliente NÃO vai para o modelo. Na calibração com o
    llama3.2:3b, mandar a dica com o aviso "pode estar errada" fez o modelo fugir
    dela: 8% de acerto quando a dica estava certa contra 49% quando estava errada.
    O parâmetro fica na assinatura só por compatibilidade."""
    texto = (texto or "").strip()[:MAX_CHARS]
    return f"Reclamação: <<<{texto}>>>\nResposta:"


def classificar(texto: str, provedor, prompt: str, decodificacao: dict,
                categoria_informada: str | None = None) -> tuple[str, str]:
    """Devolve (rotulo, saida_bruta_do_modelo)."""
    if not (texto or "").strip():
        return "nao_sei", ""
    bruta = provedor.completar(prompt, montar_mensagem(texto, categoria_informada), decodificacao)
    return interpretar(bruta), bruta
