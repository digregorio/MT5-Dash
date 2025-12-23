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
                if new_symbol:
                    if new_symbol not in watchlist:
                        st.session_state.data_storage.add_to_watchlist(new_symbol)
                        st.success(f"Added {new_symbol} to watchlist!")
                        st.rerun()
                    else:
                        st.warning(f"{new_symbol} is already in watchlist")
                else:
                    st.warning("Please enter a symbol")
        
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
                    
                    status_icon = "✅" if enabled else "⏸️"
                    triggered_icon = "🔔" if triggered else ""
                    
                    col_alert1, col_alert2 = st.columns([3, 1])
                    with col_alert1:
                        st.text(f"{status_icon} {triggered_icon} {symbol} {condition} {price:.5f}")
                    with col_alert2:
                        if st.button("🗑️", key=f"remove_alert_{alert.get('id')}", help="Remove alert"):
                            st.session_state.price_alert_service.remove_price_alert(alert.get('id'))
                            st.success("Alert removed!")
                            st.rerun()
                        
                        if triggered:
                            if st.button("🔄", key=f"reset_alert_{alert.get('id')}", help="Reset alert"):
                                st.session_state.price_alert_service.reset_alert(alert.get('id'))
                                st.success("Alert reset!")
                                st.rerun()
    
    with col_right:
        # Real-time Price Display
        watchlist = st.session_state.data_storage.load_watchlist()
        if watchlist:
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
                        
                        if prev_price > 0:
                            change_pct = ((current_price - prev_price) / prev_price) * 100
                        else:
                            change_pct = 0
                        
                        st.session_state[prev_price_key] = current_price
                        
                        price_data_list.append({
                            'Symbol': symbol,
                            'Bid': price_data.get('bid', 0),
                            'Ask': price_data.get('ask', 0),
                            'Last': current_price,
                            'Spread': spread,
                            'Spread (pips)': f"{spread_pips:.1f}",
                            'Change %': change_pct,
                            'Source': price_data.get('source', 'Unknown'),
                            'Time': price_data.get('time', datetime.now()).strftime('%H:%M:%S') if isinstance(price_data.get('time'), datetime) else 'N/A'
                        })
                        
                        if price_data.get('last'):
                            st.session_state.price_alert_service.check_price_alerts(
                                symbol, price_data['last']
                            )
                except Exception as e:
                    logger.error(f"Error getting price for {symbol}: {e}")
            
            if price_data_list:
                price_df = pd.DataFrame(price_data_list)
                display_df = price_df.copy()
                display_df['Bid'] = display_df['Bid'].apply(lambda x: f"{x:.5f}" if isinstance(x, (int, float)) else x)
                display_df['Ask'] = display_df['Ask'].apply(lambda x: f"{x:.5f}" if isinstance(x, (int, float)) else x)
                display_df['Last'] = display_df['Last'].apply(lambda x: f"{x:.5f}" if isinstance(x, (int, float)) else x)
                display_df['Spread'] = display_df['Spread'].apply(lambda x: f"{x:.5f}" if isinstance(x, (int, float)) else x)
                display_df['Change %'] = display_df['Change %'].apply(lambda x: f"{x:+.2f}%" if isinstance(x, (int, float)) else x)
                
                def color_change(val):
                    if isinstance(val, str) and '%' in val:
                        try:
                            num = float(val.replace('%', '').replace('+', ''))
                            if num > 0:
                                return 'color: green'
                            elif num < 0:
                                return 'color: red'
                        except:
                            pass
                    return ''
                
                styled_df = display_df.style.map(color_change, subset=['Change %'])
                st.dataframe(styled_df, use_container_width=True, hide_index=True)
            else:
                st.info("No price data available.")
        else:
            st.info("Add symbols to watchlist to view prices")
