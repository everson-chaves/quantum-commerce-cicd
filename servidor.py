"""API + front do agente publicado (Azure Web Apps).

    gunicorn --bind=0.0.0.0 --timeout 600 servidor:app     (Azure)
    python servidor.py                                     (local: http://127.0.0.1:8000)

Rotas:
  GET  /             front para consumo do agente (front/index.html)
  POST /api/atender  {"texto": "...", "categoria": "opcional"} -> resposta do agente
  GET  /health       disponibilidade (usado pelo smoke test e pelo Azure)
  GET  /versao       ambiente, versão da config GitOps, prompt ativo, commit
  GET  /metricas     contadores por variante (estável x canary) para o juiz do canary
"""

from __future__ import annotations

import json
import logging
import os

from flask import Flask, jsonify, request, send_from_directory

from agente import canary
from agente.atender import atender
from agente.config_ativa import carregar

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
app = Flask(__name__, static_folder=None)
FRONT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "front")
CFG = carregar()  # falha no startup se o agents.yaml do ambiente for inválido


def _commit() -> str:
    """Commit implantado: config/build.json (gravado pela esteira) ou $GIT_COMMIT."""
    arq = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config", "build.json")
    try:
        with open(arq, encoding="utf-8") as f:
            return json.load(f).get("commit", "local")
    except (OSError, ValueError):
        return os.getenv("GIT_COMMIT", "local")


COMMIT = _commit()


def _versao() -> dict:
    return {"ambiente": CFG["ambiente"], "versao_config": CFG["versao_config"],
            "arquivo_config": CFG.get("_arquivo"),
            "prompt_classificador": CFG["subagentes"]["classificador"]["prompt"],
            "canary": CFG["rollout"]["canary"],
            "feature_flags": CFG["feature_flags"],
            "provedor": os.getenv("LLM_PROVEDOR") or CFG["llm"]["provedor"],
            "modelo": os.getenv("LLM_MODELO") or CFG["llm"]["modelo"],
            "commit": COMMIT}


@app.get("/")
def index():
    return send_from_directory(FRONT, "index.html")


@app.get("/health")
def health():
    return jsonify({"status": "ok", "ambiente": CFG["ambiente"], "commit": COMMIT})


@app.get("/versao")
def versao():
    return jsonify(_versao())


@app.get("/metricas")
def metricas():
    return jsonify({"versao": _versao(), "variantes": canary.resumo()})


@app.post("/api/atender")
def api_atender():
    dados = request.get_json(silent=True) or request.form or {}
    texto = (dados.get("texto") or "").strip()
    if not texto:
        return jsonify({"erro": "Informe o texto do chamado no campo 'texto'."}), 400
    if len(texto) > 4000:
        return jsonify({"erro": "Texto acima de 4000 caracteres."}), 413
    categoria = (dados.get("categoria") or "").strip() or None
    multi = dados.get("multiagente", True) not in (False, "false", "0")
    saida = atender(texto, categoria, chave=dados.get("id_chamado"), cfg=CFG, usar_multiagente=multi)
    return jsonify(saida)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.getenv("PORT", "8000")), debug=False)
