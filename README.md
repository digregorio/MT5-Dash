# MetaTrader 5 Dashboard

A Streamlit-based dashboard for monitoring a MetaTrader 5 account, managing positions, configuring alerts, and tracking Smart Money signals.

## Quick start

1. Install dependencies:

```bash
py -m pip install -r requirements.txt
```

2. Ensure MetaTrader 5 is running and logged in.

3. Run the dashboard:

```bash
py -m streamlit run app.py
```

If you prefer, use `run_dashboard.bat` on Windows.

## Key concepts

- **Watchlist is the source of truth** for monitored assets.
  - Price alerts and Smart Money signal alerts are generated for all symbols in the Watchlist.
  - Watchlist symbols are validated against the broker/terminal symbol list (MT5 must be connected).

- **Real-time updates**
  - The dashboard uses Streamlit partial refresh patterns (fragments) to update data without causing tab flicker.

## Main tabs (current navigation order)

1. Overview
2. Signals
3. Positions
4. Asset Analysis
5. Smart Money
6. Trading Performance
7. Backtest & Optimizer
8. Alerts & Automation

## Features (high level)

- Account overview: balance/equity/P&L and other account metrics
- Watchlist real-time prices
- Positions: filters + bulk closing
- Alerts: price alerts + financial alerts + alert history
- Smart Money: market structure / confluence-based signals with recent signal history

## Architecture (high level)

- `app.py`: Streamlit entry point + service initialization (session state)
- `tabs/`: UI rendering modules
- `services/`: MT5 integration, business logic, automation
- `utils/`: shared helpers (formatting, emojis, validation, session state)
- `services/data_storage.py`: JSON-based persistence under `data/`

## Development notes

- Avoid full-page `st.rerun()` outside explicit user actions; prefer fragments/partial updates to prevent flickering.
- Keep UI emojis centralized in `utils/emojis.py`.

### Linting

This repo uses **Ruff** for linting (`ruff.toml`). If you have Python installed:

```bash
ruff check .
```

## Disclaimer

Trading involves risk. This tool is for informational/educational purposes only. Always test thoroughly on a demo account first.
