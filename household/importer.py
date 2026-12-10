"""Import purchases (lots) from a broker's cost-basis CSV into the household file.

Brokers name their columns differently, so each needed column is found by a
list of common names: symbol, date acquired, shares and total cost (or cost per
share).  A column whose name only starts with a common name ("Qty #") is used
when the rest of its name doesn't say it holds something else ("Cost Basis
Method", "Security Type") and its values fit (numbers, dates or tickers).
With ``cost_per_share`` the cost column is read as the price per share
(a separate per-share column is used if there is one).  Lines before the header
row and total lines are skipped.  Dollar signs and commas are stripped; a number
in parentheses is negative, and a row with a negative cost is skipped.  Each
skipped row gets a note saying why.  Dates can be YYYY-MM-DD or MM/DD/YYYY.

For each symbol in the CSV the holding's purchases are replaced, and its share
count is set to their total; the summary keeps the old count so that a change
can be shown.  Other holdings in the account are left alone.  The file is
written to a temporary file first and then swapped in, so an interrupted write
can't leave it half-written.
"""
from __future__ import annotations

import csv
import datetime as _dt
import json
import os
import re
import shutil
import tempfile
from collections import defaultdict
from typing import Any

from . import schema

COLUMNS = {
    "symbol": ("symbol", "ticker", "security", "sym", "security symbol"),
    "date": ("date acquired", "acquired", "date", "open date", "purchase date",
             "trade date", "acquisition date", "date opened"),
    "shares": ("shares", "quantity", "qty", "units", "share quantity", "quantity/shares"),
    "cost": ("cost basis", "total cost", "cost", "cost basis total", "basis",
             "cost basis ($)", "total cost basis", "adjusted cost basis"),
    "cost_per_share": ("cost per share", "unit cost", "purchase price",
                       "price paid", "cost/share", "average cost"),
}
_TOTAL = re.compile(r"(?i)^(total|account total|grand total|subtotal)\b")
# A column whose name only starts with a known name is skipped when the rest of
# its name shows it holds something else: "Cost Basis Method" is not the cost,
# "Cost Basis Per Share" is not the total, "Security Type" is not the symbol.
_NOT_THIS = {
    "symbol": {"type", "description", "name", "id"},
    "date": {"type", "method"},
    "shares": {"type", "%"},
    "cost": {"per", "share", "unit", "method", "type", "date", "%", "gain", "loss"},
    "cost_per_share": {"method", "type", "date", "total", "%"},
}
_PER_SHARE = re.compile(r"\b(cost|price|basis)\b.*(per share|/ ?share|per unit)")
_TICKER = re.compile(r"^[A-Z][A-Z0-9]{0,5}([.\-/][A-Z]{1,2})?$")
SAMPLE_ROWS = 20


def _norm(h: str) -> str:
    return re.sub(r"\s+", " ", str(h or "").strip().lower())


def _prefix_ok(field: str, h: str, names: tuple[str, ...]) -> bool:
    for n in names:
        if h.startswith(n):
            rest = set(re.findall(r"[a-z]+|%", h[len(n):]))
            if not rest & _NOT_THIS[field]:
                return True
    return False


def _looks_like(field: str, values: list[str]) -> bool:
    """Whether most of a column's values fit the field (numbers, dates or tickers)."""
    vals = [str(v).strip() for v in values if str(v).strip()]
    if not vals:
        return True
    if field == "date":
        ok = sum(_date(v) is not None for v in vals)
    elif field == "symbol":
        ok = sum(bool(_TICKER.match(v.split()[0].upper())) for v in vals)
    else:
        ok = sum(_num(v) is not None for v in vals)
    return ok >= len(vals) / 2


def _find(header: list[str], sample: list[list[str]] | None = None) -> dict[str, int]:
    """Column index for each field.  Exact names win.  Otherwise a column whose
    name starts with a known name is used, unless the rest of its name says it
    holds something else; with ``sample`` (the rows below the header), its
    values must also fit the field."""
    normed = [_norm(h) for h in header]
    found: dict[str, int] = {}
    for field, names in COLUMNS.items():
        exact = next((normed.index(n) for n in names if n in normed), None)
        if exact is not None:
            found[field] = exact
            continue
        cands = [i for i, h in enumerate(normed) if _prefix_ok(field, h, names)]
        if field == "cost_per_share":
            cands += [i for i, h in enumerate(normed) if _PER_SHARE.search(h) and i not in cands]
        if sample:
            cands = [i for i in cands if _looks_like(field, [r[i] for r in sample if i < len(r)])]
        if cands:
            found[field] = cands[0]
    if "cost" in found and found["cost"] == found.get("cost_per_share"):
        del found["cost"]                   # "Cost Per Share" is not the total
    return found


def _num(s: str) -> float | None:
    s = str(s or "").strip()
    if not s or s in ("-", "--", "n/a", "N/A"):
        return None
    neg = s.startswith("(") and s.endswith(")")
    s = re.sub(r"[,$()\s]", "", s)
    try:
        x = float(s)
    except ValueError:
        return None
    return -x if neg else x


