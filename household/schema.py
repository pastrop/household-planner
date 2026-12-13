"""The household input file: settings, accounts, holdings and purchases.

One JSON file describes every account.  ``load()`` reads it, fills in the
defaults and checks it.  Mistakes that would make the numbers wrong (purchases
that don't add up to the share count, dates in the future, an unknown account
type) stop the run with every problem listed at once; anything the check can
work around becomes a warning in the report.

Each name in the file says what it is (the tables of names below); the shorter
names that older files used are still read.  Shares and rates can be written
"15%" or 0.15.  Keys that start with "_" are ignored.
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import re
from dataclasses import dataclass, field
from typing import Any

ACCOUNT_TYPES = ("taxable", "traditional", "roth", "hsa")
TYPE_ALIASES = {
    "brokerage": "taxable", "individual": "taxable", "joint": "taxable", "trust": "taxable",
    "ira": "traditional", "rollover": "traditional", "rollover_ira": "traditional",
    "traditional_ira": "traditional", "401k": "traditional", "401(k)": "traditional",
    "403b": "traditional", "403(b)": "traditional", "457": "traditional", "sep": "traditional",
    "sep_ira": "traditional", "simple_ira": "traditional", "tsp": "traditional",
    "roth_ira": "roth", "roth_401k": "roth", "roth 401(k)": "roth", "roth_401(k)": "roth",
}
TAX_FREE_TYPES = ("traditional", "roth", "hsa")       # no tax on trades or income inside
# Employer plans offer a fixed list of funds; an IRA can buy almost any fund.
EMPLOYER_TYPES = {"401k", "401(k)", "403b", "403(b)", "457", "tsp", "roth_401k",
                  "roth 401(k)", "roth_401(k)"}
_EMPLOYER_NAME = re.compile(r"\b(401|403)\s*\(?[kb]\)?|\b457\b|\btsp\b|thrift savings", re.I)
# A type or a name that says IRA or rollover ("Rollover from old 401k") is an IRA,
# even when the name mentions an employer plan.
IRA_TYPES = {"ira", "rollover", "rollover_ira", "traditional_ira", "roth_ira", "sep",
             "sep_ira", "simple_ira"}
_IRA_NAME = re.compile(r"\bira\b|\brollover\b", re.I)
CASH_SYMBOLS = frozenset({"CASH", "$CASH", "USD"})
# Share counts may differ from the purchase total by rounding in a broker export.
SHARE_TOLERANCE = 0.001
# a loss limit written "none": no limit for all accounts together, or for a group of
# accounts on its own (the taxable accounts, the retirement accounts)
NO_LIMIT = 1.0
# Settings that may be all of it, written "100%".  A loss limit, a tax rate or
# inflation must be below 100%: a 100% loss limit is no limit at all ("none").
UP_TO_ALL = frozenset({"international_share", "international_qualified",
                       "company_warning", "company_cap"})

DEFAULT_EXPECTED_RETURNS = {"stocks": 0.07, "bonds": 0.045, "cash": 0.04,
                            "real_estate": 0.06, "commodities": 0.04, "other": 0.05}

# The loss limits `plan` compares in a table before it asks for yours, one table
# for each limit: all accounts together, the retirement accounts, the taxable
# accounts.  Each row is a plan of its own, so a table has at most this many.
MAX_TABLE_LIMITS = 20
LADDER_EXAMPLE = "1% to 5% in steps of 1%"
_LADDER_NUMBER = re.compile(r"\d+(?:\.\d*)?|\.\d+")


@dataclass(frozen=True)
class Ladder:
    """Loss limits from ``lowest`` to ``highest`` in steps of ``step``: the rows of
    one of `plan`'s tables.  ``highest`` is a row even when the steps miss it."""
    lowest: float
    highest: float
    step: float

    def limits(self) -> tuple[float, ...]:
        n = int((self.highest - self.lowest) / self.step + 1e-9)
        rows = [round(self.lowest + i * self.step, 10) for i in range(n + 1)]
        if self.highest - rows[-1] > 1e-9:
            rows.append(round(self.highest, 10))
        return tuple(rows)

    def text(self) -> str:
        """'1% to 5% in steps of 1%'."""
        return f"{_pct(self.lowest)} to {_pct(self.highest)} in steps of {_pct(self.step)}"


