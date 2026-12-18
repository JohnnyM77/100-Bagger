"""Point-in-time checklist (scanner/history.py) on a hand-built EODHD record."""

import pytest

from scanner.checklist import load_config
from scanner.history import as_of, history, price_on_or_after, pricing_date
from tests.test_checklist import _record

CFG = load_config()


def _prices():
    return [{"date": "2024-08-28", "close": 9.0}, {"date": "2024-08-29", "close": 10.0},
            {"date": "2025-08-29", "close": 14.0}]


def test_as_of_drops_later_years_and_prices_the_record():
    rec = as_of(_record(), "2024-06-30", 10.0, "2024-08-29")
    years = rec["Financials"]["Income_Statement"]["yearly"]
    assert max(years) == "2024-06-30"
    # FY2024 EPS = 22 / 100 shares = 0.22 -> PE 10 / 0.22
    assert rec["Valuation"]["TrailingPE"] == pytest.approx(45.45, abs=0.01)
    # ROE = 22 / avg(135, 160)
    assert rec["Highlights"]["ReturnOnEquityTTM"] == pytest.approx(22 / 147.5)
    assert rec["Highlights"]["MarketCapitalization"] == pytest.approx(1000.0)
    assert rec["Highlights"]["PEGRatio"] is None


def test_price_is_first_close_after_results_lag():
    assert pricing_date("2024-06-30") == "2024-08-29"
    assert price_on_or_after(_prices(), "2024-08-29") == ("2024-08-29", 10.0)
    assert price_on_or_after(_prices(), "2026-01-01") is None


def test_history_scores_each_year_without_future_data():
    rows = history("TST.AU", _record(), _prices(), [{"date": "2024-08-29", "close": 0.65}], CFG, years=2)
    assert [fy for fy, _, _ in rows] == ["2024-06-30", "2025-06-30"]
    fy24 = rows[0][2]
    assert fy24.metrics["sales_cagr"].basis.endswith("FY2024 (3y)")
    assert fy24.metrics["pe_discount"].value is None   # no peer history: n/a, never guessed


def test_history_json_gives_points_out_of_27_per_year():
    from scanner.history import history_json
    rows = history("TST.AU", _record(), _prices(), [{"date": "2024-08-29", "close": 0.65}], CFG, years=2)
    doc = history_json({"TST.AU": rows})
    years = doc["tickers"]["ASX:TST"]
    assert [y["fy"] for y in years] == ["2024", "2025"]
    assert all(y["max_points"] == 27 for y in years)
    assert years[0]["points"] == rows[0][2].points


def test_history_json_carries_each_line_per_year_for_charts():
    from scanner.history import history_json
    rows = history("TST.AU", _record(), _prices(), [{"date": "2024-08-29", "close": 0.65}], CFG, years=1)
    y = history_json({"TST.AU": rows})["tickers"]["ASX:TST"][0]
    assert y["metrics"]["roe"]["value"] == pytest.approx(22 / 147.5 * 100, abs=0.01)
    assert y["metrics"]["pe_discount"] == {"value": None, "grade": None}
    assert y["pe"] == pytest.approx(10 / 0.22, abs=0.01)
