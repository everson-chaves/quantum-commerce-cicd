"""Regra do agent gate (função pura) e leitura do golden dataset."""

from agent_gate import avaliar, calibrar, ler_golden

LIM = {"pisos": {"a": 0.7, "b": 0.7}, "piso_media_geral": 0.6, "max_taxa_nao_sei": 0.2,
       "tolerancia_regressao_pp": 10, "baseline": {"acertos": {"a": 0.8, "b": 0.8}}}


def _res(classe, acertos, n=10, nao_sei=0):
    out = [{"esperado": classe, "obtido": classe}] * acertos
    out += [{"esperado": classe, "obtido": "nao_sei"}] * nao_sei
    out += [{"esperado": classe, "obtido": "outra"}] * (n - acertos - nao_sei)
    return out


def test_aprova_quando_todas_as_categorias_passam():
    v = avaliar(_res("a", 8) + _res("b", 8), LIM)
    assert v["aprovado"] and v["media_geral"] == 0.8


def test_reprova_categoria_abaixo_do_piso_mesmo_com_media_melhor():
    # a sobe para 100%, b cai para 60%: média 80% (= baseline), mas b viola piso e tolerância
    v = avaliar(_res("a", 10) + _res("b", 6), LIM)
    assert not v["aprovado"]
    assert any(x.startswith("b:") for x in v["violacoes"])
    assert v["categorias"]["a"]["ok"] and not v["categorias"]["b"]["ok"]


def test_reprova_queda_maior_que_a_tolerancia_mesmo_acima_do_piso():
    lim = {**LIM, "baseline": {"acertos": {"a": 0.95, "b": 0.8}}}
    v = avaliar(_res("a", 8, n=10) + _res("b", 8), lim)    # a: 95% -> 80% (queda de 15 p.p.)
    assert not v["aprovado"]
    assert "caiu 15 p.p." in " ".join(v["violacoes"])


def test_reprova_excesso_de_nao_sei():
    lim = {**LIM, "pisos": {}, "baseline": {}, "max_taxa_nao_sei": 0.1}
    v = avaliar([{"esperado": "entrega", "obtido": "nao_sei"}] * 3 + [{"esperado": "entrega", "obtido": "entrega"}] * 7, lim)
    assert not v["aprovado"] and v["taxa_nao_sei"] == 0.3


def test_calibracao_piso_e_baseline_menos_10pp_multiplo_de_5():
    v = avaliar(_res("a", 9) + _res("b", 7), {"pisos": {}, "baseline": {}})
    novo = calibrar(v, LIM, "classificador/v1")
    assert novo["pisos"] == {"a": 0.8, "b": 0.6}
    assert novo["baseline"]["acertos"] == {"a": 0.9, "b": 0.7}


def test_golden_tem_200_chamados_e_amostra_estratificada():
    tudo = ler_golden()
    assert len(tudo) == 200
    amostra = ler_golden(amostra=3)
    classes = {r["classe"] for r in tudo}
    assert len(amostra) == 3 * len(classes)
    assert ler_golden(amostra=3) == amostra   # determinística


def test_gate_simulado_aprova(tmp_path, monkeypatch):
    import agent_gate
    monkeypatch.setattr(agent_gate, "SAIDA", tmp_path)
    assert agent_gate.main(["--simulado", "--amostra", "2", "--workers", "1"]) == 0
    assert (tmp_path / "relatorio.json").exists()
