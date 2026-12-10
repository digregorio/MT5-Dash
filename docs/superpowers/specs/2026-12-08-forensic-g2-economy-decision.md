# G2 — Economia por ativo/broker: investigação e decisão

**Status:** investigação entregue em 2026-12-08. Nenhuma sessão MT5 foi aberta, nenhum
`order_send` foi executado e nenhum código de produção foi alterado. A coleta (passo 4) está
**bloqueada** até autorização humana separada (passo 3).
**Origem:** `docs/forensics/2026-12-06-laudo-motores-alertas-backtest.md` (§G2 — BT-04,
DOC-05, DST-04), `docs/superpowers/plans/2026-12-06-forensic-remediation.md` e o relatório
G1 em `docs/forensics/2026-12-06-remediation-verification.md`.
**Não substitui:** aprovação humana. Este documento é a resposta investigativa aos quatro
passos do G2, não um patch.

## 1. Respostas curtas

| Passo G2 | Resposta desta investigação | Estado |
|---|---|---|
| 1. Revisar consumidores do cálculo monetário e do buffer de TP | 10 defeitos localizados por leitura (D1–D10), 8 consumidores mapeados. Só um caminho (motor clássico) faz conversão cambial ad hoc; o caminho vivo de TP já usa projeção MT5 e falha fechado. | concluído |
| 2. Especificar coletor read-only e opt-in | Especificado em §4: `scripts/collect_mt5_economics.py`, dry-run por padrão, allowlist de chamadas, `order_send`/`order_check`/`symbol_select` proibidos, JSON versionado, testes offline com `mt5` falso. | concluído (spec) |
| 3. Autorização separada da sessão MT5 | Texto de pedido pronto em §5. Nada foi executado: sem autorização não há sessão, nem leitura de conta. | **bloqueado no humano** |
| 4. Medir moeda, tick values e `order_calc_profit` antes de alterar conversão/buffer | Matriz de medição e critério de aceite (1% + 1 centavo) definidos em §6. A evidência histórica existente é insuficiente para aceite (§2.3). | **bloqueado pelo passo 3** |

Conclusão operacional: **não** alterar conversão nem buffer antes da coleta. O que pode ser
decidido agora é o contrato de bloqueio (P&L não verificável vira `None`, nunca USD fixo) e a
semântica do buffer como margem declarada, ambos propostos em §3.

## 2. Consumidores revisados

### 2.1 Cálculo monetário

| # | Consumidor | Local | Como calcula hoje | Risco confirmado |
|---|---|---|---|---|
| C1 | Motor de backtest clássico | `services/backtest/engine.py:300-361` | `trade_tick_value`, depois FX pelo **bid atual** de `USD<ccy>`/`<ccy>USD`, depois tabela fixa de fallback | D1–D6; é o único ponto que inventa taxa |
| C2 | Função de lucro | `services/backtest/profit.py:8-51` | `(Δpreço/tick_size)·tick_value·volume − spread` | D6 (fallback `contract_size` fora da moeda da conta) |
| C3 | Sensibilidade do TP (vivo) | `services/tp_calculator.py:130-230` | prioridade `account_sensitivity_*` (`order_calc_profit`) → razão observada do P/L real → metadado como último recurso | correto em prioridade; ainda aceita metadado quando o símbolo não foi marcado como estrangeiro |
| C4 | Projeção nativa | `services/mt5_service.py:20-86` | `_project_symbol_sensitivity` com `order_calc_profit` BUY/SELL, ±(100 ticks ou 1%), memoizada por símbolo+bucket de preço | padrão de referência para o coletor; N+1 já mitigado |
| C5 | Instalação do TP | `services/mt5_service.py:926-1031` | consome C3 e envia `TRADE_ACTION_SLTP` | buffer entra no preço real instalado (D8) |
| C6 | Swap projetado | `services/market_close_service.py:152-232` | `tick_value·point/tick_size`; moeda da conta default `"USD"` | D9 |
| C7 | Backtest DEMA Supertrend | `services/dema_supertrend_indicators.py:324+` | opera em **R**, sem dinheiro; `exit_experiments.py:65` declara custos brutos | nenhum risco cambial; DST-04 é ausência de custo declarada |
| C8 | Snapshots de tick | `services/mt5_service.py:599-625`, `operational_runtime.py:637,709`, `notification_service.py:1191` | expõem `tick_value`/`tick_value_profit`/`tick_value_loss` | sem semântica de moeda anexada ao valor exportado |

