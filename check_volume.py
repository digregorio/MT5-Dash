
import sys
import os
import pandas as pd
from datetime import datetime

# Add root to path
sys.path.append(os.getcwd())

try:
    from services.mt5_service import MT5Service as MetaTraderService
    from services.asset_service import AssetService
    from services.smart_money_service import SmartMoneyService
except ImportError as e:
    print(f"Could not import Services. Details: {e}")
    sys.exit(1)

def check_vol():
    mt5_service = MetaTraderService()
    mt5_service.initialize()
    asset_service = AssetService(mt5_service=mt5_service)
    sm_service = SmartMoneyService(asset_service=asset_service)
    
    symbol = "OILCASH"
    data_resp = sm_service.get_all_data(symbol, 15, count=100) # M15
    if not data_resp:
        print("No data")
        return
        
    df = data_resp['data']
    print(f"Columns: {df.columns.tolist()}")
    print("First 5 rows volume:")
    if 'tick_volume' in df.columns:
        print(df['tick_volume'].head())
    if 'volume' in df.columns:
        print(df['volume'].head())
    if 'real_volume' in df.columns:
        print(df['real_volume'].head())

if __name__ == "__main__":
    check_vol()
