"""
Fully consolidated single-file version of all classes from the client/ folder.

===============================================================================
 SINGLE RESPONSIBILITY PRINCIPLE (SRP) ANALYSIS & REFACTORING
===============================================================================

This file contains both original classes AND SRP-refactored alternatives.

SRP VIOLATIONS IDENTIFIED & REFACTORED:

1. **Config Class** - MULTIPLE RESPONSIBILITIES:
   ✗ XML file parsing
   ✗ Environment variable loading  
   ✗ Default value management
   ✗ Symbol validation
   ✗ Path generation
   
   ✓ REFACTORED INTO:
      - ConfigDefaults (defaults only)
      - XmlConfigParser (XML parsing only)
      - EnvironmentConfigLoader (env vars only)
      - SymbolConfigValidator (validation only)
      - LogPathGenerator (path generation only)
      - Config (facade - delegates to specialists)

2. **AuthManager Class** - MULTIPLE RESPONSIBILITIES:
   ✗ Authentication
   ✗ Broker interface provisioning
   ✗ Client management
   
   ✓ REFACTORED INTO:
      - BrokerAuthenticator (authentication only)
      - BrokerInterfaceProvider (interface provision only)
      - AuthManager (facade - delegates to specialists)

3. **PriceWatcher Class** - MULTIPLE RESPONSIBILITIES:
   ✗ Watchlist management
   ✗ Subscription management
   ✗ Price fetching
   ✗ Historical data fetching
   ✗ Market status checking
   
   ✓ REFACTORED INTO:
      - SymbolWatchlist (watchlist only)
      - PriceSubscriptionManager (subscriptions only)
      - PriceFetcher (price fetching only)
      - MarketDataProvider (market data only)
      - PriceWatcher (facade - delegates to specialists)

4. **FileUtils Class** - MULTIPLE RESPONSIBILITIES:
   ✗ CSV writing
   ✗ Path generation
   ✗ File validation
   
   ✓ REFACTORED INTO:
      - CsvWriter (CSV operations only)
      - PathGenerator (path logic only)
      - FileUtils (facade - delegates to specialists)

5. **Controllers** - MULTIPLE RESPONSIBILITIES:
   ✗ Data fetching
   ✗ CSV exporting
   ✗ Thread management
   
   ✓ REFACTORED INTO:
      - DataFetcher (fetching only)
      - CsvExporter (export only)
      - ThreadScheduler (threads only)
      - Controllers (facades - delegate to specialists)

HOW TO USE:
-----------
1. Original classes remain unchanged for backward compatibility
2. New SRP classes are available with "_SRP" suffix initially
3. Facade classes delegate to SRP specialists
4. Gradually migrate to SRP classes for better maintainability

BENEFITS:
---------
✓ Each class has ONE reason to change
✓ Easier to test (focused responsibilities)
✓ Easier to understand (clear purpose)
✓ Easier to maintain (isolated changes)
✓ Better code reuse (specialized components)

Contains complete implementations of every class from:
  client/ssl_config.py            -> SSL Configuration + SRP classes
  client/utils/config.py          -> Config + SRP specialists
  client/utils/logger_manager.py  -> LoggerManager (already SRP-compliant)
  client/utils/logger_factory.py  -> LoggerFactory (already SRP-compliant)
  client/utils/file_utils.py      -> FileUtils + SRP specialists
  client/utils/execution_tracker.py -> ExecutionTracker (already SRP-compliant)
  client utils/cutoff_timer.py    -> CutoffTimer (already SRP-compliant)
  client/utils/health_check_monitor.py -> HealthCheckMonitor (already SRP-compliant)
  client/utils/program_manager.py -> ProgramManager (already SRP-compliant)
  client/utils/watchdog.py        -> Watchdog (already SRP-compliant)
  client/utils/historical_data_fetcher.py -> HistoricalDataFetcher (already SRP-compliant)
  client/utils/live_price_fetcher.py -> LivePriceFetcher (already SRP-compliant)
  client/utils/option_chain_monitor.py -> OptionChainMonitor (already SRP-compliant)
  client/utils/option_chain_api.py -> OptionChainAPI (already SRP-compliant)
  client/auth.py                  -> AuthManager + SRP specialists
  client/watchlist.py             -> PriceWatcher + SRP specialists
  client/portfolio.py             -> Portfolio + SRP specialists
  client/orders.py                -> OrderManager + SRP specialists
  client/history_data_fetch_controller.py -> Controller + SRP specialists
  client/live_data_fetch_controller.py -> Controller + SRP specialists
  client/oi_data_fetch_controller.py -> Controller + SRP specialists

External dependencies still required (not inlined):
  trading_api  (DhanAPI, FyersAPI, interfaces)
  nslogger     (HistoryDataManager, OptionChainManager)
  flask        (Flask, jsonify, request)
"""

# ============================================================================
# CONSOLIDATED IMPORTS - All imports moved to top for clarity
# ============================================================================

# Standard library imports
import atexit
import csv
import hashlib
import json
import logging
import os
import shlex
import ssl
import subprocess
import sys
import threading
import time
import traceback
import warnings
from functools import wraps

# Import centralized datetime helper
from core.datetime_helper import DateTimeHelper as DTH
from logging.handlers import RotatingFileHandler
from pathlib import Path
from time import sleep
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

# Third-party imports
import requests
import urllib3
from flask import Flask, jsonify, request

# Core module imports (shared configuration and logging)
from core.config import Config
from core.logger import LoggerManager, LoggerFactory

# External dependencies - Using single-file versions
from nslogger import HistoryDataManager, OptionChainManager
from trading_api import DhanAPI, FyersAPI, IAuthentication, IOrderManagement, IFundManagement, IPriceWatcher, Config as TradingAPIConfig

# ============================================================================
# Module-level convenience variables (for backward compatibility)
# Standard practice: Use class-level loggers (ClassName.logger) in new code
# ============================================================================
logger = logging.getLogger(__name__)
config = None  # Will be initialized after Config class definition


# ============================================================================
# From: client\ssl_config.py
# ============================================================================

"""
SSL Configuration Module

Apply SSL certificate verification bypass globally.
Import this module FIRST before any other imports that use HTTPS.

This module can be imported multiple times safely - patches are idempotent.
"""

# Set environment variable to disable SSL verification for urllib
os.environ['PYTHONHTTPSVERIFY'] = '0'
os.environ['CURL_CA_BUNDLE'] = ''
os.environ['REQUESTS_CA_BUNDLE'] = ''

# Disable SSL verification at the ssl module level
ssl._create_default_https_context = ssl._create_unverified_context

# Patch requests library (already imported at top)
try:
    # Disable SSL warnings
    urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
    warnings.filterwarnings('ignore', message='Unverified HTTPS request')
    
    # Check if requests is already patched
    if not hasattr(requests, '_ssl_patched'):
        # Patch requests to disable SSL verification globally
        _original_request = requests.request
        
        @wraps(_original_request)
        def _patched_request(*args, **kwargs):
            kwargs.setdefault('verify', False)
            return _original_request(*args, **kwargs)
        
        requests.request = _patched_request
        requests._ssl_patched = True
        
    # Also patch requests.Session
    _original_session_request = requests.Session.request
    
    @wraps(_original_session_request)
    def _patched_session_request(self, *args, **kwargs):
        kwargs.setdefault('verify', False)
        return _original_session_request(self, *args, **kwargs)
    
    requests.Session.request = _patched_session_request
    
except ImportError:
    # requests/urllib3 not yet installed
    pass

# Print confirmation (only once)
if not hasattr(ssl, '_config_applied'):
    logging.getLogger(__name__).info("Certificate verification disabled globally")
    ssl._config_applied = True



# ============================================================================
# From: client\utils\config.py
# ============================================================================

"""
Configuration management for Option Chain Monitor.
Loads configuration from XML file with environment variable overrides.
"""


# ============================================================================
# CONFIGURATION MODULE - Now imported from core.config
# ============================================================================
# Config-related classes (ConfigDefaults, XmlConfigParser, SymbolValidator, 
# PathGenerator, Config) are now imported from the core.config module.
# See: from core.config import Config at the top of this file


# Initialize module-level config instance for backward compatibility
config = Config()


# ============================================================================
# LOGGER MANAGER & LOGGER FACTORY - Now imported from core.logger
# ============================================================================
# LoggerManager and LoggerFactory classes are now imported from the 
# core.logger module. See: from core.logger import LoggerManager, LoggerFactory
# at the top of this file


# ============================================================================
# From: client\utils\file_utils.py
# ============================================================================

"""Utility functions for file operations."""


# SRP CONSIDERATION: Could split into CsvWriter + PathGenerator
# Currently combines file operations - consider refactoring if grows
class FileUtils:
    """Utility class for file and path operations.
    
    SRP Note: Combines CSV writing and path generation.
    Consider splitting if either responsibility becomes complex.
    """
    
    logger = logging.getLogger(f"{__name__}.FileUtils")
    
    @staticmethod
    def get_csv_file_path(symbol: str, data_type: str = 'LIVE') -> str:
        """
        Generate CSV file path for market data.
        
        Args:
            symbol: Stock symbol
            data_type: Type of data (e.g., 'LIVE', 'HISTORICAL')
            
        Returns:
            str: Full path to CSV file
        """
        folder_name = DTH.get_db_folder_name()  # e.g., 'dec2025'
        csv_data_dir = os.path.join(folder_name, 'csv_data')
        os.makedirs(csv_data_dir, exist_ok=True)
        
        # Create filename
        current_datetime = DTH.now_local()
        current_date = DTH.get_db_file_prefix()  # e.g., '12dec25'
        year = current_datetime.year
        symbol_clean = symbol.replace(':', '_').replace('-', '_')
        filename = f"{current_date}_{year}_{symbol_clean}_{data_type}.csv"
        file_path = os.path.join(csv_data_dir, filename)
        
        return file_path
    
    @staticmethod
    def sanitize_symbol_name(symbol: str) -> str:
        """
        Sanitize symbol name for use in filenames and database names.
        
        Args:
            symbol: Stock symbol (e.g., 'NSE:NIFTY50-INDEX')
            
        Returns:
            str: Sanitized symbol name (e.g., 'NSE_NIFTY50_INDEX')
        """
        return symbol.replace(':', '_').replace('-', '_')
    
    @staticmethod
    def get_symbol_name(symbol: str) -> str:
        """
        Extract symbol name from full symbol string.
        
        Args:
            symbol: Full symbol (e.g., 'NSE:NIFTY50-INDEX')
            
        Returns:
            str: Symbol name (e.g., 'NIFTY50-INDEX')
        """
        return symbol.split(':')[-1] if ':' in symbol else symbol
    
    @staticmethod
    def save_dict_list_to_csv(data: List[Dict[str, Any]], file_path: str, mode: str = 'w') -> bool:
        """
        Save a list of dictionaries to CSV file.
        
        Args:
            data: List of dictionaries to save
            file_path: Path to the CSV file
            mode: File mode ('w' for write/overwrite, 'a' for append)
            
        Returns:
            bool: True if successful, False otherwise
        """
        try:
            if not data or not isinstance(data, list) or len(data) == 0:
                FileUtils.logger.warning(f"No data to save to CSV: {file_path}")
                return False
            
            if not isinstance(data[0], dict):
                FileUtils.logger.error(f"Data is not in dict format for CSV export: {file_path}")
                return False
            
            # Ensure directory exists
            os.makedirs(os.path.dirname(file_path), exist_ok=True)
            
            file_exists = os.path.exists(file_path)
            
            with open(file_path, mode, newline='', encoding='utf-8') as csvfile:
                fieldnames = list(data[0].keys())
                writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
                
                # Write header if new file or write mode
                if mode == 'w' or (mode == 'a' and not file_exists):
                    writer.writeheader()
                
                writer.writerows(data)
            
            FileUtils.logger.debug(f"Saved {len(data)} records to CSV: {file_path}")
            return True
            
        except Exception as e:
            FileUtils.logger.error(f"Failed to save CSV {file_path}: {e}")
            FileUtils.logger.error(f"Traceback: {traceback.format_exc()}")
            return False
    
    @staticmethod
    def append_dict_to_csv(data: Dict[str, Any], file_path: str) -> bool:
        """
        Append a single dictionary record to CSV file.
        Creates file with header if it doesn't exist.
        
        Args:
            data: Dictionary to append
            file_path: Path to the CSV file
            
        Returns:
            bool: True if successful, False otherwise
        """
        try:
            if not data or not isinstance(data, dict):
                logger.warning(f"No data to append to CSV: {file_path}")
                return False
            
            # Ensure directory exists
            dir_path = os.path.dirname(file_path)
            if dir_path:
                os.makedirs(dir_path, exist_ok=True)
            
            file_exists = os.path.exists(file_path)
            
            with open(file_path, 'a', newline='', encoding='utf-8') as csvfile:
                fieldnames = list(data.keys())
                writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
                
                # Write header if file is new
                if not file_exists:
                    writer.writeheader()
                
                writer.writerow(data)
            
            logger.debug(f"Appended record to CSV: {file_path}")
            return True
            
        except Exception as e:
            logger.error(f"Failed to append to CSV {file_path}: {e}")
            logger.error(f"Traceback: {traceback.format_exc()}")
            return False
    
    @staticmethod
    def get_csv_writer_and_file(file_path: str, fieldnames: List[str], 
                                 mode: str = 'a') -> tuple:
        """
        Get CSV writer and file handle for streaming writes.
        Useful for keeping file open across multiple writes.
        
        Args:
            file_path: Path to the CSV file
            fieldnames: List of field names for CSV header
            mode: File mode ('w' for write, 'a' for append)
            
        Returns:
            tuple: (csv_writer, file_handle) or (None, None) if error
        """
        try:
            # Ensure directory exists
            dir_path = os.path.dirname(file_path)
            if dir_path:
                os.makedirs(dir_path, exist_ok=True)
            
            file_exists = os.path.exists(file_path)
            file_handle = open(file_path, mode, newline='', encoding='utf-8')
            writer = csv.DictWriter(file_handle, fieldnames=fieldnames)
            
            # Write header if new file or write mode
            if mode == 'w' or (mode == 'a' and not file_exists):
                writer.writeheader()
            
            return writer, file_handle
            
        except Exception as e:
            logger.error(f"Failed to create CSV writer for {file_path}: {e}")
            return None, None


# Backward compatibility: module-level function
def get_csv_file_path(symbol: str, data_type: str = 'LIVE') -> str:
    """
    Generate CSV file path for market data.
    (Backward compatibility wrapper)
    
    Args:
        symbol: Stock symbol
        data_type: Type of data (e.g., 'LIVE', 'HISTORICAL')
        
    Returns:
        str: Full path to CSV file
    """
    return FileUtils.get_csv_file_path(symbol, data_type)

