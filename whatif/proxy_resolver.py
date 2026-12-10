"""
proxy_resolver.py — long-history stand-ins for LARGE sleeves lacking data.

Motivation (the case that exposed the gap): a real book held VUSXX at 29% —
a money-market MUTUAL FUND whose Yahoo daily series only starts in 2023.  The
curated ``RISK_PROXY_MAP`` never fires (it maps cash *ETFs*, not money-market
funds), so every stress year fell below the 90% coverage gate and the
loss-cap verdict came back inconclusive, while the Monte-Carlo window shrank
to 2.3 years.

WHAT THIS DOES: for each sleeve with weight ≥ ``LARGE_SLEEVE_THRESHOLD`` whose
first data point is too late to cover the oldest stress year (2008), attempt
to pick a stand-in from a CLOSED, curated candidate shelf (the right-hand side
of ``RISK_PROXY_MAP`` plus SPY) — never from the open market:

  tier "manual"      — ``--proxy A=B`` from the CLI (always wins, any weight;
                       the user's explicit modeling instruction).
  (implicit tier)    — tickers already in ``RISK_PROXY_MAP`` are the eval
                       core's job and are skipped here.
  tier "category"    — classification: yfinance ``quoteType`` / ``category``
                       looked up in a curated table.  This is the ONLY tier
                       that can catch a constant-NAV money market: zero return
                       variance makes correlation against it undefined.
  tier "correlation" — measurement: correlate the sleeve's LIVE daily returns
                       (the data it DOES have) against each candidate on
                       ≥ ``MIN_OVERLAP_DAYS`` overlapping days; accept the best
                       match only at ρ ≥ ``CORR_FLOOR`` (positive only — an
                       inverse fund must never match) with a sane vol ratio.
  otherwise          — UNRESOLVED: the sleeve stays unmodeled and the note
                       says exactly why.  An honest refusal beats a
                       confidently wrong proxy: DBMF's best candidate (DBC,
                       ρ≈0.30) lost ~36% in 2008 while actual managed futures
                       were UP double digits — wrong sign in exactly the year
                       the stress test exists to examine.

MODELING-ONLY: the substitution feeds ONLY the history-spanning checks
(``loss_floor``, ``risk`` Monte-Carlo).  Pricing, correlation, the trailing
backtest, concentration, and the output book all keep the REAL tickers — this
never changes what the user holds (that is what ``--substitute`` is for).
Every action AND every refusal is disclosed: a human note per sleeve, plus a
``{original, proxy, source, basis}`` record merged into the affected blocks'
existing ``proxy_substitutions`` arrays (no new schema).

Self-contained and FAIL-SOFT like the rest of the eval core: any failure
(yfinance missing, offline, bad data) returns a report with ``error`` set and
the book unmodified.  No LLM, no API key.  Deterministic given the data:
sorted iteration, strict-improvement tie-breaks, no randomness.
"""

from __future__ import annotations

from typing import Any, Mapping

# ---------------------------------------------------------------------------
# Configuration (documented assumptions)
# ---------------------------------------------------------------------------
LARGE_SLEEVE_THRESHOLD = 0.10   # ≥ 10% — "over 10%" per the requirement; ≥ so
                                # a sleeve at exactly 10% is still attempted
PROXY_NEED_START = "2008-01-01"  # first data must be ≤ this to cover the
                                 # oldest stress year (2008, the GFC)
PROBE_START = "2000-01-01"      # how far back the probe download reaches
MIN_OVERLAP_DAYS = 126          # ~6 months of common history to measure ρ
CORR_FLOOR = 0.80               # tier-"correlation" acceptance floor (ρ, not |ρ|)
CATEGORY_SANITY_RHO = 0.50      # tier-"category" sanity floor, when computable
VOL_RATIO_BOUNDS = (0.5, 2.0)   # candidate vol within 0.5×–2× of the sleeve's

