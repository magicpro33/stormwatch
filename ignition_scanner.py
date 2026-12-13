"""
IGNITION - Momentum Ignition Scanner
====================================
Detects the earliest minutes of a momentum move by combining:

  IGNITION signals (live, intraday):
    - Relative volume vs 20-day pace (RVOL)
    - Bar-level volume surge (last 3 bars vs session average)
    - Price velocity and acceleration (1-minute bars)
    - VWAP reclaim / cross
    - High-of-day breakout
    - RSI(14) thrust on 5-minute bars
    - MACD bullish cross on 5-minute bars

  FUEL signals (daily, "is this stock primed to move"):
    - Short percent of float (squeeze fuel)
    - Insider net buying, last 90 days
    - Fresh news flow with keyword sentiment
    - Float size (small float = explosive)
    - Distance to 52-week high

Each ticker gets an Ignition Score (0-100). When live confirmation
conditions all fire at once, the ticker is flagged IGNITING and logged
to the alert feed with a timestamp.

Run:  streamlit run ignition_scanner.py
Data: nightly dump first, then Alpaca API keys, then yfinance.
"""

import time
import warnings
import random
import math
import re
import gzip
import json
import decimal
import threading
import os

# ── CRITICAL: disable curl_cffi BEFORE yfinance is imported ──────────
# curl_cffi 0.15.0 (yfinance's default HTTP backend) has documented
# segfault-class bugs (memory corruption in Curl.reset(), upstream
# issue #677) that crashed this app repeatedly in production — killing
# the interpreter with no Python traceback. Serializing access (v3.7),
# removing deprecated APIs (v3.8), and even pinning every yfinance call
# to a single dedicated thread (v3.9) did not stop the crashes, proving
# the fault is inside the C extension itself, not our threading.
#
# yfinance provides an official escape hatch: this env var makes it use
# plain `requests` and never import curl_cffi at all. Trade-off: no
# browser TLS impersonation, so Yahoo may rate-limit more aggressively —
# but a 429 is a catchable Python exception our data_issues reporting
# already handles; a segfault kills the whole app. Alpaca remains the
# primary intraday source and the nightly dump + seed cache backstop
# fundamentals, so degraded yfinance access is survivable by design.
# This MUST run before `import yfinance` (checked at module import).
os.environ["YF_DISABLE_CURL_CFFI"] = "1"

# Belt-and-suspenders: yfinance also has secondary, env-var-unaware
# `from curl_cffi...` imports (e.g. session type-checking helpers) that
# are guarded only by `except ImportError`. Poisoning the sys.modules
# entry makes ANY `import curl_cffi` anywhere in this process raise
# ImportError, so those guarded imports skip cleanly and the crashing
# C extension can never be loaded by any code path at all.
import sys as _sys
_sys.modules["curl_cffi"] = None

from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor, as_completed

try:
    from mw_yf import yf_call as _yf
except ImportError:
    _YF_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="yfinance-io")

    def _yf(fn, *args, **kwargs):
        return _YF_EXECUTOR.submit(fn, *args, **kwargs).result()

import numpy as np
import pandas as pd
import requests
import streamlit as st
import yfinance as yf

# ----------------------------------------------------------------------------
# Page config and theme
# ----------------------------------------------------------------------------
if __name__ == "__main__":
    st.set_page_config(
        page_title="IGNITION - Momentum Scanner",
        layout="wide",
        initial_sidebar_state="expanded",
    )

CUSTOM_CSS = """
<style>
/* =====================================================================
   AI UPSCALE BRAND THEME
   Fonts  : Rajdhani (headings) + Plus Jakarta Sans (body) + Space Mono (data)
   Palette:
     --bg-deep   #07111f   deepest background (page)
     --bg-card   #0d1e33   card / row surfaces
     --bg-mid    #122540   borders / dividers
     --bg-hover  #1a3050   hover / selection
     --amber     #f5a623   primary accent (amber)
     --amber-dim #c47d0e   dimmed amber
     --amber-glow rgba(245,166,35,0.35)
     --text-hi   #e8f0fa   high-contrast text
     --text-mid  #8baac8   medium text / labels
     --text-lo   #4a6a8a   low / placeholder text
     --green     #3ddc84   ignition positive
     --red       #e05555   alert / reversal
     --teal      #29b6c8   secondary accent
     --navy-lt   #1e3a5f   light navy highlight
===================================================================== */
@import url('https://fonts.googleapis.com/css2?family=Rajdhani:wght@500;600;700&family=Plus+Jakarta+Sans:wght@400;500;700&family=Space+Mono:wght@400;700&display=swap');

html, body, [class*="css"]  { font-family: 'Plus Jakarta Sans', sans-serif; }
.stApp                       { background: #07111f; }

h1, h2, h3 { font-family: 'Rajdhani', sans-serif !important;
             letter-spacing: 0.8px; color: #ffffff; }

.metric-mono, .stDataFrame, code { font-family: 'Space Mono', monospace !important; }

/* ── Streamlit widget overrides ───────────────────────────────────── */
.stTabs [data-baseweb="tab-list"] {
    background: #07111f; border-radius: 10px; gap: 4px;
    padding: 4px; border: 1px solid #1e3a5f; }
.stTabs [data-baseweb="tab"] {
    color: #7a9ab8; font-family: 'Rajdhani', sans-serif;
    font-weight: 700; font-size: 15px; letter-spacing: 1px;
    text-transform: uppercase; border-radius: 8px;
    padding: 8px 20px; border: 1px solid transparent;
    transition: all 0.15s; }
.stTabs [data-baseweb="tab"]:hover {
    color: #f5a623; background: #0d1e33; border-color: #1e3a5f; }
.stTabs [aria-selected="true"] {
    color: #f5a623 !important; background: #0d1e33 !important;
    border: 1px solid #f5a623 !important;
    box-shadow: 0 0 10px rgba(245,166,35,0.2); }
.stTabs [data-baseweb="tab"]:focus,
.stTabs [data-baseweb="tab"]:focus-visible {
    outline: none !important; }
.stTabs [data-baseweb="tab-highlight"],
.stTabs [data-baseweb="tab-border"] {
    display: none !important; }
.stTabs [data-baseweb="tab-panel"] { background: transparent; }

/* ── IGNITING banner ─────────────────────────────────────────────── */
.ignite-banner {
    background: linear-gradient(90deg, #1a1000, #261800);
    border: 1px solid #f5a623;
    border-radius: 10px;
    padding: 14px 18px;
    margin-bottom: 10px;
    font-family: 'Space Mono', monospace;
    color: #f5c96a;
    animation: amber-pulse 1.6s infinite;
}
@keyframes amber-pulse {
    0%   { box-shadow: 0 0 0 0 rgba(245,166,35,0.45); }
    70%  { box-shadow: 0 0 0 12px rgba(245,166,35,0); }
    100% { box-shadow: 0 0 0 0 rgba(245,166,35,0); }
}

/* ── GAP REVERSAL banner ─────────────────────────────────────────── */
.ignite-banner.rev {
    background: linear-gradient(90deg, #0e1a2a, #152030);
    border-color: #29b6c8;
    color: #7dd8e4;
    animation: none;
}
.crow.rev  { border-color: #29b6c8; }
.cflag.rev { color: #29b6c8; border-color: #29b6c8; }

/* ── Alert feed rows ─────────────────────────────────────────────── */
.alert-row {
    font-family: 'Space Mono', monospace;
    font-size: 13px;
    color: #ffffff;
    padding: 6px 10px;
    border-left: 3px solid #f5a623;
    background: #0d1e33;
    margin-bottom: 4px;
    border-radius: 4px;
}

/* ── Plain info pills ────────────────────────────────────────────── */
.fuel-tag {
    display: inline-block;
    font-family: 'Space Mono', monospace;
    font-size: 11px;
    padding: 2px 8px;
    border-radius: 4px;
    margin-right: 6px;
    background: #0d1e33;
    border: 1px solid #1e3a5f;
    color: #b0c8e8;
}
.fuel-tag a       { color: inherit; text-decoration: none; }
.fuel-tag a:hover { text-decoration: underline; opacity: 0.85; }

/* ── Catalyst tag color classes (navy-amber palette) ─────────────── */
.ct-earnings     { background:#0d2215; border-color:#1e6b35; color:#3fbf7f; }
.ct-fda          { background:#150d22; border-color:#6b35a0; color:#c07ae0; }
.ct-buyout       { background:#211800; border-color:#c47d0e; color:#f5c040; }
.ct-legal        { background:#220d0d; border-color:#a03535; color:#9E1B2F; }
.ct-partnership  { background:#07111f; border-color:#1e6a8a; color:#29b6c8; }
.ct-squeeze      { background:#1f1200; border-color:#c47d0e; color:#f5a623; }
.ct-breakout     { background:#071a10; border-color:#1a8040; color:#3ddc84; }
.ct-geopolitical { background:#0d1020; border-color:#3a5090; color:#7090d0; }
.ct-rate         { background:#1a1500; border-color:#907020; color:#d0b040; }
.ct-bimodal      { background:#221800; border-color:#f5a623; color:#f5a623; }
.ct-earn-growth  { background:#071a10; border-color:#1e8a3a; color:#3fbf7f; }
.ct-dtc          { background:#0a1828; border-color:#1e4a7a; color:#5090d0; }

/* ── DTC fuel gauge pill ──────────────────────────────────────────── */
.dtc-gauge {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    font-family: 'Space Mono', monospace;
    font-size: 11px;
    padding: 2px 8px 2px 7px;
    border-radius: 4px;
    margin-right: 6px;
    background: #0a1828;
    border: 1px solid #1e4a7a;
    color: #b0c8e8;
    vertical-align: middle;
}
.dtc-gauge a { color: inherit; text-decoration: none; display: inline-flex; align-items: center; gap: 5px; }
.dtc-gauge a:hover { opacity: 0.85; }
.dtc-bar-track {
    display: inline-block;
    width: 36px; height: 5px;
    background: #122540;
    border-radius: 3px;
    overflow: hidden;
    vertical-align: middle;
}
.dtc-bar-fill {
    display: block;
    height: 100%;
    border-radius: 3px;
    transition: width 0.3s;
}

/* ── Card icon indicators ─────────────────────────────────────────── */
.cicon { flex-shrink:0; display:flex; align-items:center; justify-content:center; }
.cicon svg { display:block; }
/* ── Stat grid cards (Option 2) ──────────────────────────────────── */
.crow {
    background: #0d1e33;
    border: 1px solid #1e3a5f;
    border-radius: 10px;
    padding: 11px 13px 12px 13px;
    margin-bottom: 8px;
}
.crow.hot { border-color: #f5a623;
            box-shadow: 0 0 10px rgba(245,166,35,0.15); }
.crow.rev { border-color: #29b6c8; }
.chead {
    display: flex;
    align-items: center;
    justify-content: space-between;
    margin-bottom: 6px;
}
.ctick  { font-size: 18px; font-weight: 700; color: #ffffff;
          letter-spacing: 0.3px; font-family: 'Rajdhani', sans-serif; }
.cflag  { font-size: 10px; color: #f5a623; border: 1px solid #f5a623;
          border-radius: 4px; padding: 1px 6px;
          margin-left: 8px; vertical-align: middle;
          font-family: 'Space Mono', monospace; }
.cflag.rev { color: #29b6c8; border-color: #29b6c8; }
.cbar   { height: 6px; background: #122540; border-radius: 3px;
          margin: 0 0 9px 0; overflow: hidden; }
.cfill  { height: 100%; border-radius: 3px; }
.cgrid  { display: grid; grid-template-columns: 1fr 1fr; gap: 6px;
          margin-bottom: 8px; }
.ctile  { background: #07111f; border-radius: 6px; padding: 7px 9px; }
.ctile-lbl { font-family: 'Space Mono', monospace; font-size: 10px;
             letter-spacing: .6px; text-transform: uppercase;
             color: #7a9ab8; margin-bottom: 3px; }
.ctile-val { font-family: 'Space Mono', monospace; font-size: 13px;
             font-weight: 700; color: #ffffff; line-height: 1.2; }
.ctile-sub { font-family: 'Space Mono', monospace; font-size: 11px;
             margin-top: 1px; }
.ref-table { width: 100%; border-collapse: collapse; font-size: 13.5px;
             font-family: 'Plus Jakarta Sans', sans-serif; }
.ref-table td  { padding: 8px 10px; border-bottom: 1px solid #122540;
                 color: #ffffff; vertical-align: top; line-height: 1.5; }
.ref-table .grp td { padding-top: 20px; padding-bottom: 6px;
                     font-family: 'Rajdhani', sans-serif; font-weight: 700;
                     font-size: 14px; letter-spacing: 0.8px;
                     border-bottom: 1px solid #1e3a5f; text-transform: uppercase; }
.ref-table .trm { font-family: 'Space Mono', monospace; font-weight: 700;
                  white-space: nowrap; color: #ffffff; width: 120px; }
.ref-table .lvl { font-family: 'Space Mono', monospace; color: #7a9ab8;
                  font-size: 12px; white-space: nowrap; width: 170px; }
.ref-table .mng { color: #b0c8e8; }

/* ── Card sub-elements ───────────────────────────────────────────── */
.cline  { display: flex; align-items: baseline;
          justify-content: space-between;
          font-family: 'Space Mono', monospace; }
.ctick  { font-size: 17px; font-weight: 700; color: #ffffff;
          letter-spacing: 0.5px; font-family: 'Rajdhani', sans-serif; }
.cflag  { font-size: 10px; color: #f5a623; border: 1px solid #f5a623;
          border-radius: 4px; padding: 1px 6px;
          margin-left: 8px; vertical-align: middle;
          font-family: 'Space Mono', monospace; }
.cscore { font-size: 20px; font-weight: 700;
          font-family: 'Rajdhani', sans-serif; }
.cbar   { height: 5px; background: #122540; border-radius: 3px;
          margin: 6px 0 5px 0; overflow: hidden; }
.cfill  { height: 100%; border-radius: 3px; }
.csub   { font-family: 'Space Mono', monospace; font-size: 11.5px;
          color: #7a9ab8; display: flex; justify-content: space-between;
          flex-wrap: wrap; gap: 4px; }
/* ── Sidebar brand header ────────────────────────────────────────── */
[data-testid="stSidebar"] { background: #07111f; border-right: 1px solid #1e3a5f; }
[data-testid="stSidebar"] .stMarkdown p { color: #b0c8e8; font-size: 13px; }
[data-testid="stSidebar"] label { color: #ffffff !important;
    font-family: 'Plus Jakarta Sans', sans-serif !important; font-size: 13px; }
[data-testid="stSidebar"] .stSlider span { color: #b0c8e8 !important; }
[data-testid="stSidebar"] .stRadio div[role="radiogroup"] label { color: #ffffff !important; }
[data-testid="stSidebar"] .stSelectbox label { color: #ffffff !important; }
[data-testid="stSidebar"] .stTextArea label { color: #ffffff !important; }
[data-testid="stSidebar"] .stNumberInput label { color: #ffffff !important; }
[data-testid="stSidebar"] .stToggle label { color: #ffffff !important; }
[data-testid="stSidebar"] [data-testid="stMarkdownContainer"] hr {
    border-color: #1e3a5f; margin: 10px 0; }
.sidebar-section {
    font-family: 'Rajdhani', sans-serif;
    font-weight: 700;
    font-size: 11px;
    letter-spacing: 1.2px;
    text-transform: uppercase;
    color: #7a9ab8;
    margin: 14px 0 6px 0;
    padding-bottom: 4px;
    border-bottom: 1px solid #1e3a5f;
}
/* ── Streamlit caption color override ───────────────────────────── */
.stCaption, [data-testid="stCaptionContainer"] { color: #4a6a8a !important; }
/* ── Progress bar: amber fill on dark track, matches slider accent ──
   Confirmed against Streamlit's own source (frontend/lib/src/components/
   shared/ProgressBar): the track is data-testid="stProgressBarTrack" and
   the fill is its one plain child div (no data-baseweb attribute exists
   on this Streamlit version at all — that was a stale selector from an
   older BaseWeb-based build and never matched anything here). A previous
   wildcard attempt painted the track AND the fill the same amber, which
   looked like one solid block with no visible motion — this targets each
   piece by its real testid instead. */
[data-testid="stProgress"] [data-testid="stProgressBarTrack"] {
    background-color: #122540 !important;
    border: 1px solid #1e3a5f !important;
    border-radius: 6px !important;
    height: 12px !important;
    overflow: hidden !important;
}
[data-testid="stProgress"] [data-testid="stProgressBarTrack"] > div {
    background-color: #f5a623 !important;
    background-image: none !important;
}
/* ── Button brand style ──────────────────────────────────────────── */
.stButton button {
    background: #0d1e33; border: 1px solid #1e3a5f; color: #b0c8e8;
    font-family: 'Plus Jakarta Sans', sans-serif;
    border-radius: 6px; transition: all 0.2s;
}
.stButton button:hover { border-color: #f5a623; color: #f5a623; }
/* ── Success / info / error boxes ────────────────────────────────── */
.stSuccess { background: #071a10 !important; border-color: #3ddc84 !important;
             color: #3ddc84 !important; }
.stInfo    { background: #07111f !important; border-color: #1e3a5f !important;
             color: #b0c8e8 !important; }
.stError   { background: #220d0d !important; border-color: #ff3333 !important;
             color: #ff3333 !important; }
/* ── Selectbox / text area backgrounds ───────────────────────────── */
[data-testid="stSelectbox"] > div,
[data-testid="stTextArea"] textarea {
    background: #0d1e33 !important; border-color: #1e3a5f !important;
    color: #ffffff !important;
}
</style>
"""

# ----------------------------------------------------------------------------
# Universe presets
# ----------------------------------------------------------------------------
PRESETS = {
    "Precious Metals / Mining": (
        "HL,AG,FSM,EXK,CDE,FCX,HBM,TECK,RIO,BHP,"
        "SCCO,ALB,GLDG,LAC,TMQ,NISTF,CGAU,CRML,AA,"
        "CENX,XME,COPX,SLVR,SILJ,PSLV,GORO,NVA,USAR,CMP,MP"
    ),
    "Energy / Oil / Gas / Uranium": (
        "CCJ,UROY,EU,LEU,NNE,SMR,OKLO,TXNM,GEV,CEG,"
        "NEE,XE,LNG,XOM,CVX,OXY,EQT,DVN,VLO,SHEL,"
        "BP,DTM,CNQ,AROC,FCG,XLE,XLU,UUUU,UUUG,SMUP"
    ),
    "Defense / Aerospace / Space": (
        "NOC,LMT,RTX,AVAV,ASTS,RKLB,RDW,LASR,SKYT,"
        "MOG.A,PKE,LPTH,LHX,GD,HII,ATRO,MRCY,VSAT,"
        "SPCX,BBAI,BKSY,PLTR,SYM,TER,HEI"
    ),
    "Semiconductors / Technology": (
        "AMD,MU,TSM,TSEM,INTC,SWKS,QRVO,SNXX,"
        "TTMI,VICR,SMH,SOXX,XSD,IGV,AMZN,MSFT,"
        "GOOGL,GOOG,NOW,ORCL,DT,TENB,CVLT,EXFY,"
        "INFQ,BOTZ,MAGS,ARKK,FTXR,TCAI"
    ),
    "Quantum / AI / Biotech": (
        "IONQ,QBTS,RGTI,QMCO,BBAI,CMPS,BMEA,ADPT,"
        "TXG,CTKB,BETA,MARA,IBIT,DTCR,ASTS,RDW,"
        "LPTH,SKYT,LASR,SMR,NNE,OKLO,XE,STNG,SEA"
    ),
    "Industrials / Infrastructure": (
        "PWR,MTZ,AGX,POWL,STRL,MWA,MLI,TEX,HLIO,NPO,"
        "GTES,KAI,FELE,CSW,AIT,SXI,MIDD,TRS,SNX,TX,"
        "VICR,XTN,XLI,NEWT,KFRC,OXM,EPC,DBI,GIS,KMB"
    ),
    "Income / Dividends / ETFs": (
        "T,VZ,MO,PM,BTI,ENB,ET,EPD,GLAD,AGD,"
        "OTF,FSK,ITUB,OCCI,LTC,O,MAIN,ARCC,NLY,AGNC,"
        "BWET,STNG,DTCR,SEA,TX,STNG,OXLC,PFLT,CSWC,GAIN,HTGC"
    ),
    "Critical Minerals / Materials": (
        "ALB,LAC,TMQ,MP,CRML,USAR,CMP,CGAU,AA,CENX,"
        "SCCO,FCX,TECK,RIO,BHP,XME,COPX,TMC,FLKR,EWY,"
        "TX,NVA,GORO,UUUU,EU,LEU,NNE,CCJ,UROY,CRMX"
    ),
}

# ETFs excluded from All Presets scan — funds don't have ignition signals
# (no insider buying, no earnings catalyst, no squeeze) and slow the scan.
# Individual stocks only for All Presets mode.
ALL_PRESETS_ETF_EXCLUDE = {
    "ARKK","MAGS","SPY","IWM","XLF","XLI","XLU","XLY","XLE","XME",
    "SOXX","SMH","IGV","BOTZ","DTCR","FTXR","XSD","XTN","COPX","SILJ",
    "SLVR","PSLV","JEPI","QYLD","SPHD","SRET","DIV","KBWD","PGX",
    "VTI","VOO","VUG","VEU","VT","VXUS","VTIAX","VTSAX","VTWAX","VFIAX",
    "VIGAX","ITA","XAR","KDEF","SPCX","EWY","FLKR","IBIT","FCG",
    "BWET","SEA","TCAI","AIPO","SMUP","UUUG","CRMX",
}

POSITIVE_WORDS = [
    "beat", "beats", "surge", "record", "upgrade", "upgraded", "raises",
    "contract", "award", "awarded", "partnership", "approval", "approved",
    "buyback", "acquisition", "acquire", "breakthrough", "expands", "wins",
    "guidance raised", "outperform", "buy rating", "patent", "milestone",
    "merger", "takeover", "deal", "agreement", "selected", "chosen",
    "fda approved", "cleared", "accelerated approval", "positive results",
    "positive data", "phase 3", "exceeded", "top-line", "revenue growth",
]
NEGATIVE_WORDS = [
    "miss", "misses", "downgrade", "downgraded", "cuts", "offering",
    "dilution", "lawsuit", "investigation", "recall", "halts", "delay",
    "bankruptcy", "warning", "sell rating", "underperform", "resigns",
    "rejected", "fda rejection", "clinical hold", "adverse", "fraud",
    "subpoena", "default", "going concern", "lowered guidance",
]

# Catalyst keyword buckets — each maps to a catalyst type for tagging
CATALYST_KEYWORDS = {
    "earnings":    ["earnings", "eps", "revenue beat", "quarterly results",
                    "q1", "q2", "q3", "q4", "fiscal", "guidance", "outlook",
                    "profit", "loss", "surprise"],
    "fda":         ["fda", "food and drug", "pdufa", "nda", "bla", "inda",
                    "clinical trial", "phase 1", "phase 2", "phase 3",
                    "approval", "approved", "clearance", "510k", "drug",
                    "biologics", "clinical hold"],
    "legal":       ["lawsuit", "settlement", "verdict", "litigation",
                    "court", "ruling", "judgment", "class action", "sued",
                    "damages", "injunction", "doj", "sec investigation",
                    "subpoena", "antitrust"],
    "buyout":      ["acquisition", "acquire", "merger", "takeover", "buyout",
                    "going private", "lbo", "strategic review", "sale process",
                    "offer to acquire", "bid for", "deal with", "m&a"],
    "partnership": ["partnership", "collaboration", "joint venture", "alliance",
                    "agreement", "contract", "mou", "supply agreement",
                    "licensing deal", "strategic agreement", "selected by"],
    "squeeze":     ["short squeeze", "short interest", "most shorted",
                    "short seller", "short covering", "days to cover"],
    "breakout":    ["52-week high", "all-time high", "breakout", "new high",
                    "technical breakout", "resistance broken", "record high"],
    "geopolitical":["tariff", "sanction", "trade war", "geopolitical",
                    "supply chain", "export ban", "china", "russia", "ukraine",
                    "energy crisis", "oil", "opec", "nato", "war", "conflict",
                    "defense contract", "pentagon"],
    "rate":        ["fed", "federal reserve", "interest rate", "rate hike",
                    "rate cut", "fomc", "powell", "inflation", "cpi", "ppi",
                    "hawkish", "dovish", "treasury yield"],
    "earn_growth": ["record earnings", "earnings growth", "eps growth",
                    "profit surge", "earnings beat", "record profit",
                    "blowout quarter", "record quarter", "beat estimates",
                    "exceeded expectations", "top-line beat"],
}

# ── Option 2: minimum keyword hits required before a catalyst tag fires ──
# Prevents a single passing mention from triggering a tag.
# Catalysts with high false-positive risk need more evidence.
CATALYST_MIN_HITS = {
    "earnings":    1,   # very common, 1 hit ok in context
    "fda":         2,   # needs 2 FDA-specific terms (e.g. "fda" + "approval")
    "legal":       2,   # needs 2 legal terms to distinguish from passing refs
    "buyout":      2,   # needs 2 M&A terms (e.g. "acquire" + "merger")
    "partnership": 2,   # "agreement" alone fires too easily
    "squeeze":     1,   # squeeze keywords are specific enough
    "breakout":    1,   # technical terms are specific
    "geopolitical":2,   # "oil" or "china" alone is too broad
    "rate":        2,   # "fed" alone appears in too many general articles
    "earn_growth": 1,   # "record earnings" is specific — 1 hit is sufficient
}

# ── Option 1: sector whitelist per catalyst ──────────────────────────────────
# Catalysts only fire for sectors where they are actually meaningful.
# None = fires for ALL sectors (no restriction).
# List = only fires if the stock's sector contains one of these strings.
CATALYST_SECTOR_WHITELIST = {
    "earnings":    None,   # universal — all companies report earnings
    "fda":         [       # only healthcare/pharma/biotech/medical devices
                    "health", "pharma", "biotech", "drug", "life science",
                    "medical", "clinical", "therapeut", "diagnostic",
                    "biolog", "genomic",
                   ],
    "legal":       None,   # any company can face litigation
    "buyout":      None,   # any company can be acquired
    "partnership": None,   # any company can sign deals
    "squeeze":     None,   # short squeeze is universal
    "breakout":    None,   # technical signal, universal
    "geopolitical":[       # sectors directly exposed to macro/trade events
                    "energy", "material", "defense", "industrial",
                    "semiconductor", "technology", "mining", "oil",
                    "chemical", "aerospace", "transport",
                   ],
    "rate":        [       # rate-sensitive sectors only
                    "financial", "bank", "real estate", "reit", "utility",
                    "insurance", "mortgage", "savings", "trust",
                   ],
    "earn_growth": None,   # universal — any company can post record earnings
}

