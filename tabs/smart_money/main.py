"""Smart Money tab - IVR Strategy Analysis

Simplified interface focused on IVR (Institutional Value Reversal) strategy.
Uses M15 timeframe for entry signals with H4 context.
"""
import streamlit as st
import pandas as pd
import logging
import MetaTrader5 as mt5

from utils.constants import COMMON_TIMEFRAMES

logger = logging.getLogger(__name__)

# Timeframe mapping
TF_MAP = {
    'M5': mt5.TIMEFRAME_M5,
    'M15': mt5.TIMEFRAME_M15,
    'H1': mt5.TIMEFRAME_H1,
    'H4': mt5.TIMEFRAME_H4
}


def render_smart_money_tab():
    """Render Smart Money Analysis tab"""
    service = st.session_state.smart_money_tab_service
    
    # Sidebar configuration
    config, ui_settings = _render_sidebar(service)
    if config is None:
        return
    
    # Main chart area
    _render_main_content(service, config, ui_settings)


def _render_sidebar(service):
    """Render simplified sidebar controls"""
    with st.sidebar:
        st.header("📊 IVR Signal Monitor")
        
        # Symbol selection
        watchlist = service.get_watchlist()
        if not watchlist:
            st.warning("Add symbols to watchlist first (Assets tab)")
            return None, None
        
        ui_config = service.load_ui_config()
        
        # Core Settings
        selected_symbol = st.selectbox("Symbol", watchlist, key="sm_symbol")
        
        # Default to M15 for IVR
        m15_index = COMMON_TIMEFRAMES.index("M15") if "M15" in COMMON_TIMEFRAMES else 1
        default_idx = COMMON_TIMEFRAMES.index(ui_config.default_timeframe) if ui_config.default_timeframe in COMMON_TIMEFRAMES else m15_index
        selected_tf = st.selectbox("Timeframe", COMMON_TIMEFRAMES, index=default_idx, key="sm_tf")
        
        # Strategy selector
        st.divider()
        strategy_options = ["IVR (Institutional Value Reversal)", "SMC (Smart Money Concepts)"]
        strategy_idx = 0 if ui_config.strategy_mode == "IVR" else 1
        strategy_choice = st.selectbox("Strategy", strategy_options, index=strategy_idx, key="sm_strategy")
        strategy_mode = "IVR" if "IVR" in strategy_choice else "SMC"
        
        # Timeframe warning for IVR
        if strategy_mode == "IVR" and selected_tf != "M15":
            st.warning("⚠️ IVR requires M15. H4 context is fetched automatically.")
        
        # Alerts & Execution
        st.divider()
        st.subheader("🔔 Signals & Execution")
        
        # Multi-strategy selection for signal generation
        from services.backtest.strategy_registry import STRATEGY_REGISTRY
        strategy_display_names = {
            'IVRStrategy': 'IVR',
            'IVRScalpStrategy': 'IVR Scalping',
            'SMCLiquidityRaidsStrategy': 'SMC Liquidity Raids',
            'BTCLiquidationRaidStrategy': 'BTC Liquidation Raid',
        }
        all_strategies = list(STRATEGY_REGISTRY.keys())
        display_to_class = {v: k for k, v in strategy_display_names.items()}
        
        # Load current active strategies from config
        current_config = service.data_storage.load_smart_money_config()
        active_strategies = current_config.get('active_strategies_for_signals', ['IVRStrategy'])
        
        # Map to display names, filtering only valid ones
        all_display_options = list(strategy_display_names.values())
        active_display = [strategy_display_names.get(s, s) for s in active_strategies if s in strategy_display_names]
        
        # Ensure default values exist in options (prevent Streamlit index error)
        valid_defaults = [d for d in active_display if d in all_display_options]
        if not valid_defaults:
            valid_defaults = ['IVR']  # Fallback to IVR if no valid defaults
        
        selected_display = st.multiselect(
            "Active Strategies for Signals",
            options=all_display_options,
            default=valid_defaults,
            key="sm_active_strategies",
            help="Select which strategies will generate trading signals"
        )
        
        # Convert display names back to class names
        selected_strategies = [display_to_class.get(d, d) for d in selected_display]
        
        alerts = st.checkbox("Enable Signal Alerts", ui_config.signal_alerts_enabled, key="sm_alerts")
        auto_exec = st.checkbox("Auto Execute Trades", ui_config.auto_execution_enabled, key="sm_auto_exec",
                               help="⚠️ Automatically execute signals")
        
        if auto_exec:
            volume = st.number_input("Trade Volume", 0.01, 10.0, ui_config.default_volume, 0.01, key="sm_vol")
        else:
            volume = ui_config.default_volume
        
        # Chart Options (collapsed)
        st.divider()
        with st.expander("📈 Chart Options", expanded=False):
            candles = st.slider("Candles", 200, 3000, ui_config.default_candles_count, 100, key="sm_candles")
            show_structure = st.checkbox("Structure Lines", ui_config.show_structure, key="sm_structure")
            show_ob = st.checkbox("Order Blocks", ui_config.show_order_blocks, key="sm_ob")
            show_fvg = st.checkbox("Fair Value Gaps", ui_config.show_fair_value_gaps, key="sm_fvg")
            show_zones = st.checkbox("Premium/Discount Zones", ui_config.show_premium_discount, key="sm_zones")
        
        # Default candles if not in expander
        if 'sm_candles' not in st.session_state:
            candles = ui_config.default_candles_count
        else:
            candles = st.session_state.sm_candles
        
        # Build and save config (simplified - removed legacy fields)
        new_config = {
            'default_timeframe': selected_tf,
            'default_candles_count': candles,
            'show_structure': show_structure,
            'show_order_blocks': show_ob,
            'show_fair_value_gaps': show_fvg,
            'show_premium_discount': show_zones,
            'auto_execution_enabled': auto_exec,
            'min_confluence_score': 0,  # IVR doesn't use this
            'default_volume': volume,
            'signal_alerts_enabled': alerts,
            'strategy_mode': strategy_mode,
            'active_strategies_for_signals': selected_strategies,  # Multi-strategy signal generation
        }
        service.save_config(new_config)
        
        # Update automation service
        automation = st.session_state.smart_money_automation
        automation.auto_execution_enabled = auto_exec
        automation.min_confluence_score = 0  # IVR uses 0
        automation.signal_alerts_enabled = alerts
        automation.strategy_mode = strategy_mode
        
        # Recent signals
        st.divider()
        st.subheader("Recent Signals")
        _render_recent_signals(service, selected_symbol)
        
        ui_settings = {
            'symbol': selected_symbol,
            'timeframe': TF_MAP.get(selected_tf, mt5.TIMEFRAME_M15),
            'tf_label': selected_tf,
            'candles': candles,
            'show_structure': show_structure,
            'show_ob': show_ob,
            'show_fvg': show_fvg,
            'show_zones': show_zones
        }
        
        return new_config, ui_settings


