#!/usr/bin/env bash
# Provisiona os dois Web Apps (staging e produção) da esteira no Azure for Students.
#
#   ./azure/criar-webapp.sh --diagnostico     regiões permitidas, SKUs e modelos disponíveis
#   ./azure/criar-webapp.sh                   cria RG, plano Linux e os 2 Web Apps
#   ./azure/criar-webapp.sh --foundry         também cria o Azure OpenAI (AI Foundry) + deployment do modelo
#
# Variáveis (opcionais):
#   REGIAO=brazilsouth  PREFIXO=qc-agente-abe2  SKU=B1  MODELO=gpt-4.1-mini  MODELO_VERSAO=2025-04-14
#   OPENAI_API_KEY=...  OPENAI_BASE_URL=...  (se for usar OpenAI ou outro endpoint em vez do Foundry)
#
# Pré-requisitos: Azure CLI (az login feito) e, para gravar os secrets no GitHub, gh (gh auth login).
set -euo pipefail

REGIAO="${REGIAO:-brazilsouth}"
PREFIXO="${PREFIXO:-qc-agente-abe2}"
RG="${RG:-rg-${PREFIXO}}"
PLANO="${PLANO:-plan-${PREFIXO}}"
SKU="${SKU:-B1}"
MODELO="${MODELO:-gpt-4.1-mini}"
MODELO_VERSAO="${MODELO_VERSAO:-2025-04-14}"
APP_STG="${PREFIXO}-stg"
APP_PRD="${PREFIXO}-prd"
STARTUP="gunicorn --bind=0.0.0.0 --timeout 600 --workers 1 --threads 8 servidor:app"

diagnostico() {
  echo "== Conta"
  az account show --query "{assinatura:name, id:id, usuario:user.name}" -o table
  echo
  echo "== Regiões permitidas pela política da assinatura (Azure for Students restringe regiões)"
  az policy assignment list --query "[].parameters.listOfAllowedLocations.value" -o tsv 2>/dev/null | tr '\t' '\n' | sort -u \
    || echo "(nenhuma política de região encontrada: qualquer região)"
  echo
  echo "== Regiões com App Service Linux no SKU $SKU"
  az appservice list-locations --sku "$SKU" --linux-workers-enabled --query "[].name" -o tsv | head -40
  echo
  echo "== Modelos de chat disponíveis no Azure OpenAI em $REGIAO (troque com REGIAO=...)"
  az cognitiveservices model list --location "$REGIAO" \
    --query "[?kind=='OpenAI' && contains(model.name,'gpt')].{modelo:model.name, versao:model.version, skus:join(',', model.skus[].name)}" \
    -o table 2>/dev/null || echo "(sem acesso ao Azure OpenAI nesta região/assinatura)"
  echo
  echo "Anote no documento de entrega: REGIÃO e MODELO usados."
}

criar_apps() {
  echo "== Grupo de recursos $RG em $REGIAO"
  az group create -n "$RG" -l "$REGIAO" -o none
  echo "== Plano Linux $PLANO ($SKU)"
  az appservice plan create -g "$RG" -n "$PLANO" --is-linux --sku "$SKU" -l "$REGIAO" -o none
  for APP in "$APP_STG" "$APP_PRD"; do
    echo "== Web App $APP"
    az webapp create -g "$RG" -p "$PLANO" -n "$APP" --runtime "PYTHON:3.12" -o none
    az webapp config set -g "$RG" -n "$APP" --startup-file "$STARTUP" --always-on $([ "$SKU" = "F1" ] && echo false || echo true) -o none
    az webapp config appsettings set -g "$RG" -n "$APP" -o none --settings \
      SCM_DO_BUILD_DURING_DEPLOYMENT=true \
      WEBSITES_CONTAINER_START_TIME_LIMIT=600 \
      LLM_PROVEDOR="${LLM_PROVEDOR:-openai_compativel}" \
      LLM_MODELO="$MODELO" \
      ${OPENAI_BASE_URL:+OPENAI_BASE_URL="$OPENAI_BASE_URL"} \
      ${OPENAI_API_KEY:+OPENAI_API_KEY="$OPENAI_API_KEY"}
    # publish profile exige credenciais básicas de publicação habilitadas
    az resource update -g "$RG" --namespace Microsoft.Web --resource-type basicPublishingCredentialsPolicies \
      --parent "sites/$APP" -n scm --set properties.allow=true -o none
    az webapp deployment list-publishing-profiles -g "$RG" -n "$APP" --xml > "azure/publish-profile-$APP.xml"
  done
}

