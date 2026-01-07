"""Signals tab - Display and manage Smart Money trading signals.

Architecture:
- Uses @st.fragment for auto-refreshing signal list without full page reruns
- SignalsService handles caching internally (1 second TTL)
- Optimized for flicker-free updates
"""
import streamlit as st
import logging
from datetime import datetime
from typing import Dict, List
from utils.converters import parse_timestamp, safe_float


logger = logging.getLogger(__name__)

# Page size for pagination
PAGE_SIZE = 20


def render_signals_tab():
    """Render the Signals tab with active and completed signals."""
    from config import ENABLE_SIGNALS
    if not ENABLE_SIGNALS:
        st.info("📡 Sistema de sinais desabilitado. Foque nas features de automação na aba Overview.")
        st.caption("Para reativar, defina `ENABLE_SIGNALS=true` no arquivo `.env`")
        return
    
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

    # --- Strategy Filtering ---
    # Get all unique strategies from StrategyFactory (registry) AND current signals
    from services.strategy_factory import StrategyFactory
    
    # Start with all registered strategies
    available_strategies = set(StrategyFactory.get_available_strategies().keys())
    
    # Also include any appearing in active/completed signals (legacy or dynamic)
    all_signals = active_signals + completed_signals
    for s in all_signals:
        strat = s.get('strategy_name', s.get('strategy', 'Unknown'))
        if strat:
            available_strategies.add(strat)
    
    sorted_strategies = sorted(list(available_strategies))
    
    # Checkbox Filters
    selected_strategies = []
    if sorted_strategies:
        with st.expander("🔍 Filter by Strategy", expanded=False):
            st.caption("Select strategies to display")
            
            # Select/Deselect All buttons
            col1, col2 = st.columns(2)
            if col1.button("Select All", key="strat_select_all"):
                for s in sorted_strategies:
                    st.session_state[f"strat_filter_{s}"] = True
                st.rerun()
            if col2.button("Deselect All", key="strat_deselect_all"):
                for s in sorted_strategies:
                    st.session_state[f"strat_filter_{s}"] = False
                st.rerun()
                
            st.divider()
            
            # Strategy checkboxes
            cols = st.columns(3)
            for i, strategy in enumerate(sorted_strategies):
                # Default to True if not in session state
                key = f"strat_filter_{strategy}"
                if key not in st.session_state:
                    st.session_state[key] = True
                
                if cols[i % 3].checkbox(strategy, key=key):
                    selected_strategies.append(strategy)
    else:
        # If no strategies found (no signals), default to empty or just ignore
        selected_strategies = []

    # If logic resulted in no selected strategies but there are available ones,
    # it means user deselected all.
    # However, if available_strategies is empty, selected_strategies is empty.
    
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
    # Clear signals button (outside fragment - only updates on user action)
    st.divider()
    col1, col2 = st.columns([4, 1])
    with col2:
        if st.button("🗑️ Clear All Signals", type="secondary", use_container_width=True):
            st.session_state.data_storage.clear_smart_money_signals()
            # Clear filter states too
            for key in list(st.session_state.keys()):
                if key.startswith("strat_filter_"):
                    del st.session_state[key]
            st.success("All signals cleared!")
            st.rerun()
    
    # Tabs outside the fragment - prevents diagnostics from auto-refreshing
    tab_active, tab_completed, tab_analytics, tab_diagnostics = st.tabs([
        "🟢 Active",
        "✅ Completed",
        "📊 Analytics",
        "🔍 Diagnostics"
    ])
    
    with tab_active:
        # Fragment ONLY for active signals - auto-refreshes
        _render_active_signals_fragment(selected_strategies if sorted_strategies else None)
    
    with tab_completed:
        # No auto-refresh needed for completed
        _render_completed_signals_static(selected_strategies if sorted_strategies else None)
    
    with tab_analytics:
        # Analytics for completed signals
        _render_analytics_tab()
    
    with tab_diagnostics:
        # Completely static - no fragment, no auto-refresh
        _render_diagnostics_panel()


