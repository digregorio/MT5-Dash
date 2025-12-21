"""MetaTrader 5 Dashboard - Main Streamlit Application"""
import streamlit as st
import pandas as pd
import plotly.graph_objects as go
import plotly.express as px
from datetime import datetime, date, timedelta
import time
import logging
import json

logger = logging.getLogger(__name__)

from services.mt5_service import MT5Service
from services.position_manager import PositionManager
from services.profit_manager import ProfitManager
from services.alert_service import AlertService
from services.data_storage import DataStorage
from services.trade_automation import TradeAutomation
from services.history_service import HistoryService
from services.asset_service import AssetService
from services.price_alert_service import PriceAlertService
from services.smart_money_service import SmartMoneyService
from services.smart_money_visualizer import SmartMoneyVisualizer
from services.smart_money_automation import SmartMoneyAutomation
from services.backtest_service import BacktestService
from config import REFRESH_INTERVAL, MT5_PATH, MT5_LOGIN, MT5_PASSWORD, MT5_SERVER
from utils.formatters import format_currency, format_percentage, format_profit
from utils.theme import inject_custom_css

# Page configuration
st.set_page_config(
    page_title="MetaTrader 5 Dashboard",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="expanded"
)

# Initialize session state
if 'mt5_service' not in st.session_state:
    st.session_state.mt5_service = MT5Service()
    # Try to initialize with config values
    success, error_msg = st.session_state.mt5_service.initialize(
        path=MT5_PATH if MT5_PATH else "",
        login=MT5_LOGIN,
        password=MT5_PASSWORD if MT5_PASSWORD else "",
        server=MT5_SERVER if MT5_SERVER else ""
    )
    if not success:
        st.session_state.mt5_error = error_msg
    else:
        st.session_state.mt5_error = None

if 'position_manager' not in st.session_state:
    st.session_state.position_manager = PositionManager(st.session_state.mt5_service)

if 'profit_manager' not in st.session_state:
    st.session_state.profit_manager = ProfitManager(
        st.session_state.mt5_service,
        st.session_state.position_manager
    )

# Initialize data_storage FIRST (needed by other services)
if 'data_storage' not in st.session_state:
    st.session_state.data_storage = DataStorage()

if 'alert_service' not in st.session_state:
    st.session_state.alert_service = AlertService()

if 'history_service' not in st.session_state:
    st.session_state.history_service = HistoryService()

if 'asset_service' not in st.session_state:
    st.session_state.asset_service = AssetService(st.session_state.mt5_service)

if 'price_alert_service' not in st.session_state:
    st.session_state.price_alert_service = PriceAlertService(st.session_state.alert_service)

if 'smart_money_service' not in st.session_state:
    st.session_state.smart_money_service = SmartMoneyService(st.session_state.asset_service)

if 'smart_money_visualizer' not in st.session_state:
    st.session_state.smart_money_visualizer = SmartMoneyVisualizer(style='colored')

if 'smart_money_automation' not in st.session_state:
    st.session_state.smart_money_automation = SmartMoneyAutomation(
        st.session_state.smart_money_service,
        st.session_state.mt5_service,
        st.session_state.alert_service
    )

if 'backtest_service' not in st.session_state:
    st.session_state.backtest_service = BacktestService(
        st.session_state.smart_money_service,
        st.session_state.asset_service
    )

if 'trade_automation' not in st.session_state:
    st.session_state.trade_automation = TradeAutomation(
        st.session_state.mt5_service,
        st.session_state.position_manager,
        st.session_state.alert_service
    )

# Auto-refresh functionality removed to prevent UI blinking
# Refresh happens automatically on new bar detection and can be triggered manually

# Load take profit target from persistent storage (must be after data_storage initialization)
if 'take_profit_target' not in st.session_state:
    alerts_config = st.session_state.data_storage.load_alerts_config()
    automation = alerts_config.get('automation', {})
    # Load take profit value (value only, not percentage - percentage is handled by TradeAutomation)
    st.session_state.take_profit_target = automation.get('take_profit_value', 0.0) if automation.get('take_profit_value') else 0.0

# Load stop loss target from persistent storage
if 'stop_loss_target' not in st.session_state:
    alerts_config = st.session_state.data_storage.load_alerts_config()
    automation = alerts_config.get('automation', {})
    # Load stop loss value (value only, not percentage - percentage is handled by TradeAutomation)
    st.session_state.stop_loss_target = automation.get('stop_loss_value', 0.0) if automation.get('stop_loss_value') else 0.0

if 'selected_symbols' not in st.session_state:
    st.session_state.selected_symbols = []

if 'position_type_filter' not in st.session_state:
    st.session_state.position_type_filter = "All"

if 'profit_filter' not in st.session_state:
    st.session_state.profit_filter = "All"

if 'selected_positions' not in st.session_state:
    st.session_state.selected_positions = []

# Load alert settings from persistent storage
if 'alert_settings' not in st.session_state:
    config = st.session_state.data_storage.load_alerts_config()
    alert_settings = config.get('alert_settings', {})
    st.session_state.alert_settings = {
        'margin_threshold': alert_settings.get('margin_threshold', 200.0),
    }


def get_account_info():
    """Get and display account information"""
    account_info = st.session_state.mt5_service.get_account_info()
    return account_info


def display_account_metrics(account_info):
    """Display account metrics in columns"""
    if not account_info:
        error_msg = st.session_state.get('mt5_error', 'Unknown error')
        st.error(f"Unable to retrieve account information. Error: {error_msg}")
        st.info("💡 **Tips:**\n- Make sure MetaTrader 5 is running\n- Ensure you're logged into your MT5 account\n- Check the connection status in the sidebar")
        return
    
    currency = account_info.get('currency', 'USD')
    
    # Main metrics
    col1, col2, col3, col4 = st.columns(4)
    
    with col1:
        st.metric(
            "Balance",
            format_currency(account_info['balance'], currency)
        )
    
    with col2:
        equity = account_info['equity']
        balance = account_info['balance']
        equity_change = equity - balance
        st.metric(
            "Equity",
            format_currency(equity, currency),
            delta=format_currency(equity_change, currency)
        )
    
    with col3:
        profit = account_info['profit']
        st.metric(
            "Profit/Loss",
            format_profit(profit, currency),
            delta=format_profit(profit, currency) if profit != 0 else None
        )
    
    with col4:
        margin_level = account_info.get('margin_level', 0)
        st.metric(
            "Margin Level",
            format_percentage(margin_level, 1) if margin_level > 0 else "N/A"
        )
    
    # Secondary metrics
    col1, col2, col3, col4 = st.columns(4)
    
    with col1:
        st.metric(
            "Free Margin",
            format_currency(account_info['free_margin'], currency)
        )
    
    with col2:
        st.metric(
            "Margin Used",
            format_currency(account_info['margin'], currency)
        )
    
    with col3:
        st.metric(
            "Leverage",
            f"1:{account_info['leverage']}"
        )
    
    with col4:
        st.metric(
            "Server",
            account_info.get('server', 'N/A')
        )


def display_positions_table(positions_df, account_info):
    """Display positions table with filters and actions"""
    if positions_df.empty:
        st.info("No open positions")
        return None
    
    currency = account_info.get('currency', 'USD') if account_info else 'USD'
    
    # Format DataFrame for display (keep original profit for calculations)
    display_df = positions_df.copy()
    display_df_display = display_df.copy()
    display_df_display['profit'] = display_df['profit'].apply(lambda x: format_profit(x, currency))
    display_df_display['swap'] = display_df['swap'].apply(lambda x: format_currency(x, currency))
    display_df_display['commission'] = display_df['commission'].apply(lambda x: format_currency(x, currency))
    display_df_display['volume'] = display_df['volume'].astype(str)
    display_df_display['price_open'] = display_df['price_open'].apply(lambda x: f"{x:.5f}")
    display_df_display['price_current'] = display_df['price_current'].apply(lambda x: f"{x:.5f}")
    
    # Add selection checkboxes
    st.write("**Select positions to close:**")
    
    # Create checkboxes for each position
    selected_tickets = []
    for idx, row in display_df.iterrows():
        ticket = int(row['ticket'])
        symbol = row['symbol']
        position_type = row['type']
        profit = row['profit']
        profit_formatted = format_profit(profit, currency)
        
        # Create checkbox with position info
        selected = st.checkbox(
            f"Ticket {ticket} | {symbol} | {position_type} | Profit: {profit_formatted}",
            value=ticket in st.session_state.selected_positions,
            key=f"pos_checkbox_{ticket}"
        )
        if selected:
            selected_tickets.append(ticket)
    
    # Update session state with selected positions
    st.session_state.selected_positions = selected_tickets
    
    # Show selection summary
    if selected_tickets:
        st.info(f"📌 {len(selected_tickets)} position(s) selected")
    
    # Display full table
    st.write("**All Positions:**")
    st.dataframe(
        display_df_display,
        use_container_width=True,
        height=400
    )
    
    return positions_df, selected_tickets


def create_profit_chart(profit_history):
    """Create profit history chart"""
    if not profit_history:
        return None
    
    fig = go.Figure()
    fig.add_trace(go.Scatter(
        y=profit_history,
        mode='lines',
        name='Profit',
        line=dict(color='green' if profit_history[-1] >= 0 else 'red', width=2)
    ))
    
    fig.update_layout(
        title="Profit History",
        xaxis_title="Time",
        yaxis_title="Profit",
        height=300,
        showlegend=False
    )
    
    return fig


def create_equity_chart(equity_history):
    """Create equity curve chart"""
    if not equity_history:
        return None
    
    fig = go.Figure()
    fig.add_trace(go.Scatter(
        y=equity_history,
        mode='lines',
        name='Equity',
        line=dict(color='blue', width=2),
        fill='tonexty'
    ))
    
    fig.update_layout(
        title="Equity Curve",
        xaxis_title="Time",
        yaxis_title="Equity",
        height=300,
        showlegend=False
    )
    
    return fig


