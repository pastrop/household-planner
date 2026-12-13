"""Command line for the household tool.

    python -m household template [PATH]
    python -m household import lots.csv --account Brokerage [--into PATH]
    python -m household check PATH [--out DIR] [--limit 15] [--no-whatif] [--refresh]
    python -m household plan PATH [--out DIR] [--limit 15] [--retirement-limit 15]
                                  [--near-limit 10] [--limit-table 5,20,5]
                                  [--retirement-table 5,30,5] [--near-table 1,5,1]
                                  [--tax-budget 5000] [--no-whatif] [--refresh]

Before it plans, `plan` asks for each loss limit in use, each after a table of what
the plan would look like at several answers:

  * the loss limit for all accounts together; Enter keeps the file's
    ``max_loss_in_one_year_all_accounts``, and "none" leaves each group of accounts
    to a limit of its own (a file that says "none" skips this question);
  * the loss limit for the retirement accounts together (or the accounts listed
    under ``retirement_accounts_limit_applies_to``), when they have one or the
    household has none; Enter keeps ``max_loss_in_one_year_retirement_accounts``;
  * the loss limit for the taxable accounts together (or the accounts listed under
    ``taxable_accounts_limit_applies_to``).  Enter keeps the file's
    ``max_loss_in_one_year_taxable_accounts``, or else uses the household's limit
    (as "same as all accounts" in the file does); "none" gives them no limit of
    their own.

Before each table it asks which limits the table compares: the lowest, the
highest and the step, in percent ("2 10 2" is 2% to 10% in steps of 2%).  Enter
keeps the file's ``loss_limits_to_compare_all_accounts`` (``..._retirement_accounts``,
``..._taxable_accounts``), by default 5% to 20% in steps of 5%, 5% to 30% in steps
of 5% and 1% to 5% in steps of 1%.  The table also shows your own limit and none,
and the report's tables of other limits use the same rows.

``--limit``, ``--retirement-limit`` and ``--near-limit`` skip their questions, and
``--limit-table``, ``--retirement-table`` and ``--near-table`` (three numbers, such
as 1,5,1) the questions about the tables.  Running it without a terminal skips them
all (it then uses the file's settings and needs its limit).  A limit can be
written 15, 15% or 0.15.

Your own household file and every report go to git-ignored places: by default
``household/private/``, and ``household_check.{md,json}`` or
``household_plan.{md,json}`` next to the input file.
"""
from __future__ import annotations

import argparse
import os
import sys

from . import importer, schema

DEFAULT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "private",
                            "household.json")

# printed above each table of limits that `plan` shows
GAIN_NOTE = ("\"Expected gain\" is what all your accounts together are expected to earn\n"
             "in an average year with that plan.")


def _parse_limit(text: str) -> float | None:
    """A loss limit written 10, 10%, 12.5% or 0.1; None if it isn't one.  Numbers
    of 1 and more, and any number with %, are percents."""
    t = str(text).strip()
    pct = t.endswith("%")
    try:
        v = float(t.rstrip("%").strip())
    except ValueError:
        return None
    if pct or v >= 1:
        v /= 100
    return v if 0 < v < 1 else None


def _limit_text(v: float) -> str:
    """0.15 -> '15%', 0.125 -> '12.5%'."""
    return f"{round(v * 100, 4):g}%"


def _parse_near(text: str) -> float | None:
    """A limit for the near-term accounts: as _parse_limit, or "none"."""
    if str(text).strip().lower() in ("none", "no"):
        return schema.NO_LIMIT
    return _parse_limit(text)


def _near_arg(text: str) -> float:
    v = _parse_near(text)
    if v is None:
        raise argparse.ArgumentTypeError(f"{text!r} isn't a loss limit; write 10 or 0.10 "
                                         f"for 10%, or none")
    return v


def _near_text(v: float) -> str:
    return "none" if v >= schema.NO_LIMIT else _limit_text(v)


def _ladder_arg(text: str) -> schema.Ladder:
    try:
        return schema.parse_ladder(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"{text!r}: {exc}") from exc


def _from_file(given: bool) -> str:
    return "from your household file" if given else "the default"