@st.fragment(run_every=3)
def _render_active_signals_fragment(allowed_strategies: List[str] = None):
    """Fragment for auto-refreshing ONLY active signals."""
    signals_service = st.session_state.signals_service
    try:
        vm = signals_service.build_view_model(limit=100)
    except Exception as e:
        st.error(f"Error: {e}")
        return
    
    active_signals = vm.get('active', [])
    
    # Apply Strategy Filter
    if allowed_strategies is not None:
        active_signals = [
            s for s in active_signals 
            if s.get('strategy_name', s.get('strategy', 'Unknown')) in allowed_strategies
        ]
        
    status_by_key = vm.get('status_by_key', {})
    _render_signals_list(active_signals, status_by_key, "active")


def _render_completed_signals_static(allowed_strategies: List[str] = None):
    """Static render of completed signals (no auto-refresh)."""
    signals_service = st.session_state.signals_service
    try:
        vm = signals_service.build_view_model(limit=100)
    except Exception as e:
        st.error(f"Error: {e}")
        return
    
    completed_signals = vm.get('completed', [])
    
    # Apply Strategy Filter
    if allowed_strategies is not None:
        completed_signals = [
            s for s in completed_signals 
            if s.get('strategy_name', s.get('strategy', 'Unknown')) in allowed_strategies
        ]
        
    status_by_key = vm.get('status_by_key', {})
    _render_signals_list(completed_signals, status_by_key, "completed")


