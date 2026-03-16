"""
TRadagast Dashboard — BTC · ETH · LTC trading visualisation with AI confirmation.

Pages
  /           → Analysis landing page (5-asset overlay, drawing tools, save/load)
  /trade      → Trading dashboard (per-asset charts, bot controls, AI chat)

Run directly:    python3 dashboard.py [--interval 300] [--port 8050]
WSGI (Gunicorn): gunicorn -w 1 -b 0.0.0.0:8050 --timeout 120 "dashboard:server"
"""

import io
import logging
import threading
import time

import pandas as pd
from dash import (Dash, Input, Output, State,
                  callback_context, dcc, html, no_update)
import dash_bootstrap_components as dbc

import config
import theme
import state
from data import fetch_ohlc_yf, fetch_ohlc, fetch_macro, add_indicators
from llm import llm_chat
from risk import _trigger_risk_analysis, build_risk_display
from charts import (build_price_chart, build_rsi_chart,
                    build_macd_chart, build_macro_chart)
from workers import price_poller
from orchestrator import agent_orchestrator
from tools import ASSET_SYMBOLS, load_portfolio
from pages.analysis import analysis_layout, register_callbacks as _register_analysis

# ── Dash app ──────────────────────────────────────────────────────────────────

app = Dash(
    __name__,
    external_stylesheets=[dbc.themes.CYBORG],
    title="⚡ TRadagast",
    suppress_callback_exceptions=True,
)
server = app.server   # WSGI entry point for Gunicorn


# ── Health endpoint ───────────────────────────────────────────────────────────

@server.route("/health")
def health():
    import json as _json
    payload = {"status": "ok", "bot": state._get("bot_status")}
    return _json.dumps(payload), 200, {"Content-Type": "application/json"}


# ── Asset colours & metadata ──────────────────────────────────────────────────

_ASSET_META = {
    "BTC": {"color": "warning",   "hex": "#f0a500"},
    "ETH": {"color": "info",      "hex": "#627eea"},
    "LTC": {"color": "secondary", "hex": "#b0b0c0"},
}

_TRADE_TFS = list(config.TIMEFRAMES.keys())   # ["ALL","1Y","3M","1W","1D","1H"]


def _price_group(sym: str) -> html.Span:
    """Compact price display for one asset in the header."""
    meta = _ASSET_META[sym]
    return html.Span([
        html.Span(sym + " ", style={"color": "#888", "fontSize": "0.8rem",
                                    "fontFamily": "monospace"}),
        html.Span(id=f"live-{sym}-dir",
                  style={"fontFamily": "monospace", "fontWeight": "bold",
                         "marginRight": "1px", "fontSize": "0.85rem"}),
        html.Span(id=f"live-{sym}-price",
                  style={"fontFamily": "monospace", "fontWeight": "bold",
                         "color": meta["hex"], "marginRight": "4px"}),
        html.Span(id=f"live-{sym}-chg",
                  style={"fontFamily": "monospace", "fontSize": "0.78rem",
                         "marginRight": "8px"}),
    ])


# ── Shared header ─────────────────────────────────────────────────────────────