# Module-level logger for backward compatibility
# Standard practice: Use FileUtils.logger in static methods
logger = FileUtils.logger



# ============================================================================
# EXECUTION TRACKER MODULE - SRP Refactored
# ============================================================================

class ExecutionFileManager:
    """Manages execution tracker file operations."""

    @staticmethod
    def get_tracker_file_path(task_name: str) -> Path:
        """Get the tracker file path for a task."""
        temp_dir = Path(os.path.expanduser("~")) / ".trading_api_client_temp"
        temp_dir.mkdir(exist_ok=True, parents=True)
        return temp_dir / f".{task_name}_last_run"

    @staticmethod
    def save_execution_data(tracker_file: Path, execution_data: dict, logger) -> None:
        """Save execution data to file."""
        try:
            with open(tracker_file, 'w') as f:
                json.dump(execution_data, f, indent=2)
            logger.info(f"Recorded execution data to {tracker_file}")
        except Exception as e:
            logger.warning(f"Failed to save execution data: {e}")

    @staticmethod
    def load_execution_data(tracker_file: Path, logger) -> dict:
        """Load execution data from file."""
        if not tracker_file.exists():
            return {}

        try:
            with open(tracker_file, 'r') as f:
                data = json.load(f)
            logger.debug(f"Loaded execution data from {tracker_file}")
            return data
        except Exception as e:
            logger.warning(f"Failed to load execution data: {e}")
            return {}


class ConfigHasher:
    """Handles configuration hashing for change detection."""

    @staticmethod
    def compute_hash(config_dict: dict) -> str:
        """Compute SHA256 hash of configuration dictionary."""
        if not config_dict:
            return ""

        try:
            config_str = json.dumps(config_dict, sort_keys=True, default=str)
            return hashlib.sha256(config_str.encode()).hexdigest()
        except Exception as e:
            logging.getLogger(__name__).warning(f"Failed to compute config hash: {e}")
            return ""


class ExecutionTimeChecker:
    """Handles time-based execution checks."""

    @staticmethod
    def has_run_today(execution_data: dict) -> bool:
        """Check if task ran today."""
        if not execution_data:
            return False

        try:
            last_run = DTH.parse_iso(execution_data['last_run'])
            today = DTH.start_of_day()
            return last_run >= today
        except Exception as e:
            logging.getLogger(__name__).warning(f"Failed to check execution date: {e}")
            return False

    @staticmethod
    def has_run_since(execution_data: dict, hours: int = 24) -> bool:
        """Check if task ran within the last N hours."""
        if not execution_data:
            return False

        try:
            last_run = DTH.parse_iso(execution_data['last_run'])
            cutoff = DTH.hours_ago(hours)
            return last_run >= cutoff
        except Exception as e:
            logging.getLogger(__name__).warning(f"Failed to check execution time: {e}")
            return False

    @staticmethod
    def get_days_since_execution(execution_data: dict) -> int:
        """Get number of days since last execution."""
        if not execution_data:
            return -1

        try:
            last_run = DTH.parse_iso(execution_data['last_run'])
            days_diff = DTH.days_between(DTH.now_local(), last_run)
            return days_diff
        except Exception as e:
            logging.getLogger(__name__).warning(f"Failed to calculate days since execution: {e}")
            return -1


class ExecutionTracker:
    """Track execution of tasks and detect configuration changes."""

    logger = logging.getLogger(f"{__name__}.ExecutionTracker")

    def __init__(self, task_name: str):
        """Initialize tracker for a specific task."""
        self.task_name = task_name
        self.tracker_file = ExecutionFileManager.get_tracker_file_path(task_name)
        self.logger = self._setup_logger()
        self.logger.info(f"Initialized ExecutionTracker for task: {task_name}")
        self.logger.info(f"Tracker file path: {self.tracker_file}")

    def _setup_logger(self):
        """Setup logger for execution tracker."""
        logger_name = f"execution_tracker.{self.task_name}"
        logger = logging.getLogger(logger_name)

        if logger.handlers:
            return logger

        logger.setLevel(logging.INFO)

        logs_dir = Path("logs")
        logs_dir.mkdir(exist_ok=True)

        log_file = logs_dir / f"execution_tracker_{self.task_name}.log"
        file_handler = RotatingFileHandler(
            log_file, maxBytes=10*1024*1024, backupCount=5
        )
        file_formatter = logging.Formatter(
            '%(asctime)s - %(name)s - %(levelname)s - %(message)s',
            datefmt='%Y-%m-%d %H:%M:%S'
        )
        file_handler.setFormatter(file_formatter)
        logger.addHandler(file_handler)

        return logger

    def record_execution(self, config: dict = None) -> None:
        """Record that a task was executed now."""
        config_hash = ConfigHasher.compute_hash(config) if config else ""

        execution_data = {
            'task_name': self.task_name,
            'last_run': DTH.format_iso(),
            'timestamp': DTH.local_timestamp(),
            'config_hash': config_hash,
            'config': config if config else {}
        }

        ExecutionFileManager.save_execution_data(self.tracker_file, execution_data, self.logger)

    def get_last_execution(self) -> dict:
        """Get last execution details."""
        return ExecutionFileManager.load_execution_data(self.tracker_file, self.logger)

    def config_has_changed(self, current_config: dict) -> bool:
        """Check if configuration has changed since last execution."""
        execution = self.get_last_execution()
        if not execution:
            self.logger.info(f"No previous execution found for task: {self.task_name}")
            return True

        try:
            stored_hash = execution.get('config_hash', '')
            current_hash = ConfigHasher.compute_hash(current_config)

            if not stored_hash or not current_hash:
                self.logger.info(f"Config hash missing or empty for task: {self.task_name}")
                return True

            changed = stored_hash != current_hash
            if changed:
                self.logger.info(f"Configuration changed for task: {self.task_name}")
            else:
                self.logger.debug(f"Configuration unchanged for task: {self.task_name}")

            return changed
        except Exception as e:
            self.logger.warning(f"Failed to check config change: {e}")
            return True

    def get_stored_config(self) -> dict:
        """Get the stored configuration from last execution."""
        execution = self.get_last_execution()
        return execution.get('config', {})

    def has_run_today(self) -> bool:
        """Check if task ran today."""
        execution = self.get_last_execution()
        return ExecutionTimeChecker.has_run_today(execution)

    def has_run_since(self, hours: int = 24) -> bool:
        """Check if task ran within the last N hours."""
        execution = self.get_last_execution()
        return ExecutionTimeChecker.has_run_since(execution, hours)

    def should_run(self, check_today: bool = True, current_config: dict = None) -> bool:
        """Determine if task should run."""
        if current_config and self.config_has_changed(current_config):
            self.logger.info(f"Task {self.task_name} should run due to config change")
            return True

        if check_today:
            already_ran = self.has_run_today()
            should_run = not already_ran
            if should_run:
                self.logger.info(f"Task {self.task_name} should run (not run today)")
            else:
                self.logger.info(f"Task {self.task_name} should not run (already run today)")
            return should_run
        else:
            already_ran = self.has_run_since(hours=24)
            should_run = not already_ran
            if should_run:
                self.logger.info(f"Task {self.task_name} should run (not run in last 24 hours)")
            else:
                self.logger.info(f"Task {self.task_name} should not run (already run in last 24 hours)")
            return should_run

    def clear_history(self) -> None:
        """Clear execution history."""
        try:
            if self.tracker_file.exists():
                self.tracker_file.unlink()
                self.logger.info(f"Cleared execution history for task: {self.task_name}")
        except Exception as e:
            self.logger.warning(f"Failed to clear history for {self.task_name}: {e}")

    def get_days_since_execution(self) -> int:
        """Get number of days since last execution."""
        execution = self.get_last_execution()
        return ExecutionTimeChecker.get_days_since_execution(execution)



# ============================================================================
# From: client\utils\cutoff_timer.py
# ============================================================================

"""
CutoffTimer Module

Provides a timer mechanism to schedule automatic shutdown at a specified time.
"""


# SRP COMPLIANT: Single responsibility - cutoff time management
class CutoffTimer:
    """
    Schedule a one-shot stop at a given HH:MM (24h).
    Call start() once after your app is initialized.
    When cutoff is reached, `on_cutoff` is called.
    """
    
    logger = logging.getLogger(f"{__name__}.CutoffTimer")

    def __init__(self, end_hour: int, end_minute: int, on_cutoff: Optional[Callable] = None):
        """Initialize CutoffTimer.
        
        Args:
            end_hour: Hour (0-23) in 24-hour format
            end_minute: Minute (0-59)
            on_cutoff: Callback function to execute when cutoff is reached.
                      Defaults to exiting the process.
        """
        self.end_hour = end_hour
        self.end_minute = end_minute
        self._timer: Optional[threading.Timer] = None

        # Default action: exit process
        if on_cutoff is None:
            self.on_cutoff = self._default_on_cutoff
        else:
            self.on_cutoff = on_cutoff

    def _seconds_until_cutoff(self) -> float:
        """Calculate seconds remaining until cutoff time.
        
        Returns:
            float: Seconds until cutoff. 0 if cutoff time has passed.
        """
        now = DTH.now_local()
        target = now.replace(
            hour=self.end_hour,
            minute=self.end_minute,
            second=0,
            microsecond=0
        )
        if target <= now:
            # already past cutoff -> 0 sec
            return 0.0
        delta = target - now
        return delta.total_seconds()

    def _default_on_cutoff(self) -> None:
        """Default cutoff action: exit gracefully."""
        logger.info("[CUTOFF] Cutoff time reached, exiting gracefully.")
        logger.info("[CUTOFF] Terminating all threads and exiting process...")
        
        os._exit(0)  # Force immediate process termination (kills all threads)

    def _fire(self) -> None:
        """Execute the cutoff callback."""
        logger.info("[CUTOFF] Cutoff timer fired, executing callback...")
        self.on_cutoff()

    def start(self) -> None:
        """Start the cutoff timer.
        
        Schedules a timer that will trigger the cutoff callback
        at the specified time.
        """
        delay = self._seconds_until_cutoff()
        logger.info(f"[CUTOFF] Checking cutoff time: {self.end_hour:02d}:{self.end_minute:02d}")
        self.logger.info(f"[CUTOFF] Current time: {DTH.format_time_only()}")
        logger.info(f"[CUTOFF] Seconds until cutoff: {delay:.0f}")
        
        if delay > 0:
            self._timer = threading.Timer(delay, self._fire)
            self._timer.daemon = False  # Important: must not be daemon so cutoff still fires
            self._timer.start()
            logger.info(f"[CUTOFF] Timer scheduled for {self.end_hour:02d}:{self.end_minute:02d} (in {delay:.0f} seconds)")
        else:
            logger.warning(f"[CUTOFF] Cutoff time {self.end_hour:02d}:{self.end_minute:02d} has already passed")

    def cancel(self) -> None:
        """Cancel the cutoff timer if it's running."""
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
            self.logger.info("[CUTOFF] Cutoff timer cancelled")
        else:
            self.logger.debug("[CUTOFF] No cutoff timer to cancel")   
    

# Module-level logger for backward compatibility
logger = CutoffTimer.logger


# ============================================================================
# From: client\utils\health_check_monitor.py
# ============================================================================

"""
Health Check Monitor - Generic monitoring logic for restarting processes.
Can be used to monitor any thread or process and restart it if it stops.
"""


# SRP COMPLIANT: Single responsibility - health monitoring
class HealthCheckMonitor:
    """
    Generic health check monitor that periodically checks if a process is running
    and restarts it if not. Designed to be reusable across different monitoring scenarios.
    """
    
    logger = logging.getLogger(f"{__name__}.HealthCheckMonitor")

    def __init__(self, check_function: Callable[[], bool], restart_function: Callable[[], None],
                 interval: int = 300, name: str = "health_check"):
        """
        Initialize the health check monitor.

        Args:
            check_function: Callable that returns True if the monitored process is running
            restart_function: Callable to restart the monitored process
            interval: Time in seconds between health checks (default 5 minutes)
            name: Name for logging purposes
        """
        self.check_function = check_function
        self.restart_function = restart_function
        self.interval = interval
        self.name = name

        self.thread: threading.Thread = None
        self.stop_event = threading.Event()

    def start(self) -> None:
        """Start the health check monitoring thread."""
        if self.thread and self.thread.is_alive():
            logger.info(f"{self.name} monitor already running")
            return

        self.stop_event.clear()
        self.thread = threading.Thread(
            target=self._monitor_loop,
            daemon=False,
            name=self.name
        )
        self.thread.start()
        logger.info(f"[THREAD START] {self.name} monitor started (ID: {self.thread.ident}, interval: {self.interval}s)")

    def stop(self) -> None:
        """Stop the health check monitoring thread."""
        if not self.thread or not self.thread.is_alive():
            logger.info(f"{self.name} monitor not running")
            return

        logger.info(f"[THREAD STOP] Stopping {self.name} monitor...")
        self.stop_event.set()
        self.thread.join(timeout=5)
        if self.thread.is_alive():
            logger.warning(f"[THREAD TIMEOUT] {self.name} monitor did not stop gracefully after 5s")
        else:
            logger.info(f"[THREAD STOPPED] {self.name} monitor stopped successfully")

    def _monitor_loop(self) -> None:
        """Main monitoring loop that runs in a separate thread."""
        logger.info(f"{self.name} monitor thread is now running")

        while not self.stop_event.is_set():
            try:
                # Wait for the configured interval
                if self.stop_event.wait(timeout=self.interval):
                    # Stop event was set, exit gracefully
                    break

                # Check if the monitored process is still running
                if not self.check_function():
                    logger.warning(f"{self.name}: Monitored process stopped unexpectedly! Restarting...")
                    try:
                        self.restart_function()
                        logger.info(f"{self.name}: Process restarted successfully")
                    except Exception as restart_error:
                        logger.error(f"{self.name}: Failed to restart process: {restart_error}", exc_info=True)
                else:
                    logger.debug(f"{self.name}: Process is running normally")

            except Exception as e:
                self.logger.error(f"{self.name}: Health check error: {e}", exc_info=True)
        
        self.logger.info(f"[THREAD STOPPED] {self.name} monitor thread stopped gracefully")

# Module-level logger for backward compatibility
logger = HealthCheckMonitor.logger

# ============================================================================
# From: client\utils\program_manager.py
# ============================================================================

"""
Generic program restart/restart manager.
Can be used by any Python module to restart itself or any other Python script.
"""


