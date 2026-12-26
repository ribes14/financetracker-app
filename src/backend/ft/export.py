"""Everything the app has, in one .zip that can be read without it: the format is in docs/EXPORTACION.md.

data.json has the tables of the database as they are, and is the one to rebuild anything from. csv/ has the same rows for a
spreadsheet: amounts with decimals instead of cents, and the name next to the id of each account, category and asset.
The login key and the Notion token are not in the database, so they cannot be here.
"""
import csv
import io
import json
import zipfile
from datetime import datetime, timezone

VERSION = 1
NAMED = {"account_id": "accounts", "category_id": "categories", "asset_id": "assets", "group_id": "category_groups"}
README = """FinanceTracker export

data.json    Everything, table by table, exactly as the app keeps it. Amounts ending in _minor are cents (1234 = 12.34)
             and the ones ending in _e8 are hundred-millionths (150000000 = 1.5). "balances" has each account's balance.
csv/         The same tables for a spreadsheet (UTF-8, commas), with decimals and with names next to the ids.
rules.json   The old file of rules, if there is one. The rules that count are in the tables rules, people and settings.

A movement takes its amount out of from_account and puts it into to_account. If deleted_at has a date it is archived:
it does not count. Balance = opening balance + what came in - what went out.

It has names, account numbers and texts from your bank, also of other people. Keep it somewhere private.
"""


def _decimal(value, digits):
    """1234 -> '12.34', without going through a float."""
    whole, rest = divmod(abs(value), 10 ** digits)
    text = f"{rest:0{digits}d}"
    if digits > 2:
        text = text.rstrip("0") or "0"
    return f"{'-' if value < 0 else ''}{whole}.{text}"


def _sheet_row(row, names):
    out = {}
    for column, value in row.items():
        for suffix, digits in (("_minor", 2), ("_e8", 8)):
            if column.endswith(suffix):
                column, value = column[:-len(suffix)], None if value is None else _decimal(value, digits)
        out[column] = value
        for suffix, table in NAMED.items():
            if column.endswith(suffix):
                out[column[:-3]] = names[table].get(value)
    return out


def _sheet(rows, columns):
    text = io.StringIO()
    writer = csv.DictWriter(text, columns)
    writer.writeheader()
    writer.writerows(rows)
    return text.getvalue().encode("utf-8-sig")          # with its mark, or Excel breaks the accents


def pack(stored: dict, now: datetime = None) -> bytes:
    """The .zip of what `Storage.export` gives."""
    now = now or datetime.now(timezone.utc)
    tables = stored["tables"]
    names = {t: {r["id"]: r["name"] for r in tables[t]["rows"]} for t in NAMED.values()}
    data = {"format": "financetracker-export", "version": VERSION, "exported_at": f"{now:%Y-%m-%dT%H:%M:%SZ}", "schema": stored["schema"],
            "tables": {t: found["rows"] for t, found in tables.items()}, "balances": stored["balances"]}
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("README.txt", README)
        z.writestr("data.json", json.dumps(data, ensure_ascii=False, indent=1))
        if stored["rules"] is not None:
            z.writestr("rules.json", stored["rules"])
        for t, found in tables.items():
            columns = list(_sheet_row(dict.fromkeys(found["columns"]), names))       # also when there are no rows
            rows = [_sheet_row(r, names) for r in found["rows"]]
            if t == "accounts":
                columns.append("balance")
                rows = [dict(r, balance=_decimal(stored["balances"][r["id"]], 2)) for r in rows]
            z.writestr(f"csv/{t}.csv", _sheet(rows, columns))
    return out.getvalue()
