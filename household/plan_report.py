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


def _groups(res: dict[str, Any]) -> list[dict[str, Any]]:
    """The groups of accounts the report shows on their own: the retirement
    accounts, then the near-term (taxable) accounts."""
    return [g for g in (res.get("retirement"), res.get("near")) if g]


def _table_key(g: dict[str, Any]) -> str:
    """Where the plan keeps a group's table of other limits."""
    return "retirement_table" if g.get("kind") == "retirement" else "near_table"


def _limit_line(g: dict[str, Any], whole: bool) -> str:
    """'Brokerage (your taxable account): 10% of its own money.'"""
    their = "its" if len(g["accounts"]) == 1 else "their"
    who = f"{g['label']} ({_group(g)})"
    if g["limit"] is None:
        return f"{who}: no limit of {their} own."
    return (f"{who}: {_lim(g['limit'])} of {their} own money"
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
            f"{pct(a['mix']['stocks']['your_share'])} after the trades. Return in past bad "
            f"years, now → after the trades: {', '.join(parts)}. {verdict}")
    if a["daily"]["performed"] and a["daily"]["worst"] is not None:
        text += " " + _daily_text(a["daily"], judge=whole)
    push(f"- **All your money:** {text}")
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
    if a["companies"]:
        c0 = a["companies"][0]
        before_c = next((c for c in b["companies"] if c["company"] == c0["company"]), None)
        was = f"{pct(before_c['share'])} → " if before_c else ""
        push(f"- **Largest company:** {c0['company']}, {was}{pct(c0['share'])} of your money, "
             f"counting funds.")
    # each limit in force: who, the limit, and what the plan aimed at
    lims = ([("all your accounts together", limit, res["limit_used"])] if whole else [])
    lims += [(g["label"], g["limit"], g["limit_used"]) for g in groups
             if g["limit"] is not None]
    tights = [u < lim_ - 1e-9 for _, lim_, u in lims]
    if any(tights) or res.get("fell_back"):
        push(f"- **{_aimed(lims, tights)}** {_tightened(res)}")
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
        years = res["horizon_years"]
        push(f"For each sale, the planner also worked out the best plan that keeps the "
             f"holding instead; that plan still meets {the_limit} by selling something "
             f"else. \"Worth over {years} years\" is how much more money the sale leaves you "
             f"after {years} years: the extra expected growth, after the yearly tax on "
             f"dividends and interest, minus the tax the sale costs now. A sale is made only "
             f"if it is worth at least {floor}, unless {the_limit} or the limit on any one "
             f"company requires it."
             + (f" If keeping a holding would mean selling other holdings instead (see the "
                f"last column), each of those sales also counts {floor} against that plan, "
                f"so a sale worth less than {floor} can still be made." if instead else ""))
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
    push("The return of all your money in each calendar year, worked out from each "
         "holding's own return that year, weighted by how much of your money is in it. For a "
         "year in which a holding has no price data, a similar fund stands in for it. These "
         "are the same numbers as in the report of the `check` command.")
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
        note = _rows_note(res.get("limit_margin", 0), rows)
        for g in with_g:
            sv = "s" if len(g["accounts"]) == 1 else ""
            note += (f" {g['label']} keep{sv} {_own(g)} limit of "
                     f"{_lim(g['limit'])} in every row." if g["set"] else
                     f" {g['label']} follow{sv} each row's limit, as {_own(g)} limit "
                     f"follows yours.")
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
                 f"{pct(a['mix']['stocks']['your_share'])} of your money in stocks, your "
                 f"money would have lost {pct(-years[y]['your_money'])} in {y}")
        d = a["daily"]
        if d["performed"] and d["worst"] is not None and d["worst"] < years[y]["your_money"]:
            text += (f" with calendar-year returns, and {pct(-d['worst'])} in "
                     f"{d['worst_year']} with daily prices (the what-if check)")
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
            parts.append(f"With {pct(g['after']['mix']['stocks']['your_share'])} of {its} "
                         f"money in stocks, {g['label']} would have lost "
                         f"{pct(-gy[y]['your_money'])} in {y}; {its} limit is "
                         f"{_lim(g['limit'])}.")
        if parts:
            text += " Your loss limits decide how much moves. " + " ".join(parts)
    low = next((x for x in res.get("sensitivity") or [] if x["stocks_return"] < er), None)
    if low:
        text += (f" If stocks returned {pct(low['stocks_return'], digits=0)} a year instead "
                 f"of {pct(er, digits=0)}, the plan would put {pct(low['stocks_share'])} of "
                 f"your money in stocks.")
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
    found = ("the check with daily prices (what-if) found larger losses than the "
             "calendar-year returns")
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
    """'With daily prices (the what-if check), the worst year is -9.9% (2008): within
    the limit.'"""
    text = (f"With daily prices (the what-if check), the worst year is "
            f"{pct(d['worst'], True)} ({d['worst_year']})")
    if judge and d["within"] is not None:
        text += ": within the limit" if d["within"] else ": **past the limit**"
    return text + "."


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
    one = len(near["accounts"]) == 1
    its = "its" if one else "their"
    if lim is None:
        verdict = f"{'It has' if one else 'They have'} no limit of {its} own."
    else:
        bad = [y for y in na["years"] if y["judged"] and y["your_money"] < -lim - 1e-9]
        verdict = (f"Each of these years stays within {its} {_lim(lim)} limit." if not bad
                   else f"{_and([str(y['year']) for y in bad])} "
                        f"{'is' if len(bad) == 1 else 'are'} past {its} {_lim(lim)} limit"
                        + ("" if near["reachable"] else
                           "; the limit can't be met with these rules") + ".")
    text = (f"{pct(nb['mix']['stocks']['your_share'])} in stocks now, "
            f"{pct(na['mix']['stocks']['your_share'])} after the trades. Return in past bad "
            f"years, now → after the trades: {', '.join(parts)}. {verdict}")
    d = na["daily"]
    if lim is not None and d["performed"] and d["worst"] is not None:
        text += " " + _daily_text(d, judge=True)
    return text


