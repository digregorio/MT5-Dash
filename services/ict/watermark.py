"""Watermark per (symbol, timeframe): quando o mercado realmente avançou.

A saúde `RUNNING` do worker mede atividade de processo, não progresso de
mercado. O watermark registra, por símbolo/TF, a última tentativa, o último
sucesso e o fechamento da última barra observada, para que a UI/API
distingam "processo vivo" de "mercado aberto e parado".

Funções aqui são puras (sem I/O): o worker coleta e persiste; a API
classifica. `market_open=False` (mercado fechado / modo structural-only)
nunca é reportado como parado — é `market_closed`.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

TF_SECONDS = {"M1": 60, "M5": 300, "M15": 900, "M30": 1800, "H1": 3600, "H4": 14400, "D1": 86400}

# Elegível a "stale" quando a idade do último sucesso supera isto (em
# múltiplos do TF): cobre jitter de polling sem esconder atraso real.
STALE_FACTOR = 2.0
STALE_GRACE_SECONDS = 120.0


def tf_seconds(timeframe: str) -> int:
    return TF_SECONDS.get(str(timeframe or "").upper(), 900)


def parse_epoch(value: Any) -> Optional[float]:
    """Epoch (UTC) de um ISO timestamp já persistido (naive legado = UTC host, P1-12)."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        # Legacy naive rows were written with datetime.now() local; the host
        # clock is UTC+1 here, which shifted ages by -1h. New rows are
        # explicit UTC (P1-12). Treat legacy naive as UTC for new callers:
        # `utc_now_iso()` below always writes aware UTC, so naive only
        # appears in migrated/legacy data and UTC is the documented basis.
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def utc_now_iso() -> str:
    """P1-12: explicit UTC ISO with Z (never local naive)."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def broker_close_epoch(value: Any, tf: str, offset: float) -> Optional[float]:
    """GET_RATES last_closed_time is the bar OPEN, naive on broker clock."""
    epoch = parse_epoch(value)
    if epoch is None:
        return None
    if isinstance(value, (int, float)):
        return epoch + tf_seconds(tf)  # Epoch values already identify a UTC instant.
    dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return epoch + tf_seconds(tf) - (float(offset) * 3600 if dt.tzinfo is None else 0)


def classify(
    last_success_epoch: Optional[float],
    *,
    market_open: bool,
    tf: str,
    now_epoch: float,
    stale_factor: float = STALE_FACTOR,
    expected_open_at: Optional[float] = None,
    last_closed_bar_epoch: Optional[float] = None,
) -> str:
    """`fresh` | `stale` | `waiting` | `market_closed` | `unknown`.

    `waiting` = ainda sem nenhum sucesso (universo recém-mapeado ou worker
    ainda no primeiro ciclo); não confundir com falha comprovada.
    P1-12: when a closed bar was observed, progress is judged against the
    broker clock, not just `last_success` (GET_RATES responding ≠ bar advanced).
    """
    if not market_open:
        return "market_closed"
    if last_success_epoch is None:
        return "waiting"
    threshold = tf_seconds(tf) * float(stale_factor) + STALE_GRACE_SECONDS
    age = now_epoch - last_success_epoch
    if age < -STALE_GRACE_SECONDS or age > threshold:
        return "stale"
    if last_closed_bar_epoch is not None:
        # Broker clock: last closed bar must be fresh relative to now (bar
        # clock is generous: last close at most ~2x TF old when market open).
        stale_thresh = tf_seconds(tf) * stale_factor + STALE_GRACE_SECONDS
        if last_closed_bar_epoch > now_epoch + STALE_GRACE_SECONDS:
            return "stale"
        if expected_open_at is not None and last_closed_bar_epoch < expected_open_at:
            return "stale"
        if last_closed_bar_epoch >= now_epoch - stale_thresh:
            return "fresh"
        return "stale"
    return "stale" if age > threshold else "fresh"


def payload(
    symbol: str,
    timeframe: str,
    *,
    last_attempt: Any = None,
    last_success: Any = None,
    last_closed_bar: Any = None,
    ok: bool = False,
    error: Optional[str] = None,
) -> dict[str, Any]:
    """Documento persistido em `ict_watermarks.payload` (timestamps ISO)."""
    return {
        "symbol": symbol,
        "timeframe": str(timeframe or "").upper(),
        "last_attempt": last_attempt,
        "last_success": last_success,
        "last_closed_bar": last_closed_bar,
        "ok": bool(ok),
        "error": str(error)[:200] if error else None,
    }


def summary(watermarks: list[dict[str, Any]], *, market_open: bool, now_epoch: float) -> dict[str, Any]:
    """Contagens agregadas para `GET /api/ict/health` (sem esconder `waiting`)."""
    counts = {"fresh": 0, "stale": 0, "waiting": 0, "market_closed": 0, "unknown": 0}
    stalled: list[str] = []
    for w in watermarks:
        status = w.get("status") or "unknown"
        if status in counts:
            counts[status] += 1
        if status == "stale":
            stalled.append(f"{w.get('symbol')}/{w.get('timeframe')}")
    return {
        "market_open": bool(market_open),
        "total": len(watermarks),
        **counts,
        "stalled": stalled[:50],
        "checked_at": datetime.fromtimestamp(now_epoch, tz=timezone.utc).isoformat(timespec="seconds"),
    }