def _limit_prompt(who: str, one: bool, default: str, example: int) -> str:
    """The question for a group's own loss limit; Enter keeps ``default``."""
    return (f"\nLoss limit for {who}{'' if one else ' together'}: {default}.\nPress Enter to "
            f"keep it, or type another for this run, for example {example} for {example}%,\n"
            f"or none for no limit of {'its' if one else 'their'} own: ")


def _ask_ladder(current: schema.Ladder, who: str, given: bool) -> schema.Ladder | None:
    """Ask which limits a table compares: the lowest, the highest and the step.
    Enter keeps ``current`` (``given``: the household file's); None if the input
    ends before an answer."""
    prompt = (f"\nLoss limits to compare for {who}: {current.text()} ({_from_file(given)}).\n"
              f"Press Enter to keep them, or type others for this run: the lowest, the "
              f"highest and the step,\nfor example 10 25 5 or 10% to 25% in steps of 5%: ")
    while True:
        try:
            text = input(prompt).strip()
        except EOFError:
            print()
            return None
        if not text:
            return current
        try:
            return schema.parse_ladder(text)
        except ValueError as exc:
            msg = str(exc)
            print(f"  {msg[0].upper()}{msg[1:]}.")


def _interactive() -> bool:
    """True when someone can answer a question: both ends are a terminal."""
    return sys.stdin.isatty() and sys.stdout.isatty()


def _ask_limit(hh, market, tax_budget: float | None, *, ask_rows: bool = True,
               before=lambda: None) -> float | None:
    """Ask which limits to compare (unless ``ask_rows`` is off), show the plan at
    each, then ask for yours.  Enter keeps the household file's limit; "none"
    (NO_LIMIT) leaves each group of accounts to its own limit.  None if the input
    ends before an answer.  ``before`` runs just before the plans are worked out."""
    from .planner import loss_limit_choices
    from .render import money

    s = hh.settings
    print("\nThe loss limit is the most your money may lose in one calendar year, such as "
          "2008 or 2022.\nIt sets how much of your money goes into stocks.")
    if ask_rows:
        ladder = _ask_ladder(s.limit_table, "all your accounts together",
                             "limit_table" in hh.settings_given)
        if ladder is None:
            return None
        s.limit_table = ladder
    before()
    rows = loss_limit_choices(hh, market, tax_budget=tax_budget)
    print("\nThe plan at these limits, measured with calendar-year returns (the check with "
          "daily prices\nmay lower the stocks a little more).\n" + GAIN_NOTE + "\n")
    print(f"  {'Limit':>6}  {'Stocks':>6}  {'Worst year and its loss':<30}"
          f"{'Expected gain':>21}  {'Tax due now':>11}")
    for r in rows:
        loss = ("" if r["worst"] is None else
                f"{r['worst_year']}: {r['worst']:.1%} ({money(-r['worst'] * r['your_money'])})")
        mark = "  <- household file" if r["saved"] else ""
        print(f"  {_limit_text(r['limit']):>6}  {r['stocks_share']:>6.1%}  {loss:<30}"
              f"{money(r['expected_gain']):>21}  {money(r['tax_now']):>11}{mark}")
    saved = hh.settings.limit if hh.limit_given else None
    instead = "or none to give your retirement and taxable accounts a limit each instead"
    prompt = (f"\nLoss limit for all your accounts together: {_limit_text(saved)} (from your "
              f"household file).\nPress Enter to keep it, or type another for this run, for "
              f"example 10 for 10%,\n{instead}: " if saved else
              f"\nType the loss limit for all your accounts together, for example 10 for "
              f"10%,\n{instead}: ")
    while True:
        try:
            text = input(prompt).strip()
        except EOFError:
            print()
            return None
        if not text and saved:
            return saved
        v = _parse_near(text)
        if v is not None:
            return v
        print("  Type a number between 0 and 100, such as 10 for 10%, or none.")


