# Kronos no MT5 Dash — análise de integração e plano de melhorias

> **Reconciliação (2026-12-10):** `rejected` nas condições atuais, por ADR-008. Não executar os antigos spec/plano como backlog; somente nova evidência e uma nova ADR podem reabrir a integração. Consulte [STATUS](../STATUS.md) e [DECISIONS](../DECISIONS.md).

**Data:** 2026-11-15
**Status:** análise concluída; nenhuma linha de código de integração escrita.
**Escopo:** avaliar se a integração do [Kronos](https://github.com/shiyu-coder/Kronos) (`shiyu-coder/Kronos`) gera ganho real neste dashboard e, em caso positivo, sob quais condições e com qual custo.
**Documentos anteriores:** `docs/superpowers/specs/2026-11-09-kronos-dash-design.md` (spec) e `docs/superpowers/plans/2026-11-09-kronos-dash.md` (plano de implementação). Este documento **não substitui** os dois: ele os revisa e propõe uma ordem diferente de trabalho.

---

## 0. Conclusão executiva

**Recomendação: não integrar o Kronos ao dashboard nem ao fluxo de alertas neste momento.**

Existe uma hipótese plausível de ganho — usar uma leitura prospectiva do preço para **priorizar** ideias ICT — mas as condições atuais não permitem demonstrá-la:

1. **Amostra insuficiente mesmo com replay do cache atual:** hoje há 73 ideias `live` decididas no modo `limit` (21 no `m5`), e o replay causal sobre todo o cache `ict_bars` (23 símbolos) acrescenta apenas **5 setups decididos inéditos** (65 no replay, dos quais 60 já existem em `live`, somando **78 setups únicos** em `limit` e **24** em `m5` — abaixo de `min_samples=300` e até do piso interno de 170 amostras para abrir dobras walk-forward).
2. **A API `predict()` devolve média, não caminhos:** obter trajetórias independentes sem alterar código do Kronos exige usar `predict_batch()` com `sample_count=1` e `N` cópias da série (idealmente `N ≥ 20–50` para quantis P10–P90 estáveis, não `N=5`), em uma máquina **somente CPU** e num modelo **sem KV-cache**.
3. **Métrica sem baseline forte nem custos:** o plano anterior mede ganho contra a taxa-base (sem bater o prior analítico `1/(1+RR)` nem o modelo atual) e ignora spread, comissão, slippage e swap.
4. **Vazamento e duplicação na validação atual:** as dobras walk-forward agrupam por **contagem** sobre `detected_at` (sem filtrar por `resolved_at`), e `ideas_for_training()` concatena `live` e `replay` **sem desduplicar `setup_id`**, o que duplicaria 60 ideias resolvidas no treino/teste assim que o backfill fosse gravado.

O caminho de menor complexidade e maior valor imediato é: **consolidar a medição existente → prova de conceito offline e pequena → coleta prospectiva em sombra → integração mínima apenas se houver ganho demonstrado**. Se o resultado for nulo ou inconclusivo, a decisão correta é **não integrar** e manter o dashboard como está.

---

## 1. Método e limites desta análise

### 1.1. O que foi inspecionado

- Runtime e contratos: `README.md`, `docs/OFFICIAL_SOURCE_OF_TRUTH.md`, `docs/TIMEZONE_STANDARDS.md`.
- Fluxo ICT: `services/ict/alert_worker.py`, `services/ict/idea_tracker.py`, `services/ict/ideas.py`, `services/ict/engine.py`, `services/ict/backfill.py`, `services/ict/calibration.py`, `services/ict/analysis.py`, `services/ict/performance.py`.
- Dados e persistência: `services/storage/sqlite_store.py`, `data/ops.sqlite` (**somente leitura**), `services/operational_runtime.py`.
- Backtest/DST: `services/backtest/engine.py`, `services/dema_supertrend_indicators.py`.
- Plano forense em andamento: `docs/superpowers/plans/2026-11-14-ict-dst-drex-forensic-improvements.md`.
- Fonte oficial do Kronos: README do repositório, `model/kronos.py`, `requirements.txt`, licença e model card no Hugging Face (consultados em 2026-11-15).

### 1.2. O que foi verificado vs. o que **não** foi feito

- Nenhuma inferência real do Kronos foi executada (a máquina não possui GPU CUDA nem `torch`, e o launcher `py` só tem Python 3.15 e 3.14 instalados; ver §4, E1).
- Nenhuma alteração de código de aplicação e **nenhuma escrita** em `data/ops.sqlite` foram feitas; o replay completo dos 23 símbolos foi executado **em memória** sobre leitura `mode=ro` do cache real.
- Os itens críticos do plano forense foram **verificados diretamente** no código e no banco atual (ver §4, G2–G4), distinguindo o que já foi limpo nos dados do que segue quebrado no código.
- As contagens refletem **este** checkout (`C:\Users\aland\Metatrader Dash\MT5-Dash`) em 2026-11-15. Nota operacional: `docs/OFFICIAL_SOURCE_OF_TRUTH.md` aponta `D:\Downloads\MetaTrader Dash` como árvore oficial, mas esse diretório não existe neste host (ver G4).

### 1.3. Como reproduzir as contagens (Windows PowerShell)

```powershell
@'
import sqlite3
c = sqlite3.connect("file:data/ops.sqlite?mode=ro", uri=True)
print(c.execute("select source,count(*),sum(limit_outcome in ('alvo','stop')),sum(outcome in ('alvo','stop')),sum(resolved_at is null) from ict_ideas group by source").fetchall())
print(c.execute("select timeframe,count(distinct symbol),count(*),min(timestamp),max(timestamp) from ict_bars group by timeframe").fetchall())
'@ | py -3.14 -
```

---

## 2. O que o Kronos entrega (fatos verificados na fonte)

| Item | Fato |
|---|---|
| Licença | MIT |
| Modelos abertos | `Kronos-mini` (4,1M, contexto 2048), `Kronos-small` (24,7M, contexto 512), `Kronos-base` (102,3M, contexto 512); `Kronos-large` não público |
| Tokenizers | `Kronos-Tokenizer-2k` (mini) e `Kronos-Tokenizer-base` (small/base) — precisam casar com o modelo |
| Entrada | DataFrame com `open, high, low, close` (`volume` e `amount` opcionais; exemplos sem volume omitindo ambas as colunas em `examples/prediction_wo_vol_example.py`) |
| Saída de `predict()` | DataFrame com OHLCV+amount, **média das amostras** (`sample_count` é agregado internamente) |
| Dependências | `torch>=2.0.0`, `einops==0.8.1`, `huggingface_hub==0.33.1`, `pandas==2.2.2`, `safetensors==0.6.2`, `matplotlib`, `tqdm`, `numpy` (não usa `transformers`) |
| API de lote | `predict_batch()` exige mesmo `lookback` e mesmo `pred_len` para todas as séries; permite obter `N` trajetórias independentes replicando a série `N` vezes com `sample_count=1` |
| Timestamps | `predict()` / `predict_batch()` exigem `x_timestamp` e `y_timestamp` como **`pd.Series` datetime** (`calc_time_stamps` usa `.dt`, falhando com `DatetimeIndex` puro); `minute, hour, weekday, day, month` alimentam `learn_te=true` e o calendário futuro é construído pelo chamador |
| Inferência | Autoregressiva em 2 estágios (`decode_s1` + `decode_s2`) **sem KV-cache** + `tokenizer.encode/decode(..., half=True)` |
| Repositório | branch padrão `master`; commit consultado `67b630e67f6a18c9e9be918d9b4337c960db1e9a` (2026-04-13) |

### 2.1. Ponto crítico: não há trajetórias independentes em `predict()`, mas `predict_batch()` evita fork

Em `model/kronos.py`, `auto_regressive_inference()` replica a entrada `sample_count` vezes, decodifica e então executa:

```python
z = z.reshape(-1, sample_count, z.size(1), z.size(2))
preds = z.cpu().numpy()
preds = np.mean(preds, axis=1)
```

Ou seja: **`sample_count` controla a média interna, não devolve caminhos separados**. O `KronosPredictor.predict()` apenas aplica a desnormalização e devolve um único DataFrame por série.

Consequências diretas para o plano anterior e para uma eventual POC:

- `paths` não podem ser lidos de `predict(..., sample_count=5)` como o plano assume.
- **Solução limpa sem fork:** `predictor.predict_batch([df] * N, [x_ts] * N, [y_ts] * N, pred_len=..., sample_count=1)` devolve `N` DataFrames independentes amostrados em lote sem modificar uma única linha do Kronos.
- **Tamanho da amostra de Monte Carlo:** `N = 5` (do plano anterior) só produz probabilidades `{0,0; 0,2; 0,4; 0,6; 0,8; 1,0}` e não estima quantis P10–P90 com utilidade; estimar bandas e frequência empírica exige tipicamente `N ≥ 20–50`, o que multiplica linearmente o custo em CPU.
- **Precisão mista em CPU:** `auto_regressive_inference()` chama `tokenizer.encode(x, half=True)` e `tokenizer.decode(input_tokens, half=True)` (autocast `bfloat16`) e reprocessa a janela inteira a cada passo `pred_len` **sem KV-cache** — ponto obrigatório de benchmark em CPU x86 (`Intel Core i5-1245U`).
- A média ou frequência de amostras do modelo **não é uma probabilidade calibrada** de o mercado atingir o alvo antes do stop. Só se torna probabilidade útil após calibração fora da amostra.

---

## 3. Arquitetura atual relevante

O dashboard já tem a maquinaria que uma integração séria precisaria reutilizar:

| Camada | Arquivo | Papel para a integração |
|---|---|---|
| Dados de mercado | `services/operational_runtime.py` | Único dono do MT5; `GET_RATES` devolve barras fechadas e a barra em formação separadamente; clampa `count` em 20..1000 e usa fila `bulk` com timeout de 6 s |
| Cache de barras | `services/storage/sqlite_store.py` (`ict_bars`, `upsert_bars`, `list_bars`, `list_bars_since`) | Histórico local independente do MT5; retenção definida em `keep` |
| Detecção | `services/ict/engine.py` + `services/ict/alert_worker.py` | Produz setups/zonas com `features` congeladas na detecção |
| Ciclo da ideia | `services/ict/ideas.py` | `idea_from_setup`, `evaluate`, `_run_trade` (alvo × stop × tempo), janelas por timeframe |
| Replay histórico | `services/ict/backfill.py` | Gera ideias `source="replay"` de forma causal |
| Calibração | `services/ict/calibration.py` | Regressão logística com prior `-log(RR)`, walk-forward, `ship`/`gate_ready` |
| Estabilidade | `services/ict/analysis.py` | `lookahead_report` e `walk_forward_report` |
| Persistência de ideias | `sqlite_store.py` (`ict_ideas`, `ideas_for_training`) | `features` é JSON; `upsert_ideas` preserva `created_at` |
| Superfície | `api/main.py`, `src/pages/IctAlerts.jsx` | Endpoints e painel ICT |

**Ponto favorável:** a arquitetura de "processo único dono do MT5 + API bridge-only" é exatamente o que permite isolar uma dependência pesada (torch) sem contaminar a API. Esse desenho do plano anterior (abordagem B) está correto e deve ser mantido se a integração avançar.

---

## 4. Achados

Legenda de evidência: **[C]** confirmado com dado/código neste checkout · **[R]** relatado por outro documento, não reproduzido · **[L]** leitura de código, efeito não medido.

### A. Dados e amostra

| # | Achado | Evidência |
|---|---|---|
| A1 **[C]** | Amostra `live` classificada é pequena: 154 ideias `live`, 73 com `limit_outcome` em `alvo`/`stop` (0 `tempo`), 21 com `outcome` M5 em `alvo`/`stop` (0 `tempo`). Nos ativos propostos para POC (`EURUSD` e `BTCUSD` M15), há apenas **2 ideias decididas** no total (`0` em `EURUSD` M15 e `2` em `BTCUSD` M15). | consulta em `ict_ideas` |
| A2 **[C]** | A calibração persistida está com `ship=false` nos dois modos (`n=73` e `n=21`), porque `train()` exige `min_samples=300` para `ship` e `max(min_train + 20, 60) = 170` apenas para abrir a validação walk-forward. | `kv.ict_calibration_models`; `calibration.train` (L208–218) |
| A3 **[C]** | Não há ideias `replay` persistidas no banco hoje (`0` linhas). **Mais importante:** rodando `backfill.replay_symbol` em memória sobre todo o cache `ict_bars` (23 símbolos), surgem **141 ideias `replay`**, com apenas **65 decididas em `limit`** (H4: 14, H1: 23, M15: 28) e **20 em `m5`** (H4: 8, H1: 7, M15: 5) — e **60 das 65 já são os mesmos `setup_id` das ideias `live`**. Ou seja, o cache atual rende apenas **78 setups decididos únicos** em `limit` (`24` em `m5`). | execução read-only de `backfill.replay_symbol` nos 23 símbolos |
| A4 **[C]** | 23 símbolos com histórico curto porque `ICT_BARS=400` consome as primeiras 400 barras como aquecimento da janela: H4 desde 2026-07-13 (433–457 barras/símbolo ⇒ ~45 barras úteis de replay), H1 524–628 (desde 2026-09-29), M15 896–1.315 (desde 2026-10-26), M5 407–2.144 (desde 2026-11-02). | `ict_bars`; `backfill.replay_symbol` (`window=400`) |
| A5 **[C]** | 32 ideias `live` seguem sem `resolved_at` (em acompanhamento) — parte do histórico recente ainda não tem desfecho. | `ict_ideas` |
| A6 **[C]** | `_get_rates` clampa `count` em `20..1000` (`copy_rates_from_pos(..., 0, count + 1)`), sem paginação por data/offset no bridge, enquanto `alert_worker` retém `keep=max(2000, ICT_BARS * 2)`. Não há hoje caminho read-only para puxar meses de histórico M15/H1/H4 de uma vez sem estender o bridge ou importar histórico MT5 com proveniência. | `operational_runtime._get_rates` (L477, L499); `alert_worker.py` (L368) |
| A7 **[C]** | `sqlite_store.ideas_for_training()` busca `source IN ('live', 'replay')` **sem desduplicar `setup_id`** (`idea_id` usa prefixo `r:` no replay). Gravar o backfill hoje inflaria artificialmente `n` de 78 para 138 com **60 cópias idênticas**, vazando o mesmo setup entre dobras de treino e teste. | `sqlite_store.ideas_for_training` (L605–627); `ideas.idea_from_setup` (L212) |

**Implicação:** **apenas rodar `services.ict.backfill` no banco atual não resolve a falta de amostra** (78 setups únicos contra o mínimo de 300, e apenas 28 ideias M15 no universo inteiro). Antes de qualquer POC estatística do Kronos, é obrigatório **ampliar o histórico de barras em cache** (paginação histórica via bridge MT5 ou exportação auditada do mesmo servidor MT5) **e** desduplicar `live × replay` por `setup_id` em `ideas_for_training()`.

### B. Modelo estatístico e validação

| # | Achado | Evidência |
|---|---|---|
| B1 **[C]** | O critério `ship` compara o modelo apenas com a **taxa-base constante**, embora o **prior analítico de passeio aleatório `1 / (1 + RR)`** (`offset = -log(RR)`) já bata a taxa-base sozinho em ~6,8% de Brier (conforme documentado na própria docstring de `calibration.py`, enquanto todas as 44 features aprendidas em `MODEL_FEATURES` — de 46 em `FEATURE_NAMES` — somadas adicionaram < 1 p.p.). `ship` não exige bater `brier_prior`, nem mede ganho **incremental** de uma feature nova sobre o modelo atual com regularização `l2 = 300.0`. | `calibration.py` (L3–10, L49–52, L208, L246–265) |
| B2 **[C]** | A validação por dobras usa **contagem** (`bounds = n * k / folds`) sobre ideias ordenadas por `detected_at`, sem exigir `resolved_at <= test_start`. Como as janelas somam até 3 dias úteis em M15, 8 dias em H1 e **19 dias + 8 h em H4** (`WINDOWS`), ideias do fim do bloco de treino ainda estariam abertas quando as primeiras ideias do bloco de teste foram detectadas (vazamento de rótulo). Além disso, no modo `limit`, o instante de resolução fica em `limit_trade["at"]`, enquanto `resolved_at` reflete o ciclo M5. | `calibration.train` (L208–246); `ideas.py` (L41–45, L406–410) |
| B3 **[C]** | `walk_forward_report` particiona por contagem (`cut`), não por tempo, e reutiliza `calibration.train(rows[:cut])`; herda B2. | `services/ict/analysis.py` |
| B4 **[C]** | O projeto já tem `lookahead_report` para provar causalidade de **features**; não existe equivalente para **rótulos**. | `services/ict/analysis.py` |
| B5 **[C]** | A expectativa em R usada no funil (`_run_trade`, `outcome_stats`, `performance.group_stats`) **não desconta spread, comissão, slippage nem swap**. `spread` existe no payload da barra, mas só é usado no pairlist (`ICT_PAIRLIST_MAX_SPREAD_PCT`). | `grep spread services/ict/*.py`; `ideas._run_trade` |
| B6 **[C]** | Barra que toca stop e alvo é contabilizada como **stop** (conservador e correto), mas o DST faz diferente: `run_backtest()` compara o stop pelo `close`, enquanto o tracker usa `low/high`. Backtest e live não são comparáveis. | `ideas._run_trade`; `dema_supertrend_indicators.run_backtest` |

**Implicação:** hoje é possível “melhorar” o Brier e ainda assim não melhorar nada que o operador sinta, porque a métrica primária não é econômica e ignora custos.

### C. Semântica temporal

| # | Achado | Evidência |
|---|---|---|
| C1 **[C]** | `idea_from_setup()` grava `detected_at` como **fechamento** da barra de detecção (`bar_close(...)`). Um forecast calculado após esse fechamento estava disponível segundos depois, não no instante do rótulo temporal. | `ideas.idea_from_setup` |
| C2 **[C]** | O horário das barras é hora do **servidor** (offset corrigido por tick), com DST tratado em `backfill.offset_rule`. | `TIMEZONE_STANDARDS.md`; `backfill.py` |
| C3 **[C]** | Preços vêm de barras fechadas; `PRICE_*` exige tick fresco. Qualquer feature prospectiva precisa da mesma disciplina. | `OFFICIAL_SOURCE_OF_TRUTH.md` |
| C4 **[C]** | As janelas ICT variam por timeframe (M15: 1440/120/2880 min; H1: 4320/240/7200; H4: 10080/480/17280), e a operação pode nunca chegar à zona de entrada. Um horizonte único de 48 barras não corresponde a nenhuma dessas janelas. | `ideas.WINDOWS`; plano anterior (`KRONOS_HORIZON=48`) |

**Implicação:** o ponto de comparação precisa ser “o que era sabido no instante da decisão”, com latência real. O plano anterior congela por `generated_at ≤ detected_at`, o que é correto como piso, mas **não basta**: se o Kronos leva segundos e o baseline não, é preciso comparar ambos no mesmo instante de disponibilidade.

### D. Dados de entrada do modelo

| # | Achado | Evidência |
|---|---|---|
| D1 **[C]** | O campo `volume` do payload é **tick volume** da corretora (`int(row["tick_volume"])`), não volume negociado real; `amount` (turnover financeiro) não existe no MT5 para FX/CFDs. | `operational_runtime._get_rates` (L513) |
| D2 **[C]** | Quando `volume` é passado sem `amount`, o Kronos sintetiza `amount = volume × média(OHLC)`. Quando **ambos** `volume` e `amount` são omitidos do DataFrame, o Kronos preenche ambos com `0.0` — modo oficial suportado para séries sem volume real (`examples/prediction_wo_vol_example.py`). | `kronos.py` `predict()` (L528–533); `prediction_wo_vol_example.py` |
| D3 **[C]** | A distribuição de tick volume de uma corretora CFD não tem equivalência com volume/turnover de exchanges spot/futuros do pré-treino; na POC deve-se testar explicitamente **OHLC puro (`volume/amount` omitidos ⇒ `0.0`) vs. tick volume**. | model card + `kronos.py` |
| D4 **[C]** | `Kronos` usa embeddings temporais aprendidos (`learn_te=true` sobre `minute, hour, weekday, day, month`). Pausas 24/5 de FX/metais/índices, fins de semana e feriados não existem num `date_range` ingênuo: o chamador precisa construir `y_timestamp` respeitando o calendário de sessão do símbolo (e normalizar o fuso — UTC vs. hora EET/EEST do servidor MT5). | `kronos.py` (`calc_time_stamps`, L472–479); `hf_*_cfg.json` |

### E. Custo operacional e ambiente local

| # | Achado | Evidência |
|---|---|---|
| E1 **[C]** | O host tem **CPU `Intel Core i5-1245U` + GPU integrada `Intel Iris Xe` (sem GPU NVIDIA/CUDA)**, `torch` não está instalado, e o launcher `py` possui apenas **Python 3.15 e Python 3.14** (não há `py -3.12` pré-instalado, embora `uv` esteja disponível para provisionar Python 3.12 em venv isolada). | inventário do host (`py -0p`, `uv`, adaptadores de vídeo); `requirements.txt` |
| E2 **[C]** | O worker ICT roda em ciclo contínuo e faz chamadas `bulk` com timeout de 6 s; como o Kronos decodifica dois estágios por passo **sem KV-cache**, um subprocesso CPU-bound concorrendo em uma CPU mobile de série U pode degradar o ciclo de alertas e o terminal MT5 se não tiver afinidade/threads limitadas (`torch.set_num_threads`) e prioridade baixa. | `_get_rates`; `alert_worker`; `kronos.py` (L420–455) |
| E3 **[C]** | A primeira execução baixa pesos do Hugging Face; além disso, invocar `subprocess.run` a cada cache miss recarrega `torch` + modelo + tokenizer do disco a cada chamada (vários segundos extras de cold-start em CPU). Se avançar à Fase 4, o worker deve poder manter processo aquecido ou rodar só em eventos elegíveis. | plano anterior Task 4 (`subprocess.run`); model card |
| E4 **[C]** | `predict()` normaliza cada janela por `(x - mean) / (std + 1e-5)` e aplica `clip=5` antes de tokenizar: velas de choque/notícia acima de 5 desvios-padrão (comuns em sweeps ICT) sofrem truncamento na entrada. | `kronos.py` `predict()` (L544–548) |

### F. Plano anterior (spec + plano de 2026-11-09)

| # | Achado | Severidade |
|---|---|---|
| F1 | Assume `sample_count=5` em `predict()` ⇒ 5 caminhos; `predict()` faz média interna (§2.1), e `N=5` seria insuficiente para P10–P90 de qualquer forma. **Bloqueante.** | Alta |
| F2 | Mede ganho contra a taxa-base, sem exigir ganho sobre o prior `1/(1+RR)` nem sobre o modelo atual (B1). | Alta |
| F3 | Não inclui custos na expectativa nem define a unidade operacional de decisão (`armada` vs. `na_zona` vs. `confirmada`). | Alta |
| F4 | Horizonte fixo de 48 barras para todos os timeframes (C4): 12 h em M15, 48 h em H1, 8 dias em H4 — desconectado de `ideas.WINDOWS` e da geometria `alvo × stop`. | Média |
| F5 | Congela por `generated_at ≤ detected_at`: em `live`, um forecast disparado pela detecção terá `generated_at > detected_at` (ficando sempre `None` ou pegando cache velho de até 60 min); em `replay`, exige geração estritamente causal por barra sem vazamento. | Alta |
| F6 | Task 7 injeta `ideas.storage.sql` em `services/ict/ideas.py`, que hoje é um **módulo puro sem I/O nem banco** (compartilhado entre live e replay), quebrando a pureza arquitetural do motor de ideias; além disso, Task 9 assume `py -3.12` (ausente no host) e lista `transformers` (não usado pelo Kronos, faltando `einops` e `safetensors`). | Média |
| F7 | Não define critério de **abandono** por amostra insuficiente — só caminhos `ok/stale/disabled/error`. | Média |
| F8 | Ordem de trabalho começa por tabela, API e UI (Tasks 1–6); a demonstração de valor vem só no fim (Tasks 7–9). | Alta |
| F9 | Boa decisão: processo isolado sem `torch` na API, lógica pura testável sem modelo, feature removível, degradação graciosa. **Preservar.** | — |

### G. Estado do repositório e verificação do plano forense

| # | Achado | Evidência |
|---|---|---|
| G1 **[C]** | Existem alterações não commitadas em 10 arquivos rastreados (`api/main.py`, `services/ict/alert_worker.py`, `services/operational_runtime.py`, `src/main.jsx`, `vite.config.js`, etc.) e arquivos novos não rastreados. Qualquer trabalho precisa evitar `git add -A` e preservar alterações em andamento. | `git status` |
| G2 **[C]** | **Isolamento de testes ainda pendente:** `tests/conftest.py` (Task 1 do plano forense) **ainda não existe** — rodar `pytest` completo hoje ainda pode abrir `data/ops.sqlite` (~75 MB) ou tocar a rede se algum teste usar `get_store()` sem fixture isolada. (As 76 linhas de fixture `idea_id='id-1'` já não estão em `drex_decisions` neste snapshot.) | checagem de arquivos + consulta read-only em `drex_decisions` |
| G3 **[C]** | **Defeitos de código do plano forense verificados:** (i) em `drex_decisions`, **102 de 102** chamadas `review` falharam (101 com `HTTP 422: questions.sweep_quality.criteria.0: must be a string`, pois `drex_adapter.py` ainda envia `criteria: [0,1,2,3]` inteiros); (ii) `DemaSupertrendTracker.__init__` ainda faz cópia rasa de `trades` e `open` ao recarregar JSON (embora o estado atual em `kv.dst_trades_state` tenha 76 trades — 62 fechados, 14 abertos e 0 órfãos neste instante); (iii) `dema_supertrend_indicators.run_backtest` testa stop por `close` enquanto o tracker testa por `low/high`. | `drex_decisions`, `kv.dst_trades_state`, `drex_adapter.py`, `dema_supertrend_tracker.py` |
| G4 **[C]** | `docs/OFFICIAL_SOURCE_OF_TRUTH.md` declara `D:\Downloads\MetaTrader Dash` como árvore oficial, mas esse caminho **não existe** nesta máquina (o workspace ativo é `C:\Users\aland\Metatrader Dash\MT5-Dash`). Alinhar ou atualizar a referência evita confusão operacional. | verificação de filesystem + `OFFICIAL_SOURCE_OF_TRUTH.md` |

---

## 5. Onde o Kronos poderia gerar ganho real

### 5.1. Hipótese principal (H1): priorização de ideias ICT

> Dadas ideias ICT semelhantes, uma leitura prospectiva derivada do Kronos melhora a **probabilidade calibrada de alvo antes do stop** e a **expectativa líquida** das ideias priorizadas?

Ganho real significa, no mínimo:

- melhor calibração (Brier/log loss) no **mesmo conjunto** de ideias já resolvidas;
- melhor expectativa **após custos** na política de priorização;
- cobertura suficiente: não descartar tantas oportunidades a ponto de o benefício líquido desaparecer;
- estabilidade fora da amostra e no período final reservado.

O Kronos prevê sequências OHLC. A ideia ICT decide retração até a zona, confirmação M5, stop, alvo e prazo. **Mais especificamente:** medir apenas `P(close[t+H] > close[t])` (`p_up_h` do plano anterior) responde à pergunta errada — uma ideia `long` em estado `armada` precisa primeiro **retrair até a zona** sem tocar o alvo antes da entrada, e depois atingir o **alvo antes do stop**. Com caminhos completos OHLC (`high`/`low` por barra via `predict_batch(..., sample_count=1)`), é possível extrair features alinhadas à geometria real do setup, como:

- fração dos caminhos que tocam `entry_ref` dentro da janela de retração e, condicionado ao toque, atingem `target` antes de `stop` (`kronos_p_target_before_stop`);
- excursão favorável/adversa esperada em unidades de ATR ou R no horizonte da ideia;
- razão de amplitude prevista vs. ATR histórico (regime de expansão vs. compressão).

### 5.2. Hipótese secundária (H2): contexto de volatilidade

Se H1 falhar, testar se o Kronos estima amplitude futura melhor que ATR/volatilidade histórica e melhora decisões de risco. **Não rodar H1 e H2 juntos no primeiro experimento**: multiplica combinações testadas e aumenta a chance de achar um resultado bom por acaso.

### 5.3. Não-metas (o que não fazer)

- Executar ordens ou influenciar diretamente o `AutomationControl`.
- Vetar alertas automaticamente na primeira versão.
- Exibir “probabilidade de alta” sem calibração, contexto e data de referência.
- Prever todos os ativos em tempo real a cada candle.
- Fine-tune nos dados próprios antes de provar valor em zero-shot.
- Adicionar painel visual novo sem uso operacional definido.

---

## 6. Plano recomendado

### Fase 0 — Medição confiável e ampliação de histórico (sem Kronos)

**Objetivo:** garantir que “melhorou” signifique alguma coisa e reunir amostra com poder estatístico real.

1. Executar as correções prioritárias do plano forense que protegem o banco e a medição — começando obrigatoriamente por `tests/conftest.py` (isolamento de `data/ops.sqlite` e bloqueio de rede em testes).
2. Corrigir `sqlite_store.ideas_for_training()` para **desduplicar `live` vs. `replay` por `setup_id`** (preferindo `live` quando ambos existirem), eliminando as 60 duplicatas detectadas em A7.
3. Revisar `calibration.train` e `walk_forward_report`:
   - particionar dobras por **tempo de disponibilidade do rótulo** (`limit_trade["at"]` no modo `limit`, `resolved_at` no modo `m5`), garantindo que nenhum treino use desfecho ocorrido após o início do bloco de teste;
   - exigir que `ship` supere também o **prior analítico `1 / (1 + RR)`** (`brier < brier_prior`), não apenas a taxa-base constante;
   - manter agrupadas ideias simultâneas correlacionadas no mesmo corte temporal.
4. Definir política de custos explícita para a expectativa em R: descontar `spread` (já presente na barra em `ict_bars`), comissão/slippage estimados por classe de ativo e swap quando aplicável; manter a métrica atual rotulada como **R bruto**.
5. Definir a **unidade e o instante exato de decisão** (ex.: `na_zona` ou `confirmada`, onde o filtro é acionável sem depender de cache velho na barra de detecção, vs. `armada` com janela explícita de latência).
6. **Ampliar a profundidade de barras antes do replay:** estender o carregamento histórico read-only (paginação controlada por data/offset no bridge MT5 fora do horário de pico ou importação auditada do próprio terminal MT5 com `keep` compatível, ex.: ≥ 8.000–15.000 barras M15 e ≥ 2.000 H1/H4 por símbolo) e então rodar `services.ict.backfill`. *(Com o cache atual de ~900–1.300 barras M15, o replay gera apenas 78 setups decididos únicos no universo inteiro — insuficiente.)*
7. Congelar o protocolo de avaliação **antes** de rodar o modelo.

**Saída:** baseline limpo e documentado, com amostra única `n ≥ 300` (idealmente maior por subgrupo), custos em R líquido e validação livre de vazamento de rótulo.

**Gate:** enquanto a amostra única decidida continuar abaixo do mínimo para detectar um efeito plausível fora da amostra, **não avançar para a Fase 2** (no máximo realizar o micro-benchmark técnico de latência em CPU da Fase 1a).

---

### Fase 1 — Prova de conceito offline em duas etapas (custo CPU → sinal)

**Objetivo:** medir primeiro se a inferência em CPU é viável nesta máquina e, só com o histórico da Fase 0 pronto, gerar previsões causais fora do runtime.

- **Fase 1a — Micro-benchmark técnico em CPU (pode rodar em 10–20 janelas reais do cache atual):**
  - Criar venv isolada em Python 3.12 via `uv venv --python 3.12` (já disponível no host, sem mexer no Python 3.14 do sistema).
  - Testar `Kronos-mini` (`NeoQuasar/Kronos-Tokenizer-2k`, ctx 2048) e, se viável, `Kronos-small` (`NeoQuasar/Kronos-Tokenizer-base`, ctx 512) em CPU (`Intel Core i5-1245U`), verificando compatibilidade/custo de `half=True` (`bfloat16` em CPU) e número de threads.
  - Medir latência e RAM de obter caminhos individuais via `predict_batch([df] * N, ..., sample_count=1)` para `N ∈ {1, 10, 20, 30}` e horizontes alinhados ao timeframe.
- **Fase 1b — Geração offline sobre o replay ampliado (após o Gate da Fase 0):**
  - Começar por um subconjunto pré-definido (ou cesta líquida FX/metais/cripto com histórico profundo — nunca um único ativo com `n < 5`, como ocorre hoje em `EURUSD` M15), reservando ativos/período final apenas para validação.
  - Apenas barras fechadas, com proveniência registrada e calendário futuro `y_timestamp` respeitando sessões 24/5 (FX/índices/metais) vs. 24/7 (`BTCUSD`).
  - Comparar de forma pré-registrada **entrada OHLC pura (`volume/amount` omitidos)** vs. **OHLC + tick volume** (D2/D3).
  - Zero-shot, sem fine-tune.
  - Registrar: commit do Kronos (`67b630e...`), pesos/tokenizer, hiperparâmetros (`lookback`, `pred_len`, `T`, `top_p`, `N`), semente e latência real por ideia.

**Implementação mínima aceitável:** script isolado fora do runtime, sem FastAPI, sem tabela nova em `ops.sqlite`, sem UI, mantendo `services/ict/ideas.py` 100% puro (features externas unidas fora do motor ou injetadas como dicionário já pronto). Saída: arquivo JSONL/CSV/Parquet auditável por `setup_id`.

**Gate:** se `predict_batch` com `N ≥ 20` estourar o orçamento de tempo de decisão em CPU ou apresentar instabilidade numérica, encerrar ou restringir o escopo exclusivamente ao gatilho mais raro (`na_zona` / `confirmada` de ideias elegíveis).

---

### Fase 2 — Ganho incremental

Comparar, **nos mesmos eventos e nos mesmos cortes**:

| Braço | O que mede |
|---|---|
| A0 — prior analítico `1 / (1 + RR)` | Piso matemático sem parâmetros aprendidos (já bate a taxa-base em ~6,8% de Brier) |
| A — calibração logística atual | O que o dashboard já faz sobre as 44 features ICT (`MODEL_FEATURES`) |
| B — atual + feature(s) Kronos | Ganho incremental real do modelo de fundação (testando também `l2` adequado para não esmagar 1 feature nova junto de 44) |
| C — atual + baseline simples (ATR, momentum multi-barra, vol realizada, distância até a zona) | Se o benefício existe sem dependência pesada |

**Métricas primárias**

- Diferença pareada de Brier/log loss para alvo antes do stop, no mesmo conjunto classificado.
- Diferença de expectativa líquida em R da política de priorização, com custos.

**Métricas secundárias**

- Cobertura (ideias com forecast válido) e número de alertas mantidos/descartados.
- Taxa de entrada, resultados por tempo, drawdown, estabilidade por período.
- IC por blocos temporais, para respeitar dependência entre ideias próximas.
- Resultados por timeframe/ativo/regime reportados, mas **sem escolher a combinação vencedora a posteriori**.

**Critérios de decisão (proposta; calibrar antes do teste)**

- Melhora relativa de Brier ≥ **2%** sobre o braço A, com IC compatível com ganho.
- Expectativa líquida ≥ **+0,05 R por operação executada** sobre A, sem piora relevante de drawdown.
- Ganho consistente no período final reservado e superior ao braço C.
- Cobertura e volume de alertas compatíveis com o uso.
- Tamanho mínimo definido por análise de poder — **300 rótulos é o limite atual do projeto, não uma garantia de significância**.

**Regra de abandono:** efeito pequeno, instável, indisponível em muitos casos, ou reproduzível por ATR/momentum ⇒ **não integrar**.

---

### Fase 3 — Sombra prospectiva (somente se a Fase 2 passar)

Por um período definido previamente, registrar em paralelo:

- decisão e resultado do fluxo atual;
- previsão Kronos e decisão hipotética;
- horário real de disponibilidade, latência e falhas;
- desfecho e custos.

Nenhuma alteração em alertas, proteções ou ordens. O baseline recebe a **mesma** latência, para não dar vantagem temporal ao Kronos.

**Regra:** amostra insuficiente ao final do período significa **inconclusivo**, não aprovado.

---

### Fase 4 — Integração mínima (somente se houver ganho comprovado)

Se e somente se as fases anteriores passarem:

1. **Worker de inferência isolado** (venv própria, dependências opcionais), com concorrência limitada, timeout e modelo carregado uma vez por processo — não por chamada.
2. **Cache** por `(símbolo, timeframe, última barra fechada, versão do modelo, parâmetros)`, com estados explícitos `ok | stale | disabled | error`.
3. **Registro auditável** do forecast e do instante em que ficou disponível, associado à ideia sem reescrever seu histórico.
4. **UI mínima na própria ideia**, não um painel novo: por exemplo “contexto experimental favorável/desfavorável”, acompanhado de versão, horário e evidência histórica — apenas se a classificação tiver sido validada na Fase 3.
5. **Feature flag desligada por padrão**, fallback para o fluxo atual, nenhum efeito sobre execução.
6. **Plano de remoção** documentado: desligar a flag deve devolver o dashboard exatamente ao comportamento atual, sem migração destrutiva.

Se a Fase 4 for implementada, os artefatos do plano anterior podem ser **reaproveitados** (worker isolado, `analyze_forecast` puro, tabela de forecasts), desde que corrigidos os bloqueios F1–F6.

---

## 7. Design mínimo, se aprovado

Resumo contratual, para evitar que a Fase 4 cresça antes da hora:

- **Contrato do worker:** processo persistente JSONL (`stdin` linha-a-linha `{symbol, timeframe, bars[], y_timestamps[], horizon, samples, model, params}` → `stdout` `{paths[], summary, model_version, started_at, finished_at, latency_ms}`), mantendo `torch`, modelo e tokenizer aquecidos em memória e obtendo caminhos via `predict_batch([df] * N, ..., sample_count=1)` com `torch.set_num_threads` controlado. Worker não acessa banco, MT5 nem rede além do cache local de pesos.
- **Lógica pura no app:** quantis, excursão em ATR/R e probabilidade empírica de `target` antes de `stop` condicionado ao toque na zona (`kronos_p_target_before_stop`) — testável sem `torch` e **sem introduzir I/O em `services/ict/ideas.py`**.
- **Persistência:** uma tabela append-only de forecasts com chave `(symbol, timeframe, as_of_bar, model_version, params_hash)` gravando também `available_at`; nunca sobrescrever histórico.
- **API:** leitura + gatilho manual, retornando `ok|stale|disabled|error` com razão curta em 200 (não 5xx para indisponibilidade esperada).
- **Configuração:** `KRONOS_ENABLED=false` por padrão, `KRONOS_PYTHON`, `KRONOS_REPO`, `KRONOS_MODEL`, `KRONOS_TOKENIZER`, `KRONOS_LOOKBACK ≤ contexto do modelo`, `KRONOS_HORIZON` por timeframe, `KRONOS_MAX_AGE_MIN`, `KRONOS_TIMEOUT`, `KRONOS_SAMPLES`, `KRONOS_CPU_THREADS`.
- **Testes:** preditor *fake* injetado; proibido chamar modelo real ou tocar `data/ops.sqlite` na suíte; vazamento temporal e desduplicação `live × replay` cobertos por testes dedicados.

---

## 8. Riscos e mitigações

| Risco | Mitigação |
|---|---|
| Vazamento de futuro na feature ou no rótulo | forecast com `available_at ≤ decisão`; dobras walk-forward por `resolved_at` / `limit_trade["at"]`; desduplicação por `setup_id` em `ideas_for_training()` |
| Amostra insuficiente produzir conclusão falsa | ampliar histórico de barras antes do replay; gate de poder estatístico na Fase 0; declarar inconclusivo |
| Métrica melhorar sem ganho econômico | métrica primária em R líquido (descontando spread/comissão/slippage) e exigência de superar `brier_prior` |
| Ganho reproduzível por baseline simples | braço C obrigatório |
| Dependência pesada degradar a API | worker isolado + venv Python 3.12 (`uv`); API nunca importa `torch` |
| Latência CPU-only competir com o ciclo de alertas | processo persistente aquecido, `torch.set_num_threads` limitado, timeout, disparo apenas em eventos elegíveis |
| Acoplamento a um commit do Kronos | fixar commit (`67b630e...`), casar `Kronos-Tokenizer-*`, converter timestamps para `pd.Series`, testes de contrato |
| Painel sem uso | só UI depois de Fase 3; informação dentro da ideia, não página nova |
| Trabalho perdido em outra sessão | commits por arquivo, nunca `git add -A`, não reformatar não relacionado |

---

## 9. Decisões que dependem do operador

1. **Qual decisão e em qual estágio o Kronos deve apoiar?** Priorização na detecção (`armada`), filtro apenas quando o preço entra na zona (`na_zona` / `confirmada` — muito mais leve em CPU), dimensionamento de risco, ou apenas contexto informativo?
2. **Aceita o custo de inferência em CPU (`i5-1245U`, sem GPU CUDA) e a manutenção de uma venv Python 3.12 com `torch`** em troca de um ganho ainda não medido?
3. **Qual tolerância a falsos negativos?** Filtrar mais ideias pode melhorar a média por trade e reduzir oportunidades reais.
4. **Como prefere ampliar o histórico de barras?** Paginação controlada via bridge MT5 fora de horário de pico ou importação auditada a partir do terminal MT5? *(O cache atual gera apenas 78 setups decididos únicos.)*

---

## 10. Próximos passos concretos

1. Registrar este documento como decisão de arquitetura (link em `docs/DECISIONS.md`, se aplicável) e alinhar o caminho oficial em `docs/OFFICIAL_SOURCE_OF_TRUTH.md`.
2. Concluir os bloqueios do plano forense que protegem o banco e a medição — em especial `tests/conftest.py` (isolamento de SQLite/rede) e o payload de `drex_adapter.py`.
3. Corrigir `sqlite_store.ideas_for_training()` para desduplicar `live` e `replay` por `setup_id`, e revisar `calibration.train` para dobras por disponibilidade real do rótulo + comparação contra `brier_prior`.
4. Ampliar a profundidade de `ict_bars` (M15/H1/H4/M5) e só então persistir `services.ict.backfill` para superar com folga `n ≥ 300` setups únicos.
5. Executar a **Fase 1a** (micro-benchmark técnico em CPU com venv Python 3.12 via `uv`) e, cumprido o gate de amostra da Fase 0, a **Fase 1b** em script offline isolado.
6. Reavaliar qualquer integração no dashboard **apenas** com os números da Fase 2 em mãos.

---

## Anexo — Diferenças em relação ao plano de 2026-11-09

| Bloqueio | Correção necessária antes de aproveitar partes do plano antigo |
|---|---|
| F1 — `predict(sample_count=5)` devolve média | Usar `predict_batch([df] * N, ..., sample_count=1)` com `N ≥ 20–50` (sem fork) ou resumo determinístico calibrado |
| F2 — comparação só com taxa-base | Comparar contra prior `1/(1+RR)` (A0), calibração atual (A) e baseline simples (C), em dobras por disponibilidade de rótulo |
| F3 — sem custos e sem estágio definido | Descontar spread/comissão/slippage no R líquido e fixar o estágio de decisão (`armada` vs. `na_zona`/`confirmada`) |
| F4 — horizonte fixo de 48 barras e só `p_up_h` | Horizonte por timeframe alinhado a `ideas.WINDOWS` e features compatíveis com a geometria `zona → alvo × stop` |
| F5 — só `generated_at ≤ detected_at` | Registrar e comparar por `available_at ≤ decisão`, aplicando a mesma latência ao baseline |
| F6 — I/O em `ideas.py` e ambiente incorreto | Manter `services/ict/ideas.py` puro; provisionar Python 3.12 via `uv` com dependências reais do Kronos (`einops`, `safetensors`, sem `transformers`) |
| Dados — cache atual rende só 78 setups únicos e duplica `live × replay` | Ampliar histórico de barras antes do backfill e desduplicar `setup_id` em `ideas_for_training()` |
| Ordem das tarefas | Medição confiável + benchmark CPU + ganho offline demonstrado **antes** de tabela, API e UI |
