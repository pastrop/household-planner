"""What the other loss limits would give over the years: a simulation.

The plan's tables of other limits show each limit's plan in the worst past year.
``simulate`` runs every row's holdings through the same 10,000 ten-year paths and
compares each row with your plan, in dollars, after 1, 3, 5 and 10 years. It also
measures the maximum drawdown of the group's money, at year-ends.

- Paths: a stationary bootstrap of the years in Damodaran's yearly table since 1928
  (history.py). After each year a block of consecutive years ends with probability
  1/5, so blocks are 5 years long on average and periods like 1929-1932 and
  2000-2002 stay together. After the last year a block goes on at the first, so
  every year is drawn equally often. Every row uses the same paths, so rows differ
  only by their holdings.
- Stocks: every holding that isn't cash or bonds follows the S&P 500. Each column
  multiplies every year's growth by one number, so good and bad years keep their
  pattern and only the level moves:
  - "history" leaves the years as they were;
  - a rate such as 12% sets the median compound annual growth rate over 10 years
    to 12%;
  - "4% to 14%" gives each path its own rate, drawn from a uniform distribution
    over that range;
  - "same as the planner" sets the arithmetic mean of single-year returns to the
    planner's stock return.
- A single company's stock also swings on its own. Each year it gets one of its
  past yearly gaps to SPY, with its past lead removed, so that its mean yearly
  return is the S&P 500's.
- Bonds: a mix fitted to AGG's 2004-2025 yearly returns (0.37 of the 10-year
  Treasury, 0.29 of Baa corporate bonds, 0.34 of T-bills), and AGG's own returns
  where Yahoo has them. They are shifted so that each bond fund's mean return is its
  yield today.
- Cash: either today's yield every year, or after the first year the T-bill rate of
  each year drawn. Each cash holding earns in proportion to what it pays now.
- Taxes, as the planner counts them:
  - in taxable accounts, the yearly tax on interest and dividends;
  - tax on gains not sold isn't subtracted;
  - each row starts after its trades, less the tax due now and the trading cost;
  - traditional accounts count after the withdrawal tax, as everywhere in the plan.
- No money is added or taken out.
"""
from __future__ import annotations

import datetime as _dt
import zlib
from typing import Any

import numpy as np
import pandas as pd

from . import tax as T
from .history import History

PATHS = 10_000
YEARS = 10
HORIZONS = (1, 3, 5, 10)
MEAN_RUN = 5                      # years; a run ends after each year with chance 1/5
SEED = 20261212                   # the same paths on every run
BOND_MIX = (("treasury", 0.37), ("baa", 0.29), ("bills", 0.34))   # fitted to AGG, 2004-2025
BOND_FUND = "AGG"
INDEX = "SPY"
MIN_OWN_YEARS = 5                 # a single stock needs this many years of its own
MIN_CLOSES = 100                  # daily closes a year needs to count
CASH_CASES = ("today", "bills")


def _pct_text(x: float) -> str:
    return f"{x * 100:g}%"


def yearly_returns(prices: pd.Series | None, last_year: int) -> dict[int, float]:
    """Calendar-year returns from daily closes: each full year up to ``last_year``
    with at least MIN_CLOSES closes (a series with holes gives no false returns)."""
    if prices is None:
        return {}
    prices = prices.dropna()
    if not len(prices):
        return {}
    by_year = prices.groupby(prices.index.year)
    ends, closes = by_year.last(), by_year.size()
    return {int(y): float(ends[y] / ends[y - 1] - 1) for y in ends.index
            if y - 1 in ends.index and y <= last_year and ends[y - 1] > 0
            and closes[y] >= MIN_CLOSES}


