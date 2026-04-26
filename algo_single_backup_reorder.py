# Consolidated ALGO_SINGLE.PY - All classes from algo/ folder
# This file contains all Python classes from the algo package consolidated into a single file

import pandas as pd
import re
import logging
import os
import json
import threading
import http.server
import socketserver
import numpy as np
import sys
import xml.etree.ElementTree as ET
import webbrowser
import shutil
import subprocess
import traceback
from abc import ABC, abstractmethod
from enum import Enum

try:
    import yaml
except ImportError:
    yaml = None

from typing import Dict, Any, Optional, List
from dataclasses import dataclass, field, fields
from datetime import datetime, time, timedelta, date, timezone
from collections import deque
from core.config import Config
from nslogger import HistoryDataManager, OptionChainManager

try:
    import talib
    _HAS_TALIB = True
except ImportError:
    _HAS_TALIB = False


# ============================================================================
# Indicators — centralised TA calculations (ta-lib backed with fallbacks)
# ============================================================================

class Indicators:
    """Unified indicator calculations for strategies and chart rendering.

    Provides two APIs:
      - **Vectorised** (class methods operating on DataFrames / Series)
        Used by TvChart, NSIndicators, and strategy warm-up on bulk data.
      - **Incremental** (instance methods processing one value at a time)
        Used inside strategy ``on_candle`` for O(1)-per-tick computation.

    All vectorised helpers prefer ta-lib when available and fall back to
    pandas equivalents so the code runs even without the C library.
    """

    # ------------------------------------------------------------------
    # Vectorised (DataFrame / Series) helpers
    # ------------------------------------------------------------------

    @staticmethod
    def ema(series: pd.Series, period: int) -> pd.Series:
        if _HAS_TALIB:
            return talib.EMA(series.astype(float).values, timeperiod=period)
        return series.ewm(span=period, adjust=False).mean()

    @staticmethod
    def sma(series: pd.Series, period: int) -> pd.Series:
        if _HAS_TALIB:
            return talib.SMA(series.astype(float).values, timeperiod=period)
        return series.rolling(period, min_periods=period).mean()

    @staticmethod
    def rsi(series: pd.Series, period: int = 14) -> pd.Series:
        if _HAS_TALIB:
            return pd.Series(talib.RSI(series.astype(float).values, timeperiod=period),
                             index=series.index)
        delta = series.diff()
        gain = delta.where(delta > 0, 0)
        loss = (-delta).where(delta < 0, 0)
        avg_gain = gain.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
        avg_loss = loss.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
        rs = avg_gain / avg_loss.replace(0, np.nan)
        return 100 - (100 / (1 + rs))

    @staticmethod
    def atr(high: pd.Series, low: pd.Series, close: pd.Series,
            period: int = 14) -> pd.Series:
        if _HAS_TALIB:
            return pd.Series(
                talib.ATR(high.astype(float).values,
                          low.astype(float).values,
                          close.astype(float).values,
                          timeperiod=period),
                index=close.index)
        prev_close = close.shift(1)
        tr = pd.concat([
            high - low,
            (high - prev_close).abs(),
            (low - prev_close).abs()
        ], axis=1).max(axis=1)
        return tr.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()

    @staticmethod
    def supertrend(high: pd.Series, low: pd.Series, close: pd.Series,
                   period: int = 10, multiplier: float = 3.0
                   ) -> tuple:
        """Return (supertrend_values, direction) Series pair.

        Uses ta-lib ATR internally when available.
        """
        atr_vals = Indicators.atr(high, low, close, period)
        hl_avg = (high + low) / 2
        basic_upper = hl_avg + multiplier * atr_vals
        basic_lower = hl_avg - multiplier * atr_vals

        final_upper = basic_upper.copy()
        final_lower = basic_lower.copy()

        n = len(close)
        for i in range(1, n):
            prev_close = close.iloc[i - 1]
            if basic_upper.iloc[i] < final_upper.iloc[i - 1] or prev_close > final_upper.iloc[i - 1]:
                final_upper.iloc[i] = basic_upper.iloc[i]
            else:
                final_upper.iloc[i] = final_upper.iloc[i - 1]

            if basic_lower.iloc[i] > final_lower.iloc[i - 1] or prev_close < final_lower.iloc[i - 1]:
                final_lower.iloc[i] = basic_lower.iloc[i]
            else:
                final_lower.iloc[i] = final_lower.iloc[i - 1]

        st_vals = pd.Series(index=close.index, dtype=float)
        direction = pd.Series(index=close.index, dtype=float)

        for i in range(n):
            if i == 0:
                direction.iloc[i] = 1
                st_vals.iloc[i] = final_lower.iloc[i]
                continue
            if direction.iloc[i - 1] == 1:
                if close.iloc[i] <= final_lower.iloc[i]:
                    direction.iloc[i] = -1
                    st_vals.iloc[i] = final_upper.iloc[i]
                else:
                    direction.iloc[i] = 1
                    st_vals.iloc[i] = final_lower.iloc[i]
            else:
                if close.iloc[i] >= final_upper.iloc[i]:
                    direction.iloc[i] = 1
                    st_vals.iloc[i] = final_lower.iloc[i]
                else:
                    direction.iloc[i] = -1
                    st_vals.iloc[i] = final_upper.iloc[i]

        return st_vals, direction

    @staticmethod
    def macd(series: pd.Series, fast: int = 12, slow: int = 26,
             signal: int = 9) -> tuple:
        if _HAS_TALIB:
            m, s, h = talib.MACD(series.astype(float).values,
                                 fastperiod=fast, slowperiod=slow,
                                 signalperiod=signal)
            idx = series.index
            return pd.Series(m, index=idx), pd.Series(s, index=idx), pd.Series(h, index=idx)
        ema_fast = series.ewm(span=fast, adjust=False).mean()
        ema_slow = series.ewm(span=slow, adjust=False).mean()
        m = ema_fast - ema_slow
        s = m.ewm(span=signal, adjust=False).mean()
        return m, s, m - s

    @staticmethod
    def bbands(series: pd.Series, period: int = 20,
               nbdev: float = 2.0) -> tuple:
        if _HAS_TALIB:
            u, m, l = talib.BBANDS(series.astype(float).values,
                                   timeperiod=period, nbdevup=nbdev,
                                   nbdevdn=nbdev)
            idx = series.index
            return pd.Series(u, index=idx), pd.Series(m, index=idx), pd.Series(l, index=idx)
        m = series.rolling(period).mean()
        std = series.rolling(period).std()
        return m + nbdev * std, m, m - nbdev * std

    @staticmethod
    def stochastic(high: pd.Series, low: pd.Series, close: pd.Series,
                   k_period: int = 14, d_period: int = 3) -> tuple:
        if _HAS_TALIB:
            k, d = talib.STOCH(high.astype(float).values,
                               low.astype(float).values,
                               close.astype(float).values,
                               fastk_period=k_period, slowk_period=d_period,
                               slowd_period=d_period)
            idx = close.index
            return pd.Series(k, index=idx), pd.Series(d, index=idx)
        lowest_low = low.rolling(k_period).min()
        highest_high = high.rolling(k_period).max()
        k = 100 * (close - lowest_low) / (highest_high - lowest_low)
        d = k.rolling(d_period).mean()
        return k, d

    @staticmethod
    def adx(high: pd.Series, low: pd.Series, close: pd.Series,
            period: int = 14) -> pd.Series:
        if _HAS_TALIB:
            return pd.Series(talib.ADX(high.astype(float).values,
                                       low.astype(float).values,
                                       close.astype(float).values,
                                       timeperiod=period),
                             index=close.index)
        # Simplified fallback — directional movement via pandas
        plus_dm = high.diff()
        minus_dm = -low.diff()
        plus_dm = plus_dm.where((plus_dm > minus_dm) & (plus_dm > 0), 0)
        minus_dm = minus_dm.where((minus_dm > plus_dm) & (minus_dm > 0), 0)
        atr_vals = Indicators.atr(high, low, close, period)
        plus_di = 100 * (plus_dm.ewm(alpha=1 / period, adjust=False).mean() / atr_vals)
        minus_di = 100 * (minus_dm.ewm(alpha=1 / period, adjust=False).mean() / atr_vals)
        dx = (plus_di - minus_di).abs() / (plus_di + minus_di) * 100
        return dx.ewm(alpha=1 / period, adjust=False).mean()

    @staticmethod
    def vwap(high: pd.Series, low: pd.Series, close: pd.Series,
             volume: pd.Series) -> pd.Series:
        tp = (high + low + close) / 3
        cum_tp_vol = (tp * volume).cumsum()
        cum_vol = volume.cumsum()
        return cum_tp_vol / cum_vol

    @staticmethod
    def compute_on_df(df: pd.DataFrame, name: str, **params) -> pd.DataFrame:
        """Convenience: compute a named indicator and inject column(s) into *df*.

        Supported names: EMA, SMA, RSI, ATR, SUPERTREND, MACD, BBANDS, STOCH,
                         ADX, VWAP.
        Returns the same *df* with new columns added.
        """
        close = df['close'].astype(float)
        high = df['high'].astype(float) if 'high' in df.columns else close
        low = df['low'].astype(float) if 'low' in df.columns else close

        name_upper = name.upper()
        if name_upper == 'EMA':
            period = int(params.get('period', 20))
            df[f'ema{period}'] = Indicators.ema(close, period)
        elif name_upper == 'SMA':
            period = int(params.get('period', 20))
            df[f'sma{period}'] = Indicators.sma(close, period)
        elif name_upper == 'RSI':
            period = int(params.get('period', 14))
            df['rsi'] = Indicators.rsi(close, period)
        elif name_upper == 'ATR':
            period = int(params.get('period', 14))
            df['atr'] = Indicators.atr(high, low, close, period)
        elif name_upper == 'SUPERTREND':
            period = int(params.get('period', 10))
            multiplier = float(params.get('multiplier', 3.0))
            df['supertrend'], df['st_direction'] = Indicators.supertrend(
                high, low, close, period, multiplier)
        elif name_upper == 'MACD':
            fast = int(params.get('fast', 12))
            slow = int(params.get('slow', 26))
            signal = int(params.get('signal', 9))
            df['macd'], df['macd_signal'], df['macd_hist'] = Indicators.macd(
                close, fast, slow, signal)
        elif name_upper == 'BBANDS':
            period = int(params.get('period', 20))
            nbdev = float(params.get('nbdev', 2.0))
            df['bb_upper'], df['bb_mid'], df['bb_lower'] = Indicators.bbands(
                close, period, nbdev)
        elif name_upper == 'STOCH':
            k_period = int(params.get('k_period', 14))
            d_period = int(params.get('d_period', 3))
            df['stoch_k'], df['stoch_d'] = Indicators.stochastic(
                high, low, close, k_period, d_period)
        elif name_upper == 'ADX':
            period = int(params.get('period', 14))
            df['adx'] = Indicators.adx(high, low, close, period)
        elif name_upper == 'VWAP':
            vol = df['volume'].astype(float) if 'volume' in df.columns else pd.Series(0, index=df.index)
            df['vwap'] = Indicators.vwap(high, low, close, vol)
        return df

    # ------------------------------------------------------------------
    # Incremental (per-candle) helpers
    # ------------------------------------------------------------------

    class IncrementalEMA:
        """O(1) per-tick EMA tracker."""

        def __init__(self, period: int):
            self.period = period
            self._k = 2.0 / (period + 1)
            self._count = 0
            self._value: Optional[float] = None
            self._sum = 0.0

        @property
        def value(self) -> Optional[float]:
            return self._value

        def update(self, close: float) -> Optional[float]:
            self._count += 1
            if self._count < self.period:
                self._sum += close
                return None
            elif self._count == self.period:
                self._value = (self._sum + close) / self.period
            else:
                self._value = close * self._k + self._value * (1 - self._k)
            return self._value

        def reset(self):
            self._count = 0
            self._value = None
            self._sum = 0.0

    class IncrementalRSI:
        """O(1) per-tick RSI tracker using Wilder's smoothing."""

        def __init__(self, period: int = 14):
            self.period = period
            self._prev_close: Optional[float] = None
            self._gains: deque = deque(maxlen=period)
            self._losses: deque = deque(maxlen=period)
            self._avg_gain: Optional[float] = None
            self._avg_loss: Optional[float] = None
            self._value: Optional[float] = None

        @property
        def value(self) -> Optional[float]:
            return self._value

        def update(self, close: float) -> Optional[float]:
            if self._prev_close is None:
                self._prev_close = close
                return None
            change = close - self._prev_close
            gain = max(change, 0)
            loss = max(-change, 0)
            self._gains.append(gain)
            self._losses.append(loss)
            self._prev_close = close

            if len(self._gains) < self.period:
                return None
            elif len(self._gains) == self.period and self._avg_gain is None:
                self._avg_gain = sum(self._gains) / self.period
                self._avg_loss = sum(self._losses) / self.period
            else:
                self._avg_gain = (self._avg_gain * (self.period - 1) + gain) / self.period
                self._avg_loss = (self._avg_loss * (self.period - 1) + loss) / self.period

            if self._avg_loss == 0:
                self._value = 100.0
            else:
                rs = self._avg_gain / self._avg_loss
                self._value = 100 - (100 / (1 + rs))
            return self._value

        def reset(self):
            self._prev_close = None
            self._gains.clear()
            self._losses.clear()
            self._avg_gain = None
            self._avg_loss = None
            self._value = None

    class IncrementalATR:
        """O(1) per-tick ATR tracker using Wilder's smoothing."""

        def __init__(self, period: int = 14):
            self.period = period
            self._tr_values: List[float] = []
            self._value: Optional[float] = None

        @property
        def value(self) -> Optional[float]:
            return self._value

        def update(self, high: float, low: float, prev_close: float) -> Optional[float]:
            tr = max(
                high - low,
                abs(high - prev_close) if prev_close else 0,
                abs(low - prev_close) if prev_close else 0,
            )
            self._tr_values.append(tr)
            if len(self._tr_values) < self.period:
                return None
            elif len(self._tr_values) == self.period:
                self._value = sum(self._tr_values) / self.period
            else:
                self._value = (self._value * (self.period - 1) + tr) / self.period
            return self._value

        def reset(self):
            self._tr_values.clear()
            self._value = None

    class IncrementalSupertrend:
        """O(1) per-tick Supertrend tracker.

        Requires an ``IncrementalATR`` instance to be fed externally so the
        ATR period can be shared across indicators.
        """

        def __init__(self, multiplier: float = 3.0):
            self.multiplier = multiplier
            self._final_upper: Optional[float] = None
            self._final_lower: Optional[float] = None
            self._direction: Optional[int] = None
            self._value: Optional[float] = None

        @property
        def value(self) -> Optional[float]:
            return self._value

        @property
        def direction(self) -> Optional[int]:
            return self._direction

        def update(self, high: float, low: float, close: float,
                   atr: Optional[float]) -> Optional[float]:
            if atr is None:
                return None
            hl_avg = (high + low) / 2
            basic_upper = hl_avg + self.multiplier * atr
            basic_lower = hl_avg - self.multiplier * atr

            if self._final_upper is None:
                self._final_upper = basic_upper
                self._final_lower = basic_lower
                self._direction = 1 if close <= basic_upper else -1
                self._value = basic_lower if self._direction == 1 else basic_upper
                return self._value

            prev_upper = self._final_upper
            prev_lower = self._final_lower

            self._final_upper = basic_upper if (basic_upper < prev_upper or close > prev_upper) else prev_upper
            self._final_lower = basic_lower if (basic_lower > prev_lower or close < prev_lower) else prev_lower

            if self._direction == 1:
                if close <= prev_lower:
                    self._direction = -1
                    self._value = self._final_upper
                else:
                    self._value = self._final_lower
            else:
                if close >= prev_upper:
                    self._direction = 1
                    self._value = self._final_lower
                else:
                    self._value = self._final_upper
            return self._value

        def reset(self):
            self._final_upper = None
            self._final_lower = None
            self._direction = None
            self._value = None


# ============================================================================
# Algo Runner Framework
# ============================================================================

class SignalAction(Enum):
    """Standard signal actions emitted by strategies."""
    BUY = 'buy'
    SELL = 'sell'
    HOLD = 'hold'


class BaseStrategy(ABC):
    """
    Abstract base class for all trading strategies.
    
    Every strategy must implement:
      - name: a unique identifier for registration
      - initialize(): one-time setup with historical data
      - on_candle(): called for each new aggregated candle
      - on_tick(): called for each raw live tick (optional override)
      - get_state(): return current indicators/state for charting
    """

    @property
    @abstractmethod
    def name(self) -> str:
        """Unique strategy identifier used in config."""
        ...

    @abstractmethod
    def initialize(self, historical_df: pd.DataFrame, app_config: "AppConfig") -> None:
        """One-time initialization with historical data for warm-up."""
        ...

    @abstractmethod
    def on_candle(self, candle: Dict[str, Any], timestamp: pd.Timestamp) -> Optional[Dict[str, Any]]:
        """
        Process a finalized OHLC candle. Return a signal dict or None.
        Signal dict: {'signal': 'buy'|'sell', 'action': str, ...extra_fields}
        """
        ...

    def on_tick(self, tick: Dict[str, Any], timestamp: pd.Timestamp) -> Optional[Dict[str, Any]]:
        """Process a raw tick. Default delegates to on_candle via aggregation."""
        return None

    def get_state(self) -> Dict[str, Any]:
        """Return current strategy state/indicators for charting."""
        return {}

    def reset(self) -> None:
        """Reset strategy state (e.g. on new trading day)."""
        pass


class StrategyRegistry:
    """Registry for discovering and instantiating strategies by name."""
    _strategies: Dict[str, type] = {}

    @classmethod
    def register(cls, strategy_class: type) -> type:
        """Register a strategy class. Use as decorator: @StrategyRegistry.register"""
        if not issubclass(strategy_class, BaseStrategy):
            raise TypeError(f"{strategy_class.__name__} must subclass BaseStrategy")
        # Instantiate temporarily to get the name
        instance = object.__new__(strategy_class)
        name = strategy_class.name.fget(instance) if isinstance(strategy_class.name, property) else strategy_class.name
        cls._strategies[name.upper()] = strategy_class
        return strategy_class

    @classmethod
    def create(cls, name: str, **kwargs) -> "BaseStrategy":
        """Create a strategy instance by registered name."""
        key = name.upper()
        if key not in cls._strategies:
            available = ', '.join(cls._strategies.keys()) or '(none)'
            raise ValueError(f"Unknown strategy '{name}'. Available: {available}")
        return cls._strategies[key](**kwargs)

    @classmethod
    def available(cls) -> List[str]:
        """List registered strategy names."""
        return list(cls._strategies.keys())


