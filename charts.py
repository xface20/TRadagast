"""Plotly chart builders for TRadagast."""

import io

import pandas as pd
import plotly.graph_objects as go

import config
import theme


def build_price_chart(df: pd.DataFrame, trade_history: list,
                      symbol: str = "BTC") -> go.Figure:
    """Candlestick + Bollinger Band fill + SMA lines."""
    fig = go.Figure()

    # Bollinger Band fill — Scatter (not Scattergl) required for fill="tonexty"
    fig.add_trace(go.Scatter(
        x=df["time"], y=df["bb_upper"],
        name="BB Upper", line=dict(color=theme.C_BB_LINE, width=1, dash="dot"),
        showlegend=False,
    ))
    fig.add_trace(go.Scatter(
        x=df["time"], y=df["bb_lower"],
        name="BB Band", fill="tonexty", fillcolor=theme.C_BB,
        line=dict(color=theme.C_BB_LINE, width=1, dash="dot"),
    ))

    fig.add_trace(go.Candlestick(
        x=df["time"],
        open=df["open"], high=df["high"], low=df["low"], close=df["close"],
        name=symbol,
        increasing_fillcolor=theme.C_UP,   increasing_line_color=theme.C_UP,
        decreasing_fillcolor=theme.C_DOWN, decreasing_line_color=theme.C_DOWN,
    ))
    fig.add_trace(go.Scattergl(
        x=df["time"], y=df["sma20"],
        name="SMA 20", line=dict(color=theme.C_SMA20, width=1.5),
    ))
    fig.add_trace(go.Scattergl(
        x=df["time"], y=df["sma50"],
        name="SMA 50", line=dict(color=theme.C_SMA50, width=1.5),
    ))

    # Trade markers — filter by asset, handle both old and new record shapes
    asset_trades = [
        t for t in trade_history[-50:]
        if t.get("symbol", "BTC") == symbol
    ]
    buys  = [t for t in asset_trades if t.get("action") == "BUY"]
    sells = [t for t in asset_trades if t.get("action") == "SELL"]
    for trades, sym, col, name in [
        (buys,  "triangle-up",   theme.C_UP,   "BUY"),
        (sells, "triangle-down", theme.C_DOWN, "SELL"),
    ]:
        if trades:
            fig.add_trace(go.Scatter(
                x=[pd.Timestamp(t["timestamp"]) for t in trades],
                y=[t.get("price") or t.get("btc_price") for t in trades],
                mode="markers", name=name,
                marker=dict(symbol=sym, size=12, color=col,
                            line=dict(width=1.5, color="#fff")),
            ))

    fig.update_layout(
        **theme.BASE_LAYOUT,
        height=500,
        title=dict(text=f"{symbol} / USD", font=dict(size=12)),
        xaxis=dict(**theme.AXIS_BASE, rangeslider=dict(visible=False)),
        yaxis=dict(**theme.AXIS_BASE,
                   title=dict(text="Price (USD)", font=dict(color=theme.C_TEXT))),
    )
    return fig


def build_rsi_chart(df: pd.DataFrame, symbol: str = "BTC") -> go.Figure:
    fig = go.Figure()
    fig.add_hrect(y0=70, y1=100, fillcolor="rgba(255,74,110,0.07)", line_width=0)
    fig.add_hrect(y0=0,  y1=30,  fillcolor="rgba(0,200,150,0.07)",  line_width=0)
    fig.add_hline(y=70, line=dict(color=theme.C_DOWN, width=1, dash="dash"),
                  annotation_text="Overbought",
                  annotation_font=dict(color=theme.C_DOWN, size=10))
    fig.add_hline(y=30, line=dict(color=theme.C_UP, width=1, dash="dash"),
                  annotation_text="Oversold",
                  annotation_font=dict(color=theme.C_UP, size=10))
    fig.add_hline(y=50, line=dict(color=theme.C_GRID, width=1))

    fig.add_trace(go.Scattergl(
        x=df["time"], y=df["rsi"], name=f"{symbol} RSI",
        line=dict(color=theme.C_RSI, width=2),
        fill="tozeroy", fillcolor="rgba(82,130,255,0.06)",
    ))

    fig.update_layout(
        **theme.BASE_LAYOUT,
        height=380,
        title=dict(text=f"RSI (14)  —  {symbol}", font=dict(size=12)),
        showlegend=False,
        xaxis=dict(**theme.AXIS_BASE),
        yaxis=dict(**theme.AXIS_BASE, range=[0, 100],
                   title=dict(text="RSI", font=dict(color=theme.C_TEXT))),
    )
    return fig


