"""Backtester Tab - IVR Strategy Backtesting Interface

Simplified interface for the IVR (Institutional Value Reversal) strategy.
Supports configurable TP/SL modes: Fixed R:R or ATR-based.
"""
import streamlit as st
import pandas as pd
import plotly.express as px
from datetime import datetime, timedelta
import logging
import MetaTrader5 as mt5

from utils.constants import COMMON_TIMEFRAMES

logger = logging.getLogger(__name__)

# Timeframe mapping
TF_MAP = {
    'M1': mt5.TIMEFRAME_M1,
    'M5': mt5.TIMEFRAME_M5,
    'M15': mt5.TIMEFRAME_M15,
    'H1': mt5.TIMEFRAME_H1,
    'H4': mt5.TIMEFRAME_H4
}


def render_backtester_tab():
    """Render Backtester tab - IVR only"""
    from config import ENABLE_SIGNALS
    if not ENABLE_SIGNALS:
        st.info("🧪 Sistema de backtest desabilitado. Foque nas features de automação na aba Overview.")
        st.caption("Para reativar, defina `ENABLE_SIGNALS=true` no arquivo `.env`")
        return
    
    st.header("🧪 IVR Strategy Backtester")
    st.caption("Test the Institutional Value Reversal strategy on historical data")
    
    # Configuration (includes strategy mode selector with auto-sync timeframe)
    config_result = _render_config_section()
    if config_result is None:
        return
    
    # Unpack config
    strategy_name, strategy_mode = config_result
    
    # Heuristic for IVR Scalping (until we have better metadata)
    is_scalping = "Scalping" in strategy_mode
    
    # Data Data Configuration (moved out of _render_config_section to avoid nesting depth issues)
    # Re-using previous logic structure but flattened
    with st.container(border=True):
        st.subheader("⚙️ Data Configuration")
        c1, c2, c3 = st.columns(3)
        with c1:
            watchlist = st.session_state.data_storage.load_watchlist()
            if not watchlist: watchlist = ["XAUUSD", "FAKE_DATA"]
            else:
                if "FAKE_DATA" in watchlist: watchlist.remove("FAKE_DATA")
                watchlist.append("FAKE_DATA")
                if "XAUUSD" in watchlist:
                    watchlist.remove("XAUUSD")
                    watchlist.insert(0, "XAUUSD")
            
            try:
                from utils.symbol_validator import normalize_watchlist
                watchlist, _ = normalize_watchlist(watchlist)
            except ImportError: pass
            
            default_sym_idx = watchlist.index("XAUUSD") if "XAUUSD" in watchlist else 0
            symbol = st.selectbox("Symbol", watchlist, index=default_sym_idx, key="bt_symbol")
            
        with c2:
            # Timeframe
            if "bt_tf" not in st.session_state: st.session_state.bt_tf = "M15"
            tf_label = st.selectbox("Timeframe", COMMON_TIMEFRAMES, key="bt_tf")
            
        with c3:
            d1, d2 = st.columns(2)
            with d1: start_date = st.date_input("Start", datetime.now().date() - timedelta(days=30), key="bt_start")
            with d2: end_date = st.date_input("End", datetime.now().date(), key="bt_end")

    # Data Quality Validation (collapsible)
    with st.expander("📊 Data Quality Check", expanded=False):
        _render_data_quality_card(symbol, tf_label, start_date, end_date)
    
    # IVR Strategy Settings
    _render_ivr_settings(symbol, tf_label, start_date, end_date, is_scalping, strategy_mode, strategy_name)


