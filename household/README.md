# Household check and planner (phases H1 and H2)

The household check measures all of your accounts as one portfolio: taxable,
traditional (IRA, 401(k), 403(b)), Roth and HSA. Each account can hold stocks,
ETFs, mutual funds, target-date funds, money-market funds, 401(k) funds with
no public ticker, and uninvested cash. The check proposes no trades; the
planner (below) does. The plan for both is `review/HOUSEHOLD_PLAN.md`.

A person with a spreadsheet can add up account balances. The check does the
parts that take a lot of lookups or arithmetic by hand:

- **"Your money" view.** A traditional account counts at 71% by default,
  because 29% goes to tax when the money comes out. Every percentage is shown
  on both the broker's numbers and on your money.
- **Companies counted through funds.** One company's total is the shares you
  hold directly plus its weight in the top 10 holdings of every stock fund you
  hold (the list Yahoo gives), in every account.
- **Losses in 2008, 2020 and 2022.** Each holding's own calendar-year return
  is weighted by your money. A single stock uses its own loss (AAPL fell
  56.9% in 2008), not its index's. Any holding without 2008 data gets a
  long-history stand-in.
- **Checks with daily prices (what-if).** The what-if tool's checks, run
  unchanged on the whole household: the past bad years with daily prices, a
  simulation of the next years, and how closely the holdings move together.
  The report explains each one in plain words.
- **Tax and returns.** It shows the yearly tax on dividends and interest in
  taxable accounts, and each holding's return after tax and after inflation.
- **Warnings.** These cover the wash-sale rule (same ticker only in H1),
  purchases less than a year old, and companies above 10% of your money.

There are no LLM calls and no API cost. Yahoo requests contain only ticker
symbols.

## Run it

```bash
uv run python -m household template                              # writes household/private/household.json
uv run python -m household import lots.csv --account Brokerage   # purchases from a broker CSV
uv run python -m household check household/private/household.json
uv run python -m household plan household/private/household.json  # suggested trades
```

The report goes next to the input file as `household_check.md` and
`household_check.json`. Use `--out DIR` to put it somewhere else. Both the
`household/private/` folder and every `household_check*` file are
git-ignored.

Options for `check`:
- `--limit 15` sets the loss limit for all accounts together (15, 15% and 0.15
  all mean 15%; `none` for no limit, so the losses are shown without a verdict).
  If neither the file nor `--limit` sets one, `check` uses 10% and says so in
  the report;
- `--no-whatif` skips what-if's daily-data checks;
- `--refresh` ignores the cache in `household/.cache/` (prices and today's
  interest rates are kept 1 day, fund data 7 days).

Options for `import`:
- `--account NAME` names the account, which is created if it isn't in the
  file; `--type` sets its type (default `taxable`);
- `--into PATH` is the household file (default `household/private/household.json`);
- `--cost-per-share` says the cost column is the price per share, not the total.

For each symbol in the CSV, `import` replaces the holding's purchases and sets
its share count to their total. When the count changes it prints the old one,
for example `VTI: 1 purchase, 60.0000 shares, cost $8,880.00 (was 100.0000
shares; check that the CSV lists every purchase)`. Lines it can't use are
skipped, and each gets a note with the reason: a date such as `Various`, 0
shares, or a cost that is missing or negative. The file is written to a
temporary file first and then swapped in, so a failed import leaves it as it
was.

The first run on an 8-holding file took about 10 seconds, what-if's checks
included.

## The input file

The file is one JSON document. `python -m household template` writes an
example that lists every setting at its default. Percentages are written with
a percent sign, such as `"15%"`; a fraction such as `0.15` works too. Any key
that starts with `_`, such as `"_note"`, is ignored, so it can hold notes.

One term comes up several times. **Your money** counts traditional (pre-tax)
accounts after the tax due when the money comes out: at 29%, $100,000 in a
401(k) counts as $71,000.

**Top level**

| Field | What it is |
|---|---|
| `settings` | The numbers the check and the plan use: loss limits, tax rates, expected returns and warnings. |
| `accounts` | One entry per account, each with its holdings. |
| `holdings_to_keep` | Holdings the plan must not sell below a dollar amount. |

**`settings`**

| Field | In the template | What it means |
|---|---|---|
| `max_loss_in_one_year_all_accounts` | `"none"` | The most all your accounts together may lose in a calendar year like 2008, 2020 or 2022, counted on your money, such as `"10%"`. `"none"` means no limit for all accounts together: the two limits below set the risk instead, each for its own group of accounts. With a number, the check says whether today's holdings stay within it, and the plan stays within it; `plan` asks for it each time, and Enter keeps this value. |
| `max_loss_in_one_year_retirement_accounts` | `"10%"` | The same limit for your retirement accounts together, counted on the value of those accounts alone. `"none"` (or leaving the line out) means they have no limit of their own. Plan only; `plan` asks for it when the line is in the file or the all-accounts limit is `"none"`. |
| `retirement_accounts_limit_applies_to` | `"all retirement accounts"` | Which accounts the line above covers: every account that isn't taxable and isn't under the taxable accounts' limit (IRAs, 401(k)s, Roth accounts, HSAs), a list of account names such as `["401(k)"]`, or `[]` for none. Plan only. |
| `max_loss_in_one_year_taxable_accounts` | `"10%"` | The same limit for your taxable accounts together, counted on the value of those accounts alone. `"none"` means they have no limit of their own. `"same as all accounts"` makes it follow the all-accounts limit, as leaving the line out does. Plan only; `plan` asks for it too. |
| `taxable_accounts_limit_applies_to` | `"all taxable accounts"` | Which accounts the line above covers: every taxable account, a list of account names such as `["Brokerage"]`, or `[]` for none. Plan only. |
| `loss_limits_to_compare_all_accounts` | `"5% to 20% in steps of 5%"` | The limits in `plan`'s table for all accounts together, shown before it asks for that limit: the lowest, the highest and the step. The table also shows your own limit and none. `plan` asks for these each time, and Enter keeps this value (see "Which limits the tables compare"). Plan only. |
| `loss_limits_to_compare_retirement_accounts` | `"5% to 30% in steps of 5%"` | The same for the retirement accounts' table. Plan only. |
| `loss_limits_to_compare_taxable_accounts` | `"1% to 5% in steps of 1%"` | The same for the taxable accounts' table, which also shows the household's limit. Plan only. |
| `stock_returns_to_simulate` | `["same as the planner", "7%", "history", "12%", "15%", "4% to 14%"]` | The stock returns that the report's simulation of other limits tries, one column each: `"same as the planner"`, `"history"`, a rate such as `"12%"` for the median compound annual growth rate over 10 years, or a range such as `"4% to 14%"`; at most 8. `"none"` leaves the simulation out (see "Other limits over 10 years"). Plan only. |
| `federal_income_tax_bracket` | `"24%"` | Your federal rate on interest, non-qualified dividends and short-term gains (held a year or less). |
| `federal_long_term_capital_gains_tax_rate` | `"15%"` | Your federal rate on qualified dividends and long-term gains (held over a year). |
| `state_income_tax_rate` | `"5%"` | Your state rate, added to all investment income except US Treasury interest. Muni-bond interest pays only this rate. |
| `pays_net_investment_income_tax` | `false` | `true` if you pay the extra 3.8% federal tax on investment income (income over $200,000 single or $250,000 married filing jointly). It adds 3.8% to everything except muni interest. |
| `tax_rate_on_traditional_ira_and_401k_withdrawals` | `"29%"` | The tax you expect to pay when money comes out of traditional (pre-tax) accounts. Their balances count as your money at 1 minus this rate. If the line is missing, it's your federal bracket plus your state rate. |
| `share_of_foreign_dividends_that_are_qualified` | `"70%"` | The part of international stock dividends taxed at the long-term rate. The rest is taxed at your income rate. |
| `count_taxable_accounts_after_tax_on_gains` | `false` | If `true`, the check also subtracts the tax you'd owe if you sold everything in your taxable accounts today. Gains and losses net out, and a net loss counts only up to $3,000. |
| `expected_inflation_per_year` | `"2.5%"` | Only used to show returns after inflation in the reports. |
| `expected_yearly_returns_before_inflation` | stocks `"7%"`, bonds `"4.5%"`, cash `"4%"`, real_estate `"6%"`, commodities `"4%"`, other `"5%"` | A rough yearly return for each kind of holding. The plan uses them to compare choices, and the check shows them for each holding. Bond and cash funds use what they pay now instead, so the bonds and cash numbers only apply to a fund that pays nothing and to the bond part of a mixed fund. |
| `warn_if_one_company_is_over` | `"10%"` | The check warns when one company is more than this share of your money. It counts the company's shares you own plus its part of each fund's top 10 holdings (see "Companies" under "How the numbers are computed"). Check only. |
| `plan_limit_per_company` | `"none"` | The plan keeps every company at or below this share, counted the same way. `"none"` means no limit. |
| `target_international_share_of_stocks` | `"same as today"` | The share of your stocks the plan keeps in international stocks, give or take 5 points. `"same as today"` keeps today's share. |
| `horizon_years_for_whatif_checks` | not written; 5 | How many years ahead what-if's own checks look inside `check`. The plan doesn't use it. |

