#!/usr/bin/env bash
# Demonstra o agent gate REPROVANDO uma mudança de prompt.
#
#   ./scripts/demonstrar_regressao.sh          abre um PR que troca o prompt de staging v1 -> v2
#   ./scripts/demonstrar_regressao.sh local    roda o gate localmente com o prompt v2
#
# O prompt v2 (agente/prompts/classificador/v2.md) é uma versão "enxuta" que some
# com a categoria fraude_vendedor (golpe vira divergente/entrega/outros). A média
# pode até parecer razoável, mas a regra é por categoria: o gate bloqueia o merge.
set -euo pipefail
cd "$(dirname "$0")/.."

if [[ "${1:-pr}" == "local" ]]; then
  echo ">> Gate local com o prompt candidato classificador/v2"
  set +e
  python agent_gate.py --prompt classificador/v2 ${AMOSTRA:+--amostra $AMOSTRA}
  code=$?
  set -e
  echo ">> código de saída do gate: $code (1 = reprovado, o esperado nesta demonstração)"
  exit 0
fi

ramo="demo/regressao-prompt-v2-$(date +%Y%m%d%H%M)"
git fetch origin main
git switch -c "$ramo" origin/main
sed -i 's#prompt: classificador/v1#prompt: classificador/v2#' gitops/staging/agents.yaml
sed -i -E 's#^versao_config: "([^"]+)"#versao_config: "\1-v2"#' gitops/staging/agents.yaml
git add gitops/staging/agents.yaml
git commit -m "feat(prompt): classificador v2 enxuto em staging (demonstração de regressão)"
git push -u origin "$ramo"

if command -v gh >/dev/null 2>&1; then
  gh pr create --base main --head "$ramo" \
    --title "Classificador v2 (prompt enxuto) em staging" \
    --body "Troca o prompt do classificador de staging para \`classificador/v2\` (menos tokens). Esperado: o **agent gate** reprova porque \`fraude_vendedor\` cai abaixo do piso, mesmo que outras categorias melhorem."
else
  echo ">> Abra o PR: https://github.com/$(git remote get-url origin | sed -E 's#.*github.com[:/](.*)\.git#\1#; s#.*github.com[:/]##')/compare/main...$ramo"
fi
echo ">> Acompanhe a aba Actions: o check 'Agent gate' deve ficar vermelho e o merge bloqueado."
