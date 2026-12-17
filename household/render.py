"""Write the household check as Markdown and JSON."""
from __future__ import annotations

import datetime as _dt
import json
import os
from typing import Any

from .check import STRESS_YEARS
from .classify import GROUP_TEXT
from .schema import NO_LIMIT

ACCOUNT_KIND = {"taxable": "a taxable account",
                "traditional": "a traditional account: tax is due when you withdraw",
                "roth": "a Roth account", "hsa": "a health savings account (HSA)"}
ACCOUNT_TYPE = {"taxable": "taxable", "traditional": "traditional", "roth": "Roth", "hsa": "HSA"}
YIELD_NOTE = {"Yahoo": "", "today's rates": " (today's yield)", "ballpark": " (a rough figure)",
              "your file": " (your setting)"}
KIND_NAME = {"etf": "ETF", "mutual_fund": "Mutual fund"}


def _lim(v: float) -> str:
    """0.15 -> '15%', 0.125 -> '12.5%'."""
    return f"{round(v * 100, 4):g}%"


def _and(items: list[str]) -> str:
    """'a', 'a and b', 'a, b and c'."""
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _and_comma(items: list[str]) -> str:
    """As _and, but with a comma before the last item when an item holds "and"
    itself: '10% for IRA and Roth, and 2% for Brokerage'."""
    if len(items) == 1 or not any(" and " in x for x in items):
        return _and(items)
    return ", ".join(items[:-1]) + ", and " + items[-1]


def money(x: float | None) -> str:
    if x is None:
        return "—"
    r = round(x)                    # whole dollars; a tiny negative is $0, not -$0
    return f"-${-r:,}" if r < 0 else f"${r:,}"


def pct(x: float | None, signed: bool = False, digits: int = 1) -> str:
    if x is None:
        return "—"
    return f"{x:+.{digits}%}" if signed else f"{x:.{digits}%}"


def price_str(x: float | None) -> str:
    return "—" if x is None else f"${x:,.2f}"


def _num(x: float | None) -> str:
    if x is None:
        return "—"
    return f"{x:,.4f}".rstrip("0").rstrip(".") if x != int(x) else f"{x:,.0f}"


def day_text(iso: str | None) -> str:
    """2026-12-09 -> 9 December 2026."""
    if not iso:
        return "an unknown day"
    d = _dt.date.fromisoformat(iso)
    return f"{d.day} {d.strftime('%B')} {d.year}"


def fund_yield_lines(rows: list[dict[str, Any]], treasury: dict[str, Any]) -> list[str]:
    """The "What cash and bond funds earn" section of the check and the plan.  Nothing
    when today's yields weren't looked up (fixed test data)."""
    if not rows or not (treasury.get("used") or treasury.get("note")):
        return []
    out = ["## What cash and bond funds earn", ""]
    if not treasury.get("used"):
        return out + [treasury["note"], ""]
    sp = treasury.get("corporate_spread")
    by_years = [v for _, v in treasury.get("corporate_spreads") or []]
    on = day_text(treasury.get("spread_as_of"))
    corporate = (f" On {on}, corporate bonds yielded {pct(min(by_years), digits=2)} to "
                 f"{pct(max(by_years), digits=2)} more than Treasuries that mature at the same "
                 f"time (ICE BofA US Corporate indexes, from FRED)." if by_years else
                 f" On {on}, corporate bonds yielded {pct(sp, digits=2)} more than Treasuries "
                 f"(ICE BofA US Corporate Index, from FRED)." if sp is not None else
                 " The extra yield of corporate bonds over Treasuries couldn't be downloaded "
                 "from FRED, so the funds that hold corporate bonds are expected to earn a "
                 "little less than they should.")
    out.append("The planner expects each cash and bond fund to earn what its bonds yield "
               "today, before tax. The table shows how that is worked out and, for "
               "comparison, what the fund paid out over the past year (Yahoo's figure). Past "
               "payouts trail behind when interest rates move, and they leave out what a "
               "fund's bonds gain in price as they come closer to maturity. The Treasury "
               f"yields are the US Treasury's for {day_text(treasury['as_of'])}." + corporate)
    out += ["", "| Fund | Expected to earn a year | How it is worked out | "
                "Paid out over the past year (Yahoo) |",
            "|---|---:|---|---:|"]
    for r in rows:
        if r["source"] == "today's rates":
            how = r["basis"]
        elif r["source"] == "your file":
            how = "Your setting: \"yearly_yield\" in your household file."
        elif r["source"] == "Yahoo":
            how = ("What it paid out over the past year, because Treasury yields don't "
                   "describe " + (f"{r['category']} funds." if r["category"] else
                                  "this fund."))
        else:
            how = "A rough figure, because Yahoo has none for this fund."
        out.append(f"| {r['symbol']} | {pct(r['yield'], digits=2)} | {how} | "
                   f"{pct(r['yahoo'], digits=2) if r['yahoo'] is not None else '—'} |")
    return out + [""]


