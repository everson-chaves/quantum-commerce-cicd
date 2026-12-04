"""Decisão do juiz do canary e edição do GitOps de produção."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import canary_juiz as juiz  # noqa: E402

EST = {"requisicoes": 900, "taxa_erro": 0.0, "taxa_nao_sei": 0.02, "latencia_p95_ms": 800,
       "distribuicao": {"entrega": 0.3, "fraude_vendedor": 0.15, "outros": 0.55}}


def test_promove_canary_saudavel():
    can = {**EST, "requisicoes": 100}
    assert juiz.julgar(EST, can)[0] == "promover"


def test_rollback_por_regressao_silenciosa():
    can = {**EST, "requisicoes": 100, "distribuicao": {"entrega": 0.25, "fraude_vendedor": 0.0, "outros": 0.75}}
    decisao, motivos = juiz.julgar(EST, can)
    assert decisao == "rollback" and any("outros" in m or "fraude" in m for m in motivos)


def test_aguarda_com_pouca_amostra():
    assert juiz.julgar(EST, {**EST, "requisicoes": 10})[0] == "aguardar"


def test_aplicar_promover_e_rollback(tmp_path, monkeypatch):
    original = juiz.PROD.read_text(encoding="utf-8")
    arq = tmp_path / "agents.yaml"
    arq.write_text(original.replace("ativo: false", "ativo: true", 1)
                   .replace("prompt_candidato: classificador/v1", "prompt_candidato: classificador/v2"),
                   encoding="utf-8")
    monkeypatch.setattr(juiz, "PROD", arq)
    juiz.aplicar("promover")
    txt = arq.read_text(encoding="utf-8")
    assert "prompt: classificador/v2" in txt.split("orquestrador")[0]
    assert "ativo: false" in txt
