# G2 — Decisão offline, coletor seguro e fail-closed

**Status:** aprovado pelo usuário em 2026-12-09.
**Base:** `docs/superpowers/specs/2026-12-08-forensic-g2-economy-decision.md` e os apontamentos enviados pelo usuário nesta data.
**Escopo:** Trilha A offline e preparação da Trilha B. Nenhuma sessão MT5 foi autorizada ou executada pelo assistente até este registro.

## Decisões confirmadas pelo usuário

1. A moeda da conta pode ser generalizada como **USD em todos os brokers usados**. A semântica do `tick_value`, spreads e classificações futuras continuará versionada por **servidor/broker + ativo**, pois moeda da conta e comportamento do instrumento são contratos distintos.
2. P&L `None`/recusado é aceito para símbolo não verificado, em vez de conversão aproximada.
3. Login/servidor foram autorizados para a futura coleta read-only, mas valores concretos, preparação do terminal e Market Watch ainda precisam ser confirmados antes do comando real.
4. Os patches offline fail-closed de BT-04 e D9 e a substituição do buffer por `execution_margin_rate=0.0` são autorizados **antes** da coleta.

## Supressão da sequência anterior

O spec de 2026-12-08 adiava todos os patches para depois da coleta. A diretiva atual altera essa ordem:

- É permitido remover invenção cambial e marcar dados não verificáveis como erro agora.
- É permitido zerar a margem agregada agora, pois a evidência de 2026-11-17 mostra projeções de 2,01–2,02 para alvo 2,00 após a correção de sensibilidade. Isso não mede slippage realizado e não declara custo zero.
- A regra monetária desbloqueada por símbolo/broker continua dependente das duas coletas e revisão humana.

## Trilha A — implementação offline

### Coletor

- Núcleo puro `services/mt5_economics.py`, CLI `scripts/collect_mt5_economics.py` e testes `tests/test_mt5_economics_collector.py`.
- Dry-run default não importa `MetaTrader5`, não abre sessão e não escreve arquivos.
- Allowlist: `initialize`, `terminal_info`, `account_info`, `symbols_get`, `symbol_info`, `symbol_info_tick`, `order_calc_profit`.
- Explodem em teste se chamados: `order_send`, `order_check`, `symbol_select`, `history_*`, `copy_rates_*`, `positions_get`, `orders_get`, `shutdown`.
- `info.visible=False` produz `not_measured/reason=symbol_not_in_market_watch`; o coletor nunca adiciona o símbolo. `symbol_info=None` tem razão distinta.
- Sondas: ±1 tick informativa, ±10 ticks intermediária e movimento grande `max(100 ticks,1%)`; valores direcionais BUY/SELL e profit/loss.
- Movimentos são limitados por `session_price_limit_upper/lower` quando publicados; clamp sem distância útil vira `not_measured` com razão explícita.
- Tolerância por sonda: `10^(-currency_digits) + 1%·|esperado|`; não há piso fixo de um centavo para contas não-USD.
- Conta registra `currency_digits`, `margin_mode`, `trade_allowed`, `trade_expert`. Este último é apenas uma permissão para Expert Advisors, não a posição atual do botão Algo Trading; não bloqueia uma coleta read-only. A allowlist e a confirmação humana do botão desligado são a proteção efetiva.
- Símbolo registra `spread`, `spread_float`, `trade_stops_level`, `trade_freeze_level`, `trade_calc_mode`, `volume_limit`, `trade_mode`, `path`, além dos campos do spec anterior.
- Login somente como `login_sha256`; `script_sha256` e `terminal.build` obrigatórios.

### BT-04 fail-closed

- Remover FX atual, pares sintéticos e tabela de fallback do motor clássico.
- Ler moeda real de `account_info().currency`.
- `currency_profit != account_currency`, moeda ausente ou `tick_size=0` retorna `create_empty_result(..., error=...)`, sem trades ou zero plausível.
- Mesma moeda segue sem conversão nesta etapa; evidência futura poderá desbloquear outros casos de forma aditiva.

### D9 — swap

- `_point_value` devolve `None` quando moeda da conta/lucro está ausente ou difere; `swap_one_night` mantém `exact=False` nesse caso.
- Mesma moeda preserva o cálculo atual. Não se infere taxa.

### DOC-05 — margem de execução

- Substituir `AGGREGATE_TARGET_BUFFER_RATE` por `execution_margin_rate=0.0` versionado.
- `protected_target_profit` permanece na API por compatibilidade e é igual a `target_profit` quando a margem é zero.
- Atualizar os dois testes fixados e exigir `projected_total` aproximadamente igual ao alvo com margem zero.
- Margem realizada, slippage e comissão exigem `history_deals_get` em autorização separada.

## Trilha B — única coleta real, ainda pendente

Antes do comando real são necessários: login e servidor concretos, terminal aberto/logado, algo trading desligado e todos os ativos da matriz já presentes no Market Watch. A execução deve usar `scripts/collect_mt5_economics.py --collect --account <login> --out docs/forensics/`, com revisão humana do JSON e hash do script. Nada disso será feito nesta Trilha A.

## Trilha C — depois da evidência

- Duas execuções em horários distintos, mesma classificação estável ou divergência explicada.
- Revisão humana antes de qualquer regra desbloqueada.
- `economics_version`/`economics_basis` aditivos, valores direcionais e spread instantâneo apenas como informação.
- Sem classificação verificada para um ativo, P&L continua bloqueado.

## Não objetivos

Não medir slippage/comissão/swap pago/histórico de câmbio; não alterar DST-04 além de mantê-lo bruto e declarado; não criar modelo de custo; não integrar branch, abrir endpoint ou iniciar G3–G8. ICT-01 e INT-01 continuam retirados.
