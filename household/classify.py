"""Recognising each holding: what it is, its asset class, how its income is
taxed, its yield, and which long-history fund stands in for years it has no
price data.

Funds are classified by Yahoo's Morningstar category through
``universe/categories.py``; stocks by Yahoo's sector and country.  Stand-ins
come from the tables what-if already uses (``risk.RISK_PROXY_MAP``,
``proxy_resolver``), the fund list's near-copy groups and a few fixed tables
below.  Nothing here downloads anything itself: it reads ``Market``.
"""
from __future__ import annotations

import glob
import json
import os
import re
import sys
from dataclasses import dataclass, field
from functools import lru_cache

from universe.categories import EXCLUDE
from universe.categories import classify as category_class

from . import rates as R
from .schema import CASH_SYMBOLS, Holding

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_WHATIF_DIR = os.path.join(_REPO, "whatif")
for _p in (_REPO, _WHATIF_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)
from proxy_resolver import CATEGORY_PROXY, QUOTETYPE_PROXY  # noqa: E402
from risk import RISK_PROXY_MAP                               # noqa: E402

GROUPS = ("us_stocks", "intl_stocks", "bonds", "cash", "real_estate", "commodities", "other")
GROUP_LABEL = {"us_stocks": "US stocks", "intl_stocks": "International stocks",
               "bonds": "Bonds", "cash": "Cash", "real_estate": "Real estate",
               "commodities": "Commodities and gold", "other": "Other"}
GROUP_TEXT = {"us_stocks": "US stocks", "intl_stocks": "international stocks", "bonds": "bonds",
              "cash": "cash", "real_estate": "real estate", "commodities": "commodities and gold",
              "other": "other"}
STOCK_GROUPS = ("us_stocks", "intl_stocks")
RETURN_KEY = {"us_stocks": "stocks", "intl_stocks": "stocks", "bonds": "bonds", "cash": "cash",
              "real_estate": "real_estate", "commodities": "commodities", "other": "other"}
# Used only when Yahoo has no yield for a holding.
BALLPARK_YIELD = {"us_stocks": 0.012, "intl_stocks": 0.028, "bonds": 0.042, "cash": 0.040,
                  "real_estate": 0.035, "commodities": 0.0, "other": 0.0}
SWEEP_YIELD = 0.005         # uninvested cash at a broker often pays little; set "yield" to change
GLOBAL_US_SHARE = 0.60      # global stock funds and target-date funds: 60% US, 40% international

CLASS_GROUP: dict[str, str] = {
    "us_equity": "us_stocks", "us_equity_style": "us_stocks", "us_equity_size": "us_stocks",
    "sector_equity": "us_stocks",
    "intl_equity": "intl_stocks", "em_equity": "intl_stocks", "intl_equity_style": "intl_stocks",
    "intl_equity_size": "intl_stocks", "region_equity": "intl_stocks",
    "global_equity": "global",
    "real_estate": "real_estate", "global_real_estate": "real_estate",
    "cash": "cash",
    "us_treasury_short": "bonds", "us_treasury_intermediate": "bonds", "us_treasury_long": "bonds",
    "us_bond_core": "bonds", "tips": "bonds", "tips_short": "bonds", "ig_credit": "bonds",
    "hy_credit": "bonds", "us_bond_other": "bonds", "hybrid": "bonds", "intl_bond": "bonds",
    "muni": "bonds",
    "commodities": "commodities", "commodity_single": "commodities", "gold": "commodities",
    "managed_futures": "other", "alternative": "other", "currency": "other", "crypto": "other",
}
TREASURY_CLASSES = {"us_treasury_short", "us_treasury_intermediate", "us_treasury_long",
                    "tips", "tips_short"}
