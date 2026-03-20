"""LLM communication helpers for TRadagast."""

import json
import logging
import re

import requests

import config
import state

# ── Model options ──────────────────────────────────────────────────────────────
# num_ctx: limit KV-cache to prompt size — massive speedup on large models
# num_predict: cap output tokens (trade JSON ~60 tok, risk JSON ~200 tok, chat ~150 tok)
# temperature: near-zero for deterministic JSON; moderate for free-form chat
# Hardware tuning injected from config (GPU layers, CPU threads, batch size)

_HW_OPTS = {
    "num_gpu":   config.OLLAMA_NUM_GPU,
    "num_thread": config.OLLAMA_NUM_THREAD,
    "num_batch":  config.OLLAMA_NUM_BATCH,
}

_JSON_OPTS = {**_HW_OPTS, "temperature": 0.1, "num_ctx": 1024, "num_predict": 150, "repeat_penalty": 1.1}
_RISK_OPTS = {**_HW_OPTS, "temperature": 0.1, "num_ctx": 1024, "num_predict": 400, "repeat_penalty": 1.1}
_CHAT_OPTS = {**_HW_OPTS, "temperature": 0.7, "num_ctx": 2048, "num_predict": 256}
_SENTIMENT_OPTS = {**_HW_OPTS, "temperature": 0.1, "num_ctx": 1024, "num_predict": 100, "repeat_penalty": 1.1}
_QUAL_OPTS      = {**_HW_OPTS, "temperature": 0.3, "num_ctx": 1024, "num_predict": 300, "repeat_penalty": 1.1}
_REC_OPTS       = {**_HW_OPTS, "temperature": 0.1, "num_ctx": 2048, "num_predict": 500, "repeat_penalty": 1.1}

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

_SENTIMENT_SYS = (
    "You are a quantitative trading analyst. Given technical metrics for a financial asset, "
    "classify the current market sentiment. Respond ONLY with valid JSON — no markdown, no prose. "
    'Schema: {"sentiment":"BULLISH"|"NEUTRAL"|"BEARISH","score":<int 0-100>,"signal":"<max 10 words>"}'
)

_QUAL_SYS = (
    "You are a senior financial analyst. Given quantitative metrics and sentiment for a financial asset, "
    "provide a concise qualitative assessment. Respond ONLY with valid JSON — no markdown, no prose. "
    'Schema: {"outlook":"<2 sentences>","key_catalyst":"<1 sentence>","primary_risk":"<1 sentence>"}'
)

_REC_SYS = (
    "You are a portfolio manager evaluating multiple financial assets. "
    "Identify the single best risk-adjusted investment opportunity. "
    "Only recommend BUY/SELL for tradeable assets (marked tradeable=yes); "
    "for non-tradeable assets recommend HOLD. "
    "Respond ONLY with valid JSON — no markdown, no prose. "
    'Schema: {"asset":"<symbol>","action":"BUY"|"SELL"|"HOLD","amount_pct":<int 1-20>,'
    '"reasoning":"<2 sentences>",'
    '"yield_rank":[{"asset":"<symbol>","score":<int 0-100>,"note":"<10 words>"}]}'
)


# ── Core LLM call ──────────────────────────────────────────────────────────────

def _llm(messages: list, timeout: int = 360, *,
         options: dict | None = None, fmt: str | None = None,
         model: str | None = None) -> str:
    payload: dict = {
        "model": model or config.OLLAMA_MODEL_FAST,
        "stream": False,
        "think": False,
        "messages": messages,
    }
    if options:
        payload["options"] = options
    if fmt:
        payload["format"] = fmt
    try:
        r = requests.post(config.OLLAMA_URL, json=payload, timeout=timeout)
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
                {"role": "user",   "content": prompt}],
               options=_JSON_OPTS, fmt="json")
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
    ], options=_CHAT_OPTS)
    return reply or "⚠ AI model unreachable — is Ollama running?"


def llm_sentiment(symbol: str, metrics: dict) -> dict:
    prompt = (
        f"{symbol}: price=${metrics['price']:,.2f}, RSI={metrics['rsi']:.1f}, "
        f"vol={metrics['vol_ann_pct']:.1f}%, "
        f"MACD={'bearish' if metrics['macd_bearish'] else 'bullish'}, "
        f"drawdown={metrics['drawdown_pct']:.2f}%, BB_pos={metrics['bb_pos_pct']:.1f}%"
    )
    raw = _llm(
        [{"role": "system", "content": _SENTIMENT_SYS},
         {"role": "user",   "content": prompt}],
        options=_SENTIMENT_OPTS, fmt="json",
        model=config.OLLAMA_MODEL_DEEP, timeout=600,
    )
    if not raw:
        return {"sentiment": "NEUTRAL", "score": 50, "signal": "LLM unavailable"}
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return {"sentiment": "NEUTRAL", "score": 50, "signal": "parse error"}


def llm_qualitative(symbol: str, metrics: dict, sentiment: dict) -> dict:
    prompt = (
        f"{symbol} — Sentiment: {sentiment.get('sentiment', 'NEUTRAL')} "
        f"(score={sentiment.get('score', 50)}), signal: {sentiment.get('signal', '')}\n"
        f"price=${metrics['price']:,.2f}, RSI={metrics['rsi']:.1f}, "
        f"vol={metrics['vol_ann_pct']:.1f}%, drawdown={metrics['drawdown_pct']:.2f}%, "
        f"risk_score={metrics['score']:.0f}/100, 1d_VaR=${abs(metrics['var_95_usd']):,.0f}"
    )
    raw = _llm(
        [{"role": "system", "content": _QUAL_SYS},
         {"role": "user",   "content": prompt}],
        options=_QUAL_OPTS, fmt="json",
        model=config.OLLAMA_MODEL_DEEP, timeout=600,
    )
    if not raw:
        return {"outlook": "Unavailable", "key_catalyst": "", "primary_risk": ""}
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return {"outlook": "Parse error", "key_catalyst": "", "primary_risk": ""}


def llm_recommend(analyses: dict) -> dict:
    lines = []
    for sym, data in analyses.items():
        m = data.get("metrics", {})
        s = data.get("sentiment", {})
        lines.append(
            f"{sym}: tradeable={'yes' if data.get('tradeable') else 'no'}, "
            f"sentiment={s.get('sentiment', '?')}, sentiment_score={s.get('score', 50)}, "
            f"RSI={m.get('rsi', 50):.0f}, vol={m.get('vol_ann_pct', 0):.0f}%, "
            f"risk_score={m.get('score', 50):.0f}/100, "
            f"drawdown={m.get('drawdown_pct', 0):.1f}%"
        )
    prompt = "Asset summary:\n" + "\n".join(lines)
    raw = _llm(
        [{"role": "system", "content": _REC_SYS},
         {"role": "user",   "content": prompt}],
        options=_REC_OPTS, fmt="json",
        model=config.OLLAMA_MODEL_DEEP, timeout=600,
    )
    if not raw:
        return {}
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return {}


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
                {"role": "user",   "content": prompt}],
               options=_RISK_OPTS, fmt="json")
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
