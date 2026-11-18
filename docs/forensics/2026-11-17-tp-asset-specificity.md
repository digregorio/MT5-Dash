# O erro do TP é específico por ativo? — 2026-11-17

Pergunta investigada: *o erro da calculadora de TP tem origem no tipo de ativo
(HK50) ou acontece em todos os ativos?*

**Resposta: não é só o HK50, e também não são todos os ativos.** O erro atinge
exatamente os ativos cuja **moeda de lucro (`currency_profit`) difere da moeda
da conta**, com uma exceção: os pares de forex, onde o MT5 já entrega o
`trade_tick_value` convertido.

## 1. Mecanismo

`services/tp_calculator.py` (versão que estava em execução) usava a
sensibilidade real observada no P/L do MT5 **somente quando a posição estava
positiva**:

```python
if observed_move > 0 and observed_profit > 0:      # só vencedoras
    row["profit_per_price"] = observed_profit / observed_move
else:
    row["profit_per_price"] = (tick_value / row["tick_size"]) * row["volume"]
```

Toda posição **perdedora** caía no fallback de metadados. Para os CFDs de
índice, o `trade_tick_value` é informado na **moeda do instrumento**, não na
moeda da conta — e o fallback o tratava como USD.

Consequência: o erro só aparece quando as duas condições coincidem —
**ativo com moeda de lucro ≠ USD** *e* **posição no negativo**. É por isso que
o defeito parece intermitente e "só em alguns ativos".

## 2. Medição por ativo (MT5 `order_calc_profit`, somente leitura)

Fonte: `docs/forensics/2026-11-17-tp-asset-economics.json`.
`metadata_to_mt5_ratio` = sensibilidade dos metadados ÷ sensibilidade real.

| Ativo | Moeda de lucro | Razão | Efeito no TP |
|---|---|---|---|
| JP225Cash / JPN225 | JPY | **159,36** | TP praticamente no preço atual — instalação recusada |
| HK50Cash / HK50 | HKD | **7,85** | TP ~8x perto demais → fecha no prejuízo |
| AUS200Cash | AUD | **1,48** | TP ~1,5x perto demais |
| GER40Cash | EUR | **0,909** | TP longe demais → meta não é atingida |
| EU50Cash | EUR | **0,909** | idem |
| FRA40Cash | EUR | **0,909** | idem |
| SWI20Cash | CHF | **0,840** | idem |
| UK100Cash / UK100 | GBP | **0,758** | TP ~25% longe demais |
| US30Cash, US100Cash, US500Cash, GOLD, SILVER, OILCash, BTCUSD, ETHUSD, EURUSD, GBPUSD, AUDUSD | USD | **1,000** | sem erro |
| USDJPY | JPY | 1,008 | sem erro (MT5 já converte) |
| EURJPY | JPY | 1,000 | sem erro |
| EURCHF | CHF | 1,000 | sem erro |

A razão é exatamente o fator de conversão cambial:

| Moeda | Razão medida | Câmbio implícito | Câmbio real |
|---|---|---|---|
| HKD | 7,849 | USDHKD 7,85 | ~7,8 |
| JPY | 159,36 | USDJPY 159,4 | ~159 |
| AUD | 1,482 | AUDUSD 0,675 | ~0,67 |
| EUR | 0,909 | EURUSD 1,10 | ~1,10 |
| CHF | 0,840 | USDCHF 0,84 | ~0,84 |
| GBP | 0,758 | GBPUSD 1,32 | ~1,32 |

Isso fecha o diagnóstico: o metadado é tratado como se já estivesse em USD.

## 3. Verificação independente pelo histórico (1.223 trades)

Sensibilidade real em moeda da conta (USD por ponto por lote), derivada de
`net_profit / (variação de preço × volume)` no `data/trade_journal.json`:

| Ativo | Sensibilidade real | Valor "redondo" nativo | Confere com |
|---|---|---|---|
| US500 | 1,00000 | 1 USD | — |
| BTCUSD | ~1,000 | 1 USD | — |
| XAUUSD / GOLD | 100,00000 | 100 USD | — |
| SpotBrent | ~100,0 | 100 USD | — |
| AUDUSD / GBPUSD | 100000,00000 | 100000 USD | — |
| USDJPY | ~634,3 | 100000/157,7 | — |
| USDCAD | ~70135 | 100000/1,426 | — |
| **UK100** | **~1,339** | 1 GBP | GBPUSD ≈ 1,34 |
| **JPN225** | **~0,631** | 100 JPY | USDJPY ≈ 158 |
| **HK50Cash** | **~0,127** | 1 HKD | USDHKD ≈ 7,89 |
| **HK50** | **~0,121** | 1 HKD | USDHKD ≈ 8,25 |

