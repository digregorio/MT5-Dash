"""MetaTrader 5 Dashboard - Main Streamlit Application

Features:
- Real-time profit monitoring with background service
- SL/TP automation that works regardless of UI state
- Flicker-free UI updates using Streamlit fragments
"""
import streamlit as st
import logging
import time

from config import MT5_PATH, MT5_LOGIN, MT5_PASSWORD, MT5_SERVER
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
from services.config_manager import ConfigManager
from services.trade_safety_service import TradeSafetyService
from services.notification_service import NotificationService
from services.state_store import get_state_store
from services.metrics import get_metrics_service
from services.alerts_tab_service import AlertsTabService
from services.assets_tab_service import AssetsTabService
from services.smart_money_tab_service import SmartMoneyTabService
from services.positions_service import PositionsService
from services.signal_archive_service import SignalArchiveService
from services.signals_service import SignalsService
from services.indicators import IndicatorScanner, DivergenceIndicator, DivergenceConfig
from utils.theme import inject_custom_css
from utils.session_state import init_session_state, init_session_state_value, get_or_default

# Import tabs
from tabs import (
    render_overview_tab,
    render_positions_tab,
    render_assets_tab,
    render_alerts_tab,
    render_smart_money_tab,
    render_backtester_tab,
    render_performance_tab,
    render_signals_tab,
)

logger = logging.getLogger(__name__)

# Page configuration
st.set_page_config(
    page_title="MetaTrader 5 Dashboard",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="expanded"
)

# Inject custom CSS
inject_custom_css()

