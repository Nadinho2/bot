import time
import argparse
from loguru import logger
from data_fetcher import DataFetcher
from strategies.ema_rsi_strategy import EMA_RSI_Futures_Strategy
from strategies.ny_open_scalper import NYOpen5mScalper
from strategies.base_strategy import BaseStrategy
from order_manager import OrderManager
from risk_manager import RiskManager
from config.settings import trading_config, exchange_config
from backtester.simple_backtester import SimpleBacktester

def get_strategy(strategy_name: str) -> BaseStrategy:
    """Factory to get the selected strategy."""
    if strategy_name == "NYOpen5mScalper":
        return NYOpen5mScalper()
    else:
        return EMA_RSI_Futures_Strategy()

def run_live(data_fetcher: DataFetcher, strategy: BaseStrategy, order_manager: OrderManager, risk_manager: RiskManager):
    logger.info("Starting live/paper trading loop...")
    
    # Initial setup for all symbols
    for symbol in trading_config.symbols:
        order_manager.set_leverage_and_margin(symbol)

    while True:
        try:
            # 0. Daily reset and loss limit check
            current_date = time.strftime("%Y-%m-%d")
            risk_manager.reset_daily_pnl(current_date)
            
            if risk_manager.is_daily_limit_reached():
                logger.warning("Daily loss limit hit. Sleeping for 1 hour...")
                time.sleep(3600)
                continue

            for symbol in trading_config.symbols:
                # 1. Fetch data
                df = data_fetcher.fetch_ohlcv(symbol, timeframe=trading_config.timeframe)
                if df.empty:
                    continue
                
                # 2. Add indicators
                df = strategy.add_indicators(df)
                
                # 3. Check for existing position
                position = order_manager.get_position(symbol)
                
                if position:
                    side = position['side'] # 'long' or 'short'
                    amount = float(position['contracts'])
                    entry_price = float(position['entryPrice'])
                    
                    # Trailing Stop and Exit logic (Handled by strategy.check_exit)
                    if strategy.check_exit(df, side):
                        logger.info(f"Exit signal for {symbol} {side}")
                        order_manager.close_position(symbol, side, amount)
                        
                        # Update daily pnl (simplified for live)
                        current_price = df['close'].iloc[-1]
                        pnl_pct = (current_price - entry_price) / entry_price if side == 'long' else (entry_price - current_price) / entry_price
                        risk_manager.update_pnl(pnl_pct * trading_config.leverage)
                else:
                    # Check for entry signal
                    signal = strategy.check_signals(df)
                    if signal:
                        logger.info(f"Entry signal for {symbol}: {signal}")
                        
                        # Calculate risk and position size
                        balance = data_fetcher.fetch_balance()
                        current_price = df['close'].iloc[-1]
                        
                        sl, tp = risk_manager.get_sl_tp(signal, current_price, df, strategy=strategy)
                        qty = risk_manager.calculate_position_size(balance, current_price, sl)
                        
                        if qty > 0:
                            order_manager.place_market_order(symbol, 'buy' if signal == 'long' else 'sell', qty, sl, tp)
                        else:
                            logger.warning(f"Calculated quantity for {symbol} is 0. Skipping.")

            # Wait for next candle (simplified)
            logger.debug("Sleeping for 60 seconds...")
            time.sleep(60)
            
        except KeyboardInterrupt:
            logger.info("Shutting down bot...")
            break
        except Exception as e:
            logger.error(f"Error in main loop: {e}")
            time.sleep(10)

def main():
    parser = argparse.ArgumentParser(description="Bybit Futures Trading Bot")
    parser.add_argument('--mode', type=str, choices=['backtest', 'live'], default='live', help='Run mode: backtest or live')
    args = parser.parse_args()

    # Initialize components
    data_fetcher = DataFetcher()
    strategy = get_strategy(trading_config.strategy_name)
    risk_manager = RiskManager()
    order_manager = OrderManager(data_fetcher.exchange)

    logger.info(f"Loaded strategy: {trading_config.strategy_name}")

    if args.mode == 'backtest':
        backtester = SimpleBacktester()
        for symbol in trading_config.symbols:
            # Pull 20000+ candles for deeper backtest.
            df = data_fetcher.fetch_ohlcv(symbol, timeframe=trading_config.timeframe, limit=25000)
            if not df.empty:
                backtester.run(df, symbol)
            else:
                logger.error(f"No data for backtesting {symbol}")
    else:
        run_live(data_fetcher, strategy, order_manager, risk_manager)

if __name__ == "__main__":
    # Configure logger
    logger.add("logs/bot.log", rotation="500 MB", level="INFO")
    main()
