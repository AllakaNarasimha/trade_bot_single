"""
trading_api.py

Self-contained single-file version of the core classes referenced by
`trading_api/main.py`. This file implements minimal, safe stubs for the
APIs and interfaces so you can run it directly as a substitute for the
original package while testing or consolidating code.

Usage:
    python trading_api.py

The file exposes a `main()` function that mirrors the behaviour of
`trading_api/main.py` but uses the local classes below.
"""

from __future__ import annotations

# ---------------------------------------------------------------------------
# Standard library imports (all consolidated here — do not import elsewhere)
# ---------------------------------------------------------------------------
import argparse
import hashlib
import json
import logging
import os
import random
import subprocess
import sys
import threading
import time
import webbrowser
import xml.etree.ElementTree as ET
from enum import Enum
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple, Union
from urllib.parse import urlparse

# ---------------------------------------------------------------------------
# Third-party imports (installed via requirements.txt)
# ---------------------------------------------------------------------------
import pandas as pd
import requests

# ---------------------------------------------------------------------------
# Core module imports (shared configuration and logging)
# ---------------------------------------------------------------------------
from core.config import Config
from core.logger import LoggerManager
from core.datetime_helper import DateTimeHelper as DTH

# ---------------------------------------------------------------------------
# Optional third-party imports (graceful fallback when not installed)
# ---------------------------------------------------------------------------
try:
    from dhanhq import dhanhq  # type: ignore
except ImportError:
    dhanhq = None  # type: ignore

try:
    from fyers_apiv3 import fyersModel  # type: ignore
    from fyers_apiv3.FyersWebsocket.data_ws import FyersDataSocket  # type: ignore
except ImportError:
    fyersModel = None  # type: ignore
    FyersDataSocket = None  # type: ignore


def _open_browser(url: str) -> bool:
    """Try multiple methods to open the system browser.

    Returns True if a launch was attempted, False otherwise.
    """
    try:
        # Windows native
        if hasattr(os, 'startfile'):
            os.startfile(url)
            return True
    except Exception:
        pass
    try:
        # Standard library fallback
        webbrowser.open(url, new=2)
        return True
    except Exception:
        pass
    try:
        # Platform-specific fallbacks
        if sys.platform.startswith('darwin'):
            subprocess.run(['open', url], check=False)
            return True
        if sys.platform.startswith('linux'):
            subprocess.run(['xdg-open', url], check=False)
            return True
        if sys.platform.startswith('win'):
            subprocess.run(['cmd', '/c', 'start', '', url], shell=True, check=False)
            return True
    except Exception:
        pass
    return False


class IAuthentication:
    def authenticate(self, config: Dict[str, Any]) -> Any:
        raise NotImplementedError()


class IOrderManagement:
    def get_all_orders(self) -> List[Dict[str, Any]]:
        raise NotImplementedError()

    def get_order_status(self, order_id: str) -> Dict[str, Any]:
        raise NotImplementedError()


class IFundManagement:
    def get_balance(self) -> Dict[str, Any]:
        raise NotImplementedError()

    def get_holdings(self) -> List[Dict[str, Any]]:
        raise NotImplementedError()

    def get_positions(self) -> List[Dict[str, Any]]:
        raise NotImplementedError()

    def get_margin_requirement(self, symbol: str, qty: int) -> Dict[str, Any]:
        raise NotImplementedError()


class IPriceWatcher:
    def get_price(self, symbol: str = None) -> Dict[str, Any]:
        raise NotImplementedError()

    def get_quotes(self, symbols: List[str]) -> List[Dict[str, Any]]:
        raise NotImplementedError()

    def get_historical_data(self, symbol: str, period: str, otype: str, start: int, end: int) -> List[Tuple]:
        raise NotImplementedError()

    def get_option_chain(self, symbol: str, strikecount: int = 1, timestamp: str = "") -> Dict[str, Any]:
        raise NotImplementedError()

    def subscribe_to_price(self, symbol: str, callback: Callable[[str, Dict[str, Any]], None]) -> bool:
        raise NotImplementedError()

    def unsubscribe_from_price(self, symbol: str) -> None:
        raise NotImplementedError()

    def subscribe_to_depth(self, symbol: str, callback: Callable[[str, Any], None]) -> bool:
        raise NotImplementedError()

    def unsubscribe_from_depth(self, symbol: str) -> None:
        raise NotImplementedError()


# Config class now imported from core.config module
# See: from core.config import Config at the top of this file


# --- Inlined utilities ---


# DhanMaster (adapted from utils/dhan_master.py)
class DhanMaster:
    """
    Utility to download, cache, and query the Dhan scrip master file.
    """

    BASE_URL = "https://images.dhan.co/api-data/api-scrip-master.csv"
    
    # Security: Whitelist of allowed column names for filtering
    # This prevents potential injection attacks via column names
    ALLOWED_FILTER_COLUMNS = {
        'SEM_EXM_EXCH_ID',
        'SEM_SEGMENT',
        'SEM_INSTRUMENT_NAME',
        'SEM_TRADING_SYMBOL',
        'SEM_SMST_SECURITY_ID',
        'SM_SYMBOL_NAME',
        'SEM_LOT_UNITS',
        'SEM_STRIKE_PRICE',
        'SEM_EXPIRY_DATE',
        'SEM_OPTION_TYPE',
    }

    def __init__(self, base_url=BASE_URL, data_dir: str = "dhan_master"):
        self.base_url = base_url
        self.data_dir = data_dir
        os.makedirs(self.data_dir, exist_ok=True)
        self._cache = {}

    def _file_path(self, date: str) -> str:
        return os.path.join(self.data_dir, f"master_{date}.csv")

    def _download(self, date: str) -> str:
        file_path = self._file_path(date)
        if not os.path.exists(file_path):
            print(f"Downloading master file for {date}...")
            response = requests.get(self.BASE_URL)
            response.raise_for_status()
            with open(file_path, "wb") as f:
                f.write(response.content)
        return file_path

    def _load(self, date: str) -> pd.DataFrame:
        if date not in self._cache:
            file_path = self._download(date)
            df = pd.read_csv(file_path)
            self._cache[date] = df
        return self._cache[date]

    def get_record(self, filters: dict, date: str | None = None) -> dict | None:
        if date is None:
            date = DTH.format_db_date()

        df = self._load(date)

        filtered = df.copy()
        for col, val in filters.items():
            # Security: Validate column name against whitelist
            if col not in self.ALLOWED_FILTER_COLUMNS:
                raise ValueError(
                    f"Invalid filter column: '{col}'. "
                    f"Allowed columns: {', '.join(sorted(self.ALLOWED_FILTER_COLUMNS))}"
                )
            if col not in df.columns:
                raise ValueError(f"Column '{col}' not found in master file")
            filtered = filtered[filtered[col].astype(str).str.upper() == str(val).upper()]

        if not filtered.empty:
            return filtered.iloc[0].to_dict()
        return None

    def refresh(self, date: str | None = None):
        if date is None:
            date = DTH.format_db_date()
        file_path = self._download(date)
        df = pd.read_csv(file_path)
        self._cache[date] = df


# OAuth handler (inlined from utils/oauth_handler.py)
class BaseOAuthCallbackHandler(BaseHTTPRequestHandler):
    callback_data = {}

    def do_GET(self):
        try:
            extracted_data = self.extract_callback_data()
            if extracted_data:
                self.send_success_response()
                self.store_callback_data(extracted_data)
            else:
                self.send_error_response()
        except Exception as e:
            print(f"Callback handler error: {e}")
            self.send_error_response()

    def extract_callback_data(self):
        data = {}
        if 'code=' in self.path:
            data['code'] = self.path.split('code=')[1].split('&')[0]
        if 'access_token=' in self.path:
            data['access_token'] = self.path.split('access_token=')[1].split('&')[0]
        if 'tokenId=' in self.path:
            data['tokenId'] = self.path.split('tokenId=')[1].split('&')[0]
        return data if data else None

    def store_callback_data(self, data):
        self.callback_data.update(data)
        for key, value in data.items():
            print(f"[OK] {key} received: {value[:20]}...")

    def send_success_response(self):
        self.send_response(200)
        self.send_header('Content-type', 'text/html; charset=utf-8')
        self.end_headers()
        html = '''
            <html>
                <head><title>Authorization Successful</title></head>
                <body style="font-family: Arial; text-align: center; padding: 50px;">
                    <h1>Authorization Successful</h1>
                    <p>You can now close this window and return to your application.</p>
                </body>
            </html>
        '''
        self.wfile.write(html.encode('utf-8'))

    def send_error_response(self):
        self.send_response(400)
        self.send_header('Content-type', 'text/html; charset=utf-8')
        self.end_headers()
        html = '''
            <html>
                <head><title>Authorization Failed</title></head>
                <body style="font-family: Arial; text-align: center; padding: 50px;">
                    <h1>Authorization Failed</h1>
                    <p>An error occurred during authorization. Please try again.</p>
                </body>
            </html>
        '''
        self.wfile.write(html.encode('utf-8'))

    def log_message(self, format, *args):
        pass


class OAuthCallbackServer:
    def __init__(self, handler_class=BaseOAuthCallbackHandler, host: str = 'localhost', port: int = 8000, timeout: int = 120):
        self.handler_class = handler_class
        self.host = host
        self.port = port
        self.timeout = timeout
        self.server = None

    def listen_for_callback(self):
        try:
            self.handler_class.callback_data = {}
            self.server = HTTPServer((self.host, self.port), self.handler_class)
            print(f"Listening for callback on http://{self.host}:{self.port}/...")
            server_thread = threading.Thread(target=self.server.handle_request, daemon=True)
            server_thread.start()
            server_thread.join(timeout=self.timeout)
            return self.handler_class.callback_data if self.handler_class.callback_data else None
        except Exception as e:
            print(f"Callback server error: {e}")
            return None
        finally:
            if self.server:
                self.server.server_close()


class FyersOAuthCallbackHandler(BaseOAuthCallbackHandler):
    def extract_callback_data(self):
        data = {}
        if 'auth_code=' in self.path:
            data['auth_code'] = self.path.split('auth_code=')[1].split('&')[0]
        elif 'code=' in self.path:
            data['code'] = self.path.split('code=')[1].split('&')[0]
        elif 'access_token=' in self.path:
            data['access_token'] = self.path.split('access_token=')[1].split('&')[0]
        return data if data else None


class DhanOAuthCallbackHandler(BaseOAuthCallbackHandler):
    def extract_callback_data(self):
        data = {}
        if 'tokenId=' in self.path:
            data['tokenId'] = self.path.split('tokenId=')[1].split('&')[0]
        return data if data else None


# LoggerManager class now imported from core.logger module


# Instrument reader (inlined from utils/instrument_reader.py)
class UrlType(Enum):
    CM = "cm"
    FO = "fo"
    CD = "cd"
    MCX_COM = "mcx_com"
    BSE_COM = "bse_com"
    BSE_FO = "bse_fo"


class InstrumentDownloader:
    """Downloads and caches instrument CSV files from remote URLs.

    Extracted from ``InstrumentReader`` to satisfy SRP — network I/O is a
    distinct concern from DataFrame construction/parsing.
    """

    def __init__(self, url_dict: dict, file_dict: dict, folder: str) -> None:
        self._url_dict = url_dict
        self._file_dict = file_dict
        self._folder = folder

    def _local_path(self, url_type: 'UrlType') -> str:
        return os.path.join(self._folder, self._file_dict.get(url_type, "invalid.csv"))

    def is_fresh(self, url_type: 'UrlType') -> bool:
        """Return True if the cached file was created or downloaded today."""
        path = self._local_path(url_type)
        if os.path.exists(path):
            return DTH.from_timestamp(os.path.getctime(path)).date() == DTH.now_local().date()
        return False

    def ensure_downloaded(self, url_type: 'UrlType') -> Optional[str]:
        """Return path to a fresh local CSV, downloading it first if stale.

        Returns ``None`` only when the URL is unknown *and* no local copy
        exists at all.
        """
        url = self._url_dict.get(url_type)
        if not url:
            print(f"URL not found for {url_type}")
            return None
        local_path = self._local_path(url_type)
        if not self.is_fresh(url_type):
            try:
                response = requests.get(url)
                response.raise_for_status()
                with open(local_path, 'w', encoding='utf-8') as fh:
                    fh.write(response.text)
            except Exception as e:
                print(f"Download error for {url_type}: {e}")
                # Fall back to stale cache if present, else propagate failure.
                return local_path if os.path.exists(local_path) else None
        return local_path


class InstrumentReader:
    data_folder = "market_data"

    def initialize(self):
        if not os.path.exists(self.data_folder):
            os.makedirs(self.data_folder)
        if not os.path.exists(self.contract_folder):
            os.makedirs(self.contract_folder)
        self.url_dict = {
            UrlType.CM: "https://public.fyers.in/sym_details/NSE_CM.csv",
            UrlType.FO: "https://public.fyers.in/sym_details/NSE_FO.csv",
            UrlType.CD: "https://public.fyers.in/sym_details/NSE_CD.csv",
            UrlType.MCX_COM: "https://public.fyers.in/sym_details/MCX_COM.csv",
            UrlType.BSE_COM: "https://public.fyers.in/sym_details/BSE_CM.csv",
            UrlType.BSE_FO: "https://public.fyers.in/sym_details/BSE_FO.csv"
        }
        self.nse_file_dict = {
            UrlType.CM: "nse_cm.csv",
            UrlType.FO: "nse_fo.csv",
            UrlType.CD: "nse_cd.csv",
            UrlType.MCX_COM: "nse_mcx_com.csv",
            UrlType.BSE_COM: "nse_bse_com.csv",
            UrlType.BSE_FO: "nse_bse_fo.csv"
        }
        self.ab_nse_file_dict = {
            UrlType.CM: "ab_nse_cm.csv",
            UrlType.FO: "ab_nse_fo.csv",
            UrlType.CD: "ab_nse_cd.csv",
            UrlType.MCX_COM: "ab_nse_mcx_com.csv",
            UrlType.BSE_COM: "ab_nse_bse_com.csv",
            UrlType.BSE_FO: "ab_nse_bse_fo.csv"
        }

    def __init__(self, data_folder):
        self.data_folder = data_folder
        self.contract_folder = self.data_folder
        self.initialize()
        self._downloader = InstrumentDownloader(self.url_dict, self.nse_file_dict, self.contract_folder)

    def get_csv_data(self, url_type) -> Optional[pd.DataFrame]:
        """Return a DataFrame for *url_type*, downloading if the cache is stale."""
        local_path = self._downloader.ensure_downloaded(url_type)
        if not local_path or not os.path.exists(local_path):
            return None
        try:
            return pd.read_csv(local_path, header=None)
        except Exception as e:
            print(f"CSV read error for {url_type}: {e}")
            return None


