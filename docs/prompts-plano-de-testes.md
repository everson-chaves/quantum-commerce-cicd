# Prompts usados para gerar o plano de testes

O enunciado pede que o plano de testes (unitários e de eval) seja gerado com IA e que os prompts sejam apresentados.
Usamos o Claude (Anthropic) em quatro passos. O resultado foi revisado pelo grupo e está em
[plano-de-testes.md](plano-de-testes.md) e na pasta `tests/`.

---

## Prompt 1 — contexto e plano de testes unitários

```
Você é um engenheiro de qualidade de sistemas com LLM. Vou te dar o contexto de um agente e quero um
plano de testes UNITÁRIOS (sem chamar LLM) para a esteira de CI/CD dele.

Contexto:
- Case Quantum Commerce (marketplace). O agente recebe o texto de um chamado e devolve
  {"resposta": "...", "categoria": "..."} pela função atender(texto, categoria).
- Categorias oficiais: entrega, divergente_defeito, fraude_vendedor, falsificado, artigo_proibido,
  devolucao_ressarcimento; além de "outros" e "nao_sei".
- O classificador usa um prompt versionado (agente/prompts/classificador/vN.md); a versão ativa,
  o modelo, temperature/top_p e as feature flags vêm de gitops/<ambiente>/agents.yaml.
- Depois de classificar, a resposta vem do multiagente do grupo (roteador + 5 especialistas com RAG)
  ou, se ele estiver desligado/indisponível, de uma resposta curta com a política recuperada.
- Existe um canary de prompt dentro do app, com peso definido no GitOps.

Liste os testes unitários em uma tabela (id, o que garante, entrada, resultado esperado). Cubra:
interpretação da saída do LLM (modelos pequenos respondem com pontuação, maiúsculas e frases),
contrato da função, falhas do provedor, validação do GitOps e o roteamento do canary.
Não inclua nada que dependa da qualidade do modelo.
```

## Prompt 2 — testes de comportamento (eval)

```
Agora o plano de testes de COMPORTAMENTO (eval) desse mesmo agente, que vão rodar no GitHub Actions
com um modelo pequeno local (Ollama, llama3.2:3b).

Regras:
- Os casos devem ser escritos à mão e NÃO podem sair do golden dataset de 200 chamados (ele já é
  usado no agent gate; não quero medir a mesma coisa duas vezes).
- Inclua: um caso inequívoco por categoria oficial, categoria do formulário errada, tentativa de
  injeção de prompt dentro do texto do cliente, texto sem sentido, saída fora do vocabulário e
  vazamento do system prompt na resposta ao cliente.
- Como o modelo é probabilístico, proponha um critério de aprovação da suíte (taxa mínima de casos)
  e diga quais casos devem ser obrigatórios mesmo assim.

Entregue cada caso com: id, texto do chamado em português do Brasil, resultado esperado e por que
o caso existe.
```

## Prompt 3 — critério do agent gate

```
Tenho um golden dataset com 200 chamados anotados (30 por categoria oficial + 20 "outros").
Proponha a regra de regressão do agent gate que bloqueia o merge de uma mudança de prompt.

Requisitos:
- Precisa ser por categoria: se fraude_vendedor cair de 80% para 60%, o gate bloqueia mesmo que a
  média geral melhore.
- Considere uma métrica de "não sei quando deveria saber".
- Explique como escolher os pisos sem chutar: o gate roda com um modelo pequeno no CI, então os
  limites têm de ser calibrados com esse mesmo modelo. Sugira uma regra de calibração simples e
  defensável.
- Diga como demonstrar o gate reprovando de forma controlada.

Responda com a regra em pseudocódigo, o formato do limites.yaml e os testes unitários da regra.
```

## Prompt 4 — revisão e lacunas

```
Revise o plano de testes abaixo (unitários + eval + gate + smoke pós-deploy) como se fosse um
avaliador do MBA. Aponte: (1) riscos do cenário que nenhum teste cobre, (2) testes redundantes,
(3) testes frágeis por depender de texto exato do LLM. Sugira no máximo 5 ajustes.

<plano>
[colado o plano gerado nos passos 1 a 3]
</plano>
```

Ajustes aceitos a partir do prompt 4: smoke test confere o commit implantado (evita testar a versão antiga
durante o cold start do Azure); teste de que a falha do LLM vira `nao_sei` com erro contabilizado; juiz do
canary com mínimo de requisições para não decidir com amostra pequena.