def parse_ladder(v) -> Ladder:
    """The lowest limit, the highest and the step, all in percent: "1% to 5% in
    steps of 1%", "1 5 1", "0.5, 3, 0.5" or [1, 5, 1] (0.5 is 0.5% here, not 50%).
    Raises ValueError saying what is wrong."""
    text = " ".join(str(x) for x in v) if isinstance(v, (list, tuple)) else str(v)
    found = _LADDER_NUMBER.findall(text)
    if len(found) != 3:
        raise ValueError(f'give three numbers, the lowest limit, the highest and the step, '
                         f'such as "{LADDER_EXAMPLE}"')
    lo, hi, step = (float(x) / 100 for x in found)
    if lo <= 0:
        raise ValueError("the lowest limit must be above 0%")
    if hi >= 1:
        raise ValueError('the highest limit must be below 100% (the table always adds "none")')
    if lo > hi:
        raise ValueError(f"the lowest limit, {_pct(lo)}, is above the highest, {_pct(hi)}")
    if step <= 0:
        raise ValueError("the step must be above 0%")
    ladder = Ladder(lo, hi, step)
    n = len(ladder.limits())
    if n > MAX_TABLE_LIMITS:
        raise ValueError(f"that makes {n} limits, each a plan of its own; the most is "
                         f"{MAX_TABLE_LIMITS}, so take a bigger step")
    return ladder


SAME_AS_PLANNER = "same as the planner"
SIMULATED_EXAMPLE = '["same as the planner", "history", "12%", "4% to 14%"]'
MAX_SIMULATED_RETURNS = 8
_RETURN_NUMBER = re.compile(r"-?(?:\d+(?:\.\d*)?|\.\d+)")


@dataclass(frozen=True)
class StockReturn:
    """One stock return the plan's simulation tries (see simulate.py): "planner"
    (the planner's stock return as the average single year), "history" (the S&P
    500's years as they were), "middle" (the middle 10-year path at ``low`` a year)
    or "range" (each path's middle rate drawn evenly from ``low`` to ``high``)."""
    kind: str
    low: float | None = None
    high: float | None = None

    def text(self) -> str:
        if self.kind == "planner":
            return SAME_AS_PLANNER
        if self.kind == "history":
            return "history"
        if self.kind == "middle":
            return _pct(self.low)
        return f"{_pct(self.low)} to {_pct(self.high)}"


def parse_simulated_returns(v) -> tuple[StockReturn, ...]:
    """The stock returns to simulate: a list such as ["same as the planner",
    "history", "12%", "4% to 14%"] (numbers are percents), or "none" for none.
    Raises ValueError saying what is wrong."""
    if isinstance(v, str) and v.strip().lower() == "none":
        return ()
    items = v if isinstance(v, list) else [v]
    out: list[StockReturn] = []
    for item in items:
        t = str(item).strip().lower()
        if t in (SAME_AS_PLANNER, "planner", "the planner's", "planner's"):
            got = StockReturn("planner")
        elif t in ("history", "history as it was"):
            got = StockReturn("history")
        else:
            found = _RETURN_NUMBER.findall(t)
            if len(found) not in (1, 2) or (len(found) == 2 and " to " not in f" {t} "):
                raise ValueError(f'"{item}" is not a stock return; give a list such as '
                                 f'{SIMULATED_EXAMPLE}, or "none"')
            xs = [float(x) / 100 for x in found]
            for x in xs:
                if not -0.20 <= x <= 0.40:
                    raise ValueError(f'"{item}": a stock return must be from -20% to 40% '
                                     f'a year')
            if len(xs) == 2 and xs[0] >= xs[1]:
                raise ValueError(f'"{item}": the lower return comes first')
            got = (StockReturn("middle", xs[0]) if len(xs) == 1
                   else StockReturn("range", xs[0], xs[1]))
        if got not in out:
            out.append(got)
    if len(out) > MAX_SIMULATED_RETURNS:
        raise ValueError(f"that is {len(out)} stock returns; the most is "
                         f"{MAX_SIMULATED_RETURNS}")
    return tuple(out)


DEFAULT_SIMULATED_RETURNS = (StockReturn("planner"), StockReturn("middle", 0.07),
                             StockReturn("history"), StockReturn("middle", 0.12),
                             StockReturn("middle", 0.15), StockReturn("range", 0.04, 0.14))

DEFAULT_LADDERS = {"limit_table": Ladder(0.05, 0.20, 0.05),
                   "retirement_table": Ladder(0.05, 0.30, 0.05),
                   "near_term_table": Ladder(0.01, 0.05, 0.01)}


class InputError(ValueError):
    """The input file can't be used as it is; ``problems`` lists every reason."""

    def __init__(self, problems: list[str]):
        self.problems = problems
        super().__init__("; ".join(problems))


