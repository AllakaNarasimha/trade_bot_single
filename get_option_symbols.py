#!/usr/bin/env python3
"""
Script to find option contract symbols from Fyers NSE F&O master file.
Usage: python get_option_symbols.py NIFTY 2026-04-28
"""

import pandas as pd
import sys
from datetime import datetime
from typing import List, Dict

def get_option_symbols(underlying: str, expiry_date: str = None, strikes: int = 10) -> pd.DataFrame:
    """
    Get option contract symbols for a given underlying.
    
    Args:
        underlying: Underlying symbol (e.g., 'NIFTY', 'BANKNIFTY', 'RELIANCE')
        expiry_date: Expiry date in 'YYYY-MM-DD' format (optional, gets nearest if not provided)
        strikes: Number of strikes above/below ATM to fetch (default: 10)
        
    Returns:
        DataFrame with columns: [fyers_symbol, description, strike, option_type, expiry_timestamp]
    """
    
    # Read master file (no header in original CSV)
    master_file = "market_data/nse_fo.csv"
    
    try:
        df = pd.read_csv(
            master_file,
            header=None,
            names=[
                'fytoken', 'description', 'exchange', 'segment', 'tick_size',
                'unknown1', 'trading_hours', 'last_update', 'expiry_timestamp',
                'fyers_symbol', 'unknown2', 'unknown3', 'script_id',
                'underlying', 'underlying_id', 'strike', 'option_type',
                'isin', 'unknown4', 'unknown5', 'unknown6'
            ]
        )
        
        # Filter for the underlying symbol
        df_filtered = df[df['underlying'].str.upper() == underlying.upper()].copy()
        
        if df_filtered.empty:
            print(f"❌ No contracts found for {underlying}")
            print(f"\nAvailable underlyings in master file:")
            available = df['underlying'].dropna().unique()
            print(", ".join(sorted(available[:20])))
            return pd.DataFrame()
        
        # Filter for options only (CE/PE)
        df_options = df_filtered[df_filtered['option_type'].isin(['CE', 'PE'])].copy()
        
        if expiry_date:
            # Convert expiry_date to timestamp for comparison
            expiry_dt = datetime.strptime(expiry_date, '%Y-%m-%d')
            expiry_ts = int(expiry_dt.timestamp())
            
            # Filter by expiry (allow ±1 day tolerance for timezone differences)
            df_options = df_options[
                abs(df_options['expiry_timestamp'] - expiry_ts) < 86400
            ]
        else:
            # Get nearest expiry
            current_ts = int(datetime.now().timestamp())
            df_options = df_options[df_options['expiry_timestamp'] >= current_ts]
            if not df_options.empty:
                nearest_expiry = df_options['expiry_timestamp'].min()
                df_options = df_options[df_options['expiry_timestamp'] == nearest_expiry]
        
        if df_options.empty:
            print(f"❌ No options found for {underlying} on {expiry_date}")
            return pd.DataFrame()
        
        # Sort by strike price
        df_options = df_options.sort_values('strike')
        
        # Select relevant columns
        result = df_options[[
            'fyers_symbol', 'description', 'strike', 'option_type', 
            'expiry_timestamp', 'tick_size'
        ]].copy()
        
        # Convert timestamp to readable date
        result['expiry_date'] = pd.to_datetime(result['expiry_timestamp'], unit='s')
        
        return result
    
    except FileNotFoundError:
        print(f"❌ Master file not found: {master_file}")
        print("Please ensure the file exists in market_data/ folder")
        return pd.DataFrame()
    except Exception as e:
        print(f"❌ Error reading master file: {e}")
        return pd.DataFrame()


def print_symbols(df: pd.DataFrame, strikes: int = 10):
    """Print option symbols in a formatted way."""
    
    if df.empty:
        return
    
    # Get middle strikes (around ATM)
    total = len(df)
    strikes_per_type = total // 2  # Assuming equal CE/PE
    
    ce_contracts = df[df['option_type'] == 'CE'].head(strikes)
    pe_contracts = df[df['option_type'] == 'PE'].head(strikes)
    
    expiry = df.iloc[0]['expiry_date'].strftime('%Y-%m-%d')
    underlying = df.iloc[0]['description'].split()[0]
    
    print(f"\n{'='*80}")
    print(f"Option Contracts for {underlying} | Expiry: {expiry}")
    print(f"{'='*80}")
    print(f"\n{'CALL OPTIONS (CE)':^80}")
    print(f"{'-'*80}")
    print(f"{'Strike':<12} {'Fyers Symbol':<40} {'Description':<28}")
    print(f"{'-'*80}")
    
    for _, row in ce_contracts.iterrows():
        print(f"{row['strike']:<12.1f} {row['fyers_symbol']:<40} {row['description'][:28]:<28}")
    
    print(f"\n{'PUT OPTIONS (PE)':^80}")
    print(f"{'-'*80}")
    print(f"{'Strike':<12} {'Fyers Symbol':<40} {'Description':<28}")
    print(f"{'-'*80}")
    
    for _, row in pe_contracts.iterrows():
        print(f"{row['strike']:<12.1f} {row['fyers_symbol']:<40} {row['description'][:28]:<28}")
    
    print(f"\n{'='*80}")
    print(f"Total contracts found: {len(df)} ({len(ce_contracts)} CE + {len(pe_contracts)} PE)")
    print(f"{'='*80}\n")


def save_to_csv(df: pd.DataFrame, filename: str = "option_contracts.csv"):
    """Save symbols to CSV file."""
    if not df.empty:
        df.to_csv(filename, index=False)
        print(f"✅ Saved {len(df)} contracts to {filename}")


if __name__ == "__main__":
    # Parse command line arguments
    if len(sys.argv) < 2:
        print("Usage: python get_option_symbols.py <UNDERLYING> [EXPIRY_DATE] [STRIKES]")
        print("\nExamples:")
        print("  python get_option_symbols.py NIFTY")
        print("  python get_option_symbols.py BANKNIFTY 2026-04-28")
        print("  python get_option_symbols.py RELIANCE 2026-04-24 15")
        sys.exit(1)
    
    underlying = sys.argv[1]
    expiry_date = sys.argv[2] if len(sys.argv) > 2 else None
    strikes = int(sys.argv[3]) if len(sys.argv) > 3 else 10
    
    # Get option symbols
    df = get_option_symbols(underlying, expiry_date, strikes)
    
    if not df.empty:
        # Print formatted output
        print_symbols(df, strikes)
        
        # Optionally save to CSV
        save_choice = input("Save to CSV? (y/n): ").strip().lower()
        if save_choice == 'y':
            filename = f"{underlying.lower()}_options_{datetime.now().strftime('%Y%m%d')}.csv"
            save_to_csv(df, filename)
