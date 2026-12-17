"""The household check: no trades, only measurement.

For every holding in every account it works out today's value and the part
that is "your money" (a traditional account still owes the withdrawal tax),
then measures the household as a whole:

  * the mix by asset class, on the broker's numbers and on your money;
  * the largest companies, counting what you hold through funds;
  * the loss in 2008, 2020 and 2022: each holding's own calendar-year return,
    weighted by your money, with a stand-in for years a holding has no data;
  * the yearly tax on dividends and interest in taxable accounts, and each
    holding's return after tax and after inflation;
  * warnings;
  * what-if's checks (daily-data stress years, simulation, correlations) on
    the household as one set of weights, then on the taxable accounts and on the
    retirement accounts, each group as one set of weights;
  * each stock fund's and stock's own yearly growth over the last 10 years (or 5),
    beside the expected return the tool uses.
"""
from __future__ import annotations

import contextlib
import datetime as _dt
import io
import os
import sys
from collections import defaultdict
from dataclasses import asdict, dataclass, field, replace
from typing import Any

import pandas as pd

from . import classify as C
from . import tax as T
from .schema import (NO_LIMIT, TAX_FREE_TYPES, Account, Holding, Household, InputError,
                     near_term_names, retirement_names)

STRESS_YEARS = (2008, 2020, 2022)       # the same years as what-if's loss_floor
MIN_COVERAGE = 0.90                     # a year with less data than this is not judged
YEAR_END_SLACK = 10                     # days: a close this near 31 December counts as year-end
PAST_YEARS = (10, 5)                    # each stock and stock fund's own past growth: over
                                        # the last 10 years, or 5 if its data is shorter
MIN_PAST_YEARS = 1.0                    # with less data than this, no past growth is shown
WASH_DAYS = 30
STALE_PRICE_DAYS = 7


@dataclass
class Position:
    account: Account
    holding: Holding
    rec: C.Recognition
    price: float | None = None
    price_date: str | None = None
    price_source: str = ""
    value: float = 0.0
    factor: float = 1.0
    your_value: float = 0.0
    lots: list[dict] = field(default_factory=list)
    stand_in: C.Candidate | None = None
    own_covers: bool = False            # own prices reach back to the oldest stress year
    returns: dict[int, float | None] = field(default_factory=dict)
    sources: dict[int, str] = field(default_factory=dict)
    past: dict[str, Any] | None = None  # its own growth a year over the last 10 (or 5) years

    @property
    def symbol(self) -> str:
        return self.holding.symbol


# --------------------------------------------------------------------------
# prices and calendar-year returns
# --------------------------------------------------------------------------
def _close_near(ser: pd.Series, day: _dt.date) -> float | None:
    s = ser.loc[:pd.Timestamp(day)].dropna()
    if s.empty or (pd.Timestamp(day) - s.index[-1]).days > YEAR_END_SLACK:
        return None
    return float(s.iloc[-1])


def year_return(ser: pd.Series | None, year: int) -> float | None:
    """Total return from the last close of the previous year to the last close of ``year``."""
    if ser is None or ser.dropna().empty:
        return None
    a = _close_near(ser, _dt.date(year - 1, 12, 31))
    b = _close_near(ser, _dt.date(year, 12, 31))
    if a is None or b is None or a <= 0:
        return None
    return b / a - 1


def past_growth(ser: pd.Series | None) -> dict[str, Any] | None:
    """Growth a year (CAGR) of a price series that has dividends reinvested, over
    the last 10 years; over the last 5 if the data doesn't reach back 10; over all
    of it if it doesn't reach back 5 either, as long as that is at least a year.
    None without that much data."""
    s = ser.dropna() if ser is not None else None
    if s is None or s.empty or s.iloc[0] <= 0:
        return None
    end = s.index[-1]
    for n in PAST_YEARS:
        day = end - pd.DateOffset(years=n)
        if s.index[0] <= day:               # the last close on or before that day
            a = float(s.loc[:day].iloc[-1])
            if a <= 0:
                return None
            return {"rate": (float(s.iloc[-1]) / a) ** (1 / n) - 1, "years": float(n),
                    "start": day.date().isoformat(), "end": end.date().isoformat(),
                    "full": True}
    years = (end - s.index[0]).days / 365.25
    if years < MIN_PAST_YEARS:
        return None
    return {"rate": (float(s.iloc[-1]) / float(s.iloc[0])) ** (1 / years) - 1, "years": years,
            "start": s.index[0].date().isoformat(), "end": end.date().isoformat(),
            "full": False}


