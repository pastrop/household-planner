"""Household check (H1) on fixed data: no network.

The fixed calendar-year returns, yields and fund weights are the Yahoo figures
used for the made-up example in review/HOUSEHOLD_PLAN.md section 3, so the
example's numbers must come out exactly: mix 80.0/15.0/5.0 and 80.3/13.9/5.8,
AAPL 16.5% of your money, 2008 -32.2%, yearly tax $1,571.
"""
import datetime as dt
import json
import os

import pandas as pd
import pytest

from household import __main__ as cli
from household import check, classify, importer, render, schema, tax
from household.market import StaticMarket

TODAY = dt.date(2026, 12, 5)
EXAMPLE = os.path.join(os.path.dirname(__file__), "..", "household", "examples",
                       "example_household.json")

# Calendar-year total returns (Yahoo, adjusted closes).
RETURNS = {
    2008: dict(AAPL=-.5691, MSFT=-.4439, SPY=-.368, QQQ=-.4173, BND=.0686, SHV=.0284,
               VFIAX=-.3697, VBTLX=.0519, XLK=-.4187, VOX=-.4377, EFA=-.4108, AGG=.0794,
               VFORX=-.3410, VTI=-.3698),
    2020: dict(AAPL=.8231, MSFT=.4253, VOO=.1832, SPY=.1837, QQQ=.4841, BND=.0772, SHV=.0081,
               VFIAX=.1832, VBTLX=.0773, META=.3309, XLK=.4361, VOX=.2367, EFA=.0786,
               AGG=.0748, VFORX=.1662, VTI=.2095),
    2022: dict(AAPL=-.264, MSFT=-.2802, VOO=-.1817, SPY=-.1818, QQQ=-.3258, BND=-.1311,
               SHV=.0094, VFIAX=-.1816, VBTLX=-.1316, META=-.6422, XLK=-.2780, VOX=-.3913,
               EFA=-.1431, AGG=-.1302, VFORX=-.1697, VTI=-.1951),
}
FIRST = {"VOO": "2010-09-09", "META": "2012-05-18", "VUSXX": "2023-04-03"}

TOP_SP500 = {"NVDA": .075, "AAPL": .077, "MSFT": .0593, "AMZN": .039, "META": .028,
             "AVGO": .025, "GOOGL": .022, "GOOG": .018, "TSLA": .02, "BRK-B": .016}
TOP_NDX = {"NVDA": .09, "AAPL": .088, "MSFT": .0616, "AMZN": .055, "AVGO": .05,
           "META": .035, "GOOGL": .03, "GOOG": .028, "TSLA": .03, "NFLX": .02}

META = {
    "AAPL": dict(quote_type="EQUITY", name="Apple Inc.", sector="Technology",
                 country="United States", exchange="NMS", market_cap=3.8e12, **{"yield": .0031}),
    "MSFT": dict(quote_type="EQUITY", name="Microsoft Corporation", sector="Technology",
                 country="United States", exchange="NMS", market_cap=3.6e12, **{"yield": .0087}),
    "META": dict(quote_type="EQUITY", name="Meta Platforms, Inc.", sector="Communication Services",
                 country="United States", exchange="NMS", market_cap=1.6e12, **{"yield": .003}),
    "ORCL": dict(quote_type="EQUITY", name="Oracle Corporation", sector="Technology",
                 country="United States", exchange="NYQ", market_cap=6.0e11, **{"yield": .009}),
    "ASML": dict(quote_type="EQUITY", name="ASML Holding N.V.", sector="Technology",
                 country="Netherlands", exchange="NMS", market_cap=3.0e11, **{"yield": .009}),
    "BRK-B": dict(quote_type="EQUITY", name="Berkshire Hathaway Inc.", sector="Financial Services",
                  country="United States", exchange="NYQ", market_cap=1.0e12, **{"yield": 0.0}),
    "VOO": dict(quote_type="ETF", name="Vanguard S&P 500 ETF", category="Large Blend",
                top_holdings=TOP_SP500, **{"yield": .011}),
    "QQQ": dict(quote_type="ETF", name="Invesco QQQ Trust, Series 1", category="Large Growth",
                top_holdings=TOP_NDX, **{"yield": .0047}),
    "BND": dict(quote_type="ETF", name="Vanguard Total Bond Market Index Fund",
                category="Intermediate Core Bond", **{"yield": .0414}),
    "SHV": dict(quote_type="ETF", name="iShares Short Treasury Bond ETF",
                category="Ultrashort Bond", **{"yield": .042}),
    "VGIT": dict(quote_type="ETF", name="Vanguard Intermediate-Term Treasury Index Fund ETF Shares",
                 category="Intermediate Government", **{"yield": .039}),
    "VTEB": dict(quote_type="ETF", name="Vanguard Tax-Exempt Bond Index Fund ETF Shares",
                 category="Muni National Interm", **{"yield": .031}),
    "JEPI": dict(quote_type="ETF", name="JPMorgan Equity Premium Income ETF",
                 category="Derivative Income", **{"yield": .080}),
    "VUSXX": dict(quote_type="MONEYMARKET", name="Vanguard Treasury Money Market Fund",
                  category=None, **{"yield": .041}),
    "VMFXX": dict(quote_type="MONEYMARKET", name="Vanguard Federal Money Market Fund",
                  category=None, **{"yield": .040}),
    "VFIAX": dict(quote_type="MUTUALFUND", name="Vanguard 500 Index Fund Admiral Shares",
                  category="Large Blend", top_holdings=TOP_SP500, **{"yield": .0109}),
    "VBTLX": dict(quote_type="MUTUALFUND", name="Vanguard Total Bond Market Index Fund Admiral Shares",
                  category="Intermediate Core Bond", **{"yield": .0419}),
    "FCNTX": dict(quote_type="MUTUALFUND", name="Fidelity Contrafund", category="Large Growth",
                  **{"yield": .0}),
    "NOCAT": dict(quote_type="MUTUALFUND", name="Some Active Stock Fund", category=None,
                  asset_classes={"stockPosition": .96, "cashPosition": .02, "otherPosition": .02},
                  **{"yield": .0}),
    "NOCATI": dict(quote_type="MUTUALFUND", name="Some International Growth Fund", category=None,
                   asset_classes={"stockPosition": 1.0}, **{"yield": .0}),
    "VFORX": dict(quote_type="MUTUALFUND", name="Vanguard Target Retirement 2040 Fund",
                  category="Target-Date 2040",
                  asset_classes={"stockPosition": .727, "bondPosition": .249, "cashPosition": .024},
                  **{"yield": .022}),
    "VTTSX": dict(quote_type="MUTUALFUND", name="Vanguard Target Retirement 2060 Fund",
                  category="Target-Date 2060",
                  asset_classes={"stockPosition": .9, "bondPosition": .09, "cashPosition": .01},
                  **{"yield": .02}),
}
CHAINS = {"VOO": ("SPY", "IVV", "VOO"), "BND": ("AGG", "BND"), "QQQ": ("QQQ",)}


def make_prices(first: dict[str, str] | None = None) -> pd.DataFrame:
    """Year-end closes that reproduce RETURNS, plus a last close on 2026-12-04.
    ``first``: each ticker's first trading day, if later than 2007."""
    first = FIRST if first is None else first
    tickers = sorted({t for y in RETURNS.values() for t in y} | set(first))
    rows: dict[pd.Timestamp, dict[str, float]] = {}
    for t in tickers:
        start = pd.Timestamp(first.get(t, "2007-01-01"))
        pts = {pd.Timestamp("2007-12-31"): 100.0}
        for y in (2008, 2020, 2022):
            r = RETURNS[y].get(t)
            if r is None:
                continue
            pts[pd.Timestamp(f"{y - 1}-12-31")] = 100.0
            pts[pd.Timestamp(f"{y}-12-31")] = 100.0 * (1 + r)
        pts[start] = 100.0
        pts[pd.Timestamp("2026-12-04")] = 123.0
        for d, v in pts.items():
            if d >= start:
                rows.setdefault(d, {})[t] = v
    return pd.DataFrame.from_dict(rows, orient="index").sort_index()


@pytest.fixture(scope="module")
def market():
    return StaticMarket(META, make_prices())


@pytest.fixture(scope="module")
def example(market):
    hh = schema.load(EXAMPLE, today=TODAY)
    return check.run_check(hh, market, today=TODAY, with_whatif=False, chains=CHAINS)


def holding(symbol, **kw):
    return schema.Holding(symbol=symbol, **kw)


