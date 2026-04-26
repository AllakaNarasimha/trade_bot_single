import sqlite3, pandas as pd

db = sqlite3.connect('apr2026/19apr26_BAJAJFINSV-EQ.db')

# Check historical data details
hist = pd.read_sql('SELECT * FROM historical_data ORDER BY CAST(timestamp AS INTEGER) DESC LIMIT 5', db)
print("=== Last 5 historical rows ===")
for _, row in hist.iterrows():
    ts = pd.to_datetime(int(row['timestamp']), unit='s', utc=True).tz_convert('Asia/Kolkata')
    print(f"  {ts} | o={row.get('open','')} h={row.get('high','')} l={row.get('low','')} c={row.get('close','')} v={row.get('volume','')}")

# Check live data
live = pd.read_sql('SELECT * FROM live_data ORDER BY CAST(timestamp AS INTEGER) DESC LIMIT 10', db)
print("\n=== All/Last live rows ===")
for _, row in live.iterrows():
    ts = pd.to_datetime(int(row['timestamp']), unit='s', utc=True).tz_convert('Asia/Kolkata')
    print(f"  {ts} | {dict(row)}")

db.close()
