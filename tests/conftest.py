import os

import pytest


def pytest_configure(config):
    # Testes unitários nunca chamam LLM: forçam o provedor simulado, mesmo que o
    # .env local aponte para um endpoint real. Só `pytest -m eval` usa o LLM do ambiente.
    if config.option.markexpr != "eval":
        os.environ["LLM_PROVEDOR"] = "simulado"


@pytest.fixture(autouse=True)
def _zera_metricas():
    from agente import canary
    canary.zerar()
    yield
