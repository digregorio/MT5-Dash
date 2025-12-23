"""Backtester Tab - Backtesting and Optimization interface

Architecture:
- Uses backtest_service and score_optimizer via session_state
- Clean separation of UI and logic
- Progress callbacks for long-running operations
- Uses @st.fragment for flicker-free results display
"""
import streamlit as st
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from datetime import datetime, timedelta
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


def render_backtester_tab():
    """Render Backtester & Optimizer tab"""
    st.header("🧪 Backtester & Optimizer")
    st.caption("Test and optimize Smart Money strategies on historical data")
    
    # Configuration
    config = _render_config_section()
    if config is None:
        return
    
    symbol, tf_label, start_date, end_date = config
    
    # Strategy selection
    st.selectbox(
        "Strategy Logic",
        ["Legacy (Confluence Score)", "SMC Trend Following (New Logic)"],
        key="bt_strategy_select"
    )
    
    st.divider()
    
    # Mode selection
    mode = st.radio(
        "Mode",
        ["Single Run (Backtest)", "Optimization (Find Best Score)"],
        horizontal=True,
        key="bt_mode"
    )
    
    st.divider()
    
    if mode == "Single Run (Backtest)":
        _render_backtest_mode(symbol, tf_label, start_date, end_date)
    else:
        _render_optimization_mode(symbol, tf_label, start_date, end_date)


def _render_config_section():
    """Render configuration section and return params"""
    with st.container(border=True):
        st.subheader("⚙️ Configuration")
        
        c1, c2, c3 = st.columns(3)
        
        with c1:
            watchlist = st.session_state.data_storage.load_watchlist()
            if not watchlist:
                st.warning("Add symbols to watchlist first")
                return None
            symbol = st.selectbox("Symbol", watchlist, key="bt_symbol")
        
        with c2:
            tf_label = st.selectbox("Timeframe", COMMON_TIMEFRAMES, index=1, key="bt_tf")
        
        with c3:
            d1, d2 = st.columns(2)
            with d1:
                start = st.date_input("Start", datetime.now().date() - timedelta(days=30), key="bt_start")
            with d2:
                end = st.date_input("End", datetime.now().date(), key="bt_end")
    
    return symbol, tf_label, start, end


def _render_backtest_mode(symbol, tf_label, start_date, end_date):
    """Render single run backtest UI"""
    st.subheader("📊 Single Run")
    
    config = st.session_state.data_storage.load_smart_money_config()
    
    c1, c2 = st.columns(2)
    with c1:
        volume = st.number_input("Volume", 0.01, 100.0, config.get('default_volume', 0.01), 0.01, "%.2f", key="bt_vol")
    with c2:
        min_score = st.slider("Min Score", 0, 100, config.get('min_confluence_score', 60), key="bt_score")
    
    # Diagnostics
    with st.expander("🔍 Pre-Run Diagnostics", expanded=False):
        if st.button("Check Data", key="bt_check"):
            _run_diagnostics(symbol, tf_label, start_date, end_date)
    
    if st.button("🚀 Run Backtest", type="primary", key="bt_run"):
        _execute_backtest(symbol, tf_label, start_date, end_date, volume, min_score)
    
    if st.session_state.get('last_backtest_result'):
        _display_backtest_results()


def _render_optimization_mode(symbol, tf_label, start_date, end_date):
    """Render optimization UI"""
    st.subheader("🔬 Optimization")
    st.info("Test a range of confluence scores to find optimal threshold.")
    
    c1, c2 = st.columns(2)
    
    with c1:
        volume = st.number_input("Volume", 0.01, 100.0, 0.01, 0.01, key="opt_vol")
        criteria = st.selectbox(
            "Criteria",
            ["profit_factor", "win_rate", "sharpe_ratio", "total_profit", "balanced"],
            format_func=lambda x: x.replace('_', ' ').title(),
            key="opt_crit"
        )
    
    with c2:
        s_min = st.number_input("Min Score", 0, 100, 20, 5, key="opt_min")
        s_max = st.number_input("Max Score", 0, 100, 60, 5, key="opt_max")
        s_step = st.number_input("Step", 1, 20, 5, key="opt_step")
    
    if st.button("🚀 Start Optimization", type="primary", key="opt_run"):
        if s_min >= s_max:
            st.error("Min score must be less than max score.")
        else:
            _execute_optimization(symbol, tf_label, start_date, end_date, volume, s_min, s_max, s_step, criteria)
    
    if st.session_state.get('optimization_results'):
        _display_optimization_results()


def _run_diagnostics(symbol, tf_label, start_date, end_date):
    """Run data diagnostics"""
    tf = TF_MAP.get(tf_label, mt5.TIMEFRAME_H1)
    start_dt = datetime.combine(start_date, datetime.min.time())
    end_dt = datetime.combine(end_date, datetime.max.time())
    
    diagnosis = st.session_state.backtest_service._diagnose_data_issue(symbol, tf, start_dt, end_dt)
    st.json(diagnosis)


