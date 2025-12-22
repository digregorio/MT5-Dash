"""Overview tab - Phase 3: Simplified UI and aligned Take Profit/Stop Loss logic"""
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
    """Display account metrics - CLEAN VERSION (no position info or close button)"""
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
    """Render Overview tab - Phase 3 with simplified UI and aligned logic"""
    
    # ========================================
    # 1. ACCOUNT OVERVIEW (clean - no actions)
    # ========================================
    from utils.emojis import CHART
    st.header(f"{CHART} Account Overview")
    display_account_metrics(account_info)
    
    st.divider()
    
    # ========================================
    # 2. PROFIT MANAGEMENT (with Close All button)
    # ========================================
    _render_profit_management_section(account_info)
    
    st.divider()
    
    # ========================================
    # 3. TAKE PROFIT & STOP LOSS CONTROLS
    # ========================================
    _render_take_profit_stop_loss_section(account_info)
    
    st.divider()
    
    # ========================================
    # 4. REAL-TIME PRICES (cleaned up)
    # ========================================
    _render_watchlist_prices_section()
    
    # Check price alerts for watchlist symbols (background task)
    if st.session_state.mt5_service.connected:
        watchlist = st.session_state.data_storage.load_watchlist()
        if watchlist:
            for symbol in watchlist:
                try:
                    price_data = st.session_state.asset_service.get_current_price(symbol)
                    if price_data:
                        # Use a single reference price for alert checks
                        current_price = price_data.get('last') or price_data.get('bid') or price_data.get('ask')
                        if isinstance(current_price, (int, float)) and current_price > 0:
                            st.session_state.price_alert_service.check_price_alerts(symbol, float(current_price))
                except Exception as e:
                    logger.debug(f"Error checking price alerts for {symbol}: {e}")

    # Smart Money alerts for all watchlist assets (throttled)
    if st.session_state.mt5_service.connected:
        watchlist = st.session_state.data_storage.load_watchlist()
        if watchlist:
            import time as _time
            last_run = st.session_state.get('sm_watchlist_scan_last_run', 0.0)
            scan_interval = st.session_state.get('sm_watchlist_scan_interval', 30.0)  # seconds

            if _time.time() - last_run >= scan_interval:
                st.session_state.sm_watchlist_scan_last_run = _time.time()

                sm_config = st.session_state.data_storage.load_smart_money_config()
                tf_label = sm_config.get('default_timeframe', 'H1')
                candles = int(sm_config.get('default_candles_count', 1000))
                signal_alerts_enabled = bool(sm_config.get('signal_alerts_enabled', True))

                # Map UI label to MT5 timeframe
                from utils.constants import TIMEFRAME_MAP
                timeframe = TIMEFRAME_MAP.get(tf_label)

                if signal_alerts_enabled and timeframe is not None:
                    for symbol in watchlist:
                        try:
                            sm_data = st.session_state.smart_money_service.get_all_data(symbol, timeframe, count=candles)
                            if not sm_data:
                                continue
                            # Generate signal; SmartMoneyAutomation will handle de-dupe + alerting
                            st.session_state.smart_money_automation.generate_signal(
                                symbol,
                                timeframe,
                                sm_data,
                                data_storage=st.session_state.data_storage
                            )
                        except Exception as e:
                            logger.debug(f"Error running Smart Money scan for {symbol}: {e}")
    
    # ========================================
    # 5. RECENT ALERTS
    # ========================================
    st.divider()
    st.subheader("🔔 Recent Alerts")
    st.caption("💡 Alerts are shown here and also sent as desktop notifications (popups)")
    alert_history_raw = st.session_state.alert_service.get_alert_history(limit=20)
    if alert_history_raw:
        # Deduplicate keeping the most recent version of each unique alert
        unique_alerts = []
        seen_keys = set()
        
        for alert in reversed(alert_history_raw):
            key = (alert.get('title'), alert.get('message'), alert.get('type'))
            if key not in seen_keys:
                unique_alerts.append(alert)
                seen_keys.add(key)
        
        for alert in unique_alerts[:10]:
            alert_type = alert.get('type', 'unknown')
            icon = ALERT_ICON_MAP.get(alert_type, '🔔')
            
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
    """Render profit management section with Close All Positions button
    
    Note: Uses st.fragment to prevent flickering in other sections.
    Only this section refreshes automatically.
    """
    col_header, col_reset_btn = st.columns([4, 1])
    with col_header:
        st.header("💰 Profit Management")
    with col_reset_btn:
        st.write("")  # Spacing
        if st.button("🔄 Reset Min/Max", use_container_width=True, help="Reset min and max profit tracking to start counting from current profit"):
            st.session_state.profit_manager.reset_tracking()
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
        st.session_state.trade_automation.check_stop_loss(equity, current_profit)
        st.session_state.profit_manager.check_take_profit()
    
    with col1:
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
        
        if st.session_state.take_profit_target and st.session_state.take_profit_target != 0:
            progress = min(max(current_profit / st.session_state.take_profit_target * 100, 0), 100)
            progress_normalized = max(0.0, min(progress / 100, 1.0))
            st.progress(progress_normalized)
            st.caption(f"Target: {format_currency(st.session_state.take_profit_target, currency)} ({progress:.1f}%)")
    
    with col2:
        st.subheader("📈 Profit History")
        
        profit_history = profit_data.get('profit_history', []) if profit_data else []
        
        if not profit_history or (isinstance(profit_history, list) and len(profit_history) == 0):
            profit_history = getattr(st.session_state.profit_manager, 'profit_history', [])
        
        if profit_history and isinstance(profit_history, list) and len(profit_history) > 0:
            fig = create_profit_chart(profit_history)
            if fig:
                st.plotly_chart(fig, use_container_width=True)
            else:
                st.info("📊 Unable to create profit history chart")
        else:
            current_profit_val = profit_data.get('current_profit', 0.0) if profit_data else 0.0
            st.info(f"📊 No profit history yet. Current profit: {current_profit_val:.2f}. History will be tracked as profit changes.")
        
        # Take profit check is already done in line 308 for automation
        # Display message only shown via alert service
    
    # ========================================
    # EMERGENCY CLOSE ALL POSITIONS BUTTON
    # ========================================
    st.divider()
    
    # Initialize close_all_confirmation state
    if 'close_all_confirmation' not in st.session_state:
        st.session_state.close_all_confirmation = False
    if 'close_all_loading' not in st.session_state:
        st.session_state.close_all_loading = False
    
    # Check if there are open positions
    positions_df = st.session_state.mt5_service.get_positions()
    has_positions = not positions_df.empty
    
    if not st.session_state.close_all_confirmation:
        # Normal state - show close all button
        col_btn, col_spacer = st.columns([2, 3])
        with col_btn:
            close_all_btn = st.button(
                "🚨 CLOSE ALL POSITIONS",
                type="primary",
                use_container_width=True,
                disabled=not has_positions or st.session_state.close_all_loading,
                help="Emergency action: Close all open positions immediately (requires confirmation)"
            )
            if close_all_btn:
                st.session_state.close_all_confirmation = True
                st.rerun()
        
        with col_spacer:
            if has_positions:
                st.caption(f"⚠️ Emergency action available - {len(positions_df)} open position(s)")
            else:
                st.caption("✅ No open positions")
    else:
        # Confirmation state
        st.warning(f"⚠️ **CONFIRM: Close {len(positions_df)} open position(s)?**")
        st.caption("This action cannot be undone. All open positions will be closed immediately.")
        
        col_confirm, col_cancel, col_spacer = st.columns([1, 1, 2])
        with col_confirm:
            confirm_btn = st.button(
                "✅ YES, CLOSE ALL",
                type="primary",
                use_container_width=True,
                disabled=st.session_state.close_all_loading
            )
            if confirm_btn:
                st.session_state.close_all_loading = True
                st.session_state.close_all_confirmation = False
                
                # Execute close all
                with st.spinner("Closing all positions..."):
                    result = st.session_state.mt5_service.close_all_positions()
                
                st.session_state.close_all_loading = False
                
                # Show result
                if result.get('success'):
                    st.success(f"✅ Successfully closed {result.get('closed', 0)} position(s)")
                    # Send alert
                    st.session_state.alert_service.send_desktop_notification(
                        "All Positions Closed",
                        f"Successfully closed {result.get('closed', 0)} position(s)"
                    )
                else:
                    st.error(f"❌ Failed to close some positions. Closed: {result.get('closed', 0)}, Failed: {result.get('failed', 0)}")
                    if result.get('errors'):
                        with st.expander("View Errors"):
                            for error in result['errors']:
                                st.error(error)
                
                st.rerun()
        
        with col_cancel:
            cancel_btn = st.button(
                "❌ CANCEL",
                use_container_width=True,
                disabled=st.session_state.close_all_loading
            )
            if cancel_btn:
                st.session_state.close_all_confirmation = False
                st.rerun()