def render_sidebar():
    """Render the sidebar with all settings"""
    st.sidebar.header("⚙️ Settings")
    
    # Connection status
    if st.session_state.mt5_service.connected:
        st.sidebar.success("✓ Connected to MT5")
    else:
        st.sidebar.error("✗ Not connected to MT5")
        if 'mt5_error' in st.session_state and st.session_state.mt5_error:
            st.sidebar.warning(f"Error: {st.session_state.mt5_error}")
        
        st.sidebar.info("**Troubleshooting:**\n1. Ensure MT5 terminal is running\n2. Log into your MT5 account\n3. Check MT5 path in config if needed")
        
        if st.sidebar.button("🔄 Retry Connection", type="primary"):
            success, error_msg = st.session_state.mt5_service.initialize(
                path=MT5_PATH if MT5_PATH else "",
                login=MT5_LOGIN,
                password=MT5_PASSWORD if MT5_PASSWORD else "",
                server=MT5_SERVER if MT5_SERVER else ""
            )
            if success:
                st.session_state.mt5_error = None
                st.sidebar.success("Connection successful!")
                st.rerun()
            else:
                st.session_state.mt5_error = error_msg
                st.sidebar.error(f"Connection failed: {error_msg}")
    
    st.sidebar.divider()
    
    # Quick Actions
    with st.sidebar.expander("🔄 Quick Actions", expanded=False):
        # Auto-refresh settings for Profit Management
        auto_refresh_enabled = st.checkbox(
            "🔄 Auto Refresh",
            value=st.session_state.get('auto_refresh_enabled', True),
            key="sidebar_auto_refresh",
            help="Automatically refresh Profit Management section"
        )
        st.session_state.auto_refresh_enabled = auto_refresh_enabled
        
        if auto_refresh_enabled:
            refresh_interval = st.slider(
                "Refresh Interval (seconds)",
                min_value=0.5,
                max_value=10.0,
                value=float(st.session_state.get('refresh_interval', 1.0)),
                step=0.5,
                key="sidebar_refresh_interval",
                help="How often to refresh Profit Management data"
            )
            st.session_state.refresh_interval = refresh_interval
        else:
            st.session_state.refresh_interval = 1.0  # Default, but not used
        
        if st.button("🔄 Refresh Now", use_container_width=True):
            st.rerun()
        
        st.caption("💡 Tip: Auto-refresh updates Profit Management section automatically.")
    
    # Automation Settings
    with st.sidebar.expander("🤖 Automation Settings", expanded=False):
        # Stop Loss
        st.subheader("Stop Loss")
        st.session_state.stop_loss_target = st.number_input(
            "Stop Loss Threshold",
            min_value=0.0,
            value=float(st.session_state.stop_loss_target),
            step=100.0,
            format="%.2f",
            help="When profit falls to this value or below, all positions will be closed automatically.",
            key="sidebar_stop_loss"
        )
        
        alerts_config = st.session_state.data_storage.load_alerts_config()
        automation = alerts_config.get('automation', {})
        saved_stop_loss_enabled = automation.get('stop_loss_enabled', False)
        stop_loss_enabled = st.checkbox("Enable Stop Loss", value=saved_stop_loss_enabled, key="sidebar_stop_loss_enabled")
        
        if st.session_state.stop_loss_target > 0:
            st.session_state.trade_automation.set_stop_loss(
                enabled=stop_loss_enabled,
                value=st.session_state.stop_loss_target
            )
        else:
            st.session_state.trade_automation.set_stop_loss(enabled=False, value=0.0)
        
        if st.button("🔄 Reset Stop Loss State", key="sidebar_reset_sl", help="Reset stop loss triggered state"):
            st.session_state.trade_automation.stop_loss_triggered = False
            st.session_state.trade_automation.stop_loss_last_profit = None
            st.success("Stop Loss state reset!")
            st.rerun()
        
        st.divider()
        
        # Take Profit
        st.subheader("Take Profit")
        st.session_state.take_profit_target = st.number_input(
            "Take Profit Target",
            min_value=0.0,
            value=float(st.session_state.take_profit_target),
            step=100.0,
            format="%.2f",
            key="sidebar_take_profit"
        )
        
        saved_auto_close = automation.get('take_profit_enabled', False)
        auto_close = st.checkbox("Enable Take Profit", value=saved_auto_close, help="Auto Close on Target", key="sidebar_tp_enabled")
        
        if st.session_state.take_profit_target > 0:
            st.session_state.profit_manager.set_take_profit_target(st.session_state.take_profit_target)
            st.session_state.trade_automation.set_take_profit(
                enabled=auto_close,
                value=st.session_state.take_profit_target
            )
        else:
            st.session_state.trade_automation.set_take_profit(enabled=False, value=0.0)
        
        if st.button("🔄 Reset Take Profit State", key="sidebar_reset_tp", help="Reset take profit triggered state"):
            st.session_state.trade_automation.take_profit_triggered = False
            st.session_state.trade_automation.take_profit_last_profit = None
            st.success("Take Profit state reset!")
            st.rerun()
    
    # Alert Settings
    with st.sidebar.expander("🔔 Alert Settings", expanded=False):
        margin_threshold = st.number_input(
            "Margin Warning Threshold (%)",
            min_value=50.0,
            max_value=1000.0,
            value=float(st.session_state.alert_settings['margin_threshold']),
            step=10.0,
            format="%.1f",
            key="sidebar_margin_threshold"
        )
        st.session_state.alert_settings['margin_threshold'] = margin_threshold
        st.session_state.alert_service.set_margin_warning_threshold(margin_threshold)
        
        # Desktop Notifications
        st.subheader("Desktop Notifications")
        desktop_enabled = st.checkbox(
            "Enable Desktop Notifications",
            value=st.session_state.alert_service.enable_desktop,
            help="Enable/disable desktop popup notifications",
            key="sidebar_desktop_enabled"
        )
        if desktop_enabled != st.session_state.alert_service.enable_desktop:
            st.session_state.alert_service.enable_desktop = desktop_enabled
            alerts_config = st.session_state.data_storage.load_alerts_config()
            if 'alert_settings' not in alerts_config:
                alerts_config['alert_settings'] = {}
            alerts_config['alert_settings']['desktop_enabled'] = desktop_enabled
            st.session_state.data_storage.save_alerts_config(alerts_config)
            if desktop_enabled:
                st.success("Desktop notifications enabled!")
            else:
                st.info("Desktop notifications disabled")
        
        # Test Desktop Notification button
        if st.button("🔔 Test Desktop Notification", key="sidebar_test_desktop", help="Test if desktop notifications are working"):
            result = st.session_state.alert_service.send_desktop_notification(
                "Test Notification",
                "This is a test notification from MT5 Dashboard. If you see this, desktop notifications are working!"
            )
            if result:
                st.success("✅ Test notification sent! Check your system notifications.")
            else:
                st.error("❌ Failed to send notification.")
                # Show diagnostic information
                status = st.session_state.alert_service.check_notification_status()
                with st.expander("🔍 Diagnostic Information", expanded=True):
                    st.write(f"**Desktop Notifications Enabled:** {status['enabled']}")
                    st.write(f"**Platform:** {status.get('platform', 'Unknown')}")
                    st.write(f"**Primary Method:** {status.get('primary_method', 'Unknown')}")
                    
                    if status.get('platform') == "Windows":
                        st.write(f"**Windows Toast (win10toast) Available:** {status['windows_toast_available']}")
                        if status.get('windows_toast_error'):
                            st.error(f"**Windows Toast Error:** {status['windows_toast_error']}")
                        st.write(f"**Plyer (fallback) Available:** {status['plyer_available']}")
                        if status.get('plyer_error'):
                            st.write(f"**Plyer Error:** {status['plyer_error']}")
                    else:
                        st.write(f"**Plyer Available:** {status['plyer_available']}")
                        if status.get('plyer_error'):
                            st.write(f"**Plyer Error:** {status['plyer_error']}")
                    
                    if status['recommendations']:
                        st.write("**Recommendations:**")
                        for rec in status['recommendations']:
                            st.write(f"- {rec}")
                
                st.info("💡 Make sure 'plyer' is installed: pip install plyer")
        
        # Sound Alerts
        st.subheader("Sound Alerts")
        sound_enabled = st.checkbox(
            "Enable Sound Alerts",
            value=st.session_state.alert_service.enable_sound,
            help="Enable/disable all sound alerts",
            key="sidebar_sound_enabled"
        )
        if sound_enabled != st.session_state.alert_service.enable_sound:
            st.session_state.alert_service.enable_sound = sound_enabled
            alerts_config = st.session_state.data_storage.load_alerts_config()
            if 'alert_settings' not in alerts_config:
                alerts_config['alert_settings'] = {}
            alerts_config['alert_settings']['sound_enabled'] = sound_enabled
            st.session_state.data_storage.save_alerts_config(alerts_config)
        
        if st.button("🔊 Test Sound Alert", key="sidebar_test_sound"):
            if st.session_state.alert_service.send_sound_alert(1000, 500, "default"):
                st.success("Sound alert played!")
            else:
                st.warning("Sound alert failed.")
    
    # Watchlist Quick Access
    watchlist = st.session_state.data_storage.load_watchlist()
    if watchlist:
        with st.sidebar.expander("📋 Watchlist Quick Access", expanded=False):
            for symbol in watchlist[:5]:  # Show last 5
                st.text(symbol)


# Render functions for each tab (will be implemented)
def render_overview_tab(account_info):
    """Render Overview tab - Dashboard principal com resumo"""
    # Create a marker element that only exists when Overview tab is rendered
    # This will be used to detect if Overview tab is active for auto-refresh
    st.session_state._overview_tab_marker = True
    
    # Account Metrics Section
    st.header("📊 Account Overview")
    display_account_metrics(account_info)
    
    st.divider()
    
    # Profit Management Section
    col_header, col_reset_btn = st.columns([4, 1])
    with col_header:
        st.header("💰 Profit Management")
    with col_reset_btn:
        st.write("")  # Spacing
        if st.button("🔄 Reset Min/Max", use_container_width=True, help="Reset min and max profit tracking to start counting from current profit"):
            st.session_state.profit_manager.reset_tracking()
            st.success("Profit tracking reset!")
            st.rerun()
    
    col1, col2 = st.columns(2)
    
    # Update profit tracking FIRST to get latest positions data
    st.session_state.profit_manager.update_profit_tracking(
        on_new_max=lambda new_max, old_max: st.session_state.alert_service.alert_new_max_profit(new_max, old_max),
        on_new_min=lambda new_min, old_min: st.session_state.alert_service.alert_new_min_profit(new_min, old_min)
    )
    
    # Update equity tracking
    if account_info:
        equity = account_info.get('equity', 0)
        if equity > 0:
            st.session_state.profit_manager.update_equity_tracking(equity)
    
    with col1:
        # Get updated profit statistics after tracking update
        profit_stats = st.session_state.profit_manager.get_profit_statistics()
        current_profit = profit_stats['current_profit']
        max_profit = profit_stats['max_profit']
        min_profit = profit_stats['min_profit']
        
        currency = account_info.get('currency', 'USD') if account_info else 'USD'
        
        st.metric("Current Profit", format_profit(current_profit, currency))
        if max_profit is not None:
            st.metric("Max Profit", format_profit(max_profit, currency))
        else:
            st.metric("Max Profit", format_profit(0.0, currency))
        if min_profit is not None:
            st.metric("Min Profit", format_profit(min_profit, currency))
        else:
            st.metric("Min Profit", format_profit(0.0, currency))
        
        if st.session_state.take_profit_target > 0:
            progress = min(max(current_profit / st.session_state.take_profit_target * 100, 0), 100)
            progress_normalized = max(0.0, min(progress / 100, 1.0))
            st.progress(progress_normalized)
            st.caption(f"Target: {format_currency(st.session_state.take_profit_target, currency)} ({progress:.1f}%)")
    
    with col2:
        # Tabs for different charts
        chart_tab1, chart_tab2 = st.tabs(["Profit History", "Equity Curve"])
        
        with chart_tab1:
            profit_history = st.session_state.profit_manager.profit_history
            if profit_history:
                fig = create_profit_chart(profit_history)
                if fig:
                    st.plotly_chart(fig, use_container_width=True)
            else:
                st.info("No profit history yet")
        
        with chart_tab2:
            equity_history = st.session_state.profit_manager.equity_history
            if equity_history:
                fig = create_equity_chart(equity_history)
                if fig:
                    st.plotly_chart(fig, use_container_width=True)
            else:
                st.info("No equity history yet")
        
        # Check take profit
        take_profit_result = st.session_state.profit_manager.check_take_profit(
            on_target_reached=lambda current, target: st.session_state.alert_service.alert_profit_threshold(
                current, target, "reached"
            )
        )
        
        if take_profit_result.get('reached'):
            currency = account_info.get('currency', 'USD') if account_info else 'USD'
            st.success(f"✓ Take profit target reached! ({format_profit(take_profit_result['current_profit'], currency)})")
    
    # Check price alerts for watchlist symbols
    if st.session_state.mt5_service.connected:
        watchlist = st.session_state.data_storage.load_watchlist()
        if watchlist:
            for symbol in watchlist:
                try:
                    tick = st.session_state.mt5_service.get_symbol_tick(symbol)
                    if tick:
                        current_price = tick.bid if tick.bid > 0 else tick.last
                        if current_price > 0:
                            # Check price alerts (this will trigger desktop notifications)
                            st.session_state.price_alert_service.check_price_alerts(symbol, current_price)
                except Exception as e:
                    logger.debug(f"Error checking price alerts for {symbol}: {e}")
    
    # Recent Alerts
    st.divider()
    st.subheader("🔔 Recent Alerts")
    st.caption("💡 Alerts are shown here and also sent as desktop notifications (popups)")
    alert_history = st.session_state.alert_service.get_alert_history(limit=10)
    if alert_history:
        # Group alerts by type for better visualization
        for alert in reversed(alert_history[-10:]):
            alert_type = alert.get('type', 'unknown')
            icon_map = {
                'profit_threshold': '💰',
                'financial_alert': '💰',
                'all_positions_closed': '🔄',
                'margin_warning': '⚠️',
                'new_position': '📊',
                'profit_drop': '📉',
                'new_max_profit': '🎉',
                'new_min_profit': '⚠️',
                'price_alert': '🔔',
            }
            icon = icon_map.get(alert_type, '📢')
            
            # Use different styling based on alert type
            if alert_type in ['new_max_profit', 'profit_threshold', 'financial_alert']:
                st.success(f"{icon} **{alert.get('title', 'Alert')}** - {alert.get('timestamp', 'Unknown time')}\n\n{alert.get('message', '')}")
            elif alert_type in ['new_min_profit', 'margin_warning', 'loss_threshold']:
                st.error(f"{icon} **{alert.get('title', 'Alert')}** - {alert.get('timestamp', 'Unknown time')}\n\n{alert.get('message', '')}")
            else:
                st.info(f"{icon} **{alert.get('title', 'Alert')}** - {alert.get('timestamp', 'Unknown time')}\n\n{alert.get('message', '')}")
    else:
        st.info("No recent alerts")


