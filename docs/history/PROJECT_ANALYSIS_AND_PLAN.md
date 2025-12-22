# MetaTrader 5 Dashboard - Analysis & Implementation Plan

## Current Project Analysis

### Existing Implementation
The current `main.py` script provides basic functionality:
- ✅ Connects to MetaTrader 5 API
- ✅ Monitors account equity and profit in real-time
- ✅ Tracks max/min balance and profit values
- ✅ Basic alert system using Windows beep sounds
- ✅ Dynamic sleep intervals based on equity levels

### Limitations
- ❌ No web interface/dashboard
- ❌ Limited alert options (only beep sounds)
- ❌ No position management (close all positions)
- ❌ No take profit automation based on global profit
- ❌ No asset filtering capabilities
- ❌ No historical data visualization
- ❌ Console-only interface

---

## Recommended Technology Stack

### Primary Choice: **Python + Streamlit**

**Why Streamlit?**
- Fast development for data-heavy dashboards
- Built-in real-time updates
- Native Python integration (no separate frontend framework needed)
- Easy deployment
- Perfect for trading dashboards with charts and metrics

### Alternative Options

**Option 2: Python + Flask/FastAPI + React/Vue**
- More flexibility and customization
- Better for production applications
- Requires more development time
- Better separation of concerns

**Option 3: Python + Dash (Plotly)**
- Excellent for financial dashboards
- Built-in charting capabilities
- Good for real-time data visualization

**Recommendation: Start with Streamlit** (fastest to market), migrate to Flask/FastAPI if more control is needed later.

---

## Core Libraries Required

```python
# MetaTrader 5 Integration
MetaTrader5          # Official MT5 Python API

# Dashboard Framework
streamlit            # Web dashboard (or Flask/FastAPI)

# Data Handling
pandas               # Data manipulation
numpy                # Numerical operations

# Visualization
plotly               # Interactive charts
matplotlib           # Static charts (if needed)

# Notifications (Enhanced Alerts)
smtplib              # Email alerts (built-in)
plyer                # Desktop notifications
telegram-bot-api     # Telegram alerts (optional)
requests             # Webhook notifications (optional)

# Additional Utilities
python-dotenv        # Environment variables
pydantic             # Data validation (optional)
```

---

## Architecture Design

```
┌─────────────────────────────────────────────────────────┐
│                    STREAMLIT FRONTEND                    │
│  ┌──────────┐  ┌──────────┐  ┌──────────┐  ┌─────────┐ │
│  │ Metrics  │  │ Positions│  │ Charts   │  │ Alerts  │ │
│  │  Panel   │  │  Table   │  │  View    │  │  Config │ │
│  └──────────┘  └──────────┘  └──────────┘  └─────────┘ │
└─────────────────────────────────────────────────────────┘
                          ↕
┌─────────────────────────────────────────────────────────┐
│                  PYTHON BACKEND LAYER                    │
│  ┌──────────────────────────────────────────────────┐   │
│  │         MT5 Service Layer                        │   │
│  │  - Account Info Manager                          │   │
│  │  - Position Manager (open/close/filter)          │   │
│  │  - Market Data Fetcher                           │   │
│  │  - Order Manager                                 │   │
│  └──────────────────────────────────────────────────┘   │
│  ┌──────────────────────────────────────────────────┐   │
│  │         Alert System                             │   │
│  │  - Profit/Loss Threshold Monitor                 │   │
│  │  - Price Alert Monitor                           │   │
│  │  - Notification Handlers (Email/Desktop/Telegram)│   │
│  └──────────────────────────────────────────────────┘   │
│  ┌──────────────────────────────────────────────────┐   │
│  │         Profit Management                        │   │
│  │  - Global Profit Calculator                      │   │
│  │  - Take Profit Automation                        │   │
│  │  - Risk Manager                                  │   │
│  └──────────────────────────────────────────────────┘   │
└─────────────────────────────────────────────────────────┘
                          ↕
┌─────────────────────────────────────────────────────────┐
│              METATRADER 5 PLATFORM (MT5)                 │
│  - Account Data                                          │
│  - Open Positions                                        │
│  - Market Data                                           │
│  - Order Execution                                       │
└─────────────────────────────────────────────────────────┘
```

---

## Feature Breakdown

### 1. Dashboard Overview Panel
- **Account Metrics**
  - Current Equity
  - Balance
  - Margin Used/Available
  - Free Margin Percentage
  - Daily/Total Profit & Loss
  - Number of Open Positions

- **Profit Tracking**
  - Global Profit Value (real-time)
  - Max/Min Profit tracking (current functionality enhanced)
  - Profit by Asset Type
  - Profit History Chart

### 2. Position Management
- **Positions Table**
  - Display all open positions
  - Columns: Symbol, Type (Buy/Sell), Volume, Open Price, Current Price, Profit, Swap, Commission
  - Sortable and filterable columns

- **Asset Filtering**
  - Dropdown/Checkbox filter by asset symbol (EURUSD, GBPUSD, etc.)
  - Filter by position type (Buy/Sell)
  - Filter by profit status (Profitable/Losing)
  - Search functionality

- **Bulk Actions**
  - **Close All Positions** button
  - **Close Selected Positions** (multi-select)
  - **Close by Asset** (close all positions of a specific symbol)
  - **Close Profitable/Losing** only

### 3. Take Profit Automation
- **Global Profit Take Profit**
  - Set target profit value (e.g., $500, $1000)
  - When global profit reaches target, automatically:
    - Close all positions
    - Or close profitable positions only
    - Or close positions above a certain profit threshold
  - Configurable actions and thresholds