# Initialize session state services
def initialize_services():
    """Initialize all services in session state with dependency injection"""
    
    # Data Storage (base service, no dependencies) - SINGLE INSTANCE
    data_storage = init_session_state('data_storage', DataStorage)
    
    # MT5 Service (base service)
    mt5_service = init_session_state('mt5_service', MT5Service)
    # Initialize MT5 if not already connected
    if not mt5_service.connected:
        success, error_msg = mt5_service.initialize(
            path=MT5_PATH if MT5_PATH else "",
            login=MT5_LOGIN,
            password=MT5_PASSWORD if MT5_PASSWORD else "",
            server=MT5_SERVER if MT5_SERVER else ""
        )
        init_session_state_value('mt5_error', error_msg if not success else None)
    
    # PERF: Eagerly populate StateStore so UI has data immediately
    if mt5_service.connected:
        _eagerly_populate_state_store(mt5_service)
    
    # Position Manager (depends on MT5Service)
    init_session_state('position_manager', PositionManager, mt5_service)
    
    # Asset Service (depends on MT5Service)
    asset_service = init_session_state('asset_service', AssetService, mt5_service)
    
    # Alert Service (depends on DataStorage - INJECTED)
    alert_service = init_session_state('alert_service', AlertService, data_storage)
    
    # Profit Manager (depends on MT5Service, PositionManager, DataStorage - INJECTED)
    profit_manager = init_session_state(
        'profit_manager', 
        ProfitManager, 
        mt5_service,
        st.session_state.position_manager,
        data_storage
    )
    
    # Price Alert Service (depends on AlertService, DataStorage - INJECTED)
    init_session_state(
        'price_alert_service',
        PriceAlertService,
        alert_service,
        data_storage
    )
    
    # Smart Money Service (depends on AssetService)
    smart_money_service = init_session_state('smart_money_service', SmartMoneyService, asset_service)
    
    # Smart Money Automation (depends on SmartMoneyService, MT5Service, AlertService)
    if 'smart_money_automation' not in st.session_state:
        from services.smart_money_automation import SmartMoneyAutomation
        st.session_state.smart_money_automation = SmartMoneyAutomation(
            smart_money_service,
            mt5_service,
            alert_service
        )
    
    # Smart Money Visualizer (no dependencies)
    init_session_state('smart_money_visualizer', SmartMoneyVisualizer)
    
    # Backtest Service (depends on SmartMoneyService, AssetService)
    if 'backtest_service' not in st.session_state:
        from services.backtest import BacktestService
        st.session_state.backtest_service = BacktestService(
            smart_money_service,
            asset_service
        )
    
    # History Service (no dependencies - uses MT5 directly)
    init_session_state('history_service', HistoryService)
    
    # Trade Automation (depends on MT5Service, PositionManager, AlertService, DataStorage - INJECTED)
    init_session_state(
        'trade_automation',
        TradeAutomation,
        mt5_service,
        st.session_state.position_manager,
        alert_service,
        data_storage
    )
    
    # =========================================================================
    # TAB-SPECIFIC SERVICES
    # These encapsulate non-UI logic for each tab, keeping tabs focused on rendering
    # =========================================================================
    
    # Alerts Tab Service
    if 'alerts_tab_service' not in st.session_state:
        st.session_state.alerts_tab_service = AlertsTabService(
            data_storage=data_storage,
            asset_service=asset_service,
            price_alert_service=st.session_state.price_alert_service,
            alert_service=alert_service
        )
    
    # Assets Tab Service
    if 'assets_tab_service' not in st.session_state:
        st.session_state.assets_tab_service = AssetsTabService(
            data_storage=data_storage,
            asset_service=asset_service,
            mt5_service=mt5_service,
            price_alert_service=st.session_state.price_alert_service
        )
    
    # Smart Money Tab Service
    if 'smart_money_tab_service' not in st.session_state:
        st.session_state.smart_money_tab_service = SmartMoneyTabService(
            data_storage=data_storage,
            price_alert_service=st.session_state.price_alert_service
        )
    
    # Positions Service
    if 'positions_service' not in st.session_state:
        st.session_state.positions_service = PositionsService(
            st.session_state.position_manager
        )
    
    # Signal Archive Service (for signal persistence)
    if 'signal_archive_service' not in st.session_state:
        st.session_state.signal_archive_service = SignalArchiveService(data_storage)
    
    # Signal-related services (only if enabled)
    from config import ENABLE_SIGNALS
    if ENABLE_SIGNALS:
        # Signals Service (for signals tab - ensures persistence across sessions)
        if 'signals_service' not in st.session_state:
            st.session_state.signals_service = SignalsService(
                data_storage=data_storage,
                asset_service=asset_service,
                signal_archive_service=st.session_state.signal_archive_service
            )
        
        # Indicator Scanner (for divergence, pattern alerts)
        if 'indicator_scanner' not in st.session_state:
            import MetaTrader5 as mt5
            
            indicator_scanner = IndicatorScanner(
                data_storage=data_storage,
                asset_service=asset_service,
                alert_service=alert_service,
                mt5_service=mt5_service
            )
            
            # Register Divergence Indicators for multiple timeframes (M15, H1, H4)
            divergence_m15 = DivergenceIndicator(DivergenceConfig(
                oscillator='rsi',
                oscillator_length=14,
                zigzag_length=13,
                timeframe=mt5.TIMEFRAME_M15,
                timeframe_label='M15'
            ))
            indicator_scanner.register(divergence_m15)
            
            divergence_h1 = DivergenceIndicator(DivergenceConfig(
                oscillator='rsi',
                oscillator_length=14,
                zigzag_length=13,
                timeframe=mt5.TIMEFRAME_H1,
                timeframe_label='H1'
            ))
            indicator_scanner.register(divergence_h1)
            
            divergence_h4 = DivergenceIndicator(DivergenceConfig(
                oscillator='rsi',
                oscillator_length=14,
                zigzag_length=13,
                timeframe=mt5.TIMEFRAME_H4,
                timeframe_label='H4'
            ))
            indicator_scanner.register(divergence_h4)
            
            st.session_state.indicator_scanner = indicator_scanner
    
    # Initialize UI state variables with defaults
    init_session_state_value('selected_positions', [])
    init_session_state_value('position_type_filter', "All")
    init_session_state_value('profit_filter', "All")
    init_session_state_value('selected_symbols', [])
    init_session_state_value('auto_refresh_enabled', True)
    init_session_state_value('refresh_interval', 0.5)
    init_session_state_value('bt_strategy_select', "SMC Trend Following (New Logic)")
    
    # Initialize take_profit_target from config using ConfigManager (same as stop_loss)
    config_manager = ConfigManager(data_storage, 'alerts')
    if 'take_profit_target' not in st.session_state:
        st.session_state.take_profit_target = config_manager.get('automation', 'take_profit_value', default=100.0)
    
    # Initialize stop_loss_target from config using ConfigManager
    if 'stop_loss_target' not in st.session_state:
        st.session_state.stop_loss_target = config_manager.get('automation', 'stop_loss_value', default=100.0)
    
    # Initialize Background Services (Safety + Notification)
    _initialize_background_services(
        mt5_service=mt5_service,
        profit_manager=profit_manager,
        trade_automation=st.session_state.trade_automation,
        alert_service=alert_service,
        history_service=st.session_state.history_service,
        smart_money_automation=st.session_state.smart_money_automation,
        smart_money_service=smart_money_service,
        indicator_scanner=st.session_state.get('indicator_scanner')
    )


