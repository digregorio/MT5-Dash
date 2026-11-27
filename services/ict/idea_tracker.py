"""Live trade ideas: creation from setups, M5-driven lifecycle, feed alerts and desktop notifications.

One idea per trade: a new setup that overlaps an idea still being tracked (same instrument,
direction and zone area, on any timeframe) is recorded as a confluence of that idea. The
historical replay (``services.ict.backfill``) applies the same rule, so the calibration is
trained on ideas produced exactly like the live ones.

What reaches the desktop (``IctNotifier``):

* armada      - eligible ideas whose MSS is on one of the last bars (never stale setups found
                after a restart);
* na_zona     - eligible ideas: price reached the zone, wait for the M5 confirmation;
* confirmada  - eligible ideas: the entry;
* alvo / stop / tempo - only for ideas whose confirmation was notified;
* cancellations - only when the zone arrival or the confirmation was notified.

Eligible = expected R from a ranking-validated calibration model >= ``ICT_NOTIFY_MIN_EXP_R``.
Until validated, tier is descriptive; notification budgets and other protections still apply.
"""
from __future__ import annotations

import logging
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional
from urllib.parse import quote

import config
from services.ict import calibration, ideas
from services.ict.ideas import fmt_price

logger = logging.getLogger("ict_ideas")

ALERT_TYPE = {"armada": "IDEA_ARMED", "na_zona": "IDEA_IN_ZONE", "confirmada": "IDEA_CONFIRMED", "alvo": "IDEA_TARGET",
              "stop": "IDEA_STOP", "tempo": "IDEA_TIMEOUT", "expirada": "IDEA_CANCELLED", "invalidada": "IDEA_CANCELLED",
              "descartada": "IDEA_CANCELLED", "sem_m5": "IDEA_CANCELLED"}
SEVERITY = {"IDEA_ARMED": "info", "IDEA_IN_ZONE": "warning", "IDEA_CONFIRMED": "high", "IDEA_TARGET": "info", "IDEA_STOP": "info",
            "IDEA_TIMEOUT": "info", "IDEA_CANCELLED": "info"}
NOTIFY_KIND = {"armada": "armed", "na_zona": "in_zone", "confirmada": "confirmed", "alvo": "target", "stop": "stop", "tempo": "timeout"}
DIRECTION = {"long": "COMPRA", "short": "VENDA"}

RecordAlert = Callable[[str, dict[str, Any], str, list[str], dict[str, Any]], None]
CommitEvent = Callable[[dict[str, Any], dict[str, Any]], bool]


def delivery_mode(event: dict[str, Any], now: Optional[datetime], timeframe: str) -> str:
    """`live` (transição recente, acionável) ou `catch_up` (histórico recuperado).

    `catch_up` nunca gera push acionável — só registro. O limiar é o maior
    entre `ICT_CATCHUP_MINUTES` e 2x a duração do TF da ideia.
    """
    occurred = ideas._dt((event or {}).get("at"))
    if now is None or occurred is None:
        return "live"
    ref = now
    if getattr(ref, "tzinfo", None) is not None and occurred.tzinfo is None:
        ref = ref.replace(tzinfo=None)
    age_minutes = (ref - occurred).total_seconds() / 60.0
    threshold = max(int(getattr(config, "ICT_CATCHUP_MINUTES", 360)), 2 * ideas.TF_MINUTES.get(str(timeframe or ""), 15))
    return "catch_up" if age_minutes > threshold else "live"


def _digest(idea: dict[str, Any]) -> tuple:
    trade = idea.get("trade") or {}
    limit = idea.get("limit_trade") or {}
    window = idea.get("window") or {}
    return (idea.get("state"), idea.get("tracking"), len(idea.get("events") or []), limit.get("status"), trade.get("status"),
            trade.get("mfe_r"), trade.get("mae_r"), limit.get("mfe_r"), limit.get("mae_r"), len(idea.get("confluent") or []),
            window.get("remaining_minutes"), tuple(idea.get("notified") or []))


