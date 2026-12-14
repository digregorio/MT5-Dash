"""Configuration management for MetaTrader Dashboard"""
import json
import os
from dotenv import load_dotenv
from pathlib import Path

load_dotenv()

# Optional operator calendar for ICT watermark diagnostics (not a trading gate).
# Keep raw JSON so malformed configuration is visible as unknown in health,
# rather than preventing the worker/API from starting. See docs/ict-market-sessions.md.
ICT_MARKET_SESSIONS = os.getenv("ICT_MARKET_SESSIONS", "{}")

# MetaTrader 5 Configuration
MT5_PATH = os.getenv("MT5_PATH", "")  # Path to MT5 terminal if needed
_raw_login = os.getenv("MT5_LOGIN")
try:
    MT5_LOGIN = int(_raw_login) if _raw_login else None
except ValueError:
    raise ValueError(f"MT5_LOGIN must be an integer, got { _raw_login!r }")
MT5_PASSWORD = os.getenv("MT5_PASSWORD", "")
MT5_SERVER = os.getenv("MT5_SERVER", "")

# Dashboard Configuration
REFRESH_INTERVAL = int(os.getenv("REFRESH_INTERVAL", "2"))  # seconds
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"

# Alert Configuration
ENABLE_DESKTOP_NOTIFICATIONS = os.getenv("ENABLE_DESKTOP_NOTIFICATIONS", "true").lower() == "true"
ENABLE_SOUND_ALERTS = os.getenv("ENABLE_SOUND_ALERTS", "true").lower() == "true"
# A TP/SL desktop toast is a live execution notification, not a delayed
# history replay.  The monitor polls every five seconds, so two minutes leaves
# ample room for a slow terminal response while rejecting stale deals after a
# restart or a clock/query fault.
DEAL_NOTIFICATION_MAX_AGE_SECONDS = float(os.getenv("DEAL_NOTIFICATION_MAX_AGE_SECONDS", "120"))

# Lembrete de saque. O critério é o resultado da OPERAÇÃO encerrada, medido por
# equity (equity já flat − equity gravada quando a operação abriu), e não o P/L
# do dia-calendário: um dia negativo com uma operação lucrativa ainda tem
# dinheiro a sacar. Abaixo deste valor nada é agendado; 0 = qualquer lucro.
WITHDRAWAL_MIN_PROFIT = float(os.getenv("WITHDRAWAL_MIN_PROFIT", "25"))
# Cadência dos avisos, em fases: "intervalo_em_minutos x quantas_vezes",
# separadas por vírgula e contadas do fechamento da operação. As fases são
# cumulativas — a segunda começa onde a primeira termina.
# Padrão: 6 avisos de 10 em 10 min (primeira hora) + 6 avisos de 30 em 30 min,
# ou seja, avisos em 10/20/30/40/50/60 e depois 90/120/150/180/210/240 min.
WITHDRAWAL_REMINDER_PHASES = os.getenv("WITHDRAWAL_REMINDER_PHASES", "10x6,30x6")
# Quantas horas antes do fechamento da operação a busca por saque começa. Cobre
# um saque feito logo antes do último fechamento sem arrastar saques antigos.
WITHDRAWAL_LOOKBACK_GRACE_SECONDS = float(os.getenv("WITHDRAWAL_LOOKBACK_GRACE_SECONDS", "3600"))
# Um saque é um deal de BALANCE cujo comentário contém um destes tokens
# (case-insensitive). Ajuste conforme o texto que a sua corretora grava.
WITHDRAWAL_COMMENT_TOKENS = tuple(
    token.strip().lower()
    for token in os.getenv(
        "WITHDRAWAL_COMMENT_TOKENS", "wd,withdraw,withdrawal,saque,retirada"
    ).split(",")
    if token.strip()
)

# Email Configuration (optional)
EMAIL_ENABLED = os.getenv("EMAIL_ENABLED", "false").lower() == "true"
EMAIL_SMTP_SERVER = os.getenv("EMAIL_SMTP_SERVER", "smtp.gmail.com")
EMAIL_SMTP_PORT = int(os.getenv("EMAIL_SMTP_PORT", "587"))
EMAIL_USERNAME = os.getenv("EMAIL_USERNAME", "")
EMAIL_PASSWORD = os.getenv("EMAIL_PASSWORD", "")
EMAIL_TO = os.getenv("EMAIL_TO", "")

