"""AutoGen Swarm orchestrator — replaces the bot_worker thread.

Agent pipeline per trading cycle:
  PriceAgent → TradingAgent → IntelligenceAgent
                  ↓ (per BUY/SELL)
           ConfirmationAgent (human-in-the-loop via dashboard)
"""

import asyncio
import logging
import time
import threading

# Suppress AutoGen's verbose internal message logging
logging.getLogger("autogen_core").setLevel(logging.WARNING)
logging.getLogger("autogen_agentchat").setLevel(logging.WARNING)

from autogen_agentchat.agents import AssistantAgent
from autogen_agentchat.conditions import MaxMessageTermination, TextMentionTermination
from autogen_agentchat.teams import Swarm
from autogen_ext.models.openai import OpenAIChatCompletionClient

import config
import state
from agent_tools import (
    tool_fetch_prices,
    tool_analyse_asset,
    tool_propose_trade,
    tool_run_intelligence,
)


# ── Ollama client (OpenAI-compatible) ─────────────────────────────────────────

def _ollama_client(model: str | None = None) -> OpenAIChatCompletionClient:
    """Create an OpenAI-compatible client pointing at local Ollama."""
    return OpenAIChatCompletionClient(
        model=model or config.OLLAMA_MODEL_FAST,
        base_url="http://localhost:11434/v1",
        api_key="ollama",           # required by the client but ignored by Ollama
        model_info={
            "vision":            False,
            "function_calling":  True,
            "json_output":       True,
            "structured_output": False,
            "family":            "unknown",
        },
    )


# ── Agent definitions ─────────────────────────────────────────────────────────

def _make_price_agent() -> AssistantAgent:
    return AssistantAgent(
        name="PriceAgent",
        model_client=_ollama_client(config.OLLAMA_MODEL_NANO),
        tools=[tool_fetch_prices],
        handoffs=["TradingAgent"],
        system_message=(
            "You are PriceAgent. Fetch live prices and portfolio state by calling "
            "tool_fetch_prices(), then immediately hand off to TradingAgent."
        ),
    )


def _make_trading_agent() -> AssistantAgent:
    return AssistantAgent(
        name="TradingAgent",
        model_client=_ollama_client(config.OLLAMA_MODEL_FAST),
        tools=[tool_analyse_asset, tool_propose_trade],
        handoffs=["IntelligenceAgent"],
        system_message=(
            "You are TradingAgent. Analyse each asset in sequence:\n"
            "1. Call tool_analyse_asset('BTC')\n"
            "2. Call tool_analyse_asset('ETH')\n"
            "3. Call tool_analyse_asset('LTC')\n"
            "For each result where action is BUY or SELL and amount_usd > 0, "
            "call tool_propose_trade() with the exact symbol, action, amount_usd, and reasoning. "
            "After all three assets are analysed, hand off to IntelligenceAgent."
        ),
    )


def _make_intelligence_agent() -> AssistantAgent:
    return AssistantAgent(
        name="IntelligenceAgent",
        model_client=_ollama_client(config.OLLAMA_MODEL_NANO),
        tools=[tool_run_intelligence],
        system_message=(
            "You are IntelligenceAgent. Call tool_run_intelligence() to start the full "
            "5-asset intelligence pipeline (sentiment, quantitative, qualitative analysis, "
            "and cross-asset yield recommendation). "
            "After the call returns, respond with exactly: CYCLE_COMPLETE"
        ),
    )


# ── Swarm team ────────────────────────────────────────────────────────────────

def _build_swarm() -> Swarm:
    termination = (
        TextMentionTermination("CYCLE_COMPLETE")
        | MaxMessageTermination(40)
    )
    return Swarm(
        participants=[
            _make_price_agent(),
            _make_trading_agent(),
            _make_intelligence_agent(),
        ],
        termination_condition=termination,
    )


# ── Async cycle runner ────────────────────────────────────────────────────────

async def _run_cycle() -> None:
    state._set(bot_status="ANALYSING")
    try:
        swarm  = _build_swarm()
        result = await swarm.run(
            task=(
                "Run one complete trading cycle:\n"
                "1. PriceAgent fetches live prices.\n"
                "2. TradingAgent analyses BTC, ETH, LTC and proposes any trades.\n"
                "3. IntelligenceAgent runs the 5-asset intelligence pipeline.\n"
                "IntelligenceAgent must signal completion when done."
            )
        )
        msgs = getattr(result, "messages", [])
        logging.info("Agent cycle complete — %d messages exchanged", len(msgs))
    except Exception:
        logging.exception("Agent cycle failed")
        state._set(bot_status="ERROR")
    finally:
        state._set(
            bot_status="IDLE",
            next_cycle_ts=time.time() + config.DEFAULT_INTERVAL,
        )


# ── Drop-in replacement for bot_worker ───────────────────────────────────────

def agent_orchestrator(interval: int = config.DEFAULT_INTERVAL) -> None:
    """Long-running thread that replaces bot_worker.

    Runs an AutoGen Swarm trading cycle on a fixed interval.
    Each cycle: PriceAgent → TradingAgent → IntelligenceAgent.
    """
    logging.info("Agent orchestrator started (AutoGen Swarm)  interval=%ds", interval)
    state._set(bot_status="IDLE")
    time.sleep(12)          # stagger away from price poller startup

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    while True:
        try:
            loop.run_until_complete(_run_cycle())
        except Exception:
            logging.exception("Orchestrator crashed — restarting in 10s")
            state._set(bot_status="ERROR")
            time.sleep(10)
            continue

        logging.info("Next agent cycle in %ds", interval)
        time.sleep(interval)
