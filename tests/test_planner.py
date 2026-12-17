"""Household planner (H2) on fixed data: no network.

The same fixed returns, yields and fund weights as tests/test_household.py,
plus the four core funds the planner may buy (SPYM, IDEV, AGG, SGOV).  The
made-up example in review/HOUSEHOLD_PLAN.md section 3 must come out as the
household README describes: only BND is sold in the taxable account (a $6,000
loss), tax due now -$870, stocks 80.3% -> 40.2%, 2008 -15.0%, 2022 -13.4%,
yearly tax $1,571 -> $1,081.
"""
import copy
import json

import pytest

import test_household as th
from household import __main__ as cli
from household import classify, plan_report, planner, render, schema
from household.market import StaticMarket

META = {
    **th.META,
    "SPYM": dict(quote_type="ETF", name="State Street SPDR Portfolio S&P 500 ETF",
                 category="Large Blend", top_holdings=th.TOP_SP500, **{"yield": .011}),
    "IDEV": dict(quote_type="ETF", name="iShares Core MSCI International Developed Markets ETF",
                 category="Foreign Large Blend", **{"yield": .03}),
    "AGG": dict(quote_type="ETF", name="iShares Core US Aggregate Bond ETF",
                category="Intermediate Core Bond", **{"yield": .042}),
    "SGOV": dict(quote_type="ETF", name="iShares 0-3 Month Treasury Bond ETF",
                 category="Ultrashort Bond", **{"yield": .042}),
}
FIRST = {**th.FIRST, "SPYM": "2005-11-15", "IDEV": "2017-03-21", "SGOV": "2020-05-26",
         "JEPI": "2020-05-20"}


@pytest.fixture(scope="module")
def core():
    """The fund list's core choices, fixed so a new fund list can't change the tests."""
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(planner, "core_funds", lambda: dict(planner.CORE_FALLBACK))
        yield


@pytest.fixture(scope="module")
def market(core):
    return StaticMarket(META, th.make_prices(FIRST))


def plan(hh, market, **kw):
    return planner.make_plan(hh, market, today=th.TODAY, with_whatif=False, chains=th.CHAINS,
                             **kw)


def taxable(holdings, settings=None):
    """One taxable account.  The US/international split is off unless a test sets
    it, so the tests of sale order and tax see only the loss limit."""
    return schema.parse({"settings": {"limit": 0.15, "international_share": None,
                                      **(settings or {})},
                         "accounts": [{"name": "Taxable", "type": "taxable",
                                       "holdings": holdings}]}, today=th.TODAY)


@pytest.fixture(scope="module")
def example(market):
    return plan(schema.load(th.EXAMPLE, today=th.TODAY), market)


# --------------------------------------------------------------------------
# the plan's worked example
# --------------------------------------------------------------------------
def test_example_trades(example):
    got = sorted((t["account"], t["action"], t["symbol"], round(t["dollars"]))
                 for t in example["trades"])
    assert got == sorted([
        ("Brokerage", "sell", "BND", 50_000), ("Brokerage", "buy", "VOO", 49_800),
        ("401(k)", "sell", "VFIAX", 350_000), ("401(k)", "buy", "VBTLX", 350_000),
        ("Roth IRA", "sell", "QQQ", 150_000), ("Roth IRA", "buy", "SGOV", 149_937)])
    # rounding to whole shares leaves a little cash
    assert example["cash_left"] == pytest.approx({"Brokerage": 200.0, "Roth IRA": 63.0})


def test_example_tax_losses_and_mix(example):
    assert example["tax_now"] == pytest.approx(-870)        # $3,000 of loss at 29%
    assert example["net_gain"] == pytest.approx(-6000)
    assert example["loss_carried_forward"] == pytest.approx(3000)
    b, a = example["before"], example["after"]
    assert b["mix"]["stocks"]["your_share"] == pytest.approx(.803, abs=5e-4)
    assert a["mix"]["stocks"]["your_share"] == pytest.approx(.402, abs=5e-4)
    years = {y["year"]: y["your_money"] for y in a["years"]}
    assert years[2008] == pytest.approx(-.150, abs=5e-4)
    assert years[2022] == pytest.approx(-.134, abs=5e-4)
    assert all(y["your_money"] >= -.15 for y in a["years"] if y["judged"])
    assert (b["yearly_tax"], a["yearly_tax"]) == (pytest.approx(1571, abs=1),
                                                  pytest.approx(1081, abs=1))
    assert example["reachable"] and example["limit_used"] == .15


def test_example_follows_the_rules(example):
    trades = example["trades"]
    # the taxable account sells only the purchase with a loss: the tax-free
    # accounts make the rest of the change
    assert [(t["symbol"], t["gain"] < 0) for t in trades
            if t["type"] == "taxable" and t["action"] == "sell"] == [("BND", True)]
    # the 401(k) trades only menu funds; no individual stocks are bought
    assert {t["symbol"] for t in trades if t["account"] == "401(k)"} <= {
        "VFIAX", "VBTLX", "VTIAX", "VMFXX"}
    assert not [t for t in trades if t["action"] == "buy" and t["symbol"] in ("AAPL", "MSFT")]
    # nothing in BND's near-copy group is bought while its loss is taken
    assert not [t for t in trades if t["action"] == "buy" and t["symbol"] in ("AGG", "BND")]
    # "keep" holds, and every account's total stays the same
    rows = {r["account"]: r for r in example["accounts"]}
    assert {h["symbol"]: h["after"] for h in rows["Brokerage"]["holdings"]}["VUSXX"] >= 50_000
    for r in example["accounts"]:
        assert sum(h["after"] for h in r["holdings"]) == pytest.approx(
            sum(h["before"] for h in r["holdings"]), abs=.01)


def test_example_wash_sales_and_new_money(example):
    (w,) = example["wash_sales"]
    assert w["sold"] == ["BND"] and w["loss"] == pytest.approx(6000)
    assert w["dont_buy"] == ["AGG", "BND"] and w["until"] == "2027-01-05"
    # VBTLX is the same fund as BND in another share class; the planner can't
    # tell yet, so it asks you to check
    assert w["check"] == ["VBTLX in 401(k)"]
    assert example["contributions"] == [{"account": "401(k)", "amount": 2000.0,
                                         "every": "month", "now": "VFIAX",
                                         "split": {"VBTLX": 2000.0}}]


def test_example_other_stock_returns(example):
    s5, s9 = example["sensitivity"]
    assert s5["stocks_share"] == pytest.approx(.402, abs=5e-4)
    assert s5["tax_now"] == pytest.approx(-870)
    # at 9% a year, selling $100,000 of stocks with gains in the taxable account pays
    assert s9["stocks_share"] == pytest.approx(.479, abs=5e-4)
    assert s9["tax_now"] == pytest.approx(17_000, abs=1)
    assert s9["taxable_stocks_sold"] == pytest.approx(100_000, abs=1)


def test_example_report(example, tmp_path):
    text = plan_report.markdown(example)
    assert "| Sell | BND | 2021-08-02 | 625 | $50,000 | -$6,000 |" in text
    assert ("- **Trades:** 6 trades in 3 accounts, which save $870 of tax this year, because "
            "the losses sold are larger than the gains.") in text
    assert "\n- **All accounts:** " in text
    assert ("In 2008, all your accounts together would have returned -32.2% as they are now and "
            "-15.0% after the trades; in 2020,") in text
    assert "→" not in text
    for old in ("All your money", "their money", "its money", "own money", "what-if check",
                "leaves you", "stretch", "real years"):
        assert old not in text, old
    assert "Check VBTLX in 401(k) before you buy it" in text
    # whole sentences: the tax, the accounts' headings, the rows marked "(yours)"
    assert ("- **Sales in taxable accounts:** $0 of gains and $6,000 of losses, so a net loss "
            "of $6,000.") in text
    assert ("- **Tax saved now: $870.** The net loss lowers this year's other taxable income "
            "by $3,000, which saves $870 at your income tax rate of 29%.") in text
    assert "### 401(k), a traditional account: tax is due when you withdraw" in text
    assert "| 7% (yours) | 40.2% |" in text and "this plan" not in text
    assert ("  - Money doesn't move between accounts: each account's total stays the "
            "same.") in text
    assert ("- **401(k):** put all of the $2,000 you add each month into VBTLX. Now it all "
            "goes into VFIAX.") in text
    md, js = render.write(example, str(tmp_path), "household_plan", text)
    with open(js) as f:
        assert json.load(f)["tax_now"] == pytest.approx(-870)
    with open(md) as f:
        assert f.read() == text


def test_same_holding_groups():
    g = planner.same_holding_groups(th.CHAINS)
    assert g["VOO"] == g["SPY"] == g["IVV"] == "IVV"
    assert g["BND"] == g["AGG"] == "AGG"
    assert g["QQQ"] == "QQQ"


# --------------------------------------------------------------------------
# rules
# --------------------------------------------------------------------------
LOTS = [{"date": "2010-01-04", "shares": 250, "cost": 75000},    # large gain
        {"date": "2020-03-02", "shares": 50, "cost": 27000},     # $3,000 gain, long-term
        {"date": "2026-09-01", "shares": 50, "cost": 27000},     # $3,000 gain, short-term
        {"date": "2022-01-03", "shares": 50, "cost": 35000}]     # $5,000 loss


def test_purchases_sold_in_order_of_tax(market):
    hh = taxable([{"symbol": "VOO", "price": 600, "lots": LOTS},
                  {"symbol": "SHV", "price": 100,
                   "lots": [{"date": "2015-06-01", "shares": 800, "cost": 80000}]}])
    res = plan(hh, market)
    sold = {t["date"]: t["shares"] for t in res["trades"]
            if t["action"] == "sell" and t["symbol"] == "VOO"}
    assert sold["2022-01-03"] == 50                  # the loss first, all of it
    assert sold["2020-03-02"] == 50                  # then the gain taxed at 20%
    assert 0 < sold["2026-09-01"] < 50               # the same gain at 29%: only part
    assert "2010-01-04" not in sold                  # the large gain is kept
    assert res["reachable"]
    assert all(y["your_money"] >= -.15 for y in res["after"]["years"] if y["judged"])


def test_tax_budget(market):
    hh = taxable([{"symbol": "VOO", "price": 600,
                   "lots": [{"date": "2010-01-04", "shares": 400, "cost": 120000}]}])
    free = plan(hh, market)
    assert free["reachable"] and free["tax_now"] == pytest.approx(11_880, abs=1)
    res = plan(hh, market, tax_budget=5000)
    assert 0 < res["tax_now"] <= 5000                # rounding never goes over the budget
    assert not res["reachable"]
    alt = {x["tax_budget"]: x for x in res["alternatives"]}
    assert alt[0.0]["tax_now"] == pytest.approx(0, abs=1) and not alt[0.0]["within"]
    assert alt[None]["within"] and alt[None]["tax_now"] > 5000
    text = plan_report.markdown(res)
    assert "can't be met with these rules" in text
    assert "## Other limits on the tax due now" in text