# ntfy.sh Push Notifications (Mobile)
NTFY_ENABLED = os.getenv("NTFY_ENABLED", "false").lower() == "true"
NTFY_SERVER = os.getenv("NTFY_SERVER", "https://ntfy.sh")  # Can self-host
NTFY_TOPIC = os.getenv("NTFY_TOPIC", "")  # Your unique topic name
NTFY_PRIORITY = os.getenv("NTFY_PRIORITY", "default")  # min, low, default, high, urgent

# Live signal feature toggle
# Disabled by default so signal generation is opt-in and never surprises the operator.
ENABLE_SIGNALS = os.getenv("ENABLE_SIGNALS", "false").lower() == "true"

# Runtime ownership
# Deprecated compatibility setting. The API is always bridge-only; it never owns MT5.
OPERATIONAL_API_OWNS_RUNTIME = False
OPERATIONAL_BRIDGE_DIR = Path(os.getenv("OPERATIONAL_BRIDGE_DIR", str(Path(__file__).parent / "data" / "operational_bridge")))
# Optional local-console token. When set, every /api/* mutation must present it.
OPERATIONAL_API_TOKEN = os.getenv("OPERATIONAL_API_TOKEN", "").strip()
OPERATIONAL_REQUIRE_AUTH = os.getenv("OPERATIONAL_REQUIRE_AUTH", "false").lower() == "true"
OPERATIONAL_SNAPSHOT_MAX_AGE = float(os.getenv("OPERATIONAL_SNAPSHOT_MAX_AGE", "5"))
OPERATIONAL_COMMAND_TIMEOUT = float(os.getenv("OPERATIONAL_COMMAND_TIMEOUT", "30"))
# The API is intended for the local console. Mutations still require
# confirm=true and pass the runtime's MT5/account safety validation.
# Fail closed: mutations require explicit operator enablement in .env.
OPERATIONAL_ALLOW_COMMANDS = os.getenv("OPERATIONAL_ALLOW_COMMANDS", "false").lower() == "true"

# Shared JSON contracts produced by the EdgeFinder clone (aliases, universe,
# context). Read-only for the Dash; no code is imported across projects.
SHARED_CONTRACTS_DIR = Path(os.getenv("SHARED_CONTRACTS_DIR", str(Path(__file__).parent / "shared-contracts")))
# Contract payloads older than this are treated as stale by consumers.
SHARED_CONTEXT_MAX_AGE_SECONDS = float(os.getenv("SHARED_CONTEXT_MAX_AGE_SECONDS", str(6 * 3600)))

# MT5 server clock offset relative to UTC (hours). Used when the worker cannot
# derive it from a live tick. Most brokers run UTC+2 (winter) / UTC+3 (summer).
MT5_SERVER_UTC_OFFSET_HOURS = float(os.getenv("MT5_SERVER_UTC_OFFSET_HOURS", "2"))