def is_fresh(setup: dict[str, Any], timeframe: str, bars: int = 2) -> bool:
    """MSS on one of the last ``bars`` closed bars: the setup was born now, not found after a restart."""
    mss, last = ideas._dt(setup.get("created_bar_time")), ideas._dt(setup.get("detected_bar_time"))
    if mss is None or last is None:
        return False
    return last - mss <= timedelta(minutes=ideas.TF_MINUTES.get(timeframe, 15) * bars)


class IdeaTracker:
    def __init__(self, store: Any, notifier: Any, record_alert: RecordAlert, *, min_score: Optional[int] = None,
                 notify_score: Optional[int] = None, notify_exp_r: Optional[float] = None, min_rr_confirmed: Optional[float] = None,
                 protections: Optional[Any] = None, commit_event: Optional[CommitEvent] = None) -> None:
        self.store = store
        self.notifier = notifier
        self.record_alert = record_alert
        # When set (production worker), idea+alert+outbox persist in ONE
        # transaction before any external push. May be None (tests): the
        # legacy notify-then-record path is used instead.
        self.commit_event = commit_event
        # Mute suppresses alerts/push, never durable idea lifecycle progress.
        self.protections = protections
        self.min_score = int(config.ICT_IDEA_MIN_SCORE if min_score is None else min_score)
        self.notify_score = int(config.ICT_NOTIFY_MIN_SCORE if notify_score is None else notify_score)
        self.notify_exp_r = float(config.ICT_NOTIFY_MIN_EXP_R if notify_exp_r is None else notify_exp_r)
        self.min_rr_confirmed = float(config.ICT_MIN_RR_CONFIRMED if min_rr_confirmed is None else min_rr_confirmed)
        self.server_offset: float = float(config.MT5_SERVER_UTC_OFFSET_HOURS)
        self.active: dict[str, dict[str, Any]] = {}
        self.known_setups: set[str] = set()
        self.models: dict[str, Any] = {}
        self.model: Optional[dict[str, Any]] = None
        self.stats = {"created": 0, "attached": 0, "events": 0, "notified": 0}
        self.reload()

    # -------------------------------------------------------------- state
    def reload(self) -> None:
        self.active = {i["idea_id"]: i for i in self.store.list_ideas(source="live", tracking=True, limit=10000)}
        self.known_setups = self.store.known_setup_ids("live")
        self.set_models(self.store.get_value("ict_calibration_models") or {})

    def set_models(self, models: dict[str, Any]) -> None:
        self.models = models or {}
        self.model = calibration.best_model(self.models)
        changed = []
        for idea in self.active.values():
            idea["probability"] = calibration.predict(self.model, idea)
            eligible = self.eligible(idea)
            if eligible != idea.get("eligible"):
                idea["eligible"] = eligible
                changed.append(idea)
        if changed:
            self.store.upsert_ideas(changed)

    def symbols_to_watch(self) -> set[str]:
        return {i["symbol"] for i in self.active.values()}

    def summary(self) -> dict[str, Any]:
        by_state: dict[str, int] = {}
        for idea in self.active.values():
            by_state[idea["state"]] = by_state.get(idea["state"], 0) + 1
        model = self.model or {}
        return {"tracking": len(self.active), "by_state": by_state, "symbols": len(self.symbols_to_watch()), **self.stats,
                "outbox": self.store.outbox_summary(),
                "model": {"kind": model.get("kind"), "ship": bool(model.get("ship")), "trained_at": model.get("trained_at"),
                          "n": model.get("n"), "skill": (model.get("validation") or {}).get("skill"), "reason": model.get("reason")}}

    def eligible(self, idea: dict[str, Any]) -> bool:
        """Use validated net expected R (legacy predictions may only expose gross).

        When no model is gate-ready, fall back to the configured score
        threshold (ICT_NOTIFY_MIN_SCORE): below it the idea is ineligible
        and must not notify. This matches README/UI promise (A/A+ only).
        """
        prob = idea.get("probability") or {}
        if prob.get("source") == "model" and prob.get("gate_ready") and prob.get("exp_r") is not None:
            expected = prob.get("exp_r_net")
            return float(prob["exp_r"] if expected is None else expected) >= self.notify_exp_r
        try:
            return float(idea.get("score") or 0) >= float(self.notify_score)
        except (TypeError, ValueError):
            return False

    # ----------------------------------------------------------- creation
    def on_setups(self, symbol: str, canonical: str, timeframe: str, setups: list[dict[str, Any]]) -> dict[str, int]:
        created = attached = 0
        seen_in_batch: set[str] = set()
        for setup in sorted(setups, key=lambda s: int(s.get("score") or 0), reverse=True):
            sid = str(setup.get("setup_id") or "")
            if not sid or sid in self.known_setups or sid in seen_in_batch or int(setup.get("score") or 0) < self.min_score or setup.get("suppressed"):
                continue
            seen_in_batch.add(sid)
            setup = {**setup, "broker_symbol": symbol, "canonical_symbol": canonical}
            detected_at = ideas.bar_close(setup.get("detected_bar_time"), timeframe)
            host = next((i for i in self.active.values() if ideas.overlaps(i, setup)), None)
            # `known_setups` só avança DEPOIS da persistência: uma falha de
            # escrita não pode consumir o setup (forense R7).
            if host is not None:
                updated = deepcopy(host)
                if ideas.attach(updated, setup, detected_at):
                    updated["eligible"] = self.eligible(updated)
                    self.store.upsert_ideas([updated])
                    host.clear()
                    host.update(updated)
                    attached += 1
                self.known_setups.add(sid)
                continue
            idea = ideas.idea_from_setup(setup, detected_at=detected_at)
            idea["probability"] = calibration.predict(self.model, idea)
            idea["eligible"] = self.eligible(idea)
            idea["fresh"] = is_fresh(setup, timeframe)
            self.active[idea["idea_id"]] = idea
            try:
                if not self._publish(idea, idea["events"][0]):
                    self.active.pop(idea["idea_id"], None)
                    continue
                if self.commit_event is None:
                    self.store.upsert_ideas([idea])
            except Exception:
                self.active.pop(idea["idea_id"], None)
                raise
            self.known_setups.add(sid)
            created += 1
        self.stats["created"] += created
        self.stats["attached"] += attached
        return {"created": created, "attached": attached}

    # ---------------------------------------------------------- lifecycle
    def evaluate_symbol(self, symbol: str, now: Optional[datetime]) -> int:
        """Recompute every tracked idea of ``symbol`` from the cached closed bars. Returns new events.

        P0-01: transactional path commits idea + ALL new event alerts/outboxes
        atomically per idea, so a failure mid-batch cannot persist events
        without their alert/outbox records (which would replay as 'seen').
        On reload, only committed events are seen; uncommitted transitions are
        recomputed from the previous durable snapshot.
        """
        count = 0
        for idea in [i for i in self.active.values() if i["symbol"] == symbol]:
            snapshot = deepcopy(idea)
            committed = False
            detected = ideas._dt(idea.get("detected_at"))
            if detected is None:
                idea["tracking"] = False
            else:
                before = _digest(idea)
                tf_bars = self.store.list_bars_since(symbol, idea["timeframe"], idea["detected_at"])
                m5_bars = self.store.list_bars_since(symbol, "M5", ideas._iso(detected - timedelta(hours=4)))
                lifecycle = ideas.evaluate(idea, tf_bars, m5_bars, min_rr_confirmed=self.min_rr_confirmed, now=now)
                new_events = ideas.apply(idea, lifecycle)
                if self.commit_event is not None and new_events:
                    try:
                        committed = self._commit_batch(idea, new_events, now=now)
                    except Exception:
                        # Preparation (including dependency reads and text
                        # generation) is pre-commit too. Only post-commit
                        # delivery errors are consumed inside _commit_batch.
                        idea.clear()
                        idea.update(snapshot)
                        raise
                    if not committed:
                        # Roll back in-memory events: they were NOT durably
                        # committed, so they must not mark as seen.
                        idea.clear()
                        idea.update(snapshot)
                        continue
                else:
                    for event in new_events:
                        self._publish(idea, event, now=now)
                count += len(new_events)
                if _digest(idea) == before:
                    continue
            if not committed:
                try:
                    self.store.upsert_ideas([idea])
                except Exception:
                    idea.clear()
                    idea.update(snapshot)
                    raise
            if not idea.get("tracking"):
                self.active.pop(idea["idea_id"], None)
        self.stats["events"] += count
        return count

    # ------------------------------------------------------ atomic batch commit
    def _commit_batch(self, idea: dict[str, Any], new_events: list[dict[str, Any]], *, now: Optional[datetime] = None) -> bool:
        """Commit idea + all new events' alerts/outboxes in ONE store transaction.

        The store is asked to persist the idea and every alert/outbox before
        any external push. May be None (tests): the legacy notify-then-record path is used instead.
        """
        canonical = idea.get("canonical_symbol") or idea["symbol"]
        muted = self.protections is not None and self.protections.is_muted(canonical, idea["timeframe"])
        pairs: list[tuple[dict[str, Any], dict[str, Any]]] = []  # (alert, outbox)
        zone = idea.get("zone") or {}
        anticipated = deepcopy(idea)
        intentions = getattr(self.store, "pending_notification_states", None)
        if intentions is not None:
            anticipated["notified"] = list(set(anticipated.get("notified") or []) | intentions(idea["idea_id"]))
        for event in ([] if muted else new_events):
            state = event.get("state")
            kind = ALERT_TYPE.get(state)
            if kind is None:
                continue
            transition_key = f"{state}|{event.get('at')}"
            mode = delivery_mode(event, now, idea["timeframe"])
            title, lines = self.texts(idea, state, event)
            message = f"{title} · {lines[0]}" if lines else title
            explanation = [event.get("text") or ""] + list(idea.get("confluences") or [])[:8]
            occurred_at = event.get("at")
            observed_at = ideas._iso(now) if now is not None else occurred_at
            extra = {"idea_id": idea["idea_id"], "state": state, "pushed": None, "severity": SEVERITY[kind],
                     "event_at": occurred_at, "mode": mode, "occurred_at": occurred_at,
                     "detected_at": idea.get("detected_at"), "observed_at": observed_at}
            alert_key = f"{idea['symbol']}|{idea['timeframe']}|{idea['idea_id']}|{transition_key}"
            alert = {"alert_key": alert_key, "type": kind, "severity": SEVERITY[kind], "symbol": idea["symbol"],
                     "canonical_symbol": canonical, "timeframe": idea["timeframe"], "zone_id": zone.get("zone_id"),
                     "score": idea.get("score"), "message": message, "explanation": explanation, **extra}
            outbox = {"id": f"{idea['idea_id']}:{transition_key}", "idea_id": idea["idea_id"],
                      "transition_key": transition_key, "state": state, "mode": mode, "status": "pending", "pushed": None,
                      "notify": mode == "live" and self._should_notify(anticipated, state)}
            if outbox["notify"]:
                anticipated.setdefault("notified", []).append(state)
            pairs.append((alert, outbox))
        commit_batch = getattr(self.store, "commit_idea_batch", None) or getattr(self.store, "commit_idea_event", None)
        if commit_batch is None:
            return False
        try:
            if len(pairs) == 1 and len(new_events) == 1:
                alert, outbox = pairs[0]
                committed = bool(self.commit_event(idea, {"kind": alert["type"], "message": alert["message"],
                    "explanation": alert["explanation"], "extra": {k: v for k, v in alert.items() if k not in ("alert_key", "type", "severity", "symbol", "canonical_symbol", "timeframe", "zone_id", "score", "message", "explanation")}, "alert": alert, "outbox": outbox}))
            elif hasattr(self.store, "commit_idea_batch"):
                committed = bool(self.store.commit_idea_batch(idea, pairs))
            else:
                # A single-event callback cannot make a multi-event batch atomic.
                return False
        except Exception as exc:  # noqa: BLE001 - persistence failure must not push
            logger.warning("idea event batch commit failed for %s: %s", idea["idea_id"], exc)
            return False
        if not committed:
            logger.warning("idea event batch not committed (no push) for %s", idea["idea_id"])
            return False
        by_key = {f"{e.get('state')}|{e.get('at')}": e for e in new_events}
        for _, outbox in pairs:
            try:
                self._deliver_pending(idea, outbox, by_key[outbox["transition_key"]], now=now)
            except Exception:  # noqa: BLE001 - persistence succeeded; retry after lease
                logger.warning("post-commit delivery bookkeeping failed for %s", idea["idea_id"], exc_info=True)
        return True

    def _deliver_pending(self, idea: dict[str, Any], outbox: dict[str, Any], event: dict[str, Any], *, now: Optional[datetime]) -> None:
        """Delivery failures never undo a committed lifecycle or consume its retry."""
        claim = getattr(self.store, "claim_outbox", None)
        update = getattr(self.store, "update_outbox", None)
        if claim is None or update is None:
            return
        key = outbox["transition_key"]
        claimed = claim(idea["idea_id"], key)
        if claimed is None:
            return
        token = claimed["claim_token"]
        durable = self.store.get_idea(idea["idea_id"]) or {}
        idea["notified"] = list(dict.fromkeys([*(idea.get("notified") or []), *(durable.get("notified") or [])]))
        state = outbox["state"]
        canonical = idea.get("canonical_symbol") or idea["symbol"]
        muted = self.protections is not None and self.protections.is_muted(canonical, idea["timeframe"])
        if muted or outbox.get("mode") == "catch_up" or delivery_mode(event, now, idea["timeframe"]) == "catch_up" or not outbox.get("notify", self._should_notify(idea, state)):
            update(idea["idea_id"], key, "recorded", False, claim_token=token)
            return
        if not self._should_notify(idea, state):
            # An outcome can wait for its still-pending confirmation delivery.
            update(idea["idea_id"], key, "pending", False, claim_token=token)
            return
        try:
            title, lines = self.texts(idea, state, event)
            result = self.notifier.notify(NOTIFY_KIND.get(state, "cancelled"), title, lines, tag=f"{idea['idea_id'][-40:]}",
                                          url=f"{config.ICT_DASHBOARD_URL}/#ict/{quote(idea['idea_id'], safe='')}")
            pushed = bool(result.get("sent")) and result.get("receipt") not in {"dry_run", "unavailable", "timeout", "unconfirmed"}
        except Exception:  # noqa: BLE001 - channel failures leave durable work pending
            logger.warning("notification failed for %s %s", idea["idea_id"], state, exc_info=True)
            pushed = False
            result = {"sent": False, "reason": "exception"}
        status = "delivered" if pushed else ("recorded" if result.get("receipt") == "dry_run" else "pending")
        if not pushed and (result.get("receipt") == "unconfirmed" or result.get("reason") == "receipt_pending"):
            status = "delivery_unknown"
        update(idea["idea_id"], key, status, pushed, delivery=result, claim_token=token)
        if pushed:
            if state not in idea.setdefault("notified", []):
                idea["notified"].append(state)
            self.stats["notified"] += 1

    def retry_pending(self, *, now: Optional[datetime] = None) -> None:
        """Drain pending events, including resolved ideas absent from ``active``."""
        pending = getattr(self.store, "pending_outbox", None)
        if pending is None:
            return
        for outbox in pending():
            idea = self.store.get_idea(outbox["idea_id"])
            if not idea:
                continue
            event = next((e for e in idea.get("events", []) if f"{e.get('state')}|{e.get('at')}" == outbox["transition_key"]), None)
            if event is not None:
                try:
                    self._deliver_pending(idea, outbox, event, now=now)
                except Exception:  # noqa: BLE001 - leave pending/sending for the next pass
                    logger.warning("outbox retry failed for %s", idea["idea_id"], exc_info=True)
                if idea["idea_id"] in self.active:
                    self.active[idea["idea_id"]]["notified"] = list(idea.get("notified") or [])

    # ------------------------------------------------------------ publish
    def _should_notify(self, idea: dict[str, Any], state: str) -> bool:
        notified = set(idea.get("notified") or [])
        if state == "armada":
            return bool(idea.get("eligible") and idea.get("fresh"))
        if state in {"na_zona", "confirmada"}:
            return bool(idea.get("eligible"))
        if state in ideas.TRADE_STATES:
            return "confirmada" in notified
        return bool(notified & {"na_zona", "confirmada"})

    def _publish(self, idea: dict[str, Any], event: dict[str, Any], *, now: Optional[datetime] = None) -> bool:
        state = event.get("state")
        kind = ALERT_TYPE.get(state)
        if kind is None:
            return True
        if self.commit_event is not None:
            return self._commit_batch(idea, [event], now=now)
        # Alert-feed protections: a muted (symbol, tf) suppresses both the desktop
        # push and the feed record for this idea event. The idea itself keeps being
        # tracked and resolved — protections never touch the lifecycle.
        canonical = idea.get("canonical_symbol") or idea["symbol"]
        if self.protections is not None and self.protections.is_muted(canonical, idea["timeframe"]):
            logger.debug("protection muted idea alert for %s %s (%s)", canonical, idea["timeframe"], state)
            return True
        title, lines = self.texts(idea, state, event)
        mode = delivery_mode(event, now, idea["timeframe"])
        occurred_at = event.get("at")
        observed_at = ideas._iso(now) if now is not None else occurred_at
        explanation = [event.get("text") or ""] + list(idea.get("confluences") or [])[:8]
        message = f"{title} · {lines[0]}" if lines else title
        # ── Legacy path (tests / stores sem outbox): notify then record ────
        pushed = None
        if mode == "live" and self._should_notify(idea, state):
            result = self.notifier.notify(NOTIFY_KIND.get(state, "cancelled"), title, lines, tag=f"{idea['idea_id'][-40:]}",
                                          url=f"{config.ICT_DASHBOARD_URL}/#ict/{quote(idea['idea_id'], safe='')}")
            pushed = bool(result.get("sent"))
            if pushed:
                idea.setdefault("notified", []).append(state)
                self.stats["notified"] += 1
            else:
                logger.info("notification for %s %s not sent: %s", idea["idea_id"], state, result.get("reason"))
        self.record_alert(kind, idea, message, explanation,
                          {"idea_id": idea["idea_id"], "state": state, "pushed": pushed, "severity": SEVERITY[kind],
                           "event_at": occurred_at, "mode": mode, "occurred_at": occurred_at,
                            "detected_at": idea.get("detected_at"), "observed_at": observed_at})
        return True

    # --------------------------------------------------------------- text
    def local(self, server_iso: Any) -> str:
        t = ideas._dt(server_iso)
        if t is None:
            return "-"
        utc = (t - timedelta(hours=self.server_offset)).replace(tzinfo=timezone.utc)
        return utc.astimezone().strftime("%d/%m %H:%M")

    def _probability_line(self, idea: dict[str, Any]) -> str:
        prob = idea.get("probability") or {}
        if prob.get("source") == "model":
            return f"P(alvo antes do stop) {prob['p']:.0%} · E[R] {prob.get('exp_r', 0):+.2f} (probabilidade calibrada)"
        if prob.get("source") == "model_unranked":
            return f"P(alvo antes do stop) {prob['p']:.0%} · E[R] {prob.get('exp_r', 0):+.2f} (probabilidade calibrada, sem ranking)"
        if prob.get("source") == "group" and prob.get("p") is not None:
            ci = prob.get("ci95") or [None, None]
            ci_text = f", IC {ci[0]:.0%}-{ci[1]:.0%}" if ci[0] is not None else ""
            return f"Histórico do grupo {prob.get('group')}: {prob['p']:.0%} alvo antes do stop (n={prob.get('n')}{ci_text})"
        return ""

    def _po3_line(self, idea: dict[str, Any]) -> str:
        """PO3/AMD phase label for the alert text ('AMD completa · distribuição')."""
        po3 = (idea.get("features") or {}).get("po3") or {}
        if not po3.get("phase") or po3.get("phase") == "indefinido":
            return ""
        label = {"full": "AMD completa", "md": "M→D", "m": "só manipulação", "none": ""}.get(po3.get("quality"), "")
        parts = [x for x in (label, f"fase: {po3['phase']}", f"kz: {po3['killzone']}" if po3.get("killzone") else None) if x]
        return "PO3 · " + " · ".join(parts) if parts else ""

    def texts(self, idea: dict[str, Any], state: str, event: dict[str, Any]) -> tuple[str, list[str]]:
        head = f"ICT · {idea['symbol']} {idea['timeframe']}"
        side = DIRECTION.get(idea.get("direction"), str(idea.get("direction")).upper())
        lv = idea.get("levels") or {}
        zone = idea.get("zone") or {}
        rr = (idea.get("features") or {}).get("rr")

        def fp(value: Any) -> str:
            return fmt_price(value, idea.get("digits"))

        target = f"alvo {lv.get('target_name') or ''} {fp(lv.get('target'))}".replace("  ", " ")
        zone_text = f"Zona {zone.get('kind')} {fp(zone.get('bottom'))}-{fp(zone.get('top'))}"
        tier = f"{idea.get('tier')} {idea.get('score')}"
        if state == "armada":
            wait_zone = ideas.WINDOWS.get(idea["timeframe"], ideas.WINDOWS["H1"])[0]
            return (f"{head} · {side} armada ({tier})",
                    [f"{zone_text} · stop {fp(lv.get('stop'))} · {target} ({float(rr or 0):.1f}R)",
                     " · ".join(x for x in (self._probability_line(idea), self._po3_line(idea), f"válida por {ideas.fmt_minutes(wait_zone)} de pregão") if x)])
        if state == "na_zona":
            wait_confirm = ideas.WINDOWS.get(idea["timeframe"], ideas.WINDOWS["H1"])[1]
            return (f"{head} · {side}: preço na zona",
                    [f"{zone_text} · stop {fp(lv.get('stop'))} · {target}",
                     f"Confirmação no M5 nas próximas {ideas.fmt_minutes(wait_confirm)} de pregão ({tier})"])
        if state == "confirmada":
            conf = idea.get("confirmation") or {}
            return (f"{head} · {side} confirmada no M5",
                    [f"Entrada {fp(conf.get('price'))} · stop {fp(lv.get('stop'))} · {target} ({float(conf.get('rr') or 0):.2f}R)",
                     self._probability_line(idea) or " · ".join(x for x in (self._po3_line(idea), tier) if x) or f"{tier} · " + ", ".join((idea.get("confluences") or [])[1:3])])
        if state in ideas.TRADE_STATES:
            trade = idea.get("trade") or {}
            r = float(trade.get("r") or idea.get("result_r") or 0)
            label = {"alvo": f"alvo atingido {r:+.2f}R", "stop": "stop atingido -1R", "tempo": f"encerrada por tempo {r:+.2f}R"}[state]
            return (f"{head} · {side} {label}",
                    [f"Entrada {fp(trade.get('entry'))} · stop {fp(lv.get('stop'))} · {target}",
                     f"Ideia de {self.local(idea.get('detected_at'))} ({tier})"])
        return (f"{head} · {side} {ideas.STATE_LABEL.get(state, state)}",
                [event.get("text") or "", f"{zone_text} ({tier})"])
