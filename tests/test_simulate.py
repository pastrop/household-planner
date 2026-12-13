"""The plan's simulation of other loss limits over 10 years (simulate.py), the
yearly returns since 1928 it draws from (history.py), and its setting.

No test uses the network: the yearly table is made up (60 years, 1960-2019), and so
are the prices and holdings."""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import time
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

import test_household as th
import test_planner as tp
from test_planner import core, market, soon  # noqa: F401  (fixtures)
from household import __main__ as cli
from household import history as H
from household import plan_report, schema
from household import simulate as SIM
from household.market import StaticMarket
from household.schema import StockReturn


def made_up_history(n: int = 60, first: int = 1960) -> H.History:
    """A ten-year pattern of stock returns (two falls, eight rises, 9.5% a year on
    average), bills from 2% to 6%, and bond returns from -4% to 12%."""
    stocks = (.25, .12, -.30, .18, .08, .22, -.10, .15, .30, .05)
    treasury = (.12, -.04, .06, .03, .08)
    baa = (.10, -.02, .08, .05, .07)
    return H.History(years=tuple(range(first, first + n)),
                     stocks=tuple(stocks[i % 10] for i in range(n)),
                     bills=tuple(round(.02 + .01 * (i % 5), 4) for i in range(n)),
                     treasury=tuple(treasury[i % 5] for i in range(n)),
                     baa=tuple(baa[i % 5] for i in range(n)))


HISTORY = made_up_history()
COLUMNS = ["same as the planner", "7%", "history", "12%", "15%", "4% to 14%"]


def page(h: H.History, broken_year: int | None = None) -> str:
    """A page laid out like Damodaran's: the yearly returns, then the value of $100
    under the same names, then averages."""
    names = ("S&amp;P 500 (includes dividends)", "US Small cap (bottom decile)",
             "3-month T.Bill", "US T. Bond (10-year)", " Baa Corporate Bond", "Real Estate",
             "Gold*")
    head = ("<tr><th>Year</th>" + "".join(f"<th>{n}</th>" for n in names)
            + "".join(f"<th>{n}</th>" for n in names) + "</tr>")
    rows = []
    for y, s, b, t, c in zip(h.years, h.stocks, h.bills, h.treasury, h.baa):
        bill = "n/a" if y == broken_year else f"{b * 100:.2f}%"
        rows.append(f"<tr><td>{y}</td><td>{s * 100:.2f}%</td><td>1.00%</td><td>{bill}</td>"
                    f"<td>{t * 100:.2f}%</td><td>{c * 100:.2f}%</td><td>2.00%</td>"
                    f"<td>3.00%</td>" + "<td>$1,234.56</td>" * 7 + "</tr>")
    return ("<html><body><p>Made-up returns</p><table>" + head + "".join(rows)
            + "<tr><td>Arithmetic Average</td><td>9.50%</td></tr></table></body></html>")


class _Response:
    def __init__(self, body: str):
        self.body = body.encode()

    def read(self, n=-1):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


# --------------------------------------------------------------------------
# the yearly table
# --------------------------------------------------------------------------
def test_reading_the_yearly_table():
    got = H.parse(page(HISTORY))
    assert got.years == HISTORY.years
    for k in ("stocks", "bills", "treasury", "baa"):
        assert getattr(got, k) == pytest.approx(getattr(HISTORY, k))
    # a year that can't be read ends the run: the years after it are used
    got = H.parse(page(HISTORY, broken_year=1965))
    assert (got.years[0], got.years[-1]) == (1966, 2019)
    # fewer than 50 years in a row, or no table, is no history
    assert H.parse(page(made_up_history(49))) is None
    assert H.parse(page(HISTORY, broken_year=1975)) is None
    assert H.parse("<html>busy</html>") is None and H.parse("") is None


