import json
import os
import shutil
import time
import requests
from datetime import datetime, timezone

COINGECKO_PRICE_URL = "https://api.coingecko.com/api/v3/simple/price"
COINGECKO_OHLC_URL  = "https://api.coingecko.com/api/v3/coins/{coin_id}/ohlc"
PORTFOLIO_FILE      = "portfolio.json"
MIN_TRADE_USD       = 10.0

ASSETS = {
    "BTC": {"id": "bitcoin",  "held_key": "btc_held"},
    "ETH": {"id": "ethereum", "held_key": "eth_held"},
    "LTC": {"id": "litecoin", "held_key": "ltc_held"},
}
ASSET_SYMBOLS  = list(ASSETS.keys())          # ["BTC", "ETH", "LTC"]
COINGECKO_IDS  = {s: v["id"] for s, v in ASSETS.items()}

INITIAL_PORTFOLIO = {
    "cash_usd":      10000.0,
    "btc_held":      0.0,
    "eth_held":      0.0,
    "ltc_held":      0.0,
    "trade_history": [],
}

# ── Portfolio persistence ─────────────────────────────────────────────────────

def load_portfolio() -> dict:
    """Load portfolio from disk, migrating legacy files that lack ETH/LTC fields."""
    if not os.path.exists(PORTFOLIO_FILE):
        return dict(INITIAL_PORTFOLIO)
    try:
        with open(PORTFOLIO_FILE) as f:
            p = json.load(f)
    except (json.JSONDecodeError, OSError):
        corrupt = f"{PORTFOLIO_FILE}.corrupt.{int(time.time())}"
        shutil.move(PORTFOLIO_FILE, corrupt)
        print(f"[WARN] Corrupt portfolio moved to {corrupt}. Re-seeding.")
        return dict(INITIAL_PORTFOLIO)

    # Migrate: add any missing asset fields
    changed = False
    for key in ("eth_held", "ltc_held", "trade_history"):
        if key not in p:
            p[key] = INITIAL_PORTFOLIO[key]
            changed = True
    if changed:
        save_portfolio(p)
    return p


def save_portfolio(portfolio: dict) -> None:
    tmp = PORTFOLIO_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(portfolio, f, indent=2)
    os.replace(tmp, PORTFOLIO_FILE)


# ── Price data ────────────────────────────────────────────────────────────────

def get_all_prices() -> dict:
    """Fetch live prices for all assets in one API call.

    Returns:
        {"BTC": {"price_usd": float, "change_24h_pct": float}, "ETH": ..., "LTC": ...}
    """
    ids  = ",".join(COINGECKO_IDS.values())   # "bitcoin,ethereum,litecoin"
    resp = requests.get(
        COINGECKO_PRICE_URL,
        params={"ids": ids, "vs_currencies": "usd", "include_24hr_change": "true"},
        timeout=10,
    )
    resp.raise_for_status()
    raw    = resp.json()
    result = {}
    for sym, meta in ASSETS.items():
        coin         = raw[meta["id"]]
        result[sym]  = {
            "price_usd":      coin["usd"],
            "change_24h_pct": coin.get("usd_24h_change", 0.0),
        }
    return result


def get_current_price() -> dict:
    """Backward-compat shim — returns BTC price only."""
    return get_all_prices()["BTC"]


def get_price_history(symbol: str = "BTC", num_candles: int = 6) -> list:
    coin_id = COINGECKO_IDS[symbol]
    url     = COINGECKO_OHLC_URL.format(coin_id=coin_id)
    resp    = requests.get(url, params={"vs_currency": "usd", "days": "1"}, timeout=10)
    resp.raise_for_status()
    raw     = resp.json()
    candles = []
    for entry in raw[-num_candles:]:
        ts = datetime.fromtimestamp(entry[0] / 1000, tz=timezone.utc).strftime("%H:%M UTC")
        candles.append({
            "time":  ts,
            "open":  round(entry[1], 2),
            "high":  round(entry[2], 2),
            "low":   round(entry[3], 2),
            "close": round(entry[4], 2),
        })
    return candles


# ── Portfolio valuation ───────────────────────────────────────────────────────

def get_portfolio(prices: dict) -> dict:
    """Return full portfolio snapshot valued at current prices.

    Args:
        prices: {"BTC": {"price_usd": ...}, "ETH": {...}, "LTC": {...}}
    """
    p      = load_portfolio()
    result = {"cash_usd": round(p["cash_usd"], 2)}
    total  = p["cash_usd"]
    for sym, meta in ASSETS.items():
        held_key = meta["held_key"]
        held     = p.get(held_key, 0.0)
        val      = round(held * prices[sym]["price_usd"], 2)
        result[held_key]                    = held
        result[f"{sym.lower()}_value_usd"]  = val
        total                              += val
    result["total_value_usd"] = round(total, 2)
    return result


# ── Trade execution ───────────────────────────────────────────────────────────

def execute_trade(
    action: str,
    amount_usd: float,
    current_price: float,
    symbol: str = "BTC",
) -> dict:
    if action not in ("BUY", "SELL"):
        return {"ok": False, "reason": f"Unknown action: {action}"}
    if amount_usd < MIN_TRADE_USD:
        return {"ok": False, "reason": f"Amount ${amount_usd:.2f} below minimum ${MIN_TRADE_USD}"}

    held_key  = ASSETS[symbol]["held_key"]
    portfolio = load_portfolio()

    if action == "BUY":
        if amount_usd > portfolio["cash_usd"]:
            amount_usd = portfolio["cash_usd"]
            if amount_usd < MIN_TRADE_USD:
                return {"ok": False, "reason": "Insufficient cash"}
        units                    = amount_usd / current_price
        portfolio["cash_usd"]   -= amount_usd
        portfolio[held_key]     += units
        msg = f"Bought {units:.6f} {symbol} for ${amount_usd:.2f} @ ${current_price:,.2f}"

    else:  # SELL
        units = amount_usd / current_price
        if units > portfolio[held_key]:
            units      = portfolio[held_key]
            amount_usd = units * current_price
            if amount_usd < MIN_TRADE_USD:
                return {"ok": False, "reason": f"Insufficient {symbol} to sell"}
        portfolio[held_key]     -= units
        portfolio["cash_usd"]   += amount_usd
        msg = f"Sold {units:.6f} {symbol} for ${amount_usd:.2f} @ ${current_price:,.2f}"

    portfolio["trade_history"].append({
        "timestamp":  datetime.now(tz=timezone.utc).isoformat(),
        "action":     action,
        "symbol":     symbol,
        "amount_usd": round(amount_usd, 2),
        "price":      current_price,
        "message":    msg,
    })
    save_portfolio(portfolio)
    return {"ok": True, "reason": msg}