**Each account**

| Field | What it means |
|---|---|
| `name` | Your name for the account. The reports use it, and so do `holdings_to_keep`, `taxable_accounts_limit_applies_to` and `import --account`. Each account needs a different name. |
| `type` | How the account is taxed. **`taxable`** (or `brokerage`, `individual`, `joint`, `trust`): tax every year on payouts, and on gains when you sell. **`traditional`, `ira`, `401k`, `403b`, `457`, `tsp`, `sep_ira`, `simple_ira`:** no tax inside; counted after the withdrawal tax. **`roth_ira`, `roth_401k`, `hsa`:** no tax inside and counted in full. `401k`, `403b`, `457` and `tsp` also tell the plan the account can only buy from its fund list. So does a `traditional` account whose name says 401(k), 403(b), 457 or TSP. |
| `holdings` | What the account holds (fields below). |
| `funds_available_to_buy` | The funds the plan may buy in this account, such as a 401(k)'s fund list. Without it, a 401(k), 403(b), 457 or TSP buys only funds it already holds. Other accounts buy from SPYM, IDEV, IEMG, AGG and SGOV, or from a fund of the same kind they already hold. |
| `contributions` | Money that goes into the account regularly (fields below). The plan report splits it among the funds the account should hold after the plan. |
| `dividends_reinvested_for` | Symbols whose dividends are reinvested automatically in this account. |
| `purchases_in_the_last_30_days` | Each recent buy: `symbol`, `date`, and optionally `shares`. |

The last three fields are used for wash sales. If you sell at a loss within 30
days of buying the same fund or stock, the loss can't be deducted that year.
The check and the plan flag such sales, and they count contributions and
reinvested dividends as buys.

**Each holding**

| Field | What it means |
|---|---|
| `symbol` | The ticker, such as `VTI`. Use `CASH` for uninvested cash. A fund with no public ticker can have any name, such as `"STABLE VALUE"`. |
| `shares` | How many shares you own. Not needed if you give `purchases` (their total is used) or `total_value`. |
| `purchases` | Each purchase you still hold (fields below). Only needed in taxable accounts, to work out the tax on selling; ignored in other accounts. |
| `total_value` | The holding's dollar value, for cash or a fund with no public price. It's used as is. |
| `price_per_share` | Used instead of Yahoo's latest price. |
| `similar_public_fund` | A public fund whose past returns, kind and yield stand in for a fund with no ticker, such as SHV for a stable-value fund. |
| `yearly_yield` | What the holding pays out in a year as a share of its value, such as `"4.1%"`. Used instead of Yahoo's figure. |
| `yearly_capital_gains_payout` | The gains a mutual fund pays out each year as a share of its value. They're taxed every year in a taxable account. If the line is missing: for a mutual fund, 0.3% (index and target-date funds) or 3% (other funds), times the fund's stock share; 0 for everything else. |
| `exempt_from_state_tax` | `true` if the holding's interest is free of state tax, as with US Treasury funds. The check spots Treasury funds by itself; this line overrides that. |

**Each purchase** (inside `purchases`)

| Field | What it means |
|---|---|
| `date` | The day you bought, as `"YYYY-MM-DD"`. More than a year ago means a long-term gain. |
| `shares` | The shares from that purchase that you still hold. |
| `total_cost` | The dollars you paid in total for those shares, not per share. |

`python -m household import` fills in a taxable account's purchases from your
broker's cost-basis CSV (see "Run it").

**Each contribution** (inside `contributions`)

| Field | What it means |
|---|---|
| `symbol` | The fund the money buys. |
| `dollars_each_time` | The amount each time. |
| `how_often` | `"monthly"` (the default if missing), `"every paycheck"`, `"weekly"`, `"quarterly"` or `"yearly"`. |

**Each entry in `holdings_to_keep`**

| Field | What it means |
|---|---|
| `account` | The account's name. |
| `symbol` | The holding. |
| `keep_at_least_dollars` | The plan keeps at least this many dollars of the holding. |

Files written with the earlier, shorter names still work. Each reads as its
new name, and giving both names for one thing is an error:

| Earlier name | Name now |
|---|---|
| `limit` | `max_loss_in_one_year_all_accounts` |
| `retirement_limit` | `max_loss_in_one_year_retirement_accounts` |
| `retirement_accounts` | `retirement_accounts_limit_applies_to` |
| `near_term_limit` | `max_loss_in_one_year_taxable_accounts` |
| `near_term_accounts` | `taxable_accounts_limit_applies_to` |
| `federal_income` | `federal_income_tax_bracket` |
| `federal_gains` | `federal_long_term_capital_gains_tax_rate` |
| `state` | `state_income_tax_rate` |
| `surtax` | `pays_net_investment_income_tax` |
| `withdrawal_tax` | `tax_rate_on_traditional_ira_and_401k_withdrawals` |
| `international_qualified` | `share_of_foreign_dividends_that_are_qualified` |
| `unrealised_gains_tax` | `count_taxable_accounts_after_tax_on_gains` |
| `inflation` | `expected_inflation_per_year` |
| `expected_returns` | `expected_yearly_returns_before_inflation` |
| `company_warning` | `warn_if_one_company_is_over` |
| `company_cap` | `plan_limit_per_company` |
| `international_share` | `target_international_share_of_stocks` |
| `horizon_years` | `horizon_years_for_whatif_checks` |
| `menu` | `funds_available_to_buy` |
| `reinvest_dividends` | `dividends_reinvested_for` |
| `recent_buys` | `purchases_in_the_last_30_days` |
| `lots`, and `cost` in each | `purchases`, and `total_cost` in each |
| `value`, `price`, `proxy` | `total_value`, `price_per_share`, `similar_public_fund` |
| `yield`, `cap_gain_payout`, `state_tax_free` | `yearly_yield`, `yearly_capital_gains_payout`, `exempt_from_state_tax` |
| `amount`, `every` (in a contribution) | `dollars_each_time`, `how_often` |
| `keep`, and `at_least` in each | `holdings_to_keep`, and `keep_at_least_dollars` in each |

Special cases:
- **A 401(k) fund with no public ticker:** give `total_value` (or `shares`
  and `price_per_share`) and a similar public fund as `similar_public_fund`.
  That fund supplies its history, class and yield.
- **Uninvested cash:** use symbol `CASH` with a `total_value`.
- **A broker on average cost:** for a mutual fund, enter one purchase at the
  average cost.

The check stops and lists every problem at once when:
- a holding's purchases don't add up to its share count;
- a date is in the future;
- an account type is unknown;
- a rate looks like a percent written as a plain number (`15` instead of
  `"15%"`), or a percent is over 100%;
- a loss limit, a tax rate or inflation is 100%. A 100% loss limit would be no
  limit at all; for the taxable accounts, write `"none"` for that;
- one thing is given under both its earlier and its new name.

It warns, and carries on, about:
- unknown keys, such as `share` instead of `shares`;
- purchases listed in tax-free accounts, which are ignored;
- taxable holdings without purchases.

## Results: the plan's made-up household

This is the household from section 3 of `review/HOUSEHOLD_PLAN.md`. Its file
is `household/examples/example_household.json`. Prices are pinned so the
values match the plan; everything else came from Yahoo on 2026-12-05.

**Your money:** $869,500 of $1,000,000. The 401(k)'s $450,000 counts as
$319,500.

| | Broker's numbers | Your money |
|---|---:|---:|
| Stocks | 80.0% | 80.3% |
| Bonds | 15.0% | 13.9% |
| Cash | 5.0% | 5.8% |

**Largest company: AAPL, 16.5% of your money ($143,890).** It is made up of:
- $100,000 held directly;
- $11,550 through VOO;
- $19,134 through the 401(k)'s VFIAX;
- $13,206 through QQQ.

Held directly, it is 10.0% of the broker total. MSFT is 9.5% of your money.

**Losses**, judged against the 15% limit:

| Year | Yearly check, your money | Yearly check, broker's numbers | What-if's daily check |
|---|---:|---:|---:|
| 2008 | −32.2% | −31.6% | −32.6% |
| 2020 | +29.8% | +28.0% | +28.0% |
| 2022 | −20.4% | −19.9% | −20.6% |

