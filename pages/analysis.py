"""Analysis landing page — 5-asset overlay chart with drawing tools and trend analysis."""

import io
import json
import logging
import os
from datetime import datetime

import pandas as pd
import plotly.graph_objects as go
from dash import Input, Output, State, callback_context, dcc, html, no_update, MATCH, ALL
import dash_bootstrap_components as dbc

import config
import state
import theme
from data import fetch_overlay_data
from charts import build_overlay_chart
from intelligence import run_intelligence, ALL_ASSETS as _INTEL_ASSETS, TRADEABLE as _TRADEABLE
from tools import get_all_prices, execute_trade

_ALL_ASSETS = ["BTC", "ETH", "LTC", "Gold", "Oil"]
_TIMEFRAMES = list(config.TIMEFRAMES.keys())

_ASSET_COLORS = {
    "BTC":  "#f7931a",   # Bitcoin orange
    "ETH":  "#627eea",   # Ethereum blue
    "LTC":  "#a78bfa",   # violet/purple
    "Gold": "#ffd700",   # bright yellow
    "Oil":  "#2dd4bf",   # teal/cyan
}

_BTN_BASE = {"fontFamily": "monospace", "fontSize": "0.75rem", "minWidth": "44px"}
_BTN_ASSET = {"fontFamily": "monospace", "fontSize": "0.75rem", "minWidth": "52px"}


