"""
cascade_engine.py — the Global Flow Cascade engine behind Money Maker.

Concept: money propagates through the world's assets in repeatable paths —
fast, frictionless nodes react first (crypto, FX, semis), slow heavy ones
last. This engine estimates the directed lead-lag graph empirically, detects
flow waves entering upstream nodes, and forecasts the downstream nodes the
wave historically reaches — with the lag and hit rate attached.

Layers:
  0. Forced Flow Calendar  — mechanical, scheduled flows (rebalances, OpEx…)
  1. Pressure System       — global net liquidity nowcast (FRED + stablecoins)
  2. Sentinels             — 24/7 early-warning assets
  3. Cascade Graph         — the storm tracks themselves

All estimation is walk-forward-safe: edges at time t use only data <= t.
"""
from __future__ import annotations
import os
import io
import json
import re
import warnings
import zipfile
from datetime import date, datetime, timedelta, timezone

try:
    from mw_paths import data_dir as _mw_data_dir
except ImportError:
    def _mw_data_dir() -> str:
        d = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
        os.makedirs(d, exist_ok=True)
        return d

try:
    from mw_log import log_exc as _log_exc
except ImportError:
    def _log_exc(where, exc):
        pass

try:
    from mw_secrets import alpaca_key_pair as _alpaca_key_pair
except ImportError:
    def _alpaca_key_pair():
        return "", ""

import numpy as np
import pandas as pd
import requests

# ── universe of nodes ────────────────────────────────────────────────
# symbol: (label, group). Groups: sector, factor, country, commodity,
# rates, fx, crypto, theme, vol
NODES = {
    "SPY": ("S&P 500", "core"), "QQQ": ("Nasdaq 100", "core"),
    "IWM": ("Small Caps", "core"), "DIA": ("Dow", "core"),
    "XLK": ("Technology", "sector"), "XLF": ("Financials", "sector"),
    "XLE": ("Energy", "sector"), "XLV": ("Healthcare", "sector"),
    "XLI": ("Industrials", "sector"), "XLY": ("Cons. Cyclical", "sector"),
    "XLP": ("Cons. Staples", "sector"), "XLB": ("Materials", "sector"),
    "XLU": ("Utilities", "sector"), "XLRE": ("Real Estate", "sector"),
    "XLC": ("Communication", "sector"),
    "SMH": ("Semiconductors", "theme"), "XBI": ("Biotech", "theme"),
    "ITA": ("Defense", "theme"), "KRE": ("Regional Banks", "theme"),
    "IYT": ("Transports", "theme"), "TAN": ("Solar", "theme"),
    "URA": ("Uranium", "theme"), "COPX": ("Copper Miners", "theme"),
    "GDX": ("Gold Miners", "theme"), "ARKK": ("High Beta Innov.", "theme"),
    "MTUM": ("Momentum", "factor"), "VLUE": ("Value", "factor"),
    "QUAL": ("Quality", "factor"), "USMV": ("Low Vol", "factor"),
    "EEM": ("Emerging Mkts", "country"), "FXI": ("China", "country"),
    "EWJ": ("Japan", "country"), "EWG": ("Germany", "country"),
    "INDA": ("India", "country"), "EWZ": ("Brazil", "country"),
    "GLD": ("Gold", "commodity"), "SLV": ("Silver", "commodity"),
    "CPER": ("Copper", "commodity"), "USO": ("Oil", "commodity"),
    "UNG": ("Nat Gas", "commodity"), "DBA": ("Agriculture", "commodity"),
    "TLT": ("20y Treasuries", "rates"), "IEF": ("10y Treasuries", "rates"),
    "HYG": ("High Yield", "rates"), "LQD": ("IG Credit", "rates"),
    "TIP": ("TIPS", "rates"),
    "UUP": ("US Dollar", "fx"), "FXY": ("Yen", "fx"), "FXE": ("Euro", "fx"),
    "BTC-USD": ("Bitcoin", "crypto"), "ETH-USD": ("Ethereum", "crypto"),
    "SOL-USD": ("Solana", "crypto"),
    "^VIX": ("VIX", "vol"),
    # ── wide-net expansion ──
    "XOP": ("Oil & Gas E&P", "theme"), "OIH": ("Oil Services", "theme"),
    "XME": ("Metals & Mining", "theme"), "KWEB": ("China Internet", "theme"),
    "IGV": ("Software", "theme"), "CIBR": ("Cybersecurity", "theme"),
    "XHB": ("Homebuilders", "theme"), "JETS": ("Airlines", "theme"),
    "XRT": ("Retail", "theme"), "PBW": ("Clean Energy", "theme"),
    "LIT": ("Lithium/Battery", "theme"), "IBB": ("Biotech LC", "theme"),
    "RSP": ("S&P Equal Weight", "breadth"),
    "EWY": ("South Korea", "country"), "EWT": ("Taiwan", "country"),
    "EWU": ("UK", "country"), "EWC": ("Canada", "country"),
    "EWA": ("Australia", "country"), "EWW": ("Mexico", "country"),
    "SHY": ("2y Treasuries", "rates"), "EMB": ("EM Debt", "rates"),
    "MBB": ("Mortgages", "rates"), "BKLN": ("Bank Loans", "rates"),
    "PPLT": ("Platinum", "commodity"), "CORN": ("Corn", "commodity"),
    "WEAT": ("Wheat", "commodity"),
    "FXB": ("British Pound", "fx"),
    "^N225": ("Nikkei 225", "country"),
    # ── resource-security & conflict expansion ──
    # The 2020s cascade runs through supply chains, not just prices: critical
    # minerals, freight, food inputs and steel are where a shortage or a war
    # shows up first, often before the headline commodity moves.
    "REMX": ("Rare Earths & Strategic Metals", "commodity"),
    "SLX": ("Steel", "commodity"),
    "MOO": ("Agribusiness & Fertilizer", "commodity"),
    "WOOD": ("Timber", "commodity"),
    "BOAT": ("Global Shipping & Freight", "theme"),
    "PPA": ("Aerospace & Defense (broad)", "theme"),
    "SHLD": ("Global Defense", "theme"),
    "GRID": ("Smart Grid", "theme"),
    "PAVE": ("US Infrastructure", "theme"),
    "NLR": ("Nuclear Energy", "theme"),
    "GDXJ": ("Junior Gold Miners", "theme"),
    "SIL": ("Silver Miners", "theme"),
}

# canonical upstream sentinels (fast, frictionless)
# ── sector-flow constants (defined early: mega_scan uses them as defaults) ──
SECTOR_FLOW_LOOKBACK = 1
SECTOR_FLOW_WEIGHT = 8.0        # points added to the ~100-point cascade score
SECTOR_FLOW_MAX_BACK = 15       # how far back the day/range pickers may go

ENGINE_VERSION = "2.51"   # app.py checks this — push both files together

SENTINELS = ["BTC-USD", "ETH-USD", "FXY", "CPER", "GLD", "USO", "UNG", "SMH",
             "HYG", "^VIX", "KRE", "EMB", "UUP", "TLT", "^N225"]

# ratio sentinels — relationships that lead, computed from node closes
RATIO_SENTINELS = {
    "SMH/SPY":  ("Semis vs Market", "the AI-cycle leader — semis roll over before the index does"),
    "XLY/XLP":  ("Discretionary vs Staples", "consumer risk appetite — falling = defensive rotation"),
    "HYG/IEF":  ("Junk vs Treasuries", "credit risk appetite — the bond market's fear gauge"),
    "CPER/GLD": ("Copper vs Gold", "growth vs fear — Dr. Copper against the bunker asset"),
    "RSP/SPY":  ("Equal vs Cap Weight", "breadth — narrow rallies (falling ratio) are fragile"),
    "IWM/SPY":  ("Small vs Large", "risk breadth — small caps lead risk-on and risk-off"),
    "EEM/SPY":  ("EM vs US", "global liquidity reach — EM outperforms when dollars flow out"),
    "FXY/UUP":  ("Yen vs Dollar", "the carry trade's engine — yen surging against the dollar = unwind risk for every yen-funded position on earth"),
    "XLU/XLK":  ("Power vs Tech", "data-center electricity vs the AI multiple — utilities leading tech is the buildout-stress tell"),
    "IGV/SMH":  ("Software vs Semis", "the AI bill vs the AI spend — software lagging semis means the multiple is questioned before the capex stops"),
}


def ratio_sentinel_impulses(closes: pd.DataFrame) -> pd.DataFrame:
    """Impulse z + 63d trend for each ratio sentinel available in the data."""
    rows = []
    for pair, (name, meaning) in RATIO_SENTINELS.items():
        a, b = pair.split("/")
        if a not in closes.columns or b not in closes.columns:
            continue
        r = (closes[a] / closes[b]).dropna()
        if len(r) < IMPULSE_Z_WIN:
            continue
        imp5 = r.pct_change(IMPULSE_W)
        mu = imp5.rolling(IMPULSE_Z_WIN, min_periods=60).mean()
        sd = imp5.rolling(IMPULSE_Z_WIN, min_periods=60).std()
        z = float(((imp5 - mu) / sd).iloc[-1])
        t63 = float(r.iloc[-1] / r.iloc[-64] - 1) if len(r) > 64 else np.nan
        rows.append(dict(pair=pair, name=name, meaning=meaning,
                         z=round(z, 2) if np.isfinite(z) else np.nan,
                         trend63=round(t63, 4) if np.isfinite(t63) else np.nan))
    return pd.DataFrame(rows)

LOCAL_HISTORY = os.path.join(_mw_data_dir(), "history.parquet")
HISTORY_YEARS = 3
MANUAL_FEED = os.path.join(_mw_data_dir(), "cascade_manual.json")
_CAPE_CACHE = os.path.join(_mw_data_dir(), "shiller_cape.json")
# GuruFocus, 15 Nov 2026: 39.9×, about 43% above its 20-year average of 27.9.
# Long-run mean since the 1870s is ~17. Used only when a live pull and the
# user's own feed are both empty.
_CAPE_SNAPSHOT = {
    "value": 39.9,
    "asof": "2026-11-15",
    "mean": 17.2,
    "avg20": 27.9,
    "source": "GuruFocus published reading, 15 Nov 2026 (not a live pull)",
    "live": False,
}


def load_manual_feed() -> dict:
    """Numbers the dump cannot see — CAPE, crack spread, desk notes."""
    try:
        if os.path.exists(MANUAL_FEED):
            with open(MANUAL_FEED, "r", encoding="utf-8") as f:
                raw = json.load(f)
            return raw if isinstance(raw, dict) else {}
    except Exception as e:
        _log_exc("load_manual_feed", e)
    return {}


def save_manual_feed(feed: dict) -> None:
    os.makedirs(os.path.dirname(MANUAL_FEED), exist_ok=True)
    with open(MANUAL_FEED, "w", encoding="utf-8") as f:
        json.dump(feed, f, indent=2)


def _cape_num(v):
    try:
        x = float(v)
        return x if np.isfinite(x) and 5 < x < 80 else None
    except (TypeError, ValueError):
        return None


def _fetch_cape_live() -> dict | None:
    """One public page. Failure keeps the last cache or the Nov 2026 snapshot."""
    try:
        r = requests.get(
            "https://www.multpl.com/shiller-pe",
            timeout=8,
            headers={"User-Agent": "Mozilla/5.0"},
        )
        r.raise_for_status()
        m = re.search(
            r"Current Shiller PE Ratio is\s*([0-9]+(?:\.[0-9]+)?)",
            r.text, re.I)
        if not m:
            m = re.search(r"Shiller PE Ratio is\s*([0-9]+(?:\.[0-9]+)?)", r.text, re.I)
        val = _cape_num(m.group(1) if m else None)
        if val is None:
            return None
        return {
            "value": val,
            "asof": date.today().isoformat(),
            "mean": _CAPE_SNAPSHOT["mean"],
            "avg20": _CAPE_SNAPSHOT["avg20"],
            "source": "multpl.com Shiller PE page",
            "live": True,
        }
    except Exception as e:
        _log_exc("fetch_cape", e)
        return None


def shiller_cape(refresh: bool = False) -> dict:
    """Market Shiller CAPE. Manual feed wins, then a fresh pull, then cache, then snapshot."""
    manual = load_manual_feed()
    typed = _cape_num(manual.get("cape"))
    if typed is not None:
        return {
            "value": typed,
            "asof": str(manual.get("cape_asof") or "").strip() or "your feed",
            "mean": _CAPE_SNAPSHOT["mean"],
            "avg20": _CAPE_SNAPSHOT["avg20"],
            "source": "your Cascade feed",
            "live": False,
            "manual": True,
        }
    cached = {}
    try:
        if os.path.exists(_CAPE_CACHE):
            with open(_CAPE_CACHE, "r", encoding="utf-8") as f:
                cached = json.load(f) or {}
    except Exception:
        cached = {}
    fresh = False
    try:
        time_age = datetime.now().timestamp() - os.path.getmtime(_CAPE_CACHE)
        fresh = time_age < 20 * 3600 and _cape_num(cached.get("value")) is not None
    except Exception:
        fresh = False
    if not refresh:
        return cached if fresh else (cached if _cape_num(cached.get("value")) else dict(_CAPE_SNAPSHOT))
    live = _fetch_cape_live()
    out = live or (cached if _cape_num(cached.get("value")) else None) or dict(_CAPE_SNAPSHOT)
    if live:
        try:
            with open(_CAPE_CACHE, "w", encoding="utf-8") as f:
                json.dump(out, f)
        except Exception as e:
            _log_exc("shiller_cape.cache", e)
    return out


def _aicap_stress(closes: pd.DataFrame) -> tuple:
    """Stretched CAPE plus power, semis, or credit actually confirming it."""
    cape = _cape_num((shiller_cape() or {}).get("value"))
    if cape is None or cape < 35:
        return False, cape, ""
    xlu = _rel63(closes, "XLU", "XLK")
    smh = _rel63(closes, "SMH", "SPY")
    hyg = _rel63(closes, "HYG", "IEF")
    bits = [f"Shiller CAPE {cape:.1f}×"]
    hit = False
    if np.isfinite(xlu) and xlu > 0.02:
        hit = True
        bits.append(f"utilities leading tech ({xlu:+.0%}/63d)")
    if np.isfinite(smh) and smh < -0.03:
        hit = True
        bits.append(f"semis lagging the market ({smh:+.0%}/63d)")
    if np.isfinite(hyg) and hyg < -0.015:
        hit = True
        bits.append(f"credit backing away ({hyg:+.0%}/63d)")
    return hit, cape, "; ".join(bits)


def _data_read_path(preferred: str) -> str:
    """Prefer the repo data/ file; fall back to a temp copy on Cloud.

    If both exist, use whichever is newer — a read-only app dir can leave a
    shipped parquet in place while refreshes write to temp.
    """
    import tempfile
    tmp = os.path.join(tempfile.gettempdir(), "mw_" + os.path.basename(preferred))
    pref_ok = os.path.exists(preferred)
    tmp_ok = os.path.exists(tmp)
    if pref_ok and tmp_ok:
        try:
            if os.path.getmtime(tmp) > os.path.getmtime(preferred):
                return tmp
        except OSError:
            pass
        return preferred
    if pref_ok:
        return preferred
    if tmp_ok:
        return tmp
    return preferred


def _dump_mtime() -> float:
    """mtime of the dump npz, or 0 if it lives only in memory."""
    try:
        return os.path.getmtime(_data_read_path(LOCAL_DUMP))
    except OSError:
        return 0.0


def _data_write_path(preferred: str) -> str:
    """Write under data/ when the app dir is writable; otherwise temp."""
    import tempfile
    probe = preferred + ".wprobe"
    try:
        os.makedirs(os.path.dirname(preferred), exist_ok=True)
        with open(probe, "wb") as f:
            f.write(b"1")
        os.remove(probe)
        return preferred
    except Exception:
        try:
            if os.path.exists(probe):
                os.remove(probe)
        except Exception:
            pass
        return os.path.join(tempfile.gettempdir(), "mw_" + os.path.basename(preferred))

IMPULSE_W = 5          # days for the impulse return
IMPULSE_Z_WIN = 126    # z-score window
EDGE_HALFLIFE = None    # recency decay on edges — DISABLED, see note below.
# A 252-session test on dump-derived sector composites suggested half-life 84
# lifted OOS hit 59.5%->61.8%. It did NOT replicate on the real 804-session,
# 91-node panel: flat 49.2% / IC +0.006 vs half-life 84 49.2% / IC +0.009.
# The original result was small-sample noise (n=22) on smooth composites, so
# the parameter is off rather than carrying an unearned justification.
EDGE_TRAIN = 252       # days used to estimate edges (walk-forward)
EDGE_HORIZON = 10      # forward days an edge predicts
EDGE_MIN_ABS_IC = 0.13
WAVE_Z = 1.25          # |impulse z| to call a node "active"


# ── data ─────────────────────────────────────────────────────────────
def fetch_history(years: int = HISTORY_YEARS) -> pd.DataFrame:
    """Daily closes for all nodes. Local parquet first (offline/test seam),
    then yfinance batch download. Returns DataFrame[date x symbol]."""
    _hist_path = _data_read_path(LOCAL_HISTORY)
    if os.path.exists(_hist_path):
        df = pd.read_parquet(_hist_path)
        df.index = pd.to_datetime(df.index)
        df = df.sort_index()
        # refetch when stale (>4 calendar days) — but keep the stale copy
        # unless the fresh download actually succeeds (stale beats empty)
        # Fresh only if the cache reaches the last completed session. The old
        # "<= 4 calendar days" rule served Friday's close through Wednesday.
        if pd.Timestamp(df.index[-1]).normalize() >= _last_completed_session():
            # align on LOAD as well as after a fetch — a parquet written before
            # the calendar fix still contains weekend rows
            return _align_to_equity_calendar(df)
        stale_df = df
    else:
        stale_df = None
    global LAST_HISTORY_SOURCE
    closes = alpaca_history(list(NODES), years)          # ── PRIMARY: Alpaca
    missing = [s for s in NODES if s not in closes.columns
               or closes[s].dropna().empty] if not closes.empty else list(NODES)
    if missing:                                           # ── fallback: yfinance
        try:
            os.environ.setdefault("YF_DISABLE_CURL_CFFI", "1")
            import yfinance as yf
            start = (date.today() - timedelta(days=int(years * 365.25 + 30))).isoformat()
            raw = yf.download(missing, start=start, auto_adjust=True,
                              progress=False, group_by="column")
            yfc = raw["Close"] if isinstance(raw.columns, pd.MultiIndex) else raw
            if isinstance(yfc, pd.Series):
                yfc = yfc.to_frame(missing[0])
            yfc = yfc.dropna(how="all")
            yfc.index = pd.to_datetime(yfc.index).tz_localize(None)
            closes = yfc if closes.empty else closes.join(yfc, how="outer")
        except Exception as _ye:
            _log_exc("fetch_history.yfinance", _ye)
    if len(missing) < len(NODES):
        LAST_HISTORY_SOURCE = ("Alpaca (primary)"
                               + (f" + yfinance ({len(missing)} symbols)" if missing else ""))
    elif _alpaca_keys_simple()[0]:
        # keys ARE set — Alpaca returned nothing (rate limit, IEX gap, outage)
        LAST_HISTORY_SOURCE = "yfinance (Alpaca keys present but feed returned nothing)"
    else:
        LAST_HISTORY_SOURCE = "yfinance (Alpaca keys not set)"
    # weekends out BEFORE the ffill, so Friday's equity close is never carried
    # onto a Saturday/Sunday row created by the crypto columns
    closes = _align_to_equity_calendar(closes.dropna(how="all")).ffill(limit=5)
    # Coverage gate. "30 rows and 3 columns" let a Yahoo fallback that returned
    # SPY/QQQ/IWM overwrite a 3-year, 81-column cache — after which sentinels,
    # ratios, yen-carry and the whole cascade graph ran on a skeleton.
    _min_cols = max(3, int(0.80 * len(NODES)))
    _thin = (len(closes) < 30 or closes.shape[1] < _min_cols)
    if _thin and stale_df is not None and stale_df.shape[1] > closes.shape[1]:
        LAST_HISTORY_SOURCE = (f"stale cache kept — download covered only "
                               f"{closes.shape[1]}/{len(NODES)} nodes")
        return _align_to_equity_calendar(stale_df)
    if len(closes) < 30 or closes.shape[1] < 3:      # download truly failed
        if stale_df is not None:
            LAST_HISTORY_SOURCE = "stale cache (feeds unreachable — will retry)"
            return _align_to_equity_calendar(stale_df)
        return closes
    try:
        closes.to_parquet(_data_write_path(LOCAL_HISTORY))
    except Exception as _pe:
        _log_exc("fetch_history.parquet", _pe)
    return closes


def _last_completed_session(now: pd.Timestamp | None = None) -> pd.Timestamp:
    """The most recent weekday that should already have a close.

    Before ~5pm ET the current day's bar may not exist yet, so today only
    counts once the session is done. Weekends roll back to Friday. Holidays
    are not modelled — they just make the check one day conservative, which
    triggers a refetch rather than serving stale data.
    """
    if now is None:
        try:
            now = pd.Timestamp.now(tz="America/New_York")
        except Exception:
            now = pd.Timestamp.now(tz="UTC") - pd.Timedelta(hours=4)
    if getattr(now, "tzinfo", None) is not None:
        try:
            now = now.tz_convert("America/New_York")
        except Exception:
            pass
        hour = int(now.hour)
        d = pd.Timestamp(year=int(now.year), month=int(now.month), day=int(now.day))
    else:
        hour = int(now.hour)
        d = pd.Timestamp(now).normalize()
    if hour < 17:
        d -= pd.Timedelta(days=1)
    while d.dayofweek >= 5:
        d -= pd.Timedelta(days=1)
    return d


def _align_to_equity_calendar(df: pd.DataFrame) -> pd.DataFrame:
    """Drop weekend rows when any non-crypto column is present.

    Crypto trades every calendar day; equities trade weekdays. Joining them and
    forward-filling copied Friday's SPY onto Sat/Sun, so pct_change(5) treated
    those as real sessions with ~0% equity return — corrupting impulse
    z-scores, Spearman ICs, waves, sentinels and the backtest's "252 days".
    Monday's crypto bar still carries the weekend move. Holidays stay (the
    caller ffills them). A crypto-only frame keeps its weekends.
    """
    if df is None or df.empty:
        return df
    crypto = {c for c in df.columns if str(c).upper().endswith("-USD")}
    if not (set(df.columns) - crypto):
        return df                      # crypto only — weekends are real
    idx = pd.to_datetime(df.index)
    return df[idx.dayofweek < 5]


def refresh_history():
    """Force a fresh download, but restore the previous cache if the feeds
    fail — a manual refresh should never leave you with less than you had."""
    backup = None
    try:
        backup = pd.read_parquet(_data_read_path(LOCAL_HISTORY))
        backup.index = pd.to_datetime(backup.index)
    except Exception:
        pass
    try:
        os.remove(_data_read_path(LOCAL_HISTORY))
    except FileNotFoundError:
        pass
    except Exception:
        pass
    fresh = fetch_history()
    if (fresh is None or len(fresh) < 30) and backup is not None:
        global LAST_HISTORY_SOURCE
        try:
            backup.to_parquet(_data_write_path(LOCAL_HISTORY))
        except Exception:
            pass
        LAST_HISTORY_SOURCE = "previous cache (refresh failed — feeds unreachable)"
        return backup
    return fresh


# ── impulse + graph ──────────────────────────────────────────────────
def impulses(closes: pd.DataFrame) -> pd.DataFrame:
    """Cross-time z-score of the 5d return for every node — 'flow impulse'."""
    r = closes.pct_change(IMPULSE_W)
    mu = r.rolling(IMPULSE_Z_WIN, min_periods=60).mean()
    sd = r.rolling(IMPULSE_Z_WIN, min_periods=60).std()
    return (r - mu) / sd


def estimate_edges(closes: pd.DataFrame, asof: int | None = None,
                   train: int = EDGE_TRAIN, horizon: int = EDGE_HORIZON,
                   min_ic: float = EDGE_MIN_ABS_IC,
                   imp: pd.DataFrame | None = None,
                   fwd: pd.DataFrame | None = None) -> pd.DataFrame:
    """Directed lead-lag edges i -> j estimated on data up to `asof` (iloc).
    Edge = Spearman IC between impulse_i(t) and fwd-return_j(t+1..t+horizon).
    Walk-forward safe. Vectorized: all pairs in one rank-correlation pass
    (was a Python double loop — ~50x faster, identical semantics)."""
    if imp is None:
        imp = impulses(closes)
    if fwd is None:
        fwd = closes.shift(-horizon) / closes - 1.0
    T = len(closes)
    end = T - 1 if asof is None else asof
    lo = max(0, end - train)
    ii = imp.iloc[lo:end - horizon]
    ff = fwd.iloc[lo:end - horizon]
    cols = [c for c in closes.columns if ii[c].notna().sum() > 60]
    if not cols:
        return pd.DataFrame(columns=["source", "target", "ic", "hit_rate",
                                     "source_name", "target_name"])
    ii, ff = ii[cols], ff[cols]

    # rank-transform per column (Spearman = Pearson on ranks), then one
    # masked matmul gives every pairwise IC with pairwise-complete counts
    def _std_ranks(df):
        r = df.rank()
        m = df.notna().values
        v = r.values.copy()
        mu = np.nanmean(np.where(m, v, np.nan), axis=0)
        sd = np.nanstd(np.where(m, v, np.nan), axis=0)
        sd[sd == 0] = np.nan
        z = (v - mu) / sd
        z[~m] = 0.0
        return z, m

    Xz, Xm = _std_ranks(ii)
    Yz, Ym = _std_ranks(ff)
    # Recency weighting: the relationship a node had nine months ago should not
    # count as much as the one it had last month. Exponential decay over the
    # training window, half-life EDGE_HALFLIFE.
    # NOTE: kept as an option but OFF by default. On the real 804-session,
    # 91-node panel every half-life scored the same as flat weighting
    # (~49.2% OOS hit, IC ~+0.01). The earlier "improvement" came from a
    # 22-window test on smooth sector composites and did not replicate.
    if EDGE_HALFLIFE:
        _age = np.arange(len(ii))[::-1]
        _w = (0.5 ** (_age / float(EDGE_HALFLIFE)))[:, None]
        _w = _w / _w.mean()
        Xz = Xz * _w
        Yz = Yz * _w
    n_pair = Xm.astype(np.float64).T @ Ym.astype(np.float64)
    with np.errstate(invalid="ignore", divide="ignore"):
        ic_mat = (Xz.T @ Yz) / n_pair
    np.fill_diagonal(ic_mat, np.nan)
    ic_mat[n_pair < 60] = np.nan

    # pass 1 (fast screen with safety margin) -> pass 2 (EXACT joint-mask
    # Spearman for the few candidates) — vector speed, loop-identical output
    si, ti = np.where(np.abs(ic_mat) >= max(min_ic - 0.03, 0.05))
    if not len(si):
        return pd.DataFrame(columns=["source", "target", "ic", "hit_rate",
                                     "source_name", "target_name"])
    iiv, ffv = ii.values, ff.values
    keep, exact_ics = [], []
    for i, j in zip(si, ti):
        x, y = iiv[:, i], ffv[:, j]
        m = np.isfinite(x) & np.isfinite(y)
        if m.sum() < 60:
            continue
        rx = pd.Series(x[m]).rank().values
        ry = pd.Series(y[m]).rank().values
        ic = np.corrcoef(rx, ry)[0, 1]
        if np.isfinite(ic) and abs(ic) >= min_ic:
            keep.append((i, j))
            exact_ics.append(round(float(ic), 3))
    if not keep:
        return pd.DataFrame(columns=["source", "target", "ic", "hit_rate",
                                     "source_name", "target_name"])
    df = pd.DataFrame({"source": [cols[i] for i, _ in keep],
                       "target": [cols[j] for _, j in keep],
                       "ic": exact_ics})

    # hit rate of the directional call on the same window
    col_ix = {c: k for k, c in enumerate(cols)}
    hits = []
    for s, t, ic in zip(df.source, df.target, df.ic):
        x = iiv[:, col_ix[s]]; y = ffv[:, col_ix[t]]
        m = np.isfinite(x) & np.isfinite(y)
        x, y = x[m], y[m]
        strong = np.abs(x) >= WAVE_Z
        if strong.sum() >= 8:
            pred = np.sign(x[strong]) * np.sign(ic)
            hits.append(float((pred == np.sign(y[strong])).mean()))
        else:
            hits.append(np.nan)
    df["hit_rate"] = hits
    df["source_name"] = df.source.map(lambda s: NODES.get(s, (s,))[0])
    df["target_name"] = df.target.map(lambda s: NODES.get(s, (s,))[0])
    return df.sort_values("ic", key=abs, ascending=False, ignore_index=True)


def active_waves(closes: pd.DataFrame, edges: pd.DataFrame,
                 z_th: float = WAVE_Z) -> pd.DataFrame:
    """Nodes whose impulse fired now, mapped to their downstream forecasts."""
    imp = impulses(closes)
    now = imp.iloc[-1]
    live = now[now.abs() >= z_th].dropna()
    rows = []
    for src, z in live.items():
        for _, e in edges[edges.source == src].iterrows():
            direction = np.sign(z) * np.sign(e.ic)
            rows.append(dict(
                source=src, source_name=NODES.get(src, (src,))[0],
                source_z=round(float(z), 2),
                target=e.target, target_name=NODES.get(e.target, (e.target,))[0],
                call="📈 UP" if direction > 0 else "📉 DOWN",
                horizon_days=EDGE_HORIZON, edge_ic=e.ic,
                hit_rate=e.hit_rate,
            ))
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    df = df.sort_values(["hit_rate", "edge_ic"], key=lambda s: s.abs() if s.name == "edge_ic" else s,
                        ascending=False, ignore_index=True)
    return df


# ── walk-forward validation ──────────────────────────────────────────
def backtest(closes: pd.DataFrame, step: int = 5, top_k: int = 5,
             horizon: int = EDGE_HORIZON, train: int | None = None):
    """Weekly walk-forward: re-estimate edges on trailing window, follow the
    top-k active-wave forecasts, measure realised forward returns vs the
    equal-weight universe. Returns (per-period df, summary dict)."""
    imp = impulses(closes)
    fwd = closes.shift(-horizon) / closes - 1.0
    T = len(closes)
    if train is None:                       # adapt to available history
        train = int(min(EDGE_TRAIN, max(100, T * 0.45)))
    start = max(train + IMPULSE_Z_WIN // 2, 160)
    recs = []
    for t in range(start, T - horizon, step):
        edges = estimate_edges(closes, asof=t, train=train, horizon=horizon,
                               imp=imp, fwd=fwd)
        if edges.empty:
            continue
        now = imp.iloc[t]
        live = now[now.abs() >= WAVE_Z].dropna()
        picks = []
        for src, z in live.items():
            for _, e in edges[edges.source == src].iterrows():
                picks.append((e.target, np.sign(z) * np.sign(e.ic),
                              abs(e.ic) * (e.hit_rate if np.isfinite(e.hit_rate) else 0.5)))
        if not picks:
            continue
        pk = (pd.DataFrame(picks, columns=["target", "dir", "conv"])
              .groupby("target").agg(dir=("dir", "mean"), conv=("conv", "sum"))
              .query("dir != 0").nlargest(top_k, "conv"))
        rets = []
        for tgt, row in pk.iterrows():
            r = fwd[tgt].iloc[t]
            if np.isfinite(r):
                rets.append(np.sign(row.dir) * r)
        if not rets:
            continue
        bench = fwd.iloc[t].mean()
        recs.append(dict(date=closes.index[t], n=len(rets),
                         strat=float(np.mean(rets)), bench=float(bench)))
    df = pd.DataFrame(recs)
    if df.empty:
        return df, {}
    df["excess"] = df.strat - df.bench
    half = len(df) // 2
    def sh(x):
        return float(np.mean(x) / np.std(x) * np.sqrt(252 / horizon)) if np.std(x) > 0 else np.nan
    summary = dict(
        periods=len(df),
        mean_fwd=float(df.strat.mean()), bench_fwd=float(df.bench.mean()),
        mean_excess=float(df.excess.mean()),
        hit_vs_bench=float((df.excess > 0).mean()),
        sharpe=sh(df.strat), bench_sharpe=sh(df.bench),
        h1_excess=float(df.excess.iloc[:half].mean()),
        h2_excess=float(df.excess.iloc[half:].mean()),
    )
    return df, summary


# ── layer 1: pressure system ─────────────────────────────────────────
FRED = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}"

def _fred(sid: str) -> pd.Series:
    """FRED CSV with a 6-hour disk cache so pressure does not hit the
    network on every Streamlit rerun / process restart."""
    import time as _time
    cache = os.path.join(_mw_data_dir(), f"fred_{sid}.csv")
    ttl = 6 * 3600
    if os.path.isfile(cache):
        try:
            if _time.time() - os.path.getmtime(cache) < ttl:
                df = pd.read_csv(cache)
                df.columns = ["date", "v"]
                s = pd.to_numeric(df.v, errors="coerce")
                s.index = pd.to_datetime(df.date)
                return s.dropna()
        except Exception as e:
            _log_exc(f"fred.cache.{sid}", e)
    r = requests.get(FRED.format(sid=sid), timeout=15)
    r.raise_for_status()
    try:
        with open(cache, "wb") as f:
            f.write(r.content)
    except OSError as e:
        _log_exc(f"fred.write.{sid}", e)
    df = pd.read_csv(io.StringIO(r.content.decode("utf-8", "replace")))
    df.columns = ["date", "v"]
    s = pd.to_numeric(df.v, errors="coerce")
    s.index = pd.to_datetime(df.date)
    return s.dropna()


def pressure_system() -> dict:
    """Net US liquidity = Fed balance sheet - TGA - reverse repo, plus
    stablecoin supply (crypto dry powder) and HY credit spread."""
    out = {"components": {}, "errors": []}
    try:
        walcl = _fred("WALCL") / 1e6          # $tn
        tga = _fred("WTREGEN") / 1e6
        rrp = _fred("RRPONTSYD") / 1e6
        idx = walcl.index.union(tga.index).union(rrp.index)
        netliq = (walcl.reindex(idx).ffill() - tga.reindex(idx).ffill()
                  - rrp.reindex(idx).ffill()).dropna()
        out["netliq"] = netliq
        out["components"]["Net US Liquidity ($tn)"] = float(netliq.iloc[-1])
        out["components"]["NetLiq Δ 21d ($bn)"] = float((netliq.iloc[-1] - netliq.iloc[-22]) * 1000)
    except Exception as e:
        out["errors"].append(f"FRED liquidity: {e}")
    try:
        hy = _fred("BAMLH0A0HYM2")
        out["hy_oas"] = hy
        out["components"]["HY Spread (%)"] = float(hy.iloc[-1])
        out["components"]["HY Δ 21d (bp)"] = float((hy.iloc[-1] - hy.iloc[-22]) * 100)
    except Exception as e:
        out["errors"].append(f"FRED HY OAS: {e}")
    try:
        import time as _time
        _llama = os.path.join(_mw_data_dir(), "llama_stables.json")
        payload = None
        if os.path.isfile(_llama) and _time.time() - os.path.getmtime(_llama) < 6 * 3600:
            try:
                with open(_llama, encoding="utf-8") as f:
                    payload = json.load(f)
            except Exception as e:
                _log_exc("llama.cache", e)
        if payload is None:
            payload = requests.get("https://stablecoins.llama.fi/stablecoincharts/all",
                                   timeout=20).json()
            try:
                with open(_llama, "w", encoding="utf-8") as f:
                    json.dump(payload, f)
            except OSError as e:
                _log_exc("llama.write", e)
        s = pd.Series({pd.to_datetime(int(x["date"]), unit="s"):
                       x["totalCirculatingUSD"]["peggedUSD"] for x in payload}) / 1e9
        out["stables"] = s
        out["components"]["Stablecoin Supply ($bn)"] = float(s.iloc[-1])
        out["components"]["Stables Δ 21d ($bn)"] = float(s.iloc[-1] - s.iloc[-22])
    except Exception as e:
        out["errors"].append(f"DefiLlama stablecoins: {e}")
    # gauge: only components that ACTUALLY ARRIVED get a vote. Previously a
    # missing key defaulted to 0, which failed the ">0" test and voted -1 — so
    # three dead feeds silently produced gauge -3 "Draining", and the regime,
    # mega_scan and the advisor all keyed off that phantom reading.
    score, n_feeds = 0, 0
    c = out["components"]
    for key, supportive in (("NetLiq Δ 21d ($bn)", lambda v: v > 0),
                            ("Stables Δ 21d ($bn)", lambda v: v > 0),
                            ("HY Δ 21d (bp)", lambda v: v < 0)):
        v = c.get(key)
        if v is None or not np.isfinite(v):
            continue
        n_feeds += 1
        score += 1 if supportive(v) else -1
    out["n_feeds"] = n_feeds
    if n_feeds == 0:
        out["gauge"] = None
        out["gauge_label"] = "⚪ Unavailable — pressure feeds did not load"
    else:
        out["gauge"] = score
        out["gauge_label"] = {3: "🟢 High pressure — liquidity building",
                              2: "🟢 Supportive",
                              1: "🟢 Mildly supportive",
                              0: "🟡 Mixed",
                              -1: "🟡 Mixed / draining",
                              -2: "🔴 Draining",
                              -3: "🔴 Draining — waves unlikely to travel far"}.get(score, "🟡 Mixed")
        if n_feeds < 3:
            out["gauge_label"] += f" (only {n_feeds} of 3 feeds reporting)"
    return out


# ── layer 2: sentinels ───────────────────────────────────────────────
def sentinel_board(closes: pd.DataFrame) -> pd.DataFrame:
    imp = impulses(closes)
    rows = []
    for s in SENTINELS:
        if s not in closes.columns or closes[s].dropna().empty:
            continue
        px = closes[s].dropna()
        z = imp[s].dropna()
        rows.append(dict(
            Sentinel=NODES[s][0], Symbol=s,
            Last=float(px.iloc[-1]),
            **{"5d %": float(px.iloc[-1] / px.iloc[-6] - 1) * 100 if len(px) > 6 else np.nan},
            **{"21d %": float(px.iloc[-1] / px.iloc[-22] - 1) * 100 if len(px) > 22 else np.nan},
            ImpulseZ=float(z.iloc[-1]) if len(z) else np.nan,
        ))
    df = pd.DataFrame(rows)
    if not df.empty:
        df["Signal"] = df.ImpulseZ.map(
            lambda z: "🔥 surging" if z >= WAVE_Z else
                      ("🧊 dumping" if z <= -WAVE_Z else "— quiet"))
    return df


# ── layer 0: forced flow calendar ────────────────────────────────────
def _third_friday(y, m):
    d = date(y, m, 15)
    while d.weekday() != 4:
        d += timedelta(days=1)
    return d



# Largest ongoing US repurchase programs. Dates come from the dump and the
# Nasdaq calendar, not a hand-typed mid-month guess.
_FF_BUYBACKS = [
    "AAPL", "GOOGL", "MSFT", "META", "NVDA", "AVGO", "ORCL", "CSCO",
    "ADBE", "TXN", "QCOM", "AMAT", "JPM", "BAC", "WFC", "GS",
    "XOM", "CVX", "UNH", "V", "MA", "WMT", "COST", "HD", "PM", "KO", "PEP",
]
_FF_SECTORS = [
    ("XLK", "Technology"), ("XLF", "Financials"), ("XLE", "Energy"),
    ("XLV", "Healthcare"), ("XLI", "Industrials"), ("XLY", "Cons. Cyclical"),
    ("XLP", "Cons. Staples"), ("XLB", "Materials"), ("XLU", "Utilities"),
    ("XLRE", "Real Estate"), ("XLC", "Communication"),
]


def _ff_span(a: date, b: date) -> str:
    if a == b:
        return f"{a:%a %b %d}"
    if a.month == b.month and a.year == b.year:
        return f"{a:%a %b %d}–{b:%d}"
    return f"{a:%a %b %d}–{b:%a %b %d}"


def _ff_bdays_ending(day: date, n: int) -> list:
    return [d.date() for d in pd.bdate_range(end=pd.Timestamp(day), periods=n)]


def _ff_bdays_starting(day: date, n: int) -> list:
    return [d.date() for d in pd.bdate_range(start=pd.Timestamp(day), periods=n)]


def _ff_month_last(y: int, m: int) -> date:
    cal = (date(y, m, 28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    return _ff_bdays_ending(cal, 1)[0]


def _ff_next_session(day: date) -> date:
    return _ff_bdays_starting(day + timedelta(days=1), 1)[0]


def _ff_ret(closes, sym: str, since: date):
    """Percent change from the last close before `since` to the latest close."""
    if closes is None or sym not in getattr(closes, "columns", []):
        return None
    s = closes[sym].dropna()
    if len(s) < 2:
        return None
    idx = pd.to_datetime(s.index)
    if getattr(idx, "tz", None) is not None:
        idx = idx.tz_convert(None)
    idx = idx.normalize()
    prev = s.loc[idx < pd.Timestamp(since)]
    if prev.empty:
        return None
    a = float(prev.iloc[-1])
    b = float(s.iloc[-1])
    if not (a > 0 and np.isfinite(a) and np.isfinite(b)):
        return None
    return b / a - 1.0


def _ff_buyback_dips(today: date, earnings: dict | None) -> list:
    """Session after each report, when that company's buyback desk can bid."""
    got = {}
    try:
        local, _missing = _earnings_dates_local(_FF_BUYBACKS)
    except Exception as e:
        _log_exc("ff.buyback_dates", e)
        local = {}
    for tk, ed in (local or {}).items():
        if isinstance(ed, date):
            got[str(tk).upper()] = ed
    for tk, ed in (earnings or {}).items():
        d = ed if isinstance(ed, date) else _coerce_earn_date(ed)
        if d is not None:
            got[str(tk).strip().upper()] = d
    rows = []
    for tk, ed in got.items():
        if ed < today - timedelta(days=10):
            continue
        sess = _ff_bdays_starting(ed + timedelta(days=1), 2)
        if len(sess) < 2 or sess[1] < today:
            continue
        rows.append(dict(tk=tk, report=ed, dip0=sess[0], dip1=sess[1]))
    rows.sort(key=lambda r: (r["dip0"], r["tk"]))
    return rows


def _ff_tax_basket(n: int = 8) -> list:
    """Liquid names down 30%+ this year that still score as a real business.

    Used only for the December tax-loss / January reversal window.
    """
    try:
        mt = _dump_mtime()
    except Exception:
        mt = None
    hit = _PANEL_CACHE.get("ff_tax")
    if hit and hit[0] == mt:
        return list(hit[1])
    names: list = []
    try:
        panel, tickers, _sectors, mdv, dts = load_dump_panel()
        di = pd.DatetimeIndex(pd.to_datetime(dts))
        if di.tz is not None:
            di = di.tz_convert(None)
        prior = np.where(di.year < int(di[-1].year))[0]
        if len(prior):
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", RuntimeWarning)
                base = panel["c"][int(prior[-1])]
                last = panel["c"][-1]
                ret = last / base - 1.0
            mask = (np.isfinite(last) & (last >= 5) & np.isfinite(base) & (base > 0)
                    & np.isfinite(mdv) & (mdv >= 2e6)
                    & np.isfinite(ret) & (ret <= -0.30))
            try:
                pio = np.asarray(dump_fundamentals_all().get("Piotroski"), dtype=float)
                if pio.shape[0] == mask.shape[0]:
                    healthy = ~np.isfinite(pio) | (pio >= 5)
                    if int(np.count_nonzero(mask & healthy)) >= 5:
                        mask = mask & healthy
            except Exception as e:
                _log_exc("ff.tax_pio", e)
            ix = np.where(mask)[0]
            if len(ix):
                order = ix[np.argsort(ret[ix])][:n]
                names = [str(tickers[i]).strip().upper() for i in order]
    except Exception as e:
        _log_exc("ff.tax_basket", e)
        names = []
    _PANEL_CACHE["ff_tax"] = (mt, names)
    return names


def forced_flow_tape(closes: pd.DataFrame | None = None,
                     today: date | None = None,
                     earnings: dict | None = None) -> dict:
    """Live measurements behind the calendar: month gap, quarter leaders,
    repurchase dates, and the December loser list when that window is open."""
    today = today or date.today()
    month_start = date(today.year, today.month, 1)
    q_month = ((today.month - 1) // 3) * 3 + 1
    q_start = date(today.year, q_month, 1)
    spy = _ff_ret(closes, "SPY", month_start)
    ief = _ff_ret(closes, "IEF", month_start)
    tlt = _ff_ret(closes, "TLT", month_start)
    bond_parts = [x for x in (ief, tlt) if x is not None]
    bond = float(np.mean(bond_parts)) if bond_parts else None
    bond_label = "IEF and TLT" if ief is not None and tlt is not None else (
        "IEF" if ief is not None else "TLT")
    gap = (spy - bond) if spy is not None and bond is not None else None
    leaders = []
    for sym, name in _FF_SECTORS:
        r = _ff_ret(closes, sym, q_start)
        if r is not None and np.isfinite(r):
            leaders.append((sym, name, float(r)))
    leaders.sort(key=lambda x: x[2], reverse=True)
    buybacks = _ff_buyback_dips(today, earnings)
    tax = _ff_tax_basket() if today.month in (11, 12, 1) else []
    bits = []
    if spy is not None:
        bits.append(f"SPY this month {spy:+.1%}")
    if bond is not None:
        bits.append(f"bonds {bond:+.1%} ({bond_label})")
    if gap is not None:
        bits.append(f"stock−bond gap {gap:+.1%}")
    hot = [f"{s} {r:+.1%}" for s, _n, r in leaders[:3] if r >= 0.02]
    if hot:
        bits.append("quarter leaders " + ", ".join(hot))
    if buybacks:
        bits.append(f"{len(buybacks)} repurchase dates on file")
    if tax:
        bits.append(f"{len(tax)} December losers from the nightly tape")
    if not bits:
        bits.append("node prices are not loaded, so the month-end side is unknown")
    return dict(today=today, spy=spy, bond=bond, bond_label=bond_label, gap=gap,
                leaders=leaders, buybacks=buybacks, tax=tax,
                measured=" · ".join(bits))


def _ff_row(action, what, start, end, why, exit_by):
    return dict(action=action, what=what, when=_ff_span(start, end),
                why=why, exit=exit_by, _start=start, _end=end)


def forced_flow_plan(tape: dict | None = None, today: date | None = None) -> list:
    """The next few buy and sell actions the calendar can actually support.

    Nearest window first. A row is included when it is open now or starts
    within three weeks. Nothing here is a view on a company's business.
    """
    tape = tape or {}
    today = today or tape.get("today") or date.today()
    rows = []
    gap = tape.get("gap")
    y, m = today.year, today.month
    ny, nm = (y + 1, 1) if m == 12 else (y, m + 1)
    month_last = _ff_month_last(y, m)
    win = _ff_bdays_ending(month_last, 3)
    nxt = _ff_bdays_starting(date(ny, nm, 1), 3)
    trade_pension = gap is not None and abs(gap) >= 0.005

    if today <= win[-1] and (win[0] - today).days <= 21:
        if trade_pension and gap > 0:
            rows.append(_ff_row(
                "SELL", "SPY", win[0], win[-1],
                f"Stocks are ahead of bonds by {gap:.1%} this month, so pensions "
                "sell equities and buy bonds into the month-end close.",
                f"Stop selling on {nxt[0]:%a %b %d}. The trim is over."))
            rows.append(_ff_row(
                "BUY", "TLT", win[0], win[-1],
                "That same rebalance is a forced bid for bonds. TLT is the sleeve.",
                f"Sell the bond add on {nxt[0]:%a %b %d}."))
            rows.append(_ff_row(
                "BUY", "SPY", nxt[0], nxt[-1],
                "401(k) and payroll money hits the first sessions of the month, "
                "and the pension selling has stopped.",
                f"Out by the close of {nxt[-1]:%a %b %d}."))
        elif trade_pension:
            rows.append(_ff_row(
                "BUY", "SPY", win[0], nxt[-1],
                f"Bonds are ahead of stocks by {-gap:.1%} this month, so pensions "
                "buy equities into month-end. Contributions add to that bid "
                "in the first sessions of the new month.",
                f"Out by the close of {nxt[-1]:%a %b %d}."))
            rows.append(_ff_row(
                "SELL", "TLT", win[0], win[-1],
                "Pensions are the ones selling the bond sleeve to fund that equity buy.",
                f"Done on {nxt[0]:%a %b %d}."))
        else:
            rows.append(_ff_row(
                "BUY", "SPY", win[-1], nxt[-1],
                "No stock-versus-bond gap large enough for a pension trade. "
                "The remaining forced bid is payroll and 401(k) money around the turn.",
                f"Out by the close of {nxt[-1]:%a %b %d}. Small size."))

    this_open = _ff_bdays_starting(date(y, m, 1), 3)
    if date(y, m, 1) <= today <= this_open[-1]:
        rows.append(_ff_row(
            "BUY", "SPY", today, this_open[-1],
            "Payroll and 401(k) money is still being invested in the first "
            "sessions of this month.",
            f"Out by the close of {this_open[-1]:%a %b %d}. Small size."))

    opex = _third_friday(y, m)
    buy_day = _ff_next_session(opex)
    if buy_day < today:
        opex = _third_friday(ny, nm)
        buy_day = _ff_next_session(opex)
    week = opex - timedelta(days=4)
    if today <= buy_day and (week - today).days <= 21:
        if today <= opex:
            vix_day = opex - timedelta(days=2)
            vix_note = (f" VIX options expire {vix_day:%a %b %d}."
                        if today <= vix_day else "")
            rows.append(_ff_row(
                "WAIT", "new equity buys", max(today, week), opex,
                "Dealers pin SPY, QQQ, and the crowded single-name strikes "
                f"through OpEx.{vix_note} "
                "A pension row on the plan is the only equity trade that still stands.",
                f"The pin releases {buy_day:%a %b %d}."))
        rows.append(_ff_row(
            "BUY", "the dip you already planned (SPY or QQQ)", buy_day, buy_day,
            "The first session after expiry is when the pin lets go. "
            "A dip that day is the hedge coming off, not a new fact about the company.",
            "One session. If it does not dip, skip it."))

    soon = [b for b in (tape.get("buybacks") or [])
            if b["dip1"] >= today and (b["dip0"] - today).days <= 21]
    if soon:
        show = soon[:4]
        extra = f" +{len(soon) - 4} more" if len(soon) > 4 else ""
        names = ", ".join(b["tk"] for b in show) + extra
        dates = "; ".join(
            f"{b['tk']} {_ff_span(b['dip0'], b['dip1'])} after the {b['report']:%b %d} report"
            for b in show)
        rows.append(_ff_row(
            "BUY", names, show[0]["dip0"], soon[-1]["dip1"],
            "Buy the dip, not the gap up. The repurchase desk can bid for the "
            f"two sessions after the report. {dates}.",
            "Two sessions per name, then out."))

    if m in (3, 6, 9, 12):
        qend = _ff_month_last(y, m)
        qwin = _ff_bdays_ending(qend, 2)
        leaders = [x for x in (tape.get("leaders") or []) if x[2] >= 0.02]
        if today <= qend and (qwin[0] - today).days <= 14 and leaders:
            top, top_name, top_r = leaders[0]
            rows.append(_ff_row(
                "BUY", f"{top} ({top_name}, {top_r:+.1%} this quarter)",
                qwin[0], qend,
                "Quarter-end window dressing: funds buy the quarter's winners "
                "into the close so the holding shows on the statement.",
                f"Sell at the {qend:%a %b %d} close. The bid ends that day."))
        opex_q = _third_friday(y, m)
        if today <= opex_q and (opex_q - today).days <= 14:
            rows.append(_ff_row(
                "WAIT", "S&P index adds", today, opex_q,
                "Index funds must buy the adds at this close. This app does not "
                "have S&P's add list, so there is no ticker to buy until you "
                "read the announcement on spglobal.com.",
                f"If you already hold an announced add, sell it into the "
                f"{opex_q:%a %b %d} close."))

    if today.month in (5, 6):
        rr = _third_friday(today.year, 6) + timedelta(days=7)
        start = date(today.year, 6, 1)
        if today <= rr and (start - today).days <= 21:
            rows.append(_ff_row(
                "BUY", "IWM", max(today, start), rr - timedelta(days=1),
                "Russell funds buy the adds into the reconstitution close. "
                "IWM is the basket. The preliminary add list is on ftserussell.com.",
                f"Sell at the {rr:%a %b %d} close. Do not hold through it."))

    if today.month == 12:
        buy0, buy1 = date(today.year, 12, 24), date(today.year, 12, 31)
        exit_j = date(today.year + 1, 1, 15)
        names = tape.get("tax") or []
        label = ", ".join(names) if names else "IWM"
        if today <= buy1:
            if today < buy0:
                rows.append(_ff_row(
                    "WAIT", "this year's losers", today, buy0 - timedelta(days=1),
                    "Tax-loss selling is still hitting them. The list is for later, "
                    "not for buying today.",
                    f"Buying starts {buy0:%a %b %d}."))
            rows.append(_ff_row(
                "BUY", label, buy0, buy1,
                "Equal-weight basket of liquid names down 30%+ this year that "
                "still score as a real business"
                + ("" if names else " — the nightly list is empty, so use IWM")
                + ". The tax seller stops on January 1.",
                f"Sell by {exit_j:%a %b %d}. Small size. Never one name."))
    elif today.month == 1 and today <= date(today.year, 1, 15):
        rows.append(_ff_row(
            "SELL", "the January basket (or IWM)", today, date(today.year, 1, 15),
            "The reversal window is the first two weeks. After that it is a "
            "different trade.",
            f"Flat by {date(today.year, 1, 15):%a %b %d}."))
    elif today.month == 11 and (date(today.year, 12, 24) - today).days <= 21:
        names = tape.get("tax") or []
        rows.append(_ff_row(
            "WAIT", ", ".join(names) if names else "the December loser list",
            today, date(today.year, 12, 23),
            "These are the names to buy in the last week of December, not now.",
            f"Buy window opens {date(today.year, 12, 24):%a %b %d}."))

    rows.sort(key=lambda r: (r["_start"], r["action"] != "SELL"))
    shown = [r for r in rows
             if r["_start"] <= today <= r["_end"]
             or 0 <= (r["_start"] - today).days <= 21]
    if not shown and rows:
        shown = rows[:1]
    out = []
    for r in shown[:6]:
        out.append({k: v for k, v in r.items() if not k.startswith("_")})
    if not out:
        out.append(dict(
            action="WAIT", what="new trades", when="no window in the next three weeks",
            why="Nothing on the calendar is close enough to trade.",
            exit="Check the cards below for the next date."))
    return out


def _buyback_buy_line(dips: list | None) -> str:
    """Per-ticker dip dates from the earnings dates on file."""
    base = ("🛒 Buy the dip, not the gap: the two sessions after each report, "
            "when that company's repurchase desk is allowed to bid. "
            "Broad book: QQQ. Basket: PKW. ")
    if not dips:
        return (base + "No report dates are on file yet for the repurchase "
                "list. Do not guess a mid-month date.")
    parts = []
    for b in dips:
        parts.append(f"{b['tk']}: reports {b['report']:%a %b %d} → "
                     f"buy {_ff_span(b['dip0'], b['dip1'])}")
    return base + " · ".join(parts) + "."


def forced_flows(today: date | None = None, days_ahead: int = 45,
                 closes: pd.DataFrame | None = None,
                 earnings: dict | None = None) -> pd.DataFrame:
    """Mechanical, scheduled flows in the next `days_ahead` days — with who
    is forced to trade, what they trade, and what to watch.

    The buy/sell plan on the frame (`.attrs['plan']`) is built from the same
    tape: month-end stock-vs-bond gap, quarter-to-date sector leaders,
    repurchase dates, and the December loser list.
    """
    today = today or date.today()
    horizon = today + timedelta(days=days_ahead)
    tape = forced_flow_tape(closes, today, earnings)
    events = []

    def ev(d, name, why, who, what, watch, buy, until=None):
        events.append(dict(Date=d, Event=name, Why=why, Who=who,
                           What=what, Watch=watch, Buy=buy,
                           Until=until or d))

    gap = tape.get("gap")
    if gap is None:
        _pension_buy = ("Direction unknown — SPY and the bond sleeve are not "
                        "both in the loaded history. Pensions buy whichever of "
                        "stocks or bonds lagged this month.")
    elif gap > 0.005:
        _pension_buy = (f"Stocks lead bonds by {gap:.1%} this month "
                        f"({tape.get('bond_label')}). Pensions SELL equities and "
                        "BUY bonds into the last 1–3 sessions. Play: long TLT "
                        "into the month-end close, no new SPY until the first "
                        "session of the new month.")
    elif gap < -0.005:
        _pension_buy = (f"Bonds lead stocks by {-gap:.1%} this month "
                        f"({tape.get('bond_label')}). Pensions SELL bonds and "
                        "BUY equities into the last 1–3 sessions. Play: long SPY "
                        "through the third session of the new month.")
    else:
        _pension_buy = ("Stocks and bonds are within 0.5% this month. The "
                        "rebalance is too small to trade. The turn-of-month "
                        "bid is the only equity flow.")
    dips = tape.get("buybacks") or []
    leaders = [x for x in (tape.get("leaders") or []) if x[2] >= 0.02]
    if leaders:
        _dress = ", ".join(f"{s} {n} {r:+.1%}" for s, n, r in leaders[:3])
        _dress_buy = (f"🛒 Buy the leader into the last two sessions — "
                      f"{leaders[0][0]} ({leaders[0][1]}, {leaders[0][2]:+.1%} "
                      f"this quarter). Sell at the quarter close. "
                      f"Leaders: {_dress}.")
    else:
        _dress_buy = ("🛒 No sector is up 2%+ this quarter in the loaded "
                      "history, so there is no window-dressing buy.")

    for k in range(3):
        m = (today.month - 1 + k) % 12 + 1
        y = today.year + (today.month - 1 + k) // 12
        opex = _third_friday(y, m)
        buy_day = _ff_next_session(opex)
        vix_day = opex - timedelta(days=2)
        ev(opex, "Options expiration (OpEx)",
           "Dealer hedging pins prices near big strikes into expiry; when the "
           "options expire the pin releases and volatility often expands the "
           "following week.",
           "Market-maker desks (Citadel Securities, Susquehanna, Wolverine) "
           "mechanically hedging their options books.",
           "Index & mega-cap options: SPY, QQQ, SPX, and the highest open-"
           "interest single names (NVDA, TSLA, AAPL).",
           f"VIX options expire {vix_day:%a %b %d}. Expect drift INTO OpEx "
           "week, bigger moves the session after. Fade the pin, don't fight it.",
           f"🛒 No new equity buys {opex - timedelta(days=4):%a %b %d}–"
           f"{opex:%b %d}. Buy date: {buy_day:%a %b %d}, the first session "
           "after expiry, and only a dip you had already planned. "
           "That dip is the hedge coming off.",
           until=buy_day)
        if m in (3, 6, 9, 12):
            ev(opex, "S&P quarterly rebalance (effective at the close)",
               "Every S&P index fund must own the new weights at that close — "
               "trillions tracking, zero price sensitivity.",
               "Vanguard, BlackRock, State Street index funds (~$12tn+ "
               "tracking S&P indices).",
               "The announced adds get bought, deletes get sold. Adds are "
               "published ~5-10 days early on spglobal.com press releases.",
               "The classic play — buy the add at announcement — has decayed "
               "as it got crowded; the reliable part is the huge closing "
               "auction volume, good for exiting positions with zero impact.",
               f"🛒 No ticker until S&P publishes the adds (watch spglobal.com from "
               f"{opex - timedelta(days=12):%a %b %d}). Buy only an announced add, "
               f"and sell it into the {opex:%b %d} close. Small size.")
        last = _ff_month_last(y, m)
        ev(last, "Month-end pension rebalance window (final 1-3 sessions)",
           "Pensions restore their stock/bond targets: whatever RALLIED this "
           "month gets trimmed, whatever lagged gets topped up.",
           "Corporate & state pensions (CalPERS-scale), target-date funds, "
           "sovereign wealth funds — roughly $1tn rebalancing monthly.",
           ("Sell SPY and buy TLT." if gap is not None and gap > 0.005
            else "Sell TLT and buy SPY." if gap is not None and gap < -0.005
            else "No trade — the gap is under 0.5%." if gap is not None
            else "Whichever of stocks or bonds lagged. Direction needs both SPY and the bond sleeve.")
           if (y, m) == (today.year, today.month)
           else "Not knowable yet. They buy whichever side lags that month.",
           "The flow hits the last 1–3 closes, then it is gone on the first session of the new month.",
           (("🛒 " + _pension_buy) if (y, m) == (today.year, today.month)
            else "🛒 No side yet. The gap is measured only for the month that is underway.")
           + f" Window: {', '.join(d.strftime('%a %b %d') for d in _ff_bdays_ending(last, 3))}."
           )
        turn = _ff_bdays_starting(date(y if m < 12 else y + 1, 1 if m == 12 else m + 1, 1), 3)
        ev(last, "Turn of the month (payroll and 401(k))",
           "A slice of retirement contributions is invested on a calendar, "
           "not on a view. The bid shows up on the last session and the "
           "first three sessions of the new month.",
           "401(k) plans, payroll investment programs, and target-date funds.",
           "Broad equities: SPY and QQQ. Not a single stock.",
           "Small and mechanical. It does not cancel a pension SELL of SPY "
           "in the last three sessions — that row comes first. The equity "
           "buy is the first session after month-end.",
           f"🛒 Buy SPY on {last:%a %b %d} only when pensions are not selling "
           f"equities. Otherwise buy on {turn[0]:%a %b %d}. "
           f"Out by {turn[-1]:%a %b %d}.",
           until=turn[-1])
        if m in (3, 6, 9, 12):
            ev(last, "Quarter-end window dressing",
               "Funds buy the quarter's winners into the last closes so the "
               "name shows on the statement. The bid is gone the next session.",
               "Mutual funds and closet indexers marking the quarter.",
               "The sector ETFs that actually led this quarter, from the "
               "loaded node history. Not a story about next quarter.",
               "The leader gets the bid. The broad index may still be sold "
               "by pensions on the same days. Those are different flows.",
               _dress_buy,
               until=last)
        if m in (2, 5, 8, 11):
            ev(last, "MSCI quarterly rebalance",
               "MSCI index funds must hold the new weights at this close. "
               "The add and delete list is published about two weeks prior.",
               "Funds benchmarked to MSCI indices.",
               "Announced adds get bought and deletes get sold at the close. "
               "This app does not download the MSCI list, so it will not "
               "invent the tickers.",
               "Read the MSCI announcement. The trade is the closing auction, "
               "not a guess made before the list exists.",
               f"🛒 No buy until MSCI publishes the adds. If you hold an "
               f"announced add, sell it into the {last:%b %d} close.")
        month_dips = [b for b in dips if b["report"].month == m and b["report"].year == y]
        if month_dips:
            ev(month_dips[0]["dip0"], "Buyback desks turn back on",
               "Companies can't repurchase shares in the weeks before "
               "earnings. The session after the report, that desk can bid "
               "again. Corporates are the largest net buyer of US equities.",
               "The company itself, via its broker algo. Dates are the "
               "earnings dates on file for the large ongoing programs "
               "(Apple, Alphabet, Microsoft, Meta, NVIDIA, Avago, the big "
               "banks, and the other cash machines on the repurchase list).",
               "Their own stock. A broad book is QQQ. A basket of the "
               "heaviest repurchasers is PKW.",
               "Buy a dip in the two sessions after the report. Skip the "
               "name if it gaps up and never dips.",
               _buyback_buy_line(month_dips),
               until=month_dips[-1]["dip1"])
    if today.month <= 6:
        rr = _third_friday(today.year, 6) + timedelta(days=7)
        ev(rr, "Russell reconstitution (late June)",
           "FTSE Russell rebuilds the Russell 1000/2000 once a year — the "
           "single largest forced-flow day: ~$100bn+ trades in one closing "
           "auction.",
           "Every small-cap index fund and closet indexer tracking the "
           "Russell 2000 (~$10tn benchmarked).",
           "Adds to the Russell 2000 (fast-growing small caps, recent IPOs) "
           "get bought; graduates and deletes get sold. Preliminary lists "
           "publish in May on ftserussell.com.",
           "Adds tend to run up AFTER the preliminary list, into recon day; "
           "the effect fades fast after the auction. IWM sees enormous "
           "closing volume.",
           "🛒 Buy: preliminary-list ADDS (ftserussell.com, published May) in "
           "early June, exit AT the reconstitution close — do not hold "
           "through it. Lazy version: IWM into recon week.")
    jan_year = today.year + 1 if today.month >= 11 else today.year
    dec_year = jan_year - 1
    tax_names = tape.get("tax") or []
    basket = ", ".join(tax_names) if tax_names else "IWM"
    if today.month >= 11:
        ev(date(dec_year, 12, 15), "Tax-loss selling peak window",
           "Investors dump the year's losers before Dec 31 to harvest "
           "capital losses — selling that has nothing to do with the "
           "companies' prospects.",
           "Retail investors and taxable funds; advisors run harvesting "
           "programs Nov-Dec.",
           "The year's worst performers that are still liquid. The names "
           "below are down 30%+ from last year's close, price at least $5, "
           "and a Piotroski score of 5 or better when the dump has one.",
           "Do not buy them while the selling is still on. The buy is the "
           "last week of December.",
           "🛒 Buy nothing in this window. The basket for the last week of "
           f"December: {basket}.",
           until=date(dec_year, 12, 31))
    if today.month >= 11 or (today.month == 1 and today <= date(today.year, 1, 15)):
        ev(date(dec_year, 12, 24), "January reversal window",
           "The tax-selling pressure stops on Jan 1 and the beaten-down "
           "names bounce. The bounce is the first two weeks, then it fades.",
           "The same sellers stop. Bargain hunters and small-cap funds step in.",
           f"Equal weight, never one name: {basket}. "
           "IWM is the stand-in when the nightly list is empty.",
           "Enter the final week of December. Exit by January 15. Small size.",
           f"🛒 Buy {basket} from {date(dec_year, 12, 24):%b %d}–"
           f"{date(dec_year, 12, 31):%b %d}. "
           f"Sell by {date(jan_year, 1, 15):%b %d, %Y}.",
           until=date(jan_year, 1, 15))

    kept = []
    for e in events:
        d = e["Date"]
        until = e.get("Until") or d
        if until >= today and d <= horizon:
            kept.append(e)
    df = pd.DataFrame(kept)
    if df.empty:
        df = pd.DataFrame(columns=["Date", "Event", "Why", "Who", "What", "Watch", "Buy"])
    else:
        df = df.sort_values("Date", ignore_index=True)
    df.attrs["plan"] = forced_flow_plan(tape, today)
    df.attrs["measured"] = tape.get("measured") or ""
    return df


# ── plain-language forecast board: aggregate waves by target ─────────
def forecast_board(waves: pd.DataFrame, min_sources: int = 1) -> pd.DataFrame:
    """Group active-wave forecasts by TARGET into simple net calls.
    Multiple waves agreeing on one target = conviction."""
    if waves is None or waves.empty:
        return pd.DataFrame()
    w = waves.copy()
    w["dir"] = np.where(w.call.str.contains("UP"), 1, -1)
    w["weight"] = w.edge_ic.abs() * w.hit_rate.fillna(0.5)
    rows = []
    for tgt, g in w.groupby("target"):
        net = float((g.dir * g.weight).sum())
        if net == 0:
            continue
        agree = g[g.dir == np.sign(net)]
        rows.append(dict(
            target=tgt, target_name=NODES.get(tgt, (tgt,))[0],
            call="UP" if net > 0 else "DOWN",
            n_sources=int(len(agree)),
            sources=", ".join(agree.sort_values("weight", ascending=False)
                              .source_name.head(3)),
            avg_hit=float(agree.hit_rate.fillna(0.5).mean()),
            conviction=abs(net),
        ))
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    df["conviction"] = df.conviction / df.conviction.max()
    df = df[df.n_sources >= min_sources]
    return df.sort_values(["conviction"], ascending=False, ignore_index=True)


def investment_plan(b, closes: pd.DataFrame) -> dict:
    """Rule-based trade plan for one forecast-board row `b`, sized from the
    target's own volatility and the trigger's historical hit rate.
    Research output, not personal advice."""
    tgt = b["target"]
    px = float(closes[tgt].dropna().iloc[-1])
    dly = closes[tgt].pct_change().dropna()
    sigma10 = float(dly.tail(63).std() * np.sqrt(EDGE_HORIZON))  # 10-session vol
    up = b["call"] == "UP"
    stop_pct = 1.25 * sigma10
    tgt_pct = 1.50 * sigma10
    hit = float(b["avg_hit"])
    strong = hit >= 0.62 and b["n_sources"] >= 2
    unit = "1 full unit (≈1% account risk)" if strong else "½ unit (≈0.5% account risk)"
    if up:
        action = f"BUY {tgt} ({b['target_name']})"
        entry = f"Enter within 1-2 sessions at ≈ ${px:,.2f} (signal decays over the horizon)"
        stop = f"${px * (1 - stop_pct):,.2f}  ({-stop_pct:.1%} — 1.25× its own 10-session volatility)"
        target = f"${px * (1 + tgt_pct):,.2f}  ({tgt_pct:+.1%}) or time exit, whichever first"
    else:
        action = f"AVOID / TRIM {tgt} ({b['target_name']}) — take profits, skip new longs"
        entry = (f"If expressing short: puts or inverse exposure near ≈ ${px:,.2f}; "
                 "simplest edge capture is just NOT buying this for 10 sessions")
        stop = f"${px * (1 + stop_pct):,.2f}  (+{stop_pct:.1%} against a short)"
        target = f"${px * (1 - tgt_pct):,.2f}  ({-tgt_pct:.1%}) or time exit"
    return dict(
        action=action,
        trigger=(f"{b['n_sources']} independent wave{'s' if b['n_sources']>1 else ''} "
                 f"({b['sources']}) firing into edges that hit {hit:.0%} "
                 f"historically over the next {EDGE_HORIZON} sessions"),
        entry=entry, stop=stop, target=target,
        time_exit=(f"Close after {EDGE_HORIZON} sessions regardless — the edge is "
                   "only measured to there; holding past it is a different, "
                   "untested trade"),
        size=unit,
        invalidation=("Stand down if the source wave's impulse flips sign "
                      "before you enter, or if the Pressure gauge drops to 🔴 "
                      "— waves don't travel in draining liquidity"),
    )


# ═════════════════════════════════════════════════════════════════════
# Stock-level layer: nightly dump + Alpaca + earnings dates
# ═════════════════════════════════════════════════════════════════════
DUMP_URL = "https://raw.githubusercontent.com/magicpro33/stock/main/data/stock_data.json.gz"
LOCAL_DUMP = os.path.join(_mw_data_dir(), "dump_panel_v5.npz")
LOCAL_DUMP_GZ = os.path.join(_mw_data_dir(), "stock_data.json.gz")


def _sibling_stock_dump() -> str:
    """Local `stock/data/stock_data.json.gz` next to this repo (manual nightly scan)."""
    p = os.path.normpath(os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        "..", "stock", "data", "stock_data.json.gz"))
    try:
        return p if os.path.isfile(p) else ""
    except OSError:
        return ""


def _sibling_dump_is_newer() -> bool:
    sib = _sibling_stock_dump()
    if not sib:
        return False
    local = _data_read_path(LOCAL_DUMP_GZ)
    try:
        sib_mt = os.path.getmtime(sib)
        loc_mt = os.path.getmtime(local) if os.path.isfile(local) else 0.0
        return sib_mt > loc_mt + 1.0
    except OSError:
        return False


def _prefer_sibling_dump() -> bool:
    """Rebuild from the local stock scan: Load stock info, or a newer file."""
    return bool(_sibling_stock_dump()) and (
        _FORCE_DUMP_FETCH or _sibling_dump_is_newer())


def _file_sha256(path: str) -> str:
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _sha_path(npz: str) -> str:
    return npz + ".sha256"


def _write_dump_sha(npz: str) -> None:
    try:
        with open(_sha_path(npz), "w", encoding="ascii") as f:
            f.write(_file_sha256(npz))
    except OSError as e:
        _log_exc("dump.sha256.write", e)


def _npz_sha_ok(npz: str) -> bool:
    sp = _sha_path(npz)
    if not os.path.isfile(sp):
        try:
            _write_dump_sha(npz)
            return True
        except Exception:
            return True
    try:
        want = open(sp, encoding="ascii").read().strip()
        return want == _file_sha256(npz)
    except Exception as e:
        _log_exc("dump.sha256.read", e)
        return False


def _np_load_arrays(path: str):
    """Load dump npz without pickle. Old object-array files fall back once."""
    try:
        return np.load(path, allow_pickle=False)
    except ValueError:
        z = np.load(path, allow_pickle=True)
        return z


def _owned_panel_from_npz(z):
    """Copy npz arrays into owned RAM so the zip handle can close."""
    panel = {f: np.ascontiguousarray(z[f], dtype=np.float32)
             for f in ("o", "h", "l", "c", "v")}
    tickers = np.array(z["tickers"], copy=True)
    sectors = np.array(z["sectors"], copy=True)
    mdv = np.ascontiguousarray(z["mdv"], dtype=np.float32)
    dts = pd.to_datetime(np.array(z["dates"], copy=True))
    extra = {}
    files = getattr(z, "files", z)
    if "recent_ok" in files:
        extra["recent_ok"] = np.asarray(z["recent_ok"], dtype=bool)
    if "last_ok" in files:
        extra["last_ok"] = np.asarray(z["last_ok"], dtype=bool)
    if "industries" in files:
        extra["industries"] = np.array(z["industries"], copy=True)
    try:
        z.close()
    except Exception:
        pass
    return panel, tickers, sectors, mdv, dts, extra


def dump_is_loaded() -> bool:
    """True if this process already has the nightly panel in RAM."""
    return bool(_PANEL_CACHE.get("panel"))

FUND_FIELDS = ["ShortPctFloat", "DaysToCover", "P/E", "RevenueGrowth",
               "EarningsGrowth", "MarketCap", "Piotroski", "GoldenCross",
               "ROIC", "DividendYieldPct", "DividendRate", "ShortSqueeze",
               "CleanSetupScore", "MFI", "OE_Yield", "PCV", "ROIC_Trend"]
# Completeness meter: only slots every name should have. P/E, dividend,
# short interest, ROIC, growth are often legitimately blank.
_COVERAGE_FUNDS = ["GoldenCross", "CleanSetupScore", "MFI", "PCV"]
_COVERAGE_MIN_LAST = 0.60

BUYBACK_TITANS = ["AAPL", "GOOGL", "MSFT", "META", "NVDA", "JPM", "XOM"]


_PANEL_CACHE = {}          # in-process: avoid re-reading the ~27MB npz per call
DUMP_FETCH_RETRY_SEC = 15 * 60
_FORCE_DUMP_FETCH = False


def _dump_fetch_due(target) -> bool:
    """True when the on-disk dump is behind `target` and we should hit GitHub.

    fetched_for used to pin a behind-target dump for the life of the process,
    so a 5pm load (session complete, nightly scan not published until ~10pm)
    never picked up the new file. Retry on a cooldown instead.
    """
    if _FORCE_DUMP_FETCH:
        return True
    if _PANEL_CACHE.get("fetched_for") != target:
        return True
    import time as _time
    at = float(_PANEL_CACHE.get("fetched_at") or 0.0)
    return (_time.monotonic() - at) >= DUMP_FETCH_RETRY_SEC


def _dump_remote_size() -> int:
    """Content-Length of the GitHub dump, or 0 if HEAD fails."""
    import time as _time
    try:
        r = requests.head(
            DUMP_URL, timeout=20, allow_redirects=True,
            headers={"Cache-Control": "no-cache", "Pragma": "no-cache"},
            params={"t": int(_time.time())},
        )
        r.raise_for_status()
        return int(r.headers.get("Content-Length") or 0)
    except Exception as e:
        _log_exc("_dump_remote_size", e)
        return 0


def _github_get_dump() -> bytes:
    """Download stock_data.json.gz, bypassing the 5-minute CDN cache."""
    import time as _time
    r = requests.get(
        DUMP_URL, timeout=120,
        headers={"Cache-Control": "no-cache", "Pragma": "no-cache"},
        params={"t": int(_time.time())},
    )
    r.raise_for_status()
    return r.content


def _dump_payload_asof(content: bytes) -> str:
    """Majority last session date inside a dump gz, or '' if unreadable."""
    import gzip as _gz
    import collections
    try:
        data = json.loads(_gz.decompress(content).decode())
    except Exception as e:
        _log_exc("dump_payload_asof", e)
        return ""
    counts = collections.Counter()
    if isinstance(data, list):
        for row in data:
            dates = ((row or {}).get("_hist") or {}).get("dates") or []
            if dates:
                counts[str(dates[-1])[:10]] += 1
    if not counts:
        return ""
    # The date held by the most names. A later date wins a tie so a newly
    # published session is not hidden behind a handful of older prints.
    return max(counts.items(), key=lambda kv: (kv[1], kv[0]))[0]


def _dump_gz_bytes() -> bytes:
    """Newest nightly dump: the local stock scan or GitHub, whichever ends later.

    A sibling `stock/data/stock_data.json.gz` used to win whenever the file
    existed. A scan that had not been re-run then pinned every refresh to an
    older session even after GitHub already had the next close.
    """
    sib = b""
    path = _sibling_stock_dump()
    if path:
        try:
            with open(path, "rb") as f:
                sib = f.read()
        except OSError as e:
            _log_exc("dump.sibling.read", e)
            sib = b""
    remote_len = _dump_remote_size()
    if sib and remote_len > 0 and len(sib) == remote_len:
        return sib
    remote = b""
    try:
        remote = _github_get_dump()
    except Exception as e:
        _log_exc("dump.github", e)
        remote = b""
    if sib and remote:
        if sib == remote:
            return sib
        if _dump_payload_asof(remote) > _dump_payload_asof(sib):
            return remote
        return sib
    if remote:
        return remote
    if sib:
        return sib
    raise RuntimeError("nightly dump unavailable")


def dump_last_session():
    """Last date currently in the nightly dump panel (may trigger a fetch)."""
    try:
        _dts = load_dump_panel()[4]
        if _dts is None or len(_dts) == 0:
            return None
        return pd.Timestamp(_dts[-1]).normalize()
    except Exception as e:
        _log_exc("dump_last_session", e)
        return None


def dump_coverage() -> dict:
    """How many names are in the local nightly dump, and how full they are.

    Reads the in-process cache or the on-disk npz only — never hits GitHub,
    so the header can show this on every page without a 20MB download.
    Completeness is filled / expected *core* slots: a real print on the
    dump's as-of session (or the last 3 sessions if the newest date is a
    thin Yahoo partial), last-bar OHLCV, dollar volume, and the technicals
    computed from history. Optional fundamentals (P/E, dividend, short,
    ROIC) are not required — half the universe has no trailing P/E.
    """
    mt = 0.0
    try:
        mt = float(_dump_mtime() or 0.0)
    except Exception:
        mt = 0.0
    hit = _PANEL_CACHE.get("coverage")
    if (hit and hit[0] == mt and isinstance(hit[1], dict)
            and hit[1].get("_v") == 3):
        return hit[1]
    out = dict(n=0, pct=None, asof=None, loaded=False)
    try:
        out = _dump_coverage_compute()
    except Exception as e:
        _log_exc("dump_coverage", e)
    out["_v"] = 3
    _PANEL_CACHE["coverage"] = (mt, out)
    return out


def _dump_coverage_compute() -> dict:
    empty = dict(n=0, pct=None, asof=None, loaded=False)
    panel = tickers = sectors = mdv = dts = None
    funds = None
    last_ok = None
    recent_ok = None
    hit = _PANEL_CACHE.get("panel")
    if hit:
        panel, tickers, sectors, mdv, dts = hit[1]
        mt = hit[0]
        fh = _PANEL_CACHE.get("funds")
        if fh and fh[0] == mt:
            funds = fh[1]
        lh = _PANEL_CACHE.get("last_ok")
        if lh and lh[0] == mt:
            last_ok = lh[1]
        rh = _PANEL_CACHE.get("recent_ok")
        if rh and rh[0] == mt:
            recent_ok = rh[1]
    if tickers is None:
        path = _data_read_path(LOCAL_DUMP)
        if not path or not os.path.isfile(path):
            return empty
        try:
            try:
                z = np.load(path, allow_pickle=False, mmap_mode="r")
            except ValueError:
                z = _np_load_arrays(path)
        except (EOFError, OSError, zipfile.BadZipFile):
            try:
                os.remove(path)
            except Exception:
                pass
            return empty
        tickers = z["tickers"]
        sectors = z["sectors"]
        mdv = z["mdv"]
        dts = pd.to_datetime(z["dates"])
        panel = {f: z[f] for f in ("o", "h", "l", "c", "v")}
        funds = {}
        for i, f in enumerate(FUND_FIELDS):
            k = f"fund_{i}"
            if k in z.files:
                funds[f] = z[k]
        if "last_ok" in z.files:
            last_ok = np.asarray(z["last_ok"], dtype=bool)
        if "recent_ok" in z.files:
            recent_ok = np.asarray(z["recent_ok"], dtype=bool)
    n = int(len(tickers))
    if n <= 0 or panel is None:
        return empty
    # A trailing date with only a few hundred prints (Yahoo partial) is
    # not the dump's as-of session — using it as last_ok made the header
    # read ~69% while almost every name had the prior close.
    idx = -1
    n_last = 0
    if last_ok is not None and len(last_ok) == n:
        n_last = int(np.count_nonzero(last_ok))
    else:
        n_last = int(np.isfinite(panel["c"][-1]).sum())
    thin_last = n_last < max(80, int(_COVERAGE_MIN_LAST * n))
    # Score a thin last day against the prior session so completeness
    # does not collapse, but the as-of date stays dts[-1] — the same
    # "last session" Stock Range / flow_sessions shows.
    if thin_last and panel["c"].shape[0] >= 2:
        idx = -2
    asof = None
    try:
        if dts is not None and len(dts):
            asof = str(pd.Timestamp(dts[-1]).date())
    except Exception:
        asof = None
    ok = 0.0
    slots = 0.0

    def _add(arr, count):
        nonlocal ok, slots
        slots += float(count)
        if arr is None:
            return
        a = np.asarray(arr)
        if a.size == 0:
            return
        if a.dtype == bool or a.dtype == np.bool_:
            ok += float(np.count_nonzero(a))
        else:
            ok += float(np.isfinite(a.astype(np.float64, copy=False)).sum())

    if thin_last and recent_ok is not None and len(recent_ok) == n:
        _add(recent_ok, n)
    elif (not thin_last) and last_ok is not None and len(last_ok) == n:
        _add(last_ok, n)
    else:
        _add(panel["c"][idx], n)
    for f in ("o", "h", "l", "c", "v"):
        _add(panel[f][idx], n)
    _add(mdv, n)
    if funds:
        for f in _COVERAGE_FUNDS:
            _add(funds.get(f), n)
    pct = (100.0 * ok / slots) if slots else None
    if pct is not None:
        pct = min(100.0, pct)
    return dict(n=n, pct=pct, asof=asof, loaded=True, thin_last=thin_last)


def load_dump_panel():
    """Full OHLCV panel for ~5,700 stocks from the nightly magicpro33/stock
    dump. Cached to disk AND in-process (mtime-keyed).

    Freshness is judged against the LAST COMPLETED SESSION, not a rolling
    window of calendar days. The old rule ("refetch when >4 days stale") meant
    a dump ending Wednesday still counted as fresh on Friday, so the app could
    sit up to four sessions behind data that was already published — the money-
    movement panel would keep reporting a stale session with no way to tell.
    Returns (panel dict, tickers, sectors, mdv, dates).
    """
    import gzip as _gz
    target = _last_completed_session()
    LOCAL_DUMP_R = _data_read_path(LOCAL_DUMP)
    if os.path.exists(LOCAL_DUMP_R):
        mt = os.path.getmtime(LOCAL_DUMP_R)
        hit = _PANEL_CACHE.get("panel")
        # The in-process cache must be validated for FRESHNESS, not just for a
        # matching mtime. Returning on mtime alone meant that once a dump was
        # loaded, the process served it forever — and Streamlit Cloud keeps a
        # process alive for days, so the app could sit a session behind with no
        # way to recover. st.cache_data.clear() cannot help: _PANEL_CACHE is a
        # plain module dict and the Refresh button never reached it.
        if (hit and hit[0] == mt and not _FORCE_DUMP_FETCH
                and not _prefer_sibling_dump()):
            cached_last = _PANEL_CACHE.get("last_date")
            if cached_last is not None and cached_last >= target:
                return hit[1]
            # Behind target: retry GitHub on a cooldown, not once-per-process.
            # The nightly scan publishes hours after the session is complete.
            if not _dump_fetch_due(target):
                return hit[1]
            # stale: drop it and fall through to the re-download below
            _PANEL_CACHE.pop("panel", None)
            _PANEL_CACHE.pop("tick_ix", None)
        if not _npz_sha_ok(LOCAL_DUMP_R):
            try:
                os.remove(LOCAL_DUMP_R)
            except Exception:
                pass
            _PANEL_CACHE.pop("panel", None)
        else:
            try:
                z = _np_load_arrays(LOCAL_DUMP_R)
                last = pd.Timestamp(pd.to_datetime(z["dates"])[-1]).normalize()
                # Load stock info sets _FORCE_DUMP_FETCH so a same-asof dump
                # that newly includes fields (earnings dates) still downloads.
                # A newer sibling stock/ scan also beats a same-asof npz.
                if (not _FORCE_DUMP_FETCH and not _prefer_sibling_dump()
                        and (last >= target or not _dump_fetch_due(target))):
                    panel, tickers, sectors, mdv, dts, extra = _owned_panel_from_npz(z)
                    out = (panel, tickers, sectors, mdv, dts)
                    _PANEL_CACHE["panel"] = (mt, out)
                    _PANEL_CACHE["tick_ix"] = (mt, _tick_ix_map(tickers))
                    _PANEL_CACHE["last_date"] = last
                    if "recent_ok" in extra:
                        _PANEL_CACHE["recent_ok"] = (mt, extra["recent_ok"])
                    if "last_ok" in extra:
                        _PANEL_CACHE["last_ok"] = (mt, extra["last_ok"])
                    if "industries" in extra:
                        _PANEL_CACHE["industries"] = (mt, extra["industries"])
                    return out
                try:
                    z.close()
                except Exception:
                    pass
            except Exception as _le:
                _log_exc("load_dump_panel.npz", _le)
                # Corrupted/truncated local npz — a bad download, an interrupted
                # write, or a Streamlit Cloud disk hiccup (zipfile.BadZipFile and
                # friends). Don't let a bad cache file crash the whole app: drop
                # it and fall through to a fresh download below.
                try:
                    os.remove(LOCAL_DUMP_R)
                except Exception:
                    pass
                _PANEL_CACHE.pop("panel", None)
                _PANEL_CACHE.pop("tick_ix", None)
    import time as _time
    gz_local = _data_read_path(LOCAL_DUMP_GZ)
    remote_len = 0 if _FORCE_DUMP_FETCH else _dump_remote_size()
    local_len = -1
    try:
        if os.path.exists(gz_local):
            local_len = os.path.getsize(gz_local)
    except OSError:
        pass
    # Same bytes as last time and still a day behind — the scan has not
    # published yet. Do not pull 20MB again until the cooldown fires.
    if (remote_len > 0 and local_len == remote_len
            and os.path.exists(_data_read_path(LOCAL_DUMP))):
        _PANEL_CACHE["fetched_for"] = target
        _PANEL_CACHE["fetched_at"] = _time.monotonic()
        z = _np_load_dump()
        if z is not None:
            return z
    try:
        content = _dump_gz_bytes()
    except Exception as _de:
        # GitHub unreachable and the cache is >4 days old (or was just
        # dropped above as corrupt). A stale dump beats a dead Top 20 /
        # Lookup / APEX — fetch_history already works this way.
        sib = _sibling_stock_dump()
        if sib:
            try:
                with open(sib, "rb") as f:
                    content = f.read()
            except Exception:
                content = None
        else:
            content = None
        if content is None:
            if os.path.exists(_data_read_path(LOCAL_DUMP)):
                z = _np_load_dump()
                if z is not None:
                    _PANEL_CACHE["fetched_for"] = target
                    _PANEL_CACHE["fetched_at"] = _time.monotonic()
                    return z
            raise RuntimeError(f"nightly dump unavailable and no local copy: {_de}")
    try:
        with open(_data_write_path(LOCAL_DUMP_GZ), "wb") as _gf:
            _gf.write(content)
    except Exception:
        pass
    data = json.loads(_gz.decompress(content).decode())
    rows = [x for x in data if len(x.get("_hist", {}).get("dates", [])) >= 120]
    all_d = sorted({d for x in rows for d in x["_hist"]["dates"]})
    dix = {d: i for i, d in enumerate(all_d)}
    T, N = len(all_d), len(rows)
    panel = {f: np.full((T, N), np.nan, dtype=np.float32)
             for f in ("o", "h", "l", "c", "v")}
    key = dict(o="open", h="high", l="low", c="close", v="volume")
    tickers, sectors, industries = [], [], []
    funds = {f: np.full(N, np.nan, dtype=np.float32) for f in FUND_FIELDS}
    for j, x in enumerate(rows):
        ix = [dix[d] for d in x["_hist"]["dates"]]
        for f, kk in key.items():
            panel[f][ix, j] = x["_hist"][kk]
        tickers.append(x["Ticker"])
        sectors.append(x.get("Sector") or "Unknown")
        _an = x.get("_analyzer") if isinstance(x.get("_analyzer"), dict) else {}
        industries.append(str(_an.get("industry") or x.get("Industry") or "")[:64])
        for f in FUND_FIELDS:
            v = x.get(f)
            if v is not None:
                try:
                    funds[f][j] = float(v)
                except (TypeError, ValueError):
                    pass
    # Drop a trailing session only when it is a phantom / volume-only bar
    # (almost no real closes). Requiring 15% of the universe used to strip a
    # real but partial last session — the nightly scan often lands a few
    # hundred names on the newest date while the rest still end a day
    # earlier — so the date picker sat one session behind data already in
    # the dump. 80 real closes is enough to reject a NaN OHLC stub and keep
    # a genuine session.
    while T > 2:
        n_real = int(np.isfinite(panel["c"][-1]).sum())
        # 80 closes used to keep a Yahoo-partial last day (~10% of names).
        # Stormwatch then scored last_ok against that thin date and the
        # header read ~69% complete. Require a real majority session.
        if n_real >= max(80, int(_COVERAGE_MIN_LAST * N)):
            break
        for f in panel:
            panel[f] = panel[f][:-1]
        all_d = all_d[:-1]
        T -= 1
    # The tradeable guard needs to know whether a name actually PRINTED
    # recently. Snapshot that from the raw closes BEFORE the ffill — reading
    # it afterwards is a no-op, because ffill(limit=5) makes a halted or
    # delisted name look like it has a fresh price for another five sessions.
    last_ok = np.isfinite(panel["c"][-1])
    recent_ok = np.isfinite(panel["c"][-3:]).any(axis=0)
    panel["c"] = pd.DataFrame(panel["c"]).ffill(limit=5).values.astype(np.float32)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        mdv = np.nanmedian((panel["c"] * np.nan_to_num(panel["v"]))[-21:], axis=0)
    tickers, sectors = np.array(tickers, dtype="U24"), np.array(sectors, dtype="U48")
    industries = np.array(industries, dtype="U64")
    _dump_w = _data_write_path(LOCAL_DUMP)
    try:
        np.savez_compressed(
            _dump_w, tickers=tickers, sectors=sectors, industries=industries,
            mdv=mdv, dates=np.array(all_d, dtype="U10"),
            recent_ok=np.asarray(recent_ok, dtype=np.bool_),
            last_ok=np.asarray(last_ok, dtype=np.bool_),
            **panel,
            **{f"fund_{i}": funds[f] for i, f in enumerate(FUND_FIELDS)})
        mt = os.path.getmtime(_dump_w)
        _write_dump_sha(_dump_w)
    except Exception as _se:
        _log_exc("load_dump_panel.savez", _se)
        mt = 0.0
    del data, rows, content
    import gc as _gc
    _gc.collect()
    out = (panel, tickers, sectors, mdv, pd.to_datetime(all_d))
    _PANEL_CACHE.clear()
    _PANEL_CACHE["panel"] = (mt, out)
    _PANEL_CACHE["tick_ix"] = (mt, _tick_ix_map(tickers))
    _PANEL_CACHE["funds"] = (mt, funds)
    _PANEL_CACHE["industries"] = (mt, industries)
    _PANEL_CACHE["recent_ok"] = (mt, np.asarray(recent_ok, dtype=bool))
    _PANEL_CACHE["last_ok"] = (mt, np.asarray(last_ok, dtype=bool))
    _PANEL_CACHE["last_date"] = pd.Timestamp(all_d[-1]).normalize()
    _PANEL_CACHE["fetched_for"] = target
    import time as _t_done
    _PANEL_CACHE["fetched_at"] = _t_done.monotonic()
    return out


def _np_load_dump():
    """Load whatever dump npz is on disk, ignoring its age. Used as the
    stale fallback when the GitHub download fails."""
    try:
        _p = _data_read_path(LOCAL_DUMP)
        z = _np_load_arrays(_p)
        panel, tickers, sectors, mdv, dts, extra = _owned_panel_from_npz(z)
        out = (panel, tickers, sectors, mdv, dts)
        mt = os.path.getmtime(_p)
        _PANEL_CACHE["panel"] = (mt, out)
        _PANEL_CACHE["tick_ix"] = (mt, _tick_ix_map(tickers))
        if "recent_ok" in extra:
            _PANEL_CACHE["recent_ok"] = (mt, extra["recent_ok"])
        if "last_ok" in extra:
            _PANEL_CACHE["last_ok"] = (mt, extra["last_ok"])
        if "industries" in extra:
            _PANEL_CACHE["industries"] = (mt, extra["industries"])
        _PANEL_CACHE["last_date"] = pd.Timestamp(dts[-1]).normalize()
        return out
    except Exception as e:
        _log_exc("_np_load_dump", e)
        return None


def _recent_ok_mask(panel) -> np.ndarray:
    """True where the stock had a REAL close in the last 3 sessions.

    Reads the mask persisted by load_dump_panel (captured pre-ffill). Older
    npz files predate it, so fall back to the post-ffill check rather than
    crash — that fallback is permissive, not wrong-permissive-forever: the
    next nightly rebuild writes the real mask.
    """
    try:
        mt = _dump_mtime()
        hit = _PANEL_CACHE.get("recent_ok")
        if hit and hit[0] == mt:
            return hit[1]
        z = _np_load_arrays(_data_read_path(LOCAL_DUMP))
        if "recent_ok" in z.files:
            rok = z["recent_ok"].astype(bool)
            _PANEL_CACHE["recent_ok"] = (mt, rok)
            return rok
    except Exception as e:
        _log_exc("_recent_ok_mask", e)
    return np.isfinite(panel["c"][-3:]).any(axis=0)


def refresh_dump(force: bool = False):
    """Drop the in-process dump cache so the next read re-checks GitHub.

    `force=True` also deletes the local npz, guaranteeing a fresh download even
    if the file on disk still looks current. Returns the dump's last session
    date after reloading, so the caller can report what it actually got.
    """
    global _FORCE_DUMP_FETCH
    _PANEL_CACHE.clear()
    _RECORDS_CACHE.clear()
    if force:
        for _p in {LOCAL_DUMP, _data_read_path(LOCAL_DUMP), _data_write_path(LOCAL_DUMP)}:
            try:
                os.remove(_p)
            except FileNotFoundError:
                pass
            except Exception:
                pass
    _FORCE_DUMP_FETCH = True
    try:
        panel, tickers, sectors, mdv, dts = load_dump_panel()
        return pd.Timestamp(dts[-1]).normalize()
    except Exception:
        return None
    finally:
        _FORCE_DUMP_FETCH = False


def _tick_ix_map(tickers) -> dict:
    """Dump ticker → column index, plus BRK.B / BRK-B aliases."""
    ix = {}
    for i, raw in enumerate(tickers):
        key = str(raw).strip().upper()
        if not key:
            continue
        ix.setdefault(key, i)
        if "." in key and "=" not in key:
            left, _, right = key.partition(".")
            if len(right) == 1 and right.isalpha():
                ix.setdefault(f"{left}-{right}", i)
        elif key.count("-") == 1:
            left, _, right = key.partition("-")
            if len(right) == 1 and right.isalpha():
                ix.setdefault(f"{left}.{right}", i)
    return ix


def _ticker_index(ticker: str):
    """Row index of a ticker in the dump panel. Case/whitespace tolerant so
    every caller path (search box, row-select, URL, future callers) resolves
    the same symbol."""
    load_dump_panel()
    hit = _PANEL_CACHE.get("tick_ix")
    if not hit:
        return None
    ix = hit[1]
    key = str(ticker).strip().upper()
    if key in ix:
        return ix[key]
    if "." in key and "=" not in key:
        left, _, right = key.partition(".")
        if len(right) == 1 and right.isalpha():
            return ix.get(f"{left}-{right}")
    if key.count("-") == 1:
        left, _, right = key.partition("-")
        if len(right) == 1 and right.isalpha():
            return ix.get(f"{left}.{right}")
    return None


def dump_fundamentals_all():
    """All dump fundamentals as {field: array} aligned to load_dump_panel tickers."""
    load_dump_panel()   # ensure the npz exists / is fresh
    mt = _dump_mtime()
    hit = _PANEL_CACHE.get("funds")
    if hit and hit[0] == mt:
        return hit[1]
    _p = _data_read_path(LOCAL_DUMP)
    if os.path.exists(_p):
        z = _np_load_arrays(_p)
        files = getattr(z, "files", ())
        out = {}
        for i, f in enumerate(FUND_FIELDS):
            k = f"fund_{i}"
            if k in files:
                out[f] = np.ascontiguousarray(z[k], dtype=np.float32)
            else:
                n = int(len(z["tickers"])) if "tickers" in files else 0
                out[f] = np.full(n, np.nan, dtype=np.float32)
        try:
            z.close()
        except Exception:
            pass
        _PANEL_CACHE["funds"] = (mt, out)
        return out
    return hit[1] if hit else {f: np.array([]) for f in FUND_FIELDS}


def dump_industries():
    """Yahoo industry strings aligned to load_dump_panel tickers."""
    load_dump_panel()
    mt = _dump_mtime()
    hit = _PANEL_CACHE.get("industries")
    if hit and hit[0] == mt:
        return hit[1]
    _p = _data_read_path(LOCAL_DUMP)
    if os.path.exists(_p):
        try:
            z = _np_load_arrays(_p)
            if "industries" in z.files:
                out = np.array(z["industries"], copy=True)
                try:
                    z.close()
                except Exception:
                    pass
                _PANEL_CACHE["industries"] = (mt, out)
                return out
            try:
                z.close()
            except Exception:
                pass
        except Exception as _ie:
            _log_exc("dump_industries.npz", _ie)
    _, tickers, *_rest = load_dump_panel()
    out = np.array([""] * len(tickers), dtype="U64")
    gz = _data_read_path(LOCAL_DUMP_GZ)
    if os.path.exists(gz):
        import gzip as _gz
        try:
            with _gz.open(gz, "rt", encoding="utf-8") as f:
                data = json.load(f)
            ix = {t: i for i, t in enumerate(tickers)}
            for rec in data:
                j = ix.get(rec.get("Ticker"))
                if j is None:
                    continue
                an = rec.get("_analyzer") if isinstance(rec.get("_analyzer"), dict) else {}
                out[j] = str(an.get("industry") or rec.get("Industry") or "")[:64]
        except Exception as _ge:
            _log_exc("dump_industries.gz", _ge)
    _PANEL_CACHE["industries"] = (mt, out)
    return out


# Big movers only. Values = 5d excess vs liquid universe on
# stock_data.json.gz (2025-08-13 → 2026-10-08, walk-forward, step 5d).
# WASH OUT / SELL OFF / GAP UP / BREAKOUT are causal price flags.
# EARN ↑ / SQUEEZE use the dump's latest fundamental snapshot.
CATALYST_METRICS = {
    "washout":  {"icon": "💥", "label": "WASH OUT", "side": "up",   "value": 8},
    "earn_up":  {"icon": "📈", "label": "EARN ↑",   "side": "up",   "value": 4},
    "breakout": {"icon": "🚀", "label": "BREAKOUT", "side": "up",   "value": 3},
    "buyout":   {"icon": "🤝", "label": "M&A",      "side": "up",   "value": 6},
    "fda":      {"icon": "💊", "label": "FDA",      "side": "up",   "value": 5},
    "deal":     {"icon": "🔗", "label": "DEAL",     "side": "up",   "value": 3},
    "selloff":  {"icon": "🩸", "label": "SELL OFF", "side": "down", "value": -12},
    "gap_up":   {"icon": "🎈", "label": "GAP UP",   "side": "down", "value": -8},
    "offering": {"icon": "💸", "label": "OFFERING", "side": "down", "value": -8},
    "legal":    {"icon": "⚖️", "label": "LEGAL",    "side": "down", "value": -5},
    "squeeze":  {"icon": "🩳", "label": "SQUEEZE",  "side": "down", "value": -3},
    "bimodal":  {"icon": "🔶", "label": "BIMODAL",  "side": "both", "value": 0},
}
NEWS_TO_CATALYST = {
    "buyout": "buyout", "fda": "fda", "partnership": "deal",
    "legal": "legal", "offering": "offering", "earn_growth": "earn_up",
    "squeeze": "squeeze", "breakout": "breakout",
}


CAT_UP_COL = "▲ Up"
CAT_DOWN_COL = "▼ Down"
HEALTH_COL = "Health/Piotroski"
SETUP_COL = "Clean Setup"
EARN_COL = "Earnings"
HEALTH_SETUP_HELP = {
    HEALTH_COL: (
        "Financial Health bar (gross margin, ROIC, ROE/ROA, D/E, current "
        "ratio) plus Piotroski 9-point score. Green Strong, amber OK, red Weak."
    ),
    SETUP_COL: (
        "Clean Setup trend — multi-factor vote (EMA stack, MACD, ADX, "
        "Donchian, Supertrend, Aroon, structure, ROC, PSAR, Ichimoku). "
        "▲ Bull / ▼ Bear / — Mixed, same as the overlay."
    ),
    EARN_COL: (
        "Days until the next earnings print, Eastern US calendar. "
        "Green is clear, amber inside 21 days, red inside a week."
    ),
}

# Hover text for scanner / chart table headers. Scanner-specific configs
# override these when a column means something narrower on that list.
SCAN_COL_HELP = {
    "#": "Scan rank. 1 is first on this list. Click the header to sort.",
    "Ticker": "Exchange symbol. Tap the row to open the chart and company profile.",
    "Name": "Company or fund name from the nightly dump.",
    "Sector": "GICS-style sector from the nightly dump.",
    "Shortage": "Which scarce market this company is in: grid equipment, gas turbines, memory and storage, construction trades, housing, home and elder care, clinical care, or child care.",
    "Price": "Last close in the nightly dump, unless a live quote column is also shown.",
    "Live": "Live last trade (Alpaca when a key is set, otherwise Yahoo — can lag ~15 min).",
    "Chg%": "Percent change vs the prior session close.",
    "Chg %": "Percent change vs the prior session close.",
    "Src": "Where the live price came from — Alpaca or Yahoo.",
    "Score": "This scanner's rank score. Higher is better on this list.",
    "Macro": "Macro-lens sector tilt applied on top of the scanner score.",
    "MacroFit": "Sector multiplier from the chosen macro playbook. Above 1.00 = that regime historically favors the sector.",
    "Adj": "Score after the macro-lens multiplier. This is what the list is sorted by when a lens is on.",
    "P/E": "Price / trailing earnings. Blank when earnings are missing or negative.",
    "MarketCap": "Dump market capitalization.",
    "ROIC": "Return on invested capital. 15%+ often marks a durable moat.",
    "OE Yield": "Owner-earnings yield — cash generated relative to price.",
    "Value": "0–100 undervalued scale. Higher means the last close is cheaper versus next year's earnings, after cash, book, sales, the analyst target, quality, and distance from the 52-week high.",
    "Band": "Deep is 75 or higher. Cheap is 62 to 74. Mild is the rest of this list.",
    "Fwd PE": "Last close divided by next year's EPS from the nightly dump.",
    "Yield": "Earnings yield on this row. Forward EPS divided by the last close, or one over a cheap trailing P/E when the forward estimate is missing.",
    "Basis": "Forward uses next year's EPS. Trailing uses a cheap trailing P/E because no usable forward estimate was on the dump.",
    "Trail PE": "Trailing price / earnings from the nightly dump.",
    "P/B": "Price / book. Lower is cheaper. Blank outside 0.15 to 15.",
    "P/S": "Price / sales. Counts in the score when profit margin is positive.",
    "Target": "Analyst mean target versus the last close. Positive means the target is above the price.",
    "Off high": "How far the last close sits under the 52-week high.",
    "FCF yield": "Free cash flow divided by market cap.",
    "F-Score": "Piotroski 9-point score from the nightly dump.",
    "Margin": "Profit margin from the nightly dump.",
    "Earn g": "Year-over-year earnings growth from the nightly dump.",
    "Rev g": "Year-over-year revenue growth from the nightly dump.",
    "Mkt cap": "Market cap from the nightly dump.",
    "ROIC Trend": "Year-over-year change in ROIC. Positive = the moat is widening.",
    "RevGrowth": "Year-over-year revenue growth from the nightly dump.",
    "RevenueGrowth": "Year-over-year revenue growth from the nightly dump.",
    "EarningsGrowth": "Year-over-year earnings growth from the nightly dump.",
    "Forward EPS": "Analyst forward EPS (next fiscal year) from the nightly dump. Best EPS ranks this highest first.",
    "ForwardEPS": "Analyst forward EPS (next fiscal year) from the nightly dump. Best EPS ranks this highest first.",
    "Gross Margin": "Gross profit ÷ revenue. 60%+ is pricing power.",
    "GrossMargin": "Gross profit ÷ revenue. 60%+ is pricing power.",
    "Piotroski": "Piotroski F-Score (0–9). 7–9 strong; 0–2 weak.",
    "D/E": "Debt / equity from the dump. Lower is a stronger fortress.",
    "Current ratio": "Current assets ÷ current liabilities. Above 1.0 covers near-term bills.",
    "RangePos": "Where price sits in the lookback high–low range. 0% = lows, 100% = highs.",
    "RangeHigh": "High of the lookback window used for range position.",
    "RangeLow": "Low of the lookback window used for range position.",
    "RangeATR": "Width of the coil in ATRs. Tighter = a cleaner spring.",
    "RVOL": "Recent volume vs its own average. Above 1 = busier than usual.",
    "RSI": "14-period RSI. Zone meaning depends on the scanner (washout vs thrust).",
    "MA50": "50-session moving average from the dump panel.",
    "OwnerEarnings": "Owner earnings in dollars from the dump.",
    "Div Yield": "Trailing dividend yield.",
    "Div Rate": "Annualized dividend per share.",
    "Short % Float": "Short interest as a percent of float.",
    "Days to Cover": "Short interest ÷ average daily volume.",
    "MFI_Signal": "Money Flow Index tell from the dump (buying vs selling pressure).",
    "First print": "First date this name appears on the nightly tape.",
    "Days listed": "Sessions on the tape since the first print. Proxy for a recent listing.",
    "DaysListed": "Sessions on the tape since the first print. Proxy for a recent listing.",
    "Pricing power": "Can it raise prices without losing customers? Habit, necessity, no substitute.",
    "Moat": "Hard-to-copy advantage from the 3 Magic Rules check.",
    "Fortress": "Balance-sheet fortress from the 3 Magic Rules check.",
    "Data": "How many of this scanner's inputs this name actually has. Missing inputs rank at the bottom.",
    "Tests": "How many of the measurable quality bars this stock clears.",
    "Felix": "Weighted Felix checklist (ROIC, OE yield, Piotroski, ROIC trend, growth). The macro lens does not change this number.",
    "Tech": "Technical pillar: momentum, range, relative volume, trend, RSI, MACD.",
    "Quality": "Quality pillar: Piotroski, golden cross, ROIC, revenue and earnings growth.",
    "Tailwind": "Cascade tailwind: how strongly firing waves historically push this name over the next week.",
    "Vol%": "Realized volatility on this timeframe's own scale.",
    "ValueArea": "Price vs the volume-profile value area. Below value scores best on APEX.",
    "Regime": "Trend-tally context (price vs moving averages).",
    "RS": "Return versus the market (or SPY) over the scanner's window.",
    "VAL": "Value-area low — bottom of the high-volume zone.",
    "POC": "Point of control — the heaviest-volume price in the window.",
    "VAH": "Value-area high — top of the high-volume zone.",
    "Stage": "TRIGGERED = POC reclaimed. SWEPT = lows taken, reclaim pending. COILING = range forming.",
    "BarsAgo": "Sessions since this stage began. 0 = it happened on the latest bar.",
    "ToPOC%": "Distance from price to the POC. Negative = still below it.",
    "Entry": "Modeled entry — usually the POC or next-bar open on a trigger.",
    "Stop": "Stop level used by this setup (below the sweep on POC Future).",
    "Target": "Target on the far side of the range.",
    "R:R": "Reward-to-risk: (target − entry) / (entry − stop).",
    "Win%": "How often similar setups reached target before stop on the dump replay.",
    "ExpR": "Expected R from that win rate and payoff. Read it next to Win%.",
    "Where": "Which field matched: name, business summary, or both.",
    "Snippet": "The matching stretch of text.",
    "Current": "Live last trade. Refresh to pull a new print.",
    "Change": "Percent from the first time this name hit this list to the live price.",
    "Lens": "Named macro playbook. The live mark is the regime the tape is in now.",
    "The bet": "What this lens is betting on — the regime thesis in one line.",
    "Wins": "Sectors and groups this playbook historically favors.",
    "Loses": "Sectors and groups this playbook historically fades.",
    "Why": "Why this word is treated as a market tell.",
    "Speech": "Which speech or article this count came from.",
    "Word": "Word or phrase counted in the scanned remarks.",
    "Times said": "How often this word appeared in the scanned speeches.",
    "Speeches": "How many speeches contained this word.",
    "Flag": "Why this word is highlighted as a market signal.",
    "Hits": "How many times the searched phrase (or window) hit.",
    "Theme": "Reset-regime theme this ticker mapped to in the measured sample.",
    "Excess % / 21d": "21-session excess vs SPY while that Reset theme was in play.",
    "StormScore": "ShakeOut composite: reversal, range-low coil, peer catch-up, Bollinger stretch, RSI — then the macro-lens fit.",
    "Shakeout": "Checklist 0–5: 5d down, lower 40% of the 63d range, RSI < 40, sector residual, compressed vol.",
    "Ret5": "Five-session return. A mild selloff is the shakeout this setup wants.",
    "Resid21": "21-day return vs the equal-weight sector.",
    "VolRatio": "Short-window realized vol vs a longer window. Below ~0.85 = compressed.",
    "SuggestedStop": "Backtested stop under the coil (entry minus the validated %).",
    "Rank": "Order on this table. 1 is first.",
    "Hot": "🔥 = this sector is in the current money-flow shortlist.",
    "Ret": "Dollar-weighted return for the sector over the chosen window.",
    "Breadth": "Share of names in the sector that rose.",
    "VolSurge": "Median dollar-volume vs its own 63-day average. Above 1 = unusual turnover.",
    "Names": "How many liquid names this row is built from.",
    "Leads": "Upstream node — its moves come first.",
    "Follows": "Downstream node — historically reacts within the horizon.",
    "IC": "Spearman rank correlation of the source's impulse with the target's next-horizon return.",
    "Hit %": "Share of past impulse days when the target moved in the forecast direction.",
    "FollowCorr": "Correlation of this node's 5-day move with the stock's 5-day move one week later.",
    "Beta": "Size of the lagged response: node +1% → stock historically moves this % the following week.",
    "OddsUp": "Share of analog look-alikes that finished higher after 21 sessions.",
    "Typical": "Median analog outcome — the middle-of-the-pack 21-session result.",
    "PopOdds": "Share of analogs that popped +15% or more.",
    "Worst10": "10th-percentile analog outcome — roughly 1 in 10 did at least this badly.",
    "Best10": "90th-percentile analog outcome — the rough best case.",
    "Cases": "How many historical look-alikes this forecast is built on.",
    "Fit": "Quality score multiplied by this sector's multiplier under the chosen scenario.",
    "Elec%": "Raw return in the current pre-vote window.",
    "XS%": "Return minus the equal-weight liquid universe. Positive = beat the market.",
    "Ctrl%": "Excess in the same calendar stretch last year (off-year).",
    "Alpha": "This cycle's excess minus the off-year control — the election-year lift.",
    "Beat%": "Share of names that beat the market in the window.",
    "Weeks": "How many weeks in the pre-vote stretch beat the market.",
    "Live21": "Excess vs the market over the last 21 sessions.",
    "Official": "Senator, Representative, or other official on the STOCK Act filing.",
    "Chamber": "Senate, House, or other body on the filing.",
    "Party": "Party on the filing.",
    "State": "State the official represents.",
    "Asset": "Ticker or asset description on the filing.",
    "Trade date": "When the official reported executing the trade.",
    "Filed": "When the periodic transaction report was filed.",
    "Age": "How old the trade is relative to today.",
    "Delay": "Days from trade date to filing date.",
    "Late": "Whether the filing missed the STOCK Act window.",
    "Bought $": "Reported dollar amount (or range midpoint) bought.",
    "Range": "Reported dollar range on the filing.",
    "Buyers": "How many officials bought this name in the window.",
    "Who": "Insider or official name on the row.",
    "Role": "Title on the Form 4 or STOCK Act filing.",
    "Source": "Which filing feed this row came from.",
    "Filing": "Link to the periodic transaction report.",
    "Owner": "Insider or 13F institution. Repeat filings are summed.",
    "Shares": "Reported share count.",
    "Date": "Filing or trade date on this row.",
    "Insider": "Officer, director, or 10% holder on the Form 4.",
    "Action": "Buy or sell (and related Form 4 codes) on the filing.",
    "Value": "Dollar value when a price is available.",
    "Note": "Your saved note on this watchlist name.",
    "Added": "When this name was saved.",
    "Saved": "Calendar day you saved it.",
    "Price then": "Price on the day you saved it.",
    "Price now": "Current quote vs the saved price.",
    "Since saved": "Return since the day you saved it.",
    "Scanner": "Which scanner saved this name.",
    "sel": "Select the row to open or remove it.",
    "Fav": "Favorite star. Separate from row selection.",
    "Sentinel": "Early-warning asset chosen for speed and trading hours.",
    "Last": "Latest close (or last trade for 24/7 assets).",
    "5d %": "Return over the last 5 sessions.",
    "21d %": "Return over the last 21 sessions.",
    "ImpulseZ": "5-day return as a z-score vs this asset's own trailing year. |z| ≥ 1.25 is a wave.",
    "Signal": "Whether the impulse is firing (surging / dumping) or quiet.",
    "z-score": "How unusual this 21-day move is versus its own past year.",
    "21d move %": "Raw 21-session percent change on this bond or credit proxy.",
    "Reading": "Plain-English take on this signal.",
    "Role": "Whether this leg votes in the macro advisor or is context only.",
    "strat": "Direction-adjusted mean return of the top forecasts that week.",
    "bench": "Equal-weight universe over the same horizon — the bar to beat.",
    "excess": "Strategy minus universe. Green = the forecasts earned their keep.",
    "Argues for": "Which macro regime this evidence point supports.",
    "Weight": "How many points this evidence adds to the regime call.",
    "Ignition": "Live momentum sub-score, 0–100, from relative volume, velocity, VWAP, and breakout tells.",
    "Fuel": "Primed-to-move sub-score, 0–100: short interest, insider flow, news, float, 52-week distance.",
    "NightlyRank": "How this name scored in last night's dump ranking (yesterday's homework).",
    "Surge": "Last few bars' volume vs this session's average bar.",
    "Vel %/5m": "Percent price move over the last 5 minutes.",
    "VWAP+": "Y = last is above VWAP (buyers in control of the session).",
    "HOD": "NEW = new session high. near = within 0.5% of the high.",
    "RSI5": "RSI(14) on 5-minute bars. 55–75 is thrust; above 75 is stretched.",
    "Short%Flt": "Short interest as a percent of float.",
    "InsiderNet$": "Net insider buys minus sells over the last 90 days (Form 4).",
    "Trader": "Officer, director, 10% holder, or member of Congress on the buy.",
    "Role": "Title on the filing — CEO, Director, Senator, Representative.",
    "Buys": "Purchases old enough to score. A buy counts once the horizon has passed.",
    "Wins": "Scored buys whose close was higher after the horizon.",
    "Losses": "Scored buys whose close was lower or flat after the horizon.",
    "Win %": "Wins divided by scored buys. Open buys are not in this rate.",
    "Avg %": "Average percent change from the entry close to the close after the horizon.",
    "Best %": "That person's best scored buy.",
    "Bought $": "Reported dollars, or the midpoint of a Congress amount band.",
    "Est. profit $": "Bought dollars times the scored percent change. A rough dollar result, not a brokerage fill.",
    "Open": "Buys that are not old enough to score yet.",
    "News48h": "Headline count in the last 48 hours.",
    "Signals": "Which live ignition triggers are firing on this name.",
    CAT_UP_COL: (
        "Catalyst names on this ticker. Hover the icons in the Catalysts box "
        "for what each one means."
    ),
}


def scan_col_help(name: str) -> str:
    """Hover text for a scanner / chart column header."""
    n = str(name or "")
    return HEALTH_SETUP_HELP.get(n) or SCAN_COL_HELP.get(n) or ""


def _coltip_css() -> str:
    """Column-help chips. Fortune uses paper and bronze instead of navy."""
    try:
        import streamlit as _st
        light = str(_st.session_state.get("mw_look") or "") == "Fortune"
    except Exception:
        light = False
    if light:
        lab_bg, lab_fg, lab_bd = "#F3EBDD", "#5C3A1A", "#C6A15B"
        pop_bg, pop_fg, pop_bd = "#FFFCF6", "#2C2416", "#C6A15B"
        hover = "#8A6A2F"
    else:
        lab_bg, lab_fg, lab_bd = "rgba(8,19,37,.72)", "#C5D4FF", "rgba(103,232,249,.4)"
        pop_bg, pop_fg, pop_bd = "#0c1829", "#EAF2FF", "#67E8F9"
        hover = "#67E8F9"
    return (
        "<style>"
        ".mw-coltip-row{display:flex;flex-wrap:wrap;gap:6px 8px;"
        "margin:2px 0 10px;align-items:center;position:relative;z-index:20}"
        ".mw-coltip{position:relative;display:inline-block;cursor:help;z-index:21}"
        f".mw-coltip-lab{{display:inline-block;padding:4px 9px;border-radius:8px;"
        f"border:1px solid {lab_bd};color:{lab_fg};font-size:11px;"
        f"font-weight:700;letter-spacing:.04em;background:{lab_bg};"
        f"text-decoration:underline dotted {lab_bd};text-underline-offset:3px}}"
        f".mw-coltip:hover .mw-coltip-lab,.mw-coltip:focus .mw-coltip-lab{{"
        f"color:{hover};border-color:{hover}}}"
        ".mw-coltip-pop{display:none;position:absolute;left:0;top:calc(100% + 7px);"
        "z-index:99999;min-width:220px;max-width:300px;padding:9px 11px;"
        f"background:{pop_bg};border:1px solid {pop_bd};border-radius:10px;"
        f"color:{pop_fg};font-size:12px;font-weight:500;line-height:1.4;"
        "box-shadow:0 10px 28px rgba(0,0,0,.18);white-space:normal}"
        ".mw-coltip:hover .mw-coltip-pop,.mw-coltip:focus .mw-coltip-pop{"
        "display:block}"
        "</style>"
    )


def scan_col_help_strip_html(cols) -> str:
    """Real HTML hover popups. Streamlit's canvas table headers cannot show help."""
    import html as _html
    bits = []
    seen = set()
    for c in cols or []:
        name = str(c or "").strip()
        if not name or name in seen:
            continue
        seen.add(name)
        tip = scan_col_help(name)
        if not tip:
            continue
        bits.append(
            "<span class='mw-coltip' tabindex='0'>"
            f"<span class='mw-coltip-lab'>{_html.escape(name)}</span>"
            f"<span class='mw-coltip-pop'>{_html.escape(tip)}</span>"
            "</span>"
        )
    if not bits:
        return ""
    return _coltip_css() + "<div class='mw-coltip-row'>" + "".join(bits) + "</div>"


def render_scan_col_help_strip(st_mod, cols) -> None:
    """Draw hover-help chips for a scan list's columns."""
    markup = scan_col_help_strip_html(cols)
    if not markup or st_mod is None:
        return
    if hasattr(st_mod, "html"):
        st_mod.html(markup)
    else:
        st_mod.markdown(markup.replace("$", "&#36;"), unsafe_allow_html=True)


def _cat_tag(key: str) -> str:
    m = CATALYST_METRICS[key]
    return f"{m['icon']} {m['label']}"


def assemble_catalysts(dump_keys=None, news=None, metrics=None,
                       news_map=None) -> dict:
    """Merge dump flags + news into up/down groups and a net score."""
    M = metrics or CATALYST_METRICS
    nmap = news_map or NEWS_TO_CATALYST
    keys = list(dump_keys or [])
    nd = news or {}
    for ctype in nd.get("on") or []:
        cid = nmap.get(ctype, ctype if ctype in M else None)
        if cid and cid not in keys:
            keys.append(cid)
    on_types = set(nd.get("on") or [])
    if any(c in on_types for c in ("fda", "legal", "buyout", "earnings")):
        if "bimodal" not in keys:
            keys.append("bimodal")
    filtered = []
    for ctype in nd.get("filtered") or []:
        cid = nmap.get(ctype, ctype if ctype in M else None)
        if cid and cid not in keys and cid not in filtered:
            filtered.append(cid)
    up, down, other = [], [], []

    def _put(cid, extra=""):
        m = M.get(cid)
        if not m:
            return
        tag = f"{m['icon']} {m['label']}{extra}"
        if m["side"] == "up":
            up.append(tag)
        elif m["side"] == "down":
            down.append(tag)
        else:
            other.append(tag)

    for cid in keys:
        _put(cid)
    for cid in filtered:
        _put(cid, " (filtered)")
    score = int(sum(M[c]["value"] for c in keys if c in M))
    up_s, down_s, other_s = " · ".join(up), " · ".join(down), " · ".join(other)
    parts = []
    if up_s:
        parts.append(f"▲ {up_s}")
    if down_s:
        parts.append(f"▼ {down_s}")
    if other_s:
        parts.append(other_s)
    return {
        "keys": keys, "filtered": filtered, "score": score,
        "up": up_s, "down": down_s, "other": other_s,
        "text": "   |   ".join(parts),
    }


def ticker_catalysts(ticker: str, sector: str | None = None,
                     fetch_news: bool = True) -> dict:
    """Signed dump + news catalysts for one ticker (Stock Lookup / detail)."""
    tk = str(ticker or "").strip().upper()
    empty = assemble_catalysts()
    if not tk:
        return empty
    try:
        mapping = dump_catalyst_map()
    except Exception:
        mapping = {}
    dump_keys = list((mapping.get(tk) or {}).get("keys") or [])
    sec = str(sector or "").strip()
    if not sec:
        try:
            sec = str((dump_fundamentals(tk) or {}).get("Sector") or "")
        except Exception:
            sec = ""
    news = {}
    if fetch_news:
        try:
            news = news_catalyst_detail([tk], {tk: sec}) or {}
        except Exception:
            news = {}
    return assemble_catalysts(dump_keys, news.get(tk))


# Lookup-only extras. value 0 so scanner ranking is unchanged.
LOOKUP_EXTRA_METRICS = {
    "upgrade":      {"icon": "⬆️", "label": "UPGRADE",     "side": "up",   "value": 0},
    "target_up":    {"icon": "🎯", "label": "TARGET ↑",    "side": "up",   "value": 0},
    "insider_buy":  {"icon": "🕵️", "label": "INSIDER BUY", "side": "up",   "value": 0},
    "buyback":      {"icon": "♻️", "label": "BUYBACK",     "side": "up",   "value": 0},
    "div_hike":     {"icon": "💵", "label": "DIV ↑",       "side": "up",   "value": 0},
    "guide_up":     {"icon": "📣", "label": "GUIDE ↑",     "side": "up",   "value": 0},
    "contract":     {"icon": "📜", "label": "CONTRACT",    "side": "up",   "value": 0},
    "index_add":    {"icon": "📌", "label": "INDEX ADD",   "side": "up",   "value": 0},
    "activist":     {"icon": "📢", "label": "ACTIVIST",    "side": "up",   "value": 0},
    "golden":       {"icon": "✨", "label": "GOLDEN X",    "side": "up",   "value": 0},
    "oversold":     {"icon": "🌊", "label": "OVERSOLD",    "side": "up",   "value": 0},
    "gap_down":     {"icon": "📉", "label": "GAP DOWN",    "side": "down", "value": 0},
    "downgrade":    {"icon": "⬇️", "label": "DOWNGRADE",   "side": "down", "value": 0},
    "target_dn":    {"icon": "🎯", "label": "TARGET ↓",    "side": "down", "value": 0},
    "insider_sell": {"icon": "🚪", "label": "INSIDER SELL","side": "down", "value": 0},
    "div_cut":      {"icon": "✂️", "label": "DIV CUT",     "side": "down", "value": 0},
    "guide_dn":     {"icon": "📣", "label": "GUIDE ↓",     "side": "down", "value": 0},
    "miss":         {"icon": "❌", "label": "MISS",        "side": "down", "value": 0},
    "fda_fail":     {"icon": "🚫", "label": "FDA FAIL",    "side": "down", "value": 0},
    "resign":       {"icon": "👤", "label": "RESIGN",      "side": "down", "value": 0},
    "halt":         {"icon": "🛑", "label": "HALT",        "side": "down", "value": 0},
    "bankrupt":     {"icon": "💀", "label": "DISTRESS",    "side": "down", "value": 0},
    "death_x":      {"icon": "✖️", "label": "DEATH X",     "side": "down", "value": 0},
    "stretched":    {"icon": "🔥", "label": "STRETCHED",   "side": "down", "value": 0},
    "dtc":          {"icon": "⏳", "label": "DTC HIGH",    "side": "down", "value": 0},
    "earn_soon":    {"icon": "📅", "label": "EARNINGS",    "side": "both", "value": 0},
    "geo":          {"icon": "🌍", "label": "GEO/MACRO",   "side": "both", "value": 0},
    "rate":         {"icon": "🏦", "label": "FED/RATES",   "side": "both", "value": 0},
}
LOOKUP_CATALYST_METRICS = {**CATALYST_METRICS, **LOOKUP_EXTRA_METRICS}
CATALYST_MEANINGS = {
    "washout":      "New 63-day low. Washed-out names often bounced in the sample.",
    "earn_up":      "Earnings growth 25%+ or a beat vs estimates.",
    "breakout":     "Close at a fresh 63-day high, or 52-week-high news.",
    "buyout":       "Merger, takeover, or sale-process headlines.",
    "fda":          "Trial, approval, or FDA news (healthcare names).",
    "deal":         "Partnership, contract, or joint-venture news.",
    "selloff":      "Heavy volume and a hard down day. Pressure often continues.",
    "gap_up":       "Opened 3%+ through the prior close. The chase often fades.",
    "offering":     "Share sale / dilution — more stock, usually lower price.",
    "legal":        "Lawsuit, settlement, or investigation headlines.",
    "squeeze":      "Crowded short (15%+ of float while price is already up).",
    "bimodal":      "Earnings, FDA, legal, or M&A overlapping — can cut either way.",
    "upgrade":      "Analyst raised the rating in recent news or the last 45 days.",
    "target_up":    "Consensus price target sits well above the last print.",
    "insider_buy":  "Insiders were net buyers over the last 90 days.",
    "buyback":      "Share repurchase / buyback program in the news.",
    "div_hike":     "Dividend raised or a special dividend.",
    "guide_up":     "Company raised outlook or guidance.",
    "contract":     "Won a contract, award, or large order.",
    "index_add":    "Added to a major index (forced buying from funds).",
    "activist":     "13D / activist stake — someone is pushing for a change.",
    "golden":       "50-day average crossed above the 200-day (golden cross).",
    "oversold":     "Daily RSI is washed out (30 or below).",
    "gap_down":     "Opened 3%+ below the prior close.",
    "downgrade":    "Analyst cut the rating in recent news or the last 45 days.",
    "target_dn":    "Trading above the consensus target — limited street upside.",
    "insider_sell": "Insiders were net sellers over the last 90 days.",
    "div_cut":      "Dividend cut, slashed, or suspended.",
    "guide_dn":     "Company cut or withdrew guidance.",
    "miss":         "Missed earnings or revenue vs estimates.",
    "fda_fail":     "FDA rejection, clinical hold, or failed trial.",
    "resign":       "CEO/CFO resignation or sudden executive exit.",
    "halt":         "Trading halt for news.",
    "bankrupt":     "Bankruptcy, default, or going-concern language.",
    "death_x":      "50-day average crossed below the 200-day (death cross).",
    "stretched":    "Daily RSI is extended (75 or higher).",
    "dtc":          "Days-to-cover is high (7+). Crowded short.",
    "earn_soon":    "Earnings print within about a week — binary event.",
    "geo":          "Tariff, sanction, or trade-war headlines.",
    "rate":         "Fed / FOMC / rate-cut or hike headlines.",
}
LOOKUP_NEWS_MAP = {
    **NEWS_TO_CATALYST,
    "earnings": "earn_soon", "geopolitical": "geo", "rate": "rate",
    "upgrade": "upgrade", "downgrade": "downgrade",
    "guide_up": "guide_up", "guide_dn": "guide_dn",
    "buyback": "buyback", "div_hike": "div_hike", "div_cut": "div_cut",
    "contract": "contract", "index_add": "index_add", "activist": "activist",
    "miss": "miss", "fda_fail": "fda_fail", "resign": "resign",
    "halt": "halt", "bankrupt": "bankrupt", "deal": "deal",
}

# Phrase buckets for Lookup deep search. Noisy single words (oil, china, fed)
# are avoided; phrases have to look like an event.
_LOOKUP_NEWS_BUCKETS = {
    "buyout":     (["acquisition", "acquire", "merger", "takeover", "buyout",
                    "going private", "lbo", "strategic review"], 2),
    "fda":        (["fda approval", "fda clears", "fda granted", "pdufa",
                    "phase 3", "phase iii"], 1),
    "fda_fail":   (["clinical hold", "complete response letter", "fda rejection",
                    "crl ", "trial failed", "missed endpoint"], 1),
    "deal":       (["partnership", "joint venture", "licensing deal",
                    "supply agreement", "collaboration"], 1),
    "legal":      (["class action", "sec investigation", "doj ", "lawsuit",
                    "subpoena", "antitrust"], 2),
    "offering":   (["secondary offering", "share offering", "atm offering",
                    "registered direct", "public offering", "dilution"], 1),
    "squeeze":    (["short squeeze", "short covering", "most shorted"], 1),
    "breakout":   (["52-week high", "all-time high", "record high", "breakout"], 1),
    "earn_up":    (["earnings beat", "beat estimates", "record earnings",
                    "eps beat", "tops estimates"], 1),
    "miss":       (["earnings miss", "missed estimates", "revenue miss",
                    "misses estimates", "falls short"], 1),
    "upgrade":    (["upgraded to", "upgrade to buy", "raised to overweight",
                    "initiated at buy", "raises rating"], 1),
    "downgrade":  (["downgraded to", "downgrade to sell", "cut to underweight",
                    "initiated at sell", "lowers rating"], 1),
    "guide_up":   (["raises guidance", "raised guidance", "boosts outlook",
                    "guidance above", "raises forecast"], 1),
    "guide_dn":   (["cuts guidance", "lowered guidance", "guidance cut",
                    "withdraws guidance", "cuts outlook"], 1),
    "buyback":    (["share repurchase", "share buyback", "repurchase program",
                    "tender offer"], 1),
    "div_hike":   (["raises dividend", "dividend increase", "special dividend",
                    "hikes dividend"], 1),
    "div_cut":    (["cuts dividend", "suspends dividend", "slashes dividend",
                    "omits dividend"], 1),
    "contract":   (["awarded contract", "wins contract", "defense contract",
                    "selected as", "purchase order"], 1),
    "index_add":  (["added to the s&p", "s&p 500 add", "index inclusion",
                    "joins the nasdaq", "russell add"], 1),
    "activist":   (["13d", "activist investor", "schedule 13d", "stake in"], 1),
    "resign":     (["ceo resigns", "cfo resigns", "steps down", "terminated as",
                    "leaves as ceo"], 1),
    "halt":       (["trading halt", "halted for news", "circuit breaker"], 1),
    "bankrupt":   (["chapter 11", "bankruptcy", "going concern", "defaults on"], 1),
    "geo":        (["tariff", "sanction", "export ban", "trade war"], 2),
    "rate":       (["rate hike", "rate cut", "fomc", "fed holds"], 2),
    "earn_soon":  (["earnings", "reports q1", "reports q2", "reports q3",
                    "reports q4", "quarterly results"], 1),
}


def _lookup_text_hits(blob: str) -> list:
    """Catalyst ids whose phrases hit `blob` (already lowercased)."""
    if not blob:
        return []
    out = []
    for cid, (words, need) in _LOOKUP_NEWS_BUCKETS.items():
        hits = sum(1 for w in words if w in blob)
        if hits >= need:
            out.append(cid)
    if "fda_fail" in out and "fda" in out:
        out = [c for c in out if c != "fda"]
    if "downgrade" in out and "upgrade" in out:
        out = [c for c in out if c != "upgrade"]
    if "guide_dn" in out and "guide_up" in out:
        out = [c for c in out if c != "guide_up"]
    if "div_cut" in out and "div_hike" in out:
        out = [c for c in out if c != "div_hike"]
    if "miss" in out and "earn_up" in out:
        out = [c for c in out if c != "earn_up"]
    return out


def _yf_news_blob(ticker_obj, n=40) -> str:
    parts = []
    try:
        news = ticker_obj.news or []
    except Exception:
        news = []
    for item in news[:n]:
        content = item.get("content", item) if isinstance(item, dict) else {}
        if not isinstance(content, dict):
            content = {}
        title = content.get("title") or item.get("title") or ""
        summary = content.get("summary") or item.get("summary") or ""
        parts.append(f"{title} {summary}")
    return " ".join(parts).lower()


def _lookup_dump_keys(ticker: str) -> list:
    """Tape + fundamental flags for one name, including Lookup extras."""
    keys = []
    try:
        mapping = dump_catalyst_map() or {}
        keys.extend(list((mapping.get(ticker) or {}).get("keys") or []))
    except Exception:
        pass
    try:
        fund = dump_fundamentals(ticker) or {}
    except Exception:
        fund = {}
    gc = fund.get("GoldenCross")
    if gc is not None and float(gc) > 0:
        keys.append("golden")
    dtc = fund.get("DaysToCover")
    if dtc is not None and float(dtc) >= 7:
        keys.append("dtc")
    try:
        ohlc = dump_ohlcv(ticker)
    except Exception:
        ohlc = pd.DataFrame()
    if ohlc is not None and not ohlc.empty and len(ohlc) >= 22:
        cl = ohlc["Close"].astype(float)
        op = ohlc["Open"].astype(float) if "Open" in ohlc.columns else cl
        with np.errstate(invalid="ignore", divide="ignore"):
            if len(cl) >= 2 and float(cl.iloc[-2]) > 0:
                gap = float(op.iloc[-1]) / float(cl.iloc[-2]) - 1.0
                if gap <= -0.03 and "gap_down" not in keys:
                    keys.append("gap_down")
            delta = cl.diff()
            gain = delta.clip(lower=0)
            loss = (-delta.clip(upper=0))
            ag = gain.rolling(14).mean()
            al = loss.rolling(14).mean()
            rs = ag / al.replace(0, np.nan)
            rsi = 100 - (100 / (1 + rs))
            last_rsi = float(rsi.iloc[-1]) if np.isfinite(rsi.iloc[-1]) else None
            if last_rsi is not None and last_rsi <= 30:
                keys.append("oversold")
            elif last_rsi is not None and last_rsi >= 75:
                keys.append("stretched")
            if len(cl) >= 200:
                ma50 = float(cl.tail(50).mean())
                ma200 = float(cl.tail(200).mean())
                prev50 = float(cl.iloc[-51:-1].mean()) if len(cl) >= 51 else ma50
                prev200 = float(cl.iloc[-201:-1].mean()) if len(cl) >= 201 else ma200
                if ma50 > ma200 and prev50 <= prev200:
                    keys.append("golden")
                elif ma50 < ma200 and prev50 >= prev200:
                    keys.append("death_x")
    try:
        rec = (_dump_records_cache() or {}).get(ticker) or {}
        blob_bits = []
        for k, v in rec.items():
            lk = str(k).lower()
            if any(p in lk for p in ("headline", "news", "catalyst", "event", "note")):
                if isinstance(v, str) and len(v) > 8:
                    blob_bits.append(v)
        rec_hits = _lookup_text_hits(" ".join(blob_bits).lower())
        keys.extend(rec_hits)
    except Exception:
        pass
    # unique, keep order
    seen, out = set(), []
    for k in keys:
        if k not in seen:
            seen.add(k)
            out.append(k)
    return out


def _lookup_live_keys(ticker: str, sector: str) -> tuple:
    """Yahoo news, calendar, analyst actions, insiders, targets."""
    keys, evidence = [], []
    os.environ.setdefault("YF_DISABLE_CURL_CFFI", "1")
    if _yahoo_cooling():
        return keys, evidence
    try:
        import yfinance as yf
        tobj = _yf_call(lambda s=ticker: yf.Ticker(s))
    except Exception:
        return keys, evidence

    blob = _yf_news_blob(tobj, 40)
    for cid in _lookup_text_hits(blob):
        keys.append(cid)
        evidence.append(f"{LOOKUP_CATALYST_METRICS.get(cid, {}).get('label', cid)} — Yahoo headline")

    try:
        news_d = news_catalyst_detail([ticker], {ticker: sector}) or {}
        for ctype in (news_d.get(ticker) or {}).get("on") or []:
            cid = LOOKUP_NEWS_MAP.get(ctype)
            if cid:
                keys.append(cid)
    except Exception:
        pass

    info = {}
    try:
        info = tobj.info or {}
    except Exception:
        info = {}

    try:
        px = float(info.get("currentPrice") or info.get("regularMarketPrice")
                   or info.get("previousClose") or 0)
        am = float(info.get("targetMeanPrice") or 0)
        if px > 0 and am > 0:
            upside = (am - px) / px
            if upside >= 0.15:
                keys.append("target_up")
                evidence.append(f"TARGET ↑ — consensus {upside:.0%} above last")
            elif upside <= -0.05:
                keys.append("target_dn")
                evidence.append(f"TARGET ↓ — trading {abs(upside):.0%} above target")
    except Exception:
        pass

    try:
        cal = tobj.calendar
        ed = None
        if isinstance(cal, dict):
            ed = cal.get("Earnings Date") or cal.get("earningsDate")
            if isinstance(ed, (list, tuple)):
                ed = ed[0] if ed else None
        elif isinstance(cal, pd.DataFrame) and not cal.empty:
            for lbl in ("Earnings Date", "earningsDate"):
                if lbl in cal.index:
                    ed = cal.loc[lbl].iloc[0]
                    break
        d = _coerce_earn_date(ed)
        if d is not None:
            days = (d - _ny_calendar_date()).days
            if -1 <= days <= 7:
                keys.append("earn_soon")
                evidence.append(f"EARNINGS — {days}d to print")
            if -1 <= days <= 3:
                keys.append("bimodal")
    except Exception:
        pass

    try:
        rec = getattr(tobj, "upgrades_downgrades", None)
        if rec is None:
            rec = getattr(tobj, "recommendations", None)
        if rec is not None and hasattr(rec, "empty") and not rec.empty:
            df = rec.copy()
            if not isinstance(df.index, pd.RangeIndex):
                df = df.reset_index()
            date_col = None
            for c in df.columns:
                if str(c).lower() in ("date", "gradingdate", "epochgrade"):
                    date_col = c
                    break
            if date_col is not None:
                df[date_col] = pd.to_datetime(df[date_col], errors="coerce", utc=True)
                cutoff = pd.Timestamp.now(tz="UTC") - pd.Timedelta(days=45)
                df = df[df[date_col] >= cutoff]
            act_col = None
            for c in df.columns:
                if str(c).lower() in ("action", "toGrade", "tograde", "grade"):
                    act_col = c
                    break
            blob_r = " ".join(str(v).lower() for v in df[act_col].tolist()[:20]) if act_col else ""
            blob_r += " " + " ".join(df.astype(str).head(20).fillna("").values.flatten().tolist()).lower()
            if any(w in blob_r for w in ("upgrade", "upgraded", "overweight", "outperform", "buy")):
                keys.append("upgrade")
                evidence.append("UPGRADE — analyst action in last 45d")
            if any(w in blob_r for w in ("downgrade", "downgraded", "underweight", "underperform", "sell")):
                keys.append("downgrade")
                evidence.append("DOWNGRADE — analyst action in last 45d")
    except Exception:
        pass

    try:
        ins = getattr(tobj, "insider_transactions", None)
        if ins is not None and len(ins) > 0:
            ins = ins.copy()
            date_col = None
            for c in ["Start Date", "startDate", "Date"]:
                if c in ins.columns:
                    date_col = c
                    break
            if date_col is not None:
                ins[date_col] = pd.to_datetime(ins[date_col], errors="coerce")
                ins = ins[ins[date_col] >= (pd.Timestamp.now() - pd.Timedelta(days=90))]
            text_col = "Text" if "Text" in ins.columns else None
            val_col = "Value" if "Value" in ins.columns else None
            net = 0.0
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
                    net += abs(val)
                elif is_sell:
                    net -= abs(val)
            if net >= 100_000:
                keys.append("insider_buy")
                evidence.append(f"INSIDER BUY — net ${net:,.0f} / 90d")
            elif net <= -1_000_000:
                keys.append("insider_sell")
                evidence.append(f"INSIDER SELL — net ${net:,.0f} / 90d")
    except Exception:
        pass

    seen, out = set(), []
    for k in keys:
        if k not in seen:
            seen.add(k)
            out.append(k)
    return out, evidence


def lookup_catalysts(ticker: str, sector: str | None = None) -> dict:
    """Deep catalyst search for Stock Lookup: dump + live Yahoo layers."""
    tk = str(ticker or "").strip().upper()
    empty = assemble_catalysts(metrics=LOOKUP_CATALYST_METRICS,
                               news_map=LOOKUP_NEWS_MAP)
    if not tk:
        return empty
    sec = str(sector or "").strip()
    if not sec:
        try:
            sec = str((dump_fundamentals(tk) or {}).get("Sector") or "")
        except Exception:
            sec = ""
    dump_keys = _lookup_dump_keys(tk)
    live_keys, evidence = _lookup_live_keys(tk, sec)
    keys = []
    seen = set()
    for k in dump_keys + live_keys:
        if k not in seen:
            seen.add(k)
            keys.append(k)
    pack = assemble_catalysts(keys, metrics=LOOKUP_CATALYST_METRICS,
                              news_map=LOOKUP_NEWS_MAP)
    pack["evidence"] = evidence
    pack["deep"] = True
    return pack


_NEWS_POS = (
    "beat", "beats", "surge", "soars", "rallies", "jumps", "record",
    "upgrade", "upgraded", "raises", "raised", "boosts", "outperform",
    "buy rating", "overweight", "contract", "award", "awarded",
    "partnership", "approval", "approved", "cleared", "buyback",
    "repurchase", "acquisition", "acquire", "merger", "takeover",
    "breakthrough", "expands", "wins", "won", "guidance raised",
    "raises guidance", "exceeded", "top-line", "profit surge",
    "positive results", "positive data", "fda approved", "milestone",
    "selected", "chosen", "patent", "blowout", "beat estimates",
    "initiates buy", "price target raised", "strong buy",
)
_NEWS_NEG = (
    "miss", "misses", "missed", "plunge", "plunges", "tumbles", "slides",
    "slumps", "crash", "downgrade", "downgraded", "cuts", "cut to",
    "underperform", "sell rating", "underweight", "offering", "dilution",
    "lawsuit", "sued", "investigation", "recall", "halts", "halted",
    "delay", "delayed", "bankruptcy", "warning", "resigns", "steps down",
    "rejected", "fda rejection", "clinical hold", "adverse", "fraud",
    "subpoena", "default", "going concern", "lowered guidance",
    "cuts guidance", "missed estimates", "profit warning", "layoffs",
    "probe", "restatement", "short seller", "downgrade to",
)


def _news_tone(text: str) -> tuple:
    """Return ('up'|'down'|'mixed'|'neutral', pos_hits, neg_hits)."""
    blob = (text or "").lower()
    pos = sum(1 for w in _NEWS_POS if w in blob)
    neg = sum(1 for w in _NEWS_NEG if w in blob)
    if pos > neg:
        return "up", pos, neg
    if neg > pos:
        return "down", pos, neg
    if pos and pos == neg:
        return "mixed", pos, neg
    return "neutral", pos, neg


def _norm_headline(title: str) -> str:
    t = re.sub(r"\s+", " ", str(title or "").strip().lower())
    t = re.sub(r"[^a-z0-9 $%]+", "", t)
    return t[:160]


def _rss_items(url: str, source: str, timeout: int = 8) -> list:
    import xml.etree.ElementTree as ET
    import html as _html
    out = []
    try:
        r = requests.get(
            url, timeout=timeout, allow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0 MoneyMaker/2.43",
                     "Accept": "application/rss+xml, application/xml, text/xml"},
        )
        r.raise_for_status()
        root = ET.fromstring(r.content)
    except Exception as e:
        _log_exc(f"lookup_news_rss:{source}", e)
        return out
    for node in root.iter():
        tag = node.tag.lower().rsplit("}", 1)[-1]
        if tag not in ("item", "entry"):
            continue
        rec = {}
        for child in list(node):
            ctag = child.tag.lower().rsplit("}", 1)[-1]
            rec[ctag] = (child.text or "") if child.text else rec.get(ctag, "")
            if ctag == "link" and not rec.get("href"):
                rec["href"] = child.attrib.get("href") or rec.get("link") or ""
            if ctag == "source" and child.text:
                rec["rss_source"] = child.text
        title = _html.unescape(rec.get("title") or "").strip()
        if not title:
            continue
        link = (rec.get("href") or rec.get("link") or rec.get("id") or "").strip()
        summary = _html.unescape(re.sub("<[^>]+>", " ", rec.get("description")
                                        or rec.get("summary") or "")).strip()
        published = rec.get("pubdate") or rec.get("published") or rec.get("updated") or ""
        out.append({
            "title": title, "url": link, "summary": summary[:280],
            "source": rec.get("rss_source") or source, "published": published,
        })
    return out


def _yf_news_items(ticker: str) -> list:
    out = []
    if _yahoo_cooling():
        return out
    os.environ.setdefault("YF_DISABLE_CURL_CFFI", "1")
    try:
        import yfinance as yf
        arts = _yf_call(lambda s=ticker: yf.Ticker(s).news) or []
    except Exception as e:
        _log_exc("lookup_news_yf", e)
        return out
    for item in arts[:40]:
        if not isinstance(item, dict):
            continue
        content = item.get("content") if isinstance(item.get("content"), dict) else item
        title = (content.get("title") or item.get("title") or "").strip()
        if not title:
            continue
        url = ""
        for key in ("canonicalUrl", "clickThroughUrl", "link"):
            val = content.get(key) or item.get(key)
            if isinstance(val, dict):
                url = val.get("url") or ""
            elif isinstance(val, str):
                url = val
            if url:
                break
        provider = ""
        prov = content.get("provider") or item.get("publisher") or {}
        if isinstance(prov, dict):
            provider = prov.get("displayName") or prov.get("name") or ""
        else:
            provider = str(prov or "")
        published = (content.get("pubDate") or content.get("displayTime")
                     or item.get("providerPublishTime") or "")
        if isinstance(published, (int, float)):
            try:
                published = datetime.fromtimestamp(published, tz=timezone.utc).isoformat()
            except Exception:
                published = str(published)
        summary = (content.get("summary") or content.get("description") or "")[:280]
        out.append({
            "title": title, "url": url, "summary": summary,
            "source": provider or "Yahoo", "published": str(published or ""),
        })
    return out


def fetch_lookup_news(ticker: str, name: str = "") -> list:
    """Web headlines for Stock Lookup: Yahoo news + Yahoo RSS + Google News RSS.

    Each item is marked up / down / mixed / neutral from headline tone.
    """
    from urllib.parse import quote_plus
    tk = str(ticker or "").strip().upper()
    if not tk:
        return []
    name = str(name or "").strip()
    q = f'{tk} stock' if not name else f'"{tk}" OR "{name}" stock'
    urls = [
        ("Yahoo RSS",
         f"https://feeds.finance.yahoo.com/rss/2.0/headline?s={quote_plus(tk)}"
         f"&region=US&lang=en-US"),
        ("Google News",
         f"https://news.google.com/rss/search?q={quote_plus(q)}"
         f"&hl=en-US&gl=US&ceid=US:en"),
    ]
    raw = list(_yf_news_items(tk))
    for src, url in urls:
        raw.extend(_rss_items(url, src))
    seen, items = set(), []
    tkl = tk.lower()
    namel = name.lower() if len(name) >= 4 else ""
    for art in raw:
        title = str(art.get("title") or "").strip()
        key = _norm_headline(title)
        if not key or key in seen:
            continue
        src = str(art.get("source") or "")
        blob = f"{title} {art.get('summary') or ''}"
        about = (tkl in blob.lower() or f"${tkl}" in blob.lower()
                 or (namel and namel in blob.lower())
                 or "yahoo" in src.lower())
        if not about:
            continue
        seen.add(key)
        side, pos, neg = _news_tone(blob)
        items.append({
            "title": title,
            "url": str(art.get("url") or ""),
            "summary": str(art.get("summary") or ""),
            "source": str(art.get("source") or "Web"),
            "published": str(art.get("published") or ""),
            "side": side,
            "pos": int(pos),
            "neg": int(neg),
        })
    def _pub_key(a):
        ts = pd.to_datetime(a.get("published"), errors="coerce", utc=True)
        if pd.isna(ts):
            return pd.Timestamp("1970-01-01", tz="UTC")
        return ts
    items.sort(key=_pub_key, reverse=True)
    return items[:48]


def dump_catalyst_map() -> dict:
    """Signed dump catalysts for every ticker. Cached on panel mtime."""
    panel, tickers, sectors, mdv, dts = load_dump_panel()
    try:
        mt = float(_dump_mtime() or 0.0)
    except Exception:
        mt = 0.0
    hit = _PANEL_CACHE.get("cat_map")
    if hit and hit[0] == mt and isinstance(hit[1], dict):
        return hit[1]
    C = panel["c"]
    T, N = C.shape
    empty = {str(t).upper(): {"tags": "", "n": 0, "score": 0.0} for t in tickers}
    if T < 64 or N == 0:
        # Do not cache an empty map — a thin/partial dump should retry
        # once the full panel is on disk.
        return empty
    funds = dump_fundamentals_all()
    V = np.nan_to_num(panel["v"])
    px = C[-1]
    with np.errstate(invalid="ignore", divide="ignore"):
        mom63 = C[-6] / C[-64] - 1.0
        rvol = V[-5:].mean(0) / np.where(V[-63:].mean(0) == 0, np.nan, V[-63:].mean(0))
        brk = px >= np.nanmax(panel["h"][-63:-1], 0) * 0.999
        wash = px <= np.nanmin(panel["l"][-63:-1], 0) * 1.001
        ret1d = C[-1] / C[-2] - 1.0
        selloff = (rvol >= 2.5) & (ret1d <= -0.04)
        gap_up = (panel["o"][-1] / C[-2] - 1.0) >= 0.03
    short = funds.get("ShortPctFloat")
    if short is None or len(np.asarray(short)) != N:
        short = np.full(N, np.nan)
    squeeze = (np.nan_to_num(short) >= 0.15) & (np.nan_to_num(mom63) > 0)
    eg = funds.get("EarningsGrowth")
    if eg is None or len(np.asarray(eg)) != N:
        eg = np.full(N, np.nan)
    earn = np.isfinite(eg) & (eg >= 0.25)
    flags = {
        "washout": wash, "earn_up": earn, "breakout": brk,
        "selloff": selloff, "gap_up": gap_up, "squeeze": squeeze,
    }
    out = {}
    for k, t in enumerate(tickers):
        keys = [cid for cid, arr in flags.items() if bool(arr[k])]
        pack = assemble_catalysts(keys)
        out[str(t).upper()] = {
            "tags": pack["text"], "n": len(keys), "score": pack["score"],
            "keys": keys, "up": pack["up"], "down": pack["down"],
        }
    _PANEL_CACHE["cat_map"] = (mt, out)
    return out


def catalyst_legend_html() -> str:
    """Hoverable catalyst chips for the Scan Hub catalyst boxes."""
    import html as _html

    def chips(side, color, border, bg):
        bits = []
        for cid, meta in CATALYST_METRICS.items():
            if meta.get("side") != side:
                continue
            note = CATALYST_MEANINGS.get(cid) or ""
            val = int(meta.get("value") or 0)
            label = f"{meta.get('icon', '')} {meta.get('label', '')} {val:+d}".strip()
            bits.append(
                f"<span title='{_html.escape(note, quote=True)}' "
                f"style='display:inline-block;cursor:help;font-size:12px;"
                f"font-weight:700;padding:2px 8px;border-radius:6px;"
                f"margin:0 6px 6px 0;background:{bg};border:1px solid {border};"
                f"color:{color}'>{_html.escape(label)}</span>")
        return "".join(bits)

    try:
        import streamlit as _st
        _light = str(_st.session_state.get("mw_look") or "") == "Fortune"
    except Exception:
        _light = False
    if _light:
        up = chips("up", "#1F7A45", "#2E7D4F", "#E5F6EC")
        down = chips("down", "#9E1B2F", "#9E1B2F", "#F8E8EA")
        note = "#5C5346"
    else:
        up = chips("up", "#3fbf7f", "#1e6b35", "#0d2215")
        down = chips("down", "#9E1B2F", "#6E1220", "#220d0d")
        note = "#9aa8bd"
    return (
        "<div style='margin:6px 0 2px'>"
        f"<span style='color:{'#1F7A45' if _light else '#3fbf7f'};font-weight:800;font-size:11px;"
        "letter-spacing:.6px;margin-right:8px'>▲ UP</span>"
        f"{up}</div>"
        "<div style='margin:2px 0 0'>"
        "<span style='color:#9E1B2F;font-weight:800;font-size:11px;"
        "letter-spacing:.6px;margin-right:8px'>▼ DOWN</span>"
        f"{down}</div>"
        f"<div style='color:{note};font-size:11px;margin-top:2px'>"
        "Hover an icon for what it means.</div>"
    )


def apply_catalyst_rank(df, enabled: bool, ticker_col: str = "Ticker"):
    """Tag lists with signed dump+news catalysts and rank by net score."""
    if not enabled or df is None or not isinstance(df, pd.DataFrame) or df.empty:
        return df
    if ticker_col not in df.columns:
        return df
    try:
        mapping = dump_catalyst_map()
    except Exception:
        mapping = {}
    tks = [str(t).strip().upper() for t in df[ticker_col]]
    secs = {}
    if "Sector" in df.columns:
        secs = {str(t).strip().upper(): str(s or "")
                for t, s in zip(df[ticker_col], df["Sector"])}
    try:
        news = news_catalyst_detail(tks, secs)
    except Exception:
        news = {}
    ups, downs, scores = [], [], []
    for tk in tks:
        pack = assemble_catalysts(
            (mapping.get(tk) or {}).get("keys"), news.get(tk))
        ups.append(pack["up"])
        downs.append(pack["down"])
        scores.append(pack["score"])
    out = df.copy()
    if "Catalysts" in out.columns:
        out = out.drop(columns=["Catalysts"])
    out[CAT_UP_COL] = ups
    out[CAT_DOWN_COL] = downs
    out["_cat_n"] = scores
    out["_ord"] = np.arange(len(out))
    out = out.sort_values(["_cat_n", "_ord"], ascending=[False, True])
    out = out.drop(columns=["_cat_n", "_ord"]).reset_index(drop=True)
    return stamp_rank(out)


def stamp_rank(df, col: str = "#"):
    """Number the current row order 1…n so the list can be sorted by rank."""
    if df is None or not isinstance(df, pd.DataFrame) or df.empty:
        return df
    out = df.copy()
    if col in out.columns:
        out = out.drop(columns=[col])
    out.insert(0, col, np.arange(1, len(out) + 1))
    return out


# Keyword hits catch replaceable services when Yahoo files the company under
# a broader industry. Staffing, consulting, ad agencies, and labor-heavy IT
# services are handled in service_replaced_by_ai.
_AI_VENDOR_RE = re.compile(
    r"\b(?:software (?:company|platform|products?)|saas\b|"
    r"develops (?:and (?:markets|sells) )?software|"
    r"artificial intelligence[- ]powered|"
    r"\bai-powered\b|"
    r"provides artificial intelligence|"
    r"artificial intelligence (?:software|platform|solutions|models?)|"
    r"digital infrastructure|"
    r"provides (?:a |an )?(?:software|platform|saas))\b",
    re.I,
)
_AI_SERVICE_RE = re.compile(
    r"(?:"
    r"\bbusiness process outsourc|"
    r"\b(?:bpo|kpo|rpo)\b|"
    r"\bcall cent(?:er|re)s? (?:services|outsourcing|operations)\b|"
    r"\boperates call cent(?:er|re)s?\b|"
    r"\bcontact cent(?:er|re) (?:services|outsourcing|operations)\b|"
    r"\bcustomer (?:support|service|care) outsourc|"
    r"\btelemarket|\bteleservices\b|"
    r"\b(?:translation|transcription|language|interpreting) services\b|"
    r"\bdata entry\b|\bdata processing services\b|"
    r"\bbookkeeping\b|\btax preparation\b|\baccounting outsourc|"
    r"\bpayroll (?:processing|services)\b|"
    r"\bstaff augmentation\b|\btemporary staffing\b|"
    r"\brecruitment process outsourc|\bemployment services\b|"
    r"\bcontent (?:writing|creation) services\b|\bcopywriting\b|"
    r"\bsearch engine optimization\b|\bseo services\b|"
    r"\b(?:digital marketing|creative|advertising) agency\b|"
    r"\bit outsourc|\bsoftware testing services\b|"
    r"\bquality assurance outsourc|"
    r"\bhelp ?desk (?:services|outsourcing)\b|"
    r"\bvirtual assistant services\b|"
    r"\blegal process outsourc|\bdocument review services\b|"
    r"\be-discovery services\b|"
    r"\bmedical (?:transcription|coding services|billing services)\b|"
    r"\btravel agenc(?:y|ies)\b|"
    r"\btutoring services\b|\btest preparation\b|"
    r"\bmarket research (?:services|firm|company)\b|"
    r"\bgraphic design services\b|"
    r"\boutsourc(?:ed|ing) (?:services|solutions)\b"
    r")",
    re.I,
)
SAFE_FROM_AI_HELP = (
    "Hide companies whose business is a service AI is replacing: "
    "IT outsourcing and consulting, call centers and BPO, staffing, "
    "advertising agencies, bookkeeping and tax preparation, translation, "
    "content and SEO shops, tutoring, and travel agencies. "
    "Software vendors and physical businesses stay on the list."
)
_AI_REPLACED_CACHE = {}


def _sells_software(industry: str, blob: str) -> bool:
    """Product companies that sell the tool, not the labor AI replaces."""
    ind = (industry or "").strip().lower()
    if ind.startswith("software"):
        return True
    if ind in {
        "internet content & information",
        "computer hardware",
        "semiconductors",
        "semiconductor equipment & materials",
        "scientific & technical instruments",
    }:
        return True
    return bool(_AI_VENDOR_RE.search(blob or ""))


_IT_LABOR_RE = re.compile(
    r"\b(?:outsourc|consulting|professional services|systems integration|"
    r"application development|managed services|staff augmentation|"
    r"business process|it services)\b",
    re.I,
)
_EDU_LABOR_RE = re.compile(
    r"\b(?:test preparation|tutoring|language training)\b",
    re.I,
)
_AGENCY_KEEP_RE = re.compile(
    r"\b(?:out-of-home|billboard|advertising platform)\b",
    re.I,
)


def service_replaced_by_ai(sector: str = "", industry: str = "",
                           summary: str = "", name: str = "") -> bool:
    """True when the company sells a service AI is replacing.

    `sector` is accepted so callers can pass the dump row straight through.
    The decision uses industry plus the opening of the business summary.
    A call center or side segment mentioned later does not count.
    """
    del sector
    ind = (industry or "").strip().lower()
    text = summary or ""
    # Opening clause is the business. Later sentences list side segments.
    lead = f"{name or ''} {text[:500]}"
    primary = f"{name or ''} {text[:200]}"
    if _sells_software(ind, lead) or _AI_VENDOR_RE.search(lead):
        return False
    if ind in ("staffing & employment services", "consulting services"):
        return True
    if ind == "advertising agencies":
        return not bool(_AGENCY_KEEP_RE.search(lead))
    if ind == "information technology services":
        return bool(_IT_LABOR_RE.search(lead))
    if ind == "education & training services":
        return bool(_EDU_LABOR_RE.search(lead))
    return bool(_AI_SERVICE_RE.search(primary))


def ai_service_index_ready() -> bool:
    """True once company descriptions are loaded from the nightly dump."""
    try:
        return bool(_keyword_corpus())
    except Exception:
        return False


def ai_replaced_service_tickers() -> set:
    """Tickers whose offered service is one AI is replacing."""
    try:
        rows = _keyword_corpus()
    except Exception as _ae:
        _log_exc("ai_replaced_service_tickers", _ae)
        return set()
    mt = _KW_CORPUS.get("mt")
    hit = _AI_REPLACED_CACHE.get("hit")
    if hit and hit[0] == mt:
        return hit[1]
    bad = set()
    for row in rows or []:
        if service_replaced_by_ai(
            row.get("sector") or "",
            row.get("industry") or "",
            row.get("summary") or "",
            row.get("name") or "",
        ):
            tk = str(row.get("ticker") or "").strip().upper()
            if tk:
                bad.add(tk)
    _AI_REPLACED_CACHE["hit"] = (mt, bad)
    return bad


def filter_safe_from_ai(df, enabled: bool = True, ticker_col: str = "Ticker"):
    """Drop names that sell a service AI is replacing. No-op when off."""
    if not enabled or df is None or not isinstance(df, pd.DataFrame) or df.empty:
        return df
    if ticker_col not in df.columns:
        return df
    bad = ai_replaced_service_tickers()
    if not bad:
        return df
    tk = df[ticker_col].astype(str).str.strip().str.upper()
    out = df.loc[~tk.isin(bad)].copy()
    return out.reset_index(drop=True)


# ── 3 Magic Rules (three questions) ──────────────────────────────────
# Same gates as the Hybrid "3 Magic Rules" preset: pricing power, a
# hard-to-copy moat, and not a mountain of debt. Dump-only; cached per
# records mtime. Walk-forward on stock_data.json.gz (2025-08-18 →
# 2026-10-16): fortress/low-D/E was the 21d edge; high D/E lagged.
THATBIZ_PP_MIN = 0.38
THATBIZ_MOAT_MIN = 0.42
THATBIZ_FORT_MIN = 0.48
THATBIZ_MCAP_MIN = 1_000_000_000.0
THATBIZ_F_MIN = 3.0
THATBIZ_HELP = (
    "Keep companies that pass the three questions: can it raise prices "
    "without losing customers (pricing power)? Does it own something "
    "hard to copy (moat)? Does it NOT owe a mountain of debt (fortress)? "
    "Min $1B, owner earnings not negative. Banks/REITs scored as levered. "
    "Same test as the Hybrid 3 Magic Rules preset."
)
_THATBIZ_MOAT_IND = {
    "beverages - non-alcoholic", "beverages - brewers", "beverages - wineries & distilleries",
    "tobacco", "household & personal products", "confectioners", "packaged foods",
    "discount stores", "grocery stores", "credit services",
    "software - infrastructure", "software - application", "software - services",
    "medical devices", "diagnostics & research", "drug manufacturers - general",
    "medical instruments & supplies", "biotechnology",
    "waste management", "railroads", "restaurants",
    "footwear & accessories", "apparel - luxury",
    "internet content & information", "internet retail",
    "semiconductors", "semiconductor equipment & materials",
    "information technology services", "asset management",
    "financial data & stock exchanges", "insurance - property & casualty",
    "utilities - regulated electric", "utilities - regulated water", "utilities - regulated gas",
    "specialty industrial machinery", "building products & equipment",
    "consumer electronics",
}
_THATBIZ_LICENCE_IND = {
    "waste management", "railroads", "credit services",
    "financial data & stock exchanges",
    "utilities - regulated electric", "utilities - regulated water", "utilities - regulated gas",
    "software - infrastructure", "semiconductors",
}
_THATBIZ_COMMODITY_IND = {
    "oil & gas e&p", "oil & gas drilling", "oil & gas midstream", "oil & gas integrated",
    "oil & gas equipment & services", "thermal coal", "coking coal", "uranium",
    "steel", "aluminum", "copper", "other industrial metals & mining",
    "gold", "silver", "other precious metals & mining",
    "airlines", "auto manufacturers", "recreational vehicles",
    "marine shipping", "trucking", "farm & heavy construction machinery",
    "lumber & wood production", "paper & paper products",
    "chemicals", "agricultural inputs",
}
_THATBIZ_LEVERED_IND = {
    "banks - diversified", "banks - regional", "mortgage finance",
    "capital markets", "reit - mortgage", "reit - office", "reit - retail",
    "reit - residential", "reit - industrial", "reit - healthcare facilities",
    "reit - hotel & motel", "reit - specialty", "reit - diversified",
}
_THATBIZ_CACHE = {}


def _thatbiz_num(v) -> float:
    try:
        x = float(v)
        return x if np.isfinite(x) else np.nan
    except (TypeError, ValueError):
        return np.nan


def _thatbiz_clip01(x, lo, hi) -> float:
    if not np.isfinite(x) or hi <= lo:
        return np.nan
    return float(np.clip((x - lo) / (hi - lo), 0.0, 1.0))


def thatbiz_scores(row: dict, analyzer: dict | None = None) -> tuple[float, float, float]:
    """Return (PricingPower, MoatScore, Fortress) in 0–1. NaN if unknown."""
    an = analyzer if isinstance(analyzer, dict) else {}
    gm = _thatbiz_num(row.get("GrossMargin"))
    if not np.isfinite(gm):
        gm = _thatbiz_num(an.get("grossMargins"))
    opm = _thatbiz_num(row.get("operatingMargins", an.get("operatingMargins")))
    pm = _thatbiz_num(row.get("profitMargins", an.get("profitMargins")))
    roic_raw = _thatbiz_num(row.get("ROIC"))
    roic = float(np.clip(roic_raw, -1.0, 0.80)) if np.isfinite(roic_raw) else np.nan
    trend = _thatbiz_num(row.get("ROIC_Trend"))
    oe = _thatbiz_num(row.get("OE_Yield"))
    fsc = _thatbiz_num(row.get("Piotroski"))
    rev = _thatbiz_num(row.get("RevenueGrowth"))
    de = _thatbiz_num(row.get("debtToEquity", an.get("debtToEquity")))
    cr = _thatbiz_num(row.get("currentRatio", an.get("currentRatio")))
    if not np.isfinite(cr):
        cr = _thatbiz_num(an.get("quickRatio"))
    ptb = _thatbiz_num(row.get("priceToBook", an.get("priceToBook")))
    ind = str(row.get("Industry") or an.get("industry") or "").strip().lower()

    gm_s = _thatbiz_clip01(gm, 0.25, 0.65)
    op_s = _thatbiz_clip01(opm, 0.04, 0.30)
    pm_s = _thatbiz_clip01(pm, 0.02, 0.20)
    parts = [x for x in (gm_s, op_s, pm_s) if np.isfinite(x)]
    pp = float(np.mean(parts)) if parts else np.nan
    if np.isfinite(rev) and rev < -0.08 and np.isfinite(pp):
        pp *= 0.55
    if ind in _THATBIZ_MOAT_IND and np.isfinite(pp):
        pp = min(1.0, pp + 0.08)
    if ind in _THATBIZ_COMMODITY_IND and np.isfinite(pp):
        pp *= 0.70
    if np.isfinite(roic) and roic >= 0.20 and ind in _THATBIZ_MOAT_IND and np.isfinite(pp):
        pp = max(pp, 0.55)

    ro_s = _thatbiz_clip01(roic, 0.08, 0.22)
    tr_s = _thatbiz_clip01(trend, -0.04, 0.06)
    moat = np.nan
    if np.isfinite(ro_s) or np.isfinite(tr_s):
        moat = 0.75 * (ro_s if np.isfinite(ro_s) else 0.0) + 0.25 * (
            tr_s if np.isfinite(tr_s) else 0.5)
    if ind in _THATBIZ_MOAT_IND and np.isfinite(moat):
        moat = min(1.0, moat + 0.12)
    if ind in _THATBIZ_LICENCE_IND and np.isfinite(moat):
        moat = min(1.0, moat + 0.10)
    if ind in _THATBIZ_COMMODITY_IND and np.isfinite(moat):
        moat *= 0.65

    de_use = de
    if (np.isfinite(de) and de > 150 and np.isfinite(roic) and roic > 0.18
            and ((np.isfinite(ptb) and ptb > 10) or (np.isfinite(gm) and gm > 0.45))):
        de_use = min(de, 90.0)
    if ind in _THATBIZ_LEVERED_IND and np.isfinite(de_use):
        de_use = max(de_use, 180.0)
    de_s = (1.0 - _thatbiz_clip01(de_use, 25.0, 180.0)) if np.isfinite(de_use) else np.nan
    cr_s = _thatbiz_clip01(cr, 0.80, 1.60)
    if (not np.isfinite(de_s) and np.isfinite(cr) and cr >= 1.0
            and (not np.isfinite(oe) or oe >= 0)):
        de_s = 0.55
    if np.isfinite(de_s) and np.isfinite(cr_s):
        fort = 0.70 * de_s + 0.30 * cr_s
    elif np.isfinite(de_s):
        fort = de_s
    elif np.isfinite(cr_s):
        fort = cr_s
    else:
        fort = np.nan
    if np.isfinite(oe) and oe < 0 and np.isfinite(fort):
        fort *= 0.72
    if np.isfinite(fsc) and fsc <= 2 and np.isfinite(fort):
        fort *= 0.80
    return (
        float(pp) if np.isfinite(pp) else np.nan,
        float(moat) if np.isfinite(moat) else np.nan,
        float(fort) if np.isfinite(fort) else np.nan,
    )


def thatbiz_passes(rec: dict) -> bool:
    """True when the dump row clears the three-question gates."""
    if not isinstance(rec, dict):
        return False
    an = rec.get("_analyzer") if isinstance(rec.get("_analyzer"), dict) else {}
    pp, moat, fort = thatbiz_scores(rec, an)
    mcap = _thatbiz_num(rec.get("MarketCap", an.get("marketCap")))
    oe = _thatbiz_num(rec.get("OE_Yield"))
    fsc = _thatbiz_num(rec.get("Piotroski"))
    if not (np.isfinite(pp) and pp >= THATBIZ_PP_MIN):
        return False
    if not (np.isfinite(moat) and moat >= THATBIZ_MOAT_MIN):
        return False
    if not (np.isfinite(fort) and fort >= THATBIZ_FORT_MIN):
        return False
    if not (np.isfinite(mcap) and mcap >= THATBIZ_MCAP_MIN):
        return False
    if np.isfinite(oe) and oe < 0:
        return False
    if np.isfinite(fsc) and fsc < THATBIZ_F_MIN:
        return False
    return True


def thatbiz_pass_tickers() -> set:
    """Tickers that pass the three questions on the current dump."""
    recs = _dump_records_cache()
    mt = _RECORDS_CACHE.get("mt")
    hit = _THATBIZ_CACHE.get("hit")
    if hit and hit[0] == mt:
        return hit[1]
    good = set()
    for tk, rec in (recs or {}).items():
        if thatbiz_passes(rec):
            good.add(str(tk).upper())
    _THATBIZ_CACHE["hit"] = (mt, good)
    return good


# ── Shortages (one keep-filter for scarce markets) ───────────────────
# One switch. A name stays only when the nightly dump's industry and the
# opening of the business summary put it in one of these scarce markets.
SHORTAGE_COL = "Shortage"
SHORTAGE_HELP = (
    "Keep companies in a scarce market. Grid equipment: step-up transformer "
    "demand rose 274% from 2019 to 2025, and large-unit waits run to years. "
    "Gas turbines: data-center power use has tripled, and makers are booked "
    "into 2028–2030. Memory and storage: AI data centers are absorbing DRAM, "
    "HBM, and drive supply, with new capacity not expected until 2029 or 2030. "
    "Construction trades: homes, infrastructure, and data centers draw on the "
    "same workers, with a gap near 250,000. Housing: construction has trailed "
    "demand for years. Home and elder care: home care aides are the largest "
    "US occupation. Clinical care: more than 30% of active physicians are 60 "
    "or older, and about 137 million Americans live in mental-health shortage "
    "areas. Child care: prices have been rising more than twice as fast as "
    "inflation. Read from the nightly dump."
)
_SHORTAGE_CACHE = {}
_SHORTAGE_SKIP_QT = {"etf", "mutualfund", "index", "cryptocurrency"}
_GRID_INDS = {
    "electrical equipment & parts",
    "specialty industrial machinery",
}
_GRID_RE = re.compile(
    r"\b(?:power transformers?|electrical transformers?|dry[- ]type transformers?|"
    r"distribution transformers?|step-up transformers?|"
    r"switchgear|switchboards|busway|substations?|"
    r"electrical distribution equipment|"
    r"utility solutions|utility electrical|"
    r"electrical (?:americas|global|solutions)|"
    r"grid solutions|critical digital infrastructure|"
    r"underground networks)\b",
    re.I,
)
_TURB_RE = re.compile(
    r"\b(?:industrial gas turbines?|"
    r"gas, nuclear, hydro, and steam)\b",
    re.I,
)
_MEM_RE = re.compile(
    r"\b(?:dram\b|nand\b|high[- ]bandwidth memory|\bhbm\b|"
    r"memory and storage|memory products|"
    r"memory (?:chips|semiconductors|devices|modules)|"
    r"flash memory|solid[- ]state (?:drives|disks|storage)|"
    r"hard[- ]disk drives|\bhdd\b|"
    r"data storage (?:devices|systems|drives|solutions)|"
    r"nand flash)\b",
    re.I,
)
_MEM_EQUIP = re.compile(
    r"\b(?:semiconductor equipment|lithography|"
    r"wafer fabrication equipment|deposition equipment|etch systems)\b",
    re.I,
)
_MEM_INDS = {
    "semiconductors",
    "computer hardware",
    "electronic components",
    "consumer electronics",
}
_TRADE_INDS = {"engineering & construction"}
_TRADE_RE = re.compile(
    r"\b(?:specialty contract(?:or|ing)|electrical contractor|"
    r"mechanical contractor|electrical construction|"
    r"mechanical construction|mechanical and electrical|"
    r"electrical and mechanical|"
    r"utility contractor|infrastructure construction|"
    r"infrastructure services|construction services|"
    r"construction and maintenance|"
    r"installation and maintenance|"
    r"installation, maintenance|"
    r"procurement, construction|"
    r"engineering, procurement|"
    r"installs integrated electrical|"
    r"fire and life safety)\b",
    re.I,
)
_TRADE_CONSULT = re.compile(
    r"\b(?:management consulting|architectural design|"
    r"professional services firm|staffing agency)\b",
    re.I,
)
_HOME_INDS = {"residential construction"}
_HOME_RE = re.compile(
    r"\b(?:homebuilders?|home builders?|homebuilding|"
    r"single-family|new homes|residential homes|"
    r"residential communities|factory-built homes|"
    r"manufactured homes|modular homes)\b",
    re.I,
)
_CHILD_RE = re.compile(
    r"\b(?:child care|childcare|day ?care|"
    r"early childhood (?:education|care))\b",
    re.I,
)
_ELDER_RE = re.compile(
    r"\b(?:home health|home healthcare|in-home (?:care|health)|hospice|"
    r"senior living|assisted living|skilled nursing|"
    r"elder care|senior housing|seniors housing|"
    r"housing for aging|seniors and wellness|"
    r"home care|for the elderly)\b",
    re.I,
)
_ELDER_INDS = {
    "medical care facilities",
    "reit - healthcare facilities",
    "medical care",
    "long-term care facilities",
}
_CLIN_RE = re.compile(
    r"\b(?:operates hospitals|acute[- ]care hospitals|hospital operator|"
    r"general acute care|health systems?|"
    r"physician (?:services|groups|practices)|"
    r"healthcare staffing|nurse staffing|locum tenens|"
    r"behavioral health|psychiatric|"
    r"kidney dialysis|\bdialysis\b|"
    r"rehabilitation hospitals|"
    r"ambulatory surgery|surgical facilities|"
    r"mental health (?:services|treatment|facilities|clinics)|"
    r"subspecialty care)\b",
    re.I,
)
_CLIN_SKIP = re.compile(
    r"\b(?:housekeeping|laundry|linen|dietary service|equipment leasing)\b",
    re.I,
)
_CLIN_INDS = {"medical care facilities"}
_STAFF_INDS = {"staffing & employment services"}
_NOT_CARE_INDS = {
    "drug manufacturers - general",
    "drug manufacturers - specialty & generic",
    "biotechnology",
    "medical devices",
    "medical instruments & supplies",
    "diagnostics & research",
    "health information services",
    "medical distribution",
    "healthcare plans",
    "insurance - life",
    "insurance - diversified",
    "insurance - specialty",
    "insurance - property & casualty",
    "insurance brokers",
    "pharmaceutical retailers",
}


def shortage_category(industry: str = "", summary: str = "", name: str = "",
                      quote_type: str = "") -> str:
    """Bucket name when the company is in a scarce market, else ''."""
    qt = (quote_type or "").strip().lower()
    if qt in _SHORTAGE_SKIP_QT:
        return ""
    if re.search(r"\b(?:etf|exchange[- ]traded fund)\b", name or "", re.I):
        return ""
    ind = (industry or "").strip().lower()
    text = summary or ""
    head = text[:700]
    open_ = text[:320]
    lead = f"{name or ''} {head}"
    if ind in _MEM_INDS and _MEM_RE.search(open_) and not _MEM_EQUIP.search(open_):
        return "Memory & storage"
    if ind in {
        "specialty industrial machinery",
        "farm & heavy construction machinery",
    } and _TURB_RE.search(lead):
        return "Gas turbines"
    if ind in _GRID_INDS and _GRID_RE.search(open_):
        military = re.search(r"\bprimarily for military\b", open_, re.I)
        utility = re.search(
            r"\b(?:utility|grid|substation|data centers?)\b", lead, re.I)
        if not military or utility:
            if not re.search(r"\b(?:machine learning|language model|neural)\b", lead, re.I):
                return "Grid equipment"
    if ind in _HOME_INDS and _HOME_RE.search(open_):
        return "Housing"
    if _CHILD_RE.search(open_) and ind in {
        "personal services", "education & training services",
    }:
        return "Child care"
    if ind in _ELDER_INDS and _ELDER_RE.search(open_) and not _CLIN_SKIP.search(open_):
        return "Home & elder care"
    hospital = bool(re.search(
        r"\b(?:operates hospitals|owns, manages, and operates hospitals|"
        r"operates acute care|general acute care|"
        r"hospital operations|general hospitals)\b", open_, re.I))
    if hospital or (
        ind not in _NOT_CARE_INDS and not _CLIN_SKIP.search(open_) and (
            (ind in _CLIN_INDS and _CLIN_RE.search(open_))
            or (ind in _STAFF_INDS and _CLIN_RE.search(open_))
        )
    ):
        return "Clinical care"
    if (ind in _TRADE_INDS and _TRADE_RE.search(open_)
            and not _TRADE_CONSULT.search(open_)):
        return "Construction trades"
    return ""


def shortage_ticker_map() -> dict:
    """Ticker -> shortage bucket, from the current nightly dump."""
    try:
        rows = _keyword_corpus()
    except Exception as _se:
        _log_exc("shortage_ticker_map", _se)
        return {}
    raw = _dump_records_cache()
    mt = _KW_CORPUS.get("mt")
    hit = _SHORTAGE_CACHE.get("hit")
    if hit and hit[0] == mt:
        return hit[1]
    out = {}
    for row in rows or []:
        tk = str(row.get("ticker") or "").strip().upper()
        if not tk:
            continue
        rec = (raw or {}).get(tk) or {}
        an = rec.get("_analyzer") if isinstance(rec.get("_analyzer"), dict) else {}
        bucket = shortage_category(
            row.get("industry") or "",
            row.get("summary") or "",
            row.get("name") or "",
            str(an.get("quoteType") or ""),
        )
        if bucket:
            out[tk] = bucket
    _SHORTAGE_CACHE["hit"] = (mt, out)
    return out


def shortage_tickers() -> set:
    return set(shortage_ticker_map())


def filter_shortages(df, enabled: bool = True, ticker_col: str = "Ticker"):
    """Keep names in a scarce market and stamp the bucket. No-op when off."""
    if not enabled or df is None or not isinstance(df, pd.DataFrame) or df.empty:
        return df
    if ticker_col not in df.columns:
        return df
    buckets = shortage_ticker_map()
    if not buckets:
        return df
    tk = df[ticker_col].astype(str).str.strip().str.upper()
    out = df.loc[tk.isin(buckets)].copy()
    out[SHORTAGE_COL] = tk.loc[out.index].map(buckets)
    cols = [c for c in out.columns if c != SHORTAGE_COL]
    if "Sector" in cols:
        i = cols.index("Sector") + 1
    elif ticker_col in cols:
        i = cols.index(ticker_col) + 1
    else:
        i = min(1, len(cols))
    cols = cols[:i] + [SHORTAGE_COL] + cols[i:]
    return out[cols].reset_index(drop=True)


def filter_that_business(df, enabled: bool = True, ticker_col: str = "Ticker"):
    """Keep names that pass the 3 Magic Rules. No-op when off."""
    if not enabled or df is None or not isinstance(df, pd.DataFrame) or df.empty:
        return df
    if ticker_col not in df.columns:
        return df
    good = thatbiz_pass_tickers()
    if not good:
        return df
    tk = df[ticker_col].astype(str).str.strip().str.upper()
    out = df.loc[tk.isin(good)].copy()
    return out.reset_index(drop=True)


def dump_fundamentals(ticker: str) -> dict:
    """One stock's nightly-dump fundamentals (NaNs dropped)."""
    panel, tickers, sectors, mdv, dts = load_dump_panel()
    j = _ticker_index(ticker)
    if j is None:
        return {}
    fa = dump_fundamentals_all()
    out = {f: float(fa[f][j]) for f in FUND_FIELDS if np.isfinite(fa[f][j])}
    out["Sector"] = str(sectors[j])
    return out


def dump_ohlcv(ticker: str) -> pd.DataFrame:
    """Full OHLCV history for one stock from the nightly dump."""
    panel, tickers, sectors, mdv, dts = load_dump_panel()
    j = _ticker_index(ticker)
    if j is None:
        return pd.DataFrame()
    df = pd.DataFrame({"Open": panel["o"][:, j], "High": panel["h"][:, j],
                       "Low": panel["l"][:, j], "Close": panel["c"][:, j],
                       "Volume": panel["v"][:, j]}, index=dts)
    return df.dropna(subset=["Close"]).astype(float)


def dump_last_closes(tickers: list) -> dict:
    """Last finite dump close for each ticker. {} if the panel isn't loaded."""
    if not tickers:
        return {}
    try:
        panel, tks, _secs, _mdv, _dts = load_dump_panel()
    except Exception:
        return {}
    imap = {str(t).strip().upper(): i for i, t in enumerate(tks)}
    C = panel["c"]
    out = {}
    for raw in tickers or []:
        t = str(raw).strip().upper()
        j = imap.get(t)
        if j is None:
            continue
        col = C[:, j]
        finite = np.isfinite(col)
        if finite.any():
            out[t] = float(col[np.where(finite)[0][-1]])
    return out


_KW_CORPUS = {}


def _keyword_corpus() -> list:
    """One row per dump ticker: name, summary, sector, last stored price."""
    raw = _dump_records_cache()
    mt = _RECORDS_CACHE.get("mt")
    if _KW_CORPUS.get("mt") == mt and _KW_CORPUS.get("rows"):
        return _KW_CORPUS["rows"]
    rows = []
    for tk, rec in (raw or {}).items():
        an = rec.get("_analyzer") if isinstance(rec.get("_analyzer"), dict) else {}
        name = str(an.get("longName") or an.get("shortName") or "").strip()
        short = str(an.get("shortName") or "").strip()
        summary = str(an.get("longBusinessSummary") or an.get("description")
                      or rec.get("description") or "").strip()
        sector = str(rec.get("Sector") or an.get("sector") or "Unknown").strip() or "Unknown"
        industry = str(an.get("industry") or rec.get("Industry") or "").strip()
        try:
            px = float(rec.get("Price"))
            if not np.isfinite(px):
                px = np.nan
        except (TypeError, ValueError):
            px = np.nan
        hay_name = " ".join(x.lower() for x in (tk, name, short) if x)
        rows.append(dict(
            ticker=str(tk).upper(), name=name or str(tk).upper(),
            sector=sector, industry=industry, price=px, summary=summary,
            hay_name=hay_name))
    _KW_CORPUS.clear()
    _KW_CORPUS["mt"] = mt
    _KW_CORPUS["rows"] = rows
    return rows


def _keyword_snippet(text: str, query: str, width: int = 160) -> str:
    raw = " ".join(str(text or "").split())
    if not raw:
        return ""
    q = str(query or "").lower()
    low = raw.lower()
    i = low.find(q) if q else -1
    if i < 0:
        return raw[:width] + ("…" if len(raw) > width else "")
    start = max(0, i - 36)
    end = min(len(raw), i + len(q) + 90)
    frag = raw[start:end]
    if start:
        frag = "…" + frag
    if end < len(raw):
        frag = frag + "…"
    return frag


def keyword_scan(query: str, min_price: float = 0.0, max_price=None,
                 top: int = 100) -> pd.DataFrame:
    """Search nightly-dump names and business summaries for a keyword/phrase.

    Price filter uses the dump's last close. Rank: name+summary, then name
    (including ticker), then summary-only.
    """
    q = " ".join(str(query or "").lower().split())
    if not q:
        return pd.DataFrame(columns=["Ticker", "Name", "Sector", "Price",
                                     "Where", "Snippet"])
    try:
        lo = float(min_price)
    except (TypeError, ValueError):
        lo = 0.0
    try:
        hi = float(max_price) if max_price is not None else None
    except (TypeError, ValueError):
        hi = None
    if hi is not None and np.isfinite(hi) and np.isfinite(lo) and hi < lo:
        lo, hi = hi, lo

    last = {}
    try:
        panel, tks, _secs, _mdv, _dts = load_dump_panel()
        C = panel["c"]
        for i, t in enumerate(tks):
            col = C[:, i]
            finite = np.isfinite(col)
            if finite.any():
                last[str(t).strip().upper()] = float(col[np.where(finite)[0][-1]])
    except Exception:
        last = {}

    hits = []
    for r in _keyword_corpus():
        px = last.get(r["ticker"], r["price"])
        if np.isfinite(lo) and lo > 0 and (not np.isfinite(px) or px < lo):
            continue
        if hi is not None and np.isfinite(hi) and (not np.isfinite(px) or px > hi):
            continue
        in_name = q in r["hay_name"]
        _sum = r.get("summary") or ""
        in_sum = bool(_sum) and q in _sum.lower()
        if not (in_name or in_sum):
            continue
        if in_name and in_sum:
            where, rank = "Name + summary", 0
        elif in_name:
            where, rank = "Name", 1
        else:
            where, rank = "Summary", 2
        snippet = (_keyword_snippet(r["summary"], q) if in_sum
                   else (r["name"] or r["ticker"]))
        hits.append(dict(
            Ticker=r["ticker"], Name=r["name"], Sector=r["sector"],
            Price=round(float(px), 2) if np.isfinite(px) else np.nan,
            Where=where, Snippet=snippet, _rank=rank))
    hits.sort(key=lambda x: (x["_rank"], x["Ticker"]))
    df = pd.DataFrame(hits[:max(1, int(top or 100))])
    if not df.empty:
        df = df.drop(columns=["_rank"])
    return df


# Sitting U.S. Senate (119th Congress). First and last name must both match.
_IB_SENATORS = (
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
_IB_FIRST_AKA = {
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
_IB_FLAG_RANK = {
    "Trump": 6, "Senate": 5, "House": 4, "BlackRock": 3,
    "Vanguard": 3, "State Street": 3, "Institution": 2,
}
_IB_OFFICIAL_FLAGS = frozenset({"Trump", "Senate", "House"})
_IB_COLS = [
    "Ticker", "Name", "Sector", "Filed", "Age", "Bought $",
    "Buyers", "Flag", "Who", "Role", "Price", "Source",
]
_IB_OFFICIAL_COLS = [
    "Official", "Chamber", "Party", "State", "Ticker", "Asset",
    "Trade date", "Filed", "Age", "Delay", "Late", "Bought $", "Range",
    "Flag", "Source", "Filing", "Price",
]
_IB_HTTP_CACHE = {}
_IB_HOST_DOWN = {}
_IB_HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                   "AppleWebKit/537.36 (KHTML, like Gecko) "
                   "Chrome/120.0.0.0 Safari/537.36"),
    "Accept-Language": "en-US,en;q=0.9",
}


def _ib_fold(name: str) -> str:
    import unicodedata
    s = unicodedata.normalize("NFKD", str(name or ""))
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"[^a-z0-9 ]+", " ", s.lower())
    return re.sub(r"\s+", " ", s).strip()


def insider_buyer_flag(name: str, title: str = "") -> str:
    """Trump / mega-fund / Senate / 10%-holder institution, else ''."""
    low = _ib_fold(name)
    if not low:
        return ""
    if re.search(r"\btrump\b", low):
        return "Trump"
    if "blackrock" in low or "black rock" in low or "ishares" in low:
        return "BlackRock"
    if "vanguard" in low:
        return "Vanguard"
    if "state street" in low or "statestreet" in low or re.search(r"\bssga\b", low):
        return "State Street"
    tokens = set(low.replace("-", " ").split())
    for last, first in _IB_SENATORS:
        lt = last.replace("-", " ").split()
        ft = first.replace("-", " ").split()
        if (lt and ft and all(t in tokens for t in lt)
                and all(
                    t in tokens or any(a in tokens for a in _IB_FIRST_AKA.get(t, ()))
                    for t in ft)):
            return "Senate"
    funds = (
        "fidelity", "fmr llc", "berkshire", "t rowe", "trowe",
        "capital research", "wellington", "bridgewater", "jpmorgan",
        "jp morgan", "goldman sachs", "morgan stanley", "blackstone",
        "citadel", "renaissance", "two sigma", "millennium", "point72",
        "coatue", "tiger global", "pershing square", "icahn", "soros",
        "geode", "invesco", "fidelity management",
    )
    if any(w in low for w in funds):
        return "Institution"
    title_l = _ib_fold(title)
    fundish = any(w in low for w in (
        "llc", "lp", "inc", "corp", "fund", "capital", "partners",
        "advisors", "advisers", "management", "holdings", "trust",
        "partners lp", "investment", "insurance",
    ))
    if fundish and ("10" in title_l or "percent" in title_l or "owner" in title_l):
        return "Institution"
    return ""


def _ib_better_flag(a: str, b: str) -> str:
    ra, rb = _IB_FLAG_RANK.get(a or "", 0), _IB_FLAG_RANK.get(b or "", 0)
    if rb > ra:
        return b or ""
    return a or ""


def _ib_clean_asset(name: str) -> str:
    s = str(name or "").replace("\xa0", " ")
    s = re.sub(r"[\r\n]+", " · ", s)
    s = re.sub(r"\s+", " ", s).strip(" ·")
    return s[:180]


def _ib_norm_ticker(raw) -> str:
    t = str(raw or "").strip().upper()
    t = t.split()[0] if t else ""
    t = t.replace("$", "").replace(".", "-")
    t = re.sub(r"[^A-Z0-9-]", "", t)
    if t in ("", "-", "--", "NAN", "NONE", "N/A"):
        return ""
    return t[:12]


def _ib_repair_ticker(raw, dump_tks=None) -> str:
    """Finviz often prefixes a styled first letter, turning SNES into SSNES."""
    t = _ib_norm_ticker(raw)
    if not t:
        return ""
    dump_tks = dump_tks or set()
    if not dump_tks or t in dump_tks:
        return t
    if len(t) >= 2 and t[1:] in dump_tks:
        return t[1:]
    return t


def _ib_money(val) -> float:
    if val is None or (isinstance(val, float) and not np.isfinite(val)):
        return float("nan")
    if isinstance(val, (int, float, np.integer, np.floating)):
        x = float(val)
        return x if np.isfinite(x) else float("nan")
    s = str(val).strip().replace(",", "").replace(" ", "").replace("(", "-").replace(")", "")
    s = s.replace("−", "-").replace("–", "-")
    m = re.search(r"([+-])?\$?([0-9]*\.?[0-9]+)([KMB])?", s, re.I)
    if not m:
        return float("nan")
    sign = -1.0 if m.group(1) == "-" else 1.0
    try:
        n = float(m.group(2) or 0)
    except (TypeError, ValueError):
        return float("nan")
    mul = {"": 1.0, "K": 1e3, "M": 1e6, "B": 1e9}.get((m.group(3) or "").upper(), 1.0)
    return sign * n * mul


def _ib_parse_date(val):
    if val is None or (isinstance(val, float) and not np.isfinite(val)):
        return None
    if isinstance(val, datetime) and not isinstance(val, pd.Timestamp):
        return val.date()
    if isinstance(val, date) and not isinstance(val, datetime):
        return val
    s = str(val).strip()
    if not s or s.lower() in ("nan", "none", "nat", "—", "-"):
        return None
    for fmt in ("%Y-%m-%d", "%b %d '%y", "%b %d, %Y", "%b %d %Y",
                "%m/%d/%Y", "%m/%d/%y", "%d-%b-%Y"):
        try:
            return datetime.strptime(s[:48], fmt).date()
        except ValueError:
            continue
    ts = pd.to_datetime(s, errors="coerce")
    if pd.isna(ts):
        return None
    try:
        return ts.date()
    except Exception:
        return None


def _ib_get(url: str, timeout: int = 22, accept: str = "text/html"):
    import time as _time
    from urllib.parse import urlparse
    now = _time.time()
    host = (urlparse(url).netloc or "").lower()
    down_at = _IB_HOST_DOWN.get(host)
    if down_at and now - down_at < 1200:
        return None
    hit = _IB_HTTP_CACHE.get(url)
    if hit and now - hit[0] < 1200:
        return hit[1]
    if "openinsider.com" in host:
        timeout = min(timeout, 6)
    try:
        headers = {**_IB_HEADERS, "Accept": accept}
        if "finviz.com" in host:
            headers["Referer"] = "https://finviz.com/"
        elif "openinsider.com" in host:
            headers["Referer"] = "https://openinsider.com/"
        r = requests.get(url, timeout=timeout, headers=headers)
        if r.status_code != 200 or not r.content:
            if "openinsider.com" in host:
                _IB_HOST_DOWN[host] = now
            return None
        _IB_HTTP_CACHE[url] = (now, r.content)
        return r.content
    except Exception as e:
        _IB_HOST_DOWN[host] = now
        name = type(e).__name__.lower()
        msg = str(e).lower()
        if ("connection" in name or "connection" in msg
                or "111" in msg or "10061" in msg or "refused" in msg):
            return None
        _log_exc(f"insider_buy.get.{url.split('/', 3)[-1][:48]}", e)
        return None


def _ib_html_tables(url: str):
    raw = _ib_get(url)
    if not raw:
        return []
    try:
        tables = pd.read_html(io.BytesIO(raw))
    except Exception as e:
        _log_exc("insider_buy.read_html", e)
        return []
    out = []
    for t in tables or []:
        if t is None or getattr(t, "empty", True) or t.shape[1] < 4:
            continue
        cols = []
        for c in t.columns:
            if isinstance(c, tuple):
                c = " ".join(str(x) for x in c if str(x) not in ("nan", "None"))
            cols.append(str(c).strip())
        t = t.copy()
        t.columns = cols
        out.append(t)
    return out


def _ib_col(df, *needles):
    cols = list(df.columns)
    low = [str(c).lower() for c in cols]
    for n in needles:
        n = n.lower()
        for c, cl in zip(cols, low):
            if cl == n:
                return c
    for n in needles:
        n = n.lower()
        for c, cl in zip(cols, low):
            if n in cl:
                return c
    return None


def _ib_is_buy(text) -> bool:
    s = str(text or "").strip().lower()
    if not s:
        return False
    if s.startswith("p") or "purchase" in s or s == "buy":
        return "sale" not in s
    return False


def _ib_trades_openinsider(days: int, min_value: float) -> list:
    fd_opts = (1, 2, 3, 7, 14, 30, 60, 90, 180, 365)
    fd = next((n for n in fd_opts if n >= int(days or 30)), 365)
    vl = max(1, int(round(float(min_value or 0) / 1000.0)))
    urls = [
        (f"https://openinsider.com/screener?fd={fd}&td=0&xp=1&vl={vl}&cnt=400"),
        "https://openinsider.com/latest-purchases",
        "https://openinsider.com/latest-cluster-buys",
    ]
    rows = []
    for url in urls:
        for tbl in _ib_html_tables(url):
            c_tk = _ib_col(tbl, "ticker")
            c_type = _ib_col(tbl, "trade type", "transaction")
            c_val = _ib_col(tbl, "value")
            c_who = _ib_col(tbl, "insider name", "insider", "owner")
            c_title = _ib_col(tbl, "title", "relationship")
            c_co = _ib_col(tbl, "company name", "company")
            c_filed = _ib_col(tbl, "filing date", "filed")
            c_trade = _ib_col(tbl, "trade date")
            if not c_tk:
                continue
            for d in tbl.to_dict("records"):
                if c_type and not _ib_is_buy(d.get(c_type)):
                    continue
                tk = _ib_norm_ticker(d.get(c_tk))
                if not tk:
                    continue
                val = _ib_money(d.get(c_val) if c_val else None)
                if np.isfinite(min_value) and min_value > 0 and (
                        not np.isfinite(val) or abs(val) < min_value):
                    continue
                filed = _ib_parse_date(d.get(c_filed) if c_filed else None) or _ib_parse_date(
                    d.get(c_trade) if c_trade else None)
                rows.append(dict(
                    ticker=tk,
                    name=str(d.get(c_co) or "").strip() if c_co else "",
                    buyer=str(d.get(c_who) or "").strip() if c_who else "",
                    title=str(d.get(c_title) or "").strip() if c_title else "",
                    value=abs(val) if np.isfinite(val) else float("nan"),
                    filed=filed,
                    source="Form 4",
                ))
    return rows


def _ib_trades_finviz(days: int, min_value: float) -> list:
    cutoff = date.today() - timedelta(days=max(1, int(days or 30)))
    rows = []
    seen_page = None
    for start in (1, 101, 201, 301):
        url = f"https://finviz.com/insidertrading.ashx?tc=1&r={start}"
        tables = _ib_html_tables(url)
        found = False
        page_sig = None
        for tbl in tables:
            c_tk = _ib_col(tbl, "ticker")
            c_type = _ib_col(tbl, "transaction")
            c_val = _ib_col(tbl, "value ($)", "value")
            c_who = _ib_col(tbl, "owner")
            c_title = _ib_col(tbl, "relationship")
            c_date = _ib_col(tbl, "date")
            c_filed = _ib_col(tbl, "sec form 4", "filing")
            if not c_tk:
                continue
            found = True
            recs = tbl.to_dict("records")
            if recs and page_sig is None:
                page_sig = (
                    str(recs[0].get(c_tk) or ""),
                    str(recs[0].get(c_who) or "") if c_who else "",
                    str(recs[-1].get(c_tk) or ""),
                )
            for d in recs:
                if c_type and not _ib_is_buy(d.get(c_type)):
                    continue
                tk = _ib_norm_ticker(d.get(c_tk))
                if not tk:
                    continue
                val = _ib_money(d.get(c_val) if c_val else None)
                if np.isfinite(min_value) and min_value > 0 and (
                        not np.isfinite(val) or abs(val) < min_value):
                    continue
                filed = (_ib_parse_date(d.get(c_filed) if c_filed else None)
                         or _ib_parse_date(d.get(c_date) if c_date else None))
                if filed and filed < cutoff:
                    continue
                rows.append(dict(
                    ticker=tk, name="",
                    buyer=str(d.get(c_who) or "").strip() if c_who else "",
                    title=str(d.get(c_title) or "").strip() if c_title else "",
                    value=abs(val) if np.isfinite(val) else float("nan"),
                    filed=filed, source="Form 4",
                ))
        if page_sig and page_sig == seen_page:
            break
        if page_sig:
            seen_page = page_sig
        if not found:
            break
    return rows


_IB_SEC_CACHE = {}
_IB_SEC_HEADERS = {
    "User-Agent": "Stormwatch research bot",
    "Accept": "application/zip, application/octet-stream, */*",
}


def _ib_sec_quarters(days: int) -> list:
    cutoff = date.today() - timedelta(days=max(1, int(days or 365)))
    today = date.today()
    out = []
    y, q = cutoff.year, (cutoff.month - 1) // 3 + 1
    while (y, q) <= (today.year, (today.month - 1) // 3 + 1):
        out.append((y, q))
        q += 1
        if q > 4:
            q = 1
            y += 1
    return out


def _ib_sec_zip(year: int, quarter: int):
    import time as _time
    key = f"{int(year)}q{int(quarter)}"
    hit = _IB_SEC_CACHE.get(key)
    now = _time.time()
    if hit and now - hit[0] < 21600:
        return hit[1]
    urls = (
        "https://www.sec.gov/files/datastandardsinnovation/data/"
        f"insider-transactions-data-sets/{key}_form345.zip",
        "https://www.sec.gov/files/structureddata/data/"
        f"insider-transactions-data-sets/{key}_form345.zip",
    )
    raw = None
    for url in urls:
        try:
            r = requests.get(url, timeout=40, headers=_IB_SEC_HEADERS)
            if r.status_code == 200 and r.content[:2] == b"PK":
                raw = r.content
                break
        except Exception as e:
            _log_exc(f"insider_win.sec.{key}", e)
    if raw:
        _IB_SEC_CACHE[key] = (now, raw)
    return raw


def _ib_sec_table(zf, name: str):
    import csv
    with zf.open(name) as fh:
        text = io.TextIOWrapper(fh, encoding="utf-8", errors="replace")
        return list(csv.DictReader(text, delimiter="\t"))


def _ib_trades_sec(days: int, min_value: float) -> list:
    """Open-market Form 4 purchases from the SEC quarterly insider files."""
    cutoff = date.today() - timedelta(days=max(1, int(days or 365)))
    try:
        floor = float(min_value or 0)
    except (TypeError, ValueError):
        floor = 0.0
    rows = []
    for year, quarter in _ib_sec_quarters(days):
        raw = _ib_sec_zip(year, quarter)
        if not raw:
            continue
        try:
            zf = zipfile.ZipFile(io.BytesIO(raw))
            names = set(zf.namelist())
            if not {"SUBMISSION.tsv", "REPORTINGOWNER.tsv",
                    "NONDERIV_TRANS.tsv"} <= names:
                continue
            owners = {}
            for rec in _ib_sec_table(zf, "REPORTINGOWNER.tsv"):
                acc = str(rec.get("ACCESSION_NUMBER") or "").strip()
                if not acc or acc in owners:
                    continue
                name = str(rec.get("RPTOWNERNAME") or "").strip()
                title = (str(rec.get("RPTOWNER_TITLE") or "").strip()
                         or str(rec.get("RPTOWNER_RELATIONSHIP") or "").strip())
                if name:
                    owners[acc] = (name, title)
            filings = {}
            for rec in _ib_sec_table(zf, "SUBMISSION.tsv"):
                doc = str(rec.get("DOCUMENT_TYPE") or "").strip().upper()
                if doc not in ("4", "4/A"):
                    continue
                acc = str(rec.get("ACCESSION_NUMBER") or "").strip()
                tk = _ib_norm_ticker(rec.get("ISSUERTRADINGSYMBOL"))
                if not acc or not tk:
                    continue
                filings[acc] = (
                    tk,
                    str(rec.get("ISSUERNAME") or "").strip(),
                    _ib_parse_date(rec.get("FILING_DATE")),
                )
            for rec in _ib_sec_table(zf, "NONDERIV_TRANS.tsv"):
                if str(rec.get("TRANS_CODE") or "").strip().upper() != "P":
                    continue
                if str(rec.get("TRANS_ACQUIRED_DISP_CD") or "").strip().upper() != "A":
                    continue
                acc = str(rec.get("ACCESSION_NUMBER") or "").strip()
                filing = filings.get(acc)
                owner = owners.get(acc)
                if not filing or not owner:
                    continue
                trade_dt = _ib_parse_date(rec.get("TRANS_DATE"))
                filed = filing[2] or trade_dt
                when = trade_dt or filed
                if when and when < cutoff:
                    continue
                try:
                    shares = float(rec.get("TRANS_SHARES") or "nan")
                    px = float(rec.get("TRANS_PRICEPERSHARE") or "nan")
                except (TypeError, ValueError):
                    continue
                if not (np.isfinite(shares) and np.isfinite(px) and shares > 0 and px > 0):
                    continue
                val = abs(shares * px)
                if np.isfinite(floor) and floor > 0 and val < floor:
                    continue
                rows.append(dict(
                    ticker=filing[0], name=filing[1],
                    buyer=owner[0], title=owner[1],
                    value=val, filed=filed, trade_date=trade_dt,
                    source="Form 4",
                ))
        except Exception as e:
            _log_exc(f"insider_win.sec_parse.{year}q{quarter}", e)
    return rows


def _ib_trades_congress(days: int) -> list:
    cutoff = date.today() - timedelta(days=max(1, int(days or 30)))
    raw = _ib_get(
        "https://www.capitolstockwatch.com/data/open-data/congress_trades_latest.csv",
        accept="text/csv, */*")
    if not raw:
        return []
    try:
        df = pd.read_csv(io.BytesIO(raw))
    except Exception as e:
        _log_exc("insider_buy.congress_csv", e)
        return []
    if df is None or df.empty:
        return []
    rows = []
    for d in df.to_dict("records"):
        kind = str(d.get("transaction_type") or d.get("type") or "").lower()
        if "purchase" not in kind and kind not in ("buy", "p"):
            continue
        sec = str(d.get("security_type") or "").lower()
        if any(w in sec for w in ("put_option", "call_option", "put option",
                                  "call option")):
            continue
        tk = _ib_norm_ticker(d.get("ticker"))
        asset = _ib_clean_asset(d.get("asset_name") or "")
        if not tk and not asset:
            continue
        filed = _ib_parse_date(d.get("filing_date")) or _ib_parse_date(
            d.get("transaction_date"))
        if filed and filed < cutoff:
            continue
        trade_dt = _ib_parse_date(d.get("transaction_date"))
        try:
            lo = float(d.get("amount_min_usd"))
        except (TypeError, ValueError):
            lo = float("nan")
        try:
            hi = float(d.get("amount_max_usd"))
        except (TypeError, ValueError):
            hi = float("nan")
        if np.isfinite(lo) and np.isfinite(hi):
            val = 0.5 * (lo + hi)
        else:
            val = lo if np.isfinite(lo) else hi
        chamber = str(d.get("chamber") or "").strip().lower()
        if chamber == "senate":
            title, flag = "Senator", "Senate"
        elif chamber == "house":
            title, flag = "Representative", "House"
        else:
            title, flag = "Congress", ""
        try:
            delay = int(float(d.get("disclosure_delay_days")))
        except (TypeError, ValueError):
            delay = None
        late_raw = str(d.get("is_late_filing") or "").strip().lower()
        rows.append(dict(
            ticker=tk,
            name=asset,
            asset=asset,
            buyer=str(d.get("filer_name") or "").strip(),
            title=title,
            value=abs(val) if np.isfinite(val) else float("nan"),
            filed=filed,
            trade_date=trade_dt,
            source="Congress",
            flag=flag,
            party=str(d.get("party") or "").strip().upper(),
            state=str(d.get("state") or "").strip().upper(),
            amount_range=str(d.get("amount_range") or "").strip(),
            delay=delay,
            late=late_raw in ("yes", "true", "1"),
            filing_url=str(d.get("filing_url") or "").strip(),
            chamber=chamber,
        ))
    return rows


def insider_buy_scan(lookback_days: int = 30, min_value: float = 100_000,
                     top: int = 50, big_only: bool = False,
                     officials_only: bool = False,
                     only_sectors=None) -> pd.DataFrame:
    """Most recent large insider / politician / mega-fund purchases.

    Form 4 buys (OpenInsider + Finviz) plus House/Senate periodic reports.
    Rank: recency of the filing, then dollars, then a flag/cluster boost.
    officials_only lists each Senate, House, and Trump purchase with the
    STOCK Act fields (official, chamber, party, amount range, trade date,
    filing link) instead of collapsing to one row per ticker.
    """
    empty = pd.DataFrame(columns=(_IB_OFFICIAL_COLS if officials_only else _IB_COLS))
    try:
        days = max(1, int(lookback_days or 30))
    except (TypeError, ValueError):
        days = 30
    try:
        floor = float(min_value or 0)
    except (TypeError, ValueError):
        floor = 0.0
    if not np.isfinite(floor) or floor < 0:
        floor = 0.0
    try:
        nkeep = max(5, int(top or 50))
    except (TypeError, ValueError):
        nkeep = 50

    trades = []
    for loader, args in (
            (_ib_trades_finviz, (days, floor)),
            (_ib_trades_congress, (days,)),
            (_ib_trades_openinsider, (days, floor)),
    ):
        try:
            trades.extend(loader(*args) or [])
        except Exception as e:
            _log_exc(f"insider_buy.{getattr(loader, '__name__', 'src')}", e)

    names, sectors, dump_tks = {}, {}, set()
    try:
        for r in _keyword_corpus():
            names[r["ticker"]] = r.get("name") or r["ticker"]
            sectors[r["ticker"]] = r.get("sector") or "Unknown"
            dump_tks.add(r["ticker"])
    except Exception as e:
        _log_exc("insider_buy.corpus", e)
    if not dump_tks:
        try:
            _panel, tks, secs, _mdv, _dts = load_dump_panel()
            dump_tks = {str(t).strip().upper() for t in tks}
            sectors = {str(t).strip().upper(): str(s) for t, s in zip(tks, secs)}
        except Exception as e:
            _log_exc("insider_buy.dump", e)

    cutoff = date.today() - timedelta(days=days)
    today = date.today()
    want = None
    if only_sectors:
        want = {str(s).strip() for s in only_sectors if str(s).strip()}

    def _tr_flag(tr) -> str:
        buyer = str(tr.get("buyer") or "").strip()
        title = str(tr.get("title") or "").strip()
        return str(tr.get("flag") or "") or insider_buyer_flag(buyer, title)

    def _tr_val(tr) -> float:
        try:
            val = float(tr.get("value"))
        except (TypeError, ValueError):
            return float("nan")
        return val

    def _is_official(tr, flag: str) -> bool:
        if flag in _IB_OFFICIAL_FLAGS:
            return True
        return str(tr.get("source") or "") == "Congress"

    if officials_only:
        seen = set()
        rows = []
        px_need = []
        for tr in trades:
            flag = _tr_flag(tr)
            if not _is_official(tr, flag):
                continue
            tk = _ib_repair_ticker(tr.get("ticker"), dump_tks)
            filed = tr.get("filed")
            if filed and filed < cutoff:
                continue
            val = _tr_val(tr)
            buyer = str(tr.get("buyer") or "").strip()
            asset = _ib_clean_asset(tr.get("asset") or tr.get("name") or "")
            if not tk and not asset and not buyer:
                continue
            sec = sectors.get(tk) or ""
            if want and tk and sec and sec not in want and sec != "Unknown":
                continue
            dup = (buyer, tk, asset, filed, tr.get("trade_date"),
                   int(val) if np.isfinite(val) else 0)
            if dup in seen:
                continue
            seen.add(dup)
            if tk:
                px_need.append(tk)
            age = (today - filed).days if filed else 999
            if age < 0:
                age = 0
            chamber = str(tr.get("chamber") or "").strip().title() or (
                "Senate" if flag == "Senate" else
                "House" if flag == "House" else
                "Executive" if flag == "Trump" else "Congress")
            delay = tr.get("delay")
            try:
                delay_n = int(delay) if delay is not None else np.nan
            except (TypeError, ValueError):
                delay_n = np.nan
            rows.append(dict(
                Official=buyer or "—",
                Chamber=chamber,
                Party=str(tr.get("party") or "").strip().upper() or "—",
                State=str(tr.get("state") or "").strip().upper() or "—",
                Ticker=tk or "—",
                Asset=asset or names.get(tk) or tk or "—",
                **{"Trade date": (tr.get("trade_date").isoformat()
                                  if tr.get("trade_date") else "—")},
                Filed=filed.isoformat() if filed else "—",
                Age=int(age),
                Delay=delay_n,
                Late="Yes" if tr.get("late") else "—",
                **{"Bought $": round(abs(val), 0) if np.isfinite(val) else np.nan},
                Range=str(tr.get("amount_range") or "").strip() or "—",
                Flag=flag or "—",
                Source=str(tr.get("source") or "Congress"),
                Filing=str(tr.get("filing_url") or "").strip() or None,
                Price=np.nan,
            ))
        if not rows:
            return empty
        pxmap = {}
        try:
            pxmap = dump_last_closes(list(dict.fromkeys(px_need))) or {}
        except Exception:
            pxmap = {}
        for rec in rows:
            tk = rec.get("Ticker")
            if tk and tk != "—":
                rec["Price"] = pxmap.get(tk, np.nan)
        rows.sort(key=lambda r: (
            r["Age"],
            str(r.get("Filed") or ""),
            -float(r.get("Bought $") or 0),
            str(r.get("Official") or ""),
        ))
        return stamp_rank(pd.DataFrame(rows[:1000]))

    seen = set()
    by = {}
    for tr in trades:
        tk = _ib_repair_ticker(tr.get("ticker"), dump_tks)
        if not tk:
            continue
        filed = tr.get("filed")
        if filed and filed < cutoff:
            continue
        val = _tr_val(tr)
        if tr.get("source") != "Congress":
            if np.isfinite(floor) and floor > 0 and (
                    not np.isfinite(val) or val < floor):
                continue
        buyer = str(tr.get("buyer") or "").strip()
        title = str(tr.get("title") or "").strip()
        flag = _tr_flag(tr)
        dup = (tk, buyer, filed, int(val) if np.isfinite(val) else 0)
        if dup in seen:
            continue
        seen.add(dup)
        rec = by.get(tk)
        if rec is None:
            rec = dict(
                ticker=tk, name=str(tr.get("name") or "").strip(),
                value=0.0, n=0, buyers=[], flags="",
                filed=None, title=title, sources=set())
            by[tk] = rec
        if np.isfinite(val):
            rec["value"] += abs(val)
        rec["n"] += 1
        rec["sources"].add(str(tr.get("source") or "Form 4"))
        if buyer and buyer not in rec["buyers"]:
            rec["buyers"].append(buyer)
        rec["flags"] = _ib_better_flag(rec["flags"], flag)
        if filed and (rec["filed"] is None or filed > rec["filed"]):
            rec["filed"] = filed
            rec["title"] = title or rec["title"]
        if not rec["name"] and tr.get("name"):
            rec["name"] = str(tr.get("name") or "").strip()

    if not by:
        return empty

    pxmap = {}
    try:
        pxmap = dump_last_closes(list(by)) or {}
    except Exception:
        pxmap = {}
    listed = set(sectors) | set(pxmap) | set(dump_tks)
    if listed:
        keep = {}
        for k, v in by.items():
            if k in listed:
                keep[k] = v
            elif v.get("flags") in _IB_OFFICIAL_FLAGS or "Congress" in (v.get("sources") or ()):
                keep[k] = v
        by = keep
        if not by:
            return empty

    rows = []
    for tk, rec in by.items():
        sec = sectors.get(tk) or "Unknown"
        if want and sec not in want and sec != "Unknown":
            continue
        filed = rec["filed"]
        age = (today - filed).days if filed else 999
        if age < 0:
            age = 0
        flag = rec["flags"] or ""
        if big_only and not flag:
            continue
        dollars = float(rec["value"] or 0.0)
        recency = 0.5 ** (age / 7.0)
        size = np.log10(max(dollars, 1.0))
        boost = {6: 2.4, 5: 2.2, 4: 1.8, 3: 1.9, 2: 1.5}.get(
            _IB_FLAG_RANK.get(flag, 0), 1.0)
        cluster = 1.0 + 0.15 * min(max(len(rec["buyers"]) - 1, 0), 6)
        score = recency * size * boost * cluster
        flagged = [b for b in rec["buyers"] if insider_buyer_flag(b) or flag]
        who_list = flagged or rec["buyers"]
        who = " · ".join(who_list[:8]) or "—"
        src = " · ".join(sorted(rec["sources"])) if rec["sources"] else "Form 4"
        rows.append(dict(
            Ticker=tk,
            Name=names.get(tk) or rec["name"] or tk,
            Sector=sec,
            Filed=filed.isoformat() if filed else "—",
            Age=int(age),
            **{"Bought $": round(dollars, 0) if dollars else np.nan},
            Buyers=int(max(len(rec["buyers"]), rec["n"])),
            Flag=flag or "—",
            Who=who,
            Role=rec["title"] or "—",
            Price=pxmap.get(tk, np.nan),
            Source=src,
            _score=float(score),
        ))
    if not rows:
        return empty
    rows.sort(key=lambda r: (-r["_score"], r["Age"], -float(r.get("Bought $") or 0)))
    df = pd.DataFrame(rows[:nkeep])
    df = df.drop(columns=["_score"])
    return stamp_rank(df)


def insider_win_board(horizon: int = 60, who: str = "all",
                      min_value: float = 25_000) -> pd.DataFrame:
    """Win/loss record for each insider or member of Congress.

    A scored buy is a win when the dump close `horizon` sessions after the
    trade is higher than the close on the trade date (filing date if the
    trade date is missing). Buys that are not that old yet stay Open and
    do not change the rate. Company Form 4 history is the last year of SEC
    insider files, plus the latest public screen for the open quarter.
    Congress history is the STOCK Act file.
    """
    cols = ["Trader", "Role", "Buys", "Wins", "Losses", "Win %", "Avg %",
            "Best %", "Bought $", "Est. profit $", "Open", "Ticker"]
    empty = pd.DataFrame(columns=cols)
    try:
        horizon = max(5, int(horizon or 60))
    except (TypeError, ValueError):
        horizon = 60
    try:
        floor = float(min_value or 0)
    except (TypeError, ValueError):
        floor = 0.0
    if not np.isfinite(floor) or floor < 0:
        floor = 0.0
    kind = str(who or "all").strip().lower()
    trades = []
    if kind in ("all", "everyone", "form4", "company", "insiders"):
        for loader in (_ib_trades_sec, _ib_trades_openinsider, _ib_trades_finviz):
            try:
                trades.extend(loader(365, floor) or [])
            except Exception as e:
                _log_exc(f"insider_win.{getattr(loader, '__name__', 'src')}", e)
    if kind in ("all", "everyone", "congress", "officials"):
        try:
            trades.extend(_ib_trades_congress(3650) or [])
        except Exception as e:
            _log_exc("insider_win.congress", e)
    if not trades:
        return empty
    try:
        panel, tickers, _secs, _mdv, dts = load_dump_panel()
    except Exception as e:
        _log_exc("insider_win.panel", e)
        return empty
    ix = _tick_ix_map(tickers)
    closes = np.asarray(panel["c"], dtype=float)
    cal_idx = pd.DatetimeIndex(pd.to_datetime(dts))
    if cal_idx.tz is not None:
        cal_idx = cal_idx.tz_convert(None)
    cal = cal_idx.normalize().values
    seen = set()
    by_tk = {}
    for tr in trades:
        buyer = str(tr.get("buyer") or "").strip()
        tk = _ib_repair_ticker(tr.get("ticker"), set(ix))
        when = tr.get("trade_date") or tr.get("filed")
        if not buyer or not tk or when is None or tk not in ix:
            continue
        if buyer.lower() in ("nan", "none", "—", "-"):
            continue
        day = when.isoformat() if hasattr(when, "isoformat") else str(when)
        key = (_ib_fold(buyer), tk, day)
        if key in seen:
            continue
        seen.add(key)
        try:
            val = float(tr.get("value"))
        except (TypeError, ValueError):
            val = float("nan")
        if str(tr.get("source") or "") != "Congress":
            if np.isfinite(floor) and floor > 0 and (
                    not np.isfinite(val) or val < floor):
                continue
        by_tk.setdefault(tk, []).append((buyer, when, val, str(tr.get("title") or "").strip()))
    if not by_tk:
        return empty

    people = {}

    def _person(name: str):
        key = _ib_fold(name)
        rec = people.get(key)
        if rec is None:
            rec = {
                "name": name, "roles": {}, "wins": 0, "losses": 0,
                "rets": [], "dollars": 0.0, "profit": 0.0, "open": 0,
                "best": None, "best_tk": "",
            }
            people[key] = rec
        elif len(name) > len(rec["name"]):
            rec["name"] = name
        return rec

    for tk, lots in by_tk.items():
        j = ix[tk]
        col = closes[:, j]
        finite = np.flatnonzero(np.isfinite(col) & (col > 0))
        if finite.size == 0:
            continue
        for buyer, when, val, title in lots:
            rec = _person(buyer)
            if title:
                rec["roles"][title] = rec["roles"].get(title, 0) + 1
            ts = np.datetime64(pd.Timestamp(when).normalize())
            start = int(np.searchsorted(cal, ts, side="left"))
            pos = int(np.searchsorted(finite, start, side="left"))
            if pos >= finite.size:
                continue
            entry = float(col[finite[pos]])
            if not np.isfinite(entry) or entry <= 0:
                continue
            exit_pos = pos + horizon
            if exit_pos >= finite.size:
                rec["open"] += 1
                continue
            exit_px = float(col[finite[exit_pos]])
            if not np.isfinite(exit_px) or exit_px <= 0:
                rec["open"] += 1
                continue
            ret = exit_px / entry - 1.0
            rec["rets"].append(ret)
            if ret > 0:
                rec["wins"] += 1
            else:
                rec["losses"] += 1
            if np.isfinite(val) and val > 0:
                rec["dollars"] += val
                rec["profit"] += val * ret
            if rec["best"] is None or ret > rec["best"]:
                rec["best"] = ret
                rec["best_tk"] = tk
    rows = []
    for rec in people.values():
        n = rec["wins"] + rec["losses"]
        if n <= 0:
            continue
        role = ""
        if rec["roles"]:
            role = max(rec["roles"].items(), key=lambda kv: (kv[1], len(kv[0])))[0]
        rows.append({
            "Trader": rec["name"],
            "Role": role or "—",
            "Buys": int(n),
            "Wins": int(rec["wins"]),
            "Losses": int(rec["losses"]),
            "Win %": round(100.0 * rec["wins"] / n, 1),
            "Avg %": round(100.0 * float(np.mean(rec["rets"])), 1),
            "Best %": round(100.0 * float(rec["best"]), 1) if rec["best"] is not None else np.nan,
            "Bought $": round(rec["dollars"], 0) if rec["dollars"] else np.nan,
            "Est. profit $": round(rec["profit"], 0) if rec["dollars"] else np.nan,
            "Open": int(rec["open"]),
            "Ticker": rec["best_tk"] or "—",
        })
    if not rows:
        return empty
    return pd.DataFrame(rows, columns=cols)


def drop_blank_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Hide columns that are entirely empty / placeholder so the list stays tight."""
    if df is None or not isinstance(df, pd.DataFrame) or df.empty:
        return df
    keep = []
    blank = {"", "nan", "none", "nat", "—", "-", "n/a", "na"}
    always = {CAT_UP_COL, CAT_DOWN_COL, "#", HEALTH_COL, SETUP_COL, EARN_COL}
    for c in df.columns:
        if c in always:
            keep.append(c)
            continue
        s = df[c]
        if s.isna().all():
            continue
        useful = False
        for v in s:
            if v is None or (isinstance(v, float) and not np.isfinite(v)):
                continue
            try:
                if pd.isna(v):
                    continue
            except Exception:
                pass
            if str(v).strip().lower() in blank:
                continue
            useful = True
            break
        if useful:
            keep.append(c)
    return df[keep] if keep else df.iloc[:, 0:0]


# Words Trump saying them has historically moved a tape, a sector, or a
# bilateral. Used to flag speech terms as investment-relevant.
_TRUMP_MARKET = {
    "greenland": "Arctic territory / minerals / Denmark",
    "tariff": "import costs and trade",
    "tariffs": "import costs and trade",
    "china": "trade, supply chains, rare earths",
    "chinese": "trade and supply chains",
    "taiwan": "semiconductors and China risk",
    "iran": "oil and Middle East risk",
    "oil": "energy prices",
    "opec": "oil supply",
    "lng": "US energy exports",
    "natural gas": "energy prices",
    "nuclear": "power and uranium",
    "uranium": "nuclear fuel",
    "rare earth": "critical minerals",
    "rare earths": "critical minerals",
    "lithium": "batteries and EVs",
    "copper": "electrification / mining",
    "gold": "safe-haven / debasement",
    "bitcoin": "crypto / risk appetite",
    "crypto": "digital assets",
    "chip": "semiconductors",
    "chips": "semiconductors",
    "semiconductor": "semiconductors",
    "steel": "tariffs and industrials",
    "auto": "autos and tariffs",
    "automobile": "autos and tariffs",
    "ev": "electric vehicles",
    "electric vehicle": "electric vehicles",
    "pharma": "drug pricing / FDA",
    "pharmaceutical": "drug pricing / FDA",
    "fentanyl": "border / pharma precursors",
    "vaccine": "healthcare / liability",
    "fed": "rates and the dollar",
    "federal reserve": "rates and the dollar",
    "interest rate": "cost of capital",
    "interest rates": "cost of capital",
    "inflation": "rates and real assets",
    "dollar": "FX and commodities",
    "nato": "defense spending",
    "ukraine": "defense and energy",
    "russia": "energy, sanctions, defense",
    "israel": "defense and Middle East",
    "gaza": "Middle East risk",
    "mexico": "nearshoring and trade",
    "canada": "energy, autos, trade",
    "denmark": "Greenland / Arctic",
    "panama": "canal / shipping",
    "canal": "shipping and trade",
    "border": "labor, shipping, security names",
    "immigration": "labor and construction",
    "deport": "labor supply",
    "sanction": "energy and banks",
    "sanctions": "energy and banks",
    "ai": "tech capex",
    "artificial intelligence": "tech capex",
    "space": "defense and launch",
    "shipbuilding": "defense industrials",
    "drone": "defense tech",
    "drones": "defense tech",
    "vaccine": "healthcare",
    "drug": "pharma pricing",
    "drugs": "pharma pricing",
    "insulin": "drug pricing",
    "crypto": "digital assets",
    "bitcoin": "digital assets",
    "tesla": "named company",
    "apple": "named company",
    "nvidia": "named company",
    "exxon": "named energy name",
    "boeing": "named company",
    "lockheed": "named defense name",
    "palantir": "named company",
}

_TRUMP_STOP = {
    "the", "and", "that", "this", "with", "from", "have", "has", "had", "was",
    "were", "are", "for", "not", "but", "they", "them", "you", "your", "our",
    "his", "her", "she", "him", "who", "what", "when", "where", "which", "will",
    "would", "could", "should", "about", "into", "than", "then", "them", "been",
    "being", "their", "there", "these", "those", "just", "very", "much", "many",
    "more", "most", "some", "any", "all", "also", "because", "over", "after",
    "before", "through", "between", "under", "again", "still", "even", "only",
    "other", "such", "own", "same", "new", "old", "good", "great", "big", "little",
    "going", "want", "know", "think", "said", "say", "says", "get", "got", "make",
    "made", "take", "took", "come", "came", "see", "look", "like", "back", "way",
    "well", "right", "now", "here", "let", "lot", "lots", "thing", "things",
    "people", "country", "america", "american", "americans", "united", "states",
    "president", "trump", "donald", "thank", "thanks", "please", "applause",
    "laughter", "inaudible", "audience", "reporter", "question", "mr", "mrs",
    "vice", "first", "lady", "folks", "everybody", "everyone", "nobody",
    "somebody", "something", "everything", "nothing", "today", "tonight",
    "year", "years", "time", "times", "day", "days", "done", "doing", "did",
    "don't", "didn't", "doesn't", "isn't", "wasn't", "we're", "they're",
    "it's", "that's", "there's", "i'm", "i've", "we've", "you'll", "we're",
    "gonna", "wanna", "gotta", "yeah", "yes", "okay", "ok", "oh", "ah",
    "percent", "number", "one", "two", "three", "four", "five", "million",
    "billion", "trillion", "administration", "white", "house", "remarks",
}


def _html_to_text(html: str) -> str:
    import html as _html
    t = re.sub(r"(?is)<script[^>]*>.*?</script>", " ", html or "")
    t = re.sub(r"(?is)<style[^>]*>.*?</style>", " ", t)
    t = re.sub(r"(?is)<[^>]+>", " ", t)
    t = _html.unescape(t)
    return re.sub(r"\s+", " ", t).strip()


def _count_phrase(text: str, phrase: str) -> int:
    if not text or not phrase:
        return 0
    return len(re.findall(r"\b" + re.escape(phrase) + r"\b", text, flags=re.I))


def _trump_snippet(text: str, phrase: str, window: int = 110) -> str:
    """Short stretch of the speech around the first phrase hit."""
    blob = text or ""
    if not blob:
        return ""
    if not phrase:
        return (blob[:220] + "…") if len(blob) > 220 else blob
    m = re.search(r"\b" + re.escape(phrase) + r"\b", blob, flags=re.I)
    if not m:
        return (blob[:220] + "…") if len(blob) > 220 else blob
    a = max(0, m.start() - int(window))
    b = min(len(blob), m.end() + int(window))
    chunk = blob[a:b].strip()
    if a:
        chunk = "…" + chunk
    if b < len(blob):
        chunk = chunk + "…"
    return chunk


def _speech_mentions(sp: dict, query: str) -> bool:
    q = (query or "").strip()
    if not q:
        return True
    blob = f"{sp.get('title') or ''} {sp.get('text') or ''}"
    return _count_phrase(blob, q) > 0


def _parse_dt(s):
    """Best-effort calendar day from RSS / GovInfo date strings."""
    if s is None or (isinstance(s, float) and not np.isfinite(s)):
        return None
    try:
        ts = pd.to_datetime(s, utc=True, errors="coerce")
    except Exception:
        ts = pd.NaT
    if pd.isna(ts):
        return None
    try:
        ts = ts.tz_convert(None)
    except Exception:
        try:
            ts = ts.tz_localize(None)
        except Exception:
            pass
    return ts.date()


def _in_date_range(day, start, end) -> bool:
    if day is None:
        return False
    if start and day < start:
        return False
    if end and day > end:
        return False
    return True


def _is_speechy(title: str, body: str = "", query: str = "") -> bool:
    """Keep remarks / addresses / Trump-quoted releases; drop proclamations."""
    t = (title or "").lower()
    skip = ("signed into law", "presidential message",
            "gold star", "fact sheet:", "congressional bill",
            "beatification", "birthday of the", "what they are saying")
    if t.startswith("first lady"):
        return False
    if any(s in t for s in skip):
        return False
    q = (query or "").strip()
    if q and (_count_phrase(title, q) or _count_phrase(body, q)):
        return True
    hints = ("remark", "speech", "address", "delivers", "delivered",
             "united nations", "press conference", "exchange with",
             "president trump at", "president trump delivers")
    if any(s in t for s in hints):
        return True
    if "president trump" in t or "president donald" in t:
        return True
    blob = (body or "")[:2500].lower()
    return "the president." in blob or "president trump said" in blob


def _trump_fetch_whitehouse(start=None, end=None, limit: int = 40,
                            query: str = "") -> list:
    """Live White House RSS — remarks + news, often hours old, not weeks."""
    import xml.etree.ElementTree as ET
    hdr = {"User-Agent": "Mozilla/5.0 (Money Weather Trump Effect)"}
    ns = {"content": "http://purl.org/rss/1.0/modules/content/"}
    feeds = (
        ("Live remarks", "https://www.whitehouse.gov/remarks/feed/"),
        ("White House news", "https://www.whitehouse.gov/news/feed/"),
        ("White House news", "https://www.whitehouse.gov/news/feed/?paged=2"),
        ("Briefings", "https://www.whitehouse.gov/briefings-statements/feed/"),
    )
    seen, out = set(), []
    for kind, url in feeds:
        try:
            r = requests.get(url, timeout=20, headers=hdr)
            r.raise_for_status()
            root = ET.fromstring(r.content)
        except Exception as e:
            _log_exc("trump_effect_whitehouse", e)
            continue
        for it in root.findall(".//item"):
            title = (it.findtext("title") or "").strip()
            link = (it.findtext("link") or "").strip()
            raw_date = (it.findtext("pubDate") or "").strip()
            enc = it.find("content:encoded", ns)
            raw = (enc.text if enc is not None and enc.text
                   else (it.findtext("description") or "")) or ""
            text = _html_to_text(raw)
            if not title or not link or link in seen:
                continue
            if not _is_speechy(title, text, query):
                continue
            day = _parse_dt(raw_date)
            if not _in_date_range(day, start, end):
                continue
            seen.add(link)
            out.append(dict(
                title=title, url=link,
                date=day.isoformat() if day else raw_date,
                day=day, kind=kind, text=text[:40000],
            ))
    out.sort(key=lambda x: x.get("day") or date.min, reverse=True)
    return out[:max(1, int(limit))]


def _trump_fetch_official(start=None, end=None, max_speeches: int = 8,
                          query: str = "") -> list:
    """Official Daily Compilation remarks from GovInfo (full transcripts, laggy)."""
    hdr = {"User-Agent": "Mozilla/5.0 (Money Weather Trump Effect)"}
    years = []
    if start and end:
        years = list(range(int(start.year), int(end.year) + 1))
    if not years:
        years = [date.today().year]
    q_extra = f" {(query or '').strip()}" if (query or "").strip() else ""
    scored = []
    for yr in years:
        r = requests.post(
            "https://www.govinfo.gov/wssearch/search",
            json={"query": f"collection:CPD publishdate:{yr} remarks{q_extra}",
                  "offset": 0, "pageSize": 50},
            timeout=25, headers=hdr)
        r.raise_for_status()
        for row in (r.json() or {}).get("resultSet") or []:
            fm = row.get("fieldMap") or {}
            title = str(fm.get("title") or row.get("line1") or "").strip()
            if not title.lower().startswith("remarks"):
                continue
            url = str(fm.get("url") or "").strip()
            pkg = str(fm.get("packageid") or "")
            m = re.search(r"(DCPD-20\d{2})(\d+)", pkg)
            rank = int(m.group(2)) if m else 0
            line2 = str(row.get("line2") or "")
            dm = re.search(
                r"(Monday|Tuesday|Wednesday|Thursday|Friday|"
                r"Saturday|Sunday),\s+([A-Za-z]+ \d{1,2}, \d{4})", line2)
            raw = dm.group(2) if dm else ""
            day = _parse_dt(raw)
            if not _in_date_range(day, start, end):
                continue
            if url:
                scored.append(dict(
                    title=title, url=url,
                    date=day.isoformat() if day else raw,
                    day=day, rank=rank, kind="Official transcript", text=""))
    scored.sort(key=lambda x: (x.get("day") or date.min, x.get("rank") or 0),
                reverse=True)
    out = []
    for item in scored[:max(1, int(max_speeches))]:
        try:
            p = requests.get(item["url"], timeout=20, headers=hdr)
            p.raise_for_status()
            item["text"] = _html_to_text(p.text)
        except Exception as e:
            _log_exc("trump_effect_official", e)
            item["text"] = ""
        out.append(item)
    return out


def _trump_score_words(speeches: list) -> pd.DataFrame:
    """Flag market-signal phrases and unusually repeated topics."""
    # longer phrases first so "rare earths" wins over "earth"
    lexicon = sorted(_TRUMP_MARKET, key=len, reverse=True)
    rows = []
    for sp in speeches:
        text = sp.get("text") or ""
        if len(text) < 80:
            continue
        used_spans = []
        low = text.lower()

        def _overlap(start, end):
            return any(not (end <= a or start >= b) for a, b in used_spans)

        for phrase in lexicon:
            for m in re.finditer(r"\b" + re.escape(phrase) + r"\b", low):
                if _overlap(m.start(), m.end()):
                    continue
                used_spans.append((m.start(), m.end()))
            n = _count_phrase(text, phrase)
            if n <= 0:
                continue
            rows.append(dict(
                Word=phrase, Count=n, Flag="Market signal",
                Why=_TRUMP_MARKET[phrase],
                Speech=sp.get("title") or "—",
                Date=sp.get("date") or "",
                Source=sp.get("url") or "",
                Kind=sp.get("kind") or "",
            ))

        tokens = re.findall(r"[A-Za-z][A-Za-z\-]{3,}", text)
        freq = {}
        for tok in tokens:
            key = tok.lower()
            if key in _TRUMP_STOP or key in _TRUMP_MARKET:
                continue
            if any(key in p.split() or key == p for p in _TRUMP_MARKET):
                continue
            freq[key] = freq.get(key, 0) + 1
        for word, n in freq.items():
            if n < 8:
                continue
            rows.append(dict(
                Word=word, Count=n, Flag="Repeated topic",
                Why="Said often in this speech — a theme, not filler",
                Speech=sp.get("title") or "—",
                Date=sp.get("date") or "",
                Source=sp.get("url") or "",
                Kind=sp.get("kind") or "",
            ))

    if not rows:
        return pd.DataFrame(columns=["Word", "Times said", "Speeches", "Flag",
                                     "Why", "Speech", "Date", "Source"])
    raw = pd.DataFrame(rows)
    # keep the strongest flag per word, sum counts, keep the speech with most hits
    raw["_pri"] = raw.Flag.map({"Market signal": 0, "Repeated topic": 1}).fillna(2)
    raw = raw.sort_values(["Word", "_pri", "Count"], ascending=[True, True, False])
    agg = (raw.groupby("Word", as_index=False)
           .agg(**{
               "Times said": ("Count", "sum"),
               "Speeches": ("Speech", "nunique"),
               "Flag": ("Flag", "first"),
               "Why": ("Why", "first"),
               "Speech": ("Speech", "first"),
               "Date": ("Date", "first"),
               "Source": ("Source", "first"),
           }))
    keep = (agg.Flag == "Market signal") | (agg["Times said"] >= 8)
    agg = (agg[keep].sort_values(["Flag", "Times said"],
                                 ascending=[True, False])
           .head(80).reset_index(drop=True))
    return agg


def _trump_search_row(speeches: list, query: str) -> pd.DataFrame:
    """One chart row for the searched phrase — same columns as the scan."""
    q = (query or "").strip()
    if not q:
        return pd.DataFrame()
    hits, total, snippet = [], 0, ""
    for sp in speeches:
        n = _count_phrase(sp.get("text") or "", q)
        if n <= 0:
            n = _count_phrase(sp.get("title") or "", q)
        if n <= 0:
            continue
        total += n
        hits.append((n, sp))
        if not snippet:
            snippet = _trump_snippet(sp.get("text") or "", q)
    if total <= 0:
        return pd.DataFrame()
    hits.sort(key=lambda x: x[0], reverse=True)
    top = hits[0][1]
    key = q.lower()
    flag = "Market signal" if key in _TRUMP_MARKET else "Search hit"
    why = _TRUMP_MARKET.get(key, f"Matches your search “{q}”")
    return pd.DataFrame([{
        "Word": q,
        "Times said": int(total),
        "Speeches": len(hits),
        "Flag": flag,
        "Why": why,
        "Speech": top.get("title") or "—",
        "Date": top.get("date") or "",
        "Source": top.get("url") or "",
        "Snippet": snippet,
    }])


def trump_effect_scan(max_speeches: int = 12, start=None, end=None,
                      query: str = "") -> tuple:
    """Pull Trump remarks in [start, end] (defaults: last 14 days).

    White House RSS is the live path (same-day posts). GovInfo CPD
    transcripts backfill older dates — that archive often lags weeks.
    When query is set, keep only sources that mention the keyword/phrase
    and return the same word chart for those speeches.

    Returns (words_df, speeches_df, meta).
    """
    today = date.today()
    if end is None:
        end = today
    if start is None:
        start = end - timedelta(days=14)
    if isinstance(start, str):
        start = date.fromisoformat(start[:10])
    if isinstance(end, str):
        end = date.fromisoformat(end[:10])
    if start > end:
        start, end = end, start
    q = (query or "").strip()

    speeches, errors, seen = [], [], set()

    def _take(items):
        for s in items or []:
            u = str(s.get("url") or "")
            if not u or u in seen:
                continue
            seen.add(u)
            speeches.append(s)

    pool = max(int(max_speeches) * 2, 20)
    if q:
        pool = max(pool, 40)
    try:
        _take(_trump_fetch_whitehouse(
            start, end, limit=pool, query=q))
    except Exception as e:
        _log_exc("trump_effect_scan.whitehouse", e)
        errors.append(f"White House live feed: {e}")
    try:
        need = 20 if q else max(4, int(max_speeches) - len(speeches))
        _take(_trump_fetch_official(
            start, end, max_speeches=need, query=q))
    except Exception as e:
        _log_exc("trump_effect_scan.official", e)
        errors.append(f"Official transcripts: {e}")

    speeches.sort(key=lambda x: x.get("day") or date.min, reverse=True)
    if q:
        speeches = [s for s in speeches if _speech_mentions(s, q)]
        cap = max(int(max_speeches) * 2, 20)
        speeches = speeches[:cap]
    else:
        speeches = speeches[:max(1, int(max_speeches))]
    words = _trump_score_words(speeches)
    if q:
        hit = _trump_search_row(speeches, q)
        if not hit.empty:
            if isinstance(words, pd.DataFrame) and not words.empty:
                words = words.copy()
                if "Snippet" not in words.columns:
                    words["Snippet"] = ""
                mask = words.Word.astype(str).str.lower() == q.lower()
                words = words.loc[~mask]
                words = pd.concat([hit, words], ignore_index=True)
            else:
                words = hit
        if isinstance(words, pd.DataFrame) and not words.empty:
            keep_q = (words.Flag.isin(["Market signal", "Search hit"])
                      | (words.Word.astype(str).str.lower() == q.lower()))
            words = words.loc[keep_q].reset_index(drop=True)
    sp_rows = []
    for s in speeches:
        row = dict(Speech=s.get("title"), Date=s.get("date"),
                   Kind=s.get("kind"), Source=s.get("url"),
                   Chars=len(s.get("text") or ""))
        if q:
            n = _count_phrase(s.get("text") or "", q)
            if n <= 0:
                n = _count_phrase(s.get("title") or "", q)
            row["Hits"] = int(n)
            row["Snippet"] = _trump_snippet(s.get("text") or "", q)
        sp_rows.append(row)
    sp_df = pd.DataFrame(sp_rows)
    days = [s.get("day") for s in speeches if s.get("day")]
    meta = dict(
        n_speeches=len(speeches),
        n_with_text=sum(1 for s in speeches if len(s.get("text") or "") > 80),
        newest=max(days).isoformat() if days else "",
        start=start.isoformat(), end=end.isoformat(),
        query=q, errors=errors)
    return words, sp_df, meta


def ticker_stats(df: pd.DataFrame) -> dict:
    """IGNITION-style indicator pack from an OHLCV (or Close-only) frame."""
    c = df["Close"].dropna()
    out = {"price": float(c.iloc[-1])}
    for label, n in (("r5", 5), ("r21", 21), ("r63", 63)):
        out[label] = float(c.iloc[-1] / c.iloc[-n - 1] - 1) if len(c) > n else np.nan
    d = c.diff()
    up = d.clip(lower=0).ewm(alpha=1 / 14, min_periods=14).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / 14, min_periods=14).mean()
    rsi = 100 - 100 / (1 + up / dn.replace(0, np.nan))
    out["rsi"] = float(rsi.iloc[-1]) if rsi.notna().any() else np.nan
    out["sma20"] = float(c.tail(20).mean())
    out["sma50"] = float(c.tail(50).mean()) if len(c) >= 50 else np.nan
    out["vol21"] = float(c.pct_change().tail(21).std() * np.sqrt(252))
    lo, hi = float(c.tail(63).min()), float(c.tail(63).max())
    out["rangepos"] = (out["price"] - lo) / (hi - lo) if hi > lo else np.nan
    if "Volume" in df and df["Volume"].notna().any():
        v = df["Volume"].fillna(0)
        out["rvol"] = float(v.tail(5).mean() / max(v.tail(63).mean(), 1))
    else:
        out["rvol"] = np.nan
    return out


def apply_live_last(df: pd.DataFrame, px: float) -> pd.DataFrame:
    """Patch today's candle (or append one) so the chart last print matches
    the live quote. Does not rewrite yesterday's bar with today's price."""
    if df is None or df.empty:
        return df
    try:
        px = float(px)
    except Exception:
        return df
    if not np.isfinite(px) or px <= 0:
        return df
    out = df.copy()
    try:
        today = pd.Timestamp.now(tz="US/Eastern").tz_localize(None).normalize()
    except Exception:
        today = pd.Timestamp.now().normalize()
    last = pd.Timestamp(out.index[-1])
    try:
        last = last.tz_localize(None)
    except TypeError:
        try:
            last = last.tz_convert("US/Eastern").tz_localize(None)
        except Exception:
            pass
    except Exception:
        pass
    last = last.normalize()
    if "Close" not in out.columns:
        return df
    out = out.astype({c: float for c in out.columns if c in ("Open", "High", "Low", "Close", "Volume")
                      and c in out.columns})

    def _set_bar(i):
        out.iat[i, out.columns.get_loc("Close")] = px
        if "High" in out.columns:
            try:
                hi = float(out["High"].iloc[i])
            except Exception:
                hi = px
            out.iat[i, out.columns.get_loc("High")] = max(hi if np.isfinite(hi) else px, px)
        if "Low" in out.columns:
            try:
                lo = float(out["Low"].iloc[i])
            except Exception:
                lo = px
            if not np.isfinite(lo):
                lo = px
            out.iat[i, out.columns.get_loc("Low")] = min(lo, px)

    if last == today:
        _set_bar(-1)
        return out
    if last > today:
        return out
    prev_c = float(out["Close"].iloc[-1])
    row = {c: np.nan for c in out.columns}
    row["Close"] = px
    if "Open" in out.columns:
        row["Open"] = prev_c if np.isfinite(prev_c) else px
    if "High" in out.columns:
        row["High"] = max(prev_c if np.isfinite(prev_c) else px, px)
    if "Low" in out.columns:
        row["Low"] = min(prev_c if np.isfinite(prev_c) else px, px)
    if "Volume" in out.columns:
        row["Volume"] = 0.0
    extra = pd.DataFrame([row], index=[today])
    return pd.concat([out, extra])


def fastest_followers(node_symbol: str, node_closes: pd.DataFrame,
                      top: int = 5) -> pd.DataFrame:
    """Which individual stocks (from the nightly dump) historically follow
    this node's moves the fastest? Score = corr(node 5d move at t,
    stock 5d move at t+5) — a lagged response, not just same-day beta."""
    panel, tickers, sectors, mdv, dts = load_dump_panel()
    C = panel["c"]
    node = node_closes[node_symbol].dropna()
    node.index = pd.to_datetime(node.index).tz_localize(None)
    common = dts.intersection(node.index)
    if len(common) < 120:
        return pd.DataFrame()
    n_ix = {d: i for i, d in enumerate(dts)}
    rows_ix = np.array([n_ix[d] for d in common])
    Cc = C[rows_ix]
    nd = node.reindex(common).values
    node_r5 = nd[5:] / nd[:-5] - 1.0                    # node 5d move at t
    stk_r5 = Cc[5:] / Cc[:-5] - 1.0                     # stock 5d move
    x = node_r5[:-5]                                    # node move at t
    y = stk_r5[5:]                                      # stock move at t+5
    ok = (mdv >= 2e6) & np.isfinite(Cc[-1]) & (Cc[-1] >= 3.0)
    xm = x - np.nanmean(x)
    ym = y - np.nanmean(y, axis=0)
    with np.errstate(invalid="ignore", divide="ignore"):
        corr = np.nansum(xm[:, None] * ym, axis=0) / (
            np.sqrt(np.nansum(xm ** 2) * np.nansum(ym ** 2, axis=0)))
        beta = np.nansum(xm[:, None] * ym, axis=0) / np.nansum(xm ** 2)
    corr = np.where(ok, corr, np.nan)
    idx = np.argsort(-np.nan_to_num(corr, nan=-9))[:top]
    return pd.DataFrame({
        "Ticker": tickers[idx], "Sector": sectors[idx],
        "FollowCorr": corr[idx].round(2), "Beta": beta[idx].round(2),
        "Price": Cc[-1][idx].round(2),
    })


def _positive_px(v) -> float:
    try:
        p = float(v)
    except Exception:
        return float("nan")
    return p if np.isfinite(p) and p > 0 else float("nan")


def _snap_px(snap) -> float:
    """Best last print from an Alpaca stock/crypto snapshot payload."""
    if not isinstance(snap, dict):
        return float("nan")
    trade = snap.get("latestTrade") or {}
    p = _positive_px(trade.get("p") if isinstance(trade, dict) else None)
    if np.isfinite(p):
        return p
    for bar_key in ("minuteBar", "dailyBar", "prevDailyBar"):
        bar = snap.get(bar_key) or {}
        p = _positive_px(bar.get("c") if isinstance(bar, dict) else None)
        if np.isfinite(p):
            return p
    quote = snap.get("latestQuote") or {}
    if isinstance(quote, dict):
        bp, ap = _positive_px(quote.get("bp")), _positive_px(quote.get("ap"))
        if np.isfinite(bp) and np.isfinite(ap):
            return (bp + ap) / 2.0
        p = ap if np.isfinite(ap) else bp
        if np.isfinite(p):
            return p
    return float("nan")


def _alpaca_snapshot_request(url: str, params: dict, headers: dict, timeout: int = 12):
    """One snapshot GET with a single retry on timeout / 429."""
    last = None
    for attempt in range(2):
        try:
            r = requests.get(url, params=params, headers=headers, timeout=timeout)
            last = r
            if r.status_code == 200:
                return r
            if r.status_code == 429 and attempt == 0:
                try:
                    import time as _t
                    _t.sleep(0.7)
                except Exception:
                    pass
                continue
            break
        except Exception:
            if attempt == 0:
                try:
                    import time as _t
                    _t.sleep(0.4)
                except Exception:
                    pass
                continue
            return None
    return last


def alpaca_prices(tickers: list, chunk: int = 80) -> dict:
    """Fresh prices via Alpaca batch snapshots. {} without keys/network.

    Stocks use the IEX snapshot (last trade → minute bar → daily bar → quote).
    Crypto uses the crypto snapshot endpoint. Indices like ^VIX are skipped
    (Yahoo fills those). Requests are chunked so a long watchlist cannot
    blow the URL limit and come back empty.
    """
    tickers = [str(t).strip().upper() for t in (tickers or []) if str(t).strip()]
    if not tickers:
        return {}
    cryptos = [t for t in tickers if t in CRYPTO_MAP]
    stocks = [t for t in tickers if t not in CRYPTO_MAP and not t.startswith("^")]
    if len(stocks) > chunk:
        out = {}
        for i in range(0, len(stocks), chunk):
            try:
                extra = cryptos if i == 0 else []
                out.update(alpaca_prices(stocks[i:i + chunk] + extra, chunk=chunk))
            except Exception:
                continue
        return out
    kid, sec = _alpaca_key_pair()
    if not kid:
        return {}
    hdr = {"APCA-API-KEY-ID": kid, "APCA-API-SECRET-KEY": sec}
    out = {}
    if stocks:
        try:
            r = _alpaca_snapshot_request(
                "https://data.alpaca.markets/v2/stocks/snapshots",
                {"symbols": ",".join(stocks), "feed": "iex"}, hdr)
            if r is not None and r.status_code == 200:
                for tk, snap in (r.json() or {}).items():
                    p = _snap_px(snap)
                    if np.isfinite(p):
                        out[str(tk).strip().upper()] = p
        except Exception as e:
            _log_exc("alpaca_prices.stocks", e)
    if cryptos:
        unmap = {v: k for k, v in CRYPTO_MAP.items()}
        try:
            r = _alpaca_snapshot_request(
                "https://data.alpaca.markets/v1beta3/crypto/us/snapshots",
                {"symbols": ",".join(CRYPTO_MAP[t] for t in cryptos)}, hdr)
            if r is not None and r.status_code == 200:
                for tk, snap in (r.json() or {}).items():
                    p = _snap_px(snap)
                    if np.isfinite(p):
                        out[unmap.get(tk, str(tk).strip().upper())] = p
        except Exception as e:
            _log_exc("alpaca_prices.crypto", e)
    return out


def _coerce_earn_date(val) -> date | None:
    """Yahoo/Nasdaq earnings stamps → America/New_York calendar date."""
    if val is None or (isinstance(val, float) and not np.isfinite(val)):
        return None
    if isinstance(val, (list, tuple, pd.Series, np.ndarray)):
        got = [_coerce_earn_date(v) for v in val]
        got = [d for d in got if d is not None]
        return min(got) if got else None
    if isinstance(val, datetime) and not isinstance(val, pd.Timestamp):
        val = pd.Timestamp(val)
    if isinstance(val, date) and not isinstance(val, datetime):
        return val
    if isinstance(val, (int, float, np.integer, np.floating)):
        x = float(val)
        if x > 10_000_000_000:
            x /= 1000.0
        try:
            ts = pd.Timestamp(x, unit="s", tz="UTC")
            return ts.tz_convert("America/New_York").date()
        except Exception:
            return None
    ts = pd.to_datetime(val, errors="coerce")
    if pd.isna(ts):
        return None
    if getattr(ts, "tzinfo", None) is None:
        if (getattr(ts, "hour", 0), getattr(ts, "minute", 0),
                getattr(ts, "second", 0)) == (0, 0, 0):
            return ts.date()
        try:
            ts = ts.tz_localize("America/New_York")
        except Exception:
            return ts.date()
    try:
        ts = ts.tz_convert("America/New_York")
    except Exception:
        pass
    try:
        return ts.date()
    except Exception:
        return None


def _nasdaq_api(path: str, timeout: int = 12):
    """JSON `data` blob from Nasdaq's public analyst/company API, or None."""
    try:
        r = requests.get(
            "https://api.nasdaq.com" + path,
            timeout=timeout,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                "Accept": "application/json, text/plain, */*",
                "Accept-Language": "en-US,en;q=0.9",
                "Origin": "https://www.nasdaq.com",
                "Referer": "https://www.nasdaq.com/",
            },
        )
        if r.status_code != 200:
            return None
        return (r.json() or {}).get("data")
    except Exception as e:
        _log_exc(f"nasdaq_api.{path}", e)
        return None


def _nasdaq_earnings_date(tk: str) -> date | None:
    """Nasdaq analyst earnings-date page. Confirmed print when Yahoo is quiet."""
    tk = str(tk or "").strip().upper()
    if not tk or tk.endswith("-USD") or "/" in tk:
        return None
    data = _nasdaq_api(f"/api/analyst/{tk}/earnings-date")
    if not data:
        return None
    blob = " ".join(str(data.get(k) or "") for k in ("announcement", "reportText"))
    m = re.search(r"([A-Z][a-z]{2} \d{1,2}, \d{4})", blob)
    if m:
        return _coerce_earn_date(m.group(1))
    m = re.search(r"(\d{1,2}/\d{1,2}/\d{4})", blob)
    if m:
        return _coerce_earn_date(m.group(1))
    return None


def _earn_disk_path() -> str:
    return os.path.join(_mw_data_dir(), "earnings_dates.json")


_EARN_DISK_MEM = {"path": None, "mt": None, "bag": {}}


def _earn_disk_load() -> dict:
    path = _earn_disk_path()
    if not os.path.isfile(path):
        _EARN_DISK_MEM.update(path=path, mt=None, bag={})
        return {}
    try:
        mt = os.path.getmtime(path)
    except OSError:
        return {}
    if _EARN_DISK_MEM.get("path") == path and _EARN_DISK_MEM.get("mt") == mt:
        return _EARN_DISK_MEM["bag"]
    try:
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
        bag = raw if isinstance(raw, dict) else {}
    except Exception:
        bag = {}
    _EARN_DISK_MEM.update(path=path, mt=mt, bag=bag)
    return bag


def _earn_disk_get(tk: str) -> date | None:
    rec = _earn_disk_load().get(str(tk or "").strip().upper()) or {}
    return _coerce_earn_date(rec.get("date") if isinstance(rec, dict) else rec)


def _earn_disk_put(tk: str, d: date) -> None:
    tk = str(tk or "").strip().upper()
    if not tk or d is None:
        return
    try:
        bag = dict(_earn_disk_load())
        bag[tk] = {"date": d.isoformat(),
                   "saved": _ny_calendar_date().isoformat()}
        path = _earn_disk_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(bag, f, indent=0)
        os.replace(tmp, path)
        try:
            mt = os.path.getmtime(path)
        except OSError:
            mt = None
        _EARN_DISK_MEM.update(path=path, mt=mt, bag=bag)
    except Exception as e:
        _log_exc("earn_disk_put", e)


# Nightly dump: PascalCase on the record, camelCase inside _analyzer.
# Yahoo leftovers (timestamps / earningsDate lists) still appear on older rows.
_DUMP_EARN_CONFIRMED = (
    "EarningsDate", "earningsDate",
    "earningsTimestampStart", "earningsTimestamp",
    "EarningsDateEnd", "earningsDateEnd", "earningsTimestampEnd",
)
_DUMP_EARN_ESTIMATE = ("EarningsDateEstimate", "earningsDateEstimate")
_DUMP_EARN_KEYS = _DUMP_EARN_CONFIRMED + _DUMP_EARN_ESTIMATE


def _earn_vals(val):
    """Flatten dump/Yahoo earnings fields (scalar, list, or nested list)."""
    if val is None:
        return
    if isinstance(val, (list, tuple, pd.Series, np.ndarray)):
        for v in val:
            yield from _earn_vals(v)
        return
    yield val


def _earn_from_dump_rec(rec: dict, today: date | None = None) -> date | None:
    if not isinstance(rec, dict):
        return None
    if today is None:
        today = _ny_calendar_date()
    pack = rec.get("_analyzer") if isinstance(rec.get("_analyzer"), dict) else {}
    confirmed, estimates = [], []
    for src in (pack, rec):
        for k in _DUMP_EARN_CONFIRMED:
            for v in _earn_vals(src.get(k)):
                d = _coerce_earn_date(v)
                if d is not None and d >= today:
                    confirmed.append(d)
        for k in _DUMP_EARN_ESTIMATE:
            for v in _earn_vals(src.get(k)):
                d = _coerce_earn_date(v)
                if d is not None and d >= today:
                    estimates.append(d)
    if confirmed:
        return min(confirmed)
    if estimates:
        return min(estimates)
    return None


def _dump_earnings_date(tk: str) -> date | None:
    return _earn_from_dump_rec(_dump_record(tk) or {})


def _dump_earn_dates_for(tickers) -> dict:
    """Next dump earnings date for each ticker. No Yahoo."""
    want = []
    seen = set()
    for raw in tickers or []:
        tk = str(raw or "").strip().upper()
        if tk and tk not in seen:
            seen.add(tk)
            want.append(tk)
    if not want:
        return {}
    try:
        raw = _dump_records_cache() or {}
    except Exception as e:
        _log_exc("dump_earn_dates_for", e)
        raw = {}
    today = _ny_calendar_date()
    out = {}
    for tk in want:
        ed = _earn_from_dump_rec(raw.get(tk) or {}, today)
        if ed is not None:
            out[tk] = ed
    return out


def _earn_iso_map(dates: dict) -> dict:
    iso = {}
    for tk, ed in (dates or {}).items():
        if hasattr(ed, "isoformat"):
            iso[str(tk).strip().upper()] = ed.isoformat()
        elif ed is not None:
            iso[str(tk).strip().upper()] = str(ed)
    return iso


_EARN_CAL_DAYS = 60
_EARN_CAL_MEM = {"path": None, "mt": None, "map": {}, "saved": None, "through": None}


def _earn_cal_path() -> str:
    return os.path.join(_mw_data_dir(), "earnings_calendar.json")


def _earn_cal_load_file() -> dict:
    path = _earn_cal_path()
    if not os.path.isfile(path):
        return {}
    try:
        mt = os.path.getmtime(path)
    except OSError:
        return {}
    if (_EARN_CAL_MEM.get("path") == path and _EARN_CAL_MEM.get("mt") == mt
            and _EARN_CAL_MEM.get("map") is not None):
        return _EARN_CAL_MEM["map"]
    try:
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
    except Exception:
        raw = {}
    dates = (raw or {}).get("dates") if isinstance(raw, dict) else {}
    out = {}
    if isinstance(dates, dict):
        for tk, val in dates.items():
            d = _coerce_earn_date(val)
            if d is not None:
                out[str(tk).strip().upper()] = d
    _EARN_CAL_MEM.update(
        path=path, mt=mt, map=out,
        saved=_coerce_earn_date((raw or {}).get("saved")),
        through=_coerce_earn_date((raw or {}).get("through")))
    return out


def _earn_cal_save(dates: dict, saved: date, through: date) -> None:
    path = _earn_cal_path()
    payload = {
        "saved": saved.isoformat(),
        "through": through.isoformat(),
        "dates": {tk: d.isoformat() for tk, d in sorted(dates.items())},
    }
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=0)
        os.replace(tmp, path)
        try:
            mt = os.path.getmtime(path)
        except OSError:
            mt = None
        _EARN_CAL_MEM.update(path=path, mt=mt, map=dict(dates),
                             saved=saved, through=through)
    except Exception as e:
        _log_exc("earn_cal_save", e)


def _nasdaq_calendar_day(day: date):
    """Rows for one calendar day, or None when Nasdaq does not answer."""
    data = _nasdaq_api(f"/api/calendar/earnings?date={day.isoformat()}", timeout=4)
    if not isinstance(data, dict):
        return None
    rows = data.get("rows")
    return rows if isinstance(rows, list) else []


def _refresh_nasdaq_earn_calendar(days: int = _EARN_CAL_DAYS) -> dict:
    """One Nasdaq calendar pull for the next `days` weekdays. Cached on disk."""
    today = _ny_calendar_date()
    through = today + timedelta(days=int(days))
    fetch = []
    d = today
    while d <= through:
        if d.weekday() < 5:
            fetch.append(d)
        d += timedelta(days=1)
    out = {}
    if not fetch:
        return out

    def _one(day):
        hits = []
        rows = None
        try:
            rows = _nasdaq_calendar_day(day)
            for row in rows or []:
                tk = str((row or {}).get("symbol") or "").strip().upper()
                if tk:
                    hits.append(tk)
        except Exception as e:
            _log_exc(f"nasdaq_cal.{day}", e)
            rows = None
        return day, hits, rows is not None

    try:
        from concurrent.futures import ThreadPoolExecutor, as_completed
        # Nasdaq drops parallel bursts; two workers stay under the radar.
        # A run of failed days means the calendar is down — stop instead of
        # waiting out every remaining weekday.
        with ThreadPoolExecutor(max_workers=2) as pool:
            futs = [pool.submit(_one, day) for day in fetch]
            misses = 0
            for fut in as_completed(futs):
                try:
                    day, hits, ok = fut.result()
                except Exception:
                    ok = False
                    hits = []
                    day = None
                if not ok:
                    misses += 1
                    if misses >= 4:
                        for pending in futs:
                            pending.cancel()
                        break
                    continue
                misses = 0
                for tk in hits:
                    prev = out.get(tk)
                    if prev is None or day < prev:
                        out[tk] = day
    except Exception as e:
        _log_exc("nasdaq_cal.refresh", e)
    if out:
        _earn_cal_save(out, today, through)
    return out


def _kick_earn_cal_refresh() -> None:
    """Fill the calendar on a daemon thread — scans must not wait on Nasdaq."""
    import threading
    lock = _EARN_CAL_MEM.get("lock")
    if lock is None:
        lock = threading.Lock()
        _EARN_CAL_MEM["lock"] = lock
    with lock:
        if _EARN_CAL_MEM.get("running"):
            return
        _EARN_CAL_MEM["running"] = True

    def _run():
        try:
            _refresh_nasdaq_earn_calendar()
        except Exception as e:
            _log_exc("earn_cal.thread", e)
        finally:
            _EARN_CAL_MEM["running"] = False

    threading.Thread(target=_run, daemon=True, name="mw-earn-cal").start()


def _earn_calendar_map() -> dict:
    """Cached Nasdaq calendar. Never blocks a scan on a network round-trip."""
    today = _ny_calendar_date()
    have = _earn_cal_load_file() or {}
    saved = _EARN_CAL_MEM.get("saved")
    through = _EARN_CAL_MEM.get("through")
    fresh = (saved == today and through is not None
             and through >= today + timedelta(days=14) and have)
    if not fresh:
        _kick_earn_cal_refresh()
    return have


def _earnings_dates_local(tickers: list) -> tuple:
    """Dump + disk + Nasdaq calendar. No per-ticker Yahoo. Returns (dates, missing)."""
    want = []
    seen = set()
    for raw in tickers or []:
        tk = str(raw or "").strip().upper()
        if tk and tk not in seen:
            seen.add(tk)
            want.append(tk)
    if not want:
        return {}, []
    disk = _earn_disk_load()
    today = _ny_calendar_date()
    dump = _dump_earn_dates_for(want)
    cal = None
    out = {}
    need = []
    for tk in want:
        ed = dump.get(tk)
        if ed is None:
            rec = disk.get(tk)
            if rec:
                ed = _coerce_earn_date(rec.get("date") if isinstance(rec, dict) else rec)
                if ed is not None and ed < today:
                    ed = None
        if ed is None:
            if cal is None:
                try:
                    cal = _earn_calendar_map() or {}
                except Exception as e:
                    _log_exc("earn_calendar_map", e)
                    cal = {}
            ed = cal.get(tk)
        if ed is not None:
            out[tk] = ed
        else:
            need.append(tk)
    return out, need


def _yahoo_next_earnings(tk: str, tobj=None) -> date | None:
    """Next print from Yahoo calendar, then quote timestamps, then history."""
    os.environ.setdefault("YF_DISABLE_CURL_CFFI", "1")
    today = _ny_calendar_date()
    found: list[date] = []
    if _yahoo_cooling():
        return None

    def _keep(val) -> None:
        d = _coerce_earn_date(val)
        if d is not None and d >= today:
            found.append(d)

    if tobj is None:
        try:
            import yfinance as yf
            tobj = _yf_call(lambda s=tk: yf.Ticker(s))
        except Exception as e:
            _log_exc(f"yahoo_earnings.ticker.{tk}", e)
            tobj = None
    if tobj is not None:
        try:
            cal = _yf_call(lambda t=tobj: t.calendar)
            if isinstance(cal, dict):
                _keep(cal.get("Earnings Date") or cal.get("earningsDate"))
            elif isinstance(cal, pd.DataFrame) and not cal.empty:
                for lbl in ("Earnings Date", "earningsDate"):
                    if lbl in cal.index:
                        _keep(cal.loc[lbl].iloc[0])
                        break
        except Exception as e:
            _log_exc(f"yahoo_earnings.calendar.{tk}", e)
            if _yahoo_cooling():
                return min(found) if found else None
        if found:
            return min(found)
        try:
            info = _yf_call(lambda t=tobj: t.info or {}) or {}
            for k in ("earningsTimestampStart", "earningsTimestamp",
                      "earningsTimestampEnd"):
                _keep(info.get(k))
        except Exception as e:
            _log_exc(f"yahoo_earnings.info.{tk}", e)
            if _yahoo_cooling():
                return min(found) if found else None
        if found:
            return min(found)
        try:
            ed = _yf_call(lambda t=tobj: t.earnings_dates)
            if ed is not None and not getattr(ed, "empty", True):
                idx = ed.index
                if getattr(idx, "tz", None) is not None:
                    idx = idx.tz_convert("America/New_York")
                for v in idx:
                    _keep(v)
        except Exception as e:
            _log_exc(f"yahoo_earnings.dates.{tk}", e)
    return min(found) if found else None


def resolve_earnings_date(ticker: str, tobj=None) -> date | None:
    """Next earnings date: nightly dump, disk, Nasdaq, then Yahoo."""
    tk = str(ticker or "").strip().upper()
    if not tk:
        return None
    today = _ny_calendar_date()
    ed = None
    try:
        ed = _dump_earnings_date(tk)
    except Exception as e:
        _log_exc(f"resolve_earnings.dump.{tk}", e)
    if ed is None:
        try:
            ed = _earn_disk_get(tk)
        except Exception as e:
            _log_exc(f"resolve_earnings.disk.{tk}", e)
    if ed is None:
        try:
            ed = _nasdaq_earnings_date(tk)
        except Exception as e:
            _log_exc(f"resolve_earnings.nasdaq.{tk}", e)
    if ed is None and not _yahoo_cooling():
        try:
            ed = _yahoo_next_earnings(tk, tobj=tobj)
        except Exception as e:
            _log_exc(f"resolve_earnings.yahoo.{tk}", e)
    if ed is not None and ed >= today:
        _earn_disk_put(tk, ed)
        return ed
    if ed is not None:
        return ed
    return _earn_disk_get(tk)


def upcoming_earnings(tickers: list) -> dict:
    """{TICKER: next earnings date}. Yahoo calendar first, Nasdaq fallback."""
    out = {}
    for raw in tickers or []:
        tk = str(raw or "").strip().upper()
        if not tk:
            continue
        ed = resolve_earnings_date(tk)
        if ed is not None:
            out[tk] = ed
    return out


def watchlist_earnings_dates(tickers: list, live: bool = True) -> dict:
    """ISO earnings dates. Disk + dump first; live Yahoo only for holes when live=True."""
    out, need = _earnings_dates_local(tickers)
    if live and need:
        try:
            got = upcoming_earnings(need)
            out.update(got or {})
        except Exception as e:
            _log_exc("wl_earn.live", e)
    return _earn_iso_map(out)


def scan_earnings_dates(tickers: list) -> dict:
    """ISO earnings dates for a generated scan list. Dump + disk only — no Yahoo."""
    out, _need = _earnings_dates_local(tickers)
    return _earn_iso_map(out)


def _finite_num(v):
    if v is None or v == "" or v == "--":
        return None
    try:
        f = float(v)
        return f if np.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _health_pick(pack: dict, *keys):
    for k in keys:
        f = _finite_num((pack or {}).get(k))
        if f is not None:
            return f
    return None


def _health_grade(v, hi, lo, invert=False):
    """1 / 0.5 / 0 matching az_tag (or az_tag_inv when invert=True)."""
    if v is None:
        return None
    try:
        fv = float(v)
    except (TypeError, ValueError):
        return None
    if not np.isfinite(fv):
        return None
    if invert:
        if fv >= hi:
            return 0.0
        if fv >= lo:
            return 0.5
        return 1.0
    if fv >= hi:
        return 1.0
    if fv >= lo:
        return 0.5
    return 0.0


def watchlist_health_rows(tickers: list) -> dict:
    """Financial Health + Piotroski from the nightly dump, keyed by ticker.

    Thresholds match the Stock Lookup Financial Health chart and Piotroski tag.
    """
    fa = None
    ix = {}
    try:
        fa = dump_fundamentals_all()
        _p, tks, _s, _m, _d = load_dump_panel()
        ix = {str(t).strip().upper(): i for i, t in enumerate(tks)}
    except Exception as e:
        _log_exc("watchlist_health.dump", e)
        fa, ix = None, {}

    out = {}
    for raw in tickers or []:
        tk = str(raw or "").strip().upper()
        if not tk:
            continue
        rec = {}
        try:
            rec = _dump_record(tk) or {}
        except Exception:
            rec = {}
        pack = {}
        try:
            pack = dump_analyzer_pack(tk) or {}
        except Exception:
            pack = {}
        if not pack and isinstance(rec.get("_analyzer"), dict):
            pack = rec.get("_analyzer") or {}

        def _fund_val(field):
            if fa is None:
                return None
            j = ix.get(tk)
            if j is None:
                return None
            arr = (fa or {}).get(field)
            if arr is None or j >= len(arr):
                return None
            return _finite_num(arr[j])

        gm = _health_pick(pack, "_gross_margin", "grossMargins")
        if gm is None:
            gm = _finite_num(rec.get("GrossMargin"))
        roic = _health_pick(pack, "_scan_roic")
        if roic is None:
            roic = _finite_num(rec.get("ROIC"))
        if roic is None:
            roic = _fund_val("ROIC")
        opm = _health_pick(pack, "_op_margin", "operatingMargins")
        cfm = _health_pick(pack, "_cf_margin")
        fcfm = _health_pick(pack, "_fcf_margin")
        pm = _health_pick(pack, "profitMargins")
        roe = _health_pick(pack, "returnOnEquity")
        roa = _health_pick(pack, "returnOnAssets")
        de = _health_pick(pack, "debtToEquity")
        cr = _health_pick(pack, "currentRatio")
        roce = _health_pick(pack, "_roce")
        pio = _health_pick(pack, "_scan_piotroski")
        if pio is None:
            pio = _fund_val("Piotroski")
        grades = []
        for v, hi, lo, inv in (
            (roce, 0.15, 0.08, False),
            (roic, 0.15, 0.08, False),
            (gm, 0.50, 0.30, False),
            (opm, 0.15, 0.05, False),
            (cfm, 0.15, 0.08, False),
            (fcfm, 0.10, 0.05, False),
            (pm, 0.15, 0.05, False),
            (roe, 0.15, 0.08, False),
            (roa, 0.08, 0.04, False),
            (de, 150, 80, True),
            (cr, 1.5, 1.0, False),
            (pio, 7, 5, False),
        ):
            g = _health_grade(v, hi, lo, invert=inv)
            if g is not None:
                grades.append(g)
        if grades:
            score = float(sum(grades) / len(grades))
            if score >= 0.67:
                label = "Strong"
            elif score >= 0.40:
                label = "OK"
            else:
                label = "Weak"
        else:
            score = None
            label = "—"
        out[tk] = {
            "health": label,
            "score": score,
            "pio": pio,
            "roce": roce,
            "roic": roic,
            "gm": gm,
            "opm": opm,
            "cfm": cfm,
            "fcfm": fcfm,
            "pm": pm,
            "roe": roe,
            "roa": roa,
            "de": de,
            "cr": cr,
        }
    return out


def health_cell_text(h) -> str:
    """Watchlist Health/Piotroski cell: bar + Strong/OK/Weak + · 5/9."""
    if not isinstance(h, dict):
        return "—"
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


def _cs_ema_series(x, span: int) -> np.ndarray:
    """adjust=False EMA, carrying through gaps the way pandas does."""
    x = np.asarray(x, dtype=float)
    n = len(x)
    out = np.full(n, np.nan)
    if n == 0 or span <= 0:
        return out
    alpha = 2.0 / (float(span) + 1.0)
    e = np.nan
    for i in range(n):
        v = x[i]
        if not np.isfinite(v):
            out[i] = e
            continue
        e = v if not np.isfinite(e) else (alpha * v + (1.0 - alpha) * e)
        out[i] = e
    return out


def _cs_wilder_series(x, n: int) -> np.ndarray:
    """Wilder moving average (mean of first n, then (prev*(n-1)+x)/n)."""
    x = np.asarray(x, dtype=float)
    out = np.full(len(x), np.nan)
    if len(x) < n or n <= 0:
        return out
    s = 0.0
    k = 0
    m = np.nan
    for i, v in enumerate(x):
        if not np.isfinite(v):
            continue
        if k < n:
            s += float(v)
            k += 1
            if k == n:
                m = s / n
                out[i] = m
            continue
        m = (m * (n - 1) + float(v)) / n
        out[i] = m
    return out


def _cs_last(x):
    x = np.asarray(x, dtype=float)
    finite = np.isfinite(x)
    if not finite.any():
        return np.nan
    return float(x[np.where(finite)[0][-1]])


def _cs_vote(pos, neg) -> int:
    if pos:
        return 1
    if neg:
        return -1
    return 0


def _cs_linreg_vote(c, n: int = 40) -> int:
    y = np.asarray(c, dtype=float)[-n:]
    m = np.isfinite(y) & (y > 0)
    if int(m.sum()) < 15:
        return 0
    y = np.log(y[m])
    x = np.arange(len(y), dtype=float)
    slope, intercept = np.polyfit(x, y, 1)
    yhat = slope * x + intercept
    ss_res = float(np.sum((y - yhat) ** 2))
    ss_tot = float(np.sum((y - y.mean()) ** 2))
    r2 = 1.0 - ss_res / ss_tot if ss_tot > 1e-18 else 0.0
    if r2 < 0.22:
        return 0
    if slope > 0:
        return 1
    if slope < 0:
        return -1
    return 0


def _cs_aroon_vote(h, l, n: int = 25) -> int:
    h = np.asarray(h, dtype=float)[-n:]
    l = np.asarray(l, dtype=float)[-n:]
    if len(h) < n or not np.isfinite(h).any() or not np.isfinite(l).any():
        return 0
    hi = int(np.nanargmax(h))
    lo = int(np.nanargmin(l))
    bars_up = n - 1 - hi
    bars_dn = n - 1 - lo
    up = 100.0 * (n - bars_up) / n
    dn = 100.0 * (n - bars_dn) / n
    return _cs_vote(up >= 70 and up > dn, dn >= 70 and dn > up)


def _cs_adx_di(h, l, c, n: int = 14):
    h = np.asarray(h, dtype=float)
    l = np.asarray(l, dtype=float)
    c = np.asarray(c, dtype=float)
    T = min(len(h), len(l), len(c))
    if T < n + 2:
        return np.nan, np.nan, np.nan
    h, l, c = h[-T:], l[-T:], c[-T:]
    up = np.diff(h)
    dn = -np.diff(l)
    plus_dm = np.where((up > dn) & (up > 0), up, 0.0).astype(float)
    minus_dm = np.where((dn > up) & (dn > 0), dn, 0.0).astype(float)
    prev = c[:-1]
    tr = np.maximum(h[1:] - l[1:],
                    np.maximum(np.abs(h[1:] - prev), np.abs(l[1:] - prev)))
    atr = _cs_wilder_series(tr, n)
    pdm = _cs_wilder_series(plus_dm, n)
    mdm = _cs_wilder_series(minus_dm, n)
    denom = np.where(atr > 0, atr, np.nan)
    pdi = 100.0 * pdm / denom
    mdi = 100.0 * mdm / denom
    dx = 100.0 * np.abs(pdi - mdi) / np.where((pdi + mdi) > 0, pdi + mdi, np.nan)
    adx_s = _cs_wilder_series(np.where(np.isfinite(dx), dx, np.nan), n)
    return _cs_last(adx_s), _cs_last(pdi), _cs_last(mdi)


def _cs_supertrend_last(h, l, c, n: int = 10, mult: float = 3.0) -> int:
    h = np.asarray(h, dtype=float)
    l = np.asarray(l, dtype=float)
    c = np.asarray(c, dtype=float)
    T = min(len(h), len(l), len(c))
    if T < n + 3:
        return 0
    h, l, c = h[-T:], l[-T:], c[-T:]
    prev = np.roll(c, 1)
    prev[0] = c[0]
    tr = np.maximum(h - l, np.maximum(np.abs(h - prev), np.abs(l - prev)))
    atr = _cs_wilder_series(tr, n)
    hl2 = (h + l) / 2.0
    upper = hl2 + mult * atr
    lower = hl2 - mult * atr
    st = np.full(T, np.nan)
    up = True
    for i in range(T):
        if not (np.isfinite(upper[i]) and np.isfinite(lower[i]) and np.isfinite(c[i])):
            st[i] = st[i - 1] if i else np.nan
            continue
        if i == 0 or not np.isfinite(st[i - 1]):
            up = True
            st[i] = lower[i]
            continue
        if up:
            lo = max(lower[i], st[i - 1]) if np.isfinite(st[i - 1]) else lower[i]
            if c[i] < lo:
                up = False
                st[i] = upper[i]
            else:
                st[i] = lo
        else:
            hi = min(upper[i], st[i - 1]) if np.isfinite(st[i - 1]) else upper[i]
            if c[i] > hi:
                up = True
                st[i] = lower[i]
            else:
                st[i] = hi
    last_c, last_st = _cs_last(c), _cs_last(st)
    if not (np.isfinite(last_c) and np.isfinite(last_st)):
        return 0
    return 1 if last_c > last_st else -1


def _cs_psar_last(h, l, step: float = 0.02, maxaf: float = 0.2) -> int:
    h = np.asarray(h, dtype=float)
    l = np.asarray(l, dtype=float)
    T = min(len(h), len(l))
    if T < 5:
        return 0
    h, l = h[-T:], l[-T:]
    up = True
    af = step
    hp, lp = h[0], l[0]
    sar = l[0] if np.isfinite(l[0]) else h[0]
    last_sar, last_c = sar, (h[0] + l[0]) / 2.0
    for i in range(1, T):
        hi, lo = h[i], l[i]
        if not (np.isfinite(hi) and np.isfinite(lo) and np.isfinite(sar)):
            continue
        if up:
            sar = sar + af * (hp - sar)
            sar = min(sar, l[i - 1], l[i - 2] if i >= 2 else l[i - 1])
            if lo < sar:
                up = False
                sar = hp
                lp = lo
                af = step
            else:
                if hi > hp:
                    hp = hi
                    af = min(maxaf, af + step)
        else:
            sar = sar + af * (lp - sar)
            sar = max(sar, h[i - 1], h[i - 2] if i >= 2 else h[i - 1])
            if hi > sar:
                up = True
                sar = lp
                hp = hi
                af = step
            else:
                if lo < lp:
                    lp = lo
                    af = min(maxaf, af + step)
        last_sar = sar
        last_c = (hi + lo) / 2.0
    if not (np.isfinite(last_sar) and np.isfinite(last_c)):
        return 0
    return 1 if last_c > last_sar else -1


def clean_setup_trend_pack(close, high=None, low=None, volume=None) -> dict:
    """Last-bar Clean Setup trend plus the vote board that produced it.

    Close-only votes always run. High/low unlock ADX, Supertrend, PSAR,
    true Donchian, Aroon, and Ichimoku. Volume unlocks OBV slope.
    """
    blank = dict(trend="", score=0, bull=0, bear=0, n=0, adx=np.nan, votes={})
    try:
        c = np.asarray(close, dtype=float)
    except Exception:
        return blank
    if int(np.isfinite(c).sum()) < 50:
        return blank
    h = np.asarray(high, dtype=float) if high is not None else None
    l = np.asarray(low, dtype=float) if low is not None else None
    v = np.asarray(volume, dtype=float) if volume is not None else None
    if h is not None and (len(h) != len(c) or not np.isfinite(h).any()):
        h = None
    if l is not None and (len(l) != len(c) or not np.isfinite(l).any()):
        l = None
    if h is None or l is None:
        h = l = None
    last = _cs_last(c)
    if not np.isfinite(last) or last <= 0:
        return blank
    e20 = _cs_ema_series(c, 20)
    e50 = _cs_ema_series(c, 50)
    long_span = 200 if int(np.isfinite(c).sum()) >= 200 else 100
    e200 = _cs_ema_series(c, long_span)
    e20l, e50l, e200l = _cs_last(e20), _cs_last(e50), _cs_last(e200)
    votes = {}
    votes["ema_slow"] = _cs_vote(
        np.isfinite(e50l) and np.isfinite(e200l) and e50l > e200l and last > e50l,
        np.isfinite(e50l) and np.isfinite(e200l) and e50l < e200l and last < e50l)
    votes["ema_fast"] = _cs_vote(
        np.isfinite(e20l) and np.isfinite(e50l) and e20l > e50l and last > e20l,
        np.isfinite(e20l) and np.isfinite(e50l) and e20l < e50l and last < e20l)
    if len(c) >= 35:
        macd = _cs_ema_series(c, 12) - _cs_ema_series(c, 26)
        sig = _cs_ema_series(macd, 9)
        ml, sl = _cs_last(macd), _cs_last(sig)
        votes["macd"] = _cs_vote(np.isfinite(ml) and np.isfinite(sl) and ml > sl,
                                 np.isfinite(ml) and np.isfinite(sl) and ml < sl)
    if len(c) >= 22:
        prev = c[-22] if np.isfinite(c[-22]) else np.nan
        roc = last / prev - 1.0 if np.isfinite(prev) and prev > 0 else np.nan
        votes["roc"] = _cs_vote(np.isfinite(roc) and roc > 0.03,
                                np.isfinite(roc) and roc < -0.03)
    votes["linreg"] = _cs_linreg_vote(c, 40)
    src_h = h if h is not None else c
    src_l = l if l is not None else c
    w = min(20, len(c))
    hi20, lo20 = np.nanmax(src_h[-w:]), np.nanmin(src_l[-w:])
    if np.isfinite(hi20) and np.isfinite(lo20) and hi20 > lo20:
        pos = (last - lo20) / (hi20 - lo20)
        votes["donchian"] = _cs_vote(pos >= 0.70, pos <= 0.30)
    if len(c) >= 40:
        hi_now, hi_was = np.nanmax(src_h[-20:]), np.nanmax(src_h[-40:-20])
        lo_now, lo_was = np.nanmin(src_l[-20:]), np.nanmin(src_l[-40:-20])
        hh = np.isfinite(hi_now) and np.isfinite(hi_was) and hi_now > hi_was
        hl = np.isfinite(lo_now) and np.isfinite(lo_was) and lo_now > lo_was
        lh = np.isfinite(hi_now) and np.isfinite(hi_was) and hi_now < hi_was
        ll = np.isfinite(lo_now) and np.isfinite(lo_was) and lo_now < lo_was
        votes["structure"] = _cs_vote(hh and hl, lh and ll)
    votes["aroon"] = _cs_aroon_vote(src_h, src_l, 25)
    adx = pdi = mdi = np.nan
    if h is not None:
        adx, pdi, mdi = _cs_adx_di(h, l, c, 14)
        votes["di"] = _cs_vote(
            np.isfinite(pdi) and np.isfinite(mdi) and np.isfinite(adx)
            and adx >= 12 and pdi > mdi,
            np.isfinite(pdi) and np.isfinite(mdi) and np.isfinite(adx)
            and adx >= 12 and mdi > pdi)
        votes["supertrend"] = _cs_supertrend_last(h, l, c)
        votes["psar"] = _cs_psar_last(h, l)
        if len(c) >= 52:
            tenkan = 0.5 * (np.nanmax(src_h[-9:]) + np.nanmin(src_l[-9:]))
            kijun = 0.5 * (np.nanmax(src_h[-26:]) + np.nanmin(src_l[-26:]))
            ssa = 0.5 * (tenkan + kijun)
            ssb = 0.5 * (np.nanmax(src_h[-52:]) + np.nanmin(src_l[-52:]))
            cloud_top, cloud_bot = max(ssa, ssb), min(ssa, ssb)
            votes["ichimoku"] = _cs_vote(
                last > cloud_top and tenkan > kijun,
                last < cloud_bot and tenkan < kijun)
    if v is not None and len(v) == len(c) and int(np.isfinite(v).sum()) >= 25:
        obv = np.zeros(len(c), dtype=float)
        for i in range(1, len(c)):
            if not (np.isfinite(c[i]) and np.isfinite(c[i - 1]) and np.isfinite(v[i])):
                obv[i] = obv[i - 1]
                continue
            if c[i] > c[i - 1]:
                obv[i] = obv[i - 1] + float(v[i])
            elif c[i] < c[i - 1]:
                obv[i] = obv[i - 1] - float(v[i])
            else:
                obv[i] = obv[i - 1]
        votes["obv"] = _cs_linreg_vote(np.clip(obv[-40:] - np.nanmin(obv[-40:]) + 1.0, 1.0, None), 40)
    score = int(sum(int(v) for v in votes.values()))
    n_up = sum(1 for v in votes.values() if v > 0)
    n_dn = sum(1 for v in votes.values() if v < 0)
    n = len(votes)
    if np.isfinite(adx) and adx >= 35:
        need = 2
    elif np.isfinite(adx) and adx >= 25:
        need = 3
    else:
        need = 4 if h is not None else 3
    if score >= need:
        trend = "bull"
    elif score <= -need:
        trend = "bear"
    else:
        trend = "mixed"
    # Pullback still in a trend: structure agrees even if price slipped under EMA50.
    core = ("linreg", "structure", "aroon", "ema_slow", "ema_fast", "di")
    cu = sum(1 for k in core if votes.get(k, 0) > 0)
    cd = sum(1 for k in core if votes.get(k, 0) < 0)
    if trend == "mixed":
        if cu >= 3 and cu >= cd + 2:
            trend = "bull"
        elif cd >= 3 and cd >= cu + 2:
            trend = "bear"
    triple_up = all(int(votes.get(k, 0) or 0) > 0 for k in ("linreg", "structure", "aroon"))
    triple_dn = all(int(votes.get(k, 0) or 0) < 0 for k in ("linreg", "structure", "aroon"))
    if triple_up and score > -need:
        trend = "bull"
    elif triple_dn and score < need:
        trend = "bear"
    return dict(trend=trend, score=score, bull=n_up, bear=n_dn, n=n,
                adx=float(adx) if np.isfinite(adx) else np.nan, votes=votes)


def clean_setup_trend_of(close, high=None, low=None, volume=None) -> str:
    """Last-bar Clean Setup trend: bull, bear, mixed, or '' if not enough tape."""
    pack = clean_setup_trend_pack(close, high=high, low=low, volume=volume)
    return str(pack.get("trend") or "")


def clean_setup_trends(tickers, prices=None) -> dict:
    """▲ Bull / ▼ Bear / — Mixed labels keyed by ticker.

    Uses the same bars as the Stock Lookup chart: dump sessions that have a
    close, then today's live print when ``prices`` has one. A missing price
    leaves the dump close in place.
    """
    labels = {"bull": "▲ Bull", "bear": "▼ Bear", "mixed": "— Mixed"}
    out = {}
    wanted = [str(t).strip().upper() for t in (tickers or []) if str(t).strip()]
    if not wanted:
        return out
    quotes = {}
    for k, v in (prices or {}).items():
        try:
            px = float(v)
        except (TypeError, ValueError):
            continue
        if np.isfinite(px) and px > 0:
            quotes[str(k).strip().upper()] = px
    try:
        panel, tks, _secs, _mdv, dts = load_dump_panel()
        C, H, L, V = panel["c"], panel["h"], panel["l"], panel["v"]
        O = panel["o"] if "o" in panel else C
        imap = _tick_ix_map(tks)
        dates = pd.DatetimeIndex(dts)
    except Exception as e:
        _log_exc("clean_setup_trends.panel", e)
        return {t: "—" for t in wanted}
    for t in wanted:
        j = imap.get(t)
        if j is None:
            out[t] = "—"
            continue
        try:
            c = np.asarray(C[:, j], dtype=float)
            ok = np.isfinite(c)
            if int(ok.sum()) < 40:
                out[t] = "—"
                continue
            df = pd.DataFrame({
                "Open": np.asarray(O[:, j], dtype=float)[ok],
                "High": np.asarray(H[:, j], dtype=float)[ok],
                "Low": np.asarray(L[:, j], dtype=float)[ok],
                "Close": c[ok],
                "Volume": np.asarray(V[:, j], dtype=float)[ok],
            }, index=dates[ok])
            px = quotes.get(t)
            if px is not None:
                df = apply_live_last(df, px)
            key = clean_setup_trend_of(
                df["Close"].to_numpy(dtype=float),
                high=df["High"].to_numpy(dtype=float),
                low=df["Low"].to_numpy(dtype=float),
                volume=df["Volume"].to_numpy(dtype=float))
        except Exception:
            key = ""
        out[t] = labels.get(key, "—")
    return out


def _metal_themes() -> bool:
    try:
        import streamlit as st
        return st.session_state.get("mw_look") in ("Fortune", "Private Bank")
    except Exception:
        return False


def _bank_theme() -> bool:
    try:
        import streamlit as st
        return st.session_state.get("mw_look") == "Private Bank"
    except Exception:
        return False


def _ok_amber() -> str:
    """Orange marks turn money green on Fortune and Private Bank."""
    if _metal_themes():
        return "#3fbf7f"
    return "#E87722"


# Dark forest up to money green. The top step is the money green itself,
# not a neon mint. More filled blocks = brighter.
_HEALTH_GREENS = (
    "#143028", "#18362C", "#1C3E32", "#214838",
    "#27543E", "#2E6246", "#35714E", "#3C8158",
    "#3A9462", "#3AAB70", "#3fbf7f",
)


def _health_shade(text) -> str:
    s = str(text or "")
    n = s.count("█")
    if n <= 0:
        if "Strong" in s:
            n = 8
        elif "OK" in s:
            n = 5
        elif "Weak" in s:
            n = 2
    n = max(0, min(10, int(n)))
    return _HEALTH_GREENS[n]


def _list_dim() -> str:
    """Neutral ink. Fortune cells sit on cream, so the slate gray washes out."""
    try:
        import streamlit as st
        if st.session_state.get("mw_look") == "Fortune":
            return "#5C5346"
    except Exception:
        pass
    return "#9aa8bd"


def css_health_lbl(v) -> str:
    s = str(v or "")
    if "Weak" in s:
        return "color:#9E1B2F;font-weight:600"
    if "█" in s or "Strong" in s or "OK" in s:
        return f"color:{_health_shade(s)};font-weight:600"
    return f"color:{_list_dim()}"


def css_cs_trend(v, shade=None) -> str:
    s = str(v or "").lower()
    if "bull" in s:
        return f"color:{shade or '#3fbf7f'};font-weight:700"
    if "bear" in s:
        return "color:#9E1B2F;font-weight:600"
    if "mixed" in s:
        return f"color:{shade or '#3fbf7f'};font-weight:600"
    return f"color:{_list_dim()}"


def earn_countdown_text(val, today=None) -> str:
    """Watchlist-style earnings countdown: `12d · Nov 20`, `Today`, `Done`, or —."""
    ed = _coerce_earn_date(val)
    if ed is None:
        return "—"
    if today is None:
        today = _ny_calendar_date()
    try:
        days = (ed - today).days
    except Exception:
        ed = _coerce_earn_date(ed)
        if ed is None:
            return "—"
        days = (ed - today).days
    sub = f"{ed:%b} {ed.day}"
    if days < 0:
        return "Done"
    if days == 0:
        return f"Today · {sub}"
    return f"{days}d · {sub}"


def css_earn_cell(v) -> str:
    s = str(v or "").strip()
    if not s or s in ("—", "Done"):
        return f"color:{_list_dim()}"
    if s.startswith("Today"):
        return "color:#9E1B2F;font-weight:600"
    try:
        n = int(s.split("d", 1)[0])
    except (TypeError, ValueError):
        return ""
    if n <= 7:
        return "color:#9E1B2F;font-weight:600"
    if n <= 21:
        return f"color:{_ok_amber()};font-weight:600"
    return "color:#3fbf7f;font-weight:600"


def _bank_health_setup_row(row):
    """Health bar and a bull setup share one money-green shade."""
    styles = {c: "" for c in row.index}
    health = str(row.get(HEALTH_COL) or "")
    green = _health_shade(health)
    if HEALTH_COL in row.index:
        styles[HEALTH_COL] = (
            f"color:{'#9E1B2F' if 'Weak' in health else green};font-weight:600")
    if SETUP_COL in row.index:
        s = str(row.get(SETUP_COL) or "").lower()
        if "bull" in s or "mixed" in s:
            styles[SETUP_COL] = f"color:{green};font-weight:700"
        elif "bear" in s:
            styles[SETUP_COL] = "color:#9E1B2F;font-weight:600"
    if EARN_COL in row.index:
        styles[EARN_COL] = css_earn_cell(row.get(EARN_COL))
    return pd.Series(styles)


def style_health_setup(obj):
    """Color Health/Piotroski, Clean Setup, and earnings the same way the watchlist does."""
    styler = obj if hasattr(obj, "data") else obj.style
    data = getattr(styler, "data", None)
    cols = list(getattr(data, "columns", [])) if data is not None else []
    if data is not None and HEALTH_COL in cols and SETUP_COL in cols:
        styler = styler.apply(_bank_health_setup_row, axis=1)
        return styler
    if HEALTH_COL in cols:
        styler = styler.map(css_health_lbl, subset=[HEALTH_COL])
    if SETUP_COL in cols:
        styler = styler.map(css_cs_trend, subset=[SETUP_COL])
    if EARN_COL in cols:
        styler = styler.map(css_earn_cell, subset=[EARN_COL])
    return styler


def stamp_earn_countdown(df, ticker_col=None, earn_map=None):
    """Add a days-to-earnings countdown. Replaces ▼ Down in generated lists."""
    if df is None or not isinstance(df, pd.DataFrame) or df.empty:
        return df
    out = df.copy()
    tcol = ticker_col
    if not tcol:
        for c in ("Ticker", "ticker"):
            if c in out.columns:
                tcol = c
                break
    if not tcol:
        return out
    tks = [str(t).strip().upper() for t in out[tcol].tolist()]
    uniq = [t for t in dict.fromkeys(tks) if t]
    if earn_map is None:
        try:
            earn_map = scan_earnings_dates(uniq) or {}
        except Exception as e:
            _log_exc("stamp_earn_countdown", e)
            earn_map = {}
    today = _ny_calendar_date()
    labels = [earn_countdown_text((earn_map or {}).get(t), today) for t in tks]
    if EARN_COL in out.columns:
        out = out.drop(columns=[EARN_COL])
    if CAT_DOWN_COL in out.columns:
        i = list(out.columns).index(CAT_DOWN_COL)
        out = out.drop(columns=[CAT_DOWN_COL])
        out.insert(i, EARN_COL, labels)
        return out
    if SETUP_COL in out.columns:
        i = list(out.columns).index(SETUP_COL) + 1
    elif HEALTH_COL in out.columns:
        i = list(out.columns).index(HEALTH_COL) + 1
    elif "Sector" in out.columns:
        i = list(out.columns).index("Sector") + 1
    else:
        i = list(out.columns).index(tcol) + 1
    out.insert(i, EARN_COL, labels)
    return out


def stamp_health_setup(df, ticker_col=None, health_map=None, setup_map=None,
                       earn_map=None):
    """Add Health/Piotroski and Clean Setup immediately after Sector.

    Same cell format as the watchlist. Missing Sector falls back to after Ticker.
    Generated lists also get a days-to-earnings countdown in place of ▼ Down.
    """
    if df is None or not isinstance(df, pd.DataFrame) or df.empty:
        return df
    out = df.copy()
    tcol = ticker_col
    if not tcol:
        for c in ("Ticker", "ticker"):
            if c in out.columns:
                tcol = c
                break
    if not tcol:
        return out
    try:
        _kick_earn_cal_refresh()
    except Exception:
        pass
    tks = [str(t).strip().upper() for t in out[tcol].tolist()]
    uniq = [t for t in dict.fromkeys(tks) if t]
    if health_map is None:
        try:
            health_map = watchlist_health_rows(uniq) or {}
        except Exception as e:
            _log_exc("stamp_health_setup.health", e)
            health_map = {}
    if setup_map is None:
        try:
            setup_map = clean_setup_trends(uniq) or {}
        except Exception as e:
            _log_exc("stamp_health_setup.setup", e)
            setup_map = {}
    health = [health_cell_text(health_map.get(t) or {}) for t in tks]
    setup = [setup_map.get(t) or "—" for t in tks]
    for c in (HEALTH_COL, SETUP_COL):
        if c in out.columns:
            out = out.drop(columns=[c])
    if "Sector" in out.columns:
        i = list(out.columns).index("Sector") + 1
    else:
        i = list(out.columns).index(tcol) + 1
    out.insert(i, HEALTH_COL, health)
    out.insert(i + 1, SETUP_COL, setup)
    if "Piotroski" in out.columns:
        out = out.drop(columns=["Piotroski"])
    return stamp_earn_countdown(out, ticker_col=tcol, earn_map=earn_map)


CRYPTO_MAP = {"BTC-USD": "BTC/USD", "ETH-USD": "ETH/USD", "SOL-USD": "SOL/USD"}
LAST_HISTORY_SOURCE = "unknown"


def _alpaca_keys_simple():
    k, s = _alpaca_key_pair()
    if k and s:
        return k, s
    return None, None


def alpaca_history(symbols: list, years: int = HISTORY_YEARS) -> pd.DataFrame:
    """Daily closes for many symbols straight from Alpaca (IEX stocks feed +
    crypto endpoint). Empty frame when keys are missing or requests fail —
    caller falls back to yfinance."""
    kid, sec = _alpaca_keys_simple()
    if not kid:
        return pd.DataFrame()
    hdr = {"APCA-API-KEY-ID": kid, "APCA-API-SECRET-KEY": sec}
    start = (date.today() - timedelta(days=int(years * 365.25 + 30))).isoformat()
    out = {}

    def _paged(url, params, unmap=None):
        token = None
        while True:
            p = dict(params, **({"page_token": token} if token else {}))
            try:
                r = requests.get(url, params=p, headers=hdr, timeout=60)
                if r.status_code != 200:
                    return
                j = r.json()
            except Exception:
                return
            for sym, bars in (j.get("bars") or {}).items():
                key = unmap.get(sym, sym) if unmap else sym
                d = out.setdefault(key, {})
                for b in bars:
                    d[b["t"][:10]] = b["c"]
            token = j.get("next_page_token")
            if not token:
                return

    stocks = [s for s in symbols if s not in CRYPTO_MAP and not s.startswith("^")]
    for i in range(0, len(stocks), 50):
        _paged("https://data.alpaca.markets/v2/stocks/bars",
               {"symbols": ",".join(stocks[i:i + 50]), "timeframe": "1Day",
                "start": start, "limit": 10000, "adjustment": "all",
                "feed": "iex"})
    cryptos = [s for s in symbols if s in CRYPTO_MAP]
    if cryptos:
        unmap = {v: k for k, v in CRYPTO_MAP.items()}
        _paged("https://data.alpaca.markets/v1beta3/crypto/us/bars",
               {"symbols": ",".join(CRYPTO_MAP[s] for s in cryptos),
                "timeframe": "1Day", "start": start, "limit": 10000},
               unmap=unmap)
    if not out:
        return pd.DataFrame()
    df = pd.DataFrame({k: pd.Series(v) for k, v in out.items()})
    df.index = pd.to_datetime(df.index)
    return df.sort_index().ffill(limit=5)


# ═════════════════════════════════════════════════════════════════════
# Stock Lookup: analog-outcome forecast, upstream drivers, watchlist
# ═════════════════════════════════════════════════════════════════════
WATCHLIST_PATH = os.path.join(_mw_data_dir(), "watchlist.json")
TRUMP_LIST_PATH = os.path.join(_mw_data_dir(), "trump_effect_list.json")
BULL_LIST_PATH = os.path.join(_mw_data_dir(), "bull_list.json")
_BULL_LIST_MAX = 200
_BULL_LIST_ERR = ""


def bull_list_last_error() -> str:
    return str(_BULL_LIST_ERR or "")


def _bull_list_path() -> str:
    try:
        return os.path.join(_mw_data_dir(), "bull_list.json")
    except Exception:
        return BULL_LIST_PATH


def _bull_list_dedupe_paths(paths) -> list:
    out, seen = [], set()
    for path in paths:
        try:
            ap = os.path.abspath(path)
        except Exception:
            continue
        if ap not in seen:
            seen.add(ap)
            out.append(ap)
    return out


def _bull_list_store_paths() -> list:
    """User data first, then temp, then repo data/ last.

    Repo data/ is git-tracked as an empty stub and Streamlit may rerun when
    it changes. Writes go to %LOCALAPPDATA%\\MoneyWeather (or ~/.moneyweather)
    first so a crash or reboot still has names after the repo copy is reset.
    """
    import tempfile
    paths = []
    try:
        from mw_paths import user_data_dir
        paths.append(os.path.join(user_data_dir(), "data", "bull_list.json"))
    except Exception:
        pass
    paths.append(os.path.join(tempfile.gettempdir(), "mw_bull_list.json"))
    paths.append(_bull_list_path())
    return _bull_list_dedupe_paths(paths)


def _bull_list_last_good_paths() -> list:
    """Sidecar copies that are never overwritten with an empty list."""
    import tempfile
    paths = []
    try:
        from mw_paths import user_data_dir
        paths.append(os.path.join(user_data_dir(), "data", "bull_list.last_good.json"))
    except Exception:
        pass
    paths.append(os.path.join(tempfile.gettempdir(), "mw_bull_list.last_good.json"))
    return _bull_list_dedupe_paths(paths)


def _bull_list_blank():
    return {"updated": "", "headline": "", "tickers": []}


_BULL_LIST_LOAD_OK = True
_BULL_LIST_MIRRORED = False
_BULL_LIST_LAST_GOOD = None
_BULL_LIST_ALLOW_EMPTY = False


def bull_list_load_ok() -> bool:
    """False when a bull-list file exists but none of the copies could be read."""
    return bool(_BULL_LIST_LOAD_OK)


def _bull_norm_ticker(raw) -> str:
    t = str(raw or "").strip().upper()
    if not t or t in ("NAN", "NONE", "NULL"):
        return ""
    return t[:12]


def bull_list_pin() -> str:
    """4-digit owner PIN from secrets / env. Empty means edits stay locked."""
    raw = ""
    try:
        from mw_secrets import get_secret
        raw = get_secret("BULL_LIST_PIN") or ""
    except Exception:
        raw = ""
    digits = "".join(c for c in str(raw) if c.isdigit())
    return digits[:4] if len(digits) >= 4 else ""


def bull_list_pin_configured() -> bool:
    return len(bull_list_pin()) == 4


def bull_list_pin_ok(guess) -> bool:
    import hmac
    want = bull_list_pin()
    got = "".join(c for c in str(guess or "") if c.isdigit())[:4]
    if len(want) != 4 or len(got) != 4:
        return False
    return hmac.compare_digest(got.encode("ascii"), want.encode("ascii"))


def _bull_px(v):
    """Finite positive price for JSON. None instead of NaN (allow_nan=False)."""
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    if not np.isfinite(x) or x <= 0:
        return None
    return round(x, 2)


def _dump_closes_asof(tickers, day: str) -> dict:
    """Last dump close on or before a calendar day."""
    want = [_bull_norm_ticker(t) for t in (tickers or [])]
    want = [t for t in want if t]
    day = str(day or "").strip()[:10]
    if not want or not day:
        return {}
    try:
        asof = pd.Timestamp(day).normalize()
    except Exception:
        return {}
    try:
        panel, tks, _secs, _mdv, dts = load_dump_panel()
    except Exception:
        return {}
    if dts is None or len(dts) == 0:
        return {}
    try:
        idx = pd.DatetimeIndex(pd.to_datetime(dts)).tz_localize(None).normalize()
    except Exception:
        return {}
    loc = int(idx.searchsorted(asof, side="right") - 1)
    if loc < 0:
        return {}
    imap = {str(t).strip().upper(): i for i, t in enumerate(tks)}
    C = panel["c"]
    out = {}
    for t in want:
        j = imap.get(t)
        if j is None:
            continue
        col = C[: loc + 1, j]
        finite = np.isfinite(col)
        if finite.any():
            px = _bull_px(col[np.where(finite)[0][-1]])
            if px is not None:
                out[t] = px
    return out


def _bull_list_row(item) -> dict | None:
    if isinstance(item, str):
        tk = _bull_norm_ticker(item)
        if not tk:
            return None
        return {"ticker": tk, "note": "", "added": "", "price_at_add": None}
    if not isinstance(item, dict):
        return None
    tk = _bull_norm_ticker(item.get("ticker") or item.get("Ticker"))
    if not tk:
        return None
    return {
        "ticker": tk,
        "note": str(item.get("note") or "").strip()[:240],
        "added": str(item.get("added") or "").strip()[:32],
        "price_at_add": _bull_px(item.get("price_at_add")),
    }


def _bull_list_parse(raw) -> dict | None:
    if isinstance(raw, list):
        rows_in, updated, headline = raw, "", ""
    elif isinstance(raw, dict):
        rows_in = raw.get("tickers") or raw.get("rows") or []
        updated = str(raw.get("updated") or "")
        headline = str(raw.get("headline") or "").strip()[:160]
    else:
        return None
    rows, seen = [], set()
    for item in rows_in:
        row = _bull_list_row(item)
        if not row or row["ticker"] in seen:
            continue
        seen.add(row["ticker"])
        rows.append(row)
        if len(rows) >= _BULL_LIST_MAX:
            break
    pack = _bull_list_blank()
    pack["tickers"] = rows
    pack["updated"] = updated
    pack["headline"] = headline
    return pack


def _bull_list_read_file(path: str) -> dict | None:
    """None if missing or unreadable — never treat a bad file as an empty list."""
    try:
        if not os.path.isfile(path):
            return None
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
    except Exception as e:
        _log_exc("bull_list_load", e)
        return None
    return _bull_list_parse(raw)


def _bull_list_n(pack) -> int:
    return len((pack or {}).get("tickers") or [])


def _bull_list_read_copies():
    """(n_tickers, mtime, pack, path) for every readable copy, including leftovers."""
    found = []
    saw_file = False
    paths = list(_bull_list_store_paths()) + list(_bull_list_last_good_paths())
    paths.extend(p + ".tmp" for p in _bull_list_store_paths())
    for path in _bull_list_dedupe_paths(paths):
        try:
            if not os.path.isfile(path):
                continue
            saw_file = True
            mtime = os.path.getmtime(path)
        except OSError:
            continue
        pack = _bull_list_read_file(path)
        if pack is None:
            continue
        found.append((_bull_list_n(pack), float(mtime or 0.0), pack, path))
    found.sort(key=lambda row: (row[0], row[1]))
    return found, saw_file


def _bull_json_default(o):
    if isinstance(o, (np.bool_,)):
        return bool(o)
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating, float)):
        x = float(o)
        return None if not np.isfinite(x) else x
    raise TypeError(f"not JSON serializable: {type(o).__name__}")


def _bull_list_pack(src) -> dict:
    src = src if isinstance(src, dict) else {}
    rows, seen = [], set()
    for item in src.get("tickers") or []:
        row = _bull_list_row(item)
        if not row or row["ticker"] in seen:
            continue
        seen.add(row["ticker"])
        rows.append(row)
        if len(rows) >= _BULL_LIST_MAX:
            break
    return {
        "updated": str(src.get("updated") or datetime.now(timezone.utc).date().isoformat()),
        "headline": str(src.get("headline") or "").strip()[:160],
        "tickers": rows,
    }


def _bull_atomic_write(path: str, payload: str) -> bool:
    import shutil
    dest_dir = os.path.dirname(path) or "."
    tmp = path + ".tmp"
    try:
        os.makedirs(dest_dir, exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        try:
            os.replace(tmp, path)
        except OSError:
            shutil.copyfile(tmp, path)
            try:
                os.remove(tmp)
            except OSError:
                pass
        return True
    except Exception as e:
        _log_exc("bull_list_save", e)
        try:
            if os.path.isfile(tmp):
                os.remove(tmp)
        except Exception:
            pass
        return False


def _bull_list_write_paths(paths, pack) -> bool:
    payload = json.dumps(pack, indent=2, allow_nan=False, default=_bull_json_default) + "\n"
    ok = False
    last_err = ""
    for path in paths:
        if _bull_atomic_write(path, payload):
            ok = True
        else:
            last_err = last_err or f"could not write {path}"
    global _BULL_LIST_ERR
    if not ok:
        _BULL_LIST_ERR = last_err or "could not write bull list"
    return ok


def bull_list_load() -> dict:
    """Public master bull list. Everyone can read; writes go through save().

    Prefer the copy with the most names so an empty git checkout cannot
    hide a list that was saved to temp or the user data dir. A last-good
    sidecar outside the repo is restored after a crash/reboot that left
    only the empty stub.
    """
    global _BULL_LIST_LOAD_OK, _BULL_LIST_MIRRORED, _BULL_LIST_LAST_GOOD
    found, saw_file = _bull_list_read_copies()
    if not found:
        _BULL_LIST_LOAD_OK = not saw_file
        if _BULL_LIST_LAST_GOOD and _bull_list_n(_BULL_LIST_LAST_GOOD):
            return json.loads(json.dumps(_BULL_LIST_LAST_GOOD))
        return _bull_list_blank()
    _BULL_LIST_LOAD_OK = True
    best = found[-1]
    pack = best[2]
    if _bull_list_n(pack) == 0:
        named = [row for row in found if row[0] > 0]
        if named:
            pack = named[-1][2]
        elif _BULL_LIST_LAST_GOOD and _bull_list_n(_BULL_LIST_LAST_GOOD):
            pack = json.loads(json.dumps(_BULL_LIST_LAST_GOOD))
    if _bull_list_n(pack):
        _BULL_LIST_LAST_GOOD = json.loads(json.dumps(_bull_list_pack(pack)))
        if not _BULL_LIST_MIRRORED:
            try:
                payload = _bull_list_pack(pack)
                lg_ok = _bull_list_write_paths(_bull_list_last_good_paths(), payload)
                st_ok = _bull_list_write_paths(_bull_list_store_paths(), payload)
                _BULL_LIST_MIRRORED = bool(lg_ok and st_ok)
            except Exception as e:
                _log_exc("bull_list_load.backfill", e)
    return pack


def bull_list_save(pack) -> bool:
    global _BULL_LIST_ERR, _BULL_LIST_LAST_GOOD, _BULL_LIST_ALLOW_EMPTY, _BULL_LIST_MIRRORED
    _BULL_LIST_ERR = ""
    out = _bull_list_pack(pack)
    rows = out.get("tickers") or []
    # A failed load, or an empty git stub, must not wipe the last-good copies.
    if not rows and not _BULL_LIST_ALLOW_EMPTY:
        if (not _BULL_LIST_LOAD_OK) or _bull_list_n(_BULL_LIST_LAST_GOOD):
            _BULL_LIST_ERR = "refused empty bull list save"
            return False
    _BULL_LIST_ALLOW_EMPTY = False
    ok = False
    if rows:
        ok = _bull_list_write_paths(_bull_list_last_good_paths(), out)
        ok = _bull_list_write_paths(_bull_list_store_paths(), out) or ok
        if ok:
            _BULL_LIST_LAST_GOOD = json.loads(json.dumps(out))
            _BULL_LIST_MIRRORED = True
    else:
        ok = _bull_list_write_paths(_bull_list_store_paths(), out)
        if ok:
            _BULL_LIST_LAST_GOOD = json.loads(json.dumps(out))
            _BULL_LIST_MIRRORED = False
            for path in _bull_list_last_good_paths():
                try:
                    if os.path.isfile(path):
                        os.remove(path)
                except Exception as e:
                    _log_exc("bull_list_save.clear_last_good", e)
    return ok


def bull_list_add(tickers, note: str = "", prices=None) -> list:
    """Append unique tickers and write the JSON immediately.

    Do not wait on dump/Yahoo here — that stall is why names never landed.
    Price-then is filled later from the dump on the table if it is missing.
    """
    global _BULL_LIST_ERR
    _BULL_LIST_ERR = ""
    pack = bull_list_load()
    rows = list(pack.get("tickers") or [])
    have = {r["ticker"] for r in rows}
    today = datetime.now(timezone.utc).date().isoformat()
    note = str(note or "").strip()[:240]
    want = []
    for raw in tickers or []:
        if len(rows) + len(want) >= _BULL_LIST_MAX:
            break
        tk = _bull_norm_ticker(raw)
        if not tk or tk in have or tk in want:
            continue
        want.append(tk)
    if not want:
        return []
    px_map = {}
    if isinstance(prices, dict):
        for k, v in prices.items():
            tk = _bull_norm_ticker(k)
            if tk:
                px_map[tk] = _bull_px(v)
    added = []
    for tk in want:
        rows.append({
            "ticker": tk,
            "note": note,
            "added": today,
            "price_at_add": px_map.get(tk),
        })
        have.add(tk)
        added.append(tk)
    pack["tickers"] = rows
    pack["updated"] = today
    if not bull_list_save(pack):
        return []
    missing = [t for t in added if px_map.get(t) is None]
    if missing and (_PANEL_CACHE.get("panel") or _RECORDS_CACHE.get("by_ticker")):
        try:
            for t, v in (dump_last_closes(missing) or {}).items():
                px = _bull_px(v)
                if px is None:
                    continue
                for row in pack["tickers"]:
                    if row["ticker"] == t and row.get("price_at_add") is None:
                        row["price_at_add"] = px
            bull_list_save(pack)
        except Exception as e:
            _log_exc("bull_list_add.dump", e)
    return added


def bull_list_remove(tickers) -> int:
    global _BULL_LIST_ALLOW_EMPTY
    drop = {_bull_norm_ticker(t) for t in (tickers or [])}
    drop.discard("")
    if not drop:
        return 0
    pack = bull_list_load()
    rows = [r for r in (pack.get("tickers") or []) if r["ticker"] not in drop]
    n = len(pack.get("tickers") or []) - len(rows)
    if n <= 0:
        return 0
    pack["tickers"] = rows
    pack["updated"] = datetime.now(timezone.utc).date().isoformat()
    if not rows:
        _BULL_LIST_ALLOW_EMPTY = True
    return n if bull_list_save(pack) else 0


def bull_list_set_headline(text: str) -> bool:
    pack = bull_list_load()
    pack["headline"] = str(text or "").strip()[:160]
    pack["updated"] = datetime.now(timezone.utc).date().isoformat()
    return bull_list_save(pack)


def _feature_panels():
    """Point-in-time features + forward returns for every (day, stock) in the
    dump — the analog library. Sampled every 3 sessions after warmup.
    Cached in-process (mtime-keyed) — it's ~150k rows of pure numpy."""
    panel, tickers, sectors, mdv, dts = load_dump_panel()
    mt = _dump_mtime()
    hit = _PANEL_CACHE.get("featpan")
    if hit and hit[0] == mt:
        return hit[1]
    C, V = panel["c"], np.nan_to_num(panel["v"])
    T, N = C.shape
    days = list(range(70, T - 22, 3))
    feats, fwds = [], []
    dvol = C * V
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        with np.errstate(all="ignore"):
            for t in days:
                mom = C[t - 5] / C[t - 63] - 1.0
                mom_pct = pd.Series(mom).rank(pct=True).values
                lo = np.nanmin(panel["l"][t - 62:t + 1], 0)
                hi = np.nanmax(panel["h"][t - 62:t + 1], 0)
                rangepos = (C[t] - lo) / np.where(hi - lo == 0, np.nan, hi - lo)
                rvol = V[t - 4:t + 1].mean(0) / np.where(V[t - 62:t + 1].mean(0) == 0,
                                                         np.nan, V[t - 62:t + 1].mean(0))
                above = (C[t] > np.nanmean(C[t - 49:t + 1], 0)).astype(np.float32)
                ok = np.isfinite(C[t]) & (C[t] >= 3) & (
                    np.nanmedian(dvol[max(t - 20, 0):t + 1], 0) >= 2e6)
                f10 = C[t + 10] / C[t] - 1.0
                f21 = C[t + 21] / C[t] - 1.0
                m = ok & np.isfinite(mom_pct) & np.isfinite(rangepos) & np.isfinite(rvol) & np.isfinite(f21)
                feats.append(np.column_stack([mom_pct[m], rangepos[m], rvol[m], above[m]]))
                fwds.append(np.column_stack([f10[m], f21[m]]))
    F = np.vstack(feats).astype(np.float32)
    R = np.vstack(fwds).astype(np.float32)
    _PANEL_CACHE["featpan"] = (mt, (F, R))
    return F, R


def _now_features(ticker: str):
    panel, tickers, sectors, mdv, dts = load_dump_panel()
    ix = np.where(tickers == ticker)[0]
    if not len(ix):
        return None, None
    j = ix[0]
    C, V = panel["c"], np.nan_to_num(panel["v"])
    t = C.shape[0] - 1
    with np.errstate(all="ignore"):
        mom = C[t - 5] / C[t - 63] - 1.0
        mom_pct = float(pd.Series(mom).rank(pct=True).iloc[j])
        lo = np.nanmin(panel["l"][t - 62:t + 1, j])
        hi = np.nanmax(panel["h"][t - 62:t + 1, j])
        rangepos = float((C[t, j] - lo) / (hi - lo)) if hi > lo else np.nan
        rv_d = V[t - 62:t + 1, j].mean()
        rvol = float(V[t - 4:t + 1, j].mean() / rv_d) if rv_d > 0 else np.nan
        above = float(C[t, j] > np.nanmean(C[t - 49:t + 1, j]))
    return np.array([mom_pct, rangepos, rvol, above], dtype=np.float32), sectors[j]


def _features_from_hist(hist: pd.DataFrame):
    """Today's analog features for ANY ticker from a fetched OHLCV frame,
    with the momentum percentile ranked against the dump cross-section."""
    if hist is None or hist.empty or "Close" not in hist:
        return None
    c = hist["Close"].dropna()
    if len(c) < 70:
        return None
    n_mom = min(63, len(c) - 6)
    mom = float(c.iloc[-6] / c.iloc[-6 - n_mom] - 1)
    panel, tickers, sectors, mdv, dts = load_dump_panel()
    C = panel["c"]
    dm = C[-6] / C[-64] - 1.0
    dm = dm[np.isfinite(dm)]
    mom_pct = float((dm <= mom).mean()) if len(dm) else np.nan
    w = min(63, len(c))
    if {"High", "Low"}.issubset(hist.columns) and hist["High"].notna().any():
        hi = float(hist["High"].tail(w).max()); lo = float(hist["Low"].tail(w).min())
    else:
        hi = float(c.tail(w).max()); lo = float(c.tail(w).min())
    rangepos = float((c.iloc[-1] - lo) / (hi - lo)) if hi > lo else np.nan
    rvol = np.nan
    if "Volume" in hist and hist["Volume"].notna().sum() > 63:
        v = hist["Volume"].fillna(0)
        base = v.tail(63).mean()
        if base > 0:
            rvol = float(v.tail(5).mean() / base)
    above = float(c.iloc[-1] > c.tail(50).mean())
    return np.array([mom_pct, rangepos, rvol, above], dtype=np.float32)


def outcome_forecast(ticker: str, F=None, R=None, hist: pd.DataFrame | None = None) -> dict:
    """Analog forecast: what happened to every look-alike (day, stock) in the
    dump. Works for ANY ticker — dump members use point-in-time dump features;
    anything else derives features from its fetched history (`hist`)."""
    now, sector = _now_features(ticker)
    if now is None and hist is not None:
        now, sector = _features_from_hist(hist), "—"
    if now is None or not np.isfinite(now[0]) or not np.isfinite(now[1]):
        return {}
    if F is None or R is None:
        F, R = _feature_panels()
    tol = np.array([0.10, 0.15, 0.50, 0.0])
    has_rvol = np.isfinite(now[2])
    for widen in (1.0, 1.6, 2.4):
        m = ((np.abs(F[:, 0] - now[0]) <= tol[0] * widen)
             & (np.abs(F[:, 1] - now[1]) <= tol[1] * widen)
             & (F[:, 3] == now[3]))
        if has_rvol:
            m &= np.abs(np.minimum(F[:, 2], 3) - min(now[2], 3)) <= tol[2] * widen
        if m.sum() >= 250:
            break
    sel = R[m]
    if len(sel) < 60:
        return {"n": int(len(sel))}
    base21 = R[:, 1]
    return dict(
        n=int(len(sel)), sector=str(sector),
        widen=float(widen),
        med10=float(np.median(sel[:, 0])), med21=float(np.median(sel[:, 1])),
        mean21=float(sel[:, 1].mean()),
        p_up=float((sel[:, 1] > 0).mean()),
        p_pop=float((sel[:, 1] >= 0.15).mean()),
        p_pop_base=float((base21 >= 0.15).mean()),
        p_drop=float((sel[:, 1] <= -0.15).mean()),
        p_drop_base=float((base21 <= -0.15).mean()),
        q10=float(np.quantile(sel[:, 1], 0.10)),
        q90=float(np.quantile(sel[:, 1], 0.90)),
        dist=sel[:, 1],
        feats=dict(mom_pct=float(now[0]), rangepos=float(now[1]),
                   rvol=float(now[2]) if np.isfinite(now[2]) else float("nan"),
                   above_ma50=bool(now[3])),
    )


def upstream_drivers(ticker: str, node_closes: pd.DataFrame, top: int = 5,
                     hist: pd.DataFrame | None = None) -> pd.DataFrame:
    """Which cascade NODES lead this stock? corr(node 5d move at t,
    stock 5d move at t+5) — plus each node's CURRENT impulse = tailwind.
    Vectorized: all nodes in one aligned matrix pass."""
    if node_closes is None or node_closes.empty:
        return pd.DataFrame()
    panel, tickers, sectors, mdv, dts = load_dump_panel()
    j = _ticker_index(ticker)
    if j is not None:
        s = pd.Series(panel["c"][:, j], index=dts).dropna()
    elif hist is not None and not hist.empty and "Close" in hist:
        s = hist["Close"].dropna()
        s.index = pd.to_datetime(s.index).tz_localize(None).normalize()
    else:
        return pd.DataFrame()
    nc = node_closes.copy()
    nc.index = pd.to_datetime(nc.index).tz_localize(None)
    common = s.index.intersection(nc.index)
    if len(common) < 120:
        return pd.DataFrame()
    sv = s.reindex(common).values
    NV = nc.reindex(common).values                      # (T, n_nodes)
    s5 = sv[5:] / sv[:-5] - 1.0
    N5 = NV[5:] / NV[:-5] - 1.0
    x = N5[:-5]                                          # node move at t
    y = s5[5:]                                           # stock move at t+5
    ym = np.isfinite(y)
    corr = np.full(NV.shape[1], np.nan)
    for k in range(NV.shape[1]):                         # cheap: ~50 cols, pure numpy
        m = np.isfinite(x[:, k]) & ym
        if m.sum() < 100:
            continue
        xa, ya = x[m, k], y[m]
        xa = xa - xa.mean(); ya = ya - ya.mean()
        d = np.sqrt((xa @ xa) * (ya @ ya))
        if d > 0:
            corr[k] = float(xa @ ya / d)
    imp_now = impulses(node_closes).iloc[-1]
    rows = [dict(node=node, node_name=NODES.get(node, (node,))[0],
                 follow_corr=round(float(corr[k]), 2),
                 node_z=round(float(imp_now.get(node, np.nan)), 2))
            for k, node in enumerate(nc.columns) if np.isfinite(corr[k])]
    df = pd.DataFrame(rows).dropna()
    if df.empty:
        return df
    df = df.reindex(df.follow_corr.abs().sort_values(ascending=False).index).head(top)
    df["push"] = (df.follow_corr * df.node_z).round(2)
    return df.reset_index(drop=True)


# ── watchlist persistence ────────────────────────────────────────────
_GENERIC_WL_SOURCES = {
    "", "stock lookup", "lookup", "watchlist", "url", "manual", "restored",
    "nan", "none", "nat", "—", "-",
}


def watchlist_clean_source(raw, note: str = "") -> str:
    """Strip missing/NaN scanner tags. Infer ShakeOut from the old note."""
    if raw is None:
        s = ""
    elif isinstance(raw, float) and not np.isfinite(raw):
        s = ""
    else:
        try:
            if pd.isna(raw):
                s = ""
            else:
                s = str(raw).strip()
        except Exception:
            s = str(raw).strip()
    if s.lower() in ("", "nan", "none", "nat", "—", "-"):
        s = ""
    n = str(note or "").strip().lower()
    if not s and n == "shakeout coil":
        return "ShakeOut"
    return s


def watchlist_source_label(raw, note: str = "") -> str:
    """Scanner column text. Never blank — untagged names are Stock Lookup."""
    return watchlist_clean_source(raw, note) or "Stock Lookup"


def _is_generic_wl_source(s: str) -> bool:
    return watchlist_clean_source(s).lower() in _GENERIC_WL_SOURCES


def _watchlist_ticker(item) -> str:
    return str((item or {}).get("ticker") or "").strip().upper()


_WATCHLIST_LOAD_OK = True
_WATCHLIST_MIRRORED = False
_WATCHLIST_LAST_GOOD = None


def watchlist_load_ok() -> bool:
    """False when a watchlist file exists but none of the copies could be read."""
    return bool(_WATCHLIST_LOAD_OK)


def _watchlist_store_paths() -> list:
    """Every place a restart might look: profile, repo data/, and temp.

    A Streamlit rebuild can wipe one of these. Saving the same full rows to
    each writable copy means the next start still finds the scanner tag,
    saved date, price, note, and scan snapshot.
    """
    import tempfile
    paths = []
    try:
        from mw_paths import user_data_dir
        paths.append(os.path.join(user_data_dir(), "data", "watchlist.json"))
    except Exception:
        pass
    paths.append(WATCHLIST_PATH)
    paths.append(os.path.join(tempfile.gettempdir(), "mw_" + os.path.basename(WATCHLIST_PATH)))
    out, seen = [], set()
    for path in paths:
        try:
            ap = os.path.abspath(path)
        except Exception:
            continue
        if ap not in seen:
            seen.add(ap)
            out.append(ap)
    return out


def _watchlist_blank(v) -> bool:
    if v is None:
        return True
    if isinstance(v, str):
        return not v.strip()
    if isinstance(v, (list, dict, tuple)):
        return len(v) == 0
    try:
        num = float(v)
    except (TypeError, ValueError):
        return False
    return isinstance(v, float) and not np.isfinite(num)


def _watchlist_json_safe(v):
    """Drop NaN and numpy types so the file and the bookmark both reload."""
    if v is None or isinstance(v, (str, bool, int)):
        return v
    if isinstance(v, float):
        return None if not np.isfinite(v) else v
    if isinstance(v, np.bool_):
        return bool(v)
    if isinstance(v, np.integer):
        return int(v)
    if isinstance(v, np.floating):
        num = float(v)
        return None if not np.isfinite(num) else num
    if isinstance(v, dict):
        return {str(k): _watchlist_json_safe(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_watchlist_json_safe(x) for x in v]
    return str(v)


def _watchlist_rows_text(items) -> str:
    safe = _watchlist_json_safe(items if isinstance(items, list) else [])
    return json.dumps(safe, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _watchlist_read_copies():
    """(mtime, rows) for every readable watchlist copy, oldest first."""
    found = []
    saw_file = False
    for path in _watchlist_store_paths():
        try:
            if not os.path.isfile(path):
                continue
            saw_file = True
            mtime = os.path.getmtime(path)
            with open(path, encoding="utf-8") as f:
                items = json.load(f)
        except Exception:
            continue
        if isinstance(items, list):
            found.append((mtime, items))
    found.sort(key=lambda pair: pair[0])
    return found, saw_file


def _watchlist_fill_row(dst: dict, src: dict, overwrite: bool) -> bool:
    """Copy saved fields onto dst. Returns True when dst changed.

    Blank incoming values never erase a stored field. `overwrite` replaces
    a stored value (backup restore). A reconstructed name-only row — no
    scan, no note, generic source — also takes the saved price and date
    from a richer incoming row so a ticker-only restart does not stick.
    """
    changed = False
    src_scan = src.get("scan") if isinstance(src.get("scan"), dict) else {}
    dst_scan = dst.get("scan") if isinstance(dst.get("scan"), dict) else {}
    thin = (not dst_scan) and _watchlist_blank(dst.get("note")) and (
        _is_generic_wl_source(dst.get("source")) or _watchlist_blank(dst.get("source")))
    richer = bool(src_scan) or not _watchlist_blank(src.get("note")) or (
        not _is_generic_wl_source(src.get("source")) and not _watchlist_blank(src.get("source")))
    take_identity = overwrite or (thin and richer)
    for key, val in src.items():
        if key == "ticker" or _watchlist_blank(val):
            continue
        if take_identity or _watchlist_blank(dst.get(key)):
            if dst.get(key) != val:
                dst[key] = val
                changed = True
    return changed


def watchlist_load() -> list:
    """Newest saved list, with blank fields filled from any older full copy.

    Membership comes from the newest file that actually has tickers, so a
    removed ticker stays removed and a stray empty copy cannot wipe the rest.
    Older copies only fill scanner, date, price, note, and scan when the
    newest row is missing them.
    """
    global _WATCHLIST_LOAD_OK, _WATCHLIST_MIRRORED, _WATCHLIST_LAST_GOOD
    found, saw_file = _watchlist_read_copies()
    if not found:
        _WATCHLIST_LOAD_OK = not saw_file
        if (not _WATCHLIST_LOAD_OK) and _WATCHLIST_LAST_GOOD:
            return json.loads(_watchlist_rows_text(_WATCHLIST_LAST_GOOD))
        return []
    _WATCHLIST_LOAD_OK = True

    def _has_tickers(rows) -> bool:
        return any(isinstance(r, dict) and _watchlist_ticker(r) for r in rows)

    base_i = len(found) - 1
    if not _has_tickers(found[-1][1]):
        for i in range(len(found) - 2, -1, -1):
            if _has_tickers(found[i][1]):
                base_i = i
                break
    newest = found[base_i][1]
    by = {}
    items = []
    for raw in newest:
        if not isinstance(raw, dict):
            continue
        row = _watchlist_json_safe(raw)
        if not isinstance(row, dict):
            continue
        ticker = _watchlist_ticker(row)
        if not ticker or ticker in by:
            continue
        row["ticker"] = ticker
        items.append(row)
        by[ticker] = row
    for _mtime, older in found[:base_i]:
        for raw in older:
            if not isinstance(raw, dict):
                continue
            ticker = _watchlist_ticker(raw)
            cur = by.get(ticker)
            if cur is None:
                continue
            _watchlist_fill_row(cur, _watchlist_json_safe(raw) or {}, overwrite=False)
    dirty = False
    for row in items:
        label = watchlist_source_label(row.get("source"), row.get("note"))
        if row.get("source") != label:
            row["source"] = label
            dirty = True
        scans = row.get("scans") if isinstance(row.get("scans"), dict) else {}
        scan = row.get("scan") if isinstance(row.get("scan"), dict) else {}
        if scan and label and label not in scans:
            scans = dict(scans)
            scans[label] = scan
            row["scans"] = scans
            dirty = True
        elif scans and not isinstance(row.get("scans"), dict):
            row["scans"] = scans
            dirty = True
    if dirty or _watchlist_rows_text(items) != _watchlist_rows_text(newest) or not _WATCHLIST_MIRRORED:
        try:
            if watchlist_save(items):
                _WATCHLIST_MIRRORED = True
        except Exception as e:
            _log_exc("watchlist_load.backfill", e)
    if items:
        _WATCHLIST_LAST_GOOD = json.loads(_watchlist_rows_text(items))
    else:
        _WATCHLIST_LAST_GOOD = []
    for row in items:
        if "price_at_add" in row and row.get("price_at_add") is None:
            row["price_at_add"] = float("nan")
    return items


def watchlist_save(items: list) -> bool:
    """Write the full row list to every watchlist copy that will take it."""
    safe = _watchlist_json_safe(items if isinstance(items, list) else [])
    if not isinstance(safe, list):
        return False
    # A failed load must not write [] over the copies that still have names.
    if not safe and not _WATCHLIST_LOAD_OK:
        return False
    # Keep missing prices as null on disk. Callers still see NaN after load.
    ok = False
    payload = json.dumps(safe, indent=1, allow_nan=False)
    for path in _watchlist_store_paths():
        tmp = path + ".tmp"
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(payload)
            os.replace(tmp, path)
            ok = True
        except Exception as e:
            _log_exc("watchlist_save", e)
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
            except Exception:
                pass
    return ok


def watchlist_to_json(items, indent=2) -> str:
    """Pretty JSON of every stored field. NaN prices become null."""
    safe = _watchlist_json_safe(items if isinstance(items, list) else [])
    return json.dumps(safe, indent=indent, allow_nan=False)


def watchlist_pack(items) -> str:
    """URL-safe gzip of the full watchlist, stable across reruns."""
    import base64
    import gzip
    raw = _watchlist_rows_text(items).encode("utf-8")
    blob = gzip.compress(raw, compresslevel=6, mtime=0)
    return base64.urlsafe_b64encode(blob).decode("ascii").rstrip("=")


def watchlist_unpack(blob) -> list:
    """Inverse of watchlist_pack. Empty when the bookmark is not a full copy."""
    import base64
    import gzip
    text = str(blob or "").strip()
    if not text:
        return []
    pad = "=" * (-len(text) % 4)
    raw = gzip.decompress(base64.urlsafe_b64decode(text + pad))
    items = json.loads(raw.decode("utf-8"))
    return items if isinstance(items, list) else []


def watchlist_merge_rows(rows, overwrite: bool = False) -> int:
    """Insert saved rows or fill fields the file is missing.

    Returns how many tickers were added or updated. Existing non-blank
    fields stay unless overwrite is set (backup restore) or the stored row
    is only a ticker reconstructed as Stock Lookup.
    """
    if not isinstance(rows, list):
        return 0
    items = watchlist_load()
    if not items and not watchlist_load_ok():
        return 0
    by = {}
    for row in items:
        if isinstance(row, dict):
            ticker = _watchlist_ticker(row)
            if ticker:
                by[ticker] = row
    changed_n = 0
    dirty = False
    for raw in rows:
        if isinstance(raw, str):
            raw = {"ticker": raw}
        if not isinstance(raw, dict):
            continue
        clean = _watchlist_json_safe(raw)
        if not isinstance(clean, dict):
            continue
        ticker = _watchlist_ticker(clean)
        if not ticker:
            continue
        clean["ticker"] = ticker
        added = watchlist_normalize_added(clean.get("added"))
        if added:
            clean["added"] = added
        elif "added" in clean:
            clean.pop("added", None)
        if not _watchlist_blank(clean.get("source")) or not _watchlist_blank(clean.get("note")):
            clean["source"] = watchlist_source_label(clean.get("source"), clean.get("note"))
        cur = by.get(ticker)
        if cur is None:
            if _watchlist_blank(clean.get("added")):
                clean["added"] = watchlist_stamp_date()
            if _watchlist_blank(clean.get("source")):
                clean["source"] = watchlist_source_label("", clean.get("note"))
            items.append(clean)
            by[ticker] = clean
            changed_n += 1
            dirty = True
            continue
        if _watchlist_fill_row(cur, clean, overwrite=overwrite):
            changed_n += 1
            dirty = True
    if dirty:
        watchlist_save(items)
    return changed_n


def watchlist_entry(ticker: str):
    """Case-insensitive watchlist row, or None."""
    t = str(ticker or "").strip().upper()
    if not t:
        return None
    return next((w for w in watchlist_load() if _watchlist_ticker(w) == t), None)


def _ny_calendar_date():
    """America/New_York calendar date. Avoids UTC-tomorrow on Cloud hosts."""
    try:
        now = pd.Timestamp.now(tz="America/New_York")
        return date(int(now.year), int(now.month), int(now.day))
    except Exception:
        return date.today()


def watchlist_stamp_date() -> str:
    """UTC ISO save stamp. Display converts to the viewer's timezone."""
    try:
        now = pd.Timestamp.now(tz="UTC")
        return now.strftime("%Y-%m-%dT%H:%M:%SZ")
    except Exception:
        return str(date.today())


def watchlist_normalize_added(raw) -> str:
    """Keep date-only rows; coerce timed stamps to UTC ISO.

    Date-only YYYY-MM-DD stays a calendar date. Timed values (ISO, Z, or the
    older 'YYYY-MM-DD HH:MM ET' form) become UTC ISO so the UI can show them
    in the user's timezone.
    """
    if raw is None:
        return ""
    s = str(raw).strip()
    if not s or s.lower() in ("nan", "nat", "none", "—"):
        return ""
    if len(s) == 10 and s[4] == "-" and s[7] == "-" and s[:10].replace("-", "").isdigit():
        return s[:10]
    et = s.endswith(" ET")
    body = s[:-3].strip() if et else s
    has_time = ("T" in body) or (":" in body) or body.endswith("Z") or body.endswith("z")
    try:
        ts = pd.to_datetime(body, errors="coerce")
        if pd.isna(ts):
            return s[:10] if len(s) >= 10 and s[0].isdigit() else ""
        if not has_time:
            return str(pd.Timestamp(ts).date())
        if getattr(ts, "tzinfo", None) is not None:
            ts = ts.tz_convert("UTC")
        elif et:
            ts = ts.tz_localize("America/New_York").tz_convert("UTC")
        else:
            ts = ts.tz_localize("UTC")
        return pd.Timestamp(ts).strftime("%Y-%m-%dT%H:%M:%SZ")
    except Exception:
        pass
    return s[:10] if len(s) >= 10 and s[0].isdigit() else ""


def watchlist_format_added(raw, tz_name: str | None = None) -> str:
    """Watchlist Saved cell: calendar day only, in the viewer's timezone."""
    s = watchlist_normalize_added(raw)
    if not s:
        return "—"
    tz_name = str(tz_name or "").strip() or None
    try:
        if len(s) == 10 and s[4] == "-" and s[7] == "-":
            ts = pd.to_datetime(s, errors="coerce")
            if pd.isna(ts):
                return s
            return f"{ts.strftime('%b')} {int(ts.day)}"
        ts = pd.to_datetime(s, errors="coerce", utc=True)
        if pd.isna(ts):
            return s
        if tz_name:
            try:
                ts = ts.tz_convert(tz_name)
            except Exception:
                pass
        return f"{ts.strftime('%b')} {int(ts.day)}"
    except Exception:
        return s


def watchlist_scan_snapshot(row) -> dict:
    """JSON-safe copy of a scanner row, stored on the watchlist.

    Every scalar field is kept, including each scanner's own columns.
    Short lists (reasons, tags) are kept too. Raw price history, nested
    market payloads, speech text, and snippets are not — those are not
    fields a watchlist card can show.
    """
    if row is None:
        return {}
    try:
        items = row.to_dict() if hasattr(row, "to_dict") else dict(row)
    except Exception:
        return {}
    out = {}
    for key, val in items.items():
        name = str(key)
        if name.startswith("_") or name in ("Snippet", "Speech"):
            continue
        cleaned = _watchlist_scan_value(val)
        if cleaned is None or cleaned == "" or cleaned == []:
            continue
        if isinstance(cleaned, dict):
            for child, item in cleaned.items():
                dest = child if child not in out else f"{name} {child}"
                out[dest] = item
            continue
        out[name] = cleaned
    return out


def watchlist_merge_settings(snap, settings) -> dict:
    """Copy scan-control settings onto a row snapshot as 'Setting: …' fields."""
    out = dict(snap) if isinstance(snap, dict) else {}
    if not isinstance(settings, dict):
        return out
    for key, val in settings.items():
        name = str(key or "").strip()
        if not name:
            continue
        cleaned = _watchlist_scan_value(val)
        if cleaned is None or cleaned == "":
            continue
        out[f"Setting: {name}"] = cleaned
    return out


def _wl_setting_yn(state, *keys):
    for key in keys:
        if key in state:
            return "On" if state.get(key) else "Off"
    return None


def _wl_setting_sectors(val):
    if val is None:
        return "All"
    if isinstance(val, str):
        text = val.strip()
        return text or "All"
    try:
        seq = [str(s).strip() for s in val if str(s).strip()]
    except TypeError:
        return "All"
    if not seq or len(seq) >= 11:
        return "All"
    if len(seq) > 8:
        return f"{len(seq)} sectors"
    return " · ".join(seq)


def _wl_setting_session(state, prefix: str):
    mode = state.get(f"{prefix}_flowmode")
    if mode == "Range":
        n = state.get(f"{prefix}_flowrange")
        try:
            return f"last {int(n)} sessions"
        except (TypeError, ValueError):
            return "session range"
    pick = state.get(f"{prefix}_flowday")
    if pick:
        return str(pick)
    return None


def watchlist_settings_from_state(source: str, state) -> dict:
    """Read the scan-control widgets for `source` from Streamlit session_state."""
    if not isinstance(state, dict) and not hasattr(state, "get"):
        return {}
    src = watchlist_source_label(source) if source else ""
    out = {}

    def put(name, val):
        if val is None or val == "":
            return
        if isinstance(val, (list, tuple)):
            if not val:
                return
            val = " · ".join(str(x) for x in val if str(x).strip())
            if not val:
                return
        out[name] = val

    def cats(prefix, thatbiz_extra=None):
        put("Catalysts", _wl_setting_yn(state, f"{prefix}_use_cat"))
        biz_keys = [f"{prefix}_thatbiz"]
        if thatbiz_extra:
            biz_keys.append(thatbiz_extra)
        if any(state.get(k) for k in biz_keys):
            put("3 Magic Rules", "On")
        elif any(k in state for k in biz_keys):
            put("3 Magic Rules", "Off")
        put("SAFE FROM AI", _wl_setting_yn(state, f"{prefix}_safe_ai"))
        put("Shortages", _wl_setting_yn(state, f"{prefix}_shortage"))

    if src == "TOP20":
        snap = state.get("top20_snap") if isinstance(state.get("top20_snap"), dict) else {}
        mode = snap.get("mode") or state.get("top20_mode")
        labels = {
            "cascade": "Cascade Score", "forecast": "Best Odds",
            "felix": "Felix Quality", "macro": "Macro only",
        }
        put("Engine", labels.get(mode) or state.get("top20_method") or mode)
        put("Lens", state.get("top20_lens"))
        if snap.get("lens_key") in ("off", "auto") or snap.get("lens_key"):
            key = snap.get("lens_key")
            if key == "off":
                put("Lens", "Off — no macro tilt")
            elif key == "auto":
                put("Lens", state.get("top20_lens") or "Auto")
        put("Session", _wl_setting_session(state, "t20"))
        put("Sectors", _wl_setting_sectors(state.get("top20_sectors")))
        put("Sector-flow", _wl_setting_yn(state, "top20_flow"))
        put("How many", state.get("top20_count"))
        if mode == "forecast" or str(state.get("top20_method") or "").startswith("🔮"):
            put("Universe", "Entire market" if state.get("forecast_all_toggle", True)
                else "Cascade shortlist")
        cats("top20")
    elif src == "Apex Flow":
        put("Mode", state.get("apex_ui_mode"))
        put("Timeframe", state.get("apex_tf") or "1 Day")
        put("How many", state.get("apex_top") or 30)
        put("Min score", state.get("apex_minscore") or 80)
        put("Lens", state.get("apex_lens"))
        put("Session", _wl_setting_session(state, "apex"))
        put("Sectors", _wl_setting_sectors(state.get("apex_sectors")))
        put("CALM only", _wl_setting_yn(state, "apex_calm"))
        put("Relative strength", _wl_setting_yn(state, "apex_rs"))
        put("Min price", state.get("apex_px"))
        cats("apex")
    elif src == "POC Future":
        put("Mode", state.get("poc_ui_mode"))
        put("Preset", state.get("poc_preset"))
        put("How many", state.get("poc_top"))
        put("Max bars since trigger", state.get("poc_fresh"))
        put("Coil length", state.get("poc_accum"))
        put("Max range (x ATR)", state.get("poc_rng"))
        put("Session", _wl_setting_session(state, "poc"))
        put("Sectors", _wl_setting_sectors(state.get("poc_sectors")))
        cats("poc")
    elif src == "ShakeOut":
        put("Mode", state.get("sw_ui_mode"))
        put("Lens", state.get("sw_lens"))
        put("Session", _wl_setting_session(state, "sw"))
        put("Sectors", _wl_setting_sectors(state.get("sw_sectors")))
        put("Min shakeout", state.get("sw_min_shakeout"))
        put("How many", state.get("sw_n_show"))
        cats("sw")
    elif src == "Hybrid Screener":
        put("Universe", state.get("hs_exchange"))
        put("Max price", state.get("hs_max_price"))
        put("Min score", state.get("hs_min_score"))
        put("How many", state.get("hs_top_n"))
        put("Session", _wl_setting_session(state, "hs"))
        put("Sectors", _wl_setting_sectors(state.get("hs_sectors")))
        ma50 = state.get("hs_ma50")
        put("50-day MA", None if ma50 in (None, "off") else ma50)
        if state.get("hs_range"):
            put("Tight range", f"{state.get('hs_range_days')}d / {state.get('hs_range_pct')}%")
        if state.get("hs_pe_filter"):
            put("P/E filter", state.get("hs_pe_range"))
        if state.get("hs_rev_filter"):
            put("Revenue growth", f"{state.get('hs_rev_min')}%+")
        if state.get("hs_ipo"):
            put("Recent listings", f"first print ≤ {state.get('hs_ipo_days')}d")
        cats("hs", "hs_gate_thatbiz")
    elif src == "Ignition Scanner":
        put("All presets", _wl_setting_yn(state, "ig_all_presets_mode"))
        put("Source", state.get("ig_source"))
        put("Preset", state.get("ig_sector_preset"))
        put("How many", state.get("ig_top_n"))
        put("Alert threshold", state.get("ig_alert_th"))
        put("Candidate pool", state.get("ig_pool_size"))
        put("Min price", state.get("ig_min_price"))
    elif src == "Key Word Search":
        put("Keyword", state.get("kw_query"))
        lo, hi = state.get("kw_min"), state.get("kw_max")
        if lo is not None or hi is not None:
            put("Price range", f"${float(lo or 0):,.0f}–${float(hi or 0):,.0f}")
        put("How many", state.get("kw_top"))
        cats("kw")
    elif src == "Trump Effect":
        put("From", str(state.get("te_from") or ""))
        put("To", str(state.get("te_to") or ""))
        put("Max sources", state.get("te_n"))
        put("Phrase", state.get("te_query"))
        put("Mode", state.get("te_mode"))
        cats("te")
    elif src == "Undervalued":
        put("How many", state.get("uv_top"))
        put("Min price", state.get("uv_px"))
        put("Min $ volume (M)", state.get("uv_dv"))
        put("Min market cap (M)", state.get("uv_mcap"))
        cats("uv")
    return out


def _watchlist_scan_value(val):
    """One JSON-safe scan field. None means 'do not store'."""
    if val is None:
        return None
    if isinstance(val, (np.ndarray, pd.Series, pd.DataFrame)):
        return None
    if isinstance(val, (bool, np.bool_)):
        return bool(val)
    if isinstance(val, (int, np.integer)) and not isinstance(val, bool):
        return int(val)
    if isinstance(val, (float, np.floating)):
        num = float(val)
        return round(num, 4) if np.isfinite(num) else None
    if isinstance(val, str):
        text = val.strip()
        if not text or text.lower() in ("nan", "none", "nat"):
            return None
        return text[:500] + "..." if len(text) > 503 else text
    if isinstance(val, dict):
        flat = {}
        for key, item in val.items():
            name = str(key)
            if name.startswith("_") or name in ("Snippet", "Speech"):
                continue
            cleaned = _watchlist_scan_value(item)
            if cleaned is None or isinstance(cleaned, (dict, list)):
                continue
            flat[name] = cleaned
        return flat or None
    if isinstance(val, (list, tuple)):
        if len(val) > 24:
            return None
        bits = []
        for item in val:
            cleaned = _watchlist_scan_value(item)
            if cleaned is None or isinstance(cleaned, (dict, list)):
                continue
            bits.append(str(cleaned))
        if not bits:
            return None
        text = " · ".join(bits)
        return text[:500] + "..." if len(text) > 503 else text
    try:
        num = float(val)
    except (TypeError, ValueError):
        num = None
    if num is not None:
        return round(num, 4) if np.isfinite(num) else None
    text = str(val).strip()
    if not text or text.lower() in ("nan", "none", "nat"):
        return None
    return text[:500] + "..." if len(text) > 503 else text


_WL_SCAN_GROUPS = (
    ("Rank and score", (
        "#", "Score", "Felix", "Fit", "StormScore", "Ignition", "Fuel",
        "NightlyRank", "Tech", "Quality", "Tailwind", "Tests", "Adj", "Data",
    )),
    ("Price and range", (
        "Price", "Live", "Chg %", "Chg%", "Gap %", "RangePos", "RangeHigh",
        "RangeLow", "MA50", "RSI", "RSI5", "RVOL", "Surge", "VolRatio", "Vol%",
        "Vel %/5m", "Accel", "VWAP+", "VWAP cross", "HOD", "MACD cross",
    )),
    ("Quality", (
        "ROIC", "ROIC Trend", "OE Yield", "Piotroski", "P/E", "RevGrowth",
        "OwnerEarnings", "Div Yield", "Div Rate", "MarketCap",
    )),
    ("Setup", (
        "Shakeout", "Stage", "Macro", "MacroFit", "SecFlow", "Resid21", "Ret5",
        "SuggestedStop", "Short%Flt", "Short % Float", "Days to Cover",
        "InsiderNet$", "News48h", "First print", "Days listed", "Igniting",
        "Gap reversal",
    )),
    ("Why it flagged", (
        "Why", "Signals", "Catalysts", "▲ Up", "▼ Down", "MFI_Signal",
    )),
)

_WL_PCT_FRACTION = {
    "RangePos", "RevGrowth", "RevenueGrowth", "EarningsGrowth",
    "Short % Float", "Div Yield", "Win%", "ExpR",
    "ROIC", "OE Yield", "OE_Yield", "ROIC Trend", "ROIC_Trend",
    "Gross Margin", "GrossMargin", "Pricing power",
}
_WL_PCT_POINTS = {"Chg %", "Chg%", "Gap %", "Vel %/5m", "Short%Flt", "Vol%"}
_WL_MONEY = {
    "Price", "Live", "SuggestedStop", "MA50", "RangeHigh", "RangeLow",
    "InsiderNet$", "OwnerEarnings", "Div Rate",
}
_WL_BIG_MONEY = {"MarketCap"}


def watchlist_format_field(key, val) -> str:
    """Plain-language value for one saved scanner field."""
    if isinstance(val, bool):
        return "Yes" if val else "No"
    if isinstance(val, dict):
        bits = [f"{k} {watchlist_format_field(k, v)}" for k, v in val.items()]
        return " · ".join(bits[:8])
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        num = float(val)
        if not np.isfinite(num):
            return ""
        name = str(key)
        if name in _WL_BIG_MONEY:
            absn = abs(num)
            if absn >= 1e12:
                return f"${num / 1e12:.2f}T"
            if absn >= 1e9:
                return f"${num / 1e9:.2f}B"
            if absn >= 1e6:
                return f"${num / 1e6:.1f}M"
            return f"${num:,.0f}"
        if name in _WL_MONEY:
            return f"${num:,.2f}"
        if name in _WL_PCT_FRACTION and abs(num) <= 5:
            return f"{num:.1%}"
        if name in _WL_PCT_POINTS:
            return f"{num:+.1f}%" if name != "Short%Flt" else f"{num:.1f}%"
        if name in ("MacroFit", "VolRatio", "RVOL", "Surge", "P/E", "Accel"):
            return f"{num:.2f}".rstrip("0").rstrip(".")
        if float(num).is_integer() and abs(num) >= 10:
            return f"{int(num)}"
        text = f"{num:.2f}".rstrip("0").rstrip(".")
        return text
    return str(val).strip()


def watchlist_scan_sections(scan) -> list:
    """Saved fields grouped for reading. Unknown scanner columns still appear."""
    if not isinstance(scan, dict) or not scan:
        return []
    used = set()
    sections = []
    setting_pairs = []
    for key in scan:
        name = str(key)
        if not name.startswith("Setting:"):
            continue
        text = watchlist_format_field(key, scan[key])
        if not text:
            continue
        setting_pairs.append((name.split(":", 1)[-1].strip() or name, text))
        used.add(key)
    if setting_pairs:
        sections.append(("Scan settings", setting_pairs))
    for title, keys in _WL_SCAN_GROUPS:
        pairs = []
        for key in keys:
            if key not in scan:
                continue
            text = watchlist_format_field(key, scan[key])
            if not text:
                continue
            pairs.append((key, text))
            used.add(key)
        if pairs:
            sections.append((title, pairs))
    other = []
    for key in sorted(scan, key=lambda k: str(k).lower()):
        if key in used or key in ("Ticker", "ticker"):
            continue
        text = watchlist_format_field(key, scan[key])
        if text:
            other.append((str(key), text))
    if other:
        sections.append(("Other saved fields", other))
    return sections


def watchlist_scan_headline(scan) -> str:
    """One short line for the watchlist table. The card holds the rest."""
    if not isinstance(scan, dict) or not scan:
        return ""
    bits = []
    for key in ("Setting: Engine", "Setting: Preset", "Setting: Keyword"):
        if key in scan and scan[key] not in ("", None):
            text = watchlist_format_field(key, scan[key])
            if text:
                bits.append(text)
            break
    for key in ("Score", "Felix", "StormScore", "Fit", "Shakeout", "Ignition"):
        if key in scan and scan[key] not in ("", None):
            bits.append(f"{key} {watchlist_format_field(key, scan[key])}")
            break
    for key in ("RSI", "RVOL", "Stage", "MacroFit", "Fuel", "Why", "Signals"):
        if key in scan and scan[key] not in ("", None):
            text = watchlist_format_field(key, scan[key])
            if len(text) > 48:
                text = text[:45] + "..."
            bits.append(f"{key} {text}")
            break
    if bits:
        return " · ".join(bits)
    for key, val in scan.items():
        if str(key) in ("Ticker", "ticker", "Sector", "Price") or str(key).startswith("Setting:"):
            continue
        text = watchlist_format_field(key, val)
        if text:
            if len(text) > 48:
                text = text[:45] + "..."
            return f"{key} {text}"
    return ""


def watchlist_scan_blurb(scan) -> str:
    """One line of the scan numbers saved with a watchlist row."""
    return watchlist_scan_headline(scan)


def watchlist_saved_scans(row) -> dict:
    """Scanner name → field dict. One ticker can keep more than one scanner."""
    if not isinstance(row, dict):
        return {}
    out = {}
    scans = row.get("scans")
    if isinstance(scans, dict):
        for key, val in scans.items():
            if isinstance(val, dict) and val:
                out[str(key)] = val
    if not out and isinstance(row.get("scan"), dict) and row.get("scan"):
        label = watchlist_source_label(row.get("source"), row.get("note")) or "Saved"
        out[label] = row["scan"]
    return out


def _watchlist_store_scan(row: dict, snap: dict, source: str, note: str = "") -> bool:
    """Keep this scanner's fields without erasing a different scanner's card."""
    if not isinstance(snap, dict) or not snap:
        return False
    label = watchlist_source_label(source, note) or "Saved"
    scans = dict(row.get("scans")) if isinstance(row.get("scans"), dict) else {}
    old = row.get("scan") if isinstance(row.get("scan"), dict) else {}
    old_label = watchlist_source_label(row.get("source"), row.get("note"))
    if old and old_label and old_label not in scans:
        scans[old_label] = old
    changed = scans.get(label) != snap or row.get("scan") != snap
    scans[label] = snap
    row["scans"] = scans
    row["scan"] = snap
    return changed


def watchlist_add(ticker: str, price: float, note: str = "", source: str = "",
                  added: str = "", scan=None, settings=None) -> bool:
    """Add a ticker, or update its scanner tag if it's already saved.

    `source` is the Scan Hub scanner (or Stock Lookup) that found it.
    A later Stock Lookup / watchlist open will not wipe an existing scanner
    tag. A real scanner WILL fill a blank tag and will upgrade a generic
    "Stock Lookup" tag — that's the "which scanner found it" column.
    `added` keeps a backup/restore date; new saves use the NY session stamp.
    Returns True if this ticker was newly added.
    """
    ticker = str(ticker or "").strip().upper()
    if not ticker:
        return False
    src = watchlist_clean_source(source, note)
    note = str(note or "").strip()
    items = watchlist_load()
    if not items and not watchlist_load_ok():
        return False
    existing = next((w for w in items if _watchlist_ticker(w) == ticker), None)
    if existing:
        changed = False
        old_src = watchlist_clean_source(existing.get("source"), existing.get("note"))
        if src and _is_generic_wl_source(old_src) and not _is_generic_wl_source(src):
            existing["source"] = src
            changed = True
        elif src and not old_src:
            existing["source"] = src
            changed = True
        elif not old_src:
            existing["source"] = watchlist_source_label(src, note)
            changed = True
        if note and not str(existing.get("note") or "").strip():
            existing["note"] = note
            changed = True
        if not watchlist_normalize_added(existing.get("added")):
            existing["added"] = watchlist_stamp_date()
            changed = True
        snap = watchlist_scan_snapshot(scan) if scan else {}
        if settings:
            snap = watchlist_merge_settings(snap, settings)
        if _watchlist_store_scan(existing, snap, src or existing.get("source") or "", note):
            changed = True
        if changed:
            watchlist_save(items)
        return False
    try:
        px = round(float(price), 2)
    except Exception:
        px = float("nan")
    snap = watchlist_scan_snapshot(scan) if scan else {}
    if settings:
        snap = watchlist_merge_settings(snap, settings)
    row = dict(ticker=ticker,
               added=watchlist_normalize_added(added) or watchlist_stamp_date(),
               price_at_add=px, note=note,
               source=watchlist_source_label(src, note))
    if snap:
        _watchlist_store_scan(row, snap, row["source"], note)
    items.append(row)
    watchlist_save(items)
    return True


def watchlist_remove(ticker: str):
    t = str(ticker or "").strip().upper()
    items = watchlist_load()
    if not items and not watchlist_load_ok():
        return
    watchlist_save([w for w in items if _watchlist_ticker(w) != t])


def watchlist_is_favorite(row) -> bool:
    if not isinstance(row, dict):
        return False
    return bool(row.get("favorite"))


def watchlist_set_favorite(ticker: str, on: bool) -> bool:
    """Star / unstar a watchlist row. Does not change scanner, date, or price."""
    t = str(ticker or "").strip().upper()
    if not t:
        return False
    items = watchlist_load()
    dirty = False
    for w in items:
        if _watchlist_ticker(w) != t:
            continue
        cur = bool(w.get("favorite"))
        if bool(on) and not cur:
            w["favorite"] = True
            dirty = True
        elif not on and cur:
            w.pop("favorite", None)
            dirty = True
        break
    if dirty:
        watchlist_save(items)
    return dirty


def trump_list_load() -> dict:
    """First-seen Trump Effect dump-list prices. Not the watchlist."""
    try:
        with open(_data_read_path(TRUMP_LIST_PATH)) as f:
            items = json.load(f)
        return items if isinstance(items, dict) else {}
    except Exception:
        return {}


def trump_list_save(items: dict) -> bool:
    try:
        path = _data_write_path(TRUMP_LIST_PATH)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(items or {}, f, indent=1)
        os.replace(tmp, path)
        return True
    except Exception as e:
        _log_exc("trump_list_save", e)
        return False


def trump_list_ensure(prices: dict) -> dict:
    """Stamp first-seen prices. Existing tickers keep their original add price."""
    items = trump_list_load()
    dirty = False
    stamp = watchlist_stamp_date()
    for raw_tk, raw_px in (prices or {}).items():
        tk = str(raw_tk or "").strip().upper()
        if not tk or tk in items:
            continue
        try:
            px = round(float(raw_px), 2)
        except Exception:
            continue
        if not np.isfinite(px) or px <= 0:
            continue
        items[tk] = dict(price_at_add=px, added=stamp)
        dirty = True
    if dirty:
        trump_list_save(items)
    return items


# ═════════════════════════════════════════════════════════════════════
# IGNITION analyzer data chain: Alpaca → yfinance → nightly dump
# ═════════════════════════════════════════════════════════════════════
def _alpaca_ohlcv(ticker: str, days: int = 400) -> pd.DataFrame:
    """Single-symbol daily OHLCV bars from Alpaca (IEX feed)."""
    kid, sec = _alpaca_keys_simple()
    if not kid:
        return pd.DataFrame()
    hdr = {"APCA-API-KEY-ID": kid, "APCA-API-SECRET-KEY": sec}
    start = (date.today() - timedelta(days=days)).isoformat()
    rows, token = [], None
    while True:
        p = {"symbols": ticker, "timeframe": "1Day", "start": start,
             "limit": 10000, "adjustment": "all", "feed": "iex"}
        if token:
            p["page_token"] = token
        try:
            r = requests.get("https://data.alpaca.markets/v2/stocks/bars",
                             params=p, headers=hdr, timeout=30)
            if r.status_code != 200:
                return pd.DataFrame()
            j = r.json()
        except Exception:
            return pd.DataFrame()
        rows += (j.get("bars") or {}).get(ticker, [])
        token = j.get("next_page_token")
        if not token:
            break
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame([{ "Date": b["t"][:10], "Open": b["o"], "High": b["h"],
                         "Low": b["l"], "Close": b["c"], "Volume": b["v"]} for b in rows])
    df.index = pd.to_datetime(df.Date)
    return df.drop(columns=["Date"]).astype(float).sort_index()


# dump field → yfinance-style info key (IGNITION SCAN_FIELD_MAP equivalent)
DUMP_INFO_MAP = {
    "ShortPctFloat":   "shortPercentOfFloat",
    "DaysToCover":     "shortRatio",
    "P/E":             "trailingPE",
    "RevenueGrowth":   "revenueGrowth",
    "EarningsGrowth":  "earningsGrowth",
    "MarketCap":       "marketCap",
    "DividendYieldPct": "_divYieldPct",
    "DividendRate":    "dividendRate",
    "Piotroski":       "_scan_piotroski",
    "GoldenCross":     "_scan_golden_cross",
    "ROIC":            "_scan_roic",
    "ShortSqueeze":    "_scan_squeeze",
    "CleanSetupScore": "_scan_clean_setup",
    "MFI":             "_scan_mfi",
    "OE_Yield":        "_scan_oe_yield",
    "PCV":             "_scan_pcv",
}


def dump_analyzer_pack(ticker: str) -> dict:
    """The cached analyzer profile the nightly scan now stores per ticker.

    The scan already downloads `info` and the three statements for its scoring,
    so it writes the Stock Lookup fields alongside them. Reading them here turns
    a lookup that needed a live (slow, rate-limited) yfinance call into a local
    dict read. Returns {} for dumps written before this existed, in which case
    fetch_analyzer just falls back to the live path as it always did.
    """
    rec = _dump_record(ticker) or {}
    pack = rec.get("_analyzer")
    pack = dict(pack) if isinstance(pack, dict) else {}
    for k in _DUMP_EARN_KEYS:
        if pack.get(k) not in (None, "", []):
            continue
        v = rec.get(k)
        if v not in (None, "", []):
            pack[k] = v
    return pack


def _dump_record(ticker: str) -> dict:
    """One nightly-dump JSON record, alias-tolerant (BRK.B / BRK-B)."""
    try:
        raw = _dump_records_cache()
        key = str(ticker).strip().upper()
        rec = raw.get(key)
        if rec:
            return rec
        j = _ticker_index(key)
        if j is None:
            return {}
        hit = _PANEL_CACHE.get("panel")
        if not hit:
            return {}
        tks = hit[1][1]
        return raw.get(str(tks[j]).strip().upper()) or {}
    except Exception:
        return {}


_RECORDS_CACHE = {}


def _dump_records_cache() -> dict:
    """Ticker -> raw dump record, kept in-process (the gz is ~20MB)."""
    import gzip as _gz
    path = _data_read_path(LOCAL_DUMP_GZ)
    if not os.path.exists(path):
        return {}
    mt = os.path.getmtime(path)
    if _RECORDS_CACHE.get("mt") == mt:
        return _RECORDS_CACHE["by_ticker"]
    def _rows():
        # Stream one record at a time. json.load keeps the full ~150MB
        # history payload alive beside the slim ticker map.
        try:
            import ijson
        except ImportError:
            ijson = None
        if ijson is not None:
            try:
                with _gz.open(path, "rb") as f:
                    for row in ijson.items(f, "item", use_float=True):
                        yield row
                return
            except Exception as e:
                _log_exc("_dump_records_cache.ijson", e)
        with _gz.open(path, "rt", encoding="utf-8") as f:
            for row in json.load(f):
                yield row

    by = {}
    try:
        for r in _rows():
            if not isinstance(r, dict):
                continue
            tk = str(r.get("Ticker", "")).upper()
            if not tk:
                continue
            rec = {k: v for k, v in r.items() if k != "_hist"}
            an = rec.get("_analyzer")
            if isinstance(an, dict):
                rec["_analyzer"] = {
                    k: (v[:4000] if isinstance(v, str) and len(v) > 4000 else v)
                    for k, v in an.items()
                    if not isinstance(v, dict)
                    and (not isinstance(v, list)
                         or k == "eps_history"
                         or k in _DUMP_EARN_KEYS
                         or "earningsdate" in str(k).lower().replace("_", ""))
                }
            by[tk] = rec
            # BRK.B in the dump must also resolve as BRK-B (and the reverse).
            if "." in tk and "=" not in tk:
                left, _, right = tk.partition(".")
                if len(right) == 1 and right.isalpha():
                    by.setdefault(f"{left}-{right}", rec)
            elif tk.count("-") == 1:
                left, _, right = tk.partition("-")
                if len(right) == 1 and right.isalpha():
                    by.setdefault(f"{left}.{right}", rec)
    except Exception as e:
        _log_exc("_dump_records_cache", e)
        return {}
    import gc as _gc
    _gc.collect()
    _RECORDS_CACHE.clear()
    _RECORDS_CACHE["mt"] = mt
    _RECORDS_CACHE["by_ticker"] = by
    return by


ANALYZER_INFO_MAP = {
    "shortName": "shortName", "longName": "longName",
    "longBusinessSummary": "longBusinessSummary", "description": "description",
    "website": "website", "fullTimeEmployees": "fullTimeEmployees",
    "city": "city", "state": "state", "country": "country",
    "quoteType": "quoteType", "fundFamily": "fundFamily", "category": "category",
    "industry": "industry", "sector": "sector", "beta": "beta",
    "currentPrice": "currentPrice", "regularMarketPrice": "regularMarketPrice",
    "previousClose": "previousClose", "trailingPE": "trailingPE",
    "forwardPE": "forwardPE", "priceToBook": "priceToBook",
    "priceToSales": "priceToSalesTrailing12Months",
    "priceToSalesTrailing12Months": "priceToSalesTrailing12Months",
    "fiftyTwoWeekHigh": "fiftyTwoWeekHigh", "fiftyTwoWeekLow": "fiftyTwoWeekLow",
    "profitMargins": "profitMargins", "operatingMargins": "operatingMargins",
    "grossMargins": "grossMargins", "returnOnEquity": "returnOnEquity",
    "returnOnAssets": "returnOnAssets", "debtToEquity": "debtToEquity",
    "currentRatio": "currentRatio", "targetMeanPrice": "targetMeanPrice",
    "targetLowPrice": "targetLowPrice", "targetHighPrice": "targetHighPrice",
    "numberOfAnalystOpinions": "numberOfAnalystOpinions",
    "shortPercentOfFloat": "shortPercentOfFloat", "shortRatio": "shortRatio",
    "revenueGrowth": "revenueGrowth", "earningsGrowth": "earningsGrowth",
    "earningsDate": "earningsDate", "EarningsDate": "earningsDate",
    "earningsDateEnd": "earningsDateEnd", "EarningsDateEnd": "earningsDateEnd",
    "earningsDateEstimate": "earningsDateEstimate",
    "EarningsDateEstimate": "earningsDateEstimate",
    "lastEarningsDate": "lastEarningsDate",
    "LastEarningsDate": "lastEarningsDate",
    "marketCap": "marketCap", "dividendRate": "dividendRate",
    "dividendYield": "dividendYield", "floatShares": "floatShares",
    "sharesOutstanding": "sharesOutstanding",
    "_roce": "_roce", "_gross_margin": "_gross_margin",
    "_op_margin": "_op_margin", "_cf_margin": "_cf_margin",
    "_fcf_margin": "_fcf_margin",
}


def _eps_float(val):
    if val is None or val == "" or val == "--":
        return None
    if isinstance(val, str):
        val = val.replace("$", "").replace(",", "").replace("%", "").strip()
    try:
        f = float(val)
        return f if np.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _fiscal_key(label):
    """'Jun 2026' / Timestamp / 'FY Sep 2027' → (year, month) for merge+sort."""
    if label is None:
        return None
    s = str(label).strip()
    s = re.sub(r"^FY\s+", "", s, flags=re.I)
    ts = pd.to_datetime(s, errors="coerce")
    if pd.notna(ts):
        return (int(ts.year), int(ts.month))
    m = re.search(
        r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+(\d{2,4})",
        s, re.I)
    if not m:
        return None
    months = {n: i for i, n in enumerate(
        ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep",
         "oct", "nov", "dec"], 1)}
    yr = int(m.group(2))
    if yr < 100:
        yr += 2000
    return (yr, months[m.group(1)[:3].lower()])


def _fiscal_label(key) -> str:
    if not key:
        return ""
    names = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
             "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    return f"{names[int(key[1]) - 1]} {int(key[0])}"


def _surprise_pct(actual, estimate, raw=None):
    """Always a percent (4.5 = +4.5%). Recompute from actual/est when possible."""
    a, e = _eps_float(actual), _eps_float(estimate)
    if a is not None and e not in (None, 0):
        try:
            return (a - e) / abs(e) * 100.0
        except Exception:
            pass
    s = _eps_float(raw)
    if s is None:
        return None
    return s * 100.0 if abs(s) <= 1.5 else s


def _put_eps_hist(bag: dict, quarter, actual=None, estimate=None, surprise=None):
    key = _fiscal_key(quarter)
    if key is None:
        return
    row = bag.get(key) or dict(quarter=_fiscal_label(key), actual=None,
                               estimate=None, surprise=None)
    a, e = _eps_float(actual), _eps_float(estimate)
    if row["actual"] is None and a is not None:
        row["actual"] = a
    if row["estimate"] is None and e is not None:
        row["estimate"] = e
    if row["surprise"] is None:
        row["surprise"] = _surprise_pct(row["actual"], row["estimate"], surprise)
    bag[key] = row


def _yahoo_eps_history(tk) -> list[dict]:
    if tk is None or _yahoo_cooling():
        return []
    out = []
    try:
        eh = _yf_call(lambda t=tk: t.earnings_history)
        if eh is None or getattr(eh, "empty", True):
            return []
        cols = {str(c).lower(): c for c in eh.columns}
        ac = cols.get("epsactual")
        ec = cols.get("epsestimate")
        sc = cols.get("surprisepercent")
        for idx, row in eh.iterrows():
            a = row.get(ac) if ac else None
            e = row.get(ec) if ec else None
            s = row.get(sc) if sc else None
            if a is None and e is None:
                continue
            try:
                qd = pd.to_datetime(idx, errors="coerce")
                ql = qd.strftime("%b %Y") if pd.notna(qd) else str(idx)
            except Exception:
                ql = str(idx)
            out.append(dict(quarter=ql, actual=_eps_float(a),
                            estimate=_eps_float(e),
                            surprise=_surprise_pct(a, e, s)))
    except Exception as ex:
        _log_exc("yahoo_eps_history", ex)
    return out


def _yahoo_eps_forward(tk, info: dict | None) -> list[dict]:
    rows = []
    if tk is not None and not _yahoo_cooling():
        try:
            ee = _yf_call(lambda t=tk: t.earnings_estimate)
            if ee is not None and hasattr(ee, "empty") and not ee.empty:
                labels = {"0q": ("Next Qtr", "q"), "+1q": ("Qtr After", "q"),
                          "0y": ("This Year", "y"), "+1y": ("Next Year", "y")}
                cols = {str(c).lower(): c for c in ee.columns}
                av = cols.get("avg") or cols.get("average")
                nn = cols.get("numberofanalysts")
                for pk, (lab, kind) in labels.items():
                    if pk not in ee.index:
                        continue
                    row = ee.loc[pk]
                    est = _eps_float(row.get(av) if av else None)
                    na = row.get(nn) if nn else None
                    if est is None:
                        continue
                    try:
                        na = int(na) if na is not None and pd.notna(na) else None
                    except Exception:
                        na = None
                    rows.append(dict(period=lab, estimate=est, n_analysts=na,
                                     is_forward=True, kind=kind, slot=pk))
        except Exception as ex:
            _log_exc("yahoo_eps_forward", ex)
    if rows:
        return rows
    info = info or {}
    cy = _eps_float(info.get("epsCurrentYear"))
    ny = _eps_float(info.get("epsNextYear") or info.get("epsForward")
                    or info.get("forwardEps"))
    na = info.get("numberOfAnalystOpinions")
    try:
        na = int(na) if na is not None else None
    except Exception:
        na = None
    if cy is not None:
        rows.append(dict(period="This Year", estimate=cy, n_analysts=na,
                         is_forward=True, kind="y", slot="0y"))
    if ny is not None and ny != cy:
        rows.append(dict(period="Next Year", estimate=ny, n_analysts=na,
                         is_forward=True, kind="y", slot="+1y"))
    return rows


def _nasdaq_eps_surprise(tk: str) -> list[dict]:
    data = _nasdaq_api(f"/api/company/{tk}/earnings-surprise")
    if not data:
        return []
    table = (data.get("earningsSurpriseTable") or {}).get("rows") or []
    out = []
    for row in table:
        q = row.get("fiscalQtrEnd") or row.get("dateReported")
        a = _eps_float(row.get("eps"))
        e = _eps_float(row.get("consensusForecast"))
        s = _eps_float(str(row.get("percentageSurprise") or "").replace("%", ""))
        if q is None or (a is None and e is None):
            continue
        out.append(dict(quarter=str(q), actual=a, estimate=e,
                        surprise=_surprise_pct(a, e, s)))
    return out


def _nasdaq_eps_forecast(tk: str) -> tuple[list[dict], list[dict]]:
    data = _nasdaq_api(f"/api/analyst/{tk}/earnings-forecast")
    if not data:
        return [], []
    q_out, y_out = [], []
    for row in (data.get("quarterlyForecast") or {}).get("rows") or []:
        est = _eps_float(row.get("consensusEPSForecast"))
        if est is None:
            continue
        na = row.get("noOfEstimates")
        try:
            na = int(na) if na is not None else None
        except Exception:
            na = None
        q_out.append(dict(period=str(row.get("fiscalEnd") or "").strip(),
                          estimate=est, n_analysts=na, is_forward=True,
                          kind="q"))
    for row in (data.get("yearlyForecast") or {}).get("rows") or []:
        est = _eps_float(row.get("consensusEPSForecast"))
        if est is None:
            continue
        na = row.get("noOfEstimates")
        try:
            na = int(na) if na is not None else None
        except Exception:
            na = None
        end = str(row.get("fiscalEnd") or "").strip()
        y_out.append(dict(period=f"FY {end}" if end else "FY",
                          estimate=est, n_analysts=na, is_forward=True,
                          kind="y", fiscal=end))
    return q_out, y_out


def _merge_eps_forward(yahoo: list[dict], nq: list[dict],
                       ny: list[dict]) -> list[dict]:
    """Yahoo near-term (more analysts) + Nasdaq extra quarters/years."""
    yq = [r for r in yahoo if r.get("kind") == "q"]
    yy = [r for r in yahoo if r.get("kind") == "y"]
    out = []
    if nq:
        for i, row in enumerate(nq):
            est, na = row["estimate"], row.get("n_analysts")
            if i < len(yq):
                yest, yna = yq[i]["estimate"], yq[i].get("n_analysts") or 0
                if (yna or 0) >= (na or 0):
                    est, na = yest, yq[i].get("n_analysts")
            out.append(dict(period=row["period"], estimate=est, n_analysts=na,
                            is_forward=True, kind="q"))
    else:
        out.extend(yq)
    if ny:
        for i, row in enumerate(ny):
            est, na = row["estimate"], row.get("n_analysts")
            if i < len(yy):
                yest, yna = yy[i]["estimate"], yy[i].get("n_analysts") or 0
                if (yna or 0) >= (na or 0):
                    est, na = yest, yy[i].get("n_analysts")
            out.append(dict(period=row["period"], estimate=est, n_analysts=na,
                            is_forward=True, kind="y"))
    else:
        out.extend(yy)
    seen = set()
    uniq = []
    for r in out:
        k = (r.get("kind"), _fiscal_key(r.get("period")) or r.get("period"))
        if k in seen:
            continue
        seen.add(k)
        uniq.append(r)
    return uniq


def _month_end(year: int, month: int) -> date:
    if month == 12:
        return date(year, 12, 31)
    return date(year, month + 1, 1) - timedelta(days=1)


def _yahoo_report_schedule(tk) -> list[dict]:
    """Upcoming/recent prints from Yahoo earnings_dates: date, estimate, actual."""
    if tk is None or _yahoo_cooling():
        return []
    out = []
    try:
        ed = _yf_call(lambda t=tk: t.earnings_dates)
        if ed is None or getattr(ed, "empty", True):
            return []
        cols = {str(c).lower().replace(" ", ""): c for c in ed.columns}
        est_c = cols.get("epsestimate")
        act_c = cols.get("reportedeps")
        idx = ed.index
        if getattr(idx, "tz", None) is not None:
            try:
                idx = idx.tz_convert("America/New_York")
            except Exception:
                pass
        for i, (_, row) in enumerate(ed.iterrows()):
            d = _coerce_earn_date(idx[i] if i < len(idx) else row.name)
            if d is None:
                continue
            est = _eps_float(row.get(est_c) if est_c else None)
            act = _eps_float(row.get(act_c) if act_c else None)
            out.append(dict(date=d, estimate=est, actual=act))
    except Exception as ex:
        _log_exc("yahoo_report_schedule", ex)
    return out


def _stamp_eps_forward_dates(fwd: list[dict], reports: list[dict],
                             next_earn: date | None) -> list[dict]:
    """Label forward quarters by report date, not fiscal-period end.

    Nasdaq/Yahoo name the next print 'Sep 2026' because that quarter ended
    Sep 30 — even in late October, with the report still weeks away. The
    chart then paints September as a future bar and never shows Nov 11/16.
    """
    today = _ny_calendar_date()
    pending = sorted(
        [r for r in (reports or [])
         if r.get("date") and r.get("actual") is None
         and r["date"] >= today - timedelta(days=5)],
        key=lambda r: r["date"])
    used = set()
    out = []
    q_i = 0
    for raw in fwd or []:
        row = dict(raw)
        if row.get("kind") != "q":
            out.append(row)
            continue
        fiscal = str(row.get("period") or "")
        key = _fiscal_key(fiscal)
        end = _month_end(key[0], key[1]) if key else None
        matched = None
        if end is not None:
            for p in pending:
                d = p.get("date")
                if d is None or d in used:
                    continue
                if d >= end:
                    matched = p
                    break
        if matched is None and q_i == 0 and next_earn and next_earn not in used:
            matched = dict(date=next_earn)
        if matched is None and end is not None and end < today and next_earn and next_earn not in used:
            matched = dict(date=next_earn)
        if matched is not None:
            d = matched["date"]
            used.add(d)
            row["fiscal"] = fiscal
            row["period"] = f"{d:%b} {d.day}, {d.year}"
            row["report_date"] = d.isoformat()
        elif end is not None and end < today:
            row["fiscal"] = fiscal
            row["period"] = "Next Qtr" if q_i == 0 else f"Q+{q_i + 1}"
        q_i += 1
        out.append(row)
    return out


def _load_eps(ticker: str, tk, cached: list | None, info: dict | None,
              next_earn=None):
    """History + farthest published forward EPS. Dump cache, Nasdaq, Yahoo last."""
    tk_s = str(ticker).strip().upper()
    bag: dict = {}
    sources = []
    if cached:
        for q in cached:
            _put_eps_hist(bag, q.get("quarter"), q.get("actual"),
                          q.get("estimate"), q.get("surprise"))
        if bag:
            sources.append("Dump")
    cool = _yahoo_cooling()
    y_n = len(bag)
    if not cool:
        for q in _yahoo_eps_history(tk):
            _put_eps_hist(bag, q["quarter"], q.get("actual"), q.get("estimate"),
                          q.get("surprise"))
        if len(bag) > y_n:
            sources.append("Yahoo")
    n_surp = _nasdaq_eps_surprise(tk_s)
    n_hist = len(bag)
    for q in n_surp:
        _put_eps_hist(bag, q["quarter"], q.get("actual"), q.get("estimate"),
                      q.get("surprise"))
    if n_surp and (len(bag) > n_hist or "Yahoo" not in sources):
        sources.append("Nasdaq")
    if tk is not None and len(bag) < 4 and not _yahoo_cooling():
        try:
            qis = _yf_call(lambda t=tk: t.quarterly_income_stmt)
            if qis is not None and hasattr(qis, "empty") and not qis.empty:
                ri = {str(i).strip().lower(): i for i in qis.index}
                er = ri.get("diluted eps") or ri.get("basic eps")
                if er is not None:
                    for col in qis.columns:
                        v = qis.loc[er, col]
                        if pd.isna(v):
                            continue
                        try:
                            qd = pd.to_datetime(col, errors="coerce")
                            ql = qd.strftime("%b %Y") if pd.notna(qd) else str(col)
                        except Exception:
                            ql = str(col)
                        _put_eps_hist(bag, ql, actual=float(v))
        except Exception as ex:
            _log_exc("yahoo_qis_eps", ex)
    hist = [bag[k] for k in sorted(bag)][-12:]
    hist_keys = set(bag.keys())
    y_fwd = [] if _yahoo_cooling() else _yahoo_eps_forward(tk, info)
    nq, ny = _nasdaq_eps_forecast(tk_s)
    if nq:
        nq = [r for r in nq if (_fiscal_key(r.get("period")) not in hist_keys)]
    if nq or ny:
        if "Nasdaq" not in sources:
            sources.append("Nasdaq")
    if y_fwd and "Yahoo" not in sources:
        sources.append("Yahoo")
    fwd = _merge_eps_forward(y_fwd, nq, ny)
    reports = []
    if not _yahoo_cooling():
        try:
            reports = _yahoo_report_schedule(tk)
        except Exception:
            reports = []
    if next_earn is None:
        try:
            next_earn = resolve_earnings_date(ticker, tobj=tk)
        except Exception:
            next_earn = None
    fwd = _stamp_eps_forward_dates(fwd, reports, next_earn)
    src = " + ".join(sources) if sources else ""
    if nq:
        last_q = nq[-1].get("period") or ""
        last_y = (ny[-1].get("period") if ny else "") or ""
        extra = " through " + " / ".join(x for x in (last_q, last_y) if x)
        src = (src + extra) if src else extra.strip()
    return hist, fwd, src.strip(" +")


def fetch_analyzer(ticker: str):
    """Stock Analyzer data chain: nightly dump first, then Alpaca keys,
    then yfinance for remaining history, fundamentals, and EPS.
    Returns (info, hist, eps_history, eps_forward)."""
    ticker = str(ticker).strip().upper()
    os.environ.setdefault("YF_DISABLE_CURL_CFFI", "1")
    _issues, info = [], {}

    # ── Step 1: price history — dump → Alpaca → yfinance ────────────
    hist = pd.DataFrame()
    hist_src = None
    d = dump_ohlcv(ticker)
    if d is not None and not d.empty and len(d) >= 50:
        hist, hist_src = d, "dump"
    if hist.empty:
        h_a = _alpaca_ohlcv(ticker)
        if h_a is not None and len(h_a) >= 50:
            hist, hist_src = h_a, "alpaca"
    tk = None
    if not _yahoo_cooling():
        try:
            import yfinance as yf
            tk = _yf_call(lambda s=ticker: yf.Ticker(s))
        except Exception:
            pass
    if hist.empty and tk is not None:
        try:
            h = _yf_call(lambda t=tk: t.history(period="1y", interval="1d"))
            if h is not None and not h.empty:
                if isinstance(h.columns, pd.MultiIndex):
                    h.columns = h.columns.get_level_values(0)
                hist, hist_src = h, "yahoo"
        except Exception:
            pass
    if hist.empty:
        d = dump_ohlcv(ticker)
        if d is not None and not d.empty:
            hist, hist_src = d, "dump"
    if hist.empty:
        _issues.append("price history: no bars from the nightly dump, Alpaca, or Yahoo")

    # ── Step 2: fundamentals — cached pack first, live only if needed ─
    _pack = dump_analyzer_pack(ticker)
    if _pack:
        for k, v in _pack.items():
            if v is None or k in ("eps_history",):
                continue
            ik = ANALYZER_INFO_MAP.get(k, k)
            if k.startswith("_") and k not in ANALYZER_INFO_MAP:
                continue
            if info.get(ik) in (None, "", []):
                info[ik] = v
        info["_from_analyzer_cache"] = True
        if _pack.get("eps_history"):
            info["_cached_eps"] = _pack["eps_history"]

    _CORE = ("shortName", "industry", "targetMeanPrice", "profitMargins",
             "fiftyTwoWeekHigh", "beta", "forwardPE")
    if tk is not None and any(not info.get(k) for k in _CORE):
        try:
            live_info = _yf_call(lambda t=tk: t.info or {}) or {}
            if live_info and len(live_info) >= 3:
                for k, v in live_info.items():
                    if v is None:
                        continue
                    ik = ANALYZER_INFO_MAP.get(k, k)
                    if info.get(ik) in (None, "", []):
                        info[ik] = v
            elif not info:
                _issues.append("fundamentals: yfinance returned empty (rate-limited or no profile)")
        except Exception as _ie:
            m = str(_ie)[:80]
            if "404" in m or "Not Found" in m:
                _issues.append("fundamentals: not published for this symbol (ETFs/funds have none)")
            elif "429" in m or "rate" in m.lower():
                _issues.append("fundamentals: yfinance rate limit — retry shortly")
            elif not info:
                _issues.append(f"fundamentals: {m}")

    # ── Step 2b: extended profitability from the statements ──────────
    # Dump/info ratios first. Statements still run when ROCE or any
    # remaining margin is missing.
    if info.get("_gross_margin") is None and info.get("grossMargins"):
        info["_gross_margin"] = info["grossMargins"]
    if info.get("_op_margin") is None and info.get("operatingMargins"):
        info["_op_margin"] = info["operatingMargins"]
    try:
        _rev = float(info["totalRevenue"]) if info.get("totalRevenue") not in (None, "") else None
    except (TypeError, ValueError):
        _rev = None
    if _rev and _rev > 0:
        if info.get("_cf_margin") is None:
            try:
                ocf = info.get("operatingCashflow")
                if ocf not in (None, ""):
                    info["_cf_margin"] = float(ocf) / _rev
            except (TypeError, ValueError):
                pass
        if info.get("_fcf_margin") is None:
            try:
                fcf = info.get("freeCashflow")
                if fcf not in (None, ""):
                    info["_fcf_margin"] = float(fcf) / _rev
            except (TypeError, ValueError):
                pass

    def _srow(df_, *names):
        try:
            if df_ is None or not hasattr(df_, "empty") or df_.empty:
                return None
            ri = {str(i).strip().lower(): i for i in df_.index}
            for nm in names:
                k = ri.get(nm.lower())
                if k is not None:
                    col = df_.loc[k].dropna()
                    if len(col):
                        return float(col.iloc[0])   # most recent period
        except Exception:
            pass
        return None

    _need_stmt = any(info.get(k) is None for k in (
        "_gross_margin", "_op_margin", "_cf_margin", "_fcf_margin"))
    if tk is not None and _need_stmt:
        try:
            fin = _yf_call(lambda t=tk: t.financials)
            bs = _yf_call(lambda t=tk: t.balance_sheet)
            cf = _yf_call(lambda t=tk: t.cashflow)
            rev = _srow(fin, "Total Revenue", "Operating Revenue")
            opinc = _srow(fin, "Operating Income", "EBIT")
            gp = _srow(fin, "Gross Profit")
            ta = _srow(bs, "Total Assets")
            cliab = _srow(bs, "Current Liabilities",
                          "Total Current Liabilities")
            ocf = _srow(cf, "Operating Cash Flow",
                        "Total Cash From Operating Activities",
                        "Cash Flow From Continuing Operating Activities")
            fcf = _srow(cf, "Free Cash Flow")
            if fcf is None and ocf is not None:
                capex = _srow(cf, "Capital Expenditure")
                if capex is not None:
                    fcf = ocf + capex if capex < 0 else ocf - capex
            if opinc and ta and cliab and (ta - cliab) > 0:
                info["_roce"] = opinc / (ta - cliab)
            if rev and rev > 0:
                if gp is not None:
                    info["_gross_margin"] = gp / rev
                if opinc is not None:
                    info["_op_margin"] = opinc / rev
                if ocf is not None:
                    info["_cf_margin"] = ocf / rev
                if fcf is not None:
                    info["_fcf_margin"] = fcf / rev
        except Exception:
            pass
    # info-field fallbacks (TTM ratios from the profile)
    if info.get("_gross_margin") is None and info.get("grossMargins"):
        info["_gross_margin"] = info["grossMargins"]
    if info.get("_op_margin") is None and info.get("operatingMargins"):
        info["_op_margin"] = info["operatingMargins"]

    # ── Step 3: nightly dump fills whatever is still missing ─────────
    df_funds = dump_fundamentals(ticker)
    filled = []
    for dk, ik in DUMP_INFO_MAP.items():
        v = df_funds.get(dk)
        if v is None:
            continue
        if ik.startswith("_scan_") or ik.startswith("_div") or not info.get(ik):
            info[ik] = v
            filled.append(dk)
    if df_funds.get("Sector") and not info.get("sector"):
        info["sector"] = df_funds["Sector"]
    if filled:
        info["_from_scan_dump"] = True
        info["_dump_fields"] = filled

    # ── Step 4: EPS history + farthest published forward estimates ──
    # Yahoo near-term consensus, Nasdaq for extra quarters/years when Yahoo
    # is thin or rate-limited. Dump cache fills holes only.
    _ed = None
    try:
        _ed = resolve_earnings_date(ticker, tobj=tk)
        if _ed is not None:
            info["_next_earnings"] = _ed.isoformat()
    except Exception as _ee:
        _log_exc("fetch_analyzer.earnings_date", _ee)
    eps_history, eps_forward, eps_src = _load_eps(
        ticker, tk, info.get("_cached_eps"), info, next_earn=_ed)
    if eps_src:
        info["_eps_source"] = eps_src
    if not eps_history and not eps_forward:
        _issues.append("EPS: no history or forward estimates (Yahoo and Nasdaq quiet)")

    if info.get("currentPrice") in (None, "") and not hist.empty:
        try:
            info["currentPrice"] = float(hist["Close"].iloc[-1])
        except Exception:
            pass
    info["_hist_source"] = hist_src
    if _issues:
        info["_data_issues"] = _issues
    return info, hist, eps_history, eps_forward


# ═════════════════════════════════════════════════════════════════════
# Macro regime (ported from the macro simulator's gkey logic) + mega scan
# ═════════════════════════════════════════════════════════════════════
# The simulator keys six regimes off oil, CPI, dollar, QE/SLR and the curve.
# Live translation: oil = USO trend, dollar = UUP trend, QE-ness = the
# pressure gauge (net liquidity + stablecoins + credit), shock = VIX impulse.
REGIME_LABELS = {
    "qe":     "💧 Easy Money — the Fed's adding liquidity, risk assets float up",
    "stag":   "🔥 Hot Inflation — oil & hard assets win, growth gets repriced",
    "bull":   "☀️ Risk-On Calm — steady climb, cyclicals & tech lead",
    "bear":   "⛈️ Fear / Risk-Off — money flees to safety & gold",
    "strong": "💵 Rising Dollar — US quality holds, gold & foreign lag",
    "repress": "💸 Debasement — money printed to cap yields; cash & bonds bleed, hard assets hold",
    "reset":   "🌍 Reserve Reset — foreign creditors step back; gold, miners & hard security lead",
    "base":   "⛅ No Clear Driver — no dominant force, quality quietly wins",
    "carry":  "💴 Yen Carry Unwind — BOJ hike + yen surge; gold & defensives catch the bid",
    "diesel": "⛽ Diesel Crisis — distillate tight, crack spreads blow out; refiners + alt energy lead",
    "aicap":  "⚡ AI Power & Credit — capex is a financing race; power and cash earnings lead, the multiple lags",
}

# short names for the dropdown (emoji + plain name only)
REGIME_NAMES = {
    "qe": "💧 Easy Money", "stag": "🔥 Hot Inflation", "bull": "☀️ Risk-On Calm",
    "bear": "⛈️ Fear / Risk-Off", "strong": "💵 Rising Dollar",
    "repress": "💸 Debasement", "reset": "🌍 Reserve Reset",
    "base": "⛅ No Clear Driver", "carry": "💴 Yen Carry Unwind",
    "diesel": "⛽ Diesel Crisis", "aicap": "⚡ AI Power & Credit",
}

# display order for the Lenses tab and comparison tables
LENS_ORDER = ["qe", "stag", "bull", "bear", "strong", "repress", "reset",
              "aicap", "carry", "diesel", "base"]

# structured explainer cards — compact fields (leads/lags/trigger) feed the
# Top 20 / APEX strips; the rest is the Lenses tab playbook.
# wins/loses: (name, why). examples are illustrations, not recommendations.
REGIME_CARDS = {
    "qe": dict(
        emoji="💧", name="Easy Money", aka="QE / liquidity flood",
        thesis="Cheap money everywhere. Duration, speculation, and anything that "
               "isn't cash all get bid.",
        story="The Fed (or a close substitute — SLR relief, bank-driven Treasury "
              "buying) is pumping liquidity into the system. With the discount rate "
              "falling, investors reach further out the risk curve: speculative "
              "growth, small caps, and anything with a long-duration cash-flow "
              "story. Hard assets like gold rise too, because the extra dollars "
              "dilute the ones already in circulation. This is a risk-on flood, "
              "not a fear trade — people are reaching, not hiding.",
        mechanism="Liquidity expanding (Fed balance sheet, stablecoins, easy credit) "
                 "lowers the hurdle rate. Distant cash flows get marked up, so high-"
                 "multiple tech and unprofitable growth can lead even without a "
                 "fundamental upgrade. Gold and crypto-adjacent names ride the same "
                 "wave as a debasement hedge. Cash and boring defensives don't fall "
                 "so much as they get left behind — their yield looks worse against "
                 "everything else that's ripping.",
        leads="Tech · Growth · Small caps · Gold & miners · Crypto-adjacent",
        lags="Cash · Defensive staples · Utilities",
        wins=[
            ("Tech & growth",
             "Cheaper capital expands multiples. AI, software, and long-duration "
             "growth are the first place surplus liquidity goes."),
            ("Small caps",
             "Higher beta plus a looser cost of capital. When money is free, the "
             "names that needed it most bounce hardest."),
            ("Gold, miners, crypto-adjacent",
             "More dollars chasing a fixed (or scarce) float. Gold is the classic "
             "liquidity hedge; crypto is the leveraged version of the same trade."),
            ("Materials & financials (mild)",
             "Reflation bid and a steeper, more tradeable curve. Banks can carry "
             "bonds again; miners get a nominal-price tailwind."),
        ],
        loses=[
            ("Cash & T-bills",
             "Opportunity cost. Holding dollars is the one thing this regime "
             "explicitly punishes."),
            ("Defensive staples",
             "People still buy toothpaste — they just stop paying a scarcity "
             "premium for it. Relative underperformance, not a collapse."),
            ("Utilities",
             "Bond-proxy. When risk is on, nobody needs a 3% yield with capex "
             "risk attached."),
        ],
        examples_win="QQQ / SMH, small-cap growth, GDX, IBIT, high-beta tech",
        examples_lose="Money-market funds, XLU, defensive staples, long-duration "
                      "Treasuries once the 'risk-on' bid arrives",
        vs="Easy Money bids speculative duration (tech, small caps). Debasement "
           "looks similar on the liquidity gauge but tech is a *laggard* there "
           "(0.82×) because the trade is 'own what can't be printed,' not 'reach "
           "for risk.' If gold is ripping and the dollar is soft while the gauge "
           "is only mildly positive, that's Debasement, not this.",
        watch="Gauge firmly positive is the live trigger. If VIX spikes or the "
              "yen-carry unwind fires, this lens is wrong even if liquidity still "
              "looks easy on paper.",
        rhymes="2010–2014 post-GFC QE · 2020–2021 stimulus melt-up",
        how="Sector multipliers only — Tech 1.20×, Materials 1.18×, Comm Services "
            "1.12×, Cyclicals/Financials 1.10×. Staples and Utilities 0.88×. "
            "Quality scores, analog odds, and APEX gates do not change; only the "
            "order of names that already passed them.",
        trigger="the pressure gauge is firmly positive and liquidity is expanding"),
    "stag": dict(
        emoji="🔥", name="Hot Inflation", aka="stagflation",
        thesis="Prices rising faster than growth. Hard assets and necessities win; "
               "duration and discretionary lose.",
        story="Oil and other input costs are climbing faster than the economy can "
              "grow into them. Households spend more on energy and food, less on "
              "wants. The Fed (or the bond market) keeps real rates high, so anything "
              "priced on distant growth gets marked down. Companies that sell what "
              "you must buy, or that produce the scarce stuff, pass costs through. "
              "This is a grind, not a crash — leadership rotates and stays rotated.",
        mechanism="High oil + weak bonds = the inflation tax is on. Real rates stay "
                 "elevated, which compresses growth multiples even if earnings hold. "
                 "Consumer cyclicals take a double hit: volumes fall as gas and "
                 "groceries eat the budget, *and* the market cuts the multiple. "
                 "Energy, miners, and staples have the pricing power (or the "
                 "commodity beta) to keep nominal earnings alive.",
        leads="Energy · Materials & miners · Consumer staples · Utilities",
        lags="Tech · Consumer discretionary · Real estate · High-growth",
        wins=[
            ("Energy (producers, refiners, tankers)",
             "The input that is hurting everyone else *is* their revenue. Highest "
             "sector tilt in the whole playbook (1.25×)."),
            ("Materials & miners",
             "Nominal prices of stuff in the ground go up. Gold miners also catch "
             "the inflation-hedge bid."),
            ("Consumer staples",
             "You still have to eat. Pricing-power grocers and branded food hold "
             "volume while cyclicals lose it."),
            ("Utilities",
             "Regulated pass-through of higher fuel/power costs, plus a defensive "
             "bid while growth is being repriced."),
        ],
        loses=[
            ("Tech & high-growth",
             "Duration. High real rates crush the present value of cash flows that "
             "are supposed to arrive in 2032. Multiples compress even if the "
             "product is fine."),
            ("Consumer discretionary",
             "Gas eats $200–$400/month of the household budget. Furniture, cars, "
             "restaurants, and 'want' brands are the first cut. Worst tilt in "
             "this lens (0.80×)."),
            ("Real estate",
             "Higher cap rates and a squeezed consumer. Rate-sensitive, cyclical, "
             "and unloved at the same time (0.82×)."),
        ],
        examples_win="XLE, EOG / MPC, GDX, WMT / COST, staples with pricing power",
        examples_lose="QQQ, unprofitable growth, furniture/auto/retail cyclicals, REITs",
        vs="Unlike Debasement, policy is *fighting* inflation (rates stay high) "
           "rather than printing to cap yields. Unlike Fear / Risk-Off, this can "
           "last for quarters — it is a regime, not a panic. Energy leads here "
           "on purpose; in Reserve Reset the data said energy *lagged*.",
        watch="Oil up ~15%+ over a quarter with bonds soft is the live trigger. If "
              "oil rolls over and vol stays calm, this was a scare, not a regime "
              "— flip toward Risk-On Calm.",
        rhymes="1973–74 oil shock · 2022 inflation spike",
        how="Sector multipliers: Energy 1.25×, Materials 1.18×, Staples 1.10×, "
            "Utilities 1.06×. Cyclicals 0.80×, Real Estate 0.82×, Tech 0.85×. "
            "Ranking re-orders toward hard assets and necessities.",
        trigger="oil is climbing, the Fed is holding rates high, and bonds are weak"),
    "bull": dict(
        emoji="☀️", name="Risk-On Calm", aka="calm melt-up",
        thesis="Expansion running, fear low. Cyclicals and higher-beta lead; "
               "defensives and energy lag.",
        story="The economy is growing steadily and nothing is on fire. Oil is soft "
              "(which is the backdrop that *lets* the expansion run), volatility "
              "is quiet, and credit is behaving. Money leaves the safety trade and "
              "walks out the risk curve into economically sensitive names — the "
              "things that make more money when people are employed, shopping, "
              "and building. This is the 'nothing to see here, own the cycle' "
              "playbook.",
        mechanism="Soft oil + calm vol = no inflation scare and no shock. Earnings "
                 "revisions for cyclicals, industrials, and financials improve; "
                 "multiples for growth can expand because the discount rate isn't "
                 "being jacked around. Energy lags because cheap oil is the *input* "
                 "the rest of the market is celebrating. Staples and utilities "
                 "become the funding source — you sell what you owned for safety "
                 "to buy what you own for growth.",
        leads="Consumer discretionary · Tech · Industrials · Financials · Small caps",
        lags="Defensive staples · Utilities · Energy",
        wins=[
            ("Consumer discretionary",
             "People have leftover paycheck after gas and groceries. Highest "
             "tilt here (1.18×) — the cycle trade."),
            ("Tech",
             "Risk appetite plus a calm discount rate. Not a liquidity flood "
             "(that's Easy Money) — just a market that's willing to pay for "
             "growth again (1.15×)."),
            ("Industrials & financials",
             "Capex, freight, and loan growth. Banks like a quiet tape and a "
             "functioning curve; industrials like order books that stay full."),
            ("Small caps",
             "Higher beta on a rising tape. When fear is low, the names that "
             "were ignored for being 'too messy' start to work."),
        ],
        loses=[
            ("Defensive staples & utilities",
             "You don't pay a premium for safety when nobody is scared. Same "
             "businesses, worse relative bid (0.88×)."),
            ("Energy",
             "Cheap oil is the *reason* this regime exists. Producers lag even "
             "if they're well-run (0.90×). Don't fight the setup that made "
             "the melt-up possible."),
        ],
        examples_win="Consumer cyclicals, QQQ, industrials, banks, small-cap beta",
        examples_lose="XLU, staples, XLE — the stuff you owned last time you were scared",
        vs="Easy Money is this, plus a liquidity hose — gold and crypto join the "
           "bid. Hot Inflation is the opposite oil tape. If VIX is actually "
           "elevated, you are not in this regime no matter how good the narrative "
           "sounds.",
        watch="Oil down ~5%+ over a quarter and VIX not elevated. A yen-carry "
              "unwind or a VIX impulse ≥ 1.25 overrides this immediately.",
        rhymes="2017 · 2019 · late-2023 / 2024 calm grind",
        how="Sector multipliers: Cyclicals 1.18×, Tech 1.15×, Industrials/"
            "Financials 1.10×, Comm Services 1.08×. Energy 0.90×, Staples/"
            "Utilities 0.88×.",
        trigger="oil is soft, volatility is calm, and no shock is on the tape"),
    "bear": dict(
        emoji="⛈️", name="Fear / Risk-Off", aka="shock / crash",
        thesis="Something broke. Don't ask questions — own what people still buy "
               "when they're scared.",
        story="A shock is on the tape: VIX is spiking, or the yen-carry unwind "
              "signature is firing (yen surging while QQQ/BTC dump). Money does "
              "not debate fundamentals. It sells whatever it can sell — high-beta, "
              "levered, discretionary, small, crypto-adjacent — and crowds into "
              "what still clears: staples, utilities, healthcare, gold, defense. "
              "This is a regime you survive, not one you try to outsmart with "
              "cyclical precision.",
        mechanism="Forced selling and a collapsing risk appetite. Credit spreads "
                 "usually gap wider (the pressure gauge's HY leg). The yen-carry "
                 "unwind is a special case of the same thing: leveraged longs that "
                 "were funded in cheap yen get margin-called at once, and the "
                 "liquidation cascade does not care about your thesis. Gold and "
                 "defense catch a geopolitical/safe-haven bid; staples hold volume "
                 "because dinner is not optional.",
        leads="Consumer staples · Utilities · Healthcare · Gold · Defense",
        lags="High-beta · Tech · Consumer discretionary · Small caps · Crypto-adjacent",
        wins=[
            ("Consumer staples",
             "Volume that does not require confidence. Highest defensive tilt "
             "tied with energy (1.15×)."),
            ("Utilities",
             "Bond-proxy plus 'keep the lights on.' Money hides here when it "
             "cannot stomach duration in Treasuries or risk in equities (1.12×)."),
            ("Healthcare",
             "Non-discretionary demand and a lower beta. Not exciting; that's "
             "the point (1.08×)."),
            ("Gold & defense",
             "The two safe-havens that aren't someone else's liability. Gold "
             "when the shock is financial; defense when it's geopolitical."),
            ("Energy (tilt, not the slogan)",
             "The sector layer inherited a 1.15× energy bid from the simulator "
             "because shocks are often commodity/geopolitical. The narrative "
             "list leads with defensives; the ranking still gives energy a "
             "bump. Size knowing those two stories can disagree."),
        ],
        loses=[
            ("High-beta tech & growth",
             "First thing sold, last thing rebought. Duration plus leverage "
             "(0.85×)."),
            ("Consumer discretionary",
             "Confidence is the product. When it vanishes, so do the earnings "
             "(0.80×)."),
            ("Small caps & crypto-adjacent",
             "Illiquidity plus leverage. These are where forced sellers meet "
             "no bids."),
            ("Real estate & financials (mild)",
             "Credit and rate shocks hit both. Not the first to die, but they "
             "don't hide you either (0.85–0.90×)."),
        ],
        examples_win="XLP, XLU, healthcare quality, GLD / GDX, defense primes",
        examples_lose="QQQ, high-beta tech, discretionary retail, IBIT, small caps",
        vs="Hot Inflation can also hurt tech and cyclicals, but it *rewards* "
           "energy as a fundamental winner over months. Fear / Risk-Off is "
           "about survival over days and weeks. A confirmed yen-carry unwind "
           "(FXY ▲ + QQQ/BTC ▼ + VIX ▲) forces this lens even if oil is calm.",
        watch="VIX impulse z ≥ 1.25, or the yen-carry unwind signature. When "
              "vol collapses back, this lens is late — that's when Risk-On "
              "Calm or Easy Money takes the baton.",
        rhymes="2008 · March 2020 · August 2024 yen-carry unwind",
        how="Sector multipliers: Energy/Staples 1.15×, Utilities 1.12×, "
            "Healthcare 1.08×. Cyclicals 0.80×, Tech/Real Estate 0.85×. The "
            "lens re-orders survivors to the top; it does not invent safety.",
        trigger="the VIX is spiking, or a yen-carry unwind signature is firing"),
    "strong": dict(
        emoji="💵", name="Rising Dollar", aka="strong-dollar squeeze",
        thesis="Dollar squeeze. US-earned, US-spent quality holds; anything priced "
               "in dollars abroad or commodity-linked lags.",
        story="The dollar is trending higher over a quarter. That is tighter "
              "global financial conditions in one chart: commodities (priced in "
              "USD) get cheaper in dollar terms and more expensive for everyone "
              "else, emerging-market borrowers who owe dollars get squeezed, "
              "and US multinationals watch foreign revenue translate into fewer "
              "dollars. The names that hold up are domestic — US banks, US "
              "staples, US quality that invoices in dollars and spends in "
              "dollars.",
        mechanism="A rising DXY is a global margin call. Gold, materials, and "
                 "EM are the most direct victims. Exporters and multinationals "
                 "take a translation hit. US financials often catch a relative "
                 "bid because they are USD-revenue and a stronger dollar is "
                 "frequently a 'US exceptionalism / higher-for-longer' tape, "
                 "which is not terrible for banks. Utilities and staples pick "
                 "up a mild defensive bid as global risk appetite cools.",
        leads="US-focused financials · Domestic quality · Defensive staples",
        lags="Gold · Emerging markets · Materials · Multinational exporters",
        wins=[
            ("US-focused financials",
             "USD revenue, a higher-for-longer curve, and they are not "
             "commodity beta. Highest tilt (1.10×)."),
            ("Domestic quality & staples",
             "Earn in dollars, spend in dollars, sell to US households. No "
             "translation hit, no EM credit risk (staples 1.05×)."),
            ("Utilities & healthcare (mild)",
             "Quiet domestic cash flows. Not a leadership story — a 'hurt "
             "less' story (1.04–1.06×)."),
        ],
        loses=[
            ("Gold & precious metals",
             "Priced in dollars. Strong dollar is the textbook headwind."),
            ("Materials & energy",
             "Commodities are dollar-denominated. Strong DXY = lower nominal "
             "prices and weaker foreign demand (materials 0.85×, energy 0.92×)."),
            ("Emerging markets & exporters",
             "Dollar-debt squeeze abroad, translation hit at home. This is "
             "the regime that makes 'US only' look smart."),
        ],
        examples_win="JPM / US banks, domestic staples, US quality compounders",
        examples_lose="GLD / GDX, EEM, materials miners, heavy-overseas-revenue megacaps",
        vs="Easy Money and Debasement both want a *soft* dollar. If the dollar "
           "is the thing that's actually trending up, those playbooks are "
           "fighting the tape. Reserve Reset also wants a falling dollar — "
           "plus rising long yields. This lens is the opposite dollar bet.",
        watch="UUP / DXY trending strongly higher over ~63 sessions. If gold "
              "is making new highs anyway, the dollar tape may be lying — "
              "check Debasement / Reset before trusting this.",
        rhymes="2014–15 dollar spike · 2022 DXY squeeze",
        how="Sector multipliers: Financials 1.10×, Utilities 1.06×, Staples "
            "1.05×, Healthcare 1.04×. Materials 0.85×, Energy/Real Estate "
            "~0.92×. Mildest tilt set after Base — this is a relative-survival "
            "lens, not a moonshot.",
        trigger="the dollar is trending strongly higher over the past quarter"),
    "repress": dict(
        emoji="💸", name="Debasement", aka="financial repression / stealth QE",
        thesis="The printer is buying the bonds so yields stay pinned. Cash and "
               "duration bleed purchasing power; things that can't be printed hold.",
        story="The government is buying its own debt with newly created money "
              "(or a close cousin: Treasury buybacks, stealth QE, banks absorbed "
              "as a policy tool) to hold borrowing costs down. Liquidity expands "
              "*like* Easy Money, but the intent is different: yields are capped "
              "by policy, not by organic demand. The currency quietly erodes. "
              "Cash and long bonds lose purchasing power. Businesses that pass "
              "inflation straight through, and assets no one can print, hold "
              "their real value — even if the nominal tape still looks 'fine.'",
        mechanism="Gauge positive + gold leading + a soft dollar, while long yields "
                 "stay pinned. That combination is currency erosion, not a "
                 "speculative melt-up. High-multiple growth is the *funding source* "
                 "— you sell duration-that-isn't-real to buy duration-that-is "
                 "(gold in the ground, real assets, tollbooth cash flows). "
                 "Payments and insurance work because they reprice every year.",
        leads="Gold & silver miners · Materials · Energy · Payment & insurance "
              "tolls · Real assets · Cash-generative compounders",
        lags="Cash · Long-duration bonds · Unprofitable growth · High-multiple tech",
        wins=[
            ("Gold & silver miners",
             "The thing that can't be printed, with operating leverage to the "
             "metal price. This is the flagship trade."),
            ("Materials & energy",
             "Real stuff with pass-through pricing. Highest GICS tilt is "
             "Materials at 1.25×; Energy 1.15×."),
            ("Payment rails & insurance tolls",
             "They take a cut of nominal activity. Inflation raises the "
             "notional; the take-rate stays. Visa-like networks, insurers, "
             "exchanges."),
            ("Real assets & cash compounders",
             "REITs, infrastructure, and high-ROIC compounders that can "
             "reprice. You want earnings that inflate, not a story that "
             "needs a lower discount rate."),
        ],
        loses=[
            ("Cash & long-duration bonds",
             "The policy is *designed* to make these lose in real terms. "
             "Yields pinned + inflation = slow confiscation."),
            ("Unprofitable growth & high-multiple tech",
             "They need a falling discount rate *and* a risk-on bid. Here "
             "the discount rate is pinned by policy while the bid is for "
             "hard assets. Tech is 0.82× — a lag, not a crash, but you are "
             "funding the winners by owning this."),
            ("Story stocks",
             "No cash, no pass-through, no scarce asset. Debasement is a "
             "terrible tape for narratives that only work when money is "
             "both cheap *and* optimistic."),
        ],
        examples_win="GDX / SIL, materials, energy, V / MA, insurers, real-asset compounders",
        examples_lose="Cash, TLT, unprofitable tech, high-P/E growth that isn't a tollbooth",
        vs="Easy Money: both have expanding liquidity, but Easy Money *rewards* "
           "tech/small-caps (1.20× / risk-on). Debasement *uses* them as the "
           "funding source (Tech 0.82×). Reserve Reset: both bid gold, but "
           "Reset has *rising* long yields (creditors leaving). Debasement has "
           "*pinned* yields (the printer replacing those creditors). That bond "
           "leg is the tell.",
        watch="Gauge positive, gold +8%+ over a quarter, dollar not strengthening. "
              "If long yields are *rising* while gold leads and the dollar falls, "
              "you have Reset, not this.",
        rhymes="1940s financial repression · 2020–21 (partial — liquidity plus "
              "gold, but tech also won then; this lens is the cleaner 'own "
              "the unprintable' cut of that tape)",
        how="Sector multipliers: Materials 1.25×, Energy 1.15×, Financials "
            "1.12×, Real Estate 1.10×. Tech 0.82×, Comm Services 0.85×. Tollbooth "
            "financials are in the *leads* list even though GICS 'Financials' is "
            "a mixed bag — the tilt is the blunt instrument, the story is the "
            "filter.",
        trigger="Treasury buybacks expand and the Fed's balance sheet grows while "
                "long yields stay pinned, gold makes new highs, and the dollar erodes"),
    "reset": dict(
        emoji="🌍", name="Reserve Reset", aka="de-dollarisation / political Fed",
        thesis="Foreign creditors step back from the dollar. Gold, hard security, "
               "and assets outside the dollar lead. Long yields *rise* — that's "
               "the tell.",
        story="Foreign creditors are stepping back from the dollar — central banks "
              "repatriating gold, sovereign funds trimming Treasuries — while the "
              "central bank comes under political pressure to cut rates. Unlike "
              "Debasement, long yields RISE here, because the buyers are leaving "
              "rather than being replaced by the printer. Money moves toward "
              "things no government can issue (gold, silver, uranium, platinum) "
              "and toward assets that live outside the dollar (non-US equities, "
              "shipping, defense). This is a political-economy regime, not a "
              "business-cycle one.",
        mechanism="Live trigger: gold outrunning stocks + a weak dollar + *rising* "
                 "long yields. Sector tilts are deliberately mild — GICS cannot "
                 "express 'junior gold miners' vs 'software.' The real expression "
                 "is thematic (see the measured 21-day excesses). Two honest "
                 "surprises from 804 sessions of node history, kept because the "
                 "data said so: Energy *lagged* badly (oil −3.7%) even though "
                 "the thesis sounds inflationary, and Technology was mildly "
                 "*positive* despite the 'avoid the AI mega-caps' argument.",
        leads="Gold & silver miners · Uranium & nuclear · Defense · Shipping · "
              "Platinum · Non-US equities · Utilities · Industrials",
        lags="Energy (oil) · Healthcare & biotech · Regional banks · Long bonds · Cash",
        wins=[
            ("Gold & silver miners (the actual trade)",
             "Measured 21-session excess vs SPY, in-regime: GDXJ +6.50, GDX "
             "+5.99, SIL +5.40, GLD +2.89. This is where the regime paid."),
            ("Uranium, nuclear, defense, shipping",
             "Hard security and real-world throughput. URA +5.48, NLR +4.71, "
             "SHLD +4.37, BOAT +4.72. These are themes, not sectors."),
            ("Non-US equities & platinum",
             "Assets outside the dollar. EWW (Mexico) +2.86, EWG (Germany) "
             "+2.56, PPLT +2.74, MOO (agri) +2.49."),
            ("Utilities & industrials (GICS layer)",
             "The sector tilts that *did* show up: Utilities 1.19×, "
             "Industrials 1.12×. Quiet compounders plus anything that builds "
             "or ships real stuff."),
            ("Technology (mild, data not narrative)",
             "1.15× because in-regime excess was positive. Do not confuse "
             "this with Easy Money's growth bid — the winners here were not "
             "'unprofitable duration.'"),
        ],
        loses=[
            ("Energy / oil (the surprise lag)",
             "In-regime oil −3.7%, oil services −2.9%, Energy sector 0.83×. "
             "The inflationary story said 'own oil.' The tape said no. Kept "
             "because the data won."),
            ("Healthcare & biotech",
             "Worst GICS tilt in the app (0.74×). Dollar-system, long-duration "
             "cash flows with political/pricing risk on top."),
            ("Regional banks, long bonds, cash",
             "The creditors leaving *are* the Treasury bid. Banks that live "
             "on that stack, and the bonds themselves, are the other side of "
             "the gold trade."),
        ],
        examples_win="GDXJ / GDX / SIL, URA / NLR, SHLD, BOAT, GLD, PPLT, EWW / EWG",
        examples_lose="XLE / oil services, XBI / healthcare, KRE, TLT, cash",
        vs="Debasement also bids gold, but yields are *pinned* (printer in). "
           "Reset has yields *rising* (buyers gone). Easy Money bids tech as "
           "speculation; any tech that works here is incidental. Hot Inflation "
           "bids oil as the feature — Reset's measured record says oil was a "
           "bug. Trust the bond-leg tell: rising long yields + falling dollar "
           "+ gold leading stocks.",
        watch="Gold outrunning the stock tape, dollar falling, *and* long "
              "yields rising together. Missing any one of those three and you "
              "probably have a different lens (often Debasement or Easy Money).",
        rhymes="1971 Nixon shock · 1970s gold/hard-asset decade · modern "
               "central-bank gold buying",
        how="GICS multipliers are mild by design (Utilities 1.19× … Healthcare "
            "0.74×, Energy 0.83×) because the edge lives in themes, not sectors. "
            "Use the Top 20 / APEX lens to nudge the list, then look for miners, "
            "uranium, defense, shipping — the ranking cannot see those tickers "
            "as a group.",
        trigger="gold is outrunning stocks, the dollar is falling AND long yields "
                "are rising together — creditors leaving, not policy pinning"),
    "carry": dict(
        emoji="💴", name="Yen Carry Unwind", aka="BOJ / yen surge",
        thesis="Cheap yen funding snaps shut. Gold and defensives catch the bid; "
               "levered growth and high-beta financials are the funding source.",
        story="For years, the world borrowed yen at near-zero and bought anything "
              "with yield or beta. When the yen surges (BOJ hike, intervention, or "
              "a sudden risk-off), those trades get margin-called together. This "
              "is not generic fear — it is a specific unwind of a funding currency. "
              "Gold and cash-like defensives hold; crowded Nasdaq and carry-funded "
              "cyclicals are sold because they were the asset, not because their "
              "businesses broke.",
        mechanism="A sharp yen impulse (FXY) plus Nasdaq draining is the live "
                  "signature. Forced covering of yen-short / risk-long books hits "
                  "the most levered names first. Gold often catches the same bid "
                  "it caught in August 2024. The old code folded this into Fear / "
                  "Risk-Off; the books are different — carry unwind punishes tech "
                  "harder and does not automatically bid energy.",
        leads="Gold & miners · Staples · Utilities · Healthcare · Real estate",
        lags="Tech · High-beta cyclicals · Communication services · Financials",
        wins=[
            ("Gold and miners",
             "The classic unwind hedge. August 2024 rhymes: yen up, Nasdaq down, "
             "gold bid."),
            ("Staples and utilities",
             "Funding-source rotation into what still clears when leverage is "
             "pulled (1.12× / 1.10×)."),
            ("Healthcare",
             "Lower beta, non-discretionary demand. Not a growth story — a "
             "place to hide while the funding leg resets (1.06×)."),
        ],
        loses=[
            ("Technology",
             "The most crowded yen-funded book. Lowest tilt in the playbook "
             "(0.72×)."),
            ("Consumer discretionary",
             "High-beta and levered to the same risk appetite the unwind is "
             "killing (0.80×)."),
            ("Financials",
             "Carry and trading books get marked down with the yen. Not the "
             "defensive bid people expect from 'banks in a crash' (0.88×)."),
        ],
        examples_win="GDX / GLD, staples, regulated utilities",
        examples_lose="QQQ, high-beta retailers, levered financials",
        vs="Fear / Risk-Off is any VIX shock — it still bids energy. This lens "
           "is only the yen-funding signature. If VIX spikes without the yen, "
           "stay on Fear / Risk-Off.",
        watch="FXY impulse z ≥ 1.75 with QQQ draining. If the yen fades and "
              "Nasdaq stabilizes, this was a scare — flip back to the prior lens.",
        rhymes="August 2024 BOJ / yen unwind",
        how="Sector multipliers plus industry overlays (gold, miners, staples). "
            "Auto routes the yen signature here instead of folding it into "
            "Fear / Risk-Off. Named pick applies the full book.",
        trigger="the yen is surging and Nasdaq is draining at the same time"),
    "aicap": dict(
        emoji="⚡", name="AI Power & Credit", aka="late-2026 buildout stress",
        thesis="The AI spend is still the economy's engine, but it is now a "
               "financing race. Power, grid, and cash earnings lead. The multiple lags.",
        story="Through November 2026 the tape is expensive and the inflation "
              "that will not finish falling is not a wage spiral. Fed Vice Chair "
              "Bowman (10 Nov 2026) put core PCE near 3.3% and split the "
              "above-target part roughly three ways: tariffs, energy, and AI-related "
              "prices. Hiring is low and firing is low. Financial conditions have "
              "tightened on lower equity prices, a stronger dollar, and wider "
              "credit spreads, because the buildout is being funded with debt and "
              "leases rather than cash flow alone. Hyperscaler capex plans cited "
              "by RBC run past $5 trillion for 2026–2030, mostly data centers. "
              "Shiller CAPE is about 40×, versus a long-run mean near 17 and a "
              "20-year average near 28. That is a valuation backdrop, not a timing "
              "signal. This lens only takes the wheel when that stretch lines up "
              "with power outrunning tech, semis lagging the market, or credit "
              "backing away.",
        mechanism="Electricity and grid equipment are the scarce input. Utilities "
                 "and electrical industrials get a demand bid the old 'utilities "
                 "lag in a bull market' playbook does not have. Semiconductors can "
                 "still earn from the spend while unprofitable software and "
                 "long-duration stories are the funding source. Wider credit is "
                 "the tell that the bill is moving onto balance sheets. A VIX "
                 "shock or a yen unwind still outranks this — those are liquidation, "
                 "not a slow financing grind.",
        leads="Utilities · Grid & electrical industrials · Nuclear · Cash-flow semis · Staples",
        lags="Unprofitable software · High-multiple communication · Discretionary · Real estate",
        wins=[
            ("Utilities and the grid",
             "Data-center load is a volume story for power and wires. Highest "
             "sector tilt in this book (1.16×), the opposite of Easy Money."),
            ("Industrials that build the plant",
             "Electrical equipment, construction, and infrastructure ride the "
             "same capex without carrying the software multiple (1.12×)."),
            ("Energy, as a live cost not a 1970s regime",
             "Bowman tied a quarter of the inflation overshoot to energy and "
             "said it should fade when the Middle East supply shock resolves. "
             "Mild tilt (1.08×), not the Hot Inflation 1.25×."),
            ("Staples",
             "Low-hire, low-fire labor plus prices that are still above target. "
             "Necessities hold up better than wants (1.06×)."),
        ],
        loses=[
            ("Communication services",
             "Several of the biggest spenders sit here. The market is repricing "
             "how the capex gets financed (0.90×)."),
            ("Consumer discretionary and real estate",
             "Higher-for-longer real rates and a soft hiring market. Wants and "
             "cap rates give ground (0.86× / 0.88×)."),
            ("Story software",
             "Industry overlay, not the whole tech sector. Application software "
             "is cut; semiconductor equipment is not."),
        ],
        examples_win="Regulated utilities, nuclear, electrical equipment, infrastructure, cash-flow semis",
        examples_lose="High-multiple software, ad-driven platforms funding capex with debt, REITs, discretionary retail",
        vs="Hot Inflation fades all of tech and bids energy hardest. This book "
           "keeps the power and the semiconductor supply chain and only fades "
           "the multiple. Rising Dollar is just a strong dollar. Easy Money is "
           "the opposite trade: speculative duration. If CAPE is high but power "
           "and credit are calm, Auto leaves this lens and shrinks the book.",
        watch="Shiller CAPE at 35× or higher, plus one of: utilities beating "
              "tech over 63 sessions, semis lagging the S&P, or junk lagging "
              "Treasuries. A diesel crack you type into Feed the map does not "
              "switch this lens — it votes Diesel Crisis instead.",
        rhymes="Late-1990s capex boom with a stretched CAPE · 2026 hyperscaler financing",
        how="Sector tilts are a 2026 desk map, not a walk-forward result. Auto "
            "applies them only when CAPE and the tape agree, and regime_confirm "
            "shrinks them toward 1.0 when power and credit do not confirm. "
            "Named pick applies the full book. Not a forecast and not advice.",
        trigger="Shiller CAPE is stretched and power, semis, or credit is confirming the financing stress"),
    "diesel": dict(
        emoji="⛽", name="Diesel Crisis", aka="distillate squeeze",
        thesis="The product is tight even when crude is not. Refiners, midstream, "
               "and the fuels people substitute toward lead. Freight-heavy cyclicals pay.",
        story="A diesel crisis is a refining and logistics shock, not an oil-in-the-ground "
              "story. Crack spreads blow out, trucking and rail feel it, and power "
              "sources that are not distillate (nuclear, renewables, the grid) catch "
              "a substitution bid. The engine cannot see crack spreads in the nightly "
              "dump. Auto only votes this lens when you type a US Gulf diesel crack "
              "into Feed the map on Market Weather.",
        mechanism="Refining margin is the price. Integrated oils and E&P are not the "
                 "same trade as refiners. Airlines, autos, and apparel eat the "
                 "freight and fuel bill.",
        leads="Refiners · Midstream · Utilities · Industrials · Staples",
        lags="Autos · Airlines · Discretionary retail · Real estate",
        wins=[
            ("Refiners and midstream",
             "The crack is their revenue. Highest sector tilt in the book (Energy 1.28×) "
             "with the industry overlay aimed at refining, not just E&P."),
            ("Utilities and rails",
             "Substitution and the freight that still has to move (1.18× / 1.12×)."),
        ],
        loses=[
            ("Autos, airlines, apparel",
             "Fuel and freight are a cost they cannot fully pass through in a slow "
             "hiring market."),
            ("Real estate and discretionary",
             "A household paying more to move goods spends less on wants."),
        ],
        examples_win="Refiners, midstream, regulated power, rails",
        examples_lose="Airlines, autos, apparel retail",
        vs="Hot Inflation bids crude producers because oil itself is the shock. "
           "Diesel Crisis can happen with crude calm, as long as the product is tight.",
        watch="A diesel crack you enter on Feed the map. Above $30/bbl votes this "
              "lens. Leave the field blank if you do not have a print.",
        rhymes="2022 distillate tightness · any refinery outage that blows the crack out",
        how="Same sector and industry multipliers the calculator already carried. "
            "The missing piece was the playbook card and a place to type the crack, "
            "because that series is not in the stock dump.",
        trigger="you supplied a diesel crack of $30/bbl or higher"),
    "base": dict(
        emoji="⛅", name="No Clear Driver", aka="base case",
        thesis="No dominant force. Quality quietly wins; story stocks and deep "
               "cyclicals don't get a tailwind.",
        story="No single macro force is in charge — oil isn't dictating, the "
              "dollar isn't squeezing, the Fed isn't flooding, and nothing just "
              "broke. Without a dominant tailwind or headwind, the market "
              "falls back to the thing it always does in the gaps: it pays for "
              "durable, well-run, reasonably-priced businesses and ignores "
              "narratives that needed a regime to work. This is the default, "
              "not a forecast.",
        mechanism="None of the other live triggers is clearly present, so the "
                 "engine applies *no* sector multipliers. The ranking is the "
                 "raw score — Felix quality, cascade score, analog odds, or "
                 "APEX gates, depending on which brain you picked. The 'winners' "
                 "here are a statement about what tends to compound when nobody "
                 "is forcing a rotation, not a sector bet.",
        leads="Quality across sectors · Steady compounders",
        lags="Story stocks without earnings · Deep cyclicals",
        wins=[
            ("Quality compounders, any sector",
             "High ROIC / ROCE, fortress Piotroski, owner-earnings that show "
             "up in cash. Without a macro wind, this is what still works."),
            ("Reasonably priced cash generators",
             "You are not being paid to stretch for duration or for a "
             "commodity spike that isn't happening."),
        ],
        loses=[
            ("Story stocks without earnings",
             "Those names need Easy Money or a thematic regime to keep the "
             "bid alive. In the gap, they just sit there."),
            ("Deep cyclicals waiting on a regime",
             "Energy waiting on Hot Inflation, miners waiting on Debasement, "
             "high-beta waiting on Easy Money. No wind, no lift."),
        ],
        examples_win="High-ROIC compounders you'd own anyway — Costco-like economics, not a ticker call",
        examples_lose="Pre-revenue narratives, deep cyclicals owned 'because of the macro'",
        vs="Off (the dropdown, not this card) also applies no tilt — but Off "
           "is a *choice* to ignore a detected regime. No Clear Driver is the "
           "detected regime when the tape itself has no author. If Auto is "
           "pointing here, the app is saying 'don't overlay a story.'",
        watch="This is the residual. The moment oil trends, the dollar trends, "
              "the gauge floods, or vol spikes, Auto will leave. If you still "
              "want no tilt after that, that's what Off is for.",
        rhymes="Most of the time, actually — regimes are the exception; this is "
               "the gap between them",
        how="Empty sector-tilt table. Ranking is unmodified. Functionally "
            "identical to Off for ordering; different as a *diagnosis* (the "
            "app looked and found nothing, vs you asked it not to look).",
        trigger="none of the other conditions is clearly present"),
}

# regime → sector multiplier. Named lenses use these as the playbook.
# Auto multiplies by regime_confirm() so a mixed tape does not get the
# full book — walk-forward on stock_data.json.gz (2025-08-13 → 2026-10-09)
# showed the un-confirmed GICS book inverted (sector IC −0.23 holdout).
SECTOR_TILTS = {
    "qe":     {"Technology": 1.20, "Communication Services": 1.12, "Consumer Cyclical": 1.10,
               "Basic Materials": 1.18, "Financial Services": 1.10, "Real Estate": 1.08,
               "Industrials": 1.02, "Healthcare": 0.98, "Energy": 0.95,
               "Consumer Defensive": 0.88, "Utilities": 0.88},
    "stag":   {"Energy": 1.25, "Basic Materials": 1.18, "Consumer Defensive": 1.10,
               "Utilities": 1.06, "Healthcare": 1.02, "Industrials": 0.95,
               "Financial Services": 0.92, "Technology": 0.85,
               "Communication Services": 0.88, "Consumer Cyclical": 0.80, "Real Estate": 0.82},
    "bull":   {"Consumer Cyclical": 1.18, "Technology": 1.15, "Industrials": 1.10,
               "Financial Services": 1.10, "Communication Services": 1.08,
               "Basic Materials": 1.00, "Real Estate": 1.02, "Healthcare": 0.96,
               "Energy": 0.90, "Consumer Defensive": 0.88, "Utilities": 0.88},
    "bear":   {"Energy": 1.15, "Consumer Defensive": 1.15, "Utilities": 1.12,
               "Healthcare": 1.08, "Basic Materials": 1.05, "Industrials": 1.00,
               "Financial Services": 0.90, "Communication Services": 0.90,
               "Technology": 0.85, "Real Estate": 0.85, "Consumer Cyclical": 0.80},
    "strong": {"Financial Services": 1.10, "Utilities": 1.06, "Consumer Defensive": 1.05,
               "Healthcare": 1.04, "Technology": 1.00, "Communication Services": 1.00,
               "Industrials": 0.95, "Consumer Cyclical": 0.95, "Real Estate": 0.92,
               "Energy": 0.92, "Basic Materials": 0.85},
    # Debasement: currency erodes while yields are policy-capped. Money goes to
    # things that can't be printed (metals, real assets) and to businesses that
    # pass inflation straight through (payments, waste, insurance tolls).
    # Long-duration/high-multiple growth is the funding source, not the winner.
    "repress": {"Basic Materials": 1.25, "Energy": 1.15, "Financial Services": 1.12,
                "Real Estate": 1.10, "Industrials": 1.06, "Consumer Defensive": 1.05,
                "Utilities": 1.00, "Consumer Cyclical": 0.95, "Healthcare": 0.95,
                "Communication Services": 0.85, "Technology": 0.82},
    # Reserve Reset — derived from 804 sessions of real node history rather than
    # from the narrative. Regime defined as gold outperforming stocks + a weak
    # dollar + RISING long yields (the opposite bond leg to Debasement), which
    # fired on 15% of sessions. Sector excess vs SPY, 21d forward, in-regime:
    #   Utilities +1.29  Technology +0.92  Industrials +0.74  Cons Def +0.13
    #   Cons Cyc -0.09  Comm Svcs -0.17  Basic Mat -0.31  Financials -0.41
    #   Real Estate -0.72  Energy -1.54  Healthcare -2.18
    # NOTE the surprises, kept because the data says so: Energy LAGGED badly
    # (oil -3.7%, oil services -2.9%) even though the thesis is inflationary,
    # and Technology was mildly POSITIVE despite the "avoid the AI mega-caps"
    # argument. The sector layer is deliberately mild — the real expression of
    # this regime is thematic (see RESET_THEMES) and sector tilts cannot carry it.
    "reset":  {"Utilities": 1.19, "Technology": 1.15, "Industrials": 1.12,
               "Consumer Defensive": 1.04, "Consumer Cyclical": 1.02,
               "Communication Services": 1.01, "Basic Materials": 0.99,
               "Financial Services": 0.97, "Real Estate": 0.93,
               "Energy": 0.83, "Healthcare": 0.74},
    "base":   {},
    # Yen carry unwind — Aug 2024 playbook: gold/defensives catch the bid,
    # leveraged growth and high-beta financials are the funding source.
    "carry":  {"Basic Materials": 1.20, "Consumer Defensive": 1.12, "Utilities": 1.10,
               "Healthcare": 1.06, "Real Estate": 1.04, "Energy": 1.02,
               "Industrials": 0.95, "Financial Services": 0.88,
               "Communication Services": 0.82, "Consumer Cyclical": 0.80,
               "Technology": 0.72},
    # Diesel / middle-distillate squeeze: product is tight even if crude is not.
    # Refiners + energy lead; utilities (nuclear/solar/grid) and industrials
    # (rail, electrification) catch the substitution bid. Cyclicals eat freight.
    "diesel": {"Energy": 1.28, "Utilities": 1.18, "Industrials": 1.12,
               "Consumer Defensive": 1.10, "Basic Materials": 1.08,
               "Technology": 1.04, "Healthcare": 0.96, "Financial Services": 0.90,
               "Communication Services": 0.88, "Real Estate": 0.84,
               "Consumer Cyclical": 0.74},
    # 2026 desk map, not a walk-forward. Power and the plant lead; the multiple
    # and the financed spend lag. Auto shrinks this unless the tape confirms.
    "aicap":  {"Utilities": 1.16, "Industrials": 1.12, "Energy": 1.08,
               "Consumer Defensive": 1.06, "Basic Materials": 1.04,
               "Healthcare": 1.02, "Technology": 0.96, "Financial Services": 0.94,
               "Communication Services": 0.90, "Real Estate": 0.88,
               "Consumer Cyclical": 0.86},
}

# Where this regime ACTUALLY paid — measured excess vs SPY over 21 sessions,
# in-regime minus out-of-regime. These are themes, not GICS sectors, which is
# why the sector tilts above look mild next to the numbers here.
RESET_THEMES = [
    ("GDXJ", "Junior gold miners", 6.50),
    ("GDX",  "Gold miners", 5.99),
    ("URA",  "Uranium", 5.48),
    ("SIL",  "Silver miners", 5.40),
    ("BOAT", "Global shipping", 4.72),
    ("NLR",  "Nuclear energy", 4.71),
    ("SHLD", "Global defense", 4.37),
    ("GLD",  "Gold bullion", 2.89),
    ("EWW",  "Mexico equities", 2.86),
    ("PPLT", "Platinum", 2.74),
    ("EWG",  "Germany equities", 2.56),
    ("MOO",  "Agribusiness", 2.49),
]


# Industry overlays on top of GICS. GICS "Materials" mixes gold with chemicals;
# "Energy" mixes E&P with refiners. These are thesis-aligned, mild, and only
# applied when dump_industries() has the Yahoo industry string.
INDUSTRY_TILTS = {
    "qe": {
        "Semiconductors": 1.10, "Semiconductor Equipment & Materials": 1.08,
        "Software - Application": 1.06, "Software - Infrastructure": 1.06,
        "Gold": 1.08, "Silver": 1.06, "Other Precious Metals & Mining": 1.06,
        "Banks - Regional": 1.04, "Utilities - Regulated Electric": 0.92,
        "Discount Stores": 0.94,
    },
    "stag": {
        "Oil & Gas E&P": 1.12, "Oil & Gas Integrated": 1.10,
        "Oil & Gas Refining & Marketing": 1.14, "Oil & Gas Midstream": 1.08,
        "Oil & Gas Drilling": 1.10, "Oil & Gas Equipment & Services": 1.08,
        "Gold": 1.10, "Silver": 1.08, "Other Precious Metals & Mining": 1.08,
        "Agricultural Inputs": 1.06, "Discount Stores": 1.06,
        "Semiconductors": 0.90, "Semiconductor Equipment & Materials": 0.92,
        "Software - Application": 0.92, "Software - Infrastructure": 0.92,
        "REIT - Retail": 0.90, "REIT - Residential": 0.92,
        "Auto Manufacturers": 0.90, "Apparel Retail": 0.92,
    },
    "bull": {
        "Semiconductors": 1.10, "Semiconductor Equipment & Materials": 1.08,
        "Consumer Electronics": 1.06, "Auto Manufacturers": 1.06,
        "Apparel Retail": 1.06, "Restaurants": 1.05, "Travel Services": 1.05,
        "Banks - Regional": 1.06, "Capital Markets": 1.05,
        "Gold": 0.92, "Oil & Gas E&P": 0.94,
        "Utilities - Regulated Electric": 0.92, "Discount Stores": 0.94,
    },
    "bear": {
        "Gold": 1.12, "Silver": 1.08, "Other Precious Metals & Mining": 1.08,
        "Discount Stores": 1.08, "Utilities - Regulated Electric": 1.08,
        "Aerospace & Defense": 1.10, "Drug Manufacturers - General": 1.06,
        "Software - Application": 0.90, "Semiconductors": 0.90,
        "Travel Services": 0.88, "Resorts & Casinos": 0.88,
        "Apparel Retail": 0.90, "Auto Manufacturers": 0.90,
    },
    "strong": {
        "Banks - Regional": 1.08, "Capital Markets": 1.06,
        "Discount Stores": 1.05, "Utilities - Regulated Electric": 1.05,
        "Gold": 0.88, "Silver": 0.88, "Other Precious Metals & Mining": 0.90,
        "Oil & Gas E&P": 0.94, "Marine Shipping": 0.92,
    },
    "repress": {
        "Gold": 1.16, "Silver": 1.14, "Other Precious Metals & Mining": 1.12,
        "Oil & Gas E&P": 1.08, "Oil & Gas Integrated": 1.06,
        "Real Estate Services": 1.06, "REIT - Industrial": 1.06,
        "Semiconductors": 0.90, "Software - Application": 0.90,
        "Software - Infrastructure": 0.90,
    },
    "reset": {
        "Gold": 1.18, "Silver": 1.14, "Other Precious Metals & Mining": 1.14,
        "Uranium": 1.12, "Aerospace & Defense": 1.12, "Marine Shipping": 1.10,
        "Utilities - Renewable": 1.08, "Agricultural Inputs": 1.06,
        "Biotechnology": 0.90, "Drug Manufacturers - General": 0.88,
        "Oil & Gas E&P": 0.92,
    },
    "carry": {
        "Gold": 1.14, "Silver": 1.10, "Other Precious Metals & Mining": 1.10,
        "Discount Stores": 1.08, "Utilities - Regulated Electric": 1.08,
        "Aerospace & Defense": 1.06,
        "Semiconductors": 0.86, "Software - Application": 0.88,
        "Consumer Electronics": 0.88, "Banks - Regional": 0.90,
        "Capital Markets": 0.90,
    },
    "diesel": {
        "Oil & Gas Refining & Marketing": 1.16, "Oil & Gas Midstream": 1.10,
        "Oil & Gas Integrated": 1.08, "Utilities - Renewable": 1.10,
        "Utilities - Independent Power Producers": 1.08,
        "Railroads": 1.08, "Trucking": 1.06,
        "Auto Manufacturers": 0.88, "Airlines": 0.86,
        "Apparel Retail": 0.90,
    },
    "aicap": {
        "Utilities - Regulated Electric": 1.12,
        "Utilities - Renewable": 1.10,
        "Utilities - Independent Power Producers": 1.10,
        "Uranium": 1.12,
        "Electrical Equipment & Parts": 1.10,
        "Engineering & Construction": 1.08,
        "Semiconductor Equipment & Materials": 1.08,
        "Semiconductors": 1.04,
        "Software - Application": 0.86,
        "Software - Infrastructure": 0.88,
        "Internet Content & Information": 0.90,
        "REIT - Office": 0.90, "REIT - Retail": 0.92,
        "Gold": 1.04,
    },
    "base": {},
}


def _r63_sym(closes: pd.DataFrame, sym: str) -> float:
    if closes is None or sym not in getattr(closes, "columns", []):
        return np.nan
    s = closes[sym].dropna()
    return float(s.iloc[-1] / s.iloc[-64] - 1) if len(s) > 64 else np.nan


def _rel63(closes: pd.DataFrame, a: str, b: str) -> float:
    ra, rb = _r63_sym(closes, a), _r63_sym(closes, b)
    if np.isfinite(ra) and np.isfinite(rb):
        return ra - rb
    return np.nan


def regime_confirm(regime: str, closes: pd.DataFrame) -> tuple:
    """How hard the live tape agrees with this playbook. Returns (0.30–1.0, note).

    Named lenses ignore this (confirm=1). Auto shrinks the book when the
    trigger fired but the lead sector is not confirming — that is what
    inverted the 2025-08 → 2026-10 holdout.
    """
    if not regime or regime in ("base", "off"):
        return 1.0, ""
    xle_xlk = _rel63(closes, "XLE", "XLK")
    xly_xlp = _rel63(closes, "XLY", "XLP")
    gld_spy = _rel63(closes, "GLD", "SPY")
    gdx_spy = _rel63(closes, "GDX", "SPY")
    eem_spy = _rel63(closes, "EEM", "SPY")
    hyg_ief = _rel63(closes, "HYG", "IEF")
    if regime == "stag":
        if np.isfinite(xle_xlk):
            if xle_xlk > 0.02:
                return 1.0, f"energy confirming vs tech ({xle_xlk:+.0%})"
            if xle_xlk < -0.04:
                return 0.35, f"oil-up but tech leading energy ({xle_xlk:+.0%}) — book shrunk"
            return 0.65, f"energy vs tech mixed ({xle_xlk:+.0%})"
    elif regime == "bull":
        if np.isfinite(xly_xlp):
            if xly_xlp > 0.01:
                return 1.0, f"cyclicals confirming vs staples ({xly_xlp:+.0%})"
            if xly_xlp < -0.03:
                return 0.35, f"soft oil but defensives leading ({xly_xlp:+.0%}) — book shrunk"
            return 0.70, f"cyclicals vs staples mixed ({xly_xlp:+.0%})"
    elif regime == "bear":
        if np.isfinite(hyg_ief):
            if hyg_ief < -0.01:
                return 1.0, f"credit confirming the shock ({hyg_ief:+.0%})"
            return 0.55, f"VIX shock without credit stress ({hyg_ief:+.0%})"
        return 0.75, "VIX shock, credit ratio unavailable"
    elif regime == "reset":
        if np.isfinite(gld_spy):
            if gld_spy > 0.03:
                return 1.0, f"gold outrunning stocks ({gld_spy:+.0%})"
            return 0.45, f"reset triggers without gold lead ({gld_spy:+.0%})"
    elif regime == "repress":
        if np.isfinite(gdx_spy):
            if gdx_spy > 0:
                return 1.0, f"miners confirming debasement ({gdx_spy:+.0%})"
            return 0.50, f"liquidity+gold without miner lead ({gdx_spy:+.0%})"
    elif regime == "strong":
        if np.isfinite(eem_spy):
            if eem_spy < 0:
                return 1.0, f"dollar pulling money home ({eem_spy:+.0%})"
            return 0.50, f"dollar up but EM still leading ({eem_spy:+.0%})"
    elif regime == "qe":
        return 0.90, "gauge is the confirmation"
    elif regime == "carry":
        return 0.90, "yen+Nasdaq signature"
    elif regime == "diesel":
        return 0.85, "named diesel book"
    elif regime == "aicap":
        xlu = _rel63(closes, "XLU", "XLK")
        hyg = _rel63(closes, "HYG", "IEF")
        if ((np.isfinite(xlu) and xlu > 0.02)
                or (np.isfinite(hyg) and hyg < -0.01)):
            return 1.0, "power or credit confirming the financing book"
        return 0.40, "CAPE stretched but power and credit are not confirming — book shrunk"
    return 1.0, ""


def lens_multipliers(regime, sectors, industries=None, confirm=1.0):
    """Sector × industry tilt, shrunk toward 1.0 when confirm < 1."""
    n = len(sectors)
    if not regime or regime in ("off",):
        return np.ones(n, dtype=float)
    sec_t = SECTOR_TILTS.get(regime) or {}
    ind_t = INDUSTRY_TILTS.get(regime) or {}
    c = float(np.clip(1.0 if confirm is None else confirm, 0.30, 1.0))
    inds = industries if industries is not None else [""] * n
    out = np.empty(n, dtype=float)
    for i, (s, ind) in enumerate(zip(sectors, inds)):
        m = float(sec_t.get(str(s), 1.0)) * float(ind_t.get(str(ind), 1.0))
        out[i] = 1.0 + (m - 1.0) * c
    return out


def macro_regime(closes: pd.DataFrame, pressure_gauge=None) -> dict:
    """Classify the live macro state — same decision order as the simulator's
    gkey(): qe → stag → bull → bear → strong → base, plus carry and a
    ratio fallback so 'base' is not the dump-bin for a quiet rotation."""
    imp = impulses(closes).iloc[-1]
    oil, uup, tlt = _r63_sym(closes, "USO"), _r63_sym(closes, "UUP"), _r63_sym(closes, "TLT")
    vix_z = float(imp.get("^VIX", np.nan))
    gold = _r63_sym(closes, "GLD")
    drivers = []
    soft = False
    if (pressure_gauge is not None and pressure_gauge >= 1
            and np.isfinite(gold) and gold >= 0.08
            and (not np.isfinite(uup) or uup <= 0.02)):
        # liquidity expanding AND gold leading AND the dollar not strengthening:
        # that combination is debasement, not a risk-on liquidity melt-up
        reg = "repress"
        drivers.append(f"gauge +{pressure_gauge} with gold {gold:+.0%}/63d and a soft dollar")
    elif pressure_gauge is not None and pressure_gauge >= 2:
        reg = "qe"; drivers.append(f"pressure gauge +{pressure_gauge} (liquidity building)")
    elif np.isfinite(oil) and oil > 0.15 and (not np.isfinite(tlt) or tlt < 0):
        reg = "stag"; drivers.append(f"oil +{oil:.0%}/63d with bonds soft")
    elif np.isfinite(oil) and oil < -0.05 and (not np.isfinite(vix_z) or vix_z < 0.5):
        reg = "bull"; drivers.append(f"oil {oil:+.0%}/63d, vol calm")
    elif np.isfinite(vix_z) and vix_z >= 1.25:
        reg = "bear"; drivers.append(f"VIX impulse z {vix_z:+.1f} (shock)")
    elif (np.isfinite(imp.get("FXY", np.nan)) and imp.get("FXY") >= 1.75
          and np.isfinite(imp.get("QQQ", np.nan)) and imp.get("QQQ") <= -0.75):
        reg = "carry"
        drivers.append(
            f"yen carry unwind (FXY z {imp.get('FXY'):+.1f}, QQQ draining)")
    elif (np.isfinite(gold) and np.isfinite(uup) and np.isfinite(tlt)
          and gold > 0.05 and uup < 0.0 and tlt < -0.02):
        # gold up + dollar down + long yields UP = creditors stepping back.
        # The rising-yield leg is what separates this from Debasement, where
        # policy buying pins yields down.
        reg = "reset"
        drivers.append(f"gold {gold:+.0%} with the dollar {uup:+.0%} and long "
                       f"yields rising (TLT {tlt:+.0%}) — creditors backing away")
    elif _aicap_stress(closes)[0]:
        _hit, _cape, _why = _aicap_stress(closes)
        reg = "aicap"
        drivers.append(_why or f"Shiller CAPE {_cape:.1f}× with the financing tape")
    elif np.isfinite(uup) and uup > 0.04:
        reg = "strong"; drivers.append(f"dollar +{uup:.0%}/63d")
    else:
        # Quiet tape still rotates. A clear discretionary/credit ratio is a
        # soft call — confirmation will keep the book mild.
        xly_xlp = _rel63(closes, "XLY", "XLP")
        hyg_ief = _rel63(closes, "HYG", "IEF")
        if np.isfinite(xly_xlp) and xly_xlp > 0.04:
            reg, soft = "bull", True
            drivers.append(f"XLY/XLP {xly_xlp:+.0%} — risk appetite on (soft call)")
        elif np.isfinite(xly_xlp) and xly_xlp < -0.04:
            reg, soft = "bear", True
            drivers.append(f"XLY/XLP {xly_xlp:+.0%} — defensive rotation (soft call)")
        elif np.isfinite(hyg_ief) and hyg_ief < -0.03:
            reg, soft = "bear", True
            drivers.append(f"HYG/IEF {hyg_ief:+.0%} — credit backing away (soft call)")
        else:
            reg = "base"
            drivers.append("no dominant macro force")
    confirm, cnote = regime_confirm(reg, closes)
    if soft:
        confirm = min(float(confirm), 0.55)
        drivers.append("soft ratio call — tilt capped at 55%")
    if cnote:
        drivers.append(cnote)
    if np.isfinite(gold):
        drivers.append(f"gold {gold:+.0%}/63d")
    return dict(regime=reg, label=REGIME_LABELS[reg], drivers=drivers,
                confirm=round(float(confirm), 2), confirm_note=cnote)


def _node_follow_corr(node: str, node_closes: pd.DataFrame):
    """Vectorized lagged corr of one node vs EVERY dump stock (t → t+5)."""
    panel, tickers, sectors, mdv, dts = load_dump_panel()
    C = panel["c"]
    n = node_closes[node].dropna()
    n.index = pd.to_datetime(n.index).tz_localize(None)
    common = dts.intersection(n.index)
    if len(common) < 120:
        return None
    n_ix = {d: i for i, d in enumerate(dts)}
    rows_ix = np.array([n_ix[d] for d in common])
    Cc = C[rows_ix]
    nd = n.reindex(common).values
    node_r5 = nd[5:] / nd[:-5] - 1.0
    stk_r5 = Cc[5:] / Cc[:-5] - 1.0
    x = node_r5[:-5]; y = stk_r5[5:]
    # PAIRWISE-COMPLETE. Column means over the full series biased gappy names
    # (IPOs, recent listings, halt-resume): on a test series that was 0.994
    # correlated on its overlapping window, full-column means reported 0.763.
    # This feeds the 29-point tailwind pillar, so the bias moved real ranks.
    valid = np.isfinite(x)[:, None] & np.isfinite(y)
    xb = np.where(valid, x[:, None], 0.0)
    yb = np.where(valid, y, 0.0)
    n = valid.sum(axis=0).astype(float)
    with np.errstate(invalid="ignore", divide="ignore"):
        sx, sy = xb.sum(axis=0), yb.sum(axis=0)
        cov = (xb * yb).sum(axis=0) - sx * sy / n
        vx = (xb ** 2).sum(axis=0) - sx ** 2 / n
        vy = (yb ** 2).sum(axis=0) - sy ** 2 / n
        corr = cov / np.sqrt(vx * vy)
    corr[n < 60] = np.nan            # too little overlap to trust
    return corr


def mega_scan(node_closes: pd.DataFrame, pressure_gauge=None, top: int = 20,
              regime_override: str | None = None,
              apply_macro: bool = True,
              hot_only: int = 0, use_sector_flow: bool = True,
              flow_live: bool = False, flow_lookback: int = SECTOR_FLOW_LOOKBACK,
              flow_offset: int = 0,
              only_sectors: list | None = None) -> tuple:
    """THE combined screener: IGNITION technicals + macro-simulator quality
    DNA + cascade tailwind + macro-regime sector fit, over the whole dump
    (all markets). Returns (top-N DataFrame, regime dict)."""
    panel, tickers, sectors, mdv, dts = load_dump_panel()
    funds = dump_fundamentals_all()
    C, V = panel["c"], np.nan_to_num(panel["v"])
    T, N = C.shape
    px = C[-1]
    # Stale-price guard: the panel forward-fills gaps, so a stock whose last
    # real print was days ago can still show a "current" price. Require an
    # actual (non-filled) close in the last 3 sessions of the raw panel.
    _raw_recent = _recent_ok_mask(panel)
    tradeable = np.isfinite(px) & (px >= 3.0) & (mdv >= 2e6) & _raw_recent

    def _pct(a):
        s = pd.Series(np.where(tradeable, a, np.nan))
        return s.rank(pct=True).values

    # ── pillar 1: IGNITION technicals (vectorized from OHLCV) ────────
    mom63 = C[-6] / C[-64] - 1.0
    lo63 = np.nanmin(panel["l"][-63:], 0); hi63 = np.nanmax(panel["h"][-63:], 0)
    rangepos = (px - lo63) / np.where(hi63 - lo63 == 0, np.nan, hi63 - lo63)
    rvol = V[-5:].mean(0) / np.where(V[-63:].mean(0) == 0, np.nan, V[-63:].mean(0))
    ma50 = np.nanmean(C[-50:], 0)
    above50 = (px > ma50).astype(float)
    d = np.diff(C, axis=0)
    up = np.clip(d[-14:], 0, None)
    dn = np.clip(-d[-14:], 0, None)
    with np.errstate(invalid="ignore", divide="ignore"):
        rsi = 100.0 - 100.0 / (1.0 + np.nanmean(up, 0) / np.nanmean(dn, 0))
    rsi_sweet = ((rsi > 45) & (rsi < 65)).astype(float)

    def _ewm_axis0(a, span):
        alpha = 2.0 / (span + 1.0)
        out = np.empty(a.shape, dtype=np.float64)
        x0 = np.asarray(a[0], dtype=np.float64)
        out[0] = np.where(np.isfinite(x0), x0, 0.0)
        om = 1.0 - alpha
        for i in range(1, a.shape[0]):
            xi = np.asarray(a[i], dtype=np.float64)
            xi = np.where(np.isfinite(xi), xi, out[i - 1])
            out[i] = alpha * xi + om * out[i - 1]
        return out

    e12 = _ewm_axis0(C, 12)
    e26 = _ewm_axis0(C, 26)
    macd = e12 - e26
    sig = _ewm_axis0(macd, 9)
    mb = macd > sig
    macd_bull = mb[-1].astype(float)
    tech = (0.30 * _pct(mom63) + 0.22 * _pct(rangepos) + 0.18 * _pct(np.minimum(rvol, 5))
            + 0.10 * above50 + 0.10 * rsi_sweet + 0.10 * macd_bull)

    # ── catalyst pillar: signed dump flags (walk-forward on the gz dump) ──
    # WASH OUT +0.9%/5d, SELL OFF −3.0%/5d, GAP UP −1.2%/5d, BREAKOUT +0.6%/21d
    brk = px >= np.nanmax(panel["h"][-63:-1], 0) * 0.999
    wash = px <= np.nanmin(panel["l"][-63:-1], 0) * 1.001
    ret1d = C[-1] / C[-2] - 1.0
    selloff = (rvol >= 2.5) & (ret1d <= -0.04)
    gap_up = (panel["o"][-1] / C[-2] - 1.0) >= 0.03
    squeeze_setup = (np.nan_to_num(funds["ShortPctFloat"]) >= 0.15) & (mom63 > 0)
    earn_up = np.isfinite(funds["EarningsGrowth"]) & (funds["EarningsGrowth"] >= 0.25)
    cat_raw = (CATALYST_METRICS["washout"]["value"] * wash.astype(float)
               + CATALYST_METRICS["earn_up"]["value"] * earn_up.astype(float)
               + CATALYST_METRICS["breakout"]["value"] * brk.astype(float)
               + CATALYST_METRICS["selloff"]["value"] * selloff.astype(float)
               + CATALYST_METRICS["gap_up"]["value"] * gap_up.astype(float)
               + CATALYST_METRICS["squeeze"]["value"] * squeeze_setup.astype(float))
    cat = _pct(cat_raw)
    cat_up, cat_down = [], []
    for k in range(N):
        keys = []
        if wash[k]: keys.append("washout")
        if earn_up[k]: keys.append("earn_up")
        if brk[k]: keys.append("breakout")
        if selloff[k]: keys.append("selloff")
        if gap_up[k]: keys.append("gap_up")
        if squeeze_setup[k]: keys.append("squeeze")
        pack = assemble_catalysts(keys)
        cat_up.append(pack["up"])
        cat_down.append(pack["down"])
    cat_up = np.array(cat_up, dtype=object)
    cat_down = np.array(cat_down, dtype=object)

    # ── pillar 2: quality DNA (macro-simulator scoring philosophy) ───
    # UNKNOWN IS NOT AVERAGE. Previously a missing ROIC became 0.0 and was
    # percentile-ranked — but 41% of real stocks have NEGATIVE ROIC, so a
    # fake zero landed near the 43rd percentile and OUTRANKED them. Missing
    # Piotroski defaulted to 4/9, above the market median of 3. Net effect:
    # companies with no data scored like average companies. Now every missing
    # fundamental ranks at the BOTTOM of its component, and the row's overall
    # data completeness is reported so the user can see what's actually known.
    piotr = funds["Piotroski"]; gc = funds["GoldenCross"]
    roic = funds["ROIC"]; rg = funds["RevenueGrowth"]; eg = funds["EarningsGrowth"]

    def _pct_missing_last(a):
        """Percentile rank among tradeable stocks; NaN -> 0.0 (worst)."""
        s = pd.Series(np.where(tradeable & np.isfinite(a), a, np.nan))
        r = s.rank(pct=True).values
        return np.nan_to_num(r, nan=0.0)

    quality = (0.35 * np.nan_to_num(np.clip(piotr / 9.0, 0, 1), nan=0.0)
               + 0.15 * np.nan_to_num(np.clip(gc, 0, 1), nan=0.0)
               + 0.20 * _pct_missing_last(np.clip(roic, -1, 2))
               + 0.15 * _pct_missing_last(np.clip(rg, -1, 3))
               + 0.15 * _pct_missing_last(np.clip(eg, -2, 5)))

    # data completeness: how many of the 5 quality inputs this stock actually has
    _have = (np.isfinite(piotr).astype(int) + np.isfinite(gc).astype(int)
             + np.isfinite(roic).astype(int) + np.isfinite(rg).astype(int)
             + np.isfinite(eg).astype(int))
    _missing_names = []
    for k in range(N):
        miss = []
        if not np.isfinite(piotr[k]): miss.append("Piotroski")
        if not np.isfinite(roic[k]): miss.append("ROIC")
        if not np.isfinite(rg[k]): miss.append("RevGrowth")
        if not np.isfinite(eg[k]): miss.append("EarnGrowth")
        if not np.isfinite(gc[k]): miss.append("GoldenCross")
        _missing_names.append(", ".join(miss))
    _missing_names = np.array(_missing_names, dtype=object)

    # ── pillar 3: cascade tailwind (waves already moving toward it) ──
    imp = impulses(node_closes).iloc[-1]
    tail = np.zeros(N)
    hot = [(nsym, float(z)) for nsym, z in imp.items()
           if np.isfinite(z) and abs(z) >= 1.0 and nsym in node_closes.columns]
    used_nodes = []
    for nsym, z in hot:
        corr = _node_follow_corr(nsym, node_closes)
        if corr is None:
            continue
        c = np.where(np.abs(corr) >= 0.12, corr, 0.0)
        tail += np.nan_to_num(c) * np.clip(z, -3, 3)
        used_nodes.append(NODES.get(nsym, (nsym,))[0])
    tail_pct = _pct(tail) if len(used_nodes) else np.full(N, 0.5)

    # ── pillar 4: macro-regime sector fit ────────────────────────────
    if not apply_macro:
        # macro lens OFF — pure flow/quality ranking, no sector tilt at all
        regime = dict(regime="off", label="🚫 Macro lens off — no sector tilt applied",
                      drivers=["macro lens disabled — ranking on the raw score"],
                      confirm=1.0)
        tilts = {}
        confirm = 1.0
    elif regime_override and regime_override in REGIME_LABELS:
        regime = dict(regime=regime_override, label=REGIME_LABELS[regime_override],
                      drivers=["manual scenario override — matched to your "
                               "Macro Sim sliders, not live detection"],
                      confirm=1.0)
        tilts = SECTOR_TILTS.get(regime["regime"], {})
        confirm = 1.0
    else:
        regime = macro_regime(node_closes, pressure_gauge)
        tilts = SECTOR_TILTS.get(regime["regime"], {})
        confirm = float(regime.get("confirm") or 1.0)
    try:
        industries = dump_industries()
        if len(industries) != len(sectors):
            industries = np.array([""] * len(sectors), dtype="U64")
    except Exception:
        industries = np.array([""] * len(sectors), dtype="U64")
    if apply_macro and tilts:
        macro_mult = lens_multipliers(regime["regime"], sectors, industries, confirm)
    else:
        macro_mult = np.ones(len(sectors), dtype=float)
    sec_arr = np.array(sectors)

    # ── sector flow: where money went in the last session ────────────
    flow_pct = np.full(N, 0.5)
    flow_df = pd.DataFrame()
    if use_sector_flow or hot_only:
        try:
            flow_df = sector_flow(lookback=flow_lookback, offset=flow_offset,
                                  use_live=flow_live)
        except Exception:
            flow_df = pd.DataFrame()
    if only_sectors:
        want = {str(s) for s in only_sectors}
        tradeable = tradeable & np.array([str(s) in want for s in sec_arr])
    if not flow_df.empty:
        fmap = dict(zip(flow_df.Sector, flow_df.FlowPct))
        flow_pct = np.array([fmap.get(str(s), 0.5) for s in sec_arr])
        if hot_only and not only_sectors:
            hot = set(flow_df.Sector.head(int(hot_only)))
            tradeable = tradeable & np.array([str(s) in hot for s in sec_arr])

    # ── base cascade score (technicals + quality + tailwind + catalyst) ──
    # NOTE: the macro multiplier is applied to RANKING WITHIN sectors, not as
    # a global scale — otherwise the single most-favored sector sweeps the
    # whole board. See the diversified allocator below.
    core = (42 * tech + 23 * quality + 29 * tail_pct + 6 * cat)
    if use_sector_flow and not flow_df.empty:
        # +8 points of sector-flow percentile == the 0.20 tilt validated in the
        # walk-forward (tech spans 42 points there, 0.20 x 42 ~ 8)
        core = core + SECTOR_FLOW_WEIGHT * flow_pct
    core = np.where(tradeable, core, -np.inf)

    if not tilts or confirm < 0.50:
        # Unconfirmed Auto: do not force lead-sector quotas the tape is
        # already contradicting. Mild MacroFit still nudges the order.
        score = core * (macro_mult if tilts else 1.0)
        order = np.argsort(-score)[:top]
    else:
        # ── DIVERSIFIED SCENARIO ALLOCATION ──────────────────────────
        # 1. the scenario's LEADS = sectors it favors (tilt >= 1.0).
        # 2. give each lead a SLOT QUOTA proportional to its tilt, but
        #    capped so no sector can dominate — forces a diverse list.
        # 3. within each sector, pick the best names by cascade score.
        # 4. backfill any remaining slots with the best leftover names
        #    (favored sectors first) so we always return `top` picks.
        leads = {s: t for s, t in tilts.items() if t >= 1.0}
        if not leads:                       # all-defensive regime: take top few
            leads = dict(sorted(tilts.items(), key=lambda kv: -kv[1])[:4])
        weight_sum = sum(leads.values())
        # cap: at most ~35% of the book in any one sector (min 2 slots)
        cap = max(2, int(np.ceil(top * 0.35)))
        quota = {}
        for s, t in leads.items():
            q = int(round(top * (t / weight_sum)))
            quota[s] = min(max(q, 1), cap)

        chosen = []
        picked_mask = np.zeros(len(core), dtype=bool)
        for s in sorted(leads, key=lambda x: -leads[x]):
            sec_ix = np.where((sec_arr == s) & np.isfinite(core))[0]
            if not len(sec_ix):
                continue
            sec_ix = sec_ix[np.argsort(-core[sec_ix])][:quota[s]]
            chosen.extend(sec_ix.tolist())
            picked_mask[sec_ix] = True
            if len(chosen) >= top:
                break

        # backfill remaining slots — best leftover names, favored sectors
        # weighted up so the thesis still tilts the fill, capped per sector
        if len(chosen) < top:
            from collections import Counter
            sec_count = Counter(sec_arr[chosen].tolist())
            fill_score = np.where(picked_mask, -np.inf, core) * macro_mult
            for gi in np.argsort(-fill_score):
                if len(chosen) >= top:
                    break
                if picked_mask[gi] or not np.isfinite(core[gi]):
                    continue
                s = sec_arr[gi]
                if sec_count[s] >= cap:       # respect the diversity cap
                    continue
                chosen.append(int(gi)); picked_mask[gi] = True
                sec_count[s] += 1

        chosen = chosen[:top]
        # order the final book by cascade score (best first)
        score = core.copy()
        order = np.array(chosen)[np.argsort(-core[chosen])] if chosen else np.array([], dtype=int)

    df = pd.DataFrame({
        "Ticker": tickers[order], "Sector": sec_arr[order],
        "Price": px[order].round(2), "Score": core[order].round(1),
        "Tech": (tech[order] * 100).round(0), "Quality": (quality[order] * 100).round(0),
        "Tailwind": (tail_pct[order] * 100).round(0),
        "MacroFit": macro_mult[order].round(2),
        "Piotroski": piotr[order], "RevGrowth": rg[order],
        "RVOL": np.round(rvol[order], 2), "RangePos": np.round(rangepos[order], 2),
        "SecFlow": np.round(flow_pct[order] * 100, 0),
        "Data": [f"{h}/5" for h in _have[order]],
        "Missing": _missing_names[order],
        CAT_UP_COL: cat_up[order],
        CAT_DOWN_COL: cat_down[order],
    })
    regime["hot_nodes"] = used_nodes
    regime["n_sectors"] = int(df.Sector.nunique()) if not df.empty else 0
    regime["flow"] = flow_df
    regime["hot_only"] = int(hot_only)
    regime["only_sectors"] = list(only_sectors) if only_sectors else None
    return df.reset_index(drop=True), regime


# ═════════ IGNITION news catalysts (keyword buckets, ported) ═════════
CATALYST_KEYWORDS = {
    "earnings": ["earnings", "eps", "revenue beat", "quarterly results", "q1", "q2",
                 "q3", "q4", "fiscal", "guidance", "outlook", "profit", "loss", "surprise"],
    "fda": ["fda", "food and drug", "pdufa", "nda", "bla", "inda", "clinical trial",
            "phase 1", "phase 2", "phase 3", "approval", "approved", "clearance",
            "510k", "drug", "biologics", "clinical hold"],
    "legal": ["lawsuit", "settlement", "verdict", "litigation", "court", "ruling",
              "judgment", "class action", "sued", "damages", "injunction", "doj",
              "sec investigation", "subpoena", "antitrust"],
    "buyout": ["acquisition", "acquire", "merger", "takeover", "buyout", "going private",
               "lbo", "strategic review", "sale process", "offer to acquire", "bid for",
               "deal with", "m&a"],
    "partnership": ["partnership", "collaboration", "joint venture", "alliance",
                    "agreement", "contract", "mou", "supply agreement", "licensing deal",
                    "strategic agreement", "selected by"],
    "squeeze": ["short squeeze", "short interest", "most shorted", "short seller",
                "short covering", "days to cover"],
    "breakout": ["52-week high", "all-time high", "breakout", "new high",
                 "technical breakout", "resistance broken", "record high"],
    "geopolitical": ["tariff", "sanction", "trade war", "geopolitical", "supply chain",
                     "export ban", "china", "russia", "ukraine", "energy crisis", "oil",
                     "opec", "nato", "war", "conflict", "defense contract", "pentagon"],
    "rate": ["fed", "federal reserve", "interest rate", "rate hike", "rate cut", "fomc",
             "powell", "inflation", "cpi", "ppi", "hawkish", "dovish", "treasury yield"],
    "earn_growth": ["record earnings", "earnings growth", "eps growth", "profit surge",
                    "earnings beat", "record profit", "blowout quarter", "record quarter",
                    "beat estimates", "exceeded expectations", "top-line beat"],
    "offering": ["secondary offering", "share offering", "atm offering", "dilution",
                 "registered direct", "priced offering", "public offering",
                 "equity raise", "sold shares", "issues shares"],
}
CATALYST_MIN_HITS = {"earnings": 1, "fda": 2, "legal": 2, "buyout": 2, "partnership": 2,
                     "squeeze": 1, "breakout": 1, "geopolitical": 2, "rate": 2,
                     "earn_growth": 1, "offering": 2}
CATALYST_SECTOR_WHITELIST = {
    "fda": ["health", "pharma", "biotech", "drug", "life science", "medical",
            "clinical", "therapeut", "diagnostic", "biolog", "genomic"],
    "geopolitical": ["energy", "material", "defense", "industrial", "semiconductor",
                     "technology", "mining", "oil", "chemical", "aerospace", "transport"],
    "rate": ["financial", "bank", "real estate", "reit", "utility", "insurance",
             "mortgage", "savings", "trust"],
}
CATALYST_EMOJI = {"earnings": "📊", "fda": "💊", "legal": "⚖️", "buyout": "🤝",
                  "partnership": "🔗", "squeeze": "🩳", "breakout": "🚀",
                  "geopolitical": "🌍", "rate": "🏦", "earn_growth": "📈",
                  "offering": "💸"}
IGNITION_CAT_LABELS = {
    "earnings": "📊 EARNINGS", "fda": "💊 FDA", "buyout": "🤝 M&A",
    "partnership": "🔗 DEAL", "legal": "⚖️ LEGAL", "squeeze": "🩳 SQUEEZE",
    "breakout": "🚀 BREAKOUT", "geopolitical": "🌍 GEO/MACRO",
    "rate": "🏦 FED/RATES", "earn_growth": "📈 EARN ↑",
    "offering": "💸 OFFERING",
}
BIMODAL_LABEL = "🔶 BIMODAL"


_NEWS_DETAIL_CACHE = {}
_NEWS_DETAIL_TTL = 6 * 3600


def news_catalyst_detail(tickers: list, sectors: dict | None = None) -> dict:
    """Per-ticker Ignition news tags + filtered (sector/threshold) hits."""
    import time as _time
    os.environ.setdefault("YF_DISABLE_CURL_CFFI", "1")
    sectors = sectors or {}
    out = {}
    if _yahoo_cooling():
        return out
    try:
        import yfinance as yf
    except Exception:
        return out
    now = _time.monotonic()
    for raw in tickers:
        tk = str(raw or "").strip().upper()
        if not tk:
            continue
        _sec_key = str(sectors.get(tk) or sectors.get(raw) or "")
        _ck = (tk, _sec_key)
        hit = _NEWS_DETAIL_CACHE.get(_ck)
        if hit and (now - hit[0]) < _NEWS_DETAIL_TTL:
            if hit[1]:
                out[tk] = hit[1]
            continue
        if _yahoo_cooling():
            break
        try:
            arts = _yf_call(lambda s=tk: yf.Ticker(s).news) or []
        except Exception:
            continue
        blob = " ".join(
            f"{(a.get('content') or a).get('title','')} {(a.get('content') or a).get('summary','')}"
            for a in arts[:12]).lower()
        sec = str(sectors.get(tk) or sectors.get(raw) or "").lower()
        on, filtered = [], []
        for ctype, words in CATALYST_KEYWORDS.items():
            hits = sum(1 for w in words if w in blob)
            if hits <= 0:
                continue
            wl = CATALYST_SECTOR_WHITELIST.get(ctype)
            gated = wl is not None and sec and not any(w in sec for w in wl)
            if hits >= CATALYST_MIN_HITS.get(ctype, 1) and not gated:
                on.append(ctype)
            else:
                filtered.append(ctype)
        detail = {"on": on, "filtered": filtered} if (on or filtered) else None
        _NEWS_DETAIL_CACHE[_ck] = (now, detail)
        if detail:
            out[tk] = detail
    return out


def news_catalysts(tickers: list, sectors: dict | None = None) -> dict:
    "News tags for a SHORTLIST, mapped onto the signed catalyst set."
    detail = news_catalyst_detail(tickers, sectors)
    out = {}
    for tk, d in detail.items():
        pack = assemble_catalysts(news=d)
        if pack["text"]:
            out[tk] = pack["text"]
    return out


def lens_book_order(core, sectors, tilts, macro_mult, top, confirm=1.0):
    """Indexes for a macro-lens book. `core` is the untouched ranking score.

    A named lens with a confirmed tape uses the same sector quotas as the
    cascade scan: each leading sector gets a share of the list, capped so
    one sector cannot take it, and names inside a sector stay in `core`
    order. The finished book is also sorted by `core`. An off lens, an
    empty playbook, or a tape that does not confirm skips the quotas and
    just multiplies by the (already shrunk) sector factor.
    """
    core = np.asarray(core, dtype=float)
    sec_arr = np.asarray(sectors)
    macro_mult = np.asarray(macro_mult, dtype=float)
    top = int(top)
    confirm = 1.0 if confirm is None else float(confirm)
    if top <= 0 or core.size == 0:
        return np.array([], dtype=int)
    finite = np.isfinite(core)
    if not tilts or confirm < 0.50:
        score = core * (macro_mult if tilts else 1.0)
        score = np.where(finite, score, -np.inf)
        n = int(min(top, np.isfinite(score).sum()))
        if n <= 0:
            return np.array([], dtype=int)
        return np.argsort(-score)[:n]

    leads = {s: t for s, t in tilts.items() if t >= 1.0}
    if not leads:
        leads = dict(sorted(tilts.items(), key=lambda kv: -kv[1])[:4])
    weight_sum = sum(leads.values()) or 1.0
    cap = max(2, int(np.ceil(top * 0.35)))
    quota = {}
    for s, t in leads.items():
        q = int(round(top * (t / weight_sum)))
        quota[s] = min(max(q, 1), cap)

    chosen = []
    picked_mask = np.zeros(len(core), dtype=bool)
    for s in sorted(leads, key=lambda x: -leads[x]):
        sec_ix = np.where((sec_arr == s) & finite)[0]
        if not len(sec_ix):
            continue
        sec_ix = sec_ix[np.argsort(-core[sec_ix])][:quota[s]]
        chosen.extend(sec_ix.tolist())
        picked_mask[sec_ix] = True
        if len(chosen) >= top:
            break
    if len(chosen) < top:
        from collections import Counter
        sec_count = Counter(sec_arr[chosen].tolist())
        fill_score = np.where(picked_mask | ~finite, -np.inf, core) * macro_mult
        for gi in np.argsort(-fill_score):
            if len(chosen) >= top:
                break
            if picked_mask[gi] or not finite[gi]:
                continue
            s = sec_arr[gi]
            if sec_count[s] >= cap:
                continue
            chosen.append(int(gi))
            picked_mask[gi] = True
            sec_count[s] += 1
    chosen = chosen[:top]
    if not chosen:
        return np.array([], dtype=int)
    chosen = np.array(chosen, dtype=int)
    return chosen[np.argsort(-core[chosen])]


def felix_scan(top: int = 20, apply_macro: bool = False,
               regime_override: str | None = None,
               node_closes: pd.DataFrame | None = None,
               pressure_gauge=None,
               only_sectors: list | None = None) -> tuple:
    """🎩 Felix — the investment-banker quality checklist from the hybrid
    screener, run across the entire nightly dump. Five tests: return on
    capital (ROIC), moat (proxied by ROIC + its trend — the dump carries no
    gross margin), cash (owner-earnings yield), stability (Piotroski), sane
    price (hard P/E gate 0-50). Weights mirror the screener preset exactly:
    ROIC x5, OE_Yield x4, Piotroski x4, ROIC_Trend x2, growth x1 each.

    The Felix number never includes the macro lens. When `apply_macro` is
    on, the lens only decides which quality names make the book, the same
    way it re-orders Cascade and Best Odds. Returns (frame, regime)."""
    panel, tickers, sectors, mdv, dts = load_dump_panel()
    funds = dump_fundamentals_all()
    px = panel["c"][-1]
    pe = funds["P/E"]
    roic = funds["ROIC"]; oe = funds["OE_Yield"]; pio = funds["Piotroski"]
    rt = funds["ROIC_Trend"]; rg = funds["RevenueGrowth"]; eg = funds["EarningsGrowth"]
    ok = (np.isfinite(px) & (px >= 3.0) & (mdv >= 2e6)
          & np.isfinite(pe) & (pe > 0) & (pe <= 50)          # Test 5: sane price
          & np.isfinite(roic) & np.isfinite(pio))

    # UNKNOWN IS NOT AVERAGE (same fix as mega_scan): a missing input ranks
    # at the BOTTOM of its component instead of being coerced to 0.0 and
    # percentile-ranked into the middle of the pack. ROIC and Piotroski are
    # already hard-required by `ok`; OE yield, ROIC trend and the growth
    # figures previously slipped through as fake zeros.
    def _pct(a):
        """Percentile among eligible names; missing -> 0.0 (worst)."""
        s = pd.Series(np.where(ok & np.isfinite(a), a, np.nan))
        return np.nan_to_num(s.rank(pct=True).values, nan=0.0)

    score = (5 * _pct(roic)
             + 4 * _pct(oe)
             + 4 * np.nan_to_num(np.clip(pio / 9.0, 0, 1), nan=0.0)
             + 2 * _pct(rt)
             + 1 * _pct(np.clip(rg, -1, 3))
             + 1 * _pct(np.clip(eg, -2, 5))) / 17 * 100
    if only_sectors:
        want = {str(s) for s in only_sectors}
        ok = ok & np.array([str(s) in want for s in sectors])
    core = np.where(ok, score, -np.inf)
    sec_arr = np.array(sectors)
    if not apply_macro:
        regime = dict(regime="off",
                      label="🚫 Macro lens off — Felix quality only",
                      drivers=["macro lens disabled — ranking on the Felix score"],
                      confirm=1.0)
        tilts, confirm = {}, 1.0
        macro_mult = np.ones(len(sec_arr), dtype=float)
    elif regime_override and regime_override in REGIME_LABELS:
        regime = dict(regime=regime_override,
                      label=REGIME_LABELS[regime_override],
                      drivers=["manual scenario override — matched to the "
                               "lens you picked, not live detection"],
                      confirm=1.0)
        tilts = SECTOR_TILTS.get(regime["regime"], {})
        confirm = 1.0
    else:
        regime = (macro_regime(node_closes, pressure_gauge)
                  if node_closes is not None else
                  dict(regime="base", label=REGIME_LABELS["base"],
                       drivers=["no price history — lens left neutral"],
                       confirm=1.0))
        tilts = SECTOR_TILTS.get(regime["regime"], {})
        confirm = float(regime.get("confirm") or 1.0)
    if apply_macro and tilts:
        try:
            industries = dump_industries()
            if len(industries) != len(sec_arr):
                industries = np.array([""] * len(sec_arr), dtype="U64")
        except Exception:
            industries = np.array([""] * len(sec_arr), dtype="U64")
        macro_mult = lens_multipliers(regime["regime"], sec_arr, industries, confirm)
    elif apply_macro:
        macro_mult = np.ones(len(sec_arr), dtype=float)
    order = lens_book_order(core, sec_arr, tilts if apply_macro else {},
                            macro_mult, top, confirm if apply_macro else 1.0)
    # tests: a missing input can never PASS a test (isfinite guard)
    tests = ((np.isfinite(roic) & (roic >= 0.15)).astype(int)
             + (np.isfinite(pio) & (pio >= 7)).astype(int)
             + (np.isfinite(oe) & (oe >= 0.04)).astype(int)
             + (np.isfinite(rt) & (rt > 0)).astype(int))
    have = (np.isfinite(roic).astype(int) + np.isfinite(oe).astype(int)
            + np.isfinite(pio).astype(int) + np.isfinite(rt).astype(int)
            + np.isfinite(rg).astype(int) + np.isfinite(eg).astype(int))
    frame = {
        "Ticker": tickers[order], "Sector": sec_arr[order],
        "Price": px[order].round(2), "Felix": np.round(core[order], 1),
        "Tests": [f"{t}/4" for t in tests[order]],
        "Data": [f"{h}/6" for h in have[order]],
        "ROIC": roic[order], "OE Yield": oe[order],
        "Piotroski": pio[order], "ROIC Trend": rt[order],
        "P/E": pe[order], "RevGrowth": rg[order],
    }
    if apply_macro:
        frame["MacroFit"] = np.round(macro_mult[order], 2)
    df = pd.DataFrame(frame).reset_index(drop=True)
    regime["n_sectors"] = int(df.Sector.nunique()) if not df.empty else 0
    regime["eligible"] = int(ok.sum())
    return df, regime


# ═════════ 🇯🇵 yen carry trade monitor ═════════
def yen_carry_monitor(closes: pd.DataFrame) -> dict:
    """The world's biggest funding trade, watched live. Borrowing at Japan's
    near-zero rates to fund global risk positions works until the yen surges —
    then every yen-funded long gets margin-called at once (Aug 5, 2024).
    The unwind SIGNATURE is coincidence: yen impulse UP while risk impulses
    point DOWN. Yen up alone is a currency move; yen up + QQQ/BTC down +
    VIX up is forced deleveraging."""
    imp = impulses(closes).iloc[-1]
    def z(sym):
        v = imp.get(sym, np.nan)
        return float(v) if np.isfinite(v) else np.nan
    def t63(sym):
        if sym not in closes.columns:
            return np.nan
        s = closes[sym].dropna()
        return float(s.iloc[-1] / s.iloc[-64] - 1) if len(s) > 64 else np.nan

    yen_z, yen_t = z("FXY"), t63("FXY")
    nik_z, nik_t = z("^N225"), t63("^N225")
    qqq_z, btc_z, vix_z = z("QQQ"), z("BTC-USD"), z("^VIX")

    confirms = []
    if np.isfinite(qqq_z) and qqq_z <= -0.75:
        confirms.append("QQQ draining")
    if np.isfinite(btc_z) and btc_z <= -0.75:
        confirms.append("BTC draining (24/7 canary)")
    if np.isfinite(vix_z) and vix_z >= 0.75:
        confirms.append("VIX waking")
    if np.isfinite(nik_z) and nik_z <= -1.0:
        confirms.append("Nikkei cracking")

    stress = 0.0
    if np.isfinite(yen_z) and yen_z > 0:
        stress = yen_z * (1 + 0.5 * len(confirms))
    if not np.isfinite(yen_z):
        level, label = "na", "⚪ No yen data — hit refresh"
    elif yen_z >= 1.75 and len(confirms) >= 2:
        level, label = "unwind", "🔴 UNWIND SIGNATURE — yen surging with risk draining in sync"
    elif yen_z >= 1.0:
        level, label = "stirring", "🟡 Yen stirring — funding leg tightening, watch for risk confirmation"
    elif yen_z <= -1.0:
        level, label = "carry_on", "🟢 Yen weakening — carry trade being ADDED, a tailwind for risk"
    else:
        level, label = "calm", "🟢 Carry calm — yen quiet, leveraged longs comfortable"
    return dict(level=level, label=label, stress=round(stress, 2),
                yen_z=round(yen_z, 2) if np.isfinite(yen_z) else None,
                yen_t63=yen_t, nikkei_z=round(nik_z, 2) if np.isfinite(nik_z) else None,
                nikkei_t63=nik_t, confirms=confirms,
                qqq_z=round(qqq_z, 2) if np.isfinite(qqq_z) else None,
                btc_z=round(btc_z, 2) if np.isfinite(btc_z) else None,
                vix_z=round(vix_z, 2) if np.isfinite(vix_z) else None)


def forecast_scan(node_closes: pd.DataFrame, F=None, R=None, pressure_gauge=None,
                  regime_override: str | None = None,
                  shortlist: int = 120, top: int = 20,
                  min_n: int = 300, apply_macro: bool = True,
                  hot_only: int = 0, use_sector_flow: bool = True,
                  flow_lookback: int = SECTOR_FLOW_LOOKBACK,
                  flow_offset: int = 0,
                  only_sectors: list | None = None) -> tuple:
    """🔮 Best-odds preset over a cascade SHORTLIST: take the top `shortlist`
    cascade names, forecast each, and rerank by ODDS OF GAIN.

    Uses the same vectorized analog matcher as forecast_all (restricted to the
    shortlist), so a stock's odds are identical whether you scan the whole
    universe or just the shortlist — no second code path to drift.

    `F`/`R` are accepted for backwards compatibility and intentionally unused:
    the vectorized matcher loads the analog library itself, so passing them
    built it twice.
    """
    # the shortlist must respect the SAME lens / hot-sector / flow settings the
    # user picked — otherwise "lens Off" still ran a regime-tilted shortlist and
    # the hot-sector banner described a filter that was never applied
    base, regime = mega_scan(node_closes, pressure_gauge=pressure_gauge,
                             top=shortlist, regime_override=regime_override,
                             apply_macro=apply_macro, hot_only=hot_only,
                             use_sector_flow=use_sector_flow,
                             flow_lookback=flow_lookback,
                             flow_offset=flow_offset,
                             only_sectors=only_sectors)
    if base.empty:
        return base, regime
    odds = forecast_all(min_n=min_n, only_tickers=list(base.Ticker))
    if odds.empty:
        return odds, regime
    odds = odds.copy()
    up_map = dict(zip(base.Ticker, base.get(CAT_UP_COL, pd.Series(dtype=object))))
    dn_map = dict(zip(base.Ticker, base.get(CAT_DOWN_COL, pd.Series(dtype=object))))
    odds[CAT_UP_COL] = [up_map.get(t, "") for t in odds.Ticker]
    odds[CAT_DOWN_COL] = [dn_map.get(t, "") for t in odds.Ticker]
    odds = odds.sort_values(["OddsUp", "Typical"], ascending=False).head(top)
    return odds.reset_index(drop=True), regime


def _now_features_all():
    """Today's analog features for EVERY dump stock at once — the vectorized
    twin of _now_features. Returns (feat matrix Nx4, tradeable mask)."""
    panel, tickers, sectors, mdv, dts = load_dump_panel()
    C, V = panel["c"], np.nan_to_num(panel["v"])
    t = C.shape[0] - 1
    with np.errstate(all="ignore"):
        mom = C[t - 5] / C[t - 63] - 1.0
        mom_pct = pd.Series(mom).rank(pct=True).values
        lo = np.nanmin(panel["l"][t - 62:t + 1], 0)
        hi = np.nanmax(panel["h"][t - 62:t + 1], 0)
        rangepos = (C[t] - lo) / np.where(hi - lo == 0, np.nan, hi - lo)
        rvbase = V[t - 62:t + 1].mean(0)
        rvol = V[t - 4:t + 1].mean(0) / np.where(rvbase == 0, np.nan, rvbase)
        above = (C[t] > np.nanmean(C[t - 49:t + 1], 0)).astype(np.float32)
    # NOTE: rvol is stored UNCAPPED here. forecast_all caps both sides at 3 when
    # matching (same as outcome_forecast); pre-capping only one side made the
    # universe scan select different analogs than the per-ticker Lookup.
    feats = np.column_stack([mom_pct, rangepos, rvol, above]).astype(np.float32)
    # same stale-price guard as mega_scan: the panel forward-fills gaps, so a
    # name whose last real print was days ago must not be treated as current
    _raw_recent = _recent_ok_mask(panel)
    tradeable = (np.isfinite(C[t]) & (C[t] >= 3)
                 & np.isfinite(mom_pct) & np.isfinite(rangepos) & np.isfinite(rvol)
                 & (mdv >= 2e6) & _raw_recent)
    return feats, tradeable


def forecast_all(min_n: int = 300, price_floor: float = 3.0,
                 mdv_floor: float = 2e6, regime: str | None = None,
                 only_tickers: list | None = None,
                 hot_only: int = 0, flow_lookback: int = SECTOR_FLOW_LOOKBACK,
                 flow_offset: int = 0,
                 only_sectors: list | None = None):
    """Odds-of-gain forecast for the ENTIRE tradeable universe in one
    vectorized sweep — no per-ticker Python calls, no shortlist. Mirrors
    outcome_forecast's analog math exactly (same tolerances, same widen
    ladder, same 300-case floor) but matches every stock against the
    library `F` in a tight numpy loop over pre-sorted momentum bins, so it
    scales to all ~5,700 names in a few seconds.

    When `regime` is set, the SAME sector playbook the Cascade scan uses is
    applied: the odds-of-gain ranking is nudged by that regime's sector tilt
    so a scenario's favored sectors surface and its out-of-favor sectors sink
    — keeping the scenario card's promise consistent with the results.
    Returns a DataFrame with OddsUp / Typical / PopOdds / Worst10 / Best10 /
    Cases per stock (plus a hidden RankScore when a regime is applied)."""
    panel, tickers, sectors, mdv, dts = load_dump_panel()
    F, R = _feature_panels()
    feats, tradeable = _now_features_all()
    if price_floor != 3.0 or mdv_floor != 2e6:
        C = panel["c"]
        _raw_recent = _recent_ok_mask(panel)
        tradeable = (np.isfinite(C[-1]) & (C[-1] >= price_floor)
                     & np.isfinite(feats[:, 0]) & np.isfinite(feats[:, 1])
                     & (mdv >= mdv_floor) & _raw_recent)
    if only_tickers:
        want = {str(t).strip().upper() for t in only_tickers}
        tradeable = tradeable & np.array([str(t) in want for t in tickers])
    if only_sectors:
        want_s = {str(s) for s in only_sectors}
        tradeable = tradeable & np.array([str(s) in want_s for s in sectors])
    elif hot_only:
        try:
            _hot = set(hot_sectors(int(hot_only), lookback=flow_lookback,
                                   offset=flow_offset))
            if _hot:
                tradeable = tradeable & np.array(
                    [str(s) in _hot for s in sectors])
        except Exception:
            pass
    idx = np.where(tradeable)[0]

    # sort the library by momentum percentile so each stock scans only the
    # slice within the widest momentum tolerance (0.10 * 2.4 = 0.24) instead
    # of all ~150k rows — turns an O(N*L) sweep into O(N*window)
    order = np.argsort(F[:, 0])
    Fs = F[order]; Rs = R[order]
    fmom = Fs[:, 0]
    px = panel["c"][-1]

    tol = np.array([0.10, 0.15, 0.50, 0.0])
    rows = []
    for j in idx:
        now = feats[j]
        has_rvol = np.isfinite(now[2])
        # mirror outcome_forecast EXACTLY: widen until >=250 matches; if none
        # of the three levels reaches 250, keep the LAST (widest) sample — the
        # binning only restricts WHICH library rows are candidates, never how
        # the match itself is computed. The momentum window at widen 2.4 spans
        # +/-0.24, which always contains the full |mom_pct diff|<=0.24 set the
        # original scans, so the two select identical rows.
        sel = None
        for widen in (1.0, 1.6, 2.4):
            mtol = tol[0] * widen
            a = np.searchsorted(fmom, now[0] - mtol, "left")
            b = np.searchsorted(fmom, now[0] + mtol, "right")
            win_R = Rs[a:b]; win_F = Fs[a:b]
            m = ((np.abs(win_F[:, 0] - now[0]) <= tol[0] * widen)
                 & (np.abs(win_F[:, 1] - now[1]) <= tol[1] * widen)
                 & (win_F[:, 3] == now[3]))
            if has_rvol:
                m &= (np.abs(np.minimum(win_F[:, 2], 3) - min(now[2], 3))
                  <= tol[2] * widen)
            sel = win_R[m]                       # always keep the current sample
            if m.sum() >= 250:                   # ...but stop once we have enough
                break
        if sel is None or len(sel) < min_n:
            continue
        f21 = sel[:, 1]
        rows.append((tickers[j], sectors[j], round(float(px[j]), 2),
                     round(float((f21 > 0).mean()) * 100, 0),
                     round(float(np.median(f21)) * 100, 1),
                     round(float((f21 >= 0.15).mean()) * 100, 0),
                     round(float(np.quantile(f21, 0.10)) * 100, 0),
                     round(float(np.quantile(f21, 0.90)) * 100, 0),
                     int(len(sel))))
    cols = ["Ticker", "Sector", "Price", "OddsUp", "Typical",
            "PopOdds", "Worst10", "Best10", "Cases"]
    df = pd.DataFrame(rows, columns=cols)
    if df.empty:
        return df
    if regime and regime in SECTOR_TILTS and SECTOR_TILTS[regime]:
        # nudge each stock's odds by sector × industry tilt. Named/forecast
        # override uses full confirm. Displayed OddsUp stays the analog number.
        tilts = SECTOR_TILTS.get(regime) or {}
        try:
            inds = dump_industries()
            _, tks, *_r = load_dump_panel()
            imap = {str(t): i for i, t in enumerate(tks)}
            ind_col = [inds[imap[t]] if t in imap else "" for t in df.Ticker.astype(str)]
        except Exception:
            ind_col = [""] * len(df)
        mult = lens_multipliers(regime, df.Sector.astype(str).tolist(),
                                ind_col, confirm=1.0)
        df["MacroFit"] = np.round(mult, 2)
        df["RankScore"] = (df.OddsUp * df["MacroFit"]).round(2)
        df = df.sort_values(["RankScore", "Typical"], ascending=False)

        # Spread the head across sectors. Sorting on RankScore alone hands the
        # entire top of the book to whichever sector has the biggest multiplier
        # (Debasement -> 20/20 Basic Materials), which is one concentrated bet
        # wearing a diversified label. Interleave instead: rotate through the
        # sectors best-first, giving favoured sectors extra picks per rotation
        # in proportion to their tilt, so ANY prefix of the list is diversified.
        by_sec, order_secs = {}, []
        for s, grp in df.groupby("Sector", sort=False):
            by_sec[s] = grp.index.tolist()
        order_secs = sorted(by_sec, key=lambda s: -df.loc[by_sec[s][0], "RankScore"])
        picks, guard = [], 0
        while any(by_sec.values()) and guard < 10000:
            guard += 1
            for s in order_secs:
                if not by_sec[s]:
                    continue
                # favoured sectors take 2 slots per rotation, others 1
                n = 2 if tilts.get(s, 1.0) >= 1.15 else 1
                for _ in range(n):
                    if by_sec[s]:
                        picks.append(by_sec[s].pop(0))
        df = df.loc[picks]
        return df.reset_index(drop=True)
    return df.sort_values(["OddsUp", "Typical"], ascending=False).reset_index(drop=True)


# ═════════ LIVE UPDATE — refresh a result list against the market now ═════════
def _yahoo_symbol(t: str) -> str:
    t = str(t or "").strip().upper()
    if not t:
        return t
    if t.startswith("^"):
        return t
    # Share-class dots only (BRK.B → BRK-B). Leave CL=F, DX=F, DX-Y.NYB, JPY=X.
    if "." in t and "=" not in t:
        left, _, right = t.partition(".")
        if len(right) == 1 and right.isalpha() and left.replace("-", "").isalnum():
            return f"{left}-{right}"
    return t


def _yahoo_cooling() -> bool:
    try:
        from mw_yf import cooling
        return bool(cooling())
    except Exception:
        return False


def _yf_call(fn, *args, **kwargs):
    """Yahoo I/O on the dedicated thread. Does not retry after a rate limit."""
    try:
        from mw_yf import yf_call as _run, cooling as _cool
    except Exception:
        _run, _cool = None, lambda: False
    if _cool():
        raise RuntimeError("YFRateLimitError: cooling off")
    if _run is not None:
        return _run(fn, *args, **kwargs)
    return fn(*args, **kwargs)


def _yahoo_from_frame(data, requested: list) -> dict:
    """Pull last Close from a yf.download frame, mapping Yahoo symbols back."""
    out = {}
    if data is None or getattr(data, "empty", True):
        return out
    rev = {_yahoo_symbol(t): t for t in requested}
    for t in requested:
        ys = _yahoo_symbol(t)
        try:
            if isinstance(data.columns, pd.MultiIndex):
                levels0 = list(data.columns.get_level_values(0))
                if ys in levels0 or t in levels0:
                    key = ys if ys in levels0 else t
                    s = data[key]["Close"].dropna()
                elif "Close" in levels0:
                    close = data["Close"]
                    if isinstance(close, pd.DataFrame):
                        col = ys if ys in close.columns else (
                            t if t in close.columns else None)
                        if col is None:
                            continue
                        s = close[col].dropna()
                    else:
                        s = close.dropna()
                else:
                    continue
            else:
                s = data["Close"].dropna()
            if len(s):
                p = _positive_px(s.iloc[-1])
                if np.isfinite(p):
                    out[rev.get(ys, t)] = p
        except Exception:
            continue
    return out


def yahoo_prices(tickers: list) -> dict:
    """Last print from Yahoo: 1-minute bars first (session last), then daily
    close, then per-ticker fast_info. Used as the Alpaca gap-filler."""
    os.environ.setdefault("YF_DISABLE_CURL_CFFI", "1")
    out = {}
    tickers = [str(t).strip().upper() for t in (tickers or []) if str(t).strip()]
    if not tickers or _yahoo_cooling():
        return out
    try:
        import yfinance as yf
    except Exception:
        return out

    ysyms = list(dict.fromkeys(_yahoo_symbol(t) for t in tickers))

    def _dl(period, interval):
        return _yf_call(
            lambda: yf.download(
                ysyms if len(ysyms) > 1 else ysyms[0],
                period=period, interval=interval, progress=False,
                group_by="ticker", threads=False, auto_adjust=False))

    try:
        out.update(_yahoo_from_frame(_dl("1d", "1m"), tickers))
    except Exception as e:
        _log_exc("yahoo_prices.1m", e)
    missing = [t for t in tickers if t not in out]
    if missing:
        try:
            ysyms = list(dict.fromkeys(_yahoo_symbol(t) for t in missing))
            out.update(_yahoo_from_frame(_dl("5d", "1d"), missing))
        except Exception as e:
            _log_exc("yahoo_prices.1d", e)
    missing = [t for t in tickers if t not in out]
    # Per-ticker fast_info: always for futures/indices (batch download often
    # drops CL=F, DX=F, ^TNX). Cap equity leftovers so a 200-name gap fill
    # does not serialize hundreds of HTTP calls.
    special = [t for t in missing if any(ch in str(t) for ch in "^=")]
    rest = [t for t in missing if t not in special]
    ones = special + (rest if len(rest) <= 4 else [])
    for t in ones:
        ys = _yahoo_symbol(t)
        try:
            def _one(sym=ys):
                tk = yf.Ticker(sym)
                p = None
                try:
                    fi = tk.fast_info
                    if isinstance(fi, dict):
                        p = (fi.get("lastPrice") or fi.get("last_price")
                             or fi.get("regularMarketPrice") or fi.get("last_close"))
                    else:
                        p = (getattr(fi, "last_price", None)
                             or getattr(fi, "lastPrice", None)
                             or getattr(fi, "regular_market_price", None))
                except Exception:
                    p = None
                if not p:
                    info = tk.info or {}
                    p = (info.get("currentPrice") or info.get("regularMarketPrice")
                         or info.get("regularMarketPreviousClose"))
                return p
            p = _positive_px(_yf_call(_one))
            if np.isfinite(p):
                out[t] = p
        except Exception:
            continue
    return out


def live_quotes(tickers: list, use_dump: bool = True) -> tuple:
    """Alpaca snapshot → Yahoo quote → nightly dump last close.

    Returns (prices, sources) where sources[tk] is 'Alpaca', 'Yahoo', or 'Dump'.
    """
    tickers = [str(t).strip().upper() for t in (tickers or []) if str(t).strip()]
    live, source = {}, {}
    if not tickers:
        return live, source
    try:
        for k, v in alpaca_prices(tickers).items():
            p = _positive_px(v)
            if np.isfinite(p):
                live[str(k).strip().upper()] = p
                source[str(k).strip().upper()] = "Alpaca"
    except Exception as e:
        _log_exc("live_quotes.alpaca", e)
    missing = [t for t in tickers if t not in live]
    if missing:
        try:
            for k, v in yahoo_prices(missing).items():
                p = _positive_px(v)
                if np.isfinite(p):
                    live[str(k).strip().upper()] = p
                    source[str(k).strip().upper()] = "Yahoo"
        except Exception as e:
            _log_exc("live_quotes.yahoo", e)
    if use_dump:
        missing = [t for t in tickers if t not in live]
        if missing:
            try:
                for k, v in dump_last_closes(missing).items():
                    p = _positive_px(v)
                    if np.isfinite(p):
                        live[str(k).strip().upper()] = p
                        source[str(k).strip().upper()] = "Dump"
            except Exception as e:
                _log_exc("live_quotes.dump", e)
    return live, source


def _as_pct_quote(v):
    """Normalize a yield-like print (4.12, 41.2, or 412 bp) to percent."""
    try:
        x = float(v)
    except Exception:
        return None
    if not np.isfinite(x):
        return None
    if 20 < x < 150:
        x /= 10.0
    elif 150 < x < 2000:
        x /= 100.0
    return x if 0.15 <= x <= 15 else None


def _as_oil_quote(v):
    try:
        x = float(v)
    except Exception:
        return None
    return x if np.isfinite(x) and 15 <= x <= 250 else None


def _as_dxy_quote(v):
    try:
        x = float(v)
    except Exception:
        return None
    return x if np.isfinite(x) and 70 <= x <= 140 else None


def _as_jpy_quote(v):
    try:
        x = float(v)
    except Exception:
        return None
    return x if np.isfinite(x) and 80 <= x <= 220 else None


def _fred_last_print(sid: str):
    try:
        s = _fred(sid)
        if s is None or getattr(s, "empty", True):
            return None
        v = float(s.dropna().iloc[-1])
        return v if np.isfinite(v) else None
    except Exception as e:
        _log_exc(f"macro_live_prints.fred.{sid}", e)
        return None


def _cpi_yoy_print():
    try:
        s = _fred("CPIAUCSL").dropna()
        if len(s) < 13:
            return None
        last, ago = float(s.iloc[-1]), float(s.iloc[-13])
        if ago <= 0:
            return None
        yoy = (last / ago - 1.0) * 100.0
        return yoy if 0 <= yoy <= 20 else None
    except Exception as e:
        _log_exc("macro_live_prints.cpi", e)
        return None


def macro_live_prints() -> dict:
    """Live WTI, Fed funds, 10Y, 2Y, DXY, USDJPY, CPI for the Macro Simulator.

    Runs on the server (no browser CORS). Fed funds is FRED DFF, not the
    T-bill. Oil is CL=F then FRED DCOILWTICO. DXY is DX=F (ICE futures).
    """
    src, disp = {}, {}
    y = {}
    try:
        y = yahoo_prices(["CL=F", "^TNX", "DX-Y.NYB", "JPY=X", "^IRX"]) or {}
    except Exception as e:
        _log_exc("macro_live_prints.yahoo", e)

    oil = _as_oil_quote(y.get("CL=F"))
    if oil is not None:
        src["oil"] = "Yahoo CL=F"
    else:
        oil = _as_oil_quote(_fred_last_print("DCOILWTICO"))
        if oil is not None:
            src["oil"] = "FRED DCOILWTICO"
    if oil is not None:
        disp["oil"] = oil

    fed = _as_pct_quote(_fred_last_print("DFF"))
    if fed is not None:
        src["fed"] = "FRED DFF"
    else:
        fed = _as_pct_quote(y.get("^IRX"))
        if fed is not None:
            src["fed"] = "Yahoo ^IRX"
    if fed is not None:
        disp["fed"] = fed

    ten = _as_pct_quote(y.get("^TNX"))
    if ten is not None:
        src["yield"] = "Yahoo ^TNX"
    else:
        ten = _as_pct_quote(_fred_last_print("DGS10"))
        if ten is not None:
            src["yield"] = "FRED DGS10"
    if ten is not None:
        disp["yield"] = ten

    two = _as_pct_quote(_fred_last_print("DGS2"))
    if two is not None:
        src["y2"] = "FRED DGS2"
        disp["y2"] = two

    dxy = _as_dxy_quote(y.get("DX-Y.NYB")) or _as_dxy_quote(y.get("DX=F"))
    if dxy is not None:
        src["dxy"] = "Yahoo DX-Y.NYB" if y.get("DX-Y.NYB") is not None else "Yahoo DX=F"
        disp["dxy"] = dxy

    jpy = _as_jpy_quote(y.get("JPY=X"))
    if jpy is not None:
        src["usdjpy"] = "Yahoo JPY=X"
        disp["usdjpy"] = jpy

    cpi = _cpi_yoy_print()
    if cpi is not None:
        src["cpi"] = "FRED CPIAUCSL"
        disp["cpi"] = cpi

    scales = {"oil": 1, "fed": 100, "yield": 100, "y2": 100, "dxy": 10, "usdjpy": 10, "cpi": 10}
    slider = {k: int(round(float(disp[k]) * sc))
              for k, sc in scales.items() if k in disp}
    return dict(
        display={k: round(float(v), 4) for k, v in disp.items()},
        slider=slider,
        src=src,
    )


def live_prices(tickers: list, use_dump: bool = True) -> dict:
    """ticker → last price. Same chain as live_quotes, prices only."""
    px, _src = live_quotes(tickers, use_dump=use_dump)
    return px


def live_update(df: pd.DataFrame, price_col: str = "Price") -> tuple:
    """Refresh ANY Top-20 result frame against live market data.

    Chain: Alpaca batch snapshots first, then Yahoo for whatever's missing —
    the same priority the Stock Lookup analyzer uses. Recomputes the columns
    that actually move intraday (price, and the % change since the scan's
    close) and reports where each price came from.

    Returns (updated_df, meta) where meta has counts per source.
    """
    if df is None or df.empty or "Ticker" not in df.columns:
        return df, dict(alpaca=0, yahoo=0, missing=0, total=0)
    tickers = [str(t).strip().upper() for t in df["Ticker"].tolist()]
    live, source = live_quotes(tickers, use_dump=False)
    n_alpaca = sum(1 for t in tickers if source.get(t) == "Alpaca")
    n_yahoo = sum(1 for t in tickers if source.get(t) == "Yahoo")

    out = df.copy()
    prev = pd.to_numeric(out[price_col], errors="coerce") if price_col in out else None
    new_px = np.array([live.get(t, np.nan) for t in tickers], dtype=float)
    out["Live"] = np.round(new_px, 2)
    if prev is not None:
        with np.errstate(invalid="ignore", divide="ignore"):
            out["Chg%"] = np.round((new_px / prev.values - 1.0) * 100, 2)
    out["Src"] = [source.get(t, "—") for t in tickers]
    meta = dict(alpaca=n_alpaca, yahoo=n_yahoo,
                missing=len(tickers) - len(live), total=len(tickers),
                stamp=pd.Timestamp.now(tz="US/Eastern").strftime("%b %d %I:%M %p ET"))
    return out, meta


# ═════════ 🧭 MACRO ADVISOR — evidence-weighted scenario recommendation ═════════
MACRO_NEWS_PROXIES = ["SPY", "USO", "GLD", "UUP", "TLT", "XLE", "XLK", "HYG"]

# headline buckets → which regime they argue for
MACRO_NEWS_BUCKETS = {
    "stag": (["inflation", "cpi", "ppi", "price pressure", "oil surge", "opec",
              "supply shock", "wage growth", "sticky inflation", "energy crisis",
              "tariff", "commodity rally"], "inflation/supply pressure in the news"),
    "bear": (["selloff", "crash", "plunge", "recession", "credit event",
              "default", "bank failure", "contagion", "war", "escalation",
              "risk-off", "slump", "layoffs", "bankruptcy"],
             "risk-off / stress language in the news"),
    "qe":   (["rate cut", "easing", "dovish", "stimulus", "quantitative easing",
              "liquidity injection", "balance sheet expansion", "pivot"],
             "easing / liquidity language in the news"),
    "bull": (["rally", "record high", "soft landing", "beat estimates",
              "strong earnings", "melt-up", "risk-on", "optimism", "goldilocks"],
             "risk-on / growth language in the news"),
    "strong": (["dollar strength", "strong dollar", "dxy", "hawkish",
                "rate hike", "tightening", "yields surge"],
               "strong-dollar / hawkish language in the news"),
    "repress": (["money printing", "debt monetization", "debasement",
                 "treasury buyback", "debt buyback", "liquidity support",
                 "yield curve control", "financial repression", "balance sheet",
                 "gold record", "gold all-time high", "devaluation",
                 "printing press", "monetize the debt"],
                "debt-monetisation / debasement language in the news"),
}


def macro_news_scan(max_articles: int = 10) -> dict:
    """Keyword-scan headlines on macro proxies. Returns {regime: (hits, note)}."""
    os.environ.setdefault("YF_DISABLE_CURL_CFFI", "1")
    out, blob = {}, ""
    if _yahoo_cooling():
        return out
    try:
        import yfinance as yf
    except Exception:
        return out
    seen = 0
    for tk in MACRO_NEWS_PROXIES:
        if _yahoo_cooling():
            break
        try:
            arts = _yf_call(lambda s=tk: yf.Ticker(s).news) or []
        except Exception:
            continue
        for a in arts[:max_articles]:
            c = a.get("content") or a
            blob += " " + str(c.get("title", "")) + " " + str(c.get("summary", ""))
            seen += 1
    if not seen:
        return out
    blob = blob.lower()
    for reg, (words, note) in MACRO_NEWS_BUCKETS.items():
        hits = sum(blob.count(w) for w in words)
        if hits:
            out[reg] = (hits, note)
    out["_articles"] = seen
    return out


def macro_advisor(node_closes: pd.DataFrame, pressure: dict | None = None,
                  include_news: bool = True) -> dict:
    """Weigh EVERY macro signal the app produces and recommend a scenario.

    Sources: the pressure gauge (Fed liquidity, credit spreads, stablecoins),
    node impulses (oil/dollar/gold/VIX/rates), the ratio sentinels
    (risk appetite, credit, breadth, growth-vs-fear), the yen-carry monitor,
    and a keyword scan of macro headlines.

    Every piece of evidence votes for one regime with a weight; the winner is
    recommended and the full ballot is returned so the call is auditable rather
    than a black box.
    """
    scores = {k: 0.0 for k in REGIME_LABELS}
    evidence = []

    def vote(regime, weight, signal, reading):
        if regime in scores:
            scores[regime] += weight
        evidence.append(dict(signal=signal, reading=reading,
                             regime=regime, weight=weight))

    imp = impulses(node_closes).iloc[-1] if node_closes is not None else pd.Series(dtype=float)

    def z(sym):
        v = imp.get(sym, np.nan)
        return float(v) if np.isfinite(v) else np.nan

    def r63(sym):
        if node_closes is None or sym not in node_closes.columns:
            return np.nan
        s = node_closes[sym].dropna()
        return float(s.iloc[-1] / s.iloc[-64] - 1) if len(s) > 64 else np.nan

    # ── 1. liquidity / pressure gauge ────────────────────────────────
    gauge = None
    if pressure and pressure.get("gauge") is not None:
        gauge = pressure["gauge"]
        if gauge >= 2:
            vote("qe", 3.0, "Pressure gauge", f"+{gauge} — liquidity expanding")
        elif gauge <= -2:
            vote("bear", 2.5, "Pressure gauge", f"{gauge} — liquidity draining")
        elif gauge >= 1:
            vote("qe", 1.0, "Pressure gauge", f"+{gauge} — mildly supportive")
        elif gauge <= -1:
            vote("bear", 1.0, "Pressure gauge", f"{gauge} — mildly tight")
        comp = (pressure or {}).get("components", {})
        hy = comp.get("HY Δ 21d (bp)")
        if hy is not None:
            if hy > 25:
                vote("bear", 2.0, "HY credit spread", f"+{hy:.0f}bp/21d — credit stress building")
            elif hy < -25:
                vote("bull", 1.5, "HY credit spread", f"{hy:.0f}bp/21d — credit healing")

    # ── 2. commodities / inflation ───────────────────────────────────
    oil = r63("USO")
    if np.isfinite(oil):
        if oil > 0.15:
            vote("stag", 3.0, "Oil (USO)", f"{oil:+.0%} over 63d — cost-push pressure")
        elif oil < -0.05:
            vote("bull", 1.5, "Oil (USO)", f"{oil:+.0%} over 63d — input costs easing")
    gold = r63("GLD")
    if np.isfinite(gold) and gold > 0.10:
        vote("repress", 2.5, "Gold (GLD)", f"{gold:+.0%} over 63d — debasement bid")
        vote("stag", 1.0, "Gold (GLD)", f"{gold:+.0%} over 63d — haven/inflation bid")
    if (gauge is not None and gauge >= 1 and np.isfinite(gold) and gold >= 0.08
            and np.isfinite(uup := r63("UUP")) and uup <= 0.02):
        vote("repress", 3.0, "Liquidity + gold + soft dollar",
             "expanding liquidity with gold leading — printing without a strong dollar")

    # ── 3. dollar ────────────────────────────────────────────────────
    uup = r63("UUP")
    if np.isfinite(uup):
        if uup > 0.04:
            vote("strong", 3.0, "US Dollar (UUP)", f"{uup:+.0%} over 63d — squeezing global earners")
        elif uup < -0.03:
            vote("qe", 1.5, "US Dollar (UUP)", f"{uup:+.0%} over 63d — weak dollar, liquidity friendly")

    # ── 4. volatility / shock ────────────────────────────────────────
    vix = z("^VIX")
    if np.isfinite(vix):
        if vix >= 1.25:
            vote("bear", 3.5, "VIX impulse", f"z {vix:+.1f} — volatility shock firing")
        elif vix <= -0.5:
            vote("bull", 1.5, "VIX impulse", f"z {vix:+.1f} — fear draining")

    # ── 5. ratio sentinels: the relationships that lead ──────────────
    try:
        rs = ratio_sentinel_impulses(node_closes)
    except Exception:
        rs = pd.DataFrame()
    if not rs.empty:
        m = {r["pair"]: r for _, r in rs.iterrows()}
        def trend(pair):
            r = m.get(pair)
            return float(r["trend63"]) if r is not None and np.isfinite(r.get("trend63", np.nan)) else np.nan
        t = trend("XLY/XLP")
        if np.isfinite(t):
            if t > 0.03:
                vote("bull", 2.0, "Discretionary vs Staples", f"{t:+.1%}/63d — consumer risk appetite on")
            elif t < -0.03:
                vote("bear", 2.0, "Discretionary vs Staples", f"{t:+.1%}/63d — defensive rotation")
        t = trend("HYG/IEF")
        if np.isfinite(t):
            if t > 0.02:
                vote("bull", 1.5, "Junk vs Treasuries", f"{t:+.1%}/63d — credit appetite healthy")
            elif t < -0.02:
                vote("bear", 2.5, "Junk vs Treasuries", f"{t:+.1%}/63d — credit turning away")
        t = trend("CPER/GLD")
        if np.isfinite(t):
            if t > 0.03:
                vote("bull", 1.5, "Copper vs Gold", f"{t:+.1%}/63d — growth over fear")
            elif t < -0.03:
                vote("stag", 1.5, "Copper vs Gold", f"{t:+.1%}/63d — fear over growth")
        t = trend("RSP/SPY")
        if np.isfinite(t) and t < -0.03:
            vote("bear", 1.0, "Equal vs Cap Weight", f"{t:+.1%}/63d — narrow, fragile rally")
        t = trend("EEM/SPY")
        if np.isfinite(t) and t < -0.03:
            vote("strong", 1.5, "EM vs US", f"{t:+.1%}/63d — dollar pulling money home")
        t = trend("SMH/SPY")
        if np.isfinite(t):
            if t > 0.03:
                vote("bull", 1.5, "Semis vs Market", f"{t:+.1%}/63d — cycle leader leading")
            elif t < -0.05:
                vote("bear", 1.5, "Semis vs Market", f"{t:+.1%}/63d — cycle leader rolling over")

    # ── 6. yen carry ─────────────────────────────────────────────────
    try:
        cm = yen_carry_monitor(node_closes)
    except Exception:
        cm = {}
    if cm.get("level") == "unwind":
        vote("bear", 4.0, "Yen carry", cm["label"])
    elif cm.get("level") == "stirring":
        vote("bear", 1.0, "Yen carry", "yen stirring — funding leg tightening")
    elif cm.get("level") == "carry_on":
        vote("qe", 1.0, "Yen carry", "yen weakening — fresh carry funding risk assets")

    # ── 7. rates ─────────────────────────────────────────────────────
    tlt = r63("TLT")
    if np.isfinite(tlt):
        if tlt < -0.05:
            vote("stag", 1.5, "Long bonds (TLT)", f"{tlt:+.0%}/63d — yields up, duration punished")
            vote("strong", 0.5, "Long bonds (TLT)", f"{tlt:+.0%}/63d")
        elif tlt > 0.05:
            vote("qe", 1.0, "Long bonds (TLT)", f"{tlt:+.0%}/63d — yields falling")

    # ── the bond master switch: only the tested leg votes ────────────
    try:
        _bond = bond_master_switch(node_closes)
    except Exception:
        _bond = {}
    if _bond.get("score") is not None:
        _hz = _bond["score"]
        if _hz <= -1.5:
            vote("bear", 3.0, "Credit spreads (HY)",
                 f"z {_hz:+.1f} — widening sharply (rank IC {BOND_SPREAD_IC:+.2f} vs SPY 21d)")
        elif _hz <= -0.75:
            vote("bear", 1.5, "Credit spreads (HY)", f"z {_hz:+.1f} — drifting wider")
        elif _hz >= 1.0:
            vote("bull", 1.5, "Credit spreads (HY)", f"z {_hz:+.1f} — tightening, risk appetite healthy")

    # ── 7b. Nov 2026 valuation / financing / a crack the dump cannot see ─
    _ai_hit, _cape_v, _ai_why = _aicap_stress(node_closes)
    if _ai_hit:
        vote("aicap", 2.5, "AI power & credit", _ai_why)
    elif _cape_v is not None and _cape_v >= 35:
        vote("aicap", 0.5, "Shiller CAPE",
             f"{_cape_v:.1f}× — stretched, tape not confirming")
    _feed = load_manual_feed()
    try:
        _crack = float(_feed.get("crack_spread"))
    except (TypeError, ValueError):
        _crack = float("nan")
    if np.isfinite(_crack) and _crack >= 30:
        vote("diesel", 3.0, "Your diesel crack",
             f"${_crack:.1f}/bbl — product tight even if crude is not")

    # ── 8. news ──────────────────────────────────────────────────────
    news = macro_news_scan() if include_news else {}
    n_articles = news.pop("_articles", 0) if news else 0
    for reg, (hits, note) in (news or {}).items():
        w = min(2.0, 0.4 * hits)          # capped: headlines confirm, never decide
        vote(reg, w, "Headlines", f"{hits} hits — {note}")

    # ── verdict ──────────────────────────────────────────────────────
    total = sum(scores.values())
    if total <= 0:
        best, margin, conf = "base", 0.0, "low"
    else:
        ranked = sorted(scores.items(), key=lambda kv: -kv[1])
        best = ranked[0][0]
        runner = ranked[1][1] if len(ranked) > 1 else 0.0
        margin = ranked[0][1] - runner
        share = ranked[0][1] / total
        if margin >= 4 and share >= 0.40:
            conf = "high"
        elif margin >= 2:
            conf = "medium"
        else:
            conf = "low"
        if ranked[0][1] < 3:              # nothing is really firing
            best, conf = "base", "low"
    evidence.sort(key=lambda e: -e["weight"])
    return dict(recommended=best, label=REGIME_LABELS[best], confidence=conf,
                scores=scores, evidence=evidence, margin=round(margin, 1),
                n_articles=n_articles, gauge=gauge,
                detected=macro_regime(node_closes, gauge).get("regime"),
                stamp=pd.Timestamp.now(tz="US/Eastern").strftime("%b %d %I:%M %p ET"))


def macro_only_scan(regime: str, top: int = 20, strict: bool = True,
                    only_sectors: list | None = None) -> tuple:
    """🎯 Macro-only: rank purely on SCENARIO FIT and business quality — no
    cascade flow, no technicals, no analog odds.

    Answers "if this macro world is the one we're in, which quality companies
    are positioned for it?" Score = the regime's sector multiplier x a quality
    composite, with the same unknown-is-not-average rule used everywhere else
    (a missing fundamental ranks at the bottom, never in the middle).
    Diversified across the regime's LEADING sectors so one favoured sector
    can't take the whole book.
    """
    panel, tickers, sectors, mdv, dts = load_dump_panel()
    funds = dump_fundamentals_all()
    C = panel["c"]
    N = C.shape[1]
    px = C[-1]
    _raw_recent = _recent_ok_mask(panel)
    tradeable = np.isfinite(px) & (px >= 3.0) & (mdv >= 2e6) & _raw_recent

    roic = funds["ROIC"]; pio = funds["Piotroski"]; oe = funds["OE_Yield"]
    pe = funds["P/E"]; rg = funds["RevenueGrowth"]; eg = funds["EarningsGrowth"]
    rt = funds["ROIC_Trend"]
    if strict:
        qual_ok = (np.isfinite(roic) & (roic > 0) & np.isfinite(pio) & (pio >= 4)
                   & np.isfinite(pe) & (pe > 0) & (pe <= 60))
    else:
        qual_ok = np.isfinite(pio) & (pio >= 3)
    eligible = tradeable & qual_ok
    if only_sectors:
        want = {str(s) for s in only_sectors}
        eligible = eligible & np.array([str(s) in want for s in sectors])

    def _pct(a):
        s = pd.Series(np.where(eligible & np.isfinite(a), a, np.nan))
        return np.nan_to_num(s.rank(pct=True).values, nan=0.0)

    quality = (0.35 * _pct(roic) + 0.25 * _pct(oe)
               + 0.20 * np.nan_to_num(np.clip(pio / 9.0, 0, 1), nan=0.0)
               + 0.10 * _pct(rt) + 0.05 * _pct(rg) + 0.05 * _pct(eg))

    tilts = SECTOR_TILTS.get(regime, {})
    sec_arr = np.array(sectors)
    try:
        industries = dump_industries()
        if len(industries) != len(sec_arr):
            industries = np.array([""] * len(sec_arr), dtype="U64")
    except Exception:
        industries = np.array([""] * len(sec_arr), dtype="U64")
    mult = (lens_multipliers(regime, sec_arr, industries, confirm=1.0)
            if tilts else np.ones(len(sec_arr), dtype=float))
    score = np.where(eligible, quality * 100 * mult, -np.inf)

    # diversify across the regime's leading sectors, capped like mega_scan
    leads = {s: t for s, t in tilts.items() if t >= 1.0}
    cap = max(2, int(np.ceil(top * 0.35)))
    chosen, picked = [], np.zeros(N, dtype=bool)
    if leads:
        wsum = sum(leads.values())
        for s in sorted(leads, key=lambda x: -leads[x]):
            q = min(max(int(round(top * (leads[s] / wsum))), 1), cap)
            ix = np.where((sec_arr == s) & np.isfinite(score))[0]
            if not len(ix):
                continue
            ix = ix[np.argsort(-score[ix])][:q]
            chosen.extend(ix.tolist()); picked[ix] = True
            if len(chosen) >= top:
                break
    if len(chosen) < top:
        from collections import Counter
        cnt = Counter(sec_arr[chosen].tolist())
        for gi in np.argsort(-np.where(picked, -np.inf, score)):
            if len(chosen) >= top:
                break
            if picked[gi] or not np.isfinite(score[gi]):
                continue
            if cnt[sec_arr[gi]] >= cap:
                continue
            chosen.append(int(gi)); picked[gi] = True
            cnt[sec_arr[gi]] += 1
    chosen = chosen[:top]
    order = (np.array(chosen)[np.argsort(-score[chosen])] if chosen
             else np.array([], dtype=int))

    have = (np.isfinite(roic).astype(int) + np.isfinite(oe).astype(int)
            + np.isfinite(pio).astype(int) + np.isfinite(rt).astype(int)
            + np.isfinite(rg).astype(int) + np.isfinite(eg).astype(int))
    df = pd.DataFrame({
        "Ticker": tickers[order], "Sector": sec_arr[order],
        "Price": np.round(px[order], 2),
        "Fit": np.round(score[order], 1),
        "MacroFit": np.round(mult[order], 2),
        "Quality": np.round(quality[order] * 100, 0),
        "ROIC": roic[order], "OE Yield": oe[order],
        "Piotroski": pio[order], "P/E": np.round(pe[order], 1),
        "RevGrowth": rg[order],
        "Data": [f"{h}/6" for h in have[order]],
    }).reset_index(drop=True)
    meta = dict(regime=regime, label=REGIME_LABELS.get(regime, regime),
                eligible=int(eligible.sum()), n_sectors=int(df.Sector.nunique())
                if not df.empty else 0)
    return df, meta


SIM_TO_REGIME = {
    "base": "base", "bull": "bull", "bear": "bear", "qe": "qe",
    "stag": "stag", "strong": "strong", "carry": "carry",
    "inflate": "repress", "debase": "repress", "diesel": "diesel", "live": None,
}


def _pyf(v, nd=2):
    try:
        x = float(v)
        if not np.isfinite(x):
            return None
        return round(x, nd)
    except Exception:
        return None


def _macro_scan_rows(df) -> list:
    rows = []
    if df is None or getattr(df, "empty", True):
        return rows
    for r in df.to_dict("records"):
        roic, rg = r.get("ROIC"), r.get("RevGrowth")
        rows.append({
            "t": str(r.get("Ticker", "")).strip().upper(),
            "n": str(r.get("Ticker", "")).strip().upper(),
            "sec": str(r.get("Sector") or "—"),
            "price": _pyf(r.get("Price")),
            "fit": _pyf(r.get("Fit"), 1),
            "macrofit": _pyf(r.get("MacroFit"), 2),
            "quality": _pyf(r.get("Quality"), 0),
            "roic": (f"{float(roic) * 100:.1f}%"
                     if roic is not None and np.isfinite(float(roic)) else None),
            "piotr": _pyf(r.get("Piotroski"), 0),
            "pe": _pyf(r.get("P/E"), 1),
            "revy": (f"{float(rg) * 100:+.0f}%"
                     if rg is not None and np.isfinite(float(rg)) else None),
            "src": "dump",
        })
    return rows


def _macro_outcome(macrofit, fit) -> tuple:
    mf = float(macrofit) if macrofit is not None else 1.0
    ft = float(fit) if fit is not None else 0.0
    if mf >= 1.12 and ft >= 50:
        return ("Favored",
                "This sector historically leads here — quality plus a scenario tailwind.")
    if mf >= 1.04:
        return ("Supported",
                "Mild scenario tailwind. Quality still matters more than the tilt.")
    if mf <= 0.90:
        return ("Headwind",
                "This sector typically lags in this regime — size smaller or hedge.")
    return ("Neutral",
            "No strong scenario edge. Outcome depends on the name, not the weather.")


def macro_score_tickers(regime: str, tickers: list) -> list:
    """Score specific tickers with the same quality × sector-tilt math as
    macro_only_scan. Includes names that miss the quality gate so a watchlist
    always gets an outcome, not a silent drop."""
    want = [str(t).strip().upper() for t in (tickers or []) if str(t).strip()]
    if not want:
        return []
    regime = SIM_TO_REGIME.get(regime, regime) or "base"
    if regime in ("inflate", "debase"):
        regime = "repress"
    try:
        panel, tks, sectors, mdv, dts = load_dump_panel()
        funds = dump_fundamentals_all()
    except Exception as e:
        _log_exc("macro_score_tickers.dump", e)
        return [{"t": t, "sec": "—", "outcome": "Unknown",
                 "why": "Nightly dump not loaded."} for t in want]

    C = panel["c"]
    px = C[-1]
    imap = {str(t).strip().upper(): i for i, t in enumerate(tks)}
    sec_arr = np.array(sectors)
    roic = funds["ROIC"]; pio = funds["Piotroski"]; oe = funds["OE_Yield"]
    pe = funds["P/E"]; rg = funds["RevenueGrowth"]; eg = funds["EarningsGrowth"]
    rt = funds["ROIC_Trend"]
    tradeable = np.isfinite(px) & (px >= 3.0) & (mdv >= 2e6)
    eligible = tradeable & np.isfinite(pio)

    def _pct(a):
        s = pd.Series(np.where(eligible & np.isfinite(a), a, np.nan))
        return np.nan_to_num(s.rank(pct=True).values, nan=0.0)

    quality = (0.35 * _pct(roic) + 0.25 * _pct(oe)
               + 0.20 * np.nan_to_num(np.clip(pio / 9.0, 0, 1), nan=0.0)
               + 0.10 * _pct(rt) + 0.05 * _pct(rg) + 0.05 * _pct(eg))
    tilts = SECTOR_TILTS.get(regime, {}) or {}
    try:
        industries = dump_industries()
        if len(industries) != len(sec_arr):
            industries = np.array([""] * len(sec_arr), dtype="U64")
    except Exception:
        industries = np.array([""] * len(sec_arr), dtype="U64")
    rows = []
    for t in want:
        j = imap.get(t)
        if j is None:
            rows.append(dict(t=t, n=t, sec="—", price=None, fit=None,
                             macrofit=None, quality=None, outcome="Not in dump",
                             why="This ticker is not in the nightly 5,700-name dump.",
                             src="watchlist"))
            continue
        sec = str(sec_arr[j])
        ind = str(industries[j]) if j < len(industries) else ""
        mult = float(lens_multipliers(regime, [sec], [ind], confirm=1.0)[0]) if tilts else 1.0
        q = float(quality[j]) * 100.0
        fit = q * mult
        label, why = _macro_outcome(mult, fit)
        ro = roic[j]; rgs = rg[j]
        rows.append(dict(
            t=t, n=t, sec=sec, price=_pyf(px[j]),
            fit=_pyf(fit, 1), macrofit=_pyf(mult, 2), quality=_pyf(q, 0),
            roic=(f"{float(ro) * 100:.1f}%" if np.isfinite(ro) else None),
            piotr=_pyf(pio[j], 0), pe=_pyf(pe[j], 1),
            revy=(f"{float(rgs) * 100:+.0f}%" if np.isfinite(rgs) else None),
            outcome=label, why=why, src="watchlist",
        ))
    return rows


def macro_sim_bundle(watchlist=None, live_regime: str | None = None,
                     top: int = 20) -> dict:
    """JSON payload the Macro Simulator HTML consumes: dump Top 20 per
    scenario plus the user's watchlist scored the same way."""
    live_regime = (live_regime or "base").strip().lower()
    if live_regime not in SECTOR_TILTS:
        live_regime = "base"
    wl_tickers = []
    wl_meta = {}
    for w in (watchlist or []):
        if isinstance(w, dict):
            t = str(w.get("ticker") or "").strip().upper()
            if t:
                wl_tickers.append(t)
                wl_meta[t] = dict(source=watchlist_source_label(w.get("source"), w.get("note")),
                                  added=str(w.get("added") or ""),
                                  price_at_add=_pyf(w.get("price_at_add")))
        else:
            t = str(w).strip().upper()
            if t:
                wl_tickers.append(t)
    wl_tickers = list(dict.fromkeys(wl_tickers))

    scans, watch, cross = {}, {}, {}
    regimes = ["base", "bull", "bear", "qe", "stag", "strong", "carry",
               "repress", "diesel", "aicap", "reset"]
    if live_regime not in regimes:
        regimes.append(live_regime)
    dump_tickers = []
    for reg in regimes:
        try:
            df, meta = macro_only_scan(reg, top=int(top), strict=True)
        except Exception as e:
            _log_exc(f"macro_sim_bundle.scan.{reg}", e)
            df, meta = pd.DataFrame(), {}
        rows = _macro_scan_rows(df)
        for r in rows:
            lab, why = _macro_outcome(r.get("macrofit"), r.get("fit"))
            r["outcome"] = lab
            r["why"] = why
            dump_tickers.append(r["t"])
        scans[reg] = dict(rows=rows,
                          label=(meta or {}).get("label") or REGIME_LABELS.get(reg, reg),
                          eligible=int((meta or {}).get("eligible") or 0))

    all_tks = list(dict.fromkeys(list(wl_tickers) + dump_tickers))
    for reg in regimes:
        try:
            scored = macro_score_tickers(reg, all_tks)
        except Exception as e:
            _log_exc(f"macro_sim_bundle.score.{reg}", e)
            scored = []
        by_t = {r["t"]: r for r in scored}
        for t, r in by_t.items():
            cross.setdefault(t, {})[reg] = dict(
                fit=r.get("fit"), macrofit=r.get("macrofit"),
                quality=r.get("quality"),
                outcome=r.get("outcome"))
        wl_rows = []
        for t in wl_tickers:
            r = dict(by_t.get(t) or dict(t=t, n=t, sec="—",
                                         outcome="Unknown",
                                         why="Not scored."))
            extra = wl_meta.get(t) or {}
            r["source"] = extra.get("source") or ""
            r["added"] = extra.get("added") or ""
            r["price_at_add"] = extra.get("price_at_add")
            wl_rows.append(r)
        watch[reg] = wl_rows

    dump_asof = None
    try:
        _, _, _, _, dts = load_dump_panel()
        dump_asof = str(pd.Timestamp(dts[-1]).date())
    except Exception:
        pass
    return dict(
        live_regime=live_regime,
        live_label=REGIME_LABELS.get(live_regime, live_regime),
        dump_asof=dump_asof,
        scans=scans,
        watch=watch,
        watch_tickers=wl_tickers,
        cross=cross,
    )


# ═════════ 🔥 SECTOR FLOW — where the money went in the last session ═════════
# Walk-forward validated on the nightly dump (32 windows, both honesty halves):
#   baseline tech-only            -0.02% excess / 21d, 47% hit
#   hot top-5 filter + 0.20 tilt  +3.41% excess / 21d, 60% hit
#                                 H1 +3.42% / H2 +3.41%  (no regime-fit)
# Falsification: the COLDEST sectors underperform (-0.22%), so the signal is
# directional rather than an artifact of filtering to fewer names.
# 1-day beat 3/5/10-day lookbacks and was the only window positive in BOTH
# halves — money rotation shows up fast and decays.




def sector_flow(lookback: int = SECTOR_FLOW_LOOKBACK,
                offset: int = 0,
                use_live: bool = False) -> pd.DataFrame:
    """Which sectors received money over the last `lookback` session(s).

    Price alone is a poor proxy for flow — one mega-cap can carry a sector.
    The score blends four things:
      • dollar-weighted return   (money-weighted, not name-weighted)
      • relative strength        (sector return minus the market's)
      • breadth                  (share of names in the sector that rose)
      • dollar-volume surge      (is turnover actually elevated?)

    `lookback` is the width of the window in sessions (1 = a single day,
    5 = the combined move over five sessions). `offset` slides the window
    back in time: offset=0 ends on the most recent session, offset=3 ends
    three sessions ago. Together they let you read one specific past day or
    any combined range up to SECTOR_FLOW_MAX_BACK sessions.

    With use_live=True the last close is replaced by a live Alpaca snapshot,
    so an intraday session counts as "the last 24 hours". Live is ignored
    when offset>0, because a historical window has no live price.
    """
    panel, tickers, sectors, mdv, dts = load_dump_panel()
    C, V = panel["c"], np.nan_to_num(panel["v"])
    T = C.shape[0]
    lb = max(1, int(lookback))
    off = max(0, min(int(offset), SECTOR_FLOW_MAX_BACK))
    end = T - 1 - off                       # index of the window's last bar
    start = end - lb                        # bar the window is measured from
    if start < 0:
        off = 0; end = T - 1; start = max(0, end - lb)
    px = C[end].astype(float).copy()
    live_n = 0
    if use_live and off == 0:
        try:
            live = alpaca_prices(list(tickers))
            if live:
                for i, t in enumerate(tickers):
                    v = live.get(str(t))
                    if v and np.isfinite(v):
                        px[i] = float(v); live_n += 1
        except Exception:
            pass

    prev = C[start]
    r = px / np.where(prev == 0, np.nan, prev) - 1.0
    dvol = C * V
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        with np.errstate(all="ignore"):
            dv_now = np.nanmean(dvol[start + 1:end + 1], axis=0)
        dv_base = np.nanmean(dvol[max(0, end - 62):end + 1], axis=0)
        surge = dv_now / np.where(dv_base == 0, np.nan, dv_base)
        ok = (np.isfinite(r) & np.isfinite(px) & (px >= 3.0) & (mdv >= 2e6)
              & _recent_ok_mask(panel))
        if not ok.any():
            return pd.DataFrame()
        mkt = float(np.nanmean(np.where(ok, r, np.nan)))

    sec_arr = np.array([str(s) for s in sectors])
    rows = []
    for s in sorted(set(sec_arr)):
        # "Unknown" is a grab-bag of unclassified tickers, not a sector. Left in,
        # it topped the table on a 31% move from 5 illiquid names and stole a
        # slot in the hot list. Real sectors need enough names to average out.
        if s.strip().lower() in ("unknown", "", "n/a", "none"):
            continue
        m = ok & (sec_arr == s)
        n = int(m.sum())
        if n < 15:                      # too thin to call a "sector flow"
            continue
        w = np.nan_to_num(dv_now[m])
        with np.errstate(all="ignore"):
            ret = float(np.nansum(r[m] * (w / w.sum()))) if w.sum() > 0 else float(np.nanmean(r[m]))
            breadth = float(np.nanmean(r[m] > 0))
        sg = float(np.nanmedian(surge[m])) if np.isfinite(surge[m]).any() else 1.0
        flow = (0.40 * (ret - mkt) + 0.25 * (breadth - 0.5) * 0.10
                + 0.20 * np.tanh(sg - 1.0) * 0.02 + 0.15 * ret)
        rows.append(dict(Sector=s, Flow=flow, Ret=ret, RS=ret - mkt,
                         Breadth=breadth, VolSurge=sg, Names=n))
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows).sort_values("Flow", ascending=False).reset_index(drop=True)
    df.insert(0, "Rank", np.arange(1, len(df) + 1))
    df["FlowPct"] = df.Flow.rank(pct=True)
    df.attrs["market_return"] = mkt
    df.attrs["live_prices"] = live_n
    df.attrs["asof"] = str(pd.to_datetime(dts[end]).date())
    df.attrs["window_start"] = str(pd.to_datetime(dts[start + 1]).date())
    df.attrs["window_end"] = str(pd.to_datetime(dts[end]).date())
    df.attrs["lookback"] = lb
    df.attrs["offset"] = off
    return df


def market_dollar_flow(lookback: int = 1) -> pd.DataFrame:
    """Dollars that traded with the price, by sector, over a window.

    Each session, a name contributes that day's dollar volume times that
    day's price change. Those daily dollars are added up across the
    window. A rising price on heavy trade counts as money coming in.
    A falling price on heavy trade counts as money leaving. This is the
    tape's dollar move, not a measured fund-flow print.
    """
    panel, tickers, sectors, mdv, dts = load_dump_panel()
    C, V = panel["c"], np.nan_to_num(panel["v"])
    T = C.shape[0]
    if T < 2:
        return pd.DataFrame()
    lb = max(1, int(lookback))
    end = T - 1
    start = max(0, end - lb)
    prev = C[start:end]
    curr = C[start + 1:end + 1]
    vol = V[start + 1:end + 1]
    with np.errstate(all="ignore"):
        r = curr / np.where(prev <= 0, np.nan, prev) - 1.0
        # A bad print (a 10x tick) would otherwise dwarf the whole sector.
        r = np.clip(r, -0.4, 0.4)
        dvol = curr.astype(float) * vol.astype(float)
        day_ok = np.isfinite(curr) & (curr >= 3.0) & np.isfinite(prev) & (prev > 0)
        signed = np.where(day_ok & np.isfinite(r) & np.isfinite(dvol), dvol * r, 0.0)
    px = C[end].astype(float)
    ok = (px >= 3.0) & (mdv >= 2e6) & _recent_ok_mask(panel)
    signed[:, ~ok] = 0.0
    sec_arr = np.array([str(s) for s in sectors])
    rows = []
    for s in sorted(set(sec_arr)):
        if s.strip().lower() in ("unknown", "", "n/a", "none"):
            continue
        m = ok & (sec_arr == s)
        n = int(m.sum())
        if n < 15:
            continue
        dollars = float(signed[:, m].sum())
        rows.append(dict(Sector=s, Dollars=dollars, Names=n))
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows).sort_values("Dollars", ascending=True).reset_index(drop=True)
    df.attrs["asof"] = str(pd.to_datetime(dts[end]).date())
    first = min(start + 1, end)
    df.attrs["start"] = str(pd.to_datetime(dts[first]).date())
    df.attrs["net"] = float(df.Dollars.sum())
    df.attrs["lookback"] = int(end - start)
    df.attrs["sessions"] = int(end - start)
    return df


def flow_sessions(n: int = SECTOR_FLOW_MAX_BACK) -> list:
    """The last n trading dates in the dump, newest first — for the day picker."""
    panel, tickers, sectors, mdv, dts = load_dump_panel()
    d = [str(pd.to_datetime(x).date()) for x in dts[-int(n):]]
    return list(reversed(d))


def hot_sectors(k: int = 5, lookback: int = SECTOR_FLOW_LOOKBACK,
                offset: int = 0, use_live: bool = False) -> list:
    """The k sectors receiving the most money over the chosen window."""
    df = sector_flow(lookback, offset, use_live)
    return [] if df.empty else [str(s) for s in df.Sector.head(int(k))]


# ═════════ 🧪 PROTOTYPE 1 — regime-conditional edges ═════════
# A relationship fitted across "all conditions" is an average of worlds that
# behave differently. Oil -> airlines in a calm tape is not oil -> airlines in
# a supply shock. Conditioning the training rows on the CURRENT state fits the
# world we are actually in, at the cost of fewer observations — so we fall back
# to the full window whenever the conditioned sample gets too thin to trust.
EDGE_STATE_MIN_OBS = 80         # below this, use every day instead


def market_state(closes: pd.DataFrame, vol_win: int = 21) -> pd.Series:
    """Per-day market state: 'stress', 'calm' or 'normal'.

    Uses realised volatility of the broad market (or the mean node) against
    its own trailing distribution — deliberately computed from the node panel
    itself so it needs no extra feed and can be evaluated historically.
    """
    if closes is None or closes.empty:
        return pd.Series(dtype=object)
    base = None
    for sym in ("SPY", "RSP", "QQQ"):
        if sym in closes.columns and closes[sym].notna().sum() > vol_win * 3:
            base = closes[sym]; break
    if base is None:
        base = closes.mean(axis=1)
    r = base.pct_change()
    vol = r.rolling(vol_win).std()
    hi = vol.rolling(126, min_periods=60).quantile(0.70)
    lo = vol.rolling(126, min_periods=60).quantile(0.30)
    state = pd.Series("normal", index=closes.index, dtype=object)
    state[vol >= hi] = "stress"
    state[vol <= lo] = "calm"
    return state


def estimate_edges_conditional(closes: pd.DataFrame, asof: int | None = None,
                               train: int = EDGE_TRAIN,
                               horizon: int = EDGE_HORIZON,
                               min_ic: float = EDGE_MIN_ABS_IC,
                               imp: pd.DataFrame | None = None,
                               fwd: pd.DataFrame | None = None,
                               state: pd.Series | None = None) -> pd.DataFrame:
    """Edges fitted only on days matching the CURRENT market state.

    Returns the same frame as estimate_edges, plus a `state` attr saying which
    world the edges describe and how many observations backed them.
    """
    if imp is None:
        imp = impulses(closes)
    if fwd is None:
        fwd = closes.shift(-horizon) / closes - 1.0
    if state is None:
        state = market_state(closes)
    T = len(closes)
    end = T - 1 if asof is None else asof
    lo = max(0, end - train)
    now_state = state.iloc[end] if end < len(state) else "normal"
    window = state.iloc[lo:end - horizon]
    keep = (window == now_state)
    n_obs = int(keep.sum())
    if n_obs < EDGE_STATE_MIN_OBS:
        out = estimate_edges(closes, asof=asof, train=train, horizon=horizon,
                             min_ic=min_ic, imp=imp, fwd=fwd)
        out.attrs["state"] = f"{now_state} (too thin: {n_obs} obs — used all days)"
        out.attrs["conditioned"] = False
        return out
    ii = imp.iloc[lo:end - horizon][keep.values]
    ff = fwd.iloc[lo:end - horizon][keep.values]
    cols = [c for c in closes.columns if ii[c].notna().sum() > 40]
    rows = []
    for s in cols:
        x = ii[s].values
        for t_ in cols:
            if s == t_:
                continue
            y = ff[t_].values
            m = np.isfinite(x) & np.isfinite(y)
            if m.sum() < 40:
                continue
            rx = pd.Series(x[m]).rank().values
            ry = pd.Series(y[m]).rank().values
            ic = np.corrcoef(rx, ry)[0, 1]
            if np.isfinite(ic) and abs(ic) >= min_ic:
                rows.append((s, t_, round(float(ic), 3)))
    if not rows:
        out = estimate_edges(closes, asof=asof, train=train, horizon=horizon,
                             min_ic=min_ic, imp=imp, fwd=fwd)
        out.attrs["state"] = f"{now_state} (no conditioned edges — used all days)"
        out.attrs["conditioned"] = False
        return out
    df = pd.DataFrame(rows, columns=["source", "target", "ic"])
    df["hit_rate"] = np.nan
    df["source_name"] = df.source.map(lambda s: NODES.get(s, (s,))[0])
    df["target_name"] = df.target.map(lambda s: NODES.get(s, (s,))[0])
    df = df.sort_values("ic", key=abs, ascending=False, ignore_index=True)
    df.attrs["state"] = f"{now_state} ({n_obs} matching sessions)"
    df.attrs["conditioned"] = True
    return df


# ═════════ 🧪 PROTOTYPE 2 — geopolitical / resource-stress composite ═════════
# Conflict and scarcity do not announce themselves in one ticker. They show up
# as a PATTERN: defense bid, freight and strategic metals bid, energy bid,
# gold over copper (fear over growth), and the dollar catching a haven flow.
# Each leg is a ratio, so the broad market cancels out and what is left is the
# rotation itself.
GEO_LEGS = {
    "Defense vs market":      ("PPA", "SPY", "defence budgets and rearmament bid"),
    "Shipping & freight":     ("BOAT", "SPY", "freight rates price supply-chain risk"),
    "Strategic metals":       ("REMX", "SPY", "rare earths / critical-mineral scramble"),
    "Energy vs market":       ("XLE", "SPY", "energy security premium"),
    "Fear over growth":       ("GLD", "CPER", "gold beating copper = fear beating growth"),
    "Food & fertiliser":      ("MOO", "SPY", "agricultural input scarcity"),
    "Nuclear & uranium":      ("URA", "SPY", "energy independence build-out"),
}


def geopolitical_stress(closes: pd.DataFrame, lookback: int = 21) -> dict:
    """A 0-100 resource/conflict stress reading built from ratio legs.

    Each leg is scored as its own z-score over the past year, so "elevated"
    means unusual for that relationship rather than merely positive. The index
    is the mean of the available legs, rescaled to 0-100 (50 = normal).
    Legs whose ETFs are missing from the panel are skipped and reported.
    """
    if closes is None or closes.empty:
        return dict(score=None, legs=[], missing=list(GEO_LEGS))
    legs, missing = [], []
    for name, (a, b, why) in GEO_LEGS.items():
        if a not in closes.columns or b not in closes.columns:
            missing.append(name); continue
        ratio = (closes[a] / closes[b]).dropna()
        if len(ratio) < 130:
            missing.append(name); continue
        chg = ratio.pct_change(lookback)
        mu, sd = chg.rolling(252, min_periods=120).mean(), chg.rolling(252, min_periods=120).std()
        z = float(((chg - mu) / sd).iloc[-1])
        if not np.isfinite(z):
            missing.append(name); continue
        legs.append(dict(leg=name, z=round(z, 2),
                         move=round(float(chg.iloc[-1]) * 100, 1), why=why))
    if not legs:
        return dict(score=None, legs=[], missing=missing)
    mean_z = float(np.mean([l["z"] for l in legs]))
    score = float(np.clip(50 + mean_z * 16.7, 0, 100))     # +3z -> ~100
    if score >= 75:
        label = "🔴 Elevated — conflict/scarcity premium is being paid across several legs"
    elif score >= 60:
        label = "🟠 Building — more than one resource leg is bid"
    elif score <= 35:
        label = "🟢 Quiet — no resource or conflict premium in the tape"
    else:
        label = "🟡 Normal"
    legs.sort(key=lambda l: -l["z"])
    return dict(score=round(score, 0), mean_z=round(mean_z, 2), label=label,
                legs=legs, missing=missing, lookback=lookback)


# ═════════ 🏛 BOND MASTER SWITCH — risk-free rate + credit spreads ═════════
# Tested on 804 sessions of real node history (2023-08 -> 2026-09):
#   HY spread widening (HYG/IEF falling), 21d ahead:  rank IC +0.155
#       widest quintile -> SPY +0.60% vs +2.00% otherwise   ✅ EARLY WARNING
#   IG spread (LQD/IEF):                              rank IC -0.01  ❌ no signal
#   Rising long yields (TLT falling), 21d ahead:      rank IC +0.199
#       BUT THE SIGN IS POSITIVE: fastest-rising yields preceded SPY
#       +3.69% vs +1.22%. In this sample rising yields came WITH growth,
#       not instead of it. So the "rising yields reprice risk down" mechanism
#       is reported as CONTEXT ONLY and never scored.
# Net: junk-credit spreads earn a vote. The risk-free rate does not.
BOND_SPREAD_IC = 0.155


def bond_master_switch(closes: pd.DataFrame) -> dict:
    """Credit-spread early warning plus a descriptive read on the risk-free rate.

    Credit spreads are proxied by price ratios: HYG/IEF for junk, LQD/IEF for
    investment grade. When the ratio FALLS, credit is demanding more yield —
    spreads are widening. Each is z-scored against its own trailing year so
    "unusual" means unusual for that relationship.
    """
    out = dict(available=False, legs=[], warning=None, score=None)
    if closes is None or closes.empty:
        return out

    def _z(series, win=21):
        s = series.dropna()
        if len(s) < 150:
            return None, None
        chg = s.pct_change(win)
        mu = chg.rolling(252, min_periods=120).mean()
        sd = chg.rolling(252, min_periods=120).std()
        z = (chg - mu) / sd
        return (float(z.iloc[-1]) if np.isfinite(z.iloc[-1]) else None,
                float(chg.iloc[-1]) if np.isfinite(chg.iloc[-1]) else None)

    legs = []
    hy_z = None
    if "HYG" in closes.columns and "IEF" in closes.columns:
        z, chg = _z(closes["HYG"] / closes["IEF"])
        if z is not None:
            hy_z = z
            legs.append(dict(leg="Junk credit (HY spread)", z=round(z, 2),
                             move=round(chg * 100, 2), scored=True,
                             note=("widening — credit is charging more for risk"
                                   if z < -0.5 else
                                   "tightening — credit is relaxed" if z > 0.5
                                   else "steady")))
    if "LQD" in closes.columns and "IEF" in closes.columns:
        z, chg = _z(closes["LQD"] / closes["IEF"])
        if z is not None:
            legs.append(dict(leg="Investment-grade spread", z=round(z, 2),
                             move=round(chg * 100, 2), scored=False,
                             note="context only — showed no predictive value in testing"))
    if "TLT" in closes.columns:
        z, chg = _z(closes["TLT"])
        if z is not None:
            legs.append(dict(leg="Long yields (via TLT)", z=round(-z, 2),
                             move=round(-chg * 100, 2), scored=False,
                             note=("yields rising — historically came WITH growth "
                                   "in this sample, not instead of it" if z < 0
                                   else "yields falling")))
    if "SHY" in closes.columns and "TLT" in closes.columns:
        try:
            curve = (closes["TLT"] / closes["SHY"]).dropna()
            if len(curve) > 130:
                z, chg = _z(curve)
                if z is not None:
                    legs.append(dict(leg="Curve (long vs short)", z=round(z, 2),
                                     move=round(chg * 100, 2), scored=False,
                                     note="context only"))
        except Exception:
            pass
    if not legs:
        return out

    out["available"] = True
    out["legs"] = legs
    if hy_z is None:
        out["warning"] = "⚪ No junk-credit reading available"
        return out
    # only the validated leg drives the warning
    out["score"] = round(float(hy_z), 2)
    if hy_z <= -1.5:
        out["warning"] = ("🔴 Credit spreads widening sharply — the one bond signal "
                          "that tested predictive. Historically preceded weaker equities.")
    elif hy_z <= -0.75:
        out["warning"] = "🟠 Credit spreads drifting wider — worth watching."
    elif hy_z >= 1.0:
        out["warning"] = "🟢 Credit spreads tightening — risk appetite healthy."
    else:
        out["warning"] = "🟡 Credit spreads steady."
    return out
