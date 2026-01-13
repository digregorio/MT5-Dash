"""Overview tab - Dashboard principal with account summary and profit management

Features:
- Real-time profit display using StateStore (updated by background service)
- SL/TP checks handled by background service (not UI-dependent)
- Flicker-free updates using @st.fragment
- Diagnostic panel for observability
"""
import streamlit as st
import plotly.graph_objects as go
import logging
import time
from typing import List, Optional

from utils.formatters import format_currency, format_profit, format_percentage
from utils.constants import ALERT_ICON_MAP, POSITIVE_ALERT_TYPES, NEGATIVE_ALERT_TYPES
from services.state_store import get_state_store, ProfitData
from services.metrics import get_metrics_service
from services.economic_calendar_service import get_calendar_service

logger = logging.getLogger(__name__)


@st.cache_data(ttl=3, show_spinner=False)
def create_profit_chart(profit_history) -> Optional[go.Figure]:
    """Create simple line chart showing profit variation over time
    
    Args:
        profit_history: List or tuple of profit values (floats) representing profit at each update
        
    Returns:
        Plotly Figure object or None if data is invalid
    """
    # Validate input
    if not profit_history:
        return None
    
    # Convert to list if tuple (from StateStore copy-on-write optimization)
    if isinstance(profit_history, tuple):
        profit_history = list(profit_history)
    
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
        
        # Performance Optimization: Limit to last 300 points
        if len(profit_values) > 300:
            profit_values = profit_values[-300:]
            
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


@st.fragment(run_every=5)
def display_account_metrics():
    """Display account metrics in columns - auto-refreshes every 2s
    
    PERFORMANCE OPTIMIZATION:
    Reads solely from StateStore to avoid blocking MT5 calls in the UI thread.
    """
    state_store = get_state_store()
    account_data = state_store.get_account_data()
    
    # Check if we have valid data
    if not account_data or account_data.balance is None:
        if 'mt5_service' in st.session_state and st.session_state.mt5_service.connected:
             st.caption("Initializing account data...")
        return
    
    # Check for stale data (warning if > 5s old)
    data_age = time.time() - account_data.last_update_time
    if data_age > 5.0 and account_data.last_update_time > 0:
        st.warning(f"⚠️ Data is stale (last update {data_age:.1f}s ago). Check background service.", icon="⚠️")
    
    currency = account_data.currency or 'USD'
    
    # Main metrics
    col1, col2, col3, col4 = st.columns(4)
    
    with col1:
        st.metric(
            "Balance",
            format_currency(account_data.balance, currency)
        )
    
    with col2:
        equity = account_data.equity or 0.0
        credit = account_data.credit or 0.0
        balance = account_data.balance or 0.0
        # Real Equity = Equity - Credit (credit is non-withdrawable bonus)
        real_equity = equity - credit
        equity_change = real_equity - balance
        st.metric(
            "Real Equity",
            format_currency(real_equity, currency),
            delta=format_currency(equity_change, currency)
        )
    
    with col3:
        # Calculate profit from equity - balance if profit field missing
        profit = equity - balance # account_data.profit might not exist in object? 
        # Wait, StateStore AccountData has: balance, equity... 
        # Typically 'profit' is equity - balance in MT5 terms
        
        st.metric(
            "Profit/Loss",
            format_profit(profit, currency),
            delta=format_profit(profit, currency) if profit != 0 else None
        )
    
    with col4:
        margin_level = account_data.margin_level or 0.0
        st.metric(
            "Margin Level",
            format_percentage(margin_level, 1) if margin_level > 0 else "N/A"
        )
    
    # Secondary metrics
    col1, col2, col3, col4 = st.columns(4)
    
    with col1:
        st.metric(
            "Free Margin",
            format_currency(account_data.free_margin or 0.0, currency)
        )
    
    with col2:
        st.metric(
            "Margin Used",
            format_currency(account_data.margin or 0.0, currency)
        )
    
    with col3:
        st.metric(
            "Total Swap",
            format_currency(account_data.total_swap or 0.0, currency)
        )
    
    with col4:
        st.metric(
            "Credit",
            format_currency(account_data.credit or 0.0, currency)
        )


