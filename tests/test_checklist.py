"""Checklist maths on a hand-built EODHD-shaped record (no network)."""

import pytest

from scanner import eodhd
from scanner.checklist import build, grade, load_config, sector_medians

CFG = load_config()


def _record():
    years = {
        "2021-06-30": (100.0, 60.0, 10.0, 20.0, 15.0, 4.0, 100.0, 100.0, 40.0, 10.0),
        "2022-06-30": (125.0, 75.0, 13.0, 25.0, 19.0, 5.0, 115.0, 100.0, 40.0, 12.0),
        "2023-06-30": (160.0, 96.0, 17.0, 32.0, 24.0, 6.0, 135.0, 100.0, 40.0, 15.0),
        "2024-06-30": (200.0, 120.0, 22.0, 40.0, 30.0, 7.5, 160.0, 100.0, 40.0, 18.0),
        "2025-06-30": (250.0, 150.0, 28.0, 50.0, 38.0, 9.5, 190.0, 100.0, 40.0, 20.0),
    }
    inc, bs, cf = {}, {}, {}
    for d, (rev, gp, ni, op, pre, tax, eq, sh, debt, cash) in years.items():
        inc[d] = {"date": d, "totalRevenue": str(rev), "grossProfit": str(gp), "netIncome": str(ni),
                  "operatingIncome": str(op), "incomeBeforeTax": str(pre), "incomeTaxExpense": str(tax)}
        bs[d] = {"date": d, "totalStockholderEquity": str(eq), "commonStockSharesOutstanding": str(sh),
                 "shortLongTermDebtTotal": str(debt), "cashAndShortTermInvestments": str(cash)}
        cf[d] = {"date": d, "freeCashFlow": str(ni)}
    return {
        "General": {"Name": "Test Co", "Sector": "Industrials", "CurrencyCode": "AUD",
                    "FiscalYearEnd": "June", "Officers": {"0": {"Name": "A Founder", "Title": "Founder & CEO"}}},
        "Highlights": {"MarketCapitalization": 500e6, "ReturnOnEquityTTM": 0.18, "PEGRatio": None},
        "Valuation": {"TrailingPE": 10.0},
        "SharesStats": {"PercentInsiders": 30.0},
        "AnalystRatings": "NA",
        "Financials": {"Income_Statement": {"yearly": inc}, "Balance_Sheet": {"yearly": bs},
                       "Cash_Flow": {"yearly": cf}},
    }


def test_grade_bands_follow_article():
    r = CFG["criteria"]["sales_cagr"]
    assert grade(9.9, r) == "Yikes"
    assert grade(12, r) == "Meh"
    assert grade(20, r) == "Good"
    assert grade(30, r) == "Great"
    assert grade(None, r) is None
    a = CFG["criteria"]["analysts"]
    assert [grade(x, a) for x in (0, 3, 7, 12)] == ["Great", "Good", "Meh", "Yikes"]


def test_build_from_eodhd_record():
    cl = build("TST.AU", _record(), CFG, aud_usd=0.65, fx_asof="2026-11-10",
               sector_median_pe=20.0, peer_count=8)
    m = cl.metrics
    assert m["sales_cagr"].value == pytest.approx(25.7, abs=0.1)   # 100 -> 250 over 4y
    assert m["gross_margin"].value == pytest.approx(60.0)
    assert m["eps_cagr"].value == pytest.approx(29.4, abs=0.1)     # 0.10 -> 0.28 over 4y
    assert m["roe"].value == pytest.approx(18.0)
    assert m["pe_discount"].value == pytest.approx(50.0)
    assert m["market_cap_usd_bn"].value == pytest.approx(0.325)
    assert m["peg"].basis.startswith("trailing PE")
    # No analyst record in EODHD -> n/a, not 0.
    assert m["analysts"].value is None and m["analysts"].grade is None
    assert len(cl.scored) == 8
    assert "Founder" in cl.evidence["founder_led"]