def past_label(x: dict[str, Any]) -> str:
    """'Last 10 years (CAGR)', or 'Last 4.6 years (CAGR), since 3 May 2022'."""
    if x.get("full"):
        return f"Last {x['years']:.0f} years (CAGR)"
    return f"Last {x['years']:.1f} years (CAGR), since {day_text(x['start'])}"


def _split_and(split: dict[str, float]) -> str:
    """'54% US stocks, 36% international stocks, 8% bonds and 2% cash'."""
    parts = [f"{f:.0%} {GROUP_TEXT[g]}" for g, f in sorted(split.items(), key=lambda kv: -kv[1])
             if f >= 0.005]
    return _and(parts) if parts else "nothing"


def what_it_is(p: dict[str, Any]) -> str:
    """A holding's "What it is" cell: 'US company's stock (Technology)', 'ETF of bonds
    (Intermediate Core Bond)', 'Target-date or balanced fund: 54% US stocks, ...'."""
    kind, split = p["kind"], p.get("split") or {}
    if kind == "stock":
        where = "International" if "intl_stocks" in split else "US"
        text = f"{where} company's stock" + (f" ({p['sector']})" if p.get("sector") else "")
    elif kind == "money_market":
        text = "Money-market fund"
    elif kind == "cash":
        text = "Cash"
    elif kind == "unknown":
        text = "Not recognised"
    elif kind == "mix_fund":
        text = f"Target-date or balanced fund: {_split_and(split)}"
    elif len(split) == 1:
        g = next(iter(split))
        what = {"cash": "that counts as cash",
                "other": "that counts as \"Other\""}.get(g, f"of {GROUP_TEXT.get(g, g)}")
        text = (f"{KIND_NAME.get(kind, 'Fund')} {what}"
                + (f" ({p['category']})" if p.get("category") else ""))
    else:
        text = f"{KIND_NAME.get(kind, 'Fund')} of {_split_and(split)}"
    if p.get("described_by"):
        text += f"; described by {p['described_by']}, as it has no public ticker"
    return text


def years_notes(st: dict[str, Any], limit: float) -> list[str]:
    """Sentences on the past bad years: which aren't checked, and whether the others
    are within the limit.  For the report's summary and for what `check` prints."""
    limited = limit < NO_LIMIT
    out = []
    for y in st["years"]:
        if not y["judged"]:
            out.append(f"Price data covers only {pct(y['coverage'], digits=0)} of your money in "
                       f"{y['year']}, so that year's return is worked out from that part alone"
                       + (" and isn't checked against your limit." if limited else "."))
    judged = [y for y in st["years"] if y["judged"]]
    if limited and judged:
        bad = [y for y in judged if y["within"] is False]
        if bad:
            out.append(f"In {_and([str(y['year']) for y in bad])}, the loss is larger than your "
                       f"{_lim(limit)} limit.")
        else:
            who = ("Each of these years" if len(judged) == len(st["years"]) else
                   "The other year" if len(judged) == 1 else "Each of the other years")
            out.append(f"{who} is within your {_lim(limit)} limit.")
    return out


def daily_text(wi: dict[str, Any], limit: float, see: str | None = None) -> str | None:
    """'Based on daily prices in those years (see "Past bad years, with daily prices"
    below), the worst year is 2022, with a return of -1.0%. That is within your 15%
    limit.'  ``see``: where the report shows each year (none in the terminal).  None
    when the check didn't run."""
    lf = ((wi.get("result") or {}).get("loss_floor") or {}) if wi.get("performed") else {}
    if not lf.get("performed") or lf.get("worst_gross_annual_loss") is None:
        return None
    text = (f"Based on daily prices in those years{f' (see {see})' if see else ''}, the "
            f"worst year is {lf.get('worst_year')}, with a return of "
            f"{pct(lf['worst_gross_annual_loss'], True)}.")
    if limit < NO_LIMIT:
        text += (f" That is within your {_lim(limit)} limit." if lf.get("organic_pass")
                 else f" That is past your {_lim(limit)} limit.")
    return text


def group_daily_text(g: dict[str, Any]) -> tuple[str, str] | None:
    """('Taxable accounts (A and B), with daily prices', 'the worst year is 2008, with a
    return of -14.1%. That is past the 1% limit for these accounts.'): the label and
    the sentences, apart, since account names may hold any text.  None when the
    check didn't run."""
    wi = g.get("whatif") or {}
    lf = ((wi.get("result") or {}).get("loss_floor") or {}) if wi.get("performed") else {}
    if not lf.get("performed") or lf.get("worst_gross_annual_loss") is None:
        return None
    head = f"{GROUP_HEADS[g['kind']]} ({_and(g['accounts'])}), with daily prices"
    text = (f"the worst year is {lf.get('worst_year')}, with a return of "
            f"{pct(lf['worst_gross_annual_loss'], True)}.")
    if g.get("limit") is not None:
        text += (f" That is within the {_lim(g['limit'])} limit for these accounts."
                 if lf.get("organic_pass")
                 else f" That is past the {_lim(g['limit'])} limit for these accounts.")
    return head, text


