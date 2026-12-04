# Quantum Commerce — Esteira de CI/CD do agente

Capítulo **Deploy and CI/CD** do Projeto Integrador Cross (case Quantum Commerce) — MBA em AI Engineering & Multi-Agents (FIAP), disciplina DevOps para AI Engineering.

**Grupo ABE_2**

| RM | Integrante |
|---|---|
| 372814 | Everson Chaves Prates de Jesus |
| 375093 | Adriano Lima Pereira |
| 371766 | Beatriz Pretz Neves |

O agente já existia (multiagente do grupo em `qc/`, feito em *Agents, Multi-Agents & Interoperability*, com a base de *Knowledge Management and Prompt Engineering*). Este repositório é a **esteira que o implanta** e garante que nenhuma mudança de prompt, modelo, sub-agente ou política chegue ao site da Quantum sem provar, automaticamente, que não piorou o atendimento.

| | URL |
|---|---|
| Agente em staging | `https://qc-agente-abe2-stg.azurewebsites.net` |
| Agente em produção (front + API) | `https://qc-agente-abe2-prd.azurewebsites.net` |
| Provider | Azure Web Apps (Linux, Python 3.12) · região e modelo em `docs/ENTREGA.md` |

## A esteira

```mermaid
flowchart LR
    PR["Pull request<br/>prompt · gitops · código"] --> T["Lint + testes unitários<br/><i>ruff · pytest</i>"]
    T --> E["Testes de comportamento<br/><i>pytest -m eval · Ollama llama3.2:3b</i>"]
    E --> G{"Agent gate<br/><i>agent_gate.py · limites.yaml</i>"}
    G -- reprovou --> X["❌ merge bloqueado<br/>(check obrigatório)"]
    G -- aprovou --> M["Merge na main"]
    M --> B["Build + empacotamento<br/><i>GitOps → config/agents.yaml</i>"]
    B --> S["Deploy STAGING<br/><i>azure/webapps-deploy</i>"]
    S --> SS["Smoke test<br/><i>scripts/smoke_test.py</i>"]
    SS --> P["Deploy PRODUÇÃO<br/><i>environment com aprovação</i>"]
    P --> PS["Smoke test"]
    PS --> C["Canary de prompt (opcional)<br/><i>scripts/canary_juiz.py</i>"]
```

| Etapa | Ferramenta | Arquivo |
|---|---|---|
| Gatilho | GitHub Actions (`pull_request` → `main`) | `.github/workflows/ci.yml` |
| Lint / testes unitários | ruff + pytest (provedor simulado, sem custo) | `tests/` |
| Testes de comportamento | pytest `-m eval` + Ollama no runner | `tests/eval/` |
| Agent gate | `agent_gate.py` + golden dataset + pisos por categoria | `agente/golden/` |
| Build | zip por ambiente com o `agents.yaml` do GitOps | `.github/workflows/deploy.yml` |
| Deploy staging / produção | `azure/webapps-deploy@v3` (publish profile) | `azure/criar-webapp.sh` |
| Verificação pós-deploy | smoke test com conferência do commit | `scripts/smoke_test.py` |
| Rollout | canary de prompt no app + juiz | `agente/canary.py`, `scripts/canary_juiz.py` |

## Estrutura

```
agente/
  atender.py              contrato atender(texto, categoria) -> {"resposta", "categoria", ...}
  classificador.py        prompt versionado + interpretação da saída do LLM
  provedores.py           openai-compatível (Ollama, Azure AI Foundry, OpenAI, FreeLLMAPI) e simulado
  config_ativa.py         lê e valida gitops/<ambiente>/agents.yaml
  canary.py               divisão de tráfego por peso + métricas por variante
  prompts/classificador/  v1.md (estável) · v2.md (candidato da demonstração de regressão)
  golden/                 chamados.csv (200 anotados) · limites.yaml (pisos + baseline)
agent_gate.py             regra de regressão por categoria
gitops/                   staging/agents.yaml · prod/agents.yaml
qc/ + data/               multiagente do grupo (roteador + 5 especialistas com RAG) e central de documentos
servidor.py + front/      API Flask e front publicado
scripts/                  smoke_test.py · demonstrar_regressao.sh · canary_juiz.py
azure/criar-webapp.sh     provisiona os 2 Web Apps (e opcionalmente o Azure OpenAI)
docs/                     plano de testes, prompts usados, entrega
```

## Rodar localmente

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
python -m pytest -q                                    # unitários (sem LLM)
LLM_PROVEDOR=simulado python servidor.py               # front em http://127.0.0.1:8000
```

Com um LLM de verdade (ex.: Ollama local):

```bash
ollama pull llama3.2:3b
export LLM_PROVEDOR=openai_compativel OPENAI_BASE_URL=http://localhost:11434/v1 OPENAI_API_KEY=ollama LLM_MODELO=llama3.2:3b
python -m pytest -m eval tests/eval -q                 # comportamento
python agent_gate.py --amostra 5                       # gate rápido
./scripts/demonstrar_regressao.sh local                # gate reprovando com o prompt v2
```

## Colocar no ar (uma vez)

1. Criar o repositório no GitHub e enviar este código para a `main`.
2. `az login` e `./azure/criar-webapp.sh --diagnostico` → anotar região e modelo.
3. `REGIAO=<região> ./azure/criar-webapp.sh --foundry` (ou sem `--foundry` e com `OPENAI_API_KEY` definida) — cria `qc-agente-abe2-stg` e `-prd` e grava secrets/variables no GitHub (via `gh`).
4. Actions → **CI** → *Run workflow* com `calibrar = true` → grava baseline e pisos medidos com o llama3.2:3b no `limites.yaml`.
5. Settings → Branches → regra para `main`: *Require a pull request* + *Require status checks*: **Lint e testes unitários** e **Agent gate**.
6. Settings → Environments → `producao` → *Required reviewers* (opcional, recomendado).
7. Actions → **Deploy** → *Run workflow* (ou qualquer merge na `main`).
8. Evidência do gate reprovando: `./scripts/demonstrar_regressao.sh` abre o PR do prompt v2.
