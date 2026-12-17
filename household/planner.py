"""The household planner (phase H2): trades that keep the household within its
loss limits at the least tax.

It decides how many dollars of each holding every account holds after trading,
and how much of each taxable purchase to sell.

Rules it follows:
  * each account's total stays the same, because money can't move between
    accounts;
  * no account buys individual stocks.  An account with a menu buys only from
    the menu; a 401(k), 403(b) or 457 with no menu buys only the funds it
    already holds.  Any other account buys, for each kind of holding, the
    largest fund it holds in the same category as the fund list's core choice
    (SPYM, IDEV, IEMG, AGG, SGOV), or else the core choice itself, so an
    option-income fund such as JEPI doesn't stand in for an S&P 500 fund;
  * holdings listed under "holdings_to_keep" stay at or above the amount set;
  * the household's loss on your money in each of 2008, 2020 and 2022 stays
    within the limit for all accounts together, unless that is "none": each
    holding's own calendar-year return, with a stand-in for years it has no
    data (the same numbers as the check);
  * so does the loss of the taxable accounts (or the accounts the file lists
    for that limit), on their own money, within a limit of their own: the
    household's unless you set another or "none".
    Without it, the stocks go where they cost the least tax, the taxable
    accounts, while a 401(k) of cash meets the household's limit;
  * and so does the loss of the retirement accounts (every account that isn't
    taxable or under the taxable accounts' limit, unless the file lists
    others), on their own money, if you set them a limit.  With "none" for all
    accounts together, these two limits are all there is: each group of money
    takes the risk you chose for it, and neither changes when the other's
    limit does;
  * international stocks stay within 5 points of their share of your stocks
    today, or of the share you set.  Every stock fund is assumed to return the
    same, so without this rule three past years would pick the mix.  The rule
    gives way where meeting it costs more than 25 cents per dollar;
  * a sale must be worth at least $1,000 over the 10 years, after its own
    tax, or the holding stays as it is (cash included).  Staying within the
    loss limits and the company cap comes first.  Each holding sold costs
    $1,000 in the goal, so a sale that spares selling another holding can be
    worth less;
  * optionally, no company above a cap you set (counting the funds' top-10
    holdings) and no more tax now than a budget you set;
  * a holding sold at a loss is not bought in any account in the same plan
    (the wash-sale rule).  Funds in the same near-copy group of the fund list
    count as the same holding.

What it maximises: your money's expected growth over the next 10 years, after
the yearly tax on payouts in taxable accounts (ballpark returns), minus the tax
on sales, minus 0.1% of every dollar traded.  A net loss larger than the $3,000
that can reduce this year's income still counts in full here: the rest carries
forward and lowers the tax on later gains.  The report shows the tax due now
with the $3,000 limit applied.  No purchase is smaller than $1,000 (before
rounding down to whole shares); no sale is smaller than $1,000 or 1% of the
account, whichever is less, unless it sells a whole holding or purchase.

Every rule and the goal are sums of dollar amounts times fixed numbers, so this
is a linear program.  The wash-sale rule adds one yes/no choice for each
holding with a loss, and the $1,000 rule one for each holding that can be
sold, which makes it a mixed-integer program; scipy's HiGHS solver answers it
exactly in well under a second.

After solving, trades are rounded to whole shares (ETFs and stocks) or dollars
(mutual and money-market funds).  The planned household is then checked again,
and the accounts you may need soon on their own: with the same yearly losses,
and with what-if's daily data.  If a check breaks its limit, the planner aims
that limit lower by what was missed (0.1 point for rounding; for the daily
data, how far it went past the limit plus 0.1 point) and solves again, up to 4
times, never aiming below 0.1%.  If aiming a limit lower can't be met (a holding
you keep, say), that limit is held at the last aim that could be met, and the
other is still aimed lower.
"""
from __future__ import annotations

import datetime as _dt
import glob
import json
import math
import os
from collections import defaultdict
from dataclasses import dataclass, replace
from typing import Any

import numpy as np
import pandas as pd
from scipy.optimize import Bounds, LinearConstraint, milp

from . import check as K
from . import classify as C
from . import tax as T
from .schema import (NO_LIMIT, Account, Holding, Household, Lot, near_term_names,
                     retirement_names)

HORIZON_YEARS = 10          # the goal counts this many years of expected growth
TRADE_COST = 0.001          # per dollar bought or sold: spreads, and a reason not to churn
EXCESS_PENALTY = 100.0      # per unit of loss beyond the limit: met first when it can be
SCALE = 1000.0              # the solver works in thousands of dollars
ROUNDING_STEP = 0.001       # limit tightening when rounding breaks it; also the margin
                            # added when what-if's daily data breaks it by some amount
MAX_RETRIES = 4
AIM_FLOOR = 0.001           # the lowest a limit is aimed when a check fails: 0.1%
MIN_TRADE = 1000.0          # smallest trade: $1,000, or 1% of the account if that's less
MIN_TRADE_SHARE = 0.01
CONTRIBUTION_MIN_SHARE = 0.05   # a fund getting less of a contribution than this is merged
WASH_DAYS = 30
SPLIT_BAND = 0.05           # international stays within this of the share you set
SPLIT_PENALTY = 0.25        # per dollar outside the band: past this cost the rule gives way
# The tables of other loss limits (all accounts, retirement accounts, taxable
# accounts) take their rows from the settings limit_table, retirement_table and
# near_term_table (schema.Ladder; by default 5% to 20%, 5% to 30% and 1% to 5%).
# Your own limit and none are added; the taxable table also adds the household's.
MIN_SALE_VALUE = 1000.0     # a sale must add this much over the 10 years, after its tax
OTHER_STOCK_RETURNS = (0.10, 0.13)  # the tables of other limits also show the gain
                                    # at these mean yearly returns of stocks

CORE_FALLBACK = {"us_equity": "SPYM", "intl_equity": "IDEV", "em_equity": "IEMG",
                 "bonds": "AGG", "cash": "SGOV"}
# The kinds of holding the planner buys, and the asset classes that count as each.
BUCKET = {"us_equity": "us_equity", "intl_equity": "intl_equity", "em_equity": "em_equity",
          "us_bond_core": "bonds", "us_treasury_short": "bonds",
          "us_treasury_intermediate": "bonds", "cash": "cash"}
BUCKET_LABEL = {"us_equity": "US stocks", "intl_equity": "developed-market stocks",
                "em_equity": "emerging-market stocks", "bonds": "bonds", "cash": "T-bills"}
EVERY_PER_YEAR = {"month": 12, "year": 1, "quarter": 4, "week": 52, "paycheck": 26}


class PlanError(RuntimeError):
    """No plan.  ``infeasible`` is True when the solver proved that the hard rules
    can't all be met, rather than stopping for another reason (its time limit, say)."""

    def __init__(self, message: str, infeasible: bool = False):
        super().__init__(message)
        self.infeasible = infeasible


def core_funds() -> dict[str, str]:
    """The fund list's core choice for each kind of holding the planner buys."""
    out = dict(CORE_FALLBACK)
    files = sorted(glob.glob(os.path.join(C._REPO, "universe", "output", "universe_*.json")))
    if not files:
        return out
    try:
        with open(files[-1]) as f:
            u = json.load(f)
    except (OSError, ValueError):
        return out
    for r in u.get("exposures") or []:
        ac = r.get("asset_class")
        if r.get("list_level") == "core" and ac in ("us_equity", "intl_equity", "em_equity",
                                                    "us_bond_core", "cash"):
            out[BUCKET[ac]] = r["representative"]
    return out


def core_recognitions(market, s) -> tuple[dict[str, str], dict[str, C.Recognition]]:
    """The core choice for each kind of holding, and what it is (its category)."""
    core = core_funds()
    return core, {b: C.recognise(Holding(symbol=sym), market,
                                 international_qualified=s.international_qualified,
                                 inflation=s.inflation)
                  for b, sym in core.items()}


def _bucket_of(r: C.Recognition) -> str | None:
    """The kind of holding the planner buys that this fund counts as."""
    if r.kind == "money_market":
        return "cash"
    return BUCKET.get(r.asset_class or "")


def _same_kind(r: C.Recognition, bucket: str | None,
               core_recs: dict[str, C.Recognition]) -> bool:
    """A held fund takes the place of the core choice only if it is in the same
    Morningstar category (any money-market fund counts as cash)."""
    if bucket is None:
        return False
    if bucket == "cash" and r.kind == "money_market":
        return True
    core = core_recs.get(bucket)
    if core is None or not core.recognised or not core.category:
        return True                     # the core fund is unknown: any fund of the kind
    return r.category == core.category


def today_international_share(assets) -> float | None:
    """International stocks' share of your stocks today, counted on your money;
    None if the household holds no stocks."""
    us = sum(a.factor * a.value * a.rec.split.get("us_stocks", 0.0) for a in assets)
    intl = sum(a.factor * a.value * a.rec.split.get("intl_stocks", 0.0) for a in assets)
    return intl / (us + intl) if us + intl > 0 else None


def split_target(s, assets) -> float:
    """The international share the plan keeps: yours if you set one, else today's
    (0 if the household holds no stocks)."""
    if s.international_share is not None:
        return s.international_share
    return today_international_share(assets) or 0.0


def limit_text(v: float) -> str:
    """0.15 -> '15%', 0.125 -> '12.5%'."""
    return f"{round(v * 100, 4):g}%"


def names_text(names: list[str]) -> str:
    """'Brokerage', 'Brokerage and Joint', 'A, B and C'."""
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def near_term(hh: Household) -> dict[str, Any] | None:
    """The accounts under the taxable accounts limit (every taxable account unless
    the file lists others) and their own loss limit: the file's, else the household's;
    NO_LIMIT when you chose none.  None when there are no such accounts, or when
    they are the whole household and their limit is no stricter than its."""
    s = hh.settings
    names = near_term_names(s, hh.accounts)
    if not names:
        return None
    limit = s.limit if s.near_term_limit is None else s.near_term_limit
    if len(names) == len(hh.accounts) and limit >= s.limit:
        return None
    return {"accounts": names, "label": names_text(names), "limit": limit,
            "set": s.near_term_limit is not None, "listed": s.near_term_accounts is not None}


def retirement(hh: Household) -> dict[str, Any] | None:
    """The accounts under the retirement accounts' limit (every account that isn't
    taxable or under the taxable accounts' limit, unless the file lists others) and
    that limit.  None when the file sets them no limit ("none", or the line left
    out), when there are no such accounts, or when they are the whole household and
    their limit is no stricter than the household's."""
    s = hh.settings
    limit = s.retirement_limit
    if limit is None or limit >= NO_LIMIT:
        return None
    names = retirement_names(s, hh.accounts)
    if not names or (len(names) == len(hh.accounts) and limit >= s.limit):
        return None
    return {"accounts": names, "label": names_text(names), "limit": limit, "set": True,
            "listed": s.retirement_accounts is not None}


def _menu(acct: Account) -> list[str] | None:
    """The funds an account may buy: its menu; for a 401(k), 403(b) or 457 without
    one, the funds it already holds; None for an account that can buy any fund."""
    if acct.menu:
        return acct.menu
    if acct.employer_plan:
        return [h.symbol for h in acct.holdings]
    return None


