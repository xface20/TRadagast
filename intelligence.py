"""Multi-asset intelligence pipeline — sentiment, quantitative, qualitative, recommendation."""

import logging
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed

import state
from data import add_indicators, fetch_ohlc, fetch_ohlc_yf
from risk import calc_risk_metrics
from llm import llm_sentiment, llm_qualitative, llm_recommend

ALL_ASSETS = ["BTC", "ETH", "LTC", "Gold", "Oil"]
TRADEABLE  = {"BTC", "ETH", "LTC"}


def _fetch_asset_df(symbol: str):
    """Fetch OHLC + technical indicators for any of the 5 assets."""
    if symbol in TRADEABLE:
        df = fetch_ohlc(symbol, days=14)
    else:
        df = fetch_ohlc_yf(symbol, timeframe="3M")
    return add_indicators(df)


def _analyse_asset(symbol: str, portfolio: dict) -> dict | None:
    """Run full analysis pipeline for one asset. Returns None on failure."""
    try:
        df       = _fetch_asset_df(symbol)
        metrics  = calc_risk_metrics(df, portfolio, symbol)
        sentiment   = llm_sentiment(symbol, metrics)
        qualitative = llm_qualitative(symbol, metrics, sentiment)
        return {
            "symbol":     symbol,
            "tradeable":  symbol in TRADEABLE,
            "price":      metrics["price"],
            "metrics":    metrics,
            "sentiment":  sentiment,
            "qualitative": qualitative,
        }
    except Exception as e:
        logging.warning("Intelligence analysis failed for %s: %s", symbol, e)
        return None


def run_intelligence(portfolio: dict | None = None) -> None:
    """Trigger full 5-asset intelligence analysis in a background thread.

    Safe to call repeatedly — skips if already running.
    """
    if state._get("intelligence_running"):
        logging.info("Intelligence already running — skipping")
        return

    state._set(intelligence_running=True)
    pf = portfolio or state._get("last_portfolio") or {}

    def _worker():
        try:
            results: dict = {}
            # Run all 5 asset analyses concurrently
            with ThreadPoolExecutor(max_workers=5) as ex:
                futures = {ex.submit(_analyse_asset, sym, pf): sym for sym in ALL_ASSETS}
                for fut in as_completed(futures):
                    sym    = futures[fut]
                    result = fut.result()
                    if result:
                        results[sym] = result
                        state._set_asset_intelligence(sym, result)
                        logging.info("Intelligence done: %s  sentiment=%s",
                                     sym, result.get("sentiment", {}).get("sentiment", "?"))

            # Cross-asset recommendation once all are ready
            if results:
                rec = llm_recommend(results)
                if rec:
                    state._set(recommendation=rec)
                    logging.info("Recommendation: %s %s",
                                 rec.get("asset", "?"), rec.get("action", "?"))
        except Exception:
            logging.exception("Intelligence pipeline failed")
        finally:
            state._set(intelligence_running=False)

    threading.Thread(target=_worker, daemon=True, name="intelligence").start()