def _header() -> dbc.Navbar:
    return dbc.Navbar(
        dbc.Container(
            fluid=True,
            children=dbc.Row([
                dbc.Col(html.Span([
                    html.Span("⚡ TRADAGAST",
                              style={"fontFamily": "monospace", "fontWeight": "bold",
                                     "fontSize": "1.1rem", "color": "#f0a500",
                                     "marginRight": "16px"}),
                    dbc.ButtonGroup([
                        dbc.Button("📊 Analysis", id="nav-analysis", n_clicks=0,
                                   color="secondary", outline=True, size="sm",
                                   style={"fontFamily": "monospace", "fontSize": "0.78rem"}),
                        dbc.Button("💹 Trading",  id="nav-trading",  n_clicks=0,
                                   color="secondary", outline=False, size="sm",
                                   style={"fontFamily": "monospace", "fontSize": "0.78rem"}),
                    ]),
                ]), width="auto"),
                dbc.Col(html.Span([
                    _price_group("BTC"),
                    html.Span("·", style={"color": "#333", "margin": "0 4px"}),
                    _price_group("ETH"),
                    html.Span("·", style={"color": "#333", "margin": "0 4px"}),
                    _price_group("LTC"),
                    html.Span("● ", style={"color": theme.C_UP, "fontSize": "0.7rem",
                                           "marginLeft": "4px"}),
                    html.Span(id="live-ts",
                              style={"color": theme.C_UP, "fontSize": "0.7rem",
                                     "fontFamily": "monospace"}),
                ]), className="text-center", width=True),
                dbc.Col(html.Span([
                    html.Span("Portfolio  ",
                              style={"color": "#888", "fontSize": "0.85rem"}),
                    html.Span(id="live-total",
                              style={"fontFamily": "monospace", "fontWeight": "bold",
                                     "color": "#eee"}),
                ]), className="text-center", width=True),
                dbc.Col(html.Span(id="live-status-badge"),
                        className="text-end", width="auto"),
            ], align="center"),
        ),
        color="#0e0e1c", dark=True,
        style={"borderBottom": "1px solid #2e2e50", "marginBottom": "16px"},
    )


# ── Trading page layout ───────────────────────────────────────────────────────