def _render_config_section():
    """Render configuration section with clickable strategy/mode cards"""
    
    from services.strategy_factory import StrategyFactory
    
    # Get available strategies and modes
    strategies = StrategyFactory.get_available_strategies()
    strategy_names = list(strategies.keys())
    strategy_display_names = list(strategies.values())
    modes = StrategyFactory.get_available_modes()
    mode_names = list(modes.keys())
    
    # Initialize session state with defaults
    if "bt_strategy_name" not in st.session_state:
        st.session_state.bt_strategy_name = "SMCLiquidityRaidsStrategy"
    if "bt_strategy_mode" not in st.session_state:
        st.session_state.bt_strategy_mode = "SMC Liquidity Raids (4H/M15)"
    
    with st.container(border=True):
        st.subheader("🎮 Strategy Selection")
        
        # --- STRATEGY CARDS (Clickable Boxes) ---
        st.caption("Select Strategy")
        cols = st.columns(len(strategy_names))
        
        for i, (strat_name, display_name) in enumerate(zip(strategy_names, strategy_display_names)):
            with cols[i]:
                is_selected = st.session_state.bt_strategy_name == strat_name
                
                # Short display name for card
                short_name = display_name.split("(")[0].strip()
                
                # Styled button as card
                if st.button(
                    f"{'✓ ' if is_selected else ''}{short_name}",
                    key=f"strat_btn_{strat_name}",
                    use_container_width=True,
                    type="primary" if is_selected else "secondary"
                ):
                    st.session_state.bt_strategy_name = strat_name
                    # Auto-select matching mode
                    mode_map = {
                        "SMCLiquidityRaidsStrategy": "SMC Liquidity Raids (4H/M15)",
                        "IVRStrategy": "Standard (H4/M15)",
                        "IVRScalpStrategy": "Scalping (M15/M1)",
                        "BTCLiquidationRaidStrategy": "BTC Liquidation Raids (Crypto)",
                        "LMVProtocolStrategy": "LMV Protocol (4H/M15)",
                        "ORBInstitutionalStrategy": "ORB Institutional (4H/M15)",
                        "MeanReversionStrategy": "Mean Reversion (M15)",
                        "VolatilityBreakoutStrategy": "Volatility Breakout (H1)"
                    }
                    if strat_name in mode_map:
                        st.session_state.bt_strategy_mode = mode_map[strat_name]
                    st.rerun()
        
        st.divider()
        
        # --- MODE CARDS (Clickable Boxes) ---
        st.caption("Strategy Mode")
        
        # Filter modes relevant to selected strategy (optional enhancement)
        mode_cols = st.columns(min(len(mode_names), 4))  # Max 4 per row
        
        for i, mode_name in enumerate(mode_names):
            col_idx = i % 4
            with mode_cols[col_idx] if col_idx < len(mode_cols) else mode_cols[0]:
                is_selected = st.session_state.bt_strategy_mode == mode_name
                
                # Extract short label from mode name
                short_mode = mode_name.replace("(4H/M15)", "").replace("(M15/M1)", "").replace("(Crypto)", "").strip()
                
                if st.button(
                    f"{'✓ ' if is_selected else ''}{short_mode}",
                    key=f"mode_btn_{i}",
                    use_container_width=True,
                    type="primary" if is_selected else "secondary"
                ):
                    st.session_state.bt_strategy_mode = mode_name
                    # Auto-set timeframe from mode config
                    if mode_name in modes:
                        mode_config = modes[mode_name]
                        tf_map_rev = {
                            mt5.TIMEFRAME_M1: "M1",
                            mt5.TIMEFRAME_M15: "M15", 
                            mt5.TIMEFRAME_H1: "H1",
                            mt5.TIMEFRAME_H4: "H4"
                        }
                        if hasattr(mode_config, 'entry_timeframe') and mode_config.entry_timeframe in tf_map_rev:
                            st.session_state.bt_tf = tf_map_rev[mode_config.entry_timeframe]
                    st.rerun()
        
        # Display selected mode description
        strategy_mode = st.session_state.bt_strategy_mode
        if strategy_mode in modes:
            desc = modes[strategy_mode].description
            st.info(f"📋 **{strategy_mode}**: {desc}")
    
    strategy_name = st.session_state.bt_strategy_name
    
    return strategy_name, strategy_mode
    
    # Data Configuration
    with st.container(border=True):
        st.subheader("⚙️ Data Configuration")
        
        c1, c2, c3 = st.columns(3)
        
        with c1:
            watchlist = st.session_state.data_storage.load_watchlist()
            if not watchlist:
                watchlist = ["XAUUSD", "FAKE_DATA"]
            else:
                # Ensure FAKE_DATA is LAST for testing
                if "FAKE_DATA" in watchlist:
                    watchlist.remove("FAKE_DATA")
                watchlist.append("FAKE_DATA")
                
                # Check if XAUUSD is in list and move to top (or ensure it's selected)
                if "XAUUSD" in watchlist:
                    # Optional: move to top if you want it first in list
                    watchlist.remove("XAUUSD")
                    watchlist.insert(0, "XAUUSD")
            
            # Normalize symbols (case-insensitive matching)
            try:
                from utils.symbol_validator import normalize_watchlist, validate_symbol
                watchlist, norm_warnings = normalize_watchlist(watchlist)
            except ImportError:
                norm_warnings = []
            
            # Default to XAUUSD if present
            default_sym_idx = 0
            if "XAUUSD" in watchlist:
                default_sym_idx = watchlist.index("XAUUSD")
            
            symbol = st.selectbox("Symbol", watchlist, index=default_sym_idx, key="bt_symbol")
            
            # Show symbol validation status
            try:
                from utils.symbol_validator import validate_symbol
                is_valid, msg, _ = validate_symbol(symbol)
                if not is_valid and "FAKE_DATA" not in symbol:
                    st.error(f"⚠️ {msg}")
            except ImportError:
                pass
        
        with c2:
            # Timeframe synced with strategy mode
            # Only set default index if not already set via callback
            if "bt_tf" not in st.session_state:
                current_mode = st.session_state.get("bt_strategy_mode", "Standard (H4/M15)")
                default_tf = "M1" if current_mode == "Scalping (M15/M1)" else "M15"
                st.session_state.bt_tf = default_tf
            
            tf_label = st.selectbox("Timeframe", COMMON_TIMEFRAMES, key="bt_tf")
        
        with c3:
            d1, d2 = st.columns(2)
            with d1:
                start = st.date_input("Start", datetime.now().date() - timedelta(days=30), key="bt_start")
            with d2:
                end = st.date_input("End", datetime.now().date(), key="bt_end")
    
    return symbol, tf_label, start, end, is_scalping