def test_the_yearly_table_is_downloaded_once_a_month(tmp_path, monkeypatch):
    seen = []

    def fake(req, timeout):
        seen.append(req.full_url)
        assert not req.has_header("User-agent")     # Python's own client name
        return _Response(page(HISTORY))
    monkeypatch.setattr(H.R.urllib.request, "urlopen", fake)
    assert H.load(str(tmp_path)).years == HISTORY.years
    # a public table: no personal data in the request
    assert seen == [H.URL] and H.URL.startswith("https://pages.stern.nyu.edu/")
    path = tmp_path / "history" / "damodaran_histretSP.html"
    os.utime(path, (time.time() - 29 * 86400,) * 2)
    assert H.load(str(tmp_path)).years == HISTORY.years and len(seen) == 1

    # older than 30 days: downloaded again, and if that fails the old copy is used
    def down(req, timeout):
        seen.append(req.full_url)
        raise OSError("offline")
    monkeypatch.setattr(H.R.urllib.request, "urlopen", down)
    os.utime(path, (time.time() - 31 * 86400,) * 2)
    assert H.load(str(tmp_path)).years == HISTORY.years and len(seen) == 2
    # no copy and no network: no history
    assert H.load(str(tmp_path / "elsewhere")) is None


# --------------------------------------------------------------------------
# the setting
# --------------------------------------------------------------------------
def test_reading_the_stock_returns_to_simulate():
    read = schema.parse_simulated_returns
    assert read(["same as the planner", "History", "12%", "4% to 14%", "7.5"]) == (
        StockReturn("planner"), StockReturn("history"), StockReturn("middle", .12),
        StockReturn("range", .04, .14), StockReturn("middle", .075))
    assert read("none") == () and read([]) == ()
    assert read("12%") == (StockReturn("middle", .12),)
    assert read(["12%", "12"]) == (StockReturn("middle", .12),)      # once each
    assert [c.text() for c in read(COLUMNS)] == COLUMNS
    for bad, says in [("lots", '"lots" is not a stock return'),
                      ("4%-14%", "is not a stock return"),
                      ("14% to 4%", "the lower return comes first"),
                      ("50%", "from -20% to 40%")]:
        with pytest.raises(ValueError, match=says):
            read([bad])
    with pytest.raises(ValueError, match="that is 9 stock returns; the most is 8"):
        read([f"{i}%" for i in range(1, 10)])


def test_the_file_sets_the_stock_returns_to_simulate():
    def settings(**kw):
        return schema.parse({"settings": {"limit": .15, **kw},
                             "accounts": [{"name": "Taxable", "type": "taxable",
                                           "holdings": [{"symbol": "VOO", "shares": 10}]}]},
                            today=th.TODAY).settings
    assert settings().simulated_returns == schema.DEFAULT_SIMULATED_RETURNS
    assert [c.text() for c in schema.DEFAULT_SIMULATED_RETURNS] == COLUMNS
    assert settings(stock_returns_to_simulate=["history", "12%"]).simulated_returns == (
        StockReturn("history"), StockReturn("middle", .12))
    assert settings(stock_returns_to_simulate="none").simulated_returns == ()
    with pytest.raises(schema.InputError) as e:
        settings(stock_returns_to_simulate=["fast"])
    assert any(p.startswith('settings.stock_returns_to_simulate: "fast" is not a stock return')
               for p in e.value.problems)
    assert schema.TEMPLATE["settings"]["stock_returns_to_simulate"] == COLUMNS


# --------------------------------------------------------------------------
# the simulation itself, on made-up holdings
# --------------------------------------------------------------------------
def test_runs_of_years():
    idx = SIM.run_paths(60, np.random.default_rng(1), 20_000)
    assert idx.shape == (20_000, SIM.YEARS)
    # after each year a run goes on with chance 4/5, past the last year to the first
    goes_on = (idx[:, 1:] == (idx[:, :-1] + 1) % 60).mean()
    assert goes_on == pytest.approx(.8 + .2 / 60, abs=.01)
    counts = np.bincount(idx.ravel(), minlength=60)
    assert counts.min() > .9 * counts.mean() and counts.max() < 1.1 * counts.mean()


