"""Reading bank, UPI and spreadsheet exports (9.2, 1.11, 1.12).

Any CSV or Excel file with a date, an amount (or debit and credit columns) and a description.
Columns are matched by name, and the person can correct the match. Every row comes back with
either a clean value or the reason it can't be read, so nothing is skipped silently. Each row
gets a stable key, so importing the same file twice adds nothing the second time.
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
from datetime import date

import pandas as pd

FIELDS = ("date", "amount", "debit", "credit", "description", "category", "payment")
NAMES = {
    "date": ["date", "transaction date", "txn date", "value date", "posting date", "tran date", "day"],
    "amount": ["amount", "amount (inr)", "amt", "value", "transaction amount", "price", "cost", "spent"],
    "debit": ["debit", "withdrawal", "withdrawal amt", "withdrawal amount", "dr", "debit amount", "paid"],
    "credit": ["credit", "deposit", "deposit amt", "deposit amount", "cr", "credit amount", "received"],
    "description": ["description", "narration", "details", "particulars", "remarks", "transaction details",
                    "merchant", "payee", "note", "notes", "name", "paid to"],
    "category": ["category", "type"],
    "payment": ["payment", "payment method", "method", "mode", "paid with", "account"],
}
MAX_ROWS = 20_000


class ImportProblem(ValueError):
    pass


def read_table(data: bytes, filename: str) -> pd.DataFrame:
    """The file as a table of text. Finds the header row in bank statements that start with a preamble."""
    name = filename.lower()
    try:
        if name.endswith((".xlsx", ".xlsm")):
            raw = pd.read_excel(io.BytesIO(data), header=None, dtype=str)
        elif name.endswith(".xls"):
            raise ImportProblem("Save the file as .xlsx or .csv first: old .xls files can't be read.")
        else:
            text = None
            for enc in ("utf-8-sig", "cp1252", "latin-1"):
                try:
                    text = data.decode(enc)
                    break
                except UnicodeDecodeError:
                    continue
            if text is None:
                raise ImportProblem("That file couldn't be read. Use a .csv or .xlsx export.")
            lines = [ln for ln in text.splitlines() if ln.strip()][:40]
            sep = max([",", ";", "\t", "|"], key=lambda c: max((ln.count(c) for ln in lines), default=0))
            # Rows of different widths (a bank's title lines above the table) are padded, not dropped.
            records = list(csv.reader(io.StringIO(text), delimiter=sep))
            width = max((len(r) for r in records), default=0)
            raw = pd.DataFrame([r + [None] * (width - len(r)) for r in records if any(c.strip() for c in r)],
                               dtype=object).replace({"": None})
    except ImportProblem:
        raise
    except Exception:
        raise ImportProblem("That file couldn't be read. Use a .csv or .xlsx export.")
    raw = raw.dropna(how="all")
    if raw.empty:
        raise ImportProblem("The file is empty.")
    header = 0
    for i in range(min(30, len(raw))):
        cells = [str(c).strip().lower() for c in raw.iloc[i] if pd.notna(c)]
        if any(c in NAMES["date"] for c in cells) and len(cells) >= 2:
            header = i
            break
    table = raw.iloc[header + 1:].copy()
    table.columns = [str(c).strip() if pd.notna(c) else f"Column {k + 1}" for k, c in enumerate(raw.iloc[header])]
    table = table.loc[:, ~pd.Index(table.columns).duplicated()]
    if len(table) > MAX_ROWS:
        raise ImportProblem(f"That's more than {MAX_ROWS:,} rows. Split the file and import it in parts.")
    return table.reset_index(drop=True)


def guess_mapping(columns: list[str]) -> dict[str, str | None]:
    lower = {c.lower().strip(): c for c in columns}
    out: dict[str, str | None] = {}
    for field in FIELDS:
        out[field] = next((lower[n] for n in NAMES[field] if n in lower), None)
    if out["amount"] and (out["debit"] or out["credit"]):
        out["amount"] = None if out["amount"] in (out["debit"], out["credit"]) else out["amount"]
    return out


def _number(v) -> float | None:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return None
    s = str(v).strip()
    if not s or s.lower() in ("nan", "-", "--"):
        return None
    neg = s.startswith("(") and s.endswith(")") or s.startswith("-") or s.upper().endswith("DR")
    s = re.sub(r"(?i)(inr|rs\.?|₹|\$|€|£|cr|dr)", "", s)
    s = re.sub(r"[^\d.]", "", s)
    if not s or s.count(".") > 1:
        raise ValueError("amount isn't a number")
    n = float(s)
    return -n if neg else n


def date_order(values: list[str]) -> str:
    """"dmy" or "mdy": month-first only when some date can't be day-first (e.g. 12/31)."""
    mdy = dmy = False
    for v in values:
        m = re.match(r"^\s*(\d{1,2})[/.-](\d{1,2})[/.-]\d{2,4}", str(v))
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            dmy |= a > 12
            mdy |= b > 12
    return "mdy" if mdy and not dmy else "dmy"


