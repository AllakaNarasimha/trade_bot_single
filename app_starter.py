#!/usr/bin/env python3
"""
Option Chain Monitor - Simple API Version

Simple REST API to control option chain monitoring.
Easy to understand and maintain.

Module Organization:
- client.utils.config: Configuration management
- client.utils.monitor: Option chain monitoring logic
- client.utils.api: Flask REST API
- client.utils.cutoff_timer: Scheduled shutdown capability

SRP (Single Responsibility Principle) Architecture:
======================================================

This module follows SRP by separating concerns into specialized classes:

1. LoggingConfigurator
   - Responsible ONLY for setting up logging configuration
   - Manages file handlers, console handlers, and formatters
   
2. HistoricalDataScheduler
   - Responsible ONLY for scheduling and tracking historical data fetches
   - Maintains execution state and determines if data should be fetched
   - Handles delayed fetching with optional restart callback
   
3. LiveDataScheduler
   - Responsible ONLY for scheduling live data fetches
   - Manages delayed execution and thread coordination
   
4. OptionChainScheduler
   - Responsible ONLY for scheduling option chain data fetches
   - Handles delayed execution and monitoring start
   
5. BrokerAuthorizer
   - Responsible ONLY for broker authorization
   - Validates authentication status
   
6. ApplicationRestarter
   - Responsible ONLY for restarting the application
   - Handles process cleanup and restart logic
   
7. ShutdownCoordinator
   - Responsible ONLY for coordinating graceful shutdown
   - Manages resource cleanup and historical data fetching on shutdown
   
8. AppStarter (Facade)
   - Coordinates all specialized components
   - Delegates specific tasks to appropriate specialist classes
   - Provides a unified interface for application management

Benefits of SRP Refactoring:
- Each class can be tested independently
- Changes to one responsibility don't affect others
- Clear separation of concerns
- Easier to maintain and extend
- Better code organization and readability
"""

import os
import sys
import subprocess
import logging
import signal
import ssl
import threading
import time
from functools import wraps
from logging.handlers import RotatingFileHandler

import requests
import urllib3

# Add current directory to Python path for local imports
sys.path.insert(0, os.path.dirname(__file__))

# Import from consolidated trading_api_client module
from trading_api_client import (
    Config,
    OptionChainMonitor,
    OptionChainAPI,
    CutoffTimer,
    HistoricalDataFetcher,
    LivePriceFetcher,
    ExecutionTracker,
    HistoryDataFetchController,
    LiveDataFetchController,
    AuthManagerFactory
)


# ============================================================================
# SSL Configuration
# ============================================================================

# Disable SSL verification (temporary fix for certificate issues)
ssl._create_default_https_context = ssl._create_unverified_context

# Also disable requests SSL verification
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# Patch requests to disable SSL verification
_original_request = requests.request
@wraps(_original_request)
def _patched_request(*args, **kwargs):
    kwargs.setdefault('verify', False)
    return _original_request(*args, **kwargs)
requests.request = _patched_request


# ============================================================================
# SRP-COMPLIANT CLASSES
# ============================================================================

class LoggingConfigurator:
    """Responsible ONLY for setting up logging configuration."""
    
    def __init__(self, config: Config):
        self.config = config
    
    def setup_logging(self, name: str = "app"):
        """Setup logging configuration.
        
        Args:
            name: Logger name
            
        Returns:
            Configured logger instance
        """
        log_file = self.config.get_log_file_path(name)
        logging_settings = self.config.get_logging_settings()

        # Setup logger
        logger = logging.getLogger(name)
        logger.setLevel(logging_settings['level'])

        # Remove existing handlers to avoid duplicates
        for handler in logger.handlers[:]:
            logger.removeHandler(handler)

        # File handler with rotation
        file_handler = RotatingFileHandler(
            log_file,
            maxBytes=logging_settings['max_bytes'],
            backupCount=logging_settings['backup_count']
        )
        file_formatter = logging.Formatter(
            logging_settings['format'],
            datefmt=logging_settings['date_format']
        )
        file_handler.setFormatter(file_formatter)
        logger.addHandler(file_handler)

        # Console handler
        console = logging.StreamHandler()
        console.setLevel(logging_settings['level'])
        console_formatter = logging.Formatter(logging_settings['format'])
        console.setFormatter(console_formatter)
        logger.addHandler(console)

        return logger


