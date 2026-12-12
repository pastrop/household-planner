"""Market data: what each ticker is, its yield, fund contents and daily prices.

``YahooMarket`` reads Yahoo through yfinance, keeps a disk cache in
``household/.cache/`` (metadata for 7 days, prices for 1 day) and never
raises: a failed lookup comes back empty and the check reports the holding as
not recognised.  Requests contain only ticker symbols.  ``rates`` reads today's
Treasury yields (see rates.py), and ``long_history`` the yearly returns since 1928
(see history.py): public tables, no personal data.

``StaticMarket`` serves fixed data; the tests use it, so they need no network.
"""
from __future__ import annotations

import json
import logging
import os
import time
from typing import Any, Iterable, Protocol

import pandas as pd

from . import history as H
from . import rates as R
from .history import History
from .rates import Rates

PRICE_START = "2007-12-01"          # one month before the oldest stress year
CACHE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".cache")
META_TTL = 7 * 86400
PRICE_TTL = 86400
FUND_TYPES = ("ETF", "MUTUALFUND", "MONEYMARKET")


class Market(Protocol):
    def meta(self, symbol: str) -> dict[str, Any]:
        """Keys: found, quote_type, name, category, yield, expense_ratio, sector,
        country, market_cap, exchange, price, asset_classes, top_holdings."""

    def prices(self, symbols: Iterable[str]) -> pd.DataFrame:
        """Daily adjusted closes from PRICE_START, one column per symbol that has data."""

    def rates(self) -> Rates | None:
        """Today's Treasury yields, or None without them."""

    def long_history(self) -> History | None:
        """Yearly returns of stocks, bills and bonds since 1928, or None without them."""


def _yield(info: dict, quote_type: str) -> float | None:
    """Yahoo's yield as a fraction.  Funds report ``yield`` (a fraction).  For
    stocks ``dividendYield`` is the coming year's dividend over the price, in
    percent units in yfinance 1.x (MSFT: 0.87 = $3.92 / $450);
    ``trailingAnnualDividendYield`` (a fraction) is the past year's."""
    def num(k):
        v = info.get(k)
        return float(v) if isinstance(v, (int, float)) and v == v else None
    if quote_type in FUND_TYPES:
        y = num("yield")
        if y is not None:
            return y
    y = num("dividendYield")
    if y is not None:
        return y / 100.0
    y = num("trailingAnnualDividendYield")
    return y if y is not None else (0.0 if quote_type == "EQUITY" else None)


def _fee(info: dict) -> float | None:
    """A fund's yearly fee as a fraction.  yfinance gives ``netExpenseRatio`` in percent
    units (AGG: 0.03 = 0.03%) and, for mutual funds, ``annualReportExpenseRatio`` as a
    fraction (VBTLX: 0.0004).  Money-market funds have neither."""
    for key, scale in (("netExpenseRatio", 100.0), ("annualReportExpenseRatio", 1.0)):
        v = info.get(key)
        if isinstance(v, (int, float)) and v == v and v >= 0:
            return float(v) / scale
    return None


def _fetch_meta(symbol: str) -> dict[str, Any]:
    import yfinance as yf
    logging.getLogger("yfinance").setLevel(logging.CRITICAL)
    out: dict[str, Any] = {"symbol": symbol, "found": False}
    t = yf.Ticker(symbol)
    try:
        info = t.info or {}
    except Exception as exc:                       # unknown ticker, offline
        out["error"] = f"{type(exc).__name__}: {exc}"
        return out
    qt = str(info.get("quoteType") or "").upper()
    if not qt or qt == "NONE":
        return out
    out.update({
        "found": True,
        "quote_type": qt,
        "name": info.get("longName") or info.get("shortName"),
        "category": info.get("category"),
        "yield": _yield(info, qt),
        "expense_ratio": _fee(info) if qt in FUND_TYPES else None,
        "sector": info.get("sector"),
        "country": info.get("country"),
        "market_cap": info.get("marketCap"),
        "exchange": info.get("exchange"),
        "price": info.get("regularMarketPrice") or info.get("navPrice")
        or info.get("previousClose"),
        "asset_classes": None,
        "top_holdings": None,
    })
    if qt in FUND_TYPES:
        try:
            fd = t.funds_data
            if not out["category"]:
                # the basic field is empty for many mutual funds (VFIAX, VBTLX)
                out["category"] = (fd.fund_overview or {}).get("categoryName")
            ac = fd.asset_classes or {}
            out["asset_classes"] = {k: float(v) for k, v in ac.items() if v is not None}
            th = fd.top_holdings
            if th is not None and len(th):
                out["top_holdings"] = {str(k).upper(): float(v)
                                       for k, v in th["Holding Percent"].items()}
                if "Name" in th.columns:
                    out["top_holding_names"] = {str(k).upper(): str(v)
                                                for k, v in th["Name"].items()}
        except Exception as exc:
            out["funds_data_error"] = f"{type(exc).__name__}: {exc}"
    return out


