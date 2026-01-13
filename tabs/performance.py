"""Trading Performance Tab - Analytics and statistics for trading history

Architecture:
- Uses HistoryService for trading data
- Uses @st.cache_data for expensive chart data computations
- Clean, modular structure
"""
import streamlit as st
import pandas as pd
import plotly.graph_objects as go
from datetime import datetime, timedelta
import logging

from utils.formatters import format_profit

logger = logging.getLogger(__name__)


def render_performance_tab():
    """Render Trading Performance analytics tab"""
    st.header("📊 Trading Performance")
    st.caption("Analyze your trading history and performance metrics")
    
    if not st.session_state.mt5_service.connected:
        st.warning("⚠️ MT5 not connected. Please connect to MetaTrader 5 first.")
        return
    
    # Period and filter selection
    date_range, symbol_filter = _render_period_selector()
    if date_range is None:
        return
    
    date_from_dt, date_to_dt = date_range
    
    # Get statistics
    history_service = st.session_state.history_service
    stats = history_service.get_trade_statistics(
        date_from=date_from_dt,
        date_to=date_to_dt,
        symbol=symbol_filter
    )
    
    # Render content
    st.divider()
    
    if stats and stats.get('total_trades', 0) > 0:
        _render_statistics(stats)
        st.divider()
        _render_charts(history_service, date_from_dt, date_to_dt, symbol_filter)
    else:
        st.info("📊 No trading data available for the selected period.")


def _render_period_selector():
    """Render period selector and return date range + symbol filter"""
    with st.container(border=True):
        st.subheader("📅 Period")
        
        col1, col2 = st.columns([3, 1])
        
        with col1:
            periods = ["Today", "Last 7 Days", "Monthly", "Yearly", "Custom"]
            current_idx = periods.index(st.session_state.get('perf_period', 'Today')) if st.session_state.get('perf_period') in periods else 0
            
            selected = st.selectbox("Period", periods, index=current_idx, key="perf_period_sel")
            st.session_state.perf_period = selected
            
            # Use NY time for date, not local computer time
            from core.time_service import TimeService
            today = TimeService.get_ny_time_from_mt5().date()
            
            if selected == "Today":
                date_from, date_to = today, today
            elif selected == "Last 7 Days":
                date_from, date_to = today - timedelta(days=6), today
            elif selected == "Monthly":
                date_from, date_to = today.replace(day=1), today
            elif selected == "Yearly":
                date_from, date_to = today.replace(month=1, day=1), today
            else:  # Custom
                c1, c2 = st.columns(2)
                with c1:
                    date_from = st.date_input("From", today - timedelta(days=30), key="perf_from")
                with c2:
                    date_to = st.date_input("To", today, key="perf_to")
        
        with col2:
            st.write("")
            st.write("")
            if st.button("🔄 Refresh", key="perf_refresh"):
                st.rerun()
        
        # Symbol filter
        watchlist = st.session_state.data_storage.load_watchlist()
        symbol = st.selectbox("Filter by Symbol", ["All"] + (watchlist or []), key="perf_symbol")
    
    # Convert to datetime
    date_from_dt = datetime.combine(date_from, datetime.min.time())
    date_to_dt = datetime.combine(date_to, datetime.max.time())
    symbol_filter = None if symbol == "All" else symbol
    
    return (date_from_dt, date_to_dt), symbol_filter


def _render_statistics(stats):
    """Render statistics metrics"""
    st.subheader("📈 Overall Statistics")
    
    # Primary metrics
    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Total Trades", stats['total_trades'])
    c2.metric("Win Rate", f"{stats['win_rate']:.1f}%", delta=f"{stats['winning_trades']}W / {stats['losing_trades']}L")
    c3.metric("Total Profit", format_profit(stats['total_profit'], "USD"))
    c4.metric("Profit Factor", f"{stats['profit_factor']:.2f}", 
              delta="Good" if stats['profit_factor'] >= 1.5 else "Needs improvement")
    c5.metric("Avg Profit/Trade", format_profit(stats['average_profit'], "USD"))
    
    # Secondary metrics
    c1, c2, c3 = st.columns(3)
    c1.metric("Max Profit", format_profit(stats['max_profit'], "USD"))
    c2.metric("Max Loss", format_profit(stats['max_loss'], "USD"))
    c3.metric("Total Swap", format_profit(stats.get('total_swap', 0), "USD"))


def _render_charts(history_service, date_from, date_to, symbol_filter):
    """Render performance charts"""
    st.subheader("📊 Performance Charts")
    
    tab1, tab2, tab3, tab4 = st.tabs(["Daily Profit", "Equity Curve", "Distribution", "Closed Trades"])
    
    with tab1:
        _render_daily_profit_chart(history_service, date_from, date_to, symbol_filter)
    
    with tab2:
        _render_equity_chart(history_service, date_from, date_to)
    
    with tab3:
        _render_distribution_chart(history_service, date_from, date_to, symbol_filter)
    
    with tab4:
        _render_trades_table(history_service, date_from, date_to, symbol_filter)


