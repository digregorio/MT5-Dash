# Kronos no Dash — Design (revisão do relatório de 09/11/2026)

> **Reconciliação (2026-12-10):** `superseded/rejected` por ADR-008 e `docs/history/KRONOS_ANALISE_INTEGRACAO.md`. Não usar como spec ativa sem nova decisão e evidência.

> Revisão do relatório de análise do repo `shiyu-coder/Kronos` (o link "Kronose" não existe — 404 confirmado via API do GitHub), aplicando o método de brainstorming: esclarecer intenção, metas/não-metas, restrições, abordagens e decisões. Este documento é a "spec" que o plano de implementação implementa.

**Data:** 2026-11-09
**Contexto:** dash MT5 (FastAPI + React, alertas ICT + corrida de IA + calibração). Sem execução de ordens.

---

## 1. Intenção e por quê

O dash hoje é **inteiramente retrospectivo**: estrutura ICT (sweeps, MSS, zonas, killzone), veredito dos modelos (Drex/braços) e calibração walk-forward dos **modelos**. Não há nenhuma leitura **prospectiva e quantitativa do preço**.

Kronos é o primeiro modelo de fundação open-source para K-lines (OHLCV), treinado em 45+ exchanges (AAAI 2026, MIT). Ao tokenizar candles e prever os próximos, ele dá ao dash um insumo que hoje não existe: uma **distribuição de caminhos futuros**.

O objetivo **não** é "usar IA para achar trade". É adicionar um contexto prospectivo **mensurável** — que só ganha status de sinal depois que a maquinaria de calibração que já existe provar que agrega.

## 2. Metas

- **G1** — Forecast on-demand para um símbolo/timeframe mapeado, com banda (P10–P90) e `P(alta no horizonte)`, com cache.
- **G2** — Persistir todo forecast (estado + resultado) para reuso na calibração.
- **G3** — `kronos_p_up_h` entra como feature **congelada na detecção** no modelo de `services/ict/calibration.py`; o walk-forward mede Brier skill / lift antes de qualquer uso como sinal.
- **G4** — Degradação graciosa: sem `torch`/modelo, o dash funciona inalterado.

## 3. Não-metas

- Execução/ordens (o dash é só alertas).
- Fine-tune do Kronos nos dados próprios (alta complexidade, ganho incerto — o próprio repo diz que o pipeline é demo).
- Forecast por barra para todos os ativos em tempo real (inviável em CPU; ganho marginal).
- Kronos gerando alertas diretamente (sem calibração; ruído).

## 4. Anti-metas (falha mesmo se tecnicamente funcionar)

- Dependência pesada que degrade a API (latência/memória/startup).
- Qualquer vazamento de futuro (feature usa dado posterior à detecção).
- Painel "bonito" que ninguém usa.
- Feature que entra na calibração e não move o Brier/lift — deve poder ser **removida** sem dor.

## 5. Restrições

- Runtime atual: Windows, CPU, Python 3.14 de sistema; **sem** `torch`/`transformers`/`huggingface_hub` (verificado).
- Alerts-only: nenhum caminho de código toca ordens.
- Disciplina de no-lookahead já existente em `calibration.py` (features congeladas na detecção).
- Kronos-small/base têm contexto **512**; mini tem 2048.
- `requirements.txt` deve continuar leve → deps do Kronos como **extra opcional**.

## 6. Abordagens consideradas

| | Abordagem | Trade-off | Veredito |
|---|---|---|---|
| A | Modelo in-process (torch no FastAPI) | Integração simples; porém dep. pesada no servidor, memória/startup, risco à API | ❌ |
| B | **Worker isolado** (venv + subprocesso; app só troca JSON) | Mais peças; isola a dep. pesada e mantém a API responsiva | ✅ **escolhida** |
| C | Só batch noturno | Simples; sem on-demand | ❌ (não atende G1) |

**Escolhida: B**, com um submodo barato — o worker é um módulo invocado por subprocesso que lê um JSON (barras) do stdin e devolve o forecast no stdout. A **lógica pura** de bandas/`p_up_h` fica no processo principal (testável sem torch), e só a **inferência** vive no worker.

## 7. Decisões de design

- **Modelo:** default `NeoQuasar/Kronos-small` (24,7M, ctx 512); config permite `Kronos-mini` (rápido) ou `Kronos-base`. Lookback 400, horizonte 48 barras, `samples=5`.
- **Isolamento:** venv própria (Python 3.10–3.12, por causa do torch) + clone do repo Kronos; o app principal **nunca** importa `torch`.
- **Contrato do worker:** stdin `{symbol, tf, bars:[{open,high,low,close,volume,ts}], horizon, samples, model}` → stdout `{paths:[[...]], model, latency_ms}`. Worker não acessa banco.
- **Lógica pura:** `analyze_forecast(last_close, paths)` → `{p_up_h, exp_move_pct, p10_close_h, p90_close_h, median_close_h}`; testável sem o modelo.
- **Persistência:** nova tabela `kronos_forecasts` (symbol, tf, as_of, generated_at, model, horizon, samples, lookback, last_close, p_up_h, exp_move_pct, p10/p90/median_close_h, path_json, latency_ms) + índices; métodos em `services/storage/sqlite_store.py`.
- **Adaptador (app principal):** `services/ai/kronos_adapter.py` — `is_enabled()`, `status()`, `get_forecast(symbol, tf, *, refresh=False)`; lê cache, checa staleness (`KRONOS_MAX_AGE_MIN`), dispara o worker se necessário.
- **API:** `GET /api/ict/forecast/{symbol}?tf=M15[&refresh=true]`; `POST /api/ict/forecast/{symbol}/run`. Status: `ok`/`stale`/`disabled`/`error`.
- **UI:** painel `KronosForecast` em `src/pages/IctAlerts.jsx` (padrão do `DrexQuery`): banda + `p_up_h` + `exp_move`.
- **Calibração:** `kronos_p_up_h` adicionado a `NUMERIC`/`FEATURE_NAMES` em `calibration.py`, `MODEL_VERSION` incrementado; congelado em `services/ict/ideas.py` **apenas** com forecast cujo `generated_at ≤ detecção da ideia**.
- **Config (`config.py`):** `KRONOS_ENABLED` (False), `KRONOS_PYTHON`, `KRONOS_REPO`, `KRONOS_MODEL`, `KRONOS_LOOKBACK=400`, `KRONOS_HORIZON=48`, `KRONOS_SAMPLES=5`, `KRONOS_MAX_AGE_MIN=60`, `KRONOS_TIMEOUT=180`.

## 8. Riscos e mitigação

| Risco | Mitigação |
|---|---|
| Lookahead | feature só de forecast com `generated_at ≤ detecção`; teste dedicado |
| Staleness | `KRONOS_MAX_AGE_MIN`; cache velho marcado `stale` e refrescado |
| CPU lento | subprocesso com timeout; cache; mini como fallback |
| Dep. pesada | extra opcional + venv isolada; app nunca importa torch |
| Ganho nulo | walk-forward decide; feature removível |

## 9. O que fica para o builder

- Escolher o ponto exato de congelamento de features em `services/ict/ideas.py` (grep `"features"`).
- Definir o layout fino do painel (herdando estilo dos existentes).
- Escrever o script de criação do venv + clone (tarefa dedicada).
