"""Signals tab - Display and manage Smart Money trading signals.

Architecture:
- Uses @st.fragment for auto-refreshing signal list without full page reruns
- SignalsService handles caching internally (1 second TTL)
- Optimized for flicker-free updates
"""
import streamlit as st
import logging
from typing import Dict, List

logger = logging.getLogger(__name__)

# Page size for pagination
PAGE_SIZE = 20


def render_signals_tab():
    """Render the Signals tab with active and completed signals."""
    st.header("📊 Trading Signals")
    st.caption("Smart Money signals generated from watchlist analysis")
    
    # Get signals service (initialized in app.py for persistence)
    signals_service = st.session_state.signals_service
    
    # Build view model (cached internally for 1 second)
    try:
        vm = signals_service.build_view_model(limit=100)
    except Exception as e:
        logger.error(f"Error building signals view model: {e}")
        st.error(f"Error loading signals: {e}")
        return
    
    active_signals = vm.get('active', [])
    completed_signals = vm.get('completed', [])
    status_by_key = vm.get('status_by_key', {})
    
    # Summary metrics
    col1, col2, col3, col4 = st.columns(4)
    with col1:
        st.metric("Active Signals", len(active_signals))
    with col2:
        st.metric("Completed", len(completed_signals))
    with col3:
        confirmed_count = sum(1 for s in active_signals if s.get('confirmed'))
        st.metric("Confirmed", confirmed_count)
    with col4:
        total = len(active_signals) + len(completed_signals)
        st.metric("Total", total)
    
    st.divider()
    
    # Use fragment for auto-refreshing signal content
    _render_signals_content_fragment()
    
    # Clear signals button (outside fragment - only updates on user action)
    st.divider()
    col1, col2 = st.columns([4, 1])
    with col2:
        if st.button("🗑️ Clear All Signals", type="secondary", use_container_width=True):
            st.session_state.data_storage.clear_smart_money_signals()
            st.success("All signals cleared!")
            st.rerun()


@st.fragment(run_every=2)
def _render_signals_content_fragment():
    """Fragment for auto-refreshing signal content every 2 seconds.
    
    This provides flicker-free updates without full page reruns.
    The SignalsService internally caches data for 1 second.
    """
    # Get signals service (initialized in app.py for persistence)
    signals_service = st.session_state.signals_service
    
    try:
        vm = signals_service.build_view_model(limit=100)
    except Exception as e:
        logger.error(f"Error in signals fragment: {e}")
        st.error(f"Error loading signals: {e}")
        return
    
    active_signals = vm.get('active', [])
    completed_signals = vm.get('completed', [])
    status_by_key = vm.get('status_by_key', {})
    
    # Tabs for Active vs Completed + Diagnostics
    tab_active, tab_completed, tab_all, tab_diagnostics = st.tabs([
        f"🟢 Active ({len(active_signals)})",
        f"✅ Completed ({len(completed_signals)})",
        f"📋 All Signals",
        "🔍 Diagnostics"
    ])
    
    with tab_active:
        _render_signals_list(active_signals, status_by_key, "active")
    
    with tab_completed:
        _render_signals_list(completed_signals, status_by_key, "completed")
    
    with tab_all:
        all_signals = active_signals + completed_signals
        _render_signals_list(all_signals, status_by_key, "all")
    
    with tab_diagnostics:
        _render_diagnostics_panel()


def _render_signals_list(signals: List[Dict], status_by_key: Dict, list_type: str):
    """Render a paginated list of signals."""
    if not signals:
        st.info(f"No {list_type} signals found.")
        return
    
    # Pagination
    total_signals = len(signals)
    total_pages = (total_signals + PAGE_SIZE - 1) // PAGE_SIZE
    
    page_key = f"signals_page_{list_type}"
    if page_key not in st.session_state:
        st.session_state[page_key] = 0
    
    current_page = st.session_state[page_key]
    start_idx = current_page * PAGE_SIZE
    end_idx = min(start_idx + PAGE_SIZE, total_signals)
    
    page_signals = signals[start_idx:end_idx]
    
    # Render signals
    for signal in page_signals:
        _render_signal_card(signal, status_by_key)
    
    # Pagination controls
    if total_pages > 1:
        st.divider()
        col1, col2, col3 = st.columns([1, 2, 1])
        
        with col1:
            if st.button("← Previous", key=f"prev_{list_type}", disabled=current_page == 0):
                st.session_state[page_key] = current_page - 1
                st.rerun()
        
        with col2:
            st.markdown(f"<center>Page {current_page + 1} of {total_pages}</center>", unsafe_allow_html=True)
        
        with col3:
            if st.button("Next →", key=f"next_{list_type}", disabled=current_page >= total_pages - 1):
                st.session_state[page_key] = current_page + 1
                st.rerun()


