"""
Fund-universe pipeline: turn every US-listed ETF into a short list of
distinct, investable exposures.

Deterministic and point-in-time.  ``build.build_universe(as_of=...)`` uses
only prices and volumes up to ``as_of``, so the same code produces the list a
walk-forward test would have had at each past decision date.

Stages (see README.md for the reasoning and the evidence):

  1. catalogue   every US ETF from Yahoo's screener          (sources.py)
  2. eligibility leverage / inverse / ETN / category rules,
                 size, cost, liquidity and history floors      (rules.py)
  3. near-copies complete-linkage clusters of funds that move
                 together at the same volatility; one cheap,
                 liquid representative per cluster             (stats.py)
  4. spanning    keep a representative only if the funds
                 already kept (plus cash) can't reproduce it   (stats.py)

No LLM is involved anywhere in this package.
"""