def render_positions_tab(account_info):
    """Render Positions tab - Gestão de posições abertas"""
    st.header("📈 Positions")
    
    # Filters
    available_symbols = st.session_state.position_manager.get_available_symbols()
    
    col1, col2, col3 = st.columns(3)
    
    with col1:
        if available_symbols:
            selected_filter = st.selectbox(
                "Filter by Symbol",
                options=["All"] + available_symbols,
                index=0 if not st.session_state.selected_symbols or len(st.session_state.selected_symbols) != 1 
                else available_symbols.index(st.session_state.selected_symbols[0]) + 1
            )
            symbol_filter = None if selected_filter == "All" else selected_filter
            if symbol_filter:
                st.session_state.selected_symbols = [symbol_filter]
        else:
            st.selectbox("Filter by Symbol", ["No positions"], disabled=True)
            symbol_filter = None
    
    with col2:
        type_filter_map = {"All": None, "Buy": "Buy", "Sell": "Sell"}
        selected_type = st.selectbox(
            "Filter by Type",
            ["All", "Buy", "Sell"],
            index=0 if st.session_state.position_type_filter == "All" 
            else (1 if st.session_state.position_type_filter == "Buy" else 2)
        )
        type_filter = type_filter_map[selected_type]
        st.session_state.position_type_filter = selected_type
    
    with col3:
        profit_filter_map = {"All": None, "Profitable": True, "Losing": False}
        selected_profit = st.selectbox(
            "Filter by Profit",
            ["All", "Profitable", "Losing"],
            index=0 if st.session_state.profit_filter == "All"
            else (1 if st.session_state.profit_filter == "Profitable" else 2)
        )
        profitable_only = profit_filter_map[selected_profit]
        st.session_state.profit_filter = selected_profit
    
    # Get filtered positions
    positions_df = st.session_state.position_manager.get_filtered_positions(
        symbol=symbol_filter,
        position_type=type_filter,
        profitable_only=profitable_only
    )
    
    # Display positions table
    if not positions_df.empty:
        positions_df, selected_tickets = display_positions_table(positions_df, account_info)
        
        # Bulk actions
        if selected_tickets:
            st.divider()
            st.subheader("Bulk Actions")
            col_close1, col_close2, col_close3 = st.columns(3)
            
            with col_close1:
                if st.button("❌ Close Selected Positions", type="primary", use_container_width=True):
                    results = []
                    for ticket in selected_tickets:
                        success = st.session_state.mt5_service.close_position(ticket)
                        results.append({'ticket': ticket, 'success': success})
                    
                    success_count = sum(1 for r in results if r['success'])
                    if success_count == len(results):
                        st.success(f"Successfully closed {success_count} position(s)!")
                    else:
                        st.warning(f"Closed {success_count} out of {len(results)} position(s)")
                    time.sleep(1)
                    st.rerun()
            
            with col_close2:
                if st.button("🔄 Refresh Positions", use_container_width=True):
                    st.rerun()
    else:
        st.info("No open positions")
    
    # Profit by Asset Chart
    if not positions_df.empty:
        st.divider()
        st.subheader("Profit by Asset")
        profit_by_symbol = st.session_state.profit_manager.get_profit_by_asset()
        
        if profit_by_symbol:
            df_profit = pd.DataFrame({
                'Symbol': list(profit_by_symbol.keys()),
                'Profit': list(profit_by_symbol.values())
            })
            
            fig = px.bar(
                df_profit,
                x='Symbol',
                y='Profit',
                title="Profit Distribution by Asset",
                color='Profit',
                color_continuous_scale=['red', 'white', 'green']
            )
            st.plotly_chart(fig, use_container_width=True)


def render_assets_tab():
    """Render Asset Analysis tab"""
    st.header("📊 Asset Analysis")
    
    # Watchlist Management
    with st.expander("📋 Watchlist Management", expanded=True):
        col_wl1, col_wl2 = st.columns([3, 1])
        
        with col_wl1:
            # Get available symbols for autocomplete
            available_symbols = []
            if st.session_state.mt5_service.connected:
                try:
                    available_symbols = st.session_state.asset_service.get_available_symbols()
                    available_symbols = available_symbols[:100]
                except Exception as e:
                    logger.error(f"Error getting available symbols: {e}")
            
            watchlist = st.session_state.data_storage.load_watchlist()
            
            new_symbol = st.text_input(
                "Add Symbol to Watchlist",
                placeholder="e.g., EURUSD, BTCUSD",
                key="new_watchlist_symbol",
                help="Enter symbol name and press Enter or click Add"
            ).upper().strip()
            
            if available_symbols and new_symbol:
                suggestions = [s for s in available_symbols if new_symbol in s.upper()][:10]
                if suggestions:
                    st.caption(f"Suggestions: {', '.join(suggestions[:5])}")
        
        with col_wl2:
            st.write("")
            st.write("")
            if st.button("➕ Add", key="add_watchlist_symbol", type="primary"):
                if new_symbol:
                    if new_symbol not in watchlist:
                        st.session_state.data_storage.add_to_watchlist(new_symbol)
                        st.success(f"Added {new_symbol} to watchlist!")
                        st.rerun()
                    else:
                        st.warning(f"{new_symbol} is already in watchlist")
                else:
                    st.warning("Please enter a symbol")
        
        if watchlist:
            st.write("**Current Watchlist:**")
            cols_per_row = 5
            for i in range(0, len(watchlist), cols_per_row):
                cols = st.columns(cols_per_row)
                for j, symbol in enumerate(watchlist[i:i+cols_per_row]):
                    with cols[j]:
                        if st.button(f"❌ {symbol}", key=f"remove_{symbol}", use_container_width=True):
                            st.session_state.data_storage.remove_from_watchlist(symbol)
                            st.success(f"Removed {symbol} from watchlist!")
                            st.rerun()
        else:
            st.info("No symbols in watchlist. Add symbols above to start monitoring.")
    
    # Layout: 2 columns
    col_left, col_right = st.columns([2, 3])
    
    with col_left:
        # Price Alerts Section
        st.subheader("🔔 Price Alerts")
        watchlist = st.session_state.data_storage.load_watchlist()
        
        if watchlist:
            alert_symbol = st.selectbox(
                "Symbol",
                watchlist,
                key="new_alert_symbol"
            )
            
            current_price_data = st.session_state.asset_service.get_current_price(alert_symbol)
            current_price_ref = 0.0
            if current_price_data:
                current_price_ref = current_price_data.get('last', current_price_data.get('bid', 0))
                if current_price_ref > 0:
                    st.caption(f"Current price: {current_price_ref:.5f}")
            
            default_price = current_price_ref if current_price_ref > 0 else 0.0
            alert_price = st.number_input(
                "Price Threshold",
                value=default_price,
                step=0.00001,
                format="%.5f",
                key="new_alert_price"
            )
            
            alert_condition = st.selectbox(
                "Condition",
                ["above", "below", "equals"],
                key="new_alert_condition"
            )
            
            if st.button("➕ Add Alert", key="add_price_alert", type="primary"):
                try:
                    alert_id = st.session_state.price_alert_service.add_price_alert(
                        alert_symbol,
                        alert_price,
                        alert_condition
                    )
                    st.success(f"Alert added: {alert_symbol} {alert_condition} {alert_price:.5f}")
                    st.rerun()
                except Exception as e:
                    st.error(f"Error adding alert: {e}")
            
            st.divider()
            
            # Active alerts list
            all_alerts = st.session_state.price_alert_service.get_price_alerts()
            watchlist_alerts = [a for a in all_alerts if a.get('symbol') in watchlist]
            
            if watchlist_alerts:
                st.write("**Active Alerts:**")
                for alert in watchlist_alerts:
                    symbol = alert.get('symbol', 'Unknown')
                    price = alert.get('price', 0)
                    condition = alert.get('condition', 'unknown')
                    enabled = alert.get('enabled', False)
                    triggered = alert.get('triggered', False)
                    
                    status_icon = "✅" if enabled else "⏸️"
                    triggered_icon = "🔔" if triggered else ""
                    
                    col_alert1, col_alert2 = st.columns([3, 1])
                    with col_alert1:
                        st.text(f"{status_icon} {triggered_icon} {symbol} {condition} {price:.5f}")
                    with col_alert2:
                        if st.button("🗑️", key=f"remove_alert_{alert.get('id')}", help="Remove alert"):
                            st.session_state.price_alert_service.remove_price_alert(alert.get('id'))
                            st.success("Alert removed!")
                            st.rerun()
                        
                        if triggered:
                            if st.button("🔄", key=f"reset_alert_{alert.get('id')}", help="Reset alert"):
                                st.session_state.price_alert_service.reset_alert(alert.get('id'))
                                st.success("Alert reset!")
                                st.rerun()
    
    with col_right:
        # Real-time Price Display
        watchlist = st.session_state.data_storage.load_watchlist()
        if watchlist:
            st.subheader("💹 Real-time Prices")
            
            price_data_list = []
            for symbol in watchlist:
                try:
                    price_data = st.session_state.asset_service.get_current_price(symbol)
                    if price_data:
                        spread = price_data.get('ask', 0) - price_data.get('bid', 0)
                        spread_pips = spread * 10000 if spread > 0 else 0
                        
                        prev_price_key = f"prev_price_{symbol}"
                        if prev_price_key not in st.session_state:
                            st.session_state[prev_price_key] = price_data.get('last', 0)
                        
                        prev_price = st.session_state[prev_price_key]
                        current_price = price_data.get('last', price_data.get('bid', 0))
                        
                        if prev_price > 0:
                            change_pct = ((current_price - prev_price) / prev_price) * 100
                        else:
                            change_pct = 0
                        
                        st.session_state[prev_price_key] = current_price
                        
                        price_data_list.append({
                            'Symbol': symbol,
                            'Bid': price_data.get('bid', 0),
                            'Ask': price_data.get('ask', 0),
                            'Last': current_price,
                            'Spread': spread,
                            'Spread (pips)': f"{spread_pips:.1f}",
                            'Change %': change_pct,
                            'Source': price_data.get('source', 'Unknown'),
                            'Time': price_data.get('time', datetime.now()).strftime('%H:%M:%S') if isinstance(price_data.get('time'), datetime) else 'N/A'
                        })
                        
                        if price_data.get('last'):
                            st.session_state.price_alert_service.check_price_alerts(
                                symbol, price_data['last']
                            )
                except Exception as e:
                    logger.error(f"Error getting price for {symbol}: {e}")
            
            if price_data_list:
                price_df = pd.DataFrame(price_data_list)
                display_df = price_df.copy()
                display_df['Bid'] = display_df['Bid'].apply(lambda x: f"{x:.5f}" if isinstance(x, (int, float)) else x)
                display_df['Ask'] = display_df['Ask'].apply(lambda x: f"{x:.5f}" if isinstance(x, (int, float)) else x)
                display_df['Last'] = display_df['Last'].apply(lambda x: f"{x:.5f}" if isinstance(x, (int, float)) else x)
                display_df['Spread'] = display_df['Spread'].apply(lambda x: f"{x:.5f}" if isinstance(x, (int, float)) else x)
                display_df['Change %'] = display_df['Change %'].apply(lambda x: f"{x:+.2f}%" if isinstance(x, (int, float)) else x)
                
                def color_change(val):
                    if isinstance(val, str) and '%' in val:
                        try:
                            num = float(val.replace('%', '').replace('+', ''))
                            if num > 0:
                                return 'color: green'
                            elif num < 0:
                                return 'color: red'
                        except:
                            pass
                    return ''
                
                styled_df = display_df.style.applymap(color_change, subset=['Change %'])
                st.dataframe(styled_df, use_container_width=True, hide_index=True)
            else:
                st.info("No price data available.")
            
            # Charts Section
            st.subheader("📈 Price Charts")
            if watchlist:
                chart_col1, chart_col2 = st.columns([2, 3])
                
                with chart_col1:
                    selected_chart_symbol = st.selectbox(
                        "Select Symbol",
                        watchlist,
                        key="chart_symbol_select"
                    )
                    
                    selected_timeframe_label = st.selectbox(
                        "Timeframe",
                        ['M1', 'M5', 'M15', 'M30', 'H1', 'H4', 'D1'],
                        index=2,
                        key="chart_timeframe_select"
                    )
                    
                    bars_count = st.slider(
                        "Number of Bars",
                        min_value=50,
                        max_value=500,
                        value=200,
                        step=50,
                        key="chart_bars_count"
                    )
                
                with chart_col2:
                    try:
                        import MetaTrader5 as mt5
                        
                        if not st.session_state.mt5_service.connected:
                            st.warning("⚠️ MT5 not connected. Chart data may not be available.")
                        else:
                            timeframe_map = {
                                'M1': mt5.TIMEFRAME_M1,
                                'M5': mt5.TIMEFRAME_M5,
                                'M15': mt5.TIMEFRAME_M15,
                                'M30': mt5.TIMEFRAME_M30,
                                'H1': mt5.TIMEFRAME_H1,
                                'H4': mt5.TIMEFRAME_H4,
                                'D1': mt5.TIMEFRAME_D1
                            }
                            
                            timeframe = timeframe_map.get(selected_timeframe_label, mt5.TIMEFRAME_M15)
                            
                            rates_df = st.session_state.asset_service.get_historical_rates(
                                selected_chart_symbol,
                                timeframe,
                                count=bars_count
                            )
                            
                            if not rates_df.empty:
                                fig = go.Figure(data=go.Candlestick(
                                    x=rates_df['time'],
                                    open=rates_df['open'],
                                    high=rates_df['high'],
                                    low=rates_df['low'],
                                    close=rates_df['close'],
                                    name=selected_chart_symbol
                                ))
                                
                                fig.update_layout(
                                    title=f"{selected_chart_symbol} - {selected_timeframe_label}",
                                    xaxis_title="Time",
                                    yaxis_title="Price",
                                    height=500,
                                    xaxis_rangeslider_visible=False,
                                    template="plotly_white"
                                )
                                
                                st.plotly_chart(fig, use_container_width=True)
                            else:
                                st.warning(f"No chart data available for {selected_chart_symbol}")
                    except Exception as e:
                        logger.error(f"Error creating chart: {e}")
                        st.error(f"Error loading chart: {e}")
        else:
            st.info("Add symbols to watchlist to view prices and charts")


