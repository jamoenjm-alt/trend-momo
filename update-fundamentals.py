"""
update-fundamentals.py — company fundamentals from OFFICIAL filings (SEC EDGAR), added 2026-12-04
═══════════════════════════════════════════════════════════════════════════════════════════════
Replaces, for US-listed filers, two weak sources on the stock board:
  * the hand-curated BALANCE_SHEET quality scores (written by an AI, not from filings), and
  * the scraped stockanalysis.com trailing P/E.
Source: SEC EDGAR XBRL "companyfacts" API (data.sec.gov) — the numbers companies file in their 10-K / 10-Q.
SEC asks every client to identify itself; set the repo secret SEC_UA to "<your name> <your email>".

Per ticker → data/fundamentals.json:
  eps_ttm      trailing-12-month diluted EPS  (latest FY, or FY + YTD − prior-year YTD)
  pe           latest close (data/prices.json) / eps_ttm   (None if EPS ≤ 0 → "n/m")
  net_cash     cash + marketable securities (current and non-current) − total debt (latest balance sheet)
  de           total debt / shareholders' equity
  fcf_margin   (operating cash flow − capex) / revenue, TTM
  net_margin   net income / revenue, TTM
  int_cover    operating income / interest expense, TTM
  score        0-10 balance-sheet quality, RULE-BASED from the numbers above (rules below, shown on the board)
Skipped (kept on the old, clearly-labelled estimate): banks/insurers (SIC 6000-6799: leverage ratios don't apply),
foreign filers reporting under IFRS (20-F/40-F: no us-gaap facts), ETFs, and anything whose latest filing is > 200 days old.
Merge semantics: a ticker that fails today keeps its previous entry. Atomic write.

    python update-fundamentals.py            # all tickers in update-prices.PE_STOCKS + WATCH_STOCKS
    python update-fundamentals.py AAPL TSLA  # just these
"""
import importlib.util, json, os, sys, time, urllib.request
from datetime import datetime, date, timezone

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(ROOT, "data", "fundamentals.json")
PRICES = os.path.join(ROOT, "data", "prices.json")
SEC_UA = os.environ.get("SEC_UA", "").strip() or "TrendMomo personal research board (github.com/jamoenjm-alt/trend-momo)"
WATCH_STOCKS = ["PLTR", "AAPL", "MSFT", "TSLA", "NVDA"]          # board Watchlist names that file with the SEC
STALE_DAYS = 200

PREF = {   # first tag that exists wins
    "eps": ["EarningsPerShareDiluted", "EarningsPerShareBasicAndDiluted", "EarningsPerShareBasic"],
    "rev": ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet",
            "RevenueFromContractWithCustomerIncludingAssessedTax"],
    "ni": ["NetIncomeLoss", "ProfitLoss", "NetIncomeLossAvailableToCommonStockholdersBasic"],
    "ocf": ["NetCashProvidedByUsedInOperatingActivities", "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"],
    "capex": ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"],
    "opinc": ["OperatingIncomeLoss"],
    "intexp": ["InterestExpense", "InterestExpenseNonoperating", "InterestExpenseDebt", "InterestAndDebtExpense"],
    "cash": ["CashAndCashEquivalentsAtCarryingValue", "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents"],
    "sti": ["ShortTermInvestments", "MarketableSecuritiesCurrent", "AvailableForSaleSecuritiesDebtSecuritiesCurrent"],
    # long-dated but liquid securities (e.g. Apple's Treasuries) count toward net cash
    "lti": ["MarketableSecuritiesNoncurrent", "AvailableForSaleSecuritiesDebtSecuritiesNoncurrent"],
    "equity": ["StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"],
}


def _d(s):
    return date.fromisoformat(s)


def facts_of(g, tags, unit):
    """Rows for the first tag that has data in `unit`, deduped by (start, end) keeping the latest filing."""
    for t in tags:
        rows = ((g.get(t) or {}).get("units") or {}).get(unit) or []
        if not rows:
            continue
        best = {}
        for f in rows:
            k = (f.get("start"), f["end"])
            if k not in best or f.get("filed", "") > best[k].get("filed", ""):
                best[k] = f
        return t, list(best.values())
    return None, []


