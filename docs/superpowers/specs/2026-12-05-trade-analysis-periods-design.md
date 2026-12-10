# Análise de trades — períodos recentes e evolução do resultado

## Intenção e aprovação

Design aprovado pelo usuário em 05/12/2026: abrir a análise nos últimos 30 dias, facilitar períodos recentes e mostrar o resultado dos trades do recorte, não o saldo total da conta.

## Comportamento

- Padrão: **Últimos 30 dias**. Atalhos: **Últimos 7 dias**, **10 dias**, **30 dias**, **Mês atual** e **Personalizado**.
- Janelas móveis incluem hoje: início = hoje menos N−1 dias, fim = hoje. Mês atual = dia 1 até hoje.
- Datas são datas locais de calendário, sem conversão por UTC; o backend mantém sua regra existente de filtrar pela data de saída do servidor MT5.
- Há uma única seleção: os atalhos dos filtros e o seletor no gráfico atualizam os mesmos filtros. Resumo, gráfico e lista de trades usam o mesmo recorte.
- Editar datas manualmente ativa Personalizado. Datas invertidas exibem erro e não disparam consultas inválidas; limites em branco permanecem permitidos em Personalizado, conforme o contrato atual da API.
- Título: **Evolução do resultado no período**. Destacar intervalo e resultado líquido; texto: **Resultado dos trades fechados; não representa o saldo da conta.**
- A curva tem origem explícita em zero no início do recorte e usa `cumulative_profit` retornado pela API, já calculado apenas sobre os trades filtrados. Não subtrair o resultado do primeiro trade nem somar novamente uma curva eventualmente limitada a 1.000 pontos.
- Se não houver trades, manter os controles de período disponíveis e apresentar estado vazio. Moedas diferentes continuam separadas, sem curva consolidada.
- Enquanto uma nova seleção carrega, não apresentar o relatório anterior como pertencente às datas novas. Respostas antigas não podem substituir a seleção atual.
- O bloco existente Hoje/Semana atual/Mês atual/Ano atual continua sendo uma visão de calendário independente, identificado explicitamente como histórico geral, sem fingir que acompanha os filtros.

## Abordagens

1. **Período compartilhado — escolhido:** reutilizar filtros e API atuais, sincronizando o controle do gráfico. Evita divergência entre indicadores e curva e dispensa nova fonte de dados.
2. **Período independente no gráfico — descartado:** permitiria comparar recortes, mas tornaria números vizinhos aparentemente contraditórios e exigiria consultas e estados adicionais.
3. **Substituir por saldo/equity da conta — descartado:** contraria a intenção; depósitos, saques e histórico anterior não são evolução do resultado dos trades no período.

## Restrições e não objetivos

- Preservar React/Vite, SVG, estilos existentes, filtros por conta/corretora/ativo/sessão/direção e separação por moeda. Sem novas dependências.
- Não alterar sincronização MT5, persistência, análise de IA, cálculo financeiro da API ou outras páginas.
- Não sobrescrever alterações preexistentes no workspace; em especial `api/main.py` e `tests/test_trade_analytics_periods.py` já estão modificados.
- Implementação decide detalhes de espaçamento, controles acessíveis e apresentação responsiva dentro do visual existente.
