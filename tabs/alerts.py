"""Alerts tab - Alerts & Automation settings

Architecture:
- Uses AlertsTabService for data access
- Uses @st.fragment for auto-updating alert history
- Clean separation between UI and business logic
"""
import streamlit as st
import logging

from utils.constants import ALERT_ICON_MAP

logger = logging.getLogger(__name__)


def render_alerts_tab():
    """Render Alerts & Automation tab"""
    service = st.session_state.alerts_tab_service
    
    tab1, tab2, tab3, tab4 = st.tabs([
        "💰 Price Alerts",
        "📊 Financial Alerts",
        "🤖 Automation",
        "📜 Alert History"
    ])
    
    with tab1:
        _render_price_alerts_tab(service)
    
    with tab2:
        _render_financial_alerts_tab(service)
    
    with tab3:
        _render_automation_tab(service)
    
    with tab4:
        _render_alert_history_tab(service)


def _render_price_alerts_tab(service):
    """Render price alerts section"""
    st.header("💰 Price Alerts")
    
    watchlist = service.get_watchlist()
    if not watchlist:
        st.info("Add symbols to watchlist to create price alerts")
        return
    
    col1, col2 = st.columns(2)
    
    with col1:
        _render_price_alert_form(service, watchlist)
    
    with col2:
        _render_active_price_alerts(service, watchlist)


def _render_price_alert_form(service, watchlist):
    """Render new price alert form"""
    st.write("**Create New Alert**")
    
    alert_symbol = st.selectbox("Symbol", watchlist, key="alert_price_symbol")
    
    # Get current price context
    ctx = service.get_price_context(alert_symbol)
    if ctx.current_price_ref > 0:
        st.caption(f"Current price: {ctx.current_price_ref:.5f}")
    
    alert_price = st.number_input(
        "Price Threshold",
        value=ctx.current_price_ref,
        step=0.00001,
        format="%.5f",
        key="alert_price_threshold"
    )
    
    alert_condition = st.selectbox(
        "Condition",
        ["cross", "above", "below", "equals"],
        key="alert_price_condition"
    )
    
    if st.button("➕ Add Alert", type="primary", key="alert_add_price"):
        try:
            service.add_price_alert(alert_symbol, alert_price, alert_condition)
            st.success(f"Alert added: {alert_symbol} {alert_condition} {alert_price:.5f}")
            st.rerun()
        except Exception as e:
            st.error(f"Error adding alert: {e}")


def _render_active_price_alerts(service, watchlist):
    """Render active price alerts list"""
    st.write("**Active Alerts**")
    
    alerts = service.get_price_alerts_for_watchlist(watchlist)
    if not alerts:
        st.info("No price alerts configured")
        return
    
    for alert in alerts:
        alert_id = alert.get('id')
        symbol = alert.get('symbol', 'Unknown')
        price = alert.get('price', 0)
        condition = alert.get('condition', 'unknown')
        enabled = alert.get('enabled', False)
        triggered = alert.get('triggered', False)
        
        status = "✅" if enabled else "⏸️"
        trigger_icon = "🔔 " if triggered else ""
        
        col1, col2 = st.columns([3, 1])
        with col1:
            st.text(f"{status} {trigger_icon}{symbol} {condition} {price:.5f}")
        with col2:
            if st.button("🗑️", key=f"alert_rm_{alert_id}"):
                service.remove_price_alert(alert_id)
                st.success("Alert removed!")
                st.rerun()
            if triggered and st.button("🔄", key=f"alert_reset_{alert_id}"):
                service.reset_price_alert(alert_id)
                st.success("Alert reset!")
                st.rerun()


def _render_financial_alerts_tab(service):
    """Render financial alerts section"""
    st.header("📊 Financial Alerts")
    
    alerts = service.get_financial_alerts()
    
    if alerts:
        if st.button("🗑️ Clear All Financial Alerts"):
            service.clear_all_financial_alerts()
            st.success("All financial alerts cleared!")
            st.rerun()
        
        st.write("**Active Alerts:**")
        for alert in alerts:
            alert_id = alert.get('id')
            alert_type = alert.get('type', 'unknown')
            value = alert.get('value', 0)
            enabled = alert.get('enabled', True)
            
            status = "✅" if enabled else "❌"
            icon = "💰" if alert_type == 'profit' else "📉"
            display_value = service.normalize_financial_alert_value(alert_type, value)
            
            col1, col2 = st.columns([4, 1])
            with col1:
                st.write(f"{status} {icon} {alert_type.title()}: {display_value:.2f}")
            with col2:
                if st.button("🗑️", key=f"alert_fin_rm_{alert_id}"):
                    service.remove_financial_alert(alert_id)
                    st.rerun()
    
    # Add new financial alert
    with st.expander("➕ Add New Financial Alert"):
        alert_type = st.selectbox("Alert Type", ["profit", "loss"], key="alert_fin_type")
        
        help_text = "Enter negative value for loss threshold" if alert_type == "loss" else "Enter positive value"
        alert_value = st.number_input(
            "Threshold Value",
            value=0.0,
            step=5.0,
            format="%.2f",
            help=help_text,
            key="alert_fin_value"
        )
        
        st.write("**Sound Settings:**")
        col1, col2 = st.columns(2)
        with col1:
            frequency = st.slider("Frequency (Hz)", 200, 5000, 1000, 100, key="alert_fin_freq")
        with col2:
            duration = st.slider("Duration (ms)", 100, 3000, 500, 100, key="alert_fin_dur")
        
        if st.button("Add Alert", key="alert_fin_add"):
            sound_config = {'frequency': frequency, 'duration': duration}
            service.add_financial_alert(alert_type, alert_value, sound_config)
            st.success(f"Alert added: {alert_type} threshold at {alert_value}")
            st.rerun()