def render_overview_tab():
    """Render Overview tab - Dashboard principal com resumo
    
    Architecture:
    - SL/TP checks are handled by ProfitBackgroundService (runs independently)
    - UI reads from StateStore for display (updated by background service)
    - Fragments provide partial updates to minimize flickering
    - All account data read from StateStore (no direct MT5 calls)
    """
    # Account Metrics Section
    st.header("📊 Account Overview")
    
    # Session Indicator (lightweight status bar)
    _render_session_indicator()
    
    display_account_metrics()
    
    st.divider()
    
    # Profit Management Section - fragment for partial refresh
    _render_profit_management_section()
    
    # Recent Alerts
    st.divider()
    _render_recent_alerts()
    
    # Economic Calendar
    st.divider()
    _render_economic_calendar()


def _render_session_indicator():
    """Lightweight session status indicator.
    
    Shows active trading sessions with visual emphasis on Killzone (Overlap).
    """
    try:
        from services.session_service import SessionService, TradingSession
        from core.time_service import TimeService
        
        status = SessionService.get_session_status()
        sessions = status['active_sessions']
        is_overlap = status['is_overlap']
        mt5_time = status['current_mt5_time']
        
        # Get NY time for display
        ny_time = TimeService.get_ny_time_from_mt5().strftime('%H:%M')
        time_display = f"{mt5_time} MT5 | {ny_time} NY"
        
        if not sessions:
            st.caption(f"⚪ **Markets Closed** ({time_display})")
            return
        
        # Build session pills
        session_pills = []
        for sess in sessions:
            # Skip overlap from list if we'll highlight it separately
            if sess['session'] == 'overlap':
                continue
            session_pills.append(f"{sess['emoji']} {sess['label']}")
        
        # Create container with columns
        cols = st.columns([3, 1])
        
        with cols[0]:
            if is_overlap:
                # Highlight killzone prominently
                st.success(f"⚔️ **KILLZONE ATIVO** ({time_display}) — {' | '.join(session_pills)}")
            else:
                st.info(f"🕐 **{' | '.join(session_pills)}** ({time_display})")
        
        with cols[1]:
            # Show market status
            st.caption(status['market_status'])
            
    except Exception as e:
        # Fail silently - this is non-critical UI
        logger.debug(f"Session indicator error: {e}")






