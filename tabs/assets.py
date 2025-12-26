"""Assets tab - Asset Analysis with watchlist, price alerts, and real-time prices

Architecture:
- Uses AssetsTabService for data access
- Uses @st.fragment for auto-updating price table
- Clean separation between UI and business logic
"""
import streamlit as st
import pandas as pd
from datetime import datetime
import logging

logger = logging.getLogger(__name__)


def render_assets_tab():
    """Render Asset Analysis tab"""
    st.header("📊 Asset Analysis")
    
    service = st.session_state.assets_tab_service
    
    # Watchlist Management
    _render_watchlist_management(service)
    
    # Price Alerts
    _render_price_alerts_section(service)


def _render_watchlist_management(service):
    """Render watchlist management section with searchable symbol browser"""
    with st.expander("📋 Watchlist Management", expanded=True):
        available = service.get_available_symbols_for_autocomplete()
        watchlist, _ = service.get_watchlist_validated()
        
        # Filter out already added symbols
        available_to_add = [s for s in available if s.upper() not in [w.upper() for w in watchlist]]
        
        col1, col2 = st.columns([3, 1])
        
        with col1:
            if available_to_add:
                # Searchable dropdown with ALL broker symbols
                new_symbol = st.selectbox(
                    "Add Symbol to Watchlist",
                    options=[""] + available_to_add,  # Empty first option
                    format_func=lambda x: "Type to search..." if x == "" else x,
                    key="asset_new_symbol_select"
                )
            else:
                st.info("All available symbols are already in your watchlist!")
                new_symbol = ""
        
        with col2:
            st.write("")
            st.write("")
            if st.button("➕ Add", type="primary", key="asset_add_symbol", disabled=not new_symbol):
                result = service.add_to_watchlist_strict(new_symbol)
                if result.ok:
                    st.success(result.message)
                    st.rerun()
                else:
                    st.warning(result.message)
        
        # Current watchlist - use container to isolate dynamic widgets
        watchlist, _ = service.get_watchlist_validated()
        if watchlist:
            st.write("**Current Watchlist:**")
            
            # Store removal action in session state to avoid rerun issues
            if 'symbol_to_remove' not in st.session_state:
                st.session_state.symbol_to_remove = None
            
            cols_per_row = 5
            for i in range(0, len(watchlist), cols_per_row):
                cols = st.columns(cols_per_row)
                for j, symbol in enumerate(watchlist[i:i + cols_per_row]):
                    with cols[j]:
                        # Use index-based key instead of symbol to prevent widget count issues
                        widget_idx = i + j
                        if st.button(f"❌ {symbol}", key=f"asset_rm_{widget_idx}", use_container_width=True):
                            st.session_state.symbol_to_remove = symbol
            
            # Process removal after widget rendering
            if st.session_state.symbol_to_remove:
                service.remove_from_watchlist(st.session_state.symbol_to_remove)
                st.success(f"Removed {st.session_state.symbol_to_remove}!")
                st.session_state.symbol_to_remove = None
                st.rerun()
        else:
            st.info("No symbols in watchlist. Add symbols above to start monitoring.")


def _render_price_alerts_section(service):
    """Render price alerts form and list"""
    st.subheader("🔔 Price Alerts")
    
    watchlist, _ = service.get_watchlist_validated()
    if not watchlist:
        st.info("Add symbols to watchlist first")
        return
    
    # Alert creation form
    alert_symbol = st.selectbox("Symbol", watchlist, key="asset_alert_symbol")
    
    current_price = service.get_current_price_ref(alert_symbol)
    if current_price > 0:
        st.caption(f"Current price: {current_price:.5f}")
    
    alert_price = st.number_input(
        "Price Threshold",
        value=current_price,
        step=0.00001,
        format="%.5f",
        key="asset_alert_price"
    )
    
    alert_condition = st.selectbox(
        "Condition",
        ["cross", "above", "below", "equals"],
        key="asset_alert_condition"
    )
    
    if st.button("➕ Add Alert", type="primary", key="asset_add_alert"):
        try:
            service.add_price_alert(alert_symbol, alert_price, alert_condition)
            st.success(f"Alert added: {alert_symbol} {alert_condition} {alert_price:.5f}")
            st.rerun()
        except Exception as e:
            st.error(f"Error: {e}")
    
    st.divider()
    
    # Active alerts list
    alerts = service.get_watchlist_price_alerts(watchlist)
    if alerts:
        st.write("**Active Alerts:**")
        for alert in alerts:
            _render_alert_row(service, alert)


def _render_alert_row(service, alert):
    """Render a single alert row"""
    alert_id = alert.get('id')
    symbol = alert.get('symbol', 'Unknown')
    price = alert.get('price', 0)
    condition = alert.get('condition', 'unknown')
    enabled = alert.get('enabled', False)
    triggered = alert.get('triggered', False)
    
    status = "✅" if enabled else "⏸️"
    trigger_icon = "🔔 " if triggered else ""
    
    col1, col2 = st.columns([3, 1])
    with col1:
        st.text(f"{status} {trigger_icon}{symbol} {condition} {price:.5f}")
    with col2:
        if st.button("🗑️", key=f"asset_alert_rm_{alert_id}"):
            service.remove_price_alert(alert_id)
            st.success("Alert removed!")
            st.rerun()
        if triggered and st.button("🔄", key=f"asset_alert_reset_{alert_id}"):
            service.reset_price_alert(alert_id)
            st.success("Alert reset!")
            st.rerun()
