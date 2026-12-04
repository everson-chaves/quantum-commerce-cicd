"""Agent gate: bloqueia o merge quando o classificador piora em QUALQUER categoria.

    python agent_gate.py                         # avalia a config de staging (a do PR)
    python agent_gate.py --amostra 5             # rápido, 5 chamados por categoria
    python agent_gate.py --prompt classificador/v2
    python agent_gate.py --calibrar              # mede e grava baseline + pisos no limites.yaml
    python agent_gate.py --simulado              # stub (prova a mecânica; acerta sempre)

Lê agente/golden/chamados.csv e agente/golden/limites.yaml. Escreve o relatório
em runtime/gate/relatorio.json e um resumo Markdown no $GITHUB_STEP_SUMMARY.
Código de saída 1 = reprovado (o GitHub bloqueia o merge com o check obrigatório).
"""

from __future__ import annotations

import argparse
import copy
import csv
import json
import math
import os
import random
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent
GOLDEN = ROOT / "agente" / "golden" / "chamados.csv"
LIMITES = ROOT / "agente" / "golden" / "limites.yaml"
SAIDA = ROOT / "runtime" / "gate"

OFICIAIS = ("entrega", "divergente_defeito", "fraude_vendedor", "falsificado",
            "artigo_proibido", "devolucao_ressarcimento")


# ---------------------------------------------------------------- dados
def ler_golden(caminho: Path = GOLDEN, amostra: int | None = None, semente: int = 7) -> list[dict]:
    with caminho.open(encoding="utf-8") as f:
        linhas = [r for r in csv.DictReader(f, delimiter=";") if r.get("classe")]
    if not amostra:
        return linhas
    por = defaultdict(list)
    for r in linhas:
        por[r["classe"]].append(r)
    rnd = random.Random(semente)
    out = []
    for classe in sorted(por):
        itens = por[classe][:]
        rnd.shuffle(itens)
        out += itens[:amostra]
    return out


# ---------------------------------------------------------------- regra (pura, testada)
def avaliar(resultados: list[dict], limites: dict) -> dict:
    """resultados: [{"esperado": str, "obtido": str}]. Devolve o veredito completo."""
    por = defaultdict(lambda: {"n": 0, "acertos": 0, "nao_sei": 0})
    for r in resultados:
        c = por[r["esperado"]]
        c["n"] += 1
        c["acertos"] += int(r["obtido"] == r["esperado"])
        c["nao_sei"] += int(r["obtido"] == "nao_sei")

    pisos = limites.get("pisos", {})
    base = (limites.get("baseline") or {}).get("acertos") or {}
    tol = float(limites.get("tolerancia_regressao_pp", 10)) / 100
    violacoes, categorias = [], {}
    for classe in sorted(por):
        c = por[classe]
        acc = c["acertos"] / c["n"]
        piso = pisos.get(classe)
        ref = base.get(classe)
        linha = {"n": c["n"], "acerto": round(acc, 4), "piso": piso, "baseline": ref,
                 "queda_pp": round((ref - acc) * 100, 1) if ref is not None else None, "ok": True}
        if piso is not None and acc + 1e-9 < piso:
            linha["ok"] = False
            violacoes.append(f"{classe}: acerto {acc:.0%} abaixo do piso {piso:.0%}")
        if ref is not None and acc + 1e-9 < ref - tol:
            linha["ok"] = False
            violacoes.append(f"{classe}: caiu {(ref - acc) * 100:.0f} p.p. vs baseline "
                             f"({ref:.0%} -> {acc:.0%}); tolerância {tol * 100:.0f} p.p.")
        categorias[classe] = linha

    total = sum(c["n"] for c in por.values()) or 1
    media = sum(c["acertos"] for c in por.values()) / total
    oficiais_n = sum(por[c]["n"] for c in OFICIAIS if c in por) or 1
    taxa_nao_sei = sum(por[c]["nao_sei"] for c in OFICIAIS if c in por) / oficiais_n
    piso_media = float(limites.get("piso_media_geral", 0))
    max_ns = float(limites.get("max_taxa_nao_sei", 1))
    if media + 1e-9 < piso_media:
        violacoes.append(f"média geral {media:.0%} abaixo do piso {piso_media:.0%}")
    if taxa_nao_sei > max_ns + 1e-9:
        violacoes.append(f"taxa de 'nao_sei' {taxa_nao_sei:.0%} acima do máximo {max_ns:.0%}")

    media_base = None
    if base:
        n_base = {k: por[k]["n"] for k in base if k in por}
        if n_base:
            media_base = sum(base[k] * n for k, n in n_base.items()) / sum(n_base.values())
    return {"aprovado": not violacoes, "violacoes": violacoes, "categorias": categorias,
            "media_geral": round(media, 4), "media_baseline": round(media_base, 4) if media_base else None,
            "taxa_nao_sei": round(taxa_nao_sei, 4), "total": total}


def calibrar(veredito: dict, limites: dict, prompt: str, margem_pp: float = 10,
             minimo: float = 0.5) -> dict:
    novo = copy.deepcopy(limites)
    acertos = {k: v["acerto"] for k, v in veredito["categorias"].items()}
    def piso(acc: float) -> float:
        # baseline - margem (múltiplo de 5 p.p.); nunca abaixo do mínimo, a não ser que a
        # própria versão aprovada já esteja abaixo dele (o piso não pode reprovar o baseline).
        abaixo = math.floor((acc - margem_pp / 100) * 20 + 1e-9) / 20
        return round(max(abaixo, min(minimo, math.floor(acc * 20 + 1e-9) / 20)), 2)

    novo["pisos"] = {k: piso(v) for k, v in acertos.items()}
    novo["piso_media_geral"] = piso(veredito["media_geral"])
    fracas = [k for k, v in acertos.items() if v < minimo]
    if fracas:
        print(f"ATENÇÃO: categorias abaixo de {minimo:.0%} no baseline: {', '.join(fracas)} "
              "(o piso ficou no acerto atual; melhore o prompt ou o modelo).", file=sys.stderr)
    novo["baseline"] = {"prompt": prompt, "medido_em": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                        "acertos": acertos}
    return novo


