"""
TRadagast — Autonomous Bitcoin trading bot powered by local Ollama.
"""
import argparse
import json
import logging
import re
import sys
import time

import requests

from tools import (
    get_current_price,
    get_portfolio,
    get_price_history,
    execute_trade,
)

OLLAMA_URL   = "http://localhost:11434/api/chat"
OLLAMA_MODEL = "llama3.2:3b"
LOG_FILE     = "decisions.log"

SYSTEM_PROMPT = (
    "You are a disciplined Bitcoin trading bot. "
    "You will be given the current BTC price, recent price candles, and your portfolio state. "
    "Analyse the data and decide to BUY, SELL, or HOLD. "
    "Respond ONLY with a single JSON object — no markdown, no extra text. "
    "Schema: {\"action\": \"BUY\" | \"SELL\" | \"HOLD\", \"amount_usd\": <float>, \"reasoning\": \"<one concise sentence>\"} "
    "Set amount_usd to 0 for HOLD. Never risk more than 20% of total portfolio value in a single trade."
)


def setup_logging():
    fmt = "%(asctime)s  %(levelname)-7s  %(message)s"
    logging.basicConfig(
        level=logging.INFO,
        format=fmt,
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.FileHandler(LOG_FILE),
        ],
    )


def build_prompt(price_data: dict, history: list, portfolio: dict) -> str:
    candle_rows = "\n".join(
        f"  {c['time']}  O:{c['open']}  H:{c['high']}  L:{c['low']}  C:{c['close']}"
        for c in history
    )
    return (
        f"=== CURRENT PRICE ===\n"
        f"Price: ${price_data['price_usd']:,.2f}\n"
        f"24h change: {price_data['change_24h_pct']:+.2f}%\n\n"
        f"=== RECENT OHLC (30-min candles, last 3 hours) ===\n"
        f"{candle_rows}\n\n"
        f"=== PORTFOLIO ===\n"
        f"Cash:        ${portfolio['cash_usd']:,.2f}\n"
        f"BTC held:    {portfolio['btc_held']:.6f} BTC  (≈ ${portfolio['btc_value_usd']:,.2f})\n"
        f"Total value: ${portfolio['total_value_usd']:,.2f}\n\n"
        f"Make your trading decision now."
    )


def call_llm(prompt: str) -> dict:
    payload = {
        "model":    OLLAMA_MODEL,
        "stream":   False,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user",   "content": prompt},
        ],
    }
    try:
        resp = requests.post(OLLAMA_URL, json=payload, timeout=180)
        resp.raise_for_status()
        content = resp.json()["message"]["content"].strip()
    except requests.exceptions.ConnectionError:
        logging.error("Ollama not reachable at %s — skipping cycle (HOLD)", OLLAMA_URL)
        return {"action": "HOLD", "amount_usd": 0, "reasoning": "Ollama connection error"}
    except Exception as e:
        logging.error("LLM call failed: %s", e)
        return {"action": "HOLD", "amount_usd": 0, "reasoning": f"LLM error: {e}"}

    # Try direct parse first, then regex fallback
    try:
        return json.loads(content)
    except json.JSONDecodeError:
        match = re.search(r'\{[^{}]+\}', content, re.DOTALL)
        if match:
            try:
                return json.loads(match.group())
            except json.JSONDecodeError:
                pass
    logging.warning("Could not parse LLM response: %s", content[:200])
    return {"action": "HOLD", "amount_usd": 0, "reasoning": "JSON parse failure"}


def run_cycle():
    logging.info("--- Cycle start ---")

    try:
        price_data = get_current_price()
    except Exception as e:
        logging.error("Failed to fetch price: %s — skipping cycle", e)
        return

    try:
        history = get_price_history()
    except Exception as e:
        logging.warning("Failed to fetch price history: %s — using empty history", e)
        history = []

    portfolio = get_portfolio(price_data["price_usd"])

    prompt   = build_prompt(price_data, history, portfolio)
    decision = call_llm(prompt)

    action     = decision.get("action", "HOLD").upper()
    amount_usd = float(decision.get("amount_usd", 0))
    reasoning  = decision.get("reasoning", "")

    logging.info(
        "Decision: %-4s  $%.2f  |  BTC @ $%s  |  Portfolio: $%s",
        action, amount_usd,
        f"{price_data['price_usd']:,.2f}",
        f"{portfolio['total_value_usd']:,.2f}",
    )
    logging.info("Reasoning: %s", reasoning)

    if action in ("BUY", "SELL") and amount_usd > 0:
        result = execute_trade(action, amount_usd, price_data["price_usd"])
        if result["ok"]:
            logging.info("Trade executed: %s", result["reason"])
        else:
            logging.warning("Trade rejected: %s", result["reason"])
    else:
        logging.info("Holding — no trade executed.")


def main():
    parser = argparse.ArgumentParser(description="TRadagast — Autonomous BTC trading bot")
    parser.add_argument(
        "--interval", type=int, default=300,
        help="Seconds between cycles (default: 300 = 5 min)",
    )
    parser.add_argument(
        "--once", action="store_true",
        help="Run a single cycle then exit (useful for testing)",
    )
    args = parser.parse_args()

    setup_logging()
    logging.info("TRadagast starting. Model: %s  Interval: %ds", OLLAMA_MODEL, args.interval)

    if args.once:
        run_cycle()
        return

    try:
        while True:
            run_cycle()
            logging.info("Sleeping %ds until next cycle...", args.interval)
            time.sleep(args.interval)
    except KeyboardInterrupt:
        logging.info("Stopped by user.")


if __name__ == "__main__":
    main()
