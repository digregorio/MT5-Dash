<<<<<<< HEAD
# MetaTrader 5 Dashboard

A comprehensive web-based dashboard for MetaTrader 5 trading platform built with Python and Streamlit. Monitor your account, manage positions, set profit targets, and receive alerts - all from a modern, intuitive interface.

## Features

### 📊 Dashboard Overview
- **Real-time Account Metrics**: Balance, Equity, Profit/Loss, Margin Level, and more
- **Account Statistics**: Track maximum/minimum profits and balances
- **Visual Charts**: Profit history and profit distribution by asset

### 💼 Position Management
- **View All Positions**: Comprehensive table with all open positions
- **Advanced Filtering**: 
  - Filter by asset symbol (EURUSD, GBPUSD, etc.)
  - Filter by position type (Buy/Sell)
  - Filter by profit status (Profitable/Losing)
- **Bulk Actions**:
  - Close all positions
  - Close profitable positions only
  - Close losing positions only
  - Close positions by specific asset symbol

### 💰 Profit Management
- **Global Profit Tracking**: Real-time monitoring of total profit/loss
- **Take Profit Automation**: Set a target profit value and automatically close positions when reached
- **Profit Statistics**: Track maximum and minimum profit values
- **Profit by Asset**: Visual breakdown of profit by each traded asset

### 🔔 Enhanced Alert System
- **Desktop Notifications**: Native OS notifications
- **Sound Alerts**: System beep sounds for important events
- **Email Alerts**: Optional email notifications (configurable)
- **Profit Threshold Alerts**: Get notified when profit targets are reached
- **Position Alerts**: Alerts when positions are closed

## Installation

### Prerequisites
- Python 3.8 or higher
- MetaTrader 5 installed on your system
- Active MT5 account (demo or real)

### Setup Steps

1. **Clone or download this repository**

2. **Install Python dependencies**:
   ```bash
   # Windows (if pip is not in PATH, use py -m pip)
   py -m pip install -r requirements.txt
   
   # Linux/Mac
   pip install -r requirements.txt
   ```

3. **Configure environment variables** (optional):
   Create a `.env` file in the project root (you can copy from `.env.example`):
   ```env
   # MetaTrader 5 Configuration
   MT5_PATH=                    # Path to MT5 terminal (leave empty for default)
   MT5_LOGIN=                   # Optional: MT5 login (leave empty to use logged-in account)
   MT5_PASSWORD=                # Optional: MT5 password
   MT5_SERVER=                  # Optional: MT5 server
   
   # Dashboard Configuration
   REFRESH_INTERVAL=2           # Auto-refresh interval in seconds
   
   # Alert Configuration
   ENABLE_DESKTOP_NOTIFICATIONS=true
   ENABLE_SOUND_ALERTS=true
   
   # Email Configuration (Optional)
   EMAIL_ENABLED=false
   EMAIL_SMTP_SERVER=smtp.gmail.com
   EMAIL_SMTP_PORT=587
   EMAIL_USERNAME=your_email@gmail.com
   EMAIL_PASSWORD=your_app_password
   EMAIL_TO=recipient@gmail.com
   
   # Profit Management
   DEFAULT_TAKE_PROFIT_TARGET=0.0
   AUTO_CLOSE_ON_TARGET=false
   ```

4. **Run the dashboard**:
   
   **Windows (Easier)**:
   - Double-click `run_dashboard.bat`
   - Or in PowerShell/CMD:
     ```bash
     py -m streamlit run app.py
     ```
   
   **Linux/Mac**:
   ```bash
   streamlit run app.py
   ```

   The dashboard will open automatically in your default web browser at `http://localhost:8501`

## Usage

### Basic Usage

1. **Start the dashboard**: Run `streamlit run app.py`
2. **View account information**: The dashboard displays your account metrics at the top
3. **Monitor positions**: View all open positions in the Positions section
4. **Filter positions**: Use the filter dropdowns to filter by symbol, type, or profit status
5. **Close positions**: Use the action buttons to close positions individually or in bulk