def _render_economic_calendar():
    """Render economic calendar section with high-impact events."""
    st.subheader("📅 Economic Calendar")
    
    calendar_service = get_calendar_service()
    cache_info = calendar_service.get_cache_info()
    
    # Header row with filter and refresh button
    col_filter, col_info, col_refresh = st.columns([2, 2, 1])
    
    with col_filter:
        date_filter = st.radio(
            "Filter",
            options=['today', 'week'],
            format_func=lambda x: 'Today' if x == 'today' else 'This Week',
            horizontal=True,
            key="calendar_date_filter"
        )
    
    with col_info:
        if cache_info['has_cache']:
            st.caption(f"📊 {cache_info['event_count']} events | Updated: {cache_info['last_updated']}")
        else:
            st.caption("⚠️ No cached data. Click Refresh.")
    
    with col_refresh:
        if st.button("🔄 Refresh", key="refresh_calendar", use_container_width=True):
            with st.spinner("Fetching calendar..."):
                if calendar_service.refresh_calendar():
                    st.success("Calendar updated!")
                    st.rerun()
                else:
                    st.error("Failed to fetch calendar. Check logs.")
    
    # Get events
    events_df = calendar_service.get_events(date_filter=date_filter)
    
    if events_df.empty:
        if not cache_info['has_cache']:
            st.info("📭 No calendar data. Click **Refresh** to fetch events from Investing.com.")
        else:
            st.info(f"📭 No events for {'today' if date_filter == 'today' else 'this week'}.")
        return
    
    # Format importance with icons
    def format_importance(imp):
        if imp == 'high':
            return '🔴 High'
        elif imp == 'medium':
            return '🟡 Medium'
        return imp
    
    # Format currency with country flag image URLs
    def get_flag_url(cur):
        # Map currency to ISO country code (lowercase)
        mapping = {
            'USD': 'us', 'EUR': 'eu', 'GBP': 'gb', 
            'JPY': 'jp', 'CHF': 'ch', 'AUD': 'au', 
            'CAD': 'ca', 'NZD': 'nz', 'CNY': 'cn',
            'RUB': 'ru', 'BRL': 'br'
        }
        cur_upper = cur.upper() if isinstance(cur, str) else cur
        country_code = mapping.get(cur_upper)
        if country_code:
            return f"https://flagcdn.com/48x36/{country_code}.png"
        return None  # No image for others

    # Prepare display dataframe
    display_df = events_df.copy()
    display_df['importance'] = display_df['importance'].apply(format_importance)
    display_df['Flag'] = display_df['currency'].apply(get_flag_url)
    
    # Mark past events - CRITICAL: Use NY time, not local computer time!
    # Events from Investing are in NY timezone
    from core.time_service import TimeService
    now_ny = TimeService.get_ny_time_from_mt5()
    today_str = now_ny.strftime('%d/%m/%Y')
    current_time_ny = now_ny.strftime('%H:%M')
    
    def is_past_event(row):
        """Check if event has already passed (using NY time)."""
        try:
            if row['date'] < today_str:
                return True
            elif row['date'] == today_str and row['time'] < current_time_ny:
                return True
        except:
            pass
        return False
    
    display_df['is_past'] = display_df.apply(is_past_event, axis=1)
    
    # Rename columns for display
    display_df = display_df.rename(columns={
        'date': 'Date',
        'time': 'Time',
        'currency': 'Cur',
        'importance': 'Imp',
        'event': 'Event',
        'actual': 'Actual',
        'forecast': 'Forecast',
        'previous': 'Previous'
    })
    
    # Column configuration
    column_config = {
        'Flag': st.column_config.ImageColumn('Country', width='small'),
        'Cur': st.column_config.TextColumn('Cur', width='small'),
        'Imp': st.column_config.TextColumn('Imp', width='medium'),
    }

    # Display columns
    cols_to_show = ['Flag', 'Date', 'Time', 'Cur', 'Imp', 'Event', 'Actual', 'Forecast', 'Previous']
    
    # Show table with styling (Pandas Styler for grey text on past events)
    # Note: st.dataframe supports styler objects
    def style_past_events(row):
        color = '#666666' if row['is_past'] else 'white'
        return [f'color: {color}'] * len(row)

    st.dataframe(
        display_df.style.apply(style_past_events, axis=1),
        use_container_width=True,
        hide_index=True,
        height=600,
        column_order=cols_to_show,
        column_config=column_config
    )


@st.fragment(run_every=10)
def _render_recent_alerts():
    """Render recent alerts section."""
    st.subheader("🔔 Recent Alerts")
    st.caption("💡 Alerts are shown here and also sent as desktop notifications (popups)")
    
    alert_history = st.session_state.alert_service.get_alert_history(limit=10)
    if alert_history:
        # Display most recent alerts first (already limited to 10)
        for alert in alert_history[::-1]:  # Reverse to show newest first
            alert_type = alert.get('type', 'unknown')
            icon = ALERT_ICON_MAP.get(alert_type, '📢')
            
            # Use different styling based on alert type
            if alert_type in POSITIVE_ALERT_TYPES:
                st.success(f"{icon} **{alert.get('title', 'Alert')}** - {alert.get('timestamp', 'Unknown time')}\\n\\n{alert.get('message', '')}")
            elif alert_type in NEGATIVE_ALERT_TYPES:
                st.error(f"{icon} **{alert.get('title', 'Alert')}** - {alert.get('timestamp', 'Unknown time')}\\n\\n{alert.get('message', '')}")
            else:
                st.info(f"{icon} **{alert.get('title', 'Alert')}** - {alert.get('timestamp', 'Unknown time')}\\n\\n{alert.get('message', '')}")
    else:
        st.info("No recent alerts")