def _render_data_quality_card(symbol: str, tf_label: str, start_date, end_date):
    """Render data quality validation card"""
    try:
        from services.backtest.data_validator import validate_backtest_data
        import MetaTrader5 as mt5
        
        # Skip for FAKE_DATA
        if "FAKE_DATA" in symbol:
            st.success("✅ Using synthetic test data")
            return True
        
        # Map timeframe label to MT5 constant
        tf_map = {
            'M1': mt5.TIMEFRAME_M1,
            'M5': mt5.TIMEFRAME_M5,
            'M15': mt5.TIMEFRAME_M15,
            'H1': mt5.TIMEFRAME_H1,
            'H4': mt5.TIMEFRAME_H4,
        }
        timeframe = tf_map.get(tf_label, mt5.TIMEFRAME_M15)
        
        # Convert dates
        start = datetime.combine(start_date, datetime.min.time())
        end = datetime.combine(end_date, datetime.max.time())
        
        # Validate
        report = validate_backtest_data(symbol, timeframe, start, end)
        
        # Display compact card
        with st.container(border=True):
            c1, c2, c3 = st.columns([2, 2, 1])
            
            with c1:
                st.metric("Bars Available", f"{report.total_bars:,}")
            with c2:
                st.metric("Coverage", f"{report.coverage_pct:.1f}%")
            with c3:
                if report.is_valid:
                    st.success("Valid")
                else:
                    st.error("Invalid")
            
            # Show warnings/errors
            if report.errors:
                for err in report.errors:
                    st.error(f"❌ {err}")
            if report.warnings:
                for warn in report.warnings:
                    st.warning(f"⚠️ {warn}")
        
        return report.is_valid
        
    except ImportError:
        return True  # Validator not available
    except Exception as e:
        st.warning(f"⚠️ Data validation skipped: {e}")
        return True


