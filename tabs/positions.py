"""Positions tab - Open positions management"""
import streamlit as st
from utils.components import positions_table_with_selection


def render_positions_tab(account_info):
    """Render Positions tab - Open positions management"""
    from utils.emojis import CHART, WARNING

    st.header(f"{CHART} Positions")

    if not st.session_state.mt5_service.connected:
        st.warning(f"{WARNING} MT5 not connected. Please connect to MetaTrader 5 first.")
        return

    refresh_interval = float(st.session_state.get('refresh_interval', 1.0))
    st.caption(f"Auto-refresh: every {refresh_interval:.1f}s")

    # Filters (kept outside fragment to avoid flicker/layout shifts)
    available_symbols = st.session_state.positions_service.get_available_symbols()

    col1, col2, col3 = st.columns(3)

    with col1:
        if available_symbols:
            selected_filter = st.selectbox(
                "Filter by Symbol",
                options=["All"] + available_symbols,
                key="positions_symbol_filter",
                index=0 if not st.session_state.selected_symbols or len(st.session_state.selected_symbols) != 1
                else available_symbols.index(st.session_state.selected_symbols[0]) + 1
            )
            symbol_filter = None if selected_filter == "All" else selected_filter
            if symbol_filter:
                st.session_state.selected_symbols = [symbol_filter]
        else:
            symbol_filter = None
            st.selectbox("Filter by Symbol", ["No positions"], disabled=True, key="positions_symbol_filter_disabled")

    with col2:
        type_filter_map = {"All": None, "Buy": "Buy", "Sell": "Sell"}
        selected_type = st.selectbox(
            "Filter by Type",
            ["All", "Buy", "Sell"],
            key="positions_type_filter",
            index=0 if st.session_state.position_type_filter == "All"
            else (1 if st.session_state.position_type_filter == "Buy" else 2)
        )
        type_filter = type_filter_map[selected_type]
        st.session_state.position_type_filter = selected_type

    with col3:
        profit_filter_map = {"All": None, "Profitable": True, "Losing": False}
        selected_profit = st.selectbox(
            "Filter by Profit",
            ["All", "Profitable", "Losing"],
            key="positions_profit_filter",
            index=0 if st.session_state.profit_filter == "All"
            else (1 if st.session_state.profit_filter == "Profitable" else 2)
        )
        profitable_only = profit_filter_map[selected_profit]
        st.session_state.profit_filter = selected_profit

    _render_positions_realtime(symbol_filter, type_filter, profitable_only, account_info)


@st.fragment(run_every=st.session_state.get('refresh_interval', 1.0))
def _render_positions_realtime(symbol_filter, type_filter, profitable_only, account_info):
    """Auto-updating positions section.

    Uses st.fragment to keep updates smooth and avoid re-rendering filters.
    """
    from utils.emojis import INFO, WARNING

    import time as _time
    from utils.realtime import render_realtime_status, safe_call

    from services.positions_service import PositionsFilters

    ok, positions_df, err = safe_call(
        lambda: st.session_state.positions_service.get_positions(
            PositionsFilters(
                symbol=symbol_filter,
                position_type=type_filter,
                profitable_only=profitable_only,
            )
        ),
        error_prefix="Positions temporarily unavailable",
    )

    status = render_realtime_status(
        key_prefix="positions",
        now_ts=_time.time(),
        ok=ok,
        error=err,
    )
    if not status.ok:
        return

    if positions_df.empty:
        st.info("No open positions")
        return

    positions_df, selected_tickets = positions_table_with_selection(positions_df, account_info)

    # Bulk actions
    if selected_tickets:
        st.divider()
        st.subheader("Bulk Actions")
        col_close1, _col_spacer = st.columns([1, 2])

        from utils.emojis import ERROR
        with col_close1:
            if st.button(f"{ERROR} Close Selected Positions", type="primary", use_container_width=True):
                results = []
                for ticket in selected_tickets:
                    success = st.session_state.mt5_service.close_position(ticket)
                    results.append({'ticket': ticket, 'success': success})

                success_count = sum(1 for r in results if r['success'])
                if success_count == len(results):
                    st.success(f"Successfully closed {success_count} position(s)!")
                else:
                    st.warning(f"Closed {success_count} out of {len(results)} position(s)")

                # Force refresh to reflect closes immediately
                st.rerun()