# Investigação do TP — HK50Cash — 2026-11-17

## Checklist

- [x] Rastrear meta, cálculo, instalação e estado persistido.
- [x] Comparar snapshot com histórico de execução do MT5.
- [x] Reproduzir discrepância com os dados da operação.
- [x] Demonstrar falha com testes de regressão (5 falhas esperadas).
- [x] Corrigir sensibilidade financeira e verificar regressões direcionadas.
- [x] Registrar resultado e limitações operacionais.

## Evidências coletadas

Snapshot `data/operational_bridge/snapshot.json`, publicado aproximadamente em
2026-11-17 03:18:19 UTC. API local na porta 8000 indisponível durante a coleta.
Snapshot em estado DEGRADED; não foi tratado como cotação atual.

- Saldo: USD 125,85; crédito: USD 10,00; profit: USD -12,93;
  equity bruto: USD 122,92; equity sem crédito: USD 112,92.
- Plano salvo: Equity Seeker habilitado com meta **161,00**, não 160,00.
- 28 compras HK50Cash, cada uma de 0,1 lote; total 2,8 lotes.
- Entrada média 23587,285714; preço corrente 23551; TP instalado 23565.
- Metadados: tick_size=1, tick_value=1, moeda de lucro HKD;
  moeda da conta USD.
- Sensibilidade calculada por metadados: USD 2,8/ponto no agregado.
- Sensibilidade implícita no profit real: aproximadamente USD 0,356209/ponto.
  A primeira é aproximadamente 7,86 vezes a segunda.
- Histórico MT5 consultado em modo leitura: os 28 tickets do snapshot fecharam
  a 23570, todos com reason=5 (DEAL_REASON_TP), profit total USD -6,16,
  swap e comissão zero. Saldo posterior USD 119,69.

## Causa reproduzida

`services/tp_calculator.py` usava a sensibilidade observada apenas quando o
deslocamento favorável e o resultado eram positivos. Posições negativas
usavam tick_value/tick_size * volume. Neste CFD, o valor informado é
incompatível com a sensibilidade na moeda da conta. A condição excluía todas
as 28 posições e encurtava artificialmente a distância até o TP.

Com o snapshot e o cálculo anterior de meta bruta
`161 - 125,85 - 10 = 25,15`, o código reproduz exatamente o TP **23565**.
Com a regra atual sem crédito `161 - 125,85 = 35,15`, o mesmo defeito gera
**23568**, ainda abaixo das entradas. Excluir o bônus sozinho não resolve.

O código em disco já contém alterações anteriores para excluir bônus. O
snapshot não expõe os campos novos e compara equity bruto com a meta;
portanto reflete comportamento anterior às alterações presentes em disco.

O acréscimo histórico de 0,63636% ao lucro-alvo acrescenta USD 0,22368 ao
alvo de USD 35,15. É secundário e não explica o erro de conversão.

Outro defeito na mesma expressão: usar profit + swap para estimar ganho por
ponto mistura custo acumulado com efeito do preço. Swap deve entrar apenas
como parcela monetária do resultado, não como sensibilidade.

## Comparação entre ativos

Auditoria com `order_calc_profit` em modo leitura, usando preços sintéticos e
movimento de 1%, com resultado retornado em USD. Valores dependem da conta,
corretora e câmbio do momento. Dados completos no arquivo
`2026-11-17-tp-asset-economics.json` ao lado deste relatório.

| Ativo | Moeda de lucro | Metadados / projeção MT5 | Efeito do cálculo anterior no TP |
|---|---|---:|---|
| HK50Cash | HKD | 7,849 | Muito perto |
| JP225Cash | JPY | 159,363 | Muito perto |
| AUS200Cash | AUD | 1,482 | Perto |
| GER40Cash, EU50Cash, FRA40Cash | EUR | 0,909 | Mais longe |
| UK100Cash | GBP | 0,758 | Mais longe |
| SWI20Cash | CHF | 0,840 | Mais longe |
| US30Cash, US100Cash, US500Cash | USD | 1,000 | Sem divergência de moeda na amostra |
| GOLD, SILVER, OILCash | USD | 1,000 | Sem divergência de moeda na amostra |
| EURUSD, GBPUSD, AUDUSD, BTCUSD, ETHUSD | USD | 1,000 | Sem divergência de moeda na amostra |
| EURJPY, EURCHF | JPY, CHF | ~1,000 | Tick já convertido nesta amostra |
| USDJPY | JPY | ~1,008 | Conversão depende do preço; projeção linear é aproximada |

Não basta verificar se a moeda é diferente: os pares Forex EURJPY/EURCHF
já retornavam ticks convertidos, enquanto vários índices não. Isso explica
por que a mesma fórmula parecia funcionar em outros ativos.

## Correção e validação

- `tp_calculator.py`: usa profit sem swap e aceita observação válida tanto
  em lucro quanto em prejuízo.
- `mt5_service.py`: snapshots e instalação de TP passam sensibilidade
  calculada por `order_calc_profit` para instrumentos com moeda de lucro
  diferente da conta. A projeção usa deslocamento/volume maiores para
  evitar que arredondamento em centavos produza zero.
- Conversão exigida mas indisponível invalida o cálculo; não usa tick bruto.
- Uma linha inválida invalida o cesto completo, evitando resultado parcial
  marcado como válido.
- Regressões reproduzem compras e vendas negativas, swap, o conjunto real
  de 28 posições, entrada com profit zero, falha de conversão e cesto misto.
- Validação nativa após a correção: alvo sintético USD 2,00 em oito índices
  afetados resultou em projeções MT5 de USD 2,01–2,02 nos TPs calculados,
  compatíveis com o buffer histórico e arredondamento.
- Suíte completa (re-execução pós-revisão): **872 passed, 3 skipped**, em
  305,79 segundos. As 3 falhas anteriores em `test_drex_context_api.py`
  não se reproduzem mais. Suíte direcionada de cálculo, instalação, escopo,
  bônus, ciclo de vida e runtime: 34 passed após as correções ALTA-1/ALTA-2.
- Para o snapshot histórico, sensibilidade observada corrigida estima TP
  23687 para a meta sem crédito de 161, incluindo o buffer. É reconstrução
  aproximada, não cotação nem promessa de resultado realizado.

## Limites operacionais

A investigação não enviou ordens nem modificou os TPs da conta. O histórico
mostra execução em 23570; o último snapshot guardava 23565. Não há trilha
por cada recálculo que permita afirmar qual atualização intermediária levou
ao último preço. A falha financeira e sua reprodução foram confirmadas.

O código corrigido em disco precisa ser carregado pelo worker. Não foi
feito reinício operacional nesta investigação. Projeções dependem do câmbio
do momento, arredondamento e custos; não garantem o resultado de execução.