def _render_ivr_settings(symbol, tf_label, start_date, end_date, is_scalping, strategy_mode, strategy_name="IVRStrategy"):
    
    # Strategy Parameters - Dynamic defaults based on mode
    with st.container(border=True):
        st.subheader(f"🛠️ {strategy_mode} Settings")
        
        strat_params = {}
        strat_params['is_scalping'] = is_scalping  # Pass mode to execution
        strat_params['mode'] = strategy_mode
        strat_params['strategy_name'] = strategy_name
        
        # Define defaults based on mode
        # FUTURE: Move these defaults to ModeConfig objects directly
        if is_scalping:
            # SCALPING DEFAULTS
            default_swing = 10
            default_rsi = 7
            default_ema = 20
            default_warmup = 200
            default_rr = 2.0
            default_atr_sl = 1.0
            default_atr_tp = 2.0
            swing_label = "M15 Swing Length"
            rsi_label = "M1 RSI Length"
            ema_label = "M1 EMA Length"
        elif "SMC Liquidity" in strategy_mode:
            # LIQUIDITY RAIDS DEFAULTS
            default_swing = 5
            default_rsi = 14
            default_ema = 50
            default_warmup = 500
            default_rr = 3.0
            default_atr_sl = 1.5
            default_atr_tp = 3.0
            swing_label = "M15 Swing Length (MSS)"
            rsi_label = "M15 RSI Length (Unused)"
            ema_label = "4H EMA Length"
        elif "LMV Protocol" in strategy_mode:
            # LMV PROTOCOL DEFAULTS
            default_swing = 10
            default_rsi = 14
            default_ema = 200           # EMA 200 for macro trend
            default_warmup = 2000       # EMA 200 convergence
            default_rr = 3.0
            default_atr_sl = 1.5
            default_atr_tp = 3.0
            swing_label = "Swing Window (SL)"
            rsi_label = "RSI Period (Divergence)"
            ema_label = "4H EMA Period"
        elif "ORB Institutional" in strategy_mode or "ORB" in strategy_mode:
            # ORB INSTITUTIONAL DEFAULTS
            default_swing = 5
            default_rsi = 14
            default_ema = 50            # 4H EMA for macro bias
            default_warmup = 500        # No Asia aggregation needed
            default_rr = 3.0
            default_atr_sl = 1.5
            default_atr_tp = 3.0
            swing_label = "Swing Length (Entry)"
            rsi_label = "RSI (Unused)"
            ema_label = "4H EMA Length"
        elif "BTC Liquidation" in strategy_mode:
            # BTC CRYPTO DEFAULTS
            default_swing = 5
            default_rsi = 14
            default_ema = 200           # EMA 200 for BTC macro trend
            default_warmup = 10000      # Critical: 200 H4 × 16 × 3 for convergence
            default_rr = 3.0
            default_atr_sl = 1.5
            default_atr_tp = 3.0
            swing_label = "Rolling Swing Window"
            rsi_label = "RSI (Unused)"
            ema_label = "4H EMA Period"
        elif "Mean Reversion" in strategy_mode or "Rubber Band" in strategy_mode:
            # MEAN REVERSION DEFAULTS
            default_swing = 20          # Bollinger Band period
            default_rsi = 2             # Connors RSI (ultra-short)
            default_ema = 20            # SMA for exit target
            default_warmup = 100        # ADX + BB warmup
            default_rr = 1.5            # Lower R:R typical for MR
            default_atr_sl = 3.0        # Emergency stop
            default_atr_tp = 1.0        # Not used (dynamic exit)
            swing_label = "Bollinger Period"
            rsi_label = "RSI(2) Period"
            ema_label = "SMA Exit Target"
        elif "Volatility Breakout" in strategy_mode or "Squeeze" in strategy_mode:
            # VOLATILITY BREAKOUT DEFAULTS
            default_swing = 20          # BB/KC period
            default_rsi = 12            # Momentum period
            default_ema = 20            # Keltner EMA
            default_warmup = 100        # BB + KC warmup
            default_rr = 2.0            # Trend-following R:R
            default_atr_sl = 3.0        # Chandelier multiplier
            default_atr_tp = 0          # No fixed TP (trailing)
            swing_label = "BB/KC Period"
            rsi_label = "Momentum Period"
            ema_label = "Keltner EMA"
        else:
            # STANDARD DEFAULTS (and fallback)
            default_swing = 20
            default_rsi = 14
            default_ema = 50
            default_warmup = 500
            default_rr = 3.0
            default_atr_sl = 1.5
            default_atr_tp = 3.0
            swing_label = "H4 Swing Length"
            rsi_label = "M15 RSI Length"
            ema_label = "M15 EMA Length"
        
        c1, c2, c3 = st.columns(3)
        with c1:
            strat_params['swing_length'] = st.number_input(
                swing_label, 5, 200, default_swing, 
                help="Bars for market structure detection"
            )
        with c2:
            strat_params['rsi_len'] = st.number_input(rsi_label, 3, 50, default_rsi)
            strat_params['ema_len'] = st.number_input(ema_label, 5, 200, default_ema)
        with c3:
            strat_params['rsi_ob'] = st.number_input("RSI Overbought", 50, 95, 70)
            strat_params['rsi_os'] = st.number_input("RSI Oversold", 5, 50, 30)
    
    # TP/SL Configuration
    with st.container(border=True):
        st.subheader("🎯 Take Profit / Stop Loss")
        
        # Check if strategy supports ATR-based SL
        atr_supported = not ("SMC Liquidity" in strategy_mode or "BTC Liquidation" in strategy_mode)
        
        c1, c2 = st.columns(2)
        with c1:
            sl_tp_mode = st.selectbox(
                "SL/TP Mode",
                ["Fixed R:R", "ATR-based"],
                index=1 if atr_supported else 0,
                key="bt_sl_tp_mode",
                help="Fixed R:R uses structure-based SL. ATR-based uses volatility-scaled levels."
            )
            strat_params['sl_tp_mode'] = sl_tp_mode
            
            # Warning if ATR selected but not supported
            if sl_tp_mode == "ATR-based" and not atr_supported:
                st.warning("⚠️ **Esta estratégia usa SL fixo (estrutura)**. Os multiplicadores ATR serão ignorados.")
        
        with c2:
            if sl_tp_mode == "Fixed R:R":
                strat_params['risk_reward'] = st.number_input(
                    "Risk:Reward Ratio", 1.0, 10.0, default_rr, 0.5,
                    help="TP = SL distance × this ratio"
                )
            else:  # ATR-based
                strat_params['atr_sl_mult'] = st.number_input(
                    "ATR SL Multiplier", 0.5, 5.0, default_atr_sl, 0.1,
                    help="SL = Entry ± (ATR × this multiplier)",
                    disabled=not atr_supported
                )
                strat_params['atr_tp_mult'] = st.number_input(
                    "ATR TP Multiplier", 0.5, 10.0, default_atr_tp, 0.5,
                    help="TP = Entry ± (ATR × this multiplier)",
                    disabled=not atr_supported
                )
    
    # Advanced Settings (collapsed)
    with st.expander("⚙️ Advanced Settings", expanded=False):
        c1, c2 = st.columns(2)
        with c1:
            # Dynamic warmup max based on strategy
            warmup_max = 15000 if "BTC Liquidation" in strategy_mode else 2000
            strat_params['warmup_bars'] = st.number_input(
                "Warmup Bars", 50, warmup_max, default_warmup, 50,
                help="Bars to skip before trading (indicator stabilization). BTC uses 10000 for EMA 200 convergence."
            )
            volume = st.number_input(
                "Lot Size", 0.01, 100.0, 0.10, 0.01, 
                key="bt_vol",
                help="Volume per trade. If below MT5 minimum (e.g., 0.1 for indices), it will be auto-adjusted."
            )
        with c2:
            # BTC-specific: Expansion Mode
            if "BTC Liquidation" in strategy_mode:
                expansion_mode = st.radio(
                    "Expansion Threshold Mode",
                    ["ATR", "Fixed"],
                    index=0,
                    key="bt_expansion_mode",
                    help="**ATR**: 0.5 × Daily ATR (adapts to volatility). **Fixed**: Static 0.5% threshold."
                )
                strat_params['expansion_mode'] = expansion_mode
            
            # Diagnostics
            if st.button("🔍 Check Data", key="bt_check"):
                _run_diagnostics(symbol, tf_label, start_date, end_date)

    
    st.divider()
    
    # Run Button
    col1, col2 = st.columns([1, 1])
    with col1:
        if st.button("🚀 Run Single Backtest", type="primary", key="bt_run", use_container_width=True):
            _execute_backtest(symbol, tf_label, start_date, end_date, volume, strat_params)
    
    with col2:
        if st.button("📚 Run Batch (Watchlist)", type="secondary", key="bt_run_batch", use_container_width=True):
            _execute_batch_backtest(tf_label, start_date, end_date, volume, strat_params)
    
    # Batch Results
    batch_result = st.session_state.get('last_batch_result')
    if batch_result is not None and not batch_result.empty:
        _display_batch_results()
        
    # Single Results
    if st.session_state.get('last_backtest_result'):
        _display_backtest_results()
    
    # Saved Reports Section
    _render_saved_reports_section()


