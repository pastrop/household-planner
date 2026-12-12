"""Yearly returns since 1928: US stocks, T-bills, Treasury bonds and corporate bonds.

From Aswath Damodaran's public table at NYU Stern ("Historical Returns on Stocks,
Bonds and Bills", histretSP.html), which he updates each January:
- the S&P 500 with dividends;
- 3-month T-bills;
- 10-year Treasury bonds;
- Baa corporate bonds.

The page is cached in household/.cache/history for 30 days, and the request carries
no personal data. A site that doesn't answer is rested as rates.py does. ``load``
never raises: without the table (no network and no cached copy) it returns None, and
the plan leaves its simulation out.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from html.parser import HTMLParser

from . import rates as R

URL = "https://pages.stern.nyu.edu/~adamodar/New_Home_Page/datafile/histretSP.html"
TTL = 30 * 86400                  # the table changes once a year
MIN_YEARS = 50


@dataclass(frozen=True)
class History:
    """One value per year, as a fraction (0.10 is 10%)."""
    years: tuple[int, ...]
    stocks: tuple[float, ...]     # S&P 500 with dividends
    bills: tuple[float, ...]      # 3-month T-bills
    treasury: tuple[float, ...]   # 10-year Treasury bonds
    baa: tuple[float, ...]        # Baa corporate bonds


class _Table(HTMLParser):
    """Every table row's cells, as text."""

    def __init__(self):
        super().__init__()
        self.rows: list[list[str]] = []
        self._row: list[str] | None = None
        self._cell: list[str] | None = None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._row is not None and self._cell is not None:
            self._row.append(" ".join("".join(self._cell).split()))
            self._cell = None
        elif tag == "tr" and self._row is not None:
            self.rows.append(self._row)
            self._row = None

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)


# the columns, found by their headings (the first match; later columns repeat the
# names for "value of $100 invested")
_COLUMNS = {"stocks": re.compile(r"(?i)s\s*&\s*p\s*500"),
            "bills": re.compile(r"(?i)\bt[\s.-]*bill"),
            "treasury": re.compile(r"(?i)\bt[\s.-]*bond|treasury bond"),
            "baa": re.compile(r"(?i)\bbaa\b")}
_YEAR = re.compile(r"(?:19|20)\d\d")


def _fraction(cell: str) -> float | None:
    t = cell.replace(",", "").replace("%", "").strip()
    try:
        return float(t) / 100
    except ValueError:
        return None


def parse(html: str) -> History | None:
    """The table on Damodaran's page, or None if the page doesn't hold one we can read
    (at least 50 years in a row, each with all four returns)."""
    t = _Table()
    try:
        t.feed(html)
    except Exception:
        return None
    where: dict[str, int] = {}
    for row in t.rows:
        found = {k: next((i for i, c in enumerate(row) if rx.search(c)), None)
                 for k, rx in _COLUMNS.items()}
        if all(i is not None for i in found.values()):
            where = found                                  # type: ignore[assignment]
            break
    if not where:
        return None
    by_year: dict[int, tuple[float, ...]] = {}
    for row in t.rows:
        if not row or not _YEAR.fullmatch(row[0].strip()):
            continue
        if max(where.values()) >= len(row):
            continue
        vals = tuple(_fraction(row[where[k]]) for k in _COLUMNS)
        if any(v is None or not -0.95 < v < 3.0 for v in vals):
            continue
        by_year[int(row[0])] = vals                        # type: ignore[assignment]
    if not by_year:
        return None
    last = max(by_year)
    first = last
    while first - 1 in by_year:                            # the years in a row up to the last
        first -= 1
    if last - first + 1 < MIN_YEARS:
        return None
    years = tuple(range(first, last + 1))
    cols = list(zip(*(by_year[y] for y in years)))
    return History(years=years, stocks=tuple(cols[0]), bills=tuple(cols[1]),
                   treasury=tuple(cols[2]), baa=tuple(cols[3]))


def load(cache_dir: str, refresh: bool = False) -> History | None:
    """Damodaran's table, from the cache if it is under 30 days old; None without it."""
    path = os.path.join(cache_dir, "history", "damodaran_histretSP.html")
    text = R._get(URL, path, refresh, lambda t: parse(t) is not None, ttl=TTL)
    return parse(text) if text else None
