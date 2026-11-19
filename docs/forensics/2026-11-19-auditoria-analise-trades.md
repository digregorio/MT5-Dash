# Auditoria — Aba Análise de Trades

**Data:** 2026-11-19
**Escopo auditado:** ingestão e deduplicação de trades, identidade por conta/corretora, múltiplas corretoras/contas, moedas, filtros de data/direção, API de análise, períodos e interface `Analysis.jsx`.

## Resumo executivo

A estrutura já possuía os elementos principais para múltiplas corretoras: identidade por `account_key`, símbolo canônico para consolidação de aliases, separação por corretora/conta e SQLite com chave primária de `trade_id`.

A auditoria encontrou e corrigiu um problema de duplicidade real entre histórico MT5 e journal: a deduplicação usava `exit_time` como parte da chave. Quando o journal era reconciliado com o fechamento definitivo do deal, o horário mudava e o mesmo trade poderia ser somado duas vezes. Também foram corrigidos risco de mistura de moedas, falha silenciosa na ingestão, reprocessamento de deals repetidos, filtros com datas/direção normalizadas de forma inconsistente, metadados de sync por conta e um erro na ação **Atualizar** da interface.

Após as correções, os testes de análise e a suíte completa passaram, e o build frontend foi concluído. Não foram identificados bugs remanescentes nos fluxos auditados.

## Fluxo auditado

```text
MT5 history_deals_get
        ↓
TradeHistoryService
        ↓  (agrupa por position_id da conta ativa)
SQLite trades (trade_id = account_key:position:<position_id>)
        ↓
/api/trade-history e /api/trade-analytics
        ↓  (merge opcional com journal fechado)
TradeAnalyticsService (deduplicação, filtros, agregações)
        ↓
Analysis.jsx (filtros por corretora/conta, moeda e período)
```

O journal (`TradeJournalService`) usa a mesma identidade `account_key:position:<position_id>`, de modo que um `position_id` reutilizado em outra conta ou corretora não é confundido com a posição original.

## Verificação nos dados reais

Consulta somente leitura sobre o SQLite operacional atual:

| Verificação | Resultado |
|---|---:|
| Trades históricos persistidos | 2.277 |
| IDs de trade duplicados no histórico | 0 |
| `account_key + position_id` duplicados no histórico | 0 |
| Contas representadas | 3 |
| Corretoras representadas | DOOTECHNOLOGY, PEPPERSTONEBS, XMGLOBAL |
| Moedas encontradas | USD |
| Journal fechado | 1.435 |
| Journal com o mesmo `trade_id` já presente no histórico | 1.279 |
| Journal com mesmo `trade_id`, mas `exit_time` divergente | 114 |

Antes da correção, os 114 registros reconciliados podiam entrar novamente na análise porque a chave composta incluía o horário de saída.

Após a correção, a mescla atual contém 3.712 registros (2.277 históricos + 1.435 do journal) e produz 2.433 posições fechadas únicas, com `duplicates_removed=1279`.

## Achados e correções

### 1. Deduplicação de trades — corrigido

**Problema:** `_filtered_trades` deduplicava por `(account_key, position_id, exit_time)`. A reconciliação de journal pode substituir o horário observado pelo horário do deal. Isso causava dupla contagem.

**Correção:** criada `TradeAnalyticsService.deduplicate_trades`:

- identidade principal: `(account_key, position_id)`;
- o histórico aparece primeiro e prevalece sobre o journal quando há duplicidade;
- `position_id` reutilizado em outra conta permanece separate porque a conta faz parte da chave;
- registros sem identidade suficiente são preservados individualmente, em vez de serem colapsados;
- `coverage.duplicates_removed`, `records_loaded` e `input_records` passam a ser expostos no relatório.

**Arquivos:**

- `services/trade_analytics_service.py`
- `api/main.py`
- `src/pages/Analysis.jsx`

### 2. Preparação para múltiplas corretoras e contas — corrigido/reforçado

**Características confirmadas:**

- `account_key` é derivado de broker, login e servidor;
- `canonical_symbol` consolida aliases como `GOLD`/`XAUUSDm` para `XAUUSD`;
- `by_broker_symbol` mantém separados os símbolos originais por corretora;
- `coverage.multi_account_assets` identifica ativos consolidados entre contas;
- filtros de corretora e conta foram mantidos e cobertos por testes;
- o endpoint de filtros agora também considera registros fechados do journal, incluindo contas sem histórico completo sincronizado.

**Correção adicional:** o metadado de sincronização agora mantém `accounts`, com um registro por `account_key`, além do formato anterior no nível principal. Assim, sincronizar outra conta não apaga o status das contas anteriores.

**Limite operacional:** o sync atual sincroniza a conta ativa do terminal MT5. Para ter cobertura completa de todas as corretoras/contas, cada terminal/conta relacionada precisa passar pelo processo de sincronização. O armazenamento e a análise já aceitam os resultados dessas contas sem migração estrutural.

**Arquivos:**

- `services/data_storage.py`
- `services/instrument_identity.py`
- `services/storage/sqlite_store.py`
- `api/main.py`
- `src/pages/Analysis.jsx`

### 3. Moedas diferentes — corrigido