def _trade_layout() -> html.Div:
    _tf_btn = {"fontFamily": "monospace", "fontSize": "0.72rem", "minWidth": "40px"}
    return html.Div([
        dbc.Row([

            # Left: Asset selector + timeframe + Charts
            dbc.Col([

                # Asset selector + timeframe in one row
                html.Div([
                    dbc.ButtonGroup([
                        dbc.Button("₿ BTC", id="btn-BTC", n_clicks=0, size="sm",
                                   color="warning",   outline=False,
                                   style={"fontFamily": "monospace", "fontWeight": "bold",
                                          "minWidth": "72px"}),
                        dbc.Button("Ξ ETH", id="btn-ETH", n_clicks=0, size="sm",
                                   color="info",      outline=True,
                                   style={"fontFamily": "monospace", "fontWeight": "bold",
                                          "minWidth": "72px"}),
                        dbc.Button("Ł LTC", id="btn-LTC", n_clicks=0, size="sm",
                                   color="secondary", outline=True,
                                   style={"fontFamily": "monospace", "fontWeight": "bold",
                                          "minWidth": "72px"}),
                    ]),
                    html.Span("·", style={"color": "#333", "margin": "0 10px",
                                         "fontSize": "1.2rem"}),
                    html.Span("TF", style={"color": "#888", "fontSize": "0.72rem",
                                           "fontFamily": "monospace",
                                           "letterSpacing": "0.05em",
                                           "marginRight": "4px"}),
                    dbc.ButtonGroup([
                        dbc.Button(tf, id=f"btn-tftrade-{tf}", n_clicks=0, size="sm",
                                   color="primary", outline=(tf != "3M"),
                                   style=_tf_btn)
                        for tf in _TRADE_TFS
                    ]),
                ], style={"display": "flex", "alignItems": "center",
                          "flexWrap": "wrap", "gap": "4px",
                          "marginBottom": "10px"}),

                # Chart tabs
                dbc.Tabs(
                    id="chart-tabs",
                    active_tab="tab-price",
                    className="mb-1",
                    children=[
                        dbc.Tab(label="📈  Price · BB · SMA", tab_id="tab-price",
                                label_style={"fontFamily": "monospace", "fontSize": "0.8rem"}),
                        dbc.Tab(label="📊  RSI (14)",          tab_id="tab-rsi",
                                label_style={"fontFamily": "monospace", "fontSize": "0.8rem"}),
                        dbc.Tab(label="📉  MACD (12·26·9)",    tab_id="tab-macd",
                                label_style={"fontFamily": "monospace", "fontSize": "0.8rem"}),
                        dbc.Tab(label="⚠  Risk",               tab_id="tab-risk",
                                label_style={"fontFamily": "monospace", "fontSize": "0.8rem",
                                             "color": theme.C_SMA20}),
                        dbc.Tab(label="🌍  Macro",             tab_id="tab-macro",
                                label_style={"fontFamily": "monospace", "fontSize": "0.8rem",
                                             "color": theme.C_GOLD}),
                    ],
                ),
                html.Div(
                    id="chart-content",
                    children=dbc.Spinner(html.Div(style={"height": "520px"}),
                                         color="primary", size="lg"),
                ),
            ], width=8),

            # Right: Bot panel
            dbc.Col([

                # Status card
                dbc.Card(dbc.CardBody([
                    html.P("BOT STATUS", className="text-uppercase text-muted mb-2",
                           style={"fontSize": "0.7rem", "letterSpacing": "0.1em"}),
                    html.Div(id="panel-bot-status"),
                    html.Div(id="panel-next-cycle", className="text-muted mt-1",
                             style={"fontSize": "0.8rem", "fontFamily": "monospace"}),
                    html.Hr(style={"borderColor": "#2e2e50", "margin": "8px 0"}),
                    html.P("LAST TRADE", className="text-uppercase text-muted mb-1",
                           style={"fontSize": "0.7rem", "letterSpacing": "0.1em"}),
                    html.Div(id="panel-last-trade", className="text-muted",
                             style={"fontSize": "0.8rem", "fontFamily": "monospace"}),
                    html.Hr(style={"borderColor": "#2e2e50", "margin": "8px 0"}),
                    html.P("HOLDINGS", className="text-uppercase text-muted mb-1",
                           style={"fontSize": "0.7rem", "letterSpacing": "0.1em"}),
                    html.Div(id="panel-holdings",
                             style={"fontSize": "0.8rem", "fontFamily": "monospace"}),
                ]), style=theme.CARD),

                # Decision card
                html.Div(
                    id="decision-wrap",
                    style={"display": "none"},
                    children=dbc.Card(
                        id="decision-card",
                        children=dbc.CardBody([
                            html.P("PENDING DECISION",
                                   className="text-uppercase text-muted mb-2",
                                   style={"fontSize": "0.7rem", "letterSpacing": "0.1em"}),
                            html.Div(id="decision-header", className="mb-2"),
                            html.P(id="decision-reasoning", className="text-muted",
                                   style={"fontSize": "0.82rem", "minHeight": "36px"}),
                            dbc.Row([
                                dbc.Col(dbc.Button(
                                    "✓  CONFIRM", id="btn-confirm",
                                    color="success", n_clicks=0,
                                    className="w-100 fw-bold",
                                    style={"letterSpacing": "0.05em"},
                                ), width=6),
                                dbc.Col(dbc.Button(
                                    "✗  REJECT", id="btn-reject",
                                    color="danger", n_clicks=0,
                                    className="w-100 fw-bold",
                                    style={"letterSpacing": "0.05em"},
                                ), width=6),
                            ], className="mb-2 g-2"),
                            html.Div(id="decision-countdown",
                                     className="text-muted text-center",
                                     style={"fontSize": "0.75rem", "fontFamily": "monospace"}),
                        ]),
                        style={**theme.CARD,
                               "border": "2px solid #00c896",
                               "boxShadow": "0 0 18px rgba(0,200,150,0.15)"},
                    ),
                ),

                # AI chat
                dbc.Card(dbc.CardBody([
                    html.P("AI ANALYST", className="text-uppercase text-muted mb-2",
                           style={"fontSize": "0.7rem", "letterSpacing": "0.1em"}),
                    html.Div(
                        id="chat-messages",
                        style={
                            "height": "240px", "overflowY": "auto",
                            "display": "flex", "flexDirection": "column", "gap": "6px",
                            "paddingRight": "4px",
                        },
                    ),
                    html.Div(style={"height": "8px"}),
                    dbc.InputGroup([
                        dbc.Input(id="chat-input",
                                  placeholder="Ask about BTC, ETH, LTC…",
                                  type="text", n_submit=0, style=theme.INPUT),
                        dbc.Button("→", id="chat-send", color="primary", n_clicks=0,
                                   style={"borderRadius": "0 6px 6px 0",
                                          "fontWeight": "bold"}),
                    ]),
                    dbc.Spinner(html.Div(id="chat-spinner-target",
                                        style={"height": "2px"}),
                                color="primary", size="sm",
                                spinner_style={"margin": "4px auto"}),
                ]), style=theme.CARD),

            ], width=4),
        ]),
    ])


