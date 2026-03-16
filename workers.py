"""Bot worker and price-poller background threads for TRadagast."""

import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests

import config
import state
from llm import llm_trade
from tools import (ASSET_SYMBOLS, execute_trade,
                   get_all_prices, get_portfolio, get_price_history)


# ── Bot cycle ──────────────────────────────────────────────────────────────────

def _run_bot_cycle(interval: int) -> None:
    state._set(bot_status="ANALYSING")

    # One API call fetches all three asset prices
    try:
        prices = get_all_prices()
    except requests.exceptions.HTTPError as e:
        if e.response is not None and e.response.status_code == 429:
            logging.warning("Rate limited — backing off 30s")
            time.sleep(30)
        else:
            logging.error("Price fetch failed: %s", e)
            state._set(bot_status="ERROR", last_trade_msg=f"Price fetch error: {e}")
            time.sleep(interval)
        return
    except Exception as e:
        logging.error("Price fetch failed: %s", e)
        state._set(bot_status="ERROR", last_trade_msg=f"Price fetch error: {e}")
        time.sleep(interval)
        return

    portfolio = get_portfolio(prices)
    state._set(last_portfolio=portfolio)

    # Fetch all price histories in parallel (independent HTTP calls)
    histories: dict = {}
    with ThreadPoolExecutor(max_workers=len(ASSET_SYMBOLS)) as ex:
        future_to_sym = {ex.submit(get_price_history, sym): sym for sym in ASSET_SYMBOLS}
        for fut in as_completed(future_to_sym):
            sym = future_to_sym[fut]
            try:
                histories[sym] = fut.result()
            except Exception:
                histories[sym] = []

    # Sequential LLM decision → confirmation for each asset
    for symbol in ASSET_SYMBOLS:
        price_data = prices[symbol]
        history    = histories.get(symbol, [])

        decision   = llm_trade(symbol, price_data, history, portfolio)
        action     = decision.get("action", "HOLD").upper()
        amount_usd = float(decision.get("amount_usd", 0))
        reasoning  = decision.get("reasoning", "")
        logging.info("%s Decision: %s $%.2f — %s", symbol, action, amount_usd, reasoning)

        if action in ("BUY", "SELL") and amount_usd > 0:
            state._set(
                bot_status="AWAITING CONFIRMATION",
                pending={
                    "action":     action,
                    "symbol":     symbol,
                    "amount_usd": amount_usd,
                    "reasoning":  reasoning,
                    "ts":         time.time(),
                },
                decision_result=None,
            )
            state._decision_response.clear()
            got        = state._decision_response.wait(timeout=config.CONFIRM_TIMEOUT)
            result_val = state._get("decision_result")
            state._set(pending=None)

            if got and result_val == "CONFIRMED":
                res = execute_trade(action, amount_usd, price_data["price_usd"], symbol)
                state._set(last_trade_msg=res["reason"])
                logging.info("Executed: %s", res["reason"])
                # Re-read portfolio so next asset sees updated cash balance
                portfolio = get_portfolio(prices)
                state._set(last_portfolio=portfolio)
            else:
                reason = "timed out" if not got else "rejected"
                state._set(last_trade_msg=f"{symbol} {action} {reason}")
                logging.info("%s %s %s $%.2f", symbol, action, reason, amount_usd)
        else:
            state._set(last_trade_msg=f"{symbol} HOLD — {reasoning}")

    state._set(bot_status="IDLE", next_cycle_ts=time.time() + interval)
    time.sleep(interval)


# ── Long-running threads ───────────────────────────────────────────────────────

def bot_worker(interval: int = config.DEFAULT_INTERVAL) -> None:
    """Main trading loop — restarts automatically on unhandled exceptions."""
    logging.info("Bot worker started  interval=%ds", interval)
    state._set(bot_status="IDLE")
    time.sleep(12)   # stagger away from price poller and chart fetch at startup

    while True:
        try:
            _run_bot_cycle(interval)
        except Exception:
            logging.exception("bot_worker crashed — restarting in 10s")
            state._set(bot_status="ERROR")
            time.sleep(10)


def price_poller() -> None:
    """Fetches live prices for all assets every 8 s — one batch API call."""
    logging.info("Price poller started (8s interval)")
    time.sleep(4)   # stagger away from bot_worker startup

    while True:
        try:
            new_prices  = get_all_prices()
            prev_prices = state._get("last_prices") or {}
            directions  = {}
            for sym, data in new_prices.items():
                prev = (prev_prices.get(sym) or {}).get("price_usd")
                cur  = data["price_usd"]
                directions[sym] = (
                    "▲" if (prev and cur > prev) else
                    "▼" if (prev and cur < prev) else "="
                )
            state._set(
                last_prices=new_prices,
                price_directions=directions,
                last_price_ts=time.time(),
            )
        except Exception:
            pass
        time.sleep(8)
