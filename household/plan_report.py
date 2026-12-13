"""Write the household plan as Markdown (the JSON is the plan dict itself)."""
from __future__ import annotations

from typing import Any

from .render import (ACCOUNT_KIND, _and, _and_comma, _lim, _num, fund_yield_lines, money,
                     pct)
from .schema import CASH_SYMBOLS

# what each kind of account is, for the headings of the trades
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


def _group(near: dict) -> str:
    """What the accounts under a group's limit are, in the file's words."""
    s = "" if len(near["accounts"]) == 1 else "s"
    if near.get("kind") == "retirement":
        return (f"the account{s} listed under retirement_accounts_limit_applies_to"
                if near.get("listed") else f"your retirement account{s}")
    return (f"the account{s} listed under taxable_accounts_limit_applies_to"
            if near.get("listed") else f"your taxable account{s}")


def _these(near: dict[str, Any]) -> str:
    """'this account' or 'these accounts': a group of accounts, named again."""
    return "this account" if len(near["accounts"]) == 1 else "these accounts"


LOSSES = "Losses in past bad years, before and after"     # the section with the daily years


def _groups(res: dict[str, Any]) -> list[dict[str, Any]]:
    """The groups of accounts the report shows on their own: the retirement
    accounts, then the near-term (taxable) accounts."""
    return [g for g in (res.get("retirement"), res.get("near")) if g]


def _table_key(g: dict[str, Any]) -> str:
    """Where the plan keeps a group's table of other limits."""
    return "retirement_table" if g.get("kind") == "retirement" else "near_table"