# SRP COMPLIANT: Single responsibility - program lifecycle management
class ProgramManager:
    """Manages program restart and lifecycle."""
    
    logger_class = logging.getLogger(f"{__name__}.ProgramManager")
    
    def __init__(self, logger: Optional[logging.Logger] = None):
        """
        Initialize ProgramManager.
        
        Args:
            logger: Logger instance (optional, creates one if not provided)
        """
        self.logger = logger or logging.getLogger(__name__)
    
    def restart_program(self, script_path: Optional[str] = None, delay: int = 5, args: Optional[list] = None):
        """
        Restart the current program or specified script.
        
        Args:
            script_path: Path to script to restart. If None, uses sys.argv[0]
            delay: Seconds to wait before restart (default: 5)
            args: Additional arguments to pass to the script (list of strings)
        """
        self.logger.info("=" * 60)
        self.logger.info("CRITICAL ERROR - Restarting program...")
        self.logger.info("=" * 60)

        python_exe = sys.executable
        if script_path is None:
            script_path = sys.argv[0]
        script_path = os.path.abspath(script_path)

        if not os.path.exists(script_path):
            raise FileNotFoundError(f"Restart script not found: {script_path}")

        cmd_args = [python_exe, script_path]
        if args:
            cmd_args.extend(args)
        
        self.logger.info(f"arguments: {cmd_args},  Waiting {delay} seconds before restart...")
        time.sleep(delay)
            
        # proc = subprocess.Popen(cmd_args, creationflags=subprocess.DETACHED_PROCESS, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=os.getcwd())
        try:
            # Call the launch_python_program.bat
            # self.restart_application(10)  
            # 'D:\NS\trading_api_client\install_monitor\.venv\Scripts\pythonw.exe' 'D:\NS\trading_api_client\install_monitor\.venv\Lib\site-packages\client\live_data_fetch_controller.py'

            self.start_live_data_fetcher()
        except Exception as e:
            self.logger.error(f"Failed to restart program: {e}", exc_info=True)
            raise e          


    
    def start_live_data_fetcher(self):
        try:  
            script_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            self.logger.info(f"Script directory: {script_dir}")
            
            # The bat file is located in the same directory as this script when installed
            bat_path = os.path.join(script_dir, 'launch_python_program.bat')

            if os.path.exists(bat_path):
                self.logger.info(f"Bat file exists at: {bat_path}")
                subprocess.Popen(bat_path, shell=True)  
            else:
                self.logger.error(f"Bat file does not exist at: {bat_path}")

        except Exception as e:
            self.logger.error(f"Error in test_bat(): {e}", exc_info=True)
    
    def restart_application(self, delay: int = 5):
        """
        Restart the current Python application, regardless of
        which module calls this function.
        """
        self.logger.critical("Application restart requested")
        self.logger.info("Restarting in %s seconds...", delay)

        time.sleep(delay)

        python = sys.executable
        args = sys.argv[:]

        self.logger.info("sys.executable: %s", python)
        self.logger.info("sys.argv: %s", args)

        # Handle `python -m module` case
        # if len(args) >= 2 and args[0] == "-m":
        #     self.logger.info(f"Restarting using -m module argument {args[1]}")
        #     os.execv(python, [python, "-m", args[1]])
        # else:
        #     self.logger.info(f"Restarting using script path argument {args[0]}")
 
        cmd = os.environ.get("LIVE_FETCHER")
        if not cmd:
            self.logger.error("LIVE_FETCHER not set — cannot restart")
            return

        self.logger.info("Restarting using command: %s", cmd)

        subprocess.Popen(cmd, shell=True)
        # os._exit(0)
    
    def restart_current_program(self, delay: int = 5):
        """
        Restart the currently running program (sys.argv[0]).
        
        Args:
            delay: Seconds to wait before restart (default: 5)
        """
        self.restart_program(script_path=None, delay=delay)



# ============================================================================
# From: client\utils\watchdog.py
# ============================================================================

"""
Watchdog class for monitoring operations and key updates.
Restarts program on timeouts or idle periods based on retry config.
"""

# from .program_manager import ProgramManager  # Already in same file
# # from .config import Config  # Already in same file  # Already in same file


# SRP COMPLIANT: Single responsibility - process monitoring and restart
class Watchdog:
    """
    Watchdog that monitors operations and key updates, restarting program on timeouts or idle periods.
    """
    
    logger_class = logging.getLogger(f"{__name__}.Watchdog")

    def __init__(self, logger: Optional[logging.Logger] = None, test_mode: bool = False):
        self.logger = logger or logging.getLogger(__name__)
        self.program_manager = ProgramManager(logger=self.logger)
        self.config = Config()

        # Key monitoring state
        self.key_last_updates: Dict[str, float] = {}
        self.idle_monitor_timer: Optional[threading.Timer] = None
        self.is_monitoring_idle = False
        
        # Test mode flag
        self.test_mode = test_mode
        self.restart_triggered = False

        self.logger.info("Watchdog initialized")

    def update_key(self, key: str) -> None:
        """Update the last update timestamp for a key."""
        self.key_last_updates[key] = time.time()
        self.logger.debug(f"Updated key '{key}'")

    def start_idle_monitoring(self) -> None:
        """Start monitoring for idle keys that exceed the timeout period."""
        if self.is_monitoring_idle:
            return

        self.is_monitoring_idle = True
        self.logger.info(f"Starting idle monitoring (timeout: {self.config.RETRY_IDLE_TIMEOUT}s)")

        def check_idle():
            if not self.is_monitoring_idle:
                return

            current_time = time.time()
            stale_keys = [(k, current_time - t) for k, t in self.key_last_updates.items()
                         if current_time - t > self.config.RETRY_IDLE_TIMEOUT]

            if stale_keys:
                self.logger.error(f"IDLE TIMEOUT: {len(stale_keys)} key(s) stale")
                for key, age in stale_keys:
                    self.logger.error(f"  '{key}': {age:.1f}s old")
                self.is_monitoring_idle = False
                if self.test_mode:
                    self.restart_triggered = True
                else:
                    self.program_manager.restart_current_program(delay=2)
            else:
                self.idle_monitor_timer = threading.Timer(self.config.RETRY_IDLE_TIMEOUT / 4, check_idle)
                self.idle_monitor_timer.daemon = True
                self.idle_monitor_timer.start()

        self.idle_monitor_timer = threading.Timer(self.config.RETRY_IDLE_TIMEOUT / 4, check_idle)
        self.idle_monitor_timer.daemon = True
        self.idle_monitor_timer.start()

    def stop_idle_monitoring(self) -> None:
        """Stop idle monitoring."""
        if self.idle_monitor_timer and self.idle_monitor_timer.is_alive():
            self.idle_monitor_timer.cancel()
        self.is_monitoring_idle = False
        self.logger.info("Idle monitoring stopped")

    def get_status(self) -> Dict[str, Any]:
        """Get current watchdog status."""
        current_time = time.time()
        key_status = {
            k: {
                'age': current_time - t,
                'stale': current_time - t > self.config.RETRY_IDLE_TIMEOUT
            } for k, t in self.key_last_updates.items()
        }

        return {
            'is_monitoring_idle': self.is_monitoring_idle,
            'keys': key_status,
            'idle_timeout': self.config.RETRY_IDLE_TIMEOUT
        }

    def cleanup(self):
        """Clean up watchdog resources."""
        self.stop_idle_monitoring()
        self.logger.info("Watchdog cleanup complete")


# ============================================================================
# From: client\utils\historical_data_fetcher.py
# ============================================================================

class HistoricalDataFetcher:
    """Fetches historical data for symbols."""
    
    logger = logging.getLogger(f"{__name__}.HistoricalDataFetcher")
    
    def __init__(self):
        self.config = Config()
        self.priceWatcher = PriceWatcher('history')
        self.sql_data_manager: Dict[str, HistoryDataManager] = {}
        
        # Get symbols from config - defaults to empty list if not configured
        self.symbols = self.config.HISTORICAL_SYMBOLS or []
        if self.symbols:
            self.logger.info(f"HistoricalDataFetcher using configured symbols: {self.symbols}")       
        
        # Initialize HistoryDataManager for historical data logging
        try:
            self.history_manager = HistoryDataManager()
            self.logger.info(f"HistoryDataManager initialized successfully")
            for symbol in self.symbols:
                symbol_name = symbol.split(':')[-1] if ':' in symbol else symbol
                self.sql_data_manager[symbol_name] = HistoryDataManager(db_file = f"{symbol_name}.db")

        except Exception as e:
            logger.error(f"Failed to initialize HistoryDataManager: {e}")
            self.history_manager = None    

    def insert_historical_data_to_db(self, data: list, symbol: str) -> bool:
        """Insert historical data to the database using HistoryDataManager.
        
        Args:
            data: List of dicts with historical data
            symbol: Stock symbol
            
        Returns:
            bool: True if insertion successful, False otherwise
        """
        try:
            if not data or len(data) == 0:
                logger.warning(f"No data to insert for {symbol}")
                return False
            
            # Check if HistoryDataManager is available
            if self.history_manager is None:
                logger.error(f"HistoryDataManager not available for {symbol}")
                return False
            
            # Use HistoryDataManager's insert_historical_data method
            self.history_manager.insert_historical_data(data)
            logger.info(f"Successfully logged {len(data)} historical data records to database for {symbol}")
            
            if self.sql_data_manager is None:
                logger.error(f"HistoryDataManager not available for {symbol}")
                return False

            symbol_name = symbol.split(':')[-1] if ':' in symbol else symbol
            if symbol_name not in self.sql_data_manager:
                logger.error(f"No HistoryDataManager instance for {symbol}")
                return False
            
            # For tick data or price snapshots
            dmg: HistoryDataManager = self.sql_data_manager[symbol_name]
            insert_status = dmg.insert_historical_data(data)
            logger.debug(f"Logged live price to database for {symbol} - Status: {insert_status}")

            return True
            
        except Exception as e:
            logger.error(f"Error in insert_historical_data_to_db for {symbol}: {e}")
            logger.error(f"Traceback: {traceback.format_exc()}")
            return False

    def fetch_historical_data(self) -> None:
        """Fetch historical data for all configured symbols."""
        historical_data_enabled = config.HISTORICAL_DATA_ENABLED
        if not historical_data_enabled:
            logger.info("Historical data fetching is disabled")
            return

        if not self.symbols:
            logger.warning("No symbols available for historical data fetch")
            return

        historical_backdays_start = config.HISTORICAL_BACKDAYS_START
        historical_backdays = config.HISTORICAL_BACKDAYS
        historical_duration = config.HISTORICAL_DURATION
        
        logger.info(f"--> Starting historical data fetch for {len(self.symbols)} symbols: {self.symbols}")

        for index, historical_symbol in enumerate(self.symbols):
            try:
                self._fetch_historical_data_for_symbol(historical_symbol, historical_backdays_start, historical_backdays, historical_duration)
                logger.info(f"Index: {index} Completed historical data fetch for symbols: {self.symbols}")
            except Exception as e:
                logger.error(f"Index: {index} Error fetching historical data for symbol {historical_symbol}: {e}")
        logger.info(f"<-- Completed historical data fetch for {len(self.symbols)} symbols: {self.symbols}")
        
        # Fetch option chain historical data if enabled
        self._fetch_option_chain_historical_data()


    def _fetch_historical_data_for_symbol(self, historical_symbol: str, historical_backdays_start: int,
                                          historical_backdays: int, historical_duration: int) -> None:
        """Fetch and save historical data for a single symbol.
        
        Args:
            historical_symbol: Symbol to fetch data for
            historical_backdays_start: Skip this many recent days (0 = start from today)
            historical_backdays: Number of days to fetch going further back
            historical_duration: Duration interval in minutes
        """
        if not historical_symbol:
            logger.warning("Historical symbol not provided")
            return

        if not self.priceWatcher:
            logger.warning(f"Historical symbol {historical_symbol} not in available watchers")
            return

        # Get CSV file path using utility function
        file_path = FileUtils.get_csv_file_path(historical_symbol, data_type='HISTORY')

        try:
            # Calculate full date range
            # backdays_start: offset from today where fetch window ends (0 = today)
            # backdays: how many days to fetch going back from that offset
            today = DTH.now_local().date()
            end_date = DTH.add_days(today, -historical_backdays_start)
            overall_end = DTH.combine_date_time(end_date, DTH.time(15, 30))
            overall_start = DTH.combine_date_time(DTH.add_days(end_date, -historical_backdays), DTH.time(9, 0))
            logger.info(f"[{historical_symbol}] Fetch range: {DTH.add_days(end_date, -historical_backdays)} → {end_date} (skip={historical_backdays_start}d, fetch={historical_backdays}d)")

            # Split into monthly chunks (30-day windows) to stay within API limits
            CHUNK_DAYS = 30
            all_candles = []
            chunk_start = overall_start
            chunk_num = 0
            while chunk_start < overall_end:
                chunk_end = min(
                    DTH.combine_date_time(DTH.add_days(chunk_start.date(), CHUNK_DAYS), DTH.time(15, 30)),
                    overall_end
                )
                period_start = int(chunk_start.timestamp())
                period_end = int(chunk_end.timestamp())
                chunk_num += 1
                logger.info(f"[{historical_symbol}] Chunk {chunk_num}: {chunk_start.date()} → {chunk_end.date()} ({historical_duration}min)")

                chunk_data = self.priceWatcher.get_historical_data(
                    symbol=historical_symbol,
                    resolution=str(historical_duration),
                    date_format="0",
                    period_start=period_start,
                    period_end=period_end
                )
                if isinstance(chunk_data, list) and chunk_data:
                    all_candles.extend(chunk_data)
                    logger.info(f"[{historical_symbol}] Chunk {chunk_num}: got {len(chunk_data)} candles (total so far: {len(all_candles)})")
                elif isinstance(chunk_data, str):
                    logger.warning(f"[{historical_symbol}] Chunk {chunk_num} error: {chunk_data}")

                chunk_start = DTH.combine_date_time(DTH.add_days(chunk_end.date(), 1), DTH.time(9, 0))

            historical_data = all_candles
            logger.info(f"[{historical_symbol}] Total candles fetched across {chunk_num} chunks: {len(historical_data)}")

            if historical_data:
                logger.info(f"Fetched {len(historical_data)} historical records for {historical_symbol}")
                
                # Convert list of lists to list of dicts if necessary
                converted_data = historical_data
                if historical_data and isinstance(historical_data, list) and len(historical_data) > 0:
                    if isinstance(historical_data[0], (list, tuple)):
                        # Data is in list/tuple format, convert to dict
                        # Common fields for stock historical data
                        dict_data = []
                        for row in historical_data:
                            if isinstance(row, (list, tuple)) and len(row) >= 5:
                                # Typical format: [timestamp, open, high, low, close, volume, oi]
                                dict_data.append({
                                    'timestamp': row[0] if len(row) > 0 else None,
                                    'open': row[1] if len(row) > 1 else None,
                                    'high': row[2] if len(row) > 2 else None,
                                    'low': row[3] if len(row) > 3 else None,
                                    'close': row[4] if len(row) > 4 else None,
                                    'volume': row[5] if len(row) > 5 else None,
                                    'oi': row[6] if len(row) > 6 else None,
                                    'symbol': historical_symbol
                                })
                        converted_data = dict_data
                
                # Log historical data to database using internal method
                try:
                    self.insert_historical_data_to_db(converted_data, historical_symbol)
                except Exception as e:
                    logger.error(f"Error logging historical data to database for {historical_symbol}: {e}")
                logger.error(f"Traceback: {traceback.format_exc()}")
                if config.HISTORICAL_CSV_EXPORT_ENABLED:
                    try:
                        # Use FileUtils to save CSV
                        success = FileUtils.save_dict_list_to_csv(converted_data, file_path, mode='w')
                        if success:
                            logger.info(f"Saved historical data to CSV: {file_path}")
                        else:
                            logger.warning(f"Failed to save historical data to CSV: {file_path}")
                    except Exception as e:
                        logger.error(f"Failed to save historical data to CSV: {e}")
            else:
                logger.warning(f"No historical data received for {historical_symbol}")

        except Exception as e:
            logger.error(f"Failed to fetch historical data for {historical_symbol}: {e}")
            logger.error(f"Historical data fetch failed - symbol: {historical_symbol}, backdays_start: {historical_backdays_start}, backdays: {historical_backdays}, duration: {historical_duration}min")

    def _fetch_option_chain_historical_data(self) -> None:
        """Fetch option chain historical data for all configured underlyings."""
        if not config.OPTION_CHAIN_HISTORY_ENABLED:
            logger.info("Option chain historical data fetching is disabled")
            return

        underlyings = config.OPTION_CHAIN_HISTORY_UNDERLYINGS
        if not underlyings:
            logger.warning("No underlyings configured for option chain historical data fetch")
            return

        backdays_start = config.OPTION_CHAIN_HISTORY_BACKDAYS_START
        backdays = config.OPTION_CHAIN_HISTORY_BACKDAYS
        resolution = config.OPTION_CHAIN_HISTORY_RESOLUTION
        num_strikes = config.OPTION_CHAIN_HISTORY_NUM_STRIKES
        option_type = config.OPTION_CHAIN_HISTORY_OPTION_TYPE
        auto_insert = config.OPTION_CHAIN_HISTORY_AUTO_INSERT

        logger.info(f"--> Starting option chain historical data fetch for {len(underlyings)} underlyings: {underlyings}")
        logger.info(f"    Configuration: backdays_start={backdays_start}, backdays={backdays}, resolution={resolution}, num_strikes={num_strikes}, option_type={option_type}, auto_insert={auto_insert}")

        for index, underlying in enumerate(underlyings):
            try:
                logger.info(f"[{index+1}/{len(underlyings)}] Fetching option chain history for {underlying}")
                
                # Use HistoryDataManager to fetch option chain history
                result_dict = self.history_manager.fetch_multiple_option_strikes_history(
                    underlying=underlying,
                    backdays_start=backdays_start,
                    backdays=backdays,
                    resolution=resolution,
                    num_strikes=num_strikes,
                    option_type=option_type,
                    auto_insert=auto_insert
                )
                
                if result_dict and len(result_dict) > 0:
                    # result_dict is {symbol: DataFrame}
                    total_records = sum(len(df) for df in result_dict.values())
                    num_symbols = len(result_dict)
                    logger.info(f"Successfully fetched option chain history for {underlying}: {total_records} records across {num_symbols} option contracts")
                else:
                    logger.warning(f"No option chain historical data received for {underlying}")
                    
            except Exception as e:
                logger.error(f"[{index+1}/{len(underlyings)}] Error fetching option chain history for {underlying}: {e}")
                logger.error(f"Traceback: {traceback.format_exc()}")

        logger.info(f"<-- Completed option chain historical data fetch for {len(underlyings)} underlyings")


