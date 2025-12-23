"""Smart Money tab - Smart Money Concepts Analysis

Architecture:
- Uses SmartMoneyTabService for config and signals data
- Sidebar config uses streamlined pattern
- Main chart area with signal display
- Uses @st.fragment for flicker-free signal list updates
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
    """Render sidebar controls and return config + ui_settings"""
    with st.sidebar:
        st.header("📊 Smart Money Settings")
        
        # Symbol selection
        watchlist = service.get_watchlist()
        if not watchlist:
            st.warning("Add symbols to watchlist first")
            return None, None
        
        ui_config = service.load_ui_config()
        
        # Basic settings
        selected_symbol = st.selectbox("Symbol", watchlist, key="sm_symbol")
        
        tf_index = COMMON_TIMEFRAMES.index(ui_config.default_timeframe) if ui_config.default_timeframe in COMMON_TIMEFRAMES else 1
        selected_tf = st.selectbox("Timeframe", COMMON_TIMEFRAMES, index=tf_index, key="sm_tf")
        
        candles = st.slider("Candles", 200, 5000, ui_config.default_candles_count, 50, key="sm_candles")
        
        st.divider()
        
        # Visual elements
        st.subheader("Visual Elements")
        show_structure = st.checkbox("Structure Lines", ui_config.show_structure, key="sm_structure")
        show_ob = st.checkbox("Order Blocks", ui_config.show_order_blocks, key="sm_ob")
        show_fvg = st.checkbox("Fair Value Gaps", ui_config.show_fair_value_gaps, key="sm_fvg")
        show_zones = st.checkbox("Premium/Discount Zones", ui_config.show_premium_discount, key="sm_zones")
        
        st.divider()
        
        # Automation
        st.subheader("Automation")
        auto_exec = st.checkbox("Auto Execution Mode", ui_config.auto_execution_enabled, key="sm_auto_exec",
                               help="Enable automatic trade execution")
        min_score = st.slider("Min Confluence Score", 0, 100, ui_config.min_confluence_score, key="sm_score")
        volume = st.number_input("Default Volume", 0.01, 100.0, ui_config.default_volume, 0.01, "%.2f", key="sm_vol")
        alerts = st.checkbox("Signal Alerts", ui_config.signal_alerts_enabled, key="sm_alerts")
        
        # Day trading settings
        st.divider()
        with st.expander("⚡ Day Trading (ATR-based)", expanded=False):
            day_trade = st.checkbox("Use ATR-based SL/TP", ui_config.day_trading_enabled, key="sm_day")
            atr_period = st.number_input("ATR Period", 10, 30, ui_config.atr_period, disabled=not day_trade, key="sm_atr")
            c1, c2 = st.columns(2)
            with c1:
                sl_mult = st.number_input("SL Multiplier", 0.5, 5.0, ui_config.sl_atr_multiplier, 0.1, disabled=not day_trade, key="sm_sl_mult")
            with c2:
                tp_mult = st.number_input("TP Multiplier", 1.0, 10.0, ui_config.tp_atr_multiplier, 0.1, disabled=not day_trade, key="sm_tp_mult")
        
        # Build and save config
        new_config = {
            'default_timeframe': selected_tf,
            'default_candles_count': candles,
            'show_structure': show_structure,
            'show_order_blocks': show_ob,
            'show_fair_value_gaps': show_fvg,
            'show_premium_discount': show_zones,
            'auto_execution_enabled': auto_exec,
            'min_confluence_score': min_score,
            'default_volume': volume,
            'signal_alerts_enabled': alerts,
            'day_trading_enabled': day_trade,
            'atr_period': atr_period,
            'sl_atr_multiplier': sl_mult,
            'tp_atr_multiplier': tp_mult
        }
        service.save_config(new_config)
        
        # Update automation service
        automation = st.session_state.smart_money_automation
        automation.auto_execution_enabled = auto_exec
        automation.min_confluence_score = min_score
        automation.signal_alerts_enabled = alerts
        automation.day_trading_enabled = day_trade
        
        # Recent signals
        st.divider()
        st.subheader("Recent Signals")
        _render_recent_signals(service, selected_symbol)
        
        ui_settings = {
            'symbol': selected_symbol,
            'timeframe': TF_MAP.get(selected_tf, mt5.TIMEFRAME_H1),
            'tf_label': selected_tf,
            'candles': candles,
            'show_structure': show_structure,
            'show_ob': show_ob,
            'show_fvg': show_fvg,
            'show_zones': show_zones
        }
        
        return new_config, ui_settings


def _render_recent_signals(service, symbol):
    """Render recent signals in sidebar"""
    signals = service.list_historical_signals(symbol=symbol, limit=5)
    if signals:
        for s in signals[:5]:
            icon = "🟢" if s.get('action') == 'BUY' else "🔴"
            st.text(f"{icon} {s.get('action')} - Score: {s.get('confluence_score', 0)}")
            st.caption(s.get('timestamp', '')[:19] if s.get('timestamp') else '')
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
    c4.metric("Volume", f"{getattr(signal, 'volume', 0.1):.2f}")
    
    # Methods
    entry_method = getattr(signal, 'entry_method', 'current_price')
    sl_method = getattr(signal, 'stop_loss_method', 'default')
    method_labels = {'order_block': 'Order Block', 'fvg': 'Fair Value Gap', 'current_price': 'Current Price',
                    'structure': 'Structure', 'combined': 'Combined', 'default': 'Default'}
    
    c1, c2 = st.columns(2)
    c1.caption(f"**Entry Method:** {method_labels.get(entry_method, entry_method)}")
    c2.caption(f"**SL Method:** {method_labels.get(sl_method, sl_method)}")
    
    # Alert status
    if getattr(signal, 'alerted', False):
        st.info("🔔 Signal alert sent")
    else:
        st.warning("⚠️ Alert not sent")
        if st.button("🔔 Send Alert Now", key="sm_send_alert"):
            st.session_state.smart_money_automation.alert_new_signal(signal)
            signal.alerted = True
            st.rerun()
    
    st.info(f"**Reasoning:** {signal.reasoning}")
    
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
    trend = swing.get('trend', 'NEUTRAL')
    structures = len(swing.get('structures', []))
    order_blocks = len(sm_data.get('swing_order_blocks', []))
    
    c1, c2, c3 = st.columns(3)
    c1.metric("Market Trend", trend)
    c2.metric("Structures Detected", structures)
    c3.metric("Order Blocks", order_blocks)
