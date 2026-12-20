"""Hybrid Screener — the magicpro33/stock filter suite, on the nightly dump.

Filters, metric weights, and presets are the same ones the standalone Hybrid
Stock Screener uses. Screening runs against the dump Money Maker already
downloads (no live yfinance scan). Price / MA50 / range width are refreshed
from the dump panel so the range lookback slider is honest.
"""
from __future__ import annotations

import io
from datetime import datetime

import numpy as np
import pandas as pd
import streamlit as st

import cascade_engine as ce


METRICS = {
    "OE_Yield": {
        "label": "OE Yield",
        "weight": 3,
        "desc": "Owner Earnings Yield = (Net Income + Depreciation − CapEx) ÷ Market Cap. "
                "Higher is better — above 5% is considered good value.",
    },
    "ROIC": {
        "label": "ROIC",
        "weight": 2,
        "desc": "Return on Invested Capital. Above 15% suggests a durable moat.",
    },
    "ROIC_Trend": {
        "label": "ROIC Trend",
        "weight": 2,
        "desc": "Year-over-year change in ROIC. Positive = the moat is widening.",
    },
    "RevenueGrowth": {
        "label": "Revenue Growth",
        "weight": 1,
        "desc": "Year-over-year revenue growth. 5%+ is healthy for a mature company.",
    },
    "EarningsGrowth": {
        "label": "Earnings Growth",
        "weight": 1,
        "desc": "Year-over-year EPS growth. Ideally faster than revenue.",
    },
    "GrossMargin": {
        "label": "Gross Margin (Moat)",
        "weight": 4,
        "desc": "Gross profit ÷ revenue. 60%+ is pricing power; below 30% is a commodity fight.",
    },
    "Piotroski": {
        "label": "Piotroski Score",
        "weight": 1,
        "desc": "Accounting health (F-Score). 7–9 strong; 0–2 weak or distressed.",
    },
    "OBV": {
        "label": "OBV (On-Balance Volume)",
        "weight": 1,
        "desc": "1.0 if the 20-day OBV slope is rising (accumulation), else 0.0.",
    },
    "MFI": {
        "label": "MFI (Money Flow Index)",
        "weight": 1,
        "desc": "Volume-weighted RSI scaled 0–1. Below 0.3 outflow; above 0.6 buying pressure.",
    },
    "PCV": {
        "label": "PCV (Price-Confirmed Volume)",
        "weight": 1,
        "desc": "Share of recent volume on up-days. Scales from 0 (50/50) to 1.0 (all up-day).",
    },
    "RangePosScore": {
        "label": "Range Position Score",
        "weight": 2,
        "desc": "1 − RangePos. 1.0 = sitting on range support; 0.0 = already at the highs.",
    },
    "RSI": {
        "label": "RSI (Momentum Zone)",
        "weight": 2,
        "desc": "1.0 = RSI 55–70 (trend, not overbought). 0.0 = RSI >80 or <50.",
    },
    "MACD": {
        "label": "MACD Momentum",
        "weight": 2,
        "desc": "1.0 = histogram positive and growing. 0.0 = histogram negative.",
    },
    "GoldenCross": {
        "label": "Golden Cross",
        "weight": 3,
        "desc": "1.0 = 50MA > 200MA. 0.5 = within 2%. 0.0 = death cross.",
    },
    "MFISweetSpot": {
        "label": "MFI Sweet Spot",
        "weight": 2,
        "desc": "1.0 = MFI 55–75 (inflow without overbought). 0.0 = >90 or <50.",
    },
    "NoBearDiv": {
        "label": "No Bearish Divergence",
        "weight": 2,
        "desc": "1.0 = price and MFI both higher highs. 0.0 = price high, MFI did not confirm.",
    },
    "MA50Proximity": {
        "label": "MA50 Proximity",
        "weight": 1,
        "desc": "1.0 = 0–5% above MA50. 0.0 = >20% extended or below the average.",
    },
    "ShortSqueeze": {
        "label": "Short Squeeze Score",
        "weight": 3,
        "desc": "High short interest plus upward price. 1.0 = >20% short + DTC >5 + above MA50.",
    },
    "CleanSetupScore": {
        "label": "Clean Setup (Bull Patterns)",
        "weight": 5,
        "desc": "Trend + bull flag + higher-low + RSI 40–60 + volume. 0 if price <$5 or thin volume.",
    },
    "DividendScore": {
        "label": "Dividend Score",
        "weight": 4,
        "desc": "Yield + payout sustainability + payment frequency. 0 = no dividend.",
    },
    "IPOAge": {
        "label": "Fresh listing",
        "weight": 5,
        "desc": "1.0 = first dump print in the last few sessions; 0 = 90+ days "
                "of tape (or a full year). Proxy for a recent IPO — older dumps "
                "do not store Yahoo's official first-trade date.",
    },
    "PricingPower": {
        "label": "Pricing power",
        "weight": 5,
        "desc": "Can it raise prices without losing customers? Gross + operating "
                "margin, habit/necessity industries, and not shrinking revenue. 1.0 "
                "is a product close to a necessity with no real substitute.",
    },
    "MoatScore": {
        "label": "Moat (hard to copy)",
        "weight": 5,
        "desc": "Does it own something genuinely hard to copy? High ROIC, a "
                "widening ROIC trend, and licence / network / brand industries. "
                "The wall around the pricing power.",
    },
    "Fortress": {
        "label": "Fortress (low debt)",
        "weight": 5,
        "desc": "Does it NOT owe a mountain of money? Inverse D/E, current ratio, "
                "and cash earnings. Old debt rolled at higher cost is the quiet "
                "killer — this score is high when leverage is low.",
    },
}

ALL_SECTORS = [
    "All Sectors",
    "Basic Materials",
    "Communication Services",
    "Consumer Cyclical",
    "Consumer Defensive",
    "Energy",
    "Financial Services",
    "Healthcare",
    "Industrials",
    "Real Estate",
    "Technology",
    "Utilities",
    "Unknown",
]

_SECTOR_ALIASES = {
    "basic materials": "Basic Materials",
    "communication services": "Communication Services",
    "consumer cyclical": "Consumer Cyclical",
    "consumer defensive": "Consumer Defensive",
    "energy": "Energy",
    "financial services": "Financial Services",
    "healthcare": "Healthcare",
    "industrials": "Industrials",
    "real estate": "Real Estate",
    "technology": "Technology",
    "utilities": "Utilities",
    "materials": "Basic Materials",
    "consumer discretionary": "Consumer Cyclical",
    "consumer staples": "Consumer Defensive",
    "financials": "Financial Services",
    "finance": "Financial Services",
    "health care": "Healthcare",
    "information technology": "Technology",
    "it": "Technology",
}

EXCHANGES = {
    "All Stocks": "all",
    "S&P 500": "sp500",
    "NYSE": "nyse",
    "NASDAQ": "nasdaq",
}

REV_GROWTH_STEPS = [0, 15, 30, 45, 60, 75, 90]

_METRIC_GROUPS = [
    ("3 Magic Rules (three questions)",
     ["PricingPower", "MoatScore", "Fortress"]),
    ("Fundamental",
     ["OE_Yield", "ROIC", "ROIC_Trend", "GrossMargin",
      "RevenueGrowth", "EarningsGrowth", "Piotroski"]),
    ("Volume & Buying Pressure", ["OBV", "MFI", "PCV"]),
    ("Technical & Momentum",
     ["RSI", "MACD", "GoldenCross", "MFISweetSpot", "NoBearDiv", "MA50Proximity"]),
    ("Pattern Setups", ["CleanSetupScore"]),
    ("Short Interest", ["ShortSqueeze"]),
    ("Dividend Income", ["DividendScore"]),
    ("Range & Breakout Setup", ["RangePosScore"]),
    ("Listing", ["IPOAge"]),
]


def _k(name: str) -> str:
    return f"hs_{name}"


def _hs_num(v) -> float:
    try:
        if v is None or v == "" or v == "N/A":
            return float("nan")
        x = float(v)
        return x if np.isfinite(x) else float("nan")
    except (TypeError, ValueError):
        return float("nan")


def _pick_fwd_eps(rec, an) -> float:
    """Next-year EPS from the dump (Yahoo forwardEps / analyzer pack). No live fetch."""
    for src in (an or {}, rec or {}):
        if not isinstance(src, dict):
            continue
        for k in ("epsForward", "forwardEps", "epsNextYear", "epsCurrentYear"):
            x = _hs_num(src.get(k))
            if np.isfinite(x):
                return float(x)
    hist = None
    for src in (an or {}, rec or {}):
        if isinstance(src, dict) and isinstance(src.get("eps_history"), list):
            hist = src["eps_history"]
            break
    if not hist:
        return float("nan")
    yearly, quarterly = [], []
    for row in hist:
        if not isinstance(row, dict) or not row.get("is_forward"):
            continue
        x = _hs_num(row.get("estimate"))
        if not np.isfinite(x):
            continue
        kind = str(row.get("kind") or "")
        slot = str(row.get("slot") or row.get("period") or "").lower()
        if kind == "y" or "year" in slot or slot in ("+1y", "0y", "next year"):
            prefer = 0 if slot in ("+1y", "next year") or "next" in slot else 1
            yearly.append((prefer, x))
        else:
            quarterly.append(x)
    if yearly:
        yearly.sort(key=lambda t: t[0])
        return float(yearly[0][1])
    if quarterly:
        return float(max(quarterly))
    return float("nan")


def _stamp_poc_cols(df: pd.DataFrame) -> pd.DataFrame:
    """Last-coil volume-profile POC and % distance, same window the chart uses."""
    out = df.copy()
    n = len(out)
    pocs = np.full(n, np.nan)
    dists = np.full(n, np.nan)
    if out.empty or "Ticker" not in out.columns:
        out["POC"] = pocs
        out["ToPOC%"] = dists
        return out
    try:
        import poc_future as pf
        panel, tickers, *_ = ce.load_dump_panel()
    except Exception:
        out["POC"] = pocs
        out["ToPOC%"] = dists
        return out
    tix = {str(t).upper(): i for i, t in enumerate(tickers)}
    h, l, c, v = panel["h"], panel["l"], panel["c"], panel["v"]
    win = int(getattr(pf, "ACCUM_LEN", 15))
    bins = int(getattr(pf, "VP_BINS", 24))
    va = float(getattr(pf, "VA_PCT", 70.0))
    T = int(c.shape[0])
    sl0 = max(0, T - win)
    prices = pd.to_numeric(out.get("Price"), errors="coerce")
    for i, tk in enumerate(out["Ticker"].astype(str).str.upper()):
        j = tix.get(tk)
        if j is None:
            continue
        hh = np.asarray(h[sl0:, j], dtype=float)
        ll = np.asarray(l[sl0:, j], dtype=float)
        cc = np.asarray(c[sl0:, j], dtype=float)
        vv = np.nan_to_num(np.asarray(v[sl0:, j], dtype=float))
        good = np.isfinite(cc)
        if int(good.sum()) < 5:
            continue
        hh, ll, cc, vv = hh[good], ll[good], cc[good], vv[good]
        hh = np.where(np.isfinite(hh), hh, cc)
        ll = np.where(np.isfinite(ll), ll, cc)
        hi, lo = float(np.nanmax(hh)), float(np.nanmin(ll))
        try:
            poc, _, _ = pf._profile(hh, ll, cc, vv, lo, hi, bins=bins, va_pct=va)
        except Exception:
            poc = np.nan
        if not np.isfinite(poc):
            continue
        pocs[i] = float(poc)
        px = float(prices.iloc[i]) if i < len(prices) else float("nan")
        if not np.isfinite(px) or px <= 0:
            px = float(cc[-1])
        if np.isfinite(px) and px > 0:
            dists[i] = (px - float(poc)) / px * 100.0
    out["POC"] = pocs
    out["ToPOC%"] = dists
    return out