# Instrument expiry fetcher (inlined from utils/expiry_instrument_fetcher.py)
class InstrumentExpiryFetcher:
    def __init__(self, data):
        self.expiry_start_date = 7
        self.expiry_date = 8
        self.strike_price = 15
        self.option = 16
        self.symbol = 9
        self.symbol_info = 1
        self.spot = 13
        if isinstance(data, pd.DataFrame):
            self.df = data.copy()
            self.df['expiry_start_date'] = pd.to_datetime(self.df[self.expiry_start_date])
            self.df['expiry_date'] = pd.to_datetime(self.df[self.expiry_date])
            self.df['strike_price'] = self.df[self.strike_price].astype(float)
            self.df['option'] = self.df[self.option].astype(str)
            self.df['symbol'] = self.df[self.symbol].astype(str)
            self.df['spot'] = self.df[self.spot].astype(str)
        else:
            self.df = pd.DataFrame(data)

    def get_futures_by_expiry_index(self, spot_name: str, expiry_index: int):
        futures = self.df[(self.df['spot'] == spot_name) & (self.df['symbol'].str.contains('FUT'))].copy()
        futures = futures.sort_values('expiry_date')
        if expiry_index < len(futures):
            return futures.iloc[expiry_index].to_dict()
        return None


# NSE market status (inlined from utils/nse_market_status.py)
class NSEMarketStatus:
    def __init__(self):
        self._holidays_cache = None
        self._cache_time = None
        self._cache_duration = DTH.timedelta(hours=24)

    def get_holidays(self, market_type: str = "CM"):
        return []

    def is_market_open(self, market_type: str = "equity", check_time=None):
        return {"is_open": False, "session": "closed", "message": "NSE check stub"}

    def get_market_status(self):
        return {"equity": self.is_market_open("equity"), "derivatives": self.is_market_open("derivatives"), "timestamp": DTH.format_iso(), "timezone": "IST"}

    def is_holiday(self, check_date: Any, market_type: str = "CM") -> bool:
        """Return True if check_date falls on a known trading holiday.

        This is a stub implementation — the holidays list is always empty so it
        always returns False. Replace `get_holidays` with a real data source to
        make this accurate.
        """
        try:
            holidays = self.get_holidays(market_type)
            if not holidays:
                return False
            date_val = check_date.date() if hasattr(check_date, 'date') else check_date
            return date_val in holidays
        except Exception:
            return False


_nse_market_status = NSEMarketStatus()


# TokenManager
class TokenManager:
    def __init__(self, token_dir: str = ".tokens", config_file: str = "config.xml"):
        self.config_file = Path(config_file)
        
        # Try to read token_dir from config.xml first
        token_dir_from_config = self._read_token_dir_from_config(config_file)
        if token_dir_from_config:
            self.token_dir = Path(token_dir_from_config)
        else:
            # Fallback to default relative path
            self.token_dir = Path(__file__).parent / token_dir
        
        self.token_dir.mkdir(exist_ok=True, parents=True)
    
    def _read_token_dir_from_config(self, config_file: str) -> Optional[str]:
        """Read token_dir from config.xml settings section."""
        try:
            config_paths = [
                Path(config_file),
                Path(__file__).parent / config_file,
                Path.home() / 'trading_api' / config_file,
            ]
            for config_path in config_paths:
                if config_path.exists():
                    tree = ET.parse(config_path)
                    root = tree.getroot()
                    settings = root.find('settings')
                    if settings is not None:
                        token_dir = settings.findtext('token_dir')
                        if token_dir:
                            return token_dir.strip()
                    break
        except Exception as e:
            print(f"Warning: Could not read token_dir from config: {e}")
        return None

    def save_token(self, broker_name: str, token_data: Dict[str, Any]) -> bool:
        try:
            token_file = self.token_dir / f"{broker_name}_token.json"
            with open(token_file, 'w') as f:
                json.dump(token_data, f, indent=2)
            print(f"[OK] Token saved for {broker_name}: {token_file}")
            return True
        except Exception as e:
            print(f"Error saving token for {broker_name}: {e}")
            return False

    def load_token(self, broker_name: str) -> Optional[Dict[str, Any]]:
        try:
            token_file = self.token_dir / f"{broker_name}_token.json"
            if token_file.exists():
                with open(token_file, 'r') as f:
                    token_data = json.load(f)
                print(f"[OK] Token loaded for {broker_name} {token_file} from cache (.tokens folder)")
                return token_data
        except Exception as e:
            print(f"Error loading token from cache for {broker_name}: {e}")
        return None

    def backup_token(self, broker_name: str) -> bool:
        """Rename {broker_name}_token.json to {broker_name}_token.json.bak."""
        token_file = self.token_dir / f"{broker_name}_token.json"
        if token_file.exists():
            backup = token_file.with_suffix(".json.bak")
            if backup.exists():
                backup.unlink()
            token_file.rename(backup)
            print(f"[*] Backed up old token to {backup}")
            return True
        return False


class DhanOAuthFlow:
    """Owns the three-step Dhan OAuth dance: consent generation → browser login → consent consumption.

    Extracted from DhanAPI to satisfy SRP — DhanAPI should not own the OAuth protocol steps.
    """

    def __init__(
        self,
        auth_url: str,
        app_id: str,
        app_secret: str,
        client_id: str,
        redirect_uri: str,
    ) -> None:
        self._auth_url = auth_url
        self._app_id = app_id
        self._app_secret = app_secret
        self._client_id = client_id
        self._redirect_uri = redirect_uri

    def generate_consent(self) -> Optional[str]:
        try:
            url = f"{self._auth_url}/app/generate-consent"
            if self._client_id:
                url += f"?client_id={self._client_id}"
            headers = {'app_id': self._app_id, 'app_secret': self._app_secret}
            response = requests.post(url, headers=headers, timeout=10)
            if response.status_code == 200:
                data = response.json()
                consent_app_id = data.get('consentAppId')
                if consent_app_id:
                    print(f"[OK] Consent generated: {consent_app_id[:20]}...")
                    return consent_app_id
        except Exception as e:
            print(f"Generate consent error: {e}")
        return None

    def browser_login(self, consent_app_id: str) -> Optional[str]:
        try:
            login_url = f"{self._auth_url}/login/consentApp-login?consentAppId={consent_app_id}"
            print(f"\nOpening login URL: {login_url}")
            _open_browser(login_url)
            try:
                parsed = urlparse(self._redirect_uri or 'http://localhost:8000')
                host = parsed.hostname or 'localhost'
                port = parsed.port or 8000
            except Exception:
                host, port = 'localhost', 8000
            callback_server = OAuthCallbackServer(DhanOAuthCallbackHandler, host=host, port=port)
            callback_data = callback_server.listen_for_callback()
            if callback_data and 'tokenId' in callback_data:
                print(f"[OK] Received token ID from callback")
                return callback_data['tokenId']
        except Exception as e:
            print(f"Browser login error: {e}")
        return None

    def consume_consent(self, token_id: str) -> Optional[str]:
        try:
            url = f"{self._auth_url}/app/consumeApp-consent"
            headers = {'app_id': self._app_id, 'app_secret': self._app_secret, 'tokenId': token_id}
            response = requests.post(url, headers=headers, timeout=10)
            if response.status_code == 200:
                data = response.json()
                access_token = data.get('accessToken')
                if access_token:
                    print(f"[OK] Access token obtained: {access_token[:20]}...")
                    return access_token
        except Exception as e:
            print(f"Consume consent error: {e}")
        return None

    def run(self) -> Optional[str]:
        """Orchestrate the full OAuth dance; returns the access token or None."""
        print("Initiating DhanHQ OAuth flow...")
        consent_app_id = self.generate_consent()
        if not consent_app_id:
            print("Error: Failed to generate consent")
            return None
        token_id = self.browser_login(consent_app_id)
        if not token_id:
            print("Error: Failed to receive token ID")
            return None
        access_token = self.consume_consent(token_id)
        if not access_token:
            print("Error: Failed to consume consent")
            return None
        return access_token


class DhanTokenLifecycle:
    """Owns token validation and renewal for the Dhan API.

    Extracted from DhanAPI to satisfy SRP — token health management is not
    the same responsibility as executing trading operations.
    """

    def __init__(self, base_url: str) -> None:
        self._base_url = base_url

    def validate(self, dhan_client: Any) -> bool:
        try:
            if not dhan_client:
                return False
            limits = dhan_client.get_fund_limits()
            if limits and isinstance(limits, dict) and limits.get('status') == 'failure':
                return False
            return limits is not None
        except Exception as e:
            print(f"Token validation error: {e}")
            return False

    def renew(self, access_token: str) -> Optional[str]:
        """POST to the Dhan RenewToken endpoint; returns the new token string or None."""
        try:
            url = f"{self._base_url}/RenewToken"
            headers = {'Authorization': f'Bearer {access_token}'}
            response = requests.post(url, headers=headers, timeout=10)
            if response.status_code == 200:
                data = response.json()
                new_token = data.get('accessToken')
                if new_token:
                    print("[OK] Token renewed successfully")
                    return new_token
        except Exception as e:
            print(f"Token renewal error: {e}")
        return None