# Categories the fund list leaves out on purpose, but which a household can hold.
EXCLUDED_CATEGORY_CLASS = {
    "Derivative Income": "us_equity", "Option Writing": "us_equity",
    "Options Trading": "us_equity", "Equity Hedged": "us_equity",
    "Defined Outcome": "us_equity", "Target Maturity": "us_bond_other",
}
# Option-income funds (JEPI, JEPQ, QYLD and the like): most of what they pay comes from
# selling options and is taxed as ordinary income, not as qualified dividends.  This is
# the higher-tax ballpark: some of these funds pay part as return of capital or as
# capital gains, which are taxed less.
OPTION_INCOME_CATEGORIES = {"Derivative Income", "Option Writing", "Options Trading"}
SECTOR_FUND = {"Technology": "XLK", "Financial Services": "XLF", "Healthcare": "XLV",
               "Consumer Cyclical": "XLY", "Consumer Defensive": "XLP", "Energy": "XLE",
               "Industrials": "XLI", "Basic Materials": "XLB", "Utilities": "XLU",
               "Communication Services": "VOX", "Real Estate": "VNQ"}
CLASS_STAND_IN = {"em_equity": "EEM", "us_treasury_short": "SHY", "us_treasury_intermediate": "IEF",
                  "us_treasury_long": "TLT", "tips": "TIP", "tips_short": "TIP",
                  "ig_credit": "LQD", "hy_credit": "HYG", "muni": "VWITX", "gold": "GLD"}
CLASS_TEXT = {"em_equity": "emerging-market stocks",
              "us_treasury_short": "short-term Treasury bonds",
              "us_treasury_intermediate": "intermediate-term Treasury bonds",
              "us_treasury_long": "long-term Treasury bonds",
              "tips": "inflation-protected Treasury bonds",
              "tips_short": "short-term inflation-protected Treasury bonds",
              "ig_credit": "investment-grade corporate bonds",
              "hy_credit": "high-yield corporate bonds",
              "muni": "municipal bonds", "gold": "gold"}
GROUP_STAND_IN = {"us_stocks": "SPY", "intl_stocks": "EFA", "bonds": "AGG", "cash": "SHV",
                  "real_estate": "VNQ", "commodities": "DBC"}
MONEY_MARKET_STAND_IN = QUOTETYPE_PROXY.get("MONEYMARKET", "SHV")

_TREASURY_NAME = re.compile(r"(?i)treasury|t-bill|\btips\b")
_MUNI_NAME = re.compile(r"(?i)municipal|tax-exempt|tax exempt|\bmuni\b")
_MONEY_MARKET = re.compile(r"(?i)money market")
_INDEX_NAME = re.compile(r"(?i)\b(index|idx)\b|s&p|\b500\b|total (stock|bond|world|"
                         r"international|market)|target retirement")
_TARGET_DATE = re.compile(r"(?i)target[- ]date|retirement")
_GLOBAL_MIX = re.compile(r"(?i)target[- ]date|world|global")
_INTL_NAME = re.compile(r"(?i)international|\bintl\b|foreign|overseas|emerging|ex-us|ex us|"
                        r"europe|pacific|japan|china|asia")
_EQUITY_RANGE = re.compile(r"(\d+)%\+? ?(?:to (\d+)%)? Equity")
NASDAQ_EXCHANGES = {"NMS", "NGM", "NCM", "NAS", "NASDAQ", "NASDAQGS", "NASDAQGM"}
US_COUNTRIES = {"United States", "USA", "US", None, ""}


@dataclass
class Recognition:
    symbol: str
    kind: str               # stock | etf | mutual_fund | mix_fund | money_market | cash | unknown
    name: str | None = None
    category: str | None = None
    asset_class: str | None = None
    split: dict[str, float] = field(default_factory=dict)    # group -> fraction
    income: dict[str, float] = field(default_factory=dict)   # qualified|ordinary|treasury|muni -> share of the yield
    yield_: float = 0.0
    yield_source: str = "ballpark"     # your file | today's rates | Yahoo | ballpark
    yield_basis: str | None = None     # how today's rates give the yield
    yield_yahoo: float | None = None   # what Yahoo shows: the past year's payouts
    cap_gain_payout: float = 0.0
    meta_symbol: str | None = None      # whose Yahoo data describes it (itself, or your proxy)
    quote_type: str | None = None
    sector: str | None = None
    country: str | None = None
    market_cap: float | None = None
    exchange: str | None = None
    top_holdings: dict[str, float] | None = None
    is_index: bool = False
    recognised: bool = True
    notes: list[str] = field(default_factory=list)

    @property
    def stock_share(self) -> float:
        return sum(self.split.get(g, 0.0) for g in STOCK_GROUPS)

    @property
    def label(self) -> str:
        return {"stock": "stock", "etf": "ETF", "mutual_fund": "mutual fund",
                "mix_fund": "target-date or balanced fund", "money_market": "money-market fund",
                "cash": "cash", "unknown": "not recognised"}[self.kind]

    @property
    def income_label(self) -> str:
        names = {"qualified": "qualified dividends", "ordinary": "interest or ordinary dividends",
                 "treasury": "Treasury interest (no state tax)",
                 "muni": "municipal bond interest (state tax only)"}
        parts = [k for k, v in sorted(self.income.items(), key=lambda kv: -kv[1]) if v > 0.005]
        if len(parts) == 1:
            return names[parts[0]]
        return ", ".join(f"{self.income[k]:.0%} {names[k]}" for k in parts)


