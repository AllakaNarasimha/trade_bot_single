"""
Single-file bundle of the `nslogger` package (excludes `sql_script.py`).

Place this file in your project and import classes directly, e.g.:
    from nslogger import DataReader, HistoryDataManager, OptionChainManager, TickManager

This bundle provides minimal SQL table creation statements to avoid import errors
when `sql_script.py` is not present. Adjust SQL schemas as needed for your
target environment.
"""
import os
import re
import subprocess
import sqlite3
import threading
from functools import lru_cache
import pandas as pd

# Import centralized datetime helper
from core.datetime_helper import DateTimeHelper as DTH


# --- Minimal SQL table definitions (fallbacks when sql_script.py is not provided) ---
CREATE_TICK_DATA_TABLE = '''
CREATE TABLE IF NOT EXISTS tick_data (
    id INTEGER PRIMARY KEY,
    instrument INTEGER,
    datetime TEXT,
    price REAL,
    volume REAL,
    oi REAL
);
'''

CREATE_INSTRUMENT_TABLE = '''
CREATE TABLE IF NOT EXISTS instrument_data (
    instrument_token INTEGER PRIMARY KEY,
    tradingsymbol TEXT,
    name TEXT,
    expiry TEXT,
    strike REAL,
    lot_size INTEGER,
    instrument_type TEXT,
    segment TEXT
);
'''

CREATE_NFO_TABLE = '''
CREATE TABLE IF NOT EXISTS nfo_data (
    id INTEGER PRIMARY KEY
);
'''

CREATE_BFO_TABLE = '''
CREATE TABLE IF NOT EXISTS bfo_data (
    id INTEGER PRIMARY KEY
);
'''

CREATE_HISTORICAL_DATA_TABLE = '''
CREATE TABLE IF NOT EXISTS historical_data (
    id INTEGER PRIMARY KEY,
    symbol TEXT,
    timestamp TEXT,
    open REAL,
    high REAL,
    low REAL,
    close REAL,
    volume REAL,
    oi REAL
);
'''

CREATE_EXPIRY_DATES_TABLE = '''
CREATE TABLE IF NOT EXISTS expiry_dates (
    id INTEGER PRIMARY KEY,
    date TEXT,
    expiry_timestamp INTEGER,
    symbol TEXT
);
'''

CREATE_INDIAVIX_DATA_TABLE = '''
CREATE TABLE IF NOT EXISTS indiavix_data (
    id INTEGER PRIMARY KEY,
    created_at REAL
);
'''

CREATE_METADATA_TABLE = '''
CREATE TABLE IF NOT EXISTS metadata (
    id INTEGER PRIMARY KEY,
    callOi REAL,
    putOi REAL,
    created_at REAL
);
'''

CREATE_OPTION_CHAINS_TABLE = '''
CREATE TABLE IF NOT EXISTS option_chains (
    id INTEGER PRIMARY KEY,
    strike_price REAL,
    ltp REAL,
    option_type TEXT,
    expiry_timestamp INTEGER,
    created_at REAL,
    symbol TEXT
);
'''

CREATE_LIVE_DATA_TABLE = '''
CREATE TABLE IF NOT EXISTS live_data (
    id INTEGER PRIMARY KEY,
    timestamp TEXT,
    symbol TEXT,
    ltp REAL,
    bid REAL,
    ask REAL,
    open REAL,
    high REAL,
    low REAL,
    close REAL,
    volume REAL,
    change REAL,
    changep REAL,
    atp REAL,
    spread REAL,
    exchange TEXT,
    created_at REAL
);
'''

CREATE_STOCK_TICKS_TABLE = '''
CREATE TABLE IF NOT EXISTS stock_ticks (
    id INTEGER PRIMARY KEY,
    symbol TEXT,
    timestamp TEXT,
    ltp REAL,
    bid REAL,
    ask REAL,
    open REAL,
    high REAL,
    low REAL,
    close REAL,
    volume REAL,
    change REAL,
    changep REAL,
    atp REAL,
    spread REAL,
    exchange TEXT,
    created_at REAL
);
'''


# --- Utilities ---
class FileUtil:
    def __init__(self):
        pass

    def get_all_files(self, directory):
        file_list = []
        for root, dirs, files in os.walk(directory):
            for file in files:
                file_list.append(os.path.join(root, file))
        return file_list

    def get_all_directories(self, directory):
        dir_list = []
        for root, dirs, files in os.walk(directory):
            for d in dirs:
                dir_list.append(os.path.join(root, d))
        return dir_list

    def get_file(self, directory, search_pattern):
        for root, dirs, files in os.walk(directory):
            for file in files:
                if search_pattern in file:
                    return os.path.join(root, search_pattern)
        return None

    def get_all_status_files(self, symbol, data_folder, search_filer = "_status.csv"):
        dirs = self.get_all_directories(data_folder)
        files = []
        for dir in dirs:
            file = self.get_file(dir, os.path.join(symbol +  search_filer))
            if file:
                files.append(file)
        return files

    def get_matched_files(self, symbol, data_folder, search_filer):
        files = self.get_all_files(data_folder)
        res = []
        for file in files:
            if file.endswith(search_filer):
                res.append(file)
        return res

    def get_file_name_without_extension(self, file_path):
        return os.path.splitext(os.path.basename(file_path))[0]

    def get_file_extension(self, file_path):
        _, file_ext = os.path.splitext(file_path)
        return file_ext

    def get_datetime_from_file(self, file_path):
        file_name = os.path.splitext(os.path.basename(file_path))[0]
        date_str = re.search(r'\d{4}-\d{2}-\d{2}', file_name).group()
        return DTH.parse_db_date(date_str)

    def delete_dir(self, dir_path):
        files = self.get_all_files(dir_path)
        for file in files:
            os.remove(file)
        os.rmdir(dir_path)


class DBUtil:
    @staticmethod
    def create_db_file(db_file, db_path=None):
        if db_path:
            return db_path
        else:
            month_year = DTH.get_db_folder_name()
            dir_path = os.path.join(os.getcwd(), month_year)
            os.makedirs(dir_path, exist_ok=True)
            today_str = DTH.get_db_file_prefix()
            return os.path.join(dir_path, f"{today_str}_{db_file}")