def daily(year_ends: dict[str, float], until: str | None = None) -> pd.Series:
    """Weekday closes that move evenly (in percent) from one year-end close to the next."""
    pts = pd.Series(list(year_ends.values()), index=pd.to_datetime(list(year_ends)))
    days = pd.bdate_range(pts.index[0], until or pts.index[-1])
    return np.exp(np.log(pts).reindex(days.union(pts.index)).interpolate("time")).ffill()


def test_yearly_returns_from_daily_closes():
    s = daily({"2019-12-31": 100.0, "2020-12-31": 110.0, "2021-12-31": 121.0},
              until="2022-03-01")
    assert SIM.yearly_returns(s, 2021) == pytest.approx({2020: .10, 2021: .10})
    assert SIM.yearly_returns(s, 2020) == pytest.approx({2020: .10})
    assert SIM.yearly_returns(None, 2021) == {}
    # a year with only a few closes isn't counted
    holes = pd.Series([100.0, 50.0, 110.0, 121.0],
                      index=pd.to_datetime(["2019-12-31", "2020-06-30", "2020-12-31",
                                            "2021-12-31"]))
    assert SIM.yearly_returns(holes, 2021) == {}
    assert SIM.yearly_returns(pd.concat([s[s.index.year < 2021], holes[3:]]), 2021) == (
        pytest.approx({2020: .10}))


def holding(symbol, kind, split, yield_=0.0):
    """A holding in a made-up IRA (no yearly tax)."""
    return SimpleNamespace(symbol=symbol, factor=1.0,
                           account=SimpleNamespace(name="IRA", taxable=False),
                           rec=SimpleNamespace(kind=kind, split=split, yield_=yield_))


ASSETS = [holding("CASHA", "money_market", {"cash": 1.0}, .04),
          holding("CASHB", "money_market", {"cash": 1.0}, .02),
          holding("BONDF", "etf", {"bonds": 1.0}, .045),
          holding("INDEX", "etf", {"us_stocks": 1.0}, .01),
          holding("ACME", "stock", {"us_stocks": 1.0}, .0)]


def one_table(rows: list[list[float]], yours: int = 0) -> list[dict]:
    return [{"key": "retirement_table", "label": "IRA", "accounts": ["IRA"],
             "rows": [{"limit": .05 * (i + 1), "yours": i == yours, "tax_now": 0.0,
                       "traded": 0.0, "after": r} for i, r in enumerate(rows)]}]


def years_of_prices(returns: dict[str, list[float]], first: int = 2007) -> pd.DataFrame:
    """Daily closes, one column per symbol, starting at 100 at the end of ``first``."""
    out = {}
    for sym, rs in returns.items():
        closes = np.concatenate([[100.0], 100.0 * np.cumprod(1 + np.asarray(rs))])
        out[sym] = daily({f"{first + i}-12-31": c for i, c in enumerate(closes)})
    return pd.DataFrame(out)


def run(rows, settings=None, prices=None, yours=0, paths=4000):
    s = settings or schema.Settings()
    return SIM.simulate(one_table(rows, yours), ASSETS, s, history=HISTORY,
                        market=StaticMarket({}, prices if prices is not None
                                            else pd.DataFrame()),
                        today=dt.date(2026, 12, 12), cash_yield=.04, cash_tax_rate=.3,
                        trade_cost=.001, paths=paths)


def vs(sim, row, case="today", column="history", years=10):
    return sim["tables"][0]["rows"][row]["vs"][case][column][str(years)]


