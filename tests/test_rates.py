"""What cash and bond funds earn at today's rates (household/rates.py), on fixed data:
no network.  The curves are the US Treasury's of 9 December 2026 and the corporate
spread FRED's of 8 December 2026."""
import os
import time

import pytest

import test_household as th
import test_planner as tp
from household import check, classify, plan_report, planner, rates as R, render, schema
from household.market import StaticMarket, YahooMarket, _fee
from household.schema import Holding

NOMINAL_CSV = (
    'Date,"1 Mo","1.5 Month","2 Mo","3 Mo","4 Mo","6 Mo","1 Yr","2 Yr","3 Yr","5 Yr","7 Yr",'
    '"10 Yr","20 Yr","30 Yr"\n'
    "12/09/2026,4.30,4.33,4.35,4.38,4.48,4.54,4.70,4.78,4.74,4.78,4.84,4.92,5.35,5.31\n"
    "12/08/2026,4.29,4.32,4.36,4.37,4.47,4.54,4.71,4.83,4.81,4.85,4.92,5.01,5.42,5.38\n")
REAL_CSV = ('Date,"5 YR","7 YR","10 YR","20 YR","30 YR"\n'
            "12/09/2026,2.64,2.71,2.81,3.04,3.18\n12/08/2026,2.72,2.79,2.88,3.11,3.24\n")
FRED_CSV = ("observation_date,BAMLC0A0CM,BAMLC1A0C13Y,BAMLC2A0C35Y,BAMLC3A0C57Y,"
            "BAMLC4A0C710Y,BAMLC7A0C1015Y,BAMLC8A0C15PY\n"
            "2026-12-04,0.94,0.66,0.83,0.98,1.13,1.13,1.12\n"
            "2026-12-07,0.96,0.67,0.85,1.00,1.15,1.15,1.13\n"
            "2026-12-08,0.95,0.67,0.84,0.99,1.14,1.14,1.12\n"
            "2026-12-09,.,.,.,.,.,.,.\n")

_DAY, _SPREADS = R.parse_fred(FRED_CSV)
RATES = R.Rates(as_of="2026-12-09", nominal=R.parse_curve(NOMINAL_CSV)[1],
                real=R.parse_curve(REAL_CSV)[1], corporate_spread=_SPREADS["BAMLC0A0CM"],
                spread_as_of=_DAY,
                # 1-3 years 0.67%, 3-5 0.84%, 5-7 0.99%, 7-10 1.14%, 10-15 1.14%, 15+ 1.12%
                corporate_spreads=tuple(sorted((y, _SPREADS[s]) for s, y in R.SPREAD_BY_YEARS)))

FEES = {"AGG": .0003, "BND": .0003, "SGOV": .0009, "SHV": .0015, "VBTLX": .0004}
META = {
    **{k: {**v, "expense_ratio": FEES.get(k)} for k, v in tp.META.items()},
    "VAIPX": dict(quote_type="MUTUALFUND", name="Vanguard Inflation-Protected Secs Adm",
                  category="Inflation-Protected Bond", expense_ratio=.001, **{"yield": .0523}),
    "VTIP": dict(quote_type="ETF",
                 name="Vanguard Short-Term Inflation-Protected Securities Index Fund ETF Shares",
                 category="Short-Term Inflation-Protected Bond", expense_ratio=.0003,
                 **{"yield": .0482}),
    "IEF": dict(quote_type="ETF", name="iShares 7-10 Year Treasury Bond ETF",
                category="Long Government", expense_ratio=.0015, **{"yield": .0406}),
    "TLT": dict(quote_type="ETF", name="iShares 20+ Year Treasury Bond ETF",
                category="Long Government", expense_ratio=.0015, **{"yield": .048}),
    "LQD": dict(quote_type="ETF", name="iShares iBoxx $ Investment Grade Corporate Bond ETF",
                category="Corporate Bond", expense_ratio=.0014, **{"yield": .0485}),
    "VBIRX": dict(quote_type="MUTUALFUND", name="Vanguard Short-Term Bond Index Adm",
                  category="Short-Term Bond", expense_ratio=.0006, **{"yield": .0414}),
    "VCSH": dict(quote_type="ETF", name="Vanguard Short-Term Corporate Bond Index Fund ETF Shares",
                 category="Short-Term Bond", expense_ratio=.0003, **{"yield": .045}),
    "HYG": dict(quote_type="ETF", name="iShares iBoxx $ High Yield Corporate Bond ETF",
                category="High Yield Bond", expense_ratio=.0049, **{"yield": .057}),
    "JPST": dict(quote_type="ETF", name="JPMorgan Ultra-Short Income ETF",
                 category="Ultrashort Bond", expense_ratio=.0018, **{"yield": .047}),
    "VMSXX": dict(quote_type="MONEYMARKET", name="Vanguard Municipal Money Market Fund",
                  category=None, **{"yield": .028}),
    # made-up funds whose names say both Government and Credit
    "GVCR": dict(quote_type="ETF", name="Example Intermediate Government/Credit Bond ETF",
                 category="Intermediate Core Bond", expense_ratio=.0005, **{"yield": .042}),
    "USGC": dict(quote_type="ETF", name="Example Ultra-Short Government/Credit ETF",
                 category="Ultrashort Bond", expense_ratio=.002, **{"yield": .046}),
}


