"""
Centralized datetime handling for consistent timezone, formatting, and parsing.

This module provides a single source of truth for all datetime operations across
the application, ensuring consistent timezone handling, format strings, and 
market hours logic.

Usage:
    from core.datetime_helper import DateTimeHelper as DTH
    
    # Get current times
    now = DTH.now_local()
    utc_now = DTH.now_utc()
    ist_now = DTH.now_ist()
    
    # Format dates
    db_datetime = DTH.format_db_datetime()  # '2026-04-12 14:30:00'
    file_prefix = DTH.get_db_file_prefix()  # '12apr26'
    
    # Parse dates
    dt = DTH.parse_db_datetime('2026-04-12 14:30:00')
    dt = DTH.ensure_datetime(some_value)  # Handles both str and datetime
    
    # Market operations
    if DTH.is_market_hours():
        print("Market is open")
    
    # Testing support
    DTH.set_test_time(datetime(2026, 4, 12, 16, 0))
    assert DTH.is_past_cutoff() == True
    DTH.set_test_time(None)  # Reset
"""

from datetime import datetime, date, time, timedelta, timezone
from typing import Optional, Union, Tuple

try:
    from zoneinfo import ZoneInfo
except ImportError:
    # For Python < 3.9, fall back to pytz if available
    try:
        import pytz
        class ZoneInfo:
            """Fallback ZoneInfo implementation using pytz."""
            def __init__(self, name: str):
                self.name = name
                self._tz = pytz.timezone(name)
            
            def __repr__(self):
                return f"ZoneInfo(key='{self.name}')"
    except ImportError:
        # Last resort: manual timezone offset
        ZoneInfo = None


