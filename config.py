"""TRadagast runtime configuration — every value overridable via environment variable."""

import logging
import logging.handlers
import os
import sys

# ── LLM ───────────────────────────────────────────────────────────────────────
OLLAMA_URL   = os.environ.get("OLLAMA_URL",   "http://localhost:11434/api/chat")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "llama3.2:3b")

# ── Bot timing ────────────────────────────────────────────────────────────────
DEFAULT_INTERVAL = int(os.environ.get("BOT_INTERVAL",    "300"))
CONFIRM_TIMEOUT  = int(os.environ.get("CONFIRM_TIMEOUT", "300"))

# ── Chart data ────────────────────────────────────────────────────────────────
CHART_DAYS = int(os.environ.get("CHART_DAYS", "14"))

# ── Server ────────────────────────────────────────────────────────────────────
HOST = os.environ.get("DASH_HOST", "0.0.0.0")
PORT = int(os.environ.get("DASH_PORT", "8050"))

# ── Logging ───────────────────────────────────────────────────────────────────
LOG_FILE         = os.environ.get("LOG_FILE",          "tradagast.log")
LOG_MAX_BYTES    = int(os.environ.get("LOG_MAX_BYTES",  str(5 * 1024 * 1024)))
LOG_BACKUP_COUNT = int(os.environ.get("LOG_BACKUPS",   "3"))


# ── Timeframes (yfinance period + interval) ───────────────────────────────────
TIMEFRAMES = {
    "ALL": {"period": "max",  "interval": "1d",  "label": "All Time"},
    "1Y":  {"period": "1y",   "interval": "1d",  "label": "1 Year"},
    "3M":  {"period": "3mo",  "interval": "1h",  "label": "3 Months"},
    "1W":  {"period": "7d",   "interval": "30m", "label": "1 Week"},
    "1D":  {"period": "1d",   "interval": "5m",  "label": "1 Day"},
    "1H":  {"period": "1d",   "interval": "1m",  "label": "1 Hour"},
}

OVERLAY_YF_SYMBOLS = {
    "BTC":  "BTC-USD",
    "ETH":  "ETH-USD",
    "LTC":  "LTC-USD",
    "Gold": "GC=F",
    "Oil":  "USO",
}

ANALYSES_DIR = os.environ.get(
    "ANALYSES_DIR",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "analyses"),
)


def setup_logging() -> None:
    """Configure root logger: stdout + rotating file (if LOG_FILE is set)."""
    fmt = "%(asctime)s  %(levelname)-7s  %(message)s"
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stdout)]
    if LOG_FILE:
        handlers.append(
            logging.handlers.RotatingFileHandler(
                LOG_FILE,
                maxBytes=LOG_MAX_BYTES,
                backupCount=LOG_BACKUP_COUNT,
                encoding="utf-8",
            )
        )
    logging.basicConfig(level=logging.INFO, format=fmt, handlers=handlers, force=True)