def _has_stocks(r: C.Recognition) -> bool:
    """A holding whose expected return is a rough figure for its asset class (stocks,
    real estate, commodities), not what its bonds yield today."""
    return (r.kind not in ("money_market", "cash", "unknown") and bool(r.split)
            and not r.split.keys() <= {"bonds", "cash"})


def _blend_return(px: pd.DataFrame, tickers: dict[str, float], year: int) -> float | None:
    total = 0.0
    for t, f in tickers.items():
        r = year_return(px[t] if t in px.columns else None, year)
        if r is None:
            return None
        total += f * r
    return total


# --------------------------------------------------------------------------
# the check
# --------------------------------------------------------------------------
def build_positions(hh: Household, market, *, today: _dt.date, chains: dict | None = None,
                    warnings: list[str] | None = None) -> list[Position]:
    """Every holding in every account, recognised, valued, and with its return
    (or a stand-in's) in each stress year."""
    s = hh.settings
    warnings = [] if warnings is None else warnings
    recs: dict[tuple, C.Recognition] = {}
    positions: list[Position] = []
    for acct in hh.accounts:
        for h in acct.holdings:
            key = (h.symbol, h.proxy, h.yield_, h.cap_gain_payout, h.state_tax_free)
            if key not in recs:
                recs[key] = C.recognise(h, market, international_qualified=s.international_qualified,
                                        inflation=s.inflation)
            positions.append(Position(account=acct, holding=h, rec=recs[key]))
    own = sorted({p.symbol for p in positions
                  if p.rec.meta_symbol == p.symbol and p.rec.kind != "money_market"})
    px = market.prices(own)
    _values(positions, px, s, today, warnings)
    _history(positions, market, px, chains, warnings)
    for p in positions:
        if _has_stocks(p.rec) and p.rec.meta_symbol == p.symbol and p.symbol in px.columns:
            p.past = past_growth(px[p.symbol])
    return positions


def run_check(hh: Household, market, *, today: _dt.date | None = None,
              with_whatif: bool = True, chains: dict | None = None,
              with_groups: bool = True) -> dict[str, Any]:
    """``with_groups``: also run what-if on the taxable and the retirement accounts,
    each group on its own (the check report shows them; `plan` doesn't)."""
    today = today or _dt.date.today()
    s = hh.settings
    warnings: list[str] = list(hh.warnings)
    positions = build_positions(hh, market, today=today, chains=chains, warnings=warnings)

    total_broker = sum(p.value for p in positions)
    total_your = sum(p.your_value for p in positions)
    if total_your <= 0:
        raise InputError(["the household has no value"])

    result: dict[str, Any] = {
        "as_of": today.isoformat(),
        "source": os.path.basename(hh.source) if hh.source else None,
        "settings": asdict(s),
        "limit_given": hh.limit_given,
        "rates": T.rates(s),
        "totals": _totals(hh, positions, total_broker, total_your),
        "positions": [_position_row(p) for p in positions],
        "mix": _mix(positions, total_broker, total_your),
        "companies": _companies(positions, market, total_broker, total_your, s),
        "stress": _stress(hh, positions, total_broker, total_your),
        "tax": _tax(positions, s),
        "after_tax": _after_tax(positions, s),
        "fund_yields": fund_yields(p.rec for p in positions),
        "treasury": today_rates(market),
        "stand_ins": _stand_in_rows(positions),
    }
    warnings += _warnings(hh, positions, result, today)
    for r in {id(p.rec): p.rec for p in positions}.values():
        warnings += [n for n in r.notes if not n.startswith(f"{r.symbol}: split by")]
    result["warnings"] = list(dict.fromkeys(warnings))
    result["whatif"] = (run_whatif(positions, s, total_your) if with_whatif
                        else {"performed": False, "skipped_reason": "turned off (--no-whatif)"})
    result["whatif_groups"] = (whatif_groups(hh, positions) if with_whatif and with_groups
                               else [])
    return result