def test_cash_earns_its_yield_or_past_bills():
    # $10,000 at 4% against $10,000 at 2%
    sim = run([[10_000, 0, 0, 0, 0], [0, 10_000, 0, 0, 0]])
    exact = 10_000 * (1.02 ** 10 - 1.04 ** 10)
    for c in COLUMNS:                                  # stocks don't matter here
        v = vs(sim, 1, column=c)
        assert (v["median"], v["bad"], v["good"]) == pytest.approx((exact,) * 3)
        assert v["behind"] == 1.0
    # with past bills, each fund earns in proportion to what it pays today: the 2%
    # fund earns half of each year's bill rate, so it is behind in every path
    v = vs(sim, 1, case="bills")
    assert v["behind"] == 1.0 and v["good"] < 0
    # your plan is the yardstick
    assert vs(sim, 0) == {"median": 0.0, "bad": 0.0, "good": 0.0, "behind": 0.0}


def test_each_stock_return_tried():
    s = replace(schema.Settings(), simulated_returns=schema.parse_simulated_returns(COLUMNS))
    sim = run([[10_000, 0, 0, 0, 0], [0, 0, 0, 10_000, 0]], settings=s)
    cols = {c["key"]: c for c in sim["columns"]}
    assert list(cols) == COLUMNS
    # a rate puts the middle 10-year path there; history is the years as they were;
    # the planner's 7% is the average single year
    assert cols["12%"]["middle"] == pytest.approx(.12, abs=1e-9)
    assert cols["15%"]["middle"] == pytest.approx(.15, abs=1e-9)
    assert cols["history"]["middle"] == pytest.approx(sim["middle_history"], abs=1e-12)
    assert cols["same as the planner"]["average"] == pytest.approx(.07, abs=.005)
    assert .08 < cols["4% to 14%"]["middle"] < .10
    assert cols["same as the planner"]["label"] == "Planner's 7% (arithmetic mean)"
    # the mean of the paths' compound annual growth rates, beside their median
    assert cols["history"]["low"] < cols["history"]["mean"] < cols["history"]["high"]
    # all in stocks against all in cash: ahead more often as stocks return more
    behind = [vs(sim, 1, column=c)["behind"] for c in ("same as the planner", "7%", "12%",
                                                       "15%")]
    assert behind == sorted(behind, reverse=True) and behind[0] > behind[-1]
    assert vs(sim, 1, column="15%")["median"] > vs(sim, 1, column="7%")["median"] > 0
    # the stocks row falls further, and the cash row not at all
    rows = sim["tables"][0]["rows"]
    assert rows[0]["falls"]["history"]["one_in_10"] == 0.0
    assert rows[1]["falls"]["history"]["one_in_10"] > 0.2 * 10_000
    # the same paths every time
    assert run([[10_000, 0, 0, 0, 0], [0, 0, 0, 10_000, 0]], settings=s) == sim


def test_a_bond_fund_averages_its_yield():
    sim = run([[10_000, 0, 0, 0, 0], [0, 0, 10_000, 0, 0]])
    v = vs(sim, 1)
    # 4.5% on average against 4%, give or take what bond prices do
    assert 0 < v["median"] < 10_000 * (1.06 ** 10 - 1.04 ** 10)
    assert v["bad"] < v["median"] < v["good"]
    assert sim["bonds"] == {"mix": dict(SIM.BOND_MIX), "own_years": None}


def test_a_single_company_swings_on_its_own():
    index = np.random.default_rng(7).normal(.09, .17, 18)
    gaps = np.array([.35, -.25] * 9)                  # it led the index by 5% a year
    acme = (1 + index) * np.exp(gaps) - 1
    prices = years_of_prices({"SPY": list(index), "ACME": list(acme)})
    sim = run([[0, 0, 0, 10_000, 0], [0, 0, 0, 0, 10_000]], prices=prices)
    (info,) = sim["single_stocks"]
    assert (info["symbol"], info["first"], info["last"], info["years"]) == ("ACME", 2008,
                                                                           2025, 18)
    assert info["lead"] == pytest.approx(np.expm1(.05))
    # its past lead is removed: its average year is the index's, so its middle
    # result is below the index fund's, and its spread is wider
    v = vs(sim, 1)
    assert v["median"] < 0 and v["behind"] > .5
    assert v["bad"] < -2_000 and v["good"] > 2_000
    # with under 5 years of its own it follows the index
    short = years_of_prices({"SPY": list(index[:4]), "ACME": list(acme[:4])})
    sim = run([[0, 0, 0, 10_000, 0], [0, 0, 0, 0, 10_000]], prices=short)
    assert sim["single_stocks"] == [] and sim["single_stocks_as_index"] == ["ACME"]
    assert vs(sim, 1) == {"median": 0.0, "bad": 0.0, "good": 0.0, "behind": 0.0}