# --------------------------------------------------------------------------
# what can be traded
# --------------------------------------------------------------------------
@dataclass
class Asset:
    """One holding, or one fund the planner may buy, in one account."""
    pos: K.Position
    held: bool = True
    can_buy: bool = False
    can_sell: bool = False
    note: str | None = None             # why it is left as it is
    group: str = ""                     # same holding for the wash-sale rule
    whole_shares: bool = False

    @property
    def account(self) -> Account:
        return self.pos.account

    @property
    def symbol(self) -> str:
        return self.pos.symbol

    @property
    def rec(self) -> C.Recognition:
        return self.pos.rec

    @property
    def value(self) -> float:
        return self.pos.value

    @property
    def factor(self) -> float:
        return self.pos.factor

    @property
    def sells_by_purchase(self) -> bool:
        return self.account.taxable and bool(self.pos.lots)

    @property
    def bucket(self) -> str | None:
        return _bucket_of(self.rec)


def same_holding_groups(chains: dict[str, tuple[str, ...]]) -> dict[str, str]:
    """Ticker -> group name for funds in one near-copy group of the fund list."""
    gid: dict[str, str] = {}
    for sym, chain in chains.items():
        members = set(chain) | {sym}
        name = next((gid[m] for m in members if m in gid), min(members))
        for m in members:
            gid.setdefault(m, name)
    return gid


def _group(sym: str, rec: C.Recognition, gids: dict[str, str]) -> str:
    if rec.kind == "stock":
        return "company " + C.company_key(sym)
    key = rec.meta_symbol or sym
    return "group " + gids.get(key, key)


def _full_history(p: K.Position) -> bool:
    return all(p.returns.get(y) is not None for y in K.STRESS_YEARS)


def _candidate_positions(hh: Household, positions: list[K.Position], market, today,
                         chains, core: dict[str, str],
                         core_recs: dict[str, C.Recognition]) -> list[K.Position]:
    """Funds an account may buy that it doesn't hold: menu funds, or the core fund
    for each kind of holding the account holds no fund of the same category for."""
    s = hh.settings
    held_price = {p.symbol: p.price for p in positions if p.price}
    wanted: list[tuple[Account, str]] = []
    for a in hh.accounts:
        held = {p.symbol: p for p in positions if p.account is a}
        menu = _menu(a)
        if menu is not None:
            wanted += [(a, m) for m in menu if m not in held]
            continue
        have = set()
        for p in held.values():
            b = _bucket_of(p.rec)
            if (p.rec.recognised and p.rec.kind not in ("stock", "cash", "unknown")
                    and _full_history(p) and _same_kind(p.rec, b, core_recs)):
                have.add(b)
        wanted += [(a, core[b]) for b in core if b not in have and core[b] not in held]
    recs: dict[str, C.Recognition] = {core[b]: r for b, r in core_recs.items()}
    out: list[K.Position] = []
    for a, sym in wanted:
        if sym not in recs:
            recs[sym] = C.recognise(Holding(symbol=sym), market,
                                    international_qualified=s.international_qualified,
                                    inflation=s.inflation)
        r = recs[sym]
        if not r.recognised or r.kind in ("unknown", "stock", "cash"):
            continue
        out.append(K.Position(account=a, holding=Holding(symbol=sym, shares=0.0), rec=r))
    own = sorted({p.symbol for p in out if p.rec.meta_symbol == p.symbol
                  and p.rec.kind != "money_market"})
    px = market.prices(own) if own else pd.DataFrame()
    for p in out:
        if p.rec.kind == "money_market":
            p.price = 1.0
        elif p.symbol in held_price:
            p.price = held_price[p.symbol]
        elif p.symbol in px.columns and px[p.symbol].notna().any():
            p.price = float(px[p.symbol].dropna().iloc[-1])
        p.factor = 1.0 - s.withdrawal_tax if p.account.type == "traditional" else 1.0
    K._history(out, market, px, chains, [])
    return [p for p in out if _full_history(p) and (p.price or p.rec.kind == "mutual_fund")]


def build_assets(hh: Household, positions: list[K.Position], cands: list[K.Position],
                 gids: dict[str, str], core_recs: dict[str, C.Recognition]) -> list[Asset]:
    assets: list[Asset] = []
    for p in positions:
        a = Asset(pos=p, group=_group(p.symbol, p.rec, gids))
        r, acct = p.rec, p.account
        a.whole_shares = r.kind in ("etf", "stock") and bool(p.price)
        if not r.recognised or r.kind == "unknown":
            a.note = "The planner doesn't recognise this holding, so it leaves it as it is."
        elif not _full_history(p):
            missing = names_text([str(y) for y in K.STRESS_YEARS if p.returns.get(y) is None])
            a.note = f"It has no price data for {missing}, so the planner leaves it as it is."
        else:
            a.can_sell = p.value > 0
            if (acct.taxable and not p.lots and r.kind not in ("money_market", "cash")
                    and p.value > 0):
                a.can_sell = False
                a.note = ("Your household file lists no purchases for it, so the tax on "
                          "selling it is unknown, and the planner doesn't sell it.")
            if r.kind not in ("stock", "cash"):
                menu = _menu(acct)
                a.can_buy = p.symbol in menu if menu is not None else a.bucket is not None
        assets.append(a)
    # without a menu, an account buys one fund for each kind of holding: the largest
    # it holds in the core choice's category; if it holds none, the core choice (a
    # candidate below), and the funds it holds of that kind are only sold or kept
    by_bucket: dict[tuple[int, str], list[Asset]] = defaultdict(list)
    for a in assets:
        if a.can_buy and _menu(a.account) is None:
            by_bucket[(id(a.account), a.bucket)].append(a)
    for (_, b), group in by_bucket.items():
        same = [x for x in group if _same_kind(x.rec, b, core_recs)]
        best = max(same, key=lambda x: x.value) if same else None
        for a in group:
            a.can_buy = a is best
    for p in cands:
        a = Asset(pos=p, held=False, can_buy=True, group=_group(p.symbol, p.rec, gids))
        a.whole_shares = p.rec.kind == "etf" and bool(p.price)
        assets.append(a)
    return assets


def _growth(a: Asset, s) -> float:
    """Expected yearly return in this account, after the yearly tax on payouts."""
    if a.account.taxable:
        return T.after_tax(a.rec, s)["taxable_after_tax"]
    return T.expected_return(a.rec, s)


def company_weights(assets: list[Asset], market) -> dict[str, dict[int, float]]:
    """Company -> {asset index: its weight in that holding}, as the check counts it."""
    out: dict[str, dict[int, float]] = defaultdict(dict)
    stocks = {}
    for i, a in enumerate(assets):
        if a.rec.kind == "stock":
            k = C.company_key(a.symbol)
            out[k][i] = 1.0
            stocks[k] = a.rec
    ref_caps: dict[str, Any] = {}
    for i, a in enumerate(assets):
        r = a.rec
        if r.kind not in ("etf", "mutual_fund") or r.stock_share <= 0:
            continue
        th: dict[str, float] = defaultdict(float)
        for t, w in (r.top_holdings or {}).items():
            th[C.company_key(t)] += w
        for k, w in th.items():
            out[k][i] = out[k].get(i, 0.0) + w
        if not th or not C.broad_index_fund(r):
            continue
        for k, sr in stocks.items():
            if k in th or not sr.market_cap:
                continue
            if C.is_nasdaq100_fund(r) and sr.exchange not in C.NASDAQ_EXCHANGES:
                continue
            key = r.meta_symbol or r.symbol
            if key not in ref_caps:
                ref_caps[key] = K._reference_cap(th, market)
            ref = ref_caps[key]
            if ref:
                _, ref_w, ref_cap = ref
                out[k][i] = out[k].get(i, 0.0) + min(ref_w, ref_w * sr.market_cap / ref_cap)
    return out


# --------------------------------------------------------------------------
# the linear program
# --------------------------------------------------------------------------
class _LP:
    def __init__(self) -> None:
        self.lb: list[float] = []
        self.ub: list[float] = []
        self.cost: list[float] = []
        self.integer: list[int] = []
        self.rows: list[dict[int, float]] = []
        self.row_lb: list[float] = []
        self.row_ub: list[float] = []

    def var(self, lb: float = 0.0, ub: float = math.inf, cost: float = 0.0,
            integer: bool = False, either_zero_or_at_least: float | None = None) -> int:
        """``either_zero_or_at_least``: the variable is 0, or between that and ``ub``;
        0 or ``ub`` itself when that is ``ub`` or more (a lot or holding worth less
        than the smallest sale is sold whole or not at all)."""
        kind = 1 if integer else 0
        if either_zero_or_at_least is not None and 0 < either_zero_or_at_least:
            if either_zero_or_at_least < ub:
                lb, kind = either_zero_or_at_least, 2      # HiGHS semi-continuous
            elif 0 < ub < math.inf:
                lb, kind = ub, 2                           # 0 or ub
        self.lb.append(lb)
        self.ub.append(ub)
        self.cost.append(cost)
        self.integer.append(kind)
        return len(self.lb) - 1

    def row(self, coefs: dict[int, float], lb: float = -math.inf, ub: float = math.inf) -> None:
        self.rows.append(coefs)
        self.row_lb.append(lb)
        self.row_ub.append(ub)

    def solve(self) -> np.ndarray:
        n = len(self.lb)
        A = np.zeros((len(self.rows), n))
        for i, r in enumerate(self.rows):
            for j, v in r.items():
                A[i, j] += v
        res = milp(c=np.array(self.cost), integrality=np.array(self.integer),
                   bounds=Bounds(np.array(self.lb), np.array(self.ub)),
                   constraints=LinearConstraint(A, np.array(self.row_lb), np.array(self.row_ub)),
                   options={"disp": False, "time_limit": 60.0, "mip_rel_gap": 1e-7})
        if res.x is None:
            raise PlanError(f"the solver found no plan ({res.message})",
                            infeasible=res.status == 2)
        return res.x


def _group_rows(lp: _LP, assets: list[Asset], x: dict[int, int],
                group: tuple[frozenset[str], float] | None) -> dict[int, int]:
    """Some accounts together within a loss limit of their own in each stress year,
    on their own money: the household's rows on their money only.  Returns each
    year's excess variable (none without a group or a limit)."""
    excess: dict[int, int] = {}
    if group is None or group[1] >= NO_LIMIT:
        return excess
    names, g_limit = group
    mine = [j for j, a in enumerate(assets) if a.account.name in names]
    g_total = sum(assets[j].factor * assets[j].value for j in mine)
    for y in K.STRESS_YEARS:
        cov = [j for j in mine if assets[j].pos.returns.get(y) is not None]
        g_cov = sum(assets[j].factor * assets[j].value for j in cov)
        if g_cov < K.MIN_COVERAGE * g_total or g_cov <= 0:
            continue
        excess[y] = lp.var(cost=EXCESS_PENALTY * g_cov / SCALE)
        row = {x[j]: assets[j].factor * assets[j].pos.returns[y] for j in cov}
        row[excess[y]] = g_cov / SCALE
        lp.row(row, lb=-g_limit * g_cov / SCALE)
    return excess