def account_groups(hh: Household) -> list[dict[str, Any]]:
    """The taxable accounts and the other (retirement) accounts, each with the loss
    limit `plan` gives exactly those accounts (None: no limit covers them as a
    group).  A group that is empty, or that is every account, is left out."""
    s, every = hh.settings, [a.name for a in hh.accounts]
    near = s.limit if s.near_term_limit is None else s.near_term_limit
    limits = [(near_term_names(s, hh.accounts), near),
              (retirement_names(s, hh.accounts), s.retirement_limit)]
    out = []
    for kind, taxable in (("taxable", True), ("retirement", False)):
        names = [a.name for a in hh.accounts if a.taxable == taxable]
        if not names or names == every:
            continue
        limit = next((lim for n, lim in limits if n == names), None)
        out.append({"kind": kind, "accounts": names,
                    "limit": None if limit is None or limit >= NO_LIMIT else limit})
    return out


def whatif_groups(hh: Household, positions: list[Position]) -> list[dict[str, Any]]:
    """What-if's checks on each group of accounts as one set of weights, judged
    against the group's own limit."""
    out = []
    for g in account_groups(hh):
        mine = [p for p in positions if p.account.name in g["accounts"]]
        total = sum(p.your_value for p in mine)
        s = replace(hh.settings, limit=NO_LIMIT if g["limit"] is None else g["limit"])
        wi = (run_whatif(mine, s, total) if total > 0 else
              {"performed": False, "skipped_reason": "no allocations to check"})
        out.append({**g, "your_money": total, "whatif": wi})
    return out


def _values(positions: list[Position], px: pd.DataFrame, s, today, warnings) -> None:
    problems = []
    for p in positions:
        h, r = p.holding, p.rec
        if h.value is not None:
            p.value = h.value
            p.price = h.value / h.shares if h.shares else None
            p.price_source = "your file (value)"
        else:
            price, src, when = h.price, "your file", None
            if price is None and r.kind == "money_market":
                price, src = 1.0, "money-market fund ($1 a share)"
            if price is None and r.meta_symbol == h.symbol and h.symbol in px.columns:
                ser = px[h.symbol].dropna()
                if len(ser):
                    price, src, when = float(ser.iloc[-1]), "Yahoo close", ser.index[-1].date()
            if price is None:
                problems.append(f"{p.account.name} {h.symbol}: no price; add \"price\" or "
                                f"\"value\" for it in the file")
                continue
            p.price, p.price_source = price, src
            p.price_date = when.isoformat() if when else None
            if when and (today - when).days > STALE_PRICE_DAYS:
                warnings.append(f"{h.symbol}: the latest price on Yahoo is from {when}, so "
                                f"its value may be out of date.")
            p.value = (h.shares or 0.0) * price
        p.factor = 1.0 - s.withdrawal_tax if p.account.type == "traditional" else 1.0
        p.your_value = p.value * p.factor
        if p.account.taxable and h.lots and p.price is not None and r.kind != "money_market":
            for lot in h.lots:
                g = T.lot_gain(lot, p.price, today, s)
                p.lots.append({"date": lot.date.isoformat(), "shares": lot.shares,
                               "cost": lot.cost, "value": lot.shares * p.price, **g})
    if problems:
        raise InputError(problems)
    if s.unrealised_gains_tax:
        _deduct_gains_tax(positions, s)


def _deduct_gains_tax(positions: list[Position], s) -> None:
    """Take the tax on selling every taxable purchase off "your money".  Gains and
    losses net across the household.  Losses beyond the gains count only up to
    the $3,000 a year that can reduce other income, so each loss's tax saving is
    scaled down by the same fraction to fit."""
    taxes = [l["tax"] for p in positions for l in p.lots]
    gains = sum(t for t in taxes if t > 0)
    losses = sum(t for t in taxes if t < 0)
    scale = (T.net_sale_tax(taxes, s) - gains) / losses if losses < 0 else 1.0
    for p in positions:
        p.your_value -= sum(t if t > 0 else t * scale for t in (l["tax"] for l in p.lots))