def test_company_cap(market):
    hh = schema.load(th.EXAMPLE, today=th.TODAY)
    hh.settings.company_cap = .12
    res = plan(hh, market)
    top = res["after"]["companies"][0]
    assert top["company"] == "AAPL" and top["share"] <= .12 + 1e-6
    # AAPL is held directly only in the taxable account, so some is sold there
    assert [t["symbol"] for t in res["trades"]
            if t["action"] == "sell" and t["symbol"] == "AAPL"] == ["AAPL"]


def test_holding_without_purchases_is_not_sold(market):
    hh = schema.parse({"settings": {"limit": .15}, "accounts": [
        {"name": "Taxable", "type": "taxable",
         "holdings": [{"symbol": "VOO", "shares": 400, "price": 600}]},
        {"name": "Roth", "type": "roth", "holdings": [{"symbol": "QQQ", "shares": 250,
                                                       "price": 600}]}]}, today=th.TODAY)
    res = plan(hh, market)
    assert not [t for t in res["trades"] if t["account"] == "Taxable"]
    assert [x["symbol"] for x in res["left_as_is"]] == ["VOO"]
    assert "lists no purchases for it" in res["left_as_is"][0]["why"]


def test_cli_plan(tmp_path, market, monkeypatch, capsys):
    monkeypatch.setattr("household.market.YahooMarket", lambda refresh=False: market)
    monkeypatch.setattr(classify, "near_copy_chains", lambda: th.CHAINS)
    assert cli.main(["plan", th.EXAMPLE, "--out", str(tmp_path), "--no-whatif"]) == 0
    out = capsys.readouterr().out
    assert "The plan has 6 trades, which save $870 of tax this year." in out
    assert "Yearly tax on dividends and interest: $1,571 now, $1,081 after the trades." in out
    assert f"  2008  {'-32.2%':>19}{'-15.0%':>19}" in out
    assert (tmp_path / "household_plan.md").exists()
    assert json.loads((tmp_path / "household_plan.json").read_text())["trades"]


# --------------------------------------------------------------------------
# fund offers, the US/international split, 401(k)s without a menu, your own
# loss limit, and the report's reasons
# --------------------------------------------------------------------------
def two_accounts(taxable_holdings, roth_holdings, settings=None, keep=()):
    """A taxable account and a Roth, as one pool (no limit of the taxable account's
    own) unless ``settings`` says otherwise, so each test sees only its own rule."""
    return schema.parse({"settings": {"limit": 0.15, "near_term_accounts": [],
                                      **(settings or {})},
                         "accounts": [{"name": "Taxable", "type": "taxable",
                                       "holdings": taxable_holdings},
                                      {"name": "Roth", "type": "roth",
                                       "holdings": roth_holdings}],
                         "keep": list(keep)}, today=th.TODAY)


def jepi(cost):
    """$114,000 of JEPI bought in 2023 for ``cost``, and $50,000 of cash."""
    return [{"symbol": "JEPI", "price": 57,
             "lots": [{"date": "2023-03-01", "shares": 2000, "cost": cost}]},
            {"symbol": "VUSXX", "shares": 50000}]


ROTH_VOO = [{"symbol": "VOO", "shares": 250, "price": 600}]


def buys(res, account=None):
    return {t["symbol"] for t in res["trades"]
            if t["action"] == "buy" and account in (None, t["account"])}


def test_option_income_fund_does_not_stand_in_for_the_sp500_fund(market):
    res = plan(two_accounts(jepi(110_000), ROTH_VOO), market)
    # JEPI is a "Derivative Income" fund, not "Large Blend" like SPYM: the taxable
    # account is offered SPYM, and JEPI is only kept or sold
    assert "SPYM" in buys(res, "Taxable") and "JEPI" not in buys(res)
    (t,) = [t for t in res["trades"] if t["symbol"] == "JEPI"]
    assert t["action"] == "sell" and t["reason"] == (
        "Its dividends are taxed every year, so after tax it is expected to grow about 4.7% a "
        "year in this account, while SPYM is expected to grow 6.8%. The sale costs $800 of tax "
        "on a long-term gain of $4,000.")


def test_international_share_stays_where_you_set_it(market):
    res = plan(two_accounts(jepi(110_000), ROTH_VOO, {"international_share": .3}), market)
    assert res["international"]["before"] == 0 and res["international_share_set"]
    assert .25 - 1e-3 <= res["international"]["after"] <= .35 + 1e-3
    half = plan(two_accounts(jepi(110_000), ROTH_VOO, {"international_share": .5}), market)
    assert .45 - 1e-3 <= half["international"]["after"] <= .55 + 1e-3
    assert ("International stocks:** 0.0% of your stocks now, 25.0% after the trades. The plan "
            "keeps this share between 25% and 35%: the 30% you set, give or take 5 percentage "
            "points.") in plan_report.markdown(res)


def test_international_share_stays_near_today_unless_you_set_it(market):
    # none today, so none bought
    res = plan(two_accounts(jepi(110_000), ROTH_VOO), market)
    assert res["international_share"] == 0 and not res["international_share_set"]
    assert res["international"]["after"] <= .05 + 1e-6 and "IDEV" not in buys(res)
    # $30,000 of IDEV next to $150,000 of VOO, $114,000 of JEPI (all US) and cash
    roth = ROTH_VOO + [{"symbol": "IDEV", "shares": 400, "price": 75}]
    res = plan(two_accounts(jepi(110_000), roth), market)
    today = res["international"]["before"]
    assert res["international_share"] == pytest.approx(today) and today > .05
    assert abs(res["international"]["after"] - today) <= .05 + 1e-3


@pytest.mark.parametrize("type_, name, employer", [
    ("401k", "Work", True), ("traditional", "My 401(k)", True), ("traditional", "403b", True),
    ("traditional", "457 plan", True), ("traditional", "TSP", True),
    ("roth", "Roth 401k", True), ("traditional", "IRA", False), ("roth", "Roth IRA", False),
    ("taxable", "Brokerage", False),
    # an IRA named after the plan it came from is still an IRA
    ("traditional", "Rollover from old 401k", False),
    ("traditional", "IRA (from my 403b)", False), ("rollover_ira", "Old 401k", False),
    ("Roth IRA", "Roth 401(k) money", False), ("401k", "Rollover", True)])
def test_employer_plan_from_type_or_name(type_, name, employer):
    assert schema.employer_plan(type_, name) is employer


def test_a_lot_smaller_than_the_smallest_sale_is_sold_whole_or_not_at_all():
    # 0 or at least the whole lot: a rule allowing 40% of it leaves it unsold
    for cap, sold in ((.4, 0.0), (1.0, 1.0)):
        lp = planner._LP()
        v = lp.var(ub=1.0, cost=-1.0, either_zero_or_at_least=1.0)
        lp.row({v: 1.0}, ub=cap)
        assert lp.solve()[v] == pytest.approx(sold)
    # between the smallest sale and the whole: as before
    lp = planner._LP()
    v = lp.var(ub=1.0, cost=-1.0, either_zero_or_at_least=.25)
    lp.row({v: 1.0}, ub=.4)
    assert lp.solve()[v] == pytest.approx(.4)


def test_employer_plan_without_menu_buys_only_its_own_funds(market):
    hh = schema.parse({"settings": {"limit": .15, "international_share": .3}, "accounts": [
        {"name": "Work 401k", "type": "traditional",
         "holdings": [{"symbol": "VFIAX", "shares": 400, "price": 700},
                      {"symbol": "VMFXX", "shares": 20000}]},
        {"name": "IRA", "type": "traditional",
         "holdings": [{"symbol": "QQQ", "shares": 300, "price": 600}]}]}, today=th.TODAY)
    assert [a.employer_plan for a in hh.accounts] == [True, False]
    res = plan(hh, market)
    assert {t["symbol"] for t in res["trades"] if t["account"] == "Work 401k"} <= {
        "VFIAX", "VMFXX"}
    # an IRA without a menu still gets the core funds
    assert "IDEV" in buys(res, "IRA") and buys(res, "IRA") <= set(planner.CORE_FALLBACK.values())
    assert res["menu_missing"] == [{"account": "Work 401k", "funds": ["VFIAX", "VMFXX"]}]
    assert ("**Work 401k can only buy the funds it holds now (VFIAX and VMFXX)**, because your "
            "household file doesn't list the funds it offers.") in plan_report.markdown(res)


def test_plan_needs_your_loss_limit(market, tmp_path, monkeypatch, capsys):
    doc = {"accounts": [{"name": "Roth", "type": "roth",
                         "holdings": [{"symbol": "QQQ", "shares": 250, "price": 600}]}]}
    hh = schema.parse(doc, today=th.TODAY)
    assert not hh.limit_given
    with pytest.raises(planner.PlanError, match="set your loss limit first"):
        plan(hh, market)
    path = tmp_path / "household.json"
    path.write_text(json.dumps(doc))
    monkeypatch.setattr("household.market.YahooMarket", lambda refresh=False: market)
    monkeypatch.setattr(classify, "near_copy_chains", lambda: th.CHAINS)
    assert cli.main(["plan", str(path), "--out", str(tmp_path), "--no-whatif"]) == 1
    assert "set your loss limit first" in capsys.readouterr().err
    assert cli.main(["plan", str(path), "--out", str(tmp_path), "--no-whatif",
                     "--limit", "0.1"]) == 0
    assert json.loads((tmp_path / "household_plan.json").read_text())["limit"] == .1


def test_template_states_every_loss_limit(tmp_path):
    p = str(tmp_path / "household.json")
    schema.write_template(p)
    with open(p) as f:
        raw = json.load(f)["settings"]
    # a limit for each group of accounts, none for the household as a whole
    assert list(raw)[:5] == ["max_loss_in_one_year_all_accounts",
                             "max_loss_in_one_year_retirement_accounts",
                             "retirement_accounts_limit_applies_to",
                             "max_loss_in_one_year_taxable_accounts",
                             "taxable_accounts_limit_applies_to"]
    assert raw["max_loss_in_one_year_all_accounts"] == "none"
    assert raw["max_loss_in_one_year_retirement_accounts"] == "10%"
    assert raw["retirement_accounts_limit_applies_to"] == "all retirement accounts"
    assert raw["max_loss_in_one_year_taxable_accounts"] == "10%"
    assert raw["target_international_share_of_stocks"] == "same as today"
    hh = schema.load(p, today=th.TODAY)
    s = hh.settings
    assert hh.limit_given and s.limit == schema.NO_LIMIT
    assert s.retirement_limit == pytest.approx(.10) and s.retirement_accounts is None
    assert s.near_term_limit == pytest.approx(.10) and s.near_term_accounts is None
    assert s.international_share is None and s.company_cap is None


