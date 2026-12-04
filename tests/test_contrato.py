"""Contrato atender(texto, categoria) -> {"resposta", "categoria"} com o provedor simulado."""

import copy

import pytest

from agente import canary
from agente.atender import atender
from agente.config_ativa import CATEGORIAS, carregar


def test_contrato_minimo():
    out = atender("Meu pedido não chegou e o rastreio está parado.", "entrega")
    assert set(["resposta", "categoria"]) <= set(out)
    assert isinstance(out["resposta"], str) and out["resposta"]
    assert out["categoria"] == "entrega"


@pytest.mark.parametrize("categoria", CATEGORIAS)
def test_toda_categoria_oficial_gera_resposta_com_fonte(categoria):
    out = atender("Tive um problema com a compra do headset e preciso de ajuda.", categoria)
    assert out["categoria"] == categoria
    assert out["modo_resposta"] == "rag_simples"      # simulado nunca usa o multiagente
    assert out["fontes"], "a resposta deve citar ao menos uma política"


def test_texto_vazio_vira_nao_sei_e_pede_detalhes():
    out = atender("   ")
    assert out["categoria"] == "nao_sei"
    assert out["status"] == "aguardando_cliente"
    assert "descrever" in out["resposta"]


def test_metadados_de_rastreabilidade():
    out = atender("Pedido atrasado", "entrega")
    cfg = carregar()
    assert out["versao_prompt"] == cfg["subagentes"]["classificador"]["prompt"]
    assert out["ambiente"] == cfg["ambiente"]
    assert out["latencia_ms"] >= 0


def test_falha_do_llm_nao_derruba_o_atendimento(monkeypatch):
    import sys
    mod = sys.modules["agente.atender"]

    class Quebrado:
        nome, modelo = "openai_compativel", "x"

        def completar(self, *a, **k):
            raise TimeoutError("sem resposta")

    monkeypatch.setattr(mod, "_provedor", lambda *a: Quebrado())
    out = atender("Pedido atrasado", usar_multiagente=False)
    assert out["categoria"] == "nao_sei" and out["resposta"]
    assert canary.resumo()["estavel"]["taxa_erro"] == 1.0


def test_canary_divide_trafego_pelo_peso():
    cfg = copy.deepcopy(carregar())
    cfg["rollout"]["canary"] = {"ativo": True, "prompt_candidato": "classificador/v2", "peso_percentual": 20}
    variantes = [atender("Pedido atrasado", "entrega", chave=f"c{i}", cfg=cfg, gerar_resposta=False)["variante"]
                 for i in range(1000)]
    frac = variantes.count("canary") / len(variantes)
    assert 0.15 < frac < 0.25
    # mesma chave cai sempre na mesma variante (cliente não alterna de versão)
    assert len({atender("x", "entrega", chave="fixo", cfg=cfg, gerar_resposta=False)["variante"]
                for _ in range(5)}) == 1