# ICT/SMC alert engine (separate process, read-only against the worker).
ICT_ALERTS_ENABLED = os.getenv("ICT_ALERTS_ENABLED", "true").lower() == "true"
ICT_TIMEFRAMES = [part.strip().upper() for part in os.getenv("ICT_TIMEFRAMES", "H4,H1,M15").split(",") if part.strip()]
ICT_HTF_TIMEFRAME = os.getenv("ICT_HTF_TIMEFRAME", "H4").strip().upper()
ICT_BARS = int(os.getenv("ICT_BARS", "400"))
ICT_PROXIMITY_ATR = float(os.getenv("ICT_PROXIMITY_ATR", "0.5"))
# M15 cache depth for value-profile sessions: 90-day window needs ~8640 bars
# (96/d); keep 10000 so VP never truncates its own history again.
ICT_VP_BARS_KEEP = int(os.getenv("ICT_VP_BARS_KEEP", "10000"))
ICT_ALERT_COOLDOWN_SECONDS = int(os.getenv("ICT_ALERT_COOLDOWN_SECONDS", "1800"))
ICT_TICK_POLL_SECONDS = float(os.getenv("ICT_TICK_POLL_SECONDS", "20"))
# Previous-session value-profile diagnostic: queued explicitly, processed only
# from cached bars by the ICT worker in bounded, resumable chunks.
ICT_VP_DIAGNOSTIC_ENABLED = os.getenv("ICT_VP_DIAGNOSTIC_ENABLED", "true").lower() == "true"
ICT_VP_DIAGNOSTIC_MAX_SECONDS = float(os.getenv("ICT_VP_DIAGNOSTIC_MAX_SECONDS", "2.0"))
ICT_VP_MIN_COVERAGE = float(os.getenv("ICT_VP_MIN_COVERAGE", "0.90"))
ICT_VP_MAX_BINS = int(os.getenv("ICT_VP_MAX_BINS", "512"))
ICT_VP_SYMBOLS = os.getenv("ICT_VP_SYMBOLS", "{}")
# A scheduled killzone toast is useful only at its boundary.  This grace covers
# the normal polling interval, but prevents a worker restart from announcing a
# session that opened much earlier as if it were new.
ICT_KILLZONE_NOTIFICATION_MAX_LATE_SECONDS = float(os.getenv("ICT_KILLZONE_NOTIFICATION_MAX_LATE_SECONDS", "180"))
ICT_UNIVERSE_LIMIT = int(os.getenv("ICT_UNIVERSE_LIMIT", "80"))
# Stall watchdog: a live process without data progress or market alerts is a
# failure state, not a healthy quiet market.  Thresholds are configurable.
ICT_STALL_WATCHDOG_ENABLED = os.getenv("ICT_STALL_WATCHDOG_ENABLED", "true").lower() == "true"
ICT_STALL_NO_PROGRESS_SECONDS = float(os.getenv("ICT_STALL_NO_PROGRESS_SECONDS", "900"))
ICT_STALL_NO_ALERT_SECONDS = float(os.getenv("ICT_STALL_NO_ALERT_SECONDS", "5400"))
ICT_STALL_REMINDER_SECONDS = float(os.getenv("ICT_STALL_REMINDER_SECONDS", "3600"))
# Market context (Fase 1.4): freeze a market-context/v1 snapshot into each idea's
# features and materialize the latest per-timeframe snapshot in kv. Off -> no
# context in features, no kv writes and no stale-cache consumption.
ICT_CONTEXT_ENABLED = os.getenv("ICT_CONTEXT_ENABLED", "true").lower() == "true"
ICT_CONTEXT_CANDLES = int(os.getenv("ICT_CONTEXT_CANDLES", "5"))
ICT_CONTEXT_ATR_PERCENTILE_LOOKBACK = int(os.getenv("ICT_CONTEXT_ATR_PERCENTILE_LOOKBACK", "100"))

# --- Alert feed protections (config-driven, freqtrade vocabulary) ---
ICT_PROT_ENABLED = os.getenv("ICT_PROT_ENABLED", "1") not in ("0", "false", "False")
ICT_PROT_COOLDOWN_BARS = int(os.getenv("ICT_PROT_COOLDOWN_BARS", "4"))   # bars of idea's timeframe
ICT_PROT_STOPLOSS_MAX_STOPS = int(os.getenv("ICT_PROT_STOPLOSS_MAX_STOPS", "3"))
ICT_PROT_STOPLOSS_WINDOW_BARS = int(os.getenv("ICT_PROT_STOPLOSS_WINDOW_BARS", "48"))
ICT_PROT_DRAWDOWN_MAX_CONSECUTIVE_LOSSES = int(os.getenv("ICT_PROT_DRAWDOWN_MAX_CONSECUTIVE_LOSSES", "5"))
ICT_PROT_LOWPROFIT_MIN_IDEAS = int(os.getenv("ICT_PROT_LOWPROFIT_MIN_IDEAS", "10"))
ICT_PROT_LOWPROFIT_MIN_ER = float(os.getenv("ICT_PROT_LOWPROFIT_MIN_ER", "0.0"))
# Fase 4: kill por drift live vs baseline (opt-in; diagnóstico em GET /api/ict/drift)
ICT_PROT_DRIFT_ENABLED = os.getenv("ICT_PROT_DRIFT_ENABLED", "false").lower() == "true"
ICT_PROT_DRIFT_MIN_N = int(os.getenv("ICT_PROT_DRIFT_MIN_N", "30"))
ICT_PROT_DRIFT_RECENT_N = int(os.getenv("ICT_PROT_DRIFT_RECENT_N", "20"))
# Fase 4: custo por trade em R para `exp_r_net` (0 = desligado)
ICT_COST_R = float(os.getenv("ICT_COST_R", "0.05"))
# Fase 4: tester automático (replay causal agendado; opt-in, MT5-free)
ICT_AUTO_BACKFILL_ENABLED = os.getenv("ICT_AUTO_BACKFILL_ENABLED", "false").lower() == "true"
ICT_AUTO_BACKFILL_HOURS = float(os.getenv("ICT_AUTO_BACKFILL_HOURS", "24"))
# Fases 3/5: sombra prospectiva — critérios pré-registrados de promoção
ICT_SHADOW_MIN_LABELLED = int(os.getenv("ICT_SHADOW_MIN_LABELLED", "100"))
ICT_SHADOW_MIN_PAIRED = int(os.getenv("ICT_SHADOW_MIN_PAIRED", "30"))

