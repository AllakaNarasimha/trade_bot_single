#!/usr/bin/env python3
"""
Fetch historical option chain data and insert into database
Follows the same pattern as history_db for consistency
"""

import sys
from datetime import datetime
from nslogger import HistoryDataManager
from trading_api_client import AuthManagerFactory

def fetch_and_store_option_chain_history(
    underlying="BANKNIFTY",
    num_strikes=10,
    option_type="BOTH",
    resolution="5",
    days_back=5,
    db_file="history.db"
):
    """
    Fetch historical option chain data and store in database
    
    Args:
        underlying: Underlying symbol (BANKNIFTY, NIFTY, etc.)
        num_strikes: Number of strikes around ATM (default: 10)
        option_type: "CE", "PE", or "BOTH" (default: BOTH)
        resolution: Candle resolution - "1", "5", "15", "30", "60", "1D"
        days_back: Number of days of historical data
        db_file: Database file name (default: history.db)
    """
    
    print("=" * 80)
    print("OPTION CHAIN HISTORICAL DATA FETCHER")
    print("=" * 80)
    print(f"Underlying: {underlying}")
    print(f"Strikes: {num_strikes} ({option_type})")
    print(f"Resolution: {resolution} minutes")
    print(f"Days Back: {days_back}")
    print(f"Database: {db_file}")
    print("=" * 80)
    
    # Step 1: Check authentication
    print("\n[1/5] Checking authentication...")
    auth_manager = AuthManagerFactory.get_instance()
    if not auth_manager.is_authenticated:
        print("❌ Not authenticated!")
        print("Please run the main app first to authenticate:")
        print("  python app_starter.py")
        return False
    print("✅ Authenticated")
    
    # Step 2: Initialize HistoryDataManager
    print("\n[2/5] Initializing HistoryDataManager...")
    hdm = HistoryDataManager(db_file=db_file)
    print(f"✅ Connected to database: {db_file}")
    
    # Step 3: Discover option contracts
    print(f"\n[3/5] Discovering {underlying} option contracts...")
    try:
        df_symbols = hdm.get_option_symbols_from_master(
            underlying=underlying,
            strikes=num_strikes
        )
        
        if df_symbols.empty:
            print(f"❌ No option contracts found for {underlying}")
            return False
        
        expiry = df_symbols['expiry_date'].iloc[0]
        print(f"✅ Found {len(df_symbols)} contracts")
        print(f"   Expiry: {expiry}")
        
        # Get unique strikes
        strikes = sorted(df_symbols['strike'].unique())
        print(f"   Strikes: {strikes[:5]}...{strikes[-5:] if len(strikes) > 5 else []}")
        
    except Exception as e:
        print(f"❌ Error discovering contracts: {e}")
        return False
    
    # Step 4: Fetch historical data
    print(f"\n[4/5] Fetching historical data...")
    print(f"   This may take a few minutes for {len(strikes)} strikes...")
    
    try:
        # Fetch with auto-insert enabled
        results = hdm.fetch_multiple_option_strikes_history(
            underlying=underlying,
            strikes_list=strikes,
            option_type=option_type,
            resolution=resolution,
            days_back=days_back,
            auto_insert=True  # ✅ Automatically inserts into database
        )
        
        if not results:
            print("❌ No data fetched")
            return False
        
        # Calculate statistics
        total_contracts = len(results)
        total_candles = sum(len(df) for df in results.values())
        
        print(f"✅ Data fetched successfully!")
        print(f"   Contracts: {total_contracts}")
        print(f"   Total candles: {total_candles:,}")
        
    except Exception as e:
        print(f"❌ Error fetching data: {e}")
        import traceback
        traceback.print_exc()
        return False
    
    # Step 5: Summary
    print("\n[5/5] Summary:")
    print("-" * 80)
    
    # Show sample data for first contract
    if results:
        first_symbol = list(results.keys())[0]
        first_df = results[first_symbol]
        
        print(f"\nSample data for {first_symbol}:")
        print(f"  Date range: {first_df['datetime'].iloc[0]} to {first_df['datetime'].iloc[-1]}")
        print(f"  Candles: {len(first_df)}")
        print(f"  Price range: {first_df['low'].min():.2f} - {first_df['high'].max():.2f}")
        
        print("\n  First 3 candles:")
        print(first_df[['datetime', 'open', 'high', 'low', 'close', 'volume']].head(3).to_string(index=False))
        
        print("\n  Last 3 candles:")
        print(first_df[['datetime', 'open', 'high', 'low', 'close', 'volume']].tail(3).to_string(index=False))
    
    print("\n" + "=" * 80)
    print("✅ SUCCESS!")
    print(f"Historical option chain data stored in: {db_file}")
    print(f"Table: historical_data")
    print("=" * 80)
    
    return True


def main():
    """Main entry point"""
    
    # Configuration
    UNDERLYING = "BANKNIFTY"  # or "NIFTY"
    NUM_STRIKES = 10          # Number of strikes around ATM
    OPTION_TYPE = "BOTH"      # "CE", "PE", or "BOTH"
    RESOLUTION = "5"          # 5-minute candles
    DAYS_BACK = 3             # Last 3 days
    DB_FILE = "history.db"    # Same database as your history data
    
    # Override with command line arguments if provided
    if len(sys.argv) > 1:
        UNDERLYING = sys.argv[1]
    if len(sys.argv) > 2:
        NUM_STRIKES = int(sys.argv[2])
    if len(sys.argv) > 3:
        RESOLUTION = sys.argv[3]
    if len(sys.argv) > 4:
        DAYS_BACK = int(sys.argv[4])
    
    # Fetch and store
    success = fetch_and_store_option_chain_history(
        underlying=UNDERLYING,
        num_strikes=NUM_STRIKES,
        option_type=OPTION_TYPE,
        resolution=RESOLUTION,
        days_back=DAYS_BACK,
        db_file=DB_FILE
    )
    
    if success:
        print("\n💡 Next steps:")
        print("   1. Check database: python check_db.py")
        print("   2. Query data: sqlite3 history.db")
        print(f"      SELECT COUNT(*) FROM historical_data WHERE underlying='{UNDERLYING}' AND option_type IS NOT NULL;")
        sys.exit(0)
    else:
        print("\n❌ Failed to fetch option chain history")
        sys.exit(1)


if __name__ == "__main__":
    main()