class DhanAPI(IAuthentication, IOrderManagement, IFundManagement, IPriceWatcher):
    """Dhan trading API implementation (adapted from implementations/dhan_api.py).

    This version attempts to use the `dhanhq` package when available but
    remains safe when it's not installed (returns errors or fallbacks).
    """

    def __init__(self):
        self._base_url = "https://api.dhan.co/v2"
        self._auth_url = "https://auth.dhan.co"
        self._client_id: Optional[str] = None
        self._access_token: Optional[str] = None
        self._app_id: Optional[str] = None
        self._app_secret: Optional[str] = None
        self._dhan_client: Optional[Any] = None
        self._is_authenticated = False
        self._subscriptions: Dict[str, Callable] = {}
        self._redirect_uri: Optional[str] = None
        self._token_manager = TokenManager()
        self._token_lifecycle = DhanTokenLifecycle(self._base_url)

        self._dhanhq_module = dhanhq
        self._DHAN_AVAILABLE = dhanhq is not None
        if not self._DHAN_AVAILABLE:
            print("Warning: dhanhq library not installed. Install with: pip install dhanhq")

    def authenticate(self, credentials: Dict[str, Any]) -> List[Union[str, Any]]:
        print("AUTHENTICATE START")
        try:
            if not self._DHAN_AVAILABLE:
                return ["error", "dhanhq library not installed"]

            self._client_id = credentials.get('client_id')
            self._app_id = credentials.get('app_id')
            self._app_secret = credentials.get('app_secret')
            self._redirect_uri = credentials.get('callback_url', 'http://localhost:8000')

            cached_token_data = self._token_manager.load_token('dhan')
            if cached_token_data and 'access_token' in cached_token_data:
                self._access_token = cached_token_data['access_token']
                self._client_id = cached_token_data.get('client_id', self._client_id)
                self._dhan_client = self._dhanhq_module(self._client_id, self._access_token)
                if self._validate_token():
                    self._is_authenticated = True
                    print("AUTHENTICATE SUCCESS")
                    return ["success", self._dhan_client]

            access_token = credentials.get('access_token')
            if access_token:
                result = self._authenticate_with_token(access_token)
                if result:
                    return ["success", self._dhan_client]
                else:
                    return ["error", "Direct token authentication failed"]

            if self._app_id and self._app_secret:
                result = self._authenticate_with_oauth()
                if result:
                    return ["success", self._dhan_client]
                else:
                    return ["error", "OAuth authentication failed"]

            return ["error", "No valid authentication method"]
        except Exception as e:
            print(f"AUTHENTICATE ERROR: {e}")
            return ["error", str(e)]

    def _authenticate_with_token(self, access_token: Optional[str] = None) -> bool:
        try:
            if access_token:
                self._access_token = access_token
            print("Attempting direct token authentication...")
            self._dhan_client = self._dhanhq_module(self._client_id, self._access_token)
            self._is_authenticated = True
            self._token_manager.save_token('dhan', {'access_token': self._access_token, 'client_id': self._client_id})
            print("[OK] Successfully authenticated with Dhan API (direct token)")
            return True
        except Exception as e:
            print(f"Direct token authentication error: {e}")
            return False

    def _authenticate_with_oauth(self) -> bool:
        try:
            flow = DhanOAuthFlow(
                auth_url=self._auth_url,
                app_id=self._app_id,
                app_secret=self._app_secret,
                client_id=self._client_id,
                redirect_uri=self._redirect_uri,
            )
            self._access_token = flow.run()
            if not self._access_token:
                return False
            print("Attempting OAuth token authentication...")
            self._dhan_client = self._dhanhq_module(self._client_id, self._access_token)
            self._is_authenticated = True
            self._token_manager.save_token('dhan', {'access_token': self._access_token, 'client_id': self._client_id})
            print("[OK] Successfully authenticated with Dhan API (OAuth flow)")
            return True
        except Exception as e:
            print(f"OAuth authentication error: {e}")
            return False

    def _ensure_authenticated(self) -> bool:
        try:
            if not self._is_authenticated:
                print("[INFO] Not authenticated, initiating full authentication...")
                if self._app_id and self._app_secret:
                    return self._authenticate_with_oauth()
                else:
                    print("[ERROR] No app credentials available for authentication")
                    return False
            if not self._validate_token():
                print("[INFO] Token validation failed, attempting refresh...")
                if self._renew_token():
                    if self._validate_token():
                        print("[OK] Token refreshed successfully")
                        return True
                    else:
                        print("[INFO] Token refresh validation failed, trying full authentication...")
                else:
                    print("[INFO] Token refresh failed, trying full authentication...")
                if self._app_id and self._app_secret:
                    print("[INFO] Initiating full OAuth re-authentication...")
                    return self._authenticate_with_oauth()
                else:
                    print("[ERROR] No app credentials available for re-authentication")
                    self._is_authenticated = False
                    return False
            return True
        except Exception as e:
            print(f"[ERROR] Authentication check failed: {e}")
            self._is_authenticated = False
            return False

    def _validate_token(self) -> bool:
        return self._token_lifecycle.validate(self._dhan_client)

    def _renew_token(self) -> bool:
        new_token = self._token_lifecycle.renew(self._access_token)
        if new_token:
            self._access_token = new_token
            return True
        return False

    def get_token(self) -> str:
        return self._access_token or ""

    def refresh_token(self) -> bool:
        try:
            if not self._is_authenticated:
                return False
            return self._renew_token()
        except Exception as e:
            print(f"Dhan token refresh error: {e}")
            return False

    def is_authenticated(self) -> bool:
        return self._is_authenticated

    def place_order(self, order_details: Dict[str, Any]) -> Dict[str, Any]:
        try:
            if not self._ensure_authenticated():
                return {'error': 'Authentication failed'}
            if not self._DHAN_AVAILABLE:
                return {'error': 'dhanhq library not available'}
            if not self._dhan_client:
                return {'error': 'Dhan client not initialized'}
            symbol = order_details.get('symbol', '')
            quantity = order_details.get('quantity', 1)
            price = order_details.get('price', 0)
            order_type = order_details.get('order_type', 'LIMIT')
            side = order_details.get('side', 'BUY')
            response = self._dhan_client.place_order(symbol=symbol, quantity=quantity, price=price, order_type=order_type, side=side)
            return {'order_id': response.get('orderId'), 'status': 'pending', 'message': 'Order placed successfully'}
        except Exception as e:
            return {'error': str(e)}

    def modify_order(self, order_id: str, modification_details: Dict[str, Any]) -> Dict[str, Any]:
        try:
            if not self._ensure_authenticated():
                return {'error': 'Authentication failed'}
            if not self._dhan_client:
                return {'error': 'Dhan client not initialized'}
            response = self._dhan_client.modify_order(order_id=order_id, order_details=modification_details)
            return {'order_id': order_id, 'status': 'modified', 'message': 'Order modified successfully'}
        except Exception as e:
            return {'error': str(e)}

    def cancel_order(self, order_id: str) -> bool:
        try:
            if not self._ensure_authenticated():
                return False
            if not self._dhan_client:
                return False
            self._dhan_client.cancel_order(order_id=order_id)
            return True
        except Exception as e:
            print(f"Dhan cancel order error: {e}")
            return False

    def get_order_status(self, order_id: str) -> Dict[str, Any]:
        try:
            if not self._ensure_authenticated():
                return {'error': 'Authentication failed'}
            if not self._dhan_client:
                return {'error': 'Dhan client not initialized'}
            order = self._dhan_client.get_order_by_id(order_id=order_id)
            return {'order_id': order_id, 'status': order.get('status', 'unknown'), 'quantity': order.get('quantity'), 'price': order.get('price')}
        except Exception as e:
            return {'error': str(e)}

    def get_all_orders(self) -> List[Dict[str, Any]]:
        try:
            if not self._ensure_authenticated():
                return []
            if not self._dhan_client:
                return []
            orders = self._dhan_client.get_order_list()
            return orders if orders else []
        except Exception as e:
            print(f"Dhan get all orders error: {e}")
            return []

    def get_balance(self) -> Dict[str, Any]:
        try:
            if not self._ensure_authenticated():
                return {'error': 'Authentication failed'}
            if not self._dhan_client:
                return {'error': 'Dhan client not initialized'}
            limits = self._dhan_client.get_fund_limits()
            return {'available': limits.get('availabelBalance', 0), 'used': limits.get('utilizedAmount', 0), 'total': limits.get('net', 0), 'message': 'Balance fetched successfully'}
        except Exception as e:
            return {'error': str(e)}

    def get_holdings(self) -> Dict[str, Any]:
        try:
            if not self._ensure_authenticated():
                return {'error': 'Authentication failed'}
            if not self._dhan_client:
                return {'error': 'Dhan client not initialized'}
            holdings = self._dhan_client.get_holdings()
            return holdings if holdings else {}
        except Exception as e:
            return {'error': str(e)}

    def get_positions(self) -> Dict[str, Any]:
        try:
            if not self._ensure_authenticated():
                return {'error': 'Authentication failed'}
            if not self._dhan_client:
                return {'error': 'Dhan client not initialized'}
            positions = self._dhan_client.get_positions()
            return positions if positions else {}
        except Exception as e:
            return {'error': str(e)}

    def get_margin_requirement(self, symbol: Any, quantity: int) -> Dict[str, Any]:
        try:
            if not self._ensure_authenticated():
                return {'error': 'Authentication failed'}
            if not self._dhan_client:
                return {'error': 'Dhan client not initialized'}
            price_data = self.get_price(symbol)
            if 'error' in price_data:
                return {'error': 'Unable to fetch price for margin calculation'}
            ltp = price_data.get('ltp', 0)
            if ltp == 0:
                return {'error': 'Invalid price for margin calculation'}
            margin_required = quantity * ltp * 0.1
            return {'margin_required': margin_required, 'estimated': True, 'assumptions': '10% margin on order value', 'ltp': ltp, 'quantity': quantity}
        except Exception as e:
            return {'error': str(e)}

    def get_price(self, symbol: str) -> Dict[str, Any]:
        try:
            if not self._ensure_authenticated():
                return {'error': 'Authentication failed'}
            if not self._dhan_client:
                return {'error': 'Dhan client not initialized'}
            securities = {'MCX': [int(symbol)]}
            quote = self._dhan_client.quote_data(securities)
            return {'symbol': symbol, 'ltp': quote.get('ltp', 0), 'bid': quote.get('bid', 0), 'ask': quote.get('ask', 0), 'message': 'Price fetched successfully'}
        except Exception as e:
            return {'error': str(e)}

    def get_quotes(self, symbols: List[str]) -> Dict[str, Dict[str, Any]]:
        try:
            if not self._ensure_authenticated():
                return {}
            if not self._dhan_client:
                return {}
            quotes = {}
            for symbol in symbols:
                try:
                    exchange, sym = symbol.split(':', 1)
                    securities = {exchange: [int(sym)]}
                    quote = self._dhan_client.quote_data(securities=securities)
                    quotes[symbol] = {'ltp': quote.get('ltp', 0), 'bid': quote.get('bid', 0), 'ask': quote.get('ask', 0), 'volume': quote.get('volume', 0)}
                except Exception:
                    quotes[symbol] = {'error': 'Failed to fetch'}
            return quotes
        except Exception as e:
            return {}

    def subscribe_to_price(self, symbols:  Union[str, List[str]], callback: Callable) -> Union[bool, str]:
        try:
            if not self._ensure_authenticated():
                return "Authentication failed"
            symbols_str = symbols if isinstance(symbols, str) else ','.join(symbols)
            self._subscriptions[symbols_str] = callback
            return True
        except Exception as e:
            print(f"Dhan subscription error: {e}")
            return f"Subscription error: {e}"

    def unsubscribe_from_price(self, symbol: str) -> Union[bool, str]:
        try:
            if not self._ensure_authenticated():
                return "Authentication failed"
            if symbol in self._subscriptions:
                del self._subscriptions[symbol]
            return True
        except Exception as e:
            print(f"Dhan unsubscription error: {e}")
            return f"Unsubscription error: {e}"

    def subscribe_to_depth(self, symbol: str, callback: Callable) -> Union[bool, str]:
        return "Depth subscription not supported by Dhan API"

    def unsubscribe_from_depth(self, symbol: str) -> Union[bool, str]:
        return "Depth unsubscription not supported by Dhan API"


"""
Inlined retry_manager.py and fyers_ws_manager.py
"""

# --- Begin inlined retry_manager.py ---
class RetryConfigLoader:
    """Owns XML parsing and default values for RetryManager configuration.

    Extracted from module-level helper functions to satisfy SRP — parsing
    config XML is a configuration-loading concern, not a retry concern.
    """

    _DEFAULTS: Dict[str, Any] = {
        'cutoff_time': DTH.time(15, 40),
        'market_open_time': DTH.time(9, 15),
        'market_close_time': DTH.time(15, 30),
        'initial_retry_count': 3,
        'initial_retry_delays': [1, 2, 4],
        'persistent_retry_interval': 1,
        'enable_retry_logging': True,
        'logs_dir': 'logs',
    }

    @staticmethod
    def _parse_time(time_str: str, default: DTH.time = None) -> DTH.time:
        try:
            if time_str:
                parts = time_str.strip().split(':')
                if len(parts) == 2:
                    return DTH.time(int(parts[0]), int(parts[1]))
        except (ValueError, IndexError):
            pass
        return default

    @staticmethod
    def _parse_int(value_str: str, default: int = None) -> int:
        try:
            if value_str:
                return int(value_str.strip())
        except (ValueError, TypeError):
            pass
        return default

    @staticmethod
    def _parse_list_int(value_str: str, default: List[int] = None) -> List[int]:
        try:
            if value_str:
                return [int(x.strip()) for x in value_str.strip().split(',')]
        except (ValueError, TypeError):
            pass
        return default

    @classmethod
    def load(cls) -> Dict[str, Any]:
        """Return a config dict, reading from the first config.xml found."""
        config = dict(cls._DEFAULTS)
        config_paths = [
            Path('config.xml'),
            Path(__file__).parent.parent.parent / 'config.xml',
            Path.home() / 'trading_api' / 'config.xml',
        ]
        for config_path in config_paths:
            if config_path.exists():
                try:
                    tree = ET.parse(config_path)
                    root = tree.getroot()
                    retry_elem = root.find('retry')
                    if retry_elem is not None:
                        cutoff_str = retry_elem.findtext('cutoff_time')
                        if cutoff_str:
                            config['cutoff_time'] = cls._parse_time(cutoff_str, config['cutoff_time'])
                        open_str = retry_elem.findtext('market_open_time')
                        if open_str:
                            config['market_open_time'] = cls._parse_time(open_str, config['market_open_time'])
                        close_str = retry_elem.findtext('market_close_time')
                        if close_str:
                            config['market_close_time'] = cls._parse_time(close_str, config['market_close_time'])
                        count_str = retry_elem.findtext('initial_retry_count')
                        if count_str:
                            parsed = cls._parse_int(count_str)
                            if parsed:
                                config['initial_retry_count'] = parsed
                        delays_str = retry_elem.findtext('initial_retry_delays')
                        if delays_str:
                            parsed = cls._parse_list_int(delays_str)
                            if parsed:
                                config['initial_retry_delays'] = parsed
                        interval_str = retry_elem.findtext('persistent_retry_interval')
                        if interval_str:
                            parsed = cls._parse_int(interval_str)
                            if parsed:
                                config['persistent_retry_interval'] = parsed
                        logging_str = retry_elem.findtext('enable_retry_logging')
                        if logging_str:
                            config['enable_retry_logging'] = logging_str.lower() in ['true', '1', 'yes']
                        logs_str = retry_elem.findtext('logs_dir')
                        if logs_str:
                            config['logs_dir'] = logs_str.strip()
                    return config
                except Exception as e:
                    print(f"Warning: Failed to parse retry config from {config_path}: {e}")
                    continue
        return config


class TradingSchedule:
    """Owns trading cutoff and market-hours knowledge.

    Extracted from RetryManager to satisfy SRP — knowing *when* to retry is a
    scheduling concern, not a retry-mechanics concern.
    """

    def __init__(
        self,
        cutoff_time: DTH.time,
        market_open_time: DTH.time,
        market_close_time: DTH.time,
    ) -> None:
        self.cutoff_time = cutoff_time
        self.market_open_time = market_open_time
        self.market_close_time = market_close_time

    def is_past_cutoff(self) -> bool:
        return DTH.now_local().time() >= self.cutoff_time

    def get_time_until_cutoff(self) -> float:
        now = DTH.now_local()
        cutoff_dt = now.replace(
            hour=self.cutoff_time.hour,
            minute=self.cutoff_time.minute,
            second=0,
            microsecond=0,
        )
        if now > cutoff_dt:
            cutoff_dt = cutoff_dt.replace(day=cutoff_dt.day + 1)
        return (cutoff_dt - now).total_seconds()

    def is_market_hours(self) -> bool:
        now = DTH.now_local().time()
        return self.market_open_time <= now <= self.market_close_time


class RetryOperation:
    def __init__(self, operation_name: str, operation_description: str = "", logger: logging.Logger = None):
        self.operation_name = operation_name
        self.operation_description = operation_description
        self.logger = logger
        self.start_time = DTH.now_local()
        self.initial_attempts = 0
        self.persistent_attempts = 0
        self.total_attempts = 0
        self.success = False
        self.error_messages: List[str] = []
        self.final_error: Optional[str] = None
    def log_initial_attempt(self, attempt_num: int, total: int):
        self.initial_attempts = attempt_num
        if self.logger:
            self.logger.debug(f"[{self.operation_name}] Initial attempt {attempt_num}/{total} - {self.operation_description}")
    def log_initial_failure(self, attempt_num: int, error: str, retry_delay: int):
        self.error_messages.append(f"Initial attempt {attempt_num}: {error}")
        if self.logger:
            self.logger.warning(f"[{self.operation_name}] Initial attempt {attempt_num} failed: {error} (retrying in {retry_delay}s)")
    def log_initial_success(self, attempt_num: int):
        elapsed = (DTH.now_local() - self.start_time).total_seconds()
        self.success = True
        self.total_attempts = attempt_num
        if self.logger:
            self.logger.info(f"[{self.operation_name}] SUCCESS on initial attempt {attempt_num} (elapsed: {elapsed:.2f}s)")
    def log_persistent_start(self, time_until_cutoff: float):
        if self.logger:
            self.logger.warning(f"[{self.operation_name}] Initial retries exhausted. Entering persistent retry mode (until 3:40 PM). Time remaining: {time_until_cutoff:.0f}s")
    def log_persistent_attempt(self, attempt_num: int, time_until_cutoff: float):
        self.persistent_attempts = attempt_num
        current_time = DTH.format_time_only()
        if self.logger:
            self.logger.debug(f"[{self.operation_name}] Persistent attempt {attempt_num} at {current_time} (time to cutoff: {time_until_cutoff:.0f}s)")
    def log_persistent_failure(self, attempt_num: int, error: str):
        self.error_messages.append(f"Persistent attempt {attempt_num}: {error}")
        if self.logger:
            self.logger.debug(f"[{self.operation_name}] Persistent attempt {attempt_num} failed: {error}")
    def log_persistent_success(self, attempt_num: int):
        elapsed = (DTH.now_local() - self.start_time).total_seconds()
        self.success = True
        self.total_attempts = self.initial_attempts + attempt_num
        if self.logger:
            self.logger.info(f"[{self.operation_name}] SUCCESS on persistent attempt {attempt_num} (total attempts: {self.total_attempts}, elapsed: {elapsed:.2f}s)")
    def log_failure_cutoff_reached(self):
        elapsed = (DTH.now_local() - self.start_time).total_seconds()
        current_time = DTH.format_time_only()
        self.final_error = "Cutoff time (3:40 PM) reached"
        if self.logger:
            self.logger.error(f"[{self.operation_name}] FAILED - Cutoff time reached at {current_time}. Total attempts: {self.total_attempts} (initial: {self.initial_attempts}, persistent: {self.persistent_attempts}), elapsed: {elapsed:.2f}s")
    def get_summary(self) -> Dict[str, Any]:
        elapsed = (DTH.now_local() - self.start_time).total_seconds()
        return {
            "operation_name": self.operation_name,
            "description": self.operation_description,
            "success": self.success,
            "total_attempts": self.total_attempts,
            "initial_attempts": self.initial_attempts,
            "persistent_attempts": self.persistent_attempts,
            "elapsed_seconds": elapsed,
            "error_messages": self.error_messages,
            "final_error": self.final_error
        }


