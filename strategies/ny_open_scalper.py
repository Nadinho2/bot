import pandas as pd
import pytz
from datetime import time as dt_time
from typing import Optional
from loguru import logger
from strategies.base_strategy import BaseStrategy
from config.settings import strategy_config

class NYOpen5mScalper(BaseStrategy):
    def __init__(self):
        # Timezone setup
        self.ny_tz = pytz.timezone('America/New_York')
        self.utc_tz = pytz.utc
        
        # Session in NY Time: 9:30 AM to 11:00 AM ET (corresponds to 13:30-15:00 UTC usually)
        self.start_time_ny = dt_time(9, 30)
        self.end_time_ny = dt_time(11, 0)
        
        self.trade_taken_today = False
        self.last_trade_date = None
        self.opening_range_high = None
        self.opening_range_low = None
        self.first_candle_high = None
        self.first_candle_low = None
        self.current_range_size = None
        self.current_tp_distance = None
        self.current_sl_distance = None
        
        # Trade tracking
        self.entry_price = 0
        self.sl_price = 0
        self.max_price_since_entry = 0
        self.trailing_active = False

    def get_range_size(self) -> Optional[float]:
        """Return first 10-minute NY range size for risk calculations."""
        return self.current_range_size

    def get_target_distance(self) -> Optional[float]:
        return self.current_tp_distance

    def get_stop_distance(self) -> Optional[float]:
        return self.current_sl_distance

    def check_signals(self, df: pd.DataFrame) -> Optional[str]:
        """
        10-minute NY open twist:
        1. Observe first 5m candle (9:30-9:35 ET).
        2. At close of second candle (9:35-9:40 ET), signal by candle color.
        3. Volume filter: second candle volume > 1.3x avg of previous 20 candles.
        4. Only one trade per NY day.
        """
        min_rows = max(22, strategy_config.ny_trend_ema_period + 5)
        if len(df) < min_rows:
            return None
            
        last_candle = df.iloc[-1]
        candle_time_utc = last_candle['timestamp']
        
        # Ensure timestamp is timezone-aware (usually UTC from CCXT)
        if candle_time_utc.tzinfo is None:
            candle_time_utc = self.utc_tz.localize(candle_time_utc)
            
        # Convert to NY Time
        candle_time_ny = candle_time_utc.astimezone(self.ny_tz)
        current_date_ny = candle_time_ny.date()
        if candle_time_ny.weekday() >= 5:
            return None
        
        # Reset daily flag based on NY Date
        if self.last_trade_date != current_date_ny:
            logger.debug(f"New NY Trading Day: {current_date_ny}. Resetting session flags.")
            self.trade_taken_today = False
            self.last_trade_date = current_date_ny
            self.trailing_active = False
            self.max_price_since_entry = 0
            self.entry_price = 0
            self.sl_price = 0
            self.opening_range_high = None
            self.opening_range_low = None
            self.first_candle_high = None
            self.first_candle_low = None
            self.current_range_size = None
            self.current_tp_distance = None
            self.current_sl_distance = None

        if self.trade_taken_today:
            return None

        # Capture first 5m candle (9:30-9:35 ET).
        if candle_time_ny.hour == 9 and candle_time_ny.minute == 30:
            self.first_candle_high = float(last_candle['high'])
            self.first_candle_low = float(last_candle['low'])
            logger.info(f"First 5m candle captured for {current_date_ny}: high={self.first_candle_high:.2f}, low={self.first_candle_low:.2f}")
            return None

        # Signal is allowed only on second 5m candle close (candle opened at 9:35).
        if not (candle_time_ny.hour == 9 and candle_time_ny.minute == 35):
            return None

        if self.first_candle_high is None or self.first_candle_low is None:
            return None

        # First 10-minute range: high/low across first and second 5m candles.
        self.opening_range_high = max(self.first_candle_high, float(last_candle['high']))
        self.opening_range_low = min(self.first_candle_low, float(last_candle['low']))
        self.current_range_size = self.opening_range_high - self.opening_range_low
        if self.current_range_size <= 0:
            return None

        atr = float(last_candle['ATR']) if 'ATR' in last_candle else 0.0
        if atr > 0 and self.current_range_size < (strategy_config.ny_min_range_atr_ratio * atr):
            logger.info(
                f"Second 5m signal skipped ({current_date_ny}): range {self.current_range_size:.2f} < "
                f"{strategy_config.ny_min_range_atr_ratio:.2f}x ATR {atr:.2f}"
            )
            return None

        second_candle_range = max(float(last_candle['high']) - float(last_candle['low']), 1e-8)
        second_candle_body = abs(float(last_candle['close']) - float(last_candle['open']))
        body_ratio = second_candle_body / second_candle_range
        if body_ratio < strategy_config.ny_min_body_ratio:
            logger.info(
                f"Second 5m signal skipped ({current_date_ny}): body ratio {body_ratio:.2f} < "
                f"{strategy_config.ny_min_body_ratio:.2f}"
            )
            return None

        prev_20_avg_vol = float(df.iloc[-21:-1]['volume'].mean())
        second_candle_volume = float(last_candle['volume'])
        has_volume_confirmation = prev_20_avg_vol > 0 and second_candle_volume > (strategy_config.ny_volume_multiplier * prev_20_avg_vol)
        if not has_volume_confirmation:
            logger.info(
                f"Second 5m candle volume filter failed ({current_date_ny}): "
                f"{second_candle_volume:.2f} <= {strategy_config.ny_volume_multiplier:.2f}x avg20 {prev_20_avg_vol:.2f}"
            )
            return None

        self.current_sl_distance = max(
            strategy_config.ny_sl_range_multiplier * self.current_range_size,
            strategy_config.ny_atr_multiplier_sl * atr
        )
        if strategy_config.ny_use_fixed_tp:
            self.current_tp_distance = strategy_config.ny_tp_move
        else:
            self.current_tp_distance = strategy_config.ny_tp_range_multiplier * self.current_range_size

        close_price = float(last_candle['close'])
        open_price = float(last_candle['open'])
        trend_ema = float(df['close'].ewm(span=strategy_config.ny_trend_ema_period, adjust=False).mean().iloc[-1])
        if close_price > open_price:
            if close_price < trend_ema:
                logger.info(
                    f"Second 5m candle GREEN but below EMA{strategy_config.ny_trend_ema_period} ({close_price:.2f} < {trend_ema:.2f})"
                )
                return None
            self.trade_taken_today = True
            self.entry_price = close_price
            self.max_price_since_entry = close_price
            self.trailing_active = False
            logger.success("Second 5m candle (10-min mark) closed GREEN -> SIGNAL LONG")
            return 'long'
        if close_price < open_price:
            if close_price > trend_ema:
                logger.info(
                    f"Second 5m candle RED but above EMA{strategy_config.ny_trend_ema_period} ({close_price:.2f} > {trend_ema:.2f})"
                )
                return None
            self.trade_taken_today = True
            self.entry_price = close_price
            self.max_price_since_entry = close_price
            self.trailing_active = False
            logger.success("Second 5m candle (10-min mark) closed RED -> SIGNAL SHORT")
            return 'short'

        return None

    def check_exit(self, df: pd.DataFrame, position_side: str) -> bool:
        """Exit on session end or trailing stop."""
        if df.empty or self.entry_price == 0:
            return False
            
        last_row = df.iloc[-1]
        last_time_utc = last_row['timestamp']
        
        if last_time_utc.tzinfo is None:
            last_time_utc = self.utc_tz.localize(last_time_utc)
            
        last_time_ny = last_time_utc.astimezone(self.ny_tz)
        
        # 1. Session End Exit (NY Time)
        if last_time_ny.time() >= self.end_time_ny:
            logger.info(f"⏰ Session ended at {last_time_ny} ET. Closing position.")
            self.entry_price = 0 # Reset
            return True
            
        # 2. Trailing Stop Logic (Internal)
        if not self.current_tp_distance or not self.current_range_size:
            return False
        trailing_activation = 0.5 * self.current_tp_distance
        trailing_distance = strategy_config.ny_trailing_distance_multiplier * self.current_range_size

        if position_side == 'long':
            self.max_price_since_entry = max(self.max_price_since_entry, last_row['high'])
            profit_move = self.max_price_since_entry - self.entry_price
            
            if profit_move >= trailing_activation:
                if not self.trailing_active:
                    logger.info(f"🛡️ Trailing Stop activated for LONG at price {self.max_price_since_entry}")
                    self.trailing_active = True
                
                new_sl = self.max_price_since_entry - trailing_distance
                if new_sl > self.sl_price:
                    self.sl_price = new_sl
                    logger.debug(f"📈 Updating LONG trailing SL to {self.sl_price}")
            
            if last_row['low'] <= self.sl_price:
                logger.info(f"🛑 LONG hit trailing SL at {self.sl_price}")
                self.entry_price = 0 # Reset
                return True
                
        elif position_side == 'short':
            # Use max_price_since_entry for min price tracking for shorts
            self.max_price_since_entry = min(self.max_price_since_entry, last_row['low'])
            profit_move = self.entry_price - self.max_price_since_entry
            
            if profit_move >= trailing_activation:
                if not self.trailing_active:
                    logger.info(f"🛡️ Trailing Stop activated for SHORT at price {self.max_price_since_entry}")
                    self.trailing_active = True
                
                new_sl = self.max_price_since_entry + trailing_distance
                if new_sl < self.sl_price:
                    self.sl_price = new_sl
                    logger.debug(f"📉 Updating SHORT trailing SL to {self.sl_price}")

            if last_row['high'] >= self.sl_price:
                logger.info(f"🛑 SHORT hit trailing SL at {self.sl_price}")
                self.entry_price = 0 # Reset
                return True
            
        return False