# --------------------------------------------------------------------------
# in the plan and its report
# --------------------------------------------------------------------------
@pytest.fixture(scope="module")
def hmarket(core):  # noqa: F811
    return StaticMarket(tp.META, th.make_prices(tp.FIRST), history=HISTORY)


@pytest.fixture(scope="module")
def simulated(hmarket):
    return tp.plan(tp.soon_and_later(), hmarket)


def test_the_plan_simulates_each_table(simulated):
    sim = simulated["simulation"]
    assert [t["key"] for t in sim["tables"]] == ["limit_table", "near_table"]
    assert [c["key"] for c in sim["columns"]] == COLUMNS
    assert (sim["paths"], sim["years"], sim["history"]["first"],
            sim["history"]["last"]) == (10_000, 10, 1960, 2019)
    for t in sim["tables"]:
        plan_rows = simulated[t["key"]]
        assert [r["limit"] for r in t["rows"]] == [r["limit"] for r in plan_rows]
        (yours,) = [r for r in t["rows"] if r["yours"]]
        for case in ("today", "bills"):
            for c in COLUMNS:
                assert all(v == {"median": 0.0, "bad": 0.0, "good": 0.0, "behind": 0.0}
                           for v in yours["vs"][case][c].values())
    # all accounts: a lower limit holds fewer stocks, so it is behind your plan
    # more often when stocks return more, and falls less
    rows = {r["limit"]: r for r in sim["tables"][0]["rows"]}
    low, high = rows[.05], rows[.20]
    assert (low["vs"]["today"]["15%"]["10"]["behind"]
            > low["vs"]["today"]["same as the planner"]["10"]["behind"] > .5)
    assert high["vs"]["today"]["15%"]["10"]["median"] > 0
    assert (low["falls"]["history"]["one_in_10"] < rows[.15]["falls"]["history"]["one_in_10"]
            < high["falls"]["history"]["one_in_10"])


def test_a_table_for_each_group(hmarket):
    sim = tp.plan(tp.apart(), hmarket)["simulation"]
    assert [(t["key"], t["accounts"]) for t in sim["tables"]] == [
        ("retirement_table", ["IRA"]), ("near_table", ["Brokerage"])]
    # each group's falls are of its own money: with no limit of their own, the IRA
    # ($400,000, $284,000 of it yours) and the Brokerage account ($100,000) are both
    # in stocks, and fall by about the same share
    ira = {r["limit"]: r for r in sim["tables"][0]["rows"]}[None]["falls"]["history"]
    near = {r["limit"]: r for r in sim["tables"][1]["rows"]}[None]["falls"]["history"]
    assert near["one_in_10"] < .5 * ira["one_in_10"]
    assert near["one_in_10_share"] == pytest.approx(ira["one_in_10_share"], abs=.05)


