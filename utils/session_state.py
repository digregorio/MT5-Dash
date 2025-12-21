"""Session State Utilities - Helpers for Streamlit session state management"""
import streamlit as st
from typing import Callable, Any, Optional


def init_session_state(key: str, factory: Callable, *args, **kwargs):
    """Initialize session state value if not exists using factory function
    
    Args:
        key: Session state key
        factory: Callable that creates the value
        *args: Positional arguments for factory
        **kwargs: Keyword arguments for factory
        
    Returns:
        The session state value (existing or newly created)
    """
    if key not in st.session_state:
        st.session_state[key] = factory(*args, **kwargs)
    return st.session_state[key]


def init_session_state_value(key: str, default_value: Any):
    """Initialize session state with default value if not exists
    
    Args:
        key: Session state key
        default_value: Default value to use if key doesn't exist
        
    Returns:
        The session state value (existing or default)
    """
    if key not in st.session_state:
        st.session_state[key] = default_value
    return st.session_state[key]


def get_or_default(key: str, default: Any = None) -> Any:
    """Get session state value or return default if not exists
    
    Args:
        key: Session state key
        default: Default value if key doesn't exist
        
    Returns:
        Session state value or default
    """
    return st.session_state.get(key, default)