criar_foundry() {
  local CONTA="aoai-${PREFIXO}"
  echo "== Azure OpenAI $CONTA ($REGIAO) + deployment $MODELO"
  az cognitiveservices account create -g "$RG" -n "$CONTA" -l "$REGIAO" --kind OpenAI --sku S0 \
    --custom-domain "$CONTA" --yes -o none
  az cognitiveservices account deployment create -g "$RG" -n "$CONTA" --deployment-name "$MODELO" \
    --model-name "$MODELO" --model-version "$MODELO_VERSAO" --model-format OpenAI \
    --sku-name GlobalStandard --sku-capacity 10 -o none
  local CHAVE ENDPOINT
  CHAVE=$(az cognitiveservices account keys list -g "$RG" -n "$CONTA" --query key1 -o tsv)
  ENDPOINT="https://${CONTA}.openai.azure.com/openai/v1/"
  for APP in "$APP_STG" "$APP_PRD"; do
    az webapp config appsettings set -g "$RG" -n "$APP" -o none --settings \
      OPENAI_BASE_URL="$ENDPOINT" OPENAI_API_KEY="$CHAVE" LLM_MODELO="$MODELO"
  done
  echo "Endpoint: $ENDPOINT  (chave gravada só nas app settings dos Web Apps)"
}

gravar_github() {
  if command -v gh >/dev/null 2>&1 && gh auth status >/dev/null 2>&1; then
    echo "== Gravando secrets e variables no GitHub"
    gh secret set AZURE_WEBAPP_PUBLISH_PROFILE_STAGING < "azure/publish-profile-$APP_STG.xml"
    gh secret set AZURE_WEBAPP_PUBLISH_PROFILE_PRODUCAO < "azure/publish-profile-$APP_PRD.xml"
    gh variable set AZURE_WEBAPP_STAGING --body "$APP_STG"
    gh variable set AZURE_WEBAPP_PRODUCAO --body "$APP_PRD"
    rm -f azure/publish-profile-*.xml
  else
    echo "gh não está logado. No GitHub > Settings > Secrets and variables > Actions, crie:"
    echo "  secret AZURE_WEBAPP_PUBLISH_PROFILE_STAGING  = conteúdo de azure/publish-profile-$APP_STG.xml"
    echo "  secret AZURE_WEBAPP_PUBLISH_PROFILE_PRODUCAO = conteúdo de azure/publish-profile-$APP_PRD.xml"
    echo "  variable AZURE_WEBAPP_STAGING  = $APP_STG"
    echo "  variable AZURE_WEBAPP_PRODUCAO = $APP_PRD"
    echo "Depois APAGUE os .xml (eles dão acesso de publicação)."
  fi
}

case "${1:-}" in
  --diagnostico) diagnostico ;;
  --foundry) criar_apps; criar_foundry; gravar_github ;;
  "") criar_apps; gravar_github ;;
  *) echo "uso: $0 [--diagnostico|--foundry]"; exit 2 ;;
esac

if [ "${1:-}" != "--diagnostico" ]; then
  echo
  echo "Staging:  https://$APP_STG.azurewebsites.net"
  echo "Produção: https://$APP_PRD.azurewebsites.net"
fi