class RetryManager:
    _config = RetryConfigLoader.load()
    CUTOFF_TIME = _config['cutoff_time']
    INITIAL_RETRY_COUNT = _config['initial_retry_count']
    INITIAL_RETRY_DELAYS = _config['initial_retry_delays']
    PERSISTENT_RETRY_INTERVAL = _config['persistent_retry_interval']
    MARKET_OPEN_TIME = _config['market_open_time']
    MARKET_CLOSE_TIME = _config['market_close_time']
    ENABLE_RETRY_LOGGING = _config['enable_retry_logging']
    LOGS_DIR = _config['logs_dir']
    _logger: Optional[logging.Logger] = None
    _instance: Optional['RetryManager'] = None
    def __init__(self, cutoff_time: DTH.time = None, initial_retry_count: int = None, persistent_retry_interval: int = None, logs_dir: str = None):
        if cutoff_time:
            self.CUTOFF_TIME = cutoff_time
        if initial_retry_count:
            self.INITIAL_RETRY_COUNT = initial_retry_count
        if persistent_retry_interval:
            self.PERSISTENT_RETRY_INTERVAL = persistent_retry_interval
        logs_dir_name = logs_dir or self.LOGS_DIR
        if not os.path.isabs(logs_dir_name):
            logs_dir_name = os.path.join(os.getcwd(), logs_dir_name)
        self.logs_dir = Path(logs_dir_name)
        try:
            self.logs_dir.mkdir(parents=True, exist_ok=True)
        except Exception as e:
            print(f"Warning: Could not create logs directory at {self.logs_dir}: {e}")
        self._schedule = TradingSchedule(self.CUTOFF_TIME, self.MARKET_OPEN_TIME, self.MARKET_CLOSE_TIME)
        self._log_path = self.logs_dir / "retry_manager.log"
        if RetryManager._logger is None:
            RetryManager._logger = LoggerManager.setup_logging("retry_manager")
    @property
    def logger(self) -> logging.Logger:
        if RetryManager._logger is None:
            RetryManager._logger = LoggerManager.setup_logging("retry_manager")
        return RetryManager._logger
    def should_continue_retry(self) -> bool:
        result = not self._schedule.is_past_cutoff()
        if not result:
            self.logger.warning(
                f"[CUTOFF_CHECK] Cutoff time (3:40 PM / 15:40) reached. "
                f"Current time: {DTH.format_time_only()}. Stopping retries."
            )
        return result
    def get_time_until_cutoff(self) -> float:
        return self._schedule.get_time_until_cutoff()
    def is_market_hours(self) -> bool:
        return self._schedule.is_market_hours()
    def retry(self, operation_name: str, operation_func: Callable[[], Optional[Any]], operation_description: str = "", initial_retry_count: int = None, persistent_retry_interval: int = None) -> Optional[Any]:
        initial_count = initial_retry_count or self.INITIAL_RETRY_COUNT
        persistent_interval = persistent_retry_interval or self.PERSISTENT_RETRY_INTERVAL
        operation = RetryOperation(operation_name, operation_description, self.logger)
        self.logger.info(f"[{operation_name}] Starting retry operation: {operation_description}")
        for attempt in range(initial_count):
            operation.log_initial_attempt(attempt + 1, initial_count)
            try:
                result = operation_func()
                if result is not None:
                    operation.log_initial_success(attempt + 1)
                    return result
            except Exception as e:
                error_msg = str(e)
                operation.log_initial_failure(attempt + 1, error_msg, self.INITIAL_RETRY_DELAYS[attempt] if attempt < len(self.INITIAL_RETRY_DELAYS) else 0)
            if attempt < initial_count - 1:
                retry_delay = self.INITIAL_RETRY_DELAYS[attempt] if attempt < len(self.INITIAL_RETRY_DELAYS) else 1
                time.sleep(retry_delay)
        time_until_cutoff = self.get_time_until_cutoff()
        operation.log_persistent_start(time_until_cutoff)
        persistent_attempt = 0
        while self.should_continue_retry():
            persistent_attempt += 1
            time_until_cutoff = self.get_time_until_cutoff()
            operation.log_persistent_attempt(persistent_attempt, time_until_cutoff)
            try:
                result = operation_func()
                if result is not None:
                    operation.log_persistent_success(persistent_attempt)
                    return result
            except Exception as e:
                error_msg = str(e)
                operation.log_persistent_failure(persistent_attempt, error_msg)
            if self.should_continue_retry():
                time.sleep(persistent_interval)
            else:
                break
        operation.log_failure_cutoff_reached()
        summary = operation.get_summary()
        self.logger.debug(f"[{operation_name}] Operation summary: {summary}")
        return None
    def get_retry_statistics(self, operation_name: str = None) -> Dict[str, Any]:
        if not self._log_path.exists():
            return {"status": "No retry log found", "path": str(self._log_path)}
        try:
            with open(self._log_path, 'r', encoding='utf-8') as f:
                content = f.read()
            success_count = content.count("SUCCESS")
            failure_count = content.count("FAILED")
            return {
                "status": "success",
                "log_path": str(self._log_path),
                "successful_operations": success_count,
                "failed_operations": failure_count,
                "total_operations": success_count + failure_count,
            }
        except Exception as e:
            return {"status": "error", "error": str(e)}
    @classmethod
    def get_instance(cls) -> 'RetryManager':
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance
    @classmethod
    def reset_instance(cls):
        cls._instance = None


# --- End inlined retry_manager.py ---


# --- Begin inlined fyers_ws_manager.py ---
logger = LoggerManager.setup_logging("fyers_ws_manager")


class FyersWSConfig:
    """Holds all WebSocket-related configuration values for FyersWSManager.

    Extracted from FyersWSManager._load_config to satisfy SRP — reading and
    interpreting Config XML is not a WebSocket management responsibility.
    """

    # Defaults used when a setting is absent from config.xml
    _DEFAULTS = {
        'market_open_time': '09:15',
        'market_close_time': '15:30',
        'cutoff_time': '15:40',
        'web_socket_idle_timeout': '30',
        'critical_period_timeout': '30',
        'message_timeout': '120',
        'check_interval': '5',
        'base_retry_delay': '2',
        'max_retry_delay': '60',
        'persistent_retry_interval': '1',
        'initial_retry_delays': '1,2,4',
        'test_mode': 'false',
        'offline_market_idle_time': '30',
    }

    @classmethod
    def from_config(cls, config: 'Config') -> 'FyersWSConfig':
        obj = cls()
        d = cls._DEFAULTS

        def s(key: str) -> str:
            return config.get_setting(key, d[key])

        obj.market_open_time = RetryConfigLoader._parse_time(s('market_open_time'), DTH.time(9, 15))
        obj.market_close_time = RetryConfigLoader._parse_time(s('market_close_time'), DTH.time(15, 30))
        obj.cutoff_time = RetryConfigLoader._parse_time(s('cutoff_time'), DTH.time(15, 40))
        obj.web_socket_idle_timeout = int(s('web_socket_idle_timeout'))
        obj.critical_period_timeout = int(s('critical_period_timeout'))
        obj.message_timeout = int(s('message_timeout'))
        obj.check_interval = int(s('check_interval'))
        obj.base_retry_delay = int(s('base_retry_delay'))
        obj.max_retry_delay = int(s('max_retry_delay'))
        obj.persistent_retry_interval = int(s('persistent_retry_interval'))
        obj.initial_retry_delays = [int(x.strip()) for x in s('initial_retry_delays').split(',')]
        obj.test_mode = s('test_mode').lower() == 'true' or os.environ.get('FORCE_MARKET_OPEN') == '1'
        obj.offline_market_idle_time = int(s('offline_market_idle_time'))
        return obj

# IST timezone now available from DateTimeHelper
IST = DTH.IST


class FyersSimulatedFeed:
    """Generates synthetic price and depth ticks for test mode.

    Extracted from FyersWSManager to satisfy SRP — test-mode simulation is a
    distinct concern from production WebSocket lifecycle management.

    Both subscription dicts are passed by reference so the feed automatically
    picks up newly subscribed / unsubscribed symbols without any extra calls.
    """

    def __init__(
        self,
        price_subscriptions: Dict[str, Callable],
        depth_subscriptions: Dict[str, Callable],
        on_price_tick: Callable[[], None],
        on_depth_tick: Callable[[], None],
    ) -> None:
        self._price_subs = price_subscriptions
        self._depth_subs = depth_subscriptions
        self._on_price_tick = on_price_tick
        self._on_depth_tick = on_depth_tick
        self._price_running = False
        self._depth_running = False
        self._price_thread: Optional[threading.Thread] = None
        self._depth_thread: Optional[threading.Thread] = None

    def start_price(self) -> None:
        if self._price_running:
            return
        self._price_running = True
        def _feed():
            while self._price_running:
                try:
                    symbols = list(self._price_subs.keys())
                    for sym in symbols:
                        msg = {
                            'symbol': sym,
                            'ltp': round(1000.0 + (random.random() - 0.5) * 10, 2),
                            'vol_traded_today': int(1000 * random.random()),
                            'last_traded_time': int(time.time()),
                            'exch_feed_time': int(time.time()),
                            'bid_size': int(10 * random.random()),
                            'ask_size': int(10 * random.random()),
                            'bid_price': round(1000.0 + random.random() * 5, 2),
                            'ask_price': round(1000.0 + random.random() * 5, 2),
                            'last_traded_qty': int(100 * random.random()),
                            'tot_buy_qty': int(1000 * random.random()),
                            'tot_sell_qty': int(1000 * random.random()),
                            'avg_trade_price': round(1000.0 + random.random(), 2),
                            'low_price': 990.0,
                            'high_price': 1010.0,
                            'type': 'tick',
                            'ch': round((random.random() - 0.5) * 2, 2),
                            'chp': round((random.random() - 0.5) * 2, 2),
                        }
                        try:
                            cb = self._price_subs.get(sym)
                            if cb:
                                cb(sym, msg)
                                self._on_price_tick()
                        except Exception as e:
                            logger.error(f"Simulated price callback error for {sym}: {e}")
                    time.sleep(1)
                except Exception:
                    time.sleep(1)
        self._price_thread = threading.Thread(target=_feed, daemon=True)
        self._price_thread.start()
        logger.info("Simulated price feed started")

    def stop_price(self) -> None:
        self._price_running = False
        if self._price_thread:
            try:
                self._price_thread.join(timeout=1)
            except Exception:
                pass
            self._price_thread = None

    def start_depth(self) -> None:
        if self._depth_running:
            return
        self._depth_running = True
        def _feed():
            while self._depth_running:
                try:
                    symbols = list(self._depth_subs.keys())
                    for sym in symbols:
                        msg = type('M', (), {})()
                        setattr(msg, 'sendtime', int(time.time()))
                        setattr(msg, 'tbq', int(1000 * random.random()))
                        setattr(msg, 'tsq', int(1000 * random.random()))
                        setattr(msg, 'bidprice', [round(1000 + random.random() * 5, 2)])
                        setattr(msg, 'askprice', [round(1000 + random.random() * 5, 2)])
                        setattr(msg, 'bidqty', [int(random.random() * 10)])
                        setattr(msg, 'askqty', [int(random.random() * 10)])
                        setattr(msg, 'snapshot', True)
                        setattr(msg, 'seqNo', int(random.random() * 1000))
                        try:
                            cb = self._depth_subs.get(sym)
                            if cb:
                                cb(sym, msg)
                                self._on_depth_tick()
                        except Exception as e:
                            logger.error(f"Simulated depth callback error for {sym}: {e}")
                    time.sleep(1)
                except Exception:
                    time.sleep(1)
        self._depth_thread = threading.Thread(target=_feed, daemon=True)
        self._depth_thread.start()
        logger.info("Simulated depth feed started")

    def stop_depth(self) -> None:
        self._depth_running = False
        if self._depth_thread:
            try:
                self._depth_thread.join(timeout=1)
            except Exception:
                pass
            self._depth_thread = None


