# Design — Painel de observabilidade DST Shadow

## Intenção

Expor na página de Estratégias/DEMA o estado e a cobertura do experimento DST
Shadow, tornando explícito para o operador o que os filtros observariam sem
misturar esse resultado hipotético aos alertas e trades reais.

## Abordagens consideradas

1. **Painel de leitura na página DEMA (escolhida):** endpoint dedicado e
   somente leitura consulta o arquivo do experimento separado; a página
   existente apresenta estado, cobertura, definições e classificações. Mantém
   contexto e deixa claro que nenhum sinal é bloqueado.
2. **Aba independente:** separa visualmente experimento e estratégia, mas
   dificulta relacionar as classificações ao quadro DEMA atual.
3. **Somente relatório CLI:** preserva o dashboard sem alterações, porém não
   atende à necessidade de visibilidade operacional na interface.

## Desenho escolhido

- Backend: adicionar rota GET específica para DST Shadow. Resolver os caminhos
  pelos valores `DST_SHADOW_DB_PATH` e `DST_SHADOW_MANIFEST_PATH` de `config`,
  ler o arquivo configurado em modo somente leitura e, se necessário, usar
  a leitura somente leitura já existente para obter o ledger operacional.
  Nunca inicializar nem criar o arquivo shadow a partir de uma consulta GET.
- Resposta: estado observável do arquivo (disponibilidade, registros e data da
  última captura), janela/fase do protocolo, regras congeladas, contagem de
  observações canônicas por decisão e uma página limitada de observações
  canônicas. Revisões/conflitos são contados à parte, sem inflar o total por
  trade. Os totais são explicitamente de captura, não da amostra elegível do
  holdout. O estado da variável no processo da API não será apresentado como
  estado do worker. A fase atual só será afirmada quando puder ser derivada de
  um relógio broker válido arquivado; sem esse dado, será “indeterminada”.
- Escopo de resultado: esta entrega não exibe P/L, médias R, intervalos de
  confiança ou recomendação no dashboard. Eles continuam disponíveis apenas
  no relatório CLI, cuja reconciliação e regras de elegibilidade são mantidas
  como única fonte de análise.
- Frontend: adicionar um componente de observabilidade à página Estratégias,
  junto ao DST Board. Exibir texto persistente de que os filtros são
  hipotéticos e não alteram sinais, trades, alertas ou Drex. Apresentar
  classificações como “seria mantida”, “seria rejeitada” ou “dados
  insuficientes”; refletir carregamento, arquivo ausente e falha de API sem
  derrubar a página ou os alertas.
- A consulta de observações usa cursor `after_id` e limite máximo no backend;
  o painel pagina sem carregar o arquivo inteiro. A rota mantém a política de
  leitura GET já usada pela API; não acrescenta operações de escrita.
- Segurança operacional: sem botão de habilitação, sem escrita ou migração de
  bancos e sem alteração do comportamento do worker. A ativação da coleta
  continua sendo uma configuração operacional externa ao dashboard.

## Fora de escopo

- Aplicar filtros a sinais, trades ou ao gate Drex.
- Promover candidatos ou sugerir uma estratégia vencedora automaticamente.
- Reproduzir replays incompletos ou apresentar resultados fora da janela
  congelada como evidência de holdout.

## Verificação

Testes de API cobrirão arquivo ausente sem criação, modo somente leitura,
paginação canônica, contagens sem duplicar revisões, classificações, relógio
broker ausente e respostas seguras em erro. A interface será validada por
build e testes disponíveis, incluindo os estados de vazio, erro e carregamento.