def _split_for_class(asset_class: str) -> dict[str, float]:
    g = CLASS_GROUP.get(asset_class, "other")
    if g == "global":
        return {"us_stocks": GLOBAL_US_SHARE, "intl_stocks": 1 - GLOBAL_US_SHARE}
    return {g: 1.0}


def _mix_split(category: str | None, asset_classes: dict | None,
               name: str | None = None) -> tuple[dict[str, float], str]:
    """Stock/bond/cash split of a target-date or balanced fund, or of a fund
    with no category.  The stock part is split US/international by the
    category or name: target-date, world and global funds 60/40."""
    ac = asset_classes or {}
    stock = float(ac.get("stockPosition") or 0)
    bond = float(ac.get("bondPosition") or 0) + float(ac.get("preferredPosition") or 0) \
        + float(ac.get("convertiblePosition") or 0)
    cash = float(ac.get("cashPosition") or 0)
    other = float(ac.get("otherPosition") or 0)
    total = stock + bond + cash + other
    basis = "Yahoo's percentages for the fund"
    if total < 0.5:                       # no fund data: read the category name
        m = _EQUITY_RANGE.search(category or "")
        if m:
            lo = float(m.group(1)) / 100
            hi = float(m.group(2)) / 100 if m.group(2) else 1.0
            stock = (lo + hi) / 2
        else:
            stock = 0.6
        bond, cash, other, total = 1 - stock, 0.0, 0.0, 1.0
        basis = "a rough guess from its category name, because Yahoo has no data on the fund"
    if _GLOBAL_MIX.search(category or "") or _GLOBAL_MIX.search(name or ""):
        us = GLOBAL_US_SHARE
    elif _INTL_NAME.search(name or ""):
        us = 0.0
    else:
        us = 1.0
    split = {"us_stocks": stock * us, "intl_stocks": stock * (1 - us), "bonds": bond,
             "cash": cash, "other": other}
    return {g: v / total for g, v in split.items() if v > 1e-9}, basis


def _income(split: dict[str, float], *, treasury: bool, muni: bool, reit: bool,
            international_qualified: float) -> dict[str, float]:
    """Share of the yield by kind of income, weighting each part by its ballpark yield."""
    out = {"qualified": 0.0, "ordinary": 0.0, "treasury": 0.0, "muni": 0.0}
    for g, frac in split.items():
        y = frac * (BALLPARK_YIELD[g] or 0.001)
        if g == "us_stocks":
            out["ordinary" if reit else "qualified"] += y
        elif g == "intl_stocks":
            out["qualified"] += y * international_qualified
            out["ordinary"] += y * (1 - international_qualified)
        elif g in ("bonds", "cash"):
            out["muni" if muni else "treasury" if treasury else "ordinary"] += y
        else:
            out["ordinary"] += y
    s = sum(out.values())
    return {k: v / s for k, v in out.items() if v > 0} if s else {"ordinary": 1.0}


def market_rates(market) -> R.Rates | None:
    """The market's Treasury yields today, if it has them."""
    get = getattr(market, "rates", None)
    return get() if callable(get) else None


