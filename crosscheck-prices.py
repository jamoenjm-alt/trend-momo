"""
crosscheck-prices.py — independent second-source check of the baked prices (added 2026-12-04)
══════════════════════════════════════════════════════════════════════════════════════════
The board's prices come from Yahoo Finance (unofficial API) and CoinGecko (an aggregator). This compares the
latest baked close against an independent, reputable second source and records any disagreement:
  * US stocks / ETFs → Twelve Data (licensed market-data vendor). Free tier = 8 symbols/min, so a ROTATING
    sample of ROTATE_N tickers is checked each day; every ticker is re-checked every few days.
  * Crypto → Kraken (regulated exchange) public daily candles, for coins Kraken lists.
Writes data/price-checks.json {updated, items:{ticker:{ok, ours, ref, diff_pct, src, checked}}, summary}.
A ticker that fails a check shows a ⚠ on the board with both prices. Never fatal; merges with previous results.
    python crosscheck-prices.py
"""
import json, os, re, sys, time, urllib.request
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.abspath(__file__))
PRICES = os.path.join(ROOT, "data", "prices.json")
OUT = os.path.join(ROOT, "data", "price-checks.json")
ROTATE_N = 40
TOL = {"Twelve Data": 1.5, "Kraken": 3.0, "CoinGecko": 3.0}   # % tolerance (crypto moves between fetch times)
UA = "Mozilla/5.0 (TrendMomo price cross-check)"


def get_json(url, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def td_key():
    k = os.environ.get("TD_KEY", "").strip()
    if k: return k
    try:   # the board's own (already public) free key
        m = re.search(r"const TD_KEY = '([0-9a-f]+)'", open(os.path.join(ROOT, "regime-board.html"), encoding="utf-8").read())
        return m.group(1) if m else None
    except Exception:
        return None


def main():
    try:
        d = json.load(open(PRICES, encoding="utf-8"))
    except Exception as e:
        print(f"cross-check: cannot read prices.json ({e})"); return 0
    prices = d.get("prices", {})
    spec_up = __import__("importlib.util").util.spec_from_file_location("up", os.path.join(ROOT, "update-prices.py"))
    up = __import__("importlib.util").util.module_from_spec(spec_up); spec_up.loader.exec_module(up)
    us = sorted(t for t, y in up.ALL_TICKERS.items()
                if t in prices and not any(c in y for c in (".", "=", "^", "-")) and t not in ("SPCX",))
    crypto = sorted(t for t in getattr(up, "CRYPTO_CG", {}) if t in prices)
    old = {}
    if os.path.exists(OUT):
        try: old = json.load(open(OUT, encoding="utf-8")).get("items", {})
        except Exception: old = {}
    items = dict(old)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    def record(t, ours, ref, src):
        diff = (ours / ref - 1) * 100 if ref else None
        items[t] = {"ok": diff is not None and abs(diff) <= TOL[src], "ours": round(ours, 6), "ref": round(ref, 6),
                    "diff_pct": round(diff, 2) if diff is not None else None, "src": src, "checked": now}

    # ── US equities via Twelve Data, rotating sample ───────────────────────────
    key = td_key()
    if key and us:
        start = (datetime.now(timezone.utc).timetuple().tm_yday * ROTATE_N) % len(us)
        sample = (us + us)[start:start + min(ROTATE_N, len(us))]
        for i in range(0, len(sample), 8):
            batch = sample[i:i + 8]
            try:
                j = get_json("https://api.twelvedata.com/time_series?symbol=" + ",".join(s.replace(".", "/") for s in batch)
                             + f"&interval=1day&outputsize=1&apikey={key}")
                for t in batch:
                    node = j if len(batch) == 1 else j.get(t.replace(".", "/"), {})
                    vals = node.get("values") if isinstance(node, dict) else None
                    if vals:
                        record(t, prices[t][-1], float(vals[0]["close"]), "Twelve Data")
            except Exception as e:
                print(f"  Twelve Data batch {batch}: {e}")
            if i + 8 < len(sample): time.sleep(62)          # free tier: 8 credits per minute

    # ── Crypto: always compare against the source we did NOT bake from ────────────
    # (since 2026-12-04 most coins are baked from Kraken, so those are checked against CoinGecko spot)
    srcs = d.get("src", {})
    cg_ids = getattr(up, "CRYPTO_CG", {})
    via_cg = [t for t in crypto if srcs.get(t) == "Kraken"]
    if via_cg:
        try:
            ids = ",".join(cg_ids[t] for t in via_cg)
            j = get_json("https://api.coingecko.com/api/v3/simple/price?vs_currencies=usd&ids=" + ids)
            for t in via_cg:
                v = (j.get(cg_ids[t]) or {}).get("usd")
                if v: record(t, prices[t][-1], float(v), "CoinGecko")
        except Exception as e:
            print(f"  CoinGecko spot: {e}")
    for t in [t for t in crypto if srcs.get(t) != "Kraken"]:
        pair = ("XBT" if t == "BTC" else t) + "USD"
        try:
            j = get_json(f"https://api.kraken.com/0/public/OHLC?pair={pair}&interval=1440")
            if j.get("error"):
                continue                                    # Kraken doesn't list it — not checked
            res = {k: v for k, v in j["result"].items() if k != "last"}
            rows = next(iter(res.values()))
            record(t, prices[t][-1], float(rows[-1][4]), "Kraken")
        except Exception as e:
            print(f"  Kraken {t}: {e}")
        time.sleep(1.1)

    bad = sorted(t for t, v in items.items() if not v["ok"])
    payload = {"updated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "items": items,
               "summary": {"checked": len(items), "disagree": bad, "tolerance_pct": TOL,
                           "note": "independent second source; US stocks rotate ~40/day"}}
    tmp = OUT + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f: json.dump(payload, f, separators=(",", ":"))
    os.replace(tmp, OUT)
    print(f"cross-check: {len(items)} tickers on record, {len(bad)} disagree: {bad[:20]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