def run_paths(n_years: int, rng: np.random.Generator, paths: int) -> np.ndarray:
    """Which past year each simulated year is (an index into the history): runs of
    consecutive years, a new run after each year with chance 1/MEAN_RUN."""
    start = rng.integers(0, n_years, size=(paths, YEARS))
    new = rng.random((paths, YEARS)) < 1.0 / MEAN_RUN
    idx = np.empty((paths, YEARS), dtype=np.int64)
    idx[:, 0] = start[:, 0]
    for t in range(1, YEARS):
        idx[:, t] = np.where(new[:, t], start[:, t], (idx[:, t - 1] + 1) % n_years)
    return idx


def _middle(growth: np.ndarray) -> float:
    """The median compound annual growth rate, from each path's growth over YEARS years."""
    return float(np.median(growth) ** (1.0 / YEARS) - 1)


def _falls(v: np.ndarray) -> dict[str, float]:
    """The maximum drawdown, from a year-end high to a later year-end low, over the
    paths: its median and its 90th and 99th percentiles, in dollars and as a share of
    the high."""
    peak = np.maximum.accumulate(v, axis=1)
    drop = (peak - v).max(axis=1)
    share = ((peak - v) / np.where(peak > 0, peak, 1.0)).max(axis=1)
    return {"middle": float(np.median(drop)), "one_in_10": float(np.percentile(drop, 90)),
            "one_in_100": float(np.percentile(drop, 99)),
            "middle_share": float(np.median(share)),
            "one_in_10_share": float(np.percentile(share, 90)),
            "one_in_100_share": float(np.percentile(share, 99))}


def _spread(v: np.ndarray) -> dict[str, float]:
    """A plan's own money over the paths: the median, and the 10th ("bad") and 90th
    ("good") percentiles."""
    return {"median": float(np.median(v)), "bad": float(np.percentile(v, 10)),
            "good": float(np.percentile(v, 90))}


def _against(d: np.ndarray) -> dict[str, float]:
    """A row's money less your plan's, in each path."""
    return {"median": float(np.median(d)), "bad": float(np.percentile(d, 10)),
            "good": float(np.percentile(d, 90)), "behind": float(np.mean(d < -0.5))}


def _window_falls(stocks: np.ndarray) -> float:
    """The 90th percentile of the S&P 500's maximum drawdown within the actual 10-year
    periods."""
    out = []
    for i in range(len(stocks) - YEARS + 1):
        v = np.concatenate([[1.0], np.cumprod(1 + stocks[i:i + YEARS])])
        peak = np.maximum.accumulate(v)
        out.append(float(((peak - v) / peak).max()))
    return float(np.percentile(out, 90)) if out else float("nan")


def column_label(c, stocks_return: float) -> str:
    if c.kind == "planner":
        return f"Planner's {_pct_text(stocks_return)} (arithmetic mean)"
    if c.kind == "history":
        return "History"
    return c.text()