@st.fragment(run_every=3)
def _render_profit_management_fragment():
    """Fragment for profit management display - auto-refreshes every 1 second.
    
    This fragment reads from StateStore (updated by background service)
    and provides partial updates without full page reruns.
    
    IMPORTANT: SL/TP checks are NOT done here - they run in background service!
    This is purely for DISPLAY purposes.
    """
    state_store = get_state_store()
    profit_data = state_store.get_profit_data()
    account_data = state_store.get_account_data()
    
    currency = account_data.currency or 'USD'
    
    col1, col2 = st.columns(2)
    
    with col1:
        # Display profit metrics from StateStore
        st.metric("Current Profit", format_profit(profit_data.current_profit, currency))
        
        if profit_data.max_profit is not None:
            st.metric("Max Profit", format_profit(profit_data.max_profit, currency))
        else:
            st.metric("Max Profit", format_profit(0.0, currency))
        
        if profit_data.min_profit is not None:
            st.metric("Min Profit", format_profit(profit_data.min_profit, currency))
        else:
            st.metric("Min Profit", format_profit(0.0, currency))
        
        # Take profit progress
        take_profit_target = st.session_state.get('take_profit_target', 0.0)
        if take_profit_target > 0:
            progress = min(max(profit_data.current_profit / take_profit_target * 100, 0), 100)
            progress_normalized = max(0.0, min(progress / 100, 1.0))
            st.progress(progress_normalized)
            st.caption(f"Target: {format_currency(take_profit_target, currency)} ({progress:.1f}%)")
    
    with col2:
        # Profit History Chart
        st.subheader("📈 Profit History")
        
        profit_history = profit_data.profit_history
        
        # Fallback: try direct access from profit_manager if StateStore doesn't have it
        if not profit_history:
            profit_history = getattr(st.session_state.profit_manager, 'profit_history', [])
        
        # Display chart or message
        if profit_history and len(profit_history) > 0:
            fig = create_profit_chart(profit_history)
            if fig:
                st.plotly_chart(fig, use_container_width=True, key="profit_chart_fragment")
            else:
                st.info("⚠️ Unable to create profit history chart")
        else:
            st.info(f"📊 No profit history yet. Current profit: {profit_data.current_profit:.2f}. History will be tracked as profit changes.")
        
        # Show take profit reached message
        take_profit_target = st.session_state.get('take_profit_target', 0.0)
        if take_profit_target > 0 and profit_data.current_profit >= take_profit_target:
            st.success(f"✓ Take profit target reached! ({format_profit(profit_data.current_profit, currency)})")