# ============================================================================
# From: client\utils\live_price_fetcher.py
# ============================================================================

class LivePriceFetcher:
    """Manage live price subscriptions and logging from Fyers."""
    
    logger = logging.getLogger(f"{__name__}.LivePriceFetcher")

    def __init__(self, watchdog=None):
        """
        Initialize Live Price Fetcher.
        
        Args:
            watchdog: Watchdog instance for monitoring activity
        """
        self.watchdog = watchdog
        self.price_watcher = PriceWatcher('live')
        self.sql_data_manager: Dict[str, HistoryDataManager] = {}
        
        # Get symbols from config - defaults to empty list if not configured
        self.symbols = config.LIVE_DATA_SYMBOLS or []
        if self.symbols:
            logger.info(f"LivePriceFetcher using configured symbols: {self.symbols}")
                
        # Initialize HistoryDataManager for live data logging
        try:
            for symbol in self.symbols:
                symbol_name = symbol.split(':')[-1] if ':' in symbol else symbol
                self.sql_data_manager[symbol_name] = HistoryDataManager(db_file = f"{symbol_name}.db")
            logger.info(f"HistoryDataManager initialized for live price logging")
        except Exception as e:
            logger.error(f"Failed to initialize HistoryDataManager: {e}")
            self.sql_data_manager = None
        
        # Track subscribed symbols
        self.subscribed_symbols = set()
        self.active_subscriptions = {}  # {symbol: callback}
    
        
    def insert_live_price_to_db(self, data: Dict[str, Any], symbol: str) -> bool:
        """
        Insert live price data to the database and CSV using HistoryDataManager.
        
        Args:
            data: Dictionary with live price data
            symbol: Stock symbol
            
        Returns:
            bool: True if insertion successful, False otherwise
        """
        try:
            if not data or not symbol:
                logger.warning(f"No data to insert for {symbol}")
                return False           
            

            # Check if HistoryDataManager is available
            if self.sql_data_manager is None:
                logger.error(f"HistoryDataManager not available for {symbol}")
                return False

            symbol_name = symbol.split(':')[-1] if ':' in symbol else symbol
            if symbol_name not in self.sql_data_manager:
                logger.error(f"No HistoryDataManager instance for {symbol}")
                return False
            
            # Use HistoryDataManager's insert method
            # For tick data or price snapshots
            dmg: HistoryDataManager = self.sql_data_manager[symbol_name]
            insert_status = dmg.insert_historical_data([data], 'live_data')
            logger.info(f"Logged live price to database for {symbol} - Status: {insert_status}")
            
            # Save to CSV if enabled
            if config.LIVE_DATA_CSV_EXPORT_ENABLED:
                self._save_live_price_to_csv(data, symbol)
            
            return True
            
        except Exception as e:
            logger.error(f"Error in insert_live_price_to_db for {symbol}: {e}")
            logger.error(f"Traceback: {traceback.format_exc()}")
            return False
    
    def _save_live_price_to_csv(self, data: Dict[str, Any], symbol: str) -> None:
        """
        Save live price data to CSV file.
        
        Args:
            data: Dictionary with live price data
            symbol: Stock symbol
        """
        try:
            # Get CSV file path and append data using FileUtils
            file_path = FileUtils.get_csv_file_path(symbol, data_type='LIVE')
            FileUtils.append_dict_to_csv(data, file_path)
            
        except Exception as e:
            logger.error(f"Error saving live price to CSV for {symbol}: {e}")
            logger.error(f"Traceback: {traceback.format_exc()}")

    def _convert_live_price_message(self, symbol: str, message: Dict[str, Any]) -> Dict[str, Any]:
        """
        Convert Fyers WebSocket message to database format.
        
        Args:
            symbol: Stock symbol
            message: Raw message from Fyers WebSocket
            
        Returns:
            dict: Formatted data for database insertion
        """
        try:
            timestamp = DTH.utc_timestamp_int()
            
            # Convert message to database format
            converted_data = {
                'timestamp': timestamp,
                'symbol': symbol,
                'ltp': message.get('ltp', 0),
                'bid': message.get('bid_price', message.get('bid', 0)),
                'ask': message.get('ask_price', message.get('ask', 0)),
                'open': message.get('open_price', message.get('open', 0)),
                'high': message.get('high_price', message.get('high', 0)),
                'low': message.get('low_price', message.get('low', 0)),
                'close': message.get('prev_close_price', message.get('close', 0)),
                'volume': message.get('vol_traded_today', message.get('volume', 0)),
                'change': message.get('ch', message.get('change', 0)),
                'changep': message.get('chp', message.get('changep', 0)),
                'atp': message.get('avg_trade_price', message.get('atp', 0)),
                'spread': message.get('spread', 0),
                'exchange': message.get('exchange', ''),
                'created_at': DTH.format_iso()
            }
            
            return converted_data
        
        except Exception as e:
            logger.error(f"Error converting live price message for {symbol}: {e}")
            return {}

    def _live_price_callback(self, symbol: str, message: Dict[str, Any]) -> None:
        """
        Handle live price updates from WebSocket.
        
        Args:
            symbol: Stock symbol
            message: Price update message from Fyers
        """
        try:
            if self.watchdog:
                self.watchdog.update_key(f"live_price_{symbol}")
            
            if not message:
                logger.warning(f"Empty message received for {symbol}")
                return
            
            ltp = message.get('ltp', 0)
            logger.info(f"[LIVE PRICE] {symbol}: LTP = {ltp}")
            
            # Convert message to database format
            converted_data = self._convert_live_price_message(symbol, message)
            
            if not converted_data:
                logger.warning(f"Failed to convert message for {symbol}")
                return
            
            # Log to database if enabled
            if config.LIVE_DATA_ENABLED:
                self.insert_live_price_to_db(converted_data, symbol)
            
            # Additional processing can be added here
            # e.g., price analysis, alerts, etc.
        
        except Exception as e:
            logger.error(f"Error in live price callback for {symbol}: {e}")
            logger.error(f"Traceback: {traceback.format_exc()}")

    def subscribe_to_live_prices(self) -> None:
        """
        Subscribe to live price updates for all configured symbols.
        Uses WebSocket connection to stream real-time prices.
        """
        if not self.symbols:
            logger.warning("No symbols configured for live price subscription")
            return
        
        logger.info(f"Starting live price subscriptions for {len(self.symbols)} symbols: {self.symbols}")
        
        try:
            # Check if symbol exists in watchers
            if not self.price_watcher:
                logger.warning("Price watcher not available")
                return
            
            # Check if all symbols are already subscribed
            if all(symbol in self.subscribed_symbols for symbol in self.symbols):
                logger.debug("All symbols already subscribed")
                return
            
            # Subscribe to live prices for all symbols
            success = self.price_watcher.subscribe_to_price(
                self.symbols, self._live_price_callback           
            )
            
            if success:
                for symbol in self.symbols:
                    self.subscribed_symbols.add(symbol)
                logger.info(f"Subscribed to live prices for {self.symbols}")
            else:
                logger.warning(f"Failed to subscribe to live prices for {self.symbols}")
        
        except Exception as e:
            logger.error(f"Error subscribing to symbols: {e}")
            logger.error(f"Traceback: {traceback.format_exc()}")

    def unsubscribe_from_live_prices(self) -> None:
        """
        Unsubscribe from live price updates for all symbols.
        Closes WebSocket connection and stops price streaming.
        """
        logger.info(f"Stopping live price subscriptions for {len(self.subscribed_symbols)} symbols")
        
        for symbol in list(self.subscribed_symbols):
            try:
                if not self.price_watcher:
                    logger.warning(f"Symbol {symbol} not in available watchers")
                    self.subscribed_symbols.discard(symbol)
                    self.active_subscriptions.pop(symbol, None)
                    continue
                
                # Unsubscribe from live prices
                success = self.price_watcher.unsubscribe_from_price(symbol)
                
                if success:
                    self.subscribed_symbols.discard(symbol)
                    self.active_subscriptions.pop(symbol, None)
                    logger.info(f"Unsubscribed from live prices for {symbol}")
                else:
                    logger.warning(f"Failed to unsubscribe from {symbol}")
            
            except Exception as e:
                logger.error(f"Error unsubscribing from {symbol}: {e}")
                # Force remove even if unsubscribe failed
                self.subscribed_symbols.discard(symbol)
                self.active_subscriptions.pop(symbol, None)
        
        logger.info("All live price subscriptions stopped")

    def subscribe_with_custom_callback(self, symbol: str, callback: Callable[[str, Dict[str, Any]], None]) -> bool:
        """
        Subscribe to live prices with a custom callback function.
        
        Args:
            symbol: Stock symbol to subscribe to
            callback: Custom callback function(symbol, message)
            
        Returns:
            bool: True if subscription successful, False otherwise
        """
        try:
            if not self.price_watcher:
                logger.warning(f"Symbol {symbol} not in available watchers")
                return False
            
            if symbol in self.subscribed_symbols:
                logger.warning(f"Symbol {symbol} already subscribed")
                return False
            
            # Subscribe with custom callback
            success = self.price_watcher.subscribe_to_price(symbol, callback)
            
            if success:
                self.subscribed_symbols.add(symbol)
                self.active_subscriptions[symbol] = callback
                logger.info(f"Subscribed to live prices for {symbol} with custom callback")
                return True
            else:
                logger.warning(f"Failed to subscribe to {symbol} with custom callback")
                return False
        
        except Exception as e:
            logger.error(f"Error subscribing to {symbol} with custom callback: {e}")
            return False

    def unsubscribe_with_custom_callback(self, symbol: str) -> bool:
        """
        Unsubscribe from live prices for a specific symbol.
        
        Args:
            symbol: Stock symbol to unsubscribe from
            
        Returns:
            bool: True if unsubscription successful, False otherwise
        """
        try:
            if not self.price_watcher:
                logger.warning(f"Symbol {symbol} not in available watchers")
                return False
            
            if symbol not in self.subscribed_symbols:
                logger.warning(f"Symbol {symbol} not subscribed")
                return False
            
            # Unsubscribe from live prices
            success = self.price_watcher.unsubscribe_from_price(symbol)
            
            if success:
                self.subscribed_symbols.discard(symbol)
                self.active_subscriptions.pop(symbol, None)
                logger.info(f"Unsubscribed from live prices for {symbol}")
                return True
            else:
                logger.warning(f"Failed to unsubscribe from {symbol}")
                return False
        
        except Exception as e:
            logger.error(f"Error unsubscribing from {symbol}: {e}")
            return False

    def get_subscription_status(self) -> Dict[str, Any]:
        """
        Get current subscription status.
        
        Returns:
            dict: Status information about live price subscriptions
        """
        return {
            'total_symbols': len(self.symbols),
            'subscribed_count': len(self.subscribed_symbols),
            'subscribed_symbols': list(self.subscribed_symbols),
            'configured_symbols': self.symbols,
            'history_manager_available': self.sql_data_manager is not None,
            'active_subscriptions': list(self.active_subscriptions.keys())
        }

    def cleanup(self) -> None:
        """
        Clean up resources and close all subscriptions.
        """
        try:
            logger.info("Cleaning up LivePriceFetcher resources...")
            self.unsubscribe_from_live_prices()
            self.subscribed_symbols.clear()
            self.active_subscriptions.clear()
            
            logger.info("LivePriceFetcher cleanup complete")
        except Exception as e:
            logger.error(f"Error during cleanup: {e}")
            logger.error(f"Traceback: {traceback.format_exc()}")