def _execute_backtest(symbol, tf_label, start_date, end_date, volume, min_score):
    """Execute backtest"""
    tf = TF_MAP.get(tf_label, mt5.TIMEFRAME_H1)
    start_dt = datetime.combine(start_date, datetime.min.time())
    end_dt = datetime.combine(end_date, datetime.max.time())
    
    # Strategy
    strategy = None
    if st.session_state.bt_strategy_select == "SMC Trend Following (New Logic)":
        from services.strategies.smc_trend import SMCTrendFollowingStrategy
        strategy = SMCTrendFollowingStrategy()
    
    progress = st.progress(0)
    status = st.empty()
    
    def on_progress(current, total, msg):
        if total > 0:
            progress.progress(min(current / total, 1.0))
        status.text(msg)
    
    try:
        result = st.session_state.backtest_service.run_backtest(
            symbol=symbol, timeframe=tf, start_date=start_dt, end_date=end_dt,
            volume=volume, min_confluence_score=min_score,
            strategy=strategy, progress_callback=on_progress
        )
        
        st.session_state.last_backtest_result = result
        progress.empty()
        status.empty()
        st.success("Backtest Complete!")
    except Exception as e:
        st.error(f"Backtest Failed: {e}")
        logger.error(f"Backtest Failed: {e}", exc_info=True)


def _execute_optimization(symbol, tf_label, start_date, end_date, volume, s_min, s_max, s_step, criteria):
    """Execute optimization"""
    from services.score_optimizer import ScoreOptimizer
    
    if 'score_optimizer' not in st.session_state:
        st.session_state.score_optimizer = ScoreOptimizer(st.session_state.backtest_service)
    
    tf = TF_MAP.get(tf_label, mt5.TIMEFRAME_H1)
    start_dt = datetime.combine(start_date, datetime.min.time())
    end_dt = datetime.combine(end_date, datetime.max.time())
    
    progress = st.progress(0)
    status = st.empty()
    
    def on_progress(idx, total, msg):
        if total > 0:
            progress.progress(min((idx + 1) / total, 1.0))
        status.text(msg)
    
    try:
        results = st.session_state.score_optimizer.optimize_confluence_score(
            symbol=symbol, timeframe=tf, start_date=start_dt, end_date=end_dt,
            score_min=s_min, score_max=s_max, score_step=s_step,
            volume=volume, progress_callback=on_progress
        )
        
        optimal = st.session_state.score_optimizer.find_optimal_score(results, criteria)
        
        st.session_state.optimization_results = {
            'results': results,
            'optimal': optimal,
            'symbol': symbol,
            'criteria': criteria
        }
        progress.empty()
        status.empty()
        st.success(f"Complete! Optimal Score: {optimal['optimal_score']}")
    except Exception as e:
        st.error(f"Optimization Failed: {e}")
        logger.error(f"Optimization Failed: {e}", exc_info=True)


@st.fragment
def _display_backtest_results():
    """Display backtest results (fragment for flicker-free updates)"""
    result = st.session_state.last_backtest_result
    
    st.divider()
    st.subheader("Results")
    
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Trades", result.total_trades)
    c2.metric("Win Rate", f"{result.win_rate:.1f}%")
    c3.metric("Profit", f"${result.total_profit:.2f}")
    c4.metric("Profit Factor", f"{result.profit_factor:.2f}")
    
    if result.equity_curve:
        df = pd.DataFrame(result.equity_curve, columns=['Time', 'Equity'])
        fig = px.line(df, x='Time', y='Equity', title='Equity Curve')
        st.plotly_chart(fig, use_container_width=True)
    
    if result.trades:
        with st.expander("Trade List"):
            st.dataframe(pd.DataFrame([
                {'Time': t.entry_time, 'Type': t.action, 'Price': t.entry_price, 'Profit': t.profit}
                for t in result.trades
            ]), use_container_width=True)


@st.fragment
def _display_optimization_results():
    """Display optimization results (fragment for flicker-free updates)"""
    data = st.session_state.optimization_results
    results = data['results']
    optimal = data['optimal']
    
    st.divider()
    st.subheader("Results")
    st.success(f"Best Score: **{optimal['optimal_score']}** ({optimal['reasoning']})")
    
    df = pd.DataFrame(results)
    if 'score' in df.columns:
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=df['score'], y=df['profit_factor'], mode='lines+markers'))
        fig.update_layout(title="Profit Factor by Score", xaxis_title="Score", yaxis_title="Profit Factor")
        st.plotly_chart(fig, use_container_width=True)
    
    display_cols = ['score', 'total_trades', 'win_rate', 'profit_factor', 'total_profit']
    st.dataframe(df[[c for c in display_cols if c in df.columns]], use_container_width=True)