# --- SQL Manager ---
class SQLManager:
    # SQL Injection Protection: Whitelist of allowed table names
    ALLOWED_TABLES = {
        'stock_ticks',
        'live_data',
        'historical_data',
        'expiry_dates',
        'indiavix_data',
        'metadata',
        'option_chains',
        'tick_data',
        'instrument_data',
        'nfo_data',
        'bfo_data',
    }
    
    def __init__(self, skip_db_creation=False, db_path="ticks.db"):
        self.db_path = db_path
        
        # Thread-safe connection pooling using threading.local()
        # Each thread gets its own connection to avoid race conditions
        self._local = threading.local()
        
        # Lock for operations that modify database structure
        self._db_lock = threading.Lock()
        
        # Initialize primary connection for backward compatibility and setup
        self.conn = self._get_connection()
        self.cursor = self.conn.cursor()
        
        try:
            self.cursor.execute("SELECT sqlite_version()")
        except Exception as e:
            print(f"Warning: Not connected to SQLite: {e}")
        if not skip_db_creation:
            self._create_tables()
    
    def _get_connection(self) -> sqlite3.Connection:
        """Get thread-local database connection.
        
        Each thread gets its own connection to prevent race conditions.
        Connections are cached per-thread for efficiency.
        
        Returns:
            sqlite3.Connection: Thread-local database connection
        """
        if not hasattr(self._local, 'conn') or self._local.conn is None:
            try:
                self._local.conn = sqlite3.connect(
                    self.db_path,
                    timeout=30.0,  # 30 second timeout for locks
                    isolation_level='DEFERRED',  # Better concurrency
                    check_same_thread=True  # Enforce thread safety
                )
                # Enable WAL mode for better concurrent read/write performance
                self._local.conn.execute('PRAGMA journal_mode=WAL')
                # Optimize for performance
                self._local.conn.execute('PRAGMA synchronous=NORMAL')
                self._local.conn.execute('PRAGMA cache_size=-64000')  # 64MB cache
                self._local.conn.row_factory = sqlite3.Row  # Named column access
            except Exception as e:
                print(f"Error creating thread-local connection: {e}")
                raise
        return self._local.conn
    
    def _get_cursor(self) -> sqlite3.Cursor:
        """Get cursor from thread-local connection.
        
        Returns:
            sqlite3.Cursor: Cursor from thread-local connection
        """
        conn = self._get_connection()
        if not hasattr(self._local, 'cursor') or self._local.cursor is None:
            self._local.cursor = conn.cursor()
        return self._local.cursor
    
    def _close_thread_connection(self) -> None:
        """Close thread-local connection and cursor."""
        if hasattr(self._local, 'cursor') and self._local.cursor:
            try:
                self._local.cursor.close()
            except Exception:
                pass
            self._local.cursor = None
        
        if hasattr(self._local, 'conn') and self._local.conn:
            try:
                self._local.conn.close()
            except Exception:
                pass
            self._local.conn = None
    
    @classmethod
    def _validate_table_name(cls, table: str) -> None:
        """Validate table name against whitelist to prevent SQL injection.
        
        Args:
            table: Table name to validate
            
        Raises:
            ValueError: If table name is not in whitelist
        """
        if table not in cls.ALLOWED_TABLES:
            raise ValueError(
                f"Invalid table name: '{table}'. "
                f"Allowed tables: {', '.join(sorted(cls.ALLOWED_TABLES))}"
            )

    def _create_tables(self):
        table_creates = [
            CREATE_STOCK_TICKS_TABLE,
            CREATE_EXPIRY_DATES_TABLE,
            CREATE_INDIAVIX_DATA_TABLE,
            CREATE_METADATA_TABLE,
            CREATE_OPTION_CHAINS_TABLE,
            CREATE_HISTORICAL_DATA_TABLE,
            CREATE_LIVE_DATA_TABLE,
        ]
        self.create_tables(table_creates)

    def create_tables(self, tables):
        """Create database tables (thread-safe with lock)."""
        with self._db_lock:
            conn = self._get_connection()
            cursor = conn.cursor()
            for create_sql in tables:
                cursor.execute(create_sql)
            conn.commit()
            cursor.close()

    def insert_data(self, index_tick: dict, table='stock_ticks', exclude_columns=None):
        # SQL Injection Protection: Validate table name
        self._validate_table_name(table)
        
        if exclude_columns is None:
            exclude_columns = {'created_at'}
        index_tick['created_at'] = DTH.utc_timestamp()
        filtered_items = {k: v for k, v in index_tick.items() if k not in exclude_columns}
        # If all keys were excluded (e.g., only created_at present), insert only created_at
        if not filtered_items:
            columns = 'created_at'
            placeholders = '?'
            values = (index_tick['created_at'],)
        else:
            columns = ','.join(filtered_items.keys())
            placeholders = ','.join(['?'] * len(filtered_items))
            values = tuple(filtered_items.values())
        sql = f'INSERT OR IGNORE INTO {table} ({columns}) VALUES ({placeholders})'
        
        # Use thread-local connection
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute(sql, values)
        conn.commit()
        cursor.close()

    def insert_live_data(self, data, table='live_data'):
        # SQL Injection Protection: Validate table name
        self._validate_table_name(table)
        
        if not self.check_connection_health():
            print("Connection unhealthy, refreshing...")
            self.refresh_connection()
        try:
            if isinstance(data, dict):
                df = pd.DataFrame([data])
            elif isinstance(data, list):
                df = pd.DataFrame(data)
            elif isinstance(data, pd.DataFrame):
                df = data
            else:
                print(f"Unsupported data type: {type(data)}")
                return
            if df.empty:
                print("No data to insert")
                return
            cols = [col for col in df.columns if col != 'id']
            columns = ','.join(cols)
            placeholders = ','.join(['?'] * len(cols))
            sql = f'INSERT OR IGNORE INTO {table} ({columns}) VALUES ({placeholders})'
            before_count = self._get_row_count(table)
            rows = [tuple(row) for row in df[cols].itertuples(index=False, name=None)]
            
            # Use thread-local connection for batch insert
            conn = self._get_connection()
            cursor = conn.cursor()
            try:
                conn.execute('BEGIN')
                cursor.executemany(sql, rows)
                conn.commit()
                after_count = self._get_row_count(table)
                inserted_count = after_count - before_count
                print(f"Successfully inserted {inserted_count} records into {table} (Total: {after_count})")
            except Exception as e:
                print(f"Error inserting rows into {table}: {e}")
                try:
                    conn.rollback()
                except Exception as rollback_error:
                    print(f"Error during rollback: {rollback_error}")
            finally:
                cursor.close()
        except Exception as e:
            print(f"Error in insert_live_data: {e}")
            raise

    def get_data(self, *args, **kwargs):
        """Get data from database using thread-local connection."""
        if 'query' in kwargs or (args and isinstance(args[0], str) and ('SELECT' in args[0].upper() or 'INSERT' in args[0].upper() or 'UPDATE' in args[0].upper() or 'DELETE' in args[0].upper())):
            query = kwargs.get('query', args[0] if args else None)
            params = kwargs.get('params', args[1] if len(args) > 1 else ())
            one_or_all = kwargs.get('one_or_all', args[2] if len(args) > 2 else 'all')
            cursor = None
            try:
                # Use thread-local connection
                conn = self._get_connection()
                cursor = conn.cursor()
                if one_or_all == 'one':
                    result = cursor.execute(query, params).fetchone()
                else:
                    result = cursor.execute(query, params).fetchall()
                return result
            finally:
                if cursor:
                    cursor.close()
        else:
            symbol = args[0] if args else kwargs.get('symbol')
            table = args[1] if len(args) > 1 else kwargs.get('table', 'stock_ticks')
            # SQL Injection Protection: Validate table name
            self._validate_table_name(table)
            
            # Use thread-local connection
            conn = self._get_connection()
            cursor = conn.cursor()
            if symbol:
                result = cursor.execute(f"SELECT * FROM {table} WHERE symbol=?", (symbol,)).fetchall()
            else:
                result = cursor.execute(f"SELECT * FROM {table}").fetchall()
            cursor.close()
            return result

    def get_live_data(self, symbol):
        """Get live data for a symbol using thread-local connection."""
        try:
            query = """
                SELECT id, timestamp, symbol, ltp, bid, ask, open, high, low, close, 
                       volume, change, changep, atp, spread, exchange, created_at,
                       ROUND(ltp / 50.0) * 50 AS strike
                FROM live_data
                WHERE symbol = ?
            """
            # Use thread-local connection for pandas
            conn = self._get_connection()
            return pd.read_sql_query(query, conn, params=(symbol,))
        except Exception as e:
            print(f"Error getting latest live data for {symbol}: {e}")
            return pd.DataFrame()

    def get_latest_live_data(self, symbol):
        """Get latest live data for a symbol using thread-local connection."""
        try:
            cursor = None
            try:
                # Use thread-local connection
                conn = self._get_connection()
                cursor = conn.cursor()
                query = """
                    SELECT id, timestamp, symbol, ltp, bid, ask, open, high, low, close, 
                           volume, change, changep, atp, spread, exchange, created_at,
                           ROUND(ltp / 50.0) * 50 AS strike
                    FROM live_data
                    WHERE symbol = ?
                    ORDER BY timestamp DESC
                    LIMIT 1
                """
                result = cursor.execute(query, (symbol,)).fetchone()
                return result
            finally:
                if cursor:
                    cursor.close()
        except Exception as e:
            print(f"Error getting latest live data for {symbol}: {e}")
            return None

    def _get_row_count(self, table: str) -> int:
        # SQL Injection Protection: Validate table name
        self._validate_table_name(table)
        
        try:
            # Use thread-local connection
            conn = self._get_connection()
            cursor = conn.cursor()
            count = cursor.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            cursor.close()
            return count
        except Exception as e:
            print(f"Could not get count for {table}: {e}")
            return -1

    def check_connection_health(self) -> bool:
        """Check if thread-local connection is healthy."""
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            cursor.execute("SELECT 1")
            cursor.close()
            return True
        except Exception as e:
            print(f"Connection health check failed: {e}")
            # Try to reset thread-local connection
            self._close_thread_connection()
            return False

    def refresh_connection(self) -> None:
        """Refresh thread-local database connection."""
        try:
            # Close current thread-local connection
            self._close_thread_connection()
            
            # Get new connection (will be created automatically)
            conn = self._get_connection()
            
            # Update backward-compatible references
            self.conn = conn
            self.cursor = conn.cursor()
            
            print(f"Database connection refreshed for thread {threading.current_thread().name}")
        except Exception as e:
            print(f"Error refreshing connection: {e}")
            raise
    
    def close_all_connections(self) -> None:
        """Close all thread-local connections. Call during shutdown."""
        try:
            self._close_thread_connection()
            # Also close primary connection if it exists
            if hasattr(self, 'cursor') and self.cursor:
                self.cursor.close()
            if hasattr(self, 'conn') and self.conn:
                self.conn.close()
            print("All database connections closed")
        except Exception as e:
            print(f"Error closing connections: {e}")


