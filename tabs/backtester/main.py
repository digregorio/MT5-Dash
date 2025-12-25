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
    st.header("🧪 IVR Strategy Backtester")
    st.caption("Test the Institutional Value Reversal strategy on historical data")
    
    # Configuration (includes strategy mode selector with auto-sync timeframe)
    config = _render_config_section()
    if config is None:
        return
    
    symbol, tf_label, start_date, end_date, is_scalping = config
    
    # Data Quality Validation (collapsible)
    with st.expander("📊 Data Quality Check", expanded=False):
        _render_data_quality_card(symbol, tf_label, start_date, end_date)
    
    # IVR Strategy Settings
    _render_ivr_settings(symbol, tf_label, start_date, end_date, is_scalping)


def _render_config_section():
    """Render configuration section and return params"""
    
    # Strategy Mode Selector FIRST (controls timeframe default)
    with st.container(border=True):
        st.subheader("🎮 Strategy Mode")
        
        def on_strategy_mode_change():
            """Callback to auto-sync timeframe with strategy mode"""
            mode = st.session_state.get("bt_strategy_mode", "Standard (H4/M15)")
            if mode == "Scalping (M15/M1)":
                st.session_state.bt_tf = "M1"
            else:
                st.session_state.bt_tf = "M15"
        
        strategy_mode = st.radio(
            "Select IVR Variant",
            ["Standard (H4/M15)", "Scalping (M15/M1)"],
            horizontal=True,
            key="bt_strategy_mode",
            on_change=on_strategy_mode_change,
            help="Standard: H4 context + M15 entry. Scalping: M15 context + M1 entry."
        )
        
        is_scalping = strategy_mode == "Scalping (M15/M1)"
        
        if is_scalping:
            st.info("⚡ **Scalping Mode**: Faster indicators, tighter stops. Timeframe: M1")
        else:
            st.caption("📊 **Standard Mode**: H4 context + M15 entry. Timeframe: M15")
    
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


