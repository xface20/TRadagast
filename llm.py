"""LLM communication helpers for TRadagast."""

import json
import logging
import re

import requests

import config
import state

# ── System prompts ─────────────────────────────────────────────────────────────

_TRADE_SYS = (
    "You are a disciplined crypto trading bot. Analyse price data and portfolio state for ONE asset. "
    "Respond ONLY with a JSON object — no markdown, no prose. "
    'Schema: {"action":"BUY"|"SELL"|"HOLD","amount_usd":<float>,"reasoning":"<one sentence>"} '
    "Never risk more than 20% of total portfolio in one trade. amount_usd=0 for HOLD."
)

_CHAT_SYS = (
    "You are TRadagast, an expert crypto trading analyst covering BTC, ETH, and LTC. "
    "Be concise (2-3 sentences), data-driven, and direct. "
    "Never speculate beyond what the provided market data supports."
)

_RISK_SYS = (
    "You are a professional crypto risk manager. Given quantitative metrics, "
    "identify the top 3 risk factors and top 3 mitigants. "
    "Respond ONLY with valid JSON — no markdown, no extra text. "
    'Schema: {"factors":[{"name":"...","level":"HIGH|MEDIUM|LOW","note":"..."}],'
    '"mitigants":[{"action":"...","priority":"HIGH|MEDIUM|LOW","note":"..."}],'
    '"summary":"<one sentence>"}'
)


# ── Core LLM call ──────────────────────────────────────────────────────────────

def _llm(messages: list, timeout: int = 180) -> str:
    try:
        r = requests.post(
            config.OLLAMA_URL,
            json={"model": config.OLLAMA_MODEL, "stream": False, "messages": messages},
            timeout=timeout,
        )
        r.raise_for_status()
        return r.json()["message"]["content"].strip()
    except requests.exceptions.ConnectionError:
        return ""
    except Exception as e:
        logging.warning("Ollama error: %s", e)
        return ""


# ── Task-specific wrappers ────────────────────────────────────────────────────

def llm_trade(symbol: str, price_data: dict, history: list, portfolio: dict) -> dict:
    held_key = f"{symbol.lower()}_held"
    val_key  = f"{symbol.lower()}_value_usd"
    candles  = "\n".join(
        f"  {c['time']}  O:{c['open']}  H:{c['high']}  L:{c['low']}  C:{c['close']}"
        for c in history
    )
    prompt = (
        f"{symbol} ${price_data['price_usd']:,.2f}  24h:{price_data['change_24h_pct']:+.2f}%\n"
        f"Candles:\n{candles}\n"
        f"Cash:${portfolio['cash_usd']:,.2f}  "
        f"{symbol}:{portfolio.get(held_key, 0):.6f} (${portfolio.get(val_key, 0):,.2f})  "
        f"Total:${portfolio['total_value_usd']:,.2f}"
    )
    raw = _llm([{"role": "system", "content": _TRADE_SYS},
                {"role": "user",   "content": prompt}])
    if not raw:
        return {"action": "HOLD", "amount_usd": 0, "reasoning": "LLM unavailable"}
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        m = re.search(r'\{[^{}]+\}', raw, re.DOTALL)
        if m:
            try:
                return json.loads(m.group())
            except json.JSONDecodeError:
                pass
    return {"action": "HOLD", "amount_usd": 0, "reasoning": "JSON parse failure"}


def llm_chat(question: str) -> str:
    prices = state._get("last_prices") or {}
    pf     = state._get("last_portfolio") or {}
    pnd    = state._get("pending")        or {}

    price_lines = "\n".join(
        f"  {sym}: ${(prices.get(sym) or {}).get('price_usd', 'N/A')}  "
        f"{(prices.get(sym) or {}).get('change_24h_pct', 0):+.2f}%"
        for sym in ("BTC", "ETH", "LTC")
    )
    holdings = "  ".join(
        f"{sym}:{pf.get(f'{sym.lower()}_held', 0):.4f}"
        for sym in ("BTC", "ETH", "LTC")
    )
    ctx = (
        f"Prices:\n{price_lines}\n"
        f"Portfolio: cash=${pf.get('cash_usd', 0):,.2f}  {holdings}  "
        f"total=${pf.get('total_value_usd', 0):,.2f}\n"
    )
    if pnd:
        ctx += f"Pending {pnd.get('symbol','?')} {pnd['action']} ${pnd['amount_usd']:.2f} — {pnd['reasoning']}\n"

    reply = _llm([
        {"role": "system", "content": _CHAT_SYS},
        {"role": "user",   "content": f"Market context:\n{ctx}\nQuestion: {question}"},
    ])
    return reply or "⚠ AI model unreachable — is Ollama running?"


def llm_risk(symbol: str, metrics: dict) -> dict | None:
    rsi_lbl = (
        "overbought" if metrics["rsi"] > 70
        else "oversold" if metrics["rsi"] < 30
        else "neutral"
    )
    prompt = (
        f"{symbol} price=${metrics['price']:,.0f}, "
        f"annualized_vol={metrics['vol_ann_pct']:.1f}%, "
        f"RSI={metrics['rsi']:.1f}({rsi_lbl}), "
        f"MACD={'bearish' if metrics['macd_bearish'] else 'bullish'}, "
        f"concentration={metrics['asset_pct']:.1f}%, "
        f"7d_drawdown={metrics['drawdown_pct']:.2f}%, "
        f"1d_VaR(95%)=${abs(metrics['var_95_usd']):,.0f}, "
        f"BB_position={metrics['bb_pos_pct']:.1f}%"
    )
    raw = _llm([{"role": "system", "content": _RISK_SYS},
                {"role": "user",   "content": prompt}])
    if not raw:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        m = re.search(r'\{.*\}', raw, re.DOTALL)
        if m:
            try:
                return json.loads(m.group())
            except json.JSONDecodeError:
                pass
    return None
