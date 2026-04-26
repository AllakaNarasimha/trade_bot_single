import sqlite3, os, glob

base = os.path.join(os.path.dirname(__file__), 'apr2026')

# Find largest history db
dbs = sorted(glob.glob(os.path.join(base, '*history*.db')), key=os.path.getsize, reverse=True)

if not dbs:
    print('No history db found in apr2026. Files present:')
    for f in sorted(glob.glob(os.path.join(base, '*.db'))):
        print(f'  {os.path.basename(f)}  ({os.path.getsize(f)//1024//1024} MB)')
else:
    db_path = dbs[0]
    size_mb = os.path.getsize(db_path) / 1024 / 1024
    print(f'DB: {os.path.basename(db_path)}  ({size_mb:.1f} MB)\n')
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.execute("""
        SELECT symbol,
               COUNT(*) as rows,
               MIN(datetime(timestamp, 'unixepoch', 'localtime')) as earliest,
               MAX(datetime(timestamp, 'unixepoch', 'localtime')) as latest
        FROM historical_data
        GROUP BY symbol
        ORDER BY symbol
    """)
    rows = cur.fetchall()
    print(f"{'Symbol':<25} {'Rows':>8}  {'Earliest':<20} {'Latest':<20}  Months")
    print('-' * 90)
    total = 0
    for r in rows:
        from datetime import datetime
        try:
            e = datetime.strptime(r[2][:10], '%Y-%m-%d')
            l = datetime.strptime(r[3][:10], '%Y-%m-%d')
            months = round((l - e).days / 30.4, 1)
        except:
            months = '?'
        print(f"{r[0]:<25} {r[1]:>8}  {str(r[2]):<20} {str(r[3]):<20}  {months}")
        total += r[1]
    print('-' * 90)
    print(f"{'TOTAL':<25} {total:>8}")
    conn.close()