def _render_signal_card(signal: Dict, status_by_key: Dict):
    """Render a single signal as an expandable card."""
    symbol = signal.get('symbol', 'Unknown')
    action = signal.get('action', 'Unknown')
    entry_price = signal.get('entry_price', 0)
    stop_loss = signal.get('stop_loss', 0)
    take_profit = signal.get('take_profit', 0)
    timestamp = signal.get('timestamp', '')
    confluence_score = signal.get('confluence_score', 0)
    logic_type = signal.get('logic_type', 'legacy_confluence')
    confirmed = signal.get('confirmed', False)
    
    # Get status
    key = (symbol, action, entry_price, logic_type)
    status_obj = status_by_key.get(key)
    
    if status_obj:
        current_price = status_obj.current_price
        pnl_pct = status_obj.pnl_pct
        status = status_obj.status
    else:
        current_price = entry_price
        pnl_pct = 0.0
        status = "unknown"
    
    # Determine color and icon
    if action == "BUY":
        action_emoji = "🟢"
        action_color = "green"
    else:
        action_emoji = "🔴"
        action_color = "red"
    
    if pnl_pct > 0:
        pnl_color = "green"
        pnl_emoji = "📈"
    elif pnl_pct < 0:
        pnl_color = "red"
        pnl_emoji = "📉"
    else:
        pnl_color = "gray"
        pnl_emoji = "➖"
    
    # Confirmed badge
    confirmed_badge = " ✅ **Confirmed**" if confirmed else ""
    
    # Status badge
    if status == "active":
        status_badge = "🟢 Active"
    elif status == "completed":
        if status_obj and status_obj.reached_tp:
            status_badge = "✅ TP Hit"
        elif status_obj and status_obj.reached_sl:
            status_badge = "❌ SL Hit"
        else:
            status_badge = "✅ Completed"
    else:
        status_badge = "❓ Unknown"
    
    # Create expander title
    title = f"{action_emoji} **{symbol}** {action} @ {entry_price:.5f} | {pnl_emoji} {pnl_pct:+.2f}% | {status_badge}{confirmed_badge}"
    
    with st.expander(title, expanded=False):
        col1, col2, col3 = st.columns(3)
        
        with col1:
            st.markdown("**Entry Details**")
            st.text(f"Entry: {entry_price:.5f}")
            st.text(f"Current: {current_price:.5f}")
            st.text(f"P&L: {pnl_pct:+.2f}%")
        
        with col2:
            st.markdown("**Risk Management**")
            st.text(f"Stop Loss: {stop_loss:.5f}")
            st.text(f"Take Profit: {take_profit:.5f}")
            if entry_price > 0 and stop_loss > 0:
                sl_dist = abs(entry_price - stop_loss) / entry_price * 100
                st.text(f"SL Distance: {sl_dist:.2f}%")
        
        with col3:
            st.markdown("**Signal Info**")
            st.text(f"Score: {confluence_score}/100")
            st.text(f"Logic: {logic_type}")
            st.text(f"Time: {timestamp[:19] if len(timestamp) > 19 else timestamp}")
        
        # Confluences
        confluences = signal.get('confluences', [])
        if confluences:
            # Ensure all items are strings (prevents React error #185)
            confluences_str = [str(c) for c in confluences if c]
            if confluences_str:
                st.markdown("**Confluences:** " + ", ".join(confluences_str))
        
        # Reasoning
        reasoning = signal.get('reasoning', '')
        if reasoning:
            # Ensure reasoning is a string (prevents React error #185)
            st.markdown(f"**Reasoning:** {str(reasoning)}")