@dataclass
class Settings:
    limit: float = 0.10                 # loss limit for one calendar year, all accounts
                                        # together; `plan` needs it set; NO_LIMIT ("none"
                                        # in the file): none, each group has its own
    federal_income: float = 0.24        # interest, short-term gains, non-qualified dividends
    federal_gains: float = 0.15         # long-term gains, qualified dividends
    state: float = 0.05                 # all income except US Treasury interest
    surtax: bool = False                # 3.8% net investment income tax
    withdrawal_tax: float | None = None  # traditional accounts; None -> income + state
    inflation: float = 0.025
    horizon_years: int = 5              # what-if's simulation horizon
    expected_returns: dict[str, float] = field(
        default_factory=lambda: dict(DEFAULT_EXPECTED_RETURNS))
    company_warning: float = 0.10       # warn when one company is over this share of your money
    company_cap: float | None = None    # planner: no company above this share of your money
    unrealised_gains_tax: bool = False  # deduct tax on taxable gains from "your money"
    international_qualified: float = 0.70  # share of foreign dividends that are qualified
    international_share: float | None = None  # planner: part of your stocks kept in
                                              # international stocks (+-5 points); None: today's
    near_term_accounts: list[str] | None = None  # planner: accounts whose money you may need
                                                 # soon; None: every taxable account; []: none
    near_term_limit: float | None = None    # planner: the most those accounts may lose together
                                            # in a calendar year; None ("same as all
                                            # accounts" in the file): the same as limit;
                                            # NO_LIMIT ("none" in the file): no limit of their own
    retirement_accounts: list[str] | None = None  # planner: accounts whose money is for
                                                  # later; None: every account that isn't
                                                  # taxable or under the taxable limit
    retirement_limit: float | None = None   # planner: the most those accounts may lose
                                            # together in a calendar year; None (left out)
                                            # or NO_LIMIT ("none"): no limit of their own
    # plan: the limits each table compares before `plan` asks for that limit (the
    # file's own limit and none are added)
    limit_table: Ladder = DEFAULT_LADDERS["limit_table"]
    retirement_table: Ladder = DEFAULT_LADDERS["retirement_table"]
    near_term_table: Ladder = DEFAULT_LADDERS["near_term_table"]
    # plan: the stock returns its simulation of other limits tries; () for none
    simulated_returns: tuple[StockReturn, ...] = DEFAULT_SIMULATED_RETURNS

    def __post_init__(self):
        if self.withdrawal_tax is None:
            self.withdrawal_tax = self.federal_income + self.state


@dataclass
class Lot:
    date: _dt.date
    shares: float
    cost: float                         # total dollars paid for these shares


@dataclass
class Holding:
    symbol: str
    shares: float | None = None
    value: float | None = None          # instead of shares, e.g. cash or a fund with no ticker
    price: float | None = None          # overrides today's Yahoo price
    lots: list[Lot] = field(default_factory=list)
    proxy: str | None = None            # a public fund that stands in for this one
    yield_: float | None = None         # overrides Yahoo's yield
    cap_gain_payout: float | None = None
    state_tax_free: bool | None = None  # overrides the Treasury detection


@dataclass
class Account:
    name: str
    type: str
    holdings: list[Holding] = field(default_factory=list)
    menu: list[str] = field(default_factory=list)
    contributions: list[dict[str, Any]] = field(default_factory=list)
    reinvest_dividends: list[str] = field(default_factory=list)
    recent_buys: list[dict[str, Any]] = field(default_factory=list)
    employer_plan: bool = False         # a 401(k), 403(b), 457 or TSP: buys only from a menu

    @property
    def taxable(self) -> bool:
        return self.type == "taxable"


@dataclass
class Household:
    settings: Settings
    accounts: list[Account]
    keep: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)   # found while reading the file
    source: str | None = None
    limit_given: bool = False           # the file (or --limit) set the all-accounts
                                        # loss limit, a number or "none"
    # the settings the file sets (Settings' field names); not compared, since a
    # setting written out as its default makes the same household
    settings_given: frozenset[str] = field(default=frozenset(), compare=False)


def near_term_names(s: Settings, accounts: list[Account]) -> list[str]:
    """The accounts under the taxable accounts' limit, in the file's order: every
    taxable account, unless the file lists others."""
    want = ([a.name for a in accounts if a.taxable] if s.near_term_accounts is None
            else s.near_term_accounts)
    return [a.name for a in accounts if a.name in set(want)]


def retirement_names(s: Settings, accounts: list[Account]) -> list[str]:
    """The accounts under the retirement accounts' limit, in the file's order: every
    account that isn't taxable and isn't under the taxable accounts' limit (IRAs,
    401(k)s, Roth accounts, HSAs), unless the file lists others."""
    if s.retirement_accounts is None:
        near = set(near_term_names(s, accounts))
        want = [a.name for a in accounts if not a.taxable and a.name not in near]
    else:
        want = s.retirement_accounts
    return [a.name for a in accounts if a.name in set(want)]


