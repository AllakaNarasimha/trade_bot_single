"""TvChart — HTML-template-based TradingView Lightweight Charts exporter.

Reads tv_chart_template.html / tv_placeholder.html, injects OHLCV + indicator +
marker + trade JSON, and writes a self-contained HTML file that renders the chart
in any browser.

The data contract (``__SYMBOL_DATA__`` JSON) is the same shape an Angular front-end
would consume, so migrating later only means swapping the template layer.
"""

import json
import logging
import os
import shutil
import subprocess
import threading
import traceback
import webbrowser
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

# IST offset in seconds (5 h 30 m) — applied to UTC epoch so Lightweight Charts
# displays candles at IST wall-clock times without requiring a TZ-aware chart lib.
_IST_OFFSET = 19800
_IST_TZ = timezone(timedelta(hours=5, minutes=30))


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def _snap_to_candle(dt_val, df_index, idx_tz):
    """Normalise *dt_val* to the nearest preceding candle in *df_index*."""
    ts_key = pd.to_datetime(dt_val)
    if idx_tz is not None:
        if ts_key.tz is None:
            ts_key = ts_key.tz_localize(idx_tz)
        else:
            ts_key = ts_key.tz_convert(idx_tz)
    pos = df_index.searchsorted(ts_key, side='right') - 1
    pos = max(0, min(pos, len(df_index) - 1))
    return df_index[pos]


def _get_unix_time(dt_val, df, ts_time_map):
    """Return the chart-epoch for *dt_val* snapped to the nearest candle."""
    try:
        matched = _snap_to_candle(dt_val, df.index, df.index.tz)
        return ts_time_map.get(pd.to_datetime(matched))
    except Exception:
        return None


def _build_ts_time_map(df, candles_json):
    """Map every DataFrame index timestamp to its chart-epoch counterpart."""
    return {pd.to_datetime(ts): c['time'] for ts, c in zip(df.index, candles_json)}


def _to_ist_str(dt_val):
    if dt_val is None:
        return None
    ts = pd.to_datetime(dt_val)
    if ts.tzinfo is not None:
        ts = ts.tz_convert(_IST_TZ)
    return ts.strftime('%Y-%m-%d %H:%M:%S')


# ---------------------------------------------------------------------------
# Data preparation helpers (pure functions — easy to unit-test)
# ---------------------------------------------------------------------------

def prepare_candles(df):
    """Convert a DatetimeIndex OHLCV DataFrame into sorted, de-duped candle dicts."""
    candles = []
    for ts, row in df.iterrows():
        try:
            candles.append({
                'time': int(ts.timestamp()) + _IST_OFFSET,
                'open': float(row['open']),
                'high': float(row['high']),
                'low': float(row['low']),
                'close': float(row['close']),
                'volume': int(row.get('volume', 0)),
            })
        except Exception:
            continue
    candles.sort(key=lambda x: x['time'])
    dedup, last_t = [], None
    for c in candles:
        if c['time'] != last_t:
            dedup.append(c)
            last_t = c['time']
    return dedup


def prepare_indicator_series(df, col, candles_json, include_whitespace=False):
    """Extract a single indicator column as [{time, value}] aligned to *candles_json*.

    When *include_whitespace* is True, NaN rows emit ``{time: ...}`` without a
    ``value`` key (lightweight-charts "whitespace" data).  This keeps the data
    point count identical to *candles_json* so that two charts sharing the same
    time axis have aligned logical indices — critical for multi-panel sync.
    """
    n = len(candles_json)
    result = []
    for i, (_, row) in enumerate(df.iterrows()):
        if i >= n:
            break
        if pd.isna(row[col]):
            if include_whitespace:
                result.append({'time': candles_json[i]['time']})
        else:
            result.append({'time': candles_json[i]['time'], 'value': float(row[col])})
    return result


