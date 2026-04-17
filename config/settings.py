import os
from dotenv import load_dotenv
from pydantic import BaseModel, Field
from typing import List

# Load environment variables
# Load .env first, then override with .env.local if it exists
load_dotenv(".env")
if os.path.exists(".env.local"):
    load_dotenv(".env.local", override=True)

class ExchangeConfig(BaseModel):
    api_key: str = os.getenv("BYBIT_API_KEY", "")
    api_secret: str = os.getenv("BYBIT_API_SECRET", "")
    test_mode: bool = os.getenv("TEST_MODE", "True").lower() == "true"
    rate_limit: bool = True

class TradingConfig(BaseModel):
    symbols: List[str] = ["BTC/USDT:USDT", "ETH/USDT:USDT", "SOL/USDT:USDT"] # Multiple symbols for more trades
    leverage: int = int(os.getenv("LEVERAGE", "10")) # 8-10x
    margin_mode: str = "ISOLATED" # ISOLATED or CROSS
    risk_per_trade: float = float(os.getenv("RISK_PER_TRADE", "0.01")) # 1%
    daily_loss_limit: float = 0.05 # 5%
    timeframe: str = "5m" # Use 5m for NY Scalper
    strategy_name: str = os.getenv("STRATEGY", "NYOpen5mScalper") # ema_rsi or ny_open_scalper

class StrategyConfig(BaseModel):
    # EMA RSI Settings
    fast_ema: int = 9
    slow_ema: int = 21
    rsi_period: int = 14
    rsi_long_threshold: int = 45 # Stricter
    rsi_short_threshold: int = 55 # Stricter
    trend_ema: int = 200
    use_trend_filter: bool = True
    
    # NY Scalper Settings
    ny_tp_move: float = 600.0 # Fixed TP move if enabled
    ny_use_fixed_tp: bool = False # If True, use ny_tp_move instead of dynamic range TP
    ny_volume_multiplier: float = 1.2 # 2nd candle volume > multiplier * avg20
    ny_tp_range_multiplier: float = 1.4 # Dynamic TP = multiplier * first 10m range
    ny_sl_range_multiplier: float = 0.9 # Dynamic SL floor = multiplier * first 10m range
    ny_atr_multiplier_sl: float = 1.5
    ny_trailing_distance_multiplier: float = 0.5 # Trail by 50% of first 10m range
    ny_min_body_ratio: float = 0.35 # 2nd candle body / total range must exceed this
    ny_min_range_atr_ratio: float = 0.8 # 10m range must be >= ratio * ATR
    ny_trend_ema_period: int = 50 # Directional filter EMA period
    
    # Global SL/TP Defaults
    tp_percent: float = 0.05
    sl_percent: float = 0.025
    use_atr_sl_tp: bool = True
    atr_period: int = 14
    atr_multiplier_tp: float = 3.0
    atr_multiplier_sl: float = 1.5
    use_trailing_stop: bool = True
    trailing_stop_activation: float = 0.02 # 2% profit to activate
    trailing_stop_distance: float = 0.01 # 1% trailing distance
    min_hold_candles: int = 3 # Minimum candles to hold

exchange_config = ExchangeConfig()
trading_config = TradingConfig()
strategy_config = StrategyConfig()