# ── App layout ────────────────────────────────────────────────────────────────

app.layout = dbc.Container(
    fluid=True,
    style={"backgroundColor": theme.C_BG, "minHeight": "100vh", "padding": "0 16px 32px"},
    children=[

        dcc.Location(id="url", refresh=False),

        _header(),

        # ── Pages (show/hide via routing) ─────────────────────────────────────
        html.Div(id="page-analysis", style={"display": "none"},
                 children=analysis_layout()),
        html.Div(id="page-trade",    style={"display": "block"},
                 children=_trade_layout()),

        # ── Shared stores ─────────────────────────────────────────────────────
        dcc.Store(id="store-asset",       storage_type="memory", data="BTC"),
        dcc.Store(id="store-chart-BTC",   storage_type="memory"),
        dcc.Store(id="store-chart-ETH",   storage_type="memory"),
        dcc.Store(id="store-chart-LTC",   storage_type="memory"),
        dcc.Store(id="store-macro",       storage_type="memory"),
        dcc.Store(id="store-chat",        storage_type="memory", data=[]),
        dcc.Store(id="store-live",        storage_type="memory"),
        dcc.Store(id="store-tf-trade",    storage_type="memory", data="3M"),

        # ── Shared intervals ──────────────────────────────────────────────────
        dcc.Interval(id="iv-fast",  interval=5_000,   n_intervals=0),
        dcc.Interval(id="iv-chart", interval=60_000,  n_intervals=0),
        dcc.Interval(id="iv-risk",  interval=30_000,  n_intervals=0),
        dcc.Interval(id="iv-macro", interval=300_000, n_intervals=0),
    ],
)

# Register analysis-page callbacks
_register_analysis(app)


# ── Routing ───────────────────────────────────────────────────────────────────

@app.callback(
    Output("page-analysis",  "style"),
    Output("page-trade",     "style"),
    Output("nav-analysis",   "outline"),
    Output("nav-trading",    "outline"),
    Input("url",             "pathname"),
    Input("nav-analysis",    "n_clicks"),
    Input("nav-trading",     "n_clicks"),
)
def route(pathname, _na, _nt):
    ctx       = callback_context
    triggered = ctx.triggered[0]["prop_id"] if ctx.triggered else ""

    if "nav-analysis" in triggered:
        on_analysis = True
    elif "nav-trading" in triggered:
        on_analysis = False
    else:
        on_analysis = (pathname in ("/", "/analysis"))

    show  = {"display": "block"}
    hide  = {"display": "none"}
    if on_analysis:
        return show, hide, False, True
    return hide, show, True, False


# ── Asset selector ────────────────────────────────────────────────────────────

@app.callback(
    Output("store-asset", "data"),
    Output("btn-BTC",     "outline"),
    Output("btn-ETH",     "outline"),
    Output("btn-LTC",     "outline"),
    Input("btn-BTC",      "n_clicks"),
    Input("btn-ETH",      "n_clicks"),
    Input("btn-LTC",      "n_clicks"),
    prevent_initial_call=True,
)
def select_asset(_btc, _eth, _ltc):
    triggered = callback_context.triggered[0]["prop_id"]
    sym = "ETH" if "ETH" in triggered else "LTC" if "LTC" in triggered else "BTC"
    return sym, sym != "BTC", sym != "ETH", sym != "LTC"


# ── Trading timeframe selector ────────────────────────────────────────────────

@app.callback(
    Output("store-tf-trade", "data"),
    [Input(f"btn-tftrade-{tf}", "n_clicks") for tf in _TRADE_TFS],
    prevent_initial_call=True,
)
def select_trade_tf(*_clicks):
    triggered = callback_context.triggered[0]["prop_id"] if callback_context.triggered else ""
    for tf in _TRADE_TFS:
        if f"btn-tftrade-{tf}" in triggered:
            return tf
    return no_update


