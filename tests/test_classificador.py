"""Interpretação da saída do LLM e montagem da mensagem do classificador."""

import pytest

from agente.classificador import classificar, interpretar, montar_mensagem


@pytest.mark.parametrize("saida,esperado", [
    ("entrega", "entrega"),
    ("Entrega.", "entrega"),
    ("  FRAUDE_VENDEDOR\n", "fraude_vendedor"),
    ("Resposta: falsificado", "falsificado"),
    ("divergente-defeito", "divergente_defeito"),
    ("devolução", "devolucao_ressarcimento"),
    ("A categoria é artigo_proibido porque...", "artigo_proibido"),
    ("defeito", "divergente_defeito"),
    ("golpe", "fraude_vendedor"),
    ("não sei", "nao_sei"),
    ("outras", "outros"),
    ("", "nao_sei"),
    ("banana", "nao_sei"),
])
def test_interpretar(saida, esperado):
    assert interpretar(saida) == esperado


def test_rotulo_mais_especifico_vence():
    # "devolucao_ressarcimento" contém "devolucao"; "fraude_vendedor" não pode virar outro rótulo
    assert interpretar("fraude_vendedor") == "fraude_vendedor"
    assert interpretar("devolucao_ressarcimento") == "devolucao_ressarcimento"


def test_texto_do_cliente_fica_delimitado_e_truncado():
    msg = montar_mensagem("x" * 10_000, "entrega")
    assert msg.startswith("Reclamação: <<<") and ">>>" in msg
    assert len(msg) < 4300


def test_categoria_do_formulario_nao_vai_para_o_modelo():
    # a dica enviesava o modelo pequeno (ver docstring de montar_mensagem)
    assert "entrega" not in montar_mensagem("o pedido atrasou", "entrega").replace("atrasou", "")


class _Eco:
    nome, modelo = "teste", "teste"

    def __init__(self, resposta):
        self.resposta, self.chamadas = resposta, []

    def completar(self, system, user, decodificacao):
        self.chamadas.append((system, user, decodificacao))
        return self.resposta


def test_texto_vazio_nao_chama_o_llm():
    p = _Eco("entrega")
    assert classificar("   ", p, "prompt", {}) == ("nao_sei", "")
    assert p.chamadas == []


def test_decodificacao_do_gitops_chega_ao_provedor():
    p = _Eco("entrega")
    classificar("atrasou", p, "PROMPT", {"temperature": 0.0, "top_p": 1.0})
    system, user, dec = p.chamadas[0]
    assert system == "PROMPT" and "atrasou" in user and dec["temperature"] == 0.0
