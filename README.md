# Money Maker — the Global Flow Cascade map

Money doesn't teleport — it propagates through the world's assets in
repeatable paths. Fast frictionless nodes (crypto, FX, semis) react first;
slow heavy ones follow. Money Maker estimates that directed lead-lag graph
empirically, detects flow waves entering upstream nodes, and forecasts the
downstream nodes each wave historically reaches — with lag and hit rate.

**Engine version: 2.51** — `app.py` and `cascade_engine.py` must ship together.

**Layers**
- Forced Flows — scheduled, price-insensitive money movement (rebalances,
  OpEx, month-end pensions, buyback windows). The knowable flows.
- Cascade Pressure — global net liquidity nowcast (Fed BS − TGA − RRP, stablecoin
  supply, HY spreads). Rising pressure = waves travel far.
- Cascade Sentinels — 24/7 early-warning assets (BTC, yen, copper, semis, HY).
- Cascade Map — the storm tracks: ~50 global nodes, edges re-estimated
  walk-forward weekly, live wave → downstream forecasts.
- Cascade Validation Lab — one-click walk-forward backtest with an honesty split.
- Cascade Guide — the reference for the cascade (waves, glossary, flow map).
- Scan Hub — TOP20, APEX FLOW, POC Future, ShakeOut, Hybrid Screener,
  Ignition Scanner.
- Crypto Copycat — Hyperliquid top-earner buys and sells, plus vaults
  (the exchange's own copy-trading product). Public data, no key.
  Crypto Helper on that same tab explains the screen.

**Deploy (Streamlit Cloud)**
1. Push this folder (or connect the repo) to [share.streamlit.io](https://share.streamlit.io). Main file: `app.py`. Python 3.10+.
2. Optional Cloud secrets (top-level, not nested): `ALPACA_API_KEY` and `ALPACA_SECRET_KEY`. See `.streamlit/secrets.toml.example`. Without keys the app uses Yahoo; APEX stays daily-only.
3. Ship `data/dump_panel_v5.npz` and `data/dump_panel_v5.npz.sha256` so the first visit can open the scanners without rebuilding the ~5,700-stock panel. Do not ship `data/history.parquet` or `data/stock_data.json.gz`. Node history still downloads on the Cascade Map, and only when a scanner's macro lens asks for it.
4. Ship together (same commit):
   - `app.py`, `cascade_engine.py`, `apex_flow.py`, `poc_future.py`
   - `hybrid_screener.py`, `ignition_scanner.py`, `value_scan.py`
   - `storm_watch_tab.py`, `storm_watch_engine.py`, `crypto_copycat.py`
   - `charts_tab.py`, `dividend_calendar.py`, `elections_scan.py`, `lingo.py`
   - `mw_paths.py`, `mw_log.py`, `mw_secrets.py`, `mw_yf.py`, `mw_fortune_table.py`
   - `macro_simulator.html`, `assets/aiupscale_logo.png`
   - `data/dump_panel_v5.npz`, `data/dump_panel_v5.npz.sha256`
   - `requirements.txt`, `.streamlit/config.toml`
   Engine and app versions must match (`2.51`).

**Windows desktop:** the build lives in `../moneymaker desktop`. See that folder's `WINDOWS_DESKTOP.md`.

Research tool. Probability tilts, not prophecy. Not investment advice.