def recognise(h: Holding, market, *, international_qualified: float = 0.70,
              inflation: float = 0.025) -> Recognition:
    sym = h.symbol
    if sym in CASH_SYMBOLS:
        r = Recognition(symbol=sym, kind="cash", name="Uninvested cash", split={"cash": 1.0},
                        asset_class="cash", income={"ordinary": 1.0})
        r.yield_, r.yield_source = ((h.yield_, "your file") if h.yield_ is not None
                                    else (SWEEP_YIELD, "ballpark"))
        return r

    m = market.meta(sym)
    meta_symbol = sym
    if not m.get("found") and h.proxy:
        pm = market.meta(h.proxy)
        if pm.get("found"):
            m, meta_symbol = pm, h.proxy
    if not m.get("found"):
        r = Recognition(symbol=sym, kind="unknown", split={"other": 1.0},
                        income={"ordinary": 1.0}, recognised=False)
        r.notes.append(f"{sym} isn't on Yahoo"
                       + (f", and neither is the similar public fund you named, {h.proxy}"
                          if h.proxy else "")
                       + ". To fix this, name a similar public fund for it as "
                         "\"similar_public_fund\" in your household file.")
        if h.yield_ is not None:
            r.yield_, r.yield_source = h.yield_, "your file"
        return r

    qt = str(m.get("quote_type") or "").upper()
    name, cat = m.get("name"), m.get("category")
    r = Recognition(symbol=sym, kind="unknown", name=name, category=cat, meta_symbol=meta_symbol,
                    quote_type=qt, sector=m.get("sector"), country=m.get("country"),
                    market_cap=m.get("market_cap"), exchange=m.get("exchange"),
                    top_holdings=m.get("top_holdings"))
    if meta_symbol != sym:
        r.notes.append(f"{sym} isn't on Yahoo, so it is described by the similar public fund "
                       f"you named, {meta_symbol}.")
    treasury = muni = reit = False
    if qt == "EQUITY":
        r.kind = "stock"
        intl = r.country not in US_COUNTRIES
        r.asset_class = "intl_stock" if intl else "us_stock"
        r.split = {"intl_stocks" if intl else "us_stocks": 1.0}
        reit = r.sector == "Real Estate"
    elif qt == "MONEYMARKET" or _MONEY_MARKET.search(cat or "") or _MONEY_MARKET.search(name or ""):
        r.kind, r.asset_class, r.split = "money_market", "cash", {"cash": 1.0}
        treasury = bool(_TREASURY_NAME.search(name or ""))
        muni = bool(_MUNI_NAME.search(name or "") or _MUNI_NAME.search(cat or ""))
    elif qt in ("ETF", "MUTUALFUND"):
        r.kind = "etf" if qt == "ETF" else "mutual_fund"
        tier, ac = category_class(cat, name)
        if tier == EXCLUDE and ac.startswith("multi-asset mix"):
            r.kind = "mix_fund"
            r.split, basis = _mix_split(cat, m.get("asset_classes"), name)
            r.notes.append(f"{sym} is a target-date or balanced fund. It is split into stocks, "
                           f"bonds and cash by {basis}.")
        else:
            if tier == EXCLUDE or tier == "unclassified":
                ac = EXCLUDED_CATEGORY_CLASS.get(cat or "")
                if ac is None and (cat or "").startswith("Muni"):
                    ac = "muni"
            ac_data = m.get("asset_classes") or {}
            if ac in CLASS_GROUP:
                r.asset_class, r.split = ac, _split_for_class(ac)
                if cat in EXCLUDED_CATEGORY_CLASS:
                    r.notes.append(f"{sym} is in Morningstar's \"{cat}\" category, which this "
                                   f"tool counts as {GROUP_TEXT[next(iter(r.split))]}."
                                   + (" Its payouts are taxed as ordinary income, because they "
                                      "come mostly from selling options."
                                      if cat in OPTION_INCOME_CATEGORIES else ""))
            elif sum(float(v or 0) for v in ac_data.values()) >= 0.5:
                r.split, _ = _mix_split(None, ac_data, name)
                r.notes.append(f"{sym}: Yahoo gives no category for it that this tool "
                               f"recognises (\"{cat or 'none'}\"), so it is split by Yahoo's "
                               f"percentages for it: {split_text(r.split)}.")
            else:
                r.split, r.recognised = {"other": 1.0}, False
                r.notes.append(f"{sym} is in a category this tool doesn't recognise "
                               f"(\"{cat or 'none'}\"), so it is counted as \"Other\". To fix "
                               f"this, name a similar public fund for it as "
                               f"\"similar_public_fund\" in your household file.")
        treasury = r.asset_class in TREASURY_CLASSES or (
            r.split.keys() <= {"bonds", "cash"} and bool(_TREASURY_NAME.search(name or "")))
        muni = r.asset_class == "muni"
        reit = r.asset_class in ("real_estate", "global_real_estate")
    else:
        r.split, r.recognised = {"other": 1.0}, False
        r.notes.append(f"{sym} is a kind of security this tool doesn't handle (Yahoo calls it "
                       f"\"{qt}\"), so it is counted as \"Other\".")

    if h.state_tax_free is not None:
        treasury = h.state_tax_free
    r.income = _income(r.split, treasury=treasury, muni=muni, reit=reit,
                       international_qualified=international_qualified)
    if r.kind in ("etf", "mutual_fund") and cat in OPTION_INCOME_CATEGORIES:
        r.income = {"ordinary": 1.0}

    if h.yield_ is not None:
        r.yield_, r.yield_source = h.yield_, "your file"
    elif m.get("yield") is not None:
        r.yield_, r.yield_source = float(m["yield"]), "Yahoo"
        r.yield_yahoo = r.yield_
    else:
        r.yield_ = sum(f * BALLPARK_YIELD[g] for g, f in r.split.items())
        r.yield_source = "ballpark"
    # cash and bond funds earn today's yields, not what they paid over the past year
    if h.yield_ is None and r.split and r.split.keys() <= {"bonds", "cash"}:
        rates = market_rates(market)
        terms = R.terms_for(cat, name, money_market=r.kind == "money_market",
                            muni=muni) if rates else None
        got = (R.fund_yield(terms, rates, inflation=inflation, fee=m.get("expense_ratio"))
               if terms else None)
        if got:
            r.yield_, r.yield_basis = got
            r.yield_source = "today's rates"

    r.is_index = bool(_INDEX_NAME.search(name or ""))
    if h.cap_gain_payout is not None:
        r.cap_gain_payout = h.cap_gain_payout
    elif qt == "MUTUALFUND" and r.kind != "money_market":
        index_like = r.is_index or bool(_TARGET_DATE.search(cat or ""))
        r.cap_gain_payout = r.stock_share * (0.003 if index_like else 0.03)
    return r