def solve(hh: Household, assets: list[Asset], *, limit: float, tax_budget: float | None,
          company_cap: float | None, weights: dict[str, dict[int, float]] | None,
          settings=None, hold: dict[tuple[str, str], float] | None = None,
          near: tuple[frozenset[str], float] | None = None,
          retire: tuple[frozenset[str], float] | None = None) -> dict[str, Any]:
    """Solve once; return each asset's dollars after trading and the trades (exact).
    ``limit``: all accounts together (NO_LIMIT: none).  ``hold``: extra (account,
    symbol) -> at least, as if listed under "keep".  ``near`` and ``retire``:
    (account names, limit): those accounts together also stay within their own
    loss limit in each stress year (the taxable accounts, the retirement
    accounts)."""
    s = settings or hh.settings
    lp = _LP()
    S = SCALE
    your_total = sum(a.factor * a.value for a in assets)
    acct_total = defaultdict(float)
    for a in assets:
        acct_total[id(a.account)] += a.value
    keep = {(k["account"], k["symbol"]): k["at_least"] for k in hh.keep}
    for k, v in (hold or {}).items():
        keep[k] = max(keep.get(k, 0.0), v)
    x, buy, sell, frac = {}, {}, {}, {}
    for j, a in enumerate(assets):
        lo = keep.get((a.account.name, a.symbol), 0.0)
        lo = min(lo, acct_total[id(a.account)]) if a.can_buy else min(lo, a.value)
        x[j] = lp.var(lb=lo / S, cost=-a.factor * _growth(a, s) * HORIZON_YEARS)
        coefs = {x[j]: 1.0}
        least = min(MIN_TRADE, MIN_TRADE_SHARE * acct_total[id(a.account)])
        if a.can_buy:
            buy[j] = lp.var(ub=acct_total[id(a.account)] / S, cost=TRADE_COST,
                            either_zero_or_at_least=min(MIN_TRADE,
                                                        acct_total[id(a.account)]) / S)
            coefs[buy[j]] = -1.0
        if a.can_sell and a.sells_by_purchase:
            for k, l in enumerate(a.pos.lots):
                frac[(j, k)] = lp.var(ub=1.0, cost=TRADE_COST * l["value"] / S,
                                      either_zero_or_at_least=min(1.0, least / l["value"])
                                      if l["value"] > 0 else None)
                coefs[frac[(j, k)]] = l["value"] / S
        elif a.can_sell:
            sell[j] = lp.var(ub=a.value / S, cost=TRADE_COST,
                             either_zero_or_at_least=min(a.value, least) / S)
            coefs[sell[j]] = 1.0
        lp.row(coefs, a.value / S, a.value / S)
        # selling any of a holding costs MIN_SALE_VALUE in the goal (one yes/no per
        # holding), so a sale has to be worth that much after its tax
        if a.can_sell and a.value > 0:
            sold_any = lp.var(ub=1.0, integer=True, cost=MIN_SALE_VALUE / S)
            if a.sells_by_purchase:
                for k in range(len(a.pos.lots)):
                    lp.row({frac[(j, k)]: 1.0, sold_any: -1.0}, ub=0.0)
            else:
                lp.row({sell[j]: 1.0, sold_any: -a.value / S}, ub=0.0)
    for acct in hh.accounts:
        js = [j for j, a in enumerate(assets) if a.account is acct]
        if js:
            lp.row({x[j]: 1.0 for j in js}, acct_total[id(acct)] / S, acct_total[id(acct)] / S)

    # tax on the sales, losses counted in full (what this year's $3,000 limit
    # doesn't use carries forward); a budget caps it (the same as capping the tax due
    # now, since that is this amount or the $3,000 offset, whichever is more)
    t = lp.var(lb=-math.inf, ub=math.inf if tax_budget is None else tax_budget / S, cost=1.0)
    tax_row = {t: 1.0}
    for (j, k), v in frac.items():
        l = assets[j].pos.lots[k]
        tax_row[v] = -l["rate"] * l["gain"] / S
    lp.row(tax_row, lb=0.0, ub=0.0)

    excess, covered_total = {}, {}
    for y in K.STRESS_YEARS:
        cov = [j for j, a in enumerate(assets) if a.pos.returns.get(y) is not None]
        y_cov = sum(assets[j].factor * assets[j].value for j in cov)
        covered_total[y] = y_cov
        if y_cov < K.MIN_COVERAGE * your_total or y_cov <= 0:
            continue
        excess[y] = lp.var(cost=EXCESS_PENALTY * y_cov / S)
        row = {x[j]: assets[j].factor * assets[j].pos.returns[y] for j in cov}
        row[excess[y]] = y_cov / S
        lp.row(row, lb=-limit * y_cov / S)

    # the near-term accounts and the retirement accounts, each group on its own
    near_excess = _group_rows(lp, assets, x, near)
    retire_excess = _group_rows(lp, assets, x, retire)

    loss_groups = {assets[j].group for (j, k) in frac if assets[j].pos.lots[k]["gain"] < 0}
    for g in sorted(loss_groups):
        buys = [j for j in buy if assets[j].group == g]
        if not buys:
            continue
        z = lp.var(ub=1.0, integer=True)
        for (j, k), v in frac.items():
            if assets[j].group == g and assets[j].pos.lots[k]["gain"] < 0:
                lp.row({v: 1.0, z: -1.0}, ub=0.0)
        for j in buys:
            u = acct_total[id(assets[j].account)] / S
            lp.row({buy[j]: 1.0, z: u}, ub=u)

    # international stocks within SPLIT_BAND of their share today (or the share you
    # set), counted on your money; dollars outside the band cost SPLIT_PENALTY each,
    # so the rule gives way only where meeting it would cost more than that
    split_off = []
    share = split_target(s, assets)
    us = [a.factor * a.rec.split.get("us_stocks", 0.0) for a in assets]
    intl = [a.factor * a.rec.split.get("intl_stocks", 0.0) for a in assets]
    js = [j for j in range(len(assets)) if us[j] or intl[j]]
    if js:
        lo = max(0.0, share - SPLIT_BAND)
        hi = min(1.0, share + SPLIT_BAND)
        short, over = lp.var(cost=SPLIT_PENALTY), lp.var(cost=SPLIT_PENALTY)
        row = {x[j]: intl[j] - lo * (us[j] + intl[j]) for j in js}
        row[short] = 1.0
        lp.row(row, lb=0.0)
        row = {x[j]: intl[j] - hi * (us[j] + intl[j]) for j in js}
        row[over] = -1.0
        lp.row(row, ub=0.0)
        split_off = [short, over]

    if company_cap is not None and weights:
        for comp, ws in weights.items():
            lp.row({x[j]: assets[j].factor * w for j, w in ws.items()},
                   ub=company_cap * your_total / S)

    sol = [float(v) for v in lp.solve()]
    after = {j: max(0.0, sol[x[j]] * S) for j in x}
    sold_lots = {(j, k): min(1.0, max(0.0, sol[v])) for (j, k), v in frac.items()}
    floor = -T.LOSS_OFFSET * T.rates(s)["ordinary"]
    return {
        "after": after,
        "buy": {j: sol[v] * S for j, v in buy.items()},
        "sell": {j: sol[v] * S for j, v in sell.items()},
        "lots": sold_lots,
        "tax_on_sales": sol[t] * S,
        "tax_now": max(sol[t] * S, floor),
        "excess": {y: sol[v] for y, v in excess.items()},
        "near_excess": {y: sol[v] for y, v in near_excess.items()},
        "retire_excess": {y: sol[v] for y, v in retire_excess.items()},
        "split_off": sum(sol[v] for v in split_off) * S,
        "covered_total": covered_total,
        "your_total": your_total,
    }


def losses(assets: list[Asset], after: dict[int, float], covered_total: dict[int, float]
           ) -> dict[int, float | None]:
    """Each stress year's loss on your money for these dollar amounts."""
    out: dict[int, float | None] = {}
    for y in K.STRESS_YEARS:
        cov = [j for j, a in enumerate(assets) if a.pos.returns.get(y) is not None]
        tot = sum(assets[j].factor * after[j] for j in cov)
        out[y] = (sum(assets[j].factor * after[j] * assets[j].pos.returns[y] for j in cov) / tot
                  if tot > 0 else None)
    return out


def summary_numbers(assets: list[Asset], after: dict[int, float], s) -> dict[str, float]:
    """Stocks' share of your money, the yearly tax on payouts, and the expected
    yearly gain on your money (ballpark returns, after that tax)."""
    your = sum(a.factor * after[j] for j, a in enumerate(assets))
    stocks = sum(a.factor * after[j] * a.rec.stock_share for j, a in enumerate(assets))
    yearly = sum(T.yearly_tax(a.rec, after[j], s)["total"]
                 for j, a in enumerate(assets) if a.account.taxable)
    gain = sum(a.factor * after[j] * _growth(a, s) for j, a in enumerate(assets))
    us = sum(a.factor * after[j] * a.rec.split.get("us_stocks", 0.0)
             for j, a in enumerate(assets))
    intl = sum(a.factor * after[j] * a.rec.split.get("intl_stocks", 0.0)
               for j, a in enumerate(assets))
    return {"stocks_share": stocks / your if your else 0.0, "yearly_tax": yearly,
            "expected_gain": gain, "your_money": your,
            "intl_share": intl / (us + intl) if us + intl > 0 else None}


def group_numbers(assets: list[Asset], after: dict[int, float], names) -> dict[str, Any]:
    """Some accounts on their own: their money, stocks' share of it, and each stress
    year's loss on it (None for a year with too little data)."""
    js = [j for j, a in enumerate(assets) if a.account.name in names]
    your = sum(assets[j].factor * after[j] for j in js)
    stocks = sum(assets[j].factor * after[j] * assets[j].rec.stock_share for j in js)
    years: dict[int, float | None] = {}
    for y in K.STRESS_YEARS:
        cov = [j for j in js if assets[j].pos.returns.get(y) is not None]
        tot = sum(assets[j].factor * after[j] for j in cov)
        years[y] = (sum(assets[j].factor * after[j] * assets[j].pos.returns[y] for j in cov)
                    / tot if tot > 0 and tot >= K.MIN_COVERAGE * your else None)
    judged = {y: v for y, v in years.items() if v is not None}
    worst = min(judged, key=judged.get) if judged else None
    return {"your_money": your, "stocks_share": stocks / your if your else 0.0,
            "years": years, "worst_year": worst, "worst": judged.get(worst)}


# --------------------------------------------------------------------------
# rounding and the trade list
# --------------------------------------------------------------------------
def _round_down_shares(dollars: float, price: float) -> float:
    return math.floor(dollars / price + 1e-9)


