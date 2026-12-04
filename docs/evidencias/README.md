# Evidências da execução

Salve aqui os prints (PNG) e links de vídeo. Checklist do que o enunciado pede:

| # | Evidência | Onde capturar | Arquivo |
|---|---|---|---|
| 1 | CI verde num PR normal (os 2 checks) | aba *Checks* do PR | `01-ci-verde.png` |
| 2 | Resumo do agent gate aprovado (tabela por categoria) | Actions → CI → *Summary* | `02-gate-aprovado.png` |
| 3 | **Gate reprovando** no PR do prompt v2 | aba *Checks* + comentário do bot | `03-gate-reprovado.png` |
| 4 | **Merge bloqueado** pelo check obrigatório | rodapé do PR | `04-merge-bloqueado.png` |
| 5 | Deploy staging → produção verde | Actions → Deploy | `05-deploy.png` |
| 6 | Front do agente respondendo em produção | navegador na URL `-prd` | `06-front-producao.png` |
| 7 | `/versao` de staging e produção (GitOps em cada ambiente) | navegador | `07-versao.png` |
| 8 | Vídeo curto da esteira rodando e do gate reprovando | gravação de tela | link em `docs/ENTREGA.md` |