def remap_timestamps_sequential(candles_json, indicators, rsi_series, cum_pl,
                                 markers, trade_data, pivot_lines):
    """Replace real timestamps with gapless sequential ones (300 s apart).

    Returns ``(time_labels, real_to_seq)`` where:
    * *time_labels* — ``{seq_epoch: "DD/MM HH:MM"}`` for JS tick formatter.
    * *real_to_seq* — ``{real_epoch: seq_epoch}`` for trade-click navigation.
    All input lists/dicts are **mutated in place**.
    """
    if not candles_json:
        return {}, {}

    # Build mapping: real_time -> sequential_time
    base = candles_json[0]['time']          # keep the first timestamp as-is
    real_to_seq = {}
    for i, c in enumerate(candles_json):
        seq_t = base + i * 300
        real_to_seq[c['time']] = seq_t
        c['time'] = seq_t

    # Build label lookup for JS (seq_time -> "DD/MM HH:MM")
    from datetime import datetime as _dt, timezone as _tz
    time_labels = {}
    for real_t, seq_t in real_to_seq.items():
        utc_dt = _dt.fromtimestamp(real_t, tz=_tz.utc)      # IST offset already baked in
        time_labels[seq_t] = utc_dt.strftime('%d/%m %H:%M')

    # Remap indicators
    for ind in indicators:
        for pt in ind['data']:
            if pt['time'] in real_to_seq:
                pt['time'] = real_to_seq[pt['time']]

    # Remap RSI
    for pt in rsi_series:
        if pt['time'] in real_to_seq:
            pt['time'] = real_to_seq[pt['time']]

    # Remap cum_pl
    for pt in cum_pl:
        if pt['time'] in real_to_seq:
            pt['time'] = real_to_seq[pt['time']]

    # Remap markers
    for m in markers:
        if m['time'] in real_to_seq:
            m['time'] = real_to_seq[m['time']]

    # Remap trade_data keys
    new_td = {}
    for key, val in list(trade_data.items()):
        int_key = int(key)
        new_key = str(real_to_seq.get(int_key, int_key))
        new_td[new_key] = val
    trade_data.clear()
    trade_data.update(new_td)

    # Remap pivot lines
    for line in pivot_lines:
        s = line['start'] + _IST_OFFSET    # pivot uses raw UTC epoch; add offset to match
        e = line['end'] + _IST_OFFSET
        line['start'] = real_to_seq.get(s, line['start'])
        line['end'] = real_to_seq.get(e, line['end'])

    return time_labels, real_to_seq


def prepare_supertrend_series(df, candles_json):
    """Split Supertrend into bullish / bearish segment series."""
    n = len(candles_json)
    bull, bear = [], []
    prev_dir = None
    for i, (_, row) in enumerate(df.iterrows()):
        if i >= n:
            break
        if pd.isna(row.get('supertrend', np.nan)):
            continue
        t = candles_json[i]['time']
        v = float(row['supertrend'])
        cur_dir = row.get('st_direction', 1)
        if prev_dir is not None and cur_dir != prev_dir:
            bull.append({'time': t, 'value': v})
            bear.append({'time': t, 'value': v})
        if cur_dir == 1:
            bull.append({'time': t, 'value': v})
        else:
            bear.append({'time': t, 'value': v})
        prev_dir = cur_dir
    return bull, bear


def prepare_pivot_lines(df, candles_json):
    lines = []
    if 'pivot_time' in df.columns:
        _collect_lines(df, lines, 'pivot_time', 'pivot_high', 'pivot_low', '#1900FF', 1)
    if 'orb_time' in df.columns:
        _collect_lines(df, lines, 'orb_time', 'range_high', 'range_low', '#2BFF0057', 0)
    return lines


def _collect_lines(df, pivot_lines, time_col, high_col, low_col, color, style):
    pivots = df[[time_col, high_col, low_col, 'pivot_direction']].copy()
    pivots = pivots.dropna(subset=[time_col])
    if pivots.empty:
        return
    pivots[time_col] = pd.to_datetime(pivots[time_col], utc=True)
    grouped = []
    for ptime, grp in pivots.groupby(time_col, sort=False):
        start_idx = grp.index[0]
        high = grp[high_col].iloc[0] if high_col in grp else None
        low = grp[low_col].iloc[0] if low_col in grp else None
        direction = grp['pivot_direction'].iloc[0] if 'pivot_direction' in grp else None
        grouped.append((ptime, start_idx, high, low, direction))
    grouped.sort(key=lambda x: x[1])
    for ptime, start_idx, high, low, direction in grouped:
        segment = pivots[pivots[time_col] == ptime].index
        if len(segment) == 0:
            continue
        try:
            s_unix = int(start_idx.timestamp())
            e_unix = int(segment[-1].timestamp())
        except Exception:
            continue
        if high is not None and not pd.isna(high):
            pivot_lines.append({'start': s_unix, 'end': e_unix, 'value': float(high), 'color': color, 'line_style': style})
        if low is not None and not pd.isna(low):
            pivot_lines.append({'start': s_unix, 'end': e_unix, 'value': float(low), 'color': color, 'line_style': style})