SKIPPED = {"turned off (--no-whatif)": "you turned them off with --no-whatif",
           "no stress year had adequate data coverage to judge":
               "no past bad year has price data for enough of your money",
           "no allocations to check": "there was nothing to check",
           "no positive-weight holdings": "there was nothing to check"}


def _skipped(block: dict[str, Any]) -> str:
    """Why a what-if check didn't run, as the end of a sentence."""
    why = block.get("skipped_reason") or block.get("error") or "of an unknown problem"
    return SKIPPED.get(why, why)


def shares_text(alloc: dict[str, float]) -> str:
    """'VOO 50.0%, BND 20.0% and SHV under 0.1%': each holding's share."""
    return _and([f"{t} {pct(w) if w >= 0.0005 else 'under 0.1%'}"
                 for t, w in alloc.items() if w > 0])


def _stand_in_list(subs: list[dict[str, Any]]) -> str:
    """'SPY for VOO and SHV for VUSXX'."""
    return _and([f"{x['proxy']} for {x['original']}" for x in subs])


def _daily_years(push, lf: dict[str, Any], limit: float, *, level: str = "###",
                 whose: str = "your money", owner: str = "your") -> None:
    """The past bad years with daily prices (what-if's loss_floor).  ``whose``: what
    is checked ("your money", "this account"); ``owner``: whose limit ("your", "the")."""
    limited = limit < NO_LIMIT
    push(f"{level} Past bad years, with daily prices")
    push("")
    per_year = lf.get("per_year") or []
    if not lf.get("performed") or not per_year:
        push(f"This check didn't run, because {_skipped(lf)}.")
        push("")
        return
    its = "their" if whose.startswith("these ") else "its"
    push(f"The return of {whose} over each calendar year, with each holding's share kept the "
         f"same every day. \"Largest fall\" is the most {whose} fell during the year from {its} "
         f"highest point so far. A year in which price data covers less than 90% of {whose} "
         f"isn't counted.")
    push("")
    head = (f"| Year | Return | Largest fall within the year | {whose[0].upper() + whose[1:]} "
            f"with price data |")
    sep = "|---|---:|---:|---:|"
    if limited:
        head += f" Within {owner} {_lim(limit)} limit? |"
        sep += "---|"
    push(head)
    push(sep)
    for p in per_year:
        tr = p.get("gross_annual_return")
        if tr is None:
            push(f"| {p.get('year', '')} | no data | — | — |" + (" — |" if limited else ""))
            continue
        dd = p.get("gross_max_drawdown")
        cov = float(p.get("coverage_weight", 0) or 0)
        line = (f"| {p.get('year', '')} | {pct(tr, True)} | "
                f"{pct(dd) if isinstance(dd, (int, float)) else '—'} | {pct(cov, digits=0)} |")
        if limited:
            ok = "—" if not p.get("ok") else ("**no**" if p.get("breaches_cap") else "yes")
            line += f" {ok} |"
        push(line)
    push("")
    subs = lf.get("proxy_substitutions") or []
    if subs:
        push(f"Funds that stand in for holdings in this check: {_stand_in_list(subs)}.")
        push("")


