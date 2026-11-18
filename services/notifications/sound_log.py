"""Central sound registry and forensic log.

Every sound in the system is registered here with: which event triggers it,
what it sounds like, and where it is played from. Every actual playback (or
suppression) is appended to ``logs/sound_log.jsonl`` so the user can always
answer "what was that sound?" with an event name and a timestamp.
"""
from __future__ import annotations

import json
import logging
import threading
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional

logger = logging.getLogger(__name__)

_LOG_PATH = Path(__file__).resolve().parents[2] / "logs" / "sound_log.jsonl"
_MAX_MEMORY = 300

_lock = threading.Lock()
_memory: Deque[Dict[str, Any]] = deque(maxlen=_MAX_MEMORY)

# ---------------------------------------------------------------------------
# Catalog: event -> human-readable description of the sound.
# Sources: SoundNotificationProvider (dashboard alerts) and IctNotifier (ICT).
# ---------------------------------------------------------------------------
SOUND_CATALOG: Dict[str, Dict[str, str]] = {
    # --- Dashboard alerts (services/notifications/sound.py) ---
    "tp_hit": {
        "label": "Take Profit atingido",
        "sound": "Caixa registradora 'ka-ching': dois dings metálicos agudos + anel de moeda (C7-E7-G7)",
        "file": "services/notifications/sound.py",
    },
    "sl_hit": {
        "label": "Stop Loss atingido",
        "sound": "Dois bipes descendentes graves (900Hz -> 500Hz)",
        "file": "services/notifications/sound.py",
    },
    "new_max_profit": {
        "label": "Novo máximo de lucro",
        "sound": "Tríade ascendente C5-E5-G5",
        "file": "services/notifications/sound.py",
    },
    "new_min_profit": {
        "label": "Novo mínimo de lucro (prejuízo recorde)",
        "sound": "Três tons descendentes graves (400/300/200Hz)",
        "file": "services/notifications/sound.py",
    },
    "profit_cross_zero_up": {
        "label": "Lucro cruzou zero para cima",
        "sound": "Fanfarra ascendente C5-E5-G5-C6",
        "file": "services/notifications/sound.py",
    },
    "profit_cross_zero_down": {
        "label": "Lucro cruzou zero para baixo",
        "sound": "Alerta descendente C6-F#5-D#5-C5",
        "file": "services/notifications/sound.py",
    },
    "all_positions_closed_profit": {
        "label": "Todas as posições fechadas (lucro)",
        "sound": "Fanfarra de vitória longa (6 notas ascendentes)",
        "file": "services/notifications/sound.py",
    },
    "all_positions_closed_loss": {
        "label": "Todas as posições fechadas (prejuízo)",
        "sound": "Cadência triste descendente (G4-E4-C4-G3)",
        "file": "services/notifications/sound.py",
    },
    "withdrawal_reminder": {
        "label": "Saque não realizado (operação encerrada com lucro)",
        "sound": "Caixa registradora duas vezes + sino longo (G6-C7, G6-C7, E7)",
        "file": "services/notifications/sound.py",
    },
    "default": {
        "label": "Beep genérico (evento sem tipo específico)",
        "sound": "Bipe único com frequência/duração configuráveis",
        "file": "services/notifications/sound.py",
    },
    "new_position": {
        "label": "Nova posição aberta",
        "sound": "Bipe curto médio (800Hz/300ms)",
        "file": "services/notifications/sound.py",
    },
    "profit_threshold": {
        "label": "Alerta financeiro de lucro atingido",
        "sound": "Bipe único (1000Hz/500ms)",
        "file": "services/notifications/sound.py",
    },
    "loss_threshold": {
        "label": "Alerta financeiro de perda atingida",
        "sound": "Bipe longo grave (500Hz/1000ms)",
        "file": "services/notifications/sound.py",
    },
    "margin_warning": {
        "label": "Margem próxima do limite",
        "sound": "Bipe longo agudo (2000Hz/1000ms)",
        "file": "services/notifications/sound.py",
    },
    "negative_margin": {
        "label": "Margem negativa",
        "sound": "Bipe longo muito agudo (3000Hz/1000ms)",
        "file": "services/notifications/sound.py",
    },
    "margin_recovered": {
        "label": "Margem recuperada",
        "sound": "Bipe curto médio-agudo (1200Hz/500ms)",
        "file": "services/notifications/sound.py",
    },
    "market_close_warning": {
        "label": "Mercado do ativo fechando em breve (1h30/1h)",
        "sound": "Bipe médio-agudo (1200Hz/300ms)",
        "file": "services/notification_service.py",
    },
    # --- ICT ideas (services/ict/notifier.py) ---
    "ict_confirmed": {
        "label": "Ideia ICT confirmada",
        "sound": "Melodia de confirmação: A5-D6-G6, pausa, G6-A6",
        "file": "services/ict/notifier.py",
    },
    "ict_in_zone": {
        "label": "Preço entrou na zona ICT",
        "sound": "Dois bipes médios com pausa (B5 ... B5)",
        "file": "services/ict/notifier.py",
    },
    "ict_armed": {
        "label": "Ideia ICT armada",
        "sound": "Bipe único médio (G5)",
        "file": "services/ict/notifier.py",
    },
    "ict_target": {
        "label": "Alvo ICT atingido",
        "sound": "Três notas ascendentes brilhantes (E6-G6-C7)",
        "file": "services/ict/notifier.py",
    },
    "ict_stop": {
        "label": "Stop ICT atingido",
        "sound": "Dois bipes descendentes com pausa (E5 ... A4)",
        "file": "services/ict/notifier.py",
    },
    "ict_timeout": {
        "label": "Ideia ICT expirou",
        "sound": "Bipe longo grave (F#5)",
        "file": "services/ict/notifier.py",
    },
    "ict_cancelled": {
        "label": "Ideia ICT cancelada",
        "sound": "Bipe curto médio-grave (C5)",
        "file": "services/ict/notifier.py",
    },
    "ict_summary": {
        "label": "Resumo diário ICT",
        "sound": "Tríade suave ascendente (E5-A5-C6)",
        "file": "services/ict/notifier.py",
    },
    "system_fallback": {
        "label": "Som padrão do Windows (fallback)",
        "sound": "MessageBeep do sistema — NÃO é um som do dashboard; indica falha no Beep",
        "file": "services/ict/notifier.py",
    },
}