def _push_groups(push, res: dict[str, Any], groups: list[dict[str, Any]]) -> None:
    """Each group of accounts on its own (the retirement accounts, the near-term
    accounts) and the accounts in neither."""
    rest = res.get("other_accounts")
    push("## Losses by group of accounts")
    push("")
    limits = [(f"no limit of {'its' if len(g['accounts']) == 1 else 'their'} own"
               if g["limit"] is None else _lim(g["limit"])) + f" for {g['label']}"
              for g in groups]
    limits.append(f"{_lim(res['limit'])} for all your money together"
                  if res["limit"] is not None else "no limit for all your money together")
    push("Each group's return in past bad years, as a percentage of the group's own money, "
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
        push(f"Your other accounts: {', '.join(rest['accounts'])}. Traditional accounts "
             f"count after the withdrawal tax, as everywhere in this report.")
        push("")


def _push_group_table(push, res: dict[str, Any], near: dict[str, Any]) -> None:
    """The plan at other limits for a group of accounts (the near-term accounts,
    the retirement accounts)."""
    retirement = near.get("kind") == "retirement"
    whole = res["limit"] is not None
    rows = res[_table_key(near)]
    push(f"## Other limits for {near['label']}")
    push("")
    their = "its" if len(near["accounts"]) == 1 else "their"
    if whole:
        where = (f"including the {_lim(res['limit'])} limit for all your accounts together"
                 + ("" if retirement else
                    f", so stocks taken out of {near['label']} can go to your other "
                    f"accounts"))
    else:
        where = "including the limits of your other accounts"
    push(f"Each row is the plan worked out again with a different limit for "
         f"{near['label']}; everything else stays the same, {where}. A lower limit keeps "
         f"more of {their} money in bonds and cash.")
    push("")
    # tax due now and the stocks sold come from the taxable accounts: a column
    # that is the same in every row says nothing about this group's limit
    same = (len({round(x["tax_now"]) for x in rows}) == 1
            and len({round(x["taxable_stocks_sold"]) for x in rows}) == 1)
    push(f"| Limit for {near['label']} | {their.title()} money in stocks | {their.title()} "
         f"worst past year | {their.title()} loss in that year | Expected gain a year, all "
         f"your money |" + ("" if same else " Tax due now | Stocks sold in taxable accounts |"))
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
         f"\"{key}\" in the settings of your household file (\"none\" means no limit of "
         f"{their} own"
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
    h, n = sim["history"], sim["years"]
    middle = [c["label"] for c in cols if c["kind"] == "middle"]
    out = []
    for c in cols:
        if c["kind"] == "middle":
            if c["label"] == middle[0]:     # one line for all of them
                out.append(f"**{_and(middle)}:** a typical {n} years grows this much a "
                           f"year.")
        elif c["kind"] == "planner":
            out.append(f"**{c['label']}:** the planner's stock return, used the way the "
                       f"planner uses it: as the average single year. A typical {n} years "
                       f"then grows only {pct(c['middle'])} a year.")
        elif c["kind"] == "history":
            out.append(f"**{c['label']}:** the S&P 500's years as they were. Over the whole "
                       f"of {h['first']}-{h['last']} they grew {pct(h['stocks_compound'])} a "
                       f"year; a typical {n} years grows a little faster, "
                       f"{pct(c['middle'])} a year, because the worst decades fell further "
                       f"below the typical one than the best rose above it.")
        elif c["kind"] == "range":
            out.append(f"**{c['label']}:** each path gets its own rate, picked at random in "
                       f"this range, every rate equally likely. Each rate is the yearly "
                       f"growth over a typical {n} years.")
    return out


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
    push(f"## Other limits over {n} years: {paths} simulated paths")
    push("")
    push(f"The tables of other limits above show how each limit's plan would have done in "
         f"the worst past year. This section looks {n} years ahead instead. Each limit's "
         f"plan is run through the same {paths} simulated {n}-year paths, built from the "
         f"real years {h['first']}-{h['last']}, and compared with your plan. Cash earns "
         f"today's {pct(sim['cash_yield'], digits=2)} a year, except in the last table for "
         f"each group of accounts, and taxes are counted as in the rest of this report.")
    push("")
    push("### The stock returns tried")
    push("")
    push(f"Each column of the tables below lets stocks grow at a different rate. A rate can "
         f"mean two things: the average of single years, or the yearly growth over {n} "
         f"years. Ups and downs make the second lower: +30% one year and -10% the next "
         f"average +10% a year, but $100 becomes $117, which is 8.2% a year. \"A typical "
         f"{n} years\" below is the middle path: half the paths grow more, and half less.")
    push("")
    push(f"| Column | Yearly growth over a typical {n} years | Average single year |")
    push("|---|---:|---:|")
    for c in cols:
        push(f"| {c['label']} | {pct(c['middle'])} | {pct(c['average'])} |")
    push("")
    for line in _column_notes(cols, sim):
        push(f"- {line}")
    push("")
    head = " | ".join(c["label"] for c in cols)
    rule = "---:|" * len(cols)
    for t in sim["tables"]:
        key = t["key"]
        plan_rows = res.get(key) or []
        whose = ("your money" if key == "limit_table" else f"the money in {t['label']}")
        source = ("Other loss limits" if key == "limit_table"
                  else f"Other limits for {t['label']}")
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

        push(f"**After {n} years: the middle result.** Each cell shows how much more (+) or "
             f"less (-) money you would have with that row's limit than with your plan, with "
             f"stocks growing as in that column. It is the middle result: "
             f"half of the {paths} paths end better than this, and half end worse. The "
             f"percentage in brackets is how many of the paths end with less money than "
             f"your plan.")
        push("")
        push(f"| Limit | In stocks | {head} |")
        push(f"|---|---:|{rule}")
        for row, x in zip(t["rows"], plan_rows):
            g = _row_group(x, key)
            push(f"| {lim(row)} | {pct(g['stocks_share'])} | "
                 + " | ".join(cells(row, "today", 10)) + " |")
        push("")
        push(f"**After {n} years: a bad and a good result.** Each cell shows two results, "
             f"each more (+) or less (-) money than with your plan. The first is a bad "
             f"result: only 1 path in 10 ends worse. The second is a good result: only 1 path "
             f"in 10 ends better.")
        push("")
        push(f"| Limit | {head} |")
        push(f"|---|{rule}")
        for row in t["rows"]:
            push(f"| {lim(row)} | " + " | ".join(cells(row, "today", 10, "range")) + " |")
        push("")
        push("**After 1 year: the middle result**, shown as in the first table: more (+) or "
             "less (-) money than with your plan, and in brackets the percentage of paths "
             "that end with less money than your plan.")
        push("")
        push(f"| Limit | {head} |")
        push(f"|---|{rule}")
        for row in t["rows"]:
            push(f"| {lim(row)} | " + " | ".join(cells(row, "today", 1)) + " |")
        push("")
        push(f"**The biggest drop within {n} years.** On each path, the largest drop in "
             f"{whose} from a year-end high to a later year-end low, with stocks growing as "
             f"in the {main['label']} column. \"Middle\": half the paths drop more than this. "
             f"\"1 in 10\": 1 path in 10 drops more. \"1 in 100\": 1 path in 100 drops more. "
             f"In brackets: the largest drop as a percentage of the high before it. \"1 in "
             f"10, all columns\": the smallest and the largest 1-in-10 drop among all the "
             f"columns of stock returns. \"Worst past year\": the loss in the worst past "
             f"year, from the table \"{source}\".")
        push("")
        push("| Limit | Worst past year | Middle | 1 in 10 | 1 in 10, all columns | "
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
        push(f"**If cash rates change.** The tables above keep cash at today's "
             f"{pct(sim['cash_yield'], digits=2)} for all {n} years. Here cash earns today's "
             f"rate in the first year, and after that the T-bill rate of each past year drawn "
             f"for the path ({pct(h['bills_average'])} a year on average over "
             f"{h['first']}-{h['last']}). Each cell shows the middle result after {n} years, "
             f"as in the first table.")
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