# Classification table: yfinance metadata → a long-history representative.
# Curated deliberately SMALL — only rows where the asset-class match is
# unambiguous; every value is on the candidate shelf below.  Categories with
# no honest long-history stand-in (e.g. "Systematic Trend" managed futures —
# the oldest funds date to ~2010 and the asset class's 2008 record exists only
# in non-tradeable indexes) are deliberately ABSENT: unresolved-with-a-note is
# the correct output for those.
QUOTETYPE_PROXY = {
    "MONEYMARKET": "SHV",           # constant-NAV cash → short T-bills
}
CATEGORY_PROXY = {
    "Money Market": "SHV",
    "Ultrashort Bond": "SHV",
    "Inflation-Protected Bond": "TIP",
    "Intermediate Core Bond": "AGG",
    "Intermediate Core-Plus Bond": "AGG",
    "Corporate Bond": "LQD",
    "High Yield Bond": "HYG",
    "Intermediate Government": "IEF",
    "Long Government": "TLT",
    "Muni National Interm": "VWITX",
    "Muni National Long": "VWITX",
    "Foreign Large Blend": "EFA",
    "Foreign Large Value": "EFA",
    "Foreign Large Growth": "EFA",
    "Europe Stock": "EFA",
    "Diversified Emerging Mkts": "EEM",
    "Commodities Broad Basket": "DBC",
    "Real Estate": "VNQ",
    "Large Blend": "SPY",
}


def candidate_universe() -> list[str]:
    """The closed shelf: RISK_PROXY_MAP's long-history values + SPY, sorted."""
    try:
        from risk import RISK_PROXY_MAP
        cands = set(RISK_PROXY_MAP.values())
    except Exception:                    # pragma: no cover - risk should import
        cands = set()
    cands.add("SPY")
    return sorted(cands)


def _blank_report(enabled: bool) -> dict[str, Any]:
    return {
        "enabled": enabled,
        "threshold": LARGE_SLEEVE_THRESHOLD,
        "need_start": PROXY_NEED_START,
        "resolutions": [],      # [{original, weight, first_data, proxy, tier, basis, source}]
        "unresolved": [],       # [{original, weight, first_data, reason}]
        "model_allocations": None,   # dict when any substitution applied, else None
        "notes": [],
        "error": None,
    }


# ---------------------------------------------------------------------------
# IO layer — one batched probe download + per-trigger metadata lookups
# ---------------------------------------------------------------------------
def _probe(tickers: list[str]):
    """
    One batched download from ``PROBE_START``.  Returns ``(first_dates, rets)``:
    per-ticker first data date (ISO string or None) and a daily-returns
    DataFrame (NaNs kept, so overlaps are computed pairwise).  Raises on
    download failure — the caller's try/except turns that into ``error``.
    """
    import logging

    import pandas as pd
    import yfinance as yf
    logging.getLogger("yfinance").setLevel(logging.CRITICAL)

    px = yf.download(tickers, start=PROBE_START, end=None,
                     auto_adjust=True, progress=False)["Close"]
    if isinstance(px, pd.Series):
        px = px.to_frame(name=tickers[0])

    first_dates: dict[str, str | None] = {}
    for t in tickers:
        if t in px.columns and px[t].notna().any():
            first_dates[t] = str(px[t].first_valid_index().date())
        else:
            first_dates[t] = None
    return first_dates, px.pct_change()


def _metadata(ticker: str) -> dict[str, str | None]:
    """quoteType + category for one ticker; fail-soft to Nones."""
    try:
        import yfinance as yf
        info = yf.Ticker(ticker).info or {}
        qt = info.get("quoteType")
        return {"quoteType": str(qt).upper() if qt else None,
                "category": info.get("category") or None}
    except Exception:
        return {"quoteType": None, "category": None}


# ---------------------------------------------------------------------------
# Pure core — all decisions happen here (offline-testable)
# ---------------------------------------------------------------------------
def _covers_need(first_dates: Mapping[str, str | None], ticker: str) -> bool:
    fd = first_dates.get(ticker)
    return fd is not None and fd <= PROXY_NEED_START


