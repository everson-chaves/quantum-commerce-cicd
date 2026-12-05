"""Tira os prints de evidência da entrega com um navegador real (Playwright).

Roda no workflow .github/workflows/evidencias.yml (push na branch `evidencias`
ou workflow_dispatch). Salva PNGs em runtime/evidencias/, publicados como artefato.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

REPO = os.getenv("GITHUB_REPOSITORY", "everson-chaves/quantum-commerce-cicd")
PRD = "https://" + os.getenv("APP_PRD", "qc-agente-abe2-prd") + ".azurewebsites.net"
STG = "https://" + os.getenv("APP_STG", "qc-agente-abe2-stg") + ".azurewebsites.net"
PR = os.getenv("PR_DEMO", "1")
OUT = Path("runtime/evidencias")
OUT.mkdir(parents=True, exist_ok=True)


def api(caminho: str) -> dict:
    req = urllib.request.Request(f"https://api.github.com/repos/{REPO}/{caminho}",
                                 headers={"Authorization": f"Bearer {os.getenv('GITHUB_TOKEN', '')}",
                                          "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode())


def ultimo_run(workflow: str, evento: str | None = None) -> str | None:
    runs = api(f"actions/workflows/{workflow}/runs?status=success&per_page=20")["workflow_runs"]
    runs = [r for r in runs if not evento or r["event"] == evento]
    return runs[0]["html_url"] if runs else None


def main() -> int:
    alvos = [
        ("01-repositorio", f"https://github.com/{REPO}", None),
        ("02-pr-gate-reprovado-conversa", f"https://github.com/{REPO}/pull/{PR}", None),
        ("03-pr-gate-reprovado-checks", f"https://github.com/{REPO}/pull/{PR}/checks", None),
    ]
    deploy = ultimo_run("deploy.yml")
    calib = ultimo_run("ci.yml", "workflow_dispatch")
    if deploy:
        alvos.append(("04-deploy-staging-producao", deploy, None))
    if calib:
        alvos.append(("05-ci-gate-aprovado-calibracao", calib, None))
    alvos += [
        ("06-versao-staging", f"{STG}/versao", None),
        ("07-versao-producao", f"{PRD}/versao", None),
        ("09-gitops", f"https://github.com/{REPO}/tree/main/gitops", None),
        ("10-actions", f"https://github.com/{REPO}/actions", None),
    ]
    falhas = []
    with sync_playwright() as pw:
        nav = pw.chromium.launch()
        pag = nav.new_page(viewport={"width": 1440, "height": 900}, locale="pt-BR")
        for nome, url, _ in alvos:
            try:
                pag.goto(url, wait_until="networkidle", timeout=120_000)
                pag.wait_for_timeout(1500)
                pag.screenshot(path=str(OUT / f"{nome}.png"), full_page=True)
                print(f"ok   {nome}  {url}")
            except Exception as exc:
                falhas.append(nome)
                print(f"FALHA {nome}  {url}: {exc}")

        # 08: front em produção respondendo um chamado (multiagente ligado)
        try:
            pag.goto(PRD, wait_until="networkidle", timeout=180_000)
            pag.fill("#texto", "Comprei um headset há 20 dias, o prazo era de 9 dias úteis e o pedido nunca chegou. "
                               "O rastreio está parado desde a semana passada.")
            pag.click("#enviar")
            pag.wait_for_selector("#resultado .cat", timeout=180_000)
            pag.wait_for_timeout(800)
            pag.screenshot(path=str(OUT / "08-front-producao.png"), full_page=True)
            print("ok   08-front-producao")
        except Exception as exc:
            falhas.append("08-front-producao")
            pag.screenshot(path=str(OUT / "08-front-producao-erro.png"), full_page=True)
            print(f"FALHA 08-front-producao: {exc}")
        nav.close()
    print(f"{len(list(OUT.glob('*.png')))} prints em {OUT}; falhas: {falhas or 'nenhuma'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