def _run_diagnostics(symbol, tf_label, start_date, end_date):
    """Run data diagnostics"""
    tf = TF_MAP.get(tf_label, mt5.TIMEFRAME_H1)
    start_dt = datetime.combine(start_date, datetime.min.time())
    end_dt = datetime.combine(end_date, datetime.max.time())
    
    diagnosis = st.session_state.backtest_service._diagnose_data_issue(symbol, tf, start_dt, end_dt)
    st.json(diagnosis)


def _execute_backtest(symbol, tf_label, start_date, end_date, volume, strat_params):
    """Execute IVR backtest"""
    from services.strategy_factory import StrategyFactory
    
    tf = TF_MAP.get(tf_label, mt5.TIMEFRAME_H1)
    start_dt = datetime.combine(start_date, datetime.min.time())
    end_dt = datetime.combine(end_date, datetime.max.time())
    
    # Create Strategy via Factory
    mode_name = strat_params.get('mode', "Standard (H4/M15)")
    strategy_name_cls = strat_params.get('strategy_name', "IVRStrategy")
    
    strategy = StrategyFactory.create_strategy(
        strategy_name_cls, 
        mode_name=mode_name,
        # Pass overrides from UI
        swing_length=strat_params.get('swing_length'),
        rsi_length=strat_params.get('rsi_len'),
        rsi_overbought=strat_params.get('rsi_ob'),
        rsi_oversold=strat_params.get('rsi_os'),
        ema_length=strat_params.get('ema_len'),
        warmup_bars=strat_params.get('warmup_bars'),
        risk_reward_ratio=strat_params.get('risk_reward'),
        sl_tp_mode=strat_params.get('sl_tp_mode'),
        atr_sl_mult=strat_params.get('atr_sl_mult'),
        atr_tp_mult=strat_params.get('atr_tp_mult')
    )

    
    progress = st.progress(0)
    status = st.empty()
    
    def on_progress(current, total, msg):
        if total > 0:
            progress.progress(min(current / total, 1.0))
        status.text(msg)
    
    try:
        result = st.session_state.backtest_service.run_backtest(
            symbol=symbol, timeframe=tf, start_date=start_dt, end_date=end_dt,
            volume=volume, min_confluence_score=0,  # IVR doesn't use confluence score
            strategy=strategy, progress_callback=on_progress,
            sl_tp_config=strat_params  # Pass TP/SL config
        )
        
        st.session_state.last_backtest_result = result
        st.session_state.last_backtest_config = {
            'symbol': symbol,
            'timeframe': tf_label,
            'start_date': start_date,
            'end_date': end_date,
            'volume': volume,
            **strat_params
        }
        progress.empty()
        status.empty()
        st.success("✅ Backtest Complete!")
    except Exception as e:
        st.error(f"Backtest Failed: {e}")
        logger.error(f"Backtest Failed: {e}", exc_info=True)