# Hyperopt (phase 4): cap on the searched engine-threshold grid. The space
# itself is the ICT_HYPEROPT_SPACE env var (JSON), read by services.ict.hyperopt.
ICT_HYPEROPT_MAX_COMBOS = int(os.getenv("ICT_HYPEROPT_MAX_COMBOS", "24"))

# Dynamic pairlist (phase 5): filters the mapped universe by liquidity quality.
# Opt-in (default off = the old hand-mapped slice; the cap below only applies
# when ICT_PAIRLIST_ENABLED=true). Bars/ticks come from the worker's own cache;
# any failure falls back to the previous universe.
ICT_PAIRLIST_ENABLED = os.getenv("ICT_PAIRLIST_ENABLED", "0") not in ("0", "false", "False")
ICT_PAIRLIST_MAX_SYMBOLS = int(os.getenv("ICT_PAIRLIST_MAX_SYMBOLS", "80"))
ICT_PAIRLIST_BARS = int(os.getenv("ICT_PAIRLIST_BARS", "200"))
ICT_PAIRLIST_MIN_AVG_VOLUME = float(os.getenv("ICT_PAIRLIST_MIN_AVG_VOLUME", "0"))
ICT_PAIRLIST_ATR_PCT_MIN = float(os.getenv("ICT_PAIRLIST_ATR_PCT_MIN", "0"))
ICT_PAIRLIST_ATR_PCT_MAX = float(os.getenv("ICT_PAIRLIST_ATR_PCT_MAX", "5"))
ICT_PAIRLIST_MAX_SPREAD_PCT = float(os.getenv("ICT_PAIRLIST_MAX_SPREAD_PCT", "0.1"))
ICT_PAIRLIST_MIN_RANGE_STABILITY = float(os.getenv("ICT_PAIRLIST_MIN_RANGE_STABILITY", "0"))

# Per-symbol daily cap on PRICE_* proximity alerts (0 = unlimited). Keeps the

# alert feed/notification channel usable; structural alerts are not capped.

ICT_PRICE_ALERTS_PER_DAY = int(os.getenv("ICT_PRICE_ALERTS_PER_DAY", "24"))

# Symmetric news blackout: setups are suppressed this many minutes AFTER a

# high-impact release as well (the before-window is 30 min in the engine).

ICT_NEWS_BLACKOUT_AFTER_MIN = int(os.getenv("ICT_NEWS_BLACKOUT_AFTER_MIN", "30"))

# DEMA Supertrend (estratégia do operador): alertas quando a entrada arma.
# Vazio = desativado; a lista é explícita (não herda o universo ICT) porque
# cada ativo custa uma leitura de barras por ciclo.
DST_ALERT_SYMBOLS = [s.strip().upper() for s in os.getenv(
    "DST_ALERT_SYMBOLS",
    "XAUUSD,EURUSD,AUDUSD,AUDNZD,NAS100,US500,USDJPY,GBPUSD,HK50,US30,JPN225,SPOTBRENT,UK100,USDCAD,US2000,BTCUSD",
).split(",") if s.strip()]
DST_ALERT_TIMEFRAME = os.getenv("DST_ALERT_TIMEFRAME", "M15").strip().upper()
DST_BARS = int(os.getenv("DST_BARS", "1000"))
DST_MIN_BARS = int(os.getenv("DST_MIN_BARS", "700"))
# DEMA length of the DST signal standard (Task 5): risk context must measure
# the distance to the SAME DEMA the strategy signals on, never a shorter one.
DST_DEMA_LENGTH = int(os.getenv("DST_DEMA_LENGTH", "200"))
DST_SHADOW_FILTERS_ENABLED = os.getenv("DST_SHADOW_FILTERS_ENABLED", "false").strip().lower() == "true"
_DST_PROJECT_ROOT = Path(__file__).resolve().parent
DST_SHADOW_MANIFEST_PATH = _DST_PROJECT_ROOT / os.getenv(
    "DST_SHADOW_MANIFEST_PATH", "docs/experiments/dst-shadow-v1.manifest.json")