# ---------------------------------------------------------------- relatório
def markdown(v: dict, contexto: dict) -> str:
    icone = "✅ APROVADO" if v["aprovado"] else "❌ REPROVADO"
    linhas = [f"## Agent gate — {icone}", "",
              f"Prompt avaliado: `{contexto['prompt']}` · modelo `{contexto['modelo']}` · "
              f"{v['total']} chamados · {contexto['segundos']:.0f}s", "",
              "| categoria | n | acerto | piso | baseline | queda (p.p.) | |",
              "|---|---|---|---|---|---|---|"]
    for k, c in v["categorias"].items():
        fmt = lambda x: f"{x:.0%}" if isinstance(x, (int, float)) else "—"  # noqa: E731
        linhas.append(f"| {k} | {c['n']} | {c['acerto']:.0%} | {fmt(c['piso'])} | {fmt(c['baseline'])} | "
                      f"{c['queda_pp'] if c['queda_pp'] is not None else '—'} | {'✅' if c['ok'] else '❌'} |")
    mb = f" (baseline {v['media_baseline']:.0%})" if v["media_baseline"] else ""
    linhas += ["", f"**Média geral:** {v['media_geral']:.0%}{mb} · **taxa de nao_sei:** {v['taxa_nao_sei']:.0%}"]
    if v["violacoes"]:
        linhas += ["", "### Por que reprovou", *[f"- {x}" for x in v["violacoes"]]]
        if v["media_baseline"] and v["media_geral"] >= v["media_baseline"]:
            linhas.append("- A média geral não piorou, mas a regra é por categoria: "
                          "uma categoria que regride bloqueia o merge.")
    return "\n".join(linhas) + "\n"


# ---------------------------------------------------------------- execução
def rodar(chamados: list[dict], prompt: str | None, simulado: bool, workers: int) -> list[dict]:
    from agente.atender import atender
    from agente.config_ativa import carregar

    cfg = copy.deepcopy(carregar())
    if prompt:
        cfg["subagentes"]["classificador"]["prompt"] = prompt
    cfg["rollout"]["canary"]["ativo"] = False

    def um(r):
        dica = r["classe"] if simulado else (r.get("categoria_informada_cliente") or None)
        out = atender(r["texto_reclamacao"], dica, cfg=cfg, gerar_resposta=False)
        return {"id": r["id_reclamacao"], "esperado": r["classe"], "obtido": out["categoria"],
                "saida_bruta": out["saida_bruta"], "latencia_ms": out["latencia_ms"]}

    with ThreadPoolExecutor(max_workers=workers) as ex:
        resultados = []
        for i, res in enumerate(ex.map(um, chamados), 1):
            resultados.append(res)
            if i % 20 == 0 or i == len(chamados):
                print(f"  {i}/{len(chamados)} chamados avaliados", file=sys.stderr, flush=True)
    return resultados, cfg


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--amostra", type=int, default=None, help="chamados por categoria")
    ap.add_argument("--prompt", default=None, help="versão do prompt (padrão: a do agents.yaml)")
    ap.add_argument("--limites", default=str(LIMITES))
    ap.add_argument("--calibrar", action="store_true")
    ap.add_argument("--simulado", action="store_true")
    ap.add_argument("--workers", type=int, default=int(os.getenv("GATE_WORKERS", "2")))
    a = ap.parse_args(argv)

    if a.simulado:
        os.environ["LLM_PROVEDOR"] = "simulado"
    limites = yaml.safe_load(Path(a.limites).read_text(encoding="utf-8"))
    amostra = a.amostra if a.amostra is not None else limites.get("amostra_por_categoria")
    chamados = ler_golden(amostra=amostra)
    print(f"Agent gate: {len(chamados)} chamados", file=sys.stderr)

    t0 = time.time()
    resultados, cfg = rodar(chamados, a.prompt, a.simulado, a.workers)
    prompt = cfg["subagentes"]["classificador"]["prompt"]
    modelo = os.getenv("LLM_MODELO") or cfg["subagentes"]["classificador"].get("modelo")
    veredito = avaliar(resultados, limites)
    ctx = {"prompt": prompt, "modelo": "simulado" if a.simulado else modelo, "segundos": time.time() - t0}

    SAIDA.mkdir(parents=True, exist_ok=True)
    (SAIDA / "relatorio.json").write_text(json.dumps({**ctx, **veredito, "resultados": resultados},
                                                     ensure_ascii=False, indent=2), encoding="utf-8")
    md = markdown(veredito, ctx)
    print(md)
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(md)
    (SAIDA / "resumo.md").write_text(md, encoding="utf-8")

    if a.calibrar:
        if a.simulado:
            print("Calibração com o provedor simulado não mede nada; abortado.", file=sys.stderr)
            return 2
        novo = calibrar(veredito, limites, prompt)
        novo["modelo_do_gate"] = modelo
        cabecalho = Path(a.limites).read_text(encoding="utf-8").split("modelo_do_gate:")[0]
        Path(a.limites).write_text(cabecalho + yaml.safe_dump(novo, allow_unicode=True, sort_keys=False),
                                   encoding="utf-8")
        print(f"limites.yaml calibrado: pisos={novo['pisos']}", file=sys.stderr)
        return 0
    return 0 if veredito["aprovado"] else 1


if __name__ == "__main__":
    sys.exit(main())