The household is outside the limit in 2008 and 2022. In 2008 the taxable
account alone lost an amount equal to 14.9% of the household's money.

The two checks differ by up to 1.8 points, for three reasons:
- **Rebalancing.** The yearly check holds each position through the year.
  What-if's backtest rebalances to the starting weights every day.
- **Stand-ins.** What-if's own fixed list replaces BND with AGG.
- **Start date.** What-if's year starts at the first close of January, so it
  misses the first day's return.

**Simulation** (what-if, sample 2007–2026). It estimates where a lump sum
ends up after 1 year:
- median +15%;
- 14% chance of ending down;
- 1-in-20 outcome −15%;
- 1-in-100 outcome −29%.

**Yearly tax** in the taxable account is $1,572:

| Holding | Yearly tax | Rate |
|---|---:|---|
| BND | $600 | 29% |
| VUSXX | $493 | 24%, Treasury interest, no state tax |
| AAPL, MSFT and VOO together | $479 | 20% |

The two interest-paying holdings are 25% of the account's value but cause 70%
of its tax. The tests reproduce the plan's $1,571 from the plan's fixed
yields; Yahoo's yields on the day of this run add $1.

**After tax and inflation**, compared between account types:

| | In the taxable account | In the 401(k) or Roth |
|---|---:|---:|
| VUSXX | +0.62% | +1.60% |
| BND | +0.44% | +1.64% |

**Stand-ins used:**
- SPY for VOO in 2008. VOO started in 2010; SPY is the oldest fund in VOO's
  near-copy group in the fund list.
- SHV for VUSXX in every year. A money-market fund keeps a $1 price, so its
  price history shows no return.

## Results: every kind of holding

A second made-up household (17 holdings in four accounts, not committed) was
run on live Yahoo data to check recognition:

| Holding | Recognised as | History used |
|---|---|---|
| META | US stock, Communication Services | VOX for 2008 (listed 2012), with a warning that a sector fund falls less than one stock |
| GOOG | US stock; GOOG and GOOGL counted as one company (Alphabet) | own |
| ORCL | US stock; short-term purchase at a loss flagged | own |
| ASML | international stock (Netherlands): 70% of dividends qualified | own. Its weight in QQQM is outside Yahoo's top 10, so it was estimated from company size: 1.5% |
| VTEB | muni bond ETF, taxed at 5% (state only); dividends reinvested while it is below cost, so the wash-sale warning fired | VWITX for 2008 |
| VXUS | international stock ETF | EFA for 2008 |
| FCNTX | mutual fund. Yahoo gives no category, so it is split by Yahoo's own percentages (97% US stocks). It is an active fund, so 2.9% a year of capital-gain payouts | own |
| VMFXX | money-market fund, interest taxed at 29% | SHV, every year |
| CASH | uninvested cash, 0.5% ballpark yield | SHV, every year |
| VTTSX | target-date fund: 54% US stocks, 36% international, 8% bonds, 2% cash | a blend of SPY, EFA, AGG and SHV in those shares, for 2008 |
| VFORX | target-date fund: 44% / 29% / 25% / 2% | own |
| VGIT | Treasury bond ETF, 24% (no state tax) | IEF for 2008 |
| VNQ | real estate ETF; dividends taxed as ordinary income | own |
| GLD | gold | own |
| DBMF | managed futures, counted as Other | none. It is left out of 2008 (97% of your money covered), and what-if's simulation starts in 2019. |
| STABLE VALUE | 401(k) fund with no ticker, described by its proxy SHV | SHV, every year |
| QQQM | US stock ETF | QQQ for 2008 and 2020 (listed October 2020) |

## How the numbers are computed

**Your money.** This is each holding's value times its account's factor:
- taxable, Roth and HSA: 1.0;
- traditional: 1 − the withdrawal tax.

With `count_taxable_accounts_after_tax_on_gains` on, the tax on selling every
taxable purchase is also taken off. Gains and losses net across the household,
and a net loss counts only for the $3,000 a year that can reduce other income.

**Yearly loss check.** For each holding:
1. Take its return from the last close of the previous year to the last
   close of the year.
2. Weight the returns by your money.

Holdings without data are left out and the rest are scaled up. A year with
less than 90% of your money covered is not judged. This is the same rule as
what-if's.

**Which history stands in.** The first rule that applies:
1. Your `similar_public_fund`. It is used in every year.
2. Money-market funds and cash: SHV, in every year.
3. Otherwise the holding's own data, for every year it covers.

For years before its data starts, the stand-in is the first of these that has
2008 data:
1. what-if's fixed list (`risk.RISK_PROXY_MAP`);
2. the oldest fund in its near-copy group in the fund list (`universe/output`);
3. what-if's category table;
4. for a stock, its sector fund;
5. for a target-date fund, a blend of index funds in its split;
6. a fund for its asset class.

If none has data, the holding is left out of 2008, with a warning.
What-if's checks get the same stand-ins through `evaluate()`'s `model_alloc`.

**Companies.** A company's total is:
- the shares you hold directly;
- plus, for each stock fund you hold, its weight in Yahoo's top-10 list times
  your money in that fund.

When a stock you hold directly is outside a fund's top 10, its weight is
estimated from the smallest company in the top 10 whose market value Yahoo
gives: that company's weight × (your stock's market value ÷ that company's
market value), and never more than that company's weight. The estimate is only made in:
- S&P 500 and total-market funds (Morningstar "Large Blend");
- Nasdaq-100 funds, for NASDAQ-listed stocks.

Target-date funds hold other funds, so the companies inside them are not
counted.

The top 10 is enough for the 10% warning. A company outside a fund's top 10
is smaller than the fund's 10th-largest holding. In December 2026 that was
1.72% of an S&P 500 fund (VOO), 1.55% of a total-market fund (VTI), 2.95% of
QQQ and 0.66% of a total-international fund (VXUS). So even with all your
money in QQQ, a company outside its top 10 is under 2.95% of your money. Only
a company in some fund's top 10, or one you hold directly, can come near 10%,
and both are counted.

**Tax.** Yearly tax on a taxable holding is value × yield × the rate for its
kind of income. Mutual-fund capital-gain payouts are added at the long-term
rate.

| Kind of income | Rate with the defaults |
|---|---|
| Qualified dividends | 20% |
| Interest | 29% |
| US Treasury interest | 24% |
| Muni interest | 5% |
| Foreign dividends | 70% counted as qualified |
| Payouts of option-income funds such as JEPI and JEPQ | 29%, as ordinary income |

Option-income funds are those in Yahoo's categories Derivative Income, Option
Writing and Options Trading. Most of what they pay comes from selling options,
which is taxed as ordinary income. Some of these funds pay part as return of
capital or capital gains, which is taxed less, so 29% is the high end.

Capital-gain payouts are ballpark: 0.3% a year for index mutual funds, 3% for
active stock mutual funds, 0% for ETFs.

**What cash and bond funds earn.** Yahoo's yield for a fund is what it paid over
the past 12 months. That is a poor guide to what it earns from now on. When rates
move it lags: on 9 December 2026 a 3-month Treasury bill paid 4.38%, while SGOV,
which holds such bills, showed 3.62%. And a bond fund's payouts leave out what its
bonds gain as they near maturity, if they were bought below face value. So cash and
bond funds earn today's market yield instead:

| Kind of fund | Earns a year |
|---|---|
| Money-market funds; Treasury-bill funds (SGOV) | today's yield on the Treasury bills they hold: 3 months, or the range in the fund's name ("0-3 Month": 1.5 months) |
| Treasury funds | today's Treasury yield for the typical time to maturity of the fund's bonds |
| Bond funds that also hold corporate bonds | the same, plus their share in corporate bonds × what corporate bonds of the same years to maturity pay more than Treasuries today |
| Inflation-protected funds | today's yield of inflation-protected Treasuries over inflation, plus your `expected_inflation_per_year` |

Each fund's fee is taken off. The typical time to maturity and share in corporate
bonds come from the indexes such funds follow:

| Morningstar category | Years | In corporate bonds |
|---|---:|---:|
| Short Government | 2 | — |
| Intermediate Government | 5 | — |
| Long Government | 15 | — |
| Short-Term Bond | 3 | 30% |
| Intermediate Core Bond, Intermediate-Term Bond | 8.5 | 25% |
| Intermediate Core-Plus Bond | 8.5 | 35% |
| Long-Term Bond | 23 | 55% |
| Corporate Bond | 11 | 100% |
| Inflation-Protected Bond | 7.5 | — |
| Short-Term Inflation-Protected Bond | 2.5 (the 5-year yield: the shortest the Treasury publishes) | — |

