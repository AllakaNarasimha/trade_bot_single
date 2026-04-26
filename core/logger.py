"""
Unified logger management module for the trading application.

This module provides centralized logger setup and management with support for:
- Basic logger creation via LoggerManager
- Context-aware logging via LoggerFactory (live, history, option-chain)
- Rotating file handlers
- Consistent formatting across all loggers

Classes:
    LoggerManager: Creates and configures standard Python loggers
    LoggerFactory: Creates context-specific loggers with separate log files
"""

import logging
import os
from logging.handlers import RotatingFileHandler
from typing import Dict, Any

from .config import Config


# Global log format constants
_LOG_FORMAT = '%(asctime)s - %(name)s - %(levelname)s - %(message)s'
_LOG_DATE_FORMAT = '%Y-%m-%d %H:%M:%S'

# Log level mapping for string to int conversion
_LOG_LEVEL_MAP = {
    'DEBUG': logging.DEBUG,
    'INFO': logging.INFO,
    'WARNING': logging.WARNING,
    'ERROR': logging.ERROR,
    'CRITICAL': logging.CRITICAL,
}


class LoggerManager:
    """Centralized logger setup and management.
    
    Responsible ONLY for setting up and configuring Python loggers with
    file and console handlers. Supports both explicit config injection
    and automatic config discovery.
    
    SRP: ✓ COMPLIANT - Single responsibility: logger creation and configuration
    
    Example:
        >>> logger = LoggerManager.setup_logging("my_module")
        >>> logger.info("Application started")
    """
    
    logger = logging.getLogger(f"{__name__}.LoggerManager")
    _config = None
    
    @classmethod
    def _get_config(cls) -> Config:
        """Get or create config instance.
        
        Returns:
            Config instance (cached at class level)
        """
        if cls._config is None:
            cls._config = Config()
            cls._config.load_from_xml()
        return cls._config
    
    @staticmethod
    def _resolve_log_settings(config: Config) -> Dict[str, Any]:
        """Extract logging settings from a Config instance.
        
        Args:
            config: Config instance with logging settings
            
        Returns:
            Dictionary with level, format, date_format keys
        """
        log_level = config.get_setting('log_level', 'DEBUG')
        
        # Handle both string and int log levels
        if isinstance(log_level, int):
            level = log_level
        elif isinstance(log_level, str):
            level = _LOG_LEVEL_MAP.get(log_level.upper(), logging.DEBUG)
        else:
            level = logging.DEBUG
            
        return {
            'level': level,
            'format': _LOG_FORMAT,
            'date_format': _LOG_DATE_FORMAT,
        }
    
    @staticmethod
    def _resolve_log_file(config: Config, name: str) -> str:
        """Determine the log file path from a Config instance.
        
        Args:
            config: Config instance
            name: Logger name (used for file naming)
            
        Returns:
            Full path to log file
        """
        logs_dir = os.path.join(os.getcwd(), 'logs')
        os.makedirs(logs_dir, exist_ok=True)
        
        # Try to use config method, fall back to direct construction
        try:
            return config.get_log_file_path(name=name)
        except (AttributeError, TypeError):
            return os.path.join(logs_dir, f'{name}.log')
    
    @classmethod
    def setup_logging(cls, name: str = "app", config: Config = None) -> logging.Logger:
        """Configure and return a named logger.
        
        Creates a logger with both file and console handlers. File handler
        uses rotating files to prevent unlimited growth.
        
        Args:
            name: Logger name (also used for log file naming)
            config: Optional Config instance. If None, creates and loads default config
            
        Returns:
            Configured logger instance
            
        Example:
            >>> # With explicit config
            >>> config = Config()
            >>> logger = LoggerManager.setup_logging("my_app", config)
            >>> 
            >>> # With automatic config
            >>> logger = LoggerManager.setup_logging("my_app")
        """
        # Get or create config
        if config is None:
            config = cls._get_config()
        
        # Resolve logging settings
        log_settings = cls._resolve_log_settings(config)
        log_file = cls._resolve_log_file(config, name)
        
        # Get or create logger
        logger = logging.getLogger(name)
        logger.setLevel(log_settings['level'])
        logger.propagate = False
        
        # Remove existing handlers to avoid duplicates
        for handler in logger.handlers[:]:
            logger.removeHandler(handler)
        
        # Setup file handler with rotation
        try:
            logging_settings = config.get_logging_settings()
            max_bytes = logging_settings.get('max_bytes', 10 * 1024 * 1024)
            backup_count = logging_settings.get('backup_count', 5)
        except (AttributeError, KeyError):
            max_bytes = 10 * 1024 * 1024
            backup_count = 5
            
        file_handler = RotatingFileHandler(
            log_file,
            maxBytes=max_bytes,
            backupCount=backup_count
        )
        file_handler.setLevel(log_settings['level'])
        file_formatter = logging.Formatter(
            log_settings['format'],
            datefmt=log_settings['date_format']
        )
        file_handler.setFormatter(file_formatter)
        logger.addHandler(file_handler)
        
        # Setup console handler
        console = logging.StreamHandler()
        console.setLevel(log_settings['level'])
        console_formatter = logging.Formatter(log_settings['format'])
        console.setFormatter(console_formatter)
        logger.addHandler(console)
        
        # Print setup confirmation
        print(f"\n[LOGGER SETUP] {name} configured:")
        print(f"  Level: {logging.getLevelName(log_settings['level'])}")
        print(f"  Log file: {log_file}")
        print(f"  Handlers: {len(logger.handlers)}\n")
        
        return logger