def render_performance_tab():
    """Render Trading Performance tab"""
    st.header("📊 Trading Performance Analysis")
    
    # Period selection
    col_period1, col_period2, col_period3 = st.columns([2, 2, 2])
    with col_period1:
        period_type = st.selectbox(
            "Period",
            ["Last 7 days", "Last 30 days", "Last 90 days", "Last 365 days", "Custom"],
            key="history_period_type"
        )
    
    date_from = None
    date_to = datetime.now()
    
    if period_type == "Custom":
        with col_period2:
            date_from = st.date_input("Start Date", value=date_to.date() - timedelta(days=30), key="history_date_from")
        with col_period3:
            date_to = st.date_input("End Date", value=date_to.date(), key="history_date_to")
        date_from = datetime.combine(date_from, datetime.min.time()) if date_from else None
        date_to = datetime.combine(date_to, datetime.max.time()) if date_to else None
    else:
        days_map = {
            "Last 7 days": 7,
            "Last 30 days": 30,
            "Last 90 days": 90,
            "Last 365 days": 365
        }
        date_from = date_to - timedelta(days=days_map.get(period_type, 30))
    
    symbol_filter_perf = st.selectbox(
        "Filter by Symbol (Optional)",
        ["All"] + st.session_state.position_manager.get_available_symbols(),
        key="history_symbol_perf"
    )
    
    symbol_filter = None if symbol_filter_perf == "All" else symbol_filter_perf
    
    account_info = get_account_info()
    currency = account_info.get('currency', 'USD') if account_info else 'USD'
    
    if st.session_state.mt5_service.connected:
        try:
            # Use tabs for different views
            perf_tab1, perf_tab2, perf_tab3, perf_tab4 = st.tabs([
                "📈 Statistics", 
                "📊 Equity & Drawdown", 
                "📅 Daily Analysis",
                "📋 Trade History"
            ])
            
            stats = st.session_state.history_service.get_trade_statistics(
                date_from=date_from,
                date_to=date_to,
                symbol=symbol_filter
            )
            
            if stats and stats.get('total_trades', 0) > 0:
                with perf_tab1:
                    # Statistics metrics
                    col_stat1, col_stat2, col_stat3, col_stat4, col_stat5 = st.columns(5)
                    with col_stat1:
                        st.metric("Total Trades", stats['total_trades'])
                    with col_stat2:
                        st.metric("Win Rate", f"{stats['win_rate']:.1f}%")
                    with col_stat3:
                        st.metric("Total Profit", format_profit(stats['total_profit'], currency))
                    with col_stat4:
                        st.metric("Profit Factor", f"{stats['profit_factor']:.2f}")
                    with col_stat5:
                        st.metric("Avg Profit/Trade", format_profit(stats['average_profit'], currency))
                    
                    col_stat6, col_stat7, col_stat8 = st.columns(3)
                    with col_stat6:
                        st.metric("Winning Trades", stats['winning_trades'])
                        st.metric("Losing Trades", stats['losing_trades'])
                    with col_stat7:
                        st.metric("Max Profit", format_profit(stats['max_profit'], currency))
                        st.metric("Max Loss", format_profit(stats['max_loss'], currency))
                    with col_stat8:
                        st.metric("Total Commission", format_currency(stats.get('total_commission', 0), currency))
                        st.metric("Total Swap", format_currency(stats.get('total_swap', 0), currency))
                
                with perf_tab2:
                    # Equity Curve and Drawdown
                    equity_curve_df = st.session_state.history_service.calculate_equity_curve(
                        date_from=date_from,
                        date_to=date_to,
                        initial_balance=account_info.get('balance', 0) if account_info else None
                    )
                    
                    if not equity_curve_df.empty:
                        fig = go.Figure()
                        
                        fig.add_trace(go.Scatter(
                            x=equity_curve_df['time'],
                            y=equity_curve_df['equity'],
                            mode='lines',
                            name='Equity',
                            line=dict(color='#2E86AB', width=2)
                        ))
                        
                        drawdown_line = equity_curve_df['equity'] + equity_curve_df['drawdown']
                        fig.add_trace(go.Scatter(
                            x=equity_curve_df['time'],
                            y=drawdown_line,
                            mode='lines',
                            name='Drawdown Line',
                            line=dict(color='rgba(231, 76, 60, 0.5)', width=1, dash='dot'),
                            fill='tonexty',
                            fillcolor='rgba(231, 76, 60, 0.2)'
                        ))
                        
                        fig.update_layout(
                            title="Equity Curve & Drawdown",
                            xaxis_title="Date",
                            yaxis_title=f"Equity ({currency})",
                            height=400,
                            hovermode='x unified'
                        )
                        
                        st.plotly_chart(fig, use_container_width=True)
                        
                        max_drawdown = equity_curve_df['drawdown'].min()
                        max_drawdown_pct = equity_curve_df['drawdown_pct'].min()
                        col_dd1, col_dd2 = st.columns(2)
                        with col_dd1:
                            st.metric("Maximum Drawdown", format_currency(max_drawdown, currency))
                        with col_dd2:
                            st.metric("Maximum Drawdown %", f"{max_drawdown_pct:.2f}%")
                    else:
                        st.info("No equity curve data available")
                
                with perf_tab3:
                    # Daily Profit/Loss
                    daily_profit_df = st.session_state.history_service.calculate_daily_profit(
                        date_from=date_from,
                        date_to=date_to,
                        symbol=symbol_filter
                    )
                    
                    if not daily_profit_df.empty:
                        colors = ['#27AE60' if p >= 0 else '#E74C3C' for p in daily_profit_df['net_profit']]
                        
                        fig = go.Figure()
                        fig.add_trace(go.Bar(
                            x=daily_profit_df['date'],
                            y=daily_profit_df['net_profit'],
                            name='Daily Profit/Loss',
                            marker_color=colors
                        ))
                        
                        fig.update_layout(
                            title="Daily Profit/Loss",
                            xaxis_title="Date",
                            yaxis_title=f"Profit/Loss ({currency})",
                            height=400
                        )
                        
                        st.plotly_chart(fig, use_container_width=True)
                        
                        with st.expander("View Daily Summary"):
                            display_df = daily_profit_df.copy()
                            display_df['Date'] = display_df['date'].astype(str)
                            display_df['Net Profit'] = display_df['net_profit'].apply(lambda x: format_profit(x, currency))
                            display_df['Trades'] = display_df['trades_count']
                            display_df['Win Rate'] = display_df['win_rate'].apply(lambda x: f"{x:.1f}%")
                            display_df = display_df[['Date', 'Net Profit', 'Trades', 'Win Rate']]
                            st.dataframe(display_df, use_container_width=True, hide_index=True)
                    else:
                        st.info("No daily profit data available")
                
                with perf_tab4:
                    # Closed Trades Table
                    closed_trades_df = st.session_state.history_service.get_closed_trades(
                        date_from=date_from,
                        date_to=date_to,
                        symbol=symbol_filter
                    )
                    
                    if not closed_trades_df.empty:
                        display_trades = closed_trades_df.copy()
                        display_trades['Entry Time'] = pd.to_datetime(display_trades['entry_time']).dt.strftime('%Y-%m-%d %H:%M')
                        display_trades['Exit Time'] = pd.to_datetime(display_trades['exit_time']).dt.strftime('%Y-%m-%d %H:%M')
                        display_trades['Symbol'] = display_trades['symbol']
                        display_trades['Type'] = display_trades['type']
                        display_trades['Volume'] = display_trades['volume']
                        display_trades['Entry Price'] = display_trades['entry_price'].round(5)
                        display_trades['Exit Price'] = display_trades['exit_price'].round(5)
                        display_trades['Profit'] = display_trades['net_profit'].apply(lambda x: format_profit(x, currency))
                        display_trades['Duration'] = display_trades['duration'].apply(lambda x: str(x).split('.')[0] if pd.notna(x) else 'N/A')
                        
                        display_cols = ['Entry Time', 'Exit Time', 'Symbol', 'Type', 'Volume', 
                                       'Entry Price', 'Exit Price', 'Profit', 'Duration']
                        
                        st.dataframe(
                            display_trades[display_cols],
                            use_container_width=True,
                            hide_index=True,
                            height=400
                        )
                        
                        csv = closed_trades_df.to_csv(index=False)
                        st.download_button(
                            label="📥 Download as CSV",
                            data=csv,
                            file_name=f"trades_{date_from.strftime('%Y%m%d') if date_from else 'all'}_{date_to.strftime('%Y%m%d')}.csv",
                            mime="text/csv"
                        )
                    else:
                        st.info("No closed trades found")
            else:
                st.info("No trading data available for the selected period.")
        except Exception as e:
            st.error(f"Error loading trading history: {e}")
            logger.error(f"Error in trading performance section: {e}", exc_info=True)
    else:
        st.warning("⚠️ MT5 not connected. Please connect to MT5 to view trading performance.")


