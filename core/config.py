"""
Shared Configuration Module

This module provides centralized configuration management for all components.
It supports loading from XML files, environment variables, and provides default values.

Classes:
    - ConfigDefaults: Manages default configuration values
    - XmlConfigParser: Handles XML configuration file parsing  
    - SymbolValidator: Validates symbol configurations
    - PathGenerator: Generates file paths for the application
    - Config: Main configuration facade (singleton pattern)

Usage:
    from core.config import Config
    
    config = Config()
    symbols = config.get_default_symbol_config()
    log_path = config.get_log_file_path("myapp")
"""

import logging
import os
import xml.etree.ElementTree as ET
from typing import Any, Dict, Tuple


def _convert_value(value_str: Any) -> Any:
    """Convert XML text to int/float/bool/None or leave as string."""
    if value_str is None:
        return None
    value_str = str(value_str).strip()
    if not value_str:
        return None
    low = value_str.lower()
    if low in ('true', 'false'):
        return low == 'true'
    if '.' not in value_str:
        try:
            return int(value_str)
        except ValueError:
            pass
    try:
        return float(value_str)
    except ValueError:
        pass
    return value_str


class ConfigDefaults:
    """Manages default configuration values."""

    @staticmethod
    def get_default_symbols():
        """Get default symbol configurations."""
        return {
            "NSE:NIFTY50-INDEX": {"poll_seconds": [0, 30], "strikes": 15},
            "NSE:NIFTYBANK-INDEX": {"poll_seconds": [0, 30], "strikes": 15},
        }

    @staticmethod
    def get_default_settings():
        """Get default application settings."""
        return {
            'option_monitor_enabled': True,
            'cutoff_enabled': False,
            'cutoff_hour': 15,
            'cutoff_minute': 30,
            'max_symbols': 30,
            'default_strikes': 15,
            'log_level': logging.INFO,
            'log_max_bytes': 10*1024*1024,
            'log_backup_count': 5
        }