def _ask_retirement_limit(hh, market, tax_budget: float | None, *, ask_rows: bool = True,
                          before=lambda: None):
    """Ask which limits to compare for the retirement accounts (unless ``ask_rows``
    is off), show the plan at each, then ask for theirs.  Enter keeps the household
    file's setting (None if it has none: no limit of their own); NO_LIMIT for
    "none"; NO_ANSWER if the input ends."""
    from .planner import names_text, retirement_choices
    from .render import money
    s = hh.settings
    names = schema.retirement_names(s, hh.accounts)
    who, one = names_text(names), len(names) == 1
    are, them = ("is", "it") if one else ("are", "them")
    which = (f"your retirement account{'' if one else 's'}" if s.retirement_accounts is None
             else f"the account{'' if one else 's'} listed under "
                  f"{schema.SETTING_NAMES['retirement_accounts']}")
    whole = s.limit < schema.NO_LIMIT
    these = "this account" if one else "these accounts"
    print(f"\n{who} {are} {which}: money for later, with years to recover from a bad "
          f"one.\n"
          + (f"The household's {_limit_text(s.limit)} limit covers {them} too; a limit for "
             f"{these} adds a second\none, counted on the value of {these} alone." if whole else
             f"With no limit for all accounts together, this limit sets how much of {them} "
             f"goes\ninto stocks."))
    if ask_rows:
        ladder = _ask_ladder(s.retirement_table, who, "retirement_table" in hh.settings_given)
        if ladder is None:
            return NO_ANSWER
        s.retirement_table = ladder
    before()
    rows = retirement_choices(hh, market, tax_budget=tax_budget)
    print(f"\nThe plan at these limits for {who}{'' if one else ' together'} "
          f"(calendar years only).\n{GAIN_NOTE}\n")
    print(f"  {'Limit':>6}  {'Stocks':>6}  {'Worst year and its loss':<30}"
          f"{'Expected gain':>22}  {'Tax due now':>11}")
    for r in rows:
        g = r["retirement"]
        loss = ("" if g["worst"] is None else
                f"{g['worst_year']}: {g['worst']:.1%} ({money(-g['worst'] * g['your_money'])})")
        mark = "  <- household file" if r["saved"] else ""
        lim = "none" if r["limit"] is None else _limit_text(r["limit"])
        print(f"  {lim:>6}  {g['stocks_share']:>6.1%}  {loss:<30}"
              f"{money(r['expected_gain']):>22}  {money(r['tax_now']):>11}{mark}")
    saved = s.retirement_limit
    default = (f"{_near_text(saved)} (from your household file)" if saved is not None
               else "none (the default)")
    prompt = _limit_prompt(who, one, default, 15)
    while True:
        try:
            text = input(prompt).strip()
        except EOFError:
            print()
            return NO_ANSWER
        if not text:
            return saved
        v = _parse_near(text)
        if v is not None:
            return v
        print("  Type a number between 0 and 100, such as 15 for 15%, or none.")


NO_ANSWER = object()