def analysis_layout() -> html.Div:
    """Return the full analysis page layout."""
    return html.Div([

        # ── Toolbar ───────────────────────────────────────────────────────────
        dbc.Row(dbc.Col(
            html.Div([
                html.Span("TIMEFRAME", style={"color": "#888", "fontSize": "0.72rem",
                                              "fontFamily": "monospace",
                                              "letterSpacing": "0.05em"}),
                dbc.ButtonGroup([
                    dbc.Button(tf, id=f"btn-tf-{tf}", n_clicks=0, size="sm",
                               color="primary", outline=(tf != "3M"),
                               style=_BTN_BASE)
                    for tf in _TIMEFRAMES
                ], style={"marginLeft": "6px"}),
                html.Span("·", style={"color": "#333", "margin": "0 10px", "fontSize": "1.2rem"}),
                html.Span("ASSETS", style={"color": "#888", "fontSize": "0.72rem",
                                           "fontFamily": "monospace",
                                           "letterSpacing": "0.05em"}),
                dbc.ButtonGroup([
                    dbc.Button(a, id=f"btn-asset-{a}", n_clicks=0, size="sm",
                               color="secondary", outline=False,
                               style={**_BTN_ASSET, "color": _ASSET_COLORS[a]})
                    for a in _ALL_ASSETS
                ], style={"marginLeft": "6px"}),
                dbc.Button("⟳ Refresh", id="btn-refresh-overlay", n_clicks=0, size="sm",
                           color="secondary", outline=True,
                           style={"marginLeft": "12px", "fontFamily": "monospace",
                                  "fontSize": "0.75rem"}),
            ], style={"display": "flex", "alignItems": "center",
                      "flexWrap": "wrap", "gap": "4px",
                      "marginBottom": "12px", "padding": "8px 0"}),
        )),

        # ── Main row ──────────────────────────────────────────────────────────
        dbc.Row([

            # Overlay chart
            dbc.Col([
                dbc.Spinner(
                    dcc.Graph(
                        id="overlay-chart",
                        config={
                            "modeBarButtonsToAdd": [
                                "drawline", "drawrect", "drawopenpath",
                                "drawclosedpath", "drawcircle", "eraseshape",
                            ],
                            "editable": True,
                            "scrollZoom": True,
                            "displayModeBar": True,
                            "modeBarButtonsToRemove": ["lasso2d", "select2d"],
                            "plotGlPixelRatio": 2,
                            "toImageButtonOptions": {"format": "png", "scale": 2},
                        },
                        style={"borderRadius": "8px", "overflow": "hidden"},
                    ),
                    color="primary", size="lg",
                ),
            ], width=8),

            # Right panel
            dbc.Col([

                # Trend analysis
                dbc.Card(dbc.CardBody([
                    html.P("TREND ANALYSIS",
                           className="text-uppercase text-muted mb-2",
                           style={"fontSize": "0.7rem", "letterSpacing": "0.1em"}),
                    html.Div(id="trend-analysis-content",
                             children=html.P("Loading…", className="text-muted small")),
                ]), style={**theme.CARD, "marginBottom": "10px"}),

                # Save analysis
                dbc.Card(dbc.CardBody([
                    html.P("SAVE ANALYSIS",
                           className="text-uppercase text-muted mb-2",
                           style={"fontSize": "0.7rem", "letterSpacing": "0.1em"}),
                    dbc.Input(
                        id="analysis-name-input",
                        placeholder="Analysis name…",
                        type="text", size="sm",
                        style={**theme.INPUT, "borderRadius": "6px",
                               "marginBottom": "6px", "fontSize": "0.82rem"},
                    ),
                    dbc.Textarea(
                        id="analysis-notes-input",
                        placeholder="Notes (optional)…",
                        rows=2,
                        style={**theme.INPUT, "borderRadius": "6px",
                               "marginBottom": "6px", "fontSize": "0.82rem",
                               "resize": "none"},
                    ),
                    dbc.Button("💾 Save Analysis", id="btn-save-analysis",
                               n_clicks=0, color="primary", size="sm",
                               className="w-100 mb-2",
                               style={"fontFamily": "monospace"}),
                    html.Div(id="analysis-save-status", className="text-muted",
                             style={"fontSize": "0.78rem", "fontFamily": "monospace",
                                    "minHeight": "18px"}),

                    html.Hr(style={"borderColor": "#2e2e50", "margin": "8px 0"}),

                    html.P("LOAD ANALYSIS",
                           className="text-uppercase text-muted mb-2",
                           style={"fontSize": "0.7rem", "letterSpacing": "0.1em"}),
                    dcc.Dropdown(
                        id="analysis-load-dropdown",
                        placeholder="Select saved analysis…",
                        style={"backgroundColor": "#13131f", "color": "#ddd",
                               "fontSize": "0.82rem"},
                    ),
                    dbc.Button("📂 Load", id="btn-load-analysis",
                               n_clicks=0, color="secondary", size="sm",
                               className="w-100 mt-2",
                               style={"fontFamily": "monospace"}),
                    html.Div(id="analysis-load-status", className="text-muted mt-1",
                             style={"fontSize": "0.78rem", "fontFamily": "monospace",
                                    "minHeight": "18px"}),
                ]), style=theme.CARD),

            ], width=4),
        ]),

        # ── Intelligence section ──────────────────────────────────────────────
        html.Hr(style={"borderColor": "#1e1e3a", "margin": "18px 0 12px 0"}),

        dbc.Row([
            dbc.Col([
                html.Span("AI INTELLIGENCE", style={
                    "fontFamily": "monospace", "fontWeight": "bold",
                    "fontSize": "0.85rem", "color": "#f0a500",
                    "letterSpacing": "0.1em",
                }),
                html.Span(" — sentiment · quantitative · qualitative · recommendation",
                          style={"color": "#666", "fontSize": "0.72rem",
                                 "fontFamily": "monospace"}),
            ], width="auto"),
            dbc.Col([
                dbc.Button("⚡ Run Analysis", id="btn-run-intelligence",
                           n_clicks=0, color="warning", size="sm", outline=True,
                           style={"fontFamily": "monospace", "fontSize": "0.75rem"}),
                html.Span(id="intelligence-status",
                          style={"marginLeft": "10px", "fontFamily": "monospace",
                                 "fontSize": "0.72rem", "color": "#888"}),
            ], width="auto", style={"marginLeft": "auto", "display": "flex",
                                     "alignItems": "center"}),
        ], className="mb-3", align="center"),

        # Per-asset intelligence cards
        dbc.Row(id="intelligence-cards", className="g-2 mb-3"),

        # Recommendation panel
        html.Div(id="recommendation-panel"),

        # Execute recommendation feedback
        html.Div(id="intelligence-execute-status",
                 style={"fontFamily": "monospace", "fontSize": "0.8rem",
                        "color": "#f0a500", "marginTop": "6px", "minHeight": "20px"}),

        # Auto-refresh interval (every 15 min)
        dcc.Interval(id="intelligence-interval", interval=15 * 60 * 1000, n_intervals=0),

        # ── Page-local stores ─────────────────────────────────────────────────
        dcc.Store(id="store-tf-analysis",    storage_type="memory", data="3M"),
        dcc.Store(id="store-overlay",        storage_type="memory"),
        dcc.Store(id="store-visible-assets", storage_type="memory", data=_ALL_ASSETS),
        dcc.Store(id="store-loaded-shapes",  storage_type="memory", data=[]),

    ], style={"paddingTop": "4px"})


