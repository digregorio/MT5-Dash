"""Alerts tab - Alerts & Automation settings"""
import streamlit as st
import logging

from utils.constants import ALERT_ICON_MAP
from utils.emojis import SUCCESS, ERROR, DELETE, REFRESH, ALERT

logger = logging.getLogger(__name__)


def render_alerts_tab():
    """Render Alerts & Automation tab"""
    # Use tabs for different alert sections
    from utils.emojis import PRICES, CHART, ALERT

    alert_tab1, alert_tab2, alert_tab3, alert_tab4 = st.tabs([
        f"{PRICES} Price Alerts",
        f"{CHART} Financial Alerts",
        "🤖 Automation",
        f"{ALERT} Alert History"
    ])
    
    with alert_tab1:
        st.header("💰 Price Alerts")
        alerts_tab_service = st.session_state.alerts_tab_service
        watchlist = alerts_tab_service.get_watchlist()
        
        if watchlist:
            col1, col2 = st.columns([1, 1])
            
            with col1:
                st.write("**Create New Alert**")
                alert_symbol = st.selectbox(
                    "Symbol",
                    watchlist,
                    key="alerts_tab_price_symbol"
                )
                
                ctx = alerts_tab_service.get_price_context(alert_symbol)
                if ctx.current_price_ref > 0:
                    st.caption(f"Current price: {ctx.current_price_ref:.5f}")

                default_price = ctx.current_price_ref if ctx.current_price_ref > 0 else 0.0
                alert_price = st.number_input(
                    "Price Threshold",
                    value=default_price,
                    step=0.00001,
                    format="%.5f",
                    key="alerts_tab_price_threshold"
                )
                
                alert_condition = st.selectbox(
                    "Condition",
                    ["cross", "above", "below", "equals"],
                    index=0,  # Default to "cross"
                    key="alerts_tab_price_condition"
                )
                
                if st.button("➕ Add Alert", key="alerts_tab_add_price_alert", type="primary"):
                    try:
                        alerts_tab_service.add_price_alert(
                            alert_symbol,
                            alert_price,
                            alert_condition
                        )
                        st.success(f"Alert added: {alert_symbol} {alert_condition} {alert_price:.5f}")
                        st.rerun()
                    except Exception as e:
                        st.error(f"Error adding alert: {e}")
            
            with col2:
                st.write("**Active Alerts**")
                watchlist_alerts = alerts_tab_service.get_price_alerts_for_watchlist(watchlist)
                
                if watchlist_alerts:
                    for alert in watchlist_alerts:
                        symbol = alert.get('symbol', 'Unknown')
                        price = alert.get('price', 0)
                        condition = alert.get('condition', 'unknown')
                        enabled = alert.get('enabled', False)
                        triggered = alert.get('triggered', False)
                        
                        status_icon = SUCCESS if enabled else "⏸️"
                        triggered_icon = ALERT if triggered else ""  # triggered marker                        
                        col_alert1, col_alert2 = st.columns([3, 1])
                        with col_alert1:
                            st.text(f"{status_icon} {triggered_icon} {symbol} {condition} {price:.5f}")
                        with col_alert2:
                            if st.button(DELETE, key=f"alerts_tab_remove_{alert.get('id')}"):
                                alerts_tab_service.remove_price_alert(alert.get('id'))
                                st.success("Alert removed!")
                                st.rerun()
                            
                            if triggered:
                                if st.button(REFRESH, key=f"alerts_tab_reset_{alert.get('id')}"):
                                    alerts_tab_service.reset_price_alert(alert.get('id'))
                                    st.success("Alert reset!")
                                    st.rerun()
                else:
                    st.info("No price alerts configured")
        else:
            st.info("Add symbols to watchlist to create price alerts")
    
    with alert_tab2:
        st.header("📊 Financial Alerts")
        
        alerts_tab_service = st.session_state.alerts_tab_service
        financial_alerts = alerts_tab_service.get_financial_alerts()
        
        if financial_alerts:
            if st.button("🗑️ Clear All Financial Alerts", help="Remove all financial alerts"):
                st.session_state.alert_service.clear_all_financial_alerts()
                st.success("All financial alerts cleared!")
                st.rerun()
            
            st.write("**Active Alerts:**")
            for alert in financial_alerts:
                alert_type = alert.get('type', 'unknown')
                value = alert.get('value', 0)
                enabled = alert.get('enabled', True)
                alert_id = alert.get('id')
                
                status_icon = SUCCESS if enabled else ERROR
                type_icon = "💰" if alert_type == 'profit' else "📉"
                
                display_value = alerts_tab_service.normalize_financial_alert_value(alert_type, float(value))
                
                col1, col2 = st.columns([4, 1])
                with col1:
                    st.write(f"{status_icon} {type_icon} {alert_type.title()}: {display_value:.2f}")
                with col2:
                    if st.button(DELETE, key=f"alerts_tab_del_financial_{alert_id}"):
                        st.session_state.alert_service.remove_financial_alert(alert_id)
                        st.rerun()
        
        with st.expander("➕ Add New Financial Alert"):
            alert_type = st.selectbox("Alert Type", ["profit", "loss"], key="alerts_tab_financial_type")
            
            if alert_type == "loss":
                alert_value = st.number_input(
                    "Threshold Value (negative for loss)",
                    value=0.0,
                    step=5.0,
                    format="%.2f",
                    key="alerts_tab_financial_value",
                    help="Enter negative value (e.g., -300) for loss threshold."
                )
            else:
                alert_value = st.number_input(
                    "Threshold Value",
                    min_value=0.0,
                    step=5.0,
                    format="%.2f",
                    key="alerts_tab_financial_value",
                    help="Enter positive value for profit threshold."
                )
            
            st.write("**Sound Settings:**")
            sound_frequency = st.slider(
                "Frequency (Hz)",
                min_value=200,
                max_value=5000,
                value=1000,
                step=100,
                key="alerts_tab_financial_freq"
            )
            sound_duration = st.slider(
                "Duration (ms)",
                min_value=100,
                max_value=3000,
                value=500,
                step=100,
                key="alerts_tab_financial_dur"
            )
            
            if st.button("Add Alert", key="alerts_tab_add_financial"):
                sound_config = {
                    'frequency': sound_frequency,
                    'duration': sound_duration,
                }
                st.session_state.alert_service.add_financial_alert(alert_type, alert_value, sound_config)
                st.success(f"Alert added: {alert_type} threshold at {alert_value}")
                st.rerun()
    
    with alert_tab3:
        st.header("🤖 Automation Settings")
        
        col1, col2 = st.columns(2)
        
        with col1:
            st.subheader("Stop Loss")
            st.session_state.stop_loss_target = st.number_input(
                "Stop Loss Threshold",
                min_value=0.0,
                value=float(st.session_state.stop_loss_target),
                step=100.0,
                format="%.2f",
                help="When profit falls to this value or below, all positions will be closed automatically.",
                key="alerts_tab_sl_threshold"
            )
            
            alerts_config = alerts_tab_service.load_alerts_config()
            automation = alerts_config.get('automation', {})
            saved_sl_enabled = bool(automation.get('stop_loss_enabled', False))
            sl_enabled = st.checkbox("Enable Stop Loss", value=saved_sl_enabled, key="alerts_tab_sl_enabled")

            # Persist automation toggle
            if sl_enabled != saved_sl_enabled:
                automation['stop_loss_enabled'] = sl_enabled
                alerts_config['automation'] = automation
                alerts_tab_service.save_alerts_config(alerts_config)
            
            if st.session_state.stop_loss_target > 0:
                st.session_state.trade_automation.set_stop_loss(
                    enabled=sl_enabled,
                    value=st.session_state.stop_loss_target
                )
            else:
                st.session_state.trade_automation.set_stop_loss(enabled=False, value=0.0)
            
            if st.button("🔄 Reset Stop Loss State", key="alerts_tab_reset_sl"):
                st.session_state.trade_automation.stop_loss_triggered = False
                st.session_state.trade_automation.stop_loss_last_profit = None
                st.success("Stop Loss state reset!")
                st.rerun()
        
        with col2:
            st.subheader("Take Profit")
            st.session_state.take_profit_target = st.number_input(
                "Take Profit Target",
                min_value=0.0,
                value=float(st.session_state.take_profit_target),
                step=100.0,
                format="%.2f",
                key="alerts_tab_tp_target"
            )
            
            saved_tp_enabled = bool(automation.get('take_profit_enabled', False))
            tp_enabled = st.checkbox("Enable Take Profit", value=saved_tp_enabled, help="Auto Close on Target", key="alerts_tab_tp_enabled")

            # Persist automation toggle
            if tp_enabled != saved_tp_enabled:
                automation['take_profit_enabled'] = tp_enabled
                alerts_config['automation'] = automation
                alerts_tab_service.save_alerts_config(alerts_config)
            
            if st.session_state.take_profit_target > 0:
                st.session_state.profit_manager.set_take_profit_target(st.session_state.take_profit_target)
                st.session_state.trade_automation.set_take_profit(
                    enabled=tp_enabled,
                    value=st.session_state.take_profit_target
                )
            else:
                st.session_state.trade_automation.set_take_profit(enabled=False, value=0.0)
            
            if st.button("🔄 Reset Take Profit State", key="alerts_tab_reset_tp"):
                st.session_state.trade_automation.take_profit_triggered = False
                st.session_state.trade_automation.take_profit_last_profit = None
                st.success("Take Profit state reset!")
                st.rerun()
        
        if st.button("🔄 Reset Profit Tracking", key="alerts_tab_reset_profit"):
            st.session_state.profit_manager.reset_tracking()
            st.success("Profit tracking reset!")
            st.rerun()
    
    with alert_tab4:
        st.header("📜 Alert History")
        
        if st.button("🗑️ Clear Alert History", help="Clear all alert history"):
            st.session_state.alert_service.clear_alert_history()
            st.success("Alert history cleared!")
            st.rerun()
        
        alert_history_raw = st.session_state.alert_service.get_alert_history(limit=50)
        
        if alert_history_raw:
            # Deduplicate keeping newest first
            unique_alerts = []
            seen_keys = set()
            for alert in reversed(alert_history_raw):
                key = (alert.get('title'), alert.get('message'), alert.get('type'))
                if key not in seen_keys:
                    unique_alerts.append(alert)
                    seen_keys.add(key)
            
            # Show top 10 unique alerts
            for alert in unique_alerts[:10]:
                alert_type = alert.get('type', 'unknown')
                icon = ALERT_ICON_MAP.get(alert_type, '📢')
                st.info(f"{icon} **{alert.get('title', 'Alert')}** - {alert.get('timestamp', 'Unknown time')}\n\n{alert.get('message', '')}")
            
            # Expand for more unique alerts
            if len(unique_alerts) > 10:
                with st.expander(f"Show all {len(unique_alerts)} unique alerts"):
                    for alert in unique_alerts:
                        alert_type = alert.get('type', 'unknown')
                        icon = ALERT_ICON_MAP.get(alert_type, '📢')
                        st.text(f"{icon} {alert.get('timestamp', '')} - {alert.get('title', '')}: {alert.get('message', '')}")
        else:
            st.info("No alerts yet")
