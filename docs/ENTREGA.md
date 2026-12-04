# Entrega — Projeto Integrador Cross Quantum Commerce · Deploy and CI/CD

MBA em AI Engineering & Multi-Agents (FIAP) · DevOps para AI Engineering · Grupo ABE_2
Everson Chaves Prates de Jesus (RM 372814) · Adriano Lima Pereira (RM 375093) · Beatriz Pretz Neves (RM 371766)

1. **Repositório Git (esteira de CI/CD + golden dataset + agent gate):**
   https://github.com/everson-chaves/quantum-commerce-cicd

2. **Agente publicado pela esteira (Azure Web Apps):**
   - Produção (front + API): https://qc-agente-abe2-prd.azurewebsites.net
   - Staging: https://qc-agente-abe2-stg.azurewebsites.net
   - Região: [preencher, saída de `azure/criar-webapp.sh --diagnostico`] · Modelo: [preencher, ex.: gpt-4.1-mini no Azure AI Foundry]

3. **Documento (GitOps, estratégia de rollout e book de métricas):** [link do PDF/PPT]

4. **Pitch gravado (5 min):** [link do YouTube não listado ou da gravação do Teams]

5. **Evidências da execução:**
   - Esteira rodando (Actions): https://github.com/everson-chaves/quantum-commerce-cicd/actions
   - PR com o gate reprovando: [link do PR aberto por `scripts/demonstrar_regressao.sh`]
   - Prints: https://github.com/everson-chaves/quantum-commerce-cicd/tree/main/docs/evidencias
   - Vídeo: [link]

6. **Prompts usados para gerar o plano de testes:**
   https://github.com/everson-chaves/quantum-commerce-cicd/blob/main/docs/prompts-plano-de-testes.md
   (plano resultante: `docs/plano-de-testes.md`)