@pytest.fixture(scope="module")
def market():
    return StaticMarket(META, th.make_prices(tp.FIRST), rates=RATES)


@pytest.fixture(scope="module")
def core():
    """The fund list's core choices, fixed so a new fund list can't change the tests."""
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(planner, "core_funds", lambda: dict(planner.CORE_FALLBACK))
        yield


# --------------------------------------------------------------------------
# reading the files
# --------------------------------------------------------------------------
def test_parse_curve_takes_the_newest_day():
    day, pts = R.parse_curve(NOMINAL_CSV)
    assert day == "2026-12-09"
    years = [y for y, _ in pts]
    assert years[:4] == pytest.approx([1 / 12, 0.125, 1 / 6, 0.25])
    assert years[-3:] == [10.0, 20.0, 30.0]
    assert dict(pts)[0.25] == pytest.approx(0.0438)
    day, pts = R.parse_curve(REAL_CSV)
    assert day == "2026-12-09" and pts[0] == (5.0, pytest.approx(0.0264))


def test_parse_curve_skips_blank_cells_and_bad_rows():
    text = ('Date,"1 Mo","2 Mo","10 Yr"\n'
            "12/10/2026,,,\n"                    # a day with no yields at all
            "12/09/2026,4.30,,4.92\n"            # the 2-month column empty
            "not a date,1,2,3\n")
    assert R.parse_curve(text) == ("2026-12-09", ((1 / 12, 0.043), (10.0, 0.0492)))
    assert R.parse_curve("") == (None, ())
    assert R.parse_curve("<html>Service unavailable</html>") == (None, ())


def test_parse_fred_skips_missing_days():
    day, got = R.parse_fred(FRED_CSV)
    assert day == "2026-12-08"
    assert got == pytest.approx({"BAMLC0A0CM": .0095, "BAMLC1A0C13Y": .0067,
                                 "BAMLC2A0C35Y": .0084, "BAMLC3A0C57Y": .0099,
                                 "BAMLC4A0C710Y": .0114, "BAMLC7A0C1015Y": .0114,
                                 "BAMLC8A0C15PY": .0112})
    # a series missing on the newest day is left out; the day follows the first series
    assert R.parse_fred("observation_date,BAMLC0A0CM,BAMLC1A0C13Y\n2026-12-08,0.95,.\n") \
        == ("2026-12-08", {"BAMLC0A0CM": pytest.approx(.0095)})
    assert R.parse_fred("observation_date,BAMLC0A0CM\n2026-12-08,.\n") == (None, {})
    assert R.parse_fred("") == (None, {})


def test_corporate_bonds_pay_more_by_years_to_maturity():
    assert RATES.corporate_at(3) == pytest.approx(.00755)     # halfway between 1-3 and 3-5
    assert RATES.corporate_at(1) == pytest.approx(.0067)      # flat beyond the ends
    assert RATES.corporate_at(25) == pytest.approx(.0112)
    overall = R.Rates(as_of="x", nominal=RATES.nominal, corporate_spread=.0095)
    assert overall.corporate_at(3) == .0095                   # no figures by years
    assert R.Rates(as_of="x", nominal=RATES.nominal).corporate_at(3) is None