def _register_for_ignition(df) -> None:
    """Expose the current Hybrid list as an Ignition watchlist source."""
    tickers, seen = [], set()
    if df is not None and not getattr(df, "empty", True) and "Ticker" in df.columns:
        for raw in df["Ticker"].astype(str):
            tk = str(raw).strip().upper()
            if tk and tk not in seen and tk.lower() not in ("nan", "none", ""):
                seen.add(tk)
                tickers.append(tk)
    bag = st.session_state.get("ig_feed_lists")
    if not isinstance(bag, dict):
        bag = {}
    if tickers:
        bag["Hybrid Screener"] = tickers
    else:
        bag.pop("Hybrid Screener", None)
    st.session_state["ig_feed_lists"] = bag


# Same three-question scores the Scan Hub 3 Magic Rules filter uses.
_THATBIZ_PP_MIN = ce.THATBIZ_PP_MIN
_THATBIZ_MOAT_MIN = ce.THATBIZ_MOAT_MIN
_THATBIZ_FORT_MIN = ce.THATBIZ_FORT_MIN
_THATBIZ_MCAP_MIN = ce.THATBIZ_MCAP_MIN
_THATBIZ_F_MIN = ce.THATBIZ_F_MIN
_thatbiz_scores = ce.thatbiz_scores


# ── Sector section — same data/widgets Top 20 uses, so hot sectors and the
#    money-flow read stay one consistent picture across the app. ──────────
def _hs_dump_key() -> str:
    try:
        d = ce.dump_last_session()
        return "" if d is None else str(pd.Timestamp(d).date())
    except Exception:
        return ""


@st.cache_data(ttl=900, max_entries=4, show_spinner="🔥 Measuring where money went in the last session…")
def _hs_sector_flow(day_key: str, lookback: int = 1, offset: int = 0,
                    dump_asof: str = ""):
    return ce.sector_flow(lookback=lookback, offset=offset)


@st.cache_data(ttl=1800, max_entries=8, show_spinner=False)
def _hs_hot_sectors(day_key: str, k: int = 5, lookback: int = 1, offset: int = 0,
                    dump_asof: str = ""):
    return ce.hot_sectors(int(k), lookback=int(lookback), offset=int(offset))


@st.cache_data(ttl=3600, max_entries=2, show_spinner=False)
def _hs_flow_sessions(day_key: str, dump_asof: str = ""):
    return ce.flow_sessions()


@st.cache_data(ttl=86400, max_entries=1, show_spinner=False)
def _hs_sector_list(day_key: str):
    import apex_flow as _af
    return _af.available_sectors()


def _hs_flow_window_picker(prefix: str):
    """'Which session(s)?' control — same one Top 20 uses. Returns
    (lookback, offset, label)."""
    day_key = datetime.today().strftime("%Y-%m-%d")
    try:
        _sess = _hs_flow_sessions(day_key, _hs_dump_key())
    except Exception:
        _sess = []
    c1, c2 = st.columns([1, 2])
    mode = c1.radio("Window", ["Single day", "Range"], horizontal=True,
                    key=f"{prefix}_flowmode", label_visibility="collapsed",
                    help="Single day = one session's rotation. Range = the "
                         "combined move over the last N sessions.")
    if mode == "Single day":
        if not _sess:
            return 1, 0, "last session"
        pick = c2.selectbox("Session", _sess, index=0,
                            key=f"{prefix}_flowday", label_visibility="collapsed",
                            help="Any of the last 15 trading days.")
        off = _sess.index(pick)
        return 1, off, ("last session" if off == 0 else f"session of {pick}")
    n = c2.slider("Sessions", 2, ce.SECTOR_FLOW_MAX_BACK, 5,
                  key=f"{prefix}_flowrange", label_visibility="collapsed",
                  help="Combined money flow over this many recent sessions.")
    return int(n), 0, f"last {int(n)} sessions"


def _hs_css_sign(v, pos_good=True, dead=0.0):
    """Green when the number is good, red when bad, dim when ~neutral —
    same palette Top 20's sector-flow table uses."""
    try:
        v = float(v)
    except (TypeError, ValueError):
        return ""
    if not np.isfinite(v) or abs(v) <= dead:
        dim = "#5C5346" if str(st.session_state.get("mw_look") or "") == "Fortune" else "#9aa8bd"
        return f"color:{dim}"
    good = (v > 0) if pos_good else (v < 0)
    return "color:#3fbf7f;font-weight:600" if good else "color:#9E1B2F;font-weight:600"


def _normalise_sector(raw) -> str:
    if raw is None or (isinstance(raw, float) and np.isnan(raw)):
        return "Unknown"
    s = str(raw).strip()
    if not s or s.lower() in ("nan", "none", "n/a"):
        return "Unknown"
    return _SECTOR_ALIASES.get(s.lower(), s)


def _ensure_defaults() -> None:
    defaults = {
        "max_price": 250,
        "min_score": 2.0,
        "top_n": 30,
        "ma50": "below",
        "range": False,
        "range_days": 30,
        "range_pct": 10.0,
        "pe_filter": False,
        "pe_range": (0, 50),
        "rev_filter": False,
        "rev_min": 0,
        "ipo": False,
        "ipo_days": 90,
        "exchange": "All Stocks",
    }
    for name, val in defaults.items():
        defaults_key = _k(name)
        if defaults_key not in st.session_state:
            st.session_state[defaults_key] = val
    # Same first-load defaults as the standalone Hybrid Stock Screener:
    # fundamentals on, technical / pattern / squeeze / dividend / range off.
    _off = {
        "RangePosScore", "RSI", "MACD", "GoldenCross", "MFISweetSpot",
        "NoBearDiv", "MA50Proximity", "ShortSqueeze", "DividendScore",
        "CleanSetupScore", "GrossMargin", "IPOAge",
        "PricingPower", "MoatScore", "Fortress",
    }
    for key, cfg in METRICS.items():
        tog, wt = _k(f"tog_{key}"), _k(f"wt_{key}")
        if tog not in st.session_state:
            st.session_state[tog] = key not in _off
        if wt not in st.session_state:
            st.session_state[wt] = float(cfg["weight"])


def _clear_metric_weights() -> None:
    for key in METRICS:
        st.session_state[_k(f"tog_{key}")] = False
        st.session_state[_k(f"wt_{key}")] = 0.0