def ttm(rows, today=None):
    """Trailing-12-month value from duration facts. Returns (value, period_end) or (None, None)."""
    rows = [f for f in rows if f.get("start")]
    if not rows:
        return None, None
    for f in rows:
        f["_days"] = (_d(f["end"]) - _d(f["start"])).days
    E = max(f["end"] for f in rows)
    if today and (today - _d(E)).days > STALE_DAYS:
        return None, None
    at_e = [f for f in rows if f["end"] == E]
    fy = [f for f in at_e if 350 <= f["_days"] <= 380]
    if fy:
        return fy[0]["val"], E
    ytd = max(at_e, key=lambda f: f["_days"])
    S = _d(ytd["start"])
    prior_fy = [f for f in rows if 350 <= f["_days"] <= 380 and abs((_d(f["end"]) - S).days + 1) <= 10]
    prev_ytd = [f for f in rows if abs(f["_days"] - ytd["_days"]) <= 20
                and abs((_d(E) - _d(f["end"])).days - 365) <= 15]
    if prior_fy and prev_ytd:
        return prior_fy[0]["val"] + ytd["val"] - prev_ytd[0]["val"], E
    q = sorted([f for f in rows if 80 <= f["_days"] <= 100], key=lambda f: f["end"])   # last resort: 4 quarters
    if len(q) >= 4 and (_d(q[-1]["end"]) - _d(q[-4]["end"])).days <= 290:
        return sum(f["val"] for f in q[-4:]), q[-1]["end"]
    return None, None


def latest_instant(rows, today=None):
    rows = [f for f in rows if not f.get("start")]
    if not rows:
        return None, None
    f = max(rows, key=lambda f: f["end"])
    if today and (today - _d(f["end"])).days > STALE_DAYS:
        return None, None
    return f["val"], f["end"]


def instant_at(rows, end):
    for f in rows:
        if not f.get("start") and f["end"] == end:
            return f["val"]
    return None


def total_debt(g, end):
    """Total borrowings at balance-sheet date `end`."""
    def at(tag):
        _, rows = facts_of(g, [tag], "USD")
        return instant_at(rows, end)
    ltd = at("LongTermDebt")                              # usually includes the current portion
    if ltd is None:
        nc, cur = at("LongTermDebtNoncurrent"), at("LongTermDebtCurrent")
        ltd = (nc or 0) + (cur or 0) if (nc is not None or cur is not None) else None
    if ltd is None:
        ltd = at("DebtCurrent")
        if ltd is not None:
            ltd += at("LongTermDebtNoncurrent") or 0
    short = sum(v for v in (at("ShortTermBorrowings"), at("CommercialPaper")) if v)
    if ltd is None and not short:
        return 0.0                                        # no debt tags filed at all → treated as no borrowings
    return (ltd or 0) + short


def score_rules(m):
    """0-10 rule-based balance-sheet quality. Each rule is shown on the board."""
    s, why = 5.0, []
    if m.get("net_cash") is not None:
        if m["net_cash"] > 0: s += 2; why.append("+2 net cash")
        elif m.get("de") is not None and m["de"] > 3: s -= 2; why.append("−2 debt > 3× equity")
        elif m.get("de") is not None and m["de"] > 1.5: s -= 1; why.append("−1 debt > 1.5× equity")
    if m.get("equity") is not None and m["equity"] <= 0 and (m.get("net_cash") or 0) <= 0:
        s -= 2; why.append("−2 negative equity")
    ic = m.get("int_cover")
    if ic is not None:
        if ic > 15: s += 1; why.append("+1 interest cover > 15×")
        elif ic < 2: s -= 2; why.append("−2 interest cover < 2×")
    fm = m.get("fcf_margin")
    if fm is not None:
        if fm > 0.15: s += 1; why.append("+1 free-cash-flow margin > 15%")
        elif fm < 0: s -= 2; why.append("−2 burning cash")
    nm = m.get("net_margin")
    if nm is not None:
        if nm > 0.10: s += 1; why.append("+1 net margin > 10%")
        elif nm < 0: s -= 2; why.append("−2 loss-making")
    return max(0.0, min(10.0, s)), why


