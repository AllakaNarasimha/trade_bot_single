import sqlite3, glob, os
from datetime import datetime

def fmt(v):
    try:
        fv = float(v)
        if fv > 1e9:
            return datetime.fromtimestamp(fv).strftime('%Y-%m-%d %H:%M:%S')
    except Exception:
        pass
    return str(v)[:19] if v else '-'

db_files = sorted(f for f in glob.glob('apr2026/*.db') if 'history' not in f)

print(f"{'DB File':<32} {'Symbol':<25} {'Rows':>6} {'LTP Min':>10} {'LTP Max':>10} {'First Time':<21} {'Last Time':<21}")
print('-' * 130)
for db in db_files:
    conn = sqlite3.connect(db)
    cur = conn.cursor()
    try:
        cur.execute(
            'SELECT symbol, COUNT(*), MIN(timestamp), MAX(timestamp), MIN(ltp), MAX(ltp) '
            'FROM live_data GROUP BY symbol'
        )
        rows = cur.fetchall()
        if not rows:
            print(f"{os.path.basename(db):<32} {'(empty)':<25}")
        else:
            for sym, cnt, ts_min, ts_max, ltp_min, ltp_max in rows:
                fname = os.path.basename(db)
                print(f"{fname:<32} {sym:<25} {cnt:>6} {ltp_min:>10.2f} {ltp_max:>10.2f} {fmt(ts_min):<21} {fmt(ts_max):<21}")
    except Exception as e:
        print(f"{os.path.basename(db):<32} ERROR: {e}")
    conn.close()
