# CLAUDE.md

Guidance for Claude Code / any AI agent working in this repository.
Last updated: 2026-07-09. If code and this file disagree, trust the code and fix this file.

**READ AI-OPERATING-PROTOCOL.md FIRST — it defines how to behave and verify on this
project (critical-consultant tone, verification discipline, environment traps). It is
mandatory for every session, regardless of which model you are.**

## Project Overview

A stock/crypto trend-momentum dashboard (`regime-board.html`) modelled on the Jungle Rock
trend memo page, published to https://jamoenjm-alt.github.io/trend-momo/ via GitHub Pages.
No build step, no npm, no framework CLI. Price data lives in `data/prices.json` (fetched at
boot), so the HTML itself is code-only (~200 KB).

**Decision-support board, not an auto-trader.** The owner trades real money. Keep the
intellectual honesty bar high — see docs/PROJECT-BRIEF.md ("Hard constraint").

## Running / Testing

```bash
# View locally — file:// blocks the data fetch, so use the mini-server:
serve.bat                          # serves on localhost:8123 and opens the board

# Syntax-check the embedded JS without a browser (run after EVERY html edit)
python -c "
import re, subprocess
src = open('regime-board.html').read()
m = re.search(r'<script type=\"module\">(.*?)</script>', src, re.DOTALL)
js = re.sub(r'import\s+\{[^}]+\}\s+from\s+\'[^\']+\';\s*', '', m.group(1))
open('/tmp/s.js','w').write('const h=()=>{},useState=v=>[v,()=>{}],useEffect=()=>{},useCallback=f=>f,useRef=()=>({current:null}),Fragment=null,createRoot=()=>({render:()=>{}});\n'+js)
subprocess.run(['node','--check','/tmp/s.js'])
"

# Re-bake all ~270 tickers into data/prices.json (~12 min; also runs daily via GitHub Action)
python update-prices.py

# Publish manual code changes (takes a commit message as argument)
claude-publish.bat feat: my change description
```

## Architecture

### Files

- `regime-board.html` — all code: one `<script type="module">` using React 18 via
  `https://esm.sh/react@18`, no JSX (`createElement as h`).
- `index.html` — byte-for-byte copy of regime-board.html (GitHub Pages serves it).
  `update-prices.py` re-syncs it; after manual edits run `copy regime-board.html index.html`.