Callers reais: o motor clássico só é instanciado pelo legado (`legacy/streamlit-dashboard/app.py:131`)
e pela suíte `tests/backtest/*`; a UI atual (`src/pages/Strategies.jsx:323`) só expõe o DST, que
já declara “sem slippage/custo”. O caminho **vivo** com dinheiro é C3→C5.

### 2.2 Defeitos confirmados por leitura (sem MT5)

- **D1 — conta fixa em USD.** `engine.py:322-325` comenta “account currency USD” e compara
  `profit_currency` a `"USD"`. A moeda real está disponível em `mt5_service.py:415`
  (`account_info.currency`) e é ignorada.
- **D2 — FX do instante presente em período histórico.** `engine.py:328-341` usa o bid **de
  hoje** para converter trades de qualquer data. É anacronismo/lookahead cambial; não existe
  cobertura histórica de câmbio no repositório.
- **D3 — fallback silencioso.** `engine.py:344-356` aplica JPY `1/150`, EUR `1.08`, GBP `1.27`,
  etc. quando o par de conversão não é encontrado. É o mesmo padrão que o laudo de 2026-12-06
  mandou eliminar (“nem USD fixo nem fallback 1,08 silencioso”).
- **D4 — conversão dupla indetectável.** Se o broker já publica `trade_tick_value` na moeda da
  conta **e** `currency_profit != USD`, `engine.py:359` multiplica de novo. Nada distingue os
  dois casos — é exatamente BT-04 (“conversão pode ser dupla ou necessária conforme ativo/broker”).
- **D5 — variantes profit/loss ignoradas.** `engine.py:304` usa só `trade_tick_value`; o broker
  já expõe `trade_tick_value_profit/loss` (usados em `tp_calculator.py:130-136`), inclusive
  assimétricos em CFDs.
- **D6 — `tick_size == 0` passa o gate.** O gate é `trade_tick_value > 0`
  (`engine.py:300`); com `tick_size == 0` o cálculo cai em `profit.py:35-40`
  (`profit.py:35`), que está na moeda do **ativo**, não na da conta, e retorna número plausível.
- **D7 — custo zero não declarado por execução.** `spread_points` nasce `0.0`
  (`engine.py:94,120`; `facade.py:31,58`) e nenhum caller desta árvore informa outro valor.
  O resultado parece líquido sem declarar que é bruto.
- **D8 — buffer de 0,63636% em cima de uma observação.** `tp_calculator.py:21-25,97,185`
  (`22,00 → 21,86`) infla `protected_target`, que é a base do TP **instalado**
  (`mt5_service.py:974+`). Está fixado por teste (`tests/test_server_side_tp.py:15,21`) e nada
  mede a folga de execução atual.
- **D9 — swap presume semântica de tick value.** `_point_value` (`market_close_service.py:152-163`)
  trata `trade_tick_value` como moeda da conta; `_base_unit_value` (`:165-183`) usa
  `account_currency` default `"USD"` e devolve `None` só para cross sem taxa.
- **D10 — resultado não é marcado como verificado.** Nenhum caminho devolve “P&L não
  verificável”: o motor sempre entrega um número. Falta um campo de base econômica por
  resultado/símbolo (proposta em §3.1).

### 2.3 Evidência histórica disponível e o que ela não cobre

`docs/forensics/2026-11-17-tp-asset-economics.json` existe na árvore-base
(`Metatrader Dash/MT5-Dash/docs/forensics/`) mas **não** nesta worktree, e contém 22 registros
de um único instante (2026-11-17T03:29:59Z, conta USD), com um movimento de 1% por símbolo.
Razões medidas: JP225 159,36; HK50 7,849; UK100 0,758; GER40 0,909; AUS200 1,482; SWI20 0,840;
USDJPY 1,008; pares EUR/CHF ~1,000; USD 1,000.

Ela **não** basta como aceite porque não registra: `trade_tick_size`, `trade_tick_value`,
`trade_tick_value_profit/loss`, `point`, `digits`, `volume_min/step/max`, spread/bid/ask,
movimento de ±1 tick, separação BUY/SELL (e lucro/perda), nome/path do símbolo do broker,
moeda da conta por login, build do terminal nem hash do coletor. Também não há repetição em
outro horário/broker. Portanto: **evidência prévia útil para hipótese, insuficiente para regra.**