# --------------------------------------------------------------------------
# stand-ins for years without price data
# --------------------------------------------------------------------------
@dataclass
class Candidate:
    tickers: dict[str, float]           # ticker -> share of the holding
    source: str
    basis: str
    always: bool = False                # replaces the holding's own prices in every year


@lru_cache(maxsize=1)
def near_copy_chains() -> dict[str, tuple[str, ...]]:
    """Fund list near-copy groups: ticker -> its group's members, oldest first."""
    files = sorted(glob.glob(os.path.join(_REPO, "universe", "output", "universe_*.json")))
    if not files:
        return {}
    try:
        with open(files[-1]) as f:
            u = json.load(f)
    except (OSError, ValueError):
        return {}
    out: dict[str, tuple[str, ...]] = {}
    for row in (u.get("exposures") or []) + (u.get("spanned") or []):
        chain = tuple(row.get("history_chain") or row.get("members") or ())
        for t in row.get("members") or ():
            out.setdefault(t, chain)
    return out


def candidates(h: Holding, r: Recognition, chains: dict[str, tuple[str, ...]] | None = None
               ) -> list[Candidate]:
    """Possible stand-ins in order of preference; the first one with 2008 data is used."""
    chains = near_copy_chains() if chains is None else chains
    sym = r.meta_symbol or r.symbol
    out: list[Candidate] = []
    if h.proxy:
        out.append(Candidate({h.proxy: 1.0}, "your file",
                             f"{h.proxy} is the similar public fund you named for it.",
                             always=True))
    if r.kind in ("money_market", "cash"):
        why = ("Cash has no price history" if r.kind == "cash" else
               "A money-market fund's price stays at $1, so its price history shows no return")
        out.append(Candidate({MONEY_MARKET_STAND_IN: 1.0}, "money-market rule",
                             f"{why}; {MONEY_MARKET_STAND_IN}, a fund of Treasury bills, stands "
                             f"in for it.", always=True))
        return out
    if sym in RISK_PROXY_MAP:
        p = RISK_PROXY_MAP[sym]
        out.append(Candidate({p: 1.0}, "what-if's fixed list",
                             f"{p} is the what-if tool's stand-in for it."))
    for t in chains.get(sym, ()):
        if t != sym:
            out.append(Candidate({t: 1.0}, "fund list near-copy",
                                 f"{t} is a near-copy of it in the fund list."))
    if r.category in CATEGORY_PROXY:
        p = CATEGORY_PROXY[r.category]
        out.append(Candidate({p: 1.0}, "category table",
                             f"{p} stands in for funds in Morningstar's \"{r.category}\" "
                             f"category."))
    if r.kind == "stock":
        p = SECTOR_FUND.get(r.sector or "")
        if p:
            out.append(Candidate({p: 1.0}, "sector fund",
                                 f"{p} is a fund of {r.sector} stocks. A sector fund falls "
                                 f"less than a single stock, so the loss may be too small."))
    if r.kind == "mix_fund":
        blend: dict[str, float] = {}
        for g, f in r.split.items():
            t = GROUP_STAND_IN.get(g)
            if t:
                blend[t] = blend.get(t, 0.0) + f
        if blend:
            s = sum(blend.values())
            out.append(Candidate({t: v / s for t, v in blend.items()}, "fund's split",
                                 "A blend of index funds stands in for it, in the fund's "
                                 "own split between stocks, bonds and cash."))
    p = CLASS_STAND_IN.get(r.asset_class or "")
    if p:
        out.append(Candidate({p: 1.0}, "asset-class fund",
                             f"{p} stands in for {CLASS_TEXT.get(r.asset_class, r.asset_class)}."))
    if len(r.split) == 1:
        g = next(iter(r.split))
        p = GROUP_STAND_IN.get(g)
        if p:
            out.append(Candidate({p: 1.0}, "asset-class fund",
                                 f"{p} stands in for {GROUP_TEXT[g]}."))
    elif r.split and r.kind != "mix_fund":       # global stock funds
        blend = {GROUP_STAND_IN[g]: f for g, f in r.split.items() if g in GROUP_STAND_IN}
        if blend:
            out.append(Candidate(blend, "asset-class fund",
                                 "A blend of index funds for US and international stocks stands "
                                 "in for it."))
    return out