@app.callback(
    [Output(f"btn-tftrade-{tf}", "outline") for tf in _TRADE_TFS],
    Input("store-tf-trade", "data"),
)
def sync_trade_tf_buttons(selected):
    s = selected or "3M"
    return [tf != s for tf in _TRADE_TFS]


# ── Per-asset OHLC chart store callbacks ─────────────────────────────────────

def _refresh_chart_for(symbol: str, timeframe: str = "3M"):
    try:
        df = fetch_ohlc_yf(symbol, timeframe)
        df = add_indicators(df)
        result = df.to_json(date_format="iso", orient="split")
        state._set_chart(symbol, result)
        return result
    except Exception as e:
        logging.warning("OHLC fetch failed for %s (%s): %s", symbol, timeframe, e)
        # Fall back to CoinGecko for crypto assets
        try:
            from tools import COINGECKO_IDS
            if symbol in COINGECKO_IDS:
                df = fetch_ohlc(symbol, config.CHART_DAYS)
                df = add_indicators(df)
                result = df.to_json(date_format="iso", orient="split")
                state._set_chart(symbol, result)
                return result
        except Exception:
            pass
        cached = state._get_chart(symbol)
        return cached if cached else no_update


@app.callback(Output("store-chart-BTC", "data"),
              Input("iv-chart", "n_intervals"),
              Input("store-tf-trade", "data"))
def refresh_chart_btc(_n, tf):
    return _refresh_chart_for("BTC", tf or "3M")


@app.callback(Output("store-chart-ETH", "data"),
              Input("iv-chart", "n_intervals"),
              Input("store-tf-trade", "data"))
def refresh_chart_eth(_n, tf):
    time.sleep(1)
    return _refresh_chart_for("ETH", tf or "3M")


@app.callback(Output("store-chart-LTC", "data"),
              Input("iv-chart", "n_intervals"),
              Input("store-tf-trade", "data"))
def refresh_chart_ltc(_n, tf):
    time.sleep(2)
    return _refresh_chart_for("LTC", tf or "3M")


# ── Macro store ───────────────────────────────────────────────────────────────

@app.callback(
    Output("store-macro", "data"),
    Input("iv-macro",    "n_intervals"),
    Input("chart-tabs",  "active_tab"),
)
def refresh_macro_store(_n, tab):
    if tab not in ("tab-macro", None) and _n > 0:
        return no_update
    cached = state._get("last_macro_json")
    if cached and _n > 0 and tab != "tab-macro":
        return cached
    try:
        mdf    = fetch_macro(config.CHART_DAYS)
        result = mdf.to_json(date_format="iso", orient="split")
        state._set(last_macro_json=result)
        return result
    except Exception as e:
        logging.warning("Macro fetch failed: %s", e)
        return cached if cached else no_update


# ── Chart renderer ────────────────────────────────────────────────────────────

@app.callback(
    Output("chart-content",   "children"),
    Input("chart-tabs",       "active_tab"),
    Input("store-chart-BTC",  "data"),
    Input("store-chart-ETH",  "data"),
    Input("store-chart-LTC",  "data"),
    Input("store-macro",      "data"),
    Input("store-asset",      "data"),
    Input("iv-fast",          "n_intervals"),
    Input("iv-risk",          "n_intervals"),
)
def render_chart(tab, chart_btc, chart_eth, chart_ltc, macro_json,
                 selected_asset, _n_fast, _n_risk):
    ctx       = callback_context
    triggered = ctx.triggered[0]["prop_id"] if ctx.triggered else ""
    sym       = selected_asset or "BTC"

    chart_map  = {"BTC": chart_btc, "ETH": chart_eth, "LTC": chart_ltc}
    chart_json = chart_map.get(sym)

    if tab not in ("tab-risk", "tab-macro") and (
        "iv-fast" in triggered or "iv-risk" in triggered
    ):
        return no_update

    if tab == "tab-risk" and "iv-risk" in triggered and chart_json:
        _trigger_risk_analysis(sym, chart_json, state._get("last_portfolio") or {})

    if tab == "tab-macro":
        if not macro_json:
            return _loading("⏳  Fetching macro data (BTC · Gold · Oil)…")
        try:
            return _graph(build_macro_chart(macro_json))
        except Exception as e:
            logging.exception("Macro chart error")
            return _error_div(f"Macro chart error: {e}")

    if not chart_json:
        return _loading(f"⏳  Fetching {sym} market data…")

    if tab == "tab-risk":
        return build_risk_display(sym, chart_json)

    try:
        df = pd.read_json(io.StringIO(chart_json), orient="split")
        df["time"] = pd.to_datetime(df["time"])
        trades = load_portfolio().get("trade_history", [])

        if tab == "tab-price":
            fig = build_price_chart(df, trades, sym)
        elif tab == "tab-rsi":
            fig = build_rsi_chart(df, sym)
        else:
            fig = build_macd_chart(df, sym)

        return _graph(fig)
    except Exception as e:
        logging.exception("Chart render error")
        return _error_div(f"Chart error: {e}")