def trades_from(assets: list[Asset], sol: dict[str, Any]) -> tuple[list[dict], dict[str, float]]:
    """Rounded trades, and any cash left in an account by rounding to whole shares."""
    trades: list[dict] = []
    sold_value: dict[int, float] = defaultdict(float)
    for j, a in enumerate(assets):
        p = a.pos
        if a.sells_by_purchase:
            for k, l in enumerate(p.lots):
                f = sol["lots"].get((j, k), 0.0)
                if f <= 1e-9:
                    continue
                sh = l["shares"] if f > 0.999 else f * l["shares"]
                if f <= 0.999:
                    # part of a purchase with a gain is rounded down, so rounding never
                    # adds tax beyond a budget; part of one with a loss to the nearest
                    unit = 1.0 if a.whole_shares else 1000.0
                    n = sh * unit
                    sh = (math.floor(n + 1e-6) if l["gain"] > 0 else round(n)) / unit
                dollars = sh * p.price
                if sh <= 0 or dollars < 1.0:
                    continue
                part = sh / l["shares"]
                gain = l["gain"] * part
                trades.append({"account": a.account.name, "type": a.account.type,
                               "action": "sell", "symbol": a.symbol, "asset": j, "lot": k,
                               "date": l["date"], "shares": sh, "dollars": dollars,
                               "cost": l["cost"] * part, "gain": gain,
                               "long_term": l["long_term"], "rate": l["rate"],
                               "tax": gain * l["rate"]})
                sold_value[j] += dollars
        elif sol["sell"].get(j, 0.0) >= 1.0:
            d = sol["sell"][j]
            if a.whole_shares:
                sh = (p.holding.shares if d >= a.value - p.price / 2
                      else float(round(d / p.price)))
                d = sh * p.price
            else:
                d = a.value if d >= a.value - 0.5 else float(round(d))
                sh = d / p.price if p.price else None
            if d < 1.0:
                continue
            taxable = a.account.taxable
            trades.append({"account": a.account.name, "type": a.account.type, "action": "sell",
                           "symbol": a.symbol, "asset": j, "lot": None, "date": None,
                           "shares": sh, "dollars": d, "gain": 0.0 if taxable else None,
                           "tax": 0.0 if taxable else None})
            sold_value[j] += d
    # buys: each account spends what it sold, ETFs rounded down to whole shares
    cash_left: dict[str, float] = {}
    for acct in {id(a.account): a.account for a in assets}.values():
        js = [j for j, a in enumerate(assets) if a.account is acct]
        cash = sum(sold_value.get(j, 0.0) for j in js)
        wants = {j: sol["buy"].get(j, 0.0) for j in js if sol["buy"].get(j, 0.0) >= 1.0}
        total_want = sum(wants.values())
        scale = min(1.0, cash / total_want) if total_want > 0 else 0.0
        bought: dict[int, float] = {}
        for j, want in wants.items():
            a = assets[j]
            d = want * scale
            bought[j] = (_round_down_shares(d, a.pos.price) * a.pos.price if a.whole_shares
                         else float(math.floor(d)))
        left = cash - sum(bought.values())
        dollar_funds = [j for j in bought if not assets[j].whole_shares]
        if dollar_funds:
            j = max(dollar_funds, key=lambda jj: bought[jj])
            bought[j] = max(0.0, bought[j] + left)
            left = 0.0
        if left >= 0.005:
            cash_left[acct.name] = left
        for j, d in bought.items():
            if d < 1.0:
                continue
            a = assets[j]
            trades.append({"account": acct.name, "type": acct.type, "action": "buy",
                           "symbol": a.symbol, "asset": j, "lot": None, "date": None,
                           "shares": d / a.pos.price if a.pos.price else None, "dollars": d,
                           "gain": None, "tax": None})
    return trades, cash_left


def after_household(hh: Household, assets: list[Asset], trades: list[dict],
                    cash_left: dict[str, float], today: _dt.date) -> Household:
    """The household as it would be after the trades, for the check to measure."""
    lot_sold: dict[tuple[int, int], float] = defaultdict(float)
    sold: dict[int, float] = defaultdict(float)
    bought: dict[int, float] = defaultdict(float)
    for t in trades:
        if t["action"] == "sell" and t["lot"] is not None:
            lot_sold[(t["asset"], t["lot"])] += t["shares"]
        elif t["action"] == "sell":
            sold[t["asset"]] += t["dollars"]
        else:
            bought[t["asset"]] += t["dollars"]
    pinned = _pinned_prices(hh)
    accounts = []
    for acct in hh.accounts:
        holdings = []
        for j, a in enumerate(assets):
            if a.account is not acct:
                continue
            h, price = a.pos.holding, a.pos.price
            if a.held:
                nh = replace(h, lots=[replace(l) for l in h.lots])
            else:
                nh = Holding(symbol=h.symbol, shares=0.0, price=pinned.get(h.symbol))
            if nh.lots and any(k == j for k, _ in lot_sold):
                for k, l in enumerate(nh.lots):
                    sh = min(l.shares, lot_sold.get((j, k), 0.0))
                    if sh:
                        l.cost, l.shares = l.cost * (l.shares - sh) / l.shares, l.shares - sh
                nh.lots = [l for l in nh.lots if l.shares > 1e-9]
                nh.shares = sum(l.shares for l in nh.lots)
            change = bought.get(j, 0.0) - sold.get(j, 0.0)
            if change:
                if nh.value is not None:
                    nh.value = max(0.0, nh.value + change)
                if nh.shares is not None and price:
                    nh.shares = max(0.0, nh.shares + change / price)
                elif nh.value is None:
                    nh.value = max(0.0, change)
            if bought.get(j) and acct.taxable and price:
                nh.lots.append(Lot(date=today, shares=bought[j] / price, cost=bought[j]))
            amount = nh.value if nh.value is not None else (nh.shares or 0.0)
            if amount > 1e-6:
                holdings.append(nh)
        if cash_left.get(acct.name):
            cash = next((h for h in holdings if h.symbol == "CASH"), None)
            if cash is None:
                holdings.append(Holding(symbol="CASH", value=cash_left[acct.name]))
            else:
                cash.value = (cash.value or 0.0) + cash_left[acct.name]
        accounts.append(replace(acct, holdings=holdings))
    return replace(hh, accounts=accounts, warnings=[])


def _pinned_prices(hh: Household) -> dict[str, float]:
    return {h.symbol: h.price for a in hh.accounts for h in a.holdings if h.price}


# --------------------------------------------------------------------------
# reasons, new money and the wash-sale calendar
# --------------------------------------------------------------------------
def _kind(a: Asset) -> str:
    if a.rec.kind == "stock":
        return "stock"
    st = a.rec.stock_share
    if st >= 0.5:
        return "stocks"
    return "cash" if a.rec.split.keys() <= {"cash"} else "bonds"


def _tax_text(t: dict, taxfree: bool) -> str:
    """A sentence on the tax a sale costs."""
    if taxfree:
        return "Sales aren't taxed in this account."
    if not t.get("gain"):
        return "The sale has no gain or loss, so it costs no tax."
    term = "long-term" if t.get("long_term") else "short-term"
    return f"The sale costs {_money(t['tax'])} of tax on a {term} gain of {_money(t['gain'])}."


def _is_stock(a: Asset) -> bool:
    return _kind(a) in ("stock", "stocks")


def _swap(a: Asset, buys: list[tuple[Asset, float]]) -> Asset | None:
    """The largest stock-fund purchase among ``buys``: what takes a sold stock
    holding's place."""
    same = [(b, d) for b, d in buys if _is_stock(b)]
    return max(same, key=lambda bd: bd[1])[0] if same else None


def _within(near: dict[str, Any]) -> str:
    """'Brokerage within the 2% limit for this account'."""
    these = "this account" if len(near["accounts"]) == 1 else "these accounts"
    return f"{near['label']} within the {limit_text(near['limit'])} limit for {these}"


def _room_text(group: dict[str, Any] | None, whole: bool, limit: float) -> str | None:
    """The limit a trade in this account makes room under: its group's own where
    that is the one that binds (or the household has none), else the household's
    (``limit``); None when the account has no limit at all."""
    if group is not None and (group.get("binding") or not whole):
        return f"the {limit_text(group['limit'])} limit for {group['label']}"
    return f"your {limit_text(limit)} limit for all your accounts together" if whole else None


def _moved(r: float) -> str:
    """'fell 39%', 'rose 4%'."""
    return f"fell {-r:.0%}" if r < 0 else f"rose {r:.0%}"


def _drag_text(what: str, drag: float) -> str:
    """'Holding it here costs 1.05% of its value a year in tax on its interest.'"""
    return f"Holding it here costs {drag:.2%} of its value a year in tax on its {what}."


def _paid_for(a: Asset, here: list[tuple[Asset, float]]) -> str:
    """Where the money from a sale goes: 'The money pays for the SPYM bought in this
    account.'"""
    names = list(dict.fromkeys(b.symbol for b, _ in here if b is not a))
    if not names:
        return "The money stays in this account as cash."
    return f"The money pays for the {names_text(names)} bought in this account."


def _keep_text(a: Asset) -> str:
    return f'To keep {a.symbol}, list it under "holdings_to_keep" in your household file.'


