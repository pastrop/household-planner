"""What cash and bond funds earn at today's interest rates.

Yahoo's yield for a fund is what the fund paid over the past 12 months.  That is a poor
guide to what it earns from now on:
- when rates move, it lags.  On 9 December 2026 a 3-month Treasury bill paid 4.38%,
  while SGOV, which holds such bills, showed 3.62%;
- a bond fund's payouts leave out what its bonds gain as they near maturity, when they
  were bought below their face value.

So the check and the planner value cash and bond funds at today's yields instead:
- Treasury yields, and the yields of inflation-protected Treasuries: the US Treasury's
  daily yield curves, from home.treasury.gov;
- what corporate bonds pay over Treasuries, overall and by years to maturity: the ICE
  BofA US Corporate indexes' option-adjusted spreads, from FRED (fred.stlouisfed.org).

Both are public and need no key.  They are cached in household/.cache/rates for a day,
and the requests carry no personal data.  A site that doesn't answer, or answers that
it's busy or won't serve the file, is tried once per run, and not again for 10 minutes.  ``today`` never raises: without the data it
returns None, and every fund keeps Yahoo's figure.
"""
from __future__ import annotations

import csv
import datetime as _dt
import io
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Callable

TREASURY_URL = ("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
                "daily-treasury-rates.csv/{year}/all?type={kind}"
                "&field_tdr_date_value={year}&page&_format=csv")
NOMINAL = "daily_treasury_yield_curve"
REAL = "daily_treasury_real_yield_curve"
FRED_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={series}"
CORPORATE_SPREAD = "BAMLC0A0CM"         # ICE BofA US Corporate Index option-adjusted spread
# The same by years to maturity, each counted at the middle of its range (15+ at 20)
SPREAD_BY_YEARS = (("BAMLC1A0C13Y", 2.0), ("BAMLC2A0C35Y", 4.0), ("BAMLC3A0C57Y", 6.0),
                   ("BAMLC4A0C710Y", 8.5), ("BAMLC7A0C1015Y", 12.5), ("BAMLC8A0C15PY", 20.0))
TTL = 86400                             # a day, like prices
MAX_BYTES = 5_000_000
TIMEOUT = 20                            # seconds
RETRY_AFTER = 600                       # a site that didn't answer rests 10 minutes
REST_CODES = (403, 429)                 # refused, too many requests; and every 5xx


def _interp(points: tuple[tuple[float, float], ...], years: float) -> float | None:
    """The yield for ``years`` on a curve: a straight line between the two nearest
    maturities, and the nearest one's yield beyond either end."""
    if not points:
        return None
    if years <= points[0][0]:
        return points[0][1]
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        if years <= x1:
            # rounded so that 0.755% prints as 0.76%, not 0.75%
            return round(y0 + (y1 - y0) * (years - x0) / (x1 - x0), 10)
    return points[-1][1]


@dataclass(frozen=True)
class Rates:
    """Today's Treasury yields (fractions), by years to maturity."""
    as_of: str                                      # the curves' date, YYYY-MM-DD
    nominal: tuple[tuple[float, float], ...]        # (years, yield), shortest first
    real: tuple[tuple[float, float], ...] = ()      # inflation-protected: yield over inflation
    corporate_spread: float | None = None           # what corporate bonds pay over Treasuries
    spread_as_of: str | None = None
    corporate_spreads: tuple[tuple[float, float], ...] = ()     # the same, by years

    def nominal_at(self, years: float) -> float | None:
        return _interp(self.nominal, years)

    def real_at(self, years: float) -> float | None:
        return _interp(self.real, years)

    def corporate_at(self, years: float) -> float | None:
        """What corporate bonds of these years pay over Treasuries; the overall figure
        when the figures by years are missing."""
        return _interp(self.corporate_spreads, years) if self.corporate_spreads \
            else self.corporate_spread


# --------------------------------------------------------------------------
# reading the files
# --------------------------------------------------------------------------
_TERM = re.compile(r"(?i)^\s*(\d+(?:\.\d+)?)\s*(mo|month|months|yr|year|years)\s*$")