def register_callbacks(app) -> None:
    """Register all analysis-page callbacks with the given Dash app instance."""

    # ── Timeframe button → store ───────────────────────────────────────────────

    @app.callback(
        Output("store-tf-analysis", "data"),
        [Input(f"btn-tf-{tf}", "n_clicks") for tf in _TIMEFRAMES],
        prevent_initial_call=True,
    )
    def select_tf(*_clicks):
        ctx = callback_context
        triggered = ctx.triggered[0]["prop_id"] if ctx.triggered else ""
        for tf in _TIMEFRAMES:
            if f"btn-tf-{tf}" in triggered:
                return tf
        return no_update

    # ── Store → button outlines ────────────────────────────────────────────────

    @app.callback(
        [Output(f"btn-tf-{tf}", "outline") for tf in _TIMEFRAMES],
        Input("store-tf-analysis", "data"),
    )
    def sync_tf_buttons(selected):
        s = selected or "3M"
        return [tf != s for tf in _TIMEFRAMES]

    # ── Asset toggle button → store ────────────────────────────────────────────

    @app.callback(
        Output("store-visible-assets", "data"),
        [Input(f"btn-asset-{a}", "n_clicks") for a in _ALL_ASSETS],
        State("store-visible-assets", "data"),
        prevent_initial_call=True,
    )
    def toggle_asset(*args):
        visible  = list(args[len(_ALL_ASSETS)] or _ALL_ASSETS)
        ctx      = callback_context
        triggered = ctx.triggered[0]["prop_id"] if ctx.triggered else ""
        for asset in _ALL_ASSETS:
            if f"btn-asset-{asset}" in triggered:
                if asset in visible:
                    if len(visible) > 1:
                        visible.remove(asset)
                else:
                    visible.append(asset)
                break
        return visible

    # ── Store → asset button outlines ─────────────────────────────────────────

    @app.callback(
        [Output(f"btn-asset-{a}", "outline") for a in _ALL_ASSETS],
        Input("store-visible-assets", "data"),
    )
    def sync_asset_buttons(visible):
        vis = visible or _ALL_ASSETS
        return [a not in vis for a in _ALL_ASSETS]

    # ── Fetch overlay data ─────────────────────────────────────────────────────

    @app.callback(
        Output("store-overlay", "data"),
        Input("store-tf-analysis", "data"),
        Input("btn-refresh-overlay", "n_clicks"),
    )
    def fetch_overlay(timeframe, _refresh):
        tf = timeframe or "3M"
        try:
            df = fetch_overlay_data(tf)
            return df.to_json(date_format="iso", orient="split")
        except Exception as e:
            logging.warning("Overlay fetch failed (%s): %s", tf, e)
            return no_update

    # ── Render overlay chart ───────────────────────────────────────────────────

    @app.callback(
        Output("overlay-chart", "figure"),
        Input("store-overlay", "data"),
        Input("store-visible-assets", "data"),
        State("store-loaded-shapes", "data"),
    )
    def render_overlay(overlay_json, visible, shapes):
        if not overlay_json:
            fig = go.Figure()
            fig.update_layout(
                **theme.BASE_LAYOUT, height=560,
                annotations=[dict(
                    text="Fetching market data…", showarrow=False,
                    font=dict(color=theme.C_TEXT, size=16),
                    xref="paper", yref="paper", x=0.5, y=0.5,
                )],
            )
            return fig
        try:
            return build_overlay_chart(overlay_json, visible or _ALL_ASSETS, shapes or [])
        except Exception as e:
            logging.exception("Overlay chart render error")
            fig = go.Figure()
            fig.update_layout(
                **theme.BASE_LAYOUT, height=560,
                annotations=[dict(
                    text=f"Chart error: {e}", showarrow=False,
                    font=dict(color=theme.C_DOWN, size=13),
                    xref="paper", yref="paper", x=0.5, y=0.5,
                )],
            )
            return fig

    # ── Trend analysis panel ───────────────────────────────────────────────────

    @app.callback(
        Output("trend-analysis-content", "children"),
        Input("store-overlay", "data"),
        Input("store-visible-assets", "data"),
    )
    def update_trend(overlay_json, visible):
        if not overlay_json:
            return html.P("Waiting for data…", className="text-muted small")
        try:
            df  = pd.read_json(io.StringIO(overlay_json), orient="split")
            df["time"] = pd.to_datetime(df["time"])
            vis = set(visible or _ALL_ASSETS)
            rows = []
            for col in _ALL_ASSETS:
                if col not in vis or col not in df.columns:
                    continue
                series = df[col].dropna()
                if len(series) < 2:
                    continue
                first, last = series.iloc[0], series.iloc[-1]
                chg = (last - first) / first * 100 if first != 0 else 0.0

                # 14-period RSI from close prices
                delta = series.diff().dropna()
                gain  = delta.clip(lower=0).rolling(14).mean()
                loss  = (-delta.clip(upper=0)).rolling(14).mean()
                rs    = gain / loss
                rsi   = float((100 - 100 / (1 + rs)).iloc[-1])
                if pd.isna(rsi):
                    rsi = 50.0

                c = _ASSET_COLORS.get(col, theme.C_TEXT)
                rows.append(dbc.Row([
                    dbc.Col(html.Span(col, style={
                        "color": c, "fontWeight": "bold",
                        "fontFamily": "monospace", "fontSize": "0.83rem",
                    }), width=3),
                    dbc.Col(html.Span(f"{chg:+.1f}%", style={
                        "color": theme.C_UP if chg >= 0 else theme.C_DOWN,
                        "fontFamily": "monospace", "fontSize": "0.83rem",
                    }), width=4),
                    dbc.Col(html.Span(f"RSI {rsi:.0f}", style={
                        "color": (theme.C_DOWN if rsi > 70
                                  else theme.C_UP if rsi < 30 else theme.C_TEXT),
                        "fontFamily": "monospace", "fontSize": "0.78rem",
                    }), width=5),
                ], className="mb-1 g-0"))
            return html.Div(rows) if rows else html.P("No visible assets.", className="text-muted small")
        except Exception as e:
            logging.warning("Trend analysis error: %s", e)
            return html.P(f"Error: {e}", className="text-muted small")

    # ── Refresh saved-analyses dropdown ───────────────────────────────────────

    @app.callback(
        Output("analysis-load-dropdown", "options"),
        Input("analysis-save-status", "children"),
        Input("page-analysis", "style"),
    )
    def refresh_dropdown(*_):
        os.makedirs(config.ANALYSES_DIR, exist_ok=True)
        files = sorted(
            [f for f in os.listdir(config.ANALYSES_DIR) if f.endswith(".json")],
            reverse=True,
        )
        return [{"label": f[:-5], "value": f} for f in files]

    # ── Save analysis ──────────────────────────────────────────────────────────

    @app.callback(
        Output("analysis-save-status", "children"),
        Input("btn-save-analysis", "n_clicks"),
        State("overlay-chart",        "figure"),
        State("analysis-name-input",  "value"),
        State("analysis-notes-input", "value"),
        State("store-tf-analysis",    "data"),
        State("store-visible-assets", "data"),
        prevent_initial_call=True,
    )
    def save_analysis(_n, figure, name, notes, timeframe, visible):
        if not name or not name.strip():
            return "⚠ Enter a name first."
        safe    = "".join(c if c.isalnum() or c in " _-" else "_"
                          for c in name.strip())
        shapes  = (figure or {}).get("layout", {}).get("shapes", [])
        payload = {
            "name":      safe,
            "notes":     notes or "",
            "timeframe": timeframe or "3M",
            "visible":   visible or _ALL_ASSETS,
            "shapes":    shapes,
            "saved_at":  datetime.utcnow().isoformat(),
        }
        os.makedirs(config.ANALYSES_DIR, exist_ok=True)
        ts   = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
        path = os.path.join(config.ANALYSES_DIR, f"{safe}_{ts}.json")
        with open(path, "w") as fh:
            json.dump(payload, fh, indent=2)
        logging.info("Analysis saved: %s", path)
        return f"✓ Saved: {safe}"

    # ── Load analysis ──────────────────────────────────────────────────────────

    @app.callback(
        Output("store-tf-analysis",    "data",  allow_duplicate=True),
        Output("store-visible-assets", "data",  allow_duplicate=True),
        Output("store-loaded-shapes",  "data"),
        Output("analysis-load-status", "children"),
        Input("btn-load-analysis", "n_clicks"),
        State("analysis-load-dropdown", "value"),
        prevent_initial_call=True,
    )
    def load_analysis(_n, filename):
        if not filename:
            return no_update, no_update, no_update, "⚠ Select an analysis first."
        path = os.path.join(config.ANALYSES_DIR, filename)
        try:
            with open(path) as fh:
                data = json.load(fh)
        except Exception as e:
            return no_update, no_update, no_update, f"⚠ Load error: {e}"

        tf      = data.get("timeframe", "3M")
        visible = data.get("visible",   _ALL_ASSETS)
        shapes  = data.get("shapes",    [])
        return tf, visible, shapes, f"✓ Loaded: {data.get('name', filename[:-5])}"

    # ── Intelligence: trigger on button or interval ────────────────────────────

    @app.callback(
        Output("intelligence-status", "children"),
        Input("btn-run-intelligence",  "n_clicks"),
        Input("intelligence-interval", "n_intervals"),
        prevent_initial_call=True,
    )
    def trigger_intelligence(_btn, _interval):
        portfolio = state._get("last_portfolio") or {}
        run_intelligence(portfolio)
        return "Analysing all 5 assets…"

    # ── Intelligence: render per-asset cards ──────────────────────────────────

    @app.callback(
        Output("intelligence-cards",   "children"),
        Output("intelligence-status",  "children", allow_duplicate=True),
        Input("store-overlay", "data"),   # re-render whenever overlay refreshes
        Input("btn-run-intelligence", "n_clicks"),
        prevent_initial_call=True,
    )
    def render_intelligence_cards(_overlay, _btn):
        all_data = state._get_all_intelligence()
        if not all_data:
            return [], "No analysis yet — click Run Analysis"

        _SENT_COLOR = {
            "BULLISH": theme.C_UP,
            "NEUTRAL": theme.C_TEXT,
            "BEARISH": theme.C_DOWN,
        }

        cards = []
        for sym in _INTEL_ASSETS:
            data = all_data.get(sym)
            if not data:
                cards.append(dbc.Col(
                    dbc.Card(dbc.CardBody([
                        html.P(sym, style={"fontFamily": "monospace", "fontWeight": "bold",
                                           "color": _ASSET_COLORS.get(sym, theme.C_TEXT),
                                           "fontSize": "0.85rem", "marginBottom": "4px"}),
                        html.P("Pending…", className="text-muted small mb-0"),
                    ]), style=theme.CARD),
                    width=12, md=6, lg=4, xl=True,
                ))
                continue

            m  = data.get("metrics", {})
            s  = data.get("sentiment", {})
            q  = data.get("qualitative", {})
            sent      = s.get("sentiment", "NEUTRAL")
            sent_col  = _SENT_COLOR.get(sent, theme.C_TEXT)
            rsi_c     = (theme.C_DOWN if m.get("rsi", 50) > 70
                         else theme.C_UP if m.get("rsi", 50) < 30 else theme.C_TEXT)

            cards.append(dbc.Col(
                dbc.Card(dbc.CardBody([
                    dbc.Row([
                        dbc.Col(html.Span(sym, style={
                            "fontFamily": "monospace", "fontWeight": "bold",
                            "color": _ASSET_COLORS.get(sym, theme.C_TEXT),
                            "fontSize": "0.85rem",
                        }), width="auto"),
                        dbc.Col(dbc.Badge(
                            sent, color="success" if sent == "BULLISH" else
                                        "danger" if sent == "BEARISH" else "secondary",
                            style={"fontFamily": "monospace", "fontSize": "0.65rem"},
                        ), width="auto", style={"marginLeft": "auto"}),
                    ], className="mb-2 g-0", align="center"),

                    html.P(f"${data.get('price', 0):,.2f}",
                           style={"fontFamily": "monospace", "fontSize": "1.0rem",
                                  "fontWeight": "bold", "color": theme.C_TEXT,
                                  "marginBottom": "4px"}),

                    html.Div([
                        html.Span(f"RSI {m.get('rsi', 0):.0f}",
                                  style={"fontFamily": "monospace", "fontSize": "0.72rem",
                                         "color": rsi_c, "marginRight": "8px"}),
                        html.Span(f"Vol {m.get('vol_ann_pct', 0):.0f}%",
                                  style={"fontFamily": "monospace", "fontSize": "0.72rem",
                                         "color": theme.C_TEXT, "marginRight": "8px"}),
                        html.Span(f"Risk {m.get('score', 0):.0f}",
                                  style={"fontFamily": "monospace", "fontSize": "0.72rem",
                                         "color": theme.C_DOWN if m.get("score", 0) > 65
                                                  else theme.C_SMA20 if m.get("score", 0) > 35
                                                  else theme.C_UP}),
                    ], style={"marginBottom": "6px"}),

                    html.P(s.get("signal", ""),
                           style={"fontFamily": "monospace", "fontSize": "0.72rem",
                                  "color": sent_col, "fontStyle": "italic",
                                  "marginBottom": "4px"}),

                    html.P(q.get("outlook", ""),
                           className="text-muted mb-1",
                           style={"fontSize": "0.73rem"}),

                    html.Div([
                        html.Span("Catalyst: ", style={"fontSize": "0.68rem", "color": "#777"}),
                        html.Span(q.get("key_catalyst", ""),
                                  style={"fontSize": "0.68rem", "color": theme.C_UP}),
                    ], style={"marginBottom": "2px"}) if q.get("key_catalyst") else html.Div(),

                    html.Div([
                        html.Span("Risk: ", style={"fontSize": "0.68rem", "color": "#777"}),
                        html.Span(q.get("primary_risk", ""),
                                  style={"fontSize": "0.68rem", "color": theme.C_DOWN}),
                    ]) if q.get("primary_risk") else html.Div(),

                ]), style=theme.CARD),
                width=12, md=6, lg=4, xl=True,
            ))

        running = state._get("intelligence_running")
        status  = "Analysing…" if running else f"Last run: {len(all_data)}/5 assets"
        return cards, status

    # ── Intelligence: recommendation panel ────────────────────────────────────

    @app.callback(
        Output("recommendation-panel", "children"),
        Input("btn-run-intelligence", "n_clicks"),
        Input("store-overlay", "data"),
        prevent_initial_call=True,
    )
    def render_recommendation(_btn, _overlay):
        rec = state._get("recommendation")
        if not rec:
            return html.Div()

        asset      = rec.get("asset", "?")
        action     = rec.get("action", "HOLD")
        amount_pct = rec.get("amount_pct", 0)
        reasoning  = rec.get("reasoning", "")
        yield_rank = rec.get("yield_rank", [])
        tradeable  = asset in _TRADEABLE

        action_color = ("success" if action == "BUY"
                        else "danger" if action == "SELL" else "secondary")

        rank_rows = []
        for i, item in enumerate(yield_rank[:5], 1):
            rank_rows.append(dbc.Row([
                dbc.Col(html.Span(f"#{i}", style={"color": "#888", "fontFamily": "monospace",
                                                   "fontSize": "0.72rem"}), width=1),
                dbc.Col(html.Span(item.get("asset", "?"),
                                  style={"fontFamily": "monospace", "fontWeight": "bold",
                                         "fontSize": "0.78rem",
                                         "color": _ASSET_COLORS.get(item.get("asset"), theme.C_TEXT)}),
                        width=2),
                dbc.Col(dbc.Progress(
                    value=item.get("score", 0), max=100,
                    style={"height": "8px", "backgroundColor": "#1a1a2e"},
                    color="success" if item.get("score", 0) > 65
                          else "warning" if item.get("score", 0) > 40 else "danger",
                ), width=3),
                dbc.Col(html.Span(f"{item.get('score', 0)}/100",
                                  style={"fontFamily": "monospace", "fontSize": "0.72rem",
                                         "color": "#aaa"}), width=2),
                dbc.Col(html.Span(item.get("note", ""),
                                  style={"fontSize": "0.7rem", "color": "#888"}), width=4),
            ], className="mb-1 g-1", align="center"))

        execute_btn = html.Div()
        if tradeable and action in ("BUY", "SELL"):
            portfolio  = state._get("last_portfolio") or {}
            total      = portfolio.get("total_value_usd", 10000)
            amount_usd = round(total * amount_pct / 100, 2)
            execute_btn = dbc.Button(
                f"⚡ Propose {action} {asset} ${amount_usd:,.2f}",
                id={"type": "btn-execute-rec", "asset": asset,
                    "action": action, "amount": amount_usd},
                color=action_color, size="sm", outline=True,
                style={"fontFamily": "monospace", "fontSize": "0.78rem", "marginTop": "8px"},
            )

        return dbc.Card(dbc.CardBody([
            dbc.Row([
                dbc.Col([
                    html.P("AI RECOMMENDATION", className="text-uppercase text-muted mb-1",
                           style={"fontSize": "0.7rem", "letterSpacing": "0.1em"}),
                    dbc.Row([
                        dbc.Col(html.Span(asset, style={
                            "fontFamily": "monospace", "fontWeight": "bold",
                            "fontSize": "1.2rem",
                            "color": _ASSET_COLORS.get(asset, theme.C_TEXT),
                        }), width="auto"),
                        dbc.Col(dbc.Badge(action, color=action_color,
                                          style={"fontFamily": "monospace",
                                                 "fontSize": "0.8rem", "padding": "4px 8px"}),
                                width="auto"),
                        dbc.Col(html.Span(f"{amount_pct}% of portfolio",
                                          style={"fontFamily": "monospace", "fontSize": "0.75rem",
                                                 "color": "#aaa"}), width="auto"),
                    ], className="g-2 mb-2", align="center"),
                    html.P(reasoning, style={"fontSize": "0.8rem", "color": "#ccc",
                                            "fontStyle": "italic", "marginBottom": "0"}),
                    execute_btn,
                ], width=5),

                dbc.Col([
                    html.P("YIELD RANK", className="text-uppercase text-muted mb-2",
                           style={"fontSize": "0.7rem", "letterSpacing": "0.1em"}),
                    html.Div(rank_rows),
                ], width=7),
            ]),
        ]), style={**theme.CARD, "borderLeft": f"3px solid {'#00c896' if action == 'BUY' else '#ff4a6e' if action == 'SELL' else '#888'}",
                   "marginBottom": "12px"})

    # ── Intelligence: execute recommendation ──────────────────────────────────

    @app.callback(
        Output("intelligence-execute-status", "children"),
        Input({"type": "btn-execute-rec", "asset": ALL,
               "action": ALL, "amount": ALL}, "n_clicks"),
        prevent_initial_call=True,
    )
    def execute_recommendation(n_clicks_list):
        if not any(n for n in (n_clicks_list or []) if n):
            return no_update
        ctx    = callback_context
        if not ctx.triggered:
            return no_update
        import json as _json
        prop_id = ctx.triggered[0]["prop_id"]
        try:
            id_part = prop_id.split(".")[0]
            btn_id  = _json.loads(id_part)
        except Exception:
            return no_update

        asset      = btn_id.get("asset")
        action     = btn_id.get("action")
        amount_usd = float(btn_id.get("amount", 0))

        if not asset or action not in ("BUY", "SELL") or amount_usd <= 0:
            return "Invalid trade parameters."

        prices = state._get("last_prices") or {}
        price  = (prices.get(asset) or {}).get("price_usd")
        if not price:
            return f"No live price for {asset} — cannot execute."

        import time as _time
        state._set(
            bot_status="AWAITING CONFIRMATION",
            pending={
                "action":     action,
                "symbol":     asset,
                "amount_usd": amount_usd,
                "reasoning":  "AI intelligence recommendation",
                "ts":         _time.time(),
            },
            decision_result=None,
        )
        state._decision_response.clear()
        return f"⏳ {action} {asset} ${amount_usd:,.2f} proposed — confirm in the Trading tab."