def _apply_preset(name: str) -> None:
    """Same weight maps as the standalone Hybrid Stock Screener."""
    st.session_state[_k("active_preset")] = name
    st.session_state[_k("max_price")] = 500
    st.session_state[_k("min_score")] = 0.0
    st.session_state[_k("ma50")] = "off"
    st.session_state[_k("range")] = False
    st.session_state[_k("range_days")] = 30
    st.session_state[_k("range_pct")] = 10.0
    st.session_state[_k("pe_filter")] = False
    st.session_state[_k("rev_filter")] = False
    st.session_state[_k("ipo")] = False
    st.session_state[_k("ipo_days")] = 90
    st.session_state[_k("gate_thatbiz")] = False
    st.session_state[_k("thatbiz")] = False
    st.session_state[_k("best_eps")] = False
    _clear_metric_weights()

    if name == "clean":
        st.session_state[_k("tog_CleanSetupScore")] = True
        st.session_state[_k("wt_CleanSetupScore")] = 5.0
        st.session_state[_k("tog_MACD")] = True
        st.session_state[_k("wt_MACD")] = 4.0
        st.session_state[_k("tog_RSI")] = True
        st.session_state[_k("wt_RSI")] = 3.0
        st.session_state[_k("tog_MA50Proximity")] = True
        st.session_state[_k("wt_MA50Proximity")] = 2.0
    elif name == "felix":
        st.session_state[_k("max_price")] = 1000
        st.session_state[_k("pe_filter")] = True
        st.session_state[_k("pe_range")] = (0, 50)
        st.session_state[_k("tog_ROIC")] = True
        st.session_state[_k("wt_ROIC")] = 5.0
        st.session_state[_k("tog_GrossMargin")] = True
        st.session_state[_k("wt_GrossMargin")] = 5.0
        st.session_state[_k("tog_OE_Yield")] = True
        st.session_state[_k("wt_OE_Yield")] = 4.0
        st.session_state[_k("tog_Piotroski")] = True
        st.session_state[_k("wt_Piotroski")] = 4.0
        st.session_state[_k("tog_ROIC_Trend")] = True
        st.session_state[_k("wt_ROIC_Trend")] = 2.0
        st.session_state[_k("tog_RevenueGrowth")] = True
        st.session_state[_k("wt_RevenueGrowth")] = 1.0
        st.session_state[_k("tog_EarningsGrowth")] = True
        st.session_state[_k("wt_EarningsGrowth")] = 1.0
    elif name == "squeeze":
        st.session_state[_k("ma50")] = "above"
        st.session_state[_k("tog_ShortSqueeze")] = True
        st.session_state[_k("wt_ShortSqueeze")] = 5.0
        st.session_state[_k("tog_Piotroski")] = True
        st.session_state[_k("wt_Piotroski")] = 5.0
        st.session_state[_k("tog_RSI")] = True
        st.session_state[_k("wt_RSI")] = 2.0
        st.session_state[_k("tog_NoBearDiv")] = True
        st.session_state[_k("wt_NoBearDiv")] = 2.0
        st.session_state[_k("tog_PCV")] = True
        st.session_state[_k("wt_PCV")] = 2.0
        st.session_state[_k("tog_EarningsGrowth")] = True
        st.session_state[_k("wt_EarningsGrowth")] = 1.0
        st.session_state[_k("tog_MACD")] = True
        st.session_state[_k("wt_MACD")] = 1.0
    elif name == "lowpos":
        st.session_state[_k("range")] = True
        st.session_state[_k("range_days")] = 30
        st.session_state[_k("range_pct")] = 20.0
        st.session_state[_k("tog_RangePosScore")] = True
        st.session_state[_k("wt_RangePosScore")] = 5.0
        st.session_state[_k("tog_OE_Yield")] = True
        st.session_state[_k("wt_OE_Yield")] = 5.0
        st.session_state[_k("tog_RSI")] = True
        st.session_state[_k("wt_RSI")] = 5.0
        st.session_state[_k("tog_ROIC")] = True
        st.session_state[_k("wt_ROIC")] = 3.0
        st.session_state[_k("tog_NoBearDiv")] = True
        st.session_state[_k("wt_NoBearDiv")] = 2.0
        st.session_state[_k("tog_OBV")] = True
        st.session_state[_k("wt_OBV")] = 1.0
        st.session_state[_k("tog_EarningsGrowth")] = True
        st.session_state[_k("wt_EarningsGrowth")] = 1.0
        st.session_state[_k("tog_GoldenCross")] = True
        st.session_state[_k("wt_GoldenCross")] = 1.0
    elif name == "volume":
        st.session_state[_k("ma50")] = "above"
        st.session_state[_k("tog_OBV")] = True
        st.session_state[_k("wt_OBV")] = 5.0
        st.session_state[_k("tog_PCV")] = True
        st.session_state[_k("wt_PCV")] = 5.0
        st.session_state[_k("tog_MACD")] = True
        st.session_state[_k("wt_MACD")] = 5.0
        st.session_state[_k("tog_Piotroski")] = True
        st.session_state[_k("wt_Piotroski")] = 5.0
        st.session_state[_k("tog_NoBearDiv")] = True
        st.session_state[_k("wt_NoBearDiv")] = 4.0
        st.session_state[_k("tog_RSI")] = True
        st.session_state[_k("wt_RSI")] = 3.0
        st.session_state[_k("tog_MA50Proximity")] = True
        st.session_state[_k("wt_MA50Proximity")] = 3.0
        st.session_state[_k("tog_MFI")] = True
        st.session_state[_k("wt_MFI")] = 2.0
        st.session_state[_k("tog_MFISweetSpot")] = True
        st.session_state[_k("wt_MFISweetSpot")] = 1.0
        st.session_state[_k("tog_GoldenCross")] = True
        st.session_state[_k("wt_GoldenCross")] = 1.0
        st.session_state[_k("tog_EarningsGrowth")] = True
        st.session_state[_k("wt_EarningsGrowth")] = 1.0
        st.session_state[_k("tog_OE_Yield")] = True
        st.session_state[_k("wt_OE_Yield")] = 1.0
    elif name == "breakout":
        st.session_state[_k("range")] = True
        st.session_state[_k("range_days")] = 30
        st.session_state[_k("range_pct")] = 15.0
        st.session_state[_k("tog_RangePosScore")] = True
        st.session_state[_k("wt_RangePosScore")] = 5.0
        st.session_state[_k("tog_OBV")] = True
        st.session_state[_k("wt_OBV")] = 5.0
        st.session_state[_k("tog_MACD")] = True
        st.session_state[_k("wt_MACD")] = 5.0
        st.session_state[_k("tog_NoBearDiv")] = True
        st.session_state[_k("wt_NoBearDiv")] = 5.0
        st.session_state[_k("tog_OE_Yield")] = True
        st.session_state[_k("wt_OE_Yield")] = 4.0
        st.session_state[_k("tog_ROIC")] = True
        st.session_state[_k("wt_ROIC")] = 4.0
        st.session_state[_k("tog_PCV")] = True
        st.session_state[_k("wt_PCV")] = 3.0
        st.session_state[_k("tog_MA50Proximity")] = True
        st.session_state[_k("wt_MA50Proximity")] = 3.0
        st.session_state[_k("tog_GoldenCross")] = True
        st.session_state[_k("wt_GoldenCross")] = 3.0
        st.session_state[_k("tog_MFISweetSpot")] = True
        st.session_state[_k("wt_MFISweetSpot")] = 3.0
        st.session_state[_k("tog_RSI")] = True
        st.session_state[_k("wt_RSI")] = 2.0
        st.session_state[_k("tog_EarningsGrowth")] = True
        st.session_state[_k("wt_EarningsGrowth")] = 1.0
    elif name == "insider":
        st.session_state[_k("ma50")] = "above"
        st.session_state[_k("range_days")] = 60
        st.session_state[_k("range_pct")] = 15.0
        st.session_state[_k("tog_OBV")] = True
        st.session_state[_k("wt_OBV")] = 5.0
        st.session_state[_k("tog_Piotroski")] = True
        st.session_state[_k("wt_Piotroski")] = 5.0
        st.session_state[_k("tog_MFISweetSpot")] = True
        st.session_state[_k("wt_MFISweetSpot")] = 4.0
        st.session_state[_k("tog_RangePosScore")] = True
        st.session_state[_k("wt_RangePosScore")] = 3.0
        st.session_state[_k("tog_MACD")] = True
        st.session_state[_k("wt_MACD")] = 3.0
        st.session_state[_k("tog_PCV")] = True
        st.session_state[_k("wt_PCV")] = 2.0
        st.session_state[_k("tog_EarningsGrowth")] = True
        st.session_state[_k("wt_EarningsGrowth")] = 2.0
        st.session_state[_k("tog_NoBearDiv")] = True
        st.session_state[_k("wt_NoBearDiv")] = 2.0
        st.session_state[_k("tog_GoldenCross")] = True
        st.session_state[_k("wt_GoldenCross")] = 2.0
        st.session_state[_k("tog_RSI")] = True
        st.session_state[_k("wt_RSI")] = 1.0
    elif name == "ipo":
        st.session_state[_k("max_price")] = 1000
        st.session_state[_k("top_n")] = 50
        st.session_state[_k("ipo")] = True
        st.session_state[_k("ipo_days")] = 90
        # Newest tape first; momentum confirms the name is actually trading.
        st.session_state[_k("tog_IPOAge")] = True
        st.session_state[_k("wt_IPOAge")] = 5.0
        st.session_state[_k("tog_RSI")] = True
        st.session_state[_k("wt_RSI")] = 3.0
        st.session_state[_k("tog_MACD")] = True
        st.session_state[_k("wt_MACD")] = 3.0
        st.session_state[_k("tog_PCV")] = True
        st.session_state[_k("wt_PCV")] = 2.0
        st.session_state[_k("tog_MFI")] = True
        st.session_state[_k("wt_MFI")] = 1.0
    elif name == "thatbiz":
        # Three questions: pricing power, hard-to-copy moat, not a mountain
        # of debt. 0–1 scores so weights mean the same thing; raw ROIC/GM
        # stay off the sum (scale would drown the rules). Hard gates in
        # _run_screen keep all three questions from being optional.
        st.session_state[_k("max_price")] = 1000
        st.session_state[_k("min_score")] = 7.0
        st.session_state[_k("top_n")] = 40
        st.session_state[_k("gate_thatbiz")] = True
        st.session_state[_k("tog_PricingPower")] = True
        st.session_state[_k("wt_PricingPower")] = 5.0
        st.session_state[_k("tog_MoatScore")] = True
        st.session_state[_k("wt_MoatScore")] = 5.0
        st.session_state[_k("tog_Fortress")] = True
        st.session_state[_k("wt_Fortress")] = 5.0
        st.session_state[_k("tog_Piotroski")] = True
        st.session_state[_k("wt_Piotroski")] = 1.0
    elif name == "best_eps":
        st.session_state[_k("best_eps")] = True
        st.session_state[_k("max_price")] = 1000
        st.session_state[_k("min_score")] = 0.0
        st.session_state[_k("top_n")] = 40
        st.session_state[_k("ma50")] = "off"
        st.session_state[_k("autorun")] = True
    st.session_state.pop(_k("inline"), None)
    st.session_state.pop("_hs_display", None)
    st.session_state.pop("_hs_raw", None)
    st.session_state.pop("_hs_diag", None)
    st.rerun()


def _load_universe() -> tuple[pd.DataFrame, str]:
    """Nightly dump rows minus bulky _hist / _analyzer packs."""
    try:
        ce.load_dump_panel()
    except Exception as exc:
        return pd.DataFrame(), f"Nightly dump unavailable: {exc}"
    raw = ce._dump_records_cache()
    panel, tickers, _sectors, _mdv, dts = None, None, None, None, None
    try:
        panel, tickers, _sectors, _mdv, dts = ce.load_dump_panel()
    except Exception:
        panel = None
    if not raw and panel is None:
        return pd.DataFrame(), "Nightly dump is empty — try Refresh on Cascade Map."
    drop = {"_hist", "_analyzer"}
    tix = {str(t).upper(): i for i, t in enumerate(tickers)} if tickers is not None else {}
    C = panel["c"] if panel is not None else None
    rows = []
    src = raw.values() if raw else []
    if not src and tickers is not None:
        src = [{"Ticker": str(t)} for t in tickers]
    for rec in src:
        if not rec.get("Ticker"):
            continue
        row = {k: v for k, v in rec.items() if k not in drop}
        an = rec.get("_analyzer") if isinstance(rec.get("_analyzer"), dict) else {}
        if an:
            if row.get("Industry") in (None, "", "N/A"):
                row["Industry"] = an.get("industry") or ""
            for an_key, dst in (
                ("debtToEquity", "debtToEquity"),
                ("currentRatio", "currentRatio"),
                ("operatingMargins", "operatingMargins"),
                ("profitMargins", "profitMargins"),
                ("priceToBook", "priceToBook"),
                ("grossMargins", "grossMargins"),
            ):
                if dst not in row or row.get(dst) in (None, "", "N/A"):
                    if an.get(an_key) is not None:
                        row[dst] = an.get(an_key)
        pp, moat, fort = _thatbiz_scores(row, an)
        row["PricingPower"] = pp
        row["MoatScore"] = moat
        row["Fortress"] = fort
        row["ForwardEPS"] = _pick_fwd_eps(row, an)
        n = 0
        first = row.get("FirstTradeDate") or ""
        tk = str(row.get("Ticker") or "").upper()
        j = tix.get(tk)
        if C is not None and j is not None:
            finite = np.isfinite(C[:, j])
            n = int(finite.sum())
            if n and dts is not None:
                first = first or str(pd.Timestamp(dts[int(np.argmax(finite))]).date())
        row["Sessions"] = n
        row["FirstTrade"] = first
        age = np.nan
        if n >= 2 and dts is not None and j is not None:
            try:
                idx = np.where(np.isfinite(C[:, j]))[0]
                age = float((pd.Timestamp(dts[idx[-1]]) - pd.Timestamp(dts[idx[0]])).days)
            except Exception:
                age = np.nan
        elif row.get("FirstTradeDate"):
            try:
                age = float((pd.Timestamp.utcnow()
                             - pd.Timestamp(row["FirstTradeDate"])).days)
            except Exception:
                age = np.nan
        row["DaysListed"] = age
        row["IPOAge"] = float(np.clip(1.0 - (age / 90.0), 0.0, 1.0)) if np.isfinite(age) else 0.0
        rows.append(row)
    df = pd.DataFrame(rows)
    df.replace(["N/A", "None", "-", ""], pd.NA, inplace=True)
    if "Sector" in df.columns:
        df["Sector"] = df["Sector"].fillna("Unknown").apply(_normalise_sector)
    else:
        df["Sector"] = "Unknown"
    zero_cols = [
        "OBV", "MFI", "PCV", "RSI", "MACD", "GoldenCross",
        "MFISweetSpot", "NoBearDiv", "MA50Proximity",
        "OE_Yield", "ROIC", "ROIC_Trend", "Piotroski",
        "RevenueGrowth", "EarningsGrowth", "RangePct",
        "RangePos", "RangeHigh", "RangeLow", "MA50",
        "ShortSqueeze", "ShortPctFloat", "ShortPctFloatRaw",
        "DaysToCover", "ShortChange",
        "DividendYieldPct", "DividendRate", "DividendPayoutRatio", "DividendScore",
        "CleanSetupScore", "GrossMargin", "IPOAge", "DaysListed", "Sessions",
        "PricingPower", "MoatScore", "Fortress",
        "debtToEquity", "currentRatio", "operatingMargins", "profitMargins",
        "priceToBook",
    ]
    for col in zero_cols:
        if col not in df.columns:
            df[col] = 0.0
    for col in ["Price", "MarketCap", "P/E", "OwnerEarnings", "ForwardEPS"]:
        if col not in df.columns:
            df[col] = np.nan
    numeric = zero_cols + ["Price", "MarketCap", "P/E", "OwnerEarnings", "ForwardEPS"]
    for col in numeric:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    return df, ""