def _simulation(push, risk: dict[str, Any], *, level: str = "###", whose: str = "your money",
                invested: str = "as it is invested now") -> None:
    """What-if's Monte Carlo risk profile (its risk_profile): a block bootstrap of
    actual daily returns, nothing scaled."""
    horizons = risk.get("horizons") or []
    yrs = [int(h.get("horizon_years", 0) or 0) for h in horizons]
    push(f"{level} Where {whose} might be after "
         + (_and([str(y) for y in yrs]) + (" year" if yrs == [1] else " years")
            if yrs else "the next years"))
    push("")
    if not risk.get("performed"):
        push(f"This check didn't run, because {_skipped(risk)}.")
        push("")
        return
    months = round((risk.get("block_days") or 126) / 21)
    text = (f"The what-if tool simulates {int(risk.get('n_sims') or 0):,} paths for {whose} "
            f"with a block bootstrap: each path joins blocks of about {months} months of actual "
            f"daily returns, picked at random between {day_text(risk.get('sample_start'))} and "
            f"{day_text(risk.get('sample_end'))}")
    if risk.get("includes_2008"):
        text += ", a period that includes the fall of 2008."
    else:
        lt = risk.get("limiting_ticker")
        text += (", a period that leaves out 2008"
                 + (f", because the price data of {lt} starts later" if lt else "")
                 + ". So the 5th and 1st percentiles below are probably too mild.")
    text += (f" Each holding's share of {whose} stays the same every day, and taxes and "
             f"trading costs are left out.")
    if risk.get("annualized_return") is not None:
        text += (f" Over that period, {whose}, {invested}, would have grown "
                 f"{pct(risk['annualized_return'])} a year"
                 + (f", with an annualized volatility (standard deviation) of "
                    f"{pct(risk['annualized_vol'])}" if risk.get("annualized_vol") else "")
                 + ".")
    subs = risk.get("proxy_substitutions") or []
    if subs:
        text += f" Funds that stand in for holdings: {_stand_in_list(subs)}."
    dropped = risk.get("dropped_tickers") or []
    cov = float(risk.get("coverage_weight", 0) or 0)
    if dropped:
        text += f" Left out, because they have no price data: {_and(dropped)}."
    elif cov < 0.995:
        text += (f" Holdings that are {pct(1 - cov, digits=0)} of {whose} are left out, "
                 f"because they have no price data.")
    push(text)
    push("")
    if not horizons:
        return
    push("| After | Median | Mean | Probability of ending with less than you started | 5th "
         "percentile | 1st percentile |")
    push("|---|---:|---:|---:|---:|---:|")
    for h, y in zip(horizons, yrs):
        push(f"| {y} year{'s' if y != 1 else ''} | {pct(h.get('median'), True)} | "
             f"{pct(h.get('mean'), True)} | {pct(h.get('prob_end_down'), digits=0)} | "
             f"{pct(h.get('bad_5th'), True)} | {pct(h.get('severe_1st'), True)} |")
    push("")
    push(f"Each number is the total change of {whose} over that time, not a yearly rate.")
    push("")


def _together(push, corr: dict[str, Any], *, level: str = "###",
              whose: str = "your holdings") -> None:
    push(f"{level} How closely {whose} move together")
    push("")
    if not corr.get("performed"):
        push(f"This check didn't run, because {_skipped(corr)}.")
        push("")
        return
    rep = float(corr.get("report_threshold", 0.5) or 0.5)
    high = float(corr.get("high_threshold", 0.85) or 0.85)
    text = (f"For each pair of holdings, the table shows how closely their daily returns moved "
            f"together from {day_text(corr.get('sample_start'))} to "
            f"{day_text(corr.get('sample_end'))}, as a number between -1.00 and 1.00. At 1.00, "
            f"the two always rose and fell together, in proportion; at -1.00, one always rose "
            f"when the other fell; at 0, one tells you nothing about the other. Pairs between "
            f"-{rep:.2f} and {rep:.2f} are left out. A pair at {high:.2f} or more is marked "
            f"\"nearly the same\": holding both is much like holding more of one.")
    dropped = corr.get("dropped_tickers") or []
    if dropped:
        text += f" Left out, because they have no price data: {_and(dropped)}."
    push(text)
    push("")
    pairs = corr.get("pairs") or []
    if not pairs:
        push(f"No pair of holdings is outside -{rep:.2f} to {rep:.2f}, so none of them move "
             f"closely together.")
        push("")
        return
    push("| Holdings | How closely they moved together | Note |")
    push("|---|---:|---|")
    for p in pairs:
        try:
            rho = f"{float(p.get('rho', 0)):+.2f}"
        except (TypeError, ValueError):
            rho = str(p.get("rho", ""))
        push(f"| {p.get('a', '')} and {p.get('b', '')} | {rho} | "
             f"{'nearly the same' if p.get('high') else ''} |")
    push("")


GROUP_HEADS = {"taxable": "Taxable accounts", "retirement": "Retirement accounts"}


def _group_limit_text(g: dict[str, Any]) -> str:
    if g["limit"] is None:
        return ("No loss limit covers these accounts as a group, so their years aren't checked "
                "against a limit.")
    return f"The loss limit for these accounts together is {_lim(g['limit'])}."


def _whatif_one(push, wi: dict[str, Any], limit: float, *, level: str, whose: str,
                owner: str, invested: str, holdings: str) -> None:
    """One set of what-if checks: the shares, the past bad years, the simulation and
    how the holdings move together."""
    if not wi.get("performed"):
        push(f"These checks didn't run, because {_skipped(wi)}.")
        push("")
        return
    push(f"- **Each holding's share of {whose}:** {shares_text(wi['alloc'])}.")
    if wi["model_alloc"] != wi["alloc"]:
        push(f"- **The same, with the funds that stand in for holdings:** "
             f"{shares_text(wi['model_alloc'])}.")
    for n in wi.get("notes") or []:
        push(f"- {n}")
    push("")
    out = wi.get("result") or {}
    _daily_years(push, out.get("loss_floor") or {}, limit, level=level, whose=whose,
                 owner=owner)
    _simulation(push, out.get("risk_profile") or {}, level=level, whose=whose,
                invested=invested)
    _together(push, out.get("correlation") or {}, level=level, whose=holdings)