def test_other_loss_limits(example):
    rows = example["limit_table"]
    assert [r["limit"] for r in rows] == [.05, .10, .15, .20]
    assert [r["yours"] for r in rows] == [False, False, True, False]
    for key in ("stocks_share", "expected_gain"):
        assert [r[key] for r in rows] == sorted(r[key] for r in rows)
    assert all(r["worst"] >= -r["limit"] - 1e-6 for r in rows)
    # your row is the plan itself
    mine = rows[2]
    assert mine["expected_gain"] == pytest.approx(example["expected_gain"]["after"])
    assert mine["tax_now"] == pytest.approx(example["tax_now"])
    text = plan_report.markdown(example)
    assert ("| 15% (yours) | 40.2% | -15.0% (2008) | -$130,364 | $45,140 | $55,634 | $66,128 | "
            "-$870 |") in text
    # the same gains over 3, 5 and 10 years: the one-year rate earned again each year
    yours = next(r for r in rows if r["yours"])
    assert [g["stocks_return"] for g in yours["gains"]] == [.07, .10, .13]
    assert [g["yours"] for g in yours["gains"]] == [True, False, False]
    assert yours["gains"][0]["expected_gain"] == pytest.approx(yours["expected_gain"])
    rate = yours["expected_gain"] / yours["your_money"]
    assert yours["your_money"] * ((1 + rate) ** 10 - 1) == pytest.approx(572_864, abs=1)
    assert ("| 15% (yours) | 7% | $142,571 | $250,382 | $572,864 |\n"
            "|  | 10% | $177,808 | $316,117 | $747,163 |\n"
            "|  | 13% | $213,854 | $384,904 | $940,194 |\n") in text
    assert ("For example, with your plan and stocks at 7%, the gain in one year is $45,140, "
            "which is 5.2% of your money; over 10 years it adds up to $572,864, not 10 times "
            "$45,140.") in text
    assert ("- **Expected (mean) gain in one year:** $54,419 now, $45,140 after the trades. This "
            "is the mean gain of all your accounts together over one year, if the mean yearly "
            "return of stocks is 7% and cash and bond funds earn what they paid out over the "
            "past year. Single years can be far from it: in 2008, "
            "all your accounts together would have lost $130,364 after the trades. The gain in "
            "taxable accounts is counted after the yearly tax on dividends and interest. In "
            "traditional accounts (401(k)), gains and losses are counted at 71%, because 29% of "
            "what you withdraw from them goes to tax.") in text
    assert ("A lower limit means a smaller loss in a year like 2008, and a smaller expected "
            "(mean) gain in one year, counted as in the summary.") in text
    assert ("| Your loss in that year | Expected (mean) gain in one year, stocks at 7% | "
            "Expected (mean) gain in one year, stocks at 10% | Expected (mean) gain in one "
            "year, stocks at 13% | Tax due now |") in text
    assert "ordinary years" not in text and "Expected gain a year" not in text


def test_limit_between_the_table_rows(market):
    hh = schema.load(th.EXAMPLE, today=th.TODAY)
    hh.settings.limit = .12
    res = plan(hh, market)
    assert [(r["limit"], r["yours"]) for r in res["limit_table"]] == [
        (.05, False), (.10, False), (.12, True), (.15, False), (.20, False)]


def test_sold_for_its_past_losses_and_keep(market):
    roth_aapl = [{"symbol": "AAPL", "shares": 400, "price": 250}]
    cash = [{"symbol": "VUSXX", "shares": 100000}]
    res = plan(two_accounts(cash, roth_aapl), market)
    (t,) = [t for t in res["trades"] if t["symbol"] == "AAPL"]
    assert t["reason"].startswith(
        "AAPL fell 57% in 2008, while SPYM fell 37%. Selling it lets the plan hold more of "
        "other stocks within your 15% limit for all your accounts together.")
    assert 'list it under "holdings_to_keep"' in t["reason"]
    kept = plan(two_accounts(cash, roth_aapl, keep=[
        {"account": "Roth", "symbol": "AAPL", "at_least": 100_000}]), market)
    assert not [t for t in kept["trades"] if t["symbol"] == "AAPL"]


def test_wash_sale_check_only_for_the_same_category(market):
    res = plan(two_accounts(jepi(130_000), ROTH_VOO), market)
    (w,) = res["wash_sales"]
    # SPYM is bought in the same account, but it isn't an option-income fund
    assert w["sold"] == ["JEPI"] and w["check"] == []
    assert "SPYM" in buys(res, "Taxable")


def test_smallest_purchase_is_flat(market, monkeypatch):
    # with $60,000 as the smallest purchase, the Brokerage can't buy the $49,800 of
    # VOO it buys at $1,000, even though $60,000 is 16% of the account
    monkeypatch.setattr(planner, "MIN_TRADE", 60_000)
    res = plan(schema.load(th.EXAMPLE, today=th.TODAY), market)
    bought = [t for t in res["trades"] if t["action"] == "buy"]
    assert all(t["dollars"] > 60_000 - t["dollars"] / t["shares"] - 1e-6 for t in bought)
    assert {t["symbol"]: round(t["dollars"]) for t in bought}["VOO"] == 60_000


def test_cash_in_the_account_is_spent_not_traded(market):
    holdings = jepi(110_000) + [{"symbol": "CASH", "value": 25_000}]
    res = plan(two_accounts(holdings, ROTH_VOO), market)
    assert [t["dollars"] for t in res["trades"] if t["symbol"] == "CASH"] == [25_000]
    text = plan_report.markdown(res)
    assert "| Sell | CASH |" not in text
    assert "The purchases also use the $25,000 of cash already in this account." in text
    n = len(plan_report.real_trades(res["trades"]))
    assert n == len(res["trades"]) - 1 and f"- **Trades:** {n} trades in 2 accounts," in text


# --------------------------------------------------------------------------
# the $1,000 rule for sales, what each sale is worth, why cash goes into
# stocks, and the question for your loss limit
def test_a_sale_has_to_be_worth_1000_dollars(market, monkeypatch):
    # $2,500 of cash moved into stocks adds about $690 over 10 years: it stays
    holdings = jepi(110_000) + [{"symbol": "CASH", "value": 2500}]
    res = plan(two_accounts(holdings, ROTH_VOO), market)
    assert "CASH" not in {t["symbol"] for t in res["trades"]}
    assert res["sale_values"] and all(v["worth"] >= planner.MIN_SALE_VALUE or v["needed_for"]
                                      for v in res["sale_values"])
    # without the rule it is spent
    monkeypatch.setattr(planner, "MIN_SALE_VALUE", 0.0)
    res = plan(two_accounts(holdings, ROTH_VOO), market)
    assert [t["dollars"] for t in res["trades"] if t["symbol"] == "CASH"] == [2500]


def test_what_each_sale_is_worth(example):
    vals = {(v["account"], v["symbol"]): v for v in example["sale_values"]}
    assert set(vals) == {("Brokerage", "BND"), ("401(k)", "VFIAX"), ("Roth IRA", "QQQ")}
    assert all(v["worth"] >= 1000 and not v["needed_for"] for v in vals.values())
    bnd = vals[("Brokerage", "BND")]
    assert bnd["sold"] == 50_000 and bnd["tax"] == -1200
    text = plan_report.markdown(example)
    assert "## What each sale is worth" in text
    assert f"| Brokerage | BND | $50,000 | -$1,200 | {render.money(bnd['worth'])} |" in text
    assert "| 401(k) | VFIAX | $350,000 | — |" in text


def test_a_sale_the_loss_limit_needs(market):
    # all the stocks are in VOO: no plan that keeps it is within the limit
    hh = taxable([{"symbol": "VOO", "price": 600,
                   "lots": [{"date": "2020-01-02", "shares": 250, "cost": 75_000}]},
                  {"symbol": "VUSXX", "shares": 50_000}])
    res = plan(hh, market)
    v = next(v for v in res["sale_values"] if v["symbol"] == "VOO")
    assert v["worth"] is None and v["needed_for"] == "the loss limit"
    # the cash that goes into AGG lets it keep more VOO: that is what it is worth
    cash = next(v for v in res["sale_values"] if v["symbol"] == "VUSXX")
    assert cash["worth"] >= 1000 and not cash["needed_for"]
    assert "| Taxable | VOO |" in plan_report.markdown(res)
    assert ("| Not worked out: the sale is needed to keep all your accounts together within "
            "your 15% loss limit. |") in plan_report.markdown(res)


def test_a_sale_whose_plan_without_it_cant_be_solved(market):
    # only the hard rules you set can make keeping a holding impossible; a solver that
    # stops for another reason (its time limit, say) leaves the sale's worth unknown
    hh = taxable([{"symbol": "VOO", "price": 600,
                   "lots": [{"date": "2020-01-02", "shares": 250, "cost": 75_000}]},
                  {"symbol": "VUSXX", "shares": 50_000}])
    res = plan(hh, market)
    _, assets, _ = planner._setup(hh, market, th.TODAY, th.CHAINS)
    sol = {"after": {j: a.value for j, a in enumerate(assets)}}
    trades = [{"action": "sell", "account": "Taxable", "symbol": "VOO",
               "dollars": 150_000.0, "tax": 0.0}]

    def row(infeasible=True, cap=None, budget=None):
        def run(*args, **kw):
            raise planner.PlanError("no plan", infeasible=infeasible)
        hh.settings.company_cap = cap
        (v,) = planner._sale_values(assets, trades, sol, run, .15, budget, hh.settings)
        return v

    assert row(cap=.1)["needed_for"] == "the company cap"
    assert row(cap=.1, budget=5000)["needed_for"] == "the company cap and tax budget"
    assert row(budget=5000)["needed_for"] == "the tax budget"
    assert row()["needed_for"] == "a rule you set"
    v = row(infeasible=False, cap=.1)
    assert (v["needed_for"], v["worth"], v["unsolved"]) == (None, None, True)
    text = plan_report.markdown({**res, "sale_values": [v]})
    assert ("| Taxable | VOO | $150,000 | $0 | Unknown: the solver couldn't finish the "
            "plan that keeps this holding. |") in text


def test_why_cash_goes_into_stocks(market, example):
    # SPYM, and AGG: bonds rose in 2008, so with them the limit allows more stocks
    res = plan(taxable([{"symbol": "VUSXX", "shares": 200_000}]), market)
    assert buys(res) == {"SPYM", "AGG"}
    text = plan_report.markdown(res)
    assert ("- **Why money moves from cash to stocks:** the plan assumes a mean yearly return of "
            "7% for stocks, while VUSXX paid 4.10% over the past year. Your 15% loss limit "
            "decides how much moves: with ") in text
    assert "If the mean yearly return of stocks were 5% instead of 7%, the plan would put" in text
    assert "## If the mean yearly return of stocks is 5% or 9% instead of 7%" in text
    (cash,) = [t for t in res["trades"] if t["symbol"] == "VUSXX"]
    assert cash["reason"] == ("VUSXX is cash. The money pays for the SPYM and AGG bought in "
                              "this account.")
    assert ("- **No sale in your taxable accounts has a gain or a loss**, so no tax is due "
            "now.") in text
    # the example sells stocks: no such line
    assert "Why money moves from cash to stocks" not in plan_report.markdown(example)