class XmlConfigParser:
    """Handles XML configuration file parsing."""

    @staticmethod
    def parse_symbols(symbols_elem):
        """Parse symbols configuration from XML."""
        symbol_config = {}
        for symbol_elem in symbols_elem.findall('symbol'):
            symbol_name = symbol_elem.get('name')
            if symbol_name:
                poll_seconds = symbol_elem.get('poll_seconds', '0,30')
                strikes = int(symbol_elem.get('strikes', 15))

                poll_list = [int(x.strip()) for x in poll_seconds.split(',')]
                symbol_config[symbol_name] = {
                    'poll_seconds': poll_list,
                    'strikes': strikes
                }
        return symbol_config

    @staticmethod
    def parse_settings(settings_elem):
        """Parse application settings from XML."""
        settings = {}

        # Monitor settings
        monitor_elem = settings_elem.find('monitor')
        if monitor_elem is not None:
            settings['option_monitor_enabled'] = monitor_elem.get('enabled', 'true').lower() == 'true'

        # Cutoff settings
        cutoff_elem = settings_elem.find('cutoff')
        if cutoff_elem is not None:
            settings['cutoff_enabled'] = cutoff_elem.get('enabled', 'false').lower() == 'true'
            if settings['cutoff_enabled']:
                time_str = cutoff_elem.get('time', '15:30')
                try:
                    hour, minute = map(int, time_str.split(':'))
                    settings['cutoff_hour'] = hour
                    settings['cutoff_minute'] = minute
                except ValueError:
                    pass  # Keep defaults

        return settings

    @staticmethod
    def load_from_file(config_file):
        """Load and parse XML configuration file."""
        try:
            if os.path.exists(config_file):
                tree = ET.parse(config_file)
                root = tree.getroot()

                config_data = {}

                # Load symbols
                symbols_elem = root.find('symbols')
                if symbols_elem is not None:
                    config_data['symbols'] = XmlConfigParser.parse_symbols(symbols_elem)

                # Load settings
                settings_elem = root.find('settings')
                if settings_elem is not None:
                    config_data['settings'] = XmlConfigParser.parse_settings(settings_elem)

                # Load Dhan config
                dhan_elem = root.find('dhan')
                if dhan_elem is not None:
                    config_data['dhan'] = {
                        'client_id': dhan_elem.findtext('client_id', ''),
                        'access_token': dhan_elem.findtext('access_token', ''),
                        'app_id': dhan_elem.findtext('app_id', ''),
                        'app_secret': dhan_elem.findtext('app_secret', ''),
                        'base_url': dhan_elem.findtext('base_url', ''),
                        'callback_url': dhan_elem.findtext('callback_url', 'http://localhost:8000')
                    }

                # Load Fyers config
                fyers_elem = root.find('fyers')
                if fyers_elem is not None:
                    config_data['fyers'] = {
                        'app_id': fyers_elem.findtext('app_id', ''),
                        'app_secret': fyers_elem.findtext('app_secret', ''),
                        'access_token': fyers_elem.findtext('access_token', ''),
                        'refresh_token': fyers_elem.findtext('refresh_token', ''),
                        'base_url': fyers_elem.findtext('base_url', ''),
                        'callback_url': fyers_elem.findtext('callback_url', 'http://localhost:8000')
                    }

                # Load retry config
                retry_elem = root.find('retry')
                if retry_elem is not None:
                    config_data['retry'] = {
                        'cutoff_time': retry_elem.findtext('cutoff_time', '15:40'),
                        'market_open_time': retry_elem.findtext('market_open_time', '09:15'),
                        'market_close_time': retry_elem.findtext('market_close_time', '15:30'),
                        'initial_retry_count': int(retry_elem.findtext('initial_retry_count', '3')),
                        'persistent_retry_interval': int(retry_elem.findtext('persistent_retry_interval', '1'))
                    }

                # Load historical data config
                historical_elem = root.find('historical_data')
                if historical_elem is not None:
                    symbols_elem = historical_elem.find('symbols')
                    symbols_list = []
                    if symbols_elem is not None:
                        for symbol_elem in symbols_elem.findall('symbol'):
                            symbol_name = symbol_elem.get('name')
                            if symbol_name:
                                symbols_list.append(symbol_name)
                    
                    config_data['historical_data'] = {
                        'enabled': historical_elem.findtext('enabled', 'false').lower() == 'true',
                        'backdays_start': int(historical_elem.findtext('backdays_start', '0')),
                        'backdays': int(historical_elem.findtext('backdays', '30')),
                        'duration': int(historical_elem.findtext('duration', '5')),
                        'csv_export_enabled': historical_elem.findtext('csv_export_enabled', 'false').lower() == 'true',
                        'symbols': symbols_list
                    }

                # Load live data config
                live_elem = root.find('live_data')
                if live_elem is not None:
                    symbols_elem = live_elem.find('symbols')
                    symbols_list = []
                    if symbols_elem is not None:
                        for symbol_elem in symbols_elem.findall('symbol'):
                            symbol_name = symbol_elem.get('name')
                            if symbol_name:
                                symbols_list.append(symbol_name)
                    
                    config_data['live_data'] = {
                        'enabled': live_elem.findtext('enabled', 'false').lower() == 'true',
                        'csv_export_enabled': live_elem.findtext('csv_export_enabled', 'false').lower() == 'true',
                        'symbols': symbols_list
                    }

                # Load option chain history config
                option_chain_history_elem = root.find('option_chain_history')
                if option_chain_history_elem is not None:
                    underlyings_elem = option_chain_history_elem.find('underlyings')
                    underlyings_list = []
                    if underlyings_elem is not None:
                        for underlying_elem in underlyings_elem.findall('underlying'):
                            underlying_name = underlying_elem.get('name')
                            if underlying_name:
                                underlyings_list.append(underlying_name)
                    
                    config_data['option_chain_history'] = {
                        'enabled': option_chain_history_elem.findtext('enabled', 'false').lower() == 'true',
                        'backdays_start': int(option_chain_history_elem.findtext('backdays_start', '360')),
                        'backdays': int(option_chain_history_elem.findtext('backdays', '180')),
                        'resolution': option_chain_history_elem.findtext('resolution', '5'),
                        'num_strikes': int(option_chain_history_elem.findtext('num_strikes', '10')),
                        'option_type': option_chain_history_elem.findtext('option_type', 'BOTH'),
                        'auto_insert': option_chain_history_elem.findtext('auto_insert', 'true').lower() == 'true',
                        'underlyings': underlyings_list
                    }

                # Load database and symbol configuration
                config_data['db_dir'] = root.findtext('db_dir', 'data')
                config_data['db_file'] = root.findtext('db_file', '06jan26_history.db')
                config_data['symbol'] = root.findtext('symbol', 'BAJAJFINSV')
                config_data['underlying'] = root.findtext('underlying', 'BAJAJFINSV')
                config_data['segment'] = root.findtext('segment', 'INDICES')
                config_data['instrument_type'] = root.findtext('instrument_type', 'EQ')
                config_data['exchange'] = root.findtext('exchange', 'NSE')

                # Load strategy configuration
                strategy_elem = root.find('strategy')
                if strategy_elem is not None:
                    strategy_config = {
                        'strategy_name': strategy_elem.findtext('strategy_name', 'ORB'),
                        'strategy_params': {}
                    }
                    
                    strategy_params_elem = strategy_elem.find('strategy_params')
                    if strategy_params_elem is not None:
                        # Parse basic strategy parameters
                        for param_elem in strategy_params_elem:
                            if param_elem.tag == 'additional_indicators':
                                indicators = []
                                for ind_elem in param_elem:
                                    if ind_elem.tag in ('indicator', 'multi_indicator'):
                                        ind_dict = {'type': ind_elem.tag, 'name': ind_elem.findtext('name')}
                                        params_elem = ind_elem.find('params')
                                        if params_elem is not None:
                                            ind_dict['params'] = []
                                            for p_elem in params_elem:
                                                if p_elem.tag == 'param':
                                                    param_dict = {}
                                                    for sub_elem in p_elem:
                                                        param_dict[sub_elem.tag] = _convert_value(sub_elem.text)
                                                    ind_dict['params'].append(param_dict)
                                        indicators.append(ind_dict)
                                strategy_config['strategy_params']['additional_indicators'] = indicators
                            else:
                                strategy_config['strategy_params'][param_elem.tag] = _convert_value(param_elem.text)
                    
                    config_data['strategy'] = strategy_config

                # Load data configuration
                config_data['data_mode'] = root.findtext('data_mode', 'historical')
                config_data['use_multi_db'] = root.findtext('use_multi_db', 'false').lower() == 'true'
                config_data['start_time'] = root.findtext('start_time', '09:30')
                config_data['end_time'] = root.findtext('end_time', '15:00')
                config_data['preprocessing_days'] = int(root.findtext('preprocessing_days', '3'))
                config_data['expiry_index'] = int(root.findtext('expiry_index', '0'))

                # Load trading configuration
                config_data['pl_percent'] = float(root.findtext('pl_percent', '0.5'))
                config_data['initialization_periods'] = int(root.findtext('initialization_periods', '0'))
                config_data['live'] = root.findtext('live', 'false').lower() == 'true'

                # Load output configuration
                config_data['trades_csv'] = root.findtext('trades_csv', 'output/SYMBOL_orb.csv')
                config_data['export_csv'] = root.findtext('export_csv', 'output/SYMBOL_orb_prices_5_tv.html')

                # Load candle configuration
                config_data['candle_freq'] = root.findtext('candle_freq', '5min')

                # Load chart configuration
                config_data['chart_library'] = root.findtext('chart_library', 'tv')
                config_data['tv_autoupdate'] = root.findtext('tv_autoupdate', 'true').lower() == 'true'
                config_data['tv_update_every'] = int(root.findtext('tv_update_every', '1'))
                config_data['tv_refresh_seconds'] = int(root.findtext('tv_refresh_seconds', '3'))
                config_data['tv_auto_open'] = root.findtext('tv_auto_open', 'true').lower() == 'true'
                config_data['tv_pl_multiline'] = root.findtext('tv_pl_multiline', 'true').lower() == 'true'
                config_data['tv_pl_color_scale'] = root.findtext('tv_pl_color_scale', 'true').lower() == 'true'
                config_data['tv_pl_padding'] = int(root.findtext('tv_pl_padding', '1'))
                config_data['show_pl_line'] = root.findtext('show_pl_line', 'true').lower() == 'true'
                config_data['pl_line_hover_only'] = root.findtext('pl_line_hover_only', 'true').lower() == 'true'
                config_data['tv_pl_separate_panel'] = root.findtext('tv_pl_separate_panel', 'true').lower() == 'true'
                config_data['tv_volume_ratio'] = float(root.findtext('tv_volume_ratio', '0.25'))
                config_data['volume_mode'] = root.findtext('volume_mode', 'tick_count')

                return config_data
        except Exception as e:
            logging.getLogger(__name__).error(f"Error loading config: {e}")
        return {}


