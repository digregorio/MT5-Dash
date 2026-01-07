"""Positions tab - Open positions management

Architecture:
- Uses PositionsService for data access (no direct session_state)
- Uses @st.fragment for auto-refreshing positions table
- No blocking time.sleep() calls
"""
import streamlit as st
import logging

from utils.formatters import format_currency, format_profit
from services.positions_service import PositionsFilters
from services.state_store import get_state_store

logger = logging.getLogger(__name__)


def render_positions_tab():
    """Render Positions tab with filters and bulk actions"""
    st.header("📈 Positions")
    
    # Get available symbols from StateStore cache (non-blocking)
    state_store = get_state_store()
    positions_data = state_store.get_positions_data()
    available_symbols = positions_data.available_symbols
    
    # Filters row
    col1, col2, col3 = st.columns(3)
    
    with col1:
        if available_symbols:
            current_idx = 0
            if st.session_state.selected_symbols and len(st.session_state.selected_symbols) == 1:
                try:
                    current_idx = available_symbols.index(st.session_state.selected_symbols[0]) + 1
                except ValueError:
                    current_idx = 0
            
            selected_filter = st.selectbox(
                "Filter by Symbol",
                options=["All"] + available_symbols,
                index=current_idx,
                key="pos_symbol_filter"
            )
            symbol_filter = None if selected_filter == "All" else selected_filter
            if symbol_filter:
                st.session_state.selected_symbols = [symbol_filter]
        else:
            st.selectbox("Filter by Symbol", ["No positions"], disabled=True, key="pos_symbol_filter_empty")
            symbol_filter = None
    
    with col2:
        type_options = ["All", "Buy", "Sell"]
        current_type_idx = type_options.index(st.session_state.position_type_filter) if st.session_state.position_type_filter in type_options else 0
        selected_type = st.selectbox("Filter by Type", type_options, index=current_type_idx, key="pos_type_filter")
        type_filter = None if selected_type == "All" else selected_type
        st.session_state.position_type_filter = selected_type
    
    with col3:
        profit_options = ["All", "Profitable", "Losing"]
        current_profit_idx = profit_options.index(st.session_state.profit_filter) if st.session_state.profit_filter in profit_options else 0
        selected_profit = st.selectbox("Filter by Profit", profit_options, index=current_profit_idx, key="pos_profit_filter")
        profitable_only = True if selected_profit == "Profitable" else (False if selected_profit == "Losing" else None)
        st.session_state.profit_filter = selected_profit
    
    # Build filters
    filters = PositionsFilters(
        symbol=symbol_filter,
        position_type=type_filter,
        profitable_only=profitable_only
    )
    
    # Render positions fragment (auto-updates)
    _render_positions_fragment(filters)


@st.fragment(run_every=5)
def _render_positions_fragment(filters: PositionsFilters):
    """Fragment for positions table - auto-refreshes every 5 seconds
    
    IMPORTANT: Reads from StateStore cache (non-blocking) instead of MT5 directly.
    The NotificationService updates the cache every ~1 second in a background thread.
    """
    # Read from StateStore cache (non-blocking - fixes fragment blocking issue)
    state_store = get_state_store()
    positions_data = state_store.get_positions_data()
    positions_df = positions_data.positions_df.copy()
    
    # Apply filters locally (CPU operation, not I/O blocking)
    if not positions_df.empty:
        if filters.symbol:
            positions_df = positions_df[positions_df['symbol'] == filters.symbol]
        
        if filters.position_type:
            positions_df = positions_df[positions_df['type'] == filters.position_type]
        
        if filters.profitable_only is not None:
            if filters.profitable_only:
                positions_df = positions_df[positions_df['profit'] > 0]
            else:
                positions_df = positions_df[positions_df['profit'] <= 0]
    
    if positions_df.empty:
        st.info("No open positions")
        return
    
    # Get currency from StateStore
    currency = state_store.get_account_data().currency or 'USD'
    
    # Build display dataframe
    display_df = _format_positions_df(positions_df, currency)
    
    # Position selection
    st.write("**Select positions to close:**")
    selected_tickets = []
    
    for _, row in positions_df.iterrows():
        ticket = int(row['ticket'])
        profit_formatted = format_profit(row['profit'], currency)
        
        selected = st.checkbox(
            f"Ticket {ticket} | {row['symbol']} | {row['type']} | Profit: {profit_formatted}",
            value=ticket in st.session_state.selected_positions,
            key=f"pos_cb_{ticket}"
        )
        if selected:
            selected_tickets.append(ticket)
    
    st.session_state.selected_positions = selected_tickets
    
    if selected_tickets:
        st.info(f"📌 {len(selected_tickets)} position(s) selected")
    
    # Positions table
    st.write("**All Positions:**")
    st.dataframe(display_df, use_container_width=True, height=400)
    
    # Bulk actions
    if selected_tickets:
        st.divider()
        st.subheader("Bulk Actions")
        col1, col2, _ = st.columns(3)
        
        with col1:
            if st.button("❌ Close Selected", type="primary", use_container_width=True, key="pos_close_selected"):
                _close_positions(selected_tickets)
        
        with col2:
            if st.button("🔄 Refresh", use_container_width=True, key="pos_refresh"):
                st.rerun()


def _format_positions_df(positions_df, currency: str):
    """Format positions DataFrame for display"""
    display_df = positions_df.copy()
    display_df['profit'] = positions_df['profit'].apply(lambda x: format_profit(x, currency))
    display_df['swap'] = positions_df['swap'].apply(lambda x: format_currency(x, currency))
    display_df['volume'] = positions_df['volume'].astype(str)
    display_df['price_open'] = positions_df['price_open'].apply(lambda x: f"{x:.5f}")
    display_df['price_current'] = positions_df['price_current'].apply(lambda x: f"{x:.5f}")
    return display_df


def _close_positions(tickets: list):
    """Close selected positions"""
    mt5_service = st.session_state.mt5_service
    results = [{'ticket': t, 'success': mt5_service.close_position(t)} for t in tickets]
    success_count = sum(1 for r in results if r['success'])
    
    if success_count == len(results):
        st.success(f"Successfully closed {success_count} position(s)!")
    else:
        st.warning(f"Closed {success_count} out of {len(results)} position(s)")
    
    # Clear selection and rerun (user action, so rerun is acceptable)
    st.session_state.selected_positions = []
    st.rerun()