def reason(t: dict, a: Asset, s, *, here: list[tuple[Asset, float]] = (),
           everywhere: list[tuple[Asset, float]] = (), past_limit: bool = True,
           binding: tuple[int, ...] = (), split: float | None = None,
           split_set: bool = True, near: dict[str, Any] | None = None,
           whole: bool = True) -> str:
    """Why a trade is in the plan, in a few full sentences.

    ``here`` / ``everywhere``: (fund, dollars) bought in this trade's account / in
    the household; ``past_limit``: the household was past the loss limit before
    the plan; ``binding``: the past years whose loss is at the limit after it;
    ``near``: the group of accounts with a limit of its own that this trade's
    account is in (the near-term accounts or the retirement accounts): its
    accounts, label and limit, the past years whose loss is at that limit after
    the plan ("binding"), and whether it was past that limit before ("past");
    ``whole``: the household has a limit for all accounts together (``s.limit``).
    Without one, the group's limit is the one that counts: its binding years and
    "past" stand in for the household's.
    """
    kind, taxfree = _kind(a), not a.account.taxable
    drag = T.after_tax(a.rec, s)["drag"]
    sym = a.symbol
    near_binds = (near is not None and a.account.name in near["accounts"]
                  and bool(near.get("binding")))
    if not whole:
        binding = tuple(near["binding"]) if near else ()
        past_limit = bool(near and near.get("past"))
    room = _room_text(near, whole, s.limit)
    if t["action"] == "sell":
        if t.get("gain") is not None and t["gain"] < 0:
            return f"Sold at a loss of {_money(-t['gain'])}, which lowers the tax due now."
        tax = _tax_text(t, taxfree)
        if kind == "cash":
            return (f"{sym} is cash. {_paid_for(a, list(here))}"
                    + (f" {tax}" if t.get("gain") and not taxfree else ""))
        if near_binds and kind in ("stock", "stocks") and whole:
            fell = {y: a.pos.returns[y] for y in near["binding"]
                    if a.pos.returns.get(y) is not None and a.pos.returns[y] < 0}
            if fell:
                y = min(fell, key=fell.get)
                return (f"{sym} fell {-fell[y]:.0%} in {y}. Selling it keeps "
                        f"{_within(near)}. {tax} {_keep_text(a)}")
        if kind == "bonds":
            if not taxfree:
                return (f"{_drag_text('interest', drag)} The plan holds bonds in an account "
                        f"where interest isn't taxed instead. {tax}")
            return f"{_paid_for(a, list(here))} {tax}"
        swap_here = _swap(a, list(here))
        if swap_here is not None and not taxfree:
            g_old, g_new = _growth(a, s), _growth(swap_here, s)
            if g_new - g_old >= 0.005:
                return (f"Its dividends are taxed every year, so after tax it is expected "
                        f"to grow about {g_old:.1%} a year in this account, while "
                        f"{swap_here.symbol} is expected to grow {g_new:.1%}. {tax}")
        swap = swap_here or _swap(a, list(everywhere))
        if swap is not None:
            gaps = {y: swap.pos.returns[y] - a.pos.returns[y] for y in binding
                    if a.pos.returns.get(y) is not None
                    and swap.pos.returns.get(y) is not None}
            y = max(gaps, key=gaps.get) if gaps else None
            if y is not None and gaps[y] >= 0.05:
                within = (f"within {room}" if room else "")
                return (f"{sym} {_moved(a.pos.returns[y])} in {y}, while {swap.symbol} "
                        f"{_moved(swap.pos.returns[y])}. Selling it lets the plan hold more "
                        f"of other stocks{' ' + within if within else ''}. {tax} "
                        f"{_keep_text(a)}")
        if near_binds and kind in ("stock", "stocks") and not whole:
            fell = {y: a.pos.returns[y] for y in near["binding"]
                    if a.pos.returns.get(y) is not None and a.pos.returns[y] < 0}
            if fell:
                y = min(fell, key=fell.get)
                return (f"{sym} fell {-fell[y]:.0%} in {y}. Selling it keeps "
                        f"{_within(near)}. {tax} {_keep_text(a)}")
        parts = []
        if past_limit:
            parts.append("lowers the loss of all your accounts together in a bad year" if whole
                         else f"lowers the loss of {near['label']} in a bad year")
        if (split is not None and a.rec.split.get("us_stocks", 0.0) >= 0.5
                and any(b.rec.split.get("intl_stocks", 0.0) >= 0.5 for b, _ in here)):
            parts.append(f"makes room for international stocks, which you set at "
                         f"{split:.0%} of your stocks" if split_set else
                         f"makes room for international stocks, which the plan keeps near "
                         f"today's {split:.0%} of your stocks")
        if parts:
            return f"Selling it {' and '.join(parts)}. {tax}"
        return f"{_paid_for(a, list(here))} {tax}"
    intl = a.rec.split.get("intl_stocks", 0.0) >= 0.5
    if near_binds and kind in ("bonds", "cash"):
        return f"Keeps {_within(near)}." + ("" if taxfree else
                                           " " + _drag_text("interest", drag))
    if taxfree and kind in ("bonds", "cash"):
        return (f"Its interest isn't taxed in this account; in a taxable account, holding it "
                f"would cost {drag:.2%} of its value a year in tax.")
    if intl and split is not None:
        where = ("Its dividends aren't taxed in this account." if taxfree
                 else _drag_text("dividends", drag))
        share = (f"the {split:.0%} of your stocks that you set" if split_set
                 else f"today's {split:.0%} of your stocks")
        return f"Keeps international stocks near {share}. {where}"
    if not taxfree and kind in ("stock", "stocks"):
        return (f"Stock funds pay little in dividends, so they cost the least tax in a taxable "
                f"account: holding it here costs {drag:.2%} of its value a year in tax.")
    if taxfree:
        if room is None:
            return ("This account has no loss limit, so the plan invests it where it is "
                    "expected to grow the most. Dividends and interest aren't taxed in this "
                    "account.")
        return (f"Puts more of the money in stocks, as far as {room} allows. Dividends aren't "
                f"taxed in this account.")
    if kind in ("bonds", "cash"):
        who = "all your accounts together" if whole or near is None else near["label"]
        return f"Lowers the loss of {who} in a bad year. {_drag_text('interest', drag)}"
    return "Keeps the money invested in this account."


def contribution_plan(hh: Household, assets: list[Asset], after: dict[int, float]
                      ) -> list[dict[str, Any]]:
    """Where each contribution should go: the account's planned mix of the
    funds it can buy, with any fund getting less than 5% merged into the largest."""
    out = []
    for acct in hh.accounts:
        if not acct.contributions:
            continue
        js = [j for j, a in enumerate(assets)
              if a.account is acct and a.can_buy and after.get(j, 0.0) > 1.0]
        total = sum(after[j] for j in js)
        for c in acct.contributions:
            if not js or total <= 0:
                out.append({"account": acct.name, "amount": c["amount"], "every": c["every"],
                            "now": c["symbol"], "split": {c["symbol"]: c["amount"]}})
                continue
            shares = {assets[j].symbol: after[j] / total for j in js}
            big = max(shares, key=shares.get)
            for sym in [k for k, v in shares.items() if v < CONTRIBUTION_MIN_SHARE and k != big]:
                shares[big] += shares.pop(sym)
            split = {k: float(round(c["amount"] * v)) for k, v in shares.items()}
            split[big] += c["amount"] - sum(split.values())
            out.append({"account": acct.name, "amount": c["amount"], "every": c["every"],
                        "now": c["symbol"], "split": dict(sorted(split.items(),
                                                                 key=lambda kv: -kv[1]))})
    return out


def wash_sale_calendar(hh: Household, assets: list[Asset], trades: list[dict],
                       today: _dt.date, gids: dict[str, str],
                       contributions: list[dict[str, Any]] = ()) -> list[dict[str, Any]]:
    """For each holding sold at a loss: what not to buy, until when, which
    automatic purchases to pause, and which planned purchases to check."""
    planned = [(c["account"], sym, amount) for c in contributions
               for sym, amount in c["split"].items() if sym != c["now"]]
    out = []
    loss_groups: dict[str, list[dict]] = defaultdict(list)
    for t in trades:
        if t["action"] == "sell" and t.get("gain") is not None and t["gain"] < 0:
            loss_groups[assets[t["asset"]].group].append(t)
    until = (today + _dt.timedelta(days=WASH_DAYS + 1)).isoformat()
    for g, ts in loss_groups.items():
        # held or allowed in an account first; then the rest of the fund list's group
        mine = sorted({a.symbol for a in assets if a.group == g})
        others = sorted({sym for sym, gg in gids.items() if "group " + gg == g} - set(mine))
        # funds bought in this plan in the same Morningstar category: another share
        # class of the same fund, or a fund on the same index, would count as the
        # same holding, and the planner can't tell those apart yet
        cats = {assets[t["asset"]].rec.category for t in ts} - {None}
        buys = [(b["account"], b["symbol"]) for b in trades if b["action"] == "buy"]
        buys += [(acc, sym) for acc, sym, _ in planned]
        check = sorted({f"{sym} in {acc}" for acc, sym in buys
                        if (a := _asset(assets, acc, sym)) is not None and a.group != g
                        and a.rec.category in cats})
        auto = [f"{acc}: the new contributions to {sym} ({_money(amount)} each time)"
                for acc, sym, amount in planned
                if (a := _asset(assets, acc, sym)) is not None and a.group == g]
        for acct in hh.accounts:
            for c in acct.contributions:
                if _group_of(c["symbol"], assets, gids) == g:
                    auto.append(f"{acct.name}: contributions to {c['symbol']} "
                                f"({_money(c['amount'])} a {c['every']})")
            for sym in acct.reinvest_dividends:
                if _group_of(sym, assets, gids) == g:
                    auto.append(f"{acct.name}: reinvested dividends of {sym}")
            for b in acct.recent_buys:
                if (_group_of(b["symbol"], assets, gids) == g
                        and 0 <= (today - b["date"]).days <= WASH_DAYS):
                    auto.append(f"{acct.name}: bought {b['symbol']} on {b['date']}, within "
                                f"30 days before the sale")
        out.append({"sold": sorted({t["symbol"] for t in ts}),
                    "loss": -sum(t["gain"] for t in ts), "dont_buy": mine,
                    "near_copies": others, "until": until, "automatic": auto,
                    "check": check})
    return out


def _asset(assets: list[Asset], account: str, sym: str) -> Asset | None:
    return next((a for a in assets if a.account.name == account and a.symbol == sym), None)


def _group_of(sym: str, assets: list[Asset], gids: dict[str, str]) -> str:
    for a in assets:
        if a.symbol == sym:
            return a.group
    return "group " + gids.get(sym, sym)


def _money(x: float) -> str:
    return f"-${-x:,.0f}" if x < 0 else f"${x:,.0f}"


# --------------------------------------------------------------------------
# the plan
# --------------------------------------------------------------------------
def _setup(hh: Household, market, today: _dt.date, chains: dict):
    """What can be traded: every holding, and the funds each account may buy."""
    s = hh.settings
    gids = same_holding_groups(chains)
    positions = K.build_positions(hh, market, today=today, chains=chains, warnings=[])
    core, core_recs = core_recognitions(market, s)
    cands = _candidate_positions(hh, positions, market, today, chains, core, core_recs)
    assets = build_assets(hh, positions, cands, gids, core_recs)
    weights = company_weights(assets, market) if s.company_cap is not None else None
    return gids, assets, weights


def _near_for(nt: dict[str, Any] | None, limit: float | None
              ) -> tuple[frozenset[str], float] | None:
    """What solve() takes for the near-term accounts at this limit (None: no rows)."""
    if nt is None or limit is None or limit >= NO_LIMIT:
        return None
    return frozenset(nt["accounts"]), limit


def loss_limit_choices(hh: Household, market, *, today: _dt.date | None = None,
                       chains: dict | None = None,
                       tax_budget: float | None = None) -> list[dict[str, Any]]:
    """The plan at each loss limit of settings.limit_table, and at the household file's if it
    has one: what `plan` shows before it asks for your limit.  The near-term
    accounts keep their own limit if the file sets one, else the row's; the
    retirement accounts keep theirs.  Calendar-year numbers, before rounding and
    what-if's daily check."""
    today = today or _dt.date.today()
    chains = C.near_copy_chains() if chains is None else chains
    s = hh.settings
    _, assets, weights = _setup(hh, market, today, chains)
    nt, rt = near_term(hh), retirement(hh)
    limits = set(s.limit_table.limits()) | ({s.limit} if hh.limit_given and s.limit < NO_LIMIT
                                 else set())
    rows = []
    for lim in sorted(limits):
        n_lim = None if nt is None else (nt["limit"] if nt["set"] else lim)
        sol = solve(hh, assets, limit=lim, tax_budget=tax_budget, company_cap=s.company_cap,
                    weights=weights, near=_near_for(nt, n_lim),
                    retire=_near_for(rt, rt["limit"] if rt else None))
        rows.append({"limit": lim, "saved": hh.limit_given and abs(lim - s.limit) < 1e-9,
                     **_alternative(assets, sol, s, tax_budget, nt, rt)})
    return rows