- **Individual Position Take Profit**
  - Set TP for each position
  - Trailing stop loss option
  - Breakeven functionality

### 4. Enhanced Alert System
- **Profit-Based Alerts**
  - Alert when global profit reaches X value
  - Alert when profit drops by X%
  - Alert when equity reaches certain thresholds

- **Position-Based Alerts**
  - Alert when new position opens
  - Alert when position reaches certain profit/loss
  - Alert when margin level is low

- **Notification Channels**
  - Desktop notifications (Windows/Mac/Linux)
  - Email alerts
  - Telegram bot notifications (optional)
  - Sound alerts (enhanced - different sounds for different events)
  - Visual alerts on dashboard

### 5. Data Visualization
- **Charts**
  - Equity curve over time
  - Profit/Loss distribution by asset
  - Daily profit chart
  - Position size distribution
  - Win rate visualization

- **Tables**
  - Position history
  - Closed trades summary
  - Performance by asset

### 6. Settings & Configuration
- **Connection Settings**
  - MT5 path configuration
- **Alert Settings**
  - Enable/disable different alert types
  - Notification preferences
- **Take Profit Settings**
  - Global profit targets
  - Auto-close preferences
- **Display Settings**
  - Refresh interval
  - Date range for charts

---

## Implementation Plan

### Phase 1: Core Infrastructure (Week 1)
1. Set up project structure
2. Create MT5 service wrapper class
3. Implement basic Streamlit dashboard shell
4. Display account information
5. Display open positions list

### Phase 2: Position Management (Week 1-2)
1. Implement position filtering by asset
2. Add close all positions functionality
3. Add close selected positions functionality
4. Add close by asset functionality
5. Test position closing logic thoroughly

### Phase 3: Profit Management & Automation (Week 2)
1. Implement global profit calculator
2. Create take profit automation system
3. Add auto-close functionality based on global profit
4. Implement profit history tracking
5. Add profit visualization charts

### Phase 4: Alert System (Week 2-3)
1. Implement desktop notifications
2. Add email alert functionality
3. Create profit threshold monitoring
4. Add position-based alerts
5. Integrate sound alerts (enhanced)

### Phase 5: Enhanced UI & Visualization (Week 3)
1. Add interactive charts (Plotly)
2. Improve dashboard layout and design
3. Add filters and search functionality
4. Implement real-time updates
5. Add settings/configuration panel

### Phase 6: Testing & Polish (Week 4)
1. Comprehensive testing of all features
2. Error handling and edge cases
3. Performance optimization
4. Documentation
5. User guide creation

---

## Project Structure

```
MetaTrader_Dash/
│
├── app.py                      # Streamlit main application
├── config.py                   # Configuration management
├── requirements.txt            # Python dependencies
├── .env.example               # Environment variables template
│
├── services/
│   ├── __init__.py
│   ├── mt5_service.py         # MT5 connection and basic operations
│   ├── position_manager.py    # Position management (close, filter, etc.)
│   ├── profit_manager.py      # Profit tracking and automation
│   └── alert_service.py       # Alert system
│
├── models/
│   ├── __init__.py
│   ├── account.py             # Account data models
│   └── position.py            # Position data models
│
├── utils/
│   ├── __init__.py
│   ├── notifications.py       # Notification handlers
│   ├── validators.py          # Input validation
│   └── formatters.py          # Data formatting utilities
│
├── static/                    # Static assets (if needed)
│   └── sounds/                # Alert sound files
│
└── tests/                     # Unit tests (optional)
    ├── __init__.py
    └── test_services.py
```

---

## Key Implementation Details

### MT5 Service Layer
```python
class MT5Service:
    - initialize_connection()
    - get_account_info()
    - get_positions(symbol=None)  # Filter by symbol
    - get_all_positions()
    - close_position(ticket)
    - close_all_positions()
    - close_positions_by_symbol(symbol)
    - get_global_profit()
```

### Position Manager
- Handle filtering logic
- Batch close operations
- Position state management
- Error handling for failed closes

### Profit Manager
- Monitor global profit continuously
- Execute take profit automation
- Track profit history
- Calculate profit by asset

### Alert Service
- Multi-channel notification system
- Configurable alert rules
- Alert history/logging
- Rate limiting to prevent spam

---

## Security Considerations

1. **MT5 Credentials**: Store in environment variables, never hardcode
2. **Trade Execution**: Add confirmation dialogs for closing positions
3. **Error Handling**: Graceful degradation if MT5 connection fails
4. **Data Validation**: Validate all user inputs before execution
5. **Logging**: Log all trading actions for audit trail

---

## Deployment Options

1. **Local Development**: Run Streamlit locally
   ```bash
   streamlit run app.py
   ```

2. **Cloud Deployment** (Optional):
   - Streamlit Cloud (free tier available)
   - Heroku
   - AWS EC2
   - Docker container

3. **Desktop App**: Use PyInstaller to create executable

---

## Next Steps

1. ✅ Review and approve this plan
2. Create project structure
3. Implement Phase 1 (Core Infrastructure)
4. Iterate through remaining phases

---

## Notes

- The official MetaTrader5 Python library is the standard and recommended approach
- Streamlit provides the fastest path to a functional dashboard
- All trading operations should include proper error handling
- Test thoroughly in demo account before using with real money
- Consider adding a "demo mode" that simulates operations without executing trades