# --------------------------------------------------------------------------
# reading
# --------------------------------------------------------------------------
# The names in the file, each saying what it is.  The code works with the short
# names on the left, which older files used and which are still read.
SETTING_NAMES = {
    "limit": "max_loss_in_one_year_all_accounts",
    "retirement_limit": "max_loss_in_one_year_retirement_accounts",
    "retirement_accounts": "retirement_accounts_limit_applies_to",
    "near_term_limit": "max_loss_in_one_year_taxable_accounts",
    "near_term_accounts": "taxable_accounts_limit_applies_to",
    "limit_table": "loss_limits_to_compare_all_accounts",
    "retirement_table": "loss_limits_to_compare_retirement_accounts",
    "near_term_table": "loss_limits_to_compare_taxable_accounts",
    "simulated_returns": "stock_returns_to_simulate",
    "federal_income": "federal_income_tax_bracket",
    "federal_gains": "federal_long_term_capital_gains_tax_rate",
    "state": "state_income_tax_rate",
    "surtax": "pays_net_investment_income_tax",
    "withdrawal_tax": "tax_rate_on_traditional_ira_and_401k_withdrawals",
    "international_qualified": "share_of_foreign_dividends_that_are_qualified",
    "unrealised_gains_tax": "count_taxable_accounts_after_tax_on_gains",
    "inflation": "expected_inflation_per_year",
    "expected_returns": "expected_yearly_returns_before_inflation",
    "company_warning": "warn_if_one_company_is_over",
    "company_cap": "plan_limit_per_company",
    "international_share": "target_international_share_of_stocks",
    "horizon_years": "horizon_years_for_whatif_checks",
}
TOP_NAMES = {"keep": "holdings_to_keep"}
ACCOUNT_NAMES = {"menu": "funds_available_to_buy",
                 "reinvest_dividends": "dividends_reinvested_for",
                 "recent_buys": "purchases_in_the_last_30_days"}
HOLDING_NAMES = {"value": "total_value", "price": "price_per_share", "lots": "purchases",
                 "proxy": "similar_public_fund", "yield": "yearly_yield",
                 "cap_gain_payout": "yearly_capital_gains_payout",
                 "state_tax_free": "exempt_from_state_tax"}
PURCHASE_NAMES = {"cost": "total_cost"}
CONTRIBUTION_NAMES = {"amount": "dollars_each_time", "every": "how_often"}
KEEP_NAMES = {"at_least": "keep_at_least_dollars"}
# words the file may use instead of a number
ALL_TAXABLE = "all taxable accounts"        # taxable_accounts_limit_applies_to
ALL_RETIREMENT = "all retirement accounts"  # retirement_accounts_limit_applies_to
# the loss limits that may be "none", and what "none" means for each
NONE_MEANS = {"limit": "no limit for all accounts together",
              "near_term_limit": "no limit of their own",
              "retirement_limit": "no limit of their own"}
SAME_AS_TODAY = "same as today"             # target_international_share_of_stocks
SAME_AS_ALL = "same as all accounts"        # max_loss_in_one_year_taxable_accounts
HOW_OFTEN = {"monthly": "month", "month": "month", "yearly": "year", "annually": "year",
             "year": "year", "quarterly": "quarter", "quarter": "quarter",
             "weekly": "week", "week": "week", "every paycheck": "paycheck",
             "paycheck": "paycheck"}

_SETTING_KEYS = {f for f in Settings.__dataclass_fields__}
_HOLDING_KEYS = {"symbol", "shares", "value", "price", "lots", "proxy", "yield",
                 "cap_gain_payout", "state_tax_free"}
_ACCOUNT_KEYS = {"name", "type", "holdings", "menu", "contributions",
                 "reinvest_dividends", "recent_buys"}


def _read_names(d: dict, names: dict[str, str], where: str,
                problems: list[str]) -> tuple[dict, dict[str, str]]:
    """``d`` with the file's names turned into the code's short ones, and each
    key's name as the file wrote it, for messages.  The short names themselves
    (older files) are read as they are; giving both is a problem."""
    short = {long: s for s, long in names.items()}
    out: dict = {}
    written: dict[str, str] = {}
    for k, v in d.items():
        key = short.get(k, k)
        if key in out:
            problems.append(f"{where}: '{written[key]}' and '{k}' are the same thing; "
                            f"keep one")
            continue
        out[key], written[key] = v, k
    return out, written


def _clean(d: dict) -> dict:
    return {k: v for k, v in d.items() if not str(k).startswith("_")}


def _is_percent(v) -> bool:
    return isinstance(v, str) and v.strip().endswith("%")


def _number(v, what: str, problems: list[str], *, minimum: float | None = 0.0):
    """A number; text such as "15%" is read as 0.15."""
    if v is None:
        return None
    try:
        x = float(v.strip()[:-1]) / 100 if _is_percent(v) else float(v)
    except (TypeError, ValueError):
        problems.append(f"{what}: '{v}' is not a number")
        return None
    if minimum is not None and x < minimum:
        problems.append(f"{what}: {v if _is_percent(v) else f'{x:g}'} is below "
                        f"{f'{minimum:.0%}' if _is_percent(v) else f'{minimum:g}'}")
        return None
    return x


