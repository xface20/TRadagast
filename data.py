"""Data fetching and technical-indicator computation for TRadagast."""

import logging

import pandas as pd
import requests
import yfinance as yf

import config
from tools import COINGECKO_IDS, COINGECKO_OHLC_URL


def add_indicators(df: pd.DataFrame) -> pd.DataFrame:
    c               = df["close"]
    df["sma20"]     = c.rolling(20).mean()
    df["sma50"]     = c.rolling(50).mean()
    df["bb_mid"]    = c.rolling(20).mean()
    _std            = c.rolling(20).std()
    df["bb_upper"]  = df["bb_mid"] + 2 * _std
    df["bb_lower"]  = df["bb_mid"] - 2 * _std
    delta           = c.diff()
    gain            = delta.clip(lower=0).rolling(14).mean()
    loss            = (-delta.clip(upper=0)).rolling(14).mean()
    df["rsi"]       = 100 - (100 / (1 + gain / loss))
    ema12           = c.ewm(span=12, adjust=False).mean()
    ema26           = c.ewm(span=26, adjust=False).mean()
    df["macd"]      = ema12 - ema26
    df["macd_sig"]  = df["macd"].ewm(span=9, adjust=False).mean()
    df["macd_hist"] = df["macd"] - df["macd_sig"]
    return df


def fetch_ohlc(symbol: str = "BTC", days: int = config.CHART_DAYS) -> pd.DataFrame:
    coin_id = COINGECKO_IDS[symbol]
    url     = COINGECKO_OHLC_URL.format(coin_id=coin_id)
    r = requests.get(url, params={"vs_currency": "usd", "days": str(days)}, timeout=15)
    r.raise_for_status()
    df = pd.DataFrame(r.json(), columns=["ts", "open", "high", "low", "close"])
    df["time"] = pd.to_datetime(df["ts"], unit="ms", utc=True)
    return df.drop("ts", axis=1).sort_values("time").reset_index(drop=True)


def _strip_tz(idx):
    """Convert tz-aware DatetimeIndex to tz-naive UTC."""
    if hasattr(idx, "tz") and idx.tz is not None:
        return idx.tz_convert(None)
    return idx


def fetch_ohlc_yf(symbol: str = "BTC", timeframe: str = "3M") -> pd.DataFrame:
    """Fetch OHLC bars from yfinance for a given timeframe key."""
    yf_sym = config.OVERLAY_YF_SYMBOLS.get(symbol, "BTC-USD")
    tf_cfg = config.TIMEFRAMES.get(timeframe, config.TIMEFRAMES["3M"])

    raw = yf.download(yf_sym, period=tf_cfg["period"], interval=tf_cfg["interval"],
                      progress=False, auto_adjust=True)
    if raw.empty:
        raise RuntimeError(f"No yfinance data for {symbol} ({yf_sym})")

    def _col(name):
        c = raw[name]
        return c.iloc[:, 0] if isinstance(c, pd.DataFrame) else c

    df = pd.DataFrame({
        "time":  _strip_tz(raw.index),
        "open":  _col("Open").values,
        "high":  _col("High").values,
        "low":   _col("Low").values,
        "close": _col("Close").values,
    })
    df["time"] = pd.to_datetime(df["time"])

    # For 1H view: keep only the last 60 minutes of the day's data
    if timeframe == "1H" and len(df) > 0:
        cutoff = df["time"].max() - pd.Timedelta(hours=1)
        df = df[df["time"] >= cutoff].reset_index(drop=True)

    return df.reset_index(drop=True)


def fetch_overlay_data(timeframe: str = "3M") -> pd.DataFrame:
    """Fetch close-price series for all 5 overlay assets, aligned on a common index."""
    tf_cfg = config.TIMEFRAMES.get(timeframe, config.TIMEFRAMES["3M"])
    series: dict[str, pd.Series] = {}

    for label, yf_sym in config.OVERLAY_YF_SYMBOLS.items():
        try:
            raw   = yf.download(yf_sym, period=tf_cfg["period"],
                                interval=tf_cfg["interval"],
                                progress=False, auto_adjust=True)
            close = raw["Close"]
            if isinstance(close, pd.DataFrame):
                close = close.iloc[:, 0]
            close.index = _strip_tz(close.index)
            series[label] = close
        except Exception as exc:
            logging.warning("fetch_overlay_data: skipping %s — %s", label, exc)

    if not series:
        raise RuntimeError("fetch_overlay_data: no data returned for any symbol")

    df = pd.concat(series, axis=1)
    df = df.ffill().dropna()           # forward-fill gaps (market hours differ)

    # For 1H view: keep only last 60 minutes
    if timeframe == "1H" and len(df) > 0:
        cutoff = df.index.max() - pd.Timedelta(hours=1)
        df = df[df.index >= cutoff]

    df.index.name = "time"
    return df.reset_index()


def fetch_macro(days: int = config.CHART_DAYS) -> pd.DataFrame:
    """Fetch BTC, Gold (GC=F), and Oil (USO ETF) closes resampled to 4-hour bars.

    Uses USO (an oil ETF) instead of CL=F futures to avoid contract-rollover
    price discontinuities that distort the rebased performance chart.
    """
    period = f"{days + 3}d"
    series: dict[str, pd.Series] = {}
    for symbol, label in [("BTC-USD", "BTC"), ("GC=F", "Gold"), ("USO", "Oil")]:
        try:
            raw   = yf.download(symbol, period=period, interval="1h",
                                 progress=False, auto_adjust=True)
            close = raw["Close"]
            if isinstance(close, pd.DataFrame):
                close = close.iloc[:, 0]
            series[label] = close.resample("4h").last()
        except Exception as exc:
            logging.warning("fetch_macro: skipping %s — %s", symbol, exc)

    if not series:
        raise RuntimeError("fetch_macro: no data returned for any symbol")

    df = pd.concat(series, axis=1).dropna()
    df.index.name = "time"
    return df.reset_index()
