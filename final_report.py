import sqlite3, glob, os, csv
from datetime import datetime

def fmt_date(v):
    try:
        fv = float(v)
        if fv > 1e9:
            return datetime.fromtimestamp(fv).strftime('%Y-%m-%d')
    except Exception:
        pass
    return str(v)[:10] if v else '-'

TABLES = ['historical_data', 'live_data']

db_files = sorted(glob.glob('apr2026/*.db'))

rows = []
for db in db_files:
    fname = os.path.basename(db)
    conn = sqlite3.connect(db)
    cur = conn.cursor()
    for table in TABLES:
        try:
            cur.execute(f'PRAGMA table_info({table})')
            cols = [r[1] for r in cur.fetchall()]
            if 'timestamp' not in cols:
                continue
            has_symbol = 'symbol' in cols
            if has_symbol:
                cur.execute(f'SELECT symbol, timestamp FROM "{table}"')
            else:
                cur.execute(f'SELECT NULL, timestamp FROM "{table}"')
            from collections import defaultdict
            agg = defaultdict(lambda: defaultdict(int))
            for sym, ts in cur.fetchall():
                agg[sym or '(unknown)'][fmt_date(ts)] += 1
            for sym in sorted(agg):
                for date in sorted(agg[sym]):
                    rows.append((fname, table, date, sym, agg[sym][date]))
        except Exception:
            pass
    conn.close()

# Print flat table
HDR = f"{'S.No':>5}  {'DB File':<32}  {'Table':<18}  {'Date':<12}  {'Symbol':<25}  {'Ticks':>7}"
SEP = '-' * len(HDR)
print(HDR)
print(SEP)
for i, (db, tbl, date, sym, ticks) in enumerate(rows, 1):
    print(f"{i:>5}  {db:<32}  {tbl:<18}  {date:<12}  {sym:<25}  {ticks:>7,}")
print(SEP)
print(f"{'TOTAL':>5}  {'':32}  {'':18}  {'':12}  {'':25}  {sum(r[4] for r in rows):>7,}")

# Save to CSV — name matches DB file prefix format e.g. 18apr26_Final_DB_Report.csv
from core.datetime_helper import DateTimeHelper as DTH
prefix = DTH.get_db_file_prefix()
csv_path = os.path.join('apr2026', f'{prefix}_Final_DB_Report.csv')
with open(csv_path, 'w', newline='') as f:
    writer = csv.writer(f)
    writer.writerow(['S.No', 'DB File', 'Table', 'Date', 'Symbol', 'Ticks'])
    for i, (db, tbl, date, sym, ticks) in enumerate(rows, 1):
        writer.writerow([i, db, tbl, date, sym, ticks])
    writer.writerow(['TOTAL', '', '', '', '', sum(r[4] for r in rows)])
print(f"\nCSV saved: {csv_path}  ({len(rows)} rows)")

