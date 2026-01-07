import streamlit as st
import time

@st.fragment(run_every=1)
def render_debug_counter():
    st.header("Debug Counter")
    st.write(f"Current Time: {time.time()}")
    
    if 'debug_counter' not in st.session_state:
        st.session_state.debug_counter = 0
        
    st.session_state.debug_counter += 1
    st.metric("Counter", st.session_state.debug_counter)
    
def render_debug_tab():
    st.write("This is a minimal debug tab to test auto-refresh.")
    render_debug_counter()