def test_missing_data_is_na_never_guessed():
    rec = _record()
    rec["Financials"] = {}
    rec["Highlights"] = {}
    rec["Valuation"] = {}
    cl = build("TST.AU", rec, CFG)
    for key in ("sales_cagr", "gross_margin", "eps_cagr", "roe", "roic", "pe_discount", "peg",
                "market_cap_usd_bn"):
        assert cl.metrics[key].value is None, key
        assert cl.metrics[key].display == "n/a"
    assert cl.points == 0 and cl.max_points == 27


def test_negative_start_eps_gives_no_cagr():
    rec = _record()
    rec["Financials"]["Income_Statement"]["yearly"]["2021-06-30"]["netIncome"] = "-5"
    cl = build("TST.AU", rec, CFG)
    # Start year is negative -> CAGR undefined, reported as n/a with the reason.
    assert cl.metrics["eps_cagr"].value is None
    assert "undefined" in cl.metrics["eps_cagr"].basis


def test_sector_medians_need_enough_peers():
    pes = [("A", 10.0), ("A", 20.0), ("A", 30.0), ("B", 5.0), ("A", None)]
    assert sector_medians(pes, 3) == {"A": (20.0, 3)}


def test_symbol_mapping():
    assert eodhd.symbol("KPG") == "KPG.AU"
    assert eodhd.symbol("KPG.AX") == "KPG.AU"
    assert eodhd.symbol("ASX:KPG") == "KPG.AU"
    with pytest.raises(eodhd.EODHDNotCovered):
        eodhd.symbol("D05.SI")


def test_out_of_range_gross_margin_is_na():
    rec = _record()
    rec["Financials"]["Income_Statement"]["yearly"]["2025-06-30"]["grossProfit"] = "8000"
    cl = build("TST.AU", rec, CFG)
    assert cl.metrics["gross_margin"].value is None
    assert "outside 0–100%" in cl.metrics["gross_margin"].basis


def test_roic_not_graded_when_invested_capital_is_tiny():
    rec = _record()
    for row in rec["Financials"]["Balance_Sheet"]["yearly"].values():
        row["totalAssets"] = "100000"
    cl = build("TST.AU", rec, CFG)
    assert cl.metrics["roic"].value is None
    assert "not meaningful" in cl.metrics["roic"].basis


def test_opportunity_ranking_prefers_quality_and_skips_thin_data():
    from scanner.opportunity import rank_opportunities
    good = build("GOOD.AU", _record(), CFG, aud_usd=0.65, sector_median_pe=20.0, peer_count=8)
    thin = _record()
    thin["Financials"] = {}
    thin_cl = build("THIN.AU", thin, CFG, aud_usd=0.65, sector_median_pe=20.0, peer_count=8)
    opps, skipped = rank_opportunities([thin_cl, good])
    assert [o.checklist.symbol for o in opps] == ["GOOD.AU"]
    assert "THIN.AU" in skipped
    o = opps[0]
    assert 0 < o.score <= 100 and o.bucket.startswith("Quality")


def test_gross_margin_ignores_eodhd_cost_reclassification():
    # Dec 2026: EODHD's FY2026 rows for TNE/MP1/NXT put operating costs in
    # costOfRevenue (TNE 86% -> 42%). A drop that big uses the prior year, labelled.
    rec = _record()
    rec["Financials"]["Income_Statement"]["yearly"]["2025-06-30"]["grossProfit"] = "10"
    cl = build("TST.AU", rec, CFG)
    m = cl.metrics["gross_margin"]
    assert m.value == pytest.approx(60.0)          # FY2024: 120 / 200
    assert "reclassification" in m.basis and "FY2025 shows 4%" in m.basis


def test_gross_margin_small_drop_is_kept():
    rec = _record()
    rec["Financials"]["Income_Statement"]["yearly"]["2025-06-30"]["grossProfit"] = "125"
    cl = build("TST.AU", rec, CFG)
    assert cl.metrics["gross_margin"].value == pytest.approx(50.0)