def _ask_near_limit(hh, market, tax_budget: float | None, *, ask_rows: bool = True,
                    before=lambda: None):
    """Ask which limits to compare for the accounts whose money you may need soon
    (unless ``ask_rows`` is off), show the plan at each, then ask for theirs.  Enter
    keeps the household file's setting (None if it has none: the household's limit,
    following it); NO_LIMIT for "none"; NO_ANSWER if the input ends."""
    from .planner import near_term, near_term_choices
    from .render import money
    nt = near_term(hh)
    s, who = hh.settings, nt["label"]
    one = len(nt["accounts"]) == 1
    them, are = ("it", "is") if one else ("them", "are")
    which = (f"your taxable account{'' if one else 's'}" if s.near_term_accounts is None
             else f"the account{'' if one else 's'} listed under "
                  f"{schema.SETTING_NAMES['near_term_accounts']}")
    if s.limit < schema.NO_LIMIT:
        print(f"\n{who} {are} {which}. With only the\nhousehold's limit, the planner may put "
              f"most of the stocks in {them}, where they often cost\nthe least tax. A limit of "
              f"{'its' if one else 'their'} own keeps {them} safer; the stocks then go to your "
              f"other accounts.")
    else:
        print(f"\n{who} {are} {which}: money you may need within a few years.\nWith "
              f"no limit for all accounts together, this limit sets how much of {them} goes "
              f"into\nstocks; with none, the planner may put all of {them} in stocks.")
    if ask_rows:
        ladder = _ask_ladder(s.near_term_table, who, "near_term_table" in hh.settings_given)
        if ladder is None:
            return NO_ANSWER
        s.near_term_table = ladder
    before()
    rows = near_term_choices(hh, market, tax_budget=tax_budget)
    print(f"\nThe plan at these limits for {who}{'' if one else ' together'}"
          + (f", the household at {_limit_text(s.limit)}" if s.limit < schema.NO_LIMIT else "")
          + f" (calendar years only).\n{GAIN_NOTE}\n")
    print(f"  {'Limit':>6}  {'Stocks':>6}  {'Worst year and its loss':<30}"
          f"{'Expected gain':>22}  {'Tax due now':>11}  {'Stocks sold':>11}")
    for r in rows:
        g = r["near"]
        loss = ("" if g["worst"] is None else
                f"{g['worst_year']}: {g['worst']:.1%} ({money(-g['worst'] * g['your_money'])})")
        mark = ("  <- household file" if r["saved"] else
                "  <- the household's limit" if r["household"] and s.near_term_limit is None
                else "")
        lim = "none" if r["limit"] is None else _limit_text(r["limit"])
        print(f"  {lim:>6}  {g['stocks_share']:>6.1%}  {loss:<30}"
              f"{money(r['expected_gain']):>22}  {money(r['tax_now']):>11}"
              f"  {money(r['taxable_stocks_sold']):>11}{mark}")
    saved = s.near_term_limit
    default = (f"{_near_text(saved)} (from your household file)" if saved is not None
               else f"{_limit_text(s.limit)}, the same as for all your accounts together"
               if s.limit < schema.NO_LIMIT else "none (the default)")
    prompt = _limit_prompt(who, one, default, 10)
    while True:
        try:
            text = input(prompt).strip()
        except EOFError:
            print()
            return NO_ANSWER
        if not text:
            return saved
        v = _parse_near(text)
        if v is not None:
            return v
        print("  Type a number between 0 and 100, such as 10 for 10%, or none.")


def _check(args) -> int:
    from .check import run_check
    from .market import YahooMarket
    from .render import daily_text, money, pct, write, years_notes

    try:
        hh = schema.load(args.path)
    except (schema.InputError, OSError) as exc:
        problems = getattr(exc, "problems", [str(exc)])
        print("The household file can't be used yet:", file=sys.stderr)
        for p in problems:
            print(f"  - {p}", file=sys.stderr)
        return 1
    if args.limit is not None:
        hh.settings.limit = args.limit
        hh.limit_given = True
    n, na = sum(len(a.holdings) for a in hh.accounts), len(hh.accounts)
    print(f"Checking {na} account{'s' if na != 1 else ''} with {n} "
          f"holding{'s' if n != 1 else ''}. Price data from Yahoo is kept in household/.cache.")
    print("Working out the losses in past bad years"
          + ("" if args.no_whatif else " and checking them with daily prices")
          + " ...")
    try:
        res = run_check(hh, YahooMarket(refresh=args.refresh), with_whatif=not args.no_whatif)
    except schema.InputError as exc:
        for p in exc.problems:
            print(f"  - {p}", file=sys.stderr)
        return 1
    out_dir = args.out or os.path.dirname(os.path.abspath(args.path))
    md, js = write(res, out_dir)
    t, st, limit = res["totals"], res["stress"], hh.settings.limit
    if round(t["your_money"]) == round(t["broker"]):
        print(f"\nYour money: {money(t['your_money'])}, the same as your brokers show.")
    else:
        print(f"\nYour money: {money(t['your_money'])}. Your brokers show "
              f"{money(t['broker'])}.")
    print("\nReturn of your money in past bad years:")
    for y in st["years"]:
        print(f"  {y['year']}  {pct(y['your_money'], True):>7}")
    notes = years_notes(st, limit)
    if limit >= schema.NO_LIMIT:
        notes.append("There is no loss limit for all your accounts together, so these years "
                     "aren't checked against one.")
    daily = daily_text(res.get("whatif") or {}, limit)
    for line in notes + ([daily] if daily else []):
        print(line)
    print()
    if res["companies"]["rows"]:
        c = res["companies"]["rows"][0]
        print(f"Largest company: {c['company']}, {pct(c['share'])} of your money, counting its "
              f"shares inside your funds.")
    if res["tax"]["rows"]:
        print(f"Yearly tax on dividends and interest in your taxable accounts: "
              f"{money(res['tax']['total'])}.")
    nw = len(res["warnings"])
    print(f"The report lists {nw} warning{'s' if nw != 1 else ''} at its end." if nw
          else "The report has no warnings.")
    print(f"\nThe report is in:\n  {md}\n  {js}")
    return 0