- `data/prices.json` — `{ updated, prices, pe, ohlc, weekly }` keyed by board ticker.
  Written by `update-prices.py`. Fetched by `loadStaticData()` at the bottom of the script
  before first render. If the fetch fails (file:// open), live API fallbacks take over.
- `update-prices.py` — Yahoo (equities/ETF/forex) + CoinGecko (crypto) + stockanalysis (P/E)
  → `data/prices.json`. Merge semantics: tickers that fail today keep yesterday's data.
- `.github/workflows/update-prices.yml` — daily bake at 22:00 UTC (8am AEST), commits
  `data/prices.json`. **This is the primary daily updater.**
- `property-board.html` — AU property trend/momentum board (same architecture: single
  `<script type="module">`, React via esm.sh, no JSX). States as tabs, ~215 towns/cities as
  rows. Signals run on the SQM Research weekly asking-price index (combined) with weekly-bar
  MA pairs grouped 0–6M / 6M–1Y / 1–2Y / 2–5Y (12/4·18/6·26/9 | 33/11·39/13·52/17 |
  65/22·78/26·104/35 | 130/43·195/65·260/87 weeks); same regime thresholds as the stock
  board. Stability = All-Signals regime at 0/−13/−26/−39 weeks. Regime labels on BOTH boards
  are Strong/Weak Uptrend · Sideways · Weak/Strong Downtrend (internal keys stay
  STRONG_BULL etc. for back-compat — don't rename the keys or CSS classes).
  `scorePicks()` ranks a best-buy and best-sell market: fundamentals ~90% (yield percentile
  vs own history, capped absolute yield, vacancy, rent 12m, listings 12m, drawdown) and
  trend ~10%, because property is a multi-year hold. Gated on ≥100 listings, ≥260w history,
  non-NAT; discounted by `ddmax` (worst fall since 2009) and thin listings.
  The `🔒 My Portfolio` tab is localStorage-only (`tm_property_portfolio_v1`). **Never commit
  portfolio data** — GitHub Pages serves the whole repo publicly, so personal holdings must
  stay in the browser. It flags fixed-rate expiry concentration (>40% of debt repricing in
  the same ~3 months). Fundamentals: gross yield (+percentile vs own
  history), vacancy, rent 12m, stock-on-market 12m.
- `update-property.py` — bakes `data/property.json` from SQM Research free chart pages
  (each page embeds `var data = [...]` JSON; parsed by bracket-balance scan). Capitals use
  `?region=<slug>&type=c`, towns canonical `?postcode=NNNN`, plus `national=1` / `avg=1`.
  5 pages per region (prices/rents/yield weekly; vacancy/stock monthly), 0.5s between
  requests, atomic write, failed regions keep previous bake. SQM data is personal-reference
  only — keep attribution, don't resell.
- `data/property-types.json` — houses vs units split (added 2026-11-16), written by `update-property.py` alongside
  property.json: per region `{h:{px,end,ddmax,hist_w,flat,noise,rent,rent52,yield,yield_pct}, u:{...}}`. `px` is in
  $100 units, delta-encoded (decode = running sum × 100). Fetched by the board in the background AFTER first render
  (never gate boot on it). The board's Houses | Units | All switch (`DtypeBar`, `buildTypedView`, localStorage
  `tm_property_dtype`) remaps each region to the typed series so every panel works unchanged. Vacancy and stock on
  market stay all-dwellings (SQM doesn't split them). Typed picks are NOT separately backtested — keep that label.
  Portfolio holdings track their own `type` (house/unit) series automatically.
  Houses/Units buttons stay DISABLED until property-types.json loads (never highlight a type that isn't on screen —
  that misled the owner on 2026-11-16). Each suburb's detail row shows `TypeCompare` (houses next to units, via the
  module-level `TYPED_VIEWS`) plus an "All dwellings" block for the unsplit listings/vacancy.
- `data/sold-vic.json` — Valuer-General Victoria SOLD medians (houses/units, latest 5 quarters + sales count, and
  calendar-year medians 2015→) for 127/128 VIC board markets, matched by locality name. Built by `update-sold-vic.py`
  (CKAN → latest XLS/XLSX; needs xlrd + openpyxl; failure keeps the old file) in the property workflow; seed snapshots in
  `data/sold/*.txt`. CC BY 4.0 — keep the attribution. **Display only (`SoldBlock` in each VIC town's detail).**
  Tested 2018–25 (`backtests/sold-vs-asking-backtest.py`): blending sold with asking, or forecasting next year's sold
  median from sold momentum, asking momentum or the asking/sold gap, did NOT beat "no change" (MAE 7.5% vs 7.65–8.1%).
  Never compare SQM index LEVELS with sold medians (SQM's level is not a median price) — only 12m changes.
  NSW bulk sales: behind a Cloudflare bot check and CC BY-NC-ND (no derivatives, non-commercial) — not automated; do not
  try to get around the bot check.
- `data/property-forecast.json` (town 10-yr fan, `ForecastFan`) — built by `backtests/property-forecast.py` from
  data/property-history.json; since 2026-11-16 rebuilt in the property workflow after each bake (was stale/manual).
  The fan's Market list shows EVERY board market; ones not decile-scored on `deciles_asof` (e.g. <100 listings then —
  Esperance had 92 in Jun 2026) get the all-market fan with no tilt.
  Houses/units fans: `property-forecast.py --type h|u` → data/property-forecast-h.json / -u.json, built from px_h / px_u
  with the same method and its own pre-registered tilt test (`V.load(px_key)`); `ForecastFan` picks the file from the
  Houses/Units switch and falls back to the combined fan with a warning if a typed file is missing.
  The fan always draws houses (blue dashed) and units (orange dashed) medians + a 3/5/10y comparison table.
  "Value check" box (data/property-value-buckets.json, `backtests/property-value-buckets.py`, rebuilt in the workflow):
  growth vs typical market by yield-vs-own-history bucket. Cheap-vs-own-history helped HOUSES (+3% OOS) but not units;
  cheap by PRICE LEVEL flipped sign by era (not used). It's already inside the decile tilt → DISPLAY ONLY, never add it
  to the fan again (double count).
- Cautions/comments (`marketNotes` + `MarketNotes`, added 2026-11-16) show on the fan (selected market), each top pick
  card (compact) and every town's detail. Rule-of-thumb DATA CHECKS, labelled as such — NOT backtested: <100 listings
  (red) / 100–149 (amber, same floor as picks); worst-10%-on-the-board for drawdown since 2009, listings growth, vacancy,
  vacancy rise, rent fall, index jumpiness; yield ≤15th pct of own history; strong downtrend / short-down-long-up; stale
  data; thin typed index. Positives (best ~15%) shown when present. Don't present these as predictive.
- `.github/workflows/update-property.yml` — weekly bake Tue 16:00 UTC (Wed 2am AEST; SQM
  publishes Tuesdays), commits `data/property.json`.
- `update-prices-daily.bat` — legacy local daily task. Redundant with the Action;
  should stay disabled in Windows Task Scheduler to avoid dual-writer merge collisions.

### Board structure (top to bottom in the script)

1. `WATCHLIST` — 274 rows of `{ ticker, name, cls }`; cls ∈ Watch | Top20 | Crypto |
   Commodity | ASX | HK | Index | Forex | Custom. Sections: Watch 9, US Top 100 (cls
   stays `'Top20'` for back-compat), Crypto 50, Commodity 20, ASX 50, HK 30, Index 9, Forex 6.
2. `SECTIONS` — display order + labels.
3. `BALANCE_SHEET` / `PE_RATIOS` — hand-curated, keyed by board ticker; missing keys
   render N/A (most of the US 100 / ASX 50 are intentionally uncurated).
4. Signal math (`sma`, `signal`, `scoreToRegime`, `computeSignals`, `computeStabilityState`,
   `buyScore`, `valueScore`), RSI divergence, rel-volume.
5. `CRYPTO_COINCAP_IDS` (live crypto fallback ids), `YF_SYMBOL_MAP` (board → Yahoo symbol,
   covers BRK.B, all ASX .AX names, forex =X, DXY).
6. Data fetchers + `loadAll` (React) — static data first, then TD batch / Yahoo / Stooq /
   proxy fallbacks for anything missing.
7. React components; static tab buttons (`.snav-btn`) live in plain HTML near the bottom and
   drive `window._setSnavFilter`. Default tab = Watchlist; there is no "All" tab. A non-empty
   search shows matches across every section regardless of the active tab.

### Ticker conventions

- Board ticker = key everywhere (prices.json, BALANCE_SHEET, PE map). Yahoo symbol mapping
  lives in `ALL_TICKERS` (python) and `YF_SYMBOL_MAP` (JS): `BRK.B→BRK-B`, ASX bare→`.AX`,
  HK already `NNNN.HK`, forex `EURUSD→EURUSD=X`, `DXY→DX-Y.NYB`.
- `SOL.AX` (WHSP) carries its suffix on the board to avoid colliding with crypto SOL.
- Crypto renames handled: `POL` (ex-MATIC, history migrated), `TON` displays "Gram".
- Data key inside React state is `ticker + '__' + cls`, so a ticker can sit in
  multiple sections (AAPL is in Watch and Top20).

### Signal math

Ten MA pairs across four composite columns (1–2 Week 10/3·15/5; 1–3 Month 42/10·50/15·63/21;
3–9 Month 84/21·126/42·168/42; All Signals = all 10). `scoreToRegime` thresholds:
`>0.6 STRONG_BULL, >0.2 WEAK_BULL, >-0.2 SIDEWAYS, >-0.6 WEAK_BEAR, else STRONG_BEAR`.
Stability = Overall regime sampled at −0/−10/−20/−30d.

## Editing Rules (hard-won — do not skip)

- **Never edit the HTML blind.** Read the target section first; apply large changes with a
  small Python script, not the Edit tool (Edit has truncated this file before, and the
  Cowork mount can leave trailing NUL bytes when a tool shrinks a file — check with
  `python -c "print(open('f','rb').read().count(b'\x00'))"` after big edits).
- **Run the node --check snippet after every HTML edit.**
- `computeSignals` must NOT call `computeStabilityState` (infinite recursion). Stability is
  computed separately and merged via `{ ...sigs, stability }`.
- `fetchT` must call `fetch()` internally, never itself.
- News + ASX/HK Alpha Vantage fetches stay fire-and-forget (`(async()=>{})()`), never
  awaited before `setData(newData)`.
- `update-prices.py` writes `data/prices.json` atomically (tmp + `os.replace`). Keep it that
  way — a half-written JSON kills the whole board.
- After changing `regime-board.html`, sync `index.html` before publishing.

## API Keys & Rate Limits

| Service | Where | Free limit | Used for |
|---------|-------|------------|----------|
| Twelve Data | `TD_KEY` in HTML | 800 credits/day, 8/min | live US fallback |
| Alpha Vantage | `AV_KEY_DEFAULT` in HTML | 25 req/day | news, live ASX/HK fallback |
| CoinGecko | optional `CG_KEY` in update-prices.py | throttled without key | crypto bake |
| Yahoo Finance | none | unofficial | main bake source (equities/forex) |
| stockanalysis.com | none | unofficial | trailing P/E bake (US 100) |
| SEC EDGAR (data.sec.gov) | `SEC_UA` repo secret ("Name email") | 10 req/s | **official** EPS/balance sheet → data/fundamentals.json (`update-fundamentals.py`, Mondays) |
| Twelve Data / Kraken | TD_KEY (public) / none | 8/min / 1/s | independent price cross-check → data/price-checks.json (`crosscheck-prices.py`) |
| alternative.me / CNN | none | — | official Fear & Greed indices (baked daily into prices.json `fg`) |

**Source ranking (2026-12-04, owner asked for trusted sources):** P/E and balance-sheet quality come from SEC filings
first (`peInfo` / `qualityInfo`), then scraped stockanalysis P/E, then the hand-written `PE_RATIOS` / `BALANCE_SHEET`
estimates — which are AI-written, NOT from filings, and must always render with an "est." tag and a warning tooltip.
Banks/insurers (SIC 6000-6799) and IFRS/foreign filers stay on estimates. Never present an estimate as sourced.

Baked `data/prices.json` is the primary path; live APIs are best-effort fallbacks only.

## Known gotchas

- The project folder is under a file-sync tool that has silently rolled files back to older
  versions at least once (2026-07-08). If files look older than the last commit,
  `git status` + `git stash`/restore from HEAD before doing anything else.
- GitHub Actions bake can silently stop (last seen stale on 2026-07-08 — prices were 2 days
  old). If `updated` in data/prices.json is > 1 trading day old, check the repo's Actions tab.
- SPCX (SpaceX) is not publicly listed — its row intentionally shows NO DATA.
- **Stale prices / silent bake failure (fixed 2026-11-16).** Prices went 44h stale (last bake
  2026-11-14 02:09Z; the 14th and 15th produced nothing). Cause: under Yahoo/CoinGecko
  throttling on GitHub's shared IPs the bake had stretched to ~4h, with no job timeout, no
  checkpoint (the only write was at the very end, so a kill lost everything), one attempt per
  day, and no CoinGecko key. Guards now in place — do NOT remove: (a) `BAKE_BUDGET_MIN`
  (default 150) stops fetching and keeps previous data for the rest; (b) atomic checkpoint
  `save_data()` every `CHECKPOINT_EVERY`=25 tickers and before the P/E scrape; (c) `d["bake"]`
  status block in prices.json; (d) workflow `timeout-minutes: 200`, a second catch-up cron at
  10:00 UTC, and the commit step runs `if: always()`; (e) `CG_KEY` read from env — set the repo
  secret `CG_KEY` to a free CoinGecko Demo key to remove 429 throttling. If prices are stale,
  check the Actions tab, then re-run via workflow_dispatch.
- **Property board blank (fixed 2026-11-16).** An unfinished `ForecastFan` (uncommitted work from another
  session, swept into a publish via `git add -A`) indexed past the end of its arrays and crashed during render; with
  no error boundary React unmounted the whole board. Guards: every optional panel on the Picks tab is wrapped in
  `safe(name, el)` (`SafeBox` error boundary) — keep new panels inside it. **Before any publish, check `git status`
  for other sessions' uncommitted work and test it** (node harness: run the component against the real JSON).
- **Pinned-markets placement always ~200 days stale (fixed 2026-11-16).** property-decile-validation.py ends its
  validation window ~200 days before the last price (forward returns needed) and used that last window month for the
  "current placement" too, so the board always showed a stale-placement warning blaming the history file. Placement
  is now scored on the latest data (`score_asof_fast(regs, last_px, ...)`); the validation window is unchanged.
- **Crypto F&G didn't match alternative.me (fixed 2026-12-04).** `loadFG` fetched the index only through public CORS
  proxies; when they failed the Crypto dial silently fell back to the board's own trend average (showed 13 vs the
  official 6). alternative.me allows direct browser requests — fetch direct first, proxy second; a failed live fetch
  keeps the daily snapshot `d["fg"]` that update-prices.py now bakes (crypto + CNN equity). The per-asset F&G column is
  a deliberate blend (55% own trend + 45% index) and will never equal the website number — say so in the UI.
- **Stale crypto prices (fixed 2026-12-04).** The CoinGecko free tier forced alts onto an every-other-day refresh
  (plus 429 failures that silently kept old data), so up to half the crypto board was 1-2 days stale — the new price
  cross-check caught TON +19%, ASTER +22%, ALGO −18% vs live. Crypto now bakes from Kraken daily candles for every
  listed coin every run (each series sanity-checked vs one CoinGecko spot call; >5% mismatch → CoinGecko), CoinGecko
  only for the rest. prices.json now carries `asof` (ticker → last successful refresh) and `src`; the board shows ⏱ on
  any row older than 2 days (crypto) / 5 days (stocks). `load_data` now keeps every block (it used to drop fg/bake).
  The cross-check always compares against the source the ticker was NOT baked from.
- **Loading hang (fixed 2026-09-20).** Root cause: the boot `fetch('data/prices.json')` had
  no timeout and the render was gated on it, so a stalled connection (or a hung esm.sh import)
  left an infinite “Loading…” spinner. Both boards now: (a) time out the boot fetch with an
  8s AbortController, (b) set `window.__appMounted=true` right after `createRoot().render()`, and
  (c) run a **plain (non-module) watchdog `<script>` before `</body>`** that, after 15s, if
  `!window.__appMounted`, replaces `#root` with a Reload message. The watchdog is plain JS on
  purpose so it runs even when the esm.sh module never loads. Do NOT remove any of these, and
  never re-introduce a bare boot fetch with no timeout or a render gated on the data fetch.