def _history(positions, market, px, chains, warnings) -> None:
    """Choose a stand-in for every holding without 2008 data; fill each year's return."""
    first = STRESS_YEARS[0]
    need: dict[int, list[C.Candidate]] = {}
    for i, p in enumerate(positions):
        own = px[p.symbol] if (p.rec.meta_symbol == p.symbol and p.symbol in px.columns) else None
        p.own_covers = (p.rec.kind not in ("money_market", "cash")
                        and year_return(own, first) is not None)
        cands = C.candidates(p.holding, p.rec, chains)
        if cands and (cands[0].always or not p.own_covers):
            need[i] = cands
    extra = sorted({t for cs in need.values() for c in cs for t in c.tickers} - set(px.columns))
    if extra:
        more = market.prices(extra)
        px = pd.concat([px, more[[c for c in more.columns if c not in px.columns]]], axis=1,
                       sort=True)
    for i, p in enumerate(positions):
        cands = need.get(i, [])
        if cands and cands[0].source == "your file":
            p.stand_in = cands[0]
            if _blend_return(px, p.stand_in.tickers, first) is None:
                warnings.append(f"{p.symbol}: the similar public fund you named for it, "
                                f"{p.holding.proxy}, has no price data for {first} either.")
        else:
            for c in cands:
                if all(year_return(px[t] if t in px.columns else None, first) is not None
                       for t in c.tickers):
                    p.stand_in = c
                    break
        own = px[p.symbol] if (p.rec.meta_symbol == p.symbol and p.symbol in px.columns) else None
        if p.stand_in is None and not p.own_covers and p.rec.meta_symbol:
            start = own.dropna().index[0].date() if own is not None and own.notna().any() else None
            warnings.append(
                f"{p.symbol} has no price data for {first}, and no fund was found to stand in "
                f"for it, so it is left out of the {first} loss."
                + (f" The what-if simulation can only start when its price data starts "
                   f"({start}), so the simulation leaves out {first}." if start else "")
                + " To fix this, name a similar public fund for it as \"similar_public_fund\" "
                  "in your household file.")
        for y in STRESS_YEARS:
            r, src = None, ""
            if p.stand_in is None or not p.stand_in.always:
                if p.rec.kind not in ("money_market", "cash"):
                    r = year_return(own, y)
                    src = p.symbol if r is not None else ""
            if r is None and p.stand_in is not None:
                r = _blend_return(px, p.stand_in.tickers, y)
                src = "+".join(p.stand_in.tickers) if r is not None else ""
            p.returns[y], p.sources[y] = r, src


# --------------------------------------------------------------------------
# sections
# --------------------------------------------------------------------------
def _totals(hh, positions, total_broker, total_your) -> dict[str, Any]:
    rows = []
    for a in hh.accounts:
        ps = [p for p in positions if p.account is a]
        b, y = sum(p.value for p in ps), sum(p.your_value for p in ps)
        rows.append({"account": a.name, "type": a.type, "broker": b, "your_money": y,
                     "factor": ps[0].factor if ps else None})
    return {"broker": total_broker, "your_money": total_your, "by_account": rows}


def _position_row(p: Position) -> dict[str, Any]:
    r = p.rec
    cost = sum(l["cost"] for l in p.lots) if p.lots else None
    label = (f"no public ticker, described by {r.meta_symbol}"
             if r.meta_symbol and r.meta_symbol != p.symbol else r.label)
    return {"account": p.account.name, "type": p.account.type, "symbol": p.symbol,
            "name": r.name, "kind": r.kind, "kind_label": label, "sector": r.sector,
            "category": r.category,
            "described_by": (r.meta_symbol if r.meta_symbol and r.meta_symbol != p.symbol
                             else None),
            "class": C.describe_class(r), "split": r.split,
            "shares": p.holding.shares, "price": p.price, "price_date": p.price_date,
            "price_source": p.price_source, "value": p.value, "factor": p.factor,
            "your_money": p.your_value, "cost": cost,
            "gain": (sum(l["gain"] for l in p.lots) if p.lots else None), "lots": p.lots,
            "yield": r.yield_, "yield_source": r.yield_source, "income": r.income_label,
            "cap_gain_payout": r.cap_gain_payout, "recognised": r.recognised}


def _mix(positions, total_broker, total_your) -> dict[str, Any]:
    b, y = defaultdict(float), defaultdict(float)
    for p in positions:
        for g, f in p.rec.split.items():
            b[g] += p.value * f
            y[g] += p.your_value * f
    rows = [{"group": g, "label": C.GROUP_LABEL[g], "broker": b[g], "broker_share": b[g] / total_broker,
             "your_money": y[g], "your_share": y[g] / total_your}
            for g in C.GROUPS if b[g] > 0.005 or y[g] > 0.005]
    st = {k: sum(r[k] for r in rows if r["group"] in C.STOCK_GROUPS)
          for k in ("broker", "broker_share", "your_money", "your_share")}
    return {"rows": rows, "stocks": st}


