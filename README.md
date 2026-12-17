# Household planner

Checks all of a household's accounts as one portfolio (taxable, traditional
IRA and 401(k), Roth, HSA) and suggests trades that keep it within the loss
limits you set, after tax.

- **`check`** measures what you hold: losses in 2008, 2020 and 2022 (calendar
  years, and what-if's daily-data check on all accounts, the taxable accounts
  and the retirement accounts), companies counted through the funds that hold
  them, the yearly tax on dividends and interest, and each holding's return
  after tax and inflation, beside its own growth over the last 10 years.
- **`plan`** suggests trades across the accounts. A linear program (scipy)
  raises the expected growth after tax while keeping each group of accounts
  within its own loss limit: one for the retirement accounts and one for the
  taxable accounts, or one for all accounts together, or both. It counts the
  tax on every sale and shows each trade in dollars.
- **What cash and bond funds earn.** For a cash or bond fund, the planner
  estimates the yearly return from today's interest rates, not from what the
  fund paid out over the past 12 months. The estimate is the Treasury yield
  for the typical length of the fund's bonds (from the US Treasury), plus the
  extra that corporate bonds pay over Treasuries for the fund's share of them
  (from FRED, the St. Louis Fed's data site), minus the fund's yearly fee.
  Example, 9 Dec 2026:
  AGG = 4.88% (8.5-year Treasury) + 25% × 1.15% − 0.03% = 5.14%, while its
  payouts over the past 12 months came to 4.14%.

There are no LLM calls and no API cost. Requests to Yahoo contain only ticker
symbols.

The full guide is [household/README.md](household/README.md). The design is
[review/HOUSEHOLD_PLAN.md](review/HOUSEHOLD_PLAN.md).

## Run it

Needs [uv](https://docs.astral.sh/uv/); it installs Python 3.13 and the four
packages (numpy, pandas, scipy, yfinance).

```bash
uv sync
uv run python -m household template household/private/household.json   # a file to fill in
uv run python -m household check household/private/household.json
uv run python -m household plan household/private/household.json
uv run pytest                                                           # 227 tests, no network
```

`household/private/` is git-ignored, so your file and reports stay out of git.
You can also keep the file anywhere else and pass its path.

## Where this came from

Copied on 2026-12-10 from
[pastrop/portfolio-agent](https://github.com/pastrop/portfolio-agent) at
commit a08f249, where it was built. That repository keeps the full history.

Besides `household/`, this repository holds the parts of portfolio-agent that
the household tool uses, unchanged:

| Path | Used for |
|---|---|
| `whatif/whatif.py` | what-if's daily-data loss check, simulation and correlations |
| `whatif/proxy_resolver.py` | stand-in funds for funds too young to have 2008 prices |
| `risk.py`, `correlation.py`, `loss_floor.py`, `pricing.py`, `report.py`, `tools.py` | what what-if itself uses |
| `universe/categories.py` | fund category rules |
| `universe/output/universe_2026-11-27.json` | the fund list: the planner's core funds and the groups of near-identical funds |

The fund list was built by portfolio-agent's fund-list pipeline
(`universe/build.py` there). To use a newer list, copy a newer
`universe_*.json` into `universe/output/`; the newest file is used.

## License

MIT; see [LICENSE](LICENSE).