def test_the_report_shows_the_simulation(simulated):
    text = plan_report.markdown(simulated)
    head = "## Other limits over 10 years: 10,000 simulated paths"
    assert (text.index("## If the mean yearly return of stocks is 5% or 9% instead of 7%")
            < text.index(head))
    sec = text[text.index(head):]
    sec = sec[:sec.index("\n## ", 1)] if "\n## " in sec[1:] else sec
    # one paragraph on how the paths are made, before the columns
    assert ("**How the paths are made.** The 10,000 paths of 10 years are drawn from the actual "
            "years 1960-2019 with a stationary bootstrap. A path starts in a year picked at "
            "random and continues through the years after it (after 2019, it continues at "
            "1960); after each year, with probability 1/5, it jumps to another year picked at "
            "random instead. So the blocks of consecutive years are 5 years long on average, "
            "and bad periods such as 2000-2002 stay together.") in sec
    assert sec.index("**How the paths are made.**") < sec.index("### The stock returns tried")
    assert ("To give a column its rate, every year's stock growth (1 plus the return) on every "
            "path is multiplied by the same number") in sec
    assert ("+30% one year and -10% the next have an arithmetic mean of +10%, but $100 becomes "
            "$117, a compound annual growth rate of 8.2%.") in sec
    # the two 7% columns, told apart
    assert ("| Column | Median compound annual growth rate over 10 years | Mean single-year "
            "return |") in sec
    assert ("- **Planner's 7% (arithmetic mean):** the planner's stock return, used the way the "
            "planner uses it: as the arithmetic mean of single-year returns. The median "
            "compound annual growth rate over 10 years is then only ") in sec
    assert ("- **7%, 12% and 15%:** the median compound annual growth rate of stocks over 10 "
            "years.") in sec
    assert re.search(r"- \*\*History:\*\* the S&P 500's actual yearly returns, with dividends\. "
                     r"Over 10 years, the median path grows [\d.]+% a year\. The mean of all "
                     r"10,000 paths is [\d.]+% a year", sec)
    assert ("- **4% to 14%:** each path gets its own rate, drawn from a uniform distribution "
            "over this range, and its stock returns are scaled to that rate, as in the columns "
            "7%, 12% and 15%.") in sec
    assert "### All your accounts at other limits" in sec
    assert "### Brokerage at other limits" in sec
    assert ("| Limit | In stocks | Planner's 7% (arithmetic mean) | 7% | History | 12% | 15% | "
            "4% to 14% |" in sec)
    # your plan's row shows its money in dollars, not "your plan"
    assert re.search(r"\| 15% \(yours\) \| [\d.]+% \| \$[\d,]+ \| \$[\d,]+ \|", sec)
    assert re.search(r"\| 15% \(yours\) \| \$[\d,]+ / \$[\d,]+ \|", sec)
    assert "your plan |" not in sec
    assert ("**After 10 years: median.** On each of the 10,000 paths, each plan ends with some "
            "amount of money. In the row of your plan, each cell is the median of that amount "
            "for all your accounts together") in sec
    assert re.search(r"Your plan starts at \$[\d,]+: your money after the trades and their "
                     r"tax\.", sec)
    assert ("this is not the same as the difference between the two plans' medians. In "
            "brackets: the probability that that row's plan ends with less money than your "
            "plan, that is, the share of the paths on which it does.") in sec
    assert ("**After 10 years: 10th and 90th percentiles.** Each cell shows the 10th percentile "
            "and the 90th percentile; 8 paths in 10 end between the two.") in sec
    assert "**After 1 year: median**, as in the first table but after 1 year" in sec
    assert ("**Maximum drawdown within 10 years.** On each path, the maximum drawdown is the "
            "largest fall in the value of Brokerage from a year-end high to a later year-end "
            "low.") in sec
    assert ("| Limit | Worst past year | Median | 90th percentile | 90th percentile, any stock "
            "return | 99th percentile |") in sec
    assert 'from the table "Other limits for Brokerage", to compare with.' in sec
    assert "after that the Treasury bill rate of the past year the path is in" in sec
    assert "Each cell shows the median after 10 years, as in the first table." in sec
    assert "AGG's own yearly returns" not in sec or "AGG's own yearly returns for" in sec
    assert "### More about the paths, and what they leave out" in sec
    assert ("- **Drawdowns:** the simulated paths have larger drawdowns than real decades did. "
            "The 90th percentile of the S&P 500's own maximum drawdown within 10 years is ") in sec
    assert "stock_returns_to_simulate" in sec
    for old in ("share of paths", "typical", "stretch", "real years", "their money",
                "its money", "middle result", "middle path", "Middle", "1 path in 10:",
                "1 path in 100", "bad result", "good result", "biggest drop", "average year",
                "Average single year", "1929-1932"):
        assert old not in sec, old


