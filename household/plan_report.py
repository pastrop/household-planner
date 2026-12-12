"""Write the household plan as Markdown (the JSON is the plan dict itself)."""
from __future__ import annotations

from typing import Any

from .render import TYPE_LABEL, _num, fund_yield_lines, money, pct, returns_text
from .schema import CASH_SYMBOLS


def _shares(t: dict[str, Any]) -> str:
    if t["shares"] is None:
        return "—"
    return _num(round(t["shares"], 3))


def real_trades(trades: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The trades to make: spending cash already in an account isn't one."""
    return [t for t in trades if t["symbol"] not in CASH_SYMBOLS]


def _year_row(before: dict, after: dict, limit: float | None) -> str:
    """A year's loss before and after; with a limit, whether it is within it."""
    b, a = before["your_money"], after["your_money"]
    row = f"| {after['year']} | {pct(b, True)} | {pct(a, True)} |"
    if limit is None:
        return row
    ok = "—" if not after["judged"] else ("yes" if a >= -limit - 1e-9 else "**no**")
    return f"{row} {ok} |"


def _lim(v: float) -> str:
    """0.15 -> '15%', 0.125 -> '12.5%'."""
    return f"{round(v * 100, 4):g}%"


def _and(items: list[str]) -> str:
    """'a', 'a and b', 'a, b and c'."""
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _group(near: dict) -> str:
    """What the accounts under a group's limit are, in the file's words."""
    s = "" if len(near["accounts"]) == 1 else "s"
    if near.get("kind") == "retirement":
        return (f"the account{s} listed under retirement_accounts_limit_applies_to"
                if near.get("listed") else f"your retirement account{s}")
    return (f"the account{s} listed under taxable_accounts_limit_applies_to"
            if near.get("listed") else f"your taxable account{s}")


def _own(near: dict[str, Any]) -> str:
    return "its own" if len(near["accounts"]) == 1 else "their own"


def _has(g: dict[str, Any]) -> str:
    return "has" if len(g["accounts"]) == 1 else "have"


def _near_limit_text(near: dict[str, Any]) -> str:
    """'10% (the household's)', '12% (your setting)' or 'none (your choice)'."""
    if near["limit"] is None:
        return "none (your choice)"
    return _lim(near["limit"]) + (" (your setting)" if near["set"] else " (the household's)")


def _groups(res: dict[str, Any]) -> list[dict[str, Any]]:
    """The groups of accounts the report shows on their own: the retirement
    accounts, then the near-term (taxable) accounts."""
    return [g for g in (res.get("retirement"), res.get("near")) if g]


def _table_key(g: dict[str, Any]) -> str:
    """Where the plan keeps a group's table of other limits."""
    return "retirement_table" if g.get("kind") == "retirement" else "near_table"


def _own_text(g: dict[str, Any]) -> str:
    """' Brokerage, your taxable account, has a limit of its own: 10% (your setting).'"""
    return (f" {g['label']}, {_group(g)}, "
            + (f"{_has(g)} no limit of {_own(g)} (your choice)." if g["limit"] is None else
               f"{_has(g)} a limit of {_own(g)}: {_near_limit_text(g)}."))


def markdown(res: dict[str, Any]) -> str:
    L: list[str] = []
    push = L.append
    s, limit = res["settings"], res["limit"]
    whole = limit is not None           # a limit for all accounts together
    b, a = res["before"], res["after"]
    near = res.get("near")
    ret = res.get("retirement")
    groups = _groups(res)
    free = res.get("no_limit_accounts") or []
    trades = res["trades"]
    sale_tax = sum(t["tax"] for t in trades if t["action"] == "sell" and t.get("tax"))
    floored = abs(sale_tax - res["tax_now"]) > 0.5
    push("# Household plan")
    push("")
    own = "".join(_own_text(g) for g in groups)
    if free:
        own += (f" {_and(free)} {'has' if len(free) == 1 else 'have'} no loss limit at all, "
                f"so the plan puts {'it' if len(free) == 1 else 'them'} where "
                f"{'it is' if len(free) == 1 else 'they are'} expected to grow the most.")
    push(f"{res.get('source') or 'household file'} · {res['as_of']} · "
         + (f"loss limit {pct(limit, digits=0)} in a calendar year (your setting), judged on "
            f"your money." if whole else
            "no loss limit for all accounts together (your setting): each group of accounts "
            "below has its own, in a calendar year, judged on its own money.")
         + f"{own} These are "
         f"suggested trades, worked out from ballpark returns and tax rates: check them "
         f"before you make them. Not tax advice.")
    push("")

    # ---- summary -----------------------------------------------------------
    push("## Summary")
    push("")
    real = real_trades(trades)
    n_acc = len({t["account"] for t in real})
    if real:
        push(f"- **{len(real)} trades in {n_acc} account{'s' if n_acc != 1 else ''}.** "
             f"Tax due now: **{money(res['tax_now'])}**" + _tax_note(res) + ".")
    else:
        push("- **No trades.** The household is already as the planner would set it.")
    checks = [(w, x) for w in res["wash_sales"] for x in w["check"]]
    for w, x in checks:
        push(f"- **Check before trading:** {x} may count as the same holding as "
             f"{', '.join(w['sold'])}, sold at a loss; if it does, the loss won't count "
             f"(see the wash-sale calendar).")
    yb = {y["year"]: y for y in b["years"]}
    parts = [f"{y['year']} {pct(yb[y['year']]['your_money'], True)} → "
             f"{pct(y['your_money'], True)}" for y in a["years"] if y["judged"]]
    judged = [y for y in a["years"] if y["judged"]]
    bad = [y for y in judged if whole and y["your_money"] < -limit - 1e-9]
    if not whole:
        verdict = "no limit for all accounts together"
    elif not bad:
        verdict = f"within the {pct(limit, digits=0)} limit in every judged year"
    elif res["reachable"]:
        verdict = (f"{', '.join(str(y['year']) for y in bad)} still past the "
                   f"{pct(limit, digits=0)} limit after rounding to whole shares")
    else:
        worst = min(bad, key=lambda y: y["your_money"])
        verdict = (f"the {pct(limit, digits=0)} limit can't be reached with these rules; the "
                   f"closest is {pct(worst['your_money'], True)} in {worst['year']}")
    push(f"- **Losses in past bad years (your money):** {', '.join(parts)}: {verdict}.")
    for g in groups:
        push(f"- **{g['label']} on {_own(g)}:** {_near_summary(g)}")
    push(f"- **Your money in stocks:** {pct(b['mix']['stocks']['your_share'])} → "
         f"{pct(a['mix']['stocks']['your_share'])}.")
    why_cash = _why_cash(res)
    if why_cash:
        push(f"- **Why cash goes into stocks:** {why_cash}")
    intl = res.get("international") or {}
    if res.get("international_share") is not None and intl.get("after") is not None:
        share, band = res["international_share"], res["split_band"]
        lo, hi = max(0.0, share - band), min(1.0, share + band)
        off = intl["after"] < lo - 5e-4 or intl["after"] > hi + 5e-4
        whose = (f"you set {pct(share, digits=0)}, give or take {band * 100:.0f} points"
                 if res.get("international_share_set", True) else
                 f"kept within {band * 100:.0f} points of today's share unless you set "
                 f"settings.target_international_share_of_stocks")
        push(f"- **International stocks, as a share of your stocks:** "
             f"{pct(intl['before'])} → {pct(intl['after'])} ({whose})"
             + (": outside that range, because meeting it would cost more than 25 cents "
                "per dollar moved." if off else "."))
    eg = res.get("expected_gain")
    if eg:
        tables = ((["Other loss limits"] if res.get("limit_table") else [])
                  + [f"Other limits for {g['label']}" for g in groups
                     if res.get(_table_key(g))])
        push(f"- **Expected gain a year on your money:** {money(eg['before'])} → "
             f"{money(eg['after'])}, with ballpark returns, after the yearly tax on payouts. "
             f"A lower loss limit lowers it"
             + (f" (see {_and(tables)})" if tables else "") + ".")
    push(f"- **Yearly tax on dividends and interest:** {money(b['yearly_tax'])} → "
         f"{money(a['yearly_tax'])}.")
    if a["daily"]["performed"] and a["daily"]["worst"] is not None:
        within = a["daily"]["within"]
        push(f"- **What-if's daily-data check after the trades:** worst year "
             f"{pct(a['daily']['worst'], True)} ({a['daily']['worst_year']})"
             + ("" if not whole else ": " + (
                 "not judged" if within is None else
                 "within the limit" if within else "**outside** the limit")) + ".")
    if a["companies"]:
        c0 = a["companies"][0]
        before_c = next((c for c in b["companies"] if c["company"] == c0["company"]), None)
        was = f"{pct(before_c['share'])} → " if before_c else ""
        push(f"- **Largest company:** {c0['company']}, {was}{pct(c0['share'])} of your money, "
             f"counting funds.")
    # each limit in force: who, the limit, what the plan was solved with, and whose
    lims = ([("the household", limit, res["limit_used"], "the")] if whole else [])
    lims += [(g["label"], g["limit"], g["limit_used"], _own(g).split()[0])
             for g in groups if g["limit"] is not None]
    tights = [u < lim_ - 1e-9 for _, lim_, u, _ in lims]
    if any(tights) or res.get("fell_back"):
        if len(lims) == 1:
            used = pct(lims[0][2]) if tights[0] else "the limit itself"
        else:
            used = _and([f"{pct(u)} for {who}" + ("" if t else f" ({whose} limit itself)")
                         for (who, _, u, whose), t in zip(lims, tights)])
        push(f"- **Limit used for solving: {used}.** {_tightened(res)}")
    for m in res.get("menu_missing", []):
        push(f"- **{m['account']} has no funds_available_to_buy in the household file**, "
             f"so it may only buy the funds it holds ({', '.join(m['funds']) or 'none'}). "
             f"List every fund it offers (\"funds_available_to_buy\": [\"...\"]) to let the "
             f"planner choose among them.")
    push("")

    # ---- trades ------------------------------------------------------------
    push("## Trades")
    push("")
    if not real:
        push("_None._")
        push("")
    for acc in res["accounts"]:
        ts = [t for t in real if t["account"] == acc["account"]]
        spent = sum(t["dollars"] for t in trades if t["account"] == acc["account"]
                    and t["symbol"] in CASH_SYMBOLS and t["action"] == "sell")
        if not ts:
            continue
        push(f"### {acc['account']}: {TYPE_LABEL.get(acc['type'], acc['type'])}")
        push("")
        taxable = acc["type"] == "taxable"
        if taxable:
            push("| Trade | Holding | Purchase | Shares | Amount | Gain or loss | Tax | Why |")
            push("|---|---|---|---:|---:|---:|---:|---|")
        else:
            push("| Trade | Holding | Shares | Amount | Why |")
            push("|---|---|---:|---:|---|")
        for t in sorted(ts, key=lambda t: (t["action"] != "sell", -t["dollars"])):
            act = "Sell" if t["action"] == "sell" else "Buy"
            if taxable:
                date = t["date"] or "—"
                push(f"| {act} | {t['symbol']} | {date} | {_shares(t)} | {money(t['dollars'])} | "
                     f"{money(t['gain'])} | {money(t['tax'])} | {t['reason']} |")
            else:
                push(f"| {act} | {t['symbol']} | {_shares(t)} | {money(t['dollars'])} | "
                     f"{t['reason']} |")
        if taxable and floored and any(t["tax"] for t in ts if t["action"] == "sell"):
            push("")
            push(f"The tax column shows each sale on its own. Together the sales come to "
                 f"{money(res['tax_now'])} this year, because a net loss can reduce other "
                 f"income by at most $3,000 a year (see Tax below).")
        if spent >= 0.5:
            push("")
            push(f"The purchases also use the {money(spent)} of cash already in this account.")
        left = res["cash_left"].get(acc["account"])
        if left:
            push("")
            push(f"Rounding to whole shares leaves {money(left)} as cash in this account.")
        push("")

    # ---- what each sale is worth ---------------------------------------------
    values = res.get("sale_values") or []
    if values:
        push("## What each sale is worth")
        push("")
        instead = any(v.get("instead") and not v["needed_for"] for v in values)
        floor = money(res["min_sale_value"])
        the_limit = "the loss limit" if whole and not any(
            g["limit"] is not None for g in groups) else "the loss limits"
        push(f"Each sale compared with the best plan that keeps the holding (a plan that "
             f"still meets {the_limit}, by selling something else): the expected gain "
             f"the sale adds over {res['horizon_years']} years, after the yearly tax on "
             f"payouts, less the tax it costs now. A sale has to be worth at least "
             f"{floor} this way, or the holding stays as it is, unless {the_limit} or "
             f"the company cap needs it."
             + (f" Where keeping a holding means selling others instead (last column), "
                f"each of those counts {floor} against that plan too, so the sale can be "
                f"worth less than {floor} and still be made." if instead else ""))
        push("")
        push(f"| Account | Holding | Sold | Tax due now | Worth over "
             f"{res['horizon_years']} years |" + (" If kept, the plan sells instead |"
                                                    if instead else ""))
        push("|---|---|---:|---:|---:|" + ("---|" if instead else ""))
        for v in values:
            sym = ("cash already in the account" if v["symbol"] in CASH_SYMBOLS
                   else v["symbol"])
            tax = money(v["tax"]) if v.get("taxable", True) else "—"
            worth = money(v["worth"]) if v["worth"] is not None else ""
            if v["needed_for"]:
                needed = f"needed for {v['needed_for'].replace('the ', 'your ', 1)}"
                worth = f"{worth}; {needed}" if worth else needed
            elif v.get("unsolved"):
                worth = "unknown: the solver couldn't finish the plan that keeps it"
            line = f"| {v['account']} | {sym} | {money(v['sold'])} | {tax} | {worth} |"
            if instead:
                others = [] if v["needed_for"] else v.get("instead") or []
                line += (" " + ", ".join(f"{o['account']} {o['symbol']} ({money(o['dollars'])})"
                                         for o in others) + " |") if others else " — |"
            push(line)
        push("")

    # ---- accounts before and after -----------------------------------------
    push("## Each account before and after")
    push("")
    push("| Account | Holding | Before | After | Change |")
    push("|---|---|---:|---:|---:|")
    for acc in res["accounts"]:
        for i, h in enumerate(acc["holdings"]):
            name = acc["account"] if i == 0 else ""
            ch = h["after"] - h["before"]
            push(f"| {name} | {h['symbol']} | {money(h['before'])} | {money(h['after'])} | "
                 f"{'—' if abs(ch) < 0.5 else money(ch)} |")
    push("")

    # ---- tax ---------------------------------------------------------------
    push("## Tax")
    push("")
    sells = [t for t in trades if t["action"] == "sell" and t["type"] == "taxable"
             and t["gain"] is not None and t["date"]]
    if sells:
        gains = sum(t["gain"] for t in sells if t["gain"] > 0)
        losses = -sum(t["gain"] for t in sells if t["gain"] < 0)
        push(f"- **Sold in taxable accounts:** gains {money(gains)}, losses {money(losses)}, "
             f"net {money(res['net_gain'])}.")
        push(f"- **Tax due now: {money(res['tax_now'])}.**" + _tax_detail(res, s))
        if res["loss_carried_forward"] > 0:
            push(f"- **Loss carried forward: {money(res['loss_carried_forward'])}.** It lowers "
                 f"the tax on gains in later years.")
    else:
        push("- **No taxable purchases are sold**, so no tax is due now.")
    push(f"- **Yearly tax on dividends and interest:** {money(b['yearly_tax'])} before, "
         f"{money(a['yearly_tax'])} after.")
    push("")

    # ---- losses and mix ----------------------------------------------------
    push("## Losses in past bad years, before and after")
    push("")
    push("Each holding's own calendar-year return, weighted by your money; a stand-in fills "
         "years a holding has no data (the same numbers as the check).")
    push("")
    push("| Year | Before | After |" + (" Within the limit? |" if whole else ""))
    push("|---|---:|---:|" + ("---|" if whole else ""))
    for yb_, ya in zip(b["years"], a["years"]):
        push(_year_row(yb_, ya, limit))
    push("")
    if groups:
        _push_groups(push, res, groups)
    rows = res.get("limit_table") or []
    if rows:
        push("## Other loss limits")
        push("")
        push("The loss limit is your choice: a lower limit means a smaller loss in a year "
             "like 2008 and a smaller expected gain in ordinary years. The same rules, "
             "solved again at each limit:")
        push("")
        with_g = [g for g in groups if g["limit"] is not None]
        push("| Loss limit | Your money in stocks | Worst past year | Loss in that year | "
             + "".join(f"{g['label']}: worst year | " for g in with_g)
             + "Expected gain a year | Tax due now |")
        push("|---|---:|---:|---:|" + "---:|" * len(with_g) + "---:|---:|")
        for x in rows:
            lim = pct(x["limit"], digits=0) + (" (yours)" if x["yours"] else "")
            worst = x.get("worst")
            loss = None if worst is None else worst * x["your_money"]
            year = f"{pct(worst, True)} ({x['worst_year']})" if worst is not None else "—"
            g_years = ""
            for g in with_g:
                gx = x.get(g.get("kind", "near")) or {}
                g_years += (f"{pct(gx['worst'], True)} ({gx['worst_year']}) | "
                            if gx.get("worst") is not None else "— | ")
            push(f"| {lim} | {pct(x['stocks_share'])} | {year} | {money(loss)} | "
                 + g_years + f"{money(x['expected_gain'])} | {money(x['tax_now'])} |")
        push("")
        note = ("Your row is this plan; the others are before rounding to whole shares.")
        for g in with_g:
            sv = "s" if len(g["accounts"]) == 1 else ""
            note += (f" {g['label']} keep{sv} {_own(g)} limit of "
                     f"{_lim(g['limit'])} in every row." if g["set"] else
                     f" {g['label']} follow{sv} each row's limit, as {_own(g)} limit "
                     f"follows yours.")
        if res.get("limit_margin", 0) > 5e-4:
            note += (f" Each was aimed {res['limit_margin'] * 100:.1f} points below its limit, "
                     f"as this plan was.")
        push(note + " The dollar loss is on your money as it is today.")
        push("")
    for g in groups:
        if res.get(_table_key(g)):
            _push_group_table(push, res, g)
    push("## Mix of your money, before and after")
    push("")
    push("| Asset class | Before | After |")
    push("|---|---:|---:|")
    mix_before = {r["group"]: r for r in b["mix"]["rows"]}
    mix_after = {r["group"]: r for r in a["mix"]["rows"]}
    for g in dict.fromkeys(list(mix_before) + list(mix_after)):
        rb, ra = mix_before.get(g), mix_after.get(g)
        label = (rb or ra)["label"]
        push(f"| {label} | {pct(rb['your_share'] if rb else 0.0)} | "
             f"{pct(ra['your_share'] if ra else 0.0)} |")
    push(f"| Stocks, total | {pct(b['mix']['stocks']['your_share'])} | "
         f"{pct(a['mix']['stocks']['your_share'])} |")
    push("")

    # ---- wash sales --------------------------------------------------------
    push("## Wash-sale calendar")
    push("")
    if res["wash_sales"]:
        push("A loss doesn't count if the same holding is bought in any of your accounts within "
             "30 days before or after the sale. Funds in one near-copy group of the fund list "
             "count as the same holding.")
        push("")
        for w in res["wash_sales"]:
            push(f"- **{', '.join(w['sold'])}, sold at a {money(w['loss'])} loss:** don't buy "
                 f"{_list(w['dont_buy'])} in any account until {w['until']}.")
            if w["near_copies"]:
                push(f"  - The fund list counts {len(w['near_copies'])} more funds as near-copies "
                     f"of these; don't buy them either: {', '.join(w['near_copies'])}.")
            for x in w["automatic"]:
                push(f"  - Pause until then, or part of the loss won't count: {x}.")
            for x in w["check"]:
                push(f"  - **Check {x} before buying it**, in this plan or with new "
                     f"contributions: it holds the same kind of investment. If it is another "
                     f"share class of the same fund, or follows the same index, the IRS may "
                     f"count it as the same holding and the loss won't count. The planner "
                     f"can't tell these apart yet.")
    else:
        push("_No holding is sold at a loss._")
    push("")

    # ---- new money ---------------------------------------------------------
    if res["contributions"]:
        push("## New money")
        push("")
        for c in res["contributions"]:
            split = ", ".join(f"{money(v)} to {k}" for k, v in c["split"].items())
            same = list(c["split"]) == [c["now"]]
            push(f"- **{c['account']}:** each {money(c['amount'])} a {c['every']}: {split}"
                 + (" (as now)." if same else f" (now it goes to {c['now']})."))
        push("")

    # ---- alternatives ------------------------------------------------------
    if res["alternatives"]:
        push("## Tax limits side by side")
        push("")
        push("| Tax limit | Tax due now | Worst year | Within the limit? | Stocks | "
             "Taxable stocks sold |")
        push("|---|---:|---:|---|---:|---:|")
        for x in res["alternatives"]:
            lim = "none" if x["tax_budget"] is None else money(x["tax_budget"])
            ok = x["within"] and x.get("near_within", True) and x.get("retirement_within", True)
            push(f"| {lim} | {money(x['tax_now'])} | {pct(x['worst'], True)} ({x['worst_year']}) "
                 f"| {'yes' if ok else '**no**'} | {pct(x['stocks_share'])} | "
                 f"{money(x['taxable_stocks_sold'])} |")
        push("")

    push("## If stocks return 5% or 9% a year instead of 7%")
    push("")
    push("The same rules, solved again with only the stock return changed (before rounding):")
    push("")
    push("| Stocks return | Your money in stocks | Tax due now | Taxable stocks sold | "
         "Yearly tax after |")
    push("|---:|---:|---:|---:|---:|")
    push(f"| {pct(s['expected_returns']['stocks'], digits=0)} (this plan) | "
         f"{pct(a['mix']['stocks']['your_share'])} | {money(res['tax_now'])} | "
         f"{money(res['taxable_stocks_sold'])} | {money(a['yearly_tax'])} |")
    for x in res["sensitivity"]:
        push(f"| {pct(x['stocks_return'], digits=0)} | {pct(x['stocks_share'])} | "
             f"{money(x['tax_now'])} | {money(x['taxable_stocks_sold'])} | "
             f"{money(x['yearly_tax'])} |")
    push("")

    _push_simulation(push, res)

    # ---- left as it is -----------------------------------------------------
    if res["left_as_is"]:
        push("## Not traded")
        push("")
        for x in res["left_as_is"]:
            push(f"- {x['account']} {x['symbol']}: {x['why']}.")
        push("")

    L.extend(fund_yield_lines(res.get("fund_yields") or [], res.get("treasury") or {}))

    # ---- how --------------------------------------------------------------
    push("## How it was worked out")
    push("")
    push(f"- **Goal:** the most expected growth of your money over "
         f"{res['horizon_years']} years, after the yearly tax on payouts in taxable accounts, "
         f"minus the tax on sales, minus {pct(res['trade_cost'])} of each dollar traded. "
         f"Ballpark returns: stocks {pct(s['expected_returns']['stocks'])}; "
         f"{returns_text(res)}.")
    split = res.get("international_share")
    whose = ("the share you set" if res.get("international_share_set", True)
             else "today's share")
    limited = [g for g in groups if g["limit"] is not None]
    within = ([f"for the household ({_lim(limit)})"] if whole else []) + [
        f"for {g['label']} on {_own(g)} ({_lim(g['limit'])})" for g in limited]
    push("- **Rules:** each account's total stays the same; no individual stocks are "
         "bought; the amounts in holdings_to_keep stay; each year's loss stays within "
         + ("the limit" if len(within) == 1 and whole else
            "its limit: " + _and(within) if within else "no limit")
         + (f" ({_and(free)}: no limit)" if free and within else "")
         + (f"; international stocks stay within {res['split_band'] * 100:.0f} points of "
            f"{whose}, "
            f"{pct(split, digits=0 if res.get('international_share_set', True) else 1)} of "
            f"your stocks (every stock fund is assumed "
            f"to return the same, so without this rule three past years would pick the "
            f"mix; the rule gives way only where meeting it would cost more than 25 cents "
            f"per dollar moved)" if split is not None else "")
         + (f"; no company above {pct(res['company_cap'])} of your money"
            if res["company_cap"] is not None else "")
         + (f"; tax due now at most {money(res['tax_budget'])}"
            if res["tax_budget"] is not None else "")
         + "; a holding sold at a loss isn't bought in any account.")
    push("- **Funds it may buy:** in an account with funds_available_to_buy, those funds; in "
         "a 401(k), 403(b) or 457 without them, only the funds it holds. Any other account buys, "
         "for each kind of holding, the largest fund it holds in the same Morningstar "
         "category as the fund list's core choice (SPYM for US stocks, IDEV international, "
         "IEMG emerging markets, AGG bonds, SGOV cash), or else the core choice itself. A "
         "fund of another category, such as an option-income fund like JEPI, is kept or "
         "sold but not bought. " + ("Not held now, but allowed: " + "; ".join(
             f"{acc} {sym}" for acc, sym in res["candidates"]) + "."
             if res["candidates"] else ""))
    if res.get("min_sale_value"):
        push(f"- **Sales:** a sale has to be worth at least {money(res['min_sale_value'])} "
             f"over {res['horizon_years']} years, after its tax, or the holding stays as it "
             f"is. This includes moving cash. The loss limits and the company cap come first: "
             f"a sale they need is made even if it is worth less. Each holding sold counts "
             f"as {money(res['min_sale_value'])} against a plan, so between two plans the "
             f"one with fewer sales wins unless the other is worth "
             f"{money(res['min_sale_value'])} more for each extra sale.")
    push("- **Smallest trade:** a purchase is at least $1,000 before rounding down to whole "
         "shares. A sale is at least $1,000, or 1% of the account if that is less, unless "
         "it sells a whole holding or purchase. ETFs are rounded down to whole shares when "
         "bought; mutual and money-market funds trade in dollars.")
    push("- **Losses:** a net loss saves tax on at most $3,000 of income this year; the "
         "rest carries forward. The goal counts the whole loss, because what carries "
         "forward lowers the tax on later gains.")
    push("- **Wash sales:** checked for the same ticker, the same company, and funds in one "
         "near-copy group of the fund list. A fund bought in the same Morningstar category "
         "as one sold at a loss (such as VBTLX after BND) is flagged for you to check: "
         "share classes of one fund, and funds that follow the same index, are not matched "
         "yet.")
    checked = ((["for the household"] if whole else [])
               + [f"for {g['label']} on {_own(g)}" for g in limited])
    push("- **Checks after solving:** the planned holdings are measured again with the "
         "yearly losses above and with what-if's daily data"
         + (f", {_and(checked)}" if len(checked) > 1 or not whole else "")
         + ". If either breaks a limit, the planner aims that limit lower by what was "
           "missed, plus 0.1 point, and solves again.")
    push("- **Solver:** scipy's HiGHS, mixed-integer linear program; it finds the best "
         "plan for this goal and these rules exactly.")
    push("")
    return "\n".join(L)


def _why_cash(res: dict[str, Any]) -> str:
    """Why the plan moves cash into stocks: the assumed returns, and the loss limit
    that sets how much.  Empty when it doesn't."""
    b, a = res["before"], res["after"]
    cy, er = res.get("cash_yield"), res.get("stocks_return")
    up = a["mix"]["stocks"]["your_share"] > b["mix"]["stocks"]["your_share"] + 5e-3
    if not (res.get("cash_sold", 0) >= 0.5 and up and cy and er is not None):
        return ""
    earns = {"today's rates": "earns at today's rates",
             "your file": "earns by your setting"}.get(cy.get("source"),
                                                       "paid over the past year")
    text = (f"the plan assumes stocks return {pct(er, digits=0)} a year, against the "
            f"{pct(cy['yield'], digits=2)} {cy['symbol']} {earns}.")
    years = {y["year"]: y for y in a["years"]}
    bind = [y for y in res.get("binding_years") or [] if y in years]
    if bind:
        y = min(bind, key=lambda y: years[y]["your_money"])
        text += (f" Your {pct(res['limit'], digits=0)} loss limit sets how much: with "
                 f"{pct(a['mix']['stocks']['your_share'])} of your money in stocks, it "
                 f"would have lost {pct(-years[y]['your_money'])} in {y}")
        d = a["daily"]
        if d["performed"] and d["worst"] is not None and d["worst"] < years[y]["your_money"]:
            text += (f" by calendar year, and {pct(-d['worst'])} in {d['worst_year']} by "
                     f"what-if's daily data")
        text += "."
    elif res["limit"] is None:
        # no limit for all accounts together: each group's own limit sets how much
        parts = []
        for g in _groups(res):
            gy = {x["year"]: x for x in g["after"]["years"]}
            g_bind = [x for x in g["binding"] if x in gy]
            if g["limit"] is None or not g_bind:
                continue
            y = min(g_bind, key=lambda x: gy[x]["your_money"])
            its = "its" if len(g["accounts"]) == 1 else "their"
            parts.append(f"{g['label']}, with {pct(g['after']['mix']['stocks']['your_share'])} "
                         f"of {its} money in stocks, would have lost "
                         f"{pct(-gy[y]['your_money'])} in {y}, against {its} "
                         f"{_lim(g['limit'])} limit")
        if parts:
            text += f" Your limits set how much: {'; '.join(parts)}."
    low = next((x for x in res.get("sensitivity") or [] if x["stocks_return"] < er), None)
    if low:
        text += (f" If stocks returned {pct(low['stocks_return'], digits=0)}, the plan would "
                 f"put {pct(low['stocks_share'])} of your money in stocks.")
    return text


def _tax_note(res: dict[str, Any]) -> str:
    if res["tax_now"] < 0:
        return " (a saving: the losses sold are larger than the gains)"
    return ""


def _tax_detail(res: dict[str, Any], s: dict[str, Any]) -> str:
    p = res["tax_now_parts"]
    if res["tax_now"] < 0 and res["loss_carried_forward"] > 0:
        return (" The net loss reduces this year's other income by $3,000, which saves "
                f"{money(-res['tax_now'])} (your income tax rate, "
                f"{pct(-res['tax_now'] / 3000, digits=0)}).")
    if p["losses"] < 0 and p["gains"] > 0:
        return f" Tax on the gains {money(p['gains'])}, less {money(-p['losses'])} saved by the losses."
    return ""


def _tightened(res: dict[str, Any]) -> str:
    why = []
    tries = res["tries"]
    if any(not (t["yearly_ok"] and t.get("near_yearly_ok", True)
                and t.get("retirement_yearly_ok", True)) for t in tries):
        why.append("rounding to whole shares went past the limit")
    if any(not (t["daily_ok"] and t.get("near_daily_ok", True)
                and t.get("retirement_daily_ok", True)) for t in tries):
        why.append("what-if's daily data showed a larger loss than the calendar-year returns")
    text = (" and ".join(why) or "an earlier try went past the limit").capitalize() + \
        ", so the planner aimed lower and solved again."
    held = res.get("held") or []
    if held:
        near = res.get("near") or {}
        ret = res.get("retirement") or {}
        names = {"household": "the household's limit",
                 "near": f"the limit for {near.get('label')}",
                 "retirement": f"the limit for {ret.get('label')}"}
        text += (f" Aiming {' and '.join(names[h] for h in held)} lower couldn't be met "
                 f"with these rules (a holding you keep, for example), so the plan meets "
                 f"{'it' if len(held) == 1 else 'them'} by calendar years only; the daily "
                 f"data's result is in the summary above.")
    return text


def _list(items: list[str]) -> str:
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " or " + items[-1]


def _near_summary(near: dict[str, Any]) -> str:
    """The near-term accounts' own losses before and after, against their limit."""
    nb, na = near["before"], near["after"]
    yb = {y["year"]: y for y in nb["years"]}
    parts = [f"{y['year']} {pct(yb[y['year']]['your_money'], True)} → "
             f"{pct(y['your_money'], True)}" for y in na["years"] if y["judged"]]
    lim = near["limit"]
    if lim is None:
        verdict = f"no limit of {_own(near)}"
    else:
        bad = [y for y in na["years"] if y["judged"] and y["your_money"] < -lim - 1e-9]
        verdict = (f"within {_own(near)} {_lim(lim)} limit in every judged year" if not bad
                   else f"{', '.join(str(y['year']) for y in bad)} past {_own(near)} "
                        f"{_lim(lim)} limit"
                        + ("" if near["reachable"] else "; it can't be reached with these rules"))
    text = (f"{', '.join(parts)}: {verdict}. In stocks: "
            f"{pct(nb['mix']['stocks']['your_share'])} → "
            f"{pct(na['mix']['stocks']['your_share'])}.")
    d = na["daily"]
    if lim is not None and d["performed"] and d["worst"] is not None:
        text += (f" What-if's daily data: worst year {pct(d['worst'], True)} "
                 f"({d['worst_year']})"
                 + ("" if d["within"] is None else ": within it" if d["within"]
                    else ": **past it**") + ".")
    return text


def _push_groups(push, res: dict[str, Any], groups: list[dict[str, Any]]) -> None:
    """Each group of accounts on its own (the retirement accounts, the near-term
    accounts) and the accounts in neither."""
    rest = res.get("other_accounts")
    push("## Losses by group of accounts")
    push("")
    push(("The household's limit is judged on all your money together." if res["limit"]
          is not None else "There is no limit for all your money together.")
         + "".join(f" {g['label']}, {_group(g)}, "
                   + (f"{_has(g)} no limit of {_own(g)}." if g["limit"] is None else
                      ("also " if res["limit"] is not None else "")
                      + f"{_has(g)} a limit of {_own(g)}: {_near_limit_text(g)}.")
                   for g in groups)
         + " Each group's loss on its own money:")
    push("")
    cols = [(f"{g['label']}: before | after |", g) for g in groups]
    if rest:
        cols.append(("Your other accounts: before | after |", rest))
    push("| Year | " + " ".join(c for c, _ in cols))
    push("|---|" + "---:|---:|" * len(cols))
    by = [({y["year"]: y for y in g["before"]["years"]},
           {y["year"]: y for y in g["after"]["years"]}) for _, g in cols]
    for y in groups[0]["after"]["years"]:
        push(f"| {y['year']} |" + "".join(f" {pct(b_[y['year']]['your_money'], True)} | "
                                          f"{pct(a_[y['year']]['your_money'], True)} |"
                                          for b_, a_ in by))
    push("| Stocks |" + "".join(f" {pct(g['before']['mix']['stocks']['your_share'])} | "
                                f"{pct(g['after']['mix']['stocks']['your_share'])} |"
                                for _, g in cols))
    push("")
    if rest:
        push(f"Your other accounts: {', '.join(rest['accounts'])}. Traditional accounts "
             f"count after the withdrawal tax, as everywhere in this report.")
        push("")


def _push_group_table(push, res: dict[str, Any], near: dict[str, Any]) -> None:
    """The plan at other limits for a group of accounts (the near-term accounts,
    the retirement accounts)."""
    retirement = near.get("kind") == "retirement"
    whole = res["limit"] is not None
    push(f"## Other limits for {near['label']}")
    push("")
    their = "its" if len(near["accounts"]) == 1 else "their"
    if whole:
        where = (f"the household's {_lim(res['limit'])} limit still holds" if retirement
                 else f"the stocks go to your other accounts, where the household's "
                      f"{_lim(res['limit'])} limit still holds")
    else:
        where = "your other accounts keep their own limits"
    push(f"A lower limit for {near['label']} keeps more of {their} money in bonds and "
         f"cash; {where}. The same rules, solved again with only this limit changed:")
    push("")
    push(f"| Limit for {near['label']} | {their.title()} stocks | {their.title()} worst past "
         f"year | {their.title()} loss in that year | Household's expected gain a year | "
         f"Tax due now | Taxable stocks sold |")
    push("|---|---:|---:|---:|---:|---:|---:|")
    for x in res[_table_key(near)]:
        g = x["retirement" if retirement else "near"]
        lim = ("none" if x["limit"] is None else _lim(x["limit"]))
        if x["yours"]:
            lim += " (yours)"
        elif x.get("household") and not near["set"]:
            lim += " (the household's)"
        year = (f"{pct(g['worst'], True)} ({g['worst_year']})" if g["worst"] is not None
                else "—")
        loss = None if g["worst"] is None else g["worst"] * g["your_money"]
        push(f"| {lim} | {pct(g['stocks_share'])} | {year} | {money(loss)} | "
             f"{money(x['expected_gain'])} | {money(x['tax_now'])} | "
             f"{money(x['taxable_stocks_sold'])} |")
    push("")
    note = "Your row is this plan; the others are before rounding to whole shares."
    if near.get("limit") is not None and near.get("limit_used") is not None:
        margin = near["limit"] - near["limit_used"]
        if margin > 5e-4:
            note += (f" Each was aimed {margin * 100:.1f} points below its limit, "
                     f"as this plan was.")
    key = ("max_loss_in_one_year_retirement_accounts" if retirement
           else "max_loss_in_one_year_taxable_accounts")
    push(note + " To change the limit, answer the question `plan` asks, or set "
         f"settings.{key} in the household file (\"none\" for no limit of {_own(near)}"
         + (", \"same as all accounts\" to follow the household's limit"
            if whole and not retirement else "") + ").")
    push("")


# --------------------------------------------------------------------------
# the simulation of other limits over 10 years
# --------------------------------------------------------------------------
def _signed(x: float) -> str:
    """+$1,234, -$1,234 or $0."""
    m = money(x)
    return m if m in ("$0", "—") or m.startswith("-") else "+" + m


def _share(x: float) -> str:
    return f"{x * 100:.0f}%"


def _column_note(c: dict[str, Any], sim: dict[str, Any]) -> str:
    h = sim["history"]
    if c["kind"] == "planner":
        return (": the planner's stock return as the average single year, which is how "
                "the planner uses it")
    if c["kind"] == "history":
        return (f": the S&P 500's years as they were, {pct(h['stocks_compound'])} a year "
                f"over {h['first']}-{h['last']}; the middle 10-year path does better because "
                f"the worst decades fall further below it than the best rise above it")
    if c["kind"] == "range":
        return ": each path gets its own rate, drawn evenly from this range"
    return ": the middle 10-year path at this rate"


def _row_group(x: dict[str, Any], key: str) -> dict[str, Any]:
    """A table row's numbers for its own group of accounts (the household's for the
    all-accounts table)."""
    if key == "near_table":
        return x["near"]
    if key == "retirement_table":
        return x["retirement"]
    return x


def _push_simulation(push, res: dict[str, Any]) -> None:
    """Each table of other limits run through the same simulated 10-year paths."""
    sim = res.get("simulation")
    if not sim:
        if res.get("simulation_note"):
            push("## Other limits over 10 years")
            push("")
            push(res["simulation_note"])
            push("")
        return
    cols, h = sim["columns"], sim["history"]
    main = next((c for c in cols if c["kind"] == "history"), cols[0])
    push(f"## Other limits over 10 years: {sim['paths']:,} simulated paths")
    push("")
    push(f"The tables of other limits show each limit's plan in the worst past year. Here "
         f"each of their rows runs through the same {sim['paths']:,} ten-year paths, made "
         f"from the real years {h['first']}-{h['last']}, and is compared with your plan: the "
         f"dollars of your money it would have more (+) or less (-), and in brackets the "
         f"share of paths where it would have less. The middle result is the one half the "
         f"paths beat; 1 in 10 bad is worse than 9 paths in 10. Cash earns today's "
         f"{pct(sim['cash_yield'], digits=2)} a year unless said otherwise, and taxes are "
         f"counted as in the rest of this plan.")
    push("")
    push("| Stock return | Middle 10-year path, a year | Average single year |")
    push("|---|---:|---:|")
    for c in cols:
        push(f"| {c['label']}{_column_note(c, sim)} | {pct(c['middle'])} | "
             f"{pct(c['average'])} |")
    push("")
    head = " | ".join(c["label"] for c in cols)
    rule = "---:|" * len(cols)
    for t in sim["tables"]:
        key = t["key"]
        plan_rows = res.get(key) or []
        whose = ("your money" if key == "limit_table" else f"the money in {t['label']}")
        push(f"### {'All your accounts' if key == 'limit_table' else t['label']} "
             f"at other limits")
        push("")

        def lim(x):
            text = "none" if x["limit"] is None else _lim(x["limit"])
            return text + (" (yours)" if x["yours"] else "")

        def cells(row, case, horizon, kind="middle"):
            if row["yours"]:
                return ["your plan"] * len(cols)
            out = []
            for c in cols:
                v = row["vs"][case][c["key"]][str(horizon)]
                out.append(f"{_signed(v['median'])} ({_share(v['behind'])})" if kind == "middle"
                           else f"{_signed(v['bad'])} / {_signed(v['good'])}")
            return out

        push("After 10 years, against your plan: the middle result (share of paths behind).")
        push("")
        push(f"| Limit | In stocks | {head} |")
        push(f"|---|---:|{rule}")
        for row, x in zip(t["rows"], plan_rows):
            g = _row_group(x, key)
            push(f"| {lim(row)} | {pct(g['stocks_share'])} | "
                 + " | ".join(cells(row, "today", 10)) + " |")
        push("")
        push("After 10 years, against your plan: 1 in 10 bad / 1 in 10 good.")
        push("")
        push(f"| Limit | {head} |")
        push(f"|---|{rule}")
        for row in t["rows"]:
            push(f"| {lim(row)} | " + " | ".join(cells(row, "today", 10, "range")) + " |")
        push("")
        push("After 1 year, against your plan: the middle result (share of paths behind).")
        push("")
        push(f"| Limit | {head} |")
        push(f"|---|{rule}")
        for row in t["rows"]:
            push(f"| {lim(row)} | " + " | ".join(cells(row, "today", 1)) + " |")
        push("")
        push(f"The biggest fall of {whose} within 10 years, from a year-end high to a later "
             f"year-end low, with stock returns as in the {main['label']} column. The column "
             f"\"1 in 10, all stock returns\" gives the lowest and highest 1-in-10 fall over "
             f"all the stock returns tried. The worst past year is the table's above.")
        push("")
        push("| Limit | Worst past year | Middle | 1 in 10 | 1 in 10, all stock returns | "
             "1 in 100 |")
        push("|---|---|---:|---:|---:|---:|")
        for row, x in zip(t["rows"], plan_rows):
            g = _row_group(x, key)
            worst = g.get("worst")
            past = (f"{g['worst_year']}: {pct(worst, True)} ({money(worst * g['your_money'])})"
                    if worst is not None else "—")
            f = row["falls"][main["key"]]
            every = [row["falls"][c["key"]]["one_in_10"] for c in cols]
            push(f"| {lim(row)} | {past} | {money(f['middle'])} ({_share(f['middle_share'])}) | "
                 f"{money(f['one_in_10'])} ({_share(f['one_in_10_share'])}) | "
                 f"{money(min(every))} to {money(max(every))} | "
                 f"{money(f['one_in_100'])} ({_share(f['one_in_100_share'])}) |")
        push("")
        push("If cash earns, after the first year, the T-bill rate of each year drawn "
             f"({pct(h['bills_average'])} a year on average over {h['first']}-{h['last']}): "
             "after 10 years, against your plan, the middle result (share of paths behind).")
        push("")
        push(f"| Limit | {head} |")
        push(f"|---|{rule}")
        for row in t["rows"]:
            push(f"| {lim(row)} | " + " | ".join(cells(row, "bills", 10)) + " |")
        push("")
    push("How the paths were made, and what they leave out:")
    push("")
    push(f"- **Paths:** runs of consecutive years from {h['first']}-{h['last']}, averaging "
         f"{sim['mean_run']} years, so stretches like 1929-1932 and 2000-2002 stay together. "
         f"Every year is equally likely to be drawn, and every row uses the same paths. "
         f"Yearly returns of the S&P 500 with dividends, 3-month T-bills, 10-year Treasury "
         f"bonds and Baa corporate bonds are from Aswath Damodaran's table at NYU Stern.")
    push("- **Stocks:** every holding that isn't cash or bonds follows the S&P 500, "
         "including international, sector, real-estate, commodity and option-income funds. "
         "Each column multiplies every year's growth by one number, so good and bad years "
         "keep their pattern and only the level moves.")
    singles, short = sim.get("single_stocks") or [], sim.get("single_stocks_as_index") or []
    parts = []
    if singles:
        names = _and([f"{x['symbol']} ({x['first']}-{x['last']})" for x in singles])
        one = len(singles) == 1
        parts.append(f"{names} follow{'s' if one else ''} the S&P 500 plus "
                     f"{'its' if one else 'their'} own swings: each year one of "
                     f"{'its' if one else 'their'} past yearly gaps to SPY, with the past "
                     f"lead removed so that {'its' if one else 'each one'}'s average year is "
                     f"the S&P 500's. Those swings lower the middle result.")
    if short:
        one = len(short) == 1
        parts.append(f"{_and(short)} {'has' if one else 'have'} under 5 years of prices, so "
                     f"{'it follows' if one else 'they follow'} the S&P 500.")
    if parts:
        push("- **Single companies:** " + " ".join(parts))
    b = sim["bonds"]
    mix = b["mix"]
    push(f"- **Bonds:** a mix fitted to AGG ({mix['treasury']:.2f} of the 10-year Treasury, "
         f"{mix['baa']:.2f} of Baa corporate bonds, {mix['bills']:.2f} of T-bills)"
         + (f", and AGG's own returns for {b['own_years'][0]}-{b['own_years'][1]}"
            if b.get("own_years") else "")
         + "; moved so they average each bond fund's yield today.")
    push("- **Cash:** each cash holding earns what it pays today, or, in the last table "
         "of each group, the T-bill rate of the year drawn, in proportion to what it pays "
         "today.")
    push(f"- **Taxes:** as in the rest of this plan, the yearly tax on interest and "
         f"dividends in taxable accounts; tax on gains not yet sold isn't subtracted. Each "
         f"row starts after its trades, less the tax due now and {pct(res['trade_cost'])} "
         f"of what it trades. No money is added or taken out.")
    fl = sim["index_falls"]
    push(f"- **Falls:** the paths fall further than real decades did. In 1 path in 10, the "
         f"S&P 500 alone falls {_share(fl['paths_one_in_10'])} or more at some point within "
         f"the 10 years; in 1 in 10 of the real 10-year stretches since {h['first']}, it fell "
         f"{_share(fl['real_one_in_10'])} or more. A path can join bad years from different "
         f"decades.")
    push("- **Prices today:** stock returns don't depend on what stocks cost today; each "
         "column's level holds for all 10 years.")
    push("- To change the columns, set settings.stock_returns_to_simulate in the household "
         "file (for example [\"history\", \"12%\"], or \"none\" to leave this section "
         "out); `plan --no-simulation` leaves it out for one run.")
    push("")

