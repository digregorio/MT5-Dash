"""Backtester Tab - Unified interface for Backtesting and Optimization"""
import streamlit as st
import pandas as pd
from datetime import datetime, timedelta
import logging
import MetaTrader5 as mt5

# Import config constants
from utils.constants import COMMON_TIMEFRAMES

# Import services
from services.backtest import BacktestService
from services.score_optimizer import ScoreOptimizer

logger = logging.getLogger(__name__)

def render_backtester_tab():
    """Render the top-level Backtester tab"""
    st.header("🧪 Backtester & Optimizer")
    st.caption("Test and optimize your Smart Money strategies on historical data")
    
    # --- Shared Configuration Section ---
    with st.container(border=True):
        st.subheader("⚙️ Configuration")
        
        col_global1, col_global2, col_global3 = st.columns(3)
        
        with col_global1:
            # Symbol Selection
            watchlist = st.session_state.data_storage.load_watchlist()
            if not watchlist:
                st.warning("Add symbols to watchlist first (in Settings)")
                return
            
            # Persist selection
            selected_symbol = st.selectbox(
                "Symbol",
                watchlist,
                index=0,
                key="bt_symbol"
            )
            
        with col_global2:
            # Timeframe Selection
            timeframe_options = COMMON_TIMEFRAMES
            selected_tf_label = st.selectbox(
                "Timeframe",
                timeframe_options,
                index=1, # Default M15
                key="bt_timeframe"
            )
            
        with col_global3:
            # Date Selection
            col_date1, col_date2 = st.columns(2)
            with col_date1:
                start_date = st.date_input(
                    "Start Date",
                    value=datetime.now().date() - timedelta(days=30),
                    key="bt_start_date"
                )
            with col_date2:
                end_date = st.date_input(
                    "End Date",
                    value=datetime.now().date(),
                    key="bt_end_date"
                )

    # --- Strategy Selection ---
    strategy_name = st.selectbox(
        "Strategy Logic",
        ["Legacy (Confluence Score)", "SMC Trend Following (New Logic)"],
        key="bt_strategy_select"
    )
    
    st.divider()

    mode = st.radio(
        "Select Mode",
        ["Single Run (Backtest)", "Optimization (Find Best Score)"],
        horizontal=True,
        key="bt_mode"
    )
    
    st.divider()

    if mode == "Single Run (Backtest)":
        _render_single_run_mode(selected_symbol, selected_tf_label, start_date, end_date)
    else:
        _render_optimization_mode(selected_symbol, selected_tf_label, start_date, end_date)


def _render_single_run_mode(symbol, tf_label, start_date, end_date):
    """Render Single Run Backtest UI"""
    st.subheader("📊 Single Run")
    
    # Load config for defaults
    config = st.session_state.data_storage.load_smart_money_config()
    
    col_params1, col_params2 = st.columns(2)
    with col_params1:
        volume = st.number_input(
            "Volume",
            min_value=0.01, max_value=100.0, value=config.get('default_volume', 0.01),
            step=0.01, format="%.2f", key="bt_single_volume"
        )
    with col_params2:
        min_score = st.slider(
            "Min Confluence Score",
            min_value=0, max_value=100, value=config.get('min_confluence_score', 60),
            key="bt_single_score"
        )

    # Diagnostics
    with st.expander("🔍 Pre-Run Diagnostics", expanded=False):
        if st.button("Check Data Availability", key="bt_check_data"):
             _run_diagnostics(symbol, tf_label, start_date, end_date)

    if st.button("🚀 Run Backtest", type="primary", key="bt_run_single"):
        _execute_backtest(symbol, tf_label, start_date, end_date, volume, min_score)

    if hasattr(st.session_state, 'last_backtest_result') and st.session_state.last_backtest_result:
        _display_backtest_results()


def _render_optimization_mode(symbol, tf_label, start_date, end_date):
    """Render Optimization UI"""
    st.subheader("🔬 Optimization")
    st.info("Test a range of confluence scores to find the optimal threshold for profitability.")
    
    config = st.session_state.data_storage.load_smart_money_config()
    
    col_opt1, col_opt2 = st.columns(2)
    
    with col_opt1:
        volume = st.number_input("Volume", 0.01, 100.0, 0.01, 0.01, key="opt_volume")
        criteria = st.selectbox(
            "Optimization Criteria",
            options=["profit_factor", "win_rate", "sharpe_ratio", "total_profit", "balanced"],
            format_func=lambda x: x.replace('_', ' ').title(),
            key="opt_criteria"
        )
        
    with col_opt2:
        score_min = st.number_input("Min Score", 0, 100, 20, 5, key="opt_min")
        score_max = st.number_input("Max Score", 0, 100, 60, 5, key="opt_max")
        score_step = st.number_input("Step", 1, 20, 5, key="opt_step")
        
    if st.button("🚀 Start Optimization", type="primary", key="bt_run_opt"):
        if score_min >= score_max:
            st.error("Min score must be less than max score.")
        else:
            _execute_optimization(symbol, tf_label, start_date, end_date, volume, score_min, score_max, score_step, criteria)

    if hasattr(st.session_state, 'optimization_results') and st.session_state.optimization_results:
        _display_optimization_results()


# --- Logic Helpers ---