def _render_automation_tab(service):
    """Render automation settings section"""
    st.header("🤖 Automation Settings")
    
    config = service.load_alerts_config()
    automation = config.get('automation', {})
    
    col1, col2 = st.columns(2)
    
    with col1:
        _render_stop_loss_settings(automation)
    
    with col2:
        _render_take_profit_settings(automation)
    
    if st.button("🔄 Reset Profit Tracking", key="alert_reset_profit"):
        st.session_state.profit_manager.reset_tracking()
        st.success("Profit tracking reset!")
        st.rerun()


def _render_stop_loss_settings(automation):
    """Render stop loss settings"""
    st.subheader("Stop Loss")
    
    # Value can be negative or positive, just not zero (use Zero Seeker for that)
    sl_current = float(st.session_state.stop_loss_target)
    st.session_state.stop_loss_target = st.number_input(
        "Stop Loss Threshold",
        value=sl_current if sl_current != 0 else 100.0,
        step=100.0,
        format="%.2f",
        help="When profit falls to this value or below, all positions close. Use Zero Seeker for zero target.",
        key="alert_sl_threshold"
    )
    
    sl_enabled = st.checkbox(
        "Enable Stop Loss",
        value=automation.get('stop_loss_enabled', False),
        key="alert_sl_enabled"
    )
    
    trade_automation = st.session_state.trade_automation
    if st.session_state.stop_loss_target != 0:
        trade_automation.set_stop_loss(enabled=sl_enabled, value=st.session_state.stop_loss_target)
    else:
        trade_automation.set_stop_loss(enabled=False, value=0.0)
    
    if st.button("🔄 Reset Stop Loss State", key="alert_sl_reset"):
        trade_automation.stop_loss_triggered = False
        trade_automation.stop_loss_last_profit = None
        st.success("Stop Loss state reset!")
        st.rerun()


def _render_take_profit_settings(automation):
    """Render take profit settings"""
    st.subheader("Take Profit")
    
    # Value can be negative (recovery) or positive, just not zero
    tp_current = float(st.session_state.take_profit_target)
    st.session_state.take_profit_target = st.number_input(
        "Take Profit Target",
        value=tp_current if tp_current != 0 else 100.0,
        step=100.0,
        format="%.2f",
        help="Auto-close when profit >= target. Can be negative for recovery. Use Zero Seeker for zero target.",
        key="alert_tp_target"
    )
    
    tp_enabled = st.checkbox(
        "Enable Take Profit",
        value=automation.get('take_profit_enabled', False),
        help="Auto Close on Target",
        key="alert_tp_enabled"
    )
    
    trade_automation = st.session_state.trade_automation
    
    if st.session_state.take_profit_target != 0:
        # TradeAutomation is the single source of truth for TP
        trade_automation.set_take_profit(enabled=tp_enabled, value=st.session_state.take_profit_target)
    else:
        trade_automation.set_take_profit(enabled=False, value=0.0)
    
    if st.button("🔄 Reset Take Profit State", key="alert_tp_reset"):
        trade_automation.take_profit_triggered = False
        trade_automation.take_profit_last_profit = None
        st.success("Take Profit state reset!")
        st.rerun()


@st.fragment(run_every=5)
def _render_alert_history_fragment():
    """Fragment for alert history - auto-refreshes every 5 seconds"""
    service = st.session_state.alerts_tab_service
    alert_history = st.session_state.alert_service.get_alert_history(limit=20)
    
    if not alert_history:
        st.info("No alerts yet")
        return
    
    # Show last 10 alerts
    for alert in reversed(alert_history[-10:]):
        alert_type = alert.get('type', 'unknown')
        icon = ALERT_ICON_MAP.get(alert_type, '📢')
        title = alert.get('title', 'Alert')
        timestamp = alert.get('timestamp', 'Unknown time')
        message = alert.get('message', '')
        
        # Determine alert style
        if alert_type in ['new_max_profit', 'tp_hit', 'profit_threshold', 'profit_cross_zero_up']:
            container = st.success
        elif alert_type in ['new_min_profit', 'loss_threshold', 'stop_loss_hit', 'profit_cross_zero_down', 'negative_margin', 'margin_warning', 'economic_event_urgent']:
            container = st.error
        elif alert_type in ['economic_event', 'economic_event_1h', 'economic_event_15m']:
            container = st.warning
        elif alert_type == 'smart_money_signal':
            # Use success for BUY, error (red) for SELL to distinguish? 
            # Or just success for all signals as they are "opportunities"?
            # Let's use info (blue) for neutral/signals to allow green to pop for profit.
            # actually, let's check the message content for BUY/SELL if we want
            container = st.info
        else:
            container = st.info
            
        container(f"{icon} **{title}** - {timestamp}\n\n{message}")
    
    # Expandable full history
    if len(alert_history) > 10:
        with st.expander(f"Show all {len(alert_history)} alerts"):
            for alert in reversed(alert_history):
                alert_type = alert.get('type', 'unknown')
                icon = ALERT_ICON_MAP.get(alert_type, '📢')
                st.text(f"{icon} {alert.get('timestamp', '')} - {alert.get('title', '')}: {alert.get('message', '')}")


def _render_alert_history_tab(service):
    """Render alert history section"""
    st.header("📜 Alert History")
    
    if st.button("🗑️ Clear Alert History"):
        st.session_state.alert_service.clear_alert_history()
        st.success("Alert history cleared!")
        st.rerun()
    
    _render_alert_history_fragment()
