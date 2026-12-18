"""
history.py — how a company's 100x-checklist score changed year by year.

For each of the last N fiscal years, rebuild the EODHD fundamentals record as
it stood when that year's results were out (financial rows up to that year
only), price it on the first trading day at least ``RESULTS_LAG_DAYS`` after
the year end, and grade it with the same ``checklist.build`` as today.

Usage:
    python -m scanner.history --ticker OCL --ticker TNE --years 5
    python -m scanner.history --watchlist FILE --json OUT.json   # for the dashboard chart

All inputs are EODHD (see CLAUDE.md). Point-in-time differences from the live
checklist, each stated on the output:
  - ROE = that FY's netIncome / average of that FY's and the prior FY's equity
    (the live card uses EODHD's ReturnOnEquityTTM, which only exists for today).
  - Trailing PE = price / (netIncome / balance-sheet shares) for that FY.
  - PEG = that PE / historical EPS CAGR (no forward PEG is kept for past dates).
  - Analysts = the EODHD Earnings.Trend current-year row on or before the
    pricing date's year (approximate: the row holds its latest count).
  - PE discount to sector peers is n/a: peers' past PEs are not fetched.
"""

from __future__ import annotations

import argparse
import copy
import datetime as dt
from typing import Optional

from . import eodhd
from .checklist import QUANT_ORDER, CompanyChecklist, _yearly, build, load_config
from .eodhd import num

RESULTS_LAG_DAYS = 60   # ASX: full-year results are due within 2 months


def fiscal_years(f: dict, n: int) -> list[str]:
    """The last ``n`` fiscal-year end dates in the income statement, oldest first."""
    return [d for d, _ in _yearly(f, "Income_Statement")][-n:]


def price_on_or_after(rows: list[dict], date: str) -> Optional[tuple[str, float]]:
    """First EODHD EOD close on or after ``date`` (rows sorted oldest first)."""
    for r in rows:
        if str(r.get("date")) >= date:
            px = num(r.get("close"))
            if px and px > 0:
                return str(r["date"]), px
    return None


def pricing_date(fy_end: str) -> str:
    return (dt.date.fromisoformat(fy_end) + dt.timedelta(days=RESULTS_LAG_DAYS)).isoformat()


def as_of(f: dict, fy_end: str, price: Optional[float], price_date: str) -> dict:
    """The EODHD record cut back to what was known once FY ``fy_end`` was reported."""
    rec = copy.deepcopy(f)
    fin = rec.get("Financials") or {}
    for st in ("Income_Statement", "Balance_Sheet", "Cash_Flow"):
        sec = fin.get(st) or {}
        sec["yearly"] = {k: v for k, v in (sec.get("yearly") or {}).items() if str(k)[:10] <= fy_end}
        sec["quarterly"] = {}

    inc = dict(_yearly(rec, "Income_Statement"))
    bs = _yearly(rec, "Balance_Sheet")
    bs_now = dict(bs).get(fy_end) or {}
    ni = num((inc.get(fy_end) or {}).get("netIncome"))
    shares = num(bs_now.get("commonStockSharesOutstanding"))
    eqs = [num(r.get("totalStockholderEquity")) for _, r in bs[-2:]]
    eqs = [e for e in eqs if e is not None]

    roe = ni / (sum(eqs) / len(eqs)) if ni is not None and eqs and sum(eqs) > 0 else None
    eps = ni / shares if ni is not None and shares else None
    pe = price / eps if price and eps and eps > 0 else None
    mcap = price * shares if price and shares else None

    rec["Highlights"] = {"ReturnOnEquityTTM": roe, "MarketCapitalization": mcap,
                         "PEGRatio": None, "PERatio": pe}
    rec["Valuation"] = {"TrailingPE": pe}
    rec["AnalystRatings"] = "NA"
    cutoff = (dt.date.fromisoformat(price_date) + dt.timedelta(days=366)).isoformat()
    trend = ((rec.get("Earnings") or {}).get("Trend")) or {}
    rec.setdefault("Earnings", {})["Trend"] = {k: v for k, v in trend.items()
                                               if isinstance(v, dict) and str(v.get("date")) <= cutoff}
    rec.setdefault("General", {})["UpdatedAt"] = price_date
    return rec