class FyersWSManager:
    def __init__(self, access_token: str, log_path: str = "logs/", refresh_callback: Optional[Callable[[], Optional[str]]] = None):
        self.access_token = access_token
        self.log_path = log_path
        self.refresh_callback = refresh_callback
        self._load_config()
        self.invalid_symbols: Set[str] = set()
        self.depth_ws = None
        self.depth_subscriptions: Dict[str, Callable] = {}
        self.depth_symbols: Set[str] = set()
        self.depth_ws_thread = None
        self.depth_last_message_time = time.time()
        self.depth_retry_delay = self.base_retry_delay
        self.depth_lock = threading.Lock()
        self.depth_reconnecting = False
        self.depth_channel = '1'
        self.depth_mode = None
        self.price_subscriptions: Dict[str, Callable] = {}
        self.price_ws_thread = None
        self.price_last_message_time = time.time()
        self.price_retry_delay = self.base_retry_delay
        self.price_lock = threading.Lock()
        self.price_reconnecting = False
        self.watchdog_thread = None
        self.watchdog_running = False
        self.price_ws = self._create_price_ws()
        self._sim_feed = FyersSimulatedFeed(
            price_subscriptions=self.price_subscriptions,
            depth_subscriptions=self.depth_subscriptions,
            on_price_tick=lambda: setattr(self, 'price_last_message_time', time.time()),
            on_depth_tick=lambda: setattr(self, 'depth_last_message_time', time.time()),
        )
    def _create_price_ws(self):
        """Instantiate the FyersDataSocket with bound callbacks."""
        try:
            if FyersDataSocket is None:
                raise ImportError("fyers_apiv3 not installed")
            return FyersDataSocket(
                access_token=self.access_token,
                write_to_file=False,
                log_path=self.log_path,
                litemode=False,
                reconnect=True,
                on_connect=self._on_price_connect,
                on_close=self._on_price_close,
                on_error=self._on_price_error,
                on_message=self._on_price_message,
            )
        except Exception as e:
            logger.error(f"[PRICE_WS_INIT_ERROR] Failed to create FyersDataSocket: {e}")
            return None

    def _load_config(self):
        config = Config()
        config.load_from_xml()
        ws_cfg = FyersWSConfig.from_config(config)
        self.market_open_time = ws_cfg.market_open_time
        self.market_close_time = ws_cfg.market_close_time
        self.cutoff_time = ws_cfg.cutoff_time
        self.web_socket_idle_timeout = ws_cfg.web_socket_idle_timeout
        self.critical_period_timeout = ws_cfg.critical_period_timeout
        self.message_timeout = ws_cfg.message_timeout
        self.check_interval = ws_cfg.check_interval
        self.base_retry_delay = ws_cfg.base_retry_delay
        self.max_retry_delay = ws_cfg.max_retry_delay
        self.persistent_retry_interval = ws_cfg.persistent_retry_interval
        self.initial_retry_delays = ws_cfg.initial_retry_delays
        self.test_mode = ws_cfg.test_mode
        self.offline_market_idle_time = ws_cfg.offline_market_idle_time
        self._schedule = TradingSchedule(self.cutoff_time, self.market_open_time, self.market_close_time)
        logger.info("Configuration loaded successfully, test_mode=%s", self.test_mode)
    def refresh_access_token(self) -> bool:
        if self.refresh_callback:
            new_token = self.refresh_callback()
            if new_token:
                logger.info("Access token refreshed successfully")
                self.access_token = new_token
                return True
            else:
                logger.warning("Failed to refresh access token")
                return False
        return False
    def get_market_status(self) -> Dict[str, Any]:
        try:
            return _nse_market_status.get_market_status()
        except Exception as e:
            return {'error': str(e), 'equity': {'is_open': False, 'message': 'Unable to fetch market status'}, 'derivatives': {'is_open': False, 'message': 'Unable to fetch market status'}}
    def is_market_open_time(self) -> bool:
        try:
            if self.test_mode:
                logger.info("Test mode active — Bypassing market hours check")
                return True
            market_status = self.get_market_status()
            logger.info(f"Market status: {market_status}")
            if 'error' not in market_status:
                equity = market_status['equity']
                if equity.get('is_open', False):
                    logger.info("Market is open according to NSE status")
                    return True
                logger.info("Market is closed according to NSE status")
                return False
            return self._schedule.is_market_hours()
        except Exception as e:
            logger.warning(f"Error checking market hours: {e}")
            return True
    def is_critical_market_period(self) -> bool:
        try:
            today = DTH.now_ist()
            if _nse_market_status.is_holiday(today, "CM"):
                logger.debug("Today is a holiday — Critical period check skipped")
                return False
            now = today.time()
            is_critical = DTH.time(9, 13) <= now <= DTH.time(9, 17)
            if is_critical:
                logger.debug(f"Current time {today.strftime('%H:%M:%S')} is in critical period (9:13-9:17)")
            return is_critical
        except Exception as e:
            logger.warning(f"Error checking critical period: {e}")
            return False
    def get_effective_timeout(self) -> int:
        if self.is_critical_market_period():
            logger.debug(f"Critical market period active — Using {self.critical_period_timeout}s timeout")
            return self.critical_period_timeout
        return self.web_socket_idle_timeout
    def should_continue_retrying(self) -> bool:
        if self.test_mode:
            logger.info("Test mode active — Bypassing should_continue_retrying")
            return True
        return not self._schedule.is_past_cutoff() and self.is_market_open_time()
    def get_price_valid_symbols(self) -> List[str]:
        return [sym for sym in self.price_subscriptions.keys() if sym not in self.invalid_symbols]
    def get_depth_valid_symbols(self) -> List[str]:
        return [sym for sym in self.depth_symbols if sym not in self.invalid_symbols]
    def subscribe_to_depth(self, symbol: str, callback: Callable) -> Union[bool, str]:
        try:
            self.depth_symbols.add(symbol)
            self.depth_subscriptions[symbol] = callback
            if not self.depth_ws:
                self._start_depth_ws()
            else:
                valid_symbols = self.get_depth_valid_symbols()
                try:
                    self.depth_ws.subscribe(symbol_tickers=valid_symbols, channelNo=self.depth_channel, mode=self.depth_mode)
                    self.depth_ws.switchChannel(resume_channels={self.depth_channel}, pause_channels=set())
                except Exception as e:
                    logger.error(f"Error while resubscribing depth: {e}")
            self._start_watchdog()
            return True
        except Exception as e:
            logger.error(f"Error subscribing to depth: {e}")
            return f"Error subscribing to depth: {e}"
    def unsubscribe_from_depth(self, symbol: str) -> Union[bool, str]:
        try:
            self.depth_symbols.discard(symbol)
            self.depth_subscriptions.pop(symbol, None)
            if self.depth_ws and self.depth_symbols:
                valid_symbols = self.get_depth_valid_symbols()
                try:
                    self.depth_ws.subscribe(symbol_tickers=valid_symbols, channelNo=self.depth_channel, mode=self.depth_mode)
                    self.depth_ws.switchChannel(resume_channels={self.depth_channel}, pause_channels=set())
                except Exception as e:
                    logger.error(f"Error while resubscribing depth after unsubscribe: {e}")
            elif self.depth_ws and not self.depth_symbols:
                self._stop_depth_ws()
            return True
        except Exception as e:
            logger.error(f"Error unsubscribing from depth: {e}")
            return f"Error unsubscribing from depth: {e}"
    def _start_depth_ws(self) -> None:
        try:
            if not self.depth_ws:
                raise RuntimeError("Websocket lib not available in single-file inline")
            self.depth_ws.connect()
            self.depth_ws_thread = threading.Thread(target=self.depth_ws.keep_running)
            self.depth_ws_thread.daemon = True
            self.depth_ws_thread.start()
            logger.info("[DEPTH_START] Depth WebSocket started successfully")
        except Exception as e:
            logger.error(f"[DEPTH_START_ERROR] Error starting depth WebSocket: {e}")
            try:
                if self.depth_ws:
                    self.depth_ws = None
                if self.depth_ws_thread:
                    self.depth_ws_thread = None
            except:
                pass
            raise
    def _stop_depth_ws(self) -> None:
        try:
            if self.depth_ws:
                try:
                    if hasattr(self.depth_ws, 'close'):
                        self.depth_ws.close()
                except Exception as e:
                    logger.warning(f"[DEPTH_CLOSE_ERROR] Error closing depth WebSocket: {e}")
                finally:
                    self.depth_ws = None
            if self.depth_ws_thread:
                try:
                    self.depth_ws_thread.join(timeout=1)
                except Exception as e:
                    logger.warning(f"[DEPTH_THREAD_ERROR] Error joining depth thread: {e}")
                finally:
                    self.depth_ws_thread = None
            logger.info("[DEPTH_STOP] Depth WebSocket stopped")
        except Exception as e:
            logger.error(f"[DEPTH_STOP_ERROR] Error stopping depth WebSocket: {e}")
    def _restart_depth_ws(self) -> None:
        with self.depth_lock:
            if not self.is_market_open_time():
                logger.info("Market closed - Skipping depth WebSocket reconnect")
                return
            if not self.get_depth_valid_symbols():
                logger.info("No valid depth subscriptions → Skipping reconnect")
                return
            if self.depth_reconnecting:
                logger.info("Depth WebSocket reconnection already in progress")
                return
            self.depth_reconnecting = True
        try:
            def _attempt_reconnect() -> Optional[bool]:
                try:
                    if not self.refresh_access_token():
                        logger.warning("Token refresh failed, proceeding with current token")
                    logger.info(f"[DEPTH_RECONNECT] Attempting reconnect (delay: {self.depth_retry_delay}s)...")
                    self._stop_depth_ws()
                    time.sleep(self.depth_retry_delay)
                    try:
                        self._start_depth_ws()
                        logger.info("[DEPTH_RECONNECT] Depth WebSocket reconnected successfully")
                        self.depth_retry_delay = self.base_retry_delay
                        return True
                    except Exception as e:
                        logger.warning(f"[DEPTH_RECONNECT] Failed to start: {e}")
                        self.depth_retry_delay = min(self.depth_retry_delay * 2, self.max_retry_delay)
                        return None
                except Exception as e:
                    logger.error(f"[DEPTH_RECONNECT] Reconnect attempt error: {e}")
                    return None
            for attempt in range(3):
                result = _attempt_reconnect()
                if result:
                    return
                if attempt < 2:
                    wait_time = self.initial_retry_delays[attempt] if attempt < len(self.initial_retry_delays) else self.initial_retry_delays[-1]
                    logger.info(f"[DEPTH_RECONNECT] Waiting {wait_time}s before next attempt...")
                    time.sleep(wait_time)
            logger.warning("[DEPTH_RECONNECT] Initial attempts exhausted. Entering persistent retry mode until 3:40 PM...")
            persistent_attempt = 0
            while self.should_continue_retrying():
                persistent_attempt += 1
                current_time = DTH.format_time_only()
                logger.info(f"[DEPTH_RECONNECT_PERSISTENT] Attempt {persistent_attempt} at {current_time}")
                result = _attempt_reconnect()
                if result:
                    logger.info(f"[DEPTH_RECONNECT_PERSISTENT] SUCCESS on attempt {persistent_attempt}")
                    return
                if self.should_continue_retrying():
                    logger.warning(f"[DEPTH_RECONNECT_PERSISTENT] Attempt {persistent_attempt} failed, retrying in 1s...")
                    time.sleep(1)
                else:
                    break
            current_time = DTH.format_time_only()
            logger.error(f"[DEPTH_RECONNECT_PERSISTENT] FAILED at {current_time}. Cutoff (3:40 PM) reached. Total attempts: {3 + persistent_attempt}")
        finally:
            with self.depth_lock:
                self.depth_reconnecting = False
    def _on_depth_open(self) -> None:
        try:
            logger.info("Depth WebSocket opened")
            self.depth_last_message_time = time.time()
            if self.depth_symbols:
                try:
                    valid_symbols = self.get_depth_valid_symbols()
                    self.depth_ws.subscribe(symbol_tickers=valid_symbols, channelNo=self.depth_channel, mode=self.depth_mode)
                    self.depth_ws.switchChannel(resume_channels={self.depth_channel}, pause_channels=set())
                    logger.info(f"Re-subscribed depth symbols: {valid_symbols}")
                except Exception as e:
                    logger.error(f"[DEPTH_RESUBSCRIBE_ERROR] Error re-subscribing depth symbols: {e}")
                    self._restart_depth_ws()
        except Exception as e:
            logger.error(f"[DEPTH_OPEN_ERROR] Runtime error in depth open callback: {e}")
            self._restart_depth_ws()
    def _on_depth_close(self, message: str) -> None:
        logger.info(f"Depth WebSocket closed: {message}")
        self._restart_depth_ws()
    def _on_depth_error(self, message: str) -> None:
        try:
            logger.error(f"[DEPTH_WS_ERROR] Depth WebSocket error: {message}")
            try:
                error_dict = json.loads(message)
                if isinstance(error_dict, dict) and 'invalid_symbols' in error_dict:
                    invalid_symbols = error_dict['invalid_symbols']
                    new_invalids = set(invalid_symbols) - self.invalid_symbols
                    if new_invalids:
                        self.invalid_symbols.update(new_invalids)
                        logger.warning(f"[price_invalid_symbols] Added invalid symbols: {new_invalids}")
            except Exception:
                pass
            if "getaddrinfo failed" in str(message):
                logger.warning("[DEPTH_DNS_ERROR] DNS resolution failed")
            elif "Connection" in str(message) or "refused" in str(message):
                logger.warning("[DEPTH_CONNECTION_ERROR] Connection issue detected")
            elif "timeout" in str(message).lower():
                logger.warning("[DEPTH_TIMEOUT_ERROR] Timeout detected")
            self._restart_depth_ws()
        except Exception as e:
            logger.error(f"[DEPTH_ERROR_HANDLER_ERROR] Error in error handler: {e}")
            self._restart_depth_ws()
    def _on_depth_update(self, ticker: str, message: Dict[str, Any]) -> None:
        try:
            self.depth_last_message_time = time.time()
            self.depth_retry_delay = self.base_retry_delay
            if not isinstance(ticker, str) or not ticker:
                logger.warning(f"[DEPTH_INVALID_TICKER] Invalid ticker type or value: {ticker}")
                return
            if ticker in self.depth_subscriptions:
                try:
                    if ticker in self.invalid_symbols:
                        logger.error(f"[INVALID_SYMBOL] Received update for previously invalid symbol: {ticker}")
                        pass
                    callback = self.depth_subscriptions[ticker]
                    callback(ticker, message)
                except Exception as e:
                    logger.error(f"[DEPTH_CALLBACK_ERROR] Error in depth callback for {ticker}: {e}")
            else:
                logger.debug(f"[DEPTH_UPDATE] Received update for unsubscribed ticker: {ticker}")
        except Exception as e:
            logger.error(f"[DEPTH_UPDATE_ERROR] Runtime error processing depth update: {e}")
            self._restart_depth_ws()
    def _on_depth_error_message(self, message: str) -> None:
        try:
            logger.error(f"[DEPTH_ERROR_MSG] Depth error message: {message}")
            self._restart_depth_ws()
        except Exception as e:
            logger.error(f"[DEPTH_ERROR_MSG_HANDLER] Error in error message handler: {e}")
    def subscribe_to_price(self, symbols: Union[str, List[str]], callback: Callable) -> Union[bool, str]:
        try:
            if isinstance(symbols, str):
                symbols = [symbols]
            for symbol in symbols:
                self.price_subscriptions[symbol] = callback
            if not self.price_ws or not self.price_ws.is_connected():
                error = self._start_price_ws()
                if error:
                    return error
            else:
                symbols_list = self.get_price_valid_symbols()
                try:
                    self.price_ws.subscribe(symbols=symbols_list, data_type="SymbolUpdate")
                except Exception as e:
                    logger.error(f"Error while resubscribing price: {e}")
            self._start_watchdog()
            return True
        except Exception as e:
            logger.error(f"Error subscribing to price: {e}")
            return f"Error subscribing to price: {e}"
    def unsubscribe_from_price(self, symbol: str) -> Union[bool, str]:
        try:
            self.price_subscriptions.pop(symbol, None)
            if self.price_ws and self.price_subscriptions:
                symbols_list = self.get_price_valid_symbols()
                try:
                    self.price_ws.subscribe(symbols=symbols_list, data_type="SymbolUpdate")
                except Exception as e:
                    logger.error(f"Error while resubscribing price after unsubscribe: {e}")
            elif self.price_ws and not self.get_price_valid_symbols():
                self._stop_price_ws()
            return True
        except Exception as e:
            logger.error(f"Error unsubscribing from price: {e}")
            return f"Error unsubscribing from price: {e}"
    def _start_price_ws(self) -> Optional[str]:
        try:
            if not self.price_ws:
                raise RuntimeError("Websocket lib not available in single-file inline")
            self.price_ws.connect()
            self.price_ws_thread = threading.Thread(target=self.price_ws.keep_running)
            self.price_ws_thread.daemon = False
            self.price_ws_thread.start()
            logger.info("[PRICE_START] Price WebSocket started successfully")
            return None
        except Exception as e:
            logger.error(f"[PRICE_START_ERROR] Error starting price WebSocket: {e}")
            # If in test mode, start simulated price feed instead of real WS
            try:
                if self.test_mode:
                    self._sim_feed.start_price()
                    return None
            except Exception as se:
                logger.error(f"[PRICE_SIM_START_ERROR] Failed to start simulated price feed: {se}")
            try:
                if self.price_ws:
                    self.price_ws = None
                if self.price_ws_thread:
                    self.price_ws_thread = None
            except:
                pass
            return f"Error starting price WebSocket: {e}"
    def _stop_price_ws(self) -> None:
        try:
            if self.price_ws:
                try:
                    if hasattr(self.price_ws, 'close_connection'):
                        self.price_ws.close_connection()
                    elif hasattr(self.price_ws, 'close'):
                        self.price_ws.close()
                except Exception as e:
                    logger.warning(f"[PRICE_CLOSE_ERROR] Error closing price WebSocket: {e}")
                finally:
                    self.price_ws = self._create_price_ws()
            if self.price_ws_thread:
                try:
                    self.price_ws_thread.join(timeout=1)
                except Exception as e:
                    logger.warning(f"[PRICE_THREAD_ERROR] Error joining price thread: {e}")
                finally:
                    self.price_ws_thread = None
            self._sim_feed.stop_price()
            logger.info("[PRICE_STOP] Price WebSocket stopped")
        except Exception as e:
            logger.error(f"[PRICE_STOP_ERROR] Error stopping price WebSocket: {e}")

    def _restart_price_ws(self) -> None:
        with self.price_lock:
            if not self.get_price_valid_symbols():
                logger.info("No valid price subscriptions → Skipping reconnect")
                return
            if self.price_reconnecting:
                logger.info("Price WebSocket reconnection already in progress")
                return
            self.price_reconnecting = True
        try:
            def _attempt_reconnect() -> Optional[bool]:
                try:
                    if not self.refresh_access_token():
                        logger.warning("Token refresh failed, proceeding with current token")
                    logger.info(f"[PRICE_RECONNECT] Attempting reconnect (delay: {self.price_retry_delay}s)...")
                    self._stop_price_ws()
                    time.sleep(self.price_retry_delay)
                    try:
                        self._start_price_ws()
                        logger.info("[PRICE_RECONNECT] Price WebSocket reconnected successfully")
                        self.price_retry_delay = self.base_retry_delay
                        return True
                    except Exception as e:
                        logger.warning(f"[PRICE_RECONNECT] Failed to start: {e}")
                        self.price_retry_delay = min(self.price_retry_delay * 2, self.max_retry_delay)
                        return None
                except Exception as e:
                    logger.error(f"[PRICE_RECONNECT] Reconnect attempt error: {e}")
                    self.price_retry_delay = min(self.price_retry_delay * 2, self.max_retry_delay)
                    return None
            for attempt in range(3):
                result = _attempt_reconnect()
                if result:
                    return
                if attempt < 2:
                    wait_time = 2 ** attempt
                    logger.info(f"[PRICE_RECONNECT] Waiting {wait_time}s before next attempt...")
                    time.sleep(wait_time)
            logger.warning("[PRICE_RECONNECT] Initial attempts exhausted. Entering persistent retry mode until 3:40 PM...")
            persistent_attempt = 0
            while self.should_continue_retrying():
                persistent_attempt += 1
                current_time = DTH.format_time_only()
                logger.info(f"[PRICE_RECONNECT_PERSISTENT] Attempt {persistent_attempt} at {current_time}")
                result = _attempt_reconnect()
                if result:
                    logger.info(f"[PRICE_RECONNECT_PERSISTENT] SUCCESS on attempt {persistent_attempt}")
                    return
                if self.should_continue_retrying():
                    logger.warning(f"[PRICE_RECONNECT_PERSISTENT] Attempt {persistent_attempt} failed, retrying in 1s...")
                    time.sleep(1)
                else:
                    break
            current_time = DTH.format_time_only()
            logger.error(f"[PRICE_RECONNECT_PERSISTENT] FAILED at {current_time}. Cutoff (3:40 PM) reached. Total attempts: {3 + persistent_attempt}")
        finally:
            with self.price_lock:
                self.price_reconnecting = False
    def _on_price_connect(self) -> None:
        try:
            logger.info("[PRICE_CONNECTED] Price WebSocket connection established")
            self.price_last_message_time = time.time()
            if self.price_subscriptions:
                try:
                    symbols_list = self.get_price_valid_symbols()
                    self.price_ws.subscribe(symbols=symbols_list, data_type="SymbolUpdate")
                    logger.info(f"[PRICE_SUBSCRIBED] Subscribed to symbols: {symbols_list}")
                except Exception as e:
                    logger.error(f"[PRICE_RESUBSCRIBE_ERROR] Error re-subscribing price symbols: {e}")
                    self._restart_price_ws()
        except Exception as e:
            logger.error(f"[PRICE_CONNECT_ERROR] Runtime error in price connect callback: {e}")
            self._restart_price_ws()
    def _on_price_close(self, message: str) -> None:
        logger.info(f"Price WebSocket closed: {message}")
        self._restart_price_ws()
    def _on_price_error(self, message: str) -> None:
        try:
            logger.error(f"[PRICE_WS_ERROR] Price WebSocket error: {message}")
            invalid_symbols = message.get('invalid_symbols', []) if isinstance(message, dict) else []
            if invalid_symbols:
                logger.error(f"[PRICE_INVALID_SYMBOLS] Invalid symbols in error: {invalid_symbols}")
                new_invalids = set(invalid_symbols) - self.invalid_symbols
                if new_invalids:
                    self.invalid_symbols.update(new_invalids)
                    logger.warning(f"[PRICE_INVALID_SYMBOLS] Added invalid symbols: {new_invalids}")
            if "getaddrinfo failed" in str(message):
                logger.warning("[PRICE_DNS_ERROR] DNS resolution failed")
            elif "Connection" in str(message) or "refused" in str(message):
                logger.warning("[PRICE_CONNECTION_ERROR] Connection issue detected")
            elif "timeout" in str(message).lower():
                logger.warning("[PRICE_TIMEOUT_ERROR] Timeout detected")
            self._restart_price_ws()
        except Exception as e:
            logger.error(f"[PRICE_ERROR_HANDLER_ERROR] Error in error handler: {e}")
            self._restart_price_ws()
    def _on_price_message(self, message: Dict[str, Any]) -> None:
        try:
            self.price_last_message_time = time.time()
            self.price_retry_delay = self.base_retry_delay
            logger.info(f"[PRICE_RAW] Full message received: {message}")
            if not isinstance(message, dict):
                logger.warning(f"[PRICE_INVALID_MSG] Non-dict message type {type(message)}: {message}")
                return
            symbol = message.get('symbol')
            if not symbol:
                logger.info(f"[PRICE_NO_SYMBOL] Message without symbol field: {message}")
                return
            if symbol in self.price_subscriptions:
                try:
                    if symbol in self.invalid_symbols:
                        logger.error(f"[PRICE_INVALID_SYMBOL] Received update for previously invalid symbol: {symbol}")
                        pass
                    logger.info(f"[PRICE_UPDATE] Processed price update for {symbol} {message}")
                    callback = self.price_subscriptions[symbol]
                    callback(symbol, message)
                except Exception as e:
                    logger.error(f"[PRICE_CALLBACK_ERROR] Error in price callback for {symbol}: {e}")
            else:
                logger.debug(f"[PRICE_UPDATE] Received update for unsubscribed symbol: {symbol}")
        except Exception as e:
            logger.error(f"[PRICE_MESSAGE_ERROR] Runtime error processing price message: {e}")
            self._restart_price_ws()
    def _start_watchdog(self) -> None:
        if not self.watchdog_running:
            self.watchdog_running = True
            self.watchdog_thread = threading.Thread(target=self._idle_watchdog, daemon=True)
            self.watchdog_thread.start()
            logger.info("WebSocket idle watchdog started")
    def _idle_watchdog(self) -> None:
        while self.watchdog_running:
            try:
                current_time = time.time()
                effective_timeout = self.get_effective_timeout()
                is_market_open_time_status = self.is_market_open_time()
                if self.depth_ws and self.get_depth_valid_symbols():
                    idle_time = current_time - self.depth_last_message_time
                    if idle_time > self.message_timeout and is_market_open_time_status:
                        logger.error(f"[DEPTH_TIMEOUT] No message received for {idle_time:.1f}s (timeout: {self.message_timeout}s) - Restarting connection")
                        self._restart_depth_ws()
                    elif idle_time > effective_timeout and is_market_open_time_status:
                        is_critical = self.is_critical_market_period()
                        period_info = "[CRITICAL PERIOD 9:13-9:17]" if is_critical else ""
                        logger.warning(f"{period_info} [DEPTH_IDLE] WebSocket idle for {idle_time:.1f}s (timeout: {effective_timeout}s) - Restarting")
                        self._restart_depth_ws()
                if self.price_ws and self.get_price_valid_symbols():
                    idle_time = current_time - self.price_last_message_time
                    if idle_time > self.message_timeout and is_market_open_time_status:
                        logger.error(f"[PRICE_TIMEOUT] No message received for {idle_time:.1f}s (timeout: {self.message_timeout}s) - Restarting connection")
                        self._restart_price_ws()
                    elif idle_time > effective_timeout and is_market_open_time_status:
                        is_critical = self.is_critical_market_period()
                        period_info = "[CRITICAL PERIOD 9:13-9:17]" if is_critical else ""
                        logger.warning(f"{period_info} [PRICE_IDLE] WebSocket idle for {idle_time:.1f}s (timeout: {effective_timeout}s) - Restarting")
                        self._restart_price_ws()
                sleep_time = self.check_interval if is_market_open_time_status else self.offline_market_idle_time
                time.sleep(sleep_time)
            except Exception as e:
                logger.error(f"Watchdog error: {e}")
                sleep_time = self.check_interval if is_market_open_time_status else self.offline_market_idle_time
                time.sleep(sleep_time)
    def stop_watchdog(self) -> None:
        self.watchdog_running = False
        if self.watchdog_thread:
            self.watchdog_thread.join(timeout=1)
            self.watchdog_thread = None
            logger.info("WebSocket idle watchdog stopped")
    def cleanup(self) -> None:
        self.stop_watchdog()
        try:
            self._stop_depth_ws()
        except Exception:
            pass
        try:
            self._stop_price_ws()
        except Exception:
            pass
        logger.info("FyersWSManager cleanup complete")