# ============================================================================
# From: client\utils\option_chain_api.py
# ============================================================================

"""
Option Chain API - Flask REST API for monitoring control.
Provides endpoints to start, stop, and manage option chain monitoring.
"""


class OptionChainAPI:
    """Flask API class for option chain monitoring control."""
    
    logger = logging.getLogger(f"{__name__}.OptionChainAPI")
    config = Config()

    def __init__(self, monitor: "OptionChainMonitor"):
        """Initialize API with monitor instance.

        Args:
            monitor: OptionChainMonitor instance
        """
        self.monitor = monitor
        self.app = Flask(__name__)
        self.app.config['JSON_SORT_KEYS'] = False
        self.app.config['JSON_AS_ASCII'] = False
        # Disable Flask default logging to avoid duplicate logs
        flask_log = logging.getLogger('werkzeug')
        flask_log.setLevel(logging.WARNING)
        self._setup_routes()

    def _setup_routes(self) -> None:
        """Setup Flask routes."""
        self.app.add_url_rule('/api/health', 'health_check', self.health_check, methods=['GET'])
        self.app.add_url_rule('/api/start', 'start_monitor', self.start_monitor, methods=['POST'])
        self.app.add_url_rule('/api/add-symbol', 'add_symbol', self.add_symbol, methods=['POST'])
        self.app.add_url_rule('/api/stop', 'stop_monitor', self.stop_monitor, methods=['POST'])
        self.app.add_url_rule('/api/status', 'get_status', self.get_status, methods=['GET'])
        
        # Error handlers
        self.app.register_error_handler(404, self._handle_404)
        self.app.register_error_handler(500, self._handle_500)
    
    def _handle_404(self, error):
        """Handle 404 errors."""
        return jsonify({
            'status': 'error',
            'message': 'Endpoint not found',
            'available_endpoints': ['/api/health', '/api/start', '/api/add-symbol', '/api/stop', '/api/status']
        }), 404
    
    def _handle_500(self, error):
        """Handle 500 errors."""
        logger.error(f"Internal server error: {error}", exc_info=True)
        return jsonify({
            'status': 'error',
            'message': 'Internal server error'
        }), 500
    
    def health_check(self):
        """Health check endpoint."""
        return jsonify({
            'status': 'healthy',
            'timestamp': DTH.format_iso(),
            'monitor_running': self.monitor.monitor_running
        }), 200

    def start_monitor(self):
        """Start the monitor with optional config.

        Request body (new format):
        {
            "symbol_config": {
                "NSE:NIFTY50-INDEX": {"poll_seconds": [0, 30], "strikes": 15},
                "NSE:NIFTYBANK-INDEX": {"poll_seconds": [0, 30], "strikes": 10}
            }
        }

        Request body (old format for backward compatibility):
        {
            "symbol_config": {"NSE:NIFTY50-INDEX": [0, 30], "NSE:NIFTYBANK-INDEX": [0, 30]},
            "number_of_strikes": 15
        }
        """
        try:
            data = request.get_json(silent=True) or {}
            symbol_config = data.get('symbol_config')
            default_strikes = data.get('number_of_strikes')
            
            # Validate default_strikes if provided
            if default_strikes is not None:
                if not isinstance(default_strikes, int):
                    return jsonify({
                        'status': 'error',
                        'message': 'number_of_strikes must be an integer'
                    }), 400

            success, message = self.monitor.start_monitoring(symbol_config, default_strikes)

            if success:
                return jsonify({
                    'status': 'success',
                    'message': message,
                    'symbol_config': self.monitor.current_symbols
                }), 200
            else:
                return jsonify({'status': 'error', 'message': message}), 400

        except Exception as e:
            logger.error(f"Start API error: {str(e)}", exc_info=True)
            return jsonify({'status': 'error', 'message': 'Internal server error'}), 500

    def add_symbol(self):
        """Add a new symbol to monitoring while running.

        Request body:
        {
            "symbol": "NSE:FINNIFTY-INDEX",
            "poll_seconds": [0, 30],  // Optional, defaults to [0, 30]
            "strikes": 15  // Optional, defaults to default_strikes
        }
        """
        try:
            data = request.get_json(silent=True) or {}
            new_symbol = data.get('symbol')
            poll_secs = data.get('poll_seconds')
            strikes = data.get('strikes')
            
            # Validate required field
            if not new_symbol:
                return jsonify({
                    'status': 'error',
                    'message': 'symbol field is required'
                }), 400
            
            # Validate poll_seconds if provided
            if poll_secs is not None and not isinstance(poll_secs, list):
                return jsonify({
                    'status': 'error',
                    'message': 'poll_seconds must be a list of integers'
                }), 400
            
            # Validate strikes if provided
            if strikes is not None and not isinstance(strikes, int):
                return jsonify({
                    'status': 'error',
                    'message': 'strikes must be an integer'
                }), 400

            success, message, symbol_config = self.monitor.add_symbol(new_symbol, poll_secs, strikes)

            if success:
                return jsonify({
                    'status': 'success',
                    'message': message,
                    'symbol_config': symbol_config
                }), 200
            else:
                return jsonify({'status': 'error', 'message': message}), 400

        except Exception as e:
            logger.error(f"Add symbol API error: {str(e)}", exc_info=True)
            return jsonify({'status': 'error', 'message': 'Internal server error'}), 500

    def stop_monitor(self):
        """Stop the monitor."""
        try:
            success, message = self.monitor.stop_monitoring()

            if success:
                return jsonify({
                    'status': 'success',
                    'message': message
                }), 200
            else:
                return jsonify({'status': 'error', 'message': message}), 400

        except Exception as e:
            logger.error(f"Stop API error: {str(e)}", exc_info=True)
            return jsonify({'status': 'error', 'message': 'Internal server error'}), 500

    def get_status(self):
        """Get current monitor status."""
        try:
            status = self.monitor.get_status()
            return jsonify({
                'status': 'success',
                'data': status
            }), 200

        except Exception as e:
            logger.error(f"Status API error: {str(e)}", exc_info=True)
            return jsonify({'status': 'error', 'message': 'Internal server error'}), 500

    def run(self, host: Optional[str] = None, port: Optional[int] = None, **kwargs) -> None:
        """Run the Flask application.
        
        Args:
            host: Host to bind to
            port: Port to bind to
            **kwargs: Additional arguments passed to Flask.run()
        """
        host = host or config.API_HOST
        port = port or config.API_PORT
        logger.info(f"Starting Flask server on {host}:{port}")
        self.app.run(host=host, port=port, **kwargs)



# ============================================================================
# From: client\utils\option_chain_monitor.py
# ============================================================================

"""
Option Chain Monitor - Core monitoring logic.
Manages polling threads and data collection from multiple symbols.
"""