def _graph(fig) -> dcc.Graph:
    return dcc.Graph(
        figure=fig,
        config={"displayModeBar": True, "scrollZoom": True,
                "modeBarButtonsToRemove": ["lasso2d", "select2d"],
                "plotGlPixelRatio": 2},
        style={"borderRadius": "8px", "overflow": "hidden"},
    )


def _loading(msg: str) -> html.Div:
    return html.Div(msg, style={
        "color": "#aaa", "fontFamily": "monospace",
        "padding": "40px 20px", "textAlign": "center",
        "background": theme.C_CHART, "borderRadius": "8px",
        "border": f"1px solid {theme.C_GRID}", "marginTop": "4px",
    })


def _error_div(msg: str) -> html.Div:
    return html.Div(f"⚠  {msg}", style={
        "color": theme.C_DOWN, "fontFamily": "monospace",
        "padding": "20px", "background": theme.C_CHART,
        "borderRadius": "8px", "border": f"1px solid {theme.C_DOWN}",
    })


# ── Live data store ───────────────────────────────────────────────────────────

@app.callback(Output("store-live", "data"), Input("iv-fast", "n_intervals"))
def update_live_store(_n):
    prices     = state._get("last_prices")      or {}
    directions = state._get("price_directions") or {}
    pf         = state._get("last_portfolio")   or {}
    data: dict = {
        "total":      pf.get("total_value_usd", 0),
        "price_ts":   state._get("last_price_ts"),
        "status":     state._get("bot_status") or "STARTING",
        "next_ts":    state._get("next_cycle_ts"),
        "last_trade": state._get("last_trade_msg") or "No trades yet",
        "holdings": {
            sym: {
                "held":  pf.get(f"{sym.lower()}_held", 0),
                "value": pf.get(f"{sym.lower()}_value_usd", 0),
            }
            for sym in ASSET_SYMBOLS
        },
    }
    for sym in ASSET_SYMBOLS:
        p         = prices.get(sym) or {}
        data[sym] = {
            "price":     p.get("price_usd", 0),
            "change":    p.get("change_24h_pct", 0),
            "direction": directions.get(sym, "="),
        }
    return data


# ── Clientside callbacks ──────────────────────────────────────────────────────

for _sym in ASSET_SYMBOLS:
    _s = _sym
    app.clientside_callback(
        f"""function(d) {{
            var a = d && d['{_s}'];
            if (!a || !a.price) return ['=', '$—', '0.00%', {{}}];
            var dc = a.direction === '▲' ? '#00c896' : a.direction === '▼' ? '#ff4a6e' : '#888';
            var cc = a.change >= 0 ? '#00c896' : '#ff4a6e';
            var cs = (a.change >= 0 ? '+' : '') + a.change.toFixed(2) + '%';
            return [a.direction,
                    '$' + a.price.toLocaleString('en-US', {{minimumFractionDigits:0, maximumFractionDigits:0}}),
                    cs,
                    {{color:cc, fontFamily:'monospace', fontSize:'0.78rem', marginRight:'8px'}}];
        }}""",
        [Output(f"live-{_s}-dir",   "children"),
         Output(f"live-{_s}-price", "children"),
         Output(f"live-{_s}-chg",   "children"),
         Output(f"live-{_s}-chg",   "style")],
        Input("store-live", "data"),
    )

