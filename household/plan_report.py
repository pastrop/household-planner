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


def _year_row(before: dict, after: dict, limit: float) -> str:
    b, a = before["your_money"], after["your_money"]
    ok = "—" if not after["judged"] else ("yes" if a >= -limit - 1e-9 else "**no**")
    return f"| {after['year']} | {pct(b, True)} | {pct(a, True)} | {ok} |"


def _lim(v: float) -> str:
    """0.15 -> '15%', 0.125 -> '12.5%'."""
    return f"{round(v * 100, 4):g}%"


def _group(near: dict) -> str:
    """What the accounts under the second limit are, in the file's words."""
    s = "" if len(near["accounts"]) == 1 else "s"
    return (f"the account{s} listed under taxable_accounts_limit_applies_to"
            if near.get("listed") else f"your taxable account{s}")


def _own(near: dict[str, Any]) -> str:
    return "its own" if len(near["accounts"]) == 1 else "their own"


def _near_limit_text(near: dict[str, Any]) -> str:
    """'10% (the household's)', '12% (your setting)' or 'none (your choice)'."""
    if near["limit"] is None:
        return "none (your choice)"
    return _lim(near["limit"]) + (" (your setting)" if near["set"] else " (the household's)")


def markdown(res: dict[str, Any]) -> str:
    L: list[str] = []
    push = L.append
    s, limit = res["settings"], res["limit"]
    b, a = res["before"], res["after"]
    near = res.get("near")
    trades = res["trades"]
    sale_tax = sum(t["tax"] for t in trades if t["action"] == "sell" and t.get("tax"))
    floored = abs(sale_tax - res["tax_now"]) > 0.5
    push("# Household plan")
    push("")
    own = ""
    if near:
        own = (f" {near['label']}, {_group(near)}, "
               + (f"{'has' if len(near['accounts']) == 1 else 'have'} no limit of "
                  f"{_own(near)} (your choice)." if near["limit"] is None else
                  f"{'has' if len(near['accounts']) == 1 else 'have'} a limit of "
                  f"{_own(near)}: {_near_limit_text(near)}."))
    push(f"{res.get('source') or 'household file'} · {res['as_of']} · loss limit "
         f"{pct(limit, digits=0)} in a calendar year (your setting), judged on your money."
         f"{own} These are "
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
    bad = [y for y in judged if y["your_money"] < -limit - 1e-9]
    if not bad:
        verdict = f"within the {pct(limit, digits=0)} limit in every judged year"
    elif res["reachable"]:
        verdict = (f"{', '.join(str(y['year']) for y in bad)} still past the "
                   f"{pct(limit, digits=0)} limit after rounding to whole shares")
    else:
        worst = min(bad, key=lambda y: y["your_money"])
        verdict = (f"the {pct(limit, digits=0)} limit can't be reached with these rules; the "
                   f"closest is {pct(worst['your_money'], True)} in {worst['year']}")
    push(f"- **Losses in past bad years (your money):** {', '.join(parts)}: {verdict}.")
    if near:
        push(f"- **{near['label']} on {_own(near)}:** {_near_summary(near)}")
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
        push(f"- **Expected gain a year on your money:** {money(eg['before'])} → "
             f"{money(eg['after'])}, with ballpark returns, after the yearly tax on payouts. "
             f"A lower loss limit lowers it (see Other loss limits).")
    push(f"- **Yearly tax on dividends and interest:** {money(b['yearly_tax'])} → "
         f"{money(a['yearly_tax'])}.")
    if a["daily"]["performed"] and a["daily"]["worst"] is not None:
        within = a["daily"]["within"]
        push(f"- **What-if's daily-data check after the trades:** worst year "
             f"{pct(a['daily']['worst'], True)} ({a['daily']['worst_year']}): "
             + ("not judged" if within is None else
                "within the limit" if within else "**outside** the limit") + ".")
    if a["companies"]:
        c0 = a["companies"][0]
        before_c = next((c for c in b["companies"] if c["company"] == c0["company"]), None)
        was = f"{pct(before_c['share'])} → " if before_c else ""
        push(f"- **Largest company:** {c0['company']}, {was}{pct(c0['share'])} of your money, "
             f"counting funds.")
    near_on = bool(near and near["limit"] is not None)
    tight = res["limit_used"] < limit - 1e-9
    near_tight = near_on and near["limit_used"] < near["limit"] - 1e-9
    if tight or near_tight or res.get("fell_back"):
        if near_on:
            used = (f"{pct(res['limit_used'])} for the household"
                    + ("" if tight else " (the limit itself)") + " and "
                    + f"{pct(near['limit_used'])} for {near['label']}"
                    + ("" if near_tight else f" ({_own(near).split()[0]} limit itself)"))
        else:
            used = pct(res["limit_used"]) if tight else "the limit itself"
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
        push(f"Each sale compared with the best plan that keeps the holding (a plan that "
             f"still meets the loss limit, by selling something else): the expected gain "
             f"the sale adds over {res['horizon_years']} years, after the yearly tax on "
             f"payouts, less the tax it costs now. A sale has to be worth at least "
             f"{floor} this way, or the holding stays as it is, unless the loss limit or "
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
    push("| Year | Before | After | Within the limit? |")
    push("|---|---:|---:|---|")
    for yb_, ya in zip(b["years"], a["years"]):
        push(_year_row(yb_, ya, limit))
    push("")
    if near:
        _push_groups(push, near)
    rows = res.get("limit_table") or []
    if rows:
        push("## Other loss limits")
        push("")
        push("The loss limit is your choice: a lower limit means a smaller loss in a year "
             "like 2008 and a smaller expected gain in ordinary years. The same rules, "
             "solved again at each limit:")
        push("")
        with_near = bool(near and near["limit"] is not None)
        push("| Loss limit | Your money in stocks | Worst past year | Loss in that year | "
             + (f"{near['label']}: worst year | " if with_near else "")
             + "Expected gain a year | Tax due now |")
        push("|---|---:|---:|---:|" + ("---:|" if with_near else "") + "---:|---:|")
        for x in rows:
            lim = pct(x["limit"], digits=0) + (" (yours)" if x["yours"] else "")
            worst = x.get("worst")
            loss = None if worst is None else worst * x["your_money"]
            year = f"{pct(worst, True)} ({x['worst_year']})" if worst is not None else "—"
            g = x.get("near") or {}
            g_year = (f"{pct(g['worst'], True)} ({g['worst_year']})"
                      if g.get("worst") is not None else "—")
            push(f"| {lim} | {pct(x['stocks_share'])} | {year} | {money(loss)} | "
                 + (f"{g_year} | " if with_near else "")
                 + f"{money(x['expected_gain'])} | {money(x['tax_now'])} |")
        push("")
        note = ("Your row is this plan; the others are before rounding to whole shares.")
        if with_near:
            sv = "s" if len(near["accounts"]) == 1 else ""
            note += (f" {near['label']} keep{sv} {_own(near)} limit of "
                     f"{_lim(near['limit'])} in every row." if near["set"] else
                     f" {near['label']} follow{sv} each row's limit, as {_own(near)} limit "
                     f"follows yours.")
        if res.get("limit_margin", 0) > 5e-4:
            note += (f" Each was aimed {res['limit_margin'] * 100:.1f} points below its limit, "
                     f"as this plan was.")
        push(note + " The dollar loss is on your money as it is today.")
        push("")
    if near and res.get("near_table"):
        _push_near_table(push, res, near)
    push("## Mix of your money, before and after")
    push("")
    push("| Asset class | Before | After |")
    push("|---|---:|---:|")
    groups = {r["group"]: r for r in b["mix"]["rows"]}
    after_groups = {r["group"]: r for r in a["mix"]["rows"]}
    for g in dict.fromkeys(list(groups) + list(after_groups)):
        rb, ra = groups.get(g), after_groups.get(g)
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
            push(f"| {lim} | {money(x['tax_now'])} | {pct(x['worst'], True)} ({x['worst_year']}) "
                 f"| {'yes' if x['within'] else '**no**'} | {pct(x['stocks_share'])} | "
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
    push("- **Rules:** each account's total stays the same; no individual stocks are "
         "bought; the amounts in holdings_to_keep stay; each year's loss stays within the limit"
         + (f", for the household and, on {_own(near)}, for {near['label']} "
            f"({_lim(near['limit'])})" if near and near["limit"] is not None else "")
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
    push("- **Checks after solving:** the planned holdings are measured again with the "
         "yearly losses above and with what-if's daily data"
         + (f", for the household and for {near['label']} on {_own(near)}"
            if near and near["limit"] is not None else "")
         + ". If either breaks the limit, the planner aims lower by what was missed, plus "
           "0.1 point, and solves again.")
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
    if any(not (t["yearly_ok"] and t.get("near_yearly_ok", True)) for t in tries):
        why.append("rounding to whole shares went past the limit")
    if any(not (t["daily_ok"] and t.get("near_daily_ok", True)) for t in tries):
        why.append("what-if's daily data showed a larger loss than the calendar-year returns")
    text = (" and ".join(why) or "an earlier try went past the limit").capitalize() + \
        ", so the planner aimed lower and solved again."
    held = res.get("held") or []
    if held:
        near = res.get("near") or {}
        names = {"household": "the household's limit",
                 "near": f"the limit for {near.get('label')}"}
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


def _push_groups(push, near: dict[str, Any]) -> None:
    """Each group of accounts on its own: the near-term accounts and the rest."""
    rest = near.get("rest")
    push("## Losses by group of accounts")
    push("")
    push(f"The household's limit is judged on all your money together. {near['label']}, "
         f"{_group(near)}, "
         + (f"{'has' if len(near['accounts']) == 1 else 'have'} no limit of {_own(near)}."
            if near["limit"] is None else
            f"also {'has' if len(near['accounts']) == 1 else 'have'} a limit of "
            f"{_own(near)}: {_near_limit_text(near)}.")
         + " Each group's loss on its own money:")
    push("")
    head = f"| Year | {near['label']}: before | after |"
    line = "|---|---:|---:|"
    if rest:
        head += " Your other accounts: before | after |"
        line += "---:|---:|"
    push(head)
    push(line)
    rb = {y["year"]: y for y in rest["before"]["years"]} if rest else {}
    ra = {y["year"]: y for y in rest["after"]["years"]} if rest else {}
    for yb, ya in zip(near["before"]["years"], near["after"]["years"]):
        row = (f"| {ya['year']} | {pct(yb['your_money'], True)} | "
               f"{pct(ya['your_money'], True)} |")
        if rest:
            row += (f" {pct(rb[ya['year']]['your_money'], True)} | "
                    f"{pct(ra[ya['year']]['your_money'], True)} |")
        push(row)
    st = (f"| Stocks | {pct(near['before']['mix']['stocks']['your_share'])} | "
          f"{pct(near['after']['mix']['stocks']['your_share'])} |")
    if rest:
        st += (f" {pct(rest['before']['mix']['stocks']['your_share'])} | "
               f"{pct(rest['after']['mix']['stocks']['your_share'])} |")
    push(st)
    push("")
    if rest:
        push(f"Your other accounts: {', '.join(rest['accounts'])}. Traditional accounts "
             f"count after the withdrawal tax, as everywhere in this report.")
        push("")


def _push_near_table(push, res: dict[str, Any], near: dict[str, Any]) -> None:
    """The plan at other limits for the near-term accounts."""
    push(f"## Other limits for {near['label']}")
    push("")
    their = "its" if len(near["accounts"]) == 1 else "their"
    push(f"A lower limit for {near['label']} keeps more of {their} money in bonds and "
         f"cash; the stocks go to your other accounts, where the household's "
         f"{_lim(res['limit'])} limit still holds. The same rules, solved again with only "
         f"this limit changed:")
    push("")
    push(f"| Limit for {near['label']} | {their.title()} stocks | {their.title()} worst past "
         f"year | {their.title()} loss in that year | Household's expected gain a year | "
         f"Tax due now | Taxable stocks sold |")
    push("|---|---:|---:|---:|---:|---:|---:|")
    for x in res["near_table"]:
        g = x["near"]
        lim = ("none" if x["limit"] is None else _lim(x["limit"]))
        if x["yours"]:
            lim += " (yours)"
        elif x["household"] and not near["set"]:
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
    push(note + " To change the limit, answer the question `plan` asks, or set "
         "settings.max_loss_in_one_year_taxable_accounts in the household file (\"none\" "
         f"for no limit of {_own(near)}, \"same as all accounts\" to follow the "
         f"household's limit).")
    push("")