def _execute_batch_backtest(tf_label, start_date, end_date, volume, strat_params):
    """Execute batch backtest on all watchlist symbols"""
    from services.strategy_factory import StrategyFactory
    
    watchlist = st.session_state.data_storage.load_watchlist()
    if not watchlist:
        st.error("Watchlist is empty!")
        return
        
    # Filter out FAKE_DATA for batch unless only one
    real_symbols = [s for s in watchlist if s != "FAKE_DATA"]
    if not real_symbols and "FAKE_DATA" in watchlist:
        real_symbols = ["FAKE_DATA"]
    
    # Determine mode
    mode_label = strat_params.get('mode', "Standard (H4/M15)")
    st.info(f"Starting batch backtest for {len(real_symbols)} symbols using **{mode_label}**...")
    
    tf = TF_MAP.get(tf_label, mt5.TIMEFRAME_H1)
    start_dt = datetime.combine(start_date, datetime.min.time())
    end_dt = datetime.combine(end_date, datetime.max.time())
    
    # Create Strategy via Factory
    strategy_name_cls = strat_params.get('strategy_name', 'IVRStrategy')
    strategy = StrategyFactory.create_strategy(
        strategy_name_cls, 
        mode_name=mode_label,
        swing_length=strat_params.get('swing_length'),
        rsi_length=strat_params.get('rsi_len'),
        rsi_overbought=strat_params.get('rsi_ob'),
        rsi_oversold=strat_params.get('rsi_os'),
        ema_length=strat_params.get('ema_len'),
        warmup_bars=strat_params.get('warmup_bars'),
        risk_reward_ratio=strat_params.get('risk_reward'),
        sl_tp_mode=strat_params.get('sl_tp_mode'),
        atr_sl_mult=strat_params.get('atr_sl_mult'),
        atr_tp_mult=strat_params.get('atr_tp_mult')
    )

    
    # Progress UI elements
    progress_bar = st.progress(0)
    status_container = st.container()
    
    # Running totals for live display
    running_totals = {
        'processed': 0,
        'success': 0,
        'no_trades': 0,
        'errors': 0,
        'total_profit': 0.0,
        'total_trades': 0
    }
    results = []
    
    for i, sym in enumerate(real_symbols):
        progress_bar.progress((i) / len(real_symbols))
        
        # Show detailed status with running totals
        with status_container:
            st.empty()  # Clear previous
            col1, col2, col3, col4 = st.columns(4)
            with col1:
                st.metric("Processing", f"{i+1}/{len(real_symbols)}")
            with col2:
                st.metric("Current", sym)
            with col3:
                st.metric("Trades Found", running_totals['total_trades'])
            with col4:
                profit_color = "normal" if running_totals['total_profit'] >= 0 else "inverse"
                st.metric("Running Profit", f"${running_totals['total_profit']:.2f}", delta_color=profit_color)
        
        try:
            # Run backtest for this symbol
            res = st.session_state.backtest_service.run_backtest(
                symbol=sym, timeframe=tf, start_date=start_dt, end_date=end_dt,
                volume=volume, min_confluence_score=0,
                strategy=strategy, progress_callback=None,
                sl_tp_config=strat_params
            )
            
            # Determine status based on results
            if res.total_trades == 0:
                # Check if it's likely a data issue or just no signals
                if hasattr(res, 'data_bars') and res.data_bars == 0:
                    result_status = "📊 No Data"
                else:
                    result_status = "⚠️ No Trades"
                    running_totals['no_trades'] += 1
            else:
                result_status = "✅ Success"
                running_totals['success'] += 1
                running_totals['total_trades'] += res.total_trades
                running_totals['total_profit'] += res.total_profit
            
            # Extract key metrics
            results.append({
                'Symbol': sym,
                'Status': result_status,
                'Total Trades': res.total_trades,
                'Win Rate': res.win_rate,
                'Profit Factor': res.profit_factor,
                'Net Profit': res.total_profit,
                'Drawdown %': res.max_drawdown_pct,
                'Sharpe': res.sharpe_ratio
            })
            
        except Exception as e:
            error_msg = str(e).lower()
            logger.error(f"Batch test failed for {sym}: {e}")
            running_totals['errors'] += 1
            
            # Determine specific error type
            if "no data" in error_msg or "no rates" in error_msg or "empty" in error_msg:
                result_status = "📊 No Data"
            elif "symbol not found" in error_msg or "invalid symbol" in error_msg:
                result_status = "❌ Invalid Symbol"
            elif "connection" in error_msg or "timeout" in error_msg:
                result_status = "❌ Connection Error"
            else:
                result_status = f"❌ Error"
            
            results.append({
                'Symbol': sym,
                'Status': result_status,
                'Total Trades': 0,
                'Win Rate': 0.0,
                'Profit Factor': 0.0,
                'Net Profit': 0.0,
                'Drawdown %': 0.0,
                'Sharpe': 0.0,
                'Error Details': str(e)[:50]  # Truncate for display
            })
        
        running_totals['processed'] += 1
            
    progress_bar.progress(1.0)
    
    # Final status
    with status_container:
        st.empty()
        col1, col2, col3, col4 = st.columns(4)
        with col1:
            st.metric("✅ Completed", f"{len(real_symbols)}/{len(real_symbols)}")
        with col2:
            st.metric("Success", str(running_totals['success']))
        with col3:
            st.metric("Total Trades", running_totals['total_trades'])
        with col4:
            st.metric("Total Profit", f"${running_totals['total_profit']:.2f}")
    
    # Store results
    st.session_state.last_batch_result = pd.DataFrame(results)
    
    # Summary message
    df = st.session_state.last_batch_result
    success_count = len(df[df['Status'] == '✅ Success'])
    no_trades_count = len(df[df['Status'] == '⚠️ No Trades'])
    no_data_count = len(df[df['Status'].str.contains('No Data', na=False)])
    error_count = len(df[df['Status'].str.startswith('❌', na=False)])
    
    st.success(f"✅ Batch Complete: {success_count} success, {no_trades_count} no trades, {no_data_count} no data, {error_count} errors")


