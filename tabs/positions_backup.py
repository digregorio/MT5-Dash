"""Positions tab - Open positions management (backup)"""
import streamlit as st
import pandas as pd
import plotly.express as px
import time

from utils.formatters import format_currency, format_profit


def display_positions_table(positions_df, account_info):
    """Display positions table with filters and actions"""
    if positions_df.empty:
        st.info("No open positions")
        return None
    
    currency = account_info.get('currency', 'USD') if account_info else 'USD'
    
    # Format DataFrame for display (keep original profit for calculations)
    display_df = positions_df.copy()
    display_df_display = display_df.copy()
    display_df_display['profit'] = display_df['profit'].apply(lambda x: format_profit(x, currency))
    display_df_display['swap'] = display_df['swap'].apply(lambda x: format_currency(x, currency))

    display_df_display['volume'] = display_df['volume'].astype(str)
    display_df_display['price_open'] = display_df['price_open'].apply(lambda x: f"{x:.5f}")
    display_df_display['price_current'] = display_df['price_current'].apply(lambda x: f"{x:.5f}")
    
    # Add selection checkboxes
    st.write("**Select positions to close:**")
    
    # Create checkboxes for each position
    selected_tickets = []
    for idx, row in display_df.iterrows():
        ticket = int(row['ticket'])
        symbol = row['symbol']
        position_type = row['type']
        profit = row['profit']
        profit_formatted = format_profit(profit, currency)
        
        # Create checkbox with position info
        selected = st.checkbox(
            f"Ticket {ticket} | {symbol} | {position_type} | Profit: {profit_formatted}",
            value=ticket in st.session_state.selected_positions,
            key=f"pos_checkbox_{ticket}"
        )
        if selected:
            selected_tickets.append(ticket)
    
    # Update session state with selected positions
    st.session_state.selected_positions = selected_tickets
    
    # Show selection summary
    if selected_tickets:
        st.info(f"📌 {len(selected_tickets)} position(s) selected")
    
    # Display full table
    st.write("**All Positions:**")
    st.dataframe(
        display_df_display,
        use_container_width=True,
        height=400
    )
    
    return positions_df, selected_tickets


def render_positions_tab(account_info):
    """Render Positions tab - Open positions management (backup)"""
    st.header("📈 Positions")
    
    # Filters
    available_symbols = st.session_state.position_manager.get_available_symbols()
    
    col1, col2, col3 = st.columns(3)
    
    with col1:
        if available_symbols:
            selected_filter = st.selectbox(
                "Filter by Symbol",
                options=["All"] + available_symbols,
                index=0 if not st.session_state.selected_symbols or len(st.session_state.selected_symbols) != 1 
                else available_symbols.index(st.session_state.selected_symbols[0]) + 1
            )
            symbol_filter = None if selected_filter == "All" else selected_filter
            if symbol_filter:
                st.session_state.selected_symbols = [symbol_filter]
        else:
            st.selectbox("Filter by Symbol", ["No positions"], disabled=True)
            symbol_filter = None
    
    with col2:
        type_filter_map = {"All": None, "Buy": "Buy", "Sell": "Sell"}
        selected_type = st.selectbox(
            "Filter by Type",
            ["All", "Buy", "Sell"],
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
            index=0 if st.session_state.profit_filter == "All"
            else (1 if st.session_state.profit_filter == "Profitable" else 2)
        )
        profitable_only = profit_filter_map[selected_profit]
        st.session_state.profit_filter = selected_profit
    
    # Get filtered positions
    positions_df = st.session_state.position_manager.get_filtered_positions(
        symbol=symbol_filter,
        position_type=type_filter,
        profitable_only=profitable_only
    )
    
    # Display positions table
    if not positions_df.empty:
        positions_df, selected_tickets = display_positions_table(positions_df, account_info)
        
        # Bulk actions
        if selected_tickets:
            st.divider()
            st.subheader("Bulk Actions")
            col_close1, col_close2, col_close3 = st.columns(3)
            
            with col_close1:
                if st.button("❌ Close Selected Positions", type="primary", use_container_width=True):
                    results = []
                    for ticket in selected_tickets:
                        success = st.session_state.mt5_service.close_position(ticket)
                        results.append({'ticket': ticket, 'success': success})
                    
                    success_count = sum(1 for r in results if r['success'])
                    if success_count == len(results):
                        st.success(f"Successfully closed {success_count} position(s)!")
                    else:
                        st.warning(f"Closed {success_count} out of {len(results)} position(s)")
                    time.sleep(1)
                    st.rerun()
            
            with col_close2:
                if st.button("🔄 Refresh Positions", use_container_width=True):
                    st.rerun()
    else:
        st.info("No open positions")
    