def simulate(tables: list[dict[str, Any]], assets: list, settings, *, history: History,
             market, today: _dt.date, cash_yield: float | None, cash_tax_rate: float,
             trade_cost: float, paths: int = PATHS, seed: int = SEED) -> dict[str, Any] | None:
    """``tables``: [{"key", "label", "accounts" (None: the household), "rows": [{"limit",
    "yours", "after": dollars per asset, "tax_now", "traded"}]}]; ``assets`` the
    planner's.  None when there is nothing to simulate."""
    columns = list(settings.simulated_returns)
    tables = [t for t in tables if t["rows"]]
    if not columns or not tables:
        return None
    er = settings.expected_returns
    n_hist = len(history.years)
    rng = np.random.default_rng(seed)
    idx = run_paths(n_hist, rng, paths)
    stocks_hist = np.asarray(history.stocks, dtype=float)
    base = stocks_hist[idx]
    m0 = _middle(np.prod(1 + base, axis=1))
    where_in_range = rng.uniform(0.0, 1.0, size=paths)

    # the holdings in any row, and the single companies among them
    used = sorted({j for t in tables for r in t["rows"]
                   for j, d in enumerate(r["after"]) if d > 0.5})
    singles = sorted({assets[j].symbol for j in used if assets[j].rec.kind == "stock"})
    last_full = today.year - 1
    try:
        px = market.prices([INDEX, BOND_FUND] + singles)
    except Exception:
        px = pd.DataFrame()

    def series(sym: str) -> pd.Series | None:
        return px[sym] if sym in getattr(px, "columns", ()) else None

    # bonds: the mix, with AGG's own years where there are any
    h = {"treasury": np.asarray(history.treasury, dtype=float),
         "baa": np.asarray(history.baa, dtype=float),
         "bills": np.asarray(history.bills, dtype=float)}
    bonds_hist = sum(w * h[k] for k, w in BOND_MIX)
    own_bond = yearly_returns(series(BOND_FUND), last_full)
    own_years = [y for y in history.years if y in own_bond]
    for i, y in enumerate(history.years):
        if y in own_bond:
            bonds_hist[i] = own_bond[y]
    bond_dev = bonds_hist[idx] - bonds_hist.mean()

    # a single company's own swings: its yearly gaps to SPY, its past lead removed
    index_years = yearly_returns(series(INDEX), last_full)
    swings: dict[str, np.ndarray] = {}
    single_info, as_index = [], []
    for sym in singles:
        own = yearly_returns(series(sym), last_full)
        yrs = sorted(set(own) & set(index_years))
        if len(yrs) < MIN_OWN_YEARS:
            as_index.append(sym)
            continue
        gaps = (np.log1p([own[y] for y in yrs]) - np.log1p([index_years[y] for y in yrs]))
        mult = np.exp(gaps - gaps.mean())
        mult = mult / mult.mean()                 # its mean year: the S&P 500's
        r = np.random.default_rng([seed, zlib.crc32(sym.encode())])
        swings[sym] = r.choice(mult, size=(paths, YEARS))
        single_info.append({"symbol": sym, "first": yrs[0], "last": yrs[-1],
                            "years": len(yrs), "lead": float(np.expm1(gaps.mean()))})

    ref = cash_yield if cash_yield and cash_yield > 0 else er.get("cash", 0.04)
    bills = h["bills"]
    cash_paths = {"today": np.full((paths, YEARS), ref),
                  "bills": np.concatenate([np.full((paths, 1), ref), bills[idx[:, 1:]]],
                                          axis=1)}

    def growth(j: int, stock: np.ndarray, cash: np.ndarray) -> np.ndarray:
        """Your money from $1 of asset j: at the start and the end of each year."""
        a = assets[j]
        sp = a.rec.split or {"other": 1.0}
        w_c, w_b = sp.get("cash", 0.0), sp.get("bonds", 0.0)
        w_s = max(0.0, 1.0 - w_c - w_b)
        if w_s < 1e-9 and a.rec.yield_ > 0:          # a cash or bond fund: its yield
            income = a.rec.yield_ * (w_b + w_c * cash / ref)
            ret = w_b * bond_dev + income
            tax = income * T.income_rate(a.rec, settings) if a.account.taxable else 0.0
        else:
            st = (1 + stock) * swings[a.symbol] - 1 if a.symbol in swings else stock
            ret = (w_s * st + w_b * (bond_dev + er.get("bonds", 0.045))
                   + w_c * er.get("cash", 0.04) * cash / ref)
            tax = T.after_tax(a.rec, settings)["drag"] if a.account.taxable else 0.0
        g = np.cumprod(np.maximum(1 + ret - tax, 0.0), axis=1)
        return a.factor * np.concatenate([np.ones((paths, 1)), g], axis=1)

    def owed_growth(cash: np.ndarray) -> np.ndarray:
        g = np.cumprod(1 + cash * (1 - cash_tax_rate), axis=1)
        return np.concatenate([np.ones((paths, 1)), g], axis=1)

    out_tables = []
    for t in tables:
        rows = [{"limit": r["limit"], "yours": r["yours"], "vs": {c: {} for c in CASH_CASES},
                 "money": {c: {} for c in CASH_CASES}, "falls": {}} for r in t["rows"]]
        out_tables.append({"key": t["key"], "label": t["label"], "accounts": t["accounts"],
                           "rows": rows})
    col_info = []
    for c in columns:
        if c.kind == "planner":
            k = np.full(paths, (1 + er.get("stocks", 0.07)) / (1 + stocks_hist.mean()))
        elif c.kind == "history":
            k = np.ones(paths)
        elif c.kind == "middle":
            k = np.full(paths, (1 + c.low) / (1 + m0))
        else:
            k = (1 + c.low + (c.high - c.low) * where_in_range) / (1 + m0)
        stock = (1 + base) * k[:, None] - 1
        key = c.text()
        grown = np.prod(1 + stock, axis=1)
        col_info.append({"key": key, "kind": c.kind,
                         "label": column_label(c, er.get("stocks", 0.07)),
                         "middle": _middle(grown),
                         # the 10th and 90th percentiles of the compound annual growth
                         # rate, and its mean over the paths
                         "low": float(np.percentile(grown, 10) ** (1.0 / YEARS) - 1),
                         "high": float(np.percentile(grown, 90) ** (1.0 / YEARS) - 1),
                         "mean": float(np.mean(grown ** (1.0 / YEARS) - 1)),
                         "average": float(stock.mean())})
        for case in CASH_CASES:
            cash = cash_paths[case]
            G = np.stack([growth(j, stock, cash) for j in used])        # assets x paths x years+1
            og = owed_growth(cash)
            for t, ot in zip(tables, out_tables):
                accounts = None if t["accounts"] is None else set(t["accounts"])
                mask = np.array([accounts is None or assets[j].account.name in accounts
                                 for j in used], dtype=float)
                group_taxable = accounts is None or any(
                    assets[j].account.taxable for j in used if assets[j].account.name in accounts)
                dollars = np.array([[r["after"][j] for j in used] for r in t["rows"]])
                owed = np.array([r["tax_now"] + trade_cost * r["traded"] for r in t["rows"]])
                whole = np.tensordot(dollars, G, axes=(1, 0)) - owed[:, None, None] * og
                yours = next((i for i, r in enumerate(t["rows"]) if r["yours"]), 0)
                for i, orow in enumerate(ot["rows"]):
                    orow["vs"][case][key] = {str(hh): _against(whole[i][:, hh] - whole[yours][:, hh])
                                             for hh in HORIZONS}
                    orow["money"][case][key] = {str(hh): _spread(whole[i][:, hh])
                                                for hh in HORIZONS}
                    orow["start"] = float(whole[i][0, 0])     # the same on every path
                    if case == "today":
                        grp = (np.tensordot(dollars[i] * mask, G, axes=(0, 0))
                               - (owed[i] * og if group_taxable else 0.0))
                        orow["falls"][key] = _falls(grp)
    index_paths = np.concatenate([np.ones((paths, 1)), np.cumprod(1 + base, axis=1)], axis=1)
    return {
        "paths": paths, "years": YEARS, "horizons": list(HORIZONS), "mean_run": MEAN_RUN,
        "history": {"first": history.years[0], "last": history.years[-1],
                    "stocks_compound": float(np.prod(1 + stocks_hist) ** (1 / n_hist) - 1),
                    "stocks_average": float(stocks_hist.mean()),
                    "bills_average": float(bills.mean())},
        "middle_history": m0, "cash_yield": ref, "columns": col_info,
        "cash_cases": list(CASH_CASES),
        "bonds": {"mix": dict(BOND_MIX),
                  "own_years": [own_years[0], own_years[-1]] if own_years else None},
        "single_stocks": single_info, "single_stocks_as_index": as_index,
        "index_falls": {"paths_one_in_10": _falls(index_paths)["one_in_10_share"],
                        "real_one_in_10": _window_falls(stocks_hist)},
        "tables": out_tables,
    }
