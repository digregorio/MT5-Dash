# Quick Start Guide

## Installation & Setup

1. **Install dependencies**:
   
   **Windows**: Double-click `install_dependencies.bat` or run:
   ```bash
   py -m pip install -r requirements.txt
   ```
   
   **Linux/Mac**:
   ```bash
   pip install -r requirements.txt
   ```

2. **Ensure MetaTrader 5 is running** and you're logged into your account

3. **Run the dashboard**:
   
   **Windows (Easier)**: Double-click `run_dashboard.bat`
   
   **Or from command line**:
   ```bash
   py -m streamlit run app.py
   ```
   
   **Linux/Mac**:
   ```bash
   streamlit run app.py
   ```

That's it! The dashboard will open in your browser automatically.

## Key Features Usage

### Viewing Account Information
- Account metrics are displayed at the top of the dashboard
- Balance, Equity, Profit/Loss, and Margin information updates automatically

### Filtering Positions
- Use the filter dropdowns above the positions table:
  - **By Symbol**: Select a specific asset (EURUSD, GBPUSD, etc.)
  - **By Type**: Filter to show only Buy or Sell positions
  - **By Profit**: Show only Profitable or Losing positions

### Closing Positions

**Close All Positions**:
- Click the "🔄 Close All Positions" button
- Confirm the action
- All open positions will be closed

**Close by Profit Status**:
- Use "✅ Close Profitable" to close only profitable positions
- Use "❌ Close Losing" to close only losing positions

**Close by Symbol**:
- Select a symbol from the dropdown
- Click "🔒 Close Symbol"
- All positions for that symbol will be closed

### Setting Take Profit Target

1. In the sidebar, scroll to "Take Profit Settings"
2. Enter your target profit value
3. Enable "Auto Close on Target" if desired
4. The system will automatically close positions when the target is reached

### Alerts

Alerts are automatically enabled:
- Desktop notifications appear when important events occur
- Sound alerts play on Windows systems
- Email alerts can be configured in `.env` file

## Tips

- Use the "Auto Refresh" checkbox to enable/disable automatic updates
- Adjust the refresh interval slider to control update frequency
- Click "Refresh Now" for immediate data update
- Use "Reset Profit Tracking" to reset max/min profit values

## Troubleshooting

**Can't connect to MT5?**
- Make sure MetaTrader 5 is running
- Ensure you're logged into your MT5 account
- Check that MT5 is properly installed

**No positions showing?**
- You may not have any open positions
- Check your MT5 terminal to verify

**Buttons not working?**
- Ensure you have the necessary permissions in MT5
- Check that positions aren't already being managed by another EA or script


