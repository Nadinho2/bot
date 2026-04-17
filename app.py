import threading
import time

from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from loguru import logger

from data_fetcher import DataFetcher
from backtester.simple_backtester import SimpleBacktester
from config.settings import trading_config
from main import get_strategy
from order_manager import OrderManager
from risk_manager import RiskManager

app = FastAPI(title="Trading Bot App", version="1.0.0")

# Keep log file behavior consistent with CLI mode.
logger.add("/tmp/bot.log", rotation="500 MB", level="INFO", enqueue=True)

live_state = {
    "running": False,
    "started_at": None,
    "last_error": None,
}
live_activity = {
    "symbols": {
        symbol: {
            "last_signal": None,
            "last_order": None,
            "last_position": None,
            "last_update": None,
            "last_error": None,
        }
        for symbol in trading_config.symbols
    }
}
live_stop_event = threading.Event()
live_thread = None


def _live_worker(stop_event: threading.Event):
    data_fetcher = DataFetcher()
    strategy = get_strategy(trading_config.strategy_name)
    risk_manager = RiskManager()
    order_manager = OrderManager(data_fetcher.exchange)
    logger.info("Live demo loop started from app UI.")

    for symbol in trading_config.symbols:
        order_manager.set_leverage_and_margin(symbol)

    while not stop_event.is_set():
        try:
            current_date = time.strftime("%Y-%m-%d")
            risk_manager.reset_daily_pnl(current_date)

            if risk_manager.is_daily_limit_reached():
                if stop_event.wait(60):
                    break
                continue

            for symbol in trading_config.symbols:
                if stop_event.is_set():
                    break

                df = data_fetcher.fetch_ohlcv(symbol, timeframe=trading_config.timeframe)
                if df.empty:
                    continue
                df = strategy.add_indicators(df)
                position = order_manager.get_position(symbol)
                symbol_state = live_activity["symbols"][symbol]
                symbol_state["last_update"] = time.strftime("%Y-%m-%d %H:%M:%S")

                if position:
                    side = position["side"]
                    amount = float(position["contracts"])
                    entry_price = float(position["entryPrice"])
                    symbol_state["last_position"] = {
                        "side": side,
                        "contracts": amount,
                        "entry_price": entry_price,
                    }
                    if strategy.check_exit(df, side):
                        close_order = order_manager.close_position(symbol, side, amount)
                        symbol_state["last_order"] = {
                            "action": "close",
                            "id": close_order["id"] if close_order else None,
                            "side": side,
                            "amount": amount,
                            "status": "ok" if close_order else "failed",
                        }
                        current_price = df["close"].iloc[-1]
                        pnl_pct = (current_price - entry_price) / entry_price if side == "long" else (entry_price - current_price) / entry_price
                        risk_manager.update_pnl(pnl_pct * trading_config.leverage)
                else:
                    symbol_state["last_position"] = None
                    signal = strategy.check_signals(df)
                    if signal:
                        symbol_state["last_signal"] = {
                            "signal": signal,
                            "price": float(df["close"].iloc[-1]),
                            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
                        }
                        balance = data_fetcher.fetch_balance()
                        current_price = df["close"].iloc[-1]
                        sl, tp = risk_manager.get_sl_tp(signal, current_price, df, strategy=strategy)
                        qty = risk_manager.calculate_position_size(balance, current_price, sl)
                        if qty > 0:
                            order = order_manager.place_market_order(symbol, "buy" if signal == "long" else "sell", qty, sl, tp)
                            symbol_state["last_order"] = {
                                "action": "open",
                                "id": order["id"] if order else None,
                                "side": signal,
                                "amount": qty,
                                "sl": sl,
                                "tp": tp,
                                "status": "ok" if order else "failed",
                            }
                        else:
                            symbol_state["last_order"] = {
                                "action": "open",
                                "id": None,
                                "side": signal,
                                "amount": 0,
                                "status": "skipped_qty_0",
                            }

            # Check every 10 seconds for stop request.
            stop_event.wait(10)
        except Exception as e:
            live_state["last_error"] = str(e)
            logger.error(f"Error in live app loop: {e}")
            for symbol in trading_config.symbols:
                live_activity["symbols"][symbol]["last_error"] = str(e)
            if stop_event.wait(10):
                break

    live_state["running"] = False
    logger.info("Live demo loop stopped.")


