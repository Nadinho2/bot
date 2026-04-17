import pandas as pd
import numpy as np
from loguru import logger
from strategies.ema_rsi_strategy import EMA_RSI_Futures_Strategy
from strategies.ny_open_scalper import NYOpen5mScalper
from strategies.base_strategy import BaseStrategy
from config.settings import strategy_config, trading_config

class SimpleBacktester:
    def __init__(self, initial_balance: float = 10000):
        self.initial_balance = initial_balance
        self.strategy = self._get_strategy()

    def _get_strategy(self) -> BaseStrategy:
        if trading_config.strategy_name == "NYOpen5mScalper":
            return NYOpen5mScalper()
        return EMA_RSI_Futures_Strategy()

    def run(self, df: pd.DataFrame, symbol: str):
        """Run backtest on provided data."""
        logger.info(f"Starting backtest for {symbol}...")
        
        df = self.strategy.add_indicators(df)
        df = df.dropna()
        
        balance = self.initial_balance
        position = 0 # 1 for long, -1 for short, 0 for none
        entry_price = 0
        entry_idx = 0
        sl_price = 0
        tp_price = 0
        max_price_since_entry = 0
        trades = []
        
        for i in range(1, len(df)):
            current_row = df.iloc[i]
            current_date = current_row['timestamp'].date()
            
            # 1. Check Exit
            if position != 0:
                # Minimum hold time check
                candles_held = i - entry_idx
                
                exit_signal = False
                exit_reason = ""
                
                if position == 1:
                    max_price_since_entry = max(max_price_since_entry, current_row['high'])
                    
                    # Trailing Stop for NY Scalper
                    if trading_config.strategy_name == "NYOpen5mScalper":
                        range_size = max(float(self.strategy.get_range_size() or 0), 1e-8) if hasattr(self.strategy, "get_range_size") else 0
                        target_distance = float(self.strategy.get_target_distance() or 0) if hasattr(self.strategy, "get_target_distance") else 0
                        trailing_activation = 0.5 * target_distance
                        trailing_distance = strategy_config.ny_trailing_distance_multiplier * range_size
                        profit_move = max_price_since_entry - entry_price
                        if trailing_activation > 0 and trailing_distance > 0 and profit_move >= trailing_activation:
                            trail_sl = max_price_since_entry - trailing_distance
                            sl_price = max(sl_price, trail_sl)
                    elif strategy_config.use_trailing_stop:
                        profit_pct = (current_row['close'] - entry_price) / entry_price
                        if profit_pct >= strategy_config.trailing_stop_activation:
                            trail_sl = max_price_since_entry * (1 - strategy_config.trailing_stop_distance)
                            sl_price = max(sl_price, trail_sl)

                    if current_row['low'] <= sl_price:
                        exit_signal, exit_reason, exit_price = True, "Stop Loss", sl_price
                    elif current_row['high'] >= tp_price:
                        exit_signal, exit_reason, exit_price = True, "Take Profit", tp_price
                    elif trading_config.strategy_name == "NYOpen5mScalper":
                        ts = current_row['timestamp']
                        if ts.tzinfo is None:
                            ts = self.strategy.utc_tz.localize(ts)
                        if ts.astimezone(self.strategy.ny_tz).time() >= self.strategy.end_time_ny:
                            exit_signal, exit_reason, exit_price = True, "Session End", current_row['close']
                    elif candles_held >= strategy_config.min_hold_candles and self.strategy.check_exit(df.iloc[:i+1], 'long'):
                        exit_signal, exit_reason, exit_price = True, "Strategy Exit", current_row['close']
                        
                elif position == -1:
                    max_price_since_entry = min(max_price_since_entry, current_row['low']) # Reuse variable for convenience
                    
                    # Trailing Stop for NY Scalper (short)
                    if trading_config.strategy_name == "NYOpen5mScalper":
                        range_size = max(float(self.strategy.get_range_size() or 0), 1e-8) if hasattr(self.strategy, "get_range_size") else 0
                        target_distance = float(self.strategy.get_target_distance() or 0) if hasattr(self.strategy, "get_target_distance") else 0
                        trailing_activation = 0.5 * target_distance
                        trailing_distance = strategy_config.ny_trailing_distance_multiplier * range_size
                        profit_move = entry_price - max_price_since_entry
                        if trailing_activation > 0 and trailing_distance > 0 and profit_move >= trailing_activation:
                            trail_sl = max_price_since_entry + trailing_distance
                            sl_price = min(sl_price, trail_sl)
                    elif strategy_config.use_trailing_stop:
                        profit_pct = (entry_price - current_row['close']) / entry_price
                        if profit_pct >= strategy_config.trailing_stop_activation:
                            trail_sl = max_price_since_entry * (1 + strategy_config.trailing_stop_distance)
                            sl_price = min(sl_price, trail_sl)

                    if current_row['high'] >= sl_price:
                        exit_signal, exit_reason, exit_price = True, "Stop Loss", sl_price
                    elif current_row['low'] <= tp_price:
                        exit_signal, exit_reason, exit_price = True, "Take Profit", tp_price
                    elif trading_config.strategy_name == "NYOpen5mScalper":
                        ts = current_row['timestamp']
                        if ts.tzinfo is None:
                            ts = self.strategy.utc_tz.localize(ts)
                        if ts.astimezone(self.strategy.ny_tz).time() >= self.strategy.end_time_ny:
                            exit_signal, exit_reason, exit_price = True, "Session End", current_row['close']
                    elif candles_held >= strategy_config.min_hold_candles and self.strategy.check_exit(df.iloc[:i+1], 'short'):
                        exit_signal, exit_reason, exit_price = True, "Strategy Exit", current_row['close']

                if exit_signal:
                    pnl_pct = (exit_price - entry_price) / entry_price if position == 1 else (entry_price - exit_price) / entry_price
                    
                    # Risk-based position sizing in backtest (1% of balance)
                    risk_amount = balance * 0.01
                    price_risk = abs(entry_price - sl_price)
                    if price_risk > 0:
                        qty = risk_amount / price_risk
                        balance += (exit_price - entry_price if position == 1 else entry_price - exit_price) * qty
                    else:
                        balance *= (1 + pnl_pct * 8) # Fallback to 8x leverage
                    trades.append({
                        'date': current_row['timestamp'],
                        'side': 'long' if position == 1 else 'short',
                        'entry': entry_price,
                        'exit': exit_price,
                        'pnl': pnl_pct,
                        'balance': balance,
                        'reason': exit_reason
                    })
                    position = 0

            # 2. Check Entry
            if position == 0:
                signal = self.strategy.check_signals(df.iloc[:i+1])
                if signal:
                    position = 1 if signal == 'long' else -1
                    entry_price = current_row['close']
                    entry_idx = i
                    max_price_since_entry = entry_price
                    
                    # Strategy-specific SL/TP
                    if trading_config.strategy_name == "NYOpen5mScalper" and hasattr(self.strategy, "get_range_size"):
                        range_size = max(float(self.strategy.get_range_size() or 0), 1e-8)
                        atr_sl_dist = float(current_row['ATR']) * strategy_config.ny_atr_multiplier_sl
                        sl_distance = float(self.strategy.get_stop_distance() or max(strategy_config.ny_sl_range_multiplier * range_size, atr_sl_dist))
                        tp_distance = float(self.strategy.get_target_distance() or (strategy_config.ny_tp_move if strategy_config.ny_use_fixed_tp else strategy_config.ny_tp_range_multiplier * range_size))
                        if signal == 'long':
                            sl_price = entry_price - sl_distance
                            tp_price = entry_price + tp_distance
                        else:
                            sl_price = entry_price + sl_distance
                            tp_price = entry_price - tp_distance
                    else:
                        atr = current_row['ATR']
                        if signal == 'long':
                            sl_price = entry_price - (atr * strategy_config.atr_multiplier_sl)
                            tp_price = entry_price + (atr * strategy_config.atr_multiplier_tp)
                        else:
                            sl_price = entry_price + (atr * strategy_config.atr_multiplier_sl)
                            tp_price = entry_price - (atr * strategy_config.atr_multiplier_tp)

        return self.report(trades)

    def report(self, trades):
        if not trades:
            logger.warning("No trades executed during backtest.")
            return {
                'trades': 0,
                'win_rate': 0.0,
                'total_pnl': 0.0,
                'final_balance': self.initial_balance,
                'profit_factor': 0.0,
                'sharpe': 0.0,
                'max_drawdown': 0.0,
            }
            
        df_trades = pd.DataFrame(trades)
        df_trades['returns'] = df_trades['pnl']
        
        total_trades = len(df_trades)
        win_rate = (df_trades['pnl'] > 0).mean()
        total_pnl = (df_trades['balance'].iloc[-1] - self.initial_balance) / self.initial_balance
        
        # Sharpe Ratio (simplified)
        sharpe = np.sqrt(total_trades) * df_trades['returns'].mean() / df_trades['returns'].std() if df_trades['returns'].std() != 0 else 0
        
        # Max Drawdown
        df_trades['cum_max'] = df_trades['balance'].cummax()
        df_trades['drawdown'] = (df_trades['balance'] - df_trades['cum_max']) / df_trades['cum_max']
        max_dd = df_trades['drawdown'].min()
        
        # Profit Factor
        gross_profit = df_trades[df_trades['pnl'] > 0]['pnl'].sum()
        gross_loss = abs(df_trades[df_trades['pnl'] < 0]['pnl'].sum())
        profit_factor = gross_profit / gross_loss if gross_loss != 0 else float('inf')
        
        logger.info(f"--- 📊 Comprehensive Backtest Report ({total_trades} trades) ---")
        logger.info(f"Win Rate: {win_rate:.2%}")
        logger.info(f"Total PnL: {total_pnl:.2%}")
        logger.info(f"Final Balance: ${df_trades['balance'].iloc[-1]:.2f}")
        logger.info(f"Profit Factor: {profit_factor:.2f}")
        logger.info(f"Sharpe Ratio: {sharpe:.2f}")
        logger.info(f"Max Drawdown: {max_dd:.2%}")
        logger.info(f"--------------------------------------------------")
        safe_sharpe = float(sharpe) if np.isfinite(sharpe) else 0.0
        safe_max_dd = float(max_dd) if np.isfinite(max_dd) else 0.0
        safe_total_pnl = float(total_pnl) if np.isfinite(total_pnl) else 0.0
        safe_win_rate = float(win_rate) if np.isfinite(win_rate) else 0.0
        safe_final_balance = float(df_trades['balance'].iloc[-1]) if np.isfinite(df_trades['balance'].iloc[-1]) else float(self.initial_balance)
        safe_pf = float(profit_factor) if np.isfinite(profit_factor) else 999.0
        return {
            'trades': int(total_trades),
            'win_rate': safe_win_rate,
            'total_pnl': safe_total_pnl,
            'final_balance': safe_final_balance,
            'profit_factor': safe_pf,
            'sharpe': safe_sharpe,
            'max_drawdown': safe_max_dd,
        }