def test_interpolation_is_a_straight_line_and_flat_beyond_the_ends():
    assert RATES.nominal_at(0.25) == pytest.approx(0.0438)
    assert RATES.nominal_at(8.5) == pytest.approx(0.0488)     # halfway between 7 and 10 years
    assert RATES.nominal_at(0.01) == pytest.approx(0.0430)    # the 1-month yield
    assert RATES.nominal_at(40) == pytest.approx(0.0531)      # the 30-year yield
    assert RATES.real_at(2.5) == pytest.approx(0.0264)        # the 5-year: the shortest
    assert R.Rates(as_of="x", nominal=()).nominal_at(5) is None


# --------------------------------------------------------------------------
# what a fund earns
# --------------------------------------------------------------------------
def test_years_in_a_funds_name():
    assert R.name_years("iShares 1-3 Year Treasury Bond ETF") == 2.0
    assert R.name_years("iShares 7-10 Year Treasury Bond ETF") == 8.5
    assert R.name_years("iShares 20+ Year Treasury Bond ETF") == 25.0
    assert R.name_years("iShares 0-3 Month Treasury Bond ETF") == pytest.approx(0.125)
    assert R.name_years("Vanguard Total Bond Market Index Fund") is None
    assert R.name_years("Vanguard 500 Index Fund") is None


# how a fund's yield is worked out: the parts of the text that repeat
NOFEE = "; Yahoo doesn't give the fund's fee, so none is taken off"
CORP = "corporate bonds, which yield that much more than Treasuries)"


@pytest.mark.parametrize("symbol,value,basis", [
    # money-market funds: a 3-month bill; Yahoo has no fee for them
    ("VUSXX", .0438, "4.38% (the 3-month Treasury bill yield)" + NOFEE),
    ("VMFXX", .0438, "4.38% (the 3-month Treasury bill yield)" + NOFEE),
    # Treasury-bill funds: the bills they hold, less their fee
    ("SGOV", .0433 - .0009, "4.33% (the 1.5-month Treasury bill yield) − 0.09% (the fund's fee)"),
    ("SHV", .0438 - .0015, "4.38% (the 3-month Treasury bill yield) − 0.15% (the fund's fee)"),
    # Treasury funds: the years in the name, else the category's typical years
    ("VGIT", .0478, "4.78% (the 5-year Treasury yield)" + NOFEE),
    ("IEF", .0488 - .0015, "4.88% (the 8.5-year Treasury yield) − 0.15% (the fund's fee)"),
    ("TLT", .0533 - .0015, "5.33% (the 25-year Treasury yield) − 0.15% (the fund's fee)"),
    # bond funds with corporate bonds: their share times what corporate bonds of the
    # same years pay more
    ("AGG", .0488 + .25 * .0114 - .0003,
     "4.88% (the 8.5-year Treasury yield) + 25% × 1.14% (its 25% in " + CORP + " − 0.03% "
     "(the fund's fee)"),
    ("VBIRX", .0474 + .30 * .00755 - .0006,
     "4.74% (the 3-year Treasury yield) + 30% × 0.76% (its 30% in " + CORP + " − 0.06% "
     "(the fund's fee)"),
    # all in corporate bonds: no share to multiply by
    ("VCSH", .0474 + .00755 - .0003,
     "4.74% (the 3-year Treasury yield) + 0.76% (its corporate bonds yield that much more "
     "than Treasuries) − 0.03% (the fund's fee)"),
    ("LQD", .04963 + .0114 - .0014,
     "4.96% (the 11-year Treasury yield) + 1.14% (its corporate bonds yield that much more "
     "than Treasuries) − 0.14% (the fund's fee)"),
    # "Government/Credit" holds both kinds: the category's share stands
    ("GVCR", .0488 + .25 * .0114 - .0005,
     "4.88% (the 8.5-year Treasury yield) + 25% × 1.14% (its 25% in " + CORP + " − 0.05% "
     "(the fund's fee)"),
    # inflation-protected: what it pays over inflation, plus the household's inflation
    ("VAIPX", .0271 + .001 / 6 + .025 - .001,            # 7.5 years: a sixth of 7 to 10
     "2.73% (the 7.5-year inflation-protected Treasury yield) + 2.50% (your expected "
     "inflation) − 0.10% (the fund's fee)"),
    ("VTIP", .0264 + .025 - .0003,
     "2.64% (the 5-year inflation-protected Treasury yield, the shortest the Treasury "
     "publishes) + 2.50% (your expected inflation) − 0.03% (the fund's fee)"),
])
def test_fund_earns_todays_yield(market, symbol, value, basis):
    r = classify.recognise(Holding(symbol=symbol), market)
    assert r.yield_source == "today's rates"
    assert r.yield_ == pytest.approx(value, abs=1e-6)
    assert r.yield_basis == basis
    assert r.yield_yahoo == META[symbol]["yield"]