def parse_curve(text: str) -> tuple[str | None, tuple[tuple[float, float], ...]]:
    """The newest day's curve in a Treasury CSV: (YYYY-MM-DD, ((years, yield), ...)).
    Headers look like "3 Mo", "1.5 Month", "10 Yr" or "5 YR"; values are percents."""
    rows = list(csv.reader(io.StringIO(text)))
    if not rows:
        return None, ()
    terms: dict[int, float] = {}
    for i, head in enumerate(rows[0][1:], 1):
        m = _TERM.match(head)
        if m:
            n = float(m.group(1))
            terms[i] = n / 12 if m.group(2).lower().startswith("mo") else n
    best: tuple[_dt.date, tuple[tuple[float, float], ...]] | None = None
    for row in rows[1:]:
        try:
            day = _dt.datetime.strptime(row[0].strip(), "%m/%d/%Y").date()
        except (ValueError, IndexError):
            continue
        pts = []
        for i, years in terms.items():
            try:
                pts.append((years, float(row[i]) / 100))
            except (ValueError, IndexError):
                continue
        if pts and (best is None or day > best[0]):
            best = (day, tuple(sorted(pts)))
    return (best[0].isoformat(), best[1]) if best else (None, ())


def parse_fred(text: str) -> tuple[str | None, dict[str, float]]:
    """The newest day of a FRED CSV with a value in its first series: (YYYY-MM-DD,
    {series: fraction}) for each series with a value that day (values are percents;
    "." marks a day without one)."""
    rows = list(csv.reader(io.StringIO(text)))
    if not rows:
        return None, {}
    best: tuple[_dt.date, list[str]] | None = None
    for row in rows[1:]:
        try:
            day = _dt.date.fromisoformat(row[0].strip())
            float(row[1])
        except (ValueError, IndexError):
            continue
        if best is None or day > best[0]:
            best = (day, row)
    if best is None:
        return None, {}
    values = {}
    for name, cell in zip(rows[0][1:], best[1][1:]):
        try:
            values[name.strip()] = float(cell) / 100
        except ValueError:
            continue
    return best[0].isoformat(), values


# --------------------------------------------------------------------------
# downloading
# --------------------------------------------------------------------------
def _read(path: str) -> str | None:
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return None


def _age(path: str) -> float | None:
    """Seconds since the file was written; None if there is no file."""
    try:
        return time.time() - os.path.getmtime(path)
    except OSError:
        return None


def _mark(path: str, failed: bool) -> None:
    """Note in the cache folder that a site didn't answer, or remove the note."""
    try:
        if failed:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w"):
                pass
            os.utime(path)
        elif os.path.exists(path):
            os.remove(path)
    except OSError:
        pass


def _get(url: str, path: str, refresh: bool, usable: Callable[[str], bool],
         down: set[str] | None = None, ttl: float = TTL) -> str | None:
    """The text at ``url``, cached at ``path`` for ``ttl`` seconds (a day unless
    given).  If the download fails or
    isn't usable, the cached copy, however old; None if there is none.

    A site that doesn't answer (no network, a timeout), or answers that it's busy or
    won't serve the file (403, 429, 5xx), is tried once per run: ``down`` holds those
    sites.  A note in the cache folder rests it for RETRY_AFTER seconds, so runs
    without the network don't each wait TIMEOUT seconds per file, and a busy site
    isn't asked again on every run.  A file that doesn't exist (404, such as the new
    year's in early January) doesn't rest the site.  ``refresh`` tries again at once."""
    age = _age(path)
    if not refresh and age is not None and age < ttl:
        return _read(path)
    down = set() if down is None else down
    host = urllib.parse.urlsplit(url).hostname or ""
    note = os.path.join(os.path.dirname(path), f"resting_{host}")
    rested = _age(note)
    if host in down or (not refresh and rested is not None and rested < RETRY_AFTER):
        down.add(host)
        return _read(path)
    try:
        # Python's own client name: FRED doesn't answer requests from a name it doesn't
        # know (it let "household-planner" wait until the timeout)
        req = urllib.request.Request(url)
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            body = resp.read(MAX_BYTES + 1)
    except urllib.error.HTTPError as exc:     # it answered, with an error
        busy = exc.code in REST_CODES or exc.code >= 500
        if busy:
            down.add(host)
        _mark(note, busy)
        return _read(path)
    except Exception:                     # no answer: offline, a timeout, refused
        down.add(host)
        _mark(note, True)
        return _read(path)
    _mark(note, False)
    try:
        text = body.decode("utf-8-sig", errors="replace")
        if len(body) > MAX_BYTES or not usable(text):
            return _read(path)            # too large, or not a table we can read
    except Exception:
        return _read(path)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)
    except OSError:
        pass                              # used this run, just not kept
    return text


