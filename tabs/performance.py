"""Trading Performance Tab - Analytics and statistics for trading history"""
import streamlit as st
import pandas as pd
import plotly.graph_objects as go
import plotly.express as px
from datetime import datetime, timedelta
import logging
from typing import Optional

from utils.formatters import format_currency, format_profit
from services.history_service import HistoryService

logger = logging.getLogger(__name__)


def render_performance_tab():
    """Render Trading Performance analytics tab"""
    st.header("📊 Trading Performance")
    st.caption("Analyze your trading history and performance metrics")
    
    if not st.session_state.mt5_service.connected:
        st.warning("⚠️ MT5 not connected. Please connect to MetaTrader 5 first.")
        return
    
    # Get HistoryService
    history_service = st.session_state.history_service
    
    # Period selector with preset options
    with st.container(border=True):
        st.subheader("📅 Period")
        col_period, col_refresh = st.columns([3, 1])
        
        with col_period:
            period_options = ["Today", "Last 7 Days", "Monthly", "Yearly", "Custom"]
            # Get default period from session state or use "Today"
            default_period_idx = 0
            if 'perf_selected_period' in st.session_state:
                try:
                    default_period_idx = period_options.index(st.session_state.perf_selected_period)
                except ValueError:
                    default_period_idx = 0
            
            selected_period = st.selectbox(
                "Period",
                period_options,
                index=default_period_idx,
                key="perf_period_select"
            )
            st.session_state.perf_selected_period = selected_period
            
            # Calculate date range based on selected period
            today = datetime.now().date()
            now_time = datetime.now()
            
            if selected_period == "Today":
                date_from = today
                date_to = today
            elif selected_period == "Last 7 Days":
                date_from = today - timedelta(days=6)  # Include today, so 6 days ago + today = 7 days
                date_to = today
            elif selected_period == "Monthly":
                # Current month (from first day to today)
                date_from = today.replace(day=1)
                date_to = today
            elif selected_period == "Yearly":
                # Current year (from January 1st to today)
                date_from = today.replace(month=1, day=1)
                date_to = today
            else:  # Custom
                col_custom1, col_custom2 = st.columns(2)
                with col_custom1:
                    date_from = st.date_input(
                        "From Date",
                        value=today - timedelta(days=30),
                        key="perf_date_from"
                    )
                with col_custom2:
                    date_to = st.date_input(
                        "To Date",
                        value=today,
                        key="perf_date_to"
                    )
        
        with col_refresh:
            st.write("")  # Spacing
            st.write("")
            if st.button("🔄 Refresh", key="perf_refresh"):
                st.rerun()
        
        # Symbol filter
        watchlist = st.session_state.data_storage.load_watchlist()
        if watchlist:
            selected_symbol = st.selectbox(
                "Filter by Symbol (Optional)",
                ["All"] + watchlist,
                key="perf_symbol_filter"
            )
        else:
            selected_symbol = "All"
    
    # Convert dates to datetime
    # For "Today", use start and end of day
    if selected_period == "Today":
        date_from_dt = datetime.combine(date_from, datetime.min.time())
        date_to_dt = datetime.combine(date_to, datetime.max.time())
    else:
        date_from_dt = datetime.combine(date_from, datetime.min.time())
        date_to_dt = datetime.combine(date_to, datetime.max.time())
    symbol_filter = None if selected_symbol == "All" else selected_symbol
    
    # Get statistics
    stats = history_service.get_trade_statistics(
        date_from=date_from_dt,
        date_to=date_to_dt,
        symbol=symbol_filter
    )
    
    # Overall Statistics
    st.divider()
    st.subheader("📈 Overall Statistics")
    
    if stats and stats.get('total_trades', 0) > 0:
        col1, col2, col3, col4, col5 = st.columns(5)
        
        with col1:
            st.metric("Total Trades", stats['total_trades'])
        
        with col2:
            win_rate_color = "normal" if stats['win_rate'] >= 50 else "off"
            st.metric(
                "Win Rate",
                f"{stats['win_rate']:.1f}%",
                delta=f"{stats['winning_trades']}W / {stats['losing_trades']}L"
            )
        
        with col3:
            total_profit = stats['total_profit']
            st.metric(
                "Total Profit",
                format_profit(total_profit, "USD"),
                delta=f"{stats['winning_trades']} wins"
            )
        
        with col4:
            profit_factor = stats['profit_factor']
            pf_color = "normal" if profit_factor >= 1.5 else "off"
            st.metric(
                "Profit Factor",
                f"{profit_factor:.2f}",
                delta="Good" if profit_factor >= 1.5 else "Needs improvement"
            )
        
        with col5:
            avg_profit = stats['average_profit']
            st.metric(
                "Avg Profit/Trade",
                format_profit(avg_profit, "USD")
            )
        
        # Additional metrics
        col6, col7, col8 = st.columns(3)
        
        with col6:
            st.metric("Max Profit", format_profit(stats['max_profit'], "USD"))
        
        with col7:
            st.metric("Max Loss", format_profit(stats['max_loss'], "USD"))
        
        with col8:
            st.metric("Total Swap", format_profit(stats.get('total_swap', 0), "USD"))
        
        # Charts section
        st.divider()
        st.subheader("📊 Performance Charts")
        
        chart_tab1, chart_tab2, chart_tab3, chart_tab4 = st.tabs([
            "Daily Profit", "Equity Curve", "Trade Distribution", "Closed Trades"
        ])
        
        with chart_tab1:
            # Daily Profit Chart
            daily_profit = history_service.calculate_daily_profit(
                date_from=date_from_dt,
                date_to=date_to_dt,
                symbol=symbol_filter
            )
            
            if not daily_profit.empty:
                fig = go.Figure()
                
                # Bar chart for daily profit (green for positive, red for negative)
                colors = ['green' if x > 0 else 'red' for x in daily_profit['net_profit']]
                fig.add_trace(go.Bar(
                    x=daily_profit['date'],
                    y=daily_profit['net_profit'],
                    name='Daily Profit',
                    marker_color=colors,
                    text=[f"${x:,.2f}" for x in daily_profit['net_profit']],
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
                
                # Daily statistics table
                with st.expander("📋 Daily Details"):
                    display_daily = daily_profit.copy()
                    display_daily['net_profit'] = display_daily['net_profit'].apply(lambda x: format_profit(x, "USD"))
                    display_daily['profit'] = display_daily['profit'].apply(lambda x: format_profit(x, "USD"))
                    display_daily['swap'] = display_daily['swap'].apply(lambda x: format_profit(x, "USD"))
                    display_daily['win_rate'] = display_daily['win_rate'].apply(lambda x: f"{x:.1f}%")
                    st.dataframe(display_daily, use_container_width=True, hide_index=True)
            else:
                st.info("No daily profit data available for the selected period")
        
        with chart_tab2:
            # Equity Curve
            equity_curve = history_service.calculate_equity_curve(
                date_from=date_from_dt,
                date_to=date_to_dt
            )
            
            if not equity_curve.empty:
                fig = go.Figure()
                
                # Equity line
                fig.add_trace(go.Scatter(
                    x=equity_curve['time'],
                    y=equity_curve['equity'],
                    mode='lines',
                    name='Equity',
                    line=dict(color='blue', width=2),
                    fill='tonexty'
                ))
                
                # Balance line (optional, can be added if needed)
                # fig.add_trace(go.Scatter(
                #     x=equity_curve['time'],
                #     y=equity_curve['balance'],
                #     mode='lines',
                #     name='Balance',
                #     line=dict(color='gray', width=1, dash='dash')
                # ))
                
                fig.update_layout(
                    title="Equity Curve",
                    xaxis_title="Date",
                    yaxis_title="Equity (USD)",
                    height=400,
                    hovermode='x unified'
                )
                
                st.plotly_chart(fig, use_container_width=True)
                
                # Drawdown chart
                if 'drawdown' in equity_curve.columns:
                    fig_dd = go.Figure()
                    fig_dd.add_trace(go.Scatter(
                        x=equity_curve['time'],
                        y=equity_curve['drawdown'],
                        mode='lines',
                        name='Drawdown',
                        fill='tozeroy',
                        line=dict(color='red', width=1)
                    ))
                    
                    fig_dd.update_layout(
                        title="Drawdown",
                        xaxis_title="Date",
                        yaxis_title="Drawdown (USD)",
                        height=300,
                        showlegend=False
                    )
                    
                    st.plotly_chart(fig_dd, use_container_width=True)
            else:
                st.info("No equity curve data available for the selected period")
        
        with chart_tab3:
            # Profit/Loss Distribution
            closed_trades = history_service.get_closed_trades(
                date_from=date_from_dt,
                date_to=date_to_dt,
                symbol=symbol_filter
            )
            
            if not closed_trades.empty:
                # Profit distribution histogram
                fig = go.Figure()
                fig.add_trace(go.Histogram(
                    x=closed_trades['net_profit'],
                    nbinsx=30,
                    name='Profit Distribution',
                    marker_color='lightblue'
                ))
                
                fig.update_layout(
                    title="Profit/Loss Distribution",
                    xaxis_title="Profit/Loss (USD)",
                    yaxis_title="Number of Trades",
                    height=400,
                    showlegend=False
                )
                
                # Add vertical line at zero
                fig.add_vline(x=0, line_dash="dash", line_color="red", annotation_text="Break Even")
                
                st.plotly_chart(fig, use_container_width=True)
                
                # Win/Loss pie chart
                winning = len(closed_trades[closed_trades['net_profit'] > 0])
                losing = len(closed_trades[closed_trades['net_profit'] <= 0])
                
                if winning + losing > 0:
                    fig_pie = go.Figure(data=[go.Pie(
                        labels=['Winning Trades', 'Losing Trades'],
                        values=[winning, losing],
                        marker_colors=['green', 'red']
                    )])
                    
                    fig_pie.update_layout(
                        title="Win/Loss Ratio",
                        height=300
                    )
                    
                    st.plotly_chart(fig_pie, use_container_width=True)
            else:
                st.info("No trade distribution data available")
        
        with chart_tab4:
            # Closed Trades Table
            closed_trades = history_service.get_closed_trades(
                date_from=date_from_dt,
                date_to=date_to_dt,
                symbol=symbol_filter
            )
            
            if not closed_trades.empty:
                # Sort by exit time (most recent first)
                closed_trades_display = closed_trades.sort_values('exit_time', ascending=False).copy()
                
                # Format columns for display
                closed_trades_display['entry_time'] = pd.to_datetime(closed_trades_display['entry_time']).dt.strftime('%Y-%m-%d %H:%M')
                closed_trades_display['exit_time'] = pd.to_datetime(closed_trades_display['exit_time']).dt.strftime('%Y-%m-%d %H:%M')
                closed_trades_display['duration'] = closed_trades_display['duration'].apply(
                    lambda x: f"{x.days}d {x.seconds//3600}h {(x.seconds//60)%60}m" if hasattr(x, 'days') else str(x)
                )
                closed_trades_display['entry_price'] = closed_trades_display['entry_price'].apply(lambda x: f"{x:.5f}")
                closed_trades_display['exit_price'] = closed_trades_display['exit_price'].apply(lambda x: f"{x:.5f}")
                closed_trades_display['volume'] = closed_trades_display['volume'].apply(lambda x: f"{x:.2f}")
                closed_trades_display['profit'] = closed_trades_display['profit'].apply(lambda x: format_profit(x, "USD"))
                closed_trades_display['swap'] = closed_trades_display['swap'].apply(lambda x: format_profit(x, "USD"))
                closed_trades_display['net_profit'] = closed_trades_display['net_profit'].apply(lambda x: format_profit(x, "USD"))
                
                # Select and rename columns for display
                display_cols = {
                    'symbol': 'Symbol',
                    'type': 'Type',
                    'entry_time': 'Entry Time',
                    'exit_time': 'Exit Time',
                    'duration': 'Duration',
                    'entry_price': 'Entry Price',
                    'exit_price': 'Exit Price',
                    'volume': 'Volume',
                    'profit': 'Profit',
                    'swap': 'Swap',
                    'net_profit': 'Net Profit'
                }
                
                display_df = closed_trades_display[list(display_cols.keys())].rename(columns=display_cols)
                
                st.dataframe(display_df, use_container_width=True, hide_index=True)
                
                # Export option
                csv = closed_trades.to_csv(index=False)
                st.download_button(
                    label="📥 Download as CSV",
                    data=csv,
                    file_name=f"closed_trades_{date_from}_{date_to}.csv",
                    mime="text/csv",
                    key="perf_export_csv"
                )
            else:
                st.info("No closed trades found for the selected period")
    
    else:
        st.info("📊 No trading data available for the selected period. Start trading to see your performance analytics!")