@pytest.mark.parametrize("symbol", ["VTEB", "VMSXX", "HYG", "JPST", "USGC", "JEPI", "VOO"])
def test_funds_treasury_yields_dont_describe_keep_yahoos_figure(market, symbol):
    """Municipal, high-yield and corporate ultrashort funds, and stock funds."""
    r = classify.recognise(Holding(symbol=symbol), market)
    assert r.yield_source == "Yahoo" and r.yield_ == META[symbol]["yield"]
    assert r.yield_basis is None


def test_without_the_corporate_rate_the_text_says_so():
    no_spread = R.Rates(as_of=RATES.as_of, nominal=RATES.nominal, real=RATES.real)
    got = R.fund_yield(R.Terms("nominal", 8.5, 0.25), no_spread, inflation=.025, fee=.0003)
    assert got == (pytest.approx(.0488 - .0003),
                   "4.88% (the 8.5-year Treasury yield) − 0.03% (the fund's fee); the extra "
                   "yield of its 25% in corporate bonds is left out, because it couldn't be "
                   "downloaded")
    # a Treasury fund needs no corporate rate
    got = R.fund_yield(R.Terms("nominal", 5, 0.0), no_spread, inflation=.025, fee=.0005)
    assert got[1] == "4.78% (the 5-year Treasury yield) − 0.05% (the fund's fee)"


def test_your_yield_and_no_rates_win(market):
    r = classify.recognise(Holding(symbol="AGG", yield_=0.05), market)
    assert (r.yield_, r.yield_source, r.yield_yahoo) == (0.05, "your file", None)
    r = classify.recognise(Holding(symbol="AGG"), StaticMarket(META, th.make_prices(tp.FIRST)))
    assert (r.yield_, r.yield_source) == (0.042, "Yahoo")


def test_inflation_comes_from_the_settings(market):
    r = classify.recognise(Holding(symbol="VAIPX"), market, inflation=0.03)
    assert r.yield_ == pytest.approx(0.02727 + 0.03 - 0.001, abs=1e-5)
    assert "+ 3.00% (your expected inflation)" in r.yield_basis


def test_fee_fields():
    assert _fee({"netExpenseRatio": 0.03}) == pytest.approx(0.0003)     # percent units
    assert _fee({"annualReportExpenseRatio": 0.0004}) == pytest.approx(0.0004)
    assert _fee({"netExpenseRatio": float("nan")}) is None
    assert _fee({}) is None


# --------------------------------------------------------------------------
# downloading
# --------------------------------------------------------------------------
class _Response:
    def __init__(self, body: str):
        self.body = body.encode()

    def read(self, n=-1):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_today_reads_the_three_tables(tmp_path, monkeypatch):
    seen = []

    def fake(req, timeout):
        url = req.full_url
        seen.append(url)
        # Python's own client name: FRED doesn't answer one it doesn't know
        assert not req.has_header("User-agent")
        if "fred" in url:
            return _Response(FRED_CSV)
        if R.REAL in url:
            return _Response(REAL_CSV)
        return _Response(NOMINAL_CSV if "/2026/" in url else "Date\n")
    monkeypatch.setattr(R.urllib.request, "urlopen", fake)
    import datetime as dt
    got = R.today(str(tmp_path), on=dt.date(2026, 12, 9))
    assert got == RATES
    assert len(seen) == 3
    # cached for a day: no second download
    assert R.today(str(tmp_path), on=dt.date(2026, 12, 9)) == RATES and len(seen) == 3
    # every request is a public table: no personal data
    assert all(u.startswith(("https://home.treasury.gov/", "https://fred.stlouisfed.org/"))
               for u in seen)
    # FRED's seven tables come in one file
    assert seen[-1].endswith("?id=BAMLC0A0CM,BAMLC1A0C13Y,BAMLC2A0C35Y,BAMLC3A0C57Y,"
                             "BAMLC4A0C710Y,BAMLC7A0C1015Y,BAMLC8A0C15PY")


