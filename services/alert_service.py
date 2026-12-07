"""Alert Service - Multi-channel notification system (Refactored)

This service orchestrates alert delivery across multiple notification channels
and manages account monitoring logic.
"""
import logging
import math
import time
from typing import Optional, Dict, Any, List, Tuple

from config import (
    ENABLE_DESKTOP_NOTIFICATIONS,
    ENABLE_SOUND_ALERTS,
    NTFY_ENABLED,
    NTFY_SERVER,
    NTFY_TOPIC,
    NTFY_PRIORITY,
    WITHDRAWAL_MIN_PROFIT,
    WITHDRAWAL_REMINDER_PHASES,
)
from services.data_storage import DataStorage
from services.notifications import (
    DesktopNotificationProvider,
    SoundNotificationProvider,
    NtfyNotificationProvider,
)
from services.notifications.sound import (
    PATTERN_SOUND_TYPES,
    SOUND_ALL_POSITIONS_CLOSED_LOSS,
    SOUND_ALL_POSITIONS_CLOSED_PROFIT,
    SOUND_CROSS_ZERO_DOWN,
    SOUND_CROSS_ZERO_UP,
    SOUND_DEFAULT,
    SOUND_MAX_PROFIT,
    SOUND_MIN_PROFIT,
    SOUND_SL_HIT,
    SOUND_TP_HIT,
    SOUND_WITHDRAWAL_REMINDER,
)
from utils.formatters import format_currency

# Re-export sound constants for backward compatibility
__all__ = [
    'AlertService',
    'SOUND_DEFAULT',
    'SOUND_TP_HIT',
    'SOUND_SL_HIT',
    'SOUND_MAX_PROFIT',
    'SOUND_MIN_PROFIT',
    'SOUND_CROSS_ZERO_UP',
    'SOUND_CROSS_ZERO_DOWN',
    'SOUND_ALL_POSITIONS_CLOSED_PROFIT',
    'SOUND_ALL_POSITIONS_CLOSED_LOSS',
    'SOUND_WITHDRAWAL_REMINDER',
]

logger = logging.getLogger(__name__)


def _as_float(value: Any) -> Optional[float]:
    """Coerce a persisted number, keeping ``None`` for missing/garbage values."""
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


# Fallback quando a configuração de fases está ausente ou ilegível: 6 avisos de
# 10 em 10 min (primeira hora) + 6 de 30 em 30 min.
_DEFAULT_REMINDER_PHASES: Tuple[Tuple[float, int], ...] = ((10.0, 6), (30.0, 6))
_REMINDER_OFFSETS: Optional[Tuple[float, ...]] = None


def _parse_reminder_phases(raw: Any) -> Tuple[Tuple[float, int], ...]:
    """``"10x6,30x6"`` -> ``((10.0, 6), (30.0, 6))``: minutos por repetições.

    Cada fase é cumulativa sobre a anterior. Entradas inválidas são descartadas
    com aviso; sem nenhuma fase válida, vale o padrão.
    """
    phases: list = []
    for part in str(raw or "").split(","):
        part = part.strip()
        if not part:
            continue
        interval, _, count = part.lower().partition("x")
        try:
            minutes = float(interval)
            repeats = int(count)
        except (TypeError, ValueError):
            logger.warning("withdrawal reminder phase ignored (unparseable): %r", part)
            continue
        if minutes > 0 and repeats > 0:
            phases.append((minutes, repeats))
        else:
            logger.warning("withdrawal reminder phase ignored (non-positive): %r", part)
    return tuple(phases) or _DEFAULT_REMINDER_PHASES


def _reminder_offsets() -> Tuple[float, ...]:
    """Instantes de cada aviso, em segundos desde o fechamento da operação.

    Ex.: ``10x6,30x6`` -> 10, 20, 30, 40, 50, 60, 90, 120, 150, 180, 210, 240 min.
    """
    global _REMINDER_OFFSETS
    if _REMINDER_OFFSETS is None:
        offsets: list = []
        elapsed = 0.0
        for minutes, repeats in _parse_reminder_phases(WITHDRAWAL_REMINDER_PHASES):
            for _ in range(repeats):
                elapsed += minutes * 60.0
                offsets.append(elapsed)
        _REMINDER_OFFSETS = tuple(offsets)
    return _REMINDER_OFFSETS


