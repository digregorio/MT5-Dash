# Forense ICT × DST + Persistência — 2026-11-16

> **Reconciliação (2026-12-10):** `integrated/historical`. O ledger original registra implementação/reconciliação concluídas apesar dos checkboxes preservados. Números históricos não são validação atual; consulte `docs/STATUS.md`.

Fontes: `data/ops.sqlite` (`ict_ideas` 165 live 03–16/11, `trades` 1270, `alerts` 7716,
kv `dst_trades_state` 97, `ict_bars` 88k), `data/trade_journal.json` (908),
`data/ict/alerts-*.v1.jsonl` (7800). Engine ICT única: `2026-10-24.3`.

## 1. Entrada M5 × Ordem na Borda (limit)

| Métrica | M5 | Limit (borda) |
|---|---|---|
| n resolvidos | 26 | 85 |
| W / L | 11 / 15 (42.3%) | 18 / 67 (21.2%) |
| ExpR | **+0.70R** (IC95 ≈ [-0.24, +1.64]) | **-0.10R** (IC95 ≈ [-0.51, +0.32]) |
| Total R | +18.25R | -8.44R |
| RR médio planejado | — | 3.94 (breakeven 20.2%) |

**Veredito: NÃO é possível afirmar superioridade do M5.** O gap é viés de seleção:

- M5 só existe se houve confirmação (close além do nível). Limit existe em toda ideia
  que entrou na zona. **Pareado nas mesmas 26 ideias: limit +0.86R > M5 +0.70R**
  (limit melhor em 9, M5 em 2, empate 15). Na comparação justa, a borda é melhor.
- O prejuízo da borda mora nas **59 ideias limit-only que nunca confirmaram:
  exp -0.52R, win 11.9%** — o filtro de confirmação é que "salva" o M5, não o preço de entrada.
- Sem 3 outliers ≥6R (AUDUSD +6.87, USDCAD +6.63, JPN225 +6.04), M5 cai para **-0.06R (n=23)**.
  A cauda gorda, não a taxa de acerto, carrega o número.
- Ambos os IC95 incluem 0 → nenhum dos dois é estatisticamente diferente de zero.

Cortes (todos com n pequeno, apenas pistas):

- TF: H1 melhor (limit +0.29 n=30; M5 +1.36 n=11) · M15 pior (limit **-0.32 n=38, win 15.8%**) · H4 limit -0.31 n=17.
- Tier: **A+ 0/6 limit, zero confirmações M5** · A -0.13 · watch limit +0.01 n=56.
  Score invertido: 80+ → 0/6 wins; 70–79 → -0.13R. Calibração `ship=False` (mín. 300, há 85/26).
- Direção: long limit **-0.50R win 7.3% n=41** vs short +0.27R win 34.1% n=44 (confundido com regime de nov.).
- Zona: **FVG 0/16** · OB +0.09 n=54 · BREAKER +0.18 n=15.
- Símbolos limit 0 vitórias: NAS100 M15 0/7, USDJPY 0/6, US500 0/4, XAGUSD 0/4, UK100 0/4.
  Melhor NZDUSD +0.77 n=6. n=3–8 por símbolo → ranking inconclusivo.
- MFE dos 67 losers limit: 39 com MFE>0.5R, 16 >1R, 2 >2R → breakeven/trailing resgataria muitos.
- Funil: 165 detectadas → 85 limit resolvidas, 26 M5; **80 sem desfecho** (58 expirada sem retração =
  non-trades corretos, mas inflam o denominador). **23 ainda em tracking**, algumas `confirmada`
  desde 04/11 → tracker/horizonte possivelmente travado. Timeouts = 0 em toda a base
  (expR de `outcome_stats` inclui timeout em R, mas aqui não há nenhum; abertos são excluídos).

## 2. DEMA Supertrend (DST) × ICT

Ledger `dst_trades_state`: **97 trades, 91 fechados + 6 abertos, 100% M15, 09–16/11**.

| | DST (M15) | ICT limit (todas TF) | ICT M5 |
|---|---|---|---|
| n | 91 | 85 | 26 |
| Win | 28.6% (26W/65L) | 21.2% | 42.3% |
| ExpR | **-0.20R** | -0.10R | +0.70R (viés, ver §1) |
| PF / mediana | 0.62 / -0.58R | — | — |

- Sangria DST: 61 saídas `supertrend_exit` (35 prejuízos parciais ~-0.6R) + 30 stops -1R;
  avgWin +1.16R vs avgLoss -0.75R. O flip sai antes do momento de perder; stop morde cheio.
- Por símbolo M15 (n=3–9): US500 +0.64 n=5, NAS100 +0.51 n=7, XAUUSD +0.26 n=6 vs
  USDJPY -0.94 0/5, USDCAD -0.82 0/5, UK100 -0.70 0/5, HK50 -0.51 0/8.
- **Sem leitura histórica por asset×TF confiável**: há ranking (`compute_ranking_full`,
  chave `sym|tf|dir`), mas só 1 TF, n ínfimo, sem IC, sem curva R, sem histórico paginado.
  UI mostra ranking + 12 recentes + 10 do board. Backtest é efêmero (não persistido).
- Feed diverge do ledger: `DST_TRADE_CLOSED` 29 vs 91 fechados; `DST_SIGNAL` 65 vs 97 trades.
  Ledger é a verdade; alertas subnotificam (DEDUP_KINDS?).
