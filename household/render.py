"""Write the household check as Markdown and JSON."""
from __future__ import annotations

import datetime as _dt
import json
import os
from typing import Any

from .check import STRESS_YEARS, _whatif_module
from .schema import NO_LIMIT

TYPE_LABEL = {"taxable": "taxable", "traditional": "traditional, tax due on withdrawal",
              "roth": "Roth", "hsa": "HSA"}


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


def returns_text(res: dict[str, Any]) -> str:
    """What bonds and cash are assumed to earn, for the line on ballpark returns."""
    if (res.get("treasury") or {}).get("used"):
        return "cash and bond funds earn today's market yields (see What cash and bond funds earn)"
    return "bonds and cash earn their yield: what they paid over the past year"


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


def markdown(res: dict[str, Any]) -> str:
    L: list[str] = []
    push = L.append
    s, tot, st = res["settings"], res["totals"], res["stress"]
    limit = s["limit"]
    push("# Household check")
    push("")
    limited = limit < NO_LIMIT
    push(f"{res.get('source') or 'household file'} · {res['as_of']} · "
         + ((f"loss limit {pct(limit, digits=0)}"
             + ("" if res.get("limit_given", True) else
                " (the default: set settings.max_loss_in_one_year_all_accounts to your own)")
             + " in a calendar year, judged on your money")
            if limited else
            "no loss limit for all accounts together (\"none\": the plan uses the limits "
            "for your retirement and taxable accounts instead), so the losses below are "
            "shown without a verdict")
         + ". No trades are proposed; this is measurement only. Not tax advice.")
    push("")

    # ---- summary -----------------------------------------------------------
    push("## Summary")
    push("")
    trad = [a for a in tot["by_account"] if a["type"] == "traditional"]
    trad_note = (f" Traditional accounts count at {pct(1 - s['withdrawal_tax'], digits=0)}, "
                 f"because {pct(s['withdrawal_tax'], digits=0)} goes to tax when the money "
                 f"comes out." if trad else "")
    push(f"- **Your money: {money(tot['your_money'])}** of {money(tot['broker'])} at the "
         f"brokers.{trad_note}")
    yrs = [y for y in st["years"]]
    parts = [f"{y['year']} {pct(y['your_money'], True)}" if y["judged"]
             else f"{y['year']} not judged ({pct(y['coverage'], digits=0)} data)" for y in yrs]
    verdict = ("" if not limited else
               f": outside the {pct(limit, digits=0)} limit in "
               f"{' and '.join(map(str, st['breaches']))}" if st["breaches"]
               else f": within the {pct(limit, digits=0)} limit in every judged year")
    push(f"- **Losses in past bad years:** {', '.join(parts)}{verdict}.")
    comp = res["companies"]["rows"]
    if comp:
        c = comp[0]
        direct = (f"; held directly it is {pct(c['direct_share_of_broker'])} of the broker total"
                  if c["held_directly"] else "")
        push(f"- **Largest company: {c['company']}, {pct(c['share'])} of your money** counting "
             f"funds ({money(c['total'])}){direct}.")
    tx = res["tax"]
    if tx["rows"]:
        line = (f"- **Yearly tax on dividends and interest: {money(tx['total'])}** in taxable "
                f"accounts.")
        if tx["interest_value_share"] and tx["interest_tax_share"]:
            line += (f" Interest-paying holdings are {pct(tx['interest_value_share'], digits=0)} "
                     f"of the taxable value and cause {pct(tx['interest_tax_share'], digits=0)} "
                     f"of this tax.")
        push(line)
    wi = res.get("whatif") or {}
    lf = ((wi.get("result") or {}).get("loss_floor") or {}) if wi.get("performed") else {}
    if lf.get("performed") and lf.get("worst_gross_annual_loss") is not None:
        push(f"- **What-if's daily-data check:** worst year {pct(lf['worst_gross_annual_loss'], True)} "
             f"({lf.get('worst_year')})"
             + (f": {'within' if lf.get('organic_pass') else 'outside'} the limit."
                if limited else "."))
    push(f"- **Warnings:** {len(res['warnings'])}, listed at the end.")
    push("")

    # ---- accounts ----------------------------------------------------------
    push("## Accounts")
    push("")
    for a in tot["by_account"]:
        push(f"### {a['account']}: {TYPE_LABEL.get(a['type'], a['type'])}")
        push("")
        rows = [p for p in res["positions"] if p["account"] == a["account"]]
        taxable = a["type"] == "taxable"
        head = "| Holding | What it is | Shares | Price | Value | Your money |"
        sep = "|---|---|---:|---:|---:|---:|"
        if taxable:
            head += " Cost | Gain or loss |"
            sep += "---:|---:|"
        push(head)
        push(sep)
        for p in rows:
            line = (f"| {p['symbol']} | {p['kind_label']}: {p['class']} | {_num(p['shares'])} | "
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
    push("## Mix")
    push("")
    push("| Asset class | Broker's numbers | | Your money | |")
    push("|---|---:|---:|---:|---:|")
    mix = res["mix"]
    for r in mix["rows"]:
        push(f"| {r['label']} | {money(r['broker'])} | {pct(r['broker_share'])} | "
             f"{money(r['your_money'])} | {pct(r['your_share'])} |")
    groups = {r["group"] for r in mix["rows"]}
    if {"us_stocks", "intl_stocks"} <= groups:
        m = mix["stocks"]
        push(f"| Stocks, total | {money(m['broker'])} | {pct(m['broker_share'])} | "
             f"{money(m['your_money'])} | {pct(m['your_share'])} |")
    push("")

    # ---- companies ---------------------------------------------------------
    push("## Largest companies, counting funds")
    push("")
    cr = res["companies"]
    if cr["rows"]:
        push("Your money in each company: shares held directly plus the company's weight in "
             "each stock fund you hold (Yahoo's top-10 lists).")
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
            bits = [f"{money(r['direct'])} held directly"] if r["direct"] else []
            for v in r["via"]:
                est = " (estimated from company size)" if v["estimated"] else ""
                bits.append(f"{pct(v['weight'])} of {v['fund']} in {v['account']} = "
                            f"{money(v['your_money'])}{est}")
            push(f"- **{r['company']}:** " + "; ".join(bits) + ".")
        push("")
    for n in cr["notes"]:
        push(f"- {n}")
    if cr["notes"]:
        push("")

    # ---- stress years ------------------------------------------------------
    push("## Losses in past bad years")
    push("")
    push("Each holding's own return for the calendar year, weighted by your money. A "
         "stand-in fills years a holding has no price data. Holdings without data are left "
         f"out and the rest scaled up; a year with less than 90% of your money covered is "
         f"not judged.")
    push("")
    push("| Year | Your money | Broker's numbers | Data coverage | Within the limit? |")
    push("|---|---:|---:|---:|---|")
    for y in st["years"]:
        ok = ("—" if not y["judged"] or y["within"] is None
              else ("yes" if y["within"] else "**no**"))
        push(f"| {y['year']} | {pct(y['your_money'], True)} | {pct(y['broker'], True)} | "
             f"{pct(y['coverage'], digits=0)} | {ok} |")
    push("")
    push("Each account's gain or loss, as a share of the household's money:")
    push("")
    push("| Account | " + " | ".join(map(str, STRESS_YEARS)) + " |")
    push("|---|" + "---:|" * len(STRESS_YEARS))
    for a in st["by_account"]:
        push(f"| {a['account']} | " + " | ".join(pct(a[str(y)], True) for y in STRESS_YEARS) + " |")
    push("")
    push("Returns used for each holding (a ticker in brackets is the stand-in):")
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
    push("## What-if's checks on the household")
    push("")
    if wi.get("performed"):
        push("What-if receives the household as one set of weights on your money. Stand-ins "
             "replace holdings without 2008 data for the loss check and the simulation only.")
        push("")
        push("- **Weights:** " + ", ".join(f"{t} {pct(w)}" for t, w in wi["alloc"].items()))
        if wi["model_alloc"] != wi["alloc"]:
            push("- **Weights with stand-ins:** " + ", ".join(
                f"{t} {pct(w)}" for t, w in wi["model_alloc"].items()))
        for n in wi.get("notes") or []:
            push(f"- {n}")
        push("")
        mod = _whatif_module()
        out = wi["result"]
        mod._push_loss_floor_section(push, out)
        mod._push_risk_section(push, out)
        mod._push_correlation_section(push, out)
    else:
        push(f"_Not run: {wi.get('skipped_reason', 'unknown reason')}._")
        push("")

    # ---- tax ---------------------------------------------------------------
    push("## Yearly tax in taxable accounts")
    push("")
    if tx["rows"]:
        push("Value × yield × the rate for that kind of income, plus mutual-fund capital-gain "
             "payouts at the long-term rate.")
        push("")
        push("| Account | Holding | Value | Yield | Taxed as | Rate | Yearly tax |")
        push("|---|---|---:|---:|---|---:|---:|")
        for r in tx["rows"]:
            y = pct(r["yield"], digits=2) + ("" if r["yield_source"] == "Yahoo"
                                             else f" ({r['yield_source']})")
            cg = (f" + {pct(r['cap_gain_payout'], digits=1)} payouts"
                  if r["cap_gain_payout"] else "")
            push(f"| {r['account']} | {r['symbol']} | {money(r['value'])} | {y}{cg} | "
                 f"{r['income']} | {pct(r['rate'], digits=1)} | {money(r['total'])} |")
        push(f"| **Total** | | | | | | **{money(tx['total'])}** |")
    else:
        push("_No taxable accounts._")
    push("")

    # ---- after tax ---------------------------------------------------------
    push("## Returns after tax and inflation")
    push("")
    er = s["expected_returns"]
    push(f"Ballpark yearly returns: stocks {pct(er['stocks'])}, real estate "
         f"{pct(er['real_estate'])}, commodities {pct(er['commodities'])}; "
         f"{returns_text(res)}. Inflation {pct(s['inflation'])}. In a traditional "
         f"account the money grows at the full rate, because the withdrawal tax is already "
         f"taken off \"your money\".")
    push("")
    push("| Holding | Yield | Expected return | Taxable account: after tax | "
         "after inflation | Tax-free account: after inflation | Held in |")
    push("|---|---:|---:|---:|---:|---:|---|")
    for r in res["after_tax"]:
        push(f"| {r['symbol']} | {pct(r['yield'], digits=2)} | {pct(r['expected'], digits=2)} | "
             f"{pct(r['taxable_after_tax'], digits=2)} | {pct(r['taxable_real'], True, 2)} | "
             f"{pct(r['tax_free_real'], True, 2)} | {', '.join(r['held_in'])} |")
    push("")
    L.extend(fund_yield_lines(res.get("fund_yields") or [], res.get("treasury") or {}))

    # ---- warnings ----------------------------------------------------------
    push("## Warnings")
    push("")
    for w in res["warnings"] or ["none"]:
        push(f"- {w}")
    push("")

    # ---- assumptions -------------------------------------------------------
    rt = res["rates"]
    push("## Assumptions")
    push("")
    push(f"- **Tax rates:** qualified dividends and long-term gains {pct(rt['qualified'])}; "
         f"interest, ordinary dividends and short-term gains {pct(rt['ordinary'])}; US "
         f"Treasury interest {pct(rt['treasury'])}; muni interest {pct(rt['muni'])}. "
         f"Surtax {'on' if s['surtax'] else 'off'}. Withdrawals from traditional accounts "
         f"{pct(s['withdrawal_tax'])}.")
    push(f"- **Foreign dividends:** {pct(s['international_qualified'], digits=0)} counted as "
         f"qualified; the foreign tax credit is ignored.")
    push("- **Capital-gain payouts:** index mutual funds 0.3% of the stock part a year, "
         "active stock mutual funds 3%, ETFs 0%.")
    push("- **Yields:** Yahoo's, unless the table says ballpark or your file.")
    if s.get("unrealised_gains_tax"):
        push("- **Your money is after the tax on selling every taxable purchase:** gains and "
             "losses net across the household, and a net loss counts only for the $3,000 a "
             "year that can reduce other income.")
    if res["stand_ins"]:
        push("- **Stand-ins:**")
        for x in res["stand_ins"]:
            when = "every year" if x["always"] else ", ".join(map(str, x["years"])) or "no year"
            push(f"  - {x['symbol']} → {x['stand_in']} ({when}): {x['basis']}.")
    push("- **Not covered:** tax brackets, state-specific rules, required withdrawals, "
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