class OrderManager:
    """
    Abstraction for order placement. Supports paper and live modes.
    Override _execute_order() to integrate with a live broker API.
    """

    def __init__(self, mode: str = 'paper', broker_client=None):
        self.mode = mode  # 'paper' or 'live'
        self.broker_client = broker_client
        self.order_log: List[Dict[str, Any]] = []
        self.logger = logging.getLogger(__name__)

    def place_order(self, signal: Dict[str, Any], symbol: str, quantity: int = 1) -> Dict[str, Any]:
        """Place an order based on strategy signal."""
        order = {
            'symbol': symbol,
            'side': signal.get('signal'),
            'action': signal.get('action', 'entry'),
            'quantity': quantity,
            'timestamp': datetime.now(),
            'status': 'pending',
        }

        if self.mode == 'live' and self.broker_client:
            order = self._execute_order(order)
        else:
            order['status'] = 'paper_filled'
            order['fill_price'] = signal.get('entry_price') or signal.get('exit_price', 0)

        self.order_log.append(order)
        self.logger.info(f"Order [{self.mode}]: {order['side']} {order['symbol']} qty={order['quantity']} status={order['status']}")
        return order

    def _execute_order(self, order: Dict[str, Any]) -> Dict[str, Any]:
        """
        Override this method to integrate with a live broker.
        Default implementation logs a warning and falls back to paper.
        """
        self.logger.warning("Live order execution not configured — falling back to paper mode.")
        order['status'] = 'paper_filled'
        return order


# Algo package initialization
# Engine module initialization

class AlgoRunner:
    """
    Standard algo runner: loads history, runs strategy, processes live ticks, places orders.

    Usage:
        runner = AlgoRunner(symbol_info, app_config)
        runner.run()                    # backtest on historical data
        runner.run_live(tick_callback)  # live trading with tick feed
    """

    def __init__(self, symbol_info: Dict[str, Any], app_config: "AppConfig",
                 order_manager: Optional["OrderManager"] = None):
        self.symbol = symbol_info['symbol']
        self.symbol_instrument_type = symbol_info['instrument_type']
        self.app_config = app_config
        self.data_manager = DataManager(self.symbol, app_config.db_dir, app_config.db_file, multi=False)
        self.tv_chart = TvChart(self.symbol, app_config)
        self.order_manager = order_manager or OrderManager(mode='paper')
        self.logger = logging.getLogger(__name__)

        # Create strategy from registry
        self.strategy: BaseStrategy = StrategyRegistry.create(
            app_config.strategy_type,
            app_config=app_config
        )
        self.logger.info(f"Loaded strategy: {self.strategy.name} for {self.symbol}")

        # Components
        self.data_state_manager = DataStateManager()
        self.trade_manager = TradeManager(self.app_config)
        self.trade_journal = TradeJournal(self.symbol, self.app_config)
        self._running = False

    def _load_data(self) -> pd.DataFrame:
        """Load and pre-process data from DB."""
        symbol_ticker = f'{self.app_config.exchange}:{self.symbol}-{self.symbol_instrument_type}'
        if self.app_config.live:
            data = self.data_manager.get_live_stock_data(symbol_ticker)
        else:
            data = self.data_manager.get_historical_data(
                symbol_ticker, self.app_config.start_date, self.app_config.end_date)

        data.set_index('timestamp', inplace=True)
        data.index = pd.to_datetime(
            pd.to_numeric(data.index, errors='coerce'), unit='s', utc=True
        ).tz_convert('Asia/Kolkata')
        data = data.sort_index()
        return data

    def run(self) -> None:
        """Run strategy on historical data (backtest mode)."""
        data = self._load_data()
        self.tv_chart.write_placeholder()

        # Provide warm-up data for strategy initialization
        # Use first 500 raw candles so strategies with aggregation (e.g. 5m)
        # get enough aggregated candles for indicator warm-up
        warmup_rows = min(500, len(data))
        if warmup_rows > 0:
            warmup_data = data.iloc[:warmup_rows].copy()
            warmup_data_reset = warmup_data.reset_index()
            self.strategy.initialize(warmup_data_reset, self.app_config)
        else:
            self.strategy.initialize(None, self.app_config)

        ltp_column_name = 'ltp' if 'ltp' in data.columns and data['ltp'].notnull().all() else 'close'
        self._running = True

        # Main processing loop
        while self._running:
            record = self.data_state_manager.get_latest_record(data)
            if record is None:
                break
            self._process_record(record, ltp_column_name)

        self._finalize()

    def run_live(self, tick_source=None) -> None:
        """
        Run strategy in live mode.

        Args:
            tick_source: An iterable or callable that yields tick dicts with keys:
                         {'symbol', 'ltp', 'volume', 'timestamp'}
                         If None, falls back to DB-based live data.
        """
        # Load history for strategy warm-up
        data = self._load_data()
        self.tv_chart.write_placeholder()
        self.strategy.initialize(data, self.app_config)

        ltp_column_name = 'ltp'
        self._running = True

        if tick_source is None:
            # Fallback: treat DB live data like backtest
            self.logger.info("No tick source provided — running on DB live data.")
            while self._running:
                record = self.data_state_manager.get_latest_record(data)
                if record is None:
                    break
                self._process_record(record, ltp_column_name)
        else:
            # Live tick processing — strategy handles aggregation internally
            self.logger.info("Live tick processing started.")
            for tick in tick_source:
                if not self._running:
                    break
                ts = pd.to_datetime(tick['timestamp']).tz_localize('Asia/Kolkata') \
                    if pd.to_datetime(tick['timestamp']).tzinfo is None \
                    else pd.to_datetime(tick['timestamp']).tz_convert('Asia/Kolkata')

                # Route tick through strategy (strategy aggregates into candles)
                signal = self.strategy.on_tick(tick, ts)
                if signal:
                    self._handle_signal(tick, signal, ltp_column_name)

        self._finalize()

    def stop(self) -> None:
        """Gracefully stop the runner."""
        self._running = False

    def _process_record(self, record: Dict[str, Any], ltp_col: str) -> None:
        """Process a single data record through strategy → trade manager → journal."""
        trade_signal = self.strategy.on_candle(record, record['timestamp'])
        trade_data = self.trade_manager.process_signal(record, trade_signal)
        if trade_data is None:
            return

        self._handle_signal(record, trade_data, ltp_col, is_trade_data=True)

    def _handle_signal(self, record: Dict[str, Any], signal_or_trade: Dict[str, Any],
                       ltp_col: str, is_trade_data: bool = False) -> None:
        """Route a signal through trade manager and order manager."""
        if is_trade_data:
            trade_data = signal_or_trade
        else:
            trade_data = self.trade_manager.process_signal(record, signal_or_trade)
            if trade_data is None:
                return

        # Place order via order manager
        if trade_data.get('action') in ('entry', 'closed', 'stop_exit', 'exit', 'eod_exit'):
            self.order_manager.place_order(trade_data, self.symbol)

        price = record.get(ltp_col) or record.get('close', 0)
        ts = record.get('timestamp', datetime.now())
        self.trade_journal.update_trade_data(ts, price, trade_data)

        # Chart export (skip expensive df build when autoupdate is off)
        try:
            if getattr(self.tv_chart, 'cfg', None) and getattr(self.tv_chart.cfg, 'tv_autoupdate', False):
                candles = self.strategy.candles_df
                if candles is not None and not candles.empty:
                    self.tv_chart.maybe_export(candles, self.trade_journal.trades)
        except Exception:
            pass

    def _finalize(self) -> None:
        """Final chart export after run completes."""
        if self.tv_chart and hasattr(self.strategy, 'candles_df'):
            try:
                df_chart = self.strategy.candles_df.copy()
                if df_chart.empty:
                    return
                # Ensure index is datetime with timezone
                if not hasattr(df_chart.index, 'tz') or df_chart.index.tz is None:
                    try:
                        df_chart.index = pd.to_datetime(df_chart.index, unit='s', utc=True).tz_convert('Asia/Kolkata')
                    except (ValueError, TypeError):
                        df_chart.index = pd.to_datetime(df_chart.index).tz_localize('Asia/Kolkata')
                df_chart = df_chart.sort_index()
                self.tv_chart.export_final(df_chart, self.trade_journal.trades)
            except Exception:
                import traceback
                traceback.print_exc()


# Backward compatibility alias
Controller = AlgoRunner

class DataStateManager:    
    def __init__(self) -> None:
        self.current_index = 0

    def get_latest_record(self, df: pd.DataFrame) -> Optional[Dict[str, Any]]:
        if df is None or df.empty:
            self.current_index = 0
        
        if self.current_index >= len(df):
            return None

        record = df.iloc[self.current_index]
        self.current_index += 1
        
        # Include the index (timestamp) in the returned dict
        record_dict = record.to_dict()
        record_dict['timestamp'] = pd.to_datetime(record.name, unit='s', utc=True).tz_convert('Asia/Kolkata')
        return record_dict

@dataclass
class Position:
    """Represents a trading position."""
    position_type: Optional[str] = None
    entry_price: Optional[float] = None
    entry_datetime: Optional[datetime] = None
    trade_id: int = 0