class OptionChainMonitor:
    """Core class for option chain monitoring logic."""
    
    logger = logging.getLogger(f"{__name__}.OptionChainMonitor")
    config = Config()

    def __init__(self):
        """Initialize the monitor with default configuration."""
        # State variables
        self.monitor_running: bool = False
        self.stop_event: threading.Event = threading.Event()
        self.monitor_thread: Optional[threading.Thread] = None
        self.state_lock: threading.RLock = threading.RLock()

        # Current polling state - shared with thread
        # Format: {symbol: {'poll_seconds': [list], 'strikes': int}}
        self.current_symbols: Dict[str, Dict[str, Any]] = {}
        self.current_watchers: Dict[str, PriceWatcher] = {}
        self.current_managers: Dict[str, OptionChainManager] = {}
        self.number_of_strikes: int = config.DEFAULT_STRIKES
        
        # Health check configuration (in seconds)
        self.health_check_interval: int = getattr(config, 'HEALTH_CHECK_INTERVAL', 300)  # Default 5 minutes
        self.saved_symbol_config: Optional[Dict[str, Dict[str, Any]]] = None
        self.health_check_monitor: Optional[HealthCheckMonitor] = None
        atexit.register(self._cleanup_resources)
    
    @staticmethod
    def _sync_to_minute_boundary(stop_event: threading.Event) -> None:
        """
        Synchronize to the next minute boundary (when seconds = 0).
        If not already at minute 0, waits until the next minute boundary.
        
        Args:
            stop_event: threading.Event to check for early termination
        """
        current_time = DTH.now_local()
        if current_time.second != 0:
            # Calculate seconds until next minute (when second becomes 0)
            seconds_until_next_minute = 60 - current_time.second
            microseconds_into_second = current_time.microsecond
            total_wait_time = seconds_until_next_minute - (microseconds_into_second / 1000000.0)
            logger.info(f"Waiting {total_wait_time:.2f} seconds until next minute boundary (00 seconds)...")
            stop_event.wait(timeout=total_wait_time)
        else:
            logger.info("Already at minute boundary, starting immediately")

    def _start_polling_thread(self, symbol_config: Dict[str, Dict[str, Any]]) -> None:
        """
        Start the polling thread with the given symbol configuration.
        Used by the health check monitor to restart the polling thread.
        """
        self.stop_event.clear()
        self.monitor_thread = threading.Thread(
            target=self.poll_option_chain,
            args=(symbol_config,),
            daemon=False,
            name="fetch_monitor"
        )
        self.monitor_thread.start()
        logger.info(f"[THREAD START] fetch_monitor thread started (ID: {self.monitor_thread.ident})")

    def _cleanup_resources(self) -> None:
        """Clean up resources (watchers, managers, database connections, live prices)."""
        logger.info("Cleaning up resources...")
        
        # Stop live price monitoring if active
        # self.stop_live_price_monitoring()
        
        with self.state_lock:
            # Close database connections if managers have cleanup methods
            for manager in self.current_managers.values():
                try:
                    if hasattr(manager, 'close'):
                        manager.close()
                except Exception as e:
                    logger.error(f"Error closing manager: {e}")
            
            self.current_watchers.clear()
            self.current_managers.clear()
            self.current_symbols.clear()
        logger.info("Resource cleanup complete")

    def _initialize_symbol_resources(self, symbol_config: Dict[str, Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
        """
        Initialize watchers and managers for all symbols in the configuration.
        Returns only successfully initialized symbols.

        Args:
            symbol_config: dict {symbol: {'poll_seconds': [list], 'strikes': int}}

        Returns:
            dict: successfully initialized symbols configuration
        """
        successful_symbols = {}
        for symbol in symbol_config:
            try:
                self.current_watchers[symbol] = PriceWatcher('option-chain')
                symbol_name = FileUtils.get_symbol_name(symbol)
                self.current_managers[symbol] = OptionChainManager(db_file=f"{symbol_name}.db")
                successful_symbols[symbol] = symbol_config[symbol]
            except Exception as e:
                logger.error(f"Failed to initialize {symbol}: {e}")
                self.current_watchers.pop(symbol, None)
                self.current_managers.pop(symbol, None)
        return successful_symbols

    def _setup_csv_export(self) -> Dict[str, str]:
        """
        Setup CSV export file paths for all symbols if enabled.

        Returns:
            dict: {symbol: file_path}
        """
        symbol_filenames = {}
        if getattr(config, 'csv_export_enabled', False):
            for sym in self.current_symbols:
                symbol_filenames[sym] = FileUtils.get_csv_file_path(sym, data_type='OPTION-CHAIN')
            logger.info(f"CSV export enabled for {len(symbol_filenames)} symbols")
        return symbol_filenames

    def _fetch_and_process_option_chain(self, symbol: str, symbol_strikes: int,
                                       symbol_filenames: Dict[str, str],
                                       csv_export_enabled: bool) -> bool:
        """
        Fetch option chain data for a symbol and save to database/CSV.

        Args:
            symbol: symbol to fetch
            symbol_strikes: number of strikes to fetch
            symbol_filenames: dict mapping symbols to CSV file paths
            csv_export_enabled: whether CSV export is enabled

        Returns:
            bool: True if fetch was successful, False if should skip symbol
        """
        try:
            option_chain = self.current_watchers[symbol].get_option_chain(symbol, symbol_strikes)
            
            if option_chain['s'] == 'error':
                logger.info(f"Error option chain for {symbol} with {option_chain['message']}")
                return False

            if not option_chain or 'data' not in option_chain:
                logger.warning(f"Error {symbol}: No data")
                return True

            data_count = len(option_chain['data'])
            logger.info(f"Ok {symbol}: {data_count} options (strikes: {symbol_strikes})")
            
            # Save to database
            self.current_managers[symbol].log_option_chain(option_chain['data'])
            
            # Save to CSV if enabled
            if csv_export_enabled and option_chain['data']:
                path = symbol_filenames[symbol]
                try:
                    success = FileUtils.save_dict_list_to_csv(option_chain['data'], path, mode='w')
                    if success:
                        logger.info(f"Saved {data_count} records to {path}")
                    else:
                        logger.warning(f"Failed to save CSV for {symbol}")
                except Exception as e:
                    logger.error(f"Failed to save CSV for {symbol}: {e}")
            
            return True

        except Exception as e:
            logger.error(f"Error {symbol}: {str(e)}")
            return True

    def _is_market_open(self) -> bool:
        """
        Check if market is open using the first available watcher.

        Returns:
            bool: True if market is open, False otherwise
        """
        if not self.current_watchers:
            return True
        first_watcher = next(iter(self.current_watchers.values()), None)
        return first_watcher.is_market_open() if first_watcher else True

    def _validate_and_convert_config(self, symbol_config: Optional[Dict[str, Dict[str, Any]]],
                                     default_strikes: Optional[int]) -> Tuple[Optional[Dict[str, Dict[str, Any]]], bool, str]:
        """
        Validate and convert symbol configuration to new format if needed.

        Args:
            symbol_config: symbol configuration dict or None
            default_strikes: default strikes to use

        Returns:
            tuple: (converted_config, is_valid, validation_message)
        """
        symbol_config = symbol_config or config.get_default_symbol_config()
        
        # Handle backward compatibility
        if symbol_config and isinstance(next(iter(symbol_config.values()), None), list):
            default_strikes = default_strikes or config.DEFAULT_STRIKES
            converted_config = {}
            for symbol, poll_secs in symbol_config.items():
                converted_config[symbol] = {"poll_seconds": poll_secs, "strikes": default_strikes}
            symbol_config = converted_config

        # Validate configuration
        is_valid, validation_msg = config.validate_symbol_config(symbol_config)
        return symbol_config, is_valid, validation_msg

    def poll_option_chain(self, symbol_config: Dict[str, Dict[str, Any]]) -> None:
        """
        Main polling function - runs in a separate thread.
        Fetches option chain data at symbol-specific intervals.
        Allows adding new symbols without restarting.

        Args:
            symbol_config: dict {symbol: {'poll_seconds': [list], 'strikes': int}}
        """
        logger.info(f"[THREAD STARTED] fetch_monitor thread is now running")
        
        # Initialize symbol resources
        self.current_symbols = symbol_config.copy()
        successful_symbols = self._initialize_symbol_resources(self.current_symbols)
        self.current_symbols = successful_symbols

        if not self.current_symbols:
            logger.error("No symbols successfully initialized")
            return

        logger.info(f"Polling thread started for: {list(self.current_symbols.keys())}")
        self.monitor_running = True
        last_second = None
        is_market_open = self._is_market_open()

        try:
            is_first_fetch_done = False
            self._sync_to_minute_boundary(self.stop_event)
            
            csv_export_enabled = getattr(config, 'csv_export_enabled', False)
            symbol_filenames = self._setup_csv_export()
            no_expiry_symbols = []

            while not self.stop_event.is_set():
                current_time = DTH.now_local()
                current_second = current_time.second

                if current_second != last_second:
                    with self.state_lock:
                        symbols_to_check = self.current_symbols.copy()

                    symbols_to_poll = [
                        symbol for symbol, config_data in symbols_to_check.items()
                        if current_second in config_data['poll_seconds']
                    ]
                    
                    if symbols_to_poll:
                        logger.debug(f"Polling {len(symbols_to_poll)} symbols at second {current_second}")
                        
                        for symbol in symbols_to_poll:
                            if symbol in no_expiry_symbols:
                                logger.info(f"Skipping {symbol} due to previous no expiry data")
                                continue
                            
                            symbol_strikes = symbols_to_check[symbol]['strikes']
                            success = self._fetch_and_process_option_chain(
                                symbol, symbol_strikes, symbol_filenames, csv_export_enabled
                            )
                            if not success:
                                no_expiry_symbols.append(symbol)
                            
                            is_first_fetch_done = True

                    last_second = current_second

                self.stop_event.wait(timeout=config.OPTION_CHAIN_FETCH_DURATION)
                if is_first_fetch_done and not is_market_open:
                    logger.info("Market is closed. Stopping monitor.")
                    break

        except Exception as e:
            logger.error(f"Polling thread error: {str(e)}", exc_info=True)

        finally:
            self.monitor_running = False
            self._cleanup_resources()
            logger.info(f"[THREAD STOPPED] fetch_monitor thread stopped gracefully")

    def start_monitoring(self, symbol_config: Optional[Dict[str, Dict[str, Any]]] = None, 
                        default_strikes: Optional[int] = None) -> Tuple[bool, str]:
        """Start monitoring with given configuration.

        Args:
            symbol_config: dict {symbol: {'poll_seconds': [list], 'strikes': int}} or None for defaults
            default_strikes: default strikes for symbols that don't specify strikes

        Returns:
            tuple: (success: bool, message: str)
        """
        if self.monitor_running:
            logger.info("Monitor already running - ignoring start request")
            return True, 'Monitor already running'

        try:
            symbol_config, is_valid, validation_msg = self._validate_and_convert_config(symbol_config, default_strikes)
            
            if not is_valid:
                logger.error(f"Invalid symbol config: {validation_msg}")
                return False, validation_msg
            
            self.number_of_strikes = default_strikes or config.DEFAULT_STRIKES
            self.stop_event.clear()
            self.current_symbols = symbol_config.copy()
            self.current_watchers = {}
            self.current_managers = {}

            # Start polling thread
            self.monitor_thread = threading.Thread(
                target=self.poll_option_chain,
                args=(symbol_config,),
                daemon=False,
                name="fetch_monitor"
            )
            self.monitor_thread.start()
            logger.info(f"[THREAD START] fetch_monitor thread started (ID: {self.monitor_thread.ident})")

            # Save config and start health check monitor
            self.saved_symbol_config = symbol_config.copy()
            self.health_check_monitor = HealthCheckMonitor(
                check_function=lambda: self.monitor_running and (self.monitor_thread.is_alive() if self.monitor_thread else False),
                restart_function=lambda: self._start_polling_thread(self.saved_symbol_config),
                interval=self.health_check_interval,
                name="option_chain_health_check"
            )
            self.health_check_monitor.start()

            return True, 'Monitor started'

        except Exception as e:
            logger.error(f"Start error: {str(e)}", exc_info=True)
            self.stop_event.set()
            if self.monitor_thread and self.monitor_thread.is_alive():
                self.monitor_thread.join(timeout=2)
            self._cleanup_resources()
            return False, f"Failed to start: {str(e)}"

    def add_symbol(self, new_symbol: str, poll_secs: Optional[List[int]] = None, 
                  strikes: Optional[int] = None) -> Tuple[bool, str, Dict[str, Dict[str, Any]]]:
        """Add a new symbol to monitoring while running.

        Args:
            new_symbol: symbol name to add
            poll_secs: list of seconds to poll at, defaults to [0, 30]
            strikes: number of strikes to fetch, defaults to DEFAULT_STRIKES

        Returns:
            tuple: (success: bool, message: str, symbol_config: dict)
        """
        if not self.monitor_running:
            return False, 'Monitor not running', {}

        try:
            poll_secs = poll_secs or [0, 30]
            strikes = strikes or config.DEFAULT_STRIKES

            if not new_symbol or not new_symbol.strip():
                return False, 'Symbol not provided', {}
            
            temp_config = {new_symbol: {"poll_seconds": poll_secs, "strikes": strikes}}
            is_valid, validation_msg = config.validate_symbol_config(temp_config)
            if not is_valid:
                return False, validation_msg, {}

            with self.state_lock:
                if new_symbol in self.current_symbols:
                    logger.info(f"Symbol {new_symbol} already being monitored")
                    return True, f'Symbol {new_symbol} already being monitored', self.current_symbols
                
                if len(self.current_symbols) >= config.MAX_SYMBOLS:
                    return False, f'Maximum {config.MAX_SYMBOLS} symbols reached', self.current_symbols

                try:
                    self.current_watchers[new_symbol] = PriceWatcher('option-chain')
                    symbol_name = FileUtils.get_symbol_name(new_symbol)
                    self.current_managers[new_symbol] = OptionChainManager(db_file=f"{symbol_name}.db")
                    self.current_symbols[new_symbol] = {"poll_seconds": poll_secs, "strikes": strikes}
                except Exception as init_error:
                    self.current_watchers.pop(new_symbol, None)
                    self.current_managers.pop(new_symbol, None)
                    raise init_error

            logger.info(f"Symbol {new_symbol} added with poll_seconds={poll_secs}, strikes={strikes}")
            return True, f'Symbol {new_symbol} added', self.current_symbols

        except Exception as e:
            logger.error(f"Add symbol error: {str(e)}", exc_info=True)
            return False, f"Failed to add symbol: {str(e)}", {}

    def stop_monitoring(self) -> Tuple[bool, str]:
        """Stop the monitor.

        Returns:
            tuple: (success: bool, message: str)
        """
        if not self.monitor_running:
            return False, 'Monitor not running'

        try:
            logger.info("Stopping monitor...")
            self.stop_event.set()
            self.saved_symbol_config = None

            if self.monitor_thread:
                logger.info(f"[THREAD STOP] Waiting for fetch_monitor thread (ID: {self.monitor_thread.ident}) to stop...")
                self.monitor_thread.join(timeout=10)
                if self.monitor_thread.is_alive():
                    logger.warning(f"[THREAD TIMEOUT] fetch_monitor thread did not stop gracefully after 10s")
                else:
                    logger.info(f"[THREAD STOPPED] fetch_monitor thread stopped successfully")
            
            if self.health_check_monitor:
                self.health_check_monitor.stop()

            logger.info("Monitor stopped successfully")
            return True, 'Monitor stopped'

        except Exception as e:
            logger.error(f"Stop error: {str(e)}", exc_info=True)
            return False, f"Failed to stop: {str(e)}"

    def get_status(self) -> Dict[str, Any]:
        """Get current monitor status.

        Returns:
            dict: status information
        """
        with self.state_lock:
            return {
                'running': self.monitor_running,
                'symbols': list(self.current_symbols.keys()),
                'symbol_count': len(self.current_symbols),
                'symbol_config': self.current_symbols.copy(),
                'default_strikes': self.number_of_strikes,
                'thread_alive': self.monitor_thread.is_alive() if self.monitor_thread else False,
                'health_check_running': self.health_check_monitor.thread.is_alive() if self.health_check_monitor and self.health_check_monitor.thread else False,
                'health_check_interval': self.health_check_interval
            }



# ============================================================================
# From: client\auth.py
# ============================================================================

"""Authentication Module

Centralized authentication management for Dhan and Fyers APIs.
Provides authenticated client objects for use across the application.
"""

# # from .utils.logger_manager import LoggerManager  # Already in same file  # Already in same file

# ============================================================================
# SRP REFACTORED: Auth Module
# ============================================================================
# RESPONSIBILITIES SPLIT:
#   - BrokerAuthenticator: Authentication logic
#   - BrokerInterfaceProvider: Provides order/fund/price interfaces
#   - AuthManager: Facade - coordinates authentication and interface access
#
# SRP Note: Consider splitting if authentication logic grows complex
# ============================================================================

class AuthManager:
    """Centralized authentication manager - Facade pattern.
    
    SRP Note: Combines authentication + interface provision.
    Delegates to broker APIs for actual implementation.
    """    
    def __init__(self, broker: str = "fyers"):
        """Initialize authentication manager."""
        self.config = TradingAPIConfig()
        self.config.load_from_xml()
        self.logger = LoggerManager.setup_logging("auth_manager")
        config_data = self.config.get_all_config()
        self.broker = broker
        self.broker_config = config_data.get(broker, {})
        
        if broker == 'dhan':
            self.auth: IAuthentication = DhanAPI()
        if broker == 'fyers':
            self.auth: IAuthentication = FyersAPI()            
            self._orders: IOrderManagement = self.auth
            self._funds: IFundManagement = self.auth
            self._price_watcher: IPriceWatcher  = self.auth

        # Authenticated client instances
        self.dhan_client: Optional[DhanAPI] = None
        self.fyers_client: Optional[FyersAPI] = None

        # Authentication status
        self.is_authenticated = False

        # Initialize authentication
        self._initialize_auth()
    
    def setup_logging(self, name: str = "auth_manager"):
        """Deprecated: Use LoggerManager.setup_logging() instead."""
        return LoggerManager.setup_logging(name)
    

    def _initialize_auth(self):
        """Initialize authentication for all brokers."""
        self.logger.info("Initializing authentication manager...")

        # Authenticate
        auth_result = self.auth.authenticate(self.broker_config)
        if auth_result[0] == "success":
            self.is_authenticated = True
        else:
            self.is_authenticated = False

        self.logger.info(f"authenticated: {self.is_authenticated}")
        self.logger.info("Authentication initialization complete")        

    def get_order_manager(self):
        """Get order management interface (Fyers)."""
        return self._orders if self.is_authenticated else None

    def get_fund_manager(self):
        """Get fund management interface (Fyers)."""
        return self._funds if self.is_authenticated else None
    
    def get_price_watcher_interface(self):
        """Get price watcher interface (Fyers)."""
        return self._price_watcher

    @property
    def orders(self):
        """Access order management interface."""
        return self._orders if self.is_authenticated else None

    @property
    def funds(self):
        """Access fund management interface."""
        return self._funds if self.is_authenticated else None

    @property
    def price_watcher(self):
        """Access price watcher interface."""
        return self._price_watcher

    def authorize_broker(self) -> bool:
        # # from .auth import get_auth_manager  # Already in same file  # Already in same file
        auth_manager = get_auth_manager()
        if auth_manager.is_authenticated:
            self.logger.info("Broker authorization successful")
            return True
        return False
    
    def run(self) -> True:
        while self.authorize_broker() == False:
            sleep(5)
            self.logger.info("Retrying broker authorization...")    
        self.logger.info("Broker authorized successfully")
        sys.exit(0)


# ============================================================================
# SRP: AuthManagerFactory - Singleton Factory Pattern
# ============================================================================

class AuthManagerFactory:
    """Factory class for managing AuthManager singleton instance.
    
    SRP: ✓ COMPLIANT - Responsible ONLY for creating and managing
    the global AuthManager singleton instance.
    """
    
    _instance: Optional[AuthManager] = None
    logger = logging.getLogger(f"{__name__}.AuthManagerFactory")
    
    @classmethod
    def get_instance(cls, broker: str = "fyers") -> AuthManager:
        """Get or create the global authentication manager instance.
        
        Args:
            broker: Broker name ('fyers' or 'dhan')
            
        Returns:
            AuthManager: Singleton instance of AuthManager
        """
        if cls._instance is None or cls._instance.broker != broker:
            cls.logger.info(f"Creating new AuthManager instance for broker: {broker}")
            cls._instance = AuthManager(broker)
        
        return cls._instance
    
    @classmethod
    def reset_instance(cls) -> None:
        """Reset the singleton instance (useful for testing)."""
        cls.logger.info("Resetting AuthManager singleton instance")
        cls._instance = None


# Backward compatibility: module-level function
def get_auth_manager(broker: str = "fyers") -> AuthManager:
    """Get the global authentication manager instance.
    
    This is a backward compatibility wrapper. New code should use:
    AuthManagerFactory.get_instance(broker)
    
    Args:
        broker: Broker name ('fyers' or 'dhan')
        
    Returns:
        AuthManager: Singleton instance of AuthManager
    """
    return AuthManagerFactory.get_instance(broker)


if __name__ == "__main__":
    app = AuthManager()
    app.run() 
        


# ============================================================================
# From: client\watchlist.py
# ============================================================================

"""Price Watcher Module

Monitors and watches price movements across brokers.
"""


# ============================================================================
# SRP REFACTORED: PriceWatcher Module
# ============================================================================
# RESPONSIBILITIES SPLIT:
#   - SymbolWatchlist: Manages watchlist (add/remove symbols)
#   - PriceSubscriptionManager: Handles subscriptions
#   - PriceFetcher: Fetches current/historical prices
#   - MarketDataProvider: Provides market status/option chain data
#   - PriceWatcher: Facade - coordinates all price-related operations
#
# SRP Note: This class has MULTIPLE responsibilities - good candidate for refactoring
# ============================================================================

class PriceWatcher:
    """Price watching facade - Manages all price-related operations.
    
    SRP Note: Combines watchlist + subscriptions + fetching + market data.
    Consider splitting into specialized classes for large-scale applications.
    """
    
    logger = logging.getLogger(f"{__name__}.PriceWatcher")
    
    def __init__(self, context: str = None):
        """Initialize price watcher with authenticated clients.
        
        Args:
            context: Optional context name for logging ('live', 'history', 'option-chain').
                    If not provided, uses default 'price_watcher' logger.
        """
        self.auth_manager = get_auth_manager()
        self.price_watcher = self.auth_manager.price_watcher
        self.watchlist = []
        
        # Get context-aware logger
        self.logger = LoggerFactory.get_logger(context)
    
    def add_to_watchlist(self, symbol):
        """Add symbol to watchlist."""
        if symbol not in self.watchlist:
            self.watchlist.append(symbol)            
            self.subscribe_to_depth(symbol)
            self.logger.info(f"Added {symbol} to watchlist")
        
        self.subscribe_to_price(self.watchlist, self.ltp_callback)
    
    def remove_from_watchlist(self, symbol):
        """Remove symbol from watchlist."""
        if symbol in self.watchlist:
            self.watchlist.remove(symbol)
            self.unsubscribe_from_price(symbol)
            self.unsubscribe_from_depth(symbol)
            self.logger.info(f"Removed {symbol} from watchlist")
    
    def get_price(self, symbol):
        """Get current price for a symbol."""
        try:
            if not self.price_watcher:
                self.logger.warning(f"Price watcher not available for {symbol}")
                return {"symbol": symbol, "price": None, "broker": "fyers", "error": "Not authenticated"}
            
            self.logger.info(f"Fetching price for {symbol}...")
            # Use price watcher interface to get price
            price_data = self.price_watcher.get_price(symbol)
            return {"symbol": symbol, "price": price_data, "broker": "fyers"}
        except Exception as e:
            self.logger.error(f"Failed to get price: {e}")
            return {"symbol": symbol, "price": None, "broker": "fyers", "error": str(e)}
    
    def get_quotes(self, symbols: List[str]) -> Dict[str, Dict[str, Any]]:
        """Get quotes for multiple symbols."""
        try:
            if not self.price_watcher:
                self.logger.warning("Price watcher not available")
                return {}
            
            self.logger.info(f"Fetching quotes for {symbols}...")
            return self.price_watcher.get_quotes(symbols)
        except Exception as e:
            self.logger.error(f"Failed to get quotes: {e}")
            return {}
    
    def ltp_callback(self, symbol, message):
        """Callback for LTP updates."""
        self.logger.info(f"LTP update for {symbol}:")
        self.logger.info(f"  ltp: {message.get('ltp')}")
        self.logger.info(f"  vol_traded_today: {message.get('vol_traded_today')}")
        self.logger.info(f"  last_traded_time: {message.get('last_traded_time')}")
        self.logger.info(f"  exch_feed_time: {message.get('exch_feed_time')}")
        self.logger.info(f"  bid_size: {message.get('bid_size')}")
        self.logger.info(f"  ask_size: {message.get('ask_size')}")
        self.logger.info(f"  bid_price: {message.get('bid_price')}")
        self.logger.info(f"  ask_price: {message.get('ask_price')}")
        self.logger.info(f"  last_traded_qty: {message.get('last_traded_qty')}")
        self.logger.info(f"  tot_buy_qty: {message.get('tot_buy_qty')}")
        self.logger.info(f"  tot_sell_qty: {message.get('tot_sell_qty')}")
        self.logger.info(f"  avg_trade_price: {message.get('avg_trade_price')}")
        self.logger.info(f"  low_price: {message.get('low_price')}")
        self.logger.info(f"  high_price: {message.get('high_price')}")
        self.logger.info(f"  lower_ckt: {message.get('lower_ckt')}")
        self.logger.info(f"  upper_ckt: {message.get('upper_ckt')}")
        self.logger.info(f"  open_price: {message.get('open_price')}")
        self.logger.info(f"  prev_close_price: {message.get('prev_close_price')}")
        self.logger.info(f"  type: {message.get('type')}")
        self.logger.info(f"  symbol: {message.get('symbol')}")
        self.logger.info(f"  ch: {message.get('ch')}")
        self.logger.info(f"  chp: {message.get('chp')}")
    
    def subscribe_to_price(self, symbols: Union[str, List[str]], ltp_callback) -> bool:
        """Subscribe to real-time LTP price updates for symbols."""
        try:
            if not self.price_watcher:
                self.logger.warning(f"Price watcher not available for {symbols}")
                return False
            
            if isinstance(symbols, str):
                symbols = [symbols]
            
            return self.price_watcher.subscribe_to_price(symbols, ltp_callback or self.ltp_callback)
        except Exception as e:
            self.logger.error(f"Failed to subscribe to price: {e}")
            return False
    
    def unsubscribe_from_price(self, symbol: str) -> bool:
        """Unsubscribe from LTP price updates for a symbol."""
        try:
            if not self.price_watcher:
                self.logger.warning(f"Price watcher not available for {symbol}")
                return False
            
            self.logger.info(f"Unsubscribing from price updates for {symbol}...")
            return self.price_watcher.unsubscribe_from_price(symbol)
        except Exception as e:
            self.logger.error(f"Failed to unsubscribe from price: {e}")
            return False
    
    def price_depth_callback(self, ticker, message):
        """Callback function for depth updates."""
        self.logger.info(f"Depth update for {ticker}:")
        self.logger.info(f"  send_ts: {message.sendtime}")
        self.logger.info(f"  tbq: {message.tbq}")
        self.logger.info(f"  tsq: {message.tsq}")
        self.logger.info(f"  bidprice: {message.bidprice[:5]}")  # Show first 5 levels
        self.logger.info(f"  askprice: {message.askprice[:5]}")
        self.logger.info(f"  bidqty: {message.bidqty[:5]}")
        self.logger.info(f"  askqty: {message.askqty[:5]}")
        self.logger.info(f"  snapshot: {message.snapshot}")
        self.logger.info(f"  sNo: {message.seqNo}")

    def subscribe_to_depth(self, symbol: str) -> bool:
        """Subscribe to real-time depth (order book) updates for a symbol."""
        try:
            if not self.price_watcher:
                self.logger.warning(f"Price watcher not available for {symbol}")
                return False
            
            self.logger.info(f"Subscribing to depth updates for {symbol}...")
            return self.price_watcher.subscribe_to_depth(symbol, self.price_depth_callback)
        except Exception as e:
            self.logger.error(f"Failed to subscribe to depth: {e}")
            return False
    
    def unsubscribe_from_depth(self, symbol: str) -> bool:
        """Unsubscribe from depth updates for a symbol."""
        try:
            if not self.price_watcher:
                self.logger.warning(f"Price watcher not available for {symbol}")
                return False
            
            self.logger.info(f"Unsubscribing from depth updates for {symbol}...")
            return self.price_watcher.unsubscribe_from_depth(symbol)
        except Exception as e:
            self.logger.error(f"Failed to unsubscribe from depth: {e}")
            return False
    
    def get_historical_data(self, symbol: str, resolution: str, date_format: str, period_start: int, period_end: int, cont_flag: str = "1") -> Union[List[List[Any]], str]:
        """Get historical price data for a symbol.
        
        Returns:
            List[List[Any]]: Historical price data in format [timestamp, open, high, low, close, volume, oi]
            str: Error message if operation fails
        """
        try:
            if not self.price_watcher:
                error_msg = f"Price watcher not available for {symbol}"
                self.logger.warning(error_msg)
                return error_msg
            
            self.logger.info(f"Fetching historical data for {symbol}...")
            return self.price_watcher.get_historical_data(symbol, resolution, date_format, period_start, period_end, cont_flag)
        except Exception as e:
            error_msg = f"Failed to get historical data: {e}"
            self.logger.error(error_msg)
            return error_msg
    
    def get_option_chain(self, symbol: str, strikecount: int = 1) -> Dict[str, Any]:
        """Get option chain for a symbol."""
        try:
            if not self.price_watcher:
                self.logger.warning(f"Price watcher not available for {symbol}")
                return {}
            
            self.logger.info(f"Fetching option chain for {symbol}...")
            return self.price_watcher.get_option_chain(symbol, strikecount)
        except Exception as e:
            self.logger.error(f"Failed to get option chain: {e}")
            return {}
    
    def get_market_status(self) -> Dict[str, Any]:
        """Get current market status (open/closed)."""
        try:
            if not self.price_watcher:
                self.logger.warning("Price watcher not available")
                return {}
            
            self.logger.info("Fetching market status...")
            return self.price_watcher.get_market_status()
        except Exception as e:
            self.logger.error(f"Failed to get market status: {e}")
            return {}
    
    def is_market_open(self) -> bool:
        """Check if market is currently open."""
        try:
            market_status = self.get_market_status()
            if not market_status:
                return False
            
            # Check if equity or derivatives market is open
            equity_open = market_status.get('equity', {}).get('is_open', False)
            derivatives_open = market_status.get('derivatives', {}).get('is_open', False)
            
            is_open = equity_open or derivatives_open
            return is_open
        except Exception as e:
            self.logger.error(f"Failed to check market status: {e}")
            return False
    
    def get_all_prices(self):
        """Get prices for all symbols in watchlist."""
        prices = {}
        for symbol in self.watchlist:
            prices[symbol] = self.get_price(symbol)
        return prices
    
    def subscribe_watchlist_to_price(self, callback: Callable) -> bool:
        """Subscribe to price updates for all symbols in watchlist."""
        success = True
        if not self.price_watcher.subscribe_to_price(self.watchlist, callback or self.ltp_callback):
            success = False
        return success
    
    def unsubscribe_watchlist_from_price(self) -> bool:
        """Unsubscribe from price updates for all symbols in watchlist."""
        success = True
        for symbol in self.watchlist:
            if not self.unsubscribe_from_price(symbol):
                success = False
        return success


def main():
    """Main function for watchlist module."""
    watcher = PriceWatcher('watchlist')
    watcher.logger.info("\n[Price Watcher]")
    watcher.add_to_watchlist("RELIANCE")
    watcher.add_to_watchlist("TCS")
    watcher.add_to_watchlist("INFY")
    
    prices = watcher.get_all_prices()
    watcher.logger.info(f"\n[Watchlist] {watcher.watchlist}")


if __name__ == "__main__":
    main()



# ============================================================================
# From: client\portfolio.py
# ============================================================================

"""Portfolio Management Module

Manages holdings, cash, and portfolio analytics.
"""

# # from .auth import get_auth_manager  # Already in same file  # Already in same file


# SRP COMPLIANT: Single responsibility - portfolio data retrieval
class Portfolio:
    """Portfolio management for trading account."""
    
    logger = logging.getLogger(f"{__name__}.Portfolio")
    """Manage trading portfolio across multiple brokers.
    
    SRP: ✓ COMPLIANT - Responsible ONLY for fetching portfolio/holdings data.
    """
    
    def __init__(self):
        """Initialize portfolio manager with authenticated clients."""
        self.auth_manager = get_auth_manager()
        
        # Set interfaces from auth manager
        self.funds = self.auth_manager.get_fund_manager()
        self.price_watcher = self.auth_manager.get_price_watcher_interface()
    
    def get_holdings(self):
        """Get Fyers holdings."""
        try:                        
            if not self.auth_manager.is_authenticated:
                logger.warning("Fyers not authenticated")
                return {"status": "error", "message": "Fyers not authenticated", "broker": "fyers"}
            
            logger.info("Fetching Fyers holdings...")
            # Get holdings from Fyers API
            holdings_data = self.funds.get_holdings()
            
            # Handle different response formats
            if isinstance(holdings_data, list):
                holdings = holdings_data
            elif isinstance(holdings_data, dict):
                if 'holdings' in holdings_data:
                    holdings = holdings_data['holdings']
                else:
                    holdings = []
            else:
                holdings = []
            
            if holdings:
                total_value = sum(float(h.get('marketVal', 0)) for h in holdings if h.get('marketVal'))
                total_quantity = sum(int(h.get('quantity', 0)) for h in holdings if h.get('quantity'))
                
                return {
                    "status": "success",
                    "broker": "fyers",
                    "holdings": holdings,
                    "total_value": total_value,
                    "total_quantity": total_quantity,
                    "count": len(holdings)
                }
            else:
                return {"status": "success", "broker": "fyers", "holdings": [], "total_value": 0, "total_quantity": 0, "count": 0}
                
        except Exception as e:
            logger.error(f"Failed to fetch Fyers holdings: {e}")
            return {"status": "error", "message": str(e), "broker": "fyers"}
    
    def get_auth_status(self):
        """Get authentication status."""
        return self.auth_manager.is_authenticated
    
    def get_total_portfolio(self):
        """Get total portfolio holdings."""
        return self.get_holdings()
    
    @staticmethod
    def _get_timestamp():
        """Get current timestamp."""
        return DTH.format_iso()


def main():
    """Main function for portfolio module."""
    portfolio = Portfolio()
    holdings = portfolio.get_total_portfolio()
    
    logger.info("\n[Portfolio Analysis]")
    logger.info("=" * 60)
    
    # Holdings
    data = holdings[portfolio.auth_manager.broker]
    if data.get('status') == 'success':
        logger.info(f"\n[Holdings]")
        logger.info(f"  Total Value: ₹{data.get('total_value', 0):,.2f}")
        logger.info(f"  Total Quantity: {data.get('total_quantity', 0)}")
        logger.info(f"  Number of Stocks: {data.get('count', 0)}")
        
        if data.get('holdings'):
            logger.info("  Holdings:")
            for holding in data['holdings'][:5]:  # Show first 5
                symbol = holding.get('trading_symbol', holding.get('symbol', 'N/A'))
                qty = holding.get('quantity', 0)
                value = holding.get('totalValue', holding.get('marketVal', 0))
                logger.info(f"    {symbol}: {qty} shares (₹{float(value):,.2f})")
            if len(data['holdings']) > 5:
                logger.info(f"    ... and {len(data['holdings']) - 5} more")
    else:
        logger.info(f"\n[Holdings] ERROR: {data.get('message', 'Unknown error')}")    


# ============================================================================
# From: client\orders.py
# ============================================================================

"""Order Management Module

Manages buy/sell orders across multiple brokers.
"""


class OrderManager:
    """Order management for trading operations."""
    
    logger = logging.getLogger(f"{__name__}.OrderManager")
    """Manage orders across multiple brokers."""
    
    def __init__(self):
        """Initialize order manager with authenticated clients."""
        self.auth_manager = get_auth_manager()        
        self.orders = self.auth_manager.get_order_manager()

    def place_order(self, symbol, qty, price, order_type="BUY"):
        """Place order on Fyers broker."""
        try:
            if not self.orders:
                logger.error("Fyers not authenticated")
                return {"status": "error", "message": "Fyers not authenticated", "broker": "fyers"}
            
            logger.info(f"Placing Fyers {order_type} order: {symbol} x{qty} @ {price}")
            # Use orders interface to place order
            order_result = self.orders.place_order({
                "symbol": symbol,
                "quantity": qty,
                "price": price,
                "order_type": order_type
            })
            return {"status": "success", "broker": "fyers", "result": order_result}
        except Exception as e:
            logger.error(f"Fyers order failed: {e}")
            return {"status": "error", "message": str(e), "broker": "fyers"}
    
    def get_order_status(self, order_id, broker="dhan"):
        """Get status of an order."""
        logger.info(f"Fetching order {order_id} status from {broker}")
        return {"order_id": order_id, "status": "pending"}


def main():
    """Main function for orders module."""
    manager = OrderManager()
    logger.info("\n[Order Management]")
    manager.place_order("TCS", 1, 3500)


if __name__ == "__main__":
    main()



# ============================================================================
# From: client\history_data_fetch_controller.py
# ============================================================================

# # from .utils.historical_data_fetcher import HistoricalDataFetcher  # Already in same file  # Already in same file
# # from .utils.execution_tracker import ExecutionTracker  # Already in same file  # Already in same file
# # from .utils.config import Config  # Already in same file  # Already in same file
# # from .utils.logger_manager import LoggerManager  # Already in same file  # Already in same file

# SRP CONSIDERATION: Combines fetching + CSV export + threading
# Could split into: DataFetcher, CsvExporter, ThreadScheduler
class HistoryDataFetchController:
    """Controller for historical data fetching."""
    
    logger_class = logging.getLogger(f"{__name__}.HistoryDataFetchController")
    # ============================================================================
    # Global Configuration Instance
    # ============================================================================

    config = Config()
    def __init__(self):
        self.config = Config()         
        self.cutoff_timer = None
        self._fetch_history_data_called = False
        self.logger = LoggerManager.setup_logging("history")
        self.history_data_fetcher = HistoricalDataFetcher()
        # Initialize execution tracker for historical data fetch
        self.execution_tracker = ExecutionTracker('history')

    def setup_logging(self, name: str = "history"):
        """Deprecated: Use LoggerManager.setup_logging() instead."""
        return LoggerManager.setup_logging(name)
    
    def _fetch_history_data(self):
        """Fetch live data after 5 second delay."""
        if not self._fetch_history_data_called:
            self._fetch_history_data_called = True
            try:
                self.logger.info("Waiting 5 seconds before fetching history data...")
                time.sleep(5)
                self.logger.info("Fetching history data...")
                self.history_data_fetcher.fetch_historical_data()
                self.logger.info("History data fetch completed")
                
                # Only update tracker config AFTER successful fetch
                history_config = {
                    'enabled': self.config.HISTORICAL_DATA_ENABLED,
                    'backdays': self.config.HISTORICAL_BACKDAYS,
                    'duration': self.config.HISTORICAL_DURATION,
                    'csv_export_enabled': self.config.HISTORICAL_CSV_EXPORT_ENABLED,
                    'symbols': self.config.HISTORICAL_SYMBOLS
                }
                self.execution_tracker.record_execution(config=history_config)
                self.logger.info("Execution tracker updated with new config")
                
                # Process will continue running after completion
                self.logger.info("Historical data fetch process completed successfully - keeping process alive")
            except Exception as e:
                self.logger.error(f"Error fetching history data: {e}", exc_info=True)

    
    def authorize_broker(self) -> bool:
        # # from .auth import get_auth_manager  # Already in same file  # Already in same file
        auth_manager = get_auth_manager()
        if auth_manager.is_authenticated:
            self.logger.info("Broker authorization successful")
            return True
        return False
    
    def _restart_app(self) -> None:
        """Restart the application using run_monitor.bat from config.dir after 10 second delay."""
        self.logger.info("Initiating app restart with 10 second delay...")
        try:
            # Get project root directory and read config.dir
            project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
            config_dir_file = os.path.join(project_root, 'config.dir')
            
            configured_dir = project_root  # Default to project root
            if os.path.exists(config_dir_file):
                with open(config_dir_file, 'r') as f:
                    configured_dir = f.read().strip()
                self.logger.info(f"Read configured directory from config.dir: {configured_dir}")
            
            run_monitor_bat = os.path.join(configured_dir, 'run_monitor.bat')
            
            self.logger.info(f"Will restart using: {run_monitor_bat}")
            self.logger.info("Waiting 10 seconds before restart...")
            
            # Wait 10 seconds to allow graceful shutdown
            time.sleep(10)
            
            # Kill any existing Python processes
            self.logger.info("Killing existing Python processes...")
            subprocess.Popen('taskkill /f /im pythonw.exe /t 2>nul', shell=True)
            subprocess.Popen('taskkill /f /im python.exe /t 2>nul', shell=True)
            time.sleep(2)
            
            # Launch run_monitor.bat
            self.logger.info(f"Launching: {run_monitor_bat}")
            subprocess.Popen([run_monitor_bat], shell=True, cwd=configured_dir)
            
            # Exit current process
            self.logger.info("Exiting current process...")
            os._exit(0)
        except Exception as e:
            self.logger.error(f"Failed to restart app: {e}", exc_info=True)
        
    def run(self) -> None: 
        # Authorize broker before starting
        while self.authorize_broker() == False:
            time.sleep(5)
            self.logger.info("Retrying broker authorization...")    
        self.logger.info("Broker authorized successfully")
        
        try:
            # Build current history config
            history_config = {
                'enabled': self.config.HISTORICAL_DATA_ENABLED,
                'backdays_start': self.config.HISTORICAL_BACKDAYS_START,
                'backdays': self.config.HISTORICAL_BACKDAYS,
                'duration': self.config.HISTORICAL_DURATION,
                'csv_export_enabled': self.config.HISTORICAL_CSV_EXPORT_ENABLED,
                'symbols': self.config.HISTORICAL_SYMBOLS
            }
            
            # Check if config changed or first time running
            if self.execution_tracker.config_has_changed(history_config):
                self.logger.info("Historical data config has changed. Re-running fetch...")
                self._fetch_history_data()
            # If config same, check if already ran today
            elif self.execution_tracker.has_run_today():
                last_run = self.execution_tracker.get_last_execution().get('last_run', 'Unknown')
                self.logger.info(f"Historical data already fetched today with same config. Skipping. (Last run: {last_run})")
            else:
                self.logger.info("Running historical data fetch (not run today)...")
                self._fetch_history_data()
        except Exception as e:
            self.logger.error(f"Error Auto-start error: {e}", exc_info=True)     

if __name__ == "__main__":
    app = HistoryDataFetchController()
    app.run()       
    sys.exit(0)


# ============================================================================
# From: client\live_data_fetch_controller.py
# ============================================================================

# # from .utils.live_price_fetcher import LivePriceFetcher  # Already in same file  # Already in same file
# # from .utils.config import Config  # Already in same file  # Already in same file
# # from .utils.logger_manager import LoggerManager  # Already in same file  # Already in same file
# # from .utils.program_manager import ProgramManager  # Already in same file  # Already in same file
# # from .utils.watchdog import Watchdog  # Already in same file  # Already in same file

# SRP CONSIDERATION: Combines fetching + CSV export + threading  
# Could split into: DataFetcher, CsvExporter, ThreadScheduler
class LiveDataFetchController:
    """Controller for live data fetching."""
    
    logger_class = logging.getLogger(f"{__name__}.LiveDataFetchController")
    # ============================================================================
    # Global Configuration Instance
    # ============================================================================

    config = Config()
    def __init__(self):
        self.config = Config()
        self.cutoff_timer = None
        self._fetch_live_data_called = False        
        self.logger = LoggerManager.setup_logging("live")
        self.watchdog = Watchdog(logger=self.logger)
        self.live_price_fetcher = LivePriceFetcher(watchdog=self.watchdog)
        self.program_manager = ProgramManager(logger=self.logger)
        

    def setup_logging(self, name: str = "live"):
        """Deprecated: Use LoggerManager.setup_logging() instead."""
        return LoggerManager.setup_logging(name)
    
    def _fetch_live_data(self):
        """Fetch live data after 5 second delay."""
        thread_timeout = 30  # seconds
        if not self._fetch_live_data_called:
            self._fetch_live_data_called = True
            try:
                self.logger.info(f"Waiting {thread_timeout} seconds before fetching live data...")
                time.sleep(5)
                self.logger.info("Fetching live data...")                
                             
                self.live_price_fetcher.subscribe_to_live_prices()  
                self.logger.info("Live data subscription completed successfully")
                
                # Start idle monitoring for price feeds - monitors if WebSocket stops sending callbacks
                self.logger.info("Starting idle monitoring for live price feeds")
                self.watchdog.start_idle_monitoring()
                
            except Exception as e:
                self.logger.error(f"Error fetching live data: {e}", exc_info=True)
    
    def authorize_broker(self) -> bool:
        # # from .auth import get_auth_manager  # Already in same file  # Already in same file
        auth_manager = get_auth_manager()
        if auth_manager.is_authenticated:
            self.logger.info("Broker authorization successful")
            return True
        return False
        
    def run(self) -> None:
        # Authorize broker before starting
        while self.authorize_broker() == False:
            time.sleep(5)
            self.logger.info("Retrying broker authorization...")
        self.logger.info("Broker authorized successfully")
        
        try:  
            # Initiate live data fetch if enabled
            if self.config.LIVE_DATA_ENABLED:
                self._fetch_live_data()

            # Keep the thread alive while the WebSocket is running
            self.logger.info("Entering keep-alive loop — waiting for live price data...")
            while True:
                time.sleep(5)
        except KeyboardInterrupt:
            self.logger.info("LiveDataFetchController stopped by user")
        except Exception as e:
            self.logger.error(f"Error in run(): {e}", exc_info=True)
            # Restart program when crash occurs
            self.program_manager.restart_current_program(delay=5)
    def test_bat(self):
        try:  
            script_dir = os.path.dirname(os.path.abspath(__file__))
            self.logger.info(f"Script directory: {script_dir}")
            
            # The bat file is located in the same directory as this script when installed
            bat_path = os.path.join(script_dir, 'launch_python_program.bat')
            
            if os.path.exists(bat_path):
                self.logger.info(f"Bat file exists at: {bat_path}")
                subprocess.run([bat_path])  
            else:
                self.logger.error(f"Bat file does not exist at: {bat_path}")

        except Exception as e:
            self.logger.error(f"Error in test_bat(): {e}", exc_info=True)

    def cleanup(self):
        """Clean up resources."""
        try:
            self.logger.info("Cleaning up LiveDataFetchController resources...")
            if hasattr(self, 'live_price_fetcher'):
                self.live_price_fetcher.cleanup()
            if hasattr(self, 'watchdog'):
                self.watchdog.cleanup()
            self.logger.info("LiveDataFetchController cleanup complete")
        except Exception as e:
            self.logger.error(f"Error during cleanup: {e}", exc_info=True)

if __name__ == "__main__":
    os.environ["LIVE_FETCHER"] = shlex.join(
    [sys.executable] + sys.argv )
    
    app = LiveDataFetchController()
    # try:
    #     app.test_bat()
    # except Exception as e:
    #     app.logger.error(f"Error in test_bat(): {e}", exc_info=True)
    
    try:
        app.run()
    except KeyboardInterrupt:
        app.logger.info("Received keyboard interrupt, cleaning up...")
        app.cleanup()
    except Exception as e:
        app.logger.error(f"Unhandled exception: {e}", exc_info=True)
        app.cleanup()       


# ============================================================================
# From: client\oi_data_fetch_controller.py
# ============================================================================

# # from .utils.config import Config  # Already in same file  # Already in same file
# # from .utils.logger_manager import LoggerManager  # Already in same file  # Already in same file

# SRP CONSIDERATION: Combines fetching + CSV export + threading
# Could split into: DataFetcher, CsvExporter, ThreadScheduler
class OIDataFetchController:
    """Controller for option interest data fetching."""
    
    logger_class = logging.getLogger(f"{__name__}.OIDataFetchController")
    # ============================================================================
    # Global Configuration Instance
    # ============================================================================

    config = Config()
    def __init__(self):
        self.config = Config()
        self.cutoff_timer = None
        self._fetch_option_chain_data_called = False
        self.logger = LoggerManager.setup_logging("option-chain")
        self.option_chain_monitor = OptionChainMonitor()


    def setup_logging(self, name: str = "option-chain"):
        """Deprecated: Use LoggerManager.setup_logging() instead."""
        return LoggerManager.setup_logging(name)
    
    def _fetch_option_chain_data(self):
        """Fetch live data after 5 second delay."""
        if not self._fetch_option_chain_data_called:
            self._fetch_option_chain_data_called = True
            try:
                self.logger.info("Waiting 5 seconds before fetching option chain data...")
                time.sleep(5)
                self.logger.info("Fetching option chain data...")
                self.option_chain_monitor.start_monitoring()
                self.logger.info("Option chain data fetch completed")
            except Exception as e:
                self.logger.error(f"Error fetching option chain data: {e}", exc_info=True)
    
    def authorize_broker(self) -> bool:
        # # from .auth import get_auth_manager  # Already in same file  # Already in same file
        auth_manager = get_auth_manager()
        if auth_manager.is_authenticated:
            self.logger.info("Broker authorization successful")
            return True
        return False
        
    def run(self) -> None:
        # Authorize broker before starting
        while self.authorize_broker() == False:
            time.sleep(5)
            self.logger.info("Retrying broker authorization...")    
        self.logger.info("Broker authorized successfully")
        
        try:  
            # Initiate live data fetch if enabled
            if self.config.OPTION_MONITOR_ENABLED:
                self._fetch_option_chain_data()      
        except Exception as e:
            self.logger.error(f"Error Auto-start error: {e}", exc_info=True)     

if __name__ == "__main__":
    app = OIDataFetchController()
    app.run()       