def _eagerly_populate_state_store(mt5_service):
    """Populate StateStore immediately to avoid UI showing 'Initializing'.
    
    PERF: This eliminates the delay between app startup and first background
    service cycle, ensuring the Profit Management section has data instantly.
    """
    from services.state_store import get_state_store
    state_store = get_state_store()
    
    try:
        account_info = mt5_service.get_account_info()
        if account_info:
            state_store.update_account_data(
                balance=account_info.get('balance'),
                equity=account_info.get('equity'),
                margin=account_info.get('margin'),
                free_margin=account_info.get('free_margin'),
                margin_level=account_info.get('margin_level'),
                credit=account_info.get('credit'),
                total_swap=0.0,  # Will be calculated by background service from open positions
                currency=account_info.get('currency'),
                leverage=account_info.get('leverage'),
                server=account_info.get('server')
            )
            
            # Also populate initial profit data
            profit = account_info.get('profit', 0.0)
            state_store.update_profit_data(
                current_profit=profit,
                max_profit=profit,
                min_profit=profit
            )
            logger.info(f"StateStore eagerly populated: balance={account_info.get('balance')}, profit={profit}")
    except Exception as e:
        logger.warning(f"Failed to eagerly populate StateStore: {e}")


def _initialize_background_services(
    mt5_service,
    profit_manager,
    trade_automation,
    alert_service,
    history_service,
    smart_money_automation,
    smart_money_service,
    indicator_scanner=None
):
    """Initialize and start background monitoring services.
    
    SPLIT ARCHITECTURE:
    1. TradeSafetyService: CRITICAL. Handles SL/TP and Zero Seeker.
    2. NotificationService: NON-CRITICAL. Handles alerts, scanning, UI updates.
    """
    
    # 1. Start Critical Safety Service
    if 'trade_safety_service' not in st.session_state:
        safety_service = TradeSafetyService(
            mt5_service=mt5_service,
            trade_automation=trade_automation,
            alert_service=alert_service
        )
        st.session_state.trade_safety_service = safety_service
        if not safety_service.is_running:
            safety_service.start()
            logger.info("TradeSafetyService started")
    
    # 2. Create RealtimeScanner for multi-strategy signal generation
    if 'realtime_scanner' not in st.session_state:
        from services.realtime_scanner import RealtimeScanner
        realtime_scanner = RealtimeScanner(
            data_storage=st.session_state.data_storage,
            asset_service=st.session_state.asset_service,
            price_alert_service=st.session_state.price_alert_service,
            smart_money_service=smart_money_service,
            smart_money_automation=smart_money_automation,
            mt5_service=mt5_service,
            default_sm_interval_s=60.0,  # 60s multi-strategy scan
            indicator_scanner=indicator_scanner
        )
        st.session_state.realtime_scanner = realtime_scanner
        logger.info("RealtimeScanner initialized for multi-strategy scanning")
            
    # 3. Start Notification Service (with RealtimeScanner)
    if 'notification_service' not in st.session_state:
        notif_service = NotificationService(
            mt5_service=mt5_service,
            profit_manager=profit_manager,
            alert_service=alert_service,
            price_alert_service=st.session_state.price_alert_service,
            data_storage=st.session_state.data_storage,
            history_service=history_service,
            smart_money_automation=smart_money_automation,
            smart_money_service=smart_money_service,
            indicator_scanner=indicator_scanner,
            realtime_scanner=st.session_state.get('realtime_scanner')  # Pass scanner
        )
        st.session_state.notification_service = notif_service
        if not notif_service.is_running:
            notif_service.start()
            logger.info("NotificationService started with multi-strategy scanner")