def _render_recent_signals(service, symbol):
    """Render recent signals in sidebar - IVR focused"""
    signals = service.list_historical_signals(symbol=symbol, limit=5)
    if signals:
        for s in signals[:5]:
            icon = "🟢" if s.get('action') == 'BUY' else "🔴"
            entry = s.get('entry_price', 0)
            entry_str = f"{entry:.5f}" if isinstance(entry, (int, float)) and entry > 0 else "N/A"
            timestamp = s.get('timestamp', '')[:16].replace('T', ' ') if s.get('timestamp') else ''
            st.text(f"{icon} {s.get('action')} @ {entry_str}")
            st.caption(timestamp)
    else:
        st.caption("No signals yet")


def _render_main_content(service, config, ui_settings):
    """Render main chart and analysis content"""
    if not st.session_state.mt5_service.connected:
        st.warning("⚠️ MT5 not connected. Chart data may not be available.")
        return
    
    try:
        symbol = ui_settings['symbol']
        timeframe = ui_settings['timeframe']
        candles = ui_settings['candles']
        
        # Get Smart Money data
        sm_data = st.session_state.smart_money_service.get_all_data(symbol, timeframe, count=candles)
        
        if not sm_data or sm_data.get('data') is None:
            st.warning(f"No data available for {symbol}")
            return
        
        data_df = sm_data.get('data')
        if hasattr(data_df, 'empty') and data_df.empty:
            st.warning(f"No data available for {symbol}")
            return
        
        # Generate signal
        signal = st.session_state.smart_money_automation.generate_signal(
            symbol, timeframe, sm_data,
            data_storage=st.session_state.data_storage
        )
        
        if signal:
            _display_signal(signal)
        
        # Get historical signals
        historical = service.list_historical_signals(symbol=symbol, limit=100)
        
        # Create and display chart
        fig = st.session_state.smart_money_visualizer.create_chart(
            data_df, sm_data,
            show_structure=ui_settings['show_structure'],
            show_order_blocks=ui_settings['show_ob'],
            show_fair_value_gaps=ui_settings['show_fvg'],
            show_premium_discount=ui_settings['show_zones'],
            historical_signals=historical
        )
        st.plotly_chart(fig, use_container_width=True)
        
        # Signals list
        _render_signals_section(service, symbol)
        
        # Analysis
        st.divider()
        _render_analysis_section(sm_data)
        
    except Exception as e:
        logger.error(f"Error in Smart Money tab: {e}")
        st.error(f"Error loading Smart Money data: {e}")