def _whatif_section(push, res: dict[str, Any], limit: float) -> None:
    wi = res.get("whatif") or {}
    groups = res.get("whatif_groups") or []
    push("## Checks with daily prices (what-if)")
    push("")
    if not wi.get("performed") and not any((g["whatif"] or {}).get("performed")
                                           for g in groups):
        push(f"These checks didn't run, because {_skipped(wi)}.")
        push("")
        return
    text = ("The what-if tool checks your money again, from daily prices. It counts each "
            "holding by its share of the money checked and keeps those shares the same every "
            "day, as if you sold a little of what rose and bought a little of what fell each "
            "day. In the first two checks of each part, a holding whose price data doesn't "
            "reach back to 2008 is replaced, in every year, by a similar fund with a longer "
            "history.")
    if groups:
        text += (" The checks are made on all your accounts together, then on "
                 + _and([f"your {GROUP_HEADS[g['kind']].lower()} "
                         f"({_and(g['accounts'])})" for g in groups])
                 + (", each group on its own." if len(groups) > 1 else " on their own."))
    push(text)
    push("")
    if not groups:
        _whatif_one(push, wi, limit, level="###", whose="your money", owner="your",
                    invested="as it is invested now", holdings="your holdings")
        return
    push("### All your accounts")
    push("")
    _whatif_one(push, wi, limit, level="####", whose="your money", owner="your",
                invested="as it is invested now", holdings="your holdings")
    for g in groups:
        push(f"### {GROUP_HEADS[g['kind']]}: {_and(g['accounts'])}")
        push("")
        push(f"These accounts hold {money(g['your_money'])} of your money. "
             f"{_group_limit_text(g)}")
        push("")
        _whatif_one(push, g["whatif"], NO_LIMIT if g["limit"] is None else g["limit"],
                    level="####", whose="these accounts", owner="the",
                    invested="as they are invested now",
                    holdings="the holdings in these accounts")