@st.fragment
def render_sidebar():
    """Render the sidebar with settings and quick actions"""
    st.header("⚙️ Settings")
    
    # Connection status
    if st.session_state.mt5_service.connected:
        st.success("✓ Connected to MT5")
    else:
        st.error("✗ Not connected to MT5")
        if 'mt5_error' in st.session_state and st.session_state.mt5_error:
            st.warning(f"Error: {st.session_state.mt5_error}")
        
        st.info("**Troubleshooting:**\n1. Ensure MT5 terminal is running\n2. Log into your MT5 account\n3. Check MT5 path in config if needed")
        
        if st.button("🔄 Retry Connection", type="primary"):
            success, error_msg = st.session_state.mt5_service.initialize(
                path=MT5_PATH if MT5_PATH else "",
                login=MT5_LOGIN,
                password=MT5_PASSWORD if MT5_PASSWORD else "",
                server=MT5_SERVER if MT5_SERVER else ""
            )
            if success:
                st.session_state.mt5_error = None
                st.success("Connection successful!")
                st.rerun()
            else:
                st.session_state.mt5_error = error_msg
                st.error(f"Connection failed: {error_msg}")
    
    st.divider()
    
    # Quick Actions
    with st.expander("🔄 Quick Actions", expanded=False):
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
                value=st.session_state.get('refresh_interval', 0.5),
                step=0.5,
                key="sidebar_refresh_interval"
            )
            st.session_state.refresh_interval = refresh_interval
        
        if st.button("🔄 Manual Refresh", use_container_width=True):
            st.rerun()
    
    st.divider()
    
    # Take Profit & Stop Loss Settings
    with st.expander("💰 Take Profit & Stop Loss", expanded=False):
        # Get current profit for validation
        from services.state_store import get_state_store
        state_store = get_state_store()
        current_profit = state_store.get_profit_data().current_profit
        
        st.write("**Take Profit (TP)**")
        st.caption("Auto-close when profit >= Target. Can be negative (recovery).")
        
        # Take Profit Inputs
        col_tp_val, col_tp_en = st.columns([2, 1])
        
        with col_tp_val:
            # Value can be negative (recovery) or positive, just not zero
            tp_current = float(st.session_state.trade_automation.take_profit_value)
            take_profit_target = st.number_input(
                "Value ($)",
                value=tp_current if tp_current != 0 else 100.0,
                step=10.0,
                format="%.2f",
                key="sidebar_tp_value",
                label_visibility="collapsed"
            )
        
        with col_tp_en:
            tp_enabled = st.checkbox(
                "Enable",
                value=st.session_state.trade_automation.take_profit_enabled,
                key="sidebar_tp_enabled"
            )
            
        st.divider()
        
        st.write("**Stop Loss (SL)**")
        st.caption("Auto-close when profit <= Target. Positive = Stop in Profit.")
        
        # Stop Loss Inputs
        col_sl_val, col_sl_en = st.columns([2, 1])
        
        with col_sl_val:
            # Value can be negative or positive, just not zero
            sl_current = float(st.session_state.trade_automation.stop_loss_value)
            stop_loss_target = st.number_input(
                "Value ($)",
                value=sl_current if sl_current != 0 else 100.0,
                step=10.0,
                format="%.2f",
                key="sidebar_sl_value",
                label_visibility="collapsed"
            )
            
        with col_sl_en:
            sl_enabled = st.checkbox(
                "Enable",
                value=st.session_state.trade_automation.stop_loss_enabled,
                key="sidebar_sl_enabled"
            )
        
        # Validate new settings before applying
        validation = st.session_state.trade_automation.validate_sl_tp_settings(
            sl_value=stop_loss_target,
            tp_value=take_profit_target,
            current_profit=current_profit,
            sl_enabled=sl_enabled,
            tp_enabled=tp_enabled
        )
        
        # Show validation warnings/errors
        for warning in validation.get('warnings', []):
            st.error(f"⛔ {warning['message']}")
        
        # Determine what changed
        tp_value_changed = take_profit_target != st.session_state.trade_automation.take_profit_value
        tp_enabled_changed = tp_enabled != st.session_state.trade_automation.take_profit_enabled
        sl_value_changed = stop_loss_target != st.session_state.trade_automation.stop_loss_value
        sl_enabled_changed = sl_enabled != st.session_state.trade_automation.stop_loss_enabled
        
        # Only apply changes if validation passes for enabling actions
        if tp_value_changed or tp_enabled_changed:
            # Check if trying to enable an invalid TP
            tp_has_error = any(w['field'] == 'take_profit' for w in validation.get('warnings', []))
            
            if tp_enabled_changed and tp_enabled and tp_has_error:
                # Revert the enable attempt
                st.warning("⚠️ Take Profit não foi ativado devido à validação.")
            else:
                # Safe to apply - either disabling, changing value, or valid enable
                st.session_state.trade_automation.set_take_profit(tp_enabled, value=take_profit_target)
                st.session_state.take_profit_target = take_profit_target
                if tp_enabled_changed:
                    st.rerun()
        
        if sl_value_changed or sl_enabled_changed:
            # Check if trying to enable an invalid SL 
            sl_has_error = any(w['field'] == 'stop_loss' for w in validation.get('warnings', []))
            
            if sl_enabled_changed and sl_enabled and sl_has_error:
                # Revert the enable attempt
                st.warning("⚠️ Stop Loss não foi ativado devido à validação.")
            else:
                # Safe to apply - either disabling, changing value, or valid enable
                st.session_state.trade_automation.set_stop_loss(sl_enabled, value=stop_loss_target)
                st.session_state.stop_loss_target = stop_loss_target
                if sl_enabled_changed:
                    st.rerun()
    
    st.divider()
    
    # Alert Settings
    with st.expander("🔔 Alert Settings", expanded=False):
        # Desktop Notifications
        desktop_enabled = st.checkbox(
            "Enable Desktop Notifications",
            value=st.session_state.alert_service.enable_desktop,
            key="sidebar_desktop_notifications",
            help="Show desktop popup notifications"
        )
        
        if desktop_enabled != st.session_state.alert_service.enable_desktop:
            st.session_state.alert_service.enable_desktop = desktop_enabled
            # Use ConfigManager for cleaner code
            config_manager = ConfigManager(st.session_state.data_storage, 'alerts')
            config_manager.set('alert_settings', 'desktop_enabled', value=desktop_enabled)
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
                    st.json(status)
        
        st.divider()

        # Mobile Notifications (ntfy.sh)
        ntfy_enabled = st.checkbox(
            "Enable Mobile Notifications",
            value=st.session_state.alert_service.enable_ntfy,
            key="sidebar_ntfy_notifications",
            help="Send push notifications to phone via ntfy.sh"
        )
        
        if ntfy_enabled != st.session_state.alert_service.enable_ntfy:
            st.session_state.alert_service.enable_ntfy = ntfy_enabled
            # Use ConfigManager to save setting
            config_manager = ConfigManager(st.session_state.data_storage, 'alerts')
            config_manager.set('alert_settings', 'ntfy_enabled', value=ntfy_enabled)
            if ntfy_enabled:
                st.success("Mobile notifications enabled!")
            else:
                st.info("Mobile notifications disabled")
        
        if st.button("📱 Test Mobile Notification", key="sidebar_test_ntfy", help="Test ntfy.sh push notification"):
            import random
            emojis = ["🚀", "💰", "📈", "🔔", "✅"]
            emoji = random.choice(emojis)
            
            # Send high priority test
            result = st.session_state.alert_service.send_ntfy_notification(
                f"{emoji} Test Notification",
                "This is a test notification from MT5 Dashboard. If you see this, mobile alerts are working!",
                priority="high",
                tags=["test_tube", "mobile_phone"]
            )
            
            if result:
                st.success("Test notification queued! Check your phone.")
            else:
                st.error("Failed to queue notification. Check ntfy configuration.")
        
        st.divider()
        
        # Sound Alerts
        sound_enabled = st.checkbox(
            "Enable Sound Alerts",
            value=st.session_state.alert_service.enable_sound,
            help="Enable/disable all sound alerts",
            key="sidebar_sound_enabled"
        )
        if sound_enabled != st.session_state.alert_service.enable_sound:
            st.session_state.alert_service.enable_sound = sound_enabled
            # Use ConfigManager for cleaner code
            config_manager = ConfigManager(st.session_state.data_storage, 'alerts')
            config_manager.set('alert_settings', 'sound_enabled', value=sound_enabled)
        
        if st.button("🔊 Test Sound Alert", key="sidebar_test_sound"):
            if st.session_state.alert_service.send_sound_alert(1000, 500, "default"):
                st.success("Sound alert played!")
            else:
                st.warning("Sound alert failed.")
    