def _limit_line(g: dict[str, Any], whole: bool) -> str:
    """'Brokerage (your taxable account): 10% of the value of this account.'"""
    who = f"{g['label']} ({_group(g)})"
    if g["limit"] is None:
        return f"{who}: no limit for {_these(g)} alone."
    return (f"{who}: {_lim(g['limit'])} of the value of {_these(g)}"
            + (", the same as for all your accounts together" if whole and not g["set"]
               else "") + ".")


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
    push(f"{res.get('source') or 'household file'} · {res['as_of']}")
    push("")
    push("Your loss limits for one calendar year:")
    push("")
    if whole:
        push(f"- All your accounts together: {_lim(limit)} of your money.")
    for g in groups:
        push(f"- {_limit_line(g, whole)}")
    if not whole:
        push("- All your accounts together: no limit.")
    if free:
        one = len(free) == 1
        push(f"- {_and(free)}: no limit at all, so the plan puts {'it' if one else 'them'} "
             f"where {'it is' if one else 'they are'} expected to grow the most.")
    push("")
    push("The trades below are suggestions, based on rough estimates of returns and tax "
         "rates. Check them before you trade. This is not tax advice.")
    push("")

    # ---- summary -----------------------------------------------------------
    push("## Summary")
    push("")
    real = real_trades(trades)
    n_acc = len({t["account"] for t in real})
    if real:
        n_t = len(real)
        push(f"- **Trades:** {n_t} trade{'s' if n_t != 1 else ''} in {n_acc} "
             f"account{'s' if n_acc != 1 else ''}, " + _tax_note(res))
    else:
        push("- **No trades.** Your accounts already hold what the planner would choose.")
    checks = [(w, x) for w in res["wash_sales"] for x in w["check"]]
    for w, x in checks:
        push(f"- **Check before trading:** the IRS may count {x} as the same holding as "
             f"{', '.join(w['sold'])}, which the plan sells at a loss. If it does, you can't "
             f"deduct the loss (see \"Wash-sale calendar\").")
    judged = [y for y in a["years"] if y["judged"]]
    bad = [y for y in judged if whole and y["your_money"] < -limit - 1e-9]
    if not whole:
        verdict = "There is no limit for all your accounts together."
    elif not bad:
        verdict = f"Each of these years stays within your {_lim(limit)} limit."
    elif res["reachable"]:
        verdict = (f"{_and([str(y['year']) for y in bad])} "
                   f"{'is' if len(bad) == 1 else 'are'} still past your {_lim(limit)} "
                   f"limit after rounding to whole shares.")
    else:
        worst = min(bad, key=lambda y: y["your_money"])
        verdict = (f"Your {_lim(limit)} limit can't be met with these rules; the closest the "
                   f"plan gets is {pct(worst['your_money'], True)} in {worst['year']}.")
    text = (f"{pct(b['mix']['stocks']['your_share'])} in stocks now, "
            f"{pct(a['mix']['stocks']['your_share'])} after the trades. "
            f"{_years_text(b['years'], a['years'], 'all your accounts together')} {verdict}")
    if a["daily"]["performed"] and a["daily"]["worst"] is not None:
        text += " " + _daily_text(a["daily"], judge=whole)
    push(f"- **All accounts:** {text}")
    for g in groups:
        push(f"- **{g['label']}:** {_near_summary(g)}")
    why_cash = _why_cash(res)
    if why_cash:
        push(f"- **Why money moves from cash to stocks:** {why_cash}")
    intl = res.get("international") or {}
    if res.get("international_share") is not None and intl.get("after") is not None:
        share, band = res["international_share"], res["split_band"]
        lo, hi = max(0.0, share - band), min(1.0, share + band)
        off = intl["after"] < lo - 5e-4 or intl["after"] > hi + 5e-4
        points = f"{band * 100:.0f} percentage points"
        keep = (f"The plan keeps this share between {_lim(lo)} and {_lim(hi)}: the "
                f"{pct(share, digits=0)} you set, give or take {points}."
                if res.get("international_share_set", True) else
                f"The plan keeps this share within {points} of today's share. To choose the "
                f"share yourself, set \"target_international_share_of_stocks\" in the settings "
                f"of your household file.")
        now = (f"{pct(intl['before'])} of your stocks now, {pct(intl['after'])} after the "
               f"trades" if intl["before"] is not None else
               f"{pct(intl['after'])} of your stocks after the trades")
        push(f"- **International stocks:** {now}. {keep}"
             + (" The plan goes outside this range because staying inside it would lower "
                "the expected gain over 10 years by more than 25 cents for each dollar "
                "outside it." if off else ""))
    eg = res.get("expected_gain")
    if eg:
        tables = ((["\"Other loss limits\""] if res.get("limit_table") else [])
                  + [f"\"Other limits for {g['label']}\"" for g in groups
                     if res.get(_table_key(g))])
        push(f"- **Expected gain in an average year:** {money(eg['before'])} now, "
             f"{money(eg['after'])} after the trades. This is what all your accounts together "
             f"are expected to earn in one year if stocks return "
             f"{pct(s['expected_returns']['stocks'], digits=0)}, which is the average of good "
             f"and bad years, and {_cash_earns(res)}.{_bad_year_text(a)} {_counted(res)} A "
             f"lower loss limit gives a smaller expected gain"
             + (f": see the table{'s' if len(tables) > 1 else ''} {_and(tables)}"
                if tables else "") + ".")
    push(f"- **Yearly tax on dividends and interest:** {money(b['yearly_tax'])} now, "
         f"{money(a['yearly_tax'])} after the trades.")
    if a["companies"]:
        c0 = a["companies"][0]
        before_c = next((c for c in b["companies"] if c["company"] == c0["company"]), None)
        shares = (f"{pct(before_c['share'])} of your money now, {pct(c0['share'])} after the "
                  f"trades" if before_c else
                  f"{pct(c0['share'])} of your money after the trades")
        push(f"- **Largest company:** {c0['company']}, counting its shares inside your funds: "
             f"{shares}.")
    # each limit in force: who, the limit, and what the plan aimed at
    lims = ([("all your accounts together", limit, res["limit_used"])] if whole else [])
    lims += [(g["label"], g["limit"], g["limit_used"]) for g in groups
             if g["limit"] is not None]
    tights = [u < lim_ - 1e-9 for _, lim_, u in lims]
    if any(tights) or res.get("fell_back"):
        push(f"- **{_aimed(lims, tights)}** {_tightened(res)}")
    for m in res.get("menu_missing", []):
        head = (f"{m['account']} can only buy the funds it holds now ({_and(m['funds'])})"
                if m["funds"] else f"{m['account']} can't buy any fund")
        push(f"- **{head}**, because "
             f"your household file doesn't list the funds it offers. To let the planner "
             f"choose among them, list them in that account as \"funds_available_to_buy\": "
             f"[\"...\", \"...\"].")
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
        push(f"### {acc['account']}, {ACCOUNT_KIND.get(acc['type'], acc['type'])}")
        push("")
        taxable = acc["type"] == "taxable"
        if taxable:
            push("| Trade | Holding | Bought on | Shares | Amount | Gain or loss | Tax due | "
                 "Why |")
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
            together = (f"cost {money(res['tax_now'])} of tax" if res["tax_now"] >= 0 else
                        f"save {money(-res['tax_now'])} of tax")
            push(f"The tax column shows each sale on its own. Together, the sales {together} "
                 f"this year, because a net loss can lower your other income by at most "
                 f"$3,000 a year (see \"Tax\" below).")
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
        years = res["horizon_years"]
        push(f"For each sale, the planner also worked out the best plan that keeps the "
             f"holding instead; that plan still meets {the_limit} by selling something "
             f"else. \"Worth over {years} years\" is how much more money you are expected to "
             f"have after {years} years if you make the sale than if you keep the holding: the "
             f"extra growth the sale is expected to bring, after the yearly tax on dividends "
             f"and interest, minus the tax the sale costs now. A sale is made only "
             f"if it is worth at least {floor}, unless {the_limit} or the limit on any one "
             f"company requires it."
             + (f" If keeping a holding would mean selling other holdings instead (see the "
                f"last column), each of those sales also counts {floor} against that plan, "
                f"so a sale worth less than {floor} can still be made." if instead else ""))
        push("")
        push(f"| Account | Holding | Sold | Tax due now | Worth over "
             f"{res['horizon_years']} years |" + (" If you keep it, the plan sells instead |"
                                                    if instead else ""))
        push("|---|---|---:|---:|---:|" + ("---|" if instead else ""))
        for v in values:
            sym = ("cash already in the account" if v["symbol"] in CASH_SYMBOLS
                   else v["symbol"])
            tax = money(v["tax"]) if v.get("taxable", True) else "—"
            worth = money(v["worth"]) if v["worth"] is not None else ""
            if v["needed_for"]:
                needed = _needed_text(v["needed_for"], res)
                worth = (f"{worth}. {needed[0].upper()}{needed[1:]}." if worth
                         else f"Not worked out: {needed}.")
            elif v.get("unsolved"):
                worth = "Unknown: the solver couldn't finish the plan that keeps this holding."
            line = f"| {v['account']} | {sym} | {money(v['sold'])} | {tax} | {worth} |"
            if instead:
                others = [] if v["needed_for"] else v.get("instead") or []
                line += (" " + ", ".join(f"{o['account']} {o['symbol']} ({money(o['dollars'])})"
                                         for o in others) + " |") if others else " — |"
            push(line)
        push("")

    # ---- accounts before and after -----------------------------------------
    push("## Each account before and after the trades")
    push("")
    push("| Account | Holding | Before the trades | After the trades | Change |")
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
        net = res["net_gain"]
        push(f"- **Sales in taxable accounts:** {money(gains)} of gains and {money(losses)} "
             f"of losses, so a net {'gain' if net >= 0 else 'loss'} of {money(abs(net))}.")
        head = (f"Tax saved now: {money(-res['tax_now'])}" if res["tax_now"] <= -0.5
                else f"Tax due now: {money(res['tax_now'])}")
        push(f"- **{head}.**" + _tax_detail(res, s))
        if res["loss_carried_forward"] > 0:
            push(f"- **Loss carried forward to later years: "
                 f"{money(res['loss_carried_forward'])}.** It lowers the tax on gains in "
                 f"those years.")
    else:
        push("- **No sale in your taxable accounts has a gain or a loss**, so no tax is due "
             "now.")
    push(f"- **Yearly tax on dividends and interest:** {money(b['yearly_tax'])} now, "
         f"{money(a['yearly_tax'])} after the trades.")
    push("")

    # ---- losses and mix ----------------------------------------------------
    push("## Losses in past bad years, before and after")
    push("")
    push("The return of all your accounts together in each calendar year, worked out from each "
         "holding's own return that year, weighted by how much of your money is in it. For a "
         "year in which a holding has no price data, a similar fund stands in for it. These "
         "are the same numbers as in the report of the `check` command.")
    push("")
    push("| Year | Before the trades | After the trades |"
         + (f" Within your {_lim(limit)} limit? |" if whole else ""))
    push("|---|---:|---:|" + ("---|" if whole else ""))
    for yb_, ya in zip(b["years"], a["years"]):
        push(_year_row(yb_, ya, limit))
    push("")
    if whole and not all(y["judged"] for y in a["years"]):
        push("A dash means that price data covers less than 90% of your money in that year, "
             "so that year isn't checked against the limit.")
        push("")
    _push_daily_years(push, a, groups)
    if groups:
        _push_groups(push, res, groups)
    rows = res.get("limit_table") or []
    if rows:
        push("## Other loss limits")
        push("")
        push("Each row is the plan worked out again with a different limit for all your "
             "accounts together; everything else stays the same. A lower limit means a "
             "smaller loss in a year like 2008, and a smaller expected gain in an average "
             "year, counted as in the summary. " + _counted(res))
        push("")
        with_g = [g for g in groups if g["limit"] is not None]
        push("| Limit for all your accounts | Your money in stocks | Your worst past year | "
             "Your loss in that year | "
             + "".join(f"Worst past year for {g['label']} | " for g in with_g)
             + "Expected gain in an average year | Tax due now |")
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
        note = _rows_note(res.get("limit_margin", 0), rows)
        for g in with_g:
            note += (f" The limit for {g['label']} stays at {_lim(g['limit'])} in every row."
                     if g["set"] else
                     f" The limit for {g['label']} is the row's limit in every row, because "
                     f"it follows the limit for all your accounts together.")
        push(note + " The loss in dollars is that year's return applied to what your money "
                    "is worth today.")
        push("")
    for g in groups:
        if res.get(_table_key(g)):
            _push_group_table(push, res, g)
    push("## Mix of your money, before and after the trades")
    push("")
    push("| Kind of investment | Before the trades | After the trades |")
    push("|---|---:|---:|")
    mix_before = {r["group"]: r for r in b["mix"]["rows"]}
    mix_after = {r["group"]: r for r in a["mix"]["rows"]}
    for g in dict.fromkeys(list(mix_before) + list(mix_after)):
        rb, ra = mix_before.get(g), mix_after.get(g)
        label = (rb or ra)["label"]
        push(f"| {label} | {pct(rb['your_share'] if rb else 0.0)} | "
             f"{pct(ra['your_share'] if ra else 0.0)} |")
    push(f"| All stocks | {pct(b['mix']['stocks']['your_share'])} | "
         f"{pct(a['mix']['stocks']['your_share'])} |")
    push("")

    # ---- wash sales --------------------------------------------------------
    push("## Wash-sale calendar")
    push("")
    if res["wash_sales"]:
        push("You can't deduct a loss if you buy the same holding in any of your accounts "
             "within 30 days before or after the sale (a wash sale). The planner also counts "
             "funds that its fund list marks as near-copies of each other as the same "
             "holding.")
        push("")
        for w in res["wash_sales"]:
            push(f"- **{_and(w['sold'])}, sold at a loss of {money(w['loss'])}:** don't buy "
                 f"{_list(w['dont_buy'])} in any account until {w['until']}.")
            if w["near_copies"]:
                push(f"  - Don't buy these {len(w['near_copies'])} funds either, which the "
                     f"fund list counts as near-copies: {', '.join(w['near_copies'])}.")
            for x in w["automatic"]:
                push(f"  - Pause this automatic purchase until then, or part of the loss won't "
                     f"count: {x}.")
            for x in w["check"]:
                push(f"  - **Check {x} before you buy it**, in the trades above or with new "
                     f"contributions: it is in the same Morningstar category as the fund "
                     f"sold. If it is another share class of the same fund, or follows the "
                     f"same index, the IRS may count it as the same holding, and you can't "
                     f"deduct the loss. The planner can't tell these cases apart yet.")
    else:
        push("_No holding is sold at a loss._")
    push("")

    # ---- new money ---------------------------------------------------------
    if res["contributions"]:
        push("## New money")
        push("")
        for c in res["contributions"]:
            added = f"the {money(c['amount'])} you add each {c['every']}"
            put = (f"put all of {added} into {next(iter(c['split']))}"
                   if len(c["split"]) == 1 else
                   f"of {added}, put " + _and([f"{money(v)} into {k}"
                                               for k, v in c["split"].items()]))
            same = list(c["split"]) == [c["now"]]
            push(f"- **{c['account']}:** {put}. "
                 + ("That is where it goes now." if same else
                    f"Now it all goes into {c['now']}."))
        push("")

    # ---- alternatives ------------------------------------------------------
    if res["alternatives"]:
        push("## Other limits on the tax due now")
        push("")
        push("Each row is the plan worked out again with a different limit on the tax due "
             "now; everything else stays the same.")
        push("")
        push("| Limit on the tax due now | Tax due now | Worst past year | Within your loss "
             "limits? | Your money in stocks | Stocks sold in taxable accounts |")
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
    push("Each row is the plan worked out again with a different stock return; everything "
         "else stays the same. The row marked \"(yours)\" is the plan in this report; the "
         "other rows are not rounded to whole shares.")
    push("")
    push("| Stocks return a year | Your money in stocks | Tax due now | Stocks sold in "
         "taxable accounts | Yearly tax on dividends and interest |")
    push("|---:|---:|---:|---:|---:|")
    push(f"| {pct(s['expected_returns']['stocks'], digits=0)} (yours) | "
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
            push(f"- **{x['account']} {x['symbol']}:** {x['why']}")
        push("")

    L.extend(fund_yield_lines(res.get("fund_yields") or [], res.get("treasury") or {}))

    # ---- how --------------------------------------------------------------
    push("## How it was worked out")
    push("")
    n_years = res["horizon_years"]
    yields = ("what their bonds yield today (see \"What cash and bond funds earn\")"
              if (res.get("treasury") or {}).get("used") else
              "what they paid out over the past year")
    push(f"- **Goal:** the planner looks for the plan with which you are expected to have the "
         f"most money after {n_years} years. It counts the yearly tax on dividends and "
         f"interest in taxable accounts, the tax on sales, and a cost of "
         f"{pct(res['trade_cost'])} of each dollar traded. It expects stocks to return "
         f"{pct(s['expected_returns']['stocks'])} in an average year, and cash and bond funds "
         f"to earn {yields}.")
    push("- **Rules the plan follows:**")
    push("  - Money doesn't move between accounts: each account's total stays the same.")
    push("  - No single company's stock is bought.")
    push("  - The amounts listed under \"holdings_to_keep\" stay as they are.")
    limited = [g for g in groups if g["limit"] is not None]
    within = ([f"{_lim(limit)} for all your accounts together"] if whole else []) + [
        f"{_lim(g['limit'])} for {g['label']}" for g in limited]
    if within:
        push(f"  - In each past bad year, the loss stays within your "
             f"limit{'s' if len(within) > 1 else ''}: {_and_comma(within)}."
             + (f" {_and(free)} {'has' if len(free) == 1 else 'have'} no limit." if free
                else ""))
    split = res.get("international_share")
    if split is not None:
        points = f"{res['split_band'] * 100:.0f} percentage points"
        whose = (f"the share you set, {pct(split, digits=0)} of your stocks"
                 if res.get("international_share_set", True) else
                 f"today's share, {pct(split)} of your stocks")
        push(f"  - International stocks stay within {points} of {whose}. The planner expects "
             f"every stock fund to return the same, so without this rule the mix would be "
             f"decided only by how the funds did in the past bad years above. The rule gives "
             f"way where keeping it would lower the expected gain over {n_years} years by "
             f"more than 25 cents for each dollar outside the range.")
    if res["company_cap"] is not None:
        push(f"  - No company is more than {pct(res['company_cap'])} of your money, counting "
             f"its shares inside your funds.")
    if res["tax_budget"] is not None:
        push(f"  - The tax due now is at most {money(res['tax_budget'])}.")
    push("  - A holding sold at a loss isn't bought in any account.")
    push("- **Funds the plan may buy:** an account that lists \"funds_available_to_buy\" buys "
         "only those funds. A 401(k), 403(b) or 457 account that doesn't list them buys only "
         "the funds it already holds. Any other account buys one fund for each kind of "
         "investment: the largest fund it holds in the same Morningstar category as the fund "
         "list's main choice for that kind, or else the main choice itself. The main choices "
         "are SPYM for US stocks, IDEV for international stocks, IEMG for emerging markets, "
         "AGG for bonds and SGOV for cash. A fund in another category, such as an "
         "option-income fund like JEPI, can be kept or sold, but not bought.")
    if res["candidates"]:
        by_acc: dict[str, list[str]] = {}
        for acc, sym in res["candidates"]:
            by_acc.setdefault(acc, []).append(sym)
        push("  - Funds the plan may buy that you don't hold now: "
             + "; ".join(f"{acc}: {_and(syms)}" for acc, syms in by_acc.items()) + ".")
    if res.get("min_sale_value"):
        v = money(res["min_sale_value"])
        push(f"- **Sales:** a holding is sold only if you are expected to have at least {v} "
             f"more after {n_years} years with the sale than without it, counting its tax. "
             f"This includes moving cash. The loss "
             f"limits come first, and so does a limit on any one company if you set one: a "
             f"sale they need is made even if it is worth less. To do this, the planner "
             f"counts each holding sold as {v} against a plan, so of two plans, the one with "
             f"fewer sales is chosen unless the other is worth {v} more for each extra sale.")
    push("- **Smallest trade:** each purchase is at least $1,000 before it is rounded down to "
         "whole shares. Each sale is at least $1,000, or 1% of the account if that is less, "
         "unless it sells all of a holding or all of one purchase. ETFs are bought in whole "
         "shares, rounded down; mutual funds and money-market funds are bought in dollars.")
    push("- **Losses:** a net loss lowers this year's taxable income by at most $3,000; the "
         "rest carries forward to later years. The planner counts the whole loss, because "
         "the part that carries forward lowers the tax on later gains.")
    push("- **Wash sales:** the planner checks for purchases of the same ticker, of the same "
         "company, and of funds that its fund list marks as near-copies of each other. If a "
         "fund bought is in the same Morningstar category as one sold at a loss (such as "
         "VBTLX after BND), the report asks you to check it, because the planner can't yet "
         "tell whether two funds are share classes of one fund or follow the same index.")
    checked = ((["for all your accounts together"] if whole else [])
               + [f"for {g['label']}" for g in limited])
    push("- **Checks after solving:** after rounding to whole shares, the planner measures "
         f"the plan again, with the calendar-year returns above and with daily prices (see "
         f"\"{LOSSES}\")"
         + (f", {_and_comma(checked)}" if checked else "")
         + ". If the calendar-year check finds a loss past a limit, the planner aims 0.1 "
           "percentage point lower; if the daily check does, it aims lower by how far the loss "
           "went past the limit, plus 0.1 point. Then it solves again.")
    push("- **Solver:** HiGHS, a solver for mixed-integer linear programs (from scipy). It "
         "finds the best plan for this goal under these rules.")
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
    y_ = pct(cy["yield"], digits=2)
    earns = {"today's rates": f"pays {y_} at today's rates",
             "your file": f"pays {y_} by your setting"}.get(cy.get("source"),
                                                          f"paid {y_} over the past year")
    text = (f"the plan assumes stocks return {pct(er, digits=0)} a year, while "
            f"{cy['symbol']} {earns}.")
    years = {y["year"]: y for y in a["years"]}
    bind = [y for y in res.get("binding_years") or [] if y in years]
    if bind:
        y = min(bind, key=lambda y: years[y]["your_money"])
        text += (f" Your {_lim(res['limit'])} loss limit decides how much moves: with "
                 f"{pct(a['mix']['stocks']['your_share'])} of your money in stocks, all your "
                 f"accounts together would have lost {pct(-years[y]['your_money'])} in {y}")
        d = a["daily"]
        if d["performed"] and d["worst"] is not None and d["worst"] < years[y]["your_money"]:
            text += (f" with calendar-year returns, and {pct(-d['worst'])} in "
                     f"{d['worst_year']} based on daily prices")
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
            parts.append(f"With {pct(g['after']['mix']['stocks']['your_share'])} in stocks, "
                         f"{g['label']} would have lost {pct(-gy[y]['your_money'])} in {y}; "
                         f"the limit for {_these(g)} is {_lim(g['limit'])}.")
        if parts:
            text += " Your loss limits decide how much moves. " + " ".join(parts)
    low = next((x for x in res.get("sensitivity") or [] if x["stocks_return"] < er), None)
    if low:
        text += (f" If stocks returned {pct(low['stocks_return'], digits=0)} a year instead "
                 f"of {pct(er, digits=0)}, the plan would put {pct(low['stocks_share'])} of "
                 f"your money in stocks.")
    return text


def _needed_text(needed: str, res: dict[str, Any]) -> str:
    """'the sale is needed to keep Brokerage within its 2% limit': why a sale is made
    even though it is worth less than the smallest sale (``needed`` is the planner's
    sale_values "needed_for")."""
    limit = res["limit"]
    if needed == "the loss limit":
        return ("the sale is needed to keep all your accounts together within your "
                f"{_lim(limit)} loss limit" if limit is not None else
                "the sale is needed for your loss limit")
    for g in _groups(res):
        if needed == f"the limit for {g['label']}" and g["limit"] is not None:
            return (f"the sale is needed to keep {g['label']} within the "
                    f"{_lim(g['limit'])} limit for {_these(g)}")
    return {"the international share": "the sale is needed to keep international stocks "
                                       "near their share of your stocks",
            "the company cap": "the sale is needed for your limit on any one company",
            "the tax budget": "the sale is needed for your limit on the tax due now",
            "the company cap and the tax budget": "the sale is needed for your limits on "
                                                  "any one company and on the tax due now",
            }.get(needed, f"the sale is needed for {needed}")


def _cash_earns(res: dict[str, Any]) -> str:
    """What cash and bond funds are expected to earn, in words."""
    if (res.get("treasury") or {}).get("used"):
        return "cash and bond funds earn today's yields"
    return "cash and bond funds earn what they paid out over the past year"


def _bad_year_text(a: dict[str, Any]) -> str:
    """' Single years can be far from it: in 2008, all your accounts together would have
    lost $130,364 after the trades.'  The worst past bad year after the trades, if it
    lost money."""
    judged = [y for y in a["years"] if y["judged"] and y["your_money"] is not None]
    if not judged:
        return ""
    w = min(judged, key=lambda y: y["your_money"])
    if w["your_money"] >= 0:
        return ""
    return (f" Single years can be far from it: in {w['year']}, all your accounts together "
            f"would have lost {money(-w['your_money'] * a['your_money'])} after the trades.")


def _counted(res: dict[str, Any]) -> str:
    """How the expected gain counts taxes: after the yearly tax in taxable accounts,
    and traditional accounts after the tax due when you withdraw."""
    text = ("The gain in taxable accounts is counted after the yearly tax on dividends and "
            "interest.")
    trad = [x["account"] for x in res.get("accounts") or [] if x.get("type") == "traditional"]
    w = (res.get("settings") or {}).get("withdrawal_tax")
    if trad and w:
        digits = 0 if abs(w * 100 - round(w * 100)) < 1e-9 else 1
        text += (f" In traditional accounts ({_and(trad)}), gains and losses are counted at "
                 f"{pct(1 - w, digits=digits)}, because {pct(w, digits=digits)} of what you "
                 f"withdraw from them goes to tax.")
    return text


def _tax_note(res: dict[str, Any]) -> str:
    """The end of the summary's line on the trades: the tax they cost now."""
    tax = res["tax_now"]
    if tax <= -0.5:
        return (f"which save {money(-tax)} of tax this year, because the losses sold are "
                f"larger than the gains.")
    if tax < 0.5:
        return "with no tax due now."
    return f"with {money(tax)} of tax due now."


def _tax_detail(res: dict[str, Any], s: dict[str, Any]) -> str:
    p = res["tax_now_parts"]
    if res["tax_now"] < 0 and res["loss_carried_forward"] > 0:
        return (" The net loss lowers this year's other taxable income by $3,000, which "
                f"saves {money(-res['tax_now'])} at your income tax rate of "
                f"{pct(-res['tax_now'] / 3000, digits=0)}.")
    if p["losses"] < 0 and p["gains"] > 0:
        return (f" The tax on the gains is {money(p['gains'])}, less {money(-p['losses'])} "
                f"saved by the losses.")
    return ""


def _aimed(lims: list[tuple[str, float, float]], tights: list[bool]) -> str:
    """'The planner aimed below your limits: 9.3% instead of 10% for IRA, and ...'
    ``lims``: (whose, the limit, what the plan aimed at) for each limit in force."""
    if len(lims) == 1:
        (_, lim_, used), tight = lims[0], tights[0]
        return (f"The planner aimed at {pct(used)} instead of your {_lim(lim_)} limit."
                if tight else f"The planner aimed at your {_lim(lim_)} limit itself.")
    parts = [f"{pct(used)} instead of {_lim(lim_)} for {who}" if tight else
             f"{_lim(lim_)}, the limit itself, for {who}"
             for (who, lim_, used), tight in zip(lims, tights)]
    # the accounts' names hold "and" themselves, so a comma comes before the last
    return (("The planner aimed below your limits: " if any(tights) else
             "The planner aimed at your limits themselves: ")
            + ", ".join(parts[:-1]) + ", and " + parts[-1] + ".")


def _tightened(res: dict[str, Any]) -> str:
    tries = res["tries"]
    rounding = any(not (t["yearly_ok"] and t.get("near_yearly_ok", True)
                        and t.get("retirement_yearly_ok", True)) for t in tries)
    daily = any(not (t["daily_ok"] and t.get("near_daily_ok", True)
                     and t.get("retirement_daily_ok", True)) for t in tries)
    over = "Its first plan went slightly over a limit once rounded to whole shares"
    found = ("the check with daily prices found larger losses than the calendar-year "
             "returns")
    why = (f"{over}, and {found}" if rounding and daily else over if rounding else
           found[0].upper() + found[1:] if daily else "An earlier try went over a limit")
    text = why + ", so it aimed lower and solved again."
    held = res.get("held") or []
    if held:
        near = res.get("near") or {}
        ret = res.get("retirement") or {}
        names = {"household": "the limit for all your accounts together",
                 "near": f"the limit for {near.get('label')}",
                 "retirement": f"the limit for {ret.get('label')}"}
        text += (f" It couldn't aim {' and '.join(names[h] for h in held)} any lower with "
                 f"these rules (because of a holding you keep, for example), so the plan "
                 f"meets {'it' if len(held) == 1 else 'them'} with calendar-year returns "
                 f"only; the result with daily prices is in the summary above.")
    return text


def _daily_text(d: dict[str, Any], judge: bool) -> str:
    """'Based on daily prices in those years (see "Losses in past bad years, before and
    after" below), the worst year is 2008, with a return of -14.9%, which is within the
    limit.'"""
    text = (f"Based on daily prices in those years (see \"{LOSSES}\" below), the worst year "
            f"is {d['worst_year']}, with a return of {pct(d['worst'], True)}")
    if judge and d["within"] is not None:
        text += (", which is within the limit" if d["within"]
                 else ", which is **past the limit**")
    return text + "."


def _years_text(before: list[dict[str, Any]], after: list[dict[str, Any]], who: str,
                one: bool = False) -> str:
    """'In 2008, all your accounts together would have returned -32.2% as they are now and
    -15.0% after the trades; in 2020, +29.8% and +18.4%; and in 2022, -20.4% and -14.9%.'
    ``who``: what returned it; ``one``: a single account ('as it is now')."""
    yb = {y["year"]: y for y in before}
    judged = [y for y in after if y["judged"]]
    if not judged:
        return "No past bad year has price data for enough of the money to be checked."

    def pair(y: dict[str, Any]) -> tuple[str, str]:
        return pct(yb[y["year"]]["your_money"], True), pct(y["your_money"], True)

    b, a = pair(judged[0])
    parts = [f"In {judged[0]['year']}, {who} would have returned {b} as "
             f"{'it is' if one else 'they are'} now and {a} after the trades"]
    parts += [f"in {y['year']}, {pair(y)[0]} and {pair(y)[1]}" for y in judged[1:]]
    return (parts[0] if len(parts) == 1
            else "; ".join(parts[:-1]) + "; and " + parts[-1]) + "."


def _list(items: list[str]) -> str:
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " or " + items[-1]


def _near_summary(near: dict[str, Any]) -> str:
    """The near-term accounts' own losses before and after, against their limit."""
    nb, na = near["before"], near["after"]
    lim = near["limit"]
    one = len(near["accounts"]) == 1
    these = _these(near)
    if lim is None:
        verdict = f"There is no limit for {these} alone."
    else:
        bad = [y for y in na["years"] if y["judged"] and y["your_money"] < -lim - 1e-9]
        verdict = (f"Each of these years stays within the {_lim(lim)} limit for {these}."
                   if not bad
                   else f"{_and([str(y['year']) for y in bad])} "
                        f"{'is' if len(bad) == 1 else 'are'} past the {_lim(lim)} limit for "
                        f"{these}"
                        + ("" if near["reachable"] else
                           "; the limit can't be met with these rules") + ".")
    text = (f"{pct(nb['mix']['stocks']['your_share'])} in stocks now, "
            f"{pct(na['mix']['stocks']['your_share'])} after the trades. "
            f"{_years_text(nb['years'], na['years'], these, one)} {verdict}")
    d = na["daily"]
    if lim is not None and d["performed"] and d["worst"] is not None:
        text += " " + _daily_text(d, judge=True)
    return text


def _push_daily_years(push, after: dict[str, Any], groups: list[dict[str, Any]]) -> None:
    """Each past bad year's return after the trades with daily prices: for all your
    accounts together and for each group of accounts."""
    cols = [("All accounts", after["daily"])] + [(g["label"], g["after"]["daily"])
                                                  for g in groups]
    cols = [(label, d) for label, d in cols if d.get("performed") and d.get("years")]
    if not cols:
        return
    push("**With daily prices.** The returns above use each holding's return over the whole "
         "calendar year. The planner also checks the plan with each holding's daily prices in "
         "those years, keeping each holding's share of the money the same every day, so the "
         "returns can differ from those above. After the trades:")
    push("")
    push("| Year | " + " | ".join(label for label, _ in cols) + " |")
    push("|---|" + "---:|" * len(cols))
    dash = False
    for y in [x["year"] for x in cols[0][1]["years"]]:
        out = []
        for _, d in cols:
            v = next((x for x in d["years"] if x["year"] == y), None)
            if v and v["judged"] and v["return"] is not None:
                out.append(pct(v["return"], True))
            else:
                out.append("—")
                dash = True
        push(f"| {y} | " + " | ".join(out) + " |")
    push("")
    if dash:
        push("A dash means that daily prices cover less than 90% of the money in that year.")
        push("")


def _push_groups(push, res: dict[str, Any], groups: list[dict[str, Any]]) -> None:
    """Each group of accounts on its own (the retirement accounts, the near-term
    accounts) and the accounts in neither."""
    rest = res.get("other_accounts")
    push("## Losses by group of accounts")
    push("")
    limits = [(f"no limit for {g['label']} alone" if g["limit"] is None
               else f"{_lim(g['limit'])} for {g['label']}") for g in groups]
    limits.append(f"{_lim(res['limit'])} for all your accounts together"
                  if res["limit"] is not None else "no limit for all your accounts together")
    push("Each group's return in past bad years, as a percentage of the group's value, "
         "before and after the trades. The loss limits: " + "; ".join(limits) + ".")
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
    push("| In stocks |" + "".join(f" {pct(g['before']['mix']['stocks']['your_share'])} | "
                                f"{pct(g['after']['mix']['stocks']['your_share'])} |"
                                for _, g in cols))
    push("")
    if rest:
        push(f"Your other accounts are {_and(rest['accounts'])}. Money in traditional "
             f"accounts is counted after the tax due when you withdraw it, as everywhere in "
             f"this report.")
        push("")


def _push_group_table(push, res: dict[str, Any], near: dict[str, Any]) -> None:
    """The plan at other limits for a group of accounts (the near-term accounts,
    the retirement accounts)."""
    retirement = near.get("kind") == "retirement"
    whole = res["limit"] is not None
    rows = res[_table_key(near)]
    push(f"## Other limits for {near['label']}")
    push("")
    these = _these(near)
    if whole:
        where = (f"including the {_lim(res['limit'])} limit for all your accounts together"
                 + ("" if retirement else
                    f", so stocks taken out of {near['label']} can go to your other "
                    f"accounts"))
    else:
        where = "including the limits of your other accounts"
    push(f"Each row is the plan worked out again with a different limit for "
         f"{near['label']}; everything else stays the same, {where}. A lower limit keeps "
         f"more of {these} in bonds and cash. The columns \"In stocks\", \"Worst past "
         f"year\" and \"Loss in that year\" are for {near['label']} alone. \"Expected gain "
         f"in an average year, all accounts\" is what all your accounts together are "
         f"expected to earn in one year with that row's plan, if stocks return "
         f"{pct(res['settings']['expected_returns']['stocks'], digits=0)}, which is the "
         f"average of good and bad years, and {_cash_earns(res)}, as in the summary. "
         f"{_counted(res)}")
    push("")
    # tax due now and the stocks sold come from the taxable accounts: a column
    # that is the same in every row says nothing about this group's limit
    same = (len({round(x["tax_now"]) for x in rows}) == 1
            and len({round(x["taxable_stocks_sold"]) for x in rows}) == 1)
    push(f"| Limit for {near['label']} | In stocks | Worst past year | Loss in that year | "
         f"Expected gain in an average year, all accounts |"
         + ("" if same else " Tax due now | Stocks sold in taxable accounts |"))
    push("|---|---:|---:|---:|---:|" + ("" if same else "---:|---:|"))
    for x in rows:
        g = x["retirement" if retirement else "near"]
        lim = ("none" if x["limit"] is None else _lim(x["limit"]))
        if x["yours"]:
            lim += " (yours)"
        elif x.get("household") and not near["set"]:
            lim += " (same as all accounts)"
        year = (f"{pct(g['worst'], True)} ({g['worst_year']})" if g["worst"] is not None
                else "—")
        loss = None if g["worst"] is None else g["worst"] * g["your_money"]
        push(f"| {lim} | {pct(g['stocks_share'])} | {year} | {money(loss)} | "
             f"{money(x['expected_gain'])} |"
             + ("" if same else f" {money(x['tax_now'])} | "
                                f"{money(x['taxable_stocks_sold'])} |"))
    push("")
    margin = 0.0
    if near.get("limit") is not None and near.get("limit_used") is not None:
        margin = near["limit"] - near["limit_used"]
    note = _rows_note(margin, rows)
    if same:
        note += " " + _same_taxable_text(rows[0])
    key = ("max_loss_in_one_year_retirement_accounts" if retirement
           else "max_loss_in_one_year_taxable_accounts")
    push(note + f" To use another limit, type it when `plan` asks for it, or change "
         f"\"{key}\" in the settings of your household file (\"none\" means no limit for "
         f"{these} alone"
         + (", and \"same as all accounts\" makes it follow the limit for all your "
            "accounts together" if whole and not retirement else "") + ").")
    push("")


def _rows_note(margin: float, rows: list[dict[str, Any]]) -> str:
    """What the rows of a table of other limits are, and how far below its limit
    each was aimed (``margin``, as the plan itself was)."""
    text = ("The row marked \"(yours)\" is the plan in this report; the other rows are "
            "not rounded to whole shares.")
    if margin > 5e-4:
        ex = next((x["limit"] for x in reversed(rows)
                   if x["limit"] is not None and not x["yours"] and x["limit"] > margin),
                  None)
        text += (f" Like your plan, each row aims {margin * 100:.1f} points below its limit"
                 + (f", so the {_lim(ex)} row aims at {pct(ex - margin)}" if ex else "")
                 + ".")
    return text


def _same_taxable_text(x: dict[str, Any]) -> str:
    """The tax due now and stocks sold in taxable accounts, when every row of a
    table has the same."""
    tax, sold = x["tax_now"], x["taxable_stocks_sold"]
    if sold < 0.5 and abs(tax) < 0.5:
        return "No row sells stocks in your taxable accounts or has tax due now."
    owed = (f"{money(tax)} of tax due now" if tax >= 0.5 else
            f"a tax saving of {money(-tax)} now" if tax <= -0.5 else "no tax due now")
    if sold < 0.5:
        return f"Every row has the same {owed}."
    return (f"In every row, your taxable accounts sell the same {money(sold)} of stocks, "
            f"with {owed}.")


# --------------------------------------------------------------------------
# the simulation of other limits over 10 years
# --------------------------------------------------------------------------
def _signed(x: float) -> str:
    """+$1,234, -$1,234 or $0."""
    m = money(x)
    return m if m in ("$0", "—") or m.startswith("-") else "+" + m


def _share(x: float) -> str:
    return f"{x * 100:.0f}%"


def _column_notes(cols: list[dict[str, Any]], sim: dict[str, Any]) -> list[str]:
    """What each column of stock returns means, one line per kind."""
    n = sim["years"]
    middle = [c["label"] for c in cols if c["kind"] == "middle"]
    out = []
    for c in cols:
        if c["kind"] == "middle":
            if c["label"] == middle[0]:     # one line for all of them
                out.append(f"**{_and(middle)}:** the middle path grows this much a year.")
        elif c["kind"] == "planner":
            out.append(f"**{c['label']}:** the planner's stock return, used the way the "
                       f"planner uses it: as the average single year. The middle path then "
                       f"grows only {pct(c['middle'])} a year over {n} years.")
        elif c["kind"] == "history":
            out.append(_history_note(c, sim))
        elif c["kind"] == "range":
            like = (f"as in the column{'s' if len(middle) > 1 else ''} {_and(middle)}"
                    if middle else "as in a column with that rate")
            out.append(f"**{c['label']}:** each path gets its own rate, picked at random in "
                       f"this range, with every rate equally likely. The path's stock returns "
                       f"are then raised or lowered to that rate, {like}.")
    return out


def _history_note(c: dict[str, Any], sim: dict[str, Any]) -> str:
    """The History column: the S&P 500's own years, and why its middle path grows faster
    or slower than the whole of the years it comes from."""
    h, n = sim["history"], sim["years"]
    whole, mid = round(h["stocks_compound"] * 100, 1), round(c["middle"] * 100, 1)
    text = (f"**{c['label']}:** the S&P 500's actual returns, year by year, with dividends. "
            f"Over the whole of {h['first']}-{h['last']}, the S&P 500 grew {whole:.1f}% a "
            f"year")
    average = f", which is, in effect, the average of all the {n}-year periods in those years."
    if c.get("low") is None or c.get("high") is None:
        return text + f". The middle path grows {mid:.1f}% a year."
    lo, hi = round(c["low"] * 100, 1), round(c["high"] * 100, 1)
    below, above = round(mid - lo, 1), round(hi - mid, 1)
    if mid > whole and below > above:
        return (text + average + f" The middle path grows faster, {mid:.1f}% a year, "
                f"because bad paths fall further below the middle than good paths rise above "
                f"it: 1 path in 10 grows less than {lo:.1f}% a year, {below:.1f} points below "
                f"the middle, while 1 path in 10 "
                f"grows more than {hi:.1f}% a year, only {above:.1f} points above it. The deep "
                f"bad periods pull the average below the middle. For example, three {n}-year "
                f"periods that grow 2%, 12% and 13% a year have a middle of 12% but an average "
                f"of 9%.")
    if mid < whole and above > below:
        return (text + average + f" The middle path grows more slowly, {mid:.1f}% a year, "
                f"because good paths rise further above the middle than bad paths fall below "
                f"it: 1 path in 10 grows more than {hi:.1f}% a year, {above:.1f} points above "
                f"the middle, while 1 path in 10 grows less than {lo:.1f}% a year, only "
                f"{below:.1f} points below it. The high good periods pull the average above "
                f"the middle.")
    return (text + f". The middle path grows {mid:.1f}% a year. 1 path in 10 grows less than "
            f"{lo:.1f}% a year, and 1 path in 10 grows more than {hi:.1f}% a year.")


def _how_paths(sim: dict[str, Any]) -> str:
    """One paragraph: how the simulated paths are made."""
    h, n, paths, run = sim["history"], sim["years"], f"{sim['paths']:,}", sim["mean_run"]
    return (f"**How the paths are made.** The simulation makes {paths} possible {n}-year "
            f"futures, called paths, out of the actual years {h['first']}-{h['last']}. A path "
            f"starts in a year picked at random and goes on through the years after it (after "
            f"{h['last']}, it goes on at {h['first']}); after each year, there is a 1 in {run} "
            f"chance that it jumps to another year picked at random instead. So a path takes "
            f"about {run} years in a row on average, and bad periods such as 1929-1932 and "
            f"2000-2002 stay together. In each year of a path, stocks get the S&P 500's return "
            f"in that year, with dividends; bond funds get that year's bond returns, shifted so "
            f"that they average what each fund yields today; and cash earns today's "
            f"{pct(sim['cash_yield'], digits=2)} a year (except in the tables \"If cash rates "
            f"change\"). Each plan's holdings grow along every path, year by year, after the "
            f"yearly tax on dividends and interest in taxable accounts. Every plan goes through "
            f"the same {paths} paths, so the plans differ only in what they hold.")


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
    n, paths = sim["years"], f"{sim['paths']:,}"
    cash = pct(sim["cash_yield"], digits=2)
    push(f"## Other limits over {n} years: {paths} simulated paths")
    push("")
    push(f"The tables of other limits above show how each limit's plan would have done in "
         f"the worst past year. This section looks {n} years ahead instead: it follows each "
         f"limit's plan along the same {paths} possible {n}-year futures and compares it with "
         f"your plan. Taxes are counted as in the rest of this report.")
    push("")
    push(_how_paths(sim))
    push("")
    push("### The stock returns tried")
    push("")
    push(f"Each column of the tables below lets stocks grow at a different rate. To give a "
         f"column its rate, every year's stock growth on every path is multiplied by the same "
         f"number, so every column has the same good and bad years; in a column with a higher "
         f"rate, each year is a little better. A rate can mean two things: the average of "
         f"single years, or the yearly growth over {n} years. Ups and downs make the second "
         f"lower: +30% one year and -10% the next average +10% a year, but $100 becomes $117, "
         f"which is 8.2% a year. The table gives both. For the yearly growth, it uses the "
         f"middle path: line up the {paths} paths from the one on which stocks grow least to "
         f"the one on which they grow most, and the middle path is the one in the middle, "
         f"with half of the paths growing more and half less.")
    push("")
    push(f"| Column | Yearly growth over {n} years, middle path | Average single year |")
    push("|---|---:|---:|")
    for c in cols:
        push(f"| {c['label']} | {pct(c['middle'])} | {pct(c['average'])} |")
    push("")
    for line in _column_notes(cols, sim):
        push(f"- {line}")
    push("")
    head = " | ".join(c["label"] for c in cols)
    rule = "---:|" * len(cols)
    bad_years = _and([str(y["year"]) for y in res["after"]["years"]])
    for t in sim["tables"]:
        key = t["key"]
        plan_rows = res.get(key) or []
        everyone = key == "limit_table"
        group = "all your accounts together" if everyone else t["label"]
        source = "Other loss limits" if everyone else f"Other limits for {t['label']}"
        push(f"### {'All your accounts' if everyone else t['label']} at other limits")
        push("")

        def lim(x):
            text = "none" if x["limit"] is None else _lim(x["limit"])
            return text + (" (yours)" if x["yours"] else "")

        def cells(row, case, horizon, kind="middle"):
            out = []
            for c in cols:
                if row["yours"]:
                    m = (row.get("money") or {}).get(case, {}).get(c["key"], {}).get(str(horizon))
                    out.append("your plan" if m is None else money(m["median"])
                               if kind == "middle" else f"{money(m['bad'])} / {money(m['good'])}")
                    continue
                v = row["vs"][case][c["key"]][str(horizon)]
                out.append(f"{_signed(v['median'])} ({_share(v['behind'])})" if kind == "middle"
                           else f"{_signed(v['bad'])} / {_signed(v['good'])}")
            return out

        mine = next((r for r in t["rows"] if r["yours"]), {})
        start = (f" Your plan starts at {money(mine['start'])}: your money after the trades "
                 f"and their tax." if mine.get("start") is not None else "")
        push(f"**After {n} years: the middle result.** On each of the {paths} paths, each "
             f"plan ends with some amount of money. Line the paths up from the least money to "
             f"the most, and the middle result is the one in the middle: half of the paths end "
             f"with less, and half with more. In the row of your plan, each cell is this middle "
             f"result for all your accounts together, with stocks growing at that column's "
             f"rate; as everywhere in this report, traditional accounts count after the tax "
             f"due when you withdraw from them.{start} In each other row, each cell is how "
             f"much more (+) or less (-) money you would have with that row's limit than "
             f"with your plan: the middle result of that difference over the same paths. In "
             f"brackets: the share of the paths on which that row's plan ends with less money "
             f"than your plan.")
        push("")
        push(f"| Limit | In stocks | {head} |")
        push(f"|---|---:|{rule}")
        for row, x in zip(t["rows"], plan_rows):
            g = _row_group(x, key)
            push(f"| {lim(row)} | {pct(g['stocks_share'])} | "
                 + " | ".join(cells(row, "today", 10)) + " |")
        push("")
        push(f"**After {n} years: a bad result and a good result.** The paths end far apart, "
             f"so this table shows two more results in each cell. The first is a bad result: "
             f"1 path in 10 ends worse than it, and 9 in 10 end better. The second is a good "
             f"result: 1 path in 10 ends better than it, and 9 in 10 end worse. They are not "
             f"the worst and the best paths: 8 paths in 10 end between the two. As in the "
             f"first table, the row of your plan shows the money in all your accounts "
             f"together, and each other row how much more (+) or less (-) money you would "
             f"have than with your plan.")
        push("")
        push(f"| Limit | {head} |")
        push(f"|---|{rule}")
        for row in t["rows"]:
            push(f"| {lim(row)} | " + " | ".join(cells(row, "today", 10, "range")) + " |")
        push("")
        push("**After 1 year: the middle result**, as in the first table but after 1 year: for "
             "your plan, the money in all your accounts together; for each other row, how "
             "much more (+) or less (-) money you would have than with your plan, and in "
             "brackets the share of the paths on which that row's plan has less money than "
             "your plan.")
        push("")
        push(f"| Limit | {head} |")
        push(f"|---|{rule}")
        for row in t["rows"]:
            push(f"| {lim(row)} | " + " | ".join(cells(row, "today", 1)) + " |")
        push("")
        stocks_how = ("as they did in history (the column \"History\" in the tables above)"
                      if main["kind"] == "history" else
                      f"as in the column \"{main['label']}\" in the tables above")
        push(f"**The biggest drop within {n} years.** On each path, the money in {group} goes "
             f"up in some years and down in others. The biggest drop is the largest fall from "
             f"the end of one year to the end of a later year. For example, if the money "
             f"reaches $800,000 at the end of year 2 and falls to $600,000 by the end of year "
             f"5, that is a drop of $200,000, or 25% of the $800,000. In this table, stocks "
             f"grow {stocks_how}. The columns:")
        push("")
        push(f"- **Worst past year:** the loss of {group} in the worst of the past bad years "
             f"{bad_years}, from the table \"{source}\", to compare with.")
        push("- **Middle:** half of the paths have a bigger drop than this, and half a smaller "
             "one.")
        push("- **1 path in 10:** 1 path in 10 has a bigger drop than this.")
        push("- **1 path in 10, any stock return:** the same 1-in-10 drop, with stocks growing "
             "as in each column of the tables above: the smallest and the largest of these.")
        push("- **1 path in 100:** 1 path in 100 has a bigger drop than this.")
        push("")
        push("In brackets: the drop as a percentage of the high it fell from.")
        push("")
        push("| Limit | Worst past year | Middle | 1 path in 10 | 1 path in 10, any stock return "
             "| 1 path in 100 |")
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
        push(f"**If cash rates change.** The tables above keep cash at today's {cash} for all "
             f"{n} years. Here cash earns today's rate in the first year, and after that the "
             f"Treasury bill rate of the past year the path is in ({pct(h['bills_average'])} a "
             f"year on average over {h['first']}-{h['last']}). Each cell shows the middle "
             f"result after {n} years, as in the first table.")
        push("")
        push(f"| Limit | {head} |")
        push(f"|---|{rule}")
        for row in t["rows"]:
            push(f"| {lim(row)} | " + " | ".join(cells(row, "bills", 10)) + " |")
        push("")
    push("### More about the paths, and what they leave out")
    push("")
    push("- **Data:** the yearly returns of the S&P 500 (with dividends), 3-month Treasury "
         "bills, 10-year Treasury bonds and Baa corporate bonds come from Aswath Damodaran's "
         "table at NYU Stern.")
    push("- **Stocks:** every holding that isn't cash or bonds is treated as the S&P 500, "
         "including international, sector, real-estate, commodity and option-income funds.")
    singles, short = sim.get("single_stocks") or [], sim.get("single_stocks_as_index") or []
    parts = []
    if singles:
        one = len(singles) == 1
        it, its = ("it", "its") if one else ("they", "their")
        whose = "its" if one else "each one's"
        spans = {(x["first"], x["last"]) for x in singles}
        years = (f"{singles[0]['first']}-{singles[0]['last']}" if len(spans) == 1 else
                 _and([f"{x['symbol']} {x['first']}-{x['last']}" for x in singles]))
        parts.append(f"{_and([x['symbol'] for x in singles])} "
                     f"{'does' if one else 'do'} as much better or worse than the S&P 500 "
                     f"each year as {it} did against SPY in one of {its} past years "
                     f"({years}), picked at random. {its.title()} past lead over SPY is taken "
                     f"out, so that {whose} average year equals the S&P 500's. These ups and "
                     f"downs of {its} own lower the middle result (see \"The stock returns "
                     f"tried\").")
    if short:
        one = len(short) == 1
        parts.append(f"{_and(short)} {'has' if one else 'have'} less than 5 years of prices, "
                     f"so {'it is' if one else 'they are'} treated as the S&P 500.")
    if parts:
        push("- **Single companies:** " + " ".join(parts))
    b = sim["bonds"]
    mix = b["mix"]
    own = b.get("own_years")
    push("- **Bonds:** "
         + (f"bond funds get AGG's own yearly returns for {own[0]}-{own[1]}. For earlier "
            f"years, they get " if own else "bond funds get ")
         + f"the returns of a mix chosen to match AGG's past returns as closely as possible: "
           f"{mix['treasury']:.0%} 10-year Treasury bonds, {mix['baa']:.0%} Baa corporate "
           f"bonds and {mix['bills']:.0%} Treasury bills. Each bond fund's returns are then "
           f"shifted so that they average what the fund yields today.")
    push(f"- **Cash:** each cash holding earns what it pays today. In the tables \"If cash "
         f"rates change\", cash earns today's rate in the first year and, after that, the "
         f"Treasury bill rate of each past year picked for the path; a holding that pays more "
         f"or less than {cash} today earns more or less in the same proportion.")
    push(f"- **Taxes and costs:** as in the rest of this report, the tax on dividends and "
         f"interest in taxable accounts is paid every year, and the tax on gains that haven't "
         f"been sold is not subtracted. Each row starts from its plan's holdings after the "
         f"trades, less its tax due now and {pct(res['trade_cost'])} of the amount it "
         f"trades. No money is added or taken out during the {n} years.")
    fl = sim["index_falls"]
    push(f"- **Drops:** the simulated paths drop further than real decades did. In 1 path in "
         f"10, the S&P 500 itself drops {_share(fl['paths_one_in_10'])} or more at some point "
         f"within the {n} years. Of the actual {n}-year periods since {h['first']}, 1 in 10 "
         f"dropped {_share(fl['real_one_in_10'])} or more. The difference comes from paths "
         f"that join bad years from different decades.")
    push(f"- **Today's prices:** the simulation doesn't make stock returns depend on how "
         f"expensive stocks are today. Each column's rate applies to all {n} years.")
    push("- **To choose the columns,** set \"stock_returns_to_simulate\" in the settings of "
         "your household file, for example [\"history\", \"12%\"], or \"none\" to leave this "
         "section out. To leave it out for one run only, use `plan --no-simulation`.")
    push("")