def _companies(positions, market, total_broker, total_your, s) -> dict[str, Any]:
    """Each company's total, counting its weight inside every stock fund held."""
    direct, via = defaultdict(float), defaultdict(list)
    direct_broker = defaultdict(float)
    notes: list[str] = []
    stocks, names = {}, {}
    for p in positions:
        if p.rec.kind == "stock":
            k = C.company_key(p.symbol)
            direct[k] += p.your_value
            direct_broker[k] += p.value
            stocks[k] = p.rec
            names[k] = p.rec.name
    ref_caps: dict[str, tuple[str, float, float] | None] = {}
    for p in positions:
        r = p.rec
        if r.kind == "mix_fund":
            notes.append(f"{p.symbol} holds other funds, so the companies inside it aren't "
                         f"counted.")
            continue
        if r.kind not in ("etf", "mutual_fund") or r.stock_share <= 0:
            continue
        th: dict[str, float] = defaultdict(float)
        for t, w in (r.top_holdings or {}).items():
            th[C.company_key(t)] += w
        fund_names = market.meta(r.meta_symbol).get("top_holding_names") or {}
        for t, n in fund_names.items():
            names.setdefault(C.company_key(t), n)
        if not th:
            notes.append(f"Yahoo lists no holdings for {p.symbol}, so the companies inside it "
                         f"aren't counted.")
            continue
        for k, w in th.items():
            via[k].append({"fund": p.symbol, "account": p.account.name, "weight": w,
                           "your_money": p.your_value * w, "estimated": False})
        if not C.broad_index_fund(r):
            continue
        for k, sr in stocks.items():
            if k in th or not sr.market_cap:
                continue
            if C.is_nasdaq100_fund(r) and sr.exchange not in C.NASDAQ_EXCHANGES:
                continue
            fund_key = r.meta_symbol or r.symbol
            if fund_key not in ref_caps:
                ref_caps[fund_key] = _reference_cap(th, market)
            ref = ref_caps[fund_key]
            if ref is None:
                continue
            ref_t, ref_w, ref_cap = ref
            w = min(ref_w, ref_w * sr.market_cap / ref_cap)
            via[k].append({"fund": p.symbol, "account": p.account.name, "weight": w,
                           "your_money": p.your_value * w, "estimated": True,
                           "basis": f"market value {sr.market_cap / ref_cap:.2f} x {ref_t}'s"})
    rows = []
    for k in set(direct) | set(via):
        through = sum(v["your_money"] for v in via.get(k, []))
        tot = direct.get(k, 0.0) + through
        rows.append({"company": k, "name": names.get(k), "direct": direct.get(k, 0.0),
                     "through_funds": through,
                     "total": tot, "share": tot / total_your,
                     "direct_share_of_broker": direct_broker.get(k, 0.0) / total_broker,
                     "held_directly": k in direct, "via": via.get(k, []),
                     "over_warning": tot / total_your > s.company_warning})
    rows.sort(key=lambda r: -r["total"])
    return {"rows": rows, "notes": list(dict.fromkeys(notes)),
            "warning_level": s.company_warning}


def _reference_cap(th: dict[str, float], market) -> tuple[str, float, float] | None:
    """The smallest top-10 company with a known market value: (ticker, weight, cap)."""
    for t, w in sorted(th.items(), key=lambda kv: kv[1]):
        if "/" in t:            # a share-class pair: the list may show one class only
            continue
        m = market.meta(t)
        cap = m.get("market_cap") if m.get("found") else None
        if cap:
            return t, w, float(cap)
    return None