def test_today_uses_last_years_file_in_early_january(tmp_path, monkeypatch):
    def fake(req, timeout):
        url = req.full_url
        if "fred" in url:
            return _Response(FRED_CSV)
        body = REAL_CSV if R.REAL in url else NOMINAL_CSV
        return _Response(body if "/2026/" in url else 'Date,"3 Mo"\n')   # 2027: no rows yet
    monkeypatch.setattr(R.urllib.request, "urlopen", fake)
    import datetime as dt
    got = R.today(str(tmp_path), on=dt.date(2027, 1, 1))
    assert got is not None and got.as_of == "2026-12-09"


def test_a_failed_download_keeps_the_old_copy_or_gives_none(tmp_path, monkeypatch):
    def down(req, timeout):
        raise OSError("offline")
    monkeypatch.setattr(R.urllib.request, "urlopen", down)
    assert R.today(str(tmp_path)) is None
    # an old copy is used, however old
    path = tmp_path / "rates" / "old.csv"
    path.parent.mkdir(exist_ok=True)        # made by the run above, for its note
    path.write_text(NOMINAL_CSV)
    os.utime(path, (time.time() - 30 * 86400,) * 2)
    assert R._get("https://example.invalid/x.csv", str(path), False, bool) == NOMINAL_CSV
    # a page that isn't a yield table doesn't replace the copy
    monkeypatch.setattr(R.urllib.request, "urlopen",
                        lambda req, timeout: _Response("<html>busy</html>"))
    assert R._get("https://example.invalid/x.csv", str(path), True,
                  lambda t: bool(R.parse_curve(t)[1])) == NOMINAL_CSV
    assert path.read_text() == NOMINAL_CSV


def _answers(calls):
    def fake(req, timeout):
        url = req.full_url
        calls.append(url)
        if "fred" in url:
            return _Response(FRED_CSV)
        return _Response(REAL_CSV if R.REAL in url else NOMINAL_CSV)
    return fake


def test_a_site_that_doesnt_answer_is_tried_once_and_rested(tmp_path, monkeypatch):
    import datetime as dt
    on = dt.date(2026, 12, 9)
    calls = []

    def silent(req, timeout):
        calls.append(req.full_url)
        raise TimeoutError("timed out")
    monkeypatch.setattr(R.urllib.request, "urlopen", silent)
    assert R.today(str(tmp_path), on=on) is None
    assert len(calls) == 1                  # not last year's file as well
    # the next run within 10 minutes doesn't wait on it
    assert R.today(str(tmp_path), on=on) is None and len(calls) == 1
    note = tmp_path / "rates" / "resting_home.treasury.gov"
    os.utime(note, (time.time() - R.RETRY_AFTER - 1,) * 2)
    assert R.today(str(tmp_path), on=on) is None and len(calls) == 2
    # --refresh tries at once
    assert R.today(str(tmp_path), refresh=True, on=on) is None and len(calls) == 3
    # once it answers, the note goes
    monkeypatch.setattr(R.urllib.request, "urlopen", _answers(calls))
    assert R.today(str(tmp_path), refresh=True, on=on) == RATES
    assert not note.exists()


@pytest.mark.parametrize("code", [403, 429, 503])
def test_a_busy_or_refusing_site_is_rested(tmp_path, monkeypatch, code):
    import datetime as dt
    import urllib.error
    on = dt.date(2026, 12, 9)
    calls = []

    def busy(req, timeout):
        calls.append(req.full_url)
        raise urllib.error.HTTPError(req.full_url, code, "busy", {}, None)
    monkeypatch.setattr(R.urllib.request, "urlopen", busy)
    assert R.today(str(tmp_path), on=on) is None and len(calls) == 1
    assert R.today(str(tmp_path), on=on) is None and len(calls) == 1
    assert (tmp_path / "rates" / "resting_home.treasury.gov").exists()


