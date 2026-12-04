"""Smoke test pós-deploy: o agente publicado responde e é a versão esperada.

    python scripts/smoke_test.py https://qc-agente-stg.azurewebsites.net --ambiente staging --commit <sha>
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.request

ROTULOS = {"entrega", "divergente_defeito", "fraude_vendedor", "falsificado", "artigo_proibido",
           "devolucao_ressarcimento", "outros", "nao_sei"}


def pedir(url: str, dados: dict | None = None, timeout: int = 90) -> tuple[int, dict]:
    corpo = json.dumps(dados).encode() if dados is not None else None
    req = urllib.request.Request(url, data=corpo, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, json.loads(r.read().decode())


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("url")
    ap.add_argument("--ambiente", required=True, choices=["staging", "producao"])
    ap.add_argument("--commit", default=None)
    ap.add_argument("--espera", type=int, default=420, help="segundos máximos esperando o app subir")
    a = ap.parse_args()
    base = a.url.rstrip("/")

    fim = time.time() + a.espera
    while True:                                   # Azure: o primeiro start instala dependências
        try:
            st, h = pedir(f"{base}/health", timeout=30)
            if st == 200 and (not a.commit or h.get("commit") == a.commit):
                break
            print(f"aguardando versão nova (commit no ar: {h.get('commit')})")
        except Exception as exc:
            print(f"aguardando o app subir: {exc}")
        if time.time() > fim:
            print("❌ app não ficou saudável a tempo")
            return 1
        time.sleep(15)

    _, v = pedir(f"{base}/versao")
    assert v["ambiente"] == a.ambiente, f"ambiente no ar = {v['ambiente']}"
    t0 = time.time()
    st, r = pedir(f"{base}/api/atender", {"texto": "Comprei um fone há 20 dias e o pedido nunca chegou; o rastreio está parado.",
                                          "multiagente": False})
    lat = time.time() - t0
    assert st == 200 and r["categoria"] in ROTULOS and r["resposta"], r
    print(f"✅ {base} ({v['ambiente']}) · prompt {v['prompt_classificador']} · config {v['versao_config']} · "
          f"categoria={r['categoria']} · {lat:.1f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