# --- End inlined fyers_ws_manager.py ---


class FyersOAuthFlow:
    """Owns the Fyers OAuth dance: auth URL generation → browser open → callback → token exchange.

    Extracted from FyersAPI to satisfy SRP — FyersAPI should not own the OAuth protocol steps.
    """

    def __init__(self, app_id: str, app_secret: str, redirect_uri: str, base_url: str) -> None:
        self._app_id = app_id
        self._app_secret = app_secret
        self._redirect_uri = redirect_uri
        self._base_url = base_url

    def build_auth_url(self) -> str:
        try:
            if fyersModel is None:
                raise ImportError("fyers_apiv3 not installed")
            try:
                session = fyersModel.SessionModel(
                    client_id=self._app_id,
                    redirect_uri=self._redirect_uri,
                    response_type='code',
                    state='state',
                    secret_key=self._app_secret,
                    grant_type='authorization_code'
                )
                auth_url = session.generate_authcode()
                if auth_url:
                    return auth_url
            except Exception:
                pass
        except Exception:
            pass
        return (
            f"https://api.fyers.in/api/v3/authorize"
            f"?client_id={self._app_id}"
            f"&redirect_uri={self._redirect_uri}"
            f"&response_type=code"
            f"&state=state"
        )

    def open_browser(self, auth_url: str) -> None:
        opened = False
        if sys.platform.startswith('win'):
            chrome_paths = [
                "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
                "C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe",
            ]
            for path in chrome_paths:
                if os.path.exists(path):
                    try:
                        subprocess.Popen([path, '--incognito', auth_url])
                        opened = True
                        break
                    except Exception:
                        pass
        if not opened:
            try:
                _open_browser(auth_url)
            except Exception:
                pass

    def exchange_code(self, code: str) -> Optional[str]:
        """POST the auth code to the Fyers token endpoint and return the access token."""
        # Try using the fyers_apiv3 SDK first (uses api-t1.fyers.in which avoids SSL issues)
        try:
            if fyersModel is None:
                raise ImportError("fyers_apiv3 not installed")
            session = fyersModel.SessionModel(
                client_id=self._app_id,
                redirect_uri=self._redirect_uri,
                response_type='code',
                state='state',
                secret_key=self._app_secret,
                grant_type='authorization_code',
            )
            session.set_token(code)
            result = session.generate_token()
            access_token = result.get('access_token')
            if access_token:
                print("[OK] Fyers token exchanged successfully via SDK")
                return access_token
            print(f"SDK token exchange response: {result.get('message', result)}")
        except Exception as e:
            print(f"SDK token exchange error: {e}")

        # Fallback: direct POST to api-t1.fyers.in
        try:
            app_id_hash = hashlib.sha256(f"{self._app_id}:{self._app_secret}".encode()).hexdigest()
            payload = {
                "grant_type": "authorization_code",
                "appIdHash": app_id_hash,
                "code": code,
            }
            response = requests.post("https://api-t1.fyers.in/api/v3/validate-authcode", json=payload, timeout=10)
            if response.status_code == 200:
                data = response.json()
                access_token = data.get('access_token')
                if access_token:
                    print("[OK] Fyers token exchanged successfully via direct POST")
                    return access_token
                print(f"Token exchange response: {data.get('message', 'no message')}")
        except Exception as e:
            print(f"Token exchange error: {e}")
        return None

    def exchange_refresh_token(self, refresh_tok: str, pin: str) -> Optional[str]:
        """Exchange a stored refresh token + 4-digit PIN for a new access token.

        Calls POST https://api-t1.fyers.in/api/v3/validate-refresh-token.
        Returns the new access token (with app_id: prefix) on success, None on failure.
        """
        try:
            app_id_hash = hashlib.sha256(f"{self._app_id}:{self._app_secret}".encode()).hexdigest()
            payload = {
                "grant_type": "refresh_token",
                "appIdHash": app_id_hash,
                "refreshToken": refresh_tok,
                "pin": pin,
            }
            response = requests.post(
                "https://api-t1.fyers.in/api/v3/validate-refresh-token",
                json=payload,
                timeout=15,
            )
            result = response.json()
            if result.get("s") == "ok" and result.get("access_token"):
                raw_token = result["access_token"]
                # Ensure app_id prefix for WebSocket compatibility
                if not raw_token.startswith(f"{self._app_id}:"):
                    raw_token = f"{self._app_id}:{raw_token}"
                print("[OK] Fyers refresh token exchanged successfully")
                return raw_token
            print(f"[ERROR] Refresh token exchange failed: {result.get('message', result)}")
        except Exception as e:
            print(f"Refresh token exchange error: {e}")
        return None

    def run(self) -> tuple:
        """Orchestrate full OAuth flow. Returns (access_token, refresh_token) or (None, None)."""
        auth_url = self.build_auth_url()
        self.open_browser(auth_url)
        try:
            parsed = urlparse(self._redirect_uri or 'http://localhost:8000')
            host = parsed.hostname or 'localhost'
            port = parsed.port or 8000
        except Exception:
            host, port = 'localhost', 8000
        callback_server = OAuthCallbackServer(FyersOAuthCallbackHandler, host=host, port=port)
        callback_data = callback_server.listen_for_callback()
        if not callback_data:
            return None, None
        if 'access_token' in callback_data:
            return callback_data['access_token'], callback_data.get('refresh_token')
        code = callback_data.get('auth_code') or callback_data.get('code')
        if code:
            access_token = self.exchange_code(code)
            return access_token, None
        return None, None

    @staticmethod
    def cli_reauth(config: 'Config') -> None:
        """Full browser OAuth flow — backs up old token and saves a fresh one."""
        fyers_cfg = config.get_fyers_config()
        app_id = fyers_cfg.get('app_id', '')
        app_secret = fyers_cfg.get('app_secret', '')
        redirect_uri = fyers_cfg.get('callback_url', 'http://localhost:8000')
        base_url = fyers_cfg.get('base_url', 'https://api.fyers.in/api/v3')

        tm = TokenManager()
        tm.backup_token('fyers')

        flow = FyersOAuthFlow(app_id=app_id, app_secret=app_secret,
                              redirect_uri=redirect_uri, base_url=base_url)
        auth_url = flow.build_auth_url()
        print(f"\n[*] Auth URL (open manually if browser doesn't launch):\n    {auth_url}\n")
        print("[*] Starting OAuth flow — opening browser and listening for callback (up to 120s)...")
        access_token, refresh_token = flow.run()

        if not access_token:
            print("\n[ERROR] No access token received. Did you complete the browser login?")
            print("        Restore from the .bak file if needed.")
            return

        # Ensure app_id prefix for WebSocket compatibility
        if not access_token.startswith(f"{app_id}:"):
            access_token = f"{app_id}:{access_token}"
        tm.save_token('fyers', {'access_token': access_token, 'refresh_token': refresh_token or ''})
        print(f"[OK] Token saved. Prefix: {access_token[:40]}...")
        print("\n[OK] Re-authentication complete! Run app_starter.py now.")

    @staticmethod
    def cli_refresh(config: 'Config', pin: str) -> None:
        """Exchange stored refresh token + PIN for a new access token (no browser)."""
        if not pin or len(pin) != 4 or not pin.isdigit():
            print("[ERROR] PIN must be exactly 4 digits.")
            return

        fyers_cfg = config.get_fyers_config()
        app_id = fyers_cfg.get('app_id', '')
        app_secret = fyers_cfg.get('app_secret', '')
        redirect_uri = fyers_cfg.get('callback_url', 'http://localhost:8000')
        base_url = fyers_cfg.get('base_url', 'https://api.fyers.in/api/v3')

        tm = TokenManager()
        cached = tm.load_token('fyers')
        refresh_tok = (cached or {}).get('refresh_token', '')
        if not refresh_tok:
            print("[ERROR] No refresh_token in token file. Run full re-auth (--fyers-reauth) instead.")
            return

        flow = FyersOAuthFlow(app_id=app_id, app_secret=app_secret,
                              redirect_uri=redirect_uri, base_url=base_url)
        new_token = flow.exchange_refresh_token(refresh_tok, pin)
        if not new_token:
            print("[ERROR] Refresh token exchange failed. Try full re-auth (--fyers-reauth) instead.")
            return
        tm.save_token('fyers', {'access_token': new_token, 'refresh_token': refresh_tok})
        print(f"[OK] Token refreshed. Prefix: {new_token[:40]}...")
        print("\n[OK] Token refresh complete! Run app_starter.py now.")


