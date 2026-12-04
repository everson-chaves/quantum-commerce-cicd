"""Provedores de LLM usados pelo agente.

- "openai_compativel": qualquer endpoint no formato da API da OpenAI.
    * Ollama no runner do GitHub Actions  -> OPENAI_BASE_URL=http://localhost:11434/v1
    * Azure AI Foundry / Azure OpenAI     -> OPENAI_BASE_URL=https://<recurso>.openai.azure.com/openai/v1/
    * OpenAI                              -> sem OPENAI_BASE_URL
    * FreeLLMAPI (desenvolvimento local)  -> OPENAI_BASE_URL=http://localhost:3001/v1
- "simulado": stub sem rede. Devolve a categoria conhecida (dica) ou "outros".
  Serve só para provar a mecânica da esteira; NÃO mede qualidade e não deve
  calibrar limiares (acerta sempre que recebe a dica).
"""

from __future__ import annotations

import os
from typing import Protocol


class Provedor(Protocol):
    nome: str
    modelo: str

    def completar(self, system: str, user: str, decodificacao: dict) -> str: ...


class ProvedorOpenAICompativel:
    nome = "openai_compativel"

    def __init__(self, modelo: str, base_url: str | None = None, api_key: str | None = None,
                 timeout: float = 60.0, client=None) -> None:
        self.modelo = modelo
        self.base_url = base_url or os.getenv("OPENAI_BASE_URL") or None
        self._api_key = api_key or os.getenv("OPENAI_API_KEY") or "nao-usado"
        self._timeout = timeout
        self._client = client

    @property
    def client(self):
        if self._client is None:
            from openai import OpenAI
            self._client = OpenAI(base_url=self.base_url, api_key=self._api_key,
                                  timeout=self._timeout, max_retries=2)
        return self._client

    def completar(self, system: str, user: str, decodificacao: dict) -> str:
        params = {k: v for k, v in (decodificacao or {}).items()
                  if k in ("temperature", "top_p", "max_tokens", "seed")}
        resp = self.client.chat.completions.create(
            model=self.modelo,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            **params,
        )
        return (resp.choices[0].message.content or "").strip()


class ProvedorSimulado:
    nome = "simulado"
    modelo = "simulado"

    def __init__(self) -> None:
        self.dica: str | None = None

    def completar(self, system: str, user: str, decodificacao: dict) -> str:
        return self.dica or "outros"


def criar_provedor(cfg_llm: dict) -> Provedor:
    """cfg_llm vem do bloco `llm` do agents.yaml. Variáveis de ambiente vencem:
    LLM_PROVEDOR e LLM_MODELO permitem que o runner troque o provedor sem
    alterar o GitOps (ex.: Ollama no CI, Azure em produção)."""
    nome = os.getenv("LLM_PROVEDOR") or cfg_llm.get("provedor", "simulado")
    modelo = os.getenv("LLM_MODELO") or cfg_llm.get("modelo", "gpt-4.1-mini")
    if nome == "simulado":
        return ProvedorSimulado()
    if nome == "openai_compativel":
        return ProvedorOpenAICompativel(modelo=modelo, timeout=float(cfg_llm.get("timeout_s", 60)))
    raise ValueError(f"provedor de LLM desconhecido: {nome}")