def _overlay_panel(df: pd.DataFrame, range_days: int) -> pd.DataFrame:
    """Refresh Price / MA50 / range from the dump panel (vectorized)."""
    try:
        panel, tickers, _sectors, _mdv, _dates = ce.load_dump_panel()
    except Exception:
        df = df.copy()
        df["RangePosScore"] = (1 - df["RangePos"].fillna(0.5)).round(4)
        return df
    tix = {str(t).upper(): i for i, t in enumerate(tickers)}
    c, h, l = panel["c"], panel["h"], panel["l"]
    look = max(5, min(int(range_days), c.shape[0]))
    last = c[-1]
    hi = np.nanmax(h[-look:], axis=0)
    lo = np.nanmin(l[-look:], axis=0)
    ma = np.nanmean(c[-50:], axis=0) if c.shape[0] >= 50 else np.full(c.shape[1], np.nan)
    width = hi - lo
    pct = np.full_like(last, np.nan, dtype=np.float64)
    pos = np.full_like(last, np.nan, dtype=np.float64)
    ok_px = np.isfinite(last) & (last > 0)
    ok_w = np.isfinite(width) & (width > 0)
    np.divide(width, last, out=pct, where=ok_px)
    pct = np.where(ok_px, pct * 100.0, np.nan)
    np.divide(last - lo, width, out=pos, where=ok_w)

    n = len(df)
    price = np.full(n, np.nan)
    ma50 = np.full(n, np.nan)
    rhi = np.full(n, np.nan)
    rlo = np.full(n, np.nan)
    rpct = np.full(n, np.nan)
    rpos = np.full(n, np.nan)
    for i, tk in enumerate(df["Ticker"].astype(str).str.upper()):
        j = tix.get(tk)
        if j is None:
            continue
        price[i] = last[j]
        ma50[i] = ma[j]
        rhi[i] = hi[j]
        rlo[i] = lo[j]
        rpct[i] = pct[j]
        rpos[i] = pos[j]
    out = df.copy()
    m = np.isfinite(price)
    out.loc[m, "Price"] = price[m]
    m = np.isfinite(ma50)
    out.loc[m, "MA50"] = np.round(ma50[m], 2)
    m = np.isfinite(rhi)
    out.loc[m, "RangeHigh"] = rhi[m]
    out.loc[m, "RangeLow"] = rlo[m]
    out.loc[m, "RangePct"] = rpct[m]
    out.loc[m, "RangePos"] = rpos[m]
    out["RangePosScore"] = (1 - pd.to_numeric(out["RangePos"], errors="coerce").fillna(0.5)).round(4)
    return out


def _in_exchange(row_exchanges, key: str) -> bool:
    if key == "all":
        return True
    if not isinstance(row_exchanges, (list, tuple, set)):
        return False
    return key in row_exchanges


def _mfi_signal(v) -> str:
    if pd.isna(v):
        return "—"
    mfi = float(v) * 100
    if mfi >= 80:
        return "🔥 Overbought"
    if mfi >= 60:
        return "📈 Buying"
    if mfi >= 40:
        return "➡️ Neutral"
    if mfi >= 20:
        return "📉 Selling"
    return "🧊 Oversold"


def _color_score(val):
    try:
        v = float(val)
        if v >= 8:
            return "background-color: #1a7a1a; color: white"
        if v >= 5:
            return "background-color: #4caf50; color: white"
        if v >= 3:
            return "background-color: #ff9800; color: white"
        return "background-color: #f44336; color: white"
    except Exception:
        return ""


def _hs_cell_pct(x, signed=False, digits=1):
    try:
        if x is None or (isinstance(x, float) and not np.isfinite(x)):
            return "—"
        if pd.isna(x):
            return "—"
        v = float(x)
        if not np.isfinite(v):
            return "—"
        spec = f"{{:{'+' if signed else ''}.{digits}%}}"
        return spec.format(v)
    except Exception:
        return "—"


def _hs_cell_money(x):
    try:
        if pd.isna(x):
            return "—"
        v = float(x)
        if not np.isfinite(v):
            return "—"
        return f"${v:,.2f}"
    except Exception:
        return "—"


def _hs_short_pct(x):
    try:
        if pd.isna(x) or not x:
            return "—"
        v = float(x)
        if not np.isfinite(v) or v == 0:
            return "—"
        if abs(v) <= 1.5:
            v *= 100.0
        return f"{v:.1f}%"
    except Exception:
        return "—"


def _format_display(screened: pd.DataFrame, enabled: dict,
                    show_listing: bool = False, best_eps: bool = False) -> pd.DataFrame:
    display = screened.copy()
    if "OE_Yield" in display.columns:
        display["OE Yield"] = display["OE_Yield"]
    if "ROIC_Trend" in display.columns:
        display["ROIC Trend"] = display["ROIC_Trend"]
    if "GrossMargin" in display.columns:
        display["Gross Margin"] = display["GrossMargin"]
    if "MarketCap" in display.columns:
        display["MarketCap"] = display["MarketCap"].apply(
            lambda x: f"${x:,.0f}" if pd.notnull(x) else "—")
    if "OwnerEarnings" in display.columns:
        display["OwnerEarnings"] = display["OwnerEarnings"].apply(
            lambda x: f"${x:,.0f}" if pd.notnull(x) else "—")
    if "Price" in display.columns:
        display["Price"] = display["Price"].apply(_hs_cell_money)
    if "MA50" in display.columns:
        display["MA50"] = display["MA50"].apply(_hs_cell_money)
    if "RangeHigh" in display.columns:
        display["RangeHigh"] = display["RangeHigh"].apply(_hs_cell_money)
    if "RangeLow" in display.columns:
        display["RangeLow"] = display["RangeLow"].apply(_hs_cell_money)
    if "ROIC" in display.columns:
        display["ROIC"] = display["ROIC"].apply(lambda x: _hs_cell_pct(x, digits=1))
    if "OE Yield" in display.columns:
        display["OE Yield"] = display["OE Yield"].apply(lambda x: _hs_cell_pct(x, digits=1))
    if "ROIC Trend" in display.columns:
        display["ROIC Trend"] = display["ROIC Trend"].apply(
            lambda x: _hs_cell_pct(x, signed=True, digits=1))
    if "Gross Margin" in display.columns:
        display["Gross Margin"] = display["Gross Margin"].apply(
            lambda x: _hs_cell_pct(x, digits=0))
    if "RevenueGrowth" in display.columns:
        display["RevenueGrowth"] = display["RevenueGrowth"].apply(
            lambda x: _hs_cell_pct(x, signed=True, digits=1))
    if "EarningsGrowth" in display.columns:
        display["EarningsGrowth"] = display["EarningsGrowth"].apply(
            lambda x: _hs_cell_pct(x, signed=True, digits=1))
    if "RangePct" in display.columns:
        display["RangePct"] = display["RangePct"].apply(
            lambda x: f"{x:.1f}%" if pd.notnull(x) else "—")
    if "RangePos" in display.columns:
        bars = "▁▂▃▄▅▆▇█"

        def _bar(x):
            if pd.isna(x):
                return "—"
            return f"{bars[min(int(float(x) * 8), 7)]} {float(x):.0%}"

        display["RangePos"] = display["RangePos"].apply(_bar)
    if "ShortPctFloatRaw" in display.columns:
        display["Short % Float"] = display["ShortPctFloatRaw"].apply(_hs_short_pct)
    elif "ShortPctFloat" in display.columns:
        display["Short % Float"] = display["ShortPctFloat"].apply(_hs_short_pct)
    if "DaysToCover" in display.columns:
        display["Days to Cover"] = display["DaysToCover"].apply(
            lambda x: f"{x:.1f}" if pd.notnull(x) and x else "—")
    if "DividendYieldPct" in display.columns:
        display["Div Yield"] = display["DividendYieldPct"].apply(
            lambda x: f"{x:.2f}%" if pd.notnull(x) and x else "—")
    if "DividendRate" in display.columns:
        display["Div Rate"] = display["DividendRate"].apply(
            lambda x: f"${x:.2f}" if pd.notnull(x) and x else "—")
    if "MFI" in display.columns:
        display["MFI_Signal"] = display["MFI"].apply(_mfi_signal)
    if "DaysListed" in display.columns:
        display["Days listed"] = display["DaysListed"].apply(
            lambda x: f"{int(x)}" if pd.notnull(x) else "—")
    if "FirstTrade" in display.columns:
        display["First print"] = display["FirstTrade"].fillna("").astype(str)
        display["First print"] = display["First print"].replace(
            {"nan": "—", "None": "—", "NaT": "—"})
    if "Piotroski" in display.columns:
        display["Piotroski"] = display["Piotroski"].apply(
            lambda x: f"{float(x):.0f}" if pd.notnull(x) else "—")
    if "P/E" in display.columns:
        display["P/E"] = display["P/E"].apply(
            lambda x: f"{float(x):.1f}" if pd.notnull(x) else "—")
    if "debtToEquity" in display.columns:
        display["D/E"] = display["debtToEquity"].apply(
            lambda x: f"{x:.0f}" if pd.notnull(x) else "—")
    if "currentRatio" in display.columns:
        display["Current ratio"] = display["currentRatio"].apply(
            lambda x: f"{x:.2f}" if pd.notnull(x) else "—")
    if "PricingPower" in display.columns:
        display["Pricing power"] = display["PricingPower"].apply(
            lambda x: _hs_cell_pct(x, digits=0))
    if "MoatScore" in display.columns:
        display["Moat"] = display["MoatScore"].apply(
            lambda x: _hs_cell_pct(x, digits=0))
    if "Fortress" in display.columns:
        display["Fortress"] = display["Fortress"].apply(
            lambda x: _hs_cell_pct(x, digits=0))
    if "POC" in display.columns:
        display["POC"] = display["POC"].apply(_hs_cell_money)
    if "ToPOC%" in display.columns:
        display["ToPOC%"] = display["ToPOC%"].apply(
            lambda x: f"{float(x):+.1f}%" if pd.notnull(x) and np.isfinite(float(x)) else "—")
    if "ForwardEPS" in display.columns:
        display["Forward EPS"] = display["ForwardEPS"].apply(
            lambda x: f"${float(x):.2f}" if pd.notnull(x) and np.isfinite(float(x)) else "—")

    skip = {"Ticker", "Sector", "MarketCap", "OwnerEarnings", "Price", "MA50",
            "RangeHigh", "RangeLow", "ROIC", "OE Yield", "ROIC Trend",
            "Gross Margin", "RevenueGrowth", "EarningsGrowth", "RangePct",
            "RangePos", "MFI_Signal", "_exchanges", "FirstTrade", "Piotroski",
            "P/E", "D/E", "Current ratio", "Pricing power", "Moat", "Fortress",
            "Short % Float", "Days to Cover", "Div Yield", "Div Rate",
            "Days listed", "First print", "POC", "ToPOC%", "ForwardEPS",
            "Forward EPS"}
    for col in display.columns:
        if col not in skip and pd.api.types.is_numeric_dtype(display[col]):
            display[col] = display[col].apply(lambda x: round(x, 2) if pd.notnull(x) else x)

    hidden = [k for k in METRICS if not enabled.get(k) and k in display.columns]
    always = {
        "OE_Yield", "ROIC_Trend", "OBV", "PCV", "RSI", "MACD", "GoldenCross", "MFI",
        "MFISweetSpot", "NoBearDiv", "ShortPctFloat", "ShortPctFloatRaw",
        "DaysToCover", "ShortChange", "ShortSqueeze",
        "DividendYieldPct", "DividendRate", "DividendPayoutRatio",
        "DividendFrequency", "DividendScore", "CleanSetupScore",
        "GrossMargin", "IPOAge", "DaysListed", "Sessions",
        "FirstTrade", "FirstTradeDate",
        "_exchanges", "_exchange",
        "PricingPower", "MoatScore", "operatingMargins", "profitMargins",
        "priceToBook", "debtToEquity", "currentRatio", "grossMargins", "Industry",
        "RangePosScore", "MA50Proximity",
    }
    hidden += [c for c in always if c in display.columns and c not in hidden]
    if not enabled.get("MFI") and "MFI_Signal" in display.columns:
        hidden.append("MFI_Signal")
    if not enabled.get("ShortSqueeze"):
        hidden += [c for c in ("Short % Float", "Days to Cover") if c in display.columns]
    if not enabled.get("DividendScore"):
        hidden += [c for c in ("Div Yield", "Div Rate") if c in display.columns]
    # Score / moat / fortress stay off every preset table. Listing age is
    # only for the Just IPO'd / recent-listings screen.
    hidden += [c for c in ("Score", "Moat", "Fortress") if c in display.columns]
    _thatbiz_on = any(enabled.get(k) for k in ("PricingPower", "MoatScore", "Fortress"))
    if not enabled.get("OE_Yield") and not _thatbiz_on:
        hidden.append("OE Yield")
    if not enabled.get("ROIC") and not _thatbiz_on:
        hidden.append("ROIC")
    if not enabled.get("ROIC_Trend"):
        hidden.append("ROIC Trend")
    if not enabled.get("GrossMargin") and not _thatbiz_on:
        hidden.append("Gross Margin")
    if show_listing:
        for c in ("Days listed", "First print"):
            if c in hidden:
                hidden.remove(c)
    else:
        hidden += [c for c in ("Days listed", "First print")
                   if c in display.columns and c not in hidden]
    if _thatbiz_on:
        for c in ("Gross Margin", "ROIC", "OE Yield", "Piotroski"):
            if c in hidden:
                hidden.remove(c)
        for c in ("Pricing power", "D/E", "Current ratio"):
            if c in hidden:
                hidden.remove(c)
        hidden += [c for c in ("PricingPower", "MoatScore", "debtToEquity",
                               "currentRatio", "GrossMargin", "OE_Yield",
                               "Moat", "Fortress") if c in display.columns]
    else:
        hidden += [c for c in ("Pricing power", "Moat", "D/E", "Current ratio")
                   if c in display.columns]
    if enabled.get("ROIC") and "ROIC" in hidden:
        hidden.remove("ROIC")
    if enabled.get("OE_Yield") and "OE Yield" in hidden:
        hidden.remove("OE Yield")
    if enabled.get("ROIC_Trend") and "ROIC Trend" in hidden:
        hidden.remove("ROIC Trend")
    if enabled.get("GrossMargin") and "Gross Margin" in hidden:
        hidden.remove("Gross Margin")
    hidden.append("ForwardEPS")
    if best_eps:
        keep = {
            "Ticker", "Sector", "POC", "ToPOC%", "Forward EPS", "Price", "#",
            getattr(ce, "HEALTH_COL", "Health/Piotroski"),
            getattr(ce, "SETUP_COL", "Clean Setup"),
        }
        hidden += [c for c in display.columns if c not in keep]
        for c in ("POC", "ToPOC%", "Forward EPS", "Price"):
            if c in hidden:
                hidden.remove(c)
    else:
        hidden += [c for c in ("POC", "ToPOC%", "Forward EPS")
                   if c in display.columns and c not in hidden]
    seen = set()
    hidden = [c for c in hidden if not (c in seen or seen.add(c))]
    return display.drop(columns=hidden, errors="ignore")