class DateTimeHelper:
    """
    Centralized datetime helper for consistent date/time operations.
    
    Benefits:
    - Single source of truth for datetime formats
    - Consistent timezone handling (UTC/IST/Local)
    - Easy to test (can mock current_time)
    - Clear, semantic method names
    - Market hours logic centralized
    """
    
    # ==================================================================
    # TIMEZONE DEFINITIONS
    # ==================================================================
    UTC = timezone.utc
    
    # IST timezone - use ZoneInfo if available, else create manually
    if ZoneInfo is not None:
        try:
            IST = ZoneInfo('Asia/Kolkata')
        except Exception:
            # Fallback to UTC+5:30 offset
            IST = timezone(timedelta(hours=5, minutes=30))
    else:
        IST = timezone(timedelta(hours=5, minutes=30))
    
    # ==================================================================
    # DATETIME CLASSES (for type creation - e.g., time(9, 15))
    # ==================================================================
    time = time            # Alias for datetime.time class
    timedelta = timedelta  # Alias for datetime.timedelta class
    
    # ==================================================================
    # FORMAT CONSTANTS
    # ==================================================================
    FORMAT_DB_DATETIME = '%Y-%m-%d %H:%M:%S'      # Database datetime
    FORMAT_DB_DATE = '%Y-%m-%d'                    # Database date
    FORMAT_ISO = '%Y-%m-%dT%H:%M:%S'              # ISO format
    FORMAT_FILE_DATE = '%d%b%y'                    # File naming: 12apr26
    FORMAT_FILE_MONTH = '%b%Y'                     # Folder naming: apr2026
    FORMAT_EXPIRY = '%d%b'                         # Expiry: 12APR
    FORMAT_TIME_ONLY = '%H:%M:%S'                  # Time display
    FORMAT_DISPLAY = '%Y-%m-%d %H:%M:%S %Z'       # Human readable
    
    # ==================================================================
    # MARKET HOURS (IST)
    # ==================================================================
    MARKET_OPEN = time(9, 15)
    MARKET_CLOSE = time(15, 30)
    MARKET_CUTOFF = time(15, 40)
    PRE_OPEN_START = time(9, 0)
    PRE_OPEN_END = time(9, 15)
    CRITICAL_PERIOD_START = time(9, 13)
    CRITICAL_PERIOD_END = time(9, 17)
    
    # ==================================================================
    # CURRENT TIME (supports testing via override)
    # ==================================================================
    _override_now: Optional[datetime] = None
    
    @classmethod
    def set_test_time(cls, test_datetime: Optional[datetime]) -> None:
        """Set a fixed time for testing. Pass None to reset to real time."""
        cls._override_now = test_datetime
    
    @classmethod
    def now_utc(cls) -> datetime:
        """Get current UTC time (timezone-aware)."""
        if cls._override_now:
            if cls._override_now.tzinfo is None:
                # Assume local time, convert to UTC
                return cls._override_now.replace(tzinfo=cls.UTC)
            return cls._override_now.astimezone(cls.UTC)
        return datetime.now(cls.UTC)
    
    @classmethod
    def now_ist(cls) -> datetime:
        """Get current IST time (timezone-aware)."""
        if cls._override_now:
            if cls._override_now.tzinfo is None:
                # Assume local time, convert to IST
                local_aware = cls._override_now.replace(tzinfo=cls.UTC)
                return local_aware.astimezone(cls.IST)
            return cls._override_now.astimezone(cls.IST)
        return datetime.now(cls.IST)
    
    @classmethod
    def now_local(cls) -> datetime:
        """Get current local time (timezone-naive for backward compatibility)."""
        if cls._override_now:
            return cls._override_now.replace(tzinfo=None)
        return datetime.now()
    
    # ==================================================================
    # TIMESTAMP OPERATIONS
    # ==================================================================
    
    @classmethod
    def utc_timestamp(cls) -> float:
        """Get current UTC timestamp (for database created_at fields)."""
        return cls.now_utc().timestamp()
    
    @classmethod
    def utc_timestamp_int(cls) -> int:
        """Get current UTC timestamp as integer."""
        return int(cls.utc_timestamp())
    
    @classmethod
    def local_timestamp(cls) -> float:
        """Get current local timestamp."""
        return cls.now_local().timestamp()
    
    @classmethod
    def from_timestamp(cls, ts: Union[int, float], tz: Optional[timezone] = None) -> datetime:
        """
        Convert timestamp to datetime with optional timezone.
        
        Args:
            ts: Unix timestamp
            tz: Optional timezone to apply
            
        Returns:
            datetime object
        """
        dt = datetime.fromtimestamp(ts)
        if tz:
            dt = dt.replace(tzinfo=tz)
        return dt
    
    # ==================================================================
    # FORMATTING
    # ==================================================================
    
    @classmethod
    def format_db_datetime(cls, dt: Optional[datetime] = None) -> str:
        """
        Format as database datetime: '2026-04-12 14:30:00'
        
        Args:
            dt: datetime to format (defaults to now)
            
        Returns:
            Formatted datetime string
        """
        dt = dt or cls.now_local()
        return dt.strftime(cls.FORMAT_DB_DATETIME)
    
    @classmethod
    def format_db_date(cls, dt: Optional[Union[datetime, date]] = None) -> str:
        """
        Format as database date: '2026-04-12'
        
        Args:
            dt: datetime or date to format (defaults to today)
            
        Returns:
            Formatted date string
        """
        dt = dt or cls.now_local()
        if isinstance(dt, datetime):
            dt = dt.date()
        return dt.strftime(cls.FORMAT_DB_DATE)
    
    @classmethod
    def format_iso(cls, dt: Optional[datetime] = None) -> str:
        """
        Format as ISO string: '2026-04-12T14:30:00'
        
        Args:
            dt: datetime to format (defaults to now)
            
        Returns:
            ISO formatted string
        """
        dt = dt or cls.now_local()
        return dt.isoformat()
    
    @classmethod
    def format_file_date(cls, dt: Optional[datetime] = None) -> str:
        """
        Format for file naming: '12apr26'
        
        Args:
            dt: datetime to format (defaults to now)
            
        Returns:
            Lowercase file date string
        """
        dt = dt or cls.now_local()
        return dt.strftime(cls.FORMAT_FILE_DATE).lower()
    
    @classmethod
    def format_file_month(cls, dt: Optional[datetime] = None) -> str:
        """
        Format for folder naming: 'apr2026'
        
        Args:
            dt: datetime to format (defaults to now)
            
        Returns:
            Lowercase folder name string
        """
        dt = dt or cls.now_local()
        return dt.strftime(cls.FORMAT_FILE_MONTH).lower()
    
    @classmethod
    def format_expiry(cls, dt: Union[datetime, int], uppercase: bool = True) -> str:
        """
        Format for option expiry: '12APR' or '12apr'
        
        Args:
            dt: datetime or timestamp
            uppercase: If True, return uppercase (default)
            
        Returns:
            Expiry date string
        """
        if isinstance(dt, int):
            dt = cls.from_timestamp(dt)
        result = dt.strftime(cls.FORMAT_EXPIRY)
        return result.upper() if uppercase else result.lower()
    
    @classmethod
    def format_time_only(cls, dt: Optional[datetime] = None) -> str:
        """
        Format time only: '14:30:00'
        
        Args:
            dt: datetime to format (defaults to now)
            
        Returns:
            Time string
        """
        dt = dt or cls.now_local()
        return dt.strftime(cls.FORMAT_TIME_ONLY)
    
    # ==================================================================
    # PARSING
    # ==================================================================
    
    @classmethod
    def parse_db_datetime(cls, date_str: str) -> datetime:
        """
        Parse database datetime: '2026-04-12 14:30:00'
        
        Args:
            date_str: Datetime string to parse
            
        Returns:
            datetime object
        """
        return datetime.strptime(date_str, cls.FORMAT_DB_DATETIME)
    
    @classmethod
    def parse_db_date(cls, date_str: str) -> date:
        """
        Parse database date: '2026-04-12'
        
        Args:
            date_str: Date string to parse
            
        Returns:
            date object
        """
        return datetime.strptime(date_str, cls.FORMAT_DB_DATE).date()
    
    @classmethod
    def parse_iso(cls, date_str: str) -> datetime:
        """
        Parse ISO format datetime string.
        
        Args:
            date_str: ISO formatted string
            
        Returns:
            datetime object
        """
        return datetime.fromisoformat(date_str)
    
    @classmethod
    def parse_flexible(cls, date_str: str) -> datetime:
        """
        Try to parse datetime from common formats.
        Attempts: ISO, DB_DATETIME, DB_DATE
        
        Args:
            date_str: Date string in various formats
            
        Returns:
            datetime object
            
        Raises:
            ValueError: If unable to parse
        """
        for fmt in [cls.FORMAT_ISO, cls.FORMAT_DB_DATETIME, cls.FORMAT_DB_DATE]:
            try:
                return datetime.strptime(date_str, fmt)
            except ValueError:
                continue
        # Try ISO parsing as last resort
        try:
            return datetime.fromisoformat(date_str)
        except ValueError:
            raise ValueError(f"Unable to parse datetime: {date_str}")
    
    @classmethod
    def ensure_datetime(cls, value: Union[str, datetime]) -> datetime:
        """
        Convert string to datetime if needed, else return as-is.
        
        Args:
            value: String or datetime object
            
        Returns:
            datetime object
        """
        if isinstance(value, str):
            return cls.parse_flexible(value)
        return value
    
    # ==================================================================
    # DATE CALCULATIONS
    # ==================================================================
    
    @classmethod
    def days_ago(cls, days: int) -> datetime:
        """Get datetime N days ago from now."""
        return cls.now_local() - timedelta(days=days)
    
    @classmethod
    def hours_ago(cls, hours: int) -> datetime:
        """Get datetime N hours ago from now."""
        return cls.now_local() - timedelta(hours=hours)
    
    @classmethod
    def add_days(cls, dt: datetime, days: int) -> datetime:
        """Add days to a datetime."""
        return dt + timedelta(days=days)
    
    @classmethod
    def add_hours(cls, dt: datetime, hours: int) -> datetime:
        """Add hours to a datetime."""
        return dt + timedelta(hours=hours)
    
    @classmethod
    def days_between(cls, dt1: datetime, dt2: datetime) -> int:
        """Calculate days between two datetimes."""
        return abs((dt2 - dt1).days)
    
    @classmethod
    def hours_between(cls, dt1: datetime, dt2: datetime) -> float:
        """Calculate hours between two datetimes."""
        return abs((dt2 - dt1).total_seconds() / 3600)
    
    @classmethod
    def start_of_day(cls, dt: Optional[datetime] = None) -> datetime:
        """Get start of day (00:00:00)."""
        dt = dt or cls.now_local()
        return dt.replace(hour=0, minute=0, second=0, microsecond=0)
    
    @classmethod
    def end_of_day(cls, dt: Optional[datetime] = None) -> datetime:
        """Get end of day (23:59:59)."""
        dt = dt or cls.now_local()
        return dt.replace(hour=23, minute=59, second=59, microsecond=999999)
    
    # ==================================================================
    # MARKET OPERATIONS
    # ==================================================================
    
    @classmethod
    def is_market_hours(cls, check_time: Optional[datetime] = None) -> bool:
        """
        Check if given time (or now) is within market hours (9:15-15:30 IST).
        
        Args:
            check_time: Time to check (defaults to now in IST)
            
        Returns:
            True if within market hours
        """
        check_time = check_time or cls.now_ist()
        current_time = check_time.time()
        return cls.MARKET_OPEN <= current_time <= cls.MARKET_CLOSE
    
    @classmethod
    def is_past_cutoff(cls, check_time: Optional[datetime] = None) -> bool:
        """
        Check if given time (or now) is past market cutoff (15:40 IST).
        
        Args:
            check_time: Time to check (defaults to now in IST)
            
        Returns:
            True if past cutoff
        """
        check_time = check_time or cls.now_ist()
        return check_time.time() >= cls.MARKET_CUTOFF
    
    @classmethod
    def is_critical_period(cls, check_time: Optional[datetime] = None) -> bool:
        """
        Check if given time is in critical period (9:13-9:17 IST).
        
        Args:
            check_time: Time to check (defaults to now in IST)
            
        Returns:
            True if in critical period
        """
        check_time = check_time or cls.now_ist()
        current_time = check_time.time()
        return cls.CRITICAL_PERIOD_START <= current_time <= cls.CRITICAL_PERIOD_END
    
    @classmethod
    def seconds_until_cutoff(cls) -> float:
        """
        Get seconds until market cutoff time.
        
        Returns:
            Seconds until cutoff (or next day's cutoff if already past)
        """
        now = cls.now_ist()
        today_cutoff = datetime.combine(now.date(), cls.MARKET_CUTOFF)
        
        # Make timezone-aware
        if hasattr(cls.IST, 'localize'):
            # pytz-style
            today_cutoff = cls.IST.localize(today_cutoff)
        else:
            # timezone-style
            today_cutoff = today_cutoff.replace(tzinfo=cls.IST)
        
        if now.time() >= cls.MARKET_CUTOFF:
            # Already past cutoff, return tomorrow's cutoff
            tomorrow = now.date() + timedelta(days=1)
            tomorrow_cutoff = datetime.combine(tomorrow, cls.MARKET_CUTOFF)
            if hasattr(cls.IST, 'localize'):
                tomorrow_cutoff = cls.IST.localize(tomorrow_cutoff)
            else:
                tomorrow_cutoff = tomorrow_cutoff.replace(tzinfo=cls.IST)
            return (tomorrow_cutoff - now).total_seconds()
        else:
            return (today_cutoff - now).total_seconds()
    
    @classmethod
    def combine_date_time(cls, dt: Union[date, datetime], t: time) -> datetime:
        """
        Combine date and time into datetime.
        
        Args:
            dt: date or datetime object
            t: time object
            
        Returns:
            Combined datetime
        """
        if isinstance(dt, datetime):
            dt = dt.date()
        return datetime.combine(dt, t)
    
    @classmethod
    def get_market_day_range(cls, days_back: int = 0) -> Tuple[datetime, datetime]:
        """
        Get start and end datetime for a market day.
        
        Args:
            days_back: Number of days to go back from today (0 = today)
            
        Returns:
            (start_datetime, end_datetime) tuple with market hours
        """
        target_date = cls.now_local().date() - timedelta(days=days_back)
        start = datetime.combine(target_date, cls.PRE_OPEN_START)
        end = datetime.combine(target_date, cls.MARKET_CLOSE)
        return start, end
    
    # ==================================================================
    # FILE/FOLDER HELPERS
    # ==================================================================
    
    @classmethod
    def get_db_folder_name(cls, dt: Optional[datetime] = None) -> str:
        """
        Get folder name for database files: 'apr2026'
        
        Args:
            dt: datetime to format (defaults to now)
            
        Returns:
            Lowercase folder name
        """
        return cls.format_file_month(dt)
    
    @classmethod
    def get_db_file_prefix(cls, dt: Optional[datetime] = None) -> str:
        """
        Get file prefix for database files: '12apr26'
        
        Args:
            dt: datetime to format (defaults to now)
            
        Returns:
            Lowercase file prefix
        """
        return cls.format_file_date(dt)


# ==================================================================
# CONVENIENCE ALIASES (optional, for brevity)
# ==================================================================

DTH = DateTimeHelper  # Shorter alias for imports