def render_alerts_tab():
    """Render Alerts & Automation tab"""
    # Use tabs for different alert sections
    alert_tab1, alert_tab2, alert_tab3, alert_tab4 = st.tabs([
        "💰 Price Alerts",
        "📊 Financial Alerts", 
        "🤖 Automation",
        "📜 Alert History"
    ])
    
    with alert_tab1:
        st.header("💰 Price Alerts")
        watchlist = st.session_state.data_storage.load_watchlist()
        
        if watchlist:
            col1, col2 = st.columns([1, 1])
            
            with col1:
                st.write("**Create New Alert**")
                alert_symbol = st.selectbox(
                    "Symbol",
                    watchlist,
                    key="alerts_tab_price_symbol"
                )
                
                current_price_data = st.session_state.asset_service.get_current_price(alert_symbol)
                current_price_ref = 0.0
                if current_price_data:
                    current_price_ref = current_price_data.get('last', current_price_data.get('bid', 0))
                    if current_price_ref > 0:
                        st.caption(f"Current price: {current_price_ref:.5f}")
                
                default_price = current_price_ref if current_price_ref > 0 else 0.0
                alert_price = st.number_input(
                    "Price Threshold",
                    value=default_price,
                    step=0.00001,
                    format="%.5f",
                    key="alerts_tab_price_threshold"
                )
                
                alert_condition = st.selectbox(
                    "Condition",
                    ["above", "below", "equals"],
                    key="alerts_tab_price_condition"
                )
                
                if st.button("➕ Add Alert", key="alerts_tab_add_price_alert", type="primary"):
                    try:
                        st.session_state.price_alert_service.add_price_alert(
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
                all_alerts = st.session_state.price_alert_service.get_price_alerts()
                watchlist_alerts = [a for a in all_alerts if a.get('symbol') in watchlist]
                
                if watchlist_alerts:
                    for alert in watchlist_alerts:
                        symbol = alert.get('symbol', 'Unknown')
                        price = alert.get('price', 0)
                        condition = alert.get('condition', 'unknown')
                        enabled = alert.get('enabled', False)
                        triggered = alert.get('triggered', False)
                        
                        status_icon = "✅" if enabled else "⏸️"
                        triggered_icon = "🔔" if triggered else ""
                        
                        col_alert1, col_alert2 = st.columns([3, 1])
                        with col_alert1:
                            st.text(f"{status_icon} {triggered_icon} {symbol} {condition} {price:.5f}")
                        with col_alert2:
                            if st.button("🗑️", key=f"alerts_tab_remove_{alert.get('id')}"):
                                st.session_state.price_alert_service.remove_price_alert(alert.get('id'))
                                st.success("Alert removed!")
                                st.rerun()
                            
                            if triggered:
                                if st.button("🔄", key=f"alerts_tab_reset_{alert.get('id')}"):
                                    st.session_state.price_alert_service.reset_alert(alert.get('id'))
                                    st.success("Alert reset!")
                                    st.rerun()
                else:
                    st.info("No price alerts configured")
        else:
            st.info("Add symbols to watchlist to create price alerts")
    
    with alert_tab2:
        st.header("📊 Financial Alerts")
        
        financial_alerts = st.session_state.alert_service.get_financial_alerts()
        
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
                
                status_icon = "✅" if enabled else "❌"
                type_icon = "💰" if alert_type == 'profit' else "📉"
                
                if alert_type == 'loss' and value >= 0:
                    display_value = -abs(value)
                elif alert_type == 'loss' and value < 0:
                    display_value = value
                else:
                    display_value = abs(value)
                
                col1, col2 = st.columns([4, 1])
                with col1:
                    st.write(f"{status_icon} {type_icon} {alert_type.title()}: {display_value:.2f}")
                with col2:
                    if st.button("🗑️", key=f"alerts_tab_del_financial_{alert_id}"):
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
            
            alerts_config = st.session_state.data_storage.load_alerts_config()
            automation = alerts_config.get('automation', {})
            saved_sl_enabled = automation.get('stop_loss_enabled', False)
            sl_enabled = st.checkbox("Enable Stop Loss", value=saved_sl_enabled, key="alerts_tab_sl_enabled")
            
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
            
            saved_tp_enabled = automation.get('take_profit_enabled', False)
            tp_enabled = st.checkbox("Enable Take Profit", value=saved_tp_enabled, help="Auto Close on Target", key="alerts_tab_tp_enabled")
            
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
        
        alert_history = st.session_state.alert_service.get_alert_history(limit=20)
        
        if alert_history:
            for alert in reversed(alert_history[-10:]):
                alert_type = alert.get('type', 'unknown')
                icon_map = {
                    'profit_threshold': '💰',
                    'financial_alert': '💰',
                    'all_positions_closed': '🔄',
                    'margin_warning': '⚠️',
                    'new_position': '📊',
                    'profit_drop': '📉',
                    'new_max_profit': '🎉',
                    'new_min_profit': '⚠️',
                    'price_alert': '🔔',
                }
                icon = icon_map.get(alert_type, '📢')
                st.info(f"{icon} **{alert.get('title', 'Alert')}** - {alert.get('timestamp', 'Unknown time')}\n\n{alert.get('message', '')}")
            
            if len(alert_history) > 10:
                with st.expander(f"Show all {len(alert_history)} alerts"):
                    for alert in reversed(alert_history):
                        alert_type = alert.get('type', 'unknown')
                        icon = icon_map.get(alert_type, '📢')
                        st.text(f"{icon} {alert.get('timestamp', '')} - {alert.get('title', '')}: {alert.get('message', '')}")
        else:
            st.info("No alerts yet")


def render_smart_money_tab():
    """Render Smart Money Analysis tab"""
    import MetaTrader5 as mt5
    
    # Load config
    config = st.session_state.data_storage.load_smart_money_config()
    
    # Sidebar controls
    with st.sidebar:
        st.header("📊 Smart Money Settings")
        
        # Symbol selection
        watchlist = st.session_state.data_storage.load_watchlist()
        if not watchlist:
            st.warning("Add symbols to watchlist first")
            return
        
        selected_symbol = st.selectbox(
            "Symbol",
            watchlist,
            key="sm_symbol"
        )
        
        # Timeframe selection
        timeframe_options = ['M5', 'M15', 'H1', 'H4']
        selected_tf_label = st.selectbox(
            "Timeframe",
            timeframe_options,
            index=timeframe_options.index(config.get('default_timeframe', 'H1')) if config.get('default_timeframe', 'H1') in timeframe_options else 1,
            key="sm_timeframe"
        )
        
        timeframe_map = {
            'M5': mt5.TIMEFRAME_M5,
            'M15': mt5.TIMEFRAME_M15,
            'H1': mt5.TIMEFRAME_H1,
            'H4': mt5.TIMEFRAME_H4
        }
        selected_timeframe = timeframe_map.get(selected_tf_label, mt5.TIMEFRAME_H1)
        
        # Candles count
        candles_count = st.slider(
            "Number of Candles",
            min_value=200,
            max_value=5000,
            value=config.get('default_candles_count', 1000),
            step=50,
            key="sm_candles_count"
        )
        
        st.divider()
        
        # Visual elements
        st.subheader("Visual Elements")
        show_structure = st.checkbox(
            "Structure Lines",
            value=config.get('show_structure', True),
            key="sm_show_structure"
        )
        show_order_blocks = st.checkbox(
            "Order Blocks",
            value=config.get('show_order_blocks', True),
            key="sm_show_order_blocks"
        )
        show_fair_value_gaps = st.checkbox(
            "Fair Value Gaps",
            value=config.get('show_fair_value_gaps', True),
            key="sm_show_fvg"
        )
        show_premium_discount = st.checkbox(
            "Premium/Discount Zones",
            value=config.get('show_premium_discount', True),
            key="sm_show_zones"
        )
        
        st.divider()
        
        # Automation settings
        st.subheader("Automation")
        auto_exec_enabled = st.checkbox(
            "Auto Execution Mode",
            value=config.get('auto_execution_enabled', False),
            help="Enable automatic trade execution (requires high confluence score)",
            key="sm_auto_exec"
        )
        
        min_score = st.slider(
            "Min Confluence Score",
            min_value=0,
            max_value=100,
            value=config.get('min_confluence_score', 60),
            key="sm_min_score"
        )
        
        # Volume configuration
        default_volume = st.number_input(
            "Default Volume",
            min_value=0.01,
            max_value=100.0,
            value=config.get('default_volume', 0.01),
            step=0.01,
            format="%.2f",
            help="Default volume for automated trades",
            key="sm_default_volume"
        )
        
        # Signal alerts configuration
        signal_alerts_enabled = st.checkbox(
            "Enable Signal Alerts",
            value=config.get('signal_alerts_enabled', True),
            help="Enable sound and desktop notifications for new trading signals",
            key="sm_signal_alerts"
        )
        
        # Day Trading Settings
        st.divider()
        with st.expander("⚡ Day Trading Settings (ATR-based SL/TP)", expanded=False):
            day_trading_enabled = st.checkbox(
                "Use ATR-based SL/TP for day trading",
                value=config.get('day_trading_enabled', False),
                key="sm_day_trading_enabled",
                help="Enable volatility-based stop loss and take profit calculations using ATR"
            )
            
            # Always define these variables, whether enabled or not
            atr_period = st.number_input(
                "ATR Period",
                min_value=10,
                max_value=30,
                value=config.get('atr_period', 14),
                step=1,
                key="sm_atr_period",
                help="Number of periods for ATR calculation (typically 14)",
                disabled=not day_trading_enabled
            )
            
            col1, col2 = st.columns(2)
            
            with col1:
                sl_atr_multiplier = st.number_input(
                    "SL ATR Multiplier",
                    min_value=0.5,
                    max_value=5.0,
                    value=config.get('sl_atr_multiplier', 1.5),
                    step=0.1,
                    key="sm_sl_atr_multiplier",
                    help="Stop Loss = Entry ± (ATR × multiplier). Lower = tighter stop",
                    disabled=not day_trading_enabled
                )
            
            with col2:
                tp_atr_multiplier = st.number_input(
                    "TP ATR Multiplier",
                    min_value=1.0,
                    max_value=10.0,
                    value=config.get('tp_atr_multiplier', 3.0),
                    step=0.1,
                    key="sm_tp_atr_multiplier",
                    help="Take Profit = Entry ± (ATR × multiplier). Higher = larger target",
                    disabled=not day_trading_enabled
                )
        
        # Update config
        config['default_timeframe'] = selected_tf_label
        config['default_candles_count'] = candles_count
        config['show_structure'] = show_structure
        config['show_order_blocks'] = show_order_blocks
        config['show_fair_value_gaps'] = show_fair_value_gaps
        config['show_premium_discount'] = show_premium_discount
        config['auto_execution_enabled'] = auto_exec_enabled
        config['min_confluence_score'] = min_score
        config['default_volume'] = default_volume
        config['signal_alerts_enabled'] = signal_alerts_enabled
        config['day_trading_enabled'] = day_trading_enabled
        config['atr_period'] = atr_period
        config['sl_atr_multiplier'] = sl_atr_multiplier
        config['tp_atr_multiplier'] = tp_atr_multiplier
        st.session_state.data_storage.save_smart_money_config(config)
        st.session_state.smart_money_automation.auto_execution_enabled = auto_exec_enabled
        st.session_state.smart_money_automation.min_confluence_score = min_score
        st.session_state.smart_money_automation.default_volume = default_volume
        st.session_state.smart_money_automation.signal_alerts_enabled = signal_alerts_enabled
        st.session_state.smart_money_automation.day_trading_enabled = day_trading_enabled
        st.session_state.smart_money_automation.atr_period = atr_period
        st.session_state.smart_money_automation.sl_atr_multiplier = sl_atr_multiplier
        st.session_state.smart_money_automation.tp_atr_multiplier = tp_atr_multiplier
        
        # Recent signals
        st.divider()
        st.subheader("Recent Signals")
        recent_signals = st.session_state.data_storage.get_smart_money_signals(limit=5, symbol=selected_symbol)
        if recent_signals:
            for signal in recent_signals[:5]:
                action_icon = "🟢" if signal.get('action') == 'BUY' else "🔴"
                st.text(f"{action_icon} {signal.get('action')} - Score: {signal.get('confluence_score', 0)}")
                st.caption(f"{signal.get('timestamp', '')}")
        else:
            st.caption("No signals yet")
    
    # Main chart area
    if not st.session_state.mt5_service.connected:
        st.warning("⚠️ MT5 not connected. Chart data may not be available.")
        return
    
    # Check for new bar and auto-refresh if enabled
    if 'sm_last_bar_time' not in st.session_state:
        st.session_state.sm_last_bar_time = {}
    
    cache_key = f"{selected_symbol}_{selected_timeframe}"
    if cache_key not in st.session_state.sm_last_bar_time:
        st.session_state.sm_last_bar_time[cache_key] = None
    
    # Check for new bar
    has_new_bar = st.session_state.smart_money_service.update_on_new_bar(
        selected_symbol,
        selected_timeframe
    )
    
    # Auto-refresh if new bar detected (no need for auto_refresh flag)
    if has_new_bar:
        # Clear cached data to force recalculation
        if hasattr(st.session_state.smart_money_service, '_current_data'):
            st.session_state.smart_money_service._current_data = None
        # Rerun to show updated data (only when new bar is actually detected)
        st.rerun()
    
    try:
        # Get Smart Money data
        smart_money_data = st.session_state.smart_money_service.get_all_data(
            selected_symbol,
            selected_timeframe,
            count=candles_count
        )
        
        if not smart_money_data:
            st.warning(f"No data available for {selected_symbol}")
            return
        
        data_df = smart_money_data.get('data')
        if data_df is None or (hasattr(data_df, 'empty') and data_df.empty):
            st.warning(f"No data available for {selected_symbol}")
            return
        
        # Generate signal
        signal = st.session_state.smart_money_automation.generate_signal(
            selected_symbol,
            selected_timeframe,
            smart_money_data
        )
        
        # Display current signal if exists
        if signal:
            signal_dict = {
                'symbol': signal.symbol,
                'action': signal.action,
                'entry_price': signal.entry_price,
                'stop_loss': signal.stop_loss,
                'take_profit': signal.take_profit,
                'timeframe': signal.timeframe,
                'confluences': signal.confluences,
                'confluence_score': signal.confluence_score,
                'timestamp': signal.timestamp.isoformat(),
                'reasoning': signal.reasoning
            }
            
            # Save signal
            st.session_state.data_storage.save_smart_money_signal(signal_dict)
            
            # Display signal
            action_color = "green" if signal.action == "BUY" else "red"
            action_icon = "🟢" if signal.action == "BUY" else "🔴"
            
            st.success(f"{action_icon} **{signal.action} Signal Detected** - Confluence Score: {signal.confluence_score}/100")
            
            # Display signal details with advanced information
            col1, col2, col3, col4 = st.columns(4)
            with col1:
                entry_method = getattr(signal, 'entry_method', 'current_price')
                entry_method_help = f"Method: {entry_method}"
                st.metric("Entry", f"{signal.entry_price:.5f}", help=entry_method_help)
            with col2:
                sl_method = getattr(signal, 'stop_loss_method', 'default')
                sl_method_help = f"Method: {sl_method}"
                st.metric("Stop Loss", f"{signal.stop_loss:.5f}", help=sl_method_help)
            with col3:
                st.metric("Take Profit", f"{signal.take_profit:.5f}")
            with col4:
                volume = getattr(signal, 'volume', 0.1)
                st.metric("Volume", f"{volume:.2f}")
            
            # Display entry and SL methods
            col_method1, col_method2 = st.columns(2)
            with col_method1:
                entry_method = getattr(signal, 'entry_method', 'current_price')
                entry_method_display = {
                    'order_block': 'Order Block',
                    'fvg': 'Fair Value Gap',
                    'current_price': 'Current Price'
                }.get(entry_method, entry_method)
                st.caption(f"**Entry Method:** {entry_method_display}")
            
            with col_method2:
                sl_method = getattr(signal, 'stop_loss_method', 'default')
                sl_method_display = {
                    'structure': 'Structure',
                    'order_block': 'Order Block',
                    'fvg': 'Fair Value Gap',
                    'combined': 'Combined (Multiple)',
                    'default': 'Default'
                }.get(sl_method, sl_method)
                st.caption(f"**Stop Loss Method:** {sl_method_display}")
            
            # Alert status
            if getattr(signal, 'alerted', False):
                st.info("🔔 Signal alert has been sent")
            else:
                st.warning("⚠️ Signal alert not sent yet")
                if st.button("🔔 Send Alert Now", key="sm_manual_alert"):
                    st.session_state.smart_money_automation.alert_new_signal(signal)
                    signal.alerted = True
                    st.rerun()
            
            st.info(f"**Reasoning:**\n{signal.reasoning}")
            
            # Execution buttons
            col_exec1, col_exec2 = st.columns(2)
            with col_exec1:
                if st.button(f"✅ Execute {signal.action} Trade", type="primary", key="sm_execute"):
                    result = st.session_state.smart_money_automation.execute_trade_suggestion(signal)
                    if result.get('success'):
                        st.success("Trade executed successfully!")
                    else:
                        st.error(f"Trade execution failed: {result.get('error', 'Unknown error')}")
            
            with col_exec2:
                if st.button("❌ Dismiss Signal", key="sm_dismiss"):
                    st.info("Signal dismissed")
                    st.rerun()
        
        # Get historical signals for this symbol
        historical_signals = st.session_state.data_storage.get_smart_money_signals(
            limit=100, 
            symbol=selected_symbol
        )
        
        # Create and display chart
        df = smart_money_data['data']
        fig = st.session_state.smart_money_visualizer.create_chart(
            df,
            smart_money_data,
            show_structure=show_structure,
            show_order_blocks=show_order_blocks,
            show_fair_value_gaps=show_fair_value_gaps,
            show_premium_discount=show_premium_discount,
            historical_signals=historical_signals
        )
        
        st.plotly_chart(fig, use_container_width=True, height=800)
        
        # Tabs below chart
        chart_tab1, chart_tab2, chart_tab3 = st.tabs([
            "📊 Signals",
            "📈 Analysis",
            "⚙️ Settings"
        ])
        
        with chart_tab1:
            st.header("Trading Signals")
            all_signals = st.session_state.data_storage.get_smart_money_signals(limit=50, symbol=selected_symbol)
            
            if all_signals:
                signals_df = pd.DataFrame(all_signals)
                # Include new fields if available
                columns_to_show = ['timestamp', 'action', 'entry_price', 'stop_loss', 'take_profit', 
                                  'confluence_score', 'timeframe']
                if 'volume' in signals_df.columns:
                    columns_to_show.append('volume')
                if 'entry_method' in signals_df.columns:
                    columns_to_show.append('entry_method')
                if 'stop_loss_method' in signals_df.columns:
                    columns_to_show.append('stop_loss_method')
                
                display_df = signals_df[[c for c in columns_to_show if c in signals_df.columns]].copy()
                display_df.columns = [col.replace('_', ' ').title() for col in display_df.columns]
                st.dataframe(display_df, use_container_width=True)
            else:
                st.info("No signals generated yet")
        
        with chart_tab2:
            st.header("Analysis")
            
            swing_structure = smart_money_data.get('swing_structure', {})
            trend = swing_structure.get('trend', 'NEUTRAL')
            
            col1, col2, col3 = st.columns(3)
            with col1:
                st.metric("Market Trend", trend)
            with col2:
                structures_count = len(swing_structure.get('structures', []))
                st.metric("Structures Detected", structures_count)
            with col3:
                order_blocks_count = len(smart_money_data.get('swing_order_blocks', []))
                st.metric("Order Blocks", order_blocks_count)
        
        with chart_tab3:
            st.header("Backtest & Analysis")
            
            # Backtest section
            st.subheader("📊 Backtest Results")
            
            col_bt1, col_bt2 = st.columns(2)
            with col_bt1:
                backtest_symbol = st.selectbox(
                    "Symbol for Backtest",
                    watchlist,
                    index=watchlist.index(selected_symbol) if selected_symbol in watchlist else 0,
                    key="bt_symbol"
                )
                backtest_timeframe = st.selectbox(
                    "Timeframe",
                    timeframe_options,
                    index=timeframe_options.index(selected_tf_label),
                    key="bt_timeframe"
                )
            
            with col_bt2:
                start_date = st.date_input(
                    "Start Date",
                    value=datetime.now().date() - timedelta(days=30),
                    key="bt_start_date"
                )
                end_date = st.date_input(
                    "End Date",
                    value=datetime.now().date(),
                    key="bt_end_date"
                )
            
            backtest_volume = st.number_input(
                "Volume",
                min_value=0.01,
                max_value=100.0,
                value=config.get('default_volume', 0.01),
                step=0.01,
                format="%.2f",
                key="bt_volume"
            )
            
            backtest_min_score = st.slider(
                "Min Confluence Score",
                min_value=0,
                max_value=100,
                value=config.get('min_confluence_score', 60),
                key="bt_min_score"
            )
            
            # Diagnostic check before running backtest
            with st.expander("🔍 Pre-Backtest Diagnostics", expanded=False):
                if st.button("Check Data Availability", key="pre_backtest_check"):
                    from datetime import datetime as dt_class
                    start_dt = dt_class.combine(start_date, dt_class.min.time())
                    end_dt = dt_class.combine(end_date, dt_class.max.time())
                    
                    tf_map = {
                        'M5': mt5.TIMEFRAME_M5,
                        'M15': mt5.TIMEFRAME_M15,
                        'H1': mt5.TIMEFRAME_H1,
                        'H4': mt5.TIMEFRAME_H4
                    }
                    tf_constant = tf_map.get(backtest_timeframe, mt5.TIMEFRAME_H1)
                    
                    diagnosis = st.session_state.backtest_service._diagnose_data_issue(
                        backtest_symbol, tf_constant, start_dt, end_dt
                    )
                    
                    st.json(diagnosis)
            
            if st.button("🚀 Run Backtest", type="primary", key="run_backtest"):
                try:
                    tf_map = {
                        'M5': mt5.TIMEFRAME_M5,
                        'M15': mt5.TIMEFRAME_M15,
                        'H1': mt5.TIMEFRAME_H1,
                        'H4': mt5.TIMEFRAME_H4
                    }
                    tf_constant = tf_map.get(backtest_timeframe, mt5.TIMEFRAME_H1)
                    
                    from datetime import datetime as dt_class
                    start_dt = dt_class.combine(start_date, dt_class.min.time())
                    end_dt = dt_class.combine(end_date, dt_class.max.time())
                    
                    # Create progress tracking
                    progress_bar = st.progress(0)
                    status_text = st.empty()
                    
                    # Progress callback function
                    def update_progress(current, total, message):
                        if total > 0:
                            progress = current / total
                            progress_bar.progress(min(progress, 1.0))
                        status_text.text(message)
                        logger.info(f"Backtest progress: {message}")
                    
                    # Run backtest with progress updates
                    with st.status("Starting backtest...", expanded=True) as status:
                        status.update(label="Initializing backtest...")
                        result = st.session_state.backtest_service.run_backtest(
                            symbol=backtest_symbol,
                            timeframe=tf_constant,
                            start_date=start_dt,
                            end_date=end_dt,
                            volume=backtest_volume,
                            min_confluence_score=backtest_min_score,
                            progress_callback=update_progress
                        )
                        
                        status.update(label="Backtest completed!", state="complete")
                    
                    # Clear progress indicators
                    progress_bar.empty()
                    status_text.empty()
                    
                    # Store result in session state
                    st.session_state.last_backtest_result = result
                    st.session_state.last_backtest_symbol = backtest_symbol
                    st.success("✅ Backtest completed successfully!")
                    st.rerun()
                except Exception as e:
                    st.error(f"❌ Backtest error: {e}")
                    logger.error(f"Backtest error: {e}", exc_info=True)
                    import traceback
                    with st.expander("Error Details"):
                        st.code(traceback.format_exc())
            
            # Display backtest results if available
            if hasattr(st.session_state, 'last_backtest_result'):
                result = st.session_state.last_backtest_result
                
                # Diagnostic information
                with st.expander("🔍 Backtest Diagnostics", expanded=False):
                    st.write("**Signal Generation Statistics:**")
                    st.write(f"- Check the application logs for detailed signal generation information")
                    st.write(f"- Total trades executed: {result.total_trades}")
                    st.write(f"- Winning trades: {result.winning_trades}")
                    st.write(f"- Losing trades: {result.losing_trades}")
                    
                    if result.total_trades == 0:
                        st.warning("⚠️ No trades were executed. Possible reasons:")
                        st.write("1. No signals were generated (entry conditions not met)")
                        st.write("2. Signals were generated but rejected (confluence score too low)")
                        st.write("3. Insufficient historical data available")
                        st.write("4. Smart Money calculations failed")
                        st.write("\n**Recommendations:**")
                        st.write("- Try reducing the Min Confluence Score")
                        st.write("- Check data availability using Pre-Backtest Diagnostics")
                        st.write("- Try a different date range or timeframe")
                        st.write("- Check application logs for detailed error messages")
                
                st.divider()
                st.subheader(f"📈 Results for {st.session_state.get('last_backtest_symbol', 'N/A')}")
                
                # Key metrics
                col_m1, col_m2, col_m3, col_m4 = st.columns(4)
                with col_m1:
                    st.metric("Total Trades", result.total_trades)
                with col_m2:
                    st.metric("Win Rate", f"{result.win_rate:.2f}%")
                with col_m3:
                    st.metric("Total Profit", f"${result.total_profit:.2f}", 
                             f"{result.total_profit_pct:.2f}%")
                with col_m4:
                    st.metric("Profit Factor", f"{result.profit_factor:.2f}")
                
                col_m5, col_m6, col_m7, col_m8 = st.columns(4)
                with col_m5:
                    st.metric("Avg Profit", f"${result.avg_profit:.2f}")
                with col_m6:
                    st.metric("Avg Loss", f"${result.avg_loss:.2f}")
                with col_m7:
                    st.metric("Max Drawdown", f"${result.max_drawdown:.2f}",
                             f"{result.max_drawdown_pct:.2f}%")
                with col_m8:
                    st.metric("Sharpe Ratio", f"{result.sharpe_ratio:.2f}")
                
                # Equity curve chart
                if result.equity_curve:
                    st.subheader("Equity Curve")
                    equity_df = pd.DataFrame(result.equity_curve, columns=['Time', 'Equity'])
                    fig_eq = px.line(equity_df, x='Time', y='Equity', 
                                     title='Equity Curve Over Time')
                    st.plotly_chart(fig_eq, use_container_width=True)
                
                # Trades table
                if result.trades:
                    st.subheader("Trade Details")
                    trades_data = []
                    for trade in result.trades:
                        trades_data.append({
                            'Entry Time': trade.entry_time.strftime('%Y-%m-%d %H:%M'),
                            'Action': trade.action,
                            'Entry': f"{trade.entry_price:.5f}",
                            'Exit': f"{trade.exit_price:.5f}" if trade.exit_price else 'N/A',
                            'SL': f"{trade.stop_loss:.5f}",
                            'TP': f"{trade.take_profit:.5f}",
                            'Profit': f"${trade.profit:.2f}" if trade.profit else 'N/A',
                            'Profit %': f"{trade.profit_pct:.2f}%" if trade.profit_pct else 'N/A',
                            'Exit Reason': trade.exit_reason or 'N/A',
                            'Duration': str(trade.duration) if trade.duration else 'N/A'
                        })
                    trades_df = pd.DataFrame(trades_data)
                    st.dataframe(trades_df, use_container_width=True, height=400)
                
                # Generate and download report
                report = st.session_state.backtest_service.generate_report(result)
                st.download_button(
                    label="📥 Download Report (JSON)",
                    data=json.dumps(report, indent=2, default=str),
                    file_name=f"backtest_{backtest_symbol}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json",
                    mime="application/json",
                    key="download_report"
                )
            
            # Score Optimization Section
            st.divider()
            st.subheader("📊 Score Optimization")
            st.caption("Test multiple confluence scores to find the optimal threshold for this asset")
            
            opt_col1, opt_col2 = st.columns(2)
            
            with opt_col1:
                opt_symbol = st.selectbox(
                    "Symbol",
                    options=watchlist if 'watchlist' in locals() else [backtest_symbol],
                    index=0,
                    key="opt_symbol"
                )
                
                opt_timeframe = st.selectbox(
                    "Timeframe",
                    options=["M5", "M15", "H1", "H4"],
                    index=1,  # Default to M15
                    key="opt_timeframe"
                )
                
                opt_start_date = st.date_input(
                    "Start Date",
                    value=datetime.now().date() - timedelta(days=30),
                    key="opt_start_date"
                )
                
                opt_end_date = st.date_input(
                    "End Date",
                    value=datetime.now().date(),
                    key="opt_end_date"
                )
            
            with opt_col2:
                opt_score_min = st.number_input(
                    "Min Score",
                    min_value=0,
                    max_value=100,
                    value=10,
                    step=5,
                    key="opt_score_min"
                )
                
                opt_score_max = st.number_input(
                    "Max Score",
                    min_value=0,
                    max_value=100,
                    value=100,
                    step=5,
                    key="opt_score_max"
                )
                
                opt_score_step = st.number_input(
                    "Score Step",
                    min_value=1,
                    max_value=20,
                    value=5,
                    step=1,
                    key="opt_score_step"
                )
                
                opt_criteria = st.selectbox(
                    "Optimization Criteria",
                    options=["profit_factor", "win_rate", "sharpe_ratio", "total_profit", "balanced"],
                    format_func=lambda x: {
                        "profit_factor": "Profit Factor",
                        "win_rate": "Win Rate",
                        "sharpe_ratio": "Sharpe Ratio",
                        "total_profit": "Total Profit",
                        "balanced": "Balanced"
                    }[x],
                    index=0,
                    key="opt_criteria"
                )
            
            if st.button("🚀 Run Optimization", key="run_optimization", type="primary"):
                if opt_score_min >= opt_score_max:
                    st.error("Min score must be less than max score")
                elif opt_start_date >= opt_end_date:
                    st.error("Start date must be before end date")
                else:
                    # Initialize optimizer if needed
                    if 'score_optimizer' not in st.session_state:
                        from services.score_optimizer import ScoreOptimizer
                        st.session_state.score_optimizer = ScoreOptimizer(st.session_state.backtest_service)
                    
                    # Convert timeframe
                    import MetaTrader5 as mt5
                    tf_map = {"M5": mt5.TIMEFRAME_M5, "M15": mt5.TIMEFRAME_M15, "H1": mt5.TIMEFRAME_H1, "H4": mt5.TIMEFRAME_H4}
                    opt_tf_constant = tf_map.get(opt_timeframe, mt5.TIMEFRAME_M15)
                    
                    # Convert dates
                    opt_start_dt = datetime.combine(opt_start_date, datetime.min.time())
                    opt_end_dt = datetime.combine(opt_end_date, datetime.max.time())
                    
                    # Progress tracking
                    progress_bar = st.progress(0)
                    status_text = st.empty()
                    status_container = st.empty()
                    
                    # Results summary container (for showing summaries as they complete)
                    results_summary_container = st.empty()
                    if 'optimization_summaries' not in st.session_state:
                        st.session_state.optimization_summaries = []
                    
                    # Stop flag for optimization
                    if 'optimization_stop_flag' not in st.session_state:
                        st.session_state.optimization_stop_flag = False
                    
                    # Create stop button container
                    stop_button_container = st.empty()
                    stop_button_placeholder = stop_button_container.container()
                    
                    def stop_optimization():
                        st.session_state.optimization_stop_flag = True
                    
                    def check_stop_flag():
                        return st.session_state.get('optimization_stop_flag', False)
                    
                    def update_opt_progress(score_idx, total_scores, message):
                        if total_scores and total_scores > 0:
                            progress = (score_idx + 1) / total_scores if score_idx is not None else 0
                            progress_bar.progress(min(progress, 1.0))
                        if message:
                            # Always update status text to show progress including candle count
                            status_text.text(message)
                            logger.debug(f"Optimization progress update: {message}")
                    
                    def show_result_summary(result_dict, score_idx, total_scores):
                        """Display summary of completed score test"""
                        score = result_dict.get('score', 'N/A')
                        total_trades = result_dict.get('total_trades', 0)
                        win_rate = result_dict.get('win_rate', 0.0)
                        total_profit = result_dict.get('total_profit', 0.0)
                        profit_factor = result_dict.get('profit_factor', 0.0)
                        
                        # Store summary
                        summary = {
                            'score': score,
                            'total_trades': total_trades,
                            'win_rate': win_rate,
                            'total_profit': total_profit,
                            'profit_factor': profit_factor,
                            'index': score_idx
                        }
                        if 'optimization_summaries' not in st.session_state:
                            st.session_state.optimization_summaries = []
                        st.session_state.optimization_summaries.append(summary)
                        
                        # Display all summaries so far (this will be called during execution)
                        # Note: Streamlit will update UI only on rerun, but we can prepare the structure
                        try:
                            with results_summary_container.container():
                                st.subheader("📊 Score Test Summaries (Updated as each score completes)")
                                summaries = st.session_state.get('optimization_summaries', [])
                                for idx, summ in enumerate(summaries):
                                    with st.expander(f"Score {summ['score']} ({summ['index']+1}/{total_scores}) - {summ['total_trades']} trades, PF: {summ['profit_factor']:.2f}", expanded=(idx == len(summaries) - 1)):
                                        col1, col2, col3, col4 = st.columns(4)
                                        with col1:
                                            st.metric("Total Trades", summ['total_trades'])
                                        with col2:
                                            st.metric("Win Rate", f"{summ['win_rate']:.2%}")
                                        with col3:
                                            st.metric("Total Profit", f"${summ['total_profit']:,.2f}")
                                        with col4:
                                            st.metric("Profit Factor", f"{summ['profit_factor']:.2f}")
                        except Exception as e:
                            # If container update fails during execution, just log it
                            logger.debug(f"Could not update summary container during execution: {e}")
                    
                    # Show stop button
                    with stop_button_placeholder:
                        if st.button("⏹️ Stop Optimization", key="stop_optimization", type="secondary"):
                            stop_optimization()
                    
                    # Reset stop flag and summaries at start
                    st.session_state.optimization_stop_flag = False
                    st.session_state.optimization_summaries = []
                    
                    # Run optimization with status
                    with st.status("Running optimization... This may take a while.", expanded=True) as status:
                        try:
                            opt_results = st.session_state.score_optimizer.optimize_confluence_score(
                                symbol=opt_symbol,
                                timeframe=opt_tf_constant,
                                start_date=opt_start_dt,
                                end_date=opt_end_dt,
                                score_min=opt_score_min,
                                score_max=opt_score_max,
                                score_step=opt_score_step,
                                volume=backtest_volume if 'backtest_volume' in locals() else 0.01,
                                progress_callback=update_opt_progress,
                                stop_flag=check_stop_flag,
                                result_callback=show_result_summary
                            )
                            
                            if st.session_state.optimization_stop_flag:
                                status.update(label="Optimization stopped by user", state="error")
                            else:
                                status.update(label="Optimization completed!", state="complete")
                        except Exception as e:
                            status.update(label=f"Optimization error: {e}", state="error")
                            raise
                        
                        # Find optimal score
                        optimal = st.session_state.score_optimizer.find_optimal_score(
                            opt_results, criteria=opt_criteria
                        )
                        
                        # Clear progress indicators and stop button
                        progress_bar.empty()
                        status_text.empty()
                        status_container.empty()
                        stop_button_container.empty()
                        st.session_state.optimization_stop_flag = False
                    
                    # Store results in session state
                    st.session_state.optimization_results = {
                        'results': opt_results,
                        'optimal': optimal,
                        'symbol': opt_symbol,
                        'timeframe': opt_timeframe,
                        'date_range': f"{opt_start_date} to {opt_end_date}",
                        'criteria': opt_criteria
                    }
                    st.rerun()
            
            # Display optimization results
            if 'optimization_results' in st.session_state:
                opt_data = st.session_state.optimization_results
                
                # Clear summaries container (will show full results now)
                if 'results_summary_container' in locals():
                    results_summary_container.empty()
                
                st.success(f"✅ Optimization Complete! Optimal Score: **{opt_data['optimal']['optimal_score']}** ({opt_data['optimal']['reasoning']})")
                
                # Show all score summaries
                if 'optimization_summaries' in st.session_state and st.session_state.optimization_summaries:
                    st.subheader("📊 All Score Test Summaries")
                    summaries = st.session_state.optimization_summaries
                    for idx, summ in enumerate(summaries):
                        is_optimal = summ['score'] == opt_data['optimal']['optimal_score']
                        expander_label = f"Score {summ['score']} ({summ['index']+1}/{len(summaries)}) - {summ['total_trades']} trades, PF: {summ['profit_factor']:.2f}"
                        if is_optimal:
                            expander_label += " ⭐ OPTIMAL"
                        
                        with st.expander(expander_label, expanded=is_optimal):
                            col1, col2, col3, col4 = st.columns(4)
                            with col1:
                                st.metric("Total Trades", summ['total_trades'])
                            with col2:
                                st.metric("Win Rate", f"{summ['win_rate']:.2%}")
                            with col3:
                                st.metric("Total Profit", f"${summ['total_profit']:,.2f}")
                            with col4:
                                st.metric("Profit Factor", f"{summ['profit_factor']:.2f}")
                    
                    st.divider()
                
                # Results table
                st.subheader("Optimization Results")
                results_df = pd.DataFrame(opt_data['results'])
                # Format columns for display
                display_df = results_df[['score', 'total_trades', 'win_rate', 'total_profit', 
                                        'profit_factor', 'max_drawdown_pct', 'sharpe_ratio']].copy()
                display_df['win_rate'] = display_df['win_rate'].apply(lambda x: f"{x:.2%}")
                display_df['total_profit'] = display_df['total_profit'].apply(lambda x: f"${x:,.2f}")
                display_df['profit_factor'] = display_df['profit_factor'].apply(lambda x: f"{x:.2f}")
                display_df['max_drawdown_pct'] = display_df['max_drawdown_pct'].apply(lambda x: f"{x:.2f}%")
                display_df['sharpe_ratio'] = display_df['sharpe_ratio'].apply(lambda x: f"{x:.2f}")
                
                # Highlight optimal score with better contrast
                optimal_score = opt_data['optimal']['optimal_score']
                def highlight_optimal(row):
                    if row['score'] == optimal_score:
                        # Use darker green background with white text for better readability
                        return ['background-color: #28a745; color: white; font-weight: bold'] * len(row)
                    return [''] * len(row)
                
                st.dataframe(
                    display_df.style.apply(highlight_optimal, axis=1),
                    use_container_width=True
                )
                
                # Chart: Score vs. Key Metric
                st.subheader(f"Score vs. {opt_data['criteria'].replace('_', ' ').title()}")
                metric_map = {
                    'profit_factor': 'profit_factor',
                    'win_rate': 'win_rate',
                    'sharpe_ratio': 'sharpe_ratio',
                    'total_profit': 'total_profit',
                    'balanced': 'balanced_score'
                }
                
                metric_key = metric_map.get(opt_data['criteria'], 'profit_factor')
                
                if metric_key in results_df.columns:
                    fig_opt = go.Figure()
                    fig_opt.add_trace(go.Scatter(
                        x=results_df['score'],
                        y=results_df[metric_key],
                        mode='lines+markers',
                        name=opt_data['criteria'].replace('_', ' ').title(),
                        line=dict(color='#1f77b4', width=2),
                        marker=dict(size=8)
                    ))
                    
                    # Highlight optimal point
                    if optimal_score:
                        opt_row = results_df[results_df['score'] == optimal_score]
                        if not opt_row.empty:
                            fig_opt.add_trace(go.Scatter(
                                x=[optimal_score],
                                y=[opt_row[metric_key].iloc[0]],
                                mode='markers',
                                name='Optimal',
                                marker=dict(size=15, color='red', symbol='star'),
                                showlegend=True
                            ))
                    
                    fig_opt.update_layout(
                        xaxis_title="Confluence Score",
                        yaxis_title=opt_data['criteria'].replace('_', ' ').title(),
                        height=400,
                        hovermode='x unified'
                    )
                    st.plotly_chart(fig_opt, use_container_width=True)
                
                # Detailed Analysis of Optimal Score
                st.divider()
                st.subheader(f"📊 Detailed Analysis: Optimal Score {optimal_score}")
                
                optimal_result = opt_data['optimal'].get('optimal_result')
                if optimal_result and optimal_result.get('trades'):
                    optimal_trades = optimal_result.get('trades', [])
                    
                    # Key metrics for optimal score
                    opt_col1, opt_col2, opt_col3, opt_col4 = st.columns(4)
                    with opt_col1:
                        st.metric("Total Trades", optimal_result.get('total_trades', 0))
                    with opt_col2:
                        win_rate_val = optimal_result.get('win_rate', 0)
                        if isinstance(win_rate_val, float):
                            st.metric("Win Rate", f"{win_rate_val:.2%}")
                        else:
                            st.metric("Win Rate", f"{win_rate_val}")
                    with opt_col3:
                        st.metric("Profit Factor", f"{optimal_result.get('profit_factor', 0):.2f}")
                    with opt_col4:
                        st.metric("Total Profit", f"${optimal_result.get('total_profit', 0):,.2f}")
                    
                    opt_col5, opt_col6, opt_col7, opt_col8 = st.columns(4)
                    with opt_col5:
                        st.metric("Avg Profit", f"${optimal_result.get('avg_profit', 0):,.2f}")
                    with opt_col6:
                        st.metric("Avg Loss", f"${optimal_result.get('avg_loss', 0):,.2f}")
                    with opt_col7:
                        st.metric("Max Drawdown", f"{optimal_result.get('max_drawdown_pct', 0):.2f}%")
                    with opt_col8:
                        st.metric("Sharpe Ratio", f"{optimal_result.get('sharpe_ratio', 0):.2f}")
                    
                    # Trades table for optimal score
                    st.subheader("Trade Details")
                    if optimal_trades:
                        trades_data_detailed = []
                        for trade in optimal_trades:
                            # Handle both Trade dataclass and dict formats
                            if hasattr(trade, 'entry_time'):
                                # Trade dataclass
                                entry_time = trade.entry_time.strftime('%Y-%m-%d %H:%M') if hasattr(trade.entry_time, 'strftime') else str(trade.entry_time)
                                action = trade.action
                                entry_price = f"{trade.entry_price:.5f}" if hasattr(trade, 'entry_price') else 'N/A'
                                exit_price = f"{trade.exit_price:.5f}" if hasattr(trade, 'exit_price') and trade.exit_price else 'N/A'
                                sl = f"{trade.stop_loss:.5f}" if hasattr(trade, 'stop_loss') else 'N/A'
                                tp = f"{trade.take_profit:.5f}" if hasattr(trade, 'take_profit') else 'N/A'
                                profit = f"${trade.profit:.2f}" if hasattr(trade, 'profit') and trade.profit is not None else '$0.00'
                                profit_pct = f"{trade.profit_pct:.2f}%" if hasattr(trade, 'profit_pct') and trade.profit_pct is not None else '0.00%'
                                exit_reason = trade.exit_reason if hasattr(trade, 'exit_reason') and trade.exit_reason else 'N/A'
                                duration = str(trade.duration) if hasattr(trade, 'duration') and trade.duration else 'N/A'
                            else:
                                # Dict format
                                entry_time = trade.get('entry_time', 'N/A')
                                if isinstance(entry_time, datetime):
                                    entry_time = entry_time.strftime('%Y-%m-%d %H:%M')
                                action = trade.get('action', 'N/A')
                                entry_price = f"{trade.get('entry_price', 0):.5f}"
                                exit_price = f"{trade.get('exit_price', 0):.5f}" if trade.get('exit_price') else 'N/A'
                                sl = f"{trade.get('stop_loss', 0):.5f}"
                                tp = f"{trade.get('take_profit', 0):.5f}"
                                profit_val = trade.get('profit', 0) or 0
                                profit = f"${profit_val:.2f}"
                                profit_pct_val = trade.get('profit_pct', 0) or 0
                                profit_pct = f"{profit_pct_val:.2f}%"
                                exit_reason = trade.get('exit_reason', 'N/A')
                                duration = str(trade.get('duration', 'N/A'))
                            
                            trades_data_detailed.append({
                                'Entry Time': entry_time,
                                'Action': action,
                                'Entry Price': entry_price,
                                'Exit Price': exit_price,
                                'SL': sl,
                                'TP': tp,
                                'Profit': profit,
                                'Profit %': profit_pct,
                                'Exit Reason': exit_reason,
                                'Duration': duration
                            })
                        
                        trades_df_detailed = pd.DataFrame(trades_data_detailed)
                        st.dataframe(trades_df_detailed, use_container_width=True, height=400)
                        
                        # Statistics by trade outcome
                        st.subheader("Trade Statistics")
                        winning_trades = [t for t in optimal_trades if (hasattr(t, 'profit') and t.profit and t.profit > 0) or (isinstance(t, dict) and t.get('profit', 0) and t.get('profit', 0) > 0)]
                        losing_trades = [t for t in optimal_trades if (hasattr(t, 'profit') and t.profit and t.profit < 0) or (isinstance(t, dict) and t.get('profit', 0) and t.get('profit', 0) < 0)]
                        
                        stat_col1, stat_col2, stat_col3 = st.columns(3)
                        with stat_col1:
                            if winning_trades:
                                wins_profit = [t.profit if hasattr(t, 'profit') else t.get('profit', 0) for t in winning_trades]
                                avg_win = sum(wins_profit) / len(winning_trades)
                                max_win = max(wins_profit)
                                st.metric("Average Win", f"${avg_win:.2f}")
                                st.metric("Max Win", f"${max_win:.2f}")
                            else:
                                st.info("No winning trades")
                        with stat_col2:
                            if losing_trades:
                                losses_profit = [t.profit if hasattr(t, 'profit') else t.get('profit', 0) for t in losing_trades]
                                avg_loss = sum(losses_profit) / len(losing_trades)
                                max_loss = min(losses_profit)
                                st.metric("Average Loss", f"${avg_loss:.2f}")
                                st.metric("Max Loss", f"${max_loss:.2f}")
                            else:
                                st.info("No losing trades")
                        with stat_col3:
                            if winning_trades and losing_trades:
                                wins_profit = [t.profit if hasattr(t, 'profit') else t.get('profit', 0) for t in winning_trades]
                                losses_profit = [t.profit if hasattr(t, 'profit') else t.get('profit', 0) for t in losing_trades]
                                avg_win = sum(wins_profit) / len(winning_trades)
                                avg_loss = abs(sum(losses_profit) / len(losing_trades))
                                win_loss_ratio = avg_win / avg_loss if avg_loss != 0 else 0
                                st.metric("Win/Loss Ratio", f"{win_loss_ratio:.2f}")
                            else:
                                st.info("N/A")
                    else:
                        st.info("No trades found for optimal score")
                else:
                    st.info("No detailed trade information available for optimal score")
                
                # Save and download optimization results
                col_save1, col_save2 = st.columns(2)
                
                with col_save1:
                    if st.button("💾 Save Results", key="save_opt_results"):
                        st.session_state.data_storage.save_optimization_results(opt_data)
                        st.success("Optimization results saved!")
                
                with col_save2:
                    json_str = json.dumps(opt_data, indent=2, default=str)
                    st.download_button(
                        label="📥 Download JSON",
                        data=json_str,
                        file_name=f"optimization_{opt_data['symbol']}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json",
                        mime="application/json",
                        key="download_json_opt"
                    )
                
                # Show previous optimizations
                st.subheader("📚 Previous Optimizations")
                prev_results = st.session_state.data_storage.load_optimization_results()
                
                if prev_results:
                    prev_df = pd.DataFrame([
                        {
                            'Symbol': r.get('symbol', 'N/A'),
                            'Timeframe': r.get('timeframe', 'N/A'),
                            'Date Range': r.get('date_range', 'N/A'),
                            'Optimal Score': r.get('optimal', {}).get('optimal_score', 'N/A'),
                            'Criteria': r.get('criteria', 'N/A'),
                            'Saved At': r.get('saved_at', 'N/A')[:19] if r.get('saved_at') else 'N/A'
                        }
                        for r in prev_results[:10]  # Show last 10
                    ])
                    st.dataframe(prev_df, use_container_width=True)
                    
                    if st.button("Clear Previous Optimizations", key="clear_prev_opt"):
                        try:
                            import os
                            filepath = os.path.join(st.session_state.data_storage.data_dir, "optimization_results.json")
                            if os.path.exists(filepath):
                                os.remove(filepath)
                            st.success("Previous optimizations cleared!")
                            st.rerun()
                        except Exception as e:
                            st.error(f"Error clearing optimizations: {e}")
                else:
                    st.info("No previous optimizations found")
            
    except Exception as e:
        logger.error(f"Error in Smart Money tab: {e}")
        st.error(f"Error loading Smart Money data: {e}")


def main():
    """Main application"""
    # Inject custom CSS
    inject_custom_css()
    
    st.title("📈 MetaTrader 5 Dashboard")
    
    # Render sidebar
    render_sidebar()
    
    # Get account info and check alerts
    account_info = get_account_info()
    
    # Check alerts if account info is available
    if account_info:
        # Check margin warning
        margin_level = account_info.get('margin_level', 0)
        if margin_level > 0:
            st.session_state.alert_service.check_margin_warning(margin_level)
        
        # Update equity tracking
        equity = account_info.get('equity', 0)
        if equity > 0:
            st.session_state.profit_manager.update_equity_tracking(equity)
        
        # Check financial alerts (based on account equity)
        current_profit = account_info.get('profit', 0)
        account_equity = account_info.get('equity', 0)
        st.session_state.alert_service.check_financial_alerts(current_profit, account_equity)
    
    # Main tabs
    tab1, tab2, tab3, tab4, tab5, tab6 = st.tabs([
        "📊 Overview",
        "📈 Positions", 
        "💹 Asset Analysis",
        "🧠 Smart Money",
        "📊 Trading Performance",
        "🔔 Alerts & Automation"
    ])
    
    with tab1:
        render_overview_tab(account_info)
    
    with tab2:
        render_positions_tab(account_info)
    
    with tab3:
        render_assets_tab()
    
    with tab4:
        render_smart_money_tab()
    
    with tab5:
        render_performance_tab()
    
    with tab6:
        render_alerts_tab()
    
    # Auto-refresh logic for Overview tab
    # The marker _overview_tab_marker is set inside render_overview_tab()
    # Since Streamlit renders all tabs but only shows the active one,
    # we check if the marker exists (meaning Overview tab was rendered)
    # and if auto-refresh is enabled
    # Note: This will refresh whenever Overview tab content is rendered,
    # which happens when Overview is the active tab
    if (st.session_state.get('_overview_tab_marker', False) and 
        st.session_state.get('auto_refresh_enabled', True)):
        refresh_interval = st.session_state.get('refresh_interval', 1.0)
        # Clear the marker to avoid immediate re-triggering
        st.session_state._overview_tab_marker = False
        # Use a small delay to allow UI to render, then refresh
        time.sleep(refresh_interval)
        st.rerun()


if __name__ == "__main__":
    main()