def _plan(args) -> int:
    from . import plan_report
    from .market import YahooMarket
    from .planner import PlanError, make_plan, names_text, near_term
    from .render import money, pct, write

    try:
        hh = schema.load(args.path)
    except (schema.InputError, OSError) as exc:
        problems = getattr(exc, "problems", [str(exc)])
        print("The household file can't be used yet:", file=sys.stderr)
        for p in problems:
            print(f"  - {p}", file=sys.stderr)
        return 1
    market = YahooMarket(refresh=args.refresh)
    reading = "Reading prices and fund data (cached in household/.cache) ..."
    s = hh.settings

    def say_reading():
        nonlocal reading
        if reading:         # a flag skipped an earlier question, not this one
            print(reading)
            reading = None

    try:
        for given, key in ((args.limit_table, "limit_table"),
                           (args.retirement_table, "retirement_table"),
                           (args.near_table, "near_term_table")):
            if given is not None:
                setattr(s, key, given)
        if args.limit is not None:
            s.limit, hh.limit_given = args.limit, True
        elif _interactive() and not (hh.limit_given and s.limit >= schema.NO_LIMIT):
            # (a file with "none" for all accounts has chosen a limit per group)
            limit = _ask_limit(hh, market, args.tax_budget,
                               ask_rows=args.limit_table is None, before=say_reading)
            if limit is None:
                print("You gave no loss limit, so nothing was planned.", file=sys.stderr)
                return 1
            s.limit, hh.limit_given = limit, True
        if args.retirement_limit is not None:
            s.retirement_limit = args.retirement_limit
        elif (_interactive() and hh.limit_given
              and (s.retirement_limit is not None or s.limit >= schema.NO_LIMIT)
              and schema.retirement_names(s, hh.accounts)):
            ret = _ask_retirement_limit(hh, market, args.tax_budget,
                                        ask_rows=args.retirement_table is None,
                                        before=say_reading)
            if ret is NO_ANSWER:
                print("You gave no limit for your retirement accounts, so nothing was planned.",
                      file=sys.stderr)
                return 1
            s.retirement_limit = ret
        if args.near_limit is not None:
            s.near_term_limit = args.near_limit
        elif _interactive() and hh.limit_given and near_term(hh) is not None:
            near = _ask_near_limit(hh, market, args.tax_budget,
                                   ask_rows=args.near_table is None, before=say_reading)
            if near is NO_ANSWER:
                print("You gave no limit for your taxable accounts, so nothing was planned.",
                      file=sys.stderr)
                return 1
            s.near_term_limit = near
        if hh.limit_given:
            print(f"Planning with these loss limits: {_limits_text(hh)}.")
            print("Working out the plan"
                  + ("" if args.no_whatif else " and checking it with daily prices")
                  + " ...")
        res = make_plan(hh, market, tax_budget=args.tax_budget, with_whatif=not args.no_whatif,
                        with_simulation=not args.no_simulation)
    except (schema.InputError, PlanError) as exc:
        for p in getattr(exc, "problems", [str(exc)]):
            print(f"  - {p}", file=sys.stderr)
        return 1
    out_dir = args.out or os.path.dirname(os.path.abspath(args.path))
    md, js = write(res, out_dir, "household_plan", plan_report.markdown(res))
    b, a = res["before"], res["after"]
    n, tax = len(plan_report.real_trades(res["trades"])), res["tax_now"]
    print(f"\nThe plan has {n} trade{'' if n == 1 else 's'}, "
          + (f"with {money(tax)} of tax due now." if tax >= 0.5 else
             f"which save {money(-tax)} of tax this year." if tax <= -0.5 else
             "with no tax due now."))
    print(f"Yearly tax on dividends and interest: {money(b['yearly_tax'])} now, "
          f"{money(a['yearly_tax'])} after the trades.")
    print(f"\nAll accounts: {pct(b['mix']['stocks']['your_share'])} in stocks now, "
          f"{pct(a['mix']['stocks']['your_share'])} after the trades."
          + ("" if res["reachable"] else
             " Your limit for all your accounts together can't be met with these rules."))
    _print_years("Return of all your accounts together in past bad years:", b["years"],
                 a["years"])
    for g in (res.get("retirement"), res.get("near")):
        if not g:
            continue
        these = "this account" if len(g["accounts"]) == 1 else "these accounts"
        gb, ga = g["before"], g["after"]
        print(f"\n{g['label']}: {pct(gb['mix']['stocks']['your_share'])} in stocks now, "
              f"{pct(ga['mix']['stocks']['your_share'])} after the trades."
              + ("" if g["reachable"] else
                 f" The limit for {these} can't be met with these rules."))
        _print_years(f"Return of {these} in past bad years:", gb["years"], ga["years"])
    free = res.get("no_limit_accounts") or []
    if free:
        one = len(free) == 1
        print(f"\n{names_text(free)} {'has' if one else 'have'} no loss limit at all, so the "
              f"plan puts {'it' if one else 'them'} where {'it is' if one else 'they are'} "
              f"expected to grow the most.")
    if res.get("simulation"):
        print("\nThe report's section \"Other limits over 10 years\" shows how the plan at "
              "each other limit might do over the next 10 years.")
    elif res.get("simulation_note"):
        print("\n" + res["simulation_note"])
    print(f"\nThe report is in:\n  {md}\n  {js}")
    return 0