class HistoricalDataScheduler:
    """Responsible ONLY for scheduling and tracking historical data fetches."""
    
    def __init__(self, config: Config, historical_data_fetcher_factory, logger: logging.Logger):
        self.config = config
        self._historical_data_fetcher_factory = historical_data_fetcher_factory
        self._historical_data_fetcher = None
        self.logger = logger
        self.execution_tracker = ExecutionTracker('history')
        self._fetch_called = False
    
    @property
    def historical_data_fetcher(self):
        if self._historical_data_fetcher is None:
            self._historical_data_fetcher = self._historical_data_fetcher_factory()
        return self._historical_data_fetcher
    
    def should_fetch_historical_data(self) -> bool:
        """Check if historical data should be fetched.
        
        Returns:
            True if data should be fetched, False otherwise
        """
        if not self.config.HISTORICAL_DATA_ENABLED:
            return False
            
        history_config = self._get_history_config()
        
        # Check if config changed or first time running
        if self.execution_tracker.config_has_changed(history_config):
            self.logger.info("Historical data config has changed. Re-running fetch...")
            return True
            
        # If config same, check if already ran today
        if self.execution_tracker.has_run_today():
            last_run = self.execution_tracker.get_last_execution().get('last_run', 'Unknown')
            self.logger.info(f"Historical data already fetched today with same config. Skipping. (Last run: {last_run})")
            return False
            
        return True
    
    def _get_history_config(self) -> dict:
        """Get current history configuration."""
        return {
            'enabled': self.config.HISTORICAL_DATA_ENABLED,
            'backdays_start': self.config.HISTORICAL_BACKDAYS_START,
            'backdays': self.config.HISTORICAL_BACKDAYS,
            'duration': self.config.HISTORICAL_DURATION,
            'csv_export_enabled': self.config.HISTORICAL_CSV_EXPORT_ENABLED,
            'symbols': self.config.HISTORICAL_SYMBOLS,
            'option_chain_enabled': self.config.OPTION_CHAIN_HISTORY_ENABLED,
            'option_chain_backdays_start': self.config.OPTION_CHAIN_HISTORY_BACKDAYS_START,
            'option_chain_backdays': self.config.OPTION_CHAIN_HISTORY_BACKDAYS,
            'option_chain_resolution': self.config.OPTION_CHAIN_HISTORY_RESOLUTION,
            'option_chain_num_strikes': self.config.OPTION_CHAIN_HISTORY_NUM_STRIKES,
            'option_chain_option_type': self.config.OPTION_CHAIN_HISTORY_OPTION_TYPE,
            'option_chain_underlyings': self.config.OPTION_CHAIN_HISTORY_UNDERLYINGS
        }
    
    def fetch_historical_data_delayed(self, restart_callback=None):
        """Fetch historical data after 5 second delay.
        
        Args:
            restart_callback: Optional callback to restart app after fetch
        """
        if self._fetch_called:
            return
            
        if not self.should_fetch_historical_data():
            return
            
        self._fetch_called = True
        self.logger.info(f"Execution tracker file: {self.execution_tracker.tracker_file}")
        
        def _actual_fetch():
            try:
                self.logger.info("Waiting 5 seconds before fetching historical data...")
                time.sleep(5)
                self.logger.info("Fetching historical data...")
                self.historical_data_fetcher.fetch_historical_data()
                self.logger.info("Historical data fetch completed")
                
                # Only update tracker config AFTER successful fetch
                history_config = self._get_history_config()
                self.execution_tracker.record_execution(config=history_config)
                self.logger.info(f"Execution tracker updated with new config, config_file: {self.execution_tracker.tracker_file}")
                
                # Restart app after successful history data fetch
                if restart_callback:
                    self.logger.info("Restarting app after history data fetch...")
                    time.sleep(2)  # Give time for logs to flush
                    restart_callback()
            except Exception as e:
                self.logger.error(f"Error fetching historical data: {e}", exc_info=True)
        
        fetch_thread = threading.Thread(target=_actual_fetch, daemon=True)
        fetch_thread.start()
        fetch_thread.join(timeout=60)