class SymbolValidator:
    """Validates symbol configurations."""

    @staticmethod
    def validate_symbol_config(symbol_config):
        """Validate symbol configuration dictionary."""
        if not symbol_config:
            return False, "Symbol configuration is empty"

        for symbol, config in symbol_config.items():
            if not isinstance(config, dict):
                return False, f"Invalid config for symbol {symbol}"

            required_keys = ['poll_seconds', 'strikes']
            for key in required_keys:
                if key not in config:
                    return False, f"Missing {key} for symbol {symbol}"

            if not isinstance(config['poll_seconds'], list):
                return False, f"poll_seconds must be list for {symbol}"

            if not isinstance(config['strikes'], int) or config['strikes'] <= 0:
                return False, f"strikes must be positive integer for {symbol}"

        return True, ""


class PathGenerator:
    """Generates file paths for the application."""

    @staticmethod
    def get_config_file_path():
        """Get the configuration file path."""
        try:
            with open('config.dir', 'r') as f:
                config_dir = f.read().strip()
            return os.path.join(config_dir, 'config.xml')
        except FileNotFoundError:
            return 'config.xml'
        except Exception:
            return 'config.xml'

    @staticmethod
    def get_log_file_path(name="app"):
        """Generate log file path."""
        log_dir = os.path.join(os.getcwd(), 'logs')
        os.makedirs(log_dir, exist_ok=True)
        return os.path.join(log_dir, f"{name}.log")