DST_SHADOW_DB_PATH = _DST_PROJECT_ROOT / os.getenv("DST_SHADOW_DB_PATH", "data/dst-shadow-v1.sqlite")

# Drex policy engine (D3): limiares POR AÇÃO — errar SETUP_A custa mais que
# errar SETUP_B. H4 rege direção; M15 dispara; H1 resolve conflito (no doc).
DREX_POLICY_SETUP_A = float(os.getenv("DREX_POLICY_SETUP_A", "0.60"))
DREX_POLICY_SETUP_B = float(os.getenv("DREX_POLICY_SETUP_B", "0.45"))
DREX_POLICY_MIN_CONVICTION = float(os.getenv("DREX_POLICY_MIN_CONVICTION", "1"))

# Fase D — bateria atômica: uma chamada, várias perguntas (o custo marginal de
# pergunta é ~zero). O veredito permanece no resultado para a corrida de braços.
DREX_BATTERY_ENABLED = os.getenv("DREX_BATTERY_ENABLED", "true").lower() == "true"
# Orçamento Drex sem teto (decisão do operador): o braço drex-* não consome o
# teto horário compartilhado com os braços LLM; tokens sobem conforme a demanda.
DREX_BUDGET_UNLIMITED = os.getenv("DREX_BUDGET_UNLIMITED", "true").lower() == "true"
# Vetoes estruturais da policy sobre os fatores atômicos (código decide, não o prompt).
DREX_POLICY_NEWS_RISK_MAX = float(os.getenv("DREX_POLICY_NEWS_RISK_MAX", "0.7"))
DREX_POLICY_MIN_SWEEP_QUALITY = int(os.getenv("DREX_POLICY_MIN_SWEEP_QUALITY", "2"))
DREX_POLICY_MIN_DISPLACEMENT = float(os.getenv("DREX_POLICY_MIN_DISPLACEMENT", "0.4"))
DREX_POLICY_MIN_ZONE_QUALITY = int(os.getenv("DREX_POLICY_MIN_ZONE_QUALITY", "1"))
DREX_POLICY_MIN_SESSION_QUALITY = int(os.getenv("DREX_POLICY_MIN_SESSION_QUALITY", "1"))

# DEMA risk-gate thresholds (separate from ICT policy)
DREX_RISK_GATE_NEWS_RISK_MAX = float(os.getenv("DREX_RISK_GATE_NEWS_RISK_MAX", "0.7"))
DREX_RISK_GATE_MAX_VOLATILITY_STATE = int(os.getenv("DREX_RISK_GATE_MAX_VOLATILITY_STATE", "2"))

# DEMA Supertrend — Drex como filtro de risco (GO/NO-GO), não gerador de sinal.
# O sinal mecânico DEMA/Supertrend é a decisão primária; Drex apenas veta risco.
DST_DREX_RISK_GATE = os.getenv("DST_DREX_RISK_GATE", "true").lower() == "true"

# Modo de operação do risco gate: shadow (apenas grava) ou enforce (vetta).
DST_DREX_RISK_GATE_MODE = os.getenv("DST_DREX_RISK_GATE_MODE", "shadow")

# Trade ideas (docs/PLANO_ALERTAS_ICT_IA.md, phases 1-2). A setup with at least
# ICT_IDEA_MIN_SCORE becomes an idea that is followed until its outcome (liquidity
# target before stop, after an M5 confirmation). Only ideas with tier A/A+ (score
# >= ICT_NOTIFY_MIN_SCORE) reach the desktop; once the calibration model ships, the
# gate becomes its expected R (p x RR - (1 - p)) >= ICT_NOTIFY_MIN_EXP_R.
ICT_IDEA_MIN_SCORE = int(os.getenv("ICT_IDEA_MIN_SCORE", "55"))
ICT_NOTIFY_MIN_SCORE = int(os.getenv("ICT_NOTIFY_MIN_SCORE", "70"))
ICT_NOTIFY_MIN_EXP_R = float(os.getenv("ICT_NOTIFY_MIN_EXP_R", "0.15"))
ICT_MIN_RR_CONFIRMED = float(os.getenv("ICT_MIN_RR_CONFIRMED", "1.0"))
# Desktop only by default: Windows toast window + sound, never the phone.
ICT_PUSH_PER_DAY = int(os.getenv("ICT_PUSH_PER_DAY", "20"))
DST_PUSH_PER_DAY = int(os.getenv("DST_PUSH_PER_DAY", "30"))
ICT_NOTIFY_NTFY = os.getenv("ICT_NOTIFY_NTFY", "false").lower() == "true"
ICT_DASHBOARD_URL = os.getenv("ICT_DASHBOARD_URL", "http://127.0.0.1:5173").rstrip("/")
# M5 bars kept per symbol with ideas in progress (7000 bars ~ 24 days of a 24/7 market,
# longer than the longest idea: H4 = 7 d to the zone + 8 h to confirm + 12 d of trade).
ICT_M5_BARS_KEEP = int(os.getenv("ICT_M5_BARS_KEEP", "7000"))
# Optional JSON overrides of services.ict.engine.DEFAULT_CONFIG, e.g. {"min_rr": 2.0}.
try:
    ICT_ENGINE_CONFIG = json.loads(os.getenv("ICT_ENGINE_CONFIG", "") or "{}")
