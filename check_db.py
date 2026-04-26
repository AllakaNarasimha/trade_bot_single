#!/usr/bin/env python3
"""
DB inspection and reporting tool for all SQLite databases in the workspace.

Usage:
    python check_db.py                   # quick view: tables, row counts, latest 2 rows
    python check_db.py --report          # detailed report: schema, date ranges, summary
    python check_db.py --dir apr2026     # target a specific folder (default: apr2026)
    python check_db.py --symbol INFY     # filter DBs by symbol name
"""
from __future__ import annotations

import argparse
import glob
import os
import sqlite3
from collections import defaultdict
from datetime import datetime
from typing import Any, Dict, List, Optional


# ---------------------------------------------------------------------------
# Core analysis
# ---------------------------------------------------------------------------

def _get_db_files(db_dir: str, symbol_filter: str = "") -> List[str]:
    patterns = [f"{db_dir}/*.db", "*.db"]
    files: List[str] = []
    for p in patterns:
        files.extend(glob.glob(p))
    files = sorted(set(files))
    files = [f for f in files if "test_pooling" not in f]
    if symbol_filter:
        files = [f for f in files if symbol_filter.upper() in f.upper()]
    return files


def analyze_db(db_path: str) -> Dict[str, Any]:
    """Return full schema + stats for every table in db_path."""
    if not os.path.exists(db_path):
        return {"name": os.path.basename(db_path), "error": "File not found"}
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()

        cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
        tables = [r[0] for r in cursor.fetchall()]

        db_info: Dict[str, Any] = {
            "name": os.path.basename(db_path),
            "path": db_path,
            "tables": {},
            "total_rows": 0,
            "date_range": {"start": None, "end": None},
        }

        for table in tables:
            cursor.execute(f"PRAGMA table_info({table})")
            columns = [(col[1], col[2]) for col in cursor.fetchall()]  # (name, type)

            cursor.execute(f'SELECT COUNT(*) FROM "{table}"')
            row_count = cursor.fetchone()[0]

            # Date range from known timestamp columns
            start_date = end_date = None
            for col_name, _ in columns:
                if col_name in ("timestamp", "created_at", "expiry_timestamp"):
                    try:
                        cursor.execute(
                            f'SELECT MIN("{col_name}"), MAX("{col_name}") FROM "{table}" '
                            f'WHERE "{col_name}" IS NOT NULL'
                        )
                        min_val, max_val = cursor.fetchone()
                        if min_val and max_val:
                            def _fmt(v: Any) -> str:
                                try:
                                    fv = float(v)
                                    if fv > 1_000_000_000:
                                        return datetime.fromtimestamp(fv).strftime("%Y-%m-%d %H:%M:%S")
                                except (ValueError, TypeError):
                                    pass
                                return str(v)
                            start_date, end_date = _fmt(min_val), _fmt(max_val)
                            break
                    except Exception:
                        pass

            # Latest rows
            cursor.execute(f'SELECT * FROM "{table}" ORDER BY rowid DESC LIMIT 2')
            latest_rows = cursor.fetchall()
            col_names = [d[0] for d in cursor.description]

            db_info["tables"][table] = {
                "columns": columns,
                "col_names": col_names,
                "row_count": row_count,
                "date_range": {"start": start_date, "end": end_date},
                "latest_rows": [dict(zip(col_names, r)) for r in latest_rows],
            }
            db_info["total_rows"] += row_count

            # Update DB-level date range
            if start_date and (not db_info["date_range"]["start"] or start_date < db_info["date_range"]["start"]):
                db_info["date_range"]["start"] = start_date
            if end_date and (not db_info["date_range"]["end"] or end_date > db_info["date_range"]["end"]):
                db_info["date_range"]["end"] = end_date

        conn.close()
        return db_info
    except Exception as e:
        return {"name": os.path.basename(db_path), "path": db_path, "error": str(e)}


# ---------------------------------------------------------------------------
# Output modes
# ---------------------------------------------------------------------------

def print_quick(db_files: List[str]) -> None:
    """Quick view: tables, row count, latest 2 rows per table."""
    print(f"Found {len(db_files)} DB files\n")
    for db_path in db_files:
        info = analyze_db(db_path)
        print(f"=== {info['name']} ===")
        if "error" in info:
            print(f"  ERROR: {info['error']}\n")
            continue
        print(f"  Tables: {list(info['tables'].keys())}")
        for tbl, tbl_info in info["tables"].items():
            print(f"  [{tbl}] total rows = {tbl_info['row_count']}")
            if tbl_info["latest_rows"]:
                print(f"    Columns : {tbl_info['col_names']}")
                for row in tbl_info["latest_rows"]:
                    print(f"    Latest  : {row}")
            else:
                print("    (empty)")
        print()