def catalog() -> Dict[str, Dict[str, str]]:
    """Return the full event -> sound catalog (for API/UI)."""
    return {k: dict(v) for k, v in SOUND_CATALOG.items()}


def describe(event: str) -> str:
    """Human-readable label for a sound event key."""
    entry = SOUND_CATALOG.get(event)
    return entry["label"] if entry else event


def log_sound(event: str, *, source: str, outcome: str = "played",
              detail: str = "", throttle: Optional[float] = None) -> None:
    """Record one sound event (played, throttled, failed, fallback).

    Never raises: the forensic log must not break trading alerts.
    """
    entry = {
        "at": datetime.now().isoformat(timespec="milliseconds"),
        "event": event,
        "description": describe(event),
        "source": source,
        "outcome": outcome,
        "detail": detail,
    }
    if throttle is not None:
        entry["throttle_remaining_s"] = round(throttle, 2)
    with _lock:
        _memory.append(entry)
        try:
            _LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
            with _LOG_PATH.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError:
            logger.debug("could not persist sound log", exc_info=True)
    logger.info("sound[%s] %s: %s %s", source, event, outcome, detail)


def get_log(limit: int = 200) -> List[Dict[str, Any]]:
    """Most recent sound events, newest first.

    Merges the persisted JSONL file (written by every process that plays
    sounds — worker, API, ICT) with this process's in-memory entries, so the
    dashboard sees sounds it did not play itself. File events win on
    duplicates (same timestamp+event+outcome).
    """
    file_entries: List[Dict[str, Any]] = []
    try:
        if _LOG_PATH.exists():
            lines = _LOG_PATH.read_text(encoding="utf-8", errors="replace").splitlines()
            for line in lines[-max(limit * 2, 400):]:
                try:
                    entry = json.loads(line)
                    if isinstance(entry, dict):
                        file_entries.append(entry)
                except ValueError:
                    continue
    except OSError:
        logger.debug("could not read sound log file", exc_info=True)
    with _lock:
        memory_entries = list(_memory)
    seen = {(e.get("at"), e.get("event"), e.get("outcome")) for e in file_entries}
    merged = file_entries + [e for e in memory_entries
                             if (e.get("at"), e.get("event"), e.get("outcome")) not in seen]
    merged.sort(key=lambda e: str(e.get("at") or ""), reverse=True)
    return merged[:limit]
