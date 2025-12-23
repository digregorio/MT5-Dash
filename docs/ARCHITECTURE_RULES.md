# Project Architectural Rules

This document defines critical architectural rules that must be followed for all project changes.

**⚠️ ATTENTION: Always check the rules below before making any changes.**

---

## ⚠️ CRITICAL RULE: Auto-Refresh without Flickering

**STATUS: RECURRING ISSUE** - This issue has occurred multiple times and must be prevented with extreme care.

### Problem
**💰 Profit Management** requires constant updates of profit values, but this MUST NOT cause flickering in other dashboard tabs.

### Root Cause
Using `st.rerun()` triggers a full Streamlit application rerun, causing all tabs to re-render, even if not visible, leading to flickering and poor user experience.

### Implemented Solution

#### 1. **Conditional Update with Containers**
- Use `st.empty()` containers for elements requiring constant updates.
- Update only specific containers, not the entire page.
- Use `st.container()` with a `key` for fine-grained update control.

#### 2. **Active Tab Marker**
- Use session state markers (`_overview_tab_marker`) to identify the active tab.
- Only execute auto-refresh when the Overview tab is active.
- Clear the marker when switching tabs.

#### 3. **Avoid Unnecessary st.rerun()**
- **NEVER** use `st.rerun()` in tab functions other than Overview.
- If data update is needed, update only specific containers.
- Use `st.rerun()` ONLY in the Overview tab AND only when necessary.

#### 4. **Asynchronous Data Updates**
- Keep data updated in session state.
- Services should update data in the background without triggering reruns.
- UI should read data from session state, not perform direct queries on every render.

### Golden Rules (MANDATORY)

1. **🚫 NEVER use `st.rerun()` outside the Overview tab**, except for specific user actions (buttons, forms).
2. **🚫 NEVER call `st.rerun()` in tab rendering functions** other than Overview (`tabs/overview.py`).
3. **🚫 NEVER trigger reruns in loops or automatic updates** that might affect other tabs.
4. **✅ ALWAYS use ProfitUpdater service** (`services/profit_updater.py`) for background profit data updates - it updates data WITHOUT triggering reruns.
5. **✅ ALWAYS check the tab marker** (`_overview_tab_marker`) BEFORE triggering a rerun.
6. **✅ Use empty containers (`st.empty()`) for partial updates** when needing to update only a few elements.

---

## ⚠️ CRITICAL RULE: Batch Data Fetching

**STATUS: PERFORMANCE BOTTLENECK**

### Problem
Fetching market data (prices, ticks) one symbol at a time inside a loop causes severe performance degradation, especially when processing lists of signals or assets (e.g., 200+ items).

### Solution
**ALWAYS use batch fetching methods** when dealing with multiple items.

### Implementation

#### 1. **Service Layer Support**
- Ensure services (like `AssetService`) provide methods to fetch data for multiple symbols in a single call (e.g., `get_batch_prices(symbols)`).

#### 2. **View Model Construction**
- In `build_view_model` or similar aggregation methods:
    1. Collect all unique symbols required.
    2. Fetch data for all symbols in ONE call.
    3. Iterate through items and map the pre-fetched data.

**❌ INCORRECT (O(N) API Calls):**
```python
for signal in signals:
    # ❌ Fetches price individually for every signal
    price = asset_service.get_current_price(signal['symbol'])
    compute_status(signal, price)
```

**✅ CORRECT (O(1) API Call):**
```python
# 1. Collect symbols
symbols = {s['symbol'] for s in signals}
# 2. Batch fetch
prices_map = asset_service.get_batch_prices(list(symbols))
# 3. Use map
for signal in signals:
    price = prices_map.get(signal['symbol'])
    compute_status(signal, price)
```

---

## Other Architectural Rules

### Dependency Injection
- Always inject dependencies (especially `DataStorage`) instead of creating internal instances.

### Session State Management
- Use helpers from `utils/session_state.py` for consistent initialization.
- Never access `st.session_state` directly without checking for existence.

### Configuration
- Use `ConfigManager` to update nested configurations.
- Avoid manual repetitive load/update/save patterns.