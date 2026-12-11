# Household planner: plan (needs your approval)

Status: H1 (the check) is merged into main. H2 (the planner) is built on
branch `claude/household-planner`; see `household/README.md`. H3–H4 are not
started and each needs your go-ahead.

## Bottom line

The household planner works on all your accounts at once. Accounts can be
taxable, traditional (IRA, 401(k)) or Roth. Each one can hold any mix of mutual
funds (including money-market funds such as VUSXX), ETFs and large-company
stocks. It does three things:

1. **Check.** It shows the household's real mix and what it would have lost in
   2008, 2020 and 2022. These numbers are measured on the money that is actually
   yours: a traditional account still owes income tax when the money comes out.
   The check also shows:
   - how much of one company you hold, including through funds;
   - the yearly tax on the household's dividends and interest;
   - what each holding earns after tax and after inflation.
2. **Plan.** It proposes trades in each account that keep the household within
   your loss limit at the least tax. To do that it:
   - trades inside tax-free accounts first;
   - keeps interest-paying holdings out of taxable accounts;
   - chooses which purchases to sell;
   - checks the 30-day wash-sale rule across all accounts.
3. **Measure.** It replays made-up households through 2008–2026. This shows what
   the planner saves compared with rebalancing each account separately.

It reuses what-if's checks unchanged, and what-if stays usable on its own. There
are no LLM calls and no API cost.

In the made-up $1M household of section 3, the loss limit is 15% a year.
Rebalancing each account to the same mix costs $17,160 of tax now and $2,659 a
year. The planner sells only a bond fund, at a $6,000 loss you can deduct, and
costs $1,081 a year. Both stay within the limit. The planner ends with 40.7% of
your money in stocks; the same-mix approach ends with 42.0%.

## 1. The situation it handles

### Accounts

| Type | Examples | Tax when you trade | Tax on dividends and interest each year | Tax when money comes out | Counted in "your money" at |
|---|---|---|---|---|---|
| Taxable | brokerage, joint | yes, per purchase sold | yes | none further | 100% |
| Traditional | IRA, rollover IRA, 401(k), 403(b) | no | no | income tax | 100% minus withdrawal tax (71% by default) |
| Roth | Roth IRA, Roth 401(k) | no | no | none | 100% |
| HSA | | no | no | none if spent on medical costs | 100% |

You can have any number of each. A 401(k) can buy only the funds on its menu.

### Holdings

- **Mutual funds:** index, active, target-date and money-market funds. Money-market
  funds are always priced at $1 a share.
- **ETFs.**
- **Stocks**, all in the S&P 100 or among the 50 largest NASDAQ companies. That
  assumption lets the tool rely on four things:
  - most have price history back past 2008;
  - they are large enough to trade without moving the price;
  - their dividends are taxed at the lower "qualified" rate;
  - each one sits inside the big index funds, so the overlap with your funds can
    be measured.
- **Uninvested cash** in an account.

### Ballpark settings

These are the defaults. Each one can be changed in the input file.

| Setting | Default |
|---|---|
| Federal tax on interest, short-term gains and non-qualified dividends | 24% |
| Federal tax on long-term gains and qualified dividends | 15% |
| State tax on all income and gains, except interest from US Treasuries | 5% |
| 3.8% surtax on investment income (incomes over $250k joint) | off |
| Tax on money taken out of traditional accounts | 29% (24% + 5%) |
| Capital losses | offset gains; up to $3,000 a year against other income; the rest carries forward |
| Inflation | 2.5% a year |
| Expected returns, used only to weigh tax now against future growth | stocks 7%, bonds 4.5%, cash 4.0% a year; no stock is assumed to beat its index |
| Yields | Yahoo's figure for each holding; ballpark by fund type if missing |
| Mutual-fund capital-gain payouts | ballpark by type: active stock funds 3% a year, index mutual funds 0.3%, ETFs 0% |

Combined, the defaults give these rates:
- **Qualified dividends and long-term gains:** 20%.
- **Interest and short-term gains:** 29%.
- **Treasury interest:** 24% (no state tax).

