# `whatif/`: risk checks from daily prices

What-if is the part of this repo that checks a set of holdings against actual
daily prices. The household tool uses it in two places:

- `check` runs it on all your accounts together, then on the taxable accounts
  and on the retirement accounts ("Checks with daily prices (what-if)").
- `plan` runs it on each account after the trades ("Stress tests and Monte
  Carlo risk profile of each account"), and uses its past bad years to check
  the plan against your loss limits.

What-if came from an earlier portfolio tool. It works with one list of
tickers and weights, not with accounts. **It can't read a household file.**
`household/check.py` turns the accounts into that list (`whatif_inputs`) and
calls `whatif.evaluate` itself:

- Each holding's weight is its share of "your money" in the accounts checked.
  A traditional account counts at 71% (after the withdrawal tax).
- Uninvested cash counts as SHV, a fund of Treasury bills.
- A holding without a public ticker counts as the similar public fund named
  for it in the household file.
- A holding whose prices don't reach back to 2008 is replaced by a stand-in
  with a longer history, such as SPY for a young US stock ETF or SHV for a
  money-market fund.
  This applies only to the past bad years and the Monte Carlo simulation. The
  correlations use the real tickers.

There are no LLM calls and no API cost. Prices come from Yahoo.

## The Monte Carlo simulation

The simulation estimates where a set of holdings might be after 1, 5 and 10
years. It doesn't assume a return or a volatility. It builds each possible
future out of pieces of the actual past: a block bootstrap of actual daily
returns. The code is in `risk.py` (`run_risk_profile`).

### Step by step

1. **Weights.** It starts from each holding's weight, for example SPY 60% and
   AGG 40%. A ticker in `RISK_PROXY_MAP` is replaced by its long-history
   stand-in, for example IDEV by EFA and SGOV by SHV.
2. **Daily prices.** It downloads each ticker's daily closes from Yahoo since
   1 January 2006. The closes are adjusted, so dividends count as reinvested.
   It keeps only the days on which every ticker has a price. So the sample
   starts when the youngest ticker starts, and the report says so if that
   leaves out 2008. A ticker with no prices at all is left out, and the
   other weights are scaled up to add to 100%.
3. **One daily return for the whole set.** For each day, the return of the
   set is the weighted sum of the holdings' returns that day:
   0.6 × SPY's return + 0.4 × AGG's return. The weights stay the same every
   day. That is the same as selling a little of what rose and buying a little
   of what fell each day. For the 60/40 example, January 2006 to December
   2026 gives about 5,270 daily returns: 20.9 years.
4. **One simulated path.** A 1-year path needs 252 trading days, a 5-year
   path 1,260 and a 10-year path 2,520. The path is made of blocks of 126
   trading days, about 6 months:
   - pick a day at random from the sample, every day equally likely (the
     last 126 days can't start a block);
   - take that day and the next 125 days, in their actual order;
   - repeat until the path is long enough: 2 blocks for 1 year, 10 for 5
     years, 20 for 10 years;
   - join the blocks end to end, and cut the path at the exact number of days.

   The path's total return is (1 + r₁) × (1 + r₂) × … × (1 + r_T) − 1, where
   r₁ … r_T are its daily returns.
5. **20,000 paths.** It repeats step 4 20,000 times for each horizon. The
   random numbers start from a fixed seed (7), so the same prices give the
   same results every time.
6. **Statistics.** From the 20,000 total returns, for each horizon:
   - the median and the mean;
   - the probability of ending with less than you started (the share of
     paths below 0%);
   - the 5th percentile: 1 path in 20 ends lower;
   - the 1st percentile: 1 path in 100 ends lower.

   It also gives the sample's own growth a year (CAGR) and its annualized
   volatility (the standard deviation of daily returns × √252).

### The horizons

The horizons depend on `horizon_years` (5 in the household tool, the setting
`horizon_years_for_whatif_checks`). The table shows 1 year, about a third of
the horizon, the horizon itself and twice the horizon. Repeated numbers
appear once. With 5, that is 1, 5 and 10 years. With 10 (or none), it is 1,
3, 5 and 10 years.

### Why blocks of 6 months

If each day were picked on its own, a path would mix calm days and bad days
at random. Large falls would then almost never come in a row, and the
simulation would show less risk than the past had. Keeping 126 days in their
actual order keeps runs of bad days together, such as September to November
2008 or March 2020. It also keeps the calm and the volatile stretches as they
were. All holdings take the same days, so how closely they moved together is
kept too.

### Worked example: 60% SPY, 40% AGG

Sample from 4 January 2006 to 18 December 2026: CAGR 8.1%, annualized
volatility 11.7%. The run on 19 December 2026 gave:

| After | Median | Probability of ending with less than you started | 5th percentile | 1st percentile |
|---|---:|---:|---:|---:|
| 1 year | +10% | 15% | −11% | −22% |
| 5 years | +52% | 4% | +2% | −17% |
| 10 years | +127% | 1% | +30% | +0% |

Each number is the total change over that time, not a yearly rate.

### What the simulation leaves out

- **Days that never happened.** A path can only contain days from the
  sample, about 21 years with one crash like 2008 and one like 2020. A worse
  crash than those can't appear, so the 1st percentile is a rough figure.
- **Where the blocks join.** The day after a block's last day is a random
  day, so the order across blocks is lost. A fall longer than 6 months, such
  as October 2007 to March 2009, never appears whole: a path gets a fall that
  long only when bad blocks happen to land next to each other.
- **The end of the sample.** The last 126 days can't start a block, so the
  most recent months appear in fewer paths than older months, and the very
  last day appears in none.
- **Taxes, trading costs and withdrawals.** The weights are rebalanced every
  day at no cost.
- **Stand-ins.** A stand-in has the asset class's history, not the fund's own
  (SPY standing in for a fund that sells options leaves out what the options
  do).

## The other checks

`whatif.evaluate` also runs these. The household reports show the first two.

- **Past bad years** (`loss_floor.py`). For 2008, 2020 and 2022: the return
  of the set over the calendar year, with the weights kept the same every
  day, and the largest fall within the year from the highest point so far. A
  year in which price data covers less than 90% of the set isn't checked
  against the loss limit.
- **How closely holdings move together** (`correlation.py`). The correlation
  of each pair's daily returns over the last 5 years (at least 120 days of
  overlap). Pairs at 0.50 or more (or −0.50 or less) are listed. Pairs at
  0.85 or more are marked as nearly the same.
- **Whole shares** (`pricing.py`), **the last 5 years' return, volatility
  and maximum drawdown** (`compute_backtest`) and **concentration** (the
  effective number of holdings, and a note on single stocks). The household
  reports don't show these.

## Running it on its own

`whatif/whatif.py` still runs from the command line, on tickers and weights
only:

```bash
uv run python whatif/whatif.py --portfolio "SPY=0.6,AGG=0.4" -o sixty_forty
uv run python whatif/whatif.py --portfolio-file weights.json
```

`weights.json` is either a map of tickers to weights, such as
`{"SPY": 0.6, "AGG": 0.4}`, or that map as `"allocations"` together with
`"max_loss"`, `"horizon_years"` and `"capital"`. The defaults are a 5% loss
limit, 5 years and $100,000. A household file gives an error: `weight for
'_comment' must be a number`.

On its own, what-if also chooses stand-ins for holdings of 10% or more whose
prices don't reach back to 2008 (`proxy_resolver.py`): your choice with
`--proxy A=B`, else Yahoo's fund category (a money-market fund becomes SHV),
else the long-history fund whose daily returns match best (correlation 0.80
or more). `--no-auto-proxy` turns this off. The household tool chooses its
own stand-ins and doesn't use this step.

It writes `whatif_<label>.md` (the report) and `whatif_<label>.json` (the
same numbers in the earlier portfolio tool's format) to `--out-dir`.

## Files

| File | What it does |
|---|---|
| `whatif/whatif.py` | `evaluate` (all the checks for one set of weights) and the command line |
| `whatif/proxy_resolver.py` | stand-ins when what-if runs on its own |
| `risk.py` | the Monte Carlo simulation |
| `loss_floor.py` | the past bad years with daily prices |
| `correlation.py` | how closely holdings move together |
| `pricing.py` | whole shares at today's prices |
| `report.py`, `tools.py` | text and helpers what-if uses |
