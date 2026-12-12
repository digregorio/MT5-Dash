# AI Agent Lens no MT5 Dash — análise de integração e plano de melhorias

> **Reconciliação (2026-12-10):** `partially_integrated`. Contrato/contexto foram aproveitados; score, Pine/TradingView, receptor e firehose foram rejeitados. Esta análise é histórica e contém fotografias anteriores à integração. Consulte [STATUS](../STATUS.md) e ADR-007 em [DECISIONS](../DECISIONS.md).

**Data:** 2026-11-15
**Status:** análise concluída; nenhuma linha de código de integração escrita; nenhuma escrita em `data/ops.sqlite`.
**Revisão:** 2026-11-15 (terceira passada — auditoria forense independente) — validação integral contra o checkout `MT5-Dash` e os 8 arquivos completos de `roan-maverick/tradingview-indicator-for-ai-agents` (`f1aa6ce1`); correções de consistência e novos achados incorporados (ver §1.4 e §5.4). Recomendação central mantida e refinada.
**Escopo:** avaliar se a integração — total ou parcial — do [AI Agent Lens](https://github.com/roan-maverick/tradingview-indicator-for-ai-agents) (`roan-maverick/tradingview-indicator-for-ai-agents`) traz ganho real de **performance** e **robustez** a este dashboard, e sob quais condições. O critério de corte é explícito: só entra o que muda o comportamento do sistema, não o que apenas acrescenta superfície.
**Método comparável:** `docs/history/KRONOS_ANALISE_INTEGRACAO.md` (mesma estrutura de análise, aplicada ao Kronos).
**Documentos considerados:** `docs/IA.md` (atualizado nesta revisão para refletir `ict-review-input-v2` e corrida multi-modelo), `docs/OFFICIAL_SOURCE_OF_TRUTH.md`, `docs/superpowers/plans/2026-11-14-ict-dst-drex-forensic-improvements.md` (correções prévias — este relatório separa o que já foi corrigido do que segue aberto).

---

## 0. Conclusão executiva

**Recomendação: integração parcial. Importar o contrato, a precedência determinística de regime e o modelo de conteúdo do pacote. Não importar o indicador, o score, o receptor nem a dependência do TradingView.**

O AI Agent Lens não é um sistema melhor que este dashboard — é um **formato**. Ele resolve um problema que este projeto tem e ainda não nomeou: **não existe um produtor determinístico único de "estado de mercado por candle fechado"**. O que existe são **três consumidores distintos** que precisam dele e o contornam com subconjuntos parciais ou pedindo ao modelo de decisão/linguagem que adivinhe.

Três ganhos concretos, todos verificáveis no código atual:

1. **Contexto de mercado determinístico para três consumidores já existentes (robustez — o ganho principal).**
   - **(a) Gate de risco do DEMA Supertrend:** pergunta ao Drex sobre `regime`, `volatility_state` e `news_risk`, mas envia apenas microestrutura medida — `{symbol, timeframe, side, close, atr_ratio, dema_distance_atr, flips_last_50, minutes_to_high_impact_event}` (`services/ai/drex_adapter.py:637-672`, alimentado por `dst_risk_context()` em `services/dema_supertrend_indicators.py:353-395` e chamado em `services/ict/alert_worker.py:788`). A policy em código já sabe vetar por `regime == "caotico"` e por `volatility_state > DREX_RISK_GATE_MAX_VOLATILITY_STATE` (`services/ai/drex_policy.py:150-163`), e a bateria já pergunta exatamente esses campos (`services/ai/drex_adapter.py:114-140`). Nota: o erro histórico de transporte HTTP 422 (34/34 em fail-open no plano forense) já foi corrigido em `drex_adapter.py:44-57`, mas a **lacuna epistêmica** permanece intacta: o consumidor existe, o limiar existe, o produtor não existe — o modelo infere regime sem dado direto de regime.
   - **(b) Consultas e scan on-demand do Drex (`_drex_context` em `api/main.py:1808-1922`):** terceiro consumidor antes omitido, que monta artesanalmente um mini-contexto M15/H1/H4 a cada chamada de `/api/ict/ai/drex-query` e `/api/ict/ai/drex-scan` (em até 6 threads paralelas batendo no SQLite) e hoje sofre de dois bugs silenciosos reais (ver A8): `killzone` cai sempre em `"none"` por `ModuleNotFoundError` engolido (`api/main.py:1867-1872`) e a variação de 24h (96 barras M15) é rotulada como `change_pct_last10` (`api/main.py:1825, 1887`).
   - **(c) Revisor sombra multi-modelo ICT (`services/ict/review_payload.py` + `prompts/review_v2.py`):** já opera em `ict-review-input-v2` com `po3`, mas continua cego à anatomia do candle de gatilho/confirmação, momentum/força e classificação de regime.
2. **Um contrato único e versionado para o contexto.** O projeto já versiona contratos (`schema_version`, `ict-review-input-v2` em `review_payload.py:24`, `drex-state-v1` em `drex_state.py`), mas o contexto técnico de mercado não tem contrato. Pior: a camada inter-projetos está **invertida**. O produtor existe (`edgefinder-clone/jobs/export_contracts.py:211-218` escreve `instrument_aliases.v1.json`, `universe.v1.json` e `context.v1.json`) e os consumidores existem, mas o job não rodou: `shared-contracts/` contém **apenas** `zones.v1.json`, então `GET /api/context` responde `unavailable` (`api/main.py:2143-2149`). E o único arquivo que existe vai na direção oposta — é produzido pelo Dash e **nenhum arquivo do clone o lê**. O contrato do pacote (schema id, enums fechados, nulos explícitos, fatores publicados) é o molde que falta.
3. **Publicar uma vez por candle fechado, ler barato.** O pacote do AI Agent Lens é um *delta por evento*, não um *dump periódico*. Este projeto tem o caminho certo para isso — a análise de estrutura já é bar-gated (`services/ict/alert_worker.py:356-361, 376`) e as barras já são cacheadas (`services/operational_runtime.py:486-491`) — e ao mesmo tempo tem o antipadrão oposto: `zones.v1.json` é reescrito inteiro (867.532 bytes) a cada 300 s, ~250 MB/dia de I/O, sem nenhum consumidor (`services/ict/alert_worker.py:937-960`).

**O que não importar:** o score de 5 fatores (soma linear sem calibração — o projeto já tem regressão logística com walk-forward e Brier, `services/ict/calibration.py:36-53`), o indicador Pine (dependência de plano pago do TradingView, alertas que expiram em 2 meses, um alerta por gráfico), o receptor como está (sem lock, sem deduplicação, sem rate limit, token em query string) e a persistência em firehose (todo o conteúdo do pacote é derivável de `ict_bars`).

O caminho de menor complexidade e maior valor é: **definir o contrato → implementar o produtor puro sobre barras fechadas → plugar nos três consumidores que já existem (gate DST, `_drex_context` e `ict-review-input-v3`) → medir antes de ligar qualquer gate.** Nada de novo processo, nada de nova dependência, nada de novo banco.

---

## 1. Método e limites desta análise

### 1.1. O que foi inspecionado

- **Runtime e contratos:** `README.md`, `docs/OFFICIAL_SOURCE_OF_TRUTH.md`, `docs/IA.md`, `config.py`, `.env` (apenas nomes de chave).
- **Fluxo ICT:** `services/ict/alert_worker.py`, `engine.py`, `po3.py`, `pairlist.py`, `backfill.py`, `ideas.py`, `idea_tracker.py`, `review_payload.py`, `ai_reviewer.py`, `calibration.py`, `protections.py`, `prompts/review_v1.py`, `prompts/review_v1b.py`, `prompts/review_v2.py`.
- **Camada de IA:** `services/ai/drex_adapter.py`, `drex_policy.py`, `drex_state.py`, `vyce_client.py`, `settings.py`.
- **Dados e persistência:** `services/operational_runtime.py`, `operational_bridge.py`, `storage/sqlite_store.py`, `data_storage.py`, `instrument_identity.py`.
- **Superfície:** `api/main.py` (2.259 linhas), `src/main.jsx`, `src/pages/AiCommand.jsx`, `src/pages/Context.jsx`, `shared-contracts/`.
- **Indicadores existentes:** `services/indicators/*`, `services/dema_supertrend_indicators.py`, `services/smc_concepts.py`.
- **Fonte externa:** 100% dos 8 arquivos do repositório AI Agent Lens (`README.md`, `docs/PACKET_SCHEMA.md`, `docs/SPECIFICATION.md`, `examples/sample_packet.json`, `examples/sample_signal.json`, `examples/webhook_receiver.py`, `agent/AGENT_PROMPT.md`, `ai-agent-lens.pine` — 583 linhas, 33.389 bytes), na branch `main`, sha `f1aa6ce1`, inspecionados integralmente sem truncamento em 2026-11-15.

### 1.2. O que foi verificado vs. o que **não** foi feito

- Nenhum código de aplicação foi alterado e **nenhuma escrita** em `data/ops.sqlite` foi feita; todas as leituras de banco foram por leitura de schema/código.
- Nenhum pacote real do AI Agent Lens foi capturado: não há conta TradingView nem webhook ativo nesta máquina. O schema foi lido da especificação e do exemplo do repositório, não de tráfego observado.
- O receptor (`examples/webhook_receiver.py`) foi lido, não executado.
- As contagens refletem **este** checkout (`C:\Users\aland\Metatrader Dash\MT5-Dash`) em 2026-11-15. `docs/OFFICIAL_SOURCE_OF_TRUTH.md` aponta `D:\Downloads\MetaTrader Dash` como árvore oficial; esse diretório não existe neste host (mesma observação do relatório do Kronos).
- Os achados do plano forense de 2026-11-14 foram **auditados contra o HEAD atual** para separar o que já foi corrigido em código do que permanece aberto.

### 1.4. Histórico de revisões de 2026-11-15 (1ª, 2ª e 3ª passadas)

Validação achado-a-achado contra o checkout e contra o repositório externo. A recomendação central (integração parcial) está mantida; as correções das duas primeiras levas (**[REV]**) e da terceira auditoria independente (**[REV-3]**) estão consolidadas abaixo:

1. **A2 corrigido [REV]:** o gate DST envia 8 campos medidos (não 5 pobres) — a conclusão ("pergunta regime/volatilidade em vez de medir") permanece.
2. **A3 reclassificado como histórico [REV-3]:** o bug de transporte HTTP 422 (`34/34` sinais em fail-open) já foi corrigido em `services/ai/drex_adapter.py:44-57` (commits `bae7132`/`bf6f4a2`). O comando PowerShell #3 da §1.3 também apontava para `alert_worker.py` quando `state = {` hoje reside em `drex_adapter.py:659` — comando atualizado.
3. **A4 e consistência `v2` → `v3` corrigidos [REV + REV-3]:** `ict-review-input-v2` (`review_payload.py:24`, já incluindo `po3` nas linhas `121-128`, restando só `stats.symbol_30d: None` estático) **e** `services/ict/prompts/review_v2.py` (`VERSION = "ict-review-v2"`, ligado em `ai_reviewer.py:108`) **já estão ativos em produção**. Logo, adicionar `context{}` no revisor exige **`ict-review-input-v3` + `review_v3.py`** para não contaminar a corrida sombra de 6 modelos sob o rótulo `ict-review-v2`.
4. **Terceiro consumidor omitido (`_drex_context`) + 2 bugs silenciosos encontrados [REV-3]:** `api/main.py:1808-1922` (`POST /api/ict/ai/drex-query` e `POST /api/ict/ai/drex-scan`) já constrói um contexto multi-timeframe artesanal com dois bugs reais hoje (A8): import quebrado `services.storage.data_storage` (`api/main.py:1867`) forçando `killzone = "none"` sempre, e janela de 96 barras M15 (24h) enviada como `change_pct_last10` (`api/main.py:1825, 1887`).
5. **B2 refinado [REV]:** os pesos somam **123**, máximo alcançável **90**, com dois caps (`min(score,54)` com notícia, `min(score,59)` sem displacement/FVG — `engine.py:966-970`).
6. **C3/D5 calibrados [REV + REV-3]:** proteções recarregam apenas ideias `live` resolvidas (`protections.py:83-85`); `market-close-info` tem cache de 5 min + short-circuit flat (`api/main.py:265-299`); e `/api/storage` executa **9** `COUNT(*)` (`sqlite_store.py:299-304`), não 11.
7. **D2 refinado [REV-3]:** o próprio `_auth_gate` atual (`api/main.py:93`) usa `!=` em vez de `hmac.compare_digest` — mesma falha apontada no receptor externo.
8. **E3 diagnosticado com precisão cirúrgica [REV-3]:** ao vivo (`alert_worker.py:364-386`) não há lookahead porque `forming = bars[-1]` é removido na origem (há no máximo defasagem de até 60 s pelo cache `GET_RATES`), e `backfill.py:54-56, 73-98` soma `timedelta(minutes=tf)` corretamente; **porém** `engine.analyze_symbol(..., causal=True)` e `engine.replay_symbol` (`engine.py:1207-1213, 1235-1240, 1299-1308`) comparam `bar["time"]` (horário de **abertura** MT5!) sem somar a duração da barra, vazando a vela H4 aberta para barras LTF intrabarra em replays via `engine.py`.
9. **Armadilha de validação numérica (`_validate_text_numbers`) mapeada [REV-3]:** `review_payload.py:209-230` rejeita qualquer decimal (`[.,]\d`) citado pelo LLM fora de `_numbers(payload)` (±`max(tick, |v|*1e-4)`), mas ignora inteiros. Indicadores de `context{}` (RSI, ADX, percentil ATR) devem usar inteiros ou casas fixas estritas para não disparar cascata de `InvalidReview` + retry nos 6 modelos.
10. **Diferença `wilder_atr` vs `engine._atr_series` + `smc_concepts.py` + `pairlist.py` documentada [REV-3]:** `smc_concepts.py:15` exige import canônico de estrutura/ATR, mas `wilder_atr` (`dema_supertrend_indicators.py:60-87`) retorna `None` no warmup (fiel ao `ta.atr` do Pine, ideal para `atr_percentile`), enquanto `engine._atr_series` (`engine.py:172-201`) preenche o warmup com médias parciais; além disso, `services/ict/pairlist.py` já traz o molde puro de métricas sobre barras com fail-open `None`.
11. **Fatos do Pine corrigidos e novos insights incorporados [REV-3]:** `ai-agent-lens.pine` tem 583 linhas / 33.389 bytes (~33,4 KB, não ~37 KB) e calcula `f_packet()` em toda barra (`line 369`), filtrando `barstate.islast` só no `alert()` (`line 370`). Novos insights de `SPECIFICATION.md` e `AGENT_PROMPT.md` adicionados na §5.4.

### 1.3. Como reproduzir as contagens (Windows PowerShell)

```powershell
# 1) shared-contracts tem só um arquivo, e ninguém no edgefinder-clone o lê
Get-ChildItem shared-contracts | Select-Object Name,Length
Select-String -Path edgefinder-clone\**\*.py -Pattern 'zones\.v1' -SimpleMatch

# 2) o export de zonas é reescrito inteiro a cada 300 s (alert_worker.py:937-960)
Select-String -Path services\ict\alert_worker.py -Pattern 'last_contract_export|export_zones_contract'

# 3) o gate do DST recebe 8 campos de microestrutura e a policy veta por regime/volatilidade
Select-String -Path services\ai\drex_adapter.py -Pattern 'state = \{' -Context 0,10
Select-String -Path services\ai\drex_policy.py -Pattern 'volatility_state|caotico'

# 4) bug silencioso no 3º consumidor (_drex_context): import quebrado força killzone = "none"
Select-String -Path api\main.py -Pattern 'services\.storage\.data_storage|change_pct_last10' -Context 1,3
```

---

## 2. O que o AI Agent Lens entrega (fatos verificados na fonte)

| Item | Fato |
|---|---|
| Licença | MIT |
| Linguagem | Pine Script v6, um arquivo (`ai-agent-lens.pine`, 583 linhas, 33.389 bytes / ~33,4 KB) |
| Contrato | `ai-agent-lens/v1`, declarado no campo `schema` do próprio pacote; política explícita de quebra para `v2` |
| Cadência | 1 pacote emitido por candle fechado por gráfico via `if barstate.islast` + `alert(packet, alert.freq_once_per_bar_close)` (obs.: `packet = f_packet()` na linha 369 roda em toda barra histórica; só o envio na linha 370 é filtrado) |
| Transporte | Webhook do TradingView (POST, corpo = JSON puro, sem headers configuráveis pelo script) |
| Autenticação | Nenhuma no indicador; apenas `?token=` na URL, validado pelo receptor com `!=` simples (`webhook_receiver.py:106`) |
| Tamanho | ~2,5 KB com 5 candles (`recent_candles`), ~200–300 B por candle extra |
| Receptor | `examples/webhook_receiver.py`, só stdlib, `ThreadingHTTPServer`, limite de corpo 64 KB, valida 401/400 e `schema == "ai-agent-lens/v1"` |
| Persistência do receptor | `packets/latest.json`, `packets/latest/<SYMBOL>_<TF>.json`, `packets/history.jsonl` (append sem file lock) |
| Score | 5 fatores × 20 pontos = 0–100, publicado no pacote com a decomposição por fator |
| Regime | `TREND_UP` / `TREND_DOWN` / `RANGE` / `HIGH_VOLATILITY`, por árvore de decisão de prioridade fixa (`HIGH_VOLATILITY` vence tudo) |
| Risco | Entrada no fechamento, stop = 1,5×ATR, T1 = 1,5R, T2 = 3R, status rastreado em barras fechadas |
| Não-repaint | `barstate.isconfirmed` em todo o bloco de sinal e de tracking; HTF via `[1]` + `lookahead_on`; pivôs 5/5 confirmados 5 barras depois |
| Prompt de agente | `agent/AGENT_PROMPT.md`: protocolo de checagem confluência × contradição, distinção impulso vs. exaustão (`range_atr > 2.5`), `null` vs `0` e anti-alucinação |
| Testes / CI | **Não existem** |

### 2.1. Inventário do pacote (por seção)

| Seção | Campos principais |
|---|---|
| Envelope | `schema`, `event` (`BAR_CLOSE`/`LONG_SETUP`/`SHORT_SETUP`/`TRADE_UPDATE`), `symbol`, `timeframe`, `time`, `state_code` |
| `candle` | `open/high/low/close`, `volume`, `direction`, `body_pct`, `upper_wick_pct`, `lower_wick_pct`, `range_atr`, `close_position_pct`, `gap_pct`, `closed_above_prev_high`, `closed_below_prev_low`, `pattern` |
| `recent_candles[]` | `bars_ago`, `o/h/l/c`, `v`, `dir`, `body_pct`, `range_atr`, `pattern` (N = 5, configurável 1–10) |
| `regime` | enum de 4 estados |
| `trend` | `ema_fast`/`ema_mid`/`ema_slow` (20/50/200), `stack`, `slow_slope`, `htf`, `htf_bias` |
| `momentum` | `rsi`, `macd_hist`, `macd_hist_rising` |
| `strength` | `adx`, `di_plus`, `di_minus` |
| `volatility` | `atr`, `atr_percentile` (percentrank de 100 barras) |
| `volume` | `relative` (volume / SMA20) |
| `structure` | `bias`, `event` (`BREAK_UP`/`BREAK_DOWN`/`NONE`), `last_swing_high`, `last_swing_low` |
| `levels` | `prev_day_high`, `prev_day_low`, `vwap` |
| `scores` | `long`, `short`, `threshold`, `long_factors`/`short_factors` (5 × 0–20) |
| `trade` | `side`, `status`, `entry`, `stop`, `target_1`, `target_2`, `bars_since_entry` |
| `last_setup` | `side`, `bars_ago` |

### 2.2. Score: 5 fatores × 20 pontos

Long (short é espelho exato):

| Fator | Regra |
|---|---|
| Trend (20) | +7 se `ema_fast > ema_mid`; +7 se `ema_mid > ema_slow`; +6 se `close > ema_fast` |
| Momentum (20) | +10 se `rsi > 50` (**+4 apenas se `rsi >= 75`** — penaliza sobrecompra); +5 se `macd_hist > 0`; +5 se `macd_hist > macd_hist[1]` |
| Strength (20) | +10 se `di_plus > di_minus`; +10 adicional se também `adx >= 20` |
| Volume (20) | 20 se candle de alta e `rel_vol >= 1.5`; 12 se `>= 1.0`; 6 se abaixo da média; 0 caso contrário |
| HTF (20) | 20 se `htf_bias == UP`; 10 se `FLAT`/`N/A`; 0 se `DOWN` |

**Disparo:** cruzamento do limiar (`score >= threshold` **e** `score[1] < threshold`), com veto por regime (`regime != TREND_DOWN` no long) e por volatilidade (`blockHighVol`). Se long e short disparam na mesma barra, nenhum é tomado. Confluence (quantos fatores têm ≥ 12) é **informativa, não entra no disparo**.

### 2.3. Regime, risco e não-repaint

- **Regime**, primeiro match vence: `atr_percentile >= 90` → `HIGH_VOLATILITY`; senão `close > ema_slow` **e** `ema_slow > ema_slow[5]` **e** `adx >= 20` → `TREND_UP`; espelho → `TREND_DOWN`; senão `RANGE`.
- **Risco:** entrada = fechamento do candle do sinal; `stop = close ∓ 1.5 × ATR`; `R = |entry − stop|`; `T1 = entry ± 1.5R`; `T2 = entry ± 3R`. **Stop é checado antes do alvo** (conservador quando a barra toca os dois).
- **Não-repaint:** `barstate.isconfirmed` no sinal e no tracking; envio em `barstate.islast` + `freq_once_per_bar_close`; HTF e diário com `[1]` + `lookahead_on`; pivôs `ta.pivothigh/pivotlow(5,5)` confirmados 5 barras depois; `htfValid` neutraliza HTF não superior.

### 2.4. O que o receptor faz e o que ele não faz

Faz: rota fixa `/webhook`, `GET /health`, valida token (`401`), exige `Content-Length` entre 1 e 64 KB (`400`), valida JSON e `schema` (`400`), injeta `_received_at`, grava em três visões (último global, último por símbolo/timeframe, `history.jsonl` append), sanitiza nome de arquivo e avisa em voz alta quando não há token.

**Não faz:** lock (apesar de `ThreadingHTTPServer`), deduplicação, retry, fila, banco, rate limiting, comparação de token em tempo constante, TLS próprio, rotação de log e validação de campos além de `schema`. **Nada disso deve ser copiado** — embora a ideia conceitual da visão `latest/<SYMBOL>_<TF>` em memória/`kv` seja valiosa para eliminar queries repetidas no Dash (ver §5.4).

---

## 3. Arquitetura atual relevante

O dashboard já tem quase toda a maquinaria que uma integração séria reutilizaria:

| Camada | Arquivo | O que já entrega para esta integração |
|---|---|---|
| Barras fechadas | `services/operational_runtime.py:468-523` | `copy_rates_from_pos(..., count+1)`; **a barra em formação é separada** (`forming = bars[-1]`, `closed = bars[:-1]`) e nunca entra na análise. Cache em memória por `(symbol, tf, count)` com TTL `min(60 s, tf/4)` e LRU de 600 entradas. Fila `bulk` com timeout de 6 s |
| Cadência | `services/ict/alert_worker.py:356-361, 376` | A análise de estrutura de cada `(symbol, tf)` só roda **no fechamento da barra** (`next_structure_run`), não a cada ciclo de 20 s |
| Detecção e fachada SMC | `services/ict/engine.py`, `services/smc_concepts.py`, `services/ict/po3.py`, `services/ict/pairlist.py` | Funções puras sobre barras fechadas: `atr`, `atr_series`, swings, FVG, displacement, `po3`, `liquidity_pools` (PDH/PDL/PWH/PWL + sessões + EQH/EQL), `dealing_range`, killzones, `volume_ratio`, `atr_ratio`, `range_stability` (com fachada canônica em `smc_concepts.py:15`) |
| Explicabilidade | `services/ict/engine.py:926-972` | `score_breakdown` por regra com `points`/`max`, `gates`, `confluences`, `features` congeladas na detecção |
| Risco | `services/ict/engine.py:898-916`, `services/ict/ideas.py:266-301` | Stop = borda da zona ± 0,5×ATR; `r` por nível de liquidez; alvo = primeiro nível ≥ 1,5R; `mfe_r`, `mae_r`, `r` realizado |
| Calibração | `services/ict/calibration.py:36-53` | Vetor de features de ordem fixa (`MODEL_VERSION = 2`), prior random-walk `-log(RR)`, walk-forward, Brier, `exp_r` |
| Validação de resposta | `services/ict/review_payload.py:158-293` | Contrato `ict-review-input-v2` + prompt `ict-review-v2` ativos em corrida de 6 braços (`ICT_AI_MODELS`); enums fechados, 1–3 razões citando caminhos válidos e **validação estrita de decimais** (`_validate_text_numbers`, tolerância `max(tick, \|v\|*1e-4)`, inteiros isentos) |
| Replay e medição | `services/ict/backfill.py`, `hyperopt.py`, `analysis.py` | Replay causal em `backfill.py` (`bar["time"] + tf_minutes`), `lookahead_report`, `walk_forward_report` — qualquer gate novo é mensurável antes de ligar |
| Contratos | `services/ict/alert_worker.py:91-109`, `services/instrument_identity.py:100-133` | Leitor que **recusa** `schema_version != 1`, com fallback interno quando o contrato falta |

**Ponto favorável:** o produtor do contexto não precisa de nada novo em infraestrutura. Ele cabe dentro do caminho já bar-gated, sobre barras que já estão em memória, sem um único `GET_RATES` adicional.

**Ponto desfavorável:** a biblioteca de indicadores legada **não é reutilizável** aqui. `services/indicators/divergence_indicator.py:30` importa `MetaTrader5` no topo do módulo, e o projeto proíbe isso no caminho ICT/API (`tests/test_ict_alert_worker.py:329-343`). Já `services/dema_supertrend_indicators.py:23-87` (`ema`, `dema`, `wilder_atr`) e `services/smc_concepts.py` são 100% puros; apenas RSI/MACD/ADX/anatomia de candle precisam nascer no novo módulo puro (ver §8).

---

## 4. Achados

Legenda de evidência: **[C]** confirmado com dado/código neste checkout · **[L]** leitura de código, efeito não medido · **[F]** histórico do plano forense de 2026-11-14 (já resolvido em código quando indicado).

### A. Contexto de mercado e regime

| # | Achado | Evidência |
|---|---|---|
| A1 **[C]** | **Não existe classificador de regime na camada ICT.** Existem apenas proxies: `atr_ratio` = ATR local / mediana da janela, `dealing_range.position` (premium/discount/equilibrium) e `range_stability` em `pairlist.py`. Nenhum enum de regime, nenhuma noção explícita de "range vs tendência vs alta volatilidade". | `services/ict/engine.py:1001, 861-863, 726-733`; `services/ict/pairlist.py:72-95` |
| A2 **[C][REV]** | **O gate de risco do DST mede microestrutura mas pergunta regime/volatilidade.** O estado enviado é `{symbol, timeframe, side, close, atr_ratio, dema_distance_atr, flips_last_50, minutes_to_high_impact_event}` — medido por `dst_risk_context()`; a bateria DST pergunta `regime` (`tendencia\|reversao\|caotico`) e `volatility_state` (0–3) (`drex_adapter.py:114-140`); a policy em código veta por `regime == "caotico"` e por `volatility_state > MAX`. O modelo responde sobre regime/volatilidade sem nenhum enum/percentil determinístico de regime no estado — e o gate é fail-open. | `services/ai/drex_adapter.py:637-685`; `services/dema_supertrend_indicators.py:353-395`; `services/ict/alert_worker.py:788`; `services/ai/drex_policy.py:150-163` |
| A3 **[F][REV-3 — transporte corrigido; lacuna de dado permanece]** | No plano forense de 14/11, 34 de 34 sinais DST haviam caído em fail-open por HTTP 422 (critérios malformados no SystemOne). **O transporte HTTP 422 já foi corrigido** em `drex_adapter.py:44-57` (commits `bae7132`/`bf6f4a2`); o que permanece aberto é exclusivamente a falta de regime/percentil medidos em A2. | `services/ai/drex_adapter.py:44-57`; `docs/superpowers/plans/2026-11-14-ict-dst-drex-forensic-improvements.md:46` |
| A4 **[C][REV-3 — `v2` já em produção; adição requer `v3`]** | **O payload `ict-review-input-v2` (`review_payload.py:24`) e o prompt `ict-review-v2` (`prompts/review_v2.py:20`, ligado em `ai_reviewer.py:108`) já estão em produção**, incluindo o bloco `po3` (`review_payload.py:121-128`). O único campo estaticamente `None` remanescente é `stats.symbol_30d` (`line 140`). Logo, injetar `context{}` exige versionamento para **`ict-review-input-v3` + `review_v3.py`** para não misturar amostras na corrida sombra de 6 modelos. | `services/ict/review_payload.py:24, 121-141`; `services/ict/prompts/review_v2.py:20`; `services/ict/ai_reviewer.py:108` |
| A5 **[C]** | **Não há bloco de sequência de candles.** O modelo vê as features ICT do setup (23 chaves raiz em `build_payload`), mas nunca *como* o candle fechou (posição do fechamento no range, pavios, engulfing/inside bar, gap, expansão > 2,5×ATR). Não há como o revisor julgar qualidade de gatilho/exaustão — só estrutura. | `services/ict/review_payload.py:88-141` |
| A6 **[C]** | **Momentum e força não existem no caminho canônico.** RSI/MACD/ADX/DI existem só em `services/smart_money_automation/*` (legado declarado fora de operação) e em `services/indicators/divergence_indicator.py`, que importa `MetaTrader5` e portanto não pode ser importado pelo worker ICT. | `docs/OFFICIAL_SOURCE_OF_TRUTH.md:18`; `services/indicators/divergence_indicator.py:30`; `tests/test_ict_alert_worker.py:329-343` |
| A7 **[C]** | **VWAP não existe** em nenhuma forma no caminho canônico. PDH/PDL/PWH/PWL e extremos de sessão existem e são usados como alvo. | `services/ict/engine.py:463-554`; grep por `vwap` em `services/` só encontra o legado |
| A8 **[C][REV-3 — novo]** | **O 3º consumidor de contexto (`_drex_context` na API) tem 2 bugs silenciosos hoje.** Chamado em `/api/ict/ai/drex-query` e em paralelo (6 threads) em `/api/ict/ai/drex-scan` (`api/main.py:1808-1922`), ele: (1) faz `from services.storage.data_storage import DataStorage` (`api/main.py:1867`), caminho inexistente (o arquivo real é `services/data_storage.py`), disparando `ModuleNotFoundError` engolido por `except Exception:` e forçando `killzone = "none"` em 100% das consultas/scans Drex; e (2) calcula retorno de 96 barras M15 (24h, `line 1825`) mas o injeta em `query_asset` sob a chave `change_pct_last10` (`line 1887`, ~2,5h). | `api/main.py:1808-1922`; `services/storage/` (sem `data_storage.py`); `services/ai/drex_adapter.py:435` |

### B. Contratos e explicabilidade

| # | Achado | Evidência |
|---|---|---|
| B1 **[C]** | **A ideia de decompor o score já está implementada** — e é mais rica que a do AI Agent Lens (regras nomeadas com `points`/`max`, `gates`, `confluences`). O que falta não é o mecanismo; é o **conteúdo de mercado** (tendência, momentum, força, volume, volatilidade) ao lado do conteúdo ICT. | `services/ict/engine.py:926-972` |
| B2 **[C][REV]** | **A escala do score é inconsistente e o limiar publicado é um botão morto.** Os pesos somam **123** (25+20+15+10+20+15+8+10), mas o máximo alcançável é **90** (25 viés + 20 sweep HTF + 20 displacement/FVG + 15 OTE + 10 contexto), logo `min(100, base)` (`engine.py:965`) nunca morde; e há **dois caps**: `min(score,54)` se suprimido por notícia, `min(score,59)` sem displacement/FVG (`engine.py:966-970`). `ICT_MIN_SETUP_SCORE = 70` **não é usado em nenhum gate** — só no status publicado; os limiares reais são `ICT_IDEA_MIN_SCORE = 55` e `ICT_NOTIFY_MIN_SCORE = 70`. | `services/ict/engine.py:64-73, 965-975`; `config.py:80, 176-177`; `services/ict/alert_worker.py:974` |
| B3 **[C]** | **A camada de contratos inter-projetos tem produtor e consumidores prontos, mas o job não rodou.** O produtor existe — `edgefinder-clone/jobs/export_contracts.py` escreve `instrument_aliases.v1.json`, `universe.v1.json` e `context.v1.json` em `SHARED_CONTRACTS_DIR` — e os consumidores existem — `GET /api/context` (`api/main.py:2143-2149`), `instrument_identity.py:100-133`, `ContractReader` (`services/ict/alert_worker.py:91-109`). Mas `shared-contracts/` contém **apenas** `zones.v1.json`: nenhum dos três foi gerado. Consequência: `GET /api/context` responde `{"status":"unavailable"}` e a página Contexto fica vazia; o universo e os aliases caem nos fallbacks internos. O `README.md:10` descreve os cinco contratos como se existissem. | `edgefinder-clone/jobs/export_contracts.py:5-8, 211-218`; `shared-contracts/` (1 arquivo); `api/main.py:2143-2149`; `README.md:10` |
| B4 **[C]** | **O único contrato que existe vai na direção oposta e não tem leitor.** `zones.v1.json` (867.532 bytes, `count = 1372`) é produzido pelo **Dash** e reescrito por inteiro a cada 300 s; **nenhum arquivo em `edgefinder-clone/` o consome** (as 3 ocorrências de "zones" lá são docstrings sobre zonas de sentimento, não o contrato). São ~288 reescritas/dia ≈ **250 MB/dia de I/O** para um arquivo sem leitor. | `services/ict/alert_worker.py:937-960`; `Get-ChildItem shared-contracts`; grep por `zones` em `edgefinder-clone/` = 3 falsos positivos |
| B5 **[C]** | O contrato de aliases degrada bem: sem `instrument_aliases.v1.json`, cai para a tabela interna e segue funcionando. É o comportamento correto a preservar em qualquer contrato novo. | `services/instrument_identity.py:100-133` |

### C. Risco e ciclo de vida

| # | Achado | Evidência |
|---|---|---|
| C1 **[C]** | **O projeto já é mais completo que o AI Agent Lens em risco.** Stop por ATR com buffer, `r` por nível de liquidez, alvo no primeiro nível ≥ 1,5R, `mfe_r`/`mae_r`/`r` realizado, trade-sombra em `limit` e E[R] calibrado. O AI Agent Lens usa alvos fixos 1,5R/3R e ignora custos. | `services/ict/engine.py:898-916`; `services/ict/ideas.py:266-301, 405-409` |
| C2 **[C]** | **O rastreamento de trade do AI Agent Lens tem um viés que o projeto não deve copiar:** assume preenchimento no fechamento do candle do sinal e ignora taxas, slippage e parciais. O projeto já registra a divergência backtest × ao vivo como achado próprio (B7 do plano forense). | `docs/SPECIFICATION.md` (repositório externo); plano forense B7 |
| C3 **[L][REV]** | A camada de proteções recarrega ideias **live resolvidas** a cada `refresh()` (`ideas_for_training(sources=("live",))` filtrado por `resolved_at`, `protections.py:83-85`) — potencialmente pesado a cada ciclo, mas não são "todas" (exclui replay e abertas). Qualquer bloco de contexto adicionado ao ciclo não deve repetir esse padrão (calcular sob demanda, congelar em `features`). | `services/ict/protections.py:74-92`; `services/storage/sqlite_store.py:605` |

### D. Ingestão e superfície

| # | Achado | Evidência |
|---|---|---|
| D1 **[C]** | **Não existe endpoint de ingestão externa, nem SSE, nem WebSocket.** Toda atualização é polling. O `POST /api/commands` é comando para o worker MT5 (exige `confirm=true`), não ingestão de mercado. | grep por `webhook` no repo = 0; grep por `EventSource\|WebSocket\|text/event-stream` em `api/` e `src/` = 0 |
| D2 **[C][REV-3]** | **A autenticação existe, está desligada e usa comparação não constante.** O middleware `_auth_gate` só age se `OPERATIONAL_REQUIRE_AUTH` **e** `OPERATIONAL_API_TOKEN` estiverem definidos, **apenas** em POST/PUT/DELETE/PATCH sob `/api/` (GETs nunca são autenticados), e compara o token com `presented != OPERATIONAL_API_TOKEN` (`api/main.py:93`) em vez de `hmac.compare_digest` — mesma vulnerabilidade de timing apontada no `webhook_receiver.py` externo. O `.env` deste checkout não define token. | `api/main.py:87-96`; `config.py:55-56`; chaves do `.env` |
| D3 **[C]** | **Não existe rate limiting em nenhum endpoint.** Só orçamentos de IA (`15.000/dia`, `1.000/h` em `config.py:202-203`) e teto de alertas de preço por símbolo. | `config.py:119, 202-203` |
| D4 **[C]** | **Não existe CORS.** O dev depende do proxy do Vite. | grep por `CORSMiddleware` = 0; `vite.config.js:10-21` |
| D5 **[C][REV + REV-3]** | **Polling pesado em endpoints caros — contagens exatas.** `/api/ict/ai/command` varre até 4.000 reviews a cada 10 s (`api/main.py:1462`, `AiCommand.jsx:117`); `/api/history` puxa 500 snapshots a cada 5 s (`main.jsx:104, 111`); `/api/storage` executa **9** `COUNT(*)` (`sqlite_store.py:301-302` — `snapshots, trades, zones, ict_bars, setups, alerts, commands_audit, ict_ideas, ict_ai_reviews`, não 11; `ict_health`, `kv` e `drex_decisions` ficam de fora) a cada 60 s (`Context.jsx:11-13`). Já `/api/positions/market-close-info` tem cache de 5 min + short-circuit com conta flat (`api/main.py:265-299`). | `api/main.py:265-299, 1462, 2193-2241`; `services/storage/sqlite_store.py:299-304`; `src/pages/AiCommand.jsx:117`; `src/main.jsx:96, 104, 111`; `src/pages/Context.jsx:11-13` |

### E. Disciplina de candle fechado

| # | Achado | Evidência |
|---|---|---|
| E1 **[C]** | **O projeto é mais forte que o AI Agent Lens na captura ao vivo.** A separação entre barra fechada e em formação acontece na **origem** (`closed = bars[:-1]`, `forming` em campo separado), não por disciplina de script. O engine nunca recebe tick nem `bar[0]`; o gráfico expõe `forming` apenas para desenho. | `services/operational_runtime.py:514-517`; `api/main.py:2057-2060, 2087` |
| E2 **[C]** | O cache de barras é gravado só com barras fechadas, e o lifecycle de ideias usa M5 fechado do cache. Não há caminho de repaint intrabarra ao vivo na camada ICT. | `services/ict/alert_worker.py:365-370, 520`; `services/ict/idea_tracker.py:152-154` |
| E3 **[C][REV-3 — bug real de abertura vs. fechamento em `engine.py` causal]** | Existem **três caminhos distintos** e o diagnóstico anterior misturava-os: (1) **Ao vivo** (`alert_worker.py:364-386`): sem lookahead, pois `forming` é descartado na origem; há apenas possível atraso de até 60 s pelo TTL do cache `GET_RATES` quando M15 e H4 viram juntos. (2) **Replay de calibração** (`backfill.py:54-56, 73-98`): **correto**, pois converte `bar["time"]` (abertura MT5) em fechamento real via `_close(bar, tf_minutes)`. (3) **`engine.analyze_symbol(..., causal=True)` e `engine.replay_symbol`** (`engine.py:1207-1213, 1235-1240, 1299-1308`): **têm bug real de lookahead** — comparam `_t(htf_bar) <= _t(ltf_bar)` usando `bar["time"]` (horário de **abertura**!), fazendo uma barra M15 das `01:00` enxergar a barra H4 aberta às `00:00` que só fechará às `04:00`. Corrigir `engine.py` para somar `TF_MINUTES` (igual a `backfill.py`) é pré-requisito obrigatório antes de usar `engine.replay_symbol` para medir H2. | `services/ict/engine.py:1156-1166, 1207-1213, 1235-1240, 1299-1308`; `services/ict/backfill.py:54-56, 73-98`; `services/operational_runtime.py:486-517` |

---

## 5. Onde a integração gera ganho real

| # | Elemento importado | Ganho | Custo | Veredito |
|---|---|---|---|---|
| **H1** | **Modelo de conteúdo do pacote** → produtor determinístico `market-context.v1` (regime + tendência + momentum + força + volatilidade + volume + estrutura + níveis + anatomia do candle) | **Alto.** Fecha A1–A6 e A8 de uma vez: dá ao gate DST, ao `_drex_context` (`drex-query`/`drex-scan`) e ao revisor sombra o mesmo contexto medido. Zero `GET_RATES` adicional | Médio (um módulo puro + testes) | **Fazer** |
| **H2** | **Regime como gate** (setup ICT e sinal DST, com precedência fixa `HIGH_VOLATILITY` > `TREND_UP`/`TREND_DOWN` > `RANGE`) | **Médio-alto.** Evita operar em `HIGH_VOLATILITY`/`caotico`. Mensurável antes de ligar com `backfill.py` (e após corrigir E3 em `engine.py`) | Baixo, depois de H1 | **Fazer, medido** |
| **H3 [REV-3]** | **Bloco de contexto + sequência de candles no payload do revisor (`ict-review-input-v3` + `review_v3.py`)** | **Alto.** Como `ict-review-input-v2` e `review_v2.py` já estão ativos na corrida de 6 braços, a entrada de `context{}` nasce em **v3** (preservando comparabilidade de v2), com inteiros/casas fixas compatíveis com `_validate_text_numbers` | Baixo | **Fazer (como v3)** |
| **H4** | **Envelope único de evento de saída** (`schema` + `event` + `symbol` + `timeframe` + `time` + payload) para todos os alertas | **Médio.** Um só formato para UI, JSONL e qualquer consumidor externo; hoje o export é só de zonas e o JSONL de alertas é um formato à parte | Baixo | **Fazer** |
| **H5 [REV]** | **`state_code` compacto como visão derivada** (`CTX\|XAUUSD\|H1\|TREND_UP\|RSI58\|ADX24\|A1.4\|P78`) no log e no cabeçalho da UI — **calculado a partir de `market_context()` a cada emissão, nunca persistido em campo próprio** (sem migração de store, sem novo índice) | **Baixo-médio.** Triagem de log e leitura de estado em uma linha | Muito baixo | **Fazer** |
| **H6** | **Padrão do receptor** → endpoint de ingestão autenticado | **Condicional.** Só tem valor se o operador realmente usar TradingView como segunda fonte. Não há esse uso hoje | Médio + superfície nova | **Só com uso real** |
| **H7 [REV + REV-3]** | **Endurecimento do prompt (`AGENT_PROMPT.md` → `review_v3.py`)** — além da linha anti-injeção sobre `context{}`, incorporar três regras reais do `AGENT_PROMPT.md` do Lens: (1) distinção **impulso vs. exaustão** (`range_atr > 2.5` + pavio extremo / `close_position_pct`), (2) checagem explícita **confluência × contradição** (ex.: ICT bullish vs `macd_hist_rising == false`) e (3) semântica explícita de `null` ("não medido/warmup", nunca `0`) | **Médio.** Melhora o julgamento de timing de entrada/confirmação dos LLMs sem afrouxar a validação | Muito baixo | **Fazer** |
| **H8** | **VWAP** | **Baixo.** Nível útil, mas exige decidir semântica de volume (tick vs real) por corretora. Sem essa decisão, é ruído | Médio | **Não agora** |
| **H9** | **Score de 5 fatores do AI Agent Lens** | **Negativo.** Soma linear sem calibração, sem normalização por regime, com penalização de RSI que reduz momentum justamente em tendência forte. O projeto já tem modelo calibrado com walk-forward | — | **Não** |
| **H10** | **Indicador Pine + dependência do TradingView** | **Negativo.** Plano pago, 2FA, um alerta por gráfico, alertas que expiram em 2 meses, sem testes | — | **Não** |
| **H11** | **Receptor `webhook_receiver.py` como está** | **Negativo.** Sem lock, sem dedupe, sem rate limit, token em query string, sem validação de campos | — | **Não** |
| **H12** | **Persistência em firehose** (`latest.json` + `history.jsonl` por candle) | **Negativo.** ~10.000 pacotes/dia (80 símbolos × M15/H1/H4) a ~2,5 KB ≈ **25 MB/dia**, ~2,2 GB na retenção de 90 dias, para dados 100% deriváveis de `ict_bars` e já congelados em `ict_ideas.features` na detecção | — | **Não** |

### 5.1. Nota de performance: o que a integração **não** resolve

Duas ineficiências reais do projeto aparecem na comparação e valem correção própria, independente do AI Agent Lens:

1. **B4 — o dump de zonas.** 867 KB reescritos a cada 300 s (~250 MB/dia) sem leitor. Correção de menor complexidade: parar de exportar, ou exportar só quando o conjunto de zonas mudar, ou servir sob demanda. É o antipadrão exato que o pacote do AI Agent Lens evita (delta por evento, não dump periódico).
2. **D5 — os pollers caros.** `/api/ict/ai/command` (4.000 reviews a cada 10 s) e `/api/storage` (9 `COUNT(*)` a cada 60 s) recalculam agregações que mudam no ritmo do candle fechado. O princípio do pacote — *publicar uma vez no fechamento, ler barato* — aplica-se diretamente: materializar a agregação no `kv` quando o worker publica status e servir a leitura do valor materializado.

Ambas são mudanças pequenas e de efeito medível, e nenhuma delas depende de importar código externo.


### 5.2. Insights consolidados da segunda passada [REV]

1. **Reuso direto, sem reinventar indicador.** O produtor `market_context.py` deve importar — não duplicar — `ema`/`dema`/`wilder_atr` de `services/dema_supertrend_indicators.py:23-87` e o padrão `volume_ratio` (média de 20 barras vs barra avaliada, `engine.py:975-981`), respeitando `services/smc_concepts.py:15` para estrutura/pivôs.
2. **Confluence do Lens é informativa — manter assim.** No Lens, confluence (quantos fatores têm ≥ 12) não entra no disparo; no Dash, `confluences` já é lista de strings explicativas (`engine.py:930-963`), não gate. O bloco `context{}` entra em `features`/explicação, não como peso novo no score — evita reabrir a escala inconsistente de B2.
3. **`htf == tf` precisa de regra explícita.** Quando o timeframe do setup é o próprio HTF (`self.htf`), `bias_source` cai no fallback "do próprio timeframe" (`engine.py:930`). O contrato `market-context/v1` deve declarar `trend.htf_bias = null + htf_note = "htf==tf"` nesse caso, em vez de ecoar o viés local como se fosse confirmação externa.
4. **At-most-once já tem padrão no repo.** O Lens não deduplica; o Dash já faz para `SWEEP_DETECTED`/`MSS_CONFIRMED` via `DEDUP_KINDS + store.last_alert_at(key)` e `append_alert(cooldown_seconds=0)` (`alert_worker.py:895-918`). Qualquer ingestão futura (H6) ou reemissão de `state_code` deve reusar essa chave (`symbol|tf|idea_id|kind|state`), não inventar dedupe novo.
5. **Materializar `/api/ict/ai/command`, não varrer 4.000 linhas a cada 10 s.** O endpoint agrega `latest_ai_reviews(limit=4000, since=7d)` por chamada (`api/main.py:1452-1462`, poll em `AiCommand.jsx:117`). O worker deve materializar a agregação no `kv` ao publicar status e o GET servir o valor materializado.
6. **Divergência README vs config.** `README.md:80` documenta `ICT_MIN_SETUP_SCORE` como se filtrasse, mas nenhum gate o usa (limiares reais: `ICT_IDEA_MIN_SCORE = 55`, `ICT_NOTIFY_MIN_SCORE = 70`, `config.py:80, 176-177`).

### 5.3. O que continua fora, com fundamento adicional [REV]

- **Webhook do Lens como está (H11):** além de sem lock/dedupe/rate-limit, valida só `schema` — sem validação de campos. O padrão mínimo do Dash (token em header + `hmac.compare_digest` + limite de corpo + dedupe por hash + validação de schema, Fase 4.1) é mais rígido; copiar o original seria regressão.
- **Firehose (H12):** ~10.000 pacotes/dia a ~2,5 KB ≈ 25 MB/dia para dado 100% derivável de `ict_bars` e já congelado em `ict_ideas.features`. O `state_code` (H5) resolve a necessidade de triagem sem persistir o pacote.

### 5.4. Novos insights extraídos do repositório GitHub e do código do MT5-Dash [REV-3]

A leitura linha a linha dos 8 arquivos de `roan-maverick/tradingview-indicator-for-ai-agents` confrontada com o código real do `MT5-Dash` revelou **9 insights técnicos adicionais** de alto impacto prático:

1. **Anatomia do candle de confirmação M5 + exaustão (`range_atr > 2.5`) — o elo perdido do `idea_tracker.py`:**
   No `ai-agent-lens` (`ai-agent-lens.pine:191-238`, `agent/AGENT_PROMPT.md`), `body_pct`, `upper_wick_pct`, `lower_wick_pct`, `close_position_pct`, `closed_above_prev_high`/`closed_below_prev_low`, `pattern` (`BULL_ENGULF`, `PIN_BULL`, `INSIDE`, `DOJI`) e o alerta de exaustão (`range_atr > 2.5`) distinguem rompimento saudável de clímax/armadilha. No `MT5-Dash`, o `idea_tracker.py` transiciona ideias de `na_zona` para `confirmada` em M5 sem registrar essa anatomia, e o revisor IA avalia a ideia apenas pela geometria do setup original. Incluir a anatomia das últimas 5 barras LTF (e do M5 quando em `na_zona`/`confirmada`) dá visibilidade real de execução.
2. **Mapeamento determinístico direto para a policy do Drex (opcionalmente eliminando a chamada HTTP de 15 s no DST):**
   `ai-agent-lens.pine:243-253` usa árvore de precedência estrita: `atr_percentile >= 90` → `HIGH_VOLATILITY`; senão `close > ema200 and ema200 > ema200[5] and adx >= 20` → `TREND_UP` (espelho `TREND_DOWN`); senão `RANGE`. Em `services/ai/drex_policy.py:150-163`, `evaluate_risk_gate` já opera sobre `regime == "caotico"` e `volatility_state > 2`. Com `market_context.py`, pode-se mapear deterministicamente `atr_percentile` em `volatility_state` (`<50 → 0`, `50–75 → 1`, `75–90 → 2`, `>=90 → 3`) e `HIGH_VOLATILITY + flips_last_50 alto` em `caotico` — não apenas alimentando o Drex com fatos reais, mas permitindo um **pré-filtro determinístico de custo zero e latência zero** antes de gastar chamada HTTP no `/systemone`.
3. **Visão materializada `latest_context` no `kv` (inspirada em `packets/latest/<SYMBOL>_<TF>.json` sem firehose):**
   Embora `history.jsonl` do Lens seja um antipadrão (H12), a ideia de manter **apenas o último pacote por `(symbol, tf)`** (`webhook_receiver.py:141-145`) traduzida para uma única chave `ict_market_context_latest` (ou por símbolo) na tabela `kv` do SQLite — atualizada no fechamento de barra pelo `alert_worker` — elimina de uma tacada as `3 × N` queries de barras e zonas que `_drex_context()` (`api/main.py:1825-1863`) executa em 6 threads durante `/api/ict/ai/drex-scan`, além de alimentar `GET /api/ict/context/{symbol}` em O(1).
4. **Compatibilidade obrigatória com `_validate_text_numbers` (`review_payload.py:209-230`):**
   Descoberta crítica no código do Dash: `_validate_text_numbers` ignora tokens inteiros (`58`, `24`, `78`), mas **rejeita qualquer número com ponto ou vírgula decimal** (`58,4`, `1,42`) no texto do LLM que não bata com um float de `_numbers(payload)` dentro de `max(tick, |v|*1e-4)`. Se `market_context` publicar `rsi: 58.3719` e o modelo escrever `"RSI em 58,4"`, a resposta cai em `InvalidReview` e consome retry nos 6 modelos da corrida! **Regra de ouro para o contrato:** publicar percentuais/osciladores (`rsi`, `adx`, `di_plus`, `di_minus`, `atr_percentile`, `body_pct`, `close_position_pct`) como **`int` arredondado** (isentos de falso positivo no validador) e razões como `range_atr` / `volume.relative` já arredondadas a `round(x, 2)`.
5. **Nuance `wilder_atr` vs `engine._atr_series` e contrato `services/smc_concepts.py`:**
   `smc_concepts.py:15` determina que novo código não reimplemente swing/ATR/BOS localmente. Contudo, a inspeção comparada mostrou que `engine._atr_series` (`engine.py:172-196`) preenche as primeiras `seed` barras com médias simples parciais (`out[0] = out[1]`), distorcendo a cauda esquerda de um `percentrank` de 100 barras; já `wilder_atr` (`dema_supertrend_indicators.py:60-87`) retorna `None` até `length` amostras (idêntico ao `ta.atr` do Pine). Portanto, `atr_percentile` deve filtrar os `None` de `wilder_atr`, enquanto pivôs/BOS vêm de `smc_concepts`.
6. **Reuso de `services/ict/pairlist.py` para estabilidade de range e fail-open `None`:**
   `pairlist.py:31-95` já implementa funções puras sobre barras fechadas (`avg_volume`, `atr_pct`, `spread_pct`, `range_stability`) retornando `None` quando faltam barras (tratado como fail-open). `market_context.py` deve seguir exatamente essa convenção em janelas curtas (< 200 barras para `ema_slow`, retornando `ema_slow: null` e `regime: "RANGE"` ou `"UNKNOWN"` explícito em vez de inventar EMA não convergida — lição direta do bug forense DEMA(200)).
7. **Memória temporal (`bars_since_last_sweep` / `bars_since_last_mss`):**
   Inspirado em `last_setup: {side, bars_ago}` e `bars_since_entry` do pacote do Lens (`SPECIFICATION.md`), expor há quantas barras ocorreu o último sweep/MSS naquele `(symbol, tf)` substitui a contagem cega `sweeps_12h`/`mss_12h` hoje feita via scan da tabela `alerts` em `_drex_context` (`api/main.py:1857-1860`).
8. **Protocolo estruturado de Confluência × Contradição (`agent/AGENT_PROMPT.md`):**
   O prompt do agente no repositório externo obriga o modelo a confrontar estrutura com momentum (ex.: setup de compra em zona OTE, mas `macd_hist_rising == false` e candle fechando no terço inferior `close_position_pct < 33`). Trazer essa instrução para `review_v3.py` ataca diretamente o viés de confirmação dos LLMs na corrida sombra.
9. **Higiene de segurança transversal (`hmac.compare_digest`):**
   Ao auditar o `webhook_receiver.py:106` do Lens por usar `!=` na comparação de token, constatou-se que o próprio `api/main.py:93` do `MT5-Dash` faz `if presented != OPERATIONAL_API_TOKEN:`. A Fase 0/4 deve trocar `!=` por `hmac.compare_digest` no `_auth_gate` existente imediatamente.

---

## 6. Não-metas (o que explicitamente não fazer)

- **Não** portar o indicador Pine nem criar dependência operacional do TradingView.
- **Não** substituir o score ICT pelo score de 5 fatores, nem somá-lo ao score atual.
- **Não** adicionar `history.jsonl`/`latest.json`: o projeto tem SQLite com WAL, índices e retenção; um segundo store de arquivos seria duplicação.
- **Não** persistir o pacote a cada candle fechado (H12).
- **Não** criar um novo processo, um novo banco, um novo worker ou uma nova fila. Tudo em §5 cabe no worker ICT existente.
- **Não** copiar o receptor: se H6 avançar, ele nasce com token em header, comparação em tempo constante, limite de corpo, dedupe por hash, rate limit e validação de schema — nada disso existe no original.
- **Não** adicionar features ao modelo de calibração antes de a amostra suportar. O próprio plano forense registra que nenhum braço discrimina de forma demonstrável (C4) e que o score não discrimina nesta amostra (C7). Contexto primeiro serve para **gate, explicação e robustez**; entrar no modelo é decisão posterior e medida.

---

## 7. Plano recomendado

### Fase 0 — Correções de contrato (sem novo módulo)

| # | Ação | Arquivo |
|---|---|---|
| 0.1 | Parar de reescrever `zones.v1.json` a cada 300 s (remover, ou exportar só em mudança, ou servir sob demanda) | `services/ict/alert_worker.py:937-960` |
| 0.2 | Corrigir a escala do score: publicar o máximo alcançável no `score_breakdown`, ou fazer os pesos somarem 100; e usar `ICT_MIN_SETUP_SCORE` em um gate **ou** removê-lo da configuração e da documentação | `services/ict/engine.py:64-73, 965-975`; `config.py:80`; `README.md:80` |
| 0.3 [REV-3] | Corrigir os 3 defeitos imediatos nos consumidores e auth existentes: (a) remover `from services.storage.data_storage import DataStorage` quebrado em `_drex_context` (`api/main.py:1867`) e alinhar `change_pct_last10` (10 barras vs 96); (b) trocar `!=` por `hmac.compare_digest` em `_auth_gate` (`api/main.py:93`); (c) somar `TF_MINUTES` ao `bar["time"]` em `engine.analyze_symbol(..., causal=True)` e `engine.replay_symbol` (`engine.py:1207-1213, 1235-1240, 1299-1308`) | `api/main.py:93, 1825, 1867, 1887`; `services/ict/engine.py:1207-1308` |
| 0.4 | Fazer o job de export rodar (`edgefinder-clone/jobs/export_contracts.py`) **ou** declarar explicitamente que os contratos estão ausentes; alinhar o `README.md` ao que existe de fato | `edgefinder-clone/jobs/export_contracts.py`; `README.md:10`; `docs/OFFICIAL_SOURCE_OF_TRUTH.md` |

### Fase 1 — Produtor de contexto (`market-context.v1`)

| # | Ação |
|---|---|
| 1.1 [REV + REV-3] | Criar `services/context/market_context.py`: funções **puras** sobre barras fechadas, sem `MetaTrader5`, sem pandas, sem I/O. **Reusar** `ema`/`dema`/`wilder_atr` (`dema_supertrend_indicators.py:23-87`, preservando `None` no warmup para não distorcer `atr_percentile`), primitivas de `services/smc_concepts.py` e o padrão `volume_ratio` (`engine.py:975-981`) + fail-open `None` de `pairlist.py`; declarar `htf_bias=null` quando `htf==tf`; emitir osciladores/percentuais como `int` arredondado (compatível com `_validate_text_numbers`) |
| 1.2 | Criar `tests/test_market_context.py` cobrindo: regime nos 4 estados (com `HIGH_VOLATILITY` vencendo prioridade), cada bloco (tendência, momentum, força, volatilidade, volume), anatomia de candle (posição do fechamento, pavios, padrões, exaustão `range_atr > 2.5`), warmup < 200 barras (`ema_slow=null`), e **determinismo** |
| 1.3 | Publicar fixture de exemplo `shared-contracts/market_context.v1.json` e leitor que recusa `schema_version != 1`, no molde de `instrument_identity.py:100-133` |
| 1.4 | Injetar o bloco no `features` do setup na detecção **e** materializar a visão mais recente por `(symbol, tf)` em `kv` no fechamento da barra (sem firehose `jsonl`, sem nova tabela) |
| 1.5 | Endpoint read-only `GET /api/ict/context/{symbol}` servindo em O(1) a visão materializada |

### Fase 2 — Consumidores (os três existentes)

| # | Ação |
|---|---|
| 2.1 [REV-3] | **Gate DST (`drex_adapter.dst_risk_gate`):** enviar `regime`, `volatility_state` e `atr_percentile` **medidos** por `market_context()` (e opcionalmente curto-circuitar `HIGH_VOLATILITY` extremo via `drex_policy.evaluate_risk_gate` sem gastar RTT HTTP de 15 s) |
| 2.2 [REV-3] | **Consultas/Scan Drex (`_drex_context` em `api/main.py:1808`):** ler a visão materializada de `market_context` em vez de varrer barras/zonas/alertas em 6 threads por scan |
| 2.3 [REV-3] | **Revisor sombra (`ict-review-input-v3` + `prompts/review_v3.py`):** criar `v3` (preservando `ict-review-input-v2` / `review_v2.py` intactos no histórico da corrida de modelos) com `context{regime, trend, momentum, strength, volatility, volume, candle, candles[]}`, protocolo confluência × contradição, distinção impulso vs. exaustão e linha anti-injeção |
| 2.4 | Cabeçalho da UI e logs com o `state_code` compacto derivado sob demanda |

### Fase 3 — Gates medidos (só ligar com ganho demonstrado)

| # | Ação |
|---|---|
| 3.1 | Usar `backfill.py` + `analysis.py` (replay causal + walk-forward + lookahead, já com E3 corrigido em `engine.py`) para medir o efeito de vetar setups em `HIGH_VOLATILITY` |
| 3.2 | Só então expor `ICT_REGIME_BLOCK` com default desligado e fail-open |
| 3.3 [REV-3] | Medir o delta de tokens e a taxa de `InvalidReview` por braço antes de promover `ict-review-input-v3` + `review_v3.py` na corrida de 6 modelos |

### Fase 4 — Ingestão (condicional)

| # | Ação |
|---|---|
| 4.1 | Só se houver uso real de TradingView: `POST /api/ingest/packet`, bind em `127.0.0.1`, token em header, `hmac.compare_digest`, limite de corpo, dedupe por `input_hash`, rate limit e validação de schema |
| 4.2 | Antes disso, ligar o gate de autenticação que já existe (`OPERATIONAL_REQUIRE_AUTH` + `OPERATIONAL_API_TOKEN`) já com `hmac.compare_digest` e estendê-lo a GETs sensíveis |

---

## 8. Design mínimo, se aprovado

Um módulo puro, um contrato versionado, **três consumidores já existentes** (gate DST, `_drex_context` e revisor `v3`).

```python
# services/context/market_context.py  (puro: sem MetaTrader5, sem pandas, sem I/O)
SCHEMA = "market-context/v1"

def candle_anatomy(bar: dict, prev: dict | None, atr: float | None) -> dict: ...
def ema_stack(closes: list[float], fast=20, mid=50, slow=200) -> dict: ...
def rsi(closes: list[float], period=14) -> int | None: ...
def macd_hist(closes: list[float]) -> tuple[float | None, bool | None]: ...
def adx_di(bars: list[dict], period=14) -> tuple[int | None, int | None, int | None]: ...
def atr_percentile(bars: list[dict], period=14, lookback=100) -> int | None: ...
def classify_regime(close, ema_slow, ema_slow_prev5, adx, atr_pct) -> str: ...
def market_context(symbol, timeframe, bars, *, htf=None, htf_bias=None, atr=None) -> dict: ...
```

Esboço do contrato (compacto e com percentuais/osciladores inteiros para compatibilidade nativa com `_validate_text_numbers`):

```json
{
  "schema": "market-context/v1",
  "symbol": "XAUUSD", "timeframe": "H1", "time": "2026-11-15T02:00:00Z",
  "state_code": "CTX|XAUUSD|H1|TREND_UP|RSI58|ADX24|A1.4|P78",
  "candle": {"o": 0, "h": 0, "l": 0, "c": 0, "dir": "bull", "body_pct": 62,
             "upper_wick_pct": 18, "lower_wick_pct": 20, "close_position_pct": 82,
             "range_atr": 1.4, "exhaustion_risk": false, "gap_pct": null, "pattern": "NONE"},
  "candles": [{"bars_ago": 0, "o": 0, "h": 0, "l": 0, "c": 0, "dir": "bull",
               "body_pct": 62, "range_atr": 1.4, "pattern": "NONE"}],
  "regime": "TREND_UP",
  "trend": {"ema_fast": null, "ema_mid": null, "ema_slow": null,
            "stack": "BULLISH", "slow_slope": "RISING", "htf_bias": "UP", "htf_note": null},
  "momentum": {"rsi": 58, "macd_hist": null, "macd_hist_rising": true},
  "strength": {"adx": 24, "di_plus": 29, "di_minus": 14},
  "volatility": {"atr": null, "atr_percentile": 78, "volatility_state": 2},
  "volume": {"relative": 1.25},
  "structure": {"bias": "BULLISH", "event": "NONE",
                "last_swing_high": null, "last_swing_low": null,
                "bars_since_sweep": null, "bars_since_mss": null},
  "levels": {"prev_day_high": null, "prev_day_low": null}
}
```

Regras de projeto do contrato, herdadas do que o AI Agent Lens acerta e adaptadas às invariantes do Dash:

- **Versão no nome** (`market-context/v1`; `ict-review-input-v3` no revisor) e leitor que recusa versão diferente.
- **`null` explícito** em vez de campo omitido ou `0` no warmup — o consumidor distingue "não medido (<200 barras)" de "zero".
- **Inteiros para 0–100 (`rsi`, `adx`, `atr_percentile`, `*_pct`) e `round(x, 2)` para razões** — evita rejeição espúria em `_validate_text_numbers` (`review_payload.py:209-230`).
- **Enums fechados** e árvore de precedência determinística em `regime` (`HIGH_VOLATILITY` sobrepõe tendência).
- **Fatores publicados** junto do agregado (como no `score_breakdown`).
- **Sem VWAP nesta versão** (H8): exige decisão de semântica de volume.
- **Sem campo de "decisão"**: o contexto é medição, nunca recomendação — a mesma fronteira que `docs/OFFICIAL_SOURCE_OF_TRUTH.md:19` impõe aos alertas ICT.

Configuração nova (mínima): `ICT_CONTEXT_ENABLED`, `ICT_CONTEXT_CANDLES=5`, `ICT_CONTEXT_ATR_PERCENTILE_LOOKBACK=100`, `ICT_REGIME_BLOCK=` (vazio = desligado).

---

## 9. Riscos e mitigações

| Risco | Mitigação |
|---|---|
| Custo de tokens por review sobe com o bloco de contexto | Medir o delta antes de promover `ict-review-input-v3` (Fase 3.3); manter o bloco compacto e `candles[]` enxuto |
| Cascata de `InvalidReview` + retry nos 6 modelos por arredondamento de float no texto | Publicar `rsi`, `adx`, `di_plus`, `di_minus`, `atr_percentile` e `*_pct` como `int` (isentos em `_validate_text_numbers`) e razões com 2 casas fixas |
| Mistura de amostras na corrida sombra de modelos | Criar `ict-review-input-v3` + `review_v3.py` em vez de mutar `v2` (já ativo em `ai_reviewer.py:108`) |
| Regime mal calibrado veta setups bons | Gate desligado por default, fail-open, e medido no harness causal antes de ligar (Fase 3) |
| Novo módulo reintroduz dependência pesada no worker ICT | Teste de fronteira explícito: `market_context.py` não pode importar `MetaTrader5`, `pandas` nem `services.operational_runtime` — estender `tests/test_ict_alert_worker.py:329-343` |
| O contrato vira mais um dump periódico sem leitor (como B4) | O contexto é congelado em `ict_ideas.features` e mantido apenas como visão `latest` em `kv`; zero arquivo periódico |
| Endpoint de ingestão amplia a superfície sem autenticação efetiva | Trocar `!=` por `hmac.compare_digest` em `api/main.py:93` já na Fase 0.3; Fase 4 só depois de ligar `OPERATIONAL_REQUIRE_AUTH` + `OPERATIONAL_API_TOKEN` |
| `state_code`/contexto vira segundo store ou campo persistido | H5 é visão derivada de `market_context()` — calcular na emissão, nunca migrar schema de tabela nem indexar |
| Lookahead de abertura vs. fechamento em `engine.py` (`causal=True`) contamina medição de H2 (E3) | Corrigir `engine.py:1207-1308` na Fase 0.3 somando `TF_MINUTES` ao `bar["time"]` (igual a `backfill.py:54-56`); declarar `htf_note="htf==tf"` quando aplicável |
| Distorção de `atr_percentile` por médias parciais de warmup | Usar `wilder_atr` (`dema_supertrend_indicators.py:60-87`) filtrando `None`s iniciais em vez de `engine._atr_series` |
| Volume sem semântica (tick vs real) vira ruído no VWAP/volume relativo | Sem VWAP nesta versão (H8); `volume.relative` documenta fonte (`tick_volume`) por corretora |
| Divergência de preço entre TradingView e corretora (se H6 avançar) | O TradingView seria fonte de **contexto**, nunca de preço de execução; preço continua vindo do MT5 |

---

## 10. Decisões que dependem do operador

1. **H6 (ingestão) entra ou não?** Depende de o TradingView ser ou não usado de verdade. Sem esse uso, a resposta correta é não — e o resto do plano não muda. Se entrar, nasce no padrão Fase 4.1 (header + `hmac.compare_digest` + dedupe por `input_hash`), nunca como o receptor original.
2. **`ICT_REGIME_BLOCK` e o pré-filtro do gate DST devem vetar deterministicamente `HIGH_VOLATILITY` ou apenas alimentar o modelo?** Recomendação: alimentar o Drex/revisor primeiro e medir no `backfill.py`; só vetar deterministicamente com ganho fora da amostra comprovado.
3. **O `ICT_MIN_SETUP_SCORE` deve passar a valer ou sair da configuração?** Hoje é um botão que não faz nada, e o `README.md` o documenta como se fizesse.
4. **O export `zones.v1.json` deve ser removido ou consumido?** Hoje é custo puro (~250 MB/dia). Se o EdgeFinder deve consumi-lo, isso precisa ser implementado; se não, o export periódico sai.

---

## 11. Próximos passos concretos

1. Revisar este documento e decidir §10.
2. Executar a Fase 0 (0.1 `zones.v1.json`, 0.2 escala/`ICT_MIN_SETUP_SCORE`, 0.3 correções pontuais em `_drex_context`, `_auth_gate` e `engine.py` causal, 0.4 contratos EdgeFinder) — cada item isolado e testável.
3. Implementar `services/context/market_context.py` + `tests/test_market_context.py` (Fase 1.1–1.2) e validar com `py -3.14 -m pytest -q`.
4. Plugar no gate DST e em `_drex_context` (Fase 2.1–2.2) — ganho imediato de robustez e latência nos dois caminhos Drex já em produção.
5. Só depois: criar `ict-review-input-v3` + `review_v3.py` (Fase 2.3), medir delta de tokens/invalidação e avaliar gates de regime (Fase 3).

**Validação mínima de qualquer passo:** `py -3.14 -m pytest -q` e `npm run build`, seguidos de verificação no navegador nas rotas `/health`, `/api/snapshot` e `/api/ict/health` — como exige `docs/OFFICIAL_SOURCE_OF_TRUTH.md:23-30`.