def test_the_history_note_says_why_the_mean_is_below_the_median():
    sim = {"history": {"first": 1928, "last": 2025, "stocks_compound": .1002}, "years": 10,
           "paths": 10_000}
    c = {"label": "History", "middle": .106, "mean": .1022, "low": .0245, "high": .1734}
    assert plan_report._history_note(c, sim) == (
        "**History:** the S&P 500's actual yearly returns, with dividends. Over 10 years, the "
        "median path grows 10.6% a year. The mean of all 10,000 paths is 10.2% a year, close "
        "to the S&P 500's compound annual growth rate of 10.0% over 1928-2025. The mean is "
        "below the median because the distribution is skewed to the left: the 10th "
        "percentile, 2.5% a year, is 8.1 points below the median, while the 90th percentile, "
        "17.3% a year, is only 6.7 points above it.")
    # skewed the other way
    right = {**c, "middle": .10, "mean": .104, "low": .05, "high": .17}
    assert ("The mean is above the median because the distribution is skewed to the right: the "
            "90th percentile, 17.0% a year, is 7.0 points above the median, while the 10th "
            "percentile, 5.0% a year, is only 5.0 points below it."
            in plan_report._history_note(right, sim))


def test_no_history_no_simulation(soon, hmarket):  # noqa: F811
    # the planner's other tests: no yearly table, no section
    assert soon["simulation"] is None and soon["simulation_note"] is None
    assert "Other limits over 10 years" not in plan_report.markdown(soon)
    # the setting "none", or --no-simulation
    assert tp.plan(tp.soon_and_later({"stock_returns_to_simulate": "none"}),
                   hmarket)["simulation"] is None
    assert tp.plan(tp.soon_and_later(), hmarket, with_simulation=False)["simulation"] is None

    # a table that couldn't be downloaded: the report says so
    class Offline(StaticMarket):
        history_note = "The yearly returns since 1928 could not be downloaded."
    offline = Offline(tp.META, th.make_prices(tp.FIRST))
    res = tp.plan(tp.soon_and_later(), offline)
    assert res["simulation"] is None and res["simulation_note"] == Offline.history_note
    assert ("## Other limits over 10 years\n\nThe yearly returns since 1928 could not be "
            "downloaded.") in plan_report.markdown(res)


def test_cli_plan_with_and_without_the_simulation(tmp_path, hmarket, monkeypatch, capsys):
    monkeypatch.setattr("household.market.YahooMarket", lambda refresh=False: hmarket)
    monkeypatch.setattr(tp.classify, "near_copy_chains", lambda: th.CHAINS)
    assert cli.main(["plan", th.EXAMPLE, "--out", str(tmp_path), "--no-whatif"]) == 0
    assert ("The report's section \"Other limits over 10 years\" shows how the plan at each "
            "other limit might do over the next 10 years.") in capsys.readouterr().out
    md = (tmp_path / "household_plan.md").read_text()
    assert "## Other limits over 10 years: 10,000 simulated paths" in md
    assert json.loads((tmp_path / "household_plan.json").read_text())["simulation"]["tables"]
    assert cli.main(["plan", th.EXAMPLE, "--out", str(tmp_path), "--no-whatif",
                     "--no-simulation"]) == 0
    assert "simulated" not in capsys.readouterr().out
    assert "Other limits over 10 years" not in (tmp_path / "household_plan.md").read_text()
