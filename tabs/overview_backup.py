"""Overview tab - Dashboard principal with account summary and profit management"""
import streamlit as st
import plotly.graph_objects as go
import pandas as pd
from datetime import datetime
import logging

from utils.formatters import format_currency, format_profit
from utils.constants import ALERT_ICON_MAP, POSITIVE_ALERT_TYPES, NEGATIVE_ALERT_TYPES

logger = logging.getLogger(__name__)


def create_profit_chart(profit_history):
    """Create simple line chart showing profit variation over time
    
    Args:
        profit_history: List of profit values (floats) representing profit at each update
        
    Returns:
        Plotly Figure object or None if data is invalid
    """
    # Validate input
    if not profit_history:
        return None
    
    # Ensure it's a list and has values
    if not isinstance(profit_history, list):
        return None
    
    if len(profit_history) == 0:
        return None
    
    try:
        # Convert to list of floats (handle any type issues)
        profit_values = []
        for val in profit_history:
            try:
                profit_values.append(float(val))
            except (ValueError, TypeError):
                continue
        
        if len(profit_values) == 0:
            return None
        
        # Create x-axis (simply sequential indices)
        x_axis = list(range(len(profit_values)))
        
        # Determine color based on current profit
        current_profit = profit_values[-1]
        line_color = '#089981' if current_profit >= 0 else '#F23645'  # Green for positive, red for negative
        
        # Create figure with simple line chart
        fig = go.Figure()
        
        # Add profit line
        fig.add_trace(go.Scatter(
            x=x_axis,
            y=profit_values,
            mode='lines',
            name='Profit',
            line=dict(color=line_color, width=2),
            hovertemplate='Update: %{x}<br>Profit: %{y:,.2f}<extra></extra>'
        ))
        
        # Add zero reference line
        fig.add_hline(
            y=0, 
            line_dash="dash", 
            line_color="gray", 
            opacity=0.5,
            annotation_text="Zero",
            annotation_position="right"
        )
        
        # Update layout - simple and clean
        fig.update_layout(
            title="Profit History",
            xaxis_title="Time (Updates)",
            yaxis_title="Profit",
            height=300,
            showlegend=False,
            hovermode='x unified',
            margin=dict(l=50, r=50, t=50, b=50),
            template="plotly_dark",
            plot_bgcolor='rgb(30, 30, 30)',
            paper_bgcolor='rgb(20, 20, 20)',
            font=dict(color='white', size=10),
            xaxis=dict(
                showgrid=True,
                gridcolor='rgba(128, 128, 128, 0.2)',
                showline=False
            ),
            yaxis=dict(
                showgrid=True,
                gridcolor='rgba(128, 128, 128, 0.2)',
                showline=False,
                zeroline=True,
                zerolinecolor='gray',
                zerolinewidth=1
            )
        )
        
        return fig
        
    except Exception as e:
        logger.error(f"Error creating profit chart: {e}", exc_info=True)
        return None




def display_account_metrics(account_info):
    """Display account metrics in columns"""
    if not account_info:
        error_msg = st.session_state.get('mt5_error', 'Unknown error')
        st.error(f"Unable to retrieve account information. Error: {error_msg}")
        st.info("💡 **Tips:**\n- Make sure MetaTrader 5 is running\n- Ensure you're logged into your MT5 account\n- Check the connection status in the sidebar")
        return
    
    currency = account_info.get('currency', 'USD')
    
    # Main metrics
    col1, col2, col3, col4 = st.columns(4)
    
    with col1:
        st.metric(
            "Balance",
            format_currency(account_info['balance'], currency)
        )
    
    with col2:
        equity = account_info['equity']
        balance = account_info['balance']
        equity_change = equity - balance
        st.metric(
            "Equity",
            format_currency(equity, currency),
            delta=format_currency(equity_change, currency)
        )
    
    with col3:
        profit = account_info['profit']
        st.metric(
            "Profit/Loss",
            format_profit(profit, currency),
            delta=format_profit(profit, currency) if profit != 0 else None
        )
    
    with col4:
        margin_level = account_info.get('margin_level', 0)
        from utils.formatters import format_percentage
        st.metric(
            "Margin Level",
            format_percentage(margin_level, 1) if margin_level > 0 else "N/A"
        )
    
    # Secondary metrics
    col1, col2, col3, col4 = st.columns(4)
    
    with col1:
        st.metric(
            "Free Margin",
            format_currency(account_info['free_margin'], currency)
        )
    
    with col2:
        st.metric(
            "Margin Used",
            format_currency(account_info['margin'], currency)
        )
    
    with col3:
        st.metric(
            "Leverage",
            f"1:{account_info['leverage']}"
        )
    
    with col4:
        st.metric(
            "Server",
            account_info.get('server', 'N/A')
        )