def test_a_missing_file_doesnt_rest_the_site(tmp_path, monkeypatch):
    import datetime as dt
    import urllib.error
    calls = []
    answers = _answers(calls)

    def fake(req, timeout):
        if "/2027/" in req.full_url:        # early January: no file for the new year
            calls.append(req.full_url)
            raise urllib.error.HTTPError(req.full_url, 404, "Not Found", {}, None)
        return answers(req, timeout)
    monkeypatch.setattr(R.urllib.request, "urlopen", fake)
    got = R.today(str(tmp_path), on=dt.date(2027, 1, 2))
    assert got is not None and got.as_of == "2026-12-09" and got.real
    assert len(calls) == 5                  # 2027 and 2026, twice; then FRED
    assert not (tmp_path / "rates" / "resting_home.treasury.gov").exists()


def test_yahoo_market_says_when_rates_are_missing(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(R, "today", lambda *a, **k: calls.append(1))
    m = YahooMarket(cache_dir=str(tmp_path))
    assert m.rates() is None and m.rates() is None and len(calls) == 1
    assert m.rates_note.startswith("Today's Treasury yields could not be downloaded")


def test_cached_fund_data_without_a_fee_is_read_again(tmp_path, monkeypatch):
    import json
    from household import market as M
    (tmp_path / "meta").mkdir()
    (tmp_path / "meta" / "AGG.json").write_text(json.dumps(
        {"symbol": "AGG", "found": True, "quote_type": "ETF", "yield": 0.0414}))
    monkeypatch.setattr(M, "_fetch_meta", lambda s: {"symbol": s, "found": True,
                                                     "quote_type": "ETF", "yield": 0.0414,
                                                     "expense_ratio": 0.0003})
    assert YahooMarket(cache_dir=str(tmp_path)).meta("AGG")["expense_ratio"] == 0.0003


# --------------------------------------------------------------------------
# the reports
# --------------------------------------------------------------------------
def _household():
    return schema.parse({"settings": {"limit": 0.15},
                         "accounts": [{"name": "Brokerage", "type": "taxable", "holdings": [
                             {"symbol": "AGG", "value": 10_000},
                             {"symbol": "VUSXX", "value": 20_000},
                             {"symbol": "VOO", "value": 30_000}]}]}, today=th.TODAY)


def test_check_report_shows_what_cash_and_bond_funds_earn(market):
    res = check.run_check(_household(), market, today=th.TODAY, with_whatif=False,
                          chains=th.CHAINS)
    assert res["treasury"]["used"] and res["treasury"]["as_of"] == "2026-12-09"
    assert [r["symbol"] for r in res["fund_yields"]] == ["AGG", "VUSXX"]
    md = render.markdown(res)
    assert ("while cash and bond funds earn what their bonds yield today (see \"What cash and "
            "bond funds earn\"). Inflation is taken as") in md
    assert "## What cash and bond funds earn" in md
    assert ("The Treasury yields are the US Treasury's for 9 December 2026. On 8 December "
            "2026, corporate bonds yielded 0.67% to 1.14% more than Treasuries that mature at "
            "the same time (ICE BofA US Corporate indexes, from FRED).") in md
    # 4.88% + 25% × 1.14% − 0.03% = 5.135%
    assert ("| AGG | 5.13% | 4.88% (the 8.5-year Treasury yield) + 25% × 1.14% (its 25% in "
            "corporate bonds, which yield that much more than Treasuries) − 0.03% (the fund's "
            "fee) | 4.20% |") in md
    assert ("| VUSXX | 4.38% | 4.38% (the 3-month Treasury bill yield); Yahoo doesn't give the "
            "fund's fee, so none is taken off | 4.10% |") in md
    # the yearly tax uses the new yield: AGG's interest is taxed as ordinary income
    agg = next(r for r in res["tax"]["rows"] if r["symbol"] == "AGG")
    assert agg["yield"] == pytest.approx(0.05135)


def test_check_report_without_rates_is_unchanged_or_says_why():
    overall = R.Rates(as_of=RATES.as_of, nominal=RATES.nominal, real=RATES.real,
                      corporate_spread=.0095, spread_as_of="2026-12-08")
    res = check.run_check(_household(), StaticMarket(META, th.make_prices(tp.FIRST),
                                                     rates=overall),
                          today=th.TODAY, with_whatif=False, chains=th.CHAINS)
    assert ("On 8 December 2026, corporate bonds yielded 0.95% more than Treasuries (ICE BofA "
            "US Corporate Index, from FRED).") in render.markdown(res)

    plain = StaticMarket(META, th.make_prices(tp.FIRST))
    res = check.run_check(_household(), plain, today=th.TODAY, with_whatif=False,
                          chains=th.CHAINS)
    md = render.markdown(res)
    assert "What cash and bond funds earn" not in md
    assert ("while cash and bond funds earn what they paid out over the past year. Inflation "
            "is taken as") in md

    no_spread = R.Rates(as_of=RATES.as_of, nominal=RATES.nominal, real=RATES.real)
    res = check.run_check(_household(), StaticMarket(META, th.make_prices(tp.FIRST),
                                                     rates=no_spread),
                          today=th.TODAY, with_whatif=False, chains=th.CHAINS)
    assert ("The Treasury yields are the US Treasury's for 9 December 2026. The extra yield "
            "of corporate bonds over Treasuries couldn't be downloaded from FRED, so the funds "
            "that hold corporate bonds are expected to earn a little less than they "
            "should.") in render.markdown(res)

    class Offline(StaticMarket):
        rates_note = "Today's Treasury yields could not be downloaded, so ..."
    res = check.run_check(_household(), Offline(META, th.make_prices(tp.FIRST)),
                          today=th.TODAY, with_whatif=False, chains=th.CHAINS)
    md = render.markdown(res)
    assert ("## What cash and bond funds earn\n\nToday's Treasury yields could not be "
            "downloaded, so ...\n") in md


def test_each_way_a_fund_yield_is_explained():
    rows = [{"symbol": "AGG", "category": "Intermediate Core Bond", "yield": .0514,
             "source": "today's rates", "basis": "8.5-year Treasury ...", "yahoo": .0414},
            {"symbol": "BND", "category": "Intermediate Core Bond", "yield": .05,
             "source": "your file", "basis": None, "yahoo": None},
            {"symbol": "HYG", "category": "High Yield Bond", "yield": .057,
             "source": "Yahoo", "basis": None, "yahoo": .057},
            {"symbol": "VMSXX", "category": None, "yield": .028, "source": "Yahoo",
             "basis": None, "yahoo": .028},
            {"symbol": "XYZ", "category": None, "yield": .042, "source": "ballpark",
             "basis": None, "yahoo": None}]
    text = "\n".join(render.fund_yield_lines(rows, check.today_rates(
        StaticMarket(META, th.make_prices(tp.FIRST), rates=RATES))))
    assert "| AGG | 5.14% | 8.5-year Treasury ... | 4.14% |" in text
    assert ('| BND | 5.00% | Your setting: "yearly_yield" in your household file. | — |'
            in text)
    assert ("| HYG | 5.70% | What it paid out over the past year, because Treasury yields "
            "don't describe High Yield Bond funds. | 5.70% |") in text
    assert ("| VMSXX | 2.80% | What it paid out over the past year, because Treasury yields "
            "don't describe this fund. | 2.80% |") in text
    assert "| XYZ | 4.20% | A rough figure, because Yahoo has none for this fund. | — |" in text
    # nothing without today's rates or a note about them, or without funds
    assert render.fund_yield_lines(rows, {"used": False, "note": None}) == []
    assert render.fund_yield_lines([], check.today_rates(
        StaticMarket(META, th.make_prices(tp.FIRST), rates=RATES))) == []


def test_plan_uses_todays_yields(core, market):
    res = tp.plan(tp.taxable([{"symbol": "VUSXX", "shares": 200_000}]), market)
    assert res["cash_yield"] == {"symbol": "VUSXX", "yield": pytest.approx(0.0438),
                                 "source": "today's rates"}
    text = plan_report.markdown(res)
    assert "while VUSXX pays 4.38% at today's rates." in text
    assert ("It takes the mean yearly return of stocks to be 7.0%, and cash and bond funds to "
            "earn what their bonds yield today (see \"What cash and bond funds earn\").") in text
    assert text.index("## What cash and bond funds earn") < text.index("## How it was worked out")
    # the funds it held or could buy (SGOV isn't offered: the account holds a cash fund)
    rows = {r["symbol"]: r for r in res["fund_yields"]}
    assert set(rows) == {"VUSXX", "AGG"}
    assert rows["AGG"]["basis"] == ("4.88% (the 8.5-year Treasury yield) + 25% × 1.14% (its "
                                    "25% in corporate bonds, which yield that much more than "
                                    "Treasuries) − 0.03% (the fund's fee)")