def _to_csv(df: pd.DataFrame) -> bytes:
    buf = io.StringIO()
    df.to_csv(buf, index=False)
    return buf.getvalue().encode("utf-8")


def _run_screen(settings: dict) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    df, err = _load_universe()
    if df.empty:
        raise RuntimeError(err or "No dump rows to screen.")

    exch = settings["exchange_key"]
    if exch != "all" and "_exchanges" in df.columns:
        df = df[df["_exchanges"].apply(lambda x: _in_exchange(x, exch))].copy()

    sectors = settings.get("sectors")
    if sectors:
        _norm_pick = {str(s).strip().lower() for s in sectors}
        df = df[df["Sector"].apply(_normalise_sector).str.lower().isin(_norm_pick)]

    df = _overlay_panel(df, settings["range_days"])

    enabled, weights = settings["enabled"], settings["weights"]
    score = pd.Series(0.0, index=df.index)
    active = [k for k, on in enabled.items() if on]
    for key in active:
        if key in df.columns:
            score += pd.to_numeric(df[key], errors="coerce").fillna(0) * weights.get(key, 0)
    df["Score"] = score.round(2)

    under_price = df["Price"].isna() | (df["Price"] <= settings["max_price"])
    if settings.get("best_eps") or not active:
        above_score = pd.Series(True, index=df.index)
    else:
        above_score = df["Score"] >= settings["min_score"]
    ma50 = pd.to_numeric(df.get("MA50", pd.Series(np.nan, index=df.index)), errors="coerce")
    mode = settings["ma50"]
    if mode == "below":
        ma_ok = df["Price"].isna() | ma50.isna() | (df["Price"] <= ma50)
    elif mode == "above":
        ma_ok = df["Price"].isna() | ma50.isna() | (df["Price"] >= ma50)
    else:
        ma_ok = pd.Series(True, index=df.index)
    if settings["use_range"]:
        rng = pd.to_numeric(df.get("RangePct", pd.Series(np.nan, index=df.index)), errors="coerce")
        in_range = rng.isna() | (rng <= settings["range_pct"])
    else:
        in_range = pd.Series(True, index=df.index)
    if settings["use_pe"]:
        pe = pd.to_numeric(df.get("P/E", pd.Series(np.nan, index=df.index)), errors="coerce")
        lo, hi = settings["pe_range"]
        in_pe = pe.notna() & (pe >= lo) & (pe <= hi)
    else:
        in_pe = pd.Series(True, index=df.index)
    if settings["use_rev"]:
        rev = pd.to_numeric(df.get("RevenueGrowth", pd.Series(np.nan, index=df.index)), errors="coerce")
        in_rev = rev.notna() & (rev >= settings["rev_min"] / 100.0)
    else:
        in_rev = pd.Series(True, index=df.index)

    if settings.get("use_ipo"):
        age = pd.to_numeric(df.get("DaysListed", pd.Series(np.nan, index=df.index)), errors="coerce")
        in_ipo = age.notna() & (age <= float(settings.get("ipo_days") or 90))
    else:
        in_ipo = pd.Series(True, index=df.index)

    if settings.get("thatbiz"):
        mcap = pd.to_numeric(df.get("MarketCap", pd.Series(np.nan, index=df.index)), errors="coerce")
        pp = pd.to_numeric(df.get("PricingPower", pd.Series(np.nan, index=df.index)), errors="coerce")
        moat = pd.to_numeric(df.get("MoatScore", pd.Series(np.nan, index=df.index)), errors="coerce")
        fort = pd.to_numeric(df.get("Fortress", pd.Series(np.nan, index=df.index)), errors="coerce")
        oe = pd.to_numeric(df.get("OE_Yield", pd.Series(np.nan, index=df.index)), errors="coerce")
        fsc = pd.to_numeric(df.get("Piotroski", pd.Series(np.nan, index=df.index)), errors="coerce")
        in_thatbiz = (
            mcap.notna() & (mcap >= _THATBIZ_MCAP_MIN)
            & pp.notna() & (pp >= _THATBIZ_PP_MIN)
            & moat.notna() & (moat >= _THATBIZ_MOAT_MIN)
            & fort.notna() & (fort >= _THATBIZ_FORT_MIN)
            & (oe.isna() | (oe >= 0.0))
            & (fsc.isna() | (fsc >= _THATBIZ_F_MIN))
        )
    else:
        in_thatbiz = pd.Series(True, index=df.index)

    mask = under_price & ma_ok & above_score & in_range & in_pe & in_rev & in_ipo & in_thatbiz
    if settings.get("best_eps"):
        fwd = pd.to_numeric(df.get("ForwardEPS"), errors="coerce")
        px = pd.to_numeric(df.get("Price"), errors="coerce")
        pe = px / fwd.replace(0, np.nan)
        # Drop local-currency / stale prints (EPS bigger than price → P/E < 1).
        has_eps = fwd.notna() & (fwd > 0) & (fwd <= 1000) & pe.notna() & (pe >= 1.0)
        mask = mask & has_eps
        sort_cols = ["ForwardEPS"]
        if "EarningsGrowth" in df.columns:
            sort_cols.append("EarningsGrowth")
        screened = df[mask].sort_values(
            sort_cols, ascending=[False] * len(sort_cols), na_position="last")
    elif settings.get("use_ipo") and "DaysListed" in df.columns:
        screened = df[mask].sort_values(
            ["DaysListed", "Score"], ascending=[True, False], na_position="last")
    elif active:
        screened = df[mask].sort_values("Score", ascending=False, na_position="last")
    else:
        screened = df[mask].sort_values("RangePct", ascending=True, na_position="last")
    screened = screened.head(int(settings["top_n"])).reset_index(drop=True)
    if settings.get("best_eps"):
        screened = _stamp_poc_cols(screened)
    diag = {
        "scanned": int(len(df)),
        "passed": int(len(screened)),
        "active": active,
        "price": int(under_price.sum()),
        "ma50": int(ma_ok.sum()),
        "score": int(above_score.sum()),
        "range": int(in_range.sum()),
        "pe": int(in_pe.sum()),
        "rev": int(in_rev.sum()),
        "ipo": int(in_ipo.sum()),
        "thatbiz": int(in_thatbiz.sum()),
        "err": "",
    }
    return df, screened, diag


def _hs_cat_help(side, lead):
    lines = [lead]
    for cid, meta in (getattr(ce, "CATALYST_METRICS", {}) or {}).items():
        if meta.get("side") != side:
            continue
        note = (getattr(ce, "CATALYST_MEANINGS", {}) or {}).get(cid) or ""
        lines.append(f"{meta.get('icon', '')} {meta.get('label', cid)}: {note}".strip())
    return "\n".join(lines)