# --- HistoryDataManager ---
class HistoryDataManager:
    def __init__(self, db_file="history.db", db_path=None):
        self.db_file = DBUtil.create_db_file(db_file, db_path)
        skip_db_creation = False
        if os.path.exists(self.db_file):
            skip_db_creation = True
        self.sql = SQLManager(skip_db_creation, self.db_file)
        self.conn = self.sql.conn
        self.cursor = self.sql.cursor
        if not self.sql.check_connection_health():
            print("Connection unhealthy during initialization, refreshing...")
            self.sql.refresh_connection()

        self._instrument_cache = {}
        self._tick_cache = {}
        self._expiry_cache = {}
        self._tick_full_cache = {}
        self._option_cache = {}
        self._agg_cache = {}
        self._atm_strike_cache = {}

    def check_connection_health(self):
        return self.sql.check_connection_health()

    def refresh_connection(self):
        self.sql.refresh_connection()

    def _create_tables(self):
        table_scripts = [
            CREATE_BFO_TABLE,
            CREATE_NFO_TABLE,
            CREATE_INSTRUMENT_TABLE,
            CREATE_TICK_DATA_TABLE,
            CREATE_HISTORICAL_DATA_TABLE,
        ]
        self.sql.create_tables(table_scripts)

    def insert_df_to_table(self, df, table='bfo_data'):
        # SQL Injection Protection: Validate table name
        SQLManager._validate_table_name(table)
        
        if not self.sql.check_connection_health():
            print("Connection unhealthy, refreshing...")
            self.sql.refresh_connection()
        self._clear_caches()
        cols = [col for col in df.columns if col != 'id']
        columns = ','.join(cols)
        placeholders = ','.join(['?'] * len(cols))
        sql = f'INSERT OR IGNORE INTO {table} ({columns}) VALUES ({placeholders})'
        rows = [tuple(row) for row in df[cols].itertuples(index=False, name=None)]
        try:
            before_count = self.sql._get_row_count(table)
            # Use thread-local connection
            conn = self.sql._get_connection()
            cursor = conn.cursor()
            conn.execute('BEGIN')
            cursor.executemany(sql, rows)
            conn.commit()
            after_count = self.sql._get_row_count(table)
            inserted_count = after_count - before_count
            print(f"Successfully inserted {inserted_count} records into {table} (Total: {after_count})")
        except Exception as e:
            print(f"Error inserting rows into {table}: {e}")
            try:
                conn.rollback()
            except Exception as rollback_error:
                print(f"Error during rollback: {rollback_error}")
        finally:
            if cursor:
                cursor.close()

    def insert_historical_data(self, data, table='historical_data'):
        # SQL Injection Protection: Validate table name
        SQLManager._validate_table_name(table)
        
        if not self.sql.check_connection_health():
            print("Connection unhealthy, refreshing...")
            self.sql.refresh_connection()
        try:
            status_message = ""
            self._clear_caches()
            if isinstance(data, dict):
                df = pd.DataFrame([data])
            elif isinstance(data, list):
                df = pd.DataFrame(data)
            elif isinstance(data, pd.DataFrame):
                df = data
            else:
                status_message = f"Unsupported data type: {type(data)}"
                print(status_message)
                return status_message
            if df.empty:
                status_message = "No data to insert"
                print(status_message)
                return status_message
            cols = [col for col in df.columns if col != 'id']
            columns = ','.join(cols)
            placeholders = ','.join(['?'] * len(cols))
            sql = f'INSERT OR IGNORE INTO {table} ({columns}) VALUES ({placeholders})'
            rows = [tuple(row) for row in df[cols].itertuples(index=False, name=None)]
            try:
                before_count = self.sql._get_row_count(table)
                # Use thread-local connection
                conn = self.sql._get_connection()
                cursor = conn.cursor()
                conn.execute('BEGIN')
                cursor.executemany(sql, rows)
                conn.commit()
                after_count = self.sql._get_row_count(table)
                inserted_count = after_count - before_count
                message = f"Successfully inserted {inserted_count} records into {table} (Total: {after_count})"
            except Exception as e:
                message = f"Error inserting rows into {table}: {e}"
                try:
                    conn.rollback()
                except Exception as rollback_error:
                    print(f"Error during rollback: {rollback_error}")
            finally:
                if cursor:
                    cursor.close()
        except Exception as e:
            message = f"Error in insert_historical_data: {e}"
        print(message)
        return message

    def get_option_symbols_from_master(self, underlying: str, expiry_date: str = None, 
                                       strikes: int = 10, master_file: str = "market_data/nse_fo.csv"):
        """
        Get option contract symbols from Fyers NSE F&O master file.
        
        Args:
            underlying: Underlying symbol (e.g., 'NIFTY', 'BANKNIFTY', 'RELIANCE')
            expiry_date: Expiry date in 'YYYY-MM-DD' format (optional, gets nearest if not provided)
            strikes: Number of strikes to fetch (default: 10)
            master_file: Path to NSE F&O master CSV file
            
        Returns:
            DataFrame with columns: [fyers_symbol, description, strike, option_type, expiry_timestamp, expiry_date]
        """
        from datetime import datetime
        
        try:
            # Read master file (no header in original CSV)
            df = pd.read_csv(
                master_file,
                header=None,
                names=[
                    'fytoken', 'description', 'exchange', 'segment', 'tick_size',
                    'unknown1', 'trading_hours', 'last_update', 'expiry_timestamp',
                    'fyers_symbol', 'unknown2', 'unknown3', 'script_id',
                    'underlying', 'underlying_id', 'strike', 'option_type',
                    'isin', 'unknown4', 'unknown5', 'unknown6'
                ]
            )
            
            # Filter for the underlying symbol
            df_filtered = df[df['underlying'].str.upper() == underlying.upper()].copy()
            
            if df_filtered.empty:
                print(f"[X] No contracts found for {underlying}")
                return pd.DataFrame()
            
            # Filter for options only (CE/PE)
            df_options = df_filtered[df_filtered['option_type'].isin(['CE', 'PE'])].copy()
            
            if expiry_date:
                # Convert expiry_date to timestamp for comparison
                expiry_dt = datetime.strptime(expiry_date, '%Y-%m-%d')
                expiry_ts = int(expiry_dt.timestamp())
                
                # Filter by expiry (allow ±1 day tolerance for timezone differences)
                df_options = df_options[
                    abs(df_options['expiry_timestamp'] - expiry_ts) < 86400
                ]
            else:
                # Get nearest expiry
                current_ts = int(datetime.now().timestamp())
                df_options = df_options[df_options['expiry_timestamp'] >= current_ts]
                if not df_options.empty:
                    nearest_expiry = df_options['expiry_timestamp'].min()
                    df_options = df_options[df_options['expiry_timestamp'] == nearest_expiry]
            
            if df_options.empty:
                print(f"[X] No options found for {underlying} on {expiry_date}")
                return pd.DataFrame()
            
            # Sort by strike price
            df_options = df_options.sort_values('strike')
            
            # Select relevant columns
            result = df_options[[
                'fyers_symbol', 'description', 'strike', 'option_type', 
                'expiry_timestamp', 'tick_size'
            ]].copy()
            
            # Convert timestamp to readable date
            result['expiry_date'] = pd.to_datetime(result['expiry_timestamp'], unit='s')
            
            # Limit to requested number of strikes
            if strikes > 0:
                ce_contracts = result[result['option_type'] == 'CE'].head(strikes)
                pe_contracts = result[result['option_type'] == 'PE'].head(strikes)
                result = pd.concat([ce_contracts, pe_contracts], ignore_index=True)
            
            return result
            
        except FileNotFoundError:
            print(f"[X] Master file not found: {master_file}")
            print("Please ensure the file exists in market_data/ folder")
            return pd.DataFrame()
        except Exception as e:
            print(f"[X] Error reading master file: {e}")
            import traceback
            traceback.print_exc()
            return pd.DataFrame()

    def fetch_option_historical_data(self, symbol: str, resolution: str = "5", 
                                    backdays_start: int = 360, backdays: int = 180, price_watcher=None):
        """
        Fetch historical data for a single option contract.
        
        Args:
            symbol: Fyers symbol (e.g., 'NSE:BANKNIFTY26APR74300CE')
            resolution: Candle resolution ('1'=1min, '5'=5min, '15'=15min, '60'=1hour, '1D'=daily)
            backdays_start: Skip this many recent days before starting fetch (0 = start from today)
            backdays: Number of days of historical data to fetch
            price_watcher: PriceWatcher instance (if None, creates a new one)
            
        Returns:
            DataFrame with OHLCV data or None if error
        """
        from datetime import datetime, timedelta
        
        try:
            if price_watcher is None:
                # Import here to avoid circular dependency
                from trading_api_client import PriceWatcher
                price_watcher = PriceWatcher()
            
            # Calculate date range (same as stock historical data)
            end_date = datetime.now() - timedelta(days=backdays_start)
            start_date = end_date - timedelta(days=backdays)
            
            # Use date format 0 for Unix timestamps
            period_start = int(start_date.timestamp())
            period_end = int(end_date.timestamp())
            
            print(f"Fetching {resolution}min data for {symbol} ({start_date.strftime('%Y-%m-%d')} to {end_date.strftime('%Y-%m-%d')})")
            
            # Fetch historical data
            result = price_watcher.get_historical_data(
                symbol=symbol,
                resolution=resolution,
                date_format="0",  # 0 = Unix timestamps, 1 = YYYY-MM-DD strings
                period_start=period_start,
                period_end=period_end,
                cont_flag="1"
            )
            
            if isinstance(result, str):
                print(f"[X] Error fetching {symbol}: {result}")
                return None
            
            if not result:
                print(f"[X] No data returned for {symbol}")
                return None
            
            # Convert to DataFrame
            df = pd.DataFrame(
                result,
                columns=['timestamp', 'open', 'high', 'low', 'close', 'volume', 'oi']
            )
            
            # Add symbol column for database tracking
            df['symbol'] = symbol
            df['resolution'] = resolution
            
            # Convert timestamp to datetime
            df['datetime'] = pd.to_datetime(df['timestamp'], unit='s')
            
            print(f"[OK] Fetched {len(df)} candles for {symbol}")
            
            return df
            
        except Exception as e:
            print(f"[ERROR] Error fetching historical data for {symbol}: {e}")
            import traceback
            traceback.print_exc()
            return None

    def fetch_multiple_option_strikes_history(self, underlying: str, expiry_date: str = None, 
                                             strikes_list: list = None, option_type: str = "CE",
                                             resolution: str = "5", backdays_start: int = 360, 
                                             backdays: int = 180, auto_insert: bool = True, 
                                             price_watcher=None, num_strikes: int = 10):
        """
        Fetch historical data for multiple option strikes and optionally insert into database.
        
        Args:
            underlying: e.g., 'BANKNIFTY', 'NIFTY'
            expiry_date: Expiry date in 'YYYY-MM-DD' format (optional)
            strikes_list: List of strikes [74000, 74100, 74200] or None to auto-detect
            option_type: 'CE', 'PE', or 'BOTH'
            resolution: Candle resolution
            backdays_start: Skip this many recent days before starting fetch (0 = start from today)
            backdays: Number of days of historical data to fetch
            auto_insert: If True, automatically insert data into database
            price_watcher: PriceWatcher instance (optional)
            num_strikes: Number of strikes to fetch when strikes_list is None
            
        Returns:
            dict: {symbol: DataFrame} mapping for all fetched contracts
        """
        results = {}
        
        try:
            # Get option symbols from master file
            strikes_to_fetch = num_strikes if strikes_list is None else len(strikes_list)
            df_symbols = self.get_option_symbols_from_master(
                underlying=underlying,
                expiry_date=expiry_date,
                strikes=strikes_to_fetch
            )
            
            if df_symbols.empty:
                print(f"[X] No option symbols found for {underlying}")
                return results
            
            # Filter by option type
            if option_type.upper() != 'BOTH':
                df_symbols = df_symbols[df_symbols['option_type'] == option_type.upper()]
            
            # Filter by specific strikes if provided
            if strikes_list:
                df_symbols = df_symbols[df_symbols['strike'].isin(strikes_list)]
            
            print(f"\n{'='*80}")
            print(f"Fetching historical data for {len(df_symbols)} {underlying} option contracts")
            print(f"Expiry: {df_symbols.iloc[0]['expiry_date'].strftime('%Y-%m-%d') if not df_symbols.empty else 'N/A'}")
            print(f"Resolution: {resolution} min | Backdays: {backdays_start}-{backdays_start+backdays} days ago")
            print(f"{'='*80}\n")
            
            all_data_frames = []
            
            for idx, row in df_symbols.iterrows():
                symbol = row['fyers_symbol']
                strike = row['strike']
                opt_type = row['option_type']
                
                print(f"[{idx+1}/{len(df_symbols)}] Fetching {symbol} (Strike: {strike} {opt_type})")
                
                df = self.fetch_option_historical_data(
                    symbol=symbol,
                    resolution=resolution,
                    backdays_start=backdays_start,
                    backdays=backdays,
                    price_watcher=price_watcher
                )
                
                if df is not None and not df.empty:
                    # Add additional metadata
                    df['underlying'] = underlying
                    df['strike'] = strike
                    df['option_type'] = opt_type
                    df['expiry_date'] = row['expiry_date']
                    
                    results[symbol] = df
                    all_data_frames.append(df)
                    
                    # Insert into database if auto_insert is True
                    if auto_insert:
                        try:
                            self.insert_historical_data(df, table='historical_data')
                        except Exception as e:
                            print(f"[!] Warning: Could not insert data for {symbol}: {e}")
            
            if all_data_frames:
                total_records = sum(len(df) for df in all_data_frames)
                print(f"\n{'='*80}")
                print(f"[OK] Successfully fetched data for {len(results)} contracts")
                print(f"   Total records: {total_records}")
                if auto_insert:
                    print(f"   Data inserted into database: historical_data table")
                print(f"{'='*80}\n")
            else:
                print(f"\n[!] No data fetched for any contracts")
            
            return results
            
        except Exception as e:
            print(f"[ERROR] Error in fetch_multiple_option_strikes_history: {e}")
            import traceback
            traceback.print_exc()
            return results

    def _clear_caches(self):
        self._instrument_cache.clear()
        self._tick_cache.clear()
        self._expiry_cache.clear()
        self._tick_full_cache.clear()
        self._option_cache.clear()
        self._agg_cache.clear()
        self._atm_strike_cache.clear()
        if hasattr(self, '_get_time_range_cached'):
            try:
                self._get_time_range_cached.cache_clear()
            except Exception:
                pass

    def _build_instrument_cache(self, symbol: str):
        query = (
            "select instrument_token, tradingsymbol, name, expiry, strike, lot_size, instrument_type, segment "
            "from instrument_data where tradingsymbol like ?"
        )
        result = self.sql.get_data(query, (symbol + '%',))
        if isinstance(result, pd.DataFrame):
            instrument_df = result
        else:
            columns = [
                'instrument_token', 'tradingsymbol', 'name', 'expiry', 'strike',
                'lot_size', 'instrument_type', 'segment'
            ]
            instrument_df = pd.DataFrame(result, columns=columns)
        if not instrument_df.empty:
            if 'expiry' in instrument_df.columns:
                try:
                    instrument_df['expiry'] = pd.to_datetime(instrument_df['expiry'], errors='ignore')
                except Exception:
                    pass
        future_df = instrument_df[instrument_df['instrument_type'] == 'FUT'] if not instrument_df.empty else instrument_df.head(0)
        option_df = instrument_df[instrument_df['instrument_type'].isin(['CE', 'PE'])] if not instrument_df.empty else instrument_df.head(0)
        expiries = sorted(option_df['expiry'].dropna().unique().tolist()) if not option_df.empty else []
        self._instrument_cache[symbol] = {
            'instrument_df': instrument_df,
            'future_df': future_df,
            'option_df': option_df,
            'expiries': expiries,
        }
        return self._instrument_cache[symbol]

    def get_instrument_info(self, symbol: str):
        if symbol not in self._instrument_cache:
            self._build_instrument_cache(symbol)
        return self._instrument_cache[symbol]['instrument_df']

    def get_price_info_from_tick_data(self, dt_value, instrument_token):
        if isinstance(dt_value, str):
            dt_obj = DTH.parse_db_datetime(dt_value)
        else:
            dt_obj = dt_value
        ts_key = DTH.format_db_datetime(dt_obj)
        cache_key = (ts_key, instrument_token)
        if cache_key in self._tick_cache:
            return self._tick_cache[cache_key]
        if instrument_token not in self._tick_full_cache:
            query_all = """
                SELECT id, instrument, datetime, price, volume, oi
                FROM tick_data
                WHERE instrument = ?
                ORDER BY datetime
            """
            full_df = self.sql.get_data(query_all, (instrument_token,))
            if not isinstance(full_df, pd.DataFrame):
                columns = ['id', 'instrument', 'datetime', 'price', 'volume', 'oi']
                if isinstance(full_df, tuple):
                    full_df = [full_df]
                full_df = pd.DataFrame(full_df, columns=columns)
            if full_df.empty:
                self._tick_full_cache[instrument_token] = full_df
            else:
                full_df['datetime'] = pd.to_datetime(full_df['datetime'])
                full_df.set_index('datetime', inplace=True)
                self._tick_full_cache[instrument_token] = full_df
        full_df = self._tick_full_cache[instrument_token]
        if full_df.empty:
            empty = pd.DataFrame(columns=['id','instrument','datetime','price','volume','oi'])
            self._tick_cache[cache_key] = empty
            return empty
        try:
            row_df = full_df.loc[[dt_obj]]
            result_df = row_df.reset_index()
        except KeyError:
            result_df = pd.DataFrame(columns=['datetime','id','instrument','price','volume','oi'])
        self._tick_cache[cache_key] = result_df
        return result_df

    def _get_expiries_for_symbol(self, symbol):
        if symbol not in self._instrument_cache:
            self._build_instrument_cache(symbol)
        return self._instrument_cache[symbol]['expiries']

    @lru_cache(maxsize=128)
    def _get_time_range_cached(self, instrument_token):
        query_time_range = """
        SELECT MIN(datetime), MAX(datetime)
        FROM tick_data
        WHERE instrument = ?
        """
        return self.sql.get_data(query_time_range, (instrument_token,), one_or_all='one')

    def get_option_info(self, timestamp, underlying, symbol, segment, atm_strike, expiry_index, strike_count=5):
        if isinstance(timestamp, str):
            timestamp = DTH.parse_db_datetime(timestamp)
        instrument_df = self.get_instrument_info(symbol)
        cache_entry = self._instrument_cache[symbol]
        option_df = cache_entry['option_df']
        if option_df.empty:
            raise ValueError(f"No expiry found for expiry_index {expiry_index}")
        expiries = cache_entry['expiries']
        if len(expiries) <= expiry_index:
            raise ValueError(f"No expiry found for expiry_index {expiry_index}")
        target_expiry = expiries[expiry_index]
        instrument_token_df  = instrument_df[(instrument_df['name'] == underlying) & (instrument_df['segment'] == segment)]
        if instrument_token_df.empty:
            raise ValueError(f"No instrument found for underlying {underlying} and segment {segment}")
        index_token = int(instrument_token_df['instrument_token'].iloc[0])
        underlying_df = self.get_price_info_from_tick_data(timestamp, index_token)
        underlying_price = underlying_df['price'].iloc[0] if not underlying_df.empty else None
        if underlying_price is None or pd.isna(underlying_price):
            return None
        atm_cache_key = (symbol, underlying_price)
        if atm_cache_key in self._atm_strike_cache:
            atm_strike = self._atm_strike_cache[atm_cache_key]
        else:
            try:
                atm_idx = (instrument_df['strike'] - underlying_price).abs().argmin()
                atm_strike = int(instrument_df['strike'].iloc[atm_idx])
                self._atm_strike_cache[atm_cache_key] = atm_strike
            except Exception as e:
                raise ValueError(f"Failed to compute ATM strike: {e}")
        opt_cache_key = (symbol, str(target_expiry))
        if opt_cache_key not in self._option_cache:
            self._option_cache[opt_cache_key] = option_df[option_df['expiry'] == target_expiry]
        option_subset = self._option_cache[opt_cache_key]
        available_strikes = sorted(option_subset['strike'].unique())
        try:
            target_strike_index = available_strikes.index(atm_strike)
        except ValueError:
            raise ValueError(f"Strike {atm_strike} not found for symbol {symbol}, segment {segment}, expiry {target_expiry}")
        start_index = max(0, target_strike_index - strike_count)
        end_index = min(len(available_strikes), target_strike_index + strike_count + 1)
        strike_range = available_strikes[start_index:end_index]
        options = option_subset[option_subset['strike'].isin(strike_range)]
        results = []
        for _, row in options.iterrows():
            instrument_token = int(row['instrument_token'])
            instrument_type = row['instrument_type']
            option_df = self.get_price_info_from_tick_data(timestamp, instrument_token)
            if option_df.empty:
                continue
            option_price = option_df['price'].iloc[0] if not option_df.empty else None
            strike_series = instrument_df['strike']
            strike = float(strike_series.iloc[(strike_series - int(row['strike'])).abs().argmin()])
            if instrument_type == 'CE':
                if strike < atm_strike:
                    moneyness = 'ITM'
                elif strike > atm_strike:
                    moneyness = 'OTM'
                else:
                    moneyness = 'ATM'
            elif instrument_type == 'PE':
                if strike > atm_strike:
                    moneyness = 'ITM'
                elif strike < atm_strike:
                    moneyness = 'OTM'
                else:
                    moneyness = 'ATM'
            results.append({
                'timestamp': timestamp,
                'instrument_token': instrument_token,
                'tradingsymbol': row['tradingsymbol'],
                'instrument_type': instrument_type,
                'expiry': row['expiry'],
                'strike': strike,
                'lot_size': row['lot_size'],
                'segment': row['segment'],
                'option_price': float(option_price),
                'option_type': moneyness,
                'underlying_price': underlying_price
            })
        result_df = pd.DataFrame(results)
        return result_df

    def get_future_info(self, symbol: str, segment: str, future_index: int = 0):
        if symbol not in self._instrument_cache:
            self._build_instrument_cache(symbol)
        cache_entry = self._instrument_cache[symbol]
        future_df = cache_entry['future_df']
        if future_df.empty:
            return None
        if 'segment' in future_df.columns:
            seg_filtered = future_df[future_df['segment'] == segment]
            if not seg_filtered.empty:
                future_df = seg_filtered
        if 'expiry' in future_df.columns:
            future_df = future_df.sort_values('expiry')
        if future_index < 0 or future_index >= len(future_df):
            return None
        return future_df.iloc[future_index]

    def get_aggregated_tick_data(self, underlying, symbol, segment, start_time = None, end_time = None, interval = 5, unit='seconds', enable_volume: bool = False, fut_index: int = 0):
        instrument_df = self.get_instrument_info(symbol)
        instrument_token_df  = instrument_df[(instrument_df['name'] == underlying) & (instrument_df['segment'] == segment)]
        if instrument_token_df.empty:
            raise ValueError(f"No instrument found for underlying {underlying} and segment {segment}")
        instrument_token = int(instrument_token_df['instrument_token'].iloc[0])
        if start_time is None or end_time is None:
            (min_time, max_time) = self._get_time_range_cached(instrument_token)
            if min_time is None or max_time is None:
                raise ValueError(f"No tick data found for instrument {symbol}")
            start_time = DTH.parse_db_datetime(min_time) if start_time is None else (DTH.ensure_datetime(start_time) if isinstance(start_time, str) else start_time)
            end_time = DTH.parse_db_datetime(max_time) if end_time is None else (DTH.ensure_datetime(end_time) if isinstance(end_time, str) else end_time)
        if isinstance(start_time, str):
            start_time = DTH.parse_db_datetime(start_time)
        if isinstance(end_time, str):
            end_time = DTH.parse_db_datetime(end_time)
        instrument_df = self.get_instrument_info(symbol)
        if instrument_df.empty:
            raise ValueError(f"No instrument found for symbol {symbol}")
        instrument_token_df  = instrument_df[(instrument_df['name'] == underlying) & (instrument_df['segment'] == segment)]
        if instrument_token_df.empty:
            raise ValueError(f"No instrument found for underlying {underlying} and segment {segment}")
        instrument_token = int(instrument_token_df['instrument_token'].iloc[0])
        agg_cache_key = (instrument_token, DTH.format_db_datetime(start_time), DTH.format_db_datetime(end_time), interval, unit, enable_volume, fut_index)
        if agg_cache_key in self._agg_cache:
            return self._agg_cache[agg_cache_key].copy()
        query = f"""
            SELECT * FROM tick_data WHERE instrument = ? AND datetime BETWEEN ? AND ?
        """
        params = (instrument_token, DTH.format_db_datetime(start_time), DTH.format_db_datetime(end_time))
        res = self.sql.get_data(query, params)
        if isinstance(res, pd.DataFrame):
            df = res
        else:
            columns = ['id', 'instrument', 'datetime', 'price', 'volume', 'oi']
            if isinstance(res, tuple):
                res = [res]
            df = pd.DataFrame(res, columns=columns)
        if df.empty:
            return pd.DataFrame(columns=['datetime', 'open', 'high', 'low', 'close', 'volume', 'oi'])
        df['datetime'] = pd.to_datetime(df['datetime'])
        df.set_index('datetime', inplace=True)
        freq = f'{interval}s' if unit == 'seconds' else f'{interval}min'
        ohlc = df['price'].resample(freq).ohlc()
        volume = df['volume'].resample(freq).sum()
        oi = df['oi'].resample(freq).last()
        result_df = pd.DataFrame({'instrument': instrument_token, 'open': ohlc['open'], 'high': ohlc['high'], 'low': ohlc['low'], 'close': ohlc['close'], 'volume': volume, 'oi': oi}).reset_index()
        if enable_volume and fut_index == 0:
            fut_row = self.get_future_info(symbol, "NFO-FUT", future_index=fut_index)
            if fut_row is not None:
                fut_token = int(fut_row['instrument_token']) if 'instrument_token' in fut_row else None
                if fut_token is not None:
                    fut_query = """
                        SELECT datetime, volume FROM tick_data 
                        WHERE instrument = ? AND datetime BETWEEN ? AND ?
                    """
                    fut_params = (fut_token, DTH.format_db_datetime(start_time), DTH.format_db_datetime(end_time))
                    fut_res = self.sql.get_data(fut_query, fut_params)
                    if not isinstance(fut_res, pd.DataFrame):
                        fut_cols = ['datetime','volume']
                        if isinstance(fut_res, tuple):
                            fut_res = [fut_res]
                        fut_df = pd.DataFrame(fut_res, columns=fut_cols)
                    else:
                        fut_df = fut_res[['datetime','volume']]
                    if not fut_df.empty:
                        fut_df['datetime'] = pd.to_datetime(fut_df['datetime'])
                        fut_df.set_index('datetime', inplace=True)
                        fut_vol = fut_df['volume'].resample(freq).sum()
                        fut_vol = fut_vol.reindex(result_df['datetime']).fillna(0)
                        result_df['volume'] = fut_vol.values
                        result_df.rename(columns={'volume': 'volume_fut'}, inplace=True)
        result_df[['open', 'high', 'low', 'close']] = result_df[['open', 'high', 'low', 'close']].astype(float)
        vol_col = 'volume_fut' if enable_volume and fut_index == 0 and 'volume_fut' in result_df.columns else 'volume'
        result_df[[vol_col, 'oi']] = result_df[[vol_col, 'oi']].astype(float).fillna(0)
        self._agg_cache[agg_cache_key] = result_df
        return result_df.copy()

    def get_historical_data(self, symbol, start_timestamp=None, end_timestamp=None):
        try:
            query = "SELECT * FROM historical_data WHERE symbol = ?"
            params = [symbol]
            if start_timestamp is not None and end_timestamp is not None:
                query += " AND timestamp BETWEEN ? AND ?"
                params.extend([start_timestamp, end_timestamp])
            query += " ORDER BY timestamp"
            return pd.read_sql(query, self.conn, params=params)
        except Exception as e:
            print(f"Error retrieving historical data for {symbol}: {e}")
            return pd.DataFrame()

    def get_historical_data_range(self, symbol, start_timestamp, end_timestamp):
        return self.get_historical_data(symbol, start_timestamp, end_timestamp)

    def clear_all_caches(self):
        self._clear_caches()


