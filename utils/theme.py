"""Theme and styling constants for the dashboard"""
from typing import Dict

# Color palette
COLORS: Dict[str, str] = {
    'primary': '#1f77b4',
    'success': '#2ca02c',
    'danger': '#d62728',
    'warning': '#ff7f0e',
    'info': '#17a2b8',
    'background': '#f8f9fa',
    'card_bg': '#ffffff',
    'text_primary': '#1f2937',
    'text_secondary': '#6b7280',
    'border': '#e5e7eb',
}

# CSS for custom styling
CUSTOM_CSS = """
<style>
    .metric-card {
        background-color: #ffffff;
        padding: 1rem;
        border-radius: 0.5rem;
        border: 1px solid #e5e7eb;
        box-shadow: 0 1px 3px 0 rgba(0, 0, 0, 0.1);
        margin-bottom: 1rem;
    }
    
    .metric-card h3 {
        margin: 0;
        font-size: 0.875rem;
        color: #6b7280;
        font-weight: 500;
    }
    
    .metric-card .value {
        font-size: 1.5rem;
        font-weight: 700;
        color: #1f2937;
        margin-top: 0.25rem;
    }
    
    .metric-card.success .value {
        color: #2ca02c;
    }
    
    .metric-card.danger .value {
        color: #d62728;
    }
    
    .section-container {
        background-color: #ffffff;
        padding: 1.5rem;
        border-radius: 0.5rem;
        border: 1px solid #e5e7eb;
        box-shadow: 0 1px 3px 0 rgba(0, 0, 0, 0.1);
        margin-bottom: 1.5rem;
    }
    
    .alert-item {
        padding: 0.75rem;
        border-left: 3px solid #1f77b4;
        background-color: #f8f9fa;
        margin-bottom: 0.5rem;
        border-radius: 0.25rem;
    }
</style>
"""

def inject_custom_css():
    """Inject custom CSS into Streamlit"""
    import streamlit as st
    st.markdown(CUSTOM_CSS, unsafe_allow_html=True)