class LiveDataScheduler:
    """Responsible ONLY for scheduling live data fetches."""
    
    def __init__(self, live_price_fetcher_factory, logger: logging.Logger):
        self._live_price_fetcher_factory = live_price_fetcher_factory
        self._live_price_fetcher = None
        self.logger = logger
        self._fetch_called = False
    
    @property
    def live_price_fetcher(self):
        if self._live_price_fetcher is None:
            self._live_price_fetcher = self._live_price_fetcher_factory()
        return self._live_price_fetcher
    
    def fetch_live_data(self):
        """Fetch live data after 5 second delay."""
        if self._fetch_called:
            return
            
        self._fetch_called = True
        
        def _actual_fetch():
            try:
                self.logger.info("Waiting 10 seconds before fetching live data...")
                time.sleep(5)
                self.logger.info("Fetching live data...")
                self.live_price_fetcher.subscribe_to_live_prices()
                self.logger.info("Live data fetch completed")
            except Exception as e:
                self.logger.error(f"Error fetching live data: {e}", exc_info=True)
        
        live_data_fetching_thread = threading.Thread(target=_actual_fetch, daemon=True)
        live_data_fetching_thread.start()
        live_data_fetching_thread.join(timeout=10)


class OptionChainScheduler:
    """Responsible ONLY for scheduling option chain data fetches."""
    
    def __init__(self, option_chain_monitor: OptionChainMonitor, logger: logging.Logger):
        self.option_chain_monitor = option_chain_monitor
        self.logger = logger
        self._fetch_called = False
    
    def fetch_option_chain_data(self):
        """Fetch option chain data after 5 second delay."""
        if self._fetch_called:
            return
            
        self._fetch_called = True
        
        def _actual_fetch():
            try:
                self.logger.info("Waiting 5 seconds before fetching option chain data...")
                time.sleep(5)
                self.logger.info("Fetching option chain data...")
                self.option_chain_monitor.start_monitoring()
                self.logger.info("Option chain data fetch completed")
            except Exception as e:
                self.logger.error(f"Error fetching option chain data: {e}", exc_info=True)
        
        option_chain_thread = threading.Thread(target=_actual_fetch, daemon=True)
        option_chain_thread.start()
        option_chain_thread.join(timeout=120)


class BrokerAuthorizer:
    """Responsible ONLY for broker authorization."""
    
    def __init__(self, logger: logging.Logger):
        self.logger = logger
    
    def authorize_broker(self) -> bool:
        """Authorize with the broker.
        
        Returns:
            True if authorization successful, False otherwise
        """
        auth_manager = AuthManagerFactory.get_instance()
        if auth_manager.is_authenticated:
            self.logger.info("Broker authorization successful")
            return True
        return False


class ApplicationRestarter:
    """Responsible ONLY for restarting the application."""
    
    def __init__(self, logger: logging.Logger):
        self.logger = logger
    
    def restart_app(self) -> None:
        """Restart the application using run_monitor.bat from config.dir after 10 second delay."""
        self.logger.info("Initiating app restart with 10 second delay...")
        try:
            # Read config.dir to get the configured directory
            project_root = os.path.dirname(os.path.abspath(__file__))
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


class ShutdownCoordinator:
    """Responsible ONLY for coordinating graceful shutdown."""
    
    def __init__(self, option_chain_monitor: OptionChainMonitor, 
                 historical_data_scheduler: HistoricalDataScheduler, 
                 logger: logging.Logger):
        self.option_chain_monitor = option_chain_monitor
        self.historical_data_scheduler = historical_data_scheduler
        self.logger = logger
    
    def shutdown_gracefully(self, signum: int, frame) -> None:
        """Handle shutdown signals gracefully.
        
        Args:
            signum: Signal number
            frame: Current stack frame
        """
        self.logger.info(f"Received signal {signum}, initiating graceful shutdown...")
        try:
            if self.option_chain_monitor.monitor_running:
                self.option_chain_monitor.stop_event.set()
                if self.option_chain_monitor.monitor_thread:
                    self.option_chain_monitor.monitor_thread.join(timeout=10)
            self.option_chain_monitor._cleanup_resources()
            
            # Fetch historical data on shutdown if not already done
            self.historical_data_scheduler.fetch_historical_data_delayed()
            
            self.logger.info("Shutdown complete")
        except Exception as e:
            self.logger.error(f"Error during shutdown: {e}", exc_info=True)
        finally:
            os._exit(0)


