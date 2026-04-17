import pandas as pd
from typing import Optional
from loguru import logger
from config.settings import trading_config, strategy_config

class RiskManager:
    def __init__(self):
        self.risk_per_trade = trading_config.risk_per_trade
        self.leverage = trading_config.leverage
        self.daily_loss_limit = trading_config.daily_loss_limit
        self.daily_pnl = 0.0
        self.last_reset_date = None

    def reset_daily_pnl(self, current_date):
        """Reset daily PnL if a new day has started."""
        if self.last_reset_date != current_date:
            self.daily_pnl = 0.0
            self.last_reset_date = current_date
            logger.info(f"Daily PnL reset for {current_date}")

    def is_daily_limit_reached(self) -> bool:
        """Check if the daily loss limit has been hit."""
        if self.daily_pnl <= -self.daily_loss_limit:
            logger.warning(f"Daily loss limit ({self.daily_loss_limit*100}%) reached. Trading halted for today.")
            return True
        return False

    def update_pnl(self, pnl: float):
        """Update daily PnL after a trade closes."""
        self.daily_pnl += pnl
        logger.info(f"Daily PnL updated: {self.daily_pnl:.2%}")

    def calculate_position_size(self, balance: float, entry_price: float, stop_loss_price: float) -> float:
        """
        Calculate position size based on risk amount and distance to stop loss.
        Risk = (Entry - SL) * Qty
        Qty = (Balance * Risk%) / |Entry - SL|
        """
        try:
            risk_amount = balance * self.risk_per_trade
            price_risk = abs(entry_price - stop_loss_price)
            
            if price_risk == 0:
                return 0
            
            # Quantity in base currency (e.g., BTC)
            qty = risk_amount / price_risk
            
            # Check if we have enough margin with leverage
            notional_value = qty * entry_price
            required_margin = notional_value / self.leverage
            
            if required_margin > balance:
                logger.warning(f"Calculated margin {required_margin:.2f} exceeds balance {balance:.2f}. Reducing size to max leverage.")
                qty = (balance * self.leverage * 0.95) / entry_price # 95% of max possible to be safe
            
            logger.info(f"💰 Position size calculation: Balance={balance:.2f}, Risk={self.risk_per_trade*100}%, Entry={entry_price}, SL={stop_loss_price}, Qty={qty:.4f}")
            return qty
        except Exception as e:
            logger.error(f"Error calculating position size: {e}")
            return 0

    def get_sl_tp(self, side: str, entry_price: float, df: pd.DataFrame = None, strategy: Optional[object] = None) -> tuple:
        """Calculate Stop Loss and Take Profit prices."""
        # Check if we are using the NYOpen5mScalper specific logic
        if trading_config.strategy_name == "NYOpen5mScalper":
            range_size = float(strategy.get_range_size()) if strategy is not None and hasattr(strategy, "get_range_size") and strategy.get_range_size() else 0.0
            range_size = max(range_size, 1e-8)

            atr_sl_dist = 0.0
            if df is not None and 'ATR' in df.columns:
                atr = float(df['ATR'].iloc[-1])
                atr_sl_dist = strategy_config.ny_atr_multiplier_sl * atr

            sl_distance = float(strategy.get_stop_distance()) if strategy is not None and hasattr(strategy, "get_stop_distance") and strategy.get_stop_distance() else max(strategy_config.ny_sl_range_multiplier * range_size, atr_sl_dist)
            tp_distance = float(strategy.get_target_distance()) if strategy is not None and hasattr(strategy, "get_target_distance") and strategy.get_target_distance() else (
                strategy_config.ny_tp_move if strategy_config.ny_use_fixed_tp else strategy_config.ny_tp_range_multiplier * range_size
            )

            if side == 'long':
                tp = entry_price + tp_distance
                sl = entry_price - sl_distance
            else:
                tp = entry_price - tp_distance
                sl = entry_price + sl_distance
            return sl, tp

        # Default strategy SL/TP logic
        if strategy_config.use_atr_sl_tp and df is not None:
            atr = df['ATR'].iloc[-1]
            if side == 'long':
                sl = entry_price - (atr * strategy_config.atr_multiplier_sl)
                tp = entry_price + (atr * strategy_config.atr_multiplier_tp)
            else:
                sl = entry_price + (atr * strategy_config.atr_multiplier_sl)
                tp = entry_price - (atr * strategy_config.atr_multiplier_tp)
        else:
            if side == 'long':
                sl = entry_price * (1 - strategy_config.sl_percent)
                tp = entry_price * (1 + strategy_config.tp_percent)
            else:
                sl = entry_price * (1 + strategy_config.sl_percent)
                tp = entry_price * (1 - strategy_config.tp_percent)
        
        return sl, tp