def today(cache_dir: str, refresh: bool = False, on: _dt.date | None = None) -> Rates | None:
    """Today's rates, or None when the Treasury's yields can't be had."""
    on = on or _dt.date.today()
    folder = os.path.join(cache_dir, "rates")
    down: set[str] = set()                  # sites that didn't answer in this run

    def curve(kind: str) -> tuple[str | None, tuple[tuple[float, float], ...]]:
        for year in (on.year, on.year - 1):          # early January: last year's file
            text = _get(TREASURY_URL.format(year=year, kind=kind),
                        os.path.join(folder, f"{kind}_{year}.csv"), refresh,
                        lambda t: bool(parse_curve(t)[1]), down)
            got = parse_curve(text) if text else (None, ())
            if got[1]:
                return got
        return None, ()

    as_of, nominal = curve(NOMINAL)
    if not nominal:
        return None
    _, real = curve(REAL)
    series = ",".join([CORPORATE_SPREAD] + [s for s, _ in SPREAD_BY_YEARS])   # one file
    text = _get(FRED_URL.format(series=series),
                os.path.join(folder, "fred_corporate_spreads.csv"), refresh,
                lambda t: CORPORATE_SPREAD in parse_fred(t)[1], down)
    spread_as_of, got = parse_fred(text) if text else (None, {})
    return Rates(as_of=as_of, nominal=nominal, real=real,
                 corporate_spread=got.get(CORPORATE_SPREAD),
                 spread_as_of=spread_as_of if got else None,
                 corporate_spreads=tuple(sorted((y, got[s]) for s, y in SPREAD_BY_YEARS
                                                if s in got)))


# --------------------------------------------------------------------------
# what a fund earns
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Terms:
    curve: str              # "bill" or "nominal": Treasury yields; "real": inflation-protected
    years: float            # typical time to maturity of the fund's bonds
    corporate: float        # share of the fund in corporate bonds


# The typical time to maturity and share in corporate bonds of each kind of fund, from
# the indexes such funds follow (a total bond market fund: about 8.5 years, a quarter in
# corporate bonds).  A range in the fund's name ("1-3 Year", "20+ Year", "0-3 Month")
# replaces the typical time.  Kinds not listed (municipal, high-yield, bank-loan,
# mortgage, multisector, international and other bond funds) keep Yahoo's figure:
# Treasury yields don't describe them well enough.
CATEGORY_TERMS: dict[str, Terms] = {
    "Money Market-Taxable": Terms("bill", 0.25, 0.0),
    "Short Government": Terms("nominal", 2.0, 0.0),
    "Intermediate Government": Terms("nominal", 5.0, 0.0),
    "Long Government": Terms("nominal", 15.0, 0.0),
    "Short-Term Bond": Terms("nominal", 3.0, 0.30),
    "Intermediate Core Bond": Terms("nominal", 8.5, 0.25),
    "Intermediate Core-Plus Bond": Terms("nominal", 8.5, 0.35),
    "Intermediate-Term Bond": Terms("nominal", 8.5, 0.25),
    "Long-Term Bond": Terms("nominal", 23.0, 0.55),
    "Corporate Bond": Terms("nominal", 11.0, 1.0),
    "Inflation-Protected Bond": Terms("real", 7.5, 0.0),
    "Short-Term Inflation-Protected Bond": Terms("real", 2.5, 0.0),
}
BILL = Terms("bill", 0.25, 0.0)          # money-market funds: what a 3-month bill pays
_RANGE = re.compile(r"(?i)\b(\d+(?:\.\d+)?)\s*[-–]\s*(\d+(?:\.\d+)?)\s*(month|mo|year|yr)s?\b")
_PLUS = re.compile(r"(?i)\b(\d+(?:\.\d+)?)\s*\+\s*(year|yr)s?\b")
_TREASURY = re.compile(r"(?i)treasury|t-bill|\bgovernment\b|\bgovt\b")
_CORPORATE = re.compile(r"(?i)corporate")
_CREDIT = re.compile(r"(?i)\bcredit\b")


