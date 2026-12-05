"""Configuração ativa do agente, lida do repositório GitOps.

O arquivo vem de gitops/<ambiente>/agents.yaml. No deploy, a esteira copia o
arquivo do ambiente para config/agents.yaml dentro do pacote; assim o que roda
em cada ambiente é exatamente o que está versionado no Git.

Ordem de busca: $AGENTS_CONFIG -> config/agents.yaml -> gitops/staging/agents.yaml
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
PROMPTS_DIR = Path(__file__).resolve().parent / "prompts"

CATEGORIAS = ("entrega", "divergente_defeito", "fraude_vendedor", "falsificado",
              "artigo_proibido", "devolucao_ressarcimento")
ROTULOS = CATEGORIAS + ("outros", "nao_sei")

CAMPOS_OBRIGATORIOS = ("ambiente", "versao_config", "llm", "subagentes", "feature_flags", "rollout")
SUBAGENTES_OBRIGATORIOS = ("classificador", "orquestrador", "especialistas", "compositor")


class ConfigInvalida(ValueError):
    pass


def caminho_config() -> Path:
    env = os.getenv("AGENTS_CONFIG")
    if env:
        return Path(env)
    empacotado = ROOT / "config" / "agents.yaml"
    if empacotado.exists():
        return empacotado
    return ROOT / "gitops" / "staging" / "agents.yaml"


def validar(cfg: dict) -> list[str]:
    """Devolve a lista de problemas (vazia = válida). Usada no CI e no startup."""
    erros: list[str] = []
    for campo in CAMPOS_OBRIGATORIOS:
        if campo not in cfg:
            erros.append(f"campo obrigatório ausente: {campo}")
    if erros:
        return erros
    if cfg["ambiente"] not in ("staging", "producao"):
        erros.append("ambiente deve ser staging ou producao")
    sub = cfg["subagentes"]
    for nome in SUBAGENTES_OBRIGATORIOS:
        if nome not in sub:
            erros.append(f"subagente ausente: {nome}")
    prompt = sub.get("classificador", {}).get("prompt")
    if prompt and not (PROMPTS_DIR / f"{prompt}.md").exists():
        erros.append(f"prompt do classificador não existe: agente/prompts/{prompt}.md")
    for nome, bloco in _blocos_de_subagente(sub):
        dec = bloco.get("decodificacao", {})
        t, p = dec.get("temperature", 0), dec.get("top_p", 1)
        if not (0 <= float(t) <= 2):
            erros.append(f"{nome}: temperature fora de [0, 2]")
        if not (0 < float(p) <= 1):
            erros.append(f"{nome}: top_p fora de (0, 1]")
    flags = cfg["feature_flags"]
    if not isinstance(flags, dict) or not all(isinstance(v, bool) for v in flags.values()):
        erros.append("feature_flags devem ser booleanas")
    canary = (cfg["rollout"] or {}).get("canary", {})
    if canary.get("ativo"):
        peso = canary.get("peso_percentual", 0)
        if not (0 < peso <= 50):
            erros.append("canary.peso_percentual deve ficar entre 1 e 50")
        cand = canary.get("prompt_candidato")
        if not cand or not (PROMPTS_DIR / f"{cand}.md").exists():
            erros.append(f"canary.prompt_candidato inexistente: {cand}")
    return erros


def _blocos_de_subagente(sub: dict):
    for nome, bloco in sub.items():
        if nome == "especialistas":
            for area, b in (bloco or {}).items():
                yield f"especialistas.{area}", b or {}
        else:
            yield nome, bloco or {}


@lru_cache(maxsize=4)
def carregar(caminho: str | None = None) -> dict:
    path = Path(caminho) if caminho else caminho_config()
    cfg = yaml.safe_load(path.read_text(encoding="utf-8"))
    erros = validar(cfg)
    if erros:
        raise ConfigInvalida(f"{path}: " + "; ".join(erros))
    cfg["_arquivo"] = str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path)
    return cfg


def ler_prompt(versao: str) -> str:
    return (PROMPTS_DIR / f"{versao}.md").read_text(encoding="utf-8")


def params_multiagente(cfg: dict) -> dict[str, dict]:
    """Converte o bloco subagentes do GitOps no formato que qc.llm.LLM aceita."""
    # O classificador da esteira (rótulo de 1 palavra, max_tokens 12) NÃO é o classificador
    # interno do multiagente (qc/classifier.py devolve um JSON estruturado). Passar o
    # max_tokens dele cortava o JSON e derrubava o multiagente em produção. Por isso o
    # agente "classificador" do qc usa a decodificação do orquestrador, e max_tokens
    # nunca é repassado ao multiagente.
    sub = cfg["subagentes"]

    def dec(bloco: dict | None) -> dict:
        return {k: v for k, v in ((bloco or {}).get("decodificacao") or {}).items() if k != "max_tokens"}

    out: dict[str, dict] = {"padrao": dec(sub.get("orquestrador"))}
    out["classificador"] = dec(sub.get("orquestrador"))
    out["orquestrador"] = dec(sub.get("orquestrador"))
    out["compositor"] = dec(sub.get("compositor"))
    for area, bloco in (sub.get("especialistas") or {}).items():
        out[f"especialista_{area}"] = dec(bloco)
    return out
