import ccxt
import pandas as pd
from typing import List, Optional
from loguru import logger
from config.settings import exchange_config

class DataFetcher:
    def __init__(self, exchange_id: str = 'bybit'):
        self.exchange_id = exchange_id
        self.exchange = self._init_exchange()
        # Pre-load markets to ensure symbol resolution works correctly
        try:
            self.exchange.load_markets()
        except Exception as e:
            logger.error(f"Error loading markets: {e}")
        
    def _init_exchange(self):
        exchange_class = getattr(ccxt, self.exchange_id)
        exchange = exchange_class({
            'apiKey': exchange_config.api_key,
            'secret': exchange_config.api_secret,
            'enableRateLimit': exchange_config.rate_limit,
            'options': {
                'defaultType': 'swap', # Use swap for perpetuals
            }
        })
        
        if exchange_config.test_mode:
            if hasattr(exchange, 'enable_demo_trading'):
                exchange.enable_demo_trading(True)
            logger.info("🚀 RUNNING IN BYBIT FUTURES DEMO TRADING MODE - NO REAL MONEY AT RISK")
        
        return exchange

    def fetch_ohlcv(self, symbol: str, timeframe: str = '1h', limit: int = 500, since: Optional[int] = None) -> pd.DataFrame:
        """Fetch OHLCV data and return as a pandas DataFrame. Supports fetching more than 1000 candles."""
        try:
            logger.debug(f"Fetching {limit} candles for {symbol} on {timeframe}")
            
            # For Bybit V5, ensure we are targeting the linear category for USDT perpetuals
            params = {}
            if self.exchange_id == 'bybit':
                params['category'] = 'linear'
            
            # If since is not provided and we want many candles, calculate it to get older data
            if since is None and limit > 1000:
                # Approximate calculation based on timeframe
                tf_ms = self.exchange.parse_timeframe(timeframe) * 1000
                since = self.exchange.milliseconds() - (limit * tf_ms)
            
            # Pagination for more than 1000 candles (default max for many exchanges)
            all_ohlcv = []
            remaining = limit
            current_since = since
            
            while remaining > 0:
                chunk_limit = min(remaining, 1000)
                ohlcv_chunk = self.exchange.fetch_ohlcv(symbol, timeframe, since=current_since, limit=chunk_limit, params=params)
                if not ohlcv_chunk:
                    break
                
                all_ohlcv.extend(ohlcv_chunk)
                remaining -= len(ohlcv_chunk)
                
                # Update 'current_since' to the timestamp of the last candle + 1ms to get next set
                current_since = ohlcv_chunk[-1][0] + 1
                
                # If we got less than the chunk limit, we probably hit the end
                if len(ohlcv_chunk) < chunk_limit:
                    break
            
            if not all_ohlcv:
                return pd.DataFrame()
                
            # Keep only the last 'limit' candles if we over-fetched
            all_ohlcv = all_ohlcv[-limit:]
                
            df = pd.DataFrame(all_ohlcv, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
            df['timestamp'] = pd.to_datetime(df['timestamp'], unit='ms')
            return df
        except Exception as e:
            logger.error(f"Error fetching OHLCV for {symbol}: {e}")
            return pd.DataFrame()

    def get_market_info(self, symbol: str):
        """Get market information for a symbol."""
        try:
            markets = self.exchange.load_markets()
            return markets.get(symbol)
        except Exception as e:
            logger.error(f"Error fetching market info for {symbol}: {e}")
            return None

    def fetch_balance(self, quote_currency: str = 'USDT'):
        """Fetch account balance for a specific currency."""
        try:
            params = {}
            if self.exchange_id == 'bybit':
                params['accountType'] = 'UNIFIED' # Most Bybit V5 accounts are unified
                
            balance = self.exchange.fetch_balance(params)
            return balance.get('total', {}).get(quote_currency, 0)
        except Exception as e:
            logger.error(f"Error fetching balance: {e}")
            return 0