def _too_big(v, x: float, what: str, example: str = "15%") -> str:
    """The problem with a share over 100%: a slip if it was written with %, else
    most likely a percent written as a plain number."""
    if _is_percent(v):
        return f"{what}: {v.strip()} is more than 100%"
    return f'{what}: {x:g} looks like a percent; write {example} as "{example}"'


def _yes_no(v, what: str, problems: list[str]) -> bool | None:
    """true/false (or yes/no); null is the same as leaving the key out."""
    if v is None:
        return None
    if isinstance(v, bool):
        return v
    word = str(v).strip().lower()
    if word in ("true", "yes", "1"):
        return True
    if word in ("false", "no", "0"):
        return False
    problems.append(f"{what}: '{v}' is not true or false")
    return None


def _date(v, what: str, problems: list[str], today: _dt.date):
    try:
        d = _dt.date.fromisoformat(str(v))
    except ValueError:
        problems.append(f"{what}: date '{v}' is not YYYY-MM-DD")
        return None
    if d > today:
        problems.append(f"{what}: date {d} is in the future")
        return None
    return d


def account_type(raw: str) -> str | None:
    t = str(raw or "").strip().lower()
    t = TYPE_ALIASES.get(t, TYPE_ALIASES.get(t.replace(" ", "_"), t))
    return t if t in ACCOUNT_TYPES else None


def employer_plan(raw_type: str, name: str) -> bool:
    """A 401(k), 403(b), 457 or TSP: from its type, or from its name when the type
    doesn't say (traditional, roth).  An IRA type, or a name that also says IRA or
    rollover, is an IRA, which can buy almost any fund."""
    t = str(raw_type or "").strip().lower()
    if t in EMPLOYER_TYPES or t.replace(" ", "_") in EMPLOYER_TYPES:
        return True
    if t in IRA_TYPES or t.replace(" ", "_") in IRA_TYPES:
        return False
    name = name or ""
    return bool(_EMPLOYER_NAME.search(name)) and not _IRA_NAME.search(name)