class AppStarter:
    """
    Facade class that coordinates all application components.
    Delegates specific responsibilities to specialized classes.
    """
    def __init__(self):
        # Core components
        self.config = Config()
        self.option_chain_monitor = OptionChainMonitor()
        self._historical_data_fetcher = None
        self._live_price_fetcher = None
        self.api = OptionChainAPI(self.option_chain_monitor)
        self.cutoff_timer = None
        
        # Logger will be initialized in run()
        self.logger = None
        
        # SRP-compliant components (initialized after logger is set up)
        self.logging_configurator = None
        self.historical_data_scheduler = None
        self.live_data_scheduler = None
        self.option_chain_scheduler = None
        self.broker_authorizer = None
        self.app_restarter = None
        self.shutdown_coordinator = None
    
    @property
    def historical_data_fetcher(self):
        """Lazy-initialize HistoricalDataFetcher to avoid network calls at startup."""
        if self._historical_data_fetcher is None:
            self._historical_data_fetcher = HistoricalDataFetcher()
        return self._historical_data_fetcher
    
    @property
    def live_price_fetcher(self):
        """Lazy-initialize LivePriceFetcher to avoid network calls at startup."""
        if self._live_price_fetcher is None:
            self._live_price_fetcher = LivePriceFetcher()
        return self._live_price_fetcher
    
    def _initialize_srp_components(self):
        """Initialize all SRP-compliant components after logger is set up."""
        self.logging_configurator = LoggingConfigurator(self.config)
        self.historical_data_scheduler = HistoricalDataScheduler(
            self.config, 
            lambda: self.historical_data_fetcher, 
            self.logger
        )
        self.live_data_scheduler = LiveDataScheduler(
            lambda: self.live_price_fetcher, 
            self.logger
        )
        self.option_chain_scheduler = OptionChainScheduler(
            self.option_chain_monitor, 
            self.logger
        )
        self.broker_authorizer = BrokerAuthorizer(self.logger)
        self.app_restarter = ApplicationRestarter(self.logger)
        self.shutdown_coordinator = ShutdownCoordinator(
            self.option_chain_monitor,
            self.historical_data_scheduler,
            self.logger
        )
    
    def setup_logging(self, name: str = "app"):
        """Setup logging configuration using LoggingConfigurator."""
        if not self.logging_configurator:
            self.logging_configurator = LoggingConfigurator(self.config)
        return self.logging_configurator.setup_logging(name)

    def _fetch_historical_data_delayed(self):
        """Fetch historical data after 5 second delay (delegates to scheduler)."""
        self.historical_data_scheduler.fetch_historical_data_delayed(
            restart_callback=None  # Disabled auto-restart
        )

    def _fetch_live_data(self):
        """Fetch live data after 5 second delay (delegates to scheduler)."""
        self.live_data_scheduler.fetch_live_data()

    def _fetch_option_chain_data(self):
        """Fetch option chain data after 5 second delay (delegates to scheduler)."""
        self.option_chain_scheduler.fetch_option_chain_data()

    def shutdown_handler(self, signum: int, frame) -> None:
        """Handle shutdown signals gracefully (delegates to coordinator)."""
        self.shutdown_coordinator.shutdown_gracefully(signum, frame)

    def authorize_broker(self) -> bool:
        """Authorize with broker (delegates to authorizer)."""
        return self.broker_authorizer.authorize_broker()
    
    def _restart_app(self) -> None:
        """Restart the application (delegates to restarter)."""
        self.app_restarter.restart_app()
        
    def run(self) -> None:
        """Start the API server and optionally auto-start monitoring."""
        
        # Setup logging first
        self.logger = self.setup_logging("app")
        
        # Initialize all SRP components now that logger is ready
        self._initialize_srp_components()

        # Signal handlers are registered in the main thread

        self.logger.info("="*60)
        self.logger.info("Option Chain Monitor API - Starting")
        self.logger.info("="*60)
        self.logger.info(f"Log file: {self.config.get_log_file_path('app')}")
        self.logger.info(f"API Host: {self.config.API_HOST}:{self.config.API_PORT}")
        self.logger.info(f"Max symbols: {self.config.MAX_SYMBOLS}")
        self.logger.info(f"Default strikes: {self.config.DEFAULT_STRIKES}")
        self.logger.info(f"Default symbol config:")
        for symbol, config_data in self.config.get_default_symbol_config().items():
            self.logger.info(f"  {symbol}: poll at seconds {config_data['poll_seconds']}, strikes: {config_data['strikes']}")
        self.logger.info(f"Auto-start enabled: {self.config.AUTO_START}")
        self.logger.info(f"Cutoff timer enabled: {self.config.CUTOFF_ENABLED}")
        if self.config.CUTOFF_ENABLED:
            self.logger.info(f"Cutoff time: {self.config.CUTOFF_HOUR:02d}:{self.config.CUTOFF_MINUTE:02d}")
        self.logger.info("="*60)

        # Initialize cutoff timer if enabled
        if self.config.CUTOFF_ENABLED:
            self.logger.info(f"Initializing cutoff timer for {self.config.CUTOFF_HOUR:02d}:{self.config.CUTOFF_MINUTE:02d}")
            try:
                self.cutoff_timer = CutoffTimer(self.config.CUTOFF_HOUR, self.config.CUTOFF_MINUTE)
                self.cutoff_timer.start()
                self.logger.info("Ok Cutoff timer started")
            except Exception as e:
                self.logger.error(f"Error Failed to start cutoff timer: {e}", exc_info=True)

        # Fetch historical data only once
        if self.config.HISTORICAL_DATA_ENABLED:
            self._fetch_historical_data_delayed()
            
        # Auto-start monitoring if enabled
        if self.config.AUTO_START:
            self.logger.info("Auto-starting monitor...")
            try:  
                # Initiate live data fetch if enabled
                if self.config.LIVE_DATA_ENABLED:
                    self._fetch_live_data()      

                # Start option chain monitoring      
                self._fetch_option_chain_data()            
            except Exception as e:
                self.logger.error(f"Error Auto-start error: {e}", exc_info=True)

        self.logger.info("API endpoints available:")
        self.logger.info(f"  GET  http://localhost:{self.config.API_PORT}/api/health")
        self.logger.info(f"  GET  http://localhost:{self.config.API_PORT}/api/status")
        self.logger.info(f"  POST http://localhost:{self.config.API_PORT}/api/start")
        self.logger.info(f"  POST http://localhost:{self.config.API_PORT}/api/add-symbol")
        self.logger.info(f"  POST http://localhost:{self.config.API_PORT}/api/stop")
        self.logger.info("="*60)

        # Start Flask API server
        try:
            self.api.run(host=self.config.API_HOST, port=self.config.API_PORT, debug=False, threaded=True, use_reloader=False)
        except Exception as e:
            self.logger.error(f"Failed to start API server: {e}", exc_info=True)
            self.shutdown_handler(signal.SIGTERM, None)


