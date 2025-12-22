"""Smart Money tab - Core rendering logic for Smart Money Analysis"""
import streamlit as st
import pandas as pd
import plotly.graph_objects as go
from datetime import datetime, timedelta
import logging
import MetaTrader5 as mt5

from utils.constants import COMMON_TIMEFRAMES, TIMEFRAME_MAP


logger = logging.getLogger(__name__)


def render_smart_money_tab():
    """Render Smart Money Analysis tab"""
    
    # Load config
    config = st.session_state.data_storage.load_smart_money_config()
    
    # Sidebar controls
    with st.sidebar:
        st.header("📊 Smart Money Settings")
        
        # Watchlist is used for analysis and alerts across all assets
        watchlist = st.session_state.data_storage.load_watchlist()
        if not watchlist:
            st.warning("Add symbols to watchlist first")
            return

        # Timeframe selection
        timeframe_options = COMMON_TIMEFRAMES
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
        
        # Recent signals (across watchlist)
        st.divider()
        st.subheader("Recent Signals")
        recent_signals = st.session_state.data_storage.get_smart_money_signals(limit=10)
        if recent_signals:
            rows = []
            for s in recent_signals:
                action = s.get('action')
                rows.append({
                    'Time': s.get('timestamp', ''),
                    'Symbol': s.get('symbol', ''),
                    'Action': action,
                    'Entry': s.get('entry_price', None),
                    'Score': s.get('confluence_score', 0),
                })
            df_recent = pd.DataFrame(rows)
            if 'Entry' in df_recent.columns:
                df_recent['Entry'] = df_recent['Entry'].apply(lambda v: f"{v:.5f}" if isinstance(v, (int, float)) else v)
            st.dataframe(df_recent, use_container_width=True, hide_index=True)
        else:
            st.caption("No signals yet")
    
    # Main chart area
    if not st.session_state.mt5_service.connected:
        st.warning("⚠️ MT5 not connected. Chart data may not be available.")
        return

    # Symbol selection moved out of Smart Money Settings (settings are watchlist-wide)
    selected_symbol = st.selectbox(
        "Symbol",
        options=watchlist,
        key="sm_symbol_main"
    )
    
    # Note: Removed automatic rerun on new bar detection
    # This was causing constant flickering. Chart updates on user interaction
    # or when user manually refreshes. Smart Money analysis is point-in-time
    # and doesn't require constant real-time updates like Profit Management.
    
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
        
        # Generate signal (pass data_storage to save signal)
        signal = st.session_state.smart_money_automation.generate_signal(
            selected_symbol,
            selected_timeframe,
            smart_money_data,
            data_storage=st.session_state.data_storage
        )
        
        # Display current signal if exists
        if signal:
            _display_signal(signal)
        
        # Get historical signals for this symbol
        historical_signals = st.session_state.data_storage.get_smart_money_signals(
            limit=100, 
            symbol=selected_symbol
        )
        
        # Get active price alerts for this symbol
        all_price_alerts = st.session_state.price_alert_service.get_price_alerts()
        symbol_price_alerts = [a for a in all_price_alerts if a.get('symbol') == selected_symbol and a.get('enabled', True)]
        
        # Create and display chart
        df = smart_money_data['data']
        fig = st.session_state.smart_money_visualizer.create_chart(
            df,
            smart_money_data,
            show_structure=show_structure,
            show_order_blocks=show_order_blocks,
            show_fair_value_gaps=show_fair_value_gaps,
            show_premium_discount=show_premium_discount,
            historical_signals=historical_signals,
            price_alerts=symbol_price_alerts
        )
        
        # Display the chart
        st.plotly_chart(fig, use_container_width=True)
        
        # Signals list below chart
        _render_signals_tab(selected_symbol)
            
        # Analysis stats
        st.divider()
        _render_analysis_tab(smart_money_data)
            
    except Exception as e:
        logger.error(f"Error in Smart Money tab: {e}")
        st.error(f"Error loading Smart Money data: {e}")


def _display_signal(signal):
    """Display the current trading signal"""
    signal_dict = {
        'symbol': signal.symbol,
        'action': signal.action,
        'entry_price': signal.entry_price,
        'stop_loss': signal.stop_loss,
        'take_profit': signal.take_profit,
        'timeframe': signal.timeframe,
        'confluences': signal.confluences,
        'confluence_score': signal.confluence_score,
        'timestamp': signal.timestamp.strftime("%Y-%m-%d %H:%M:%S"),
        'reasoning': signal.reasoning
    }
    
    # Display signal
    action_color = "green" if signal.action == "BUY" else "red"
    from utils.emojis import BUY, SELL
    action_icon = BUY if signal.action == "BUY" else SELL
    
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


def _render_signals_tab(selected_symbol):
    """Render the signals tab content"""
    st.header("Trading Signals")
    all_signals = st.session_state.data_storage.get_smart_money_signals(limit=50, symbol=selected_symbol)
    
    if all_signals:
        # Deduplicate signals (same symbol, action, timeframe, price)
        unique_signals = []
        seen = set()
        for s in all_signals:
            # Create a unique key for the signal
            price = round(s.get('entry_price', 0), 5)
            # Use date to distinguish if very far apart? 
            # User wants "not repeated in the list", implying valid duplicates (different times) are bad if identical.
            # So just deduplicate by content.
            key = (s.get('symbol'), s.get('action'), s.get('timeframe'), price)
            
            if key not in seen:
                seen.add(key)
                unique_signals.append(s)
        
        signals_df = pd.DataFrame(unique_signals)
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


def _render_analysis_tab(smart_money_data):
    """Render the analysis tab content"""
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