def _stress(hh, positions, total_broker, total_your) -> dict[str, Any]:
    years = []
    for y in STRESS_YEARS:
        cov_y = sum(p.your_value for p in positions if p.returns.get(y) is not None)
        cov_b = sum(p.value for p in positions if p.returns.get(y) is not None)
        your = (sum(p.your_value * p.returns[y] for p in positions if p.returns.get(y) is not None)
                / cov_y) if cov_y else None
        broker = (sum(p.value * p.returns[y] for p in positions if p.returns.get(y) is not None)
                  / cov_b) if cov_b else None
        coverage = cov_y / total_your
        judged = coverage >= MIN_COVERAGE and your is not None
        # no verdict without a limit for all accounts together ("none")
        limited = hh.settings.limit < NO_LIMIT
        years.append({"year": y, "your_money": your, "broker": broker, "coverage": coverage,
                      "judged": judged,
                      "within": (your >= -hh.settings.limit) if judged and limited else None})
    by_account = []
    for a in hh.accounts:
        ps = [p for p in positions if p.account is a]
        by_account.append({"account": a.name, "type": a.type, **{
            str(y): sum(p.your_value * p.returns[y] for p in ps if p.returns.get(y) is not None)
            / total_your for y in STRESS_YEARS}})
    seen, holding_rows = set(), []
    for p in positions:
        if p.symbol in seen:
            continue
        seen.add(p.symbol)
        holding_rows.append({"symbol": p.symbol, **{
            str(y): {"return": p.returns.get(y), "source": p.sources.get(y, "")}
            for y in STRESS_YEARS}})
    judged = [x for x in years if x["judged"]]
    worst = min(judged, key=lambda x: x["your_money"]) if judged else None
    return {"limit": hh.settings.limit, "years": years, "by_account": by_account,
            "holdings": holding_rows,
            "worst_year": worst["year"] if worst else None,
            "worst": worst["your_money"] if worst else None,
            "breaches": [x["year"] for x in judged if x["within"] is False]}


def _tax(positions, s) -> dict[str, Any]:
    rows, total, interest_value, interest_tax, value = [], 0.0, 0.0, 0.0, 0.0
    for p in positions:
        if not p.account.taxable:
            continue
        t = T.yearly_tax(p.rec, p.value, s)
        rows.append({"account": p.account.name, "symbol": p.symbol, "value": p.value,
                     "yield": p.rec.yield_, "yield_source": p.rec.yield_source,
                     "income": p.rec.income_label, "rate": T.income_rate(p.rec, s),
                     "cap_gain_payout": p.rec.cap_gain_payout, **t})
        total += t["total"]
        value += p.value
        if p.rec.split.keys() <= {"bonds", "cash"}:
            interest_value += p.value
            interest_tax += t["total"]
    return {"rows": rows, "total": total, "taxable_value": value,
            "interest_value_share": interest_value / value if value else None,
            "interest_tax_share": interest_tax / total if total else None}


def _after_tax(positions, s) -> list[dict[str, Any]]:
    out, seen = [], set()
    for p in positions:
        if p.symbol in seen:
            continue
        seen.add(p.symbol)
        a = T.after_tax(p.rec, s)
        accounts = sorted({q.account.type for q in positions if q.symbol == p.symbol})
        past = None
        if p.past is not None:      # the same columns, from its own past growth
            r = p.past["rate"]
            past = {**p.past, "taxable_after_tax": r - a["drag"],
                    "taxable_real": r - a["drag"] - s.inflation, "tax_free_real": r - s.inflation}
        out.append({"symbol": p.symbol, "yield": p.rec.yield_, "income": p.rec.income_label,
                    "held_in": accounts, **a, "past": past})
    return out


def fund_yields(recs) -> list[dict[str, Any]]:
    """Each cash and bond fund: what it earns a year and how, with what it paid over
    the past year (Yahoo's figure) beside it."""
    out, seen = [], set()
    for r in recs:
        if (r.symbol in seen or r.kind in ("cash", "unknown") or not r.split
                or not r.split.keys() <= {"bonds", "cash"}):
            continue
        seen.add(r.symbol)
        out.append({"symbol": r.symbol, "name": r.name, "category": r.category,
                    "yield": r.yield_, "source": r.yield_source, "basis": r.yield_basis,
                    "yahoo": r.yield_yahoo})
    return sorted(out, key=lambda x: x["symbol"])


def today_rates(market) -> dict[str, Any]:
    """The Treasury yields the funds were valued at, or why there are none."""
    rt = C.market_rates(market)
    if rt is None:
        return {"used": False, "note": getattr(market, "rates_note", None)}
    return {"used": True, "as_of": rt.as_of, "bill": rt.nominal_at(0.25),
            "ten_year": rt.nominal_at(10.0), "corporate_spread": rt.corporate_spread,
            "corporate_spreads": [list(x) for x in rt.corporate_spreads],
            "spread_as_of": rt.spread_as_of}


