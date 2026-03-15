"""Visual constants: colour palette, CSS helpers, and base Plotly layout templates."""

# ── Colour palette ─────────────────────────────────────────────────────────────
C_BG      = "#13131f"
C_CHART   = "#1a1a2e"
C_PAPER   = "#1a1a2e"
C_GRID    = "#2a2a42"
C_UP      = "#00c896"
C_DOWN    = "#ff4a6e"
C_BB      = "rgba(82,130,255,0.12)"
C_BB_LINE = "rgba(82,130,255,0.5)"
C_SMA20   = "#f0a500"
C_SMA50   = "#a855f7"
C_RSI     = "#5282ff"
C_MACD    = "#00c896"
C_SIG     = "#ff4a6e"
C_TEXT    = "#c8c8d8"
C_GOLD    = "#ffd700"
C_OIL     = "#ff8c42"   # brighter orange — readable on dark bg

# ── Component CSS helpers ──────────────────────────────────────────────────────
CARD  = {
    "background": "#1e1e32",
    "border": "1px solid #2e2e50",
    "borderRadius": "10px",
    "marginBottom": "12px",
}
INPUT = {
    "backgroundColor": "#13131f",
    "color": "#ddd",
    "border": "1px solid #3a3a5c",
    "borderRadius": "6px 0 0 6px",
}

# ── Plotly defaults ────────────────────────────────────────────────────────────
BASE_LAYOUT = dict(
    paper_bgcolor=C_PAPER,
    plot_bgcolor=C_CHART,
    font=dict(color=C_TEXT, size=11, family="monospace"),
    margin=dict(l=60, r=20, t=42, b=36),
    legend=dict(
        bgcolor="rgba(14,14,28,0.82)",
        bordercolor="#2e2e50",
        borderwidth=1,
        x=0.01, xanchor="left",
        y=0.99, yanchor="top",
        font=dict(size=10),
    ),
    hovermode="x unified",
    hoverlabel=dict(bgcolor="#1e1e3a", font=dict(color="#eee")),
)

AXIS_BASE = dict(
    gridcolor=C_GRID, gridwidth=1, showgrid=True,
    zeroline=False, tickfont=dict(color=C_TEXT),
)


def axis(title: str = "", **kw) -> dict:
    """Axis dict with optional title and extra overrides."""
    return dict(**AXIS_BASE, title=dict(text=title, font=dict(color=C_TEXT)), **kw)