app.clientside_callback(
    """function(d) {
        if (!d || !d.price_ts) return '—';
        return new Date(d.price_ts * 1000).toISOString().slice(11, 19) + ' UTC';
    }""",
    Output("live-ts", "children"),
    Input("store-live", "data"),
)

app.clientside_callback(
    """function(d) {
        if (!d || !d.total) return '—';
        return '$' + d.total.toLocaleString('en-US', {minimumFractionDigits:2, maximumFractionDigits:2});
    }""",
    Output("live-total", "children"),
    Input("store-live", "data"),
)

app.clientside_callback(
    """function(d) {
        if (!d) return ['STARTING', {fontFamily:'monospace',padding:'5px 14px',
            borderRadius:'12px',fontSize:'0.8rem',background:'#444',color:'#fff',
            fontWeight:'bold',display:'inline-block'}];
        var bg = {IDLE:'#6c757d', ANALYSING:'#e6a817',
                  'AWAITING CONFIRMATION':'#0dcaf0', ERROR:'#dc3545'}[d.status] || '#444';
        var fg = d.status === 'AWAITING CONFIRMATION' ? '#000' : '#fff';
        return [d.status, {fontFamily:'monospace',padding:'5px 14px',borderRadius:'12px',
            fontSize:'0.8rem',background:bg,color:fg,fontWeight:'bold',display:'inline-block'}];
    }""",
    [Output("live-status-badge", "children"), Output("live-status-badge", "style")],
    Input("store-live", "data"),
)

app.clientside_callback(
    """function(d) {
        if (!d) return ['STARTING', 'Next cycle: —', 'No trades yet'];
        var nextStr = 'Next cycle: —';
        if (d.next_ts) {
            var secs = Math.max(0, Math.floor(d.next_ts - Date.now() / 1000));
            var m = Math.floor(secs / 60), s = secs % 60;
            nextStr = 'Next cycle: ' + m + 'm ' + String(s).padStart(2, '0') + 's';
        }
        return [d.status, nextStr, d.last_trade || 'No trades yet'];
    }""",
    [Output("panel-bot-status", "children"),
     Output("panel-next-cycle", "children"),
     Output("panel-last-trade", "children")],
    Input("store-live", "data"),
)

app.clientside_callback(
    """function(d) {
        if (!d || !d.holdings) return '—';
        var h = d.holdings;
        var lines = [];
        var syms = ['BTC', 'ETH', 'LTC'];
        var cols = {BTC:'#f0a500', ETH:'#627eea', LTC:'#b0b0c0'};
        syms.forEach(function(s) {
            var a = h[s] || {};
            var held = (a.held || 0).toFixed(4);
            var val  = (a.value || 0).toLocaleString('en-US', {minimumFractionDigits:2, maximumFractionDigits:2});
            lines.push('<span style="color:' + cols[s] + ';font-weight:bold">' + s + '</span> '
                       + held + ' ($' + val + ')');
        });
        return {__html: lines.join('<br>')};
    }""",
    Output("panel-holdings", "dangerouslySetInnerHTML"),
    Input("store-live", "data"),
)


# ── Decision panel ────────────────────────────────────────────────────────────