# --- DataReader ---
class DataReader:
    def __init__(self):
        self.data_folder = None
        self.file_util = FileUtil()

    def get_db_filename_from_folder(self, source_folder, dest_folder):
        folder_name = os.path.basename(os.path.normpath(source_folder))
        folder_path = os.path.join(dest_folder, folder_name)
        os.makedirs(folder_path, exist_ok=True)
        return os.path.join(folder_path, f"{folder_name}-history.db")

    def get_table_name_from_prefix(self, filename):
        match filename:
            case _ if "-bfo-data" in filename:
                return "bfo_data"
            case _ if "-index-nfo-data" in filename:
                return "nfo_data"
            case _ if "instrument_df_" in filename:
                return "instrument_data"
            case _ if "tick_data_" in filename:
                return "tick_data"
            case _:
                return None

    def save_df(self, df, save_file):
        if 'date' in df.columns:
            df['date'] = pd.to_datetime(df['date']).dt.strftime('%Y-%m-%d %H:%M:%S')
        if 'expiry' in df.columns:
            df['expiry'] = pd.to_datetime(df['expiry']).dt.strftime('%Y-%m-%d')
        if 'datetime' in df.columns:
            df['datetime'] = pd.to_datetime(df['datetime']).dt.tz_localize(None).dt.strftime('%Y-%m-%d %H:%M:%S')
        if not getattr(self, 'save_to_db_only', False):
            df.to_csv(save_file)
        table_name = self.get_table_name_from_prefix(save_file)
        df = df.reset_index(drop=True)
        self.history_data_manager.insert_df_to_table(df, table=table_name)

    def read(self, fileName, save_file):
        df = pd.read_feather(fileName)
        self.save_df(df, save_file)

    def convert_csv(self, file_path, save_file):
        try:
            if "feather" in self.file_util.get_file_extension(file_path):
                self.read(file_path, save_file)
                return
            if "zip" in self.file_util.get_file_extension(file_path):
                return
            with open(file_path, 'rb') as file:
                df = pd.read_pickle(file)
            if isinstance(df, pd.DataFrame):
                self.save_df(df, save_file)
            elif isinstance(df, dict):
                dict_data = []
                for instrument, data in df.items():
                    for values in data:
                        if len(values) == 2:
                            d = {'instrument': instrument, 'datetime': values[0], 'price': values[1]}
                        elif len(values) == 4:
                            d = {'instrument': instrument, 'datetime': values[0], 'price': values[1], 'volume': values[2], 'oi': values[3]}
                        else:
                            raise ValueError(f"Unexpected data format for instrument '{instrument}' with values '{values}'")
                        dict_data.append(d)
                dict_df = pd.DataFrame(dict_data)
                self.save_df(dict_df, save_file)
            else:
                raise TypeError(f"Unexpected data type: {type(df)}")
        except FileNotFoundError:
            print(f"Error: File not found at '{file_path}'")
        except ValueError as e:
            print(f"Error at {file_path}: {e}")
        except Exception as e:
            print(f"Unexpected error occurred at {file_path}: {e}")

    def unzip_with_winrar(self, zip_path, extract_to):
        winrar_path = r"C:\Program Files\WinRAR\WinRAR.exe"
        zip_path = os.path.abspath(zip_path)
        if not os.path.isfile(zip_path):
            raise FileNotFoundError(f"The zip file does not exist: {zip_path}")
        if not os.path.exists(extract_to):
            os.makedirs(extract_to, exist_ok=True)
        command = [winrar_path, 'x', '-inul', '-o+', zip_path, extract_to]
        try:
            result = subprocess.run(command, check=True, capture_output=True, text=True)
            if result.stdout:
                print(result.stdout)
            if result.stderr:
                print(result.stderr)
        except subprocess.CalledProcessError as e:
            print(f"Error occurred: {e}")
            if e.stdout:
                print(f"stdout: {e.stdout}")
            if e.stderr:
                print(f"stderr: {e.stderr}")

    def unzip_folder(self, data_folder):
        zip_files = self.file_util.get_all_files(data_folder)
        for zip_file in zip_files:
            file_ext = self.file_util.get_file_extension(zip_file)
            if "zip" in file_ext:
                if data_folder == self.data_folder:
                    unzip_folder =  os.path.join(data_folder, "zip")
                    try:
                        self.unzip_with_winrar(zip_file, unzip_folder)
                        zip_extracted_files = self.file_util.get_all_files(unzip_folder)
                        for uzip_extracted_file in zip_extracted_files:
                            try:
                                if "zip" in self.file_util.get_file_extension(uzip_extracted_file):
                                    self.unzip_with_winrar(uzip_extracted_file, unzip_folder)
                                    os.remove(uzip_extracted_file)
                            except:
                                print(f"corrupted :{uzip_extracted_file}")
                    except:
                        print(f"corrupted :{zip_file}")
                else:
                    try:
                        self.unzip_with_winrar(zip_file, data_folder)
                        os.remove(zip_file)
                    except:
                        print(f"corrupted :{zip_file}")

    def generate_csv_files(self, source_folder, dest_folder):
        os.makedirs(dest_folder, exist_ok=True)
        self.data_folder = source_folder
        db_date = os.path.basename(os.path.normpath(source_folder))
        self.history_data_manager = HistoryDataManager("history.db")
        self.unzip_folder(source_folder)
        files = self.file_util.get_all_files(source_folder)
        for file in files:
            if self.file_util.get_file_extension(file) in [".csv", ".zip"]:
                continue
            else:
                file_name = self.file_util.get_file_name_without_extension(file)
                if "feather" in self.file_util.get_file_extension(file):
                    date_part = file_name[:10]
                else:
                    date_part = file_name[-10:]
                date_dest_folder = os.path.join(dest_folder, date_part)
                os.makedirs(date_dest_folder, exist_ok=True)
                print(f"Processing file: {file} to {date_dest_folder}/{file_name}.csv")
                self.convert_csv(file, f"{date_dest_folder}/{file_name}.csv")
        self.file_util.delete_dir(os.path.join(source_folder, "zip"))

    def generate_data(self, source_folder, dest_folder, save_to_db_only=False):
        self.save_to_db_only = save_to_db_only
        dirs = self.file_util.get_all_directories(source_folder)
        for dir in dirs:
            print("Processing folder:", dir)
            self.generate_csv_files(dir, dest_folder)