def _render_diagnostics_panel():
    """Render the diagnostics panel for analyzing why signals aren't generating."""
    st.markdown("### 🔍 Signal Diagnostics")
    st.caption("Analyze why symbols are or aren't generating signals for each strategy")
    
    # Strategy selector
    col1, col2, col3 = st.columns([2, 1, 1])
    
    # Get available strategies from registry
    try:
        from services.backtest.strategy_registry import STRATEGY_REGISTRY
        # Create friendly names mapping
        strategy_names = {
            'IVRStrategy': 'IVR',
            'IVRScalpStrategy': 'IVR Scalping',
            'SMCLiquidityRaidsStrategy': 'SMC Liquidity Raids',
            'BTCLiquidationRaidStrategy': 'BTC Liquidation Raid',
        }
        available_strategies = list(STRATEGY_REGISTRY.keys())
        display_names = [strategy_names.get(s, s) for s in available_strategies]
    except Exception:
        available_strategies = ['IVRStrategy']
        display_names = ['IVR']
    
    with col1:
        display_name = st.selectbox(
            "Strategy",
            options=display_names,
            index=0,
            key="diagnostics_strategy",
            help="Select strategy to diagnose"
        )
        # Map back to class name
        strategy_idx = display_names.index(display_name)
        strategy = available_strategies[strategy_idx]
    
    with col2:
        if st.button("🔄 Refresh", key="diagnostics_refresh", use_container_width=True):
            # Clear cache and force refresh
            if 'signal_diagnostics_service' in st.session_state:
                st.session_state.signal_diagnostics_service.clear_cache()
            st.rerun()
    
    with col3:
        # Show last update time
        st.caption(f"Cache: 30s")
    
    # Initialize diagnostics service if needed
    if 'signal_diagnostics_service' not in st.session_state:
        try:
            from services.signal_diagnostics_service import SignalDiagnosticsService
            st.session_state.signal_diagnostics_service = SignalDiagnosticsService(
                smart_money_service=st.session_state.smart_money_service,
                data_storage=st.session_state.data_storage
            )
        except Exception as e:
            st.error(f"Error initializing diagnostics service: {e}")
            return
    
    diag_service = st.session_state.signal_diagnostics_service
    
    # Get diagnostics
    try:
        results = diag_service.diagnose_watchlist(strategy_name=strategy)
    except Exception as e:
        logger.error(f"Error running diagnostics: {e}")
        st.error(f"Error running diagnostics: {e}")
        return
    
    if not results:
        st.info("No symbols in watchlist. Add symbols to the watchlist first.")
        return
    
    # Summary metrics
    signal_count = sum(1 for r in results if r.status == "SIGNAL")
    filtered_count = sum(1 for r in results if r.status == "FILTERED")
    error_count = sum(1 for r in results if r.status == "ERROR")
    no_data_count = sum(1 for r in results if r.status == "NO_DATA")
    
    col1, col2, col3, col4 = st.columns(4)
    with col1:
        st.metric("🟢 Signal", signal_count)
    with col2:
        st.metric("🔴 Filtered", filtered_count)
    with col3:
        st.metric("⚪ No Data", no_data_count)
    with col4:
        st.metric("❌ Error", error_count)
    
    st.divider()
    
    # Filter stage breakdown
    if filtered_count > 0:
        st.markdown("#### Filter Stage Breakdown")
        filter_stages = {}
        for r in results:
            if r.status == "FILTERED" and r.filter_stage:
                filter_stages[r.filter_stage] = filter_stages.get(r.filter_stage, 0) + 1
        
        if filter_stages:
            # Sort by count descending
            sorted_stages = sorted(filter_stages.items(), key=lambda x: x[1], reverse=True)
            for stage, count in sorted_stages:
                pct = (count / filtered_count) * 100
                st.progress(pct / 100, text=f"**{stage}**: {count} ({pct:.0f}%)")
    
    st.divider()
    
    # Detailed results
    st.markdown("#### Symbol Details")
    
    for result in results:
        # Status icon
        if result.status == "SIGNAL":
            icon = "🟢"
            color = "green"
        elif result.status == "FILTERED":
            icon = "🔴"
            color = "red"
        elif result.status == "NO_DATA":
            icon = "⚪"
            color = "gray"
        else:  # ERROR
            icon = "❌"
            color = "orange"
        
        # Expander title
        filter_info = f" | {result.filter_stage}" if result.filter_stage else ""
        title = f"{icon} **{result.symbol}**{filter_info}"
        
        with st.expander(title, expanded=(result.status == "SIGNAL")):
            # Reason
            if result.filter_reason:
                st.markdown(f"**Reason:** {result.filter_reason}")
            if result.error_message:
                st.error(f"Error: {result.error_message}")
            
            # Context values in columns
            if result.context_values:
                cols = st.columns(3)
                items = list(result.context_values.items())
                for i, (key, value) in enumerate(items):
                    col_idx = i % 3
                    with cols[col_idx]:
                        # Format value nicely
                        if isinstance(value, float):
                            st.text(f"{key}: {value:.5f}")
                        elif isinstance(value, bool):
                            st.text(f"{key}: {'✓' if value else '✗'}")
                        else:
                            st.text(f"{key}: {value}")
