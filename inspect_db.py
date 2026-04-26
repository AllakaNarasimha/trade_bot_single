import sqlite3, pandas as pd

db = sqlite3.connect('apr2026/18apr26_BAJAJFINSV-EQ.db')
tables = pd.read_sql("SELECT name FROM sqlite_master WHERE type='table'", db)
print('Tables:', tables['name'].tolist())

for tbl in tables['name']:
    count = pd.read_sql(f'SELECT COUNT(*) as cnt FROM [{tbl}]', db)['cnt'][0]
    if count > 0:
        first = pd.read_sql(f'SELECT * FROM [{tbl}] LIMIT 1', db)
        last = pd.read_sql(f'SELECT * FROM [{tbl}] ORDER BY ROWID DESC LIMIT 1', db)
        print(f'\n{tbl}: {count} rows')
        print(f'  Cols: {list(first.columns)}')
        ts_col = [c for c in first.columns if 'time' in c.lower() or 'date' in c.lower() or 'ts' in c.lower()]
        if ts_col:
            for tc in ts_col:
                first_ts = first[tc].iloc[0]
                last_ts = last[tc].iloc[0]
                try:
                    first_dt = pd.to_datetime(first_ts, unit='s')
                    last_dt = pd.to_datetime(last_ts, unit='s')
                    print(f'  {tc}: {first_dt} -> {last_dt}')
                except:
                    print(f'  {tc}: {first_ts} -> {last_ts}')
db.close()