def _stand_in_rows(positions) -> list[dict[str, Any]]:
    out, seen = [], set()
    for p in positions:
        if p.stand_in is None or p.symbol in seen:
            continue
        seen.add(p.symbol)
        years = [y for y in STRESS_YEARS if p.sources.get(y) and p.sources[y] != p.symbol]
        out.append({"symbol": p.symbol, "stand_in": "+".join(
            f"{f:.0%} {t}" if len(p.stand_in.tickers) > 1 else t
            for t, f in p.stand_in.tickers.items()),
            "tickers": p.stand_in.tickers, "source": p.stand_in.source,
            "basis": p.stand_in.basis, "years": years, "always": p.stand_in.always})
    return out


def _warnings(hh, positions, result, today) -> list[str]:
    out: list[str] = []
    s = hh.settings
    for c in result["companies"]["rows"]:
        if c["over_warning"]:
            out.append(f"{c['company']} is {c['share']:.1%} of your money, counting its shares "
                       f"inside your funds. That is more than the "
                       f"{round(s.company_warning * 100, 4):g}% at which this report warns you "
                       f"(your setting \"warn_if_one_company_is_over\").")
    for y in result["stress"]["years"]:
        if not y["judged"]:
            out.append(f"Price data covers only {y['coverage']:.0%} of your money in "
                       f"{y['year']}, so that year's return is worked out from that part alone, "
                       f"and the year isn't checked against a loss limit.")
    for p in positions:
        if p.account.taxable and not p.holding.lots and p.rec.kind not in ("money_market", "cash"):
            out.append(f"{p.account.name} {p.symbol}: your household file lists no purchases "
                       f"for it, so its gain or loss is unknown, and so is whether a sale would "
                       f"be taxed as short-term.")
        lt = T.rates(s)["long_term"]
        for l in p.lots:
            if l["long_term"]:
                continue
            head = (f"{p.account.name} {p.symbol}: the {l['shares']:g} "
                    f"share{'' if l['shares'] == 1 else 's'} bought on {l['date']} become"
                    f"{'s' if l['shares'] == 1 else ''} long-term on {l['long_term_from']}.")
            if l["gain"] >= 0:
                out.append(f"{head} If you sell before then, the ${l['gain']:,.0f} gain is "
                           f"taxed at {l['rate']:.0%}; after that, at {lt:.0%}.")
            else:
                out.append(f"{head} If you sell before then, the ${-l['gain']:,.0f} loss "
                           f"counts as a short-term loss.")
    out += _wash_sale_warnings(hh, positions, today)
    used = [st["symbol"] for st in result["stand_ins"] if st["always"] or st["years"]]
    if used:
        names = used[0] if len(used) == 1 else ", ".join(used[:-1]) + " and " + used[-1]
        out.append(f"Other funds stand in for {names} in some or all of the past bad years "
                   f"(see \"Stand-ins\" under \"Assumptions\").")
    for st in result["stand_ins"]:
        if st["source"] == "sector fund":
            out.append(f"{st['symbol']} has no price data for {STRESS_YEARS[0]}, so "
                       f"{st['stand_in']}, a sector fund, stands in for it. A sector fund falls "
                       f"less than a single stock, so the loss shown for {STRESS_YEARS[0]} is "
                       f"probably too small.")
    return out


def _wash_sale_warnings(hh, positions, today) -> list[str]:
    """Light version for H1: the same ticker (or the same company) bought within
    30 days in any account, or bought automatically.  Share classes of one
    fund and funds on the same index are phase H3."""
    buys: dict[str, list[tuple[Account, str]]] = defaultdict(list)
    for a in hh.accounts:
        for h in a.holdings:
            for lot in h.lots:
                if 0 <= (today - lot.date).days <= WASH_DAYS:
                    buys[C.company_key(h.symbol)].append((a, f"bought in {a.name} on {lot.date}"))
        for b in a.recent_buys:
            if 0 <= (today - b["date"]).days <= WASH_DAYS:
                buys[C.company_key(b["symbol"])].append((a, f"bought in {a.name} on {b['date']}"))
        for c in a.contributions:
            buys[C.company_key(c["symbol"])].append(
                (a, f"bought with each contribution to {a.name} (${c['amount']:,.0f} a "
                    f"{c['every']})"))
        for t in a.reinvest_dividends:
            buys[C.company_key(t)].append((a, f"bought when {a.name} reinvests its dividends"))
    out = []
    for p in positions:
        losers = [l for l in p.lots if l["gain"] < 0]
        hits = buys.get(C.company_key(p.symbol), [])
        if not losers or not hits:
            continue
        loss = -sum(l["gain"] for l in losers)
        tax_free = any(a.type in TAX_FREE_TYPES for a, _ in hits)
        out.append(f"{p.account.name} {p.symbol}: some of its purchases are worth "
                   f"${loss:,.0f} less than they cost. If you sell them within 30 days of a "
                   f"purchase of {p.symbol}, you can't deduct that loss (a wash sale). "
                   f"Purchases of {p.symbol} that count: {'; '.join(t for _, t in hits)}."
                   + (" When the purchase is in an IRA or 401(k), the loss is lost for good."
                      if tax_free else ""))
    return out