- ICT vs DST sem coorte comum (gatilhos diferentes, janelas/TFs diferentes). Overlap M15
  contraditório (NAS100: ICT 0/7 -1R vs DST +0.51R) com n pequeno → **nenhum vencedor declaravel**.
  DST tem bleed mais "limpo" (PF 0.62 sem cauda gorda); ICT limit ≈ zero.

## 3. Persistência dos trades (veredito: parcial, com 3 bugs)

| Universo | Onde | Cobertura | Chave |
|---|---|---|---|
| MT5 histórico | `trades` (sqlite) 1270 | 25/09–08/11, USD, WIN/LOSS/BE | `ACCT:position:<id>` |
| Trades ao vivo | `trade_journal.json` 908 | 04–16/11 | `position:<id>` |
| DST paper | kv `dst_trades_state` 97 | 09–16/11, R, M15 | `dst-N` |
| ICT paper | `ict_ideas` 165 | 03–16/11, R | `idea_id` |

1. **IDs incompatíveis**: interseção de `trade_id` = 0; por `position_id` = 279. ~629 trades
   do journal (09–16/11) não estão no sqlite. `trade_history_sync` parado desde **08/11**.
   `/api/trade-history` usa `include_journal=False` → visão parcial/stale; só analytics merge.
2. **Bug de fuso**: `exit.time < entry.time` em **765/908 (84%)**, offset exato de 1h
   (entry em hora do servidor, exit em UTC). Duração, sessão, hora e analytics por período
   corrompidos nas linhas vindas do journal.
3. **Sem atribuição de estratégia**: journal `source.strategy=null` 908/908, magic 0 →
   P&L por estratégia em trades reais é impossível. Nenhum trade referencia `idea_id`/`dst-N`;
   paper (R) e real (USD) nunca reconciliam; DST/ICT fora do `TradeAnalyticsService`.
4. DST: blob kv sobrescrito a cada `_persist` (sem append-only), `snapshot()` trunca `recent[:50]`,
   backup só manual de 14/11. ICT ok nos índices (`outcome/result_r/limit_*`), mas
   `alerts` sqlite 7716 vs jsonl 7800 (84 divergentes); `source=replay` tem **0 ideias**
   (painel replay vazio); `m5_coverage=None` em 69/165. Endpoint `/api/ict/performance`
   (by_symbol) **não é consumido pela UI** — a visão por símbolo do ICT é invisível.

## 4. Plano de melhorias (priorizado)

### P0 — integridade (antes de qualquer conclusão de estratégia)
- [ ] Corrigir TZ do journal (`services/trade_journal_service.py`): gravar entry+exit em UTC
      canônico + conservar server time; teste `exit >= entry` e migração dos 908.
- [ ] Unificar identidade `trade_id = account_key:position_id` nos dois stores + script de
      backfill 09–16/11 para `trades`; sync incremental diário (alerta se >24h stale).
- [ ] Tag de estratégia em trades reais (magic/comment → `source.strategy`) no worker/bridge.
- [ ] DST: migrar kv blob → tabela `dst_trades` append-only (migração em `services/data_storage.py`);
      endpoint de histórico paginado substituindo `recent[:50]`; reconciliar
      `DST_TRADE_CLOSED` (29 vs 91) — logar drops do DEDUP.
- [ ] Investigar 23 `tracking=1` antigos (horizonte `window`/`past_horizon` em `ideas.py:362`);
      excluir timeout/aberto do expR deve ser documentado na UI, não implícito.

### P1 — clareza analítica (responde à queixa do painel)
- [ ] Endpoint único `/api/strategy-performance` (ICT + DST na mesma forma):
      por símbolo×TF×direção×tier: n, W/L, win%+Wilson, expR+IC, totalR, PF, avgW/L, MFE/MAE,
      curva de R acumulado, funil (detectada→zona→confirm→resolvida) e envelhecimento de abertos.
- [ ] DST board: tabela "Histórico por ativo" completa (hoje só ranking+12) + detalhe por ativo
      com lista paginada; persistir cada `run_backtest` (hoje efêmero) para comparar backtest×live.
- [ ] ICT track-record: mostrar **comparação pareada M5×limit** (a §1 mostra que inverte o headline),
      funil e aging; ligar `/api/ict/performance` na UI (hoje morto).
- [ ] Suprimir/ sombrear células com n<20 ("amostra insuficiente") em vez de ranquear ruído.

### P2 — rigor antes de declarar edge
- [ ] Gates de amostra: n≥30 por célula, expR com IC, sensibilidade a outliers (expR podado),
      split por regime. Rodar `backfill.py` (replay hoje = 0) para n maior antes de decidir.
- [ ] Recalibrar score: A+ 0/6 e 80+ 0/6 indicam pesos invertidos (`engine.py`);spielenín
      `calibration.py` só libera com 300 resolvidas. Pausar uso de tier como gate até calibrar.
- [ ] Experimentos de saída em replay: BE@1R (resgata 16/67 losers ICT) e variantes DST
      (só-stop vs flip com hold mínimo) — comparar em backtest persistido, nunca direto no live.
- [ ] Critério pré-registrado: célula só é edge com limite inferior do IC de expR > 0 e PF > 1.2.

### P3 — operação
- [ ] Job diário de reconciliação (ideas×alerts×ledger×journal×trades) com alarme de divergência
      (ex.: 84 alertas jsonl≠sqlite, 62 DST sem alerta).
- [ ] Relatório semanal: adicionar mediana/IC (a média +0.72R da W46 é caça de outliers).
