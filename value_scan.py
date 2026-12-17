"""Undervalued scanner — cheap next year's earnings that the tape has not rerated.

Everything comes from the nightly dump. No live quote.

The scale is Value, 0–100. Higher means the last close sits further under
what the business is expected to earn, after the cheapness is checked
against cash, the balance sheet, and whether the stock is already at a high.

  Earn yield   38   forward EPS / price, ranked inside the sector
  Cash         14   owner-earnings yield and free-cash-flow yield
  Book          8   low price/book, inside the sector
  Sales         6   low price/sales when the company is actually profitable
  Street       10   analyst target vs the last close
  Quality      14   Piotroski, ROIC, profit margin, ROE
  Unnoticed    10   off the 52-week high, with a penalty for a collapse

Growth, a normal dividend, heavy debt, and the catalyst tags then nudge
that score by a few points. The list is the highest Value names.
"""
from __future__ import annotations

import re

import numpy as np
import pandas as pd

UV_VERSION = "1.0"

MIN_PRICE = 5.0
MIN_DOLLAR_VOL = 2_000_000.0
MIN_MCAP = 300_000_000.0
TOP_N = 30

_FUND_RE = re.compile(
    r"\b(?:etf|exchange[- ]traded|index fund|mutual fund|closed[- ]end)\b",
    re.I,
)
_FIN_SEC = {"financial services"}


def _num(v) -> float:
    try:
        if v is None or v == "" or v == "N/A":
            return float("nan")
        x = float(v)
        return x if np.isfinite(x) else float("nan")
    except (TypeError, ValueError):
        return float("nan")


def _frac(v) -> float:
    """Yahoo growth and margin fields. Values above 3 are percent points."""
    x = _num(v)
    if not np.isfinite(x):
        return x
    if abs(x) > 3.0:
        x = x / 100.0
    return x


def _pct_high(s: pd.Series) -> pd.Series:
    """0–100, higher raw value ranks higher. NaN stays NaN."""
    return s.rank(pct=True, method="average") * 100.0


def _blend_sector(raw: pd.Series, sector: pd.Series, higher_better: bool,
                  min_names: int = 8) -> pd.Series:
    """65% sector rank, 35% whole-list rank. Thin sectors use the whole list."""
    work = raw if higher_better else -raw
    uni = _pct_high(work)
    sec = work.groupby(sector).rank(pct=True, method="average") * 100.0
    counts = work.groupby(sector).transform(lambda s: float(s.notna().sum()))
    out = uni * 0.35 + sec * 0.65
    thin = counts < min_names
    out = out.where(~thin, uni)
    return out


def _unnoticed(off: float, earn_g: float) -> float:
    """Peak just off the high. A collapse with falling earnings is not a hide."""
    if not np.isfinite(off):
        return 50.0
    off = float(max(0.0, min(off, 0.9)))
    if off <= 0.22:
        score = 25.0 + (off / 0.22) * 75.0
    else:
        score = 100.0 - ((off - 0.22) / 0.48) * 80.0
    score = float(max(10.0, min(100.0, score)))
    if np.isfinite(earn_g) and earn_g < -0.30 and off > 0.45:
        score = min(score, 30.0)
    return score


def _last_prices(close: np.ndarray) -> np.ndarray:
    c = np.asarray(close, dtype=np.float64)
    finite = np.isfinite(c) & (c > 0)
    has = finite[::-1].any(axis=0)
    last = finite[::-1].argmax(axis=0)
    idx = c.shape[0] - 1 - last
    px = c[idx, np.arange(c.shape[1])]
    return np.where(has, px, np.nan)


def _fill50(s: pd.Series) -> pd.Series:
    return s.fillna(50.0)