A range in the fund's name replaces the typical years: "1-3 Year" is 2 years,
"7-10 Year" 8.5, "20+ Year" 25. A fund named Treasury or Government counts no
corporate bonds, unless its name also says Corporate or Credit: a
"Government/Credit" fund holds both kinds and keeps its category's share. One
named Corporate, and not Treasury or Government, counts all of them.

What corporate bonds pay more than Treasuries depends on their years to maturity.
On 8 December 2026 it was 0.67% at 1–3 years, 0.84% at 3–5, 0.99% at 5–7, 1.14% at
7–10 and at 10–15, and 1.12% over 15 years. Each range counts at its middle (over 15
at 20 years), with a straight line between them: at 3 years, halfway between 0.67%
and 0.84%, 0.755%.

For example, a total bond fund (AGG) on 9 December 2026: 8.5-year Treasury 4.88% +
25% × 1.14% − 0.03% fee = 5.135%, where Yahoo showed 4.14%. Mortgage bonds are
counted like Treasuries, so such funds come out a little low: about 0.1 point for a
total bond fund.

Municipal, high-yield, bank-loan, mortgage, multisector, international and other
bond funds, and ultrashort funds that hold corporate bonds, keep Yahoo's figure:
Treasury yields don't describe them well enough. A `yearly_yield` you give a holding
in the household file is used as it is.

The yields come from two public sources that need no key: the US Treasury's daily
yield curves (home.treasury.gov) and the ICE BofA US Corporate indexes' extra yield
over Treasuries, overall and by years to maturity (FRED, fred.stlouisfed.org). The
requests carry no personal data. If they can't be downloaded, an older copy is used.
A site that doesn't answer, or answers that it's busy or won't serve the file
(HTTP 403, 429 or 5xx), is tried once per run and not again for 10 minutes
(`--refresh` tries at once). So a run without the network waits at most 20
seconds per site. Without the Treasury's curves every fund keeps Yahoo's figure, and the report says
so. Without the figures by years, the overall one is used (0.95% on 8 December
2026); without that too, the corporate part is left out and each fund's line says
so. Both reports list each cash and bond fund
under "What cash and bond funds earn", with how its yield was worked out and Yahoo's
figure beside it.

**After tax and inflation.**
- Stocks are assumed to return 7%; bonds and cash earn the yield above.
- In a taxable account, the yearly tax is taken off that return.
- In a tax-free account it isn't. In a traditional account the withdrawal tax
  is already taken off "your money".
- Inflation (2.5%) is then subtracted.

## The planner (phase H2)

`plan` suggests trades for the whole household. For all accounts at once it
chooses what to sell (in a taxable account, which purchases) and what to buy
with the money, so that:
- the household's loss on your money in each of 2008, 2020 and 2022 stays
  within the limit you set for all accounts together, if you set one;
- the loss on your retirement accounts together (or the accounts the file
  lists under `retirement_accounts_limit_applies_to`) stays within a limit of
  their own, `max_loss_in_one_year_retirement_accounts`, if you set one;
- the loss on your taxable accounts together (or the accounts the file lists
  under `taxable_accounts_limit_applies_to`) stays within a limit of their own,
  `max_loss_in_one_year_taxable_accounts`;
- international stocks stay near their share of your stocks today, give or
  take 5 points, unless you set `target_international_share_of_stocks`;
- every sale is worth at least $1,000 over 10 years after its tax, moving
  cash included; otherwise the holding stays as it is;
- the tax due now is as small as possible and the expected growth over 10
  years as large as possible.

By hand this means trying combinations; the plan document's example tried
every split in $5,000 steps. The planner weighs all of them exactly with
scipy's solver, then checks its answer with what-if's daily data and solves
again if that check fails.

```bash
uv run python -m household plan household/private/household.json
uv run python -m household plan household/private/household.json --tax-budget 5000
```

Before it plans, `plan` shows the plan at several loss limits and asks for
yours (see "The loss limit is your choice" below). Then it does the same for
your retirement accounts, when they have a limit of their own (see "A limit
for each group, none for the household"), and for your taxable accounts (see
"The loss limit for your taxable accounts").

The report goes next to the input file as `household_plan.md` and
`household_plan.json`; both are git-ignored. It has:
- each trade with a one-line reason. For a sale this is the planner's real
  reason: payouts taxed every year (an option-income fund such as JEPI grows
  about 4.7% a year after tax in a taxable account, against 6.8% for SPYM), a
  larger fall in a past bad year than the fund that replaces it (with a
  pointer to `holdings_to_keep` if you want to hold on to it), or the household's loss
  limit;
- what each sale is worth: the expected gain it adds over 10 years, after the
  yearly tax, less the tax due now, compared with the best plan that keeps the
  holding; or "Not worked out: the sale is needed to keep all your accounts
  together within your 15% loss limit" (or the limit for your retirement or
  taxable accounts) when no plan that keeps it is within the limit. When keeping it
  would mean selling another holding instead, the report names that holding:
  the other sale counts $1,000 too, so such a sale can be worth less than
  $1,000 and still be made;
- when the plan moves cash into stocks, why: a mean yearly return of 7% for
  stocks against what the cash fund earns at today's rates (4.38% for VUSXX on
  9 December 2026), the loss limit sets how much, and the share in stocks if
  the mean yearly return of stocks were 5% instead;
- the expected (mean) gain in one year, now and after the trades: the mean
  gain of all your accounts together over one year, with a mean yearly return
  of 7% for stocks, after the yearly tax in taxable accounts, and with
  traditional accounts counted after the tax due when you withdraw;
- the plan again at other loss limits (by default 5% to 20% in steps of 5%,
  and yours): stocks, the loss in the worst past year in percent and dollars,
  the expected (mean) gain in one year and the tax due now (only with a limit
  for all accounts together);
- the losses of your retirement accounts on their own, and the plan again at
  other limits for them (by default 5% to 30% in steps of 5%, yours and none),
  when they have a limit of their own or the household has none;
- the losses of your taxable accounts on their own, and of your other
  accounts, before and after; and the plan again at other limits for the
  taxable accounts (by default 1% to 5% in steps of 1%, the household's limit,
  yours and none);
- each account before and after;
- the tax due now, and the losses and the mix before and after;
- a wash-sale calendar;
- where new contributions should go;
- the plan again with a mean yearly return of stocks of 5% and 9%;
- each table of other limits over 10 years: every row run through the same
  10,000 ten-year paths made from the actual years 1928-2025, at several stock
  returns (see "Other limits over 10 years").

Options for `plan`:
- `--limit 15` sets the loss limit for all accounts together (`none` for no
  limit) and skips the question;
- `--retirement-limit 20` sets the limit for your retirement accounts (`none`
  for no limit of their own) and skips that question;
- `--near-limit 10` sets the limit for your taxable accounts (`none` for no
  limit of their own) and skips that question;
- `--limit-table 5,20,5`, `--retirement-table 5,30,5` and `--near-table 1,5,1`
  set which limits each table compares (the lowest, the highest and the step,
  in percent) and skip those questions (see "Which limits the tables compare");
- `--tax-budget 5000` caps the tax due now, in dollars. The report then also
  shows the plan with a $0 cap and with no cap, side by side;
- `--no-simulation` leaves out the simulation of other limits over 10 years;
- `--no-whatif`, `--refresh` and `--out DIR` work as for `check`.

`settings.plan_limit_per_company` (for example `"12%"`) adds a cap on any one
company, counted through funds the same way the check counts it.

### The loss limit is your choice

The limit is the most your money may lose in a calendar year such as 2008 or
2022. There is no right default: it trades a smaller loss in a bad year for a
smaller gain in ordinary years, and it sets how much of your money goes into
stocks. So `plan` asks for it before it plans. It first asks which limits to
compare (Enter keeps 5% to 20% in steps of 5%), then works out the plan at each
of them and at the household file's `max_loss_in_one_year_all_accounts` if it
has one. For the made-up household below (fixed data):

```text
Loss limits to compare for all your accounts together: 5% to 20% in steps of 5% (the default).
Press Enter to keep them, or type others for this run: the lowest, the highest and the step,
for example 10 25 5 or 10% to 25% in steps of 5%:

The plan at these limits, measured with calendar-year returns (the check with daily prices
may lower the stocks a little more).
"Expected gain" is the mean gain of all your accounts together over one year
with that plan.

   Limit  Stocks  Worst year and its loss               Expected gain  Tax due now
      5%   20.0%  2022: -5.0% ($43,475)                       $38,149      $18,909
     10%   29.7%  2008: -10.0% ($86,950)                      $41,595       $5,957
     15%   40.2%  2008: -15.0% ($130,425)                     $45,154        -$870  <- household file
     20%   52.9%  2008: -20.0% ($173,900)                     $48,226        -$870

Loss limit for all your accounts together: 15% (from your household file).
Press Enter to keep it, or type another for this run, for example 10 for 10%,
or none to give your retirement and taxable accounts a limit each instead: 12.5
Planning with these loss limits: 12.5% for all your accounts together. ...
```