# --------------------------------------------------------------------------
# what-if's checks on the household
# --------------------------------------------------------------------------
def whatif_inputs(positions: list[Position]) -> dict[str, Any]:
    """Your-money weights by ticker (the real book) and the same weights with
    every holding that lacks 2008 data replaced by its stand-in (``model_alloc``)."""
    alloc, model = defaultdict(float), defaultdict(float)
    resolutions, notes, qtypes = [], [], {}
    for p in positions:
        w = p.your_value
        if w <= 0:
            continue
        r = p.rec
        if r.kind == "cash":
            real = C.MONEY_MARKET_STAND_IN
            notes.append(f"Cash that isn't invested counts as {real}, a fund of Treasury bills.")
        elif r.meta_symbol and r.meta_symbol != p.symbol:
            real = r.meta_symbol
            notes.append(f"{p.symbol} has no public ticker, so it counts as {real}, the "
                         f"similar public fund you named.")
        elif r.meta_symbol:
            real = p.symbol
        else:
            notes.append(f"{p.symbol} is left out of the what-if checks, because this tool "
                         f"doesn't recognise it.")
            continue
        alloc[real] += w
        qtypes[real] = r.quote_type or ("ETF" if r.kind == "cash" else "UNKNOWN")
        si = p.stand_in
        if si is not None and (si.always or not p.own_covers):
            for t, f in si.tickers.items():
                model[t] += w * f
            rec = {"original": real, "proxy": "+".join(si.tickers), "source": si.source,
                   "basis": si.basis}
            if rec["proxy"] != real and rec not in resolutions:
                resolutions.append(rec)
        else:
            model[real] += w
    total = sum(alloc.values())
    return {"alloc": {t: v / total for t, v in sorted(alloc.items(), key=lambda kv: -kv[1])},
            "model_alloc": {t: v / total for t, v in sorted(model.items(), key=lambda kv: -kv[1])},
            "resolutions": resolutions, "notes": list(dict.fromkeys(notes)), "qtypes": qtypes}


def _whatif_module():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for p in (os.path.join(root, "whatif"), root):
        if p not in sys.path:
            sys.path.insert(0, p)
    import whatif
    if not hasattr(whatif, "evaluate"):          # imported as the bare directory
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "whatif_module", os.path.join(root, "whatif", "whatif.py"))
        whatif = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(whatif)
    return whatif


def run_whatif(positions: list[Position], s, total_your: float) -> dict[str, Any]:
    inp = whatif_inputs(positions)
    try:
        wi = _whatif_module()
        with contextlib.redirect_stdout(io.StringIO()):     # what-if prints progress
            ev = wi.evaluate(inp["alloc"], descriptions={}, target_max_loss=s.limit,
                             horizon_years=s.horizon_years, capital=total_your,
                             qtypes=inp["qtypes"], trailing_years=5, precomputed=None,
                             model_alloc=inp["model_alloc"])
        wi._inject_proxy_records(ev, {"resolutions": inp["resolutions"]})
        result = wi._schema_result(
            ev, baseline=None, notes=inp["notes"], target_max_loss=s.limit,
            horizon_years=s.horizon_years,
            methodology="Household check: every account's holdings as one set of weights "
                        "on your money (deterministic; no LLM).",
            rationale="Weights are your-money dollars; traditional accounts count after "
                      "the withdrawal tax.")
    except Exception as exc:                    # what-if is fail-soft; so is this
        return {"performed": False, **inp,
                "skipped_reason": f"what-if failed: {type(exc).__name__}: {exc}"}
    return {"performed": True, **inp, "result": result, "trailing": ev.get("trailing"),
            "concentration": ev.get("concentration")}