def test_loss_limit_choices(market):
    hh = schema.load(th.EXAMPLE, today=th.TODAY)
    rows = planner.loss_limit_choices(hh, market, today=th.TODAY, chains=th.CHAINS)
    assert [r["limit"] for r in rows] == [.05, .1, .15, .2]
    assert [r["saved"] for r in rows] == [False, False, True, False]
    assert all(r["within"] for r in rows)
    assert [r["stocks_share"] for r in rows] == sorted(r["stocks_share"] for r in rows)
    hh.settings.limit = .125
    rows = planner.loss_limit_choices(hh, market, today=th.TODAY, chains=th.CHAINS)
    assert [r["limit"] for r in rows] == [.05, .1, .125, .15, .2]


@pytest.mark.parametrize("text, value", [
    ("10", .1), ("10%", .1), ("12.5%", .125), ("0.15", .15), (" 15 ", .15), ("1", .01),
    ("0.5%", .005), ("abc", None), ("0", None), ("100", None), ("-5", None), ("", None)])
def test_reading_a_loss_limit(text, value):
    got = cli._parse_limit(text)
    assert got is None if value is None else got == pytest.approx(value)


def test_plan_asks_for_the_loss_limit(market, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("household.market.YahooMarket", lambda refresh=False: market)
    monkeypatch.setattr(classify, "near_copy_chains", lambda: th.CHAINS)
    monkeypatch.setattr(cli, "_interactive", lambda: True)
    answers = []

    def answer(prompt=""):
        if not answers:
            raise EOFError
        return answers.pop(0)
    monkeypatch.setattr("builtins.input", answer)
    args = ["plan", th.EXAMPLE, "--out", str(tmp_path), "--no-whatif"]

    # Enter keeps the table's 5% to 20% and the household file's 15%
    answers[:] = ["", ""]
    assert cli.main(args) == 0
    out = capsys.readouterr().out
    for row in ("     5%   20.0%", "    10%   29.7%", "    20%   52.9%"):
        assert row in out
    assert "<- household file" in out and (
        "Planning with these loss limits: 15% for all your accounts together." in out)
    assert "The plan has 6 trades, which save $870 of tax this year." in out

    # a wrong answer is asked again; 12.5 means 12.5%
    answers[:] = ["", "abc", "12.5"]
    assert cli.main(args) == 0
    out = capsys.readouterr().out
    assert "Type a number between 0 and 100" in out
    assert "Planning with these loss limits: 12.5% for all your accounts together." in out
    assert json.loads((tmp_path / "household_plan.json").read_text())["limit"] == .125

    # --limit skips the question
    assert cli.main(args + ["--limit", "10"]) == 0
    assert "<- household file" not in capsys.readouterr().out
    assert json.loads((tmp_path / "household_plan.json").read_text())["limit"] == .1

    # no answer: nothing planned
    answers[:] = []
    assert cli.main(args) == 1
    assert "You gave no loss limit, so nothing was planned." in capsys.readouterr().err


def test_plan_asks_when_the_file_has_no_limit(market, tmp_path, monkeypatch, capsys):
    doc = {"accounts": [{"name": "Roth", "type": "roth",
                         "holdings": [{"symbol": "QQQ", "shares": 250, "price": 600}]}]}
    path = tmp_path / "household.json"
    path.write_text(json.dumps(doc))
    monkeypatch.setattr("household.market.YahooMarket", lambda refresh=False: market)
    monkeypatch.setattr(classify, "near_copy_chains", lambda: th.CHAINS)
    monkeypatch.setattr(cli, "_interactive", lambda: True)
    answers = ["", "", "10"]
    monkeypatch.setattr("builtins.input", lambda prompt="": answers.pop(0))
    assert cli.main(["plan", str(path), "--out", str(tmp_path), "--no-whatif"]) == 0
    out = capsys.readouterr().out
    assert "<- household file" not in out and "Type a number between 0 and 100" in out
    assert json.loads((tmp_path / "household_plan.json").read_text())["limit"] == .1


# --------------------------------------------------------------------------
# the money you may need soon: a loss limit of the taxable accounts' own
# --------------------------------------------------------------------------
SOON = {"accounts": [{"name": "Brokerage", "type": "taxable",
                      "holdings": [{"symbol": "VUSXX", "shares": 100_000}]},
                     {"name": "IRA", "type": "traditional",
                      "holdings": [{"symbol": "VUSXX", "shares": 400_000}]}]}


def soon_and_later(settings=None):
    """$100,000 of cash in a taxable account and $400,000 in a traditional IRA."""
    return schema.parse({"settings": {"limit": .15, **(settings or {})}, **SOON},
                        today=th.TODAY)


@pytest.fixture(scope="module")
def soon(market):
    return plan(soon_and_later(), market)


def worst(view):
    return min(y["your_money"] for y in view["years"])


def test_the_taxable_accounts_have_a_limit_of_their_own(market, soon):
    # as one pool, the stocks go where they cost the least tax: the taxable account
    # is all SPYM
    pool = plan(soon_and_later({"near_term_accounts": []}), market)
    assert pool["near"] is None and pool["near_table"] == []
    assert buys(pool, "Brokerage") == {"SPYM"}
    # by default the taxable accounts keep the household's limit on their own
    n = soon["near"]
    assert (n["accounts"], n["limit"], n["set"], n["reachable"]) == (
        ["Brokerage"], .15, False, True)
    assert buys(soon, "Brokerage") == {"SPYM", "AGG"}
    assert -.15 - 1e-6 <= worst(n["after"]) < -.149
    assert worst(soon["after"]) >= -.15 - 1e-6 and n["rest"]["accounts"] == ["IRA"]
    # the IRA holds more of the stocks; the household gives up a little expected gain
    assert soon["expected_gain"]["after"] < pool["expected_gain"]["after"]
    (agg,) = [t for t in soon["trades"] if (t["account"], t["symbol"]) == ("Brokerage", "AGG")]
    assert agg["reason"] == ("Keeps Brokerage within the 15% limit for this account. Holding it "
                             "here costs 1.22% of its value a year in tax on its interest.")


def test_the_report_shows_each_group(soon):
    text = plan_report.markdown(soon)
    assert ("Your loss limits for one calendar year:\n\n"
            "- All your accounts together: 15% of your money.\n"
            "- Brokerage (your taxable account): 15% of the value of this account, the same as "
            "for all your accounts together.\n") in text
    assert ("- **Brokerage:** 0.0% in stocks now, 49.2% after the trades. In 2008, this "
            "account would have returned +2.8% as it is now and -15.0% after the trades; in "
            "2020, +0.8% and +11.7%; and in 2022, +0.9% and -13.1%. Each of these years stays "
            "within the 15% limit for this account.") in text
    assert ("Each group's return in past bad years, as a percentage of the group's value, "
            "before and after the trades. The loss limits: 15% for Brokerage; 15% for all your "
            "accounts together.") in text
    # losses by group: Brokerage, then the IRA
    assert "| 2022 | +0.9% | -13.1% | +0.9% | -15.7% |" in text
    # other loss limits: Brokerage's limit follows each row's
    assert ("| 5% | 21.5% | -5.0% (2008) | -$19,200 | -5.0% (2008) | $17,352 | $19,826 | "
            "$22,299 | $0 |") in text
    assert ("The limit for Brokerage is the row's limit in every row, because it follows the "
            "limit for all your accounts together.") in text
    # other limits for Brokerage, the household at 15%
    # the taxable accounts' table leaves out the tax due now and the stocks sold
    assert ("| Limit for Brokerage | In stocks | Worst past year | Loss in that year | "
            "Expected (mean) gain in one year, all accounts, stocks at 7% | Expected (mean) "
            "gain in one year, all accounts, stocks at 10% | Expected (mean) gain in one year, "
            "all accounts, stocks at 13% |\n") in text
    assert ("The columns \"In stocks\", \"Worst past year\" and \"Loss in that year\" are for "
            "Brokerage alone. The columns \"Expected (mean) gain in one year, all accounts\" "
            "are the mean gain of all your accounts together over one year with that row's "
            "plan, if the mean yearly return of stocks is 7%, 10% or 13% and cash and bond "
            "funds earn what they paid out over the past year. The plan itself is worked out "
            "with 7%, as in the summary; the other columns keep the same holdings. The gain "
            "in taxable accounts is counted after the "
            "yearly tax on dividends and interest. In traditional accounts (IRA), gains and "
            "losses are counted at 71%, because 29% of what you withdraw from them goes to "
            "tax.") in text
    assert ("| 15% (yours) | 49.2% | -15.0% (2008) | -$14,975 | $20,870 | $26,714 | "
            "$32,557 |\n") in text
    assert "| none | 100.0% | -36.8% (2008) | -$36,800 | $21,347 | $27,194 | $33,041 |\n" in text
    assert ('The row marked "(yours)" is the plan in this report; the other rows are not '
            'rounded to whole shares. To use another limit') in text
    assert "| Limit for Brokerage | Mean yearly return of stocks | Gain over 3 years |" in text
    # aimed below their limit (what-if's daily data): the other rows were too
    assert "Like your plan, each row aims" not in text
    aimed = {**soon, "near": {**soon["near"], "limit_used": .146}}
    assert ("Like your plan, each row aims 0.4 points below its limit, so the 5% row aims at "
            "4.6%.") in plan_report.markdown(aimed)


def test_a_limit_of_their_own_none_or_lower(market):
    none = plan(soon_and_later({"near_term_limit": "none"}), market)
    n = none["near"]
    assert (n["limit"], n["limit_used"], n["set"]) == (None, None, True)
    # shown, not limited: the stocks go to the taxable account, as in one pool
    assert buys(none, "Brokerage") == {"SPYM"} and worst(n["after"]) < -.35
    # 1% to 5% in 1% steps, the household's 15%, and none (theirs)
    assert [(r["limit"], r["yours"]) for r in none["near_table"]] == [
        (.01, False), (.02, False), (.03, False), (.04, False), (.05, False), (.15, False),
        (None, True)]
    assert ("- Brokerage (your taxable account): no limit for this account alone.\n"
            in plan_report.markdown(none))
    low = plan(soon_and_later({"near_term_limit": .05}), market)
    assert (low["near"]["limit"], low["near"]["set"]) == (.05, True)
    assert worst(low["near"]["after"]) >= -.05 - 1e-6
    assert [(r["limit"], r["yours"]) for r in low["near_table"]] == [
        (.01, False), (.02, False), (.03, False), (.04, False), (.05, True), (.15, False),
        (None, False)]
    shares = [r["near"]["stocks_share"] for r in low["near_table"]]
    assert shares == sorted(shares) and shares[-1] == pytest.approx(1.0)
    # your own limit for them stays put in the other loss limits table
    assert all(r["near"]["worst"] >= -.05 - 1e-6 for r in low["limit_table"])
    assert "The limit for Brokerage stays at 5% in every row." in plan_report.markdown(low)


def test_which_accounts_and_limit(market):
    assert soon_and_later({"near_term_limit": "None"}).settings.near_term_limit == \
        schema.NO_LIMIT
    # "same as all accounts" follows the household's limit, as leaving it out does
    same = planner.near_term(soon_and_later(
        {"max_loss_in_one_year_taxable_accounts": "Same as all accounts"}))
    assert (same["limit"], same["set"]) == (.15, False)
    assert soon_and_later({"near_term_limit": "same as all accounts"}) == soon_and_later()
    # the whole household at the household's limit is no group of its own
    assert planner.near_term(soon_and_later({"near_term_accounts": ["Brokerage", "IRA"]})) \
        is None
    both = planner.near_term(soon_and_later({"near_term_accounts": ["IRA", "Brokerage"],
                                             "near_term_limit": .1}))
    assert (both["accounts"], both["label"], both["limit"]) == (
        ["Brokerage", "IRA"], "Brokerage and IRA", .1)
    assert planner.near_term(soon_and_later({"near_term_accounts": ["IRA"]}))["accounts"] == \
        ["IRA"]


@pytest.mark.parametrize("settings, problem", [
    ({"near_term_accounts": "Brokerage"},
     'settings.near_term_accounts: give "all taxable accounts", a list of account names'),
    ({"near_term_accounts": ["Brokrage"]},
     "settings.near_term_accounts: no account named 'Brokrage'"),
    ({"near_term_limit": 10}, "settings.near_term_limit: 10 looks like a percent"),
    # 1 would otherwise mean no limit at all, not 1%
    ({"near_term_limit": 1}, 'settings.near_term_limit: 1 looks like a percent; write 15% '
                             'as "15%", or "none" for no limit of their own'),
    ({"near_term_limit": "ten"}, "settings.near_term_limit: 'ten' is not a number")])
def test_near_term_settings_are_checked(settings, problem):
    with pytest.raises(schema.InputError) as e:
        soon_and_later(settings)
    assert any(p.startswith(problem) for p in e.value.problems)


def test_a_sale_the_limit_of_their_own_needs(market):
    # $120,000 of VOO in the taxable account would lose 36.8% in a year like 2008
    hh = schema.parse({"settings": {"limit": .15}, "accounts": [
        {"name": "Brokerage", "type": "taxable",
         "holdings": [{"symbol": "VOO", "price": 600,
                       "lots": [{"date": "2020-01-02", "shares": 200, "cost": 60_000}]}]},
        SOON["accounts"][1]]}, today=th.TODAY)
    res = plan(hh, market)
    (t,) = [t for t in res["trades"] if t["symbol"] == "VOO"]
    assert t["action"] == "sell" and t["reason"].startswith(
        "VOO fell 37% in 2008. Selling it keeps Brokerage within the 15% limit for this "
        "account.")
    v = next(v for v in res["sale_values"] if v["symbol"] == "VOO")
    assert v["worth"] is None and v["needed_for"] == "the limit for Brokerage"
    assert ("| Not worked out: the sale is needed to keep Brokerage within the 15% limit for "
            "this account. |" in plan_report.markdown(res))


def test_a_sale_that_spares_selling_another_holding(market):
    # with $45,000 of VOO kept, the taxable account needs bonds for its own limit.
    # Moving its cash into AGG is worth less than $1,000, but keeping the cash would
    # mean selling the JEPI instead: one sale either way, and this one is worth more
    hh = schema.parse({"settings": {"limit": .15}, "accounts": [
        {"name": "Brokerage", "type": "taxable", "holdings": [
            {"symbol": "VOO", "price": 600,
             "lots": [{"date": "2020-01-02", "shares": 75, "cost": 22_500}]},
            {"symbol": "QQQ", "price": 600,
             "lots": [{"date": "2021-01-04", "shares": 5, "cost": 2_400}]},
            {"symbol": "JEPI", "price": 57,
             "lots": [{"date": "2023-03-01", "shares": 2_500 / 57, "cost": 2_375}]},
            {"symbol": "VUSXX", "shares": 60_000}]},
        SOON["accounts"][1]],
        "keep": [{"account": "Brokerage", "symbol": "VOO", "at_least": 45_000}]},
        today=th.TODAY)
    res = plan(hh, market)
    v = next(v for v in res["sale_values"] if (v["account"], v["symbol"]) == (
        "Brokerage", "VUSXX"))
    assert v["worth"] < planner.MIN_SALE_VALUE and not v["needed_for"]
    assert [(o["account"], o["symbol"], round(o["dollars"])) for o in v["instead"]] == [
        ("Brokerage", "JEPI", 2500)]
    assert "JEPI" not in {t["symbol"] for t in res["trades"]}
    text = plan_report.markdown(res)
    assert "| Worth over 10 years | If you keep it, the plan sells instead |" in text
    assert f"| {render.money(v['worth'])} | Brokerage JEPI ($2,500) |" in text
    assert "so a sale worth less than $1,000 can still be made" in text


def daily(worst, limit):
    """What-if's daily-data result, made up: the worst year's loss."""
    return {"performed": True, "result": {"loss_floor": {
        "performed": True, "organic_pass": worst >= -limit - 1e-9,
        "worst_gross_annual_loss": worst, "worst_year": 2008}}}


def test_a_limit_that_cant_be_aimed_lower_is_held(market, monkeypatch):
    # what-if's daily data, made up here: the household's worst year 0.5 point
    # worse than its calendar years, and the taxable account losing 20% whatever
    # it holds.  The planner aims both limits lower: the household's to 14.4%, the
    # taxable account's to 9.9%, which the $60,000 of VOO it must keep makes
    # impossible.  So the taxable account's limit is held at 15% and the
    # household's stays aimed lower
    real_check, real_near = planner.K.run_check, planner._near_check

    def check(hh, *args, **kw):
        res = real_check(hh, *args, **kw)
        worst = min(y["your_money"] for y in res["stress"]["years"] if y["judged"])
        res["whatif"] = daily(worst - .005, hh.settings.limit)
        return res

    def near_check(*args, **kw):
        res = real_near(*args, **kw)
        res["whatif"] = daily(-.20, .15)
        return res
    monkeypatch.setattr(planner.K, "run_check", check)
    monkeypatch.setattr(planner, "_near_check", near_check)
    hh = schema.parse({"settings": {"limit": .15}, "accounts": [
        {"name": "Brokerage", "type": "taxable", "holdings": [
            {"symbol": "VOO", "shares": 100, "price": 600},
            {"symbol": "VUSXX", "shares": 100_000}]}, SOON["accounts"][1]],
        "keep": [{"account": "Brokerage", "symbol": "VOO", "at_least": 60_000}]},
        today=th.TODAY)
    res = plan(hh, market)
    assert [(t["limit_used"], t["near_limit_used"], t["reachable"]) for t in res["tries"]] == [
        (.15, .15, True), (pytest.approx(.144, abs=1e-3), pytest.approx(.099), False),
        (pytest.approx(.144, abs=1e-3), .15, True)]
    assert res["held"] == ["near"] and res["fell_back"]
    assert res["limit_used"] == pytest.approx(.144, abs=1e-3)
    assert res["near"]["limit_used"] == .15
    assert worst(res["after"]) >= -res["limit_used"] - 1e-6
    assert worst(res["near"]["after"]) >= -.15 - 1e-6
    text = plan_report.markdown(res)
    assert ("- **The planner aimed below your limits: 14.4% instead of 15% for all your "
            "accounts together, and 15%, the limit itself, for Brokerage.**") in text
    assert ("It couldn't aim the limit for Brokerage any lower with these rules (because of a "
            "holding you keep, for example), so the plan meets it with calendar-year returns "
            "only") in text


def test_a_large_miss_is_tried_once_more_at_the_floor(market, monkeypatch):
    # what-if's daily data, made up here: the taxable account loses 5% whatever it
    # holds, against its own 2% limit.  Aiming 3.1 points lower would go below zero;
    # the planner tries 0.1% instead, and stops there because it can't go lower
    real_near = planner._near_check

    def near_check(*args, **kw):
        res = real_near(*args, **kw)
        res["whatif"] = daily(-.05, .02)
        return res
    monkeypatch.setattr(planner, "_near_check", near_check)
    res = plan(soon_and_later({"near_term_limit": .02}), market)
    # (a rounding miss on the household's side may add a try; the aim stays put)
    near = [t["near_limit_used"] for t in res["tries"]]
    assert near[0] == .02 and len(near) >= 2
    assert near[1:] == [pytest.approx(.001)] * (len(near) - 1)
    assert res["near"]["limit_used"] == pytest.approx(.001)
    assert worst(res["near"]["after"]) >= -.001 - 1e-6


def test_whole_years_are_not_read_as_a_percent():
    assert soon_and_later({"horizon_years": 10}).settings.horizon_years == 10


@pytest.mark.parametrize("text, value", [
    ("none", schema.NO_LIMIT), (" No ", schema.NO_LIMIT), ("10", .1), ("12.5%", .125),
    ("abc", None), ("", None)])
def test_reading_a_limit_of_their_own(text, value):
    got = cli._parse_near(text)
    assert got is None if value is None else got == pytest.approx(value)


def test_plan_asks_for_the_limit_of_the_money_you_may_need_soon(market, tmp_path, monkeypatch,
                                                               capsys):
    path = tmp_path / "household.json"
    path.write_text(json.dumps({"settings": {"limit": .15}, **SOON}))
    monkeypatch.setattr("household.market.YahooMarket", lambda refresh=False: market)
    monkeypatch.setattr(classify, "near_copy_chains", lambda: th.CHAINS)
    monkeypatch.setattr(planner, "core_funds", lambda: dict(planner.CORE_FALLBACK))
    monkeypatch.setattr(cli, "_interactive", lambda: True)
    answers = []

    def answer(prompt=""):
        if not answers:
            raise EOFError
        return answers.pop(0)
    monkeypatch.setattr("builtins.input", answer)
    args = ["plan", str(path), "--out", str(tmp_path), "--no-whatif"]

    def saved():
        return json.loads((tmp_path / "household_plan.json").read_text())["near"]

    # Enter four times: both tables' usual limits, the file's 15%, and Brokerage
    # follows it
    answers[:] = ["", "", "", ""]
    assert cli.main(args) == 0
    out = capsys.readouterr().out
    assert out.count("Reading prices and fund data") == 1
    assert "Brokerage is your taxable account. With only the" in out
    # the tables of limits say what "Expected gain" is
    assert out.count("\"Expected gain\" is the mean gain of all your accounts together over "
                     "one year\nwith that plan.") == 2
    assert "Household gain a year" not in out and "Expected gain a year" not in out
    assert "<- the household's limit" in out
    assert ("Planning with these loss limits: 15% for all your accounts together and 15% for "
            "Brokerage.") in out
    assert "Return of this account in past bad years:" in out
    assert "All accounts: " in out and "their money" not in out and "its money" not in out
    assert f"  2008  {'+2.8%':>19}{'-15.0%':>19}" in out
    assert (saved()["limit"], saved()["set"]) == (.15, False)

    # none: shown, not limited
    answers[:] = ["", "", "", "none"]
    assert cli.main(args) == 0
    assert ("Planning with these loss limits: 15% for all your accounts together and none for "
            "Brokerage alone.") in capsys.readouterr().out
    assert (saved()["limit"], saved()["set"]) == (None, True)

    # a wrong answer is asked again
    answers[:] = ["", "", "", "abc", "5"]
    assert cli.main(args) == 0
    assert "Type a number between 0 and 100, such as 10 for 10%, or none." in \
        capsys.readouterr().out
    assert saved()["limit"] == .05

    # --near-limit skips the question
    answers[:] = ["", ""]
    assert cli.main(args + ["--near-limit", "10"]) == 0
    assert "<- the household's limit" not in capsys.readouterr().out

    # --limit skips only the first question: prices are read before the second
    answers[:] = ["", "10"]
    assert cli.main(args + ["--limit", "15"]) == 0
    out = capsys.readouterr().out
    assert out.count("Reading prices and fund data") == 1
    assert ("Planning with these loss limits: 15% for all your accounts together and 10% for "
            "Brokerage.") in out
    assert saved()["limit"] == .1

    # no answer: nothing planned
    answers[:] = ["", "", ""]
    assert cli.main(args) == 1
    assert "You gave no limit for your taxable accounts, so nothing was planned." in \
        capsys.readouterr().err


# --------------------------------------------------------------------------
# the retirement accounts' own limit, and none for the household as a whole
# --------------------------------------------------------------------------
def apart(retirement=.15, taxable=.02, **settings):
    """SOON with no limit for all accounts together: the IRA and the Brokerage
    account each with a limit of their own."""
    return soon_and_later({"limit": "none", "retirement_limit": retirement,
                           "near_term_limit": taxable, **settings})


@pytest.fixture(scope="module")
def separate(market):
    return plan(apart(), market)


def test_each_group_has_its_own_limit_and_the_household_none(separate):
    res = separate
    assert (res["limit"], res["limit_used"], res["limit_table"]) == (None, None, [])
    r, n = res["retirement"], res["near"]
    assert (r["kind"], r["accounts"], r["limit"], r["set"], r["reachable"]) == (
        "retirement", ["IRA"], .15, True, True)
    assert -.15 - 1e-6 <= worst(r["after"]) < -.149      # the IRA uses its room
    assert -.02 - 1e-6 <= worst(n["after"]) < -.018
    # the household's loss is whatever the two groups add up to
    assert worst(n["after"]) > worst(res["after"]) > worst(r["after"])
    assert res["no_limit_accounts"] == [] and res["other_accounts"] is None
    # the IRA's table: 5% to 30% and none; the Brokerage account's: 1% to 5% and none,
    # with no household row
    assert [(x["limit"], x["yours"]) for x in res["retirement_table"]] == [
        (.05, False), (.10, False), (.15, True), (.20, False), (.25, False), (.30, False),
        (None, False)]
    shares = [x["retirement"]["stocks_share"] for x in res["retirement_table"]]
    assert shares == sorted(shares) and shares[-1] == pytest.approx(1.0)
    assert [x["limit"] for x in res["near_table"]] == [.01, .02, .03, .04, .05, None]
    assert not any(x["household"] for x in res["near_table"])
    (agg,) = [t for t in res["trades"] if (t["account"], t["symbol"]) == ("IRA", "AGG")]
    assert agg["reason"] == "Keeps IRA within the 15% limit for this account."
    (spym,) = [t for t in res["trades"] if (t["account"], t["symbol"]) == ("IRA", "SPYM")]
    assert spym["reason"] == ("Puts more of the money in stocks, as far as the 15% limit for "
                              "IRA allows. Dividends aren't taxed in this account.")


def test_the_report_shows_the_check_with_daily_prices(separate):
    def daily(worst, year, within, years):
        return {"performed": True, "worst": worst, "worst_year": year, "within": within,
                "years": [{"year": y, "return": r, "judged": j} for y, r, j in years]}
    res = copy.deepcopy(separate)
    res["after"]["daily"] = daily(-.155, 2008, None, [(2008, -.155, True), (2020, .12, True),
                                                      (2022, -.12, True)])
    res["retirement"]["after"]["daily"] = daily(-.149, 2008, True, [
        (2008, -.149, True), (2020, .13, True), (2022, -.13, True)])
    res["near"]["after"]["daily"] = daily(-.021, 2022, False, [
        (2008, -.01, True), (2020, .02, True), (2022, -.021, False)])
    text = plan_report.markdown(res)
    see = ('Based on daily prices in those years (see "Losses in past bad years, before and '
           'after" below), the worst year is')
    assert (f"There is no limit for all your accounts together. {see} 2008, with a return of "
            f"-15.5%.\n") in text
    assert f"{see} 2008, with a return of -14.9%, which is within the limit.\n" in text
    assert f"{see} 2022, with a return of -2.1%, which is **past the limit**.\n" in text
    assert "## Losses in past bad years, before and after\n" in text
    assert "what-if" not in text
    # the table "see below" points to: after the calendar-year returns, before the groups
    table = ("| Year | All accounts | IRA | Brokerage |\n|---|---:|---:|---:|\n"
             "| 2008 | -15.5% | -14.9% | -1.0% |\n| 2020 | +12.0% | +13.0% | +2.0% |\n"
             "| 2022 | -12.0% | -13.0% | — |\n")
    assert table in text
    assert ("A dash means that daily prices cover less than 90% of the money in that year."
            in text)
    assert (text.index("## Losses in past bad years, before and after")
            < text.index("**With daily prices.** The returns above use each holding's return "
                         "over the whole calendar year.")
            < text.index("## Losses by group of accounts"))
    # without the check (--no-whatif), no table
    assert "**With daily prices.**" not in plan_report.markdown(separate)


def test_one_groups_limit_doesnt_move_the_other(market, separate):
    def ira(res):
        return {t["symbol"]: round(t["dollars"]) for t in res["trades"]
                if t["account"] == "IRA"}
    for taxable in (.05, "none"):
        other = plan(apart(taxable=taxable), market)
        assert ira(other) == ira(separate)
    looser = plan(apart(retirement=.25), market)
    assert ({t["symbol"]: round(t["dollars"]) for t in looser["trades"]
             if t["account"] == "Brokerage"}
            == {t["symbol"]: round(t["dollars"]) for t in separate["trades"]
                if t["account"] == "Brokerage"})
    assert looser["retirement"]["after"]["mix"]["stocks"]["your_share"] > \
        separate["retirement"]["after"]["mix"]["stocks"]["your_share"]


def test_the_report_without_a_household_limit(separate):
    text = plan_report.markdown(separate)
    assert ("Your loss limits for one calendar year:\n\n"
            "- IRA (your retirement account): 15% of the value of this account.\n"
            "- Brokerage (your taxable account): 2% of the value of this account.\n"
            "- All your accounts together: no limit.\n") in text
    assert ". There is no limit for all your accounts together." in text
    assert ("- **IRA:** 0.0% in stocks now, 50.7% after the trades. In 2008, this account "
            "would have returned +2.8% as it is now and -15.0% after the trades;") in text
    assert ("| Year | Before the trades | After the trades |\n|---|---:|---:|\n"
            in text)                                         # no verdict column
    assert "| Year | IRA: before | after | Brokerage: before | after |" in text
    assert "## Other loss limits" not in text
    assert "## Other limits for IRA" in text and "## Other limits for Brokerage" in text
    assert "| 15% (yours) | 50.7% | -15.0% (2008) |" in text
    assert ('or change "max_loss_in_one_year_retirement_accounts" in the settings of your '
            'household file ("none" means no limit for this account alone).') in text
    assert (': see the tables "Other limits for IRA" and "Other limits for Brokerage".'
            in text)
    assert ("Your loss limits decide how much moves. With 50.7% in stocks, IRA would have lost "
            "15.0% in 2008; the limit for this account is 15%. With 12.3% in stocks, Brokerage "
            "would have lost 1.9% in 2022; the limit for this account is 2%.") in text
    assert ("In each past bad year, the loss stays within your limits: 15% for IRA and 2% for "
            "Brokerage.") in text


def test_an_account_with_no_limit_at_all(market):
    # the IRA under no group: no limit at all, so the plan puts it all in stocks
    res = plan(apart(retirement_accounts=[]), market)
    assert res["retirement"] is None and res["retirement_table"] == []
    assert res["no_limit_accounts"] == ["IRA"]
    assert buys(res, "IRA") == {"SPYM"}
    (spym,) = [t for t in res["trades"] if (t["account"], t["action"]) == ("IRA", "buy")]
    assert spym["reason"].startswith("This account has no loss limit")
    assert ("- IRA: no limit at all, so the plan puts it where it is expected to grow the "
            "most.\n") in plan_report.markdown(res)
    # "none" for the retirement accounts: the same plan, and their table to choose from
    none = plan(apart(retirement="none"), market)
    assert none["no_limit_accounts"] == ["IRA"] and buys(none, "IRA") == {"SPYM"}
    r = none["retirement"]
    assert (r["limit"], r["limit_used"], r["set"]) == (None, None, False)
    assert [(x["limit"], x["yours"]) for x in none["retirement_table"]][-2:] == [
        (.30, False), (None, True)]
    assert "- IRA (your retirement account): no limit for this account alone.\n" in \
        plan_report.markdown(none)


def test_no_limit_anywhere_plans_nothing(market):
    with pytest.raises(planner.PlanError, match="no loss limit is set"):
        plan(soon_and_later({"limit": "none"}), market)


def test_a_retirement_limit_beside_the_household_limit(market, soon):
    res = plan(soon_and_later({"retirement_limit": .12}), market)
    r = res["retirement"]
    assert (r["limit"], r["set"]) == (.12, True)
    assert worst(r["after"]) >= -.12 - 1e-6 and worst(res["after"]) >= -.15 - 1e-6
    # the IRA holds fewer stocks than with the household's limit alone
    assert r["after"]["mix"]["stocks"]["your_share"] < \
        soon["near"]["rest"]["after"]["mix"]["stocks"]["your_share"]
    # it keeps its 12% in every row of the other loss limits
    assert all(x["retirement"]["worst"] >= -.12 - 1e-6 for x in res["limit_table"])
    text = plan_report.markdown(res)
    assert "The limit for IRA stays at 12% in every row." in text
    assert ("| Limit for all your accounts | Your money in stocks | Your worst past year | "
            "Your loss in that year | Worst past year for IRA | Worst past year for Brokerage "
            "|") in text
    assert ("Each row is the plan worked out again with a different limit for IRA; "
            "everything else stays the same, including the 15% limit for all your accounts "
            "together. A lower limit keeps more of this account in bonds and cash.") in text
    # a looser limit for the IRA than the household's still counts on its own money
    assert plan(soon_and_later({"retirement_limit": .5}), market)["retirement"]["limit"] == .5


def test_the_retirement_accounts_are_every_account_not_taxable():
    hh = schema.parse({"settings": {"limit": "none", "retirement_limit": .2}, "accounts": [
        {"name": "Joint", "type": "taxable", "holdings": [{"symbol": "VTI", "shares": 1}]},
        {"name": "Roth", "type": "roth", "holdings": [{"symbol": "VTI", "shares": 1}]},
        {"name": "HSA", "type": "hsa", "holdings": [{"symbol": "VTI", "shares": 1}]},
        {"name": "401(k)", "type": "401k", "holdings": [{"symbol": "VTI", "shares": 1}]}]},
        today=th.TODAY)
    assert planner.retirement(hh)["accounts"] == ["Roth", "HSA", "401(k)"]
    # an account listed under the taxable limit isn't a retirement account too
    hh.settings.near_term_accounts = ["Joint", "HSA"]
    assert planner.retirement(hh)["accounts"] == ["Roth", "401(k)"]
    hh.settings.retirement_accounts = ["401(k)"]
    assert planner.retirement(hh)["label"] == "401(k)"
    # no limit of their own: no group
    hh.settings.retirement_limit = schema.NO_LIMIT
    assert planner.retirement(hh) is None


@pytest.mark.parametrize("settings, problem", [
    ({"retirement_accounts": "IRA"},
     'settings.retirement_accounts: give "all retirement accounts", a list of account names'),
    ({"retirement_accounts": ["Ira"]}, "settings.retirement_accounts: no account named 'Ira'"),
    ({"retirement_limit": 12}, "settings.retirement_limit: 12 looks like a percent"),
    ({"limit": 1}, 'settings.limit: 1 looks like a percent; write 15% as "15%", or "none" for '
                   'no limit for all accounts together')])
def test_retirement_settings_are_checked(settings, problem):
    with pytest.raises(schema.InputError) as e:
        soon_and_later(settings)
    assert any(p.startswith(problem) for p in e.value.problems)


def test_an_account_under_both_limits_is_named():
    hh = soon_and_later({"retirement_accounts": ["IRA", "Brokerage"], "retirement_limit": .2})
    assert hh.warnings == ["settings: Brokerage is listed under both "
                           "settings.taxable_accounts_limit_applies_to and "
                           "settings.retirement_accounts, so both limits apply."]
    # without a limit of their own the list limits nothing: no warning
    assert soon_and_later({"retirement_accounts": ["IRA", "Brokerage"]}).warnings == []


def test_the_check_without_a_household_limit(market):
    res = planner.K.run_check(apart(), market, today=th.TODAY, with_whatif=False,
                              chains=th.CHAINS)
    assert [y["within"] for y in res["stress"]["years"]] == [None, None, None]
    assert res["stress"]["breaches"] == []
    text = render.markdown(res)
    assert ("You set no loss limit for all your accounts together, so this report doesn't "
            "check the losses below against a limit.") in text
    assert "| 2008 | +2.8% | +2.8% | 100% |\n" in text          # no column for a limit
    assert "Within your" not in text


def test_plan_asks_for_the_retirement_limit(market, tmp_path, monkeypatch, capsys):
    path = tmp_path / "household.json"
    path.write_text(json.dumps({"settings": {
        "max_loss_in_one_year_all_accounts": "none",
        "max_loss_in_one_year_retirement_accounts": "15%",
        "max_loss_in_one_year_taxable_accounts": "2%"}, **SOON}))
    monkeypatch.setattr("household.market.YahooMarket", lambda refresh=False: market)
    monkeypatch.setattr(classify, "near_copy_chains", lambda: th.CHAINS)
    monkeypatch.setattr(planner, "core_funds", lambda: dict(planner.CORE_FALLBACK))
    monkeypatch.setattr(cli, "_interactive", lambda: True)
    answers = []

    def answer(prompt=""):
        if not answers:
            raise EOFError
        return answers.pop(0)
    monkeypatch.setattr("builtins.input", answer)
    args = ["plan", str(path), "--out", str(tmp_path), "--no-whatif"]

    def saved():
        return json.loads((tmp_path / "household_plan.json").read_text())

    # "none" for all accounts: no household question; Enter four times keeps the
    # file's tables and limits
    answers[:] = ["", "", "", ""]
    assert cli.main(args) == 0
    out = capsys.readouterr().out
    assert "The loss limit is the most your money may lose" not in out
    assert out.count("Reading prices and fund data") == 1
    assert "IRA is your retirement account: money for later" in out
    assert "    15%   50.8%" in out and "<- household file" in out
    assert "Brokerage is your taxable account: money you may need within a few years" in out
    assert ("Planning with these loss limits: none for all your accounts together, 15% for IRA "
            "and 2% for Brokerage.") in out
    assert "\nIRA: " in out and f"  2008  {'+2.8%':>19}{'-15.0%':>19}" in out
    assert (saved()["limit"], saved()["retirement"]["limit"], saved()["near"]["limit"]) == (
        None, .15, .02)

    # answers: 20% for the IRA, none for Brokerage
    answers[:] = ["", "20", "", "none"]
    assert cli.main(args) == 0
    assert ("Planning with these loss limits: none for all your accounts together, 20% for IRA "
            "and none for Brokerage alone.") in capsys.readouterr().out
    assert (saved()["retirement"]["limit"], saved()["near"]["limit"]) == (.2, None)

    # --retirement-limit skips its question, not the next one
    answers[:] = ["", "3"]
    assert cli.main(args + ["--retirement-limit", "10"]) == 0
    out = capsys.readouterr().out
    assert "IRA is your retirement account" not in out
    assert out.count("Reading prices and fund data") == 1
    assert (saved()["retirement"]["limit"], saved()["near"]["limit"]) == (.1, .03)

    # no answer: nothing planned
    answers[:] = []
    assert cli.main(args) == 1
    assert "You gave no limit for your retirement accounts, so nothing was planned." in \
        capsys.readouterr().err


def test_the_retirement_question_with_a_household_limit(tmp_path, market, monkeypatch, capsys):
    path = tmp_path / "household.json"
    path.write_text(json.dumps({"settings": {
        "max_loss_in_one_year_all_accounts": "15%",
        "max_loss_in_one_year_retirement_accounts": "15%",
        "max_loss_in_one_year_taxable_accounts": "2%"}, **SOON}))
    monkeypatch.setattr("household.market.YahooMarket", lambda refresh=False: market)
    monkeypatch.setattr(classify, "near_copy_chains", lambda: th.CHAINS)
    monkeypatch.setattr(planner, "core_funds", lambda: dict(planner.CORE_FALLBACK))
    monkeypatch.setattr(cli, "_interactive", lambda: True)
    answers = [""] * 10                      # Enter keeps the file's tables and limits

    def answer(prompt=""):
        if not answers:
            raise EOFError
        return answers.pop(0)
    monkeypatch.setattr("builtins.input", answer)
    assert cli.main(["plan", str(path), "--out", str(tmp_path), "--no-whatif"]) == 0
    out = capsys.readouterr().out
    assert ("IRA is your retirement account: money for later, with years to recover from a bad "
            "one.\nThe household's 15% limit covers it too; a limit for this account adds a "
            "second\none, counted on the value of this account alone.") in out
    assert out.count("\"Expected gain\" is the mean gain of all your accounts together over "
                     "one year\nwith that plan.") == 3
    assert "their money" not in out and "its money" not in out


def test_none_for_all_accounts_asks_for_each_groups_limit(market, tmp_path, monkeypatch,
                                                          capsys):
    path = tmp_path / "household.json"
    path.write_text(json.dumps({"settings": {"limit": .15}, **SOON}))
    monkeypatch.setattr("household.market.YahooMarket", lambda refresh=False: market)
    monkeypatch.setattr(classify, "near_copy_chains", lambda: th.CHAINS)
    monkeypatch.setattr(planner, "core_funds", lambda: dict(planner.CORE_FALLBACK))
    monkeypatch.setattr(cli, "_interactive", lambda: True)
    answers, prompts = ["", "none", "", "12", "", ""], []

    def answer(prompt=""):
        prompts.append(prompt)
        return answers.pop(0)
    monkeypatch.setattr("builtins.input", answer)
    assert cli.main(["plan", str(path), "--out", str(tmp_path), "--no-whatif"]) == 0
    out = capsys.readouterr().out
    assert prompts[1] == ("\nLoss limit for all your accounts together: 15% (from your "
                          "household file).\nPress Enter to keep it, or type another for "
                          "this run, for example 10 for 10%,\nor none to give your "
                          "retirement and taxable accounts a limit each instead: ")
    assert prompts[3] == ("\nLoss limit for IRA: none (the default).\nPress Enter to keep "
                          "it, or type another for this run, for example 15 for 15%,\nor "
                          "none for no limit of its own: ")
    assert ("Planning with these loss limits: none for all your accounts together, 12% for IRA "
            "and none for Brokerage alone.") in out
    # the same from the command line
    assert cli.main(["plan", str(path), "--out", str(tmp_path), "--no-whatif", "--limit",
                     "none", "--retirement-limit", "12", "--near-limit", "4"]) == 0
    assert ("Planning with these loss limits: none for all your accounts together, 12% for IRA "
            "and 4% for Brokerage.") in capsys.readouterr().out


# --------------------------------------------------------------------------
# which loss limits each table compares: the lowest, the highest and the step
# --------------------------------------------------------------------------
def _limits(rows):
    return [None if r["limit"] is None else round(r["limit"], 6) for r in rows]


@pytest.mark.parametrize("text, limits", [
    ("1% to 5% in steps of 1%", (.01, .02, .03, .04, .05)),
    ("0.5 3 0.5", (.005, .01, .015, .02, .025, .03)),        # 0.5 is 0.5% here
    ("2% to 9% in steps of 3%", (.02, .05, .08, .09)),       # the highest is always a row
    ([5, 30, 5], (.05, .10, .15, .20, .25, .30)),
    ("4,4,1", (.04,)),
])
def test_reading_the_limits_to_compare(text, limits):
    assert schema.parse_ladder(text).limits() == pytest.approx(limits)


@pytest.mark.parametrize("text, problem", [
    ("1 5", "give three numbers, the lowest limit, the highest and the step"),
    ("5 1 1", "the lowest limit, 5%, is above the highest, 1%"),
    ("1 5 0", "the step must be above 0%"),
    ("0 5 1", "the lowest limit must be above 0%"),
    ("1 100 10", "the highest limit must be below 100%"),
    ("0.5 20 0.5", "that makes 40 limits, each a plan of its own; the most is 20"),
])
def test_limits_to_compare_that_cant_be_used(text, problem):
    with pytest.raises(ValueError) as exc:
        schema.parse_ladder(text)
    assert problem in str(exc.value)


def test_the_file_sets_the_limits_to_compare():
    s = soon_and_later({"loss_limits_to_compare_taxable_accounts":
                        "2% to 6% in steps of 2%"}).settings
    assert s.near_term_table.limits() == pytest.approx((.02, .04, .06))
    assert s.limit_table == schema.DEFAULT_LADDERS["limit_table"]
    assert [schema.Settings().limit_table.text(), schema.Settings().retirement_table.text(),
            schema.Settings().near_term_table.text()] == [
        "5% to 20% in steps of 5%", "5% to 30% in steps of 5%", "1% to 5% in steps of 1%"]
    with pytest.raises(schema.InputError) as exc:
        soon_and_later({"loss_limits_to_compare_all_accounts": "5% to 20%"})
    assert ("settings.loss_limits_to_compare_all_accounts: give three numbers"
            in str(exc.value))


def test_the_report_tables_compare_the_limits_you_choose(market):
    res = plan(soon_and_later({"loss_limits_to_compare_all_accounts": "10 20 10",
                               "loss_limits_to_compare_taxable_accounts": "2 6 2"}), market)
    assert _limits(res["limit_table"]) == [.10, .15, .20]          # yours, 15%, is added
    assert _limits(res["near_table"]) == [.02, .04, .06, .15, None]  # and the household's
    res = plan(apart(**{"loss_limits_to_compare_retirement_accounts": "10% to 40% in steps "
                                                                      "of 10%"}), market)
    assert _limits(res["retirement_table"]) == [.10, .15, .20, .30, .40, None]


def test_plan_asks_which_limits_to_compare(market, tmp_path, monkeypatch, capsys):
    path = tmp_path / "household.json"
    path.write_text(json.dumps({"settings": {
        "max_loss_in_one_year_all_accounts": "none",
        "max_loss_in_one_year_retirement_accounts": "15%",
        "max_loss_in_one_year_taxable_accounts": "2%"}, **SOON}))
    monkeypatch.setattr("household.market.YahooMarket", lambda refresh=False: market)
    monkeypatch.setattr(classify, "near_copy_chains", lambda: th.CHAINS)
    monkeypatch.setattr(planner, "core_funds", lambda: dict(planner.CORE_FALLBACK))
    monkeypatch.setattr(cli, "_interactive", lambda: True)
    answers, prompts = [], []

    def answer(prompt=""):
        prompts.append(prompt)
        if not answers:
            raise EOFError
        return answers.pop(0)
    monkeypatch.setattr("builtins.input", answer)
    args = ["plan", str(path), "--out", str(tmp_path), "--no-whatif"]

    def first_column(out):
        block = out.split("The plan at these limits for Brokerage")[1].split("\n\n", 1)[1]
        rows = []
        for line in block.splitlines()[1:]:
            if not line.startswith("  "):
                break
            rows.append(line.split()[0])
        return rows

    # Enter keeps the IRA's table; a wrong answer is asked again; "2 6 2" is 2% to 6%
    # in steps of 2%, and the report's table uses the same rows
    answers[:] = ["", "", "1 2", "2 6 2", ""]
    assert cli.main(args) == 0
    out = capsys.readouterr().out
    assert prompts[0] == ("\nLoss limits to compare for IRA: 5% to 30% in steps of 5% (the "
                          "default).\nPress Enter to keep them, or type others for this run: "
                          "the lowest, the highest and the step,\nfor example 10 25 5 or 10% "
                          "to 25% in steps of 5%: ")
    assert prompts[1].startswith("\nLoss limit for IRA: 15% (from your household file).\n")
    assert "Loss limits to compare for Brokerage: 1% to 5% in steps of 1% (the default)." \
        in prompts[2]
    assert ("Give three numbers, the lowest limit, the highest and the step, such as "
            '"1% to 5% in steps of 1%".') in out
    assert first_column(out) == ["2%", "4%", "6%", "none"]
    saved = json.loads((tmp_path / "household_plan.json").read_text())
    assert _limits(saved["near_table"]) == [.02, .04, .06, None]
    assert _limits(saved["retirement_table"]) == [.05, .10, .15, .20, .25, .30, None]

    # --near-table sets the rows and skips that question, not the limit's
    prompts.clear()
    answers[:] = ["", "", ""]
    assert cli.main(args + ["--near-table", "1,3,1"]) == 0
    assert first_column(capsys.readouterr().out) == ["1%", "2%", "3%", "none"]
    assert sum("Loss limits to compare" in p for p in prompts) == 1

    # rows the household file sets are offered as the file's
    data = json.loads(path.read_text())
    data["settings"]["loss_limits_to_compare_taxable_accounts"] = "1% to 3% in steps of 1%"
    path.write_text(json.dumps(data))
    prompts.clear()
    answers[:] = ["", "", "", ""]
    assert cli.main(args) == 0
    assert ("Loss limits to compare for Brokerage: 1% to 3% in steps of 1% (from your "
            "household file).") in prompts[2]
    assert first_column(capsys.readouterr().out) == ["1%", "2%", "3%", "none"]

    # three numbers are needed on the command line too
    with pytest.raises(SystemExit):
        cli.main(args + ["--near-table", "1,2"])
    assert "give three numbers" in capsys.readouterr().err


# --------------------------------------------------------------------------
# the old portfolio tool's stress tests and Monte Carlo risk profile, per account
# --------------------------------------------------------------------------
def test_each_account_is_checked_on_its_own(market, monkeypatch):
    seen = []

    def whatif(positions, s, total):
        seen.append(({p.account.name for p in positions}, s.limit))
        return th.WHATIF
    monkeypatch.setattr(planner.K, "run_whatif", whatif)
    limits = [(.15, "all your accounts", ["Brokerage", "IRA"]), (.05, "Brokerage", ["Brokerage"])]
    out = planner.each_account_check(soon_and_later(), market, th.TODAY, th.CHAINS, limits)
    # one check per account, each on that account alone, judged by the lowest limit
    # that covers it
    assert seen == [({"Brokerage"}, .05), ({"IRA"}, .15)]
    assert [(c["account"], c["limit"], c["covers"], c["together"]) for c in out] == [
        ("Brokerage", .05, "Brokerage", False), ("IRA", .15, "all your accounts", True)]
    assert [round(c["value"]) for c in out] == [100_000, 400_000]
    assert out[0]["whatif"] is th.WHATIF
    # an account no limit covers is checked too, and not judged
    (free,) = planner.each_account_check(soon_and_later(), market, th.TODAY, th.CHAINS,
                                         [(.05, "Brokerage", ["Brokerage"])])[1:]
    assert (free["account"], free["limit"]) == ("IRA", None) and seen[-1] == ({"IRA"}, 1.0)


def test_the_report_shows_each_accounts_checks(soon):
    checks = [{"account": "Brokerage", "type": "taxable", "value": 100_000.0, "limit": .05,
               "covers": "Brokerage", "together": False, "whatif": th.WHATIF},
              {"account": "IRA", "type": "traditional", "value": 400_000.0, "limit": .15,
               "covers": "all your accounts", "together": True, "whatif": th.WHATIF}]
    text = plan_report.markdown({**soon, "account_checks": checks})
    head = "## Stress tests and Monte Carlo risk profile of each account"
    assert text.index("## If the mean yearly return of stocks") < text.index(head)
    sec = text[text.index(head):]
    sec = sec[:sec.index("\n## ", 1)]
    assert "It uses actual daily prices and changes none of them." in sec
    assert sec.index("### Brokerage") < sec.index("### IRA")
    assert "After the trades, this account holds $100,000. The limit for this account is 5%." in sec
    assert ("After the trades, this account holds $400,000. The limit that covers this account is "
            "15%, for all your accounts together. So this account alone can lose more than "
            "15% in a year, as long as all your accounts together lose no more than 15%.") in sec
    assert "- **Each holding's share of this account:** VOO 50.0%, AAPL 20.0%, BND 20.0% and " \
           "VUSXX 10.0%." in sec
    assert "#### Past bad years, with daily prices" in sec
    assert ("| Year | Return | Largest fall within the year | This account with price data | "
            "Within the 5% limit? |") in sec
    assert "| 2008 | -32.6% | -41.0% | 100% | **no** |" in sec
    assert "#### Where this account might be after 1 year" in sec
    assert ("| After | Median | Mean | Probability of ending with less than you started | 5th "
            "percentile | 1st percentile |") in sec
    assert "| 1 year | +15.0% | +16.0% | 14% | -15.0% | -29.0% |" in sec
    assert ("Over that period, this account, as it will be invested after the trades, would "
            "have grown 11.0% a year, with an annualized volatility (standard deviation) of "
            "12.0%.") in sec
    assert "Each number is the total change of this account over that time" in sec
    for old in ("Other limits over 10 years", "simulated paths", "Planner's 7%", "your money"):
        assert old not in sec, old
    # with --no-whatif, the section says so
    assert ("These checks didn't run, because you turned them off with --no-whatif."
            in plan_report.markdown(soon))


def test_the_old_simulation_setting_is_ignored_with_a_note(tmp_path, market, monkeypatch,
                                                           capsys):
    hh = soon_and_later({"stock_returns_to_simulate": ["history", "12%"]})
    assert ('settings: "stock_returns_to_simulate" is no longer used, because the plan '
            "report's simulation of other limits over 10 years was taken out. You can delete "
            "this line.") in hh.warnings
    # plan says so when it reads the file
    doc = json.loads(open(th.EXAMPLE).read())
    doc["settings"]["stock_returns_to_simulate"] = ["history"]
    path = tmp_path / "household.json"
    path.write_text(json.dumps(doc))
    monkeypatch.setattr("household.market.YahooMarket", lambda refresh=False: market)
    monkeypatch.setattr(classify, "near_copy_chains", lambda: th.CHAINS)
    assert cli.main(["plan", str(path), "--out", str(tmp_path), "--no-whatif"]) == 0
    assert ("In your file's settings, \"stock_returns_to_simulate\" is no longer used, because "
            "the plan report's simulation of other limits over 10 years was taken out. You can "
            "delete this line.") in capsys.readouterr().out


def test_the_years_ahead_example_uses_your_own_stocks_return():
    """With a stocks return above 10%, yours is not the first gain column."""
    lines = []
    row = {"yours": True, "your_money": 100_000.0, "expected_gain": 6_000.0,
           "gains": [{"stocks_return": .10, "yours": False, "expected_gain": 5_000.0},
                     {"stocks_return": .12, "yours": True, "expected_gain": 6_000.0},
                     {"stocks_return": .13, "yours": False, "expected_gain": 6_500.0}]}
    plan_report._push_years_ahead(lines.append, [row], ["10% (yours)"], "Limit")
    text = "\n".join(lines)
    assert ("For example, with your plan and stocks at 12%, the gain in one year is $6,000, "
            "which is 6.0% of your money; over 10 years it adds up to $79,085, not 10 times "
            "$6,000.") in text
    assert "|  | 12% | $19,102 | $33,823 | $79,085 |" in text