# --------------------------------------------------------------------------
# the plan's worked example
# --------------------------------------------------------------------------
def test_example_values_and_your_money(example):
    t = example["totals"]
    assert t["broker"] == pytest.approx(1_000_000)
    assert t["your_money"] == pytest.approx(869_500)
    k = {a["account"]: a for a in t["by_account"]}
    assert k["401(k)"]["factor"] == pytest.approx(0.71)
    assert k["401(k)"]["your_money"] == pytest.approx(319_500)


def test_example_mix(example):
    rows = {r["group"]: r for r in example["mix"]["rows"]}
    assert set(rows) == {"us_stocks", "bonds", "cash"}
    assert [round(rows[g]["broker_share"] * 100, 1) for g in ("us_stocks", "bonds", "cash")] \
        == [80.0, 15.0, 5.0]
    assert [round(rows[g]["your_share"] * 100, 1) for g in ("us_stocks", "bonds", "cash")] \
        == [80.3, 13.9, 5.8]


def test_example_companies(example):
    rows = {r["company"]: r for r in example["companies"]["rows"]}
    aapl, msft = rows["AAPL"], rows["MSFT"]
    # $100k direct + 7.7% of VOO $150k + 7.7% of VFIAX $248.5k + 8.8% of QQQ $150k
    assert aapl["total"] == pytest.approx(100_000 + .077 * 150_000 + .077 * 248_500 + .088 * 150_000)
    assert round(aapl["share"] * 100, 1) == 16.5
    assert round(msft["share"] * 100, 1) == 9.5
    assert round(aapl["direct_share_of_broker"] * 100, 1) == 10.0
    assert example["companies"]["rows"][0]["company"] == "AAPL"
    assert aapl["over_warning"] and not msft["over_warning"]
    # Alphabet's two share classes are one company
    assert rows["GOOG/GOOGL"]["total"] == pytest.approx(
        (.022 + .018) * (150_000 + 248_500) + (.03 + .028) * 150_000)


def test_example_stress_years(example):
    years = {y["year"]: y for y in example["stress"]["years"]}
    assert round(years[2008]["your_money"] * 100, 1) == -32.2
    assert round(years[2020]["your_money"] * 100, 1) == 29.8
    assert round(years[2022]["your_money"] * 100, 1) == -20.4
    assert all(y["coverage"] == pytest.approx(1.0) for y in years.values())
    assert example["stress"]["breaches"] == [2008, 2022]
    acct = {a["account"]: a for a in example["stress"]["by_account"]}
    assert round(acct["Brokerage"]["2008"] * 100, 1) == -14.9


def test_example_stand_ins(example):
    st = {s["symbol"]: s for s in example["stand_ins"]}
    assert st["VOO"]["tickers"] == {"SPY": 1.0} and st["VOO"]["years"] == [2008]
    assert st["VUSXX"]["tickers"] == {"SHV": 1.0} and st["VUSXX"]["always"]
    assert set(st) == {"VOO", "VUSXX"}
    h = {r["symbol"]: r for r in example["stress"]["holdings"]}
    assert h["VOO"]["2008"]["source"] == "SPY" and h["VOO"]["2020"]["source"] == "VOO"
    assert h["VUSXX"]["2022"]["source"] == "SHV"


def test_example_tax(example):
    tx = example["tax"]
    rows = {r["symbol"]: r for r in tx["rows"]}
    assert round(tx["total"]) == 1571
    assert round(rows["BND"]["total"]) == 600
    assert round(rows["VUSXX"]["total"]) == 492
    assert round(sum(rows[s]["total"] for s in ("AAPL", "MSFT", "VOO"))) == 479
    assert rows["VUSXX"]["rate"] == pytest.approx(0.24)       # Treasury: no state tax
    assert rows["BND"]["rate"] == pytest.approx(0.29)
    assert rows["AAPL"]["rate"] == pytest.approx(0.20)
    assert round(tx["interest_value_share"], 2) == 0.25
    assert round(tx["interest_tax_share"], 2) == 0.70


def test_example_after_tax(example):
    a = {r["symbol"]: r for r in example["after_tax"]}
    assert round(a["VUSXX"]["taxable_after_tax"] * 100, 2) == 3.12
    assert round(a["VUSXX"]["taxable_real"] * 100, 2) == 0.62
    assert round(a["VUSXX"]["tax_free_real"] * 100, 2) == 1.60
    assert round(a["BND"]["taxable_after_tax"] * 100, 2) == 2.94
    assert round(a["BND"]["taxable_real"] * 100, 2) == 0.44
    assert round(a["BND"]["tax_free_real"] * 100, 2) == 1.64
    # stocks earn the ballpark 7% less the tax on dividends
    assert a["VOO"]["taxable_after_tax"] == pytest.approx(0.07 - 0.011 * 0.20)


def test_example_lots_and_gains(example):
    p = {(r["account"], r["symbol"]): r for r in example["positions"]}
    assert p[("Brokerage", "AAPL")]["gain"] == pytest.approx(85_000)
    assert p[("Brokerage", "BND")]["gain"] == pytest.approx(-6_000)
    assert p[("Brokerage", "VUSXX")]["value"] == pytest.approx(50_000)
    assert p[("Brokerage", "VUSXX")]["lots"] == []


def test_example_report_renders(example):
    md = render.markdown(example)
    for s in ("-32.2%", "+29.8%", "-20.4%", "16.5%", "$1,571", "$869,500", "VOO", "(SPY)"):
        assert s in md
    json.dumps(example, default=str)


def test_check_report_is_in_whole_sentences(example):
    md = render.markdown(example)
    assert ("Your loss limit for one calendar year, for all your accounts together: 15% of your "
            "money.") in md
    assert ("- **Your money: $869,500.** Your brokers show $1,000,000. Traditional accounts "
            "count at 71% of their value, because 29% of what you withdraw from them goes to "
            "tax.") in md
    # the expected returns are means
    assert "The expected (mean) yearly returns are rough figures: 7.0% for stocks," in md
    assert ("| Holding | Which return | Return a year | Yield | In a taxable account, after tax "
            "| The same, after inflation | In retirement accounts, after inflation | Held in |") in md
    assert ("| AAPL | Expected (mean) | 7.00% | 0.31% | 6.94% | +4.44% | +4.50% | Taxable "
            "account |\n|  | Last 10 years (CAGR) | 11.06% | | 11.00% | +8.50% | +8.56% | |") in md
    assert "| BND | Expected (mean) | 4.14% | 4.14% | 2.94% | +0.44% | +1.64% |" in md
    assert ("- **Return of your money in past bad years:** -32.2% in 2008, +29.8% in 2020 and "
            "-20.4% in 2022. In 2008 and 2022, the loss is larger than your 15% limit.") in md
    assert "### 401(k), a traditional account: tax is due when you withdraw" in md
    assert "| AAPL | US company's stock (Technology) | 400 |" in md
    assert "| VBTLX | Mutual fund of bonds (Intermediate Core Bond) |" in md
    assert ("| Year | Return of your money | Return at the brokers | Your money with price data "
            "| Within your 15% limit? |\n|---|---:|---:|---:|---|\n"
            "| 2008 | -32.2% | -31.6% | 100% | **no** |") in md
    assert ("- **AAPL:** $100,000 in shares you hold directly, $11,550 through VOO in Brokerage "
            "(7.7% of the fund),") in md
    assert "These checks didn't run, because you turned them off with --no-whatif." in md
    assert ("  - **VUSXX**, in every year: A money-market fund's price stays at $1, so its price "
            "history shows no return; SHV, a fund of Treasury bills, stands in for it.") in md
    assert "  - **VOO**, in 2008: SPY is a near-copy of it in the fund list." in md
    assert ("- AAPL is 16.5% of your money, counting its shares inside your funds. That is more "
            "than the 10% at which this report warns you") in md
    for old in ("judged", "→", "->", "ballpark", "Broker's numbers", "What-if's", "mixed:"):
        assert old not in md, old