def _extract_symbol(db_name: str) -> str:
    """Extract a clean symbol name from a DB filename like 18apr26_INFY-EQ.db."""
    name = os.path.splitext(db_name)[0]          # strip .db
    parts = name.split("_", 1)
    return parts[1].upper() if len(parts) == 2 else name.upper()


def _symbol_breakdown(db_path: str, table: str) -> List[Dict[str, Any]]:
    """Return per-symbol row count + date range for a table that has a 'symbol' column."""
    rows = []
    try:
        conn = sqlite3.connect(db_path)
        cur = conn.cursor()
        cur.execute(
            f'SELECT symbol, COUNT(*), MIN(timestamp), MAX(timestamp) '
            f'FROM "{table}" GROUP BY symbol ORDER BY symbol'
        )
        for sym, cnt, ts_min, ts_max in cur.fetchall():
            def _fmt(v: Any) -> str:
                try:
                    fv = float(v)
                    if fv > 1_000_000_000:
                        return datetime.fromtimestamp(fv).strftime("%Y-%m-%d %H:%M")
                except (ValueError, TypeError):
                    pass
                return str(v)[:16] if v else "-"
            rows.append({"symbol": sym, "count": cnt,
                         "first": _fmt(ts_min), "last": _fmt(ts_max)})
        conn.close()
    except Exception:
        pass
    return rows


def print_report(db_files: List[str]) -> None:
    """Symbol-wise report: per-table date range and record counts."""
    results = [analyze_db(f) for f in db_files]

    # ── Collect all table names across all DBs for header alignment ──
    all_tables: List[str] = []
    for r in results:
        for t in r.get("tables", {}):
            if t not in all_tables:
                all_tables.append(t)

    total_rows = sum(r.get("total_rows", 0) for r in results)
    dbs_with_data = sum(1 for r in results if r.get("total_rows", 0) > 0)

    # ── Summary header ──
    print("=" * 80)
    print("DATABASE REPORT - SYMBOL-WISE")
    print("=" * 80)
    print(f"  Total symbols      : {len(results)}")
    print(f"  Symbols with data  : {dbs_with_data}")
    print(f"  Total rows (all)   : {total_rows}")
    print()

    # ── Per-DB detail ──
    SEP = "-" * 80
    for db in results:
        symbol = _extract_symbol(db["name"])
        print(SEP)
        print(f"  SYMBOL : {symbol}  ({db['name']})")
        if "error" in db:
            print(f"  ERROR  : {db['error']}")
            continue
        print(f"  TOTAL  : {db['total_rows']} rows")
        print()

        # Table grid header
        hdr = f"  {'TABLE':<20}  {'RECORDS':>8}  {'FIRST RECORD':<22}  {'LAST RECORD':<22}"
        print(hdr)
        print(f"  {'-'*20}  {'-'*8}  {'-'*22}  {'-'*22}")

        for tbl, tbl_info in db["tables"].items():
            count = tbl_info["row_count"]
            start = tbl_info["date_range"]["start"] or "-"
            end   = tbl_info["date_range"]["end"]   or "-"
            def _short(v: str) -> str:
                return v[:16] if len(v) >= 16 else v
            row_marker = "" if count > 0 else "  (empty)"
            print(f"  {tbl:<20}  {count:>8}  {_short(start):<22}  {_short(end):<22}{row_marker}")

            # Per-symbol breakdown if the table has a symbol column and has data
            if count > 0 and "symbol" in [c[0] for c in tbl_info["columns"]]:
                breakdown = _symbol_breakdown(db["path"], tbl)
                if breakdown:
                    print(f"    {'SYMBOL':<30}  {'RECORDS':>8}  {'FIRST':>16}  {'LAST':>16}")
                    print(f"    {'-'*30}  {'-'*8}  {'-'*16}  {'-'*16}")
                    for row in breakdown:
                        print(f"    {row['symbol']:<30}  {row['count']:>8,}  {row['first']:>16}  {row['last']:>16}")
                    print()

        print()


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(description="Inspect SQLite DBs")
    parser.add_argument("--report", action="store_true",
                        help="Detailed report with schema and date ranges")
    parser.add_argument("--dir", default="apr2026",
                        help="Folder to scan for .db files (default: apr2026)")
    parser.add_argument("--symbol", default="",
                        help="Filter DB files by symbol name")
    args = parser.parse_args()

    db_files = _get_db_files(args.dir, args.symbol)
    if not db_files:
        print(f"No .db files found in '{args.dir}'")
        return

    if args.report:
        print_report(db_files)
    else:
        print_quick(db_files)


if __name__ == "__main__":
    main()