def prepare_markers(df, completed_trades, candles_json, cfg, pl_max_abs):
    """Build chart markers from signals + completed trades. Returns (markers, updated_pl_max_abs)."""
    markers = []
    tv_pl_multiline = getattr(cfg, 'tv_pl_multiline', False)
    tv_pl_color_scale = getattr(cfg, 'tv_pl_color_scale', True)
    padding_lines = int(getattr(cfg, 'tv_pl_padding', 0))
    ts_map = _build_ts_time_map(df, candles_json)

    # Build exit P&L lookup
    exit_pl_map = {}
    if completed_trades:
        idx = df.index
        idx_tz = idx.tz
        for tr in completed_trades:
            exit_dt = tr.get('exit_datetime') or tr.get('entry_datetime')
            if exit_dt is None:
                continue
            snapped = _snap_to_candle(exit_dt, idx, idx_tz)
            pl_val = float(tr.get('pl', 0))
            pl_text = f"+{pl_val:.1f}" if pl_val >= 0 else f"{pl_val:.1f}"
            direction = tr.get('position_type', '')[:1].upper()
            exit_pl_map.setdefault(snapped, []).append((direction, pl_val, pl_text))
            if abs(pl_val) > pl_max_abs:
                pl_max_abs = abs(pl_val)

    # Signal-based markers
    for idx_ts, row in df.iterrows():
        sig = row.get('signal')
        if sig not in ('buy', 'sell'):
            continue
        t_unix = _get_unix_time(idx_ts, df, ts_map)
        if t_unix is None:
            continue
        pl_list = exit_pl_map.get(pd.to_datetime(idx_ts))
        text_field = ''
        if pl_list:
            if tv_pl_multiline:
                text_field = "\n".join(f"{d}:{txt}" for (d, _, txt) in pl_list)
            else:
                total_pl = sum(v for (_, v, _) in pl_list)
                agg_txt = f"+{total_pl:.1f}" if total_pl >= 0 else f"{total_pl:.1f}"
                if len(pl_list) == 1:
                    d, v, single_txt = pl_list[0]
                    agg_txt = f"{d}:{agg_txt}"
                text_field = agg_txt
        pos = 'belowBar' if sig == 'buy' else 'aboveBar'
        base_color = '#26a69a' if sig == 'buy' else '#ef5350'
        color = base_color
        if text_field and tv_pl_color_scale and pl_list:
            magnitude = (max(abs(v) for (_, v, _) in pl_list) if tv_pl_multiline
                         else abs(sum(v for (_, v, _) in pl_list)))
            norm = min(1.0, magnitude / max(pl_max_abs, 1e-9))
            alpha = 0.35 + 0.55 * norm
            color = ('rgba(38,166,154,' if sig == 'buy' else 'rgba(239,83,80,') + f"{alpha:.2f})"
        if text_field and padding_lines > 0:
            pad = "\n" * padding_lines
            text_field = (pad + text_field) if pos == 'aboveBar' else (text_field + pad)
        markers.append({
            'time': t_unix, 'position': pos, 'color': color,
            'shape': 'arrowUp' if sig == 'buy' else 'arrowDown', 'text': text_field,
        })

    # Trade entry/exit markers
    if completed_trades:
        for tr in completed_trades:
            entry_dt = tr.get('entry_datetime')
            exit_dt = tr.get('exit_datetime')
            pos_type = (tr.get('position_type') or '').lower()
            try:
                pl_val = float(tr.get('pl', 0) or 0)
            except Exception:
                pl_val = 0.0
            if abs(pl_val) > pl_max_abs:
                pl_max_abs = abs(pl_val)
            e_unix = _get_unix_time(entry_dt, df, ts_map) if entry_dt else None
            x_unix = _get_unix_time(exit_dt, df, ts_map) if exit_dt else None
            is_long = 'long' in pos_type

            if e_unix is not None and x_unix is not None and e_unix == x_unix:
                mag = min(1.0, abs(pl_val) / max(pl_max_abs, 1e-9)) if pl_max_abs > 0 else 0.0
                alpha = 0.35 + 0.55 * mag
                base = 'rgba(38,166,154,' if pl_val >= 0 else 'rgba(239,83,80,'
                markers.append({
                    'time': x_unix,
                    'position': 'aboveBar' if is_long else 'belowBar',
                    'color': base + f"{alpha:.2f})",
                    'shape': 'arrowDown' if is_long else 'arrowUp',
                    'text': f"E {pl_val:+.1f}",
                })
                continue
            if e_unix is not None:
                entry_color = 'rgba(38,166,154,0.55)' if is_long else 'rgba(239,83,80,0.55)'
                markers.append({
                    'time': e_unix,
                    'position': 'belowBar' if is_long else 'aboveBar',
                    'color': entry_color,
                    'shape': 'arrowUp' if is_long else 'arrowDown',
                    'text': 'E',
                })
            if x_unix is not None:
                mag = min(1.0, abs(pl_val) / max(pl_max_abs, 1e-9)) if pl_max_abs > 0 else 0.0
                alpha = 0.35 + 0.55 * mag
                base = 'rgba(38,166,154,' if pl_val >= 0 else 'rgba(239,83,80,'
                markers.append({
                    'time': x_unix,
                    'position': 'aboveBar' if is_long else 'belowBar',
                    'color': base + f"{alpha:.2f})",
                    'shape': 'arrowDown' if is_long else 'arrowUp',
                    'text': f"{pl_val:+.1f}",
                })
    return markers, pl_max_abs