def _display_signal(signal):
    """Display current trading signal"""
    icon = "🟢" if signal.action == "BUY" else "🔴"
    st.success(f"{icon} **{signal.action} Signal** - Score: {signal.confluence_score}/100")
    
    # Metrics row
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Entry", f"{signal.entry_price:.5f}")
    c2.metric("Stop Loss", f"{signal.stop_loss:.5f}")
    c3.metric("Take Profit", f"{signal.take_profit:.5f}")
    c4.metric("Volume", f"{getattr(signal, 'volume', 0.01):.2f}")
    
    # Alert status
    if getattr(signal, 'alerted', False):
        st.info("🔔 Signal alert sent")
    else:
        st.warning("⚠️ Alert not sent")
        if st.button("🔔 Send Alert Now", key="sm_send_alert"):
            st.session_state.smart_money_automation.alert_new_signal(signal)
            signal.alerted = True
            st.rerun()
    
    if signal.reasoning:
        # Ensure reasoning is a string (prevents React error #185)
        st.info(f"**Reasoning:** {str(signal.reasoning)}")
    
    # Action buttons
    c1, c2 = st.columns(2)
    with c1:
        if st.button(f"✅ Execute {signal.action}", type="primary", key="sm_exec"):
            result = st.session_state.smart_money_automation.execute_trade_suggestion(signal)
            if result.get('success'):
                st.success("Trade executed!")
            else:
                st.error(f"Failed: {result.get('error', 'Unknown')}")
    with c2:
        if st.button("❌ Dismiss", key="sm_dismiss"):
            st.rerun()


@st.fragment
def _render_signals_section(service, symbol):
    """Render signals list (fragment for flicker-free updates)"""
    st.header("Trading Signals")
    
    signals_df = service.list_symbol_signals_deduped_df(symbol=symbol, limit=50)
    
    if signals_df.empty:
        st.info("No signals generated yet")
        return
    
    # Select and format columns
    cols = ['timestamp', 'action', 'entry_price', 'stop_loss', 'take_profit', 'confluence_score', 'timeframe']
    display_cols = [c for c in cols if c in signals_df.columns]
    display_df = signals_df[display_cols].copy()
    display_df.columns = [c.replace('_', ' ').title() for c in display_df.columns]
    
    st.dataframe(display_df, use_container_width=True)


def _render_analysis_section(sm_data):
    """Render analysis metrics"""
    st.header("Analysis")
    
    swing = sm_data.get('swing_structure', {})
    # Ensure trend is a string (prevents React error #185)
    trend = str(swing.get('trend', 'NEUTRAL'))
    structures = len(swing.get('structures', []))
    order_blocks = len(sm_data.get('swing_order_blocks', []))
    
    c1, c2, c3 = st.columns(3)
    c1.metric("Market Trend", trend)
    c2.metric("Structures Detected", structures)
    c3.metric("Order Blocks", order_blocks)

