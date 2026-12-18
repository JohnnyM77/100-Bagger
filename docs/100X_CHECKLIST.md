# The 100x checklist, as the bot computes it

Source: *How to hunt for 100-baggers, an investment check-list* (Kevin,
100 Bagger Hunting, Sep 2023), based on Christopher Mayer's *100 Baggers*.
The article's message is **buy right, then hold on**. This bot handles the
"buy right" filter. Holding on is up to you.

Each line is graded **Yikes / Meh / Good / Great** (0 / 1 / 2 / 3 points).
Thresholds are in `config/checklist.yaml`. All inputs come from EODHD. If
EODHD has no figure, the line shows **n/a** and scores 0. Every company is
marked out of the same 27 points (9 lines x 3), whatever it is missing (see CLAUDE.md).

| # | Criterion | Yikes | Meh | Good | Great | How the bot gets it (EODHD) |
|---|---|---|---|---|---|---|
| 1 | Sales growth CAGR | <10% | 10–15% | >15% | >25% | `Financials.Income_Statement.yearly.totalRevenue`, CAGR over up to 10 FYs (at least 3) |
| 2 | Gross margin | <20% | 20–50% | >50% | >70% | latest FY `grossProfit / totalRevenue`. If that is more than 25 points below the year before, EODHD has usually reclassified costs (seen Dec 2026 on TNE, MP1, NXT, SEK), so the prior FY is graded and the card says why |
| 3 | EPS growth | <5% | 5–10% | >10% | >20% | EPS = `netIncome / commonStockSharesOutstanding` per FY, CAGR over up to 5 FYs (at least 3); n/a if either end is ≤ 0 |
| 4 | Return on equity | <5% | 5–15% | >15% | >25% | `Highlights.ReturnOnEquityTTM` |
| 5 | Return on invested capital | <5% | 5–15% | >15% | >25% | latest FY `operatingIncome × (1 − reported tax rate)` / average of (`totalStockholderEquity + shortLongTermDebtTotal − cashAndShortTermInvestments`) for the last 2 FYs |
| 6 | Sound capital allocation | No | Sort of | Yes | Holy | **judgement**. Evidence shown: 5-yr share-count change, FCF history |
| 7 | Incentives aligned | None | Sort of | Yes | Holy S& | **judgement**. Evidence shown: `SharesStats.PercentInsiders`, founder among `General.Officers` |
| 8 | Long-term moat | None | Sort of | Yes | Holy S& | **judgement**. Use #2 and #5 as clues |
| 9 | Number of analysts | >10 | 5–10 | <5 | 0 | sum of `AnalystRatings` StrongBuy…StrongSell; ASX records are usually `"NA"`, so then `Earnings.Trend` latest current-year (`0y`) `earningsEstimateNumberOfAnalysts`; n/a if neither |
| 10 | Great work culture | To avoid | OK | Unique | Cult-like | **judgement**. No data |
| 11 | Discount to median PE | <15% | >15% | >30% | >50% | `Valuation.TrailingPE` vs median trailing PE of positive-PE sector peers in the same hunt (min 5 peers) |
| 12 | PEG ratio | >2 | 1–2 | <1 | <0.7 | `Highlights.PEGRatio` (forward). If EODHD has none: trailing PE ÷ EPS CAGR (#3), labelled as trailing |
| 13 | Small market cap (US$bn) | >10 | 5–10 | <5 | <1 | `Highlights.MarketCapitalization` × EODHD `AUDUSD.FOREX` |

## How the search engine works (`python -m scanner.hunt`)

1. **EODHD screener**: every ASX stock with market cap A$20m–A$15bn and
   positive EPS. Energy and Basic Materials are excluded by default, because
   the article warns that resources flood high-ROE screens. So are funds/LICs,
   banks, lenders, insurers and REITs: their "revenue" is investment gains or
   interest, and the first live run had LICs at 3,000% gross margin. Average
   daily value traded must be at least A$20k.
2. **EODHD fundamentals** for each survivor (cached 7 days).
3. **Grade** the 9 quantitative lines. A company needs data on at least 6 of
   them to be ranked. Ranking is by points out of 27; an n/a line scores 0.
4. **Opportunity ranking** (`scanner/opportunity.py`): Quality = average
   grade on lines 1–5; Price = average grade on lines 11–13 (n/a counts as 0); score =
   60% quality + 40% price, scaled to 100. A company needs quality ≥ 1.8/3,
   at least 4 quality and 2 price lines with EODHD data. Buckets: *Quality at
   a cheap price* / *at a fair price* / *priced for it — watchlist*. The top
   30 also get their EODHD share price and distance from the 52-week high.
5. **Report**: a PDF (ranked opportunities, a full checklist card for each
   of the top 10, appendix of every company scored) attached to a short
   email, plus JSON and Markdown in `scanner/data/outputs/`.

Use `python -m scanner.hunt --ticker KPG --ticker XYZ` to run the checklist on
any ASX names you already have in mind, or
`python -m scanner.hunt --watchlist watchlists/aussie_tech.yaml` to rank a whole
watchlist (league table, most points out of 27 first, then a card each).
A watchlist file is a YAML `tickers:` list, the same shape as the
Reporting-Agent watchlists. Neither mode sends an email. Add
`--json out.json` to the watchlist run to also write the ranked list as JSON
(scores and grades only); Reporting-Agent's dashboard reads that file.

## Year by year (`python -m scanner.history`)

`python -m scanner.history --ticker OCL --ticker TNE --years 5` re-scores each of
the last 5 fiscal years as it looked when that year's results were out: only
the financial rows up to that year, priced at the first EODHD close at least
60 days after the year end, FX at the same date. ROE is that year's net income
over average equity, PE is price over that year's EPS, PEG is that PE over the
historical EPS CAGR, and the analyst count is EODHD's estimate row for that
year. Line 11 (PE discount to peers) is n/a, because peers' past PEs are not
fetched, so it scores 0 in past years.
`--watchlist FILE --json OUT` does every ticker in a watchlist and writes the
yearly points (out of 27) for the Reporting-Agent dashboard chart.

## Caveats (in keeping with the article)

- This is a filter, not a verdict. The article itself says luck is a factor,
  and that quality plus cheapness is rare. Expect the top of the list to need
  real research.
- EODHD's standardised `grossProfit` can differ from a company's own
  definition, especially for services businesses. Check the annual report
  before relying on #2.
- A gross margin outside 0–100%, or ROIC where invested capital is under 5%
  of total assets, is shown as n/a with the reason, never graded.
- Every company is scored out of 27, so a line EODHD can't fill (no
  earnings history, no PE peers) costs the company those points. A young or
  loss-making company ranks lower for it, by design (JM, 18 Dec 2026).
- Small ASX companies often have no EODHD analyst or PEG record, so lines 9
  and 12 are frequently n/a. That is reported honestly, not filled in.