def prepare_trade_data(completed_trades, df, candles_json, cfg):
    """Build {unix_time_str: [trade_info]} dict for crosshair tooltip."""
    trade_data = {}
    ts_map = _build_ts_time_map(df, candles_json)

    def _map_dt(dt_val):
        return _get_unix_time(dt_val, df, ts_map)

    for idx, tr in enumerate(completed_trades, start=1):
        entry_dt = tr.get('entry_datetime')
        exit_dt = tr.get('exit_datetime')
        pl_val = tr.get('pl')
        try:
            pl_num = float(pl_val) if pl_val is not None else 'N/A'
        except Exception:
            pl_num = 'N/A'

        trade_info = {
            'id': idx,
            'position_type': tr.get('position_type', 'Unknown'),
            'symbol': tr.get('option_symbol'),
            'entry_datetime': _to_ist_str(entry_dt),
            'exit_datetime': _to_ist_str(exit_dt),
            'stop_loss': str(tr.get('stop_loss')) if tr.get('stop_loss') else None,
            'entry_price': float(tr['entry_price']) if tr.get('entry_price') is not None else 'N/A',
            'exit_price': float(tr['exit_price']) if tr.get('exit_price') is not None else None,
            'entry_option_price': float(tr['entry_option_price']) if tr.get('entry_option_price') is not None else None,
            'exit_option_price': float(tr['exit_option_price']) if tr.get('exit_option_price') is not None else None,
            'pl': pl_num,
        }
        if entry_dt:
            e_unix = _map_dt(entry_dt)
            if e_unix is not None:
                trade_data.setdefault(str(e_unix), []).append(trade_info)
        if exit_dt:
            x_unix = _map_dt(exit_dt)
            if x_unix is not None:
                trade_data.setdefault(str(x_unix), []).append(trade_info)

    if getattr(cfg, 'tv_debug', False):
        try:
            logger.debug("Prepared trade data: %s", json.dumps(trade_data, indent=2))
        except Exception:
            pass
    return trade_data


def prepare_cum_pl(completed_trades, df, candles_json, cfg):
    """Build cumulative P&L series aligned to candle timestamps."""
    if not getattr(cfg, 'show_pl_line', True) or not completed_trades:
        return []
    closed = [t for t in completed_trades if t.get('exit_datetime') is not None]
    closed_sorted = sorted(closed, key=lambda t: pd.to_datetime(t.get('exit_datetime')))
    running = 0.0
    pl_map = {}
    idx = df.index
    for t in closed_sorted:
        exit_dt = pd.to_datetime(t.get('exit_datetime'))
        if idx.tz is not None:
            if exit_dt.tz is None:
                exit_dt = exit_dt.tz_localize(idx.tz)
            else:
                exit_dt = exit_dt.tz_convert(idx.tz)
        running += float(t.get('pl', 0))
        pos = idx.searchsorted(exit_dt, side='right') - 1
        if pos >= 0:
            pl_map[idx[pos]] = running
    ff_val = 0.0
    series = []
    for ts in idx:
        if ts in pl_map:
            ff_val = pl_map[ts]
        series.append({'time': int(ts.timestamp()) + _IST_OFFSET, 'value': float(ff_val)})
    return series


# ---------------------------------------------------------------------------
# Indicator computation (delegates to the Indicators class in algo_single)
# ---------------------------------------------------------------------------

def compute_indicators(df, cfg, Indicators):
    """Compute indicator columns on *df* in-place based on *cfg.additional_indicators*.

    Returns ``None``; mutates *df* by adding EMA / Supertrend / RSI columns.
    *Indicators* is the vectorised helper class from algo_single.
    """
    if cfg.additional_indicators:
        for ind in cfg.additional_indicators:
            name = ind['name']
            params = ind['params']
            if name == 'EMA' and ind['type'] == 'multi_indicator':
                for param in params:
                    period = param['period']
                    df[f'ema{period}'] = Indicators.ema(df['close'].astype(float), period)
            elif name == 'SUPERTREND':
                if 'supertrend' not in df.columns or df['supertrend'].isna().all():
                    if ind['type'] == 'multi_indicator' and params:
                        p = params[0]
                        st_period = int(p.get('period', 10))
                        st_mult = float(p.get('multiplier', 3.0))
                    else:
                        st_period, st_mult = 10, 3.0
                    h, l, c = df['high'].astype(float), df['low'].astype(float), df['close'].astype(float)
                    st, direction = Indicators.supertrend(h, l, c, st_period, st_mult)
                    df['supertrend'] = st
                    df['st_direction'] = direction
            elif name == 'RSI':
                if 'rsi' not in df.columns or df['rsi'].isna().all():
                    rsi_period = 14
                    if ind['type'] == 'multi_indicator' and params:
                        rsi_period = int(params[0].get('period', 14))
                    df['rsi'] = Indicators.rsi(df['close'].astype(float), rsi_period)
    else:
        if 'ema5' not in df.columns or df['ema5'].isna().all():
            df['ema5'] = Indicators.ema(df['close'].astype(float), 5)
        if 'ema20' not in df.columns or df['ema20'].isna().all():
            df['ema20'] = Indicators.ema(df['close'].astype(float), 20)