def _render_profit_management_section():
    """Render profit management section
    
    Architecture:
    - SL/TP checks run in ProfitBackgroundService (daemon thread)
    - UI reads from StateStore for display
    - All data fetched from StateStore (updated by background service every 1s)
    
    IMPORTANT: SL/TP automation is handled by background service, NOT here!
    The background service runs regardless of UI state.
    """
    col_header, col_reset_btn, col_diag_btn = st.columns([3, 1, 1])
    
    with col_header:
        st.header("💰 Profit Management")
    
    with col_reset_btn:
        st.write("")  # Spacing
        if st.button("🔄 Reset Min/Max", use_container_width=True, help="Reset min and max profit tracking to start counting from current profit"):
            st.session_state.profit_manager.reset_tracking()
            # Invalidate cache to force immediate update
            if 'profit_updater' in st.session_state:
                st.session_state.profit_updater.invalidate_cache()
            # Also reset StateStore - use cached profit (non-blocking)
            state_store = get_state_store()
            current_profit = state_store.get_profit_data().current_profit
            state_store.update_profit_data(
                current_profit=current_profit,
                max_profit=current_profit,
                min_profit=current_profit
            )
            st.success("Profit tracking reset!")
    
    with col_diag_btn:
        st.write("")  # Spacing
        show_diagnostics = st.checkbox("🔍 Diagnostics", value=False, key="show_profit_diagnostics")
    
    # Show diagnostics panel if enabled
    if show_diagnostics:
        _render_diagnostics_panel()
    
    # Seek Zero Protection Toggle
    st.divider()
    col_sz, col_sz_status = st.columns([1, 3])
    with col_sz:
        seek_zero_enabled = st.toggle(
            "🎯 Seek Zero",
            value=st.session_state.trade_automation.seek_zero_enabled,
            help="Fecha todas as posições quando profit atingir o alvo de $1 (recuperação total ou proteção de capital)."
        )
    
    with col_sz_status:
        if seek_zero_enabled:
            st.info("✅ **Proteção Ativa** - Alvo: Recuperar para **$1.00** ou proteger em **$1.00**")
        else:
            st.caption("⚪ Inativo")
            
    if seek_zero_enabled != st.session_state.trade_automation.seek_zero_enabled:
        st.session_state.trade_automation.set_seek_zero(seek_zero_enabled)
        st.rerun()

    # Equity Seeker (New Feature)
    st.divider()
    col_es, col_es_target, col_es_status = st.columns([1, 1, 2])
    
    with col_es:
        equity_seeker_enabled = st.toggle(
            "💸 Equity Seeker",
            value=st.session_state.trade_automation.equity_seeker_enabled,
            help="Fecha todas as posições quando o Real Equity (Equity - Credit) atingir o valor alvo."
        )
    
    with col_es_target:
        # Dynamic update allowed
        es_target_value = st.number_input(
            "Target Real Equity ($)",
            value=float(st.session_state.trade_automation.equity_seeker_target),
            step=100.0,
            # If enabled, maybe disable edit to prevent accidents? 
            # Or allow edit to adjust target on the fly. Allowing edit is better.
            help="Valor de Real Equity (Equity - Credit) para encerramento global."
        )
        
    with col_es_status:
        if equity_seeker_enabled:
             # Show logic inferred
             side = st.session_state.trade_automation.equity_seeker_side
             mode = "Aguardando..."
             if side == 'below':
                 mode = "Take Profit Global (⬆️)"
             elif side == 'above':
                 mode = "Stop Loss Global (⬇️)"
             
             st.info(f"✅ **Ativo** - {mode}")
        else:
             st.caption("⚪ Inativo")

    # Handle updates logic
    if (equity_seeker_enabled != st.session_state.trade_automation.equity_seeker_enabled or 
        es_target_value != st.session_state.trade_automation.equity_seeker_target):
        
        st.session_state.trade_automation.set_equity_seeker(equity_seeker_enabled, es_target_value)
        st.rerun()

    # Dual Trigger Configuration (New Feature)
    with st.expander("⚡ Triggers Automáticos do Zero Seeker", expanded=False):
        st.caption("Configure gatilhos para ativar o Zero Seeker automaticamente quando o profit atingir valores específicos.")
        
        automation = st.session_state.trade_automation
        
        # Negative Trigger (Recovery Mode)
        st.markdown("##### 📉 Trigger Negativo (Recuperação)")
        col_neg_enable, col_neg_value = st.columns([1, 2])
        
        with col_neg_enable:
            neg_trigger_enabled = st.checkbox(
                "Habilitar",
                value=automation.seek_zero_trigger_negative_enabled,
                key="neg_trigger_enable",
                help="Ativa Zero Seeker quando o profit cair para o valor definido."
            )
        
        with col_neg_value:
            neg_trigger_value = st.number_input(
                "Ativar quando Profit cair para ($):",
                value=float(automation.seek_zero_trigger_negative_value),
                max_value=0.0,
                step=10.0,
                help="Valor negativo. Ex: -50 ativa quando profit <= -$50",
                disabled=not neg_trigger_enabled,
                key="neg_trigger_value"
            )
        
        if neg_trigger_enabled and neg_trigger_value < 0:
            st.info(f"📉 Se o profit **cair** para **${neg_trigger_value:.2f}**, o Zero Seeker será ativado em modo **Recuperação** (fecha no 0 ao subir).")
        
        st.divider()
        
        # Positive Trigger (Protection Mode)
        st.markdown("##### 📈 Trigger Positivo (Proteção)")
        col_pos_enable, col_pos_value = st.columns([1, 2])
        
        with col_pos_enable:
            pos_trigger_enabled = st.checkbox(
                "Habilitar",
                value=automation.seek_zero_trigger_positive_enabled,
                key="pos_trigger_enable",
                help="Ativa Zero Seeker quando o profit subir para o valor definido."
            )
        
        with col_pos_value:
            pos_trigger_value = st.number_input(
                "Ativar quando Profit subir para ($):",
                value=float(automation.seek_zero_trigger_positive_value),
                min_value=0.0,
                step=10.0,
                help="Valor positivo. Ex: 50 ativa quando profit >= $50",
                disabled=not pos_trigger_enabled,
                key="pos_trigger_value"
            )
        
        if pos_trigger_enabled and pos_trigger_value > 0:
            st.success(f"📈 Se o profit **subir** para **+${pos_trigger_value:.2f}**, o Zero Seeker será ativado em modo **Proteção** (fecha no 0 se cair).")
        
        # Info about dual triggers
        if neg_trigger_enabled and pos_trigger_enabled:
            st.warning("⚡ **Ambos os triggers estão ativos!** O primeiro a ser atingido ativará o Zero Seeker.")
        
        # Save settings if changed
        neg_changed = (neg_trigger_enabled != automation.seek_zero_trigger_negative_enabled or 
                       neg_trigger_value != automation.seek_zero_trigger_negative_value)
        pos_changed = (pos_trigger_enabled != automation.seek_zero_trigger_positive_enabled or 
                       pos_trigger_value != automation.seek_zero_trigger_positive_value)
        
        if neg_changed:
            automation.set_seek_zero_trigger_negative(neg_trigger_enabled, neg_trigger_value)
        if pos_changed:
            automation.set_seek_zero_trigger_positive(pos_trigger_enabled, pos_trigger_value)
        if neg_changed or pos_changed:
            st.rerun()

    st.divider()
    
    # Use fragment for auto-updating profit display
    # Fragment refreshes independently every 1 second
    _render_profit_management_fragment()
    
    # Legacy Updater Removed:
    # 2024-12-28: Removed blocking call to _update_legacy_profit_data.
    # The UI now relies 100% on StateStore updated by NotificationService (background thread).
    # This eliminates thread contention on the MT5 bridge.