def main():
    """Main application entry point"""
    
    # Initialize services
    initialize_services()
    
    # Render sidebar
    with st.sidebar:
        render_sidebar()
    
    # Main tabs
    # Note: account_info removed - tabs read from StateStore instead (updated by background service)
    # Main tabs
    # Note: account_info removed - tabs read from StateStore instead (updated by background service)
    tabs = st.tabs([
        "📊 Overview",
        "📡 Signals",
        "📈 Positions",
        "💹 Asset Analysis",
        "🧠 Smart Money",
        "📊 Trading Performance",
        "🧪 Backtest & Optimizer",
        "🔔 Alerts & Automation",
        "🐞 Debug"
    ])
    
    # Render tabs
    with tabs[0]:
        render_overview_tab()
    
    with tabs[1]:
        render_signals_tab()
    
    with tabs[2]:
        render_positions_tab()
    
    with tabs[3]:
        render_assets_tab()
    
    with tabs[4]:
        render_smart_money_tab()
    
    with tabs[5]:
        render_performance_tab()
    
    with tabs[6]:
        render_backtester_tab() 
    
    with tabs[7]:
        render_alerts_tab()

    with tabs[8]:
        from tabs.debug_tab import render_debug_tab
        render_debug_tab()
    



if __name__ == "__main__":
    main()