@app.get("/", response_class=HTMLResponse)
def dashboard() -> str:
    return """
<!doctype html>
<html>
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>Trading Bot App</title>
    <style>
      body { font-family: Arial, sans-serif; margin: 24px; background: #0f1115; color: #e7e9ee; }
      .card { background: #171b22; border: 1px solid #2a3240; border-radius: 12px; padding: 16px; margin-bottom: 16px; }
      button { background: #2f6feb; color: #fff; border: 0; border-radius: 8px; padding: 10px 14px; cursor: pointer; }
      button:disabled { background: #667; cursor: not-allowed; }
      pre { white-space: pre-wrap; background: #0d1016; border: 1px solid #2a3240; border-radius: 8px; padding: 12px; }
      .small { color: #9aa4b2; font-size: 13px; }
    </style>
  </head>
  <body>
    <div class="card">
      <h2>Trading Bot App</h2>
      <p class="small">Strategy: NYOpen5mScalper | Symbols: BTC, ETH, SOL</p>
      <button id="run">Run Backtest (25000 candles)</button>
      <button id="startLive">Start Live Demo</button>
      <button id="stopLive">Stop Live Demo</button>
    </div>
    <div class="card">
      <h3>Result</h3>
      <pre id="out">Press "Run Backtest" to start...</pre>
    </div>
    <div class="card">
      <h3>Live Status</h3>
      <pre id="liveStatus">Loading live status...</pre>
    </div>
    <div class="card">
      <h3>Live Activity</h3>
      <pre id="liveActivity">Loading live activity...</pre>
    </div>
    <script>
      const btn = document.getElementById("run");
      const startLive = document.getElementById("startLive");
      const stopLive = document.getElementById("stopLive");
      const out = document.getElementById("out");
      const liveStatus = document.getElementById("liveStatus");
      const liveActivity = document.getElementById("liveActivity");
      btn.onclick = async () => {
        btn.disabled = true;
        out.textContent = "Running backtest...";
        try {
          const res = await fetch("/api/backtest", { method: "POST" });
          const raw = await res.text();
          if (!res.ok) {
            out.textContent = `Server error (${res.status}):\\n${raw}`;
            return;
          }
          const data = JSON.parse(raw);
          out.textContent = JSON.stringify(data, null, 2);
        } catch (e) {
          out.textContent = "Error: " + e;
        } finally {
          btn.disabled = false;
        }
      };

      startLive.onclick = async () => {
        const res = await fetch("/api/live/start", { method: "POST" });
        out.textContent = JSON.stringify(await res.json(), null, 2);
        await refreshLivePanels();
      };

      stopLive.onclick = async () => {
        const res = await fetch("/api/live/stop", { method: "POST" });
        out.textContent = JSON.stringify(await res.json(), null, 2);
        await refreshLivePanels();
      };

      async function refreshLivePanels() {
        try {
          const statusRes = await fetch("/api/live/status");
          const statusJson = await statusRes.json();
          liveStatus.textContent = JSON.stringify(statusJson, null, 2);
        } catch (e) {
          liveStatus.textContent = "Error: " + e;
        }

        try {
          const activityRes = await fetch("/api/live/activity");
          const activityJson = await activityRes.json();
          liveActivity.textContent = JSON.stringify(activityJson, null, 2);
        } catch (e) {
          liveActivity.textContent = "Error: " + e;
        }
      }

      refreshLivePanels();
      setInterval(refreshLivePanels, 5000);
    </script>
  </body>
</html>
"""


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.post("/api/backtest")
def run_backtest():
    data_fetcher = DataFetcher()
    backtester = SimpleBacktester()
    per_symbol = {}

    for symbol in trading_config.symbols:
        df = data_fetcher.fetch_ohlcv(symbol, timeframe=trading_config.timeframe, limit=25000)
        if df.empty:
            per_symbol[symbol] = {"error": "No data fetched"}
            continue
        metrics = backtester.run(df, symbol)
        per_symbol[symbol] = metrics

    return {
        "strategy": trading_config.strategy_name,
        "timeframe": trading_config.timeframe,
        "candles": 25000,
        "symbols": per_symbol,
    }


@app.get("/api/live/status")
def live_status():
    return {
        "running": live_state["running"],
        "started_at": live_state["started_at"],
        "last_error": live_state["last_error"],
    }


@app.get("/api/live/activity")
def get_live_activity():
    return live_activity


@app.post("/api/live/start")
def start_live():
    global live_thread
    if live_state["running"]:
        return {"ok": False, "message": "Live demo already running."}
    live_state["running"] = True
    live_state["started_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    live_state["last_error"] = None
    live_stop_event.clear()
    live_thread = threading.Thread(target=_live_worker, args=(live_stop_event,), daemon=True)
    live_thread.start()
    return {"ok": True, "message": "Live demo started.", "status": live_status()}


@app.post("/api/live/stop")
def stop_live():
    if not live_state["running"]:
        return {"ok": False, "message": "Live demo is not running."}
    live_stop_event.set()
    return {"ok": True, "message": "Stop signal sent.", "status": live_status()}
