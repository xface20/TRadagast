"""Tool functions exposed to AutoGen agents — pure async wrappers around existing logic."""

import logging
import time
from typing import Annotated

import config
import state
from intelligence import run_intelligence
from llm import llm_trade
from tools import (
    ASSET_SYMBOLS, execute_trade, get_all_prices, get_portfolio, get_price_history,
)


# ── Price & portfolio ──────────────────────────────────────────────────────────

async def tool_fetch_prices() -> dict:
    """Fetch live USD prices for BTC, ETH and LTC in one API call."""
    try:
        prices = get_all_prices()
        portfolio = get_portfolio(prices)
        state._set(last_prices=prices, last_portfolio=portfolio)
        logging.info("PriceAgent: fetched prices %s",
                     {s: f"${d['price_usd']:,.0f}" for s, d in prices.items()})
        return {"prices": prices, "portfolio": portfolio}
    except Exception as e:
        logging.warning("tool_fetch_prices failed: %s", e)
        return {"error": str(e)}


# ── Trading analysis ───────────────────────────────────────────────────────────

async def tool_analyse_asset(
    symbol: Annotated[str, "Asset symbol — one of: BTC, ETH, LTC"],
) -> dict:
    """Run LLM trading analysis for one asset and return the trade decision."""
    if symbol not in ASSET_SYMBOLS:
        return {"error": f"Unknown symbol {symbol!r}. Choose from {ASSET_SYMBOLS}"}

    prices    = state._get("last_prices") or {}
    portfolio = state._get("last_portfolio") or {}

    if symbol not in prices:
        return {"error": f"No price data for {symbol} — call tool_fetch_prices first"}

    try:
        history = get_price_history(symbol)
    except Exception:
        history = []

    decision = llm_trade(symbol, prices[symbol], history, portfolio)
    logging.info("TradingAgent %s decision: %s", symbol, decision)
    return decision


# ── Trade confirmation & execution ────────────────────────────────────────────

async def tool_propose_trade(
    symbol:     Annotated[str,   "Asset symbol — BTC, ETH, or LTC"],
    action:     Annotated[str,   "BUY or SELL"],
    amount_usd: Annotated[float, "Trade size in USD"],
    reasoning:  Annotated[str,   "One-sentence rationale"],
) -> str:
    """Propose a trade for human confirmation via the dashboard.

    Blocks until the user confirms or rejects (timeout = CONFIRM_TIMEOUT seconds).
    Returns a status string: EXECUTED, REJECTED, or TIMED_OUT.
    """
    if action not in ("BUY", "SELL"):
        return f"INVALID: action must be BUY or SELL, got {action!r}"
    if amount_usd <= 0:
        return "INVALID: amount_usd must be positive"

    state._set(
        bot_status="AWAITING CONFIRMATION",
        pending={
            "action":     action,
            "symbol":     symbol,
            "amount_usd": amount_usd,
            "reasoning":  reasoning,
            "ts":         time.time(),
            "source":     "agent",
        },
        decision_result=None,
    )
    state._decision_response.clear()
    logging.info("ConfirmationAgent: waiting for %s %s $%.2f", action, symbol, amount_usd)

    got    = state._decision_response.wait(timeout=config.CONFIRM_TIMEOUT)
    result = state._get("decision_result")
    state._set(pending=None)

    if got and result == "CONFIRMED":
        prices = state._get("last_prices") or {}
        price  = (prices.get(symbol) or {}).get("price_usd", 0)
        res    = execute_trade(action, amount_usd, price, symbol)
        # Refresh portfolio after trade
        updated = get_portfolio(prices)
        state._set(last_portfolio=updated, last_trade_msg=res["reason"])
        logging.info("ConfirmationAgent: executed — %s", res["reason"])
        return f"EXECUTED: {res['reason']}"

    reason = "TIMED_OUT" if not got else "REJECTED"
    state._set(last_trade_msg=f"{symbol} {action} {reason.lower()}")
    logging.info("ConfirmationAgent: %s — %s %s $%.2f", reason, symbol, action, amount_usd)
    return reason


# ── Intelligence pipeline ──────────────────────────────────────────────────────

async def tool_run_intelligence() -> str:
    """Trigger the full 5-asset intelligence pipeline (sentiment, quantitative,
    qualitative analysis, and cross-asset yield recommendation).
    Runs asynchronously in the background; returns immediately.
    """
    portfolio = state._get("last_portfolio") or {}
    run_intelligence(portfolio)
    logging.info("IntelligenceAgent: pipeline triggered for all 5 assets")
    return "Intelligence pipeline started for BTC, ETH, LTC, Gold, Oil"