def _render_analytics_tab():
    """Render analytics for completed signals."""
    from services.signal_analytics_service import SignalAnalyticsService
    
    # Initialize analytics service
    signals_service = st.session_state.signals_service
    analytics_service = SignalAnalyticsService(signals_service)
    
    st.markdown("### 📊 Signal Performance Analytics")
    st.caption("Performance metrics for completed signals")
    
    # Get overall stats
    overall = analytics_service.get_overall_stats()
    
    if overall['total'] == 0:
        st.info("No completed signals yet. Analytics will appear once signals hit TP or SL.")
        return
    
    # Overall metrics row
    col1, col2, col3, col4 = st.columns(4)
    with col1:
        st.metric("Total Completed", overall['total'])
    with col2:
        st.metric("✅ TP Rate", f"{overall['tp_rate']:.1f}%", 
                  delta=f"{overall['tp_count']} wins")
    with col3:
        st.metric("❌ SL Rate", f"{overall['sl_rate']:.1f}%",
                  delta=f"{overall['sl_count']} losses", delta_color="inverse")
    with col4:
        avg_pnl = overall['avg_pnl']
        st.metric("Avg P&L", f"{avg_pnl:+.2f}%",
                  delta="profitable" if avg_pnl > 0 else "unprofitable" if avg_pnl < 0 else "neutral")
    
    st.divider()
    
    # Asset Type Performance
    st.markdown("#### 📈 Performance by Asset Type")
    asset_stats = analytics_service.get_stats_by_asset_type()
    
    if asset_stats:
        for stat in asset_stats:
            with st.container(border=True):
                cols = st.columns([2, 1, 1, 1, 1])
                cols[0].markdown(f"**{stat['asset_type']}**")
                cols[1].markdown(f"📊 {stat['total']}")
                cols[2].markdown(f"✅ {stat['tp_count']}")
                cols[3].markdown(f"❌ {stat['sl_count']}")
                
                win_rate = stat['win_rate']
                if win_rate >= 60:
                    cols[4].markdown(f"🟢 **{win_rate:.1f}%**")
                elif win_rate >= 40:
                    cols[4].markdown(f"🟡 **{win_rate:.1f}%**")
                else:
                    cols[4].markdown(f"🔴 **{win_rate:.1f}%**")
    
    st.divider()
    
    # Symbol Performance
    st.markdown("#### 🪙 Performance by Symbol")
    symbol_stats = analytics_service.get_stats_by_symbol()
    
    if symbol_stats:
        # Header row
        header_cols = st.columns([2, 1, 1, 1, 1, 1])
        header_cols[0].markdown("**Symbol**")
        header_cols[1].markdown("**Total**")
        header_cols[2].markdown("**TP**")
        header_cols[3].markdown("**SL**")
        header_cols[4].markdown("**Win Rate**")
        header_cols[5].markdown("**Avg P&L**")
        
        for stat in symbol_stats[:15]:  # Top 15 symbols
            cols = st.columns([2, 1, 1, 1, 1, 1])
            cols[0].markdown(f"`{stat['symbol']}`")
            cols[1].markdown(f"{stat['total']}")
            cols[2].markdown(f"✅ {stat['tp_count']}")
            cols[3].markdown(f"❌ {stat['sl_count']}")
            
            win_rate = stat['win_rate']
            if win_rate >= 60:
                cols[4].markdown(f"🟢 {win_rate:.1f}%")
            elif win_rate >= 40:
                cols[4].markdown(f"🟡 {win_rate:.1f}%")
            else:
                cols[4].markdown(f"🔴 {win_rate:.1f}%")
            
            avg_pnl = stat['avg_pnl']
            if avg_pnl > 0:
                cols[5].markdown(f"📈 +{avg_pnl:.2f}%")
            else:
                cols[5].markdown(f"📉 {avg_pnl:.2f}%")
    
    st.divider()
    
    # Strategy Performance
    st.markdown("#### 🤖 Performance by Strategy")
    strategy_stats = analytics_service.get_stats_by_strategy()
    
    if strategy_stats:
        for stat in strategy_stats:
            with st.container(border=True):
                cols = st.columns([3, 1, 1, 1, 1])
                cols[0].markdown(f"**{stat['strategy']}**")
                cols[1].markdown(f"📊 {stat['total']}")
                cols[2].markdown(f"✅ {stat['tp_count']}")
                cols[3].markdown(f"❌ {stat['sl_count']}")
                
                win_rate = stat['win_rate']
                if win_rate >= 60:
                    cols[4].markdown(f"🟢 **{win_rate:.1f}%**")
                elif win_rate >= 40:
                    cols[4].markdown(f"🟡 **{win_rate:.1f}%**")
                else:
                    cols[4].markdown(f"🔴 **{win_rate:.1f}%**")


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
        _render_signal_card(signal, status_by_key, context=list_type)
    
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