Os ativos com valor nativo "redondo" em moeda estrangeira (1 GBP, 100 JPY,
1 HKD) são justamente os que apresentam erro. Os demais batem ao centavo com o
fallback de metadados.

## 4. Incidente HK50Cash — reconstrução

Snapshot `data/operational_bridge/snapshot.json` (2026-11-17 03:18:19 UTC):

- 28 compras HK50Cash, 0,1 lote cada (2,8 lotes), preço atual 23551,
  P/L flutuante total **−12,93**.
- Saldo 125,85; crédito 10,00; meta Equity Seeker **161,00** (não 160,00).
- Lucro necessário: `161 − 125,85 = 35,15`.
- Sensibilidade usada (metadados): **2,800000** USD/ponto.
- Sensibilidade real (P/L do MT5): **0,356209** USD/ponto.
- Razão: **7,86×**.

| | Valor |
|---|---|
| TP instalado | **23565** |
| TP efetivamente executado | **23570** |
| TP correto (sensibilidade real) | **23687** |
| Erro de distância | **≈ 122 pontos (≈ 8× perto demais)** |

Resultado: o preço subiu ~19 pontos, o TP do servidor disparou e os 28 tickets
fecharam com **−6,16**, saldo **119,69** — exatamente o "encerrou em 119"
relatado. Com o TP correto o resultado seria **+35,15** (saldo ≈ 161).

Verificação aritmética: `−12,93 + 19 × 0,356209 = −6,16` ✔

Reprodução com a versão em execução (`git show HEAD:services/tp_calculator.py`)
e o snapshot do incidente: `recommended_tp = 23568`,
`ratio_source = tick_metadata_fallback`, `total_sensitivity = 2,8`.

## 5. Defeitos secundários na mesma expressão

1. **Swap usado como sensibilidade** — a versão em execução usava
   `floating_profit` (profit + swap) para estimar ganho por ponto. Swap é
   custo acumulado, não efeito de preço. Corrigido para `profit`.
2. **Buffer de 0,63636% no alvo** (`AGGREGATE_TARGET_BUFFER_RATE`,
   `services/tp_calculator.py:18-25`), calibrado de uma única observação
   (22,00 → 21,86). É um remendo para o mesmo defeito: compensava o TP curto
   inflando o alvo. Com a causa raiz corrigida, o buffer passa a
   **superestimar** o alvo.
3. **Equity Seeker avaliado sobre equity bruto** — o snapshot em execução
   publica `protections.equity_seeker.current = 122,92` (equity bruto) e
   `equity_seeker_initial = 127,21`, sem os campos `withdrawable_equity` e
   `credit`. O processo do worker foi iniciado às 00:03:59, antes das
   alterações em disco (02:22–02:23), portanto rodava código anterior ao
   desconto de bônus.

## 6. Estado da correção (working tree)

- `services/tp_calculator.py` já aceita perdas na razão observada
  (`observed_move < 0 and observed_profit < 0`) e passou a exigir
  `account_sensitivity_*` para instrumentos de moeda estrangeira conhecida,
  com `ratio_source = 'mt5_account_currency'`.
- `tests/test_tp_calculator_cash_sensitivity.py` cobre o incidente.
- Suíte: **22 passam, 1 falha** —
  `test_mixed_snapshot_null_conversion_flag_does_not_reject_usd_asset`
  (flag `account_sensitivity_required = NaN` rejeita ativo USD).
- O worker/MT5 está fora do ar desde 04:18:19 (`worker_alive=false`), logo a
  correção ainda **não** está em execução.

## 7. Recomendações

1. Não confiar em `trade_tick_value` para CFDs de índice: derivar a
   sensibilidade do P/L real quando houver deslocamento, e da conversão
   cambial (`currency_profit` → moeda da conta) quando a posição estiver perto
   da entrada.
2. Remover o buffer de 0,63636% depois de validar a sensibilidade corrigida.
3. Expor `currency_profit` no snapshot de posições para auditoria.
4. Reiniciar o worker para carregar a correção e confirmar que
   `equity_seeker.current` passa a usar equity sacável (ex-crédito).