class LoggerFactory:
    """Create and manage context-specific loggers.
    
    Provides context-aware logging where different application contexts
    (live data, historical data, option chain) get their own log files
    while maintaining consistent formatting.
    
    SRP: ✓ COMPLIANT - Single responsibility: creating context-specific loggers
    
    Example:
        >>> # Live data logger writes to option_chain_monitor_api_live.log
        >>> live_logger = LoggerFactory.get_logger('live')
        >>> live_logger.info("Live data fetch started")
        >>> 
        >>> # History logger writes to option_chain_monitor_api_history.log
        >>> history_logger = LoggerFactory.get_logger('history')
        >>> history_logger.info("Historical data fetch started")
    """
    
    logger = logging.getLogger(f"{__name__}.LoggerFactory")
    _loggers = {}
    _config = None
    
    @classmethod
    def _get_config(cls) -> Config:
        """Get or create config instance.
        
        Returns:
            Config instance (cached at class level)
        """
        if cls._config is None:
            cls._config = Config()
            cls._config.load_from_xml()
        return cls._config
    
    @classmethod
    def get_logger(cls, context: str = None) -> logging.Logger:
        """Get or create logger for a specific context.
        
        Each context gets its own log file. Loggers are cached to prevent
        duplicate configuration.
        
        Args:
            context: One of 'live', 'history', 'option-chain', or None
                    If None, returns the default 'price_watcher' logger
        
        Returns:
            Configured logger instance with context-specific log file
            
        Example:
            >>> logger = LoggerFactory.get_logger('live')
            >>> logger.info("Live data fetch started")
            # Logs to: option_chain_monitor_api_live.log
        """
        # Use 'price_watcher' as default context
        if context is None:
            context = 'price_watcher'
        
        # Return cached logger if already created
        if context in cls._loggers:
            return cls._loggers[context]
        
        # Create new logger with context name
        logger = logging.getLogger(context)
        
        # Skip configuration if already configured
        if logger.handlers:
            cls._loggers[context] = logger
            return logger
        
        # Get config
        config = cls._get_config()
        
        # Configure logging level
        log_level = config.get_setting('log_level', 'DEBUG')
        if isinstance(log_level, int):
            level = log_level
        elif isinstance(log_level, str):
            level = _LOG_LEVEL_MAP.get(log_level.upper(), logging.DEBUG)
        else:
            level = logging.DEBUG
            
        logger.setLevel(level)
        
        # Get log file path with context name
        try:
            log_file = config.get_log_file_path(context)
        except (AttributeError, TypeError):
            logs_dir = os.path.join(os.getcwd(), 'logs')
            os.makedirs(logs_dir, exist_ok=True)
            log_file = os.path.join(logs_dir, f'{context}.log')
        
        # Get logging settings from config
        try:
            logging_settings = config.get_logging_settings()
        except AttributeError:
            logging_settings = {
                'level': level,
                'format': _LOG_FORMAT,
                'date_format': _LOG_DATE_FORMAT,
                'max_bytes': 10 * 1024 * 1024,
                'backup_count': 5,
            }
        
        # Setup file handler with rotation
        file_handler = RotatingFileHandler(
            log_file,
            maxBytes=logging_settings.get('max_bytes', 10 * 1024 * 1024),
            backupCount=logging_settings.get('backup_count', 5)
        )
        file_formatter = logging.Formatter(
            logging_settings.get('format', _LOG_FORMAT),
            datefmt=logging_settings.get('date_format', _LOG_DATE_FORMAT)
        )
        file_handler.setFormatter(file_formatter)
        logger.addHandler(file_handler)
        
        # Setup console handler
        console = logging.StreamHandler()
        console.setLevel(level)
        console_formatter = logging.Formatter(
            logging_settings.get('format', _LOG_FORMAT)
        )
        console.setFormatter(console_formatter)
        logger.addHandler(console)
        
        # Cache the logger
        cls._loggers[context] = logger
        return logger
    
    @classmethod
    def clear_cache(cls):
        """Clear cached loggers. Useful for testing."""
        cls._loggers.clear()