def near_term_choices(hh: Household, market, *, today: _dt.date | None = None,
                      chains: dict | None = None,
                      tax_budget: float | None = None) -> list[dict[str, Any]]:
    """The plan at several limits for the near-term accounts, the household and the
    retirement accounts at their own limits: what `plan` shows before it asks for
    theirs.  Rows for settings.near_term_table, the household's limit (if it has one), the
    file's, and none (limit None).  Calendar-year numbers, before rounding and
    what-if's daily check.  Empty without such accounts."""
    today = today or _dt.date.today()
    chains = C.near_copy_chains() if chains is None else chains
    s = hh.settings
    nt, rt = near_term(hh), retirement(hh)
    if nt is None:
        return []
    _, assets, weights = _setup(hh, market, today, chains)
    saved = s.near_term_limit
    whole = s.limit < NO_LIMIT
    limits = sorted(set(s.near_term_table.limits()) | ({s.limit} if whole else set())
                    | ({saved} if saved is not None and saved < NO_LIMIT else set()))
    rows = []
    for lim in [*limits, None]:
        sol = solve(hh, assets, limit=s.limit, tax_budget=tax_budget,
                    company_cap=s.company_cap, weights=weights, near=_near_for(nt, lim),
                    retire=_near_for(rt, rt["limit"] if rt else None))
        mine = (saved is not None and ((lim is None and saved >= NO_LIMIT)
                                       or (lim is not None and abs(lim - saved) < 1e-9)))
        rows.append({"limit": lim, "saved": mine,
                     "household": whole and lim is not None and abs(lim - s.limit) < 1e-9,
                     **_alternative(assets, sol, s, tax_budget, nt, rt)})
    return rows


def retirement_choices(hh: Household, market, *, today: _dt.date | None = None,
                       chains: dict | None = None,
                       tax_budget: float | None = None) -> list[dict[str, Any]]:
    """The plan at several limits for the retirement accounts: what `plan` shows
    before it asks for theirs.  Rows for settings.retirement_table, the file's, and none
    (limit None).  The household and the near-term accounts keep their limits.
    Calendar-year numbers, before rounding and what-if's daily check.  Empty
    without such accounts."""
    today = today or _dt.date.today()
    chains = C.near_copy_chains() if chains is None else chains
    s = hh.settings
    names = retirement_names(s, hh.accounts)
    if not names:
        return []
    group = {"accounts": names, "label": names_text(names)}
    nt = near_term(hh)
    _, assets, weights = _setup(hh, market, today, chains)
    saved = s.retirement_limit
    limits = sorted(set(s.retirement_table.limits())
                    | ({saved} if saved is not None and saved < NO_LIMIT else set()))
    rows = []
    for lim in [*limits, None]:
        sol = solve(hh, assets, limit=s.limit, tax_budget=tax_budget,
                    company_cap=s.company_cap, weights=weights,
                    near=_near_for(nt, nt["limit"] if nt else None),
                    retire=_near_for(group, lim))
        mine = (saved is not None and ((lim is None and saved >= NO_LIMIT)
                                       or (lim is not None and abs(lim - saved) < 1e-9)))
        rows.append({"limit": lim, "saved": mine,
                     **_alternative(assets, sol, s, tax_budget, nt, group)})
    return rows


def _near_check(hh_now: Household, nt: dict[str, Any], limit: float, market, today,
                with_whatif: bool, chains) -> dict[str, Any]:
    """The check on the near-term accounts alone, judged against their own limit."""
    sub = replace(hh_now, accounts=[a for a in hh_now.accounts if a.name in nt["accounts"]],
                  settings=replace(hh_now.settings, limit=min(limit, NO_LIMIT)), warnings=[])
    return K.run_check(sub, market, today=today, chains=chains,
                       with_whatif=with_whatif and limit < NO_LIMIT, with_groups=False)


def each_account_check(hh_now: Household, market, today, chains,
                       limits: list[tuple[float, str, list[str]]]) -> list[dict[str, Any]]:
    """What-if's checks on each account on its own: the past bad years with daily
    prices (its loss_floor) and the Monte Carlo risk profile (its risk_profile), the
    same checks the old portfolio tool showed.  ``limits``: (limit, the accounts'
    label, their names) for each limit that is set; an account is judged against
    the lowest limit that covers it."""
    out = []
    for a in hh_now.accounts:
        cover = [c for c in limits if a.name in c[2]]
        limit, label, names = min(cover, key=lambda c: c[0]) if cover else (None, None, [])
        sub = replace(hh_now, accounts=[a], warnings=[],
                      settings=replace(hh_now.settings,
                                       limit=NO_LIMIT if limit is None else min(limit, NO_LIMIT)))
        res = K.run_check(sub, market, today=today, chains=chains, with_whatif=True,
                          with_groups=False)
        out.append({"account": a.name, "type": a.type, "value": res["totals"]["broker"],
                    "limit": limit, "covers": label, "together": len(names) > 1,
                    "whatif": res["whatif"]})
    return out


def _rest_check(hh_now: Household, nt: dict[str, Any], market, today, chains
                ) -> dict[str, Any] | None:
    """The check on the other accounts alone (calendar years only)."""
    rest = [a for a in hh_now.accounts if a.name not in nt["accounts"]]
    if not rest:
        return None
    return K.run_check(replace(hh_now, accounts=rest, warnings=[]), market, today=today,
                       chains=chains, with_whatif=False)


def _past(res: dict[str, Any], limit: float) -> list[int]:
    """The judged stress years a check result puts past a limit."""
    return [y["year"] for y in res["stress"]["years"]
            if y["judged"] and y["your_money"] < -limit - 1e-9]