def _government_only(name: str | None) -> bool:
    """Named Treasury or Government, and not also Corporate or Credit: a
    "Government/Credit" fund holds both kinds."""
    n = name or ""
    return bool(_TREASURY.search(n)) and not (_CORPORATE.search(n) or _CREDIT.search(n))


def name_years(name: str | None) -> float | None:
    """Years to maturity stated in a fund's name: the middle of "1-3 Year" (2), five
    more than "20+ Year" (25), "0-3 Month" in years (0.125)."""
    m = _RANGE.search(name or "")
    if m:
        mid = (float(m.group(1)) + float(m.group(2))) / 2
        return mid / 12 if m.group(3).lower().startswith("mo") else mid
    m = _PLUS.search(name or "")
    return float(m.group(1)) + 5 if m else None


def terms_for(category: str | None, name: str | None, *, money_market: bool,
              muni: bool) -> Terms | None:
    """How today's yields describe this fund, or None if they don't."""
    if muni:
        return None
    if money_market:
        t = BILL
    elif category == "Ultrashort Bond":
        # Treasury-bill funds (SGOV, BIL) only: other ultrashort funds hold corporate
        # and floating-rate bonds, which Treasury bills don't describe
        if not _government_only(name):
            return None
        t = BILL
    else:
        t = CATEGORY_TERMS.get(category or "")
        if t is None:
            return None
    years = name_years(name)
    corporate = t.corporate
    if t.curve != "real":
        if _government_only(name):
            corporate = 0.0
        elif _CORPORATE.search(name or "") and not _TREASURY.search(name or ""):
            corporate = 1.0
    return Terms(t.curve, years if years is not None else t.years, corporate)


def _term_text(years: float, curve: str) -> str:
    if curve == "bill" or years < 1:
        months = years * 12
        return f"{months:g}-month Treasury bill"
    kind = "inflation-protected Treasury" if curve == "real" else "Treasury"
    return f"{years:g}-year {kind}"


def _pct(x: float) -> str:
    return f"{x * 100:.2f}%"


def fund_yield(terms: Terms, rates: Rates, *, inflation: float,
               fee: float | None) -> tuple[float, str] | None:
    """What a fund earns a year at today's yields, before tax, and how that was worked
    out, e.g. "4.89% (the 8.5-year Treasury yield) + 25% × 0.95% (its 25% in corporate
    bonds, which yield that much more than Treasuries) − 0.03% (the fund's fee)".  None
    if the curve it needs is missing."""
    real = terms.curve == "real"
    base = rates.real_at(terms.years) if real else rates.nominal_at(terms.years)
    if base is None:
        return None
    if real and terms.years < rates.real[0][0]:
        # the Treasury publishes inflation-protected yields from 5 years
        text = (f"{_pct(base)} (the {_term_text(rates.real[0][0], 'real')} yield, the "
                f"shortest the Treasury publishes)")
    else:
        text = f"{_pct(base)} (the {_term_text(terms.years, terms.curve)} yield)"
    value = base
    if real:
        value += inflation
        text += f" + {_pct(inflation)} (your expected inflation)"
    spread = rates.corporate_at(terms.years) if terms.corporate > 0 else None
    if spread is not None:
        value += terms.corporate * spread
        text += (f" + {_pct(spread)} (its corporate bonds yield that much more than "
                 f"Treasuries)" if terms.corporate >= 1 else
                 f" + {terms.corporate:.0%} × {_pct(spread)} (its {terms.corporate:.0%} in "
                 f"corporate bonds, which yield that much more than Treasuries)")
    if fee:
        value -= fee
        text += f" − {_pct(fee)} (the fund's fee)"
    elif fee is None:
        text += "; Yahoo doesn't give the fund's fee, so none is taken off"
    if terms.corporate > 0 and spread is None:
        text += (f"; the extra yield of its {terms.corporate:.0%} in corporate bonds is left "
                 f"out, because it couldn't be downloaded")
    return value, text
