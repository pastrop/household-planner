"""
Category policy: which Morningstar categories are candidate exposures.

This is the one hand-written judgement in the pipeline, and it is made per
category (~120 of them), not per ticker.  Every fund in a category inherits
the decision, so new funds slot in without code changes.  The statistics
downstream decide which of the allowed funds are actually distinct.

Tiers
  core       asset-class building blocks.  Only the largest near-copy
             cluster of each asset class is a core candidate.
  extended   style and size tilts, other bond sectors, alternatives,
             currencies.  One flagship per category (the most typical one).
  granular   single sectors, countries/regions, single commodities and
             global-equity mixes, plus every other distinct cluster
  muni       tax-exempt bonds: only for taxable accounts (spec opt-in)
  crypto     digital assets (spec opt-in)
  exclude    never a candidate; the note says why

Categories not listed here are "unclassified" and excluded.  The build
report lists them by size so a person (or later an LLM pass over the fund
descriptions) can classify them.
"""

from __future__ import annotations

import re

CORE, EXTENDED, GRANULAR, MUNI, CRYPTO, EXCLUDE = (
    "core", "extended", "granular", "muni", "crypto", "exclude")

# category -> (tier, asset_class or exclusion note)
POLICY: dict[str, tuple[str, str]] = {
    # --- US equity -------------------------------------------------------
    "Large Blend": (CORE, "us_equity"),
    "Large Value": (EXTENDED, "us_equity_style"),
    "Large Growth": (EXTENDED, "us_equity_style"),
    "Mid-Cap Blend": (EXTENDED, "us_equity_size"),
    "Mid-Cap Value": (EXTENDED, "us_equity_size"),
    "Mid-Cap Growth": (EXTENDED, "us_equity_size"),
    "Small Blend": (EXTENDED, "us_equity_size"),
    "Small Value": (EXTENDED, "us_equity_size"),
    "Small Growth": (EXTENDED, "us_equity_size"),
    # --- international equity --------------------------------------------
    "Foreign Large Blend": (CORE, "intl_equity"),
    "Diversified Emerging Mkts": (CORE, "em_equity"),
    "Foreign Large Value": (EXTENDED, "intl_equity_style"),
    "Foreign Large Growth": (EXTENDED, "intl_equity_style"),
    "Foreign Small/Mid Blend": (EXTENDED, "intl_equity_size"),
    "Foreign Small/Mid Value": (EXTENDED, "intl_equity_size"),
    "Foreign Small/Mid Growth": (EXTENDED, "intl_equity_size"),
    "World Large-Stock Blend": (GRANULAR, "global_equity"),
    "World Large-Stock Value": (GRANULAR, "global_equity"),
    "World Large-Stock Growth": (GRANULAR, "global_equity"),
    "World Small/Mid Stock": (GRANULAR, "global_equity"),
    "World Stock": (GRANULAR, "global_equity"),
    "Global Large-Stock Blend": (GRANULAR, "global_equity"),     # 2024+ names
    "Global Large-Stock Value": (GRANULAR, "global_equity"),
    "Global Large-Stock Growth": (GRANULAR, "global_equity"),
    "Global Small/Mid Stock": (GRANULAR, "global_equity"),
    "Europe Stock": (GRANULAR, "region_equity"),
    "Japan Stock": (GRANULAR, "region_equity"),
    "China Region": (GRANULAR, "region_equity"),
    "India Equity": (GRANULAR, "region_equity"),
    "Latin America Stock": (GRANULAR, "region_equity"),
    "Pacific/Asia ex-Japan Stk": (GRANULAR, "region_equity"),
    "Diversified Pacific/Asia": (GRANULAR, "region_equity"),
    "Miscellaneous Region": (GRANULAR, "region_equity"),
    "Focused Region": (GRANULAR, "region_equity"),               # single countries
    "Greater China Region": (GRANULAR, "region_equity"),
    # --- sectors -----------------------------------------------------------
    "Communications": (GRANULAR, "sector_equity"),
    "Consumer Cyclical": (GRANULAR, "sector_equity"),
    "Consumer Defensive": (GRANULAR, "sector_equity"),
    "Equity Energy": (GRANULAR, "sector_equity"),
    "Energy Limited Partnership": (GRANULAR, "sector_equity"),
    "Equity Precious Metals": (GRANULAR, "sector_equity"),
    "Financial": (GRANULAR, "sector_equity"),
    "Health": (GRANULAR, "sector_equity"),
    "Industrials": (GRANULAR, "sector_equity"),
    "Infrastructure": (GRANULAR, "sector_equity"),
    "Natural Resources": (GRANULAR, "sector_equity"),
    "Technology": (GRANULAR, "sector_equity"),
    "Utilities": (GRANULAR, "sector_equity"),
    "Miscellaneous Sector": (GRANULAR, "sector_equity"),
    "Real Estate": (CORE, "real_estate"),
    "Global Real Estate": (EXTENDED, "global_real_estate"),
    # --- taxable bonds -----------------------------------------------------
    "Ultrashort Bond": (CORE, "cash"),
    "Money Market-Taxable": (CORE, "cash"),
    "Short Government": (CORE, "us_treasury_short"),
    "Intermediate Government": (CORE, "us_treasury_intermediate"),
    "Long Government": (CORE, "us_treasury_long"),
    "Intermediate Core Bond": (CORE, "us_bond_core"),
    "Intermediate Core-Plus Bond": (CORE, "us_bond_core"),
    "Intermediate-Term Bond": (CORE, "us_bond_core"),
    "Inflation-Protected Bond": (CORE, "tips"),
    "Short-Term Inflation-Protected Bond": (EXTENDED, "tips_short"),
    "Corporate Bond": (CORE, "ig_credit"),
    "High Yield Bond": (CORE, "hy_credit"),
    "Short-Term Bond": (EXTENDED, "us_bond_other"),
    "Long-Term Bond": (EXTENDED, "us_bond_other"),
    "Securitized Bond - Diversified": (EXTENDED, "us_bond_other"),
    "Securitized Bond - Focused": (EXTENDED, "us_bond_other"),
    "Multisector Bond": (EXTENDED, "us_bond_other"),
    "Nontraditional Bond": (EXTENDED, "us_bond_other"),
    "Bank Loan": (EXTENDED, "us_bond_other"),
    "Government Mortgage-Backed Bond": (EXTENDED, "us_bond_other"),
    "Preferred Stock": (EXTENDED, "hybrid"),
    "Convertibles": (EXTENDED, "hybrid"),
    "Emerging Markets Bond": (EXTENDED, "intl_bond"),
    "Emerging-Markets Local-Currency Bond": (EXTENDED, "intl_bond"),
    "Global Bond": (EXTENDED, "intl_bond"),
    "Global Bond-USD Hedged": (EXTENDED, "intl_bond"),
    "World Bond": (EXTENDED, "intl_bond"),
    "World Bond-USD Hedged": (EXTENDED, "intl_bond"),
    "Long-Short Credit": (EXTENDED, "alternative"),
    "Target Maturity": (EXCLUDE, "term fund: matures and liquidates on a set date"),
    # --- municipal bonds (tax-exempt; spec opt-in) --------------------------
    "Muni National Short": (MUNI, "muni"),
    "Muni National Interm": (MUNI, "muni"),
    "Muni National Long": (MUNI, "muni"),
    "High Yield Muni": (MUNI, "muni"),
    "Muni Target Maturity": (EXCLUDE, "term fund: matures and liquidates on a set date"),
    "Muni California Long": (EXCLUDE, "single-state muni: only for that state's residents"),
    "Muni California Intermediate": (EXCLUDE, "single-state muni: only for that state's residents"),
    "Muni New York Long": (EXCLUDE, "single-state muni: only for that state's residents"),
    "Muni New York Intermediate": (EXCLUDE, "single-state muni: only for that state's residents"),
    "Muni Single State Long": (EXCLUDE, "single-state muni: only for that state's residents"),
    "Muni Single State Interm": (EXCLUDE, "single-state muni: only for that state's residents"),
    "Muni Single State Short": (EXCLUDE, "single-state muni: only for that state's residents"),
    # --- real assets and alternatives --------------------------------------
    "Commodities Broad Basket": (CORE, "commodities"),
    "Commodities Focused": (GRANULAR, "commodity_single"),   # gold: see classify()
    "Commodities Agriculture": (GRANULAR, "commodity_single"),
    "Systematic Trend": (CORE, "managed_futures"),
    "Managed Futures": (CORE, "managed_futures"),
    "Macro Trading": (EXTENDED, "alternative"),
    "Multistrategy": (EXTENDED, "alternative"),
    "Multialternative": (EXTENDED, "alternative"),
    "Event Driven": (EXTENDED, "alternative"),
    "Equity Market Neutral": (EXTENDED, "alternative"),
    "Market Neutral": (EXTENDED, "alternative"),
    "Relative Value Arbitrage": (EXTENDED, "alternative"),
    "Long-Short Equity": (EXTENDED, "alternative"),
    "Single Currency": (EXTENDED, "currency"),
    "Multicurrency": (EXTENDED, "currency"),
    "Digital Assets": (CRYPTO, "crypto"),
    "Equity Digital Assets": (CRYPTO, "crypto"),
    # --- excluded structures -------------------------------------------------
    "Derivative Income": (EXCLUDE, "option-income overlay: path-dependent, model as a strategy"),
    "Option Writing": (EXCLUDE, "option-income overlay: path-dependent, model as a strategy"),
    "Options Trading": (EXCLUDE, "option-income overlay: path-dependent, model as a strategy"),
    "Equity Hedged": (EXCLUDE, "option-hedged equity: path-dependent, model as a strategy"),
    "Defined Outcome": (EXCLUDE, "buffer/defined-outcome: payoff depends on purchase date"),
    "Bear Market": (EXCLUDE, "inverse/short exposure"),
    "Multi-Asset Overlay": (EXCLUDE, "stacked exposures with embedded leverage"),
}