Enter keeps the file's limit, and so does Enter at the question about which
limits to compare: an answer is for this run only and the file isn't changed.
The rows can be typed as three numbers (10 25 5) or as the file writes them
(10% to 25% in steps of 5%). For the limit, 10, 10% and 0.10 all mean 10%, and none means
no limit for all accounts together (see "A limit for each group, none for the
household"). A wrong answer is asked again. `--limit` skips the question, and
so does running `plan` without a terminal, for example from a script; it then
uses `max_loss_in_one_year_all_accounts` from the file. A file with `"none"`
there isn't asked this question: it has chosen a limit for each group instead,
as the template does. The taxable accounts keep their own limit if you change
the all-accounts limit; write `"same as all accounts"` to make it follow.

### Which limits the tables compare

Before each of its tables, `plan` asks which limits to compare: the lowest,
the highest and the step, in percent. "2 10 2" (or "2% to 10% in steps of
2%") compares 2%, 4%, 6%, 8% and 10%. The highest is always a row, so "2 9 3"
compares 2%, 5%, 8% and 9%. A step below 1% works too: "0.5 3 0.5" is 0.5%,
1%, 1.5% and so on up to 3% (here 0.5 means 0.5%, not 50%). Enter keeps the
file's setting, one for each table:

```json
"loss_limits_to_compare_all_accounts": "5% to 20% in steps of 5%",
"loss_limits_to_compare_retirement_accounts": "5% to 30% in steps of 5%",
"loss_limits_to_compare_taxable_accounts": "1% to 5% in steps of 1%",
```

These are also what a file without the lines gets. Every table adds your own
limit and none, and the taxable accounts' table also adds the household's
limit. The report's tables of other limits, made after planning, use the same
rows. Each row is a plan of its own, so a table compares at most 20 limits.
`--limit-table`, `--retirement-table` and `--near-table` (for example
`--near-table 1,5,1`) set the rows from the command line and skip the
question, and running `plan` without a terminal uses the file's settings.

These numbers are for calendar years, before rounding to whole shares. The
report repeats the table after planning, with each limit aimed as far below
itself as the plan had to be for what-if's daily data; your own row is the
plan itself, after rounding, with the same numbers as the report's summary.
For the same household (fixed data, $869,500 of your money):

| Limit for all your accounts | Your money in stocks | Your worst past year | Your loss in that year | Expected (mean) gain in one year | Tax due now |
|---|---:|---:|---:|---:|---:|
| 5% | 20.0% | −5.0% (2008) | −$43,475 | $38,149 | $18,909 |
| 10% | 29.7% | −10.0% (2022) | −$86,950 | $41,595 | $5,957 |
| 15% | 40.2% | −15.0% (2008) | −$130,364 | $45,140 | −$870 |
| 20% | 52.9% | −20.0% (2008) | −$173,900 | $48,226 | −$870 |

Going from 15% to 10% gives up $3,545 of expected gain a year to lose $43,414
less in a year like 2008, and costs $5,957 of tax now because the taxable
account has to sell stocks with gains.

### Other limits over 10 years

The tables of other limits show each limit's plan in the worst past year,
and its expected (mean) gain in one year, with a mean yearly return of 7% for
stocks. The report's section "Other limits over 10 years" shows what each row
would do over the next 10 years, at several stock returns. It runs every row
of every table through the same 10,000 simulated ten-year paths and compares
each row with your plan, in dollars. Your plan's row shows the median of how
much money you would have, such as "$1,710,903". A cell such as
"+$27,627 (40%)" in another row means: the median, over the paths, of that
row's money less your plan's on the same path is $27,627, and the probability
that the row ends with less money than your plan is 40%. Before the tables,
one paragraph explains how the paths are made.

- **The paths** are drawn from the actual years with a stationary bootstrap:
  blocks of consecutive years, 5 years long on average, so periods such as
  1929-1932 and 2000-2002 stay together. The
  years come from Aswath Damodaran's public table at NYU Stern: the S&P 500
  with dividends, 3-month T-bills, 10-year Treasury bonds and Baa corporate
  bonds, each year since 1928. `plan` downloads it once a month into
  `household/.cache/history`. Without it (no network and no copy) the report
  says so and leaves the section out.
- **Stock returns:** each column multiplies every year's stock growth by one
  number, so good and bad years keep their pattern and only the level moves:
  - `"same as the planner"`: the planner's 7% as the arithmetic mean of
    single-year returns, which is how the planner uses it. The median
    compound annual growth rate over 10 years is then 5.8%;
  - `"7%"`, `"12%"`, `"15%"`: the median compound annual growth rate over 10
    years is that rate;
  - `"history"`: the years as they were: the median path grows 10.6% a year,
    and the mean of the paths is 10.2% a year, against the S&P 500's compound
    annual growth rate of 10.0% over 1928-2025;
  - `"4% to 14%"`: each path gets its own rate, drawn from a uniform
    distribution over the range.

  `stock_returns_to_simulate` in the file sets the columns.
- **Other holdings:**
  - every holding that isn't cash or bonds follows the S&P 500;
  - a single company also gets, each year, one of its past yearly gaps to
    SPY since 2008, with its past lead removed so that its mean yearly return
    is the S&P 500's. With under 5 years of prices it follows the S&P 500;
  - bonds follow a mix fitted to AGG's 2004-2025 returns (0.37 of the
    Treasury bond, 0.29 of Baa bonds, 0.34 of T-bills), with AGG's own
    returns where it has them, shifted so that each bond fund's mean return is
    its yield today;
  - cash earns today's yield, or, in the tables "If cash rates change", the
    T-bill rate of each year drawn after the first year.
- **Taxes** are counted as in the rest of the plan. Each row starts after its
  trades, less its tax due now. No money is added or taken out.

For each table the section shows:
- after 10 years: the median (of your plan's money in dollars, and of each
  other row's difference from it), and the probability that a row ends with
  less money than your plan; then the 10th and 90th percentiles;
- after 1 year: the same as the first;
- the maximum drawdown of the group's money within the 10 years, measured at
  year-ends (median, 90th and 99th percentiles), beside the loss in the worst
  past year;
- after 10 years with cash at past T-bill rates.

For the example household (fixed data, Damodaran's table for 1928-2025), against
the plan at 15%, after 10 years:

| Loss limit | Your money in stocks | Planner's 7% (arithmetic mean) | History | 15% |
|---|---:|---:|---:|---:|
| 5% | 20.0% | −$90,898 (72%) | −$263,204 (90%) | −$492,345 (96%) |
| 10% | 29.7% | −$43,286 (70%) | −$132,924 (89%) | −$252,144 (96%) |
| 15% (yours) | 40.2% | $1,371,089 | $1,710,903 | $2,161,943 |
| 20% | 52.9% | +$27,627 (40%) | +$135,410 (16%) | +$278,974 (5%) |

| Loss limit | Loss in the worst past year | Maximum drawdown within 10 years, 90th percentile, history |
|---|---:|---:|
| 5% | −$43,475 (2022) | $120,084 |
| 10% | −$86,950 (2008) | $218,243 |
| 15% | −$130,364 (2008) | $319,882 |
| 20% | −$173,900 (2008) | $441,545 |

The plan at 15% starts at $869,557 after its trades and their tax. At 20%
instead of 15%, the median difference is +$27,627 if the arithmetic mean of
single-year stock returns is 7%, and +$135,410 if stocks do as they did in
1928-2025. The probability that the 20% plan ends with less money than the
plan at 15% is 40% and 16%. With stock returns as in 1928-2025, the 90th
percentile of the maximum drawdown is $441,545 for the 20% plan and $319,882
for the plan at 15%. The 5% and 10% plans also pay $18,909 and $5,957 of tax
now, against −$870 for the plan at 15%.

### A limit for each group, none for the household

Your retirement accounts and your taxable accounts hold money for different
times. The retirement money is for later, with years to recover from a bad
year; the taxable money you may need within a few years. With one limit for
all accounts together, a looser limit for the taxable accounts mostly moves
stocks out of the retirement accounts, and the household's risk stays where
the one limit put it. So the template has no limit for all accounts together
and a limit for each group:

```json
"max_loss_in_one_year_all_accounts": "none",
"max_loss_in_one_year_retirement_accounts": "10%",
"retirement_accounts_limit_applies_to": "all retirement accounts",
"max_loss_in_one_year_taxable_accounts": "10%",
"taxable_accounts_limit_applies_to": "all taxable accounts",
```

Each limit is judged on the value of its group's accounts, and neither changes when the
other does. The retirement accounts are every account that isn't taxable and
isn't under the taxable accounts' limit: IRAs, 401(k)s, Roth accounts and
HSAs. `plan` skips the household's question and asks for the retirement
accounts' limit, then for the taxable accounts'. For the made-up household
of the next section ($100,000 of cash in a taxable account, $400,000 in a
traditional IRA), with 15% and 2% in the file (fixed data, from the tests):

```text
IRA is your retirement account: money for later, with years to recover from a bad one.
With no limit for all accounts together, this limit sets how much of it goes
into stocks.

Loss limits to compare for IRA: 5% to 30% in steps of 5% (the default).
Press Enter to keep them, or type others for this run: the lowest, the highest and the step,
for example 10 25 5 or 10% to 25% in steps of 5%:

The plan at these limits for IRA (calendar years only).
"Expected gain" is the mean gain of all your accounts together over one year
with that plan.

   Limit  Stocks  Worst year and its loss                Expected gain  Tax due now
      5%   21.5%  2022: -5.0% ($14,200)                        $17,025           $0
     10%   36.1%  2008: -10.0% ($28,400)                       $18,276           $0
     15%   50.8%  2008: -15.0% ($42,600)                       $19,527           $0  <- household file
     20%   62.4%  2008: -20.0% ($56,800)                       $20,470           $0
     25%   73.6%  2008: -25.0% ($71,000)                       $21,359           $0
     30%   84.8%  2008: -30.0% ($85,200)                       $22,247           $0
    none  100.0%  2008: -36.8% ($104,512)                      $23,456           $0

Loss limit for IRA: 15% (from your household file).
Press Enter to keep it, or type another for this run, for example 15 for 15%,
or none for no limit of its own:
```

The IRA is $284,000 of your money, after the 29% withdrawal tax. Each 5
points of its limit adds $900 to $1,250 a year of expected gain, and $14,200
to what it would lose in a year like 2008. The taxable account's questions
follow, with a table from 1% to 5% and none, and then "Planning with these loss
limits: none for all your accounts together, 15% for IRA and 2% for Brokerage."
With these
two limits the IRA's trades are the same whether Brokerage's limit is 1%, 2%,
5% or none: only Brokerage's trades change.

The report shows each group's losses on its own, and "Other limits for IRA"
and "Other limits for Brokerage" in place of "Other loss limits". Tax due now
and the stocks sold come from the taxable accounts, so a group's table leaves
those two columns out when every row has the same, and says so under the
table: in this example the IRA's limit never changes Brokerage's trades.

Without a limit for all accounts together, an account under neither group's
limit has no limit at all (for example an HSA when
`retirement_accounts_limit_applies_to` lists only `["401(k)"]`). The plan
puts it where it is expected to grow the most, which is all stocks, and the
report and the command line say so. A file with `"none"` for all three
limits stops with "no loss limit is set".

A number for all accounts together and `"none"` (or no line) for the
retirement accounts plans the household as one pool with a separate limit for
the taxable accounts, as before. With numbers for both, both hold, each on the
value of its own accounts.

### The loss limit for your taxable accounts

The household's limit is judged on all your accounts together. With only that
limit, the planner puts the stocks where they cost the least tax: in the
taxable accounts. A 401(k) full of cash can then meet the household's limit
while a taxable account is all stocks. That is a problem if you may need the
taxable money in the next few years.

So the taxable accounts get a loss limit of their own, judged on the value of
those accounts alone: `max_loss_in_one_year_taxable_accounts` (`"none"` for no limit of
their own, `"same as all accounts"` to follow the household's limit, as a file
without the line does).
`taxable_accounts_limit_applies_to` lists other accounts instead (`[]` for
none). `plan` asks for the limit after the household's. A made-up household has $100,000 of cash in a
taxable account and $400,000 in a traditional IRA (fixed data, from the
tests):

```text
Brokerage is your taxable account. With only the
household's limit, the planner may put most of the stocks in it, where they often cost
the least tax. A limit of its own keeps it safer; the stocks then go to your other accounts.

Loss limits to compare for Brokerage: 1% to 5% in steps of 1% (the default).
Press Enter to keep them, or type others for this run: the lowest, the highest and the step,
for example 10 25 5 or 10% to 25% in steps of 5%:

The plan at these limits for Brokerage, the household at 15% (calendar years only).
"Expected gain" is the mean gain of all your accounts together over one year
with that plan.

   Limit  Stocks  Worst year and its loss                Expected gain  Tax due now  Stocks sold
      1%    9.7%  2008: -1.0% ($1,000)                         $20,352           $0           $0
      2%   12.7%  2022: -2.0% ($2,000)                         $20,395           $0           $0
      3%   15.6%  2022: -3.0% ($3,000)                         $20,435           $0           $0
      4%   18.5%  2022: -4.0% ($4,000)                         $20,476           $0           $0
      5%   21.5%  2022: -5.0% ($5,000)                         $20,516           $0           $0
     15%   49.3%  2008: -15.0% ($15,000)                       $20,882           $0           $0  <- the household's limit
    none  100.0%  2008: -36.8% ($36,800)                       $21,347           $0           $0

Loss limit for Brokerage: 15%, the same as for all your accounts together.
Press Enter to keep it, or type another for this run, for example 10 for 10%,
or none for no limit of its own: 10
Planning with these loss limits: 15% for all your accounts together and 10% for Brokerage. ...
```

The table goes from 1% to 5% in steps of 1% (or the limits you chose when
asked), then the household's limit, the file's
`max_loss_in_one_year_taxable_accounts` if it sets one, and none. Any number is
an answer, such as 10 here.

With no limit of its own, Brokerage would be all stocks (SPYM) and would have
lost $36,800 in 2008, while the household as a whole stayed within 15%. At
10%, Brokerage holds 36.0% in stocks and loses 10.0% in 2008 and in 2022. The
IRA holds more of the stocks: 55.2%, against 33.4% with no limit of
Brokerage's own. The household's expected gain is $20,709 a year, against
$21,343. So the answer 10 costs $634 a year of expected gain, and in a year
like 2008 Brokerage would lose about $10,000 instead of $36,800.

The report then adds:
- a summary line, "Brokerage: 0.0% in stocks now, 36.0% after the trades.
  In 2008, this account would have returned +2.8% as it is now and −10.0%
  after the trades; in 2020, +0.8% and +9.1%; and in 2022, +0.9% and −10.0%.
  Each of these years stays within the 10% limit for this account.";
- "Losses by group of accounts": each group's return in past bad years, as a
  percentage of the group's value;
- "Other limits for Brokerage": the table above, after planning;
- the reason on each trade the limit needs, for example "Keeps Brokerage
  within the 10% limit for this account. Holding it here costs 1.22% of its
  value a year in tax on its interest." for AGG.

If what-if's daily data shows a larger loss for the group, the planner aims
its limit lower and solves again, as for the household. If aiming lower can't
be met (a holding you keep, for example), the group's limit is held at the
last aim that could be met, while the household's is still aimed lower where
it needs to be, and the report says so.

### Results: the plan's made-up household

The example file sets `target_international_share_of_stocks` to
`"same as today"`, so the planner keeps today's share of international stocks:
none, as in the plan document's example. It sets
`taxable_accounts_limit_applies_to` to `[]`, so the household is one pool,
also as in the plan document. Without that line the taxable account would get
a 15% limit of its own, and the planner would sell all its AAPL ($17,000 of
tax) and $13,000 of MSFT ($1,560): AAPL fell 56.9% in 2008 and MSFT 44%.

**On fixed data** (the check's test data; `tests/test_planner.py`):

| Account | Trades |
|---|---|
| Brokerage (taxable) | Sell all BND: 625 shares bought in 2021, $50,000, a $6,000 loss. Buy 83 VOO ($49,800). Keep AAPL, MSFT, the 2016 VOO purchase and VUSXX. |
| 401(k) | Sell all VFIAX ($350,000). Buy $350,000 of VBTLX. |
| Roth IRA | Sell all QQQ ($150,000). Buy 1,219 SGOV ($149,937). |

| | Before | After |
|---|---:|---:|
| Your money in stocks | 80.3% | 40.2% |
| 2008 loss on your money | −32.2% | −15.0% |
| 2020 | +29.8% | +19.1% |
| 2022 | −20.4% | −13.4% |
| Yearly tax on dividends and interest | $1,571 | $1,081 |
| AAPL, counting funds | 16.5% | 13.3% |
| Expected (mean) gain in one year | $54,419 | $45,140 |

- **What each sale is worth**, over 10 years against the best plan that keeps
  the holding: BND $2,380, VFIAX $18,763, QQQ $20,985. A plan that keeps
  VFIAX or QQQ has to meet the limit another way, which costs more.
- **Tax due now: −$870**, a saving. The $6,000 loss reduces this year's other
  income by $3,000, which saves $870 at 29%. The other $3,000 carries forward
  to later years.
- **New money:** the 401(k)'s $2,000 a month goes to VBTLX instead of VFIAX.
- **Wash sales:** don't buy BND or AGG in any account until 2027-01-05.
- **Other stock returns:** at 5% a year instead of 7% the plan is the same. At
  9% it also sells all the AAPL ($100,000, $17,000 of tax now) and buys VOO,
  and holds 47.9% in stocks. AAPL fell 56.9% in 2008 and the S&P 500 36.8%, so
  the swap leaves room for more stocks within the limit.

**On live Yahoo data** (2026-12-06, run with `plan` itself; the file pins
prices, so the values are the same):
- **What-if's daily check was stricter.** The first answer was a hair past
  15% in 2008 after rounding to whole shares, and what-if's daily data put
  2008 at −16.4%: it rebalances every day and uses AGG's history for BND.
  So the planner aimed
  for 13.5% instead of 15% and solved again. The second answer passed both
  checks: 2008 −13.5% on the yearly numbers and −14.9% on the daily data.
- **Trades:**
  - 401(k): sell $305,052 of VFIAX, keeping $44,948; buy $112,673 of VBTLX
    and $192,379 of the money-market fund VMFXX.
  - Roth IRA: sell all QQQ; buy $149,965 of AGG.
  - Brokerage: nothing. The taxable account's $300,000 of stocks already uses
    the room for stocks under the lower target, so BND isn't swapped for VOO.
    No tax is due, and the yearly tax stays $1,572.
- **Result:** 38.2% of your money in stocks; 2008 −13.5%, 2020 +19.0%,
  2022 −13.5%. The VFIAX sale is worth $19,546 over 10 years and the QQQ sale
  $20,228.
- **Run time:** 15 seconds, what-if's checks on both answers included.

### Compared with the hand search in the plan

Section 3 of `review/HOUSEHOLD_PLAN.md` found a plan by trying every
combination in $5,000 steps: 40.7% in stocks, −14.9% in both 2008 and 2022,
and $1,081 of yearly tax. On the same fixed data the planner gets 40.2%,
−15.0% / −13.4% and $1,081. It differs in two places:
- **The Roth buys T-bills (SGOV), not a bond fund.** The hand search bought
  IUSB there. The fund list puts AGG and IUSB in BND's near-copy group, and BND
  is sold at a loss, so the planner won't buy them. T-bills held up better than
  AGG in 2022 (+0.9% against −13.0%) but gained less in 2008 (+2.8% against
  +7.9%), so the 2008 limit leaves a little less room for stocks.
- **The 401(k) buys VBTLX right away.** VBTLX and BND are two share classes of
  the same Vanguard fund. The IRS may count them as the same holding, and then
  buying VBTLX within 30 days of selling BND at a loss would cancel the loss.
  The hand search kept the 401(k)'s money in the money-market fund for 31
  days. The planner can't tell share classes apart yet (phase H3), so the
  report says "Check VBTLX in 401(k) before buying it". Until H3, you can do
  what the hand search did: buy VMFXX in the 401(k) now and switch to VBTLX
  after 2027-01-05.

### How the plan is worked out

- **What it chooses:** the dollars of each holding in each account after
  trading, and how much of each taxable purchase to sell.
- **Rules:**
  - each account's total stays the same, since money can't move between
    accounts;
  - an account with a menu buys only from it. A 401(k), 403(b), 457 or TSP
    without a menu buys only the funds it already holds, and the report asks
    for the menu: most of these plans can't buy any ETF. It is recognised by
    its type or its name; an IRA type, or a name that also says IRA or
    rollover ("Rollover from old 401k"), is an IRA;
  - any other account buys, for each kind of holding (US stocks,
    developed-market stocks, emerging-market stocks, bonds, T-bills), the
    largest fund it holds in the same Morningstar category as the fund list's
    core choice (SPYM, IDEV, IEMG, AGG or SGOV), or else the core choice
    itself. A held fund of another category is kept or sold but not bought:
    an option-income fund such as JEPI ("Derivative Income") doesn't stand in
    for an S&P 500 fund ("Large Blend");
  - no account buys individual stocks;
  - international stocks stay within 5 points of their share of your stocks
    today, or of `target_international_share_of_stocks` if you set it,
    counted on your money.
    Every stock fund is assumed to return the same 7%, so without this rule
    the three past years would pick between US and international funds. The
    rule gives way only where meeting it would cost more than 25 cents per
    dollar moved (for example, tax on a very large gain);
  - a sale has to be worth at least $1,000 over the 10 years: the expected
    gain it adds, after the yearly tax, less the tax due now. Otherwise the
    holding stays as it is. This includes moving cash: in the tests, $2,500
    of cash moved into stocks would add $690 over 10 years, so it stays. A
    sale that a loss limit or the company cap needs is made anyway. In the
    solver this is one yes/no choice per holding that may be sold, which
    costs $1,000 in the goal. So between two plans the one with fewer sales
    wins unless the other is worth $1,000 more for each extra sale: in the
    tests, moving $39,128 of cash into AGG is worth $670 and is made, because
    keeping the cash would mean selling a $2,500 JEPI holding instead;
  - `holdings_to_keep` amounts stay;
  - each year's loss on your money stays within the limit for all accounts
    together, if you set one, using the same yearly numbers as the check; so
    does the loss on your retirement accounts and on your taxable accounts,
    each group on the value of its own accounts, within its own limit;
  - if set, no company above `plan_limit_per_company` and no more tax now than
    `--tax-budget`;
  - a holding sold at a loss is not bought in any account. "The same holding"
    means the same ticker, the same company, or a fund in the same near-copy
    group of the fund list.
- **What it aims for:** the most expected growth of your money over 10
  years, after the yearly tax on payouts in taxable accounts, minus the tax on
  sales, minus 0.1% of every dollar traded. Stocks are assumed to return 7%;
  cash and bond funds earn today's market yields (see "What cash and bond funds
  earn" above). The 0.1% covers spreads and stops
  trades for tiny gains.
- **Which purchases it sells:** the ones with the least tax per dollar. In the
  tests it sells a $5,000 loss first, then a $3,000 long-term gain (taxed at
  20%), then part of a $3,000 short-term gain (29%). It keeps a purchase with a
  $75,000 gain.
- **Losses:** a net loss reduces other income by at most $3,000 a year; the
  rest carries forward. The planner counts the whole loss, because what
  carries forward lowers later tax. The report shows the tax due now with the
  $3,000 rule applied.
- **Smallest trade:** a purchase is at least $1,000 before rounding down to
  whole shares. A sale is at least $1,000, or 1% of the account if that is
  less, unless it sells a whole holding or purchase. Cash already in an
  account is spent on the purchases and isn't listed as a trade.
- **Rounding:** ETFs and stocks trade in whole shares. When only part of a
  purchase with a gain is sold, the shares are rounded down, so rounding never
  pushes the tax over a budget. Mutual and money-market funds trade in
  dollars. Each account buys with what it sold, and any cash left over is
  shown.
- **Checks after rounding:** the planned holdings go through the check again,
  with the yearly numbers and with what-if's daily data, for the household (if
  it has a limit) and for each group of accounts with a limit of its own. If
  any is past its limit, the planner aims that limit lower by what was missed,
  plus 0.1 point, and solves again (at most 4 times). If aiming a limit lower
  can't be met, that limit is held at the last aim that could be met, and the
  others are still aimed lower.
- **When the limit can't be met** with these rules (for example, a taxable
  account alone with a tax cap), it gets as close as it can and the report
  says so.
- **Not traded:** holdings it doesn't recognise, holdings without data for all
  three years, and taxable holdings with no purchases listed, because the tax
  on selling them is unknown.

The solver is scipy's HiGHS (`scipy.optimize.milp`); one solve takes well
under a second.

## Tests

`tests/test_household.py` has 87 tests, `tests/test_planner.py` 109,
`tests/test_rates.py` 45 and `tests/test_simulate.py` 15. None uses the network. Yahoo data is replaced by
fixed data: the same returns, yields and fund weights that produced the plan's
example. The check's tests reproduce:
- the mix: 80.0/15.0/5.0 on the broker's numbers and 80.3/13.9/5.8 on your money;
- AAPL at 16.5% and MSFT at 9.5%;
- the losses: 2008 −32.2%, 2020 +29.8%, 2022 −20.4%, and −14.9% for the taxable account alone;
- the tax: $1,571, of which BND $600 and VUSXX $492;
- VUSXX at +0.62% after inflation.

They also cover:
- recognition of each holding type;
- a stand-in for every young holding;
- tax by kind of income, including option-income funds such as JEPI;
- validation of the input file;
- the names in the file: the template uses only the new names and lists every
  setting, a file with the earlier names reads exactly the same, one thing
  under both names is an error, percents such as `"15%"` are read and
  checked (100% only for a share, never for a loss limit or a rate), words such as `"none"` and `"same as today"` are read, a null
  `exempt_from_state_tax` is the same as leaving it out, and an import writes
  the new names into an older file;
- the CSV import (including skipped lines, the per-share cost option,
  columns whose name only starts like a known one, such as "Cost Basis
  Method", and a failed write) and the template;
- the tax on unrealised gains, with losses netted and capped;
- the wash-sale and short-term warnings;
- the company-size estimate;
- Yahoo's yield fields.

The planner's tests reproduce the example plan above: the six trades, tax due
now −$870, 40.2% in stocks, 2008 −15.0%, 2022 −13.4%, yearly tax $1,081, the
wash-sale calendar and the VBTLX flag, and the 401(k)'s contributions. They
also check:
- which purchases are sold first;
- the tax cap, including the side-by-side $0 and no-cap plans;
- the company cap (AAPL at 12% or less);
- taxable holdings with no purchases listed are not sold;
- the `plan` command;
- an option-income fund doesn't block the S&P 500 fund, and its sale gives
  the after-tax growth of both;
- international stocks stay within 5 points of the share you set (30% or
  50%), or of today's share if you don't set one: none bought when the
  household has none, and within 5 points of a held IDEV's share;
- a 401(k) without a menu buys only its own funds; an IRA without one still
  gets the core funds; 401(k), 403(b), 457 and TSP accounts are recognised by
  type or name;
- `plan` stops without a loss limit and `--limit` supplies one; the template
  states all three limits (none for all accounts together, 10% for each
  group);
- `plan` shows the plan at each limit and asks for yours: Enter keeps the
  file's limit, a wrong answer is asked again, `--limit` skips the question,
  and no answer plans nothing; 10, 10%, 12.5% and 0.1 are read as limits;
- a sale must be worth $1,000: $2,500 of cash stays, and without the rule it
  is spent; a sale worth less is made when keeping the holding would mean
  selling another one instead, and the report names it;
- what each sale is worth in the example, and a sale the loss limit needs;
- why cash goes into stocks, shown only when the plan moves cash into stocks;
- the table of other loss limits, including a limit between its rows;
- a stock sold for its 2008 fall, and `holdings_to_keep` holding it;
- a wash-sale flag only for a fund in the same category (none for SPYM after
  a JEPI loss);
- the smallest purchase is a flat amount;
- cash already in an account is spent, not listed as a trade;
- the taxable accounts' limit: by default the taxable account keeps the
  household's 15% on its own (all SPYM as one pool; SPYM and AGG with its
  own limit), "none" shows it without a limit, "same as all accounts"
  follows the household's limit, 5% holds it to 5%, and the
  report's group sections and tables; which accounts form the group, and
  the file's settings checked; a sale its limit needs; a limit that can't be
  aimed lower is held while the household's is still aimed lower; and `plan`'s
  second question (Enter follows the household's limit, "none", a wrong
  answer asked again, `--near-limit`, no answer plans nothing);
- the retirement accounts' limit, with none for all accounts together: each
  group within its own limit, and the household's loss what the two add up
  to; the IRA's trades the same at Brokerage limits of 2%, 5% and none, and
  Brokerage's the same at an IRA limit of 25%; the report's sections and
  tables; an account under no limit put all in stocks and named; no limit
  anywhere plans nothing; a retirement limit beside the household's, both
  holding; which accounts are retirement accounts; the settings checked, and
  an account under both limits named; the check showing losses without a
  verdict; and `plan`'s questions (no household question when the file says
  "none", Enter keeps the file's limits, answers, `--retirement-limit`, "none"
  answered to the first question, no answer plans nothing).
- which limits each table compares: "1% to 5% in steps of 1%", "0.5 3 0.5",
  a highest limit the steps miss, and the answers that can't be used (two
  numbers, the lowest above the highest, a step of 0, 0% or 100%, more than 20
  limits); the file's three settings and their defaults; the report's tables
  following them; and `plan`'s question before each table (Enter, a wrong
  answer asked again, `--near-table`, three numbers needed on the command line).
