"""Ballpark tax arithmetic: rates by kind of income, yearly tax on a taxable
holding, tax on selling a purchase, and returns after tax and inflation.

With the default settings (federal 24% / 15%, state 5%):
  qualified dividends and long-term gains  15% + 5% = 20%
  interest and short-term gains            24% + 5% = 29%
  US Treasury interest                     24% (no state tax)
  muni interest                            5% (state only)
The 3.8% surtax is added to every kind except muni interest when it is on.
"""
from __future__ import annotations

import datetime as _dt

from .classify import RETURN_KEY, Recognition
from .schema import Lot, Settings

SURTAX = 0.038
LOSS_OFFSET = 3000.0        # a year's net capital loss that can reduce other income


def rates(s: Settings) -> dict[str, float]:
    sur = SURTAX if s.surtax else 0.0
    return {
        "qualified": s.federal_gains + s.state + sur,
        "ordinary": s.federal_income + s.state + sur,
        "treasury": s.federal_income + sur,
        "muni": s.state,
        "long_term": s.federal_gains + s.state + sur,
        "short_term": s.federal_income + s.state + sur,
    }


def income_rate(r: Recognition, s: Settings) -> float:
    """The blended rate on this holding's yield."""
    rt = rates(s)
    return sum(share * rt[kind] for kind, share in r.income.items())


def yearly_tax(r: Recognition, value: float, s: Settings) -> dict[str, float]:
    """Tax a taxable account pays each year on this holding's payouts."""
    rt = rates(s)
    on_income = value * r.yield_ * income_rate(r, s)
    on_payouts = value * r.cap_gain_payout * rt["long_term"]
    return {"on_income": on_income, "on_payouts": on_payouts, "total": on_income + on_payouts}


def expected_return(r: Recognition, s: Settings) -> float:
    """Ballpark yearly return.  Bonds and cash earn their yield: today's market
    yield for the kinds of fund rates.py describes, else what the fund paid over the
    past year (Yahoo) or your setting.  Everything else earns the ballpark return for
    its class."""
    if r.split and r.split.keys() <= {"bonds", "cash"} and r.yield_ > 0:
        return r.yield_
    er = s.expected_returns
    return sum(f * er.get(RETURN_KEY[g], er.get("other", 0.05)) for g, f in r.split.items())


def after_tax(r: Recognition, s: Settings) -> dict[str, float]:
    """Expected return after the yearly tax (taxable) or untaxed (tax-free),
    and both after inflation.  In a traditional account the withdrawal tax
    applies to the whole balance, so the money still grows at the full rate."""
    exp = expected_return(r, s)
    drag = r.yield_ * income_rate(r, s) + r.cap_gain_payout * rates(s)["long_term"]
    return {"expected": exp, "taxable_after_tax": exp - drag,
            "taxable_real": exp - drag - s.inflation, "tax_free_real": exp - s.inflation,
            "drag": drag}


def lot_gain(lot: Lot, price: float, today: _dt.date, s: Settings) -> dict[str, float | bool | str]:
    """Gain or loss if this purchase were sold today, and the tax on it."""
    gain = lot.shares * price - lot.cost
    try:                                   # held more than one year
        becomes_long = lot.date.replace(year=lot.date.year + 1) + _dt.timedelta(days=1)
    except ValueError:                     # bought on 29 February
        becomes_long = _dt.date(lot.date.year + 1, 3, 1) + _dt.timedelta(days=1)
    long_term = today >= becomes_long
    rate = rates(s)["long_term" if long_term else "short_term"]
    return {"gain": gain, "long_term": long_term, "rate": rate, "tax": gain * rate,
            "long_term_from": becomes_long.isoformat()}


def net_sale_tax(taxes: list[float], s: Settings) -> float:
    """Tax for one year in which purchases with these taxes are all sold.
    Gains and losses net against each other.  A net loss saves tax on at most
    $3,000 of other income; the rest carries forward and isn't counted here."""
    return max(sum(taxes), -LOSS_OFFSET * rates(s)["ordinary"])