def _preset_highlight_css(active: str) -> str:
    """Idle preset buttons stay quiet. The chosen preset lights up."""
    look = str(st.session_state.get("mw_look") or "Neon Dream")
    if look == "Fortune":
        idle_bg, idle_fg, idle_bd = "#FFFCF6", "#5C3A1A", "#C6A15B"
        on_bg, on_fg, on_bd = "#C6A15B", "#1C1915", "#6E5220"
        glow = "0 0 0 2px #8C6A32"
    elif look == "Private Bank":
        idle_bg, idle_fg, idle_bd = "#121C30", "#E4C77B", "#8A9196"
        on_bg, on_fg, on_bd = "#C6A15B", "#0C1424", "#E4C77B"
        glow = "0 0 0 2px #E4C77B"
    else:
        idle_bg, idle_fg, idle_bd = "#0d2137", "#e8f4fd", "#1e3a5f"
        on_bg, on_fg, on_bd = "rgba(103,232,249,0.45)", "#F7FEFF", "#67E8F9"
        glow = "0 0 14px rgba(103,232,249,0.65)"
    css = f"""
html body .stApp .st-key-hs_presets_box [data-testid="stButton"] button {{
    background: {idle_bg} !important;
    background-color: {idle_bg} !important;
    color: {idle_fg} !important;
    -webkit-text-fill-color: {idle_fg} !important;
    border: 1px solid {idle_bd} !important;
    box-shadow: none !important;
    font-weight: 600 !important;
}}
html body .stApp .st-key-hs_presets_box [data-testid="stButton"] button * {{
    background: transparent !important;
    background-color: transparent !important;
    color: {idle_fg} !important;
    -webkit-text-fill-color: {idle_fg} !important;
}}
html body .stApp .st-key-hs_presets_box [data-testid="stButton"] button:hover {{
    background: {idle_bg} !important;
    background-color: {idle_bg} !important;
    color: {idle_fg} !important;
    border-color: {idle_bd} !important;
}}
"""
    if active:
        css += f"""
html body .stApp .st-key-hs_preset_{active} [data-testid="stButton"] button,
html body .stApp .st-key-hs_preset_{active} [data-testid="stButton"] button:hover {{
    background: {on_bg} !important;
    background-color: {on_bg} !important;
    color: {on_fg} !important;
    -webkit-text-fill-color: {on_fg} !important;
    border: 1px solid {on_bd} !important;
    box-shadow: {glow} !important;
    font-weight: 800 !important;
}}
html body .stApp .st-key-hs_preset_{active} [data-testid="stButton"] button *,
html body .stApp .st-key-hs_preset_{active} [data-testid="stButton"] button:hover * {{
    background: transparent !important;
    background-color: transparent !important;
    color: {on_fg} !important;
    -webkit-text-fill-color: {on_fg} !important;
    font-weight: 800 !important;
}}
"""
    return css


def _hub_sec(title, color, sub=""):
    small = f"<small>{sub}</small>" if sub else ""
    st.markdown(
        f'<div class="hub-sec lg" style="--sc:{color}">{title}{small}</div>',
        unsafe_allow_html=True)


