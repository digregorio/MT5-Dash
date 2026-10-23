# Auditoria e Plano de Implementação — Alertas SMC/ICT (Market Structure)

**Objetivo:** adicionar um motor de alertas baseado em estrutura de mercado (Smart Money Concepts / ICT) ao EdgeFinder Clone.

**Status atual:** ✅ auditoria concluída. Nenhuma funcionalidade SMC/ICT existe hoje.

---

## 1. Auditoria — o que existe hoje

### 1.1 Resultado da varredura
Foram analisados: `core/`, `providers/`, `Datasources/`, `api/`, `jobs/`, `scripts/`, `src/`, `tests/`, `data/store/`, `data/`, docs e fixtures. **Não há nenhuma ocorrência** de:

- Alertas / notificações: `ema_alert`, `level_alert`, `notification`, `notify`, `alert_rule`, `tradingview`, `webhook`, `pine script`, `conditional order`.
- Conceitos SMC/ICT: `order block`, `fair value gap`, `FVG`, `imbalance`, `liquidity`, `BOS`, `CHoCH`, `breaker`, `mitigation`, `premium discount`, `entry model`, `ODL`, `FVG entry`.
- Dados intraday: todos os `store/*.json` são granularidade **diária** (`daily_bars`, `pcr_history`, `score_history`).
- Provedores de preço em tempo real: o provedor de mercado é o **TwelveData (keyless fixtures)**, configurado para timeframes diários (`DEFAULT_TIMEFRAME = 1D`).

Conclusão: **o projeto hoje é macro/estacional/opções, sem candle intraday e sem módulo de trading.** Uma implementação SMC/ICT é um novo subsistema, não uma modificação incremental.

### 1.2 Onde a funcionalidade se encaixa (arquitetura existente)
O projeto segue um padrão rígido de "Phase-N":

| Camada | Arquivo | Responsabilidade |
|---|---|---|
| Configuração | `config.py` | Flags de feature, thresholds como `os.getenv` |
| Provedor de dados | `providers/twelvedata.py` | `get_bars(symbol, timeframe, count)` com fallback fixture |
| API | `api/market_data_service.py` | endpoints HTTP + `EF_MARKETDATA_SERVICE` |
| Contrato | `api/schemas.py` | `ContractModel` + `ModelVersionMixin` |
| Store | `data/store/*.json` | JSON por símbolo, gravado por worker |
| Testes | `tests/test_*.py` | fixtures em `fixtures/`, contratos Pydantic validados |

### 1.3 Gaps identificados (G1–G6)

**G1 — Sem dados intraday.** SMC/ICT exige M15/H1 (estrutura), H4/D1 (direção). Hoje só há diário.
**G2 — Sem engine de análise.** Nenhuma função de pivô, OB, FVG ou validação de breakout.
**G3 — Sem storage de features SMC.** O store não tem onde guardar OBs/FVGs/estruturas calculadas.
**G4 — Sem modelo de alerta.** Nenhuma tabela de "o que monitorar", condições, ou histórico de triggers.
**G5 — Sem endpoint/notificação.** Não há rota para consultar alertas nem canal de disparo (file log, webhook, push).
**G6 — Sem testes de referência.** Nenhuma fixture com padrões SMC conhecidos para validação.

---

## 2. Plano de Implementação por Fases

```mermaid
graph TD
    A[Fase 1 — Bar Feed intraday] --> B[Fase 2 — Engine SMC/ICT]
    B --> C[Fase 3 — Motor de Alertas]
    C --> D[Fase 4 — API + Frontend]
    D --> E[Fase 5 — Testes + Validação]
    D --> F[Fase 6 — Integração MT5 opcional]
```

### Fase 1 — Bar Feed intraday (`Phase 8 — Intraday Bar Feed`)

**`config.py`** (novas flags):
```python
INTRA_DAY_ENABLED = os.getenv("INTRA_DAY_ENABLED", "0").strip().lower() in {"1", "true", "yes"}
INTRA_DAY_PROVIDER = os.getenv("INTRA_DAY_PROVIDER", "twelvedata")  # twelvedata | alphavantage | mt5_local
INTRA_DAY_REFRESH_HOURS = max(1, int(os.getenv("INTRA_DAY_REFRESH_HOURS", "8")))
SMC_SYMBOLS = os.getenv("SMC_SYMBOLS", "XAUUSD,EURUSD,GBPUSD,NAS100,USOIL")  # allowlist
```