except ValueError:
    ICT_ENGINE_CONFIG = {}
if not isinstance(ICT_ENGINE_CONFIG, dict):
    ICT_ENGINE_CONFIG = {}

# Fase 3 — AI reviewer (Drex only in the ICT central; MiniMax removed
# 2026-12-09 — see ICT_AI_REMOVED_ARMS below). The credential comes from
# the project AI settings above; this block holds the ICT-specific runtime
# knobs. (VyceAI arms removed on 2026-11-25 — see ICT_AI_MODELS below.)
ICT_AI_ENABLED = os.getenv("ICT_AI_ENABLED", "true").lower() == "true"
# Task 11 (H3/H7): prompt version for the ICT AI reviewer. "v2" (default) keeps
# the live shadow race untouched; "v3" switches to the context-aware prompt
# (ict-review-input-v3 + review_v3) — a measured, reversible rollout switch.
ICT_REVIEW_PROMPT_VERSION = os.getenv("ICT_REVIEW_PROMPT_VERSION", "v2").lower()
ICT_AI_COHORT_ID = os.getenv("ICT_AI_COHORT_ID", "ict-shadow-2026-12-01").strip() or "ict-shadow-2026-12-01"
# Budget sized for the full model race: worst case is 5 arms x 5 candidates x 2
# calls (schema retry) = 50 calls per cycle, plus on-demand reviews. The old
# default (45/hour) throttled every cycle mid-race; cost is explicitly accepted.
ICT_AI_MAX_REVIEWS_PER_DAY = int(os.getenv("ICT_AI_MAX_REVIEWS_PER_DAY", "15000"))
ICT_AI_MAX_PER_HOUR = int(os.getenv("ICT_AI_MAX_PER_HOUR", "1000"))
# A deterministic invalid/error result is cached, but only for this long (hours):
# after it expires the arm reviews the same input again, picking up provider or
# model improvements without paying for immediate retries.
ICT_AI_INVALID_CACHE_TTL_HOURS = int(os.getenv("ICT_AI_INVALID_CACHE_TTL_HOURS", "24"))
# Transient failures (timeouts, upstream blips, rate limits, empty replies) are
# worth retrying much sooner than deterministic ones: they expire from the
# review cache after this many hours instead of the 24 h invalid TTL.
ICT_AI_TRANSIENT_CACHE_TTL_HOURS = float(os.getenv("ICT_AI_TRANSIENT_CACHE_TTL_HOURS", "1"))
ICT_AI_TRANSIENT_ERRORS = ("error:timeout", "error:upstream", "error:empty_content",
                           "error:http_429", "error:http_5xx")
# Fase 5 — model race (investigação): every model in this list reviews the same
# payloads in shadow mode; each review records its model and the shadow
# comparison ranks the arms by E[R] of their "operar" verdicts. Same provider
# and key; with >1 model the prompt A/B is paused (v1 only) so the sample per
# arm is not diluted.
from services.ai.settings import REMOVED_MODELS as ICT_AI_REMOVED_MODELS, is_removed_model as _removed_ai_model

# Central de IA: only Drex remains. The canonical MiniMax arm is excluded
# even when a stale ICT_AI_MODELS env still lists it, so it cannot be
# reactivated by old configuration. (MiniMax remains the generic chat
# default in services/ai/settings.py for trade-history insights, which
# are not part of the ICT central.)
ICT_AI_REMOVED_ARMS = ("minimaxai/minimax-m3.1-flash",)

