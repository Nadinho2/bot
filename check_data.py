import ccxt
import os
from dotenv import load_dotenv

load_dotenv(".env.local")

exchange = ccxt.bybit({
    'apiKey': os.getenv("BYBIT_API_KEY"),
    'secret': os.getenv("BYBIT_API_SECRET"),
})
exchange.enable_demo_trading(True)

symbol = 'BTC/USDT:USDT'
timeframe = '5m'
# Try to fetch candles from 30 days ago
since = exchange.milliseconds() - 30 * 24 * 60 * 60 * 1000 
ohlcv = exchange.fetch_ohlcv(symbol, timeframe, since=since, limit=100)

if ohlcv:
    import datetime
    first_date = datetime.datetime.fromtimestamp(ohlcv[0][0]/1000)
    print(f"Earliest candle found: {first_date}")
    print(f"Number of candles fetched: {len(ohlcv)}")
else:
    print("No candles found for that period.")