### Not covered by this plan

- Year-by-year retirement planning: Roth conversions, required withdrawals and
  the order in which accounts are drawn down.
- Running the Phase B floor rule across accounts.
- Options, margin, individual bonds, annuities, 529 plans and inherited IRAs.

## 2. What you get

**Check:** `python -m household check household.json` produces a report with no trades:
- every account and holding, with today's value;
- the household mix by asset class, in two views: the broker's numbers and your money;
- your largest single-company holdings, counting what you hold through funds;
- the household's loss in 2008, 2020 and 2022, and the simulated range of
  outcomes (what-if's checks), with a verdict against your loss limit;
- the yearly tax for each holding, and each holding's return after tax and after
  inflation;
- warnings:
  - purchases that would block a loss sale under the wash-sale rule (section 4.7);
  - taxable purchases less than a year old;
  - holdings modelled with a stand-in;
  - holdings that couldn't be recognised.

**Plan:** `python -m household plan household.json --limit 0.15` produces:
- **Trades per account:** what to sell (which purchase, shares, dollars, gain or
  loss) and what to buy, each with a one-line reason.
- **Tax:** the tax due now, and the yearly tax after the trades.
- **Before and after:** the mix and the losses, in what-if's before/after format.
- **Alternatives:** for example a tax limit of $0, $5,000 or none, showing how
  close each gets to the target.
- **A dated calendar:** what not to buy until when, and which automatic purchases
  to pause.
- **New money:** where contributions should go for the next 12 months.

Both commands write Markdown and JSON.

## 3. Worked example (made-up household)

Everything here was computed from real data:
- calendar-year returns from Yahoo;
- yields and index weights as of December 2026;
- the ballpark tax settings above.

Two holdings had no 2008 data, so stand-ins were used: SPY for VOO, and SHV for
VUSXX and SGOV.

### Inputs

| Account | Holding | Value | Paid (taxable only) |
|---|---|---|---|
| Taxable brokerage | AAPL (stock) | $100k | $15k in 2012 |
| | MSFT (stock) | $50k | $20k in 2019 |
| | VOO (S&P 500 ETF) | $150k | $70k in 2016 |
| | BND (total bond ETF) | $50k | $56k in 2021 |
| | VUSXX (Treasury money-market fund) | $50k | $50k |
| Traditional 401(k) | S&P 500 index fund (VFIAX) | $350k | |
| | Total bond index fund (VBTLX) | $100k | |
| Roth IRA | QQQ (NASDAQ-100 ETF) | $150k | |

- **401(k) menu:** S&P 500 index fund, total bond index fund, international index
  fund, money-market fund.
- **Contributions:** $2,000 a month goes into the S&P 500 index fund.
- **Loss limit:** 15% in a calendar year.

### Check

**Mix.** Your money counts the 401(k) at 71% ($450k becomes $319.5k), because
29% of it goes to tax when it's withdrawn.

| | Broker's numbers ($1,000k) | Your money ($869.5k) |
|---|---|---|
| Stocks | 80.0% | 80.3% |
| Bonds | 15.0% | 13.9% |
| Cash | 5.0% | 5.8% |

**Largest company: AAPL, 16.5% of your money ($143.9k).** It is made up of:
- $100k held directly;
- its 7.7% share of VOO;
- its 7.7% share of the 401(k)'s S&P 500 index fund;
- its 8.8% share of QQQ.

Looking at the accounts one by one, AAPL appears to be 10%. MSFT, counted the
same way, is 9.5%.

**Losses** (your money; each holding's own return that year):

| Year | Household | Within 15%? |
|---|---|---|
| 2008 | −32.2% | no |
| 2020 | +29.8% | yes |
| 2022 | −20.4% | no |

In 2008, AAPL fell 56.9%, MSFT 44.4% and the S&P 500 36.8%. The taxable
account's holdings alone lost an amount equal to 14.9% of the household's money.

**Yearly tax** in the taxable account is $1,571:
- BND: $600;
- VUSXX: $492;
- the three stock holdings: $479.

The two interest-paying holdings are 25% of the account but cause 70% of its tax.

**After tax and inflation:**

| | In the taxable account | In the 401(k) or Roth |
|---|---|---|
| VUSXX (yield 4.10%) | 3.12% after tax, +0.62% after inflation | +1.60% after inflation |
| BND (yield 4.14%) | 2.94% after tax, +0.44% after inflation | +1.64% after inflation |

In the 401(k), your money grows at the full rate, because the 29% applies to
the whole balance when it's withdrawn.

### Plan for the 15% limit

The plan below was found by trying every combination in $5k steps:
- BND's proceeds go into VOO or into VUSXX;
- the 401(k) keeps any amount of the S&P 500 fund, with the rest in bonds;
- the Roth splits between QQQ, a bond ETF and T-bills;
- the taxable account's stocks are not sold.

Each combination was scored on expected after-tax growth (the ballpark returns
above), counting only those within the limit in all three years. The real
planner uses an optimiser instead (section 4.6).

| Account | Trades |
|---|---|
| Taxable | Sell all BND: the 2021 purchase, at a $6,000 loss. Buy $50k of VOO. Keep AAPL, MSFT, the 2016 VOO purchase and VUSXX. |
| 401(k) | Sell $345k of the S&P 500 index fund, keeping $5k. Put the proceeds in the money-market fund now and move them to the bond index fund after day 31 (see the calendar below). From then on, send the $2,000 a month to the bond fund. |
| Roth | Sell all QQQ ($150k). Buy $90k of a total bond ETF that follows a different index than BND, such as IUSB, and $60k of SGOV (T-bills). |

The IUSB position is modelled with VBTLX's history.

**Why the Roth ends up with no stocks.** A dollar of stock counts the same
toward your money in the Roth as in the taxable account. Selling the taxable
account's stocks costs tax; selling the Roth's costs nothing. So the stocks the
limit allows are the ones already in the taxable account. The safe holdings go
where their interest isn't taxed.

**Why it holds T-bills, not only bonds.** 2022 binds as much as 2008 does. Bonds
fell 13% in 2022, so the plan keeps $110k in VUSXX and SGOV.

**Result, compared with two common approaches:**

| | Each account to the same mix | Keep QQQ in the Roth | Planner |
|---|---|---|---|
| Sold in the taxable account | $132k of AAPL, MSFT and VOO | all MSFT, $67k of VOO, all BND | BND only |
| Net gains realised | $85.8k | $59.7k | −$6.0k (a loss) |
| Tax now | $17,160 | $11,950 | about $1,200–1,700 less tax |
| Yearly tax after | $2,659 | $2,380 | $1,081 |
| Your money in stocks | 42.0% | 38.3% | 40.7% |
| 2008 / 2022 loss (your money) | −15.0% / −12.8% | −14.6% / −15.0% | −14.9% / −14.9% |

The two other approaches:
- **Each account to the same mix:** every account holds 42% stocks. Each account
  sells part of every stock holding and buys its own safe holding (VUSXX in the
  taxable account).
- **Keep QQQ in the Roth:** this follows the common advice to keep growth in the
  Roth. The cheapest way to stay within the limit is then to sell MSFT and part
  of VOO.

The planner holds 1.3 points less in stocks than the same-mix approach, because
the stocks it keeps (AAPL, MSFT) fell more in 2008 than the index did.

**Wash-sale calendar for this plan:**
- **The conflict:** BND (sold at a loss) and VBTLX (the 401(k)'s bond fund) are
  two share classes of the same Vanguard fund, so they count as the same holding.
- **Days −30 to +30 around the sale:** no account buys BND or VBTLX. The 401(k)
  holds the money-market fund instead of the bond fund, and the Roth buys IUSB
  rather than BND.
- **The monthly dividend:** the 401(k)'s bond fund reinvests about $350 a month,
  which can't be switched off. That cancels about $84 of the $6,000 loss, and the
  report says so.
- **Risk during the window:** for those 31 days the household would have lost
  15.8% in a 2008-style year (money-market fund instead of bonds). That is
  slightly past the limit. The other choice is to wait a month before selling BND.
- **Day 32:** the 401(k) moves the money-market balance into the bond fund.

**Overlap after the plan:** AAPL drops to 13.3% of your money, from 16.5%. It is
still the largest company. The report flags anything over 10%. Selling AAPL would
cost 20% tax on 85% of the amount sold, so you decide.

## 4. How each part works

### 4.1 Input file

The input is one JSON file. Run `python -m household template` to write an empty one.

```json
{
  "settings": {"limit": 0.15, "federal_income": 0.24, "federal_gains": 0.15,
               "state": 0.05, "withdrawal_tax": 0.29, "inflation": 0.025},
  "accounts": [
    {"name": "Brokerage", "type": "taxable",
     "holdings": [
       {"symbol": "AAPL", "lots": [{"date": "2012-05-01", "shares": 400, "cost": 15000}]},
       {"symbol": "VUSXX", "shares": 50000}],
     "reinvest_dividends": ["VOO"],
     "recent_buys": [{"symbol": "VOO", "date": "2026-11-20", "shares": 3}]},
    {"name": "401(k)", "type": "traditional",
     "holdings": [{"symbol": "VFIAX", "shares": 520}, {"symbol": "VBTLX", "shares": 10500}],
     "menu": ["VFIAX", "VBTLX", "VTIAX", "VMFXX"],
     "contributions": [{"symbol": "VFIAX", "amount": 2000, "every": "month"}]},
    {"name": "Roth IRA", "type": "roth", "holdings": [{"symbol": "QQQ", "shares": 250}]}
  ],
  "keep": [{"account": "Brokerage", "symbol": "VUSXX", "at_least": 50000}]
}
```

- **Purchases ("lots"):** needed only for taxable accounts. If the broker uses
  average cost for a mutual fund, enter one purchase at the average cost.
- **Importing purchases:** `python -m household import lots.csv --account Brokerage`
  reads a cost-basis export with columns for symbol, date, shares and cost.
  Importers for specific brokers can be added from sample exports you provide.
  Those samples stay off git.
- **Validation:**
  - each holding's purchases add up to its share count;
  - no dates are in the future;
  - every symbol is found on Yahoo or has a stand-in you name.
- **Prices:** values come from today's prices on Yahoo. You can enter a price
  yourself, for example for a 401(k) fund without a public ticker.

### 4.2 Recognising each holding

| Holding | Asset class from | History for the loss checks | Yield and how it's taxed |
|---|---|---|---|
| ETF | Yahoo's Morningstar category, mapped by `universe/categories.py` | its own; if too young, the oldest near-copy from the fund list or what-if's stand-ins | Yahoo's yield. Stock ETFs: qualified dividends. Bond ETFs: interest. Treasury ETFs: no state tax |
| Mutual fund | Yahoo's fund data. The basic `category` field is empty for VFIAX, VBTLX and VUSXX, but the fund-overview field has it (VFIAX: Large Blend) | its own; most index funds go back decades | as for ETFs, plus capital-gain payouts (ballpark by type) |
| Target-date or balanced fund | split by Yahoo's stock/bond/cash percentages (for example VFORX: 72.7% / 24.9% / 2.4%) | its own | mixed |
| Money-market fund | Yahoo type MONEYMARKET, counted as cash | SHV stands in (VUSXX's Yahoo data starts April 2023; what-if already does this) | interest; Treasury money-market funds pay no state tax |
| 401(k) fund with no public ticker | a similar public fund you name, as what-if's `--proxy` already allows | the named fund's | the named fund's |
| Stock | US stocks, plus its sector from Yahoo | its own (AAPL, MSFT and most others go back past 2008). If listed later (META, 2012), its sector fund stands in, with a warning that a sector fund falls less than one stock | qualified dividends |
| Cash | cash | T-bills | interest |

**Overlap.** For each stock you hold directly, the tool adds its share of every
stock fund you hold. The shares come from Yahoo's top-10 holdings for each fund:
today AAPL is 7.7% of VOO and 8.8% of QQQ. Your stocks are among the largest
companies, so they are usually in those lists. When one isn't, its share is
estimated by comparing its market value with that of a top-10 company in the
same fund.

**Single stocks use their own losses.** A stock's own 2008 loss is used: AAPL
lost 56.9% against the S&P 500's 36.8%. So holding a lot of one company shows up
in the loss numbers, not only in a warning.

### 4.3 "Your money"

- **What it is:** each account's value times its factor from the table in section 1.
- **Unrealised gains (optional):** you can also deduct the tax on the taxable
  account's unrealised gains, if you expect to sell rather than hold for life.
  This is off by default.
- **Both views** are always shown. The loss limit is judged on your money by
  default.

### 4.4 Loss checks (reused from what-if)

- The household's holdings become one set of weights on the your-money basis.
  These go to what-if's `evaluate()`, which runs the stress years, the
  simulation, correlations, concentration and share counts. What-if is not
  changed.
- **A stand-in for every young holding.** What-if fills in history for the
  young ETFs in its fixed list (SGOV becomes SHV, and so on) at any size. For
  any other holding that lacks 2008 data, it does so only when the holding is
  10% or more of the portfolio. Across several accounts, many small young
  holdings can add up, so the household tool gives every holding without 2008
  data a stand-in. It passes them through `evaluate()`'s existing `model_alloc`
  argument.
- **Two versions of the check.** The planner uses a simple yearly version of the
  same check: each holding's calendar-year return, weighted. The full what-if
  check on daily data then confirms the result.

### 4.5 Tax and inflation

**Yearly tax** on a holding in a taxable account = value × yield × the rate for
its kind of income:
- qualified dividends: 20%;
- interest: 29% (24% for Treasury interest);
- mutual-fund capital-gain payouts: 20%;
- international funds: 70% of dividends counted as qualified (ballpark); the
  foreign tax credit is ignored.

**Tax on a sale** = (price − what that purchase cost) × shares sold × rate:
- held over a year: 20%;
- held a year or less: 29%.

Losses reduce tax at the same rates. The report applies the $3,000-a-year limit
on using losses against salary. Money-market funds are always $1 a share, so
selling one creates no gain or loss.

**Inflation** is subtracted in the report, so returns can be read after
inflation. It does not change any trade, because it lowers every return by the
same amount.

### 4.6 The planner

The planner decides how many dollars of each holding each account should hold
after trading, and how much of each taxable purchase to sell.

**Rules it must follow:**
- each account's total stays the same, adjusted for any contribution or
  withdrawal you list, because money can't move between accounts;
- a 401(k) buys only from its menu;
- holdings you mark "keep" stay, such as $50k of VUSXX as a cash reserve;
- the household's loss in each of 2008, 2020 and 2022, on your money, stays
  within the limit;
- so does the loss of the accounts whose money you may need soon (by default
  every taxable account), on their own money, within a limit of their own
  (added after the third run, see section 6);
- optionally, no company above a cap you set, counting overlap;
- no purchase that would cancel a loss under the wash-sale rule (4.7);
- it never buys individual stocks. It may sell them to meet the limit or a
  company cap, or to realise a loss.

**What it maximises:** your money's expected after-tax growth over the next 10
years (ballpark returns), minus tax due now, minus trading costs. In practice it:
- uses the loss limit fully;
- avoids selling purchases with large gains;
- puts interest-paying holdings in tax-free accounts;
- sells purchases that are at a loss.

**How it is solved.** Every rule and the goal are sums of dollar amounts
multiplied by fixed numbers. That makes this a linear program, which a standard
solver (scipy's) answers exactly in well under a second, even with hundreds of
holdings and purchases.

**Which fund to buy** in an account and asset class, in order of preference:
1. a fund already held there;
2. otherwise the fund list's core choice for that class (SPYM, IDEV, IEMG, AGG, SGOV …);
3. in a 401(k), the cheapest menu fund in that class.

It never buys a fund that would cancel a loss.

**Tax limit.** With `--tax-budget 5000`, the planner pursues the same goal while
keeping tax due now at or below $5,000. The report shows $0, your limit and no
limit side by side.

**After solving:**
1. ETF and stock trades are rounded to whole shares (or fractional, where your
   broker allows); mutual fund trades are rounded to dollars.
2. The full what-if checks are run on the result.
3. If the daily-data check breaks the limit where the yearly version didn't, the
   limit is tightened by 0.5 points and the plan is solved again.

**Sensitivity.** The report shows how the plan changes if stocks are expected to
return 5% or 9% instead of 7%.

### 4.7 Wash sales and realising losses

**The rule.** A loss doesn't count if the same or a "substantially identical"
security is bought within 30 days before or after the sale. Purchases in any of
your accounts or your spouse's count.
- **IRA:** if the purchase is in an IRA, the loss is lost for good (IRS ruling
  2008-5).
- **401(k):** there is no ruling, so the tool treats 401(k) purchases as
  counting. This is a setting.

**What the tool treats as the same holding:**
- the same ticker;
- share classes of one fund, such as BND and VBTLX, or VOO and VFIAX;
- different funds on the same index, such as VOO, IVV, SPY and FXAIX on the
  S&P 500. The IRS hasn't said whether these count, so the tool assumes they do.
- for a stock, only the same stock.

The index comes from Yahoo's fund description, plus a short table of common
indexes. If the index can't be read and the funds are in the same near-copy
group, they are treated as the same.

**Inputs it needs:**
- purchases in the last 30 days in every account, including reinvested dividends;
- the automatic purchases: contributions and dividend reinvestment.

**Output:** a dated calendar with:
- the dates when each account must not buy a given holding;
- which automatic purchases conflict, and how much of the loss each one cancels.

**Realising losses (phase H3).** When a taxable purchase is below cost by more
than a threshold (for example $1,000 and 5%), the tool suggests selling it.
- **Replacement fund:** a fund from the same near-copy group that follows a
  different index.
- **Replacement for a stock:** its sector fund for 31 days, then optionally the
  stock again.
- **What the report says:** the loss, the tax it saves now, and that the tax is
  delayed rather than cancelled unless the new holding is kept for life or given
  to charity.

### 4.8 New money and withdrawals

- **Contributions** in the file are part of the plan. The planner sends them to
  underweight holdings in the right account first, which costs no tax, and only
  then trades.
- **Withdrawals** (amount, date, and either an account or "planner decides"):
  the planner picks the account and purchases with the least tax and keeps the
  limit after the withdrawal.
- **Output:** a 12-month schedule for contributions.

## 5. What's reused and what's new

| Piece | Where it is today | Change needed |
|---|---|---|
| Stress years, simulation, correlations, concentration, share counts | `whatif/whatif.py` `evaluate()` and the root modules it calls | none; used as a library |
| Stand-ins for young funds and money-market funds | `whatif/proxy_resolver.py`, `risk.RISK_PROXY_MAP` | none |
| Category → asset class | `universe/categories.py` | none |
| Near-copy groups and oldest-copy histories | `universe/` output | none |
| Before/after layout | what-if's comparison and report sections | reused; tax rows added in the new report |

**New:** a `household/` package containing:
- the input file and its checks;
- holding recognition;
- the tax model;
- the planner;
- the wash-sale calendar;
- the reports and the command line;
- tests and a made-up example file.

## 6. Phases

Each phase ends with tests passing and a short README section with results.

**H1. Household check, no trades.** About 700 lines plus tests.
- **Builds:**
  - the input file, template and CSV import of purchases;
  - recognition of every holding type in 4.2;
  - overlap;
  - the your-money view;
  - what-if's checks on the household;
  - yearly tax and after-inflation returns;
  - warnings.
- **Tests** (no network; Yahoo data stubbed):
  - each holding type is recognised;
  - the overlap and your-money arithmetic;
  - a stand-in for every young holding;
  - tax by kind of income;
  - purchase validation;
  - the example's numbers reproduced: 2008 −32.2%, AAPL 16.5%, tax $1,571.
- **Then:** you run it on your own file locally.

**H2. Planner.** About 500 lines plus tests.
- **Builds:**
  - the optimiser, using purchases, menus, "keep" rules, the company cap and the
    tax limit;
  - rounding and the final what-if check;
  - the trade list with reasons;
  - where contributions go.
- **Tests:**
  - it doesn't sell in a taxable account when a tax-free account can make the change;
  - it sells losses first, then the costliest purchases, and long-term before short-term;
  - account totals are unchanged;
  - menus and "keep" rules are respected;
  - the limit is still met after rounding;
  - the tax-limit mode works;
  - the example plan is reproduced: 40.7% stocks, −14.9% / −14.9%, $1,081 a year.
- **Result:** on the same fixed data the planner gets 40.2% stocks,
  −15.0% / −13.4% and $1,081 a year. The Roth holds T-bills instead of IUSB,
  because the fund list puts IUSB in BND's near-copy group. The 401(k) buys
  VBTLX at once, and the report asks you to check it, because share classes
  are H3. `household/README.md` has the details and a live-data run.
- **Changed after the first run on a real household** (2026-12-06), which put
  all new stock money into one international fund:
  - an S&P 500 fund is offered in any account that can buy ETFs, unless the
    account holds a fund in the same category; an option-income fund such as
    JEPI no longer blocks it;
  - US and international stocks keep a split you set (`international_share`,
    30% ± 5 points), because every stock fund is assumed to return the same;
  - a 401(k), 403(b), 457 or TSP without a menu buys only the funds it holds;
  - the loss limit has no default for `plan`; the report shows the plan at
    5%, 10%, 15% and 20%;
  - sale reasons give the planner's actual reason, wash-sale flags cover only
    funds in the same category, and the smallest purchase is $1,000.
- **Changed after the second run** (2026-12-06), which sold holdings for
  small modelled gains and still bought about 30% international:
  - a sale has to be worth at least $1,000 over 10 years after its tax,
    moving cash included; the loss limit and the company cap come first;
  - international stocks stay near today's share unless you set
    `international_share`; the 30% default is gone;
  - the report shows what each sale is worth in dollars, and why cash goes
    into stocks: 7% assumed for stocks against what the cash fund pays, with
    the loss limit setting how much;
  - `plan` shows the plan at several loss limits and asks for yours before it
    plans; `--limit` skips the question.
- **Changed after the third run** (2026-12-07), which put all the cash in the
  taxable accounts into one S&P 500 fund and left the 401(k) mostly cash. With
  one household-wide limit, the 401(k)'s cash met the limit while the taxable
  accounts, the money that may be needed in the next few years, went all
  stocks because stocks cost the least tax there:
  - the accounts whose money you may need soon (every taxable account unless
    the file lists them) get a loss limit of their own, judged on their own
    money: the household's unless you set another, or "none". `plan` shows
    the plan at several limits for them and asks; `--near-limit` skips the
    question;
  - they are checked on their own after rounding, with what-if's daily data
    too, and the planner aims lower when a check fails. If aiming lower can't
    be met (a holding you keep, for example), their limit is held at the last
    aim that could be met, and the household's is still aimed lower;
  - the report shows each group's losses before and after, the plan at other
    limits for the group, and the group's worst year at each household limit;
  - what each sale is worth now names the holding a sale spares, when keeping
    it would mean selling another one instead;
  - this is a goal you set for a group of accounts, not another rule: every
    stock fund is still assumed to return 7%. Replacing that with each fund's
    history is being tried separately before it goes into the planner.
- **Changed after comparing two runs** (2026-12-10) at taxable-account limits
  of 1% and 5%. With one household-wide limit, the household lost the same in
  2008 in both: the looser taxable limit only moved stocks out of the 401(k),
  and the retirement accounts' own loss was a number nobody had set:
  - the retirement accounts (every account that isn't taxable or under the
    taxable accounts' limit, unless the file lists others) can have a loss
    limit of their own, judged on their own money. `plan` shows the plan at
    5% to 30% for them and asks; `--retirement-limit` skips the question;
  - the limit for all accounts together may be "none". Each group's own limit
    then sets its risk, and one group's limit doesn't change the other
    group's trades. The template writes "none" for all accounts and 10% for
    each group. An account under neither limit has no limit at all, and the
    report says so;
  - the report shows the retirement accounts' losses and the plan at other
    limits for them; "Other loss limits" is shown only when there is a limit
    for all accounts together.

**H3. Wash sales and realising losses.** About 300 lines plus tests.
- **Builds:**
  - the same-holding table (share classes, same index);
  - the dated calendar;
  - conflicts with automatic purchases;
  - suggestions for realising losses.
- **Tests:**
  - the BND/VBTLX conflict is found;
  - an IRA purchase is flagged as a permanent loss;
  - the reinvested-dividend effect is computed ($84 in the example);
  - a replacement never follows the same index.

**H4. Measure what it saves.** About 250 lines.
- **Builds:** a replay of a few made-up households through 2008–2026, rebalancing
  every December. It compares the planner with "each account to the same mix"
  and "growth in the Roth". It records taxes paid, after-tax value at the end
  and years past the limit, using real prices and the purchases the replay
  itself creates.
- **Answers:** "is this worth running?", with measured dollars.

**Later, if you want them:**
- broker-specific importers for your accounts, after H1;
- the floor rule across accounts;
- retirement drawdown and Roth conversions;
- an LLM that reads statements into the input file. This would be the first
  API cost, and I would estimate it before running.

## 7. Cost and run time

- **Cost:** no LLM calls, and Yahoo data is free, so $0 of the $10 budget.
- **Check:** about a minute the first time, for one Yahoo lookup per holding;
  seconds after that, from the cache.
- **Plan:** seconds.

## 8. Privacy

- **Your files stay off git.** Your household file and every output go to
  git-ignored paths: `household/private/` and `household_check*.{json,md}`, in
  the same way as `whatif_*`. (The pattern is not `household_*`: git here
  ignores case, so that would also hide this plan.)
- **Tests and examples** use made-up households only.
- **Yahoo requests** contain only ticker symbols.
- **Before any push,** I check new files for personal data.

## 9. Known limits

- **Taxes are ballpark:**
  - no brackets or alternative minimum tax;
  - no state-specific rules; some states tax Treasury funds that hold less than
    50% Treasuries;
  - no 3.8% surtax unless you turn it on.
- **Three past years.** The yearly loss check uses only three past years. It
  says nothing about a different kind of crash. The simulation adds a range, with
  its usual caveats.
- **Stand-ins understate young stocks.** Stocks listed after 2008 use their
  sector fund for 2008, which understates the loss of a single stock.
- **Overlap is partly estimated:** it uses top-10 holdings plus the market-value
  estimate.
- **"Substantially identical" is undefined for funds.** The IRS hasn't defined
  it; the tool is cautious, and you decide.
- **Unrealised gains are ignored by default.** The tax on the taxable account's
  unrealised gains assumes you may never sell.
- **Expected returns drive some choices.** The ballpark expected returns decide
  trade-offs between tax now and future growth. The sensitivity rows show how
  much that matters.
- **401(k) rules vary:** trading limits, the fund menu, and whether you can turn
  off dividend reinvestment.
- **This is not tax advice.**

## 10. Decisions needed from you

1. **Approve H1** (check only, no trades)?
2. **Add scipy** as a dependency for the planner in H2? It is the standard Python
   library for this kind of solver. Without it the planner would follow fixed
   rules and couldn't guarantee the best answer.
3. **Ballpark defaults:**
   - tax 24% / 15% / 5%, withdrawals 29%;
   - inflation 2.5%;
   - expected returns: stocks 7%, bonds 4.5%, cash 4%.

   Are these acceptable?
4. **Loss limit on your money:** judge the loss limit on your money (after the
   tax owed on traditional accounts) by default?
5. **Wash-sale caution:** treat funds on the same index as the same holding, and
   401(k) purchases as counting?
6. **No stock buying:** the planner never buys individual stocks?
7. **Company warning:** warn when a single company exceeds 10% of your money, and
   sell only if you set a cap?