def build_macd_chart(df: pd.DataFrame, symbol: str = "BTC") -> go.Figure:
    fig = go.Figure()

    hist_colors = [theme.C_UP if v >= 0 else theme.C_DOWN
                   for v in df["macd_hist"].fillna(0)]
    fig.add_trace(go.Bar(
        x=df["time"], y=df["macd_hist"], name="Histogram",
        marker_color=hist_colors, opacity=0.55,
    ))
    fig.add_trace(go.Scattergl(x=df["time"], y=df["macd"], name="MACD",
                               line=dict(color=theme.C_MACD, width=2)))
    fig.add_trace(go.Scattergl(x=df["time"], y=df["macd_sig"], name="Signal",
                               line=dict(color=theme.C_SIG, width=1.5, dash="dash")))
    fig.add_hline(y=0, line=dict(color=theme.C_GRID, width=1))

    fig.update_layout(
        **theme.BASE_LAYOUT,
        height=380,
        title=dict(text=f"MACD (12 · 26 · 9)  —  {symbol}", font=dict(size=12)),
        xaxis=dict(**theme.AXIS_BASE),
        yaxis=dict(**theme.AXIS_BASE,
                   title=dict(text="MACD", font=dict(color=theme.C_TEXT))),
    )
    return fig


_OVERLAY_COLORS = {
    "BTC":  "#f7931a",   # Bitcoin orange   — warm
    "ETH":  "#627eea",   # Ethereum blue    — cool
    "LTC":  "#a78bfa",   # violet/purple    — distinct from blue & orange
    "Gold": "#ffd700",   # bright yellow    — distinct from orange BTC
    "Oil":  "#2dd4bf",   # teal/cyan        — distinct from all others
}
_OVERLAY_ORDER = ["BTC", "ETH", "LTC", "Gold", "Oil"]


def build_overlay_chart(df_json: str,
                        visible: list | None = None,
                        shapes: list | None = None) -> go.Figure:
    """5-asset normalised performance overlay with optional drawing shapes."""
    df = pd.read_json(io.StringIO(df_json), orient="split")
    df["time"] = pd.to_datetime(df["time"])

    vis = set(visible) if visible else set(_OVERLAY_ORDER)
    fig = go.Figure()
    fig.add_hline(y=100, line=dict(color=theme.C_GRID, width=1, dash="dot"))

    for col in _OVERLAY_ORDER:
        if col not in df.columns or col not in vis:
            continue
        series = df[col].dropna()
        if series.empty:
            continue
        first = series.iloc[0]
        rebased = series / first * 100 if first != 0 else series
        chg = rebased.iloc[-1] - 100
        fig.add_trace(go.Scattergl(
            x=df["time"], y=rebased,
            name=f"{col}  {chg:+.1f}%",
            line=dict(color=_OVERLAY_COLORS.get(col, "#fff"), width=2),
        ))

    _layout = {**theme.BASE_LAYOUT, "margin": dict(l=60, r=40, t=50, b=36)}
    fig.update_layout(
        **_layout,
        height=560,
        title=dict(text="Normalised Performance  ·  rebased to 100", font=dict(size=12)),
        xaxis=dict(**theme.AXIS_BASE),
        yaxis=dict(**theme.AXIS_BASE,
                   title=dict(text="Rebased (100 = period start)",
                              font=dict(color=theme.C_TEXT))),
        shapes=shapes or [],
        newshape=dict(line=dict(color="#00c896", width=2)),
    )
    return fig


def build_macro_chart(macro_json: str) -> go.Figure:
    """Normalised performance chart: BTC, Gold, Oil rebased to 100 at period start."""
    df = pd.read_json(io.StringIO(macro_json), orient="split")
    df["time"] = pd.to_datetime(df["time"])

    for col in ("BTC", "Gold", "Oil"):
        first    = df[col].iloc[0]
        df[col]  = df[col] / first * 100

    btc_chg  = df["BTC"].iloc[-1]  - 100
    gold_chg = df["Gold"].iloc[-1] - 100
    oil_chg  = df["Oil"].iloc[-1]  - 100

    fig = go.Figure()
    fig.add_hline(y=100, line=dict(color=theme.C_GRID, width=1, dash="dot"))

    fig.add_trace(go.Scattergl(
        x=df["time"], y=df["BTC"],
        name=f"BTC  {btc_chg:+.1f}%",
        line=dict(color=theme.C_UP, width=2),
        yaxis="y1",
    ))
    fig.add_trace(go.Scattergl(
        x=df["time"], y=df["Gold"],
        name=f"Gold  {gold_chg:+.1f}%",
        line=dict(color=theme.C_GOLD, width=2),
        yaxis="y1",
    ))
    fig.add_trace(go.Scattergl(
        x=df["time"], y=df["Oil"],
        name=f"Oil (USO)  {oil_chg:+.1f}%",
        line=dict(color=theme.C_OIL, width=2, dash="dot"),
        yaxis="y2",
    ))

    _layout = {**theme.BASE_LAYOUT, "margin": dict(l=60, r=72, t=42, b=36)}
    fig.update_layout(
        **_layout,
        height=500,
        title=dict(
            text=f"{config.CHART_DAYS}-Day Relative Performance  ·  rebased to 100",
            font=dict(size=12),
        ),
        xaxis=dict(**theme.AXIS_BASE),
        yaxis=dict(**theme.AXIS_BASE,
                   title=dict(text="BTC · Gold", font=dict(color=theme.C_TEXT, size=10))),
        yaxis2=dict(
            gridcolor=theme.C_GRID, gridwidth=1, showgrid=False,
            zeroline=False, tickfont=dict(color=theme.C_OIL, size=10),
            title=dict(text="Oil (USO)", font=dict(color=theme.C_OIL, size=10)),
            overlaying="y", side="right",
        ),
    )
    return fig