class FyersAPI(IAuthentication, IOrderManagement, IFundManagement, IPriceWatcher):
    """Fyers trading API implementation (adapted from implementations/fyers_api.py).

    This version uses the in-file utilities and provides safe fallbacks
    when the `fyers-apiv3` package or WS manager is not available.
    """

    def __init__(self):
        self._base_url = "https://api.fyers.in/api/v3"
        self._token = None
        self._access_token = None
        self._refresh_token = None
        self._is_authenticated = False
        self._session = None
        self._fyers_model = None
        self._app_id: Optional[str] = None
        self._app_secret: Optional[str] = None
        self._redirect_uri: Optional[str] = None
        self._token_manager = TokenManager()
        self._ws_manager: Optional[FyersWSManager] = None

        # Instrument helpers
        try:
            self.InstrumentReader = InstrumentReader
            self.UrlType = UrlType
            self.instrument_reader = self.InstrumentReader("market_data")
            self.instruments_cm = self.instrument_reader.get_csv_data(self.UrlType.CM)
            self.instruments_fo = self.instrument_reader.get_csv_data(self.UrlType.FO)
            self.inst_fetcher = InstrumentExpiryFetcher(self.instruments_fo)
        except Exception:
            self.instrument_reader = None
            self.instruments_cm = None
            self.instruments_fo = None
            self.inst_fetcher = None

    def authenticate(self, credentials: Dict[str, Any]) -> List[Any]:
        try:
            self._app_id = credentials.get('app_id')
            self._app_secret = credentials.get('app_secret')
            self._redirect_uri = credentials.get('callback_url', 'http://localhost:8000')

            # Try cached token
            cached = self._token_manager.load_token('fyers')
            if cached and 'access_token' in cached:
                self._access_token = cached['access_token']
                self._is_authenticated = True
                self._fyers_model = self._create_fyers_model()
                return ["success", self._fyers_model]

            # Direct token provided
            access_token = credentials.get('access_token')
            refresh_token = credentials.get('refresh_token')
            if access_token:
                self._access_token = access_token
                self._refresh_token = refresh_token
                self._is_authenticated = True
                self._token_manager.save_token('fyers', {'access_token': access_token, 'refresh_token': refresh_token})
                self._fyers_model = self._create_fyers_model()
                return ["success", self._fyers_model]

            # OAuth flow: open browser, listen for callback, exchange code for token
            if not self._app_id or not self._app_secret:
                return ["error", "app_id and app_secret required for OAuth flow"]

            flow = FyersOAuthFlow(
                app_id=self._app_id,
                app_secret=self._app_secret,
                redirect_uri=self._redirect_uri,
                base_url=self._base_url,
            )
            self._access_token, self._refresh_token = flow.run()
            if not self._access_token:
                return ["error", "Failed to obtain token via OAuth"]

            self._token_manager.save_token('fyers', {
                'access_token': self._access_token,
                'refresh_token': self._refresh_token,
            })
            self._is_authenticated = True
            self._fyers_model = self._create_fyers_model()
            return ["success", self._fyers_model]
        except Exception as e:
            return ["error", str(e)]

    def _create_fyers_model(self):
        """Create a real fyersModel.FyersModel if SDK is available, else a plain dict.

        The REST SDK (FyersModel) constructs its Authorization header as
        '{client_id}:{token}' internally, so we must pass the raw JWT
        (without the 'app_id:' prefix that we store for WebSocket compat).
        """
        if fyersModel is not None and self._app_id and self._access_token:
            try:
                # Strip the 'app_id:' prefix if present — REST SDK adds it itself
                raw_token = self._access_token
                prefix = f"{self._app_id}:"
                if raw_token.startswith(prefix):
                    raw_token = raw_token[len(prefix):]
                return fyersModel.FyersModel(
                    client_id=self._app_id,
                    token=raw_token,
                    is_async=False,
                    log_path='',
                )
            except Exception:
                pass
        return {'token': self._access_token}

    def get_token(self) -> str:
        return self._access_token or ""

    def refresh_token(self, pin: str = "") -> bool:
        """Refresh the access token using the stored refresh token and a 4-digit PIN.

        Delegates to FyersOAuthFlow.exchange_refresh_token which calls
        POST https://api-t1.fyers.in/api/v3/validate-refresh-token.
        Falls back to full re-auth if no refresh token is stored.
        """
        if not self._refresh_token or not self._app_id or not self._app_secret:
            return False
        flow = FyersOAuthFlow(
            app_id=self._app_id,
            app_secret=self._app_secret,
            redirect_uri=self._redirect_uri or 'http://localhost:8000',
            base_url=self._base_url,
        )
        new_token = flow.exchange_refresh_token(self._refresh_token, pin)
        if new_token:
            self._access_token = new_token
            self._token_manager.save_token('fyers', {
                'access_token': new_token,
                'refresh_token': self._refresh_token,
            })
            return True
        return False

    def is_authenticated(self) -> bool:
        return self._is_authenticated

    def _ensure_authenticated(self) -> bool:
        if self._is_authenticated:
            return True
        # Try to authenticate with saved config if available
        return False

    # Order management
    def place_order(self, order_details: Dict[str, Any]) -> Dict[str, Any]:
        if not self._ensure_authenticated():
            return {'error': 'Not authenticated'}
        return {'order_id': 'simulated', 'status': 'placed', 'message': 'Simulated order placed'}

    def modify_order(self, order_id: str, modification_details: Dict[str, Any]) -> Dict[str, Any]:
        if not self._ensure_authenticated():
            return {'error': 'Not authenticated'}
        return {'order_id': order_id, 'status': 'modified', 'message': 'Simulated modification'}

    def cancel_order(self, order_id: str) -> bool:
        if not self._ensure_authenticated():
            return False
        return True

    def get_order_status(self, order_id: str) -> Dict[str, Any]:
        if not self._ensure_authenticated():
            return {'error': 'Not authenticated'}
        return {'order_id': order_id, 'status': 'unknown', 'filled': 0}

    def get_all_orders(self) -> List[Dict[str, Any]]:
        if not self._ensure_authenticated():
            return []
        return []

    # Fund management
    def get_balance(self) -> Dict[str, Any]:
        if not self._ensure_authenticated():
            return {'error': 'Not authenticated'}
        return {'available': 0, 'used': 0, 'total': 0, 'message': 'Simulated balance'}

    def get_holdings(self) -> Dict[str, Any]:
        if not self._ensure_authenticated():
            return {'error': 'Not authenticated'}
        return {}

    def get_positions(self) -> Dict[str, Any]:
        if not self._ensure_authenticated():
            return {'error': 'Not authenticated'}
        return {}

    def get_market_status(self) -> Dict[str, Any]:
        try:
            return _nse_market_status.get_market_status()
        except Exception as e:
            return {'error': str(e)}

    def get_margin_requirement(self, symbol: str, quantity: int) -> Dict[str, Any]:
        price = self.get_price(symbol)
        if 'error' in price:
            return {'error': 'Unable to fetch price'}
        ltp = price.get('ltp', 0)
        return {'margin_required': quantity * ltp * 0.1, 'ltp': ltp}

    # Price watcher
    def get_price(self, symbol: str) -> Dict[str, Any]:
        if not self._is_authenticated:
            return {'error': 'Not authenticated'}
        # Simulated price
        return {'symbol': symbol, 'ltp': 1000.0, 'bid': 999.0, 'ask': 1001.0}

    def get_quotes(self, symbols: List[str]) -> Dict[str, Dict[str, Any]]:
        return {s: self.get_price(s) for s in symbols}

    def get_historical_data(self, symbol: str, resolution: str, date_format: str, period_start: int, period_end: int, cont_flag: str = "1") -> Union[List[List[Any]], str]:
        if not self._is_authenticated:
            return "Not authenticated"
        model = self._fyers_model
        if model is None or isinstance(model, dict):
            return "FyersModel SDK not available"
        try:
            data = {
                "symbol": symbol,
                "resolution": resolution,
                "date_format": date_format,
                "range_from": str(period_start),
                "range_to": str(period_end),
                "cont_flag": cont_flag,
            }
            response = model.history(data)
            if isinstance(response, dict) and response.get('s') == 'ok':
                return response.get('candles', [])
            return response.get('message', str(response)) if isinstance(response, dict) else str(response)
        except Exception as e:
            return str(e)

    def get_option_chain(self, symbol: str, strikecount: int = 1, timestamp: str = "") -> Dict[str, Any]:
        return {'s': 'ok', 'data': {}}

    def subscribe_to_price(self, symbols: Union[str, List[str]], callback: Callable) -> Union[bool, str]:
        if not self._is_authenticated:
            return "Not authenticated"
        # Initialize WS manager if available
        if not self._ws_manager and self._access_token:
            self._ws_manager = FyersWSManager(access_token=self._access_token)
        if not self._ws_manager:
            return "WebSocket manager not available"
        return self._ws_manager.subscribe_to_price(symbols, callback)

    def unsubscribe_from_price(self, symbol: str) -> Union[bool, str]:
        if not self._ws_manager:
            return "WebSocket manager not available"
        return self._ws_manager.unsubscribe_from_price(symbol)

    def subscribe_to_depth(self, symbol: str, callback: Callable) -> Union[bool, str]:
        if not self._ws_manager:
            return "WebSocket manager not available"
        return self._ws_manager.subscribe_to_depth(symbol, callback)

    def unsubscribe_from_depth(self, symbol: str) -> Union[bool, str]:
        if not self._ws_manager:
            return "WebSocket manager not available"
        return self._ws_manager.unsubscribe_from_depth(symbol)

    def get_trading_holidays(self, market_type: str = "CM") -> List[str]:
        return []

    def get_trading_hours(self, market_type: str = "equity") -> Dict[str, Dict[str, str]]:
        return {}

    @staticmethod
    def _map_order_type(order_type: str) -> str:
        mapping = {'LIMIT': '1', 'MARKET': '2', 'STOP': '3', 'STOP_LIMIT': '4'}
        return mapping.get(order_type, '1')

    @staticmethod
    def _map_side(side: str) -> str:
        return '1' if side.upper() == 'BUY' else '-1'


# ---------------------------------------------------------------------------
# API Verifiers (adapted from FyersAPIVerifier pattern in ChatGPT reference)
#
# Responsibility: exercise each interface method and report results.
# Extracted from TradingAPIRunner static methods to satisfy SRP — mixing
# API calls, result formatting, and print reporting in one function is three
# concerns.
# ---------------------------------------------------------------------------

class _VerifyResult:
    """Minimal result DTO shared by both verifier classes."""
    __slots__ = ('name', 'success', 'message')

    def __init__(self, name: str, success: bool, message: str) -> None:
        self.name = name
        self.success = success
        self.message = message

    def __repr__(self) -> str:  # pragma: no cover
        status = '[OK]' if self.success else '[FAIL]'
        return f"{status} {self.name}: {self.message}"