def make_plan(hh: Household, market, *, today: _dt.date | None = None,
              tax_budget: float | None = None, with_whatif: bool = True,
              chains: dict | None = None) -> dict[str, Any]:
    if not hh.limit_given:
        raise PlanError("set your loss limit first: settings.max_loss_in_one_year_all_accounts "
                        "in the household file, or --limit. It is the most your money may "
                        "lose in a calendar year such as 2008 or 2022, for example \"10%\"; "
                        "or \"none\", with max_loss_in_one_year_retirement_accounts and "
                        "max_loss_in_one_year_taxable_accounts set instead.")
    today = today or _dt.date.today()
    s = hh.settings
    target = s.limit
    whole = target < NO_LIMIT               # a limit for all accounts together
    chains = C.near_copy_chains() if chains is None else chains
    nt, rt = near_term(hh), retirement(hh)
    near_target = nt["limit"] if nt else None
    near_on = nt is not None and near_target < NO_LIMIT
    ret_target = rt["limit"] if rt else None
    ret_on = rt is not None
    if not (whole or near_on or ret_on):
        raise PlanError("no loss limit is set: settings.max_loss_in_one_year_all_accounts is "
                        "\"none\", and your retirement and taxable accounts have no limit of "
                        "their own either (max_loss_in_one_year_retirement_accounts, "
                        "max_loss_in_one_year_taxable_accounts). Set them, for example "
                        "\"10%\".")
    # without a limit for all accounts together, an account under neither group's
    # limit has no limit at all
    free = [] if whole else [a.name for a in hh.accounts
                             if not (near_on and a.name in nt["accounts"])
                             and not (ret_on and a.name in rt["accounts"])]
    # the retirement accounts, for their table even without a limit of their own
    # (when the household has none, a limit for them is what would cover them)
    r_names = retirement_names(s, hh.accounts)
    ret_group = rt or ({"accounts": r_names, "label": names_text(r_names)}
                       if not whole and r_names else None)

    before = K.run_check(hh, market, today=today, with_whatif=with_whatif, chains=chains,
                         with_groups=False)
    gids, assets, weights = _setup(hh, market, today, chains)

    def run(limit: float, budget: float | None, settings=None, hold=None,
            near_limit: float | None = None, ret_limit: float | None = None
            ) -> dict[str, Any]:
        return solve(hh, assets, limit=limit, tax_budget=budget, company_cap=s.company_cap,
                     weights=weights, settings=settings, hold=hold,
                     near=_near_for(nt, near_limit), retire=_near_for(ret_group, ret_limit))

    # solve, round, check (the household, and each group of accounts on its own);
    # where a check breaks its limit, aim that limit lower by what was missed (0.1
    # point for rounding, or how far what-if's daily data went past it, plus 0.1
    # point) and solve again.  If aiming a limit lower makes it impossible (a holding
    # you keep, say), go back to the last aim that could be met for that limit, hold
    # it there, and carry on with the others.
    targets = {"household": target, "near": near_target, "retirement": ret_target}
    on = {"household": whole, "near": near_on, "retirement": ret_on}
    keys = [k for k in targets if on[k]]

    def attempt(aims: dict[str, float | None]) -> dict[str, Any]:
        sol = run(aims["household"], tax_budget, near_limit=aims["near"],
                  ret_limit=aims["retirement"])
        trades, cash_left = trades_from(assets, sol)
        hh_after = after_household(hh, assets, trades, cash_left, today)
        after = K.run_check(hh_after, market, today=today, with_whatif=with_whatif,
                            chains=chains, with_groups=False)
        near_after = (_near_check(hh_after, nt, near_target, market, today, with_whatif,
                                  chains) if nt else None)
        ret_after = (_near_check(hh_after, rt, ret_target, market, today, with_whatif,
                                 chains) if rt else None)
        checks = {"household": after, "near": near_after, "retirement": ret_after}
        lf = {k: _loss_floor(checks[k]) if on[k] else {} for k in targets}
        excess = {"household": sol["excess"], "near": sol["near_excess"],
                  "retirement": sol["retire_excess"]}
        st = {"aims": dict(aims), "sol": sol, "trades": trades, "cash_left": cash_left,
              "hh_after": hh_after, "after": after, "near_after": near_after,
              "ret_after": ret_after, "lf": lf,
              "reachable": {k: all(v < 1e-6 for v in excess[k].values()) for k in targets},
              "yearly_ok": {k: not on[k] or not _past(checks[k], targets[k]) for k in targets},
              "daily_ok": {k: not on[k] or lf[k].get("organic_pass") is not False
                           for k in targets}}
        tries.append({"limit_used": aims["household"],
                      "yearly_ok": st["yearly_ok"]["household"],
                      "daily_ok": st["daily_ok"]["household"],
                      "daily_worst": lf["household"].get("worst_gross_annual_loss"),
                      "reachable": all(st["reachable"].values()),
                      "near_limit_used": aims["near"] if near_on else None,
                      "near_yearly_ok": st["yearly_ok"]["near"],
                      "near_daily_ok": st["daily_ok"]["near"],
                      "near_daily_worst": lf["near"].get("worst_gross_annual_loss"),
                      "retirement_limit_used": aims["retirement"] if ret_on else None,
                      "retirement_yearly_ok": st["yearly_ok"]["retirement"],
                      "retirement_daily_ok": st["daily_ok"]["retirement"],
                      "retirement_daily_worst":
                          lf["retirement"].get("worst_gross_annual_loss")})
        return st

    def step(worst: float | None, daily_ok: bool, limit: float) -> float:
        if not daily_ok and worst is not None:
            return max(ROUNDING_STEP, -worst - limit + ROUNDING_STEP)
        return ROUNDING_STEP

    def lower(aim: float, worst: float | None, daily_ok: bool, limit: float) -> float:
        """The next aim: lower by step(), but not below AIM_FLOOR, so a large miss
        still gets one more try at the floor; an aim already there stays."""
        return min(aim, max(AIM_FLOOR, aim - step(worst, daily_ok, limit)))

    aims, tries = dict(targets), []
    kept, held = None, []
    while True:
        if kept is not None and aims == kept["aims"]:
            st = kept
        else:
            st = attempt(aims)
            if not all(st["reachable"].values()):
                if kept is None:
                    break           # the limits themselves can't be met: as close as it gets
                lowered = {k: on[k] and aims[k] < kept["aims"][k] for k in targets}
                broke = {k: not st["reachable"][k] for k in targets}
                # hold each limit that broke when aimed lower; if one broke that wasn't,
                # hold every limit that was aimed lower
                hold = [k for k in keys if broke[k] and lowered[k]]
                if any(broke[k] and not lowered[k] for k in broke):
                    hold = [k for k in keys if lowered[k]]
                held += hold
                for k in hold:
                    aims[k] = kept["aims"][k]
                continue            # solve again with the others still aimed lower
            kept = st
        if len(tries) > MAX_RETRIES:
            break
        moved = False
        for k in keys:
            if not (st["yearly_ok"][k] and st["daily_ok"][k]) and k not in held:
                new = lower(aims[k], st["lf"][k].get("worst_gross_annual_loss"),
                            st["daily_ok"][k], targets[k])
                moved, aims[k] = moved or new < aims[k], new
        if not moved:
            break
    limit_used, near_used, ret_used = (st["aims"][k] for k in targets)
    sol, trades, cash_left = st["sol"], st["trades"], st["cash_left"]
    hh_after, after = st["hh_after"], st["after"]
    near_after, ret_after = st["near_after"], st["ret_after"]
    reachable, near_reachable, ret_reachable = (st["reachable"][k] for k in targets)
    fell_back = bool(held)

    share = split_target(s, assets)
    past_limit = whole and bool(_past(before, target))
    binding = tuple(y["year"] for y in after["stress"]["years"]
                    if whole and y["judged"] and y["your_money"] <= -limit_used + 0.005)

    def group_view(kind: str, g: dict[str, Any], g_on: bool, g_target: float | None,
                   g_used: float | None, g_reachable: bool,
                   g_after: dict[str, Any] | None) -> dict[str, Any]:
        """A group of accounts that may have a limit of their own (``kind``: "near"
        for the near-term accounts, "retirement"), before and after the plan, and
        the other accounts beside it."""
        g_limit = g_target if g_on else NO_LIMIT
        g_before = _near_check(hh, g, g_limit, market, today, with_whatif, chains)
        if g_after is None:
            g_after = _near_check(hh_after, g, g_limit, market, today, with_whatif, chains)
        rest_before = _rest_check(hh, g, market, today, chains)
        rest_after = _rest_check(hh_after, g, market, today, chains)
        g_binding = tuple(y["year"] for y in g_after["stress"]["years"]
                          if g_on and y["judged"] and y["your_money"] <= -g_used + 0.005)
        return {"kind": kind, "accounts": g["accounts"], "label": g["label"],
                "limit": g_target if g_on else None,
                "limit_used": g_used if g_on else None, "set": g.get("set", False),
                "listed": g.get("listed", False), "reachable": g_reachable,
                "binding": list(g_binding),
                "past": g_on and bool(_past(g_before, g_target)),
                "before": _view(g_before), "after": _view(g_after),
                "rest": None if rest_before is None else {
                    "accounts": [a.name for a in hh.accounts
                                 if a.name not in g["accounts"]],
                    "before": _view(rest_before), "after": _view(rest_after)}}

    near = (group_view("near", nt, near_on, near_target, near_used, near_reachable,
                       near_after) if nt else None)
    # the retirement accounts: with a limit of their own, or, when the household has
    # no limit, without one (shown so that their losses can be seen)
    retire = (group_view("retirement",
                         rt or {**ret_group, "listed": s.retirement_accounts is not None},
                         ret_on, ret_target, ret_used, ret_reachable, ret_after)
              if ret_group else None)
    # the accounts in neither group, with no limit of their own: before and after
    shown = set(near["accounts"] if near else []) | set(retire["accounts"] if retire else [])
    others = None
    if near and retire:
        rest = {"accounts": sorted(shown)}
        o_before = _rest_check(hh, rest, market, today, chains)
        if o_before is not None:
            others = {"accounts": [a.name for a in hh.accounts if a.name not in shown],
                      "before": _view(o_before),
                      "after": _view(_rest_check(hh_after, rest, market, today, chains))}
    elif near or retire:
        others = (near or retire)["rest"]
    bought: dict[str, list[tuple[Asset, float]]] = defaultdict(list)
    for t in trades:
        if t["action"] == "buy":
            bought[t["account"]].append((assets[t["asset"]], t["dollars"]))
    everywhere = [b for bs in bought.values() for b in bs]

    def group_of(account: str) -> dict[str, Any] | None:
        """The limited group an account is in; in both, the one whose limit binds."""
        gs = [g for g in ((near if near_on else None), (retire if ret_on else None))
              if g is not None and account in g["accounts"]]
        return next((g for g in gs if g["binding"]), gs[0] if gs else None)

    for t in trades:
        t["reason"] = reason(t, assets[t["asset"]], s, here=bought[t["account"]],
                             everywhere=everywhere, past_limit=past_limit, binding=binding,
                             split=share, split_set=s.international_share is not None,
                             near=group_of(t["account"]), whole=whole)
    taxes = [t["tax"] for t in trades if t["action"] == "sell" and t.get("tax") is not None]
    tax_now = T.net_sale_tax(taxes, s) if taxes else 0.0
    net_gain = sum(t["gain"] for t in trades if t["action"] == "sell" and t.get("gain"))
    carried = max(0.0, -net_gain - T.LOSS_OFFSET)
    after_dollars = _after_dollars(assets, trades)
    contributions = contribution_plan(hh, assets, after_dollars)

    n_aim = near_used if near_on else None
    r_aim = ret_used if ret_on else None

    def run_now(limit, budget, settings=None, hold=None):
        """Solved again as this plan was, with each group's own limit used."""
        return run(limit, budget, settings, hold, near_limit=n_aim, ret_limit=r_aim)

    def numbers(sol_x, budget=tax_budget):
        return _alternative(assets, sol_x, s, budget, nt, ret_group)

    alternatives = []
    if tax_budget is not None:
        for b in (0.0, tax_budget, None):
            alternatives.append(numbers(run_now(limit_used, b), b))
    sensitivity = []
    for er in (0.05, 0.09):
        s2 = replace(s, expected_returns={**s.expected_returns, "stocks": er})
        sol2 = run_now(limit_used, tax_budget, s2)
        sensitivity.append({"stocks_return": er, **numbers(sol2)})
    # the plan at other loss limits, each aimed as far below its limit as yours was
    # (what-if's daily data and rounding), before rounding (your own row is the plan
    # itself, after rounding); the near-term accounts keep their own limit if you set
    # one, else they follow the row's; the retirement accounts keep theirs
    planned_sol = {**sol, "after": after_dollars, "tax_now": tax_now}
    margin = max(0.0, target - limit_used) if whole else 0.0
    near_margin = max(0.0, near_target - near_used) if near_on else 0.0
    ret_margin = max(0.0, ret_target - ret_used) if ret_on else 0.0
    limit_table = []
    for lim in sorted(set(s.limit_table.limits()) | {target}) if whole else []:
        yours = abs(lim - target) < 1e-9
        n_lim = None
        if near_on:
            n_lim = max(0.0, (near_target if nt["set"] else lim) - near_margin)
        sol_l = (planned_sol if yours
                 else run(max(0.0, lim - margin), tax_budget, near_limit=n_lim,
                          ret_limit=r_aim))
        limit_table.append({"limit": lim, "aimed_at": max(0.0, lim - margin), "yours": yours,
                            **numbers(sol_l)})
    # the plan at other limits for the near-term accounts, the household and the
    # retirement accounts as planned
    near_table = []
    if nt:
        n_limits = sorted(set(s.near_term_table.limits()) | ({target} if whole else set())
                          | ({near_target} if near_on else set()))
        for n_lim in [*n_limits, None]:
            yours = (n_lim is None) if not near_on else (
                n_lim is not None and abs(n_lim - near_target) < 1e-9)
            sol_n = (planned_sol if yours
                     else run(limit_used, tax_budget, ret_limit=r_aim,
                              near_limit=None if n_lim is None else max(0.0, n_lim - near_margin)))
            near_table.append({"limit": n_lim, "yours": yours,
                               "household": whole and n_lim is not None
                               and abs(n_lim - target) < 1e-9,
                               **numbers(sol_n)})
    # the plan at other limits for the retirement accounts, the household and the
    # near-term accounts as planned (each aimed as far below its limit as yours
    # was); shown when they have a limit of their own, or when the household has
    # none and they are what a limit for them would cover
    retirement_table = []
    if ret_group:
        r_limits = sorted(set(s.retirement_table.limits())
                          | ({ret_target} if ret_on else set()))
        for r_lim in [*r_limits, None]:
            yours = (r_lim is None) if not ret_on else (
                r_lim is not None and abs(r_lim - ret_target) < 1e-9)
            sol_r = (planned_sol if yours
                     else run(limit_used, tax_budget, near_limit=n_aim,
                              ret_limit=None if r_lim is None
                              else max(0.0, r_lim - ret_margin)))
            retirement_table.append({"limit": r_lim, "yours": yours, **numbers(sol_r)})
    # the plan's own rows: what the checks found after rounding, the cash left over
    # included, so they match the summary
    for row in limit_table:
        if row["yours"]:
            row.update(_checked(after))
    for row in limit_table + near_table + retirement_table:
        if row["yours"] and nt:
            row["near"] = {**row["near"], **_checked(near_after)}
        if row["yours"] and rt and row.get("retirement"):
            row["retirement"] = {**row["retirement"], **_checked(ret_after)}
    now = summary_numbers(assets, {j: a.value for j, a in enumerate(assets)}, s)
    planned = summary_numbers(assets, after_dollars, s)
    sale_values = _sale_values(assets, trades, sol, run_now, limit_used, tax_budget, s, near,
                               retire if ret_on else None)
    mm = [a for a in assets if a.held and a.rec.kind == "money_market"]
    ref = (max(mm, key=lambda a: a.value) if mm
           else next((a for a in assets if a.bucket == "cash"), None))
    # the old portfolio tool's stress tests and Monte Carlo risk profile, on each
    # account after the trades
    limits = ([(target, "all your accounts", [a.name for a in hh.accounts])] if whole else [])
    limits += [(near_target, nt["label"], nt["accounts"])] if near_on else []
    limits += [(ret_target, rt["label"], rt["accounts"])] if ret_on else []
    account_checks = (each_account_check(hh_after, market, today, chains, limits)
                      if with_whatif else None)

    return {
        "as_of": today.isoformat(),
        "source": os.path.basename(hh.source) if hh.source else None,
        "settings": before["settings"],
        "limit": target if whole else None,
        "limit_used": limit_used if whole else None, "tax_budget": tax_budget,
        "reachable": reachable, "tries": tries, "fell_back": fell_back, "held": held,
        "excess": {str(y): v for y, v in sol["excess"].items()},
        "near": near, "near_table": near_table,
        "retirement": retire, "retirement_table": retirement_table,
        "other_accounts": others, "no_limit_accounts": free,
        "trades": [_public(t) for t in trades],
        "cash_left": cash_left,
        "tax_now": tax_now,
        "net_gain": net_gain, "loss_carried_forward": carried,
        "taxable_stocks_sold": sum(t["dollars"] for t in trades
                                   if t["action"] == "sell" and t["type"] == "taxable"
                                   and assets[t["asset"]].rec.stock_share > 0.5),
        "tax_now_parts": {"gains": sum(x for x in taxes if x > 0),
                          "losses": sum(x for x in taxes if x < 0)},
        "before": _view(before), "after": _view(after),
        "accounts": _account_rows(hh, assets, after_dollars, cash_left),
        "left_as_is": [{"account": a.account.name, "symbol": a.symbol, "why": a.note}
                       for a in assets if a.note and a.held],
        "candidates": sorted({(a.account.name, a.symbol) for a in assets
                              if a.can_buy and not a.held}),
        "contributions": contributions,
        "wash_sales": wash_sale_calendar(hh, assets, trades, today, gids, contributions),
        "alternatives": alternatives,
        "sensitivity": sensitivity,
        "account_checks": account_checks,
        "company_cap": s.company_cap,
        "horizon_years": HORIZON_YEARS, "trade_cost": TRADE_COST,
        "expected_gain": {"before": now["expected_gain"], "after": planned["expected_gain"]},
        "limit_table": limit_table, "limit_margin": margin,
        "menu_missing": [{"account": a.name, "funds": [h.symbol for h in a.holdings]}
                         for a in hh.accounts if a.employer_plan and not a.menu],
        "international_share": share, "split_band": SPLIT_BAND,
        "international_share_set": s.international_share is not None,
        "split_off": sol["split_off"],
        "sale_values": sale_values, "min_sale_value": MIN_SALE_VALUE,
        "stocks_return": s.expected_returns.get("stocks"),
        "cash_sold": sum(t["dollars"] for t in trades
                         if t["action"] == "sell" and assets[t["asset"]].bucket == "cash"),
        "binding_years": list(binding),
        "cash_yield": ({"symbol": ref.symbol, "yield": ref.rec.yield_,
                        "source": ref.rec.yield_source} if ref else None),
        "fund_yields": K.fund_yields(a.rec for a in assets),
        "treasury": K.today_rates(market),
        "international": {"before": now["intl_share"], "after": planned["intl_share"]},
    }