def _overlap_stats(rets, a: str, b: str) -> dict[str, float] | None:
    """ρ and vol ratio of ``b`` vs ``a`` on their common days; None if not
    computable (thin overlap or a zero-variance leg, e.g. a $1.00 NAV fund)."""
    if rets is None or a not in rets.columns or b not in rets.columns:
        return None
    pair = rets[[a, b]].dropna()
    if len(pair) < MIN_OVERLAP_DAYS:
        return None
    sa, sb = float(pair[a].std()), float(pair[b].std())
    if sa <= 0.0 or sb <= 0.0:
        return None
    return {"rho": float(pair[a].corr(pair[b])), "vol_ratio": sb / sa,
            "overlap_days": len(pair)}


def _match_by_category(ticker: str, meta: Mapping[str, str | None],
                       first_dates: Mapping, rets) -> tuple[str, str] | None:
    """Tier "category": metadata → table row, sanity-checked where computable.
    Returns ``(proxy, basis)`` or None."""
    qt, cat = meta.get("quoteType"), meta.get("category")
    proxy, basis = None, None
    if qt and qt in QUOTETYPE_PROXY:
        proxy, basis = QUOTETYPE_PROXY[qt], f"quoteType={qt}"
    elif cat and cat in CATEGORY_PROXY:
        proxy, basis = CATEGORY_PROXY[cat], f"category={cat!r}"
    if proxy is None or not _covers_need(first_dates, proxy):
        return None
    # Sanity-check the classification against realized behaviour when the
    # sleeve has usable variance and overlap; a money market / thin history
    # is accepted on metadata alone (ρ is undefined there by construction).
    stats = _overlap_stats(rets, ticker, proxy)
    if stats is not None and stats["rho"] < CATEGORY_SANITY_RHO:
        return None
    if stats is not None:
        basis += f"; sanity ρ={stats['rho']:.2f} over {stats['overlap_days']}d"
    return proxy, basis


def _match_by_correlation(ticker: str, candidates: list[str],
                          first_dates: Mapping, rets) -> tuple:
    """Tier "correlation": best candidate on the sleeve's live overlap.
    Returns ``(proxy, basis, best_seen)`` — proxy None when nothing clears the
    floor; ``best_seen`` fuels the refusal note."""
    lo, hi = VOL_RATIO_BOUNDS
    best, best_seen = None, None
    for c in candidates:
        if c == ticker or not _covers_need(first_dates, c):
            continue
        stats = _overlap_stats(rets, ticker, c)
        if stats is None:
            continue
        if best_seen is None or stats["rho"] > best_seen[1]:
            best_seen = (c, stats["rho"])
        if stats["rho"] >= CORR_FLOOR and lo <= stats["vol_ratio"] <= hi:
            if best is None or stats["rho"] > best[1]["rho"]:
                best = (c, stats)
    if best is None:
        return None, None, best_seen
    c, stats = best
    return c, (f"ρ={stats['rho']:.2f} over {stats['overlap_days']}d, "
               f"vol ratio {stats['vol_ratio']:.2f}"), best_seen


