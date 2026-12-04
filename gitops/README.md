# GitOps do multiagente

O Git é a fonte da verdade do que está ativo em cada ambiente.

```
gitops/
├── staging/agents.yaml   estado desejado de staging
└── prod/agents.yaml      estado desejado de produção
agente/prompts/
└── classificador/
    ├── v1.md             prompt estável
    └── v2.md             candidato (usado na demonstração de regressão)
```

Cada `agents.yaml` declara:

| Bloco | O que versiona |
|---|---|
| `llm` | provedor e modelo padrão |
| `subagentes.classificador` | versão do prompt, modelo e decodificação (`temperature`, `top_p`, `max_tokens`, `seed`) |
| `subagentes.orquestrador` / `especialistas.<área>` / `compositor` | versão do prompt de cada sub-agente do multiagente (`qc/`) e sua decodificação |
| `feature_flags` | `multiagente_ativado`, `rag_hibrido`, `revisao_humana_ativada`, `analise_imagem_ativada` |
| `rollout.canary` | prompt candidato e peso do canary em produção |

## Como uma mudança anda

1. PR altera `gitops/staging/agents.yaml` (ou um prompt). O CI valida o YAML (`tests/test_gitops.py`) e o **agent gate** mede o classificador declarado em staging contra o golden dataset.
2. Merge na `main` → a esteira empacota o app com `gitops/staging/agents.yaml` como `config/agents.yaml` e publica no Web App de **staging**; roda o smoke test.
3. Aprovado em staging, um PR copia a mudança para `gitops/prod/agents.yaml`, primeiro como **canary** (`rollout.canary.ativo: true`, peso 10%).
4. `scripts/canary_juiz.py` compara as variantes em `/metricas`: **promover** (o candidato vira `subagentes.classificador.prompt`, canary desliga) ou **rollback** (`ativo: false`). Os dois são um commit — o histórico do Git é o histórico de produção, e `git revert` é o rollback.

A aplicação recusa subir com um `agents.yaml` inválido (`agente/config_ativa.py::validar`).