def scan(min_price: float = MIN_PRICE,
         min_dollar_vol: float = MIN_DOLLAR_VOL,
         min_mcap: float = MIN_MCAP,
         top: int = TOP_N,
         with_catalysts: bool = True):
    """Return (frame, meta). Frame is the top Value names, highest first."""
    import cascade_engine as ce

    panel, tickers, sectors, mdv, dts = ce.load_dump_panel()
    funds = ce.dump_fundamentals_all()
    records = ce._dump_records_cache()
    close = np.asarray(panel["c"], dtype=np.float64)
    px = _last_prices(close)
    mdv = np.asarray(mdv, dtype=np.float64)
    try:
        recent = np.asarray(ce._recent_ok_mask(panel), dtype=bool)
    except Exception:
        recent = np.isfinite(close[-3:]).any(axis=0)
    n = len(tickers)

    def fund(name):
        arr = funds.get(name)
        if arr is None or len(arr) != n:
            return np.full(n, np.nan)
        return np.asarray(arr, dtype=np.float64)

    mcap_f = fund("MarketCap")
    pe_f = fund("P/E")
    roic_f = fund("ROIC")
    oe_f = fund("OE_Yield")
    pio_f = fund("Piotroski")
    div_f = fund("DividendYieldPct")
    eg_f = fund("EarningsGrowth")
    rg_f = fund("RevenueGrowth")

    rows = []
    for j, tk in enumerate(tickers):
        ticker = str(tk).strip().upper()
        if not ticker or not recent[j]:
            continue
        price = float(px[j]) if np.isfinite(px[j]) else float("nan")
        if not np.isfinite(price) or price < float(min_price):
            continue
        dollar = float(mdv[j]) if np.isfinite(mdv[j]) else 0.0
        if dollar < float(min_dollar_vol):
            continue
        rec = records.get(ticker) or {}
        an = rec.get("_analyzer") if isinstance(rec.get("_analyzer"), dict) else {}
        name = str(an.get("longName") or an.get("shortName") or "")
        if _FUND_RE.search(name):
            continue
        mcap = _num(an.get("marketCap"))
        if not np.isfinite(mcap):
            mcap = float(mcap_f[j]) if np.isfinite(mcap_f[j]) else float("nan")
        if not np.isfinite(mcap) or mcap < float(min_mcap):
            continue
        fwd_eps = _num(an.get("epsForward"))
        if not np.isfinite(fwd_eps):
            fwd_eps = _num(an.get("forwardEps"))
        trail_pe = _num(an.get("trailingPE"))
        if not np.isfinite(trail_pe):
            trail_pe = float(pe_f[j]) if np.isfinite(pe_f[j]) else float("nan")
        fwd_pe = price / fwd_eps if np.isfinite(fwd_eps) and fwd_eps > 0.05 else float("nan")
        if np.isfinite(fwd_pe) and 3.5 <= fwd_pe <= 40.0:
            earn_yield = fwd_eps / price
            basis = "Forward"
        elif np.isfinite(trail_pe) and 3.0 <= trail_pe <= 18.0:
            earn_yield = 1.0 / trail_pe
            basis = "Trailing"
            fwd_pe = float("nan")
        else:
            continue
        margin = _frac(an.get("profitMargins"))
        earn_g = _frac(an.get("earningsGrowth"))
        if not np.isfinite(earn_g) and np.isfinite(eg_f[j]):
            earn_g = _frac(eg_f[j])
        rev_g = _frac(an.get("revenueGrowth"))
        if not np.isfinite(rev_g) and np.isfinite(rg_f[j]):
            rev_g = _frac(rg_f[j])
        pio = float(pio_f[j]) if np.isfinite(pio_f[j]) else _num(an.get("_scan_piotroski"))
        roic_gate = float(roic_f[j]) if np.isfinite(roic_f[j]) else float("nan")
        if np.isfinite(roic_gate) and abs(roic_gate) > 1.5:
            roic_gate = roic_gate / 100.0
        roe_gate = _frac(an.get("returnOnEquity"))
        sector_name = str(sectors[j] or an.get("sector") or "").strip()
        financial = sector_name.lower() in _FIN_SEC
        if financial:
            quality_ok = (
                (np.isfinite(roe_gate) and roe_gate >= 0.08)
                or (np.isfinite(roic_gate) and roic_gate >= 0.06)
                or (np.isfinite(pio) and pio >= 5)
            )
        else:
            quality_ok = (
                (np.isfinite(pio) and pio >= 4 and (
                    not np.isfinite(margin) or margin > 0))
                or (np.isfinite(roic_gate) and roic_gate >= 0.10
                    and np.isfinite(margin) and margin > 0)
                or (np.isfinite(margin) and margin >= 0.08
                    and (not np.isfinite(earn_g) or earn_g > -0.05))
            )
            if np.isfinite(pio) and pio <= 2:
                quality_ok = False
        if not quality_ok:
            continue
        opinions_gate = _num(an.get("numberOfAnalystOpinions"))
        if np.isfinite(opinions_gate) and opinions_gate < 2:
            continue
        broken = (np.isfinite(margin) and margin < -0.02
                  and np.isfinite(earn_g) and earn_g < -0.25)
        if broken:
            continue
        high = _num(an.get("fiftyTwoWeekHigh"))
        off = (1.0 - price / high) if np.isfinite(high) and high > 0 else float("nan")
        fcf = _num(an.get("freeCashflow"))
        fcf_y = fcf / mcap if np.isfinite(fcf) and mcap > 0 else float("nan")
        oe = float(oe_f[j]) if np.isfinite(oe_f[j]) else float("nan")
        if np.isfinite(oe) and abs(oe) > 1.5:
            oe = oe / 100.0
        pb = _num(an.get("priceToBook"))
        ps = _num(an.get("priceToSales"))
        target = _num(an.get("targetMeanPrice"))
        opinions = _num(an.get("numberOfAnalystOpinions"))
        upside = ((target - price) / price
                  if np.isfinite(target) and target > 0 else float("nan"))
        roic = float(roic_f[j]) if np.isfinite(roic_f[j]) else float("nan")
        if np.isfinite(roic) and abs(roic) > 1.5:
            roic = roic / 100.0
        roe = _frac(an.get("returnOnEquity"))
        de = _num(an.get("debtToEquity"))
        if np.isfinite(de) and de > 10:
            de = de / 100.0
        current = _num(an.get("currentRatio"))
        div = float(div_f[j]) if np.isfinite(div_f[j]) else float("nan")
        if not np.isfinite(div):
            div = _num(an.get("dividendYield"))
            if np.isfinite(div) and div < 0.25:
                div = div * 100.0
        rec_key = str(an.get("recommendationKey") or "").lower()
        sector = sector_name
        rows.append({
            "Ticker": ticker,
            "Sector": sector,
            "Price": price,
            "Mkt cap": mcap,
            "Fwd PE": fwd_pe,
            "Yield": earn_yield,
            "Basis": basis,
            "Trail PE": trail_pe if np.isfinite(trail_pe) and trail_pe > 0 else np.nan,
            "P/B": pb if np.isfinite(pb) and 0.15 <= pb <= 15 else np.nan,
            "P/S": ps if np.isfinite(ps) and 0.1 <= ps <= 20 else np.nan,
            "Target": upside,
            "Opinions": opinions,
            "Off high": off,
            "FCF yield": fcf_y,
            "OE Yield": oe,
            "ROIC": roic,
            "F-Score": pio if np.isfinite(pio) else np.nan,
            "Margin": margin,
            "ROE": roe,
            "Earn g": earn_g,
            "Rev g": rev_g,
            "D/E": de,
            "Current": current,
            "Div%": div,
            "Rec": rec_key,
            "_margin_ok": bool(np.isfinite(margin) and margin > 0.03),
        })

    empty = pd.DataFrame()
    meta = {
        "scored": 0, "forward": 0, "trailing": 0,
        "shown": 0, "version": UV_VERSION,
    }
    if not rows:
        return empty, meta

    df = pd.DataFrame(rows)
    sector = df["Sector"].replace({"": "Unknown"}).fillna("Unknown")
    df["Sector"] = sector

    # A P/E under ~6 is already the cheap bucket. Lower than that is
    # usually earnings the market does not believe, so it does not rank higher.
    rank_yield = df["Yield"].clip(upper=0.16)
    earn_pts = _blend_sector(rank_yield, sector, True)
    book_raw = df["P/B"].where(df["P/B"].between(0.15, 12))
    book_pts = _blend_sector(book_raw, sector, False)
    sales_raw = df["P/S"].where(df["_margin_ok"] & df["P/S"].between(0.15, 12))
    sales_pts = _blend_sector(sales_raw, sector, False)

    fcf_clip = df["FCF yield"].clip(-0.05, 0.20)
    oe_clip = df["OE Yield"].clip(-0.05, 0.20)
    cash_pts = pd.concat([_pct_high(fcf_clip), _pct_high(oe_clip)], axis=1).mean(axis=1)

    street = df["Target"].clip(-0.15, 0.75)
    street_pts = _pct_high(street)
    thin_street = df["Opinions"].fillna(0) < 3
    street_pts = street_pts.where(~thin_street, street_pts * 0.5 + 25.0)
    stale = (df["Off high"] > 0.50) & (df["Target"] > 0.50)
    street_pts = street_pts.where(~stale.fillna(False), 45.0)

    q_parts = []
    q_parts.append((df["F-Score"] / 9.0 * 100.0).where(df["F-Score"].between(0, 9)))
    q_parts.append((df["ROIC"].clip(0, 0.22) / 0.22 * 100.0).where(df["ROIC"].notna()))
    q_parts.append((df["Margin"].clip(0, 0.22) / 0.22 * 100.0).where(df["Margin"].notna()))
    q_parts.append((df["ROE"].clip(0, 0.25) / 0.25 * 100.0).where(df["ROE"].notna()))
    quality = pd.concat(q_parts, axis=1).mean(axis=1)

    unnoticed = [
        _unnoticed(off, eg) for off, eg in zip(df["Off high"], df["Earn g"])
    ]

    value = (
        0.38 * _fill50(earn_pts)
        + 0.14 * _fill50(cash_pts)
        + 0.08 * _fill50(book_pts)
        + 0.06 * _fill50(sales_pts)
        + 0.10 * _fill50(street_pts)
        + 0.14 * _fill50(quality)
        + 0.10 * pd.Series(unnoticed, index=df.index)
    )

    grow = (df["Earn g"].fillna(-1) > 0.05) & (df["Rev g"].fillna(-1) > 0)
    value = value + grow.astype(float) * 4.0
    cheap_grow = (df["Fwd PE"].fillna(99) < 16) & (df["Earn g"].fillna(-1) > 0.08)
    value = value + cheap_grow.astype(float) * 3.0
    div_ok = df["Div%"].between(1.0, 5.5)
    value = value + div_ok.fillna(False).astype(float) * 2.0

    fin = sector.str.lower().isin(_FIN_SEC)
    heavy = df["D/E"].fillna(0) > 1.8
    value = value - (heavy & ~fin).astype(float) * 8.0
    tight = (df["Current"].fillna(2) < 1.0) & (df["D/E"].fillna(0) > 1.2) & ~fin
    value = value - tight.astype(float) * 4.0
    cash_burn = (df["FCF yield"].fillna(0) < 0) & (df["Earn g"].fillna(0) < 0)
    value = value - cash_burn.astype(float) * 6.0
    rec = df["Rec"]
    value = value + rec.isin(["buy", "strong_buy"]).astype(float) * 2.0
    value = value - rec.isin(["underperform", "sell"]).astype(float) * 5.0

    df["Value"] = value.clip(0, 100)
    pool_n = max(int(top) * 3, 60)
    pool = df.sort_values("Value", ascending=False).head(pool_n).copy()

    if with_catalysts and not pool.empty:
        scores, ups, downs = _catalyst_bits(
            pool["Ticker"].tolist(),
            dict(zip(pool["Ticker"], pool["Sector"])))
        tilt = np.clip(np.asarray(scores, dtype=float), -12, 12) / 12.0 * 8.0
        pool["Value"] = (pool["Value"].to_numpy() + tilt).clip(0, 100)
        pool["▲ Up"] = ups
        pool["▼ Down"] = downs
        pool = pool.sort_values("Value", ascending=False)

    show = pool.head(int(top)).reset_index(drop=True)
    show["Band"] = show["Value"].map(_band)
    keep = [
        "Ticker", "Sector", "Value", "Band", "Fwd PE", "Yield", "Basis",
        "Trail PE", "P/B", "P/S", "Target", "Off high", "FCF yield",
        "OE Yield", "ROIC", "F-Score", "Margin", "Earn g", "Rev g",
        "Price", "Mkt cap", "▲ Up", "▼ Down",
    ]
    show = show[[c for c in keep if c in show.columns]]
    meta = {
        "scored": int(len(df)),
        "forward": int((df["Basis"] == "Forward").sum()),
        "trailing": int((df["Basis"] == "Trailing").sum()),
        "shown": int(len(show)),
        "median_fwd_pe": float(show["Fwd PE"].median()) if show["Fwd PE"].notna().any() else None,
        "median_yield": float(show["Yield"].median()) if len(show) else None,
        "version": UV_VERSION,
        "catalysts": bool(with_catalysts),
    }
    return show, meta


def _band(v) -> str:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return ""
    if x >= 75:
        return "Deep"
    if x >= 62:
        return "Cheap"
    return "Mild"


def _catalyst_bits(tickers, sectors):
    import cascade_engine as ce
    try:
        mapping = ce.dump_catalyst_map()
    except Exception:
        mapping = {}
    news = {}
    try:
        news = ce.news_catalyst_detail(list(tickers), sectors) or {}
    except Exception:
        news = {}
    scores, ups, downs = [], [], []
    for tk in tickers:
        try:
            pack = ce.assemble_catalysts(
                (mapping.get(tk) or {}).get("keys"), news.get(tk))
        except Exception:
            pack = {"score": 0, "up": "", "down": ""}
        scores.append(pack.get("score") or 0)
        ups.append(pack.get("up") or "")
        downs.append(pack.get("down") or "")
    return scores, ups, downs
