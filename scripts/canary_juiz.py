"""Juiz do canary em produção (bônus de rollout).

Lê /metricas do app de produção, compara a variante canary com a estável e
decide PROMOVER ou ROLLBACK. Com --aplicar, edita gitops/prod/agents.yaml
(o commit desse arquivo é o deploy/rollback, via esteira).

    python scripts/canary_juiz.py https://qc-agente-prd.azurewebsites.net
    python scripts/canary_juiz.py <url> --gerar-trafego 300      # dispara chamados do golden
    python scripts/canary_juiz.py <url> --aplicar

Critérios (mesma lógica do repositório canary-deploy-ia):
  - mínimo de requisições no canary (evita decidir com amostra pequena / cold start)
  - taxa de erro: canary <= 2% e no máximo 1 p.p. acima da estável
  - latência p95: canary <= 1,5 x estável
  - taxa de "nao_sei": no máximo 3 p.p. acima da estável
  - distribuição das categorias: nenhuma muda mais que 15 p.p. (regressão silenciosa)
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROD = ROOT / "gitops" / "prod" / "agents.yaml"


def get(url):
    with urllib.request.urlopen(url, timeout=60) as r:
        return json.loads(r.read().decode())


def post(url, dados):
    req = urllib.request.Request(url, data=json.dumps(dados).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read().decode())


def julgar(est: dict, can: dict, minimo: int = 50) -> tuple[str, list[str]]:
    motivos = []
    if can["requisicoes"] < minimo:
        return "aguardar", [f"canary com {can['requisicoes']} requisições (mínimo {minimo})"]
    if can["taxa_erro"] > 0.02 or can["taxa_erro"] > est["taxa_erro"] + 0.01:
        motivos.append(f"taxa de erro {can['taxa_erro']:.1%} (estável {est['taxa_erro']:.1%})")
    if est.get("latencia_p95_ms") and can.get("latencia_p95_ms") and can["latencia_p95_ms"] > 1.5 * est["latencia_p95_ms"]:
        motivos.append(f"p95 {can['latencia_p95_ms']:.0f} ms > 1,5 x {est['latencia_p95_ms']:.0f} ms")
    if can["taxa_nao_sei"] > est["taxa_nao_sei"] + 0.03:
        motivos.append(f"nao_sei {can['taxa_nao_sei']:.1%} vs {est['taxa_nao_sei']:.1%}")
    for cat in set(est["distribuicao"]) | set(can["distribuicao"]):
        d = abs(can["distribuicao"].get(cat, 0) - est["distribuicao"].get(cat, 0))
        if d > 0.15:
            motivos.append(f"distribuição de '{cat}' mudou {d * 100:.0f} p.p.")
    return ("rollback" if motivos else "promover"), motivos


def aplicar(decisao: str) -> None:
    txt = PROD.read_text(encoding="utf-8")
    cand = re.search(r"prompt_candidato:\s*(\S+)", txt).group(1)
    if decisao == "promover":
        txt = re.sub(r"(classificador:\s*\n\s*prompt:\s*)\S+", rf"\g<1>{cand}", txt, count=1)
    txt = re.sub(r"(canary:\s*\n\s*ativo:\s*)true", r"\g<1>false", txt, count=1)
    PROD.write_text(txt, encoding="utf-8")
    print(f"gitops/prod/agents.yaml atualizado ({decisao}). Faça commit + PR para a esteira aplicar.")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("url")
    ap.add_argument("--gerar-trafego", type=int, default=0)
    ap.add_argument("--minimo", type=int, default=50)
    ap.add_argument("--aplicar", action="store_true")
    a = ap.parse_args()
    base = a.url.rstrip("/")
    if a.gerar_trafego:
        with (ROOT / "agente" / "golden" / "chamados.csv").open(encoding="utf-8") as f:
            linhas = list(csv.DictReader(f, delimiter=";"))
        for i in range(a.gerar_trafego):
            r = linhas[i % len(linhas)]
            post(f"{base}/api/atender", {"texto": r["texto_reclamacao"], "id_chamado": f"{r['id_reclamacao']}-{i}",
                                         "multiagente": False})
        print(f"{a.gerar_trafego} chamados enviados")
    m = get(f"{base}/metricas")["variantes"]
    if "canary" not in m:
        print("Canary inativo ou sem tráfego.")
        return 0
    decisao, motivos = julgar(m.get("estavel", {}), m["canary"], a.minimo)
    print(json.dumps(m, ensure_ascii=False, indent=2))
    print({"promover": "✅ PROMOVER", "rollback": "❌ ROLLBACK", "aguardar": "⏳ AGUARDAR"}[decisao])
    for x in motivos:
        print(" -", x)
    if a.aplicar and decisao != "aguardar":
        aplicar(decisao)
    return 1 if decisao == "rollback" else 0


if __name__ == "__main__":
    sys.exit(main())