class YahooMarket:
    def __init__(self, cache_dir: str = CACHE_DIR, refresh: bool = False):
        self.cache_dir = cache_dir
        self.refresh = refresh
        self._meta: dict[str, dict] = {}
        self._prices: dict[str, pd.Series] = {}
        self._rates: Rates | None = None
        self._rates_read = False
        self.rates_note: str | None = None
        self._history: History | None = None
        self._history_read = False
        self.history_note: str | None = None
        os.makedirs(os.path.join(cache_dir, "meta"), exist_ok=True)
        os.makedirs(os.path.join(cache_dir, "prices"), exist_ok=True)

    def _fresh(self, path: str, ttl: float) -> bool:
        return (not self.refresh and os.path.exists(path)
                and time.time() - os.path.getmtime(path) < ttl)

    @staticmethod
    def _safe(symbol: str) -> str:
        return "".join(c if c.isalnum() or c in "-_." else "_" for c in symbol)

    def meta(self, symbol: str) -> dict[str, Any]:
        if symbol in self._meta:
            return self._meta[symbol]
        path = os.path.join(self.cache_dir, "meta", self._safe(symbol) + ".json")
        m = None
        if self._fresh(path, META_TTL):
            with open(path) as f:
                m = json.load(f)
            if m.get("quote_type") in FUND_TYPES and "expense_ratio" not in m:
                m = None                # cached before fees were read: read it again
        if m is None:
            try:
                m = _fetch_meta(symbol)
            except Exception as exc:
                m = {"symbol": symbol, "found": False, "error": f"{type(exc).__name__}: {exc}"}
            if m.get("found"):              # don't cache failures: retry next run
                with open(path, "w") as f:
                    json.dump(m, f, indent=1, default=str)
        self._meta[symbol] = m
        return m

    def prices(self, symbols: Iterable[str]) -> pd.DataFrame:
        want = sorted({s for s in symbols if s})
        missing = []
        for s in want:
            if s in self._prices:
                continue
            path = os.path.join(self.cache_dir, "prices", self._safe(s) + ".csv")
            if self._fresh(path, PRICE_TTL):
                ser = pd.read_csv(path, index_col=0, parse_dates=True).iloc[:, 0]
                self._prices[s] = ser.dropna()
            else:
                missing.append(s)
        if missing:
            for s, ser in self._download(missing).items():
                self._prices[s] = ser
                path = os.path.join(self.cache_dir, "prices", self._safe(s) + ".csv")
                ser.rename(s).to_frame().to_csv(path)
        cols = {s: self._prices[s] for s in want if s in self._prices and len(self._prices[s])}
        return pd.DataFrame(cols).sort_index()

    def rates(self) -> Rates | None:
        if not self._rates_read:
            self._rates_read = True
            self._rates = R.today(self.cache_dir, refresh=self.refresh)
            if self._rates is None:
                self.rates_note = ("Today's Treasury yields could not be downloaded, so cash "
                                   "and bond funds use what they paid over the past year "
                                   "(Yahoo's figure).")
        return self._rates

    def long_history(self) -> History | None:
        if not self._history_read:
            self._history_read = True
            self._history = H.load(self.cache_dir, refresh=self.refresh)
            if self._history is None:
                self.history_note = ("The yearly returns since 1928 could not be downloaded "
                                     f"from {H.URL}, so the simulation of other limits is "
                                     "left out. Run plan again later.")
        return self._history

    @staticmethod
    def _download(symbols: list[str]) -> dict[str, pd.Series]:
        try:
            import yfinance as yf
            logging.getLogger("yfinance").setLevel(logging.CRITICAL)
            raw = yf.download(symbols, start=PRICE_START, auto_adjust=True,
                              progress=False, threads=True)
        except Exception:
            return {}
        if raw is None or raw.empty:
            return {}
        close = raw["Close"] if "Close" in raw.columns.get_level_values(0) else raw
        if isinstance(close, pd.Series):
            close = close.to_frame(symbols[0])
        out = {}
        for s in symbols:
            if s in close.columns:
                ser = close[s].dropna()
                if len(ser):
                    ser.index = pd.to_datetime(ser.index).tz_localize(None)
                    out[s] = ser.astype(float)
        return out


class StaticMarket:
    """Fixed data: ``meta`` maps symbol -> meta dict; ``prices`` is a DataFrame;
    ``rates`` today's Treasury yields (None: funds keep their Yahoo figure);
    ``history`` the yearly returns since 1928 (None: no simulation)."""

    def __init__(self, meta: dict[str, dict], prices: pd.DataFrame,
                 rates: Rates | None = None, history: History | None = None):
        self._meta = meta
        self._prices = prices
        self._rates = rates
        self._history = history

    def meta(self, symbol: str) -> dict[str, Any]:
        m = self._meta.get(symbol)
        if m is None:
            return {"symbol": symbol, "found": False}
        return {"symbol": symbol, "found": True, "asset_classes": None,
                "top_holdings": None, **m}

    def prices(self, symbols: Iterable[str]) -> pd.DataFrame:
        cols = [s for s in symbols if s in self._prices.columns]
        return self._prices[sorted(set(cols))].dropna(how="all")

    def rates(self) -> Rates | None:
        return self._rates

    def long_history(self) -> History | None:
        return self._history