def _print_years(title: str, before: list[dict], after: list[dict]) -> None:
    """A small table of each past bad year's return, before and after the trades."""
    from .render import pct
    print(title)
    print(f"  {'':6}{'Before the trades':>19}{'After the trades':>19}")
    for yb, ya in zip(before, after):
        print(f"  {ya['year']:<6}{pct(yb['your_money'], True):>19}"
              f"{pct(ya['your_money'], True):>19}")


def _limits_text(hh) -> str:
    """'15% for all your accounts together, 12% for IRA, and 2% for Brokerage', or
    'none for all your accounts together, ...': the limits a plan is made with."""
    from .planner import near_term, retirement
    s = hh.settings
    parts = [f"{_limit_text(s.limit)} for all your accounts together"
             if s.limit < schema.NO_LIMIT else "none for all your accounts together"]
    for g in (retirement(hh), near_term(hh)):
        if g is None:
            continue
        parts.append(f"none for {g['label']} alone" if g["limit"] >= schema.NO_LIMIT
                     else f"{_limit_text(g['limit'])} for {g['label']}")
    if len(parts) == 1:
        return parts[0]
    # a comma before the last when the accounts' names hold "and" themselves
    last = ", and " if any(" and " in x for x in parts) else " and "
    return ", ".join(parts[:-1]) + last + parts[-1]


def _template(args) -> int:
    try:
        path = schema.write_template(args.path)
    except FileExistsError as exc:
        print(exc, file=sys.stderr)
        return 1
    print(f"Wrote {path}. Fill in your accounts, then run:\n"
          f"  uv run python -m household check {path}\n"
          f"To fill in a taxable account's purchases from your broker's cost-basis CSV:\n"
          f"  uv run python -m household import lots.csv --account Brokerage --into {path}")
    return 0