**`providers/twelvedata.py`**: ampliar `get_bars` para timeframes intraday (`15m`, `1h`, `4h`, `1d`) respeitando o plano de cotas do provedor. Adicionar fallback de fixture em modo development (`EF_SMC_MODE=fixture`).

**`jobs/refresh_worker.py`**: o worker diário continua nos dados macro; **criar novo worker `jobs/smc_feeder.py`** que varre `SMC_SYMBOLS` e salva candles M15/H1/H4 num novo store `data/store/smc_bars/<SYMBOL>/<timeframe>.json`.

**`data/store/smc_bars/`** (novo diretório):
```
smc_bars/XAUUSD/15m.json
smc_bars/XAUUSD/1h.json
smc_bars/EURUSD/1h.json
```

**Escrita atômica:** reutilizar o padrão do store existente (ver `data/history.py` — usar `.tmp` + `os.replace`).

### Fase 2 — Engine SMC/ICT (`Phase 9 — SMC Engine`)

Novo módulo `core/smc_engine.py` com funções puras, testáveis sem rede:

```python
def find_pivots(closes: list[float], lookback: int = 5) -> list[Pivot]
def detect_structure(pivots: list[Pivot]) -> list[StructureChange]   # BOS / CHoCH
def find_order_blocks(structure: list[StructureChange]) -> list[OrderBlock]
def find_fvg(candle: list[Candle]) -> list[FVG]                       # 3-candle imbalance
def is_premium_discount(high_low: float, swing_high: float, swing_low: float) -> bool
def check_liquidity_swings(pivots: list[Pivot], window: int) -> list[LiquidityLevel]
```

Semântica de referência (conforme docs SMC padrão, calibrada nas prints de referência do produto):
- **Pivot:** high de N candles maior que os N vizinhos (vice-versa para low).
- **BOS:** novo high superando o último high de pivô com close confirmado; **CHoCH:** reversão da tendência via rompimento do último swing oposto.
- **OB:** a última vela de contra-tendência antes do movimento forte que rompe estrutura.
- **FVG:** região entre o high da vela 1 e low da vela 3 (ou vice-versa) quando a vela 2 tem gap.
- **Premium/Discount:** 50% do range do swing — premium acima (vendas), discount abaixo (compras).
- **Entry model:** pullback do OB ou do FVG dentro da zona correta.

Persistência: `data/store/smc_features/<SYMBOL>/<timeframe>.json` com `model_version`, `calculated_at`, e `warnings` (ex.: `insufficient_bars`).

### Fase 3 — Motor de Alertas (`Phase 10 — Alert System`)

**Contratos (`api/schemas.py`):**
```python
class SMCAlertType(str, Enum): order_block_break, fvg_fill, bos, choch, liquidity_sweep, premium_discount_reject
class AlertRule(BaseModel): id, symbol, timeframe, alert_type, direction, threshold, active, created_at
class SMCAlert(BaseModel): id, rule_id, symbol, type, direction, level, strength, signal_candle_time, meta
```

**Novo endpoint (`api/smc_service.py`):**
- `GET /smc/alerts?symbol=...` — lista de alertas gerados na última janela.
- `POST /smc/alerts/register` — registrar nova regra (em fixture mode: regras pré-definidas).
- `GET /smc/rules` — CRUD de regras.

**Motor (`core/alert_engine.py`):** loop diário (disparado pelo refresh worker) que:
1. Lê features SMC do store.
2. Avalia cada regra ativa → produz `SMCAlert`.
3. Grava alertas em `data/store/smc_alerts/<SYMBOL>.jsonl` (append-only).
4. Emissões: **log rotacionado** (`data/logs/smc_alerts.log`) como canal universal; **hooks opcionais** (webhook via `requests.post` com payload JSON — configurável por regra, sem hardcode de credenciais).