def render_overview_tab(account_info):
    """Render Overview tab - Dashboard principal com resumo"""
    st.header("📊 Account Overview")
    display_account_metrics(account_info)
    
    st.divider()
    
    # Real-time Watchlist Prices Section
    _render_watchlist_prices_section()
    
    st.divider()
    
    # Profit Management Section - uses fragment for partial refresh
    _render_profit_management_section(account_info)
    
    # Check price alerts for watchlist symbols
    if st.session_state.mt5_service.connected:
        watchlist = st.session_state.data_storage.load_watchlist()
        if watchlist:
            for symbol in watchlist:
                try:
                    price_data = st.session_state.asset_service.get_current_price(symbol)
                    if price_data:
                        current_price = price_data.get('last') or price_data.get('bid') or price_data.get('ask')
                        if isinstance(current_price, (int, float)) and current_price > 0:
                            # Check price alerts (this will trigger desktop notifications)
                            st.session_state.price_alert_service.check_price_alerts(symbol, float(current_price))
                except Exception as e:
                    logger.debug(f"Error checking price alerts for {symbol}: {e}")
    
    # Recent Alerts
    st.divider()
    st.subheader("🔔 Recent Alerts")
    st.caption("💡 Alerts are shown here and also sent as desktop notifications (popups)")
    alert_history_raw = st.session_state.alert_service.get_alert_history(limit=20)
    if alert_history_raw:
        # Deduplicate keeping the most recent version of each unique alert
        unique_alerts = []
        seen_keys = set()
        
        # Parse from newest to oldest to preserve most recent instance
        for alert in reversed(alert_history_raw):
            # Key ignores timestamp to identify "same" alerts
            key = (alert.get('title'), alert.get('message'), alert.get('type'))
            if key not in seen_keys:
                unique_alerts.append(alert)
                seen_keys.add(key)
        
        # Show top unique alerts
        for alert in unique_alerts[:10]:
            alert_type = alert.get('type', 'unknown')
            icon = ALERT_ICON_MAP.get(alert_type, '📢')
            
            # Use different styling based on alert type
            if alert_type in POSITIVE_ALERT_TYPES:
                st.success(f"{icon} **{alert.get('title', 'Alert')}** - {alert.get('timestamp', 'Unknown time')}\n\n{alert.get('message', '')}")
            elif alert_type in NEGATIVE_ALERT_TYPES:
                st.error(f"{icon} **{alert.get('title', 'Alert')}** - {alert.get('timestamp', 'Unknown time')}\n\n{alert.get('message', '')}")
            else:
                st.info(f"{icon} **{alert.get('title', 'Alert')}** - {alert.get('timestamp', 'Unknown time')}\n\n{alert.get('message', '')}")
    else:
        st.info("No recent alerts")


@st.fragment(run_every=st.session_state.get('refresh_interval', 0.5))
def _render_profit_management_section(account_info):
    """Render profit management section
    
    Note: Uses st.fragment for isolated auto-refresh every X seconds.
    This completely eliminates flickering in other tabs by preventing global reruns.
    """
    col_header, col_reset_btn = st.columns([4, 1])
    with col_header:
        st.header("💰 Profit Management")
    with col_reset_btn:
        st.write("")  # Spacing
        if st.button("🔄 Reset Min/Max", use_container_width=True, help="Reset min and max profit tracking to start counting from current profit"):
            st.session_state.profit_manager.reset_tracking()
            # Invalidate cache to force immediate update
            if 'profit_updater' in st.session_state:
                st.session_state.profit_updater.invalidate_cache()
            st.success("Profit tracking reset!")
    
    col1, col2 = st.columns(2)
    
    # Initialize ProfitUpdater if not exists
    if 'profit_updater' not in st.session_state:
        from services.profit_updater import ProfitUpdater
        st.session_state.profit_updater = ProfitUpdater(
            st.session_state.profit_manager,
            st.session_state.mt5_service
        )
    
    # Get refresh interval from settings
    refresh_interval = st.session_state.get('refresh_interval', 1.0)
    
    # Update profit data using ProfitUpdater (only updates if interval passed)
    # This updates data in background without triggering UI rerun
    profit_data = st.session_state.profit_updater.update_profit_data(
        refresh_interval=refresh_interval,
        on_new_max=lambda new_max, old_max: st.session_state.alert_service.alert_new_max_profit(new_max, old_max),
        on_new_min=lambda new_min, old_min: st.session_state.alert_service.alert_new_min_profit(new_min, old_min)
    )
    
    # Update equity tracking
    if account_info:
        equity = account_info.get('equity', 0)
        if equity > 0:
            st.session_state.profit_manager.update_equity_tracking(equity)
    
    # Check Stop Loss and Take Profit automation
    current_profit = profit_data.get('current_profit', 0.0)
    if account_info:
        equity = account_info.get('equity', 0)
        # Check stop loss (TradeAutomation)
        st.session_state.trade_automation.check_stop_loss(equity, current_profit)
        # Check take profit (ProfitManager - this handles auto-close if enabled)
        st.session_state.profit_manager.check_take_profit()
    
    with col1:
        # Use data from ProfitUpdater (cached or freshly updated)
        current_profit = profit_data.get('current_profit', 0.0)
        max_profit = profit_data.get('max_profit')
        min_profit = profit_data.get('min_profit')
        
        currency = account_info.get('currency', 'USD') if account_info else 'USD'
        
        st.metric("Current Profit", format_profit(current_profit, currency))
        if max_profit is not None:
            st.metric("Max Profit", format_profit(max_profit, currency))
        else:
            st.metric("Max Profit", format_profit(0.0, currency))
        if min_profit is not None:
            st.metric("Min Profit", format_profit(min_profit, currency))
        else:
            st.metric("Min Profit", format_profit(0.0, currency))
        
        if st.session_state.take_profit_target > 0:
            progress = min(max(current_profit / st.session_state.take_profit_target * 100, 0), 100)
            progress_normalized = max(0.0, min(progress / 100, 1.0))
            st.progress(progress_normalized)
            st.caption(f"Target: {format_currency(st.session_state.take_profit_target, currency)} ({progress:.1f}%)")
    
    with col2:
        # Profit History Chart
        st.subheader("📈 Profit History")
        
        # Get profit history from profit_data (already updated above)
        # profit_data is defined in the outer scope from update_profit_data() call
        profit_history = profit_data.get('profit_history', []) if profit_data else []
        
        # Fallback: try direct access from profit_manager if profit_data doesn't have it
        if not profit_history or (isinstance(profit_history, list) and len(profit_history) == 0):
            profit_history = getattr(st.session_state.profit_manager, 'profit_history', [])
        
        # Display chart or message
        if profit_history and isinstance(profit_history, list) and len(profit_history) > 0:
            fig = create_profit_chart(profit_history)
            if fig:
                st.plotly_chart(fig, use_container_width=True)
            else:
                st.info("⚠️ Unable to create profit history chart")
        else:
            # Show helpful message
            current_profit_val = profit_data.get('current_profit', 0.0) if profit_data else 0.0
            st.info(f"📊 No profit history yet. Current profit: {current_profit_val:.2f}. History will be tracked as profit changes.")
        
        # Check take profit
        take_profit_result = st.session_state.profit_manager.check_take_profit(
            on_target_reached=lambda current, target: st.session_state.alert_service.alert_profit_threshold(
                current, target, "reached"
            )
        )
        
        if take_profit_result.get('reached'):
            currency = account_info.get('currency', 'USD') if account_info else 'USD'
            st.success(f"✓ Take profit target reached! ({format_profit(take_profit_result['current_profit'], currency)})")