def build_indicator_series_list(df, candles_json, cfg):
    """Return the ``indicators`` list injected into __SYMBOL_DATA__ JSON.

    Also returns ``(rsi_series, rsi_config)`` for the separate RSI panel.
    """
    indicators = []
    rsi_series: list = []
    rsi_config: dict = {}

    if cfg.additional_indicators:
        for ind in cfg.additional_indicators:
            name = ind['name']
            params = ind['params']
            if name == 'EMA' and ind['type'] == 'multi_indicator':
                for param in params:
                    period = param['period']
                    color = param['color']
                    series = prepare_indicator_series(df, f'ema{period}', candles_json)
                    indicators.append({
                        'name': f'EMA{period}', 'color': color,
                        'lineWidth': 1, 'priceLineVisible': False, 'data': series,
                    })
            elif name == 'SUPERTREND':
                if 'supertrend' in df.columns and not df['supertrend'].isna().all():
                    bull, bear = prepare_supertrend_series(df, candles_json)
                    color_bull, color_bear = 'lime', 'red'
                    if ind['type'] == 'multi_indicator' and params:
                        color_bull = params[0].get('color', 'lime')
                        color_bear = params[0].get('bear_color', 'red')
                    indicators.append({'name': 'ST-Bull', 'color': color_bull, 'lineWidth': 2, 'priceLineVisible': False, 'data': bull})
                    indicators.append({'name': 'ST-Bear', 'color': color_bear, 'lineWidth': 2, 'priceLineVisible': False, 'data': bear})
            elif name == 'RSI':
                if 'rsi' in df.columns and not df['rsi'].isna().all():
                    rsi_series = prepare_indicator_series(df, 'rsi', candles_json)
                    color = 'purple'
                    overbought, oversold = 60, 40
                    if ind['type'] == 'multi_indicator' and params:
                        color = params[0].get('color', 'purple')
                        overbought = params[0].get('overbought', 60)
                        oversold = params[0].get('oversold', 40)
                    rsi_config = {'color': color, 'overbought': overbought, 'oversold': oversold}
    else:
        ema5 = prepare_indicator_series(df, 'ema5', candles_json)
        ema20 = prepare_indicator_series(df, 'ema20', candles_json)
        indicators = [
            {'name': 'EMA5', 'color': 'yellow', 'lineWidth': 1, 'priceLineVisible': False, 'data': ema5},
            {'name': 'EMA20', 'color': 'cyan', 'lineWidth': 1, 'priceLineVisible': False, 'data': ema20},
        ]

    return indicators, rsi_series, rsi_config


# ---------------------------------------------------------------------------
# HTML template rendering
# ---------------------------------------------------------------------------