def parse(data: dict, *, today: _dt.date | None = None, source: str | None = None) -> Household:
    """Build a Household from the parsed JSON; raise InputError listing every problem."""
    today = today or _dt.date.today()
    problems: list[str] = []
    warnings: list[str] = []
    data, top_written = _read_names(_clean(data or {}), TOP_NAMES, "the file", problems)

    raw_s, written = _read_names(_clean(data.get("settings") or {}), SETTING_NAMES,
                                 "settings", problems)

    def setting(k: str) -> str:
        """A setting as messages name it: the way the file wrote it."""
        return "settings." + (written.get(k) or SETTING_NAMES.get(k, k))

    for k in sorted(set(raw_s) - _SETTING_KEYS):
        warnings.append(f"settings: \"{k}\" isn't a setting this tool knows, so it is ignored.")
    s_kwargs: dict[str, Any] = {}
    for k in _SETTING_KEYS & set(raw_s):
        v = raw_s[k]
        word = v.strip().lower() if isinstance(v, str) else None
        if v is None:
            # null: the default, except that the company cap can be switched off
            # (international_share's default is null: keep today's share)
            if k in ("international_share", "company_cap"):
                s_kwargs[k] = None
            continue
        if k in ("surtax", "unrealised_gains_tax"):
            yes = _yes_no(v, setting(k), problems)
            if yes is not None:
                s_kwargs[k] = yes
        elif k in ("near_term_accounts", "retirement_accounts"):
            every, example = ((ALL_TAXABLE, '["Brokerage"]') if k == "near_term_accounts"
                              else (ALL_RETIREMENT, '["401(k)"]'))
            if word == every:
                continue                                # the default
            if isinstance(v, list):
                s_kwargs[k] = [str(x).strip() for x in v]
            else:
                problems.append(f'{setting(k)}: give "{every}", a list of account '
                                f'names such as {example}, or [] for none')
        elif k in DEFAULT_LADDERS:
            try:
                s_kwargs[k] = parse_ladder(v)
            except ValueError as exc:
                problems.append(f"{setting(k)}: {exc}")
        elif k == "simulated_returns":
            try:
                s_kwargs[k] = parse_simulated_returns(v)
            except ValueError as exc:
                problems.append(f"{setting(k)}: {exc}")
        elif word == SAME_AS_ALL and k == "near_term_limit":
            s_kwargs[k] = None                      # follows the household's limit
        elif word == "none" and k in NONE_MEANS:
            s_kwargs[k] = NO_LIMIT                  # a loss limit: none
        elif word == "none" and k == "company_cap":
            s_kwargs[k] = None
        elif word == SAME_AS_TODAY and k == "international_share":
            s_kwargs[k] = None
        elif k == "expected_returns":
            er = dict(DEFAULT_EXPECTED_RETURNS)
            for kk, vv in _clean(v or {}).items():
                x = _number(vv, f"{setting(k)}.{kk}", problems, minimum=-1)
                if x is not None:
                    er[kk] = x
            s_kwargs[k] = er
        elif k == "horizon_years":
            x = _number(v, setting(k), problems, minimum=1)
            if x is not None:
                s_kwargs[k] = int(x)
        else:
            x = _number(v, setting(k), problems)
            if x is None:
                continue
            pct = _is_percent(v)
            # 1 is all of it for international_share, but elsewhere it looks like
            # 1%; "100%" is written on purpose, and allowed where all of it makes
            # sense (UP_TO_ALL)
            top = 1.0 if k == "international_share" or (pct and k in UP_TO_ALL) else 1.0 - 1e-12
            if x <= top:
                s_kwargs[k] = x
            elif pct and x <= 1.0:
                problems.append(f"{setting(k)}: must be below 100%"
                                + (f'; write "none" for {NONE_MEANS[k]}'
                                   if k in NONE_MEANS else ""))
            else:
                problems.append(_too_big(v, x, setting(k))
                                + (f', or "none" for {NONE_MEANS[k]}'
                                   if k in NONE_MEANS and not pct else ""))
    settings = Settings(**s_kwargs)

    accounts: list[Account] = []
    names: set[str] = set()
    raw_accounts = data.get("accounts") or []
    if not raw_accounts:
        problems.append("no accounts in the file")
    for i, ra in enumerate(raw_accounts):
        ra = _clean(ra or {})
        name = str(ra.get("name") or "").strip() or f"Account {i + 1}"
        where = f"account '{name}'"
        ra, a_written = _read_names(ra, ACCOUNT_NAMES, where, problems)
        for k in sorted(set(ra) - _ACCOUNT_KEYS):
            warnings.append(f"{where}: \"{k}\" isn't a key this tool knows, so it is ignored.")
        if name in names:
            problems.append(f"{where}: two accounts have this name")
        names.add(name)
        atype = account_type(ra.get("type"))
        if atype is None:
            problems.append(f"{where}: type '{ra.get('type')}' is not an account type; "
                            f"use taxable, ira, roth_ira, 401k, roth_401k, 403b, 457, tsp, "
                            f"sep_ira, simple_ira or hsa")
            atype = "taxable"
        acct = Account(
            name=name, type=atype, employer_plan=employer_plan(ra.get("type"), name),
            menu=[str(x).strip().upper() for x in ra.get("menu") or []],
            reinvest_dividends=[str(x).strip().upper() for x in ra.get("reinvest_dividends") or []],
        )
        seen: set[str] = set()
        for rh in ra.get("holdings") or []:
            h = _holding(_clean(rh or {}), where, acct, problems, warnings, today)
            if h is None:
                continue
            if h.symbol in seen:
                problems.append(f"{where}: {h.symbol} is listed twice; "
                                f"put all its purchases under one holding")
            seen.add(h.symbol)
            acct.holdings.append(h)
        for rc in ra.get("contributions") or []:
            rc, c_written = _read_names(_clean(rc or {}), CONTRIBUTION_NAMES,
                                        f"{where} contribution", problems)
            sym = str(rc.get("symbol") or "").strip().upper()
            amt = _number(rc.get("amount"), f"{where} contribution", problems)
            if not sym or amt is None:
                problems.append(f"{where}: each contribution needs a symbol and "
                                f"{c_written.get('amount', CONTRIBUTION_NAMES['amount'])}")
                continue
            how = str(rc.get("every") or "monthly").strip().lower()
            every = HOW_OFTEN.get(how)
            if every is None:
                warnings.append(f"{where}: the contribution's "
                                f"\"{c_written.get('every', CONTRIBUTION_NAMES['every'])}\" is "
                                f"\"{how}\", which this tool doesn't recognise, so it is read "
                                f"as monthly.")
                every = "month"
            acct.contributions.append({"symbol": sym, "amount": amt, "every": every})
            if acct.menu and sym not in acct.menu:
                warnings.append(f"{where}: the contribution goes to {sym}, which isn't listed "
                                f"in \"{a_written.get('menu', ACCOUNT_NAMES['menu'])}\".")
        for rb in ra.get("recent_buys") or []:
            rb = _clean(rb or {})
            sym = str(rb.get("symbol") or "").strip().upper()
            d = _date(rb.get("date"), f"{where} recent buy of {sym}", problems, today)
            sh = _number(rb.get("shares"), f"{where} recent buy of {sym}", problems)
            if sym and d is not None:
                acct.recent_buys.append({"symbol": sym, "date": d, "shares": sh})
        accounts.append(acct)

    for k in ("near_term_accounts", "retirement_accounts"):
        for n in getattr(settings, k) or []:
            if n not in names:
                problems.append(f"{setting(k)}: no account named '{n}'")
    both = [n for n in retirement_names(settings, accounts)
            if n in near_term_names(settings, accounts)]
    if both and (settings.retirement_limit or NO_LIMIT) < NO_LIMIT:
        warnings.append(f"settings: {', '.join(both)} {'is' if len(both) == 1 else 'are'} "
                        f"listed under both {setting('near_term_accounts')} and "
                        f"{setting('retirement_accounts')}, so both limits apply.")

    keep_name = top_written.get("keep", TOP_NAMES["keep"])
    keep: list[dict[str, Any]] = []
    for rk in data.get("keep") or []:
        rk, _ = _read_names(_clean(rk or {}), KEEP_NAMES, keep_name, problems)
        acct_name, sym = str(rk.get("account") or ""), str(rk.get("symbol") or "").upper()
        amt = _number(rk.get("at_least", 0), f"{keep_name} {acct_name}/{sym}", problems)
        acct = next((a for a in accounts if a.name == acct_name), None)
        if acct is None:
            problems.append(f"{keep_name}: no account named '{acct_name}'")
            continue
        if not any(h.symbol == sym for h in acct.holdings):
            warnings.append(f"{keep_name}: {sym} isn't held in \"{acct_name}\".")
        keep.append({"account": acct_name, "symbol": sym, "at_least": amt or 0.0})

    if problems:
        raise InputError(problems)
    return Household(settings=settings, accounts=accounts, keep=keep,
                     warnings=warnings, source=source, limit_given="limit" in s_kwargs,
                     settings_given=frozenset(s_kwargs))