# --- OptionChainManager ---
class OptionChainManager:
    def __init__(self, db_file="options.db", db_path=None):
        self.db_file = DBUtil.create_db_file(db_file, db_path)
        skip_db_creation = False
        if os.path.exists(self.db_file):
            skip_db_creation = True
        self.sql = SQLManager(skip_db_creation, self.db_file)
        if not self.sql.check_connection_health():
            print("Connection unhealthy during initialization, refreshing...")
            self.sql.refresh_connection()

    def check_connection_health(self):
        return self.sql.check_connection_health()

    def refresh_connection(self):
        self.sql.refresh_connection()

    def log_option_chain(self, oi: dict):
        common_timestamp = DTH.utc_timestamp()
        expiry_data = oi.get('expiryData', [])
        indiavix = oi.get('indiavixData', {})
        options = oi.get('optionsChain', [])
        if isinstance(expiry_data, list):
            for item in expiry_data:
                item['created_at'] = common_timestamp
                self.sql.insert_data(item, "expiry_dates")
        elif isinstance(expiry_data, dict):
            expiry_data['created_at'] = common_timestamp
            self.sql.insert_data(expiry_data, "expiry_dates")
        if isinstance(indiavix, dict):
            indiavix['created_at'] = common_timestamp
            self.sql.insert_data(indiavix, "indiavix_data")
        if isinstance(options, list):
            for item in options:
                item['created_at'] = common_timestamp
                self.sql.insert_data(item, "option_chains")
        elif isinstance(options, dict):
            options['created_at'] = common_timestamp
            self.sql.insert_data(options, "option_chains")
        callOi = oi.get('callOi', 0)
        putOi = oi.get('putOi', 0)
        metadata = {"callOi": callOi, "putOi": putOi, "created_at": common_timestamp}
        self.sql.insert_data(metadata, "metadata")

    def get_expiry_by_index(self, symbol, index):
        query = """
        WITH OrderedExpiries AS (
            SELECT id, date, expiry_timestamp, symbol,
                   ROW_NUMBER() OVER (ORDER BY expiry_timestamp) AS rn
            FROM expiry_dates
            {symbol_filter}
        ),
        CurrentExpiry AS (
            SELECT * FROM OrderedExpiries
            WHERE expiry_timestamp >= strftime('%s', 'now')
            ORDER BY expiry_timestamp
            LIMIT 1
        ),
        TargetExpiry AS (
            SELECT * FROM OrderedExpiries, CurrentExpiry
            WHERE OrderedExpiries.rn = CurrentExpiry.rn + ?
        )
        SELECT date, expiry_timestamp FROM TargetExpiry;
        """
        symbol_filter = ""
        params = [index]
        if symbol:
            symbol_filter = "WHERE symbol = ?"
            params = [symbol, index]
        query = query.format(symbol_filter=symbol_filter)
        return self.sql.get_data(query, tuple(params), one_or_all='one')

    def get_live_option_chain_by_price_range(self, symbol, expiry_index, min_price, max_price):
        expiry = self.get_expiry_by_index(symbol, expiry_index)
        if expiry:
            expiry_timestamp = expiry[1]
            query = """
            SELECT * FROM option_chains 
            WHERE expiry_timestamp = ? 
              AND ltp BETWEEN ? AND ?
              AND created_at = (SELECT MAX(created_at) FROM option_chains)
            """
            return self.sql.get_data(query, (expiry_timestamp, min_price, max_price))
        else:
            return []

    def get_live_option_chain_by_expiry(self, expiry_timestamp):
        expiry_date = self.sql.get_data("SELECT date FROM expiry_dates WHERE expiry = ?", (expiry_timestamp,), one_or_all='one')
        if(not expiry_date):
            return []
        fetch_date = DTH.format_expiry(int(expiry_timestamp), uppercase=True) if expiry_date else None
        query = """
        SELECT * FROM option_chains 
        WHERE symbol LIKE ? 
          AND created_at = (SELECT MAX(created_at) FROM option_chains)
        """
        return self.sql.get_data(query, (f"%{fetch_date}%",))

    def get_live_nearest_price_option(self, symbol, expiry_index, target_price):
        expiry = self.get_expiry_by_index(symbol, expiry_index)
        if expiry:
            expiry_timestamp = expiry[1]
            query = """
            SELECT * FROM option_chains 
            WHERE expiry_timestamp = ? 
              AND created_at = (SELECT MAX(created_at) FROM option_chains)
            ORDER BY ABS(ltp - ?) LIMIT 1;
            """
            return self.sql.get_data(query, (expiry_timestamp, target_price))
        else:
            return []

    def get_live_atm_ce_pe_options(self, symbol, expiry_index, underlying_price, round_to):
        expiry = self.get_expiry_by_index(symbol, expiry_index)
        if expiry:
            expiry_timestamp = expiry[1]
            rounded_strike = self.get_strike_rounded(underlying_price, round_to)
            query = """
            SELECT *
            FROM option_chains
            WHERE expiry_timestamp = ?
              AND option_type IN ('CE', 'PE')
              AND created_at = (SELECT MAX(created_at) FROM option_chains)
              AND strike_price = (
                  SELECT strike_price FROM option_chains
                  WHERE expiry_timestamp = ?
                    AND created_at = (SELECT MAX(created_at) FROM option_chains)
                  ORDER BY ABS(strike_price - ?) LIMIT 1
              )
            ORDER BY option_type;
            """
            return self.sql.get_data(query, (expiry_timestamp, expiry_timestamp, rounded_strike))
        else:
            return []

    def get_live_itm_otm_options(self, symbol, expiry_index, underlying_price, round_to, itm_index, otm_index):
        expiry = self.get_expiry_by_index(symbol, expiry_index)
        if not expiry:
            return None
        expiry_timestamp = expiry[1]
        rounded_strike = self.get_strike_rounded(underlying_price, round_to)
        results = {}
        atm_strike_query = """
        SELECT strike_price
        FROM option_chains
        WHERE expiry_timestamp = ? AND created_at = (SELECT MAX(created_at) FROM option_chains)
        ORDER BY ABS(strike_price - ?) LIMIT 1;
        """
        atm_strike_row = self.sql.get_data(atm_strike_query, (expiry_timestamp, rounded_strike), one_or_all='one')
        if not atm_strike_row:
            return None
        atm_strike = atm_strike_row[0]
        if itm_index > 0:
            itm_ce_query = """
            SELECT * FROM option_chains
            WHERE expiry_timestamp = ? AND option_type = 'CE' AND strike_price < ? AND created_at = (SELECT MAX(created_at) FROM option_chains)
            ORDER BY strike_price DESC
            LIMIT 1 OFFSET ?;
            """
            results['ITM_CE'] = self.sql.get_data(itm_ce_query, (expiry_timestamp, atm_strike, itm_index - 1), one_or_all='one')
            itm_pe_query = """
            SELECT * FROM option_chains
            WHERE expiry_timestamp = ? AND option_type = 'PE' AND strike_price > ? AND created_at = (SELECT MAX(created_at) FROM option_chains)
            ORDER BY strike_price ASC
            LIMIT 1 OFFSET ?;
            """
            results['ITM_PE'] = self.sql.get_data(itm_pe_query, (expiry_timestamp, atm_strike, itm_index - 1), one_or_all='one')
        if otm_index > 0:
            otm_ce_query = """
            SELECT * FROM option_chains
            WHERE expiry_timestamp = ? AND option_type = 'CE' AND strike_price > ? AND created_at = ?
            ORDER BY strike_price ASC
            LIMIT 1 OFFSET ?;
            """
            results['OTM_CE'] = self.sql.get_data(otm_ce_query, (expiry_timestamp, atm_strike, otm_index - 1), one_or_all='one')
            otm_pe_query = """
            SELECT * FROM option_chains
            WHERE expiry_timestamp = ? AND option_type = 'PE' AND strike_price < ? AND created_at = ?
            ORDER BY strike_price DESC
            LIMIT 1 OFFSET ?;
            """
            results['OTM_PE'] = self.sql.get_data(otm_pe_query, (expiry_timestamp, atm_strike, otm_index - 1), one_or_all='one')
        return results

    def get_option_chain_by_price_range(self, symbol, created_at, expiry_index, min_price, max_price):
        expiry = self.get_expiry_by_index(symbol, expiry_index)
        if expiry:
            expiry_timestamp = expiry[1]
            if created_at is not None:
                query = "SELECT * FROM option_chains WHERE expiry_timestamp = ? AND ltp BETWEEN ? AND ? AND created_at = ?"
                return self.sql.get_data(query, (expiry_timestamp, min_price, max_price, created_at))
            else:
                query = "SELECT * FROM option_chains WHERE expiry_timestamp = ? AND ltp BETWEEN ? AND ?"
                return self.sql.get_data(query, (expiry_timestamp, min_price, max_price))
        else:
            return []

    def get_nearest_price_option(self, symbol, created_at, expiry_index, target_price):
        expiry = self.get_expiry_by_index(symbol, expiry_index)
        if expiry:
            expiry_timestamp = expiry[1]
            if created_at is not None:
                query = """
                SELECT * FROM option_chains WHERE expiry_timestamp = ? AND created_at = ? ORDER BY ABS(ltp - ?) LIMIT 1;
                """
                return self.sql.get_data(query, (expiry_timestamp, created_at, target_price))
            else:
                query = """
                SELECT * FROM option_chains WHERE expiry_timestamp = ? ORDER BY ABS(ltp - ?) LIMIT 1;
                """
                return self.sql.get_data(query, (expiry_timestamp, target_price))
        else:
            return []

    def get_option_chain_by_expiry(self, created_at, expiry_timestamp):
        expiry_date = self.sql.get_data("SELECT date FROM expiry_dates WHERE expiry = ?", (expiry_timestamp,), one_or_all='one')
        if(not expiry_date):
            return []
        fetch_date = DTH.format_expiry(int(expiry_timestamp), uppercase=True) if expiry_date else None
        return self.sql.get_data("SELECT * FROM option_chains WHERE symbol LIKE ? AND created_at = ?", (f"%{fetch_date}%", created_at))

    def get_strike_rounded(price, round_to=50):
        return round(price / round_to) * round_to

    def get_atm_ce_pe_options(self, symbol, created_at, expiry_index, underlying_price, round_to):
        expiry = self.get_expiry_by_index(symbol, expiry_index)
        if expiry:
            expiry_timestamp = expiry[1]
            rounded_strike = self.get_strike_rounded(underlying_price, round_to)
            query = """
            SELECT *
            FROM option_chains
            WHERE expiry_timestamp = ?
              AND option_type IN ('CE', 'PE')
              AND created_at = ?
              AND strike_price = (
                  SELECT strike_price FROM option_chains
                  WHERE expiry_timestamp = ?
                    AND created_at = ?
                  ORDER BY ABS(strike_price - ?) LIMIT 1
              )
            ORDER BY option_type;
            """
            return self.sql.get_data(query, (expiry_timestamp, created_at, expiry_timestamp, created_at, rounded_strike))
        else:
            return []

    def get_itm_otm_options(self, symbol, created_at, expiry_index, underlying_price, round_to, itm_index, otm_index):
        expiry = self.get_expiry_by_index(symbol, expiry_index)
        if not expiry:
            return None
        expiry_timestamp = expiry[1]
        rounded_strike = self.get_strike_rounded(underlying_price, round_to)
        results = {}
        atm_strike_query = """
        SELECT strike_price
        FROM option_chains
        WHERE expiry_timestamp = ? AND created_at = ?
        ORDER BY ABS(strike_price - ?) LIMIT 1;
        """
        atm_strike_row = self.sql.get_data(atm_strike_query, (expiry_timestamp, created_at, rounded_strike), one_or_all='one')
        if not atm_strike_row:
            return None
        atm_strike = atm_strike_row[0]
        if itm_index > 0:
            itm_ce_query = """
            SELECT * FROM option_chains
            WHERE expiry_timestamp = ? AND option_type = 'CE' AND strike_price < ? AND created_at = ?
            ORDER BY strike_price DESC
            LIMIT 1 OFFSET ?;
            """
            results['ITM_CE'] = self.sql.get_data(itm_ce_query, (expiry_timestamp, atm_strike, created_at, itm_index - 1), one_or_all='one')
            itm_pe_query = """
            SELECT * FROM option_chains
            WHERE expiry_timestamp = ? AND option_type = 'PE' AND strike_price > ? AND created_at = ?
            ORDER BY strike_price ASC
            LIMIT 1 OFFSET ?;
            """
            results['ITM_PE'] = self.sql.get_data(itm_pe_query, (expiry_timestamp, atm_strike, created_at, itm_index - 1), one_or_all='one')
        if otm_index > 0:
            otm_ce_query = """
            SELECT * FROM option_chains
            WHERE expiry_timestamp = ? AND option_type = 'CE' AND strike_price > ? AND created_at = ?
            ORDER BY strike_price ASC
            LIMIT 1 OFFSET ?;
            """
            results['OTM_CE'] = self.sql.get_data(otm_ce_query, (expiry_timestamp, atm_strike, created_at, otm_index - 1), one_or_all='one')
            otm_pe_query = """
            SELECT * FROM option_chains
            WHERE expiry_timestamp = ? AND option_type = 'PE' AND strike_price < ? AND created_at = ?
            ORDER BY strike_price DESC
            LIMIT 1 OFFSET ?;
            """
            results['OTM_PE'] = self.sql.get_data(otm_pe_query, (expiry_timestamp, atm_strike, created_at, otm_index - 1), one_or_all='one')
        return results


# --- TickManager ---
class TickManager:
    def __init__(self, table='stock_ticks', db_file="ticks.db"):
        self.table = table
        self.create_db_file(db_file)
        self.sql = SQLManager(False, self.db_file)

    def create_db_file(self, db_file):
        month_year = DTH.get_db_folder_name()
        dir_path = os.path.join(os.getcwd(), month_year)
        os.makedirs(dir_path, exist_ok=True)
        today_str = DTH.get_db_file_prefix()
        self.db_file = os.path.join(dir_path, f"{today_str}_{db_file}")

    def log_tick(self, tick: dict):
        self.sql.insert_data(tick, self.table)

    def get_all_ticks(self):
        return self.sql.get_data(table=self.table)

    def get_ticks_by_symbol(self, symbol):
        return self.sql.get_data(symbol, self.table)


__version__ = "1.0.0"
