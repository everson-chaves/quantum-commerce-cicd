"""Canary de prompt no nível da aplicação.

O Azure App Service só divide tráfego entre slots no plano Standard (fora da
assinatura de estudante). Por isso o canary é feito dentro do app: o
gitops/prod/agents.yaml declara o prompt candidato e o peso; cada requisição é
sorteada de forma determinística (hash da chave) e o resultado guarda qual
variante respondeu. O endpoint /metricas expõe os contadores por variante, que
scripts/canary_juiz.py compara para decidir entre promover e rollback.
"""

from __future__ import annotations

import hashlib
import threading
import uuid
from collections import defaultdict

_lock = threading.Lock()
_metricas: dict[str, dict] = defaultdict(lambda: {"requisicoes": 0, "erros": 0, "nao_sei": 0,
                                                  "latencias_ms": [], "categorias": defaultdict(int)})


def escolher_variante(cfg: dict, chave: str | None = None) -> tuple[str, str]:
    """Devolve (variante, versao_do_prompt)."""
    estavel = cfg["subagentes"]["classificador"]["prompt"]
    canary = (cfg.get("rollout") or {}).get("canary") or {}
    if not canary.get("ativo"):
        return "estavel", estavel
    chave = chave or uuid.uuid4().hex
    balde = int(hashlib.sha256(chave.encode()).hexdigest(), 16) % 100
    if balde < int(canary.get("peso_percentual", 0)):
        return "canary", canary["prompt_candidato"]
    return "estavel", estavel


def registrar(variante: str, categoria: str, latencia_ms: float, erro: bool = False) -> None:
    with _lock:
        m = _metricas[variante]
        m["requisicoes"] += 1
        m["erros"] += int(erro)
        m["nao_sei"] += int(categoria == "nao_sei")
        m["latencias_ms"].append(round(latencia_ms, 1))
        m["latencias_ms"] = m["latencias_ms"][-5000:]
        m["categorias"][categoria] += 1


def resumo() -> dict:
    with _lock:
        out = {}
        for variante, m in _metricas.items():
            lat = sorted(m["latencias_ms"])
            p95 = lat[int(0.95 * (len(lat) - 1))] if lat else None
            n = m["requisicoes"] or 1
            out[variante] = {
                "requisicoes": m["requisicoes"],
                "taxa_erro": round(m["erros"] / n, 4),
                "taxa_nao_sei": round(m["nao_sei"] / n, 4),
                "latencia_p95_ms": p95,
                "distribuicao": {k: round(v / n, 4) for k, v in m["categorias"].items()},
            }
        return out


def zerar() -> None:
    with _lock:
        _metricas.clear()