CATALYST_TAG_META = {
    "earnings":     ("EARNINGS",  "ct-earnings",
                     lambda t: f"https://finance.yahoo.com/calendar/earnings?symbol={t}"),
    "fda":          ("FDA",       "ct-fda",
                     lambda t: f"https://www.google.com/search?q={t}+FDA+approval+news&tbm=nws"),
    "buyout":       ("M&A",       "ct-buyout",
                     lambda t: f"https://www.google.com/search?q={t}+merger+acquisition+buyout&tbm=nws"),
    "legal":        ("LEGAL",     "ct-legal",
                     lambda t: f"https://www.google.com/search?q={t}+lawsuit+settlement+verdict&tbm=nws"),
    "partnership":  ("PARTNER",   "ct-partnership",
                     lambda t: f"https://finance.yahoo.com/quote/{t}/news/"),
    "squeeze":      ("SQUEEZE",   "ct-squeeze",
                     lambda t: f"https://finviz.com/quote.ashx?t={t}"),
    "breakout":     ("BREAKOUT",  "ct-breakout",
                     lambda t: f"https://finviz.com/quote.ashx?t={t}&ty=c&ta=1&p=d"),
    "geopolitical": ("GEO/MACRO", "ct-geopolitical",
                     lambda t: f"https://www.google.com/search?q={t}+tariff+geopolitical+news&tbm=nws"),
    "rate":         ("FED/RATES", "ct-rate",
                     lambda t: "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"),
    "earn_growth":  ("EARN ↑",    "ct-earn-growth",
                     lambda t: f"https://finance.yahoo.com/quote/{t}/financials/"),
}
BIMODAL_TAG = (
    "BIMODAL", "ct-bimodal",
    lambda t: f"https://finance.yahoo.com/calendar/earnings?symbol={t}",
)

CATALYST_SIGNAL_CSS = """<style>
.fuel-tag {
    display: inline-block; font-family: 'Space Mono', monospace; font-size: 11px;
    padding: 2px 8px; border-radius: 4px; margin-right: 6px; margin-bottom: 4px;
    background: #0d1e33; border: 1px solid #1e3a5f; color: #b0c8e8;
}
.fuel-tag a { color: inherit; text-decoration: none; }
.fuel-tag a:hover { text-decoration: underline; opacity: 0.85; }
.ct-earnings     { background:#0d2215; border-color:#1e6b35; color:#3fbf7f; }
.ct-fda          { background:#150d22; border-color:#6b35a0; color:#c07ae0; }
.ct-buyout       { background:#211800; border-color:#c47d0e; color:#f5c040; }
.ct-legal        { background:#220d0d; border-color:#a03535; color:#9E1B2F; }
.ct-partnership  { background:#07111f; border-color:#1e6a8a; color:#29b6c8; }
.ct-squeeze      { background:#1f1200; border-color:#c47d0e; color:#f5a623; }
.ct-breakout     { background:#071a10; border-color:#1a8040; color:#3ddc84; }
.ct-geopolitical { background:#0d1020; border-color:#3a5090; color:#7090d0; }
.ct-rate         { background:#1a1500; border-color:#907020; color:#d0b040; }
.ct-bimodal      { background:#221800; border-color:#f5a623; color:#f5a623; }
.ct-earn-growth  { background:#071a10; border-color:#1e8a3a; color:#3fbf7f; }
.dtc-gauge {
    display: inline-flex; align-items: center; gap: 5px;
    font-family: 'Space Mono', monospace; font-size: 11px;
    padding: 2px 8px 2px 7px; border-radius: 4px; margin-right: 6px;
    background: #0a1828; border: 1px solid #1e4a7a; color: #b0c8e8;
    vertical-align: middle;
}
.dtc-gauge a { color: inherit; text-decoration: none; display: inline-flex; align-items: center; gap: 5px; }
.dtc-bar-track {
    display: inline-block; width: 36px; height: 5px; background: #122540;
    border-radius: 3px; overflow: hidden; vertical-align: middle;
}
.dtc-bar-fill { display: block; height: 100%; border-radius: 3px; }
</style>"""


CATALYST_TIPS = {
    "earnings": "Earnings or guidance in the news. The print can move the stock either way.",
    "fda": "FDA, trial, or approval headlines. Healthcare names only.",
    "buyout": "Merger, takeover, or sale-process headlines.",
    "legal": "Lawsuit, settlement, or investigation headlines.",
    "partnership": "Partnership, contract, or joint-venture news.",
    "squeeze": "Crowded short. A squeeze can force buying, then fade.",
    "breakout": "52-week high or a breakout in the headlines.",
    "geopolitical": "Tariff, trade, or conflict news in an exposed sector.",
    "rate": "Fed or rate headlines. Rate-sensitive sectors only.",
    "earn_growth": "Record earnings or a beat vs estimates.",
    "bimodal": "Earnings, FDA, legal, or M&A overlapping — can cut either way.",
}


def catalyst_pill(label: str, css_class: str, url: str, tip: str = "") -> str:
    title = f" title='{tip}'" if tip else ""
    return (
        f"<span class='fuel-tag {css_class}'{title} style='cursor:help'>"
        f"<a href='{url}' target='_blank' rel='noopener'{title}>{label}</a>"
        f"</span>"
    )


def dtc_gauge_pill(ticker: str, dtc: float) -> str:
    url = f"https://finviz.com/quote.ashx?t={ticker}"
    pct = min(dtc / 15.0, 1.0) * 100
    if dtc >= 10:
        color, label, intensity = "#ff3333", "SQUEEZE", "EXTREME"
    elif dtc >= 7:
        color, label, intensity = "#f5a623", "SHORT", "HIGH"
    elif dtc >= 5:
        color, label, intensity = "#d0b040", "SHORT", "MOD"
    else:
        color, label, intensity = "#5090d0", "SHORT", "LOW"
    bar = (
        f"<span class='dtc-bar-track'>"
        f"<span class='dtc-bar-fill' style='width:{pct:.0f}%;background:{color}'></span>"
        f"</span>"
    )
    return (
        f"<span class='dtc-gauge' style='border-color:{color};color:{color}'>"
        f"<a href='{url}' target='_blank' rel='noopener'>"
        f"{label} {bar} {intensity} "
        f"<span style='color:#7a9ab8;font-size:10px'>({dtc}d)</span>"
        f"</a></span>"
    )


def build_catalyst_tags_html(ticker: str, cat_tags: list, bimodal: bool,
                             dtc=None, earnings_days=None) -> str:
    parts = []
    if bimodal:
        label, css, url_fn = BIMODAL_TAG
        parts.append(catalyst_pill(label, css, url_fn(ticker), CATALYST_TIPS.get("bimodal", "")))
    for tag in cat_tags or []:
        if tag not in CATALYST_TAG_META:
            continue
        label, css, url_fn = CATALYST_TAG_META[tag]
        if tag == "earnings" and earnings_days is not None:
            label = (f"EARN {earnings_days}d" if earnings_days >= 0
                     else f"EARN -{abs(earnings_days)}d")
        parts.append(catalyst_pill(label, css, url_fn(ticker), CATALYST_TIPS.get(tag, "")))
    if dtc and dtc >= 5:
        parts.append(dtc_gauge_pill(ticker, dtc))
    return "".join(parts)


def render_catalyst_signals(ticker: str) -> None:
    """Dump-backed up/down catalysts for a single ticker (Stock Lookup, etc.)."""
    tk = str(ticker or "").strip().upper()
    if not tk:
        return
    st.markdown("##### Catalysts")
    pack = {}
    try:
        import cascade_engine as _ce
        with st.spinner("Reading catalysts…"):
            pack = _ce.ticker_catalysts(tk) or {}
    except Exception as e:
        st.caption(f"Catalysts unavailable: {e}")
        return
    up, down, other = pack.get("up") or "", pack.get("down") or "", pack.get("other") or ""
    score = int(pack.get("score") or 0)
    if not (up or down or other):
        st.caption("No dump or news catalysts firing on this name.")
        return

    def _pills(text, color, border, bg):
        if not text:
            return "<span style='color:#9aa8bd;font-size:13px'>None</span>"
        bits = []
        for part in text.split(" · "):
            tip = ""
            clean = part.replace(" (filtered)", "").strip()
            for cid, meta in (getattr(_ce, "LOOKUP_CATALYST_METRICS", {}) or {}).items():
                lab = f"{meta.get('icon', '')} {meta.get('label', '')}".strip()
                if clean == lab:
                    tip = (getattr(_ce, "CATALYST_MEANINGS", {}) or {}).get(cid) or ""
                    break
            title = f" title='{tip.replace(chr(39), '&#39;')}'" if tip else ""
            bits.append(
                f"<span{title} style='display:inline-block;font-family:Space Mono,monospace;"
                f"font-size:12px;font-weight:700;padding:3px 10px;border-radius:6px;"
                f"margin:0 6px 6px 0;background:{bg};border:1px solid {border};"
                f"color:{color};cursor:help'>{part}</span>")
        return "".join(bits)

    sc_col = "#3fbf7f" if score > 0 else ("#9E1B2F" if score < 0 else "#9aa8bd")
    html = (
        "<div style='display:grid;grid-template-columns:1fr 1fr;gap:10px;margin:6px 0 8px'>"
        "<div style='background:#0c1829;border:1px solid #3fbf7f;border-radius:10px;padding:10px 12px'>"
        "<div style='color:#3fbf7f;font-weight:800;font-size:11px;letter-spacing:1px;"
        "text-transform:uppercase;margin-bottom:8px'>▲ Up</div>"
        f"{_pills(up, '#3fbf7f', '#1e6b35', '#0d2215')}</div>"
        "<div style='background:#0c1829;border:1px solid #9E1B2F;border-radius:10px;padding:10px 12px'>"
        "<div style='color:#9E1B2F;font-weight:800;font-size:11px;letter-spacing:1px;"
        "text-transform:uppercase;margin-bottom:8px'>▼ Down</div>"
        f"{_pills(down, '#9E1B2F', '#a03535', '#220d0d')}</div></div>"
    )
    if other:
        html += f"<div style='margin:0 0 8px'>{_pills(other, '#E87722', '#c47d0e', '#221800')}</div>"
    html += (f"<div style='color:#9aa8bd;font-size:12px;margin-bottom:8px'>"
             f"Net score <b style='color:{sc_col}'>{score:+d}</b></div>")
    st.markdown(html, unsafe_allow_html=True)


# ----------------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------------
def clamp(x, lo=0.0, hi=100.0):
    try:
        if x is None or (isinstance(x, float) and math.isnan(x)):
            return 0.0
        return max(lo, min(hi, float(x)))
    except Exception:
        return 0.0


def rsi(series: pd.Series, period: int = 14) -> pd.Series:
    delta = series.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / period, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / period, adjust=False).mean()
    rs = gain / loss.replace(0, np.nan)
    return 100 - (100 / (1 + rs))


def macd(series: pd.Series, fast=12, slow=26, signal=9):
    ema_fast = series.ewm(span=fast, adjust=False).mean()
    ema_slow = series.ewm(span=slow, adjust=False).mean()
    macd_line = ema_fast - ema_slow
    signal_line = macd_line.ewm(span=signal, adjust=False).mean()
    return macd_line, signal_line


# Typical U-shaped intraday volume distribution: fraction of a full day's
# volume that trades in each 30-minute bucket from 9:30 to 16:00 ET.
# Heavy at the open and close, quiet over lunch. Using this instead of a
# linear pace stops RVOL from reading 3-5x on every stock at 9:45 AM.
_VOL_CURVE = [0.13, 0.09, 0.075, 0.065, 0.06, 0.055, 0.05,
              0.05, 0.055, 0.06, 0.07, 0.09, 0.15]
_VOL_CURVE_CUM = []
_acc = 0.0
for _b in _VOL_CURVE:
    _acc += _b
    _VOL_CURVE_CUM.append(_acc)
del _acc, _b


def _daily_rvol(daily) -> float:
    """5-day vs 63-day average volume — same dump RVOL as Stock Lookup."""
    if daily is None or getattr(daily, "empty", True):
        return 0.0
    if "Volume" not in getattr(daily, "columns", []):
        return 0.0
    v = pd.to_numeric(daily["Volume"], errors="coerce").dropna()
    if len(v) < 10:
        return 0.0
    base = float(v.tail(min(63, len(v))).mean())
    rec = float(v.tail(min(5, len(v))).mean())
    return rec / base if base > 0 else 0.0


def expected_vol_fraction(minutes_elapsed: int) -> float:
    """Cumulative fraction of a typical day's volume expected by N minutes
    into the session, following the U-shaped curve above."""
    m = max(1, min(int(minutes_elapsed), 390))
    full_buckets = m // 30
    frac = _VOL_CURVE_CUM[full_buckets - 1] if full_buckets > 0 else 0.0
    if full_buckets < len(_VOL_CURVE):
        frac += _VOL_CURVE[full_buckets] * (m - full_buckets * 30) / 30.0
    return max(frac, 0.01)


def flatten_cols(df: pd.DataFrame) -> pd.DataFrame:
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    return df


def vwap(df: pd.DataFrame) -> pd.Series:
    """Volume-weighted average price for intraday bars."""
    tp = (df["High"] + df["Low"] + df["Close"]) / 3.0
    cum_vol = df["Volume"].cumsum().replace(0, np.nan)
    return (tp * df["Volume"]).cumsum() / cum_vol


# ----------------------------------------------------------------------------
# Data fetch (cached)
# ----------------------------------------------------------------------------
@st.cache_resource
def alpaca_keys():
    """Read Alpaca keys once per server session (cache_resource)."""
    try:
        from mw_secrets import alpaca_key_pair
        k, s = alpaca_key_pair()
        if k and s:
            return k, s
    except Exception:
        pass
    try:
        k = st.secrets.get("ALPACA_API_KEY", "")
        s = st.secrets.get("ALPACA_SECRET_KEY", "")
        if k and s:
            return k, s
    except Exception:
        pass
    k = os.environ.get("ALPACA_API_KEY", "")
    s = os.environ.get("ALPACA_SECRET_KEY", "")
    if k and s:
        return k, s
    return None


@st.cache_resource
def ntfy_config():
    """Read ntfy settings once per server session (cache_resource)."""
    try:
        from mw_secrets import get_secret
        topic = get_secret("NTFY_TOPIC")
        server = get_secret("NTFY_SERVER") or "https://ntfy.sh"
        if topic:
            return server.rstrip("/"), topic
    except Exception:
        pass
    try:
        topic = st.secrets.get("NTFY_TOPIC", "")
        server = st.secrets.get("NTFY_SERVER", "https://ntfy.sh")
        if topic:
            return server.rstrip("/"), topic
    except Exception:
        pass
    return None


def send_ntfy(title: str, message: str, priority: str = "default", tags: str = "chart_with_upwards_trend"):
    """Push a notification to the phone via ntfy.sh. Fire-and-forget:
    a notification failure must never break the scan loop."""
    cfg = ntfy_config()
    if not cfg:
        return False
    server, topic = cfg
    try:
        requests.post(
            f"{server}/{topic}",
            data=message.encode("utf-8"),
            headers={"Title": title, "Priority": priority, "Tags": tags},
            timeout=5,
        )
        return True
    except Exception as _ntfy_err:
        st.session_state["ntfy_last_error"] = str(_ntfy_err)
        return False


_ALPACA_HITS: list[float] = []
_ALPACA_LOCK = threading.Lock()


def _alpaca_pace() -> None:
    """Keep Alpaca under the free-plan cap so a full-dump scan is not rejected."""
    window, cap = 60.0, 180
    while True:
        with _ALPACA_LOCK:
            now = time.monotonic()
            while _ALPACA_HITS and now - _ALPACA_HITS[0] >= window:
                _ALPACA_HITS.pop(0)
            if len(_ALPACA_HITS) < cap:
                _ALPACA_HITS.append(now)
                return
            wait = window - (now - _ALPACA_HITS[0]) + 0.02
        time.sleep(min(max(wait, 0.02), 1.5))


