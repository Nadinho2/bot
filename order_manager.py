import ccxt
from typing import Optional, Dict
from loguru import logger
from config.settings import trading_config

class OrderManager:
    def __init__(self, exchange: ccxt.Exchange):
        self.exchange = exchange
        self.initialized_symbols = set()
        self.leverage_set = False

    def _is_leverage_already_set(self, error: Exception) -> bool:
        """Return True when exchange says leverage is unchanged."""
        message = str(error).lower()
        if "leverage not modified" in message:
            return True
        return "110043" in message

    def set_leverage_and_margin(self, symbol: str):
        """Set leverage and margin mode for the symbol once."""
        if symbol in self.initialized_symbols:
            return

        try:
            # For Bybit V5, we need to specify category
            params = {'category': 'linear'}
            
            # Set leverage
            if not self.leverage_set:
                try:
                    response = self.exchange.set_leverage(trading_config.leverage, symbol, params)
                    ret_code = str((response or {}).get('retCode', ''))
                    ret_message = str((response or {}).get('retMsg', '')).lower()
                    if ret_code == '110043' or 'leverage not modified' in ret_message:
                        logger.info(f"Leverage already set to {trading_config.leverage}x for {symbol}")
                    else:
                        logger.info(f"Leverage set to {trading_config.leverage}x for {symbol}")
                    self.leverage_set = True
                except Exception as e:
                    if self._is_leverage_already_set(e):
                        logger.info(f"Leverage already set to {trading_config.leverage}x for {symbol}")
                        self.leverage_set = True
                    else:
                        logger.error(f"Error setting leverage for {symbol}: {e}")
            
            # Set margin mode
            try:
                self.exchange.set_margin_mode(trading_config.margin_mode, symbol, params)
                logger.info(f"Margin mode set to {trading_config.margin_mode} for {symbol}")
            except Exception as e:
                # Catch margin mode already set errors
                logger.debug(f"Margin mode already set or not supported for {symbol}: {e}")

            # Set position mode (One-way)
            try:
                # Bybit V5 position mode: 0 for one-way, 3 for hedge
                self.exchange.set_position_mode(False, symbol, params) 
                logger.info(f"Position mode set to One-way for {symbol}")
            except Exception as e:
                logger.debug(f"Position mode already set or not supported for {symbol}: {e}")
            
            self.initialized_symbols.add(symbol)
                
        except Exception as e:
            logger.error(f"Error during initialization for {symbol}: {e}")

    def place_market_order(self, symbol: str, side: str, amount: float, sl: float = None, tp: float = None):
        """Place a market order with optional SL/TP."""
        try:
            logger.info(f"Placing market {side} order for {symbol}, amount: {amount}")
            
            params = {'category': 'linear'}
            if sl:
                params['stopLoss'] = sl
            if tp:
                params['takeProfit'] = tp
                
            order = self.exchange.create_market_order(symbol, side, amount, params)
            logger.success(f"Order placed: {order['id']}")
            return order
        except Exception as e:
            logger.error(f"Error placing market order for {symbol}: {e}")
            return None

    def close_position(self, symbol: str, side: str, amount: float):
        """Close an existing position."""
        try:
            # If we were long, we sell to close. If we were short, we buy to close.
            close_side = 'sell' if side == 'long' else 'buy'
            logger.info(f"Closing {side} position for {symbol}, amount: {amount}")
            
            params = {'category': 'linear', 'reduceOnly': True}
            order = self.exchange.create_market_order(symbol, close_side, amount, params)
            logger.success(f"Position closed: {order['id']}")
            return order
        except Exception as e:
            logger.error(f"Error closing position for {symbol}: {e}")
            return None

    def get_position(self, symbol: str) -> Optional[Dict]:
        """Fetch current position for a symbol."""
        try:
            params = {'category': 'linear'}
            positions = self.exchange.fetch_positions([symbol], params)
            for pos in positions:
                if pos['symbol'] == symbol and float(pos['contracts']) > 0:
                    return pos
            return None
        except Exception as e:
            logger.error(f"Error fetching position for {symbol}: {e}")
            return None
