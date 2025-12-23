"""MetaTrader 5 Dashboard - Main Streamlit Application"""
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
from services.realtime_scanner import RealtimeScanner
from services.signals_service import SignalsService
from services.signal_archive_service import SignalArchiveService
from services.positions_service import PositionsService
from services.assets_tab_service import AssetsTabService
from services.alerts_tab_service import AlertsTabService
from services.smart_money_tab_service import SmartMoneyTabService
from utils.theme import inject_custom_css
from utils.session_state import init_session_state, init_session_state_value, get_or_default

# Import tabs
from tabs import (
    render_overview_tab,
    render_positions_tab,
    render_assets_tab,
    render_alerts_tab,
    render_smart_money_tab,
    render_signals_tab,
    render_backtester_tab,
    render_performance_tab,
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
    
    # Smart Money Automation (depends on SmartMoneyService, MT5Service, AlertService, DataStorage - INJECTED)
    if 'smart_money_automation' not in st.session_state:
        from services.smart_money_automation import SmartMoneyAutomation
        st.session_state.smart_money_automation = SmartMoneyAutomation(
            smart_money_service,
            mt5_service,
            alert_service,
            data_storage
        )
    
    # Smart Money Visualizer (no dependencies)
    init_session_state('smart_money_visualizer', SmartMoneyVisualizer)

    # Realtime scanner (watchlist-driven background tasks)
    if 'realtime_scanner' not in st.session_state:
        st.session_state.realtime_scanner = RealtimeScanner(
            data_storage=data_storage,
            asset_service=asset_service,
            price_alert_service=st.session_state.price_alert_service,
            smart_money_service=smart_money_service,
            smart_money_automation=st.session_state.smart_money_automation,
            mt5_service=mt5_service,
        )
    
    # Signal archive service (depends on DataStorage)
    init_session_state('signal_archive_service', SignalArchiveService, data_storage)

    # Signals Service (depends on DataStorage + AssetService + SignalArchiveService)
    init_session_state(
        'signals_service',
        SignalsService,
        data_storage,
        asset_service,
        st.session_state.signal_archive_service,
    )

    # Positions Service (depends on PositionManager)
    init_session_state('positions_service', PositionsService, st.session_state.position_manager)

    # Asset Analysis tab service (depends on DataStorage + AssetService + MT5 + PriceAlertService)
    init_session_state(
        'assets_tab_service',
        AssetsTabService,
        data_storage=data_storage,
        asset_service=asset_service,
        mt5_service=mt5_service,
        price_alert_service=st.session_state.price_alert_service,
    )

    # Alerts tab service (depends on DataStorage + AssetService + PriceAlertService + AlertService)
    init_session_state(
        'alerts_tab_service',
        AlertsTabService,
        data_storage=data_storage,
        asset_service=asset_service,
        price_alert_service=st.session_state.price_alert_service,
        alert_service=alert_service,
    )

    # Smart Money tab service (depends on DataStorage + PriceAlertService)
    init_session_state(
        'smart_money_tab_service',
        SmartMoneyTabService,
        data_storage=data_storage,
        price_alert_service=st.session_state.price_alert_service,
    )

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
    
    # Initialize UI state variables with defaults
    init_session_state_value('selected_positions', [])
    init_session_state_value('position_type_filter', "All")
    init_session_state_value('profit_filter', "All")
    init_session_state_value('selected_symbols', [])
    init_session_state_value('auto_refresh_enabled', True)
    init_session_state_value('refresh_interval', 0.5)
    init_session_state_value('bt_strategy_select', "SMC Trend Following (New Logic)")
    
    # Initialize take_profit_target from profit_manager
    init_session_state_value(
        'take_profit_target',
        profit_manager.take_profit_target if profit_manager.take_profit_target else 0.0
    )
    
    # Initialize stop_loss_target from config using ConfigManager
    if 'stop_loss_target' not in st.session_state:
        config_manager = ConfigManager(data_storage, 'alerts')
        st.session_state.stop_loss_target = config_manager.get('automation', 'stop_loss_value', default=0.0)


def render_sidebar():
    """Render the sidebar with settings and quick actions"""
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
                value=st.session_state.get('refresh_interval', 0.5),
                step=0.5,
                key="sidebar_refresh_interval"
            )
            st.session_state.refresh_interval = refresh_interval
        
        if st.button("🔄 Manual Refresh", use_container_width=True):
            st.rerun()
    
    st.sidebar.divider()
    
    # Take Profit Settings
    with st.sidebar.expander("💰 Take Profit Settings", expanded=False):
        take_profit_target = st.number_input(
            "Take Profit Target",
            min_value=0.0,
            value=float(st.session_state.take_profit_target),
            step=10.0,
            format="%.2f",
            key="sidebar_take_profit_target"
        )
        
        if take_profit_target != st.session_state.take_profit_target:
            st.session_state.take_profit_target = take_profit_target
            st.session_state.profit_manager.set_take_profit_target(take_profit_target if take_profit_target > 0 else None)
        
        auto_close_enabled = st.checkbox(
            "Auto Close on Target",
            value=st.session_state.profit_manager.auto_close_enabled,
            key="sidebar_auto_close"
        )
        
        if auto_close_enabled != st.session_state.profit_manager.auto_close_enabled:
            st.session_state.profit_manager.enable_auto_close(auto_close_enabled)
    
    st.sidebar.divider()
    
    # Alert Settings
    with st.sidebar.expander("🔔 Alert Settings", expanded=False):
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
    
    # Watchlist Quick Access
    watchlist = st.session_state.data_storage.load_watchlist()
    if watchlist:
        with st.sidebar.expander("📋 Watchlist Quick Access", expanded=False):
            for symbol in watchlist[:5]:  # Show last 5
                st.text(symbol)


def main():
    """Main application entry point"""
    
    # Initialize services
    initialize_services()

    @st.fragment(run_every=float(st.session_state.get('refresh_interval', 1.0)))
    def _run_background_tasks() -> None:
        try:
            scanner = st.session_state.get('realtime_scanner')
            if scanner is not None:
                scanner.run_watchlist_tasks()
        except Exception as e:
            logger.exception("Error running background watchlist tasks: %s", e)

    _run_background_tasks()
    
    # Render sidebar
    render_sidebar()
    
    # Get account info
    account_info = None
    if st.session_state.mt5_service.connected:
        account_info = st.session_state.mt5_service.get_account_info()
    # Main tabs - Order: Overview -> Signals -> Positions
    tab1, tab2, tab3, tab4, tab5, tab6, tab7, tab8 = st.tabs([
        "\U0001F4CA Overview",
        "\U0001F4E1 Signals",
        "\U0001F4C8 Positions",
        "\U0001F4B9 Asset Analysis",
        "\U0001F9E0 Smart Money",
        "\U0001F4CA Trading Performance",
        "\U0001F52C Backtest & Optimizer",
        "\U0001F514 Alerts & Automation",
    ])

    # Render tabs
    with tab1:
        render_overview_tab(account_info)

    with tab2:
        render_signals_tab()

    with tab3:
        render_positions_tab(account_info)

    with tab4:
        render_assets_tab()

    with tab5:
        render_smart_money_tab()

    with tab6:
        render_performance_tab()

    with tab7:
        render_backtester_tab()

    with tab8:
        render_alerts_tab()
    



if __name__ == "__main__":
    main()

