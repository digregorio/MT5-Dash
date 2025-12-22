"""Reusable UI components for the dashboard"""

from __future__ import annotations

import streamlit as st
from typing import Optional, Tuple

from utils.formatters import format_currency, format_profit


def metric_card(label: str, value: str, delta: Optional[str] = None, 
                color_class: Optional[str] = None):
    """Display a styled metric card
    
    Args:
        label: Label text
        value: Main value text
        delta: Optional delta text (for changes)
        color_class: Optional color class ('success', 'danger')
    """
    card_class = "metric-card"
    if color_class:
        card_class += f" {color_class}"
    
    html = f"""
    <div class="{card_class}">
        <h3>{label}</h3>
        <div class="value">{value}</div>
        {f'<div style="font-size: 0.875rem; color: #6b7280; margin-top: 0.25rem;">{delta}</div>' if delta else ''}
    </div>
    """
    st.markdown(html, unsafe_allow_html=True)


def section_container(title: Optional[str] = None):
    """Create a container with section styling
    
    Usage:
        with section_container("Section Title"):
            # content here
    """
    if title:
        st.markdown(f"### {title}")
    return st.container()


def styled_info_box(message: str, icon: str = "ℹ️", color: str = "info"):
    """Display a styled information box."""
    color_map = {
        'info': '#17a2b8',
        'warning': '#ff7f0e',
        'success': '#2ca02c',
        'danger': '#d62728'
    }
    border_color = color_map.get(color, '#17a2b8')

    html = f"""
    <div class="alert-item" style="border-left-color: {border_color};">
        <strong>{icon}</strong> {message}
    </div>
    """
    st.markdown(html, unsafe_allow_html=True)


def render_smart_money_signal(signal, smart_money_automation) -> None:
    """Render a Smart Money signal card.

    Kept as a reusable component because it's large and used by Smart Money UI.
    """
    from utils.emojis import BUY, SELL, ALERT, WARNING, SUCCESS, ERROR

    action_icon = BUY if getattr(signal, 'action', '') == 'BUY' else SELL

    st.success(
        f"{action_icon} **{signal.action} Signal Detected** - Confluence Score: {signal.confluence_score}/100"
    )

    col1, col2, col3, col4 = st.columns(4)
    with col1:
        entry_method = getattr(signal, 'entry_method', 'current_price')
        st.metric("Entry", f"{signal.entry_price:.5f}", help=f"Method: {entry_method}")
    with col2:
        sl_method = getattr(signal, 'stop_loss_method', 'default')
        st.metric("Stop Loss", f"{signal.stop_loss:.5f}", help=f"Method: {sl_method}")
    with col3:
        st.metric("Take Profit", f"{signal.take_profit:.5f}")
    with col4:
        volume = getattr(signal, 'volume', 0.1)
        st.metric("Volume", f"{volume:.2f}")

    col_method1, col_method2 = st.columns(2)
    with col_method1:
        entry_method = getattr(signal, 'entry_method', 'current_price')
        entry_method_display = {
            'order_block': 'Order Block',
            'fvg': 'Fair Value Gap',
            'current_price': 'Current Price',
        }.get(entry_method, entry_method)
        st.caption(f"**Entry Method:** {entry_method_display}")

    with col_method2:
        sl_method = getattr(signal, 'stop_loss_method', 'default')
        sl_method_display = {
            'structure': 'Structure',
            'order_block': 'Order Block',
            'fvg': 'Fair Value Gap',
            'combined': 'Combined (Multiple)',
            'default': 'Default',
        }.get(sl_method, sl_method)
        st.caption(f"**Stop Loss Method:** {sl_method_display}")

    # Alert status
    if getattr(signal, 'alerted', False):
        st.info(f"{ALERT} Signal alert has been sent")
    else:
        st.warning(f"{WARNING} Signal alert not sent yet")
        if st.button(f"{ALERT} Send Alert Now", key="sm_manual_alert"):
            smart_money_automation.alert_new_signal(signal)
            signal.alerted = True
            st.rerun()

    st.info(f"**Reasoning:**\n{signal.reasoning}")

    col_exec1, col_exec2 = st.columns(2)
    with col_exec1:
        if st.button(f"{SUCCESS} Execute {signal.action} Trade", type="primary", key="sm_execute"):
            result = smart_money_automation.execute_trade_suggestion(signal)
            if result.get('success'):
                st.success("Trade executed successfully!")
            else:
                st.error(f"Trade execution failed: {result.get('error', 'Unknown error')}")

    with col_exec2:
        if st.button(f"{ERROR} Dismiss Signal", key="sm_dismiss"):
            st.info("Signal dismissed")
            st.rerun()


def positions_table_with_selection(positions_df, account_info) -> Tuple[object, list[int]]:
    """Render positions selection list + a formatted dataframe.

    Returns:
        (positions_df, selected_tickets)

    Notes:
    - Relies on `st.session_state.selected_positions` to persist selection.
    """
    if positions_df is None or positions_df.empty:
        st.info("No open positions")
        return positions_df, []

    currency = account_info.get('currency', 'USD') if account_info else 'USD'

    display_df = positions_df.copy()
    display_df_display = display_df.copy()
    display_df_display['profit'] = display_df['profit'].apply(lambda x: format_profit(x, currency))
    display_df_display['swap'] = display_df['swap'].apply(lambda x: format_currency(x, currency))

    display_df_display['volume'] = display_df['volume'].astype(str)
    display_df_display['price_open'] = display_df['price_open'].apply(lambda x: f"{x:.5f}")
    display_df_display['price_current'] = display_df['price_current'].apply(lambda x: f"{x:.5f}")

    st.write("**Select positions to close:**")

    selected_tickets: list[int] = []
    for _, row in display_df.iterrows():
        ticket = int(row['ticket'])
        symbol = row['symbol']
        position_type = row['type']
        profit = row['profit']
        profit_formatted = format_profit(profit, currency)

        selected = st.checkbox(
            f"Ticket {ticket} | {symbol} | {position_type} | Profit: {profit_formatted}",
            value=ticket in st.session_state.selected_positions,
            key=f"pos_checkbox_{ticket}",
        )
        if selected:
            selected_tickets.append(ticket)

    st.session_state.selected_positions = selected_tickets

    if selected_tickets:
        st.info(f"📌 {len(selected_tickets)} position(s) selected")

    st.write("**All Positions:**")
    st.dataframe(display_df_display, use_container_width=True, height=400)

    return positions_df, selected_tickets