def _update_legacy_profit_data(account_info):
    """Update legacy ProfitUpdater for backward compatibility.
    
    Note: SL/TP checks are now handled by ProfitBackgroundService.
    This is kept for components that might still rely on ProfitUpdater.
    """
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
    # This is now secondary to the background service
    profit_data = st.session_state.profit_updater.update_profit_data(
        refresh_interval=refresh_interval,
        on_new_max=lambda new_max, old_max: st.session_state.alert_service.alert_new_max_profit(new_max, old_max),
        on_new_min=lambda new_min, old_min: st.session_state.alert_service.alert_new_min_profit(new_min, old_min)
    )
    
    # Update equity tracking (for legacy compatibility)
    if account_info:
        equity = account_info.get('equity', 0)
        if equity > 0:
            st.session_state.profit_manager.update_equity_tracking(equity)


def _render_diagnostics_panel():
    """Render diagnostics panel showing system health metrics."""
    metrics_service = get_metrics_service()
    diag = metrics_service.get_diagnostics()
    
    with st.expander("🔍 System Diagnostics", expanded=True):
        col1, col2, col3 = st.columns(3)
        
        with col1:
            st.markdown("**Connection**")
            if diag.mt5_connected:
                st.success("MT5: Connected")
            else:
                st.error("MT5: Disconnected")
            
            # Background service status
            if diag.background_service_running:
                st.success("Background Service: Running")
            else:
                st.warning("Background Service: Stopped")
        
        with col2:
            st.markdown("**Polling**")
            st.metric("Poll Count", diag.poll_count)
            st.metric("Data Age", f"{diag.data_age_seconds:.1f}s")
            st.metric("Polls/min", f"{diag.polls_per_minute:.1f}")
        
        with col3:
            st.markdown("**Performance**")
            st.metric("Latency (avg)", f"{diag.mt5_latency_avg_ms:.2f}ms")
            st.metric("Latency (p95)", f"{diag.mt5_latency_p95_ms:.2f}ms")
            
            # Circuit breaker status
            if diag.circuit_state == "closed":
                st.success(f"Circuit: {diag.circuit_state}")
            elif diag.circuit_state == "half_open":
                st.warning(f"Circuit: {diag.circuit_state}")
            else:
                st.error(f"Circuit: {diag.circuit_state}")
        
        # Show stale data warning
        if diag.data_age_seconds > 5.0:
            st.warning(f"⚠️ Data may be stale (last update: {diag.data_age_seconds:.1f}s ago)")
        
        # Show error info if any
        if diag.consecutive_errors > 0:
            st.error(f"⚠️ {diag.consecutive_errors} consecutive errors. Last: {diag.last_error}")
