"""Risk metrics computation, LLM risk analysis, and Dash display components."""

import io
import logging
import threading

import pandas as pd
import plotly.graph_objects as go
from dash import dcc, html
import dash_bootstrap_components as dbc

import state
import theme
from llm import llm_risk


# ── Metrics computation ────────────────────────────────────────────────────────

def calc_risk_metrics(df: pd.DataFrame, portfolio: dict, symbol: str = "BTC") -> dict:
    c       = df["close"]
    returns = c.pct_change().dropna()

    vol_ann = float(returns.std() * (6 * 365) ** 0.5) if len(returns) > 1 else 0.0

    rsi_vals     = df["rsi"].dropna()
    current_rsi  = float(rsi_vals.iloc[-1]) if len(rsi_vals) > 0 else 50.0

    macd_last    = df["macd"].iloc[-1]
    sig_last     = df["macd_sig"].iloc[-1]
    macd_bearish = bool(pd.notna(macd_last) and pd.notna(sig_last) and macd_last < sig_last)

    total    = portfolio.get("total_value_usd", 10_000)
    val_key  = f"{symbol.lower()}_value_usd"
    asset_val = portfolio.get(val_key, 0)
    asset_pct = (asset_val / total * 100) if total > 0 else 0.0

    lookback      = min(42, len(c))
    recent_high   = float(c.tail(lookback).max())
    current_price = float(c.iloc[-1])
    drawdown_pct  = ((current_price - recent_high) / recent_high * 100) if recent_high > 0 else 0.0

    daily_ret = returns.rolling(6).sum().dropna()
    var_95    = float(daily_ret.quantile(0.05)) * total if len(daily_ret) > 0 else 0.0

    bb_u  = float(df["bb_upper"].iloc[-1]) if pd.notna(df["bb_upper"].iloc[-1]) else current_price
    bb_l  = float(df["bb_lower"].iloc[-1]) if pd.notna(df["bb_lower"].iloc[-1]) else current_price
    bb_w  = bb_u - bb_l
    bb_pos = ((current_price - bb_l) / bb_w * 100) if bb_w > 0 else 50.0

    vol_risk = min(40, vol_ann * 80)
    rsi_risk = abs(current_rsi - 50) / 50 * 30
    dd_risk  = min(30, abs(drawdown_pct) * 3)
    score    = min(100, max(0, vol_risk + rsi_risk + dd_risk))

    return {
        "score":        round(score, 1),
        "vol_ann_pct":  round(vol_ann * 100, 1),
        "rsi":          round(current_rsi, 1),
        "macd_bearish": macd_bearish,
        "asset_pct":    round(asset_pct, 1),
        "symbol":       symbol,
        "drawdown_pct": round(drawdown_pct, 2),
        "var_95_usd":   round(var_95, 0),
        "bb_pos_pct":   round(bb_pos, 1),
        "price":        round(current_price, 2),
    }


# ── Background analysis trigger ────────────────────────────────────────────────

def _trigger_risk_analysis(symbol: str, chart_json: str, portfolio: dict) -> None:
    if state._is_risk_analysing(symbol):
        return
    state._set_risk_analysing(symbol, True)

    def _worker():
        try:
            df = pd.read_json(io.StringIO(chart_json), orient="split")
            df["time"] = pd.to_datetime(df["time"])
            metrics = calc_risk_metrics(df, portfolio, symbol)
            state._set_risk_metrics(symbol, metrics)
            analysis = llm_risk(symbol, metrics)
            if analysis:
                state._set_risk_analysis(symbol, analysis)
        except Exception as e:
            logging.warning("Risk analysis failed for %s: %s", symbol, e)
        finally:
            state._set_risk_analysing(symbol, False)

    threading.Thread(target=_worker, daemon=True, name=f"risk-{symbol}").start()


# ── Plotly gauge ───────────────────────────────────────────────────────────────

def build_risk_gauge(score: float) -> go.Figure:
    if score < 35:
        color, label = theme.C_UP,    "LOW"
    elif score < 65:
        color, label = theme.C_SMA20, "MEDIUM"
    else:
        color, label = theme.C_DOWN,  "HIGH"

    fig = go.Figure(go.Indicator(
        mode="gauge+number",
        value=score,
        number={"font": {"color": color, "size": 34, "family": "monospace"},
                "suffix": " / 100"},
        gauge={
            "axis": {"range": [0, 100],
                     "tickfont": {"color": theme.C_TEXT, "size": 9},
                     "tickcolor": theme.C_GRID},
            "bar": {"color": color, "thickness": 0.22},
            "bgcolor": theme.C_CHART,
            "borderwidth": 0,
            "steps": [
                {"range": [0,  35],  "color": "rgba(0,200,150,0.12)"},
                {"range": [35, 65],  "color": "rgba(240,165,0,0.12)"},
                {"range": [65, 100], "color": "rgba(255,74,110,0.12)"},
            ],
            "threshold": {"line": {"color": color, "width": 3},
                          "thickness": 0.8, "value": score},
        },
        title={"text": f"RISK SCORE — <b>{label}</b>",
               "font": {"color": theme.C_TEXT, "size": 11, "family": "monospace"}},
        domain={"x": [0, 1], "y": [0, 1]},
    ))
    _gauge_layout = {**theme.BASE_LAYOUT, "margin": dict(l=20, r=20, t=55, b=10)}
    fig.update_layout(**_gauge_layout, height=240)
    return fig


# ── Dash display helpers ───────────────────────────────────────────────────────