def _date(s: str) -> _dt.date | None:
    s = str(s or "").strip()
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y", "%m-%d-%Y", "%d-%b-%Y", "%b %d, %Y"):
        try:
            return _dt.datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def read_lots(path: str, *, cost_per_share: bool = False) -> tuple[dict[str, list[dict]], list[str]]:
    """Return ({symbol: [lot dicts]}, notes)."""
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.reader(f))
    notes: list[str] = []
    header_at, cols = None, {}
    for i, row in enumerate(rows):
        c = _find(row)
        if "symbol" in c and "shares" in c and "date" in c:
            header_at, cols = i, _find(row, rows[i + 1:i + 1 + SAMPLE_ROWS])
            break
    if header_at is None:
        raise schema.InputError([f"{os.path.basename(path)}: no header row with symbol, "
                                 f"date and shares columns"])
    missing = [f for f in ("symbol", "date", "shares") if f not in cols]
    if missing:
        raise schema.InputError([f"{os.path.basename(path)}: the {' and '.join(missing)} "
                                 f"column{'s' if len(missing) > 1 else ''} found by name "
                                 f"hold{'' if len(missing) > 1 else 's'} other values; rename "
                                 f"the right column to {' / '.join(missing)}"])
    if "cost" not in cols and "cost_per_share" not in cols:
        raise schema.InputError([f"{os.path.basename(path)}: no cost column"])
    per_share = cost_per_share or "cost" not in cols
    # Per share: the per-share column if there is one, else the cost column
    # (``cost_per_share`` says that column holds the price per share).
    cost_col = "cost_per_share" if per_share and "cost_per_share" in cols else "cost"
    lots: dict[str, list[dict]] = defaultdict(list)
    for n, row in enumerate(rows[header_at + 1:], start=header_at + 2):
        if not any(str(x).strip() for x in row):
            continue
        get = lambda k: str(row[cols[k]]).strip() if k in cols and cols[k] < len(row) else ""
        sym = get("symbol").upper()
        if not sym or _TOTAL.match(sym) or _TOTAL.match(str(row[0]).strip()):
            continue
        sym = sym.split()[0]
        d, sh, cost = _date(get("date")), _num(get("shares")), _num(get(cost_col))
        if d is None:
            why = f"date '{get('date')}' is not a date"
        elif sh is None or sh <= 0:
            why = f"shares '{get('shares')}' is not a number above 0"
        elif cost is None:
            why = f"cost '{get(cost_col)}' is not a number" if get(cost_col) else "no cost"
        elif cost < 0:
            why = f"cost '{get(cost_col)}' is negative"
        else:
            total = cost * sh if per_share else cost
            lots[sym].append({"date": d.isoformat(), "shares": round(sh, 6),
                              "cost": round(total, 2)})
            continue
        notes.append(f"line {n}: skipped {sym}: {why}")
    return dict(lots), notes


def merge_into(household_path: str, account: str, lots: dict[str, list[dict]],
               account_type: str = "taxable") -> dict[str, Any]:
    """Write the lots into the household file (created if missing); return a summary."""
    if os.path.exists(household_path):
        with open(household_path) as f:
            data = json.load(f)
    else:
        data = {"settings": {}, "accounts": []}
    accounts = data.setdefault("accounts", [])
    acct = next((a for a in accounts if a.get("name") == account), None)
    created = acct is None
    if created:
        acct = {"name": account, "type": account_type, "holdings": []}
        accounts.append(acct)
    holdings = acct.setdefault("holdings", [])
    summary = {"account": account, "created_account": created, "symbols": {}}
    for sym, ls in sorted(lots.items()):
        h = next((x for x in holdings if str(x.get("symbol", "")).upper() == sym), None)
        if h is None:
            h = {"symbol": sym}
            holdings.append(h)
        before = _shares_in_file(h)
        h.pop("lots", None)                 # an older file's name for the purchases
        h["purchases"] = [{"date": l["date"], "shares": l["shares"], "total_cost": l["cost"]}
                          for l in sorted(ls, key=lambda l: l["date"])]
        h["shares"] = round(sum(l["shares"] for l in ls), 6)
        summary["symbols"][sym] = {"purchases": len(ls), "shares": h["shares"],
                                   "shares_before": before,
                                   "cost": round(sum(l["cost"] for l in ls), 2)}
    _write_json(household_path, data)
    return summary


def _shares_in_file(h: dict) -> float | None:
    """The holding's share count before the import: its shares, else its
    purchases' total; None for a new holding or one given only as a value."""
    def num(v):
        try:
            return float(v)
        except (TypeError, ValueError):
            return None
    if num(h.get("shares")) is not None:
        return num(h.get("shares"))
    lots = h.get("purchases", h.get("lots"))
    counts = [num(l.get("shares")) if isinstance(l, dict) else None
              for l in (lots if isinstance(lots, list) else [])]
    return sum(counts) if counts and None not in counts else None


def _write_json(path: str, data: dict) -> None:
    """Write next to the file, then swap it in, so an interrupted write never
    leaves a half-written household file.  An existing file keeps its permissions."""
    path = os.path.realpath(path)
    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".household-", suffix=".tmp", dir=folder)
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        if os.path.exists(path):
            shutil.copymode(path, tmp)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