def _alpaca_bars(ticker: str, timeframe: str, start_iso: str, key: str, secret: str):
    """Fetch bars from Alpaca Market Data v2 (IEX feed works on free plans)."""
    url = f"https://data.alpaca.markets/v2/stocks/{ticker}/bars"
    headers = {"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret}
    params = {
        "timeframe": timeframe,
        "start": start_iso,
        "limit": 10000,
        "adjustment": "raw",
        "feed": "iex",
        "sort": "asc",
    }
    rows = []
    _page_limit = 50  # safety guard: max 50 pages (~500k bars) before bail
    for _ in range(_page_limit):
        _alpaca_pace()
        resp = requests.get(url, headers=headers, params=params, timeout=10)
        resp.raise_for_status()
        data = resp.json()
        rows.extend(data.get("bars") or [])
        token = data.get("next_page_token")
        if not token:
            break
        params["page_token"] = token
    if not rows:
        return None
    df = pd.DataFrame(rows)
    df["t"] = pd.to_datetime(df["t"], utc=True).dt.tz_convert("America/New_York")
    df = df.set_index("t").rename(columns={
        "o": "Open", "h": "High", "l": "Low", "c": "Close", "v": "Volume",
    })[["Open", "High", "Low", "Close", "Volume"]]
    # Keep regular session only (09:30-16:00 ET) for intraday bars.
    # Daily bars are stamped pre-market by Alpaca, so skip the filter for them.
    if "Min" in timeframe:
        df = df.between_time("09:30", "16:00")
    return df if len(df) else None


def _bars_ok(df, n):
    return df is not None and len(df) >= n


def _vendor_symbol(ticker: str) -> str:
    """Alpaca / Yahoo share-class form: BRK.B → BRK-B."""
    t = str(ticker or "").strip().upper()
    if "." in t and "=" not in t:
        left, _, right = t.partition(".")
        if len(right) == 1 and right.isalpha() and left.replace("-", "").isalnum():
            return f"{left}-{right}"
    return t


def _symbol_forms(ticker: str) -> list[str]:
    """Dump spelling first, then Alpaca/Yahoo, then the raw ticker."""
    raw = str(ticker or "").strip().upper()
    if not raw:
        return []
    forms = [raw]
    vend = _vendor_symbol(raw)
    if vend not in forms:
        forms.append(vend)
    if raw.count("-") == 1:
        left, _, right = raw.partition("-")
        dotted = f"{left}.{right}"
        if len(right) == 1 and dotted not in forms:
            forms.append(dotted)
    return forms


def _warm_data_chain():
    """Load the nightly dump on the main thread before a parallel scan.

    Without this, watchlist / scanner-list scans fan out 12 threads that all
    try to inflate the dump at once, miss, and fall through to Yahoo — which
    then rate-limits and every name comes back empty.
    """
    try:
        import cascade_engine as ce
        ce.load_dump_panel()
        ce._dump_records_cache()
    except Exception:
        pass
    try:
        load_screener_dump(SCREENER_URL_DEFAULT)
    except Exception:
        pass


def _dump_daily_bars(ticker: str, n: int = 120):
    """Daily OHLCV from the nightly dump panel. None if the dump isn't loaded."""
    try:
        import cascade_engine as ce
        for sym in _symbol_forms(ticker):
            d = ce.dump_ohlcv(sym)
            if d is None or d.empty:
                continue
            d = d.tail(int(n))
            if len(d):
                return d
    except Exception:
        return None
    return None


def _finite_num(v):
    try:
        if v is None or (isinstance(v, str) and not str(v).strip()):
            return None
        x = float(v)
        return x if np.isfinite(x) else None
    except Exception:
        return None


@st.cache_data(ttl=55, max_entries=8, show_spinner=False)
def fetch_intraday(ticker: str):
    """1-minute bars for today plus 5-minute bars for ~5 days.
    Dump is daily-only, so live bars are Alpaca (when keys are set) then Yahoo.
    Thin tickers can come back nearly empty on the free IEX feed, so anything
    insufficient falls back to Yahoo, and the better source wins."""
    live_forms = list(dict.fromkeys(
        [_vendor_symbol(ticker)] + _symbol_forms(ticker)))
    m1_a = m5_a = None
    _ak = alpaca_keys()
    if _ak:
        k, s = _ak
        today = datetime.now(timezone.utc) - timedelta(hours=24)
        week = datetime.now(timezone.utc) - timedelta(days=7)
        for sym in live_forms:
            try:
                m1_a = _alpaca_bars(sym, "1Min", today.strftime("%Y-%m-%dT%H:%M:%SZ"), k, s)
                m5_a = _alpaca_bars(sym, "5Min", week.strftime("%Y-%m-%dT%H:%M:%SZ"), k, s)
                if m1_a is not None and len(m1_a):
                    last_day = m1_a.index[-1].date()
                    m1_a = m1_a[m1_a.index.date == last_day]
                if _bars_ok(m1_a, 6):
                    return m1_a, m5_a
            except Exception:
                m1_a = m5_a = None
    m1_y = m5_y = None
    for sym in live_forms:
        try:
            def _do(s=sym):
                tk = yf.Ticker(s)
                a = flatten_cols(tk.history(period="1d", interval="1m", prepost=False))
                b = flatten_cols(tk.history(period="5d", interval="5m", prepost=False))
                return a, b
            m1_y, m5_y = _yf(_do)
            if _bars_ok(m1_y, 6):
                return m1_y, m5_y
        except Exception:
            m1_y = m5_y = None
    a_n = len(m1_a) if m1_a is not None else 0
    y_n = len(m1_y) if m1_y is not None else 0
    return (m1_a, m5_a) if a_n >= y_n else (m1_y, m5_y)


@st.cache_data(ttl=900, max_entries=16, show_spinner=False)
def fetch_daily(ticker: str):
    """~3 months of daily bars for the RVOL baseline and previous close.

    Order: nightly dump, then Alpaca keys, then Yahoo. Dump is preferred
    because it already has the full panel; API/Yahoo only fill gaps.
    """
    d_d = _dump_daily_bars(ticker, 120)
    if _bars_ok(d_d, 21):
        return d_d
    d_a = None
    _ak = alpaca_keys()
    if _ak:
        k, s = _ak
        start = datetime.now(timezone.utc) - timedelta(days=100)
        for sym in dict.fromkeys([_vendor_symbol(ticker)] + _symbol_forms(ticker)):
            try:
                d_a = _alpaca_bars(sym, "1Day", start.strftime("%Y-%m-%dT%H:%M:%SZ"), k, s)
                if _bars_ok(d_a, 21):
                    return d_a
            except Exception:
                d_a = None
    d_y = None
    for sym in dict.fromkeys([_vendor_symbol(ticker)] + _symbol_forms(ticker)):
        try:
            d_y = _yf(lambda s=sym: flatten_cols(
                yf.Ticker(s).history(period="3mo", interval="1d")))
            if _bars_ok(d_y, 21):
                return d_y
        except Exception:
            d_y = None
    cands = [(len(x) if x is not None else 0, x) for x in (d_d, d_a, d_y)]
    cands.sort(key=lambda t: t[0], reverse=True)
    return cands[0][1] if cands else None


# ----------------------------------------------------------------------------
# Nightly screener dump (magicpro33/stock pipeline)
# ----------------------------------------------------------------------------
SCREENER_URL_DEFAULT = (
    "https://raw.githubusercontent.com/magicpro33/stock/main/data/stock_data.json.gz"
)


def _dump_df_from_engine() -> pd.DataFrame | None:
    """Build Ignition's slim dump frame from cascade_engine (no second gzip)."""
    try:
        import cascade_engine as ce
        panel, tickers, sectors, mdv, dts = ce.load_dump_panel()
        fa = ce.dump_fundamentals_all()
        recs = {}
        try:
            recs = ce._dump_records_cache() or {}
        except Exception:
            recs = {}
        rows = []
        last = panel["c"][-1]
        for i, tk in enumerate(tickers):
            sym = str(tk).upper()
            rec = recs.get(sym) or {}
            pack = rec.get("_analyzer") if isinstance(rec.get("_analyzer"), dict) else {}
            row = {k: v for k, v in rec.items()
                   if k not in ("_hist", "_analyzer", "Ticker")
                   and not isinstance(v, (dict, list))}
            for pk, pv in pack.items():
                if pv is None or isinstance(pv, (dict, list)):
                    continue
                if isinstance(pv, str) and (pk in ("longBusinessSummary", "description")
                                            or len(pv) > 400):
                    continue
                row.setdefault(pk, pv)
            if pack.get("targetMeanPrice") not in (None, ""):
                row.setdefault("target_mean", pack["targetMeanPrice"])
                row.setdefault("targetMeanPrice", pack["targetMeanPrice"])
            row["ticker"] = sym
            row.setdefault("sector", str(sectors[i]) if sectors is not None else "")
            if np.isfinite(last[i]):
                row.setdefault("price", float(last[i]))
            for fname, arr in (fa or {}).items():
                if arr is None or i >= len(arr):
                    continue
                v = arr[i]
                if v is not None and np.isfinite(v):
                    row.setdefault(str(fname).lower().replace("/", "_").replace("%", "pct"),
                                   float(v))
            rows.append(row)
        if not rows:
            return None
        df = pd.DataFrame(rows)
        df["ticker"] = df["ticker"].astype(str).str.upper()
        return df.set_index("ticker")
    except Exception:
        return None


def _strip_heavy(d: dict) -> dict:
    """object_hook: drop numeric/scalar arrays (OHLC history blobs) as each
    object is parsed, so the 100MB+ dump doesn't blow Streamlit Cloud memory.
    Lists of dicts (record collections) and dict values are preserved; any
    residual dict-valued fields are stripped later when rows are built."""
    out = {}
    for k, v in d.items():
        if isinstance(v, list) and v and not isinstance(v[0], dict):
            continue  # numeric/scalar array, e.g. price history
        out[k] = v
    return out


@st.cache_data(ttl=21600, max_entries=1, show_spinner="Loading nightly screener dump...")
def load_screener_dump(url: str) -> pd.DataFrame:
    """Slim scalar DataFrame indexed by ticker.

    Prefer the cascade_engine panel already in this process (desktop / Money
    Weather tab) so we do not download stock_data.json.gz a second time.
    """
    if not url or url.rstrip("/") == SCREENER_URL_DEFAULT.rstrip("/"):
        df = _dump_df_from_engine()
        if df is not None and not df.empty:
            return df
    records = []
    try:
        import ijson
        with requests.get(url, timeout=300, stream=True) as resp:
            resp.raise_for_status()
            stream = resp.raw
            if url.endswith(".gz"):
                stream = gzip.GzipFile(fileobj=resp.raw)
            for tkr, fields in ijson.kvitems(stream, ""):
                if not isinstance(fields, dict):
                    continue
                row = {}
                for k, v in fields.items():
                    if isinstance(v, decimal.Decimal):
                        row[k] = float(v)
                    elif isinstance(v, (str, int, float, bool)) or v is None:
                        row[k] = v
                row.setdefault("ticker", str(tkr))
                records.append(row)
    except Exception:
        records = []

    if not records:
        # Fallback: in-memory parse (handles list-of-records formats too)
        resp = requests.get(url, timeout=180)
        resp.raise_for_status()
        blob = resp.content
        if url.endswith(".gz") or blob[:2] == b"\x1f\x8b":
            blob = gzip.decompress(blob)
        data = json.loads(blob, object_hook=_strip_heavy)
        del blob
        if isinstance(data, dict):
            inner = None
            for key in ("stocks", "data", "results", "records"):
                if key in data and isinstance(data.get(key), (list, dict)):
                    inner = data[key]
                    break
            src = inner if inner is not None else data
            if isinstance(src, dict):
                for tkr, fields in src.items():
                    if isinstance(fields, dict):
                        row = {k: v for k, v in fields.items() if not isinstance(v, dict)}
                        row.setdefault("ticker", tkr)
                        records.append(row)
            elif isinstance(src, list):
                records = [
                    {k: v for k, v in r.items() if not isinstance(v, dict)}
                    for r in src if isinstance(r, dict)
                ]
        elif isinstance(data, list):
            records = [
                {k: v for k, v in r.items() if not isinstance(v, dict)}
                for r in data if isinstance(r, dict)
            ]

    df = pd.DataFrame(records)
    # Find the ticker column
    tcol = None
    for c in df.columns:
        if str(c).lower() in ("ticker", "symbol", "sym"):
            tcol = c
            break
    if tcol is None:
        raise ValueError("Could not find a ticker/symbol column in the dump.")
    df[tcol] = df[tcol].astype(str).str.upper().str.strip()
    df = df[df[tcol].str.fullmatch(r"[A-Z][A-Z0-9.\-]{0,9}")]
    df = df.set_index(tcol)
    return df


def _row_pick(row, *keys):
    """First usable value from a dump Series/dict under any of the given keys."""
    if row is None:
        return None
    for k in keys:
        v = None
        try:
            if isinstance(row, dict):
                v = row.get(k)
            elif hasattr(row, "index") and k in row.index:
                v = row[k]
            elif hasattr(row, "get"):
                v = row.get(k)
        except Exception:
            v = None
        if v is None:
            continue
        try:
            if isinstance(v, float) and not np.isfinite(v):
                continue
            if pd.isna(v):
                continue
        except Exception:
            pass
        if isinstance(v, str) and not v.strip():
            continue
        return v
    return None


def _dump_seed(ticker: str) -> dict:
    """Fundamentals + 52-week high from the nightly dump. Empty if dump isn't loaded."""
    seed = {}
    try:
        import cascade_engine as ce
        fund = {}
        for sym in _symbol_forms(ticker):
            fund = ce.dump_fundamentals(sym) or {}
            if fund:
                break
        spf = _finite_num(fund.get("ShortPctFloat"))
        if spf is not None:
            seed["short_pct_float"] = spf if spf <= 1.5 else spf / 100.0
        dtc = _finite_num(fund.get("DaysToCover"))
        if dtc is not None:
            seed["days_to_cover"] = round(dtc, 1)
        eg = _finite_num(fund.get("EarningsGrowth"))
        if eg is not None:
            seed["_dump_earn_growth"] = eg
        if fund.get("Sector"):
            seed["sector"] = str(fund["Sector"])
        ohlc = _dump_daily_bars(ticker, 252)
        if ohlc is not None and not ohlc.empty and "High" in ohlc.columns:
            hi = _finite_num(ohlc["High"].max())
            if hi is not None:
                seed["high_52w"] = hi
        pack = ce.dump_analyzer_pack(ticker) or {}
        tgt = _finite_num(pack.get("targetMeanPrice"))
        if tgt is not None:
            seed["target_mean"] = tgt
        nm = pack.get("shortName") or pack.get("longName")
        if nm:
            seed.setdefault("name", str(nm))
        flt = _finite_num(pack.get("floatShares"))
        if flt is not None:
            seed.setdefault("float_shares", flt)
        hi_p = _finite_num(pack.get("fiftyTwoWeekHigh"))
        if hi_p is not None:
            seed.setdefault("high_52w", hi_p)
        spf_p = _finite_num(pack.get("shortPercentOfFloat"))
        if spf_p is not None and seed.get("short_pct_float") is None:
            seed["short_pct_float"] = spf_p if spf_p <= 1.5 else spf_p / 100.0
        dtc_p = _finite_num(pack.get("shortRatio"))
        if dtc_p is not None and seed.get("days_to_cover") is None:
            seed["days_to_cover"] = round(dtc_p, 1)
        if pack.get("sector") and not seed.get("sector"):
            seed["sector"] = str(pack["sector"])
        try:
            ed = ce._dump_earnings_date(ticker)
            if ed is not None:
                seed["earnings_date"] = ed
        except Exception:
            pass
        inst_p = _finite_num(pack.get("heldPercentInstitutions"))
        if inst_p is not None:
            seed.setdefault("inst_pct",
                            round(inst_p * 100, 1) if inst_p <= 1.5 else round(inst_p, 1))
    except Exception:
        pass
    try:
        dump = load_screener_dump(SCREENER_URL_DEFAULT)
        row = None
        for sym in _symbol_forms(ticker):
            if dump is not None and not dump.empty and sym in dump.index:
                row = dump.loc[sym]
                if isinstance(row, pd.DataFrame):
                    row = row.iloc[0]
                break
        if row is not None:
            name = _row_pick(row, "name", "shortName", "company", "Company")
            if name:
                seed["name"] = str(name)
            flt = _finite_num(_row_pick(row, "float_shares", "floatShares", "float"))
            if flt is not None:
                seed["float_shares"] = flt
            tgt = _finite_num(_row_pick(row, "target_mean", "targetMeanPrice", "target"))
            if tgt is not None:
                seed["target_mean"] = tgt
            if not seed.get("sector"):
                sec = _row_pick(row, "sector", "Sector")
                if sec:
                    seed["sector"] = str(sec)
            if seed.get("short_pct_float") is None:
                spf = _finite_num(_row_pick(row, "short_pct_float", "shortPercentOfFloat",
                                           "shortpctfloat"))
                if spf is not None:
                    seed["short_pct_float"] = spf if spf <= 1.5 else spf / 100.0
            if seed.get("days_to_cover") is None:
                dtc = _finite_num(_row_pick(row, "days_to_cover", "short_ratio",
                                           "daystocover", "DaysToCover"))
                if dtc is not None:
                    seed["days_to_cover"] = round(dtc, 1)
    except Exception:
        pass
    return seed


def _fast_dump_rank(min_price: float) -> pd.Series | None:
    """Rank the whole nightly panel from daily bars. No network.

    Keeps names at or above the price floor with enough dollar volume to
    trade, then scores relative volume and how hard the price just moved.
    """
    try:
        import cascade_engine as ce
        panel, tickers, _secs, _mdv, _dts = ce.load_dump_panel()
    except Exception:
        return None
    C = np.asarray(panel.get("c"), dtype=float)
    V = np.asarray(panel.get("v"), dtype=float)
    if C.ndim != 2 or C.shape[0] < 6 or C.shape[1] == 0:
        return None
    if V.shape != C.shape:
        return None
    last = C[-1]
    prev = C[-2]
    vol = V[-1]
    w = min(20, C.shape[0] - 1)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        with np.errstate(divide="ignore", invalid="ignore"):
            avg_vol = np.nanmean(V[-(w + 1):-1], axis=0)
        rvol = vol / avg_vol
        ret1 = last / prev - 1.0
        back = min(6, C.shape[0])
        ret5 = last / C[-back] - 1.0
        hi = np.nanmax(C[-min(20, C.shape[0]):], axis=0)
        near = last / hi
    dvol = last * avg_vol
    price_ok = (np.isfinite(last) & (last >= float(min_price))
                & np.isfinite(prev) & (prev > 0))
    liq = (price_ok & np.isfinite(dvol) & (dvol >= 1_000_000)
           & np.isfinite(rvol) & (avg_vol > 0))
    if int(np.count_nonzero(liq)) < 20:
        liq = price_ok & np.isfinite(rvol) & (avg_vol > 0)
    if int(np.count_nonzero(liq)) == 0:
        return None
    rvol_c = np.clip(np.where(np.isfinite(rvol), rvol, 0.0), 0.0, 10.0)
    move1 = np.abs(np.where(np.isfinite(ret1), ret1, 0.0))
    move5 = np.abs(np.where(np.isfinite(ret5), ret5, 0.0))
    near_c = np.clip(np.where(np.isfinite(near), near, 0.0), 0.0, 1.5)

    def _pct(arr):
        return pd.Series(arr).where(liq).rank(pct=True).fillna(0.0).to_numpy()

    score = (0.50 * _pct(rvol_c) + 0.25 * _pct(move1)
             + 0.15 * _pct(move5) + 0.10 * _pct(near_c)) * 100.0
    score = np.where(liq, score, np.nan)
    syms = pd.Index([str(t).strip().upper() for t in tickers])
    out = pd.Series(score, index=syms)
    out = out[np.isfinite(out.to_numpy())]
    if out.index.has_duplicates:
        out = out[~out.index.duplicated(keep="first")]
    return out if len(out) else None


@st.cache_data(ttl=86400, max_entries=1, show_spinner="Ranking the nightly tape…")
def screener_watchlist(url: str, pool_size: int, min_price: float, day_key: str):
    """Rank the dump locally, then keep only the short list for the live scan.

    day_key (today's date) is part of the cache key, so this recomputes only
    when the date changes or the settings change. The live minute-bar pass
    never sees the names this screen drops.
    """
    keep = max(1, int(pool_size or 1))
    ranked = _fast_dump_rank(float(min_price))
    if ranked is not None and len(ranked):
        candidates = ranked.sort_values(ascending=False).head(keep)
        meta = {"n_tickers": len(ranked), "n_screened": len(ranked),
                "n_fields": 0, "fields": [], "fast": True}
        return list(candidates.index), candidates, meta
    dump = load_screener_dump(url)
    pre = prescore_screener(dump)
    pcol = _find_col(dump.columns, "price") or _find_col(dump.columns, "close")
    if pcol is not None:
        prices = pd.to_numeric(dump[pcol], errors="coerce")
        pre = pre[prices >= float(min_price)]
    candidates = pre.sort_values(ascending=False).head(keep)
    meta = {"n_tickers": len(dump), "n_screened": int(pre.notna().sum()),
            "n_fields": len(dump.columns),
            "fields": [str(c) for c in dump.columns], "fast": False}
    return list(candidates.index), candidates, meta


def _find_col(cols, *needles):
    """Fuzzy column lookup: first column whose lowercase name contains all
    needles. Lets this survive renames in the nightly pipeline."""
    for c in cols:
        name = str(c).lower().replace(" ", "_")
        if all(n in name for n in needles):
            return c
    return None


def prescore_screener(df: pd.DataFrame) -> pd.Series:
    """Rank the whole dump 0-100 using its own nightly signals. Scale-agnostic:
    numeric signals become percentile ranks, booleans become 0/100."""
    cols = list(df.columns)
    parts = []   # (weight, series 0-100)

    def pct(series):
        s = pd.to_numeric(series, errors="coerce")
        return s.rank(pct=True) * 100.0

    def boolean(series):
        s = series.map(lambda v: 1.0 if v in (True, 1, "1", "true", "True", "Y", "YES", "Yes") else 0.0)
        return s * 100.0

    c = _find_col(cols, "squeeze")
    if c is not None:
        parts.append((0.22, pct(df[c]) if pd.to_numeric(df[c], errors="coerce").notna().any() else boolean(df[c])))

    c = _find_col(cols, "score")
    if c is not None:
        parts.append((0.20, pct(df[c])))

    c = _find_col(cols, "rsi")
    if c is not None:
        r = pd.to_numeric(df[c], errors="coerce")
        # thrust zone 50-70 best; oversold/overbought worth less
        parts.append((0.14, r.map(lambda x: 100.0 if 50 <= x <= 70 else (60.0 if 40 <= x < 50 or 70 < x <= 80 else 20.0) if pd.notna(x) else 0.0)))

    c = _find_col(cols, "golden")
    if c is not None:
        parts.append((0.12, boolean(df[c])))

    c = _find_col(cols, "mfi")
    if c is not None:
        parts.append((0.10, boolean(df[c]) if not pd.to_numeric(df[c], errors="coerce").notna().any() else pct(df[c])))

    c = _find_col(cols, "obv")
    if c is not None:
        parts.append((0.08, pct(df[c])))

    c = _find_col(cols, "volume") or _find_col(cols, "vol")
    if c is not None:
        parts.append((0.08, pct(df[c])))

    c = _find_col(cols, "piotroski")
    if c is not None:
        parts.append((0.06, pct(df[c])))

    if not parts:
        # Nothing recognized: fall back to any numeric columns averaged
        num = df.select_dtypes(include=[np.number])
        return num.rank(pct=True).mean(axis=1).fillna(0) * 100.0

    total_w = sum(w for w, _ in parts)
    out = sum(w * s.fillna(0.0) for w, s in parts) / total_w
    return out


def sector_allows(catalyst: str, sector: str) -> bool:
    """Return True if this catalyst is valid for the stock's sector.
    Option 1: sector whitelist check. None whitelist = universal."""
    whitelist = CATALYST_SECTOR_WHITELIST.get(catalyst)
    if whitelist is None:
        return True  # no restriction
    s = sector.lower()
    return any(w in s for w in whitelist)


@st.cache_data(ttl=3600, max_entries=16, show_spinner=False)
def fetch_fuel(ticker: str) -> dict:
    """Slow-moving 'primed to move' data: short interest, float,
    insider transactions, news, 52-week levels, earnings date,
    sector, institutional ownership, and full catalyst detection.

    Fundamentals and next earnings date: nightly dump first, then yfinance
    for remaining holes. News and insiders stay on yfinance.
    """
    out = {
        # existing
        "short_pct_float": None, "float_shares": None,
        "insider_net_buy_usd": 0.0, "insider_buys": 0, "insider_sells": 0,
        "news_count_48h": 0, "news_sentiment": 0, "latest_headline": "",
        "high_52w": None, "name": ticker,
        "target_mean": None,   # analyst mean price target
        # new catalyst fields
        "earnings_days": None,       # days until next earnings (negative = past)
        "days_to_cover": None,       # short interest / avg daily vol
        "inst_pct": None,            # institutional ownership %
        "sector": "",                # sector string
        "catalyst_tags": [],         # list of detected catalyst types
        "catalyst_score": 0.0,       # 0-100 composite catalyst sub-score
        "bimodal_event": False,      # binary event within ±3 days
        "catalyst_suppressed": [],   # tags detected but filtered out (sector/threshold)
        "earnings_surprise": None,    # last quarter EPS beat vs estimates (%)
        "data_issues": [],            # reasons any data could not be fetched
    }
    seed = _dump_seed(ticker)
    for k in ("short_pct_float", "float_shares", "high_52w", "name",
              "target_mean", "days_to_cover", "sector", "inst_pct"):
        v = seed.get(k)
        if v not in (None, "") and out.get(k) in (None, ""):
            out[k] = v
    _dump_ed = seed.get("earnings_date")
    if _dump_ed is not None:
        try:
            import cascade_engine as ce
            _today = ce._ny_calendar_date()
        except Exception:
            _today = datetime.now().date()
        try:
            out["earnings_days"] = (_dump_ed - _today).days
        except Exception:
            pass
    # Skip the live Yahoo profile only when the dump already has a price
    # target. Sector/short% alone is not enough — the slim panel does not
    # store analyst targets, and skipping .info left every scan card at "--".
    dump_ready = out.get("target_mean") is not None
    try:
        tk = _yf(lambda: yf.Ticker(_vendor_symbol(ticker)))
        info = {}
        try:
            info = {} if dump_ready else (_yf(lambda: tk.info or {}) or {})
            if not info or len(info) < 3:
                if out.get("short_pct_float") is None and not out.get("sector"):
                    out["data_issues"].append(
                        "fundamentals: yfinance returned empty (rate-limited or unknown symbol)")
        except Exception as _ie:
            info = {}
            _msg = str(_ie)[:80]
            if out.get("short_pct_float") is None and not out.get("sector"):
                if "404" in _msg or "Not Found" in _msg:
                    out["data_issues"].append(
                        "fundamentals: not available (ETF/fund or delisted symbol)")
                elif "429" in _msg or "rate" in _msg.lower():
                    out["data_issues"].append(
                        "fundamentals: yfinance rate limit hit — retry in a few seconds")
                else:
                    out["data_issues"].append(f"fundamentals: {_msg}")

        if out["short_pct_float"] is None:
            out["short_pct_float"] = info.get("shortPercentOfFloat")
        if out["float_shares"] is None:
            out["float_shares"] = info.get("floatShares")
        if out["high_52w"] is None:
            out["high_52w"] = info.get("fiftyTwoWeekHigh")
        if not out.get("name") or out.get("name") == ticker:
            out["name"] = info.get("shortName") or out.get("name") or ticker
        if out["target_mean"] is None:
            out["target_mean"] = info.get("targetMeanPrice")
        if not out.get("sector"):
            out["sector"] = info.get("sector") or ""

        # Days to cover (short interest / avg daily volume)
        if out["days_to_cover"] is None:
            shares_short = info.get("sharesShort")
            avg_vol = info.get("averageVolume") or info.get("averageDailyVolume10Day")
            if shares_short and avg_vol and avg_vol > 0:
                out["days_to_cover"] = round(shares_short / avg_vol, 1)

        # Institutional ownership
        inst = info.get("heldPercentInstitutions")
        if inst is not None:
            out["inst_pct"] = round(float(inst) * 100, 1)

        # Next earnings date — dump first; Yahoo calendar only fills holes.
        if out["earnings_days"] is None:
            try:
                cal = _yf(lambda: tk.calendar)
                if isinstance(cal, dict):
                    ed = cal.get("Earnings Date") or cal.get("earningsDate")
                    if ed is not None:
                        if isinstance(ed, (list, tuple)):
                            ed = ed[0]
                        ed_dt = pd.to_datetime(ed, errors="coerce")
                        if pd.notna(ed_dt):
                            out["earnings_days"] = (ed_dt.date() - datetime.now().date()).days
                elif isinstance(cal, pd.DataFrame) and not cal.empty:
                    for lbl in ["Earnings Date", "earningsDate"]:
                        if lbl in cal.index:
                            val = cal.loc[lbl].iloc[0]
                            ed_dt = pd.to_datetime(val, errors="coerce")
                            if pd.notna(ed_dt):
                                out["earnings_days"] = (ed_dt.date() - datetime.now().date()).days
                            break
            except Exception:
                pass

        # Insider transactions (last ~90 days)
        try:
            ins = _yf(lambda: tk.insider_transactions)
            if ins is not None and len(ins) > 0:
                ins = ins.copy()
                date_col = None
                for c in ["Start Date", "startDate", "Date"]:
                    if c in ins.columns:
                        date_col = c
                        break
                if date_col is not None:
                    ins[date_col] = pd.to_datetime(ins[date_col], errors="coerce")
                    cutoff = pd.Timestamp.now() - pd.Timedelta(days=90)
                    ins = ins[ins[date_col] >= cutoff]
                text_col = "Text" if "Text" in ins.columns else None
                val_col = "Value" if "Value" in ins.columns else None
                for _, row in ins.iterrows():
                    txt = str(row.get(text_col, "")).lower() if text_col else ""
                    tr = str(row.get("Transaction", "")).lower()
                    val = row.get(val_col, 0) if val_col else 0
                    try:
                        val = float(val) if pd.notna(val) else 0.0
                    except Exception:
                        val = 0.0
                    is_buy = ("purchase" in txt) or ("buy" in tr) or ("purchase" in tr)
                    is_sell = ("sale" in txt) or ("sell" in tr) or ("sale" in tr)
                    if is_buy:
                        out["insider_buys"] += 1
                        out["insider_net_buy_usd"] += abs(val)
                    elif is_sell:
                        out["insider_sells"] += 1
                        out["insider_net_buy_usd"] -= abs(val)
        except Exception:
            pass

        # News flow + catalyst detection
        try:
            news = _yf(lambda: tk.news or [])
            now = datetime.now(timezone.utc)
            sent = 0
            count = 0
            latest = ""
            cat_hits: dict[str, int] = {k: 0 for k in CATALYST_KEYWORDS}
            for item in news:
                content = item.get("content", item)
                title = content.get("title", "") or ""
                summary = content.get("summary", "") or ""
                full_text = (title + " " + summary).lower()
                pub = content.get("pubDate") or content.get("providerPublishTime")
                ts = None
                if isinstance(pub, (int, float)):
                    ts = datetime.fromtimestamp(pub, tz=timezone.utc)
                elif isinstance(pub, str):
                    try:
                        ts = pd.to_datetime(pub, utc=True).to_pydatetime()
                    except Exception:
                        ts = None
                if ts is not None and (now - ts) <= timedelta(hours=48):
                    count += 1
                    if not latest:
                        latest = title
                    sent += sum(1 for w in POSITIVE_WORDS if w in full_text)
                    sent -= sum(1 for w in NEGATIVE_WORDS if w in full_text)
                # Catalyst scan across all recent news (7 days for catalyst tagging)
                if ts is not None and (now - ts) <= timedelta(days=7):
                    for cat, kws in CATALYST_KEYWORDS.items():
                        cat_hits[cat] += sum(1 for w in kws if w in full_text)
            out["news_count_48h"] = count
            out["news_sentiment"] = sent
            out["latest_headline"] = latest
            # Tag any catalyst with at least 1 keyword hit
            # ── Earnings growth fundamental check ─────────────────────────
            # Fires when: last quarter beat estimates by 10%+ OR YoY EPS growth
            # exceeds 25%. Adds 2 keyword hits so tag fires on fundamentals
            # alone even without a matching news headline.
            try:
                _eg  = float(info.get("earningsGrowth") or seed.get("_dump_earn_growth") or 0.0)
                if abs(_eg) > 1:
                    _eg = _eg / 100.0
                _esp = float(info.get("earningsSurprise") or info.get("earningsSurprisePercent") or 0.0)
                if abs(_esp) > 5: _esp = _esp / 100.0  # pct → fraction
                if _esp >= 0.10 or _eg >= 0.25:
                    cat_hits["earn_growth"] = cat_hits.get("earn_growth", 0) + 2
                out["earnings_surprise"] = round(_esp * 100, 1) if _esp else None
            except Exception:
                pass

            # Apply Option 1 (sector whitelist) + Option 2 (min keyword hits)
            sector = out.get("sector", "")
            out["catalyst_tags"] = [
                c for c, h in cat_hits.items()
                if h >= CATALYST_MIN_HITS.get(c, 1)          # Option 2: threshold
                and sector_allows(c, sector)                   # Option 1: sector
            ]
            # Track which catalysts were suppressed for transparency
            out["catalyst_suppressed"] = [
                c for c, h in cat_hits.items()
                if h > 0 and c not in out["catalyst_tags"]
            ]
        except Exception:
            pass

        # Dump-backed EARN ↑ if news/yfinance did not fire it
        try:
            _eg = seed.get("_dump_earn_growth")
            if _eg is not None:
                _eg = float(_eg)
                if abs(_eg) > 1:
                    _eg = _eg / 100.0
                tags = list(out.get("catalyst_tags") or [])
                if "earn_growth" not in tags and _eg >= 0.25:
                    tags.append("earn_growth")
                    out["catalyst_tags"] = tags
        except Exception:
            pass

        # Bimodal event: earnings within ±3 days OR fda/legal catalyst in news
        ed = out["earnings_days"]
        bimodal_news = any(t in out["catalyst_tags"] for t in ("fda", "legal", "buyout"))
        out["bimodal_event"] = (
            (ed is not None and -1 <= ed <= 3) or bimodal_news
        )

        # ------------------------------------------------------------------
        # Catalyst sub-score (0-100)
        # Weights reflect how reliably each catalyst produces a sharp move
        # ------------------------------------------------------------------
        cat_sc = 0.0
        tags = out["catalyst_tags"]

        # Earnings proximity: peak score 2 days before, decays fast after
        if ed is not None:
            if 0 <= ed <= 2:
                cat_sc += 30.0   # imminent earnings = binary event
            elif ed == 3:
                cat_sc += 20.0
            elif 4 <= ed <= 7:
                cat_sc += 12.0
            elif -1 <= ed < 0:
                cat_sc += 15.0   # just reported, still in motion

        if "fda" in tags:
            cat_sc += 25.0       # FDA binary event, often explosive
        if "buyout" in tags:
            cat_sc += 25.0       # M&A premium = instant catalyst
        if "partnership" in tags:
            cat_sc += 15.0
        if "legal" in tags:
            cat_sc += 10.0       # verdict risk, can go either way
        if "squeeze" in tags:
            cat_sc += 10.0
        if "breakout" in tags:
            cat_sc += 8.0
        if "geopolitical" in tags:
            cat_sc += 6.0
        if "rate" in tags:
            cat_sc += 5.0
        if "earnings" in tags and ed is None:
            cat_sc += 8.0       # earnings headlines without a clear date
        if "earn_growth" in tags:
            cat_sc += 20.0      # fundamental beat + news = strong momentum fuel

        # Days-to-cover bonus: >= 5 days = serious squeeze setup
        dtc = out["days_to_cover"]
        if dtc and dtc >= 10:
            cat_sc += 15.0
        elif dtc and dtc >= 5:
            cat_sc += 8.0

        # Bimodal event multiplier: elevates catalyst score across the board
        if out["bimodal_event"]:
            cat_sc = min(cat_sc * 1.25, 100.0)

        out["catalyst_score"] = clamp(cat_sc)

    except Exception:
        pass
    return out


# ----------------------------------------------------------------------------
# Signal engine
# ----------------------------------------------------------------------------
def ignition_watch_fields(r, rank=None) -> dict:
    """Every Ignition chart field worth keeping on the watchlist.

    Built from the scan result, not from whichever columns happen to be
    on screen, so Compact view saves the same card as the full table.
    """
    if not isinstance(r, dict):
        return {}
    fuel = r.get("fuel") or {}

    def _num(v, nd=None):
        try:
            x = float(v)
        except (TypeError, ValueError):
            return None
        if x != x:
            return None
        return round(x, nd) if nd is not None else x

    spf = fuel.get("short_pct_float")
    row = {
        "#": rank,
        "Score": _num(r.get("score"), 1),
        "NightlyRank": _num(r.get("pre_rank"), 0),
        "Ignition": _num(r.get("ignition_score"), 1),
        "Fuel": _num(r.get("fuel_score"), 1),
        "Price": _num(r.get("price"), 2),
        "Chg %": _num(r.get("chg_pct"), 2),
        "RVOL": _num(r.get("rvol"), 2),
        "Surge": _num(r.get("surge"), 2),
        "Vel %/5m": _num(r.get("velocity"), 2),
        "Accel": _num(r.get("accel"), 2),
        "Gap %": _num(r.get("gap_pct"), 2),
        "VWAP+": "Y" if r.get("above_vwap") else "",
        "HOD": "NEW" if r.get("new_hod") else ("near" if r.get("near_hod") else ""),
        "RSI5": _num(r.get("rsi5"), 0),
        "Short%Flt": round(float(spf) * 100, 1) if spf else None,
        "InsiderNet$": fuel.get("insider_net_buy_usd"),
        "News48h": fuel.get("news_count_48h"),
        "Signals": ", ".join(str(x) for x in (r.get("reasons") or [])[:8]),
    }
    tags = fuel.get("catalyst_tags") or []
    if tags:
        row["Catalysts"] = ", ".join(str(t) for t in tags[:8])
    if r.get("igniting"):
        row["Igniting"] = True
    if r.get("gap_reversal"):
        row["Gap reversal"] = True
    if r.get("macd_cross"):
        row["MACD cross"] = True
    if r.get("vwap_cross"):
        row["VWAP cross"] = True
    return row


def _fuel_from_dump(ticker: str) -> dict:
    """Fuel fields already on the nightly tape. No Yahoo round-trip."""
    out = {
        "short_pct_float": None, "float_shares": None,
        "insider_net_buy_usd": 0.0, "insider_buys": 0, "insider_sells": 0,
        "news_count_48h": 0, "news_sentiment": 0, "latest_headline": "",
        "high_52w": None, "name": ticker, "target_mean": None,
        "earnings_days": None, "days_to_cover": None, "inst_pct": None,
        "sector": "", "catalyst_tags": [], "catalyst_score": 0.0,
        "bimodal_event": False, "catalyst_suppressed": [],
        "earnings_surprise": None, "data_issues": [],
    }
    seed = _dump_seed(ticker)
    for k in ("short_pct_float", "float_shares", "high_52w", "name",
              "target_mean", "days_to_cover", "sector", "inst_pct"):
        v = seed.get(k)
        if v in (None, ""):
            continue
        if k == "name" or out.get(k) in (None, ""):
            out[k] = v
    ed = seed.get("earnings_date")
    if ed is not None:
        try:
            import cascade_engine as ce
            today = ce._ny_calendar_date()
        except Exception:
            today = datetime.now().date()
        try:
            out["earnings_days"] = (ed - today).days
        except Exception:
            pass
    return out


def compute_signals(ticker: str, quick: bool = False) -> dict:
    """Returns a dict of raw signals, sub-scores and the composite score.

    quick=True skips the Yahoo news and insider pass. The wide dump scan
    uses that so only the minute bars hit the network.
    """
    s = {
        "ticker": ticker, "price": None, "chg_pct": None,
        "rvol": 0.0, "surge": 0.0, "velocity": 0.0, "accel": 0.0,
        "above_vwap": False, "vwap_cross": False, "new_hod": False,
        "near_hod": False, "rsi5": None, "macd_cross": False,
        "macd_bull": False, "ignition_score": 0.0, "fuel_score": 0.0,
        "score": 0.0, "igniting": False, "gap_reversal": False,
        "gap_pct": 0.0, "reasons": [], "error": None,
    }

    m1, m5 = fetch_intraday(ticker)
    daily = fetch_daily(ticker)
    fuel = _fuel_from_dump(ticker) if quick else fetch_fuel(ticker)
    s["fuel"] = fuel

    live = m1 is not None and len(m1) >= 6
    daily_ok = daily is not None and len(daily) >= 5
    if not live and daily_ok:
        s["price"] = float(daily["Close"].iloc[-1])
        if len(daily) >= 2:
            prev = float(daily["Close"].iloc[-2])
            s["chg_pct"] = (s["price"] / prev - 1.0) * 100.0 if prev else None
        s["rvol"] = _daily_rvol(daily)
        s["reasons"].append("nightly dump daily — no live 1m bars")
        if s["rvol"]:
            s["reasons"].append("dump RVOL (5d/63d)")
    elif not live or not daily_ok:
        s["error"] = "no data"
        return s

    if live:
        close = m1["Close"]
        s["price"] = float(close.iloc[-1])

        # --- Date-aware previous close ------------------------------------
        # Alpaca and Yahoo differ on whether the last daily bar is today's
        # partial bar. Select the last bar strictly BEFORE the intraday
        # session date instead of blindly using iloc[-2].
        session_date = m1.index[-1].date()
        try:
            prior = daily[daily.index.date < session_date]
        except Exception:
            prior = daily.iloc[:-1] if len(daily) >= 2 else daily
        if len(prior) >= 1:
            prev_close = float(prior["Close"].iloc[-1])
        else:
            prev_close = float(daily["Close"].iloc[-1])
        s["chg_pct"] = (s["price"] / prev_close - 1.0) * 100.0 if prev_close else None

        # --- RVOL: cumulative volume today vs trailing average, curve-adjusted ---
        # Baseline uses only completed prior days (date-aware, never today's
        # partial bar). Adaptive window: up to 20 days, fewer for new listings.
        base = prior if len(prior) >= 5 else daily.iloc[:-1]
        win = min(20, len(base))
        avg_daily_vol = float(base["Volume"].iloc[-win:].mean()) if win > 0 else 0.0
        cum_vol = float(m1["Volume"].sum())
        # True elapsed minutes from bar timestamps — illiquid tickers have gaps
        # in their 1m bars, so len(m1) undercounts and would inflate RVOL.
        try:
            elapsed = int((m1.index[-1] - m1.index[0]).total_seconds() // 60) + 1
            elapsed = max(elapsed, len(m1), 1)
        except Exception:
            elapsed = max(len(m1), 1)
        expected = avg_daily_vol * expected_vol_fraction(elapsed)
        s["rvol"] = cum_vol / expected if expected > 0 else 0.0

        # --- Opening gap vs yesterday's close ---
        open_px = float(m1["Open"].iloc[0])
        s["gap_pct"] = (open_px / prev_close - 1.0) * 100.0 if prev_close else 0.0

        # --- Bar-level surge: last 3 one-minute bars vs session average bar ---
        avg_bar = float(m1["Volume"].iloc[:-3].mean()) if len(m1) > 6 else float(m1["Volume"].mean())
        last3 = float(m1["Volume"].iloc[-3:].mean())
        s["surge"] = last3 / avg_bar if avg_bar > 0 else 0.0

        # --- Velocity and acceleration on 1m closes ---
        if len(close) >= 11:
            vel_now = (close.iloc[-1] / close.iloc[-6] - 1.0) * 100.0
            vel_prev = (close.iloc[-6] / close.iloc[-11] - 1.0) * 100.0
            s["velocity"] = float(vel_now)
            s["accel"] = float(vel_now - vel_prev)
        else:
            s["velocity"] = (close.iloc[-1] / close.iloc[0] - 1.0) * 100.0

        # --- VWAP ---
        vw = vwap(m1)
        s["above_vwap"] = bool(close.iloc[-1] > vw.iloc[-1])
        if len(close) >= 6:
            was_below = bool((close.iloc[-6:-1] < vw.iloc[-6:-1]).any())
            s["vwap_cross"] = s["above_vwap"] and was_below

        # --- High of day ---
        hod = float(m1["High"].max())
        recent_high = float(m1["High"].iloc[-3:].max())
        s["new_hod"] = recent_high >= hod * 0.9999
        s["near_hod"] = s["price"] >= hod * 0.995

        # --- RSI / MACD on 5m bars ---
        if m5 is not None and len(m5) > 30:
            r = rsi(m5["Close"])
            s["rsi5"] = float(r.iloc[-1])
            macd_line, sig_line = macd(m5["Close"])
            s["macd_bull"] = bool(macd_line.iloc[-1] > sig_line.iloc[-1])
            if len(macd_line) >= 4:
                s["macd_cross"] = s["macd_bull"] and bool(
                    (macd_line.iloc[-4:-1] <= sig_line.iloc[-4:-1]).any()
                )
        if not s["rvol"]:
            s["rvol"] = _daily_rvol(daily)

    # ------------------------------------------------------------------
    # IGNITION sub-score (0-100)
    # ------------------------------------------------------------------
    rvol_sc = clamp(s["rvol"] / 5.0 * 100.0)
    surge_sc = clamp(s["surge"] / 4.0 * 100.0)
    vel_sc = clamp(s["velocity"] / 1.0 * 100.0) if s["velocity"] > 0 else 0.0
    acc_sc = clamp(s["accel"] / 0.7 * 100.0) if s["accel"] > 0 else 0.0
    if s["vwap_cross"]:
        vwap_sc = 100.0
    elif s["above_vwap"]:
        vwap_sc = 60.0
    else:
        vwap_sc = 0.0
    if s["new_hod"]:
        hod_sc = 100.0
    elif s["near_hod"]:
        hod_sc = 70.0
    else:
        hod_sc = 0.0
    if s["rsi5"] is None:
        rsi_sc = 0.0
    elif 55 <= s["rsi5"] <= 75:
        rsi_sc = 100.0
    elif s["rsi5"] > 75:
        rsi_sc = 70.0  # strong but stretched
    elif s["rsi5"] >= 50:
        rsi_sc = 60.0
    else:
        rsi_sc = clamp(s["rsi5"])
    if s["macd_cross"]:
        macd_sc = 100.0
    elif s["macd_bull"]:
        macd_sc = 60.0
    else:
        macd_sc = 0.0

    s["ignition_score"] = (
        0.25 * rvol_sc + 0.15 * surge_sc + 0.15 * vel_sc + 0.10 * acc_sc
        + 0.10 * vwap_sc + 0.10 * hod_sc + 0.075 * rsi_sc + 0.075 * macd_sc
    )

    # ------------------------------------------------------------------
    # FUEL sub-score (0-100)
    # ------------------------------------------------------------------
    spf = fuel.get("short_pct_float")
    short_sc = clamp((spf or 0) * 100.0 / 20.0 * 100.0) if spf else 0.0

    nb = fuel.get("insider_net_buy_usd", 0.0)
    buys = fuel.get("insider_buys", 0)
    if nb > 1_000_000:
        ins_sc = 100.0
    elif nb > 100_000:
        ins_sc = 75.0
    elif nb > 0 or buys > 0:
        ins_sc = 50.0
    elif nb < -1_000_000:
        ins_sc = 0.0
    else:
        ins_sc = 20.0

    nc = fuel.get("news_count_48h", 0)
    ns = fuel.get("news_sentiment", 0)
    news_sc = clamp(min(nc, 6) / 6.0 * 70.0 + max(ns, 0) * 10.0)

    fl = fuel.get("float_shares")
    if fl is None:
        float_sc = 30.0
    elif fl < 20e6:
        float_sc = 100.0
    elif fl < 50e6:
        float_sc = 80.0
    elif fl < 150e6:
        float_sc = 60.0
    elif fl < 500e6:
        float_sc = 40.0
    else:
        float_sc = 20.0

    h52 = fuel.get("high_52w")
    if h52 and s["price"]:
        dist = (h52 - s["price"]) / h52 * 100.0
        if dist <= 5:
            h52_sc = 100.0
        elif dist <= 15:
            h52_sc = 70.0
        elif dist <= 30:
            h52_sc = 40.0
        else:
            h52_sc = 15.0
    else:
        h52_sc = 30.0

    s["fuel_score"] = (
        0.18 * short_sc + 0.18 * ins_sc + 0.18 * news_sc
        + 0.08 * float_sc + 0.12 * h52_sc
        + 0.26 * clamp(fuel.get("catalyst_score", 0.0))
    )

    s["score"] = 0.6 * s["ignition_score"] + 0.4 * s["fuel_score"]

    # ------------------------------------------------------------------
    # Direction-aware flags. The same live footprint (RVOL + surge +
    # velocity + HOD/VWAP trigger) means different things depending on the
    # day's tape:
    #   IGNITING     = footprint fires on a flat/up day -> fresh momentum leg
    #   GAP REVERSAL = footprint fires while the stock is down hard on the
    #                  day or gapped down big -> a bounce attempt inside a
    #                  selloff (tradable, but a different and riskier trade)
    # ------------------------------------------------------------------
    footprint = (
        s["rvol"] >= 2.0
        and s["surge"] >= 2.0
        and s["velocity"] > 0
        and (s["new_hod"] or s["vwap_cross"])
    )
    chg = s["chg_pct"] if s["chg_pct"] is not None else 0.0
    gap = s.get("gap_pct", 0.0) or 0.0
    down_tape = chg <= -4.0 or gap <= -4.0
    s["igniting"] = footprint and not down_tape
    s["gap_reversal"] = footprint and down_tape

    # Human-readable reasons
    if s["rvol"] >= 2:
        s["reasons"].append(f"RVOL {s['rvol']:.1f}x")
    if s["surge"] >= 2:
        s["reasons"].append(f"vol surge {s['surge']:.1f}x")
    if s["vwap_cross"]:
        s["reasons"].append("VWAP reclaim")
    if s["new_hod"]:
        s["reasons"].append("new HOD")
    if s["macd_cross"]:
        s["reasons"].append("MACD cross")
    if s["velocity"] > 0.5:
        s["reasons"].append(f"+{s['velocity']:.2f}% / 5min")
    if s["gap_reversal"]:
        s["reasons"].insert(0, f"day {chg:+.1f}% - bounce attempt")
    if spf and spf >= 0.15:
        s["reasons"].append(f"short float {spf*100:.0f}%")
    if nb > 0:
        s["reasons"].append("insider buying")
    if nc >= 2:
        s["reasons"].append(f"{nc} headlines 48h")

    # Catalyst tags as readable reasons
    tag_labels = {
        "earnings": f"earnings in {fuel.get('earnings_days')}d" if fuel.get("earnings_days") is not None else "earnings news",
        "fda": "FDA event",
        "legal": "legal catalyst",
        "buyout": "M&A/buyout",
        "partnership": "partnership",
        "squeeze": "squeeze setup",
        "breakout": "breakout news",
        "geopolitical": "geopolitical",
        "rate": "rate catalyst",
    }
    for tag in (fuel.get("catalyst_tags") or []):
        label = tag_labels.get(tag)
        if label:
            s["reasons"].append(label)
    if fuel.get("bimodal_event"):
        s["reasons"].append("BIMODAL EVENT")
    dtc = fuel.get("days_to_cover")
    if dtc and dtc >= 10:
        s["reasons"].append(f"squeeze extreme ({dtc}d)")
    elif dtc and dtc >= 7:
        s["reasons"].append(f"short fuel high ({dtc}d)")
    elif dtc and dtc >= 5:
        s["reasons"].append(f"short fuel mod ({dtc}d)")

    return s


def scan_tickers_parallel(ticker_list, progress_cb=None, max_workers=12, quick=False):
    """Scan many tickers concurrently using a thread pool.

    compute_signals is a pure function whose results are cached by
    @st.cache_data — which is thread-safe — so running it across threads
    is safe. The slow part of each call is network I/O (Alpaca + yfinance),
    which releases the GIL, so threads give a near-linear speedup for the
    network-bound scan. Cache hits return instantly.

    progress_cb(done_count, total, last_ticker) is called as each result
    arrives so the UI can show live progress. Results preserve no order
    here — the caller sorts by score afterwards anyway.
    """
    total = len(ticker_list)
    if total == 0:
        return []
    results = []
    # Cap workers so we don't hammer the API past its rate limits.
    workers = min(max_workers, total)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(compute_signals, t, quick): t for t in ticker_list}
        done = 0
        for fut in as_completed(futures):
            t = futures[fut]
            try:
                results.append(fut.result())
            except Exception as e:
                results.append({
                    "ticker": t, "error": str(e), "score": 0.0,
                    "igniting": False, "gap_reversal": False,
                    "reasons": [], "fuel": {},
                })
            done += 1
            if progress_cb:
                progress_cb(done, total, t)
    return results



def _hub_sec(title, color, sub=""):
    small = f"<small>{sub}</small>" if sub else ""
    st.markdown(
        f'<div class="hub-sec lg" style="--sc:{color}">{title}{small}</div>',
        unsafe_allow_html=True)


_IG_SRC_PRESET = "Preset / Custom"
_IG_SRC_WATCH = "Stock Lookup watchlist"
_IG_SRC_DUMP = "Scan over 5000 stocks"
_IG_FEED_CAP = 250


def _watchlist_tickers():
    """Tickers currently on the Stock Lookup watchlist, newest list order."""
    try:
        import cascade_engine as ce
        rows = ce.watchlist_load() or []
    except Exception:
        return []
    out, seen = [], set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        tk = str(row.get("ticker") or row.get("Ticker") or "").strip().upper()
        if tk and tk not in seen:
            seen.add(tk)
            out.append(tk)
    return out


def _scanner_feed_lists():
    """Scanner result lists registered this session for Ignition to run."""
    bag = st.session_state.get("ig_feed_lists")
    if not isinstance(bag, dict):
        return {}
    feeds = {}
    for label, tickers in bag.items():
        name = str(label or "").strip()
        if not name:
            continue
        clean, seen = [], set()
        for raw in tickers or []:
            tk = str(raw).strip().upper()
            if tk and tk not in seen and tk.lower() not in ("nan", "none", ""):
                seen.add(tk)
                clean.append(tk)
        if clean:
            feeds[name] = clean
    return feeds


def _ig_dump_count() -> int:
    """How many names the nightly dump actually holds."""
    try:
        import cascade_engine as ce
        _panel, tickers, *_rest = ce.load_dump_panel()
        return len(tickers) if tickers is not None else 0
    except Exception:
        return 0


def _source_option_label(option, feeds, watch_n):
    if option == _IG_SRC_DUMP:
        n = _ig_dump_count()
        if n:
            return f"{option} · {n:,} names"
    if option == _IG_SRC_WATCH:
        unit = "name" if watch_n == 1 else "names"
        return f"{option} · {watch_n} {unit}"
    tickers = feeds.get(option) or []
    if tickers:
        n = len(tickers)
        unit = "name" if n == 1 else "names"
        return f"{option} · {n} {unit}"
    return option


def render_ignition_scanner_tab(render_detail=None):
    """Scan Hub tab — IGNITION momentum scanner.

    Controls render immediately. The live scan (Alpaca/Yahoo per ticker)
    runs only after you hit **Scan**. Results stay until the next Scan.
    Pass render_detail(ticker) from Money Maker so the pick uses the same
    chart / cards / company profile as TOP20, Apex, and ShakeOut.
    """
    # Card/banner CSS only — skip page/tab chrome that would restyle Money
    # Weather. The .stTabs rules below are vestigial here: this module never
    # calls st.tabs() itself, so — unscoped — they were leaking onto every
    # tab bar in the host app (Cascade Map, Stock Lookup, Hybrid Screener,
    # etc.), which is the amber "box" that kept reappearing around whichever
    # tab was selected anywhere in Money Weather. Strip them entirely here.
    _css = CUSTOM_CSS
    for _drop in (
        "html, body, [class*=\"css\"]  { font-family: 'Plus Jakarta Sans', sans-serif; }\n.stApp                       { background: #07111f; }\n\n"
        "h1, h2, h3 { font-family: 'Rajdhani', sans-serif !important;\n"
        "             letter-spacing: 0.8px; color: #ffffff; }\n",
        "/* ── Streamlit widget overrides ───────────────────────────────────── */\n"
        ".stTabs [data-baseweb=\"tab-list\"] {\n"
        "    background: #07111f; border-radius: 10px; gap: 4px;\n"
        "    padding: 4px; border: 1px solid #1e3a5f; }\n"
        ".stTabs [data-baseweb=\"tab\"] {\n"
        "    color: #7a9ab8; font-family: 'Rajdhani', sans-serif;\n"
        "    font-weight: 700; font-size: 15px; letter-spacing: 1px;\n"
        "    text-transform: uppercase; border-radius: 8px;\n"
        "    padding: 8px 20px; border: 1px solid transparent;\n"
        "    transition: all 0.15s; }\n"
        ".stTabs [data-baseweb=\"tab\"]:hover {\n"
        "    color: #f5a623; background: #0d1e33; border-color: #1e3a5f; }\n"
        ".stTabs [aria-selected=\"true\"] {\n"
        "    color: #f5a623 !important; background: #0d1e33 !important;\n"
        "    border: 1px solid #f5a623 !important;\n"
        "    box-shadow: 0 0 10px rgba(245,166,35,0.2); }\n"
        ".stTabs [data-baseweb=\"tab\"]:focus,\n"
        ".stTabs [data-baseweb=\"tab\"]:focus-visible {\n"
        "    outline: none !important; }\n"
        ".stTabs [data-baseweb=\"tab-highlight\"],\n"
        ".stTabs [data-baseweb=\"tab-border\"] {\n"
        "    display: none !important; }\n"
        ".stTabs [data-baseweb=\"tab-panel\"] { background: transparent; }\n\n",
    ):
        _css = _css.replace(_drop, "")
    st.markdown(_css, unsafe_allow_html=True)
    _look = str(st.session_state.get("mw_look") or "")
    if _look == "Fortune":
        _ig_bg, _ig_card, _ig_ink, _ig_muted, _ig_line, _ig_metal = (
            "#FFFCF6", "#F6F1E7", "#5C3A1A", "#5C5346", "#E3D5BE", "#8A6A2F")
    elif _look == "Private Bank":
        _ig_bg, _ig_card, _ig_ink, _ig_muted, _ig_line, _ig_metal = (
            "#0C1424", "#121C30", "#E4C77B", "#C0C0C0", "#C6A15B", "#C6A15B")
    else:
        _ig_bg = ""
    if _ig_bg:
        st.markdown(
            f"""<style>
.hub-sec, .hub-sec small, .hub-title, .hub-title-pop,
.ctick, .ctile-val, .ctile-lbl, .ctile-sub, .csub, .cscore,
.ref-table td, .ref-table .trm, .ref-table .lvl, .ref-table .mng,
.alert-row, .fuel-tag, .dtc-gauge, .sidebar-section,
h1, h2, h3, .stCaption, [data-testid="stCaptionContainer"],
[data-testid="stCaptionContainer"] p, [data-testid="stCaptionContainer"] span {{
  color: {_ig_ink} !important;
  text-shadow: none !important;
}}
.hub-title, .hub-sec, .hub-title-pop, .crow, .ctile, .fuel-tag,
.alert-row, .dtc-gauge, .ignite-banner, .ignite-banner.rev {{
  background: {_ig_card} !important;
  border-color: {_ig_line} !important;
  box-shadow: none !important;
}}
.cflag, .cflag.rev, .stSuccess, .stInfo {{
  color: {_ig_metal} !important;
  border-color: {_ig_metal} !important;
  background: {_ig_card} !important;
}}
</style>""",
            unsafe_allow_html=True)

    APP_VERSION = "v3.10"
    last_scan = st.session_state.get("ig_last_scan_time", "--:--:--")
    st.markdown(
        "<div style='display:flex;align-items:center;gap:14px;margin-bottom:8px'>"
        "<svg width='44' height='44' viewBox='0 0 72 72' fill='none' "
        "xmlns='http://www.w3.org/2000/svg'>"
        "<polyline points='8,36 18,36 24,16 30,56 38,26 44,46 50,36 64,36' "
        "stroke='#C8F542' stroke-width='4' stroke-linecap='round' "
        "stroke-linejoin='round' fill='none'/>"
        "<circle cx='36' cy='36' r='4' fill='#C8F542'/>"
        "</svg>"
        f"<div>"
        f"<div style='font-family:Space Mono,monospace;font-size:12px;color:#7a9ab8'>{APP_VERSION}"
        f"{' · last scan ' + last_scan if last_scan != '--:--:--' else ''}</div>"
        f"<div style='font-family:Rajdhani,sans-serif;font-size:22px;font-weight:700;"
        f"color:#C8F542;letter-spacing:1px;line-height:1.1'>STOCKS IN THE MONEY ZONE</div>"
        f"</div>"
        "</div>",
        unsafe_allow_html=True,
    )

    _hub_sec("1 · Run", "#A78BFA", "nothing fetches until you scan")
    with st.container(border=True, key="ig_run_box"):
        col_refresh, col_status = st.columns([1, 4])
        with col_refresh:
            refresh_clicked = st.button(
                "🚀 Scan",
                type="primary",
                key="ig_scan",
                help="Run the live ignition scan. Nothing is fetched until you hit this.",
                use_container_width=True,
            )
        with col_status:
            scan_count = len(st.session_state.get("ig_last_results", []))
            if scan_count:
                st.markdown(
                    f"<div style='padding:8px 0;font-family:Space Mono,monospace;font-size:12px;"
                    f"color:#7a9ab8'>{scan_count} tickers scanned</div>",
                    unsafe_allow_html=True,
                )
    ig_progress_slot = st.empty()

    _hub_sec("2 · Watchlist", "#7FD4FF",
             "a preset, your watchlist, or a scanner list")
    with st.container(border=True, key="ig_watch_box"):
        all_presets_mode = st.toggle(
            "Scan ALL presets",
            value=False,
            key="ig_all_presets_mode",
            help="Combines every ticker across all 8 sector presets into one scan "
                 "and shows the top N results by Score. Great for finding the single "
                 "best opportunity across your entire watchlist right now.",
        )

        feeds = _scanner_feed_lists()
        watch_tks = _watchlist_tickers()
        source_opts = [_IG_SRC_PRESET, _IG_SRC_WATCH, _IG_SRC_DUMP] + list(feeds)
        cur_src = st.session_state.get("ig_source")
        if cur_src not in source_opts:
            st.session_state["ig_source"] = _IG_SRC_PRESET
        source = st.radio(
            "Watchlist source",
            source_opts,
            index=0,
            disabled=all_presets_mode,
            key="ig_source",
            format_func=lambda opt: _source_option_label(opt, feeds, len(watch_tks)),
            help="Preset / Custom: a sector list. Stock Lookup watchlist: every "
                 "name on your saved list. Scan over 5000 stocks: the nightly "
                 "tape is ranked on this machine, then only a short list gets "
                 "live minute bars. After you run another scanner, its list "
                 "shows up here.",
        )

        screener_mode = False
        screener_url = SCREENER_URL_DEFAULT
        pool_size = 40
        min_price = 1.0
        if all_presets_mode:
            # Build deduplicated mega-list across all 8 presets, excluding ETFs
            seen, all_combined = set(), []
            for tkrs in PRESETS.values():
                for t in [x.strip().upper() for x in tkrs.split(",") if x.strip()]:
                    if t not in seen and t not in ALL_PRESETS_ETF_EXCLUDE:
                        seen.add(t)
                        all_combined.append(t)
            tickers = all_combined
            st.caption(
                f"ALL PRESETS: {len(tickers)} stocks across "
                f"{len(PRESETS)} sectors (ETFs excluded)."
            )
        elif source == _IG_SRC_DUMP:
            screener_mode = True
            min_price = st.number_input(
                "Min price filter", value=1.0, step=0.5,
                key="ig_min_price",
                help="Excludes stocks below this price from the candidate pool.",
            )
            tickers = []
            _dump_n = _ig_dump_count()
            if _dump_n:
                st.caption(
                    f"Nightly dump has {_dump_n:,} names. They are ranked here "
                    "from daily volume and the size of the move. Only the "
                    "candidate pool below gets live minute bars."
                )
            else:
                st.caption("The nightly tape is ranked locally. Live bars run only when you hit Scan.")
        elif source == _IG_SRC_WATCH:
            tickers = watch_tks[:_IG_FEED_CAP]
            if not watch_tks:
                st.caption("Watchlist is empty — save names from Stock Lookup "
                           "or any scanner, then Scan.")
            elif len(watch_tks) > _IG_FEED_CAP:
                st.caption(
                    f"Stock Lookup watchlist · first {_IG_FEED_CAP} of "
                    f"{len(watch_tks)} names.")
            else:
                st.caption(f"Stock Lookup watchlist · {len(tickers)} names.")
        elif source in feeds:
            raw_tks = feeds[source]
            tickers = raw_tks[:_IG_FEED_CAP]
            extra = (f" First {_IG_FEED_CAP} of {len(raw_tks)}."
                     if len(raw_tks) > _IG_FEED_CAP else "")
            st.caption(
                f"Using the latest {source} list ({len(tickers)} names). "
                f"Run that scanner again to refresh.{extra}")
        else:
            preset_names = ["Custom"] + list(PRESETS.keys())
            # Pick a random sector on very first load (not on every rerun)
            if "ig_initial_preset_idx" not in st.session_state:
                st.session_state["ig_initial_preset_idx"] = random.randint(1, len(preset_names) - 1)
            preset = st.selectbox(
                "Sector preset",
                preset_names,
                index=st.session_state["ig_initial_preset_idx"],
                help="Select a sector to scan, or choose Custom to enter your own tickers.",
                key="ig_sector_preset",
            )
            # Update stored index so switching presets doesn't snap back on rerun
            st.session_state["ig_initial_preset_idx"] = preset_names.index(preset)
            if preset == "Custom":
                tickers_raw = st.text_area(
                    "Tickers (comma separated)",
                    value="CCJ,SMR,NNE,OKLO,LEU,EU,UUUU,UROY,GEV,CEG",
                    height=90,
                    key="ig_custom_tickers",
                )
                tickers = [t.strip().upper() for t in re.split(r"[,\s]+", tickers_raw) if t.strip()][:250]
            else:
                tickers = [t.strip().upper() for t in PRESETS[preset].split(",") if t.strip()]

    _hub_sec("3 · Scan settings", "#C8F542", "how many names and the alert line")
    with st.container(border=True, key="ig_settings_box"):
        top_n = st.slider(
            "Results to show", 5, 30, 10,
            key="ig_top_n",
            help="How many stocks to display after the scan, ranked by Score. "
                 "Set to 5 for the hottest only, 30 for a full board.",
        )
        alert_threshold = st.slider(
            "Alert score threshold", 40, 95, 65,
            key="ig_alert_th",
            help="A ticker is flagged the first time its overall Score crosses this "
                 "line each day. IGNITING flags fire regardless of this threshold "
                 "when all live conditions confirm at once.",
        )
        st.toggle(
            "Shortages",
            key="ig_shortage",
            help="Scan only companies in a scarce market: grid equipment, "
                 "gas turbines, memory and storage, construction trades, "
                 "housing, home and elder care, clinical care, and child care.",
        )
        if screener_mode:
            pool_cap = 80
            _saved_pool = int(st.session_state.get("ig_pool_size") or 0)
            if (_saved_pool < 20 or _saved_pool > pool_cap
                    or not st.session_state.get("ig_pool_fast")):
                st.session_state["ig_pool_size"] = 40
                st.session_state["ig_pool_fast"] = True
            pool_size = st.slider(
                "Live scan list",
                min_value=20,
                max_value=pool_cap,
                key="ig_pool_size",
                help="The whole nightly tape is ranked on this machine first. "
                     "Only this many leaders get live minute bars. 40 is the "
                     "fast default. 80 is the longest live pass.",
            )
    view_mode = "Compact (phone)"
    show_all_cols = False
    popup_alerts_on = False
    notify_on = False

    if "ig_alerts" not in st.session_state:
        st.session_state["ig_alerts"] = []
    if "ig_alerted" not in st.session_state:
        st.session_state["ig_alerted"] = set()

    should_scan = bool(refresh_clicked)

    if should_scan and not screener_mode and not tickers:
        st.warning("No tickers on this list. Pick another source or fill the watchlist.")
        should_scan = False

    if should_scan:
        if screener_mode:
            try:
                day_key = datetime.now().strftime("%Y-%m-%d")
                tickers, candidates, meta = screener_watchlist(
                    screener_url, pool_size, float(min_price), day_key
                )
                st.session_state["ig_screener_pre"] = candidates
                st.session_state["ig_screener_screened"] = int(
                    (meta or {}).get("n_screened") or 0)
                _screened_n = int((meta or {}).get("n_screened") or 0)
                st.caption(
                    f"Ranked {_screened_n:,} names on the nightly tape. "
                    f"Live scan: {len(tickers)}."
                )
            except Exception as e:
                st.error(f"Could not load nightly dump: {e}")
                tickers = []
        if st.session_state.get("ig_shortage"):
            _allow = set()
            try:
                import cascade_engine as _ce_sh
                _allow = _ce_sh.shortage_tickers()
            except Exception:
                _allow = set()
            if not _allow:
                st.caption("Shortages needs the nightly dump's company descriptions. "
                           "Nothing was removed.")
            else:
                _n0 = len(tickers or [])
                tickers = [t for t in (tickers or [])
                           if str(t).strip().upper() in _allow]
                if not tickers:
                    st.warning("Shortages kept none of the names on this list.")
                elif len(tickers) != _n0:
                    st.caption(
                        f"Shortages kept {len(tickers)} of {_n0} "
                        f"{'name' if _n0 == 1 else 'names'}.")
        if not tickers:
            ig_progress_slot.empty()
            results = st.session_state.get("ig_last_results") or []
        else:
            current_watchlist_key = ",".join(sorted(tickers))
            bar = ig_progress_slot.progress(0.0, text="Scanning…")

            def _scan_progress(done, total, last_t):
                n = max(int(total), 1)
                bar.progress(min(done / n, 1.0), text=f"Scanning… ({done}/{total})")

            _warm_data_chain()
            results = scan_tickers_parallel(
                tickers, progress_cb=_scan_progress, quick=bool(screener_mode))
            ig_progress_slot.empty()
            st.session_state["ig_last_results"] = results
            st.session_state["ig_last_scan_time"] = datetime.now().strftime("%H:%M:%S")
            st.session_state["ig_last_watchlist_key"] = current_watchlist_key
    else:
        results = st.session_state.get("ig_last_results") or []

    ok = [r for r in results if not r.get("error")]
    failed = [r["ticker"] for r in results if r.get("error")]
    ok.sort(key=lambda r: r["score"], reverse=True)

    # Apply top-N limit (screener mode, all-presets mode, and normal mode all use it)
    never_scanned = "ig_last_results" not in st.session_state
    if results:
        if screener_mode:
            scanned_n = len(ok)
            pre_ranks = st.session_state.get("ig_screener_pre")
            if pre_ranks is not None:
                ok = [dict(r) for r in ok[:top_n]]
                for r in ok:
                    if r["ticker"] in pre_ranks.index:
                        r["pre_rank"] = float(pre_ranks[r["ticker"]])
            else:
                ok = ok[:top_n]
            _screened_n = int(st.session_state.get("ig_screener_screened") or 0)
            _screened_txt = (f"Ranked {_screened_n:,} names locally, then "
                             if _screened_n else "Ranked the nightly tape, then ")
            st.caption(
                f"{_screened_txt}live-scanned {scanned_n}. "
                f"Showing the top {top_n} by ignition score."
            )
        else:
            ok = ok[:top_n]
            if all_presets_mode:
                st.caption(
                    f"All Presets: scanned {len(results)} stocks across "
                    f"{len(PRESETS)} sectors (ETFs excluded), showing top {top_n} by Score."
                )

    # Register new alerts (only on a fresh scan, not when reusing cached results)
    session_key = datetime.now().strftime("%Y%m%d")
    for r in (ok if should_scan else []):
        key = f"{session_key}:{r['ticker']}"
        if (r["igniting"] or r["gap_reversal"] or r["score"] >= alert_threshold) and key not in st.session_state["ig_alerted"]:
            st.session_state["ig_alerted"].add(key)
            kind = "igniting" if r["igniting"] else ("reversal" if r["gap_reversal"] else "alert")
            st.session_state["ig_alerts"].insert(0, {
                "time": datetime.now().strftime("%H:%M:%S"),
                "ticker": r["ticker"],
                "score": round(r["score"]),
                "price": r["price"],
                "why": ", ".join(r["reasons"][:4]) or "score threshold",
                "kind": kind,
            })
            if popup_alerts_on:
                st.toast(f"{r['ticker']} {kind.upper()} {r['score']:.0f} — {', '.join(r['reasons'][:3])}")
            if notify_on:
                why = ", ".join(r["reasons"][:4]) or "score threshold"
                price_txt = f" @ ${r['price']:.2f}" if r.get("price") else ""
                if kind == "igniting":
                    send_ntfy(
                        f"IGNITING: {r['ticker']}{price_txt}",
                        f"Score {r['score']:.0f} | {why}",
                        priority="urgent", tags="fire",
                    )
                elif kind == "reversal":
                    send_ntfy(
                        f"GAP REVERSAL: {r['ticker']}{price_txt}",
                        f"Bounce attempt inside a selloff. Score {r['score']:.0f} | {why}",
                        priority="high", tags="warning",
                    )
                else:
                    send_ntfy(
                        f"{r['ticker']} alert{price_txt}",
                        f"Score {r['score']:.0f} | {why}",
                        priority="default",
                    )


    # ----------------------------------------------------------------------------
    # Stock Analyzer helpers (module-level to avoid re-definition on every rerun)
    # ----------------------------------------------------------------------------
    def az_pill(label, good):
        bg = "#0d2215" if good is True else ("#220d0d" if good is False else "#1a1500")
        col = "#3fbf7f" if good is True else ("#9E1B2F" if good is False else "#d0b040")
        bc  = "#1e6b35" if good is True else ("#a03535" if good is False else "#907020")
        return (f"<span style='display:inline-block;background:{bg};color:{col};"
                f"border:1px solid {bc};border-radius:4px;font-family:Space Mono,monospace;"
                f"font-size:11px;font-weight:500;padding:2px 9px;margin:2px 4px 2px 0'>{label}</span>")


    def az_tag(v, hi, lo, fmt="{:.2f}", suffix=""):
        try:
            fv = float(v)
            col = "#3fbf7f" if fv >= hi else ("#d0b040" if fv >= lo else "#9E1B2F")
            return f"<span style='font-family:Space Mono,monospace;color:{col}'>{fmt.format(fv)}{suffix}</span>"
        except Exception:
            return "--"


    def az_tag_inv(v, hi, lo, fmt="{:.2f}", suffix=""):
        try:
            fv = float(v)
            col = "#9E1B2F" if fv >= hi else ("#d0b040" if fv >= lo else "#3fbf7f")
            return f"<span style='font-family:Space Mono,monospace;color:{col}'>{fmt.format(fv)}{suffix}</span>"
        except Exception:
            return "--"


    def _az_esc(text):
        return (str(text).replace("&", "&amp;").replace("<", "&lt;")
                .replace(">", "&gt;").replace('"', "&quot;"))


    def metric_scale(value, vmin, vmax, good, ok, caption, higher=True, neg_bad=False):
        """Color band from Stock Lookup. Green is the good range."""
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
            zones = _band(ok, good, "rgba(208,176,64,.45)") + _band(good, vmax, "rgba(77,216,128,.5)")
        else:
            in_good = v <= good
            in_ok = v <= ok
            zones = _band(vmin, good, "rgba(77,216,128,.5)") + _band(good, ok, "rgba(208,176,64,.45)")
        if neg_bad and v < 0:
            in_good = in_ok = False
        color = "#3fbf7f" if in_good else ("#d0b040" if in_ok else "#9E1B2F")
        mark = _pct(0 if (neg_bad and v < 0) else v)
        cap = _az_esc(caption)
        return (
            f"<div title='{cap}' style='position:relative;height:12px;background:#122540;"
            f"border-radius:4px;overflow:hidden'>{zones}"
            f"<div style='position:absolute;left:calc({mark:.1f}% - 2px);top:0;width:4px;"
            f"height:12px;background:{color}'></div></div>"
            f"<div style='font-size:10px;color:#9aa8bd;margin-top:2px;line-height:1.2'>{cap}</div>"
        )


    def mrow(label, tooltip, value, scale=""):
        return (f"<tr style='border-bottom:1px solid #122540'>"
                f"<td style='padding:8px 10px;font-size:13px;color:#b0c8e8;width:34%'>"
                f"<span title='{tooltip}' style='cursor:help;border-bottom:1px dashed #1e3a5f'>{label}</span></td>"
                f"<td style='padding:8px 8px;font-size:13px;font-family:Space Mono,monospace;"
                f"color:#ffffff;width:28%;white-space:nowrap'>{value}</td>"
                f"<td style='padding:6px 8px;width:38%;vertical-align:middle'>{scale}</td></tr>")


    def az_section(title):
        tones = ("#7FD4FF", "#6EE7B7", "#F0A6FF", "#FFD15C",
                 "#A78BFA", "#FF8FA3", "#C8F542", "#C5D4FF")
        color = tones[sum(ord(c) for c in title) % len(tones)]
        st.markdown(
            f"<div style='font-family:Rajdhani,sans-serif;font-weight:800;font-size:13px;"
            f"letter-spacing:1px;text-transform:uppercase;color:{color};"
            f"border-left:4px solid {color};padding:2px 0 2px 10px;"
            f"margin:14px 0 8px'>{title}</div>",
            unsafe_allow_html=True)


    def pct_color(v):
        if v is None: return "--"
        col = "#3fbf7f" if v >= 0 else "#9E1B2F"
        return f"<span style='font-family:Space Mono,monospace;color:{col}'>{'+' if v >= 0 else ''}{v:.2f}%</span>"


    def render_eps_trend(eps_history, eps_forward=None, why="", source=""):
        """SVG bar chart of quarterly EPS (actual vs estimate) plus forward
        analyst projections. eps_history = oldest→newest historicals; eps_forward
        = forward consensus estimates (next qtr, qtr after, this yr, next yr)."""
        eps_forward = eps_forward or []
        if not eps_history and not eps_forward:
            st.caption(f"Quarterly EPS history unavailable — {why or 'no earnings records returned (thin coverage, ETF, or rate limit)'}")
            return

        # Build a combined timeline: historicals (bars) then forward (projected bars)
        # Each entry: {label, value, kind} where kind ∈ {actual, estimate_miss, projected}
        timeline = []
        for q in eps_history:
            if q["actual"] is not None:
                beat = q["surprise"]
                kind = "beat" if (beat is None or beat >= 0) else "miss"
                timeline.append({"label": (q["quarter"].split()[0] if q["quarter"] else ""),
                                 "value": q["actual"], "kind": kind, "est": q["estimate"]})
        # Forward — only quarterly periods on the chart (years would distort scale)
        def _fwd_q(f):
            if f.get("kind") == "y":
                return False
            if f.get("kind") == "q":
                return True
            p = str(f.get("period") or "")
            if p.upper().startswith("FY") or "Year" in p:
                return False
            return "Qtr" in p or p.startswith("Q+") or bool(
                re.search(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d{2,4}\b", p))
        def _fwd_lab(f):
            rd = str((f or {}).get("report_date") or "")
            if rd:
                try:
                    dt = pd.to_datetime(rd, errors="coerce")
                    if pd.notna(dt):
                        return f"{dt.strftime('%b')} {int(dt.day)}"
                except Exception:
                    pass
            p = str(f.get("period") or "")
            if p == "Next Qtr":
                return "Next Q"
            if p in ("Qtr After", "Q+2"):
                return "Q+2"
            m = re.match(r"([A-Za-z]{3})[a-z]*\s+(\d{1,2})(?:,\s*\d{2,4})?$", p)
            if m and int(m.group(2)) <= 31:
                return f"{m.group(1)} {int(m.group(2))}"
            m = re.match(r"([A-Za-z]{3})[a-z]*\s+(\d{2,4})", p)
            if m:
                return f"{m.group(1)} {m.group(2)[-2:]}"
            return p[:8]
        fwd_quarters = [f for f in eps_forward if _fwd_q(f)]
        for f in fwd_quarters:
            timeline.append({"label": _fwd_lab(f), "value": f["estimate"],
                             "kind": "projected", "est": None})

        if not timeline:
            st.caption(f"Quarterly EPS history unavailable — {why or 'no earnings records returned (thin coverage, ETF, or rate limit)'}")
            return

        n = len(timeline)
        W, H = max(320, min(720, 44 * n + 36)), 110
        pad_l, pad_r, pad_t, pad_b = 8, 8, 10, 22
        plot_w = W - pad_l - pad_r
        plot_h = H - pad_t - pad_b
        slot   = plot_w / n
        bar_w  = min(slot * 0.55, 26)

        vals = [t["value"] for t in timeline if t["value"] is not None]
        vals += [t["est"] for t in timeline if t.get("est") is not None]
        if not vals:
            st.caption(f"Quarterly EPS history unavailable — {why or 'no earnings records returned (thin coverage, ETF, or rate limit)'}")
            return
        vmax = max(max(vals), 0.0)
        vmin = min(min(vals), 0.0)
        vrange = (vmax - vmin) or 1.0

        def y_of(v):
            return pad_t + plot_h * (1 - (v - vmin) / vrange)

        zero_y = y_of(0.0)
        bars_svg, labels_svg = [], []
        for i, t in enumerate(timeline):
            cx = pad_l + slot * i + slot / 2
            # estimate tick for historicals
            if t.get("est") is not None:
                ey = y_of(t["est"])
                bars_svg.append(
                    f"<line x1='{cx-bar_w/2-2:.1f}' y1='{ey:.1f}' x2='{cx+bar_w/2+2:.1f}' "
                    f"y2='{ey:.1f}' stroke='#7a9ab8' stroke-width='1.5' stroke-dasharray='2,2'/>"
                )
            if t["value"] is not None:
                ay = y_of(t["value"])
                top = min(ay, zero_y)
                height = abs(ay - zero_y)
                if t["kind"] == "beat":
                    fill = "fill='#3fbf7f'"
                elif t["kind"] == "miss":
                    fill = "fill='#9E1B2F'"
                else:  # projected — amber, hatched/translucent to signal "future"
                    fill = "fill='#f5a623' fill-opacity='0.55' stroke='#f5a623' stroke-width='1' stroke-dasharray='3,2'"
                bars_svg.append(
                    f"<rect x='{cx-bar_w/2:.1f}' y='{top:.1f}' width='{bar_w:.1f}' "
                    f"height='{max(height,1):.1f}' rx='2' {fill}/>"
                )
            lbl_col = "#f5a623" if t["kind"] == "projected" else "#7a9ab8"
            labels_svg.append(
                f"<text x='{cx:.1f}' y='{H-6}' text-anchor='middle' "
                f"font-family='Space Mono,monospace' font-size='7' fill='{lbl_col}'>{t['label']}</text>"
            )

        zero_line = (
            f"<line x1='{pad_l}' y1='{zero_y:.1f}' x2='{W-pad_r}' y2='{zero_y:.1f}' "
            f"stroke='#1e3a5f' stroke-width='1'/>"
        )
        svg = (
            f"<svg width='100%' height='{H}' viewBox='0 0 {W} {H}' "
            f"preserveAspectRatio='xMidYMid meet' style='max-width:100%'>"
            f"{zero_line}{''.join(bars_svg)}{''.join(labels_svg)}</svg>"
        )

        legend = (
            "<div style='display:flex;gap:12px;flex-wrap:wrap;font-family:Space Mono,monospace;"
            "font-size:10px;color:#7a9ab8;margin:2px 0 6px'>"
            "<span><span style='color:#3fbf7f'>█</span> beat</span>"
            "<span><span style='color:#9E1B2F'>█</span> miss</span>"
            "<span><span style='color:#7a9ab8'>╌</span> estimate</span>"
            "<span><span style='color:#f5a623'>▦</span> projected</span>"
            "</div>"
        )
        st.markdown(legend + svg, unsafe_allow_html=True)

        # Historical table — newest first
        if eps_history:
            _fq = str(st.session_state.get("mw_look") or "") == "Fortune"
            _hd = "#5C3A1A" if _fq else "#4a6a8a"
            _qcol = "#2C2416" if _fq else "#b0c8e8"
            _acol = "#1A1208" if _fq else "#ffffff"
            _ecol = "#5C5346" if _fq else "#7a9ab8"
            rows = []
            for q in reversed(eps_history):
                a = f"${q['actual']:.2f}"   if q["actual"]   is not None else "--"
                e = f"${q['estimate']:.2f}" if q["estimate"] is not None else "--"
                if q["surprise"] is not None:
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
                    f"<td style='padding:3px 8px;font-family:Space Mono,monospace;font-size:11px;color:{_qcol}'>{q['quarter']}</td>"
                    f"<td style='padding:3px 8px;font-family:Space Mono,monospace;font-size:11px;color:{_acol};font-weight:700;text-align:right'>{a}</td>"
                    f"<td style='padding:3px 8px;font-family:Space Mono,monospace;font-size:11px;color:{_ecol};text-align:right'>{e}</td>"
                    f"<td style='padding:3px 8px;font-family:Space Mono,monospace;font-size:11px;text-align:right'>{s}</td>"
                    f"</tr>"
                )
            st.markdown(
                "<table style='width:100%;border-collapse:collapse'>"
                "<thead><tr>"
                f"<th style='padding:3px 8px;font-family:Space Mono,monospace;font-size:9px;color:{_hd};text-align:left;text-transform:uppercase'>Quarter</th>"
                f"<th style='padding:3px 8px;font-family:Space Mono,monospace;font-size:9px;color:{_hd};text-align:right;text-transform:uppercase'>Actual</th>"
                f"<th style='padding:3px 8px;font-family:Space Mono,monospace;font-size:9px;color:{_hd};text-align:right;text-transform:uppercase'>Est</th>"
                f"<th style='padding:3px 8px;font-family:Space Mono,monospace;font-size:9px;color:{_hd};text-align:right;text-transform:uppercase'>Surprise</th>"
                "</tr></thead><tbody>" + "".join(rows) + "</tbody></table>",
                unsafe_allow_html=True,
            )

        # Forward projections table — the analyst consensus going out
        if eps_forward:
            st.markdown(
                "<div style='font-family:Space Mono,monospace;font-size:10px;color:#f5a623;"
                "letter-spacing:.5px;text-transform:uppercase;margin:10px 0 2px'>"
                "Forward Projections (analyst consensus)</div>",
                unsafe_allow_html=True,
            )
            frows = []
            for f in eps_forward:
                est = f"${f['estimate']:.2f}"
                na  = f"{f['n_analysts']}" if f.get("n_analysts") else "--"
                ecol = "#3fbf7f" if f["estimate"] >= 0 else "#9E1B2F"
                frows.append(
                    f"<tr>"
                    f"<td style='padding:3px 8px;font-family:Space Mono,monospace;font-size:11px;color:#f5a623'>{f['period']}</td>"
                    f"<td style='padding:3px 8px;font-family:Space Mono,monospace;font-size:11px;color:{ecol};text-align:right;font-weight:500'>{est}</td>"
                    f"<td style='padding:3px 8px;font-family:Space Mono,monospace;font-size:11px;color:#7a9ab8;text-align:right'>{na}</td>"
                    f"</tr>"
                )
            st.markdown(
                "<table style='width:100%;border-collapse:collapse'>"
                "<thead><tr>"
                "<th style='padding:3px 8px;font-family:Space Mono,monospace;font-size:9px;color:#4a6a8a;text-align:left;text-transform:uppercase'>Period</th>"
                "<th style='padding:3px 8px;font-family:Space Mono,monospace;font-size:9px;color:#4a6a8a;text-align:right;text-transform:uppercase'>Est EPS</th>"
                "<th style='padding:3px 8px;font-family:Space Mono,monospace;font-size:9px;color:#4a6a8a;text-align:right;text-transform:uppercase'>Analysts</th>"
                "</tr></thead><tbody>" + "".join(frows) + "</tbody></table>",
                unsafe_allow_html=True,
            )


    def render_dividend_info(info):
        """Render dividend details: payout per share, yield %, ex-date, pay date,
        future payout date, frequency, and payout ratio. info is yfinance .info."""
        rate     = info.get("dividendRate")              # annual $ per share
        yield_   = info.get("dividendYield")             # decimal fraction
        last_div = info.get("lastDividendValue")         # last single payment $
        ex_date  = info.get("exDividendDate")            # unix ts — next ex-date
        # yfinance dividendDate is the UPCOMING pay date; lastDividendDate is historical
        next_pay = info.get("dividendDate")
        last_pay = info.get("lastDividendDate")
        payout   = info.get("payoutRatio")               # decimal fraction
        freq_raw = info.get("dividendFrequency")         # rarely present

        # No dividend at all
        if not rate and not yield_ and not last_div:
            if info.get("_data_issues"):
                st.caption(f"Dividend data unavailable — {'; '.join(info['_data_issues'])}")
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

        # Normalise yield — yfinance returns it as a fraction (0.035) OR percent (3.5)
        yld_pct = None
        if yield_ is not None:
            yld_pct = yield_ * 100 if yield_ <= 0.25 else yield_

        # Infer frequency from annual rate / single payment
        freq_label = "--"
        per_payment = last_div
        freq_months = None   # months between payments, for projecting the next date
        if freq_raw:
            freq_label = str(freq_raw).title()
        elif rate and last_div and last_div > 0:
            ratio = round(rate / last_div)
            freq_label = {1: "Annual", 2: "Semi-annual", 4: "Quarterly",
                          12: "Monthly"}.get(ratio, f"{ratio}×/yr")
            freq_months = {1: 12, 2: 6, 4: 3, 12: 1}.get(ratio)

        # ── Determine the next (future) payout date ──────────────────────
        # Priority: 1) yfinance dividendDate if it's in the future,
        #           2) project from ex-date + frequency,
        #           3) project from last pay date + frequency
        now = datetime.now(timezone.utc)
        next_pay_dt   = _to_dt(next_pay)
        next_pay_est  = False
        if next_pay_dt is None or next_pay_dt < now:
            # Project forward from the ex-dividend date (pay usually ~2-4 wks after)
            ex_dt = _to_dt(ex_date)
            if ex_dt is not None and freq_months:
                projected = ex_dt
                # Roll forward until it's in the future
                while projected < now:
                    m = projected.month - 1 + freq_months
                    projected = projected.replace(
                        year=projected.year + m // 12, month=m % 12 + 1
                    )
                # Pay date typically lands ~3 weeks after ex-date
                next_pay_dt  = projected + timedelta(days=21)
                next_pay_est = True
            elif last_pay is not None and freq_months:
                lp = _to_dt(last_pay)
                if lp is not None:
                    projected = lp
                    while projected < now:
                        m = projected.month - 1 + freq_months
                        projected = projected.replace(
                            year=projected.year + m // 12, month=m % 12 + 1
                        )
                    next_pay_dt  = projected
                    next_pay_est = True

        rows = []
        if rate is not None:
            rows.append(mrow("Annual Payout", "Total dollars paid per share per year.",
                             f"<span style='font-family:Space Mono,monospace;color:#3fbf7f;font-weight:500'>${rate:.2f}</span>/share"))
        if per_payment is not None:
            rows.append(mrow("Per Payment", "Dollar amount of each individual dividend payment.",
                             f"<span style='font-family:Space Mono,monospace;color:#b0c8e8'>${per_payment:.2f}</span>"))
        if yld_pct is not None:
            yc = "#3fbf7f" if yld_pct >= 4 else ("#d0b040" if yld_pct >= 2 else "#7a9ab8")
            rows.append(mrow("Dividend Yield", "Annual payout as % of current price. 4%+ = high yield.",
                             f"<span style='font-family:Space Mono,monospace;color:{yc};font-weight:500'>{yld_pct:.2f}%</span>"))
        if freq_label != "--":
            rows.append(mrow("Frequency", "How often the dividend is paid.",
                             f"<span style='font-family:Space Mono,monospace;color:#b0c8e8'>{freq_label}</span>"))
        _ex = _fmt_date(ex_date)
        if _ex:
            rows.append(mrow("Ex-Dividend Date", "Buy BEFORE this date to receive the next dividend. Sell on/after and still get paid.",
                             f"<span style='font-family:Space Mono,monospace;color:#f5a623'>{_ex}</span>"))
        # ── Future payout date ───────────────────────────────────────────
        if next_pay_dt is not None:
            _np = next_pay_dt.strftime("%b %d, %Y")
            est_tag = " <span style='font-size:9px;color:#7a9ab8'>(est.)</span>" if next_pay_est else ""
            tip = ("Projected next payment date based on ex-dividend date and payment frequency."
                   if next_pay_est else
                   "Next scheduled dividend payment date from the company.")
            rows.append(mrow("Next Payout Date", tip,
                             f"<span style='font-family:Space Mono,monospace;color:#3fbf7f;font-weight:500'>{_np}</span>{est_tag}"))
        _lp = _fmt_date(last_pay)
        if _lp:
            rows.append(mrow("Last Pay Date", "When the most recent dividend was actually paid out.",
                             f"<span style='font-family:Space Mono,monospace;color:#b0c8e8'>{_lp}</span>"))
        if payout is not None:
            pr_pct = payout * 100 if payout < 1 else payout
            pc = "#3fbf7f" if pr_pct < 60 else ("#d0b040" if pr_pct < 90 else "#9E1B2F")
            rows.append(mrow("Payout Ratio", "% of earnings paid as dividends. Under 60% = sustainable. Over 90% = at risk.",
                             f"<span style='font-family:Space Mono,monospace;color:{pc}'>{pr_pct:.1f}%</span>"))

        if rows:
            st.markdown(f"<table style='width:100%;border-collapse:collapse'><tbody>{''.join(rows)}</tbody></table>",
                        unsafe_allow_html=True)
        else:
            st.caption("Dividend data unavailable for this ticker.")


    @st.cache_data(ttl=900, max_entries=16, show_spinner="Loading analysis…")
    def fetch_analyzer(ticker):
        """Same Stock Analyzer chain as Stock Lookup: dump pack → Alpaca → Yahoo."""
        import cascade_engine as ce
        return ce.fetch_analyzer(ticker)


    # ----------------------------------------------------------------------------
    # Reference key (rendered in its own tab)
    # ----------------------------------------------------------------------------
    REFERENCE_KEY = [
        ("Stock card layout", "#f5a623", [
            ("Arc gauge", "Semicircular dial in the top-right of every card. Sweeps from teal (cold) through green, amber, orange to red (igniting, score 100). Score number sits at the center bottom in the matching zone color — read it like a speedometer.", "sweep = heat level"),
            ("IGNITING badge", "Orange badge on the ticker when all four live conditions confirm at once on a flat/up tape: RVOL >=2x, volume surge >=2x, positive velocity, new HOD or VWAP reclaim.", "orange border pulse"),
            ("GAP REV badge", "Teal badge. Same four conditions fire but stock is down 4%+ or gapped down 4%+ — bounce in a selloff. Tradable but higher failure rate than clean ignition.", "teal border"),
            ("Price tile", "Current price in amber, change % in green (up) or red (down). Alpaca real-time when API keys set, else Yahoo Finance.", "amber = current"),
            ("Target tile", "Analyst consensus mean price target. Green = 10%+ upside, amber = 0-10%, red = trading above target. Nightly dump first, then yfinance.", "color = upside"),
            ("RVOL tile", "Relative Volume vs 20-day average. Amber = 3x+ explosive, yellow = 1.5x+ high, grey = normal/low. Plain-English label: explosive / high / normal / low.", "3x+ = explosive"),
            ("Catalyst pills", "Colored clickable badges below the tiles. Up catalysts are green, down are red. See the Up / Down catalyst sections.", "tap to research"),
        ]),
        ("Catalysts ▲ Up — historically helped the next move", "#3fbf7f", [
            ("💥 WASH OUT", "Price just flushed. Mean-reversion helper. Dump flag. Signed rank +8.", "+8"),
            ("📈 EARN ↑", "Last quarter beat estimates by 10%+ or YoY earnings growth exceeds 25%. Dump snapshot + news. Signed rank +4. Also worth 20 pts inside Fuel.", "+4"),
            ("🚀 BREAKOUT", "New high / 52-week high / resistance broken. Dump flag or 1 news keyword. Signed rank +3.", "+3"),
            ("🤝 M&A", "Acquisition, merger, buyout, going-private. 2+ news keywords. Signed rank +6.", "+6"),
            ("💊 FDA", "Healthcare / pharma / biotech only. 2+ FDA keywords (approval, PDUFA, trial). Signed rank +5.", "+5"),
            ("🔗 DEAL", "Partnership, contract, collaboration, licensing. 2+ keywords (agreement alone is not enough). Signed rank +3.", "+3"),
            ("Earnings (days)", "Days until the next print. 0–2 days = binary event, Fuel catalyst sub-score +30. Decays with distance. Not a signed dump rank.", "0–2d Fuel peak"),
        ]),
        ("Catalysts ▼ Down — historically hurt the next move", "#9E1B2F", [
            ("🩸 SELL OFF", "Hard down day. Continuation risk, not a washout bounce. Dump flag. Signed rank -12.", "-12"),
            ("🎈 GAP UP", "Opened strong; that pop often faded in the sample. Dump flag. Signed rank -8.", "-8"),
            ("💸 OFFERING", "Share offering / dilution / ATM / registered direct. Dump + news. Signed rank -8.", "-8"),
            ("⚖️ LEGAL", "Lawsuit, settlement, SEC/DOJ. 2+ legal keywords. Signed rank -5.", "-5"),
            ("🩳 SQUEEZE", "Crowded short. Lagged in the sample year. Dump short% + news. Signed rank -3. Fuel still treats high short% as squeeze fuel.", "-3"),
            ("GEO/MACRO", "Tariff / war / supply-chain headlines. Energy, materials, defense, industrials, semis only. Shown on cards, not used in signed ranking.", "not ranked"),
            ("FED/RATES", "Fed / FOMC / CPI headlines. Financials, REITs, utilities, insurance only. Shown on cards, not used in signed ranking.", "not ranked"),
            ("DTC", "Days to Cover: shares short / avg daily volume. Red = 10d+ extreme, amber = 7–10d, yellow = 5–7d. Crowding gauge next to Squeeze.", "10d+ = extreme"),
        ]),
        ("Catalysts ▲▼ Either way", "#f5a623", [
            ("🔶 BIMODAL", "Earnings, FDA, legal, or M&A overlapping inside a few days. Volatility both ways. Signed rank 0. Fuel multiplies the catalyst sub-score 1.25x. Amber badge on the card.", "score 0"),
            ("Filtered", "Tags caught by keywords then blocked by sector whitelist or hit threshold. Struck-through in Stock Analyzer so you can see what was dropped.", "transparency"),
        ]),
        ("The scores", "#ffffff", [
            ("Score", "Overall grade 0-100: 60% Ignition + 40% Fuel. Displayed as the arc gauge sweep and center number on every card.", "arc gauge = score"),
            ("Ignition", "Is money flowing in RIGHT NOW? Rebuilt from live bars every scan. RVOL 25%, surge 15%, velocity 15%, acceleration 10%, VWAP 10%, HOD 10%, RSI5 7.5%, MACD 7.5%.", "live, every scan"),
            ("Fuel", "Is this stock READY to make a big move? Updates hourly. Short float 18%, insider buying 18%, news/sentiment 18%, catalyst score 26%, float 8%, 52W position 12%.", "hourly update"),
            ("Catalyst Score", "Two layers. Cards/tables rank by signed dump+news score (Up minus Down: WASH OUT +8 … SELL OFF −12). Fuel still uses its own 0–100 sub-score (26% of Fuel): FDA +25, M&A +25, earnings imminent +30, DTC 10d+ +15, DEAL +15, legal +10, squeeze news +10, breakout +8. BIMODAL ×1.25.", "signed + Fuel"),
            ("NightlyRank", "How the stock scored in last night's screener dump. Used in Nightly Screener mode to pick the candidate pool.", "pool selection"),
        ]),
        ("Live ignition signals - 60% of Score", "#f5a623", [
            ("RVOL", "Today's cumulative volume vs 20-day average, adjusted for the U-shaped intraday curve (heavy at open/close, quiet at lunch). 2x = unusual, 5x = explosive.", "2x unusual, 5x explosive"),
            ("Surge", "Last 3 one-minute bars vs the session average bar. Catches the exact minutes buying pressure hits. 2x+ = surge in progress.", "2x+ = surge live"),
            ("Vel %/5m", "Price move over the last 5 minutes. Positive and growing = price thrust in progress.", "positive + growing"),
            ("Accel", "Is the 5-minute velocity itself speeding up? Positive acceleration on top of positive velocity = momentum building not fading.", "positive = building"),
            ("VWAP", "Price above the volume-weighted average price = buyers controlling the session. A reclaim from below is one of the four IGNITING triggers.", "reclaim = trigger"),
            ("HOD", "High of Day. NEW = just broke to a new session high, classic ignition trigger. Near = within 0.5%, coiling under resistance.", "NEW = trigger"),
            ("RSI5", "RSI(14) on 5-minute bars. 55-75 = momentum thrust zone. Above 75 = stretched. Below 50 = no momentum.", "55-75 sweet spot"),
            ("MACD", "Bullish cross on 5-minute bars: MACD line crosses above signal line. Confirms the trend flip.", "cross = confirmation"),
        ]),
        ("Fuel signals - 40% of Score", "#3ddc84", [
            ("Short%Flt", "Short interest as % of float. 15%+ means heavy bets against the stock — forced short covering adds buying pressure if price rises.", "15%+ = squeeze fuel"),
            ("InsiderNet$", "Net dollar value of insider buys minus sells, last 90 days (SEC Form 4). Positive = informed accumulation.", "positive = accumulating"),
            ("News48h", "Headlines in the last 48 hours. Momentum needs a catalyst. Zero news = no sustained move likely.", "0 = no catalyst"),
            ("Float", "Tradable shares outstanding. Under 50M = explosive potential on any volume spike.", "under 50M = explosive"),
            ("52wk dist", "Position within the 52-week range. Momentum regimes cluster near highs. Within 5% of 52W high = approaching breakout zone.", "within 5% = best"),
        ]),
        ("Direction filters", "#29b6c8", [
            ("IGNITING", "All four conditions confirm on a flat/up tape: RVOL >=2x, surge >=2x, positive velocity, new HOD or VWAP reclaim. Orange card border. Phone push: urgent priority.", "4 conditions, up tape"),
            ("GAP REVERSAL", "Same four conditions on a down tape (-4%+ day or -4%+ gap open). Teal card border + GAP REV badge. Bounce in a selloff — higher failure rate than clean ignition.", "bounce in selloff"),
            ("Direction check", "Gap calculated from first bar open vs yesterday close. High RVOL on a -17% earnings flush is a completely different trade than high RVOL on a +3% day.", "-4% threshold"),
        ]),
        ("Data source chain", "#b0c8e8", [
            ("1. Nightly dump", "First source for daily history, RVOL baseline, short interest, float, 52-week high, targets, sector, and dump-backed catalysts. Same panel as Nightly Screener.", "preferred daily"),
            ("2. Alpaca API", "Second source when the dump is thin. Real-time 1-min and 5-min bars (the dump has no intraday). Set ALPACA_API_KEY + ALPACA_SECRET_KEY in Streamlit secrets.", "live bars"),
            ("3. yfinance", "Last source. Fills remaining daily bars and fundamentals. Only source for news, insiders, and the earnings calendar.", "last + news"),
        ]),
        ("Watchlist modes", "#d0b040", [
            ("Sector presets", "8 sector watchlists from your Webull list: Precious Metals, Energy/Uranium, Defense/Space, Semis/Tech, Quantum/AI/Biotech, Industrials, Income/ETFs, Critical Minerals. Random sector on first app load.", "random on startup"),
            ("Custom", "Select Custom to show the ticker entry box. Hidden for named presets to keep the sidebar clean.", "hidden unless Custom"),
            ("Scan ALL presets", "Combines all 8 presets into one scan (187 unique stocks), ETFs excluded. Shows top N by Score.", "ETFs excluded"),
            ("Nightly Screener", "Downloads your nightly dump once per calendar day, pre-ranks all tickers, picks top N candidates, live-scans them. Watchlist pinned for the day.", "dump once/day"),
            ("Stock Lookup watchlist", "Every name currently on your saved watchlist. Same list Stock Lookup shows.", "saved names"),
            ("Scanner lists", "After you run TOP20, Apex, ShakeOut, Hybrid, POC, Key Word, Trump Effect, or Elections, that generated list appears here. Re-run the scanner to refresh it.", "grows after each scan"),
            ("Results slider", "5-30: how many stocks to display after the scan, ranked by Score.", "5-30 stocks"),
        ]),
        ("Price range analysis", "#29b6c8", [
            ("52W Channel", "Visual bar: where current price sits within the year low-to-high range. Red = near 52W low, amber = mid-range, green = near 52W high (momentum regime).", "green near high"),
            ("Bollinger Bands", "20-day MA +/- 2 standard deviations. Near upper band = overbought. Near lower = oversold/bounce potential. Inside bands = neutral.", "2 std dev band"),
            ("ATR", "Average True Range 14-day: typical daily price range in dollars. Use for stop-loss sizing — place stops 1-1.5x ATR below entry.", "stop-loss sizing"),
            ("Price Performance", "Returns over 1 day, 5 days, 1 month, 3 months. Green = positive, red = negative.", "4 timeframes"),
        ]),
        ("Technical indicators - stock analyzer", "#3ddc84", [
            ("RSI 14d", "Daily RSI (14-period). Below 30 = oversold. Above 70 = overbought. 45-70 = momentum sweet spot. Different from RSI5 (5-minute bars in live signals).", "45-70 sweet spot"),
            ("MACD daily", "MACD on daily bars. Above signal line = daily uptrend. Used for multi-week trend direction — separate from 5-minute MACD in live signals.", "daily trend"),
            ("50-Day MA", "Price just above 50MA = ideal entry zone. Just below = watch for reclaim. Golden Cross (50MA > 200MA) = major buy signal.", "just above = entry"),
            ("200-Day MA", "Long-term trend. Golden Cross: 50MA crosses above 200MA = major bull signal. Death Cross: 50MA falls below 200MA = caution.", "golden vs death"),
            ("Volume ratio", "Today's volume vs 20-day average. Above 1.5x = high participation confirms moves. Below 0.5x = low conviction.", "1.5x+ = confirms"),
        ]),
        ("Valuation metrics", "#b0c8e8", [
            ("Market Cap", "Price x shares. Micro <$300M, small <$2B, mid <$10B, large >$10B. Affects volatility and institutional eligibility.", "size tier"),
            ("P/E Ratio", "Price / trailing earnings. High = growth priced in. Low = value or declining business. Compare within sector only.", "sector-relative"),
            ("Forward P/E", "P/E using next 12 months estimates. Forward < Trailing = analysts expect earnings growth.", "fwd < trail = growth"),
            ("P/B Ratio", "Price / book value. Below 1.0 = trading below assets. Above 3.0 = paying for brand/growth.", "below 1 = cheap"),
            ("P/S Ratio", "Price / revenue. Below 2x = reasonable. Above 10x = high growth premium.", "below 2x = fair"),
            ("Beta", "Volatility vs S&P 500. 1.5 = 50% more volatile. High beta = bigger swings both directions.", "1.5 = high vol"),
            ("Float", "Tradeable shares. Under 20M = explosive on volume.", "under 20M = explosive"),
            ("Analyst target", "Consensus mean price target on every card: green = 10%+ upside, amber = 0-10%, red = above target.", "on every card"),
        ]),
        ("Financial health metrics", "#ffffff", [
            ("Profit Margin", "Net income / revenue. Expanding = pricing power. Shrinking = rising costs or competition.", "expanding = strong"),
            ("Operating Margin", "EBIT / revenue. Core business efficiency before interest/taxes.", "core efficiency"),
            ("ROE", "Return on Equity. Above 15% = strong. Buffett's primary durable-advantage metric.", "15%+ = strong"),
            ("ROA", "Return on Assets. Above 5% = solid. Not distorted by debt level.", "5%+ = solid"),
            ("D/E Ratio", "Debt / equity. High D/E amplifies gains and losses. Compare within sector.", "watch the trend"),
            ("Current Ratio", "Current assets / current liabilities. Above 1.5 = comfortable short-term liquidity.", "1.5+ = comfortable"),
            ("Revenue Growth", "YoY revenue change. Double-digit growth = attractive to institutions.", "10%+ = strong"),
            ("Earnings Growth", "YoY EPS change. Growing faster than revenue = margin expansion.", "10%+ = strong"),
        ]),
        ("Flags and alerts", "#9E1B2F", [
            ("IGNITING", "Orange card border + IGNITING badge. Phone push: urgent priority (punches through Do Not Disturb). Fires once per ticker per day.", "urgent push"),
            ("GAP REV", "Teal card border + GAP REV badge. Phone push: high priority. Labeled separately from IGNITING so you know the context immediately.", "high push"),
            ("Score alert", "Score crossed the sidebar threshold (default 65). Phone push: default priority. Each ticker alerts once per day.", "default push"),
            ("Popup alerts toggle", "Off by default. When on, in-app toast popups fire for every alert. When off, scanner runs silently — ntfy phone pushes still fire independently.", "off by default"),
            ("ntfy.sh", "Free phone push service. Set NTFY_TOPIC in Streamlit secrets. Topic name is the only password — make it unguessable. Test button in sidebar.", "free, instant"),
        ]),
    ]

    def render_reference_key():
        """Color-coded glossary of every term in the indicator, as its own tab."""
        rows = ["<table class='ref-table'>"]
        for group, color, terms in REFERENCE_KEY:
            rows.append(
                f"<tr class='grp'><td colspan='3' style='color:{color}'>{group}</td></tr>"
            )
            for term, meaning, level in terms:
                rows.append(
                    f"<tr><td class='trm' style='border-left:3px solid {color};"
                    f"padding-left:8px'>{term}</td>"
                    f"<td class='mng'>{meaning}</td><td class='lvl'>{level}</td></tr>"
                )
        rows.append("</table>")
        st.markdown("".join(rows), unsafe_allow_html=True)
        st.caption(
            "The relationship that matters: Fuel tells you WHICH stocks to watch, "
            "Ignition tells you WHEN. A name at Fuel 70 / Ignition 25 is a loaded "
            "spring doing nothing - yet. When Ignition jumps 30 points in one "
            "refresh, that is the moment this tool exists for. Not financial advice."
        )


    # Scanner results (no nested tabs — this IS the Ignition Scanner tab)

    # Banners removed — IGNITING and GAP REV status shown via card icons instead
    igniting_now = [r for r in ok if r["igniting"]]
    reversals_now = [r for r in ok if r["gap_reversal"]]

    def _score_icon(sc, igniting, gap_rev):
        """Return an SVG icon that communicates signal strength without a number.

        IGNITING  → animated pulsing flame  (amber)
        GAP REV   → wave/bounce arc         (teal)
        Score 70+ → lightning bolt          (amber, solid)
        Score 50+ → trending arrow up       (amber, outline)
        Score <50 → flat dash               (grey)
        """
        if igniting:
            # Flame — three teardrop paths
            return (
                "<svg width='28' height='28' viewBox='0 0 28 28' fill='none' "
                "xmlns='http://www.w3.org/2000/svg' aria-label='Igniting'>"
                "<style>@keyframes fp{0%,100%{opacity:1}50%{opacity:.55}}"
                ".fp{animation:fp 1.4s ease-in-out infinite}</style>"
                "<path class='fp' d='M14 3C14 3 8 9 8 15a6 6 0 0012 0c0-2.5-1.5-5-2.5-6.5"
                "C17 10 16 11.5 14 12c1-2.5.5-6-0-9z' fill='#f5a623'/>"
                "<path class='fp' style='animation-delay:.2s' d='M14 14c0 0-3 1.5-3 4a3 3 0 006 0"
                "c0-1.5-1-2.8-1.5-3.5C15.5 15.5 15 16.5 14 17c.5-1.2.3-2.5 0-3z' fill='#ff9500'/>"
                "</svg>"
            )
        elif gap_rev:
            # Bounce arc — wave up from bottom
            return (
                "<svg width='28' height='28' viewBox='0 0 28 28' fill='none' "
                "xmlns='http://www.w3.org/2000/svg' aria-label='Gap reversal'>"
                "<path d='M4 20 Q9 8 14 16 Q19 24 24 12' stroke='#29b6c8' "
                "stroke-width='2.5' stroke-linecap='round' fill='none'/>"
                "<path d='M20 10 L24 12 L22 16' stroke='#29b6c8' "
                "stroke-width='2' stroke-linecap='round' stroke-linejoin='round' fill='none'/>"
                "</svg>"
            )
        elif sc >= 70:
            # Lightning bolt — solid amber
            return (
                "<svg width='28' height='28' viewBox='0 0 28 28' fill='none' "
                "xmlns='http://www.w3.org/2000/svg' aria-label='High score'>"
                "<path d='M16 3L7 16h7l-2 9 10-13h-7l2-9z' fill='#f5a623'/>"
                "</svg>"
            )
        elif sc >= 50:
            # Trending up arrow — amber outline
            return (
                "<svg width='28' height='28' viewBox='0 0 28 28' fill='none' "
                "xmlns='http://www.w3.org/2000/svg' aria-label='Rising score'>"
                "<path d='M4 20L11 13l5 4 8-10' stroke='#f5a623' "
                "stroke-width='2.2' stroke-linecap='round' stroke-linejoin='round'/>"
                "<path d='M19 7h5v5' stroke='#f5a623' "
                "stroke-width='2.2' stroke-linecap='round' stroke-linejoin='round'/>"
                "</svg>"
            )
        else:
            # Flat dash — grey, no momentum
            return (
                "<svg width='28' height='28' viewBox='0 0 28 28' fill='none' "
                "xmlns='http://www.w3.org/2000/svg' aria-label='Low score'>"
                "<path d='M6 14h16' stroke='#4a6a8a' "
                "stroke-width='2.5' stroke-linecap='round'/>"
                "</svg>"
            )


    def render_compact(rows_data):
        """Option 2 stat-grid cards: 2×2 metric tiles, icon indicator, no score number."""
        html = []
        for r in rows_data:
            sc   = r["score"]
            ign  = r["igniting"]
            grev = r.get("gap_reversal", False)
            color = "#f5a623" if sc >= 50 else "#4a6a8a"
            hot   = " hot" if ign else (" rev" if grev else "")

            # ── Header flag badge ────────────────────────────────────────
            if ign:
                flag = "<span class='cflag'>IGNITING</span>"
            elif grev:
                flag = "<span class='cflag rev'>GAP REV</span>"
            else:
                flag = ""

            # ── Icon indicator (replaces score number) ───────────────────
            icon_svg = _score_icon(sc, ign, grev)

            # ── Arc gauge (replaces gradient bar + icon) ─────────────────
            # SVG semicircle: arc length of the half-circle path =
            # π × r = π × 40 ≈ 125.7. We use stroke-dasharray=125.7
            # and stroke-dashoffset = 125.7 × (1 - sc/100) to fill.
            arc_len   = 125.7
            fill_len  = arc_len * (sc / 100.0)
            dash_off  = arc_len - fill_len
            # Score color matches the gradient zones
            if sc >= 80:   gc = "#ff2200"
            elif sc >= 65: gc = "#ff6600"
            elif sc >= 50: gc = "#f5a623"
            elif sc >= 35: gc = "#d0b040"
            elif sc >= 20: gc = "#3ddc84"
            else:          gc = "#29b6c8"
            # Gradient id must be unique per card to avoid SVG bleed
            gid = f"ag{abs(hash(r['ticker']))%9999}"
            arc_svg = (
                f"<svg width='80' height='46' viewBox='0 0 90 50' fill='none' "
                f"aria-label='Score {sc:.0f}'>"
                f"<defs><linearGradient id='{gid}' x1='0%' y1='0%' x2='100%' y2='0%'>"
                f"<stop offset='0%' stop-color='#29b6c8'/>"
                f"<stop offset='30%' stop-color='#3ddc84'/>"
                f"<stop offset='60%' stop-color='#f5a623'/>"
                f"<stop offset='100%' stop-color='#ff2200'/>"
                f"</linearGradient></defs>"
                f"<path d='M5 45 A40 40 0 0 1 85 45' stroke='#122540' "
                f"stroke-width='9' stroke-linecap='round' fill='none'/>"
                f"<path d='M5 45 A40 40 0 0 1 85 45' stroke='url(#{gid})' "
                f"stroke-width='9' stroke-linecap='round' fill='none' "
                f"stroke-dasharray='{arc_len:.1f}' stroke-dashoffset='{dash_off:.1f}'/>"
                f"<text x='45' y='43' text-anchor='middle' "
                f"font-family='Space Mono,monospace' font-size='16' font-weight='700' "
                f"fill='{gc}'>{sc:.0f}</text>"
                f"</svg>"
            )

            # ── Price tile ───────────────────────────────────────────────
            price  = r.get("price")
            chg    = r.get("chg_pct")
            try:
                _px = float(price)
                _price_ok = _px == _px and _px > 0
            except (TypeError, ValueError):
                _price_ok = False
            if _price_ok:
                chg_col = "#3ddc84" if (chg or 0) >= 0 else "#ff3333"
                chg_str = f"<span class='ctile-sub' style='color:{chg_col}'>{chg:+.1f}%</span>" if chg is not None else ""
                price_tile = (
                    f"<div class='ctile'>"
                    f"<div class='ctile-lbl'>Price</div>"
                    f"<div class='ctile-val' style='color:#f5a623'>${price:.2f}</div>"
                    f"{chg_str}</div>"
                )
            else:
                price_tile = "<div class='ctile'><div class='ctile-lbl'>Price</div><div class='ctile-val'>--</div></div>"

            # ── Target tile ──────────────────────────────────────────────
            fuel      = r["fuel"]
            tgt       = fuel.get("target_mean")
            if tgt and price and price > 0:
                upside  = (tgt - price) / price * 100
                tgt_col = "#3ddc84" if upside >= 10 else ("#d0b040" if upside >= 0 else "#ff3333")
                sign    = "+" if upside >= 0 else ""
                target_tile = (
                    f"<div class='ctile'>"
                    f"<div class='ctile-lbl'>Target</div>"
                    f"<div class='ctile-val' style='color:{tgt_col}'>${tgt:.2f}</div>"
                    f"<div class='ctile-sub' style='color:{tgt_col}'>{sign}{upside:.1f}% upside</div>"
                    f"</div>"
                )
            else:
                target_tile = "<div class='ctile'><div class='ctile-lbl'>Target</div><div class='ctile-val' style='color:#4a6a8a'>--</div></div>"

            # ── RVOL tile ────────────────────────────────────────────────
            rvol = r.get("rvol", 0)
            if rvol:
                rvol_col = "#f5a623" if rvol >= 3 else ("#d0b040" if rvol >= 1.5 else "#7a9ab8")
                rvol_lbl = "explosive" if rvol >= 5 else ("high" if rvol >= 2 else ("normal" if rvol >= 0.8 else "low"))
                rvol_tile = (
                    f"<div class='ctile'>"
                    f"<div class='ctile-lbl'>RVOL</div>"
                    f"<div class='ctile-val' style='color:{rvol_col}'>{rvol:.1f}x</div>"
                    f"<div class='ctile-sub' style='color:{rvol_col}'>{rvol_lbl}</div>"
                    f"</div>"
                )
            else:
                rvol_tile = "<div class='ctile'><div class='ctile-lbl'>RVOL</div><div class='ctile-val' style='color:#4a6a8a'>--</div></div>"

            # ── Catalyst pills ───────────────────────────────────────────
            cat_tags = fuel.get("catalyst_tags") or []
            bimodal  = fuel.get("bimodal_event", False)
            ed       = fuel.get("earnings_days")
            dtc      = fuel.get("days_to_cover")
            tag_html = build_catalyst_tags_html(r["ticker"], cat_tags, bimodal, dtc, ed)

            # ── Assemble card ────────────────────────────────────────────
            parts = [
                f"<div class='crow{hot}'>",
                # Header: ticker + flag left, arc gauge right
                f"<div class='chead'>",
                f"<span><span class='ctick'>{r['ticker']}</span>{flag}</span>",
                f"<div class='cicon' style='margin-top:-6px'>{arc_svg}</div>",
                f"</div>",
                # Stat grid (no bar below header — gauge replaces it)
                f"<div class='cgrid' style='grid-template-columns:1fr 1fr 1fr'>",
                price_tile,
                target_tile,
                rvol_tile,
                f"</div>",
            ]
            if tag_html:
                parts.append(f"<div style='margin-top:2px'>{tag_html}</div>")
            parts.append("</div>")
            html.append("".join(parts))

        st.markdown("".join(html), unsafe_allow_html=True)


    # ----------------------------------------------------------------------------
    # Leaderboard
    # ----------------------------------------------------------------------------
    if ok:
        view_mode = st.segmented_control(
            "Ignition results",
            ["Compact (phone)", "Table"],
            key="ig_view_mode",
            label_visibility="collapsed",
        ) or "Compact (phone)"
        show_all_cols = view_mode != "Compact (phone)"
    if ok and view_mode == "Compact (phone)":
        render_compact(ok)
    elif ok:
        HELP = {
            "Ticker": "Stock symbol. Click a row's ticker in the Chart selector below to inspect it.",
            "Score": "Overall Ignition Score, 0-100. Weighted blend: 60% Ignition (live, is it moving NOW) + 40% Fuel (is it primed to move). Higher = stronger momentum setup.",
            "NightlyRank": "How this stock scored in last night's screener dump pre-ranking (0-100), based on your nightly signals: Short Squeeze, composite score, RSI zone, Golden Cross, MFI, OBV, volume, Piotroski. This is yesterday's homework; Score is today's live grade.",
            "Ignition": "Live momentum sub-score, 0-100, recalculated every refresh. Built from: relative volume vs 20-day pace (25%), last-3-bar volume surge (15%), 5-min price velocity (15%), acceleration (10%), VWAP position/reclaim (10%), high-of-day breakout (10%), RSI thrust (7.5%), MACD cross (7.5%).",
            "Fuel": "Primed-to-move sub-score, 0-100, refreshed hourly. Built from: short % of float (25%), insider net buying 90d (25%), news flow + sentiment 48h (25%), float size (10%), distance to 52-week high (15%). High Fuel + rising Ignition is the setup you want.",
            "Price": "Last traded price from the live feed (Alpaca real-time when keys are set, otherwise Yahoo, which can lag ~15 min).",
            "Chg %": "Percent change vs yesterday's close.",
            "RVOL": "Relative Volume: today's cumulative volume vs the 20-day average, adjusted for the U-shaped intraday volume curve (heavy at open and close, quiet at lunch). 1.0 = normal. 2x+ = unusual money flowing in. 5x+ = explosive. The single most reliable ignition tell.",
            "Surge": "Last 3 one-minute bars' average volume vs this session's average bar. Catches the exact minutes buying pressure hits. 2x+ = surge in progress.",
            "Vel %/5m": "Velocity: percent price move over the last 5 minutes. Positive and growing = thrust.",
            "VWAP+": "Y = price is above VWAP (volume-weighted average price). Above VWAP means buyers in control of the session; a reclaim from below is a classic ignition trigger.",
            "HOD": "High of day status. NEW = just broke to a new session high (breakout trigger). near = within 0.5% of the high, coiling under it.",
            "RSI5": "RSI(14) on 5-minute bars. 55-75 is the momentum thrust zone (strong but not exhausted). Above 75 = stretched, chase risk rises. Below 50 = no momentum yet.",
            "Short%Flt": "Short interest as a percent of float. 15%+ means heavy bets against the stock - squeeze fuel if price starts running and shorts are forced to cover.",
            "InsiderNet$": "Net dollar value of insider buys minus sells over the last 90 days (SEC Form 4 filings). Positive = the people who know the company best are accumulating.",
            "News48h": "Number of news headlines in the last 48 hours. Momentum needs a catalyst; no news usually means no sustained move.",
            "Signals": "Plain-English list of which triggers are currently firing for this ticker.",
        }
        rows = []
        for r in ok:
            f = r["fuel"]
            spf = f.get("short_pct_float")
            rows.append({
                "Ticker": r["ticker"],
                "Score": round(r["score"], 1),
                "NightlyRank": round(r["pre_rank"], 0) if r.get("pre_rank") is not None else None,
                "Ignition": round(r["ignition_score"], 1),
                "Fuel": round(r["fuel_score"], 1),
                "Price": round(r["price"], 2) if r["price"] else None,
                "Chg %": round(r["chg_pct"], 2) if r["chg_pct"] is not None else None,
                "RVOL": round(r["rvol"], 2),
                "Surge": round(r["surge"], 2),
                "Vel %/5m": round(r["velocity"], 2),
                "VWAP+": "Y" if r["above_vwap"] else "",
                "HOD": "NEW" if r["new_hod"] else ("near" if r["near_hod"] else ""),
                "RSI5": round(r["rsi5"], 0) if r["rsi5"] is not None else None,
                "Short%Flt": round(spf * 100, 1) if spf else None,
                "InsiderNet$": f.get("insider_net_buy_usd", 0.0),
                "News48h": f.get("news_count_48h", 0),
                "Signals": ", ".join(r["reasons"][:5]),
            })
        df = pd.DataFrame(rows)
        if not df.empty:
            if "#" in df.columns:
                df = df.drop(columns=["#"])
            df.insert(0, "#", list(range(1, len(df) + 1)))
        if not show_all_cols:
            keep = ["#", "Ticker", "Score", "NightlyRank", "Ignition", "Fuel"]
            df = df[[c for c in keep if c in df.columns]]
            if "NightlyRank" in df.columns and df["NightlyRank"].isna().all():
                df = df.drop(columns=["NightlyRank"])
        try:
            import cascade_engine as _ig_ce_hs
            df = _ig_ce_hs.stamp_health_setup(df)
            _dn = getattr(_ig_ce_hs, "CAT_DOWN_COL", "▼ Down")
            if _dn in getattr(df, "columns", []):
                df = df.drop(columns=[_dn])
        except Exception:
            _ig_ce_hs = None
        col_cfg = {
            "#": st.column_config.NumberColumn(
                "#", width="small", format="%d",
                help="Scan rank. 1 is first on this list. Click the header to sort."),
            "Score": st.column_config.ProgressColumn("Score", min_value=0, max_value=100, format="%.0f", help=HELP["Score"]),
            "Ignition": st.column_config.ProgressColumn("Ignition", min_value=0, max_value=100, format="%.0f", help=HELP["Ignition"]),
            "Fuel": st.column_config.ProgressColumn("Fuel", min_value=0, max_value=100, format="%.0f", help=HELP["Fuel"]),
            "InsiderNet$": st.column_config.NumberColumn("InsiderNet$", format="$%.0f", help=HELP["InsiderNet$"]),
        }
        for col in df.columns:
            if col not in col_cfg:
                tip = HELP.get(col, "")
                if not tip:
                    try:
                        import cascade_engine as _ig_help
                        tip = getattr(_ig_help, "scan_col_help", lambda *_: "")(col) or ""
                    except Exception:
                        tip = ""
                col_cfg[col] = st.column_config.Column(col, help=tip)
        if _ig_ce_hs is not None:
            _hs_help = getattr(_ig_ce_hs, "HEALTH_SETUP_HELP", {}) or {}
            for _hc in (getattr(_ig_ce_hs, "HEALTH_COL", "Health/Piotroski"),
                        getattr(_ig_ce_hs, "SETUP_COL", "Clean Setup"),
                        getattr(_ig_ce_hs, "EARN_COL", "Earnings")):
                if _hc in df.columns:
                    col_cfg[_hc] = st.column_config.Column(
                        help=_hs_help.get(_hc, HELP.get(_hc, "")))
        _ig_view = df
        try:
            if _ig_ce_hs is not None:
                _ig_view = _ig_ce_hs.style_health_setup(df)
        except Exception:
            _ig_view = df
        try:
            import cascade_engine as _ig_tip
            _ig_tip.render_scan_col_help_strip(st, list(df.columns))
        except Exception:
            pass
        from mw_fortune_table import style_fortune_grid
        _igsel = st.dataframe(
            style_fortune_grid(_ig_view),
            width="content",
            hide_index=True,
            column_config=col_cfg,
            on_select="rerun",
            selection_mode="single-row",
            key="ig_results_table",
        )
        _igsel_rows = (_igsel.selection.rows
                       if _igsel and getattr(_igsel, "selection", None) else [])
        if _igsel_rows and "Ticker" in df.columns:
            _itk = str(df.iloc[int(_igsel_rows[0])]["Ticker"]).strip().upper()
            if _itk:
                st.session_state["ig_az_ticker"] = _itk
                st.session_state["lk_tk"] = _itk
                st.session_state["wl_source"] = "Ignition Scanner"
                try:
                    import cascade_engine as _ig_ce_row
                    _r = next((r for r in ok
                               if str(r.get("ticker", "")).strip().upper() == _itk), None)
                    _px = float(_r["price"]) if _r and _r.get("price") else float("nan")
                    _ig_scan = ignition_watch_fields(_r) if _r else {}
                    _ig_new = _ig_ce_row.watchlist_add(
                        _itk, _px, source="Ignition Scanner", scan=_ig_scan or None,
                        settings=_ig_ce_row.watchlist_settings_from_state(
                            "Ignition Scanner", st.session_state))
                except Exception:
                    _ig_new = False
                if st.session_state.get("_ig_chart_handled") != _itk:
                    st.session_state["_ig_chart_handled"] = _itk
                    if _ig_new:
                        try:
                            st.toast(f"⭐ {_itk} saved from Ignition Scanner")
                        except Exception:
                            pass
                    st.rerun()
    else:
        if not never_scanned:
            st.warning("No data returned. Market may be closed, or tickers invalid.")

    if failed:
        st.caption(f"No data for: {', '.join(failed)}")

    # ----------------------------------------------------------------------------
    # Stock Analyzer  (replaces chart + alert feed)
    # ----------------------------------------------------------------------------
    st.markdown(
        "<div style='font-family:Rajdhani,sans-serif;font-size:22px;font-weight:700;"
        "color:#ffffff;letter-spacing:.6px;margin:18px 0 4px'>Stock Analyzer</div>",
        unsafe_allow_html=True,
    )

    if not ok:
        st.info("Run a scan first — then select a stock to analyze.")
    else:
        az_col1, az_col2 = st.columns([3, 1], vertical_alignment="bottom")
        with az_col1:
            az_ticker = st.selectbox(
                "Select stock",
                [r["ticker"] for r in ok],
                index=0,
                key="ig_az_ticker",
                help="Choose any stock from the current scan results to drill into full analysis.",
                label_visibility="collapsed",
            )
        with az_col2:
            _ig_ce = None
            _ig_on = False
            _ig_src = ""
            try:
                import cascade_engine as _ig_ce
                _ig_ent = next(
                    (w for w in _ig_ce.watchlist_load()
                     if str(w.get("ticker", "")).strip().upper()
                     == str(az_ticker).strip().upper()),
                    None)
                _ig_on = _ig_ent is not None
                _ig_src = (_ig_ce.watchlist_source_label(
                    (_ig_ent or {}).get("source"), (_ig_ent or {}).get("note"))
                    if hasattr(_ig_ce, "watchlist_source_label")
                    else (str((_ig_ent or {}).get("source") or "").strip() or "Stock Lookup"))
            except Exception:
                _ig_ce = None
            _wl_label = "⭐ Update watchlist" if _ig_on else "⭐ Add to watchlist"
            if st.button(_wl_label, key="ig_wl_add", width="stretch",
                         help="Save this Ignition result on your watchlist: "
                              "score, fuel, signals, and the rest of the scan row."):
                _r = next((r for r in ok if r["ticker"] == az_ticker), None)
                _px = float(_r["price"]) if _r and _r.get("price") else float("nan")
                _ig_scan = ignition_watch_fields(_r) if _r else {}
                if _ig_ce is None:
                    st.error("Watchlist storage is unavailable.")
                else:
                    _ig_new = _ig_ce.watchlist_add(
                        az_ticker, _px, source="Ignition Scanner",
                        scan=_ig_scan or None,
                        settings=_ig_ce.watchlist_settings_from_state(
                            "Ignition Scanner", st.session_state))
                    st.session_state["wl_source"] = "Ignition Scanner"
                    st.session_state["lk_tk"] = az_ticker
                    try:
                        st.toast(
                            f"⭐ {az_ticker} "
                            f"{'saved to' if _ig_new else 'updated on'} your watchlist")
                    except Exception:
                        pass
                    st.rerun()
            if _ig_on and _ig_src:
                st.caption(f"On watchlist · {_ig_src}")

        # ── helper renderers ────────────────────────────────────────────
        # helpers and fetch_analyzer defined at module level

        if callable(render_detail):
            render_detail(str(az_ticker).strip().upper())
        else:
            info, hist, eps_history, eps_forward = fetch_analyzer(az_ticker)

            # ── Resolve scan result first — needed for fuel merge and px fallback ───
            scan_r  = next((r for r in ok if r["ticker"] == az_ticker), None)
            ign_sc  = scan_r["ignition_score"] if scan_r else None
            fuel_sc = scan_r["fuel_score"]     if scan_r else None
            rvol    = scan_r["rvol"]           if scan_r else None
            reasons = scan_r.get("reasons", []) if scan_r else []

            # ── Merge fetch_fuel into info (both hit yfinance separately; when one is
            # rate-limited the other may succeed — merging guarantees best available data)
            az_fuel = scan_r["fuel"] if scan_r else fetch_fuel(az_ticker)
            _AZ_FUEL_MAP = {
                "short_pct_float": "shortPercentOfFloat", "float_shares": "floatShares",
                "high_52w": "fiftyTwoWeekHigh", "days_to_cover": "shortRatio",
                "target_mean": "targetMeanPrice", "sector": "sector", "name": "shortName",
            }
            for fk, ik in _AZ_FUEL_MAP.items():
                fv = az_fuel.get(fk)
                if fv is not None and fv != "" and not info.get(ik):
                    info[ik] = fv

            # ── Parse core fields with multi-source fallbacks ─────────────────
            px    = float(info.get("currentPrice") or info.get("regularMarketPrice") or
                          info.get("previousClose") or
                          (scan_r["price"] if scan_r and scan_r.get("price") else 0) or 0)
            try:
                import cascade_engine as _ig_px_ce
                _ig_live = _ig_px_ce.live_prices([az_ticker], use_dump=True)
                if az_ticker in _ig_live:
                    px = float(_ig_live[az_ticker])
                elif str(az_ticker).strip().upper() in _ig_live:
                    px = float(_ig_live[str(az_ticker).strip().upper()])
            except Exception:
                pass
            name  = info.get("shortName") or info.get("longName") or az_fuel.get("name") or az_ticker
            sec   = info.get("sector")   or az_fuel.get("sector") or ""
            ind   = info.get("industry") or ""
            sec_display = f"{sec} / {ind}" if (sec and ind) else (sec or ind or "--")
            mcap  = info.get("marketCap")
            pe    = info.get("trailingPE")
            fwpe  = info.get("forwardPE")
            pb    = info.get("priceToBook")
            ps    = info.get("priceToSalesTrailing12Months")
            beta  = info.get("beta")
            hi52  = info.get("fiftyTwoWeekHigh") or az_fuel.get("high_52w") or 0
            lo52  = info.get("fiftyTwoWeekLow") or 0
            spf   = info.get("shortPercentOfFloat") or az_fuel.get("short_pct_float")
            sratio= info.get("shortRatio") or az_fuel.get("days_to_cover")
            am    = info.get("targetMeanPrice") or az_fuel.get("target_mean")
            al    = info.get("targetLowPrice");  ahigh = info.get("targetHighPrice")
            nana  = info.get("numberOfAnalystOpinions") or 0
            recky = info.get("recommendationKey") or ""
            rg    = info.get("revenueGrowth");   eg  = info.get("earningsGrowth")
            pm    = info.get("profitMargins");   om  = info.get("operatingMargins")
            roe   = info.get("returnOnEquity");  roa = info.get("returnOnAssets")
            deq   = info.get("debtToEquity");    cr  = info.get("currentRatio")
            fl    = info.get("floatShares") or az_fuel.get("float_shares")
            inst_pct = az_fuel.get("inst_pct")
            ins_buys = az_fuel.get("insider_buys", 0)
            ins_net  = az_fuel.get("insider_net_buy_usd", 0.0)
            news_cnt = az_fuel.get("news_count_48h", 0)
            aus   = ((am - px) / px * 100) if (am and px and px > 0) else None
            rng52 = ((px - lo52) / (hi52 - lo52) * 100) if (hi52 and lo52 and hi52 != lo52) else None

            # ── Technicals from history (same bar-count gates as Stock Lookup) ─
            rsi_v = ma50_v = ma200_v = macd_v = macd_s = vol_avg = vol_td = None
            pct1d = pct5d = pct1m = pct3m = atr = None
            bb_upper = bb_mid = bb_lower = None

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
                    if scan_r and scan_r.get("rvol") and vol_avg > 0:
                        vol_td = vol_avg * scan_r["rvol"] * expected_vol_fraction(390)
                    else:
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
                if _hi_c and _lo_c and _cl_c and len(cl) >= 15:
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
                    bstd = cl.rolling(20).std()
                    bb_mid = float(bm.iloc[-1])
                    bb_upper = float((bm + 2 * bstd).iloc[-1])
                    bb_lower = float((bm - 2 * bstd).iloc[-1])

            # ── Signal pills ─────────────────────────────────────────────────
            pills_html = ""
            if rsi_v is not None:
                if rsi_v < 30:   pills_html += az_pill("RSI Oversold", True)
                elif rsi_v > 70: pills_html += az_pill("RSI Overbought", False)
                elif 45 < rsi_v < 65: pills_html += az_pill("RSI Sweet Spot", True)
                else:            pills_html += az_pill("RSI Neutral", None)
            if macd_v is not None and macd_s is not None:
                pills_html += az_pill("MACD Bullish" if macd_v > macd_s else "MACD Bearish", macd_v > macd_s)
            if ma50_v is not None and ma200_v is not None:
                pills_html += az_pill("Golden Cross" if ma50_v > ma200_v else "Death Cross", ma50_v > ma200_v)
            elif info.get("_scan_golden_cross") is not None:
                pills_html += az_pill("Golden Cross" if info["_scan_golden_cross"] >= 1 else "No Golden Cross",
                                     info["_scan_golden_cross"] >= 1)
            if vol_avg and vol_td:
                if vol_td > vol_avg * 1.5: pills_html += az_pill("High Volume", True)
                elif vol_td < vol_avg * 0.5: pills_html += az_pill("Low Volume", None)
            if spf and spf > 0.15: pills_html += az_pill("High Short Interest", None)
            if aus is not None and aus > 15:
                pills_html += az_pill(f"Analyst Upside {aus:.0f}%", True)
            elif aus is not None and aus < -10:
                pills_html += az_pill(f"Above Target {aus:.0f}%", False)
            if scan_r and scan_r.get("igniting"): pills_html += az_pill("IGNITING NOW", True)
            if scan_r and scan_r.get("gap_reversal"): pills_html += az_pill("GAP REVERSAL", False)
            if scan_r and scan_r.get("new_hod"): pills_html += az_pill("New HOD", True)

            # ── Header metrics ───────────────────────────────────────────────
            m1, m2, m3, m4, m5, m6 = st.columns(6)
            m1.metric("Price", f"${px:.2f}" if px else "--")
            m2.metric("Ignition", f"{ign_sc:.0f}" if ign_sc is not None else "--")
            m3.metric("Fuel", f"{fuel_sc:.0f}" if fuel_sc is not None else "--")
            m4.metric("RVOL", f"{rvol:.1f}x" if rvol else "--")
            m5.metric("52W Pos", f"{rng52:.0f}%" if rng52 is not None else "--")
            m6.metric("Target", f"${am:.2f}" if am else "--",
                      delta=f"{aus:.1f}%" if aus is not None else None)

            st.markdown(
                f"<div style='margin:6px 0 4px;font-family:Plus Jakarta Sans,sans-serif'>"
                f"<strong style='color:#ffffff'>{name}</strong>"
                f"  <span style='color:#7a9ab8;font-size:13px'>{sec_display}</span></div>",
                unsafe_allow_html=True,
            )
            if pills_html:
                st.markdown(f"<div style='margin:6px 0 14px'>{pills_html}</div>", unsafe_allow_html=True)

            st.markdown("<hr style='border-color:#1e3a5f;margin:12px 0'>", unsafe_allow_html=True)

            # ── Three column layout ──────────────────────────────────────────
            colA, colB, colC = st.columns(3)

            # ── COLUMN A: Price Range Analysis ──────────────────────────────
            with colA:
                az_section("Price Range Analysis")

                # 52-week channel visual
                if hi52 and lo52 and px:
                    pct_pos = max(0.0, min(1.0, (px - lo52) / (hi52 - lo52))) if hi52 != lo52 else 0.5
                    bar_pct = int(pct_pos * 100)
                    # Color: near low=red, mid=amber, near high=green
                    bar_col = "#3fbf7f" if pct_pos > 0.7 else ("#d0b040" if pct_pos > 0.35 else "#9E1B2F")
                    st.markdown(
                        f"<div style='background:#0d1e33;border:1px solid #1e3a5f;border-radius:8px;"
                        f"padding:14px 16px;margin-bottom:12px'>"
                        f"<div style='display:flex;justify-content:space-between;font-family:Space Mono,monospace;"
                        f"font-size:11px;color:#7a9ab8;margin-bottom:6px'>"
                        f"<span>52W Low ${lo52:.2f}</span><span>52W High ${hi52:.2f}</span></div>"
                        f"<div style='background:#122540;border-radius:4px;height:8px;position:relative;overflow:visible'>"
                        f"<div style='background:{bar_col};width:{bar_pct}%;height:100%;border-radius:4px'></div>"
                        f"<div style='position:absolute;top:-18px;left:calc({bar_pct}% - 1px);"
                        f"font-family:Space Mono,monospace;font-size:10px;color:{bar_col}'>"
                        f"${px:.2f}</div></div>"
                        f"<div style='margin-top:10px;font-family:Space Mono,monospace;font-size:11px;color:#b0c8e8'>"
                        f"Position: <strong style='color:{bar_col}'>{rng52:.1f}% of 52W range</strong></div>"
                        f"</div>",
                        unsafe_allow_html=True,
                    )

                # Bollinger Bands channel
                if bb_upper and bb_lower and bb_mid and px:
                    bw = bb_upper - bb_lower
                    bpos = max(0.0, min(1.0, (px - bb_lower) / bw)) if bw > 0 else 0.5
                    bpct = int(bpos * 100)
                    bcol = "#9E1B2F" if bpos > 0.85 else ("#3fbf7f" if bpos < 0.15 else "#8baac8")
                    bb_label = "Near upper band (overbought)" if bpos > 0.85 else ("Near lower band (oversold)" if bpos < 0.15 else "Inside bands (neutral)")
                    st.markdown(
                        f"<div style='background:#0d1e33;border:1px solid #1e3a5f;border-radius:8px;"
                        f"padding:14px 16px;margin-bottom:12px'>"
                        f"<div style='display:flex;justify-content:space-between;font-family:Space Mono,monospace;"
                        f"font-size:11px;color:#7a9ab8;margin-bottom:6px'>"
                        f"<span>BB Lower ${bb_lower:.2f}</span><span>BB Upper ${bb_upper:.2f}</span></div>"
                        f"<div style='background:#122540;border-radius:4px;height:8px;position:relative;overflow:visible'>"
                        f"<div style='position:absolute;left:50%;width:1px;height:100%;background:#1e3a5f'></div>"
                        f"<div style='background:{bcol};width:{bpct}%;height:100%;border-radius:4px'></div>"
                        f"<div style='position:absolute;top:-18px;left:calc({bpct}% - 1px);"
                        f"font-family:Space Mono,monospace;font-size:10px;color:{bcol}'>${px:.2f}</div></div>"
                        f"<div style='margin-top:10px;font-family:Space Mono,monospace;font-size:11px;color:#b0c8e8'>"
                        f"Bollinger: <strong style='color:{bcol}'>{bb_label}</strong></div>"
                        f"<div style='margin-top:4px;font-family:Space Mono,monospace;font-size:11px;color:#7a9ab8'>"
                        f"Mid (20MA): ${bb_mid:.2f} · Width: ${bw:.2f}</div>"
                        f"</div>",
                        unsafe_allow_html=True,
                    )

                az_section("Price Performance")
                perf_rows = [
                    mrow("1 Day", "Daily price change vs yesterday's close.", pct_color(pct1d)),
                    mrow("5 Day", "Five trading days — roughly one calendar week.", pct_color(pct5d)),
                    mrow("1 Month", "~22 trading days. Shows the near-term trend.", pct_color(pct1m)),
                    mrow("3 Month", "~66 trading days (one quarter). Used by institutions.", pct_color(pct3m)),
                ]
                st.markdown(f"<table style='width:100%;border-collapse:collapse'><tbody>{''.join(perf_rows)}</tbody></table>", unsafe_allow_html=True)

            # ── COLUMN B: Technical Signals + Short/Growth ───────────────────
            with colB:
                az_section("Technical Signals")
                tech_rows = []
                if rsi_v is not None:
                    if rsi_v < 30:    ri, rc = "Oversold — potential bounce", "#3fbf7f"
                    elif rsi_v < 45:  ri, rc = "Weak — losing momentum", "#9E1B2F"
                    elif rsi_v < 55:  ri, rc = "Neutral — no clear direction", "#8baac8"
                    elif rsi_v < 70:  ri, rc = "Strong — uptrend confirmed", "#3fbf7f"
                    else:             ri, rc = "Overbought — pullback possible", "#9E1B2F"
                    tech_rows.append(mrow("RSI (14d)", "Relative Strength Index 0-100. Below 30 = oversold. Above 70 = overbought. 45-70 = momentum sweet spot.", f"<span style='color:{rc};font-family:Space Mono,monospace'>{rsi_v:.1f}</span> <span style='font-size:11px;color:#7a9ab8'>{ri}</span>"))
                if macd_v is not None:
                    mi = "Bullish — momentum building" if macd_v > macd_s else "Bearish — momentum fading"
                    mc2 = "#3fbf7f" if macd_v > macd_s else "#9E1B2F"
                    tech_rows.append(mrow("MACD", "Moving Average Convergence Divergence. MACD above signal line = buyers in control.", f"<span style='color:{mc2};font-family:Space Mono,monospace'>{macd_v:.4f}</span> <span style='font-size:11px;color:#7a9ab8'>{mi}</span>"))
                if ma50_v and px:
                    pvs = (px - ma50_v) / ma50_v * 100
                    m5i = "Extended — may be overbought" if pvs > 5 else ("Just above — ideal zone" if pvs > 0 else ("Just below — watch reclaim" if pvs > -5 else "Well below — downtrend"))
                    m5c = "#3fbf7f" if 0 < pvs < 5 else ("#d0b040" if pvs > 5 else ("#d0b040" if pvs > -5 else "#9E1B2F"))
                    tech_rows.append(mrow("50-Day MA", "50-Day Moving Average. Price just above = support. Just below = watch for reclaim.", f"${ma50_v:.2f} <span style='color:{m5c};font-size:11px'>({'+' if pvs >= 0 else ''}{pvs:.1f}%)</span>"))
                if ma200_v:
                    m2i = "Golden Cross — long-term uptrend" if (ma50_v and ma50_v > ma200_v) else "Death Cross — long-term downtrend"
                    m2c = "#3fbf7f" if (ma50_v and ma50_v > ma200_v) else "#9E1B2F"
                    tech_rows.append(mrow("200-Day MA", "200-Day Moving Average. Golden Cross (50MA above 200MA) = major bull signal.", f"${ma200_v:.2f} <span style='font-size:11px;color:{m2c}'>{m2i}</span>"))
                if vol_avg and vol_td:
                    vr = vol_td / vol_avg
                    vi = "Very high" if vr > 2 else ("High" if vr > 1.5 else ("Normal" if vr > 0.5 else "Low"))
                    vc = "#3fbf7f" if vr > 1.5 else ("#8baac8" if vr > 0.5 else "#d0b040")
                    tech_rows.append(mrow("Volume", "Today's volume vs 20-day average. High volume confirms moves.", f"<span style='color:{vc};font-family:Space Mono,monospace'>{vr:.2f}x avg</span> <span style='font-size:11px;color:#7a9ab8'>{vi}</span>"))
                if ign_sc is not None:
                    ic = "#f5a623" if ign_sc >= 70 else ("#c47d0e" if ign_sc >= 50 else "#4a6a8a")
                    tech_rows.append(mrow("Ignition Score", "Live momentum score from RVOL, volume surge, velocity, VWAP, HOD, RSI, MACD (0-100).", f"<span style='color:{ic};font-family:Space Mono,monospace;font-size:15px;font-weight:500'>{ign_sc:.0f}</span>"))
                if tech_rows:
                    st.markdown(f"<table style='width:100%;border-collapse:collapse'><tbody>{''.join(tech_rows)}</tbody></table>", unsafe_allow_html=True)

                az_section("Short Interest & Growth")
                si_rows = []
                if spf is not None:
                    si_rows.append(mrow("Short % Float",  "% of float sold short. 15%+ = squeeze fuel if price runs.",          az_tag(spf * 100, 20, 10, "{:.1f}", "%")))
                if sratio is not None:
                    si_rows.append(mrow("Days to Cover",   "Shares short / avg vol. High = forced shorts if price rises.",        az_tag(sratio, 5, 3, "{:.1f}", "d")))
                if ins_buys > 0:
                    ins_col = "#3fbf7f" if ins_net > 0 else "#9E1B2F"
                    _ins_tone = "mw-good" if ins_net > 0 else "mw-bad"
                    si_rows.append(mrow("Insider Buying",  "Net insider buys last 90d (SEC Form 4).", f"<span class='{_ins_tone}' style='font-family:Space Mono,monospace;color:{ins_col}'>{ins_buys} buys · ${ins_net/1e3:.0f}K net</span>"))
                elif ins_net < 0:
                    si_rows.append(mrow("Insider Activity","Net insider selling last 90d.", "<span class='mw-bad' style='font-family:Space Mono,monospace;color:#9E1B2F'>net selling</span>"))
                if news_cnt:
                    si_rows.append(mrow("News 48h",        "Headlines in last 48 hours. Momentum needs a catalyst.", f"<span style='font-family:Space Mono,monospace;color:#b0c8e8'>{news_cnt} headlines</span>"))
                if rg is not None:
                    si_rows.append(mrow("Revenue Growth",  "YoY revenue growth. Double-digit = attractive to institutions.",      az_tag(rg * 100, 10, 3, "{:.1f}", "%")))
                if eg is not None:
                    si_rows.append(mrow("Earnings Growth", "YoY EPS growth. Growing faster than revenue = margin expansion.",     az_tag(eg * 100, 10, 3, "{:.1f}", "%")))
                _esp_pct = az_fuel.get("earnings_surprise")
                if _esp_pct is not None:
                    if _esp_pct >= 10:
                        _esp_tone, _esp_col = "mw-good", "#3fbf7f"
                    elif _esp_pct >= 0:
                        _esp_tone, _esp_col = "mw-mid", "#E87722"
                    else:
                        _esp_tone, _esp_col = "mw-bad", "#9E1B2F"
                    si_rows.append(mrow("Earnings Surprise", "Last quarter EPS vs analyst estimates. 10%+ beat = strong momentum fuel.", f"<span class='{_esp_tone}' style='font-family:Space Mono,monospace;color:{_esp_col}'>{_esp_pct:+.1f}%</span> vs estimates"))
                if fuel_sc is not None:
                    fc = "#3fbf7f" if fuel_sc >= 70 else ("#d0b040" if fuel_sc >= 50 else "#4a6a8a")
                    si_rows.append(mrow("Fuel Score", "Primed-to-move score (0-100).", f"<span style='color:{fc};font-family:Space Mono,monospace;font-size:15px;font-weight:500'>{fuel_sc:.0f}</span>"))
                if si_rows:
                    st.markdown(f"<table style='width:100%;border-collapse:collapse'><tbody>{''.join(si_rows)}</tbody></table>", unsafe_allow_html=True)
                else:
                    _why = "; ".join(info.get("_data_issues", [])) or "short interest not published for this symbol (common for ETFs and foreign listings)"
                    st.caption(f"Short interest unavailable — {_why}")

                az_section("Live Signals")
                if reasons:
                    sig_html = "".join(
                        f"<span style='display:inline-block;background:#0d1e33;color:#f5a623;"
                        f"border:1px solid #1e3a5f;border-radius:4px;font-family:Space Mono,monospace;"
                        f"font-size:11px;padding:2px 8px;margin:2px 3px 2px 0'>{r}</span>"
                        for r in reasons
                    )
                    st.markdown(sig_html, unsafe_allow_html=True)
                else:
                    st.caption("No active signals this scan.")

                az_section("Earnings Breakdown (EPS Trend)")
                render_eps_trend(eps_history, eps_forward,
                                 why='; '.join(info.get('_data_issues', [])),
                                 source=str(info.get('_eps_source') or ""))

                az_section("Dividend")
                render_dividend_info(info)

            # ── COLUMN C: Valuation + Financial Health + Analyst ────────────
            with colC:
                az_section("Valuation")
                val_rows = []
                if mcap is not None:
                    mc_str = f"${mcap/1e9:.2f}B" if mcap >= 1e9 else f"${mcap/1e6:.1f}M"
                    val_rows.append(mrow("Market Cap", "Total market value = share price × shares outstanding. Determines if this is micro/small/mid/large cap.", mc_str))
                if pe is not None:
                    val_rows.append(mrow(
                        "P/E Ratio", "Price per dollar of trailing earnings.",
                        az_tag_inv(pe, 40, 25, "{:.1f}", "x"),
                        metric_scale(pe, 0, 60, 25, 40, "good under 25x",
                                     higher=False, neg_bad=True)))
                if fwpe is not None:
                    val_rows.append(mrow(
                        "Forward P/E", "P/E on next-12-month estimates. Below trailing = growth expected.",
                        f"<span style='font-family:Space Mono,monospace;color:#b0c8e8'>{fwpe:.1f}x</span>",
                        metric_scale(fwpe, 0, 60, 25, 40, "good under 25x",
                                     higher=False, neg_bad=True)))
                if pb is not None:
                    val_rows.append(mrow(
                        "P/B Ratio", "Below 1 = under book value; above 3 = premium.",
                        az_tag_inv(pb, 6, 3, "{:.2f}", "x"),
                        metric_scale(pb, 0, 10, 3, 6, "good under 3x", higher=False)))
                if ps is not None:
                    val_rows.append(mrow(
                        "P/S Ratio", "Below 2x reasonable; above 10x = growth premium.",
                        az_tag_inv(ps, 10, 5, "{:.2f}", "x"),
                        metric_scale(ps, 0, 16, 5, 10, "good under 5x", higher=False)))
                if beta is not None:
                    val_rows.append(mrow("Beta", "Volatility vs S&P 500. 1.0 = market. 1.5 = 50% more volatile. Under 0.6 = defensive.", f"<span style='font-family:Space Mono,monospace;color:#b0c8e8'>{beta:.2f}</span>"))
                if fl is not None:
                    fl_str = f"{fl/1e9:.2f}B" if fl >= 1e9 else f"{fl/1e6:.0f}M"
                    val_rows.append(mrow("Float", "Tradeable shares. <20M = explosive on volume.", f"<span style='font-family:Space Mono,monospace;color:#b0c8e8'>{fl_str}</span>"))
                if inst_pct is not None:
                    val_rows.append(mrow("Institutional", "% held by institutions.", f"<span style='font-family:Space Mono,monospace;color:#b0c8e8'>{inst_pct:.1f}%</span>"))
                if val_rows:
                    st.markdown(f"<table style='width:100%;border-collapse:collapse'><tbody>{''.join(val_rows)}</tbody></table>", unsafe_allow_html=True)
                else:
                    _why = "; ".join(info.get("_data_issues", [])) or "yfinance returned no valuation fields — likely rate-limited; press Refresh"
                    st.caption(f"Valuation unavailable — {_why}")

                az_section("Financial Health")
                roce = info.get("_roce")
                gm = info.get("_gross_margin")
                if gm is None:
                    gm = info.get("grossMargins")
                opm = info.get("_op_margin")
                cfm = info.get("_cf_margin")
                fcfm = info.get("_fcf_margin")

                def _has(v):
                    try:
                        return v is not None and np.isfinite(float(v))
                    except (TypeError, ValueError):
                        return False

                hlth_rows = []
                if _has(roce): hlth_rows.append(mrow("ROCE", "Return on Capital Employed: operating income / (total assets − current liabilities). 15%+ is elite.", az_tag(roce * 100, 15, 8, "{:.1f}", "%"), metric_scale(roce * 100, 0, 40, 15, 8, "good 15%+")))
                if _has(gm): hlth_rows.append(mrow("Gross Margin", "Gross profit / revenue — the moat test. 60%+ means pricing power.", az_tag(gm * 100, 50, 30, "{:.1f}", "%"), metric_scale(gm * 100, 0, 80, 50, 30, "good 50%+")))
                if _has(opm): hlth_rows.append(mrow("Operating Margin", "Operating income / revenue — what's left after running the business.", az_tag(opm * 100, 15, 5, "{:.1f}", "%"), metric_scale(opm * 100, 0, 40, 15, 5, "good 15%+")))
                elif _has(om): hlth_rows.append(mrow("Operating Margin", "Operating income / revenue.", az_tag(om * 100, 15, 5, "{:.1f}", "%"), metric_scale(om * 100, 0, 40, 15, 5, "good 15%+")))
                if _has(cfm): hlth_rows.append(mrow("Cash Flow Margin", "Operating cash flow / revenue — earnings are an opinion, cash is a fact.", az_tag(cfm * 100, 15, 8, "{:.1f}", "%"), metric_scale(cfm * 100, 0, 40, 15, 8, "good 15%+")))
                if _has(fcfm): hlth_rows.append(mrow("FCF Margin", "Free cash flow / revenue — cash left after capex.", az_tag(fcfm * 100, 10, 5, "{:.1f}", "%"), metric_scale(fcfm * 100, 0, 30, 10, 5, "good 10%+")))
                if _has(pm): hlth_rows.append(mrow("Profit Margin", "Net income / revenue.", az_tag(pm * 100, 15, 5, "{:.1f}", "%"), metric_scale(pm * 100, 0, 40, 15, 5, "good 15%+")))
                if _has(roe): hlth_rows.append(mrow("ROE", "Return on equity.", az_tag(roe * 100, 15, 8, "{:.1f}", "%"), metric_scale(roe * 100, 0, 40, 15, 8, "good 15%+")))
                if _has(roa): hlth_rows.append(mrow("ROA", "Return on assets.", az_tag(roa * 100, 8, 4, "{:.1f}", "%"), metric_scale(roa * 100, 0, 20, 8, 4, "good 8%+")))
                if _has(deq): hlth_rows.append(mrow("Debt / Equity", "Leverage — lower is safer.", az_tag_inv(deq, 150, 80, "{:.0f}", "%"), metric_scale(deq, 0, 250, 80, 150, "good under 80%", higher=False)))
                if _has(cr): hlth_rows.append(mrow("Current Ratio", "Short-term assets / liabilities. Above 1.5 healthy.", az_tag(cr, 1.5, 1.0, "{:.2f}", "x"), metric_scale(cr, 0, 3, 1.5, 1.0, "good 1.5x+")))
                if hlth_rows:
                    st.markdown(f"<table style='width:100%;border-collapse:collapse'><tbody>{''.join(hlth_rows)}</tbody></table>", unsafe_allow_html=True)
                scan_rows = []
                for lab, key, hi, lo, fmt, suf, tip, scale in (
                    ("Piotroski", "_scan_piotroski", 7, 5, "{:.0f}", "/9", "9-point fundamental health score from the nightly scan. 7+ = fortress.", (0, 9, 7, 5, "good 7+")),
                    ("Golden Cross", "_scan_golden_cross", 1, 0.5, "{:.1f}", "", "1 = 50MA above 200MA in the nightly scan.", (0, 1, 1, 0.5, "good 1")),
                    ("ROIC", "_scan_roic", 0.15, 0.08, "{:.1%}", "", "Return on invested capital.", None),
                    ("MFI", "_scan_mfi", 55, 45, "{:.0f}", "", "Money Flow Index from the nightly scan.", (0, 100, 55, 45, "good 55+")),
                    ("Squeeze Score", "_scan_squeeze_score", 60, 40, "{:.0f}", "", "Nightly short-squeeze composite.", (0, 100, 60, 40, "good 60+")),
                    ("Clean Setup", "_scan_clean_setup", 60, 40, "{:.0f}", "", "Clean Setup preset score from the nightly scan.", (0, 100, 60, 40, "good 60+")),
                ):
                    v = info.get(key)
                    if key == "_scan_squeeze_score" and v is None:
                        v = info.get("_scan_squeeze")
                    try:
                        v = float(v)
                    except (TypeError, ValueError):
                        continue
                    if not np.isfinite(v):
                        continue
                    if key == "_scan_roic":
                        bar = metric_scale(v * 100, 0, 40, 15, 8, "good 15%+")
                    else:
                        bar = metric_scale(v, scale[0], scale[1], scale[2], scale[3], scale[4])
                    scan_rows.append(mrow(lab, tip, az_tag(v, hi, lo, fmt, suf), bar))
                if scan_rows:
                    az_section("Nightly Scan Signals")
                    st.markdown(
                        f"<table style='width:100%;border-collapse:collapse'><tbody>{''.join(scan_rows)}</tbody></table>",
                        unsafe_allow_html=True)

                if am:
                    az_section("Analyst Consensus")
                    rcol = "#3fbf7f" if "buy" in recky.lower() else ("#9E1B2F" if "sell" in recky.lower() else "#d0b040")
                    rdisp = recky.replace("_", " ").title() if recky else "--"
                    an_rows = [
                        mrow("Recommendation", "Wall Street consensus: Strong Buy / Buy / Hold / Sell. Aggregates all analyst ratings.", f"<span style='color:{rcol};font-weight:500'>{rdisp}</span> <span style='font-size:11px;color:#7a9ab8'>({nana} analysts)</span>"),
                        mrow("Mean Target", "Average 12-month analyst price target. Implies expected upside/downside from current price.", f"${am:.2f}" + (f" <span style='font-size:11px;color:{'#3fbf7f' if aus and aus > 0 else '#9E1B2F'}'>({'+' if aus and aus >= 0 else ''}{aus:.1f}%)</span>" if aus else "")),
                        mrow("Target Range", "Low-to-high analyst target spread. Wide range = high uncertainty. Narrow = strong consensus.", f"${al:.2f} – ${ahigh:.2f}" if (al and ahigh) else "--"),
                    ]
                    st.markdown(f"<table style='width:100%;border-collapse:collapse'><tbody>{''.join(an_rows)}</tbody></table>", unsafe_allow_html=True)

                # Catalyst tags from scan
                f_data = scan_r["fuel"] if scan_r else {}
                cat_tags = f_data.get("catalyst_tags") or []
                bimodal = f_data.get("bimodal_event", False)
                dtc_val = f_data.get("days_to_cover")
                ed = f_data.get("earnings_days")
                if cat_tags or bimodal or (dtc_val and dtc_val >= 5):
                    az_section("Catalysts Detected")
                    cat_html = build_catalyst_tags_html(az_ticker, cat_tags, bimodal, dtc_val, ed)
                    suppressed = f_data.get("catalyst_suppressed") or []
                    if suppressed:
                        for s in suppressed:
                            cat_html += (
                                f"<span style='font-family:Space Mono,monospace;font-size:10px;"
                                f"color:#7a9ab8;border:1px dashed #1e3a5f;border-radius:4px;"
                                f"padding:1px 6px;margin:2px 3px 2px 0;text-decoration:line-through;"
                                f"display:inline-block'>{s.upper()}</span>"
                            )
                    if f_data.get("latest_headline"):
                        cat_html += f"<div style='margin-top:8px;font-size:11px;color:#7a9ab8'>{f_data['latest_headline']}</div>"
                    st.markdown(cat_html, unsafe_allow_html=True)



    with st.expander("📖 Reference key", expanded=False):
        render_reference_key()

    with st.expander("Metric guide - what everything means"):
        st.markdown("""
    **The two halves of the Score**

    - **Ignition (60% of Score)** answers *"is money flowing in right now?"* It is rebuilt
      from live bars every refresh. Its loudest inputs are **RVOL** (today's volume vs the
      20-day norm for this time of day) and the **volume Surge** in the last 3 minutes.
      Price **Velocity/Acceleration**, a **VWAP** reclaim, a **new High of Day**, RSI in the
      55-75 thrust zone, and a fresh MACD cross round it out.
    - **Fuel (40% of Score)** answers *"is this stock primed to make a big move?"* High
      **short % of float** means forced buyers if price runs. **Insider net buying** means
      informed accumulation. **Fresh news** provides the catalyst. **Small float** makes
      moves violent. **Near 52-week highs** is where momentum lives.

    **IGNITING NOW banner / urgent phone alert**

    Fires only when ALL of these confirm on the same refresh - the footprint of the first
    minutes of a real momentum leg:
    - RVOL at least 2x normal pace (pace follows the real U-shaped intraday volume curve,
      so 9:45 AM readings are no longer inflated)
    - Last-3-bar volume surge at least 2x the session average
    - Positive 5-minute velocity
    - A new high of day OR a VWAP reclaim within the last few bars
    - AND the stock is NOT down hard on the day (no big gap-down, day change above -4%)

    **GAP REVERSAL banner (teal) / high-priority phone alert**

    The same live footprint firing while the stock is down 4%+ on the day or gapped down
    4%+ at the open - usually a post-earnings flush being bought. This is a bounce attempt
    inside a selloff: a real, tradable pattern, but a different and riskier trade than
    fresh ignition. Bounces in crushed stocks fail more often than breakouts in strong
    ones, which is why it gets its own label instead of the IGNITING banner.

    **Alert feed** logs each ticker once per day, the first time it crosses your score
    threshold or ignites. Phone pushes mirror the feed when ntfy is configured.

    **Chart**: candles are 1-minute bars for the current session; the amber line is VWAP -
    price above it means buyers control the session. Volume bars underneath confirm whether
    a move has real participation.

    **NightlyRank vs Score**: NightlyRank is how the stock graded in last night's screener
    dump (yesterday's homework). Score is the live grade. A high NightlyRank with a surging
    Ignition number is the combination this tool exists to catch.

    *Detects momentum early; does not predict the future. Not financial advice.*
    """)


if __name__ == "__main__":
    render_ignition_scanner_tab()
