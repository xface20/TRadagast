"""Shared in-process state for dashboard and bot worker threads."""

import threading

_lock              = threading.Lock()
_decision_response = threading.Event()

_state: dict = {
    # ── Live prices ───────────────────────────────────────────────────────────
    "last_prices":      {},   # {"BTC": {price_usd, change_24h_pct}, "ETH": ..., "LTC": ...}
    "price_directions": {},   # {"BTC": "▲", "ETH": "=", "LTC": "▼"}
    "last_price_ts":    None,

    # ── Bot ───────────────────────────────────────────────────────────────────
    "bot_status":       "STARTING",
    "next_cycle_ts":    None,
    "last_portfolio":   None,
    "pending":          None,   # {action, symbol, amount_usd, reasoning, ts}
    "decision_result":  None,   # "CONFIRMED" | "REJECTED"
    "last_trade_msg":   "",

    # ── Per-asset chart JSON ──────────────────────────────────────────────────
    "chart_json":       {},   # {"BTC": "<json>", "ETH": "<json>", "LTC": "<json>"}

    # ── Per-asset risk ────────────────────────────────────────────────────────
    "risk_metrics":     {},   # {"BTC": {...}, "ETH": {...}, "LTC": {...}}
    "risk_analysis":    {},   # {"BTC": {...}, ...}
    "risk_analysing":   {},   # {"BTC": False, "ETH": False, "LTC": False}

    # ── Macro (asset-agnostic) ────────────────────────────────────────────────
    "last_macro_json":  None,

    # ── Intelligence (all 5 assets) ───────────────────────────────────────────
    "intelligence":         {},    # {"BTC": {metrics, sentiment, qualitative, tradeable, price}, ...}
    "intelligence_running": False,
    "recommendation":       None,  # {asset, action, amount_pct, reasoning, yield_rank}
}


def _get(key):
    with _lock:
        return _state.get(key)


def _set(**kw):
    with _lock:
        _state.update(kw)


# ── Per-asset chart helpers ───────────────────────────────────────────────────

def _set_chart(symbol: str, json_str: str) -> None:
    with _lock:
        d = dict(_state.get("chart_json") or {})
        d[symbol] = json_str
        _state["chart_json"] = d


def _get_chart(symbol: str) -> str | None:
    with _lock:
        return (_state.get("chart_json") or {}).get(symbol)


# ── Per-asset risk helpers ────────────────────────────────────────────────────

def _is_risk_analysing(symbol: str) -> bool:
    with _lock:
        return bool((_state.get("risk_analysing") or {}).get(symbol, False))


def _set_risk_analysing(symbol: str, value: bool) -> None:
    with _lock:
        d = dict(_state.get("risk_analysing") or {})
        d[symbol] = value
        _state["risk_analysing"] = d


def _get_risk_metrics(symbol: str) -> dict | None:
    with _lock:
        return (_state.get("risk_metrics") or {}).get(symbol)


def _set_risk_metrics(symbol: str, metrics: dict) -> None:
    with _lock:
        d = dict(_state.get("risk_metrics") or {})
        d[symbol] = metrics
        _state["risk_metrics"] = d


def _get_risk_analysis(symbol: str) -> dict | None:
    with _lock:
        return (_state.get("risk_analysis") or {}).get(symbol)


def _set_risk_analysis(symbol: str, analysis: dict) -> None:
    with _lock:
        d = dict(_state.get("risk_analysis") or {})
        d[symbol] = analysis
        _state["risk_analysis"] = d


# ── Intelligence helpers ──────────────────────────────────────────────────────

def _set_asset_intelligence(symbol: str, data: dict) -> None:
    with _lock:
        d = dict(_state.get("intelligence") or {})
        d[symbol] = data
        _state["intelligence"] = d


def _get_asset_intelligence(symbol: str) -> dict | None:
    with _lock:
        return (_state.get("intelligence") or {}).get(symbol)


def _get_all_intelligence() -> dict:
    with _lock:
        return dict(_state.get("intelligence") or {})