def _sale_values(assets: list[Asset], trades: list[dict], sol: dict[str, Any], run,
                 limit: float, budget: float | None, s,
                 near: dict[str, Any] | None = None,
                 retire: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """For each holding the plan sells: the plan solved again with the holding kept.
    Its worth is the expected gain it adds over the 10 years less the tax it costs
    now; or, where keeping it breaks a rule, the rule that needs the sale (the loss
    limit, the near-term accounts' or the retirement accounts' own limit, the
    international share, or the hard rules you set: the company cap and the tax
    budget).  "unsolved" marks a sale
    where the solver couldn't finish the plan that keeps the holding (its time
    limit, say), so its worth is unknown.  "instead" lists the holdings the plan
    that keeps it sells and this plan doesn't: each costs MIN_SALE_VALUE in the
    goal too, so a sale that saves them is made even if it is worth less than
    MIN_SALE_VALUE."""
    base_gain = summary_numbers(assets, sol["after"], s)["expected_gain"]
    base_sold = _sold(assets, sol["after"])
    out = []
    keys = dict.fromkeys((t["account"], t["symbol"]) for t in trades if t["action"] == "sell")
    for acc, sym in keys:
        a = next(a for a in assets if a.account.name == acc and a.symbol == sym)
        ts = [t for t in trades
              if t["action"] == "sell" and (t["account"], t["symbol"]) == (acc, sym)]
        row = {"account": acc, "symbol": sym, "taxable": a.account.taxable,
               "sold": sum(t["dollars"] for t in ts),
               "tax": sum(t["tax"] or 0.0 for t in ts), "worth": None, "needed_for": None,
               "unsolved": False, "instead": []}
        try:
            alt = run(limit, budget, hold={(acc, sym): a.value})
        except PlanError as exc:
            if exc.infeasible:
                row["needed_for"] = _hard_rules(s, budget)
            else:
                row["unsolved"] = True
            out.append(row)
            continue
        row["instead"] = [{"account": assets[j].account.name, "symbol": assets[j].symbol,
                           "dollars": assets[j].value - alt["after"][j]}
                          for j in sorted(_sold(assets, alt["after"]) - base_sold)]
        if sum(alt["excess"].values()) > sum(sol["excess"].values()) + 1e-6:
            row["needed_for"] = "the loss limit"
        elif (near is not None
              and sum(alt["near_excess"].values()) > sum(sol["near_excess"].values()) + 1e-6):
            row["needed_for"] = f"the limit for {near['label']}"
        elif (retire is not None
              and sum(alt["retire_excess"].values())
              > sum(sol["retire_excess"].values()) + 1e-6):
            row["needed_for"] = f"the limit for {retire['label']}"
        else:
            gain = summary_numbers(assets, alt["after"], s)["expected_gain"]
            row["worth"] = HORIZON_YEARS * (base_gain - gain) - (sol["tax_now"] - alt["tax_now"])
            if row["worth"] < MIN_SALE_VALUE and alt["split_off"] > sol["split_off"] + 1.0:
                row["needed_for"] = "the international share"
        out.append(row)
    return out


def _hard_rules(s, budget: float | None) -> str:
    """What makes keeping a holding impossible.  The loss limits and the
    international share give way at a cost, so only the hard rules you set can:
    the company cap and the tax budget (a sale the cap forces elsewhere can cost
    more tax than the budget allows).  Without either, a rule you set, such as a
    "keep" amount."""
    rules = [name for name, on in (("company cap", s.company_cap is not None),
                                   ("tax budget", budget is not None)) if on]
    return "the " + " and ".join(rules) if rules else "a rule you set"


def _checked(res: dict[str, Any]) -> dict[str, Any]:
    """Stocks' share, your money and the worst judged year, as a check found them."""
    judged = [y for y in res["stress"]["years"] if y["judged"]]
    w = min(judged, key=lambda y: y["your_money"]) if judged else None
    return {"stocks_share": res["mix"]["stocks"]["your_share"],
            "your_money": res["totals"]["your_money"],
            "worst_year": w["year"] if w else None, "worst": w["your_money"] if w else None}


def _sold(assets: list[Asset], after: dict[int, float]) -> set[int]:
    """The holdings a solution sells some of (the ones charged MIN_SALE_VALUE)."""
    return {j for j, a in enumerate(assets) if a.held and after[j] < a.value - 1.0}


def _loss_floor(res: dict[str, Any]) -> dict[str, Any]:
    wi = res.get("whatif") or {}
    return ((wi.get("result") or {}).get("loss_floor") or {}) if wi.get("performed") else {}


def _after_dollars(assets: list[Asset], trades: list[dict]) -> dict[int, float]:
    out = {j: a.value for j, a in enumerate(assets)}
    for t in trades:
        out[t["asset"]] += t["dollars"] if t["action"] == "buy" else -t["dollars"]
    return out


def _alternative(assets: list[Asset], sol: dict[str, Any], s, budget,
                 nt: dict[str, Any] | None = None,
                 rt: dict[str, Any] | None = None) -> dict[str, Any]:
    """A solution's numbers for the report's tables: the household's, and each
    group's on its own (``nt``: the near-term accounts; ``rt``: the retirement
    accounts)."""
    after = sol["after"]
    ls = losses(assets, after, sol["covered_total"])
    judged = {y: v for y, v in ls.items() if y in sol["excess"] and v is not None}
    worst_year = min(judged, key=judged.get) if judged else None
    traded = sum(abs(after[j] - a.value) for j, a in enumerate(assets)) / 2
    taxable_stock_sold = sum(a.value - after[j] for j, a in enumerate(assets)
                             if a.account.taxable and a.rec.stock_share > 0.5
                             and after[j] < a.value - 1)
    return {"tax_budget": budget, "tax_now": sol["tax_now"],
            "worst_year": worst_year, "worst": judged.get(worst_year),
            "within": all(v < 1e-6 for v in sol["excess"].values()),
            "near_within": all(v < 1e-6 for v in sol.get("near_excess", {}).values()),
            "retirement_within": all(v < 1e-6 for v in sol.get("retire_excess", {}).values()),
            "traded": traded, "taxable_stocks_sold": taxable_stock_sold,
            "near": group_numbers(assets, after, set(nt["accounts"])) if nt else None,
            "retirement": group_numbers(assets, after, set(rt["accounts"])) if rt else None,
            "gains": gains_at_stock_returns(assets, after, s),
            **summary_numbers(assets, after, s)}


def gains_at_stock_returns(assets: list[Asset], after: dict[int, float], s
                           ) -> list[dict[str, float]]:
    """The expected gain in one year of the same holdings at your mean yearly return
    of stocks and at OTHER_STOCK_RETURNS (the holdings stay as planned; only the
    return of stocks changes), lowest return first.  ``yours`` marks your own
    return, which is not always the first."""
    mine = round(s.expected_returns["stocks"], 6)
    out = []
    for r in sorted({mine, *OTHER_STOCK_RETURNS}):
        s_r = replace(s, expected_returns={**s.expected_returns, "stocks": r})
        out.append({"stocks_return": r, "yours": r == mine,
                    "expected_gain": summary_numbers(assets, after, s_r)["expected_gain"]})
    return out


def _public(t: dict) -> dict:
    return {k: v for k, v in t.items() if k not in ("asset", "lot")}


def _view(res: dict[str, Any]) -> dict[str, Any]:
    """The parts of a check result the plan report compares before and after."""
    lf = _loss_floor(res)
    comp = res["companies"]["rows"][:3]
    return {"your_money": res["totals"]["your_money"], "broker": res["totals"]["broker"],
            "mix": res["mix"], "years": res["stress"]["years"],
            "yearly_tax": res["tax"]["total"],
            "companies": [{"company": c["company"], "share": c["share"]} for c in comp],
            "daily": {"performed": bool(lf.get("performed")),
                      "worst": lf.get("worst_gross_annual_loss"),
                      "worst_year": lf.get("worst_year"),
                      "within": lf.get("organic_pass"),
                      # each year's return with daily prices; judged: enough price data
                      "years": [{"year": p.get("year"),
                                 "return": p.get("gross_annual_return"),
                                 "judged": bool(p.get("ok"))}
                                for p in lf.get("per_year") or []]}}


def _account_rows(hh: Household, assets: list[Asset], after: dict[int, float],
                  cash_left: dict[str, float]) -> list[dict[str, Any]]:
    rows = []
    for acct in hh.accounts:
        items = []
        for j, a in enumerate(assets):
            if a.account is not acct or (a.value < 0.5 and after[j] < 0.5):
                continue
            items.append({"symbol": a.symbol, "before": a.value, "after": after[j],
                          "kind": _kind(a), "note": a.note})
        if cash_left.get(acct.name):
            items.append({"symbol": "cash left over", "before": 0.0,
                          "after": cash_left[acct.name], "kind": "cash", "note": None})
        rows.append({"account": acct.name, "type": acct.type, "holdings": items,
                     "total": sum(i["before"] for i in items)})
    return rows
