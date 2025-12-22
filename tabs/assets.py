"""Assets tab - Asset Analysis with watchlist, price alerts, and charts"""
import streamlit as st
import pandas as pd
import plotly.graph_objects as go
from datetime import datetime
import logging

from utils.constants import TIMEFRAME_MAP

logger = logging.getLogger(__name__)


def render_assets_tab():
    """Render Asset Analysis tab"""
    st.header("📊 Asset Analysis")

    # Watchlist Management
    with st.expander("📋 Watchlist Management", expanded=True):
        col_wl1, col_wl2 = st.columns([3, 1])
        
        with col_wl1:
            # Get available symbols for autocomplete
            available_symbols = []
            if st.session_state.mt5_service.connected:
                try:
                    available_symbols = st.session_state.asset_service.get_available_symbols()
                    available_symbols = available_symbols[:100]
                except Exception as e:
                    logger.error(f"Error getting available symbols: {e}")
            
            watchlist = st.session_state.data_storage.load_watchlist()

            # Validate existing watchlist against broker symbols (if connected)
            if st.session_state.mt5_service.connected and watchlist:
                try:
                    available_symbols_full = st.session_state.asset_service.get_available_symbols()
                    from utils.watchlist import validate_watchlist
                    valid_wl, invalid_wl = validate_watchlist(watchlist, available_symbols_full)
                    if invalid_wl:
                        st.warning(
                            "Some symbols in your watchlist are not supported by your broker and were removed: "
                            + ", ".join(invalid_wl)
                        )
                        st.session_state.data_storage.save_watchlist(valid_wl)
                        watchlist = valid_wl
                except Exception as e:
                    logger.debug(f"Watchlist validation skipped: {e}")
            
            new_symbol = st.text_input(
                "Add Symbol to Watchlist",
                placeholder="e.g., EURUSD, BTCUSD",
                key="new_watchlist_symbol",
                help="Enter symbol name and press Enter or click Add"
            ).upper().strip()
            
            if available_symbols and new_symbol:
                suggestions = [s for s in available_symbols if new_symbol in s.upper()][:10]
                if suggestions:
                    st.caption(f"Suggestions: {', '.join(suggestions[:5])}")
        
        with col_wl2:
            st.write("")
            st.write("")
            if st.button("➕ Add", key="add_watchlist_symbol", type="primary"):
                if not new_symbol:
                    st.warning("Please enter a symbol")
                    return

                # Strict broker validation
                if not st.session_state.mt5_service.connected:
                    st.error("❌ MT5 not connected. Connect first to validate symbols.")
                    return

                available_symbols_full = st.session_state.asset_service.get_available_symbols()
                from utils.symbols import validate_symbol
                validation = validate_symbol(new_symbol, available_symbols_full)
                if not validation.ok:
                    st.error(f"❌ {validation.reason}")
                    return

                if validation.normalized not in [s.upper() for s in watchlist]:
                    st.session_state.data_storage.add_to_watchlist(validation.normalized)
                    st.success(f"✅ Added {validation.normalized} to watchlist!")
                    st.rerun()
                else:
                    st.warning(f"{validation.normalized} is already in watchlist")
        
        if watchlist:
            st.write("**Current Watchlist:**")
            cols_per_row = 5
            for i in range(0, len(watchlist), cols_per_row):
                cols = st.columns(cols_per_row)
                for j, symbol in enumerate(watchlist[i:i+cols_per_row]):
                    with cols[j]:
                        if st.button(f"❌ {symbol}", key=f"remove_{symbol}", use_container_width=True):
                            st.session_state.data_storage.remove_from_watchlist(symbol)
                            st.success(f"Removed {symbol} from watchlist!")
                            st.rerun()
        else:
            st.info("No symbols in watchlist. Add symbols above to start monitoring.")
    
    # Layout: 2 columns
    col_left, col_right = st.columns([2, 3])
    
    with col_left:
        # Price Alerts Section
        st.subheader("🔔 Price Alerts")
        watchlist = st.session_state.data_storage.load_watchlist()
        
        if watchlist:
            alert_symbol = st.selectbox(
                "Symbol",
                watchlist,
                key="new_alert_symbol"
            )
            
            current_price_data = st.session_state.asset_service.get_current_price(alert_symbol)
            current_price_ref = 0.0
            if current_price_data:
                current_price_ref = current_price_data.get('last', current_price_data.get('bid', 0))
                if current_price_ref > 0:
                    st.caption(f"Current price: {current_price_ref:.5f}")
            
            default_price = current_price_ref if current_price_ref > 0 else 0.0
            alert_price = st.number_input(
                "Price Threshold",
                value=default_price,
                step=0.00001,
                format="%.5f",
                key="new_alert_price"
            )
            
            alert_condition = st.selectbox(
                "Condition",
                ["cross", "above", "below", "equals"],
                index=0,  # Default to "cross"
                key="new_alert_condition"
            )
            
            if st.button("➕ Add Alert", key="add_price_alert", type="primary"):
                try:
                    alert_id = st.session_state.price_alert_service.add_price_alert(
                        alert_symbol,
                        alert_price,
                        alert_condition
                    )
                    st.success(f"Alert added: {alert_symbol} {alert_condition} {alert_price:.5f}")
                    st.rerun()
                except Exception as e:
                    st.error(f"Error adding alert: {e}")
            
            st.divider()
            
            # Active alerts list
            all_alerts = st.session_state.price_alert_service.get_price_alerts()
            watchlist_alerts = [a for a in all_alerts if a.get('symbol') in watchlist]
            
            if watchlist_alerts:
                st.write("**Active Alerts:**")
                for alert in watchlist_alerts:
                    symbol = alert.get('symbol', 'Unknown')
                    price = alert.get('price', 0)
                    condition = alert.get('condition', 'unknown')
                    enabled = alert.get('enabled', False)
                    triggered = alert.get('triggered', False)
                    
                    from utils.emojis import SUCCESS, ALERT
                    status_icon = SUCCESS if enabled else "⏸️"
                    triggered_icon = ALERT if triggered else ""
                    
                    col_alert1, col_alert2 = st.columns([3, 1])
                    with col_alert1:
                        st.text(f"{status_icon} {triggered_icon} {symbol} {condition} {price:.5f}")
                    with col_alert2:
                        from utils.emojis import DELETE
                        if st.button(DELETE, key=f"remove_alert_{alert.get('id')}", help="Remove alert"):
                            st.session_state.price_alert_service.remove_price_alert(alert.get('id'))
                            st.success("Alert removed!")
                            st.rerun()
                        
                        if triggered:
                            from utils.emojis import REFRESH
                            if st.button(REFRESH, key=f"reset_alert_{alert.get('id')}", help="Reset alert"):
                                st.session_state.price_alert_service.reset_alert(alert.get('id'))
                                st.success("Alert reset!")
                                st.rerun()
    
    with col_right:
        pass  # Placeholder - Real-time prices section removed (now in Overview tab)