def start_application_threads(threads_to_start=None):
    """
    Start application threads with flexible configuration.

    Args:
        threads_to_start: List of thread names to start. Options:
            - 'app': Main Flask API server
            - 'live': Live data fetcher (real-time price updates)
            - 'history': Historical data fetcher (background data collection)
            If None, starts all available threads based on configuration.

    Examples:
        start_application_threads()                    # All threads (default)
        start_application_threads(['app'])            # API server only
        start_application_threads(['live'])           # Live data only
        start_application_threads(['history'])        # History data only
        start_application_threads(['app', 'live'])    # API + live data
        start_application_threads(['app', 'history']) # API + history data
        start_application_threads(['live', 'history']) # Live + history fetchers
    """
    # Default thread configuration
    if threads_to_start is None:
        threads_to_start = ['app', 'live']  # Default threads
        # Add history thread conditionally
        app = AppStarter()
        app.logger = app.setup_logging("main")
        app._initialize_srp_components()
        if app.config.HISTORICAL_DATA_ENABLED and app.historical_data_scheduler.should_fetch_historical_data():
            threads_to_start.append('history')

    # Initialize app instance
    app = AppStarter()
    app.logger = app.setup_logging("main")
    app._initialize_srp_components()

    # Broker authorization check
    _perform_authorization_check(app)

    # Register signal handlers
    signal.signal(signal.SIGINT, app.shutdown_handler)
    signal.signal(signal.SIGTERM, app.shutdown_handler)

    # Thread definitions with their configurations
    # history is daemon=True when running alongside other threads (app/live),
    # but non-daemon when running alone so the process waits for it to finish.
    history_alone = threads_to_start is not None and threads_to_start == ['history']
    thread_configs = {
        'app': {
            'target': lambda: app.run(),
            'daemon': False,
            'description': 'Flask API Server'
        },
        'live': {
            'target': lambda: LiveDataFetchController().run(),
            'daemon': False,
            'description': 'Live Data Fetcher'
        },
        'history': {
            'target': lambda: HistoryDataFetchController().run(),
            'daemon': not history_alone,
            'description': 'Historical Data Fetcher'
        }
    }

    # Validate thread selection
    invalid_threads = [t for t in threads_to_start if t not in thread_configs]
    if invalid_threads:
        app.logger.error(f"Invalid thread names: {invalid_threads}. Available: {list(thread_configs.keys())}")
        return

    # Start selected threads
    started_threads = []
    for thread_name in threads_to_start:
        config = thread_configs[thread_name]
        thread = threading.Thread(
            target=config['target'],
            daemon=config['daemon'],
            name=f"{thread_name}_thread"
        )

        app.logger.info(f"Starting {config['description']} thread")
        thread.start()
        started_threads.append((thread_name, thread, config['daemon']))

    # Wait for non-daemon threads to complete
    non_daemon_threads = [(name, thread) for name, thread, is_daemon in started_threads if not is_daemon]
    for thread_name, thread in non_daemon_threads:
        app.logger.info(f"Waiting for {thread_name} thread to complete")
        thread.join()

    app.logger.info("All selected threads have completed")