## 3. Decisões propostas

### 3.1 Regra monetária versionada

| Opção | Conteúdo | Prós | Contras | Veredito |
|---|---|---|---|---|
| A | Manter metadado + FX atual + tabela fixa | nenhum patch | D1–D4; viola o laudo | rejeitar |
| B | Sensibilidade por símbolo via `order_calc_profit` em runtime, memoizada, falha fechada | já validado em produção (C4); sem tabela mágica | não cobre período histórico; +chamadas MT5 por símbolo | **runtime** |
| C | Classificação versionada por broker/ativo obtida por medição (`tick_value` já na moeda da conta **ou** na moeda de lucro), revalidada em runtime | torna backtest histórico correto para símbolos medidos; elimina conversão dupla | depende da coleta; exige versionar broker/servidor | **regra durável** |

**Recomendação:** C como regra durável, B como verificação em runtime, e bloqueio quando
nenhuma das duas fontes for verificada.

Regras propostas (a implementar somente após §5/§6):

1. Nenhuma taxa de câmbio é inventada; nenhuma conversão usa o bid do instante da execução do
   backtest. Sem cobertura histórica, o campo monetário fica `None` e o relatório mostra `N/D`.
2. Novo contrato aditivo no resultado: `economics_version='1'` e, por símbolo,
   `economics_basis ∈ {account_currency_projection, verified_metadata, blocked}`. Nenhum
   resultado mistura bases sem declarar.
3. `trade_tick_value_profit/loss` direcionais substituem o valor único quando medidos como
   assimétricos.
4. `spread_points > 0` ou `costs='gross'` explícito em todo resultado; nunca bruto disfarçado de
   líquido.
5. `tp_calculator` mantém a prioridade atual (nativa → observada → metadado) e passa a exigir
   `account_sensitivity_required` também para símbolos medidos como “metadado na moeda de lucro”,
   inclusive quando há `price_open` disponível.

### 3.2 Buffer de TP (DOC-05)

| Opção | Conteúdo | Risco | Veredito |
|---|---|---|---|
| A | Manter 0,63636% “por segurança” | superestima ~0,64%; alvo exibido ≠ alvo real; uma observação de 2026-11 | rejeitar |
| B | Remover e revalidar | se existir folga de execução, o alvo volta a ficar curto | **recomendado depois da medição** |
| C | Substituir por margem medida do histórico de deals | mede folga real, mas exige autorização de `history_deals_get` (não é G2) | adiar |

**Recomendação:** após a coleta confirmar a sensibilidade nativa dentro da tolerância, remover
`AGGREGATE_TARGET_BUFFER_RATE` e substituir por um campo versionado
`execution_margin_rate` com default `0.0`; `protected_target_profit` passa a ser igual a
`target_profit` quando a margem é zero. A folga de execução, se necessária, deve ser medida
no histórico de deals em pedido separado — o coletor de tick não mede slippage.

### 3.3 Custos DST-04

Manter **bruto e declarado** (`exit_experiments.py:65`, UI `Strategies.jsx:323`). Não inserir
spread/comissão arbitrários. Um modelo de custo só entra depois de medir spread real (bid/ask do
coletor) e slippage (deals), com versão própria.

## 4. Coletor read-only e opt-in (especificação)

### 4.1 Entrada e opt-in

- Arquivo: `scripts/collect_mt5_economics.py`; núcleo puro testável em
  `services/mt5_economics.py` (montagem de registros sem `mt5`).
- **Dry-run é o default:** sem `--collect`, imprime a matriz de candidatos e sai com código 0,
  sem importar `MetaTrader5`.
- `--collect` exige `--account <login>` igual ao login de `account_info()`; divergência →
  código 2 e nenhum arquivo escrito.
- `--symbols A,B` restringe; `--out` deve resolver dentro de `docs/forensics/` (senão código 2).
- Nenhum agendamento, daemon, endpoint, estado no app ou escrita em `data/`.

### 4.2 Chamadas permitidas (allowlist)

`initialize`, `terminal_info`, `account_info`, `symbols_get`, `symbol_info`,
`symbol_info_tick`, `order_calc_profit`.

`order_calc_profit` é cálculo puro no terminal e não envia ordem; é a única função `order_*`
autorizada.