@app.callback(
    Output("decision-wrap",      "style"),
    Output("decision-card",      "style"),
    Output("decision-header",    "children"),
    Output("decision-reasoning", "children"),
    Output("decision-countdown", "children"),
    Input("iv-fast",     "n_intervals"),
    Input("btn-confirm", "n_clicks"),
    Input("btn-reject",  "n_clicks"),
)
def update_decision_panel(_n, n_confirm, n_reject):
    ctx       = callback_context
    triggered = ctx.triggered[0]["prop_id"] if ctx.triggered else ""

    if "btn-confirm" in triggered and n_confirm:
        state._set(decision_result="CONFIRMED")
        state._decision_response.set()
    elif "btn-reject" in triggered and n_reject:
        state._set(decision_result="REJECTED")
        state._decision_response.set()

    pending = state._get("pending")
    if not pending:
        return {"display": "none"}, theme.CARD, html.Div(), "", ""

    elapsed   = time.time() - pending["ts"]
    secs_left = max(0, int(config.CONFIRM_TIMEOUT - elapsed))
    m, s      = divmod(secs_left, 60)
    action    = pending["action"]
    symbol    = pending.get("symbol", "BTC")
    is_buy    = action == "BUY"
    border_c  = "#00c896" if is_buy else "#ff4a6e"
    glow      = ("0 0 20px rgba(0,200,150,0.2)" if is_buy
                 else "0 0 20px rgba(255,74,110,0.2)")

    sym_color = _ASSET_META.get(symbol, {}).get("hex", "#fff")
    header_el = dbc.Row([
        dbc.Col(dbc.Badge(symbol, color="dark",
                          style={"fontSize": "0.9rem", "padding": "6px 14px",
                                 "fontFamily": "monospace", "color": sym_color,
                                 "border": f"1px solid {sym_color}"}),
                width="auto"),
        dbc.Col(dbc.Badge(action, color="success" if is_buy else "danger",
                          style={"fontSize": "1rem", "padding": "6px 14px",
                                 "fontFamily": "monospace", "fontWeight": "bold"}),
                width="auto"),
        dbc.Col(html.Span(f"${pending['amount_usd']:,.2f}",
                          style={"fontFamily": "monospace", "fontWeight": "bold",
                                 "fontSize": "1.1rem", "color": "#eee"}),
                width="auto"),
    ], align="center", className="g-1")

    return (
        {"display": "block"},
        {**theme.CARD, "border": f"2px solid {border_c}",
         "boxShadow": glow, "marginBottom": "12px"},
        header_el,
        pending["reasoning"],
        f"⏱  Auto-rejects in {m}m {s:02d}s",
    )


# ── AI chat ───────────────────────────────────────────────────────────────────

@app.callback(
    Output("chat-messages",       "children"),
    Output("store-chat",          "data"),
    Output("chat-input",          "value"),
    Output("chat-spinner-target", "children"),
    Input("chat-send",  "n_clicks"),
    Input("chat-input", "n_submit"),
    State("chat-input", "value"),
    State("store-chat", "data"),
    prevent_initial_call=True,
)
def handle_chat(_nc, _ns, message, history):
    if not message or not message.strip():
        return no_update, no_update, no_update, no_update

    history = history or []
    history.append({"role": "user", "content": message.strip()})
    reply = llm_chat(message.strip())
    history.append({"role": "ai", "content": reply})

    bubbles = [
        html.Div(
            msg["content"],
            style={
                "alignSelf":    "flex-end"  if msg["role"] == "user" else "flex-start",
                "background":   "#2a2a4a"   if msg["role"] == "user" else "#1a2a3e",
                "color":        "#dde",
                "padding":      "8px 12px",
                "borderRadius": ("12px 12px 2px 12px" if msg["role"] == "user"
                                 else "12px 12px 12px 2px"),
                "maxWidth":     "92%",
                "fontSize":     "0.83rem",
                "lineHeight":   "1.45",
                "fontFamily":   "system-ui, sans-serif",
                "border":       "1px solid #2e2e50",
            },
        )
        for msg in history
    ]
    return bubbles, history, "", html.Div()


# ── Entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse
    import socket

    parser = argparse.ArgumentParser(description="TRadagast Dashboard")
    parser.add_argument("--interval", type=int, default=config.DEFAULT_INTERVAL,
                        help=f"Bot cycle seconds (default {config.DEFAULT_INTERVAL})")
    parser.add_argument("--port", type=int, default=config.PORT)
    args = parser.parse_args()

    config.setup_logging()

    threading.Thread(target=agent_orchestrator, args=(args.interval,),
                     daemon=True, name="agent-orchestrator").start()
    threading.Thread(target=price_poller, daemon=True, name="price-poller").start()

    host_ip = socket.gethostbyname(socket.gethostname())
    logging.info("Dashboard -> http://%s:%d  (also http://localhost:%d)",
                 host_ip, args.port, args.port)
    app.run(debug=False, host=config.HOST, port=args.port, use_reloader=False)