def _resolve_from_data(
    alloc: Mapping[str, float],
    manual: Mapping[str, str],
    enabled: bool,
    proxy_map_keys: frozenset[str],
    candidates: list[str],
    first_dates: Mapping[str, str | None],
    rets,
    metadata: Mapping[str, Mapping[str, str | None]],
) -> dict[str, Any]:
    """Pure decision core: applies the tiers and builds the report."""
    report = _blank_report(enabled)
    model = {t: float(w) for t, w in alloc.items()}

    def _resolved(t: str, proxy: str, tier: str, basis: str) -> None:
        w = model.pop(t)
        model[proxy] = round(model.get(proxy, 0.0) + w, 6)
        fd = first_dates.get(t)
        report["resolutions"].append({
            "original": t, "proxy": proxy, "weight": round(w, 6),
            "first_data": fd, "tier": tier, "basis": basis,
            "source": "manual" if tier == "manual" else "whatif-auto",
        })
        history = f"has no data before {fd}" if fd else "has no price history"
        report["notes"].append(
            f"{t} ({w:.0%} sleeve) {history} — modeled as {proxy} in the "
            f"stress / Monte-Carlo checks ({tier}: {basis}); the delivered "
            f"book still holds {t}"
        )

    # --- tier "manual": the user's explicit modeling instruction ------------
    for t in sorted(manual):
        proxy = manual[t]
        if t not in model:
            report["notes"].append(f"--proxy {t}={proxy} ignored: {t} is not in the book")
            continue
        basis = "user-specified"
        if not _covers_need(first_dates, proxy):
            basis += (f" (CAUTION: {proxy} itself has no data before "
                      f"{PROXY_NEED_START}, so coverage may stay thin)")
        _resolved(t, proxy, "manual", basis)

    # --- automatic tiers ----------------------------------------------------
    if enabled:
        triggered = sorted(
            t for t, w in model.items()
            if w >= LARGE_SLEEVE_THRESHOLD
            and t not in proxy_map_keys           # the eval core's job already
            and not _covers_need(first_dates, t)  # can't reach the 2008 window
        )
        for t in triggered:
            w, fd = model[t], first_dates.get(t)
            hit = _match_by_category(t, metadata.get(t) or {}, first_dates, rets)
            if hit:
                _resolved(t, hit[0], "category", hit[1])
                continue
            proxy, basis, best_seen = _match_by_correlation(
                t, candidates, first_dates, rets)
            if proxy:
                _resolved(t, proxy, "correlation", basis)
                continue
            reason = (f"best candidate {best_seen[0]} ρ={best_seen[1]:.2f}, "
                      f"below the {CORR_FLOOR:.2f} floor" if best_seen
                      else "no candidate with enough overlapping history")
            report["unresolved"].append({
                "original": t, "weight": round(w, 6), "first_data": fd,
                "reason": reason,
            })
            history = f"has no data before {fd}" if fd else "has no price history"
            report["notes"].append(
                f"{t} ({w:.0%} sleeve) {history} and no validated long-history "
                f"stand-in was found ({reason}); it stays unmodeled in windows "
                f"before its own history"
            )

    if report["resolutions"]:
        report["model_allocations"] = model
    return report


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------
def resolve_proxies(
    allocations: Mapping[str, float],
    *,
    manual: Mapping[str, str] | None = None,
    enabled: bool = True,
) -> dict[str, Any]:
    """
    Detect large sleeves that can't cover the stress windows and pick
    long-history stand-ins for the loss-floor / Monte-Carlo checks.

    Returns a report dict (see ``_blank_report``); ``model_allocations`` is a
    modeling-only book with the substitutions applied, or None when nothing
    changed.  Never raises — any failure sets ``error`` and leaves the book
    unmodified.
    """
    manual = {str(a).upper(): str(b).upper() for a, b in (manual or {}).items()}
    alloc = {t: float(w) for t, w in allocations.items() if float(w) > 0}

    try:
        from risk import RISK_PROXY_MAP
        map_keys = frozenset(RISK_PROXY_MAP.keys())
    except Exception:                    # pragma: no cover - risk should import
        map_keys = frozenset()

    # Fast path: nothing could possibly trigger → no network at all.
    potential = [t for t, w in alloc.items()
                 if w >= LARGE_SLEEVE_THRESHOLD and t not in map_keys]
    if not manual and (not enabled or not potential):
        return _blank_report(enabled)

    report = _blank_report(enabled)
    try:
        candidates = candidate_universe()
        probe_tickers = sorted(set(alloc) | set(candidates) | set(manual.values()))
        first_dates, rets = _probe(probe_tickers)
        metadata = {
            t: _metadata(t) for t in sorted(alloc)
            if enabled and t not in map_keys
            and alloc[t] >= LARGE_SLEEVE_THRESHOLD
            and not _covers_need(first_dates, t)
            and t not in manual
        }
        return _resolve_from_data(alloc, manual, enabled, map_keys,
                                  candidates, first_dates, rets, metadata)
    except Exception as exc:             # fail-soft: never break the analysis
        report["error"] = f"{type(exc).__name__}: {exc}"
        report["notes"].append(
            f"auto-proxy resolution skipped ({report['error']}); large sleeves "
            f"without history stay unmodeled"
        )
        return report