**Problema:** a análise somava `net_profit` de todas as contas mesmo se representassem moedas diferentes, produzindo um total sem significado financeiro. A interface também podia falhar ao formatar moeda inválida ou ausente.

**Correção:**

- `TradeAnalyticsService.analyze` retorna `status=mixed_currency` quando mais de uma moeda está presente;
- as métricas monetárias agregadas não são expostas nesse modo;
- `coverage.currencies` e `by_currency` mostram cada moeda separadamente;
- períodos exibem `by_currency` e não somam valores entre moedas;
- a análise de IA retorna `422` em vez de pedir ao modelo que consolide moedas não convertidas;
- a interface exibe aviso e resultado separado por moeda;
- `money()` em `src/lib.jsx` trata códigos inválidos sem lançar `RangeError`.

Para ver os demais indicadores consolidados, selecione uma conta ou corretora de moeda única.

**Arquivos:**

- `services/trade_analytics_service.py`
- `api/main.py`
- `src/pages/Analysis.jsx`
- `src/lib.jsx`

### 4. Ingestão de histórico — corrigido

**Problemas:**

1. Se `history_deals_get` retornava `None`, o serviço tratava como janela vazia e podia registrar sucesso com zero trades.
2. Deals com o mesmo ticket repetidos eram somados mais de uma vez ao reconstruir uma posição.

**Correções:**

- falha do MT5 agora é registrada como erro de sincronização, não como sucesso vazio;
- deals são deduplicados por ticket durante a construção das posições;
- a identidade de cada trade continua sendo `account_key:position:<position_id>`;
- o SQLite sobrescreve pelo `trade_id`, tornando a ressincronização idempotente.

**Arquivos:**

- `services/trade_history_service.py`
- `services/storage/sqlite_store.py`
- `services/data_storage.py`

### 5. Filtros e direção — corrigido

**Problemas:**

- filtros de data podiam aceitar registros com `exit_time` ausente/corrompido;
- direção numérica MT5 (`0`/`1`) não era normalizada de maneira robusta;
- datas `dd/mm/yyyy` eram tratadas de forma incompleta.

**Correções:**

- filtro com data inicial/final exclui registros sem data de saída válida;
- datas são normalizadas para ISO antes da comparação;
- `0`, `buy`, `long` são tratados como `Buy`; `1`, `sell`, `short`, como `Sell`;
- o formato persistido da API permanece `Buy`/`Sell`.

**Arquivo:** `services/trade_analytics_service.py`

### 6. Interface — corrigido

**Problemas:**

- o botão **Atualizar** passava o evento do React como `signal` para `load`, uma chamada que não usa `AbortSignal`;
- resultados de períodos em moedas misturadas podiam ser exibidos com uma única moeda.

**Correções:**

- botão chama `load(undefined)`;
- moeda do recorte é derivada do relatório e dos filtros;
- períodos mistos exibem o detalhamento por moeda e a marca `Várias moedas`;
- formatação monetária não quebra para moeda inválida/ausente.

**Arquivos:**

- `src/pages/Analysis.jsx`
- `src/lib.jsx`

## Testes adicionados

Novo arquivo de regressões:

- `tests/test_trade_analysis_audit.py`

Ele cobre:

1. mesma posição com horários de saída diferentes não é duplicada;
2. mesmo `position_id` em contas diferentes permanece separado;
3. histórico prevalece sobre journal duplicado;
4. direção MT5 numérica e filtros de data inválidos/ausentes;
5. moedas diferentes não são somadas;
6. deal com ticket repetido não é somado duas vezes;
7. falha no fetch é registrada como erro;
8. metadados de sync são separados por conta;
9. endpoint de análise e períodos deduplicam journal reconciliado;
10. períodos misturam moedas com segurança.

## Validação executada

```bash
python -m pytest tests/test_trade_analysis_audit.py \
  tests/test_trade_history_analytics.py \
  tests/test_trade_analytics_periods.py \
  tests/test_trade_journal_identity.py \
  tests/test_trade_journal_time.py \
  tests/test_reconcile_journal_history.py \
  tests/test_history_identity_backfill.py \
  tests/test_sqlite_store.py -q
```

Resultado: **58 passed**.

Suíte completa:

```bash
python -m pytest tests -q
```

Resultado: **928 passed, 3 skipped**.

Frontend:

```bash
npm run build
```

Resultado: build concluído. O Vite emitiu apenas o aviso de chunk maior que 500 kB; não houve erro de compilação.

## Arquivos relacionados às correções

- `services/trade_analytics_service.py`
- `services/trade_history_service.py`
- `services/data_storage.py`
- `api/main.py`
- `src/pages/Analysis.jsx`
- `src/lib.jsx`
- `tests/test_trade_analysis_audit.py`

Outros arquivos com alterações preexistentes no repositório não foram usados como base para as conclusões desta auditoria.

## Conclusão

A aba **Análise de Trades** está preparada para consolidar múltiplas corretoras/contas sem confundir `position_id` entre contas, sem duplicar trades já reconciliados entre histórico e journal, e sem somar valores de moedas diferentes. Os fluxos auditados foram cobertos por testes de regressão, e a suíte completa passou.
