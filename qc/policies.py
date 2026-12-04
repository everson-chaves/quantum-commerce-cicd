"""Políticas de processo por área (opcional do enunciado).

Aqui NÃO há respostas: só o papel de cada especialista, o escopo (quais
classes do classificador costumam chegar a ele), o que verificar e quais dados
são necessários para concluir. O conteúdo das regras vem sempre do RAG.

As 5 áreas exigidas cobrem as 7 classes do classificador assim (decisão do
grupo, documentada no relatório): falsificado fica em artigo_proibido
(conformidade e autenticidade: item de venda irregular); fraude_vendedor e
divergente_defeito são separados pelo conteúdo do relato; `outros` vai para a
área que o relato indicar ou para a triagem geral.
"""

AREA_POLICIES = {
    "artigo_proibido": {
        "papel": "especialista de conformidade: itens de venda não permitida e autenticidade de produtos",
        "escopo": "denúncia ou compra de item de venda não permitida; suspeita de produto falsificado, "
                  "réplica ou imitação vendida como original",
        "verificar": [
            "se o relato trata de item de venda não permitida ou de suspeita de falsificação",
            "qual área interna analisa o caso, o que o cliente deve enviar e os prazos aplicáveis",
            "o que acontece com o anúncio, o pedido e o pagamento enquanto a análise ocorre",
        ],
        "dados_minimos": ["identificação do produto/anúncio", "descrição do que motivou a denúncia ou suspeita",
                          "fotos, quando a política exigir evidência"],
        "revisao_humana_quando": "a base não permitir enquadrar o item ou as políticas aplicáveis divergirem",
    },
    "devolucao_ressarcimento": {
        "papel": "especialista de devolução, arrependimento, reembolso, cobranças e disputas com o vendedor",
        "escopo": "desistência da compra, reembolso, estorno, valor ressarcido incorreto, cupom, "
                  "teto de reembolso, disputa por má-fé do vendedor, pagamento fora da plataforma",
        "verificar": [
            "prazo entre a compra/recebimento e a abertura do chamado comparado ao prazo da política",
            "faixa de valor da compra, plano do cliente (padrão ou premium/Clube Q+) e teto aplicável",
            "meio de pagamento do ressarcimento e regras sobre cupom",
            "em suspeita de má-fé: disputa, retenção do pagamento e o que o cliente deve enviar",
        ],
        "dados_minimos": ["valor pago", "datas de compra e de abertura", "motivo da solicitação"],
        "revisao_humana_quando": "a política indicar análise complementar ou houver conflito entre regras",
    },
    "divergente": {
        "papel": "especialista em produto entregue diferente do anunciado",
        "escopo": "produto diferente do anunciado (modelo, cor, tamanho, especificação, estado novo/usado), "
                  "objeto sem relação com a compra, caixa sem o produto",
        "verificar": [
            "se é divergência (diferente do anunciado) ou defeito (produto certo que falha)",
            "evidências exigidas (fotos) e prazos para solicitar",
            "opções do cliente após a confirmação (troca ou devolução com reembolso)",
        ],
        "dados_minimos": ["o que foi anunciado x o que foi recebido", "fotos do item recebido"],
        "revisao_humana_quando": "não for possível separar divergência de defeito ou houver indício de má-fé sem regra aplicável",
    },
    "defeito": {
        "papel": "especialista em produto com defeito e garantia",
        "escopo": "produto que parou de funcionar, quebrou ou apresentou falha; garantia por categoria",
        "verificar": [
            "categoria do produto, tipo de vendedor (parceiro ou loja oficial) e prazo de garantia aplicável",
            "tempo entre o recebimento/compra e a abertura do chamado",
            "evidências exigidas e exclusões de cobertura",
        ],
        "dados_minimos": ["descrição do defeito", "fotos ou vídeo do defeito", "data de compra/recebimento"],
        "revisao_humana_quando": "houver indício de mau uso ou conflito entre relato e regra",
    },
    "entrega": {
        "papel": "especialista de entregas e prazos",
        "escopo": "atraso, pedido não recebido, entrega registrada sem recebimento, frete, extravio",
        "verificar": [
            "prazo prometido no anúncio e se ele já foi ultrapassado na data de abertura",
            "tipo de vendedor (prazo de investigação diferente para parceiro e loja oficial)",
            "frete, extravio e eventos extraordinários vigentes na data",
        ],
        "dados_minimos": ["data da compra", "prazo prometido ou data prevista", "status do rastreio"],
        "revisao_humana_quando": "o relato contradisser os dados do chamado sem regra aplicável",
    },
    "triagem_geral": {
        "papel": "especialista de triagem para chamados que não pertencem a nenhuma das cinco áreas",
        "escopo": "dúvidas pré-venda, cadastro, pagamento do pedido, cobrança, assuntos não previstos",
        "verificar": [
            "se a base traz alguma regra aplicável ao pedido do cliente",
            "o que a política de atendimento manda fazer com situações não previstas",
        ],
        "dados_minimos": ["descrição do pedido do cliente"],
        "revisao_humana_quando": "a base não cobrir o caso (situação não prevista deve ser escalada)",
    },
}
