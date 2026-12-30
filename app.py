"""
💰 MONEY MAKER — the Global Flow Cascade map.

Standalone Streamlit app. Money propagates through the world's assets like
weather fronts: fast frictionless nodes first, slow heavy ones last. This app
tracks the pressure system (global liquidity), the sentinels (24/7 early-
warning assets), the cascade graph (empirical storm tracks between ~50 global
nodes), and the forced-flow calendar (scheduled, mechanical money movement).

Run:  streamlit run app.py
First load downloads ~3 years of daily data for ~50 tickers (1-2 min), then
caches to data/history.parquet.
"""
from __future__ import annotations
import os
import re
os.environ.setdefault("YF_DISABLE_CURL_CFFI", "1")   # curl_cffi segfault guard

import importlib.util
import sys


_LOCAL_MOD_MTIME = {}


def _load_local_mod(name: str):
    """Load a sibling .py from disk, even inside the frozen desktop EXE.

    PyInstaller bakes hiddenimports into the EXE. Copying a newer
    cascade_engine.py next to app.py does nothing unless we bind the
    file ourselves — otherwise the EXE keeps the old ENGINE_VERSION.

    On the website the same file is reused until its timestamp changes.
    Reloading it on every click wiped the in-memory dump cache.
    """
    here = os.path.dirname(os.path.abspath(__file__))
    path = os.path.join(here, f"{name}.py")
    frozen = bool(getattr(sys, "frozen", False))
    if os.path.isfile(path):
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            mtime = None
        cached = sys.modules.get(name)
        if (not frozen and cached is not None and mtime is not None
                and _LOCAL_MOD_MTIME.get(name) == mtime):
            return cached
        spec = importlib.util.spec_from_file_location(name, path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
        if mtime is not None:
            _LOCAL_MOD_MTIME[name] = mtime
        return mod
    return importlib.import_module(name)


import numpy as np
import pandas as pd
import streamlit as st
from datetime import datetime, timedelta, timezone

import html as _html
_load_local_mod("mw_paths")
try:
    _load_local_mod("mw_log")
    from mw_log import setup_logging, log_exc
    setup_logging()
except Exception:
    def log_exc(where, exc):
        pass
try:
    _load_local_mod("mw_secrets")
except Exception:
    pass
try:
    _load_local_mod("mw_yf")
except Exception:
    pass
try:
    _load_local_mod("storm_watch_engine")
except Exception:
    pass
ce = _load_local_mod("cascade_engine")
try:
    pfut = _load_local_mod("poc_future")
    _POC_ERR = None
except Exception as _pe:            # scoped to its own tab, never st.stop()
    pfut, _POC_ERR = None, _pe


def _esc(s) -> str:
    """Escape untrusted text before it goes into unsafe_allow_html.

    Company names, sectors and headline text come from Yahoo — we do not
    control them. A shortName containing markup would break the layout at
    best and inject at worst on a public Cloud URL.
    """
    return _html.escape("" if s is None else str(s), quote=True)


def _md_html(html: str) -> None:
    """Render an HTML card without Streamlit's markdown parser.

    A price like `$10.05` is enough for that parser to enter LaTeX mode;
    everything after the dollar (the metric chips) then prints as raw
    markup. `st.html` skips markdown. The `&#36;` fallback covers older
    Streamlit builds.
    """
    if hasattr(st, "html"):
        st.html(html)
    else:
        st.markdown(html.replace("$", "&#36;"), unsafe_allow_html=True)


def _embed_html(html: str, height: int = 0, scrolling: bool = False) -> None:
    """Embed HTML without putting it in the iframe URL.

    st.iframe(src=...) turns a document into a data: URI, and Streamlit
    Cloud answers 414 Request-URI Too Large. srcdoc keeps the markup in
    the iframe body. The old components.v1.html path is only for builds
    that do not accept srcdoc yet.
    """
    h = max(int(height or 0), 1)
    iframe = getattr(st, "iframe", None)
    if callable(iframe):
        try:
            iframe(srcdoc=html, height=h, scrolling=bool(scrolling))
            return
        except TypeError:
            pass
    try:
        import streamlit.components.v1 as _stc
        _stc.html(html, height=h, scrolling=bool(scrolling))
        return
    except Exception:
        pass
    st.warning("This Streamlit build cannot embed HTML.")

try:
    af = _load_local_mod("apex_flow")
    _APEX_ERR = ""
except Exception as _e:                       # tab shows the fix, app still runs
    af, _APEX_ERR = None, str(_e)

try:
    hs = _load_local_mod("hybrid_screener")
    _HS_ERR = None
except Exception as _he:
    hs, _HS_ERR = None, _he

# Elections loads only when Advanced is on and that tab is open.
elscan = None
_EL_ERR = None

try:
    uvscan = _load_local_mod("value_scan")
    _UV_ERR = None
except Exception as _uve:
    uvscan, _UV_ERR = None, _uve

try:
    _sw = _load_local_mod("storm_watch_tab")
    render_storm_watch_tab = _sw.render_storm_watch_tab
    _SW_ERR = None
except Exception as _swe:
    render_storm_watch_tab, _SW_ERR = None, _swe

try:
    _ig = _load_local_mod("ignition_scanner")
    render_ignition_scanner_tab = _ig.render_ignition_scanner_tab
    render_catalyst_signals = getattr(_ig, "render_catalyst_signals", None)
    _IG_ERR = None
except Exception as _ige:
    render_ignition_scanner_tab = None
    render_catalyst_signals = None
    _IG_ERR = _ige

# Crypto Copycat loads only when Advanced is on and that tab is open.
render_crypto_copycat_tab = None
_CC_ERR = None

try:
    _dc = _load_local_mod("dividend_calendar")
    render_dividend_calendar_tab = _dc.render_dividend_calendar_tab
    _DC_ERR = None
except Exception as _dce:
    render_dividend_calendar_tab, _DC_ERR = None, _dce

try:
    _ch = _load_local_mod("charts_tab")
    render_charts_tab = _ch.render_charts_tab
    _CH_ERR = None
except Exception as _che:
    render_charts_tab, _CH_ERR = None, _che

REQUIRED_ENGINE = "2.51"
st.set_page_config(page_title="Money Maker", page_icon="💰", layout="wide")
_engine_v = getattr(ce, "ENGINE_VERSION", "pre-2.6")
if _engine_v != REQUIRED_ENGINE:
    st.error(f"⚠️ **Version mismatch** — this app.py needs cascade_engine.py "
             f"v{REQUIRED_ENGINE}, but the deployed engine is **{_engine_v}**. "
             "This is exactly what causes errors like *'module cascade_engine "
             "has no attribute felix_scan'*. Fix: push **both** app.py AND "
             "cascade_engine.py from the same moneyweather.zip to the repo, "
             "then reboot the app.")
    st.stop()

# ── Look ─────────────────────────────────────────────────────────────
# Neon Dream is the glass HUD. Each browser keeps its own choice in a
# cookie, so two people on the same app do not overwrite each other.
_LOOK_OPTIONS = ("Neon Dream", "Private Bank", "Fortune")
_LOOK_ALIAS = {
    "Current": "Neon Dream",
    "Observatory": "Neon Dream",
    "Research Note": "Neon Dream",
}


def _canon_look(name: str) -> str:
    name = _LOOK_ALIAS.get(str(name or "").strip(), str(name or "").strip())
    return name if name in _LOOK_OPTIONS else ""


def _cookie_look() -> str:
    try:
        cookies = getattr(st, "context", None)
        raw = ""
        if cookies is not None:
            jar = getattr(cookies, "cookies", {}) or {}
            raw = jar.get("mw_look", "") if hasattr(jar, "get") else ""
        return _canon_look(raw)
    except Exception:
        return ""


if _canon_look(st.session_state.get("mw_look")):
    if st.session_state.get("mw_look") not in _LOOK_OPTIONS:
        st.session_state["mw_look"] = _canon_look(st.session_state.get("mw_look"))
elif _cookie_look():
    st.session_state["mw_look"] = _cookie_look()
else:
    st.session_state["mw_look"] = "Neon Dream"


def _look_name() -> str:
    return _canon_look(st.session_state.get("mw_look")) or "Neon Dream"


def _money_green_css() -> str:
    """Money-green slider thumb, the selected radio dot, and sector chips.

    Streamlit Cloud's widgets no longer use the old baseweb test ids, so
    both shapes are covered. The number sitting on the slider stays clear.
    The filled track is a live linear-gradient, so the paint script rebuilds
    that gradient in money green. This block covers the thumb.
    """
    return """
.stApp [data-testid="stSlider"] [role="slider"],
.stApp [data-baseweb="slider"] [role="slider"],
.stApp [data-testid="stSlider"] div:has(> [data-testid="stSliderThumbValue"]) {
    background: #3fbf7f !important;
    background-color: #3fbf7f !important;
    border-color: #2E7D4F !important;
}
.stApp [data-testid="stSlider"] [role="slider"] > div,
.stApp [data-testid="stSliderThumbValue"],
.stApp [data-testid="stSliderThumbValue"] *,
.stApp [data-testid="stSliderTickBar"],
.stApp [data-testid="stSliderTickBar"] * {
    background: transparent !important;
    background-color: transparent !important;
    box-shadow: none !important;
}
.stApp [data-testid="stRadio"] label:has(input:checked) > div:first-child,
.stApp label[data-testid="stRadioOption"]:has(input:checked) > div > div:first-child {
    background: #3fbf7f !important;
    background-color: #3fbf7f !important;
    border-color: #2E7D4F !important;
}
.stApp [data-testid="stMultiSelect"] [data-baseweb="tag"],
.stApp [data-testid="stMultiSelect"] [data-baseweb="tag"] span,
.stApp [data-testid="stMultiSelectTagsContainer"] > span > span {
    background: #3fbf7f !important;
    background-color: #3fbf7f !important;
    border-color: #2E7D4F !important;
}
.stApp [data-testid="stCheckbox"] label:has(input[role="switch"]:checked) > div:nth-child(2),
.stApp [data-testid="stToggle"] label:has(input:checked) > div:nth-child(2) {
    background: #3fbf7f !important;
    background-color: #3fbf7f !important;
}
.stApp [data-testid="stCheckbox"] label:has(input[role="switch"]:checked) > div:nth-child(2) > div,
.stApp [data-testid="stToggle"] label:has(input:checked) > div:nth-child(2) > div {
    background: #F6F4E9 !important;
    background-color: #F6F4E9 !important;
}
"""


def _look_extra_css(name: str, f: dict, serif: str) -> str:
    """Theme-only fixes that should not touch the other looks."""
    if name == "Fortune":
        extra = f"""
.js-plotly-plot .rangeslider-container .bg,
.js-plotly-plot .rangeselector rect {{
    fill: {f['card']} !important;
}}
.js-plotly-plot .xgrid, .js-plotly-plot .ygrid,
.js-plotly-plot .zerolinelayer line {{ stroke: #C6A15B !important; }}
.modebar,
[data-baseweb="popover"],
[data-baseweb="menu"], [data-testid="stHeader"],
.t20-title, .t20-head, .t20-box, .dc-badge, .dc-day {{
    background: {f['card']} !important;
    color: {f['text']} !important;
}}
[style*="122540" i], [style*="0c1829" i], [style*="081325" i],
[style*="16344f" i], [style*="1e3a5f" i], [style*="1d2b40" i],
[style*="0a1624" i], [style*="122a42" i], [style*="12233c" i],
[style*="1e2d45" i], [style*="0d1e33" i], [style*="07111f" i],
[style*="06101c" i], [style*="0a1828" i] {{
    background: {f['pill']} !important;
    background-color: {f['pill']} !important;
    color: {f['text']} !important;
}}
.stApp p, .stApp li, .stApp label, .stApp span,
[data-testid="stMarkdownContainer"] p,
[data-testid="stMarkdownContainer"] li,
[data-testid="stMarkdownContainer"] span,
[data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] *,
[data-testid="stWidgetLabel"], [data-testid="stWidgetLabel"] * {{
    color: {f['text']} !important;
}}
.stApp h1, .stApp h2, .stApp h3, .stApp h4,
.mw-mast-name, .hub-title, .hub-sec, .hub-title-pop, .mw-menu-title,
[data-testid="stWidgetLabel"] p {{
    color: {f['head']} !important;
}}
[data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] * {{
    color: {f['muted']} !important;
}}
[data-baseweb="tooltip"], [data-baseweb="tooltip"] *,
[data-baseweb="popover"], [data-baseweb="popover"] *,
[data-baseweb="menu"], [data-baseweb="menu"] * {{
    background: {f['card']} !important;
    color: {f['text']} !important;
}}
[data-baseweb="popover"],
[data-baseweb="menu"],
[role="listbox"],
.st-key-lk_hits_box {{
    border: 1px solid {f['accent']} !important;
    box-shadow: 0 10px 28px rgba(92, 58, 26, 0.14) !important;
    background: {f['card']} !important;
}}
.st-key-lk_hits_box [data-testid="stButton"] button {{
    background: {f['card']} !important;
    color: {f['text']} !important;
    border: 1px solid {f['line']} !important;
}}
.st-key-lk_hits_box [data-testid="stButton"] button:hover {{
    background: {f['pill']} !important;
    color: {f['head']} !important;
    border-color: {f['accent']} !important;
}}
[data-testid="stDataFrame"],
[data-testid="stDataEditor"] {{
    border-color: {f['line']} !important;
    outline-color: {f['line']} !important;
    box-shadow: none !important;
}}
[data-testid="stFileUploader"],
[data-testid="stFileUploader"] section,
[data-testid="stFileUploaderDropzone"] {{
    background: {f['card']} !important;
    background-color: {f['card']} !important;
    color: {f['text']} !important;
    border: 1px dashed {f['accent']} !important;
    box-shadow: none !important;
}}
[data-testid="stFileUploader"] section span,
[data-testid="stFileUploader"] section small,
[data-testid="stFileUploader"] section p,
[data-testid="stFileUploader"] section div {{
    color: {f['head']} !important;
    -webkit-text-fill-color: {f['head']} !important;
    background: transparent !important;
    background-color: transparent !important;
}}
.stApp [data-testid="stFileUploader"] button,
.stApp [data-testid="stFileUploader"] button[data-testid="stBaseButton-secondary"] {{
    background: {f['accent']} !important;
    background-color: {f['accent']} !important;
    color: #1C1915 !important;
    -webkit-text-fill-color: #1C1915 !important;
    border: 1px solid #8C6A32 !important;
    box-shadow: none !important;
}}
.stApp [data-testid="stFileUploader"] button * {{
    color: #1C1915 !important;
    -webkit-text-fill-color: #1C1915 !important;
    background: transparent !important;
    background-color: transparent !important;
}}
[data-baseweb="tag"], [data-baseweb="tag"] *,
.hub-title, .hub-sec, .hub-title-pop, .mw-menu-title, .t20-title, .t20-head, .t20-box,
div[data-testid="stExpander"], div[data-testid="stAlert"],
div[data-testid="stVerticalBlockBorderWrapper"] {{
    background: {f['card']} !important;
    background-color: {f['card']} !important;
    color: {f['head']} !important;
    border-color: {f['accent']} !important;
}}
div[data-testid="stSegmentedControl"],
div[data-testid="stSegmentedControl"] [data-baseweb="button-group"],
.st-key-mw_nav [data-baseweb="button-group"],
.st-key-mw_main [data-baseweb="button-group"],
.st-key-mw_hub [data-baseweb="button-group"],
.st-key-mw_map [data-baseweb="button-group"],
.st-key-dc_view [data-baseweb="button-group"],
.st-key-cc_view [data-baseweb="button-group"],
.st-key-mw_look_bar [data-baseweb="button-group"] {{
    background: {f['bg']} !important;
    background-color: {f['bg']} !important;
}}
.st-key-mw_nav [data-baseweb="button-group"] > button:not([data-testid="stBaseButton-segmented_controlActive"]):not([kind="segmented_controlActive"]):not([aria-checked="true"]):not([aria-pressed="true"]):not([data-selected]),
.st-key-mw_nav [data-baseweb="button-group"] > button:not([data-testid="stBaseButton-segmented_controlActive"]):not([kind="segmented_controlActive"]):not([aria-checked="true"]):not([aria-pressed="true"]):not([data-selected]) *,
.st-key-mw_main [data-baseweb="button-group"] > button:not([data-testid="stBaseButton-segmented_controlActive"]):not([kind="segmented_controlActive"]):not([aria-checked="true"]):not([aria-pressed="true"]):not([data-selected]),
.st-key-mw_main [data-baseweb="button-group"] > button:not([data-testid="stBaseButton-segmented_controlActive"]):not([kind="segmented_controlActive"]):not([aria-checked="true"]):not([aria-pressed="true"]):not([data-selected]) *,
.st-key-mw_hub [data-baseweb="button-group"] > button:not([data-testid="stBaseButton-segmented_controlActive"]):not([kind="segmented_controlActive"]):not([aria-checked="true"]):not([aria-pressed="true"]):not([data-selected]),
.st-key-mw_hub [data-baseweb="button-group"] > button:not([data-testid="stBaseButton-segmented_controlActive"]):not([kind="segmented_controlActive"]):not([aria-checked="true"]):not([aria-pressed="true"]):not([data-selected]) *,
.st-key-mw_map [data-baseweb="button-group"] > button:not([data-testid="stBaseButton-segmented_controlActive"]):not([kind="segmented_controlActive"]):not([aria-checked="true"]):not([aria-pressed="true"]):not([data-selected]),
.st-key-mw_map [data-baseweb="button-group"] > button:not([data-testid="stBaseButton-segmented_controlActive"]):not([kind="segmented_controlActive"]):not([aria-checked="true"]):not([aria-pressed="true"]):not([data-selected]) *,
.st-key-dc_view [data-baseweb="button-group"] > button:not([data-testid="stBaseButton-segmented_controlActive"]):not([kind="segmented_controlActive"]):not([aria-checked="true"]):not([aria-pressed="true"]):not([data-selected]),
.st-key-dc_view [data-baseweb="button-group"] > button:not([data-testid="stBaseButton-segmented_controlActive"]):not([kind="segmented_controlActive"]):not([aria-checked="true"]):not([aria-pressed="true"]):not([data-selected]) *,
.st-key-cc_view [data-baseweb="button-group"] > button:not([data-testid="stBaseButton-segmented_controlActive"]):not([kind="segmented_controlActive"]):not([aria-checked="true"]):not([aria-pressed="true"]):not([data-selected]),
.st-key-cc_view [data-baseweb="button-group"] > button:not([data-testid="stBaseButton-segmented_controlActive"]):not([kind="segmented_controlActive"]):not([aria-checked="true"]):not([aria-pressed="true"]):not([data-selected]) *,
.st-key-mw_look_bar [data-baseweb="button-group"] > button:not([data-testid="stBaseButton-segmented_controlActive"]):not([kind="segmented_controlActive"]):not([aria-checked="true"]):not([aria-pressed="true"]):not([data-selected]),
.st-key-mw_look_bar [data-baseweb="button-group"] > button:not([data-testid="stBaseButton-segmented_controlActive"]):not([kind="segmented_controlActive"]):not([aria-checked="true"]):not([aria-pressed="true"]):not([data-selected]) *,
div[data-testid="stSegmentedControl"] button:not([data-testid="stBaseButton-segmented_controlActive"]):not([kind="segmented_controlActive"]):not([aria-checked="true"]):not([aria-pressed="true"]):not([data-selected]),
div[data-testid="stSegmentedControl"] button:not([data-testid="stBaseButton-segmented_controlActive"]):not([kind="segmented_controlActive"]):not([aria-checked="true"]):not([aria-pressed="true"]):not([data-selected]) *,
div[data-testid="stButtonGroup"] button:not([data-testid="stBaseButton-segmented_controlActive"]):not([kind="segmented_controlActive"]):not([aria-checked="true"]):not([aria-pressed="true"]):not([data-selected]),
div[data-testid="stButtonGroup"] button:not([data-testid="stBaseButton-segmented_controlActive"]):not([kind="segmented_controlActive"]):not([aria-checked="true"]):not([aria-pressed="true"]):not([data-selected]) * {{
    background: {f['bg']} !important;
    background-color: {f['bg']} !important;
    color: {f['head']} !important;
    border: 1px solid transparent !important;
    box-shadow: none !important;
    font-family: {serif} !important;
}}
.st-key-mw_nav [data-baseweb="button-group"] > button[data-testid="stBaseButton-segmented_controlActive"],
.st-key-mw_main [data-baseweb="button-group"] > button[data-testid="stBaseButton-segmented_controlActive"],
.st-key-mw_hub [data-baseweb="button-group"] > button[data-testid="stBaseButton-segmented_controlActive"],
.st-key-mw_map [data-baseweb="button-group"] > button[data-testid="stBaseButton-segmented_controlActive"],
.st-key-dc_view [data-baseweb="button-group"] > button[data-testid="stBaseButton-segmented_controlActive"],
.st-key-cc_view [data-baseweb="button-group"] > button[data-testid="stBaseButton-segmented_controlActive"],
.st-key-mw_look_bar [data-baseweb="button-group"] > button[data-testid="stBaseButton-segmented_controlActive"],
div[data-testid="stSegmentedControl"] button[data-testid="stBaseButton-segmented_controlActive"] {{
    background: #C6A15B !important;
    background-color: #C6A15B !important;
    color: #1C1915 !important;
    border: 1px solid #C6A15B !important;
    box-shadow: none !important;
}}
div[data-testid="stMultiSelect"] [data-baseweb="tag"] {{
    background: #3fbf7f !important;
    background-color: #3fbf7f !important;
    color: #143028 !important;
    border-color: #2E7D4F !important;
}}
.stApp button[data-testid="stBaseButton-segmented_control"],
.stApp button[kind="segmented_control"],
.stApp button[data-testid="stBaseButton-segmented_control"] *,
.stApp button[kind="segmented_control"] * {{
    background: #F6F1E7 !important;
    background-color: #F6F1E7 !important;
    color: #2C2416 !important;
    border-color: transparent !important;
    box-shadow: none !important;
}}
.stApp button[data-testid="stBaseButton-segmented_controlActive"] {{
    background: #C6A15B !important;
    background-color: #C6A15B !important;
    color: #1C1915 !important;
    border: 1px solid #C6A15B !important;
    box-shadow: none !important;
}}
.stApp button[data-testid="stBaseButton-segmented_controlActive"] * {{
    background: transparent !important;
    background-color: transparent !important;
    color: #1C1915 !important;
    -webkit-text-fill-color: #1C1915 !important;
}}
.stApp .st-key-mw_nav [data-baseweb="button-group"] button[data-testid="stBaseButton-segmented_controlActive"],
.stApp .st-key-mw_main [data-baseweb="button-group"] button[data-testid="stBaseButton-segmented_controlActive"] {{
    background: #C6A15B !important;
    background-color: #C6A15B !important;
    color: #1C1915 !important;
    -webkit-text-fill-color: #1C1915 !important;
    border: 1px solid #C6A15B !important;
    box-shadow: none !important;
}}
.stApp .st-key-mw_nav [data-baseweb="button-group"] button[data-testid="stBaseButton-segmented_controlActive"] *,
.stApp .st-key-mw_main [data-baseweb="button-group"] button[data-testid="stBaseButton-segmented_controlActive"] * {{
    background: transparent !important;
    background-color: transparent !important;
    color: #1C1915 !important;
    -webkit-text-fill-color: #1C1915 !important;
}}
.stApp div[data-testid="stSegmentedControl"] button[data-testid="stBaseButton-segmented_controlActive"],
.stApp .st-key-mw_nav button[data-testid="stBaseButton-segmented_controlActive"],
.stApp .st-key-mw_main button[data-testid="stBaseButton-segmented_controlActive"] {{
    background: #C6A15B !important;
    background-color: #C6A15B !important;
    color: #1C1915 !important;
    -webkit-text-fill-color: #1C1915 !important;
    border: 1px solid #C6A15B !important;
    box-shadow: none !important;
}}
.stApp div[data-testid="stSegmentedControl"] button[data-testid="stBaseButton-segmented_controlActive"] *,
.stApp .st-key-mw_nav button[data-testid="stBaseButton-segmented_controlActive"] *,
.stApp .st-key-mw_main button[data-testid="stBaseButton-segmented_controlActive"] * {{
    background: transparent !important;
    background-color: transparent !important;
    color: #1C1915 !important;
    -webkit-text-fill-color: #1C1915 !important;
}}
.stApp button[role="radio"]:not([data-variant="segmented_control"]):not([data-variant="pills"]):not([kind^="segmented_control"]):not([kind^="pills"]) {{
    background: #F6F1E7 !important;
    background-color: #F6F1E7 !important;
    color: #5C3A1A !important;
    border: 1px solid #C6A15B !important;
    box-shadow: none !important;
}}
.stApp button[role="radio"]:not([data-variant="segmented_control"]):not([data-variant="pills"])[aria-pressed="true"],
.stApp button[role="radio"]:not([data-variant="segmented_control"]):not([data-variant="pills"])[aria-checked="true"],
.stApp button[role="radio"]:not([data-variant="segmented_control"]):not([data-variant="pills"])[aria-selected="true"],
.stApp button[role="tab"][aria-selected="true"],
.stApp [role="tab"][aria-selected="true"] {{
    background: #C6A15B !important;
    background-color: #C6A15B !important;
    color: #1C1915 !important;
    border: 1px solid #C6A15B !important;
}}
.stApp button[role="radio"]:not([data-variant="segmented_control"]):not([data-variant="pills"])[aria-pressed="true"] p,
.stApp button[role="radio"]:not([data-variant="segmented_control"]):not([data-variant="pills"])[aria-pressed="true"] span,
.stApp button[role="radio"]:not([data-variant="segmented_control"]):not([data-variant="pills"])[aria-pressed="true"] div,
.stApp button[role="radio"]:not([data-variant="segmented_control"]):not([data-variant="pills"])[aria-checked="true"] p,
.stApp button[role="radio"]:not([data-variant="segmented_control"]):not([data-variant="pills"])[aria-checked="true"] span,
.stApp button[role="radio"]:not([data-variant="segmented_control"]):not([data-variant="pills"])[aria-checked="true"] div {{
    color: #1C1915 !important;
    -webkit-text-fill-color: #1C1915 !important;
    background: transparent !important;
    background-color: transparent !important;
}}
.stApp button[role="radio"]:not([data-variant="segmented_control"]):not([data-variant="pills"]) p,
.stApp button[role="radio"]:not([data-variant="segmented_control"]):not([data-variant="pills"]) span,
.stApp button[role="radio"]:not([data-variant="segmented_control"]):not([data-variant="pills"]) div {{
    color: #5C3A1A !important;
    background: transparent !important;
    background-color: transparent !important;
}}
.stApp [data-baseweb="select"] *,
.stApp [data-testid="stSelectbox"] [data-baseweb="select"],
.stApp [data-testid="stSelectbox"] [data-baseweb="select"] *,
.stApp [data-testid="stSelectbox"] > div,
.stApp [data-testid="stSelectbox"] > div > div,
.stApp [data-testid="stMultiSelect"] [data-baseweb="select"],
.stApp [data-testid="stMultiSelect"] [data-baseweb="select"] > div,
.stApp [data-testid="stMultiSelect"] [data-baseweb="select"] > div > div {{
    color: #1A1208 !important;
    -webkit-text-fill-color: #1A1208 !important;
    background: #FFFCF6 !important;
    background-color: #FFFCF6 !important;
    opacity: 1 !important;
}}
[data-baseweb="popover"],
[data-baseweb="popover"] *,
[data-baseweb="menu"],
[data-baseweb="menu"] *,
[role="listbox"],
[role="listbox"] *,
[role="option"],
[role="option"] * {{
    background: #FFFCF6 !important;
    background-color: #FFFCF6 !important;
    color: #5C3A1A !important;
}}
.stApp [data-testid="stRadio"] label,
.stApp [data-testid="stRadio"] label p,
.stApp [data-testid="stRadio"] label span,
.stApp [data-testid="stRadio"] [data-testid="stMarkdownContainer"],
.stApp [data-testid="stRadio"] [data-testid="stMarkdownContainer"] p,
.stApp label[data-testid="stRadioOption"],
.stApp label[data-testid="stRadioOption"] p,
.stApp label[data-testid="stRadioOption"] span,
.stApp [data-testid="stSelectbox"] [data-baseweb="select"],
.stApp [data-testid="stSelectbox"] [data-baseweb="select"] div,
.stApp [data-testid="stSelectbox"] [data-baseweb="select"] span,
.stApp [data-testid="stSelectbox"] [data-baseweb="select"] p,
.stApp [data-testid="stSelectbox"] div,
.stApp [data-testid="stSelectbox"] span,
.stApp [data-testid="stSelectbox"] p,
.stApp [data-testid="stSelectbox"] input,
.stApp [data-testid="stMultiSelect"] [data-baseweb="select"] div,
.stApp [data-testid="stMultiSelect"] [data-baseweb="select"] span,
.stApp [data-testid="stMultiSelect"] [data-baseweb="select"] p {{
    color: #1A1208 !important;
    -webkit-text-fill-color: #1A1208 !important;
    opacity: 1 !important;
}}
[data-testid="stTooltipContent"],
[data-testid="stTooltipContent"] *,
[data-testid="stPopoverBody"],
[data-testid="stPopoverBody"] *,
[data-testid="stPopover"] [data-baseweb="popover"],
[role="tooltip"],
[role="tooltip"] *,
[data-baseweb="tooltip"],
[data-baseweb="tooltip"] * {{
    background: #FFFCF6 !important;
    background-color: #FFFCF6 !important;
    color: #2C2416 !important;
    -webkit-text-fill-color: #2C2416 !important;
    opacity: 1 !important;
}}
.stApp [data-testid="stAlert"],
.stApp [data-testid="stAlert"] > div,
.stApp [data-testid="stNotification"],
.stApp [data-testid="stNotification"] > div,
.stApp [data-testid="stStatusWidget"],
.stApp [data-testid="stStatusWidget"] *,
.stApp [data-testid="stSpinner"],
.stApp [data-testid="stSpinner"] * {{
    background: #F3EBDD !important;
    background-color: #F3EBDD !important;
    color: #5C3A1A !important;
    border-color: #C6A15B !important;
}}
[data-testid="stVegaLiteChart"],
[data-testid="stArrowVegaLiteChart"],
[data-testid="stDateInput"] input,
[data-testid="stDateInput"] div,
[data-baseweb="calendar"],
[data-baseweb="calendar"] > div,
[data-baseweb="datepicker"],
[data-baseweb="datepicker"] > div {{
    background: #FFFCF6 !important;
    background-color: #FFFCF6 !important;
    color: #5C3A1A !important;
}}
[data-baseweb="calendar"] [aria-selected="true"] {{
    background: #C6A15B !important;
    background-color: #C6A15B !important;
    color: #1C1915 !important;
}}
[data-testid="stDateInput"] svg,
[data-testid="stDateInput"] svg path {{
    fill: #5C3A1A !important;
    color: #5C3A1A !important;
    opacity: 1 !important;
}}
.stApp label[data-testid="stRadioOption"]:not(:has(input:checked)) > div > div:first-child,
.stApp [data-testid="stRadio"] label:not(:has(input:checked)) > div:first-child,
.stApp [data-testid="stRadio"] label[data-baseweb="radio"]:not(:has(input:checked)) > div:first-child {{
    background: #FFFCF6 !important;
    background-color: #FFFCF6 !important;
    border: 3px solid #1A1208 !important;
    box-shadow: inset 0 0 0 1px #1A1208 !important;
    opacity: 1 !important;
}}
.stApp label[data-testid="stRadioOption"]:not(:has(input:checked)) > div > div:first-child > div,
.stApp [data-testid="stRadio"] label:not(:has(input:checked)) > div:first-child > div {{
    background: transparent !important;
    background-color: transparent !important;
    opacity: 0 !important;
}}
.stApp .mw-sec,
.stApp [class*="_thatbiz"] label,
.stApp [class*="_thatbiz"] label p,
.stApp [class*="_thatbiz"] label span,
.stApp [class*="_safe_ai"] label,
.stApp [class*="_safe_ai"] label p,
.stApp [class*="_safe_ai"] label span,
.stApp [class*="_use_cat"] label,
.stApp [class*="_use_cat"] label p,
.stApp [class*="_use_cat"] label span {{
    color: #8A6A2F !important;
    -webkit-text-fill-color: #8A6A2F !important;
    opacity: 1 !important;
}}
[style*="16344f" i],
[style*="0a1929" i],
[style*="0d2137" i],
[style*="0d1b2a" i],
[style*="1a2d45" i],
[style*="12233c" i],
[style*="0a1828" i],
[style*="07111f" i] {{
    background: #FFFCF6 !important;
    background-color: #FFFCF6 !important;
    color: #2C2416 !important;
}}
[data-testid="stPlotlyChart"] {{
    background: #FFFCF6 !important;
    background-color: #FFFCF6 !important;
    border: none !important;
    box-shadow: none !important;
}}
.js-plotly-plot .hoverlayer .bg,
.js-plotly-plot g.hovertext > rect:first-of-type {{
    fill: #FFFCF6 !important;
    fill-opacity: 1 !important;
}}
.js-plotly-plot .hoverlayer text,
.js-plotly-plot .hoverlayer tspan,
.js-plotly-plot .hoverlayer span {{
    fill: #1A1208 !important;
    color: #1A1208 !important;
    -webkit-text-fill-color: #1A1208 !important;
}}
[data-testid="stToast"],
[data-testid="stToast"] > div,
[data-testid="stToastContainer"] [data-baseweb="toast"],
[data-testid="stToastContainer"] [data-baseweb="toaster"] {{
    background: #F3EBDD !important;
    background-color: #F3EBDD !important;
    color: #1A1208 !important;
    border: 1px solid #8C6A32 !important;
}}
[data-testid="stToast"] div,
[data-testid="stToast"] span,
[data-testid="stToast"] p {{
    color: #1A1208 !important;
    -webkit-text-fill-color: #1A1208 !important;
    background: transparent !important;
}}
[data-testid="stDateInput"] input,
[data-testid="stDateInput"] > div {{
    background: #FFFCF6 !important;
    background-color: #FFFCF6 !important;
    color: #1A1208 !important;
    -webkit-text-fill-color: #1A1208 !important;
    border: 2px solid #1A1208 !important;
}}
[data-baseweb="calendar"],
[data-baseweb="calendar"] > div,
[data-baseweb="datepicker"],
[data-baseweb="datepicker"] > div,
[role="dialog"] [role="grid"] {{
    background: #FFFCF6 !important;
    background-color: #FFFCF6 !important;
    color: #1A1208 !important;
    border-color: #1A1208 !important;
}}
[data-baseweb="calendar"] [aria-selected="true"],
[data-baseweb="calendar"] [aria-selected="true"] *,
[role="gridcell"][aria-selected="true"],
[role="gridcell"][aria-selected="true"] * {{
    background: #C6A15B !important;
    background-color: #C6A15B !important;
    color: #1A1208 !important;
    -webkit-text-fill-color: #1A1208 !important;
    border: 2px solid #1A1208 !important;
    box-shadow: inset 0 0 0 2px #1A1208 !important;
}}
.stApp [data-testid="stSelectbox"] input,
.stApp [data-testid="stSelectbox"] [data-baseweb="select"] div,
.stApp [data-testid="stSelectbox"] [data-baseweb="select"] span,
.stApp [role="listbox"] [role="option"],
.stApp [role="listbox"] [role="option"] * {{
    color: #1A1208 !important;
    -webkit-text-fill-color: #1A1208 !important;
    opacity: 1 !important;
}}
.stApp [data-testid="stExpander"] details,
.stApp [data-testid="stExpander"] summary,
.stApp [data-testid="stExpanderDetails"] {{
    background: #FFFCF6 !important;
    background-color: #FFFCF6 !important;
    color: #2C2416 !important;
}}
.stApp [data-testid="stExpander"] summary,
.stApp [data-testid="stExpander"] summary * {{
    color: #1A1208 !important;
    -webkit-text-fill-color: #1A1208 !important;
    opacity: 1 !important;
}}
.stApp [data-testid="stMetricDelta"] {{
    background: #F3EBDD !important;
    background-color: #F3EBDD !important;
    border-radius: 999px !important;
}}
.stApp span.mw-good, .stApp .mw-good {{ color: #3fbf7f !important; -webkit-text-fill-color: #3fbf7f !important; }}
.stApp span.mw-mid, .stApp .mw-mid {{ color: #E87722 !important; -webkit-text-fill-color: #E87722 !important; }}
.stApp span.mw-bad, .stApp .mw-bad {{ color: #9E1B2F !important; -webkit-text-fill-color: #9E1B2F !important; }}
.stApp span.mw-gold, .stApp .mw-gold {{ color: #C6A15B !important; -webkit-text-fill-color: #C6A15B !important; }}
.stApp td.mw-buy {{ color: #3fbf7f !important; font-weight: 700 !important; }}
.stApp td.mw-sell {{ color: #9E1B2F !important; font-weight: 700 !important; }}
.stApp [data-baseweb="select"] > div,
.stApp [data-baseweb="select"] span,
.stApp [data-baseweb="select"] div,
.stApp [data-baseweb="popover"] [role="listbox"],
.stApp [data-baseweb="popover"] [role="option"],
.stApp [data-baseweb="menu"],
.stApp [data-baseweb="menu"] li,
.stApp [role="listbox"],
.stApp [role="option"] {{
    background: #FFFCF6 !important;
    background-color: #FFFCF6 !important;
    color: #2C2416 !important;
}}
.stApp [data-testid="stSlider"] [role="slider"] {{
    background: #3fbf7f !important;
    background-color: #3fbf7f !important;
    border-color: #2E7D4F !important;
}}
:root, .stApp {{
    --text-color: #2C2416;
    --background-color: #F6F1E7;
    --secondary-background-color: #FFFCF6;
}}
section.main,
[data-testid="stMain"],
[data-testid="stAppViewContainer"] {{
    scrollbar-color: #8A6A2F #E7DCC8 !important;
}}
section.main::-webkit-scrollbar-thumb,
[data-testid="stMain"]::-webkit-scrollbar-thumb,
[data-testid="stAppViewContainer"]::-webkit-scrollbar-thumb {{
    background: #8A6A2F !important;
    border-color: #E7DCC8 !important;
}}
section.main::-webkit-scrollbar-track,
[data-testid="stMain"]::-webkit-scrollbar-track,
[data-testid="stAppViewContainer"]::-webkit-scrollbar-track {{
    background: #E7DCC8 !important;
}}
:root, .stApp, [data-testid="stDataFrame"], [data-testid="stDataFrame"] *,
.dvn-scroller, .glideDataEditor {{
    --gdg-bg-cell: #FFFCF6 !important;
    --gdg-bg-cell-medium: #F6F1E7 !important;
    --gdg-bg-header: #F3EBDD !important;
    --gdg-bg-header-has-focus: #F3EBDD !important;
    --gdg-bg-header-hovered: #EFE6D6 !important;
    --gdg-text-dark: #2C2416 !important;
    --gdg-text-medium: #5C5346 !important;
    --gdg-text-light: #5C5346 !important;
    --gdg-text-header: #5C3A1A !important;
    --gdg-text-group-header: #5C3A1A !important;
    --gdg-text-group: #5C3A1A !important;
    --gdg-border-color: #E3D5BE !important;
    --gdg-horizontal-border-color: #E3D5BE !important;
    --gdg-header-bottom-border-color: #C6A15B !important;
    --gdg-bg-bubble: #FFFCF6 !important;
    --gdg-accent-color: #C6A15B !important;
    --gdg-accent-fg: #2C2416 !important;
    --gdg-link-color: #5C3A1A !important;
}}
.mw-coltip-lab {{
    background: #F3EBDD !important;
    color: #5C3A1A !important;
    border-color: #C6A15B !important;
}}
.mw-coltip-pop {{
    background: #FFFCF6 !important;
    color: #2C2416 !important;
    border-color: #C6A15B !important;
}}
[style*="EAF2FF" i], [style*="F6F4E9" i], [style*="e8f4fd" i],
[style*="b0c8e8" i], [style*="9FB0C8" i], [style*="9aa8bd" i],
[style*="7a9ab8" i], [style*="B8C6DC" i], [style*="eaf2ff" i],
[style*="d7e0ec" i], [style*="e8edf5" i], [style*="6b7fa3" i],
[style*="F4F8FF" i], [style*="c5d4ff" i] {{
    color: #2C2416 !important;
}}
[style*="0d2215" i] {{
    background: #E5F6EC !important;
    background-color: #E5F6EC !important;
    color: #1A1208 !important;
    border-color: #2E7D4F !important;
}}
[style*="1a1500" i] {{
    background: #F8F1DC !important;
    background-color: #F8F1DC !important;
    color: #1A1208 !important;
    border-color: #C6A15B !important;
}}
[style*="border:1px solid #1d2b40" i],
[style*="border:1px solid #3d6a94" i] {{
    border-top-color: #E3D5BE !important;
    border-right-color: #E3D5BE !important;
    border-bottom-color: #E3D5BE !important;
}}
.mw-fq-table {{
    max-width: 100%;
    max-height: 640px;
    overflow: auto;
}}
.mw-fq-table table {{
    width: 100%;
    border-collapse: collapse;
    background: #FFFCF6 !important;
    color: #2C2416;
    font-size: 11px;
}}
.mw-fq-table th {{
    background: #F3EBDD !important;
    color: #5C3A1A !important;
    border: 1px solid #E3D5BE !important;
    border-bottom: 1px solid #C6A15B !important;
    padding: 4px 6px;
    text-align: left;
    font-size: 11px;
    font-weight: 650;
    cursor: pointer;
    user-select: none;
    position: sticky;
    top: 0;
    z-index: 2;
}}
.mw-fq-table th:hover {{
    background: #E8D7B8 !important;
}}
.mw-fq-table a.mw-fq-sort, .mw-fq-table a.mw-fq-hit {{
    color: inherit !important;
    -webkit-text-fill-color: currentColor !important;
    text-decoration: none !important;
    display: block;
    cursor: pointer;
}}
.mw-fq-table tbody tr:hover td {{
    background: #F3EBDD !important;
}}
.mw-fq-table td {{
    background: #FFFCF6;
    border: 1px solid #E3D5BE;
    color: #2C2416;
    padding: 3px 6px;
    font-size: 11px;
    line-height: 1.25;
}}
.mw-fq-table span, .mw-fq-table td, .mw-fq-table th {{
    -webkit-text-fill-color: currentColor;
}}
.stApp .mw-fq-table span {{
    color: inherit !important;
    -webkit-text-fill-color: currentColor !important;
}}
/* Joined segmented bars. Each tab is not its own gold box. */
html body .stApp .st-key-mw_nav [data-baseweb="button-group"],
html body .stApp .st-key-mw_look_bar [data-baseweb="button-group"],
html body .stApp .st-key-dc_view [data-baseweb="button-group"],
html body .stApp .st-key-cc_view [data-baseweb="button-group"] {{
    display: flex !important;
    flex-wrap: wrap !important;
    gap: 0 !important;
    column-gap: 0 !important;
    row-gap: 4px !important;
}}
html body .stApp .st-key-mw_nav button[kind^="segmented_control"],
html body .stApp .st-key-mw_main button[kind^="segmented_control"],
html body .stApp .st-key-mw_hub button[kind^="segmented_control"],
html body .stApp .st-key-mw_map button[kind^="segmented_control"],
html body .stApp .st-key-mw_look_bar button[kind^="segmented_control"],
html body .stApp .st-key-dc_view button[kind^="segmented_control"],
html body .stApp .st-key-cc_view button[kind^="segmented_control"] {{
    background: #F6F1E7 !important;
    background-color: #F6F1E7 !important;
    background-image: none !important;
    color: #5C3A1A !important;
    -webkit-text-fill-color: #5C3A1A !important;
    border: 1px solid #C6A15B !important;
    border-radius: 0 !important;
    margin: 0 -1px 0 0 !important;
    box-shadow: none !important;
    font-weight: 500 !important;
    opacity: 1 !important;
}}
html body .stApp .st-key-mw_nav button[kind^="segmented_control"]:first-child,
html body .stApp .st-key-mw_main button[kind^="segmented_control"]:first-child,
html body .stApp .st-key-mw_hub button[kind^="segmented_control"]:first-child,
html body .stApp .st-key-mw_map button[kind^="segmented_control"]:first-child,
html body .stApp .st-key-mw_look_bar button[kind^="segmented_control"]:first-child,
html body .stApp .st-key-dc_view button[kind^="segmented_control"]:first-child,
html body .stApp .st-key-cc_view button[kind^="segmented_control"]:first-child {{
    border-top-left-radius: 4px !important;
    border-bottom-left-radius: 4px !important;
}}
html body .stApp .st-key-mw_nav button[kind^="segmented_control"]:last-child,
html body .stApp .st-key-mw_main button[kind^="segmented_control"]:last-child,
html body .stApp .st-key-mw_hub button[kind^="segmented_control"]:last-child,
html body .stApp .st-key-mw_map button[kind^="segmented_control"]:last-child,
html body .stApp .st-key-mw_look_bar button[kind^="segmented_control"]:last-child,
html body .stApp .st-key-dc_view button[kind^="segmented_control"]:last-child,
html body .stApp .st-key-cc_view button[kind^="segmented_control"]:last-child {{
    border-top-right-radius: 4px !important;
    border-bottom-right-radius: 4px !important;
    margin-right: 0 !important;
}}
html body .stApp .st-key-mw_nav button[kind^="segmented_control"] *,
html body .stApp .st-key-mw_main button[kind^="segmented_control"] *,
html body .stApp .st-key-mw_hub button[kind^="segmented_control"] *,
html body .stApp .st-key-mw_map button[kind^="segmented_control"] *,
html body .stApp .st-key-mw_look_bar button[kind^="segmented_control"] *,
html body .stApp .st-key-dc_view button[kind^="segmented_control"] *,
html body .stApp .st-key-cc_view button[kind^="segmented_control"] * {{
    background: transparent !important;
    background-color: transparent !important;
    background-image: none !important;
    border: 0 !important;
    color: #5C3A1A !important;
    -webkit-text-fill-color: #5C3A1A !important;
    font-weight: 500 !important;
    opacity: 1 !important;
}}
html body .stApp .stButtonGroup button[kind="segmented_control"]:hover,
html body .stApp .stButtonGroup button[kind="segmented_control"]:focus-visible,
html body .stApp .st-key-mw_nav button[kind="segmented_control"]:hover,
html body .stApp .st-key-mw_main button[kind="segmented_control"]:hover,
html body .stApp .st-key-mw_hub button[kind="segmented_control"]:hover,
html body .stApp .st-key-mw_map button[kind="segmented_control"]:hover,
html body .stApp .st-key-mw_look_bar button[kind="segmented_control"]:hover,
html body .stApp .st-key-dc_view button[kind="segmented_control"]:hover,
html body .stApp .st-key-cc_view button[kind="segmented_control"]:hover {{
    background: #EADBB9 !important;
    background-color: #EADBB9 !important;
    border-color: #8C6A32 !important;
    color: #1C1915 !important;
    -webkit-text-fill-color: #1C1915 !important;
    cursor: pointer !important;
    z-index: 2 !important;
}}
html body .stApp .stButtonGroup button[kind="segmented_control"]:hover *,
html body .stApp .stButtonGroup button[kind="segmented_control"]:focus-visible *,
html body .stApp .st-key-mw_nav button[kind="segmented_control"]:hover *,
html body .stApp .st-key-mw_main button[kind="segmented_control"]:hover *,
html body .stApp .st-key-mw_hub button[kind="segmented_control"]:hover *,
html body .stApp .st-key-mw_map button[kind="segmented_control"]:hover *,
html body .stApp .st-key-mw_look_bar button[kind="segmented_control"]:hover *,
html body .stApp .st-key-dc_view button[kind="segmented_control"]:hover *,
html body .stApp .st-key-cc_view button[kind="segmented_control"]:hover * {{
    background: transparent !important;
    background-color: transparent !important;
    color: #1C1915 !important;
    -webkit-text-fill-color: #1C1915 !important;
}}
html body .stApp .stButtonGroup button[kind="segmented_controlActive"],
html body .stApp .st-key-mw_nav button[kind="segmented_controlActive"],
html body .stApp .st-key-mw_main button[kind="segmented_controlActive"],
html body .stApp .st-key-mw_hub button[kind="segmented_controlActive"],
html body .stApp .st-key-mw_map button[kind="segmented_controlActive"],
html body .stApp .st-key-mw_look_bar button[kind="segmented_controlActive"],
html body .stApp .st-key-dc_view button[kind="segmented_controlActive"],
html body .stApp .st-key-cc_view button[kind="segmented_controlActive"],
html body .stApp .st-key-mw_nav button[data-testid="stBaseButton-segmented_controlActive"],
html body .stApp .st-key-mw_main button[data-testid="stBaseButton-segmented_controlActive"],
html body .stApp .st-key-mw_hub button[data-testid="stBaseButton-segmented_controlActive"],
html body .stApp .st-key-mw_map button[data-testid="stBaseButton-segmented_controlActive"],
html body .stApp .st-key-mw_look_bar button[data-testid="stBaseButton-segmented_controlActive"],
html body .stApp .st-key-dc_view button[data-testid="stBaseButton-segmented_controlActive"],
html body .stApp .st-key-cc_view button[data-testid="stBaseButton-segmented_controlActive"] {{
    background: #C6A15B !important;
    background-color: #C6A15B !important;
    background-image: none !important;
    color: #1C1915 !important;
    -webkit-text-fill-color: #1C1915 !important;
    border: 1px solid #C6A15B !important;
    box-shadow: none !important;
    font-family: {serif} !important;
    font-weight: 700 !important;
    opacity: 1 !important;
    z-index: 1 !important;
}}
html body .stApp .st-key-mw_look_bar [data-baseweb="button-group"] > button:not([kind="segmented_controlActive"]):not([data-testid="stBaseButton-segmented_controlActive"]) {{
    border: 1px solid #C6A15B !important;
}}
html body .stApp .st-key-mw_look_bar [data-baseweb="button-group"] > button:not([kind="segmented_controlActive"]):not([data-testid="stBaseButton-segmented_controlActive"]):hover {{
    background: #EADBB9 !important;
    background-color: #EADBB9 !important;
    border-color: #8C6A32 !important;
    color: #1C1915 !important;
}}
html body .stApp .st-key-mw_look_bar [data-baseweb="button-group"] > button:not([kind="segmented_controlActive"]):not([data-testid="stBaseButton-segmented_controlActive"]):hover * {{
    background: transparent !important;
    background-color: transparent !important;
    color: #1C1915 !important;
    -webkit-text-fill-color: #1C1915 !important;
}}
html body .stApp .stButtonGroup button[kind="segmented_controlActive"]:hover {{
    background: #B8924D !important;
    background-color: #B8924D !important;
    border-color: #8C6A32 !important;
}}
html body .stApp .stButtonGroup button[kind="segmented_controlActive"] *,
html body .stApp .st-key-mw_nav button[kind="segmented_controlActive"] *,
html body .stApp .st-key-mw_main button[kind="segmented_controlActive"] *,
html body .stApp .st-key-mw_hub button[kind="segmented_controlActive"] *,
html body .stApp .st-key-mw_map button[kind="segmented_controlActive"] *,
html body .stApp .st-key-mw_look_bar button[kind="segmented_controlActive"] *,
html body .stApp .st-key-dc_view button[kind="segmented_controlActive"] *,
html body .stApp .st-key-cc_view button[kind="segmented_controlActive"] *,
html body .stApp .st-key-mw_nav button[data-testid="stBaseButton-segmented_controlActive"] *,
html body .stApp .st-key-mw_main button[data-testid="stBaseButton-segmented_controlActive"] *,
html body .stApp .st-key-mw_hub button[data-testid="stBaseButton-segmented_controlActive"] *,
html body .stApp .st-key-mw_map button[data-testid="stBaseButton-segmented_controlActive"] *,
html body .stApp .st-key-mw_look_bar button[data-testid="stBaseButton-segmented_controlActive"] *,
html body .stApp .st-key-dc_view button[data-testid="stBaseButton-segmented_controlActive"] *,
html body .stApp .st-key-cc_view button[data-testid="stBaseButton-segmented_controlActive"] * {{
    background: transparent !important;
    background-color: transparent !important;
    background-image: none !important;
    border: 0 !important;
    color: #1C1915 !important;
    -webkit-text-fill-color: #1C1915 !important;
    font-family: {serif} !important;
    font-weight: 700 !important;
    opacity: 1 !important;
}}
"""
        return extra + _money_green_css()
    if name == "Private Bank":
        extra = f"""
.hub-title, .hub-sec, .hub-title-pop, .mw-menu-title,
div[data-testid="stExpander"],
div[data-testid="stVerticalBlockBorderWrapper"],
.st-key-mw_nav, .st-key-mw_page {{
    border-color: {f['line']} !important;
}}
div[data-testid="stMultiSelect"] [data-baseweb="tag"] {{
    background: #3fbf7f !important;
    background-color: #3fbf7f !important;
    border-color: #2E7D4F !important;
}}
.st-key-top20_flow label,
.st-key-top20_flow label p,
.st-key-top20_flow label span,
.st-key-top20_flow p {{
    color: #ffffff !important;
}}
"""
        return extra + _money_green_css()
    return ""


def _look_css(name: str) -> str:
    """Chrome override for one of the four classic looks. Current adds nothing."""
    faces = {
        "Fortune": dict(
            bg="#F6F1E7", card="#FFFCF6", text="#2C2416", muted="#5C5346",
            head="#5C3A1A",
            accent="#C6A15B", line="#E3D5BE", field="#FFFCF6",
            primary="#C6A15B", onprim="#1C1915",
            pill="#F3EBDD", onpill="#1C1915",
            active="#8C6A32", onactive="#1C1915", activebg="#C6A15B",
            btn="#C6A15B", btntxt="#1C1915",
            serif="1", radius="4px", shadow="none"),
        "Private Bank": dict(
            bg="#0C1424", card="#121C30", text="#D5D8DC", muted="#A7A297",
            head="#E4C77B",
            accent="#C6A15B", line="#C6A15B", field="#10192C",
            primary="#C6A15B", onprim="#0C1424",
            pill="#C6A15B", onpill="#0C1424",
            active="#A68534", onactive="#0C1424", activebg="#C6A15B",
            btn="#C6A15B", btntxt="#0C1424",
            serif="1", radius="2px", shadow="none"),
    }
    f = faces.get(name)
    if not f:
        return ""
    serif = "'Libre Baskerville', Georgia, 'Times New Roman', serif"
    if name == "Fortune":
        menu_idle_bg, menu_idle_fg, menu_idle_bd = "#F6F1E7", "#5C3A1A", "#C6A15B"
        menu_on_bg, menu_on_fg, menu_on_bd = "#C6A15B", "#1C1915", "#6E5220"
    else:
        menu_idle_bg, menu_idle_fg, menu_idle_bd = "#121C30", "#E4C77B", "#8A9196"
        menu_on_bg, menu_on_fg, menu_on_bd = "#C6A15B", "#0C1424", "#E4C77B"
    return f"""
@import url('https://fonts.googleapis.com/css2?family=Libre+Baskerville:wght@400;700&display=swap');
html, body, .stApp {{
    background: {f['bg']} !important;
    background-image: none !important;
    color: {f['text']} !important;
}}
.stApp, .stApp p, .stApp li, .stApp label, .stApp span,
.stApp h1, .stApp h2, .stApp h3, .stApp h4,
.stApp td, .stApp th, .stApp summary {{
    color: {f['text']};
}}
.stApp h1, .stApp h2, .stApp h3, .mw-mast-name, .hub-title, .hub-sec {{
    font-family: {serif} !important;
    font-weight: 400 !important;
    letter-spacing: 0 !important;
    color: {f['head']} !important;
    text-shadow: none !important;
}}
.stApp label {{
    color: {f['head']} !important;
}}
[data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p,
[data-testid="stMetricLabel"], [data-testid="stMetricLabel"] * {{
    color: {f['muted']} !important;
}}
.mw-masthead {{ border-bottom: 1px solid {f['line']}; padding-bottom: 8px; }}
.mw-mast-mark {{
    border: 1px solid {f['accent']} !important;
    border-radius: 50%;
}}
.mw-mast-name {{
    font-family: {serif} !important;
    letter-spacing: 0.12em !important;
    text-transform: uppercase;
    color: {f['head']} !important;
}}
.mw-look-label {{ color: {f['muted']} !important; }}
div[data-testid="stTextInput"] input,
div[data-testid="stNumberInput"] input,
div[data-testid="stDateInput"] input,
div[data-testid="stTextArea"] textarea,
div[data-testid="stSelectbox"] > div > div,
div[data-baseweb="select"] > div {{
    background-color: {f['field']} !important;
    border: 1px solid {f['line']} !important;
    border-radius: {f['radius']} !important;
    color: {f['text']} !important;
    box-shadow: none !important;
}}
div[data-testid="stTextInput"] input:focus,
div[data-testid="stNumberInput"] input:focus,
div[data-testid="stTextArea"] textarea:focus {{
    border-color: {f['accent']} !important;
    box-shadow: none !important;
}}
div[data-testid="stSelectbox"] svg, div[data-testid="stMultiSelect"] svg {{
    fill: {f['text']} !important;
}}
div[data-testid="stButton"] button,
div[data-testid="stButton"] button *,
div[data-testid="stDownloadButton"] button,
div[data-testid="stDownloadButton"] button * {{
    background-color: {f['btn']} !important;
    border: 1px solid {f['accent']} !important;
    border-radius: {f['radius']} !important;
    color: {f['btntxt']} !important;
    box-shadow: none !important;
    font-family: {serif} !important;
}}
div[data-testid="stButton"] button:hover,
div[data-testid="stDownloadButton"] button:hover {{
    border-color: {f['active']} !important;
    color: {f['btntxt']} !important;
    background-color: {f['activebg']} !important;
}}
div[data-testid="stButton"] button[kind="primary"],
div[data-testid="stButton"] button[data-testid="stBaseButton-primary"] {{
    background-color: {f['primary']} !important;
    border-color: {f['primary']} !important;
    color: {f['onprim']} !important;
}}
div[data-testid="stButton"] button[kind="primary"]:hover,
div[data-testid="stButton"] button[data-testid="stBaseButton-primary"]:hover {{
    background-color: {f['primary']} !important;
    color: {f['onprim']} !important;
}}
html body .stApp [data-testid="stButtonGroup"] button:not([data-selected]):not([aria-checked="true"]):not([aria-pressed="true"]):not([kind="segmented_controlActive"]):not([data-testid="stBaseButton-segmented_controlActive"]),
html body .stApp [data-testid="stSegmentedControl"] button:not([data-selected]):not([aria-checked="true"]):not([aria-pressed="true"]):not([kind="segmented_controlActive"]):not([data-testid="stBaseButton-segmented_controlActive"]),
html body .stApp [data-baseweb="button-group"] button:not([data-selected]):not([aria-checked="true"]):not([aria-pressed="true"]):not([kind="segmented_controlActive"]):not([data-testid="stBaseButton-segmented_controlActive"]) {{
    background: {menu_idle_bg} !important;
    background-color: {menu_idle_bg} !important;
    color: {menu_idle_fg} !important;
    -webkit-text-fill-color: {menu_idle_fg} !important;
    border: 1px solid {menu_idle_bd} !important;
    box-shadow: none !important;
    font-weight: 500 !important;
}}
html body .stApp [data-testid="stButtonGroup"] button:not([data-selected]):not([aria-checked="true"]):not([aria-pressed="true"]):not([kind="segmented_controlActive"]):not([data-testid="stBaseButton-segmented_controlActive"]) *,
html body .stApp [data-testid="stSegmentedControl"] button:not([data-selected]):not([aria-checked="true"]):not([aria-pressed="true"]):not([kind="segmented_controlActive"]):not([data-testid="stBaseButton-segmented_controlActive"]) *,
html body .stApp [data-baseweb="button-group"] button:not([data-selected]):not([aria-checked="true"]):not([aria-pressed="true"]):not([kind="segmented_controlActive"]):not([data-testid="stBaseButton-segmented_controlActive"]) * {{
    background: transparent !important;
    background-color: transparent !important;
    color: {menu_idle_fg} !important;
    -webkit-text-fill-color: {menu_idle_fg} !important;
}}
html body .stApp [data-testid="stButtonGroup"] button[data-selected],
html body .stApp [data-testid="stButtonGroup"] button[aria-checked="true"],
html body .stApp [data-testid="stButtonGroup"] button[aria-pressed="true"],
html body .stApp [data-testid="stButtonGroup"] button[kind="segmented_controlActive"],
html body .stApp [data-testid="stButtonGroup"] button[data-testid="stBaseButton-segmented_controlActive"],
html body .stApp [data-testid="stSegmentedControl"] button[data-selected],
html body .stApp [data-testid="stSegmentedControl"] button[aria-checked="true"],
html body .stApp [data-testid="stSegmentedControl"] button[kind="segmented_controlActive"],
html body .stApp [data-testid="stSegmentedControl"] button[data-testid="stBaseButton-segmented_controlActive"],
html body .stApp [data-baseweb="button-group"] button[data-selected],
html body .stApp [data-baseweb="button-group"] button[aria-checked="true"],
html body .stApp [data-baseweb="button-group"] button[kind="segmented_controlActive"],
html body .stApp [data-baseweb="button-group"] button[data-testid="stBaseButton-segmented_controlActive"] {{
    background: {menu_on_bg} !important;
    background-color: {menu_on_bg} !important;
    color: {menu_on_fg} !important;
    -webkit-text-fill-color: {menu_on_fg} !important;
    border: 1px solid {menu_on_bd} !important;
    box-shadow: none !important;
    font-weight: 800 !important;
}}
html body .stApp [data-testid="stButtonGroup"] button[data-selected] *,
html body .stApp [data-testid="stButtonGroup"] button[aria-checked="true"] *,
html body .stApp [data-testid="stButtonGroup"] button[aria-pressed="true"] *,
html body .stApp [data-testid="stButtonGroup"] button[kind="segmented_controlActive"] *,
html body .stApp [data-testid="stButtonGroup"] button[data-testid="stBaseButton-segmented_controlActive"] *,
html body .stApp [data-testid="stSegmentedControl"] button[data-selected] *,
html body .stApp [data-testid="stSegmentedControl"] button[aria-checked="true"] *,
html body .stApp [data-testid="stSegmentedControl"] button[kind="segmented_controlActive"] *,
html body .stApp [data-testid="stSegmentedControl"] button[data-testid="stBaseButton-segmented_controlActive"] *,
html body .stApp [data-baseweb="button-group"] button[data-selected] *,
html body .stApp [data-baseweb="button-group"] button[aria-checked="true"] *,
html body .stApp [data-baseweb="button-group"] button[kind="segmented_controlActive"] *,
html body .stApp [data-baseweb="button-group"] button[data-testid="stBaseButton-segmented_controlActive"] * {{
    background: transparent !important;
    background-color: transparent !important;
    color: {menu_on_fg} !important;
    -webkit-text-fill-color: {menu_on_fg} !important;
    font-weight: 800 !important;
}}
div[data-testid="stExpander"],
div[data-testid="stVerticalBlockBorderWrapper"],
.st-key-mw_nav, .st-key-mw_page, .hub-title, .hub-sec, .mw-menu-title {{
    background: {f['card']} !important;
    background-color: {f['card']} !important;
    {'' if name == 'Fortune' else f"border: 1px solid {f['line']} !important;"}
    border-radius: {f['radius']} !important;
    box-shadow: {f['shadow']} !important;
    -webkit-backdrop-filter: none !important;
    backdrop-filter: none !important;
    color: {f['text']} !important;
}}
.hub-title-pop {{
    text-shadow: none !important;
    box-shadow: none !important;
    color: {f['text']} !important;
    border-color: {f['line']} !important;
    background: {f['pill']} !important;
}}
div[data-testid="stRadio"] label p,
div[data-testid="stRadio"] label span {{
    color: {f['text']} !important;
}}
[style*="background:#0c1829" i],
[style*="background:#081325" i],
[style*="background:#0d1e33" i],
[style*="background:#07111f" i],
[style*="background:#0a1828" i],
[style*="background:#122540" i],
[style*="background:#06101c" i],
[style*="#16344f" i],
[style*="#1d2b40" i],
[style*="#1e2d45" i],
[style*="#12233c" i],
[style*="#0a1624" i],
[style*="#122a42" i] {{
    background: {f['card']} !important;
    background-color: {f['card']} !important;
    color: {f['text']} !important;
    {'' if name == 'Fortune' else f"border-color: {f['line']} !important;"}
}}
[style*="color:#EAF2FF" i],
[style*="color:#F6F4E9" i],
[style*="color:#b0c8e8" i],
[style*="color:#9FB0C8" i],
[style*="color:#9aa8bd" i] {{
    color: {f['text']} !important;
}}
[data-testid="stAlert"], [data-testid="stNotification"] {{
    background: {f['card']} !important;
    color: {f['text']} !important;
    {'' if name == 'Fortune' else f"border-color: {f['line']} !important;"}
}}
""" + _look_extra_css(name, f, serif)


# ── Global theme (Glass HUD) + tab focus-outline fix ────────────────────────────────────
# Applies once, at the top level, so it covers every tab in every sub-app
# (Cascade Map, Stock Lookup, Top 20, Hybrid Screener, Ignition Scanner,
# Crypto Copycat, etc.) rather than relying on each module's own CSS block, which only
# lands in the DOM while that module happens to be rendering. Browsers
# draw a default focus ring on the clicked tab button; this removes it
# while leaving each app's own "active tab" highlight styling untouched.
st.markdown("""<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500&display=swap');

/* ── Glass HUD ───────────────────────────────────────────────────────
   Near-black ground, two soft glows, frosted-glass cards, one cyan accent.
   Tokens: ground #070A12 · text #EAF2FF · muted #9FB0C8 · accent #67E8F9 */
html, body {
    background: #070A12 !important;
}
.stApp {
    background:
        radial-gradient(560px 520px at 18% -140px, rgba(103,232,249,0.14), transparent 70%),
        radial-gradient(520px 480px at 92% 105%, rgba(139,92,246,0.12), transparent 70%),
        #070A12 !important;
    background-attachment: fixed !important;
    color: #EAF2FF;
}
[data-testid="stAppViewContainer"],
[data-testid="stHeader"],
[data-testid="stToolbar"],
[data-testid="stMain"],
[data-testid="stMainBlockContainer"],
section.main {
    background: transparent !important;
}
/* Keep a classic scrollbar. Overlay bars fade out and look like a sliver. */
section.main,
[data-testid="stMain"],
[data-testid="stAppViewContainer"] {
    overflow-y: scroll !important;
    scrollbar-width: auto !important;
    scrollbar-color: #c5c9d1 #1a2233 !important;
}
section.main::-webkit-scrollbar,
[data-testid="stMain"]::-webkit-scrollbar,
[data-testid="stAppViewContainer"]::-webkit-scrollbar {
    width: 16px !important;
    height: 16px !important;
    display: block !important;
}
section.main::-webkit-scrollbar-thumb,
[data-testid="stMain"]::-webkit-scrollbar-thumb,
[data-testid="stAppViewContainer"]::-webkit-scrollbar-thumb {
    background: #c5c9d1 !important;
    border-radius: 8px !important;
    border: 3px solid #1a2233 !important;
}
section.main::-webkit-scrollbar-track,
[data-testid="stMain"]::-webkit-scrollbar-track,
[data-testid="stAppViewContainer"]::-webkit-scrollbar-track {
    background: #1a2233 !important;
}

/* Type: Inter for text, JetBrains Mono for numbers. Icons are left alone. */
.stApp, .stApp p, .stApp h1, .stApp h2, .stApp h3, .stApp h4,
.stApp label, .stApp button, .stApp input, .stApp textarea,
.stApp li, .stApp td, .stApp th, .stApp summary {
    font-family: 'Inter', system-ui, -apple-system, 'Segoe UI', sans-serif;
}
.stApp h1, .stApp h2, .stApp h3 {
    font-weight: 600;
    letter-spacing: -0.01em;
    color: #EAF2FF;
}
code, pre,
[data-testid="stMetricValue"], [data-testid="stMetricValue"] *,
[style*="font-family:monospace"] {
    font-family: 'JetBrains Mono', ui-monospace, 'SFMono-Regular', Menlo, monospace !important;
}
[data-testid="stMetricLabel"], [data-testid="stCaptionContainer"] {
    color: #9FB0C8 !important;
}

/* Tab focus outline + highlight bar stay removed (each module styles its own active tab) */
.stTabs button[data-baseweb="tab"]:focus,
.stTabs button[data-baseweb="tab"]:focus-visible,
.stTabs [data-baseweb="tab"]:focus,
.stTabs [data-baseweb="tab"]:focus-visible,
.stTabs [role="tab"]:focus,
.stTabs [role="tab"]:focus-visible,
.stTabs button:focus,
.stTabs button:focus-visible {
    outline: none !important;
}
.stTabs [data-baseweb="tab-highlight"],
.stTabs [data-baseweb="tab-border"] {
    display: none !important;
}

/* Inputs: glass fields, cyan on focus */
div[data-testid="stSelectbox"] > div > div,
div[data-testid="stMultiSelect"] > div > div,
div[data-baseweb="select"] > div,
div[data-testid="stTextInput"] input,
div[data-testid="stNumberInput"] input,
div[data-testid="stDateInput"] input,
div[data-testid="stTextArea"] textarea {
    background-color: rgba(255,255,255,0.06) !important;
    border: 1px solid rgba(255,255,255,0.16) !important;
    border-radius: 10px !important;
    color: #EAF2FF !important;
}
div[data-testid="stTextInput"] input:focus,
div[data-testid="stNumberInput"] input:focus,
div[data-testid="stDateInput"] input:focus,
div[data-testid="stTextArea"] textarea:focus {
    border-color: #67E8F9 !important;
    box-shadow: 0 0 0 1px rgba(103,232,249,0.45) !important;
}
div[data-testid="stSelectbox"] svg,
div[data-testid="stMultiSelect"] svg {
    fill: #EAF2FF !important;
}

/* Buttons: glass by default, solid cyan for the primary action */
div[data-testid="stButton"] button,
div[data-testid="stDownloadButton"] button {
    background-color: rgba(255,255,255,0.06) !important;
    border: 1px solid rgba(255,255,255,0.16) !important;
    border-radius: 10px !important;
    color: #EAF2FF !important;
    font-weight: 600 !important;
    min-height: 44px;
}
div[data-testid="stButton"] button:hover,
div[data-testid="stDownloadButton"] button:hover {
    background-color: rgba(103,232,249,0.10) !important;
    border-color: #67E8F9 !important;
    color: #67E8F9 !important;
}
div[data-testid="stButton"] button[kind="primary"],
div[data-testid="stButton"] button[data-testid="stBaseButton-primary"] {
    background-color: #67E8F9 !important;
    border: 1px solid #67E8F9 !important;
    color: #04222A !important;
    font-weight: 700 !important;
    letter-spacing: 0.02em;
}
div[data-testid="stButton"] button[kind="primary"]:hover,
div[data-testid="stButton"] button[data-testid="stBaseButton-primary"]:hover {
    background-color: #A5F3FC !important;
    border-color: #A5F3FC !important;
    color: #04222A !important;
}

div[data-testid="stRadio"],
div[data-testid="stRadio"] [role="radiogroup"] {
    -webkit-tap-highlight-color: transparent !important;
}
div[data-testid="stRadio"] label,
div[data-testid="stRadio"] label:has(input:checked),
div[data-testid="stRadio"] label:has([aria-checked="true"]),
div[data-testid="stRadio"] [data-testid="stMarkdownContainer"],
div[data-testid="stRadio"] [data-testid="stMarkdownContainer"] p {
    background: transparent !important;
    background-color: transparent !important;
    background-image: none !important;
    border-color: transparent !important;
    box-shadow: none !important;
    outline: none !important;
    text-shadow: none !important;
}
div[data-testid="stRadio"] label p,
div[data-testid="stRadio"] label span,
div[data-testid="stRadio"] label:has(input:checked) p,
div[data-testid="stRadio"] label:has(input:checked) span,
div[data-testid="stRadio"] label:has([aria-checked="true"]) p,
div[data-testid="stRadio"] label:has([aria-checked="true"]) span {
    background: transparent !important;
    background-color: transparent !important;
    box-shadow: none !important;
    color: #EAF2FF !important;
    font-weight: 500 !important;
    opacity: 1 !important;
    text-shadow: none !important;
}

/* Pill menus (segmented controls) */
div[data-testid="stSegmentedControl"] button {
    background-color: rgba(255,255,255,0.05) !important;
    border: 1px solid rgba(255,255,255,0.14) !important;
    border-radius: 999px !important;
    color: #B8C6DC !important;
    letter-spacing: 0.01em !important;
}
div[data-testid="stSegmentedControl"] button,
div[data-testid="stSegmentedControl"] button * {
    font-weight: 500 !important;
    font-size: 14px !important;
    opacity: 1 !important;
}
div[data-testid="stSegmentedControl"] button:hover {
    border-color: rgba(103,232,249,0.55) !important;
    color: #EAF2FF !important;
}
div[data-testid="stSegmentedControl"] button[data-testid="stBaseButton-segmented_controlActive"] {
    background-color: rgba(103,232,249,0.16) !important;
    border-color: #67E8F9 !important;
    color: #FFFFFF !important;
}
div[data-testid="stSegmentedControl"] button[data-testid="stBaseButton-segmented_controlActive"] * {
    color: #EAF2FF !important;
    font-weight: 500 !important;
}

div[data-testid="stExpander"] {
    background-color: rgba(255,255,255,0.04) !important;
    border: 1px solid rgba(255,255,255,0.12) !important;
    border-radius: 14px !important;
}
div[data-testid="stExpander"] summary,
div[data-testid="stExpander"] details summary {
    color: #EAF2FF !important;
    font-weight: 600 !important;
}

/* Cards: frosted glass. Blur is applied only to the big page frames
   (below) so long tables and many nested boxes stay fast. */
div[data-testid="stVerticalBlockBorderWrapper"] {
    background-color: rgba(255,255,255,0.04) !important;
    border: 1px solid rgba(255,255,255,0.12) !important;
    border-radius: 20px !important;
    padding: 16px 18px 18px 18px !important;
    margin: 10px 0 16px 0 !important;
    overflow: visible !important;
    box-shadow: 0 8px 32px rgba(0,0,0,0.35) !important;
}
div[data-testid="stPlotlyChart"],
div[data-testid="stPlotlyChart"] > div {
    overflow: visible !important;
    min-height: 280px;
}
.js-plotly-plot .hoverlayer .bg,
.js-plotly-plot g.hovertext > rect:first-of-type {
    fill: #0c1829 !important;
    fill-opacity: 0.96 !important;
}
.js-plotly-plot .hoverlayer text,
.js-plotly-plot .hoverlayer tspan,
.js-plotly-plot .hoverlayer span {
    fill: #F6F4E9 !important;
    color: #F6F4E9 !important;
    -webkit-text-fill-color: #F6F4E9 !important;
}

/* Inline cards written with the old navy fills pick up the glass look too */
[style*="background:#0c1829" i],
[style*="background:#081325" i],
[style*="background:#0d1e33" i],
[style*="background:#07111f" i],
[style*="background:#0a1828" i],
[style*="background:#122540" i],
[style*="background:#06101c" i] {
    background: rgba(255,255,255,0.045) !important;
}
.js-plotly-plot [style*="background:#0c1829" i],
.js-plotly-plot [style*="background:#081325" i],
.js-plotly-plot [style*="background:#0d1e33" i],
.js-plotly-plot [style*="background:#07111f" i],
.js-plotly-plot [style*="background:#0a1828" i],
.js-plotly-plot [style*="background:#122540" i],
.js-plotly-plot [style*="background:#06101c" i] {
    background: #0c1829 !important;
    background-color: #0c1829 !important;
    color: #F6F4E9 !important;
}

.st-key-mw_nav,
.st-key-mw_nav.stVerticalBlock,
.st-key-mw_nav[data-testid="stVerticalBlock"] {
    border-color: rgba(103,232,249,0.22) !important;
    box-shadow: 0 8px 32px rgba(0,0,0,0.35) !important;
    -webkit-backdrop-filter: blur(14px);
    backdrop-filter: blur(14px);
    padding: 14px 16px 10px 16px !important;
    margin: 4px 0 14px 0 !important;
    display: flex !important;
    flex-direction: column !important;
    flex-wrap: nowrap !important;
    align-items: stretch !important;
    gap: 8px !important;
}
.st-key-mw_nav .st-key-mw_main,
.st-key-mw_nav .st-key-mw_hub,
.st-key-mw_nav .st-key-mw_map,
.st-key-mw_nav [data-testid="stButtonGroup"],
.st-key-mw_nav [data-testid="stSegmentedControl"] {
    width: 100% !important;
    flex: 0 0 auto !important;
}
.st-key-mw_nav [data-baseweb="button-group"] {
    display: flex !important;
    flex-wrap: wrap !important;
    gap: 6px !important;
    width: 100% !important;
}
.st-key-mw_nav [data-testid="stBaseButton-segmented_control"],
.st-key-mw_nav [data-testid="stBaseButton-segmented_controlActive"] {
    flex: 0 0 auto !important;
    width: auto !important;
    margin: 0 !important;
}
.st-key-mw_hub.mw-nav-hide,
.st-key-mw_map.mw-nav-hide {
    display: none !important;
    height: 0 !important;
    margin: 0 !important;
    padding: 0 !important;
    overflow: hidden !important;
    visibility: hidden !important;
}
.st-key-mw_nav_js iframe {
    position: absolute !important;
    width: 0 !important;
    height: 0 !important;
    border: 0 !important;
    overflow: hidden !important;
}
.st-key-hdr_dump_row {
    display: flex !important;
    flex-direction: row !important;
    flex-wrap: nowrap !important;
    align-items: center !important;
    gap: 10px !important;
}
.st-key-hdr_dump_row > div,
.st-key-hdr_dump_row [data-testid="stElementContainer"] {
    width: auto !important;
    flex: 0 0 auto !important;
}
.st-key-hdr_dump_row [data-testid="stButton"] button {
    padding: 2px 12px !important;
    min-height: 28px !important;
    font-size: 12px !important;
    border-radius: 999px !important;
}
.st-key-mw_page {
    border-color: rgba(103,232,249,0.20) !important;
    box-shadow: 0 8px 32px rgba(0,0,0,0.35) !important;
    -webkit-backdrop-filter: blur(14px);
    backdrop-filter: blur(14px);
    padding: 20px 22px 24px 22px !important;
    margin: 4px 0 20px 0 !important;
}
/* Inner control cards stay framed but quieter so the page card leads */
.st-key-mw_page div[data-testid="stVerticalBlockBorderWrapper"] {
    background-color: rgba(255,255,255,0.03) !important;
    box-shadow: none !important;
    margin: 8px 0 12px 0 !important;
    padding: 12px 14px 14px 14px !important;
}
.mw-menu-title {
    background: rgba(255,255,255,0.05);
    border: 1px solid color-mix(in srgb, var(--mc,#67E8F9) 45%, rgba(255,255,255,0.12));
    border-radius: 14px;
    padding: 8px 14px;
    margin: 0 0 10px 0;
    text-align: center;
    font-size: 16px;
    font-weight: 700;
    letter-spacing: 0.03em;
    color: #EAF2FF;
    box-shadow: 0 8px 32px rgba(0,0,0,0.35);
}
.mw-masthead {
    padding: 6px 0 2px;
    display: flex;
    align-items: center;
    gap: 14px;
}
.mw-mast-mark {
    width: 26px;
    height: 26px;
    border-radius: 50%;
    border: 2px solid #67E8F9;
    box-sizing: border-box;
    display: inline-block;
    flex: 0 0 auto;
}
.mw-mast-name {
    font-size: 28px;
    font-weight: 600;
    letter-spacing: .14em;
    text-transform: uppercase;
    color: #EAF2FF;
}
.mw-look-label {
    color: #9FB0C8;
    font-size: 11px;
    letter-spacing: .14em;
    text-transform: uppercase;
    margin: 8px 0 2px;
}
.st-key-mw_look_bar [data-testid="stSegmentedControl"] button {
    min-height: 32px !important;
    padding: 2px 12px !important;
}
</style>""", unsafe_allow_html=True)

# One hue per menu option. Adjacent items alternate warm / cool so they don't blend.
_TAB_COLOR = {
    "Scan Hub": "#FFD15C",
    "Stock Lookup": "#7FD4FF",
    "Bull List": "#3fbf7f",
    "Dividend Calender": "#F0A6FF",
    "Crypto Copycat": "#C8F542",
    "Macro Sim": "#FF8FA3",
    "Cascade Map": "#2DD4BF",
    "Nerd Hub": "#C8F542",
    "TOP20": "#FFD15C",
    "Top 20 Scanner": "#FFD15C",
    "Apex Flow": "#7FD4FF",
    "POC Future": "#FF8FA3",
    "ShakeOut": "#C8F542",
    "Insider Buying": "#67E8F9",
    "Insider Winners": "#9AF7C4",
    "Hybrid Screener": "#F0A6FF",
    "Ignition Scanner": "#FFB020",
    "Key Word Search": "#2DD4BF",
    "Trump Effect": "#A78BFA",
    "Elections": "#FF9B6A",
    "Undervalued": "#3fbf7f",
    "Help": "#F4F8FF",
    "Market Weather": "#7FD4FF",
    "Cascade Pressure": "#FF8FA3",
    "Cascade Sentinels": "#C8F542",
    "Forced Flows": "#F0A6FF",
    "Cascade Validation Lab": "#FFB020",
    "Lenses": "#2DD4BF",
    "Guide": "#C5D4FF",
    "Calendar": "#FFD15C",
    "Calculator": "#7FD4FF",
    "Earner tape": "#C8F542",
    "Open books": "#7FD4FF",
    "Copy vaults": "#F0A6FF",
    "Crypto Helper": "#FFB020",
}
_MENU_CAT_COLORS = {
    "mw_main": [_TAB_COLOR[k] for k in (
        "Scan Hub", "Stock Lookup", "Bull List", "Dividend Calender", "Crypto Copycat",
        "Macro Sim", "Cascade Map", "Nerd Hub", "Help")],
    "mw_hub": [_TAB_COLOR[k] for k in (
        "TOP20", "Apex Flow", "POC Future", "ShakeOut", "Insider Buying",
        "Insider Winners",
        "Hybrid Screener", "Ignition Scanner", "Key Word Search",
        "Trump Effect", "Elections", "Undervalued")],
    "mw_map": [_TAB_COLOR[k] for k in (
        "Market Weather", "Cascade Pressure", "Cascade Sentinels",
        "Forced Flows", "Cascade Validation Lab", "Guide")],
    "dc_view": [_TAB_COLOR[k] for k in ("Calendar", "Calculator", "Help")],
    "cc_view": [_TAB_COLOR[k] for k in (
        "Earner tape", "Open books", "Copy vaults", "Crypto Helper")],
}


_BANK_METAL = {
    "#ffd15c": "#C6A15B",   # brass
    "#7fd4ff": "#8A9196",   # pewter
    "#3fbf7f": "#6E7F62",   # patina
    "#f0a6ff": "#6B4423",   # walnut
    "#c8f542": "#A67C52",   # oak
    "#ff8fa3": "#6E3B2E",   # mahogany
    "#2dd4bf": "#7A8C8A",   # oxidized silver
    "#ffb020": "#B87333",   # copper
    "#a78bfa": "#5C4A3A",   # dark walnut
    "#ff9b6a": "#C47A4A",   # bronze
    "#f4f8ff": "#E4D5BE",   # ivory
    "#c5d4ff": "#B7A48A",   # leather
    "#6ee7b7": "#8A9A78",   # verdigris
    "#67e8f9": "#C6A15B",   # brass
    "#9af7c4": "#6E7F62",
    "#e8c872": "#C6A15B",
}


def _natural(color: str) -> str:
    """Pastel hues become metal, wood, or leather."""
    return _BANK_METAL.get(str(color).lower(), "#C6A15B")


def _bank_edge(color: str) -> str:
    """Private Bank borders are gold. Fortune borders are metal and wood."""
    if _look_name() == "Private Bank":
        return "#C6A15B"
    if _look_name() == "Fortune":
        return _natural(color)
    return color


def _bank_ink(color: str) -> str:
    """Pastel ink becomes metal, wood, or leather on Fortune and Private Bank."""
    if _look_name() not in ("Fortune", "Private Bank"):
        return color
    return _natural(color)


def _menu_category_css() -> str:
    rules = []
    # Glass HUD: every pill menu shares one calm look; the active pill takes the cyan accent.
    fortune_menu = _look_name() == "Fortune"
    for key in _MENU_CAT_COLORS:
        base = f".stApp .st-key-{key} [data-baseweb='button-group']"
        act = (
            f"{base} button[data-testid='stBaseButton-segmented_controlActive'],"
            f"{base} button[kind='segmented_controlActive'],"
            f"{base} button[data-selected],"
            f"{base} button[aria-checked='true'],"
            f"{base} button[aria-selected='true'],"
            f"{base} button[aria-pressed='true']"
        )
        idle = (
            f"{base} button:not([data-testid='stBaseButton-segmented_controlActive'])"
            f":not([kind='segmented_controlActive'])"
            f":not([aria-checked='true']):not([aria-pressed='true'])"
            f":not([aria-selected='true']):not([data-selected])"
        )
        if fortune_menu:
            rules.append(
                f"{idle}{{background:#F6F1E7 !important;background-color:#F6F1E7 !important;"
                "color:#5C3A1A !important;border:1px solid #C6A15B !important;"
                "border-radius:0 !important;box-shadow:none !important;}"
            )
            rules.append(
                f"{idle} *{{color:#5C3A1A !important;"
                "-webkit-text-fill-color:#5C3A1A !important;"
                "background:transparent !important;background-color:transparent !important;}"
            )
            rules.append(
                f"{idle}:hover, {idle}:focus-visible{{background:#EADBB9 !important;"
                "background-color:#EADBB9 !important;border-color:#8C6A32 !important;"
                "color:#1C1915 !important;cursor:pointer !important;z-index:2 !important;}"
            )
            rules.append(
                f"{idle}:hover *, {idle}:focus-visible *{{color:#1C1915 !important;"
                "-webkit-text-fill-color:#1C1915 !important;"
                "background:transparent !important;background-color:transparent !important;}"
            )
            rules.append(
                act + "{background:#C6A15B !important;background-color:#C6A15B !important;"
                "color:#1C1915 !important;border:1px solid #C6A15B !important;"
                "box-shadow:none !important;z-index:1 !important;}"
            )
            rules.append(
                act.replace(",", " *,") + " *{color:#1C1915 !important;"
                "-webkit-text-fill-color:#1C1915 !important;font-weight:700 !important;"
                "background:transparent !important;background-color:transparent !important;}"
            )
        else:
            bank = _look_name() == "Private Bank"
            if bank:
                idle_bg, idle_fg, idle_bd = "#121C30", "#E4C77B", "#8A9196"
                act_bg, act_fg, act_bd = "#C6A15B", "#0C1424", "#A68534"
            else:
                idle_bg, idle_fg, idle_bd = "rgba(255,255,255,0.05)", "#B8C6DC", "rgba(255,255,255,0.18)"
                act_bg, act_fg, act_bd = "rgba(103,232,249,0.45)", "#F7FEFF", "#67E8F9"
            rules.append(
                f"{idle}{{background:{idle_bg} !important;background-color:{idle_bg} !important;"
                f"color:{idle_fg} !important;border:1px solid {idle_bd} !important;}}"
            )
            rules.append(
                f"{idle} *{{color:{idle_fg} !important;-webkit-text-fill-color:{idle_fg} !important;"
                "background:transparent !important;background-color:transparent !important;}"
            )
            rules.append(
                f"{act}{{background:{act_bg} !important;background-color:{act_bg} !important;"
                f"color:{act_fg} !important;-webkit-text-fill-color:{act_fg} !important;"
                f"border:1px solid {act_bd} !important;font-weight:700 !important;}}"
            )
            rules.append(
                act.replace(",", " *,") + f" *{{color:{act_fg} !important;"
                f"-webkit-text-fill-color:{act_fg} !important;font-weight:700 !important;"
                "background:transparent !important;background-color:transparent !important;}"
            )
    rules.append(
        "[class*='_safe_ai'] label, [class*='_safe_ai'] label p, "
        "[class*='_safe_ai'] label span {"
        "color:" + _bank_ink("#9AF7C4") + " !important;font-weight:800 !important;"
        "letter-spacing:.6px !important;}"
    )
    rules.append(
        "[class*='_thatbiz'] label, [class*='_thatbiz'] label p, "
        "[class*='_thatbiz'] label span {"
        "color:" + _bank_ink("#E8C872") + " !important;font-weight:800 !important;"
        "letter-spacing:.6px !important;}"
    )
    # Section labels and Basic/Advanced choices keep their section color.
    for key, col in (
        ("apex_ui_mode", "#FFD15C"),
        ("sw_ui_mode", "#FFD15C"),
        ("poc_ui_mode", "#7FD4FF"),
        ("ig_source", "#7FD4FF"),
        ("ig_sector_preset", "#F0A6FF"),
    ):
        rules.append(
            f".st-key-{key} [data-testid='stWidgetLabel'] p,"
            f".st-key-{key} [data-testid='stWidgetLabel'] span{{"
            f"color:{_bank_ink(col)} !important;font-weight:800 !important;}}"
        )
    rules.append(
        ".mw-sec{font-weight:800;font-size:15px;letter-spacing:.03em;"
        "color:var(--sc,#FFD15C);margin:0 0 6px}"
    )
    rules.append(
        ".hub-title{background:rgba(255,255,255,0.05);"
        "border:1px solid color-mix(in srgb,var(--tc,#67E8F9) 45%,rgba(255,255,255,0.12));"
        "border-radius:20px;padding:16px 22px;margin:4px 0 14px;text-align:center;"
        "font-size:24px;font-weight:700;color:#EAF2FF;letter-spacing:.02em;"
        "box-shadow:0 8px 32px rgba(0,0,0,0.35)}"
        ".hub-title-pop{display:inline-block;margin-top:10px;padding:6px 16px;"
        "border-radius:999px;border:1px solid var(--tc,#F0A6FF);"
        "background:color-mix(in srgb,var(--tc,#F0A6FF) 18%,transparent);"
        "color:var(--tc,#F8D7FF);"
        "font-size:12px;font-weight:800;letter-spacing:.16em;"
        "text-transform:uppercase;"
        "text-shadow:0 0 8px color-mix(in srgb,var(--tc,#F0A6FF) 90%,transparent),"
        "0 0 22px color-mix(in srgb,var(--tc,#F0A6FF) 50%,transparent);"
        "box-shadow:0 0 18px color-mix(in srgb,var(--tc,#F0A6FF) 45%,transparent),"
        "inset 0 0 12px color-mix(in srgb,var(--tc,#F0A6FF) 12%,transparent)}"
    )
    rules.append(
        ".hub-sec{background:rgba(255,255,255,0.05);"
        "border:1px solid color-mix(in srgb,var(--sc,#67E8F9) 45%,rgba(255,255,255,0.12));"
        "border-radius:16px;padding:12px 18px;margin:18px 0 10px;font-size:15px;"
        "font-weight:700;color:#EAF2FF;letter-spacing:.02em;"
        "box-shadow:0 8px 32px rgba(0,0,0,0.35)}"
        ".hub-sec.lg{font-size:21px;padding:14px 20px;text-align:center}"
        ".hub-sec small{font-weight:500;font-size:12px;color:#9aa8bd;margin-left:8px}"
        ".hub-sec.lg small{font-size:14px}"
    )
    for _pk, _pc in (
        ("apex_mode_box", "#FFD15C"),
        ("apex_tf_box", "#7FD4FF"),
        ("apex_lens_box", "#C8F542"),
        ("apex_sectors_box", "#6EE7B7"),
        ("apex_cat_box", "#A78BFA"),
        ("poc_controls", "#7FD4FF"),
        ("poc_lens_box", "#C8F542"),
        ("poc_sectors_box", "#6EE7B7"),
        ("poc_cat_box", "#A78BFA"),
        ("sw_mode_box", "#FFD15C"),
        ("sw_lens_box", "#FF8FA3"),
        ("sw_sectors_box", "#6EE7B7"),
        ("sw_size_box", "#7FD4FF"),
        ("sw_cat_box", "#A78BFA"),
        ("ib_hunt_box", "#67E8F9"),
        ("ib_sectors_box", "#6EE7B7"),
        ("ib_cat_box", "#A78BFA"),
        ("t20_run", "#A78BFA"),
        ("hs_presets_box", "#C8F542"),
        ("hs_filters_box", "#7FD4FF"),
        ("hs_cat_box", "#FFB020"),
        ("ig_run_box", "#A78BFA"),
        ("ig_watch_box", "#7FD4FF"),
        ("ig_settings_box", "#C8F542"),
        ("kw_search_box", "#FFD15C"),
        ("te_search_box", "#2DD4BF"),
        ("el_mode_box", "#FFD15C"),
        ("el_cat_box", "#A78BFA"),
    ):
        rules.append(
            f".st-key-{_pk}{{border-color:rgba(255,255,255,0.12) !important;"
            f"border-left:3px solid {_bank_edge(_pc)} !important;"
            f"box-shadow:0 8px 32px rgba(0,0,0,0.35) !important}}"
        )
    for _slug, _pc in (
        ("_az_range", "#7FD4FF"),
        ("_az_perf", "#6EE7B7"),
        ("_az_tech", "#F0A6FF"),
        ("_az_short", "#FF8FA3"),
        ("_az_earn", "#FFD15C"),
        ("_az_div", "#2DD4BF"),
        ("_az_value", "#C8F542"),
        ("_az_health", "#A78BFA"),
        ("_az_scan", "#C5D4FF"),
        ("_az_insider", "#67E8F9"),
    ):
        rules.append(
            f'[class*="{_slug}"]{{border-left:3px solid {_bank_edge(_pc)} !important;'
            f"border-radius:10px}}"
        )
    look = _look_name()
    if look == "Fortune":
        idle_bg, idle_fg, idle_bd = "#F6F1E7", "#5C3A1A", "#C6A15B"
        act_bg, act_fg, act_bd = "#C6A15B", "#1C1915", "#8C6A32"
    elif look == "Private Bank":
        idle_bg, idle_fg, idle_bd = "#121C30", "#E4C77B", "#8A9196"
        act_bg, act_fg, act_bd = "#C6A15B", "#0C1424", "#A68534"
    else:
        idle_bg, idle_fg, idle_bd = "rgba(255,255,255,0.05)", "#B8C6DC", "rgba(255,255,255,0.18)"
        act_bg, act_fg, act_bd = "rgba(103,232,249,0.45)", "#F7FEFF", "#67E8F9"
    # Every pill bar, including the look switch and bars that are not in the menu map.
    # Streamlit 1.55 uses stButtonGroup; newer builds use stSegmentedControl.
    for scope in (
        ".stApp .st-key-mw_look_bar [data-baseweb='button-group']",
        ".stApp [data-testid='stButtonGroup']",
        ".stApp [data-testid='stSegmentedControl']",
        ".stApp [data-baseweb='tab-list']",
    ):
        idle = (
            f"{scope} button:not([kind='segmented_controlActive'])"
            f":not([data-testid='stBaseButton-segmented_controlActive'])"
            f":not([aria-selected='true']):not([aria-checked='true'])"
            f":not([aria-pressed='true']):not([data-selected])"
        )
        act = (
            f"{scope} button[kind='segmented_controlActive'],"
            f"{scope} button[data-testid='stBaseButton-segmented_controlActive'],"
            f"{scope} button[data-selected],"
            f"{scope} button[aria-checked='true'],"
            f"{scope} button[aria-pressed='true'],"
            f"{scope} button[aria-selected='true'],"
            f"{scope} [role='tab'][aria-selected='true']"
        )
        rules.append(
            f"{idle}{{background:{idle_bg} !important;background-color:{idle_bg} !important;"
            f"color:{idle_fg} !important;border-color:{idle_bd} !important;}}"
        )
        rules.append(
            f"{idle} *{{color:{idle_fg} !important;-webkit-text-fill-color:{idle_fg} !important;"
            "background:transparent !important;}"
        )
        rules.append(
            f"{act}{{background:{act_bg} !important;background-color:{act_bg} !important;"
            f"color:{act_fg} !important;-webkit-text-fill-color:{act_fg} !important;"
            f"border-color:{act_bd} !important;font-weight:700 !important;}}"
        )
        rules.append(
            act.replace(",", " *,") + f" *{{color:{act_fg} !important;"
            f"-webkit-text-fill-color:{act_fg} !important;font-weight:700 !important;"
            "background:transparent !important;background-color:transparent !important;}"
        )
    return "\n".join(rules)


st.markdown("<style>" + _menu_category_css() + "</style>", unsafe_allow_html=True)
_look_extra = _look_css(_look_name())
if _look_extra:
    st.markdown("<style>" + _look_extra + "</style>", unsafe_allow_html=True)


# ── help texts (every ❓ icon in the app reads from here) ─────────────
HELP = {
    "impulse": "Flow impulse = the node's 5-day return expressed as a z-score "
        "against its own trailing 126 sessions. z > +1.25 means money is "
        "entering this node unusually fast; z < -1.25 means it's leaving. "
        "It measures 'is this move abnormal FOR THIS ASSET', not just 'is it up'.",
    "edge_ic": "Edge IC (information coefficient) = Spearman rank correlation "
        "between the source's impulse today and the target's return over the "
        "NEXT 10 sessions, measured on the trailing year. Positive: they move "
        "together with a lag. Negative: source up historically means target "
        "down. |IC| ≥ 0.13 required to draw an edge. 0.05 is faint, 0.15 is "
        "solid, 0.30 is a highway.",
    "hit_rate": "Of all past days when the source's impulse fired this hard, "
        "the % of times the target actually moved in the forecast direction "
        "over the next 10 sessions. 50% = coin flip; 65%+ is a real tilt. "
        "Based on a limited sample — treat 8 observations of 75% as weaker "
        "evidence than 60 observations of 62%.",
    "edges_metric": "Number of statistically meaningful lead-lag relationships "
        "('storm tracks') found between all node pairs on the trailing year "
        "of data. Re-estimated fresh — old regimes' edges expire.",
    "waves_metric": "Nodes whose flow impulse currently exceeds ±1.25 z — "
        "money is entering or leaving them abnormally fast right now. These "
        "are the fronts currently on the map.",
    "forecasts_metric": "Every downstream (target) call generated by the "
        "active waves via the edge list. One wave can light up several "
        "targets; several waves can agree on one target — agreement is "
        "conviction.",
    "netliq": "Net US Liquidity = Fed balance sheet (WALCL) minus the "
        "Treasury General Account minus overnight reverse repo. It's the "
        "cash actually available to the financial system. Rising = fuel for "
        "asset prices; draining = rallies run out of gas. Source: FRED, daily/weekly.",
    "netliq_d": "Change in Net US Liquidity over the last 21 trading days, "
        "in billions. The direction matters more than the level.",
    "hy": "High-yield credit spread (ICE BofA HY OAS): the extra yield junk "
        "bonds pay over Treasuries. It's the market's blood pressure — "
        "rising spreads mean lenders are scared (risk-off), falling spreads "
        "mean credit is easy (risk-on). Credit usually smells trouble before "
        "stocks do.",
    "hy_d": "Change in the HY spread over 21 trading days, in basis points. "
        "Negative (tightening) is risk-on.",
    "stables": "Total USD stablecoin supply (USDT, USDC, etc.). Stablecoins "
        "are dollars parked ON crypto exchanges — literally dry powder "
        "waiting to buy. Supply growth has historically led crypto rallies. "
        "Source: DefiLlama, daily.",
    "stables_d": "Stablecoin supply change over 21 days, in billions. "
        "Printing = buyers loading; burning = money leaving the arena.",
    "gauge": "Composite of the three pressure components: liquidity "
        "direction + stablecoin direction + credit-spread direction. "
        "+3 (all supportive) to -3 (all draining). High pressure doesn't say "
        "WHAT goes up — it says waves that start will travel farther.",
    "sentinel_why": "Sentinels are chosen for speed and trading hours, not "
        "importance: Bitcoin/Ethereum trade 24/7 with no circuit breakers "
        "(pure liquidity canaries — the weekend knows things about Monday); "
        "the yen is the carry-trade thermometer (yen surging = leverage "
        "unwinding globally); copper and gold split growth vs fear; "
        "oil is the fast energy-shock tell and natural gas is the fast "
        "US electricity tell (UNG is a shock gauge — futures roll eats it, "
        "so read the jump, don't own it); "
        "semiconductors are the equity market's nervous system; high-yield "
        "credit sniffs stress first; VIX is the price of insurance itself.",
    "sig_col": "🔥 surging / 🧊 dumping = the impulse z crossed ±1.25. A "
        "firing sentinel is a wave ENTERING the map — check the Cascade tab "
        "for where that wave historically travels next.",
    "periods": "Number of independent weekly walk-forward tests. Each one "
        "re-estimated the whole edge graph using only data available at that "
        "moment, then graded the forecasts against what actually happened.",
    "mean_fwd": "Average realised 10-session return of the top-5 forecast "
        "targets (direction-adjusted: DOWN calls profit when the target "
        "falls). The delta underneath is the edge over simply holding "
        "everything.",
    "beat": "Share of weekly tests where the forecasts beat the equal-weight "
        "universe. Above ~55% consistently is meaningful; 50% is darts.",
    "sharpe": "Return per unit of volatility, annualised (higher = smoother "
        "ride). Shown as strategy / universe so you can see if forecasts add "
        "anything beyond market exposure.",
    "honesty": "The sample is split in half by time. A real signal earns "
        "excess in BOTH halves; a curve-fit earns it all in one. This split "
        "has killed prettier backtests than this one — respect it.",
    "price_range": "High and low of the same bars the chart uses, over the "
        "lookback you pick. 1 month ≈ 21 sessions, 1 year ≈ 252. The bar is "
        "where the live price sits in that window — 100% = at the high. "
        "Changing the lookback recomputes instantly; it does not re-download.",
    "biz_summary": "Company Overview and Business Summary come from the same "
        "live Yahoo profile the IGNITION Analyze tab uses. Description and "
        "governance scores are not ratings — they do not change the analog "
        "forecast or the analyzer scores.",
    "macro_lens": "A playbook overlaid on a ranking, including Felix. Off = no tilt. "
        "Auto = the live regime, shrunk when the tape does not confirm the "
        "lead sector. A named lens applies the full sector + industry book "
        "— it does not change the Felix score, cascade score, analog odds, "
        "or APEX gates. Full win/lose playbooks live in Help, under Lenses.",
}

CREATOR_NAME = "AIupscale"
CREATOR_URL = "https://aiupscalellc.netlify.app/donate"
try:
    from mw_paths import bundle_dir as _bundle_dir
except ImportError:
    def _bundle_dir() -> str:
        return os.path.dirname(os.path.abspath(__file__))
LOGO_PATH = os.path.join(_bundle_dir(), "assets", "aiupscale_logo.png")


@st.cache_data(max_entries=1)
def _logo_b64() -> str:
    if not os.path.isfile(LOGO_PATH):
        return ""
    import base64
    with open(LOGO_PATH, "rb") as _lf:
        return base64.b64encode(_lf.read()).decode()


def _clickable_logo(width: int = 150) -> None:
    """AI Upscale logo linking to the donate page."""
    encoded = _logo_b64()
    if not encoded:
        return
    st.markdown(
        f'<a href="{CREATOR_URL}" target="_blank" rel="noopener noreferrer">'
        f'<img src="data:image/png;base64,{encoded}" width="{width}" '
        f'style="cursor:pointer;" alt="{CREATOR_NAME}"></a>',
        unsafe_allow_html=True,
    )


ACCENT = "#67E8F9"
MIX_COLOR = "#E87722"   # "either way" / mixed news keeps its amber meaning
GREEN = "#3fbf7f"       # money green: OK, Strong, Bull, up %
RED = "#9E1B2F"         # blood red: Weak, Bear, down %
DIM = "#9aa8bd"
_LOOK_INK = {
    "Fortune": ("#8A6A2F", "#7A756C"),
    "Private Bank": ("#E0C37A", "#C0C0C0"),
}
if _look_name() in _LOOK_INK:
    ACCENT, DIM = _LOOK_INK[_look_name()]
if _look_name() in ("Fortune", "Private Bank"):
    MIX_COLOR = "#3fbf7f"


def _fq_on() -> bool:
    return _look_name() == "Fortune"


def _fq_bg() -> str:
    return "#FFFCF6" if _fq_on() else "#0c1829"


def _fq_chip() -> str:
    return "#F3EBDD" if _fq_on() else "#081325"


def _fq_ink() -> str:
    return "#2C2416" if _fq_on() else "#d7e0ec"


def _fq_muted() -> str:
    return "#5C5346" if _fq_on() else DIM


def _fq_line() -> str:
    return "#E3D5BE" if _fq_on() else "#1d2b40"


def _fq_line2() -> str:
    return "#C6A15B" if _fq_on() else "#3d6a94"
_DF_WIDTH = "content"   # size dataframe columns to cell contents; no leftover pad


def _css_sign(v, pos_good=True, dead=0.0):
    """Green when the number is good, red when bad, dim when ~neutral."""
    try:
        v = float(v)
    except (TypeError, ValueError):
        return ""
    if not np.isfinite(v) or abs(v) <= dead:
        ink = "#5C5346" if _look_name() == "Fortune" else DIM
        return f"color:{ink}"
    good = (v > 0) if pos_good else (v < 0)
    return f"color:{GREEN};font-weight:600" if good else f"color:{RED};font-weight:600"


_HEALTH_GREENS = (
    "#143028", "#18362C", "#1C3E32", "#214838",
    "#27543E", "#2E6246", "#35714E", "#3C8158",
    "#3A9462", "#3AAB70", "#3fbf7f",
)


def _health_shade(text) -> str:
    """More filled blocks, or a stronger word, means a brighter money green."""
    s = str(text or "")
    n = s.count("█")
    if n <= 0:
        if "Strong" in s:
            n = 8
        elif "OK" in s:
            n = 5
        elif "Weak" in s:
            n = 2
    return _HEALTH_GREENS[max(0, min(10, n))]


def _css_health_lbl(v):
    s = str(v or "")
    if "Weak" in s:
        return f"color:{RED};font-weight:600"
    if "█" in s or "Strong" in s or "OK" in s:
        return f"color:{_health_shade(s)};font-weight:600"
    return f"color:{_fq_muted()}"


def _css_cs_trend(v, shade=None):
    s = str(v or "").lower()
    if "bull" in s:
        return f"color:{shade or GREEN};font-weight:700"
    if "bear" in s:
        return f"color:{RED};font-weight:600"
    if "mixed" in s:
        return f"color:{shade or GREEN};font-weight:600"
    return f"color:{_fq_muted()}"


def _css_fav(v):
    s = str(v or "")
    if "★" in s:
        return "color:#F5C542;font-weight:700"
    return f"color:{_fq_muted()}"


def _css_earn_cell(v):
    s = str(v or "").strip()
    if not s or s in ("—", "Done"):
        return f"color:{_fq_muted()}"
    if s.startswith("Today"):
        return f"color:{RED};font-weight:600"
    try:
        n = int(s.split("d", 1)[0])
    except (TypeError, ValueError):
        return ""
    if n <= 7:
        return f"color:{RED};font-weight:600"
    if n <= 21:
        return f"color:{MIX_COLOR};font-weight:600"
    return f"color:{GREEN};font-weight:600"


def _css_hit(v):
    """Hit rates: >=60% real tilt (green), 50-60 lukewarm (dim), <50 bad (red)."""
    try:
        v = float(v)
    except (TypeError, ValueError):
        return ""
    if not np.isfinite(v):
        return f"color:{_fq_muted()}"
    if v >= 0.60:
        return f"color:{GREEN};font-weight:600"
    if v >= 0.50:
        return f"color:{_fq_muted()}"
    return f"color:{RED};font-weight:600"

def _dump_header_line() -> str:
    """One-line nightly dump count + completeness for the page header."""
    try:
        cov = ce.dump_coverage() if hasattr(ce, "dump_coverage") else None
    except Exception:
        return "Nightly dump · not loaded yet"
    if not cov or not cov.get("loaded") or not cov.get("n"):
        return "Nightly dump · not loaded yet"
    bits = [f"{int(cov['n']):,} stocks"]
    pct = cov.get("pct")
    try:
        if pct is not None and np.isfinite(float(pct)):
            bits.append(f"{float(pct):.0f}% complete")
    except (TypeError, ValueError):
        pass
    asof = str(cov.get("asof") or "").strip()
    if asof:
        bits.append(f"as of {asof}")
    return "Nightly dump · " + " · ".join(bits)


_hl, _ht = st.columns([1, 6], vertical_alignment="center")
with _hl:
    _clickable_logo(140)
with _ht:
    st.markdown(
        '<div class="mw-masthead">'
        '<span class="mw-mast-mark"></span>'
        '<span class="mw-mast-name">Money Maker</span>'
        '</div>',
        unsafe_allow_html=True)
    _dump_line = _dump_header_line()
    _dump_ink = {"Fortune": "#5C5346", "Private Bank": "#A7A297"}.get(
        _look_name(), "#9FB0C8")
    with st.container(key="hdr_dump_row"):
        st.markdown(
            f'<div style="color:{_dump_ink};font-size:12px;margin:0;white-space:nowrap;font-family:\'JetBrains Mono\',monospace;">'
            f"{_dump_line}</div>",
            unsafe_allow_html=True)
        if st.button("Load stock info", key="hdr_load_dump",
                     help="Download the latest nightly dump. Scanners and "
                          "this header then use that file."):
            with st.spinner("Loading latest nightly dump…"):
                _new_dump = None
                try:
                    _new_dump = ce.refresh_dump(force=True)
                except Exception as _de:
                    log_exc("hdr_load_dump", _de)
                st.session_state["_mw_clear_dump"] = True
            if _new_dump is not None:
                try:
                    st.toast(f"Dump loaded · as of {pd.Timestamp(_new_dump).date()}")
                except Exception:
                    pass
            else:
                try:
                    st.toast("Could not refresh the nightly dump")
                except Exception:
                    pass
            st.rerun()
        if st.session_state.get("mw_desk") not in ("Basic", "Advanced"):
            st.session_state["mw_desk"] = "Basic"
        if hasattr(st, "segmented_control"):
            st.segmented_control(
                "Desk", ["Basic", "Advanced"], key="mw_desk",
                label_visibility="collapsed",
                help="Basic hides Crypto Copycat, Cascade Map, Bull List, "
                     "Insider Winners, Key Word Search, Trump Effect, and "
                     "Elections, and does not load those tabs.")
        else:
            st.radio("Desk", ["Basic", "Advanced"], horizontal=True,
                     key="mw_desk", label_visibility="collapsed")

st.markdown('<div class="mw-look-label">Look</div>', unsafe_allow_html=True)
with st.container(key="mw_look_bar"):
    if hasattr(st, "segmented_control"):
        st.segmented_control(
            "Look", list(_LOOK_OPTIONS), key="mw_look",
            label_visibility="collapsed",
            help="Neon Dream is the glass look. Fortune and Private Bank restyle the page. This browser keeps the choice.")
    else:
        st.radio("Look", list(_LOOK_OPTIONS), horizontal=True, key="mw_look",
                 label_visibility="collapsed")
_embed_html(
    """<script>
(function () {
  var doc = (window.parent && window.parent.document) ? window.parent.document : document;
  var bar = doc.querySelector(".st-key-mw_look_bar");
  if (!bar) return;
  var buttons = bar.querySelectorAll("button");
  function label(b) { return (b.innerText || "").replace(/\\s+/g, " ").trim(); }
  function save(name) {
    if (!name) return;
    var c = "mw_look=" + encodeURIComponent(name) + ";path=/;max-age=31536000;SameSite=Lax";
    document.cookie = c;
    try { doc.cookie = c; } catch (e) {}
  }
  buttons.forEach(function (b) {
    if (b.dataset.mwLookSave) return;
    b.dataset.mwLookSave = "1";
    b.addEventListener("click", function () { save(label(b)); });
  });
  buttons.forEach(function (b) {
    var id = b.getAttribute("data-testid") || "";
    if (id.indexOf("Active") >= 0) save(label(b));
  });
})();
</script>""",
    height=0,
)


# ── data ─────────────────────────────────────────────────────────────
# Held on the cascade_engine module, which Streamlit does not re-import
# between tab clicks. st.cache_data copies its return value on every call,
# and copying the multi-year node panel was the pause between tabs.


def _run_memo() -> dict:
    box = getattr(ce, "_run_memo", None)
    if not isinstance(box, dict):
        box = {"hist": None, "pressure": None}
        ce._run_memo = box
    return box


def _clear_fn_cache(*fns) -> None:
    """Drop specific Streamlit caches. A full clear throws away every scan."""
    for fn in fns:
        clear = getattr(fn, "clear", None)
        if callable(clear):
            try:
                clear()
            except Exception:
                pass


def _clear_dump_caches() -> None:
    _clear_fn_cache(
        _followers, _drivers, _wl_health_map, _wl_cs_trend_map, _scan_earn_map,
        _sector_flow, _hot_sectors, _mega_scan, _felix_scan, _forecast_scan,
        _forecast_all, _news_tags, _keyword_scan, _insider_buy_scan,
        _insider_win_board, _macro_sim_bundle,
    )


def _clear_history_caches() -> None:
    _clear_fn_cache(_edges, _mega_scan, _forecast_scan, _forecast_all, _macro_advice)


def _drop_run_memo() -> None:
    box = _run_memo()
    box["hist"] = None
    box["pressure"] = None
    try:
        st.session_state.pop("_gauge_cache", None)
    except Exception:
        pass


def _history():
    box = _run_memo()
    if box["hist"] is not None:
        return box["hist"]
    df = ce.fetch_history()
    box["hist"] = df
    return df


@st.cache_data(ttl=3600, max_entries=2, show_spinner=False)
def _edges(key: str):
    return ce.estimate_edges(_history())


def _pressure():
    box = _run_memo()
    if box["pressure"] is not None:
        return box["pressure"]
    p = ce.pressure_system()
    box["pressure"] = p
    return p


@st.cache_data(ttl=86400, max_entries=1, show_spinner=False)
def _earnings():
    return ce.upcoming_earnings(ce.BUYBACK_TITANS)


@st.cache_data(ttl=10800, max_entries=6, show_spinner="Loading the 5,700-stock nightly dump for follower analysis…")
def _followers(node: str, asof: str):
    return ce.fastest_followers(node, _history())


def _analog_library(asof: str):
    """Use the in-process dump cache — a second Streamlit pickle doubles RAM."""
    return ce._feature_panels()


@st.cache_data(ttl=10800, max_entries=8, show_spinner=False)
def _drivers(tk: str, asof: str):
    _hist = _analyzer(tk, asof)[1]
    _nodes = _history()
    if (_hist is None or _hist.empty) and tk in _nodes.columns:
        _hist = pd.DataFrame({"Close": _nodes[tk].dropna()})
    dr = ce.upstream_drivers(tk, _nodes, hist=_hist)
    if not dr.empty:
        dr = dr[dr.node != tk].reset_index(drop=True)   # a node can't drive itself
    return dr


@st.cache_data(ttl=1800, max_entries=32, show_spinner=False)
def _tk_earnings(tk: str, ver: str = "v4"):
    tk = str(tk or "").strip().upper()
    fn = getattr(ce, "watchlist_earnings_dates", None)
    if callable(fn) and tk:
        got = fn([tk]) or {}
        return {str(k).strip().upper(): v for k, v in got.items()}
    got = ce.upcoming_earnings([tk]) if tk else {}
    return {str(k).strip().upper(): v for k, v in (got or {}).items()}


@st.cache_data(ttl=1800, max_entries=4, show_spinner=False)
def _wl_earn_map(tks: tuple, ver: str = "v2"):
    """Dump and disk dates only. A watchlist must not wait on Yahoo per name."""
    fn = getattr(ce, "watchlist_earnings_dates", None)
    if fn is None:
        raw = ce.scan_earnings_dates(list(tks)) if tks and hasattr(ce, "scan_earnings_dates") else {}
        return {str(k).strip().upper():
                (v.isoformat() if hasattr(v, "isoformat") else str(v))
                for k, v in (raw or {}).items()}
    try:
        return fn(list(tks), live=False) or {}
    except TypeError:
        return fn(list(tks)) or {}


@st.cache_data(ttl=1800, max_entries=6, show_spinner=False)
def _scan_earn_map(tks: tuple, ver: str = "v2"):
    """Dump/disk earnings only — scans must not wait on Yahoo per ticker."""
    fn = getattr(ce, "scan_earnings_dates", None)
    if callable(fn):
        return fn(list(tks)) or {}
    fn = getattr(ce, "watchlist_earnings_dates", None)
    if not callable(fn):
        return {}
    try:
        return fn(list(tks), live=False) or {}
    except TypeError:
        return fn(list(tks)) or {}


@st.cache_data(ttl=1800, max_entries=4, show_spinner=False)
def _wl_health_map(tks: tuple, ver: str = "v1"):
    fn = getattr(ce, "watchlist_health_rows", None)
    if fn is None:
        return {}
    return fn(list(tks)) or {}


@st.cache_data(ttl=25, max_entries=8, show_spinner=False)
def _wl_cs_trend_map(tks: tuple, ver: str = "v2", prices: tuple = ()):
    """Clean Setup for each ticker, on the same bars as the lookup chart."""
    fn = getattr(ce, "clean_setup_trends", None)
    if callable(fn):
        px = {str(k).upper(): v for k, v in (prices or ())}
        return fn(list(tks or ()), prices=px or None) or {}
    out = {}
    for raw in tks or ():
        t = str(raw).strip().upper()
        if not t:
            continue
        try:
            df = ce.dump_ohlcv(t)
            close = df["Close"] if df is not None and not getattr(df, "empty", True) else None
            key = _lk_cs_trend_of(close)
        except Exception:
            key = ""
        out[t] = {"bull": "▲ Bull", "bear": "▼ Bear", "mixed": "— Mixed"}.get(key, "—")
    return out


@st.cache_data(ttl=1800, max_entries=96,
               show_spinner="Running the full analyzer chain (Alpaca → Yahoo → dump)…")
def _analyzer(tk: str, asof: str, ver: str = ce.ENGINE_VERSION, eps_ver: str = "v7"):
    return ce.fetch_analyzer(tk)


@st.cache_data(ttl=1800, max_entries=16, show_spinner=False)
def _lookup_news(tk: str, name: str = ""):
    """Yahoo + Google News RSS headlines, tagged up/down."""
    return ce.fetch_lookup_news(tk, name)


@st.cache_data(ttl=1800, max_entries=16, show_spinner=False)
def _lookup_cats(tk: str, sector: str = ""):
    fn = getattr(ce, "lookup_catalysts", None) or ce.ticker_catalysts
    return fn(tk, sector)


@st.cache_data(ttl=1800, max_entries=16, show_spinner="Fetching company profile…")
def _yf_info(tk: str) -> dict:
    """Live Yahoo profile — same pull as IGNITION's Analyze a Stock tab.

    One try. A rate-limited stub is usually 1–2 keys; a real response has
    quoteType/symbol or at least 5 fields. The nightly dump's `_analyzer`
    pack does not store longBusinessSummary, so this is the source the
    Analyze tab actually uses for the write-up.
    """
    os.environ.setdefault("YF_DISABLE_CURL_CFFI", "1")
    try:
        from mw_yf import yf_call, cooling
        import yfinance as yf
        if cooling():
            return {}
        stock = yf_call(lambda: yf.Ticker(str(tk).strip().upper()))
        fetched = yf_call(lambda: stock.info or {}) or {}
        if (fetched.get("quoteType") or fetched.get("symbol")
                or len(fetched) >= 5):
            return fetched
        return fetched
    except Exception:
        return {}


def _lk_pct_held(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    if not np.isfinite(x) or x < 0:
        return None
    return x * 100.0 if x <= 1.5 else x


def _lk_insider_action(text, transaction="") -> str:
    blob = f"{transaction or ''} {text or ''}".strip().lower()
    if not blob:
        return "Grant"
    if "gift" in blob:
        return "Gift"
    if "sale" in blob or "sell" in blob:
        return "Sell"
    if "purchase" in blob or "buy" in blob:
        return "Buy"
    if "award" in blob or "grant" in blob:
        return "Award"
    if "exercise" in blob or "conversion" in blob or "option" in blob:
        return "Exercise"
    return (str(transaction).strip() or "Other")[:16]


def _lk_name_hits(query: str):
    """Match a Stock Lookup query to a ticker, a company name, or a short list.

    Exact tickers open immediately. One name match does too. Several matches
    stay in the list so the person can pick the right company.
    """
    q = " ".join(str(query or "").split())
    if not q:
        return "", []
    qu = q.upper()
    ql = q.lower()
    rows = []
    try:
        fn = getattr(ce, "_keyword_corpus", None)
        rows = list(fn() or []) if callable(fn) else []
    except Exception:
        rows = []
    exact = None
    hits = []
    for r in rows:
        tk = str(r.get("ticker") or "").strip().upper()
        if not tk:
            continue
        name = str(r.get("name") or "").strip() or tk
        hay = str(r.get("hay_name") or f"{tk} {name}").lower()
        item = {"ticker": tk, "name": name, "sector": str(r.get("sector") or "")}
        if tk == qu:
            exact = item
            break
        name_l = name.lower()
        if len(ql) >= 2 and (name_l.startswith(ql) or (len(qu) >= 2 and tk.startswith(qu))):
            hits.append(item)
        elif len(ql) >= 3 and ql in hay:
            hits.append(item)
    if exact:
        return exact["ticker"], []

    def _rank(item):
        name_l = item["name"].lower()
        tk = item["ticker"]
        if name_l == ql:
            bucket = 0
        elif tk.startswith(qu):
            bucket = 1
        elif name_l.startswith(ql):
            bucket = 2
        else:
            bucket = 3
        return (bucket, len(name_l), tk)

    hits.sort(key=_rank)
    hits = hits[:20]
    if len(hits) == 1:
        return hits[0]["ticker"], []
    if hits:
        return "", hits
    if (" " not in q and len(qu) <= 12
            and all(c.isalnum() or c in "-." for c in qu)):
        return qu, []
    return "", []


def _css_insider_act(v):
    s = str(v or "").strip().lower()
    if s == "buy":
        return f"color:{GREEN};font-weight:600"
    if s == "sell":
        return f"color:{RED};font-weight:600"
    ink = "#5C5346" if _look_name() == "Fortune" else DIM
    return f"color:{ink}"


def _lk_owner_fold(name: str) -> str:
    import unicodedata
    s = unicodedata.normalize("NFKD", str(name or ""))
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"[^a-z0-9 ]+", " ", s.lower())
    return re.sub(r"\s+", " ", s).strip()


def _lk_owner_key(name: str) -> str:
    s = _lk_owner_fold(name)
    for w in ("the", "inc", "llc", "ltd", "corp", "corporation", "co", "lp",
              "llp", "plc", "na", "company", "group", "holdings", "advisors",
              "advisers", "management", "fund", "funds"):
        s = re.sub(rf"\b{w}\b", " ", s)
    return re.sub(r"\s+", " ", s).strip()


# Sitting U.S. Senate (119th Congress). First and last name must both match.
_SENATORS = (
    ("alsobrooks", "angela"), ("baldwin", "tammy"), ("banks", "jim"),
    ("barrasso", "john"), ("bennet", "michael"), ("blackburn", "marsha"),
    ("blumenthal", "richard"), ("blunt rochester", "lisa"),
    ("booker", "cory"), ("boozman", "john"), ("britt", "katie"),
    ("budd", "ted"), ("cantwell", "maria"), ("capito", "shelley"),
    ("cassidy", "bill"), ("collins", "susan"), ("coons", "chris"),
    ("cornyn", "john"), ("cortez masto", "catherine"), ("cotton", "tom"),
    ("cramer", "kevin"), ("crapo", "mike"), ("cruz", "ted"),
    ("curtis", "john"), ("daines", "steve"), ("duckworth", "tammy"),
    ("durbin", "dick"), ("ernst", "joni"),
    ("fetterman", "john"), ("fischer", "deb"), ("gallego", "ruben"),
    ("gillibrand", "kirsten"), ("graham", "lindsey"), ("grassley", "chuck"),
    ("hagerty", "bill"), ("hassan", "maggie"), ("hawley", "josh"),
    ("heinrich", "martin"), ("hickenlooper", "john"), ("hirono", "mazie"),
    ("hoeven", "john"), ("husted", "jon"), ("hyde smith", "cindy"),
    ("johnson", "ron"), ("justice", "jim"), ("kaine", "tim"),
    ("kelly", "mark"), ("kennedy", "john"), ("kim", "andy"),
    ("king", "angus"), ("klobuchar", "amy"), ("lankford", "james"),
    ("lee", "mike"), ("lujan", "ben"), ("lummis", "cynthia"),
    ("markey", "ed"), ("marshall", "roger"), ("mcconnell", "mitch"),
    ("mccormick", "dave"), ("merkley", "jeff"),
    ("moody", "ashley"), ("moran", "jerry"), ("moreno", "bernie"),
    ("mullin", "markwayne"), ("murkowski", "lisa"), ("murphy", "chris"),
    ("murray", "patty"), ("ossoff", "jon"), ("padilla", "alex"),
    ("paul", "rand"), ("peters", "gary"), ("reed", "jack"),
    ("ricketts", "pete"), ("risch", "jim"), ("rosen", "jacky"),
    ("rounds", "mike"), ("sanders", "bernie"), ("schatz", "brian"),
    ("schiff", "adam"), ("schmitt", "eric"), ("schumer", "chuck"),
    ("scott", "rick"), ("scott", "tim"), ("shaheen", "jeanne"),
    ("sheehy", "tim"), ("slotkin", "elissa"), ("smith", "tina"),
    ("sullivan", "dan"), ("thune", "john"), ("tillis", "thom"),
    ("tuberville", "tommy"), ("van hollen", "chris"), ("warner", "mark"),
    ("warnock", "raphael"), ("warren", "elizabeth"), ("welch", "peter"),
    ("whitehouse", "sheldon"), ("wicker", "roger"), ("wyden", "ron"),
    ("young", "todd"),
)


_FIRST_AKA = {
    "dick": ("richard",), "richard": ("dick",),
    "chuck": ("charles",), "charles": ("chuck",),
    "maggie": ("margaret",), "ed": ("edward",), "edward": ("ed", "ted"),
    "chris": ("christopher",), "christopher": ("chris",),
    "mike": ("michael",), "michael": ("mike",),
    "bill": ("william",), "william": ("bill",),
    "tom": ("thomas",), "thom": ("thomas", "tom"), "thomas": ("tom", "thom"),
    "dave": ("david",), "david": ("dave",),
    "steve": ("steven",), "steven": ("steve",),
    "jim": ("james",), "james": ("jim",),
    "ben": ("benjamin",), "benjamin": ("ben",),
    "jon": ("jonathan",), "jonathan": ("jon",),
    "ted": ("theodore", "edward", "rafael"), "rafael": ("ted",),
    "katie": ("kathryn", "kate"), "patty": ("patricia",),
    "liz": ("elizabeth",), "elizabeth": ("liz",),
}


def _lk_first_hit(need: str, tokens: set) -> bool:
    if need in tokens:
        return True
    return any(aka in tokens for aka in _FIRST_AKA.get(need, ()))


def _lk_owner_flag(name: str, title: str = "") -> str:
    fn = getattr(ce, "insider_buyer_flag", None)
    if callable(fn):
        got = fn(name, title)
        if got:
            return got
    low = _lk_owner_fold(name)
    if re.search(r"\btrump\b", low):
        return "Trump"
    if "blackrock" in low or "black rock" in low or "ishares" in low:
        return "BlackRock"
    if "vanguard" in low:
        return "Vanguard"
    if "state street" in low or "statestreet" in low or re.search(r"\bssga\b", low):
        return "State Street"
    tokens = set(low.replace("-", " ").split())
    for last, first in _SENATORS:
        lt = last.replace("-", " ").split()
        ft = first.replace("-", " ").split()
        if lt and ft and all(t in tokens for t in lt) and all(_lk_first_hit(t, tokens) for t in ft):
            return "Senate"
    return ""


def _lk_owner_bucket(name: str, flag: str) -> str:
    if flag in ("BlackRock", "Vanguard", "State Street", "Trump"):
        return flag.lower()
    return _lk_owner_key(name) or _lk_owner_fold(name)


def _css_owner_flag(v):
    if str(v or "").strip() and str(v).strip() != "—":
        ink = "#8A6A2F" if _look_name() == "Fortune" else ACCENT
        return f"color:{ink};font-weight:600"
    ink = "#5C5346" if _look_name() == "Fortune" else DIM
    return f"color:{ink}"


def _lk_parse_num(v):
    if v is None or (isinstance(v, float) and not np.isfinite(v)):
        return None
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    s = str(v).strip()
    if not s or s in ("—", "-", "--", "n/a", "na", "none"):
        return None
    neg = s.startswith("(") and s.endswith(")")
    s = s.replace("$", "").replace(",", "").replace("%", "").replace("(", "").replace(")", "").strip()
    try:
        x = float(s)
    except (TypeError, ValueError):
        return None
    if not np.isfinite(x):
        return None
    return -x if neg else x


def _lk_df_col(df, *names):
    if df is None or not hasattr(df, "columns"):
        return None
    cols = {str(c).strip().lower().replace("_", " "): c for c in df.columns}
    for n in names:
        hit = cols.get(str(n).strip().lower().replace("_", " "))
        if hit is not None:
            return hit
    return None


def _lk_nasdaq(path: str):
    fn = getattr(ce, "_nasdaq_api", None)
    if not callable(fn):
        return None
    try:
        return fn(path)
    except Exception as e:
        log_exc(f"lookup_nasdaq.{path}", e)
        return None


_LK_NASDAQ_DOWN_UNTIL = 0.0


def _lk_nasdaq_quick(path: str):
    """Short Nasdaq read. After one timeout, skip further insider calls."""
    global _LK_NASDAQ_DOWN_UNTIL
    import time as _time
    if _time.time() < _LK_NASDAQ_DOWN_UNTIL:
        return None
    fn = getattr(ce, "_nasdaq_api", None)
    if not callable(fn):
        return None
    try:
        data = fn(path, timeout=4)
    except TypeError:
        data = _lk_nasdaq(path)
    except Exception as e:
        log_exc(f"lookup_nasdaq.{path}", e)
        data = None
    if data is None:
        _LK_NASDAQ_DOWN_UNTIL = _time.time() + 900
    return data


@st.cache_data(ttl=1800, max_entries=16, show_spinner="Loading insider trades…")
def _lk_insiders(tk: str, ver: str = "v4") -> dict:
    """Holders + Form 4. Yahoo first — Nasdaq often times out, and a Yahoo
    cooldown used to skip the only source that still had the filings."""
    blank = dict(insider_pct=None, inst_pct=None, purch_shares=None,
                 sale_shares=None, purch_n=None, sale_n=None, net_shares=None,
                 net_90d=None, buys_90d=0, sells_90d=0, trades=[], roster=[],
                 owners=[])
    tk = str(tk or "").strip().upper()
    if not tk:
        return blank
    out = dict(blank)
    owners: dict = {}
    trades = []
    trade_seen: set = set()
    cutoff = pd.Timestamp(datetime.now(timezone.utc).replace(tzinfo=None)
                          - timedelta(days=90))

    def _as_ts(v):
        try:
            ts = pd.to_datetime(v, errors="coerce")
            if pd.isna(ts):
                return None
            tz = getattr(ts, "tz", None) or getattr(ts, "tzinfo", None)
            if tz is not None:
                try:
                    ts = ts.tz_convert("UTC").tz_localize(None)
                except Exception:
                    try:
                        ts = ts.tz_localize(None)
                    except Exception:
                        pass
            return ts
        except Exception:
            return None

    def _fmt_dt(dt):
        try:
            if dt is None or pd.isna(dt):
                return "—"
            return pd.Timestamp(dt).strftime("%b %d, %Y")
        except Exception:
            return "—"

    def _put_owner(name, role, shares, date_ts, last="", how="max"):
        name = str(name or "").strip()
        if not name or name == "—":
            return
        shares = _lk_parse_num(shares)
        flag = _lk_owner_flag(name)
        key = _lk_owner_bucket(name, flag)
        if not key:
            return
        disp = flag if flag in ("BlackRock", "Vanguard", "State Street") else name
        row = owners.get(key)
        if row is None:
            owners[key] = dict(
                Owner=disp, Role=(role or "—").strip() or "—",
                Shares=shares, Flag=flag or "—", Date=date_ts,
                Last=(last or "—").strip() or "—")
            return
        if how == "sum" and shares is not None:
            row["Shares"] = (row["Shares"] or 0.0) + shares
        elif shares is not None:
            newer = date_ts is not None and (row["Date"] is None or date_ts > row["Date"])
            same = row["Date"] is None or date_ts is None or date_ts == row["Date"]
            if newer or (same and shares > (row["Shares"] or 0)):
                row["Shares"] = shares
        if flag:
            row["Flag"] = flag
        if date_ts is not None and (row["Date"] is None or date_ts > row["Date"]):
            row["Date"] = date_ts
            if last:
                row["Last"] = last
            if flag not in ("BlackRock", "Vanguard", "State Street"):
                row["Owner"] = name
                if role:
                    row["Role"] = role

    def _add_trade(dt, name, role, action, shares, value):
        name = str(name or "—").strip() or "—"
        action = str(action or "Other").strip() or "Other"
        shares = _lk_parse_num(shares)
        value = _lk_parse_num(value)
        if value is None and shares is not None:
            pass
        dts = _fmt_dt(dt)
        key = (dts, name.lower(), action.lower(),
               round(shares or 0), round(value or 0))
        if key in trade_seen:
            return
        trade_seen.add(key)
        trades.append(dict(
            Date=dts, Insider=name, Role=str(role or "—").strip() or "—",
            Action=action, Shares=shares, Value=value, _dt=dt))

    dump = {}
    try:
        dump = ce.dump_analyzer_pack(tk) or {}
    except Exception:
        dump = {}
    out["insider_pct"] = _lk_pct_held(dump.get("heldPercentInsiders"))
    out["inst_pct"] = _lk_pct_held(dump.get("heldPercentInstitutions"))
    nasdaq_inst_keys = set()

    stock = None
    os.environ.setdefault("YF_DISABLE_CURL_CFFI", "1")
    try:
        from mw_yf import yf_call
        import yfinance as yf
        stock = yf_call(lambda: yf.Ticker(tk), force=True)
    except Exception:
        stock = None

    def _yf_attr(name):
        if stock is None:
            return None
        try:
            from mw_yf import yf_call
            return yf_call(lambda n=name: getattr(stock, n, None), force=True)
        except Exception:
            return None

    if stock is not None:
        info = {}
        try:
            from mw_yf import yf_call
            info = yf_call(lambda: stock.info or {}, force=True) or {}
        except Exception:
            info = {}
        if out["insider_pct"] is None:
            out["insider_pct"] = _lk_pct_held(info.get("heldPercentInsiders"))
        if out["inst_pct"] is None:
            out["inst_pct"] = _lk_pct_held(info.get("heldPercentInstitutions"))
        majors = _yf_attr("major_holders")
        if majors is not None and hasattr(majors, "iterrows"):
            try:
                for idx, row in majors.iterrows():
                    lab = f"{idx} {' '.join(str(x) for x in row.tolist())}".lower()
                    val = row.iloc[0] if len(row) else None
                    if out["insider_pct"] is None and "insider" in lab:
                        out["insider_pct"] = _lk_pct_held(_lk_parse_num(val))
                    if out["inst_pct"] is None and "institution" in lab:
                        out["inst_pct"] = _lk_pct_held(_lk_parse_num(val))
            except Exception:
                pass
        purch = _yf_attr("insider_purchases")
        if purch is not None and hasattr(purch, "iterrows") and not getattr(purch, "empty", True):
            label_col = purch.columns[0] if len(purch.columns) else None
            sh_col = _lk_df_col(purch, "Shares")
            n_col = _lk_df_col(purch, "Trans")
            for _, row in purch.iterrows():
                lab = str(row.get(label_col, "") if label_col else "").strip().lower()
                sh = _lk_parse_num(row.get(sh_col) if sh_col else None)
                ntx = _lk_parse_num(row.get(n_col) if n_col else None)
                try:
                    ntx = int(ntx) if ntx is not None else None
                except Exception:
                    ntx = None
                if lab.startswith("purchase") and out["purch_shares"] is None:
                    out["purch_shares"], out["purch_n"] = sh, ntx
                elif lab.startswith("sale") and out["sale_shares"] is None:
                    out["sale_shares"], out["sale_n"] = sh, ntx
                elif "net shares" in lab and out["net_shares"] is None:
                    out["net_shares"] = sh
        ins = _yf_attr("insider_transactions")
        if ins is not None and hasattr(ins, "iterrows") and not getattr(ins, "empty", True):
            df = ins.copy()
            date_col = _lk_df_col(df, "Start Date", "startDate", "Date")
            name_col = _lk_df_col(df, "Insider", "Name")
            role_col = _lk_df_col(df, "Position", "Relation")
            text_col = _lk_df_col(df, "Text")
            trn_col = _lk_df_col(df, "Transaction")
            sh_col = _lk_df_col(df, "Shares")
            val_col = _lk_df_col(df, "Value")
            if date_col:
                df[date_col] = pd.to_datetime(df[date_col], errors="coerce")
                try:
                    df[date_col] = df[date_col].dt.tz_localize(None)
                except Exception:
                    pass
                df = df.sort_values(date_col, ascending=False)
            for _, row in df.head(80).iterrows():
                dt = _as_ts(row.get(date_col) if date_col else None)
                text = str(row.get(text_col) or "").strip() if text_col else ""
                trn = str(row.get(trn_col) or "").strip() if trn_col else ""
                _add_trade(dt,
                           row.get(name_col) if name_col else None,
                           row.get(role_col) if role_col else None,
                           _lk_insider_action(text, trn),
                           row.get(sh_col) if sh_col else None,
                           row.get(val_col) if val_col else None)
        hold = _yf_attr("insider_roster_holders")
        if hold is not None and hasattr(hold, "iterrows") and not getattr(hold, "empty", True):
            hdf = hold.copy()
            dcol = _lk_df_col(hdf, "Latest Transaction Date", "Position Direct Date")
            ncol = _lk_df_col(hdf, "Name", "Insider")
            rcol = _lk_df_col(hdf, "Position", "Relation")
            lcol = _lk_df_col(hdf, "Most Recent Transaction")
            dsh = _lk_df_col(hdf, "Shares Owned Directly")
            ish = _lk_df_col(hdf, "Shares Owned Indirectly")
            for _, row in hdf.iterrows():
                dt = _as_ts(row.get(dcol) if dcol else None)
                direct = _lk_parse_num(row.get(dsh) if dsh else None)
                indirect = _lk_parse_num(row.get(ish) if ish else None)
                sh = None
                if direct is not None or indirect is not None:
                    sh = (direct or 0.0) + (indirect or 0.0)
                _put_owner(row.get(ncol) if ncol else None,
                           row.get(rcol) if rcol else None,
                           sh, dt, str(row.get(lcol) or "").strip() if lcol else "")
        inst = _yf_attr("institutional_holders")
        if inst is not None and hasattr(inst, "iterrows") and not getattr(inst, "empty", True):
            hcol = _lk_df_col(inst, "Holder", "Name")
            scol = _lk_df_col(inst, "Shares")
            dcol = _lk_df_col(inst, "Date Reported", "Date")
            for _, row in inst.iterrows():
                name = str(row.get(hcol) if hcol else "").strip()
                key = _lk_owner_bucket(name, _lk_owner_flag(name))
                if key in nasdaq_inst_keys:
                    continue
                _put_owner(name, "Institution",
                           row.get(scol) if scol else None,
                           _as_ts(row.get(dcol) if dcol else None),
                           "13F", how="max")

    # Nasdaq fills holes only. A dead host used to burn 24s before Yahoo ran.
    if not trades:
        n_ins = _lk_nasdaq_quick(
            f"/api/company/{tk}/insider-trades?limit=100&offset=0"
            "&type=ALL&sortColumn=lastDate&sortOrder=DESC") or {}
        for rec in ((n_ins.get("transactionTable") or {}).get("table") or {}).get("rows") or []:
            if not isinstance(rec, dict):
                continue
            dt = _as_ts(rec.get("lastDate"))
            trn = str(rec.get("transactionType") or "").strip()
            act = _lk_insider_action(trn, trn)
            sh = _lk_parse_num(rec.get("sharesTraded"))
            px = _lk_parse_num(rec.get("lastPrice"))
            val = (abs(sh) * px) if (sh is not None and px is not None) else None
            name = str(rec.get("insider") or "").strip()
            role = str(rec.get("relation") or "").strip()
            _add_trade(dt, name, role, act, sh, val)
            held = _lk_parse_num(rec.get("sharesHeld"))
            _put_owner(name, role, held if held is not None else sh, dt, trn)
        for rec in (n_ins.get("numberOfSharesTraded") or {}).get("rows") or []:
            lab = str(rec.get("insiderTrade") or "").strip().lower()
            n3 = _lk_parse_num(rec.get("months3"))
            if out["purch_shares"] is None and ("bought" in lab or "buy" in lab):
                out["purch_shares"] = n3
            elif out["sale_shares"] is None and "sold" in lab:
                out["sale_shares"] = n3
            elif out["net_shares"] is None and "net" in lab:
                out["net_shares"] = n3
        for rec in (n_ins.get("numberOfTrades") or {}).get("rows") or []:
            lab = str(rec.get("insiderTrade") or "").strip().lower()
            n3 = _lk_parse_num(rec.get("months3"))
            try:
                n3 = int(n3) if n3 is not None else None
            except Exception:
                n3 = None
            if out["purch_n"] is None and "buy" in lab:
                out["purch_n"] = n3
            elif out["sale_n"] is None and "sell" in lab:
                out["sale_n"] = n3

    if out["inst_pct"] is None or len(owners) < 5:
        n_inst = _lk_nasdaq_quick(
            f"/api/company/{tk}/institutional-holdings?limit=40&offset=0"
            "&type=TOTAL&sortColumn=marketValue&sortOrder=DESC") or {}
        own = n_inst.get("ownershipSummary") or {}
        inst_pct = (own.get("SharesOutstandingPCT") or {}).get("value")
        if out["inst_pct"] is None:
            out["inst_pct"] = _lk_pct_held(_lk_parse_num(inst_pct))
        inst_keys_before = set(owners)
        for rec in ((n_inst.get("holdingsTransactions") or {}).get("table") or {}).get("rows") or []:
            if not isinstance(rec, dict):
                continue
            sh = _lk_parse_num(rec.get("sharesHeld"))
            if sh is None or sh <= 0:
                continue
            name = str(rec.get("ownerName") or "").strip()
            key = _lk_owner_bucket(name, _lk_owner_flag(name))
            if key in owners:
                continue
            _put_owner(name, "Institution",
                       sh, _as_ts(rec.get("date")), "13F", how="max")
        nasdaq_inst_keys = set(owners) - inst_keys_before

    net_90 = 0.0
    buys_90 = sells_90 = 0
    for rec in trades:
        dt = rec.get("_dt")
        act = rec.get("Action")
        val = rec.get("Value")
        in_90 = False
        try:
            in_90 = dt is not None and pd.notna(dt) and pd.Timestamp(dt) >= cutoff
        except Exception:
            in_90 = False
        if in_90 and act == "Buy":
            buys_90 += 1
            net_90 += abs(val) if val is not None else 0.0
        elif in_90 and act == "Sell":
            sells_90 += 1
            net_90 -= abs(val) if val is not None else 0.0
    trades.sort(key=lambda r: (r.get("_dt") is not None, r.get("_dt") or pd.Timestamp.min),
                reverse=True)
    out["trades"] = [{k: v for k, v in rec.items() if k != "_dt"} for rec in trades[:80]]
    out["net_90d"] = net_90 if (buys_90 or sells_90) else None
    out["buys_90d"] = buys_90
    out["sells_90d"] = sells_90
    out["roster"] = []

    ranked = sorted(
        owners.values(),
        key=lambda r: (r.get("Shares") is not None, r.get("Shares") or 0.0),
        reverse=True)[:10]
    out["owners"] = [
        dict(Owner=r["Owner"], Role=r["Role"], Shares=r.get("Shares"),
             Flag=r.get("Flag") or "—", Date=_fmt_dt(r.get("Date")))
        for r in ranked]
    return out


@st.cache_data(ttl=25, max_entries=4, show_spinner="📡 Fetching live quotes…")
def _live_quotes(tickers: tuple, nonce: int = 0):
    """Short-lived batch quotes for the watchlist table. Refresh bumps nonce."""
    px, src = ce.live_quotes(list(tickers), use_dump=True)
    return px, src


@st.cache_data(ttl=1800, max_entries=24, show_spinner=False)
def _live_one(tk: str, nonce: int = 0):
    """Single-ticker live quote for lookup. Refresh Prices bumps nonce."""
    return ce.live_quotes([str(tk).strip().upper()], use_dump=True)


def _px_nonce() -> int:
    return int(st.session_state.get("_wl_px_nonce", 0))


@st.cache_data(ttl=1800, max_entries=2, show_spinner="Scanning all 5,700 stocks across every pillar…")
def _mega_scan(asof: str, gauge, override=None, top: int = 20,
               apply_macro: bool = True, hot_only: int = 0,
               use_flow: bool = True, flow_lookback: int = 1,
               flow_offset: int = 0, only_sectors: tuple = ()):
    return ce.mega_scan(_history(), pressure_gauge=gauge, top=top,
                        regime_override=override, apply_macro=apply_macro,
                        hot_only=hot_only, use_sector_flow=use_flow,
                        flow_lookback=flow_lookback, flow_offset=flow_offset,
                        only_sectors=list(only_sectors) if only_sectors else None)


@st.cache_data(ttl=900, max_entries=1, show_spinner="🧭 Reading the market, the tape, and the headlines…")
def _macro_advice(asof: str, gauge, nonce: int = 0):
    try:
        _p = _pressure()
    except Exception:
        _p = None
    return ce.macro_advisor(_history(), pressure=_p)


@st.cache_data(ttl=1800, max_entries=2, show_spinner="🎯 Ranking on scenario fit and quality…")
def _macro_only_scan(asof: str, regime: str, top: int = 20,
                     only_sectors: tuple = ()):
    return ce.macro_only_scan(regime, top=top,
                               only_sectors=list(only_sectors) if only_sectors else None)


@st.cache_data(ttl=1800, max_entries=1, show_spinner="🎯 Scoring the dump Top 20 and your watchlist for every simulator scenario…")
def _macro_sim_bundle(asof: str, wl_key: str, live_regime: str):
    import json as _json
    wl = _json.loads(wl_key) if wl_key else []
    return ce.macro_sim_bundle(watchlist=wl, live_regime=live_regime, top=20)


@st.cache_data(ttl=1800, max_entries=1, show_spinner="📡 Reading live WTI, Fed funds, 10Y and DXY…")
def _macro_live_prints():
    return ce.macro_live_prints()


@st.cache_data(ttl=900, max_entries=4, show_spinner="🔥 Measuring where money went in the last session…")
def _sector_flow(asof: str, lookback: int = 1, offset: int = 0,
                 live: bool = False, dump_asof: str = ""):
    return ce.sector_flow(lookback=lookback, offset=offset, use_live=live)


@st.cache_data(ttl=1800, max_entries=8, show_spinner=False)
def _hot_sectors(asof: str, k: int = 5, lookback: int = 1, offset: int = 0,
                 dump_asof: str = ""):
    return ce.hot_sectors(int(k), lookback=int(lookback), offset=int(offset))


@st.cache_data(ttl=3600, max_entries=2, show_spinner=False)
def _flow_sessions(asof: str, dump_asof: str = ""):
    return ce.flow_sessions()


@st.cache_data(ttl=86400, max_entries=1, show_spinner=False)
def _apex_sector_list(asof: str):
    import apex_flow as _af
    return _af.available_sectors()


@st.cache_data(ttl=1800, max_entries=3, show_spinner="🔎 Searching names and business summaries…")
def _keyword_scan(asof: str, query: str, min_price: float, max_price: float,
                  top: int):
    return ce.keyword_scan(query, min_price=min_price, max_price=max_price,
                           top=int(top))


@st.cache_data(ttl=1200, max_entries=2, show_spinner="Reading latest insider and Congress buys…")
def _insider_buy_scan(asof: str, days: int, min_value: float, top: int,
                      big_only: bool, officials_only: bool, sectors_key: str):
    import json as _j
    secs = _j.loads(sectors_key) if sectors_key else None
    return ce.insider_buy_scan(lookback_days=int(days), min_value=float(min_value),
                               top=int(top), big_only=bool(big_only),
                               officials_only=bool(officials_only),
                               only_sectors=secs)


@st.cache_data(ttl=21600, max_entries=8, show_spinner="Scoring insider buys against the nightly tape…")
def _insider_win_board(asof: str, horizon: int, who: str, min_value: float,
                       ver: str = "v3"):
    return ce.insider_win_board(horizon=int(horizon), who=str(who),
                                min_value=float(min_value))


@st.cache_data(ttl=300, max_entries=2, show_spinner="Reading latest White House remarks…")
def _trump_effect_scan(freshness: str, start: str, end: str,
                       max_speeches: int = 12, query: str = ""):
    return ce.trump_effect_scan(start=start, end=end,
                               max_speeches=int(max_speeches),
                               query=query or "")


@st.cache_data(ttl=1800, max_entries=2, show_spinner="🎯 Hunting coils, sweeps and POC reclaims…")
def _poc_scan(asof: str, stages: tuple, top: int, accum_len: int,
              max_range_atr: float, max_bars_ago: int, sectors_key: str):
    import json as _j
    secs = _j.loads(sectors_key) if sectors_key else None
    return pfut.scan(stages=stages, top=top, accum_len=accum_len,
                     max_range_atr=max_range_atr, max_bars_ago=max_bars_ago,
                     only_sectors=secs)


def _poc_apply_macro(df, pack):
    """Re-order POC setups that already passed. Does not change Win% / ExpR."""
    if df is None or getattr(df, "empty", True):
        return df
    tilts = (pack or {}).get("tilts")
    confirm = float((pack or {}).get("confirm") or 1.0)
    regkey = (pack or {}).get("regkey")
    if not (pack or {}).get("apply_macro") or not (tilts or regkey):
        return df
    out = df.copy()
    if regkey and hasattr(ce, "lens_multipliers"):
        try:
            dump_i = ce.dump_industries()
            _, tks, *_rest = ce.load_dump_panel()
            imap = {str(t): i for i, t in enumerate(tks)}
            inds = [dump_i[imap[t]] if t in imap else ""
                    for t in out["Ticker"].astype(str)]
        except Exception:
            inds = [""] * len(out)
        out["Macro"] = np.round(
            ce.lens_multipliers(regkey, out["Sector"].astype(str).tolist(),
                                inds, confirm), 2)
    else:
        out["Macro"] = out["Sector"].map(
            lambda s: float((tilts or {}).get(str(s), 1.0)))
    order = {"TRIGGERED": 0, "SWEPT": 1, "COILING": 2}
    if "Stage" in out.columns:
        out["_o"] = out["Stage"].map(lambda s: order.get(str(s), 9))
        sort_cols = ["Macro", "_o"]
        asc = [False, True]
        if "BarsAgo" in out.columns:
            sort_cols.append("BarsAgo"); asc.append(True)
        if "RangeATR" in out.columns:
            sort_cols.append("RangeATR"); asc.append(True)
        out = out.sort_values(sort_cols, ascending=asc).drop(columns=["_o"])
    else:
        out = out.sort_values("Macro", ascending=False)
    return out.reset_index(drop=True)


@st.cache_data(ttl=1800, max_entries=2, show_spinner="🎩 Running the five-test quality checklist on all 5,700 stocks…")
def _felix_scan(asof: str, top: int = 20, apply_macro: bool = False,
                override=None, gauge=None):
    closes = _history() if apply_macro else None
    return ce.felix_scan(top=top, apply_macro=apply_macro,
                         regime_override=override, node_closes=closes,
                         pressure_gauge=gauge)


@st.cache_data(ttl=1800, max_entries=2, show_spinner="🔮 Forecasting the shortlist and ranking by odds of gain…")
def _forecast_scan(asof: str, gauge, override=None, top: int = 20,
                   apply_macro: bool = True, hot_only: int = 0,
                   use_flow: bool = True, flow_lookback: int = 1,
                   flow_offset: int = 0, only_sectors: tuple = ()):
    return ce.forecast_scan(_history(), pressure_gauge=gauge,
                            regime_override=override, top=top,
                            apply_macro=apply_macro, hot_only=hot_only,
                            use_sector_flow=use_flow,
                            flow_lookback=flow_lookback, flow_offset=flow_offset,
                            only_sectors=list(only_sectors) if only_sectors else None)


@st.cache_data(ttl=1800, max_entries=1, show_spinner="🔮 Forecasting EVERY tradeable stock and ranking by odds of gain…")
def _forecast_all(asof: str, regime=None, hot_only: int = 0,
                  flow_lookback: int = 1, flow_offset: int = 0,
                  only_sectors: tuple = ()):
    return ce.forecast_all(regime=regime, hot_only=hot_only,
                           flow_lookback=flow_lookback, flow_offset=flow_offset,
                           only_sectors=list(only_sectors) if only_sectors else None)


@st.cache_data(ttl=3600, max_entries=4, show_spinner="Reading the news for catalyst tags on the finalists…")
def _news_tags(tickers: tuple, sectors_json: str):
    import json as _json
    return ce.news_catalysts(list(tickers), _json.loads(sectors_json))


if st.session_state.pop("_mw_clear_dump", False):
    _clear_dump_caches()




# ═════════ IGNITION Stock Analyzer (ported) ═════════
def az_pill(label, good):
    if _look_name() == "Fortune":
        bg = "#E5F6EC" if good is True else ("#F8E8EA" if good is False else "#F8F1DC")
    else:
        bg = "#0d2215" if good is True else ("#220d0d" if good is False else "#1a1500")
    col = "#3fbf7f" if good is True else ("#9E1B2F" if good is False else "#d0b040")
    bc = "#1e6b35" if good is True else ("#a03535" if good is False else "#907020")
    return (f"<span style='display:inline-block;background:{bg};color:{col};"
            f"border:1px solid {bc};border-radius:4px;font-family:monospace;"
            f"font-size:11px;padding:2px 9px;margin:2px 4px 2px 0'>{_esc(label)}</span>")


def az_tag(v, hi, lo, fmt="{:.2f}", suffix=""):
    try:
        fv = float(v)
        if fv >= hi:
            tone, col = "mw-good", "#3fbf7f"
        elif fv >= lo:
            tone, col = "mw-mid", "#E87722"
        else:
            tone, col = "mw-bad", "#9E1B2F"
        return (f"<span class='{tone}' style='font-family:monospace;color:{col}'>"
                f"{fmt.format(fv)}{suffix}</span>")
    except Exception:
        return "--"


def az_tag_inv(v, hi, lo, fmt="{:.2f}", suffix=""):
    try:
        fv = float(v)
        if fv >= hi:
            tone, col = "mw-bad", "#9E1B2F"
        elif fv >= lo:
            tone, col = "mw-mid", "#E87722"
        else:
            tone, col = "mw-good", "#3fbf7f"
        return (f"<span class='{tone}' style='font-family:monospace;color:{col}'>"
                f"{fmt.format(fv)}{suffix}</span>")
    except Exception:
        return "--"


def metric_scale(value, vmin, vmax, good, ok, caption, higher=True, neg_bad=False):
    """Bar to the right of a metric. Green band is the good range."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return ""
    if not np.isfinite(v):
        return ""
    span = max(float(vmax) - float(vmin), 1e-9)

    def _pct(x):
        return max(0.0, min(100.0, (float(x) - float(vmin)) / span * 100.0))

    def _band(a, b, color):
        left, right = _pct(a), _pct(b)
        return (f"<div style='position:absolute;left:{min(left, right):.1f}%;"
                f"width:{max(abs(right - left), 0):.1f}%;top:0;bottom:0;"
                f"background:{color}'></div>")

    if higher:
        in_good = v >= good
        in_ok = v >= ok
        zones = _band(ok, good, "rgba(232,119,34,.40)") + _band(good, vmax, "rgba(63,191,127,.45)")
    else:
        in_good = v <= good
        in_ok = v <= ok
        zones = _band(vmin, good, "rgba(63,191,127,.45)") + _band(good, ok, "rgba(232,119,34,.40)")
    if neg_bad and v < 0:
        in_good = in_ok = False
    if in_good:
        color, tone = "#3fbf7f", "mw-good"
    elif in_ok:
        color, tone = "#E87722", "mw-mid"
    else:
        color, tone = "#9E1B2F", "mw-bad"
    mark = _pct(0 if (neg_bad and v < 0) else v)
    cap = _esc(caption)
    track = "#E7DCC8" if _look_name() == "Fortune" else "#122540"
    capc = "#5C5346" if _look_name() == "Fortune" else "#9aa8bd"
    return (
        f"<div title='{cap}' style='position:relative;height:12px;background:{track};"
        f"border-radius:4px;overflow:hidden'>{zones}"
        f"<div class='{tone}' style='position:absolute;left:0;width:{mark:.1f}%;top:0;bottom:0;"
        f"background:{color}'></div></div>"
        f"<div class='{tone}' style='font-size:10px;color:{color};margin-top:2px;line-height:1.2'>{cap}</div>"
    )


def _sig_txt(text, tone):
    """Color a technical-signal reading. Fortune keeps these classes."""
    cols = {"good": "#3fbf7f", "mid": "#E87722", "bad": "#9E1B2F"}
    if tone not in cols:
        ink = "#2C2416" if _look_name() == "Fortune" else "#b0c8e8"
        return f"<span style='color:{ink};font-family:monospace'>{text}</span>"
    return (f"<span class='mw-{tone}' style='color:{cols[tone]};"
            f"font-family:monospace'>{text}</span>")


def mrow(label, tooltip, value, scale=""):
    _light = _look_name() == "Fortune"
    line = "#E3D5BE" if _light else "#122540"
    lab = "#5C3A1A" if _light else "#b0c8e8"
    val = "#2C2416" if _light else "#F6F4E9"
    dash = "#C6A15B" if _light else "#1e3a5f"
    return (f"<tr style='border-bottom:1px solid {line}'>"
            f"<td style='padding:8px 10px;font-size:13px;color:{lab};width:34%'>"
            f"<span title='{tooltip}' style='cursor:help;border-bottom:1px dashed {dash}'>{label}</span></td>"
            f"<td style='padding:8px 8px;font-size:13px;font-family:monospace;color:{val};"
            f"width:28%;white-space:nowrap'>{value}</td>"
            f"<td style='padding:6px 8px;width:38%;vertical-align:middle'>{scale}</td></tr>")


def mtable(rows):
    st.markdown("<table style='width:100%;border-collapse:collapse'>" + "".join(rows)
                + "</table>", unsafe_allow_html=True)


def _tilt_chip(mult: float) -> str:
    """1.20 → '+20%', 0.82 → '−18%'."""
    pct = (float(mult) - 1.0) * 100
    if abs(pct) < 0.5:
        return f"<span style='color:{_fq_muted()}'>flat</span>"
    col = GREEN if pct > 0 else RED
    return f"<span style='color:{col};font-weight:700'>{pct:+.0f}%</span>"


def render_lens_playbook(cd: dict, regkey: str | None = None, *, full: bool = True):
    """Shared playbook renderer for compact expanders and the Lenses tab."""
    if not cd:
        return
    name, emoji, aka = cd.get("name", ""), cd.get("emoji", ""), cd.get("aka", "")
    st.markdown(f"**{emoji} {name}** — *a.k.a. {_esc(aka)}*")
    thesis = cd.get("thesis")
    if thesis:
        st.markdown(f"<div style='color:{ACCENT};font-size:14px;font-weight:600;"
                    f"margin:4px 0 10px'>{_esc(thesis)}</div>",
                    unsafe_allow_html=True)
    st.markdown(cd.get("story", ""))
    if full and cd.get("mechanism"):
        st.markdown("**How the tape actually pays**")
        st.markdown(cd["mechanism"])
    _l, _r = st.columns(2)
    wins, loses = cd.get("wins") or [], cd.get("loses") or []
    if wins:
        with _l:
            st.markdown(
                f"<div style='font-size:12px;letter-spacing:1px;text-transform:uppercase;"
                f"color:{GREEN};font-weight:700;margin-bottom:6px'>▲ What this lens says will win</div>",
                unsafe_allow_html=True)
            for title, why in wins:
                st.markdown(
                    f"<div style='background:{_fq_bg()};color:{_fq_ink()};border-left:3px solid {GREEN};"
                    f"padding:8px 12px;margin:0 0 8px;border-radius:0 8px 8px 0'>"
                    f"<div style='font-weight:700;font-size:13px;color:{GREEN}'>{_esc(title)}</div>"
                    f"<div style='color:{_fq_muted()};font-size:12.5px;line-height:1.5'>{_esc(why)}</div>"
                    f"</div>", unsafe_allow_html=True)
    else:
        _l.markdown(f"**▲ Leads**\n\n{cd.get('leads', '')}")
    if loses:
        with _r:
            st.markdown(
                f"<div style='font-size:12px;letter-spacing:1px;text-transform:uppercase;"
                f"color:{RED};font-weight:700;margin-bottom:6px'>▼ What this lens says will lose</div>",
                unsafe_allow_html=True)
            for title, why in loses:
                st.markdown(
                    f"<div style='background:{_fq_bg()};color:{_fq_ink()};border-left:3px solid {RED};"
                    f"padding:8px 12px;margin:0 0 8px;border-radius:0 8px 8px 0'>"
                    f"<div style='font-weight:700;font-size:13px;color:{RED}'>{_esc(title)}</div>"
                    f"<div style='color:{_fq_muted()};font-size:12.5px;line-height:1.5'>{_esc(why)}</div>"
                    f"</div>", unsafe_allow_html=True)
    else:
        _r.markdown(f"**▼ Lags**\n\n{cd.get('lags', '')}")
    if cd.get("examples_win") or cd.get("examples_lose"):
        _e1, _e2 = st.columns(2)
        if cd.get("examples_win"):
            _e1.caption(f"Typical winners (illustrations, not a buy list): {cd['examples_win']}")
        if cd.get("examples_lose"):
            _e2.caption(f"Typical losers / funding source: {cd['examples_lose']}")
    if full:
        if cd.get("vs"):
            st.markdown("**Don't confuse it with…**")
            st.markdown(cd["vs"])
        if cd.get("watch"):
            st.markdown("**Pick this when / flip away when**")
            st.markdown(cd["watch"])
        if cd.get("rhymes"):
            st.caption(f"Historical rhyme: {cd['rhymes']}")
        if cd.get("how"):
            st.markdown("**What the screener actually does**")
            st.markdown(cd["how"])
        if regkey == "reset" and getattr(ce, "RESET_THEMES", None):
            st.markdown("**Measured 21-session excess vs SPY, in-regime** "
                        "(themes — this is where Reset actually paid)")
            _tm = pd.DataFrame(ce.RESET_THEMES,
                               columns=["Ticker", "Theme", "Excess % / 21d"])
            _show_df(_tm, width=_DF_WIDTH, hide_index=True,
                     column_config=_scan_col_cfgs())
        tilts = (ce.SECTOR_TILTS.get(regkey) or {}) if regkey else {}
        if tilts:
            _rows = sorted(tilts.items(), key=lambda kv: -kv[1])
            chips = " ".join(
                f"<span style='display:inline-block;background:{_fq_bg()};color:{_fq_ink()};border:1px solid "
                f"{_fq_line()};border-radius:6px;padding:3px 9px;margin:2px;font-size:12px'>"
                f"{_esc(sec)} {_tilt_chip(m)}</span>"
                for sec, m in _rows)
            st.markdown(
                f"<div style='margin-top:8px'><span style='color:{_fq_muted()};font-size:12px;"
                f"letter-spacing:1px;text-transform:uppercase'>Sector multipliers</span>"
                f"<br>{chips}</div>", unsafe_allow_html=True)
        elif regkey == "base":
            st.caption("No sector multipliers — ranking is the raw score.")
        ind_tilts = (getattr(ce, "INDUSTRY_TILTS", {}) or {}).get(regkey) or {}
        if ind_tilts:
            _irows = sorted(ind_tilts.items(), key=lambda kv: -kv[1])
            ichips = " ".join(
                f"<span style='display:inline-block;background:{_fq_bg()};color:{_fq_ink()};border:1px solid "
                f"{_fq_line()};border-radius:6px;padding:3px 9px;margin:2px;font-size:12px'>"
                f"{_esc(ind)} {_tilt_chip(m)}</span>"
                for ind, m in _irows)
            st.markdown(
                f"<div style='margin-top:8px'><span style='color:{_fq_muted()};font-size:12px;"
                f"letter-spacing:1px;text-transform:uppercase'>Industry overlays "
                f"(on top of GICS)</span><br>{ichips}</div>",
                unsafe_allow_html=True)
            st.caption("Gold vs chemicals are both Materials. E&P vs refiners are "
                       "both Energy. The industry layer splits those. Auto shrinks "
                       "the whole book when the live tape does not confirm the lead.")
    st.caption(f"Live trigger: pick this when {cd.get('trigger', '—')}.")


_AZ_TONE = {
    "Price Range Analysis": "#7FD4FF",
    "Price Performance": "#6EE7B7",
    "Technical Signals": "#F0A6FF",
    "Short Interest & Growth": "#FF8FA3",
    "Earnings Breakdown (EPS Trend)": "#FFD15C",
    "Dividend": "#2DD4BF",
    "Valuation": "#C8F542",
    "Financial Health": "#A78BFA",
    "Nightly Scan Signals": "#C5D4FF",
    "Insider Ownership": "#67E8F9",
}
_AZ_SLUG = {
    "Price Range Analysis": "az_range",
    "Price Performance": "az_perf",
    "Technical Signals": "az_tech",
    "Short Interest & Growth": "az_short",
    "Earnings Breakdown (EPS Trend)": "az_earn",
    "Dividend": "az_div",
    "Valuation": "az_value",
    "Financial Health": "az_health",
    "Nightly Scan Signals": "az_scan",
    "Insider Ownership": "az_insider",
}
class az_section:
    """Scanner-style section: colored bar, then a bordered box in that color."""

    def __init__(self, title, key_prefix="az"):
        self.title = title
        self.key_prefix = key_prefix
        self._box = None

    def __enter__(self):
        color = _AZ_TONE.get(self.title, "#7FD4FF")
        slug = _AZ_SLUG.get(self.title, "az_sec")
        _md_html(f'<div class="hub-sec" style="--sc:{color}">{_esc(self.title)}</div>')
        self._box = st.container(border=True, key=f"{self.key_prefix}_{slug}")
        return self._box.__enter__()

    def __exit__(self, *exc):
        return self._box.__exit__(*exc)


def pct_color(v):
    if v is None:
        return "--"
    tone, col = ("mw-good", "#3fbf7f") if v >= 0 else ("mw-bad", "#9E1B2F")
    return (f"<span class='{tone}' style='font-family:monospace;color:{col}'>"
            f"{'+' if v >= 0 else ''}{v:.2f}%</span>")


def _light_chart_ink(color):
    """Fortune: pale chart lettering becomes bronze. Green and red stay."""
    if not isinstance(color, str):
        return color
    s = color.strip().lower()
    if s in ("#3fbf7f", "#1f7a45", "#9e1b2f", "#ff4444", "#4dd880", "#26c485",
             "#ef5350", "#e05252", "#6ee7b7", "#c6a15b", "#e87722", "#d0b040"):
        return color
    if s.startswith("rgba"):
        return color
    if s.startswith("#") and len(s) in (4, 7):
        h = s[1:]
        if len(h) == 3:
            h = "".join(ch * 2 for ch in h)
        try:
            r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        except ValueError:
            return color
        if g > r + 40 and g > b + 20:
            return color
        if r > g + 40 and r > b + 20:
            return color
        if r + g + b > 280 or min(r, g, b) > 150 or (b > 110 and r > 120 and g > 130):
            return "#2C2416"
    if s in ("#eaf2ff", "#f6f4e9", "#ffffff", "#fff", "#9aa8bd", "#b0c8e8",
             "#d7e0ec", "#c5d4ff", "#7a9ab8", "#9fb0c8", "#e8f4fd", "white"):
        return "#2C2416"
    return color


def _fortune_chart_text(fig):
    """Darken pale titles, ticks, and notes. Leave green and red marks."""
    def _font(font):
        if font is None:
            return
        c = getattr(font, "color", None)
        nxt = _light_chart_ink(c)
        if nxt != c:
            font.color = nxt

    lay = fig.layout
    _font(lay.font)
    if lay.title is not None:
        _font(getattr(lay.title, "font", None))
    if lay.legend is not None:
        _font(getattr(lay.legend, "font", None))
    for ann in lay.annotations or []:
        _font(getattr(ann, "font", None))
    def _axis(ax):
        _font(getattr(ax, "tickfont", None))
        title = getattr(ax, "title", None)
        if title is not None:
            _font(getattr(title, "font", None))
    fig.for_each_xaxis(_axis)
    fig.for_each_yaxis(_axis)
    for trace in fig.data:
        _font(getattr(trace, "textfont", None))
        hover = getattr(trace, "hoverlabel", None)
        if hover is not None:
            _font(getattr(hover, "font", None))


def _fig_show(fig, **kw):
    """Draw a chart. Fortune uses light paper and bronze lettering."""
    look = _look_name()
    if look == "Fortune":
        fig.update_layout(
            template="plotly_white",
            paper_bgcolor="#FFFCF6",
            plot_bgcolor="#E7DCC8",
            font=dict(color="#2C2416", size=12),
        )
        polar = any(getattr(t, "type", "") == "scatterpolar" for t in fig.data)
        if polar:
            fig.update_layout(polar=dict(
                bgcolor="#FFFCF6",
                radialaxis=dict(range=[0, 100], gridcolor="#C6A15B",
                                linecolor="#8C6A32",
                                tickfont=dict(color="#2C2416", size=11)),
                angularaxis=dict(gridcolor="#C6A15B", linecolor="#8C6A32",
                                 tickfont=dict(color="#2C2416", size=13)),
            ))
        else:
            axis = dict(gridcolor="#C6A15B", zerolinecolor="#8C6A32",
                        showline=True, mirror=True, linecolor="#8C6A32", linewidth=1.2,
                        automargin=True,
                        color="#2C2416", tickfont=dict(color="#2C2416"),
                        title_font=dict(color="#5C3A1A"))
            fig.update_xaxes(**axis)
            fig.update_yaxes(**axis)
        _fortune_chart_text(fig)
    if look == "Fortune":
        hover = dict(bgcolor="#FFFCF6", bordercolor="#C6A15B",
                     font=dict(color="#1A1208", size=12))
    elif look == "Private Bank":
        hover = dict(bgcolor="#121C30", bordercolor="#C6A15B",
                     font=dict(color="#F6F4E9", size=12))
    else:
        hover = dict(bgcolor="#0c1829", bordercolor="#3d6a94",
                     font=dict(color="#F6F4E9", size=12))
    fig.update_layout(hoverlabel=hover)
    try:
        st.plotly_chart(fig, theme=None, **kw)
    except TypeError:
        st.plotly_chart(fig, **kw)


# Price Range Analysis lookbacks. Session counts are trading days
# (~21 per month). "1 year" is the original default (~252 sessions).
PRICE_RANGE_OPTS = {("1 month" if m == 1 else f"{m} months"): m * 21
                    for m in range(1, 12)}
PRICE_RANGE_OPTS["1 year"] = 252
PRICE_RANGE_OPTS["Year to date"] = "ytd"
PRICE_RANGE_DEFAULT = "1 year"


def _fmt_bar_date(ix) -> str:
    ts = pd.Timestamp(ix)
    if getattr(ts, "tzinfo", None) is not None:
        try:
            ts = ts.tz_convert("UTC").tz_localize(None)
        except (TypeError, ValueError):
            ts = pd.Timestamp(ts).replace(tzinfo=None)
    return ts.strftime("%b %d, %Y")


def price_range_window(hist: pd.DataFrame, spec, px: float | None = None):
    """High / low of an OHLCV (or Close-only) window.

    `spec` is a session count, or 'ytd'. Live `px` is folded in so a print
    outside the last bar doesn't sit off the gauge. Returns None when the
    window has no usable prices.
    """
    if hist is None or hist.empty:
        return None
    cols = {str(c).lower(): c for c in hist.columns}
    hi_c, lo_c, cl_c = cols.get("high"), cols.get("low"), cols.get("close")
    if cl_c is None:
        return None
    if spec == "ytd":
        idx = pd.to_datetime(hist.index)
        if getattr(idx, "tz", None) is not None:
            idx = idx.tz_convert("UTC").tz_localize(None)
        last = idx[-1]
        start = pd.Timestamp(year=int(last.year), month=1, day=1)
        w = hist.iloc[np.asarray(idx >= start)]
        if w.empty:
            w = hist.tail(1)
    else:
        try:
            n = max(2, int(spec))
        except (TypeError, ValueError):
            n = 252
        w = hist.tail(n)
    if w.empty:
        return None
    if hi_c is not None and lo_c is not None:
        hi_s = pd.to_numeric(w[hi_c], errors="coerce").dropna()
        lo_s = pd.to_numeric(w[lo_c], errors="coerce").dropna()
    else:
        cl_s = pd.to_numeric(w[cl_c], errors="coerce").dropna()
        hi_s = lo_s = cl_s
    if hi_s.empty or lo_s.empty:
        return None
    hi, lo = float(hi_s.max()), float(lo_s.min())
    hi_dt, lo_dt = hi_s.idxmax(), lo_s.idxmin()
    try:
        live = float(px) if px is not None else None
    except (TypeError, ValueError):
        live = None
    if live is not None and np.isfinite(live) and live > 0:
        last_ix = hist.index[-1]
        if live > hi:
            hi, hi_dt = live, last_ix
        if live < lo:
            lo, lo_dt = live, last_ix
    return dict(high=hi, low=lo, high_dt=hi_dt, low_dt=lo_dt,
                n=int(len(w)), start=w.index[0], end=w.index[-1])


def _eps_fwd_is_quarter(f: dict) -> bool:
    if (f or {}).get("kind") == "y":
        return False
    if (f or {}).get("kind") == "q":
        return True
    p = str((f or {}).get("period") or "")
    if p.upper().startswith("FY") or "Year" in p:
        return False
    if "Qtr" in p or p.startswith("Q+"):
        return True
    return bool(re.search(
        r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d{2,4}\b", p))


def _eps_fwd_label(f: dict) -> str:
    rd = None
    try:
        rd = ce._coerce_earn_date((f or {}).get("report_date"))
    except Exception:
        rd = None
    if rd is not None:
        return f"{rd:%b} {rd.day}"
    p = str((f or {}).get("period") or "")
    if p == "Next Qtr":
        return "Next Q"
    if p in ("Qtr After", "Q+2"):
        return "Q+2"
    m = re.match(r"([A-Za-z]{3})[a-z]*\s+(\d{1,2})(?:,\s*\d{2,4})?$", p)
    if m and int(m.group(2)) <= 31:
        return f"{m.group(1)} {int(m.group(2))}"
    m = re.match(r"([A-Za-z]{3})[a-z]*\s+(\d{2,4})", p)
    if m:
        yr = m.group(2)
        return f"{m.group(1)} {yr[-2:]}"
    return p[:8]


def render_eps_trend(eps_history, eps_forward=None, why="", source=""):
    """SVG bar chart of quarterly EPS (actual vs estimate) plus forward
    analyst projections — same block the Ignition Scanner analyzer uses."""
    eps_history = eps_history or []
    eps_forward = eps_forward or []
    if not eps_history and not eps_forward:
        st.caption(f"Quarterly EPS history unavailable — {why or 'no earnings records returned'}")
        return

    timeline = []
    for q in eps_history:
        if q.get("actual") is not None:
            beat = q.get("surprise")
            kind = "beat" if (beat is None or beat >= 0) else "miss"
            qlab = str(q.get("quarter") or "")
            m = re.match(r"([A-Za-z]{3})", qlab)
            timeline.append({"label": m.group(1) if m else qlab.split()[0],
                             "value": q["actual"], "kind": kind, "est": q.get("estimate")})
    for f in [x for x in eps_forward if _eps_fwd_is_quarter(x)]:
        timeline.append({"label": _eps_fwd_label(f),
                         "value": f.get("estimate"), "kind": "projected", "est": None})

    if not timeline:
        st.caption(f"Quarterly EPS history unavailable — {why or 'no earnings records returned'}")
        return

    n = len(timeline)
    W, H = max(320, min(720, 44 * n + 36)), 110
    pad_l, pad_r, pad_t, pad_b = 8, 8, 10, 22
    plot_w, plot_h = W - pad_l - pad_r, H - pad_t - pad_b
    slot = plot_w / n
    bar_w = min(slot * 0.55, 26)
    vals = [t["value"] for t in timeline if t["value"] is not None]
    vals += [t["est"] for t in timeline if t.get("est") is not None]
    if not vals:
        st.caption("Quarterly EPS history unavailable")
        return
    vmax, vmin = max(max(vals), 0.0), min(min(vals), 0.0)
    vr = (vmax - vmin) or 1.0

    def y_of(v):
        return pad_t + plot_h * (1 - (v - vmin) / vr)

    zy = y_of(0.0)
    bars, labs = [], []
    for i, t in enumerate(timeline):
        cx = pad_l + slot * i + slot / 2
        if t.get("est") is not None:
            ey = y_of(t["est"])
            bars.append(f"<line x1='{cx-bar_w/2-2:.1f}' y1='{ey:.1f}' x2='{cx+bar_w/2+2:.1f}' "
                        f"y2='{ey:.1f}' stroke='#7a9ab8' stroke-width='1.5' stroke-dasharray='2,2'/>")
        if t["value"] is not None:
            ay = y_of(t["value"])
            top, hh = min(ay, zy), abs(ay - zy)
            fill = ("fill='#3fbf7f'" if t["kind"] == "beat" else
                    "fill='#9E1B2F'" if t["kind"] == "miss" else
                    "fill='#f5a623' fill-opacity='0.55' stroke='#f5a623' stroke-dasharray='3,2'")
            bars.append(f"<rect x='{cx-bar_w/2:.1f}' y='{top:.1f}' width='{bar_w:.1f}' "
                        f"height='{max(hh,1):.1f}' rx='2' {fill}/>")
        lc = "#f5a623" if t["kind"] == "projected" else "#7a9ab8"
        labs.append(f"<text x='{cx:.1f}' y='{H-6}' text-anchor='middle' "
                    f"font-family='monospace' font-size='7' fill='{lc}'>{_esc(t['label'])}</text>")
    legend = (
        "<div style='display:flex;gap:12px;flex-wrap:wrap;font-family:monospace;"
        "font-size:10px;color:#7a9ab8;margin:2px 0 6px'>"
        "<span><span style='color:#3fbf7f'>█</span> beat</span>"
        "<span><span style='color:#9E1B2F'>█</span> miss</span>"
        "<span><span style='color:#7a9ab8'>╌</span> estimate</span>"
        "<span><span style='color:#f5a623'>▦</span> projected</span>"
        "</div>"
    )
    st.markdown(
        legend
        + f"<svg width='100%' height='{H}' viewBox='0 0 {W} {H}' style='max-width:100%'>"
        + f"<line x1='{pad_l}' y1='{zy:.1f}' x2='{W-pad_r}' y2='{zy:.1f}' stroke='#1e3a5f'/>"
        + "".join(bars) + "".join(labs) + "</svg>",
        unsafe_allow_html=True)

    if eps_history:
        _fq = _look_name() == "Fortune"
        _hd = "#5C3A1A" if _fq else "#4a6a8a"
        _qcol = "#2C2416" if _fq else "#b0c8e8"
        _acol = "#1A1208" if _fq else "#ffffff"
        _ecol = "#5C5346" if _fq else "#7a9ab8"
        rows = []
        for q in reversed(eps_history):
            a = f"${q['actual']:.2f}" if q.get("actual") is not None else "--"
            e = f"${q['estimate']:.2f}" if q.get("estimate") is not None else "--"
            if q.get("surprise") is not None:
                sur = float(q["surprise"])
                if sur >= 10:
                    cls, sc = "mw-good", "#3fbf7f"
                elif sur >= 0:
                    cls, sc = "mw-mid", "#E87722"
                else:
                    cls, sc = "mw-bad", "#9E1B2F"
                s = f"<span class='{cls}' style='color:{sc};font-weight:700'>{sur:+.1f}%</span>"
            else:
                s = "--"
            rows.append(
                f"<tr>"
                f"<td style='padding:3px 8px;font-family:monospace;font-size:11px;color:{_qcol}'>{_esc(q.get('quarter'))}</td>"
                f"<td style='padding:3px 8px;font-family:monospace;font-size:11px;color:{_acol};font-weight:700;text-align:right'>{a}</td>"
                f"<td style='padding:3px 8px;font-family:monospace;font-size:11px;color:{_ecol};text-align:right'>{e}</td>"
                f"<td style='padding:3px 8px;font-family:monospace;font-size:11px;text-align:right'>{s}</td>"
                f"</tr>"
            )
        _md_html(
            "<table style='width:100%;border-collapse:collapse'>"
            "<thead><tr>"
            f"<th style='padding:3px 8px;font-family:monospace;font-size:9px;color:{_hd};text-align:left;text-transform:uppercase'>Quarter</th>"
            f"<th style='padding:3px 8px;font-family:monospace;font-size:9px;color:{_hd};text-align:right;text-transform:uppercase'>Actual</th>"
            f"<th style='padding:3px 8px;font-family:monospace;font-size:9px;color:{_hd};text-align:right;text-transform:uppercase'>Est</th>"
            f"<th style='padding:3px 8px;font-family:monospace;font-size:9px;color:{_hd};text-align:right;text-transform:uppercase'>Surprise</th>"
            "</tr></thead><tbody>" + "".join(rows) + "</tbody></table>"
        )

    if eps_forward:
        st.markdown(
            "<div style='font-family:monospace;font-size:10px;color:#f5a623;"
            "letter-spacing:.5px;text-transform:uppercase;margin:10px 0 2px'>"
            "Forward Projections (analyst consensus)</div>",
            unsafe_allow_html=True)
        frows = []
        for f in eps_forward:
            est = f"${f['estimate']:.2f}" if f.get("estimate") is not None else "--"
            na = str(f["n_analysts"]) if f.get("n_analysts") else "--"
            ecol = "#3fbf7f" if (f.get("estimate") or 0) >= 0 else "#9E1B2F"
            frows.append(
                f"<tr>"
                f"<td style='padding:3px 8px;font-family:monospace;font-size:11px;color:#f5a623'>{_esc(f.get('period'))}</td>"
                f"<td style='padding:3px 8px;font-family:monospace;font-size:11px;color:{ecol};text-align:right;font-weight:500'>{est}</td>"
                f"<td style='padding:3px 8px;font-family:monospace;font-size:11px;color:#7a9ab8;text-align:right'>{na}</td>"
                f"</tr>"
            )
        _md_html(
            "<table style='width:100%;border-collapse:collapse'>"
            "<thead><tr>"
            "<th style='padding:3px 8px;font-family:monospace;font-size:9px;color:#4a6a8a;text-align:left;text-transform:uppercase'>Period</th>"
            "<th style='padding:3px 8px;font-family:monospace;font-size:9px;color:#4a6a8a;text-align:right;text-transform:uppercase'>Est EPS</th>"
            "<th style='padding:3px 8px;font-family:monospace;font-size:9px;color:#4a6a8a;text-align:right;text-transform:uppercase'>Analysts</th>"
            "</tr></thead><tbody>" + "".join(frows) + "</tbody></table>"
        )


def render_dividend_info(info: dict | None) -> None:
    """Ignition Scanner dividend block: payout, yield, dates, frequency, ratio."""
    info = info or {}
    rate = info.get("dividendRate")
    yield_ = info.get("dividendYield")
    if yield_ is None and info.get("_divYieldPct") is not None:
        yield_ = info.get("_divYieldPct")
    last_div = info.get("lastDividendValue")
    ex_date = info.get("exDividendDate")
    next_pay = info.get("dividendDate")
    last_pay = info.get("lastDividendDate")
    payout = info.get("payoutRatio")
    freq_raw = info.get("dividendFrequency")

    if not rate and not yield_ and not last_div:
        if info.get("_data_issues"):
            st.caption("Dividend data unavailable — " + "; ".join(
                str(x) for x in info["_data_issues"]))
        else:
            st.caption("This stock does not currently pay a dividend.")
        return

    def _fmt_date(ts):
        if ts is None:
            return None
        try:
            if isinstance(ts, (int, float)):
                return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%b %d, %Y")
            d = pd.to_datetime(ts, errors="coerce")
            return d.strftime("%b %d, %Y") if pd.notna(d) else None
        except Exception:
            return None

    def _to_dt(ts):
        if ts is None:
            return None
        try:
            if isinstance(ts, (int, float)):
                return datetime.fromtimestamp(ts, tz=timezone.utc)
            d = pd.to_datetime(ts, errors="coerce")
            return d.to_pydatetime() if pd.notna(d) else None
        except Exception:
            return None

    yld_pct = None
    if yield_ is not None:
        try:
            y = float(yield_)
            # Yahoo/dump mix fractions (0.007) with already-percent (0.78).
            yld_pct = y * 100.0 if y <= 0.25 else y
        except (TypeError, ValueError):
            yld_pct = None

    freq_label = "--"
    per_payment = last_div
    freq_months = None
    if freq_raw:
        freq_label = str(freq_raw).title()
    elif rate and last_div and last_div > 0:
        ratio = round(float(rate) / float(last_div))
        freq_label = {1: "Annual", 2: "Semi-annual", 4: "Quarterly",
                      12: "Monthly"}.get(ratio, f"{ratio}×/yr")
        freq_months = {1: 12, 2: 6, 4: 3, 12: 1}.get(ratio)

    now = datetime.now(timezone.utc)
    next_pay_dt = _to_dt(next_pay)
    next_pay_est = False
    if next_pay_dt is None or next_pay_dt < now:
        ex_dt = _to_dt(ex_date)
        if ex_dt is not None and freq_months:
            projected = ex_dt
            while projected < now:
                m = projected.month - 1 + freq_months
                projected = projected.replace(
                    year=projected.year + m // 12, month=m % 12 + 1)
            next_pay_dt = projected + timedelta(days=21)
            next_pay_est = True
        elif last_pay is not None and freq_months:
            lp = _to_dt(last_pay)
            if lp is not None:
                projected = lp
                while projected < now:
                    m = projected.month - 1 + freq_months
                    projected = projected.replace(
                        year=projected.year + m // 12, month=m % 12 + 1)
                next_pay_dt = projected
                next_pay_est = True

    rows = []
    if rate is not None:
        rows.append(mrow("Annual Payout", "Total dollars paid per share per year.",
                         f"<span style='font-family:monospace;color:#3fbf7f;font-weight:500'>${float(rate):.2f}</span>/share"))
    if per_payment is not None:
        rows.append(mrow("Per Payment", "Dollar amount of each individual dividend payment.",
                         f"<span style='font-family:monospace;color:#b0c8e8'>${float(per_payment):.2f}</span>"))
    if yld_pct is not None:
        yc = "#3fbf7f" if yld_pct >= 4 else ("#d0b040" if yld_pct >= 2 else "#7a9ab8")
        rows.append(mrow("Dividend Yield", "Annual payout as % of current price. 4%+ = high yield.",
                         f"<span style='font-family:monospace;color:{yc};font-weight:500'>{yld_pct:.2f}%</span>"))
    if freq_label != "--":
        rows.append(mrow("Frequency", "How often the dividend is paid.",
                         f"<span style='font-family:monospace;color:#b0c8e8'>{_esc(freq_label)}</span>"))
    _ex = _fmt_date(ex_date)
    if _ex:
        rows.append(mrow("Ex-Dividend Date", "Buy BEFORE this date to receive the next dividend.",
                         f"<span style='font-family:monospace;color:#f5a623'>{_ex}</span>"))
    if next_pay_dt is not None:
        _np = next_pay_dt.strftime("%b %d, %Y")
        est_tag = " <span style='font-size:9px;color:#7a9ab8'>(est.)</span>" if next_pay_est else ""
        tip = ("Projected next payment date based on ex-dividend date and payment frequency."
               if next_pay_est else
               "Next scheduled dividend payment date from the company.")
        rows.append(mrow("Next Payout Date", tip,
                         f"<span style='font-family:monospace;color:#3fbf7f;font-weight:500'>{_np}</span>{est_tag}"))
    _lp = _fmt_date(last_pay)
    if _lp:
        rows.append(mrow("Last Pay Date", "When the most recent dividend was actually paid out.",
                         f"<span style='font-family:monospace;color:#b0c8e8'>{_lp}</span>"))
    if payout is not None:
        try:
            pr_pct = float(payout) * 100 if float(payout) < 1 else float(payout)
        except (TypeError, ValueError):
            pr_pct = None
        if pr_pct is not None:
            pc = "#3fbf7f" if pr_pct < 60 else ("#d0b040" if pr_pct < 90 else "#9E1B2F")
            rows.append(mrow("Payout Ratio", "% of earnings paid as dividends. Under 60% = sustainable. Over 90% = at risk.",
                             f"<span style='font-family:monospace;color:{pc}'>{pr_pct:.1f}%</span>"))

    if rows:
        _md_html("<table style='width:100%;border-collapse:collapse'><tbody>"
                 + "".join(rows) + "</tbody></table>")
    else:
        st.caption("Dividend data unavailable for this ticker.")


def _profile_url(u) -> str:
    s = str(u or "").strip()
    if s.startswith(("http://", "https://")):
        return s
    if s.startswith("www."):
        return "https://" + s
    return ""


def _ov_na(v, default="N/A"):
    if v is None or v == "" or (isinstance(v, float) and not np.isfinite(v)):
        return default
    return str(v)


def _ov_fiscal_ye(v) -> str:
    if v in (None, "", "N/A"):
        return "N/A"
    months = ("", "January", "February", "March", "April", "May", "June",
              "July", "August", "September", "October", "November", "December")
    try:
        n = int(v)
        if 1 <= n <= 12:
            return months[n]
        if n > 10_000:
            return pd.Timestamp(n, unit="s").strftime("%B")
    except Exception:
        pass
    return str(v)


def _ov_row(label, value, tip=None, html_value=False):
    """IGNITION Analyze `irow` — label left, value right, optional tooltip."""
    tip_html = (f" <span title='{_esc(tip)}' style='cursor:help;color:{_fq_muted()};"
                f"font-size:11px'>ℹ️</span>") if tip else ""
    val = value if html_value else _esc(_ov_na(value))
    st.markdown(
        f"<div style='display:flex;justify-content:space-between;gap:12px;"
        f"padding:6px 0;border-bottom:1px solid {_fq_line()}'>"
        f"<span style='color:{_fq_muted()};flex-shrink:0'>{_esc(label)}{tip_html}</span>"
        f"<span style='font-weight:600;color:#F6F4E9;text-align:right'>{val}</span>"
        f"</div>",
        unsafe_allow_html=True)


def _lookup_profile_info(tk, info):
    """Dump/analyzer pack first. Yahoo profile only if the write-up is missing
    and Yahoo is not in cooldown — avoids a multi-second lookup stall."""
    biz = dict(info or {})
    if biz.get("longBusinessSummary") or biz.get("description"):
        return biz
    try:
        from mw_yf import cooling
        if cooling():
            return biz
        live = _yf_info(tk) or {}
    except Exception:
        return biz
    if not live:
        return biz
    if live.get("longBusinessSummary") or live.get("description"):
        biz.update({k: live[k] for k in live if live.get(k) not in (None, "")})
    else:
        for k, v in live.items():
            if v not in (None, "") and not biz.get(k):
                biz[k] = v
    return biz


def render_business_summary(info: dict, tk: str) -> None:
    """Company Overview + Business Summary — IGNITION Analyze Overview tab."""
    info = info or {}
    text = str(info.get("longBusinessSummary") or info.get("description")
               or info.get("Description") or "").strip()
    officers = info.get("companyOfficers") or []
    ceo = "N/A"
    if isinstance(officers, (list, tuple)):
        for o in officers:
            if isinstance(o, dict) and "ceo" in str(o.get("title") or "").lower():
                ceo = o.get("name") or "N/A"
                break
        if ceo == "N/A" and officers and isinstance(officers[0], dict):
            ceo = officers[0].get("name") or "N/A"
    emps = info.get("fullTimeEmployees")
    try:
        emps_s = f"{int(emps):,}" if emps else "N/A"
    except (TypeError, ValueError):
        emps_s = "N/A"
    url = _profile_url(info.get("website"))
    site = (f"<a href='{_esc(url)}' target='_blank' rel='noopener noreferrer' "
            f"style='color:{ACCENT}'>{_esc(url)}</a>" if url else "N/A")

    st.subheader("🏢 Company Overview")
    st.caption(HELP["biz_summary"])
    c1, c2 = st.columns(2)
    with c1:
        _ov_row("Full Name", info.get("longName") or info.get("shortName") or tk)
        _ov_row("Exchange", info.get("exchange") or info.get("fullExchangeName"),
                "The stock exchange where shares are listed and traded")
        _ov_row("Sector", info.get("sector"),
                "GICS sector classification — broad industry group the company belongs to")
        _ov_row("Industry", info.get("industry"),
                "Specific industry within the sector")
        _ov_row("Country", info.get("country"),
                "Country where the company is headquartered")
        _ov_row("Employees", emps_s,
                "Total number of full-time employees")
        _ov_row("Website", site, html_value=True)
    with c2:
        _ov_row("CEO", ceo,
                "Chief Executive Officer — the top executive responsible for running the company")
        _ov_row("Fiscal YE", _ov_fiscal_ye(info.get("fiscalYearEnd")
                                          or info.get("lastFiscalYearEnd")),
                "Fiscal Year End — the month the company closes its annual accounting period")
        _ov_row("Audit Risk", info.get("auditRisk"),
                "Score 1–10 rating audit-related governance risk. Lower = less risk")
        _ov_row("Board Risk", info.get("boardRisk"),
                "Score 1–10 rating board structure and independence risk. Lower = less risk")
        _ov_row("Comp Risk", info.get("compensationRisk"),
                "Compensation Risk — score 1–10 rating executive pay structure risk. Lower = less risk")
        _ov_row("SH Rights", info.get("shareHolderRightsRisk"),
                "Shareholder Rights Risk — score 1–10. High = management has too much power vs shareholders")
        _ov_row("Overall Risk", info.get("overallRisk"),
                "Overall governance risk score 1–10. Combines audit, board, compensation and shareholder rights scores")

    st.markdown("#### Business Summary")
    if text:
        _sum_col = "#5C3A1A" if _look_name() == "Fortune" else "#ccc"
        st.markdown(
            f"<div style='color:{_sum_col};line-height:1.6;padding:4px 0 10px'>"
            f"{_esc(text)}</div>",
            unsafe_allow_html=True)
    else:
        st.info(f"No published business description for **{tk}**. "
                "Common for some ETFs, funds, and crypto — or the profile "
                "feed is rate-limited. Try again in a minute.")


def _qnum(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if np.isfinite(v) else None


def _qalong(v, knots):
    v = float(v)
    if v <= knots[0][0]:
        return float(knots[0][1])
    if v >= knots[-1][0]:
        return float(knots[-1][1])
    for (x0, y0), (x1, y1) in zip(knots, knots[1:]):
        if v <= x1:
            span = (x1 - x0) or 1.0
            return float(y0) + (v - x0) / span * (float(y1) - float(y0))
    return float(knots[-1][1])


def _render_quant_radar(key_prefix, *, pe, pb, ps, roe, roa, om, opm, gm, pm,
                        fcfm, roce, pio, eg, rg, rsi, ret3, ma50, ma200, px,
                        div_yield, div_rate, payout):
    """Five-spoke quant rating: Growth, Income, Momentum, Quality, Value."""
    spokes = []

    def _spoke(name, scores, bits, empty="no data"):
        got = [(s, b) for s, b in zip(scores, bits) if s is not None and b]
        if not got:
            spokes.append({"name": name, "score": 0.0, "detail": empty, "live": False})
            return
        spokes.append({
            "name": name,
            "score": sum(s for s, _ in got) / len(got),
            "detail": " · ".join(b for _, b in got),
            "live": True,
        })

    gs, gb = [], []
    for label, raw in (("Rev", rg), ("Earn", eg)):
        v = _qnum(raw)
        if v is None:
            continue
        pct = v * 100.0
        gs.append(_qalong(pct, [(-30, 8), (0, 40), (8, 62), (15, 80), (30, 100)]))
        gb.append(f"{label} {pct:+.0f}%")
    _spoke("Growth", gs, gb, "no growth data")

    inc_s, inc_b = [], []
    yld = _qnum(div_yield)
    if yld is None:
        rate, price = _qnum(div_rate), _qnum(px)
        if rate and price:
            yld = rate / price
    if yld is not None:
        yld_pct = yld * 100.0 if yld <= 0.25 else yld
        base = _qalong(yld_pct, [(0, 8), (0.5, 28), (1.5, 48), (2.5, 65), (4, 85), (6, 100)])
        pr = _qnum(payout)
        if pr is not None:
            pr_pct = pr * 100.0 if pr < 1 else pr
            if pr_pct > 60:
                base = max(8.0, base - _qalong(pr_pct, [(60, 0), (90, 25), (150, 50)]))
            inc_b.append(f"Payout {pr_pct:.0f}%")
        inc_s.append(base)
        inc_b.insert(0, f"Yield {yld_pct:.1f}%")
    if not inc_s:
        inc_s, inc_b = [8.0], ["no dividend"]
    _spoke("Income", inc_s, inc_b, "no dividend")

    ms, mb = [], []
    rsi_v = _qnum(rsi)
    if rsi_v is not None:
        ms.append(max(15.0, 100.0 - min(80.0, abs(rsi_v - 55.0) * 1.8)))
        mb.append(f"RSI {rsi_v:.0f}")
    ret_v = _qnum(ret3)
    if ret_v is not None:
        ms.append(_qalong(ret_v, [(-30, 15), (0, 45), (15, 75), (40, 100)]))
        mb.append(f"3M {ret_v:+.0f}%")
    px_v, ma50_v, ma200_v = _qnum(px), _qnum(ma50), _qnum(ma200)
    if px_v and ma50_v:
        gap = (px_v - ma50_v) / ma50_v * 100.0
        ms.append(_qalong(gap, [(-20, 20), (0, 55), (8, 88), (20, 70), (45, 40)]))
        mb.append(f"{gap:+.0f}% vs 50d")
    if ma50_v and ma200_v:
        ms.append(85.0 if ma50_v > ma200_v else 32.0)
        mb.append("golden cross" if ma50_v > ma200_v else "death cross")
    _spoke("Momentum", ms, mb, "no price trend")

    qs, qb = [], []
    for label, raw, knots in (
        ("ROCE", roce, [(0, 15), (8, 55), (15, 80), (30, 100)]),
        ("Gross", gm, [(0, 15), (30, 55), (50, 80), (70, 100)]),
        ("Op margin", opm if opm is not None else om, [(0, 20), (5, 50), (15, 80), (30, 100)]),
        ("FCF", fcfm, [(0, 20), (5, 50), (10, 78), (20, 100)]),
        ("Profit", pm, [(0, 20), (5, 50), (15, 80), (30, 100)]),
        ("ROE", roe, [(0, 15), (8, 55), (15, 80), (30, 100)]),
        ("ROA", roa, [(0, 15), (4, 55), (8, 80), (15, 100)]),
    ):
        v = _qnum(raw)
        if v is None:
            continue
        pct = v * 100.0
        qs.append(8.0 if pct < 0 else _qalong(pct, knots))
        qb.append(f"{label} {pct:.0f}%")
    pio_v = _qnum(pio)
    if pio_v is not None:
        qs.append(max(0.0, min(100.0, pio_v / 9.0 * 100.0)))
        qb.append(f"Piotroski {pio_v:.0f}/9")
    _spoke("Quality", qs, qb, "no quality data")

    pe, pb, ps = _qnum(pe), _qnum(pb), _qnum(ps)
    vs, vb = [], []
    if pe is not None:
        vs.append(8.0 if pe < 0 else _qalong(pe, [(0, 100), (15, 100), (25, 78), (40, 45), (60, 12), (90, 8)]))
        vb.append("loss-making" if pe < 0 else f"P/E {pe:.1f}x")
    if pb is not None:
        vs.append(_qalong(pb, [(0, 100), (1, 100), (3, 78), (6, 45), (10, 12)]))
        vb.append(f"P/B {pb:.2f}x")
    if ps is not None:
        vs.append(_qalong(ps, [(0, 100), (2, 90), (5, 70), (10, 40), (16, 12)]))
        vb.append(f"P/S {ps:.1f}x")
    _spoke("Value", vs, vb, "no valuation")

    live = [s for s in spokes if s.get("live")]
    if len(live) < 2:
        st.caption("Not enough fundamentals yet for a quant radar.")
        return

    score = sum(s["score"] for s in live) / len(live)
    tone = "#3fbf7f" if score >= 70 else ("#C6A15B" if score >= 50 else "#9E1B2F")
    best = max(live, key=lambda s: s["score"])
    soft = min(live, key=lambda s: s["score"])

    import plotly.graph_objects as go
    # Repeat the first spoke so the stroke returns to it. A score of 100 sits
    # on the clip edge and Plotly drops that last segment, so draw it just inside.
    rr = [min(float(s["score"]), 99.4) for s in spokes]
    tt = [s["name"] for s in spokes]
    dd = [[s["detail"], f"{s['score']:.0f}"] for s in spokes]
    rr, tt, dd = rr + [rr[0]], tt + [tt[0]], dd + [dd[0]]
    fig = go.Figure()
    fig.add_trace(go.Scatterpolar(
        r=rr, theta=tt, customdata=dd,
        mode="lines+markers",
        fill="toself",
        fillcolor=("rgba(140,106,50,0.38)" if _look_name() == "Fortune"
                   else "rgba(0,229,255,0.18)"),
        line=dict(color="#5C3A1A" if _look_name() == "Fortune" else "#00e5ff",
                  width=3),
        marker=dict(size=8, color="#8C6A32" if _look_name() == "Fortune" else "#00e5ff"),
        cliponaxis=False,
        hovertemplate="<b>%{theta}</b>  %{customdata[1]}<br>%{customdata[0]}<extra></extra>",
        name="Quant",
    ))
    fig.update_layout(
        height=420,
        margin=dict(l=72, r=72, t=48, b=48),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color="#5C3A1A" if _look_name() == "Fortune" else "#e8edf5",
                  family="JetBrains Mono, monospace"),
        showlegend=False,
        polar=dict(
            bgcolor="#FFFCF6" if _look_name() == "Fortune" else "#0c1829",
            radialaxis=dict(
                range=[0, 100],
                showline=False,
                gridcolor="#C6A15B" if _look_name() == "Fortune" else "rgba(30,45,69,0.7)",
                tickfont=dict(size=9, color="#5C5346" if _look_name() == "Fortune" else "#6b7fa3"),
                tickvals=[25, 50, 75, 100],
                angle=90,
            ),
            angularaxis=dict(
                gridcolor="#C6A15B" if _look_name() == "Fortune" else "rgba(30,45,69,0.7)",
                linecolor="#8C6A32" if _look_name() == "Fortune" else "rgba(30,45,69,0.7)",
                tickfont=dict(size=12, color="#5C3A1A" if _look_name() == "Fortune" else "#e8edf5"),
                rotation=90,
                direction="clockwise",
            ),
        ),
    )
    box = f"{key_prefix}_quant"
    _fq = _look_name() == "Fortune"
    st.markdown(
        f"<style>.st-key-{box}{{background:{'#FFFCF6' if _fq else '#0c1829'};"
        f"border:1px solid {'#E3D5BE' if _fq else '#1e2d45'} !important;"
        f"border-radius:12px}}</style>",
        unsafe_allow_html=True)
    with st.container(border=True, key=box):
        st.markdown(
            "<div style='font-family:JetBrains Mono,monospace;font-size:13px;"
            f"font-weight:700;color:{'#8A6A2F' if _fq else '#00e5ff'};letter-spacing:.6px'>Quant Rating</div>"
            f"<div style='color:{'#5C5346' if _fq else '#6b7fa3'};font-size:12px;margin:2px 0 6px'>"
            "Same shape as the Sector Rotation Radar. 0–100, higher is the "
            "better side of that lens.</div>",
            unsafe_allow_html=True)
        left, right = st.columns([1.35, 0.85], vertical_alignment="center")
        with left:
            _fig_show(fig, width="stretch", key=f"{box}_chart")
        rows = []
        for s in spokes:
            if not s.get("live"):
                col = "#5C5346" if _fq else "#6b7fa3"
            else:
                col = "#3fbf7f" if s["score"] >= 70 else ("#C6A15B" if s["score"] >= 45 else "#9E1B2F")
            rows.append(
                f"<div style='display:flex;justify-content:space-between;gap:10px;margin-top:6px'>"
                f"<span style='color:{'#2C2416' if _fq else '#e8edf5'}'>{_esc(s['name'])}</span>"
                f"<b style='color:{col};font-family:monospace'>{s['score']:.0f}</b></div>"
                f"<div style='color:{'#5C5346' if _fq else '#6b7fa3'};font-size:11px;line-height:1.3'>{_esc(s['detail'])}</div>")
        right.markdown(
            f"<div style='font-size:42px;font-weight:800;line-height:1;color:{tone};"
            f"font-family:JetBrains Mono,monospace'>{score:.0f}</div>"
            f"<div style='color:{'#5C5346' if _fq else '#6b7fa3'};font-size:11px;letter-spacing:1px;margin-bottom:8px'>"
            f"QUANT / 100</div>"
            f"<div style='color:{'#5C3A1A' if _fq else '#9aa8bd'};font-size:12px;margin-bottom:6px'>"
            f"Strongest {_esc(best['name'])} {best['score']:.0f}"
            f" · softest {_esc(soft['name'])} {soft['score']:.0f}</div>"
            + "".join(rows),
            unsafe_allow_html=True)


def render_ignition_analyzer(tk: str, closes: pd.DataFrame,
                            key_prefix: str = "az", pack=None):
    """The IGNITION Stock Analyzer: dump → Alpaca → yfinance chain,
    three-column deep dive.

    key_prefix keeps widget keys unique when this block is drawn from more
    than one tab in the same run (Streamlit renders every tab).
    Pass `pack` from a lookup that already ran `_analyzer` so this does not
    fetch the same chain a second time.
    """
    if isinstance(pack, (tuple, list)) and len(pack) >= 4:
        info, hist, eps_history, eps_forward = pack[0], pack[1], pack[2], pack[3]
    else:
        info, hist, eps_history, eps_forward = _analyzer(tk, asof, ver=ce.ENGINE_VERSION)
    info = info or {}
    if hist is None or not hasattr(hist, "empty"):
        hist = pd.DataFrame()

    px = float(info.get("currentPrice") or info.get("regularMarketPrice") or
               info.get("previousClose") or
               (hist.Close.iloc[-1] if not hist.empty else 0) or 0)
    live = {}
    try:
        _tk = str(tk).strip().upper()
        live, _ = _live_one(_tk, _px_nonce())
        live = live or {}
        if _tk in live:
            px = live[_tk]
    except Exception:
        try:
            live = ce.live_prices([str(tk).strip().upper()]) or {}
            _tk = str(tk).strip().upper()
            if _tk in live:
                px = live[_tk]
        except Exception:
            live = {}
    name = info.get("shortName") or info.get("longName") or tk
    sec = info.get("sector") or ""
    ind = info.get("industry") or ""
    sec_display = f"{sec} / {ind}" if (sec and ind) else (sec or ind or "--")
    mcap = info.get("marketCap"); pe = info.get("trailingPE"); fwpe = info.get("forwardPE")
    pb = info.get("priceToBook"); ps = info.get("priceToSalesTrailing12Months")
    beta = info.get("beta")
    _yr = price_range_window(hist, 252, px)
    if _yr and _yr["high"] != _yr["low"]:
        hi52, lo52 = _yr["high"], _yr["low"]
    else:
        hi52 = info.get("fiftyTwoWeekHigh") or 0
        lo52 = info.get("fiftyTwoWeekLow") or 0
        if (not hi52 or not lo52) and not hist.empty:
            _fb = price_range_window(hist, len(hist), px)
            if _fb:
                hi52, lo52 = _fb["high"], _fb["low"]
    spf = info.get("shortPercentOfFloat"); sratio = info.get("shortRatio")
    am = info.get("targetMeanPrice"); al = info.get("targetLowPrice"); ah = info.get("targetHighPrice")
    nana = info.get("numberOfAnalystOpinions") or 0
    rg = info.get("revenueGrowth"); eg = info.get("earningsGrowth")
    pm = info.get("profitMargins"); om = info.get("operatingMargins")
    roe = info.get("returnOnEquity"); roa = info.get("returnOnAssets")
    deq = info.get("debtToEquity"); cr = info.get("currentRatio")
    roce = info.get("_roce"); gm = info.get("_gross_margin")
    opm = info.get("_op_margin"); cfm = info.get("_cf_margin")
    fcfm = info.get("_fcf_margin")
    aus = ((am - px) / px * 100) if (am and px > 0) else None

    # technicals from history — compute whatever the bar count can support
    rsi_v = ma50_v = ma200_v = macd_v = macd_s = vol_avg = vol_td = None
    pct1d = pct5d = pct1m = pct3m = atr = bb_u = bb_m = bb_l = None
    if not hist.empty:
        _hcols = {str(c).lower(): c for c in hist.columns}
        _cl_c = _hcols.get("close")
        cl = pd.to_numeric(hist[_cl_c], errors="coerce").dropna() if _cl_c else pd.Series(dtype=float)
        _vl_c = _hcols.get("volume")
        vl = pd.to_numeric(hist[_vl_c], errors="coerce").dropna() if _vl_c else pd.Series(dtype=float)
        if len(cl) >= 15:
            try:
                dlt = cl.diff()
                g = dlt.clip(lower=0)
                ls = (-dlt.clip(upper=0))
                avg_g = g.ewm(alpha=1 / 14, min_periods=14, adjust=False).mean()
                avg_l = ls.ewm(alpha=1 / 14, min_periods=14, adjust=False).mean()
                r3 = (100 - 100 / (1 + avg_g / avg_l.replace(0, np.nan))).dropna()
                rsi_v = float(r3.iloc[-1]) if not r3.empty else None
            except Exception:
                pass
        if len(cl) >= 26:
            try:
                e12 = cl.ewm(span=12, adjust=False).mean()
                e26 = cl.ewm(span=26, adjust=False).mean()
                ml = e12 - e26
                macd_v = float(ml.iloc[-1])
                macd_s = float(ml.ewm(span=9, adjust=False).mean().iloc[-1])
            except Exception:
                pass
        if len(cl) >= 50:
            ma50_v = float(cl.rolling(50).mean().iloc[-1])
        if len(cl) >= 200:
            ma200_v = float(cl.rolling(200).mean().iloc[-1])
        if len(vl) >= 21:
            vol_avg = float(vl.iloc[-21:-1].mean())
            vol_td = float(vl.iloc[-1])
        _last = float(cl.iloc[-1]) if len(cl) else None
        if _last and _last != 0:
            for att, nn in (("pct1d", 2), ("pct5d", 6), ("pct1m", 22), ("pct3m", 66)):
                if len(cl) >= nn:
                    base = float(cl.iloc[-nn])
                    if base:
                        locals_v = (_last - base) / base * 100
                        if att == "pct1d":
                            pct1d = locals_v
                        elif att == "pct5d":
                            pct5d = locals_v
                        elif att == "pct1m":
                            pct1m = locals_v
                        else:
                            pct3m = locals_v
        _hi_c, _lo_c = _hcols.get("high"), _hcols.get("low")
        if _hi_c and _lo_c and len(cl) >= 15:
            try:
                hlc = hist[[_hi_c, _lo_c, _cl_c]].apply(pd.to_numeric, errors="coerce")
                tr = pd.concat([
                    hlc[_hi_c] - hlc[_lo_c],
                    (hlc[_hi_c] - hlc[_cl_c].shift()).abs(),
                    (hlc[_lo_c] - hlc[_cl_c].shift()).abs(),
                ], axis=1).max(axis=1)
                _atr_s = tr.ewm(alpha=1 / 14, min_periods=14, adjust=False).mean().dropna()
                atr = float(_atr_s.iloc[-1]) if not _atr_s.empty else None
            except Exception:
                pass
        if len(cl) >= 20:
            bm = cl.rolling(20).mean()
            bs = cl.rolling(20).std()
            bb_m = float(bm.iloc[-1])
            bb_u = float((bm + 2 * bs).iloc[-1])
            bb_l = float((bm - 2 * bs).iloc[-1])

    try:
        _dr = _drivers(tk, asof)
        cpush = float(_dr.push.sum()) if not _dr.empty else None
    except Exception:
        cpush = None

    pills = ""
    if rsi_v is not None:
        if rsi_v < 30: pills += az_pill("RSI Oversold", True)
        elif rsi_v > 70: pills += az_pill("RSI Overbought", False)
        elif 45 < rsi_v < 65: pills += az_pill("RSI Sweet Spot", True)
        else: pills += az_pill("RSI Neutral", None)
    if macd_v is not None and macd_s is not None:
        pills += az_pill("MACD Bullish" if macd_v > macd_s else "MACD Bearish", macd_v > macd_s)
    if ma50_v is not None and ma200_v is not None:
        pills += az_pill("Golden Cross" if ma50_v > ma200_v else "Death Cross", ma50_v > ma200_v)
    elif info.get("_scan_golden_cross") is not None:
        pills += az_pill("Golden Cross" if info["_scan_golden_cross"] >= 1 else "No Golden Cross",
                         info["_scan_golden_cross"] >= 1)
    if vol_avg and vol_td:
        if vol_td > vol_avg * 1.5: pills += az_pill("High Volume", True)
        elif vol_td < vol_avg * 0.5: pills += az_pill("Low Volume", None)
    if spf and spf > 0.15: pills += az_pill("High Short Interest", None)
    if aus is not None and aus > 15: pills += az_pill(f"Analyst Upside {aus:.0f}%", True)
    elif aus is not None and aus < -10: pills += az_pill(f"Above Target {aus:.0f}%", False)
    if cpush is not None and cpush > 0.5: pills += az_pill("Cascade Tailwind", True)
    elif cpush is not None and cpush < -0.5: pills += az_pill("Cascade Headwind", False)

    _md_html('<div class="hub-sec lg" style="--sc:#7FD4FF">🔥 Stock Analyzer</div>')
    m1, m2, m3 = st.columns(3)
    m1.metric("Price", f"${px:,.2f}" if px else "--")
    m2.metric("Target", f"${am:,.2f}" if am else "--",
              delta=f"{aus:.1f}%" if aus is not None else None,
              help="Analyst consensus mean target and implied upside.")
    m3.metric("Ann. Vol", f"{(hist.Close.pct_change().tail(21).std() * (252 ** 0.5)):.0%}"
              if not hist.empty and len(hist) > 22 else "--",
              help="Annualised 21-day volatility.")
    st.markdown(f"<div style='margin:6px 0 4px'><strong>{_esc(name)}</strong>  "
                f"<span style='color:{_fq_muted()};font-size:13px'>{_esc(sec_display)}</span></div>",
                unsafe_allow_html=True)
    if pills:
        st.markdown(f"<div style='margin:6px 0 12px'>{pills}</div>", unsafe_allow_html=True)
    for iss in info.get("_data_issues", []):
        st.caption(f"⚠️ {iss}")
    st.markdown("<hr style='border-color:#1e3a5f;margin:10px 0'>", unsafe_allow_html=True)

    try:
        _render_quant_radar(
            key_prefix, pe=pe, pb=pb, ps=ps, roe=roe, roa=roa, om=om, opm=opm,
            gm=gm, pm=pm, fcfm=fcfm, roce=roce, pio=info.get("_scan_piotroski"),
            eg=eg, rg=rg, rsi=rsi_v, ret3=pct3m, ma50=ma50_v, ma200=ma200_v,
            px=px, div_yield=info.get("dividendYield", info.get("_divYieldPct")),
            div_rate=info.get("dividendRate"), payout=info.get("payoutRatio"))
    except Exception as _qe:
        st.caption(f"Quant radar unavailable: {_qe}")

    colA, colB, colC = st.columns(3)
    with colA:
        with az_section("Price Range Analysis", key_prefix):
            _pr_labels = list(PRICE_RANGE_OPTS)
            _pr_default = _pr_labels.index(PRICE_RANGE_DEFAULT) \
                if PRICE_RANGE_DEFAULT in _pr_labels else len(_pr_labels) - 2
            _pr_pick = st.selectbox(
                "Lookback", _pr_labels, index=_pr_default,
                key=f"{key_prefix}_prange",
                help=HELP["price_range"])
            _pr_spec = PRICE_RANGE_OPTS[_pr_pick]
            _rw = price_range_window(hist, _pr_spec, px)
            if _rw and px:
                _hi, _lo = _rw["high"], _rw["low"]
                pp = max(0.0, min(1.0, (px - _lo) / (_hi - _lo))) if _hi != _lo else 0.5
                bc = "#3fbf7f" if pp > 0.7 else ("#d0b040" if pp > 0.35 else "#9E1B2F")
                _off_hi = ((px - _hi) / _hi * 100) if _hi else None
                _asked = 252 if _pr_spec == "ytd" else int(_pr_spec)
                _short = _rw["n"] < (_asked * 0.85) if _pr_spec != "ytd" else False
                _span = f"{_fmt_bar_date(_rw['start'])} – {_fmt_bar_date(_rw['end'])}"
                _pr_bg = "#FFFCF6" if _look_name() == "Fortune" else "#0d1e33"
                _pr_line = "#E3D5BE" if _look_name() == "Fortune" else "#1e3a5f"
                _pr_ink = "#5C3A1A" if _look_name() == "Fortune" else "#7a9ab8"
                _pr_track = "#E7DCC8" if _look_name() == "Fortune" else "#081325"
                st.markdown(
                    f"<div style='background:{_pr_bg};border:1px solid {_pr_line};border-radius:8px;padding:12px 14px;margin-bottom:10px'>"
                    f"<div style='display:flex;justify-content:space-between;font-family:monospace;font-size:11px;color:{_pr_ink};margin-bottom:6px'>"
                    f"<span>Low ${_lo:,.2f}<br><span style='font-size:10px'>{_fmt_bar_date(_rw['low_dt'])}</span></span>"
                    f"<span style='text-align:right'>High ${_hi:,.2f}<br><span style='font-size:10px'>{_fmt_bar_date(_rw['high_dt'])}</span></span></div>"
                    f"<div style='background:{_pr_track};border-radius:4px;height:10px;position:relative'>"
                    f"<div style='background:{bc};height:10px;border-radius:4px;width:{int(pp*100)}%'></div></div>"
                    f"<div style='text-align:center;font-family:monospace;font-size:12px;color:{bc};margin-top:6px'>"
                    f"${px:,.2f} · {int(pp*100)}% of range"
                    f"{'' if _off_hi is None else f' · {_off_hi:+.1f}% vs high'}</div>"
                    f"<div style='text-align:center;font-size:11px;color:{_pr_ink};margin-top:4px'>"
                    f"{_esc(_pr_pick)} · {_rw['n']} sessions · {_span}</div></div>",
                    unsafe_allow_html=True)
                if _short:
                    st.caption(f"Only {_rw['n']} sessions on hand — showing everything available "
                               f"(asked for ~{_asked}).")
            else:
                st.caption("Not enough price history to draw this window.")
        with az_section("Price Performance", key_prefix):
            mtable([mrow("1 Day", "Daily price change vs yesterday's close.", pct_color(pct1d)),
                    mrow("5 Day", "Five trading days — roughly one week.", pct_color(pct5d)),
                    mrow("1 Month", "~22 trading days. Near-term trend.", pct_color(pct1m)),
                    mrow("3 Month", "~66 trading days (one quarter).", pct_color(pct3m))])
        with az_section("Technical Signals", key_prefix):
            rows = []
            if rsi_v is not None:
                if 45 < rsi_v < 65:
                    rt, ri = "good", "sweet spot"
                elif rsi_v > 70:
                    rt, ri = "bad", "overbought"
                elif rsi_v < 30:
                    rt, ri = "mid", "oversold"
                else:
                    rt, ri = "mid", "neutral"
                rows.append(mrow("RSI (14d)", "0-100. Below 30 oversold, above 70 overbought, 45-65 momentum sweet spot.",
                                 f"{_sig_txt(f'{rsi_v:.1f}', rt)} {_sig_txt(ri, rt)}"))
            if macd_v is not None and macd_s is not None:
                mt = "good" if macd_v > macd_s else "bad"
                rows.append(mrow("MACD", "MACD above its signal line = buyers in control.",
                                 f"{_sig_txt(f'{macd_v:.3f}', mt)} {_sig_txt('bullish' if mt == 'good' else 'bearish', mt)}"))
            if ma50_v is not None:
                pvs = (px - ma50_v) / ma50_v * 100
                rows.append(mrow("50-Day MA", "Price just above = support; below = watch for reclaim.",
                                 f"${ma50_v:,.2f} {_sig_txt(f'({pvs:+.1f}%)', 'good' if pvs >= 0 else 'bad')}"))
            if ma200_v is not None:
                golden = ma50_v is not None and ma50_v > ma200_v
                rows.append(mrow("200-Day MA", "Golden Cross (50MA over 200MA) = major trend signal.",
                                 f"${ma200_v:,.2f} {_sig_txt('golden cross' if golden else 'below 50MA', 'good' if golden else 'bad')}"))
            if atr is not None:
                rows.append(mrow("ATR (14d)", "Average True Range — typical daily travel in dollars.",
                                 _sig_txt(f"${atr:,.2f}", "ink")))
            if bb_u is not None and bb_l is not None:
                if px > bb_u:
                    bt, bpos = "bad", "above upper"
                elif px < bb_l:
                    bt, bpos = "bad", "below lower"
                else:
                    bt, bpos = "good", "inside"
                rows.append(mrow("Bollinger 20/2", "Price vs 2-sigma bands: outside the bands = stretched.",
                                 f"{_sig_txt(bpos, bt)} {_sig_txt(f'${bb_l:,.0f}–${bb_u:,.0f}', 'ink')}"))
            if rows:
                mtable(rows)

    with colB:
        with az_section("Short Interest & Growth", key_prefix):
            rows = []
            if spf is not None:
                rows.append(mrow("Short % Float", "% of float sold short. 15%+ = squeeze fuel if price runs.",
                                 az_tag_inv(spf * 100, 20, 10, "{:.1f}", "%")))
            if sratio is not None:
                rows.append(mrow("Days to Cover", "Shares short / avg volume. High = shorts forced to chase.",
                                 az_tag_inv(sratio, 5, 3, "{:.1f}", "d")))
            if rg is not None:
                rows.append(mrow("Revenue Growth", "YoY revenue growth. Double-digit attracts institutions.",
                                 az_tag(rg * 100, 10, 3, "{:.1f}", "%")))
            if eg is not None:
                rows.append(mrow("Earnings Growth", "YoY EPS growth — faster than revenue = margin expansion.",
                                 az_tag(eg * 100, 10, 3, "{:.1f}", "%")))
            _last = next((q for q in reversed(eps_history) if q.get("surprise") is not None), None)
            if _last:
                _sur = float(_last["surprise"])
                _stn = "good" if _sur >= 10 else ("mid" if _sur >= 0 else "bad")
                rows.append(mrow("Earnings Surprise", "Last quarter EPS vs estimates. 10%+ beat = momentum fuel.",
                                 f"{_sig_txt(f'{_sur:+.1f}%', _stn)} vs estimates"))
            if rows:
                mtable(rows)
            else:
                st.caption("No short-interest or growth data from any source.")
        with az_section("Earnings Breakdown (EPS Trend)", key_prefix):
            render_eps_trend(eps_history, eps_forward,
                             why=next((i for i in info.get("_data_issues", []) if "EPS" in i), ""),
                             source=str(info.get("_eps_source") or ""))
        with az_section("Dividend", key_prefix):
            render_dividend_info(info)

    with colC:
        with az_section("Valuation", key_prefix):
            rows = []
            if mcap:
                tier = ("mega" if mcap >= 2e11 else "large" if mcap >= 1e10 else
                        "mid" if mcap >= 2e9 else "small" if mcap >= 3e8 else "micro")
                rows.append(mrow("Market Cap", "Share price × shares outstanding.",
                                 f"<span style='font-family:monospace;color:#b0c8e8'>${mcap/1e9:,.1f}B</span> <span style='font-size:11px;color:#7a9ab8'>{tier} cap</span>"))
            if pe:
                rows.append(mrow("P/E Ratio", "Price per dollar of trailing earnings.",
                                 az_tag_inv(pe, 40, 25, "{:.1f}", "x"),
                                 metric_scale(pe, 0, 60, 25, 40, "good under 25x",
                                              higher=False, neg_bad=True)))
            if fwpe:
                rows.append(mrow("Forward P/E", "P/E on next-12-month estimates. Below trailing = growth expected.",
                                 f"<span style='font-family:monospace;color:#b0c8e8'>{fwpe:.1f}x</span>",
                                 metric_scale(fwpe, 0, 60, 25, 40, "good under 25x",
                                              higher=False, neg_bad=True)))
            if pb:
                rows.append(mrow("P/B Ratio", "Below 1 = under book value; above 3 = premium.",
                                 az_tag_inv(pb, 6, 3, "{:.2f}", "x"),
                                 metric_scale(pb, 0, 10, 3, 6, "good under 3x", higher=False)))
            if ps:
                rows.append(mrow("P/S Ratio", "Below 2x reasonable; above 10x = growth premium.",
                                 az_tag_inv(ps, 10, 5, "{:.2f}", "x"),
                                 metric_scale(ps, 0, 16, 5, 10, "good under 5x", higher=False)))
            if beta is not None:
                rows.append(mrow("Beta", "Sensitivity to the market. 1 = moves with SPY; 2 = twice the swing.",
                                 f"<span style='font-family:monospace;color:#b0c8e8'>{beta:.2f}</span>"))
            if rows:
                mtable(rows)
            else:
                st.caption("No valuation data from any source.")
        if any(x is not None for x in (pm, om, roe, roa, deq, cr,
                                       roce, gm, opm, cfm, fcfm)):
            with az_section("Financial Health", key_prefix):
                rows = []
                if roce is not None: rows.append(mrow("ROCE", "Return on Capital Employed: operating income / (total assets − current liabilities). Felix's favorite capital-efficiency lens — 15%+ is elite.", az_tag(roce * 100, 15, 8, "{:.1f}", "%"), metric_scale(roce * 100, 0, 40, 15, 8, "good 15%+")))
                if gm is not None: rows.append(mrow("Gross Margin", "Gross profit / revenue — the moat test. 60%+ means pricing power nobody can compete away.", az_tag(gm * 100, 50, 30, "{:.1f}", "%"), metric_scale(gm * 100, 0, 80, 50, 30, "good 50%+")))
                if opm is not None: rows.append(mrow("Operating Margin", "Operating income / revenue — what's left after running the business.", az_tag(opm * 100, 15, 5, "{:.1f}", "%"), metric_scale(opm * 100, 0, 40, 15, 5, "good 15%+")))
                elif om is not None: rows.append(mrow("Operating Margin", "Operating income / revenue.", az_tag(om * 100, 15, 5, "{:.1f}", "%"), metric_scale(om * 100, 0, 40, 15, 5, "good 15%+")))
                if cfm is not None: rows.append(mrow("Cash Flow Margin", "Operating cash flow / revenue — earnings are an opinion, cash is a fact.", az_tag(cfm * 100, 15, 8, "{:.1f}", "%"), metric_scale(cfm * 100, 0, 40, 15, 8, "good 15%+")))
                if fcfm is not None: rows.append(mrow("FCF Margin", "Free cash flow / revenue — cash left after capex; what owners actually keep.", az_tag(fcfm * 100, 10, 5, "{:.1f}", "%"), metric_scale(fcfm * 100, 0, 30, 10, 5, "good 10%+")))
                if pm is not None: rows.append(mrow("Profit Margin", "Net income / revenue.", az_tag(pm * 100, 15, 5, "{:.1f}", "%"), metric_scale(pm * 100, 0, 40, 15, 5, "good 15%+")))
                if roe is not None: rows.append(mrow("ROE", "Return on equity.", az_tag(roe * 100, 15, 8, "{:.1f}", "%"), metric_scale(roe * 100, 0, 40, 15, 8, "good 15%+")))
                if roa is not None: rows.append(mrow("ROA", "Return on assets.", az_tag(roa * 100, 8, 4, "{:.1f}", "%"), metric_scale(roa * 100, 0, 20, 8, 4, "good 8%+")))
                if deq is not None: rows.append(mrow("Debt / Equity", "Leverage — lower is safer.", az_tag_inv(deq, 150, 80, "{:.0f}", "%"), metric_scale(deq, 0, 250, 80, 150, "good under 80%", higher=False)))
                if cr is not None: rows.append(mrow("Current Ratio", "Short-term assets / liabilities. Above 1.5 healthy.", az_tag(cr, 1.5, 1.0, "{:.2f}", "x"), metric_scale(cr, 0, 3, 1.5, 1.0, "good 1.5x+")))
                mtable(rows)
        scan_rows = []
        for lab, key, hi, lo, fmt, suf, tip, scale in (
            ("Piotroski", "_scan_piotroski", 7, 5, "{:.0f}", "/9", "9-point fundamental health score from the nightly scan. 7+ = fortress.", (0, 9, 7, 5, "good 7+", False)),
            ("Golden Cross", "_scan_golden_cross", 1, 0.5, "{:.1f}", "", "1 = 50MA above 200MA in the nightly scan.", (0, 1, 1, 0.5, "good 1", False)),
            ("ROIC", "_scan_roic", 0.15, 0.08, "{:.1%}", "", "Return on invested capital — the macro simulator's #1 quality marker.", None),
            ("MFI", "_scan_mfi", 55, 45, "{:.0f}", "", "Money Flow Index from the nightly scan.", (0, 100, 55, 45, "good 55+", False)),
            ("Squeeze Score", "_scan_squeeze", 60, 40, "{:.0f}", "", "Nightly short-squeeze composite.", (0, 100, 60, 40, "good 60+", False)),
            ("Clean Setup", "_scan_clean_setup", 60, 40, "{:.0f}", "", "Your Clean Setup preset score from the nightly scan.", (0, 100, 60, 40, "good 60+", False)),
        ):
            v = info.get(key)
            if v is not None and np.isfinite(v):
                if key == "_scan_roic":
                    bar = metric_scale(v * 100, 0, 40, 15, 8, "good 15%+")
                else:
                    bar = metric_scale(v, scale[0], scale[1], scale[2], scale[3], scale[4])
                scan_rows.append(mrow(lab, tip, az_tag(v, hi, lo, fmt, suf), bar))
        if scan_rows:
            with az_section("Nightly Scan Signals", key_prefix):
                mtable(scan_rows)

    pack = {}
    try:
        pack = _lk_insiders(str(tk).strip().upper(), "v4") or {}
    except Exception as _ie:
        log_exc("lookup_insiders", _ie)
        pack = {}
    with az_section("Insider Ownership", key_prefix):
        def _pct_txt(v):
            return "--" if v is None else f"{float(v):.1f}%"
        def _sh_txt(v):
            try:
                return f"{int(round(float(v))):,}"
            except (TypeError, ValueError):
                return "—"
        def _usd_txt(v):
            try:
                x = float(v)
            except (TypeError, ValueError):
                return "—"
            if not np.isfinite(x):
                return "—"
            ax = abs(x)
            if ax >= 1e6:
                return f"${x/1e6:,.1f}M"
            if ax >= 1e3:
                return f"${x/1e3:,.0f}K"
            return f"${x:,.0f}"
        ins_p = pack.get("insider_pct")
        inst_p = pack.get("inst_pct")
        net90 = pack.get("net_90d")
        nb, ns = int(pack.get("buys_90d") or 0), int(pack.get("sells_90d") or 0)
        net_col = GREEN if (net90 is not None and net90 > 0) else (
            RED if (net90 is not None and net90 < 0) else DIM)
        net_lbl = ("net buying" if (net90 is not None and net90 > 0) else
                   "net selling" if (net90 is not None and net90 < 0) else "flat")
        rows = [
            mrow("Insiders", "Shares held by officers and directors. High skin in the game.",
                 f"<span style='font-family:monospace;color:#b0c8e8'>{_pct_txt(ins_p)}</span>"),
            mrow("Institutions", "Percent of shares held by funds and other institutions.",
                 f"<span style='font-family:monospace;color:#b0c8e8'>{_pct_txt(inst_p)}</span>"),
        ]
        if pack.get("purch_n") is not None or pack.get("sale_n") is not None:
            rows.append(mrow(
                "6-month tape",
                "Yahoo's last-6-month Form 4 summary: purchases vs sales (shares).",
                f"<span class='mw-good' style='color:{GREEN}'>{_sh_txt(pack.get('purch_shares'))} bought</span>"
                f" · <span class='mw-bad' style='color:{RED}'>{_sh_txt(pack.get('sale_shares'))} sold</span>"
                f" · net {_sh_txt(pack.get('net_shares'))}"))
        rows.append(mrow(
            "90-day open market",
            "Cash buys minus cash sells in the last 90 days. Awards and option exercises are excluded.",
            f"<span class='mw-good' style='font-family:monospace;color:{GREEN};font-weight:700'>{nb} buys</span>"
            f" / <span class='mw-bad' style='font-family:monospace;color:{RED};font-weight:700'>{ns} sells</span>"
            f" · <span class='{'mw-good' if (net90 or 0) > 0 else ('mw-bad' if (net90 or 0) < 0 else '')}' "
            f"style='font-family:monospace;color:{net_col};font-weight:700'>"
            f"{_usd_txt(net90)} {net_lbl}</span>"))
        mtable(rows)
        if (ins_p is None and inst_p is None
                and not pack.get("owners") and not pack.get("trades")):
            st.caption("Insider filings did not load for this name. Look the ticker up again.")
        owners = list(pack.get("owners") or [])
        _own_lbl = f"Top 10 owners · {len(owners)}" if owners else "Top 10 owners"
        with st.expander(_own_lbl, expanded=False):
            if owners:
                odf = pd.DataFrame(owners)
                _ost = odf.style.format(
                    {"Shares": "{:,.0f}"}, na_rep="—",
                    subset=["Shares"] if "Shares" in odf.columns else [])
                if "Flag" in odf.columns:
                    _ost = _ost.map(_css_owner_flag, subset=["Flag"])
                _show_df(
                    _ost, width="stretch", hide_index=True,
                    height=_fit_list_height(min(len(odf), 10)),
                    column_config=_scan_col_cfgs({
                        "Owner": st.column_config.Column(help="Insider or 13F institution. Repeat filings are summed."),
                        "Role": st.column_config.Column(help="Title on the Form 4, or Institution for 13F holders."),
                        "Shares": st.column_config.Column(help="Total reported shares for this owner."),
                        "Flag": st.column_config.Column(
                            help="BlackRock, Vanguard, State Street, Trump, or a sitting U.S. senator."),
                        "Date": st.column_config.Column(help="Latest filing date in the combined rows."),
                    }))
            else:
                st.caption("No holder list on file for this name.")
        trades = list(pack.get("trades") or [])
        _f4_lbl = f"Recent Form 4 activity · {len(trades)}" if trades else "Recent Form 4 activity"
        with st.expander(_f4_lbl, expanded=False):
            if trades:
                tdf = pd.DataFrame(trades)
                _tst = tdf.style.format(
                    {"Shares": "{:,.0f}", "Value": "${:,.0f}"},
                    na_rep="—", subset=["Shares", "Value"])
                if "Action" in tdf.columns:
                    _tst = _tst.map(_css_insider_act, subset=["Action"])
                    if _look_name() == "Fortune":
                        _act_cls = pd.DataFrame("", index=tdf.index, columns=tdf.columns)
                        _act_cls["Action"] = [
                            "mw-buy" if str(v).strip().lower() == "buy"
                            else ("mw-sell" if str(v).strip().lower() == "sell" else "")
                            for v in tdf["Action"]
                        ]
                        _tst = _tst.set_td_classes(_act_cls)
                _show_df(
                    _tst, width="stretch", hide_index=True,
                    height=_fit_list_height(min(len(tdf), 12)),
                    column_config=_scan_col_cfgs({
                        "Date": st.column_config.Column(help="Form 4 start date."),
                        "Insider": st.column_config.Column(help="Officer, director, or 10% holder."),
                        "Role": st.column_config.Column(help="Title on the filing."),
                        "Action": st.column_config.Column(
                            help="Buy/Sell are open-market. Grant, Exercise, and Gift are not cash conviction."),
                        "Shares": st.column_config.Column(help="Share count on the filing."),
                        "Value": st.column_config.Column(help="Dollar value when Yahoo reports a price."),
                    }))
            else:
                st.caption("No Form 4 trades on file for this name.")


def render_outcome_forecast(oc, tk, *, pressure=None, outlook=None,
                            key_prefix: str = "lk"):
    """Forecast card: odds-of-gain dial, cascade pressure, outlook.
    100-dots waffle and histogram stay behind More views."""
    import math
    med, pu = oc["med21"], oc["p_up"]
    n = oc["n"]
    acol = GREEN if pu >= 0.55 else (RED if pu < 0.45 else "#d0b040")
    frac = min(max(pu, 0.02), 0.98)
    ang = math.pi * (1 - frac)
    ax, ay = 80 + 65 * math.cos(ang), 85 - 65 * math.sin(ang)

    right = ""
    if pressure:
        pv, plabel, pcol = pressure["val"], pressure["label"], pressure["color"]
        ptxt = "n/a" if pv is None else f"{pv:+.2f}"
        right += (
            f"<div style='font-size:13px;color:{_fq_muted()};letter-spacing:.06em;"
            f"text-transform:uppercase;margin-bottom:6px;'>Net cascade pressure</div>"
            f"<div style='font-size:2em;font-weight:700;color:{pcol};line-height:1.15;'>{ptxt}</div>"
            f"<div style='font-size:1.05em;color:{pcol};margin:4px 0 16px;'>{_esc(plabel)}</div>"
        )
    if outlook:
        right += (
            f"<div style='border-left:4px solid {outlook['color']};padding:8px 0 8px 16px;'>"
            f"<div style='font-size:1.25em;font-weight:700;'>{outlook['emo']} Outlook</div>"
            f"<div style='font-size:1.05em;color:{_fq_ink()};margin-top:6px;line-height:1.45;'>{_esc(outlook['text'])}</div>"
            f"</div>"
        )
    if not right:
        right = f"<div style='color:{_fq_muted()};font-size:1.05em;'>across {n:,} look-alike cases</div>"
    _fq = _look_name() == "Fortune"
    _fc_bg = "#FFFCF6" if _fq else "linear-gradient(135deg,#0d1b2a,#1a2d45)"
    _fc_line = "#E3D5BE" if _fq else "#1e3a5f"
    _fc_ink = "#5C3A1A" if _fq else "#e8f4fd"
    _fc_num = "#2C2416" if _fq else "#F6F4E9"
    _fc_track = "#E7DCC8" if _fq else "#12233c"
    if _fq and outlook:
        right = right.replace("color:#2C2416", "color:#5C5346")

    st.markdown(f"""<div style="background:{_fc_bg};
      border:1px solid {_fc_line};border-radius:14px;padding:24px 28px 22px;margin-bottom:16px;">
      <div style="font-size:1.45em;font-weight:700;color:{_fc_ink};letter-spacing:.3px;margin-bottom:14px;">
        🌦 Forecast</div>
      <div style="display:flex;align-items:center;justify-content:space-between;gap:28px;flex-wrap:wrap;">
      <div title="Share of the {n:,} analog cases that were positive 21 sessions later. 50% = coin flip.">
        <svg viewBox="0 0 160 95" style="width:240px;max-width:100%;">
          <path d="M15,85 A65,65 0 0 1 145,85" fill="none" stroke="{_fc_track}" stroke-width="14" stroke-linecap="round"/>
          <path d="M15,85 A65,65 0 0 1 {ax:.1f},{ay:.1f}" fill="none" stroke="{acol}" stroke-width="14" stroke-linecap="round"/>
          <text x="80" y="66" text-anchor="middle" font-size="28" font-weight="700" fill="{_fc_num}">{pu:.0%}</text>
          <text x="80" y="88" text-anchor="middle" font-size="11" fill="{DIM}">odds of gain - 21 sessions</text>
        </svg>
      </div>
      <div style="flex:1;min-width:260px;">{right}</div>
      </div>
    </div>""", unsafe_allow_html=True)

    with st.expander("🔬 More views — 100 look-alikes & full distribution"):
        n_pop = int(round(oc["p_pop"] * 100))
        n_up = max(int(round(pu * 100)) - n_pop, 0)
        n_crash = int(round(oc["p_drop"] * 100))
        n_dn = max(100 - n_pop - n_up - n_crash, 0)
        n_crash = 100 - n_pop - n_up - n_dn
        dots = []
        for cnt, col in ((n_pop, "#3fbf7f"), (n_up, "#1d5a41"),
                         (n_dn, "#5a2626"), (n_crash, "#9E1B2F")):
            dots += [f"<span style='width:14px;height:14px;border-radius:50%;background:{col};'></span>"] * cnt
        w1, w2 = st.columns([1, 1.2])
        w1.markdown("<div style='display:grid;grid-template-columns:repeat(10,14px);gap:4px;'>"
                    + "".join(dots) + "</div>", unsafe_allow_html=True)
        w2.markdown(f"""<div style="font-size:14px;line-height:2;">
          <div><span style="color:#3fbf7f;font-weight:700;">● {n_pop}</span> <span style="color:{_fq_muted()};">exploded +15% or more</span></div>
          <div><span style="color:{GREEN};font-weight:700;">● {n_up}</span> <span style="color:{_fq_muted()};">gained</span></div>
          <div><span style="color:{RED};font-weight:700;">● {n_dn}</span> <span style="color:{_fq_muted()};">lost</span></div>
          <div><span style="color:#9E1B2F;font-weight:700;">● {n_crash}</span> <span style="color:{_fq_muted()};">crashed −15% or worse</span></div>
          <div style="font-size:12px;color:{_fq_muted()};border-top:1px solid {_fq_line()};padding-top:6px;margin-top:4px;">
            100 dots summarising {n:,} real historical cases</div></div>""",
                    unsafe_allow_html=True)
        import plotly.graph_objects as go
        figh = go.Figure(go.Histogram(x=oc["dist"] * 100, nbinsx=60,
                                      marker_color=ACCENT, opacity=0.85))
        figh.add_vline(x=0, line_color="#F6F4E9", line_width=1)
        figh.add_vline(x=med * 100, line_color=GREEN, line_dash="dash",
                       annotation_text="median", annotation_font_color=GREEN)
        figh.update_layout(height=220, paper_bgcolor="rgba(0,0,0,0)",
                           plot_bgcolor="rgba(255,255,255,0.03)", font_color="#EAF2FF",
                           margin=dict(l=10, r=10, t=10, b=30),
                           xaxis_title="return over next 21 sessions (%)",
                           showlegend=False)
        _fig_show(figh, width="stretch",
                        key=f"{key_prefix}_hist_{tk}")


def _open_analysis(tk: str):
    st.session_state["mw_analyze"] = tk


# ── Hybrid screener identity cards (Stock Lookup, above Price Range Analysis)
_HY_UP = "#26c485"
_HY_DN = "#ef5350"
_HY_WARN = "#e8c547"
_HY_MUTED = "#4a7fa0"


def _hy_finite(val, default=None):
    try:
        f = float(val)
    except (TypeError, ValueError):
        return default
    return f if np.isfinite(f) else default


def _lookup_forecast_bundle(tk: str, df: pd.DataFrame):
    """Analog forecast + cascade pressure + outlook, or None if too thin."""
    try:
        F, R = _analog_library(asof)
        oc = ce.outcome_forecast(tk, F, R, hist=df)
    except Exception:
        return None
    if not oc or oc.get("n", 0) < 60:
        return None
    try:
        dr = _drivers(tk, asof)
    except Exception:
        dr = pd.DataFrame()
    if dr is None or dr.empty:
        tail, tcol, tlabel = None, DIM, "no reliable upstream drivers"
    else:
        tail = float(dr.push.sum())
        tcol = GREEN if tail > 0.5 else (RED if tail < -0.5 else DIM)
        tlabel = ("tailwind — upstream waves are pushing it UP" if tail > 0.5 else
                  "headwind — upstream waves are pushing it DOWN" if tail < -0.5 else
                  "neutral — no meaningful wave pressure")
    score = (
        (1 if oc["med21"] > 0.01 else -1 if oc["med21"] < -0.01 else 0)
        + (1 if oc["p_up"] >= 0.56 else -1 if oc["p_up"] <= 0.46 else 0)
        + (1 if tail is not None and tail > 0.5 else
           -1 if tail is not None and tail < -0.5 else 0)
    )
    v_emo, v_txt, v_col = (
        ("🌞", "Favorable — analogs lean positive AND the cascade is pushing the same way.", GREEN) if score >= 2 else
        ("🌤", "Mildly favorable — the tilt is real but modest. Half-size territory.", GREEN) if score == 1 else
        ("🌧", "Unfavorable — look-alikes lost ground and/or waves are pushing against it.", RED) if score <= -1 else
        ("⛅", "Mixed — no measurable edge either way. Doing nothing is a position.", DIM))
    return dict(
        oc=oc,
        pressure={"val": tail, "label": tlabel, "color": tcol},
        outlook={"emo": v_emo, "text": v_txt, "color": v_col},
    )


def render_hybrid_lookup_header(tk: str, info: dict, df: pd.DataFrame,
                                px: float, chg: float, stats: dict,
                                *, live_on: bool = False,
                                src_label: str | None = None,
                                px_src: str | None = None,
                                key_prefix: str = "lk",
                                show_forecast: bool = True) -> None:
    """Identity card (+ optional analog forecast) above Price Range Analysis."""
    info = info or {}
    stats = stats or {}
    name = info.get("longName") or info.get("shortName") or tk
    sector = info.get("sector") or ""
    industry = info.get("industry") or ""
    if not sector:
        try:
            sector = (ce.dump_fundamentals(tk) or {}).get("Sector") or ""
        except Exception:
            pass
    chg_pct = _hy_finite(chg, 0.0) * 100.0
    chg_col = _HY_UP if chg_pct >= 0 else _HY_DN
    chg_sym = "▲" if chg_pct >= 0 else "▼"
    target = _hy_finite(info.get("targetMeanPrice") or info.get("targetMean"))
    upside = ((target - px) / px * 100.0) if (target and px) else None
    tgt_col = _HY_UP if (upside is not None and upside >= 0) else _HY_DN
    tgt_html = ""
    if target:
        up_txt = (f"<span style='color:{tgt_col};font-weight:600;'>"
                  f"{upside:+.1f}%</span>" if upside is not None else "")
        tgt_html = (
            f"<div style='font-size:1.05em;color:{'#5C5346' if _look_name() == 'Fortune' else '#7fb3d3'};margin-top:8px;'>"
            f"Target <span style='color:{'#5C3A1A' if _look_name() == 'Fortune' else '#e8f4fd'};font-weight:700;'>${target:,.2f}</span>"
            f"{(' · ' + up_txt) if up_txt else ''}</div>"
        )
    _src_txt = (px_src or ("Alpaca" if live_on else "") or src_label or "").strip()
    if _src_txt.lower() in ("alpaca", "alpaca history (live)"):
        _badge_col, _badge = "#3ecf8e", "LIVE · Alpaca"
    elif _src_txt.lower() in ("yahoo", "yahoo history"):
        _badge_col, _badge = "#7fb3d3", "LIVE · Yahoo"
    elif _src_txt.lower() in ("dump", "nightly dump"):
        _badge_col, _badge = _HY_MUTED, "EOD · nightly dump"
    elif _src_txt:
        _badge_col, _badge = _HY_MUTED, _src_txt
    else:
        _badge_col, _badge = _HY_MUTED, ""
    live_html = (
        f"<div style='font-size:0.78em;color:{_badge_col};margin-top:6px;"
        f"letter-spacing:.04em;font-weight:600;'>{_esc(_badge)}</div>"
        if _badge else ""
    )

    def _sgn(v):
        v = _hy_finite(v)
        if v is None:
            return _HY_MUTED
        if v > 0:
            return _HY_UP
        if v < 0:
            return _HY_DN
        return _HY_MUTED

    r5 = _hy_finite(stats.get("r5"))
    r21 = _hy_finite(stats.get("r21"))
    rsi = _hy_finite(stats.get("rsi"))
    rvol = _hy_finite(stats.get("rvol"))
    rp = _hy_finite(stats.get("rangepos"))
    av = _hy_finite(stats.get("vol21"))
    if rsi is None:
        rsi_col = _HY_MUTED
    elif rsi >= 70:
        rsi_col = _HY_DN
    elif rsi <= 30:
        rsi_col = _HY_UP
    elif 40 <= rsi <= 65:
        rsi_col = _HY_UP
    else:
        rsi_col = _HY_WARN
    rsi_txt = "—" if rsi is None else f"{rsi:.0f}" + (
        " hot" if rsi >= 70 else " washed out" if rsi <= 30 else "")
    if rvol is None:
        rvol_col = _HY_MUTED
    elif rvol >= 1.5:
        rvol_col = _HY_UP
    elif rvol >= 1.0:
        rvol_col = _HY_WARN
    else:
        rvol_col = _HY_DN
    if rp is None:
        rp_col = _HY_MUTED
    elif rp >= 0.50:
        rp_col = _HY_UP
    else:
        rp_col = _HY_DN
    if av is None:
        av_col = _HY_MUTED
    elif av >= 0.60:
        av_col = _HY_DN
    elif av >= 0.30:
        av_col = _HY_WARN
    else:
        av_col = _HY_UP

    earn_ed = None
    try:
        earn_ed = ce._coerce_earn_date((info or {}).get("_next_earnings"))
    except Exception:
        earn_ed = None
    if earn_ed is None:
        try:
            earn_ed = ce._coerce_earn_date(
                _tk_earnings(str(tk).strip().upper()).get(str(tk).strip().upper()))
        except Exception:
            earn_ed = None
    earn_days = None
    if earn_ed is not None:
        try:
            today_ny = ce._ny_calendar_date()
            earn_days = (earn_ed - today_ny).days
        except Exception:
            earn_days = None
    earn_sub = f"{earn_ed:%b} {earn_ed.day}" if earn_ed is not None else ""
    if earn_ed is None or earn_days is None:
        earn_txt, earn_col = "—", _HY_MUTED
        earn_tip = "No upcoming earnings date on file."
    elif earn_days < 0:
        earn_txt, earn_col = "Done", _HY_MUTED
        earn_tip = f"Last print on file {earn_ed:%a %b %d}."
    elif earn_days == 0:
        earn_txt, earn_col = "Today", _HY_DN
        earn_tip = f"Earnings {earn_ed:%a %b %d}. Print is today — binary gap risk."
    elif earn_days <= 7:
        earn_txt, earn_col = f"{earn_days}d", _HY_DN
        earn_tip = f"Next earnings {earn_ed:%a %b %d}. Inside a week — binary event."
    elif earn_days <= 21:
        earn_txt, earn_col = f"{earn_days}d", _HY_WARN
        earn_tip = f"Next earnings {earn_ed:%a %b %d}. Inside 21 sessions."
    else:
        earn_txt, earn_col = f"{earn_days}d", _HY_UP
        earn_tip = f"Next earnings {earn_ed:%a %b %d}. Clear of the near print."

    _fq = _look_name() == "Fortune"
    _chip_bg = "#F6F1E7" if _fq else "#0a1929"
    _chip_lab = "#5C5346" if _fq else _HY_MUTED
    _card = ("#FFFCF6" if _fq else
             "linear-gradient(135deg,#0d1b2a 0%,#1a2d45 100%)")
    _card_line = "#E3D5BE" if _fq else "#1e3a5f"
    _name_col = "#5C3A1A" if _fq else "#e8f4fd"
    _sub_col = "#5C5346" if _fq else "#7fb3d3"
    _tick_bg = "#F3EBDD" if _fq else "#0d2137"

    def _chip(label, value, color="#c5dff0", tip="", sub=""):
        tip_html = (f" <span title='{_esc(tip)}' style='cursor:help;color:{_chip_lab};"
                    f"font-size:0.85em;'>ⓘ</span>") if tip else ""
        sub_html = (
            f"<div style='font-size:0.72em;font-weight:600;color:{color};"
            f"opacity:0.9;margin-top:3px;'>{_esc(sub)}</div>"
            if sub else ""
        )
        return (
            f"<div style='text-align:center;background:{_chip_bg};border-radius:10px;"
            f"padding:16px 8px;flex:1 1 0;min-width:0;border:1px solid {_card_line};"
            f"border-left:3px solid {color};'>"
            f"<div style='font-size:0.85em;color:{_chip_lab};text-transform:uppercase;"
            f"letter-spacing:.06em;'>{label}{tip_html}</div>"
            f"<div style='font-size:1.45em;font-weight:700;color:{color};margin-top:6px;"
            f"line-height:1.15;'>{_esc(value)}</div>{sub_html}</div>"
        )

    chips = (
        _chip("5d", f"{r5:+.1%}" if r5 is not None else "—", _sgn(r5),
              "Return over the last 5 sessions. Green = up, red = down.")
        + _chip("21d", f"{r21:+.1%}" if r21 is not None else "—", _sgn(r21),
                "Return over the last month of sessions. Green = up, red = down.")
        + _chip("RSI 14", rsi_txt, rsi_col,
                "Momentum: 40–65 healthy (green), 70+ overbought (red), 30− washed and bounce-prone (green), approaching either extreme (amber).")
        + _chip("RVOL", f"{rvol:.2f}x" if rvol is not None else "—", rvol_col,
                "5d avg volume vs 63d avg. 1.5x+ unusual attention (green), 1.0–1.5x normal (amber), below 1x quiet (red).")
        + _chip("Range pos", f"{rp:.0%}" if rp is not None else "—", rp_col,
                "Where price sits in its 63-day range. Upper half = strength (green); lower half = weakness (red).")
        + _chip("Ann. vol", f"{av:.0%}" if av is not None else "—", av_col,
                "Annualised 21-day volatility. Under 30% calm (green), 30–60% lively (amber), 60%+ wide swings (red).")
        + _chip("Earnings", earn_txt, earn_col, earn_tip, sub=earn_sub)
    )
    _md_html(
        f"""<div style="background:{_card};
        border:1px solid {_card_line};border-radius:14px;padding:28px 28px 24px;margin-bottom:16px;">
        <div style="display:flex;justify-content:space-between;align-items:flex-start;flex-wrap:wrap;gap:16px;">
          <div style="flex:1;min-width:220px;">
            <div style="font-size:2.05em;font-weight:700;color:{_name_col};letter-spacing:-0.5px;line-height:1.15;">
              {_esc(name)}
              <span style="font-size:0.48em;font-weight:500;color:{_name_col};
              background:{_tick_bg};padding:4px 12px;border-radius:6px;margin-left:10px;
              vertical-align:middle;">{_esc(tk)}</span>
            </div>
            <div style="font-size:1.15em;color:{_sub_col};margin-top:8px;">
              {_esc(sector)}{" · " + _esc(industry) if industry else ""}
            </div>
          </div>
          <div style="text-align:right;flex-shrink:0;">
            <div style="font-size:2.8em;font-weight:700;color:{_name_col};line-height:1;">
              {"$" + f"{px:,.2f}" if px else "N/A"}
            </div>
            <div style="font-size:1.2em;color:{chg_col};font-weight:600;margin-top:4px;">
              {chg_sym} {abs(chg_pct):.2f}% today
            </div>
            {live_html}
            {tgt_html}
          </div>
        </div>
        <div style="display:flex;gap:10px;margin-top:22px;">
          {chips}
        </div></div>"""
    )

    if show_forecast:
        bundle = _lookup_forecast_bundle(tk, df)
        if bundle:
            render_outcome_forecast(
                bundle["oc"], tk,
                pressure=bundle["pressure"],
                outlook=bundle["outlook"],
                key_prefix=key_prefix,
            )
        else:
            _md_html(
                f"<div style='background:{'#FFFCF6' if _look_name() == 'Fortune' else 'linear-gradient(135deg,#0d1b2a,#1a2d45)'};"
                f"border:1px solid {'#E3D5BE' if _look_name() == 'Fortune' else '#1e3a5f'};border-radius:14px;padding:24px 28px;"
                f"margin-bottom:16px;'>"
                f"<div style='font-size:1.45em;font-weight:700;color:{'#5C3A1A' if _look_name() == 'Fortune' else '#e8f4fd'};"
                f"letter-spacing:.3px;margin-bottom:12px;'>🌦 Forecast</div>"
                f"<div style='color:{_HY_MUTED};font-size:1.05em;line-height:1.5;'>"
                f"Not enough look-alike history to forecast this one honestly "
                f"(needs ~70 sessions of price data to build a comparable profile)."
                f"</div></div>"
            )
    ed = earn_ed
    if ed:
        days_to = earn_days if earn_days is not None else (ed - ce._ny_calendar_date()).days
        if 0 <= days_to <= 21:
            st.warning(f"⚠️ **Earnings {ed:%a %b %d} ({days_to}d away)** — a "
                       "binary event INSIDE the forecast horizon. Analog "
                       "statistics do not apply through earnings gaps; "
                       "either exit before, or size for the gap.")


# Stock Lookup chart: dump daily by default; lower TFs reuse the same
# Alpaca → Yahoo chain Apex / Ignition already use. Overlays are Clean
# Setup, SMAs, and Point Of Control. Visible window is 180 bars.
# Fetch enough extra so SMA200 exists on bar 1.
_LK_CHART_BARS = 180
_LK_SMA_SLOW = 200
_LK_CHART_TF = {
    "30 Min": dict(alpaca="30Min", yf="30m", days=90, yf_period="60d"),
    "1 Hour": dict(alpaca="1Hour", yf="1h", days=400, yf_period="730d"),
    "4 Hour": dict(alpaca="4Hour", yf="1h", days=500, yf_period="730d",
                   resample="4h"),
    "1 Day":  dict(alpaca="1Day", yf="1d", days=750, yf_period="5y"),
}
_LK_CHART_OV = ["Clean Setup", "SMAs", "Point Of Control"]
_LK_OV_ALIAS = {"POC Future": "Point Of Control", "Apex Flow": "Clean Setup"}
_LK_BARS_VER = "v2-sma200"


def _lk_seg(label, options, key, default):
    if st.session_state.get(key) not in options:
        st.session_state[key] = default
    if hasattr(st, "segmented_control"):
        sel = st.segmented_control(label, options, key=key)
        return sel if sel in options else default
    return st.radio(label, options, horizontal=True, key=key)


def _lk_ohlcv_norm(df: pd.DataFrame | None) -> pd.DataFrame:
    if df is None or getattr(df, "empty", True):
        return pd.DataFrame()
    out = df.copy()
    if isinstance(out.columns, pd.MultiIndex):
        out.columns = out.columns.get_level_values(0)
    rename = {}
    for col in out.columns:
        low = str(col).strip().lower()
        if low in ("open", "o"):
            rename[col] = "Open"
        elif low in ("high", "h"):
            rename[col] = "High"
        elif low in ("low", "l"):
            rename[col] = "Low"
        elif low in ("close", "c", "adj close"):
            rename[col] = "Close"
        elif low in ("volume", "v"):
            rename[col] = "Volume"
    if rename:
        out = out.rename(columns=rename)
    keep = [c for c in ("Open", "High", "Low", "Close", "Volume") if c in out.columns]
    if "Close" not in keep:
        return pd.DataFrame()
    out = out[keep].sort_index()
    out = out[~out.index.duplicated(keep="last")]
    return out.dropna(subset=["Close"]).astype(float)


def _lk_resample_ohlcv(df: pd.DataFrame, rule: str) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame()
    x = df.copy()
    try:
        if x.index.tz is None:
            x.index = x.index.tz_localize("America/New_York", ambiguous="NaT",
                                          nonexistent="shift_forward")
        else:
            x.index = x.index.tz_convert("America/New_York")
    except Exception:
        pass
    agg = {}
    if "Open" in x.columns:
        agg["Open"] = "first"
    if "High" in x.columns:
        agg["High"] = "max"
    if "Low" in x.columns:
        agg["Low"] = "min"
    agg["Close"] = "last"
    if "Volume" in x.columns:
        agg["Volume"] = "sum"
    try:
        out = x.resample(rule, label="left", closed="left").agg(agg)
    except Exception:
        return pd.DataFrame()
    return out.dropna(subset=["Close"])


def _lk_rth(df: pd.DataFrame, tf: str) -> pd.DataFrame:
    if df is None or df.empty or tf == "1 Day":
        return df
    if tf not in ("30 Min", "1 Hour"):
        return df
    x = df
    try:
        if x.index.tz is None:
            return x
        x = x.tz_convert("America/New_York")
        return x.between_time("09:30", "16:00")
    except Exception:
        return df


def _lk_symbol_forms(ticker: str) -> list[str]:
    ig = globals().get("_ig")
    if ig is not None and hasattr(ig, "_symbol_forms"):
        try:
            return list(ig._symbol_forms(ticker))
        except Exception:
            pass
    raw = str(ticker or "").strip().upper()
    return [raw] if raw else []


def _lk_alpaca_keys():
    ig = globals().get("_ig")
    if ig is not None and hasattr(ig, "alpaca_keys"):
        try:
            pair = ig.alpaca_keys()
            if pair and pair[0] and pair[1]:
                return pair
        except Exception:
            pass
    try:
        pair = ce._alpaca_keys_simple()
        if pair and pair[0] and pair[1]:
            return pair
    except Exception:
        pass
    return None


def _lk_alpaca_bars(tk: str, alpaca_tf: str, start_iso: str) -> pd.DataFrame:
    pair = _lk_alpaca_keys()
    if not pair:
        return pd.DataFrame()
    key, secret = pair
    ig = globals().get("_ig")
    if ig is not None and hasattr(ig, "_alpaca_bars"):
        for sym in _lk_symbol_forms(tk):
            try:
                got = ig._alpaca_bars(sym, alpaca_tf, start_iso, key, secret)
                got = _lk_ohlcv_norm(got)
                if len(got) >= 20:
                    return got
            except Exception:
                continue
    import requests
    hdr = {"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret}
    for sym in _lk_symbol_forms(tk):
        try:
            params = {
                "timeframe": alpaca_tf, "start": start_iso, "limit": 10000,
                "adjustment": "split", "feed": "iex", "sort": "asc",
            }
            rows = []
            for _ in range(20):
                r = requests.get(
                    f"https://data.alpaca.markets/v2/stocks/{sym}/bars",
                    headers=hdr, params=params, timeout=20)
                if r.status_code != 200:
                    break
                j = r.json()
                rows.extend(j.get("bars") or [])
                token = j.get("next_page_token")
                if not token:
                    break
                params["page_token"] = token
            if not rows:
                continue
            raw = pd.DataFrame(rows)
            raw["t"] = pd.to_datetime(raw["t"], utc=True).dt.tz_convert(
                "America/New_York")
            raw = raw.set_index("t")
            got = _lk_ohlcv_norm(raw)
            if len(got) >= 20:
                return got
        except Exception:
            continue
    return pd.DataFrame()


def _lk_yahoo_bars(tk: str, interval: str, period: str) -> pd.DataFrame:
    try:
        from mw_yf import yf_call, cooling
        import yfinance as yf
        if cooling():
            return pd.DataFrame()
    except Exception:
        return pd.DataFrame()
    ig = globals().get("_ig")
    flatten = getattr(ig, "flatten_cols", None) if ig is not None else None
    for sym in _lk_symbol_forms(tk):
        try:
            hist = yf_call(lambda s=sym: yf.Ticker(s).history(
                period=period, interval=interval, prepost=False, auto_adjust=True))
            if flatten:
                hist = flatten(hist)
            got = _lk_ohlcv_norm(hist)
            if len(got) >= 20:
                return got
        except Exception:
            continue
    return pd.DataFrame()


@st.cache_data(ttl=1800, max_entries=12, show_spinner=False)
def _lookup_chart_bars(tk: str, tf: str, nonce: int = 0):
    """OHLCV for the Stock Lookup chart. Daily prefers the dump."""
    _ = _LK_BARS_VER
    tk = str(tk or "").strip().upper()
    meta = _LK_CHART_TF.get(tf) or _LK_CHART_TF["1 Day"]
    if tf == "1 Day":
        dump = _lk_ohlcv_norm(ce.dump_ohlcv(tk))
        if len(dump) >= 20:
            return dump, "nightly dump"
    start = (datetime.now(timezone.utc) - timedelta(days=int(meta["days"]))
             ).strftime("%Y-%m-%dT%H:%M:%SZ")
    alp = _lk_rth(_lk_alpaca_bars(tk, meta["alpaca"], start), tf)
    if len(alp) >= 20:
        return alp, f"Alpaca {meta['alpaca']}"
    yf_df = _lk_rth(_lk_yahoo_bars(tk, meta["yf"], meta["yf_period"]), tf)
    if meta.get("resample") and not yf_df.empty:
        yf_df = _lk_resample_ohlcv(yf_df, meta["resample"])
    if len(yf_df) >= 20:
        label = f"Yahoo {meta['yf']}"
        if meta.get("resample"):
            label += f"→{meta['resample']}"
        return yf_df, label
    if tf != "1 Day":
        dump = _lk_ohlcv_norm(ce.dump_ohlcv(tk))
        if len(dump) >= 20:
            return dump, "nightly dump (intraday unavailable)"
    return pd.DataFrame(), ""


def _lk_level_line(fig, xs, price, name, color, dash="solid", width=1.5, row=1):
    import plotly.graph_objects as go
    try:
        y = float(price)
    except (TypeError, ValueError):
        return
    if not np.isfinite(y):
        return
    fig.add_trace(go.Scatter(
        x=list(xs), y=[y, y], mode="lines", name=name,
        line=dict(color=color, width=width, dash=dash),
        hovertemplate=f"{name} {y:.2f}<extra></extra>"), row=row, col=1)


def _lk_band(fig, lo, hi, color, row=1):
    try:
        y0, y1 = float(lo), float(hi)
    except (TypeError, ValueError):
        return
    if not (np.isfinite(y0) and np.isfinite(y1)) or y1 <= y0:
        return
    fig.add_hrect(y0=y0, y1=y1, fillcolor=color, line_width=0,
                  layer="below", row=row, col=1)


def _lk_poc_setup(chart: pd.DataFrame):
    if pfut is None or chart is None or chart.empty:
        return None
    if not {"High", "Low", "Close", "Volume"}.issubset(chart.columns):
        return None
    try:
        return pfut.scan_symbol(
            chart["High"].to_numpy(), chart["Low"].to_numpy(),
            chart["Close"].to_numpy(), chart["Volume"].to_numpy())
    except Exception:
        return None


def _lk_poc_path(chart: pd.DataFrame) -> pd.DataFrame:
    """Stepping range + volume-profile path the AMD Pine draws on price.

    Each bar's High/Low/POC/VAH/VAL comes from the last `accum_len` bars,
    so the overlay walks with price instead of painting one static line
    across the whole window.
    """
    need = ("High", "Low", "Close", "Volume")
    if pfut is None or chart is None or chart.empty:
        return pd.DataFrame()
    if not set(need).issubset(chart.columns):
        return pd.DataFrame()
    win = int(getattr(pfut, "ACCUM_LEN", 15))
    bins = int(getattr(pfut, "VP_BINS", 24))
    va = float(getattr(pfut, "VA_PCT", 70.0))
    h = chart["High"].to_numpy(dtype=float)
    l = chart["Low"].to_numpy(dtype=float)
    c = chart["Close"].to_numpy(dtype=float)
    v = np.nan_to_num(chart["Volume"].to_numpy(dtype=float))
    T = len(chart)
    hi = np.full(T, np.nan)
    lo = np.full(T, np.nan)
    poc = np.full(T, np.nan)
    vah = np.full(T, np.nan)
    val = np.full(T, np.nan)
    for i in range(win - 1, T):
        sl = slice(i - win + 1, i + 1)
        hh, ll = float(np.nanmax(h[sl])), float(np.nanmin(l[sl]))
        if not (np.isfinite(hh) and np.isfinite(ll)) or hh <= ll:
            if i > 0:
                hi[i] = hi[i - 1]
                lo[i] = lo[i - 1]
                poc[i] = poc[i - 1]
                vah[i] = vah[i - 1]
                val[i] = val[i - 1]
            continue
        hi[i], lo[i] = hh, ll
        p = va_h = va_l = np.nan
        try:
            p, va_h, va_l = pfut._profile(
                h[sl], l[sl], c[sl], v[sl], ll, hh, bins=bins, va_pct=va)
        except Exception:
            pass
        if not np.isfinite(p):
            p, va_h, va_l = poc[i - 1], vah[i - 1], val[i - 1]
        poc[i], vah[i], val[i] = p, va_h, va_l
    path = pd.DataFrame(
        {"hi": hi, "lo": lo, "poc": poc, "vah": vah, "val": val},
        index=chart.index)
    return path.ffill()


def _lk_vis_y(s, idx) -> pd.Series:
    """Clip a full-history overlay to the visible bars and close leftover holes."""
    if s is None:
        return pd.Series(np.nan, index=idx)
    y = s.reindex(idx) if hasattr(s, "reindex") else pd.Series(s, index=idx)
    if y.notna().any():
        y = y.ffill().bfill()
    return y


def _lk_vis_path(path: pd.DataFrame, idx) -> pd.DataFrame:
    if path is None or path.empty:
        return pd.DataFrame(index=idx)
    vis = path.reindex(idx)
    if vis.notna().to_numpy().any():
        vis = vis.ffill().bfill()
    return vis


def _lk_sma(close: pd.Series, n: int, idx) -> pd.Series:
    n = int(n)
    return _lk_vis_y(close.rolling(n, min_periods=n).mean(), idx)


def _lk_axis_x(d: pd.DataFrame, tf: str):
    """Integer bar index on intraday so nights/weekends are not empty holes."""
    pack = tf != "1 Day"
    xx = np.arange(len(d), dtype=float) if pack else d.index
    return xx, pack


def _lk_tick_text(ts, tf: str) -> str:
    t = pd.Timestamp(ts)
    try:
        if getattr(t, "tzinfo", None) is not None:
            t = t.tz_convert("America/New_York")
    except Exception:
        pass
    if tf in ("30 Min", "1 Hour"):
        return t.strftime("%m/%d %H:%M")
    return t.strftime("%b %d")


# Apex Flow "Volume Magic" barcolor — same three states as the Pine.
_VM_BULL = "#FFD600"   # conviction up: trend + up bar + above VWAP + high vol
_VM_PULL = "#42A5F5"   # pullback: down bar inside an uptrend, still above VWAP
_VM_BEAR = "#EF5350"   # bear: down bar in a downtrend


def _vm_bar_meaning(color) -> str:
    if color == _VM_BULL:
        return ("Conviction — up bar, price above VWAP, volume above its "
                "20-bar average")
    if color == _VM_PULL:
        return "Pullback — down bar in an uptrend, still above VWAP"
    if color == _VM_BEAR:
        return "Bear — down bar in a downtrend"
    if color == GREEN:
        return "Up bar — close at or above open"
    if color == RED:
        return "Down bar — close below open"
    return "Price bar"


def _lk_bar_legend() -> None:
    """Tiny color key for the Volume Magic candles, shown on every overlay."""
    chips = (
        (_VM_BULL, "Conviction", _vm_bar_meaning(_VM_BULL)),
        (_VM_PULL, "Pullback", _vm_bar_meaning(_VM_PULL)),
        (_VM_BEAR, "Bear", _vm_bar_meaning(_VM_BEAR)),
        (GREEN, "Up", _vm_bar_meaning(GREEN)),
    )
    bits = []
    for col, name, tip in chips:
        bits.append(
            f"<span title='{_esc(tip)}' style='display:inline-flex;"
            f"align-items:center;gap:6px;cursor:help'>"
            f"<span style='width:8px;height:16px;border-radius:2px;"
            f"background:{col};display:inline-block'></span>"
            f"<span style='font-size:12px;color:{_fq_muted()};"
            f"border-bottom:1px dotted {DIM}'>{_esc(name)}</span>"
            f"</span>")
    st.markdown(
        "<div style='display:flex;flex-wrap:wrap;gap:12px 16px;"
        "align-items:center;margin:2px 0 8px'>"
        + "".join(bits) + "</div>",
        unsafe_allow_html=True)


def _lk_vwap_period_keys(idx, tf: str) -> np.ndarray:
    """Auto VWAP anchor from the Pine: session on intraday, week on daily."""
    t = pd.DatetimeIndex(pd.to_datetime(idx))
    try:
        if getattr(t, "tz", None) is not None:
            t = t.tz_convert("America/New_York").tz_localize(None)
    except Exception:
        try:
            t = t.tz_localize(None)
        except Exception:
            pass
    if tf == "1 Day":
        return t.to_period("W-SUN").astype(str).to_numpy()
    return np.asarray(t.strftime("%Y-%m-%d"))


def _lk_volume_magic_colors(chart: pd.DataFrame, tf: str) -> pd.Series:
    """Per-bar colors from Apex Volume Magic. Unmatched bars stay green/red."""
    n = len(chart)
    if n == 0 or not {"Open", "Close"}.issubset(chart.columns):
        return pd.Series(dtype=object)
    o = chart["Open"].to_numpy(dtype=float)
    c = chart["Close"].to_numpy(dtype=float)
    default = np.where(c >= o, GREEN, RED).astype(object)
    if "Volume" not in chart.columns or not {"High", "Low"}.issubset(chart.columns):
        return pd.Series(default, index=chart.index)
    h = chart["High"].to_numpy(dtype=float)
    l = chart["Low"].to_numpy(dtype=float)
    v = np.nan_to_num(chart["Volume"].to_numpy(dtype=float), nan=0.0)
    tp = (h + l + c) / 3.0
    keys = _lk_vwap_period_keys(chart.index, tf)
    vwap = np.full(n, np.nan)
    cum_tpv = 0.0
    cum_vol = 0.0
    prev = object()
    for i in range(n):
        k = keys[i]
        if k != prev:
            cum_tpv = float(tp[i]) * float(v[i]) if np.isfinite(tp[i]) else 0.0
            cum_vol = float(v[i])
            prev = k
        else:
            if np.isfinite(tp[i]):
                cum_tpv += float(tp[i]) * float(v[i])
            cum_vol += float(v[i])
        if cum_vol > 0:
            vwap[i] = cum_tpv / cum_vol
    vol_ema = pd.Series(v).ewm(span=20, adjust=False).mean().to_numpy()
    trend = pd.Series(c).ewm(span=50, adjust=False).mean().to_numpy()
    is_bull = c > trend
    above = np.isfinite(vwap) & (c > vwap)
    conv = is_bull & (c > o) & above & (v > vol_ema)
    pull = is_bull & (c < o) & above
    bear = (~is_bull) & (c < o)
    col = default.copy()
    col[bear] = _VM_BEAR
    col[pull] = _VM_PULL
    col[conv] = _VM_BULL
    return pd.Series(col, index=chart.index)


def _lk_add_candles(fig, xx, d: pd.DataFrame, colors, name: str, pack: bool):
    """Per-bar bodies + wicks. Candlestick traces connect same-color bars."""
    import plotly.graph_objects as go
    o = d["Open"].to_numpy(dtype=float)
    h = d["High"].to_numpy(dtype=float)
    l = d["Low"].to_numpy(dtype=float)
    c = d["Close"].to_numpy(dtype=float)
    xx = np.asarray(xx)
    colors = np.asarray(colors)
    width = 0.62 if pack else 24 * 60 * 60 * 1000 * 0.62
    seen = []
    for col in colors:
        if col not in seen:
            seen.append(col)
    for col in seen:
        m = colors == col
        if not np.any(m):
            continue
        wx, wy = [], []
        for x, lo, hi in zip(xx[m], l[m], h[m]):
            wx.extend([x, x, None])
            wy.extend([lo, hi, None])
        fig.add_trace(go.Scatter(
            x=wx, y=wy, mode="lines",
            line=dict(color=col, width=1.15),
            showlegend=False, hoverinfo="skip"), row=1, col=1)
    body_lo = np.minimum(o, c)
    body_h = np.abs(c - o)
    rng = np.maximum(h - l, 1e-9)
    body_h = np.where(body_h < rng * 0.015, rng * 0.015, body_h)
    meaning = [_vm_bar_meaning(col) for col in colors]
    fig.add_trace(go.Bar(
        x=xx, y=body_h, base=body_lo, width=width, name=name,
        marker=dict(color=list(colors), line=dict(color=list(colors), width=1)),
        customdata=list(zip(o, h, l, c, meaning)),
        hovertemplate=("O %{customdata[0]:.2f}<br>H %{customdata[1]:.2f}"
                       "<br>L %{customdata[2]:.2f}<br>C %{customdata[3]:.2f}"
                       "<br>%{customdata[4]}"
                       "<extra></extra>")), row=1, col=1)


def _lk_place_tags(fig, x, tags, y_lo, y_hi, row=1):
    """Fan overlapping price tags so each label stays readable."""
    items = []
    for y, text, color in tags:
        try:
            yy = float(y)
        except (TypeError, ValueError):
            continue
        if np.isfinite(yy) and text:
            items.append((yy, str(text), color))
    if not items:
        return
    items.sort(key=lambda t: t[0])
    try:
        y_lo, y_hi = float(y_lo), float(y_hi)
    except (TypeError, ValueError):
        y_lo, y_hi = items[0][0], items[-1][0]
    span = max(y_hi - y_lo, items[-1][0] - items[0][0], 1e-9)
    cluster_w = span * 0.08
    # Split into close-price groups, then fan each group in pixels.
    groups, cur = [], [items[0]]
    for it in items[1:]:
        if it[0] - cur[-1][0] <= cluster_w:
            cur.append(it)
        else:
            groups.append(cur)
            cur = [it]
    groups.append(cur)
    step_px = 26
    for group in groups:
        k = len(group)
        for i, (true_y, text, color) in enumerate(group):
            yshift = int(round((i - (k - 1) / 2.0) * step_px))
            fig.add_annotation(
                x=x, y=true_y, text=text, showarrow=False,
                xanchor="left", xshift=10, yshift=yshift,
                font=dict(size=11, color="#081325",
                          family="JetBrains Mono, monospace"),
                bgcolor=color, bordercolor=color, borderpad=3,
                row=row, col=1)


# Clean Setup overlay — port of CleanSetup.pine (Brad @ AI Upscale LLC).
# Pivot patterns keep the Pine gates; trend label is the multi-factor vote.
_CS_PIV = 12
_CS_MAX_AGE = 150
_CS_MAX_PV = 8
_CS_MIN_PX = 5.0
_CS_MIN_VOL = 250_000
_CS_TGT_EXT = 40
_CS_BULL = "#3fbf7f"
_CS_BEAR = "#9E1B2F"
_CS_CH = "#787b86"


def _lk_hex_rgba(color: str, alpha: float) -> str:
    h = str(color).lstrip("#")
    if len(h) != 6:
        return str(color)
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return f"rgba({r},{g},{b},{float(alpha)})"


def _lk_wilder_rsi(close, n: int = 14) -> np.ndarray:
    c = np.asarray(close, dtype=float)
    n = int(n)
    out = np.full(len(c), np.nan)
    if len(c) <= n:
        return out
    dlt = np.diff(c)
    gain = np.maximum(dlt, 0.0)
    loss = np.maximum(-dlt, 0.0)
    ag = float(np.mean(gain[:n]))
    al = float(np.mean(loss[:n]))
    out[n] = 100.0 if al == 0 else 100.0 - 100.0 / (1.0 + ag / al)
    for j in range(n, len(dlt)):
        ag = (ag * (n - 1) + float(gain[j])) / n
        al = (al * (n - 1) + float(loss[j])) / n
        out[j + 1] = 100.0 if al == 0 else 100.0 - 100.0 / (1.0 + ag / al)
    return out


def _lk_cs_pivots(arr, left: int, right: int, want_high: bool):
    """Pine ta.pivothigh / pivotlow. Yields (confirm_i, pivot_i, price)."""
    a = np.asarray(arr, dtype=float)
    n = len(a)
    left, right = int(left), int(right)
    out = []
    if n < left + right + 1:
        return out
    for i in range(left + right, n):
        pb = i - right
        w = a[pb - left: i + 1]
        centre = a[pb]
        if not np.isfinite(centre):
            continue
        finite = np.isfinite(w)
        if not finite.any():
            continue
        if want_high:
            if centre < np.nanmax(w):
                continue
        elif centre > np.nanmin(w):
            continue
        if int(np.sum(finite & (w == centre))) != 1:
            continue
        out.append((i, pb, float(centre)))
    return out


def _lk_cs_trend_of(close, high=None, low=None, volume=None) -> str:
    """Last-bar Clean Setup trend: bull, bear, mixed, or '' if not enough tape."""
    fn = getattr(ce, "clean_setup_trend_of", None)
    if callable(fn):
        try:
            return fn(close, high=high, low=low, volume=volume)
        except TypeError:
            return fn(close)
    pack_fn = getattr(ce, "clean_setup_trend_pack", None)
    if callable(pack_fn):
        return str((pack_fn(close, high=high, low=low, volume=volume) or {}).get("trend") or "")
    try:
        c = np.asarray(close, dtype=float)
    except Exception:
        return ""
    finite = np.isfinite(c)
    if int(finite.sum()) < 50:
        return ""
    s = pd.Series(c[finite])
    e50 = float(s.ewm(span=50, adjust=False).mean().iloc[-1])
    e200 = float(s.ewm(span=200, adjust=False).mean().iloc[-1])
    last = float(s.iloc[-1])
    if not (np.isfinite(e50) and np.isfinite(e200) and np.isfinite(last)):
        return ""
    if e50 > e200 and last > e50:
        return "bull"
    if e50 < e200 and last < e50:
        return "bear"
    return "mixed"


def _lk_clean_setup(chart: pd.DataFrame) -> dict:
    """Walk the tape the way the Pine does and return EMAs, channel, marks."""
    blank = dict(ema50=None, ema200=None, signals=[], targets=[],
                 ch_hi=None, ch_lo=None, rsi=np.nan, trend="mixed", n_tgt=0,
                 score=0, bull=0, bear=0, adx=np.nan)
    need = ("Open", "High", "Low", "Close")
    if chart is None or chart.empty or not set(need).issubset(chart.columns):
        return blank
    o = chart["Open"].to_numpy(dtype=float)
    h = chart["High"].to_numpy(dtype=float)
    l = chart["Low"].to_numpy(dtype=float)
    c = chart["Close"].to_numpy(dtype=float)
    if "Volume" in chart.columns:
        v = np.nan_to_num(chart["Volume"].to_numpy(dtype=float), nan=0.0)
    else:
        v = np.zeros(len(c), dtype=float)
    n = len(c)
    ema20 = pd.Series(c, index=chart.index).ewm(span=20, adjust=False).mean()
    ema50 = pd.Series(c, index=chart.index).ewm(span=50, adjust=False).mean()
    ema200 = pd.Series(c, index=chart.index).ewm(span=200, adjust=False).mean()
    e20 = ema20.to_numpy(dtype=float)
    e50 = ema50.to_numpy(dtype=float)
    e200 = ema200.to_numpy(dtype=float)
    rsi = _lk_wilder_rsi(c, 14)
    vol20 = pd.Series(v).rolling(20, min_periods=20).mean().to_numpy(dtype=float)
    # Early stack (20/50) counts as a trend so flags fire before the 200-EMA lags in.
    bull_tr = ((e50 > e200) | (e20 > e50)) & (c > e50)
    bear_tr = ((e50 < e200) | (e20 < e50)) & (c < e50)
    liquid = (c >= _CS_MIN_PX) & (vol20 >= _CS_MIN_VOL)
    vol_ok = v > vol20
    rsi_ok = (rsi > 40.0) & (rsi < 60.0)

    def _gate(i, is_bull):
        if not (0 <= i < n) or not liquid[i] or not rsi_ok[i] or not vol_ok[i]:
            return False
        return bool(bull_tr[i] if is_bull else bear_tr[i])

    def _rev_gate(i, is_bull):
        if not (0 <= i < n) or not liquid[i] or not np.isfinite(rsi[i]):
            return False
        return bool(rsi[i] < 35.0) if is_bull else bool(rsi[i] > 65.0)

    def _push(ps, bs, price, bar):
        ps.append(price)
        bs.append(bar)
        if len(ps) > _CS_MAX_PV:
            ps.pop(0)
            bs.pop(0)

    ph_at = {i: (pb, p) for i, pb, p in _lk_cs_pivots(h, _CS_PIV, _CS_PIV, True)}
    pl_at = {i: (pb, p) for i, pb, p in _lk_cs_pivots(l, _CS_PIV, _CS_PIV, False)}
    phP, phB, plP, plB = [], [], [], []
    signals, targets = [], []
    ch_hi = ch_lo = None

    def _add_tgt(from_b, from_p, tgt, is_up, born):
        targets.append(dict(
            from_b=int(from_b), from_p=float(from_p), tgt=float(tgt),
            is_up=bool(is_up), born=int(born), end_b=int(born) + _CS_TGT_EXT))

    def _mark(bar, price, txt, is_up):
        signals.append((int(bar), float(price), str(txt), bool(is_up)))

    for i in range(n):
        new_ph = i in ph_at
        new_pl = i in pl_at
        if new_ph:
            pb, p = ph_at[i]
            _push(phP, phB, p, pb)
        if new_pl:
            pb, p = pl_at[i]
            _push(plP, plB, p, pb)
        new_pv = new_ph or new_pl
        if targets:
            stay = []
            hi_i, lo_i = h[i], l[i]
            for t in targets:
                hit = ((np.isfinite(hi_i) and hi_i >= t["tgt"]) if t["is_up"]
                       else (np.isfinite(lo_i) and lo_i <= t["tgt"]))
                old = (i - t["born"]) > _CS_MAX_AGE
                if not hit and not old:
                    stay.append(t)
            targets = stay
        if new_pv and len(phP) >= 2 and len(plP) >= 2:
            ch_hi = (phB[-2], phP[-2], phB[-1], phP[-1])
            ch_lo = (plB[-2], plP[-2], plB[-1], plP[-1])
        if i >= n - 90:
            body = abs(c[i] - o[i])
            rng = h[i] - l[i] if np.isfinite(h[i]) and np.isfinite(l[i]) else 0.0
            up_bar = np.isfinite(c[i]) and np.isfinite(o[i]) and c[i] > o[i]
            dn_bar = np.isfinite(c[i]) and np.isfinite(o[i]) and c[i] < o[i]
            if rng > 0 and body > 0:
                lo_wick = min(o[i], c[i]) - l[i]
                hi_wick = h[i] - max(o[i], c[i])
                if (_rev_gate(i, True) and lo_wick >= 2.0 * body and hi_wick <= 0.4 * body
                        and up_bar):
                    _mark(i, l[i], "Hammer", True)
                    _add_tgt(i, c[i], c[i] + rng * 1.5, True, i)
                if (_rev_gate(i, False) and hi_wick >= 2.0 * body and lo_wick <= 0.4 * body
                        and dn_bar):
                    _mark(i, h[i], "Shooting Star", False)
                    _add_tgt(i, c[i], c[i] - rng * 1.5, False, i)
            if i >= 1:
                prev_body = abs(c[i - 1] - o[i - 1])
                if (up_bar and c[i - 1] < o[i - 1] and c[i] >= o[i - 1] and o[i] <= c[i - 1]
                        and body > prev_body * 1.05 and (_gate(i, True) or _rev_gate(i, True))):
                    _mark(i, l[i], "Bull Engulf", True)
                    _add_tgt(i, c[i], c[i] + body * 2.0, True, i)
                if (dn_bar and c[i - 1] > o[i - 1] and c[i] <= o[i - 1] and o[i] >= c[i - 1]
                        and body > prev_body * 1.05 and (_gate(i, False) or _rev_gate(i, False))):
                    _mark(i, h[i], "Bear Engulf", False)
                    _add_tgt(i, c[i], c[i] - body * 2.0, False, i)
            if i >= 2:
                if (all(c[j] > o[j] for j in (i - 2, i - 1, i))
                        and c[i] > c[i - 1] > c[i - 2] and _gate(i, True)):
                    _mark(i, l[i], "3 Soldiers", True)
                    _add_tgt(i, c[i], c[i] + (c[i] - c[i - 2]), True, i)
                if (all(c[j] < o[j] for j in (i - 2, i - 1, i))
                        and c[i] < c[i - 1] < c[i - 2] and _gate(i, False)):
                    _mark(i, h[i], "3 Crows", False)
                    _add_tgt(i, c[i], c[i] - (c[i - 2] - c[i]), False, i)
                mid_small = abs(c[i - 1] - o[i - 1]) <= 0.4 * abs(c[i - 2] - o[i - 2]) if np.isfinite(o[i - 2]) else False
                if (c[i - 2] < o[i - 2] and mid_small and c[i] > o[i]
                        and c[i] > ((o[i - 2] + c[i - 2]) / 2.0) and _rev_gate(i, True)):
                    _mark(i, l[i], "Morning Star", True)
                    _add_tgt(i, c[i], c[i] + abs(c[i - 2] - o[i - 2]), True, i)
                if (c[i - 2] > o[i - 2] and mid_small and c[i] < o[i]
                        and c[i] < ((o[i - 2] + c[i - 2]) / 2.0) and _rev_gate(i, False)):
                    _mark(i, h[i], "Evening Star", False)
                    _add_tgt(i, c[i], c[i] - abs(c[i - 2] - o[i - 2]), False, i)
            if i >= 20 and np.isfinite(c[i]):
                hi20 = float(np.nanmax(h[i - 20:i]))
                lo20 = float(np.nanmin(l[i - 20:i]))
                if np.isfinite(hi20) and c[i] > hi20 and _gate(i, True):
                    _mark(i, c[i], "20d Breakout", True)
                    _add_tgt(i, c[i], c[i] + (hi20 - lo20), True, i)
                if np.isfinite(lo20) and c[i] < lo20 and _gate(i, False):
                    _mark(i, c[i], "20d Breakdown", False)
                    _add_tgt(i, c[i], c[i] - (hi20 - lo20), False, i)
            if i >= 1 and np.isfinite(e50[i]) and np.isfinite(e200[i]) and np.isfinite(e50[i - 1]) and np.isfinite(e200[i - 1]):
                if e50[i] > e200[i] and e50[i - 1] <= e200[i - 1] and liquid[i]:
                    _mark(i, e50[i], "Golden Cross", True)
                if e50[i] < e200[i] and e50[i - 1] >= e200[i - 1] and liquid[i]:
                    _mark(i, e50[i], "Death Cross", False)
            if i >= 2 and len(plP) >= 1:
                prior = plP[-1]
                if (l[i] < prior and c[i] > prior and _rev_gate(i, True)):
                    _mark(i, l[i], "Spring", True)
                    _add_tgt(i, c[i], c[i] + (c[i] - l[i]) * 2.0, True, i)
            if i >= 2 and len(phP) >= 1:
                prior = phP[-1]
                if (h[i] > prior and c[i] < prior and _rev_gate(i, False)):
                    _mark(i, h[i], "Upthrust", False)
                    _add_tgt(i, c[i], c[i] - (h[i] - c[i]) * 2.0, False, i)
        if not new_pv:
            continue

        # 1 bull flag
        if len(plP) >= 2 and len(phP) >= 1:
            r_hi, r_hi_b = phP[-1], phB[-1]
            p_lo = plP[-2]
            r_lo, r_lo_b = plP[-1], plB[-1]
            if p_lo > 0 and r_hi > 0:
                pole = (r_hi - p_lo) / p_lo * 100.0
                pull = (r_hi - r_lo) / r_hi * 100.0
                if (6.0 < pole < 20.0 and pull < 5.0 and r_lo_b > r_hi_b
                        and _gate(i, True)):
                    _mark(r_lo_b, r_lo, "Bull Flag", True)
                    _add_tgt(r_hi_b, r_hi, r_hi + (r_hi - p_lo) * 0.9, True, i)

        # 2 bear flag
        if len(phP) >= 2 and len(plP) >= 1:
            r_lo, r_lo_b = plP[-1], plB[-1]
            p_hi = phP[-2]
            r_hi, r_hi_b = phP[-1], phB[-1]
            if p_hi > 0 and r_lo > 0:
                pole = (p_hi - r_lo) / p_hi * 100.0
                rally = (r_hi - r_lo) / r_lo * 100.0
                if (6.0 < pole < 20.0 and rally < 5.0 and r_hi_b > r_lo_b
                        and _gate(i, False)):
                    _mark(r_hi_b, r_hi, "Bear Flag", False)
                    _add_tgt(r_lo_b, r_lo, r_lo - (p_hi - r_lo) * 0.9, False, i)

        # 3 cup & handle
        if len(phP) >= 3 and len(plP) >= 2:
            l_rim, r_rim, r_rim_b = phP[-3], phP[-1], phB[-1]
            cup, hdl, hdl_b = plP[-2], plP[-1], plB[-1]
            if l_rim > 0 and r_rim > 0:
                rim = abs(l_rim - r_rim) / l_rim * 100.0
                dep = (r_rim - cup) / r_rim * 100.0
                hp = (r_rim - hdl) / r_rim * 100.0
                if (rim < 2.0 and 12.0 < dep < 33.0 and hdl > cup and hp < 8.0
                        and _gate(i, True)):
                    _mark(hdl_b, hdl, "Cup & Handle", True)
                    _add_tgt(r_rim_b, r_rim, r_rim + (r_rim - cup), True, i)

        # 4 ascending triangle / 5 descending triangle
        if len(phP) >= 3 and len(plP) >= 3:
            hh1, hh2, hh3 = phP[-1], phP[-2], phP[-3]
            ll1, ll2, ll3 = plP[-1], plP[-2], plP[-3]
            if hh2 > 0 and hh3 > 0 and ll2 > 0 and ll3 > 0:
                flat_hi = (abs(hh1 - hh3) / hh3 < 0.01
                           and abs(hh1 - hh2) / hh2 < 0.01)
                flat_lo = (abs(ll1 - ll3) / ll3 < 0.01
                           and abs(ll1 - ll2) / ll2 < 0.01)
                if flat_hi and ll1 > ll2 > ll3 and _gate(i, True):
                    _mark(phB[-1], hh1, "Asc Triangle", True)
                    _add_tgt(phB[-1], hh1, hh1 + (hh1 - ll3), True, i)
                if flat_lo and hh1 < hh2 < hh3 and _gate(i, False):
                    _mark(plB[-1], ll1, "Desc Triangle", False)
                    _add_tgt(plB[-1], ll1, ll1 - (hh3 - ll1), False, i)

        # 6 inverse H&S
        if len(plP) >= 3 and len(phP) >= 2:
            ls, hd, rs, rs_b = plP[-3], plP[-2], plP[-1], plB[-1]
            nk = phP[-1]
            if ls > 0 and hd < ls * 0.98 and hd < rs * 0.98:
                if abs(ls - rs) / ls * 100.0 < 3.0 and _gate(i, True):
                    _mark(rs_b, rs, "Inv H&S", True)
                    _add_tgt(rs_b, nk, nk + (nk - hd), True, i)

        # 7 H&S top
        if len(phP) >= 3 and len(plP) >= 2:
            ls, hd, rs, rs_b = phP[-3], phP[-2], phP[-1], phB[-1]
            nk = plP[-1]
            if ls > 0 and hd > ls * 1.02 and hd > rs * 1.02:
                if abs(ls - rs) / ls * 100.0 < 3.0 and _gate(i, False):
                    _mark(rs_b, rs, "H&S Top", False)
                    _add_tgt(rs_b, nk, nk - (hd - nk), False, i)

        # 8 falling wedge / 9 rising wedge
        if len(phP) >= 3 and len(plP) >= 3:
            hh1, hh2 = phP[-1], phP[-2]
            ll1, ll2 = plP[-1], plP[-2]
            h_drop, l_drop = hh2 - hh1, ll2 - ll1
            h_rise, l_rise = hh1 - hh2, ll1 - ll2
            if h_drop > 0 and l_drop > h_drop and _gate(i, True):
                _mark(plB[-1], ll1, "Falling Wedge", True)
                _add_tgt(plB[-1], ll1, hh1 + (hh2 - ll2), True, i)
            if l_rise > 0 and h_rise < l_rise and _gate(i, False):
                _mark(phB[-1], hh1, "Rising Wedge", False)
                _add_tgt(phB[-1], hh1, ll1 - (hh1 - ll2), False, i)

        # 10 symmetrical triangle (bear only, as in the Pine)
        if len(phP) >= 2 and len(plP) >= 2:
            hh1, hh0 = phP[-1], phP[-2]
            ll1, ll0 = plP[-1], plP[-2]
            if hh1 < hh0 and ll1 > ll0 and _gate(i, False):
                h1b, l1b = phB[-1], plB[-1]
                sig_b = h1b if h1b > l1b else l1b
                sig_p = hh1 if h1b > l1b else ll1
                _mark(sig_b, sig_p, "Sym Triangle", False)
                _add_tgt(l1b, ll1, ll1 - (hh0 - ll0), False, i)

        # 11 rounding bottom
        if len(plP) >= 3 and len(phP) >= 1:
            la, lb, lc, lc_b = plP[-3], plP[-2], plP[-1], plB[-1]
            nk = phP[-1]
            if (la > 0 and lb < la * 0.96 and lb < lc * 0.96
                    and lc >= la * 0.97 and _gate(i, True)):
                _mark(lc_b, lc, "Rounding Bottom", True)
                _add_tgt(lc_b, nk, nk + (nk - lb), True, i)

        # 12 higher-low sequence
        if len(plP) >= 3 and len(phP) >= 1:
            a, b, c_lo, cb = plP[-3], plP[-2], plP[-1], plB[-1]
            nk = phP[-1]
            if a > 0 and b > a * 1.02 and c_lo > b * 1.02 and _gate(i, True):
                _mark(cb, c_lo, "Higher Lows", True)
                _add_tgt(cb, nk, nk + (c_lo - a), True, i)

        # 13 lower-high sequence (bear structure)
        if len(phP) >= 3 and len(plP) >= 1:
            a, b, c_hi, cb = phP[-3], phP[-2], phP[-1], phB[-1]
            nk = plP[-1]
            if a > 0 and b < a * 0.98 and c_hi < b * 0.98 and _gate(i, False):
                _mark(cb, c_hi, "Lower Highs", False)
                _add_tgt(cb, nk, nk - (a - c_hi), False, i)

        # 14 double bottom / 15 double top
        if len(plP) >= 2 and len(phP) >= 1:
            a, b, bb = plP[-2], plP[-1], plB[-1]
            nk = phP[-1]
            if a > 0 and abs(b - a) / a <= 0.015 and b >= a * 0.99 and _gate(i, True):
                _mark(bb, b, "Double Bottom", True)
                _add_tgt(bb, nk, nk + (nk - min(a, b)), True, i)
        if len(phP) >= 2 and len(plP) >= 1:
            a, b, bb = phP[-2], phP[-1], phB[-1]
            nk = plP[-1]
            if a > 0 and abs(b - a) / a <= 0.015 and b <= a * 1.01 and _gate(i, False):
                _mark(bb, b, "Double Top", False)
                _add_tgt(bb, nk, nk - (max(a, b) - nk), False, i)

        # 16 rounding top
        if len(phP) >= 3 and len(plP) >= 1:
            la, lb, lc, lc_b = phP[-3], phP[-2], phP[-1], phB[-1]
            nk = plP[-1]
            if (la > 0 and lb > la * 1.04 and lb > lc * 1.04
                    and lc <= la * 1.03 and _gate(i, False)):
                _mark(lc_b, lc, "Rounding Top", False)
                _add_tgt(lc_b, nk, nk - (lb - nk), False, i)

        # 17 pennant (pole + both sides compressing)
        if len(phP) >= 3 and len(plP) >= 3:
            hh1, hh0, hh00 = phP[-1], phP[-2], phP[-3]
            ll1, ll0 = plP[-1], plP[-2]
            pole = (hh00 - ll0) / ll0 * 100.0 if ll0 > 0 else 0.0
            if (hh1 < hh0 and ll1 > ll0 and 6.0 < pole < 25.0 and _gate(i, True)):
                _mark(plB[-1], ll1, "Pennant", True)
                _add_tgt(phB[-1], hh1, hh1 + (hh00 - ll0) * 0.7, True, i)

        # 18 / 19 channels
        if len(phP) >= 3 and len(plP) >= 3:
            if (phP[-1] > phP[-2] > phP[-3] and plP[-1] > plP[-2] > plP[-3]
                    and _gate(i, True)):
                _mark(plB[-1], plP[-1], "Asc Channel", True)
                _add_tgt(phB[-1], phP[-1], phP[-1] + (phP[-1] - plP[-1]), True, i)
            if (phP[-1] < phP[-2] < phP[-3] and plP[-1] < plP[-2] < plP[-3]
                    and _gate(i, False)):
                _mark(phB[-1], phP[-1], "Desc Channel", False)
                _add_tgt(plB[-1], plP[-1], plP[-1] - (phP[-1] - plP[-1]), False, i)

        # 20 rectangle / range
        if len(phP) >= 3 and len(plP) >= 3:
            hs, ls_ = phP[-3:], plP[-3:]
            if (max(hs) > 0 and (max(hs) - min(hs)) / max(hs) < 0.012
                    and max(ls_) > 0 and (max(ls_) - min(ls_)) / max(ls_) < 0.012
                    and (min(hs) - max(ls_)) / min(hs) > 0.03):
                if _gate(i, True):
                    _mark(phB[-1], phP[-1], "Rectangle", True)
                    _add_tgt(phB[-1], min(hs), min(hs) + (min(hs) - max(ls_)), True, i)
                elif _gate(i, False):
                    _mark(plB[-1], plP[-1], "Rectangle", False)
                    _add_tgt(plB[-1], max(ls_), max(ls_) - (min(hs) - max(ls_)), False, i)

    last = n - 1
    pack = {}
    pfn = getattr(ce, "clean_setup_trend_pack", None)
    if callable(pfn):
        try:
            pack = pfn(c, high=h, low=l, volume=v) or {}
        except Exception:
            pack = {}
    trend = str(pack.get("trend") or "") or _lk_cs_trend_of(c, h, l, v) or "mixed"
    return dict(ema50=ema50, ema200=ema200, signals=signals, targets=targets,
                ch_hi=ch_hi, ch_lo=ch_lo,
                rsi=float(rsi[last]) if last >= 0 and np.isfinite(rsi[last]) else np.nan,
                trend=trend, n_tgt=len(targets),
                score=int(pack.get("score") or 0),
                bull=int(pack.get("bull") or 0),
                bear=int(pack.get("bear") or 0),
                adx=pack.get("adx", np.nan),
                votes=dict(pack.get("votes") or {}))


def _lk_clip_seg(i0, y0, i1, y1, vis0, vis1):
    """Clip a line in full-bar index space to the visible window."""
    try:
        i0, y0, i1, y1 = float(i0), float(y0), float(i1), float(y1)
        vis0, vis1 = float(vis0), float(vis1)
    except (TypeError, ValueError):
        return None
    if not all(np.isfinite(v) for v in (i0, y0, i1, y1, vis0, vis1)):
        return None
    if i1 < i0:
        i0, y0, i1, y1 = i1, y1, i0, y0
    if i1 < vis0 or i0 > vis1:
        return None
    span = i1 - i0
    if span == 0:
        return (i0, y0, i1, y1) if vis0 <= i0 <= vis1 else None
    if i0 < vis0:
        t = (vis0 - i0) / span
        y0 = y0 + t * (y1 - y0)
        i0 = vis0
        span = i1 - i0
        if span == 0:
            return i0, y0, i1, y1
    if i1 > vis1:
        t = (vis1 - i0) / span
        y1 = y0 + t * (y1 - y0)
        i1 = vis1
    return i0, y0, i1, y1


def _lk_bar_x(i, vis0, xx, pack, d):
    k = float(i) - float(vis0)
    if pack:
        return k
    n = len(d)
    if n <= 0:
        return None
    if 0 <= k < n:
        return d.index[int(round(k))]
    try:
        step = (d.index[-1] - d.index[0]) / max(n - 1, 1)
        return d.index[0] + step * k
    except Exception:
        return None


def _lk_add_seg(fig, i0, y0, i1, y1, vis0, vis1, xx, pack, d,
                color, width=1, dash="solid", name="", legend=False):
    import plotly.graph_objects as go
    clipped = _lk_clip_seg(i0, y0, i1, y1, vis0, vis1)
    if clipped is None:
        return
    a, ya, b, yb = clipped
    xa, xb = _lk_bar_x(a, vis0, xx, pack, d), _lk_bar_x(b, vis0, xx, pack, d)
    if xa is None or xb is None:
        return
    tip = {
        "Channel": "Clean Setup pivot channel — structure from swing highs/lows",
        "Target": "Pattern target projected from the named setup",
    }.get(name or "", name or "Level")
    fig.add_trace(go.Scatter(
        x=[xa, xb], y=[ya, yb], mode="lines", name=name or None,
        line=dict(color=color, width=width, dash=dash),
        hovertemplate=f"{tip}<br>%{{y:.2f}}<extra></extra>",
        showlegend=bool(legend)), row=1, col=1)


def _lk_bicolor_line(fig, xx, y, use_a, col_a, col_b, name, width, dash=None):
    import plotly.graph_objects as go
    y = np.asarray(y, dtype=float)
    use_a = np.asarray(use_a, dtype=bool) & np.isfinite(y)
    use_b = (~np.asarray(use_a, dtype=bool)) & np.isfinite(y)
    y_a = np.where(use_a, y, np.nan)
    y_b = np.where(use_b, y, np.nan)
    if len(y) > 1:
        y_a[:-1] = np.where(use_a[1:] & use_b[:-1], y[:-1], y_a[:-1])
        y_b[:-1] = np.where(use_b[1:] & use_a[:-1], y[:-1], y_b[:-1])
    la = dict(color=col_a, width=width)
    lb = dict(color=col_b, width=width)
    if dash:
        la["dash"] = dash
        lb["dash"] = dash
    tip = {
        "EMA 50": "EMA 50 — Clean Setup fast average. Teal = price above, red = below.",
        "EMA 200": "EMA 200 — Clean Setup slow average. Teal = EMA50 above it (bull stack).",
    }.get(name, name)
    fig.add_trace(go.Scatter(
        x=xx, y=y_a, mode="lines", name=name, line=la, connectgaps=False,
        hovertemplate=f"{tip}<br>%{{y:.2f}}<extra></extra>"),
        row=1, col=1)
    fig.add_trace(go.Scatter(
        x=xx, y=y_b, mode="lines", name=name, line=lb, connectgaps=False,
        showlegend=False,
        hovertemplate=f"{tip}<br>%{{y:.2f}}<extra></extra>"), row=1, col=1)


def _lk_cs_readout(cs: dict) -> None:
    """Pine-style Trend / Active / RSI strip above the Clean Setup chart."""
    trend = cs.get("trend") or "mixed"
    bu, be = int(cs.get("bull") or 0), int(cs.get("bear") or 0)
    tally = f" · {bu}–{be}" if (bu or be) else ""
    if trend == "bull":
        label, col = f"▲  Bull{tally}", _CS_BULL
    elif trend == "bear":
        label, col = f"▼  Bear{tally}", _CS_BEAR
    else:
        label, col = f"—  Mixed{tally}", DIM
    n = int(cs.get("n_tgt") or 0)
    active = f"{n} target" + ("" if n == 1 else "s")
    rsi = cs.get("rsi")
    if rsi is not None and np.isfinite(rsi):
        rsi_txt = f"{float(rsi):.1f}"
        rsi_col = (_CS_BEAR if rsi > 65 else
                   _CS_BULL if rsi < 35 else "#EAF2FF")
    else:
        rsi_txt, rsi_col = "—", DIM
    _light = _look_name() == "Fortune"
    cell = ("flex:1;min-width:92px;padding:8px 12px;border-radius:10px;"
            + ("background:#FFFCF6;border:1px solid #E3D5BE;"
               if _light else
               "background:rgba(8,19,37,0.72);border:1px solid rgba(255,255,255,0.08);"))
    lab = ("font-size:11px;letter-spacing:1px;text-transform:uppercase;"
           f"color:{'#5C5346' if _light else '#9aa8bd'};margin-bottom:4px")
    val = "font-size:18px;font-weight:700;font-family:JetBrains Mono,monospace"
    idle = "#5C3A1A" if _light else "#EAF2FF"
    if rsi_col == "#EAF2FF" and _light:
        rsi_col = "#5C3A1A"
    st.markdown(
        f"<div style='display:flex;gap:10px;margin:4px 0 10px'>"
        f"<div style='{cell}'><div style='{lab}'>Trend</div>"
        f"<div style='{val};color:{col}'>{label}</div></div>"
        f"<div style='{cell}'><div style='{lab}'>Active</div>"
        f"<div style='{val};color:{idle}'>{_esc(active)}</div></div>"
        f"<div style='{cell}'><div style='{lab}'>RSI</div>"
        f"<div style='{val};color:{rsi_col}'>{_esc(rsi_txt)}</div></div>"
        f"</div>",
        unsafe_allow_html=True)


_CS_TRIGGER_HELP = (
    ("Hammer", "Bull",
     "Reversal candle. The lower wick is at least twice the body, the upper wick is small, and the bar closes up. RSI is under 35."),
    ("Shooting Star", "Bear",
     "Reversal candle. The upper wick is at least twice the body, the lower wick is small, and the bar closes down. RSI is over 65."),
    ("Bull Engulf", "Bull",
     "An up bar whose body swallows the prior down bar and is larger than that bar. Needs the bull trend gate or RSI under 35."),
    ("Bear Engulf", "Bear",
     "A down bar whose body swallows the prior up bar and is larger than that bar. Needs the bear trend gate or RSI over 65."),
    ("3 Soldiers", "Bull",
     "Three rising up-bars in a row, each close above the last. Bull trend gate."),
    ("3 Crows", "Bear",
     "Three falling down-bars in a row, each close under the last. Bear trend gate."),
    ("Morning Star", "Bull",
     "A down bar, a small middle bar, then an up bar that closes back through the middle of the first bar. RSI under 35."),
    ("Evening Star", "Bear",
     "An up bar, a small middle bar, then a down bar that closes back through the middle of the first bar. RSI over 65."),
    ("20d Breakout", "Bull",
     "The close takes out the high of the prior 20 bars. Bull trend gate."),
    ("20d Breakdown", "Bear",
     "The close takes out the low of the prior 20 bars. Bear trend gate."),
    ("Golden Cross", "Bull",
     "EMA 50 crosses up through EMA 200. The name still has to be liquid."),
    ("Death Cross", "Bear",
     "EMA 50 crosses down through EMA 200. The name still has to be liquid."),
    ("Spring", "Bull",
     "Price dips under the last swing low and closes back above it. RSI under 35. A failed breakdown."),
    ("Upthrust", "Bear",
     "Price pokes over the last swing high and closes back under it. RSI over 65. A failed breakout."),
    ("Bull Flag", "Bull",
     "A 6–20% pole up, then a pullback shallower than 5%. Bull trend gate. Target is most of that pole added to the high."),
    ("Bear Flag", "Bear",
     "A 6–20% pole down, then a bounce shallower than 5%. Bear trend gate."),
    ("Cup & Handle", "Bull",
     "Two rims within 2% of each other, a 12–33% cup, and a handle that holds above the cup and pulls back less than 8%."),
    ("Asc Triangle", "Bull",
     "Highs are flat, within 1% of each other, and the lows are stepping up. Bull trend gate."),
    ("Desc Triangle", "Bear",
     "Lows are flat, within 1% of each other, and the highs are stepping down. Bear trend gate."),
    ("Inv H&S", "Bull",
     "Three lows. The middle one is the deepest. The two shoulders are within 3% of each other. Bull trend gate."),
    ("H&S Top", "Bear",
     "Three highs. The middle one is the highest. The two shoulders are within 3% of each other. Bear trend gate."),
    ("Falling Wedge", "Bull",
     "Both lines fall, and the lower line falls faster, so the range tightens. Bull trend gate. Treated as a bull break."),
    ("Rising Wedge", "Bear",
     "Both lines rise, and the lower line rises faster, so the range tightens. Bear trend gate. Treated as a bear break."),
    ("Sym Triangle", "Bear",
     "Highs step down and lows step up. In this overlay it is marked only on the bear gate, matching the original script."),
    ("Rounding Bottom", "Bull",
     "Three lows form a saucer: the middle is at least 4% under the sides, and the right side recovers near the left."),
    ("Higher Lows", "Bull",
     "Three swing lows, each at least 2% above the one before. Bull trend gate."),
    ("Lower Highs", "Bear",
     "Three swing highs, each at least 2% under the one before. Bear trend gate."),
    ("Double Bottom", "Bull",
     "Two swing lows within 1.5% of each other, the second not under the first. Bull trend gate."),
    ("Double Top", "Bear",
     "Two swing highs within 1.5% of each other, the second not over the first. Bear trend gate."),
    ("Rounding Top", "Bear",
     "Three highs form an arch: the middle is at least 4% over the sides, and the right side falls back near the left."),
    ("Pennant", "Bull",
     "A 6–25% pole, then both sides compress — lower highs and higher lows. Bull trend gate."),
    ("Asc Channel", "Bull",
     "Three rising swing highs and three rising swing lows. Bull trend gate."),
    ("Desc Channel", "Bear",
     "Three falling swing highs and three falling swing lows. Bear trend gate."),
    ("Rectangle", "Bull or bear",
     "Three highs inside a 1.2% band and three lows inside a 1.2% band, with room between them. The bull gate marks a break up. The bear gate marks a break down."),
)


_CS_VOTE_LABEL = (
    ("ema_slow", "EMA slow"),
    ("ema_fast", "EMA fast"),
    ("macd", "MACD"),
    ("roc", "ROC"),
    ("linreg", "Linreg"),
    ("donchian", "Donchian"),
    ("structure", "Structure"),
    ("aroon", "Aroon"),
    ("di", "DI"),
    ("supertrend", "Supertrend"),
    ("psar", "PSAR"),
    ("ichimoku", "Ichimoku"),
    ("obv", "OBV"),
)


def _lk_cs_trend_section(cs: dict) -> str:
    """Plain explanation of the last-bar vote that paints the chart trend."""
    import html as _html
    votes = cs.get("votes") or {}
    trend = str(cs.get("trend") or "mixed")
    if trend == "bull":
        tone, col, word = "mw-good", _CS_BULL, "Bull"
    elif trend == "bear":
        tone, col, word = "mw-bad", _CS_BEAR, "Bear"
    else:
        tone, col, word = "mw-gold", "#C6A15B", "Mixed"
    if not votes:
        return (
            "<p style='margin:0 0 10px;line-height:1.45'><b>Current trend.</b> "
            f"<span class='{tone}' style='color:{col};font-weight:700'>{word}</span>. "
            "Not enough bars yet for the factor vote.</p>"
        )
    score = int(cs.get("score") or 0)
    bu, be = int(cs.get("bull") or 0), int(cs.get("bear") or 0)
    adx = cs.get("adx")
    try:
        adx_f = float(adx)
    except (TypeError, ValueError):
        adx_f = float("nan")
    has_hl = "supertrend" in votes
    if np.isfinite(adx_f) and adx_f >= 35:
        need, tape = 2, f"ADX is {adx_f:.1f}, a strong trend, so only 2 votes are needed"
    elif np.isfinite(adx_f) and adx_f >= 25:
        need, tape = 3, f"ADX is {adx_f:.1f}, so 3 votes are needed"
    elif has_hl:
        adx_bit = f"ADX is {adx_f:.1f}. " if np.isfinite(adx_f) else ""
        need, tape = 4, f"{adx_bit}The tape is quiet, so 4 votes are needed"
    else:
        need, tape = 3, "High and low are missing, so 3 votes are needed"
    core = ("linreg", "structure", "aroon", "ema_slow", "ema_fast", "di")
    cu = sum(1 for k in core if int(votes.get(k) or 0) > 0)
    cd = sum(1 for k in core if int(votes.get(k) or 0) < 0)
    triple_up = all(int(votes.get(k) or 0) > 0 for k in ("linreg", "structure", "aroon"))
    triple_dn = all(int(votes.get(k) or 0) < 0 for k in ("linreg", "structure", "aroon"))
    sign = f"+{score}" if score > 0 else str(score)
    if score >= need and trend == "bull":
        why = f"The score clears +{need}."
    elif score <= -need and trend == "bear":
        why = f"The score clears −{need}."
    elif triple_up and trend == "bull" and score > -need:
        why = ("Linreg, structure, and Aroon all voted bull, so the trend "
               "stays bull.")
    elif triple_dn and trend == "bear" and score < need:
        why = ("Linreg, structure, and Aroon all voted bear, so the trend "
               "stays bear.")
    elif trend == "bull" and cu >= 3 and cu >= cd + 2:
        why = ("The score is still inside the mixed band, but the core "
               "factors agree on a bull pullback.")
    elif trend == "bear" and cd >= 3 and cd >= cu + 2:
        why = ("The score is still inside the mixed band, but the core "
               "factors agree on a bear pullback.")
    else:
        why = f"The score stays inside ±{need}, so neither side has a trend."
    up, dn, flat = [], [], []
    for key, label in _CS_VOTE_LABEL:
        if key not in votes:
            continue
        v = int(votes.get(key) or 0)
        (up if v > 0 else dn if v < 0 else flat).append(label)
    def _names(items, cls, color):
        if not items:
            return "none"
        return ", ".join(
            f"<span class='{cls}' style='color:{color}'>{_html.escape(n)}</span>"
            for n in items)
    flat_txt = _html.escape(", ".join(flat)) if flat else "none"
    return (
        "<p style='margin:0 0 6px;line-height:1.45'><b>Current trend.</b> "
        f"<span class='{tone}' style='color:{col};font-weight:700'>{word}</span>. "
        f"{bu} factors voted bull and {be} voted bear. Score {sign}. {tape}. {why}</p>"
        "<p style='margin:0 0 4px;line-height:1.45'><b>Bull.</b> "
        f"{_names(up, 'mw-good', _CS_BULL)}</p>"
        "<p style='margin:0 0 4px;line-height:1.45'><b>Bear.</b> "
        f"{_names(dn, 'mw-bad', _CS_BEAR)}</p>"
        f"<p style='margin:0 0 10px;line-height:1.45'><b>No vote.</b> {flat_txt}</p>"
    )


def _lk_clean_setup_guide(cs: dict) -> None:
    """Collapsed list of this chart's trend and the marks drawn on it."""
    import html as _html
    help_by = {name: text for name, _side, text in _CS_TRIGGER_HELP}
    order = []
    counts = {}
    for txt, is_up in cs.get("shown") or []:
        key = (txt, bool(is_up))
        if key not in counts:
            counts[key] = 0
            order.append(key)
        counts[key] += 1
    rows = [_lk_cs_trend_section(cs)]
    if order:
        rows.append("<p style='margin:0 0 6px'><b>Triggers on this chart.</b></p>")
    for name, is_up in order:
        tone, col, side = (
            ("mw-good", _CS_BULL, "Bull") if is_up
            else ("mw-bad", _CS_BEAR, "Bear"))
        n = counts[(name, is_up)]
        extra = f" ×{n}" if n > 1 else ""
        text = help_by.get(name, "")
        detail = f" {_html.escape(text)}" if text else ""
        rows.append(
            "<p style='margin:0 0 8px;line-height:1.45'>"
            f"<span class='{tone}' style='color:{col};font-weight:700'>"
            f"{_html.escape(name)}{extra}</span>"
            f" · <span class='{tone}' style='color:{col}'>{side}</span>."
            f"{detail}</p>"
        )
    with st.expander("Clean Setup triggers", expanded=False):
        st.markdown("".join(rows), unsafe_allow_html=True)


def _lk_draw_clean_setup(fig, xx, d, chart_df, pack):
    """Paint Clean Setup EMAs, channel, live targets, and pattern labels."""
    cs = _lk_clean_setup(chart_df)
    vis0 = len(chart_df) - len(d)
    vis1 = len(chart_df) - 1
    e50 = _lk_vis_y(cs["ema50"], d.index)
    e200 = _lk_vis_y(cs["ema200"], d.index)
    close = d["Close"].to_numpy(dtype=float)
    e50_v = e50.to_numpy(dtype=float)
    e200_v = e200.to_numpy(dtype=float)
    if np.isfinite(e200_v).any():
        _lk_bicolor_line(
            fig, xx, e200_v, e50_v > e200_v,
            _lk_hex_rgba(_CS_BULL, 0.6), _lk_hex_rgba(_CS_BEAR, 0.6),
            "EMA 200", 1)
    if np.isfinite(e50_v).any():
        _lk_bicolor_line(
            fig, xx, e50_v, close > e50_v, _CS_BULL, _CS_BEAR, "EMA 50", 3)
    if cs["ch_hi"] is not None:
        b0, p0, b1, p1 = cs["ch_hi"]
        if b1 != b0:
            slope = (p1 - p0) / (b1 - b0)
            _lk_add_seg(fig, b0, p0, vis1, p0 + slope * (vis1 - b0),
                        vis0, vis1, xx, pack, d, _CS_CH, 1, "solid",
                        "Channel", True)
    if cs["ch_lo"] is not None:
        b0, p0, b1, p1 = cs["ch_lo"]
        if b1 != b0:
            slope = (p1 - p0) / (b1 - b0)
            _lk_add_seg(fig, b0, p0, vis1, p0 + slope * (vis1 - b0),
                        vis0, vis1, xx, pack, d, _CS_CH, 1)
    for t in cs["targets"]:
        col = _lk_hex_rgba(_CS_BULL if t["is_up"] else _CS_BEAR, 0.7)
        _lk_add_seg(fig, t["from_b"], t["from_p"], t["end_b"], t["tgt"],
                    vis0, vis1, xx, pack, d, col, 1, "dash", "Target")
        end_i = min(float(t["end_b"]), float(vis1))
        if end_i >= vis0:
            x_end = _lk_bar_x(end_i, vis0, xx, pack, d)
            if x_end is not None and np.isfinite(t["tgt"]):
                _up = bool(t["is_up"])
                _tgt_ink = _CS_BULL if _up else _CS_BEAR
                _tgt_bg = ("#E5F6EC" if _up else "#F8E8EA") if _look_name() == "Fortune" else _lk_hex_rgba(_tgt_ink, 0.3)
                fig.add_annotation(
                    x=x_end, y=float(t["tgt"]),
                    text=f"{t['tgt']:.2f}", showarrow=False,
                    xanchor="left", yanchor="middle", xshift=4,
                    font=dict(size=9, color=_tgt_ink,
                              family="JetBrains Mono, monospace"),
                    bgcolor=_tgt_bg, bordercolor=_tgt_ink, borderpad=2,
                    row=1, col=1)
    shown = []
    for bar, price, txt, is_up in cs["signals"]:
        if bar < vis0 or bar > vis1 or not np.isfinite(price):
            continue
        x = _lk_bar_x(bar, vis0, xx, pack, d)
        if x is None:
            continue
        shown.append((str(txt), bool(is_up)))
        col = _CS_BULL if is_up else _CS_BEAR
        fig.add_annotation(
            x=x, y=price, text=txt, showarrow=False,
            xanchor="center",
            yanchor="top" if is_up else "bottom",
            yshift=-10 if is_up else 10,
            font=dict(size=10, color="#ffffff",
                      family="JetBrains Mono, monospace"),
            bgcolor=_lk_hex_rgba(col, 0.9), bordercolor=col, borderpad=3,
            row=1, col=1)
    cs["shown"] = shown
    arrow = {"bull": "▲  Bull", "bear": "▼  Bear"}.get(cs["trend"], "—  Mixed")
    rsi_txt = f"{cs['rsi']:.1f}" if np.isfinite(cs["rsi"]) else "—"
    n_tgt = int(cs["n_tgt"] or 0)
    tgt_txt = f"{n_tgt} target" + ("" if n_tgt == 1 else "s")
    note = f"Clean Setup · {arrow} · {tgt_txt} · RSI {rsi_txt}"
    return note, cs


def _lk_measure_slice(d: pd.DataFrame, xx, pack: bool, x0, x1):
    """Bars covered by a Plotly box (integer axis or timestamps)."""
    if d is None or d.empty or x0 is None or x1 is None:
        return d.iloc[0:0]
    lo, hi = (x0, x1) if x0 <= x1 else (x1, x0)
    if pack:
        i0 = int(np.floor(float(lo)))
        i1 = int(np.ceil(float(hi)))
        i0 = max(0, min(i0, len(d) - 1))
        i1 = max(0, min(i1, len(d) - 1))
        if i1 < i0:
            i0, i1 = i1, i0
        return d.iloc[i0:i1 + 1]
    try:
        t0, t1 = pd.Timestamp(lo), pd.Timestamp(hi)
        idx = d.index
        if getattr(idx, "tz", None) is not None:
            if t0.tzinfo is None:
                t0 = t0.tz_localize(idx.tz)
            else:
                t0 = t0.tz_convert(idx.tz)
            if t1.tzinfo is None:
                t1 = t1.tz_localize(idx.tz)
            else:
                t1 = t1.tz_convert(idx.tz)
        else:
            t0 = t0.tz_localize(None) if t0.tzinfo is not None else t0
            t1 = t1.tz_localize(None) if t1.tzinfo is not None else t1
        sl = d.loc[(idx >= t0) & (idx <= t1)]
        return sl if not sl.empty else d.iloc[0:0]
    except Exception:
        return d.iloc[0:0]


def _lk_measure_from_event(ev, d: pd.DataFrame, xx, pack: bool):
    sel = getattr(ev, "selection", None)
    if sel is None:
        return None
    boxes = list(getattr(sel, "box", None) or [])
    x0 = x1 = None
    for box in boxes:
        if not isinstance(box, dict):
            continue
        a, b = box.get("x0"), box.get("x1")
        if a is None or b is None:
            continue
        x0, x1 = a, b
        break
    if x0 is None:
        pts = list(getattr(sel, "points", None) or [])
        xs = []
        for p in pts:
            if isinstance(p, dict) and p.get("x") is not None:
                xs.append(p["x"])
            elif hasattr(p, "x"):
                xs.append(p.x)
        if len(xs) >= 2:
            x0, x1 = min(xs), max(xs)
        elif len(xs) == 1:
            x0 = x1 = xs[0]
    if x0 is None:
        return None
    sl = _lk_measure_slice(d, xx, pack, x0, x1)
    if sl is None or sl.empty:
        return None
    start = float(sl["Close"].iloc[0])
    end = float(sl["Close"].iloc[-1])
    if not (np.isfinite(start) and np.isfinite(end)) or start == 0:
        return None
    hi_s = sl["High"] if "High" in sl.columns else sl["Close"]
    lo_s = sl["Low"] if "Low" in sl.columns else sl["Close"]
    hi, lo = float(np.nanmax(hi_s.to_numpy(dtype=float))), float(
        np.nanmin(lo_s.to_numpy(dtype=float)))
    t0, t1 = sl.index[0], sl.index[-1]
    def _lab(ts):
        try:
            return pd.Timestamp(ts).strftime("%b %d")
        except Exception:
            return str(ts)[:10]
    return dict(start=start, end=end, chg=end - start,
                pct=(end / start - 1.0) * 100.0,
                high=hi, low=lo, rng=hi - lo, n=int(len(sl)),
                a=_lab(t0), b=_lab(t1), x0=x0, x1=x1)


def _lk_measure_hud(m: dict | None, hint: bool = False) -> None:
    cell = ("flex:1;min-width:92px;padding:8px 12px;"
            "background:rgba(8,19,37,0.72);"
            "border:1px solid rgba(255,255,255,0.08);border-radius:10px")
    lab = ("font-size:11px;letter-spacing:1px;text-transform:uppercase;"
           "color:#9aa8bd;margin-bottom:4px")
    val = "font-size:16px;font-weight:700;font-family:JetBrains Mono,monospace"
    if not m:
        if hint:
            st.caption("Measure is on — drag a box across bars for change, range, and percent.")
        return
    col = GREEN if m["chg"] >= 0 else RED
    sign = "+" if m["chg"] >= 0 else "−"
    st.markdown(
        f"<div style='display:flex;gap:10px;margin:4px 0 10px;flex-wrap:wrap'>"
        f"<div style='{cell}'><div style='{lab}'>Span</div>"
        f"<div style='{val};color:#EAF2FF'>{_esc(m['a'])} → {_esc(m['b'])}</div></div>"
        f"<div style='{cell}'><div style='{lab}'>Change</div>"
        f"<div style='{val};color:{col}'>{sign}${abs(m['chg']):,.2f}  {m['pct']:+.2f}%</div></div>"
        f"<div style='{cell}'><div style='{lab}'>Range</div>"
        f"<div style='{val};color:#EAF2FF'>${m['low']:,.2f} – ${m['high']:,.2f}</div></div>"
        f"<div style='{cell}'><div style='{lab}'>Bars</div>"
        f"<div style='{val};color:#EAF2FF'>{m['n']}</div></div>"
        f"</div>",
        unsafe_allow_html=True)


def render_ticker_analysis(tk: str, closes: pd.DataFrame,
                           state_key: str = "mw_analyze", closable: bool = True,
                           df: pd.DataFrame | None = None,
                           src_label: str | None = None,
                           info: dict | None = None,
                           show_forecast: bool = True):
    """IGNITION-style deep dive: hybrid identity cards + candles + volume.
    Stocks come from the nightly dump (full OHLCV); nodes fall back to the
    close-only history; Alpaca/Yahoo supply the live print when available."""
    import plotly.graph_objects as go
    from plotly.subplots import make_subplots

    tk = str(tk or "").strip().upper()

    if df is None or df.empty:
        df = ce.dump_ohlcv(tk)
        src_label = "nightly dump"
        if df.empty and closes is not None and tk in getattr(closes, "columns", []):
            df = pd.DataFrame({"Close": closes[tk].dropna()})
            src_label = "node history"
    if df.empty:
        st.warning(f"No history found for {tk}.")
        return

    if info is None:
        try:
            info = _analyzer(tk, asof)[0]
        except Exception:
            info = {}

    stats = ce.ticker_stats(df)
    px_src = ""
    live = {}
    try:
        live, srcs = _live_one(tk, _px_nonce())
        px_src = srcs.get(tk, "")
    except Exception:
        try:
            live, srcs = ce.live_quotes([tk], use_dump=True)
            px_src = srcs.get(tk, "")
        except Exception:
            live, srcs = {}, {}
    px = live.get(tk, stats["price"])
    if tk in live:
        try:
            df = ce.apply_live_last(df, live[tk])
            stats = ce.ticker_stats(df)
            px = live[tk]
        except Exception:
            pass
    chg = 0.0
    try:
        if len(df) > 1:
            chg = px / float(df["Close"].iloc[-2]) - 1
    except Exception:
        chg = 0.0

    if closable and st.button("✕ Close", key=f"close_{state_key}"):
        st.session_state.pop(state_key, None)
        st.rerun()
    render_hybrid_lookup_header(
        tk, info, df, px, chg, stats,
        live_on=px_src in ("Alpaca", "Yahoo"), src_label=src_label,
        px_src=px_src or src_label, key_prefix=state_key,
        show_forecast=show_forecast)

    chart_tf = _lk_seg("Timeframe", list(_LK_CHART_TF),
                       f"{state_key}_chart_tf", "1 Day")
    ov_key = f"{state_key}_chart_ov"
    if st.session_state.get(ov_key) in _LK_OV_ALIAS:
        st.session_state[ov_key] = _LK_OV_ALIAS[st.session_state[ov_key]]
    chart_ov = _lk_seg("Overlay", _LK_CHART_OV, ov_key, "Clean Setup")
    vol_key = f"{state_key}_chart_vol_on"
    if vol_key not in st.session_state:
        st.session_state[vol_key] = True
    meas_key = f"{state_key}_chart_measure"
    if meas_key not in st.session_state:
        st.session_state[meas_key] = False
    _vt, _mt = st.columns(2)
    with _vt:
        chart_vol_on = st.toggle("Volume", key=vol_key)
    with _mt:
        chart_measure = st.toggle(
            "Measure", key=meas_key,
            help="Drag a box across candles to see price change, range, and percent.")

    chart_df, chart_src = df, (src_label or "nightly dump")
    if chart_tf != "1 Day":
        try:
            got, chart_src = _lookup_chart_bars(tk, chart_tf, _px_nonce())
            if got is not None and not got.empty:
                chart_df = got
            else:
                chart_src = "nightly dump (intraday unavailable)"
                st.caption("No 30m/1h/4h bars from Alpaca or Yahoo — showing daily. "
                           "Apex/Ignition use the same Alpaca keys.")
        except Exception as _cfe:
            log_exc("lookup_chart_bars", _cfe)
            st.caption(f"Intraday bars unavailable ({_cfe}). Showing daily.")
    elif tk in live:
        try:
            chart_df = ce.apply_live_last(chart_df, live[tk])
        except Exception:
            pass

    d = chart_df.tail(_LK_CHART_BARS)
    xx, pack = _lk_axis_x(d, chart_tf)
    has_ohlc = {"Open", "High", "Low"}.issubset(d.columns)
    vol_data = "Volume" in d.columns and d["Volume"].notna().any()
    show_vol = bool(chart_vol_on) and vol_data
    if has_ohlc:
        y_lo = float(np.nanmin(d["Low"].to_numpy(dtype=float)))
        y_hi = float(np.nanmax(d["High"].to_numpy(dtype=float)))
    else:
        y_lo = float(np.nanmin(d["Close"].to_numpy(dtype=float)))
        y_hi = float(np.nanmax(d["Close"].to_numpy(dtype=float)))
    fig = make_subplots(rows=2 if show_vol else 1, cols=1, shared_xaxes=True,
                        row_heights=[0.78, 0.22] if show_vol else [1.0],
                        vertical_spacing=0.03)
    note = ""
    cs_hud = None
    c_full = chart_df["Close"]

    if has_ohlc:
        vm = _lk_volume_magic_colors(chart_df, chart_tf).reindex(d.index)
        fb = np.where(d.Close.to_numpy() >= d.Open.to_numpy(), GREEN, RED)
        cols = np.where(vm.notna().to_numpy(), vm.to_numpy(), fb)
        _lk_add_candles(fig, xx, d, cols, tk, pack)
    else:
        fig.add_trace(go.Scatter(x=xx, y=d.Close, mode="lines",
                                 line=dict(color=ACCENT, width=2), name=tk),
                      row=1, col=1)

    if chart_ov == "SMAs":
        fig.add_trace(go.Scatter(
            x=xx, y=_lk_sma(c_full, 150, d.index),
            name="SMA150", line=dict(color="#7fb2ff", width=1),
            connectgaps=True,
            hovertemplate="SMA150 — 150-bar average close<br>%{y:.2f}<extra></extra>"),
            row=1, col=1)
        fig.add_trace(go.Scatter(
            x=xx, y=_lk_sma(c_full, 50, d.index),
            name="SMA50", line=dict(color=ACCENT, width=1),
            connectgaps=True,
            hovertemplate="SMA50 — 50-bar average close<br>%{y:.2f}<extra></extra>"),
            row=1, col=1)
        note = "SMA50 / SMA150 in bars of this timeframe."
    elif chart_ov == "Point Of Control":
        SMA50_ORANGE = "#FF7A00"
        POC_COL = ACCENT
        fig.add_trace(go.Scatter(
            x=xx, y=_lk_sma(c_full, 50, d.index),
            name="SMA50", line=dict(color=SMA50_ORANGE, width=2.2),
            connectgaps=True,
            hovertemplate="SMA50 — 50-bar average close<br>%{y:.2f}<extra></extra>"),
            row=1, col=1)
        fig.add_trace(go.Scatter(
            x=xx, y=_lk_sma(c_full, _LK_SMA_SLOW, d.index),
            name="SMA200", line=dict(color="#9aa8bd", width=1.2, dash="dot"),
            connectgaps=True,
            hovertemplate="SMA200 — 200-bar average close<br>%{y:.2f}<extra></extra>"),
            row=1, col=1)
        path = _lk_poc_path(chart_df)
        vis = _lk_vis_path(path, d.index)
        if vis.empty or vis["poc"].notna().sum() < 5:
            note = "Need more bars for a POC. Showing SMA50 / SMA200."
        else:
            fig.add_trace(go.Scatter(
                x=xx, y=vis["poc"], mode="lines", name="POC",
                line=dict(color=POC_COL, width=2.0, shape="hv"),
                connectgaps=True,
                hovertemplate=("POC — heaviest-volume price in the coil<br>"
                               "%{y:.2f}<extra></extra>")), row=1, col=1)
            last_poc = vis["poc"].dropna()
            if len(last_poc):
                x_last = xx[-1] if pack else d.index[-1]
                poc_y = float(last_poc.iloc[-1])
                _lk_place_tags(fig, x_last,
                               [(poc_y, f"POC {poc_y:.2f}", POC_COL)],
                               y_lo, y_hi)
            note = "POC + SMA50 / SMA200 from the 15-bar volume profile."
    elif chart_ov == "Clean Setup":
        if has_ohlc:
            note, cs_hud = _lk_draw_clean_setup(fig, xx, d, chart_df, pack)
        else:
            note = "Need OHLC bars for Clean Setup."

    if show_vol:
        vcol = np.where(d.Close.diff().fillna(0) >= 0, GREEN, RED)
        fig.add_trace(go.Bar(x=xx, y=d.Volume, marker_color=vcol,
                             name="Volume", opacity=0.6, showlegend=False,
                             hovertemplate="Volume — shares traded this bar<br>%{y:,.0f}<extra></extra>"),
                      row=2, col=1)
    _light_chart = _look_name() == "Fortune"
    fig.update_layout(height=500,
                      template="plotly_white" if _light_chart else "plotly_dark",
                      paper_bgcolor="#FFFCF6" if _light_chart else "rgba(0,0,0,0)",
                      plot_bgcolor="#F6F1E7" if _light_chart else "rgba(255,255,255,0.03)",
                      font_color="#2C2416" if _light_chart else "#EAF2FF",
                      showlegend=True,
                      legend=dict(orientation="h", y=1.05),
                      xaxis_rangeslider_visible=False,
                      barmode="overlay",
                      margin=dict(l=10, r=88, t=10, b=10),
                      hovermode="x unified",
                      dragmode="select" if chart_measure else "zoom")
    if chart_measure:
        fig.update_layout(selectdirection="h")
    _mbox_key = f"{state_key}_mbox_{tk}_{chart_tf}"
    _prev_box = st.session_state.get(_mbox_key) if chart_measure else None
    if _prev_box and _prev_box.get("x0") is not None:
        try:
            fig.add_vrect(x0=_prev_box["x0"], x1=_prev_box["x1"],
                          fillcolor=ACCENT, opacity=0.12, line_width=1,
                          line_color=ACCENT, row=1, col=1)
        except Exception:
            pass
    grid = dict(showgrid=True,
                gridcolor="#E3D5BE" if _look_name() == "Fortune" else "rgba(255,255,255,0.06)",
                zeroline=False,
                tickfont=dict(color="#5C3A1A" if _look_name() == "Fortune" else "#EAF2FF"))
    fig.update_yaxes(**grid)
    fig.update_xaxes(**grid, rangeslider_visible=False)
    if pack and len(d):
        step = max(1, len(d) // 6)
        ticks = list(range(0, len(d), step))
        if ticks[-1] != len(d) - 1:
            ticks.append(len(d) - 1)
        texts = [_lk_tick_text(d.index[i], chart_tf) for i in ticks]
        fig.update_xaxes(tickmode="array", tickvals=ticks, ticktext=texts)
    elif not pack:
        fig.update_xaxes(rangebreaks=[dict(bounds=["sat", "sun"])])
    if cs_hud is not None:
        _lk_cs_readout(cs_hud)
    if has_ohlc:
        _lk_bar_legend()
    _chart_key = (f"chart_{state_key}_{tk}_{chart_tf}_{chart_ov}_"
                  f"{int(bool(chart_vol_on))}_{int(bool(chart_measure))}")
    if chart_measure:
        _ev = _fig_show(
            fig, width="stretch", key=_chart_key,
            on_select="rerun", selection_mode=("box", "points"))
        _m = _lk_measure_from_event(_ev, d, xx, pack)
        if _m:
            st.session_state[_mbox_key] = _m
        _shown = _m or st.session_state.get(_mbox_key)
        _lk_measure_hud(_shown, hint=_shown is None)
    else:
        st.session_state.pop(_mbox_key, None)
        _fig_show(fig, width="stretch", key=_chart_key)
    if chart_ov == "Clean Setup" and cs_hud is not None:
        _lk_clean_setup_guide(cs_hud)


def _dump_lookup_bundle(tk: str) -> tuple[dict, pd.DataFrame]:
    """Nightly-dump identity, target, and bars. No live fetch."""
    info: dict = {}
    try:
        info.update(ce.dump_fundamentals(tk) or {})
    except Exception:
        pass
    try:
        pack = ce.dump_analyzer_pack(tk) or {}
    except Exception:
        pack = {}
    for key, val in pack.items():
        if val in (None, "", []):
            continue
        info[key] = val
    if info.get("Sector") and not info.get("sector"):
        info["sector"] = info.get("Sector")
    df = pd.DataFrame()
    try:
        got = ce.dump_ohlcv(tk)
        if got is not None and not getattr(got, "empty", True):
            df = got
    except Exception:
        df = pd.DataFrame()
    return info, df


def _lookup_wait(label: str):
    slot = st.empty()
    slot.caption(label)
    return slot


def _render_lookup_stack(tk: str, state_key: str, az_prefix: str) -> None:
    """The Stock Lookup body — analyzer chain, cards, chart, IGNITION, profile."""
    tk = str(tk or "").strip().upper()
    if not tk:
        return
    st.divider()
    _info, df_tk = _dump_lookup_bundle(tk)
    _eh = _ef = None
    if df_tk is None or df_tk.empty:
        _wait = _lookup_wait("Loading price history…")
        try:
            _live_info, df_tk, _eh, _ef = _analyzer(tk, asof)
            _info = dict(_info or {}, **(_live_info or {}))
        except Exception:
            df_tk = pd.DataFrame()
        _wait.empty()
    if (df_tk is None or df_tk.empty) and closes is not None \
            and tk in getattr(closes, "columns", []):
        df_tk = pd.DataFrame({"Close": closes[tk].dropna()})
        _info = dict(_info or {}, _hist_source="node history")
    _hs = "nightly dump" if (_info or {}).get("_hist_source") in (None, "", "dump") \
        else (_info or {}).get("_hist_source")
    render_ticker_analysis(tk, closes, state_key=state_key, closable=False,
                           df=df_tk, src_label=_hs, info=_info)
    _wait = _lookup_wait("Loading catalysts…")
    try:
        _render_signed_catalysts(tk, str((_info or {}).get("sector") or ""), notes=False)
    except Exception as _cse:
        st.caption(f"Catalyst signals unavailable: {_cse}")
    _wait.empty()
    _wait = _lookup_wait("Loading headlines…")
    try:
        _render_lookup_news(tk, str((_info or {}).get("shortName")
                                    or (_info or {}).get("longName") or ""))
    except Exception as _nse:
        st.caption(f"News unavailable: {_nse}")
    _wait.empty()
    if df_tk is None or df_tk.empty:
        st.error(f"No price history found for **{tk}** from Alpaca, Yahoo, "
                 "or the nightly dump.")
        return
    _wait = _lookup_wait("Loading stock analyzer…")
    try:
        _ainfo, _ahist, _eh, _ef = _analyzer(tk, asof)
        if _ainfo:
            _info = dict(_info or {}, **_ainfo)
        if _ahist is not None and not getattr(_ahist, "empty", True):
            df_tk = _ahist
        render_ignition_analyzer(
            tk, closes, key_prefix=az_prefix,
            pack=(_info, df_tk, _eh, _ef))
    except Exception as _ae:
        st.caption(f"Analyzer unavailable: {_ae}")
    _wait.empty()
    _wait = _lookup_wait("Loading company profile…")
    try:
        render_business_summary(_lookup_profile_info(tk, _info), tk)
    except Exception as _bse:
        st.caption(f"Business summary unavailable: {_bse}")
    _wait.empty()


def _render_scan_hub_detail(tk: str, state_key: str, az_prefix: str,
                            closable: bool = True) -> None:
    """Same inline stack Hybrid Screener uses: identity cards, chart,
    IGNITION analyzer, company overview. Unique keys per tab so Streamlit
    can draw more than one Scan Hub screener in a single run."""
    if not tk:
        return
    st.divider()
    _dump_info, _dump_df = _dump_lookup_bundle(tk)
    render_ticker_analysis(tk, closes, state_key=state_key, closable=closable,
                           df=_dump_df if _dump_df is not None and not _dump_df.empty else None,
                           info=_dump_info)
    _wait = _lookup_wait("Loading catalysts…")
    try:
        _sec = str(_dump_info.get("sector") or _dump_info.get("Sector") or "")
        _render_signed_catalysts(tk, _sec, notes=False)
    except Exception as _cse:
        st.caption(f"Catalyst signals unavailable: {_cse}")
    _wait.empty()
    _wait = _lookup_wait("Loading headlines…")
    try:
        _render_lookup_news(tk, str(_dump_info.get("shortName")
                                    or _dump_info.get("longName") or ""))
    except Exception as _nse:
        st.caption(f"News unavailable: {_nse}")
    _wait.empty()
    _wait = _lookup_wait("Loading stock analyzer…")
    try:
        _hinfo, _hhist, _heh, _hef = _analyzer(tk, asof)
    except Exception:
        _hinfo, _hhist, _heh, _hef = {}, None, None, None
    try:
        render_ignition_analyzer(
            tk, closes, key_prefix=az_prefix,
            pack=(_hinfo or _dump_info, _hhist, _heh, _hef))
    except Exception as _ae:
        st.caption(f"Analyzer unavailable: {_ae}")
    _wait.empty()
    _wait = _lookup_wait("Loading company profile…")
    try:
        render_business_summary(_lookup_profile_info(tk, _hinfo or _dump_info), tk)
    except Exception as _bse:
        st.caption(f"Business summary unavailable: {_bse}")
    _wait.empty()


def _row_price(row) -> float:
    for col in ("Live", "Price", "price", "Close", "Last", "last", "px"):
        try:
            v = float(row[col])
            if np.isfinite(v):
                return v
        except Exception:
            continue
    return float("nan")


def _render_saved_scans(items):
    """One card per scanner, under the scorecard table.

    A shared column grid cannot hold every scanner: ShakeOut, Felix, and
    Ignition do not share fields. Each saved scanner keeps its own card.
    """
    if not hasattr(ce, "watchlist_saved_scans"):
        return
    saved = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        scans = ce.watchlist_saved_scans(item)
        if scans:
            saved.append((item, scans))
    with st.expander("Saved scan fields", expanded=False):
        st.caption("The table is the scorecard. Open a name here to read the "
                   "scan settings used to find it, and every field that scanner "
                   "saved. A second scanner adds its own card instead of wiping "
                   "the first.")
        if not saved:
            st.caption("No scanner fields yet. Looking a ticker up stores the "
                       "name, price, and date. Open it from a scanner to keep "
                       "that scanner's row.")
            return
        for item, scans in saved:
            tk = str(item.get("ticker") or "").strip().upper()
            names = list(scans)
            latest = (ce.watchlist_source_label(item.get("source"), item.get("note"))
                      if hasattr(ce, "watchlist_source_label") else "")
            if latest in names:
                names = [latest] + [n for n in names if n != latest]
            head = (ce.watchlist_scan_headline(scans.get(names[0]) or {})
                    if hasattr(ce, "watchlist_scan_headline") else "")
            label = f"{tk} · {' · '.join(names)}"
            if head:
                label = f"{label} — {head}"
            with st.expander(label, expanded=False):
                for name in names:
                    st.markdown(f"**{name}**")
                    sections = (ce.watchlist_scan_sections(scans.get(name))
                                if hasattr(ce, "watchlist_scan_sections") else [])
                    if not sections:
                        st.caption("No fields stored for this scanner.")
                        continue
                    for title, pairs in sections:
                        st.caption(title)
                        cards = []
                        for field, text in pairs:
                            cards.append(
                                f"<div style='background:{_fq_bg()};color:{_fq_ink()};border:1px solid {_fq_line()};"
                                "border-radius:8px;padding:8px 10px;min-width:0'>"
                                f"<div style='color:{_fq_muted()};font-size:11px;letter-spacing:.3px'>"
                                f"{_esc(field)}</div>"
                                "<div style='font-weight:700;font-size:15px;margin-top:2px;"
                                f"word-break:break-word'>{_esc(text)}</div></div>"
                            )
                        st.markdown(
                            "<div style='display:grid;grid-template-columns:"
                            "repeat(auto-fill,minmax(148px,1fr));gap:8px;margin:0 0 10px'>"
                            + "".join(cards) + "</div>",
                            unsafe_allow_html=True)


def _watchlist_tag(tk: str, price, source: str, row=None) -> bool:
    """Save `tk` to the watchlist tagged with the scanner that found it."""
    if not tk:
        return False
    tk = str(tk).strip().upper()
    source = (ce.watchlist_source_label(source)
              if hasattr(ce, "watchlist_source_label") else (str(source or "").strip() or "Stock Lookup"))
    st.session_state["wl_source"] = source
    snap = ce.watchlist_scan_snapshot(row) if row is not None and hasattr(ce, "watchlist_scan_snapshot") else None
    settings = (ce.watchlist_settings_from_state(source, st.session_state)
                if hasattr(ce, "watchlist_settings_from_state") else None)
    try:
        added = ce.watchlist_add(tk, float(price) if price is not None else float("nan"),
                                 source=source, scan=snap, settings=settings)
    except Exception as e:
        log_exc("watchlist_tag", e)
        return False
    if added:
        try:
            px = float(price)
            px_s = f" at ${px:,.2f}" if np.isfinite(px) else ""
            st.toast(f"⭐ {tk} saved from {source}{px_s}")
        except Exception:
            pass
    return added


_IG_FEED_LABELS = {
    "top20": "TOP20",
    "apex": "Apex Flow",
    "poc": "POC Future",
    "kw": "Key Word Search",
    "ib": "Insider Buying",
    "iw": "Insider Winners",
    "te": "Trump Effect",
    "el": "Elections",
    "uv": "Undervalued",
}


def _tickers_from_scan(df, ticker_col: str = "Ticker"):
    """Ordered unique tickers from a generated scanner table."""
    if df is None or not isinstance(df, pd.DataFrame) or getattr(df, "empty", True):
        return []
    col = ticker_col if ticker_col in df.columns else None
    if col is None:
        for name in ("Ticker", "ticker", "Symbol", "symbol"):
            if name in df.columns:
                col = name
                break
    if col is None:
        return []
    out, seen = [], set()
    for raw in df[col].astype(str):
        tk = str(raw).strip().upper()
        if tk and tk not in seen and tk.lower() not in ("nan", "none", "", "—", "-"):
            seen.add(tk)
            out.append(tk)
    return out


def _register_scan_list(label, df, ticker_col: str = "Ticker"):
    """Remember a scanner's current list so Ignition can run it."""
    name = str(label or "").strip()
    if not name:
        return
    tickers = _tickers_from_scan(df, ticker_col)
    bag = st.session_state.get("ig_feed_lists")
    if not isinstance(bag, dict):
        bag = {}
    if tickers:
        bag[name] = tickers
    else:
        bag.pop(name, None)
    st.session_state["ig_feed_lists"] = bag


def _scan_hub_pick_and_show(sel, df, state_key: str, az_prefix: str,
                            ticker_col: str = "Ticker", source: str = "",
                            full_lookup: bool = False) -> None:
    """On a table row click, open the Hybrid-style stock cards under it.
    The last ticker for this scanner is kept so the chart returns after
    switching Scan Hub tabs (the dataframe selection itself resets)."""
    if source:
        _register_scan_list(source, df, ticker_col)
    persist = f"{state_key}_tk"
    rows = sel.selection.rows if sel and getattr(sel, "selection", None) else []
    tk = None
    row = None
    from_click = False
    if rows:
        try:
            row = df.iloc[int(rows[0])]
            tk = str(row[ticker_col]).strip().upper()
            from_click = True
        except Exception:
            tk = None
    if not tk:
        saved = str(st.session_state.get(persist) or "").strip().upper()
        if saved and df is not None and not getattr(df, "empty", True) \
                and ticker_col in df.columns:
            try:
                hit = df[df[ticker_col].astype(str).str.strip().str.upper() == saved]
                if not hit.empty:
                    row = hit.iloc[0]
                    tk = saved
            except Exception:
                tk = None
    if not tk or tk.lower() in ("nan", "none", "", "—", "-"):
        return
    st.session_state[persist] = tk
    st.session_state["lk_tk"] = tk
    if from_click and source:
        _watchlist_tag(tk, _row_price(row), source, row)
    if full_lookup:
        _render_lookup_stack(tk, state_key, az_prefix)
    else:
        _render_scan_hub_detail(tk, state_key, az_prefix, closable=False)


# Streamlit drops unused widget keys when a Scan Hub body unmounts. Mirror
# each scanner's controls into a keep-bag so they come back with the tab.
# Buttons / download_buttons must never be written back — Streamlit raises
# StreamlitValueAssignmentNotAllowedError if their keys are assigned.

# Run / result flags — bools, but not widgets. Keep them in session_state.
_HUB_KEEP_FLAGS = {
    "top20_go", "t20_live", "sw_go", "apex_run", "poc_run", "kw_run", "ib_run",
    "te_run", "el_run",
    "macro_advice_on", "hs_gate_thatbiz",
    "top20_advice_on", "apex_advice_on", "sw_advice_on", "poc_advice_on",
}

# Real checkboxes / toggles — the only bools safe to persist.
_HUB_KEEP_TOGGLES = {
    "hs_range", "hs_ipo", "hs_pe_filter", "hs_rev_filter",
    "forecast_all_toggle", "top20_flow",
    "apex_calm", "apex_rs",
    "ig_all_presets_mode",
    "apex_use_cat", "poc_use_cat", "sw_use_cat",
    "hs_use_cat", "kw_use_cat", "ib_use_cat", "te_use_cat", "top20_use_cat",
    "el_use_cat", "uv_use_cat",
    "apex_safe_ai", "poc_safe_ai", "sw_safe_ai",
    "hs_safe_ai", "kw_safe_ai", "ib_safe_ai", "te_safe_ai", "top20_safe_ai",
    "el_safe_ai", "uv_safe_ai",
    "apex_thatbiz", "poc_thatbiz", "sw_thatbiz", "hs_thatbiz",
    "kw_thatbiz", "ib_thatbiz", "te_thatbiz", "top20_thatbiz", "el_thatbiz",
    "uv_thatbiz",
    "apex_shortage", "poc_shortage", "sw_shortage", "hs_shortage",
    "kw_shortage", "ib_shortage", "te_shortage", "top20_shortage", "el_shortage",
    "uv_shortage",
    "ig_shortage",
    "ib_big_only", "ib_officials",
}

_HUB_KEEP_BUTTON_SUFFIXES = (
    "_btn", "_table", "_csv", "_go", "_run", "_scan",
    "_clear", "_live", "_search", "_hot", "_download",
    "_advise",
)

_HUB_KEEP_SKIP = {
    "top20_go", "top20_snap", "top20_mode", "top20_run_secs", "t20_live",
    "t20_inline", "t20_inline_tk", "top20_run", "top20_live", "top20_hot_btn",
    "macro_advise", "macro_apply",
    "top20_advise", "top20_apply", "apex_advise", "apex_apply",
    "sw_advise", "sw_apply",
    "top20_table", "forecast_table", "macro_table", "felix_table",
    "apex_run", "apex_snap", "apex_run_tf", "apex_run_secs",
    "apex_inline", "apex_inline_tk", "apex_go", "apex_hot", "apex_table", "apex_csv",
    "poc_run", "poc_snap", "poc_run_sig", "poc_inline", "poc_inline_tk",
    "poc_go", "poc_hot_btn", "poc_diag", "poc_table",
    "poc_advise", "poc_apply",
    "hs_detail", "ig_detail",
    "sw_go", "sw_snap", "sw_sel_tk", "sw_run", "sw_clear", "sw_hot_btn",
    "sw_table", "sw_download", "sw_inline", "sw_inline_tk",
    "ig_last_results", "ig_alerts", "ig_alerted", "ig_screener_pre",
    "ig_last_scan_time", "ig_last_watchlist_key", "ig_az_ticker",
    "ig_scan", "ig_wl_add", "ig_results_table",
    "hs_inline", "hs_run", "hs_hot_btn", "hs_chart_table", "hs_chart_handled",
    "hs_preset_clean", "hs_preset_felix", "hs_preset_squeeze", "hs_preset_lowpos",
    "hs_preset_volume", "hs_preset_breakout", "hs_preset_insider", "hs_preset_ipo",
    "hs_preset_thatbiz",
    "hs_dl_csv",
    "kw_run", "kw_snap", "kw_table", "kw_inline", "kw_inline_tk", "kw_go",
    "ib_run", "ib_snap", "ib_table", "ib_inline", "ib_inline_tk", "ib_go",
    "ib_hot_btn",
    "te_run", "te_snap", "te_words", "te_speeches", "te_inline", "te_inline_tk",
    "te_table", "te_go", "te_search", "te_px_btn", "macro_advise", "macro_apply",
    "el_run", "el_snap", "el_table", "el_sec", "el_inline", "el_inline_tk",
    "el_go", "el_csv",
}


_HUB_BUTTON_KEYS = {
    "hdr_load_dump",
    "hist_retry_err", "hist_retry_empty", "mw_refresh",
    "wl_refresh_prices", "wl_remove_selected", "wl_backup",
    "ig_scan", "ig_wl_add",
    "hs_run", "hs_hot_btn", "hs_dl_csv",
    "sw_run", "sw_clear", "sw_hot_btn", "sw_download",
    "macro_advise", "macro_apply",
    "top20_advise", "top20_apply", "apex_advise", "apex_apply",
    "sw_advise", "sw_apply", "poc_advise", "poc_apply",
    "top20_run", "top20_live", "top20_hot_btn",
    "apex_go", "apex_hot", "apex_csv",
    "poc_go", "poc_hot_btn",
    "kw_go",
    "ib_go", "ib_hot_btn",
    "te_go", "te_search", "te_px_btn",
    "el_go",
    "cc_reload_board", "cc_reload_vaults",
}


def _hub_keep_is_button(k: str) -> bool:
    """One-shot widgets — Streamlit forbids writing their keys in session_state."""
    if k in _HUB_KEEP_FLAGS:
        return False
    if k in _HUB_BUTTON_KEYS:
        return True
    if k.endswith(_HUB_KEEP_BUTTON_SUFFIXES):
        return True
    if "_preset_" in k or "_dl_" in k:
        return True
    if k.startswith(("hs_tk_", "sw_wl_", "an_", "close_")):
        return True
    if k.split("_")[-1].isdigit() and "_tk_" in k:
        return True
    return False


def _hub_keep_is_toggle(k: str) -> bool:
    """Bools that are real checkboxes / toggles — safe to persist."""
    if k in _HUB_KEEP_TOGGLES:
        return True
    if "_tog_" in k or k.endswith(
            ("_filter", "_toggle", "_use_cat", "_safe_ai", "_thatbiz", "_shortage")):
        return True
    return False


def _hub_keep_clicked() -> bool:
    """This rerun is a button / download click — leave session_state alone."""
    for k, v in list(st.session_state.items()):
        if v is True and _hub_keep_is_button(str(k)):
            return True
    return False


def _hub_keep_ok(k: str, prefixes: tuple, v=None) -> bool:
    if k in _HUB_KEEP_SKIP or k.startswith("_keep_"):
        return False
    if _hub_keep_is_button(k):
        return False
    if isinstance(v, bool) and not _hub_keep_is_toggle(k):
        return False
    return any(k == p or k.startswith(p) for p in prefixes)


def _hub_keep_restore(name: str, prefixes: tuple) -> None:
    if _hub_keep_clicked():
        return
    bag = st.session_state.get(f"_keep_{name}") or {}
    for k, v in list(bag.items()):
        if not _hub_keep_ok(k, prefixes, v):
            bag.pop(k, None)
            continue
        if k not in st.session_state:
            st.session_state[k] = v


def _hub_keep_scrub() -> None:
    """Strip button keys out of keep-bags. Never touch live widget clicks."""
    for k, v in list(st.session_state.items()):
        if not str(k).startswith("_keep_") or not isinstance(v, dict):
            continue
        for bk, bv in list(v.items()):
            if _hub_keep_is_button(bk) or (
                isinstance(bv, bool)
                and not _hub_keep_is_toggle(bk)
                and bk not in _HUB_KEEP_FLAGS
            ):
                v.pop(bk, None)


def _drop_blank_cols(df):
    """Don't show a generated-list column when every cell is empty."""
    try:
        return ce.drop_blank_columns(df)
    except Exception:
        return df


def _fit_list_height(n, max_h=520):
    """Size a generated list to its row count — no empty grid below."""
    try:
        n = int(n)
    except Exception:
        n = 0
    if n <= 20:
        return "content"
    return int(max_h)


def _hub_keep_save(name: str, prefixes: tuple) -> None:
    bag = st.session_state.setdefault(f"_keep_{name}", {})
    for k, v in list(st.session_state.items()):
        if not _hub_keep_ok(k, prefixes, v):
            continue
        if hasattr(v, "iloc"):
            continue
        bag[k] = v


_hub_keep_scrub()


closes = None
asof = ""
GAUGE = None


def _tab_color(name, default="#FFD15C"):
    """Color for a menu option. Longest key match wins so 'Crypto Helper' ≠ 'Help'."""
    raw = str(name or "")
    if raw in _TAB_COLOR:
        color = _TAB_COLOR[raw]
    else:
        hits = [k for k in _TAB_COLOR if k.lower() in raw.lower()]
        color = _TAB_COLOR[max(hits, key=len)] if hits else default
    if _look_name() == "Private Bank":
        return "#C6A15B"
    if _look_name() == "Fortune":
        return _natural(color)
    return color


def _paint_box(key, color):
    """Tint a bordered container to the selected menu option's color."""
    color = _bank_edge(color)
    _md_html(
        f"<style>.st-key-{key}{{border-color:{color} !important;"
        f"box-shadow:0 0 0 1px color-mix(in srgb,{color} 16%,transparent),"
        f"0 0 28px color-mix(in srgb,{color} 22%,transparent) !important}}</style>"
    )


def _section_bar(options, key):
    """Only the selected section's body runs — Streamlit tabs execute every tab."""
    if st.session_state.get(key) not in options:
        st.session_state[key] = options[0]
    if hasattr(st, "segmented_control"):
        sel = st.segmented_control("Section", options, key=key,
                                   label_visibility="collapsed")
        return sel if sel in options else options[0]
    return st.radio("Section", options, horizontal=True, key=key,
                    label_visibility="collapsed")


def _nav_instant_hide():
    """Hide Scan Hub / Cascade Map chips the instant a different main tab is hit.

    Streamlit only unmounts them after the next full rerun. Pointer-down on a
    main chip hides the extra row immediately so the bar does not lag.
    """
    with st.container(key="mw_nav_js"):
        _embed_html(
            """<script>
(function () {
  const doc = window.parent.document;
  if (!doc || doc.documentElement.dataset.mwNavHide === "1") return;
  doc.documentElement.dataset.mwNavHide = "1";
  const hide = (sel) => {
    doc.querySelectorAll(sel).forEach((el) => el.classList.add("mw-nav-hide"));
  };
  const onPtr = (e) => {
    const t = e.target;
    if (!t || !t.closest) return;
    const btn = t.closest(".st-key-mw_main [data-testid^='stBaseButton-segmented']");
    if (!btn) return;
    const label = (btn.innerText || "").replace(/\\s+/g, " ").trim();
    if (label && label !== "Scan Hub") hide(".st-key-mw_hub");
    if (label && label !== "Cascade Map") hide(".st-key-mw_map");
  };
  doc.addEventListener("pointerdown", onPtr, true);
  doc.addEventListener("touchstart", onPtr, true);
})();
</script>""",
            height=1,
        )


_T20_BLUE = "#4aa3df"
_T20_GOLD = "#e8c34a"
_T20_PURPLE = "#9b7fe0"


def _hub_pill(key=None):
    """Rounded contained block for Scan Hub controls (optional CSS key)."""
    if key:
        return st.container(border=True, key=key)
    return st.container(border=True)


def _t20_css():
    """Colored left-border section styling for the Top 20 tab only."""
    _md_html(f"""<style>
.t20-title{{background:rgba(255,255,255,0.05);border:1px solid color-mix(in srgb,var(--tc,#FFD15C) 45%,rgba(255,255,255,0.12));
  border-radius:20px;padding:16px 22px;margin:4px 0 14px;text-align:center;font-size:24px;
  font-weight:700;color:#EAF2FF;letter-spacing:.02em;
  box-shadow:0 8px 32px rgba(0,0,0,0.35)}}
.t20-head{{background:rgba(255,255,255,0.05);border:1px solid color-mix(in srgb,var(--sc,{ACCENT}) 45%,rgba(255,255,255,0.12));
  border-radius:16px;padding:12px 18px;margin:18px 0 10px;font-size:15px;font-weight:700;
  color:#EAF2FF;letter-spacing:.02em;
  box-shadow:0 8px 32px rgba(0,0,0,0.35)}}
.t20-head.lg{{font-size:21px;padding:14px 20px}}
.t20-head small{{font-weight:500;font-size:12px;color:{_fq_muted()};margin-left:8px}}
.t20-head.lg small{{font-size:14px}}
.t20-box{{background:rgba(255,255,255,0.045);border:1px solid rgba(255,255,255,0.12);border-left:4px solid var(--bc,{_T20_BLUE});
  border-radius:10px;padding:12px 16px;color:#F6F4E9;font-size:14px;line-height:1.55;margin:6px 0}}
.st-key-t20_engine{{border-left:5px solid #7FD4FF !important;border-radius:10px}}
.st-key-t20_lens{{border-left:5px solid #F0A6FF !important;border-radius:10px}}
.st-key-t20_sectors{{border-left:5px solid #6EE7B7 !important;border-radius:10px}}
.st-key-t20_run{{border-left:5px solid #A78BFA !important;border-radius:10px}}
.st-key-t20_help{{border-left:5px solid #FFD15C;border-radius:10px;padding-left:8px}}
[class*="st-key-t20_tbl"]{{border-left:5px solid #6EE7B7;border-radius:10px;padding-left:8px}}
.st-key-t20_engine [data-testid="stMarkdownContainer"] strong,
.st-key-t20_engine [data-testid="stWidgetLabel"] p,
.st-key-t20_engine [data-testid="stRadio"] label p{{color:#7FD4FF !important}}
.st-key-t20_lens [data-testid="stMarkdownContainer"] strong,
.st-key-t20_lens [data-testid="stWidgetLabel"] p{{color:#F0A6FF !important}}
.st-key-t20_sectors [data-testid="stMarkdownContainer"] strong,
.st-key-t20_sectors [data-testid="stWidgetLabel"] p,
.st-key-t20_sectors [data-testid="stRadio"] label p{{color:#6EE7B7 !important}}
.st-key-t20_run [data-testid="stMarkdownContainer"] strong{{color:#A78BFA !important}}
</style>""")
    if _look_name() == "Private Bank":
        _md_html("""<style>
.t20-title,.t20-head,.t20-box,[class*="st-key-t20_"]{
  border-color:#C6A15B !important;border-left-color:#C6A15B !important}
.st-key-t20_engine [data-testid="stMarkdownContainer"] strong,
.st-key-t20_engine [data-testid="stWidgetLabel"] p,
.st-key-t20_engine [data-testid="stRadio"] label p{color:#8A9196 !important}
.st-key-t20_lens [data-testid="stMarkdownContainer"] strong,
.st-key-t20_lens [data-testid="stWidgetLabel"] p{color:#6B4423 !important}
.st-key-t20_sectors [data-testid="stMarkdownContainer"] strong,
.st-key-t20_sectors [data-testid="stWidgetLabel"] p,
.st-key-t20_sectors [data-testid="stRadio"] label p{color:#8A9A78 !important}
.st-key-t20_run [data-testid="stMarkdownContainer"] strong{color:#5C4A3A !important}
</style>""")
    elif _look_name() == "Fortune":
        _md_html("""<style>
.t20-title,.t20-head,.t20-box{background:#FFFCF6 !important;color:#1C1915 !important}
.t20-title,.t20-head,.t20-box,.t20-title *,.t20-head *,.t20-box *{color:#1C1915 !important}
</style>""")


def _hub_title(text, color=None, tagline=""):
    """Scan Hub tab banner: icon, title, and a border in that tab's color."""
    color = _tab_color(text, color or "#FFD15C")
    extra = ""
    if tagline:
        extra = (
            f'<div class="hub-title-pop">{_esc(tagline)}</div>'
        )
    _md_html(
        f'<div class="hub-title" style="--tc:{color}">'
        f'<div>{_esc(text)}</div>{extra}</div>'
    )


def _hub_sec(title, color, sub=""):
    """Colored section bar: left border and title share one color."""
    sm = f"<small>{_esc(sub)}</small>" if sub else ""
    _md_html(f'<div class="hub-sec lg" style="--sc:{color}">{_esc(title)}{sm}</div>')


def _t20_title(text):
    _hub_title(text, "#FFD15C")


def _t20_head(title, color=ACCENT, sub="", big=True):
    sm = f"<small>{_esc(sub)}</small>" if sub else ""
    cls = "t20-head lg" if big else "t20-head"
    _md_html(f'<div class="{cls}" style="--sc:{color}">{_esc(title)}{sm}</div>')


def _t20_box(text, color=_T20_BLUE):
    _md_html(f'<div class="t20-box" style="--bc:{color}">{_esc(text)}</div>')


def _rank_filters_html(key: str) -> str:
    """', with Catalysts and SAFE FROM AI' — only the switches that are on."""
    extra = []
    if st.session_state.get(f"{key}_use_cat"):
        extra.append("<b style='color:#A78BFA;'>Catalysts</b>")
    if st.session_state.get(f"{key}_thatbiz"):
        extra.append("<b style='color:#E8C872;'>3 Magic Rules</b>")
    if st.session_state.get(f"{key}_safe_ai"):
        extra.append("<b style='color:#6EE7B7;'>SAFE FROM AI</b>")
    if st.session_state.get(f"{key}_shortage"):
        extra.append("<b style='color:#E87722;'>Shortages</b>")
    if key == "ib" and st.session_state.get("ib_officials"):
        extra.append("<b style='color:#67E8F9;'>Officials</b>")
    if not extra:
        return ""
    if len(extra) == 1:
        return f", with {extra[0]}"
    if len(extra) == 2:
        return f", with {extra[0]} and {extra[1]}"
    return f", with {', '.join(extra[:-1])}, and {extra[-1]}"


def _rank_banner(body: str, color: str | None = None):
    """Settings recap above a scanner's run button — same block Top 20 uses."""
    c = color or ACCENT
    if _look_name() == "Fortune":
        bg, line, ink = "#FFFCF6", "#E3D5BE", "#5C3A1A"
    else:
        bg, line, ink = "#16344f", "#3d6a94", "#F6F4E9"
    _md_html(
        f"<div style='background:{bg};border:1px solid {line};color:{ink};"
        f"border-left:4px solid {c};padding:10px 14px;margin:4px 0 12px;"
        f"font-size:13.5px;border-radius:8px;'>{body}</div>")


def _render_macro_lens_block(prefix: str, asof, closes, gauge, *,
                             include_off: bool = True, help_extra: str = "",
                             felix_mode: bool = False):
    """Macro lens + Recommend for one scanner. Never reads another tab's lens.

    Returns dict with token ('off' | None=auto | regime key), apply_macro,
    override, regkey, confirm, tilts, label.
    """
    pending = st.session_state.pop(f"_{prefix}_lens_pending", None)
    if prefix == "top20":
        legacy = st.session_state.pop("_scenario_pending", None)
        pending = pending or legacy
    if pending:
        st.session_state[f"{prefix}_lens"] = pending

    off_lbl = "🚫 Off — no macro tilt"
    auto_lbl = "📡 Auto — detect the live regime"
    opts = {}
    if include_off:
        opts[off_lbl] = "off"
    opts[auto_lbl] = None
    opts.update({f"{v}": k for k, v in ce.REGIME_NAMES.items()})

    lh, lb = st.columns([1.35, 1], vertical_alignment="center")
    lh.markdown("**Macro lens**")
    if lb.button("🧭 Recommend lens", key=f"{prefix}_advise", width="stretch",
                 help="Weigh the market, the tape and the headlines, "
                      "then recommend which scenario fits."):
        st.session_state[f"{prefix}_advice_on"] = True
        st.session_state[f"{prefix}_advice_nonce"] = (
            int(st.session_state.get(f"{prefix}_advice_nonce", 0) or 0) + 1)
        if prefix == "top20":
            st.session_state["macro_advice_on"] = True
            st.session_state["macro_advice_nonce"] = (
                st.session_state[f"{prefix}_advice_nonce"])

    label = st.selectbox(
        "Macro lens", list(opts), key=f"{prefix}_lens",
        label_visibility="collapsed",
        help=HELP["macro_lens"] + (help_extra or ""))
    token = opts.get(label)
    if felix_mode and token == "off":
        st.caption("Quality checklist only. Pick a lens to spread the "
                   "list across that playbook's leading sectors. The "
                   "Felix score itself does not change.")
    elif felix_mode:
        st.caption("The lens decides which quality names make the book. "
                   "They stay ordered by the Felix score.")
    elif token == "off":
        st.caption("No sector tilt. Pure ranking. Playbooks are in Help → Lenses.")
    elif token is None:
        st.caption("Uses the regime detected now. Playbooks are in Help → Lenses.")
    else:
        cd0 = ce.REGIME_CARDS.get(token, {})
        st.caption(cd0.get("thesis") or cd0.get("leads", ""))

    advice_on = bool(st.session_state.get(f"{prefix}_advice_on")
                     or (prefix == "top20" and st.session_state.get("macro_advice_on")))
    if advice_on:
        nonce = int(st.session_state.get(f"{prefix}_advice_nonce")
                    or st.session_state.get("macro_advice_nonce") or 0)
        try:
            advice = _macro_advice(asof, gauge, nonce)
        except Exception as ae:
            advice = None
            st.error(f"Advisor failed: {ae}")
        if advice:
            cc = {"high": GREEN, "medium": "#d0b040",
                  "low": DIM}[advice["confidence"]]
            _md_html(
                f"<div style='background:{_fq_chip()};border:1px solid {_fq_line()};"
                f"border-left:5px solid {cc};border-radius:12px;"
                f"padding:12px 16px;margin:6px 0;'>"
                f"<div style='font-size:12px;color:{_fq_muted()};letter-spacing:1px;"
                f"text-transform:uppercase;'>Recommended · "
                f"{_esc(advice['confidence'])} confidence</div>"
                f"<div style='font-size:17px;font-weight:800;"
                f"margin:3px 0 5px;'>{_esc(advice['label'])}</div>"
                f"<div style='color:{_fq_muted()};font-size:12px;'>Margin "
                f"{_esc(advice['margin'])} pts · "
                f"{_esc(advice['n_articles'])} headlines read · "
                f"{_esc(advice['stamp'])}</div></div>")
            rl = ce.REGIME_NAMES.get(advice["recommended"])
            if rl and st.button(f"✅ Use {rl}", key=f"{prefix}_apply",
                                width="stretch"):
                st.session_state[f"_{prefix}_lens_pending"] = rl
                st.session_state[f"{prefix}_advice_on"] = False
                if prefix == "top20":
                    st.session_state["macro_advice_on"] = False
                st.rerun()
            with st.expander("🔍 The evidence behind this call"):
                ev = pd.DataFrame(advice["evidence"])
                if not ev.empty:
                    ev["Argues for"] = ev.regime.map(
                        lambda r: ce.REGIME_NAMES.get(r, r))
                    ev = ev.rename(columns={
                        "signal": "Signal", "reading": "Reading",
                        "weight": "Weight"})
                    _show_df(
                        ev[["Signal", "Reading", "Argues for", "Weight"]]
                        .style.format({"Weight": "{:.1f}"}),
                        width=_DF_WIDTH, hide_index=True,
                        column_config=_scan_col_cfgs())
                st.caption(
                    "Headlines are capped at 2 points — news confirms "
                    "the tape, it never outvotes it.")

    apply_macro = token != "off"
    override = token if (apply_macro and token not in (None, "off")) else None
    confirm = 1.0
    regkey = override
    if apply_macro and regkey is None:
        try:
            pack = ce.macro_regime(closes, pressure_gauge=gauge)
            regkey = pack.get("regime")
            confirm = float(pack.get("confirm") or 1.0)
        except Exception:
            regkey = "base"
            confirm = 1.0
    tilts = (ce.SECTOR_TILTS.get(regkey) or None) if regkey else None
    if not apply_macro:
        label_txt = ("no macro lens (Felix score only)" if felix_mode
                     else "no macro lens")
    elif token is None:
        pretty = ce.REGIME_NAMES.get(regkey, regkey) if regkey else "auto"
        label_txt = f"auto · {pretty}"
    else:
        label_txt = ce.REGIME_NAMES.get(token, token)

    if regkey and apply_macro:
        cd = ce.REGIME_CARDS.get(regkey)
        if cd:
            _md_html(
                f"<div style='display:flex;align-items:center;gap:10px;"
                f"background:{_fq_chip()};border-left:3px solid {ACCENT};"
                f"padding:8px 14px;margin:6px 0;font-size:13px;'>"
                f"<span style='font-size:17px;'>{cd['emoji']}</span>"
                f"<span><b>{_esc(cd['name'])}</b>"
                f"<span style='color:{_fq_muted()};font-size:12px;'> — "
                f"{_esc(cd.get('thesis') or '')}</span>"
                f"<br><span style='color:{GREEN};'> ▲ "
                f"{_esc(cd['leads'])}</span>"
                f"<span style='color:{RED};'> ▼ "
                f"{_esc(cd['lags'])}</span></span></div>")
            with st.expander(f"📖 What {cd['name']} means — who wins, who loses"):
                render_lens_playbook(cd, regkey, full=False)
                st.caption("Full playbooks, comparisons, and sector "
                           "multipliers are in Help → Lenses.")

    return {
        "token": token,
        "apply_macro": apply_macro,
        "override": override,
        "regkey": regkey if apply_macro else None,
        "confirm": confirm,
        "tilts": tilts,
        "label": label_txt,
    }


def _catalysts_section(key: str, pill: bool = True, cat_color: str = "#FF9B6A",
                       pill_key: str | None = None, extra_filters=None):
    """Catalyst rank toggle plus 3 Magic Rules, SAFE FROM AI, and Shortages."""
    ctx = _hub_pill(pill_key) if pill else st.container()
    with ctx:
        cat_col, ai_col = st.columns([1.35, 1], gap="medium")
        with cat_col:
            _cat_head = "#8A6A2F" if _look_name() == "Fortune" else cat_color
            _md_html(f"<div class='mw-sec' style='--sc:{_cat_head};color:{_cat_head}'>Catalysts</div>")
            on = st.toggle(
                "Add Catalysts to the list and rank by net up/down score",
                key=f"{key}_use_cat",
                help="Dump-backed tape flags plus news for the listed names. "
                     "Up: wash-out at 63d lows, earn growth, breakout, M&A, FDA, deal. "
                     "Down: volume selloff, gap-up fade, offering, legal, squeeze. "
                     "Ranked by signed score, not tag count.",
            )
            if on:
                _md_html(ce.catalyst_legend_html())
        with ai_col:
            _filt_head = "#8A6A2F" if _look_name() == "Fortune" else "#6EE7B7"
            _md_html(f"<div class='mw-sec' style='--sc:{_filt_head};color:{_filt_head}'>Filter</div>")
            st.toggle(
                "3 Magic Rules",
                key=f"{key}_thatbiz",
                help=getattr(ce, "THATBIZ_HELP",
                             "Keep companies with pricing power, a hard-to-copy "
                             "moat, and no mountain of debt."),
            )
            if _thatbiz_on(key):
                st.caption("On — pricing power, hard-to-copy moat, no mountain of debt.")
            st.toggle(
                "SAFE FROM AI",
                key=f"{key}_safe_ai",
                help=getattr(ce, "SAFE_FROM_AI_HELP",
                             "Hide companies that sell a service AI is replacing."),
            )
            if _safe_ai_on(key):
                st.caption("On — services AI is replacing stay off this list.")
            st.toggle(
                "Shortages",
                key=f"{key}_shortage",
                help=getattr(ce, "SHORTAGE_HELP",
                             "Keep companies in a scarce market."),
            )
            if _shortage_on(key):
                st.caption("On — only scarce markets stay on this list.")
            if extra_filters:
                extra_filters()
    return bool(on)


def _safe_ai_on(key: str) -> bool:
    return bool(st.session_state.get(f"{key}_safe_ai"))


def _thatbiz_on(key: str) -> bool:
    return bool(st.session_state.get(f"{key}_thatbiz"))


def _shortage_on(key: str) -> bool:
    return bool(st.session_state.get(f"{key}_shortage"))


def _filter_hid_msg(key: str, noun: str = "name") -> str:
    bits = []
    if _thatbiz_on(key):
        bits.append("3 Magic Rules")
    if _safe_ai_on(key):
        bits.append("SAFE FROM AI")
    if _shortage_on(key):
        bits.append("Shortages")
    if bits == ["Shortages"]:
        return "Shortages kept none of the names on this list."
    who = " and ".join(bits) if bits else "Filters"
    return f"{who} hid every {noun} on this list."


def _apply_safe_ai(df, key: str, ticker_col: str = "Ticker"):
    """Drop AI-replaced services when that scanner's switch is on."""
    if df is None or not isinstance(df, pd.DataFrame) or df.empty:
        return df
    if not _safe_ai_on(key):
        return df
    if not getattr(ce, "ai_service_index_ready", lambda: False)():
        st.caption("SAFE FROM AI needs the nightly dump's company descriptions. "
                   "Nothing was hidden.")
        return df
    n0 = len(df)
    try:
        out = ce.filter_safe_from_ai(df, True, ticker_col)
    except Exception as e:
        log_exc("safe_from_ai", e)
        st.caption("SAFE FROM AI could not read company descriptions.")
        return df
    dropped = n0 - len(out)
    if dropped:
        st.caption(
            f"SAFE FROM AI hid {dropped} "
            f"{'company' if dropped == 1 else 'companies'} "
            "whose service AI is replacing.")
    return out


def _apply_thatbiz(df, key: str, ticker_col: str = "Ticker"):
    """Keep 3 Magic Rules names when that scanner's switch is on."""
    if df is None or not isinstance(df, pd.DataFrame) or df.empty:
        return df
    if not _thatbiz_on(key):
        return df
    n0 = len(df)
    try:
        out = ce.filter_that_business(df, True, ticker_col)
    except Exception as e:
        log_exc("that_business", e)
        st.caption("3 Magic Rules could not read dump fundamentals.")
        return df
    dropped = n0 - len(out)
    if dropped:
        st.caption(
            f"3 Magic Rules hid {dropped} "
            f"{'company' if dropped == 1 else 'companies'} "
            "that fail pricing power, moat, or fortress.")
    return out


def _apply_shortage(df, key: str, ticker_col: str = "Ticker"):
    """Keep scarce-market names when that scanner's switch is on."""
    if df is None or not isinstance(df, pd.DataFrame) or df.empty:
        return df
    if not _shortage_on(key):
        return df
    try:
        buckets = ce.shortage_ticker_map()
    except Exception as e:
        log_exc("shortages", e)
        st.caption("Shortages could not read company descriptions.")
        return df
    if not buckets:
        st.caption("Shortages needs the nightly dump's company descriptions. "
                   "Nothing was removed.")
        return df
    n0 = len(df)
    try:
        out = ce.filter_shortages(df, True, ticker_col)
    except Exception as e:
        log_exc("shortages", e)
        st.caption("Shortages could not read company descriptions.")
        return df
    kept = len(out)
    hid = n0 - kept
    if kept and hid:
        st.caption(
            f"Shortages kept {kept} "
            f"{'company' if kept == 1 else 'companies'} in scarce markets "
            f"and hid {hid}.")
    return out


def _with_rank(df):
    """Stamp a 1-based rank on the current list order."""
    try:
        return ce.stamp_rank(df)
    except Exception:
        return df


def _with_catalysts(df, on, ticker_col="Ticker", safe_key=None):
    label = _IG_FEED_LABELS.get(safe_key) if safe_key else None

    def _done(out):
        if label:
            _register_scan_list(label, out, ticker_col)
        return out

    if df is None or not isinstance(df, pd.DataFrame) or df.empty:
        return _done(df)
    if safe_key:
        df = _apply_safe_ai(df, safe_key, ticker_col)
        if df is None or not isinstance(df, pd.DataFrame) or df.empty:
            return _done(df)
        df = _apply_thatbiz(df, safe_key, ticker_col)
        if df is None or not isinstance(df, pd.DataFrame) or df.empty:
            return _done(df)
        df = _apply_shortage(df, safe_key, ticker_col)
        if df is None or not isinstance(df, pd.DataFrame) or df.empty:
            return _done(df)
    if on:
        try:
            with st.spinner("Reading catalyst signals…"):
                df = ce.apply_catalyst_rank(df, True, ticker_col=ticker_col)
        except Exception as e:
            log_exc("catalysts", e)
            st.caption("Catalysts unavailable for this list — dump or news feed failed.")
    return _done(_with_rank(df))


def _cat_col_cfgs():
    up = getattr(ce, "CAT_UP_COL", "▲ Up")
    earn = getattr(ce, "EARN_COL", "Earnings")
    helpmap = getattr(ce, "HEALTH_SETUP_HELP", {}) or {}
    return {
        up: st.column_config.Column(
            up, width="medium",
            help="Catalyst names on this name. Hover the icons in the Catalysts box for what each one means."),
        earn: st.column_config.Column(
            earn,
            help=helpmap.get(earn) or (
                "Days until the next earnings print, Eastern US calendar. "
                "Green is clear, amber inside 21 days, red inside a week.")),
    }


def _scan_col_cfgs(extra=None):
    """Hover help for every known scanner / chart column.

    Extra configs win, so a table can keep a tighter description for Score
    (or any other column) without losing Ticker / Price / Sector coverage.
    """
    cfg = {"#": _rank_col_cfg()}
    cfg.update(_cat_col_cfgs())
    helpmap = dict(getattr(ce, "SCAN_COL_HELP", {}) or {})
    helpmap.update(getattr(ce, "HEALTH_SETUP_HELP", {}) or {})
    # Dump closes are float32. Without a format the grid prints the raw
    # binary value (27.059999465942383) instead of a cent price.
    _price_cols = {"Price", "Live", "Close", "Last"}
    for name, tip in helpmap.items():
        if name in cfg or not tip:
            continue
        if name in _price_cols:
            cfg[name] = st.column_config.NumberColumn(help=tip, format="$%.2f")
        else:
            cfg[name] = st.column_config.Column(help=tip)
    if extra:
        cfg.update(extra)
    return cfg


def _health_setup_col_cfgs():
    return _scan_col_cfgs()


def _show_df(data, **kwargs):
    """Fortune draws these small tables in cream so the header is not navy."""
    if _look_name() == "Fortune" and hasattr(data, "style") and not hasattr(data, "set_properties"):
        try:
            data = data.style
        except Exception:
            pass
    if _look_name() == "Fortune" and hasattr(data, "set_properties"):
        if kwargs.get("hide_index"):
            try:
                data = data.hide(axis="index")
            except Exception:
                pass
        data = data.set_properties(**{
            "background-color": "#FFFCF6",
            "color": "#2C2416",
        })
        todo = getattr(data, "_todo", None)
        if todo and len(todo) > 1:
            todo.insert(0, todo.pop())
        from mw_fortune_table import render_fortune_table
        _show_cols = tuple(getattr(getattr(data, "data", data), "columns", ()))
        render_fortune_table(
            data, kwargs.get("key") or ("fq_" + str(abs(hash(_show_cols)))),
            selectable=False, column_order=kwargs.get("column_order"))
        return None
    return st.dataframe(data, **kwargs)


def _theme_line(data, height, key):
    """Line chart that follows the look. Streamlit's own line chart stays navy."""
    import plotly.graph_objects as go
    fortune = _look_name() == "Fortune"
    palette = (["#5C3A1A", "#3fbf7f", "#9E1B2F", "#8A6A2F"] if fortune
               else ["#67E8F9", "#C6A15B", "#3fbf7f", "#FF8FA3"])
    fig = go.Figure()
    if isinstance(data, pd.Series):
        fig.add_trace(go.Scatter(
            x=data.index, y=data.values, mode="lines",
            line=dict(color=palette[0], width=2),
            name=str(getattr(data, "name", "") or "")))
        show = False
    else:
        for i, col in enumerate(list(getattr(data, "columns", []))):
            fig.add_trace(go.Scatter(
                x=data.index, y=data[col], mode="lines", name=str(col),
                line=dict(color=palette[i % len(palette)], width=2)))
        show = True
    vals = []
    if isinstance(data, pd.Series):
        vals = [float(v) for v in data.values if pd.notna(v) and np.isfinite(v)]
    else:
        try:
            flat = data.to_numpy().ravel()
        except Exception:
            flat = []
        vals = []
        for v in flat:
            try:
                fv = float(v)
            except (TypeError, ValueError):
                continue
            if np.isfinite(fv):
                vals.append(fv)
    if vals:
        lo, hi = min(vals), max(vals)
        pad = (hi - lo) * 0.14
        if pad <= 0:
            pad = abs(hi) * 0.08 or 0.1
        fig.update_yaxes(range=[lo - pad, hi + pad])
    fig.update_layout(
        height=max(int(height), 300),
        showlegend=show,
        margin=dict(l=12, r=16, t=36 if show else 18, b=52),
        legend=dict(orientation="h", y=1.08, x=0),
    )
    fig.update_xaxes(automargin=True)
    fig.update_yaxes(automargin=True)
    for tr in fig.data:
        tr.update(cliponaxis=False)
    _fig_show(fig, width="stretch", key=key)


def _hub_df(data, **kwargs):
    """Scan list: HTML column-name chips with hover popups, then the grid.

    Streamlit draws dataframe headers on a canvas, so column_config `help`
    never appears when you hover a header. These chips are real HTML.
    Every look, including Fortune, uses that same grid so a header click
    sorts and a row click opens the name.
    """
    order = kwargs.get("column_order")
    raw = getattr(data, "data", data)
    cols = list(order) if order else list(getattr(raw, "columns", []))
    fn = getattr(ce, "render_scan_col_help_strip", None)
    if callable(fn):
        fn(st, cols)
    extra = kwargs.get("column_config")
    kwargs["column_config"] = _scan_col_cfgs(extra)
    from mw_fortune_table import style_fortune_grid
    return st.dataframe(style_fortune_grid(data), **kwargs)


def _stamp_hs(df):
    """Stamp Health/Piotroski + Clean Setup + earnings onto a generated list."""
    fn = getattr(ce, "stamp_health_setup", None)
    if not callable(fn) or df is None or getattr(df, "empty", True):
        return df
    tcol = "Ticker" if "Ticker" in getattr(df, "columns", []) else (
        "ticker" if "ticker" in getattr(df, "columns", []) else None)
    hmap = smap = emap = None
    if tcol:
        tks = tuple(sorted({
            str(t).strip().upper() for t in df[tcol].tolist() if str(t).strip()}))
        if tks:
            try:
                hmap = _wl_health_map(tks, "v4") or {}
            except Exception:
                hmap = None
            try:
                _px_pairs = ()
                try:
                    _live_px, _ = _live_quotes(tks, _px_nonce())
                    _px_pairs = tuple(sorted(
                        (str(k).upper(), round(float(v), 4))
                        for k, v in (_live_px or {}).items()
                        if v is not None))
                except Exception:
                    _px_pairs = ()
                smap = _wl_cs_trend_map(tks, "v2", _px_pairs) or {}
            except Exception:
                smap = None
            try:
                emap = _scan_earn_map(tks, "v2") or {}
            except Exception:
                emap = None
    return fn(df, health_map=hmap, setup_map=smap, earn_map=emap)


def _style_health_setup(obj):
    styler = obj if hasattr(obj, "data") else obj.style
    data = getattr(styler, "data", None)
    cols = list(getattr(data, "columns", [])) if data is not None else []
    hcol = getattr(ce, "HEALTH_COL", "Health/Piotroski")
    scol = getattr(ce, "SETUP_COL", "Clean Setup")
    ecol = getattr(ce, "EARN_COL", "Earnings")
    if hcol in cols and scol in cols:
        def _row(row):
            styles = {c: "" for c in row.index}
            health = str(row.get(hcol) or "")
            green = _health_shade(health)
            styles[hcol] = f"color:{RED if 'Weak' in health else green};font-weight:600"
            styles[scol] = _css_cs_trend(row.get(scol), green)
            if ecol in row.index:
                styles[ecol] = _css_earn_cell(row.get(ecol))
            return pd.Series(styles)
        return styler.apply(_row, axis=1)
    if hcol in cols:
        styler = styler.map(_css_health_lbl, subset=[hcol])
    if scol in cols:
        styler = styler.map(_css_cs_trend, subset=[scol])
    if ecol in cols:
        styler = styler.map(_css_earn_cell, subset=[ecol])
    return styler


def _cat_side_help(side: str, lead: str) -> str:
    metrics = getattr(ce, "CATALYST_METRICS", {}) or {}
    meanings = getattr(ce, "CATALYST_MEANINGS", {}) or {}
    lines = [lead]
    for cid, meta in metrics.items():
        if meta.get("side") != side:
            continue
        note = meanings.get(cid) or ""
        lines.append(f"{meta.get('icon', '')} {meta.get('label', cid)}: {note}".strip())
    return "\n".join(lines)


def _cat_tip(part: str) -> str:
    metrics = getattr(ce, "LOOKUP_CATALYST_METRICS", None) or getattr(ce, "CATALYST_METRICS", {}) or {}
    meanings = getattr(ce, "CATALYST_MEANINGS", {}) or {}
    clean = str(part or "").replace(" (filtered)", "").strip()
    for cid, meta in metrics.items():
        lab = f"{meta.get('icon', '')} {meta.get('label', '')}".strip()
        if clean == lab:
            return meanings.get(cid) or ""
    return ""


def _rank_col_cfg():
    return st.column_config.NumberColumn(
        "#", width="small", format="%d",
        help="Scan rank. 1 is first on this list. Click the header to sort.")


def _cat_cols(df):
    cols = getattr(df, "columns", [])
    names = []
    for c in (getattr(ce, "CAT_UP_COL", "▲ Up"),
              getattr(ce, "EARN_COL", "Earnings"),
              "Catalysts"):
        if c in cols and c not in names:
            names.append(c)
    return names


def _order_with_cat(order, df):
    down = getattr(ce, "CAT_DOWN_COL", "▼ Down")
    order = [c for c in list(order or []) if c not in ("Piotroski", down)]
    hs = [c for c in (
        getattr(ce, "HEALTH_COL", "Health/Piotroski"),
        getattr(ce, "SETUP_COL", "Clean Setup"),
    ) if c in getattr(df, "columns", [])]
    if hs:
        order = [c for c in order if c not in hs]
        if "Sector" in order:
            i = order.index("Sector") + 1
        elif "Ticker" in order:
            i = order.index("Ticker") + 1
        else:
            i = 0
        order = order[:i] + hs + order[i:]
    cat_cols = _cat_cols(df)
    if cat_cols:
        order = [c for c in order if c not in cat_cols]
        placed = False
        for after in ("Price",
                      getattr(ce, "SETUP_COL", "Clean Setup"),
                      getattr(ce, "HEALTH_COL", "Health/Piotroski"),
                      "Sector", "Ticker"):
            if after in order:
                i = order.index(after) + 1
                order = order[:i] + cat_cols + order[i:]
                placed = True
                break
        if not placed:
            order = cat_cols + order
    short = getattr(ce, "SHORTAGE_COL", "Shortage")
    if df is not None and short in getattr(df, "columns", []):
        order = [c for c in order if c != short]
        if "Sector" in order:
            i = order.index("Sector") + 1
        elif "Ticker" in order:
            i = order.index("Ticker") + 1
        else:
            i = 0
        order = order[:i] + [short] + order[i:]
    if df is not None and "#" in getattr(df, "columns", []):
        order = [c for c in order if c != "#"]
        order = ["#"] + order
    return order


def _price_earn_after_setup(order, df):
    """Put Price and Earnings immediately after Clean Setup."""
    setup = getattr(ce, "SETUP_COL", "Clean Setup")
    earn = getattr(ce, "EARN_COL", "Earnings")
    cols = getattr(df, "columns", [])
    extras = [c for c in ("Price", earn) if c in cols]
    order = [c for c in list(order or []) if c not in extras]
    if not extras:
        return order
    if setup in order:
        i = order.index(setup) + 1
    elif getattr(ce, "HEALTH_COL", "Health/Piotroski") in order:
        i = order.index(getattr(ce, "HEALTH_COL", "Health/Piotroski")) + 1
    elif "Sector" in order:
        i = order.index("Sector") + 1
    elif "Ticker" in order:
        i = order.index("Ticker") + 1
    else:
        i = 0
    return order[:i] + extras + order[i:]


def _render_signed_catalysts(tk: str, sector: str = "", *, notes: bool = True) -> None:
    """Up/Down catalyst cards.

    Stock Lookup passes notes=True: the sentence sits under the icon.
    Scan Hub passes notes=False: the same sentence shows when you hover the icon.
    """
    tk = str(tk or "").strip().upper()
    if not tk:
        return
    try:
        pack = _lookup_cats(tk, sector or "") or {}
    except Exception as e:
        st.caption(f"Catalysts unavailable: {e}")
        return
    up, down, other = pack.get("up") or "", pack.get("down") or "", pack.get("other") or ""
    score = int(pack.get("score") or 0)
    st.markdown("##### Catalysts")
    if not (up or down or other):
        st.caption("No catalysts firing after the deep search.")
        return

    def _pills(text, color, border, bg):
        if not text:
            return f"<span style='color:{_fq_muted()};font-size:13px'>None</span>"
        bits = []
        for part in text.split(" · "):
            tip = "" if notes else _cat_tip(part)
            title = f" title='{_esc(tip)}'" if tip else ""
            cursor = "cursor:help;" if tip else ""
            bits.append(
                f"<span{title} style='display:inline-block;font-family:Space Mono,monospace;"
                f"font-size:12px;font-weight:700;padding:3px 10px;border-radius:6px;"
                f"margin:0 6px 6px 0;background:{bg};border:1px solid {border};"
                f"color:{color};{cursor}'>{_esc(part)}</span>")
        return "".join(bits)

    meanings = getattr(ce, "CATALYST_MEANINGS", {}) or {}
    metrics = getattr(ce, "LOOKUP_CATALYST_METRICS", None) or ce.CATALYST_METRICS
    firing = list(pack.get("keys") or []) + list(pack.get("filtered") or [])

    def _notes(side, color):
        rows = []
        seen = set()
        for cid in firing:
            if cid in seen:
                continue
            seen.add(cid)
            m = metrics.get(cid) or {}
            if m.get("side") != side:
                continue
            note = meanings.get(cid) or ""
            if not note:
                continue
            lab = f"{m.get('icon', '')} {m.get('label', cid)}".strip()
            rows.append(
                f"<div style='font-size:12px;color:{_fq_muted()};line-height:1.4;"
                f"margin:5px 0 0'>"
                f"<span style='color:{color};font-weight:700'>{_esc(lab)}</span>"
                f" — {_esc(note)}</div>")
        return "".join(rows)

    sc_col = GREEN if score > 0 else (RED if score < 0 else DIM)
    _fq = _look_name() == "Fortune"
    _card = "#FFFCF6" if _fq else "#0c1829"
    _up_bg = "#E5F6EC" if _fq else "#0d2215"
    _dn_bg = "#F8E8EA" if _fq else "#220d0d"
    _mid_bg = "#F8F1DC" if _fq else "#221800"
    _note = "#5C5346" if _fq else DIM
    _md_html(
        f"<div style='display:grid;grid-template-columns:1fr 1fr;gap:10px;"
        f"margin:6px 0 8px'>"
        f"<div style='background:{_card};border:1px solid {GREEN};border-radius:10px;"
        f"padding:10px 12px'>"
        f"<div style='color:{GREEN};font-weight:800;font-size:11px;letter-spacing:1px;"
        f"text-transform:uppercase;margin-bottom:8px'>▲ Up</div>"
        f"{_pills(up, GREEN, '#1e6b35', _up_bg)}"
        f"{_notes('up', GREEN) if notes else ''}</div>"
        f"<div style='background:{_card};border:1px solid {RED};border-radius:10px;"
        f"padding:10px 12px'>"
        f"<div style='color:{RED};font-weight:800;font-size:11px;letter-spacing:1px;"
        f"text-transform:uppercase;margin-bottom:8px'>▼ Down</div>"
        f"{_pills(down, RED, '#a03535', _dn_bg)}"
        f"{_notes('down', RED) if notes else ''}</div></div>"
        + (f"<div style='background:{_card};border:1px solid {MIX_COLOR};border-radius:10px;"
           f"padding:10px 12px;margin:0 0 8px'>"
           f"<div style='color:{MIX_COLOR};font-weight:800;font-size:11px;letter-spacing:1px;"
           f"text-transform:uppercase;margin-bottom:8px'>▲▼ Either way</div>"
           f"{_pills(other, MIX_COLOR, '#c47d0e', _mid_bg)}"
           f"{_notes('both', MIX_COLOR) if notes else ''}</div>"
           if other else "")
        + f"<div style='color:{_note};font-size:12px;margin-bottom:8px'>"
        f"Net signed score <b style='color:{sc_col}'>{score:+d}</b> "
        f"(extras show, score 0)</div>"
    )
    ev = pack.get("evidence") or []
    if ev:
        with st.expander("What the deep search found", expanded=False):
            for line in ev[:12]:
                st.caption(str(line))


def _news_pub_ts(raw):
    ts = pd.to_datetime(raw, errors="coerce", utc=True)
    if pd.isna(ts):
        return pd.Timestamp("1970-01-01", tz="UTC")
    return ts


def _news_when(raw) -> str:
    ts = pd.to_datetime(raw, errors="coerce", utc=True)
    if pd.isna(ts):
        return ""
    hours = (pd.Timestamp.now(tz="UTC") - ts).total_seconds() / 3600.0
    if hours < 1:
        return "just now"
    if hours < 24:
        return f"{int(hours)}h ago"
    return f"{int(hours / 24)}d ago"


def _user_tz() -> str:
    """IANA timezone from the viewer's browser, else Eastern."""
    try:
        tz = getattr(st.context, "timezone", None)
        if tz:
            return str(tz)
    except Exception:
        pass
    return "America/New_York"


def _news_items_html(items, color, border, bg, badge, empty):
    if not items:
        return f"<div style='color:{_fq_muted()};font-size:13px'>{_esc(empty)}</div>"
    _fq = _look_name() == "Fortune"
    _ink = "#5C3A1A" if _fq else "#F6F4E9"
    _line = "#E3D5BE" if _fq else "#1d2b40"
    _meta = "#5C5346" if _fq else DIM
    rows = []
    for it in items[:12]:
        title = _esc(it.get("title") or "")
        url = str(it.get("url") or "").strip()
        if url:
            head = (f"<a href='{_esc(url)}' target='_blank' rel='noopener noreferrer' "
                    f"style='color:{_ink};text-decoration:none;font-weight:700'>"
                    f"{title}</a>")
        else:
            head = f"<span style='color:{_ink};font-weight:700'>{title}</span>"
        meta = " · ".join(x for x in (
            _esc(it.get("source") or ""),
            _esc(_news_when(it.get("published"))),
        ) if x)
        rows.append(
            f"<div style='padding:8px 0;border-bottom:1px solid {_line}'>"
            f"<div style='display:flex;gap:8px;align-items:flex-start'>"
            f"<span style='flex:0 0 auto;font-size:10px;font-weight:800;letter-spacing:.6px;"
            f"color:{color};border:1px solid {border};background:{bg};border-radius:4px;"
            f"padding:2px 6px;margin-top:2px'>{_esc(badge)}</span>"
            f"<div style='flex:1;font-size:13.5px;line-height:1.4'>{head}"
            f"<div style='color:{_meta};font-size:11px;margin-top:3px'>{meta}</div>"
            f"</div></div></div>"
        )
    return "".join(rows)


def _render_lookup_news(tk: str, name: str = "") -> None:
    """Positive vs negative web headlines for Stock Lookup."""
    tk = str(tk or "").strip().upper()
    if not tk:
        return
    st.markdown("##### News")
    try:
        items = _lookup_news(tk, name or "") or []
    except Exception as e:
        st.caption(f"News unavailable: {e}")
        return
    if not items:
        st.caption("No headlines returned. Yahoo or Google News may be rate-limiting.")
        return
    items = sorted(items, key=lambda x: _news_pub_ts(x.get("published")), reverse=True)
    pos = [x for x in items if x.get("side") == "up"]
    neg = [x for x in items if x.get("side") == "down"]
    other = [x for x in items if x.get("side") not in ("up", "down")]
    _fq = _look_name() == "Fortune"
    _card = "#FFFCF6" if _fq else "#0c1829"
    _pos_bg = "#E5F6EC" if _fq else "#0d2215"
    _neg_bg = "#F8E8EA" if _fq else "#220d0d"
    c1, c2 = st.columns(2)
    with c1:
        _md_html(
            f"<div style='background:{_card};border:1px solid {GREEN};border-radius:10px;"
            f"padding:10px 12px;margin-bottom:8px'>"
            f"<div style='color:{GREEN};font-weight:800;font-size:11px;letter-spacing:1px;"
            f"text-transform:uppercase;margin-bottom:6px'>Positive news · {len(pos)}</div>"
            f"{_news_items_html(pos, GREEN, '#1e6b35', _pos_bg, 'POS', 'No positive headlines.')}"
            f"</div>"
        )
    with c2:
        _md_html(
            f"<div style='background:{_card};border:1px solid {RED};border-radius:10px;"
            f"padding:10px 12px;margin-bottom:8px'>"
            f"<div style='color:{RED};font-weight:800;font-size:11px;letter-spacing:1px;"
            f"text-transform:uppercase;margin-bottom:6px'>Negative news · {len(neg)}</div>"
            f"{_news_items_html(neg, RED, '#a03535', _neg_bg, 'NEG', 'No negative headlines.')}"
            f"</div>"
        )
    if other:
        with st.expander(f"Mixed / unmarked · {len(other)}", expanded=False):
            _md_html(_news_items_html(other, MIX_COLOR, "#c47d0e", "#221800", "MIX", "None."))


def _help_card(title, blurb, body, use="", color="#7FD4FF", pop=""):
    extra = ""
    if use:
        extra = (f"<div style='margin-top:8px;font-size:12.5px;color:{color}'>"
                 f"<b>Use when</b> · {_esc(use)}</div>")
    pop_html = ""
    if pop:
        pop_html = (
            f'<div class="hub-title-pop" style="margin:8px 0 10px;--tc:{color}">'
            f'{_esc(pop)}</div>'
        )
    _md_html(
        f"<div style='background:{_fq_bg()};color:{_fq_ink()};border:1px solid {_fq_line2()};"
        f"border-left:4px solid {color};border-radius:12px;"
        f"padding:12px 16px;margin:0 0 10px'>"
        f"<div style='font-weight:800;font-size:16px;letter-spacing:.2px'>"
        f"{_esc(title)}</div>{pop_html}"
        f"<div style='color:{color};font-size:13px;font-weight:650;"
        f"margin:4px 0 8px'>{_esc(blurb)}</div>"
        f"<div style='color:{_fq_muted()};font-size:13.5px;line-height:1.55'>"
        f"{_esc(body)}</div>{extra}</div>"
    )


def _help_key_row(icon, name, score, meaning, side="up"):
    col = GREEN if side == "up" else (RED if side == "down" else DIM)
    sign = f"{int(score):+d}"
    _md_html(
        f"<div style='display:flex;gap:12px;align-items:flex-start;"
        f"background:{_fq_bg()};color:{_fq_ink()};border:1px solid {_fq_line()};border-radius:10px;"
        f"padding:10px 12px;margin:0 0 8px'>"
        f"<div style='font-size:22px;line-height:1;min-width:28px'>{_esc(icon)}</div>"
        f"<div style='flex:1'>"
        f"<div style='display:flex;gap:10px;align-items:baseline;flex-wrap:wrap'>"
        f"<span style='font-weight:800;font-size:14px'>{_esc(name)}</span>"
        f"<span style='color:{col};font-weight:800;font-family:Space Mono,monospace;"
        f"font-size:13px'>{_esc(sign)}</span>"
        f"</div>"
        f"<div style='color:{_fq_muted()};font-size:13px;line-height:1.5;margin-top:3px'>"
        f"{_esc(meaning)}</div></div></div>"
    )


def _cs_help_candles_svg(bars, label="", bull=True, w=240, h=92):
    """Tiny schematic candlesticks for Help — HTML, not live market data.

    Streamlit's st.html sanitizer strips <svg>, so this is divs + CSS.
    """
    if not bars:
        return ""
    hs = [b[1] for b in bars]
    ls = [b[2] for b in bars]
    lo, hi = min(ls), max(hs)
    span = hi - lo if hi > lo else 1.0
    pad_t, pad_b, pad_l, pad_r = 20, 10, 10, 10
    inner_h = h - pad_t - pad_b
    inner_w = w - pad_l - pad_r
    slot = inner_w / len(bars)
    cw = max(5.0, slot * 0.42)
    col = _CS_BULL if bull else _CS_BEAR

    def y(p):
        return pad_t + (hi - p) / span * inner_h

    parts = [
        f"<div role='img' aria-label='{_esc(label or 'pattern')}' "
        f"style='position:relative;width:100%;height:{h}px;"
        f"background:{_fq_bg()};color:{_fq_ink()};border:1px solid {_fq_line()};border-radius:8px;"
        f"overflow:hidden'>"
    ]
    if label:
        parts.append(
            f"<div style='position:absolute;left:{pad_l}px;top:4px;"
            f"color:{col};font-size:11px;font-weight:700;"
            f"font-family:JetBrains Mono,monospace'>{_esc(label)}</div>")
    for i, (o, hi_p, lo_p, c) in enumerate(bars):
        x = pad_l + slot * i + slot / 2.0
        up = c >= o
        body = col if up else _CS_BEAR
        y_hi, y_lo = y(hi_p), y(lo_p)
        y_o, y_c = y(o), y(c)
        y_top, y_bot = min(y_o, y_c), max(y_o, y_c)
        if y_bot - y_top < 3:
            y_bot = y_top + 3
        wick_h = max(1.0, y_lo - y_hi)
        parts.append(
            f"<div style='position:absolute;left:{x - 0.5:.1f}px;"
            f"top:{y_hi:.1f}px;width:1px;height:{wick_h:.1f}px;"
            f"background:#9aa8bd'></div>"
            f"<div style='position:absolute;left:{x - cw / 2:.1f}px;"
            f"top:{y_top:.1f}px;width:{cw:.1f}px;height:{y_bot - y_top:.1f}px;"
            f"background:{body};border-radius:1px'></div>")
    parts.append("</div>")
    return "".join(parts)


def _cs_help_overlay_fig(kind: str):
    """Illustrative Clean Setup overlay for Help. Synthetic path, not a ticker."""
    import plotly.graph_objects as go
    n = 56
    x = np.arange(n, dtype=float)
    bull = kind == "bull"
    drift = 0.16 if bull else -0.16
    close = 50.0 + drift * x + 1.35 * np.sin(x / 5.5)
    open_ = np.r_[close[0], close[:-1]]
    open_ = open_ + (-0.28 if bull else 0.28)
    high = np.maximum(open_, close) + 0.42 + 0.12 * np.abs(np.sin(x / 3.0))
    low = np.minimum(open_, close) - 0.42 - 0.12 * np.abs(np.cos(x / 4.0))
    s = pd.Series(close)
    e50 = s.ewm(span=12, adjust=False).mean()
    e200 = s.ewm(span=28, adjust=False).mean()
    fig = go.Figure()
    fig.add_trace(go.Candlestick(
        x=x, open=open_, high=high, low=low, close=close, name="Price",
        increasing=dict(line=dict(color=_CS_BULL), fillcolor=_CS_BULL),
        decreasing=dict(line=dict(color=_CS_BEAR), fillcolor=_CS_BEAR),
        showlegend=False))
    col50 = _CS_BULL if bull else _CS_BEAR
    fig.add_trace(go.Scatter(
        x=x, y=e50, mode="lines", name="EMA 50",
        line=dict(color=col50, width=3)))
    fig.add_trace(go.Scatter(
        x=x, y=e200, mode="lines", name="EMA 200",
        line=dict(color=_lk_hex_rgba(col50, 0.55), width=1.5)))
    # Pivot channel — last two swing highs / lows, extended.
    hi_i, lo_i = int(n * 0.42), int(n * 0.70)
    if bull:
        ch_hi = (hi_i, float(high[hi_i]) + 0.4, n - 1, float(high[-1]) + 0.9)
        ch_lo = (lo_i, float(low[lo_i]) - 0.2, n - 1, float(low[-1]) - 0.4)
        sig_i, sig_y, sig_txt = n - 14, float(low[-14]) - 0.35, "Bull Flag"
        tgt = (n - 14, float(close[-14]), n - 1, float(close[-1]) + 3.4)
    else:
        ch_hi = (hi_i, float(high[hi_i]) + 0.4, n - 1, float(high[-1]) + 0.3)
        ch_lo = (lo_i, float(low[lo_i]) - 0.3, n - 1, float(low[-1]) - 0.8)
        sig_i, sig_y, sig_txt = n - 14, float(high[-14]) + 0.35, "Bear Flag"
        tgt = (n - 14, float(close[-14]), n - 1, float(close[-1]) - 3.4)
    fig.add_trace(go.Scatter(
        x=[ch_hi[0], ch_hi[2]], y=[ch_hi[1], ch_hi[3]],
        mode="lines", name="Channel",
        line=dict(color=_CS_CH, width=1)))
    fig.add_trace(go.Scatter(
        x=[ch_lo[0], ch_lo[2]], y=[ch_lo[1], ch_lo[3]],
        mode="lines", name="Channel", showlegend=False,
        line=dict(color=_CS_CH, width=1)))
    fig.add_trace(go.Scatter(
        x=[tgt[0], tgt[2]], y=[tgt[1], tgt[3]],
        mode="lines", name="Target",
        line=dict(color=_lk_hex_rgba(col50, 0.75), width=1, dash="dash")))
    fig.add_annotation(
        x=tgt[2], y=tgt[3], text=f"{tgt[3]:.2f}", showarrow=False,
        xanchor="left", xshift=4,
        font=dict(size=10, color=col50, family="JetBrains Mono,monospace"),
        bgcolor=_lk_hex_rgba(col50, 0.3), borderpad=2)
    fig.add_annotation(
        x=sig_i, y=sig_y, text=sig_txt, showarrow=False,
        xanchor="center",
        yanchor="top" if bull else "bottom",
        yshift=-8 if bull else 8,
        font=dict(size=10, color="#ffffff", family="JetBrains Mono,monospace"),
        bgcolor=_lk_hex_rgba(col50, 0.9), bordercolor=col50, borderpad=3)
    title = ("Bull overlay — teal EMA stack, grey channel, dashed target, named pill"
             if bull else
             "Bear overlay — red EMA stack, grey channel, dashed target, named pill")
    fig.update_layout(
        title=dict(text=title, font=dict(size=13, color="#EAF2FF")),
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="#0c1829",
        font_color="#EAF2FF", height=280, margin=dict(l=28, r=48, t=40, b=28),
        legend=dict(orientation="h", y=1.14, font=dict(size=11)),
        xaxis=dict(showgrid=False, title="Bars", color="#9aa8bd",
                   rangeslider=dict(visible=False)),
        yaxis=dict(showgrid=True, gridcolor="#1d2b40", title="Price",
                   color="#9aa8bd"),
    )
    return fig


def _cs_help_pattern_card(title, body, bars, bull=True):
    svg = _cs_help_candles_svg(bars, title, bull=bull)
    col = _CS_BULL if bull else _CS_BEAR
    _light = _look_name() == "Fortune"
    _md_html(
        f"<div style='background:{'#FFFCF6' if _light else '#0c1829'};"
        f"border:1px solid {'#E3D5BE' if _light else '#3d6a94'};"
        f"border-left:4px solid {col};border-radius:12px;"
        f"padding:10px 12px;margin:0 0 10px'>"
        f"<div style='margin:0 0 8px'>{svg}</div>"
        f"<div style='color:{'#5C5346' if _light else DIM};font-size:13px;line-height:1.5'>{body}</div>"
        f"</div>")


def _render_clean_setup_help():
    _hub_sec("📐 Clean Setup", _CS_BULL,
             "bull / bear overlay — every line and marker on the chart")
    st.caption("Turn Overlay to Clean Setup on Stock Lookup (or any scanner "
               "chart). Schematics below are teaching drawings, not live "
               "tickers. Colors match the overlay: teal bull, red bear.")

    st.markdown("#### What you are looking at")
    st.markdown(
        "Clean Setup is two layers on the same chart.\n\n"
        "1. **Trend strip** (above the candles) — a multi-factor vote that "
        "labels the last bar ▲ Bull, ▼ Bear, or — Mixed. That same label "
        "stamps the Clean Setup column on watchlist, bull list, and scanner "
        "tables.\n"
        "2. **Painted overlay** — EMA 50, EMA 200, a pivot channel, dashed "
        "target rays, and pattern tags when a setup confirms.\n\n"
        "The vote does **not** wait for a pattern tag. A name can read ▲ Bull "
        "with no flag on the screen. Pattern tags are extras that passed a "
        "gate on the last 90 bars."
    )

    _light = _look_name() == "Fortune"
    cell = ("flex:1;min-width:92px;padding:8px 12px;border-radius:10px;"
            + ("background:#FFFCF6;border:1px solid #E3D5BE;"
               if _light else
               "background:rgba(8,19,37,0.72);border:1px solid rgba(255,255,255,0.08);"))
    lab = ("font-size:11px;letter-spacing:1px;text-transform:uppercase;"
           f"color:{'#5C5346' if _light else '#9aa8bd'};margin-bottom:4px")
    val = "font-size:18px;font-weight:700;font-family:JetBrains Mono,monospace"
    ink = "#5C3A1A" if _light else "#EAF2FF"
    st.markdown("#### The three readout chips")
    st.markdown(
        f"<div style='display:flex;gap:10px;margin:4px 0 10px;flex-wrap:wrap'>"
        f"<div style='{cell}'><div style='{lab}'>Trend</div>"
        f"<div style='{val};color:{_CS_BULL}'>▲  Bull · 8–3</div></div>"
        f"<div style='{cell}'><div style='{lab}'>Active</div>"
        f"<div style='{val};color:{ink}'>2 targets</div></div>"
        f"<div style='{cell}'><div style='{lab}'>RSI</div>"
        f"<div style='{val};color:{ink}'>52.4</div></div>"
        f"</div>",
        unsafe_allow_html=True)
    st.markdown(
        "- **Trend** — last-bar vote. The `8–3` tally is how many factors "
        "voted bull vs bear.\n"
        "- **Active** — live dashed target rays still on the chart. A target "
        "dies when price hits it or when it is older than 150 bars. New "
        "targets extend 40 bars from the signal.\n"
        "- **RSI** — 14-period Wilder RSI of close. Teal under 35 (oversold, "
        "bull reversal gate), red over 65 (overbought, bear reversal gate), "
        "white in between."
    )

    st.markdown("#### Lines on the candles")
    b1, b2 = st.columns(2)
    with b1:
        _fig_show(_cs_help_overlay_fig("bull"), width="stretch",
                        config={"displayModeBar": False},
                        key="cs_help_bull_fig")
    with b2:
        _fig_show(_cs_help_overlay_fig("bear"), width="stretch",
                        config={"displayModeBar": False},
                        key="cs_help_bear_fig")
    st.caption("Schematic candles vs a short EMA (labeled EMA 50) and a longer "
               "EMA (labeled EMA 200). Live charts use 50- and 200-bar spans. "
               "Grey lines are the pivot channel; the dashed ray is a measured "
               "target with a price tag.")
    st.markdown(
        "| Marker | What it is | How to read it |\n"
        "|---|---|---|\n"
        "| **EMA 50** (thick) | 50-bar exponential average of close | "
        "Teal while close is above it, red while close is below. |\n"
        "| **EMA 200** (thin) | 200-bar exponential average of close | "
        "Teal while EMA 50 is above it (golden stack), red while EMA 50 "
        "is below (death stack). |\n"
        "| **Channel** (grey) | Line through the last two confirmed pivot "
        "highs, and through the last two pivot lows | Pivots use a 12-bar "
        "left/right window — a high must be the highest of 12 bars on each "
        "side before it confirms. |\n"
        "| **Dashed ray + price tag** | Measured target from a pattern | "
        "Teal up, red down. Tag is the target price. |\n"
        "| **Named pill** | Pattern that passed its gate | Teal pill under "
        "the bar for bull, red pill above the bar for bear. |"
    )

    st.markdown("#### How ▲ Bull / ▼ Bear / — Mixed is decided")
    st.markdown(
        "Each factor votes **+1 bull**, **−1 bear**, or **0**. The score is "
        "the sum. A trend needs a minimum absolute score that shrinks when "
        "ADX is strong: **4** in a quiet tape (3 if there is no high/low), "
        "**3** when ADX ≥ 25, **2** when ADX ≥ 35. Score at or above that "
        "floor is Bull; at or below the negative floor is Bear; otherwise "
        "Mixed — unless a pullback override fires (core factors still agree) "
        "or linreg + structure + Aroon all point the same way."
    )
    _vote_ex = [
        ("EMA slow", 1), ("EMA fast", 1), ("MACD", 1), ("ROC", 1),
        ("Linreg", 1), ("Donchian", 1), ("Structure", 1), ("Aroon", 1),
        ("DI", -1), ("Supertrend", 1), ("PSAR", 0), ("Ichimoku", -1),
        ("OBV", -1),
    ]
    bits = []
    for name, v in _vote_ex:
        if v > 0:
            bg, fg, mark = _lk_hex_rgba(_CS_BULL, 0.9), "#fff", "+1"
        elif v < 0:
            bg, fg, mark = _lk_hex_rgba(_CS_BEAR, 0.9), "#fff", "−1"
        else:
            bg, fg, mark = "#1d2b40", "#9aa8bd", "0"
        bits.append(
            f"<div style='display:inline-flex;align-items:center;gap:6px;"
            f"background:{bg};color:{fg};border-radius:8px;padding:4px 8px;"
            f"margin:0 6px 6px 0;font-size:12px;font-family:JetBrains Mono,"
            f"monospace'><span>{name}</span>"
            f"<strong>{mark}</strong></div>")
    st.markdown(
        "<div style='margin:4px 0 10px'>"
        "<div style='font-size:11px;letter-spacing:1px;text-transform:uppercase;"
        "color:#9aa8bd;margin-bottom:6px'>Example vote board · 9–3 · ▲ Bull"
        "</div>" + "".join(bits) + "</div>",
        unsafe_allow_html=True)
    st.caption("Teal +1, red −1, grey 0 (no vote). This board is a teaching "
               "example — live names recompute on the last bar.")
    st.markdown(
        "| Vote | Bull when | Bear when |\n"
        "|---|---|---|\n"
        "| **EMA slow** | EMA 50 > EMA 200 and close > EMA 50 | "
        "EMA 50 < EMA 200 and close < EMA 50 |\n"
        "| **EMA fast** | EMA 20 > EMA 50 and close > EMA 20 | "
        "EMA 20 < EMA 50 and close < EMA 20 |\n"
        "| **MACD** | MACD (12/26) above its 9-bar signal | MACD below signal |\n"
        "| **ROC** | Close is more than 3% above the close 21 bars ago | "
        "More than 3% below |\n"
        "| **Linreg** | 40-bar log-price slope up, R² ≥ 0.22 | Slope down, "
        "same R² floor |\n"
        "| **Donchian** | Close in the top 30% of the 20-bar high-low range | "
        "Bottom 30% |\n"
        "| **Structure** | 20-bar high and low both above the prior 20 bars "
        "(higher high + higher low) | Lower high + lower low |\n"
        "| **Aroon** | 25-bar Aroon Up ≥ 70 and greater than Aroon Down | "
        "Aroon Down ≥ 70 and greater than Up |\n"
        "| **DI** (needs OHLC) | ADX ≥ 12 and +DI > −DI | ADX ≥ 12 and −DI > +DI |\n"
        "| **Supertrend** (needs OHLC) | Close above Supertrend (10, 3×ATR) | "
        "Close below it |\n"
        "| **PSAR** (needs OHLC) | Midpoint of the bar above Parabolic SAR | "
        "Below SAR |\n"
        "| **Ichimoku** (needs OHLC) | Close above the cloud and Tenkan > Kijun | "
        "Close below the cloud and Tenkan < Kijun |\n"
        "| **OBV** (needs volume) | 40-bar OBV slope up, same R² gate as linreg | "
        "Slope down |"
    )

    st.markdown("#### When a pattern tag is allowed to print")
    _md_html(
        "<p style='color:#EAF2FF;font-size:15px;line-height:1.55'>"
        "Continuation tags need all of: last close ≥ &#36;5, 20-bar "
        "average volume ≥ 250,000, <strong>this bar's volume above that "
        "average</strong>, RSI between <strong>40 and 60</strong>, and the "
        "early EMA stack agreeing (EMA 50 vs 200, or EMA 20 vs 50, with close "
        "on the trend side of EMA 50). Reversal tags drop the "
        "volume-vs-average and RSI-midband tests and instead want RSI "
        "<strong>under 35</strong> (bull) or <strong>over 65</strong> (bear). "
        "Golden/Death Cross only need the &#36;5 / volume floor. Pattern hunt "
        "runs on the <strong>last 90 bars</strong>; pivot patterns fire when "
        "a new 12-bar pivot confirms.</p>"
    )

    st.markdown("#### Bull markers")
    st.caption("Teal pills sit under the signal bar. Target is the dashed teal ray.")
    _bull = [
        ("Hammer",
         "Reversal. Long lower wick at least 2× the body, tiny upper wick, "
         "closes up, RSI under 35. Target = close + 1.5× the bar's range.",
         [(8, 8.4, 6.2, 6.6), (7.2, 7.5, 5.4, 6.0), (6.1, 7.0, 3.2, 6.8)]),
        ("Bull Engulf",
         "This up bar opens at or below the prior close and closes at or "
         "above the prior open, body larger than the prior body. Continuation "
         "or reversal gate. Target = close + 2× this body.",
         [(7.4, 7.8, 5.8, 6.1), (6.0, 8.4, 5.7, 8.1)]),
        ("3 Soldiers",
         "Three up closes in a row, each close higher, continuation gate. "
         "Target = close + (this close − close two bars ago).",
         [(5.0, 6.2, 4.8, 6.0), (6.0, 7.2, 5.8, 7.0), (7.0, 8.3, 6.8, 8.1)]),
        ("Morning Star",
         "Down bar, tiny middle body (≤ 40% of the first body), then an up "
         "bar that closes above the first bar's midpoint. Reversal gate. "
         "Target = close + first bar's body.",
         [(8.4, 8.6, 6.2, 6.4), (6.3, 6.6, 5.9, 6.2), (6.4, 8.3, 6.2, 8.0)]),
        ("20d Breakout",
         "Close above the prior 20-bar high, continuation gate. Target = "
         "close + that 20-bar range.",
         [(5.2, 6.4, 5.0, 6.1), (6.0, 6.6, 5.7, 6.4), (6.5, 8.2, 6.4, 8.0)]),
        ("Golden Cross",
         "EMA 50 crosses up through EMA 200. Only the liquidity floor. No "
         "target ray — it marks the stack flip.",
         [(5.4, 6.0, 5.2, 5.8), (5.9, 6.8, 5.7, 6.6), (6.6, 7.8, 6.4, 7.6)]),
        ("Spring",
         "Low undercuts the last pivot low, then the bar closes back above "
         "that pivot. Reversal gate. Target = close + 2× (close − low).",
         [(5.8, 6.6, 5.5, 6.3), (6.2, 6.8, 4.2, 6.4)]),
        ("Bull Flag",
         "Pole 6–20% up into a pivot high, then a pullback under 5% that "
         "confirms after the high. Continuation gate. Target ≈ 90% of the "
         "pole projected from the flag high.",
         [(4.8, 5.2, 4.6, 5.0), (5.2, 7.4, 5.1, 7.2), (7.0, 7.3, 6.6, 6.8)]),
        ("Cup & Handle",
         "Left and right rims within 2%, cup 12–33% deep, handle shallower "
         "than 8% and above the cup. Continuation gate. Target = rim + cup depth.",
         [(7.6, 7.8, 7.4, 7.7), (6.2, 7.5, 5.4, 6.0), (7.5, 7.8, 7.0, 7.6)]),
        ("Asc Triangle",
         "Three pivot highs within 1% (flat cap) and rising pivot lows. "
         "Continuation gate. Target = cap + (cap − oldest low).",
         [(5.0, 7.4, 4.8, 6.8), (5.6, 7.5, 5.4, 7.0), (6.2, 7.5, 6.0, 7.4)]),
        ("Inv H&S",
         "Three pivot lows: head at least 2% under both shoulders, shoulders "
         "within 3%. Continuation gate. Target = neckline + (neckline − head).",
         [(6.4, 7.2, 6.2, 7.0), (5.2, 7.0, 4.6, 6.4), (6.5, 7.4, 6.3, 7.2)]),
        ("Falling Wedge",
         "Pivot highs and lows both drop, but lows drop faster (compressing "
         "down). Continuation gate. Target projects up from the last low.",
         [(8.2, 8.4, 6.8, 7.2), (7.6, 7.8, 6.0, 6.4), (7.0, 7.2, 5.6, 6.6)]),
        ("Rounding Bottom",
         "Three pivot lows, middle the deepest (at least 4% under the wings), "
         "right wing back within 3% of the left. Continuation gate. Target = "
         "neckline + (neckline − trough).",
         [(7.0, 7.4, 6.6, 7.1), (5.4, 6.8, 5.0, 5.8), (6.9, 7.5, 6.6, 7.3)]),
        ("Higher Lows",
         "Three pivot lows, each at least 2% above the one before. "
         "Continuation gate. Target = last pivot high + (last low − first low).",
         [(5.0, 6.4, 4.8, 6.0), (5.6, 7.0, 5.4, 6.8), (6.4, 7.6, 6.2, 7.4)]),
        ("Double Bottom",
         "Two pivot lows within 1.5%, second not under the first by much. "
         "Continuation gate. Target = neckline + (neckline − the lower low).",
         [(5.2, 7.0, 5.0, 6.6), (6.8, 7.4, 5.1, 6.8)]),
        ("Pennant",
         "A 6–25% pole, then highs dropping and lows rising (both sides "
         "compress). Continuation gate. Target ≈ 70% of the pole.",
         [(5.0, 5.4, 4.8, 5.2), (5.4, 7.8, 5.3, 7.6), (7.2, 7.5, 6.8, 7.1)]),
        ("Asc Channel",
         "Three rising pivot highs and three rising pivot lows. Continuation "
         "gate. Target = last high + channel width.",
         [(5.0, 6.2, 4.8, 6.0), (5.8, 7.0, 5.6, 6.8), (6.6, 7.8, 6.4, 7.6)]),
        ("Rectangle",
         "Last three pivot highs within 1.2%, last three lows within 1.2%, "
         "and at least 3% of room between the bands. Prints bull if the "
         "continuation gate is on. Target = top of the box + box height.",
         [(6.8, 7.6, 5.4, 7.4), (7.2, 7.5, 5.5, 5.7), (5.6, 7.6, 5.4, 7.3)]),
    ]
    cols = st.columns(2)
    for i, (title, body, bars) in enumerate(_bull):
        with cols[i % 2]:
            _cs_help_pattern_card(title, body, bars, bull=True)

    st.markdown("#### Bear markers")
    st.caption("Red pills sit above the signal bar. Target is the dashed red ray.")
    _bear = [
        ("Shooting Star",
         "Reversal. Long upper wick at least 2× the body, tiny lower wick, "
         "closes down, RSI over 65. Target = close − 1.5× the bar's range.",
         [(6.2, 7.8, 6.0, 7.4), (7.2, 9.6, 7.0, 7.4)]),
        ("Bear Engulf",
         "This down bar opens at or above the prior close and closes at or "
         "below the prior open, body larger than the prior body. Target = "
         "close − 2× this body.",
         [(6.0, 8.2, 5.8, 8.0), (8.1, 8.3, 5.6, 5.8)]),
        ("3 Crows",
         "Three down closes in a row, each close lower, continuation gate. "
         "Target = close − (close two bars ago − this close).",
         [(8.2, 8.4, 7.0, 7.2), (7.2, 7.4, 6.0, 6.2), (6.2, 6.4, 5.0, 5.2)]),
        ("Evening Star",
         "Up bar, tiny middle body, then a down bar that closes below the "
         "first bar's midpoint. Reversal gate. Target = close − first body.",
         [(5.4, 7.6, 5.2, 7.4), (7.3, 7.6, 7.0, 7.2), (7.2, 7.4, 5.4, 5.6)]),
        ("20d Breakdown",
         "Close under the prior 20-bar low, continuation gate. Target = "
         "close − that 20-bar range.",
         [(7.4, 7.8, 6.6, 6.8), (6.8, 7.0, 6.2, 6.4), (6.3, 6.4, 5.0, 5.2)]),
        ("Death Cross",
         "EMA 50 crosses down through EMA 200. Liquidity floor only. No "
         "target ray.",
         [(7.6, 7.8, 6.8, 7.0), (7.0, 7.2, 6.2, 6.4), (6.4, 6.6, 5.4, 5.6)]),
        ("Upthrust",
         "High pokes above the last pivot high, then the bar closes back "
         "under that pivot. Reversal gate. Target = close − 2× (high − close).",
         [(6.4, 7.2, 6.2, 6.8), (6.6, 8.6, 6.4, 6.5)]),
        ("Bear Flag",
         "Pole 6–20% down into a pivot low, then a rally under 5%. "
         "Continuation gate. Target ≈ 90% of the pole projected down.",
         [(8.4, 8.6, 8.0, 8.2), (8.2, 8.3, 6.0, 6.2), (6.3, 6.8, 6.1, 6.6)]),
        ("Desc Triangle",
         "Three pivot lows within 1% (flat floor) and falling pivot highs. "
         "Continuation gate. Target = floor − (oldest high − floor).",
         [(7.6, 8.4, 5.6, 6.0), (7.0, 7.8, 5.6, 5.8), (6.4, 7.2, 5.6, 5.7)]),
        ("H&S Top",
         "Three pivot highs: head at least 2% over both shoulders, shoulders "
         "within 3%. Continuation gate. Target = neckline − (head − neckline).",
         [(7.0, 7.8, 6.6, 7.4), (7.2, 9.0, 7.0, 8.4), (6.8, 7.7, 6.5, 7.2)]),
        ("Rising Wedge",
         "Pivot highs and lows both rise, but lows rise faster (compressing "
         "up). Continuation gate. Target projects down from the last high.",
         [(5.4, 6.6, 5.2, 6.2), (6.0, 7.2, 5.8, 6.8), (6.6, 7.6, 6.4, 6.6)]),
        ("Sym Triangle",
         "Falling pivot highs and rising pivot lows. Pine only prints this "
         "on the bear gate. Target = last low − the first triangle's height.",
         [(8.2, 8.4, 5.4, 5.8), (7.6, 7.8, 5.8, 6.2), (7.0, 7.2, 6.2, 6.4)]),
        ("Lower Highs",
         "Three pivot highs, each at least 2% under the one before. "
         "Continuation gate. Target = last pivot low − (first high − last high).",
         [(8.4, 8.6, 7.2, 7.4), (7.6, 7.8, 6.4, 6.6), (6.8, 7.0, 5.6, 5.8)]),
        ("Double Top",
         "Two pivot highs within 1.5%, second not over the first by much. "
         "Continuation gate. Target = neckline − (the higher high − neckline).",
         [(6.4, 8.2, 6.2, 8.0), (6.6, 8.15, 6.4, 6.8)]),
        ("Rounding Top",
         "Three pivot highs, middle the tallest (at least 4% over the wings), "
         "right wing back within 3% of the left. Continuation gate. Target = "
         "neckline − (peak − neckline).",
         [(6.6, 7.4, 6.4, 7.2), (7.0, 8.8, 6.8, 8.4), (6.6, 7.5, 6.4, 7.0)]),
        ("Desc Channel",
         "Three falling pivot highs and three falling pivot lows. "
         "Continuation gate. Target = last low − channel width.",
         [(8.0, 8.2, 7.0, 7.2), (7.2, 7.4, 6.2, 6.4), (6.4, 6.6, 5.4, 5.6)]),
        ("Rectangle",
         "Same box as the bull rectangle; prints bear if the bear "
         "continuation gate is on. Target = bottom of the box − box height.",
         [(6.8, 7.6, 5.4, 5.6), (5.6, 7.5, 5.5, 7.3), (7.2, 7.6, 5.4, 5.6)]),
    ]
    cols = st.columns(2)
    for i, (title, body, bars) in enumerate(_bear):
        with cols[i % 2]:
            _cs_help_pattern_card(title, body, bars, bull=False)

    st.caption("Research overlay, not a signal to buy or sell. Pattern tags "
               "can cluster; the trend vote is the one that stamps lists.")


def _render_scan_hub_help():
    _hub_title("❓ Help", "#F4F8FF")
    st.caption("A short map of Scan Hub: what each scanner is for, what a "
               "macro lens does, what Clean Setup paints on a chart, "
               "what the catalyst icons mean, and a guide to stock-market lingo.")
    if st.session_state.get("hub_help_sec") == "Catalysts":
        st.session_state["hub_help_sec"] = "Catalysts and Filters"
    sec = st.radio(
        "Jump to",
        ["Scanners", "Clean Setup", "Apex Flow", "POC Future", "Lenses",
         "Catalysts and Filters", "ShakeOut", "Lingo"],
        horizontal=True, key="hub_help_sec")

    if sec == "Lingo":
        _hub_sec("Lingo", "#7FD4FF", "stock-market words, slang, and shorthand")
        try:
            _load_local_mod("lingo").render_lingo(_look_name())
        except Exception as _lge:
            log_exc("lingo", _lge)
            st.error(f"Lingo failed to load: {_lge}")
        return

    if sec == "Clean Setup":
        _render_clean_setup_help()
        return

    if sec == "Scanners":
        _hub_sec("Scanners", "#7FD4FF", "what each tab hunts")
        st.caption("Each tab hunts a different setup. Tap a row on any list "
                   "to open the chart and company profile under it.")
        _help_card(
            "🏆 TOP20",
            "Ranks the whole nightly dump — about 5,700 names.",
            "Four engines, one list. Cascade Score mixes technicals, quality, "
            "and cascade-wave tailwind. Best Odds ranks analog bounce chances. "
            "Felix is the balance-sheet checklist. Macro-only ranks scenario fit "
            "with no flow. A macro lens can re-order any of them, including Felix, "
            "toward that regime's winning sectors. The Felix score itself stays "
            "the quality checklist.",
            "You want a cross-market shortlist, not a single pattern.",
            color="#FFD15C")
        _help_card(
            "⚡ Apex Flow",
            "The same 0–100 conviction score as the TradingView APEX script.",
            "Scores risk, range position, value-area structure, trend regime, "
            "and trend quality. It ranks setups that are less likely to blow "
            "up — not the names with the biggest expected gain. Daily bars "
            "are the validated timeframe. A macro lens re-orders the list; "
            "it does not change the APEX score.",
            "You already trade APEX on the chart and want the same gate on the dump.",
            color="#7FD4FF")
        _help_card(
            "🎯 POC Future",
            "Long-only spring from a defined range.",
            "Looks for a tight accumulation range, a wick that hunts stops "
            "beyond it, then a close back through the volume-profile POC. "
            "You can watch a coil before it sweeps, or catch the reclaim "
            "after. Shorts failed every test, so this scanner does not list them.",
            "You want a spring from a defined range, not a trend chase.",
            color="#6EE7B7")
        _help_card(
            "🌩 ShakeOut",
            "Washout coils sitting on range lows.",
            "Finds names that already sold off a bit, sit in the lower part "
            "of the 63-day range, with RSI washed out and volatility "
            "compressed — a coil after the shake, not strength. Macro lens "
            "and Recommend sit on this tab. Hot-sector filters are optional "
            "in Advanced.",
            "You want mean-reversion candidates, not breakouts.",
            color="#FF8FA3")
        _help_card(
            "💼 Insider Buying",
            "Latest large Form 4 purchases (officers, 10% holders, mega-funds) "
            "plus Senate and House STOCK Act buys.",
            "The mixed list ranks tickers by how recently the filing hit, then "
            "by dollars, with a boost for Trump, a senator, or a name-brand "
            "institution. Turn on Government officials only to list every "
            "Senate, House, and Trump purchase in the window — official, "
            "chamber, party, state, amount range, trade date, delay, and the "
            "periodic-report PDF. Names that are not in the nightly dump stay "
            "on that list. Tap a row with a ticker for the chart and company "
            "profile. Health/Piotroski and Clean Setup stamp onto listed names "
            "the same way the other scanners do.",
            "You want to see where officials and other big names just bought, "
            "not a technical setup.",
            color="#67E8F9")
        _help_card(
            "🏆 Insider Winners",
            "Who actually made money after they bought.",
            "Each purchase is a win when the close is higher after 20, 60, "
            "120, or 250 trading sessions. The list ranks people, not tickers: "
            "win rate, wins, losses, average gain, and a rough dollar profit. "
            "Company insiders are the last year of large Form 4 buys. Congress "
            "uses the STOCK Act history. Buys that are not old enough yet stay "
            "open and do not change the rate. Tap a row to open that person's "
            "best scored buy.",
            "You want the buyers with a record, not the newest filing.",
            color="#9AF7C4")
        _help_card(
            "📊 Hybrid Screener",
            "The dump filter suite with named presets.",
            "Same metrics as the standalone hybrid screener: ROIC, owner-earnings "
            "yield, Piotroski, volume, range position, and more. Presets jump "
            "you to 3 Magic Rules (pricing power, hard-to-copy moat, not a "
            "mountain of debt), Clean Setup, Felix quality, short-squeeze, "
            "range-low, volume, breakout, insider, recent IPO, or Best EPS "
            "(highest dump forward EPS, with POC and ToPOC%). Toggle "
            "factors and weights in menu 3, including the 50-day MA filter. "
            "Tap a row to open the same chart, cards, and company profile "
            "the other scanners use.",
            "You want to build or reuse a fundamental + tape checklist.",
            color="#F0A6FF",
            pop="Most advanced stock screener")
        _help_card(
            "🔥 Ignition Scanner",
            "Live names in the money zone.",
            "A live scan (not dump-only) for ignition fuel: relative volume, "
            "velocity, VWAP, and live news catalysts. Hit Scan — nothing "
            "fetches until then. Watchlist source can be a sector preset, "
            "your Stock Lookup watchlist, the whole dump, or any list another "
            "scanner just generated. Its catalyst pills are the live news set; "
            "the dump signed tags live on the other scanners.",
            "You want what is moving right now, not yesterday's close.",
            color="#C8F542")
        _help_card(
            "🔎 Key Word Search",
            "Search company names and business summaries.",
            "Type a word or phrase (lithium, REIT, rare earth). The dump is "
            "searched case-insensitive, then filtered by price. Tap a row "
            "for the full lookup under the list.",
            "You have a theme and need names that actually mention it.",
            color="#C5D4FF")
        _help_card(
            "🇺🇸 Trump Effect",
            "What the speeches keep saying — then the names that match.",
            "Reads live White House remarks (GovInfo as archive). Flags "
            "market-signal words (tariffs, oil, chips…) and repeated topics. "
            "Tap a word to search the dump for companies that mention it.",
            "You want policy-talk mapped onto tickers, not a technical scan.",
            color="#2DD4BF")
        _help_card(
            "🗳️ Elections",
            "Names that outperformed in US election windows on the dump.",
            "Scores the nightly tape around midterms and presidential votes: "
            "pre-vote 63/21-day stretches, Aug/Sep/Oct slices, and weekly "
            "excess vs the liquid universe. Each window is paired with the "
            "same calendar stretch in the prior off-year so a name that "
            "always rips in the fall does not look like an election winner. "
            "The list you scan is those metrics plus a last-21-session overlay. "
            "This dump starts mid-2025, so the live cycle is the 2026 midterm "
            "(Nov 3). Longer history lights up older cycles automatically.",
            "You want names that have historically worked into a US vote, "
            "not a generic momentum screen.",
            color="#FF9B6A")
        _help_card(
            "💎 Undervalued",
            "Names the nightly dump prices under next year's earnings.",
            "Value is a 0–100 scale. Most of it is the earnings yield: "
            "forward EPS divided by the last close, ranked inside the sector. "
            "Cash yield, price/book, price/sales, the analyst target, "
            "Piotroski, ROIC, and how far the price sits under the 52-week "
            "high fill in the rest. A growing business and a normal dividend "
            "nudge the score up. Heavy debt and falling cash flow nudge it "
            "down. Catalysts move the score a few points and stay on the row "
            "as tags. The list is the highest Value names.",
            "You want a good business the price has not caught up with yet.",
            color="#3fbf7f")
        return

    if sec == "Apex Flow":
        _hub_sec("⚡ How APEX FLOW scores a stock", "#7FD4FF",
                 "the 0–100 gate used on the Apex tab")
        st.markdown(
            "**The score, 0-100** — identical to the TradingView indicator:\n\n"
            "| Component | Max | What earns it |\n|---|---|---|\n"
            "| Risk gate | 35 | 20-bar realized volatility. CALM = full 35. |\n"
            "| Range position | 25 | Scaled by position in the 20-bar range — at the lows earns most. |\n"
            "| Value-area structure | 15 | Below the 50-bar volume profile's value area = 15, inside = 10, above = 3. |\n"
            "| Regime | 15 | 5-factor trend tally (price vs 20/50/200 MA, MA stack). |\n"
            "| Trend quality | 10 | Price above the structural MA. |\n\n"
            "**Then two filters:** CALM volatility only, and relative strength within "
            "±3% of SPY over 20 bars.\n\n"
            "**What the evidence actually supports.** On daily bars, across 984 "
            "held-out tickers, win rate rose monotonically with the score (43% in the "
            "lowest band to 67% in the highest) and the chance of a >10% loss fell "
            "from ~23% to ~4%. The gate configuration scored 60.2% wins vs a 50.7% "
            "baseline.\n\n"
            "**What it does NOT do** — reliably raise your *average* return. Ex-crash "
            "the gate averaged +0.274% versus a +0.249% baseline, which is noise. "
            "This ranks setups by how unlikely they are to blow up on you, not by how "
            "far they'll run.\n\n"
            "**Liquidity guard.** The CALM gate rewards low volatility, which a stock "
            "that barely trades satisfies trivially — early testing filled the top of "
            "the list with dead microcaps printing 0.2% daily vol. Names below a "
            "volatility floor, or with gappy history, are dropped before ranking.\n\n"
            "**Sector skew, worth knowing.** Because the gate selects the quietest "
            "names, roughly a third of qualifiers are Financial Services. That's the "
            "filter working as designed, but it means the list is less diversified "
            "than it looks — size accordingly.\n\n"
            "Research tool. Probability tilts, not prophecy. Not investment advice.")
        return

    if sec == "POC Future":
        _hub_sec("🎯 What this is, and what the testing actually showed",
                 "#6EE7B7", "Point of Control — the long-only spring")
        st.markdown(
            "**The three acts**\n"
            "1. **Accumulation** — price coils. The whole high-low range over "
            "the lookback is no wider than a set number of ATRs.\n"
            "2. **Manipulation** — price sweeps *below* the range, taking the "
            "stops resting under it, then fails to hold down there.\n"
            "3. **Distribution** — price closes back inside and reclaims the "
            "**POC** (Point of Control), the price where the coil did most of "
            "its volume. That reclaim is the entry; stop goes below the sweep; "
            "target is the far side of the range.\n\n"
            "**What your backtest found** (carried over from the script)\n"
            "- Long, POC reclaim, accumulation length 15: **1,175 trades, "
            "77.8% hit, +0.178R, PF 1.83** — positive in 10 of 10 months, "
            "both ticker halves, both date halves, and 21 of 21 parameter "
            "combinations.\n"
            "- **Shorts lost money in every configuration tested** (−0.08R to "
            "−0.26R), so this scanner is long-only.\n"
            "- Fills were modelled at the **next bar's open** with a 10bp "
            "round trip. Filling at the signal bar's close flattered it from "
            "−0.057R to +0.147R — the difference between an edge and reading "
            "the future.\n"
            "- The **84% re-entry rule did not reproduce**: second entries came "
            "in at 25–31% across every window tested, never near 84%.\n\n"
            "**Honest limits.** The sample is ~11 months of one regime, and the "
            "September-2026 replication covers the same window shifted a day — "
            "a replication, not an out-of-sample test. Daily bars only; the "
            "method is usually traded intraday and that is untested here. The "
            "low R:R is by design: these win on hit rate, not payoff.")
        return

    if sec == "Lenses":
        _hub_sec("Macro lenses", "#F0A6FF", "a tilt on top of a ranking")
        st.caption("A lens is a sector + industry tilt laid on top of a ranking. It "
                   "re-orders names that already passed the scanner. Auto shrinks "
                   "the book when the trigger fired but the lead sector is not "
                   "confirming. It does not change quality scores, analog odds, "
                   "or APEX gates.")
        _md_html(
            f"<div style='display:grid;grid-template-columns:1fr 1fr;gap:10px;"
            f"margin:0 0 14px'>"
            f"<div style='background:{_fq_bg()};color:{_fq_ink()};border:1px solid {_fq_line2()};"
            f"border-left:5px solid #7FD4FF;border-radius:10px;padding:10px 12px'>"
            f"<div style='font-weight:800;color:#7FD4FF'>🚫 Off</div>"
            f"<div style='color:{_fq_muted()};font-size:13px;margin-top:4px'>"
            f"No sector tilt. Pure scanner score.</div></div>"
            f"<div style='background:{_fq_bg()};color:{_fq_ink()};border:1px solid {_fq_line2()};"
            f"border-left:5px solid #F0A6FF;border-radius:10px;padding:10px 12px'>"
            f"<div style='font-weight:800;color:#F0A6FF'>📡 Auto</div>"
            f"<div style='color:{_fq_muted()};font-size:13px;margin-top:4px'>"
            f"Uses the regime the app detects live from oil, dollar, VIX, "
            f"and the pressure gauge.</div></div></div>"
        )
        st.caption("Pick a named lens as a what-if. The playbooks, the live "
                   "call, and the sector grid are below.")
        _render_lenses_page()
        return

    if sec == "ShakeOut":
        _hub_sec("🌩 ShakeOut", "#C8F542",
                 "how this scanner was chosen — 40 methods, IS / OOS split")
        st.caption(
            "This section belongs to the ShakeOut scanner. It is the back-test "
            "that picked the washout-coil stack over the other 39 methods."
        )
        if _SW_ERR is not None or _sw is None:
            st.error(f"ShakeOut help failed to load: {_SW_ERR}")
        else:
            _sw._render_backtest(_sw._backtest())
        return

    _hub_sec("Catalysts and Filters", "#A78BFA", "signed tags that re-rank the list")
    st.caption("Turn on Add Catalysts on a scanner to tag the list and rank "
               "by net score — not by how many tags a name has. Positive "
               "scores float up; negative scores sink. Tape flags are read "
               "from the dump; M&A, FDA, DEAL, LEGAL, and OFFERING come "
               "from headlines on the listed names. Stock Lookup runs a "
               "deeper search (calendar, upgrades, insiders, more news) and "
               "still splits every hit ▲ Up vs ▼ Down.")
    st.markdown("#### 3 Magic Rules")
    st.caption("The switch next to Catalysts keeps companies that pass the "
               "three questions: can it raise prices without losing customers, "
               "does it own something hard to copy, and does it NOT owe a "
               "mountain of debt. Same dump test as the Hybrid 3 Magic Rules "
               "preset. Hybrid itself still uses the preset button, not this switch.")
    st.markdown("#### SAFE FROM AI")
    st.caption("The switch next to Catalysts hides companies that sell a "
               "service AI is replacing: IT outsourcing and consulting, call "
               "centers, staffing, ad agencies, bookkeeping and tax prep, "
               "translation, content and SEO shops, tutoring, and travel "
               "agencies. Software vendors and physical businesses stay.")
    st.markdown("#### Shortages")
    st.caption(getattr(ce, "SHORTAGE_HELP",
                       "The switch next to Catalysts keeps companies in a scarce market."))
    meanings = {
        "washout":  "New 63-day low. In this sample, washed-out names bounced.",
        "earn_up":  "Dump earnings growth at least 25%.",
        "breakout": "Close at a fresh 63-day high.",
        "buyout":   "Merger, takeover, or sale-process news.",
        "fda":      "Trial, approval, or FDA news (healthcare names).",
        "deal":     "Partnership, contract, or joint-venture news.",
        "selloff":  "2.5× volume and a 4%+ down day. Pressure usually continues.",
        "gap_up":   "Opened 3%+ through the prior close. The chase often fades.",
        "offering": "Share sale / dilution in the news.",
        "legal":    "Lawsuit, settlement, or investigation headlines.",
        "squeeze":  "Short interest ≥ 15% while price is already up — crowded.",
        "bimodal":  "FDA, legal, M&A, or earnings overlapping. Shown, score 0.",
    }
    metrics = getattr(ce, "CATALYST_METRICS", {}) or {}
    up = [(k, m) for k, m in metrics.items() if m.get("side") == "up"]
    down = [(k, m) for k, m in metrics.items() if m.get("side") == "down"]
    both = [(k, m) for k, m in metrics.items() if m.get("side") == "both"]
    c1, c2 = st.columns(2)
    with c1:
        st.markdown("**Up — historically helped the next move**")
        for k, m in up:
            _help_key_row(m.get("icon", ""), m.get("label", k),
                          m.get("value", 0), meanings.get(k, ""), "up")
    with c2:
        st.markdown("**Down — historically hurt the next move**")
        for k, m in down:
            _help_key_row(m.get("icon", ""), m.get("label", k),
                          m.get("value", 0), meanings.get(k, ""), "down")
    if both:
        st.markdown("**Shown, not scored**")
        for k, m in both:
            _help_key_row(m.get("icon", ""), m.get("label", k),
                          m.get("value", 0), meanings.get(k, ""), "both")
    st.caption("Ignition Scanner uses its own live news pills. The signed "
               "set above is what the other Scan Hub lists add when the "
               "Catalysts toggle is on.")


def _gauge():
    """Pressure gauge on demand — not on every first paint."""
    try:
        g = _pressure().get("gauge")
    except Exception as e:
        log_exc("pressure_system", e)
        g = None
    st.session_state["_gauge_cache"] = g
    return g


def _require_closes():
    """Load node history or stop with a retry control."""
    global closes, asof
    try:
        c = _history()
    except Exception as e:
        log_exc("fetch_history", e)
        st.error(f"Could not load market history: {e}")
        if st.button("🔄 Retry download", type="primary", key="hist_retry_err"):
            _drop_run_memo()
            _clear_history_caches()
            st.rerun()
        st.stop()
    if c is None or c.empty or c.dropna(how="all").empty:
        st.error("📡 Market data feed returned nothing — Yahoo is likely rate-limiting "
                 "this deployment right now. This is normally temporary: hit retry in a "
                 "minute or two and the download is cached once it succeeds.")
        if st.button("🔄 Retry download", type="primary", key="hist_retry_empty"):
            _drop_run_memo()
            _clear_history_caches()
            st.rerun()
        st.caption("The Cascade Map needs this node history. Dump scanners "
                   "(Scan Hub) and Stock Lookup can still run from the nightly dump "
                   "and Alpaca. Use **Macro Sim** — it runs in the browser.")
        st.stop()
    closes, asof = c, str(c.index[-1].date())
    return closes, asof


def _try_closes():
    """Best-effort history for sections that can run without it."""
    global closes, asof
    try:
        c = _history()
        if c is not None and not c.empty and not c.dropna(how="all").empty:
            closes, asof = c, str(c.index[-1].date())
    except Exception as e:
        log_exc("try_closes", e)
    return closes, asof


_MAIN_ALL = ["Scan Hub", "Stock Lookup", "Bull List", "Dividend Calender", "Crypto Copycat",
             "Macro Sim", "Cascade Map", "Nerd Hub", "Help"]
_HUB_ALL = ["TOP20", "Apex Flow", "POC Future", "ShakeOut", "Insider Buying",
            "Insider Winners",
            "Hybrid Screener", "Ignition Scanner", "Key Word Search",
            "Trump Effect", "Elections", "Undervalued"]
_BASIC_HIDE_MAIN = {"Bull List", "Crypto Copycat", "Cascade Map"}
_BASIC_HIDE_HUB = {"Insider Winners", "Key Word Search", "Trump Effect", "Elections"}
_desk_advanced = st.session_state.get("mw_desk") == "Advanced"
_MAIN = [t for t in _MAIN_ALL if _desk_advanced or t not in _BASIC_HIDE_MAIN]
_HUB = [t for t in _HUB_ALL if _desk_advanced or t not in _BASIC_HIDE_HUB]
_MAP = ["Market Weather", "Cascade Pressure", "Cascade Sentinels", "Forced Flows",
        "Cascade Validation Lab", "Guide"]
if st.session_state.get("mw_map") == "Lenses":
    st.session_state["mw_map"] = "Market Weather"
    st.session_state["mw_main"] = "Help"
    st.session_state["hub_help_sec"] = "Lenses"
if st.session_state.get("mw_hub") == "Key Word":
    st.session_state["mw_hub"] = "Key Word Search"
if st.session_state.get("mw_hub") == "Help":
    st.session_state["mw_main"] = "Help"
    st.session_state["mw_hub"] = "TOP20"
if st.session_state.get("mw_main") in ("Charts", "Nerd Hut"):
    st.session_state["mw_main"] = "Nerd Hub"
if st.session_state.get("mw_main") in ("Advanced Guide", "Cascade Guide"):
    _guide_to = st.session_state.get("mw_adv") or st.session_state.get("mw_map")
    st.session_state["mw_main"] = "Cascade Map"
    if _guide_to and _guide_to in _MAP:
        st.session_state["mw_map"] = _guide_to
if st.session_state.get("mw_adv") == "Crypto Helper":
    st.session_state["mw_main"] = "Crypto Copycat"
    st.session_state["mw_adv"] = "Guide"
    st.session_state["cc_view"] = "Crypto Helper"
_old_adv = {
    "Pressure": "Cascade Pressure",
    "Sentinels": "Cascade Sentinels",
    "Validation Lab": "Cascade Validation Lab",
}.get(st.session_state.get("mw_adv"))
if _old_adv:
    st.session_state["mw_adv"] = _old_adv
    if st.session_state.get("mw_main") == "Cascade Map" and not st.session_state.get("mw_map"):
        st.session_state["mw_map"] = _old_adv
_hub = _map = None
with st.container(border=True, key="mw_nav"):
    _main = _section_bar(_MAIN, "mw_main")
    if _main == "Scan Hub":
        _hub = _section_bar(_HUB, "mw_hub")
    elif _main == "Cascade Map":
        _map = _section_bar(_MAP, "mw_map")
_page_tone = _tab_color(_hub or _map or _main)
_paint_box("mw_nav", _page_tone)
_paint_box("mw_page", _page_tone)
_nav_instant_hide()


def _dump_asof_key() -> str:
    """Cache-buster so Streamlit drops stale session lists when the dump moves."""
    try:
        d = ce.dump_last_session()
        return "" if d is None else str(pd.Timestamp(d).date())
    except Exception:
        return ""


def _bull_remove_clicked():
    pick = [str(t).strip().upper() for t in (st.session_state.get("_bull_pick") or [])
            if str(t).strip()]
    if not pick:
        st.session_state["_bull_flash"] = ("warn", "Select rows above, then remove them here.")
        return
    n = ce.bull_list_remove(pick) if hasattr(ce, "bull_list_remove") else 0
    st.session_state.pop("bull_inline", None)
    st.session_state["_bull_pick"] = []
    if n:
        st.session_state["_bull_flash"] = ("ok", "Removed " + ", ".join(pick))
    else:
        err = ce.bull_list_last_error() if getattr(ce, "bull_list_last_error", None) else ""
        st.session_state["_bull_flash"] = ("err", err or "Nothing removed.")


def _bull_head_clicked():
    text = str(st.session_state.get("bull_headline") or "")
    if getattr(ce, "bull_list_set_headline", None):
        ok = ce.bull_list_set_headline(text)
        st.session_state["_bull_flash"] = (
            "ok" if ok else "err",
            "Headline saved." if ok else (ce.bull_list_last_error() or "Could not save headline."))


def _render_cascade_feed():
    """Desk inputs the dump and the node prices do not contain."""
    cur = {}
    try:
        cur = ce.load_manual_feed() or {}
    except Exception:
        cur = {}
    with st.expander("Feed the map — numbers it cannot see", expanded=False):
        st.caption(
            "The nightly dump and the cascade nodes do not include Shiller CAPE, "
            "diesel crack spreads, tariff rates, or whether a war is still shutting "
            "in supply. Type what you have. Blank fields are ignored. Saved on this "
            "computer and used the next time the map refreshes.")
        with st.form("mw_cascade_feed"):
            c1, c2 = st.columns(2)
            cape = c1.text_input(
                "Shiller CAPE", value=str(cur.get("cape") or ""),
                help="Market CAPE, not a single stock. Overrides the published snapshot on every valuation card.")
            cape_asof = c2.text_input(
                "CAPE as-of (YYYY-MM-DD)", value=str(cur.get("cape_asof") or ""))
            crack = st.text_input(
                "US Gulf diesel crack ($/bbl)",
                value=str(cur.get("crack_spread") or ""),
                help="30 or higher votes the Diesel Crisis lens. Leave blank if you do not have a print.")
            note = st.text_area(
                "Rules, wars, and other changes",
                value=str(cur.get("note") or ""),
                height=88,
                help="Shown on the map as your note. It does not change the score by itself.")
            if st.form_submit_button("Save feed"):
                def _blank(s):
                    t = str(s or "").strip()
                    return t
                ce.save_manual_feed({
                    "cape": _blank(cape),
                    "cape_asof": _blank(cape_asof),
                    "crack_spread": _blank(crack),
                    "note": _blank(note),
                })
                st.success("Saved. Hit Refresh to fold the numbers into the regime call.")


def _cascade_idle_note():
    st.info("No data is loaded until you hit Refresh on Market Weather.")


def _try_closes_for_scan():
    """Dump scanners use the nightly dump date. Node history loads only
    when a macro lens or the cascade map asks for it."""
    return closes, _dump_asof_key()


def _lens_wants_nodes(prefix: str) -> bool:
    """True when this scanner's lens needs live node prices or the gauge."""
    if st.session_state.get(f"{prefix}_advice_on"):
        return True
    if prefix == "top20" and st.session_state.get("macro_advice_on"):
        return True
    label = str(st.session_state.get(f"{prefix}_lens") or "")
    if not label:
        return False
    return not label.startswith("🚫")


def _scan_macro_inputs(prefix: str, method_macro: bool = False):
    """Load node history and the pressure gauge only for an active macro read."""
    if method_macro or _lens_wants_nodes(prefix):
        c, a = _try_closes()
        if not a:
            a = _dump_asof_key()
        if c is None or getattr(c, "empty", False):
            st.caption(
                "Live node history is offline. Dump-based scans still run. "
                "Macro lens and auto-regime stay off until Alpaca or Yahoo recover."
            )
        return c, a, _gauge()
    return closes, _dump_asof_key(), None


def _where_money_went(asof, lookback, offset, label, hot_now=None):
    """Session-flow table for every Session and sectors block."""
    with st.expander("Where the money went", expanded=False):
        try:
            fl = _sector_flow(asof, lookback, offset, dump_asof=_dump_asof_key())
        except Exception as fe:
            fl = pd.DataFrame()
            st.caption(f"Sector flow unavailable: {fe}")
        if fl is None or fl.empty:
            st.caption("No sector-flow reading available yet.")
            return
        st.caption(f"{label} ({fl.attrs.get('window_start','—')} → "
                   f"{fl.attrs.get('window_end','—')}) · market "
                   f"{fl.attrs.get('market_return', 0):+.2%}")
        fs = fl.copy()
        mark = set(hot_now or []) or set(str(s) for s in fs.Sector.head(5))
        fs["Hot"] = ["🔥" if str(s) in mark else "" for s in fs.Sector]
        _show_df(
            fs[["Rank", "Hot", "Sector", "Ret", "RS", "Breadth", "VolSurge", "Names"]]
            .style.format({"Ret": "{:+.2%}", "RS": "{:+.2%}",
                           "Breadth": "{:.0%}", "VolSurge": "{:.2f}x"})
            .map(lambda v: _css_sign(v) if isinstance(v, float) else "",
                 subset=["Ret", "RS"]),
            width=_DF_WIDTH, hide_index=True,
            column_config=_scan_col_cfgs({
                "Ret": st.column_config.Column(help="Dollar-weighted sector return."),
                "RS": st.column_config.Column(help="Sector return minus the market's."),
                "Breadth": st.column_config.Column(help="Share of names in the sector that rose."),
                "VolSurge": st.column_config.Column(help="Median dollar-volume vs its 63-day average."),
                "Names": st.column_config.Column(help="Liquid names in the sector."),
            }))


def flow_window_picker(prefix: str, compact: bool = False):
    """Shared 'which session(s)?' control. Returns (lookback, offset, label)."""
    try:
        _sess = _flow_sessions(asof, _dump_asof_key())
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


def _stock_lookup_watchlist(closes, asof):
    """Watchlist card for Stock Lookup — drawn under the ticker analysis."""
    # ── watchlist ────────────────────────────────────────────────────
    st.divider()
    st.subheader("⭐ Watchlist")

    # Persistence has three layers:
    #   1. watchlist.json — full rows (ticker, scanner, saved date, price then,
    #      note, scan snapshot), written to the app data dir, the user profile,
    #      and temp so a restart still finds one copy.
    #   2. the page URL — ?wl= is the ticker list, ?wld= is the full rows
    #      gzipped. Bookmarking survives a Streamlit Cloud rebuild.
    #   3. the JSON backup file — a manual copy of every stored field.
    # On load, the full URL copy is merged into the file. A name-only link
    # adds tickers that are missing; it does not replace a saved row.
    def _wl_qp(name):
        try:
            val = st.query_params.get(name, "")
        except Exception:
            return ""
        if isinstance(val, (list, tuple)):
            val = val[0] if val else ""
        return str(val or "")

    _wl_param = _wl_qp("wl")
    if not st.session_state.get("_wl_restored"):
        st.session_state["_wl_restored"] = True
        _full_n = 0
        _packed = _wl_qp("wld")
        if _packed and hasattr(ce, "watchlist_unpack") and hasattr(ce, "watchlist_merge_rows"):
            try:
                _rows = ce.watchlist_unpack(_packed)
                if _rows:
                    _full_n = int(ce.watchlist_merge_rows(_rows, overwrite=False) or 0)
            except Exception as _pe:
                log_exc("watchlist_url_restore", _pe)
        _have = {str(w.get("ticker", "")).strip().upper() for w in ce.watchlist_load()}
        _restored = []
        for _t in [x.strip().upper() for x in _wl_param.split(",") if x.strip()]:
            if _t and _t not in _have:
                try:
                    _d = ce.dump_ohlcv(_t)
                    ce.watchlist_add(_t, float(_d.Close.iloc[-1]) if not _d.empty else float("nan"),
                                     source="Stock Lookup")
                    _restored.append(_t)
                    _have.add(_t)
                except Exception:
                    continue
        if _full_n:
            st.success(f"↩️ Restored {_full_n} watchlist row(s) from your link, "
                       "including scanner, saved date, price, note, and scan data.")
        elif _restored:
            st.success(f"↩️ Restored {len(_restored)} saved ticker(s) from your link: "
                       + ", ".join(_restored))

    wl = ce.watchlist_load()
    if wl:
        st.session_state["_wl_last_good"] = list(wl)
    elif not (ce.watchlist_load_ok() if hasattr(ce, "watchlist_load_ok") else True):
        wl = list(st.session_state.get("_wl_last_good") or [])
    # Keep the URL in step so a bookmark stores the full rows, not just names.
    try:
        _load_ok = ce.watchlist_load_ok() if hasattr(ce, "watchlist_load_ok") else True
        _cur = ",".join(sorted(
            str(w.get("ticker") or "").strip().upper()
            for w in wl if isinstance(w, dict) and w.get("ticker")))
        _old_wl, _old_pack = _wl_qp("wl"), _wl_qp("wld")
        _sig = _cur
        if st.session_state.get("_wl_url_sig") == _sig and not _old_pack:
            pass
        elif not wl and not _load_ok and (_old_wl or _old_pack):
            pass
        elif _cur != _old_wl or _old_pack or (not _cur and _old_wl):
            if _cur:
                st.query_params["wl"] = _cur
            elif "wl" in st.query_params:
                del st.query_params["wl"]
            if "wld" in st.query_params:
                del st.query_params["wld"]
            st.session_state["_wl_url_sig"] = _sig
    except Exception:
        pass
    if wl:
        _rfc1, _rfc2 = st.columns([4, 1], vertical_alignment="bottom")
        _rfc1.caption(f"{len(wl)} ticker(s) saved — dump close until you "
                      "refresh for a live Alpaca/Yahoo pull.")
        if _rfc2.button("🔄 Refresh Prices", width="stretch", key="wl_refresh_prices"):
            st.session_state["_wl_px_nonce"] = _px_nonce() + 1
            st.session_state.pop("_wl_handled", None)
            st.toast(f"🔄 Pulling live prices for {len(wl)} ticker(s)…")
            st.rerun()
    if not wl:
        st.caption("Nothing saved yet — every stock you look up is saved here "
                   "automatically, with its price, scanner, date, note, and scan "
                   "snapshot. That whole row is stored on disk and in this page's "
                   "URL, so a restart or a bookmark keeps it. Have a backup JSON? "
                   "Open **Manage watchlist** below to load it.")
        wdf = None
    else:
        wdf = pd.DataFrame(wl)
        _tks = tuple(str(t).strip().upper() for t in wdf.ticker)
        try:
            live = ce.dump_last_closes(list(_tks)) or {}
        except Exception:
            live = {}
        if _px_nonce():
            try:
                got, _psrc = _live_quotes(_tks, _px_nonce())
                if got:
                    live = {**live, **got}
            except Exception as _lqe:
                log_exc("watchlist_live_quotes", _lqe)
        def _nowpx(t):
            t = str(t).strip().upper()
            if t in live:
                return live[t]
            return np.nan
        wdf["price_now"] = wdf.ticker.map(_nowpx)
        wdf["since_add"] = wdf.price_now / wdf.price_at_add - 1
        try:
            _p, _dump_tks, _secs, _mdv, _dts = ce.load_dump_panel()
            _sec_map = {str(t): str(s) for t, s in zip(_dump_tks, _secs)}
        except Exception:
            _sec_map = {}
        def _wl_sector(t):
            if t in _sec_map and _sec_map[t] and _sec_map[t] != "nan":
                return _sec_map[t]
            meta = ce.NODES.get(t)
            return meta[0] if meta else "—"
        wdf["sector"] = wdf.ticker.map(_wl_sector)
        if "source" not in wdf.columns:
            wdf["source"] = ""
        if "note" not in wdf.columns:
            wdf["note"] = ""
        _norm_added = (ce.watchlist_normalize_added
                       if hasattr(ce, "watchlist_normalize_added") else (lambda v: str(v or "")))
        wdf["added"] = wdf["added"].map(_norm_added) if "added" in wdf.columns else ""
        _src_lbl = (ce.watchlist_source_label
                    if hasattr(ce, "watchlist_source_label") else (lambda s, n="": str(s or n or "Stock Lookup")))
        _saved_scans = (ce.watchlist_saved_scans
                        if hasattr(ce, "watchlist_saved_scans") else (lambda r: {}))
        _headline = (ce.watchlist_scan_headline
                     if hasattr(ce, "watchlist_scan_headline") else (lambda s: ""))
        _scan_names = []
        _glances = []
        for _item in wl:
            _scans = _saved_scans(_item) if isinstance(_item, dict) else {}
            _names = list(_scans)
            _latest = str(_src_lbl(_item.get("source"), _item.get("note"))) if isinstance(_item, dict) else "Stock Lookup"
            if _latest in _names:
                _names = [_latest] + [n for n in _names if n != _latest]
            elif not _names:
                _names = [_latest]
            _scan_names.append(" · ".join(_names))
            _head = _headline(_scans.get(_names[0]) or {}) if _scans else ""
            if len(_scans) > 1 and _head:
                _head = f"{len(_scans)} scanners · {_head}"
            elif len(_scans) > 1:
                _head = f"{len(_scans)} scanners"
            _glances.append(_head)
        wdf["scanner"] = _scan_names
        wdf["scan_data"] = _glances
        _fmt_added = (ce.watchlist_format_added
                      if hasattr(ce, "watchlist_format_added") else (lambda v, **k: str(v or "—")))
        _tz = _user_tz()
        wdf["added"] = wdf["added"].map(lambda v: _fmt_added(v, tz_name=_tz))
        _earn_iso = {}
        try:
            _earn_iso = _wl_earn_map(_tks, "v2") or {}
        except Exception as _ee:
            log_exc("watchlist_earnings", _ee)
            _earn_iso = {}
        _today_ny = ce._ny_calendar_date()
        def _wl_earn_lbl(t):
            ed = None
            try:
                ed = ce._coerce_earn_date(_earn_iso.get(str(t).strip().upper()))
            except Exception:
                ed = None
            if ed is None:
                return "—"
            try:
                days = (ed - _today_ny).days
            except Exception:
                ed = ce._coerce_earn_date(ed)
                if ed is None:
                    return "—"
                days = (ed - _today_ny).days
            sub = f"{ed:%b} {ed.day}"
            if days < 0:
                return "Done"
            if days == 0:
                return f"Today · {sub}"
            return f"{days}d · {sub}"
        wdf["earn"] = wdf.ticker.map(_wl_earn_lbl)
        _hmap = {}
        try:
            _hmap = _wl_health_map(_tks, "v4") or {}
        except Exception as _he:
            log_exc("watchlist_health", _he)
            _hmap = {}
        _hcell = getattr(ce, "health_cell_text", None)
        def _wl_health_cell(t):
            h = _hmap.get(str(t).strip().upper()) or {}
            if callable(_hcell):
                return _hcell(h)
            score = h.get("score")
            label = h.get("health") or "—"
            if score is None:
                return "—"
            try:
                n = int(round(max(0.0, min(1.0, float(score))) * 10))
            except (TypeError, ValueError):
                return label
            bar = "█" * n + "░" * (10 - n)
            pio_s = ""
            try:
                pf = float(h.get("pio"))
                if np.isfinite(pf):
                    pio_s = f" · {pf:.0f}/9"
            except (TypeError, ValueError):
                pass
            return f"{bar} {label}{pio_s}"
        wdf["health"] = wdf.ticker.map(_wl_health_cell)
        _csmap = {}
        try:
            _csmap = _wl_cs_trend_map(_tks, "v1") or {}
        except Exception as _cse:
            log_exc("watchlist_clean_setup", _cse)
            _csmap = {}
        wdf["setup"] = wdf.ticker.map(
            lambda t: _csmap.get(str(t).strip().upper()) or "—")
        _fav_of = {}
        for _it in wl:
            if isinstance(_it, dict):
                _fav_of[str(_it.get("ticker", "")).strip().upper()] = bool(_it.get("favorite"))
        wdf["_fav"] = wdf.ticker.map(lambda t: bool(_fav_of.get(str(t).strip().upper())))
        wdf["_ord"] = np.arange(len(wdf))
        wdf = wdf.sort_values(["_fav", "_ord"], ascending=[False, True]).reset_index(drop=True)
        show = wdf[["ticker", "sector", "scanner", "earn", "health", "setup",
                    "added", "price_at_add", "price_now", "since_add"]].copy()
        show.columns = ["Ticker", "Sector", "Scanner", "Earnings", "Health/Piotroski",
                        "Clean Setup", "Saved", "Price then", "Price now", "Since saved"]
        show.insert(0, "sel", [False] * len(show))
        show["sel"] = show["sel"].astype(bool)
        show.insert(1, "Fav", ["★" if on else "☆" for on in wdf["_fav"].tolist()])
        _wl_sel_epoch = int(st.session_state.get("_wl_sel_epoch", 0) or 0)
        _edited = None
        try:
            getattr(ce, "render_scan_col_help_strip", lambda *_: None)(st, list(show.columns))
            _wl_styled = (
                show.style.format({"Price then": "${:,.2f}", "Price now": "${:,.2f}",
                                   "Since saved": "{:+.1%}", "Scanner": "{}"}, na_rep="—",
                                   subset=["Price then", "Price now", "Since saved", "Scanner"])
                .map(lambda v: _css_sign(v, dead=0.002), subset=["Since saved"])
                .map(_css_fav, subset=["Fav"])
            )
            _wl_styled = _style_health_setup(_wl_styled)
            from mw_fortune_table import style_fortune_grid
            _wl_styled = style_fortune_grid(_wl_styled)
            _edited = st.data_editor(
                _wl_styled,
                width="stretch", hide_index=True, height="content",
                row_height=35, num_rows="fixed",
                disabled=[c for c in show.columns if c not in ("sel", "Fav")],
                key=f"wl_table_favbtn_{_wl_sel_epoch}",
                column_config={
                    **_scan_col_cfgs(),
                    "sel": st.column_config.CheckboxColumn(
                        " ",
                        help="Select to open or remove. Separate from the favorite star.",
                        default=False, width="small", pinned=True),
                    "Fav": st.column_config.SelectboxColumn(
                        "★",
                        options=["☆", "★"],
                        width="small",
                        pinned=True,
                        help="Favorite — pick the filled star to turn on, the outline to turn off. Stays with the ticker when you sort. Does not select the row."),
                    "Ticker": st.column_config.Column(help="Saved ticker."),
                    "Sector": st.column_config.Column(help="Nightly dump sector."),
                    "Scanner": st.column_config.Column(
                        help="Which scanners saved this name. A second scanner is kept beside the first."),
                    "Earnings": st.column_config.Column(
                        help="Days until the next earnings print, Eastern US calendar. Green is clear, amber inside 21 days, red inside a week."),
                    "Health/Piotroski": st.column_config.Column(
                        help="Financial Health bar (gross margin, ROIC, ROE/ROA, D/E, current ratio) plus Piotroski 9-point score. Green Strong, amber OK, red Weak."),
                    "Clean Setup": st.column_config.Column(
                        help="Clean Setup trend from the nightly dump — same bull / bear / mixed as the overlay (EMA stack, MACD, ADX, Donchian, Supertrend, Aroon, structure)."),
                    "Saved": st.column_config.Column(
                        help="Calendar day you saved it, in your timezone. No clock."),
                    "Since saved": st.column_config.Column(
                    help="Your scorecard: return since the day you saved it. Live Alpaca/Yahoo quote when available.")})
        except Exception as _dee:
            log_exc("watchlist_editor", _dee)
            st.session_state["_wl_sel_epoch"] = _wl_sel_epoch + 1
            _show_df(show, width="stretch", hide_index=True,
                     column_config=_scan_col_cfgs())
        def _wl_as_bool(v):
            if isinstance(v, str):
                return v.strip().lower() in ("true", "1", "yes", "on")
            try:
                if v is None:
                    return False
                if isinstance(v, float) and not np.isfinite(v):
                    return False
            except Exception:
                pass
            return bool(v)
        _star_tks = [str(t).strip().upper() for t in (_edited["Ticker"] if _edited is not None else show["Ticker"]).tolist()]
        if _edited is not None and "Fav" in getattr(_edited, "columns", []):
            _fav_dirty = False
            for _tk, _fv in zip(_star_tks, _edited["Fav"].tolist()):
                if not _tk:
                    continue
                _want = "★" in str(_fv or "")
                if bool(_fav_of.get(_tk)) != _want:
                    ce.watchlist_set_favorite(_tk, _want)
                    _fav_dirty = True
            if _fav_dirty:
                st.session_state["_wl_sel_epoch"] = _wl_sel_epoch + 1
                st.session_state.pop(f"wl_table_favbtn_{_wl_sel_epoch}", None)
                st.rerun()
        _sel_flags = ([_wl_as_bool(x) for x in _edited["sel"].tolist()]
                      if _edited is not None and "sel" in _edited.columns else [])
        _sel_tks = [t for t, on in zip(_star_tks, _sel_flags) if on and t]
        if len(_sel_tks) == 1:
            _wtk = _sel_tks[0]
            if st.session_state.get("_wl_handled") != _wtk:
                st.session_state["_wl_handled"] = _wtk
                st.session_state["lk_tk"] = _wtk
                _ent = ce.watchlist_entry(_wtk) if hasattr(ce, "watchlist_entry") else None
                _src_lbl = (ce.watchlist_source_label
                            if hasattr(ce, "watchlist_source_label") else (lambda s, n="": str(s or n or "Stock Lookup")))
                st.session_state["wl_source"] = _src_lbl(
                    (_ent or {}).get("source"), (_ent or {}).get("note"))
                st.rerun()
        _cap, _rm = st.columns([4, 1], vertical_alignment="center")
        _cap.caption("The ★ column is the favorite — pick filled or outline. "
                     "It stays with the ticker when you sort. That does not "
                     "select the row. Check a row to open it. Select one or more "
                     "rows, then remove them here.")
        if _rm.button(f"🗑 Remove ({len(_sel_tks)})", width="stretch",
                      disabled=not _sel_tks, key="wl_remove_selected"):
            for _t in _sel_tks:
                ce.watchlist_remove(_t)
            st.session_state.pop("_wl_handled", None)
            st.session_state["_wl_sel_epoch"] = _wl_sel_epoch + 1
            for _k in (f"wl_table_{_wl_sel_epoch}", f"wl_table_health_{_wl_sel_epoch}",
                       f"wl_table_favsel_{_wl_sel_epoch}", f"wl_table_favbtn_{_wl_sel_epoch}",
                       f"wl_stars_{_wl_sel_epoch}", "wl_table", "wl_mgmt_editor"):
                st.session_state.pop(_k, None)
            st.success("Removed " + ", ".join(_sel_tks))
            st.rerun()
        _render_saved_scans(wl)

    # ── Backup / restore — always visible, even with an empty list ──
    with st.expander("Manage watchlist", expanded=False):
        st.caption("Select rows on the list above to open or remove them. "
                   "The ★ column is the favorite — it stays with the ticker "
                   "when you sort. The backup file stores every field — ticker, favorite, "
                   "scanner, saved date, price then, note, and each scanner's full "
                   "row. The same row is already saved on disk and in this page's URL.")
        bc1, bc2 = st.columns(2)
        try:
            import json as _json
            _wl_bytes = (ce.watchlist_to_json(wl).encode("utf-8")
                         if hasattr(ce, "watchlist_to_json")
                         else _json.dumps(wl, indent=2).encode("utf-8"))
            bc1.download_button("⬇️ Backup watchlist (JSON)",
                                _wl_bytes,
                                file_name=f"watchlist_{asof}.json",
                                mime="application/json", width="stretch",
                                key="wl_backup", disabled=not wl)
        except Exception:
            pass
        _up = bc2.file_uploader("⬆️ Restore from backup", type=["json"],
                                key="wl_restore", label_visibility="collapsed")
        if _up is not None and not st.session_state.get("_wl_uploaded"):
            try:
                import json as _json
                _items = _json.loads(_up.read().decode("utf-8"))
                if not isinstance(_items, list):
                    raise ValueError("backup must be a list of watchlist rows")
                if hasattr(ce, "watchlist_merge_rows"):
                    _n = int(ce.watchlist_merge_rows(_items, overwrite=True) or 0)
                else:
                    _have = {str(w.get("ticker", "")).strip().upper() for w in ce.watchlist_load()}
                    _n = 0
                    for _it in _items:
                        _t = str(_it.get("ticker", "")).strip().upper()
                        if _t and _t not in _have:
                            _note = str(_it.get("note", "") or "")
                            _src = (ce.watchlist_source_label(_it.get("source"), _note)
                                    if hasattr(ce, "watchlist_source_label")
                                    else (str(_it.get("source") or "") or (
                                        "ShakeOut" if _note == "shakeout coil" else "Stock Lookup")))
                            ce.watchlist_add(_t, float(_it.get("price_at_add") or float("nan")),
                                             note=_note, source=_src,
                                             added=_it.get("added") or "",
                                             scan=_it.get("scan") or None)
                            _n += 1
                st.session_state["_wl_uploaded"] = True
                st.success(f"Restored {_n} ticker(s) from backup.")
                st.rerun()
            except Exception as _ue:
                st.error(f"Could not read that backup: {_ue}")


with st.container(border=True, key="mw_page"):
    # ── 🌊 cascade map ───────────────────────────────────────────────────
    if _main == "Cascade Map" and _map == "Market Weather":
        _hub_title("🌊 Market Weather", "#7FD4FF")
        _cc1, _cc2 = st.columns([5.2, 1.2], vertical_alignment="center")
        _cc1.markdown(
            f"<div style='color:{_fq_muted()};font-size:14px;line-height:1.4;padding-top:8px;'>"
            "No data is loaded until you hit <b>Refresh</b>.</div>",
            unsafe_allow_html=True)
        if _cc2.button("🔄 Refresh", key="mw_refresh", width="stretch",
                       help="Get the latest prices and recompute everything now. "
                            "Takes a minute or two. If the internet feeds are down, "
                            "your previous data is kept."):
            with st.spinner("Getting the latest prices and recomputing…"):
                try:
                    ce.refresh_history()
                except Exception as _re:
                    log_exc("refresh_history", _re)
                try:
                    ce.shiller_cape(refresh=True)
                except Exception as _ce:
                    log_exc("shiller_cape", _ce)
                _new_dump = None
                try:
                    _new_dump = ce.refresh_dump()
                except Exception as _rd:
                    log_exc("refresh_dump", _rd)
                _drop_run_memo()
                _clear_history_caches()
                _clear_dump_caches()
                st.session_state["_wl_px_nonce"] = int(
                    st.session_state.get("_wl_px_nonce", 0)) + 1
            if _new_dump is not None:
                _lcs = ce._last_completed_session()
                if pd.Timestamp(_new_dump) >= _lcs:
                    st.success("Dump is current — through " + str(_new_dump.date()) + ".")
                else:
                    st.warning(
                        "Dump still ends " + str(_new_dump.date())
                        + ", but the last completed session was "
                        + str(_lcs.date()) + ". The nightly scan has not published "
                        "that session yet.")
            st.session_state["mw_cascade_loaded"] = True
            st.rerun()

        if not st.session_state.get("mw_cascade_loaded"):
            _render_cascade_feed()
        else:
            closes, asof = _require_closes()
            if st.session_state.get("mw_analyze"):
                render_ticker_analysis(st.session_state["mw_analyze"], closes)
                st.divider()
            try:
                _cap = ce.shiller_cape() or {}
            except Exception:
                _cap = {}
            if _cap.get("value") is not None:
                st.caption(
                    "Shiller CAPE "
                    + format(float(_cap["value"]), ".1f")
                    + "x as of "
                    + str(_cap.get("asof") or "—")
                    + " · "
                    + str(_cap.get("source") or ""))
            _note = str((ce.load_manual_feed() or {}).get("note") or "").strip()
            if _note:
                st.caption("Your note: " + _note)

            edges = _edges(asof)
            waves = ce.active_waves(closes, edges)
            board = ce.forecast_board(waves) if not waves.empty else pd.DataFrame()

            # ── one plain-English headline ───────────────────────────────────
            if waves.empty or board.empty:
                st.markdown(
                    f"""<div style="background:{_fq_bg()};color:{_fq_ink()};border:1px solid {_fq_line()};
                    border-left:5px solid {DIM};border-radius:12px;padding:16px 20px;margin:6px 0 12px;">
                    <div style="font-size:20px;font-weight:800;">☀️ Calm markets right now</div>
                    <div style="color:{_fq_muted()};font-size:14px;margin-top:4px;">
                    Nothing big is moving hard enough to push other things around today.
                    Come back after the next 🔄 refresh, or check other tabs.</div>
                    </div>""", unsafe_allow_html=True)
            else:
                n_up = int((board.call == "UP").sum())
                n_dn = int((board.call == "DOWN").sum())
                movers = ", ".join(board.head(3).target_name)
                st.markdown(
                    f"""<div style="background:{_fq_bg()};color:{_fq_ink()};border:1px solid {_fq_line()};
                    border-left:5px solid {ACCENT};border-radius:12px;padding:16px 20px;margin:6px 0 6px;">
                    <div style="font-size:20px;font-weight:800;">🌊 {len(board)} market{'s' if len(board)!=1 else ''} moving with the current waves</div>
                    <div style="color:{_fq_ink()};font-size:14px;margin-top:5px;line-height:1.5;">
                    Some big markets have been moving fast. These are the markets historically
                    connected to them — <b style="color:{GREEN};">{n_up} connected upward</b> and
                    <b style="color:{RED};">{n_dn} connected downward</b>, starting with <b>{movers}</b>.</div>
                    <div style="color:{_fq_muted()};font-size:12px;margin-top:6px;">
                    ⚠️ <b>Read this as a map, not a forecast.</b> Walk-forward testing on 3 years
                    of real data found these links have <b>no measurable ability to predict</b>
                    direction 10 days out (49% — a coin flip). They describe what moves together,
                    which is useful context; they do not tell you what happens next.</div>
                    </div>""", unsafe_allow_html=True)

            # ── today's money rotation, in plain English ────────────────────
            _mlb, _moff, _mlbl = flow_window_picker("map")
            try:
                _mflow = _sector_flow(asof, _mlb, _moff, dump_asof=_dump_asof_key())
            except Exception:
                _mflow = pd.DataFrame()
            if _mflow is not None and not _mflow.empty:
                _in = _mflow.head(3)
                _out = _mflow.tail(3).iloc[::-1]
                _chip = lambda s, r, col: (
                    f"<span style='display:inline-block;background:{_fq_chip()};border:1px solid "
                    f"{_fq_line()};border-left:3px solid {col};border-radius:6px;padding:4px 10px;"
                    f"margin:3px 5px 3px 0;font-size:12.5px;'>{_esc(s)} "
                    f"<b style='color:{col};'>{r:+.1%}</b></span>")
                st.markdown(
                    f"""<div style="background:{_fq_bg()};color:{_fq_ink()};border:1px solid {_fq_line()};
                    border-radius:10px;padding:12px 16px;margin:6px 0 10px;">
                      <div style="font-size:14px;font-weight:700;margin-bottom:2px;">
                        💰 Where money moved — {_mlbl}</div>
                      <div style="color:{_fq_muted()};font-size:12px;margin-bottom:8px;">
                        Money leaves some corners of the market and shows up in others.
                        Window: {_mflow.attrs.get('window_start','—')} → {_mflow.attrs.get('window_end','—')}
                        · nightly dump through <b>{_mflow.attrs.get('window_end','—')}</b>.
                        If that is behind the last trading day, the dump has not published
                        yet — hit 🔄 Refresh above.</div>
                      <div style="font-size:12px;color:{GREEN};margin-bottom:2px;">FLOWED IN →</div>
                      <div>{''.join(_chip(r.Sector, r.Ret, GREEN) for _, r in _in.iterrows())}</div>
                      <div style="font-size:12px;color:{RED};margin:8px 0 2px;">FLOWED OUT →</div>
                      <div>{''.join(_chip(r.Sector, r.Ret, RED) for _, r in _out.iterrows())}</div>
                    </div>""", unsafe_allow_html=True)

                st.caption("Each card below is one market. Green = likely to rise, red = likely "
                           "to fall over the next week or two. The bar shows how strong the signal "
                           "is; more agreeing sources = more trustworthy.")

                # ── show green (up) / red (down) / both — default green only ──
                _filter = st.radio(
                    "Show", ["📈 Only going up", "📉 Only going down", "📊 Both"],
                    horizontal=True, key="mw_dir_filter", label_visibility="collapsed")
                if _filter.startswith("📈"):
                    _fb = board[board.call == "UP"]
                elif _filter.startswith("📉"):
                    _fb = board[board.call == "DOWN"]
                else:
                    _fb = board
                _fb = _fb.reset_index(drop=True)

                if _fb.empty:
                    _word = "rising" if _filter.startswith("📈") else "falling"
                    st.info(f"Nothing is forecast as {_word} right now. Try another view above.")

                # ── plain forecast cards ─────────────────────────────────────
                bcols = st.columns(2)
                for i, (_, b) in enumerate(_fb.head(8).iterrows()):
                    up = b.call == "UP"
                    col = GREEN if up else RED
                    verdict = "linked UPWARD" if up else "linked DOWNWARD"
                    arrow = "📈" if up else "📉"
                    # translate hit rate into plain confidence words
                    # NOTE: these hit rates are IN-SAMPLE — measured on the same window
                    # the edge was selected on. Out-of-sample they do not hold, so the
                    # wording is deliberately "historical fit", never "accuracy".
                    if b.avg_hit >= 0.62:
                        conf, confc = "strong historical fit", _fq_muted()
                    elif b.avg_hit >= 0.55:
                        conf, confc = "moderate historical fit", _fq_muted()
                    else:
                        conf, confc = "weak historical fit", _fq_muted()
                    src_word = "market" if b.n_sources == 1 else "markets"
                    with bcols[i % 2]:
                        st.markdown(
                            f"""<div style="background:{_fq_bg()};color:{_fq_ink()};border:1px solid {_fq_line()};
                            border-left:5px solid {col};border-radius:10px;
                            padding:12px 16px;margin-bottom:10px;">
                              <div style="display:flex;align-items:baseline;">
                                <span style="font-size:18px;font-weight:800;">{_esc(b.target_name)}</span>
                                <span class="{'mw-good' if up else 'mw-bad'}" style="margin-left:auto;color:{col};font-weight:800;font-size:15px;">{arrow} {verdict}</span>
                              </div>
                              <div style="background:{_fq_chip()};border-radius:5px;height:8px;margin:9px 0 8px;">
                                <div style="background:{col};height:8px;border-radius:5px;
                                width:{max(int(b.conviction*100),8)}%;"></div></div>
                              <div style="color:{_fq_ink()};font-size:12.5px;line-height:1.5;">
                                <b>{_esc(b.sources)}</b> {'has' if b.n_sources==1 else 'have'} been moving, and
                                {_esc(b.target_name)} has historically moved with {'it' if b.n_sources==1 else 'them'}.</div>
                              <div style="color:{_fq_muted()};font-size:11.5px;margin-top:5px;">
                                {b.n_sources} {src_word} · <span style="color:{confc};">{conf}</span>
                                ({b.avg_hit:.0%} in-sample — not an out-of-sample hit rate)</div>
                            </div>""", unsafe_allow_html=True)

                if len(_fb) > 8:
                    st.caption(f"+ {len(_fb)-8} more in this view — showing the 8 strongest.")

                # ── everything technical, tucked away ────────────────────────
                with st.expander("🔬 For the technically minded — waves, edges & trade plans"):
                    c1, c2, c3 = st.columns(3)
                    c1.metric("Storm tracks (edges)", len(edges), help=HELP["edges_metric"])
                    c2.metric("Active waves now",
                              int(waves.source.nunique()) if not waves.empty else 0,
                              help=HELP["waves_metric"])
                    c3.metric("Downstream forecasts", len(waves), help=HELP["forecasts_metric"])
                    st.caption(f"Data through {asof} · source: "
                               f"{getattr(ce, 'LAST_HISTORY_SOURCE', 'cached parquet')} · "
                               f"edges on trailing {ce.EDGE_TRAIN} sessions · "
                               f"forecasts look {ce.EDGE_HORIZON} sessions ahead.")

                    # trade plans + followers per forecast target
                    st.markdown("**📋 Trade plans & fastest-following stocks**")
                    _pt = st.selectbox("Pick a forecast to expand",
                                       list(board.head(12).target_name), key="mw_plan_pick")
                    _brow = board[board.target_name == _pt]
                    if not _brow.empty:
                        b = _brow.iloc[0]
                        try:
                            pl = ce.investment_plan(b, closes)
                            st.markdown(
                                f"**{pl['action']}**\n\n"
                                f"- **Trigger:** {pl['trigger']}\n"
                                f"- **Entry:** {pl['entry']}\n"
                                f"- **Stop:** {pl['stop']}\n"
                                f"- **Price target:** {pl['target']}\n"
                                f"- **Time exit:** {pl['time_exit']}\n"
                                f"- **Size:** {pl['size']}\n"
                                f"- **Stand-down rule:** {pl['invalidation']}")
                            st.caption("Rule-generated from the trigger's own stats and the "
                                       "asset's volatility — a playbook, not personal advice.")
                            st.button(f"🔬 Analyze {b.target}", key=f"an_{b.target}",
                                      on_click=_open_analysis, args=(b.target,))
                            fl = _followers(b.target, asof)
                            if fl is not None and not fl.empty:
                                live = ce.alpaca_prices(list(fl.Ticker))
                                if live:
                                    fl["Price"] = fl.Ticker.map(live).fillna(fl.Price)
                                st.markdown("**🏇 Fastest followers** — individual stocks that "
                                            "historically chase this market's moves within ~5 "
                                            "sessions"
                                            + (", live Alpaca prices" if live else "") + ":")
                                fl = _stamp_hs(fl)
                                _sel = _hub_df(
                                    _style_health_setup(fl.style.format({"Price": "${:,.2f}",
                                                     "FollowCorr": "{:+.2f}",
                                                     "Beta": "{:+.2f}"})
                                    .map(lambda v: _css_sign(v, dead=0.05), subset=["FollowCorr"])),
                                    width=_DF_WIDTH, hide_index=True,
                                    on_select="rerun", selection_mode="single-row",
                                    key=f"fl_{b.target}",
                                    column_order=_order_with_cat(
                                        [c for c in ["Ticker", "Sector", "Price",
                                                     "FollowCorr", "Beta"]
                                         if c in fl.columns], fl) or None,
                                    column_config={
                                        **_health_setup_col_cfgs(),
                                        "FollowCorr": st.column_config.Column(
                                            help="Correlation between this node's 5-day move and the stock's 5-day move ONE WEEK LATER — a lagged response, not same-day beta."),
                                        "Beta": st.column_config.Column(
                                            help="Size of the lagged response: node moves 1% → stock historically moves this % the following week."),
                                        "Price": st.column_config.Column(
                                            help="Live via Alpaca when a key is configured; otherwise last close from the nightly dump."),
                                    })
                                _rows = (_sel.selection.rows
                                         if _sel and getattr(_sel, "selection", None) else [])
                                if _rows:
                                    _tk = fl.iloc[_rows[0]].Ticker
                                    _hkey = f"_fl_handled_{b.target}"
                                    if st.session_state.get(_hkey) != _tk:
                                        st.session_state[_hkey] = _tk
                                        st.session_state["mw_analyze"] = _tk
                                        st.rerun()
                                st.caption("👆 Tap a row for the full stock analysis.")
                        except Exception as _pe:
                            st.caption(f"Plan unavailable: {_pe}")

                    # flow map (Sankey)
                    st.markdown("**🌊 Flow map** — who's pushing what")
                    wshow = waves.copy()
                    wshow["strength"] = wshow.edge_ic.abs()
                    import plotly.graph_objects as go
                    srcs = list(wshow.source_name.unique())
                    tgts = list(wshow.target_name.unique())
                    labels, node_col = [], []
                    for s in srcs:
                        z = float(wshow.loc[wshow.source_name == s, "source_z"].iloc[0])
                        labels.append(f"⚡ {s} (z {z:+.1f})")
                        node_col.append(GREEN if z > 0 else RED)
                    for t in tgts:
                        g = wshow[wshow.target_name == t]
                        nup = int(g.call.str.contains("UP").sum())
                        labels.append(f"{t} · {len(g)} wave{'s' if len(g) > 1 else ''}")
                        node_col.append(GREEN if nup * 2 > len(g) else (
                            RED if nup * 2 < len(g) else (
                                "#8A6A2F" if _look_name() == "Fortune" else "#12233c")))
                    s_ix = {s: i for i, s in enumerate(srcs)}
                    t_ix = {t: len(srcs) + i for i, t in enumerate(tgts)}
                    link_col = [("rgba(63,191,127,0.45)" if "UP" in c else "rgba(224,82,82,0.45)")
                                for c in wshow.call]
                    fig = go.Figure(go.Sankey(
                        arrangement="snap",
                        node=dict(label=labels, color=node_col, pad=14, thickness=16,
                                  line=dict(color="#C6A15B" if _look_name() == "Fortune" else "#1d2b40", width=1)),
                        link=dict(source=[s_ix[s] for s in wshow.source_name],
                                  target=[t_ix[t] for t in wshow.target_name],
                                  value=(wshow.strength * 100).clip(lower=5).tolist(),
                                  color=link_col,
                                  customdata=[f"IC {ic:+.2f} · hit {h:.0%}" if h == h else f"IC {ic:+.2f}"
                                              for ic, h in zip(wshow.edge_ic, wshow.hit_rate)],
                                  hovertemplate="%{source.label} → %{target.label}<br>%{customdata}<extra></extra>")))
                    fig.update_layout(height=max(340, 26 * max(len(srcs), len(tgts))),
                                      paper_bgcolor="rgba(0,0,0,0)", font_color="#EAF2FF",
                                      font_size=12, margin=dict(l=10, r=10, t=10, b=24))
                    _fig_show(fig, width="stretch", key="wd_sankey")
                    st.caption("Ribbon width = signal strength · green pushes the target UP, "
                               "red pushes DOWN · ribbons converging on one target = independent "
                               "waves agreeing. Hover a ribbon for its stats.")

                    # full edge table
                    st.markdown("**🗺 Strongest storm tracks (full list)**")
                    e = edges.copy()
                    e = e[["source_name", "target_name", "ic", "hit_rate"]].rename(columns={
                        "source_name": "Leads", "target_name": "Follows",
                        "ic": "IC", "hit_rate": "Hit %"}).head(60)
                    _show_df(
                        e.style.format({"IC": "{:+.2f}", "Hit %": "{:.0%}"})
                        .map(lambda v: _css_sign(abs(v) if v == v else v, dead=0.15)
                             if isinstance(v, float) else "", subset=["IC"])
                        .map(_css_hit, subset=["Hit %"]),
                        width=_DF_WIDTH, hide_index=True,
                        column_config=_scan_col_cfgs({
                            "Leads": st.column_config.Column(help="Upstream node — its moves come first."),
                            "Follows": st.column_config.Column(help="Downstream node — historically reacts within the horizon."),
                            "IC": st.column_config.Column(help=HELP["edge_ic"]),
                            "Hit %": st.column_config.Column(help=HELP["hit_rate"]),
                        }))

                with st.expander("📊 Full sector breakdown"):
                    st.caption("A sector counts as 'receiving money' when its return, how "
                               "many of its stocks rose, and how heavily it traded all "
                               "lean the same way — not just because one big name jumped.")
                    _show_df(
                        _mflow[["Rank", "Sector", "Ret", "RS", "Breadth", "VolSurge", "Names"]]
                        .style.format({"Ret": "{:+.2%}", "RS": "{:+.2%}",
                                       "Breadth": "{:.0%}", "VolSurge": "{:.2f}x"})
                        .map(lambda v: _css_sign(v) if isinstance(v, float) else "",
                             subset=["Ret", "RS"]),
                        width=_DF_WIDTH, hide_index=True,
                        column_config=_scan_col_cfgs({
                            "Ret": st.column_config.Column(help="Sector return, weighted by where the money actually traded."),
                            "RS": st.column_config.Column(help="How much better or worse than the whole market."),
                            "Breadth": st.column_config.Column(help="Share of the sector's stocks that went up."),
                            "VolSurge": st.column_config.Column(help="Trading activity vs its own 63-day normal. Above 1 = busier than usual."),
                        }))
                    st.caption("Used by the Top 20 tab's 🔥 hot-sector filter and its "
                               "sector-flow tilt.")

            # ── plain how-it-works, always available ─────────────────────────
            with st.expander("❓ What am I looking at? (plain-English)"):
                st.markdown(
                    "**The big idea:** money doesn't teleport — it flows. When one big "
                    "market moves hard (say oil spikes, or the dollar jumps), other "
                    "things it's connected to tend to move too, but a little later. This "
                    "tab finds those patterns from years of history and turns them into "
                    "simple forecasts.\n\n"
                    "- **The cards** tell you what's likely to move this week and why, in "
                    "plain words. Green = up, red = down.\n"
                    "- **The bar** is how strong the signal is. Longer = stronger.\n"
                    "- **Historical fit** is how often the pattern held *on the same data "
                    "used to find it*. That is not a forecast accuracy. When we tested "
                    "these links properly — fitting on the past and scoring on days the "
                    "model had never seen — they were right about 49% of the time, i.e. "
                    "a coin flip.\n"
                    "- **So what is this good for?** Seeing what is moving together right "
                    "now, and which corners of the market are connected. That context is "
                    "real. The direction call is not.\n"
                    "- **🔄 Refresh** grabs the newest prices and recomputes everything.\n\n"
                    "It's a research tool, not advice. Forecasts can be wrong, so never "
                    "bet more than you can afford to lose.")


    # ── 🔎 stock lookup ──────────────────────────────────────────────────
    if _main == "Stock Lookup":
        _hub_title("🔎 Stock Lookup", "#7FD4FF")
        # Dump as-of only — do not pull 3 years of node history on this tab.
        asof = _dump_asof_key()
        st.caption("Search a ticker or a company name in the 5,700-name nightly universe.")
        _lk_next = st.session_state.pop("lk_query_next", None)
        if _lk_next is not None:
            st.session_state["lk_query"] = _lk_next
        with st.container(border=True, key="lk_search_box"):
            lc1, lc2 = st.columns([4, 1], vertical_alignment="bottom")
            def _lk_apply(q):
                chosen, hits = _lk_name_hits(q)
                st.session_state["lk_hits"] = hits
                st.session_state["lk_miss"] = bool(q) and not chosen and not hits
                if chosen:
                    st.session_state["lk_tk"] = chosen
                    st.session_state["wl_source"] = "Stock Lookup"
            def _lk_submit():
                _lk_apply(str(st.session_state.get("lk_query") or "").strip())
            _q = lc1.text_input("Ticker or company", key="lk_query",
                                placeholder="NVDA or NVIDIA",
                                label_visibility="collapsed",
                                on_change=_lk_submit).strip()
            if lc2.button("🔎 Look up", type="primary", width="stretch") and _q:
                _lk_apply(_q)
        _lk_hits = list(st.session_state.get("lk_hits") or [])
        if _lk_hits:
            with st.container(border=True, key="lk_hits_box"):
                st.caption(f"{len(_lk_hits)} matches. Pick the company.")
                for _hi, _h in enumerate(_lk_hits):
                    _hlabel = f"{_h.get('ticker') or ''}  ·  {_h.get('name') or ''}"
                    _hsec = str(_h.get("sector") or "").strip()
                    if _hsec and _hsec.lower() not in ("unknown", "nan"):
                        _hlabel += f"  ·  {_hsec}"
                    if st.button(_hlabel, key=f"lk_hit_{_hi}_{_h.get('ticker')}",
                                 width="stretch"):
                        st.session_state["lk_tk"] = str(_h.get("ticker") or "").upper()
                        st.session_state["wl_source"] = "Stock Lookup"
                        st.session_state["lk_hits"] = []
                        st.session_state["lk_miss"] = False
                        st.session_state["lk_query_next"] = st.session_state["lk_tk"]
                        st.rerun()
        elif st.session_state.get("lk_miss"):
            st.caption("No company or ticker matched that. Try the symbol, or a shorter piece of the name.")

        tk = st.session_state.get("lk_tk")
        if tk:
            try:
                _src = st.session_state.get("wl_source") or "Stock Lookup"
                _px = float("nan")
                try:
                    _d = ce.dump_ohlcv(tk)
                    if _d is not None and not getattr(_d, "empty", True):
                        _px = float(_d.Close.dropna().iloc[-1])
                except Exception:
                    pass
                ce.watchlist_add(tk, _px, source=_src)
            except Exception as _we:
                log_exc("lookup_watchlist_add", _we)

        if tk:
            _info, df_tk = _dump_lookup_bundle(tk)
            _eh = _ef = None
            if df_tk is None or getattr(df_tk, "empty", True):
                _wait = _lookup_wait("Loading price history…")
                try:
                    _live_info, df_tk, _eh, _ef = _analyzer(tk, asof)
                    _info = dict(_info or {}, **(_live_info or {}))
                except Exception as _lke:
                    log_exc("stock_lookup_analyzer", _lke)
                    st.error(f"Lookup unavailable for **{tk}**: {_lke}")
                    _info, df_tk, _eh, _ef = _info or {}, None, None, None
                _wait.empty()
            _hs = "nightly dump"

            try:
                render_ticker_analysis(tk, None, state_key="lk_tk",
                                       df=df_tk, src_label=_hs, info=_info,
                                       show_forecast=False)
            except Exception as _rae:
                log_exc("stock_lookup_analysis", _rae)
                st.error(f"Chart unavailable for **{tk}**: {_rae}")

            if df_tk is None or getattr(df_tk, "empty", True):
                st.error(f"No price history found for **{tk}** from the nightly dump, "
                         "Alpaca, or Yahoo — double-check the symbol "
                         "(e.g. BRK-B not BRK.B, BTC-USD for crypto).")
            _wait = _lookup_wait("Loading catalysts…")
            try:
                _render_signed_catalysts(tk, str((_info or {}).get("sector") or ""))
            except Exception as _cse:
                st.caption(f"Catalyst signals unavailable: {_cse}")
            _wait.empty()
            _wait = _lookup_wait("Loading headlines…")
            try:
                _render_lookup_news(tk, str((_info or {}).get("shortName")
                                            or (_info or {}).get("longName") or ""))
            except Exception as _nse:
                st.caption(f"News unavailable: {_nse}")
            _wait.empty()

            # ── IGNITION Stock Analyzer (ported) — full fundamental deep dive ──
            st.divider()
            _wait = _lookup_wait("Loading stock analyzer…")
            try:
                _ainfo, _ahist, _eh, _ef = _analyzer(tk, asof)
                if _ainfo:
                    _info = dict(_info or {}, **_ainfo)
                if _ahist is not None and not getattr(_ahist, "empty", True) \
                        and (df_tk is None or getattr(df_tk, "empty", True)):
                    df_tk = _ahist
                render_ignition_analyzer(
                    tk, None, pack=(_info, df_tk, _eh, _ef))
            except Exception as _ae:
                st.caption(f"Analyzer unavailable: {_ae}")
            _wait.empty()

            _wait = _lookup_wait("Loading company profile…")
            try:
                render_business_summary(_lookup_profile_info(tk, _info), tk)
            except Exception as _bse:
                st.caption(f"Business summary unavailable: {_bse}")
            _wait.empty()

        try:
            _stock_lookup_watchlist(None, asof)
        except Exception as _wle:
            log_exc("stock_lookup_watchlist", _wle)
            st.error(f"Watchlist unavailable: {_wle}")

    # ── 🐂 master bull list (public view, PIN to edit) ────────────────
    if _main == "Bull List":
        _hub_title("🐂 Bull List", "#3fbf7f", tagline="Master list")
        # Dump as-of only — do not pull 3 years of node history on this tab.
        asof = _dump_asof_key()
        _bunlock = bool(st.session_state.get("_bull_unlocked"))
        _bpick = []
        _show_tk = ""
        _pack = {}
        try:
            _pack = ce.bull_list_load() if hasattr(ce, "bull_list_load") else {}
        except Exception as _ble:
            log_exc("bull_list_load", _ble)
            _pack = {}
        _b_rows = list((_pack or {}).get("tickers") or [])
        if not _b_rows:
            _cached = st.session_state.get("_bull_pack_cache")
            _load_ok = True
            if getattr(ce, "bull_list_load_ok", None):
                try:
                    _load_ok = bool(ce.bull_list_load_ok())
                except Exception:
                    _load_ok = True
            if (not _load_ok) and isinstance(_cached, dict) and (_cached.get("tickers") or []):
                _pack = _cached
                _b_rows = list(_pack.get("tickers") or [])
                try:
                    if hasattr(ce, "bull_list_save"):
                        ce.bull_list_save(_pack)
                except Exception as _bse:
                    log_exc("bull_list_cache_restore", _bse)
        if isinstance(_pack, dict):
            st.session_state["_bull_pack_cache"] = {
                "updated": str(_pack.get("updated") or ""),
                "headline": str(_pack.get("headline") or ""),
                "tickers": list(_pack.get("tickers") or []),
            }
        _b_head = str((_pack or {}).get("headline") or "").strip()
        _b_upd = str((_pack or {}).get("updated") or "").strip()
        if _b_head:
            st.markdown(f"**{_esc(_b_head)}**")
        _bm1, _bm2 = st.columns(2)
        _bm1.metric("Names", f"{len(_b_rows):,}")
        _bm2.metric("Updated", _b_upd or "—")
        _bdf = pd.DataFrame(_b_rows) if _b_rows else pd.DataFrame()
        if not _bdf.empty:
            if "ticker" in _bdf.columns:
                _bdf = _bdf.rename(columns={"ticker": "Ticker", "note": "Note",
                                            "added": "Added"})
            _btks = [str(t).strip().upper() for t in _bdf["Ticker"].tolist()]
            _br1, _br2 = st.columns([4, 1], vertical_alignment="bottom")
            _br1.caption(f"{len(_btks)} ticker(s) — dump close until you "
                         "refresh for a live Alpaca/Yahoo pull.")
            if _br2.button("🔄 Refresh Prices", width="stretch",
                           key="bull_refresh_prices"):
                st.session_state["_bull_px_nonce"] = int(
                    st.session_state.get("_bull_px_nonce", 0) or 0) + 1
                st.toast(f"🔄 Pulling live prices for {len(_btks)} ticker(s)…")
                st.rerun()
            try:
                _p, _dump_tks, _secs, _mdv, _dts = ce.load_dump_panel()
                _sec_map = {str(t): str(s) for t, s in zip(_dump_tks, _secs)}
            except Exception:
                _sec_map = {}
            _bdf["Sector"] = [(_sec_map.get(t) if _sec_map.get(t) and _sec_map.get(t) != "nan"
                               else "—") for t in _btks]
            _earn_iso = {}
            try:
                _earn_iso = _wl_earn_map(tuple(_btks), "v2") or {}
            except Exception as _ee:
                log_exc("bull_list_earnings", _ee)
                _earn_iso = {}
            _today_ny = ce._ny_calendar_date()
            def _bull_earn_lbl(t):
                ed = None
                try:
                    ed = ce._coerce_earn_date(_earn_iso.get(str(t).strip().upper()))
                except Exception:
                    ed = None
                if ed is None:
                    return "—"
                try:
                    days = (ed - _today_ny).days
                except Exception:
                    ed = ce._coerce_earn_date(ed)
                    if ed is None:
                        return "—"
                    days = (ed - _today_ny).days
                sub = f"{ed:%b} {ed.day}"
                if days < 0:
                    return "Done"
                if days == 0:
                    return f"Today · {sub}"
                return f"{days}d · {sub}"
            _bdf["Earnings"] = [_bull_earn_lbl(t) for t in _btks]
            try:
                _bpx = ce.dump_last_closes(_btks) or {}
            except Exception:
                _bpx = {}
            _blive = {}
            _bull_nonce = int(st.session_state.get("_bull_px_nonce", 0) or 0)
            if _bull_nonce:
                try:
                    _blive, _ = _live_quotes(tuple(_btks), _bull_nonce)
                except Exception:
                    _blive = {}
            def _bull_now(t):
                if t in (_blive or {}):
                    return _blive[t]
                return (_bpx or {}).get(t, np.nan)

            def _bull_then_ok(v):
                try:
                    fv = float(v)
                    return fv if np.isfinite(fv) and fv > 0 else None
                except (TypeError, ValueError):
                    return None

            _raw_then = (_bdf["price_at_add"].tolist()
                         if "price_at_add" in _bdf.columns
                         else [None] * len(_btks))
            _need_asof = {}
            for i, t in enumerate(_btks):
                if _bull_then_ok(_raw_then[i] if i < len(_raw_then) else None) is not None:
                    continue
                day = ""
                if "Added" in _bdf.columns:
                    try:
                        day = str(_bdf.iloc[i]["Added"] or "").strip()[:10]
                    except Exception:
                        day = ""
                if day:
                    _need_asof.setdefault(day, []).append(t)
            _asof_px = {}
            _asof_fn = getattr(ce, "_dump_closes_asof", None)
            if callable(_asof_fn) and _need_asof:
                for _day, _tks_day in _need_asof.items():
                    try:
                        _asof_px.update(_asof_fn(_tks_day, _day) or {})
                    except Exception:
                        pass
            _bdf["Price then"] = [
                _bull_then_ok(_raw_then[i] if i < len(_raw_then) else None)
                or _asof_px.get(t, np.nan)
                for i, t in enumerate(_btks)
            ]
            _bdf["Price now"] = [_bull_now(t) for t in _btks]
            _bdf["Since saved"] = _bdf["Price now"] / _bdf["Price then"] - 1
            _ret = pd.to_numeric(_bdf["Since saved"], errors="coerce")
            try:
                _ret = _ret[np.isfinite(_ret)]
            except Exception:
                _ret = pd.Series(dtype=float)
            _win = _ret[_ret > 0]
            _lose = _ret[_ret < 0]
            _net = float(_ret.mean()) if len(_ret) else float("nan")
            _gain = float(_win.mean()) if len(_win) else float("nan")
            _loss = float(_lose.mean()) if len(_lose) else float("nan")

            def _bull_pct(v):
                try:
                    fv = float(v)
                except (TypeError, ValueError):
                    return "—"
                return f"{fv:+.1%}" if np.isfinite(fv) else "—"

            _gn1, _gn2, _gn3 = st.columns(3)
            _gn1.metric("Net", _bull_pct(_net),
                        help="Equal-weight average of Since saved across the list.")
            _gn2.metric(f"Gain ({len(_win)})", _bull_pct(_gain),
                        help="Average Since saved of names that are up.")
            _gn3.metric(f"Loss ({len(_lose)})", _bull_pct(_loss),
                        help="Average Since saved of names that are down.")
            if "price_at_add" in _bdf.columns:
                _bdf = _bdf.drop(columns=["price_at_add"])
            _bdf = _stamp_hs(_bdf)
            if "#" in _bdf.columns:
                _bdf = _bdf.drop(columns=["#"])
            _bdf.insert(0, "#", list(range(1, len(_bdf) + 1)))
            _border = _order_with_cat(
                ["#", "Ticker", "Sector", "Earnings", "Added", "Price then",
                 "Price now", "Since saved", "Note"], _bdf)
            if "Earnings" in _border and "Sector" in _border:
                _border = [c for c in _border if c != "Earnings"]
                _border.insert(_border.index("Sector") + 1, "Earnings")
            _bunlock = bool(st.session_state.get("_bull_unlocked"))
            _bfmt = {k: v for k, v in {
                "Price then": "${:,.2f}",
                "Price now": "${:,.2f}",
                "Since saved": "{:+.1%}",
            }.items() if k in _bdf.columns}
            _bsty = _style_health_setup(_bdf.style.format(_bfmt, na_rep="—"))
            if "Since saved" in _bdf.columns:
                _bsty = _bsty.map(lambda v: _css_sign(v, dead=0.002),
                                  subset=["Since saved"])
            if "Earnings" in _bdf.columns:
                _bsty = _bsty.map(_css_earn_cell, subset=["Earnings"])
            _bsel = _hub_df(
                _bsty,
                width=_DF_WIDTH, hide_index=True,
                height=_fit_list_height(len(_bdf)),
                on_select="rerun",
                selection_mode="multi-row" if _bunlock else "single-row",
                key="bull_table_edit" if _bunlock else "bull_table",
                column_order=_border or None,
                column_config={
                    "#": _rank_col_cfg(),
                    **_health_setup_col_cfgs(),
                    "Earnings": st.column_config.Column(
                        help="Days until the next earnings print, Eastern US calendar. Green is clear, amber inside 21 days, red inside a week."),
                    "Note": st.column_config.Column(
                        help="Owner note for why this name is on the bull list."),
                    "Added": st.column_config.Column(
                        help="Calendar day the owner added it."),
                    "Price then": st.column_config.Column(
                        help="Price on the day it was added to this list."),
                    "Price now": st.column_config.Column(
                        help="Last dump close until you refresh for a live Alpaca/Yahoo quote."),
                    "Since saved": st.column_config.Column(
                        help="Return since the day it was added. Dump close vs the saved add-day price, or live after Refresh Prices."),
                })
            st.caption("👆 Tap a row for the chart, cards, and company profile below.")
            _brows = (_bsel.selection.rows
                      if _bsel and getattr(_bsel, "selection", None) else [])
            _bpick = []
            if _brows and "Ticker" in _bdf.columns:
                for _i in _brows:
                    try:
                        _tk = str(_bdf.iloc[int(_i)]["Ticker"]).strip().upper()
                    except Exception:
                        _tk = ""
                    if _tk:
                        _bpick.append(_tk)
            if len(_bpick) == 1:
                st.session_state["bull_inline"] = _bpick[0]
                st.session_state["lk_tk"] = _bpick[0]
            # Only open the chart stack on this click — leftover bull_inline
            # must not re-run the analyzer every time you return to the tab.
            _show_tk = _bpick[0] if len(_bpick) == 1 else ""
        else:
            st.info("The bull list is empty. The owner can add names after unlocking.")
            _bpick = []
        st.session_state["_bull_pick"] = list(_bpick or [])

        _pin_on = bool(getattr(ce, "bull_list_pin_configured", lambda: False)())
        with st.expander("Update this list (owner)", expanded=_bunlock):
            if not _pin_on:
                st.caption("Edits stay locked until `BULL_LIST_PIN` (4 digits) is set "
                           "in Streamlit secrets. Everyone can still view the list.")
            elif _bunlock:
                st.caption("Unlocked. Changes write to the shared bull list that "
                           "everyone sees. Lock when you are done.")
                _flash = st.session_state.pop("_bull_flash", None)
                if isinstance(_flash, (list, tuple)) and len(_flash) == 2:
                    _fk, _fm = _flash
                    if _fk == "ok":
                        st.success(_fm)
                    elif _fk == "err":
                        st.error(_fm)
                    else:
                        st.warning(_fm)
                st.text_input("Headline", value=_b_head,
                              key="bull_headline",
                              placeholder="Optional note at the top of the list")
                st.button("Save headline", key="bull_head_save",
                          on_click=_bull_head_clicked)
                with st.form("bull_add_form", clear_on_submit=True):
                    _ac1, _ac2, _ac3 = st.columns([2, 2, 1], vertical_alignment="bottom")
                    _add_raw = _ac1.text_input("Add tickers", key="bull_add_raw",
                                               placeholder="AAPL, MSFT, BRK.B")
                    _add_note = _ac2.text_input("Note for those names", key="bull_add_note",
                                                placeholder="optional")
                    _add_go = _ac3.form_submit_button("Add", type="primary",
                                                      width="stretch")
                if _add_go:
                    _bits = [p.strip().upper() for p in re.split(r"[\s,;]+", _add_raw or "")
                             if p.strip()]
                    if not _bits:
                        st.session_state["_bull_flash"] = ("warn", "Type a ticker, then click Add.")
                    elif not hasattr(ce, "bull_list_add"):
                        st.session_state["_bull_flash"] = (
                            "err", "Restart the app — the bull list saver did not load.")
                    else:
                        _added = ce.bull_list_add(_bits, _add_note) or []
                        if _added:
                            st.session_state["_bull_flash"] = ("ok", "Saved " + ", ".join(_added))
                            st.session_state.pop("_bull_pack_cache", None)
                        else:
                            _err = ""
                            if getattr(ce, "bull_list_last_error", None):
                                _err = ce.bull_list_last_error() or ""
                            st.session_state["_bull_flash"] = (
                                "err", _err or "Nothing new to add — already on the list, or the ticker was blank.")
                    st.rerun()
                st.session_state["_bull_pick"] = list(_bpick or [])
                _rc1, _rc2 = st.columns([3, 1], vertical_alignment="center")
                _rc1.caption("Select rows above, then remove them here.")
                _rc2.button(f"🗑 Remove ({len(_bpick)})", width="stretch",
                            disabled=not _bpick, key="bull_remove",
                            on_click=_bull_remove_clicked)
                if st.button("Lock edits", key="bull_lock"):
                    st.session_state["_bull_unlocked"] = False
                    st.rerun()
            else:
                _fails = int(st.session_state.get("_bull_fails", 0) or 0)
                if _fails >= 5:
                    st.error("Too many wrong PIN tries this session. Reload the app to try again.")
                else:
                    with st.form("bull_pin_form"):
                        _pin = st.text_input("4-digit PIN", type="password",
                                             max_chars=8, key="bull_pin")
                        _go = st.form_submit_button("Unlock")
                    if _go:
                        if getattr(ce, "bull_list_pin_ok", lambda *_: False)(_pin):
                            st.session_state["_bull_unlocked"] = True
                            st.session_state["_bull_fails"] = 0
                            st.rerun()
                        else:
                            st.session_state["_bull_fails"] = _fails + 1
                            st.error("Wrong PIN.")

        if _show_tk:
            _render_scan_hub_detail(_show_tk, "bull_detail", "bullaz",
                                    closable=False)


    # ── 📊 hybrid screener (nightly-dump filters from magicpro33/stock) ──
    if _main == "Scan Hub" and _hub == "Hybrid Screener":
        _hub_title("📊 Hybrid Screener", "#F0A6FF",
                   tagline="Most advanced stock screener")
        _hub_keep_restore("hs", ("hs_",))
        _try_closes_for_scan()
        if _HS_ERR is not None or hs is None:
            st.error(f"Hybrid Screener failed to load: {_HS_ERR}")
        else:
            hs.render_hybrid_screener()
            _htk = str(st.session_state.get("hs_inline") or "").strip().upper()
            if _htk and _htk.lower() not in ("nan", "none"):
                _render_scan_hub_detail(_htk, "hs_detail", "hsaz", closable=False)
        _hub_keep_save("hs", ("hs_",))


    # ── 🔥 ignition scanner ─────────────────────────────────────────────
    if _main == "Scan Hub" and _hub == "Ignition Scanner":
        _hub_title("🔥 Ignition Scanner", "#C8F542")
        _hub_keep_restore("ig", ("ig_",))
        _try_closes_for_scan()
        if _IG_ERR is not None or render_ignition_scanner_tab is None:
            st.error(f"Ignition Scanner failed to load: {_IG_ERR}")
            st.caption("Put ignition_scanner.py next to app.py, then reboot.")
        else:
            render_ignition_scanner_tab(
                render_detail=lambda tk: _render_scan_hub_detail(
                    tk, "ig_detail", "igaz", closable=False))
        _hub_keep_save("ig", ("ig_",))


    # ── 🌩 shakeout coils (pre-move scan, backtested on the nightly dump) ──
    if _main == "Scan Hub" and _hub == "ShakeOut":
        _hub_title("🌩 ShakeOut", "#FF8FA3")
        _hub_keep_restore("sw", ("sw_",))
        if (st.session_state.get("sw_ui_mode") == "Advanced"
                and _lens_wants_nodes("sw")):
            closes, asof, GAUGE = _scan_macro_inputs("sw")
        else:
            closes, asof = _try_closes_for_scan()
            GAUGE = None
        if _SW_ERR is not None or render_storm_watch_tab is None:
            st.error(f"Shakeout tab failed to load: {_SW_ERR}")
            st.caption("Put storm_watch_tab.py and storm_watch_engine.py next to app.py, then reboot.")
        else:
            render_storm_watch_tab(
                asof=asof, closes=closes, gauge=GAUGE,
                render_detail=lambda tk: _render_scan_hub_detail(
                    tk, "sw_inline", "swaz", closable=False),
                render_macro_lens=lambda: _render_macro_lens_block(
                    "sw", asof, closes, GAUGE,
                    help_extra=" This tab's lens only. It re-orders coils toward "
                               "that playbook's sectors — it does not change the "
                               "shakeout checklist."))
        _hub_keep_save("sw", ("sw_",))


    # ── 💼 Insider Buying — latest Form 4 + Congress purchases ───────────
    if _main == "Scan Hub" and _hub == "Insider Buying":
        _hub_title("💼 Insider Buying", "#67E8F9")
        _hub_keep_restore("ib", ("ib_",))
        closes, asof = _try_closes_for_scan()

        _hub_sec("1 · Hunt", "#67E8F9", "how recent, how large")
        with _hub_pill("ib_hunt_box"):
            _h1, _h2, _h3 = st.columns(3)
            _ib_top = _h1.selectbox("How many stocks", [25, 50, 75, 100, 250, 500],
                                    index=1, key="ib_top",
                                    help="Ticker cap for the mixed Form 4 list. "
                                         "Government officials only lists each "
                                         "purchase instead, up to 1,000 rows.")
            _ib_days = _h2.selectbox("Filed in the last", [7, 14, 30, 60, 90, 180, 365],
                                     index=2, key="ib_days",
                                     format_func=lambda n: f"{n} days",
                                     help="Uses the filing date — when the buy became public.")
            _ib_min = _h3.selectbox(
                "Min Form 4 buy",
                [50_000, 100_000, 250_000, 500_000, 1_000_000],
                index=1, key="ib_min",
                format_func=lambda n: f"${n:,.0f}",
                help="Floor for company Form 4 purchases. Senate and House "
                     "buys stay on the list even when smaller.")
            _ib_big = st.toggle(
                "Big names only", key="ib_big_only",
                help="Keep rows flagged Trump, Senate, House, BlackRock, "
                     "Vanguard, State Street, or another 10% institution.")

        _ib_pending = st.session_state.pop("_ib_sectors_pending", None)
        if _ib_pending:
            st.session_state["ib_sectors"] = _ib_pending
        try:
            _all_secs = _apex_sector_list(asof)
        except Exception:
            _all_secs = []
        _hub_sec("2 · Session and sectors", "#6EE7B7", "where the money is going")
        with _hub_pill("ib_sectors_box"):
            _i_lb, _i_off, _i_lbl = flow_window_picker("ib")
            _hs1, _hs2 = st.columns([1, 3])
            if _hs1.button("🔥 Use today's hot sectors", key="ib_hot_btn",
                           width="stretch",
                           help="Replace the sector selection with the sectors that "
                                "received the most money in the chosen window."):
                try:
                    _hot = _hot_sectors(asof, 5, _i_lb, _i_off, dump_asof=_dump_asof_key())
                    if _hot:
                        st.session_state["_ib_sectors_pending"] = _hot
                        st.rerun()
                except Exception as _he:
                    st.caption(f"Hot sectors unavailable: {_he}")
            _hs_now = []
            try:
                _hs_now = _hot_sectors(asof, 5, _i_lb, _i_off, dump_asof=_dump_asof_key())
                if _hs_now:
                    _hs2.caption(f"🔥 Hottest ({_i_lbl}): " + " · ".join(_hs_now))
            except Exception:
                pass
            _ms_kw = ({} if "ib_sectors" in st.session_state
                      else {"default": _all_secs})
            _picked_secs = st.multiselect(
                "Sectors", _all_secs, key="ib_sectors", **_ms_kw,
                help="Defaults to every sector. Narrow it to focus the scan — "
                     "the top-N cut is applied within your selection.")
            _sec_filter = (None if (not _picked_secs or len(_picked_secs) == len(_all_secs))
                           else list(_picked_secs))
            if _sec_filter:
                st.caption(f"🎯 Scanning {len(_sec_filter)} of {len(_all_secs)} sectors.")
            _where_money_went(asof, _i_lb, _i_off, _i_lbl, _hs_now)

        _hub_sec("3 · Catalysts and Filters", "#A78BFA")

        def _ib_officials_filter():
            st.toggle(
                "Government officials only",
                key="ib_officials",
                help="One row per Senate, House, and Trump purchase — official, "
                     "chamber, party, state, amount range, trade date, and the "
                     "STOCK Act filing. Names not in the dump stay on the list.",
            )
            if st.session_state.get("ib_officials"):
                st.caption("On — every Senate, House, and Trump purchase in the "
                           "window, with the full periodic-report fields.")

        _ib_cat = _catalysts_section(
            "ib", cat_color="#A78BFA", pill_key="ib_cat_box",
            extra_filters=_ib_officials_filter)
        _ib_officials = bool(st.session_state.get("ib_officials"))
        _ib_sec_txt = (f", limited to {len(_sec_filter)} sectors"
                       if _sec_filter else "")
        _ib_big_txt = ", big names only" if (_ib_big and not _ib_officials) else ""
        _rank_banner(
            f"Ranking the top <b>{int(_ib_top)}</b> by "
            f"<b style='color:{ACCENT};'>"
            f"{'each government-official purchase' if _ib_officials else 'most recent big insider buys'}"
            f"</b> "
            f"(last {int(_ib_days)} days"
            f"{'' if _ib_officials else f', Form 4 ≥ ${int(_ib_min):,}'})"
            f"{_ib_big_txt}{_ib_sec_txt}"
            f"{_rank_filters_html('ib')}.",
            "#67E8F9")
        if st.button("💼 Scan insider buying", type="primary", key="ib_go",
                     width="stretch"):
            st.session_state["ib_run"] = True
            st.session_state.pop("ib_snap", None)
            st.session_state.pop("ib_inline_tk", None)

        if st.session_state.get("ib_run"):
            import json as _ib_json
            _ib_officials = bool(st.session_state.get("ib_officials"))
            _ib_secs_key = _ib_json.dumps(sorted(_sec_filter)) if _sec_filter else ""
            _ib_sig = (int(_ib_days), float(_ib_min), int(_ib_top),
                       bool(_ib_big), bool(_ib_officials), _ib_secs_key)
            _isnap = st.session_state.get("ib_snap") or {}
            if "df" in _isnap:
                _idf = _isnap.get("df")
                if _idf is None:
                    _idf = pd.DataFrame()
                if _isnap.get("sig") != _ib_sig:
                    st.info("Hunt settings changed. Hit **Scan insider buying** to refresh.")
            else:
                try:
                    _idf = _insider_buy_scan(
                        _dump_asof_key(), int(_ib_days), float(_ib_min),
                        int(_ib_top), bool(_ib_big), bool(_ib_officials),
                        _ib_secs_key)
                except Exception as _ie:
                    _idf = pd.DataFrame()
                    st.error(f"Insider scan failed: {_ie}")
                st.session_state["ib_snap"] = {
                    "df": _idf.copy() if isinstance(_idf, pd.DataFrame)
                    else pd.DataFrame(),
                    "sig": _ib_sig,
                }
            if _idf is None or _idf.empty:
                if _ib_officials:
                    st.info("No Senate, House, or Trump purchases in that window. "
                            "Widen the lookback (180 or 365 days) or clear the "
                            "sector filter.")
                else:
                    st.info("No filings cleared that hunt. Widen the lookback, "
                            "drop the dollar floor, or turn off Big names only.")
            else:
                _idf = _drop_blank_cols(_idf)
                _idf = _with_catalysts(_idf, _ib_cat, safe_key="ib")
                if _idf is None or _idf.empty:
                    st.info(_filter_hid_msg("ib"))
                else:
                    _idf = _stamp_hs(_idf)
                    _n_flag = 0
                    if "Flag" in _idf.columns:
                        _n_flag = int((_idf["Flag"].astype(str).str.strip()
                                       .isin(["—", "-", "", "nan"]) == False).sum())
                    _md_html(
                        f"<div style='background:{_fq_bg()};color:{_fq_ink()};border:1px solid {_fq_line2()};"
                        f"border-left:5px solid #67E8F9;border-radius:10px;"
                        f"padding:10px 14px;margin:8px 0;'>"
                        f"<b>{len(_idf)} name{'s' if len(_idf) != 1 else ''}</b> "
                        f"with recent "
                        f"{'official' if _ib_officials else 'insider'} "
                        f"{'purchases' if _ib_officials else 'buying'}"
                        f"{f' · {_n_flag} flagged' if _n_flag else ''}"
                        f"<span style='color:{_fq_muted()};font-size:12px;'> · "
                        f"{'Senate / House / Trump · one row per filing' if _ib_officials else 'Form 4 + Congress'}"
                        f"{'' if _ib_officials else ' · ranked by recency × size'}</span></div>")
                    _ib_official_view = "Official" in _idf.columns
                    _ib_hide = (("Flag", "Source") if _ib_official_view
                                else ("Party", "State", "Chamber", "Flag", "Source",
                                      "Filing", "Range"))
                    _idf_show = _idf.drop(
                        columns=[c for c in _ib_hide if c in _idf.columns])
                    _ib_order = _price_earn_after_setup(
                        _order_with_cat(
                            [c for c in (
                                ["#", "Official", "Chamber", "Party", "State",
                                 "Ticker", "Asset", "Trade date", "Filed", "Age",
                                 "Delay", "Late", "Bought $", "Range", "Filing", "Price"]
                                if _ib_official_view else
                                ["#", "Ticker", "Name", "Sector", "Filed",
                                 "Age", "Bought $", "Buyers",
                                 "Who", "Role", "Price"])
                             if c in _idf_show.columns],
                            _idf_show),
                        _idf_show)
                    _ibsty = _idf_show.style.format(
                        {k: v for k, v in {
                            "Price": "${:,.2f}",
                            "Bought $": "${:,.0f}",
                            "Age": "{:.0f}d",
                            "Delay": "{:.0f}d",
                        }.items() if k in _idf_show.columns}, na_rep="—")
                    _ibsel = _hub_df(
                        _style_health_setup(_ibsty),
                        width=_DF_WIDTH, hide_index=True,
                        height=_fit_list_height(len(_idf_show)),
                        on_select="rerun", selection_mode="single-row",
                        key="ib_table",
                        column_order=_ib_order or None,
                        column_config={
                            "#": _rank_col_cfg(),
                            **_health_setup_col_cfgs(),
                            **_cat_col_cfgs(),
                            "Official": st.column_config.Column(
                                help="Name on the STOCK Act periodic transaction report."),
                            "Chamber": st.column_config.Column(
                                help="Senate, House, or Executive (Trump)."),
                            "Party": st.column_config.Column(help="Party on the filing."),
                            "State": st.column_config.Column(help="State the official represents."),
                            "Asset": st.column_config.Column(
                                width="medium",
                                help="Security name from the filing — stocks without a "
                                     "ticker, notes, and funds stay listed."),
                            "Trade date": st.column_config.Column(
                                help="When they bought, from the periodic report."),
                            "Filed": st.column_config.Column(
                                help="Filing date — when the buy became public."),
                            "Age": st.column_config.Column(
                                help="Days since that filing. Rank leads with the newest."),
                            "Delay": st.column_config.Column(
                                help="Days from trade date to filing. STOCK Act window is 45 days."),
                            "Late": st.column_config.Column(
                                help="Yes when the filing landed after the 45-day deadline."),
                            "Bought $": st.column_config.Column(
                                help="Midpoint of the STOCK Act amount band, or the Form 4 dollar value."),
                            "Range": st.column_config.Column(
                                help="Reported amount band on the periodic report."),
                            "Buyers": st.column_config.Column(
                                help="Distinct buyers clustered on this ticker."),
                            "Flag": st.column_config.Column(
                                help="Trump, Senate, House, BlackRock, Vanguard, "
                                     "State Street, or Institution."),
                            "Who": st.column_config.Column(
                                help="Buyer names — flagged names first."),
                            "Role": st.column_config.Column(
                                help="Title on the newest filing (CEO, 10% Owner, Senator…)."),
                            "Source": st.column_config.Column(
                                help="Form 4 (OpenInsider / Finviz) and/or Congress periodic reports."),
                            "Filing": st.column_config.LinkColumn(
                                "Filing", display_text="Open PTR",
                                help="House Clerk or Senate eFD periodic transaction report."),
                            "Price": st.column_config.Column(
                                help="Last close in the nightly dump."),
                        })
                    st.caption("👆 Tap a row with a ticker for the chart, cards, "
                               "and company profile below.")
                    _scan_hub_pick_and_show(_ibsel, _idf, "ib_inline", "ibaz",
                                           source="Insider Buying")
        else:
            st.info("Set the hunt, then hit **Scan insider buying**. Nothing is fetched until then.")

        _hub_keep_save("ib", ("ib_",))


    # ── 🏆 Insider Winners — who made money after they bought ────────────
    if _main == "Scan Hub" and _hub == "Insider Winners":
        _hub_title("🏆 Insider Winners", "#9AF7C4")
        _hub_keep_restore("iw", ("iw_",))
        _hub_sec("1 · How a win is counted", "#9AF7C4",
                 "higher close after the horizon")
        with _hub_pill("iw_box"):
            _w1, _w2, _w3 = st.columns(3)
            _iw_who_lbl = _w1.selectbox(
                "Who",
                ["Everyone", "Congress", "Company insiders"],
                key="iw_who",
                help="Congress is the STOCK Act history. Company insiders are "
                     "the last year of large Form 4 buys the public screens publish.",
            )
            _iw_h = _w2.selectbox(
                "Score after",
                [20, 60, 120, 250],
                index=1,
                key="iw_horizon",
                format_func=lambda n: {
                    20: "20 sessions (~1 month)",
                    60: "60 sessions (~3 months)",
                    120: "120 sessions (~6 months)",
                    250: "250 sessions (~1 year)",
                }[int(n)],
                help="Trading sessions in the nightly dump, not calendar days. "
                     "A buy newer than this stays open and is left out of the rate.",
            )
            _iw_min_n = _w3.selectbox(
                "At least this many scored buys",
                [2, 3, 5, 8, 12],
                index=1,
                key="iw_min_n",
                help="Hides one-off buys so the win rate is a record, not a single lucky trade.",
            )
            _s1, _s2 = st.columns(2)
            _iw_floor = _s1.selectbox(
                "Min Form 4 buy",
                [1_000, 25_000, 50_000, 100_000, 250_000],
                index=1,
                key="iw_floor",
                format_func=lambda n: f"${n:,.0f}",
                help="Company filings under this size are dropped. Congress buys stay, "
                     "because those amounts are reported as bands.",
            )
            _iw_sort = _s2.selectbox(
                "Rank by",
                ["Win rate", "Average gain", "Estimated profit", "Most buys"],
                key="iw_sort",
                help="Win rate is wins divided by scored buys. Estimated profit "
                     "is the reported dollars times that percent change.",
            )
        _iw_who_key = {
            "Everyone": "all",
            "Congress": "congress",
            "Company insiders": "form4",
        }[_iw_who_lbl]
        if st.button("🏆 Score the buyers", type="primary", key="iw_go",
                     width="stretch"):
            st.session_state["iw_run"] = True
            st.session_state.pop("iw_snap", None)
            st.session_state.pop("iw_inline_tk", None)
        if st.session_state.get("iw_run"):
            _iw_sig = (int(_iw_h), _iw_who_key, float(_iw_floor))
            _iw_snap = st.session_state.get("iw_snap") or {}
            if "df" in _iw_snap:
                _iw_raw = _iw_snap.get("df")
                if _iw_raw is None:
                    _iw_raw = pd.DataFrame()
                if _iw_snap.get("sig") != _iw_sig:
                    st.info("Score settings changed. Hit **Score the buyers** to refresh.")
            else:
                try:
                    _iw_raw = _insider_win_board(
                        _dump_asof_key(), int(_iw_h), _iw_who_key, float(_iw_floor),
                        "v3")
                except Exception as _we:
                    _iw_raw = pd.DataFrame()
                    st.error(f"Insider scorecard failed: {_we}")
                st.session_state["iw_snap"] = {
                    "df": _iw_raw.copy() if isinstance(_iw_raw, pd.DataFrame)
                    else pd.DataFrame(),
                    "sig": _iw_sig,
                }
            if _iw_raw is None or _iw_raw.empty:
                st.info("No scored buys came back. The filing sources may be "
                        "down, or none of those buys are in the nightly tape.")
            else:
                _iw = _iw_raw[_iw_raw["Buys"] >= int(_iw_min_n)].copy()
                _sort_col = {
                    "Win rate": "Win %",
                    "Average gain": "Avg %",
                    "Estimated profit": "Est. profit $",
                    "Most buys": "Buys",
                }[_iw_sort]
                if _iw.empty:
                    st.info("Nobody has that many scored buys. Lower the minimum.")
                else:
                    _iw = _iw.sort_values(
                        _sort_col, ascending=False, na_position="last")
                    _iw = ce.stamp_rank(_iw.reset_index(drop=True))
                    _top = _iw.iloc[0]
                    _wr = float(_top["Win %"])
                    _tone = "#3fbf7f" if _wr >= 50 else "#9E1B2F"
                    import html as _iw_html
                    _nm = _iw_html.escape(str(_top["Trader"]))
                    _role = _iw_html.escape(str(_top["Role"]))
                    _avg = float(_top["Avg %"])
                    _avg_tone = "#3fbf7f" if _avg > 0 else "#9E1B2F"
                    _md_html(
                        f"<div style='background:{_fq_bg()};color:{_fq_ink()};"
                        f"border:1px solid {_fq_line2()};border-left:5px solid {_tone};"
                        f"border-radius:10px;padding:10px 14px;margin:8px 0;'>"
                        f"<b style='color:{_tone}'>{_nm}</b> "
                        f"<span style='color:{_fq_muted()}'>{_role}</span><br>"
                        f"<b style='color:{_tone}'>{_wr:.1f}% wins</b> · "
                        f"{int(_top['Wins'])}–{int(_top['Losses'])} · "
                        f"average <b style='color:{_avg_tone}'>{_avg:+.1f}%</b> "
                        f"after {int(_iw_h)} sessions"
                        f"<span style='color:{_fq_muted()};font-size:12px;'> · "
                        f"{len(_iw)} people with at least {int(_iw_min_n)} scored buys"
                        f"</span></div>")

                    def _iw_win(v):
                        try:
                            x = float(v)
                        except (TypeError, ValueError):
                            return ""
                        if not np.isfinite(x):
                            return ""
                        if x >= 60:
                            return "color: #3fbf7f; font-weight: 700"
                        if x < 45:
                            return "color: #9E1B2F; font-weight: 700"
                        return "color: #C6A15B; font-weight: 700"

                    def _iw_signed(v):
                        try:
                            x = float(v)
                        except (TypeError, ValueError):
                            return ""
                        if not np.isfinite(x) or x == 0:
                            return ""
                        col = "#3fbf7f" if x > 0 else "#9E1B2F"
                        return f"color: {col}; font-weight: 700"

                    _iw_sty = _iw.style.format(
                        {
                            "Win %": "{:.1f}%",
                            "Avg %": "{:+.1f}%",
                            "Best %": "{:+.1f}%",
                            "Bought $": "${:,.0f}",
                            "Est. profit $": "${:,.0f}",
                        },
                        na_rep="—",
                    ).map(_iw_win, subset=["Win %"]).map(
                        _iw_signed, subset=["Avg %", "Best %", "Est. profit $"])
                    _iw_sel = _hub_df(
                        _iw_sty,
                        width=_DF_WIDTH, hide_index=True,
                        height=_fit_list_height(len(_iw)),
                        on_select="rerun", selection_mode="single-row",
                        key="iw_table",
                        column_order=list(_iw.columns),
                    )
                    st.caption("A win is a higher close after the horizon. "
                               "A flat close counts as a loss. Open buys are "
                               "too new to score. Tap a row to open that "
                               "person's best scored buy.")
                    _scan_hub_pick_and_show(_iw_sel, _iw, "iw_inline", "iwaz",
                                           source="Insider Winners")
        else:
            st.info("Pick who and the horizon, then hit **Score the buyers**. "
                    "Nothing is fetched until then.")
        _hub_keep_save("iw", ("iw_",))


    # ── 🏆 top 20 mega screener ──────────────────────────────────────────
    if _main == "Scan Hub" and _hub == "TOP20":
        _hub_keep_restore("top20", ("top20_", "t20_", "forecast_all_toggle"))
        _t20_macro = "macro only" in str(st.session_state.get("top20_method") or "")
        closes, asof, GAUGE = _scan_macro_inputs("top20", method_macro=_t20_macro)
        _t20_css()
        _t20_title("🏆 Top 20 Scanner")
        _t20_box("One Screener, four brains + macro lenses — scored across "
                 "the ENTIRE market, ~5,700 stocks.", _T20_BLUE)
        try:
            _gauge = GAUGE
        except Exception:
            _gauge = None
        _METHODS = {
            "🌊 Cascade Score": "cascade",
            "🔮 Best Odds": "forecast",
            "🎩 Felix Quality": "felix",
            "🎯 None — macro only": "macro",
        }
        _METHOD_CAPTIONS = [
            "Flow + technicals + quality",
            "Historical odds of gain",
            "Balance sheet, optional lens",
            "Scenario fit only, no flow",
        ]

        _t20_head("1 · How to rank", "#7FD4FF", "pick the engine and the macro lens")
        _d1, _d2 = st.columns(2, gap="medium")
        with _d1:
            with _hub_pill("t20_engine"):
                st.markdown("**Engine**")
                _method_label = st.radio(
                    "Rank stocks by", list(_METHODS), key="top20_method",
                    captions=_METHOD_CAPTIONS, label_visibility="collapsed",
                    help="Pick the engine that orders the list. 'None — macro only' "
                         "ignores market flow entirely and ranks purely on how well a "
                         "quality company fits the scenario you choose.")
        _method = _METHODS[_method_label]

        with _d2:
            with _hub_pill("t20_lens"):
                _pack = _render_macro_lens_block(
                    "top20", asof, closes, _gauge,
                    include_off=(_method != "macro"),
                    felix_mode=(_method == "felix"))
                _lens = _pack["token"]
                _apply_macro = _pack["apply_macro"]
                _override = _pack["override"]
                _lens_txt = _pack["label"]

        _apply_macro = _pack["apply_macro"]
        _override = _pack["override"]
        _lens = _pack["token"]
        if _method == "macro" and _override is None:
            try:
                _override = ce.macro_regime(closes, pressure_gauge=_gauge)["regime"]
            except Exception:
                _override = "base"

        _t20_head("2 · Session and sectors", "#6EE7B7", "where the money is going")
        with _hub_pill("t20_sectors"):
                _t_lb, _t_off, _t_lbl = flow_window_picker("t20")
                _t20_pending = st.session_state.pop("_top20_sectors_pending", None)
                if _t20_pending:
                    st.session_state["top20_sectors"] = _t20_pending
                try:
                    _all_secs = _apex_sector_list(asof)
                except Exception:
                    _all_secs = []
                _hs_now = list(st.session_state.get("_top20_hot_shown") or [])
                _hs1, _hs2 = st.columns([1, 2], gap="medium")
                if _hs1.button("🔥 Use today's hot sectors", key="top20_hot_btn",
                               width="stretch",
                               help="Replace the sector selection with the sectors that "
                                    "received the most money in the last session."):
                    try:
                        _hot = _hot_sectors(asof, 5, _t_lb, _t_off, dump_asof=_dump_asof_key())
                        if _hot:
                            st.session_state["_top20_sectors_pending"] = _hot
                            st.session_state["_top20_hot_shown"] = list(_hot)
                            st.rerun()
                    except Exception as _he:
                        st.caption(f"Hot sectors unavailable: {_he}")
                if _hs_now:
                    _hs2.caption(f"Hottest ({_t_lbl}): " + " · ".join(_hs_now))
                _ms_kw = ({} if "top20_sectors" in st.session_state
                          else {"default": _all_secs})
                _picked_secs = st.multiselect(
                    "Sectors", _all_secs, key="top20_sectors", **_ms_kw,
                    help="Defaults to every sector. Narrow it to focus the scan.")
                _sec_filter = (None if (not _picked_secs or len(_picked_secs) == len(_all_secs))
                               else list(_picked_secs))
                _tf1, _tf2 = st.columns(2, gap="medium")
                _use_flow = _tf1.toggle("Sector-flow tilt in the score", value=True,
                                       key="top20_flow",
                                       help="Adds the sector's money-flow percentile to the "
                                            "cascade score. Turn off for a pure ranking.")
                if _sec_filter:
                    _tf2.caption(f"Scanning {len(_sec_filter)} of {len(_all_secs)} sectors.")
                if st.session_state.get("t20_show_flow"):
                    _where_money_went(asof, _t_lb, _t_off, _t_lbl, _hs_now)
                elif st.button("Show where the money went", key="t20_flow_btn"):
                    st.session_state["t20_show_flow"] = True
                    st.rerun()
        if _method == "felix":
            _use_flow = False
            _sec_filter = None
        _secs_key = tuple(sorted(_sec_filter)) if _sec_filter else ()

        _t20_head("3 · Catalysts and Filters", "#A78BFA")
        _paint_box("t20_run", "#A78BFA")
        with _hub_pill("t20_run"):
            if _method == "forecast":
                _n1, _n2 = st.columns([1, 2], gap="medium")
                _top_n = _n1.selectbox("How many stocks", list(range(20, 55, 5)),
                                       index=0, key="top20_count")
                _scan_all = _n2.toggle(
                    "Scan the entire universe (~5,700 stocks)", value=True,
                    key="forecast_all_toggle",
                    help="ON: forecast every tradeable stock. OFF: a 120-name cascade shortlist.")
            else:
                _scan_all = True
                _top_n = st.selectbox("How many stocks", list(range(20, 55, 5)),
                                      index=0, key="top20_count")

            _t20_cat = _catalysts_section("top20", pill=False, cat_color="#A78BFA")

            _eng_txt = {"cascade": "cascade score", "forecast": "odds of gain",
                        "felix": "the Felix quality checklist",
                        "macro": "scenario fit alone"}[_method]
            _lens_txt = _pack.get("label") or (
                "no macro lens (Felix score only)" if (_method == "felix" and not _apply_macro)
                else "no macro lens" if not _apply_macro
                else "the auto-detected regime" if _lens is None
                else ce.REGIME_NAMES.get(_lens, _lens))
            _rank_filters = _rank_filters_html("top20")
            _rank_banner(
                f"Ranking the top <b>{_top_n}</b> by "
                f"<b style='color:{ACCENT};'>{_eng_txt}</b>, "
                f"through <b style='color:{ACCENT};'>{_lens_txt}</b>"
                f"{f', limited to {len(_sec_filter)} sectors ({_t_lbl})' if (_sec_filter and _method != 'felix') else ''}"
                f"{_rank_filters}"
                f"{'. The Felix score stays the quality checklist' if (_method == 'felix' and _apply_macro) else ''}.")

            _t20_ready = bool(st.session_state.get("top20_go")
                              and (st.session_state.get("t20_inline")
                                   or st.session_state.get("t20_inline_tk")))
            if _t20_ready:
                _b1, _b2 = st.columns([3, 1], gap="medium")
            else:
                _b1, _b2 = st, None
            if _b1.button("🚀 Run scan", type="primary", key="top20_run",
                          width="stretch"):
                st.session_state["top20_go"] = True
                st.session_state["top20_mode"] = _method
                st.session_state["top20_run_secs"] = _secs_key
                st.session_state.pop("t20_live", None)
                st.session_state.pop("top20_snap", None)
            if not st.session_state.get("top20_go"):
                st.info("Hit **Run scan** to build the ranked list. Nothing is fetched until then.")
            elif st.session_state.get("top20_mode") != _method:
                st.info("You changed how stocks are ranked. The list below is the previous "
                        "scan. Hit **Run scan** to rebuild.")
            _now_lens = "off" if not _apply_macro else (_override or "auto")
            _snap_now = st.session_state.get("top20_snap") or {}
            if (st.session_state.get("top20_go")
                    and st.session_state.get("top20_mode") == _method == "felix"
                    and _snap_now.get("mode") == "felix"
                    and _snap_now.get("lens_key") not in (None, _now_lens)):
                st.info("You changed the macro lens. The list below is the previous "
                        "scan. Hit **Run scan** to rebuild.")
            if _t20_ready and _b2.button(
                    "📡 Live prices", key="top20_live", width="stretch",
                    help="Pull live prices for the stocks currently listed — "
                         "Alpaca first, then Yahoo."):
                st.session_state["t20_live"] = True

        def _apply_live(_df):
            """Refresh the on-screen list against live market data (any mode)."""
            if not st.session_state.get("t20_live") or _df is None or _df.empty:
                return _df, None
            try:
                with st.spinner("📡 Fetching live prices (Alpaca → Yahoo)…"):
                    return ce.live_update(_df)
            except Exception as _le:
                st.caption(f"Live update unavailable: {_le}")
                return _df, None

        def _live_fmt(_df, base):
            """Merge live-column formats into a styler format dict when present."""
            f = dict(base)
            if "Live" in _df.columns:
                f["Live"] = "${:,.2f}"
            if "Chg%" in _df.columns:
                f["Chg%"] = "{:+.2f}%"
            return {k: v for k, v in f.items() if k in _df.columns}

        def _live_banner(_meta):
            if not _meta:
                return
            parts = []
            if _meta["alpaca"]:
                parts.append(f"<span style='color:{GREEN};'>{_meta['alpaca']} via Alpaca</span>")
            if _meta["yahoo"]:
                parts.append(f"<span style='color:#7a9ab8;'>{_meta['yahoo']} via Yahoo</span>")
            if _meta["missing"]:
                parts.append(f"<span style='color:{RED};'>{_meta['missing']} unavailable</span>")
            st.markdown(
                f"""<div style="background:{_fq_bg()};color:{_fq_ink()};border:1px solid {_fq_line()};
                border-left:4px solid {GREEN};border-radius:8px;padding:8px 14px;margin:6px 0;">
                <b>📡 Live as of {_meta['stamp']}</b> — {' · '.join(parts)}.
                <span style="color:{_fq_muted()};font-size:12px;">“Live” is the current price;
                “Chg%” is the move since the scan's close.</span></div>""",
                unsafe_allow_html=True)
        if st.session_state.get("top20_go"):
            _t20_head("4 · Results", "#FFD15C", "tap a row for the full profile")
        if st.session_state.get("top20_go") and st.session_state.get("top20_mode") == "forecast":
            _snap = st.session_state.get("top20_snap") or {}
            if _snap.get("mode") == "forecast":
                fc20 = _snap.get("df")
                reg = _snap.get("reg") or {}
                _scan_all = _snap.get("scan_all", _scan_all)
                if fc20 is None:
                    fc20 = pd.DataFrame()
            else:
                try:
                    if _scan_all:
                        _rk = _override or ce.macro_regime(closes, pressure_gauge=_gauge)["regime"]
                        fc20 = _forecast_all(asof, _rk if _apply_macro else None,
                                             0, _t_lb, _t_off, _secs_key)
                        reg = (dict(regime=_override, label=ce.REGIME_LABELS[_override])
                               if _override else ce.macro_regime(closes, pressure_gauge=_gauge))
                        fc20 = fc20.head(int(_top_n))
                    else:
                        fc20, reg = _forecast_scan(asof, _gauge, _override, int(_top_n),
                                                   _apply_macro, 0, _use_flow,
                                                   _t_lb, _t_off, _secs_key)
                except Exception as e:
                    st.error(f"Best-odds scan failed: {e}")
                    fc20, reg = pd.DataFrame(), {}
                st.session_state["top20_snap"] = {
                    "mode": "forecast",
                    "df": fc20.copy() if isinstance(fc20, pd.DataFrame) else pd.DataFrame(),
                    "reg": reg,
                    "scan_all": bool(_scan_all),
                }
            if fc20.empty:
                st.info("No candidates cleared the 300-case forecast minimum this "
                        "run — try again after a data refresh.")
            else:
                st.markdown(f"""<div style="background:{_fq_bg()};color:{_fq_ink()};border:1px solid {_fq_line()};
                    border-left:4px solid {_T20_PURPLE};border-radius:10px;padding:10px 14px;margin:8px 0;">
                    <span style="font-weight:700;">🔮 Best-odds leaderboard — ranked by analog odds of gain</span><br>
                    <span style="color:{_fq_muted()};font-size:12px;">Each stock's look-alike history says how
                    often it finished up over 21 sessions. Sorted by those odds (typical size breaks
                    ties). {'Whole universe (~5,700 stocks).' if _scan_all else 'From a 120-name cascade shortlist.'}
                    Regime: {reg.get('label','—')}.</span></div>""", unsafe_allow_html=True)
                _fc = fc20.copy()
                _fc, _lmeta = _apply_live(_fc)
                _live_banner(_lmeta)
                _fc = _stamp_hs(_with_catalysts(_fc, _t20_cat, safe_key="top20"))
                with st.container(key="t20_tbl_fc"):
                    _fcsel = _hub_df(
                        _style_health_setup(_fc.style.format(_live_fmt(_fc, {
                            "Price": "${:,.2f}", "OddsUp": "{:.0f}%",
                            "Typical": "{:+.1f}%", "PopOdds": "{:.0f}%",
                            "Worst10": "{:+.0f}%", "Best10": "{:+.0f}%",
                            "Cases": "{:,}"}), na_rep="—")
                        .map(lambda v: f"color:{GREEN};font-weight:700" if isinstance(v,(int,float)) and v>=60
                             else (f"color:{RED}" if isinstance(v,(int,float)) and v<50 else ""),
                             subset=["OddsUp"])
                        .map(lambda v: _css_sign(v) if isinstance(v,(int,float)) else "", subset=["Typical"])),
                        width=_DF_WIDTH, hide_index=True, height=740,
                        on_select="rerun", selection_mode="single-row", key="forecast_table",
                        column_order=_order_with_cat(
                            ["Ticker", "Sector", "Price"]
                            + (["Live", "Chg%", "Src"] if "Live" in _fc.columns else [])
                            + ["OddsUp", "Typical"],
                            _fc),
                        column_config={
                            "#": _rank_col_cfg(),
                            **_health_setup_col_cfgs(),
                            **_cat_col_cfgs(),
                            "OddsUp": st.column_config.Column(help="Share of analog look-alike cases that finished HIGHER after 21 sessions. This is what the preset ranks by."),
                            "Typical": st.column_config.Column(help="Median analog outcome — the middle-of-the-pack result. Breaks ties on odds."),
                            "PopOdds": st.column_config.Column(help="Share of analogs that popped +15% or more."),
                            "Worst10": st.column_config.Column(help="10th-percentile analog outcome — the rough worst case (1 in 10 did at least this badly)."),
                            "Best10": st.column_config.Column(help="90th-percentile analog outcome — the rough best case."),
                            "Cases": st.column_config.Column(help="How many historical look-alikes this forecast is built on. 300+ enforced."),
                        })
                st.caption("👆 Tap a row for the chart, cards, and company profile below. "
                           "Highest odds ≠ biggest gain — check the Typical and Worst-10 "
                           "columns before sizing.")
                _scan_hub_pick_and_show(_fcsel, _fc, "t20_inline", "t20az", source="TOP20")

        if st.session_state.get("top20_go") and st.session_state.get("top20_mode") == "macro":
            _snap = st.session_state.get("top20_snap") or {}
            if _snap.get("mode") == "macro":
                _m20 = _snap.get("df")
                _mmeta = _snap.get("meta") or {}
                if _m20 is None:
                    _m20 = pd.DataFrame()
            else:
                try:
                    _m20, _mmeta = _macro_only_scan(asof, _override, int(_top_n),
                                                   _secs_key)
                except Exception as _me:
                    st.error(f"Macro-only scan failed: {_me}")
                    _m20, _mmeta = pd.DataFrame(), {}
                st.session_state["top20_snap"] = {
                    "mode": "macro",
                    "df": _m20.copy() if isinstance(_m20, pd.DataFrame) else pd.DataFrame(),
                    "meta": _mmeta,
                }
            if _m20 is None or _m20.empty:
                st.info("No names cleared the quality bar for this scenario.")
            else:
                st.markdown(f"""<div style="background:{_fq_bg()};color:{_fq_ink()};border:1px solid {_fq_line()};
                    border-left:4px solid {_T20_BLUE};border-radius:10px;padding:10px 14px;margin:8px 0;">
                    <span style="font-weight:700;">🎯 Macro-only: {_mmeta.get('label','')}</span><br>
                    <span style="color:{_fq_muted()};font-size:12px;">Ranked purely on how well a
                    quality company fits this scenario — no cascade flow, no technicals,
                    no analog odds. {_mmeta.get('eligible',0):,} names cleared the quality
                    bar; the book is spread over {_mmeta.get('n_sectors',0)} sectors.</span></div>""",
                    unsafe_allow_html=True)
                _m20, _lmeta = _apply_live(_m20)
                _live_banner(_lmeta)
                _m20 = _stamp_hs(_with_catalysts(_m20, _t20_cat, safe_key="top20"))
                # Fit / MacroFit / Quality / Data stay in the frame (they drive the
                # ranking and the styling) but are hidden from the display
                _mcols = (["Ticker", "Sector", "Price"]
                          + (["Live", "Chg%", "Src"] if "Live" in _m20.columns else [])
                          + ["ROIC", "OE Yield", "P/E", "RevGrowth"])
                with st.container(key="t20_tbl_mc"):
                    _msel = _hub_df(
                        _style_health_setup(_m20.style.format(_live_fmt(_m20, {
                            "Price": "${:,.2f}", "Fit": "{:.1f}", "MacroFit": "{:.2f}",
                            "Quality": "{:.0f}", "ROIC": "{:.1%}", "OE Yield": "{:.1%}",
                            "Piotroski": "{:.0f}", "P/E": "{:.1f}",
                            "RevGrowth": "{:+.0%}"}), na_rep="—")
                        .map(lambda v: f"color:{GREEN};font-weight:600"
                             if isinstance(v, (int, float)) and v > 1.0
                             else (f"color:{RED}" if isinstance(v, (int, float)) and v < 1.0
                                   else ""), subset=["MacroFit"])
                        .map(lambda v: (f"color:{GREEN};font-weight:600" if v == "6/6"
                                        else f"color:{_fq_muted()}"), subset=["Data"])),
                        width=_DF_WIDTH, hide_index=True, height=740,
                        on_select="rerun", selection_mode="single-row", key="macro_table",
                        column_order=_order_with_cat(
                            [c for c in _mcols if c in _m20.columns], _m20),
                        column_config={
                            "#": _rank_col_cfg(),
                            **_health_setup_col_cfgs(),
                            **_cat_col_cfgs(),
                            "Fit": st.column_config.Column(help="Quality score multiplied by this sector's multiplier under the chosen scenario."),
                            "MacroFit": st.column_config.Column(help="The scenario's sector multiplier. Above 1.00 = a sector this regime favours."),
                            "Quality": st.column_config.Column(help="Composite of ROIC, owner-earnings yield, Piotroski, ROIC trend and growth. Missing inputs rank at the bottom."),
                            "Data": st.column_config.Column(help="How many of the 6 fundamental inputs are known."),
                        })
                st.caption("👆 Tap a row for the chart, cards, and company profile below. "
                           "This list answers \"if this scenario is right, who's positioned?\" "
                           "— it says nothing about whether the scenario is actually arriving.")
                _scan_hub_pick_and_show(_msel, _m20, "t20_inline", "t20az", source="TOP20")

        if st.session_state.get("top20_go") and st.session_state.get("top20_mode") == "felix":
            _snap = st.session_state.get("top20_snap") or {}
            if _snap.get("mode") == "felix":
                f20 = _snap.get("df")
                freg = _snap.get("reg") or {}
                if f20 is None:
                    f20 = pd.DataFrame()
            else:
                try:
                    f20, freg = _felix_scan(
                        asof, int(_top_n), bool(_apply_macro), _override, _gauge)
                except Exception as e:
                    st.error(f"Felix scan failed: {e}")
                    f20, freg = pd.DataFrame(), {}
                st.session_state["top20_snap"] = {
                    "mode": "felix",
                    "lens_key": "off" if not _apply_macro else (_override or "auto"),
                    "df": f20.copy() if isinstance(f20, pd.DataFrame) else pd.DataFrame(),
                    "reg": freg if isinstance(freg, dict) else {},
                }
            if not f20.empty:
                _freg = freg if isinstance(freg, dict) else {}
                _flens = _freg.get("regime") not in (None, "", "off")
                if _flens:
                    _why = _esc(" · ".join(str(d) for d in (_freg.get("drivers") or [])))
                    _manual = "manual scenario" in " ".join(
                        str(d) for d in (_freg.get("drivers") or []))
                    _conf = ""
                    if (not _manual) and _freg.get("confirm") is not None:
                        _conf = f" · tape confirm {float(_freg['confirm']):.0%}"
                    _detail = (
                        "The Felix score is still the quality checklist "
                        "(ROIC, owner earnings, Piotroski, trend, growth, P/E ≤ 50). "
                        "The lens only chooses which of those names make this book"
                        + (f" — {_why}" if _why else "")
                        + f". {int(_freg.get('n_sectors') or 0)} sectors in the list{_conf}."
                    )
                    st.markdown(f"""<div style="background:{_fq_bg()};color:{_fq_ink()};border:1px solid {_fq_line()};
                        border-left:4px solid {_T20_GOLD};border-radius:10px;padding:10px 14px;margin:8px 0;">
                        <span style="font-weight:700;">🎩 Felix + lens: {_esc(_freg.get('label',''))}</span><br>
                        <span style="color:{_fq_muted()};font-size:12px;">{_detail}</span></div>""",
                        unsafe_allow_html=True)
                else:
                    st.markdown(f"""<div style="background:{_fq_bg()};color:{_fq_ink()};border:1px solid {_fq_line()};
                        border-left:4px solid {_T20_GOLD};border-radius:10px;padding:10px 14px;margin:8px 0;">
                        <span style="font-weight:700;">🎩 Felix mode — quality checklist leaderboard</span><br>
                        <span style="color:{_fq_muted()};font-size:12px;">Only ~3% of US stocks pass all five
                        tests. Tests column: ROIC ≥ 15% · Piotroski ≥ 7 · OE yield ≥ 4% · ROIC trend
                        improving (the P/E ≤ 50 gate already filtered everyone here).</span></div>""",
                        unsafe_allow_html=True)
                _f = f20.copy()
                _f, _lmeta = _apply_live(_f)
                _live_banner(_lmeta)
                _f = _stamp_hs(_with_catalysts(_f, _t20_cat, safe_key="top20"))
                _ffmt = {
                    "Price": "${:,.2f}", "Felix": "{:.1f}",
                    "ROIC": "{:.1%}", "OE Yield": "{:.1%}",
                    "Piotroski": "{:.0f}", "ROIC Trend": "{:+.2f}",
                    "P/E": "{:.1f}", "RevGrowth": "{:+.0%}",
                }
                if "MacroFit" in _f.columns:
                    _ffmt["MacroFit"] = "{:.2f}"
                _fsty = _f.style.format(_live_fmt(_f, _ffmt), na_rep="—")
                _fsty = _fsty.map(lambda v: _css_sign(v - 0.15, dead=0.0) if isinstance(v, float) else "",
                                  subset=["ROIC"])
                _fsty = _fsty.map(lambda v: f"color:{GREEN};font-weight:600" if v == "4/4"
                                  else (f"color:{_fq_muted()}" if v in ("2/4", "3/4") else f"color:{RED}"),
                                  subset=["Tests"])
                _fsty = _fsty.map(lambda v: (f"color:{GREEN};font-weight:600" if v == "6/6"
                                             else (f"color:{RED};font-weight:600"
                                                   if isinstance(v, str) and v[:1] in "0123"
                                                   else f"color:{_fq_muted()}")), subset=["Data"])
                if "MacroFit" in _f.columns:
                    _fsty = _fsty.map(
                        lambda v: f"color:{GREEN};font-weight:600"
                        if isinstance(v, (int, float)) and v > 1.0
                        else (f"color:{RED}" if isinstance(v, (int, float)) and v < 1.0 else ""),
                        subset=["MacroFit"])
                _fcols = (["Ticker", "Sector", "Price"]
                          + (["Live", "Chg%", "Src"] if "Live" in _f.columns else [])
                          + (["Felix", "MacroFit"] if "MacroFit" in _f.columns else [])
                          + ["ROIC", "OE Yield", "ROIC Trend",
                             "P/E", "RevGrowth"])
                _fsty = _style_health_setup(_fsty)
                _fcfg = {
                    "#": _rank_col_cfg(),
                    **_health_setup_col_cfgs(),
                    **_cat_col_cfgs(),
                    "Felix": st.column_config.Column(help="Weighted checklist score, mirroring the screener preset exactly: ROIC x5, OE Yield x4, Piotroski x4, ROIC Trend x2, growth x1 each — percentile-ranked, P/E-gated. The macro lens does not change this number."),
                    "MacroFit": st.column_config.Column(help="This sector's multiplier under the lens. Above 1.00 means the playbook favors the sector. It changes who makes the list, not the Felix score."),
                    "Tests": st.column_config.Column(help="How many of the four measurable quality bars this stock clears. A missing input can never pass a test."),
                    "Data": st.column_config.Column(help="How many of the 6 Felix inputs (ROIC, OE yield, Piotroski, ROIC trend, revenue growth, earnings growth) this stock actually has. Missing inputs rank at the BOTTOM, never as average."),
                    "OE Yield": st.column_config.Column(help="Owner-earnings yield — real cash generated relative to price. Revenue is vanity, cash is sanity."),
                    "ROIC Trend": st.column_config.Column(help="Direction of return on capital — a real moat keeps returns from eroding."),
                }
                with st.container(key="t20_tbl_fx"):
                    _fsel = _hub_df(
                        _fsty,
                        width=_DF_WIDTH, hide_index=True, height=740,
                        on_select="rerun", selection_mode="single-row", key="felix_table",
                        column_order=_order_with_cat(
                            [c for c in _fcols if c in _f.columns], _f),
                        column_config=_fcfg)
                st.caption("👆 Tap a row for the chart, cards, and company profile below.")
                _scan_hub_pick_and_show(_fsel, _f, "t20_inline", "t20az", source="TOP20")
        if st.session_state.get("top20_go") and st.session_state.get("top20_mode", "cascade") == "cascade":
            _snap = st.session_state.get("top20_snap") or {}
            if _snap.get("mode") == "cascade":
                t20 = _snap.get("df")
                reg = _snap.get("reg") or {}
                if t20 is None:
                    t20 = pd.DataFrame()
            else:
                try:
                    t20, reg = _mega_scan(asof, _gauge, _override, int(_top_n),
                                          _apply_macro, 0, _use_flow,
                                          _t_lb, _t_off, _secs_key)
                except Exception as e:
                    st.error(f"Scan failed: {e}")
                    t20, reg = pd.DataFrame(), {}
                st.session_state["top20_snap"] = {
                    "mode": "cascade",
                    "df": t20.copy() if isinstance(t20, pd.DataFrame) else pd.DataFrame(),
                    "reg": reg,
                }
            if not t20.empty:
                st.markdown(f"""<div style="background:{_fq_bg()};color:{_fq_ink()};border:1px solid {_fq_line()};
                    border-left:4px solid {ACCENT};border-radius:10px;padding:10px 14px;margin:8px 0;">
                    <span style="font-weight:700;">{'🎛 Scenario override' if _override else '📡 Detected regime'}: {reg['label']}</span><br>
                    <span style="color:{_fq_muted()};font-size:12px;">Detected from: {' · '.join(reg['drivers'])}
                    {('· hot waves: ' + ', '.join(reg['hot_nodes'][:5])) if reg.get('hot_nodes') else '· no waves firing (tailwind pillar neutral)'}
                    {(' · tape confirm ' + f"{float(reg['confirm']):.0%}") if reg.get('confirm') is not None and _apply_macro and not _override else ''}</span>
                    </div>""", unsafe_allow_html=True)
                _t = t20.copy()
                _t, _lmeta = _apply_live(_t)
                _live_banner(_lmeta)
                for _cc in (getattr(ce, "CAT_UP_COL", "▲ Up"),
                            getattr(ce, "CAT_DOWN_COL", "▼ Down"), "Catalysts"):
                    if _cc in _t.columns:
                        _t = _t.drop(columns=[_cc])
                _t = _stamp_hs(_with_catalysts(_t, _t20_cat, safe_key="top20"))
                with st.container(key="t20_tbl_cs"):
                    _sel20 = _hub_df(
                        _style_health_setup(_t.style.format(_live_fmt(_t, {
                            "Price": "${:,.2f}", "Score": "{:.1f}", "Tech": "{:.0f}",
                            "Quality": "{:.0f}", "Tailwind": "{:.0f}", "MacroFit": "{:.2f}",
                            "Piotroski": "{:.0f}", "RevGrowth": "{:+.0%}",
                            "RVOL": "{:.2f}x", "RangePos": "{:.0%}"}), na_rep="—")
                        .map(lambda v: f"color:{ACCENT};font-weight:700"
                             if isinstance(v, (int, float)) and len(_t) and v >= _t.Score.iloc[min(4, len(_t) - 1)]
                             else "", subset=["Score"])
                        .map(lambda v: _css_sign(v - 50, dead=10) if isinstance(v, (int, float)) else "",
                             subset=["Tech", "Quality", "Tailwind"])
                        .map(lambda v: (f"color:{GREEN};font-weight:600" if v == "5/5"
                                        else (f"color:{RED};font-weight:600"
                                              if isinstance(v, str) and v[:1] in "012"
                                              else f"color:{_fq_muted()}")), subset=["Data"])),
                        width=_DF_WIDTH, hide_index=True, height=740,
                        on_select="rerun", selection_mode="single-row", key="top20_table",
                        column_order=_order_with_cat(
                            ["Ticker", "Sector", "Price"]
                            + (["Live", "Chg%", "Src"] if "Live" in _t.columns else [])
                            + ["Data", "RevGrowth", "RVOL",
                               "RangePos"],
                            _t),
                        column_config={
                            "#": _rank_col_cfg(),
                            **_health_setup_col_cfgs(),
                            **_cat_col_cfgs(),
                            "Score": st.column_config.Column(help="Combined score: 42% technicals + 23% quality + 29% cascade tailwind + 6% catalysts, multiplied by the macro-regime sector fit."),
                            "Tech": st.column_config.Column(help="IGNITION technical percentile: momentum, range position, relative volume, trend, RSI sweet spot, MACD."),
                            "Quality": st.column_config.Column(help="Macro-simulator quality DNA: Piotroski, golden cross, ROIC, revenue & earnings growth."),
                            "Tailwind": st.column_config.Column(help="Cascade engine: how strongly the currently-firing waves historically push THIS stock over the next week (percentile)."),
                            "MacroFit": st.column_config.Column(help="Regime sector multiplier from the macro simulator's playbook — >1 means this sector historically leads in the current regime."),
                            "RevGrowth": st.column_config.Column(help="YoY revenue growth from the nightly dump."),
                            "RVOL": st.column_config.Column(help="5-day vs 63-day average volume."),
                            "RangePos": st.column_config.Column(help="Position in the 63-day range — 100% = at the highs."),
                            "Data": st.column_config.Column(
                                help="How many of the 5 quality inputs (Piotroski, ROIC, "
                                     "revenue growth, earnings growth, golden cross) this "
                                     "stock actually has data for. Missing inputs now rank "
                                     "at the BOTTOM, never as average — but a low count "
                                     "still means the Quality pillar knows less about this "
                                     "name. 5/5 = fully known."),
                        })
                st.caption("👆 Tap a row for the chart, cards, and company profile below. "
                           "Scores refresh with the nightly dump; the tailwind and regime "
                           "refresh live.")
                _scan_hub_pick_and_show(_sel20, _t, "t20_inline", "t20az", source="TOP20")

                # ── catalyst key ──────────────────────────────────────────
                def _krow(tag, desc):
                    return (f"<div style='display:flex;gap:8px;font-size:12px;line-height:1.9;'>"
                            f"<span style='min-width:118px;font-weight:600;'>{tag}</span>"
                            f"<span style='color:{_fq_muted()};'>{desc}</span></div>")
                if _t20_cat:
                    with st.expander("🔑 Catalyst key", expanded=False):
                        st.markdown(f"""<div style="background:{_fq_bg()};color:{_fq_ink()};border:1px solid {_fq_line()};
                        border-left:4px solid {_T20_PURPLE};border-radius:10px;padding:12px 16px;margin-top:6px;">
                        <div style="color:{ACCENT};font-size:11px;letter-spacing:1px;text-transform:uppercase;margin:4px 0 2px;">
                          Up — dump-backed (walk-forward on the nightly gz)</div>
                        {_krow("💥 WASH OUT +8", "new 63-day low — mean-reversion (+0.9% / 5d, +1.5% / 21d)")}
                        {_krow("📈 EARN ↑ +4", "dump earnings growth ≥ 25% (+0.4% / 5d, +1.5% / 21d)")}
                        {_krow("🚀 BREAKOUT +3", "close at a 63-day high (+0.6% / 21d)")}
                        {_krow("🤝 M&amp;A +6 / 💊 FDA +5 / 🔗 DEAL +3", "news on the finalists (not dump-timed)")}
                        <div style="color:{ACCENT};font-size:11px;letter-spacing:1px;text-transform:uppercase;margin:8px 0 2px;">
                          Down — dump-backed</div>
                        {_krow("🩸 SELL OFF −12", "2.5x volume and a 4%+ down day (−3.0% / 5d, −5.3% / 21d)")}
                        {_krow("🎈 GAP UP −8", "opened 3%+ through prior close — the chase fades (−1.2% / 5d)")}
                        {_krow("💸 OFFERING −8 / ⚖️ LEGAL −5", "dilution or litigation in the news")}
                        {_krow("🩳 SQUEEZE −3", "15%+ short while price is already up — crowded, lagged")}
                        <div style="color:{_fq_muted()};font-size:11px;margin-top:6px;">
                          Tape flags are scored across the whole dump. News tags are fetched for the final 20.</div>
                        </div>""", unsafe_allow_html=True)
                with st.container(key="t20_help"):
                    with st.expander("❓ How the Top 20 is chosen"):
                        st.markdown(
                            "- **Universe:** every tradeable stock in the nightly dump — all "
                            "markets, price ≥ $3, median dollar volume ≥ $2M.\n"
                            "- **Tech (42%)** — the IGNITION signal stack, computed fresh from "
                            "the dump's full OHLCV: 63-day momentum, range position, relative "
                            "volume, above-50MA, RSI sweet spot (45-65), MACD bull cross.\n"
                            "- **Quality (23%)** — the macro simulator's stock-picking DNA: "
                            "Piotroski, golden cross, ROIC, revenue and earnings growth.\n"
                            "- **Catalysts (signed, dump-backed)** — wash-out at 63-day lows "
                            "(+), earn growth (+), breakout (+), volume selloff (−), "
                            "gap-up fade (−), crowded squeeze (−). Weights are 5-day "
                            "excess vs the liquid universe on the nightly gz "
                            "(2025-08 → 2026-10). News M&A / FDA / deal / legal / "
                            "offering tags are fetched for the final 20.\n"
                            "- **Tailwind (29%)** — the cascade engine: for every node wave "
                            "firing right now, each stock's historical lagged response, summed. "
                            "Stocks the current waves are already traveling toward score high.\n"
                            "- **× MacroFit** — the whole score is multiplied by the sector's "
                            "regime multiplier, translated from the macro simulator's six-"
                            "regime playbook (QE / stagflation / melt-up / shock / strong "
                            "dollar / base) detected from live oil, dollar, VIX, and the "
                            "pressure gauge.\n\n"
                            "It's a ranking, not a prophecy — validate ideas in Stock Lookup's "
                            "analog forecast before acting. Not investment advice.")

        _hub_keep_save("top20", ("top20_", "t20_", "forecast_all_toggle"))


    # ── ⚡ APEX FLOW screener ────────────────────────────────────────────
    if _main == "Scan Hub" and _hub == "Apex Flow":
        _hub_title("⚡ Apex Flow", "#7FD4FF")
        _hub_keep_restore("apex", ("apex_",))
        if (st.session_state.get("apex_ui_mode") == "Advanced"
                and _lens_wants_nodes("apex")):
            closes, asof, GAUGE = _scan_macro_inputs("apex")
        else:
            closes, asof = _try_closes_for_scan()
            GAUGE = None
        if _APEX_ERR:
            # NOTE: never st.stop() inside a tab — Streamlit halts the WHOLE script,
            # so Pressure / Sentinels / Forced Flows / Validation Lab / Guide would
            # never render either. Scope the failure to this tab instead.
            st.error(f"⚠️ **APEX FLOW module missing** — {_APEX_ERR}. Push "
                     "**apex_flow.py** alongside app.py and cascade_engine.py, "
                     "then reboot the app. The rest of the app still works.")

        else:
            _hub_sec("1 · Mode", "#FFD15C", "basic runs the default scan")
            with _hub_pill("apex_mode_box"):
                _mode = st.radio(
                    "Mode", ["Basic", "Advanced"], horizontal=True, key="apex_ui_mode",
                    label_visibility="collapsed",
                    help="Basic runs the default scan. Advanced shows every filter.")
            _advanced = _mode == "Advanced"
            _tf_names = list(af.TIMEFRAMES)

            if _advanced:
                st.caption("The APEX FLOW indicator, run across the whole market. Same 0-100 "
                           "conviction score as the TradingView script — risk gate 35 + range "
                           "position 25 + value-area structure 15 + regime 15 + trend quality 10 "
                           "— so anything that ranks here looks identical on your chart.")

                _hub_sec("2 · Timeframe and score", "#7FD4FF", "bars and the conviction gate")
                with _hub_pill("apex_tf_box"):
                    _ac1, _ac2, _ac3 = st.columns([2, 1, 1], vertical_alignment="bottom")
                    _tf = _ac1.radio("Timeframe", _tf_names, key="apex_tf", horizontal=True,
                                     help="1 Day is the only timeframe the score was validated on. "
                                          "Lower timeframes rescale the volatility thresholds "
                                          "correctly, but the edge itself is unproven there — see "
                                          "the badge below.")
                    _meta = af.TIMEFRAMES[_tf]
                    _top_n = _ac2.number_input("Show top", 10, 200, 30, step=10, key="apex_top")
                    _min_score = _ac3.slider("Min score", 0, 100, 80, step=5, key="apex_minscore",
                                             help="80 is the tested gate. Lower it to see more names.")

                if _meta["validated"]:
                    st.markdown(f"""<div style="background:#0d2215;border:1px solid #1e6b35;
                        border-left:4px solid {GREEN};border-radius:10px;padding:11px 16px;margin:8px 0 6px;">
                        <span style="font-weight:800;color:#3fbf7f;">VALIDATED TIMEFRAME</span>
                        <span style="color:{_fq_ink()};font-size:13px;margin-left:8px;">
                        Daily bars, 984 held-out tickers: the score ≥ 80 + CALM + RS gate produced a
                        <b>60.2% win rate</b> and a <b>4.28%</b> chance of a &gt;10% loss over 20 sessions,
                        against a 50.7% baseline.</span></div>""", unsafe_allow_html=True)
                else:
                    _sc = af.tf_scale(_meta["bars_per_day"])
                    st.markdown(f"""<div style="background:#1a1500;border:1px solid #907020;
                        border-left:4px solid #d0b040;border-radius:10px;padding:11px 16px;margin:8px 0 6px;">
                        <span style="font-weight:800;color:#d0b040;">UNVALIDATED TIMEFRAME</span>
                        <span style="color:{_fq_ink()};font-size:13px;margin-left:8px;">
                        The volatility thresholds are rescaled correctly for {_tf} bars
                        (CALM ≤ <b>{af.VOL_CALM_D*_sc:.2f}%</b>, HIGH &gt; <b>{af.VOL_HIGH_D*_sc:.2f}%</b>
                        instead of the daily 2.50% / 4.00%), so the gate still filters. But the
                        60% win rate was measured on <b>daily</b> bars only. On {_tf} bars the
                        20-bar range and 50-bar profile cover a few hours of microstructure, not a
                        swing — treat these as candidates to chart, not a proven edge.</span></div>""",
                        unsafe_allow_html=True)
            _picked_secs = []
            _sec_filter = None
            _require_calm = True
            _apply_rs = True
            _min_price = 5.0
            _min_dv = 5.0
            _uni_n = None
            if not _advanced:
                _tf = _tf_names[0]
                _meta = af.TIMEFRAMES[_tf]
                _top_n = 30
                _min_score = 80

            if _advanced:
                _hub_sec("3 · Macro lens", "#C8F542", "tilt names that already passed")
                with _hub_pill("apex_lens_box"):
                    _ax_pack = _render_macro_lens_block(
                        "apex", asof, closes, GAUGE,
                        help_extra=" The lens NEVER changes the APEX score or the CALM/RS "
                                   "gates — it only re-orders the names that already passed them.")
            else:
                _ax_pack = {
                    "token": "off", "apply_macro": False, "override": None,
                    "regkey": None, "confirm": 1.0, "tilts": None,
                    "label": "no macro lens",
                }
            _ax_lens = _ax_pack["token"]
            _ax_tilts = _ax_pack["tilts"]
            _ax_confirm = _ax_pack["confirm"]

            if _advanced:
                _ap_pending = st.session_state.pop("_apex_sectors_pending", None)
                if _ap_pending:
                    st.session_state["apex_sectors"] = _ap_pending
                try:
                    _all_secs = _apex_sector_list(asof)
                except Exception:
                    _all_secs = []
                _hub_sec("4 · Session and sectors", "#6EE7B7", "where the money is going")
                with _hub_pill("apex_sectors_box"):
                    _a_lb, _a_off, _a_lbl = flow_window_picker("apex")
                    _hs1, _hs2 = st.columns([1, 3])
                    if _hs1.button("🔥 Use today's hot sectors", key="apex_hot",
                                   width="stretch",
                                   help="Replace the sector selection with the sectors that "
                                        "received the most money in the last session."):
                        try:
                            _hot = _hot_sectors(asof, 5, _a_lb, _a_off, dump_asof=_dump_asof_key())
                            if _hot:
                                st.session_state["_apex_sectors_pending"] = _hot
                                st.rerun()
                        except Exception as _he:
                            st.caption(f"Hot sectors unavailable: {_he}")
                    _hs_now = []
                    try:
                        _hs_now = _hot_sectors(asof, 5, _a_lb, _a_off, dump_asof=_dump_asof_key())
                        if _hs_now:
                            _hs2.caption(f"🔥 Hottest ({_a_lbl}): " + " · ".join(_hs_now))
                    except Exception:
                        pass

                    _ms_kw = ({} if "apex_sectors" in st.session_state
                              else {"default": _all_secs})
                    _picked_secs = st.multiselect(
                        "Sectors", _all_secs, key="apex_sectors", **_ms_kw,
                        help="Defaults to every sector. Narrow it to focus the scan — the "
                             "top-N cut is applied WITHIN your selection, so you always get a "
                             "full list from the sectors you picked, not leftovers from a "
                             "whole-market ranking.")
                    _sec_filter = (None if (not _picked_secs or len(_picked_secs) == len(_all_secs))
                                   else _picked_secs)
                    if _sec_filter:
                        st.caption(f"🎯 Scanning {len(_sec_filter)} of {len(_all_secs)} sectors.")
                    _where_money_went(asof, _a_lb, _a_off, _a_lbl, _hs_now)

            _sec_key = (tuple(sorted(_picked_secs)), str(_ax_lens))
            _hub_sec("5 · Catalysts and Filters", "#A78BFA")
            _apex_cat = _catalysts_section("apex", cat_color="#A78BFA", pill_key="apex_cat_box")
            if _advanced:
                with st.expander("⚙️ Filters"):
                    _f1, _f2, _f3, _f4 = st.columns(4)
                    _require_calm = _f1.checkbox("CALM volatility only", True, key="apex_calm",
                        help="The validated configuration. Off = also allow NORMAL-volatility names.")
                    _apply_rs = _f2.checkbox("Relative-strength filter", True, key="apex_rs",
                        help="Keep only names tracking within ±3% of SPY over 20 bars. Lifted the "
                             "win rate from 54.9% to 60.2% in testing.")
                    _min_price = _f3.number_input("Min price $", 1.0, 500.0, 5.0, step=1.0, key="apex_px")
                    _min_dv = _f4.number_input("Min $ volume (M)", 0.0, 500.0, 5.0, step=1.0,
                        key="apex_dv", help="Median daily dollar volume. The CALM gate rewards low "
                             "volatility, and a stock that barely trades satisfies that trivially — "
                             "this keeps dead microcaps out of the results.")
                    if not _meta["validated"]:
                        _uni_n = st.slider("Intraday universe size (most liquid N)", 50, 1000, 300,
                            step=50, key="apex_uni",
                            help="Intraday bars are fetched per symbol, so the scan runs on the N "
                                 "most liquid names rather than all ~5,700. Larger = slower.")
                    else:
                        _uni_n = None
            _apex_sig = (
                str(_tf), _sec_key, float(_min_score), int(_top_n),
                bool(_require_calm), bool(_apply_rs), float(_min_price),
                float(_min_dv), bool(_meta["validated"]),
                int(_uni_n) if _uni_n is not None else 0,
            )
            _ax_lens_txt = _ax_pack.get("label") or "no macro lens"
            _ax_gates = []
            if _require_calm:
                _ax_gates.append("CALM")
            if _apply_rs:
                _ax_gates.append("RS")
            _ax_gate_txt = (f", {' + '.join(_ax_gates)} gates" if _ax_gates else "")
            _ax_sec_txt = (f", limited to {len(_sec_filter)} sectors"
                           if _sec_filter else "")
            _rank_banner(
                f"Ranking the top <b>{int(_top_n)}</b> by "
                f"<b style='color:{ACCENT};'>APEX score</b> ≥ {int(_min_score)}, "
                f"through <b style='color:{ACCENT};'>{_esc(_ax_lens_txt)}</b>, "
                f"{_esc(_tf)} bars{_ax_gate_txt}{_ax_sec_txt}"
                f"{_rank_filters_html('apex')}.",
                "#7FD4FF")
            _go = st.button("⚡ Run APEX scan", key="apex_go", type="primary", width="stretch")
            if _go:
                st.session_state["apex_run"] = True
                st.session_state["apex_run_tf"] = _tf
                st.session_state["apex_run_secs"] = _sec_key
                st.session_state.pop("apex_snap", None)

            if st.session_state.get("apex_run"):
                _asnap = st.session_state.get("apex_snap") or {}
                if "df" in _asnap:
                    _res = _asnap.get("df")
                    _src = _asnap.get("src", "")
                    if _res is None:
                        _res = pd.DataFrame()
                    if _asnap.get("sig") != _apex_sig:
                        st.info("Filters changed since this list. Hit **Run APEX scan** to refresh.")
                else:
                    try:
                        with st.spinner(f"Scoring on {_tf} bars…"):
                            if _meta["validated"]:
                                _res = af.scan_daily(
                                    min_price=float(_min_price), min_dollar_vol=float(_min_dv) * 1e6,
                                    require_calm=_require_calm, min_score=float(_min_score),
                                    top=int(_top_n), apply_rs=_apply_rs,
                                    only_sectors=_sec_filter, macro_tilts=_ax_tilts,
                                    macro_confirm=_ax_confirm)
                                _src = ("nightly dump · whole market" if not _sec_filter
                                        else f"nightly dump · {len(_sec_filter)} sector"
                                             f"{'s' if len(_sec_filter) != 1 else ''}")
                            else:
                                _uni, _secmap = af.liquid_universe(
                                    int(_uni_n), float(_min_price), only_sectors=_sec_filter)
                                _res = af.scan_intraday(
                                    _tf, _uni, require_calm=_require_calm,
                                    min_score=float(_min_score), top=int(_top_n),
                                    sectors=_secmap, apply_rs=_apply_rs,
                                    macro_tilts=_ax_tilts, macro_confirm=_ax_confirm)
                                _src = (f"Alpaca {_meta['alpaca']} bars · top {_uni_n} by liquidity"
                                        + (f" · {len(_sec_filter)} sectors" if _sec_filter else ""))
                    except Exception as e:
                        _res, _src = pd.DataFrame(), ""
                        st.error(f"Scan failed: {e}")
                    st.session_state["apex_snap"] = {
                        "df": _res.copy() if isinstance(_res, pd.DataFrame) else pd.DataFrame(),
                        "src": _src,
                        "tf": _tf,
                        "sig": _apex_sig,
                    }

                if _res is None or _res.empty:
                    if _meta["validated"]:
                        st.warning("No names passed. Loosen the filters — drop the min score, "
                                   "or turn off the RS filter.")
                    else:
                        st.warning("No intraday results. This needs **Alpaca API keys** in "
                                   "`.streamlit/secrets.toml` (`ALPACA_API_KEY` / "
                                   "`ALPACA_SECRET_KEY`) — the nightly dump is daily-only, so "
                                   "intraday bars come from Alpaca. If keys are set, try a "
                                   "larger universe or a looser min score.")
                else:
                    _show = _with_catalysts(_res.copy(), _apex_cat, safe_key="apex")
                    if _show is None or _show.empty:
                        st.info(_filter_hid_msg("apex"))
                    else:
                        _m1, _m2, _m3 = st.columns(3)
                        _m1.metric("Names found", len(_show))
                        _m2.metric("Top score", f"{_show['Score'].max():.1f}")
                        _m3.metric("Median vol", f"{_show['Vol%'].median():.2f}%")
                        st.caption(f"Source: {_src} · scored {asof if _meta['validated'] else 'live'}")
                        _ax_hide = {"Data", "Score", "Risk"}
                        _ax_view = _stamp_hs(
                            _show.drop(columns=[c for c in _ax_hide if c in _show.columns]))
                        _sel_ax = _hub_df(
                            _style_health_setup(_ax_view.style.format({
                                k: v for k, v in {
                                    "Adj": "{:.1f}", "Macro": "{:.2f}",
                                    "Price": "${:,.2f}", "Vol%": "{:.2f}%",
                                    "RangePos": "{:.0f}%", "RS": "{:+.2f}%",
                                    "POC": "${:,.2f}", "VAL": "${:,.2f}", "VAH": "${:,.2f}",
                                }.items() if k in _ax_view.columns}, na_rep="—")
                            .map(lambda v: (f"color:{GREEN};font-weight:600" if v == "BELOW VALUE"
                                            else (f"color:{_fq_muted()}" if v == "IN VALUE"
                                                  else "color:#b565f3")), subset=["ValueArea"])
                            .map(lambda v: _css_sign(-abs(v) + 3, dead=0) if isinstance(v, (int, float))
                                 else "", subset=["RS"])),
                            width=_DF_WIDTH, hide_index=True,
                            height=_fit_list_height(len(_ax_view)),
                            on_select="rerun", selection_mode="single-row", key="apex_table",
                            column_order=_order_with_cat(
                                ["#", "Ticker", "Sector"]
                                + (["Macro", "Adj"] if "Adj" in _ax_view.columns else [])
                                + ["Vol%",
                                   "RangePos", "ValueArea", "Regime", "RS", "Price",
                                   "VAL", "POC", "VAH"],
                                _ax_view),
                            column_config={
                                "#": _rank_col_cfg(),
                                **_health_setup_col_cfgs(),
                                **_cat_col_cfgs(),
                                "Vol%": st.column_config.Column(help="20-bar realized volatility, this timeframe's own scale."),
                                "RangePos": st.column_config.Column(help="Position in the 20-bar range. 0% = at the lows. Lower scores better."),
                                "ValueArea": st.column_config.Column(help="Price vs the 50-bar volume profile. BELOW VALUE scores best (15 pts)."),
                                "Regime": st.column_config.Column(help="5-factor trend tally. Context — trend direction showed no forward edge in testing."),
                                "RS": st.column_config.Column(help="20-bar return minus SPY's. The filter keeps ±3% — the middle of the pack."),
                                "VAL": st.column_config.Column(help="Value area low."),
                                "POC": st.column_config.Column(help="Point of control — the heaviest-volume price level."),
                                "VAH": st.column_config.Column(help="Value area high."),
                            })
                        st.caption("👆 Tap a row for the chart, cards, and company profile below.")
                        st.download_button("⬇ Download CSV", _show.to_csv(index=False),
                                           f"apex_flow_{_tf.replace(' ','')}_{asof}.csv",
                                           "text/csv", key="apex_csv")
                        _scan_hub_pick_and_show(_sel_ax, _show, "apex_inline", "apexaz",
                                               source="Apex Flow")
            else:
                st.info("Hit **Run APEX scan** to build the list. Nothing is fetched until then.")

        _hub_keep_save("apex", ("apex_",))

    if _main == "Dividend Calender":
        _hub_title("📅 Dividend Calender", "#6EE7B7")
        if _DC_ERR is not None or render_dividend_calendar_tab is None:
            st.error(f"Dividend Calender failed to load: {_DC_ERR}")
        else:
            render_dividend_calendar_tab()
            _dc_tk = str(st.session_state.get("dc_pick") or "").strip().upper()
            if _dc_tk and _dc_tk.lower() not in ("nan", "none", "—", "-"):
                asof = _dump_asof_key()
                st.session_state["lk_tk"] = _dc_tk
                _render_lookup_stack(_dc_tk, "dc_detail", "dcaz")

    if _main == "Nerd Hub":
        _hub_title("🤓 Nerd Hub", "#C8F542")
        if _CH_ERR is not None or render_charts_tab is None:
            st.error(f"Nerd Hub failed to load: {_CH_ERR}")
        else:
            render_charts_tab()

    if _main == "Crypto Copycat":
        _hub_title("₿ Crypto Copycat", "#F0A6FF")
        if render_crypto_copycat_tab is None and _CC_ERR is None:
            try:
                _cc = _load_local_mod("crypto_copycat")
                render_crypto_copycat_tab = _cc.render_crypto_copycat_tab
            except Exception as _cce:
                render_crypto_copycat_tab, _CC_ERR = None, _cce
        if _CC_ERR is not None or render_crypto_copycat_tab is None:
            st.error(f"Crypto Copycat failed to load: {_CC_ERR}")
        else:
            render_crypto_copycat_tab()

        # ── 🧪 macro simulator (the original, embedded whole) ────────────────
    if _main == "Macro Sim":
        _hub_title("🌐 Macro Sim", "#2DD4BF")
        _try_closes()
        if GAUGE is None:
            GAUGE = _gauge()
        st.caption("Preset buttons scope the playbook, dump Top 20, and your "
                   "watchlist to that scenario. Live Market follows the sliders; "
                   "the dump ranking is the same quality × sector-tilt math as "
                   "Scan Hub's Macro-only scan.")
        _reg_live = None
        try:
            _reg_live = ce.macro_regime(closes, pressure_gauge=GAUGE)
            st.markdown(f"""<div style="background:{_fq_bg()};color:{_fq_ink()};border:1px solid {_fq_line()};
                border-left:4px solid {ACCENT};border-radius:10px;padding:10px 14px;margin-bottom:8px;">
                <span style="font-weight:700;">📡 Live regime (app-detected): {_reg_live['label']}</span><br>
                <span style="color:{_fq_muted()};font-size:12px;">From: {' · '.join(_reg_live['drivers'])} —
                Live Market in the simulator uses this weather. Other tabs are what-ifs.</span>
                <br><span style="color:{_fq_muted()};font-size:12px;">🏛 <b>Bond check:</b>
                {_esc(ce.bond_master_switch(closes).get('warning','—'))} — the simulator's
                rate sliders move the same lever, so set them consistently with what
                credit is actually doing.</span></div>""",
                unsafe_allow_html=True)
        except Exception:
            pass
        try:
            _sim_path = os.path.join(_bundle_dir(), "macro_simulator.html")
            if not os.path.exists(_sim_path):
                raise FileNotFoundError(_sim_path)
            try:
                # embed the HTML CONTENT (not the path) — on Streamlit Cloud
                # st.iframe(path) renders the filename as text, so read + inject
                import json as _json
                with open(_sim_path, encoding="utf-8") as _f:
                    _sim_html = _f.read()
                _mw = {}
                _want_ranks = st.checkbox(
                    "Score the dump Top 20 and watchlist for every scenario",
                    key="macro_sim_ranks",
                    help="Off until you ask. The simulator itself still runs.")
                if _want_ranks and hasattr(ce, "macro_sim_bundle"):
                    try:
                        _wl = ce.watchlist_load()
                        _live_reg = str((_reg_live or {}).get("regime") or "base")
                        _mw = _macro_sim_bundle(
                            asof or "live",
                            _json.dumps(_wl, default=str, sort_keys=True),
                            _live_reg)
                    except Exception as _be:
                        log_exc("macro_sim_bundle", _be)
                        _mw = {}
                if not isinstance(_mw, dict):
                    _mw = {}
                if hasattr(ce, "macro_live_prints"):
                    try:
                        _mw["prints"] = _macro_live_prints()
                    except Exception as _pe:
                        log_exc("macro_live_prints", _pe)
                _payload = _json.dumps(_mw, default=str).replace("<", "\\u003c")
                _sim_html = _sim_html.replace(
                    "<script src=",
                    f"<script>window.MW_MACRO={_payload};</script>\n<script src=",
                    1)
                _embed_html(_sim_html, height=2900, scrolling=True)
            except Exception as _e1:
                try:
                    st.iframe(_sim_path, height=2900)
                except Exception as _e2:
                    st.error(f"Simulator embed failed: {_e1}")
            st.caption("Scroll inside the panel for the full simulator. Its live "
                       "feeds load in YOUR browser, so they work even when the "
                       "server's feeds are rate-limited.")
        except FileNotFoundError:
            st.error("macro_simulator.html not found next to app.py — include it "
                     "in the repo to enable this tab.")
        except Exception as _me:
            st.error(f"Simulator embed failed: {_me}")


    # ── 🔭 Lenses — full playbooks, opened from Help ─────────────────────
    def _render_lenses_page():
        if not st.session_state.get("mw_cascade_loaded"):
            _cascade_idle_note()
        else:
            closes, asof = _require_closes()
            GAUGE = _gauge()
            st.markdown(
                "A **macro lens** is a playbook you overlay on a ranking. It does **not** "
                "change a stock's quality score, analog odds, or APEX CALM/RS gates. Those "
                "numbers stay honest. The lens only **re-orders** names that already passed "
                "the filter, tilting toward sectors (and, for Reserve Reset, themes) that "
                "the playbook says will lead, and away from the ones it says will lag.")
            st.markdown(
                "- **🚫 Off** — you asked for no tilt, even if a regime is detected.\n"
                "- **📡 Auto** — use whatever the app reads live from oil, the dollar, "
                "VIX, gold, and the pressure gauge.\n"
                "- **A named lens** — run Top 20 or APEX under that playbook on purpose "
                "(what-if, or because you disagree with Auto).")
            st.caption("Playbooks are distilled from the Macro Simulator plus, for Reserve "
                       "Reset, 804 sessions of measured node history. Probability tilts, "
                       "not prophecy. Not investment advice.")

            try:
                _live = ce.macro_regime(closes, pressure_gauge=GAUGE)
                _lk = _live.get("regime")
                _lcd = ce.REGIME_CARDS.get(_lk, {})
                st.markdown(
                    f"""<div style="background:{_fq_bg()};color:{_fq_ink()};border:1px solid {_fq_line()};
                    border-left:4px solid {ACCENT};border-radius:10px;padding:12px 16px;margin:8px 0 14px;">
                    <div style="font-weight:700;font-size:15px;">📡 Live Auto call:
                    {_esc(_lcd.get('emoji',''))} {_esc(_lcd.get('name', _live.get('label','')))}</div>
                    <div style="color:{ACCENT};margin:4px 0 6px">{_esc(_lcd.get('thesis',''))}</div>
                    <div style="color:{_fq_muted()};font-size:12.5px">From: {_esc(' · '.join(_live.get('drivers') or []))}</div>
                    <div style="margin-top:6px;font-size:13px">
                    <span style="color:{GREEN}">▲ {_esc(_lcd.get('leads',''))}</span>
                    &nbsp;·&nbsp;
                    <span style="color:{RED}">▼ {_esc(_lcd.get('lags',''))}</span></div>
                    </div>""", unsafe_allow_html=True)
            except Exception:
                _lk = None

            st.markdown("#### At a glance")
            _glance_rows = []
            for _gk in getattr(ce, "LENS_ORDER", list(ce.REGIME_CARDS)):
                _gcd = ce.REGIME_CARDS.get(_gk) or {}
                _live_mark = " ← live" if _gk == _lk else ""
                _glance_rows.append({
                    "Lens": f"{_gcd.get('emoji','')} {_gcd.get('name','')}{_live_mark}",
                    "The bet": _gcd.get("thesis", ""),
                    "Wins": _gcd.get("leads", ""),
                    "Loses": _gcd.get("lags", ""),
                })
            _show_df(pd.DataFrame(_glance_rows).style, width=_DF_WIDTH, hide_index=True,
                         column_config=_scan_col_cfgs())

            st.divider()
            st.markdown("#### Open a playbook")
            _lens_pick_opts = {
                f"{ce.REGIME_CARDS[k]['emoji']} {ce.REGIME_CARDS[k]['name']}": k
                for k in getattr(ce, "LENS_ORDER", list(ce.REGIME_CARDS))
                if k in ce.REGIME_CARDS
            }
            _default_pick = 0
            if _lk in list(_lens_pick_opts.values()):
                _default_pick = list(_lens_pick_opts.values()).index(_lk)
            _pick_label = st.selectbox(
                "Playbook", list(_lens_pick_opts), index=_default_pick,
                key="lenses_pick", label_visibility="collapsed")
            _pick_key = _lens_pick_opts[_pick_label]
            render_lens_playbook(ce.REGIME_CARDS[_pick_key], _pick_key, full=True)

            st.divider()
            st.markdown("#### Sector multiplier grid")
            st.caption("How each lens re-weights GICS sectors in Top 20 and APEX. "
                       "1.00 = no change. Green = promoted, red = demoted. Base is "
                       "omitted because every sector is 1.00. Reserve Reset's real edge "
                       "is thematic (miners, uranium, defense) — the GICS layer is mild "
                       "on purpose.")
            _tilt_keys = [k for k in getattr(ce, "LENS_ORDER", [])
                          if k != "base" and ce.SECTOR_TILTS.get(k)]
            _all_secs = sorted({s for t in ce.SECTOR_TILTS.values() for s in t})
            if _tilt_keys and _all_secs:
                _grid = pd.DataFrame(
                    {ce.REGIME_CARDS[k]["name"]: [
                        ce.SECTOR_TILTS.get(k, {}).get(s, 1.0) for s in _all_secs]
                     for k in _tilt_keys},
                    index=_all_secs)

                def _tilt_css(v):
                    if v > 1.02:
                        return f"color:{GREEN};font-weight:600"
                    if v < 0.98:
                        return f"color:{RED};font-weight:600"
                    return f"color:{_fq_muted()}"

                _fmt = _grid.style.format("{:.2f}")
                _styled = (_fmt.map(_tilt_css) if hasattr(_fmt, "map")
                           else _fmt.applymap(_tilt_css))
                _show_df(
                    _styled, width=_DF_WIDTH,
                    column_config={
                        col: st.column_config.Column(
                            help="How this lens re-weights the sector. 1.00 = no "
                                 "change. Above 1 = promoted, below 1 = demoted.")
                        for col in _grid.columns
                    })


        # ── 🎯 POC Future — AMD accumulation / manipulation / distribution ────
    if _main == "Scan Hub" and _hub == "POC Future":
        _hub_title("🎯 POC Future", "#6EE7B7", tagline="Point of Control")
        _hub_keep_restore("poc", ("poc_",))
        if (st.session_state.get("poc_ui_mode") == "Advanced"
                and _lens_wants_nodes("poc")):
            closes, asof, GAUGE = _scan_macro_inputs("poc")
        else:
            closes, asof = _try_closes_for_scan()
            GAUGE = None
        if _POC_ERR:
            st.error(f"⚠️ **poc_future.py missing** — {_POC_ERR}. Push it alongside "
                     "app.py, cascade_engine.py and apex_flow.py, then reboot. "
                     "The rest of the app still works.")
        else:
            _hub_sec("1 · Controls", "#7FD4FF")
            with _hub_pill("poc_controls"):
                _poc_mode = st.radio(
                    "Controls", ["Basic", "Advanced"], horizontal=True,
                    key="poc_ui_mode",
                    label_visibility="collapsed",
                    help="Basic = pick a plain-English pattern. Advanced = the same "
                         "hunt menu plus coil, range, and freshness knobs.")
                _poc_basic = _poc_mode == "Basic"

                _preset_names = list(pfut.POC_PRESETS)
                _preset_ix = _preset_names.index(pfut.POC_PRESET_DEFAULT) \
                    if pfut.POC_PRESET_DEFAULT in _preset_names else 0
                if _poc_basic:
                    _p1, _pc2 = st.columns([2, 1])
                    _preset = _p1.selectbox(
                        "What to hunt", _preset_names, index=_preset_ix,
                        key="poc_preset",
                        help="Each choice is a named bundle of the same settings "
                             "Advanced exposes as sliders.")
                    _pp = pfut.POC_PRESETS[_preset]
                    _stage_pick = list(_pp["stages"])
                    _accum = int(_pp["accum_len"])
                    _rng = float(_pp["max_range_atr"])
                    _poc_fresh = int(_pp["max_bars_ago"])
                    _poc_top = _pc2.selectbox("How many", [25, 50, 100, 200, 500],
                                              index=1, key="poc_top")
                else:
                    _pc1, _pc2, _pc3 = st.columns([2, 1, 1])
                    _preset = _pc1.selectbox(
                        "What to hunt", _preset_names, index=_preset_ix,
                        key="poc_preset",
                        help="Sets which stages to scan. Coil length, range, and "
                             "freshness stay on the knobs below.")
                    _pp = pfut.POC_PRESETS[_preset]
                    _stage_pick = list(_pp["stages"])
                    _poc_top = _pc2.selectbox("How many", [25, 50, 100, 200, 500],
                                              index=1, key="poc_top")
                    _poc_fresh = _pc3.selectbox("Max bars since trigger", [3, 5, 10, 20, 45],
                                                index=2, key="poc_fresh",
                                                help="A reclaim from three weeks ago is "
                                                     "history, not a setup.")
                    with st.expander("⚙️ Pattern settings"):
                        _e1, _e2 = st.columns(2)
                        _accum = _e1.slider("Accumulation length (bars)", 8, 40,
                                            pfut.ACCUM_LEN, key="poc_accum",
                                            help="Your backtest retuned this from 20 to 15: "
                                                 "4.6x more setups at the same expectancy "
                                                 "and positive in 10 of 10 months.")
                        _rng = _e2.slider("Max range (x ATR)", 1.0, 4.0,
                                          pfut.MAX_RANGE_ATR, step=0.1, key="poc_rng",
                                          help="The coil must be no wider than this many "
                                               "ATRs. Lower = tighter, rarer bases.")

            if _poc_basic:
                _poc_pack = {
                    "token": "off", "apply_macro": False, "override": None,
                    "regkey": None, "confirm": 1.0, "tilts": None,
                    "label": "no macro lens",
                }
                _sec_filter = None
                _p_lbl = "last session"
            else:
                _hub_sec("2 · Macro lens", "#C8F542", "tilt names that already passed")
                with _hub_pill("poc_lens_box"):
                    _poc_pack = _render_macro_lens_block(
                        "poc", asof, closes, GAUGE,
                        help_extra=" The lens re-orders setups that already passed "
                                   "the coil / sweep / reclaim gates. It does not "
                                   "change Win% or ExpR.")
                _poc_pending = st.session_state.pop("_poc_sectors_pending", None)
                if _poc_pending:
                    st.session_state["poc_sectors"] = _poc_pending
                try:
                    _poc_secs = _apex_sector_list(asof)
                except Exception:
                    _poc_secs = []
                _hub_sec("3 · Session and sectors", "#6EE7B7", "where the money is going")
                with _hub_pill("poc_sectors_box"):
                    _p_lb, _p_off, _p_lbl = flow_window_picker("poc")
                    _hs1, _hs2 = st.columns([1, 3])
                    if _hs1.button("🔥 Use today's hot sectors", key="poc_hot_btn",
                                   width="stretch",
                                   help="Replace the sector selection with the sectors that "
                                        "received the most money in the chosen window."):
                        try:
                            _hot = _hot_sectors(asof, 5, _p_lb, _p_off, dump_asof=_dump_asof_key())
                            if _hot:
                                st.session_state["_poc_sectors_pending"] = _hot
                                st.rerun()
                        except Exception as _he:
                            st.caption(f"Hot sectors unavailable: {_he}")
                    _hs_now = []
                    try:
                        _hs_now = _hot_sectors(asof, 5, _p_lb, _p_off, dump_asof=_dump_asof_key())
                        if _hs_now:
                            _hs2.caption(f"🔥 Hottest ({_p_lbl}): " + " · ".join(_hs_now))
                    except Exception:
                        pass
                    _ms_kw = ({} if "poc_sectors" in st.session_state
                              else {"default": _poc_secs})
                    _psec = st.multiselect(
                        "Sectors", _poc_secs, key="poc_sectors", **_ms_kw,
                        help="Defaults to every sector. Narrow it to focus the scan. "
                             "Use today's hot sectors to start from the names that "
                             "received the most money, then add or remove.")
                    _sec_filter = (None if (not _psec or len(_psec) == len(_poc_secs))
                                   else list(_psec))
                    if _sec_filter:
                        st.caption(f"🎯 Scanning {len(_sec_filter)} of {len(_poc_secs)} sectors.")
                    _where_money_went(asof, _p_lb, _p_off, _p_lbl, _hs_now)

            _poc_sig = (tuple(_stage_pick or ["TRIGGERED"]), int(_poc_top),
                        int(_accum), float(_rng), int(_poc_fresh),
                        tuple(sorted(_sec_filter)) if _sec_filter else ())
            _hub_sec("4 · Catalysts and Filters" if not _poc_basic
                     else "2 · Catalysts and Filters", "#A78BFA")
            _poc_cat = _catalysts_section("poc", cat_color="#A78BFA", pill_key="poc_cat_box")
            _poc_stage = ", ".join(_stage_pick or ["TRIGGERED"]).title()
            _poc_sec_txt = (f", limited to {len(_sec_filter)} sectors ({_p_lbl})"
                            if _sec_filter else "")
            _poc_lens_txt = _poc_pack.get("label") or "no macro lens"
            _rank_banner(
                f"Hunting <b style='color:{ACCENT};'>{_esc(_poc_stage)}</b> "
                f"by POC reclaim, coil {_accum} bars / {_rng:.1f} ATR, "
                f"fresh within {_poc_fresh} bars, top <b>{int(_poc_top)}</b>"
                f"{_poc_sec_txt}, through <b style='color:{ACCENT};'>"
                f"{_esc(_poc_lens_txt)}</b>{_rank_filters_html('poc')}.",
                "#6EE7B7")
            if st.button("🎯 Scan for setups", type="primary", key="poc_go",
                         width="stretch"):
                st.session_state["poc_run"] = True
                st.session_state["poc_run_sig"] = _poc_sig
                st.session_state.pop("poc_snap", None)

            if st.session_state.get("poc_run"):
                _psnap = st.session_state.get("poc_snap") or {}
                if "df" in _psnap:
                    _pdf = _psnap.get("df")
                    if _pdf is None:
                        _pdf = pd.DataFrame()
                    if st.session_state.get("poc_run_sig") != _poc_sig:
                        st.info("Filters changed since this list. Hit **Scan for setups** to refresh.")
                else:
                    import json as _pj
                    try:
                        _pdf = _poc_scan(asof, tuple(_stage_pick or ["TRIGGERED"]),
                                         int(_poc_top), int(_accum), float(_rng),
                                         int(_poc_fresh),
                                         _pj.dumps(_sec_filter) if _sec_filter else "")
                    except Exception as _perr:
                        _pdf = pd.DataFrame(); st.error(f"Scan failed: {_perr}")
                    st.session_state["poc_snap"] = {
                        "df": _pdf.copy() if isinstance(_pdf, pd.DataFrame) else pd.DataFrame(),
                        "sig": _poc_sig,
                    }
                if _pdf is None or _pdf.empty:
                    st.info("No setups match right now. Widen the stages, loosen the "
                            "range, or check back after the next dump.")
                else:
                    _pdf = _with_catalysts(_pdf, _poc_cat, safe_key="poc")
                    _pdf = _poc_apply_macro(_pdf, _poc_pack)
                    if _pdf is None or _pdf.empty:
                        st.info(_filter_hid_msg("poc", "setup"))
                    else:
                        _pdf = _stamp_hs(_pdf)
                        _cnt = _pdf.Stage.value_counts().to_dict()
                        _rb, _rl, _ri = (("#FFFCF6", "#E3D5BE", "#5C3A1A")
                                         if _look_name() == "Fortune"
                                         else ("#0c1829", "#3d6a94", "#F6F4E9"))
                        st.markdown(f"""<div style="background:{_rb};border:1px solid {_rl};color:{_ri};
                            border-left:5px solid #6EE7B7;border-radius:10px;padding:10px 14px;margin:8px 0;">
                            <b>{len(_pdf)} setups</b> —
                            <span style="color:{GREEN};">{_cnt.get('TRIGGERED',0)} triggered</span> ·
                            <span style="color:#d0b040;">{_cnt.get('SWEPT',0)} swept, awaiting reclaim</span> ·
                            <span style="color:{_fq_muted()};">{_cnt.get('COILING',0)} still coiling</span>
                            <br><span style="color:{_fq_muted()};font-size:12px;">Freshest first, then
                            tightest coil. Entry is the POC, stop sits below the sweep,
                            target is the far side of the range. Coils always outnumber
                            triggers — most bases never get swept, and most sweeps never
                            reclaim. The coiling list is the early-warning queue.</span></div>""",
                            unsafe_allow_html=True)
                        _psel = _hub_df(
                            _style_health_setup(_pdf.style.format({
                                "Price": "${:,.2f}", "POC": "${:,.2f}", "ToPOC%": "{:+.1f}%",
                                "Entry": "${:,.2f}", "Stop": "${:,.2f}", "Target": "${:,.2f}",
                                "R:R": "{:.2f}", "RangeATR": "{:.2f}",
                                "Win%": "{:.0f}%", "ExpR": "{:+.2f}R",
                                "RangeLow": "${:,.2f}", "RangeHigh": "${:,.2f}",
                                "VAH": "${:,.2f}", "VAL": "${:,.2f}"}, na_rep="—")
                            .map(lambda v: (f"color:{GREEN};font-weight:700" if v == "TRIGGERED"
                                            else ("color:#d0b040" if v == "SWEPT"
                                                  else f"color:{_fq_muted()}")), subset=["Stage"])
                            .map(lambda v: _css_sign(v) if isinstance(v, (int, float)) else "",
                                 subset=["ToPOC%"])
                            .map(lambda v: (f"color:{GREEN};font-weight:700" if v >= 85
                                            else ("color:#d0b040" if v >= 75 else f"color:{_fq_muted()}"))
                                 if isinstance(v, (int, float)) else "", subset=["Win%"])
                            .map(lambda v: (f"color:{GREEN};font-weight:700" if v >= 0.50
                                            else (f"color:{_fq_muted()}" if v >= 0.25 else f"color:{RED}"))
                                 if isinstance(v, (int, float)) else "", subset=["ExpR"])),
                            width=_DF_WIDTH, hide_index=True,
                            height=_fit_list_height(len(_pdf)),
                            on_select="rerun", selection_mode="single-row", key="poc_table",
                            column_order=_order_with_cat(
                                ["Ticker", "Sector"]
                                + (["Macro"] if "Macro" in _pdf.columns else [])
                                + ["Stage", "Price", "POC",
                                   "ToPOC%", "Entry", "Stop", "Target",
                                   "Win%", "ExpR"],
                                _pdf),
                            column_config={
                                "#": _rank_col_cfg(),
                                **_health_setup_col_cfgs(),
                                **_cat_col_cfgs(),
                                "Stage": st.column_config.Column(help="TRIGGERED = POC reclaimed. SWEPT = lows taken, reclaim pending. COILING = range forming."),
                                "BarsAgo": st.column_config.Column(help="Sessions since the stage began. 0 = it happened on the latest bar."),
                                "POC": st.column_config.Column(help="Point of Control — where the coil traded the most volume. The entry level."),
                                "ToPOC%": st.column_config.Column(help="How far price sits from the POC. Negative = still below it."),
                                "Win%": st.column_config.Column(help="How often setups with this reward-to-risk actually reached target before stop — measured by replaying 1,639 real triggers on the nightly dump (81.8% overall, matching the Pine script's 77.8%). It is an estimate from the bucket, not a promise about this stock."),
                                "ExpR": st.column_config.Column(help="Expected return per trade in R, using that measured win rate. THE CATCH: win% falls as reward-to-risk rises, but expectancy RISES. An 89% setup pays +0.16R; a 61% setup pays +0.76R. Chasing the highest Win% column walks you into the lowest-payoff trades — read the two together."),
                            })
                        st.caption(f"👆 Tap a row for the chart, cards, and company profile below. "
                                   f"**Win%** comes from replaying {pfut.WIN_SAMPLE:,} real "
                                   f"triggers on this dump — but read it next to **ExpR**: "
                                   f"the highest win rates come from the nearest targets, "
                                   f"which pay the least. Best expectancy usually sits "
                                   f"around a 1.0-2.0 reward-to-risk, not at the top of "
                                   f"the Win% column.")
                        _scan_hub_pick_and_show(_psel, _pdf, "poc_inline", "pocaz",
                                               source="POC Future")
            else:
                st.info("Hit **Scan for setups** to build the list. Nothing is fetched until then.")

        _hub_keep_save("poc", ("poc_",))


    # ── 🔎 Key Word Search — dump name + business-summary search ─────────
    if _main == "Scan Hub" and _hub == "Key Word Search":
        _hub_title("🔎 Key Word Search", "#C5D4FF")
        _hub_keep_restore("kw", ("kw_",))
        closes, asof = _try_closes_for_scan()
        st.caption("Search the nightly dump for a word or phrase in the company "
                   "name and the stored business summary. Set a price range, "
                   "then tap a row to load the full Stock Lookup — chart, cards, "
                   "analyzer, and company profile — under the list.")

        _hub_sec("1 · Search", "#FFD15C", "name and business summary")
        with _hub_pill("kw_search_box"):
            _kw_q = st.text_input(
                "Keyword or phrase", key="kw_query",
                placeholder="lithium · semiconductor · REIT · rare earth",
                help="Case-insensitive. A phrase matches as written — "
                     "\"rare earth\" will not match \"rare\" alone.")
            _k1, _k2, _k3 = st.columns([1, 1, 1])
            _kw_lo = _k1.number_input("Min price $", 0.0, 100000.0, 1.0, step=1.0,
                                      key="kw_min",
                                      help="Last nightly-dump close. Stocks without "
                                           "a price are dropped when a minimum is set.")
            _kw_hi = _k2.number_input("Max price $", 0.0, 100000.0, 500.0, step=1.0,
                                      key="kw_max",
                                      help="Last nightly-dump close.")
            _kw_top = _k3.selectbox("How many", [25, 50, 100, 200, 500],
                                    index=1, key="kw_top")
            _hub_sec("2 · Catalysts and Filters", "#A78BFA")
            _kw_cat = _catalysts_section("kw", pill=False, cat_color="#A78BFA")
            _kw_qshow = str(_kw_q or "").strip() or "a keyword"
            _rank_banner(
                f"Searching the dump for <b style='color:{ACCENT};'>{_esc(_kw_qshow)}</b>, "
                f"${float(_kw_lo):,.0f}–${float(_kw_hi):,.0f}, "
                f"top <b>{int(_kw_top)}</b>"
                f"{_rank_filters_html('kw')}.",
                "#FFD15C")

            if st.button("🔎 Search the dump", type="primary", key="kw_go",
                         width="stretch"):
                st.session_state["kw_run"] = True
                st.session_state.pop("kw_snap", None)
                st.session_state.pop("kw_inline_tk", None)

        if st.session_state.get("kw_run"):
            _kw_sig = (str(_kw_q or "").strip(), float(_kw_lo), float(_kw_hi), int(_kw_top))
            _ksnap = st.session_state.get("kw_snap") or {}
            if "df" in _ksnap:
                _kdf = _ksnap.get("df")
                if _kdf is None:
                    _kdf = pd.DataFrame()
                _stored = (_ksnap.get("query"), _ksnap.get("lo"),
                           _ksnap.get("hi"), _ksnap.get("top", _kw_top))
                if _stored != _kw_sig:
                    st.info("Search settings changed. Hit **Search the dump** to refresh.")
            else:
                _q = str(_kw_q or "").strip()
                if not _q:
                    _kdf = pd.DataFrame()
                    st.warning("Type a keyword or phrase first.")
                else:
                    try:
                        _kdf = _keyword_scan(_dump_asof_key(), _q,
                                             float(_kw_lo), float(_kw_hi),
                                             int(_kw_top))
                    except Exception as _ke:
                        _kdf = pd.DataFrame()
                        st.error(f"Search failed: {_ke}")
                st.session_state["kw_snap"] = {
                    "df": _kdf.copy() if isinstance(_kdf, pd.DataFrame)
                    else pd.DataFrame(),
                    "query": str(_kw_q or "").strip(),
                    "lo": float(_kw_lo), "hi": float(_kw_hi),
                    "top": int(_kw_top),
                }
                _ksnap = st.session_state["kw_snap"]
            if _kdf is None or _kdf.empty:
                if str(_kw_q or "").strip():
                    st.info("No names matched that phrase in the current price "
                            "range. Widen the prices or try a shorter word.")
            else:
                _kdf = _drop_blank_cols(_kdf)
                _kdf = _with_catalysts(_kdf, _kw_cat, safe_key="kw")
                if _kdf is None or _kdf.empty:
                    st.info(_filter_hid_msg("kw"))
                else:
                    _kdf = _stamp_hs(_kdf)
                    _qshow = (_ksnap.get("query")
                          if isinstance(_ksnap, dict) and _ksnap.get("query")
                          else str(_kw_q or "").strip())
                    _md_html(
                        f"<div style='background:{_fq_bg()};color:{_fq_ink()};border:1px solid {_fq_line2()};"
                        f"border-left:5px solid #C5D4FF;border-radius:10px;"
                        f"padding:10px 14px;margin:8px 0;'>"
                        f"<b>{len(_kdf)} match{'es' if len(_kdf) != 1 else ''}</b> for "
                        f"<b style='color:#C5D4FF;'>{_esc(_qshow)}</b>"
                        f"<span style='color:{_fq_muted()};font-size:12px;'> · dump last close "
                        f"${float(_ksnap.get('lo', _kw_lo)):,.2f}–"
                        f"${float(_ksnap.get('hi', _kw_hi)):,.2f}</span></div>")
                    _korder = _order_with_cat(
                        [c for c in ["Ticker", "Name", "Sector", "Price",
                                     "Where", "Snippet"] if c in _kdf.columns],
                        _kdf)
                    _ksel = _hub_df(
                        _style_health_setup(_kdf.style.format(
                            {k: v for k, v in {"Price": "${:,.2f}"}.items()
                             if k in _kdf.columns}, na_rep="—")),
                        width=_DF_WIDTH, hide_index=True,
                        height=_fit_list_height(len(_kdf)),
                        on_select="rerun", selection_mode="single-row",
                        key="kw_table",
                        column_order=_korder or None,
                        column_config={
                            "#": _rank_col_cfg(),
                            **_health_setup_col_cfgs(),
                            **_cat_col_cfgs(),
                            "Name": st.column_config.Column(help="Dump company name."),
                            "Where": st.column_config.Column(
                                help="Name = ticker or company name. Summary = "
                                     "business description. Both when the phrase "
                                     "appears in each."),
                            "Snippet": st.column_config.Column(
                                width="large",
                                help="The matching stretch of the business "
                                     "summary, or the name when only the name hit."),
                            "Price": st.column_config.Column(
                                help="Last close in the nightly dump."),
                        })
                    st.caption("👆 Tap a row to load the full Stock Lookup below the list.")
                    _scan_hub_pick_and_show(_ksel, _kdf, "kw_inline", "kwaz",
                                           source="Key Word Search", full_lookup=True)
        else:
            st.info("Type a keyword and hit **Search the dump**. Nothing is fetched until then.")

        _hub_keep_save("kw", ("kw_",))


    # ── 🇺🇸 Trump Effect — speech keywords → market tells ───────────────
    if _main == "Scan Hub" and _hub == "Trump Effect":
        _hub_title("🇺🇸 Trump Effect", "#2DD4BF")
        _hub_keep_restore("te", ("te_",))
        closes, asof = _try_closes_for_scan()
        st.caption(
            "Live White House remarks and news (same-day posts), with GovInfo "
            "transcripts as archive backfill — the official compilation often "
            "lags weeks. Words are flagged two ways: **Market signal** is a "
            "place, commodity, policy, or company that has moved a tape when he "
            "talks about it (Greenland, tariffs, oil, chips…). **Repeated "
            "topic** is anything he said often enough that it is a theme, not "
            "filler. Tap a word to search the nightly dump for names that "
            "mention it."
        )
        _hub_sec("1 · Speeches", "#2DD4BF", "dates, sources, and a phrase")
        with _hub_pill("te_search_box"):
            _te_today = datetime.now().date()
            _te_c1, _te_c2, _te_c3 = st.columns(3)
            _te_from = _te_c1.date_input("From", value=_te_today - timedelta(days=14),
                                         key="te_from")
            _te_to = _te_c2.date_input("To", value=_te_today, key="te_to")
            _te_n = _te_c3.selectbox("Max sources", [8, 12, 20, 30],
                                     index=1, key="te_n")
            _te_q = st.text_input(
                "Keyword or phrase in speeches", key="te_query",
                placeholder="greenland · drug prices · china · tariffs",
                help="Search the same live remarks. Returns the same word chart, "
                     "but only sources and words that mention this phrase.")
            _hub_sec("2 · Catalysts and Filters", "#C8F542")
            _te_cat = _catalysts_section("te", pill=False, cat_color="#C8F542")
            _te_qshow = str(_te_q or "").strip()
            _te_qbit = (f", phrase <b style='color:{ACCENT};'>{_esc(_te_qshow)}</b>"
                        if _te_qshow else "")
            _rank_banner(
                f"Scanning speeches <b>{_esc(str(_te_from))}</b> → "
                f"<b>{_esc(str(_te_to))}</b>, up to <b>{int(_te_n)}</b> sources"
                f"{_te_qbit}{_rank_filters_html('te')}.",
                "#2DD4BF")
            _te_b1, _te_b2 = st.columns(2)
            if _te_b1.button("🔎 Scan speeches", type="primary", key="te_go",
                             width="stretch"):
                st.session_state["te_run"] = True
                st.session_state["te_mode"] = "scan"
                st.session_state.pop("te_snap", None)
                st.session_state.pop("te_inline_tk", None)
                st.session_state.pop("te_word", None)
            if _te_b2.button("🔎 Search speeches", key="te_search",
                             width="stretch"):
                if not str(_te_q or "").strip():
                    st.warning("Enter a keyword or phrase to search.")
                else:
                    st.session_state["te_run"] = True
                    st.session_state["te_mode"] = "search"
                    st.session_state.pop("te_snap", None)
                    st.session_state.pop("te_inline_tk", None)
                    st.session_state.pop("te_word", None)

        if st.session_state.get("te_run"):
            _tsnap = st.session_state.get("te_snap") or {}
            if "words" in _tsnap:
                _wdf = _tsnap.get("words")
                _sdf = _tsnap.get("speeches")
                _tmeta = _tsnap.get("meta") or {}
            else:
                try:
                    _te_s = min(_te_from, _te_to)
                    _te_e = max(_te_from, _te_to)
                    _te_now = datetime.now(timezone.utc)
                    _te_fresh = (_te_now.strftime("%Y%m%d%H")
                                 + str(_te_now.minute // 5))
                    _te_quse = ""
                    if st.session_state.get("te_mode") == "search":
                        _te_quse = str(_te_q or "").strip()
                    _wdf, _sdf, _tmeta = _trump_effect_scan(
                        _te_fresh, _te_s.isoformat(), _te_e.isoformat(),
                        int(_te_n), _te_quse)
                except Exception as _te:
                    _wdf, _sdf, _tmeta = pd.DataFrame(), pd.DataFrame(), {}
                    st.error(f"Scan failed: {_te}")
                st.session_state["te_snap"] = {
                    "words": _wdf.copy() if isinstance(_wdf, pd.DataFrame)
                    else pd.DataFrame(),
                    "speeches": _sdf.copy() if isinstance(_sdf, pd.DataFrame)
                    else pd.DataFrame(),
                    "meta": _tmeta or {},
                }
            if isinstance(_wdf, pd.DataFrame):
                _wdf = _drop_blank_cols(_wdf)
            if isinstance(_sdf, pd.DataFrame):
                _sdf = _drop_blank_cols(_sdf)
            _errs = (_tmeta or {}).get("errors") or []
            for _e in _errs:
                st.caption(f"Partial source miss: {_e}")
            _te_newest = str((_tmeta or {}).get("newest") or "").strip()
            _te_span = ""
            if (_tmeta or {}).get("start") and (_tmeta or {}).get("end"):
                _te_span = f"{_tmeta['start']} → {_tmeta['end']}"
            _te_qhit = str((_tmeta or {}).get("query") or "").strip()
            if _wdf is None or _wdf.empty:
                if _te_qhit:
                    st.info(f"No speeches in that date range mention "
                            f"“{_esc(_te_qhit)}” — try a wider range or "
                            f"another phrase.")
                else:
                    st.info("No flagged words in that date range — widen the "
                            "dates, or the latest remarks were too short to score.")
            else:
                _te_when = (f" · newest {_te_newest}" if _te_newest else "")
                _te_rng = f" · {_te_span}" if _te_span else ""
                _te_about = (f" pertaining to “{_esc(_te_qhit)}”"
                             if _te_qhit else "")
                _md_html(
                    f"<div style='background:{_fq_bg()};color:{_fq_ink()};border:1px solid {_fq_line2()};"
                    f"border-left:5px solid #2DD4BF;border-radius:10px;"
                    f"padding:10px 14px;margin:8px 0;'>"
                    f"<b style='color:#2DD4BF'>{len(_wdf)} important word"
                    f"{'s' if len(_wdf) != 1 else ''}</b>"
                    f"{_te_about} from "
                    f"{int((_tmeta or {}).get('n_with_text') or 0)} readable "
                    f"source{'s' if int((_tmeta or {}).get('n_with_text') or 0) != 1 else ''}"
                    f"<span style='color:{_fq_muted()};font-size:12px;'>"
                    f"{_te_when}{_te_rng} · market signals first, then "
                    f"repeated topics · tap a row to hunt the dump</span></div>")
                _wshow = _wdf.copy()
                _te_sel = _hub_df(
                    _wshow, width=_DF_WIDTH, hide_index=True,
                    height=_fit_list_height(len(_wshow)),
                    on_select="rerun", selection_mode="single-row",
                    key="te_words",
                    column_order=[c for c in ["Word", "Times said", "Speeches",
                                              "Flag", "Why", "Speech", "Date",
                                              "Snippet", "Source"]
                                  if c in _wshow.columns],
                    column_config=_scan_col_cfgs({
                        "Word": st.column_config.Column(help="The flagged term."),
                        "Times said": st.column_config.Column(
                            help="How many times this term appears across the "
                                 "scanned remarks and articles."),
                        "Speeches": st.column_config.Column(
                            help="How many of the scanned sources used the word."),
                        "Flag": st.column_config.Column(
                            help="Market signal = on the investment lexicon. "
                                 "Repeated topic = said often enough to be a theme. "
                                 "Search hit = the phrase you searched."),
                        "Why": st.column_config.Column(
                            help="Why this word is treated as a tell."),
                        "Snippet": st.column_config.Column(
                            width="large",
                            help="The stretch of the speech around the search."),
                        "Source": st.column_config.LinkColumn(
                            "Source", display_text="Open source",
                            help="The speech or article this count came from."),
                    }))
                st.caption("👆 Tap a word to search company names and business "
                           "summaries in the nightly dump.")
                _trows = (_te_sel.selection.rows
                          if _te_sel and getattr(_te_sel, "selection", None)
                          else [])
                if _trows:
                    try:
                        st.session_state["te_word"] = str(
                            _wshow.iloc[int(_trows[0])].Word).strip()
                    except Exception:
                        pass
                _pick = str(st.session_state.get("te_word") or "").strip()
                if _pick:
                    st.markdown(f"#### Dump names mentioning **{_esc(_pick)}**")
                    try:
                        _tdf = _keyword_scan(_dump_asof_key(), _pick, 1.0, 10000.0, 50)
                        _tdf = _drop_blank_cols(_tdf)
                    except Exception as _tde:
                        _tdf = pd.DataFrame()
                        st.caption(f"Dump search unavailable: {_tde}")
                    if _tdf is None or _tdf.empty:
                        st.info("No dump names mention that word in the "
                                "business summary or company name.")
                    else:
                        _tdf = _tdf.copy()
                        _tdf = _apply_safe_ai(_tdf, "te")
                        _tdf = _apply_thatbiz(_tdf, "te")
                        _tdf = _apply_shortage(_tdf, "te")
                        if _tdf is None or _tdf.empty:
                            st.info(_filter_hid_msg("te"))
                        else:
                            _te_tks = [str(t).strip().upper() for t in _tdf.Ticker]
                            _rfc1, _rfc2 = st.columns([4, 1],
                                                      vertical_alignment="bottom")
                            _rfc1.caption(
                                f"{len(_tdf)} name{'s' if len(_tdf) != 1 else ''} — "
                                "Current is the live quote. Change is vs the price "
                                "the first time this ticker hit a Trump Effect list.")
                            if _rfc2.button("🔄 Refresh prices", width="stretch",
                                            key="te_px_btn"):
                                st.session_state["_te_px_nonce"] = int(
                                    st.session_state.get("_te_px_nonce", 0) or 0) + 1
                                st.toast(
                                    f"🔄 Pulling live prices for {len(_te_tks)} "
                                    f"ticker(s)…")
                                st.rerun()
                            _te_nonce = int(st.session_state.get("_te_px_nonce", 0)
                                            or 0)
                            try:
                                _te_live, _ = _live_quotes(tuple(_te_tks), _te_nonce)
                            except Exception as _tlq:
                                log_exc("trump_list_live_quotes", _tlq)
                                _te_live, _ = ce.live_quotes(_te_tks, use_dump=True)
                            _te_seed = {}
                            for _r in _tdf.itertuples(index=False):
                                _tk = str(_r.Ticker).strip().upper()
                                _now = _te_live.get(_tk)
                                if _now is None or not np.isfinite(float(_now or np.nan)):
                                    try:
                                        _now = float(_r.Price)
                                    except Exception:
                                        _now = np.nan
                                _te_seed[_tk] = _now
                            _te_seen = ce.trump_list_ensure(_te_seed)
                            def _te_nowpx(t):
                                t = str(t).strip().upper()
                                v = _te_live.get(t)
                                try:
                                    v = float(v)
                                except Exception:
                                    return np.nan
                                return v if np.isfinite(v) else np.nan
                            def _te_chg(t):
                                t = str(t).strip().upper()
                                now = _te_nowpx(t)
                                then = (_te_seen.get(t) or {}).get("price_at_add")
                                try:
                                    then = float(then)
                                except Exception:
                                    return np.nan
                                if not (np.isfinite(now) and np.isfinite(then)
                                        and then > 0):
                                    return np.nan
                                return now / then - 1.0
                            _tdf["Current"] = _tdf.Ticker.map(_te_nowpx)
                            _tdf["Change"] = _tdf.Ticker.map(_te_chg)
                            _tdf = _stamp_hs(_with_catalysts(_tdf, _te_cat))
                            _te_fmt = {k: v for k, v in {
                                "Price": "${:,.2f}", "Current": "${:,.2f}",
                                "Change": "{:+.1%}",
                            }.items() if k in _tdf.columns}
                            _te_styled = _style_health_setup(
                                _tdf.style.format(_te_fmt, na_rep="—"))
                            if "Change" in _tdf.columns:
                                _te_styled = _te_styled.map(
                                    lambda v: _css_sign(v, dead=0.002),
                                    subset=["Change"])
                            _tsel = _hub_df(
                                _te_styled,
                                width=_DF_WIDTH, hide_index=True,
                                height=_fit_list_height(len(_tdf)),
                                on_select="rerun", selection_mode="single-row",
                                key="te_table",
                                column_order=_order_with_cat(
                                    [c for c in [
                                        "Ticker", "Name", "Sector", "Price",
                                        "Current", "Change", "Where", "Snippet"]
                                     if c in _tdf.columns],
                                    _tdf) or None,
                                column_config={
                                    "#": _rank_col_cfg(),
                                    **_health_setup_col_cfgs(),
                                    **_cat_col_cfgs(),
                                    "Price": st.column_config.Column(
                                        help="Last close in the nightly dump."),
                                    "Current": st.column_config.Column(
                                        help="Live Alpaca/Yahoo quote. Refresh to "
                                             "pull a new print."),
                                    "Change": st.column_config.Column(
                                        help="Percent from the first time this "
                                             "ticker appeared on a Trump Effect "
                                             "list to the current live price."),
                                })
                            _scan_hub_pick_and_show(
                                _tsel, _tdf, "te_inline", "teaz",
                                source="Trump Effect", full_lookup=True)
            if _sdf is not None and not _sdf.empty:
                with st.expander("Sources scanned", expanded=bool(_te_qhit)):
                    _show_df(
                        _sdf, width=_DF_WIDTH, hide_index=True,
                        column_config=_scan_col_cfgs({
                            "Hits": st.column_config.Column(
                                help="How many times the searched phrase "
                                     "appears in this source."),
                            "Snippet": st.column_config.Column(
                                width="large",
                                help="The stretch of the speech around the search."),
                            "Source": st.column_config.LinkColumn(
                                "Source", display_text="Open"),
                        }))

        _hub_keep_save("te", ("te_",))


    # ── 🗳️ elections — dump-backed midterm / presidential windows ────────
    if _main == "Scan Hub" and _hub == "Elections":
        _hub_title("🗳️ Elections", "#FF9B6A")
        _hub_keep_restore("el", ("el_",))
        _try_closes_for_scan()
        if elscan is None and _EL_ERR is None:
            try:
                elscan = _load_local_mod("elections_scan")
            except Exception as _ele:
                elscan, _EL_ERR = None, _ele
        if _EL_ERR is not None or elscan is None:
            st.error(f"Elections tab failed to load: {_EL_ERR}")
            st.caption("Put elections_scan.py next to app.py, then reboot.")
        else:
            st.caption(
                "Ranks the nightly dump on how names behaved around US votes. "
                "Each even year on the tape is cut into pre-vote 63/21-day "
                "stretches, Aug/Sep/Oct slices, and weekly excess vs the liquid "
                "universe — then paired with the same calendar stretch in the "
                "prior off-year, so a stock that always rips in the fall does "
                "not look like an election winner. Scan uses those metrics plus "
                "the last 21 sessions, so the list is names still working in "
                "this campaign.")
            _hub_sec("1 · Hunt", "#FFD15C", "how many names, and the liquidity gate")
            with _hub_pill("el_mode_box"):
                _el_mode = st.radio(
                    "Mode", ["Basic", "Advanced"], horizontal=True,
                    key="el_ui_mode", label_visibility="collapsed",
                    help="Basic runs the default scan. Advanced shows size and "
                         "liquidity knobs.")
                _el_advanced = _el_mode == "Advanced"
                _el_top, _el_px, _el_dv = 30, 5.0, 5.0
                if _el_advanced:
                    _e1, _e2, _e3 = st.columns(3)
                    _el_top = _e1.selectbox(
                        "Show top", [20, 30, 50, 100, 200], index=1,
                        key="el_top")
                    _el_px = _e2.number_input(
                        "Min price $", 1.0, 500.0, 5.0, step=1.0, key="el_px")
                    _el_dv = _e3.number_input(
                        "Min $ volume (M)", 0.0, 500.0, 5.0, step=1.0,
                        key="el_dv",
                        help="Median daily dollar volume. Keeps dead microcaps "
                             "out of an election-window rank.")
            _hub_sec("2 · Catalysts and Filters", "#A78BFA")
            _el_cat = _catalysts_section(
                "el", cat_color="#A78BFA", pill_key="el_cat_box")
            _el_sig = (int(_el_top), float(_el_px), float(_el_dv))
            _rank_banner(
                f"Ranking the top <b>{int(_el_top)}</b> by "
                f"<b style='color:{ACCENT};'>election edge</b> on the dump"
                f"{_rank_filters_html('el')}.",
                "#FF9B6A")
            if st.button("🗳️ Scan election names", type="primary", key="el_go",
                         width="stretch"):
                st.session_state["el_run"] = True
                st.session_state.pop("el_snap", None)

            if st.session_state.get("el_run"):
                _esnap = st.session_state.get("el_snap") or {}
                if "df" in _esnap:
                    _edf = _esnap.get("df")
                    _esec = _esnap.get("sec")
                    _emeta = _esnap.get("meta") or {}
                    if _edf is None:
                        _edf = pd.DataFrame()
                    if _esnap.get("sig") != _el_sig:
                        st.info("Filters changed since this list. Hit "
                                "**Scan election names** to refresh.")
                else:
                    try:
                        with st.spinner("Scoring election windows on the dump…"):
                            _edf, _esec, _emeta = elscan.scan(
                                min_price=float(_el_px),
                                min_dollar_vol=float(_el_dv) * 1e6,
                                top=int(_el_top))
                    except Exception as _ee:
                        _edf, _esec, _emeta = pd.DataFrame(), pd.DataFrame(), {}
                        st.error(f"Scan failed: {_ee}")
                    st.session_state["el_snap"] = {
                        "df": _edf.copy() if isinstance(_edf, pd.DataFrame)
                        else pd.DataFrame(),
                        "sec": _esec.copy() if isinstance(_esec, pd.DataFrame)
                        else pd.DataFrame(),
                        "meta": _emeta or {},
                        "sig": _el_sig,
                    }
                _emeta = _emeta or {}
                _el_kind = str(_emeta.get("kind") or "election")
                _el_year = _emeta.get("election_year")
                _el_eday = _emeta.get("election_day") or "—"
                _el_pre = ""
                if _emeta.get("pre_start") and _emeta.get("pre_end"):
                    _el_pre = f"{_emeta['pre_start']} → {_emeta['pre_end']}"
                _el_mkt = _emeta.get("market_pre")
                _el_mkt_txt = (f"{_el_mkt:+.1%} equal-weight"
                               if isinstance(_el_mkt, (int, float))
                               and np.isfinite(_el_mkt) else "—")
                _el_days = _emeta.get("days_to_vote")
                _el_when = ""
                if _el_days is not None:
                    try:
                        _el_d = int(_el_days)
                        if _el_d > 0:
                            _el_when = f" · {_el_d} days before the vote"
                        elif _el_d == 0:
                            _el_when = " · dump lands on election day"
                        else:
                            _el_when = f" · {abs(_el_d)} days after the vote"
                    except (TypeError, ValueError):
                        pass
                _md_html(
                    f"<div style='background:{_fq_bg()};color:{_fq_ink()};border:1px solid {_fq_line2()};"
                    f"border-left:5px solid #FF9B6A;border-radius:10px;"
                    f"padding:10px 14px;margin:8px 0;'>"
                    f"<b style='color:#FF9B6A'>{_esc(str(_el_year) if _el_year else '—')} "
                    f"{_esc(_el_kind)}</b>"
                    f" · vote {_esc(str(_el_eday))}"
                    f"{_esc(_el_when)}"
                    f"<div style='color:{_fq_muted()};font-size:12px;margin-top:4px'>"
                    f"Dump {_esc(str(_emeta.get('dump_start') or '—'))} → "
                    f"{_esc(str(_emeta.get('dump_end') or '—'))}"
                    f"{(' · pre-vote ' + _esc(_el_pre)) if _el_pre else ''}"
                    f" · market {_esc(_el_mkt_txt)}"
                    f" · {int(_emeta.get('n_windows') or 0)} election window"
                    f"{'' if int(_emeta.get('n_windows') or 0) == 1 else 's'}"
                    f", {int(_emeta.get('n_controls') or 0)} off-year control"
                    f"{'' if int(_emeta.get('n_controls') or 0) == 1 else 's'}"
                    f"</div></div>")

                if isinstance(_esec, pd.DataFrame) and not _esec.empty:
                    _eshow = _esec[_esec.Sector.astype(str).str.lower()
                                   .ne("unknown")].copy()
                    if not _eshow.empty:
                        st.caption("Sectors, ranked by excess in the pre-vote window.")
                        _el_sec_fmt = {k: v for k, v in {
                            "XS%": "{:+.1%}", "Elec%": "{:+.1%}",
                            "Alpha": "{:+.1%}", "Beat%": "{:.0%}",
                        }.items() if k in _eshow.columns}
                        _el_sec_st = _eshow.style.format(_el_sec_fmt, na_rep="—")
                        for _col in ("XS%", "Elec%", "Alpha"):
                            if _col in _eshow.columns:
                                _el_sec_st = _el_sec_st.map(
                                    lambda v: _css_sign(v, dead=0.005),
                                    subset=[_col])
                        _show_df(
                            _el_sec_st, width=_DF_WIDTH, hide_index=True,
                            height=_fit_list_height(len(_eshow), max_h=280),
                            key="el_sec",
                            column_config=_scan_col_cfgs({
                                "#": _rank_col_cfg(),
                                "Names": st.column_config.Column(
                                    help="Liquid names in this sector that "
                                         "had a readable pre-vote window."),
                                "XS%": st.column_config.Column(
                                    help="Average excess vs the liquid universe "
                                         "in the current pre-vote window."),
                                "Elec%": st.column_config.Column(
                                    help="Average raw return in that window."),
                                "Alpha": st.column_config.Column(
                                    help="Excess this cycle minus excess in the "
                                         "same calendar stretch last year."),
                                "Beat%": st.column_config.Column(
                                    help="Share of names in the sector that beat "
                                         "the market in the pre-vote window."),
                            }))

                if _edf is None or (isinstance(_edf, pd.DataFrame) and _edf.empty):
                    st.warning("No names passed. Loosen min price or dollar volume.")
                else:
                    _show = _stamp_hs(_with_catalysts(_edf.copy(), _el_cat, safe_key="el"))
                    if _show is None or _show.empty:
                        st.info(_filter_hid_msg("el"))
                    else:
                        _m1, _m2, _m3 = st.columns(3)
                        _m1.metric("Names found", len(_show))
                        try:
                            _m2.metric("Top score", f"{_show['Score'].max():.0f}")
                        except Exception:
                            _m2.metric("Top score", "—")
                        try:
                            _m3.metric("Median excess",
                                       f"{_show['XS%'].median():+.1%}")
                        except Exception:
                            _m3.metric("Median excess", "—")
                        _el_fmt = {k: v for k, v in {
                            "Score": "{:.0f}",
                            "Elec%": "{:+.1%}",
                            "XS%": "{:+.1%}",
                            "Ctrl%": "{:+.1%}",
                            "Alpha": "{:+.1%}",
                            "Live21": "{:+.1%}",
                            "Price": "${:,.2f}",
                        }.items() if k in _show.columns}
                        _el_styled = _style_health_setup(
                            _show.style.format(_el_fmt, na_rep="—"))
                        for _col in ("Elec%", "XS%", "Ctrl%", "Alpha", "Live21"):
                            if _col in _show.columns:
                                _el_styled = _el_styled.map(
                                    lambda v: _css_sign(v, dead=0.005),
                                    subset=[_col])
                        _sel_el = _hub_df(
                            _el_styled, width=_DF_WIDTH, hide_index=True,
                            height=_fit_list_height(len(_show)),
                            on_select="rerun", selection_mode="single-row",
                            key="el_table",
                            column_order=_order_with_cat(
                                ["#", "Ticker", "Sector", "Score", "Elec%",
                                 "XS%", "Ctrl%", "Alpha", "Hits", "Weeks",
                                 "Live21", "Price"],
                                _show),
                            column_config={
                                "#": _rank_col_cfg(),
                                **_health_setup_col_cfgs(),
                                **_cat_col_cfgs(),
                                "Score": st.column_config.Column(
                                    help="0–100 percentile of election edge "
                                         "across the liquid dump. Mixes pre-vote "
                                         "excess, off-year alpha, monthly/weekly "
                                         "hit rate, and the last 21 sessions."),
                                "Elec%": st.column_config.Column(
                                    help="Raw return in the current pre-vote "
                                         "window (about 63 sessions into the vote)."),
                                "XS%": st.column_config.Column(
                                    help="That return minus the equal-weight "
                                         "liquid universe. Positive = beat the market."),
                                "Ctrl%": st.column_config.Column(
                                    help="Excess vs the market in the same "
                                         "calendar stretch last year (off-year)."),
                                "Alpha": st.column_config.Column(
                                    help="XS% minus Ctrl%. The election-year "
                                         "lift after stripping ordinary fall seasonality."),
                                "Hits": st.column_config.Column(
                                    help="How many of Aug / Sep / Oct this "
                                         "cycle beat the market."),
                                "Weeks": st.column_config.Column(
                                    help="How many weeks in the pre-vote stretch "
                                         "beat the market."),
                                "Live21": st.column_config.Column(
                                    help="Excess vs the market over the last "
                                         "21 sessions — still working now."),
                                "Price": st.column_config.Column(
                                    help="Last close in the nightly dump."),
                            })
                        st.caption("👆 Tap a row for the chart, cards, and "
                                   "company profile below.")
                        st.download_button(
                            "⬇ Download CSV", _show.to_csv(index=False),
                            f"elections_{_emeta.get('election_year') or 'scan'}.csv",
                            "text/csv", key="el_csv")
                        _scan_hub_pick_and_show(
                            _sel_el, _show, "el_inline", "elaz",
                            source="Elections")
            else:
                st.info("Hit **Scan election names** to build the list. "
                        "Nothing is scored until then.")

        _hub_keep_save("el", ("el_",))


    # ── 💎 undervalued — cheap vs next year's earnings ───────────────────
    if _main == "Scan Hub" and _hub == "Undervalued":
        _hub_title("💎 Undervalued", "#3fbf7f")
        _hub_keep_restore("uv", ("uv_",))
        _try_closes_for_scan()
        if _UV_ERR is not None or uvscan is None:
            st.error(f"Undervalued tab failed to load: {_UV_ERR}")
            st.caption("Put value_scan.py next to app.py, then reboot.")
        else:
            st.caption(
                "Value is a 0–100 scale on the nightly dump. The largest "
                "piece is next year's EPS divided by the last close, ranked "
                "inside the sector, so a cheap bank is compared with banks "
                "and a cheap industrial with industrials. Cash flow, book, "
                "sales, the analyst target, Piotroski, ROIC, and distance "
                "from the 52-week high make up the rest. Deep is 75 and up. "
                "Cheap is 62 to 74. Catalysts nudge the score and show on the row.")
            _hub_sec("1 · Hunt", "#3fbf7f", "how many names, and the size gate")
            with _hub_pill("uv_mode_box"):
                _uv_mode = st.radio(
                    "Mode", ["Basic", "Advanced"], horizontal=True,
                    key="uv_ui_mode", label_visibility="collapsed",
                    help="Basic runs the default scan. Advanced shows size gates.")
                _uv_advanced = _uv_mode == "Advanced"
                _uv_top, _uv_px, _uv_dv, _uv_mcap = 30, 5.0, 2.0, 300.0
                if _uv_advanced:
                    _u1, _u2, _u3, _u4 = st.columns(4)
                    _uv_top = _u1.selectbox(
                        "Show top", [20, 30, 50, 100], index=1, key="uv_top")
                    _uv_px = _u2.number_input(
                        "Min price $", 1.0, 500.0, 5.0, step=1.0, key="uv_px")
                    _uv_dv = _u3.number_input(
                        "Min $ volume (M)", 0.0, 500.0, 2.0, step=1.0,
                        key="uv_dv",
                        help="Median daily dollar volume. Keeps names that barely trade off the list.")
                    _uv_mcap = _u4.number_input(
                        "Min market cap (M)", 50.0, 20000.0, 300.0, step=50.0,
                        key="uv_mcap")
            if "uv_use_cat" not in st.session_state:
                st.session_state["uv_use_cat"] = True
            _hub_sec("2 · Catalysts and Filters", "#A78BFA")
            _uv_cat = _catalysts_section(
                "uv", cat_color="#A78BFA", pill_key="uv_cat_box")
            _uv_sig = (int(_uv_top), float(_uv_px), float(_uv_dv),
                       float(_uv_mcap), bool(_uv_cat))
            _rank_banner(
                f"Ranking the top <b>{int(_uv_top)}</b> by "
                f"<b style='color:#3fbf7f;'>Value</b> on the dump"
                f"{_rank_filters_html('uv')}.",
                "#3fbf7f")
            if st.button("💎 Find undervalued names", type="primary",
                         key="uv_go", width="stretch"):
                st.session_state["uv_run"] = True
                st.session_state.pop("uv_snap", None)

            if st.session_state.get("uv_run"):
                _usnap = st.session_state.get("uv_snap") or {}
                if "df" in _usnap and _usnap.get("sig") == _uv_sig:
                    _udf = _usnap.get("df")
                    _umeta = _usnap.get("meta") or {}
                    if _udf is None:
                        _udf = pd.DataFrame()
                elif "df" in _usnap:
                    _udf = _usnap.get("df") if _usnap.get("df") is not None else pd.DataFrame()
                    _umeta = _usnap.get("meta") or {}
                    st.info("Gates changed since this list. Hit "
                            "**Find undervalued names** to refresh.")
                else:
                    try:
                        with st.spinner("Scoring the dump for cheap earnings…"):
                            _udf, _umeta = uvscan.scan(
                                min_price=float(_uv_px),
                                min_dollar_vol=float(_uv_dv) * 1e6,
                                min_mcap=float(_uv_mcap) * 1e6,
                                top=int(_uv_top),
                                with_catalysts=bool(_uv_cat))
                    except Exception as _ue:
                        _udf, _umeta = pd.DataFrame(), {}
                        st.error(f"Scan failed: {_ue}")
                    st.session_state["uv_snap"] = {
                        "df": _udf.copy() if isinstance(_udf, pd.DataFrame)
                        else pd.DataFrame(),
                        "meta": _umeta or {},
                        "sig": _uv_sig,
                    }
                _umeta = _umeta or {}
                _uv_fwd = int(_umeta.get("forward") or 0)
                _uv_trail = int(_umeta.get("trailing") or 0)
                _uv_scored = int(_umeta.get("scored") or 0)
                _uv_med = _umeta.get("median_fwd_pe")
                _uv_med_txt = (f"{_uv_med:.1f}"
                               if isinstance(_uv_med, (int, float))
                               and np.isfinite(_uv_med) else "—")
                _md_html(
                    f"<div style='background:{_fq_bg()};color:{_fq_ink()};"
                    f"border:1px solid {_fq_line2()};border-left:5px solid #3fbf7f;"
                    f"border-radius:10px;padding:10px 14px;margin:8px 0;'>"
                    f"<b style='color:#3fbf7f'>Value scale</b>"
                    f" · {_uv_scored:,} names scored"
                    f" · {_uv_fwd:,} on forward EPS"
                    f" · {_uv_trail:,} on a cheap trailing P/E"
                    f"<div style='color:{_fq_muted()};font-size:12px;margin-top:4px'>"
                    f"Median forward P/E on this list: {_esc(_uv_med_txt)}. "
                    f"Earnings yield is forward EPS ÷ last close."
                    f"</div></div>")
                if _udf is None or (isinstance(_udf, pd.DataFrame) and _udf.empty):
                    st.warning("No names passed. Lower the market-cap or volume gate.")
                else:
                    _show = _udf.copy()
                    _show = _apply_safe_ai(_show, "uv")
                    _show = _apply_thatbiz(_show, "uv")
                    _show = _apply_shortage(_show, "uv")
                    if _show is None or _show.empty:
                        st.info(_filter_hid_msg("uv"))
                    else:
                        _show = _drop_blank_cols(_show)
                        _show = _stamp_hs(_with_rank(_show))
                        _register_scan_list("Undervalued", _show)
                        _m1, _m2, _m3 = st.columns(3)
                        _m1.metric("Names", len(_show))
                        try:
                            _m2.metric("Top Value", f"{float(_show['Value'].max()):.0f}")
                        except Exception:
                            _m2.metric("Top Value", "—")
                        try:
                            _m3.metric("Median yield",
                                       f"{float(_show['Yield'].median()):.1%}")
                        except Exception:
                            _m3.metric("Median yield", "—")

                        def _uv_band_css(v):
                            if v == "Deep":
                                return "color: #3fbf7f; font-weight: 700"
                            if v == "Cheap":
                                return "color: #E8C872; font-weight: 700"
                            return ""

                        def _uv_value_css(v):
                            try:
                                x = float(v)
                            except (TypeError, ValueError):
                                return ""
                            if x >= 75:
                                return "color: #3fbf7f; font-weight: 700"
                            if x >= 62:
                                return "color: #E8C872; font-weight: 700"
                            return ""

                        _uv_fmt = {k: v for k, v in {
                            "Value": "{:.0f}",
                            "Fwd PE": "{:.1f}",
                            "Yield": "{:.1%}",
                            "Trail PE": "{:.1f}",
                            "P/B": "{:.2f}",
                            "P/S": "{:.2f}",
                            "Target": "{:+.0%}",
                            "Off high": "{:.0%}",
                            "FCF yield": "{:.1%}",
                            "OE Yield": "{:.1%}",
                            "ROIC": "{:.1%}",
                            "F-Score": "{:.0f}",
                            "Margin": "{:.1%}",
                            "Earn g": "{:+.0%}",
                            "Rev g": "{:+.0%}",
                            "Price": "${:,.2f}",
                            "Mkt cap": "${:,.0f}",
                        }.items() if k in _show.columns}
                        _uv_styled = _style_health_setup(
                            _show.style.format(_uv_fmt, na_rep="—"))
                        if "Value" in _show.columns:
                            _uv_styled = _uv_styled.map(_uv_value_css, subset=["Value"])
                        if "Band" in _show.columns:
                            _uv_styled = _uv_styled.map(_uv_band_css, subset=["Band"])
                        _uv_order = [
                            "#", "Ticker", "Sector", "Value", "Band",
                            "Fwd PE", "Yield", "Trail PE", "P/B", "P/S",
                            "Target", "Off high", "FCF yield", "OE Yield",
                            "ROIC", "F-Score", "Margin", "Earn g", "Rev g",
                            "Price", "Mkt cap",
                        ]
                        _uv_order = _order_with_cat(_uv_order, _show)
                        if not _uv_advanced:
                            _uv_basic_hide = {
                                "Band", "P/B", "Yield", "P/S", "F-Score",
                                getattr(ce, "CAT_UP_COL", "▲ Up"),
                            }
                            _uv_order = [c for c in _uv_order if c not in _uv_basic_hide]
                        _sel_uv = _hub_df(
                            _uv_styled, width=_DF_WIDTH, hide_index=True,
                            height=_fit_list_height(len(_show)),
                            on_select="rerun", selection_mode="single-row",
                            key="uv_table",
                            column_order=_uv_order,
                            column_config=_scan_col_cfgs())
                        st.caption("Tap a row for the chart, cards, and company profile.")
                        st.download_button(
                            "⬇ Download CSV", _show.to_csv(index=False),
                            "undervalued.csv", "text/csv", key="uv_csv")
                        _scan_hub_pick_and_show(
                            _sel_uv, _show, "uv_inline", "uvaz",
                            source="Undervalued")
            else:
                st.info("Hit **Find undervalued names** to score the dump. "
                        "Nothing runs until then.")
        _hub_keep_save("uv", ("uv_",))


    # ── ❓ scan hub help ─────────────────────────────────────────────────
    if _main == "Help":
        _render_scan_hub_help()


    # ── 🌡 pressure ──────────────────────────────────────────────────────
    if _main == "Cascade Map" and _map == "Cascade Pressure":
        _hub_title("🌡 Cascade Pressure", "#FF8FA3")
        if not st.session_state.get("mw_cascade_loaded"):
            _cascade_idle_note()
        else:
            st.caption("The upstream source of every wave: global net liquidity. "
                       "Rising pressure = waves travel far. Draining = fade the rallies.")
            try:
                p = _pressure()
                g_l, g_r = st.columns([6, 1])
                g_l.markdown(f"### {p['gauge_label']}")
                with g_r.popover("❓"):
                    st.markdown(HELP["gauge"])
                c = p["components"]
                m1, m2, m3 = st.columns(3)
                if "Net US Liquidity ($tn)" in c:
                    m1.metric("Net US Liquidity", f"${c['Net US Liquidity ($tn)']:,.2f}tn",
                              delta=f"{c.get('NetLiq Δ 21d ($bn)', 0):+,.0f} $bn / 21d",
                              help=HELP["netliq"] + "  \nΔ: " + HELP["netliq_d"])
                if "Stablecoin Supply ($bn)" in c:
                    m2.metric("Stablecoin Supply", f"${c['Stablecoin Supply ($bn)']:,.0f}bn",
                              delta=f"{c.get('Stables Δ 21d ($bn)', 0):+,.1f} $bn / 21d",
                              help=HELP["stables"] + "  \nΔ: " + HELP["stables_d"])
                if "HY Spread (%)" in c:
                    m3.metric("HY Credit Spread", f"{c['HY Spread (%)']:.2f}%",
                              delta=f"{c.get('HY Δ 21d (bp)', 0):+,.0f} bp / 21d",
                              delta_color="inverse",   # tightening (down) = good = green
                              help=HELP["hy"] + "  \nΔ: " + HELP["hy_d"])
                g1, g2 = st.columns(2)
                if "netliq" in p:
                    g1.markdown("**Net US Liquidity ($tn)** — Fed BS − TGA − RRP")
                    with g1:
                        _theme_line(p["netliq"].tail(500), 220, "mw_netliq")
                if "stables" in p:
                    g2.markdown("**Stablecoin supply ($bn)** — crypto dry powder")
                    with g2:
                        _theme_line(p["stables"].tail(500), 220, "mw_stables")
                if "hy_oas" in p:
                    st.markdown("**High-yield credit spread (%)** — the market's blood pressure (down = risk-on)")
                    _theme_line(p["hy_oas"].tail(500), 200, "mw_hy")
                for err in p.get("errors", []):
                    st.caption(f"⚠️ {err}")
            except Exception as e:
                st.warning(f"Pressure feeds unavailable right now: {e}")


        # ── 🛰 sentinels ─────────────────────────────────────────────────────
    if _main == "Cascade Map" and _map == "Cascade Sentinels":
        _hub_title("🛰 Cascade Sentinels", "#FFD15C")
        if not st.session_state.get("mw_cascade_loaded"):
            _cascade_idle_note()
        else:
            closes, asof = _require_closes()
            st.caption("The early-warning line — fast assets that react to pressure "
                       "changes first. Crypto trades all weekend. Oil and natural gas "
                       "are the energy and power shock gauges; UNG is a gauge, not a holding.")
            sb = ce.sentinel_board(closes)
            if sb.empty:
                st.info("No sentinel data loaded.")
            else:
                _show_df(
                    sb.style.format({"Last": "{:,.2f}", "5d %": "{:+.1f}%",
                                     "21d %": "{:+.1f}%", "ImpulseZ": "{:+.2f}"})
                    .map(lambda v: f"color:{GREEN}" if isinstance(v, str) and "surging" in v
                         else (f"color:{RED}" if isinstance(v, str) and "dumping" in v else ""),
                         subset=["Signal"])
                    .map(lambda v: _css_sign(v, dead=0.75), subset=["ImpulseZ"])
                    .map(lambda v: _css_sign(v, dead=0.5), subset=["5d %", "21d %"]),
                    width=_DF_WIDTH, hide_index=True,
                    column_config=_scan_col_cfgs({
                        "Sentinel": st.column_config.Column(help=HELP["sentinel_why"]),
                        "Last": st.column_config.Column(help="Latest close (or last trade for 24/7 assets)."),
                        "5d %": st.column_config.Column(help="Return over the last 5 sessions — the raw move behind the impulse."),
                        "21d %": st.column_config.Column(help="Return over the last month of sessions — the slower trend context."),
                        "ImpulseZ": st.column_config.Column(help=HELP["impulse"]),
                        "Signal": st.column_config.Column(help=HELP["sig_col"]),
                    }))
                with st.expander("❓ Why these assets are the sentinels"):
                    st.markdown(HELP["sentinel_why"])
                hot = sb[sb.ImpulseZ.abs() >= ce.WAVE_Z]
                if not hot.empty:
                    names = ", ".join(hot.Sentinel)
                    st.markdown(f"⚡ **Sentinels firing:** {names} — check the Cascade "
                                "Map for where these waves historically travel next.")


        # ── 📅 forced flows ──────────────────────────────────────────────────
    if _main == "Cascade Map" and _map == "Cascade Sentinels":
        if not st.session_state.get("mw_cascade_loaded"):
            pass
        else:
            st.markdown("#### 🏛 Bond master switch — the risk-free rate & credit spreads")
            try:
                _bond = ce.bond_master_switch(closes)
            except Exception as _be:
                _bond = {}; st.caption(f"Bond reading unavailable: {_be}")
            if _bond.get("available"):
                _bz = _bond.get("score")
                _bc = (RED if (_bz is not None and _bz <= -1.5) else
                       "#d0b040" if (_bz is not None and _bz <= -0.75) else
                       GREEN if (_bz is not None and _bz >= 1.0) else DIM)
                st.markdown(f"""<div style="background:{_fq_bg()};color:{_fq_ink()};border:1px solid {_fq_line()};
                    border-left:5px solid {_bc};border-radius:10px;padding:12px 16px;margin-bottom:8px;">
                    <div style="font-weight:700;font-size:15px;">{_esc(_bond.get('warning',''))}</div>
                    <div style="color:{_fq_muted()};font-size:12px;margin-top:6px;">
                    The bond market is bigger than the stock market and prices everything
                    else off the risk-free rate. But only ONE bond signal earned a vote here:
                    <b>junk-credit spreads</b>. Tested on 3 years of real data, widening HY
                    spreads preceded weaker equities (rank IC +0.16 vs SPY 21 days out;
                    widest quintile +0.60% vs +2.00%). Investment-grade spreads showed
                    nothing, and rising long yields actually preceded <i>stronger</i>
                    equities in this sample — so those are shown as context and never scored.
                    </div></div>""", unsafe_allow_html=True)
                _bl = pd.DataFrame(_bond["legs"])
                _bl["Role"] = np.where(_bl.scored, "✅ scored", "· context")
                _show_df(
                    _bl[["leg", "z", "move", "Role", "note"]]
                    .rename(columns={"leg": "Signal", "z": "z-score",
                                     "move": "21d move %", "note": "Reading"})
                    .style.format({"z-score": "{:+.2f}", "21d move %": "{:+.2f}%"})
                    .map(lambda v: _css_sign(v) if isinstance(v, (int, float)) else "",
                         subset=["z-score"]),
                    width=_DF_WIDTH, hide_index=True,
                    column_config=_scan_col_cfgs({
                        "z-score": st.column_config.Column(help="How unusual this 21-day move is versus its own past year. Negative on a spread proxy = spreads WIDENING."),
                        "Role": st.column_config.Column(help="Only the junk-credit leg tested predictive, so only it votes in the macro advisor."),
                    }))
                st.caption("Why price ratios: HYG/IEF and LQD/IEF compare corporate bonds "
                           "against duration-matched treasuries, so the ratio falling means "
                           "credit is demanding more yield — spreads widening — without "
                           "needing a yield feed.")
            st.divider()
            st.markdown("#### 🇯🇵 Yen carry trade monitor")
            try:
                _cm = ce.yen_carry_monitor(closes)
            except Exception:
                _cm = {}
            if _cm:
                _lc = {"unwind": RED, "stirring": "#d0b040", "carry_on": GREEN,
                       "calm": GREEN, "na": DIM}.get(_cm["level"], DIM)
                _chip = lambda lab, v, inv=False: (
                    f"<span style='background:{_fq_chip()};border:1px solid {_fq_line()};border-radius:6px;"
                    f"padding:3px 10px;font-size:12px;font-family:monospace;'>"
                    f"{lab} <b style='color:"
                    + (DIM if v is None else (RED if ((v >= 0.75) if inv else (v <= -0.75))
                       else (GREEN if ((v <= -0.75) if inv else (v >= 0.75)) else DIM)))
                    + f";'>{'—' if v is None else f'{v:+.1f}z'}</b></span>")
                st.markdown(f"""<div style="background:{_fq_bg()};color:{_fq_ink()};border:1px solid {_fq_line()};
                    border-left:5px solid {_lc};border-radius:10px;padding:12px 16px;margin-bottom:8px;">
                    <div style="font-weight:700;font-size:15px;">{_cm['label']}</div>
                    <div style="display:flex;gap:8px;flex-wrap:wrap;margin:8px 0;">
                      {_chip("🇯🇵 Yen (FXY)", _cm['yen_z'])}
                      {_chip("Nikkei", _cm['nikkei_z'])}
                      {_chip("QQQ", _cm['qqq_z'])}
                      {_chip("BTC", _cm['btc_z'])}
                      {_chip("VIX", _cm['vix_z'], inv=True)}
                      <span style='background:{_fq_chip()};border:1px solid {_fq_line()};border-radius:6px;
                        padding:3px 10px;font-size:12px;font-family:monospace;'
                        title="Yen impulse amplified by how many risk assets confirm the drain — the unwind signature is COINCIDENCE, not any single number.">
                        carry stress <b style='color:{_lc};'>{_cm['stress']:.1f}</b></span>
                    </div>
                    <div style="color:{_fq_muted()};font-size:12px;">
                      {"Confirming: " + " · ".join(_cm['confirms']) if _cm['confirms'] else "No risk-asset confirmation — yen moves alone are currency noise, not forced deleveraging."}
                    </div>
                    <div style="color:{_fq_muted()};font-size:12px;margin-top:6px;">
                      <b>The mechanism:</b> the world borrows at Japan's near-zero rates to fund
                      risk positions everywhere. When the BoJ tightens or the yen surges, every
                      yen-funded long gets margin-called at once — yen ▲ + QQQ/BTC ▼ + VIX ▲
                      <i>simultaneously</i> is the signature (Aug 5, 2024). A weakening yen is
                      the opposite: fresh carry = a global risk tailwind. A true unwind
                      auto-flips the Top 20's regime to 🌩 Shock.
                    </div></div>""", unsafe_allow_html=True)
            st.markdown("#### 🔭 Ratio sentinels — relationships that lead")
            st.caption("Two assets divided by each other strip out the market and "
                       "leave the message. These ratios historically turn before "
                       "the index does.")
            try:
                _rs = ce.ratio_sentinel_impulses(closes)
            except Exception:
                _rs = pd.DataFrame()
            if _rs.empty:
                st.info("Ratio sentinels need their components in the node history — "
                        "hit 🔄 Refresh on the Cascade Map after deploying the "
                        "expanded node list.")
            else:
                for _, r in _rs.iterrows():
                    zc = GREEN if r.z >= 1.0 else (RED if r.z <= -1.0 else DIM)
                    arrow = "▲" if (pd.notna(r.trend63) and r.trend63 > 0) else "▼"
                    ac = GREEN if arrow == "▲" else RED
                    st.markdown(f"""<div style="display:flex;align-items:center;gap:12px;
                        background:{_fq_bg()};color:{_fq_ink()};border:1px solid {_fq_line()};border-radius:8px;
                        padding:8px 14px;margin-bottom:6px;">
                        <span style="font-family:monospace;font-weight:700;min-width:96px;">{r['pair']}</span>
                        <span style="min-width:150px;font-size:13px;">{r['name']}</span>
                        <span style="font-family:monospace;color:{zc};min-width:76px;"
                              title="Impulse z of the ratio's 5-day move vs its own 6-month history — same wave math as the nodes.">z {r.z:+.1f}</span>
                        <span style="font-family:monospace;color:{ac};min-width:66px;"
                              title="63-session trend of the ratio.">{arrow} {r.trend63:+.1%}</span>
                        <span style="color:{_fq_muted()};font-size:12px;flex:1;">{r['meaning']}</span>
                        </div>""", unsafe_allow_html=True)

    if _main == "Cascade Map" and _map == "Forced Flows":
        _hub_title("📅 Forced Flows", "#6EE7B7")
        if not st.session_state.get("mw_cascade_loaded"):
            _cascade_idle_note()
        else:
            st.caption("The closest thing to prophecy that legally exists: flows that "
                       "are scheduled and price-insensitive. They don't care what the "
                       "chart looks like — they have to trade.")
            with st.expander("❓ Why scheduled flows are tradeable"):
                st.markdown(
                    "Index funds, pensions, and dealers are **forced** to trade on "
                    "these dates regardless of price — a rebalance must buy the "
                    "added stock at the close, a pension must restore its 60/40 mix "
                    "at month-end, dealers must hedge expiring options. Because the "
                    "flow is mechanical and the date is public, the pressure it "
                    "creates (and the reversal after it passes) is one of the few "
                    "genuinely knowable things in markets. Each card explains its "
                    "own mechanism.")
            ff = ce.forced_flows(closes=closes)
            _plan = list(ff.attrs.get("plan") or [])
            _measured = str(ff.attrs.get("measured") or "")
            st.markdown("#### Buy / sell plan")
            st.caption("Only the forced trades that are open now or start within "
                       "three weeks. One row is one action. Size is small, and a "
                       "row is not a view on the company. "
                       + (_measured if _measured else ""))
            for _row in _plan:
                _act = str(_row.get("action") or "WAIT")
                if _act == "BUY":
                    _klass, _col = "mw-good", GREEN
                elif _act == "SELL":
                    _klass, _col = "mw-bad", RED
                else:
                    _klass, _col = "mw-gold", "#C6A15B"
                st.markdown(
                    f"""<div style="background:{_fq_bg()};color:{_fq_ink()};border:1px solid {_fq_line()};
                    border-left:4px solid {_col};border-radius:10px;padding:10px 14px;margin-bottom:8px;">
                    <span class="{_klass}" style="color:{_col};font-weight:700;">{_act}</span>
                    <span style="font-weight:700;"> {_esc(_row.get('what') or '')}</span>
                    <span style="color:{_fq_muted()};"> · {_esc(_row.get('when') or '')}</span><br>
                    <span style="font-size:13px;">{_esc(_row.get('why') or '')}</span><br>
                    <span style="color:{_fq_muted()};font-size:12px;">Exit: {_esc(_row.get('exit') or '')}</span>
                    </div>""", unsafe_allow_html=True)
            st.markdown("#### Calendar")
            for _, ev in ff.iterrows():
                days = (pd.Timestamp(ev.Date).date() - pd.Timestamp.today().date()).days
                _when = "today" if days == 0 else (f"in {days}d" if days > 0 else "open now")
                st.markdown(
                    f"""<div style="background:{_fq_bg()};color:{_fq_ink()};border:1px solid {_fq_line()};
                    border-radius:10px;padding:12px 14px;margin-bottom:10px;">
                    <span style="color:{ACCENT};font-weight:700;">{ev.Date:%a %b %d}</span>
                    <span style="color:{_fq_muted()};"> · {_when}</span><br>
                    <span style="font-weight:700;font-size:15px;">{ev.Event}</span><br>
                    <span style="color:{_fq_muted()};font-size:13px;">{ev.Why}</span>
                    <div style="margin-top:8px;font-size:13px;line-height:1.7;">
                      <span style="color:{ACCENT};">👥 Who's forced:</span> {ev.Who}<br>
                      <span style="color:{ACCENT};">💰 What they trade:</span> {ev.What}<br>
                      <span style="color:{ACCENT};">🎯 What to watch:</span> {ev.Watch}
                    </div>
                    <div style="margin-top:8px;background:{_fq_chip()};border:1px solid {_fq_line()};
                      border-radius:8px;padding:8px 12px;font-size:13px;line-height:1.6;">
                      <span style="color:{GREEN};font-weight:700;">{ev.Buy}</span>
                    </div></div>""", unsafe_allow_html=True)


        # ── 🔬 validation lab ────────────────────────────────────────────────
    if _main == "Cascade Map" and _map == "Cascade Validation Lab":
        _hub_title("🔬 Cascade Validation Lab", "#F0A6FF")
        if not st.session_state.get("mw_cascade_loaded"):
            _cascade_idle_note()
        else:
            closes, asof = _require_closes()
            st.caption("Trust nothing you haven't walk-forward tested. This re-runs "
                       "the honest experiment: weekly, re-estimate the graph on "
                       "trailing data only, follow the top-5 wave forecasts, compare "
                       "to the equal-weight universe.")
            if st.button("🔬 Run walk-forward validation", type="primary"):
                with st.spinner("Walking forward through history — a few minutes…"):
                    bt, summ = ce.backtest(closes)
                if not summ:
                    st.warning("Not enough history to validate — need ~1.5 years of data.")
                else:
                    c = st.columns(4)
                    c[0].metric("Periods", summ["periods"], help=HELP["periods"])
                    c[1].metric("Mean 10d fwd", f"{summ['mean_fwd']:+.2%}",
                                f"{summ['mean_excess']:+.2%} vs universe",
                                help=HELP["mean_fwd"])
                    c[2].metric("Beat universe", f"{summ['hit_vs_bench']:.0%}",
                                help=HELP["beat"])
                    c[3].metric("Sharpe (strat vs univ)",
                                f"{summ['sharpe']:.2f} / {summ['bench_sharpe']:.2f}",
                                help=HELP["sharpe"])
                    def _span(v):
                        col = GREEN if v > 0 else (RED if v < 0 else DIM)
                        return f"<span style='color:{col};font-weight:700'>{v:+.2%}</span>"
                    st.markdown(
                        f"**Honesty split** — 1st half excess: {_span(summ['h1_excess'])} · "
                        f"2nd half excess: {_span(summ['h2_excess'])} "
                        + ("✅ holds up out-of-sample" if summ['h2_excess'] > 0 else
                           "⚠️ second half is weak — treat forecasts skeptically"),
                        unsafe_allow_html=True)
                    with st.expander("❓ What the honesty split means"):
                        st.markdown(HELP["honesty"])
                    eq = (1 + bt.set_index("date")[["strat", "bench"]]).cumprod()
                    _theme_line(eq, 260, "mw_val_eq")
                    _show_df(
                        bt.tail(20).style.format(
                            {"strat": "{:+.2%}", "bench": "{:+.2%}", "excess": "{:+.2%}"})
                        .map(lambda v: _css_sign(v), subset=["strat", "excess"])
                        .map(lambda v: f"color:{_fq_muted()}", subset=["bench"]),
                        width=_DF_WIDTH, hide_index=True,
                        column_config=_scan_col_cfgs({
                            "strat": st.column_config.Column(help="Direction-adjusted mean return of the top-5 forecasts that week."),
                            "bench": st.column_config.Column(help="Equal-weight universe over the same horizon — the bar to beat."),
                            "excess": st.column_config.Column(help="strat minus bench: green = the forecasts earned their keep that week."),
                        }))
            st.caption("One year is one regime. Cascade edges break when regimes "
                       "flip — that is why they are re-estimated every week and why "
                       "this tab exists. Not investment advice.")


        # ── 📖 guide: every wave, every term, every key ──────────────────────
    if _main == "Cascade Map" and _map == "Guide":
        _hub_title("📖 Guide", "#F4F8FF")
        if st.session_state.get("mw_cascade_loaded"):
            _try_closes()
        else:
            st.caption("Node prices stay unloaded until you hit Refresh on Market Weather.")
        _cats = {"core": "🏛 Core Indices", "sector": "🏭 Sectors",
                 "theme": "🎯 Themes & Industries", "factor": "🧬 Factors",
                 "breadth": "📊 Breadth", "country": "🌍 Countries",
                 "commodity": "⛏ Commodities", "rates": "🏦 Rates & Credit",
                 "fx": "💱 Currencies", "crypto": "₿ Crypto", "vol": "🌪 Volatility"}
        _by_cat = {}
        for sym, meta in ce.NODES.items():
            _by_cat.setdefault(meta[1] if len(meta) > 1 else "other", []).append(
                (sym, meta[0]))
        st.markdown(f"### 🌊 All {len(ce.NODES)} waves the cascade watches")
        st.caption(f"Any of these whose 5-day flow impulse crosses ±{ce.WAVE_Z} z "
                   "becomes an active wave (the Top 20's tailwind pillar listens "
                   "at a looser ±1.0). This list renders straight from the engine, "
                   "so it can never go stale.")
        for cat, label in _cats.items():
            if cat not in _by_cat:
                continue
            chips = " ".join(
                f"<span style='display:inline-block;background:{_fq_bg()};color:{_fq_ink()};border:1px solid "
                f"{_fq_line()};border-radius:6px;padding:2px 10px;margin:2px;font-size:12px;'>"
                f"<b style='font-family:monospace;'>{s}</b> "
                f"<span style='color:{_fq_muted()};'>{n}</span></span>"
                for s, n in _by_cat[cat])
            st.markdown(f"<div style='margin:6px 0;'><span style='color:{ACCENT};"
                        f"font-size:12px;letter-spacing:1px;text-transform:uppercase;'>"
                        f"{label} ({len(_by_cat[cat])})</span><br>{chips}</div>",
                        unsafe_allow_html=True)

        st.divider()
        st.markdown("### 🛰 Sentinels")
        st.caption("Fast, frictionless assets that react to pressure changes first — "
                   "plus ratio sentinels, where two assets divided by each other "
                   "strip out the market and leave the message.")
        st.markdown("**Single-asset sentinels:** " + " · ".join(
            f"`{s}` {ce.NODES.get(s, (s,))[0]}" for s in ce.SENTINELS))
        st.markdown("**Ratio sentinels:**")
        for pair, (nm, meaning) in ce.RATIO_SENTINELS.items():
            st.markdown(f"- **{pair}** ({nm}) — {meaning}")

        st.divider()
        st.markdown("### 📖 Glossary — every term in the app")
        for term, defn in [
            ("Flow impulse (z)", "A node's 5-day return, scored against its own last 6 months. z = +2 means a move twice as unusual as typical — money arriving fast."),
            ("Wave", f"A node whose |impulse z| ≥ {ce.WAVE_Z}. That's the 'storm forming' threshold."),
            ("Storm track (edge)", f"A validated lead-lag path: when node A surges, node B historically follows within ~{ce.EDGE_HORIZON} sessions. Estimated walk-forward, kept only when |IC| ≥ {ce.EDGE_MIN_ABS_IC}."),
            ("IC (information coefficient)", "Rank correlation between the leader's move and the follower's later move. 0 = useless, 0.2 = strong for markets. Sign gives direction."),
            ("Hit rate", "When the leader fired hard historically, how often the follower moved the predicted way. 60%+ on many samples is a real tilt."),
            ("Tailwind / Cascade Push", "Sum over active waves of (this stock's historical response to that wave × the wave's current strength). Positive = the water is already flowing toward it."),
            ("Analog forecast", "We find every past (day, stock) that looked like this one does now — same momentum percentile, range position, volume buzz, trend — and report what actually happened to them next. A distribution, not a prophecy."),
            ("Landing zone", "The middle 80% of analog outcomes (10th to 90th percentile). Its WIDTH is the risk."),
            ("Pop / crash odds", "Share of analogs that gained/lost 15%+ in 21 sessions, with the lift vs an average stock's base rate."),
            ("Macro regime", "The app's live read of the environment from oil, the dollar, VIX, gold, credit, Shiller CAPE, and the pressure gauge. Playbooks include Easy Money, Hot Inflation, Risk-On Calm, Fear / Risk-Off, Rising Dollar, Debasement, Reserve Reset, AI Power & Credit, Yen Carry, Diesel Crisis, and No Clear Driver. Full writeups live in Help → Lenses."),
            ("Macro lens", "A playbook overlaid on Top 20, ShakeOut, or APEX. Each tab has its own lens and Recommend button. It re-orders names that already passed that tab's filter. It does not change the Felix score, cascade score, analog odds, shakeout checklist, or APEX gates. Off ignores a detected regime; Auto uses the live call; a named lens is a what-if."),
            ("MacroFit", "Sector × industry multiplier from the current lens. Auto shrinks it toward 1.00 when the live tape does not confirm the lead sector."),
            ("Pressure gauge", "Net Fed liquidity + stablecoin flows + credit spreads combined into −3…+3. Positive = money looking for a home."),
            ("RVOL", "Recent volume vs its own average. 2.5x+ means attention arrived."),
            ("Piotroski", "9-point fundamental health checklist. 7+ = fortress."),
            ("ROIC / ROCE", "Return on invested capital / capital employed — how much profit each dollar in the business generates. Felix's favorite lenses; 15%+ is elite."),
            ("OE Yield", "Owner-earnings yield — real cash generated relative to price."),
            ("Yen carry trade", "The world's funding trade: borrow at Japan's ~0% rates, buy risk assets globally. A surging yen margin-calls all of it at once — the Cascade Sentinels tab watches for the unwind signature (yen ▲ + QQQ/BTC ▼ + VIX ▲ together), and a confirmed unwind forces the regime to Shock."),
            ("Catalysts", "Signed dump-backed flags plus news. Up: WASH OUT, EARN ↑, BREAKOUT, M&A, FDA, DEAL. Down: SELL OFF, GAP UP, OFFERING, LEGAL, SQUEEZE. Ranked by net score, not tag count."),
        ]:
            st.markdown(f"- **{term}** — {defn}")

        st.divider()
        st.markdown("### 🌊 Reading the Flow Map")
        st.caption("The Flow Map lives in the Cascade Map tab under "
                   "\"🔬 For the technically minded.\" It's a Sankey diagram — a "
                   "picture of what's currently pushing what.")
        st.markdown(
            "Think of it as a river system for money. On the **left** are the "
            "markets making waves right now — the ones whose prices just moved "
            "unusually fast. On the **right** are the markets those waves "
            "historically flow toward. The **ribbons** connecting them are the "
            "storm tracks: each one is a lead-lag relationship the engine found in "
            "years of history.\n\n"
            "How to read it at a glance:\n"
            "- **Left nodes (sources)** are labelled with their wave strength "
            "(`z`). Green = the source is surging, red = it's dropping. The bigger "
            "the number, the more unusual the move.\n"
            "- **Right nodes (targets)** show how many separate waves are hitting "
            "them. Green = the net push is upward, red = downward.\n"
            "- **Ribbon width** = how strong and reliable that track is. Fat "
            "ribbon = a relationship that's held up well historically.\n"
            "- **Ribbon color** = direction of the push: green ribbon nudges the "
            "target **up**, red nudges it **down**.\n"
            "- **Several ribbons landing on one target** = independent waves all "
            "agreeing. That convergence is the strongest signal on the map — it's "
            "what the forecast cards call \"conviction.\"\n"
            "- **Hover or tap a ribbon** to see its exact stats (its IC and how "
            "often it's been right).\n\n"
            "In one sentence: *follow the fat green ribbons converging on a single "
            "market — that's where the cascade is pointing hardest.* The plain "
            "forecast cards at the top of the Cascade Map tab are just this same "
            "information rewritten in plain English, so you rarely need the map "
            "itself unless you want to see the whole web at once.")

        st.divider()
        st.markdown("### 🔬 What has actually been validated")
        st.markdown(
            "Not every part of this app earns the same trust. Walk-forward tested on "
            "real data, out of sample:\n\n"
            "| Layer | Verdict |\n|---|---|\n"
            "| Sector money flow (Top 20 filter + tilt) | ✅ **+3.41% excess / 21 sessions**, 60% hit, positive in both halves. Cold sectors underperform, so the signal is directional. |\n"
            "| Signed catalysts | Walk-forward on the nightly gz (Aug 2025–Oct 2026): **WASH OUT +0.93%/5d**, **SELL OFF −2.98%/5d**, **GAP UP fade −1.24%/5d**, BREAKOUT +0.61%/21d. News M&A/FDA/offering are not dump-timed. |\n"
            "| Analog forecast (Stock Lookup / Best Odds) | ✅ Distributional, not directional — it reports what look-alikes actually did, on 300+ cases minimum. |\n"
            "| APEX FLOW daily | ✅ 60.2% win rate vs 50.7% baseline on 984 held-out tickers. Intraday is **unvalidated**. |\n"
            "| Cascade edges / storm tracks | ❌ **No out-of-sample skill.** 49% directional accuracy over 52 windows on 804 sessions × 91 nodes — a coin flip at every threshold tested. |\n"
            "| Cascade tailwind pillar (29 pts of Cascade Score) | ⚠️ **Unresolved.** The nightly dump only keeps 1 year, giving 8 test points. No evidence for or against. |\n\n"
            "The cascade edge result held up against reduced node sets, edge "
            "persistence filters and longer horizons. A positive control — a "
            "synthetic edge planted in the data — *was* detected in 81% of windows "
            "at 77% accuracy, so the engine works; the effect simply is not there "
            "in liquid ETFs at a 10-day horizon. That matches the published "
            "literature, where exploitable lead-lag effects are an intraday "
            "phenomenon that decays within minutes.")
        st.caption("Keeping this table honest is the point. If a layer earns its "
                   "keep later, the evidence goes here.")

        st.divider()
        st.markdown("### 💾 Export the node history")
        st.caption("The node panel is built at runtime and lives on the server's "
                   "ephemeral disk — it is not in the repo. Download it here to "
                   "back-test offline or to share for analysis.")
        try:
            _exp = closes.copy()
            _csv = _exp.to_csv().encode("utf-8")
            st.download_button(
                f"⬇️ Download node history ({_exp.shape[0]} sessions × "
                f"{_exp.shape[1]} nodes)", _csv,
                file_name=f"moneyweather_nodes_{asof}.csv", mime="text/csv",
                key="dl_nodes")
        except Exception as _de:
            st.caption(f"Export unavailable: {_de}")

        st.divider()
        st.markdown("### ⚙️ How the data flows")
        st.markdown(
            f"- **Stock Lookup chain:** nightly dump → Alpaca keys → yfinance — the "
            "source badges on every lookup show which fed the screen. Live 1-min "
            "bars stay Alpaca then Yahoo (the dump is daily-only).\n"
            "- **Node history:** Alpaca batch + Yahoo gap-fill, cached ~1h; the 🔄 "
            "button on the Cascade Map forces a fresh pull (and keeps your old data "
            "if the feeds fail).\n"
            "- **Nightly dump:** ~5,700 stocks with OHLCV + fundamentals from your "
            "scan pipeline — first source for daily history, catalysts, and Scan Hub. "
            "Refreshes once a day.\n"
            f"- **Versions:** engine v{getattr(ce, 'ENGINE_VERSION', '?')} — app and "
            "engine check each other at startup, so a half-deployed update fails "
            "loudly instead of mysteriously.")
        st.caption("Probability tilts, not prophecy. Position sizing is the only "
                   "opinion that matters. Not investment advice.")

st.markdown(
    (("<style>" + _money_green_css() + "</style>")
     if _look_name() in ("Fortune", "Private Bank") else "")
    + f'<div id="mw-paint" data-look="{_look_name()}" hidden></div>',
    unsafe_allow_html=True)
_embed_html(
        """<script>
(function () {
  var root = window.parent || window;
  var doc = root.document;
  var GREEN = "#3fbf7f";
  var painting = false;
  function themeNavy(c) {
    var m = /rgba?\((\d+),\s*(\d+),\s*(\d+)/.exec(String(c || ""));
    if (!m) return false;
    var r = +m[1], g = +m[2], b = +m[3];
    function near(R, G, B) {
      return Math.abs(r - R) < 3 && Math.abs(g - G) < 3 && Math.abs(b - B) < 3;
    }
    return near(8, 19, 37) || near(14, 17, 23) || near(22, 52, 79) || near(13, 17, 23) || near(30, 33, 48) || near(26, 28, 36);
  }
  function navyInk(c) {
    var m = /rgba?\((\d+),\s*(\d+),\s*(\d+)/.exec(String(c || ""));
    if (!m) return false;
    var r = +m[1], g = +m[2], b = +m[3];
    return b > r + 6 && b >= g && b < 170 && r < 70 && g < 110 && (r + g + b) < 280;
  }
  function gridCanvas(ctx) {
    var canvas = ctx && ctx.canvas;
    if (!canvas) return false;
    if (canvas.closest && canvas.closest(".js-plotly-plot, [data-testid='stPlotlyChart']")) return false;
    if (canvas.closest && canvas.closest("[data-testid='stDataFrame']")) return true;
    return !canvas.isConnected;
  }
  function installGridHook() {
    if (root.__mwGridHook) return;
    root.__mwGridHook = true;
    var proto = root.CanvasRenderingContext2D && root.CanvasRenderingContext2D.prototype;
    if (!proto) return;
    function fortune() {
      if (root.__mwLook === "Fortune") return true;
      var mark = doc.getElementById("mw-paint");
      return !!(mark && mark.getAttribute("data-look") === "Fortune");
    }
    ["stroke", "strokeRect"].forEach(function (name) {
      var orig = proto[name];
      if (!orig) return;
      proto[name] = function () {
        if (fortune() && gridCanvas(this) && (themeNavy(this.strokeStyle) || navyInk(this.strokeStyle))) {
          var prev = this.strokeStyle;
          this.strokeStyle = "#E3D5BE";
          var ret = orig.apply(this, arguments);
          this.strokeStyle = prev;
          return ret;
        }
        return orig.apply(this, arguments);
      };
    });
  }
  installGridHook();
  function setImp(el, prop, val) {
    if (!el || !el.style) return;
    if (el.style.getPropertyValue(prop) === val && el.style.getPropertyPriority(prop) === "important") return;
    el.style.setProperty(prop, val, "important");
  }
  function hasOrange(s) {
    var low = String(s || "").toLowerCase();
    if (low.indexOf("e87722") >= 0) return true;
    if (low.indexOf("232") >= 0 && low.indexOf("119") >= 0 && low.indexOf("34") >= 0) return true;
    var m = /rgba?\((\d+)[\s,]+(\d+)[\s,]+(\d+)/.exec(low);
    if (!m) return false;
    var r = +m[1], g = +m[2], b = +m[3];
    return r > 180 && g > 60 && g < 180 && b < 100 && (r - g) > 30;
  }
  function recolorOrange(bg) {
    return String(bg || "")
      .replace(/#e87722/ig, "rgb(63, 191, 127)")
      .replace(/rgba?\(\s*232\s*,\s*119\s*,\s*34(?:\s*,\s*[\d.]+)?\s*\)/ig, "rgb(63, 191, 127)");
  }
  function clearSliderFills() {
    doc.querySelectorAll("[data-mw-track]").forEach(function (el) {
      el.style.removeProperty("background-image");
      el.style.removeProperty("background-color");
      el.removeAttribute("data-mw-track");
    });
  }
  function sliderPct(thumb) {
    var now = parseFloat(thumb.getAttribute("aria-valuenow"));
    var min = parseFloat(thumb.getAttribute("aria-valuemin"));
    var max = parseFloat(thumb.getAttribute("aria-valuemax"));
    if (!(max > min) || isNaN(now)) return null;
    return Math.max(0, Math.min(100, ((now - min) / (max - min)) * 100));
  }
  function sliderTrack(slider) {
    var best = null;
    var bestW = 0;
    slider.querySelectorAll("div").forEach(function (el) {
      if (el.querySelector && el.querySelector("[role='slider']")) return;
      var cs;
      try { cs = (doc.defaultView || root).getComputedStyle(el); } catch (e) { return; }
      var h = parseFloat(cs.height) || 0;
      var w = parseFloat(cs.width) || 0;
      if (h < 1 || h > 16 || w < 40) return;
      var img = cs.backgroundImage || "";
      if (img.indexOf("gradient") < 0 && el.getAttribute("data-mw-track") !== "1") return;
      if (w >= bestW) { best = el; bestW = w; }
    });
    return best;
  }
  function paintSliderFills(look) {
    var rest = look === "Fortune" ? "rgb(227, 213, 190)" : "rgb(36, 48, 68)";
    var fill = "rgb(63, 191, 127)";
    doc.querySelectorAll('[data-testid="stSlider"], [data-testid="stSelectSlider"]').forEach(function (slider) {
      var thumbs = slider.querySelectorAll("[role='slider']");
      if (!thumbs.length) return;
      var pts = [];
      for (var i = 0; i < thumbs.length; i++) {
        var p = sliderPct(thumbs[i]);
        if (p !== null) pts.push(p);
      }
      if (!pts.length) return;
      pts.sort(function (a, b) { return a - b; });
      var track = sliderTrack(slider);
      if (!track) return;
      var g;
      if (pts.length === 1) {
        var p = pts[0];
        g = "linear-gradient(to right, " + fill + " 0%, " + fill + " " + p + "%, "
          + rest + " " + p + "%, " + rest + " 100%)";
      } else {
        var a = pts[0];
        var b = pts[pts.length - 1];
        g = "linear-gradient(to right, " + rest + " 0%, " + rest + " " + a + "%, "
          + fill + " " + a + "%, " + fill + " " + b + "%, " + rest + " " + b + "%, " + rest + " 100%)";
      }
      setImp(track, "background-color", "transparent");
      setImp(track, "background-image", g);
      track.setAttribute("data-mw-track", "1");
    });
  }
  function tickSliders() {
    var mark = doc.getElementById("mw-paint");
    var look = mark ? (mark.getAttribute("data-look") || "") : (root.__mwLook || "");
    if (mark) root.__mwLook = look;
    var money = look === "Fortune" || look === "Private Bank";
    if (!money) {
      clearSliderFills();
      return;
    }
    try { paintSliderFills(look); } catch (e) {}
  }
  function clearImp(el) {
    if (!el || !el.style) return;
    ["background", "background-color", "background-image", "color",
     "-webkit-text-fill-color", "border", "border-color",
     "border-top-color", "border-right-color", "border-bottom-color",
     "border-left-color", "outline-color", "box-shadow", "font-weight",
     "opacity", "fill"].forEach(function (p) {
      el.style.removeProperty(p);
    });
  }
  function isMenuButton(b) {
    if (!b || b.tagName !== "BUTTON") return false;
    if (b.closest && b.closest("[data-testid='stRadio']")) return false;
    var kind = b.getAttribute("kind") || "";
    var tid = b.getAttribute("data-testid") || "";
    var variant = b.getAttribute("data-variant") || "";
    if (variant === "segmented_control" || variant === "pills") return true;
    if (kind.indexOf("segmented_control") === 0 || kind.indexOf("pills") === 0) return true;
    if (tid.indexOf("stBaseButton-segmented_control") === 0 || tid.indexOf("stBaseButton-pills") === 0) return true;
    return b.getAttribute("role") === "radio" && b.closest && !!b.closest("[data-testid='stButtonGroup'], [data-testid='stSegmentedControl'], [data-baseweb='button-group']");
  }
  function clearMenuInline() {
    doc.querySelectorAll("button").forEach(function (b) {
      if (!isMenuButton(b)) return;
      ["background", "background-color", "background-image", "color", "-webkit-text-fill-color", "border", "border-color", "box-shadow", "font-weight", "opacity"].forEach(function (p) {
        b.style.removeProperty(p);
      });
      b.querySelectorAll("p, span, div").forEach(function (n) {
        ["background", "background-color", "color", "-webkit-text-fill-color", "font-weight"].forEach(function (p) {
          n.style.removeProperty(p);
        });
      });
    });
  }
  function clearFortuneChrome() {
    doc.querySelectorAll('button[role="radio"], button[data-testid^="stBaseButton-segmented_control"]').forEach(function (b) {
      clearImp(b);
      b.querySelectorAll("p, span, div").forEach(clearImp);
    });
    doc.querySelectorAll('[data-baseweb="button-group"], [data-baseweb="popover"], [data-baseweb="menu"], [role="listbox"], [role="option"], [data-testid="stAlert"], [data-testid="stNotification"], [data-testid="stStatusWidget"], [data-testid="stSpinner"], [data-testid="stToast"], [data-testid="stToast"] div, [data-testid="stToast"] span, [data-testid="stToast"] p').forEach(clearImp);
    doc.querySelectorAll('[data-baseweb="select"] span, [data-baseweb="select"] div, [data-baseweb="select"] p, [data-testid="stSelectbox"] span, [data-testid="stSelectbox"] p, [data-testid="stSelectbox"] [data-baseweb="select"], [data-testid="stMultiSelect"] [data-baseweb="select"], [data-testid="stRadio"] label, [data-testid="stRadio"] p, [data-testid="stRadio"] span, label[data-testid="stRadioOption"], label[data-testid="stRadioOption"] p').forEach(clearImp);
    doc.querySelectorAll('[data-baseweb="calendar"], [data-baseweb="datepicker"], [data-testid="stDateInput"] input, [data-testid="stDateInput"] div, [data-testid="stDateInput"] svg, [data-testid="stDateInput"] svg path, [data-testid="stTooltipContent"], [data-testid="stTooltipContent"] *, [data-testid="stPopoverBody"], [data-testid="stPopoverBody"] *, [role="tooltip"], [data-baseweb="tooltip"], [data-testid="stFileUploader"] section, [data-testid="stFileUploaderDropzone"], [data-testid="stFileUploader"] section span, [data-testid="stFileUploader"] section small, [data-testid="stFileUploader"] section p, [data-testid="stFileUploader"] section div, [data-testid="stFileUploader"] button, [data-testid="stFileUploader"] button *, [data-testid="stExpander"] details, [data-testid="stExpander"] summary, [data-testid="stExpanderDetails"], [data-testid="stMetricDelta"], .st-key-lk_hits_box').forEach(clearImp);
    doc.querySelectorAll("[data-mw-ring]").forEach(function (el) {
      clearImp(el);
      el.removeAttribute("data-mw-ring");
    });
    doc.querySelectorAll("[style]").forEach(function (el) {
      if (!el.style) return;
      if (el.style.getPropertyPriority("color") === "important"
          || el.style.getPropertyPriority("background-color") === "important"
          || el.style.getPropertyPriority("-webkit-text-fill-color") === "important"
          || el.style.getPropertyPriority("border-top-color") === "important"
          || el.style.getPropertyPriority("border-left-color") === "important") {
        clearImp(el);
      }
    });
  }
  function paint() {
    if (!doc.body) return;
    if (painting) { root.__mwPaintAgain = true; return; }
    var mark = doc.getElementById("mw-paint");
    var look = mark ? (mark.getAttribute("data-look") || "") : "";
    root.__mwLook = look;
    var fortune = look === "Fortune";
    var money = fortune || look === "Private Bank";
    painting = true;
    try {
      if (!money) clearSliderFills();
      if (money) { try { paintSliderFills(look); } catch (e) {} }
      if (!fortune) clearFortuneChrome();
      if (fortune) {
        doc.querySelectorAll('button[data-testid^="stBaseButton-segmented_control"], button[kind^="segmented_control"]').forEach(function (b) {
          ["background", "background-color", "color", "-webkit-text-fill-color", "border", "box-shadow", "opacity"].forEach(function (p) {
            if (b.style.getPropertyValue(p)) b.style.removeProperty(p);
          });
          b.querySelectorAll("p, span, div").forEach(function (n) {
            ["background", "background-color", "color", "-webkit-text-fill-color"].forEach(function (p) {
              if (n.style.getPropertyValue(p)) n.style.removeProperty(p);
            });
          });
        });
        doc.querySelectorAll('button[role="radio"]').forEach(function (b) {
          var tid = b.getAttribute("data-testid") || "";
          var variant = b.getAttribute("data-variant") || "";
          var kind = b.getAttribute("kind") || "";
          if (tid.indexOf("segmented_control") >= 0 || tid.indexOf("pills") >= 0) return;
          if (variant === "segmented_control" || variant === "pills") return;
          if (kind.indexOf("segmented_control") === 0 || kind.indexOf("pills") === 0) return;
          if (b.closest && b.closest("[data-testid='stButtonGroup'], [data-testid='stSegmentedControl'], [data-baseweb='button-group']")) return;
          var on = b.getAttribute("aria-pressed") === "true"
            || b.getAttribute("aria-checked") === "true"
            || b.getAttribute("aria-selected") === "true";
          setImp(b, "background", on ? "#C6A15B" : "#F6F1E7");
          setImp(b, "background-color", on ? "#C6A15B" : "#F6F1E7");
          setImp(b, "color", on ? "#1C1915" : "#5C3A1A");
          setImp(b, "-webkit-text-fill-color", on ? "#1C1915" : "#5C3A1A");
          setImp(b, "box-shadow", "none");
          b.querySelectorAll("p, span, div").forEach(function (n) {
            setImp(n, "color", on ? "#1C1915" : "#5C3A1A");
            setImp(n, "-webkit-text-fill-color", on ? "#1C1915" : "#5C3A1A");
            setImp(n, "background", "transparent");
            setImp(n, "background-color", "transparent");
          });
        });
        doc.querySelectorAll('[data-baseweb="button-group"]').forEach(function (g) {
          setImp(g, "background", "#F6F1E7");
          setImp(g, "background-color", "#F6F1E7");
        });
        doc.querySelectorAll('[data-baseweb="calendar"], [data-baseweb="datepicker"], [data-testid="stDateInput"] input, [data-testid="stDateInput"] div, [data-testid="stTooltipContent"], [data-testid="stPopoverBody"], [role="tooltip"]').forEach(function (el) {
          setImp(el, "background", "#FFFCF6");
          setImp(el, "background-color", "#FFFCF6");
          setImp(el, "color", "#2C2416");
        });
        doc.querySelectorAll('[data-testid="stDateInput"] svg, [data-testid="stDateInput"] svg path').forEach(function (el) {
          setImp(el, "fill", "#5C3A1A");
          setImp(el, "color", "#5C3A1A");
          setImp(el, "opacity", "1");
        });
        var view = doc.defaultView || root;
        doc.querySelectorAll('[data-testid="stRadio"] label, label[data-testid="stRadioOption"]').forEach(function (lab) {
          var input = lab.querySelector("input");
          if (input && input.checked) return;
          lab.querySelectorAll("div").forEach(function (el) {
            if (el.getAttribute("data-mw-ring") === "1") return;
            var cs;
            try { cs = view.getComputedStyle(el); } catch (e) { return; }
            var w = parseFloat(cs.width), h = parseFloat(cs.height);
            if (!(w >= 10 && w <= 26 && h >= 10 && h <= 26)) return;
            var br = parseFloat(cs.borderRadius) || 0;
            if (br < 6 && (cs.borderRadius || "").indexOf("%") < 0) return;
            setImp(el, "background", "#FFFCF6");
            setImp(el, "background-color", "#FFFCF6");
            setImp(el, "border", "3px solid #1A1208");
            setImp(el, "box-shadow", "inset 0 0 0 1px #1A1208");
            setImp(el, "opacity", "1");
            el.setAttribute("data-mw-ring", "1");
          });
        });
        var view = doc.defaultView || root;
        function navy(bg) {
          var m = /rgba?\((\d+),\s*(\d+),\s*(\d+)/.exec(bg || "");
          if (!m) return false;
          var r = +m[1], g = +m[2], b = +m[3];
          return r < 55 && g < 80 && b < 130 && b >= r && (r + g + b) < 200;
        }
        function isNavyBg(bg) {
          var m = /rgba?\((\d+),\s*(\d+),\s*(\d+)/.exec(bg || "");
          if (!m) return false;
          var r = +m[1], g = +m[2], b = +m[3];
          return b > r + 6 && b >= g && b < 150 && r < 55 && g < 95 && (r + g + b) < 240;
        }
        function isPaleInk(c) {
          var m = /rgba?\((\d+),\s*(\d+),\s*(\d+)/.exec(c || "");
          if (!m) return false;
          var r = +m[1], g = +m[2], b = +m[3];
          if (g > r + 25 && g > 130 && b < g) return false;
          if (r > g + 35 && r > 120 && b < 100) return false;
          if (r > 190 && g > 70 && g < 170 && b < 90) return false;
          return r > 130 && g > 130 && b > 130 && (r + g + b) > 430;
        }
        doc.querySelectorAll("[style]").forEach(function (el) {
          if (el.closest && el.closest(".js-plotly-plot, [data-testid='stPlotlyChart'], [data-testid='stSlider'], [data-testid='stSelectSlider'], [data-baseweb='slider'], button[data-testid^='stBaseButton-segmented'], button[kind^='segmented_control'], button[data-variant='segmented_control'], button[data-variant='pills'], [data-testid='stButtonGroup'], [data-testid='stSegmentedControl']")) return;
          var cs;
          try { cs = view.getComputedStyle(el); } catch (e) { return; }
          ["Top", "Right", "Bottom", "Left"].forEach(function (side) {
            if (isNavyBg(cs["border" + side + "Color"])) {
              setImp(el, "border-" + side.toLowerCase() + "-color", "#E3D5BE");
            }
          });
          if (isNavyBg(cs.outlineColor)) setImp(el, "outline-color", "#E3D5BE");
          if (isNavyBg(cs.backgroundColor)) {
            var h = parseFloat(cs.height) || 0;
            var fill = (h > 0 && h <= 14) ? "#E7DCC8" : "#FFFCF6";
            setImp(el, "background", fill);
            setImp(el, "background-color", fill);
          }
          if (isPaleInk(cs.color) && !(el.classList && (el.classList.contains("mw-good") || el.classList.contains("mw-mid") || el.classList.contains("mw-bad") || el.classList.contains("mw-gold")))) {
            setImp(el, "color", "#2C2416");
            setImp(el, "-webkit-text-fill-color", "#2C2416");
          }
        });
        doc.querySelectorAll('[data-testid="stFileUploader"] section, [data-testid="stFileUploaderDropzone"]').forEach(function (el) {
          setImp(el, "background", "#FFFCF6");
          setImp(el, "background-color", "#FFFCF6");
          setImp(el, "color", "#5C3A1A");
          setImp(el, "border", "1px dashed #C6A15B");
        });
        doc.querySelectorAll('[data-testid="stFileUploader"] section span, [data-testid="stFileUploader"] section small, [data-testid="stFileUploader"] section p, [data-testid="stFileUploader"] section div').forEach(function (el) {
          if (el.closest && el.closest("button")) return;
          setImp(el, "color", "#5C3A1A");
          setImp(el, "-webkit-text-fill-color", "#5C3A1A");
          setImp(el, "background", "transparent");
          setImp(el, "background-color", "transparent");
        });
        doc.querySelectorAll('[data-testid="stFileUploader"] button').forEach(function (el) {
          setImp(el, "background", "#C6A15B");
          setImp(el, "background-color", "#C6A15B");
          setImp(el, "color", "#1C1915");
          setImp(el, "-webkit-text-fill-color", "#1C1915");
          setImp(el, "border", "1px solid #8C6A32");
          setImp(el, "box-shadow", "none");
          el.querySelectorAll("span, p, div").forEach(function (n) {
            setImp(n, "color", "#1C1915");
            setImp(n, "-webkit-text-fill-color", "#1C1915");
            setImp(n, "background", "transparent");
            setImp(n, "background-color", "transparent");
          });
        });
        doc.querySelectorAll('[data-baseweb="popover"], [data-baseweb="menu"], [role="listbox"], .st-key-lk_hits_box').forEach(function (el) {
          setImp(el, "background", "#FFFCF6");
          setImp(el, "background-color", "#FFFCF6");
          setImp(el, "color", "#5C3A1A");
          setImp(el, "border-color", "#C6A15B");
          setImp(el, "outline-color", "#C6A15B");
        });
        doc.querySelectorAll('[data-testid="stSelectbox"] [data-baseweb="select"], [data-testid="stSelectbox"] [data-baseweb="select"] div, [data-testid="stMultiSelect"] [data-baseweb="select"], [data-testid="stMultiSelect"] [data-baseweb="select"] > div, [data-testid="stMultiSelect"] [data-baseweb="select"] > div > div').forEach(function (el) {
          if (el.closest && el.closest("[data-baseweb='tag']")) return;
          setImp(el, "background", "#FFFCF6");
          setImp(el, "background-color", "#FFFCF6");
          setImp(el, "color", "#1A1208");
          setImp(el, "-webkit-text-fill-color", "#1A1208");
          setImp(el, "opacity", "1");
        });
        doc.querySelectorAll('[data-testid="stSelectbox"] span, [data-testid="stSelectbox"] p, [data-baseweb="select"] span, [data-baseweb="select"] p, [role="option"], [role="option"] div, [role="option"] span, [data-testid="stRadio"] label, [data-testid="stRadio"] p, [data-testid="stRadio"] span, label[data-testid="stRadioOption"], label[data-testid="stRadioOption"] p').forEach(function (el) {
          if (el.closest && el.closest("[data-baseweb='tag']")) return;
          setImp(el, "color", "#1A1208");
          setImp(el, "-webkit-text-fill-color", "#1A1208");
          setImp(el, "opacity", "1");
        });
        doc.querySelectorAll('[data-testid="stTooltipContent"], [data-testid="stPopoverBody"], [role="tooltip"], [data-baseweb="tooltip"]').forEach(function (el) {
          setImp(el, "background", "#FFFCF6");
          setImp(el, "background-color", "#FFFCF6");
          setImp(el, "color", "#2C2416");
          el.querySelectorAll("*").forEach(function (n) {
            setImp(n, "background", "#FFFCF6");
            setImp(n, "background-color", "#FFFCF6");
            setImp(n, "color", "#2C2416");
            setImp(n, "-webkit-text-fill-color", "#2C2416");
          });
        });
        doc.querySelectorAll('[data-testid="stAlert"], [data-testid="stNotification"], [data-testid="stStatusWidget"], [data-testid="stSpinner"], [data-testid="stToast"], [data-testid="stToast"] > div').forEach(function (el) {
          setImp(el, "background", "#F3EBDD");
          setImp(el, "background-color", "#F3EBDD");
          setImp(el, "color", "#1A1208");
          setImp(el, "border-color", "#8C6A32");
        });
        doc.querySelectorAll('[data-testid="stToast"] div, [data-testid="stToast"] span, [data-testid="stToast"] p').forEach(function (el) {
          setImp(el, "color", "#1A1208");
          setImp(el, "-webkit-text-fill-color", "#1A1208");
          setImp(el, "background", "transparent");
          setImp(el, "background-color", "transparent");
        });
        doc.querySelectorAll('[data-baseweb="calendar"] [aria-selected="true"], [role="gridcell"][aria-selected="true"]').forEach(function (el) {
          setImp(el, "background", "#C6A15B");
          setImp(el, "background-color", "#C6A15B");
          setImp(el, "color", "#1A1208");
          setImp(el, "border", "2px solid #1A1208");
          setImp(el, "box-shadow", "inset 0 0 0 2px #1A1208");
        });
        doc.querySelectorAll('[data-testid="stExpander"] details, [data-testid="stExpander"] summary, [data-testid="stExpanderDetails"]').forEach(function (el) {
          setImp(el, "background", "#FFFCF6");
          setImp(el, "background-color", "#FFFCF6");
          setImp(el, "color", "#1A1208");
          setImp(el, "-webkit-text-fill-color", "#1A1208");
        });
        doc.querySelectorAll('[data-testid="stMetricDelta"]').forEach(function (el) {
          var c = "";
          try { c = view.getComputedStyle(el).color || ""; } catch (e) { c = ""; }
          var m = /rgba?\((\d+),\s*(\d+),\s*(\d+)/.exec(c);
          var bg = "#F3EBDD";
          if (m) {
            var rr = +m[1], gg = +m[2], bb = +m[3];
            if (gg > rr + 20 && gg >= bb) bg = "#E5F6EC";
            else if (rr > gg + 20 && rr >= bb) bg = "#F8E8EA";
          }
          setImp(el, "background", bg);
          setImp(el, "background-color", bg);
        });
      }
      function clearMoneyPaint() {
        doc.querySelectorAll("[data-mw-green]").forEach(function (el) {
          ["background", "background-color", "background-image", "border-color", "box-shadow"].forEach(function (p) {
            el.style.removeProperty(p);
          });
          el.removeAttribute("data-mw-green");
        });
      }
      if (!money) clearMoneyPaint();
      if (money) {
        doc.querySelectorAll('[data-testid="stRadio"] label, label[data-testid="stRadioOption"]').forEach(function (lab) {
          var input = lab.querySelector("input");
          if (!input || !input.checked) return;
          var dot = lab.querySelector(":scope > div > div:first-child") || lab.firstElementChild;
          if (!dot) return;
          setImp(dot, "background", GREEN);
          setImp(dot, "background-color", GREEN);
          setImp(dot, "border-color", "#2E7D4F");
          dot.setAttribute("data-mw-green", "1");
        });
        doc.querySelectorAll('[data-testid="stSlider"] [role="slider"], [data-testid="stSlider"] div:has(> [data-testid="stSliderThumbValue"]), [data-baseweb="slider"] [role="slider"]').forEach(function (el) {
          setImp(el, "background", GREEN);
          setImp(el, "background-color", GREEN);
          setImp(el, "border-color", "#2E7D4F");
          el.setAttribute("data-mw-green", "1");
        });
        doc.querySelectorAll('[data-testid="stSliderThumbValue"], [data-testid="stSlider"] [role="slider"] > div, [data-testid="stSliderTickBar"]').forEach(function (el) {
          setImp(el, "background", "transparent");
          setImp(el, "background-color", "transparent");
          setImp(el, "box-shadow", "none");
          el.setAttribute("data-mw-green", "1");
        });
        doc.querySelectorAll('[data-testid="stMultiSelect"] [data-baseweb="tag"], [data-testid="stMultiSelectTagsContainer"] > span > span').forEach(function (el) {
          setImp(el, "background", GREEN);
          setImp(el, "background-color", GREEN);
          setImp(el, "border-color", "#2E7D4F");
          el.setAttribute("data-mw-green", "1");
        });
      }
      try { clearMenuInline(); } catch (e) {}
    } finally {
      painting = false;
      if (root.__mwPaintAgain) {
        root.__mwPaintAgain = false;
        paint();
      }
    }
  }
  root.__mwPaint = paint;
  paint();
  if (!root.__mwTrackObs && root.MutationObserver) {
    root.__mwTrackObs = new root.MutationObserver(function (recs) {
      var onlyChart = true;
      for (var i = 0; i < recs.length; i++) {
        var n = recs[i].target;
        if (n && n.getAttribute && n.getAttribute("data-mw-track") === "1") continue;
        if (!n || !n.closest || !n.closest(".js-plotly-plot, [data-testid='stPlotlyChart']")) {
          onlyChart = false;
          break;
        }
      }
      if (onlyChart) return;
      if (root.__mwPaintQueued) return;
      root.__mwPaintQueued = true;
      root.requestAnimationFrame(function () {
        root.__mwPaintQueued = false;
        if (root.__mwPaint) root.__mwPaint();
      });
    });
    root.__mwTrackObs.observe(doc.documentElement, {
      subtree: true, childList: true, attributes: true,
      attributeFilter: ["data-selected", "aria-checked", "aria-pressed", "aria-selected", "data-look"]
    });
  }
  root.__mwSliderTick = tickSliders;
  if (!root.__mwSliderHook) {
    root.__mwSliderHook = true;
    var bumpSliders = function () {
      try { if (root.__mwSliderTick) root.__mwSliderTick(); } catch (e) {}
    };
    doc.addEventListener("input", bumpSliders, true);
    doc.addEventListener("pointerup", bumpSliders, true);
    doc.addEventListener("keyup", bumpSliders, true);
  }
})();
</script>""",
        height=0,
    )