def _date(v, order: str) -> date:
    s = str(v).strip()
    if re.match(r"^\d{4}-\d{2}-\d{2}", s):
        d = pd.to_datetime(s[:10], format="%Y-%m-%d", errors="coerce")
    else:
        d = pd.to_datetime(s, dayfirst=order == "dmy", errors="coerce")
    if pd.isna(d):
        raise ValueError("date can't be read")
    return d.date()


def parse(table: pd.DataFrame, mapping: dict[str, str | None], order: str | None = None,
          today: date | None = None, spending_sign: str | None = None) -> dict:
    """`spending_sign` for a single amount column: "positive" (expense sheets) or "negative" (bank
    statements). Left out, it's whichever sign most amounts have."""
    """Clean rows plus the problems, row by row. Amounts come back positive: kind says which way."""
    if not mapping.get("date"):
        raise ImportProblem("Choose which column has the date.")
    if not (mapping.get("amount") or mapping.get("debit") or mapping.get("credit")):
        raise ImportProblem("Choose which column has the amount.")
    order = order or date_order(table[mapping["date"]].dropna().astype(str).tolist()[:500])
    rows, problems, seen = [], [], {}
    for i, r in table.iterrows():
        line = int(i) + 2

        def col(f):
            c = mapping.get(f)
            return r[c] if c and c in r.index and pd.notna(r[c]) else None

        try:
            d = _date(col("date"), order)
            if mapping.get("amount"):
                amt = _number(col("amount"))
                kind = "positive" if amt is None or amt >= 0 else "negative"
            else:
                debit, credit = _number(col("debit")), _number(col("credit"))
                amt, kind = (debit, "expense") if debit else (credit, "income")
            if amt is None or amt == 0:
                problems.append({"row": line, "reason": "no amount"})
                continue
            if today and d > today.replace(year=today.year + 1):
                raise ValueError("date is more than a year away")
        except ValueError as e:
            problems.append({"row": line, "reason": str(e)})
            continue
        desc = " ".join(str(col("description") or "").split())[:120]
        base = f"{d.isoformat()}|{abs(amt):.2f}|{desc.lower()}"
        seen[base] = seen.get(base, 0) + 1
        key = "imp:" + hashlib.sha256(f"{base}|{seen[base]}".encode()).hexdigest()[:40]
        rows.append({"row": line, "date": d.isoformat(), "amount": round(abs(amt), 2), "kind": kind,
                     "description": desc, "category": str(col("category") or "").strip()[:40],
                     "payment": str(col("payment") or "").strip()[:40], "key": key})
    if mapping.get("amount"):
        if spending_sign not in ("positive", "negative"):
            neg = sum(rw["kind"] == "negative" for rw in rows)
            spending_sign = "negative" if neg > len(rows) / 2 else "positive"
        for rw in rows:
            rw["kind"] = "expense" if rw["kind"] == spending_sign else "income"
    return {"rows": rows, "problems": problems, "date_order": order, "spending_sign": spending_sign}