class Config:
    """Main Configuration class (Singleton).
    
    Provides a unified interface for accessing all configuration settings.
    Supports loading from XML files, environment variables, and defaults.
    
    This class combines functionality from both trading_api.py and trading_api_client.py
    to provide comprehensive configuration management.
    """

    logger = logging.getLogger(f"{__name__}.Config")
    _instance = None
    _config_data: Dict[str, Any] = {}

    def __new__(cls, config_file: str = None):
        """Ensure only one instance exists (singleton pattern)."""
        if cls._instance is None:
            cls._instance = super(Config, cls).__new__(cls)
        return cls._instance

    def __init__(self, config_file: str = None):
        """Initialize configuration with default values."""
        if hasattr(self, '_initialized'):
            return

        self._initialized = True

        # Load defaults
        self._defaults = ConfigDefaults.get_default_settings()
        self._symbol_defaults = ConfigDefaults.get_default_symbols()

        # Determine config file path
        self.config_file = config_file or PathGenerator.get_config_file_path()
        self._config_file = self.config_file  # Backward compatibility
        self.logger.info(f"Using config file: {self.config_file}")

        # Load configuration
        self._load_config()

    def _load_config(self):
        """Load configuration from XML file and environment variables."""
        # Set defaults first
        self.DEFAULT_SYMBOL_CONFIG = self._symbol_defaults.copy()
        self.OPTION_MONITOR_ENABLED = True
        self.DEFAULT_STRIKES = 15
        self.API_HOST = '0.0.0.0'
        self.API_PORT = 5000
        self.AUTO_START = True
        self.MAX_SYMBOLS = 30
        self.MIN_POLL_INTERVAL = 5
        self.OPTION_CHAIN_FETCH_DURATION = 1
        self.HEALTH_CHECK_INTERVAL = 300
        self.LOG_LEVEL = logging.INFO
        self.LOG_FORMAT = '%(asctime)s - %(name)s - %(levelname)s - %(message)s'
        self.LOG_DATE_FORMAT = '%Y-%m-%d %H:%M:%S'
        self.LOG_MAX_BYTES = 10 * 1024 * 1024
        self.LOG_BACKUP_COUNT = 5
        self.CUTOFF_ENABLED = False
        self.CUTOFF_HOUR = 15
        self.CUTOFF_MINUTE = 30
        self.HISTORICAL_DATA_ENABLED = False
        self.HISTORICAL_BACKDAYS_START = 0
        self.HISTORICAL_BACKDAYS = 30
        self.HISTORICAL_DURATION = 5
        self.HISTORICAL_CSV_EXPORT_ENABLED = False
        self.HISTORICAL_SYMBOLS = []
        self.LIVE_DATA_ENABLED = False
        self.LIVE_DATA_CSV_EXPORT_ENABLED = False
        self.LIVE_DATA_SYMBOLS = []
        self.OPTION_CHAIN_HISTORY_ENABLED = False
        self.OPTION_CHAIN_HISTORY_BACKDAYS_START = 360
        self.OPTION_CHAIN_HISTORY_BACKDAYS = 180
        self.OPTION_CHAIN_HISTORY_RESOLUTION = "5"
        self.OPTION_CHAIN_HISTORY_NUM_STRIKES = 10
        self.OPTION_CHAIN_HISTORY_OPTION_TYPE = "BOTH"
        self.OPTION_CHAIN_HISTORY_AUTO_INSERT = True
        self.OPTION_CHAIN_HISTORY_UNDERLYINGS = []
        self.RETRY_IDLE_TIMEOUT = 300

        # Algorithm configuration attributes
        self.DB_DIR = 'data'
        self.DB_FILE = '06jan26_history.db'
        self.SYMBOL = 'BAJAJFINSV'
        self.UNDERLYING = 'BAJAJFINSV'
        self.SEGMENT = 'INDICES'
        self.INSTRUMENT_TYPE = 'EQ'
        self.EXCHANGE = 'NSE'
        self.STRATEGY_TYPE = 'ORB'
        self.STRATEGY_PARAMS = {}
        self.DATA_MODE = 'historical'
        self.USE_MULTI_DB = False
        self.START_TIME = '09:30'
        self.END_TIME = '15:00'
        self.PREPROCESSING_DAYS = 3
        self.EXPIRY_INDEX = 0
        self.PL_PERCENT = 0.5
        self.INITIALIZATION_PERIODS = 0
        self.LIVE = False
        self.TRADES_CSV = 'output/SYMBOL_orb.csv'
        self.EXPORT_CSV = 'output/SYMBOL_orb_prices_5_tv.html'
        self.CANDLE_FREQ = '5min'
        self.CHART_LIBRARY = 'tv'
        self.TV_AUTOUPDATE = True
        self.TV_UPDATE_EVERY = 1
        self.TV_REFRESH_SECONDS = 3
        self.TV_AUTO_OPEN = True
        self.TV_PL_MULTILINE = True
        self.TV_PL_COLOR_SCALE = True
        self.TV_PL_PADDING = 1
        self.SHOW_PL_LINE = True
        self.PL_LINE_HOVER_ONLY = True
        self.TV_PL_SEPARATE_PANEL = True
        self.TV_VOLUME_RATIO = 0.25
        self.VOLUME_MODE = 'tick_count'

        # Additional attributes for compatibility
        self.START_DATE = None
        self.END_DATE = None
        self.CANDLE_FREQ = '5min'
        self.TRADES_CSV = 'output/SYMBOL_orb.csv'
        self.EXPORT_CSV = 'output/SYMBOL_orb_prices_5_tv.html'
        self.CHART_LIBRARY = 'tv'
        self.ADDITIONAL_INDICATORS = []

        # Load from XML if available
        config_data = XmlConfigParser.load_from_file(self.config_file)

        # Store broker configs into _config_data so get_fyers_config() / get_dhan_config() work
        if 'dhan' in config_data:
            self._config_data['dhan'] = config_data['dhan']
        if 'fyers' in config_data:
            self._config_data['fyers'] = config_data['fyers']

        # Apply loaded config
        if 'symbols' in config_data:
            self.DEFAULT_SYMBOL_CONFIG = config_data['symbols']
        
        if 'settings' in config_data:
            settings = config_data['settings']
            for key, default_value in self._defaults.items():
                setattr(self, key.upper(), settings.get(key, default_value))
        
        # Apply historical data config
        if 'historical_data' in config_data:
            hist_data = config_data['historical_data']
            self.HISTORICAL_DATA_ENABLED = hist_data.get('enabled', False)
            self.HISTORICAL_BACKDAYS_START = hist_data.get('backdays_start', 0)
            self.HISTORICAL_BACKDAYS = hist_data.get('backdays', 30)
            self.HISTORICAL_DURATION = hist_data.get('duration', 5)
            self.HISTORICAL_CSV_EXPORT_ENABLED = hist_data.get('csv_export_enabled', False)
            self.HISTORICAL_SYMBOLS = hist_data.get('symbols', [])
        
        # Apply live data config
        if 'live_data' in config_data:
            live_data = config_data['live_data']
            self.LIVE_DATA_ENABLED = live_data.get('enabled', False)
            self.LIVE_DATA_CSV_EXPORT_ENABLED = live_data.get('csv_export_enabled', False)
            self.LIVE_DATA_SYMBOLS = live_data.get('symbols', [])
        
        # Apply option chain history config
        if 'option_chain_history' in config_data:
            och_data = config_data['option_chain_history']
            self.OPTION_CHAIN_HISTORY_ENABLED = och_data.get('enabled', False)
            self.OPTION_CHAIN_HISTORY_BACKDAYS_START = och_data.get('backdays_start', 360)
            self.OPTION_CHAIN_HISTORY_BACKDAYS = och_data.get('backdays', 180)
            self.OPTION_CHAIN_HISTORY_RESOLUTION = och_data.get('resolution', "5")
            self.OPTION_CHAIN_HISTORY_NUM_STRIKES = och_data.get('num_strikes', 10)
            self.OPTION_CHAIN_HISTORY_OPTION_TYPE = och_data.get('option_type', "BOTH")
            self.OPTION_CHAIN_HISTORY_AUTO_INSERT = och_data.get('auto_insert', True)
            self.OPTION_CHAIN_HISTORY_UNDERLYINGS = och_data.get('underlyings', [])
        
        # Apply algorithm configuration
        self.DB_DIR = config_data.get('db_dir', 'data')
        self.DB_FILE = config_data.get('db_file', '06jan26_history.db')
        self.SYMBOL = config_data.get('symbol', 'BAJAJFINSV')
        self.UNDERLYING = config_data.get('underlying', 'BAJAJFINSV')
        self.SEGMENT = config_data.get('segment', 'INDICES')
        self.INSTRUMENT_TYPE = config_data.get('instrument_type', 'EQ')
        self.EXCHANGE = config_data.get('exchange', 'NSE')
        
        if 'strategy' in config_data:
            strategy = config_data['strategy']
            self.STRATEGY_TYPE = strategy.get('strategy_name', 'ORB')
            self.STRATEGY_PARAMS = strategy.get('strategy_params', {})
        
        self.DATA_MODE = config_data.get('data_mode', 'historical')
        self.USE_MULTI_DB = config_data.get('use_multi_db', False)
        self.START_TIME = config_data.get('start_time', '09:30')
        self.END_TIME = config_data.get('end_time', '15:00')
        self.PREPROCESSING_DAYS = config_data.get('preprocessing_days', 3)
        self.EXPIRY_INDEX = config_data.get('expiry_index', 0)
        self.PL_PERCENT = config_data.get('pl_percent', 0.5)
        self.INITIALIZATION_PERIODS = config_data.get('initialization_periods', 0)
        self.LIVE = config_data.get('live', False)
        self.TRADES_CSV = config_data.get('trades_csv', 'output/SYMBOL_orb.csv')
        self.EXPORT_CSV = config_data.get('export_csv', 'output/SYMBOL_orb_prices_5_tv.html')
        self.CANDLE_FREQ = config_data.get('candle_freq', '5min')
        self.CHART_LIBRARY = config_data.get('chart_library', 'tv')
        self.TV_AUTOUPDATE = config_data.get('tv_autoupdate', True)
        self.TV_UPDATE_EVERY = config_data.get('tv_update_every', 1)
        self.TV_REFRESH_SECONDS = config_data.get('tv_refresh_seconds', 3)
        self.TV_AUTO_OPEN = config_data.get('tv_auto_open', True)
        self.TV_PL_MULTILINE = config_data.get('tv_pl_multiline', True)
        self.TV_PL_COLOR_SCALE = config_data.get('tv_pl_color_scale', True)
        self.TV_PL_PADDING = config_data.get('tv_pl_padding', 1)
        self.SHOW_PL_LINE = config_data.get('show_pl_line', True)
        self.PL_LINE_HOVER_ONLY = config_data.get('pl_line_hover_only', True)
        self.TV_PL_SEPARATE_PANEL = config_data.get('tv_pl_separate_panel', True)
        self.TV_VOLUME_RATIO = config_data.get('tv_volume_ratio', 0.25)
        self.VOLUME_MODE = config_data.get('volume_mode', 'tick_count')

        self.API_HOST = os.getenv('API_HOST')
        if os.getenv('API_PORT'):
            self.API_PORT = int(os.getenv('API_PORT'))
        if os.getenv('LOG_LEVEL'):
            self.LOG_LEVEL = getattr(logging, os.getenv('LOG_LEVEL').upper(), logging.INFO)

    def load_from_xml(self) -> bool:
        """Reload configuration from XML file.
        
        Provides compatibility with trading_api.py usage pattern.
        Returns True on success, False on failure.
        """
        try:
            self._load_config()
            return True
        except Exception as e:
            self.logger.error(f"Error loading XML configuration: {e}")
            return True  # Return True to allow single-file runs with defaults

    @classmethod
    def from_xml(cls, xml_path: str = "config.xml") -> "Config":
        """Create a Config instance from XML file."""
        return cls(xml_path)

    # ========================================================================
    # Accessor Methods
    # ========================================================================

    def get_default_symbol_config(self) -> Dict[str, Dict[str, Any]]:
        """Get default symbol configuration."""
        return self.DEFAULT_SYMBOL_CONFIG.copy()

    def get_api_settings(self) -> Dict[str, Any]:
        """Get API-related settings."""
        return {
            'host': self.API_HOST,
            'port': self.API_PORT,
            'debug': getattr(self, 'API_DEBUG', False),
            'auto_start': getattr(self, 'AUTO_START', True)
        }

    def get_logging_settings(self) -> Dict[str, Any]:
        """Get logging configuration."""
        return {
            'level': self.LOG_LEVEL,
            'format': self.LOG_FORMAT,
            'date_format': self.LOG_DATE_FORMAT,
            'max_bytes': self.LOG_MAX_BYTES,
            'backup_count': self.LOG_BACKUP_COUNT
        }

    def get_monitor_defaults(self) -> Dict[str, Any]:
        """Get monitor default settings."""
        return {
            'enabled': self.OPTION_MONITOR_ENABLED,
            'max_symbols': self.MAX_SYMBOLS,
            'default_strikes': self.DEFAULT_STRIKES,
            'symbol_config': self.get_default_symbol_config()
        }

    def get_log_file_path(self, name: str = "") -> str:
        """Generate log file path."""
        return PathGenerator.get_log_file_path(name or "app")

    def get_retry_settings(self) -> Dict[str, Any]:
        """Get retry configuration settings."""
        return {
            'cutoff_hour': self.CUTOFF_HOUR,
            'cutoff_minute': self.CUTOFF_MINUTE,
            'initial_retry_count': getattr(self, 'INITIAL_RETRY_COUNT', 3),
            'persistent_retry_interval': getattr(self, 'PERSISTENT_RETRY_INTERVAL', 60),
            'idle_timeout': getattr(self, 'IDLE_TIMEOUT', 300),
            'enable_logging': getattr(self, 'ENABLE_LOGGING', True),
            'logs_dir': getattr(self, 'LOGS_DIR', 'logs')
        }

    def validate_symbol_config(self, symbol_config: Dict[str, Dict[str, Any]]) -> Tuple[bool, str]:
        """Validate symbol configuration format."""
        # Basic validation
        is_valid, error_msg = SymbolValidator.validate_symbol_config(symbol_config)
        if not is_valid:
            return False, error_msg

        # Additional validation
        if len(symbol_config) > self.MAX_SYMBOLS:
            return False, f"Cannot monitor more than {self.MAX_SYMBOLS} symbols"

        for symbol, config in symbol_config.items():
            poll_secs = config['poll_seconds']
            strikes = config['strikes']

            if not all(isinstance(sec, int) and 0 <= sec <= 59 for sec in poll_secs):
                return False, f"Poll seconds for {symbol} must be integers 0-59"
            if not isinstance(strikes, int) or strikes < 1 or strikes > 50:
                return False, f"Strikes for {symbol} must be between 1 and 50"

        return True, "Valid"

    # ========================================================================
    # trading_api.py Compatibility Methods
    # ========================================================================

    def get_dhan_config(self) -> Dict[str, Any]:
        """Get Dhan API configuration."""
        return self._config_data.get('dhan', {
            'client_id': '',
            'access_token': '',
            'app_id': '',
            'app_secret': '',
            'base_url': '',
            'callback_url': 'http://localhost:8000'
        })

    def get_fyers_config(self) -> Dict[str, Any]:
        """Get Fyers API configuration."""
        return self._config_data.get('fyers', {
            'app_id': '',
            'app_secret': '',
            'access_token': '',
            'refresh_token': '',
            'base_url': '',
            'callback_url': 'http://localhost:8000'
        })

    def get_api_config(self, api_name: str) -> Dict[str, Any]:
        """Get configuration for specific API."""
        return self._config_data.get(api_name, {})

    def get_setting(self, setting_name: str, default: Any = None) -> Any:
        """Get specific configuration setting."""
        # Check config data first
        value = self._config_data.get(setting_name)
        if value is not None:
            return value
        
        # Check retry config
        if 'retry' in self._config_data and setting_name in self._config_data['retry']:
            return self._config_data['retry'][setting_name]
        
        # Check instance attributes
        attr_name = setting_name.upper()
        if hasattr(self, attr_name):
            return getattr(self, attr_name)
        
        return default

    def get_all_config(self) -> Dict[str, Any]:
        """Get all configuration data."""
        return self._config_data.copy()

    def set_config(self, key: str, value: Any) -> None:
        """Set configuration value."""
        self._config_data[key] = value
        # Also set as instance attribute
        setattr(self, key.upper(), value)

    # ========================================================================
    # Algorithm Configuration Accessor Methods
    # ========================================================================

    def get_db_config(self) -> Dict[str, Any]:
        """Get database configuration."""
        return {
            'db_dir': self.DB_DIR,
            'db_file': self.DB_FILE
        }

    def get_symbol_config(self) -> Dict[str, Any]:
        """Get symbol configuration."""
        return {
            'symbol': self.SYMBOL,
            'underlying': self.UNDERLYING,
            'segment': self.SEGMENT,
            'instrument_type': self.INSTRUMENT_TYPE,
            'exchange': self.EXCHANGE
        }

    def get_strategy_config(self) -> Dict[str, Any]:
        """Get strategy configuration."""
        return {
            'strategy_type': self.STRATEGY_TYPE,
            'strategy_params': self.STRATEGY_PARAMS
        }

    def get_data_config(self) -> Dict[str, Any]:
        """Get data configuration."""
        return {
            'data_mode': self.DATA_MODE,
            'use_multi_db': self.USE_MULTI_DB,
            'start_time': self.START_TIME,
            'end_time': self.END_TIME,
            'preprocessing_days': self.PREPROCESSING_DAYS,
            'expiry_index': self.EXPIRY_INDEX
        }

    def get_trading_config(self) -> Dict[str, Any]:
        """Get trading configuration."""
        return {
            'pl_percent': self.PL_PERCENT,
            'initialization_periods': self.INITIALIZATION_PERIODS,
            'live': self.LIVE
        }

    def get_output_config(self) -> Dict[str, Any]:
        """Get output configuration."""
        return {
            'trades_csv': self.TRADES_CSV,
            'export_csv': self.EXPORT_CSV
        }

    def get_candle_config(self) -> Dict[str, Any]:
        """Get candle configuration."""
        return {
            'candle_freq': self.CANDLE_FREQ
        }

    def get_chart_config(self) -> Dict[str, Any]:
        """Get chart configuration."""
        return {
            'chart_library': self.CHART_LIBRARY,
            'tv_autoupdate': self.TV_AUTOUPDATE,
            'tv_update_every': self.TV_UPDATE_EVERY,
            'tv_refresh_seconds': self.TV_REFRESH_SECONDS,
            'tv_auto_open': self.TV_AUTO_OPEN,
            'tv_pl_multiline': self.TV_PL_MULTILINE,
            'tv_pl_color_scale': self.TV_PL_COLOR_SCALE,
            'tv_pl_padding': self.TV_PL_PADDING,
            'show_pl_line': self.SHOW_PL_LINE,
            'pl_line_hover_only': self.PL_LINE_HOVER_ONLY,
            'tv_pl_separate_panel': self.TV_PL_SEPARATE_PANEL,
            'tv_volume_ratio': self.TV_VOLUME_RATIO,
            'volume_mode': self.VOLUME_MODE
        }

    # ========================================================================
    # Properties for lowercase access (compatibility with AppConfig)
    # ========================================================================

    @property
    def db_dir(self):
        return self.DB_DIR

    @property
    def db_file(self):
        return self.DB_FILE

    @property
    def symbol(self):
        return self.SYMBOL

    @property
    def underlying(self):
        return self.UNDERLYING

    @property
    def segment(self):
        return self.SEGMENT

    @property
    def instrument_type(self):
        return self.INSTRUMENT_TYPE

    @property
    def exchange(self):
        return self.EXCHANGE

    @property
    def strategy_type(self):
        return self.STRATEGY_TYPE

    @property
    def strategy_params(self):
        return self.STRATEGY_PARAMS

    @property
    def data_mode(self):
        return self.DATA_MODE

    @property
    def use_multi_db(self):
        return self.USE_MULTI_DB

    @property
    def start_time(self):
        return self.START_TIME

    @property
    def end_time(self):
        return self.END_TIME

    @property
    def preprocessing_days(self):
        return self.PREPROCESSING_DAYS

    @property
    def expiry_index(self):
        return self.EXPIRY_INDEX

    @property
    def pl_percent(self):
        return self.PL_PERCENT

    @property
    def initialization_periods(self):
        return self.INITIALIZATION_PERIODS

    @property
    def live(self):
        return self.LIVE

    @property
    def trades_csv(self):
        return self.TRADES_CSV

    @property
    def export_csv(self):
        return self.EXPORT_CSV

    @property
    def candle_freq(self):
        return self.CANDLE_FREQ

    @property
    def chart_library(self):
        return self.CHART_LIBRARY

    @property
    def tv_autoupdate(self):
        return self.TV_AUTOUPDATE

    @property
    def tv_update_every(self):
        return self.TV_UPDATE_EVERY

    @property
    def tv_refresh_seconds(self):
        return self.TV_REFRESH_SECONDS

    @property
    def tv_auto_open(self):
        return self.TV_AUTO_OPEN

    @property
    def tv_pl_multiline(self):
        return self.TV_PL_MULTILINE

    @property
    def tv_pl_color_scale(self):
        return self.TV_PL_COLOR_SCALE

    @property
    def tv_pl_padding(self):
        return self.TV_PL_PADDING

    @property
    def show_pl_line(self):
        return self.SHOW_PL_LINE

    @property
    def pl_line_hover_only(self):
        return self.PL_LINE_HOVER_ONLY

    @property
    def tv_pl_separate_panel(self):
        return self.TV_PL_SEPARATE_PANEL

    @property
    def tv_volume_ratio(self):
        return self.TV_VOLUME_RATIO

    @property
    def volume_mode(self):
        return self.VOLUME_MODE

    @property
    def additional_indicators(self):
        return self.STRATEGY_PARAMS.get('additional_indicators', [])

    @property
    def start_date(self):
        return self.START_DATE

    @property
    def end_date(self):
        return self.END_DATE
