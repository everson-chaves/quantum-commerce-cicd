"""Cliente de modelo com rastreio.

Uma camada fina sobre a API Chat Completions da OpenAI. Toda chamada registra
no trace: papel do agente, mensagens enviadas, ferramentas oferecidas,
tool_choice, resposta, tool calls pedidas e uso de tokens. O cliente pode ser
substituído (injeção) para testes offline, sem alterar os agentes.
"""

from __future__ import annotations

import json
from typing import Any

from .config import MODEL, MODEL_TIMEOUT_S
from .trace import Tracer


class LLMError(RuntimeError):
    """Falha de modelo propagada como erro explícito (nunca silenciada)."""


class LLM:
    def __init__(self, client: Any | None = None, model: str | None = None,
                 params_por_agente: dict[str, dict] | None = None) -> None:
        self._client = client
        self.model = model or MODEL
        # Parâmetros de decodificação por subagente (vêm do GitOps: gitops/<amb>/agents.yaml).
        # Chave = nome do agente ("classificador", "orquestrador", "especialista_entrega"...)
        # ou "padrao". Ex.: {"padrao": {"temperature": 0.2, "top_p": 0.9}}.
        self.params_por_agente = params_por_agente or {}

    def _params(self, agent: str) -> dict:
        base = dict(self.params_por_agente.get("padrao", {}))
        base.update(self.params_por_agente.get(agent, {}))
        return {k: v for k, v in base.items() if k in ("temperature", "top_p", "seed", "max_tokens")}

    @property
    def client(self):
        if self._client is None:
            from openai import OpenAI  # import tardio: testes não precisam da lib
            self._client = OpenAI(timeout=MODEL_TIMEOUT_S, max_retries=2)
        return self._client

    def chat(self, *, agent: str, messages: list[dict], tracer: Tracer,
             tools: list[dict] | None = None, tool_choice: Any = None,
             schema: dict | None = None, schema_name: str = "saida") -> dict:
        """Executa uma chamada e devolve a mensagem do assistente como dict."""
        kwargs: dict[str, Any] = {"model": self.model, "messages": messages, **self._params(agent)}
        if tools:
            kwargs["tools"] = tools
            kwargs["parallel_tool_calls"] = False
            if tool_choice is not None:
                kwargs["tool_choice"] = tool_choice
        if schema:
            kwargs["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": schema_name, "schema": schema, "strict": True},
            }
        tracer.count("model_calls")
        tracer.event(
            "model_start", agent,
            model=self.model,
            messages=messages,
            tools=[t["function"]["name"] for t in tools or []],
            tool_choice=tool_choice,
            structured_output=schema_name if schema else None,
        )
        try:
            response = self.client.chat.completions.create(**kwargs)
        except Exception as exc:  # erro do provedor vira evento e exceção clara
            tracer.event("model_error", agent, error=f"{type(exc).__name__}: {exc}")
            raise LLMError(f"Falha ao chamar o modelo ({agent}): {exc}") from exc

        choice = response.choices[0]
        msg = choice.message
        tool_calls = []
        for call in msg.tool_calls or []:
            tool_calls.append({
                "id": call.id,
                "type": "function",
                "function": {"name": call.function.name, "arguments": call.function.arguments},
            })
        usage = getattr(response, "usage", None)
        if usage is not None:
            tracer.count("input_tokens", getattr(usage, "prompt_tokens", 0) or 0)
            tracer.count("output_tokens", getattr(usage, "completion_tokens", 0) or 0)
        tracer.event(
            "model_end", agent,
            content=msg.content,
            tool_calls=tool_calls,
            finish_reason=choice.finish_reason,
            usage={"input": getattr(usage, "prompt_tokens", None),
                   "output": getattr(usage, "completion_tokens", None)} if usage else None,
        )
        out: dict[str, Any] = {"role": "assistant", "content": msg.content}
        if tool_calls:
            out["tool_calls"] = tool_calls
        return out

    def structured(self, *, agent: str, messages: list[dict], tracer: Tracer,
                   schema: dict, schema_name: str, tools: list[dict] | None = None) -> dict:
        """Chamada com saída estruturada (JSON Schema estrito) já decodificada.
        Se o histórico tem tool calls, as ferramentas são repassadas com
        tool_choice="none" para manter o protocolo válido sem novas chamadas."""
        msg = self.chat(agent=agent, messages=messages, tracer=tracer,
                        tools=tools, tool_choice="none" if tools else None,
                        schema=schema, schema_name=schema_name)
        try:
            return json.loads(msg.get("content") or "")
        except json.JSONDecodeError as exc:
            tracer.event("schema_error", agent, raw=msg.get("content"))
            raise LLMError(f"Saída de {agent} fora do schema: {exc}") from exc

    def embed(self, texts: list[str]) -> list[list[float]]:
        from .config import EMBEDDING_MODEL
        result = self.client.embeddings.create(model=EMBEDDING_MODEL, input=texts)
        return [item.embedding for item in result.data]


def tool_spec(name: str, description: str, properties: dict, required: list[str]) -> dict:
    """Monta a definição de uma função no formato de function calling (strict)."""
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "strict": True,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": required,
                "additionalProperties": False,
            },
        },
    }
