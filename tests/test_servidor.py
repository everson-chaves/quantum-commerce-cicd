"""API publicada: rotas usadas pelo front, pelo smoke test e pelo juiz do canary."""

import pytest


@pytest.fixture()
def cliente():
    from servidor import app
    return app.test_client()


def test_health(cliente):
    r = cliente.get("/health")
    assert r.status_code == 200 and r.json["status"] == "ok"


def test_versao_expoe_prompt_e_config(cliente):
    v = cliente.get("/versao").json
    assert v["prompt_classificador"].startswith("classificador/")
    assert "multiagente_ativado" in v["feature_flags"]


def test_front(cliente):
    r = cliente.get("/")
    assert r.status_code == 200 and b"api/atender" in r.data


def test_api_atender(cliente):
    r = cliente.post("/api/atender", json={"texto": "O pedido não chegou", "categoria": "entrega"})
    assert r.status_code == 200
    assert r.json["categoria"] == "entrega" and r.json["resposta"]


def test_api_valida_entrada(cliente):
    assert cliente.post("/api/atender", json={}).status_code == 400
    assert cliente.post("/api/atender", json={"texto": "x" * 5000}).status_code == 413


def test_metricas_por_variante(cliente):
    cliente.post("/api/atender", json={"texto": "O pedido não chegou", "categoria": "entrega"})
    m = cliente.get("/metricas").json
    assert m["variantes"]["estavel"]["requisicoes"] == 1
