#!/usr/bin/env python3
"""
Example: Fetch historical data for option contracts.
This shows how to use the Fyers API to get minute-level option data.
"""

from trading_api_client import AuthManagerFactory, PriceWatcher
from datetime import datetime, timedelta
import pandas as pd
from typing import List

def fetch_option_history(symbol: str, resolution: str = "1", days_back: int = 5):
    """
    Fetch historical data for an option contract.
    
    Args:
        symbol: Fyers symbol (e.g., 'NSE:BANKNIFTY26APR74300CE')
        resolution: Candle resolution ('1'=1min, '5'=5min, '15'=15min, '60'=1hour, '1D'=daily)
        days_back: Number of days of historical data to fetch
        
    Returns:
        DataFrame with OHLCV data
    """
    
    # Get authenticated client
    auth_manager = AuthManagerFactory.get_instance()
    
    if not auth_manager.is_authenticated:
        print("❌ Not authenticated. Please run authorization first.")
        return None
    
    price_watcher = PriceWatcher()
    
    # Calculate date range
    end_date = datetime.now()
    start_date = end_date - timedelta(days=days_back)
    
    period_start = int(start_date.timestamp())
    period_end = int(end_date.timestamp())
    
    print(f"\n{'='*80}")
    print(f"Fetching Historical Data for {symbol}")
    print(f"{'='*80}")
    print(f"Resolution: {resolution} min")
    print(f"Date Range: {start_date.strftime('%Y-%m-%d')} to {end_date.strftime('%Y-%m-%d')}")
    print(f"Period: {period_start} to {period_end}")
    print(f"{'-'*80}")
    
    # Fetch historical data
    result = price_watcher.get_historical_data(
        symbol=symbol,
        resolution=resolution,
        date_format="1",  # Unix timestamp
        period_start=period_start,
        period_end=period_end,
        cont_flag="1"
    )
    
    if isinstance(result, str):
        print(f"❌ Error: {result}")
        return None
    
    if not result:
        print("❌ No data returned")
        return None
    
    # Convert to DataFrame
    df = pd.DataFrame(
        result,
        columns=['timestamp', 'open', 'high', 'low', 'close', 'volume', 'oi']
    )
    
    # Convert timestamp to datetime
    df['datetime'] = pd.to_datetime(df['timestamp'], unit='s')
    df = df.set_index('datetime')
    
    print(f"✅ Fetched {len(df)} candles")
    print(f"\nFirst 5 records:")
    print(df.head())
    print(f"\nLast 5 records:")
    print(df.tail())
    print(f"\n{'='*80}\n")
    
    return df


def fetch_multiple_strikes(underlying: str, expiry_date: str, strikes: List[float], 
                          option_type: str = "CE", resolution: str = "5"):
    """
    Fetch historical data for multiple strikes of the same underlying and expiry.
    
    Args:
        underlying: e.g., 'BANKNIFTY'
        expiry_date: e.g., '26APR'
        strikes: List of strike prices [74000, 74100, 74200]
        option_type: 'CE' or 'PE'
        resolution: Candle resolution
    """
    
    results = {}
    
    for strike in strikes:
        symbol = f"NSE:{underlying}{expiry_date}{int(strike)}{option_type}"
        print(f"\nFetching: {symbol}")
        
        df = fetch_option_history(symbol, resolution=resolution, days_back=5)
        
        if df is not None and not df.empty:
            results[symbol] = df
    
    return results


def example_usage():
    """Example usage scenarios."""
    
    print("\n" + "="*80)
    print("OPTION HISTORICAL DATA FETCH EXAMPLES")
    print("="*80)
    
    # Example 1: Single option contract
    print("\n[Example 1] Fetch single option contract (5-min candles)")
    symbol = "NSE:BANKNIFTY26APR74300CE"
    df = fetch_option_history(symbol, resolution="5", days_back=3)
    
    if df is not None:
        # Save to CSV
        filename = f"{symbol.replace(':', '_')}_history.csv"
        df.to_csv(filename)
        print(f"✅ Saved to {filename}")
    
    # Example 2: Multiple strikes
    print("\n[Example 2] Fetch multiple strikes")
    strikes = [74000, 74100, 74200, 74300, 74400]
    results = fetch_multiple_strikes(
        underlying="BANKNIFTY",
        expiry_date="26APR",
        strikes=strikes,
        option_type="CE",
        resolution="5"
    )
    
    print(f"\n✅ Fetched data for {len(results)} contracts")
    
    # Example 3: Different resolutions
    print("\n[Example 3] Different time resolutions")
    resolutions = {
        "1": "1-minute",
        "5": "5-minute",
        "15": "15-minute",
        "60": "1-hour"
    }
    
    symbol = "NSE:NIFTY26APR22000CE"
    
    for res, name in resolutions.items():
        print(f"\nFetching {name} data...")
        df = fetch_option_history(symbol, resolution=res, days_back=2)
        if df is not None:
            print(f"  ✅ {len(df)} candles fetched")


if __name__ == "__main__":
    print("\n" + "="*80)
    print("OPTION CONTRACT HISTORICAL DATA FETCHER")
    print("="*80)
    print("\nThis script demonstrates how to fetch historical data for option contracts")
    print("using Fyers API.")
    print("\nIMPORTANT:")
    print("  1. Master file (market_data/nse_fo.csv) must be downloaded")
    print("  2. You must be authenticated with Fyers API")
    print("  3. Historical data is available only for contracts that existed during")
    print("     the requested time period")
    print(f"\n{'='*80}\n")
    
    # Check authentication
    auth_manager = AuthManagerFactory.get_instance()
    if not auth_manager.is_authenticated:
        print("❌ Not authenticated. Please run the main app first to authenticate.")
        exit(1)
    
    print("✅ Authenticated successfully\n")
    
    # Run examples
    try:
        example_usage()
    except KeyboardInterrupt:
        print("\n\n⏸️  Interrupted by user")
    except Exception as e:
        print(f"\n❌ Error: {e}")
        import traceback
        traceback.print_exc()