class AlertService:
    """Manages alerts and notifications across multiple channels.
    
    This class orchestrates alert delivery using pluggable notification providers
    and handles account monitoring logic (margin, profit thresholds, positions).
    """
    
    def __init__(self, data_storage: Optional[DataStorage] = None):
        """Initialize AlertService with notification providers.
        
        Args:
            data_storage: DataStorage instance (creates new one if not provided).
        """
        self.data_storage = data_storage if data_storage is not None else DataStorage()
        
        # Load configuration
        config = self.data_storage.load_alerts_config()
        alert_settings = config.get('alert_settings', {})
        
        # Initialize notification providers
        self._desktop = DesktopNotificationProvider(
            enabled=alert_settings.get('desktop_enabled', ENABLE_DESKTOP_NOTIFICATIONS)
        )
        self._sound = SoundNotificationProvider(
            enabled=alert_settings.get('sound_enabled', ENABLE_SOUND_ALERTS)
        )
        self._ntfy = NtfyNotificationProvider(
            enabled=alert_settings.get('ntfy_enabled', NTFY_ENABLED),
            server=NTFY_SERVER,
            topic=NTFY_TOPIC,
            default_priority=NTFY_PRIORITY
        )
        
        # Alert history
        self.alert_history: list = self.data_storage.load_alert_history()
        self._history_lock = __import__('threading').RLock()
        
        # Account monitoring state. None means "not seeded yet": the first
        # valid snapshot must not replay every pre-existing position as new.
        self.last_position_count: Optional[int] = None
        self.triggered_financial_alerts = set()
        self.last_all_positions_closed_alert = None
        self.margin_warning_threshold = alert_settings.get('margin_threshold', 200.0)
        
        # Negative margin state tracking
        self.is_margin_negative = False
        self.last_negative_margin_alert = 0.0
        
        # Throttling state
        self._last_max_profit_alert_time: float = 0.0
        self._last_min_profit_alert_time: float = 0.0
        self._last_ntfy_max_profit_time: float = 0.0
        self._last_ntfy_min_profit_time: float = 0.0
        self._last_ntfy_max_profit_value: float = 0.0
        self._last_ntfy_min_profit_value: float = 0.0
        self._ntfy_profit_cooldown: float = 60.0
        self._ntfy_profit_min_change: float = 5.0
        
        # Debouncing para extremos de lucro: acumula valores e envia apenas o mais recente
        # após uma pausa de debounce_seconds, descartando intermediários desatualizados.
        self._profit_extreme_buffer: Dict[str, Dict[str, Any]] = {
            'max': {'value': None, 'previous': None, 'time': 0.0, 'pending': False},
            'min': {'value': None, 'previous': None, 'time': 0.0, 'pending': False},
            'debounce_seconds': 3.0,  # Aguarda 3s sem novos extremos para enviar
        }
        
        # 1) throttle: nova operação aberta apenas uma vez a cada 60 segundos
        self._new_position_alert_until: float = 0.0
        
        # 3) perdas consecutivas no dia (apenas quando flat, i.e. um batch fechado negativo)
        self._day_consecutive_losses: int = 0
        self._last_day_profit_at_flat: Optional[float] = None
        
        # 4) lembrete de saque não realizado (agendado no open->flat).
        # O critério é o resultado da OPERAÇÃO: equity já flat − equity gravada
        # quando a operação abriu. O P/L do dia-calendário não decide nada aqui.
        self._operation_start_equity: Optional[float] = None
        self._withdrawal_scheduled_at: Optional[float] = None     # instante do open->flat
        self._withdrawal_fired_count: int = 0                     # avisos já enviados
        self._withdrawal_target_profit: float = 0.0               # lucro da operação encerrada
        self._withdrawal_start_equity: Optional[float] = None     # base do cálculo (exibição)
        self._withdrawal_last_alert_at: Optional[float] = None
        self._load_withdrawal_state()
        
    # =========================================================================
    # Provider Access Properties (for backward compatibility)
    # =========================================================================
    
    @property
    def enable_desktop(self) -> bool:
        return self._desktop.enabled
    
    @enable_desktop.setter
    def enable_desktop(self, value: bool):
        self._desktop.enabled = value
    
    @property
    def enable_sound(self) -> bool:
        return self._sound.enabled
    
    @enable_sound.setter
    def enable_sound(self, value: bool):
        self._sound.enabled = value
    
    @property
    def enable_ntfy(self) -> bool:
        return self._ntfy.enabled
    
    @enable_ntfy.setter
    def enable_ntfy(self, value: bool):
        self._ntfy.enabled = value
    
    # =========================================================================
    # Notification Delivery Methods (Delegating to Providers)
    # =========================================================================
    
    def send_desktop_notification(self, title: str, message: str) -> bool:
        """Send desktop notification."""
        return self._desktop.send(title, message)
    
    def send_sound_alert(self, frequency: int = 1000, duration: int = 500,
                         alert_type: str = "default") -> bool:
        """Play one event sound with per-type configuration.

        Melodic pattern types have fixed note sequences; their frequency and
        duration fields are intentionally ignored. Simple beeps use the
        persisted values when present.
        """
        if not alert_type or alert_type == SOUND_DEFAULT:
            logger.warning("Ignored untyped/default sound request")
            return False

        # Load custom sound settings
        config = self.data_storage.load_alerts_config()
        # Toggle global (aba Sons e alertas / PUT /api/alerts/sound): o arquivo
        # é relido a cada alerta para que a alteração da API valha também no
        # processo worker, sem reinício.
        if config.get('alert_settings', {}).get('sound_enabled') is False:
            from services.notifications import sound_log
            sound_log.log_sound(alert_type, source="dashboard", outcome="disabled",
                                detail="alertas sonoros desligados pelo toggle global")
            logger.debug(f"Sound alerts disabled globally: {alert_type}")
            return False
        sound_settings = config.get('sound_settings', {})

        if alert_type in sound_settings:
            sound_config = sound_settings[alert_type]
            if not sound_config.get('enabled', True):
                # Log the suppression too: the user must be able to answer
                # "why didn't I hear anything?" from the sound log alone.
                from services.notifications import sound_log
                sound_log.log_sound(alert_type, source="dashboard", outcome="disabled",
                                    detail="desligado nas configurações de som")
                logger.debug(f"Sound alert disabled for type: {alert_type}")
                return False
            if alert_type not in PATTERN_SOUND_TYPES:
                frequency = sound_config.get('frequency', frequency)
                duration = sound_config.get('duration', duration)
            elif 'frequency' in sound_config or 'duration' in sound_config:
                logger.debug(
                    "Ignoring frequency/duration for melodic pattern: %s",
                    alert_type,
                )

        return self._sound.send("", "", alert_type=alert_type, frequency=frequency, duration=duration)
    
    def send_ntfy_notification(self, title: str, message: str,
                               priority: str = None, tags: list = None) -> bool:
        """Send push notification via ntfy.sh."""
        return self._ntfy.send(title, message, priority=priority, tags=tags or [])
    
    # =========================================================================
    # Alert Orchestration Methods
    # =========================================================================
    
    def alert_profit_threshold(self, current_profit: float, threshold: float, threshold_type: str = "reached"):
        """Alert when profit threshold is reached."""
        title = "Profit Threshold Alert"
        message = f"Global profit {threshold_type} threshold: {current_profit} (Target: {threshold})"
        
        self.send_desktop_notification(title, message)
        self.send_sound_alert(1000, 500, alert_type='profit_threshold')
        self.send_ntfy_notification(
            "💰 Profit Target!",
            f"🎯 Lucro atingiu {current_profit:.2f} USD (Meta: {threshold:.2f} USD)",
            priority="high",
            tags=["moneybag", "chart_with_upwards_trend"]
        )
        
        self._add_to_history({
            'type': 'profit_threshold',
            'title': title,
            'message': message,
            'timestamp': self._get_timestamp(),
        })
    
    def alert_position_closed(self, ticket: int, symbol: str, profit: float):
        """Alert when position is closed."""
        title = "Position Closed"
        message = f"Position {ticket} ({symbol}) closed. Profit: {profit}"
        self.send_desktop_notification(title, message)
    
    def alert_all_positions_closed(self, total_closed: int, total_profit: float, day_profit: Optional[float] = None, day_trades: Optional[int] = None, operation_profit: Optional[float] = None):
        """Alert when the operation is flat, with the consolidated day P/L.

        ``operation_profit`` is the operation result measured by equity
        (flat equity − equity at the operation start). It is the criterion for
        the withdrawal reminder; ``day_profit`` only feeds the message.
        """
        current_time = time.time()
        
        if (self.last_all_positions_closed_alert is not None and
            current_time - self.last_all_positions_closed_alert < 5.0):
            logger.debug("Skipping all_positions_closed alert - already sent recently")
            return

        # Prioritize operation_profit (equity-based realized result) over total_profit (floating fallback).
        # total_profit is the floating P/L from the last snapshot when journal hasn't finalized deals yet.
        display_profit = operation_profit if operation_profit is not None else total_profit
        is_profit = display_profit >= 0
        outcome = "profit" if is_profit else "loss"
        if is_profit:
            title = "🎉 Operação encerrada — lucro"
            sound_type = SOUND_ALL_POSITIONS_CLOSED_PROFIT
            ntfy_title = "🎉 Posicoes Fechadas — Lucro"
            ntfy_tags = ["tada", "moneybag", "chart_with_upwards_trend"]
        else:
            title = "📉 Operação encerrada — prejuízo"
            sound_type = SOUND_ALL_POSITIONS_CLOSED_LOSS
            ntfy_title = "📉 Posicoes Fechadas — Perda"
            ntfy_tags = ["warning", "chart_with_downwards_trend"]

        message = f"{total_closed} posição(ões) encerrada(s). Resultado da operação: {display_profit:+.2f}"
        if day_profit is not None:
            day_line = f"Resultado do dia: {day_profit:+.2f}"
            if day_trades is not None:
                day_line += f" ({day_trades} trade(s))"
            message += f"\n{day_line}"
        ntfy_body = (
            f"{'✅' if is_profit else '💸'} {total_closed} posicao(oes) fechada(s)\n"
            f"💵 Operacao: {display_profit:+.2f} USD"
        )
        if day_profit is not None:
            ntfy_body += f"\n📅 Dia: {day_profit:+.2f} USD" + (f" ({day_trades} trades)" if day_trades is not None else "")

        self.send_desktop_notification(title, message)
        self.send_sound_alert(alert_type=sound_type)
        self.send_ntfy_notification(ntfy_title, ntfy_body, priority="high", tags=ntfy_tags)

        self._add_to_history({
            'type': 'all_positions_closed',
            'outcome': outcome,
            'total_closed': total_closed,
            'profit': total_profit,
            'day_profit': day_profit,
            'day_trades': day_trades,
            'title': title,
            'message': message,
            'timestamp': self._get_timestamp(),
        })
        logger.info(
            "All positions closed: %s position(s), P/L %.2f (%s), day %.2f",
            total_closed,
            total_profit,
            outcome,
            day_profit if day_profit is not None else float('nan'),
        )
        
        self.last_all_positions_closed_alert = current_time
        # 4) operação encerrada com lucro -> agenda o lembrete de saque.
        # Critério = resultado da OPERAÇÃO (equity antes/depois); o P/L do dia
        # não entra: um dia negativo com operação lucrativa ainda tem saque.
        basis = operation_profit if operation_profit is not None else total_profit
        self.schedule_withdrawal_check(basis)

    # ------------------------------------------------------------ loss streak
    def alert_consecutive_losses(self, streak: int, day_profit: float):
        """Losses seguidos no dia (só quando flat: cada batch fechado negativo)."""
        title = f"⚠️ {streak}ª perda seguida hoje"
        message = (f"Perda consecutiva #{streak} no dia. "
                   f"Lucro diário agora: {day_profit:+.2f}. Considere parar ou reduzir risco.")
        self.send_desktop_notification(title, message)
        self.send_ntfy_notification(
            f"⚠️ {streak} perdas seguidas",
            f"Perda consecutiva #{streak}.\n📅 Lucro do dia: {day_profit:+.2f} USD",
            priority="high",
            tags=["warning", "chart_with_downwards_trend"],
        )
        self._add_to_history({
            'type': 'consecutive_losses', 'streak': streak, 'day_profit': day_profit,
            'title': title, 'message': message, 'timestamp': self._get_timestamp(),
        })

    # ------------------------------------------------------- withdrawal reminder
    # O critério é o lucro da OPERAÇÃO encerrada (equity flat − equity no início
    # da operação), não o P/L do dia-calendário: um dia negativo com uma operação
    # lucrativa ainda tem dinheiro a sacar.
    WITHDRAWAL_MIN_PROFIT_DEFAULT = WITHDRAWAL_MIN_PROFIT

    def withdrawal_settings(self) -> Dict[str, Any]:
        """Config efetiva do lembrete: alerts_config > env > default.

        Lida a cada decisão (como o toggle global de som) para que uma mudança
        feita na API/UI valha também no processo worker, sem reinício.
        """
        section: Dict[str, Any] = {}
        loader = getattr(getattr(self, 'data_storage', None), 'load_alerts_config', None)
        if callable(loader):
            try:
                config = loader() or {}
                candidate = config.get('withdrawal_reminder')
                if isinstance(candidate, dict):
                    section = candidate
            except Exception:  # noqa: BLE001 - config ilegível não pode matar o alerta
                logger.debug("withdrawal settings unreadable", exc_info=True)
        min_profit = _as_float(section.get('min_profit'))
        if min_profit is None:
            min_profit = self.WITHDRAWAL_MIN_PROFIT_DEFAULT
        return {
            'enabled': bool(section.get('enabled', True)),
            'min_profit': min_profit,
            # Cadência efetiva, em minutos desde o fechamento da operação.
            'schedule_minutes': [round(offset / 60.0, 3) for offset in _reminder_offsets()],
        }

    def withdrawal_state(self) -> Dict[str, Any]:
        """Estado observável do lembrete (para a API/UI)."""
        self._ensure_position_alert_state()
        settings = self.withdrawal_settings()
        offsets = _reminder_offsets()
        total = len(offsets)
        fired = max(0, int(self._withdrawal_fired_count or 0))
        active = self._withdrawal_scheduled_at is not None
        pending = active and fired < total
        return {
            'scheduled': pending,
            'exhausted': active and fired >= total,
            'scheduled_at': self._withdrawal_scheduled_at,
            'next_due_at': (self._withdrawal_scheduled_at + offsets[fired]) if pending else None,
            'fired_count': fired,
            'total_alerts': total,
            'last_alert_at': self._withdrawal_last_alert_at,
            'operation_profit': self._withdrawal_target_profit,
            'operation_start_equity': self._withdrawal_start_equity,
            'min_profit': settings['min_profit'],
            'enabled': settings['enabled'],
        }

    def schedule_withdrawal_check(self, operation_profit: float):
        """Open->flat: agenda o lembrete quando a OPERAÇÃO encerrada lucrou >= alvo.

        ``operation_profit`` é o resultado da operação (equity já flat − equity
        gravada na abertura). Um dia negativo com operação lucrativa ainda agenda.
        """
        self._ensure_position_alert_state()
        settings = self.withdrawal_settings()
        profit = _as_float(operation_profit)
        if settings['enabled'] and profit is not None and profit >= settings['min_profit']:
            now = time.time()
            self._withdrawal_scheduled_at = now
            self._withdrawal_fired_count = 0
            self._withdrawal_target_profit = profit
            # Base usada no cálculo, guardada para o painel explicar o número
            # mesmo depois de a âncora viva da operação ser liberada.
            self._withdrawal_start_equity = _as_float(getattr(self, '_operation_start_equity', None))
            offsets = _reminder_offsets()
            logger.info(
                "withdrawal reminder scheduled: %d alert(s), last at %.0f min "
                "(operation profit %.2f, min %.2f)",
                len(offsets), offsets[-1] / 60.0, profit, settings['min_profit'],
            )
        else:
            if profit is not None and profit > 0 and not settings['enabled']:
                logger.info("withdrawal reminder disabled in settings; not scheduled")
            elif profit is not None and profit > 0:
                logger.info(
                    "withdrawal reminder not scheduled: operation profit %.2f < %.2f",
                    profit, settings['min_profit'],
                )
            self._withdrawal_scheduled_at = None
            self._withdrawal_fired_count = 0
            self._withdrawal_start_equity = None
        self._persist_withdrawal_state()

    def cancel_withdrawal_reminder(self, reason: str):
        self._ensure_position_alert_state()
        if self._withdrawal_scheduled_at is not None:
            logger.info("withdrawal reminder cancelled: %s", reason)
        self._withdrawal_scheduled_at = None
        self._withdrawal_fired_count = 0
        self._withdrawal_start_equity = None
        self._persist_withdrawal_state()

    def withdrawal_check_due(self, now: Optional[float] = None) -> bool:
        """True quando há um aviso pendente e vencido (sem tocar o MT5)."""
        self._ensure_position_alert_state()
        if self._withdrawal_scheduled_at is None:
            return False
        offsets = _reminder_offsets()
        fired = max(0, int(self._withdrawal_fired_count or 0))
        if fired >= len(offsets):
            return False  # cadência esgotada
        now = time.time() if now is None else float(now)
        return now >= self._withdrawal_scheduled_at + offsets[fired]

    def check_withdrawal_reminder(self, has_withdrawal: Optional[bool], now: Optional[float] = None) -> bool:
        """Fire the pending withdrawal reminder. ``has_withdrawal`` is tri-state:

        True → WD já realizado: cancela. False → nenhum WD: alerta quando due.
        None → leitura MT5 falhou: mantém pendente sem alertar (fail-safe).
        Returns True when an alert fired.
        """
        self._ensure_position_alert_state()
        if self._withdrawal_scheduled_at is None:
            return False
        offsets = _reminder_offsets()
        total = len(offsets)
        fired = max(0, int(self._withdrawal_fired_count or 0))
        if fired >= total:
            return False  # cadência esgotada: não há mais aviso a enviar
        now = time.time() if now is None else float(now)
        if has_withdrawal is True:
            self.cancel_withdrawal_reminder("withdrawal found in broker history")
            return False
        if has_withdrawal is None:
            return False  # leitura desconhecida: mantém pendente, sem disparo
        if now < self._withdrawal_scheduled_at + offsets[fired]:
            return False
        # Um restart não pode despejar a fila inteira de uma vez: dispara UM
        # aviso e pula os que venceram enquanto o worker estava fora.
        index = fired
        while index + 1 < total and now >= self._withdrawal_scheduled_at + offsets[index + 1]:
            index += 1
        self._withdrawal_fired_count = index + 1
        position = index + 1
        operation_profit = self._withdrawal_target_profit
        title = "💸 Saque não realizado"
        message = (f"Operação encerrada com lucro de {operation_profit:+.2f} e nenhum saque "
                   f"registrado (WD) na corretora. Considere retirar o lucro. "
                   f"(aviso {position} de {total})")
        self.send_desktop_notification(title, message)
        self.send_sound_alert(alert_type=SOUND_WITHDRAWAL_REMINDER)
        self.send_ntfy_notification(
            "💸 Saque nao realizado",
            f"Operacao encerrada: {operation_profit:+.2f} USD\nNenhum WD encontrado na corretora."
            f"\nAviso {position}/{total}",
            priority="high",
            tags=["moneybag", "bell"],
        )
        self._add_to_history({
            'type': 'withdrawal_reminder', 'operation_profit': operation_profit,
            'day_profit': operation_profit,
            'alert_index': position, 'total_alerts': total,
            'title': title, 'message': message, 'timestamp': self._get_timestamp(),
        })
        logger.info(
            "withdrawal reminder sent (%d/%d, operation profit %.2f)",
            position, total, operation_profit,
        )
        self._withdrawal_last_alert_at = now
        self._persist_withdrawal_state()
        return True

    # ------------------------------------------- operation result (equity anchor)
    def _anchor_operation_equity(self, equity: Optional[float]) -> None:
        """Grava a equity de referência da operação (na abertura ou no 1º avistamento).

        Quando o worker sobe com posições já abertas não existe transição
        flat->open: a primeira equity vista vira a âncora, e o resultado medido
        passa a ser o que aconteceu dali em diante.
        """
        self._ensure_position_alert_state()
        value = _as_float(equity)
        if value is None:
            return
        self._operation_start_equity = value
        self._persist_withdrawal_state()

    def _release_operation_equity(self) -> None:
        """Fecha o ciclo da âncora depois de medir o resultado da operação."""
        self._operation_start_equity = None
        self._persist_withdrawal_state()

    def _operation_result(self, equity: Optional[float],
                          operation_profit: Optional[float] = None) -> Optional[float]:
        """Resultado da operação por equity; ``None`` quando não há base de equity.

        ``None`` é deliberado: sem âncora/leitura o chamador mantém o resultado
        já apurado pelo journal (``closed_profit``) em vez de inventar um número.
        """
        explicit = _as_float(operation_profit)
        if explicit is not None:
            return explicit
        current = _as_float(equity)
        anchor = _as_float(getattr(self, '_operation_start_equity', None))
        if current is None or anchor is None:
            return None
        return current - anchor

    # ------------------------------------------------- withdrawal state storage
    def _persist_withdrawal_state(self) -> None:
        saver = getattr(getattr(self, 'data_storage', None), 'save_withdrawal_state', None)
        if not callable(saver):
            return
        try:
            saver({
                'operation_start_equity': self._operation_start_equity,
                'scheduled_at': self._withdrawal_scheduled_at,
                'fired_count': self._withdrawal_fired_count,
                'operation_profit': self._withdrawal_target_profit,
                'start_equity': self._withdrawal_start_equity,
                'last_alert_at': self._withdrawal_last_alert_at,
            })
        except Exception:  # noqa: BLE001 - persistência é best effort
            logger.debug("withdrawal state persist failed", exc_info=True)

    def _load_withdrawal_state(self) -> None:
        """Restaura o lembrete pendente e a âncora de equity após um restart."""
        loader = getattr(getattr(self, 'data_storage', None), 'load_withdrawal_state', None)
        if not callable(loader):
            return
        try:
            state = loader() or {}
        except Exception:  # noqa: BLE001
            logger.debug("withdrawal state load failed", exc_info=True)
            return
        self._operation_start_equity = _as_float(state.get('operation_start_equity'))
        self._withdrawal_scheduled_at = _as_float(state.get('scheduled_at'))
        self._withdrawal_fired_count = max(0, int(_as_float(state.get('fired_count')) or 0))
        self._withdrawal_target_profit = _as_float(state.get('operation_profit')) or 0.0
        self._withdrawal_start_equity = _as_float(state.get('start_equity'))
        self._withdrawal_last_alert_at = _as_float(state.get('last_alert_at'))
        if self._withdrawal_scheduled_at is not None:
            logger.info(
                "withdrawal reminder restored from disk (operation profit %.2f, %d/%d alerts sent)",
                self._withdrawal_target_profit,
                self._withdrawal_fired_count,
                len(_reminder_offsets()),
            )
    
    def alert_margin_warning(self, margin_level: float):
        """Alert when margin level is low."""
        title = "Margin Warning"
        message = f"Low margin level: {margin_level:.2f}%"
        
        self.send_desktop_notification(title, message)
        self.send_sound_alert(2000, 1000, alert_type='margin_warning')
        self.send_ntfy_notification(
            "⚠️ Margem Baixa!",
            f"🚨 ATENCAO!\n📉 Margem em {margin_level:.2f}%",
            priority="urgent",
            tags=["warning", "rotating_light"]
        )
        
        self._add_to_history({
            'type': 'margin_warning',
            'title': title,
            'message': message,
            'timestamp': self._get_timestamp(),
        })
    
    def alert_negative_margin(self, free_margin: float):
        """Alert when Free Margin is negative (CRITICAL)."""
        title = "🚨 CRITICAL: NEGATIVE MARGIN"
        message = f"Free Margin is NEGATIVE: {format_currency(free_margin)}! Stop Out risk imminent."
        
        self.send_desktop_notification(title, message)
        self.send_sound_alert(3000, 1000, alert_type='negative_margin')
        self.send_ntfy_notification(
            "🚨 MARGIN CALL WARNING",
            f"📉 MARGEM NEGATIVA!\n💣 Free Margin: {format_currency(free_margin)}",
            priority="urgent",
            tags=["skull", "warning"]
        )
        
        self._add_to_history({
            'type': 'negative_margin',
            'title': title,
            'message': message,
            'timestamp': self._get_timestamp(),
        })
        self.last_negative_margin_alert = time.time()
    
    def check_negative_margin(self, free_margin: float | None) -> bool:
        """Check if free margin is negative with transition alerts.

        Alerts on state transitions:
        - When margin transitions from positive to negative (critical alert)
        - When margin transitions from negative to positive (recovery alert)

        A 60-second cooldown between any alert prevents spam when price oscillates near zero.
        Verification is real-time (every call), but alerts are throttled.

        None (unknown reading) is ignored WITHOUT touching the latched state:
        treating missing data as 0.0 fired phantom recovered/negative beeps.
        """
        if free_margin is None:
            return False
        is_negative = free_margin < 0
        current_time = time.time()
        cooldown_seconds = 60.0
        
        time_since_last_alert = current_time - self.last_negative_margin_alert
        cooldown_elapsed = time_since_last_alert >= cooldown_seconds
        
        # Detect state transition
        state_changed = is_negative != self.is_margin_negative
        
        if state_changed and cooldown_elapsed:
            # Update state
            self.is_margin_negative = is_negative
            self.last_negative_margin_alert = current_time
            
            if is_negative:
                # Transition: Positive -> Negative (critical alert)
                self.alert_negative_margin(free_margin)
            else:
                # Transition: Negative -> Positive (recovery alert)
                self._alert_margin_recovered(free_margin)
            
            return True
        
        return False
    
    def _alert_margin_recovered(self, free_margin: float):
        """Alert when Free Margin recovers to positive."""
        title = "✅ MARGIN RECOVERED"
        message = f"Free Margin is positive again: {format_currency(free_margin)}"
        
        self.send_desktop_notification(title, message)
        self.send_sound_alert(1200, 500, alert_type='margin_recovered')
        self.send_ntfy_notification(
            "✅ MARGIN OK",
            f"📈 Margem recuperada!\n💵 Free Margin: {format_currency(free_margin)}",
            priority="high",
            tags=["white_check_mark", "chart_with_upwards_trend"]
        )
        
        self._add_to_history({
            'type': 'margin_recovered',
            'title': title,
            'message': message,
            'timestamp': self._get_timestamp(),
        })
        logger.info(f"Margin recovered to positive: {free_margin}")
    
    def alert_new_position(self, ticket: int, symbol: str, position_type: str, volume: float):
        """Alert when a new position is opened (single)."""
        title = "New Position Opened"
        message = f"Position {ticket}: {position_type} {volume} {symbol}"
        
        self.send_desktop_notification(title, message)
        self.send_sound_alert(800, 300, alert_type='new_position')
        
        self._add_to_history({
            'type': 'new_position',
            'title': title,
            'message': message,
            'timestamp': self._get_timestamp(),
        })
    
    def alert_new_max_profit(self, current_profit: float, previous_max: float):
        """Alert when new maximum profit is reached with debouncing.
        
        Usa buffer com debounce de 3s para acumular extremos intermediários
        e enviar apenas o valor mais recente, descartando notificações desatualizadas.
        """
        buffer = self._profit_extreme_buffer['max']
        debounce = self._profit_extreme_buffer['debounce_seconds']
        now = time.time()
        
        # Atualiza o buffer com o novo extremo
        buffer['value'] = current_profit
        buffer['previous'] = previous_max
        buffer['time'] = now
        
        # Se já existe um timer pendente, ele será redefinido automaticamente
        # quando o debounce expirar (chamado por _flush_extreme_alerts)
        buffer['pending'] = True
        
    def _flush_extreme_alerts(self):
        """Processa o buffer de extremos após o debounce expirar.
        
        Verifica o estado atual antes de enviar para descartar notificações
        já desatualizadas pelo movimento de mercado.
        """
        now = time.time()
        
        # Processa max_profit
        max_buf = self._profit_extreme_buffer['max']
        if max_buf['pending'] and (now - max_buf['time']) >= self._profit_extreme_buffer['debounce_seconds']:
            # Throttle: 5s mínimo entre alertas
            if (now - self._last_max_profit_alert_time) >= 5.0:
                self._last_max_profit_alert_time = now
                max_buf['pending'] = False
                self._send_max_profit_alert(max_buf['value'], max_buf['previous'])
            # Se throttle não venceu, mantém pending para próxima oportunidade
        
        # Processa min_profit
        min_buf = self._profit_extreme_buffer['min']
        if min_buf['pending'] and (now - min_buf['time']) >= self._profit_extreme_buffer['debounce_seconds']:
            if (now - self._last_min_profit_alert_time) >= 5.0:
                self._last_min_profit_alert_time = now
                min_buf['pending'] = False
                self._send_min_profit_alert(min_buf['value'], min_buf['previous'])
    
    def _send_max_profit_alert(self, current_profit: float, previous_max: float):
        """Envia o alerta de máximo lucro com verificação de atualidade."""
        # Verificação de atualidade: o valor ainda é relevante?
        # Se o StateStore tem um valor muito maior, o buffer já está desatualizado
        try:
            from services.state_store import get_state_store
            store = get_state_store()
            stored_max = store.get_profit_data().max_profit
            if stored_max is not None and stored_max > current_profit + 1.0:
                logger.debug(
                    "Skipping stale max profit alert: buffer=%.2f, current=%.2f",
                    current_profit, stored_max
                )
                return
        except Exception:
            pass  # Continua mesmo sem StateStore
        
        title = "🎉 New Maximum Profit!"
        message = f"New record! Profit: {current_profit:.2f} (Previous max: {previous_max:.2f})"
        
        self.send_desktop_notification(title, message)
        self.send_sound_alert(alert_type=SOUND_MAX_PROFIT)
        
        # Throttled ntfy
        now = time.time()
        profit_change = abs(current_profit - self._last_ntfy_max_profit_value)
        time_passed = now - self._last_ntfy_max_profit_time
        
        if time_passed >= self._ntfy_profit_cooldown or profit_change >= self._ntfy_profit_min_change:
            self.send_ntfy_notification(
                "🎉 Max Profit!",
                f"🏆 Novo recorde!\n💵 Lucro: {current_profit:.2f} USD\n📈 Anterior: {previous_max:.2f} USD",
                priority="default",
                tags=["trophy", "chart_with_upwards_trend"]
            )
            self._last_ntfy_max_profit_time = now
            self._last_ntfy_max_profit_value = current_profit
        
        self._add_to_history({
            'type': 'new_max_profit',
            'title': title,
            'message': message,
            'timestamp': self._get_timestamp(),
        })
    
    def alert_new_min_profit(self, current_profit: float, previous_min: float):
        """Alert when new minimum profit (maximum loss) is reached with debouncing.
        
        Usa buffer com debounce de 3s para acumular extremos intermediários
        e enviar apenas o valor mais recente, descartando notificações desatualizadas.
        """
        buffer = self._profit_extreme_buffer['min']
        debounce = self._profit_extreme_buffer['debounce_seconds']
        now = time.time()
        
        # Atualiza o buffer com o novo extremo
        buffer['value'] = current_profit
        buffer['previous'] = previous_min
        buffer['time'] = now
        
        # Se já existe um timer pendente, ele será redefinido automaticamente
        # quando o debounce expirar (chamado por _flush_extreme_alerts)
        buffer['pending'] = True
    
    def _send_min_profit_alert(self, current_profit: float, previous_min: float):
        """Envia o alerta de mínimo lucro com verificação de atualidade."""
        # Verificação de atualidade: o valor ainda é relevante?
        try:
            from services.state_store import get_state_store
            store = get_state_store()
            stored_min = store.get_profit_data().min_profit
            if stored_min is not None and stored_min < current_profit - 1.0:
                logger.debug(
                    "Skipping stale min profit alert: buffer=%.2f, current=%.2f",
                    current_profit, stored_min
                )
                return
        except Exception:
            pass  # Continua mesmo sem StateStore
        
        title = "⚠️ New Minimum Profit (Max Loss)"
        message = f"New record loss! Profit: {current_profit:.2f} (Previous min: {previous_min:.2f})"
        
        self.send_desktop_notification(title, message)
        self.send_sound_alert(alert_type=SOUND_MIN_PROFIT)
        
        # Throttled ntfy
        now = time.time()
        profit_change = abs(current_profit - self._last_ntfy_min_profit_value)
        time_passed = now - self._last_ntfy_min_profit_time
        
        if time_passed >= self._ntfy_profit_cooldown or profit_change >= self._ntfy_profit_min_change:
            self.send_ntfy_notification(
                "⚠️ Min Profit!",
                f"📉 Novo minimo!\n💸 Lucro: {current_profit:.2f} USD\n⬇️ Anterior: {previous_min:.2f} USD",
                priority="high",
                tags=["chart_with_downwards_trend", "warning"]
            )
            self._last_ntfy_min_profit_time = now
            self._last_ntfy_min_profit_value = current_profit
        
        self._add_to_history({
            'type': 'new_min_profit',
            'title': title,
            'message': message,
            'timestamp': self._get_timestamp(),
        })
    
    def alert_profit_cross_zero(self, current_profit: float, direction: str = "up") -> None:
        """Alert when profit crosses from negative to positive or vice versa."""
        # Truthfulness guard: never announce a crossing that the number does
        # not support. Zero is neither "turned red" nor "turned green".
        if direction == "up" and not current_profit > 0:
            return
        if direction == "down" and not current_profit < 0:
            return
        if direction == "up":
            title = "🚀 Profit Turned Green!"
            message = f"Global profit crossed 0.00! Current: {format_currency(current_profit)}"
            alert_sound = SOUND_CROSS_ZERO_UP
            alert_type = 'profit_cross_zero_up'
            ntfy_title = "🚀 Lucro Positivo!"
            ntfy_msg = f"🟢 Profit voltou ao verde!\n💵 Atual: {current_profit:.2f} USD"
            ntfy_priority = "high"
            ntfy_tags = ["rocket", "green_circle"]
        else:
            title = "⚠️ Profit Turned Red!"
            message = f"Global profit dropped below zero! Current: {format_currency(current_profit)}"
            alert_sound = SOUND_CROSS_ZERO_DOWN
            alert_type = 'profit_cross_zero_down'
            ntfy_title = "📉 Lucro Negativo"
            ntfy_msg = f"🔴 Profit caiu abaixo de zero\n💸 Atual: {current_profit:.2f} USD"
            ntfy_priority = "default"
            ntfy_tags = ["warning", "red_circle"]
        
        self.send_desktop_notification(title, message)
        self.send_sound_alert(alert_type=alert_sound)
        self.send_ntfy_notification(ntfy_title, ntfy_msg, priority=ntfy_priority, tags=ntfy_tags)
        
        self._add_to_history({
            'type': alert_type,
            'title': title,
            'message': message,
            'profit': current_profit,
            'timestamp': self._get_timestamp(),
        })
    
    def alert_tp_hit(self, ticket: int, symbol: str, profit: float):
        """Alert when a Take Profit is hit."""
        title = "🎯 Take Profit Hit!"
        message = f"Trade {ticket} ({symbol}) closed with profit: {profit:.2f}"

        self.send_desktop_notification(title, message)
        self.send_sound_alert(alert_type=SOUND_TP_HIT)
        self.send_ntfy_notification(
            "🎉 TP Hit!",
            f"🎯 Take Profit executado!\n📈 {symbol}\n💵 Lucro: ${profit:.2f}",
            priority="high",
            tags=["dart", "moneybag"]
        )

        self._add_to_history({
            'type': 'tp_hit',
            'title': title,
            'message': message,
            'profit': profit,
            'symbol': symbol,
            'timestamp': self._get_timestamp(),
        })

    def alert_sl_hit(self, ticket: int, symbol: str, profit: float):
        """Alert when a Stop Loss is hit (any close at a loss: SL, stop-out, automation)."""
        title = "🛑 Stop Loss Hit!"
        message = f"Trade {ticket} ({symbol}) closed with loss: {profit:.2f}"

        self.send_desktop_notification(title, message)
        self.send_sound_alert(alert_type=SOUND_SL_HIT)
        self.send_ntfy_notification(
            "🛑 SL Hit!",
            f"🛑 Stop Loss executado!\n📉 {symbol}\n💸 Resultado: ${profit:.2f}",
            priority="high",
            tags=["octagonal_sign", "chart_with_downwards_trend"]
        )

        self._add_to_history({
            'type': 'sl_hit',
            'title': title,
            'message': message,
            'profit': profit,
            'symbol': symbol,
            'timestamp': self._get_timestamp(),
        })
    
    def alert_economic_event(self, event_title: str, message: str, is_urgent: bool = False):
        """Alert for high-impact economic events."""
        title = "🚨 URGENT: High Impact Event" if is_urgent else "📅 Economic Calendar Alert"
        
        if is_urgent:
            priority = "urgent"
            tags = ["rotating_light", "chart_with_downwards_trend"]
        else:
            priority = "high"
            tags = ["calendar", "chart_with_upwards_trend"]
        
        self.send_desktop_notification(title, message)
        self.send_ntfy_notification(title, message, priority=priority, tags=tags)
        
        self._add_to_history({
            'type': 'economic_event',
            'title': title,
            'message': message,
            'timestamp': self._get_timestamp(),
        })
    
    # =========================================================================
    # Account Monitoring Methods
    # =========================================================================
    
    # Hysteresis band: enter the warning zone below the threshold, leave it
    # only clearly above. Without this, margin hovering at the line re-entered
    # every poll and beeped with no new information.
    _MARGIN_WARNING_EXIT_OFFSET = 10.0

    def check_margin_warning(self, margin_level: float | None, *, positions_open: bool = True) -> bool:
        """Alert only when margin enters the warning zone, not on every poll.

        - None (unknown reading) is ignored without touching the latch.
        - margin_level <= 0 with open positions is a transient bad read: ignored.
        - margin_level <= 0 flat is "no risk": clears the latch, no alert.
        - Hysteresis: re-alert only after the level recovers above
          threshold + offset and dips back under.
        """
        if margin_level is None:
            return False
        if margin_level <= 0:
            if not positions_open:
                self._margin_warning_active = False
            return False
        warning = margin_level < self.margin_warning_threshold
        if warning and not getattr(self, '_margin_warning_active', False):
            self._margin_warning_active = True
            self.alert_margin_warning(margin_level)
            return True
        if not warning and margin_level > self.margin_warning_threshold + self._MARGIN_WARNING_EXIT_OFFSET:
            self._margin_warning_active = False
        return False
    
    def _ensure_position_alert_state(self) -> None:
        """A service rebuilt without __init__ (tests) still gets the defaults."""
        for attr, default in (
            ("_new_position_alert_until", 0.0),
            ("_day_consecutive_losses", 0),
            ("_last_day_profit_at_flat", None),
            ("_operation_start_equity", None),
            ("_withdrawal_scheduled_at", None),
            ("_withdrawal_fired_count", 0),
            ("_withdrawal_target_profit", 0.0),
            ("_withdrawal_start_equity", None),
            ("_withdrawal_last_alert_at", None),
        ):
            if not hasattr(self, attr):
                setattr(self, attr, default)

    def check_new_positions(
        self,
        current_position_count: int,
        positions_df,
        *,
        closed_profit: Optional[float] = None,
        closed_count: Optional[int] = None,
        day_profit: Optional[float] = None,
        day_trades: Optional[int] = None,
        equity: Optional[float] = None,
        operation_profit: Optional[float] = None,
    ):
        """Detect new positions and the transition from open to flat.

        Parameters
        ----------
        day_profit : float | None
            Lucro total realizado do dia corrente (já encerradas posições).
        day_trades : int | None
            Número de trades encerrados no mesmo período day_profit.
        equity : float | None
            Equity da leitura atual. É a base do resultado da operação: a equity
            vista na abertura é gravada e comparada com a equity já flat.
        operation_profit : float | None
            Resultado da operação já apurado pelo chamador; sobrepõe o cálculo
            por equity quando informado.
        """
        self._ensure_position_alert_state()
        previous_count = self.last_position_count
        if previous_count is None:
            self.last_position_count = current_position_count
            # Worker subiu com posições abertas: não haverá transição flat->open,
            # então a primeira equity vista vira a âncora da operação.
            if current_position_count > 0:
                self._anchor_operation_equity(equity)
            return
        
        # 1) Transição flat -> open: grava a equity de referência da operação.
        # Notificação de nova posição APENAS quando sai de flat (0 posições) para open.
        # Em estado open, novas posições adicionais NÃO geram notificação.
        now = time.time()
        if previous_count == 0 and current_position_count > 0:
            # flat -> open: única transição que gera alerta de nova posição
            self._anchor_operation_equity(equity)
            if now >= self._new_position_alert_until and positions_df is not None and not positions_df.empty:
                self._new_position_alert_until = now + 60.0
                row = positions_df.tail(1).iloc[0]
                self.alert_new_position(
                    int(row['ticket']),
                    row['symbol'],
                    row['type'],
                    row['volume'],
                )
        elif current_position_count > 0 and self._operation_start_equity is None:
            # Operação já aberta sem âncora (ex.: restart no meio): adota a
            # primeira leitura como referência em vez de ficar sem base.
            self._anchor_operation_equity(equity)
        elif current_position_count > 0 and self._operation_start_equity is None:
            # Operação já aberta sem âncora (ex.: restart no meio): adota a
            # primeira leitura como referência em vez de ficar sem base.
            self._anchor_operation_equity(equity)
        
        # 2) perda seguida no dia: APENAS na transição open→flat (não em toda
        # poll enquanto flat — o loop roda a cada 1s e incrementaria o contador
        # 40+ vezes, disparando alert_consecutive_losses em loop).
        if previous_count > 0 and current_position_count == 0:
            dropped = (closed_profit is not None and closed_profit < 0) or (
                closed_profit is None and day_profit is not None
                and self._last_day_profit_at_flat is not None
                and day_profit < self._last_day_profit_at_flat)
            if dropped:
                self._day_consecutive_losses += 1
            elif closed_profit is not None and closed_profit >= 0:
                self._day_consecutive_losses = 0
            if day_profit is not None:
                self._last_day_profit_at_flat = day_profit
            if self._day_consecutive_losses >= 2:
                self.alert_consecutive_losses(streak=self._day_consecutive_losses,
                                              day_profit=day_profit if day_profit is not None else 0.0)
        
        # 3) pós-closing: alert all positions closed (já existente), mas agora com day_profit
        if previous_count > 0 and current_position_count == 0:
            total = int(closed_count) if closed_count else previous_count
            profit = float(closed_profit or 0.0)
            # Resultado da operação por equity (equity flat − equity na abertura).
            # None quando não há base: aí o lembrete usa o resultado do journal.
            result = self._operation_result(equity, operation_profit)
            if day_profit is None and day_trades is None and result is None:
                self.alert_all_positions_closed(total, profit)
            else:
                self.alert_all_positions_closed(
                    total, profit,
                    day_profit=day_profit, day_trades=day_trades,
                    operation_profit=result,
                )
            self._release_operation_equity()
        
        self.last_position_count = current_position_count
    
    def check_financial_alerts(self, current_profit: Optional[float], account_equity: Optional[float]):
        """Check financial alerts without treating unknown readings as zero."""
        current_profit = _as_float(current_profit)
        if current_profit is None or not math.isfinite(current_profit):
            return

        account_equity = _as_float(account_equity)
        equity_known = (
            account_equity is not None
            and math.isfinite(account_equity)
            and account_equity > 0
        )
        config = self.data_storage.load_alerts_config()
        financial_alerts = config.get('financial_alerts', [])
        
        for alert in financial_alerts:
            if not alert.get('enabled', True):
                continue
            
            alert_id = alert.get('id')
            alert_type = alert.get('type')
            if alert_type in {'profit_pct', 'loss_pct'} and not equity_known:
                continue

            threshold_value = _as_float(alert.get('value', 0))
            if threshold_value is None or not math.isfinite(threshold_value):
                continue
            
            triggered = False
            
            if alert_type == 'profit_pct':
                threshold = account_equity * (threshold_value / 100)
                triggered = current_profit >= threshold
            elif alert_type == 'loss_pct':
                threshold = account_equity * (threshold_value / 100)
                triggered = current_profit <= -abs(threshold)
            elif alert_type == 'profit':
                threshold = abs(threshold_value)
                triggered = current_profit >= threshold
            elif alert_type == 'loss':
                if threshold_value < 0:
                    threshold = threshold_value
                else:
                    threshold = -abs(threshold_value)
                triggered = current_profit <= threshold
            
            if triggered and alert_id not in self.triggered_financial_alerts:
                self.triggered_financial_alerts.add(alert_id)
                self._trigger_financial_alert(alert, current_profit, account_equity)
            elif not triggered and alert_id in self.triggered_financial_alerts:
                self.triggered_financial_alerts.discard(alert_id)
    
    def _trigger_financial_alert(self, alert: Dict, current_profit: float, account_equity: float):
        """Trigger a financial alert."""
        alert_type = alert.get('type')
        threshold_value = _as_float(alert.get('value', 0))
        sound_config = alert.get('sound', {})
        
        if alert_type == 'profit':
            title = "💰 Profit Target Reached"
            message = f"Profit reached {current_profit:.2f} (Target: {abs(threshold_value):.2f})"
            sound_type = 'profit_threshold'
        elif alert_type == 'loss':
            display_threshold = threshold_value if threshold_value < 0 else -abs(threshold_value)
            title = "📉 Loss Threshold Reached"
            message = f"Loss reached {current_profit:.2f} (Threshold: {display_threshold:.2f})"
            sound_type = 'loss_threshold'
        elif alert_type == 'profit_pct':
            threshold_amount = account_equity * (threshold_value / 100)
            title = "💰 Profit Target (% Account) Reached"
            message = f"Profit reached {current_profit:.2f} ({threshold_value:.1f}% of account = {threshold_amount:.2f})"
            sound_type = 'profit_threshold'
        elif alert_type == 'loss_pct':
            threshold_amount = account_equity * (threshold_value / 100)
            title = "📉 Loss Threshold (% Account) Reached"
            message = f"Loss reached {current_profit:.2f} ({threshold_value:.1f}% of account = {threshold_amount:.2f})"
            sound_type = 'loss_threshold'
        else:
            title = "Alert"
            message = f"Alert triggered: {current_profit:.2f}"
            sound_type = 'profit_threshold'
        
        self.send_desktop_notification(title, message)
        
        if sound_config.get('frequency') and sound_config.get('duration'):
            self.send_sound_alert(
                frequency=sound_config.get('frequency', 1000),
                duration=sound_config.get('duration', 500),
                alert_type=sound_type
            )
        else:
            self.send_sound_alert(alert_type=sound_type)
        
        self._add_to_history({
            'type': 'financial_alert',
            'alert_type': alert_type,
            'title': title,
            'message': message,
            'timestamp': self._get_timestamp(),
        })
    
    # =========================================================================
    # Alert Management Methods
    # =========================================================================
    
    def add_alert(self, alert_type: str, message: str, data: Optional[Dict] = None):
        """Add a generic alert to history."""
        alert = {
            'type': alert_type,
            'title': alert_type.replace('_', ' ').title(),
            'message': message,
            'timestamp': self._get_timestamp(),
        }
        if data:
            alert.update(data)
        self._add_to_history(alert)
    
    def get_alert_history(self, limit: int = 200) -> list:
        """Get the newest persisted alert events in chronological order."""
        # Reload on every API read so alerts created by worker threads or a
        # previous runtime instance are visible immediately after persistence.
        persisted = self.data_storage.load_alert_history()
        with self._history_lock:
            # The persisted file is authoritative, including an intentionally
            # empty file after the operator clears the history.
            self.alert_history = persisted
            return list(self.alert_history[-max(1, min(int(limit), 1000)):])
    
    def clear_alert_history(self):
        """Clear alert history."""
        self.alert_history = []
        self.data_storage.clear_alert_history()
        logger.info("Alert history cleared")
    
    def disable_all_financial_alerts(self):
        """Disable all financial alerts."""
        self.data_storage.disable_all_financial_alerts()
        self.triggered_financial_alerts.clear()
        logger.info("All financial alerts disabled")
    
    def clear_all_financial_alerts(self):
        """Remove all financial alerts."""
        self.data_storage.clear_all_financial_alerts()
        self.triggered_financial_alerts.clear()
        logger.info("All financial alerts cleared")
    
    def get_financial_alerts(self) -> List[Dict]:
        """Get all configured financial alerts."""
        config = self.data_storage.load_alerts_config()
        return config.get('financial_alerts', [])
    
    def add_financial_alert(self, alert_type: str, value: float, sound_config: Dict) -> str:
        """Add a new financial alert."""
        return self.data_storage.add_financial_alert(alert_type, value, sound_config)
    
    def remove_financial_alert(self, alert_id: str):
        """Remove a financial alert."""
        self.data_storage.remove_financial_alert(alert_id)
        self.triggered_financial_alerts.discard(alert_id)
    
    def update_financial_alert(self, alert_id: str, updates: Dict):
        """Update a financial alert."""
        self.data_storage.update_financial_alert(alert_id, updates)
    
    # =========================================================================
    # Settings Management
    # =========================================================================
    
    def set_margin_warning_threshold(self, threshold: float):
        """Set margin warning threshold."""
        self.margin_warning_threshold = threshold
    
    def load_config(self):
        """Load alerts configuration from storage."""
        config = self.data_storage.load_alerts_config()
        # Configuration is accessed via data_storage when needed
    
    def update_sound_settings(self, alert_type: str, sound_config: Dict):
        """Update sound settings for a specific alert type."""
        config = self.data_storage.load_alerts_config()
        if 'sound_settings' not in config:
            config['sound_settings'] = {}
        if alert_type not in config['sound_settings']:
            config['sound_settings'][alert_type] = {}
        config['sound_settings'][alert_type].update(sound_config)
        self.data_storage.save_alerts_config(config)
    
    def get_sound_settings(self) -> Dict:
        """Get all sound settings."""
        config = self.data_storage.load_alerts_config()
        return config.get('sound_settings', {})
    
    def check_notification_status(self) -> Dict[str, Any]:
        """Check the status of notification providers."""
        return {
            'enabled': self.enable_desktop,
            'plyer_available': self._desktop.is_available(),
            'powershell_available': self._desktop.is_available(),
            'platform': self._desktop._system,
            'primary_method': "PowerShell (Windows native toast)" if self._desktop._system == "Windows" else "plyer",
            'recommendations': []
        }
    
    # =========================================================================
    # Private Helper Methods
    # =========================================================================
    
    def _add_to_history(self, alert: Dict):
        """Add an event, persist it atomically, and retain recent history."""
        with self._history_lock:
            self.alert_history.append(alert)
            self.alert_history = self.alert_history[-200:]
            self.data_storage.save_alert_history(self.alert_history, max_items=200)
    
    def _get_timestamp(self) -> str:
        """Get current timestamp as string (NY time)."""
        from core.time_service import TimeService
        return TimeService.get_ny_time_from_mt5().strftime("%Y-%m-%d %H:%M:%S")