def analyse(facts, price, today):
    g = (facts.get("facts") or {}).get("us-gaap") or {}
    if not g:
        return None, "no us-gaap facts (IFRS / foreign filer)"
    m = {}
    tag, rows = facts_of(g, PREF["eps"], "USD/shares")
    eps, eps_end = ttm(rows, today)
    m["eps_ttm"] = round(eps, 3) if eps is not None else None
    m["pe"] = round(price / eps, 1) if (eps and eps > 0 and price) else None
    m["period_end"] = eps_end
    flows = {}
    for k in ("rev", "ni", "ocf", "capex", "opinc", "intexp"):
        _, rows = facts_of(g, PREF[k], "USD")
        flows[k], _ = ttm(rows, today)
    _, cash_rows = facts_of(g, PREF["cash"], "USD")
    cash, bs_end = latest_instant(cash_rows, today)
    if bs_end:
        _, sti_rows = facts_of(g, PREF["sti"], "USD")
        sti = instant_at(sti_rows, bs_end) or 0
        _, lti_rows = facts_of(g, PREF["lti"], "USD")
        sti += instant_at(lti_rows, bs_end) or 0
        _, eq_rows = facts_of(g, PREF["equity"], "USD")
        eq = instant_at(eq_rows, bs_end)
        debt = total_debt(g, bs_end)
        m.update(balance_date=bs_end, cash=cash, sti=sti, debt=debt, equity=eq,
                 net_cash=(cash or 0) + sti - debt,
                 de=round(debt / eq, 2) if (eq and eq > 0) else None)
    rev = flows["rev"]
    if rev and rev > 0:
        if flows["ocf"] is not None:
            m["fcf_margin"] = round((flows["ocf"] - (flows["capex"] or 0)) / rev, 3)
        if flows["ni"] is not None:
            m["net_margin"] = round(flows["ni"] / rev, 3)
    if flows["opinc"] is not None and flows["intexp"]:
        m["int_cover"] = round(flows["opinc"] / flows["intexp"], 1)
    if eps is None and not bs_end:
        return None, "no recent filings"
    if bs_end:
        m["score"], m["score_why"] = score_rules(m)
    return m, None


def sec_get(url):
    req = urllib.request.Request(url, headers={"User-Agent": SEC_UA, "Accept-Encoding": "identity"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode("utf-8"))


def board_tickers():
    spec = importlib.util.spec_from_file_location("up", os.path.join(ROOT, "update-prices.py"))
    up = importlib.util.module_from_spec(spec); spec.loader.exec_module(up)
    return list(dict.fromkeys(WATCH_STOCKS + list(up.PE_STOCKS)))


def main():
    only = [a for a in sys.argv[1:] if not a.startswith("-")]
    tickers = only or board_tickers()
    today = datetime.now(timezone.utc).date()
    old = {}
    if os.path.exists(OUT):
        try: old = json.load(open(OUT, encoding="utf-8")).get("tickers", {})
        except Exception: old = {}
    prices = {}
    try: prices = json.load(open(PRICES, encoding="utf-8")).get("prices", {})
    except Exception: pass
    try:
        cmap = {v["ticker"].upper(): int(v["cik_str"]) for v in sec_get("https://www.sec.gov/files/company_tickers.json").values()}
    except Exception as e:
        print(f"SEC ticker map failed ({e}) — keeping previous data/fundamentals.json"); return 0
    out, skipped = dict(old), {}
    for t in tickers:
        cik = cmap.get(t.replace(".", "-").upper())
        if not cik:
            skipped[t] = "not an SEC filer"; continue
        try:
            sub = sec_get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json"); time.sleep(0.15)
            sic = int(sub.get("sic") or 0)
            if 6000 <= sic <= 6799:
                skipped[t] = f"financial (SIC {sic}) — leverage rules don't apply"; out.pop(t, None); continue
            facts = sec_get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"); time.sleep(0.15)
            px = (prices.get(t) or [None])[-1]
            m, why = analyse(facts, px, today)
            if not m:
                skipped[t] = why; out.pop(t, None); continue
            m.update(cik=cik, name=facts.get("entityName"), sic=sic,
                     link=f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={cik}&type=10-&dateb=&owner=include&count=40")
            out[t] = m
            print(f"  {t:6} P/E {m.get('pe')}  EPS {m.get('eps_ttm')}  score {m.get('score')}  ({m.get('period_end')})")
        except Exception as e:
            print(f"  {t:6} FAILED {e} — keeping previous entry")
    payload = {"updated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
               "source": "SEC EDGAR XBRL company facts (10-K/10-Q filings)",
               "score_rules": "start 5; +2 net cash, −1 debt>1.5×equity, −2 debt>3×equity, −2 negative equity; "
                              "+1 interest cover>15×, −2 <2×; +1 FCF margin>15%, −2 burning cash; +1 net margin>10%, −2 loss-making; clamp 0-10",
               "tickers": out, "skipped": skipped}
    tmp = OUT + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f: json.dump(payload, f, separators=(",", ":"))
    os.replace(tmp, OUT)
    print(f"Wrote {OUT}: {len(out)} tickers from filings, {len(skipped)} skipped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