@st.fragment
def _display_batch_results():
    """Display batch results summary"""
    df = st.session_state.last_batch_result
    if df is None or df.empty:
        return
        
    st.divider()
    st.subheader("📚 Batch Results Summary")
    
    # Summary Metrics
    if 'Net Profit' in df.columns:
        total_profit = df['Net Profit'].sum()
        avg_wr = df['Win Rate'].mean()
        avg_pf = df['Profit Factor'].mean()
        
        c1, c2, c3 = st.columns(3)
        c1.metric("Total Batch Profit", f"${total_profit:.2f}")
        c2.metric("Avg Win Rate", f"{avg_wr:.1f}%")
        c3.metric("Avg Profit Factor", f"{avg_pf:.2f}")
    
    # Detailed Table - ALWAYS sorted by Win Rate (descending)
    if 'Win Rate' in df.columns:
        df_sorted = df.sort_values('Win Rate', ascending=False, ignore_index=True)
    else:
        df_sorted = df.reset_index(drop=True)
    
    # Pre-format numeric columns to avoid React rendering issues with Styler
    df_display = df_sorted.copy()
    if 'Win Rate' in df_display.columns:
        df_display['Win Rate'] = df_display['Win Rate'].apply(lambda x: f"{x:.1f}%" if pd.notna(x) else "-")
    if 'Profit Factor' in df_display.columns:
        df_display['Profit Factor'] = df_display['Profit Factor'].apply(lambda x: f"{x:.2f}" if pd.notna(x) else "-")
    if 'Net Profit' in df_display.columns:
        df_display['Net Profit'] = df_display['Net Profit'].apply(lambda x: f"${x:.2f}" if pd.notna(x) else "-")
    if 'Drawdown %' in df_display.columns:
        df_display['Drawdown %'] = df_display['Drawdown %'].apply(lambda x: f"{x:.1f}%" if pd.notna(x) else "-")
    if 'Sharpe' in df_display.columns:
        df_display['Sharpe'] = df_display['Sharpe'].apply(lambda x: f"{x:.2f}" if pd.notna(x) else "-")
    
    st.dataframe(df_display, use_container_width=True)
    
    # CSV Download (also sorted by Win Rate)
    csv = df_sorted.to_csv(index=False).encode('utf-8')
    st.download_button(
        label="📥 Download Batch Report CSV",
        data=csv,
        file_name="batch_backtest_report.csv",
        mime='text/csv'
    )


