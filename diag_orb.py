"""Diagnostic script to check ORB chart data alignment."""
import sqlite3
import pandas as pd
import json, re
from datetime import datetime

# 1. Check DB data range
print("=" * 60)
print("1. DB DATA RANGE")
print("=" * 60)
db = sqlite3.connect('apr2026/18apr26_BAJAJFINSV-EQ.db')
result = pd.read_sql("SELECT MIN(timestamp) as min_ts, MAX(timestamp) as max_ts, COUNT(*) as cnt FROM historical_data", db)
min_ts = int(result['min_ts'].iloc[0])
max_ts = int(result['max_ts'].iloc[0])
cnt = result['cnt'].iloc[0]
print(f"Historical data: {cnt} rows")
print(f"  Min timestamp: {min_ts} -> {pd.to_datetime(min_ts, unit='s', utc=True).tz_convert('Asia/Kolkata')}")
print(f"  Max timestamp: {max_ts} -> {pd.to_datetime(max_ts, unit='s', utc=True).tz_convert('Asia/Kolkata')}")

# Check unique dates
dates = pd.read_sql("SELECT DISTINCT date(timestamp, 'unixepoch', '+5 hours', '+30 minutes') as dt FROM historical_data ORDER BY dt", db)
print(f"  Unique dates: {len(dates)}")
print(f"  First date: {dates['dt'].iloc[0]}")
print(f"  Last date: {dates['dt'].iloc[-1]}")
# Show last 5 dates
print(f"  Last 5 dates: {dates['dt'].tail(5).tolist()}")

# Check for big gaps in dates
all_dates = pd.to_datetime(dates['dt'])
gaps = all_dates.diff().dt.days
big_gaps = gaps[gaps > 4]
if not big_gaps.empty:
    for idx in big_gaps.index:
        print(f"  GAP: {all_dates[idx-1].date()} -> {all_dates[idx].date()} ({int(gaps[idx])} days)")
db.close()

# 2. Run ORB strategy and check candles
print("\n" + "=" * 60)
print("2. ORB STRATEGY CANDLES")
print("=" * 60)
import sys
sys.path.insert(0, '.')
from algo_single import AppConfig, AlgoRunner, StrategyRegistry

config = AppConfig.from_xml('config.xml')
print(f"Strategy: {config.strategy_type}")
print(f"DB: {config.db_dir}/{config.db_file}")

runner = AlgoRunner({'symbol': config.symbol, 'instrument_type': config.instrument_type}, config)
data = runner._load_data()
print(f"\nLoaded data: {len(data)} rows")
print(f"  First: {data.index[0]}")
print(f"  Last: {data.index[-1]}")

# Check unique dates in loaded data
loaded_dates = data.index.date
unique_dates = sorted(set(loaded_dates))
print(f"  Unique dates: {len(unique_dates)}")
print(f"  Last 5 dates: {unique_dates[-5:]}")

# Check for duplicates in data index
dupes = data.index.duplicated()
if dupes.any():
    print(f"  WARNING: {dupes.sum()} duplicate timestamps in loaded data!")

# Now run the strategy
import os
if os.path.exists(runner.trade_journal.trades_csv):
    os.remove(runner.trade_journal.trades_csv)

warmup_rows = min(500, len(data))
warmup_data = data.iloc[:warmup_rows].copy()
warmup_data_reset = warmup_data.reset_index()
runner.strategy.initialize(warmup_data_reset, config)

# Process all records
runner._running = True
processed = 0
while runner._running:
    record = runner.data_state_manager.get_latest_record(data)
    if record is None:
        break
    runner._process_record(record, 'close')
    processed += 1

print(f"\nProcessed records: {processed}")

# Check strategy candles
candles_df = runner.strategy.candles_df
print(f"Strategy candles_df: {len(candles_df)} rows")
print(f"  First: {candles_df.index[0]}")
print(f"  Last: {candles_df.index[-1]}")

# Check for duplicate timestamps in candles
candle_dupes = candles_df.index.duplicated()
if candle_dupes.any():
    print(f"  WARNING: {candle_dupes.sum()} DUPLICATE timestamps in candles_df!")
    dup_times = candles_df.index[candle_dupes]
    print(f"  First 10 duplicate timestamps: {dup_times[:10].tolist()}")

