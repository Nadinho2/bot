import pandas as pd
import numpy as np
from typing import Optional, Dict
from loguru import logger
from config.settings import strategy_config
from strategies.base_strategy import BaseStrategy

class EMA_RSI_Futures_Strategy(BaseStrategy):
    def __init__(self):
        self.fast_ema = strategy_config.fast_ema
        self.slow_ema = strategy_config.slow_ema
        self.rsi_period = strategy_config.rsi_period
        self.trend_ema = strategy_config.trend_ema
        
    def add_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        """Add strategy indicators to the DataFrame using pure pandas."""
        if df.empty:
            return df
            
        # EMA calculation
        df['EMA_fast'] = df['close'].ewm(span=self.fast_ema, adjust=False).mean()
        df['EMA_slow'] = df['close'].ewm(span=self.slow_ema, adjust=False).mean()
        
        # RSI calculation
        delta = df['close'].diff()
        gain = (delta.where(delta > 0, 0)).rolling(window=self.rsi_period).mean()
        loss = (-delta.where(delta < 0, 0)).rolling(window=self.rsi_period).mean()
        rs = gain / loss
        df['RSI'] = 100 - (100 / (1 + rs))
        
        if strategy_config.use_trend_filter:
            df['EMA_trend'] = df['close'].ewm(span=self.trend_ema, adjust=False).mean()
            
        # ATR calculation (Moved from check_signals/add_indicators base logic)
        high_low = df['high'] - df['low']
        high_close = np.abs(df['high'] - df['close'].shift())
        low_close = np.abs(df['low'] - df['close'].shift())
        ranges = pd.concat([high_low, high_close, low_close], axis=1)
        true_range = np.max(ranges, axis=1)
        df['ATR'] = true_range.rolling(window=14).mean()
            
        return df

    def check_signals(self, df: pd.DataFrame) -> Optional[str]:
        """
        Check for entry signals.
        Returns 'long', 'short', or None.
        """
        if len(df) < max(self.slow_ema, self.trend_ema if strategy_config.use_trend_filter else 0, strategy_config.rsi_period):
            return None
            
        last_row = df.iloc[-1]
        prev_row = df.iloc[-2]
        
        # 1. EMA Crossover
        ema_cross_up = (prev_row['EMA_fast'] <= prev_row['EMA_slow']) and (last_row['EMA_fast'] > last_row['EMA_slow'])
        ema_cross_down = (prev_row['EMA_fast'] >= prev_row['EMA_slow']) and (last_row['EMA_fast'] < last_row['EMA_slow'])
        
        # 2. RSI Filter (Stricter)
        rsi_long_ok = last_row['RSI'] < strategy_config.rsi_long_threshold
        rsi_short_ok = last_row['RSI'] > strategy_config.rsi_short_threshold
        
        # 3. Trend Filter (200 EMA)
        trend_ok_long = True
        trend_ok_short = True
        if strategy_config.use_trend_filter:
            trend_ok_long = last_row['close'] > last_row['EMA_trend']
            trend_ok_short = last_row['close'] < last_row['EMA_trend']
            
        # Entry Long: Fast crosses above Slow AND RSI < 45 AND Price > 200 EMA
        if ema_cross_up and rsi_long_ok and trend_ok_long:
            return 'long'
            
        # Entry Short: Fast crosses below Slow AND RSI > 55 AND Price < 200 EMA
        if ema_cross_down and rsi_short_ok and trend_ok_short:
            return 'short'
            
        return None

    def check_exit(self, df: pd.DataFrame, position_side: str) -> bool:
        """
        Check for exit signals (opposite EMA crossover).
        """
        if len(df) < 2:
            return False
            
        last_row = df.iloc[-1]
        prev_row = df.iloc[-2]
        
        if position_side == 'long':
            # Exit long if Fast crosses below Slow
            return (prev_row['EMA_fast'] >= prev_row['EMA_slow']) and (last_row['EMA_fast'] < last_row['EMA_slow'])
        elif position_side == 'short':
            # Exit short if Fast crosses above Slow
            return (prev_row['EMA_fast'] <= prev_row['EMA_slow']) and (last_row['EMA_fast'] > last_row['EMA_slow'])
            
        return False