**Proibidas explicitamente:** `order_send`, `order_check`, `symbol_select`, `positions_get`,
`orders_get`, `history_*`, `copy_rates_*`, `shutdown` e qualquer escrita em configuração. Sem
`symbol_select`, símbolo fora do Market Watch vira `not_measured`; adicionar símbolo é ação
humana, fora do coletor.

### 4.3 Sondas por símbolo

1. Referência de preço: `ask` para BUY, `bid` para SELL (`symbol_info_tick`); registrar os dois.
2. Volume: `volume_min`, arredondado para `volume_step`; registrar também 1 lote quando permitido.
3. **P1 — ±1 tick:** `order_calc_profit(BUY|SELL, vol, ref, ref ± tick_size)`; registrar cru.
   Centavos podem arredondar para 0/0,01: P1 é informativo, não critério de falha isolado.
4. **P2 — movimento grande:** `distance = max(100·tick_size, 1%·ref)`, arredondada ao tick, para
   os dois sentidos, BUY e SELL; escalar linearmente para 1 tick por lote.
5. **Esperado pelo metadado:** `(move/tick_size)·tick_value·volume`, usando
   `trade_tick_value`, `trade_tick_value_profit` e `trade_tick_value_loss` separadamente.
6. **Razão:** `metadata_to_native = esperado_metadado / projeção_nativa_por_tick`, por direção e
   lado (lucro/perda). Assimetria entre profit e loss acima da tolerância é registrada como
   `asymmetric=true`.

### 4.4 Tolerância (a aprovar antes da coleta)

Aceite por sonda: `|nativa − esperada| ≤ 0,01 + 1%·|esperada|` na moeda da conta. P2 é o
critério; P1 só é comparado após a isenção de arredondamento de centavos. Fora da tolerância →
`status=mismatch`, e os símbolos afetados ficam bloqueados para conversão.

### 4.5 Saída

JSON `mt5-economics/1` em `docs/forensics/2026-12-08-mt5-economics-<server-slug>.json`
(servidor real, sem credenciais), contendo:

- `schema_version`, `collected_utc`, `script_sha256`, `python`, `terminal{build,name}`;
- `account{login_sha256, currency, server, company, margin_mode}` — login nunca em claro;
- `records[]` com `symbol` bruto, `path`, `canonical`, `currency_base`, `currency_profit`,
  `digits`, `point`, `trade_tick_size`, `trade_tick_value`, `trade_tick_value_profit`,
  `trade_tick_value_loss`, `trade_contract_size`, `volume_min/step/max`, `calc_mode`,
  `bid`, `ask`, `spread_points` e as sondas P1/P2 com projeção, esperado, razão, erro relativo,
  `status ∈ {verified, mismatch, not_measured, error}` e `reason` textual;
- `not_measured[]` nominal (símbolo pedido e ausente) — nunca substituído por ratio inventado;
- `failures[]` para erros de chamada, com nome da função e mensagem.

Nada de senha, token, IP, caminho de instalação do terminal ou dados de posição.

### 4.6 Falhas e códigos de saída

- `0`: relatório escrito (mesmo com `mismatch`/`not_measured`); resumo no stdout.
- `1`: `MetaTrader5` ausente/terminal não conectado — nenhum arquivo.
- `2`: conta divergente, `--out` fora de `docs/forensics/` ou argumento inválido.
- `4`: autoverificação de schema falhou (nada publicado).

### 4.7 Testes offline (obrigatórios antes de qualquer sessão real)

- `tests/test_mt5_economics_collector.py` com módulo `mt5` falso injetado: monta P1/P2,
  classifica `verified/mismatch/not_measured`, valida tolerância e arredondamento de centavos.
- Teste de allowlist: o falso explode em `order_send`/`order_check`/`symbol_select`; a suíte
  falha se o coletor tocar qualquer uma.
- Teste de schema: campos obrigatórios e ausência de `login` em claro.
- Dry-run não importa `MetaTrader5` nem abre sessão.

### 4.8 Não objetivos do coletor

Não mede slippage, comissão, swap pago, spread histórico, execução de TP, nem valida backtest.
Não corrige o motor. Não altera `tp_calculator`, `config.py`, flags ou estado operacional.

## 5. Pedido de autorização separada (MT5)

