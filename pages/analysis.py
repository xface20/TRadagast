"""Analysis landing page — 5-asset overlay chart with drawing tools and trend analysis."""

import io
import json
import logging
import os
from datetime import datetime

import pandas as pd
import plotly.graph_objects as go
from dash import Input, Output, State, callback_context, dcc, html, no_update
import dash_bootstrap_components as dbc

import config
import theme
from data import fetch_overlay_data
from charts import build_overlay_chart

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
