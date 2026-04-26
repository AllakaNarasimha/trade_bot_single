import sqlite3, pandas as pd
import glob, os
dbs = glob.glob('apr2026/*BAJAJFINSV*.db')
for db_path in sorted(dbs):
    db = sqlite3.connect(db_path)
    try:
        hist = pd.read_sql('SELECT MIN(CAST(timestamp AS INTEGER)) as min_ts, MAX(CAST(timestamp AS INTEGER)) as max_ts, COUNT(*) as cnt FROM historical_data', db)
        cnt = hist["cnt"].iloc[0]
        if cnt > 0:
            min_dt = pd.to_datetime(int(hist['min_ts'].iloc[0]), unit='s', utc=True).tz_convert('Asia/Kolkata')
            max_dt = pd.to_datetime(int(hist['max_ts'].iloc[0]), unit='s', utc=True).tz_convert('Asia/Kolkata')
            print(f'{os.path.basename(db_path)}: hist={cnt} rows, {min_dt} -> {max_dt}')
        else:
            print(f'{os.path.basename(db_path)}: hist=0 rows')
    except Exception as e:
        print(f'{os.path.basename(db_path)}: hist error: {e}')
    try:
        live = pd.read_sql('SELECT MIN(CAST(timestamp AS INTEGER)) as min_ts, MAX(CAST(timestamp AS INTEGER)) as max_ts, COUNT(*) as cnt FROM live_data', db)
        cnt = live["cnt"].iloc[0]
        if cnt > 0:
            min_dt = pd.to_datetime(int(live['min_ts'].iloc[0]), unit='s', utc=True).tz_convert('Asia/Kolkata')
            max_dt = pd.to_datetime(int(live['max_ts'].iloc[0]), unit='s', utc=True).tz_convert('Asia/Kolkata')
            print(f'  live={cnt} rows, {min_dt} -> {max_dt}')
        else:
            print(f'  live=0 rows')
    except Exception as e:
        print(f'  live error: {e}')
    db.close()