def _holding(rh: dict, where: str, acct: Account, problems: list[str],
             warnings: list[str], today: _dt.date) -> Holding | None:
    sym = str(rh.get("symbol") or "").strip().upper()
    if not sym:
        problems.append(f"{where}: a holding has no symbol")
        return None
    what = f"{where} {sym}"
    rh, written = _read_names(rh, HOLDING_NAMES, what, problems)

    def name(k: str) -> str:
        """A key as messages name it: the way the file wrote it."""
        return written.get(k) or HOLDING_NAMES.get(k, k)

    for k in sorted(set(rh) - _HOLDING_KEYS):
        warnings.append(f"{what}: \"{k}\" isn't a key this tool knows, so it is ignored.")
    h = Holding(
        symbol=sym,
        shares=_number(rh.get("shares"), f"{what} shares", problems),
        value=_number(rh.get("value"), f"{what} {name('value')}", problems),
        price=_number(rh.get("price"), f"{what} {name('price')}", problems),
        proxy=(str(rh["proxy"]).strip().upper() if rh.get("proxy") else None),
        yield_=_number(rh.get("yield"), f"{what} {name('yield')}", problems),
        cap_gain_payout=_number(rh.get("cap_gain_payout"), f"{what} {name('cap_gain_payout')}",
                                problems),
        state_tax_free=(_yes_no(rh["state_tax_free"], f"{what} {name('state_tax_free')}",
                                problems) if "state_tax_free" in rh else None),
    )
    for x, k in ((h.yield_, "yield"), (h.cap_gain_payout, "cap_gain_payout")):
        if x is not None and (x > 1 if _is_percent(rh[k]) else x >= 1):
            problems.append(_too_big(rh[k], x, f"{what} {name(k)}", "4.1%"))
    for i, rl in enumerate(rh.get("lots") or []):
        lw = f"{what} purchase {i + 1}"
        rl, l_written = _read_names(_clean(rl or {}), PURCHASE_NAMES, lw, problems)
        cost_name = l_written.get("cost", PURCHASE_NAMES["cost"])
        if any(rl.get(k) is None for k in ("date", "shares", "cost")):
            problems.append(f"{lw}: needs date, shares and {cost_name}")
            continue
        d = _date(rl["date"], lw, problems, today)
        sh = _number(rl["shares"], f"{lw} shares", problems)
        cost = _number(rl["cost"], f"{lw} {cost_name}", problems)
        if sh is not None and sh <= 0:
            problems.append(f"{lw}: shares must be above 0")
            continue
        if d is not None and sh is not None and cost is not None:
            h.lots.append(Lot(date=d, shares=sh, cost=cost))
    if h.lots:
        total = sum(l.shares for l in h.lots)
        if h.shares is None:
            h.shares = total
        elif abs(total - h.shares) > SHARE_TOLERANCE * max(1.0, h.shares):
            problems.append(f"{what}: purchases add up to {total:,.4f} shares, "
                            f"the holding says {h.shares:,.4f}")
        if not acct.taxable:
            warnings.append(f"{what}: purchases are only used in taxable accounts, so the ones "
                            f"listed here are ignored.")
            h.lots = []
    if h.shares is None and h.value is None and sym not in CASH_SYMBOLS:
        problems.append(f"{what}: give shares, {name('lots')} or {name('value')}")
    if sym in CASH_SYMBOLS and h.value is None:
        if h.shares is not None:
            h.value = h.shares
        else:
            problems.append(f"{what}: give the cash amount as {name('value')}")
    return h