# Check unique dates
candle_dates = candles_df.index.date
unique_candle_dates = sorted(set(candle_dates))
print(f"  Unique dates: {len(unique_candle_dates)}")
print(f"  Last 5 dates: {unique_candle_dates[-5:]}")

# 3. Simulate chart export to check alignment
print("\n" + "=" * 60)
print("3. CHART DATA ALIGNMENT")
print("=" * 60)
df_chart = candles_df.copy()
if hasattr(df_chart.index, 'tz') and df_chart.index.tz is not None:
    df_chart.index = df_chart.index.tz_convert('UTC')
else:
    df_chart.index = pd.to_datetime(df_chart.index.tz_localize(None), utc=True)

IST_OFFSET = 19800

# Prepare candles (same as TvChart._prepare_candles)
candles_json = []
for ts, row in df_chart.iterrows():
    try:
        unix_time = int(ts.timestamp()) + IST_OFFSET
        candles_json.append({
            'time': unix_time,
            'open': float(row['open']),
            'high': float(row['high']),
            'low': float(row['low']),
            'close': float(row['close']),
        })
    except Exception:
        continue

# Dedup
dedup = []
last_t = None
for c in candles_json:
    if c['time'] != last_t:
        dedup.append(c)
        last_t = c['time']

removed = len(candles_json) - len(dedup)
print(f"Candles before dedup: {len(candles_json)}")
print(f"Candles after dedup: {len(dedup)}")
print(f"Removed duplicates: {removed}")

if removed > 0:
    # Find which timestamps were duplicated
    from collections import Counter
    times = [c['time'] for c in candles_json]
    dup_counts = {t: c for t, c in Counter(times).items() if c > 1}
    print(f"  {len(dup_counts)} unique duplicate timestamps")
    # Show first 10
    for i, (t, c) in enumerate(sorted(dup_counts.items())[:10]):
        print(f"    {datetime.fromtimestamp(t - IST_OFFSET + 19800)}: {c} occurrences")

# Check RSI
from algo_single import Indicators
close = df_chart['close'].astype(float)
rsi = Indicators.rsi(close, 14)
rsi_valid = rsi.dropna()
print(f"\nRSI total: {len(rsi)}, valid (non-NaN): {len(rsi_valid)}")

# Simulate RSI series creation (same as _prepare_ema_series)
candle_len = len(dedup)
df_chart['rsi'] = rsi
rsi_series = []
for i, (_, row) in enumerate(df_chart.iterrows()):
    if i < candle_len and not pd.isna(row['rsi']):
        rsi_series.append({'time': dedup[i]['time'], 'value': float(row['rsi'])})

print(f"RSI series points: {len(rsi_series)}")
if rsi_series:
    first_rsi = rsi_series[0]
    last_rsi = rsi_series[-1]
    print(f"  RSI first: {datetime.fromtimestamp(first_rsi['time'] - IST_OFFSET + 19800)} val={first_rsi['value']:.2f}")
    print(f"  RSI last: {datetime.fromtimestamp(last_rsi['time'] - IST_OFFSET + 19800)} val={last_rsi['value']:.2f}")

last_candle = dedup[-1]
print(f"\nLast candle: {datetime.fromtimestamp(last_candle['time'] - IST_OFFSET + 19800)}")

# Check if RSI series aligns with candles end
if rsi_series:
    rsi_end_matches_candle_end = rsi_series[-1]['time'] == dedup[-1]['time']
    print(f"RSI end matches candle end: {rsi_end_matches_candle_end}")
    if not rsi_end_matches_candle_end:
        print(f"  RSI last time: {rsi_series[-1]['time']}")
        print(f"  Candle last time: {dedup[-1]['time']}")
        # Find how far off
        for j in range(len(dedup) - 1, -1, -1):
            if dedup[j]['time'] == rsi_series[-1]['time']:
                print(f"  RSI stops at candle index {j} of {len(dedup)-1} ({len(dedup)-1-j} candles short)")
                break

# 4. Check trades  
print("\n" + "=" * 60)
print("4. TRADES")
print("=" * 60)
trades = runner.trade_journal.trades
print(f"Completed trades for chart: {len(trades)}")
if trades:
    print(f"  First trade exit: {trades[0].get('exit_datetime')}")
    print(f"  Last trade exit: {trades[-1].get('exit_datetime')}")

print("\nDone.")