**Config:**
```python
SMC_ALERT_LOG_ENABLED = os.getenv("SMC_ALERT_LOG_ENABLED", "1")
SMC_ALERT_WEBHOOK_URL = os.getenv("SMC_ALERT_WEBHOOK_URL", "")   # optional, por regra
```

### Fase 4 — API + Frontend (`Phase 11 — UI`)

**`src/`**: nova aba "SMC Alerts" (inspirada no layout de outras abas do `main.jsx`):
- **Painel de monitoramento:** cards por símbolo com OBs/FVGs próximos ao preço + badge de status (`live`/`fixture`/`no_data`).
- **Gráfico de estrutura:** SVG desenhando pivôs (triângulos), OBs (retângulos coloridos), FVGs (faixas), com tooltip ao hover.
- **Lista de alertas recentes:** data, tipo, direção, nível, força.
- **Gerenciador de regras:** formulário para adicionar/ativar/desativar alertas.

### Fase 5 — Testes + Validação

1. `tests/test_smc_engine.py`: unitários puros com candle arrays conhecidos (ex.: FVG bullish clássico, OB que retorna do discount). Fixture fixa em `tests/fixtures/smc/cad_jpy_fvg.json` reproduzindo candles de referência pública.
2. `tests/test_smc_alerts.py`: regredão de contrato Pydantic + assert de que regra disparou/cnão disparou.
3. Validação visual comparativa contra prints do EdgeFinder (se houver referência SMC) e/ou contra book de referência (Al Brooks / ICT material público) para calibrar sensibilidade dos pivôs (lookback = 5 é padrão, testar 3/5/8).

### Fase 6 — Integração MT5 (opcional, fora do escopo inicial)

Se o usuário desejar dados **locais de MT4/MT5** em vez do TwelveData:
- Adicionar provedor `mt5_local.py` lendo `data/local_mt_bars/` (exportação via script Python + pyalgotrading/pyftpdlib ou export CSV do MetaEditor).
- A engine é agnóstica ao provedor — a interface `get_bars` já existe, basta nova implementação.
- **Nota de arquitetura:** a `Datasources/strength.py` já reconhece que dados intraday são necessários para SMC/ICT — este plano é a realização dessa limitação declarada.

---

## 3. Ordem de Execução Recomendada

Para minimizar risco e entregar valor rápido:

1. **MVP (2 semanas):** Fase 1 (bar feed M15/H1/H4 com fixture mode) + Fase 2 (engine OB + FVG) + Fase 3 (alertas apenas em log) + Fase 5 (testes). Resultado: alertas de "OB rompido" e "FVG preenchido" aparecendo no log e na API.
2. **Iteração 2:** Fase 4 (painel frontend + gerenciador de regras) + Fase 3 webhook.
3. **Iteração 3:** Fase 6 (dados MT5) e refinamento de sensibilidade.

Justificativa do MVP: a engine SMC é o núcleo de valor e é 100% determinística — pode ser desenvolvida e testada sem nenhum provedor pago, usando fixtures. Só depois se integra a fonte de candles de produção.

---

## 4. Risks e Mitigações

| Risco | Impacto | Mitigação |
|---|---|---|
| Provedor intraday tem cota restrita | Custo/latência | Cache no store com cooldown; default 8h; fallback fixture em dev |
| Detecção de pivô gera muitos falsos positivos | Alertas inúteis | lookback calibrável por regra; validação por close confirmado; testes com fixture de referência |
| Dados MT5 indisponíveis | Bloqueio da Fase 6 | Fase 6 totalmente desacoplada; MVP opera com TwelveData/fixture |
| Complexidade da engine | Código frágil | Funções puras, unitárias, sem estado; versionamento por `model_version` |

---

## 5. Verificação

```bash
# Unitários
py -3.12 -m pytest tests/test_smc_engine.py tests/test_smc_alerts.py -v

# Contrato da API
py -3.12 -m pytest tests/test_api_contract.py -k smc -v

# End-to-end (fixture mode)
EF_SMC_MODE=fixture python -c "import core.smc_engine; ...check sample alerts..."
```