def _render_ivr_settings(symbol, tf_label, start_date, end_date, is_scalping):
    
    # Strategy Parameters - Dynamic defaults based on mode
    with st.container(border=True):
        st.subheader("🛠️ IVR Strategy Settings")
        
        strat_params = {}
        strat_params['is_scalping'] = is_scalping  # Pass mode to execution
        
        # Define defaults based on mode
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
        else:
            # STANDARD DEFAULTS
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
        
        c1, c2 = st.columns(2)
        with c1:
            sl_tp_mode = st.selectbox(
                "SL/TP Mode",
                ["Fixed R:R", "ATR-based"],
                index=1,
                key="bt_sl_tp_mode",
                help="Fixed R:R uses structure-based SL. ATR-based uses volatility-scaled levels."
            )
            strat_params['sl_tp_mode'] = sl_tp_mode
        
        with c2:
            if sl_tp_mode == "Fixed R:R":
                strat_params['risk_reward'] = st.number_input(
                    "Risk:Reward Ratio", 1.0, 10.0, default_rr, 0.5,
                    help="TP = SL distance × this ratio"
                )
            else:  # ATR-based
                strat_params['atr_sl_mult'] = st.number_input(
                    "ATR SL Multiplier", 0.5, 5.0, default_atr_sl, 0.1,
                    help="SL = Entry ± (ATR × this multiplier)"
                )
                strat_params['atr_tp_mult'] = st.number_input(
                    "ATR TP Multiplier", 0.5, 10.0, default_atr_tp, 0.5,
                    help="TP = Entry ± (ATR × this multiplier)"
                )
    
    # Advanced Settings (collapsed)
    with st.expander("⚙️ Advanced Settings", expanded=False):
        c1, c2 = st.columns(2)
        with c1:
            strat_params['warmup_bars'] = st.number_input(
                "Warmup Bars", 50, 2000, default_warmup, 50,
                help="Bars to skip before trading (indicator stabilization)"
            )
            volume = st.number_input(
                "Lot Size", 0.01, 100.0, 0.10, 0.01, 
                key="bt_vol",
                help="Volume per trade. If below MT5 minimum (e.g., 0.1 for indices), it will be auto-adjusted."
            )
        with c2:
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
    from services.smart_money_automation.strategy_ivr import IVRStrategy
    from services.smart_money_automation.strategy_ivr_scalp import IVRScalpStrategy
    
    tf = TF_MAP.get(tf_label, mt5.TIMEFRAME_H1)
    start_dt = datetime.combine(start_date, datetime.min.time())
    end_dt = datetime.combine(end_date, datetime.max.time())
    
    # Create appropriate strategy based on mode
    is_scalping = strat_params.get('is_scalping', False)
    
    if is_scalping:
        # IVR SCALPING Strategy (M15/M1)
        strategy = IVRScalpStrategy(
            swing_length=strat_params.get('swing_length'),
            rsi_length=strat_params.get('rsi_len'),
            rsi_overbought=strat_params.get('rsi_ob'),
            rsi_oversold=strat_params.get('rsi_os'),
            ema_length=strat_params.get('ema_len'),
            warmup_bars=strat_params.get('warmup_bars'),
            risk_reward_ratio=strat_params.get('risk_reward'),
            sl_tp_mode=strat_params.get('sl_tp_mode', 'ATR-based'),
            atr_sl_mult=strat_params.get('atr_sl_mult'),
            atr_tp_mult=strat_params.get('atr_tp_mult')
        )
        st.info("⚡ Running IVR **Scalping** strategy (M15/M1)")
    else:
        # Standard IVR Strategy (H4/M15)
        strategy = IVRStrategy(
            swing_length=strat_params.get('swing_length', 20),
            rsi_length=strat_params.get('rsi_len', 14),
            rsi_overbought=strat_params.get('rsi_ob', 70),
            rsi_oversold=strat_params.get('rsi_os', 30),
            ema_length=strat_params.get('ema_len', 50),
            warmup_bars=strat_params.get('warmup_bars', 500),
            risk_reward_ratio=strat_params.get('risk_reward', 3.0),
            sl_tp_mode=strat_params.get('sl_tp_mode', 'ATR-based'),
            atr_sl_mult=strat_params.get('atr_sl_mult', 1.5),
            atr_tp_mult=strat_params.get('atr_tp_mult', 3.0)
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
    from services.smart_money_automation.strategy_ivr import IVRStrategy
    from services.smart_money_automation.strategy_ivr_scalp import IVRScalpStrategy
    
    watchlist = st.session_state.data_storage.load_watchlist()
    if not watchlist:
        st.error("Watchlist is empty!")
        return
        
    # Filter out FAKE_DATA for batch unless only one
    real_symbols = [s for s in watchlist if s != "FAKE_DATA"]
    if not real_symbols and "FAKE_DATA" in watchlist:
        real_symbols = ["FAKE_DATA"]
    
    # Determine mode
    is_scalping = strat_params.get('is_scalping', False)
    mode_label = "Scalping (M15/M1)" if is_scalping else "Standard (H4/M15)"
    st.info(f"Starting batch backtest for {len(real_symbols)} symbols using **{mode_label}**...")
    
    tf = TF_MAP.get(tf_label, mt5.TIMEFRAME_H1)
    start_dt = datetime.combine(start_date, datetime.min.time())
    end_dt = datetime.combine(end_date, datetime.max.time())
    
    # Create Strategy based on mode
    if is_scalping:
        strategy = IVRScalpStrategy(
            swing_length=strat_params.get('swing_length'),
            rsi_length=strat_params.get('rsi_len'),
            rsi_overbought=strat_params.get('rsi_ob'),
            rsi_oversold=strat_params.get('rsi_os'),
            ema_length=strat_params.get('ema_len'),
            warmup_bars=strat_params.get('warmup_bars'),
            risk_reward_ratio=strat_params.get('risk_reward'),
            sl_tp_mode=strat_params.get('sl_tp_mode', 'ATR-based'),
            atr_sl_mult=strat_params.get('atr_sl_mult'),
            atr_tp_mult=strat_params.get('atr_tp_mult')
        )
    else:
        strategy = IVRStrategy(
            swing_length=strat_params.get('swing_length', 20),
            rsi_length=strat_params.get('rsi_len', 14),
            rsi_overbought=strat_params.get('rsi_ob', 70),
            rsi_oversold=strat_params.get('rsi_os', 30),
            ema_length=strat_params.get('ema_len', 50),
            warmup_bars=strat_params.get('warmup_bars', 500),
            risk_reward_ratio=strat_params.get('risk_reward', 3.0),
            sl_tp_mode=strat_params.get('sl_tp_mode', 'ATR-based'),
            atr_sl_mult=strat_params.get('atr_sl_mult', 1.5),
            atr_tp_mult=strat_params.get('atr_tp_mult', 3.0)
        )
    
    progress = st.progress(0)
    status = st.empty()
    results = []
    
    for i, sym in enumerate(real_symbols):
        progress.progress((i) / len(real_symbols))
        status.text(f"Testing {sym} ({i+1}/{len(real_symbols)})...")
        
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
            else:
                result_status = "✅ Success"
            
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
            
    progress.progress(1.0)
    status.text("Batch processing complete!")
    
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
    
    st.dataframe(
        df_sorted.style.format({
            'Win Rate': '{:.1f}%',
            'Profit Factor': '{:.2f}',
            'Net Profit': '${:.2f}',
            'Drawdown %': '{:.1f}%',
            'Sharpe': '{:.2f}'
        }, na_rep="-"),
        use_container_width=True
    )
    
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