def test_asx_analyst_count_comes_from_earnings_trend():
    # ASX records have AnalystRatings "NA" but Earnings.Trend carries counts.
    rec = _record()
    rec["Earnings"] = {"Trend": {
        "2024-06-30": {"date": "2024-06-30", "period": "0y", "earningsEstimateNumberOfAnalysts": "9.0000"},
        "2025-06-30": {"date": "2025-06-30", "period": "0y", "earningsEstimateNumberOfAnalysts": "3.0000"},
        "2026-06-30": {"date": "2026-06-30", "period": "+1y", "earningsEstimateNumberOfAnalysts": "2.0000"},
    }}
    m = build("TST.AU", rec, CFG).metrics["analysts"]
    assert m.value == 3 and m.grade == "Good"
    assert "Earnings.Trend FY2025" in m.basis


def test_watchlist_yaml_loads_tickers(tmp_path):
    from scanner.hunt import load_watchlist
    p = tmp_path / "w.yaml"
    p.write_text("name: X\ntickers:\n  - TNE.AX\n  - OCL.AX\n", encoding="utf-8")
    assert load_watchlist(str(p)) == ["TNE.AX", "OCL.AX"]
    assert [eodhd.symbol(t) for t in load_watchlist(str(p))] == ["TNE.AU", "OCL.AU"]


def test_repo_watchlist_parses():
    from pathlib import Path
    from scanner.hunt import load_watchlist
    path = Path(__file__).resolve().parents[1] / "watchlists" / "aussie_tech.yaml"
    assert len(load_watchlist(str(path))) == 25


def test_zero_analysts_in_earnings_trend_is_not_data():
    # PME FY2024: EODHD's Trend row held 0.0000 placeholders, which graded
    # "Great: 0 analysts" for a stock with 13+ analysts.
    rec = _record()
    rec["Earnings"] = {"Trend": {
        "2024-06-30": {"date": "2024-06-30", "period": "0y", "earningsEstimateNumberOfAnalysts": "13.0000"},
        "2025-06-30": {"date": "2025-06-30", "period": "0y", "earningsEstimateNumberOfAnalysts": "0.0000",
                       "revenueEstimateNumberOfAnalysts": "0.00"},
    }}
    m = build("TST.AU", rec, CFG).metrics["analysts"]
    assert m.value == 13 and "FY2024" in m.basis


def test_watchlist_json_is_ranked_and_carries_grades_only():
    from scanner.hunt import watchlist_json
    good = build("AAA.AU", _record(), CFG, aud_usd=0.65, sector_median_pe=20.0, peer_count=8)
    thin = _record()
    thin["Financials"] = {}
    weak = build("BBB.AU", thin, CFG)
    doc = watchlist_json([good, weak], "Test list")
    assert doc["watchlist"] == "Test list" and doc["source"] == "EODHD"
    assert [r["ticker"] for r in doc["rows"]] == ["ASX:AAA", "ASX:BBB"]
    row = doc["rows"][0]
    assert row["rank"] == 1 and row["points"] == good.points
    assert row["metrics"]["sales_cagr"]["grade"] == good.metrics["sales_cagr"].grade
    assert doc["rows"][1]["metrics"]["sales_cagr"]["display"] == "n/a"


def test_missing_lines_score_zero_out_of_27_not_a_smaller_total():
    # 18 Dec 2026: DOC/EDU/AFL had no EPS growth, PE or PEG and were scored
    # out of 15-18, which ranked them above OCL scored out of 27. JM: a line
    # with no figure scores 0, and everyone is marked out of 27.
    rec = _record()
    rec["Financials"]["Income_Statement"]["yearly"]["2021-06-30"]["netIncome"] = "-5"
    cl = build("TST.AU", rec, CFG)
    assert cl.metrics["eps_cagr"].grade is None and cl.metrics["eps_cagr"].display == "n/a"
    assert cl.max_points == 27
    assert cl.pct == pytest.approx(100.0 * cl.points / 27)


def test_ranking_is_by_points_out_of_the_same_total():
    from scanner.hunt import rank
    full = build("AAA.AU", _record(), CFG, aud_usd=0.65, sector_median_pe=20.0, peer_count=8)
    thin = _record()
    for k in ("Valuation", "Highlights"):
        thin[k] = {}
    few = build("BBB.AU", thin, CFG)
    assert full.points > few.points
    assert [c.symbol for c in rank([few, full], 0)] == ["AAA.AU", "BBB.AU"]