def _render_signal_card(signal: Dict, status_by_key: Dict, context: str = "default"):
    """Render a single signal as an expandable card."""
    symbol = signal.get('symbol', 'Unknown')
    action = signal.get('action', 'Unknown')
    entry_price = signal.get('entry_price') or 0
    stop_loss = signal.get('stop_loss') or 0
    take_profit = signal.get('take_profit') or 0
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
    
    # Create stable card with persistent expansion state
    # We use st.container + st.checkbox because st.expander auto-collapses 
    # when its title (label) changes due to price/PnL updates.
    
    # Generate stable key for this signal (namespaced by context)
    signal_id = signal.get('id') or f"{symbol}_{action}_{entry_price}_{timestamp}"
    expand_key = f"expand_{context}_{signal_id}"
    
    # Card Container
    with st.container(border=True):
        # Header Row: Dynamic Summary + Toggle
        h_col1, h_col2 = st.columns([0.85, 0.15])
        
        with h_col1:
            # Strategy Info
            strategy_name = signal.get('strategy_name', signal.get('strategy', 'Smart Money'))
            strat_emoji = "🤖"
            if "IVR" in strategy_name: strat_emoji = "⚡"
            elif "SMC" in strategy_name: strat_emoji = "🏦"
            elif "Liquid" in strategy_name: strat_emoji = "💧"
            elif "Breakout" in strategy_name: strat_emoji = "💥"
            elif "MeanRev" in strategy_name: strat_emoji = "📉"
            elif "Zero" in strategy_name: strat_emoji = "0️⃣"
            elif "Smart Money" in strategy_name: strat_emoji = "🧠"

            # Render the dynamic summary here (looks like the old expander title)
            # Format timestamp for header (HH:MM)
            ts_str = ""
            try:
                # Parse using utility (handles ISO strings)
                ts_dt = None
                if isinstance(timestamp, str):
                    ts_dt = datetime.fromisoformat(timestamp)
                elif isinstance(timestamp, datetime):
                    ts_dt = timestamp
                
                if ts_dt:
                    ts_str = f"&nbsp;|&nbsp; **🕒 {ts_dt.strftime('%H:%M')}**"
            except Exception:
                pass

            # Render the dynamic summary here (looks like the old expander title)
            st.markdown(
                f"**{action_emoji} {symbol}** {action} @ {entry_price:.5f} &nbsp;|&nbsp; "
                f"**{strat_emoji} {strategy_name}** &nbsp;|&nbsp; "
                f"**{pnl_emoji} {pnl_pct:+.2f}%** {ts_str} &nbsp;|&nbsp; "
                f"{status_badge}{confirmed_badge}"
            )
            
        with h_col2:
            # Checkbox acts as the persistent toggle
            show_details = st.checkbox("Details", key=expand_key)
            
        if show_details:
            st.divider()
            col1, col2, col3 = st.columns(3)
            
            with col1:
                st.markdown("**Entry Details**")
                st.text(f"Entry: {entry_price:.5f}")
                st.text(f"Current: {current_price:.5f}")
                st.text(f"P&L: {pnl_pct:+.2f}%")
        
            with col2:
                st.markdown("**Risk Management**")
                
                # Stop Loss Display
                if stop_loss > 0:
                    st.text(f"Stop Loss: {stop_loss:.5f}")
                else:
                    st.text("Stop Loss: None")
                    
                # Take Profit Display
                if take_profit > 0:
                    st.text(f"Take Profit: {take_profit:.5f}")
                else:
                    st.text("Take Profit: Trailing 🌊")
                    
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
    """Render the diagnostics panel using toggle buttons for strategy selection."""
    st.markdown("### 🔍 Signal Diagnostics")
    st.caption("Toggle strategies to analyze why symbols are or aren't generating signals")
    
    # Get all strategy metadata from central registry
    from services.strategy_factory import StrategyFactory
    available_strategies = StrategyFactory.get_available_strategies()
    icons = StrategyFactory.get_icons()
    short_names = StrategyFactory.get_short_names()
    
    # Build STRATEGIES list dynamically from central registry
    STRATEGIES = [
        (short_names.get(class_name, display_name), class_name, icons.get(class_name, '📈'))
        for class_name, display_name in available_strategies.items()
    ]
    
    # Initialize diagnostics service if needed
    if 'signal_diagnostics_service' not in st.session_state:
        try:
            from services.signal_diagnostics_service import SignalDiagnosticsService
            st.session_state.signal_diagnostics_service = SignalDiagnosticsService(
                smart_money_service=st.session_state.smart_money_service,
                data_storage=st.session_state.data_storage,
                asset_service=st.session_state.asset_service
            )
        except Exception as e:
            st.error(f"Error initializing diagnostics service: {e}")
            return
    
    diag_service = st.session_state.signal_diagnostics_service
    
    # Refresh button
    if st.button("🔄 Refresh All", key="diag_refresh_all"):
        diag_service.clear_cache()
        st.rerun()
    
    st.divider()
    
    # Render each strategy as a toggleable section
    for display_name, class_name, icon in STRATEGIES:
        _render_strategy_diagnostics(diag_service, display_name, class_name, icon)