def _run_diagnostics(symbol, tf_label, start_date, end_date):
    """Run diagnostics logic"""
    tf_map = {'M5': mt5.TIMEFRAME_M5, 'M15': mt5.TIMEFRAME_M15, 'H1': mt5.TIMEFRAME_H1, 'H4': mt5.TIMEFRAME_H4}
    tf_constant = tf_map.get(tf_label, mt5.TIMEFRAME_H1)
    
    # Convert dates for call
    start_dt = datetime.combine(start_date, datetime.min.time())
    end_dt = datetime.combine(end_date, datetime.max.time())
    
    diagnosis = st.session_state.backtest_service._diagnose_data_issue(
        symbol, tf_constant, start_dt, end_dt
    )
    st.json(diagnosis)

def _execute_backtest(symbol, tf_label, start_date, end_date, volume, min_score):
    """Execute single run"""
    tf_map = {'M5': mt5.TIMEFRAME_M5, 'M15': mt5.TIMEFRAME_M15, 'H1': mt5.TIMEFRAME_H1, 'H4': mt5.TIMEFRAME_H4}
    tf_constant = tf_map.get(tf_label, mt5.TIMEFRAME_H1)
    
    start_dt = datetime.combine(start_date, datetime.min.time())
    end_dt = datetime.combine(end_date, datetime.max.time())
    
    # Strategy Logic
    strategy_instance = None
    if st.session_state.bt_strategy_select == "SMC Trend Following (New Logic)":
        from services.strategies.smc_trend import SMCTrendFollowingStrategy
        strategy_instance = SMCTrendFollowingStrategy()
    
    progress_bar = st.progress(0)
    status_text = st.empty()
    
    def update_progress(current, total, message):
        if total > 0:
            progress_bar.progress(min(current / total, 1.0))
        status_text.text(message)

    try:
        result = st.session_state.backtest_service.run_backtest(
            symbol=symbol, timeframe=tf_constant, start_date=start_dt, end_date=end_dt,
            volume=volume, min_confluence_score=min_score, 
            strategy=strategy_instance,
            progress_callback=update_progress
        )
        
        st.session_state.last_backtest_result = result
        st.session_state.last_backtest_symbol = symbol
        progress_bar.empty()
        status_text.empty()
        st.success("Backtest Complete!")
    except Exception as e:
        st.error(f"Backtest Failed: {e}")
        logger.error(f"Backtest Failed: {e}", exc_info=True)

def _execute_optimization(symbol, tf_label, start_date, end_date, volume, s_min, s_max, s_step, criteria):
    """Execute optimization"""
    # Ensure optimizer exists
    if 'score_optimizer' not in st.session_state:
        st.session_state.score_optimizer = ScoreOptimizer(st.session_state.backtest_service)

    tf_map = {'M5': mt5.TIMEFRAME_M5, 'M15': mt5.TIMEFRAME_M15, 'H1': mt5.TIMEFRAME_H1, 'H4': mt5.TIMEFRAME_H4}
    tf_constant = tf_map.get(tf_label, mt5.TIMEFRAME_H1)
    start_dt = datetime.combine(start_date, datetime.min.time())
    end_dt = datetime.combine(end_date, datetime.max.time())

    progress_bar = st.progress(0)
    status_text = st.empty()

    # Progress wrapper
    def update_opt_progress(score_idx, total_scores, message):
        if total_scores > 0:
             progress_bar.progress(min((score_idx + 1) / total_scores, 1.0))
        status_text.text(message)

    try:
        results = st.session_state.score_optimizer.optimize_confluence_score(
            symbol=symbol, timeframe=tf_constant, start_date=start_dt, end_date=end_dt,
            score_min=s_min, score_max=s_max, score_step=s_step, volume=volume,
            progress_callback=update_opt_progress
        )
        
        optimal = st.session_state.score_optimizer.find_optimal_score(results, criteria)
        
        st.session_state.optimization_results = {
            'results': results,
            'optimal': optimal,
            'symbol': symbol,
            'criteria': criteria
        }
        progress_bar.empty()
        status_text.empty()
        st.success(f"Optimization Complete! Optimal Score: {optimal['optimal_score']}")
        
    except Exception as e:
        st.error(f"Optimization Failed: {e}")
        logger.error(f"Optimization Failed: {e}", exc_info=True)

# --- Display Helpers ---
def _display_backtest_results():
    """Display last single run results (Simplified from old code)"""
    import plotly.express as px
    result = st.session_state.last_backtest_result
    
    st.divider()
    st.subheader("Backtest Results")
    
    # Metrics
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Total Trades", result.total_trades)
    c2.metric("Win Rate", f"{result.win_rate:.1f}%")
    c3.metric("Total Profit", f"${result.total_profit:.2f}")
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

def _display_optimization_results():
    """Display optimization results (Simplified)"""
    import plotly.graph_objects as go
    data = st.session_state.optimization_results
    results = data['results']
    optimal = data['optimal']
    
    st.divider()
    st.subheader("Optimization Results")
    st.success(f"Best Score: **{optimal['optimal_score']}** ({optimal['reasoning']})")
    
    df = pd.DataFrame(results)
    if 'score' in df.columns:
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=df['score'], y=df['profit_factor'], mode='lines+markers', name='Profit Factor'))
        fig.update_layout(title="Profit Factor by Score", xaxis_title="Score", yaxis_title="Profit Factor")
        st.plotly_chart(fig, use_container_width=True)
    
    st.dataframe(df[['score', 'total_trades', 'win_rate', 'profit_factor', 'total_profit']], use_container_width=True)