WHATIF = {"performed": True,
          "alloc": {"VOO": .5, "AAPL": .2, "BND": .2, "VUSXX": .1},
          "model_alloc": {"VOO": .5, "AAPL": .2, "BND": .2, "SHV": .1},
          "notes": ["Cash that isn't invested counts as SHV, a fund of Treasury bills."],
          "result": {
              "loss_floor": {
                  "performed": True, "worst_gross_annual_loss": -.326, "worst_year": 2008,
                  "organic_pass": False,
                  "per_year": [{"year": 2008, "ok": True, "gross_annual_return": -.326,
                                "gross_max_drawdown": -.41, "coverage_weight": 1.0,
                                "breaches_cap": True},
                               {"year": 2022, "ok": False, "gross_annual_return": -.206,
                                "gross_max_drawdown": -.22, "coverage_weight": .85,
                                "breaches_cap": True}],
                  "proxy_substitutions": [{"original": "VUSXX", "proxy": "SHV"}]},
              "risk_profile": {
                  "performed": True, "sample_start": "2019-02-01", "sample_end": "2026-12-04",
                  "includes_2008": False, "limiting_ticker": "DBMF", "annualized_return": .11,
                  "annualized_vol": .12, "coverage_weight": 1.0, "n_sims": 20_000,
                  "block_days": 126,
                  "horizons": [{"horizon_years": 1, "median": .15, "mean": .16,
                                "prob_end_down": .14, "bad_5th": -.15, "severe_1st": -.29}]},
              "correlation": {
                  "performed": True, "sample_start": "2021-12-06", "sample_end": "2026-12-04",
                  "report_threshold": .5, "high_threshold": .85,
                  "pairs": [{"a": "VOO", "b": "AAPL", "rho": .9, "high": True},
                            {"a": "BND", "b": "VOO", "rho": -.52, "high": False}]}}}


def test_check_report_explains_the_whatif_checks(example):
    md = render.markdown({**example, "whatif": WHATIF})
    assert ("In 2008 and 2022, the loss is larger than your 15% limit. Based on daily prices "
            "in those years (see \"Past bad years, with daily prices\" below), the worst year "
            "is 2008, with a return of -32.6%. That is past your 15% limit.") in md
    assert "Check with daily prices (what-if):" not in md
    assert "| 2008 | -32.6% | -41.0% | 100% | **no** |" in md
    assert "| 2022 | -20.6% | -22.0% | 85% | — |" in md            # too little data to judge
    assert "Funds that stand in for holdings in this check: SHV for VUSXX." in md
    assert ("picked at random between 1 February 2019 and 4 December 2026, a period that leaves "
            "out 2008, because the price data of DBMF starts later. So the 5th and 1st "
            "percentiles below are probably too mild.") in md
    assert "with a block bootstrap: each path joins blocks of about 6 months of actual" in md
    assert ("| After | Median | Mean | Probability of ending with less than you started | 5th "
            "percentile | 1st percentile |") in md
    assert "| 1 year | +15.0% | +16.0% | 14% | -15.0% | -29.0% |" in md
    assert ("Over that period, your money, as it is invested now, would have grown 11.0% a "
            "year, with an annualized volatility (standard deviation) of 12.0%.") in md
    for old in ("Middle result", "Bad result", "1 path in 20", "bad results"):
        assert old not in md, old
    assert "| VOO and AAPL | +0.90 | nearly the same |" in md
    assert "| BND and VOO | -0.52 |  |" in md
    for old in ("Loss-Floor", "Monte-Carlo", "ρ", "DELIVERED", "proxy", "cap"):
        assert old not in md, old