### Setting Take Profit Target

1. In the sidebar, find "Take Profit Settings"
2. Enter your target profit value
3. Enable "Auto Close on Target" if you want automatic closing
4. The dashboard will monitor your profit and close positions when the target is reached

### Filtering Positions

- **By Symbol**: Select one or more asset symbols from the dropdown
- **By Type**: Filter to show only Buy or Sell positions
- **By Profit**: Show only profitable or losing positions

### Closing Positions

- **Close All**: Closes all open positions
- **Close Profitable**: Closes only positions with positive profit
- **Close Losing**: Closes only positions with negative profit
- **Close by Symbol**: Select a specific asset and close all its positions

## Project Structure

```
MetaTrader_Dash/
│
├── app.py                      # Main Streamlit application
├── main.py                     # Original script (legacy)
├── config.py                   # Configuration management
├── requirements.txt            # Python dependencies
├── README.md                   # This file
│
├── services/
│   ├── __init__.py
│   ├── mt5_service.py         # MT5 connection and operations
│   ├── position_manager.py    # Position filtering and management
│   ├── profit_manager.py      # Profit tracking and automation
│   └── alert_service.py       # Alert and notification system
│
├── utils/
│   ├── __init__.py
│   ├── formatters.py          # Data formatting utilities
│   └── validators.py          # Input validation
│
└── static/                    # Static assets (if needed)
```

## Configuration

### MetaTrader 5 Connection

By default, the dashboard uses the MetaTrader 5 terminal that's currently running and logged in. If you need to specify credentials or path:

1. Set `MT5_PATH` in `.env` if MT5 is not in the default location
2. Set `MT5_LOGIN`, `MT5_PASSWORD`, and `MT5_SERVER` if connecting to a specific account

### Alerts

- **Desktop Notifications**: Enabled by default (Windows/Mac/Linux)
- **Sound Alerts**: Enabled by default (Windows only)
- **Email Alerts**: Requires SMTP configuration in `.env`

### Auto-Refresh

The dashboard automatically refreshes at the interval specified in `REFRESH_INTERVAL` (default: 2 seconds). You can:
- Disable auto-refresh in the sidebar
- Adjust the refresh interval with the slider
- Click "Refresh Now" for manual refresh

## Security Considerations

⚠️ **Important**: This dashboard has the ability to close your trading positions. Always:

1. Test thoroughly in a demo account first
2. Double-check settings before enabling auto-close features
3. Monitor the dashboard when using automated features
4. Keep your `.env` file secure and never commit it to version control

## Troubleshooting

### MT5 Connection Issues

- Ensure MetaTrader 5 is installed and running
- Make sure you're logged into your MT5 account
- Check that the `MT5_PATH` in `.env` is correct (if specified)

### Import Errors

- Make sure all dependencies are installed: `pip install -r requirements.txt`
- Ensure you're using Python 3.8 or higher

### Notification Issues

- Desktop notifications require `plyer` library (included in requirements)
- Sound alerts work on Windows by default
- Email alerts require proper SMTP configuration

## Development

### Adding New Features

The project is structured modularly:

- **Services**: Core business logic (MT5 operations, position management, etc.)
- **Utils**: Helper functions for formatting and validation
- **App**: Streamlit UI components

To add new features:
1. Add business logic in the appropriate service file
2. Create UI components in `app.py`
3. Add configuration options in `config.py` if needed

## License

This project is provided as-is for educational and personal use.

## Support

For issues or questions:
1. Check the troubleshooting section
2. Review MetaTrader 5 Python API documentation
3. Check Streamlit documentation for UI-related issues

---

**Disclaimer**: Trading involves risk. This tool is for informational and educational purposes. Always use proper risk management and test thoroughly before using with real money.