def _render_take_profit_stop_loss_section(account_info):
    """Render Take Profit and Stop Loss controls - Phase 3: Aligned logic, clean UI"""
    st.header("🎯 Risk Management Controls")
    st.caption("Set profit targets and stop loss levels to automate position management")
    
    col_tp, col_sl = st.columns(2)
    
    currency = account_info.get('currency', 'USD') if account_info else 'USD'
    
    # ========== TAKE PROFIT SECTION - PHASE 3: ACCEPTS POSITIVE & NEGATIVE ==========
    with col_tp:
        st.subheader("📈 Take Profit")
        
        # Take Profit Value (now accepts any value like Stop Loss)
        take_profit_value = st.number_input(
            "Take Profit Threshold",
            value=float(st.session_state.get('take_profit_target', 0.0)),
            step=10.0,
            format="%.2f",
            key="tp_value_input",
            help="Close all positions when profit reaches or exceeds this level"
        )
        
        # Auto-close checkbox
        tp_auto_close = st.checkbox(
            "Auto-close positions on target",
            value=st.session_state.profit_manager.auto_close_enabled,
            key="tp_auto_close",
            help="Automatically close all positions when take profit target is reached"
        )
        
        # Apply button
        col_apply, col_clear = st.columns(2)
        with col_apply:
            if st.button("✅ Apply Take Profit", use_container_width=True, type="primary"):
                st.session_state.take_profit_target = take_profit_value
                st.session_state.profit_manager.set_take_profit_target(take_profit_value)
                st.session_state.profit_manager.enable_auto_close(tp_auto_close)
                
                # Show appropriate message
                if take_profit_value > 0:
                    st.success(f"✅ Take Profit set to {format_currency(take_profit_value, currency)}")
                elif take_profit_value < 0:
                    st.success(f"✅ Take Profit set to {format_profit(take_profit_value, currency)}")
                else:
                    st.success(f"✅ Take Profit set to {format_currency(take_profit_value, currency)}")
        
        with col_clear:
            if st.button("🗑️ Clear", use_container_width=True, key="tp_clear"):
                st.session_state.take_profit_target = 0.0
                st.session_state.profit_manager.set_take_profit_target(None)
                st.session_state.profit_manager.enable_auto_close(False)
                st.info("Take Profit cleared")
        
        # Status display - simplified
        if st.session_state.take_profit_target and st.session_state.take_profit_target != 0:
            threshold_display = format_currency(st.session_state.take_profit_target, currency) if st.session_state.take_profit_target > 0 else format_profit(st.session_state.take_profit_target, currency)
            st.info(f"🎯 **Active:** {threshold_display}\n\n{'✅ Auto-close enabled' if st.session_state.profit_manager.auto_close_enabled else '⚠️ Auto-close disabled (manual only)'}")
        else:
            st.info("⚪ No take profit set")
    
    # ========== STOP LOSS SECTION - PHASE 3: CLEAN UI (removed explanatory text) ==========
    with col_sl:
        st.subheader("📉 Stop Loss")
        
        # Stop Loss Value (accepts both positive and negative)
        stop_loss_value = st.number_input(
            "Stop Loss Threshold",
            value=float(st.session_state.get('stop_loss_target', 0.0)),
            step=10.0,
            format="%.2f",
            key="sl_value_input",
            help="Close all positions when profit falls to or below this level"
        )
        
        # Auto-close checkbox
        sl_auto_close = st.checkbox(
            "Auto-close positions on trigger",
            value=st.session_state.trade_automation.stop_loss_enabled,
            key="sl_auto_close",
            help="Automatically close all positions when stop loss is triggered"
        )
        
        # Apply button
        col_apply, col_clear = st.columns(2)
        with col_apply:
            if st.button("✅ Apply Stop Loss", use_container_width=True, type="primary"):
                st.session_state.stop_loss_target = stop_loss_value
                st.session_state.trade_automation.set_stop_loss(
                    enabled=sl_auto_close,
                    value=stop_loss_value
                )
                
                # Show appropriate message
                if stop_loss_value > 0:
                    st.success(f"✅ Stop Loss set to {format_currency(stop_loss_value, currency)}")
                elif stop_loss_value < 0:
                    st.success(f"✅ Stop Loss set to {format_profit(stop_loss_value, currency)}")
                else:
                    st.success(f"✅ Stop Loss set to {format_currency(stop_loss_value, currency)}")
        
        with col_clear:
            if st.button("🗑️ Clear", use_container_width=True, key="sl_clear"):
                st.session_state.stop_loss_target = 0.0
                st.session_state.trade_automation.set_stop_loss(enabled=False, value=0.0)
                st.info("Stop Loss cleared")
        
        # Status display - simplified (no dynamic caption)
        if st.session_state.trade_automation.stop_loss_enabled and st.session_state.stop_loss_target != 0:
            threshold_display = format_currency(st.session_state.stop_loss_target, currency) if st.session_state.stop_loss_target > 0 else format_profit(st.session_state.stop_loss_target, currency)
            st.info(f"🛡️ **Active:** {threshold_display}\n\n{'✅ Auto-close enabled' if sl_auto_close else '⚠️ Auto-close disabled (manual only)'}")
        else:
            st.info("⚪ No stop loss set")


@st.fragment(run_every=2)
def _render_watchlist_prices_section():
    """Render real-time prices for watchlist symbols - CLEANED UP VERSION"""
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
                price_data_list.append({
                    'Symbol': symbol,
                    'Bid': price_data.get('bid', 0),
                    'Ask': price_data.get('ask', 0),
                    'Time': price_data.get('time', datetime.now()).strftime('%H:%M:%S') if isinstance(price_data.get('time'), datetime) else 'N/A'
                })
        except Exception as e:
            logger.error(f"Error getting price for {symbol}: {e}")
    
    if price_data_list:
        price_df = pd.DataFrame(price_data_list)
        display_df = price_df.copy()
        
        # Format prices with 5 decimal places
        for col in ['Bid', 'Ask']:
            display_df[col] = display_df[col].apply(lambda x: f"{x:.5f}" if isinstance(x, (int, float)) else x)
        
        st.dataframe(display_df, use_container_width=True, hide_index=True)
    else:
        st.info("No price data available.")
