"""Check option chain historical data in database."""
import sqlite3
from pathlib import Path

# Check history.db for symbol tracking
print("=" * 80)
print("Checking history.db for option chain symbols...")
print("=" * 80)

conn = sqlite3.connect('history.db')
cursor = conn.cursor()

# Get all tables
cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
tables = cursor.fetchall()
print(f"\nTables in history.db: {[t[0] for t in tables]}")

# Check symbol_mapping table for option symbols
cursor.execute("""
    SELECT symbol, db_filename 
    FROM symbol_mapping 
    WHERE symbol LIKE '%BANKNIFTY%' OR symbol LIKE '%NIFTY%'
    ORDER BY symbol
""")
option_symbols = cursor.fetchall()

print(f"\n✓ Found {len(option_symbols)} option symbols in symbol_mapping:")
for symbol, db_file in option_symbols[:10]:  # Show first 10
    print(f"  - {symbol} → {db_file}")

if len(option_symbols) > 10:
    print(f"  ... and {len(option_symbols) - 10} more")

conn.close()

# Check individual option chain databases
print("\n" + "=" * 80)
print("Checking option chain data in individual databases...")
print("=" * 80)

option_db_files = []
for symbol, db_file in option_symbols[:5]:  # Check first 5
    db_path = Path(db_file)
    if db_path.exists():
        option_db_files.append((symbol, db_path))
        
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()
        
        # Count records in historical_data
        cursor.execute("SELECT COUNT(*) FROM historical_data")
        count = cursor.fetchone()[0]
        
        # Get date range
        cursor.execute("SELECT MIN(datetime), MAX(datetime) FROM historical_data")
        date_range = cursor.fetchone()
        
        print(f"\n{symbol}:")
        print(f"  Database: {db_path.name}")
        print(f"  Records: {count:,}")
        print(f"  Date range: {date_range[0]} to {date_range[1]}")
        
        # Show sample data
        cursor.execute("SELECT datetime, open, high, low, close, volume FROM historical_data LIMIT 3")
        samples = cursor.fetchall()
        print(f"  Sample data:")
        for row in samples:
            print(f"    {row}")
        
        conn.close()
    else:
        print(f"\n{symbol}: Database not found at {db_file}")

print("\n" + "=" * 80)
print(f"Summary: {len(option_symbols)} option symbols tracked, {len(option_db_files)} databases checked")
print("=" * 80)