class FyersAPIVerifier:
    """Exercises every Fyers interface method and reports pass/fail.

    Extracted from TradingAPIRunner.verify_fyers_api to satisfy SRP:
    - Logic (_check_* methods) is separated from reporting (_print_*)
    - Each concern group has its own private method
    - run_all_checks() is the single public entry point
    """

    _SYMBOLS = [
        'NSE:NIFTY25NOV24000CE',
        'NSE:NIFTY25NOV24000PE',
        'NSE:NIFTY25NOV2410000CE',
        'NSE:NIFTY50-INDEX',
    ]
    _DEFAULT_SYMBOL = 'NSE:NIFTY50-INDEX'
    _OPTION_SYMBOL = 'BSE:SENSEX-INDEX'

    def __init__(
        self,
        order: IOrderManagement,
        fund: IFundManagement,
        price: IPriceWatcher,
    ) -> None:
        self._order = order
        self._fund = fund
        self._price = price

    # ------------------------------------------------------------------
    # Result builder
    # ------------------------------------------------------------------

    @staticmethod
    def _ok(name: str, message: str) -> _VerifyResult:
        return _VerifyResult(name, True, message)

    @staticmethod
    def _fail(name: str, exc: Exception) -> _VerifyResult:
        return _VerifyResult(name, False, str(exc))

    # ------------------------------------------------------------------
    # Check groups
    # ------------------------------------------------------------------

    def _check_orders(self) -> List[_VerifyResult]:
        results = []
        try:
            orders = self._order.get_all_orders()
            results.append(self._ok('get_all_orders', f"{len(orders) if orders else 0} orders retrieved"))
        except Exception as e:
            results.append(self._fail('get_all_orders', e))
        try:
            status = self._order.get_order_status("dummy_order_id")
            results.append(self._ok('get_order_status', status.get('status', 'checked')))
        except Exception as e:
            results.append(self._fail('get_order_status', e))
        return results

    def _check_funds(self) -> List[_VerifyResult]:
        results = []
        try:
            balance = self._fund.get_balance()
            results.append(self._ok('get_balance', balance.get('message', 'retrieved')))
        except Exception as e:
            results.append(self._fail('get_balance', e))
        try:
            holdings = self._fund.get_holdings()
            results.append(self._ok('get_holdings', f"{len(holdings) if holdings else 0} holdings"))
        except Exception as e:
            results.append(self._fail('get_holdings', e))
        try:
            positions = self._fund.get_positions()
            results.append(self._ok('get_positions', f"{len(positions) if positions else 0} positions"))
        except Exception as e:
            results.append(self._fail('get_positions', e))
        return results

    def _check_margin(self, symbol: str) -> List[_VerifyResult]:
        try:
            margin = self._fund.get_margin_requirement(symbol, 1)
            return [self._ok('get_margin_requirement', str(margin))]
        except Exception as e:
            return [self._fail('get_margin_requirement', e)]

    def _check_price(self, symbol: str) -> List[_VerifyResult]:
        results = []
        try:
            price_data = self._price.get_price(symbol=symbol)
            results.append(self._ok('get_price', f"LTP {price_data.get('ltp', 'N/A')}"))
        except Exception as e:
            results.append(self._fail('get_price', e))
        try:
            quotes = self._price.get_quotes([symbol])
            results.append(self._ok('get_quotes', f"{len(quotes)} symbols"))
        except Exception as e:
            results.append(self._fail('get_quotes', e))
        try:
            period_start = int(time.time()) - 2 * 24 * 3600
            period_end = int(time.time())
            hist = self._price.get_historical_data(symbol, "5S", "0", period_start, period_end)
            if hist:
                for i, rec in enumerate(hist):
                    print(f"    Record {i+1}: Timestamp={rec[0]}, Open={rec[1]}, High={rec[2]}, Low={rec[3]}, Close={rec[4]}, Volume={rec[5]}")
            results.append(self._ok('get_historical_data', f"{len(hist) if hist else 0} records"))
        except Exception as e:
            results.append(self._fail('get_historical_data', e))
        return results

    def _check_option_chain(self) -> List[_VerifyResult]:
        try:
            chain = self._price.get_option_chain(symbol=self._OPTION_SYMBOL, strikecount=1, timestamp="")
            if chain.get('s') == 'ok':
                return [self._ok('get_option_chain', f"Retrieved option chain for {self._OPTION_SYMBOL}")]
            return [_VerifyResult('get_option_chain', False, chain.get('message', 'Unknown error'))]
        except Exception as e:
            return [self._fail('get_option_chain', e)]

    def _check_price_subscriptions(self) -> List[_VerifyResult]:
        results = []
        def ltp_callback(sym: str, msg: dict) -> None:
            print(f"  [LTP] {sym}: ltp={msg.get('ltp')}")
        def depth_callback(ticker: str, msg: Any) -> None:
            print(f"  [DEPTH] {ticker}: snapshot={getattr(msg, 'snapshot', 'N/A')}")

        for sym in self._SYMBOLS:
            try:
                ok = self._price.subscribe_to_price(sym, ltp_callback)
                results.append(_VerifyResult('subscribe_to_price', bool(ok), f"Subscribed to {sym}" if ok else f"Failed to subscribe to {sym}"))
            except Exception as e:
                results.append(self._fail('subscribe_to_price', e))
        time.sleep(1)
        for sym in self._SYMBOLS:
            try:
                self._price.unsubscribe_from_price(sym)
                results.append(self._ok('unsubscribe_from_price', f"Unsubscribed from {sym}"))
            except Exception as e:
                results.append(self._fail('unsubscribe_from_price', e))
        for sym in self._SYMBOLS:
            try:
                ok = self._price.subscribe_to_depth(sym, depth_callback)
                results.append(_VerifyResult('subscribe_to_depth', bool(ok), f"Subscribed to {sym}" if ok else f"Failed to subscribe to {sym}"))
            except Exception as e:
                results.append(self._fail('subscribe_to_depth', e))
        return results

    # ------------------------------------------------------------------
    # Reporting
    # ------------------------------------------------------------------

    @staticmethod
    def _print_section(title: str) -> None:
        print(f"\n{title}:")
        print("-" * 30)

    @staticmethod
    def _print_results(results: List[_VerifyResult]) -> None:
        for r in results:
            status = '[OK]' if r.success else '[FAIL]'
            print(f"  {status} {r.name}: {r.message}")

    # ------------------------------------------------------------------
    # Public entry point
    # ------------------------------------------------------------------

    def run_all_checks(self) -> None:
        symbol = self._DEFAULT_SYMBOL
        print("\n[VERIFY] Fyers API Methods")
        self._print_section("Order Management")
        self._print_results(self._check_orders())
        self._print_section("Fund Management")
        self._print_results(self._check_funds())
        print(f"\nUsing symbol for margin check: {symbol}")
        self._print_results(self._check_margin(symbol))
        self._print_section("Price Watcher")
        self._print_results(self._check_price(symbol))
        self._print_section("Option Chain")
        self._print_results(self._check_option_chain())
        self._print_section("LTP Subscription for multiple symbols")
        self._print_results(self._check_price_subscriptions())
        print("  Depth mode active... (exits immediately in single-file stub)")


class DhanAPIVerifier:
    """Exercises every Dhan interface method and reports pass/fail.

    Extracted from TradingAPIRunner.verify_dhan_api using the same pattern as
    FyersAPIVerifier.
    """

    def __init__(
        self,
        order: IOrderManagement,
        fund: IFundManagement,
        price: IPriceWatcher,
    ) -> None:
        self._order = order
        self._fund = fund
        self._price = price

    @staticmethod
    def _ok(name: str, message: str) -> _VerifyResult:
        return _VerifyResult(name, True, message)

    @staticmethod
    def _fail(name: str, exc: Exception) -> _VerifyResult:
        return _VerifyResult(name, False, str(exc))

    def _resolve_security_id(self) -> Optional[str]:
        master = DhanMaster()
        record = master.get_record({"SM_SYMBOL_NAME": "GOLD", "SEM_INSTRUMENT_NAME": "FUTCOM"})
        security_id = record.get('SEM_SMST_SECURITY_ID') if record else None
        return security_id if security_id and security_id != 'N/A' else None

    def _check_orders(self) -> List[_VerifyResult]:
        results = []
        try:
            orders = self._order.get_all_orders()
            results.append(self._ok('get_all_orders', f"{len(orders) if orders else 0} orders retrieved"))
        except Exception as e:
            results.append(self._fail('get_all_orders', e))
        try:
            status = self._order.get_order_status("dummy_order_id")
            results.append(self._ok('get_order_status', status.get('status', 'checked')))
        except Exception as e:
            results.append(self._fail('get_order_status', e))
        return results

    def _check_funds(self) -> List[_VerifyResult]:
        results = []
        try:
            balance = self._fund.get_balance()
            results.append(self._ok('get_balance', balance.get('message', 'retrieved')))
        except Exception as e:
            results.append(self._fail('get_balance', e))
        try:
            holdings = self._fund.get_holdings()
            results.append(self._ok('get_holdings', f"{len(holdings) if holdings else 0} holdings"))
        except Exception as e:
            results.append(self._fail('get_holdings', e))
        try:
            positions = self._fund.get_positions()
            results.append(self._ok('get_positions', f"{len(positions) if positions else 0} positions"))
        except Exception as e:
            results.append(self._fail('get_positions', e))
        return results

    def _check_margin_and_price(self, security_id: str) -> List[_VerifyResult]:
        results = []
        try:
            margin = self._fund.get_margin_requirement(security_id, 1)
            results.append(self._ok('get_margin_requirement', str(margin)))
        except Exception as e:
            results.append(self._fail('get_margin_requirement', e))
        try:
            price_data = self._price.get_price(security_id)
            results.append(self._ok('get_price', f"LTP {price_data.get('ltp', 'N/A')}"))
        except Exception as e:
            results.append(self._fail('get_price', e))
        try:
            quotes = self._price.get_quotes([security_id])
            results.append(self._ok('get_quotes', f"{len(quotes)} symbols"))
        except Exception as e:
            results.append(self._fail('get_quotes', e))
        try:
            period_start = int(time.time()) - 5 * 24 * 3600
            period_end = int(time.time())
            hist = self._price.get_historical_data(security_id, "D", "0", period_start, period_end)
            if hist:
                for i, rec in enumerate(hist):
                    print(f"    Record {i+1}: Timestamp={rec[0]}, Open={rec[1]}, High={rec[2]}, Low={rec[3]}, Close={rec[4]}, Volume={rec[5]}")
            results.append(self._ok('get_historical_data', f"{len(hist) if hist else 0} records"))
        except Exception as e:
            results.append(self._fail('get_historical_data', e))
        return results

    @staticmethod
    def _print_section(title: str) -> None:
        print(f"\n{title}:")
        print("-" * 30)

    @staticmethod
    def _print_results(results: List[_VerifyResult]) -> None:
        for r in results:
            status = '[OK]' if r.success else '[FAIL]'
            print(f"  {status} {r.name}: {r.message}")

    def run_all_checks(self) -> None:
        print("\n[VERIFY] Dhan API Methods")
        self._print_section("Order Management")
        self._print_results(self._check_orders())
        self._print_section("Fund Management")
        self._print_results(self._check_funds())
        security_id = self._resolve_security_id()
        if security_id:
            self._print_section("Price Watcher")
            self._print_results(self._check_margin_and_price(security_id))
        else:
            print("  [FAIL] get_margin_requirement / get_price: Invalid instrument name")


class TradingAPIRunner:
    """Groups script-level runner and verification helpers.

    These are not part of the public API — they exist so this file can be run
    directly with `python trading_api.py` as a smoke-test harness.
    Wrapping them in a class keeps them out of the library's flat namespace
    and satisfies SRP (runner concern ≠ trading API concern).
    """

    @staticmethod
    def check_dhan_authentication(config: 'Config') -> 'Optional[DhanAPI]':
        print("[1] Authenticating with Dhan...")
        dhan_config = config.get_dhan_config()
        dhan_api = DhanAPI()
        print(f"Dhan API object type: {type(dhan_api)}")
        print(f"Dhan API authenticate method: {dhan_api.authenticate}")
        print("Calling authenticate method...")
        result = dhan_api.authenticate(dhan_config)
        print(f"Authentication result type: {type(result)}")
        print(f"Authentication result: {result}")
        if isinstance(result, (list, tuple)) and result[0] == "success":
            print("[OK] Dhan authenticated")
            return dhan_api
        print("[FAIL] Dhan authentication failed")
        return None

    @staticmethod
    def check_fyers_authentication(config: 'Config') -> 'Optional[FyersAPI]':
        print("[2] Authenticating with Fyers...")
        fyers_config = config.get_fyers_config()
        auth = FyersAPI()
        result = auth.authenticate(fyers_config)
        if result[0] == "success":
            print("[OK] Fyers authenticated")
            return auth
        print("[FAIL] Fyers authentication failed")
        return None

    @staticmethod
    def verify_dhan_api(
        auth: IAuthentication,
        order: IOrderManagement,
        fund: IFundManagement,
        price: IPriceWatcher,
    ) -> None:
        DhanAPIVerifier(order, fund, price).run_all_checks()

    @staticmethod
    def verify_fyers_api(
        auth: IAuthentication,
        order: IOrderManagement,
        fund: IFundManagement,
        price: IPriceWatcher,
    ) -> None:
        FyersAPIVerifier(order, fund, price).run_all_checks()

    @staticmethod
    def main() -> None:
        print("=" * 50)
        print("Trading API (single file)")
        print("=" * 50)
        config = Config()
        if not config.load_from_xml():
            print(f"[FAIL] Failed to load configuration from {config._config_file}")
            return
        print(f"[OK] Configuration loaded from {config._config_file}\n")

        dhan_api = None
        # Uncomment to enable Dhan auth check:
        # dhan_api = TradingAPIRunner.check_dhan_authentication(config)
        fyers_api = TradingAPIRunner.check_fyers_authentication(config)

        print("\n" + "=" * 50)
        print("Authentication Summary")
        print("=" * 50)
        print(f"Dhan:  {'[OK] Connected' if dhan_api else '[FAIL] Failed'}")
        print(f"Fyers: {'[OK] Connected' if fyers_api else '[FAIL] Failed'}")
        print("=" * 50)

        if dhan_api:
            TradingAPIRunner.verify_dhan_api(dhan_api, dhan_api, dhan_api, dhan_api)
        if fyers_api:
            TradingAPIRunner.verify_fyers_api(fyers_api, fyers_api, fyers_api, fyers_api)


if __name__ == '__main__':
    _parser = argparse.ArgumentParser(description='Trading API')
    _parser.add_argument('--fyers-reauth', action='store_true',
                         help='Force full Fyers browser OAuth re-authentication')
    _parser.add_argument('--fyers-refresh', action='store_true',
                         help='Refresh Fyers token using stored refresh token + PIN')
    _parser.add_argument('--pin', help='4-digit Fyers trading PIN (required with --fyers-refresh)')
    _args, _ = _parser.parse_known_args()

    if _args.fyers_reauth or _args.fyers_refresh:
        _config = Config()
        _config.load_from_xml()
        print('=' * 60)
        if _args.fyers_reauth:
            print('FYERS FORCE RE-AUTHENTICATION')
            print('=' * 60)
            FyersOAuthFlow.cli_reauth(_config)
        else:
            print('FYERS TOKEN REFRESH')
            print('=' * 60)
            _pin = _args.pin or input('Enter your 4-digit Fyers trading PIN: ').strip()
            FyersOAuthFlow.cli_refresh(_config, _pin)
    else:
        TradingAPIRunner.main()