def _perform_authorization_check(app):
    """Perform broker authorization check with logging."""
    if app.authorize_broker():
        app.logger.info("Broker authorized successfully")
    else:
        app.logger.warning("Broker authorization not available - will operate with limited functionality")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="App Starter")
    parser.add_argument(
        "--force-market-open",
        action="store_true",
        help="Ignore market hours and treat market as open (useful for testing outside trading hours)",
    )
    parser.add_argument(
        "--mode",
        choices=["live", "history", "live+history", "all"],
        default="live",
        help="Threads to start: live, history, live+history, all (default: live)",
    )
    args = parser.parse_args()

    if args.force_market_open:
        os.environ["FORCE_MARKET_OPEN"] = "1"
        print("[INFO] --force-market-open: market hours check bypassed")

    mode_map = {
        "live":         ["live"],
        "history":      ["history"],
        "live+history": ["live", "history"],
        "all":          None,   # start_application_threads default = all
    }
    start_application_threads(mode_map[args.mode])


def main():
    """Entry point for the application."""
    # Examples of flexible thread starting:
    # start_application_threads()                    # Start all threads (default)
    # start_application_threads(['app'])            # Start only API server
    # start_application_threads(['live'])           # Start only live data fetcher
    # start_application_threads(['history'])        # Start only history data fetcher
    # start_application_threads(['app', 'live'])    # Start API + live data
    # start_application_threads(['app', 'history']) # Start API + history data
    # start_application_threads(['live', 'history']) # Start live + history fetchers
    start_application_threads()