def apply_template_replacements(html, final, candles_json, indicators, markers,
                                cum_pl, pivot_lines, trade_data, symbol, cfg,
                                rsi_series=None, rsi_config=None, time_labels=None,
                                real_to_seq=None):
    """Inject all data + config into the HTML template string."""
    separate_pl = getattr(cfg, 'tv_pl_separate_panel', False)
    has_rsi = bool(rsi_series)

    if separate_pl:
        html = (html.replace('%PLDIV%', "<div id='plpanel'></div>")
                    .replace('%CHARTFLEX%', '3')
                    .replace('%PLFLEX%', '1'))
    else:
        html = (html.replace('%PLDIV%', '')
                    .replace('%CHARTFLEX%', '1')
                    .replace('%PLFLEX%', '0'))

    # Auto-refresh meta tag
    if not final and getattr(cfg, 'tv_refresh_seconds', 0) > 0:
        tag = f"<meta http-equiv='refresh' content='{cfg.tv_refresh_seconds}'>"
        if '<head>' in html:
            html = html.replace('<head>', '<head>\n' + tag)

    # Strip refresh on final export
    if final:
        no_refresh = (
            "<script>\n(function(){\n  try{\n"
            "    var metas = document.querySelectorAll('meta[http-equiv=\"refresh\"]');\n"
            "    metas.forEach(function(m){ if(m && m.parentNode) m.parentNode.removeChild(m); });\n"
            "    if(window.__tv_auto_refresh_interval_ids && Array.isArray(window.__tv_auto_refresh_interval_ids)) {\n"
            "      window.__tv_auto_refresh_interval_ids.forEach(function(id){ try{ clearInterval(id); }catch(e){} });\n"
            "    }\n"
            "    try{ window.location.reload = function(){ /* disabled by final export */ }; }catch(e){}\n"
            "  }catch(e){}\n})();\n</script>"
        )
        if '</body></html>' in html:
            html = html.replace('</body></html>', no_refresh + '\n</body></html>')

    # Main data object
    data_obj = {
        'symbol_name': symbol,
        'data': {
            'candles': candles_json,
            'indicators': indicators,
            'markers': markers,
            'cum_pl': cum_pl,
            'trade_data': trade_data,
        },
    }

    # Time-label lookup for sequential-timestamp formatter
    time_labels_js = ''
    if time_labels:
        time_labels_js = f"const _tl={json.dumps(time_labels, separators=(',',':'))};\n"
        if real_to_seq:
            time_labels_js += f"const _r2s={json.dumps(real_to_seq, separators=(',',':'))};\n"

    html = (html
            .replace('__SYMBOL_DATA__', json.dumps(data_obj))
            .replace('__TIME_LABELS__', time_labels_js)
            .replace('__PL_HOVER__', 'true' if getattr(cfg, 'pl_line_hover_only', False) else 'false')
            .replace('__VOL_RATIO__', str(getattr(cfg, 'tv_volume_ratio', 0.25)))
            .replace('%SEPARATE_PL%', 'true' if separate_pl else 'false'))

    # Pivot lines injection
    pivot_js = (
        f"\n// Multi-pivot overlay injection\nconst pivotLines={json.dumps(pivot_lines)};\n"
        "if(pivotLines && pivotLines.length){\n"
        "  try {\n"
        "    for(const line of pivotLines){\n"
        "      const s = chart.addLineSeries({color:line.color,lineWidth:1,lineStyle:line.line_style,"
        "lastValueVisible:false,priceLineVisible:false,crosshairMarkerVisible:false});\n"
        "      s.setData([{time:line.start,value:line.value},{time:line.end,value:line.value}]);\n"
        "    }\n"
        "  } catch(e){ console.warn('Pivot lines injection failed', e); }\n"
        "}\n"
    )

    # RSI overlay on main chart (bottom 30%)
    rsi_js = ''
    if rsi_series:
        rc = rsi_config or {}
        rsi_color = rc.get('color', 'purple')
        rsi_ob = rc.get('overbought', 60)
        rsi_os = rc.get('oversold', 40)
        rsi_js = (
            f"\n// RSI overlay on main chart\nconst rsiData = {json.dumps(rsi_series)};\n"
            f"if(rsiData.length > 0) {{\n"
            f"  chart.applyOptions({{ leftPriceScale:{{ visible:false, scaleMargins:{{ top:0.82, bottom:0.02 }} }} }});\n"
            f"  // Visual separator between candles and RSI zone\n"
            f"  var _sep = chart.addLineSeries({{ color:'#30363d', lineWidth:1, lineStyle:0, priceLineVisible:false, lastValueVisible:false, crosshairMarkerVisible:false, priceScaleId:'' }});\n"
            f"  _sep.setData(rsiData.map(function(d){{ return {{time:d.time, value:0}}; }}));\n"
            f"  _sep.priceScale().applyOptions({{ scaleMargins:{{ top:0.78, bottom:0.22 }}, borderVisible:false }});\n"
            f"  const rsiSeries = chart.addLineSeries({{ color:'{rsi_color}', lineWidth:1.5, priceLineVisible:false, priceScaleId:'left', lastValueVisible:true }});\n"
            f"  rsiSeries.setData(rsiData);\n"
            f"  const _rsiOB = rsiSeries.createPriceLine({{ price:{rsi_ob}, color:'rgba(239,83,80,0.4)', lineWidth:1, lineStyle:2, axisLabelVisible:true, title:'OB' }});\n"
            f"  const _rsiOS = rsiSeries.createPriceLine({{ price:{rsi_os}, color:'rgba(38,166,154,0.4)', lineWidth:1, lineStyle:2, axisLabelVisible:true, title:'OS' }});\n"
            f"  const _rsiMid = rsiSeries.createPriceLine({{ price:50, color:'rgba(150,150,150,0.25)', lineWidth:1, lineStyle:2, axisLabelVisible:false }});\n"
            # RSI toggle checkbox in indicator dropdown
            f"  (function() {{\n"
            f"    var cd = document.getElementById('ind-popup');\n"
            f"    var ct = document.createElement('div'); ct.className='ind-item';\n"
            f"    var cb = document.createElement('input'); cb.type='checkbox'; cb.checked=true; cb.id='toggle-rsi';\n"
            f"    cb.addEventListener('change', function() {{\n"
            f"      rsiSeries.applyOptions({{ visible: cb.checked }});\n"
            f"      if(_sep) _sep.applyOptions({{ visible: cb.checked }});\n"
            f"      chart.applyOptions({{ rightPriceScale:{{ scaleMargins:{{ top:0.02, bottom: cb.checked ? 0.22 : 0.02 }} }} }});\n"
            f"      if(cb.checked) {{\n"
            f"        rsiSeries.createPriceLine({{ price:{rsi_ob}, color:'rgba(239,83,80,0.4)', lineWidth:1, lineStyle:2, axisLabelVisible:true, title:'OB' }});\n"
            f"        rsiSeries.createPriceLine({{ price:{rsi_os}, color:'rgba(38,166,154,0.4)', lineWidth:1, lineStyle:2, axisLabelVisible:true, title:'OS' }});\n"
            f"        rsiSeries.createPriceLine({{ price:50, color:'rgba(150,150,150,0.25)', lineWidth:1, lineStyle:2, axisLabelVisible:false }});\n"
            f"      }}\n"
            f"    }});\n"
            f"    var lb = document.createElement('label'); lb.htmlFor='toggle-rsi'; lb.textContent='RSI(14)';\n"
            f"    ct.appendChild(cb); ct.appendChild(lb); cd.appendChild(ct);\n"
            f"  }})();\n"
            f"}}\n"
        )

    if '</script>' in html:
        # Replace only the LAST </script> to inject before closing main script block
        idx = html.rfind('</script>')
        if idx != -1:
            html = html[:idx] + pivot_js + rsi_js + '\n      </script>' + html[idx + len('</script>'):]
    return html


