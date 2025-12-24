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
    
    # Two-column layout
    col_left, col_right = st.columns([2, 3])
    
    with col_left:
        _render_price_alerts_section(service)
    
    with col_right:
        _render_realtime_prices_fragment()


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
        
        # Current watchlist
        watchlist, _ = service.get_watchlist_validated()
        if watchlist:
            st.write("**Current Watchlist:**")
            cols_per_row = 5
            for i in range(0, len(watchlist), cols_per_row):
                cols = st.columns(cols_per_row)
                for j, symbol in enumerate(watchlist[i:i + cols_per_row]):
                    with cols[j]:
                        if st.button(f"❌ {symbol}", key=f"asset_rm_{symbol}", use_container_width=True):
                            service.remove_from_watchlist(symbol)
                            st.success(f"Removed {symbol}!")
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


@st.fragment(run_every=2)
def _render_realtime_prices_fragment():
    """Fragment for real-time prices - auto-refreshes every 2 seconds"""
    service = st.session_state.assets_tab_service
    watchlist, _ = service.get_watchlist_validated()
    
    if not watchlist:
        st.info("Add symbols to watchlist to view prices")
        return
    
    st.subheader("💹 Real-time Prices")
    
    price_data = _build_price_data(watchlist)
    
    if not price_data:
        st.info("No price data available.")
        return
    
    # Build and display dataframe
    df = pd.DataFrame(price_data)
    display_df = _format_price_df(df)
    
    # Apply styling
    styled_df = display_df.style.map(_color_change, subset=['Change %'])
    st.dataframe(styled_df, use_container_width=True, hide_index=True)


def _build_price_data(watchlist):
    """Build price data list for watchlist symbols"""
    asset_service = st.session_state.asset_service
    price_alert_service = st.session_state.price_alert_service
    
    price_data = []
    for symbol in watchlist:
        try:
            data = asset_service.get_current_price(symbol)
            if not data:
                continue
            
            bid = data.get('bid', 0)
            ask = data.get('ask', 0)
            last = data.get('last', bid)
            spread = ask - bid
            spread_pips = spread * 10000 if spread > 0 else 0
            
            # Track price change
            prev_key = f"prev_price_{symbol}"
            prev_price = st.session_state.get(prev_key, last)
            change_pct = ((last - prev_price) / prev_price * 100) if prev_price > 0 else 0
            st.session_state[prev_key] = last
            
            # Check price alerts
            if last > 0:
                price_alert_service.check_price_alerts(symbol, last)
            
            # Format time
            time_val = data.get('time')
            time_str = time_val.strftime('%H:%M:%S') if isinstance(time_val, datetime) else 'N/A'
            
            price_data.append({
                'Symbol': symbol,
                'Bid': bid,
                'Ask': ask,
                'Last': last,
                'Spread': spread,
                'Spread (pips)': f"{spread_pips:.1f}",
                'Change %': change_pct,
                'Time': time_str
            })
        except Exception as e:
            logger.error(f"Error getting price for {symbol}: {e}")
    
    return price_data


def _format_price_df(df):
    """Format price dataframe for display"""
    display_df = df.copy()
    for col in ['Bid', 'Ask', 'Last', 'Spread']:
        if col in display_df.columns:
            display_df[col] = display_df[col].apply(lambda x: f"{x:.5f}" if isinstance(x, (int, float)) else x)
    display_df['Change %'] = display_df['Change %'].apply(lambda x: f"{x:+.2f}%" if isinstance(x, (int, float)) else x)
    return display_df


def _color_change(val):
    """Color code for change percentage"""
    if not isinstance(val, str) or '%' not in val:
        return ''
    try:
        num = float(val.replace('%', '').replace('+', ''))
        return 'color: green' if num > 0 else ('color: red' if num < 0 else '')
    except ValueError:
        return ''
