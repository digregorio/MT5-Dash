"""Reusable UI components for the dashboard"""
import streamlit as st
from typing import Optional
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
    """Display a styled information box
    
    Args:
        message: Message text
        icon: Icon emoji
        color: Color class ('info', 'warning', 'success', 'danger')
    """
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