> Autorizo **uma** execução do coletor read-only `scripts/collect_mt5_economics.py --collect`,
> na conta `<login>` do servidor `<server>`, terminal MT5 já aberto e logado, com algo trading
> desligado por precaução. A execução pode chamar apenas `initialize`, `terminal_info`,
> `account_info`, `symbols_get`, `symbol_info`, `symbol_info_tick` e `order_calc_profit`; é
> proibido `order_send`, `order_check`, `symbol_select`, leitura/cópia de histórico, alteração de
> configuração, reinício de serviço ou escrita em `data/`. A saída é um único JSON local em
> `docs/forensics/`, com login hasheado e sem credenciais, que eu revisarei antes de qualquer
> mudança de código. A autorização vale para as sondas especificadas em §4.3 nos ativos da §6.1
> e expira ao fim da execução.

Enquanto essa autorização não existir, os passos 3–4 permanecem pendentes e **nada** de conversão
ou buffer deve ser alterado.

## 6. Plano de medição e critério de decisão

### 6.1 Matriz mínima

| Prioridade | Ativos (quando existirem no broker) |
|---|---|
| 1 | USDJPY, EURJPY, EURCHF, EURUSD, GBPUSD, AUDUSD, XAUUSD/GOLD |
| 2 | JP225/JPN225, HK50, GER40, UK100, AUS200, US30, US100, US500, EU50, FRA40, SWI20, USOIL/WTI, SILVER |
| 3 | BTCUSD, ETHUSD e demais símbolos com posição aberta na conta |

Cada ativo entra por **nome bruto do broker**; aliases canônicos vêm de
`services/instrument_identity.py`. Ausente = `not_measured` explícito.

### 6.2 O que a medição decide

1. `currency_profit == account_currency` → metadado é candidato a conversão zero (verificar §6.4).
2. `currency_profit != account_currency` e razão metadado/nativa ≈ 1 dentro da tolerância →
   `tick_value` **já** está na moeda da conta; **não** converter (elimina D4).
3. `currency_profit != account_currency` e razão ≈ taxa de câmbio → metadado está na moeda de
   lucro; converter por projeção nativa em runtime, nunca por tabela fixa.
4. `profit/loss` assimétricos → usar o valor direcional; documentar no registro.
5. Ausência de `symbol_info`/`order_calc_profit` → símbolo bloqueado (P&L `None`).

### 6.3 O que a medição não decide

Slippage de execução, comissão, swap efetivamente pago e câmbio histórico. Esses pontos exigem
histórico de deals (autorização diferente) ou não têm fonte no terminal.

### 6.4 Aceite da coleta

- 100% dos ativos da prioridade 1 medidos (ou `not_measured` registrado e aceito pelo humano).
- Nenhum `order_send` no código nem no log; hash do script e do JSON registrados.
- Duas execuções em horários distintos com a mesma classificação por símbolo (estabilidade),
  ou a divergência explicada por mudança de spread/preço.
- Revisão humana do JSON antes de qualquer patch.

## 7. Sequência e estado

| Passo | Estado |
|---|---|
| 1. Revisar consumidores | **concluído** (D1–D10, §2) |
| 2. Especificar coletor | **concluído** (§4) |
| 3. Autorização MT5 | **pendente do humano** (§5) |
| 4. Medir moeda/tick/`order_calc_profit` | **bloqueado** pelo passo 3 |
| 5. Implementar regra monetária e mexer no buffer | **não autorizado**; só após 4 |

## 8. Perguntas abertas (responder antes da coleta)

1. A conta alvo é USD e de um único broker? *Recomendação:* confirmar por `account_info` na
   coleta, não por memória; se houver mais de um broker, repetir o JSON por servidor.
2. Aceitar que símbolos não verificados fiquem com P&L `None` no backtest (regressão visível)
   em vez de conversão aproximada? *Recomendação:* aceitar; é o contrato do laudo.
3. Remover o buffer de TP imediatamente após a coleta, sem esperar a medição de slippage?
   *Recomendação:* sim, com `execution_margin_rate=0.0` versionado; slippage vira pedido separado.

## 9. O que este documento não autoriza

Não autoriza sessão MT5, coleta, patch de `engine.py`/`profit.py`/`tp_calculator.py`, remoção do
buffer, mudança de flags, migração de dados, merge/push, nem declarar BT-04/DOC-05/DST-04
resolvidos. Somente a autorização de §5 destrava a coleta; somente a coleta destrava o patch.