class TradeManager:
    def __init__(self, config: "Config"):
        self.config = config
        self.position = Position()
        self.pl_threshold = config.pl_percent  # Minimum percentage change to consider
        self.logger = logging.getLogger(__name__)
        self._start_time = self._parse_time(config.start_time)
        self._end_time = self._parse_time(config.end_time)

    def _parse_time(self, time_str: str) -> datetime.time:
        """Parse time string in HH:MM format to datetime.time object."""
        return datetime.strptime(time_str, '%H:%M').time()

    def process_signal(self, current_candle: Dict[str, Any], trade_signal: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        try:
            ct = current_candle['timestamp']
        except Exception:
            ct = None
        
        trade_data = None
        # End-of-session handling: close existing position and block further trading
        if ct and self._end_time and ct.time() >= self._end_time:
            if self.position.position_type is not None:
                self.logger.info("End time reached. Auto-closing open position.")
                trade_data = self._close_position(current_candle)

        
        # Flag controlling whether we are permitted to open NEW positions
        allow_new_entries = True    
        if ct and (ct.hour == 15 and ct.minute == 0):
            allow_new_entries = False
        if ct and self._start_time and (ct.time() < self._start_time or ct.time() >= self._end_time):
            allow_new_entries = False
        
        if trade_signal is None:
            return trade_data
        
        is_exit_only = trade_signal.get('action') in ['stop_exit', 'exit', 'eod_exit']
        
        if trade_signal['signal'] == 'buy':
            # Always allow closing an opposing position
            if self.position.position_type == 'short':
                trade_data = self._close_position(current_candle)
            # Only open a new long if entries are allowed AND not an exit-only signal
            if allow_new_entries and self.position.position_type != 'long' and not is_exit_only:
                self._open_position('long', current_candle)
        elif trade_signal['signal'] == 'sell':
            if self.position.position_type == 'long':
                trade_data = self._close_position(current_candle)
            # Only open a new short if entries are allowed AND not an exit-only signal
            if allow_new_entries and self.position.position_type != 'short' and not is_exit_only:
                self._open_position('short', current_candle)

        return trade_data
    
    def _open_position(self, position_type: str, current_candle: Dict[str, Any]) -> None:
        self.position.position_type = position_type
        self.position.entry_price = current_candle['open']
        self.position.entry_datetime = current_candle['timestamp']

    
    def _close_position(self, current_candle: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        if not self.position.position_type:
            return None
        price = current_candle['close']
        current_datetime = current_candle['timestamp']
        profit_loss = (price - self.position.entry_price) if self.position.position_type == 'long' else (self.position.entry_price - price)
        
        trade_data = {
            'trade_id': self.position.trade_id,
            'entry_datetime': self.position.entry_datetime, 
            'exit_datetime': current_datetime,
            'entry_price': self.position.entry_price,
            'exit_price': price,
            'position_type': self.position.position_type,
            'action': 'closed',
            'position_state': 'closed',
            'profit_loss': profit_loss,
        }

        
        self.position.trade_id += 1
        self.position.position_type = None
        self.position.entry_price = None
        self.position.entry_datetime = None
        return trade_data

# ORB Strategy Package

def _validate_granularity(val: str) -> str:
    if not re.match(r'^\d+(MS|S|m|h|d|w|M)$', val):
        raise ValueError("candle_granularity must be in the format <number><unit> where unit is one of MS, S, m, h, d, w, M")
    return val

@dataclass
class OrbConfig:
    range_minutes: int = 15
    max_trades_per_day: int = 3
    candle_granularity: str = field(default='1m', metadata={'validate': _validate_granularity})
    stop_loss_pct: Optional[float] = None
    trailing_stop_pct: Optional[float] = None
    target_pct: Optional[float] = None
    require_boundary_touch: bool = True
    orb_start_time: datetime.time = field(init=False)
    orb_end_time: datetime.time = field(init=False)

    def __post_init__(self):
        # validate granularity
        self.candle_granularity = _validate_granularity(self.candle_granularity)
        self.update_orb_times()

    def update_orb_times(self):
        """Update orb_start_time and orb_end_time based on current range_minutes."""
        self.orb_start_time = time(9, 15)
        start_datetime = datetime.combine(date.today(), self.orb_start_time)
        self.orb_end_time = (start_datetime + timedelta(minutes=self.range_minutes)).time()

    @classmethod
    def from_app_config(cls, app_config: Any) -> "OrbConfig":
        """Create OrbConfig from Config's strategy_params."""
        params: Dict[str, Any] = {k: v for k, v in app_config.strategy_params.items() if k != 'additional_indicators'}
        return cls(**params)

class ORBSignal:
    def __init__(self, df: pd.DataFrame, config: OrbConfig) -> None:
        self.df = df.sort_index()
        self.config = config
        self.range_high = None
        self.range_low = None
        self.pivot_high = None
        self.pivot_low = None
        self.pivot_candle = None
        self.pivot_direction = None
        self.pivot_candle_time = None
        self.entry_signal_data = None
        self.pivot_traded = False  # Flag to track if we've traded this pivot
        if not self.df.empty:
            self.trade_date = self.df.index[0].date()
            self.orb_start_dt = pd.to_datetime(f"{self.trade_date.strftime('%Y-%m-%d')} {self.config.orb_start_time.strftime('%H:%M:%S')}").tz_localize(self.df.index.tz)
            self.orb_end_dt = pd.to_datetime(f"{self.trade_date.strftime('%Y-%m-%d')} {self.config.orb_end_time.strftime('%H:%M:%S')}").tz_localize(self.df.index.tz)
        else:
            # Initialize with None, will be set when first candle is added
            self.trade_date = None
            self.orb_start_dt = None
            self.orb_end_dt = None
        self.set_orb_range()

    def set_orb_range(self):
        # Get the date from the df index
        opening_range_df = self.df[(self.df.index >= self.orb_start_dt) & (self.df.index <= self.orb_end_dt)]
        if not opening_range_df.empty:
            self.range_high = opening_range_df['high'].max()
            self.range_low = opening_range_df['low'].min()
            return True
        return False

    def get_pivot_candle(self, current_candle):
        if (current_candle['timestamp'].time() <= self.orb_end_dt.time()):              

        

            return None, None, None
        
        # Scan df after orb_end_time and before current_candle time for breakout, from latest to oldest

        
        # Scan df after orb_end_time and before current_candle time for breakout, from oldest to latest
        post_range_df = self.df[(self.df.index > self.orb_end_dt) & (self.df.index < current_candle['timestamp'])]
        for idx, row in post_range_df.iterrows():
            if row['close'] > self.range_high:
                self.pivot_candle = row.to_dict()
                self.pivot_high = self.pivot_candle['high']
                self.pivot_low = self.pivot_candle['low']
                self.pivot_direction = 'bull'
                self.pivot_candle_time = idx
                return self.pivot_candle, self.pivot_direction, self.pivot_candle_time
            elif row['close'] < self.range_low:
                self.pivot_candle = row.to_dict()
                self.pivot_high = self.pivot_candle['high']
                self.pivot_low = self.pivot_candle['low']
                self.pivot_direction = 'bear'
                self.pivot_candle_time = idx
                return self.pivot_candle, self.pivot_direction, self.pivot_candle_time
        return None, None, None

    def check_trade_signal(self, current_candle):
        # Handle day change - reset state for new trading day
        if self.trade_date != current_candle['timestamp'].date():
            self.trade_date = current_candle['timestamp'].date()
            self.orb_start_dt = pd.to_datetime(f"{self.trade_date.strftime('%Y-%m-%d')} {self.config.orb_start_time.strftime('%H:%M:%S')}").tz_localize(self.df.index.tz)
            self.orb_end_dt = pd.to_datetime(f"{self.trade_date.strftime('%Y-%m-%d')} {self.config.orb_end_time.strftime('%H:%M:%S')}").tz_localize(self.df.index.tz)

            self.range_high = None
            self.range_low = None
            self.pivot_candle = None
            self.pivot_direction = None
            self.pivot_candle_time = None
            self.entry_signal_data = None
            self.pivot_traded = False  # Reset for new day - allow fresh trade

        
        # Update df with current_candle FIRST before any analysis
        if current_candle['timestamp'] not in self.df.index:
            self.df.loc[current_candle['timestamp']] = {k: v for k, v in current_candle.items() if k in self.df.columns}
            self.df = self.df.sort_index()
        
        # Update ORB range during and after the ORB period
        if current_candle['timestamp'] >= self.orb_start_dt and current_candle['timestamp'] <= self.orb_end_dt:
            # During ORB period - update range as new candles arrive
            self.set_orb_range()
        elif current_candle['timestamp'] > self.orb_end_dt and self.range_high is None:
            # Just after ORB period ends - calculate range one final time
            self.set_orb_range()
        
        # Look for pivot candle (first breakout after ORB period)
        # Only look for pivot if we haven't found one yet AND haven't traded yet
        if self.pivot_candle is None and not self.pivot_traded:
            self.get_pivot_candle(current_candle)            
            
        # Check for entry signal based on pivot candle
        # Only generate entry signal if we haven't traded this pivot yet
        if self.pivot_candle and not self.entry_signal_data and not self.pivot_traded:
            if (self.pivot_direction == 'bull' and current_candle['close'] > self.pivot_candle['high']) or (self.pivot_direction == 'bear' and current_candle['close'] < self.pivot_candle['low']):
                entry_signal = 'buy' if self.pivot_direction == 'bull' else 'sell'                
                self.entry_signal_data = {
                    'entry_signal': entry_signal,
                    'orb_high': self.range_high,
                    'orb_low': self.range_low,
                    'pivot_high': self.pivot_candle['high'],
                    'pivot_low': self.pivot_candle['low'],
                    'pivot_direction': self.pivot_direction,
                    'pivot_time': self.pivot_candle_time
                }
                signal = self.entry_signal_data.copy()
                # Don't clear entry_signal_data here - let trade manager clear it on entry
                return signal                
        
        return None
    
    def mark_pivot_traded(self):
        """Mark the current pivot as traded to prevent re-entry after stop loss."""
        self.pivot_traded = True
        self.entry_signal_data = None  # Clear any pending entry signals

class ORBTradeManager:
    """
    Manages trades using ORBPivots. Handles entries, exits, stops, trailing, and targets.
    """
    def __init__(self, orb_config: OrbConfig, end_time, orb_signal: ORBSignal):
        self.orb_signal = orb_signal
        self.end_time = end_time
        self.stop_loss_pct = orb_config.stop_loss_pct
        self.trailing_stop_pct = orb_config.trailing_stop_pct
        self.target_pct = orb_config.target_pct
        
        # Trade state
        self.in_position = False
        self.pivot_direction = None
        self.stop_loss = None
        self.entry_price = None
        self.trailing_anchor = None
        self.trailing_step = None
        self.last_trail_level = None
        self.target_price = None
        self.target_locked = False
        self.prev_candle = None
        self.pivot_candle_time = None

        # Daily trade tracking
        self.trades_taken_today = 0
        self.max_trades_per_day = orb_config.max_trades_per_day
        self.require_range_retouch = orb_config.require_boundary_touch

    def update_candle(self, candle):
        """
        Update with a new candle. Processes pivots and manages position.
        Returns signal dict if entry or exit occurs.
        """
        if self.orb_signal.trade_date != candle['timestamp'].date():
            self.trades_taken_today = 0

        if self.trades_taken_today >= self.max_trades_per_day:
            return None
        
        # Update pivots first
        if not self.in_position and self.end_time > candle['timestamp'].time():
            pivot_result = self.orb_signal.check_trade_signal(candle)
        else:
            pivot_result = None    

        # Handle entry
        if pivot_result and 'entry_signal' in pivot_result:
            self.in_position = True
            self.pivot_direction =  pivot_result['pivot_direction']
            self.pivot_candle_time = pivot_result['pivot_time']
            self.trades_taken_today += 1
            # Mark the pivot as traded to prevent re-entry on same pivot
            self.orb_signal.mark_pivot_traded()
            if self.pivot_direction == 'bull':
                self.entry_price = candle['open']
                self.stop_loss = pivot_result['pivot_low']
                self.trailing_step = (self.entry_price - self.stop_loss)
                self.target_price = self.entry_price + self.trailing_step
                self.last_trail_level = self.stop_loss
                # if self.stop_loss_pct and self.entry_price:
                #     pct_stop = self.entry_price * (1 - self.stop_loss_pct)
                #     if pct_stop > self.stop_loss:
                #         self.stop_loss = pct_stop
                if self.target_pct and self.entry_price:
                    self.target_price = self.entry_price * (1 + self.target_pct)
                # if self.trailing_stop_pct:
                #     self.trailing_step = self.entry_price * self.trailing_stop_pct
                #     self.last_trail_level = self.entry_price + self.trailing_step
                #     candidate_sl = self.entry_price - self.trailing_step
                #     if candidate_sl > self.stop_loss:
                #         self.stop_loss = candidate_sl
                # Check if target hit on entry candle
                # if self.target_price and candle['high'] >= self.target_price and not self.target_locked:
                #     if self.stop_loss < self.target_price:
                #         self.stop_loss = self.target_price
                #     self.target_locked = True
            else:  # bear
                self.entry_price = candle['open']
                self.stop_loss = pivot_result['pivot_high']
                self.trailing_step = (self.stop_loss - self.entry_price)
                self.target_price = self.entry_price - self.trailing_step
                self.last_trail_level = self.stop_loss
                
                # if self.stop_loss_pct and self.entry_price:
                #     pct_stop = self.entry_price * (1 + self.stop_loss_pct)
                #     if pct_stop < self.stop_loss:
                #         self.stop_loss = pct_stop
                if self.target_pct and self.entry_price:
                    self.target_price = self.entry_price * (1 - self.target_pct)
                # if self.trailing_stop_pct:
                #     self.trailing_step = self.entry_price * self.trailing_stop_pct
                #     self.last_trail_level = self.entry_price - self.trailing_step
                #     candidate_sl = self.entry_price + self.trailing_step
                #     if candidate_sl < self.stop_loss:
                #         self.stop_loss = candidate_sl
                # Check if target hit on entry candle
                # if self.target_price and candle['low'] <= self.target_price and not self.target_locked:
                #     if self.stop_loss > self.target_price:
                #         self.stop_loss = self.target_price
                #     self.target_locked = True
            self.prev_candle = candle.copy()
            return {
                'signal': pivot_result['entry_signal'],
                'action': 'entry',
                'sl': self.stop_loss,
                'target_price': self.target_price,
                'target_pct': self.target_pct,
                'target_locked': self.target_locked,
                **pivot_result
            }

        # Manage existing position
        if self.in_position and self.prev_candle:
            # Early stop check
            if self.pivot_direction == 'bull':
                if self.stop_loss and candle['low'] <= self.stop_loss:
                    self.in_position = False
                    # Pivot already marked as traded on entry - no re-entry possible
                    return {
                        'signal': 'sell',
                        'action': 'stop_exit',
                        'sl': self.stop_loss,
                        'pivot_time': self.pivot_candle_time,
                        'trade_number': self.trades_taken_today
                    }
            else:
                if self.stop_loss and candle['high'] >= self.stop_loss:
                    self.in_position = False
                    # Pivot already marked as traded on entry - no re-entry possible
                    return {
                        'signal': 'buy',
                        'action': 'stop_exit',
                        'sl': self.stop_loss,
                        'pivot_time': self.pivot_candle_time,
                        'trade_number': self.trades_taken_today
                    }

            # Target and trailing adjustments
            if self.pivot_direction == 'bull':
                # Target lock
                if self.target_price and not self.target_locked and candle['high'] >= self.target_price:
                    if self.stop_loss < self.target_price:
                        self.stop_loss = self.target_price
                    self.target_locked = True
                # Trailing
                if self.trailing_stop_pct:
                    if candle['high'] >= self.last_trail_level:
                        self.last_trail_level += self.trailing_step
                        self.stop_loss = self.last_trail_level - self.trailing_step
                else:
                    candidate = self.prev_candle['low']
                    if candidate and candidate > (self.stop_loss or -float('inf')) and candidate < candle['low']:
                        self.stop_loss = candidate
                # Post-adjust stop check
                if self.stop_loss and candle['low'] <= self.stop_loss:
                    self.in_position = False
                    # Pivot already marked as traded on entry - no re-entry possible
                    return {
                        'signal': 'sell',
                        'action': 'stop_exit',
                        'sl': self.stop_loss,
                        'pivot_time': self.pivot_candle_time,
                        'trade_number': self.trades_taken_today
                    }
            else:
                # Target lock
                if self.target_price and not self.target_locked and candle['low'] <= self.target_price:
                    if self.stop_loss > self.target_price:
                        self.stop_loss = self.target_price
                    self.target_locked = True
                # Trailing
                if self.trailing_stop_pct:
                    if candle['low'] <= self.last_trail_level:
                        self.last_trail_level -= self.trailing_step
                        self.stop_loss = self.last_trail_level + self.trailing_step
                else:
                    candidate = self.prev_candle['high']
                    if candidate and candidate < (self.stop_loss or float('inf')) and candidate > candle['high']:
                       self.stop_loss = candidate
                # Post-adjust stop check
                if self.stop_loss and candle['high'] >= self.stop_loss:
                    self.in_position = False
                    # Pivot already marked as traded on entry - no re-entry possible
                    return {
                        'signal': 'buy',
                        'action': 'stop_exit',
                        'sl': self.stop_loss,
                        'pivot_time': self.pivot_candle_time,
                        'trade_number': self.trades_taken_today
                    }

        self.prev_candle = candle.copy()

        if self.end_time < candle['timestamp'].time():
            self.orb_signal.pivot_candle_time = None
            if self.in_position:
                self.in_position = False
                eod_signal = 'sell' if self.pivot_direction == 'bull' else 'buy'
                return {
                    'signal': eod_signal,
                    'action': 'eod_exit',
                    'pivot_time': self.pivot_candle_time,
                    'trade_number': self.trades_taken_today
                }
            
        return None

    def reset(self):
        """Reset trade state for new trading day."""
        self.trades_taken_today = 0
        self.in_position = False           
        self.pivot_direction = None
        self.pivot_candle_time = None
        self.stop_loss = None
        self.entry_price = None
        self.trailing_anchor = None
        self.trailing_step = None
        self.last_trail_level = None
        self.target_price = None
        self.target_locked = False
        self.prev_candle = None

class CandleAggregator:
    """
    Handles candle construction logic based on tick data.
    Aggregates price ticks into OHLC candles based on specified granularity.
    """
    def __init__(self, granularity: str = '1m') -> None:
        self.granularity = granularity
        match = re.match(r'^(\d+)(MS|S|m|h|d|w|M)$', self.granularity)
        if not match:
            raise ValueError("granularity must be in the format <number><unit> where unit is one of MS, S, m, h, d, w, M")
        self.num = int(match.group(1))
        self.unit = match.group(2)
        self.current_bucket: Optional[pd.Timestamp] = None
        self.ohlc: Optional[Dict[str, Any]] = None  # {'time', 'open', 'high', 'low', 'close'}

    def get_bucket_start(self, dt: pd.Timestamp) -> pd.Timestamp:
        if self.unit == 'MS':
            # MS is millisecond, 1ms = 1000 microseconds
            ms = self.num * 1000
            floored_us = (dt.microsecond // ms) * ms
            return dt.replace(microsecond=floored_us)
        elif self.unit == 'S':
            floored_second = (dt.second // self.num) * self.num
            return dt.replace(second=floored_second, microsecond=0)
        elif self.unit == 'm':
            floored_minute = (dt.minute // self.num) * self.num
            return dt.replace(minute=floored_minute, second=0, microsecond=0)
        elif self.unit == 'h':
            floored_hour = (dt.hour // self.num) * self.num
            return dt.replace(hour=floored_hour, minute=0, second=0, microsecond=0)
        elif self.unit == 'd':
            floored_day = ((dt.day - 1) // self.num) * self.num + 1
            return dt.replace(day=floored_day, hour=0, minute=0, second=0, microsecond=0)
        elif self.unit == 'w':
            if self.num != 1:
                raise ValueError("Only 1w supported for weeks")
            # Start of week, Monday
            start_of_week = dt - timedelta(days=dt.weekday())
            return start_of_week.replace(hour=0, minute=0, second=0, microsecond=0)
        elif self.unit == 'M':
            if self.num != 1:
                raise ValueError("Only 1M supported for months")
            return dt.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        else:
            raise ValueError(f"Unsupported unit: {self.unit}")

    def update(self, candle: Dict[str, Any], dt: pd.Timestamp) -> Optional[Dict[str, Any]]:
        """
        Update with a new price tick at given datetime.
        Returns finalized candle if bucket changes, else None.
        """
        # Determine bucket timestamp
        bucket_ts = self.get_bucket_start(dt)

        if self.current_bucket is None or bucket_ts != self.current_bucket:
            # Finalize previous candle if exists
            finalized = self.ohlc.copy() if self.ohlc else None
            # Start new candle
            ltp = candle.get('ltp') or candle.get('close')
            self.ohlc = {
                'timestamp': bucket_ts,
                'open': candle.get('open', ltp),
                'high': candle.get('high', ltp),
                'low': candle.get('low', ltp),
                'close': candle.get('close', ltp)
            }
            self.current_bucket = bucket_ts
            return finalized
        else:
            # Update current candle
            ltp = candle.get('ltp') or candle.get('close')
            if self.ohlc:
                self.ohlc['high'] = max(self.ohlc['high'], candle.get('high', ltp))
                self.ohlc['low'] = min(self.ohlc['low'], candle.get('low', ltp))
                self.ohlc['close'] = candle.get('close', ltp)
            return None

    def finalize_current(self) -> Optional[Dict[str, Any]]:
        """Manually finalize and return the current candle."""
        if self.ohlc:
            finalized = self.ohlc.copy()
            self.ohlc = None
            self.current_bucket = None
            return finalized
        return None

    def reset(self) -> None:
        """Reset the aggregator state."""
        self.current_bucket = None
        self.ohlc = None

class CandleManager:
    """
    Manages the candles DataFrame and indicator injection.
    """
    def __init__(self) -> None:
        self.candles_df = pd.DataFrame(columns=['timestamp'])
        self.candles_df.set_index('timestamp', inplace=True)

    def add_candle(self, candle: Dict[str, Any]) -> None:
        """Add a finalized candle to the DataFrame."""
        new_candle_df = pd.DataFrame([candle]).set_index('timestamp')
        self.candles_df = pd.concat([self.candles_df, new_candle_df])

    def inject_indicators(self, candle_dt: pd.Timestamp, indicators: Dict[str, Any]) -> None:
        """Inject indicators into the candles DataFrame."""
        try:
            if candle_dt in self.candles_df.index:
                indicator_columns = ['orb_time', 'pivot_time', 'pivot_high', 'pivot_low', 
                                   'pivot_direction', 'range_high', 'range_low']
                for k in indicator_columns:
                    if k in indicators:
                        self.candles_df.at[candle_dt, k] = indicators[k]
                
                # Forward fill certain indicators
                ffill_columns = ['orb_time', 'pivot_high', 'pivot_low', 'range_high', 'range_low']
                for k in ffill_columns:
                    try:
                        self.candles_df[k] = self.candles_df[k].ffill()
                    except Exception:
                        pass
        except Exception:
            pass

    def reset(self) -> None:
        """Reset the candles DataFrame."""
        self.candles_df = pd.DataFrame(columns=['timestamp'])
        self.candles_df.set_index('timestamp', inplace=True)

@StrategyRegistry.register
class ORBStrategy(BaseStrategy):

    @property
    def name(self) -> str:
        return 'ORB'

    def __init__(self, app_config: "AppConfig" = None, **kwargs) -> None:
        self.app_config = app_config
        self.config = OrbConfig.from_app_config(app_config) if app_config else OrbConfig()
        
        # Logging
        self.logger = logging.getLogger(__name__)
        self._end_time = self._parse_time(app_config.end_time) if app_config else time(15, 0)

        # Components
        self.candle_manager = CandleManager()
        self.candle_aggregator = CandleAggregator(self.config.candle_granularity)
        
        # Initialize signal and trade components later when first candle is available
        self.orb_signal = None
        self.orb_trade_manager = None
        
        # Daily control
        self.current_trade_day: Optional[datetime.date] = None

    def initialize(self, historical_df: pd.DataFrame, app_config: "AppConfig") -> None:
        """Warm up strategy with historical data (no signals emitted)."""
        self.app_config = app_config
        self.config = OrbConfig.from_app_config(app_config)
        self._end_time = self._parse_time(app_config.end_time)

        # Warm up: process historical candles silently to build ORB range / indicators
        if historical_df is not None and not historical_df.empty:
            self.logger.info(f"Warming up ORB strategy with {len(historical_df)} historical records.")
            for idx, row in historical_df.iterrows():
                record = row.to_dict()
                record['timestamp'] = idx
                self._update(record, idx)
            self.logger.info("ORB warm-up complete.")

    def on_candle(self, candle: Dict[str, Any], timestamp: pd.Timestamp) -> Optional[Dict[str, Any]]:
        """Process a candle through the ORB logic. Returns signal dict or None."""
        return self._update(candle, timestamp)

    def on_tick(self, tick: Dict[str, Any], timestamp: pd.Timestamp) -> Optional[Dict[str, Any]]:
        """Process a raw tick through aggregation → ORB logic. Returns signal dict or None."""
        # Build a tick-as-candle record for the aggregator
        ltp = tick.get('ltp') or tick.get('close') or tick.get('last_price')
        if ltp is None:
            return None
        tick_candle = {
            'open': ltp,
            'high': ltp,
            'low': ltp,
            'close': ltp,
            'timestamp': timestamp,
        }
        return self._update(tick_candle, timestamp)

    def get_state(self) -> Dict[str, Any]:
        """Return current ORB indicators for charting."""
        return self.get_indicators()

    def _parse_time(self, time_str: str) -> datetime.time:
        """Parse time string in HH:MM format to datetime.time object."""
        return datetime.strptime(time_str, '%H:%M').time()
    
    def reset(self) -> None:
        """Reset daily state."""
        if self.candle_aggregator:
            self.candle_aggregator.reset()
        if self.orb_trade_manager:
            self.orb_trade_manager.reset()
        if self.orb_signal:
            self.orb_signal.range_high = None
            self.orb_signal.range_low = None
            self.orb_signal.pivot_candle = None
            self.orb_signal.pivot_direction = None
            self.orb_signal.pivot_candle_time = None
            self.orb_signal.entry_signal_data = None
            self.orb_signal.pivot_traded = False
        self.current_trade_day = None

    def _update(self, candle: Dict[str, Any], current_datetime: pd.Timestamp) -> Optional[Dict[str, Any]]:
        # Detect day change
        trade_day = current_datetime.date()
        if self.current_trade_day is None:
            self.current_trade_day = trade_day
        elif trade_day != self.current_trade_day:
            self.logger.info(f"New trading day detected: {trade_day}. Resetting ORB state.")
            self.reset()
            self.current_trade_day = trade_day
        
        # Aggregate ticks into candles
        finalized_candle = self.candle_aggregator.update(candle, current_datetime)
        if finalized_candle:
            self.candle_manager.add_candle(finalized_candle)
            
            # Initialize signal and trade components on first candle
            if self.orb_signal is None:
                self.orb_signal = ORBSignal(self.candle_manager.candles_df, self.config)
                self.orb_trade_manager = ORBTradeManager(self.config, self._end_time, self.orb_signal)
            else:
                # Update signal component with latest DataFrame
                self.orb_signal.df = self.candle_manager.candles_df
            
            return self._process_candle(finalized_candle)
        return None    

    def _process_candle(self, candle: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Process a finalized candle through pivots and trade manager."""   
        signal = self.orb_trade_manager.update_candle(candle)  
        self._process_candle_signals(candle)

        return signal

    def _process_candle_signals(self, candle: Dict[str, Any]) -> None:
        """Process trading signals for closed candle.""" 
        # Inject indicators
        try:
            candle_dt = candle['timestamp']
            indicators = self.get_indicators()
            self.candle_manager.inject_indicators(candle_dt, indicators)
        except Exception:
            pass 
    
    def get_indicators(self) -> Dict[str, Any]:
        # Gather from components
        orb_signal = self.orb_signal
        orb_trade_manager = self.orb_trade_manager
       
        return {
            'orb_time' : orb_signal.orb_end_dt,
            'pivot_time': orb_signal.pivot_candle_time,
            'pivot_high': orb_signal.pivot_high,
            'pivot_low': orb_signal.pivot_low,
            'pivot_direction': orb_signal.pivot_direction if orb_signal.pivot_candle_time else None,
            'range_high': orb_signal.range_high,
            'range_low': orb_signal.range_low,            
            'entry_taken': orb_trade_manager.in_position,  
            'daily_trade_taken': orb_trade_manager.trades_taken_today > 0, 
            'trades_taken_today': orb_trade_manager.trades_taken_today,
            'max_trades_per_day': orb_trade_manager.max_trades_per_day,
            'in_position': orb_trade_manager.in_position,
            'stop_loss': orb_trade_manager.stop_loss,
            'stop_loss_pct': orb_trade_manager.stop_loss_pct,
            'trailing_stop_pct': orb_trade_manager.trailing_stop_pct,
            'entry_price': orb_trade_manager.entry_price,
            'trailing_anchor': orb_trade_manager.trailing_anchor,
            'target_pct': orb_trade_manager.target_pct,
            'target_price': orb_trade_manager.target_price,
            'target_locked': orb_trade_manager.target_locked,
        }

    @property
    def candles_df(self) -> pd.DataFrame:
        """Access to the candles DataFrame."""
        return self.candle_manager.candles_df


# ============================================================================
# EMA Crossover Strategy
# ============================================================================

@StrategyRegistry.register
class EMAStrategy(BaseStrategy):
    """
    EMA 9/21 crossover strategy filtered by EMA 200 trend.
    - Buy:  EMA9 crosses above EMA21 AND close > EMA200
    - Sell: EMA9 crosses below EMA21 AND close < EMA200
    - SL:   0.1% from entry price
    - Trail: first step moves SL to cost (breakeven) at 0.2% profit,
             then trails by 0.1% steps thereafter.
    - Operates on 5-minute candles only.
    """

    @property
    def name(self) -> str:
        return 'EMA'

    def __init__(self, app_config: "AppConfig" = None, **kwargs) -> None:
        self.app_config = app_config
        params = app_config.strategy_params if app_config else {}
        self.fast_period = int(params.get('fast_period', 9))
        self.slow_period = int(params.get('slow_period', 21))
        self.trend_period = int(params.get('trend_period', 200))
        self.candle_granularity = str(params.get('candle_granularity', '5m'))
        self.stop_loss_pct = float(params.get('stop_loss_pct', 0.1))
        self.trailing_trigger_pct = float(params.get('trailing_trigger_pct', 0.2))
        self.trailing_step_pct = float(params.get('trailing_step_pct', 0.1))

        self.logger = logging.getLogger(__name__)
        self._end_time = self._parse_time(app_config.end_time) if app_config else time(15, 0)
        self._trade_start = self._parse_time(params.get('trade_start_time', '09:30'))
        self._trade_end = self._parse_time(params.get('trade_end_time', '13:00'))

        # Incremental EMA trackers via Indicators class
        self._fast_ema = Indicators.IncrementalEMA(self.fast_period)
        self._slow_ema = Indicators.IncrementalEMA(self.slow_period)
        self._trend_ema = Indicators.IncrementalEMA(self.trend_period)
        # Previous EMA values for crossover detection
        self.prev_fast_ema: Optional[float] = None
        self.prev_slow_ema: Optional[float] = None

        # Candle aggregator for 5-min candles (used in live tick mode)
        self.candle_aggregator = CandleAggregator(self.candle_granularity)

        # Candle buffer for chart export (list-based, converted to df on access)
        self._candle_buffer: List[Dict[str, Any]] = []

        # Position & SL tracking (strategy-level, independent of TradeManager)
        self.in_position = False
        self.position_side: Optional[str] = None   # 'long' or 'short'
        self.entry_price: Optional[float] = None
        self.stop_loss: Optional[float] = None
        self.cost_locked = False        # True once SL moved to breakeven
        self.trail_level: Optional[float] = None  # high-water (long) or low-water (short)

        # Current day tracking
        self.current_trade_day: Optional[date] = None

    @staticmethod
    def _parse_time(t_str: str) -> time:
        return datetime.strptime(t_str, '%H:%M').time()

    @property
    def candles_df(self) -> pd.DataFrame:
        """Access to the candles DataFrame for chart export."""
        if not self._candle_buffer:
            return pd.DataFrame()
        df = pd.DataFrame(self._candle_buffer).set_index('timestamp')
        return df

    def _store_candle(self, timestamp, candle, close, fast_ema, slow_ema, trend_ema):
        """Append candle to buffer for chart export."""
        row = {
            'timestamp': timestamp,
            'open': candle.get('open', close),
            'high': candle.get('high', close),
            'low': candle.get('low', close),
            'close': close,
            'volume': candle.get('volume', 0),
        }
        if fast_ema is not None:
            row[f'ema_{self.fast_period}'] = round(fast_ema, 2)
        if slow_ema is not None:
            row[f'ema_{self.slow_period}'] = round(slow_ema, 2)
        if trend_ema is not None:
            row[f'ema_{self.trend_period}'] = round(trend_ema, 2)
        self._candle_buffer.append(row)

    # ---- SL helpers --------------------------------------------------------

    def _init_sl(self, side: str, entry: float) -> None:
        """Set initial SL at 0.1% away from entry."""
        self.in_position = True
        self.position_side = side
        self.entry_price = entry
        self.cost_locked = False
        if side == 'long':
            self.stop_loss = entry * (1 - self.stop_loss_pct / 100)
            self.trail_level = entry
        else:
            self.stop_loss = entry * (1 + self.stop_loss_pct / 100)
            self.trail_level = entry

    def _update_trailing(self, candle: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Check SL hit, update trailing. Returns stop_exit signal or None."""
        if not self.in_position:
            return None

        high = candle.get('high', candle.get('close', 0))
        low = candle.get('low', candle.get('close', 0))

        if self.position_side == 'long':
            # Check SL hit
            if low <= self.stop_loss:
                self.in_position = False
                return {
                    'signal': 'sell',
                    'action': 'stop_exit',
                    'sl': self.stop_loss,
                }

            # Update high-water mark
            if high > self.trail_level:
                self.trail_level = high

            # First step: when price moves 0.2% above entry → SL to cost
            trigger = self.entry_price * (1 + self.trailing_trigger_pct / 100)
            if not self.cost_locked and self.trail_level >= trigger:
                self.stop_loss = self.entry_price  # breakeven
                self.cost_locked = True
                self.logger.info(f"TRAIL: SL moved to cost {self.entry_price}")

            # Subsequent steps: for every additional 0.1% above cost, ratchet SL up
            if self.cost_locked:
                step_size = self.entry_price * self.trailing_step_pct / 100
                steps_above = (self.trail_level - self.entry_price) / step_size if step_size else 0
                if steps_above >= 1:
                    # SL = entry + (full_steps - 1) * step  (always one step behind)
                    new_sl = self.entry_price + (int(steps_above) - 1) * step_size
                    if new_sl > self.stop_loss:
                        self.stop_loss = new_sl
                        self.logger.info(f"TRAIL: SL ratcheted to {self.stop_loss:.2f}")

            # Re-check after trail adjustment
            if low <= self.stop_loss:
                self.in_position = False
                return {
                    'signal': 'sell',
                    'action': 'stop_exit',
                    'sl': self.stop_loss,
                }

        else:  # short
            # Check SL hit
            if high >= self.stop_loss:
                self.in_position = False
                return {
                    'signal': 'buy',
                    'action': 'stop_exit',
                    'sl': self.stop_loss,
                }

            # Update low-water mark
            if low < self.trail_level:
                self.trail_level = low

            # First step: when price moves 0.2% below entry → SL to cost
            trigger = self.entry_price * (1 - self.trailing_trigger_pct / 100)
            if not self.cost_locked and self.trail_level <= trigger:
                self.stop_loss = self.entry_price  # breakeven
                self.cost_locked = True
                self.logger.info(f"TRAIL: SL moved to cost {self.entry_price}")

            # Subsequent steps: for every additional 0.1% below cost, ratchet SL down
            if self.cost_locked:
                step_size = self.entry_price * self.trailing_step_pct / 100
                steps_below = (self.entry_price - self.trail_level) / step_size if step_size else 0
                if steps_below >= 1:
                    new_sl = self.entry_price - (int(steps_below) - 1) * step_size
                    if new_sl < self.stop_loss:
                        self.stop_loss = new_sl
                        self.logger.info(f"TRAIL: SL ratcheted to {self.stop_loss:.2f}")

            # Re-check after trail adjustment
            if high >= self.stop_loss:
                self.in_position = False
                return {
                    'signal': 'buy',
                    'action': 'stop_exit',
                    'sl': self.stop_loss,
                }

        return None

    def _close_position(self) -> None:
        """Clear position state."""
        self.in_position = False
        self.position_side = None
        self.entry_price = None
        self.stop_loss = None
        self.cost_locked = False
        self.trail_level = None

    # ---- BaseStrategy interface --------------------------------------------

    def initialize(self, historical_df: pd.DataFrame, app_config: "AppConfig") -> None:
        self.app_config = app_config
        params = app_config.strategy_params if app_config else {}
        self.fast_period = int(params.get('fast_period', 9))
        self.slow_period = int(params.get('slow_period', 21))
        self.trend_period = int(params.get('trend_period', 200))
        self.stop_loss_pct = float(params.get('stop_loss_pct', 0.1))
        self.trailing_trigger_pct = float(params.get('trailing_trigger_pct', 0.2))
        self.trailing_step_pct = float(params.get('trailing_step_pct', 0.1))
        self._end_time = self._parse_time(app_config.end_time)
        self._trade_start = self._parse_time(params.get('trade_start_time', '09:30'))
        self._trade_end = self._parse_time(params.get('trade_end_time', '13:00'))

        # Re-initialize incremental EMA trackers for new params
        self._fast_ema = Indicators.IncrementalEMA(self.fast_period)
        self._slow_ema = Indicators.IncrementalEMA(self.slow_period)
        self._trend_ema = Indicators.IncrementalEMA(self.trend_period)

        if historical_df is not None and not historical_df.empty:
            self.logger.info(f"EMAStrategy warm-up with {len(historical_df)} records.")
            closes = historical_df['close'].tolist()
            # Feed all but last close to build EMA state
            for c in closes[:-1]:
                self._fast_ema.update(c)
                self._slow_ema.update(c)
                self._trend_ema.update(c)
            # Store previous EMAs for crossover detection
            self.prev_fast_ema = self._fast_ema.value
            self.prev_slow_ema = self._slow_ema.value
            # Feed the last close
            if closes:
                self._fast_ema.update(closes[-1])
                self._slow_ema.update(closes[-1])
                self._trend_ema.update(closes[-1])
            self.logger.info("EMAStrategy warm-up complete.")

    def on_candle(self, candle: Dict[str, Any], timestamp: pd.Timestamp) -> Optional[Dict[str, Any]]:
        """Process incoming 1-min candle: aggregate to target timeframe, then run EMA logic."""
        close = candle.get('close') or candle.get('ltp')
        if close is None:
            return None

        # Day reset
        trade_day = timestamp.date() if hasattr(timestamp, 'date') else None
        if trade_day and trade_day != self.current_trade_day:
            self.current_trade_day = trade_day
            if self.in_position:
                self._close_position()

        # ---- Aggregate 1-min candles into target timeframe (e.g. 5m) ----
        finalized = self.candle_aggregator.update(candle, timestamp)
        if finalized is None:
            return None  # Still accumulating — no signal yet

        # From here, work with the finalized aggregated candle
        agg_close = finalized.get('close', close)

        # EOD auto-exit (only on finalized candle)
        if timestamp.time() >= self._end_time:
            if self.in_position:
                side = self.position_side
                self._close_position()
                return {'signal': 'sell' if side == 'long' else 'buy', 'action': 'eod_exit'}
            return None

        # ---- Check SL / trailing on finalized candle ----
        sl_signal = self._update_trailing(finalized)
        if sl_signal:
            self._close_position()
            return sl_signal
        agg_ts = finalized.get('timestamp', timestamp)

        # ---- Compute EMAs (incremental O(1)) ----
        fast_ema = self._fast_ema.update(float(agg_close))
        slow_ema = self._slow_ema.update(float(agg_close))
        trend_ema = self._trend_ema.update(float(agg_close))

        if fast_ema is None or slow_ema is None or trend_ema is None:
            if fast_ema is not None and slow_ema is not None:
                self.prev_fast_ema = fast_ema
                self.prev_slow_ema = slow_ema
            self._store_candle(agg_ts, finalized, agg_close, fast_ema, slow_ema, trend_ema)
            return None

        signal = None

        # ---- Crossover detection (only within trade window) ----
        candle_time = agg_ts.time() if hasattr(agg_ts, 'time') else timestamp.time()
        in_entry_window = self._trade_start <= candle_time < self._trade_end

        if self.prev_fast_ema is not None and self.prev_slow_ema is not None:
            bullish_cross = self.prev_fast_ema <= self.prev_slow_ema and fast_ema > slow_ema
            bearish_cross = self.prev_fast_ema >= self.prev_slow_ema and fast_ema < slow_ema

            if in_entry_window and bullish_cross and agg_close > trend_ema:
                if self.in_position and self.position_side == 'short':
                    self._close_position()
                signal = {
                    'signal': 'buy',
                    'action': 'entry',
                    'entry_price': agg_close,
                    'fast_ema': round(fast_ema, 2),
                    'slow_ema': round(slow_ema, 2),
                    'trend_ema': round(trend_ema, 2),
                }
                self._init_sl('long', agg_close)
                self.logger.info(f"BUY: EMA{self.fast_period}({fast_ema:.2f}) > EMA{self.slow_period}({slow_ema:.2f}), close({agg_close}) > EMA{self.trend_period}({trend_ema:.2f}), SL={self.stop_loss:.2f}")

            elif in_entry_window and bearish_cross and agg_close < trend_ema:
                if self.in_position and self.position_side == 'long':
                    self._close_position()
                signal = {
                    'signal': 'sell',
                    'action': 'entry',
                    'entry_price': agg_close,
                    'fast_ema': round(fast_ema, 2),
                    'slow_ema': round(slow_ema, 2),
                    'trend_ema': round(trend_ema, 2),
                }
                self._init_sl('short', agg_close)
                self.logger.info(f"SELL: EMA{self.fast_period}({fast_ema:.2f}) < EMA{self.slow_period}({slow_ema:.2f}), close({agg_close}) < EMA{self.trend_period}({trend_ema:.2f}), SL={self.stop_loss:.2f}")

        # Update previous EMAs
        self.prev_fast_ema = fast_ema
        self.prev_slow_ema = slow_ema

        # Store candle + EMAs for chart export
        self._store_candle(agg_ts, finalized, agg_close, fast_ema, slow_ema, trend_ema)

        return signal

    def on_tick(self, tick: Dict[str, Any], timestamp: pd.Timestamp) -> Optional[Dict[str, Any]]:
        ltp = tick.get('ltp') or tick.get('close') or tick.get('last_price')
        if ltp is None:
            return None
        tick_candle = {
            'open': ltp, 'high': ltp, 'low': ltp, 'close': ltp,
            'timestamp': timestamp, 'ltp': ltp
        }
        # on_candle handles aggregation internally
        return self.on_candle(tick_candle, timestamp)

    def get_state(self) -> Dict[str, Any]:
        return {
            'fast_ema': self.prev_fast_ema,
            'slow_ema': self.prev_slow_ema,
            'trend_ema': self._trend_ema.value,
            'candle_count': len(self._candle_buffer),
            'in_position': self.in_position,
            'position_side': self.position_side,
            'stop_loss': self.stop_loss,
            'cost_locked': self.cost_locked,
        }

    def reset(self) -> None:
        self._candle_buffer.clear()
        self._fast_ema.reset()
        self._slow_ema.reset()
        self._trend_ema.reset()
        self.prev_fast_ema = None
        self.prev_slow_ema = None
        self.current_trade_day = None
        self._close_position()


@StrategyRegistry.register
class SupertrendRSIStrategy(BaseStrategy):
    """
    Supertrend + RSI Confirmation Strategy
    
    Entry Rules:
    - BUY:  Supertrend changes from bearish to bullish (trend flips to green)
            AND RSI crosses above oversold threshold (default 40)
    - SELL: Supertrend changes from bullish to bearish (trend flips to red)
            AND RSI crosses below overbought threshold (default 60)
    
    Exit Rules:
    - Opposite Supertrend signal
    - Stop loss hit (ATR-based or percentage-based)
    - EOD auto-exit
    
    Indicators:
    - Supertrend: ATR-based trend following indicator
    - RSI: Relative Strength Index for momentum confirmation
    """

    @property
    def name(self) -> str:
        return 'SUPERTREND_RSI'

    def __init__(self, app_config: "AppConfig" = None, **kwargs) -> None:
        self.app_config = app_config
        params = app_config.strategy_params if app_config else {}
        
        # Supertrend parameters
        self.st_period = int(params.get('st_period', 10))
        self.st_multiplier = float(params.get('st_multiplier', 3.0))
        
        # RSI parameters
        self.rsi_period = int(params.get('rsi_period', 14))
        self.rsi_oversold = float(params.get('rsi_oversold', 40))
        self.rsi_overbought = float(params.get('rsi_overbought', 60))
        
        # Candle settings
        self.candle_granularity = str(params.get('candle_granularity', '5m'))
        
        # Risk management
        self.stop_loss_atr_mult = float(params.get('stop_loss_atr_mult', 1.5))
        self.stop_loss_pct = float(params.get('stop_loss_pct', 1.0))  # Fallback if ATR not ready
        self.use_trailing_stop = bool(params.get('use_trailing_stop', True))
        self.trailing_atr_mult = float(params.get('trailing_atr_mult', 2.0))
        
        # Time windows
        self.logger = logging.getLogger(__name__)
        self._end_time = self._parse_time(app_config.end_time) if app_config else time(15, 0)
        self._trade_start = self._parse_time(params.get('trade_start_time', '09:30'))
        self._trade_end = self._parse_time(params.get('trade_end_time', '14:30'))
        
        # Candle aggregator for target timeframe
        self.candle_aggregator = CandleAggregator(self.candle_granularity)
        
        # Candle buffer for chart export
        self._candle_buffer: List[Dict[str, Any]] = []
        
        # Incremental indicator trackers via Indicators class
        self._atr = Indicators.IncrementalATR(self.st_period)
        self._rsi = Indicators.IncrementalRSI(self.rsi_period)
        self._supertrend_tracker = Indicators.IncrementalSupertrend(self.st_multiplier)
        self._prev_close: Optional[float] = None
        
        # Previous values for signal detection
        self._prev_supertrend_direction: Optional[int] = None
        self._prev_rsi: Optional[float] = None
        
        # Position tracking
        self.in_position = False
        self.position_side: Optional[str] = None  # 'long' or 'short'
        self.entry_price: Optional[float] = None
        self.stop_loss: Optional[float] = None
        self.highest_price: Optional[float] = None  # For trailing stop
        self.lowest_price: Optional[float] = None   # For trailing stop
        
        # Day tracking
        self.current_trade_day: Optional[date] = None

    @staticmethod
    def _parse_time(t_str: str) -> time:
        return datetime.strptime(t_str, '%H:%M').time()

    @property
    def candles_df(self) -> pd.DataFrame:
        """Access to candles DataFrame for chart export."""
        if not self._candle_buffer:
            return pd.DataFrame()
        return pd.DataFrame(self._candle_buffer).set_index('timestamp')

    def _close_position(self) -> None:
        """Clear position state."""
        self.in_position = False
        self.position_side = None
        self.entry_price = None
        self.stop_loss = None
        self.highest_price = None
        self.lowest_price = None

    # Indicator updates delegated to Indicators incremental trackers

    def _init_stop_loss(self, side: str, entry: float, atr: Optional[float]) -> None:
        """Initialize stop loss and position tracking."""
        self.in_position = True
        self.position_side = side
        self.entry_price = entry
        self.highest_price = entry
        self.lowest_price = entry
        
        # Set stop loss
        if atr and atr > 0:
            # ATR-based stop loss
            if side == 'long':
                self.stop_loss = entry - (self.stop_loss_atr_mult * atr)
            else:
                self.stop_loss = entry + (self.stop_loss_atr_mult * atr)
        else:
            # Percentage-based fallback
            if side == 'long':
                self.stop_loss = entry * (1 - self.stop_loss_pct / 100)
            else:
                self.stop_loss = entry * (1 + self.stop_loss_pct / 100)
        
        self.logger.info(f"Position opened: {side.upper()} @ {entry:.2f}, SL: {self.stop_loss:.2f}")

    def _update_trailing_stop(self, high: float, low: float, close: float, atr: Optional[float]) -> Optional[Dict[str, Any]]:
        """Update trailing stop loss and check for stop hit."""
        if not self.in_position:
            return None
        
        # Update high/low tracking
        if high > self.highest_price:
            self.highest_price = high
        if low < self.lowest_price:
            self.lowest_price = low
        
        # Check stop loss hit
        if self.position_side == 'long':
            if low <= self.stop_loss:
                self.logger.info(f"LONG STOP HIT: {low:.2f} <= {self.stop_loss:.2f}")
                self._close_position()
                return {'signal': 'sell', 'action': 'stop_exit', 'sl': self.stop_loss}
            
            # Update trailing stop
            if self.use_trailing_stop and atr:
                new_sl = self.highest_price - (self.trailing_atr_mult * atr)
                if new_sl > self.stop_loss:
                    self.stop_loss = new_sl
                    self.logger.info(f"TRAIL UP: SL updated to {self.stop_loss:.2f}")
        else:  # short
            if high >= self.stop_loss:
                self.logger.info(f"SHORT STOP HIT: {high:.2f} >= {self.stop_loss:.2f}")
                self._close_position()
                return {'signal': 'buy', 'action': 'stop_exit', 'sl': self.stop_loss}
            
            # Update trailing stop
            if self.use_trailing_stop and atr:
                new_sl = self.lowest_price + (self.trailing_atr_mult * atr)
                if new_sl < self.stop_loss:
                    self.stop_loss = new_sl
                    self.logger.info(f"TRAIL DOWN: SL updated to {self.stop_loss:.2f}")
        
        return None

    def _store_candle(self, timestamp, candle, close, atr, rsi, supertrend, st_dir):
        """Append candle and indicators to buffer for chart export."""
        row = {
            'timestamp': timestamp,
            'open': candle.get('open', close),
            'high': candle.get('high', close),
            'low': candle.get('low', close),
            'close': close,
            'volume': candle.get('volume', 0),
        }
        if atr is not None:
            row['atr'] = round(atr, 2)
        if rsi is not None:
            row['rsi'] = round(rsi, 2)
        if supertrend is not None:
            row['supertrend'] = round(supertrend, 2)
        if st_dir is not None:
            row['st_direction'] = st_dir
        self._candle_buffer.append(row)

    def initialize(self, historical_df: pd.DataFrame, app_config: "AppConfig") -> None:
        """Warm up indicators with historical data aggregated to target timeframe."""
        if historical_df is None or historical_df.empty:
            self.logger.warning("No historical data for warm-up")
            return
        
        self.logger.info(f"Warming up SupertrendRSI strategy with {len(historical_df)} raw candles")
        
        # Aggregate 1-min raw data into target timeframe (e.g. 5m) before warm-up
        # so ATR/Supertrend bands match the scale used during on_candle processing
        warmup_agg = CandleAggregator(self.candle_granularity)
        agg_candles = []
        for idx, row in historical_df.iterrows():
            ts = row.get('timestamp', idx)
            if not isinstance(ts, pd.Timestamp):
                ts = pd.to_datetime(ts)
            candle_dict = {
                'open': row.get('open', row.get('close', 0)),
                'high': row.get('high', row.get('close', 0)),
                'low': row.get('low', row.get('close', 0)),
                'close': row.get('close', row.get('ltp', 0)),
                'volume': row.get('volume', 0),
            }
            finalized = warmup_agg.update(candle_dict, ts)
            if finalized is not None:
                agg_candles.append(finalized)
        # Finalize last partial candle
        last = warmup_agg.finalize_current()
        if last is not None:
            agg_candles.append(last)
        
        self.logger.info(f"Aggregated to {len(agg_candles)} {self.candle_granularity} candles for warm-up")
        
        prev_close = None
        for c in agg_candles:
            high = c.get('high', c.get('close', 0))
            low = c.get('low', c.get('close', 0))
            close = c.get('close', 0)
            
            if prev_close is not None:
                atr = self._atr.update(high, low, prev_close)
            else:
                atr = None
            
            rsi = self._rsi.update(close)
            supertrend = self._supertrend_tracker.update(high, low, close, atr)
            
            if supertrend is not None:
                self._prev_supertrend_direction = self._supertrend_tracker.direction
            if rsi is not None:
                self._prev_rsi = rsi
            
            prev_close = close
        
        atr_str = f"{self._atr.value:.2f}" if self._atr.value else "N/A"
        rsi_str = f"{self._rsi.value:.2f}" if self._rsi.value else "N/A"
        self.logger.info(f"Warm-up complete: ATR={atr_str}, RSI={rsi_str}, ST_DIR={self._supertrend_tracker.direction}")

    def on_candle(self, candle: Dict[str, Any], timestamp: pd.Timestamp) -> Optional[Dict[str, Any]]:
        """Process incoming candle and generate trading signals."""
        close = candle.get('close') or candle.get('ltp')
        if close is None:
            return None
        
        high = candle.get('high', close)
        low = candle.get('low', close)
        
        # Day reset
        trade_day = timestamp.date() if hasattr(timestamp, 'date') else None
        if trade_day and trade_day != self.current_trade_day:
            self.current_trade_day = trade_day
            if self.in_position:
                self._close_position()
        
        # Aggregate to target timeframe
        finalized = self.candle_aggregator.update(candle, timestamp)
        if finalized is None:
            return None
        
        agg_close = finalized.get('close', close)
        agg_high = finalized.get('high', high)
        agg_low = finalized.get('low', low)
        agg_ts = finalized.get('timestamp', timestamp)
        
        # EOD auto-exit
        if timestamp.time() >= self._end_time:
            if self.in_position:
                side = self.position_side
                self._close_position()
                return {'signal': 'sell' if side == 'long' else 'buy', 'action': 'eod_exit'}
            return None
        
        # Get previous close for ATR calculation
        prev_close = self._candle_buffer[-1]['close'] if self._candle_buffer else agg_close
        
        # Update indicators
        atr = self._atr.update(agg_high, agg_low, prev_close)
        rsi = self._rsi.update(agg_close)
        supertrend = self._supertrend_tracker.update(agg_high, agg_low, agg_close, atr)
        
        # Check trailing stop
        stop_signal = self._update_trailing_stop(agg_high, agg_low, agg_close, atr)
        if stop_signal:
            self._store_candle(agg_ts, finalized, agg_close, atr, rsi, supertrend, self._supertrend_tracker.direction)
            return stop_signal
        
        # Store candle
        self._store_candle(agg_ts, finalized, agg_close, atr, rsi, supertrend, self._supertrend_tracker.direction)
        
        # Check if indicators are ready
        if supertrend is None or rsi is None:
            if rsi is not None:
                self._prev_rsi = rsi
            if self._supertrend_tracker.direction is not None:
                self._prev_supertrend_direction = self._supertrend_tracker.direction
            return None
        
        signal = None
        candle_time = agg_ts.time() if hasattr(agg_ts, 'time') else timestamp.time()
        in_entry_window = self._trade_start <= candle_time < self._trade_end
        
        # Detect Supertrend direction change
        st_dir = self._supertrend_tracker.direction
        st_changed_bullish = (self._prev_supertrend_direction == -1 and st_dir == 1)
        st_changed_bearish = (self._prev_supertrend_direction == 1 and st_dir == -1)
        
        # Detect RSI threshold crossings
        rsi_crosses_above_oversold = (self._prev_rsi is not None and 
                                       self._prev_rsi <= self.rsi_oversold and 
                                       rsi > self.rsi_oversold)
        rsi_crosses_below_overbought = (self._prev_rsi is not None and 
                                         self._prev_rsi >= self.rsi_overbought and 
                                         rsi < self.rsi_overbought)
        
        # Alternative: use current RSI levels (less strict)
        rsi_bullish = rsi > self.rsi_oversold
        rsi_bearish = rsi < self.rsi_overbought
        
        if in_entry_window:
            # BUY Signal: Supertrend flips bullish AND RSI confirms
            if st_changed_bullish and (rsi_crosses_above_oversold or rsi_bullish):
                if self.in_position and self.position_side == 'short':
                    self._close_position()
                
                signal = {
                    'signal': 'buy',
                    'action': 'entry',
                    'entry_price': agg_close,
                    'supertrend': round(supertrend, 2),
                    'rsi': round(rsi, 2),
                    'atr': round(atr, 2) if atr else None,
                }
                self._init_stop_loss('long', agg_close, atr)
                self.logger.info(f"BUY SIGNAL: ST bullish, RSI={rsi:.2f}, Entry={agg_close:.2f}, SL={self.stop_loss:.2f}")
            
            # SELL Signal: Supertrend flips bearish AND RSI confirms
            elif st_changed_bearish and (rsi_crosses_below_overbought or rsi_bearish):
                if self.in_position and self.position_side == 'long':
                    self._close_position()
                
                signal = {
                    'signal': 'sell',
                    'action': 'entry',
                    'entry_price': agg_close,
                    'supertrend': round(supertrend, 2),
                    'rsi': round(rsi, 2),
                    'atr': round(atr, 2) if atr else None,
                }
                self._init_stop_loss('short', agg_close, atr)
                self.logger.info(f"SELL SIGNAL: ST bearish, RSI={rsi:.2f}, Entry={agg_close:.2f}, SL={self.stop_loss:.2f}")
        
        # Exit on opposite Supertrend signal (even outside entry window)
        if self.in_position:
            if self.position_side == 'long' and st_changed_bearish:
                self._close_position()
                signal = {
                    'signal': 'sell',
                    'action': 'supertrend_exit',
                    'exit_price': agg_close,
                    'supertrend': round(supertrend, 2),
                    'rsi': round(rsi, 2),
                }
                self.logger.info(f"EXIT LONG: ST turned bearish @ {agg_close:.2f}")
            elif self.position_side == 'short' and st_changed_bullish:
                self._close_position()
                signal = {
                    'signal': 'buy',
                    'action': 'supertrend_exit',
                    'exit_price': agg_close,
                    'supertrend': round(supertrend, 2),
                    'rsi': round(rsi, 2),
                }
                self.logger.info(f"EXIT SHORT: ST turned bullish @ {agg_close:.2f}")
        
        # Update previous values
        self._prev_rsi = rsi
        self._prev_supertrend_direction = self._supertrend_tracker.direction
        
        return signal

    def on_tick(self, tick: Dict[str, Any], timestamp: pd.Timestamp) -> Optional[Dict[str, Any]]:
        """Process live tick by converting to candle format."""
        ltp = tick.get('ltp') or tick.get('close') or tick.get('last_price')
        if ltp is None:
            return None
        
        tick_candle = {
            'open': ltp,
            'high': ltp,
            'low': ltp,
            'close': ltp,
            'timestamp': timestamp,
            'ltp': ltp,
            'volume': tick.get('volume', 0)
        }
        return self.on_candle(tick_candle, timestamp)

    def get_state(self) -> Dict[str, Any]:
        """Return current strategy state for monitoring."""
        st_dir = self._supertrend_tracker.direction
        return {
            'atr': self._atr.value,
            'rsi': self._rsi.value,
            'supertrend': self._supertrend_tracker.value,
            'st_direction': 'bullish' if st_dir == 1 else 'bearish' if st_dir == -1 else 'unknown',
            'in_position': self.in_position,
            'position_side': self.position_side,
            'entry_price': self.entry_price,
            'stop_loss': self.stop_loss,
            'candle_count': len(self._candle_buffer),
        }

    def reset(self) -> None:
        """Reset strategy state."""
        self._candle_buffer.clear()
        self._atr.reset()
        self._rsi.reset()
        self._supertrend_tracker.reset()
        self._prev_close = None
        self._prev_supertrend_direction = None
        self._prev_rsi = None
        self.current_trade_day = None
        self._close_position()


# Utils module initialization

def _convert_value(value_str: Optional[str]) -> Any:
    """Convert XML text to int/float/bool/None or leave as string."""
    if value_str is None:
        return None
    value_str = value_str.strip()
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

@dataclass
class AppConfig:
    db_dir: Optional[str] = None
    db_file: Optional[str] = None
    symbol: Optional[str] = None
    underlying: Optional[str] = None
    segment: Optional[str] = None
    instrument_type: Optional[str] = None
    exchange: Optional[str] = None
    strategy_type: str = 'ema'
    strategy_params: Dict[str, Any] = field(default_factory=dict)
    data_mode: str = 'historical'
    initialization_periods: int = 50
    live: bool = False
    trades_csv: str = 'trading_journal.csv'
    expiry_index: int = 0
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    start_time: str = "09:15"
    end_time: str = "15:00"
    use_multi_db: bool = False
    preprocessing_days: int = 3
    export_csv: Optional[str] = None
    pl_percent: float = 0.5
    candle_freq: str = '1min'
    tv_autoupdate: bool = False
    tv_update_every: int = 5
    tv_refresh_seconds: int = 0
    tv_auto_open: bool = False
    tv_pl_padding: int = 2
    tv_pl_multiline: bool = False
    tv_pl_color_scale: bool = True
    show_pl_line: bool = True
    pl_line_hover_only: bool = False
    tv_volume_ratio: float = 0.25
    tv_pl_separate_panel: bool = False
    volume_mode: str = 'tick_count'
    chart_library: Optional[str] = None
    additional_indicators: Optional[List[Dict[str, Any]]] = None

    @classmethod
    def from_xml(cls, xml_path: str = "config.xml") -> "AppConfig":
        tree = ET.parse(xml_path)
        root = tree.getroot()
        config_dict: Dict[str, Any] = {}

        for elem in root:
            if elem.tag == 'strategy':
                for subelem in elem:
                    if subelem.tag == 'strategy_name':
                        config_dict['strategy_type'] = _convert_value(subelem.text)
                    elif subelem.tag == 'strategy_params':
                        strategy_params: Dict[str, Any] = {}
                        for param in subelem:
                            if param.tag == 'additional_indicators':
                                indicators: List[Dict[str, Any]] = []
                                for ind_elem in param:
                                    if ind_elem.tag in ('indicator', 'multi_indicator'):
                                        ind_dict: Dict[str, Any] = {'type': ind_elem.tag, 'name': None, 'params': {}}
                                        for sub in ind_elem:
                                            if sub.tag == 'name':
                                                ind_dict['name'] = _convert_value(sub.text)
                                            elif sub.tag == 'params':
                                                params: List[Dict[str, Any]] = []
                                                for p in sub:
                                                    if p.tag == 'param':
                                                        param_dict: Dict[str, Any] = {}
                                                        for subp in p:
                                                            param_dict[subp.tag] = _convert_value(subp.text)
                                                        params.append(param_dict)
                                                ind_dict['params'] = params
                                        indicators.append(ind_dict)
                                strategy_params['additional_indicators'] = indicators
                            else:
                                strategy_params[param.tag] = _convert_value(param.text)
                        config_dict['strategy_params'] = strategy_params
            else:
                config_dict[elem.tag] = _convert_value(elem.text)

        if 'strategy_params' in config_dict and 'additional_indicators' in config_dict['strategy_params']:
            config_dict['additional_indicators'] = config_dict['strategy_params']['additional_indicators']

        symbol = config_dict.get('symbol')
        if symbol:
            if 'trades_csv' in config_dict:
                config_dict['trades_csv'] = config_dict['trades_csv'].replace('SYMBOL', symbol)
            if 'export_csv' in config_dict:
                config_dict['export_csv'] = config_dict['export_csv'].replace('SYMBOL', symbol)

        known = {f.name for f in fields(cls)}
        config_dict = {k: v for k, v in config_dict.items() if k in known}

        return cls(**config_dict)

    @classmethod
    def from_dict(cls, config_dict: Dict[str, Any]) -> "AppConfig":
        """Construct AppConfig directly from a dictionary."""
        # copy to avoid mutating caller
        data = dict(config_dict)
        symbol = data.get('symbol')
        if symbol:
            if 'trades_csv' in data:
                data['trades_csv'] = data['trades_csv'].replace('SYMBOL', symbol)
            if 'export_csv' in data:
                data['export_csv'] = data['export_csv'].replace('SYMBOL', symbol)
        return cls(**data)

    @classmethod
    def from_json(cls, json_path: str) -> "AppConfig":
        with open(json_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        return cls.from_dict(data)

    @classmethod
    def from_yaml(cls, yaml_path: str) -> "AppConfig":
        if yaml is None:
            raise RuntimeError("PyYAML is required to load YAML configuration")
        with open(yaml_path, 'r', encoding='utf-8') as f:
            data = yaml.safe_load(f)
        return cls.from_dict(data)

class DataManager:
    def __init__(self, symbol, db_dir, db_file, multi=False):
        self.multi = multi
        self.symbol = symbol
        self.db_dir = db_dir
        self.db_file = db_file
        
        if self.multi and self.symbol:
            self.db_files = [f for f in os.listdir(self.db_dir) if f.endswith('.db') and self.symbol.lower() in f.lower()]
        else:
            self.db_files = [self.db_file] if self.db_file else []
        
        self.managers = []
        for db_f in self.db_files:
            db_path = os.path.join(self.db_dir, db_f)
            self.managers.append({
                'option': OptionChainManager(db_f, db_path),
                'history': HistoryDataManager(db_f, db_path)
            })
    
    # returns a dataframe with live stock data
    def get_live_stock_data(self, symbol):
        dfs = []
        for m in self.managers:
            df = m['history'].sql.get_live_data(symbol)
            if not df.empty:
                dfs.append(df)
        return pd.concat(dfs, ignore_index=True) if dfs else pd.DataFrame()
    
    def get_live_option_chain(self, symbol, expiry_index):
        if self.managers:
            m = self.managers[0]
            expiry = m['option'].get_expiry_by_index(symbol, expiry_index)
            return m['option'].get_live_option_chain_by_expiry(expiry[1] if expiry else None)
        return None
    
    # returns a dataframe with historical data
    def get_historical_data(self, symbol, start_date, end_date):
        dfs = []
        for m in self.managers:
            df = m['history'].get_historical_data(symbol, start_date, end_date)
            if not df.empty:
                dfs.append(df)
        combined = pd.concat(dfs, ignore_index=True) if dfs else pd.DataFrame()
        if not combined.empty:
            combined = combined.sort_values('timestamp').drop_duplicates(subset='timestamp')
        return combined
    
    def prepare_data_for_strategy(self, islive: bool = False):
        # Placeholder for any data preprocessing steps needed before feeding into strategy
        df = self.get_live_stock_data(self.symbol) if islive else self.get_historical_data(self.symbol, None, None)
        return df

class MultiSymbolChart:
    """
    Consolidates multiple symbol charts into a single interactive viewer.
    Allows switching between symbols via dropdown.
    """
    _server_thread = None

    def _start_server(self):
        if MultiSymbolChart._server_thread is not None:
            return
        def run_server():
            port = 8000
            os.chdir(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
            handler = http.server.SimpleHTTPRequestHandler
            with socketserver.TCPServer(("", port), handler) as httpd:
                print(f"Serving HTTP on port {port}")
                httpd.serve_forever()
        MultiSymbolChart._server_thread = threading.Thread(target=run_server, daemon=True)
        MultiSymbolChart._server_thread.start()
    
    def __init__(self, cfg):
        self.cfg = cfg
        self.symbols_data = {}
        
    def add_symbol_data(self, symbol, candles_df, completed_trades, indicators_data):
        """
        Add data for a single symbol to be included in the multi-symbol chart
        
        Args:
            symbol: Symbol name
            candles_df: DataFrame with OHLCV data
            completed_trades: List of completed trade dictionaries
            indicators_data: List of indicator dictionaries with name, color, data
        """
        try:
            df = candles_df.copy()
            
            # Ensure index is timezone-aware datetime
            if not isinstance(df.index, pd.DatetimeIndex):
                df.index = pd.to_datetime(df.index)
            if df.index.tz is None:
                df.index = df.index.tz_localize('UTC')
            else:
                df.index = df.index.tz_convert('UTC')
            
            # Prepare candles JSON
            candles_json = []
            for ts, row in df.iterrows():
                try:
                    candles_json.append({
                        'time': int(ts.timestamp()),
                        'open': float(row['open']),
                        'high': float(row['high']),
                        'low': float(row['low']),
                        'close': float(row['close']),
                        'volume': int(row.get('volume', 0))
                    })
                except Exception:
                    continue
            
            candles_json.sort(key=lambda x: x['time'])
            
            # Prepare indicators
            indicators = []
            for ind in indicators_data:
                indicators.append({
                    'name': ind['name'],
                    'color': ind['color'],
                    'lineWidth': ind.get('lineWidth', 1),
                    'data': ind['data']
                })
            
            # Prepare trades
            trades_list = []
            _ist = timezone(timedelta(hours=5, minutes=30))
            if completed_trades:
                for trade in completed_trades:
                    trade_copy = trade.copy()
                    # Convert timestamps to IST strings
                    for dt_key in ('entry_datetime', 'exit_datetime'):
                        if trade_copy.get(dt_key) and not isinstance(trade_copy[dt_key], str):
                            ts = pd.to_datetime(trade_copy[dt_key])
                            if ts.tzinfo is not None:
                                ts = ts.tz_convert(_ist)
                            trade_copy[dt_key] = ts.strftime('%Y-%m-%d %H:%M:%S')
                    trades_list.append(trade_copy)
            
            self.symbols_data[symbol] = {
                'candles': candles_json,
                'indicators': indicators,
                'trades': trades_list,
                'df': df  # Keep for marker/pl calculation
            }
            
            return True
            
        except Exception as e:
            print(f"Error adding symbol {symbol} to multi-symbol chart: {e}")
            return False
    
    def _load_template(self):
        """Load the multi-symbol chart template"""
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        template_path = os.path.join(base_dir, 'templates', 'multi_symbol_chart_template.html')
        
        if os.path.exists(template_path):
            with open(template_path, 'r', encoding='utf-8') as f:
                return f.read()
        else:
            # Return embedded template if file doesn't exist
            return self._get_embedded_template()
    
    def export_chart(self, output_filename='multi_symbol_chart.html'):
        """
        Generate the consolidated multi-symbol HTML chart
        
        Args:
            output_filename: Name of the output HTML file
            
        Returns:
            Path to the generated HTML file
        """
        if not self.symbols_data:
            print("No symbols data to export")
            return None
        
        try:
            output_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'output')
            os.makedirs(output_dir, exist_ok=True)
            
            # Prepare the data structure for all symbols
            all_symbols_data = {}
            for symbol, data in self.symbols_data.items():
                all_symbols_data[symbol] = {
                    'candles': data['candles'],
                    'indicators': data['indicators'],
                    'trades': data['trades']
                }
            
            # Load template
            html_template = self._load_template()
            
            # Replace placeholders
            html_template = html_template.replace(
                '__ALL_SYMBOLS_DATA__',
                json.dumps(all_symbols_data, indent=2)
            )
            
            # Write file
            output_path = os.path.join(output_dir, output_filename)
            with open(output_path, 'w', encoding='utf-8') as f:
                f.write(html_template)
            
            print(f"Multi-symbol chart exported to: {output_path}")
            
            # Auto-open if configured
            if getattr(self.cfg, 'tv_auto_open', False):
                try:
                    self._start_server()
                    relative_path = os.path.relpath(output_path, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
                    url = f"http://localhost:8000/{relative_path.replace(os.sep, '/')}"
                    print(f"Opening browser with URL: {url}")
                    subprocess.run(f'"$BROWSER" "{url}"', shell=True, check=False)
                except Exception as e:
                    print(f"Could not auto-open browser: {e}")
            
            return output_path
            
        except Exception as e:
            print(f"Error exporting multi-symbol chart: {e}")
            traceback.print_exc()
            return None
    
    def _get_embedded_template(self):
        """Returns embedded HTML template if file doesn't exist"""
        return '''<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8" />
    <title>Multi-Symbol Chart Viewer</title>
    <script src="https://unpkg.com/lightweight-charts@4.1.0/dist/lightweight-charts.standalone.production.js"></script>
    <style>
        body, html {
            margin: 0;
            padding: 0;
            background: #0d1117;
            color: #ddd;
            font-family: Inter, Arial;
            height: 100vh;
            display: flex;
            flex-direction: column;
        }
        #wrap {
            flex: 1;
            display: flex;
            flex-direction: column;
        }
        #chart {
            flex: 1;
            position: relative;
        }
        #top-bar {
            position: absolute;
            top: 8px;
            left: 8px;
            z-index: 10;
            display: flex;
            gap: 10px;
        }
        #symbol-selector {
            background: rgba(0, 0, 0, 0.8);
            color: white;
            border: 1px solid #444;
            padding: 6px 10px;
            font-size: 14px;
            border-radius: 4px;
            cursor: pointer;
        }
        .legend {
            position: absolute;
            top: 45px;
            left: 8px;
            background: rgba(0, 0, 0, 0.7);
            padding: 6px 10px;
            font-size: 12px;
            border-radius: 4px;
            font-family: monospace;
        }
        .watermark {
            position: absolute;
            bottom: 8px;
            right: 12px;
            font-size: 11px;
            color: #444;
            font-weight: 600;
        }
        #stats {
            position: absolute;
            top: 8px;
            right: 8px;
            background: rgba(0, 0, 0, 0.8);
            padding: 8px;
            border-radius: 4px;
            font-size: 12px;
            max-width: 300px;
        }
        .stat-row {
            display: flex;
            justify-content: space-between;
            padding: 2px 0;
        }
        .stat-label {
            color: #888;
        }
        .stat-value {
            color: #fff;
            font-weight: bold;
        }
        .positive {
            color: #26a69a;
        }
        .negative {
            color: #ef5350;
        }
    </style>
</head>
<body>
    <div id="wrap">
        <div id="chart">
            <div id="top-bar">
                <select id="symbol-selector">
                    <option value="">Select Symbol...</option>
                </select>
            </div>
            <div class="legend" id="legend">Select a symbol to view chart</div>
            <div id="stats"></div>
        </div>
    </div>
    <div class="watermark">Multi-Symbol Chart Viewer</div>
    
    <script>
        const allSymbolsData = __ALL_SYMBOLS_DATA__;
        
        let chart = null;
        let candleSeries = null;
        let volumeSeries = null;
        let indicatorSeries = [];
        let currentSymbol = null;
        
        // Initialize chart
        function initChart() {
            const chartDiv = document.getElementById('chart');
            chart = LightweightCharts.createChart(chartDiv, {
                layout: { 
                    background: { type: 'Solid', color: '#0d1117' }, 
                    textColor: '#DDD' 
                },
                rightPriceScale: { borderColor: '#30363d' },
                timeScale: { 
                    borderColor: '#30363d', 
                    timeVisible: true, 
                    secondsVisible: false 
                },
                grid: { 
                    vertLines: { color: '#1e242b' }, 
                    horzLines: { color: '#1e242b' } 
                },
                crosshair: { mode: LightweightCharts.CrosshairMode.Normal },
                localization: { locale: 'en-IN', dateFormat: 'dd/MM/yyyy' }
            });
            
            candleSeries = chart.addCandlestickSeries({
                upColor: '#26a69a',
                downColor: '#ef5350',
                borderVisible: false,
                wickUpColor: '#26a69a',
                wickDownColor: '#ef5350'
            });
            
            volumeSeries = chart.addHistogramSeries({
                priceFormat: { type: 'volume' },
                priceScaleId: 'vol'
            });
            
            candleSeries.priceScale().applyOptions({ 
                scaleMargins: { top: 0.05, bottom: 0.27 } 
            });
            volumeSeries.priceScale().applyOptions({ 
                scaleMargins: { top: 0.75, bottom: 0.02 } 
            });
            
            window.addEventListener('resize', () => {
                chart.applyOptions({ width: chartDiv.clientWidth });
            });
        }
        
        // Load symbol data
        function loadSymbol(symbol) {
            if (!symbol || !allSymbolsData[symbol]) return;
            
            currentSymbol = symbol;
            const data = allSymbolsData[symbol];
            
            // Clear existing indicator series
            indicatorSeries.forEach(s => chart.removeSeries(s));
            indicatorSeries = [];
            
            // Load candles
            candleSeries.setData(data.candles);
            
            // Load volume
            const volumeData = data.candles.map(c => ({
                time: c.time,
                value: c.volume || 0,
                color: c.close >= c.open ? 'rgba(38,166,154,0.5)' : 'rgba(239,83,80,0.5)'
            }));
            volumeSeries.setData(volumeData);
            
            // Load indicators
            data.indicators.forEach(ind => {
                const series = chart.addLineSeries({
                    color: ind.color,
                    lineWidth: ind.lineWidth || 1,
                    priceLineVisible: false
                });
                series.setData(ind.data);
                indicatorSeries.push({'name': ind.name, 'series': series});
            });
            
            // Prepare markers from trades
            const markers = prepareMarkers(data.trades, data.candles);
            candleSeries.setMarkers(markers);
            
            // Update stats
            updateStats(symbol, data.trades);
            
            // Fit content
            chart.timeScale().fitContent();
        }
        
        // Prepare markers from trades
        function prepareMarkers(trades, candles) {
            const markers = [];
            const timeMap = {};
            candles.forEach(c => { timeMap[c.time] = true; });
            
            function findNearestTime(targetTime) {
                let nearest = null;
                let minDiff = Infinity;
                candles.forEach(c => {
                    const diff = Math.abs(c.time - targetTime);
                    if (diff < minDiff) {
                        minDiff = diff;
                        nearest = c.time;
                    }
                });
                return nearest;
            }
            
            trades.forEach(trade => {
                const posType = (trade.position_type || '').toLowerCase();
                
                // Entry marker
                if (trade.entry_datetime) {
                    const entryTime = Math.floor(new Date(trade.entry_datetime).getTime() / 1000);
                    const nearestEntry = findNearestTime(entryTime);
                    if (nearestEntry) {
                        const isLong = posType.includes('long');
                        markers.push({
                            time: nearestEntry,
                            position: isLong ? 'belowBar' : 'aboveBar',
                            color: isLong ? 'rgba(38,166,154,0.6)' : 'rgba(239,83,80,0.6)',
                            shape: isLong ? 'arrowUp' : 'arrowDown',
                            text: 'E'
                        });
                    }
                }
                
                // Exit marker
                if (trade.exit_datetime) {
                    const exitTime = Math.floor(new Date(trade.exit_datetime).getTime() / 1000);
                    const nearestExit = findNearestTime(exitTime);
                    if (nearestExit) {
                        const pl = parseFloat(trade.pl || 0);
                        const isLong = posType.includes('long');
                        markers.push({
                            time: nearestExit,
                            position: isLong ? 'aboveBar' : 'belowBar',
                            color: pl >= 0 ? 'rgba(38,166,154,0.8)' : 'rgba(239,83,80,0.8)',
                            shape: isLong ? 'arrowDown' : 'arrowUp',
                            text: `${pl >= 0 ? '+' : ''}${pl.toFixed(1)}`
                        });
                    }
                }
            });
            
            return markers;
        }
        
        // Update statistics
        function updateStats(symbol, trades) {
            const statsDiv = document.getElementById('stats');
            
            if (!trades || trades.length === 0) {
                statsDiv.innerHTML = `<div><strong>${symbol}</strong></div><div>No trades</div>`;
                return;
            }
            
            let totalPL = 0;
            let wins = 0;
            let losses = 0;
            
            trades.forEach(trade => {
                const pl = parseFloat(trade.pl || 0);
                totalPL += pl;
                if (pl > 0) wins++;
                else if (pl < 0) losses++;
            });
            
            const winRate = trades.length > 0 ? (wins / trades.length * 100).toFixed(1) : 0;
            const plClass = totalPL >= 0 ? 'positive' : 'negative';
            
            statsDiv.innerHTML = `
                <div style="margin-bottom: 8px;"><strong>${symbol}</strong></div>
                <div class="stat-row">
                    <span class="stat-label">Total Trades:</span>
                    <span class="stat-value">${trades.length}</span>
                </div>
                <div class="stat-row">
                    <span class="stat-label">Wins / Losses:</span>
                    <span class="stat-value">${wins} / ${losses}</span>
                </div>
                <div class="stat-row">
                    <span class="stat-label">Win Rate:</span>
                    <span class="stat-value">${winRate}%</span>
                </div>
                <div class="stat-row">
                    <span class="stat-label">Total P&L:</span>
                    <span class="stat-value ${plClass}">${totalPL >= 0 ? '+' : ''}${totalPL.toFixed(2)}</span>
                </div>
            `;
        }
        
        // Initialize
        initChart();
        
        // Populate symbol selector
        const selector = document.getElementById('symbol-selector');
        Object.keys(allSymbolsData).sort().forEach(symbol => {
            const option = document.createElement('option');
            option.value = symbol;
            option.textContent = symbol;
            selector.appendChild(option);
        });
        
        // Handle symbol selection
        selector.addEventListener('change', (e) => {
            loadSymbol(e.target.value);
        });
        
        // Load first symbol by default
        const firstSymbol = Object.keys(allSymbolsData)[0];
        if (firstSymbol) {
            selector.value = firstSymbol;
            loadSymbol(firstSymbol);
        }
    </script>
</body>
</html>'''

class NSIndicators:
    def __init__(self, df):
        self.df = df
        # Load Config once and store it (default file config.xml)
        self.config = Config()

    def update_emas(self, df, emas = []):
        for ema in emas:
            ema_col = f'ema{ema}'
            if ema_col not in df.columns or df[ema_col].isna().all():
                df[ema_col] = Indicators.ema(df['close'].astype(float), ema)
        return df        
    
    def generate_indicator_series(self, df, ema_col, candles_json):
        return [
            {'time': candles_json[i]['time'], 'value': float(row[ema_col])}
            for i, (_, row) in enumerate(df.iterrows()) if not pd.isna(row[ema_col])
        ]
    
    def get_indicator_series(self, indicators: List[Dict[str, Any]] = []) -> List[Dict[str, Any]]:
        indicator_series = []
        ema_values = [ind['properties']['value'] for ind in indicators if ind.get('indicator') == 'ema']

        self.df = self.update_emas(self.df, ema_values)
        # Create candles_json with 'time' key for series generation
        candles_json = [{'time': int(ts.timestamp())} for ts in self.df.index]
        
        for ind in indicators:
            if ind['indicator'] == 'ema':
                ema = ind['properties']['value']
                color = ind['properties'].get('color', '#FF0000')  # Default color if not provided
                ema_col = f'ema{ema}'
                series = self.generate_indicator_series(self.df, ema_col, candles_json)
                indicator_series.append({
                    'type': 'line',
                    'id': ema_col,
                    'name': ema_col,
                    'color': color,
                    'lineWidth': 1,
                    'series': series
                })
        return indicator_series
    
    def get_indicators_from_config(self) -> List[Dict[str, Any]]:
        """Load and return indicators from config.xml"""
        chart_indicators = self.config.load_chart_indicators()
        
        # Convert config format to indicator format for get_indicator_series
        indicators = []
        for ind in chart_indicators:
            if ind['name'] == 'ema' and ind['visible']:
                indicators.append({
                    'indicator': 'ema',
                    'properties': {
                        'value': ind['value'],
                        'color': ind['color'],
                        'run_on_candle': ind['run_on_candle']
                    }
                })
        
        return self.get_indicator_series(indicators)

class TvChart:
    _server_thread = None

    def __init__(self, symbol, cfg):
        self.symbol = symbol
        self.cfg = cfg
        self._update_counter = 0
        self._last_export_path = None
        self._opened = False
        self._placeholder_written = False
        self._pl_max_abs = 1.0
        self.indicators = []

    def _start_server(self):
        if TvChart._server_thread is not None:
            return
        def run_server():
            port = 8000
            os.chdir(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
            handler = http.server.SimpleHTTPRequestHandler
            with socketserver.TCPServer(("", port), handler) as httpd:
                print(f"Serving HTTP on port {port}")
                httpd.serve_forever()
        TvChart._server_thread = threading.Thread(target=run_server, daemon=True)
        TvChart._server_thread.start()

    def _load_html_template(self, filename):
        # Template files are in the algo/templates/ directory
        base_dir = os.path.dirname(os.path.abspath(__file__))
        path = os.path.join(base_dir, 'algo', 'templates', filename)
        with open(path, 'r', encoding='utf-8') as f:
            return f.read()

    def _open_in_chrome(self, path):
        """Try to open the given file path in Google Chrome, falling back to
        system default browser if Chrome can't be found.
        Returns True on success, False on failure.
        """
        try:
            abs_path = os.path.abspath(path)
            # Try webbrowser registered 'chrome'
            try:
                browser = webbrowser.get('chrome')
                browser.open_new_tab(abs_path)
                return True
            except Exception:
                pass

            # Common Chrome install locations on Windows
            chrome_candidates = [
                os.path.join(os.environ.get('PROGRAMFILES', 'C:\\Program Files'), 'Google', 'Chrome', 'Application', 'chrome.exe'),
                os.path.join(os.environ.get('PROGRAMFILES(X86)', 'C:\\Program Files (x86)'), 'Google', 'Chrome', 'Application', 'chrome.exe'),
                os.path.join(os.environ.get('LOCALAPPDATA', ''), 'Google', 'Chrome', 'Application', 'chrome.exe'),
            ]
            for c in chrome_candidates:
                if c and os.path.exists(c):
                    try:
                        subprocess.Popen([c, abs_path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                        return True
                    except Exception:
                        continue

            # Try chrome on PATH
            chrome_path = shutil.which('chrome') or shutil.which('google-chrome') or shutil.which('chrome.exe')
            if chrome_path:
                subprocess.Popen([chrome_path, abs_path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return True

            # Fallbacks: os.startfile on Windows or default browser
            if os.name == 'nt':
                try:
                    os.startfile(abs_path)
                    return True
                except Exception:
                    pass
            webbrowser.open_new_tab(abs_path)
            return True
        except Exception as e:
            print(f"Failed to open in Chrome/default browser: {e}")
            return False

    def write_placeholder(self):
        output_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'output')
        os.makedirs(output_dir, exist_ok=True)

        html_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), self.cfg.export_csv) 
               
        if self._placeholder_written:
            return html_path
        refresh = ''
        if getattr(self.cfg, 'tv_refresh_seconds', 0) > 0:
            refresh = f"<meta http-equiv='refresh' content='{self.cfg.tv_refresh_seconds}'>"
        placeholder_template = self._load_html_template('tv_placeholder.html')
        placeholder = placeholder_template.replace('%REFRESH%', refresh)
        with open(html_path, 'w', encoding='utf-8') as f:
            f.write(placeholder)
        self._placeholder_written = True
        if getattr(self.cfg, 'tv_auto_open', False) and not self._opened:
            try:
                print(f"Opening HTML file in Chrome/default browser: {html_path}")
                if self._open_in_chrome(html_path):
                    self._opened = True
            except Exception as e:
                print(f"Failed to open in browser: {e}")
        return html_path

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
    
    def match_time_stamp(self, completed_trades):
        for trade in completed_trades:
            if trade.get('entry_datetime'):
                dt = pd.to_datetime(trade['entry_datetime'])
                if dt.tzinfo is not None:
                    dt = dt.tz_convert('UTC')
                else:
                    dt = dt.tz_localize('UTC')
                trade['entry_datetime'] = dt
            if trade.get('exit_datetime'):
                dt = pd.to_datetime(trade['exit_datetime'])
                if dt.tzinfo is not None:
                    dt = dt.tz_convert('UTC')
                else:
                    dt = dt.tz_localize('UTC')
                trade['exit_datetime'] = dt

    def export_final(self, df, completed_trades):
        return self._export(df, completed_trades, final=True)

    def _export(self, df, completed_trades, final=False):
        try:
            df = df.copy()
            if completed_trades:
                self.match_time_stamp(completed_trades)
            # Save chart data to output folder
            output_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'output')
            os.makedirs(output_dir, exist_ok=True)
            chart_data_path = os.path.join(output_dir, 'chart_data.csv')
            df.to_csv(chart_data_path)#
            # Normalize index to UTC — handle both tz-aware and tz-naive inputs
            if hasattr(df.index, 'tz') and df.index.tz is not None:
                df.index = df.index.tz_convert('UTC')
            else:
                df.index = pd.to_datetime(df.index.tz_localize(None), utc=True)
            self._prepare_emas(df)
            self.indicators = []  # Reset to avoid duplicate EMA entries on repeated exports
            if 'volume' not in df.columns:
                df['volume'] = 0
            if 'signal' in df.columns:
                df['signal'] = df['signal'].apply(lambda x: x.get('signal') if isinstance(x, dict) else x)
            candles_json = self._prepare_candles(df)
            
            # Add additional indicators
            rsi_series = []
            rsi_config = {}
            if self.cfg.additional_indicators:
                for ind in self.cfg.additional_indicators:
                    name = ind['name']
                    params = ind['params']
                    if name == 'EMA':
                        if ind['type'] == 'multi_indicator':
                            for param in params:
                                period = param['period']
                                color = param['color']
                                ema_series = self._prepare_ema_series(df, f'ema{period}', candles_json)
                                self.indicators.append({'name': f'EMA{period}', 'color': color, 'lineWidth': 1, 'priceLineVisible': False, 'data': ema_series})
                    elif name == 'SUPERTREND':
                        # Build supertrend as color-segmented line series
                        if 'supertrend' in df.columns and not df['supertrend'].isna().all():
                            st_bull_series, st_bear_series = self._prepare_supertrend_series(df, candles_json)
                            color_bull = 'lime'
                            color_bear = 'red'
                            if ind['type'] == 'multi_indicator' and params:
                                color_bull = params[0].get('color', 'lime')
                                # Use a contrasting color for bearish
                                color_bear = params[0].get('bear_color', 'red')
                            self.indicators.append({'name': 'ST-Bull', 'color': color_bull, 'lineWidth': 2, 'priceLineVisible': False, 'data': st_bull_series})
                            self.indicators.append({'name': 'ST-Bear', 'color': color_bear, 'lineWidth': 2, 'priceLineVisible': False, 'data': st_bear_series})
                    elif name == 'RSI':
                        # RSI goes to a separate panel
                        if 'rsi' in df.columns and not df['rsi'].isna().all():
                            rsi_series = self._prepare_ema_series(df, 'rsi', candles_json)
                            color = 'purple'
                            overbought = 60
                            oversold = 40
                            if ind['type'] == 'multi_indicator' and params:
                                color = params[0].get('color', 'purple')
                                overbought = params[0].get('overbought', 60)
                                oversold = params[0].get('oversold', 40)
                            rsi_config = {'color': color, 'overbought': overbought, 'oversold': oversold}
            else:
                ema5_series = self._prepare_ema_series(df, 'ema5', candles_json)
                ema20_series = self._prepare_ema_series(df, 'ema20', candles_json)
                self.indicators = [
                    { 'name': 'EMA5', 'color': 'yellow', 'lineWidth': 1, 'priceLineVisible': False, 'data': ema5_series},
                    { 'name': 'EMA20', 'color': 'cyan', 'lineWidth': 1, 'priceLineVisible': False, 'data': ema20_series}
                ]

            pivot_lines = self._prepare_pivot_lines(df, candles_json)
            markers = self._prepare_markers(df, completed_trades, candles_json)
            trade_data = self._prepare_trade_data(completed_trades, df, candles_json)
            cum_pl_series = self._prepare_cum_pl(completed_trades, df, candles_json)
            html_template = self._load_html_template('tv_chart_template.html')
            symbol = self.cfg.export_csv.split('_')[0]
            html_template = self._apply_template_replacements(html_template, final, candles_json, self.indicators, markers, cum_pl_series, pivot_lines, trade_data, symbol, rsi_series, rsi_config)
            self._last_export_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), self.cfg.export_csv) 

            with open(self._last_export_path, 'w', encoding='utf-8') as f:
                f.write(html_template)
            if getattr(self.cfg, 'tv_auto_open', False) and not self._opened:
                try:
                    print(f"Opening HTML file in Chrome/default browser: {self._last_export_path}")
                    if self._open_in_chrome(self._last_export_path):
                        self._opened = True
                except Exception as e:
                    print(f"Failed to open in browser: {e}")
            return self._last_export_path
        except Exception as e:
            try:
                output_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'output')
                os.makedirs(output_dir, exist_ok=True)
                error_log_path = os.path.join(output_dir, 'tv_export_error.log')
                with open(error_log_path, 'a', encoding='utf-8') as f:
                    f.write(f"EXPORT_FAIL: {e}\n{traceback.format_exc()}\n")
            except Exception:
                pass
            return None

    def _prepare_supertrend_series(self, df, candles_json):
        """Build two separate series for bullish/bearish Supertrend segments."""
        candle_len = len(candles_json)
        bull_series = []
        bear_series = []
        prev_dir = None
        for i, (_, row) in enumerate(df.iterrows()):
            if i >= candle_len:
                break
            if pd.isna(row.get('supertrend', np.nan)):
                continue
            t = candles_json[i]['time']
            v = float(row['supertrend'])
            cur_dir = row.get('st_direction', 1)
            # At direction change, add the transition point to BOTH series for continuity
            if prev_dir is not None and cur_dir != prev_dir:
                bull_series.append({'time': t, 'value': v})
                bear_series.append({'time': t, 'value': v})
            if cur_dir == 1:  # Bullish
                bull_series.append({'time': t, 'value': v})
            else:  # Bearish
                bear_series.append({'time': t, 'value': v})
            prev_dir = cur_dir
        return bull_series, bear_series

    def _apply_template_replacements(self, html_template, final, candles_json, indicators, markers, cum_pl_series, pivot_lines, trade_data, symbol, rsi_series=None, rsi_config=None):
        separate_pl = getattr(self.cfg, 'tv_pl_separate_panel', False)
        # Build RSI panel div if RSI data is available
        rsi_div = ''
        has_rsi = rsi_series and len(rsi_series) > 0
        if has_rsi:
            rsi_div = "<div id='rsipanel' style='flex:1; border-top:1px solid #333; position:relative;'><div style='position:absolute;top:2px;left:8px;z-index:5;color:#999;font-size:11px;font-family:monospace;'>RSI(14)</div></div>"

        if separate_pl:
            html_template = html_template.replace('%PLDIV%', rsi_div + "\n<div id='plpanel'></div>") \
                                         .replace('%CHARTFLEX%', '2' if has_rsi else '3') \
                                         .replace('%PLFLEX%', '1')
        else:
            html_template = html_template.replace('%PLDIV%', rsi_div) \
                                         .replace('%CHARTFLEX%', '3' if has_rsi else '1') \
                                         .replace('%PLFLEX%', '0')
        if not final and getattr(self.cfg, 'tv_refresh_seconds', 0) > 0:
            tag = f"<meta http-equiv='refresh' content='{self.cfg.tv_refresh_seconds}'>"
            if '<head>' in html_template:
                html_template = html_template.replace('<head>', '<head>\n' + tag)
        if final:
            no_refresh_script = (
                "<script>\n"
                "(function(){\n"
                "  try{\n"
                "    var metas = document.querySelectorAll('meta[http-equiv=\"refresh\"]');\n"
                "    metas.forEach(function(m){ if(m && m.parentNode) m.parentNode.removeChild(m); });\n"
                "    if(window.__tv_auto_refresh_interval_ids && Array.isArray(window.__tv_auto_refresh_interval_ids)) {\n"
                "      window.__tv_auto_refresh_interval_ids.forEach(function(id){ try{ clearInterval(id); }catch(e){} });\n"
                "    }\n"
                "    try{ window.location.reload = function(){ /* disabled by final export */ }; }catch(e){}\n"
                "  }catch(e){}\n"
                "})();\n"
                "</script>"
            )
            if '</body></html>' in html_template:
                html_template = html_template.replace('</body></html>', no_refresh_script + '\n</body></html>')

        data_obj = {
            'symbol_name': self.symbol,
            'data': {
                'candles': candles_json,
                'indicators': indicators,
                'markers': markers,
                'cum_pl': cum_pl_series,
                'trade_data': trade_data
            }
        }
        html_template = (html_template
                         .replace('__SYMBOL_DATA__', json.dumps(data_obj))
                         .replace('__PL_HOVER__', 'true' if getattr(self.cfg, 'pl_line_hover_only', False) else 'false')
                         .replace('__VOL_RATIO__', str(getattr(self.cfg, 'tv_volume_ratio', 0.25)))                         
                         .replace('%SEPARATE_PL%', 'true' if separate_pl else 'false'))

        pivot_lines_js = json.dumps(pivot_lines)
        pivot_js = (
            f"\n// Multi-pivot overlay injection\nconst pivotLines={pivot_lines_js};\n"
            "if(pivotLines && pivotLines.length){\n"
            "  try {\n"
            "    for(const line of pivotLines){\n"
            "      const s = chart.addLineSeries({color:line.color,lineWidth:1,lineStyle:line.line_style,lastValueVisible:false,priceLineVisible:false,crosshairMarkerVisible:false});\n"
            "      s.setData([{time:line.start,value:line.value},{time:line.end,value:line.value}]);\n"
            "    }\n"
            "  } catch(e){ console.warn('Pivot lines injection failed', e); }\n"
            "}\n"
        )
        # Inject RSI panel if data is available
        rsi_js = ''
        if rsi_series and len(rsi_series) > 0:
            rsi_color = rsi_config.get('color', 'purple') if rsi_config else 'purple'
            rsi_ob = rsi_config.get('overbought', 60) if rsi_config else 60
            rsi_os = rsi_config.get('oversold', 40) if rsi_config else 40
            rsi_data_json = json.dumps(rsi_series)
            rsi_js = (
                f"\n// RSI Panel\n"
                f"const rsiData = {rsi_data_json};\n"
                f"if(document.getElementById('rsipanel') && rsiData.length > 0) {{\n"
                f"  const rsiChart = LightweightCharts.createChart(document.getElementById('rsipanel'), {{\n"
                f"    layout:{{ background:{{ type:'Solid', color:'#0d1117'}}, textColor:'#999'}},\n"
                f"    rightPriceScale:{{ borderColor:'#30363d', scaleMargins:{{ top:0.1, bottom:0.1 }} }},\n"
                f"    timeScale:{{ borderColor:'#30363d', timeVisible:true, secondsVisible:false }},\n"
                f"    grid:{{ vertLines:{{ color:'#1e242b'}}, horzLines:{{ color:'#1e242b'}} }},\n"
                f"    crosshair:{{ mode:LightweightCharts.CrosshairMode.Normal }},\n"
                f"    height: document.getElementById('rsipanel').clientHeight || 150\n"
                f"  }});\n"
                f"  const rsiSeries = rsiChart.addLineSeries({{ color:'{rsi_color}', lineWidth:2, priceLineVisible:false }});\n"
                f"  rsiSeries.setData(rsiData);\n"
                f"  // Add overbought/oversold reference lines\n"
                f"  rsiSeries.createPriceLine({{ price:{rsi_ob}, color:'rgba(239,83,80,0.5)', lineWidth:1, lineStyle:2, axisLabelVisible:true, title:'OB {rsi_ob}' }});\n"
                f"  rsiSeries.createPriceLine({{ price:{rsi_os}, color:'rgba(38,166,154,0.5)', lineWidth:1, lineStyle:2, axisLabelVisible:true, title:'OS {rsi_os}' }});\n"
                f"  rsiSeries.createPriceLine({{ price:50, color:'rgba(150,150,150,0.3)', lineWidth:1, lineStyle:2, axisLabelVisible:false }});\n"
                f"  // Sync RSI timescale with main chart\n"
                f"  const mainTS2 = chart.timeScale();\n"
                f"  const rsiTS = rsiChart.timeScale();\n"
                f"  let rsiSyncing = false;\n"
                f"  mainTS2.subscribeVisibleLogicalRangeChange(r=>{{ if(rsiSyncing) return; rsiSyncing=true; if(r) rsiTS.setVisibleLogicalRange(r); rsiSyncing=false; }});\n"
                f"  rsiTS.subscribeVisibleLogicalRangeChange(r=>{{ if(rsiSyncing) return; rsiSyncing=true; if(r) mainTS2.setVisibleLogicalRange(r); rsiSyncing=false; }});\n"
                f"  window.addEventListener('resize',()=>{{ rsiChart.applyOptions({{ width: document.getElementById('rsipanel').clientWidth }}); }});\n"
                f"}}\n"
            )

        # Inject pivot lines and RSI before closing script tag
        if '</script>' in html_template:
            html_template = html_template.replace('</script>', pivot_js + rsi_js + '\n      </script>')
        return html_template

    def _prepare_emas(self, df):
        # Compute additional indicators via centralized Indicators class
        if self.cfg.additional_indicators:
            for ind in self.cfg.additional_indicators:
                name = ind['name']
                params = ind['params']
                if name == 'EMA':
                    if ind['type'] == 'multi_indicator':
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
                            st_period = 10
                            st_mult = 3.0
                        self._compute_supertrend(df, st_period, st_mult)
                elif name == 'RSI':
                    if 'rsi' not in df.columns or df['rsi'].isna().all():
                        if ind['type'] == 'multi_indicator' and params:
                            p = params[0]
                            rsi_period = int(p.get('period', 14))
                        else:
                            rsi_period = 14
                        self._compute_rsi(df, rsi_period)
        else:
            if 'ema5' not in df.columns or df['ema5'].isna().all():
                df['ema5'] = Indicators.ema(df['close'].astype(float), 5)
            if 'ema20' not in df.columns or df['ema20'].isna().all():
                df['ema20'] = Indicators.ema(df['close'].astype(float), 20)

    def _compute_supertrend(self, df, period=10, multiplier=3.0):
        """Compute Supertrend indicator columns on the DataFrame."""
        high = df['high'].astype(float)
        low = df['low'].astype(float)
        close = df['close'].astype(float)
        st, direction = Indicators.supertrend(high, low, close, period, multiplier)
        df['supertrend'] = st
        df['st_direction'] = direction

    def _compute_rsi(self, df, period=14):
        """Compute RSI indicator column on the DataFrame."""
        close = df['close'].astype(float)
        df['rsi'] = Indicators.rsi(close, period)


    _IST_OFFSET = 19800  # 5h30m in seconds — shift UTC epoch to IST for chart display

    def _prepare_candles(self, df):
        candles_json = []
        ts_time_map = {}
        for ts, row in df.iterrows():
            try:
                unix_time = int(ts.timestamp()) + self._IST_OFFSET
                candles_json.append({
                    'time': unix_time,
                    'open': float(row['open']),
                    'high': float(row['high']),
                    'low': float(row['low']),
                    'close': float(row['close']),
                    'volume': int(row.get('volume', 0))
                })
                ts_time_map[pd.to_datetime(ts)] = unix_time
            except Exception:
                continue
        candles_json.sort(key=lambda x: x['time'])
        dedup = []
        last_t = None
        for c in candles_json:
            if c['time'] != last_t:
                dedup.append(c)
                last_t = c['time']
        return dedup

    def _prepare_ema_series(self, df, ema_col, candles_json):
        candle_len = len(candles_json)
        return [
            {'time': candles_json[i]['time'], 'value': float(row[ema_col])}
            for i, (_, row) in enumerate(df.iterrows()) if i < candle_len and not pd.isna(row[ema_col])
        ]

    def _prepare_pivot_lines(self, df, candles_json):
        pivot_lines = []
        
        if 'pivot_time' in df.columns:
            time_column_name = 'pivot_time'
            range_high_column_name = 'pivot_high'
            range_low_column_name = 'pivot_low'
            self.create_lines(df, pivot_lines, time_column_name, range_high_column_name, range_low_column_name, "#1900FF", 1)  
        
        if 'orb_time' in df.columns:
            time_column_name = 'orb_time'
            range_high_column_name = 'range_high'
            range_low_column_name = 'range_low'
            self.create_lines(df, pivot_lines, time_column_name, range_high_column_name, range_low_column_name,  "#2BFF0057", 0)       
        
        return pivot_lines

    #0 (LineStyle.Solid): Solid line
    #1 (LineStyle.Dashed): Dashed line
    #2 (LineStyle.Dotted): Dotted line
    #3 (LineStyle.LargeDashed): Large dashed line
    #4 (LineStyle.SparseDotted): Sparse dotted line
    def create_lines(self, df, pivot_lines, time_column_name, range_high_column_name, range_low_column_name, line_color, line_style):
        pivots_full = df[[time_column_name, range_high_column_name, range_low_column_name, 'pivot_direction']].copy()
        pivots_full = pivots_full.dropna(subset=[time_column_name])
            
        if not pivots_full.empty:
            pivots_full[time_column_name] = pd.to_datetime(pivots_full[time_column_name], utc=True)
            grouped = []
            for ptime, grp in pivots_full.groupby(time_column_name, sort=False):
                start_idx = grp.index[0]
                high = grp[range_high_column_name].iloc[0] if range_high_column_name in grp else None
                low = grp[range_low_column_name].iloc[0] if range_low_column_name in grp else None
                direction = grp['pivot_direction'].iloc[0] if 'pivot_direction' in grp else None
                grouped.append((ptime, start_idx, high, low, direction))
                
            grouped.sort(key=lambda x: x[1])
            for i, (ptime, start_idx, high, low, direction) in enumerate(grouped):
                block_mask = (pivots_full[time_column_name] == ptime)
                segment_indices = pivots_full[block_mask].index
                if len(segment_indices) == 0:
                    continue
                end_idx = segment_indices[-1]
                try:
                    start_unix = int(start_idx.timestamp())
                    end_unix = int(end_idx.timestamp())
                except Exception:
                    continue
                    
                if high is not None and not pd.isna(high):
                    pivot_lines.append({'start': start_unix, 'end': end_unix, 'value': float(high), 'color': line_color, 'line_style': line_style})
                if low is not None and not pd.isna(low):
                    pivot_lines.append({'start': start_unix, 'end': end_unix, 'value': float(low), 'color': line_color,'line_style': line_style})

    def _get_unix_time(self, dt_val, df, ts_time_map):
        try:
            ts_key = pd.to_datetime(dt_val)
            # Normalize to match df.index timezone
            idx_tz = df.index.tz
            if idx_tz is not None:
                if ts_key.tz is None:
                    ts_key = ts_key.tz_localize(idx_tz)
                else:
                    ts_key = ts_key.tz_convert(idx_tz)
        except Exception:
            return None
        # Snap to nearest candle bucket using searchsorted
        idx = df.index
        pos = idx.searchsorted(ts_key, side='right') - 1
        if pos < 0:
            pos = 0
        if pos >= len(idx):
            pos = len(idx) - 1
        matched_ts = idx[pos]
        return ts_time_map.get(pd.to_datetime(matched_ts))

    def _prepare_markers(self, df, completed_trades, candles_json):
        markers = []
        tv_pl_multiline = getattr(self.cfg, 'tv_pl_multiline', False)
        tv_pl_color_scale = getattr(self.cfg, 'tv_pl_color_scale', True)
        padding_lines = int(getattr(self.cfg, 'tv_pl_padding', 0))
        ts_time_map = {pd.to_datetime(ts): c['time'] for ts, c in zip(df.index, candles_json)}
        exit_pl_map = {}  # must be initialized before loop
        if completed_trades:
            idx = df.index
            idx_tz = idx.tz
            for tr in completed_trades:                
                exit_dt = tr.get('exit_datetime') or tr.get('entry_datetime')
                if exit_dt is None:
                    continue
                dt_key = pd.to_datetime(exit_dt)
                if idx_tz is not None:
                    if dt_key.tz is None:
                        dt_key = dt_key.tz_localize(idx_tz)
                    else:
                        dt_key = dt_key.tz_convert(idx_tz)
                # Snap to nearest candle bucket
                pos = idx.searchsorted(dt_key, side='right') - 1
                if pos < 0 or pos >= len(idx):
                    continue
                snapped_key = idx[pos]
                pl_val = float(tr.get('pl', 0))
                pl_text = f"+{pl_val:.1f}" if pl_val >= 0 else f"{pl_val:.1f}"
                direction = tr.get('position_type', '')[:1].upper()
                tup = (direction, pl_val, pl_text)
                exit_pl_map.setdefault(snapped_key, []).append(tup)  # no longer resets each iteration
                if abs(pl_val) > self._pl_max_abs:
                    self._pl_max_abs = abs(pl_val)
        for idx_ts, row in df.iterrows():
            sig = row.get('signal')
            if sig not in ('buy', 'sell'):
                continue
            ts_key = pd.to_datetime(idx_ts)
            t_unix = self._get_unix_time(ts_key, df, ts_time_map)
            if t_unix is None:
                continue
            pl_list = exit_pl_map.get(ts_key)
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
                if tv_pl_multiline:
                    magnitude = max(abs(v) for (_, v, _) in pl_list)
                else:
                    magnitude = abs(sum(v for (_, v, _) in pl_list))
                norm = min(1.0, magnitude / max(self._pl_max_abs, 1e-9))
                alpha = 0.35 + 0.55 * norm
                color = ('rgba(38,166,154,' if sig == 'buy' else 'rgba(239,83,80,') + f"{alpha:.2f})"
            if text_field and padding_lines > 0:
                pad = "\n" * padding_lines
                text_field = (pad + text_field) if pos == 'aboveBar' else (text_field + pad)
            markers.append({
                'time': t_unix,
                'position': pos,
                'color': color,
                'shape': 'arrowUp' if sig == 'buy' else 'arrowDown',
                'text': text_field,
            })
        if completed_trades:
            for tr in completed_trades:
                entry_dt = tr.get('entry_datetime')
                exit_dt = tr.get('exit_datetime')
                pos_type = (tr.get('position_type') or '').lower()
                try:
                    pl_val = float(tr.get('pl', 0) or 0)
                except Exception:
                    pl_val = 0.0
                if abs(pl_val) > self._pl_max_abs:
                    self._pl_max_abs = abs(pl_val)
                e_unix = self._get_unix_time(entry_dt, df, ts_time_map) if entry_dt else None
                x_unix = self._get_unix_time(exit_dt, df, ts_time_map) if exit_dt else None
                is_long = 'long' in pos_type
                # Same-candle trade: merge into single exit marker with combined text
                if e_unix is not None and x_unix is not None and e_unix == x_unix:
                    magnitude = min(1.0, abs(pl_val) / max(self._pl_max_abs, 1e-9)) if self._pl_max_abs > 0 else 0.0
                    alpha = 0.35 + 0.55 * magnitude
                    base = ('rgba(38,166,154,' if pl_val >= 0 else 'rgba(239,83,80,')
                    markers.append({
                        'time': x_unix,
                        'position': 'aboveBar' if is_long else 'belowBar',
                        'color': base + f"{alpha:.2f})",
                        'shape': 'arrowDown' if is_long else 'arrowUp',
                        'text': f"E {pl_val:+.1f}"
                    })
                    continue
                if e_unix is not None:
                    entry_color = ('rgba(38,166,154,0.55)' if is_long else 'rgba(239,83,80,0.55)')
                    markers.append({
                        'time': e_unix,
                        'position': 'belowBar' if is_long else 'aboveBar',
                        'color': entry_color,
                        'shape': 'arrowUp' if is_long else 'arrowDown',
                        'text': 'E'
                    })
                if x_unix is not None:
                    magnitude = min(1.0, abs(pl_val) / max(self._pl_max_abs, 1e-9)) if self._pl_max_abs > 0 else 0.0
                    alpha = 0.35 + 0.55 * magnitude
                    base = ('rgba(38,166,154,' if pl_val >= 0 else 'rgba(239,83,80,')
                    markers.append({
                        'time': x_unix,
                        'position': 'aboveBar' if is_long else 'belowBar',
                        'color': base + f"{alpha:.2f})",
                        'shape': 'arrowDown' if is_long else 'arrowUp',
                        'text': f"{pl_val:+.1f}"
                    })
        return markers

    def _prepare_trade_data(self, completed_trades, df, candles_json):
        trade_data = {}
        ts_time_map = {pd.to_datetime(ts): c['time'] for ts, c in zip(df.index, candles_json)}

        def _map_dt(dt_val):
            try:
                ts_key = pd.to_datetime(dt_val)
                idx_tz = df.index.tz
                if idx_tz is not None:
                    if ts_key.tz is None:
                        ts_key = ts_key.tz_localize(idx_tz)
                    else:
                        ts_key = ts_key.tz_convert(idx_tz)
            except Exception:
                return None
            idx = df.index
            pos = idx.searchsorted(ts_key, side='right') - 1
            if pos < 0:
                pos = 0
            if pos >= len(idx):
                pos = len(idx) - 1
            matched_ts = idx[pos]
            return ts_time_map.get(pd.to_datetime(matched_ts))

        _ist = timezone(timedelta(hours=5, minutes=30))

        for idx, tr in enumerate(completed_trades, start=1):
            entry_dt = tr.get('entry_datetime')            
            exit_dt = tr.get('exit_datetime')
            stop_loss = tr.get('stop_loss')
            entry_price = tr.get('entry_price')
            exit_price = tr.get('exit_price')
            entry_option_price = tr.get('entry_option_price')
            exit_option_price = tr.get('exit_option_price')
            symbol = tr.get('option_symbol')
            pl_val = tr.get('pl')

            try:
                pl_num = float(pl_val) if pl_val is not None else 'N/A'
            except Exception:
                pl_num = 'N/A'

            def _to_ist_str(dt_val):
                if dt_val is None:
                    return None
                ts = pd.to_datetime(dt_val)
                if ts.tzinfo is not None:
                    ts = ts.tz_convert(_ist)
                return ts.strftime('%Y-%m-%d %H:%M:%S')

            trade_info = {
                'id': idx,
                'position_type': tr.get('position_type', 'Unknown'),
                'symbol': symbol,
                'entry_datetime': _to_ist_str(entry_dt),
                'exit_datetime': _to_ist_str(exit_dt),
                'stop_loss': str(stop_loss) if stop_loss else None,
                'entry_price': float(entry_price) if entry_price is not None else 'N/A',
                'exit_price': float(exit_price) if exit_price is not None else None,
                'entry_option_price': float(entry_option_price) if entry_option_price is not None else None,
                'exit_option_price': float(exit_option_price) if exit_option_price is not None else None,
                'pl': pl_num
            }

            if entry_dt:
                e_unix = _map_dt(entry_dt)
                if e_unix is not None:
                    trade_data.setdefault(str(e_unix), []).append(trade_info)
            if exit_dt:
                x_unix = _map_dt(exit_dt)
                if x_unix is not None:
                    trade_data.setdefault(str(x_unix), []).append(trade_info)

        if getattr(self.cfg, 'tv_debug', False):
            try:
                print(f"Prepared trade data: {json.dumps(trade_data, indent=2)}")
            except Exception:
                pass
        return trade_data

    def _prepare_cum_pl(self, completed_trades, df, candles_json):
        cum_pl_series = []
        if getattr(self.cfg, 'show_pl_line', True) and completed_trades:
            closed = [t for t in completed_trades if t.get('exit_datetime') is not None]
            closed_sorted = sorted(closed, key=lambda t: pd.to_datetime(t.get('exit_datetime')))
            running = 0.0
            pl_map = {}
            idx = df.index
            for t in closed_sorted:
                exit_dt = pd.to_datetime(t.get('exit_datetime'))
                # Ensure same timezone as df.index
                if idx.tz is not None:
                    if exit_dt.tz is None:
                        exit_dt = exit_dt.tz_localize(idx.tz)
                    else:
                        exit_dt = exit_dt.tz_convert(idx.tz)
                running += float(t.get('pl', 0))
                # Snap to the last candle bucket <= exit_dt
                pos = idx.searchsorted(exit_dt, side='right') - 1
                if pos >= 0:
                    pl_map[idx[pos]] = running
            ff_val = 0.0
            for ts in idx:
                if ts in pl_map:
                    ff_val = pl_map[ts]
                cum_pl_series.append({
                    'time': int(ts.timestamp()) + self._IST_OFFSET,
                    'value': float(ff_val)
                })
        return cum_pl_series

class TradeJournal:
    def __init__(self, symbol, app_config: "Config"):
        self.symbol = symbol
        self.cfg = app_config
        # Resolve trades_csv to the same absolute path used by save_trade writes
        _base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        self.trades_csv = os.path.join(_base, app_config.trades_csv)
        self.trades = []
        self.trade_count = 0
        self.logger = logging.getLogger(__name__)        

    def update_trade_data(self, candle_dt, price, trade_data):
        if trade_data:
            self.trade_count += 1
            self.save_trade(trade_data, {'symbol': self.symbol, 'instrument_type': self.cfg.instrument_type})
                
            # Track completed trades for P&L display on chart
            if trade_data.get('position_state') in ['closed', 'exit'] and 'profit_loss' in trade_data:
                    # Capture entry and exit datetimes for positioning
                entry_dt = trade_data.get('entry_datetime') or candle_dt
                exit_dt = trade_data.get('exit_datetime') or candle_dt
                position_type = trade_data.get('position_type')  # long or short
                self.trades.append({
                        'entry_datetime': pd.to_datetime(entry_dt),
                        'exit_datetime': pd.to_datetime(exit_dt),
                        'stop_loss' : trade_data.get('stop_loss', None),
                        'position_type': position_type,
                        'entry_price': trade_data.get('entry_price', price),
                        'exit_price': price,
                        'pl': trade_data['profit_loss'],
                        'trade_id': trade_data.get('trade_id', f'T{self.trade_count}')                       
                    })
                
                # reset position helper if trade closed inside process_signal
            if isinstance(trade_data, dict) and trade_data.get('position_state') in ['closed', 'exit']:
                self.position = None            

    def save_trade(self, trade_data, meta):
        # Normalize datetimes for storage
        entry_dt = trade_data.get('entry_datetime')
        exit_dt = trade_data.get('exit_datetime')
        if entry_dt is not None:
            try:
                entry_dt = pd.to_datetime(entry_dt)
            except Exception:
                entry_dt = None
        if exit_dt is not None:
            try:
                exit_dt = pd.to_datetime(exit_dt)
            except Exception:
                exit_dt = None

        # Prepare the new/updated journal row
        journal_entry = {
            'trade_id': trade_data.get('trade_id'),
            'symbol': meta['symbol'],
            'instrument_type': meta['instrument_type'],
            'position_type': trade_data.get('position_type'),
            'action': trade_data.get('action'),
            'position_state': trade_data.get('position_state'),
            'entry_datetime': entry_dt.strftime('%Y-%m-%d %H:%M:%S') if entry_dt is not None else '',
            'exit_datetime': exit_dt.strftime('%Y-%m-%d %H:%M:%S') if exit_dt is not None else '',
            'entry_price': round(trade_data.get('entry_price', 0) or 0, 2),
            'exit_price': round(trade_data.get('exit_price', 0) or 0, 2),
            'lot_size': trade_data.get('lot_size', 0),
            'profit_loss': round(trade_data.get('profit_loss', 0) or 0, 2),
            'cumulative_pnl': 0.0
        }

        # If CSV exists, try to update an existing row for the same trade_id and symbol when closing
        if os.path.exists(self.trades_csv):
            try:
                df = pd.read_csv(self.trades_csv)
            except Exception:
                df = pd.DataFrame()
        else:
            df = pd.DataFrame()

        updated = False
        tid = journal_entry.get('trade_id')
        sym = journal_entry.get('symbol')
        action = journal_entry.get('action')

        if not df.empty and tid is not None:
            # Prefer to update an existing OPEN/entry row for this trade_id and symbol
            # Consider rows where exit_datetime is empty or NaN as open
            try:
                exit_empty = df['exit_datetime'].isna() | (df['exit_datetime'].astype(str).str.strip() == '')
            except Exception:
                # If column missing or unexpected types, treat all as not empty
                exit_empty = pd.Series([False] * len(df))

            mask_open = (df.get('trade_id') == tid) & (df.get('symbol') == sym) & exit_empty
            if mask_open.any():
                # Update the most recent open row (last index)
                idx = df[mask_open].index[-1]
                if journal_entry['exit_datetime']:
                    df.at[idx, 'exit_datetime'] = journal_entry['exit_datetime']
                if journal_entry['exit_price']:
                    df.at[idx, 'exit_price'] = journal_entry['exit_price']
                # Always update profit/position_state/action on close
                df.at[idx, 'profit_loss'] = journal_entry['profit_loss']
                df.at[idx, 'position_state'] = journal_entry['position_state']
                df.at[idx, 'action'] = journal_entry['action']
                updated = True
            else:
                # No open row found. If this is an entry action, avoid creating duplicates:
                if action == 'entry':
                    try:
                        # Look for an identical open entry (same symbol, position_type and entry_datetime)
                        same_entry_mask = (
                            (df.get('symbol') == sym) &
                            (df.get('action') == 'entry') &
                            (df.get('position_type') == journal_entry.get('position_type')) &
                            ((df.get('entry_datetime').astype(str) == journal_entry.get('entry_datetime')))
                        )
                        if same_entry_mask.any():
                            updated = True  # skip append, entry already exists
                        else:
                            updated = False
                    except Exception:
                        updated = False
                else:
                    # For close without open, fall back to matching any row by trade_id & symbol and update the last one
                    mask_any = (df.get('trade_id') == tid) & (df.get('symbol') == sym)
                    if mask_any.any():
                        idx = df[mask_any].index[-1]
                        if journal_entry['exit_datetime']:
                            df.at[idx, 'exit_datetime'] = journal_entry['exit_datetime']
                        if journal_entry['exit_price']:
                            df.at[idx, 'exit_price'] = journal_entry['exit_price']
                        df.at[idx, 'profit_loss'] = journal_entry['profit_loss']
                        df.at[idx, 'position_state'] = journal_entry['position_state']
                        df.at[idx, 'action'] = journal_entry['action']
                        updated = True

        if not updated:
            # Append new row
            df = pd.concat([df, pd.DataFrame([journal_entry])], ignore_index=True)

        # Recompute cumulative_pnl
        try:
            df['profit_loss'] = pd.to_numeric(df['profit_loss'], errors='coerce').fillna(0.0)
            df['cumulative_pnl'] = df['profit_loss'].cumsum()
        except Exception:
            df['cumulative_pnl'] = 0.0

        # Write back
        df.to_csv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), self.cfg.trades_csv), index=False)
        self.cumulative_pnl = float(df['cumulative_pnl'].iloc[-1]) if not df.empty else 0.0
        self.logger.info(f"Saved trade: {journal_entry.get('trade_id')}, P&L={journal_entry.get('profit_loss')}")

    def summarize(self):
        if not os.path.exists(self.trades_csv):
            self.logger.info("No trades found.")
            return
        journal = pd.read_csv(self.trades_csv)
        if not journal.empty:
            self.logger.info("BACKTEST SUMMARY:")
            self.logger.info(f"Total Trades: {len(journal)}")
            self.logger.info(f"Total P&L: {journal['profit_loss'].sum():.2f}")
            self.logger.info(f"Winning Trades: {len(journal[journal['profit_loss'] > 0])}")
            self.logger.info(f"Losing Trades: {len(journal[journal['profit_loss'] < 0])}")
            self.logger.info(f"Win Rate: {len(journal[journal['profit_loss'] > 0]) / len(journal) * 100:.2f}%")


# ============================================================================
# Example: Adding a new strategy
# ============================================================================
#
# @StrategyRegistry.register
# class MyCustomStrategy(BaseStrategy):
#     @property
#     def name(self) -> str:
#         return 'MY_CUSTOM'
#
#     def __init__(self, app_config=None, **kwargs):
#         self.app_config = app_config
#
#     def initialize(self, historical_df, app_config):
#         pass  # warm-up with history
#
#     def on_candle(self, candle, timestamp):
#         # Return {'signal': 'buy', 'action': 'entry'} or None
#         return None
#
#     def get_state(self):
#         return {}
#


# ============================================================================
# Entry point
# ============================================================================

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Algo Runner")
    parser.add_argument('--config', default='config.xml', help='Path to config XML')
    parser.add_argument('--live', action='store_true', help='Run in live mode')
    parser.add_argument('--list-strategies', action='store_true', help='List registered strategies')
    args = parser.parse_args()

    if args.list_strategies:
        print("Registered strategies:", StrategyRegistry.available())
        sys.exit(0)

    config = AppConfig.from_xml(args.config)
    if args.live:
        config.live = True
    config.db_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), config.db_dir))

    symbol_info = {'symbol': config.symbol, 'instrument_type': config.instrument_type}
    runner = AlgoRunner(symbol_info, config)

    if config.live:
        runner.run_live()
    else:
        runner.run()
