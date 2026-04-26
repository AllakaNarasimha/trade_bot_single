#!/usr/bin/env python3
"""
Debug Fyers API historical data call
"""

from trading_api_client import AuthManagerFactory
from datetime import datetime, timedelta

# Get auth manager
auth_manager = AuthManagerFactory.get_instance()
if not auth_manager.is_authenticated:
    print("❌ Not authenticated")
    exit(1)

print("✅ Authenticated")

# Get the Fyers model directly
fyers_model = auth_manager.auth._fyers_model

print(f"\nFyers Model: {type(fyers_model)}")
print(f"Has history method: {hasattr(fyers_model, 'history')}")

# Calculate dates
end_date = datetime.now()
start_date = end_date - timedelta(days=5)

print(f"\nDate range:")
print(f"  Start: {start_date} ({int(start_date.timestamp())})")
print(f"  End: {end_date} ({int(end_date.timestamp())})")

# Try the API call directly
data = {
    "symbol": "NSE:SBIN-EQ",
    "resolution": "5",
    "date_format": "0",  # 0 = Unix timestamps
    "range_from": str(int(start_date.timestamp())),
    "range_to": str(int(end_date.timestamp())),
    "cont_flag": "1",
}

print(f"\nAPI Call Parameters:")
for key, value in data.items():
    print(f"  {key}: {value}")

print("\nCalling fyers_model.history()...")
try:
    response = fyers_model.history(data)
    print(f"\nResponse type: {type(response)}")
    print(f"Response: {response}")
    
    if isinstance(response, dict):
        print(f"\nResponse keys: {response.keys()}")
        print(f"Status: {response.get('s')}")
        print(f"Message: {response.get('message')}")
        
        if response.get('s') == 'ok':
            candles = response.get('candles', [])
            print(f"✅ Success! Candles: {len(candles)}")
            if candles:
                print(f"First candle: {candles[0]}")
        else:
            print(f"❌ Error from API")
            
except Exception as e:
    print(f"❌ Exception: {e}")
    import traceback
    traceback.print_exc()