ICT_AI_MODELS = [m.strip() for m in os.getenv(
    "ICT_AI_MODELS", "drex-max-finance").split(",") if m.strip() and not _removed_ai_model(m)
    and m.strip().lower() not in ICT_AI_REMOVED_ARMS]
# Explicit historical arms. The maintenance command deletes only this narrow
# allow-list; active race evidence is never removed by an automatic migration.
ICT_AI_RETIRED_MODELS = (
    # VyceAI arms removed on 2026-11-25 (tier/permission revoked upstream; no
    # valid readings after 18/11). MiniMax was promoted to NVIDIA principal
    # under its canonical id (minimaxai/...), so the old anyrouter id is retired.
    # MiniMax (canonical id) was removed from the central on 2026-12-09.
    "deepseek-4.1-flash-1017", "claude-sonnet-4-6-pro", "glm-5.3-flash",
    "minimax/minimax-m3.1-flash", "minimaxai/minimax-m3.1-flash",
    "deepseek-v4.1", "claude-sonnet-4-6", "glm-5.3",
    "gpt-5.6-terra", "gpt-5.6-sol", "gpt-6-luna",
    # The :free tier no longer exists upstream (403 model_not_granted); the
    # arm was re-pointed at the paid id, so the old free-id rows are dead.
    "experientiallabs/hy4:free",
)
ICT_AI_TIMEOUT = float(os.getenv("ICT_AI_TIMEOUT", "120"))
ICT_AI_MEDIUM_TIMEOUT = float(os.getenv("ICT_AI_MEDIUM_TIMEOUT", "150"))
# Completion cap is a ceiling, never a target.
ICT_AI_MAX_TOKENS = int(os.getenv("ICT_AI_MAX_TOKENS", "4000"))
ICT_AI_GATE = os.getenv("ICT_AI_GATE", "false").lower() == "true"  # shadow mode until validated
ICT_AI_MIN_SCORE = int(os.getenv("ICT_AI_MIN_SCORE", "55"))       # tier >= watch
ICT_AI_CANDIDATE_STATES = [s.strip() for s in os.getenv("ICT_AI_CANDIDATE_STATES", "armada,na_zona").split(",") if s.strip()]
ICT_AI_CIRCUIT_THRESHOLD = int(os.getenv("ICT_AI_CIRCUIT_THRESHOLD", "5"))
ICT_AI_CIRCUIT_COOLDOWN = int(os.getenv("ICT_AI_CIRCUIT_COOLDOWN", "900"))
ICT_AI_POLL_SECONDS = float(os.getenv("ICT_AI_POLL_SECONDS", "60"))
ICT_AI_MAX_IN_FLIGHT = 2  # one lane per active model; no unbounded executor queue
# Fase 5: A/B test of the review prompt. Deterministic split by idea_id; every
# review stores its prompt_version so the shadow comparison can split by arm.
ICT_AI_PROMPT_AB = os.getenv("ICT_AI_PROMPT_AB", "true").lower() == "true"

# R-3: per-arm prompt variant (opt-in). When true and A/B is enabled, each model
# arm receives a deterministic prompt variant (hash of arm name). OFF by default
# to preserve the model race purity (same prompt across arms). Enable AFTER the
# race to de-correlate failure modes.
ICT_AI_PROMPT_PER_ARM = os.getenv("ICT_AI_PROMPT_PER_ARM", "false").lower() == "true"

# Fase 4(c)/5: daily summary of resolved ideas and the automatic weekly report.
ICT_DAILY_SUMMARY = os.getenv("ICT_DAILY_SUMMARY", "true").lower() == "true"
ICT_DAILY_SUMMARY_HOUR = int(os.getenv("ICT_DAILY_SUMMARY_HOUR", "21"))   # server hour
ICT_WEEKLY_REPORT = os.getenv("ICT_WEEKLY_REPORT", "true").lower() == "true"
ICT_WEEKLY_REPORT_DAY = int(os.getenv("ICT_WEEKLY_REPORT_DAY", "0"))      # 0 = Monday (server time)

# Retention of the fast-growing tables (alerts, commands_audit, daily JSONL
# under data/ict): 7 days by operator decision (R2). Must be >= 1; the alert
# worker validates the raw env value (0/invalid logs an ERROR and falls back
# to 7). Account history (snapshots/trades/journal) is NOT governed by this
# setting. Parsed defensively: a typo here must never crash import config.
try:
    ICT_RETENTION_DAYS = int(os.getenv("ICT_RETENTION_DAYS", "7"))
