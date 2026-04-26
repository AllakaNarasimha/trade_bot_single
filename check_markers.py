"""Diagnostic: check marker positions in latest HTML."""
import re, json, pandas as pd
from collections import Counter

html_path = r'D:\NS\output\BAJAJFINSV_orb_prices_5_tv.html'

with open(html_path, 'r', encoding='utf-8') as f:
    html = f.read()

# Find symbol_data JSON blob
m = re.search(r'const\s+symbol_data\s*=\s*', html)
if not m:
    m = re.search(r'"markers"\s*:\s*\[', html)
if not m:
    print('No markers found')
    exit()

json_start = html.index('{', m.end() if '{' in html[m.end():m.end()+5] else m.start())
depth = 0
for i in range(json_start, len(html)):
    if html[i] == '{': depth += 1
    elif html[i] == '}': depth -= 1
    if depth == 0:
        json_end = i + 1
        break

data_obj = json.loads(html[json_start:json_end])
if 'data' in data_obj and 'markers' in data_obj['data']:
    markers = data_obj['data']['markers']
elif 'markers' in data_obj:
    markers = data_obj['markers']
else:
    print('No markers in data_obj. Keys:', list(data_obj.keys()))
    exit()

# Also get trade_data for comparison
trade_data = data_obj.get('data', {}).get('trade_data', {})
candles = data_obj.get('data', {}).get('candles', [])
print(f'Total markers: {len(markers)}')
print()

# Group by time: how many markers per candle?
time_counts = Counter(mk['time'] for mk in markers)
multi = {t: c for t, c in time_counts.items() if c > 1}
print(f'Candles with >1 marker: {len(multi)} (out of {len(time_counts)} unique times)')
print()

# For candles with exactly 2 markers, show both
# Note: timestamps already include IST offset, so interpret as IST directly
doubles = [t for t, c in time_counts.items() if c == 2]
print(f'Candles with exactly 2 markers (first 5):')
for t in sorted(doubles)[:5]:
    ist = pd.to_datetime(t, unit='s')  # already IST-adjusted
    ms = [mk for mk in markers if mk['time'] == t]
    for mk in ms:
        print(f'  {ist}  shape={mk["shape"]:12s}  pos={mk["position"]:10s}  text={mk.get("text","")!r}')
    print()

# Hour distribution (timestamps are IST-adjusted)
hours = []
for mk in markers:
    t = pd.to_datetime(mk['time'], unit='s')  # already IST
    hours.append(t.hour)
dist = Counter(hours)
print('Hour distribution (IST):')
for h in sorted(dist):
    print(f'  {h:02d}:xx  {dist[h]} markers')

# Shape distribution
shapes = Counter(mk['shape'] for mk in markers)
print(f'\nShape distribution: {dict(shapes)}')

# Text distribution
texts = Counter(mk.get('text', '') for mk in markers)
entry_markers = [mk for mk in markers if mk.get('text', '') == 'E']
exit_markers = [mk for mk in markers if mk.get('text', '') != 'E' and mk.get('text', '') != '']
no_text = [mk for mk in markers if mk.get('text', '') == '']
print(f'Entry markers (text=E): {len(entry_markers)}')
print(f'Exit markers (text=PL): {len(exit_markers)}')
print(f'No-text markers: {len(no_text)}')

# Check: trade_data datetime format (IST vs UTC)
print('\n--- Trade data sample (first 5) ---')
for tid in sorted(trade_data.keys())[:5]:
    td_list = trade_data[tid]
    for td in td_list:
        print(f'  Trade {td.get("id")}: entry={td.get("entry_datetime")}  exit={td.get("exit_datetime")}  pl={td.get("pl")}')