def _render_daily_profit_chart(history_service, date_from, date_to, symbol_filter):
    """Render daily profit bar chart"""
    daily = history_service.calculate_daily_profit(date_from=date_from, date_to=date_to, symbol=symbol_filter)
    
    if daily.empty:
        st.info("No daily profit data available")
        return
    
    colors = ['green' if x > 0 else 'red' for x in daily['net_profit']]
    
    fig = go.Figure(go.Bar(
        x=daily['date'],
        y=daily['net_profit'],
        marker_color=colors,
        text=[f"${x:,.2f}" for x in daily['net_profit']],
        textposition='outside'
    ))
    
    fig.update_layout(
        title="Daily Profit & Loss",
        xaxis_title="Date",
        yaxis_title="Profit/Loss (USD)",
        height=400,
        showlegend=False,
        hovermode='x unified'
    )
    
    st.plotly_chart(fig, use_container_width=True)
    
    with st.expander("📋 Daily Details"):
        display_df = daily.copy()
        for col in ['net_profit', 'profit', 'swap']:
            if col in display_df.columns:
                display_df[col] = display_df[col].apply(lambda x: format_profit(x, "USD"))
        if 'win_rate' in display_df.columns:
            display_df['win_rate'] = display_df['win_rate'].apply(lambda x: f"{x:.1f}%")
        st.dataframe(display_df, use_container_width=True, hide_index=True)


def _render_equity_chart(history_service, date_from, date_to):
    """Render equity curve chart"""
    equity = history_service.calculate_equity_curve(date_from=date_from, date_to=date_to)
    
    if equity.empty:
        st.info("No equity curve data available")
        return
    
    fig = go.Figure(go.Scatter(
        x=equity['time'],
        y=equity['equity'],
        mode='lines',
        line=dict(color='blue', width=2),
        fill='tonexty'
    ))
    
    fig.update_layout(
        title="Equity Curve",
        xaxis_title="Date",
        yaxis_title="Equity (USD)",
        height=400,
        hovermode='x unified'
    )
    
    st.plotly_chart(fig, use_container_width=True)
    
    # Drawdown chart
    if 'drawdown' in equity.columns:
        fig_dd = go.Figure(go.Scatter(
            x=equity['time'],
            y=equity['drawdown'],
            mode='lines',
            fill='tozeroy',
            line=dict(color='red', width=1)
        ))
        fig_dd.update_layout(title="Drawdown", height=300, showlegend=False)
        st.plotly_chart(fig_dd, use_container_width=True)


def _render_distribution_chart(history_service, date_from, date_to, symbol_filter):
    """Render profit distribution charts"""
    trades = history_service.get_closed_trades(date_from=date_from, date_to=date_to, symbol=symbol_filter)
    
    if trades.empty:
        st.info("No trade distribution data available")
        return
    
    # Histogram
    fig = go.Figure(go.Histogram(
        x=trades['net_profit'],
        nbinsx=30,
        marker_color='lightblue'
    ))
    fig.add_vline(x=0, line_dash="dash", line_color="red", annotation_text="Break Even")
    fig.update_layout(
        title="Profit/Loss Distribution",
        xaxis_title="Profit/Loss (USD)",
        yaxis_title="Number of Trades",
        height=400
    )
    st.plotly_chart(fig, use_container_width=True)
    
    # Win/Loss pie
    winning = len(trades[trades['net_profit'] > 0])
    losing = len(trades[trades['net_profit'] <= 0])
    
    if winning + losing > 0:
        fig_pie = go.Figure(go.Pie(
            labels=['Winning', 'Losing'],
            values=[winning, losing],
            marker_colors=['green', 'red']
        ))
        fig_pie.update_layout(title="Win/Loss Ratio", height=300)
        st.plotly_chart(fig_pie, use_container_width=True)


def _render_trades_table(history_service, date_from, date_to, symbol_filter):
    """Render closed trades table"""
    trades = history_service.get_closed_trades(date_from=date_from, date_to=date_to, symbol=symbol_filter)
    
    if trades.empty:
        st.info("No closed trades found")
        return
    
    # Format for display
    display_df = trades.sort_values('exit_time', ascending=False).copy()
    
    # Format columns
    display_df['entry_time'] = pd.to_datetime(display_df['entry_time']).dt.strftime('%Y-%m-%d %H:%M')
    display_df['exit_time'] = pd.to_datetime(display_df['exit_time']).dt.strftime('%Y-%m-%d %H:%M')
    display_df['duration'] = display_df['duration'].apply(
        lambda x: f"{x.days}d {x.seconds//3600}h" if hasattr(x, 'days') else str(x)
    )
    
    for col in ['entry_price', 'exit_price']:
        display_df[col] = display_df[col].apply(lambda x: f"{x:.5f}")
    
    display_df['volume'] = display_df['volume'].apply(lambda x: f"{x:.2f}")
    
    for col in ['profit', 'swap', 'net_profit']:
        display_df[col] = display_df[col].apply(lambda x: format_profit(x, "USD"))
    
    # Column mapping
    cols = {
        'symbol': 'Symbol', 'type': 'Type', 'entry_time': 'Entry', 'exit_time': 'Exit',
        'duration': 'Duration', 'entry_price': 'Entry Price', 'exit_price': 'Exit Price',
        'volume': 'Volume', 'profit': 'Profit', 'swap': 'Swap', 'net_profit': 'Net'
    }
    
    final_df = display_df[[c for c in cols.keys() if c in display_df.columns]].rename(columns=cols)
    st.dataframe(final_df, use_container_width=True, hide_index=True)
    
    # Export
    csv = trades.to_csv(index=False)
    st.download_button("📥 Download CSV", csv, f"trades_{date_from.date()}_{date_to.date()}.csv", "text/csv")