except (TypeError, ValueError):
    ICT_RETENTION_DAYS = 7
# Pre-trade risk gate before arming protections: OFF by default (0). Arming
# protections/defining TP must never be refused because of open-position
# count or drawdown; set positive limits only as an explicit operator choice.
try:
    PRE_TRADE_MAX_POSITIONS = int(os.getenv("PRE_TRADE_MAX_POSITIONS", "0"))
except (TypeError, ValueError):
    PRE_TRADE_MAX_POSITIONS = 0
try:
    PRE_TRADE_MAX_DD_PCT = float(os.getenv("PRE_TRADE_MAX_DD_PCT", "0.0"))
except (TypeError, ValueError):
    PRE_TRADE_MAX_DD_PCT = 0.0
# Fase 1: catch-up — transicao cuja ocorrencia esta alem deste limiar (minutos,
# na hora do servidor) e registrada como historico, nunca como push acionavel.
ICT_CATCHUP_MINUTES = int(os.getenv("ICT_CATCHUP_MINUTES", "360"))
# Fase 2: teto diario por braco de IA (0 = desligado; vale junto do teto global).
ICT_AI_MAX_PER_ARM_PER_DAY = int(os.getenv("ICT_AI_MAX_PER_ARM_PER_DAY", "2500"))

# AI (single project credential, see services/ai/settings.py and docs/IA.md).
# The key lives in .env.ai at the repository root under a project-scoped name —
# never VYCEAI_API_KEY, which belongs to other services. The aliases below keep
# every root feature on the same credential; an empty key means disabled.
AI_API_KEY = os.getenv("METATRADER_DASH_AI_API_KEY", "").strip()
AI_BASE_URL = os.getenv("METATRADER_DASH_AI_BASE_URL", "https://integrate.api.nvidia.com/v1").strip()
AI_MODEL = os.getenv("METATRADER_DASH_AI_MODEL", "minimaxai/minimax-m3.1-flash").strip()
if _removed_ai_model(AI_MODEL):
    AI_MODEL = "minimaxai/minimax-m3.1-flash"
if not AI_API_KEY:  # .env.ai is the source of truth when the OS env is empty
    from services.ai.settings import api_key as _ai_key, base_url as _ai_url, model as _ai_model
    AI_API_KEY = _ai_key()
    AI_BASE_URL = AI_BASE_URL or _ai_url()
    AI_MODEL = AI_MODEL or _ai_model()
# Auto-disarm protections when an authoritative account sample shows zero
# positions. This is the fail-safe default: thresholds are scoped to the
# operation that armed them, so an armed plan from a previous cycle must
# never fire on a new trade. Set to "false" only if you accept the risk of a
# stale threshold closing the next position the moment it opens.
OPERATIONAL_AUTO_DISABLE_WHEN_FLAT = os.getenv("OPERATIONAL_AUTO_DISABLE_WHEN_FLAT", "true").lower() == "true"

# Profit Management
DEFAULT_TAKE_PROFIT_TARGET = float(os.getenv("DEFAULT_TAKE_PROFIT_TARGET", "0.0"))
AUTO_CLOSE_ON_TARGET = os.getenv("AUTO_CLOSE_ON_TARGET", "false").lower() == "true"

# Economic calendar: how often the cache may be refreshed (hours).
# D1: weekly by default (168h). The feed is non-critical and MT5-free;
# a dedicated job refreshes it, never the 60s notification hot loop.
CALENDAR_REFRESH_HOURS = float(os.getenv("CALENDAR_REFRESH_HOURS", "168"))

# Indicator Cache Configuration
# Path to store persistent indicator cache files (JSON format)
DATA_DIR = Path(__file__).parent / "data"
INDICATOR_CACHE_DIR = Path(os.getenv("INDICATOR_CACHE_DIR", str(DATA_DIR / "indicator_cache")))
INDICATOR_CACHE_ENABLED = os.getenv("INDICATOR_CACHE_ENABLED", "true").lower() == "true"


# External Data APIs (SMT Divergence Strategy)
FRED_API_KEY = os.getenv("FRED_API_KEY", "")  # FRED API key for US10Y data
DXY_SYMBOL = os.getenv("DXY_SYMBOL", "USDX-MAR26")  # Default DXY symbol (e.g., USDX-MAR26)