def test_cli_check_prints_whole_sentences(tmp_path, market, monkeypatch, capsys):
    monkeypatch.setattr("household.market.YahooMarket", lambda refresh=False: market)
    monkeypatch.setattr(classify, "near_copy_chains", lambda: CHAINS)
    assert cli.main(["check", EXAMPLE, "--out", str(tmp_path), "--no-whatif"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("Checking 3 accounts with 8 holdings. Price data from Yahoo is kept "
                          "in household/.cache.\nWorking out the losses in past bad years ...\n")
    assert "\nYour money: $869,500. Your brokers show $1,000,000.\n" in out
    assert ("Return of your money in past bad years:\n  2008   -32.2%\n  2020   +29.8%\n"
            "  2022   -20.4%\nIn 2008 and 2022, the loss is larger than your 15% limit.\n") in out
    assert ("Largest company: AAPL, 16.5% of your money, counting its shares inside your "
            "funds.\n") in out
    assert "Yearly tax on dividends and interest in your taxable accounts: $1,571.\n" in out
    assert "\nThe report is in:\n" in out


# --------------------------------------------------------------------------
# recognising each kind of holding
# --------------------------------------------------------------------------
@pytest.mark.parametrize("symbol, kind, split, income", [
    ("AAPL", "stock", {"us_stocks": 1.0}, {"qualified": 1.0}),
    ("BND", "etf", {"bonds": 1.0}, {"ordinary": 1.0}),
    ("VGIT", "etf", {"bonds": 1.0}, {"treasury": 1.0}),
    ("VTEB", "etf", {"bonds": 1.0}, {"muni": 1.0}),
    ("VFIAX", "mutual_fund", {"us_stocks": 1.0}, {"qualified": 1.0}),
    ("VUSXX", "money_market", {"cash": 1.0}, {"treasury": 1.0}),
    ("VMFXX", "money_market", {"cash": 1.0}, {"ordinary": 1.0}),
    ("SHV", "etf", {"cash": 1.0}, {"treasury": 1.0}),
    ("JEPI", "etf", {"us_stocks": 1.0}, {"ordinary": 1.0}),
])
def test_recognise_kinds(market, symbol, kind, split, income):
    r = classify.recognise(holding(symbol, shares=1), market)
    assert r.kind == kind and r.recognised
    assert r.split == pytest.approx(split)
    assert r.income == pytest.approx(income)
    assert r.yield_source == "Yahoo"


def test_recognise_international_stock(market):
    r = classify.recognise(holding("ASML", shares=1), market)
    assert r.split == {"intl_stocks": 1.0}
    assert r.income == pytest.approx({"qualified": 0.7, "ordinary": 0.3})


def test_recognise_target_date_fund(market):
    r = classify.recognise(holding("VFORX", shares=1), market)
    assert r.kind == "mix_fund"
    assert r.split["us_stocks"] == pytest.approx(.727 * .6)
    assert r.split["intl_stocks"] == pytest.approx(.727 * .4)
    assert r.split["bonds"] == pytest.approx(.249)
    assert r.split["cash"] == pytest.approx(.024)
    assert r.stock_share == pytest.approx(.727)
    assert r.cap_gain_payout == pytest.approx(.727 * .003)


def test_capital_gain_payouts(market):
    assert classify.recognise(holding("VFIAX", shares=1), market).cap_gain_payout == pytest.approx(.003)
    assert classify.recognise(holding("FCNTX", shares=1), market).cap_gain_payout == pytest.approx(.03)
    assert classify.recognise(holding("VOO", shares=1), market).cap_gain_payout == 0
    assert classify.recognise(holding("VBTLX", shares=1), market).cap_gain_payout == 0


def test_recognise_fund_without_ticker_uses_proxy(market):
    r = classify.recognise(holding("STABLE VALUE", value=25_000, proxy="SHV"), market)
    assert r.meta_symbol == "SHV" and r.split == {"cash": 1.0} and r.recognised
    c = classify.candidates(holding("STABLE VALUE", value=1, proxy="SHV"), r, CHAINS)
    assert c[0].tickers == {"SHV": 1.0} and c[0].always


def test_fund_without_category_uses_yahoo_percentages(market):
    r = classify.recognise(holding("NOCAT", shares=1), market)
    assert r.recognised and r.kind == "mutual_fund"
    assert r.split == pytest.approx({"us_stocks": .96, "cash": .02, "other": .02})
    assert r.cap_gain_payout == pytest.approx(.96 * .03)          # active fund
    assert "no category" in r.notes[0]
    assert classify.recognise(holding("NOCATI", shares=1), market).split == {"intl_stocks": 1.0}
    assert classify.split_text({"us_stocks": .54, "intl_stocks": .36, "bonds": .0999,
                                "other": .0001}) == "54% US stocks, 36% international stocks, 10% bonds"


def test_recognise_cash_and_unknown(market):
    cash = classify.recognise(holding("CASH", value=1000), market)
    assert cash.kind == "cash" and cash.split == {"cash": 1.0} and cash.yield_source == "ballpark"
    assert cash.yield_ == classify.SWEEP_YIELD
    unk = classify.recognise(holding("ZZZZ", shares=1), market)
    assert unk.kind == "unknown" and not unk.recognised and "similar_public_fund" in unk.notes[0]


def test_yield_override(market):
    r = classify.recognise(holding("BND", shares=1, yield_=0.05), market)
    assert r.yield_ == 0.05 and r.yield_source == "your file"


# --------------------------------------------------------------------------
# stand-ins: every holding without 2008 data gets one
# --------------------------------------------------------------------------
def young_household():
    return schema.parse({"settings": {"limit": 0.2}, "accounts": [
        {"name": "Taxable", "type": "taxable", "holdings": [
            {"symbol": "META", "lots": [{"date": "2015-01-02", "shares": 10, "cost": 800}],
             "price": 600},
            {"symbol": "VOO", "lots": [{"date": "2016-01-04", "shares": 10, "cost": 1900}],
             "price": 600}]},
        {"name": "IRA", "type": "traditional", "holdings": [
            {"symbol": "VTTSX", "value": 6000},
            {"symbol": "VUSXX", "shares": 6000},
            {"symbol": "STABLE VALUE", "value": 6000, "proxy": "SHV"},
            {"symbol": "CASH", "value": 600}]},
    ]}, today=TODAY)


def test_stand_in_for_every_young_holding(market):
    res = check.run_check(young_household(), market, today=TODAY, with_whatif=False,
                          chains=CHAINS)
    st = {s["symbol"]: s for s in res["stand_ins"]}
    assert st["META"]["tickers"] == {"VOX": 1.0} and st["META"]["source"] == "sector fund"
    assert st["VOO"]["tickers"] == {"SPY": 1.0}
    assert st["VUSXX"]["tickers"] == {"SHV": 1.0}
    assert st["CASH"]["tickers"] == {"SHV": 1.0}
    assert st["STABLE VALUE"]["tickers"] == {"SHV": 1.0}
    blend = st["VTTSX"]["tickers"]               # young target-date fund: index-fund blend
    assert set(blend) == {"SPY", "EFA", "AGG", "SHV"}
    assert blend["SPY"] == pytest.approx(.9 * .6) and blend["AGG"] == pytest.approx(.09)
    years = {y["year"]: y for y in res["stress"]["years"]}
    assert all(y["coverage"] == pytest.approx(1.0) for y in years.values())
    assert any("A sector fund falls less than a single stock" in w for w in res["warnings"])
    # META keeps its own 2022 return; only 2008 uses the sector fund
    h = {r["symbol"]: r for r in res["stress"]["holdings"]}
    assert h["META"]["2022"]["return"] == pytest.approx(-.6422)
    assert h["META"]["2008"]["source"] == "VOX"


def test_whatif_inputs_replace_every_young_holding(market):
    hh = young_household()
    res_positions = _positions(hh, market)
    inp = check.whatif_inputs(res_positions)
    assert set(inp["alloc"]) == {"META", "VOO", "VTTSX", "VUSXX", "SHV"}
    young = {"META", "VOO", "VTTSX", "VUSXX"}
    assert not young & set(inp["model_alloc"])
    assert sum(inp["alloc"].values()) == pytest.approx(1.0)
    assert sum(inp["model_alloc"].values()) == pytest.approx(1.0)
    originals = {r["original"] for r in inp["resolutions"]}
    assert young <= originals
    assert any("no public ticker" in n for n in inp["notes"])
    rows = {r["symbol"]: r for r in map(check._position_row, res_positions)}
    assert rows["STABLE VALUE"]["kind_label"] == "no public ticker, described by SHV"
    assert rows["VTTSX"]["class"] == "54% US stocks, 36% international stocks, 9% bonds, 1% cash"


def _positions(hh, market):
    """run_check's positions, for the what-if bridge."""
    captured = {}
    orig = check.run_whatif

    def spy(positions, s, total):
        captured.setdefault("positions", positions)     # the first call: every account
        return {"performed": False, "skipped_reason": "test"}
    check.run_whatif = spy
    try:
        check.run_check(hh, market, today=TODAY, with_whatif=True, chains=CHAINS)
    finally:
        check.run_whatif = orig
    return captured["positions"]


def test_whatif_module_imports():
    wi = check._whatif_module()
    assert callable(wi.evaluate) and callable(wi._schema_result)


# --------------------------------------------------------------------------
# tax by kind of income
# --------------------------------------------------------------------------
def test_rates_defaults_and_surtax():
    r = tax.rates(schema.Settings())
    assert r["qualified"] == pytest.approx(.20) and r["ordinary"] == pytest.approx(.29)
    assert r["treasury"] == pytest.approx(.24) and r["muni"] == pytest.approx(.05)
    r = tax.rates(schema.Settings(surtax=True))
    assert r["qualified"] == pytest.approx(.238) and r["muni"] == pytest.approx(.05)
    assert schema.Settings().withdrawal_tax == pytest.approx(.29)
    assert schema.Settings(federal_income=.32).withdrawal_tax == pytest.approx(.37)


@pytest.mark.parametrize("symbol, rate", [
    ("AAPL", .20), ("BND", .29), ("VGIT", .24), ("VTEB", .05), ("VUSXX", .24),
    ("ASML", .7 * .20 + .3 * .29), ("JEPI", .29),
])
def test_income_rate_by_kind(market, symbol, rate):
    r = classify.recognise(holding(symbol, shares=1), market)
    assert tax.income_rate(r, schema.Settings()) == pytest.approx(rate)


def test_option_income_fund_is_taxed_as_ordinary_income(market):
    """JEPI's payout comes mostly from selling options: ordinary income, not
    qualified dividends.  $10,000 yielding 8% at 29% is $232 a year."""
    r = classify.recognise(holding("JEPI", shares=10), market)
    assert r.income_label == "interest or ordinary dividends"
    assert any("taxed as ordinary income" in n for n in r.notes)
    assert tax.yearly_tax(r, 10_000, schema.Settings())["total"] == pytest.approx(232)


def test_unrealised_gains_tax_nets_losses_and_caps_them(market):
    voo = {"symbol": "VOO", "price": 600,
           "lots": [{"date": "2016-03-01", "shares": 100, "cost": 40_000}]}     # $20k gain
    bnd = {"symbol": "BND", "price": 80,
           "lots": [{"date": "2021-08-02", "shares": 625, "cost": 56_000}]}     # $6k loss

    def your_money(holdings):
        hh = schema.parse({"settings": {"unrealised_gains_tax": True}, "accounts": [
            {"name": "B", "type": "taxable", "holdings": holdings}]}, today=TODAY)
        res = check.run_check(hh, market, today=TODAY, with_whatif=False, chains=CHAINS)
        return res["totals"]["your_money"]
    # the loss offsets the gain: 20% of ($20,000 - $6,000)
    assert your_money([voo, bnd]) == pytest.approx(110_000 - 0.20 * 14_000)
    # a loss alone saves tax on at most $3,000 of income: 29% of $3,000, not 20% of $6,000
    assert your_money([bnd]) == pytest.approx(50_000 + 870)


def test_yearly_tax_includes_capital_gain_payouts(market):
    r = classify.recognise(holding("FCNTX", shares=1), market)
    t = tax.yearly_tax(r, 100_000, schema.Settings())
    assert t["on_payouts"] == pytest.approx(100_000 * .03 * .20)
    assert t["total"] == pytest.approx(t["on_income"] + t["on_payouts"])


def test_lot_gain_long_and_short_term():
    s = schema.Settings()
    lot = schema.Lot(date=dt.date(2026, 3, 1), shares=10, cost=1000)
    g = tax.lot_gain(lot, 120, TODAY, s)
    assert g["gain"] == pytest.approx(200) and not g["long_term"]
    assert g["rate"] == pytest.approx(.29) and g["long_term_from"] == "2027-03-02"
    g = tax.lot_gain(schema.Lot(date=dt.date(2025, 12, 4), shares=10, cost=1000), 120, TODAY, s)
    assert g["long_term"] and g["rate"] == pytest.approx(.20)


# --------------------------------------------------------------------------
# input validation
# --------------------------------------------------------------------------
def _one(holdings, type_="taxable", settings=None):
    return {"settings": settings or {}, "accounts": [
        {"name": "A", "type": type_, "holdings": holdings}]}


def test_lots_must_add_up():
    with pytest.raises(schema.InputError) as e:
        schema.parse(_one([{"symbol": "AAPL", "shares": 50,
                            "lots": [{"date": "2020-01-02", "shares": 40, "cost": 3000}]}]),
                     today=TODAY)
    assert "add up to 40" in str(e.value)


def test_future_dates_and_bad_values_are_rejected():
    with pytest.raises(schema.InputError) as e:
        schema.parse({"settings": {"limit": 15}, "accounts": [
            {"name": "A", "type": "savings", "holdings": [
                {"symbol": "AAPL", "lots": [{"date": "2027-01-02", "shares": 4, "cost": 300}]},
                {"symbol": "MSFT"}]}]}, today=TODAY)
    msg = " | ".join(e.value.problems)
    assert "in the future" in msg and "looks like a percent" in msg
    assert "type 'savings'" in msg and "MSFT: give shares" in msg


def test_shares_come_from_lots_and_types_have_aliases():
    hh = schema.parse({"accounts": [
        {"name": "A", "type": "401k", "holdings": [{"symbol": "VFIAX", "shares": 3}]},
        {"name": "B", "type": "Brokerage", "holdings": [
            {"symbol": "AAPL", "lots": [{"date": "2020-01-02", "shares": 4, "cost": 300},
                                        {"date": "2021-01-04", "shares": 6, "cost": 800}]}]}]},
        today=TODAY)
    assert hh.accounts[0].type == "traditional" and hh.accounts[1].type == "taxable"
    assert hh.accounts[1].holdings[0].shares == 10


def test_lots_ignored_outside_taxable_accounts():
    hh = schema.parse(_one([{"symbol": "QQQ",
                             "lots": [{"date": "2020-01-02", "shares": 4, "cost": 300}]}],
                           type_="roth"), today=TODAY)
    assert hh.accounts[0].holdings[0].lots == [] and hh.accounts[0].holdings[0].shares == 4
    assert any("only used in taxable" in w for w in hh.warnings)


def test_comments_ignored_unknown_keys_warned():
    hh = schema.parse({"_comment": "x", "accounts": [{"name": "A", "type": "roth", "_note": 1,
                       "holdings": [{"symbol": "qqq", "share": 3, "value": 100}]}]}, today=TODAY)
    assert hh.accounts[0].holdings[0].symbol == "QQQ"
    assert any("\"share\" isn't a key this tool knows" in w for w in hh.warnings)


def test_missing_price_is_reported(market):
    hh = schema.parse(_one([{"symbol": "ZZZZ", "shares": 5}]), today=TODAY)
    with pytest.raises(schema.InputError) as e:
        check.run_check(hh, market, today=TODAY, with_whatif=False, chains=CHAINS)
    assert "ZZZZ: no price" in e.value.problems[0]


# --------------------------------------------------------------------------
# warnings
# --------------------------------------------------------------------------
def test_wash_sale_and_short_term_warnings(market):
    hh = schema.parse({"accounts": [
        {"name": "Brokerage", "type": "taxable", "holdings": [
            {"symbol": "BND", "price": 80,
             "lots": [{"date": "2021-08-02", "shares": 625, "cost": 56000}]},
            {"symbol": "MSFT", "price": 500,
             "lots": [{"date": "2026-06-01", "shares": 10, "cost": 4000}]}]},
        {"name": "Roth IRA", "type": "roth", "holdings": [{"symbol": "BND", "shares": 10}],
         "recent_buys": [{"symbol": "BND", "date": "2026-11-20", "shares": 10}]},
    ]}, today=TODAY)
    res = check.run_check(hh, market, today=TODAY, with_whatif=False, chains=CHAINS)
    wash = [w for w in res["warnings"] if "you can't deduct that loss (a wash sale)" in w]
    assert len(wash) == 1 and "Brokerage BND" in wash[0] and "$6,000" in wash[0]
    assert "lost for good" in wash[0]
    short = [w for w in res["warnings"] if "long-term on" in w]
    assert len(short) == 1 and "MSFT" in short[0] and "2027-06-02" in short[0]


def test_no_wash_warning_for_gains_or_old_buys(market):
    hh = schema.parse({"accounts": [
        {"name": "Brokerage", "type": "taxable", "holdings": [
            {"symbol": "BND", "price": 80,
             "lots": [{"date": "2021-08-02", "shares": 625, "cost": 56000}]}],
         "recent_buys": [{"symbol": "BND", "date": "2026-10-01", "shares": 1}]},
    ]}, today=TODAY)
    res = check.run_check(hh, market, today=TODAY, with_whatif=False, chains=CHAINS)
    assert not [w for w in res["warnings"] if "wash sale" in w]


def test_company_estimate_when_outside_top_ten(market):
    hh = schema.parse({"accounts": [
        {"name": "Brokerage", "type": "taxable", "holdings": [
            {"symbol": "ORCL", "price": 200,
             "lots": [{"date": "2015-01-02", "shares": 100, "cost": 4000}]},
            {"symbol": "VOO", "price": 600,
             "lots": [{"date": "2016-01-04", "shares": 100, "cost": 19000}]},
            {"symbol": "QQQ", "price": 600,
             "lots": [{"date": "2016-01-04", "shares": 100, "cost": 11000}]}]}]}, today=TODAY)
    res = check.run_check(hh, market, today=TODAY, with_whatif=False, chains=CHAINS)
    orcl = next(r for r in res["companies"]["rows"] if r["company"] == "ORCL")
    # VOO's smallest top-10 companies: BRK-B (a share-class pair, never the reference),
    # then TSLA and AVGO (size unknown here), then META: 2.8% at $1.6T. ORCL is $0.6T.
    assert [v["fund"] for v in orcl["via"]] == ["VOO"]        # not NASDAQ-listed: no QQQ estimate
    assert orcl["via"][0]["estimated"]
    assert orcl["via"][0]["weight"] == pytest.approx(.028 * 0.6 / 1.6)


# --------------------------------------------------------------------------
# template and CSV import
# --------------------------------------------------------------------------
def test_template_round_trip(tmp_path):
    p = str(tmp_path / "private" / "household.json")
    schema.write_template(p)
    hh = schema.load(p, today=TODAY)
    assert [a.type for a in hh.accounts] == ["taxable", "traditional", "roth"]
    assert hh.warnings == []
    with pytest.raises(FileExistsError):
        schema.write_template(p)


# --------------------------------------------------------------------------
# names in the file
# --------------------------------------------------------------------------
_SHORT_NAMES = (set(schema.SETTING_NAMES) | set(schema.TOP_NAMES) | set(schema.ACCOUNT_NAMES)
                | set(schema.HOLDING_NAMES) | set(schema.PURCHASE_NAMES)
                | set(schema.CONTRIBUTION_NAMES) | set(schema.KEEP_NAMES))


def _keys(x):
    if isinstance(x, dict):
        for k, v in x.items():
            yield k
            yield from _keys(v)
    elif isinstance(x, list):
        for v in x:
            yield from _keys(v)


def test_the_template_uses_only_the_long_names_and_states_every_setting():
    keys = set(_keys(schema.TEMPLATE))
    assert not keys & _SHORT_NAMES
    assert not any(k.startswith("_") for k in keys)
    # every setting is in it but what-if's own horizon
    assert set(schema.TEMPLATE["settings"]) == (set(schema.SETTING_NAMES.values())
                                                - {"horizon_years_for_whatif_checks"})


OLD_FILE = {
    "settings": {"limit": .12, "near_term_limit": .05, "near_term_accounts": ["B"],
                 "federal_income": .32, "federal_gains": .2, "state": .06, "surtax": True,
                 "withdrawal_tax": .35, "international_qualified": .6,
                 "unrealised_gains_tax": True, "inflation": .03,
                 "expected_returns": {"stocks": .065}, "company_warning": .08,
                 "company_cap": .2, "international_share": .25, "horizon_years": 7},
    "accounts": [
        {"name": "B", "type": "taxable",
         "holdings": [
             {"symbol": "VTI", "lots": [{"date": "2020-01-02", "shares": 10, "cost": 1500}]},
             {"symbol": "X FUND", "value": 1000, "proxy": "SHV", "yield": .03,
              "cap_gain_payout": .01, "state_tax_free": True},
             {"symbol": "AAPL", "shares": 5, "price": 200}],
         "reinvest_dividends": ["VTI"],
         "recent_buys": [{"symbol": "VTI", "date": "2020-01-02", "shares": 1}]},
        {"name": "W", "type": "401k", "holdings": [{"symbol": "VFIAX", "shares": 10}],
         "menu": ["VFIAX"], "contributions": [{"symbol": "VFIAX", "amount": 500,
                                               "every": "month"}]}],
    "keep": [{"account": "B", "symbol": "VTI", "at_least": 1000}]}
NEW_FILE = {
    "settings": {"max_loss_in_one_year_all_accounts": "12%",
                 "max_loss_in_one_year_taxable_accounts": "5%",
                 "taxable_accounts_limit_applies_to": ["B"],
                 "federal_income_tax_bracket": "32%",
                 "federal_long_term_capital_gains_tax_rate": "20%",
                 "state_income_tax_rate": "6%", "pays_net_investment_income_tax": True,
                 "tax_rate_on_traditional_ira_and_401k_withdrawals": "35%",
                 "share_of_foreign_dividends_that_are_qualified": "60%",
                 "count_taxable_accounts_after_tax_on_gains": True,
                 "expected_inflation_per_year": "3%",
                 "expected_yearly_returns_before_inflation": {"stocks": "6.5%"},
                 "warn_if_one_company_is_over": "8%", "plan_limit_per_company": "20%",
                 "target_international_share_of_stocks": "25%",
                 "horizon_years_for_whatif_checks": 7},
    "accounts": [
        {"name": "B", "type": "taxable",
         "holdings": [
             {"symbol": "VTI",
              "purchases": [{"date": "2020-01-02", "shares": 10, "total_cost": 1500}]},
             {"symbol": "X FUND", "total_value": 1000, "similar_public_fund": "SHV",
              "yearly_yield": "3%", "yearly_capital_gains_payout": "1%",
              "exempt_from_state_tax": True},
             {"symbol": "AAPL", "shares": 5, "price_per_share": 200}],
         "dividends_reinvested_for": ["VTI"],
         "purchases_in_the_last_30_days": [{"symbol": "VTI", "date": "2020-01-02",
                                            "shares": 1}]},
        {"name": "W", "type": "401k", "holdings": [{"symbol": "VFIAX", "shares": 10}],
         "funds_available_to_buy": ["VFIAX"],
         "contributions": [{"symbol": "VFIAX", "dollars_each_time": 500,
                            "how_often": "monthly"}]}],
    "holdings_to_keep": [{"account": "B", "symbol": "VTI", "keep_at_least_dollars": 1000}]}


def test_a_file_with_the_older_names_reads_the_same():
    old, new = schema.parse(OLD_FILE, today=TODAY), schema.parse(NEW_FILE, today=TODAY)
    assert old == new and new.warnings == []


def test_one_thing_under_both_names_is_a_problem():
    with pytest.raises(schema.InputError) as e:
        schema.parse({"settings": {"limit": .1, "max_loss_in_one_year_all_accounts": "10%"},
                      "accounts": [{"name": "A", "type": "roth", "holdings": [
                          {"symbol": "VTI", "shares": 1, "lots": [], "purchases": []}]}]},
                     today=TODAY)
    assert e.value.problems == [
        "settings: 'limit' and 'max_loss_in_one_year_all_accounts' are the same thing; keep one",
        "account 'A' VTI: 'lots' and 'purchases' are the same thing; keep one"]


@pytest.mark.parametrize("value, read, problem", [
    ("15%", .15, None), (" 2.5 % ", .025, None), (.15, .15, None), ("0.15", .15, None),
    ("100%", 1.0, None),
    ("150%", None, "settings.warn_if_one_company_is_over: 150% is more than 100%"),
    (15, None, 'settings.warn_if_one_company_is_over: 15 looks like a percent; write 15% as '
               '"15%"'),
    ("-5%", None, "settings.warn_if_one_company_is_over: -5% is below 0%"),
    ("ten", None, "settings.warn_if_one_company_is_over: 'ten' is not a number")])
def test_percents_are_read_and_checked(value, read, problem):
    f = {"settings": {"warn_if_one_company_is_over": value},
         "accounts": [{"name": "A", "type": "roth", "holdings": [{"symbol": "VTI", "shares": 1}]}]}
    if problem is None:
        assert schema.parse(f, today=TODAY).settings.company_warning == pytest.approx(read)
    else:
        with pytest.raises(schema.InputError) as e:
            schema.parse(f, today=TODAY)
        assert e.value.problems == [problem]


@pytest.mark.parametrize("key, problem", [
    ("max_loss_in_one_year_taxable_accounts",
     'settings.max_loss_in_one_year_taxable_accounts: must be below 100%; write "none" '
     'for no limit of their own'),
    ("near_term_limit",
     'settings.near_term_limit: must be below 100%; write "none" for no limit of their own'),
    ("max_loss_in_one_year_all_accounts",
     'settings.max_loss_in_one_year_all_accounts: must be below 100%; write "none" for no '
     'limit for all accounts together'),
    ("max_loss_in_one_year_retirement_accounts",
     'settings.max_loss_in_one_year_retirement_accounts: must be below 100%; write "none" '
     'for no limit of their own'),
    ("tax_rate_on_traditional_ira_and_401k_withdrawals",
     "settings.tax_rate_on_traditional_ira_and_401k_withdrawals: must be below 100%"),
    ("share_of_foreign_dividends_that_are_qualified", None)])
def test_100_percent_is_all_of_a_share_but_not_a_limit_or_a_rate(key, problem):
    f = {"settings": {key: "100%"},
         "accounts": [{"name": "A", "type": "roth", "holdings": [{"symbol": "VTI", "shares": 1}]}]}
    if problem is None:
        assert schema.parse(f, today=TODAY).settings.international_qualified == 1.0
    else:
        with pytest.raises(schema.InputError) as e:
            schema.parse(f, today=TODAY)
        assert e.value.problems == [problem]


def test_words_the_file_may_use_instead_of_numbers():
    s = schema.parse({"settings": {
        "plan_limit_per_company": "none", "max_loss_in_one_year_taxable_accounts": "None",
        "target_international_share_of_stocks": "Same as today",
        "taxable_accounts_limit_applies_to": "all taxable accounts",
        "pays_net_investment_income_tax": "yes"},
        "accounts": [{"name": "A", "type": "roth", "holdings": [{"symbol": "VTI", "shares": 1}]}]},
        today=TODAY).settings
    assert s.company_cap is None and s.near_term_limit == schema.NO_LIMIT
    assert s.international_share is None and s.near_term_accounts is None and s.surtax is True


def test_exempt_from_state_tax_null_is_the_same_as_leaving_it_out():
    def read(key, value):
        h = {"symbol": "SGOV", "shares": 1, key: value}
        return schema.parse({"accounts": [{"name": "A", "type": "roth", "holdings": [h]}]},
                            today=TODAY).accounts[0].holdings[0].state_tax_free
    assert read("exempt_from_state_tax", None) is None and read("state_tax_free", None) is None
    assert read("exempt_from_state_tax", "no") is False
    assert read("exempt_from_state_tax", "Yes") is True
    with pytest.raises(schema.InputError) as e:
        read("exempt_from_state_tax", "maybe")
    assert e.value.problems == [
        "account 'A' SGOV exempt_from_state_tax: 'maybe' is not true or false"]


@pytest.mark.parametrize("how_often, every, warned", [
    ("monthly", "month", False), ("Quarterly", "quarter", False), ("yearly", "year", False),
    ("every paycheck", "paycheck", False), ("week", "week", False),
    ("every other day", "month", True)])
def test_how_often_a_contribution_comes(how_often, every, warned):
    hh = schema.parse({"accounts": [{"name": "W", "type": "401k",
                                     "holdings": [{"symbol": "VFIAX", "shares": 1}],
                                     "contributions": [{"symbol": "VFIAX", "dollars_each_time": 100,
                                                        "how_often": how_often}]}]},
                      today=TODAY)
    assert hh.accounts[0].contributions[0]["every"] == every
    assert hh.warnings == ([f"account 'W': the contribution's \"how_often\" is "
                            f"\"{how_often.lower()}\", which this tool doesn't recognise, so "
                            f"it is read as monthly."] if warned else [])


def test_import_writes_the_long_names_into_an_older_file(tmp_path):
    target = str(tmp_path / "household.json")
    with open(target, "w") as f:
        json.dump({"accounts": [{"name": "B", "type": "taxable", "holdings": [
            {"symbol": "VTI", "lots": [{"date": "2020-01-02", "shares": 1, "cost": 150}]}]}]}, f)
    importer.merge_into(target, "B", {"VTI": [{"date": "2021-03-01", "shares": 5, "cost": 1000}]})
    with open(target) as f:
        vti = json.load(f)["accounts"][0]["holdings"][0]
    assert "lots" not in vti and vti["shares"] == 5
    assert vti["purchases"] == [{"date": "2021-03-01", "shares": 5, "total_cost": 1000}]


def test_import_csv(tmp_path):
    csv_path = tmp_path / "lots.csv"
    csv_path.write_text(
        "Account Summary,,,,\n"
        "Generated 12/01/2026,,,,\n"
        "Symbol,Description,Date Acquired,Quantity,Cost Basis\n"
        "AAPL,APPLE INC,05/01/2012,400,\"$15,000.00\"\n"
        "MSFT,MICROSOFT,2019-06-03,60,\"$12,000.50\"\n"
        "MSFT,MICROSOFT,07/15/2020,40,\"$8,000\"\n"
        "BND,VANGUARD BND,Various,10,$800\n"
        "Total,,,,\"$35,800.50\"\n")
    lots, notes = importer.read_lots(str(csv_path))
    assert set(lots) == {"AAPL", "MSFT"}
    assert lots["MSFT"][0] == {"date": "2019-06-03", "shares": 60, "cost": 12000.5}
    assert len(notes) == 1 and "BND" in notes[0]
    target = str(tmp_path / "household.json")
    summary = importer.merge_into(target, "Brokerage", lots)
    assert summary["created_account"] and summary["symbols"]["MSFT"]["shares"] == 100
    hh = schema.load(target, today=TODAY)
    msft = next(h for h in hh.accounts[0].holdings if h.symbol == "MSFT")
    assert msft.shares == 100 and len(msft.lots) == 2
    # importing again replaces the purchases rather than adding to them
    importer.merge_into(target, "Brokerage", {"MSFT": lots["MSFT"][:1]})
    hh = schema.load(target, today=TODAY)
    msft = next(h for h in hh.accounts[0].holdings if h.symbol == "MSFT")
    assert msft.shares == 60 and len(msft.lots) == 1


def test_import_cost_per_share_column(tmp_path):
    csv_path = tmp_path / "lots.csv"
    csv_path.write_text("Ticker,Open Date,Shares,Cost Per Share\nVTI,2019-03-01,100,148.00\n")
    lots, _ = importer.read_lots(str(csv_path))
    assert lots["VTI"][0]["cost"] == pytest.approx(14800)


def test_import_cost_per_share_flag(tmp_path):
    # the flag with a plain cost column: that column holds the price per share
    csv_path = tmp_path / "lots.csv"
    csv_path.write_text("Symbol,Date Acquired,Quantity,Cost\nVTI,2019-03-01,100,148.00\n")
    lots, notes = importer.read_lots(str(csv_path), cost_per_share=True)
    assert lots["VTI"][0]["cost"] == pytest.approx(14800) and notes == []
    # with both columns the total is used, unless the flag asks for the per-share one
    csv_path.write_text("Symbol,Date Acquired,Quantity,Cost Basis,Cost Per Share\n"
                        "VTI,2019-03-01,100,15000,148\n")
    assert importer.read_lots(str(csv_path))[0]["VTI"][0]["cost"] == 15000
    assert importer.read_lots(str(csv_path), cost_per_share=True)[0]["VTI"][0]["cost"] \
        == pytest.approx(14800)


def test_import_skips_columns_that_hold_something_else(tmp_path):
    header = ["Security Type", "Symbol/CUSIP", "Date Acquired", "Quantity", "Cost Basis Method",
              "Cost Basis Per Share", "Cost Basis Amount"]
    assert importer._find(header) == {"symbol": 1, "date": 2, "shares": 3, "cost": 6,
                                      "cost_per_share": 5}
    csv_path = tmp_path / "lots.csv"
    csv_path.write_text(",".join(header) + "\nETF,VTI,2019-03-01,100,FIFO,148.00,\"14,800.00\"\n")
    lots, notes = importer.read_lots(str(csv_path))
    assert lots == {"VTI": [{"date": "2019-03-01", "shares": 100, "cost": 14800}]} and notes == []
    # a column picked by the start of its name must also hold the right kind of values
    csv_path.write_text("Symbol,Date Acquired,Quantity,Cost Basis Note,Cost Basis Amt\n"
                        "VTI,2019-03-01,100,see statement,14800\n")
    assert importer.read_lots(str(csv_path))[0]["VTI"][0]["cost"] == 14800
    csv_path.write_text("Symbol,Acquired By,Quantity,Cost Basis\nVTI,broker,100,14800\n")
    with pytest.raises(schema.InputError, match="date column"):
        importer.read_lots(str(csv_path))


def test_import_notes_say_why_rows_are_skipped(tmp_path):
    csv_path = tmp_path / "lots.csv"
    csv_path.write_text(
        "Symbol,Date Acquired,Quantity,Cost Basis\n"
        "VTI,2019-03-01,100,\"(14,800.00)\"\n"
        "BND,Various,10,$800\n"
        "VXUS,2019-03-01,0,$100\n"
        "VEA,2019-03-01,10,\n"
        "VWO,2019-03-01,10,n/a\n"
        "AAPL,2019-03-01,10,$1500\n")
    lots, notes = importer.read_lots(str(csv_path))
    assert lots == {"AAPL": [{"date": "2019-03-01", "shares": 10, "cost": 1500}]}
    assert notes == ["line 2: skipped VTI: cost '(14,800.00)' is negative",
                     "line 3: skipped BND: date 'Various' is not a date",
                     "line 4: skipped VXUS: shares '0' is not a number above 0",
                     "line 5: skipped VEA: no cost",
                     "line 6: skipped VWO: cost 'n/a' is not a number"]


def test_import_failed_write_keeps_the_file(tmp_path, monkeypatch):
    import stat
    target = tmp_path / "household.json"

    def vti(shares):
        return {"VTI": [{"date": "2019-03-01", "shares": shares, "cost": 148.0 * shares}]}
    importer.merge_into(str(target), "Brokerage", vti(100))
    os.chmod(target, 0o640)
    before = target.read_text()

    def half_write(data, f, **kw):          # the disk fills up part way through
        f.write('{"accounts": [')
        raise OSError("No space left on device")
    monkeypatch.setattr(importer.json, "dump", half_write)
    with pytest.raises(OSError):
        importer.merge_into(str(target), "Brokerage", vti(5))
    assert target.read_text() == before
    assert os.listdir(tmp_path) == ["household.json"]          # no temporary file left
    monkeypatch.undo()
    importer.merge_into(str(target), "Brokerage", vti(5))
    assert json.loads(target.read_text())["accounts"][0]["holdings"][0]["shares"] == 5
    assert stat.S_IMODE(os.stat(target).st_mode) == 0o640     # permissions kept


def test_import_summary_keeps_previous_share_count(tmp_path):
    target = tmp_path / "household.json"
    target.write_text(json.dumps({"accounts": [{"name": "Brokerage", "type": "taxable",
                                                "holdings": [
        {"symbol": "VTI", "shares": 150},
        {"symbol": "BND", "lots": [{"date": "2019-03-01", "shares": 5, "cost": 400},
                                   {"date": "2020-03-02", "shares": 7, "cost": 560}]},
        {"symbol": "CASH", "value": 100}]}]}))

    def lot(shares):
        return [{"date": "2021-03-01", "shares": shares, "cost": 100.0 * shares}]
    summary = importer.merge_into(str(target), "Brokerage",
                                  {"VTI": lot(100), "BND": lot(12), "VXUS": lot(10)})
    assert {s: d["shares_before"] for s, d in summary["symbols"].items()} \
        == {"BND": 12, "VTI": 150, "VXUS": None}
    holdings = json.loads(target.read_text())["accounts"][0]["holdings"]
    assert [h["symbol"] for h in holdings] == ["VTI", "BND", "CASH", "VXUS"]


def test_cli_template_and_import(tmp_path, capsys):
    from household.__main__ import main
    p = str(tmp_path / "h.json")
    assert main(["template", p]) == 0
    assert main(["template", p]) == 1
    csv_path = tmp_path / "lots.csv"
    csv_path.write_text("Symbol,Date Acquired,Quantity,Cost Basis\nVTI,03/01/2019,120,$17760\n")
    assert main(["import", str(csv_path), "--account", "Brokerage", "--into", p]) == 0
    hh = schema.load(p, today=TODAY)
    vti = next(h for h in hh.accounts[0].holdings if h.symbol == "VTI")
    assert vti.shares == 120 and vti.lots[0].cost == 17760


def test_cli_import_explains_skips_and_share_changes(tmp_path, capsys):
    from household.__main__ import main
    p, csv_path = tmp_path / "h.json", tmp_path / "lots.csv"

    def run(*extra):
        return main(["import", str(csv_path), "--account", "Brokerage", "--into", str(p),
                     *extra])
    # nothing usable: say why each line was skipped, and write nothing
    csv_path.write_text("Symbol,Date Acquired,Quantity,Cost Basis\nBND,Various,10,$800\n")
    assert run() == 1
    err = capsys.readouterr().err
    assert "No purchases found" in err and "line 2: skipped BND: date 'Various'" in err
    assert not p.exists()
    # --cost-per-share with a plain cost column
    csv_path.write_text("Symbol,Date Acquired,Quantity,Cost\nVTI,03/01/2019,100,148\n")
    assert run("--cost-per-share") == 0
    out = capsys.readouterr().out
    assert "  VTI: 1 purchase, 100.0000 shares, cost $14,800.00\n" in out
    # a later file with fewer shares says so
    csv_path.write_text("Symbol,Date Acquired,Quantity,Cost\nVTI,03/01/2019,60,8880\n")
    assert run() == 0
    assert "(was 100.0000 shares; check that the CSV lists every purchase)" \
        in capsys.readouterr().out


def test_yahoo_yield_fields():
    from household.market import _yield
    # stocks: dividendYield is the coming year's dividend in percent units
    assert _yield({"dividendYield": 0.87, "trailingAnnualDividendYield": 0.0079}, "EQUITY") \
        == pytest.approx(0.0087)
    assert _yield({"trailingAnnualDividendYield": 0.0079}, "EQUITY") == pytest.approx(0.0079)
    assert _yield({}, "EQUITY") == 0.0
    assert _yield({"yield": 0.041}, "MONEYMARKET") == pytest.approx(0.041)
    assert _yield({}, "ETF") is None


# --------------------------------------------------------------------------
# what-if on each group of accounts; each holding's own past growth
# --------------------------------------------------------------------------
def _calls(hh, market, **kw):
    """Every what-if run of a check: (holdings, money checked, limit)."""
    calls = []
    orig = check.run_whatif

    def spy(positions, s, total):
        calls.append((sorted({p.symbol for p in positions}), round(total), s.limit))
        return {"performed": False, "skipped_reason": "test"}
    check.run_whatif = spy
    try:
        res = check.run_check(hh, market, today=TODAY, with_whatif=True, chains=CHAINS, **kw)
    finally:
        check.run_whatif = orig
    return calls, res


def test_check_runs_whatif_on_all_accounts_then_each_group(market):
    hh = schema.parse({"settings": {"max_loss_in_one_year_all_accounts": "20%",
                                    "max_loss_in_one_year_taxable_accounts": "5%",
                                    "max_loss_in_one_year_retirement_accounts": "30%"},
                       "accounts": [
        {"name": "Taxable", "type": "taxable", "holdings": [{"symbol": "VOO", "value": 3000}]},
        {"name": "IRA", "type": "traditional", "holdings": [{"symbol": "BND", "value": 10000}]},
        {"name": "Roth", "type": "roth_ira", "holdings": [{"symbol": "QQQ", "value": 2000}]},
    ]}, today=TODAY)
    calls, res = _calls(hh, market)
    assert calls == [(["BND", "QQQ", "VOO"], 12100, 0.20),
                     (["VOO"], 3000, 0.05),
                     (["BND", "QQQ"], 9100, 0.30)]
    assert [(g["kind"], g["accounts"], g["limit"]) for g in res["whatif_groups"]] == [
        ("taxable", ["Taxable"], 0.05), ("retirement", ["IRA", "Roth"], 0.30)]
    # plan doesn't show the groups, so it doesn't run them
    calls, res = _calls(hh, market, with_groups=False)
    assert len(calls) == 1 and res["whatif_groups"] == []


def test_a_group_without_its_own_limit_and_a_group_that_is_every_account(market, example):
    # the example's taxable limit covers no account, and it sets no retirement limit
    groups = check.account_groups(schema.load(EXAMPLE, today=TODAY))
    assert groups == [{"kind": "taxable", "accounts": ["Brokerage"], "limit": None},
                      {"kind": "retirement", "accounts": ["401(k)", "Roth IRA"], "limit": None}]
    only = schema.parse({"accounts": [{"name": "IRA", "type": "traditional",
                                       "holdings": [{"symbol": "BND", "value": 1000}]}]},
                        today=TODAY)
    assert check.account_groups(only) == []


def _fake_whatif(worst: float) -> dict:
    return {"performed": True, "alloc": {"VOO": 1.0}, "model_alloc": {"VOO": 1.0}, "notes": [],
            "result": {
                "loss_floor": {"performed": True, "worst_year": 2008,
                               "worst_gross_annual_loss": worst, "organic_pass": False,
                               "per_year": [{"year": 2008, "gross_annual_return": worst,
                                             "gross_max_drawdown": -0.45,
                                             "coverage_weight": 1.0, "ok": True,
                                             "breaches_cap": True}]},
                "risk_profile": {"performed": False, "skipped_reason": "test"},
                "correlation": {"performed": False, "skipped_reason": "test"}}}


def test_the_report_shows_all_accounts_then_each_group(example):
    res = dict(example, whatif=_fake_whatif(-0.25), whatif_groups=[
        {"kind": "taxable", "accounts": ["Brokerage"], "limit": 0.05, "your_money": 250000,
         "whatif": _fake_whatif(-0.37)},
        {"kind": "retirement", "accounts": ["401(k)", "Roth IRA"], "limit": None,
         "your_money": 619500, "whatif": _fake_whatif(-0.10)}])
    md = render.markdown(res)
    assert ("- **Taxable accounts (Brokerage), with daily prices:** The worst year is 2008, "
            "with a return of -37.0%. That is past the 5% limit for these accounts.") in md
    assert ("- **Retirement accounts (401(k) and Roth IRA), with daily prices:** The worst year "
            "is 2008, with a return of -10.0%.\n") in md
    assert ("The checks are made on all your accounts together, then on your taxable accounts "
            "(Brokerage) and your retirement accounts (401(k) and Roth IRA), each group on its "
            "own.") in md
    i, j, k = (md.index("### All your accounts"), md.index("### Taxable accounts: Brokerage"),
               md.index("### Retirement accounts: 401(k) and Roth IRA"))
    assert i < j < k
    assert ("These accounts hold $250,000 of your money. The loss limit for these accounts "
            "together is 5%.") in md
    assert ("These accounts hold $619,500 of your money. No loss limit covers these accounts as "
            "a group, so their years aren't checked against a limit.") in md
    assert ("| Year | Return | Largest fall within the year | These accounts with price data | "
            "Within the 5% limit? |") in md
    assert "the most these accounts fell during the year from their highest point so far" in md
    assert "#### How closely the holdings in these accounts move together" in md
    assert "#### How closely your holdings move together" in md
    assert "judged" not in md


def _daily(years: float, growth: float = 0.10, end: str = "2026-12-04") -> pd.Series:
    idx = pd.bdate_range(end=end, periods=int(years * 261))
    days = (idx - idx[0]).days.to_numpy()
    return pd.Series(100 * (1 + growth) ** (days / 365.25), index=idx)


def test_past_growth_over_10_years_else_5_else_all_there_is():
    x = check.past_growth(_daily(12))
    assert x["years"] == 10 and x["full"] and x["rate"] == pytest.approx(0.10, abs=1e-3)
    assert x["start"] == "2016-12-04" and x["end"] == "2026-12-04"
    assert render.past_label(x) == "Last 10 years (CAGR)"
    x = check.past_growth(_daily(7, 0.05))
    assert x["years"] == 5 and x["full"] and x["rate"] == pytest.approx(0.05, abs=1e-3)
    x = check.past_growth(_daily(4.6))
    assert not x["full"] and x["years"] == pytest.approx(4.6, abs=0.01)
    assert x["rate"] == pytest.approx(0.10, abs=1e-3)
    assert render.past_label(x).startswith("Last 4.6 years (CAGR), since ")
    assert check.past_growth(_daily(0.5)) is None
    zero = _daily(12)
    zero[zero.index <= pd.Timestamp("2016-12-04")] = 0.0
    zero.iloc[0] = 100.0
    assert check.past_growth(zero) is None          # a price of 0 on the first day counted
    assert check.past_growth(None) is None


def test_past_growth_only_for_stocks_and_funds_that_are_not_cash_or_bonds(example):
    a = {r["symbol"]: r for r in example["after_tax"]}
    assert a["BND"]["past"] is None and a["VUSXX"]["past"] is None
    p = a["AAPL"]["past"]
    assert p["years"] == 10 and p["rate"] == pytest.approx(0.1106, abs=1e-4)
    # the same tax and inflation as the expected return
    assert p["taxable_after_tax"] == pytest.approx(p["rate"] - a["AAPL"]["drag"])
    assert p["tax_free_real"] == pytest.approx(p["rate"] - 0.025)


def test_group_lines_keep_account_names_whole_and_show_when_all_accounts_fail(example):
    res = dict(example, whatif={"performed": False, "skipped_reason": "what-if failed: X"},
               whatif_groups=[{"kind": "taxable", "accounts": ["Taxable: joint"],
                               "limit": 0.05, "your_money": 250000,
                               "whatif": _fake_whatif(-0.37)}])
    md = render.markdown(res)
    assert ("- **Taxable accounts (Taxable: joint), with daily prices:** The worst year is "
            "2008, with a return of -37.0%. That is past the 5% limit for these accounts.") in md
    assert "### All your accounts\n\nThese checks didn't run, because what-if failed: X." in md
    assert "### Taxable accounts: Taxable: joint" in md
    assert "| 2008 | -37.0% | -45.0% | 100% | **no** |" in md