def markdown(res: dict[str, Any]) -> str:
    L: list[str] = []
    push = L.append
    s, tot, st = res["settings"], res["totals"], res["stress"]
    limit = s["limit"]
    limited = limit < NO_LIMIT
    push("# Household check")
    push("")
    push(f"{res.get('source') or 'household file'} · {res['as_of']}")
    push("")
    if limited:
        line = (f"Your loss limit for one calendar year, for all your accounts together: "
                f"{_lim(limit)} of your money.")
        if not res.get("limit_given", True):
            line += (" This is the default; to set your own, change "
                     "\"max_loss_in_one_year_all_accounts\" in the settings of your household "
                     "file.")
    else:
        line = ("You set no loss limit for all your accounts together, so this report doesn't "
                "check the losses below against a limit. The `plan` command uses the limits for "
                "your retirement accounts and your taxable accounts instead.")
    push(line)
    push("")
    push("This report measures your accounts as they are today and suggests no trades. Its "
         "returns and tax rates are rough estimates. This is not tax advice.")
    push("")

    # ---- summary -----------------------------------------------------------
    push("## Summary")
    push("")
    if round(tot["your_money"]) == round(tot["broker"]):
        line = f"- **Your money: {money(tot['your_money'])}**, the same as your brokers show."
    else:
        line = (f"- **Your money: {money(tot['your_money'])}.** Your brokers show "
                f"{money(tot['broker'])}.")
        if any(a["type"] == "traditional" for a in tot["by_account"]):
            w = s["withdrawal_tax"]
            line += (f" Traditional accounts count at {_lim(1 - w)} of their value, "
                     f"because {_lim(w)} of what you withdraw from them goes to tax.")
        if s.get("unrealised_gains_tax"):
            line += (" Your taxable accounts count after the tax you would pay if you sold "
                     "everything in them.")
    push(line)
    rets = _and([f"{pct(y['your_money'], True)} in {y['year']}" for y in st["years"]])
    daily = daily_text(res.get("whatif") or {}, limit,
                       see="\"Past bad years, with daily prices\" below")
    push(" ".join([f"- **Return of your money in past bad years:** {rets}."]
                  + years_notes(st, limit) + ([daily] if daily else [])))
    for g in res.get("whatif_groups") or []:
        line = group_daily_text(g)
        if line:
            push(f"- **{line[0]}:** {line[1][0].upper() + line[1][1:]}")
    comp = res["companies"]["rows"]
    if comp:
        c = comp[0]
        line = (f"- **Largest company:** {c['company']}, counting its shares inside your funds: "
                f"{money(c['total'])}, which is {pct(c['share'])} of your money.")
        if c["held_directly"]:
            line += (f" The shares you hold directly are {pct(c['direct_share_of_broker'])} of "
                     f"the total at your brokers.")
        push(line)
    tx = res["tax"]
    if tx["rows"]:
        line = (f"- **Yearly tax on dividends and interest in your taxable accounts:** "
                f"{money(tx['total'])}.")
        if tx["interest_value_share"] and tx["interest_tax_share"]:
            line += (f" Holdings that pay interest are "
                     f"{pct(tx['interest_value_share'], digits=0)} of the value of your taxable "
                     f"accounts, and they cause {pct(tx['interest_tax_share'], digits=0)} of "
                     f"this tax.")
        push(line)
    n = len(res["warnings"])
    push(f"- **Warnings:** the end of this report lists {n} warning{'s' if n != 1 else ''}."
         if n else "- **Warnings:** none.")
    push("")

    # ---- accounts ----------------------------------------------------------
    push("## Accounts")
    push("")
    push("In each table, \"Value\" is what your broker shows, and \"Your money\" is what it is "
         "worth to you after the tax due when you withdraw it from a traditional account"
         + (" or sell it in a taxable account" if s.get("unrealised_gains_tax") else "") + ".")
    push("")
    for a in tot["by_account"]:
        push(f"### {a['account']}, {ACCOUNT_KIND.get(a['type'], a['type'])}")
        push("")
        rows = [p for p in res["positions"] if p["account"] == a["account"]]
        taxable = a["type"] == "taxable"
        head = "| Holding | What it is | Shares | Price | Value | Your money |"
        sep = "|---|---|---:|---:|---:|---:|"
        if taxable:
            head += " What you paid | Gain or loss |"
            sep += "---:|---:|"
        push(head)
        push(sep)
        for p in rows:
            line = (f"| {p['symbol']} | {what_it_is(p)} | {_num(p['shares'])} | "
                    f"{price_str(p['price'])} | {money(p['value'])} | {money(p['your_money'])} |")
            if taxable:
                line += f" {money(p['cost'])} | {money(p['gain'])} |"
            push(line)
        tail = f"| **Total** | | | | **{money(a['broker'])}** | **{money(a['your_money'])}** |"
        if taxable:
            tail += " | |"
        push(tail)
        push("")

    # ---- mix ---------------------------------------------------------------
    push("## Mix of your money")
    push("")
    push("How your money is divided among kinds of investment. \"At the brokers\" counts every "
         "account at the value your broker shows; \"Your money\" counts it as in the tables "
         "above.")
    push("")
    push("| Kind of investment | At the brokers | Share | Your money | Share |")
    push("|---|---:|---:|---:|---:|")
    mix = res["mix"]
    for r in mix["rows"]:
        push(f"| {r['label']} | {money(r['broker'])} | {pct(r['broker_share'])} | "
             f"{money(r['your_money'])} | {pct(r['your_share'])} |")
    groups = {r["group"] for r in mix["rows"]}
    if {"us_stocks", "intl_stocks"} <= groups:
        m = mix["stocks"]
        push(f"| All stocks | {money(m['broker'])} | {pct(m['broker_share'])} | "
             f"{money(m['your_money'])} | {pct(m['your_share'])} |")
    push("")

    # ---- companies ---------------------------------------------------------
    push("## Largest companies, counting your funds")
    push("")
    cr = res["companies"]
    if cr["rows"]:
        text = ("How much of your money is in each company: the shares you hold directly, plus "
                "the company's share of each stock fund you hold. Yahoo lists each fund's 10 "
                "largest holdings. For a company you hold directly that isn't among them, its "
                "share of a broad index fund is estimated from the company's size.")
        if any(r["over_warning"] for r in cr["rows"][:10]):
            text += (f" ⚠️ marks a company that is more than "
                     f"{_lim(s['company_warning'])} of your money (your setting "
                     f"\"warn_if_one_company_is_over\").")
        push(text)
        push("")
        push("| Company | Name | Held directly | Through funds | Total | Share of your money |")
        push("|---|---|---:|---:|---:|---:|")
        for r in cr["rows"][:10]:
            flag = " ⚠️" if r["over_warning"] else ""
            name = (r.get("name") or "")[:32]
            push(f"| {r['company']}{flag} | {name} | {money(r['direct'])} | "
                 f"{money(r['through_funds'])} | {money(r['total'])} | {pct(r['share'])} |")
        push("")
        for r in [x for x in cr["rows"][:10] if x["held_directly"]][:3]:
            bits = [f"{money(r['direct'])} in shares you hold directly"] if r["direct"] else []
            for v in r["via"]:
                est = ", estimated from the company's size" if v["estimated"] else ""
                bits.append(f"{money(v['your_money'])} through {v['fund']} in {v['account']} "
                            f"({pct(v['weight'])} of the fund{est})")
            push(f"- **{r['company']}:** {_and(bits)}.")
        push("")
    for n_ in cr["notes"]:
        push(f"- {n_}")
    if cr["notes"]:
        push("")

    # ---- stress years ------------------------------------------------------
    push("## Losses in past bad years")
    push("")
    push("The return of your money in each calendar year, worked out from each holding's own "
         "return that year, weighted by how much of your money is in it. For a year in which a "
         "holding has no price data, a similar fund stands in for it (see \"Stand-ins\" under "
         "\"Assumptions\"). A holding with neither is left out, and the others count for more "
         "in its place. \"Return at the brokers\" is the same return worked out on the values "
         "your brokers show."
         + (" A year in which price data covers less than 90% of your money isn't checked "
            "against your limit." if limited else ""))
    push("")
    head = "| Year | Return of your money | Return at the brokers | Your money with price data |"
    sep = "|---|---:|---:|---:|"
    if limited:
        head += f" Within your {_lim(limit)} limit? |"
        sep += "---|"
    push(head)
    push(sep)
    for y in st["years"]:
        line = (f"| {y['year']} | {pct(y['your_money'], True)} | {pct(y['broker'], True)} | "
                f"{pct(y['coverage'], digits=0)} |")
        if limited:
            ok = ("—" if not y["judged"] or y["within"] is None
                  else ("yes" if y["within"] else "**no**"))
            line += f" {ok} |"
        push(line)
    push("")
    push("Each account's gain or loss in each year, as a percentage of all your money. The "
         "accounts add up to the return of your money in the table above.")
    push("")
    push("| Account | " + " | ".join(map(str, STRESS_YEARS)) + " |")
    push("|---|" + "---:|" * len(STRESS_YEARS))
    for a in st["by_account"]:
        push(f"| {a['account']} | " + " | ".join(pct(a[str(y)], True) for y in STRESS_YEARS) + " |")
    push("")
    push("The return used for each holding in each year. A ticker in brackets is the fund that "
         "stands in for the holding in that year.")
    push("")
    push("| Holding | " + " | ".join(map(str, STRESS_YEARS)) + " |")
    push("|---|" + "---:|" * len(STRESS_YEARS))
    for h in st["holdings"]:
        cells = []
        for y in STRESS_YEARS:
            c = h[str(y)]
            if c["return"] is None:
                cells.append("no data")
            else:
                src = "" if c["source"] == h["symbol"] else f" ({c['source']})"
                cells.append(f"{pct(c['return'], True)}{src}")
        push(f"| {h['symbol']} | " + " | ".join(cells) + " |")
    push("")

    # ---- what-if -----------------------------------------------------------
    _whatif_section(push, res, limit)

    # ---- tax ---------------------------------------------------------------
    push("## Yearly tax in taxable accounts")
    push("")
    if tx["rows"]:
        push("Each holding's yearly tax is its value times its yield, times the tax rate for "
             "that kind of income. Mutual funds also pay out some of their gains each year, and "
             "these are taxed at the rate for long-term gains.")
        push("")
        push("| Account | Holding | Value | Yield | Taxed as | Tax rate | Yearly tax |")
        push("|---|---|---:|---:|---|---:|---:|")
        for r in tx["rows"]:
            y = pct(r["yield"], digits=2) + YIELD_NOTE.get(r["yield_source"],
                                                           f" ({r['yield_source']})")
            cg = (f" + {pct(r['cap_gain_payout'], digits=1)} of gains paid out"
                  if r["cap_gain_payout"] else "")
            push(f"| {r['account']} | {r['symbol']} | {money(r['value'])} | {y}{cg} | "
                 f"{r['income']} | {pct(r['rate'], digits=1)} | {money(r['total'])} |")
        push(f"| **Total** | | | | | | **{money(tx['total'])}** |")
    else:
        push("You have no taxable accounts.")
    push("")

    # ---- after tax ---------------------------------------------------------
    push("## Returns after tax and inflation")
    push("")
    er = s["expected_returns"]
    cash = ("cash and bond funds earn what their bonds yield today (see \"What cash and bond "
            "funds earn\")" if (res.get("treasury") or {}).get("used") else
            "cash and bond funds earn what they paid out over the past year")
    push(f"The expected (mean) yearly returns are rough figures: "
         f"{pct(er['stocks'])} for stocks, "
         f"{pct(er['real_estate'])} for real estate and {pct(er['commodities'])} for "
         f"commodities, while {cash}. Inflation is taken as {pct(s['inflation'])} a year. The "
         f"table shows each holding's expected return after the yearly tax on its dividends and "
         f"interest in a taxable account, and after inflation. In a traditional account, money "
         f"grows at the full rate, because the tax due when you withdraw it is already taken "
         f"off your money.")
    push("")
    if any(r.get("past") for r in res["after_tax"]):
        push("For each stock and each fund that isn't a cash or bond fund, a second row shows "
             "how much it actually grew a year (CAGR) over the last 10 years, with dividends "
             "reinvested, from Yahoo's daily prices. If its prices don't reach back 10 years, "
             "the row covers the last 5 years; if they don't reach back 5 either, it covers all "
             "the years there are. The tax and inflation columns of that row are worked out the "
             "same way, with today's yield and inflation. The `plan` command uses only the "
             "expected (mean) return.")
        push("")
    push("| Holding | Which return | Return a year | Yield | In a taxable account, after tax | "
         "The same, after inflation | In retirement accounts, after inflation | Held in |")
    push("|---|---|---:|---:|---:|---:|---:|---|")
    for r in res["after_tax"]:
        held = _and([ACCOUNT_TYPE.get(t, t) for t in r["held_in"]])
        held = held[0].upper() + held[1:] + " account" + ("s" if len(r["held_in"]) > 1 else "")
        push(f"| {r['symbol']} | Expected (mean) | {pct(r['expected'], digits=2)} | "
             f"{pct(r['yield'], digits=2)} | "
             f"{pct(r['taxable_after_tax'], digits=2)} | {pct(r['taxable_real'], True, 2)} | "
             f"{pct(r['tax_free_real'], True, 2)} | {held} |")
        x = r.get("past")
        if x:
            push(f"|  | {past_label(x)} | {pct(x['rate'], digits=2)} | | "
                 f"{pct(x['taxable_after_tax'], digits=2)} | {pct(x['taxable_real'], True, 2)} | "
                 f"{pct(x['tax_free_real'], True, 2)} | |")
    push("")
    L.extend(fund_yield_lines(res.get("fund_yields") or [], res.get("treasury") or {}))

    # ---- warnings ----------------------------------------------------------
    push("## Warnings")
    push("")
    for w in res["warnings"] or ["None."]:
        push(f"- {w if w.endswith(('.', '?', '!')) else w + '.'}")
    push("")

    # ---- assumptions -------------------------------------------------------
    rt = res["rates"]
    push("## Assumptions")
    push("")
    push(f"- **Tax rates:** {pct(rt['qualified'])} on qualified dividends and long-term gains; "
         f"{pct(rt['ordinary'])} on interest, ordinary dividends and short-term gains; "
         f"{pct(rt['treasury'])} on US Treasury interest, which has no state tax; and "
         f"{pct(rt['muni'])} on municipal bond interest, which only your state taxes. "
         + ("The 3.8% tax on net investment income is included."
            if s["surtax"] else
            "The 3.8% tax on net investment income is left out (your setting "
            "\"pays_net_investment_income_tax\").")
         + f" Withdrawals from traditional accounts are taxed at {pct(s['withdrawal_tax'])}.")
    push(f"- **Foreign dividends:** {_lim(s['international_qualified'])} of them count as "
         f"qualified dividends. The credit for foreign tax that funds pay is left out.")
    push("- **Gains paid out by funds:** each year, index mutual funds are taken to pay out "
         "0.3% of the value of their stocks, actively managed stock mutual funds 3%, and ETFs "
         "nothing.")
    push("- **Yields:** from Yahoo, unless the tax table says otherwise."
         + (" \"Today's yield\" is worked out from Treasury yields (see \"What cash and bond "
            "funds earn\")." if (res.get("treasury") or {}).get("used") else "")
         + " \"A rough figure\" is this tool's own estimate. \"Your setting\" is the "
           "\"yearly_yield\" you gave in your household file.")
    if s.get("unrealised_gains_tax"):
        push("- **Your money is counted after the tax on selling everything in your taxable "
             "accounts:** gains and losses are added up across all of them, and a net loss "
             "saves tax only on the $3,000 a year that can lower your other income.")
    used = [x for x in res["stand_ins"] if x["always"] or x["years"]]
    if used:
        push("- **Stand-ins:** funds that stand in for holdings in years without price data.")
        for x in used:
            when = ("in every year" if x["always"]
                    else "in " + _and([str(y) for y in x["years"]]))
            push(f"  - **{x['symbol']}**, {when}: {x['basis']}")
    push("- **Not covered:** tax brackets, state tax rules, required minimum withdrawals and "
         "Roth conversions.")
    push("")
    return "\n".join(L)


def write(res: dict[str, Any], out_dir: str, stem: str = "household_check",
          text: str | None = None) -> tuple[str, str]:
    os.makedirs(out_dir, exist_ok=True)
    md_path = os.path.join(out_dir, f"{stem}.md")
    json_path = os.path.join(out_dir, f"{stem}.json")
    with open(md_path, "w") as f:
        f.write(markdown(res) if text is None else text)
    with open(json_path, "w") as f:
        json.dump(res, f, indent=1, default=str)
    return md_path, json_path