def load(path: str, *, today: _dt.date | None = None) -> Household:
    with open(path) as f:
        try:
            data = json.load(f)
        except json.JSONDecodeError as exc:
            raise InputError([f"{os.path.basename(path)} is not valid JSON: {exc}"]) from exc
    return parse(data, today=today, source=path)


# --------------------------------------------------------------------------
# template
# --------------------------------------------------------------------------
def _pct(x: float) -> str:
    return f"{x * 100:g}%"


# Every setting but the what-if checks' horizon, so that nothing the plan or the
# check uses is hidden.  That includes all three loss limits, on purpose: the file
# shows them, `plan` still asks for the ones in use in a terminal and prints the
# ones it plans with, and a file without the all-accounts line still stops with
# "set your loss limit first".  The template gives the retirement accounts and the
# taxable accounts a limit each and the household none: the two hold money for
# different times, so each gets its own limit, and neither moves when the other
# changes.  A number for all accounts together (and "none" for the other two) plans
# the household as one pool instead.
_DEFAULTS = Settings()
TEMPLATE: dict[str, Any] = {
    "settings": {
        "max_loss_in_one_year_all_accounts": "none",
        "max_loss_in_one_year_retirement_accounts": _pct(_DEFAULTS.limit),
        "retirement_accounts_limit_applies_to": ALL_RETIREMENT,
        "max_loss_in_one_year_taxable_accounts": _pct(_DEFAULTS.limit),
        "taxable_accounts_limit_applies_to": ALL_TAXABLE,
        "loss_limits_to_compare_all_accounts": _DEFAULTS.limit_table.text(),
        "loss_limits_to_compare_retirement_accounts": _DEFAULTS.retirement_table.text(),
        "loss_limits_to_compare_taxable_accounts": _DEFAULTS.near_term_table.text(),
        "stock_returns_to_simulate": [c.text() for c in _DEFAULTS.simulated_returns],
        "federal_income_tax_bracket": _pct(_DEFAULTS.federal_income),
        "federal_long_term_capital_gains_tax_rate": _pct(_DEFAULTS.federal_gains),
        "state_income_tax_rate": _pct(_DEFAULTS.state),
        "pays_net_investment_income_tax": False,
        "tax_rate_on_traditional_ira_and_401k_withdrawals": _pct(_DEFAULTS.withdrawal_tax),
        "share_of_foreign_dividends_that_are_qualified":
            _pct(_DEFAULTS.international_qualified),
        "count_taxable_accounts_after_tax_on_gains": False,
        "expected_inflation_per_year": _pct(_DEFAULTS.inflation),
        "expected_yearly_returns_before_inflation":
            {k: _pct(v) for k, v in DEFAULT_EXPECTED_RETURNS.items()},
        "warn_if_one_company_is_over": _pct(_DEFAULTS.company_warning),
        "plan_limit_per_company": "none",
        "target_international_share_of_stocks": SAME_AS_TODAY,
    },
    "accounts": [
        {"name": "Brokerage", "type": "taxable",
         "holdings": [
             {"symbol": "VTI",
              "purchases": [{"date": "2019-03-01", "shares": 100, "total_cost": 14800}]},
             {"symbol": "VUSXX", "shares": 20000},
             {"symbol": "CASH", "total_value": 1500}],
         "dividends_reinvested_for": ["VTI"]},
        {"name": "401(k)", "type": "401k",
         "holdings": [
             {"symbol": "VFIAX", "shares": 300},
             {"symbol": "STABLE VALUE", "total_value": 25000, "similar_public_fund": "SHV"}],
         "funds_available_to_buy": ["VFIAX", "VBTLX", "VTIAX", "STABLE VALUE"],
         "contributions": [{"symbol": "VFIAX", "dollars_each_time": 1000,
                            "how_often": "monthly"}]},
        {"name": "Roth IRA", "type": "roth_ira",
         "holdings": [{"symbol": "QQQ", "shares": 50}],
         "purchases_in_the_last_30_days": []},
    ],
    "holdings_to_keep": [
        {"account": "Brokerage", "symbol": "VUSXX", "keep_at_least_dollars": 20000}],
}


def write_template(path: str) -> str:
    if os.path.exists(path):
        raise FileExistsError(f"{path} already exists; not overwriting it")
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w") as f:
        json.dump(TEMPLATE, f, indent=2)
        f.write("\n")
    return path