def history(sym: str, f: dict, prices: list[dict], fx: list[dict], cfg: dict,
            years: int = 5) -> list[tuple[str, Optional[str], CompanyChecklist]]:
    """[(fy_end, pricing date or None, checklist)] for the last ``years`` FYs."""
    out = []
    for fy in fiscal_years(f, years):
        want = pricing_date(fy)
        px = price_on_or_after(prices, want)
        fxr = price_on_or_after(fx, want)
        rec = as_of(f, fy, px[1] if px else None, px[0] if px else want)
        cl = build(sym, rec, cfg, aud_usd=fxr[1] if fxr else None,
                   fx_asof=fxr[0] if fxr else "")
        out.append((fy, px[0] if px else None, cl))
    return out


def render(sym: str, rows: list[tuple[str, Optional[str], CompanyChecklist]]) -> str:
    short = {"sales_cagr": "Sales", "gross_margin": "GM", "eps_cagr": "EPS", "roe": "ROE",
             "roic": "ROIC", "analysts": "Anl", "pe_discount": "PE disc", "peg": "PEG",
             "market_cap_usd_bn": "US$bn"}
    name = rows[-1][2].name if rows else sym
    lines = [f"### {eodhd.display_ticker(sym)} — {name}", "",
             "| FY | Priced | Score | PE | " + " | ".join(short[k] for k in QUANT_ORDER) + " |",
             "|" + "---|" * (4 + len(QUANT_ORDER))]
    for fy, pdate, cl in rows:
        pct = f"{cl.pct:.0f}%" if cl.pct is not None else "n/a"
        pe = f"{cl.trailing_pe:.1f}" if cl.trailing_pe else "n/a"
        cells = [f"{cl.metrics[k].grade or 'n/a'} {cl.metrics[k].display}" for k in QUANT_ORDER]
        lines.append(f"| FY{fy[:4]} | {pdate or 'no price'} | {cl.points}/{cl.max_points} ({pct}) | {pe} | "
                     + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def history_json(results: dict[str, list[tuple[str, Optional[str], CompanyChecklist]]]) -> dict:
    """Year-by-year scores per ticker for a dashboard chart (scores only)."""
    import datetime as _dt
    out = {}
    for sym, rows in results.items():
        out[eodhd.display_ticker(sym)] = [
            {"fy": fy[:4], "fy_end": fy, "priced": pdate, "points": cl.points,
             "max_points": cl.max_points, "scored": len(cl.scored),
             "pe": round(cl.trailing_pe, 2) if cl.trailing_pe else None,
             "metrics": {k: {"value": round(cl.metrics[k].value, 4) if cl.metrics[k].value is not None else None,
                             "grade": cl.metrics[k].grade} for k in QUANT_ORDER}}
            for fy, pdate, cl in rows
        ]
    return {"source": eodhd.SOURCE, "run_date": _dt.date.today().isoformat(),
            "note": "Each year re-scored as known ~60 days after year end; "
                    "PE discount to peers is n/a (0 points) in past years.",
            "tickers": out}


def main() -> None:
    ap = argparse.ArgumentParser(description="100x checklist, year by year (EODHD data only).")
    ap.add_argument("--ticker", action="append", default=[])
    ap.add_argument("--watchlist", help="Every ticker in this watchlist YAML (tickers: [...])")
    ap.add_argument("--years", type=int, default=5)
    ap.add_argument("--json", help="Also write the yearly scores as JSON here")
    args = ap.parse_args()
    if not eodhd.is_configured():
        raise SystemExit("EODHD_API_TOKEN is not set. This bot only uses EODHD data — refusing to run without it.")
    tickers = list(args.ticker)
    if args.watchlist:
        from .hunt import load_watchlist
        tickers += load_watchlist(args.watchlist)
    if not tickers:
        raise SystemExit("Give --ticker or --watchlist.")
    cfg = load_config()
    fx = eodhd.eod("AUDUSD.FOREX", start="2010-01-01")
    results = {}
    for t in tickers:
        sym = eodhd.symbol(t)
        try:
            f = eodhd.fundamentals(sym)
            prices = eodhd.eod(sym, start="2010-01-01")
        except eodhd.EODHDError as exc:
            print(f"{sym}: {exc}")
            continue
        results[sym] = history(sym, f, prices, fx, cfg, args.years)
        print(render(sym, results[sym]))
    if args.json:
        from pathlib import Path
        import json
        out = Path(args.json)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(history_json(results), indent=2), encoding="utf-8")
        print(f"  JSON: {out}")


if __name__ == "__main__":
    main()
