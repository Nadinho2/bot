import itertools
from copy import deepcopy
from loguru import logger

from data_fetcher import DataFetcher
from backtester.simple_backtester import SimpleBacktester
from config.settings import trading_config, strategy_config


def score_result(aggregate):
    # Favor higher PF, then Sharpe, then PnL, with DD penalty.
    return (
        aggregate["avg_profit_factor"] * 3.0
        + aggregate["avg_sharpe"] * 1.5
        + aggregate["avg_total_pnl"] * 10.0
        + aggregate["avg_max_dd"] * 2.0
    )


def aggregate_metrics(per_symbol):
    n = len(per_symbol)
    return {
        "avg_trades": sum(x["trades"] for x in per_symbol) / n,
        "avg_win_rate": sum(x["win_rate"] for x in per_symbol) / n,
        "avg_total_pnl": sum(x["total_pnl"] for x in per_symbol) / n,
        "avg_profit_factor": sum(x["profit_factor"] for x in per_symbol) / n,
        "avg_sharpe": sum(x["sharpe"] for x in per_symbol) / n,
        "avg_max_dd": sum(x["max_drawdown"] for x in per_symbol) / n,
    }


def main():
    if trading_config.strategy_name != "NYOpen5mScalper":
        logger.error("Set STRATEGY=NYOpen5mScalper before tuning.")
        return

    data_fetcher = DataFetcher()
    symbols = trading_config.symbols
    logger.info(f"Fetching datasets once for symbols: {symbols}")
    datasets = {}
    for symbol in symbols:
        datasets[symbol] = data_fetcher.fetch_ohlcv(symbol, timeframe=trading_config.timeframe, limit=25000)
        if datasets[symbol].empty:
            logger.error(f"No data for {symbol}, aborting.")
            return

    original = deepcopy(strategy_config.model_dump())

    volume_grid = [1.1, 1.2, 1.3, 1.4, 1.5]
    tp_grid = [1.4, 1.6, 1.8, 2.0, 2.2]
    sl_grid = [0.9, 1.0, 1.1, 1.2, 1.3]

    best = None
    total_runs = len(volume_grid) * len(tp_grid) * len(sl_grid)
    run_id = 0

    for vol_mult, tp_mult, sl_mult in itertools.product(volume_grid, tp_grid, sl_grid):
        run_id += 1
        strategy_config.ny_volume_multiplier = vol_mult
        strategy_config.ny_tp_range_multiplier = tp_mult
        strategy_config.ny_sl_range_multiplier = sl_mult

        per_symbol = []
        for symbol in symbols:
            backtester = SimpleBacktester()
            metrics = backtester.run(datasets[symbol].copy(), symbol)
            per_symbol.append(metrics)

        agg = aggregate_metrics(per_symbol)
        score = score_result(agg)

        candidate = {
            "vol_mult": vol_mult,
            "tp_mult": tp_mult,
            "sl_mult": sl_mult,
            "score": score,
            "aggregate": agg,
            "per_symbol": per_symbol,
        }
        if best is None or candidate["score"] > best["score"]:
            best = candidate
            logger.info(
                f"New best ({run_id}/{total_runs}): vol={vol_mult}, tp={tp_mult}, sl={sl_mult}, "
                f"score={score:.4f}, avg_pnl={agg['avg_total_pnl']:.2%}, avg_pf={agg['avg_profit_factor']:.2f}, avg_dd={agg['avg_max_dd']:.2%}"
            )

    if best is None:
        logger.error("No valid tuning result.")
        return

    strategy_config.ny_volume_multiplier = best["vol_mult"]
    strategy_config.ny_tp_range_multiplier = best["tp_mult"]
    strategy_config.ny_sl_range_multiplier = best["sl_mult"]

    logger.success(
        "BEST SETTINGS -> "
        f"ny_volume_multiplier={best['vol_mult']}, "
        f"ny_tp_range_multiplier={best['tp_mult']}, "
        f"ny_sl_range_multiplier={best['sl_mult']}"
    )
    logger.success(
        "BEST AGGREGATE -> "
        f"avg_trades={best['aggregate']['avg_trades']:.2f}, "
        f"avg_win_rate={best['aggregate']['avg_win_rate']:.2%}, "
        f"avg_total_pnl={best['aggregate']['avg_total_pnl']:.2%}, "
        f"avg_profit_factor={best['aggregate']['avg_profit_factor']:.2f}, "
        f"avg_sharpe={best['aggregate']['avg_sharpe']:.2f}, "
        f"avg_max_dd={best['aggregate']['avg_max_dd']:.2%}"
    )

    # Restore non-tuned fields if needed, while keeping tuned params.
    for key, value in original.items():
        if key not in {"ny_volume_multiplier", "ny_tp_range_multiplier", "ny_sl_range_multiplier"}:
            setattr(strategy_config, key, value)


if __name__ == "__main__":
    main()