# Order in which core asset classes are judged: broadest first, so a broad
# fund (aggregate bonds) is kept and narrower slices that mostly repeat it
# (intermediate Treasuries) are the ones tested for redundancy.  Ranking by
# traded value instead let heavily traded slices (LQD, TLT) in first and
# then dropped AGG as "0.36 x LQD + 0.23 x long Treasuries".
CORE_ORDER = (
    "us_equity", "intl_equity", "em_equity",
    "us_bond_core", "us_treasury_intermediate", "us_treasury_long", "us_treasury_short",
    "tips", "ig_credit", "hy_credit",
    "real_estate", "commodities", "gold", "managed_futures",
)

# Category names handled by pattern below; listed so the bulk category fetch
# (one screener query per name) asks for them too.
PATTERN_CATEGORIES = (
    "Aggressive Allocation", "Moderately Aggressive Allocation", "Moderate Allocation",
    "Moderately Conservative Allocation", "Conservative Allocation", "Tactical Allocation",
    "Global Aggressive Allocation", "Global Moderately Aggressive Allocation",
    "Global Moderate Allocation", "Global Moderately Conservative Allocation",
    "Global Conservative Allocation", "World Allocation", "Other Allocation",
    "Allocation--15% to 30% Equity", "Allocation--30% to 50% Equity",
    "Allocation--50% to 70% Equity", "Allocation--70% to 85% Equity", "Allocation--85%+ Equity",
    "Target-Date Retirement", "Target-Date 2000-2010", "Target-Date 2015", "Target-Date 2020",
    "Target-Date 2025", "Target-Date 2030", "Target-Date 2035", "Target-Date 2040",
    "Target-Date 2045", "Target-Date 2050", "Target-Date 2055", "Target-Date 2060",
    "Target-Date 2060+", "Target-Date 2065+",
    "Trading--Leveraged Equity", "Trading--Inverse Equity", "Trading--Leveraged Debt",
    "Trading--Inverse Debt", "Trading--Leveraged Commodities", "Trading--Inverse Commodities",
    "Trading--Miscellaneous", "Trading - Leveraged/Inverse Commodities",
    "Trading - Leveraged/Inverse Equity",
)


def query_names() -> list[str]:
    """Every category name worth asking the screener about."""
    return list(dict.fromkeys([*POLICY, *PATTERN_CATEGORIES]))


# Allocation and target-date funds are mixes of exposures already listed.
_MIX = re.compile(r"(?i)allocation|target[- ]date|^retirement income")
_TRADING = re.compile(r"(?i)^trading\b")
_GOLD = re.compile(r"(?i)\bgold\b")


def classify(category: str | None, name: str | None = None) -> tuple[str, str]:
    """(tier, asset_class or exclusion note) for a fund."""
    if not category:
        return "unclassified", "no Morningstar category"
    if _TRADING.search(category):
        return EXCLUDE, "leveraged/inverse trading product"
    if _MIX.search(category):
        return EXCLUDE, "multi-asset mix of exposures already listed"
    if category == "Commodities Focused" and name and _GOLD.search(name):
        return CORE, "gold"
    if category in POLICY:
        return POLICY[category]
    return "unclassified", f"category not in policy: {category}"