- what cash and bond funds earn at today's rates (`tests/test_rates.py`, on
  the Treasury's curves of 9 December 2026): each kind of fund and its fee, the
  years in a fund's name, "Government/Credit" names, corporate bonds' extra
  yield by years to maturity, inflation-protected funds below 5 years, the
  kinds that keep Yahoo's figure, your own `yearly_yield`, reading the Treasury's
  and FRED's files (a missing day, last year's file in early January, a failed
  download keeping the old copy, a site that doesn't answer or answers 403, 429
  or 503 tried once and then rested 10 minutes, a missing file not resting it),
  and both reports' "What cash and bond funds earn".
- the simulation of other limits over 10 years (`tests/test_simulate.py`, on
  a made-up table of 60 years): reading Damodaran's page (the yearly columns,
  not the value of $100 under the same names; a year that can't be read;
  under 50 years; no table), downloading it once a month with no personal
  data in the request, and an old copy kept when offline; the setting and
  its words; blocks of years 5 long on average, every year drawn equally often;
  yearly returns only from years with daily prices; cash at its yield or at
  past T-bill rates; a bond fund's mean return equal to its yield; a single company's own
  swings, its past lead removed, and one with under 5 years following the
  index; each stock return tried (a rate sets the median compound annual
  growth rate; the planner's 7% is the arithmetic mean); the mean of the
  paths beside the median; every table run with your plan as the
  yardstick and the same numbers each run; each group's drawdowns in the value
  of its own accounts; the report's section and its place; and no section without the
  table, with `"none"` or `--no-simulation`, but a note when the download
  failed.

```bash
uv run pytest -q      # 262 passed
```

## Known limits

- **Taxes are ballpark:** no brackets, state rules or alternative minimum tax.
  Some states tax Treasury funds that hold less than 50% Treasuries.
- **Wash sales:** the check matches the same ticker or the same company; the
  planner also matches funds in one near-copy group of the fund list. Share
  classes of one fund (BND and VBTLX), and funds on the same index that the
  fund list doesn't group, are phase H3. Until then the plan report flags any
  fund in the same Morningstar category bought while a loss is taken.
- **The simulation's paths have larger drawdowns than real decades did:** the
  90th percentile of the S&P 500's own maximum drawdown within 10 years is 49%
  on the paths, against 37% for the actual 10-year periods since 1928, because
  a path can join bad years from different decades. The simulation also treats every
  stock holding as the S&P 500 (single companies add their own past swings),
  and today's stock prices don't change its future returns.
- **Every stock fund is assumed to return the same:** the planner can't tell
  a better stock fund from a worse one. The US/international split stays
  near today's unless you set it; it is not a forecast.
- **Between two taxable accounts** the planner may put most of one fund in
  one account and most of another fund in the other. For tax this makes no
  difference; buy them in whichever account you like.
- **Planner returns are ballpark:** at 9% a year for stocks the example plan
  sells AAPL for $17,000 of tax; at 5% or 7% it doesn't. The report shows both
  so you can see how much the answer depends on this.
- **The taxable accounts' limit covers whole accounts:** if you may need
  $20,000 of a $100,000 taxable account, the whole account gets the limit.
  List the accounts with `taxable_accounts_limit_applies_to`, or set the
  limit to what the whole account may lose.
- **One date:** the planner plans today's trades only. It doesn't spread gains
  over several tax years.
- **Three past years:** the loss check says nothing about a different kind of
  crash.
- **Stand-ins can understate losses:** a sector fund falls less than a single
  stock.
- **Overlap is partly estimated:** it uses Yahoo's top-10 lists. When a fund's
  list shows only one of Alphabet's two share classes, the other class is
  missed.
- **Yields:** stocks use the coming year's dividend over the price. Cash and
  bond funds use today's market yields where Treasury yields describe them, and
  hold them for the whole 10 years: if rates fall, cash earns less. Other funds
  use Yahoo's figure. If Yahoo has none, the yield is a ballpark: 1.2% for US
  stocks, 4.2% for bonds, 0.5% for uninvested cash.
- **Not tax advice.**