# ---------------------------------------------------------------------------
# Browser helpers
# ---------------------------------------------------------------------------

def open_in_browser(path):
    """Open *path* in Chrome, falling back to system default."""
    abs_path = os.path.abspath(path)
    try:
        browser = webbrowser.get('chrome')
        browser.open_new_tab(abs_path)
        return True
    except Exception:
        pass
    if os.name == 'nt':
        chrome_dirs = [
            os.path.join(os.environ.get('PROGRAMFILES', r'C:\Program Files'), 'Google', 'Chrome', 'Application', 'chrome.exe'),
            os.path.join(os.environ.get('PROGRAMFILES(X86)', r'C:\Program Files (x86)'), 'Google', 'Chrome', 'Application', 'chrome.exe'),
            os.path.join(os.environ.get('LOCALAPPDATA', ''), 'Google', 'Chrome', 'Application', 'chrome.exe'),
        ]
        for c in chrome_dirs:
            if c and os.path.exists(c):
                try:
                    subprocess.Popen([c, abs_path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    return True
                except Exception:
                    continue
    chrome_path = shutil.which('chrome') or shutil.which('google-chrome') or shutil.which('chrome.exe')
    if chrome_path:
        subprocess.Popen([chrome_path, abs_path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    if os.name == 'nt':
        try:
            os.startfile(abs_path)
            return True
        except Exception:
            pass
    try:
        webbrowser.open_new_tab(abs_path)
        return True
    except Exception:
        return False


# ---------------------------------------------------------------------------
# TvChart — orchestrator class
# ---------------------------------------------------------------------------

class TvChart:
    """Generates self-contained TradingView HTML charts from OHLCV DataFrames.

    Public API consumed by AlgoRunner:
      - write_placeholder()
      - maybe_export(df, completed_trades)
      - export_final(df, completed_trades)
    """

    _server_thread = None
    # Project root: algo/templates/tv_chart.py -> 3 levels up
    _TEMPLATES_DIR = os.path.dirname(os.path.abspath(__file__))
    _PROJECT_ROOT = os.path.dirname(os.path.dirname(_TEMPLATES_DIR))

    def __init__(self, symbol, cfg, Indicators=None):
        self.symbol = symbol
        self.cfg = cfg
        self._Indicators = Indicators  # vectorised helper from algo_single
        self._update_counter = 0
        self._last_export_path = None
        self._opened = False
        self._placeholder_written = False
        self._pl_max_abs = 1.0

    # -- Template loading ----------------------------------------------------

    def _load_template(self, filename):
        path = os.path.join(self._TEMPLATES_DIR, filename)
        with open(path, 'r', encoding='utf-8') as f:
            return f.read()

    # -- Placeholder ---------------------------------------------------------

    def write_placeholder(self):
        output_dir = os.path.join(self._PROJECT_ROOT, 'output')
        os.makedirs(output_dir, exist_ok=True)
        html_path = os.path.join(self._PROJECT_ROOT, self.cfg.export_csv)
        if self._placeholder_written:
            return html_path
        refresh = ''
        if getattr(self.cfg, 'tv_refresh_seconds', 0) > 0:
            refresh = f"<meta http-equiv='refresh' content='{self.cfg.tv_refresh_seconds}'>"
        tpl = self._load_template('tv_placeholder.html')
        with open(html_path, 'w', encoding='utf-8') as f:
            f.write(tpl.replace('%REFRESH%', refresh))
        self._placeholder_written = True
        if getattr(self.cfg, 'tv_auto_open', False) and not self._opened:
            try:
                print(f"Opening HTML file in Chrome/default browser: {html_path}")
                if open_in_browser(html_path):
                    self._opened = True
            except Exception as e:
                print(f"Failed to open in browser: {e}")
        return html_path

    # -- Export throttling ---------------------------------------------------

    def maybe_export(self, df, completed_trades, force=False):
        self._update_counter += 1
        if len(df) <= 2 and not force:
            return self._export(df, completed_trades)
        if not force:
            if not getattr(self.cfg, 'tv_autoupdate', False):
                return None
            every = max(1, int(getattr(self.cfg, 'tv_update_every', 5)))
            if self._update_counter % every != 0:
                return None
        return self._export(df, completed_trades)

    def export_final(self, df, completed_trades):
        return self._export(df, completed_trades, final=True)

    # -- Core export pipeline ------------------------------------------------

    def _normalise_trades_tz(self, completed_trades):
        for trade in completed_trades:
            for key in ('entry_datetime', 'exit_datetime'):
                if trade.get(key):
                    dt = pd.to_datetime(trade[key])
                    dt = dt.tz_convert('UTC') if dt.tzinfo is not None else dt.tz_localize('UTC')
                    trade[key] = dt

    def _export(self, df, completed_trades, final=False):
        try:
            df = df.copy()
            if completed_trades:
                self._normalise_trades_tz(completed_trades)

            # Save raw chart data
            output_dir = os.path.join(self._PROJECT_ROOT, 'output')
            os.makedirs(output_dir, exist_ok=True)
            df.to_csv(os.path.join(output_dir, 'chart_data.csv'))

            # Normalise index to UTC
            if hasattr(df.index, 'tz') and df.index.tz is not None:
                df.index = df.index.tz_convert('UTC')
            else:
                df.index = pd.to_datetime(df.index.tz_localize(None), utc=True)

            # Compute indicators
            if self._Indicators:
                compute_indicators(df, self.cfg, self._Indicators)

            if 'volume' not in df.columns:
                df['volume'] = 0
            if 'signal' in df.columns:
                df['signal'] = df['signal'].apply(lambda x: x.get('signal') if isinstance(x, dict) else x)

            # Build all chart data
            candles_json = prepare_candles(df)
            indicators, rsi_series, rsi_config = build_indicator_series_list(df, candles_json, self.cfg)
            pivot_lines = prepare_pivot_lines(df, candles_json)
            markers, self._pl_max_abs = prepare_markers(df, completed_trades, candles_json, self.cfg, self._pl_max_abs)
            trade_data = prepare_trade_data(completed_trades, df, candles_json, self.cfg)
            cum_pl = prepare_cum_pl(completed_trades, df, candles_json, self.cfg)

            # Remap to sequential (gapless) timestamps
            time_labels, real_to_seq = remap_timestamps_sequential(
                candles_json, indicators, rsi_series, cum_pl,
                markers, trade_data, pivot_lines,
            )

            # Render HTML
            html = self._load_template('tv_chart_template.html')
            symbol = self.cfg.export_csv.split('_')[0]
            html = apply_template_replacements(
                html, final, candles_json, indicators, markers, cum_pl,
                pivot_lines, trade_data, symbol, self.cfg, rsi_series, rsi_config,
                time_labels=time_labels, real_to_seq=real_to_seq,
            )

            self._last_export_path = os.path.join(self._PROJECT_ROOT, self.cfg.export_csv)
            with open(self._last_export_path, 'w', encoding='utf-8') as f:
                f.write(html)

            if getattr(self.cfg, 'tv_auto_open', False) and not self._opened:
                try:
                    print(f"Opening HTML file in Chrome/default browser: {self._last_export_path}")
                    if open_in_browser(self._last_export_path):
                        self._opened = True
                except Exception as e:
                    print(f"Failed to open in browser: {e}")
            return self._last_export_path

        except Exception as e:
            try:
                err_dir = os.path.join(self._PROJECT_ROOT, 'output')
                os.makedirs(err_dir, exist_ok=True)
                with open(os.path.join(err_dir, 'tv_export_error.log'), 'a', encoding='utf-8') as f:
                    f.write(f"EXPORT_FAIL: {e}\n{traceback.format_exc()}\n")
            except Exception:
                pass
            return None