def _render_strategy_diagnostics(diag_service, display_name: str, class_name: str, icon: str):
    """Render diagnostics for a single strategy as an expander."""
    
    # Use expander for each strategy - no state issues with expanders
    with st.expander(f"{icon} **{display_name}** Strategy", expanded=False):
        
        # Get diagnostics for this strategy
        try:
            results = diag_service.diagnose_watchlist(strategy_name=class_name)
        except Exception as e:
            st.error(f"Error: {e}")
            return
        
        # SPECIAL: For SMT Divergence, only show GOLD/XAU symbols
        if class_name == "SMTDivergenceStrategy":
            results = [r for r in results if 'GOLD' in r.symbol.upper() or 'XAU' in r.symbol.upper()]
            if not results:
                st.info("Add GOLD to watchlist to use SMT Divergence strategy.")
                return
        
        if not results:
            st.info("No symbols in watchlist.")
            return
        
        # Summary metrics in a row
        signal_count = sum(1 for r in results if r.status == "SIGNAL")
        filtered_count = sum(1 for r in results if r.status == "FILTERED")
        error_count = sum(1 for r in results if r.status == "ERROR")
        no_data_count = sum(1 for r in results if r.status == "NO_DATA")
        
        cols = st.columns(4)
        cols[0].metric("🟢 Signal", signal_count)
        cols[1].metric("🔴 Filtered", filtered_count)
        cols[2].metric("⚪ No Data", no_data_count)
        cols[3].metric("❌ Error", error_count)
        
        # Filter breakdown
        if filtered_count > 0:
            st.markdown("**Filter Breakdown:**")
            filter_stages = {}
            for r in results:
                if r.status == "FILTERED" and r.filter_stage:
                    filter_stages[r.filter_stage] = filter_stages.get(r.filter_stage, 0) + 1
            
            if filter_stages:
                sorted_stages = sorted(filter_stages.items(), key=lambda x: x[1], reverse=True)
                for stage, count in sorted_stages:
                    pct = (count / filtered_count) * 100
                    st.progress(pct / 100, text=f"{stage}: {count} ({pct:.0f}%)")
        
        # Symbol list
        st.markdown("**Symbol Details:**")
        for idx, result in enumerate(results):
            status_icon = {
                "SIGNAL": "🟢",
                "FILTERED": "🔴",
                "NO_DATA": "⚪",
                "ERROR": "❌"
            }.get(result.status, "⚪")
            
            # Special icon for market_closed filter
            if result.filter_stage == "market_closed":
                status_icon = "🕒"  # Clock emoji for market hours
            
            filter_info = f" [{result.filter_stage}]" if result.filter_stage else ""
            reason = result.filter_reason or result.error_message or ""
            
            # Check if this result has passed conditions to show
            has_details = hasattr(result, 'passed_conditions') and result.passed_conditions
            
            # Generate unique key for this symbol
            detail_key = f"detail_{class_name}_{result.symbol}_{idx}"
            
            # Main symbol row with clickable checkbox for details
            col1, col2 = st.columns([0.9, 0.1])
            with col1:
                st.markdown(f"{status_icon} **{result.symbol}**{filter_info}")
                if reason:
                    st.caption(f"→ {reason}")
            with col2:
                if has_details:
                    show_detail = st.checkbox("📋", key=detail_key, help="Show condition chain")
                else:
                    show_detail = False
            
            # Show passed conditions if toggled
            if show_detail and has_details:
                with st.container():
                    for condition in result.passed_conditions:
                        st.markdown(f"&nbsp;&nbsp;&nbsp;&nbsp;✅ {condition}")
                    # Final status
                    if result.status == "SIGNAL":
                        st.markdown(f"&nbsp;&nbsp;&nbsp;&nbsp;✅ **{reason}**")
                    elif result.status == "FILTERED":
                        st.markdown(f"&nbsp;&nbsp;&nbsp;&nbsp;❌ **{reason}**")