@st.fragment
def _display_backtest_results():
    """Display backtest results (fragment for flicker-free updates)"""
    result = st.session_state.last_backtest_result
    
    st.divider()
    st.subheader("📊 Results")
    
    # Check for errors first
    if hasattr(result, 'error') and result.error:
        st.error(f"⚠️ **Backtest Error:** {result.error}")
        return
    
    # Key Metrics
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Total Trades", result.total_trades)
    c2.metric("Win Rate", f"{result.win_rate:.1f}%")
    c3.metric("Profit", f"${result.total_profit:.2f}")
    c4.metric("Profit Factor", f"{result.profit_factor:.2f}")
    
    # Additional Metrics
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Winning", result.winning_trades)
    c2.metric("Losing", result.losing_trades)
    c3.metric("Max Drawdown", f"{result.max_drawdown_pct:.1f}%")
    c4.metric("Sharpe Ratio", f"{result.sharpe_ratio:.2f}")
    
    # Equity Curve
    if result.equity_curve:
        df = pd.DataFrame(result.equity_curve, columns=['Time', 'Equity'])
        fig = px.line(df, x='Time', y='Equity', title='Equity Curve')
        fig.update_layout(height=300)
        st.plotly_chart(fig, use_container_width=True)
    
    # Trade List
    if result.trades:
        with st.expander(f"📝 Trade Log ({len(result.trades)} trades)", expanded=False):
            trades_data = []
            for t in result.trades:
                trades_data.append({
                    'Entry Time': t.entry_time,
                    'Exit Time': t.exit_time or '-',
                    'Action': t.action,
                    'Volume': t.volume,  # Lot size
                    'Entry': f"{t.entry_price:.5f}",
                    'Exit': f"{t.exit_price:.5f}" if t.exit_price else '-',
                    'SL': f"{t.stop_loss:.5f}",
                    'TP': f"{t.take_profit:.5f}",
                    'Reason': t.exit_reason or '-',
                    'Profit': f"${t.profit:.2f}" if t.profit else '-'
                })
            st.dataframe(pd.DataFrame(trades_data), use_container_width=True)
    
    # Save Report Button
    col1, col2 = st.columns([3, 1])
    with col2:
        if st.button("💾 Save Report", key="save_report_btn"):
            _save_current_report()


def _save_current_report():
    """Save current backtest result as a persistent report"""
    result = st.session_state.get('last_backtest_result')
    config = st.session_state.get('last_backtest_config', {})
    
    if not result:
        st.warning("No backtest result to save")
        return
    
    # Initialize report service if needed
    if 'backtest_report_service' not in st.session_state:
        from services.backtest_report_service import BacktestReportService
        st.session_state.backtest_report_service = BacktestReportService()
    
    try:
        report_id = st.session_state.backtest_report_service.save_report(result, config)
        st.success(f"Report saved! ID: {report_id[:8]}...")
    except Exception as e:
        st.error(f"Failed to save report: {e}")
        logger.error(f"Failed to save report: {e}", exc_info=True)


def _render_saved_reports_section():
    """Render section for viewing saved reports"""
    with st.expander("📂 Saved Reports", expanded=False):
        # Initialize report service if needed
        if 'backtest_report_service' not in st.session_state:
            from services.backtest_report_service import BacktestReportService
            st.session_state.backtest_report_service = BacktestReportService()
        
        reports = st.session_state.backtest_report_service.list_reports()
        
        if not reports:
            st.info("No saved reports yet. Run a backtest and click 'Save Report'.")
            return
        
        # Display reports
        for report in reports:
            col1, col2, col3 = st.columns([3, 1, 1])
            with col1:
                st.markdown(f"**{report['symbol']}** - {report['timeframe']} | "
                           f"{report['total_trades']} trades | "
                           f"WR: {report['win_rate']:.1f}% | "
                           f"PF: {report['profit_factor']:.2f}")
                st.caption(f"Created: {report['created_at'][:19]}")
            with col2:
                if st.button("📄 Load", key=f"load_{report['id']}"):
                    _load_report(report['id'])
            with col3:
                if st.button("🗑️ Delete", key=f"del_{report['id']}"):
                    _delete_report(report['id'])
            st.divider()


def _load_report(report_id: str):
    """Load a saved report for viewing"""
    try:
        report = st.session_state.backtest_report_service.load_report(report_id)
        st.session_state.loaded_report = report
        st.success(f"Loaded report: {report_id[:8]}...")
        st.rerun()
    except Exception as e:
        st.error(f"Failed to load report: {e}")


def _delete_report(report_id: str):
    """Delete a saved report"""
    try:
        st.session_state.backtest_report_service.delete_report(report_id)
        st.success("Report deleted")
        st.rerun()
    except Exception as e:
        st.error(f"Failed to delete: {e}")