def render_hybrid_screener() -> None:
    """Filters + results. Call from the Hybrid Screener tab."""
    _ensure_defaults()

    _hub_sec("1 · Presets", "#C8F542", "jump to a named screen")
    with st.container(border=True, key="hs_presets_box"):
        _preset_btns = [
            ("thatbiz", "✨ 3 Magic Rules",
             "The three questions: can it raise prices without losing customers? "
             "Does it own something hard to copy? Does it NOT owe a mountain of "
             "debt? Pricing power + moat + fortress (low leverage). Min $1B, "
             "banks/REITs scored down. Confirmed on the nightly dump: low D/E "
             "was the only 21-day edge; high debt is the quiet killer."),
            ("clean", "📐 Clean Setup", "Trend + flag + RSI band. Strongest preset in the suite."),
            ("felix", "🎩 Felix", "ROIC, moat, cash, Piotroski, P/E ≤ 50."),
            ("squeeze", "🎯 Short Squeeze", "High short interest + quality + above MA50."),
            ("lowpos", "📉 Low Price Position", "Range low + OE Yield + ROIC."),
            ("volume", "⚡ Magic Volume", "OBV / PCV surge with MACD confirmation."),
            ("breakout", "🚀 Breakout Setup", "Tight coil at range low, ready to break."),
            ("insider", "🕵️ Insider Buying", "Accumulation footprints in quiet ranges."),
            ("ipo", "🆕 Just IPO'd",
             "Names whose first print in the nightly dump is within 90 days. "
             "Proxy for a recent IPO — the scan keeps ~1 year of prices, so a "
             "short tape usually means the name just started trading. Newest first."),
            ("best_eps", "📈 Best EPS",
             "Highest analyst forward EPS on the nightly dump. Table shows "
             "Ticker, Sector, Health/Piotroski, Clean Setup, POC, and distance "
             "to the POC. No live Yahoo fetch — dump only."),
        ]
        _active_preset = str(st.session_state.get(_k("active_preset")) or "")
        if _active_preset not in {key for key, _label, _help in _preset_btns}:
            _active_preset = ""
        st.markdown(f"<style>{_preset_highlight_css(_active_preset)}</style>",
                    unsafe_allow_html=True)
        for group in (_preset_btns[:5], _preset_btns[5:]):
            presets = st.columns(len(group))
            for col, (key, label, help_) in zip(presets, group):
                _on = _active_preset == key
                if col.button(label, width="stretch", key=_k(f"preset_{key}"),
                              help=help_, type="primary" if _on else "secondary"):
                    _apply_preset(key)

    _hub_sec("2 · Filters", "#7FD4FF", "narrow the universe")
    with st.container(border=True, key="hs_filters_box"):
        r1 = st.columns([1.2, 1, 1, 1])
        exchange = r1[0].selectbox(
            "Universe", list(EXCHANGES), key=_k("exchange"),
            help="All Stocks = the full nightly dump. S&P / NYSE / NASDAQ use "
                 "the exchange tags written by the scan.")
        max_price = r1[1].slider("Max price ($)", 10, 1000, step=10, key=_k("max_price"))
        min_score = r1[2].slider("Min hybrid score", 0.0, 20.0, step=0.5, key=_k("min_score"))
        top_n = r1[3].slider("Max results", 5, 100, step=5, key=_k("top_n"))

        st.markdown(
            "<div class='mw-sec' style='--sc:#6EE7B7'>Sectors</div>",
            unsafe_allow_html=True)
        _hs_lb, _hs_off, _hs_lbl = _hs_flow_window_picker("hs")
        try:
            _all_secs = _hs_sector_list(datetime.today().strftime("%Y-%m-%d"))
        except Exception:
            _all_secs = ALL_SECTORS[1:]
        _hh1, _hh2 = st.columns([1, 3])
        if _hh1.button("🔥 Use today's hot sectors", key=_k("hot_btn"), width="stretch",
                       help="Replace the sector selection with the sectors that "
                            "received the most money in the last session."):
            try:
                _hot = _hs_hot_sectors(datetime.today().strftime("%Y-%m-%d"),
                                       5, _hs_lb, _hs_off, dump_asof=_hs_dump_key())
                if _hot:
                    st.session_state[_k("sectors_pending")] = _hot
                    st.rerun()
            except Exception as _he:
                st.caption(f"Hot sectors unavailable: {_he}")
        _hs_pending = st.session_state.pop(_k("sectors_pending"), None)
        if _hs_pending:
            st.session_state[_k("sectors")] = _hs_pending
        _hs_now = []
        try:
            _hs_now = _hs_hot_sectors(datetime.today().strftime("%Y-%m-%d"),
                                      5, _hs_lb, _hs_off, dump_asof=_hs_dump_key())
            if _hs_now:
                _hh2.caption(f"🔥 Hottest ({_hs_lbl}): " + " · ".join(_hs_now))
        except Exception:
            pass
        _ms_kw = ({} if _k("sectors") in st.session_state
                  else {"default": _all_secs})
        _picked_secs = st.multiselect(
            "Sectors", _all_secs, key=_k("sectors"), **_ms_kw,
            help="Defaults to every sector. Narrow it to focus the screen — "
                 "use today's hot sectors to start from the names that "
                 "received the most money, then add or remove.")
        sectors_filter = (None if (not _picked_secs or len(_picked_secs) == len(_all_secs))
                          else list(_picked_secs))
        if sectors_filter:
            st.caption(f"🎯 Screening {len(sectors_filter)} of {len(_all_secs)} sectors.")
        with st.expander("🔥 Where the money went in the last session"):
            try:
                _fl = _hs_sector_flow(datetime.today().strftime("%Y-%m-%d"),
                                      _hs_lb, _hs_off, dump_asof=_hs_dump_key())
            except Exception as _fe:
                _fl = pd.DataFrame(); st.caption(f"Sector flow unavailable: {_fe}")
            if _fl is None or _fl.empty:
                st.caption("No sector-flow reading available yet.")
            else:
                st.caption(f"{_hs_lbl} ({_fl.attrs.get('window_start','—')} → "
                           f"{_fl.attrs.get('window_end','—')}) · market "
                           f"{_fl.attrs.get('market_return',0):+.2%} · a sector is "
                           "'hot' when money-weighted return, breadth and turnover "
                           "all lean the same way — not just because one big name ran.")
                _fs = _fl.copy()
                _hot_mark = set(_hs_now) if _hs_now else set(
                    str(s) for s in _fs.Sector.head(5))
                _fs["Hot"] = ["🔥" if str(s) in _hot_mark else "" for s in _fs.Sector]
                _fs_view = (
                    _fs[["Rank", "Hot", "Sector", "Ret", "RS", "Breadth", "VolSurge", "Names"]]
                    .style.format({"Ret": "{:+.2%}", "RS": "{:+.2%}",
                                   "Breadth": "{:.0%}", "VolSurge": "{:.2f}x"})
                    .map(lambda v: _hs_css_sign(v) if isinstance(v, float) else "",
                         subset=["Ret", "RS"]))
                from mw_fortune_table import style_fortune_grid
                st.dataframe(
                    style_fortune_grid(_fs_view),
                    width="content", hide_index=True,
                    column_config={
                        "Rank": st.column_config.Column(help="Order on this money-flow table. 1 received the most."),
                        "Hot": st.column_config.Column(help="🔥 = this sector is in the current money-flow shortlist."),
                        "Sector": st.column_config.Column(help="Sector that received (or lost) money in the window."),
                        "Ret": st.column_config.Column(help="Dollar-weighted sector return — weighted by where the money actually traded, not an equal average."),
                        "RS": st.column_config.Column(help="Sector return minus the market's. Positive = outperforming."),
                        "Breadth": st.column_config.Column(help="Share of names in the sector that rose. Low breadth with a positive return = one stock carrying it."),
                        "VolSurge": st.column_config.Column(help="Median dollar-volume vs its own 63-day average. Above 1 = unusual turnover."),
                        "Names": st.column_config.Column(help="Liquid names in the sector. Sectors under 15 are excluded as too thin to read."),
                    })

        r2 = st.columns([1, 1, 1.2])
        use_range = r2[0].toggle("Tight range", key=_k("range"),
                                 help="Keep names whose high–low spread is under Max range %.")
        range_days = r2[1].slider("Range lookback (days)", 5, 180, step=5, key=_k("range_days"))
        range_pct = r2[2].slider("Max range width (%)", 1.0, 30.0, step=0.5,
                                 key=_k("range_pct"), disabled=not use_range)

        r3 = st.columns([1, 1.4, 1, 1.2])
        use_pe = r3[0].toggle("P/E filter", key=_k("pe_filter"))
        pe_range = r3[1].slider("P/E range", 0, 200, step=1, key=_k("pe_range"),
                                disabled=not use_pe)
        use_rev = r3[2].toggle("Revenue growth", key=_k("rev_filter"))
        rev_min = r3[3].select_slider(
            "Min TTM revenue growth", options=REV_GROWTH_STEPS,
            format_func=lambda x: f"{x}%+", key=_k("rev_min"), disabled=not use_rev)

        r4 = st.columns([1.2, 1.6])
        use_ipo = r4[0].toggle(
            "Recent listings only", key=_k("ipo"),
            help="Keep names whose first dump print is within Max days. "
                 "Stand-in for a recent IPO: the nightly file stores about a "
                 "year of prices, so a short series usually means a new listing. "
                 "Brand-new IPOs with fewer than ~30 sessions may be missing "
                 "until the next scan.")
        ipo_days = r4[1].slider(
            "Max days since first print", 14, 180, step=1,
            key=_k("ipo_days"), disabled=not use_ipo)

    enabled, weights = {}, {}
    _hub_sec("3 · Metric weights", "#6EE7B7", "toggle a factor and set its weight")
    with st.expander("📊 Metric weights", expanded=False):
        st.caption("Toggle a factor and set its weight in the hybrid score (0–5).")
        ma50_mode = st.radio(
            "50-day MA", ["off", "below", "above"], horizontal=True, key=_k("ma50"),
            format_func=lambda x: {
                "off": "No MA50 filter",
                "below": "Below MA50 (pullbacks)",
                "above": "Above MA50 (uptrends)",
            }[x],
            help="Keep names below the 50-day MA (pullbacks), above it "
                 "(uptrends), or skip the filter.")
        for title, keys in _METRIC_GROUPS:
            st.markdown(f"**{title}**")
            for key in keys:
                cfg = METRICS[key]
                a, b = st.columns([1, 2])
                enabled[key] = a.toggle(cfg["label"], key=_k(f"tog_{key}"))
                weights[key] = b.slider(
                    "Weight", 0.0, 5.0, step=0.5, key=_k(f"wt_{key}"),
                    disabled=not enabled[key], label_visibility="collapsed")
                st.caption(cfg["desc"])
    # Expander skipped on a later rerun still needs current toggle values
    for key in METRICS:
        enabled[key] = bool(st.session_state.get(_k(f"tog_{key}"), False))
        weights[key] = float(st.session_state.get(_k(f"wt_{key}"), 0.0) or 0.0)
    ma50_mode = st.session_state.get(_k("ma50"), "below")

    _hub_sec("4 · Catalysts and Filters", "#FFB020")
    _preset_thatbiz = bool(st.session_state.get(_k("gate_thatbiz")))
    with st.container(border=True, key="hs_cat_box"):
        cat_col, ai_col = st.columns([1.35, 1], gap="medium")
        with cat_col:
            st.markdown(
                "<div class='mw-sec' style='--sc:#FFB020'>Catalysts</div>",
                unsafe_allow_html=True)
            use_cat = st.toggle(
                "Add Catalysts to the list and rank by net up/down score",
                key=_k("use_cat"),
                help="Dump-backed tape flags plus news. Ranked by signed score.")
            if use_cat:
                st.markdown(ce.catalyst_legend_html(), unsafe_allow_html=True)
        with ai_col:
            st.markdown(
                "<div class='mw-sec' style='--sc:#6EE7B7'>Filter</div>",
                unsafe_allow_html=True)
            thatbiz = False
            if not _preset_thatbiz:
                thatbiz = st.toggle(
                    "3 Magic Rules",
                    key=_k("thatbiz"),
                    help=getattr(ce, "THATBIZ_HELP",
                                 "Keep companies with pricing power, a hard-to-copy "
                                 "moat, and no mountain of debt. Same dump test as "
                                 "the 3 Magic Rules preset."))
                if thatbiz:
                    st.caption("On — pricing power, hard-to-copy moat, no mountain of debt.")
            safe_ai = st.toggle(
                "SAFE FROM AI",
                key=_k("safe_ai"),
                help=getattr(ce, "SAFE_FROM_AI_HELP",
                             "Hide companies that sell a service AI is replacing."))
            if safe_ai:
                st.caption("On — services AI is replacing stay off this list.")
            shortage = st.toggle(
                "Shortages",
                key=_k("shortage"),
                help=getattr(ce, "SHORTAGE_HELP",
                             "Keep companies in a scarce market."))
            if shortage:
                st.caption("On — only scarce markets stay on this list.")

    extra = []
    if use_cat:
        extra.append("<b style='color:#FFB020;'>Catalysts</b>")
    if thatbiz:
        extra.append("<b style='color:#E8C872;'>3 Magic Rules</b>")
    if safe_ai:
        extra.append("<b style='color:#6EE7B7;'>SAFE FROM AI</b>")
    if shortage:
        extra.append("<b style='color:#E87722;'>Shortages</b>")
    if not extra:
        rank_filters = ""
    elif len(extra) == 1:
        rank_filters = f", with {extra[0]}"
    elif len(extra) == 2:
        rank_filters = f", with {extra[0]} and {extra[1]}"
    else:
        rank_filters = f", with {', '.join(extra[:-1])}, and {extra[-1]}"
    _best_eps = bool(st.session_state.get(_k("best_eps")))
    if _best_eps:
        eng = "forward EPS"
    elif _preset_thatbiz:
        eng = "3 Magic Rules"
    else:
        eng = "hybrid score"
    sec_txt = (f", limited to {len(sectors_filter)} sectors"
               if sectors_filter else "")
    ma_txt = ("" if ma50_mode == "off"
              else f", {ma50_mode} the 50-day MA")
    _score_txt = ("" if _best_eps else f", score ≥ {float(min_score):g}")
    _fq = str(st.session_state.get("mw_look") or "") == "Fortune"
    _rb = "#FFFCF6" if _fq else "#16344f"
    _rl = "#E3D5BE" if _fq else "#3d6a94"
    _ri = "#5C3A1A" if _fq else "#F6F4E9"
    _ra = "#8A6A2F" if _fq else "#F0A6FF"
    st.markdown(
        f"<div style='background:{_rb};border:1px solid {_rl};color:{_ri};"
        f"border-left:4px solid {_ra};padding:10px 14px;margin:4px 0 12px;"
        f"font-size:13.5px;border-radius:8px;'>"
        f"Ranking the top <b>{int(top_n)}</b> by "
        f"<b style='color:{_ra};'>{eng}</b>, "
        f"{exchange}, max ${int(max_price):,}"
        f"{_score_txt}{ma_txt}{sec_txt}{rank_filters}."
        f"</div>",
        unsafe_allow_html=True)

    run = st.button("🚀 Run Screener", type="primary", width="stretch", key=_k("run"))
    if st.session_state.pop(_k("autorun"), False):
        run = True

    if run:
        _sector_label = ("All Sectors" if not sectors_filter else
                         " · ".join(sectors_filter) if len(sectors_filter) <= 3 else
                         f"{len(sectors_filter)} sectors")
        settings = {
            "exchange_key": EXCHANGES[exchange],
            "sectors": sectors_filter,
            "max_price": max_price,
            "min_score": min_score,
            "top_n": top_n,
            "ma50": ma50_mode,
            "use_range": use_range,
            "range_days": range_days,
            "range_pct": range_pct,
            "use_pe": use_pe,
            "pe_range": pe_range,
            "use_rev": use_rev,
            "rev_min": rev_min,
            "use_ipo": use_ipo,
            "ipo_days": ipo_days,
            "thatbiz": bool(st.session_state.get(_k("gate_thatbiz"))),
            "best_eps": _best_eps,
            "enabled": enabled,
            "weights": weights,
        }
        with st.spinner("Screening the nightly dump…"):
            try:
                _all, screened, diag = _run_screen(settings)
            except Exception as exc:
                st.error(str(exc))
                return
        st.session_state["_hs_raw"] = screened
        display = (_format_display(screened, enabled,
                                   show_listing=bool(st.session_state.get(_k("ipo"))),
                                   best_eps=_best_eps)
                   if not screened.empty else screened)
        st.session_state["_hs_display"] = display
        st.session_state["_hs_diag"] = diag
        st.session_state["_hs_sector"] = _sector_label
        st.session_state.pop(_k("inline"), None)

    _raw = st.session_state.get("_hs_raw")
    if _raw is not None:
        display = (_format_display(_raw, enabled,
                                   show_listing=bool(st.session_state.get(_k("ipo"))),
                                   best_eps=_best_eps)
                   if not getattr(_raw, "empty", True) else _raw)
        st.session_state["_hs_display"] = display
    else:
        display = st.session_state.get("_hs_display")
    if safe_ai and display is not None and not getattr(display, "empty", True):
        _n0 = len(display)
        try:
            display = ce.filter_safe_from_ai(display, True)
        except Exception:
            display = st.session_state.get("_hs_display")
        else:
            _dropped = _n0 - len(display)
            if _dropped:
                st.caption(
                    f"SAFE FROM AI hid {_dropped} "
                    f"{'company' if _dropped == 1 else 'companies'} "
                    "whose service AI is replacing.")
        if display is not None and display.empty:
            st.info("SAFE FROM AI hid every name on this list.")
    if thatbiz and display is not None and not getattr(display, "empty", True):
        _n0 = len(display)
        try:
            display = ce.filter_that_business(display, True)
        except Exception:
            pass
        else:
            _tb_dropped = _n0 - len(display)
            if _tb_dropped:
                st.caption(
                    f"3 Magic Rules hid {_tb_dropped} "
                    f"{'company' if _tb_dropped == 1 else 'companies'} "
                    "that fail pricing power, moat, or fortress.")
        if display is not None and display.empty:
            st.info("3 Magic Rules hid every name on this list.")
    if shortage and display is not None and not getattr(display, "empty", True):
        _n0 = len(display)
        try:
            _buckets = ce.shortage_ticker_map()
        except Exception:
            _buckets = {}
        if not _buckets:
            st.caption("Shortages needs the nightly dump's company descriptions. "
                       "Nothing was removed.")
        else:
            try:
                display = ce.filter_shortages(display, True)
            except Exception:
                pass
            else:
                _kept = len(display)
                _hid = _n0 - _kept
                if _kept and _hid:
                    st.caption(
                        f"Shortages kept {_kept} "
                        f"{'company' if _kept == 1 else 'companies'} "
                        f"in scarce markets and hid {_hid}.")
            if display is not None and display.empty:
                st.info("Shortages kept none of the names on this list.")
    if use_cat and display is not None and not getattr(display, "empty", True):
        try:
            with st.spinner("Reading catalyst signals…"):
                display = ce.apply_catalyst_rank(display, True)
        except Exception:
            pass
    if display is not None and not getattr(display, "empty", True):
        display = ce.stamp_rank(display)
        try:
            display = ce.stamp_health_setup(display)
        except Exception:
            pass
    if display is not None:
        _register_for_ignition(display)
    diag = st.session_state.get("_hs_diag") or {}
    if display is None:
        st.info("Pick a preset or set your own weights, then click **Run Screener**.")
        return

    active = diag.get("active") or []
    if _best_eps:
        st.success(
            "**Best EPS** — ranked by analyst forward EPS from the nightly dump "
            "(highest first). POC is the last 15-bar volume-profile point of control.")
    elif active:
        st.success("**Active metrics:** " + " · ".join(METRICS[k]["label"] for k in active if k in METRICS))
    else:
        st.info("No metrics active — sorted by tightest stored range.")
    if diag.get("ipo") is not None and st.session_state.get(_k("ipo")):
        st.caption(
            "Recent listings are ranked by first print in the dump, newest "
            "first. This is a tape-length proxy, not an official IPO calendar."
        )
    if st.session_state.get(_k("gate_thatbiz")):
        st.caption(
            "3 Magic Rules — 1) raise prices without losing customers (pricing "
            "power) · 2) owns something hard to copy (moat) · 3) does **not** "
            "owe a mountain of debt (fortress). Gates: $1B+ market cap, all "
            "three scores above the dump-tested floors, owner earnings not "
            "negative. Banks and REITs are scored as levered; buyback-inflated "
            "D/E is capped so Visa / Mastercard / Colgate still pass."
        )

    m1, m2, m3, m4 = st.columns(4)
    raw = st.session_state.get("_hs_raw")
    m1.metric("Tickers scanned", f"{diag.get('scanned', 0):,}")
    m2.metric("Passed filters", f"{diag.get('passed', 0):,}")
    if raw is not None and not raw.empty and "Score" in raw.columns:
        m3.metric("Avg score", f"{raw['Score'].mean():.2f}")
        m4.metric("Top score", f"{raw['Score'].max():.2f}")
    else:
        m3.metric("Avg score", "—")
        m4.metric("Top score", "—")

    if display is None or display.empty:
        st.warning("No stocks passed. Loosen the score threshold, turn off MA50, or pick another sector.")
        with st.expander("Filter diagnostics", expanded=True):
            st.write(
                f"After price: **{diag.get('price', 0)}** → "
                f"MA50: **{diag.get('ma50', 0)}** → "
                f"score: **{diag.get('score', 0)}** → "
                f"range: **{diag.get('range', 0)}** → "
                f"P/E: **{diag.get('pe', 0)}** → "
                f"revenue: **{diag.get('rev', 0)}** → "
                f"IPO: **{diag.get('ipo', 0)}**"
                + (f" → 3 Magic Rules: **{diag.get('thatbiz', 0)}**"
                   if st.session_state.get(_k("gate_thatbiz")) else "")
            )
        return

    label = st.session_state.get("_hs_sector", "All Sectors")
    _hub_sec(f"5 · Top {len(display)}", "#F0A6FF", label)
    st.caption("Click a ticker above, or a row in the table below, to open the "
               "chart, cards, and company profile under the list — same display "
               "as TOP20, Apex, and ShakeOut. That also saves it to your watchlist.")

    tickers = list(display["Ticker"]) if "Ticker" in display.columns else []
    if tickers:
        cols = st.columns(min(10, len(tickers)))
        for i, tk in enumerate(tickers):
            with cols[i % len(cols)]:
                sel = st.session_state.get(_k("inline")) == tk
                if st.button(tk, key=f"hs_tk_{tk}_{i}", width="stretch",
                             type="primary" if sel else "secondary"):
                    st.session_state[_k("inline")] = tk
                    st.session_state["lk_tk"] = tk
                    st.session_state["wl_source"] = "Hybrid Screener"
                    try:
                        _pxsrc = st.session_state.get("_hs_raw")
                        if _pxsrc is not None and "Ticker" in getattr(_pxsrc, "columns", []):
                            px = float(_pxsrc.loc[_pxsrc["Ticker"] == tk, "Price"].iloc[0])
                        else:
                            px = float(display.loc[display["Ticker"] == tk, "Price"].iloc[0])
                    except Exception:
                        px = float("nan")
                    _hs_row = display.loc[display["Ticker"] == tk].iloc[0]
                    try:
                        _pxsrc = st.session_state.get("_hs_raw")
                        if _pxsrc is not None and "Ticker" in getattr(_pxsrc, "columns", []):
                            _hit = _pxsrc.loc[_pxsrc["Ticker"] == tk]
                            if not _hit.empty:
                                _hs_row = _hit.iloc[0]
                    except Exception:
                        pass
                    if ce.watchlist_add(tk, px, source="Hybrid Screener",
                                        scan=ce.watchlist_scan_snapshot(_hs_row),
                                        settings=ce.watchlist_settings_from_state(
                                            "Hybrid Screener", st.session_state)):
                        try:
                            st.toast(f"⭐ {tk} saved from Hybrid Screener")
                        except Exception:
                            pass

    if _best_eps:
        order = [c for c in [
            "#", "Ticker", "Sector", "Shortage",
            getattr(ce, "HEALTH_COL", "Health/Piotroski"),
            getattr(ce, "SETUP_COL", "Clean Setup"),
            "POC", "ToPOC%", "Forward EPS", "Price",
        ] if c in display.columns]
    else:
        order = [c for c in [
            "#", "Ticker", "Sector", "Shortage",
            getattr(ce, "HEALTH_COL", "Health/Piotroski"),
            getattr(ce, "SETUP_COL", "Clean Setup"),
            "Price",
            "Pricing power", "Gross Margin", "ROIC",
            "D/E", "Current ratio", "OE Yield", "ROIC Trend",
            "RevenueGrowth", "EarningsGrowth",
            getattr(ce, "CAT_UP_COL", "▲ Up"), getattr(ce, "EARN_COL", "Earnings"),
            "First print", "Days listed",
            "MarketCap", "P/E",
            "OwnerEarnings", "MA50", "RangeHigh", "RangeLow", "RangePos",
            "MFI_Signal", "Short % Float", "Days to Cover",
            "Div Yield", "Div Rate",
        ] if c in display.columns]
    _cat_cfg = {
        "#": st.column_config.NumberColumn(
            "#", width="small", format="%d",
            help="Scan rank. 1 is first on this list. Click the header to sort."),
    }
    _help_fn = getattr(ce, "scan_col_help", None)
    if callable(_help_fn):
        for _col in display.columns:
            tip = _help_fn(_col)
            if tip and _col not in _cat_cfg:
                _cat_cfg[_col] = st.column_config.Column(help=tip)
    _up = getattr(ce, "CAT_UP_COL", "▲ Up")
    _earn = getattr(ce, "EARN_COL", "Earnings")
    if "Pricing power" in display.columns:
        _cat_cfg["Pricing power"] = st.column_config.Column(
            "Pricing power", width="small",
            help="Can it raise prices without losing customers? Habit, necessity, no substitute.")
    if "ROIC" in display.columns:
        _cat_cfg["ROIC"] = st.column_config.Column(
            help="Return on invested capital. 15%+ is a durable moat.")
    if "OE Yield" in display.columns:
        _cat_cfg["OE Yield"] = st.column_config.Column(
            help="Owner-earnings yield — cash generated relative to price. 4%+ is solid.")
    if "ROIC Trend" in display.columns:
        _cat_cfg["ROIC Trend"] = st.column_config.Column(
            help="Year-over-year change in ROIC. Positive = the moat is widening.")
    if "Gross Margin" in display.columns:
        _cat_cfg["Gross Margin"] = st.column_config.Column(
            help="Gross profit ÷ revenue. 60%+ is pricing power.")
    if "RevenueGrowth" in display.columns:
        _cat_cfg["RevenueGrowth"] = st.column_config.Column(
            "Rev Growth",
            help="Year-over-year revenue growth.")
    if "EarningsGrowth" in display.columns:
        _cat_cfg["EarningsGrowth"] = st.column_config.Column(
            "Earn Growth",
            help="Year-over-year earnings growth.")
    _hs_help = getattr(ce, "HEALTH_SETUP_HELP", {}) or {}
    _hcol = getattr(ce, "HEALTH_COL", "Health/Piotroski")
    _scol = getattr(ce, "SETUP_COL", "Clean Setup")
    if _hcol in display.columns:
        _cat_cfg[_hcol] = st.column_config.Column(
            help=_hs_help.get(_hcol) or (
                "Financial Health bar (gross margin, ROIC, ROE/ROA, D/E, "
                "current ratio) plus Piotroski 9-point score. Green Strong, "
                "amber OK, red Weak."))
    if _scol in display.columns:
        _cat_cfg[_scol] = st.column_config.Column(
            help=_hs_help.get(_scol) or (
                "Clean Setup trend from the nightly dump — same bull / bear / "
                "mixed as the overlay (multi-factor trend vote)."))
    if "D/E" in display.columns:
        _cat_cfg["D/E"] = st.column_config.Column(
            help="Debt / equity from the dump. Lower is a stronger fortress.")
    if "Current ratio" in display.columns:
        _cat_cfg["Current ratio"] = st.column_config.Column(
            help="Current assets ÷ current liabilities. Above 1.0 covers near-term bills.")
    if "First print" in display.columns:
        _cat_cfg["First print"] = st.column_config.Column(
            help="First date this name appears on the nightly tape.")
    if "Days listed" in display.columns:
        _cat_cfg["Days listed"] = st.column_config.Column(
            help="Sessions on the tape since the first print. Proxy for a recent IPO.")
    if _up in display.columns:
        _cat_cfg[_up] = st.column_config.Column(
            _up, width="medium",
            help="Catalyst names on this name. Hover the icons in the Catalysts box for what each one means.")
    if _earn in display.columns:
        _cat_cfg[_earn] = st.column_config.Column(
            help=_hs_help.get(_earn) or (
                "Days until the next earnings print, Eastern US calendar. "
                "Green is clear, amber inside 21 days, red inside a week."))
    from mw_fortune_table import style_fortune_grid
    try:
        if "Score" in display.columns:
            styled = display.style.map(_color_score, subset=["Score"])
        else:
            styled = display.style
        styled = ce.style_health_setup(styled)
        getattr(ce, "render_scan_col_help_strip", lambda *_: None)(st, order or list(display.columns))
        _tsel = st.dataframe(
                style_fortune_grid(styled), width="content", height=560, column_order=order or None,
                hide_index=True, on_select="rerun", selection_mode="single-row",
                key=_k("chart_table"),
                column_config=_cat_cfg if _cat_cfg else None)
    except Exception:
        getattr(ce, "render_scan_col_help_strip", lambda *_: None)(st, order or list(display.columns))
        _tsel = st.dataframe(
            style_fortune_grid(display), width="content", height=560, column_order=order or None,
            hide_index=True, on_select="rerun", selection_mode="single-row",
            key=_k("chart_table"),
            column_config=_cat_cfg if _cat_cfg else None)

    # Clicking a row in the table above is the same "select to add" gesture
    # the other scanner tabs use — tag it to the watchlist and hand it to
    # Stock Lookup, same as clicking one of the ticker buttons does.
    _trows = (_tsel.selection.rows if _tsel and getattr(_tsel, "selection", None) else [])
    if _trows and "Ticker" in display.columns:
        _ttk = str(display.iloc[_trows[0]]["Ticker"])
        if st.session_state.get(_k("chart_handled")) != _ttk:
            st.session_state[_k("chart_handled")] = _ttk
            st.session_state[_k("inline")] = _ttk
            st.session_state["lk_tk"] = _ttk
            st.session_state["wl_source"] = "Hybrid Screener"
            try:
                _pxsrc = st.session_state.get("_hs_raw")
                if _pxsrc is not None and "Ticker" in getattr(_pxsrc, "columns", []):
                    _tpx = float(_pxsrc.loc[_pxsrc["Ticker"] == _ttk, "Price"].iloc[0])
                else:
                    _tpx = float(display.loc[display["Ticker"] == _ttk, "Price"].iloc[0])
            except Exception:
                _tpx = float("nan")
            _hs_row = display.iloc[_trows[0]]
            try:
                _pxsrc = st.session_state.get("_hs_raw")
                if _pxsrc is not None and "Ticker" in getattr(_pxsrc, "columns", []):
                    _hit = _pxsrc.loc[_pxsrc["Ticker"] == _ttk]
                    if not _hit.empty:
                        _hs_row = _hit.iloc[0]
            except Exception:
                pass
            if ce.watchlist_add(_ttk, _tpx, source="Hybrid Screener",
                                scan=ce.watchlist_scan_snapshot(_hs_row),
                                settings=ce.watchlist_settings_from_state(
                                    "Hybrid Screener", st.session_state)):
                try:
                    st.toast(f"⭐ {_ttk} saved from Hybrid Screener")
                except Exception:
                    pass
            st.rerun()

    st.download_button(
        "⬇️ Download CSV",
        data=_to_csv(display),
        file_name=f"hybrid_screener_{datetime.today().strftime('%Y%m%d')}.csv",
        mime="text/csv",
        width="stretch",
        key=_k("dl_csv"),
    )