def _import(args) -> int:
    try:
        lots, notes = importer.read_lots(args.csv, cost_per_share=args.cost_per_share)
    except (schema.InputError, OSError) as exc:
        print(f"Can't read {args.csv}: {exc}", file=sys.stderr)
        return 1
    if not lots:
        print("No purchases found in the file.", file=sys.stderr)
        for n in notes:
            print(f"  note: {n}", file=sys.stderr)
        return 1
    summary = importer.merge_into(args.into, args.account, lots, account_type=args.type)
    verb = "Created" if summary["created_account"] else "Updated"
    print(f"{verb} account '{args.account}' in {args.into}:")
    for sym, d in summary["symbols"].items():
        k = d["purchases"]
        line = (f"  {sym}: {k} purchase{'' if k == 1 else 's'}, {d['shares']:,.4f} shares, "
                f"cost ${d['cost']:,.2f}")
        before = d.get("shares_before")
        if before is not None and abs(before - d["shares"]) > schema.SHARE_TOLERANCE:
            line += f" (was {before:,.4f} shares"
            line += "; check that the CSV lists every purchase)" if d["shares"] < before else ")"
        print(line)
    for n in notes:
        print(f"  note: {n}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m household",
                                 description="Check all your accounts together.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="measure the household (no trades)")
    c.add_argument("path", nargs="?", default=DEFAULT_PATH)
    c.add_argument("--out", help="folder for the report (default: next to the input file)")
    c.add_argument("--limit", type=_near_arg,
                   help="loss limit for all accounts together, e.g. 15 or 0.15 for 15%%, "
                        "or none")
    c.add_argument("--no-whatif", action="store_true", help="skip what-if's daily-data checks")
    c.add_argument("--refresh", action="store_true", help="ignore the Yahoo cache")
    pl = sub.add_parser("plan", help="suggest trades that keep the household within its "
                                     "loss limits at the least tax")
    pl.add_argument("path", nargs="?", default=DEFAULT_PATH)
    pl.add_argument("--out", help="folder for the report (default: next to the input file)")
    pl.add_argument("--limit", type=_near_arg,
                    help="loss limit for all accounts together, e.g. 15 or 0.15 for 15%%, "
                         "or none; skips the question")
    pl.add_argument("--retirement-limit", type=_near_arg,
                    help="loss limit for your retirement accounts together (or the accounts "
                         "the file lists for it), e.g. 15 or none; skips that question")
    pl.add_argument("--near-limit", type=_near_arg,
                    help="loss limit for your taxable accounts together (or the accounts the "
                         "file lists for it), e.g. 10 or none; skips that question")
    pl.add_argument("--limit-table", type=_ladder_arg, metavar="LOWEST,HIGHEST,STEP",
                    help="the limits the table for all accounts together compares, in "
                         "percent, e.g. 5,20,5 for 5%% to 20%% in steps of 5%%; skips that "
                         "question")
    pl.add_argument("--retirement-table", type=_ladder_arg, metavar="LOWEST,HIGHEST,STEP",
                    help="the same for the retirement accounts' table, e.g. 5,30,5")
    pl.add_argument("--near-table", type=_ladder_arg, metavar="LOWEST,HIGHEST,STEP",
                    help="the same for the taxable accounts' table, e.g. 1,5,1")
    pl.add_argument("--tax-budget", type=float,
                    help="most tax due now, in dollars; the report also shows $0 and no limit")
    pl.add_argument("--no-whatif", action="store_true", help="skip what-if's daily-data checks")
    pl.add_argument("--no-simulation", action="store_true",
                    help="leave out the simulation of other limits over 10 years")
    pl.add_argument("--refresh", action="store_true", help="ignore the Yahoo cache")
    t = sub.add_parser("template", help="write an example household file to fill in")
    t.add_argument("path", nargs="?", default=DEFAULT_PATH)
    i = sub.add_parser("import", help="read purchases from a broker's cost-basis CSV")
    i.add_argument("csv")
    i.add_argument("--account", required=True)
    i.add_argument("--type", default="taxable", choices=schema.ACCOUNT_TYPES)
    i.add_argument("--into", default=DEFAULT_PATH)
    i.add_argument("--cost-per-share", action="store_true",
                   help="the cost column is per share, not the total")
    args = ap.parse_args(argv)
    return {"check": _check, "plan": _plan, "template": _template,
            "import": _import}[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