_CLASS_PAIRS = {"GOOG": "GOOG/GOOGL", "GOOGL": "GOOG/GOOGL", "BRK-A": "BRK-A/BRK-B",
                "BRK-B": "BRK-A/BRK-B", "FOX": "FOX/FOXA", "FOXA": "FOX/FOXA",
                "NWS": "NWS/NWSA", "NWSA": "NWS/NWSA"}


def company_key(symbol: str) -> str:
    """One name per company: the share classes of Alphabet, Berkshire, Fox and News Corp."""
    s = symbol.upper().replace(".", "-")
    return _CLASS_PAIRS.get(s, s)


def is_nasdaq100_fund(r: Recognition) -> bool:
    return bool(re.search(r"(?i)nasdaq|\bqqq", f"{r.name or ''} {r.symbol}"))


def broad_index_fund(r: Recognition) -> bool:
    """Funds whose weights follow company size, so a missing company can be estimated."""
    return r.category == "Large Blend" or is_nasdaq100_fund(r)


def split_text(split: dict[str, float]) -> str:
    """'54% US stocks, 36% international stocks, 8% bonds, 2% cash' (parts under 0.5% left out)."""
    return ", ".join(f"{f:.0%} {GROUP_TEXT[g]}" for g, f in
                     sorted(split.items(), key=lambda kv: -kv[1]) if f >= 0.005)


def describe_class(r: Recognition) -> str:
    if r.kind == "stock":
        return f"{GROUP_LABEL[next(iter(r.split))]} ({r.sector or 'sector unknown'})"
    if len(r.split) == 1:
        return GROUP_LABEL[next(iter(r.split))] + (f" ({r.category})" if r.category else "")
    return split_text(r.split)
