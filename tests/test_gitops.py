"""O repositório GitOps precisa estar sempre válido: a esteira empacota estes arquivos."""

import copy
from pathlib import Path

import pytest
import yaml

from agente.config_ativa import carregar, params_multiagente, validar

ROOT = Path(__file__).resolve().parent.parent
AMBIENTES = {"staging": "staging", "prod": "producao"}


@pytest.mark.parametrize("pasta,ambiente", AMBIENTES.items())
def test_agents_yaml_valido(pasta, ambiente):
    cfg = yaml.safe_load((ROOT / "gitops" / pasta / "agents.yaml").read_text(encoding="utf-8"))
    assert validar(cfg) == []
    assert cfg["ambiente"] == ambiente


def test_prompt_inexistente_e_rejeitado():
    cfg = copy.deepcopy(carregar(str(ROOT / "gitops" / "staging" / "agents.yaml")))
    cfg["subagentes"]["classificador"]["prompt"] = "classificador/v99"
    assert any("não existe" in e for e in validar(cfg))


def test_decodificacao_fora_da_faixa_e_rejeitada():
    cfg = copy.deepcopy(carregar(str(ROOT / "gitops" / "staging" / "agents.yaml")))
    cfg["subagentes"]["compositor"]["decodificacao"]["temperature"] = 3
    assert validar(cfg)


def test_canary_com_peso_alto_e_rejeitado():
    cfg = copy.deepcopy(carregar(str(ROOT / "gitops" / "prod" / "agents.yaml")))
    cfg["rollout"]["canary"].update(ativo=True, peso_percentual=80, prompt_candidato="classificador/v2")
    assert any("peso" in e for e in validar(cfg))


def test_params_chegam_aos_subagentes_do_multiagente():
    p = params_multiagente(carregar(str(ROOT / "gitops" / "staging" / "agents.yaml")))
    assert "especialista_entrega" in p and "compositor" in p and "classificador" in p


def test_max_tokens_do_classificador_da_esteira_nao_vaza_para_o_multiagente():
    # regressão encontrada em produção: max_tokens 12 cortava o JSON do classificador do qc
    p = params_multiagente(carregar(str(ROOT / "gitops" / "staging" / "agents.yaml")))
    assert all("max_tokens" not in v for v in p.values())


def test_llm_do_multiagente_aplica_decodificacao_por_agente():
    from qc.llm import LLM
    llm = LLM(client=object(), model="x", params_por_agente={"padrao": {"temperature": 0.2},
                                                           "compositor": {"temperature": 0.4, "foo": 1}})
    assert llm._params("orquestrador") == {"temperature": 0.2}
    assert llm._params("compositor") == {"temperature": 0.4}