def _metric_cell(label: str, value: str, color: str = theme.C_TEXT) -> dbc.Col:
    return dbc.Col(html.Div([
        html.Div(label, style={
            "fontSize": "0.6rem", "color": "#777",
            "letterSpacing": "0.05em", "textTransform": "uppercase",
            "fontFamily": "monospace", "marginBottom": "2px",
        }),
        html.Div(value, style={
            "fontSize": "0.95rem", "fontWeight": "bold",
            "color": color, "fontFamily": "monospace",
        }),
    ], style={**theme.CARD, "padding": "8px 10px", "textAlign": "center"}), width=4)


def _risk_list(items: list, is_risk: bool) -> html.Div:
    if not items:
        return html.P("None identified.", className="text-muted small")
    name_key  = "name"   if is_risk else "action"
    level_key = "level"  if is_risk else "priority"
    lc = {"HIGH": "danger", "MEDIUM": "warning", "LOW": "success"}
    rows = []
    for item in items[:3]:
        lvl = item.get(level_key, "LOW")
        rows.append(html.Div([
            dbc.Row([
                dbc.Col(
                    dbc.Badge(lvl, color=lc.get(lvl, "secondary"),
                              style={"fontFamily": "monospace", "fontSize": "0.7rem"}),
                    width="auto",
                ),
                dbc.Col(
                    html.Span(item.get(name_key, ""),
                              style={"fontSize": "0.85rem", "fontWeight": "bold",
                                     "color": "#ddd"}),
                ),
            ], align="center", className="mb-1 g-1"),
            html.P(item.get("note", ""), className="text-muted mb-2",
                   style={"fontSize": "0.77rem", "paddingLeft": "4px"}),
        ]))
    return html.Div(rows)


def build_risk_display(symbol: str, chart_json: str | None) -> html.Div:
    portfolio = state._get("last_portfolio") or {}
    metrics   = state._get_risk_metrics(symbol)
    analysis  = state._get_risk_analysis(symbol)
    analysing = state._is_risk_analysing(symbol)

    if chart_json and not analysing and metrics is None:
        _trigger_risk_analysis(symbol, chart_json, portfolio)

    score     = metrics["score"] if metrics else 0.0
    gauge_fig = build_risk_gauge(score)

    if metrics:
        sym = metrics.get("symbol", symbol)
        rsi_c = (theme.C_DOWN if metrics["rsi"] > 70
                 else theme.C_UP if metrics["rsi"] < 30 else theme.C_TEXT)
        dd_c  = theme.C_DOWN if metrics["drawdown_pct"] < -5 else theme.C_TEXT
        vol_c = (theme.C_DOWN if metrics["vol_ann_pct"] > 80
                 else theme.C_SMA20 if metrics["vol_ann_pct"] > 50 else theme.C_UP)
        metrics_el = dbc.Row([
            _metric_cell("Volatility (ann)",       f"{metrics['vol_ann_pct']:.1f}%",  vol_c),
            _metric_cell("RSI (14)",               f"{metrics['rsi']:.1f}",            rsi_c),
            _metric_cell("7d Drawdown",            f"{metrics['drawdown_pct']:+.2f}%", dd_c),
            _metric_cell(f"{sym} Concentration",   f"{metrics['asset_pct']:.1f}%",
                         theme.C_DOWN if metrics["asset_pct"] > 80 else
                         theme.C_SMA20 if metrics["asset_pct"] > 60 else theme.C_TEXT),
            _metric_cell("1d VaR (95%)",           f"-${abs(metrics['var_95_usd']):,.0f}",
                         theme.C_DOWN),
            _metric_cell("BB Position",            f"{metrics['bb_pos_pct']:.0f}%",
                         theme.C_DOWN if metrics["bb_pos_pct"] > 85 else
                         theme.C_UP   if metrics["bb_pos_pct"] < 15 else theme.C_TEXT),
        ], className="g-2 mb-2")
    else:
        metrics_el = html.P("Computing metrics…", className="text-muted small")

    if analysis:
        factors_el   = _risk_list(analysis.get("factors",   []), is_risk=True)
        mitigants_el = _risk_list(analysis.get("mitigants", []), is_risk=False)
        summary      = analysis.get("summary", "")
    else:
        msg          = "Analysing with AI…" if analysing else "Waiting for data…"
        factors_el   = html.P(msg, className="text-muted small")
        mitigants_el = html.Div()
        summary      = ""

    return html.Div([
        dbc.Row([
            dbc.Col(dcc.Graph(figure=gauge_fig, config={"displayModeBar": False},
                              style={"borderRadius": "8px"}), width=4),
            dbc.Col([
                html.P(f"{symbol} RISK METRICS",
                       className="text-uppercase text-muted mb-2",
                       style={"fontSize": "0.7rem", "letterSpacing": "0.1em"}),
                metrics_el,
            ], width=8),
        ], className="mb-3"),
        dbc.Row([
            dbc.Col(dbc.Card(dbc.CardBody([
                html.P("RISK FACTORS", className="text-uppercase text-muted mb-2",
                       style={"fontSize": "0.7rem", "letterSpacing": "0.1em"}),
                factors_el,
            ]), style=theme.CARD), width=6),
            dbc.Col(dbc.Card(dbc.CardBody([
                html.P("MITIGANTS", className="text-uppercase text-muted mb-2",
                       style={"fontSize": "0.7rem", "letterSpacing": "0.1em"}),
                mitigants_el,
            ]), style=theme.CARD), width=6),
        ], className="mb-3"),
        dbc.Card(dbc.CardBody([
            html.P("AI RISK COMMENTARY",
                   className="text-uppercase text-muted mb-1",
                   style={"fontSize": "0.7rem", "letterSpacing": "0.1em"}),
            html.P(
                summary if summary else ("Analysing…" if analysing else "Waiting for AI analysis…"),
                className="text-muted mb-0",
                style={"fontSize": "0.85rem", "fontStyle": "italic"},
            ),
        ]), style=theme.CARD),
    ], style={"paddingTop": "6px"})