@st.fragment(run_every=2)
def _render_watchlist_prices_section():
    """Render real-time prices for watchlist symbols with isolated refresh"""
    watchlist = st.session_state.data_storage.load_watchlist()
    if not watchlist:
        st.info("💡 Add symbols to your watchlist in the 'Asset Analysis' tab to see real-time prices here.")
        return

    st.subheader("💹 Real-time Prices")
    
    price_data_list = []
    for symbol in watchlist:
        try:
            price_data = st.session_state.asset_service.get_current_price(symbol)
            if price_data:
                spread = price_data.get('ask', 0) - price_data.get('bid', 0)
                spread_pips = spread * 10000 if spread > 0 else 0
                
                prev_price_key = f"prev_price_{symbol}"
                if prev_price_key not in st.session_state:
                    st.session_state[prev_price_key] = price_data.get('last', 0)
                
                prev_price = st.session_state[prev_price_key]
                current_price = price_data.get('last', price_data.get('bid', 0))
                
                change_pct = ((current_price - prev_price) / prev_price * 100) if prev_price > 0 else 0
                st.session_state[prev_price_key] = current_price
                
                price_data_list.append({
                    'Symbol': symbol,
                    'Bid': price_data.get('bid', 0),
                    'Ask': price_data.get('ask', 0),
                    'Last': current_price,
                    'Spread': spread,
                    'Spread (pips)': f"{spread_pips:.1f}",
                    'Change %': change_pct,
                    'Time': price_data.get('time', datetime.now()).strftime('%H:%M:%S') if isinstance(price_data.get('time'), datetime) else 'N/A'
                })
        except Exception as e:
            logger.error(f"Error getting price for {symbol}: {e}")
    
    if price_data_list:
        price_df = pd.DataFrame(price_data_list)
        display_df = price_df.copy()
        for col in ['Bid', 'Ask', 'Last', 'Spread']:
            display_df[col] = display_df[col].apply(lambda x: f"{x:.5f}" if isinstance(x, (int, float)) else x)
        display_df['Change %'] = display_df['Change %'].apply(lambda x: f"{x:+.2f}%" if isinstance(x, (int, float)) else x)
        
        def color_change(val):
            if isinstance(val, str) and '%' in val:
                num = float(val.replace('%', '').replace('+', ''))
                return 'color: #089981' if num > 0 else ('color: #f23645' if num < 0 else '')
            return ''
        
        styled_df = display_df.style.map(color_change, subset=['Change %'])
        st.dataframe(styled_df, use_container_width=True, hide_index=True)
    else:
        st.info("No price data available.")
