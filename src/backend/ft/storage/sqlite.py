"""Everything in one SQLite file, finance.db.

Every operation is one transaction (`_writing`): all of it is saved, or nothing. A simulation is the same transaction
ending in ROLLBACK. Each call opens its own connection, so nothing is shared between threads.

The rules and what the app learns are in sqlite_rules.py, and the groups of categories in sqlite_groups.py.
"""
import json
import os
import re
import shutil
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

from ..accounts import NOT_FOR_STATEMENTS, Account
from ..backup import make_backup
from ..categories import NOTE_SEP, PAYBACK_PREFIX, REFUND_PREFIX, original_description, split_note, stored_description
from ..journal import inverse, new_action
from ..lines import content
from ..migrate import DB_NAME, connect, migrate
from ..readers import BY_NAME, READERS, wallet_name
from ..rules import read_own_rules
from ..trades import LOSS_CATEGORY
from ..util import minor
from .base import NeedsConfirmation, Refused, Request, Result, ReviewedImport, Storage, StorageError, UndoIncomplete
from .sql import _insert, _new_id, _now, _one, _update
from .sqlite_groups import GroupsPart, look_was_written
from .sqlite_rules import RulesPart, rule_step

EXAMPLE = "example"         # folder, next to the real database, with the one of the example (ft/example.py)
CURRENCY = "EUR"            # the only one the app understands today
UNCATEGORIZED = "Uncategorized"
PREFIX = {"refund": REFUND_PREFIX, "payback": PAYBACK_PREFIX}
SECTION = {"expense": "expenses", "income": "incomes", "transfer": "transfers"}
KIND = {section: kind for kind, section in SECTION.items()}
OP = {"create": "created", "archive": "archived", "update": "updated"}
TEXT_COLUMNS = ("description", "note", "subtype")
# Only for data that knows its accounts by name, as a ZIP: {name of an investment account: name of the account that pays}
WALLETS = {wallet_name(r.name): r.name for r in READERS.values() if r.trades}
TABLES = {"categories": "category", "accounts": "account", "category_groups": "category_group"}             # section -> entity in the history
WORD = {"category_group": "group"}         # how an entity is called on the screen
FEES = ("Fee - ", "Tax - ")
START = "start:"           # settings: START + id of an account -> {"from": first day of its statements, "known": is its opening balance worked out from them}
_TRADE_TEXT = re.compile(r"(Buy|Sell|Realized gain -|Realized loss -) ")

_MOVEMENTS = """SELECT m.id, m.kind, m.subtype, m.date, m.time, m.amount_minor, m.description, m.note, m.gross_minor, m.withheld_minor,
                       m.deleted_at, m.income_confirmed, m.category_id, m.import_id, f.name AS from_name, t.name AS to_name, c.name AS category
                FROM movements m LEFT JOIN accounts f ON f.id = m.from_account_id
                LEFT JOIN accounts t ON t.id = m.to_account_id LEFT JOIN categories c ON c.id = m.category_id """


class _EntryRefused(StorageError):
    """One entry of an import cannot be saved, so none is."""

    def __init__(self, entry, why):
        super().__init__(why)
        self.entry = entry


# ---------------------------------------------------------------- values
def _money(cents):
    return None if cents is None else cents / 100


def _exact(value, what):
    """Cents of an amount that has no more than two decimals. Nothing is rounded in silence."""
    cents = minor(value)
    if abs(cents / 100 - value) > 1e-9:
        raise StorageError(f"the amount of '{what}' has more than two decimals")
    return cents


def _split_date(text):
    """'2026-01-02T10:00:00' -> ('2026-01-02', '10:00:00'), and only the day if there is no time."""
    day, _, time = (text or "").partition("T")
    return day, time[:8] or None


def _join_date(day, time):
    return f"{day}T{time}" if time else day


def _split_text(text, money_back):
    """The text on screen -> (description, note, subtype). Joined again they always give the same text."""
    subtype = next((s for s, p in PREFIX.items() if money_back and text.startswith(p)), None)
    text = text[len(PREFIX[subtype]):] if subtype else text
    base, note = split_note(text)
    return (base, note, subtype) if note.strip() else (text, None, subtype)


def _join_text(row):
    return PREFIX.get(row["subtype"], "") + row["description"] + (NOTE_SEP + row["note"] if row["note"] else "")


def _record(m):
    """A row of _MOVEMENTS as the app sees it: (section, record). "typed" is only there if it was added by hand."""
    section, record = _fields(m)
    return section, dict(record, typed=True) if m["import_id"] is None else record


def _fields(m):
    amount, date, text = _money(m["amount_minor"]), _join_date(m["date"], m["time"]), _join_text(m)
    if m["kind"] == "transfer":
        src, dst = m["from_name"] or "", m["to_name"] or ""
        return "transfers", {"id": m["id"], "transaction": text, "amount": amount, "date": date, "account": src, "from": src, "to": dst}
    if m["kind"] == "expense":
        return "expenses", {"id": m["id"], "expense": text, "amount": amount, "date": date,
                            "category": m["category"] or UNCATEGORIZED, "account": m["from_name"] or ""}
    gross = _money(m["gross_minor"])
    return "incomes", {"id": m["id"], "income": text, "amount": amount, "grossAmount": amount if gross is None else gross,
                       "withholdingTax": _money(m["withheld_minor"]) or 0.0, "netAmount": amount, "date": date, "account": m["to_name"] or ""}


# ---------------------------------------------------------------- small statements
def _named(entity, row):
    """A category or an account, as the history and the simulations tell it."""
    if entity == "category":
        return {"id": row["id"], "category": row["name"]}
    if entity == "category_group":
        return {"id": row["id"], "group": row["name"]}
    return {"id": row["id"], "account": row["name"], "type": row["type"], "initialAmount": row["opening_balance_minor"] / 100,
            **({"bank": row["bank"]} if row["bank"] else {})}


def _named_fields(columns):
    """The columns that a change touched, with the names of the app."""
    out = {}
    for k, v in columns.items():
        if k == "archived_at":
            out["archived"] = bool(v)
        elif k == "opening_balance_minor":
            out["initialAmount"] = v / 100
        elif k == "cash_account_id":
            out["cashAccount"] = v
        elif k == "monthly_budget_minor":
            out["monthlyBudget"] = v if v is None else v / 100
        elif k == "group_id":
            out["group"] = v
        elif k in ("name", "type", "bank", "color", "icon", "position"):
            out[k] = v
    return out


def _same_name(name):
    return " ".join(name.split()).casefold()


def _euros(cents):
    return f"{cents / 100:,.2f} €".translate(str.maketrans(",.", ".,"))       # as the page writes them


class SqliteStorage(GroupsPart, RulesPart, Storage):
    keeps_lines = True
    can_manage = True

    def __init__(self, data_dir, lock):
        self._dir, self._lock = data_dir, lock
        self._real, self._example = os.path.join(data_dir, DB_NAME), os.path.join(data_dir, EXAMPLE, DB_NAME)
        os.makedirs(data_dir, exist_ok=True)
        with lock:
            copies = []
            migrate(self._real, before_change=lambda: copies.append(make_backup(data_dir, "migration")))
            if self.example:
                migrate(self._example, before_change=lambda: None)
            self._bring_at_start(copied=bool(copies))

    # ------------------------------------------------------------ the example
    @property
    def example(self):
        return os.path.exists(self._example)

    @property
    def _path(self):
        """The example has its own file, so it cannot be mixed with the real data, and to delete it is to delete that file."""
        return self._example if self.example else self._real

    @property
    def is_untouched(self):
        with self._reading() as db:
            return not any(_one(db, f"SELECT 1 FROM {what} LIMIT 1") for what in ("movements", "trades", "accounts WHERE opening_balance_minor <> 0"))

    def start_example(self, fill):
        with self._lock:
            if self.example:
                return
            if not self.is_untouched:
                raise Refused("You already have data here, so there is no need for an example.")
            folder = os.path.dirname(self._example)
            shutil.rmtree(folder + ".partial", ignore_errors=True)      # one that was cut off
            shutil.rmtree(folder, ignore_errors=True)
            try:
                fill(SqliteStorage(folder + ".partial", self._lock))
                os.replace(folder + ".partial", folder)                 # it appears whole, or it does not
            except Exception:
                shutil.rmtree(folder + ".partial", ignore_errors=True)
                raise

    def end_example(self):
        with self._lock:
            if self.example:
                os.remove(self._example)                                # from here on it does not exist, even if the rest fails
            shutil.rmtree(os.path.dirname(self._example), ignore_errors=True)

    def setup(self):
        with self._reading() as db:
            return self._setting(db, "setup")

    def save_setup(self, setup):
        with self._writing() as db:
            self._put_setting(db, "setup", setup)

    # ------------------------------------------------------------ transactions
    @contextmanager
    def _open(self):
        db = None
        try:
            db = connect(self._path)
            db.row_factory = sqlite3.Row
            yield db
        except sqlite3.Error as ex:
            raise StorageError(f"the database did not accept it ({ex})") from ex
        finally:
            if db is not None:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                db.close()

    @contextmanager
    def _reading(self):
        with self._open() as db:
            db.execute("BEGIN")             # everything read here belongs to the same moment
            yield db

    @contextmanager
    def _writing(self, simulate=False):
        with self._lock, self._open() as db:
            if simulate:                    # the same work without touching a file, not even the undo journal of SQLite
                db.execute("PRAGMA cache_spill = OFF")
                db.execute("PRAGMA temp_store = MEMORY")
                db.execute("PRAGMA journal_mode = MEMORY")
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.execute("ROLLBACK" if simulate else "COMMIT")

    # ------------------------------------------------------------ state
    @property
    def can_sync(self):
        return False

    @property
    def can_replace(self):
        with self._reading() as db:         # archived rows count too: they are part of the history
            return not any(_one(db, f"SELECT 1 FROM {table} LIMIT 1") for table in ("movements", "accounts", "categories", "trades", "actions"))

    def check_ready(self):
        pass

    # ------------------------------------------------------------ reading
    def load(self):
        with self._reading() as db:
            data = {s: [] for s in ("incomes", "expenses", "transfers", "categories", "accounts")}
            for m in db.execute(_MOVEMENTS + "WHERE m.deleted_at IS NULL ORDER BY m.rowid"):
                section, rec = _record(m)
                data[section].append(rec)
            spent = dict(tuple(r) for r in db.execute(
                "SELECT category_id, SUM(amount_minor) FROM movements WHERE kind = 'expense' AND deleted_at IS NULL "
                "AND category_id IS NOT NULL AND date BETWEEN ? AND ? GROUP BY category_id",
                (f"{datetime.now():%Y-%m}-01", f"{datetime.now():%Y-%m}-31")))
            for c in db.execute("SELECT * FROM categories WHERE archived_at IS NULL ORDER BY rowid"):
                budget, now = c["monthly_budget_minor"] or 0, spent.get(c["id"], 0)
                data["categories"].append({"id": c["id"], "category": c["name"], "monthlyBudget": budget / 100, "expenseThisMonth": now / 100,
                                           "usage": round(100 * now / budget, 2) if budget else 0.0, **({"role": c["role"]} if c["role"] else {}), **self._place(c)})
            totals = {(r["kind"], r["account"]): r["total"] for r in db.execute(
                "SELECT kind, COALESCE(from_account_id, to_account_id) AS account, SUM(amount_minor) AS total FROM movements "
                "WHERE deleted_at IS NULL AND kind <> 'transfer' GROUP BY 1, 2")}
            removed = self._removed_formats(db)
            for a in db.execute("SELECT a.*, b.balance_minor FROM accounts a "
                                "JOIN account_balances b ON b.account_id = a.id WHERE a.archived_at IS NULL ORDER BY a.rowid"):
                data["accounts"].append({"id": a["id"], "account": a["name"], "type": a["type"], "bank": None if a["bank"] in removed else a["bank"], "cashAccount": a["cash_account_id"],
                                         "balance": a["balance_minor"] / 100,
                                         "initialAmount": a["opening_balance_minor"] / 100,
                                         "totalExpenses": totals.get(("expense", a["id"]), 0) / 100,
                                         "totalIncome": totals.get(("income", a["id"]), 0) / 100})
            return data

    def load_for_screens(self):
        with self._reading() as db:
            away = {"categories": [{**_named("category", c), **self._place(c)} for c in db.execute("SELECT * FROM categories WHERE archived_at IS NOT NULL ORDER BY name")],
                    "accounts": [dict(_named("account", a), balance=a["balance_minor"] / 100) for a in db.execute(
                        "SELECT a.*, b.balance_minor FROM accounts a JOIN account_balances b ON b.account_id = a.id "
                        "WHERE a.archived_at IS NOT NULL ORDER BY a.name")]}
            mine = [(r["name"], r["kind"], r["value"], r["origin"]) for r in db.execute(
                "SELECT a.name, i.kind, i.value, i.origin FROM account_identifiers i JOIN accounts a ON a.id = i.account_id ORDER BY i.rowid")]
            written = self._waiting_identifiers(db)
            groups = self._groups(db)
        data = self.load()
        for a in data["accounts"]:
            a["identifiers"] = [{"kind": k, "value": v, "origin": "rules"} for (k, v), name in written.items() if name == a["account"]] + [
                {"kind": k, "value": v, "origin": o} for name, k, v, o in mine if name == a["account"] and (k, v) not in written]
        return dict(data, last_synced=None, archived=away, groups=groups)

    def accounts(self):
        with self._reading() as db:
            return {a["name"]: a["id"] for a in db.execute("SELECT id, name FROM accounts WHERE archived_at IS NULL ORDER BY rowid")}

    def known_accounts(self):
        with self._reading() as db:
            removed = self._removed_formats(db)
            return [Account(a["name"], a["id"], a["type"], None if a["bank"] in removed else a["bank"], a["cash_account_id"], bool(a["archived_at"]))
                    for a in db.execute("SELECT * FROM accounts ORDER BY rowid")]

    def known_rows(self, keys, first, last):
        with self._reading() as db:         # a line stays when its import is undone, but then it says nothing about the account
            return {r["name"]: (r["same"], r["inside"]) for r in db.execute(
                "WITH mine AS (SELECT value FROM json_each(?)) SELECT a.name, SUM(l.line_key IN mine OR COALESCE(l.raw_key IN mine, 0) "
                "OR COALESCE('?' || l.raw_key IN mine AND (l.balance_after_minor IS NOT NULL OR l.line_key LIKE 'ref:%'), 0)) AS same, "
                "SUM(l.date > ? AND l.date < ? AND (l.balance_after_minor IS NOT NULL OR l.line_key LIKE 'ref:%')) AS inside "
                "FROM statement_lines l JOIN accounts a ON a.id = l.account_id JOIN statement_files f ON f.id = l.file_id "
                "JOIN imports i ON i.id = f.import_id LEFT JOIN actions x ON x.id = i.action_id "
                "WHERE x.undone_at IS NULL OR EXISTS (SELECT 1 FROM movement_lines ml WHERE ml.line_id = l.id AND ml.active = 1) "
                "GROUP BY a.id", (json.dumps(keys), first, last))}

    @staticmethod
    def _new_names(db):
        """{old name of an account: the one it has now}, from the history. A name that is in use again means the new account."""
        now, out = {a["id"]: a["name"] for a in db.execute("SELECT id, name FROM accounts")}, {}
        for s in db.execute("SELECT s.entity_id, s.before FROM action_steps s JOIN actions a ON a.id = s.action_id "
                            "WHERE s.entity = 'account' AND s.op = 'update' AND a.undone_at IS NULL ORDER BY a.seq, s.position"):
            old = json.loads(s["before"]).get("name")
            if old and s["entity_id"] in now:
                out[old] = now[s["entity_id"]]
        return {old: new for old, new in out.items() if old not in now.values()}

    def trades(self):
        out = {}
        with self._reading() as db:
            for t in db.execute("SELECT t.*, a.code, a.name, w.name AS account FROM trades t JOIN assets a ON a.id = t.asset_id "
                                "JOIN accounts w ON w.id = t.account_id ORDER BY t.rowid"):
                out[t["broker_ref"]] = {
                    "id": t["broker_ref"], "date": _join_date(t["date"], t["time"]), "side": t["side"], "asset": t["code"], "name": t["name"],
                    "shares": t["shares_e8"] / 10**8, "price": (t["price_e8"] or 0) / 10**8, "amount": t["amount_minor"] / 100,
                    "fee": t["fee_minor"] / 100, "tax": t["tax_minor"] / 100, "account": t["account"],
                    **({} if t["manual_cost_minor"] is None else {"manual_cost": t["manual_cost_minor"] / 100})}
        return out

    def settings(self):
        with self._reading() as db:
            kept = {r["key"]: json.loads(r["value"]) for r in db.execute("SELECT key, value FROM settings WHERE key IN ('budgets', 'savings_target')")}
            budgets = {r["name"]: r["monthly_budget_minor"] / 100 for r in db.execute(
                "SELECT name, monthly_budget_minor FROM categories WHERE monthly_budget_minor IS NOT NULL AND archived_at IS NULL ORDER BY rowid")}
        if budgets or "budgets" in kept:
            kept["budgets"] = {**budgets, **kept.get("budgets", {})}
        return kept

    def covered(self):
        with self._reading() as db:
            return {r["name"]: r["covered_to"] for r in db.execute(
                "SELECT a.name, c.covered_to FROM account_coverage c JOIN accounts a ON a.id = c.account_id WHERE c.covered_to IS NOT NULL")}

    def export(self):
        """Table by table, as they are: a new table or column goes out without anybody having to remember it."""
        with self._reading() as db:
            names = [r["name"] for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY rowid")]
            tables = {}
            for t in names:
                found = db.execute(f'SELECT * FROM "{t}" ORDER BY rowid')
                tables[t] = {"columns": [c[0] for c in found.description], "rows": [dict(r) for r in found]}
            return {"schema": _one(db, "PRAGMA user_version")[0], "tables": tables, "rules": read_own_rules(self._dir),
                    "balances": {r["account_id"]: r["balance_minor"] for r in db.execute("SELECT account_id, balance_minor FROM account_balances")}}

    # ------------------------------------------------------------ history
    def history(self):
        with self._reading() as db:
            movements = {m["id"]: m for m in db.execute(
                _MOVEMENTS + "WHERE m.id IN (SELECT entity_id FROM action_steps WHERE entity = 'movement')")}
            names, rows = self._category_names(db), self._named_rows(db)
            steps = {}
            for s in db.execute("SELECT * FROM action_steps ORDER BY action_id, position"):
                steps.setdefault(s["action_id"], []).append(s)
            return [self._action(a, steps.get(a["id"], []), movements, names, rows) for a in db.execute("SELECT * FROM actions ORDER BY seq")]

    @staticmethod
    def _category_names(db):
        return {c["id"]: c["name"] for c in db.execute("SELECT id, name FROM categories")}

    @staticmethod
    def _named_rows(db):
        return {entity: {r["id"]: r for r in db.execute(f"SELECT * FROM {table}")} for table, entity in TABLES.items()}

    def _action(self, a, steps, movements, names, rows):
        at = datetime.strptime(a["at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).astimezone().replace(tzinfo=None)
        out = {"id": a["id"], "at": at.isoformat(timespec="seconds"), "type": a["type"], "title": a["title"], "undone": bool(a["undone_at"]),
               "steps": [], **json.loads(a["summary"] or "{}")}
        for s in steps:
            if a["type"] == "keep" and s["entity"] == "movement":
                out["keep"] = s["entity_id"]
            elif s["entity"] == "movement" and not a["undone_at"]:      # an undone action has nothing left to take back
                out["steps"].append(self._step(s, movements.get(s["entity_id"]), names))
            elif not a["undone_at"] and self._is_visible(a, s):
                out["steps"].append(self._named_step(s, rows))
        return out

    @staticmethod
    def _is_visible(action, s):
        """What an import learned about an account (its bank, its IBAN) is taken back with it, but it is not a change you made."""
        if s["entity"] == "setting" and s["entity_id"].startswith(START):
            return False                                # only for the app: what is seen is the opening balance
        if s["entity"] == "account" and action["type"] in ("import", "edit"):
            return False
        return s["entity"] in ("category", "category_group") or (action["type"] != "import" and s["entity"] in ("account", "account_identifier", "rule", "person", "setting"))

    @staticmethod
    def _named_step(s, rows):
        """A stored step about a category or an account. `rows`: {entity: {id: row}}."""
        if s["entity"] == "account_identifier":
            kind, _, value = s["entity_id"].partition(":")
            has, lacks = ({"iban" if kind == "iban" else "card": v} for v in (value, None))
            before, after = (lacks, has) if s["op"] == "create" else (has, lacks)
            return {"op": "updated", "section": "accounts", "id": json.loads(s["after"] or s["before"])["account_id"], "before": before, "after": after}
        if s["entity"] in ("rule", "person", "setting"):
            return rule_step(s, rows)
        row = rows[s["entity"]].get(s["entity_id"])
        section = next(t for t, entity in TABLES.items() if entity == s["entity"])
        section = "groups" if section == "category_groups" else section
        if s["op"] == "update":
            sides = {side: json.loads(s[side]) for side in ("before", "after")}
            if look_was_written(sides["before"], sides["after"]):       # it looks the same: that is not a change for anybody
                [side.pop(k) for side in sides.values() for k in ("color", "icon")]
            return {"op": "updated", "section": section, "id": s["entity_id"], **{side: _named_fields(columns) for side, columns in sides.items()}}
        return {"op": OP[s["op"]], "section": section, "record": _named(s["entity"], row) if row else {"id": s["entity_id"]}}

    @staticmethod
    def _step(s, movement, names):
        """A stored step, in the format of ft/journal.py. The history that came from Notion can talk about a movement
        that was deleted there by hand and of which nothing is left: then only its id is known."""
        section, rec = _record(movement) if movement else (None, {"id": s["entity_id"]})
        if s["op"] != "update":
            return {"op": OP[s["op"]], "section": section, "record": rec}
        out = {"op": "updated", "section": section, "id": s["entity_id"]}
        for side in ("before", "after"):
            columns = json.loads(s[side])
            out[side] = {**({"text": _join_text(columns)} if "description" in columns else {}),
                         **({"category": names.get(columns["category_id"], UNCATEGORIZED)} if "category_id" in columns else {})}
        return out

    @staticmethod
    def _start_action(db, kind, title, request: Request = None, **summary):
        action = new_action(kind, title)
        seq, = _one(db, "SELECT COALESCE(MAX(seq), 0) + 1 FROM actions")
        _insert(db, "actions", id=action["id"], seq=seq, at=_now(), type=kind, title=title, summary=json.dumps(summary, ensure_ascii=False),
                request_id=request and request.id, request_digest=request and request.digest)
        return action["id"]

    @staticmethod
    def _add_step(db, action_id, op, entity, entity_id, before=None, after=None):
        position, = _one(db, "SELECT COALESCE(MAX(position), 0) + 1 FROM action_steps WHERE action_id = ?", action_id)
        text = lambda v: None if v is None else json.dumps(v, ensure_ascii=False)
        _insert(db, "action_steps", action_id=action_id, position=position, op=op, entity=entity, entity_id=entity_id,
                before=text(before), after=text(after))

    # ------------------------------------------------------------ accounts and categories
    @staticmethod
    def _create_account(db, name, kind=None, bank=None, cash_id=None, archived=False):
        """Without a type, what its name says: only for data that has nothing else (Notion, a ZIP, the first statement of a bank)."""
        if not kind:
            kind = "investment" if name in WALLETS else "checking" if name in BY_NAME else "other"
            bank = BY_NAME[name].key if name in BY_NAME else None
            cash = _one(db, "SELECT id FROM accounts WHERE name = ?", WALLETS[name]) if name in WALLETS else None
            cash_id = cash and cash["id"]
        aid = _new_id()
        _insert(db, "accounts", id=aid, name=name, type=kind, bank=bank, currency=CURRENCY,
                cash_account_id=cash_id, created_at=_now(), archived_at=_now() if archived else None)
        return aid

    def _prepare_account(self, db, spec):
        """An account that a statement needs: {"account", "type", "bank", "cash"} (see ft/accounts.py). Returns (id, is it new)."""
        found = _one(db, "SELECT * FROM accounts WHERE name = ?", spec["account"])
        cash_id = self._account(db, spec["cash"]) if spec.get("cash") else None
        if not found:
            return self._create_account(db, spec["account"], spec["type"], spec["bank"], cash_id), True
        self._account(db, spec["account"], create=True)
        if cash_id and not found["cash_account_id"]:
            _update(db, "accounts", "id", found["id"], cash_account_id=cash_id)
        return found["id"], False

    def _account(self, db, name, create=False):
        """Id of an account that can be used now. `create` is for the accounts that a statement talks about."""
        found = _one(db, "SELECT id, archived_at FROM accounts WHERE name = ?", name)
        if found and not found["archived_at"]:
            return found["id"]
        if not create or not name:
            raise Refused(f"account '{name}' {'is archived' if found else 'does not exist'}")
        if found:
            _update(db, "accounts", "id", found["id"], archived_at=None)
            return found["id"]
        return self._create_account(db, name)

    @staticmethod
    def _category(db, name, strict=True):
        """Id of a category, or None if it is uncategorized."""
        if name in (None, "", UNCATEGORIZED):
            return None
        found = _one(db, "SELECT id FROM categories WHERE name = ? AND archived_at IS NULL", name)
        if not found and strict:
            raise StorageError(f"category '{name}' does not exist")
        return found and found["id"]

    # ------------------------------------------------------------ movements
    @staticmethod
    def _movement(db, mid):
        return _one(db, _MOVEMENTS + "WHERE m.id = ?", mid)

    def _stored(self, db, section, mid):
        m = self._movement(db, mid)
        if not m or m["deleted_at"] or SECTION[m["kind"]] != section:
            raise StorageError("the movement no longer exists")
        return m

    @staticmethod
    def _archive(db, mid):
        now = _now()
        return db.execute("UPDATE movements SET deleted_at = ?, updated_at = ? WHERE id = ? AND deleted_at IS NULL", (now, now, mid)).rowcount

    def _save_entry(self, db, e, import_id=None, subtype=None, trade_id=None):
        """A new movement. Returns its id."""
        kind = "expense" if e["kind"] == "refund" else e["kind"]
        cents = _exact(e["amount"], e["description"]) * (-1 if e["kind"] == "refund" else 1)
        text = e["description"] if kind == "transfer" else stored_description(e)
        description, note, money_back = _split_text(text, cents < 0)
        if kind == "transfer":
            description, note = text, None
        src, dst = {"expense": (e.get("account"), None), "income": (None, e.get("account")), "transfer": (e.get("from"), e.get("to"))}[kind]
        day, time = _split_date(e["date"])
        cents_or_none = lambda v: None if v is None else minor(float(v))
        same = trade_id and _one(db, "SELECT id FROM movements WHERE trade_id = ? AND subtype = ? AND deleted_at IS NULL", trade_id, subtype)
        if same:
            m = self._movement(db, same["id"])
            raise StorageError(f"this trade is already saved as '{_join_text(m)}' ({m['date']}) - leave it out, or undo that one first")
        mid, now = _new_id(), _now()
        _insert(db, "movements", id=mid, kind=kind, subtype=money_back or subtype, date=day, time=time, amount_minor=cents, currency=CURRENCY,
                from_account_id=None if kind == "income" or (e.get("open") and not src) else self._account(db, src),
                to_account_id=None if kind == "expense" or (e.get("open") and not dst) else self._account(db, dst), needs_review=1 if e.get("open") else 0,
                category_id=self._category(db, e.get("category"), strict=False) if kind == "expense" else None,
                description=description, note=note, trade_id=trade_id, import_id=import_id,
                gross_minor=cents_or_none(e.get("gross_amount")) if kind == "income" else None,
                withheld_minor=cents_or_none(e.get("withholding_tax")) if kind == "income" else None, created_at=now, updated_at=now)
        return mid

    # ------------------------------------------------------------ the banks that the user teaches
    def formats(self):
        with self._reading() as db:
            layouts = {}
            for r in db.execute("SELECT id, format_id, spec FROM statement_layouts ORDER BY rowid"):
                layouts.setdefault(r["format_id"], []).append({"id": r["id"], "spec": json.loads(r["spec"])})
            return [{"key": f["id"], "name": f["name"], "removed": bool(f["removed_at"]), "layouts": layouts.get(f["id"], [])}
                    for f in db.execute("SELECT * FROM statement_formats ORDER BY rowid")]

    @staticmethod
    def _removed_formats(db):
        return {r["id"] for r in db.execute("SELECT id FROM statement_formats WHERE removed_at IS NOT NULL")}

    @staticmethod
    def _free_format_name(db, name, but=None):
        if any(_same_name(r.name) == _same_name(name) for r in READERS.values()):
            raise Refused(f"The app already reads {name} in its own way, and this file is different. Write another name, like '{name} 2'.")
        if any(_same_name(f["name"]) == _same_name(name) and f["id"] != but for f in db.execute("SELECT * FROM statement_formats WHERE removed_at IS NULL")):
            raise Refused(f"You already have a bank called '{name}'. If it is the same one, choose it in the list. If not, write another name.")

    def _active_format(self, db, key):
        found = _one(db, "SELECT * FROM statement_formats WHERE id = ? AND removed_at IS NULL", key)
        if not found:
            raise Refused("This bank is no longer in your list. Reload the page.")
        return found

    def save_format(self, name, signature, spec, key=None, layout=None):
        now, text = _now(), json.dumps(spec, ensure_ascii=False)
        with self._writing() as db:
            same = _one(db, "SELECT l.*, f.name, f.removed_at FROM statement_layouts l JOIN statement_formats f ON f.id = l.format_id WHERE l.signature = ?", signature)
            old = layout and _one(db, "SELECT * FROM statement_layouts WHERE id = ?", layout)
            if layout and not old:
                raise Refused("This way of reading files no longer exists. Reload the page.")
            key = old["format_id"] if old else key
            if key:
                self._free_format_name(db, name, but=self._active_format(db, key)["id"])
            if same and not same["removed_at"] and same["format_id"] != key and (key or _same_name(same["name"]) != _same_name(name)):
                raise Refused(f"'{same['name']}' already reads files like this one.")
            if not key:                     # one that was removed comes back with its accounts: by its structure, or by its name
                back = same["format_id"] if same else next(
                    (f["id"] for f in db.execute("SELECT * FROM statement_formats WHERE removed_at IS NOT NULL ORDER BY rowid DESC") if _same_name(f["name"]) == _same_name(name)), None)
                self._free_format_name(db, name, but=back)
                key = back or f"own_{_new_id()[:12]}"
                if not back:
                    _insert(db, "statement_formats", id=key, name=name, created_at=now)
            _update(db, "statement_formats", "id", key, name=name, removed_at=None)
            if old and same and same["id"] != old["id"]:
                db.execute("DELETE FROM statement_layouts WHERE id = ?", (old["id"],))      # both would read the same files
            row = same or old
            if row:
                _update(db, "statement_layouts", "id", row["id"], format_id=key, signature=signature, spec=text, updated_at=now)
            else:
                _insert(db, "statement_layouts", id=_new_id(), format_id=key, signature=signature, spec=text, created_at=now, updated_at=now)
            return key

    def rename_format(self, key, name):
        with self._writing() as db:
            self._free_format_name(db, name, but=self._active_format(db, key)["id"])
            _update(db, "statement_formats", "id", key, name=name)

    def archive_format(self, key, archived):
        with self._writing() as db:
            row = _one(db, "SELECT * FROM statement_formats WHERE id = ?", key)
            if not row:
                raise Refused("This bank is no longer in your list. Reload the page.")
            if not archived:
                self._free_format_name(db, row["name"], but=key)
            _update(db, "statement_formats", "id", key, removed_at=_now() if archived else None)

    # ------------------------------------------------------------ writing outside the history
    def sync(self, before_save):
        raise StorageError("there is nothing to sync with")

    def replace_sections(self, sections):
        sections = {name: list(rows) for name, rows in sections}
        with self._writing() as db:
            if "categories" in sections:
                self._replace_categories(db, sections["categories"])
            if "accounts" in sections:
                self._replace_accounts(db, sections["accounts"])
            kinds = [s for s in SECTION.values() if s in sections]
            if kinds:
                import_id = _new_id()
                _insert(db, "imports", id=import_id, at=_now(), source="zip")
                kept = [self._replace_movement(db, s, r, import_id) for s in kinds for r in sections[s]]
                for section in kinds:
                    for m in db.execute("SELECT id FROM movements WHERE kind = ? AND deleted_at IS NULL", (KIND[section],)).fetchall():
                        if m["id"] not in kept:
                            self._archive(db, m["id"])
        return self.load()

    @staticmethod
    def _archive_missing(db, table, names):
        for r in db.execute(f"SELECT id, name FROM {table} WHERE archived_at IS NULL").fetchall():
            if r["name"] not in names:
                _update(db, table, "id", r["id"], archived_at=_now())

    def _replace_categories(self, db, rows):
        rows = {r["category"]: r for r in rows if r.get("category")}
        waiting = _one(db, "SELECT value FROM settings WHERE key = 'budgets'")      # typed before the category existed
        waiting = json.loads(waiting["value"]) if waiting else {}
        for name, r in rows.items():
            found = _one(db, "SELECT id, monthly_budget_minor FROM categories WHERE name = ?", name)
            budget = _exact(waiting.pop(name), name) if name in waiting else minor(r.get("monthlyBudget") or 0.0) or None
            if found:                       # the budget typed in the app goes first
                mine = found["monthly_budget_minor"]
                _update(db, "categories", "id", found["id"], archived_at=None, monthly_budget_minor=budget if mine is None else mine)
            else:
                _insert(db, "categories", id=r.get("id") or _new_id(), name=name, monthly_budget_minor=budget)
        db.execute("UPDATE settings SET value = ? WHERE key = 'budgets'", (json.dumps(waiting, ensure_ascii=False),))
        self._archive_missing(db, "categories", rows)

    def _replace_accounts(self, db, rows):
        rows = {r["account"]: r for r in rows if r.get("account")}
        for name, r in rows.items():
            found = _one(db, "SELECT id FROM accounts WHERE name = ?", name)
            aid = found["id"] if found else self._create_account(db, name)
            if not found and r.get("id"):
                _update(db, "accounts", "id", aid, id=r["id"])
                aid = r["id"]
            _update(db, "accounts", "id", aid, archived_at=None, opening_balance_minor=_exact(r.get("initialAmount") or 0.0, name))
        for wallet, cash in WALLETS.items():
            db.execute("UPDATE accounts SET cash_account_id = (SELECT id FROM accounts WHERE name = ?) WHERE name = ? AND cash_account_id IS NULL", (cash, wallet))
        self._archive_missing(db, "accounts", rows)

    def _replace_movement(self, db, section, r, import_id):
        """One row of outside data. What it lacks is kept as missing and marked, and a name that is not in the list of
        accounts or categories is kept as an archived one, so that nothing it said is lost."""
        def named(table, name):
            if name in (None, "") or (table == "categories" and name == UNCATEGORIZED):
                return None
            found = _one(db, f"SELECT id FROM {table} WHERE name = ?", name)
            if found:
                return found["id"]
            if table == "accounts":
                return self._create_account(db, name, archived=True)
            cid = _new_id()
            _insert(db, "categories", id=cid, name=name, archived_at=_now())
            return cid

        kind, text = KIND[section], r.get({"expenses": "expense", "incomes": "income", "transfers": "transaction"}[section]) or ""
        cents = _exact(r["amount"], text)
        description, note, subtype = (text, None, None) if kind == "transfer" else _split_text(text, kind == "expense" and cents < 0)
        src = named("accounts", r.get({"expense": "account", "transfer": "from"}.get(kind))) if kind != "income" else None
        dst = named("accounts", r.get({"income": "account", "transfer": "to"}.get(kind))) if kind != "expense" else None
        whole = {"expense": src, "income": dst and cents > 0, "transfer": src and dst and src != dst and cents > 0}[kind]
        day, time = _split_date(r["date"])
        gross, withheld = r.get("grossAmount"), r.get("withholdingTax")
        row = dict(kind=kind, subtype=subtype, date=day, time=time, amount_minor=cents, currency=CURRENCY, from_account_id=src, to_account_id=dst,
                   category_id=named("categories", r.get("category")) if kind == "expense" else None, description=description, note=note,
                   gross_minor=None if gross is None else minor(float(gross)), withheld_minor=None if withheld is None else minor(float(withheld)),
                   needs_review=0 if whole else 1, updated_at=_now(), deleted_at=None)
        mid = r.get("id") or _new_id()
        if not _update(db, "movements", "id", mid, **row):
            _insert(db, "movements", id=mid, import_id=import_id, created_at=_now(), **row)
        return mid

    def save_analysis(self, trades, shop_types, accounts=()):
        with self._writing() as db:
            created = [aid for aid, new in [self._prepare_account(db, spec) for spec in accounts] if new]
            for t in trades.values():
                self._save_trade(db, t)
            db.executemany("INSERT INTO merchant_types (merchant, mcc) VALUES (?, ?) ON CONFLICT (merchant) DO UPDATE SET mcc = excluded.mcc",
                           shop_types.items())
            return created

    def forget_accounts(self, ids):
        with self._writing() as db:
            for aid in reversed(ids):       # the investments before the account that pays them
                row = _one(db, "SELECT * FROM accounts WHERE id = ?", aid)
                if row and not _one(db, "SELECT 1 FROM action_steps WHERE entity = 'account' AND entity_id = ?", aid):
                    try:
                        db.execute("DELETE FROM accounts WHERE id = ?", (aid,))
                    except sqlite3.IntegrityError:
                        pass                                # something is in it by now

    def _save_trade(self, db, t):
        wallet = self._account(db, t["account"]) if t.get("account") else self._wallet_by_name(db)
        db.execute("INSERT INTO assets (id, code, name) VALUES (?, ?, ?) ON CONFLICT (code) DO UPDATE SET name = excluded.name",
                   (_new_id(), t["asset"], t["name"]))
        asset, = _one(db, "SELECT id FROM assets WHERE code = ?", t["asset"])
        day, time = _split_date(t["date"])
        row = dict(asset_id=asset, side=t["side"], date=day, time=time, shares_e8=minor(t["shares"], 8), price_e8=minor(abs(t["price"]), 8),
                   amount_minor=minor(t["amount"]), fee_minor=minor(t["fee"]), tax_minor=minor(t["tax"]))
        found = _one(db, "SELECT id FROM trades WHERE account_id = ? AND broker_ref = ?", wallet, t["id"])
        if not found:           # the bank gives a reference to one trade only: seen before in another account, that account was a mistake
            found = _one(db, "SELECT id FROM trades WHERE broker_ref = ? AND NOT EXISTS (SELECT 1 FROM movements m WHERE m.trade_id = trades.id "
                             "AND m.deleted_at IS NULL)", t["id"])
            if found:
                row.update(account_id=wallet, line_id=None)
        if found:                                           # a purchase cost typed by the user stays
            _update(db, "trades", "id", found["id"], **row)
        else:
            _insert(db, "trades", id=_new_id(), account_id=wallet, currency=CURRENCY, broker_ref=t["id"], **row)

    def _wallet_by_name(self, db):
        """For a trade that does not say its account: the one of the only broker there was."""
        for wallet, cash in WALLETS.items():
            self._account(db, cash, create=True)
            return self._account(db, wallet, create=True)

    @staticmethod
    def _budget_now(db, name):
        """The category that has or had this name: a page that was left open may not know that it was renamed or archived."""
        found = _one(db, "SELECT id FROM categories WHERE name = ?", name) or _one(
            db, "SELECT c.id FROM action_steps s JOIN actions a ON a.id = s.action_id JOIN categories c ON c.id = s.entity_id "
                "WHERE s.entity = 'category' AND s.op = 'update' AND a.undone_at IS NULL AND json_extract(s.before, '$.name') = ? ORDER BY a.seq DESC", name)
        return found and found["id"]

    def save_settings(self, settings):
        if settings.keys() - {"budgets", "savings_target"}:
            raise StorageError("unknown setting")
        with self._writing() as db:
            db.execute("DELETE FROM settings WHERE key IN ('budgets', 'savings_target')")
            db.execute("UPDATE categories SET monthly_budget_minor = NULL WHERE archived_at IS NULL")
            if "savings_target" in settings:
                _insert(db, "settings", key="savings_target", value=json.dumps(settings["savings_target"]))
            if "budgets" in settings:       # those of a category that does not exist (yet) wait here
                waiting, done = {}, set()
                known = {c["name"] for c in db.execute("SELECT name FROM categories")}
                for name, amount in sorted(settings["budgets"].items(), key=lambda b: b[0] not in known):       # today's names go first
                    if not _exact(amount, name) >= 0:
                        raise StorageError("a budget cannot be negative")
                    cid = self._budget_now(db, name)
                    if not cid:
                        waiting[name] = amount
                    elif cid not in done:
                        _update(db, "categories", "id", cid, monthly_budget_minor=_exact(amount, name))
                        done.add(cid)
                _insert(db, "settings", key="budgets", value=json.dumps(waiting, ensure_ascii=False))

    def categorize(self, pairs, simulate=False):
        steps = []
        with self._writing(simulate) as db:
            for expense_id, category_id in pairs:
                m = self._stored(db, "expenses", expense_id)
                new = _one(db, "SELECT name FROM categories WHERE id = ? AND archived_at IS NULL", category_id)
                if not new:
                    raise StorageError("the category no longer exists")
                _update(db, "movements", "id", expense_id, category_id=category_id, updated_at=_now())
                steps.append({"op": "updated", "section": "expenses", "id": expense_id, "before": {"category": m["category"] or UNCATEGORIZED},
                              "after": {"category": new["name"]}})
        return Result(steps=steps)

    # ------------------------------------------------------------ lines of the statements
    @staticmethod
    def _find_line(db, account_id, line):
        """(stored line or None, key it has or would have, a different stored line with the same bank reference or None)."""
        same = line.get("raw") and _one(db, "SELECT * FROM statement_lines WHERE account_id = ? AND raw_key = ?", account_id, line["raw"])
        if same:                                # the same row of the file, even if it is read in another way since then
            return same, same["line_key"], None
        get = lambda key: _one(db, "SELECT * FROM statement_lines WHERE account_id = ? AND line_key = ?", account_id, key)
        found, key = get(line["key"]), line["key"]
        if not found or key.startswith("hash:"):
            return found, key, None
        same = {"date": found["date"], "time": found["time"], "amount": found["amount_minor"], "fee": found["fee_minor"],
                "description": found["description"], "balance": found["balance_after_minor"]}
        if content(same) == content(line):
            return found, key, None
        key = f"{key}:{content(line)}"
        return get(key), key, found

    @staticmethod
    def _behind(db, line_id):
        """{part: live movement that comes from this line}."""
        return {r["part"]: r["movement_id"] for r in db.execute("SELECT part, movement_id FROM movement_lines WHERE line_id = ? AND active = 1", (line_id,))}

    def seen_lines(self, lines):
        out, batch = [], {}
        with self._reading() as db:
            removed = {}
            for r in db.execute("SELECT DISTINCT ml.line_id, ml.part FROM actions a JOIN action_steps s ON s.action_id = a.id AND s.entity = 'movement' "
                                "JOIN movement_lines ml ON ml.movement_id = s.entity_id AND ml.active = 0 "
                                "WHERE a.type = 'remove' AND a.undone_at IS NULL"):
                removed.setdefault(r["line_id"], set()).add(r["part"])
            accounts = {a["name"]: a["id"] for a in db.execute("SELECT id, name FROM accounts")}
            for line in lines:
                said = {"key": line["key"], "movements": {}, "changed": None, "repeated": False, "empty": False, "removed": set()}
                found = other = None
                if line["bank"] in accounts:
                    found, said["key"], other = self._find_line(db, accounts[line["bank"]], line)
                if found:
                    said["movements"] = self._behind(db, found["id"])
                    said["removed"] = removed.get(found["id"], set()) - said["movements"].keys()
                    said["empty"] = not (found["amount_minor"] or found["fee_minor"] or line["amount"] or line["fee"])
                earlier = batch.setdefault((line["bank"], line["key"]), line)
                if earlier is not line:                             # only possible with a reference of the bank
                    said["repeated"] = content(earlier) == content(line)
                    if not other and not said["repeated"]:
                        other, said["key"] = {"date": earlier["date"], "amount_minor": earlier["amount"]}, f"{line['key']}:{content(line)}"
                if other and not said["movements"]:
                    said["changed"] = {"date": other["date"], "amount": other["amount_minor"] / 100}
                out.append(said)
            tied = {}
            for r in db.execute("SELECT DISTINCT ml.movement_id, a.name FROM movement_lines ml JOIN statement_lines l ON l.id = ml.line_id "
                                "JOIN accounts a ON a.id = l.account_id WHERE ml.active = 1"):
                tied.setdefault(r["movement_id"], set()).add(r["name"])
        return out, tied

    def _save_statement(self, db, files, statement, action_id=None):
        """The import, its files and their lines. Returns (import id, [(line id, trade id or None)])."""
        import_id = _new_id()
        _insert(db, "imports", id=import_id, at=_now(), source="statement", action_id=action_id)
        file_ids = []
        for f in (statement or {}).get("files") or files:
            file_ids.append(_new_id())
            _insert(db, "statement_files", id=file_ids[-1], import_id=import_id, account_id=self._account(db, f["bank"], create=True),
                    name=f.get("file"), sha256=f.get("sha256"), date_from=f.get("from"), date_to=f.get("to"))
        saved = []
        for line in (statement or {}).get("lines", []):
            account_id = self._account(db, line["bank"], create=True)
            found, key, other = self._find_line(db, account_id, line)
            line_id = found["id"] if found else _new_id()
            if not found:
                _insert(db, "statement_lines", id=line_id, file_id=file_ids[line["file"]], account_id=account_id, row_number=line["row"],
                        line_key=key, date=line["date"], time=line["time"], amount_minor=line["amount"], fee_minor=line["fee"],
                        balance_after_minor=line["balance"], description=line["description"], raw_type=line["raw_type"],
                        counterparty=line["counterparty"], counterparty_iban=line["iban"], mcc=line["mcc"], raw_key=line.get("raw"))
            elif line.get("raw") == found["raw_key"] and line.get("raw") and not self._behind(db, line_id):
                self._read_again(db, found, line)
            trade = self._trade(db, line["trade"]) if line["trade"] else None
            if trade and not other:
                _update(db, "trades", "id", trade["id"], line_id=line_id)
            saved.append((line_id, trade and trade["id"]))
        return import_id, saved

    @staticmethod
    def _read_again(db, stored, line):
        """A row whose import was undone, and now is read in another way: the line says what its movement will say."""
        taken = _one(db, "SELECT 1 FROM statement_lines WHERE account_id = ? AND line_key = ? AND id <> ?", stored["account_id"], line["key"], stored["id"])
        _update(db, "statement_lines", "id", stored["id"], line_key=stored["line_key"] if taken else line["key"], date=line["date"], time=line["time"],
                amount_minor=line["amount"], fee_minor=line["fee"], balance_after_minor=line["balance"], description=line["description"])

    @staticmethod
    def _trade(db, ref):
        return _one(db, "SELECT * FROM trades WHERE broker_ref = ? ORDER BY rowid DESC", ref)

    @staticmethod
    def _entry_lines(plan):
        """A function that gives {"lines", "stored", "fuzzy"} of each entry, in the order of plan["entries"]."""
        known = {eid: list(found) for eid, found in ((plan.get("statement") or {}).get("entries") or {}).items()}
        mine = {id(e): known[e["id"]].pop(0) for e in plan["entries"] if known.get(e["id"])}
        first = {e["id"]: mine.get(id(e)) for e in reversed(plan["entries"])}

        def of(e):
            found = mine.get(id(e))
            if not found and (e.get("trade") or {}).get("role") == "result" and first.get(e.get("group")):
                return {"lines": [[i, "result"] for i, _ in first[e["group"]]["lines"]]}        # its cost was typed in the review
            return found or {"lines": []}
        return of

    def _link(self, db, movement_id, line_id, part, origin="import"):
        """This movement comes from that line. Only one live movement can."""
        other = self._behind(db, line_id).get(part)
        if other == movement_id:
            return
        if other and origin == "import" and db.execute(
                # it was only matched by amount and date, and now you say it is a different movement
                "DELETE FROM movement_lines WHERE movement_id = ? AND line_id = ? AND part = ? AND origin = 'match'", (other, line_id, part)).rowcount:
            other = None
        if other:
            m = self._movement(db, other)
            raise StorageError(f"this bank row is already saved as '{_join_text(m)}' ({m['date']}) - leave it out, or replace or undo that one first")
        _insert(db, "movement_lines", movement_id=movement_id, line_id=line_id, part=part, origin=origin)

    def _link_known(self, db, statement, already, lines):
        """Rows that were already stored without knowing their line: from now on they are recognised for sure."""
        for found in already:
            m = self._movement(db, found["stored"]) if found.get("stored") else None
            if not m or m["deleted_at"]:
                continue
            for i, part in found["lines"]:
                bank = statement["lines"][i]["bank"]
                if not self._behind(db, lines[i][0]).get(part) and (m["kind"] != "transfer" or bank in (m["from_name"], m["to_name"])):
                    self._link(db, m["id"], lines[i][0], part, origin="match")

    def mark_covered(self, files, statement=None):
        with self._writing() as db:
            _, lines = self._save_statement(db, files, statement)
            if statement:               # without a review, what only looks like a stored movement is not tied to it
                self._link_known(db, statement, [f for same in statement["entries"].values() for f in same if not f["fuzzy"]], lines)

    # ------------------------------------------------------------ import
    def commit_import(self, reviewed: ReviewedImport, simulate=False):
        entries = [e for unit in reviewed.units for e in unit]
        try:
            with self._writing(simulate) as db:
                return self._import(db, reviewed, entries)
        except StorageError as ex:
            if not entries:
                raise
            bad = getattr(ex, "entry", None)
            others = f"not saved, because '{bad['description']}' could not be" if bad else str(ex)
            entries.sort(key=lambda e: e is not bad)            # the one to blame goes first
            return Result(failed=[{"id": e["id"], "description": e["description"], "error": str(ex) if e is bad else others} for e in entries])

    def _import(self, db, reviewed, entries):
        plan, action_id = reviewed.plan, None
        spans = [f"{f['bank']} {f['from']} to {f['to']}" for f in plan.get("files", []) if f.get("to")]
        if entries:
            action_id = self._start_action(db, "import", "Statement import", files=spans, total=len(entries))
        import_id, lines = self._save_statement(db, plan.get("files", []), plan.get("statement"), action_id)
        if entries:
            self._learn_banks(db, plan.get("files", []), action_id)
        entry_lines, retired, steps = self._entry_lines(plan), [], []
        before, completed = self._before_starts(db), []
        for e in entries:
            try:
                self._import_entry(db, reviewed, e, entry_lines(e), lines, import_id, action_id, steps, retired, completed)
            except (StorageError, sqlite3.Error) as ex:
                raise _EntryRefused(e, str(ex)) from ex
        chosen = {id(e) for e in entries}
        self._link_known(db, plan.get("statement"), [entry_lines(e) for e in plan["entries"] if e["status"] == "duplicate" and id(e) not in chosen], lines)
        if entries:
            self._learn(db, reviewed, {e["id"]: e for e in entries}, action_id)
            self._keep_starts(db, action_id, before, plan.get("files", []), completed)
            for name, (balance, first, last) in reviewed.balances.items():
                self._start_account(db, action_id, self._account(db, name), None if balance is None else _exact(balance, name), first, last)
        return Result(steps=steps, action_id=action_id, saved=[e["id"] for e in entries], retired=retired)

    def _learn_banks(self, db, files, action_id):
        """An account without a bank that receives a statement: from now on it is one of the accounts of that bank."""
        for f in files:
            row = _one(db, "SELECT * FROM accounts WHERE name = ?", f["bank"]) if f.get("format") else None
            if row and (not row["bank"] or row["bank"] in self._removed_formats(db)):
                _update(db, "accounts", "id", row["id"], bank=f["format"])
                self._add_step(db, action_id, "update", "account", row["id"], {"bank": row["bank"]}, {"bank": f["format"]})

    def _import_entry(self, db, reviewed, e, found, lines, import_id, action_id, steps, retired, completed):
        old = [r for r in reviewed.plan.get("repairs", []) if r["entry_id"] == e["id"] and e["id"] in reviewed.retire_for]
        for i, _ in found["lines"]:                 # a trade that shares its reference with another one waited for your answer
            pending = reviewed.plan["statement"]["trades"].get(reviewed.plan["statement"]["lines"][i]["trade"])
            if pending:
                self._save_trade(db, pending)
                lines[i] = (lines[i][0], self._trade(db, pending["id"])["id"])
        if e["amount"] or not found["lines"]:       # a row of 0.00 leaves its line, but there is no movement in it
            subtype, trade_id = self._meaning(db, e, found, lines)
            mid = self._save_entry(db, e, import_id, subtype, trade_id)
            self._add_step(db, action_id, "create", "movement", mid)
            steps.append(self._created(db, mid))
        for r in old:                               # first out, so that its bank line is free
            m = self._movement(db, r["transfer_id"])
            mine = self._lines_of(db, r["transfer_id"]) if r.get("half") else []
            if not m or not self._archive(db, m["id"]):
                raise StorageError("the old movement it replaces no longer exists")
            self._add_step(db, action_id, "archive", "movement", m["id"])
            section, rec = _record(m)
            steps.append({"op": "archived", "section": section, "record": rec})
            retired.append({"id": e["id"], "retired": r["transfer"]})
            if r.get("half"):
                completed.append((m["id"], mid))
            for line in mine:                       # the row of the other bank is still behind it
                self._link(db, mid, line["line_id"], line["part"], line["origin"])
        if e["amount"]:
            for i, part in found["lines"]:
                self._link(db, mid, lines[i][0], part)

    # ------------------------------------------------------------ opening balances
    # The opening balance is the money that the account had before the first day of its statements. The statement says how much there is at its
    # end, so the rest is a subtraction. If an older one comes later, what it brings was already inside: the opening balance goes back by that much.
    @staticmethod
    def _sum_of(db, account_id, day, inclusive=True):
        """Cents that entered or left the account until that day."""
        return _one(db, "SELECT COALESCE(SUM(CASE WHEN to_account_id = ?1 THEN amount_minor ELSE 0 END - CASE WHEN from_account_id = ?1 THEN amount_minor ELSE 0 END), 0) "
                        f"FROM movements WHERE deleted_at IS NULL AND ?1 IN (from_account_id, to_account_id) AND date {'<=' if inclusive else '<'} ?2", account_id, day)[0]

    def _before_starts(self, db):
        """{account id: (its start, cents of what it has from before it)}, to see what a change adds there."""
        found = {r["key"][len(START):]: json.loads(r["value"]) for r in db.execute("SELECT key, value FROM settings WHERE key LIKE ?", (START + "%",))}
        return {aid: (s, self._sum_of(db, aid, s["from"], inclusive=False)) for aid, s in found.items() if s and s["known"]}

    def _keep_starts(self, db, action_id, before, files=(), completed=()):
        """`completed`: [(half of a transfer, whole transfer in its place)]. The account of the half had already counted it, maybe with another day."""
        def counted(aid, day):
            before_day = lambda mid: _one(db, "SELECT COALESCE(SUM(CASE WHEN to_account_id = ?1 THEN amount_minor ELSE -amount_minor END), 0) FROM movements "
                                              "WHERE id = ?2 AND ?1 IN (from_account_id, to_account_id) AND date < ?3", aid, mid, day)[0]
            has = lambda mid: _one(db, "SELECT 1 FROM movements WHERE id = ? AND ? IN (from_account_id, to_account_id)", mid, aid)
            return sum(before_day(new) - before_day(old) for old, new in completed if has(old))
        for aid, (start, had) in before.items():
            row = _one(db, "SELECT name, opening_balance_minor AS opening FROM accounts WHERE id = ?", aid)
            if not row:
                continue
            more = self._sum_of(db, aid, start["from"], inclusive=False) - had - counted(aid, start["from"])
            if more:
                self._change_opening(db, action_id, aid, row["opening"] - more)
            first = min([start["from"], *(f["from"] for f in files if f.get("bank") == row["name"] and f.get("from"))])
            self._change_setting(db, action_id, START + aid, dict(start, **{"from": first}), None)

    def _change_opening(self, db, action_id, account_id, cents):
        was = _one(db, "SELECT opening_balance_minor FROM accounts WHERE id = ?", account_id)[0]
        if was != cents:
            _update(db, "accounts", "id", account_id, opening_balance_minor=cents)
            self._add_step(db, action_id, "update", "account", account_id, {"opening_balance_minor": was}, {"opening_balance_minor": cents})

    def _start_account(self, db, action_id, account_id, balance, first, last):
        if balance is not None:
            self._change_opening(db, action_id, account_id, balance - self._sum_of(db, account_id, last))
        self._change_setting(db, action_id, START + account_id, {"from": first, "known": balance is not None}, None)

    def starts(self):
        with self._reading() as db:
            out = {}
            for a in db.execute("SELECT a.id, a.name, a.opening_balance_minor AS opening, s.value AS start, "
                                "EXISTS (SELECT 1 FROM movements m JOIN imports i ON i.id = m.import_id WHERE i.source <> 'statement' AND a.id IN (m.from_account_id, m.to_account_id)) AS old "
                                "FROM accounts a LEFT JOIN settings s ON s.key = ? || a.id WHERE a.type NOT IN ('cash', 'investment') ORDER BY a.rowid", (START,)).fetchall():
                start = json.loads(a["start"]) if a["start"] else None
                if start and (start["known"] or not a["opening"]):
                    out[a["name"]] = start
                elif not start and not a["opening"] and not a["old"] and not self._has_live_lines(db, a["id"]):
                    out[a["name"]] = None
            return out

    @staticmethod
    def _has_live_lines(db, account_id):
        return bool(_one(db, "SELECT 1 FROM statement_lines l JOIN movement_lines ml ON ml.line_id = l.id AND ml.active = 1 WHERE l.account_id = ? LIMIT 1", account_id))

    def set_balance(self, account_id, amount, day, request=None, simulate=False):
        with self._writing(simulate) as db:
            row = self._active(db, "accounts", account_id)
            action_id = self._start_action(db, "account", row["name"], request, what="Balance corrected")
            first = _one(db, "SELECT MIN(date) FROM movements WHERE deleted_at IS NULL AND ? IN (from_account_id, to_account_id)", account_id)[0]
            self._change_opening(db, action_id, account_id, _exact(amount, row["name"]) - self._sum_of(db, account_id, day))
            if not _one(db, "SELECT 1 FROM action_steps WHERE action_id = ?", action_id):
                db.execute("DELETE FROM actions WHERE id = ?", (action_id,))
                action_id = None                        # it already said that
            start = self._setting(db, START + account_id)
            if start and not start["known"]:
                self._put_setting(db, START + account_id, {"from": min(first or day, day), "known": True})
            return self._named_result(db, action_id, account_id) if action_id else Result()

    @staticmethod
    def _lines_of(db, movement_id):
        return db.execute("SELECT line_id, part, origin FROM movement_lines WHERE movement_id = ? AND active = 1", (movement_id,)).fetchall()

    def _created(self, db, mid):
        section, rec = _record(self._movement(db, mid))
        return {"op": "created", "section": section, "record": rec}

    def _meaning(self, db, e, found, lines):
        """(subtype, trade id) of an imported entry: which half of which trade it is."""
        part = found["lines"][0][1] if found["lines"] else None
        role = (e.get("trade") or {}).get("role")
        trade_id = lines[found["lines"][0][0]][1] if found["lines"] else None
        if role and not found["lines"]:
            trade = self._trade(db, e["trade"]["id"])
            trade_id = trade and trade["id"]
        if role == "result":
            return "realized_result", trade_id
        if part in ("fee", "tax") and e["kind"] == "expense":
            return part, trade_id
        if role == "sale":
            return "sale", trade_id
        return ("purchase", trade_id) if trade_id and e["kind"] == "transfer" else (None, None)

    def _learn(self, db, reviewed, saved, action_id):
        """Costs, accounts and answers of what went in, each one with its step so that undo can forget it."""
        step = lambda *a, **kw: self._add_step(db, action_id, *a, **kw)
        for ref in sorted({e["trade"]["id"] for e in saved.values() if e.get("trade")} & reviewed.costs.keys()):
            trade = self._trade(db, ref)
            if trade:
                new = _exact(reviewed.costs[ref], "purchase cost")
                _update(db, "trades", "id", trade["id"], manual_cost_minor=new)
                step("update", "trade", trade["id"], {"manual_cost_minor": trade["manual_cost_minor"]}, {"manual_cost_minor": new})
        for iban, name in (reviewed.plan.get("learn_ibans") or {}).items():
            self._learn_identifier(db, step, "iban", iban, name)
        for eid, person, kind in reviewed.people:
            if eid not in saved:
                continue
            old = _one(db, "SELECT incoming_as FROM people WHERE name_key = ?", person)
            db.execute("INSERT INTO people (name_key, label, incoming_as) VALUES (?, ?, ?) "
                       "ON CONFLICT (name_key) DO UPDATE SET incoming_as = excluded.incoming_as", (person, saved[eid].get("person") or person, kind))
            if old is None or old["incoming_as"] != kind:
                step("update", "person", person, {"incoming_as": old and old["incoming_as"]}, {"incoming_as": kind})
        for eid, hint in reviewed.hints:
            if eid not in saved:
                continue
            if hint.get("card"):                # which card it was says more than the text
                self._learn_identifier(db, step, "card_last4", hint["card"], hint["account"])
                continue
            rid = _new_id()
            # the first answer for a text is the one that counts, as always
            if db.execute("INSERT INTO rules (id, account_id, direction, applies_to, match, pattern, result, counter_account_id, origin) "
                          "VALUES (?, ?, ?, 'own_transfer', 'exact', ?, 'transfer', ?, 'learned') ON CONFLICT DO NOTHING",
                          (rid, self._account(db, hint["source"]), hint["direction"], hint["description"],
                           self._account(db, hint["account"]))).rowcount:
                step("create", "rule", rid)

    def _learn_identifier(self, db, step, kind, value, name):
        account_id = self._account(db, name)
        if db.execute("INSERT INTO account_identifiers (kind, value, account_id, origin) VALUES (?, ?, ?, 'learned') "
                      "ON CONFLICT DO NOTHING", (kind, value, account_id)).rowcount:
            step("create", "account_identifier", f"{kind}:{value}", after={"account_id": account_id})

    # ------------------------------------------------------------ clean-up and edits
    def confirm_income(self, income_id, simulate=False):
        with self._writing(simulate) as db:
            m = self._stored(db, "incomes", income_id)
            action_id = self._start_action(db, "keep", _join_text(m), total=_money(m["amount_minor"]))
            _update(db, "movements", "id", income_id, income_confirmed=1, updated_at=_now())
            self._add_step(db, action_id, "update", "movement", income_id, {"income_confirmed": m["income_confirmed"]}, {"income_confirmed": 1})
        return Result(action_id=action_id)

    def replace_income(self, income_id, entry, simulate=False):
        with self._writing(simulate) as db:
            old = self._stored(db, "incomes", income_id)
            action_id = self._start_action(db, "refund", _join_text(old), total=_money(old["amount_minor"]))
            mine = self._lines_of(db, income_id)
            self._archive(db, income_id)
            self._add_step(db, action_id, "archive", "movement", income_id)
            mid = self._save_entry(db, dict(entry, date=_join_date(old["date"], old["time"])), old["import_id"])
            for line in mine:                       # the money is the same, so it comes from the same bank line
                self._link(db, mid, line["line_id"], line["part"], line["origin"])
            self._add_step(db, action_id, "create", "movement", mid)
            section, rec = _record(old)
            return Result(steps=[{"op": "archived", "section": section, "record": rec}, self._created(db, mid)], action_id=action_id)

    def edit(self, section, movement_id, fields, simulate=False):
        with self._writing(simulate) as db:
            m = self._stored(db, section, movement_id)
            new = {}
            if "text" in fields:
                description, note, money_back = _split_text(fields["text"], m["kind"] == "expense" and m["amount_minor"] < 0)
                new.update(description=description, note=note, subtype=money_back or (None if m["subtype"] in PREFIX else m["subtype"]))
            if "category" in fields:
                new["category_id"] = self._category(db, fields["category"])
            action_id = self._start_action(db, "edit", original_description(fields.get("text", _join_text(m))))
            _update(db, "movements", "id", movement_id, updated_at=_now(), **new)
            self._add_step(db, action_id, "update", "movement", movement_id, {k: m[k] for k in new}, new)
            now = self._movement(db, movement_id)
            step = self._step(_one(db, "SELECT * FROM action_steps WHERE action_id = ?", action_id), now, self._category_names(db))
            return Result(steps=[step], action_id=action_id, record=_record(now)[1])

    # ------------------------------------------------------------ by hand
    def already_done(self, request):
        with self._reading() as db:
            a = _one(db, "SELECT * FROM actions WHERE request_id = ?", request.id)
            if not a:
                return None
            if a["request_digest"] != request.digest:
                raise Refused(f"The first time you pressed Save it did work: '{a['title']}' was saved as it was then. "
                              "Look at it before you save anything else.")
            s = _one(db, "SELECT entity_id FROM action_steps WHERE action_id = ? AND entity = 'movement' ORDER BY position", a["id"])
            m = s and self._movement(db, s["entity_id"])
            return Result(action_id=None if a["undone_at"] else a["id"], record=_record(m)[1] if m else None)

    def add(self, entry, request=None, simulate=False):
        with self._writing(simulate) as db:
            kind = entry["kind"]
            if kind in ("expense", "refund") and entry.get("category"):
                self._category(db, entry["category"])
            action_id = self._start_action(db, "add", entry["description"], request, total=entry["amount"])
            mid = self._save_entry(db, entry)
            if kind == "transfer" and entry.get("note"):    # an import has no notes in its transfers
                _update(db, "movements", "id", mid, note=split_note(stored_description(entry))[1])
            self._add_step(db, action_id, "create", "movement", mid)
            step = self._created(db, mid)
            return Result(steps=[step], action_id=action_id, record=step["record"])

    def open_transfers(self):
        with self._reading() as db:             # the ones of old data that never had it (Notion, a ZIP) are not waiting for anything
            return _one(db, "SELECT COUNT(*) FROM movements m JOIN imports i ON i.id = m.import_id WHERE i.source = 'statement' AND m.kind = 'transfer' "
                            "AND m.deleted_at IS NULL AND (m.from_account_id IS NULL) <> (m.to_account_id IS NULL)")[0]

    def complete_transfer(self, movement_id, account_id, request=None, simulate=False):
        with self._writing(simulate) as db, self._archived_accounts_stay(db):
            m = self._half(db, movement_id)
            name = self._active(db, "accounts", account_id)["name"]
            src, dst = m["from_name"] or name, m["to_name"] or name
            action_id = self._start_action(db, "edit", _join_text(m), request, what=f"Transfer between {src} and {dst}")
            before = self._before_starts(db)
            steps = self._fill_half(db, action_id, m, name)
            self._keep_starts(db, action_id, before)
            return Result(steps=steps, action_id=action_id, record=steps[-1]["record"])

    def _half(self, db, movement_id):
        m = self._stored(db, "transfers", movement_id)
        if bool(m["from_name"]) == bool(m["to_name"]):
            raise Refused("This transfer already has its two accounts.")
        return m

    def _fill_half(self, db, action_id, m, name) -> list:
        src, dst = m["from_name"] or name, m["to_name"] or name
        if src == dst:
            raise Refused("The money leaves and enters the same account. Choose another one.")
        mine = self._lines_of(db, m["id"])
        self._archive(db, m["id"])
        self._add_step(db, action_id, "archive", "movement", m["id"])
        mid = self._save_entry(db, {"kind": "transfer", "description": m["description"], "amount": m["amount_minor"] / 100, "date": _join_date(m["date"], m["time"]),
                                    "from": src, "to": dst}, m["import_id"])
        _update(db, "movements", "id", mid, note=m["note"])
        for line in mine:
            self._link(db, mid, line["line_id"], line["part"], line["origin"])
        self._add_step(db, action_id, "create", "movement", mid)
        section, rec = _record(m)
        return [{"op": "archived", "section": section, "record": rec}, self._created(db, mid)]

    def place_transfers(self, ids, account_id, name="", value=None, day="", request=None, simulate=False):
        with self._writing(simulate) as db, self._archived_accounts_stay(db):
            halves = [self._half(db, i) for i in ids]
            if account_id:
                name = self._active(db, "accounts", account_id)["name"]
            else:
                other = self._with_name(db, "accounts", name)
                if other:
                    raise Refused(f"There is already an account called '{other['name']}'. Choose it in the list" + (", after bringing it back from the archive." if other["archived_at"] else "."))
            action_id = self._start_action(db, "edit", name, request, what=f"{len(halves)} transfer{'' if len(halves) == 1 else 's'} with {name}")
            if not account_id:
                account_id = self._create_account(db, name, "investment")
                self._add_step(db, action_id, "create", "account", account_id)
            before = self._before_starts(db)
            steps = [s for m in halves for s in self._fill_half(db, action_id, m, name)]
            self._keep_starts(db, action_id, before)
            if value is not None:
                self._change_opening(db, action_id, account_id, _exact(value, name) - self._sum_of(db, account_id, day))
            return Result(steps=steps, action_id=action_id)

    @contextmanager
    def _archived_accounts_stay(self, db):
        """Money cannot move in an account that is not on the screen: nobody would see it."""
        now = lambda: {r["id"]: r for r in db.execute("SELECT a.id, a.name, b.balance_minor FROM accounts a JOIN account_balances b "
                                                      "ON b.account_id = a.id WHERE a.archived_at IS NOT NULL")}
        before = now()
        yield
        for aid, a in now().items():
            if aid in before and before[aid]["balance_minor"] != a["balance_minor"]:
                raise Refused(f"This would change the balance of '{a['name']}', which is archived. Bring that account back first.")

    def _together(self, db, m):
        """The movements that have to go with this one, itself included: what the bank charged in the same row."""
        rows = lambda where, *args: db.execute("SELECT m.*, i.source, f.type AS from_type, t.type AS to_type FROM movements m "
                                               "LEFT JOIN imports i ON i.id = m.import_id LEFT JOIN accounts f ON f.id = m.from_account_id "
                                               "LEFT JOIN accounts t ON t.id = m.to_account_id WHERE m.deleted_at IS NULL AND " + where, args).fetchall()
        group = {r["id"]: r for r in rows("(m.id = ? OR m.id IN (SELECT o.movement_id FROM movement_lines mine JOIN movement_lines o ON o.line_id = mine.line_id "
                                          "AND o.active = 1 WHERE mine.movement_id = ? AND mine.active = 1))", m["id"], m["id"])}
        me = group[m["id"]]
        if me["import_id"]:                     # what came from Notion has no rows: the text says what a fee is for
            text = me["description"]
            day = rows("m.import_id IS NOT NULL AND m.date = ?", me["date"])
            touches = lambda a, b: {a["from_account_id"], a["to_account_id"]} & {b["from_account_id"], b["to_account_id"]} - {None}
            named = lambda *texts: [r for r in day if r["description"] in texts and touches(r, me)]
            fee_of = next((text[len(p):] for p in FEES if text.startswith(p)), None)
            if fee_of:
                mains = named(fee_of, f"Buy {fee_of}", f"Sell {fee_of}")
                found = mains if len(mains) == len(named(text)) == 1 else [r for r in mains if self._is_trade(r)]
            else:
                found = [r for p in FEES if len(named(p + text)) == len(named(text)) == 1 for r in named(p + text)]
            group.update({r["id"]: r for r in found})
        trade = next((r for r in group.values() if self._is_trade(r)), None)
        if trade:
            how = "To take it back, undo the import that added it." if me["source"] == "statement" \
                else "It came like this from your old data." if me["source"] else ""
            raise Refused(f"'{trade['description']}' is part of an investment. Without it, what you own and the balance of its accounts would be wrong, "
                          f"so it cannot be removed on its own. {how}".strip())
        return list(group.values())

    @staticmethod
    def _is_trade(r):
        return bool(r["trade_id"] or r["subtype"] in ("purchase", "sale", "realized_result") or (
            r["import_id"] and "investment" in (r["from_type"], r["to_type"]) and _TRADE_TEXT.match(r["description"])))

    def remove(self, section, movement_id, request=None, sure=False, simulate=False):
        with self._writing(simulate) as db, self._archived_accounts_stay(db):
            m = self._stored(db, section, movement_id)
            group = [self._movement(db, r["id"]) for r in self._together(db, m)]
            others = [r for r in group if r["id"] != movement_id]
            if others and not sure:
                also = ", ".join(f"'{_join_text(r)}' ({_euros(abs(r['amount_minor']))})" for r in others)
                raise NeedsConfirmation(f"The bank charged this together with {also}. Both go away, or the balance would be wrong. Remove them?")
            action_id = self._start_action(db, "remove", _join_text(m), request, total=_money(abs(m["amount_minor"])))
            steps = []
            for r in [m, *others]:
                self._archive(db, r["id"])
                self._add_step(db, action_id, "archive", "movement", r["id"])
                section, rec = _record(r)
                steps.append({"op": "archived", "section": section, "record": rec})
            return Result(steps=steps, action_id=action_id)

    # ------------------------------------------------------------ categories and accounts by hand
    @staticmethod
    def _with_name(db, table, name, but=None):
        """Another one with the same name, whatever its capitals: two that look the same could not be told apart."""
        return next((r for r in db.execute(f"SELECT * FROM {table}") if _same_name(r["name"]) == _same_name(name) and r["id"] != but), None)

    @staticmethod
    def _active(db, table, rid):
        found = _one(db, f"SELECT * FROM {table} WHERE id = ?", rid)
        if not found or found["archived_at"]:
            raise Refused(f"This {WORD.get(TABLES[table], TABLES[table])} {'is archived' if found else 'no longer exists'}.")
        return found

    def _change_named(self, db, table, row, new, title, what, request):
        """Update a category or an account, with its line in the history. Nothing if it is already like that."""
        new = {k: v for k, v in new.items() if row[k] != v}
        if not new:
            return Result()
        action_id = self._start_action(db, TABLES[table], title, request, what=what)
        _update(db, table, "id", row["id"], **new)
        self._add_step(db, action_id, "update", TABLES[table], row["id"], {k: row[k] for k in new}, new)
        return self._named_result(db, action_id, row["id"])

    def _named_result(self, db, action_id, record_id):
        steps, rows = db.execute("SELECT * FROM action_steps WHERE action_id = ? ORDER BY position", (action_id,)).fetchall(), self._named_rows(db)
        entity = steps[0]["entity"] if steps[0]["entity"] in ("category", "category_group") else "account"
        return Result(steps=[self._named_step(s, rows) for s in steps], action_id=action_id, record=_named(entity, rows[entity][record_id]))

    @staticmethod
    def _adopt_budget(db, category_id, name):
        """A budget typed before the category had this name (see save_settings) is for it, unless it has one."""
        kept = _one(db, "SELECT value FROM settings WHERE key = 'budgets'")
        waiting = json.loads(kept["value"]) if kept else {}
        if name in waiting:
            amount = waiting.pop(name)
            db.execute("UPDATE settings SET value = ? WHERE key = 'budgets'", (json.dumps(waiting, ensure_ascii=False),))
            db.execute("UPDATE categories SET monthly_budget_minor = ? WHERE id = ? AND monthly_budget_minor IS NULL", (_exact(amount, name), category_id))

    def save_category(self, category_id, name, request=None, simulate=False, about=None):
        about = dict(about or {})
        with self._writing(simulate) as db:
            if about.get("group_id"):
                self._active(db, "category_groups", about["group_id"])
            if _same_name(name) == _same_name(UNCATEGORIZED):
                raise Refused(f"'{UNCATEGORIZED}' is what has no category, so it cannot be the name of one.")
            other = self._with_name(db, "categories", name, but=category_id)
            if category_id:
                row = self._active(db, "categories", category_id)
                if other:
                    raise Refused(f"There is already {'an archived' if other['archived_at'] else 'a'} category called '{other['name']}'.")
                if (about.get("color"), about.get("icon")) == self._look_of(row):
                    del about["color"], about["icon"]       # the form says how it is seen, and it is the same
                new = {"name": name, **about}
                if row["name"] != name:                     # it goes on looking the same with another name
                    new = {**dict(zip(("color", "icon"), self._look_of(row))), **new}
                if row["name"] == LOSS_CATEGORY and not _one(db, "SELECT 1 FROM categories WHERE role = 'investment_loss'"):
                    if row["name"] != name:
                        new["role"] = "investment_loss"     # losses go on being saved here
                if new.get("group_id", row["group_id"]) != row["group_id"]:
                    new["position"] = self._last_place(db, new["group_id"])
                done = self._change_named(db, "categories", row, new, name, f"Renamed from {row['name']}" if row["name"] != name else "Category changed", request)
                self._adopt_budget(db, category_id, name)
                return done
            if other and not other["archived_at"]:
                raise Refused(f"There is already a category called '{other['name']}'.")
            if other:
                return self._change_named(db, "categories", other, {"archived_at": None, **about}, other["name"], "Category brought back", request)
            action_id = self._start_action(db, "category", name, request, what="New category")
            cid = self._create_category(db, action_id, name, about)
            return self._named_result(db, action_id, cid)

    def save_account(self, account_id, fields, request=None, simulate=False):
        with self._writing(simulate) as db:
            name = fields["name"]
            opening = _exact(fields["opening_balance"], name)
            other = self._with_name(db, "accounts", name, but=account_id)
            if other:
                raise Refused(f"There is already an account called '{other['name']}'" + (
                    ", and it is archived. Bring it back, or choose another name." if other["archived_at"] else "."))
            row = self._active(db, "accounts", account_id) if account_id else None
            kind = fields.get("type") or (row["type"] if row else "other")
            new = {"name": name, "type": kind, "bank": self._bank_of(db, row, kind, name, fields), "cash_account_id": self._paid_from(db, row, kind, fields),
                   "opening_balance_minor": opening}
            changed = {k: v for k, v in new.items() if not row or row[k] != v}
            if row:
                what = f"Renamed from {row['name']}" if "name" in changed else "Opening balance changed" if "opening_balance_minor" in changed else "Account changed"
            else:
                what = "New account"
            action_id = self._start_action(db, "account", name, request, what=what)
            if row:
                aid = row["id"]
                if changed:
                    _update(db, "accounts", "id", aid, **changed)
                    self._add_step(db, action_id, "update", "account", aid, {k: row[k] for k in changed}, changed)
            else:
                aid = self._create_account(db, name, kind, new["bank"], new["cash_account_id"])
                _update(db, "accounts", "id", aid, opening_balance_minor=opening)
                self._add_step(db, action_id, "create", "account", aid)
            for field, id_kind in (("ibans", "iban"), ("cards", "card_last4")):
                if field in fields:
                    self._save_identifiers(db, action_id, aid, name, id_kind, fields[field])
            if not _one(db, "SELECT 1 FROM action_steps WHERE action_id = ?", action_id):
                db.execute("DELETE FROM actions WHERE id = ?", (action_id,))
                return Result()
            return self._named_result(db, action_id, aid)

    def _bank_of(self, db, row, kind, name, fields):
        """The format of its statements, or None. Without saying it, the one it has, or the one of the bank it is called after."""
        had = row and row["bank"]
        if had in self._removed_formats(db):            # on the screen it has none. It stays, in case the format is brought back
            if not fields.get("bank"):
                return had if kind not in NOT_FOR_STATEMENTS else None
            had = None
        taught = {f["id"]: f["name"] for f in db.execute("SELECT id, name FROM statement_formats WHERE removed_at IS NULL")}
        names = {**{r.key: r.name for r in READERS.values()}, **taught}
        bank = fields["bank"] if "bank" in fields else had if row else next((k for k, n in names.items() if _same_name(n) == _same_name(name)), None)
        if bank and kind in NOT_FOR_STATEMENTS:
            if "bank" in fields or had:
                raise Refused("Statements go to the account that the money leaves from, so this type cannot have a bank. Choose another type, or no bank.")
            return None
        if bank != had and bank not in (None, *names):
            raise Refused("The app does not know how to read the statements of this bank.")
        if bank and had and bank != had and _one(db, "SELECT 1 FROM statement_lines WHERE account_id = ?", row["id"]):
            raise Refused(f"This account already has statements of {names.get(had, 'another bank')}. Create another account for the ones of this bank.")
        return bank

    def _paid_from(self, db, row, kind, fields):
        """The account that pays what an investment account buys, or None."""
        had = row and row["cash_account_id"]
        cash = fields.get("cash", had) if kind == "investment" else None
        if row and (cash != had or kind != row["type"]) and _one(db, "SELECT 1 FROM trades WHERE account_id = ?", row["id"]) and (had or kind != "investment"):
            payer = had and _one(db, "SELECT name FROM accounts WHERE id = ?", had)
            raise Refused(f"The purchases in this account come from the statements of '{payer['name'] if payer else 'another account'}', so it has to stay as investments paid from it.")
        if cash and cash != had:
            payer = self._active(db, "accounts", cash)
            if payer["type"] == "investment" or (row and payer["id"] == row["id"]):
                raise Refused("Investments are paid from an account with money: choose another one.")
            taken = _one(db, "SELECT name FROM accounts WHERE cash_account_id = ? AND archived_at IS NULL AND id IS NOT ?", cash, row and row["id"])
            if taken and payer["bank"] in READERS and READERS[payer["bank"]].trades:
                raise Refused(f"What '{payer['name']}' buys already goes to '{taken['name']}'.")
        return cash

    def _save_identifiers(self, db, action_id, account_id, name, kind, values):
        """The IBANs or cards of an account are exactly these."""
        what = {"iban": "IBAN", "card_last4": "card"}[kind]
        now = {r["value"]: r for r in db.execute("SELECT * FROM account_identifiers WHERE kind = ? AND account_id = ?", (kind, account_id)).fetchall()}
        for value in now.keys() - set(values):
            db.execute("DELETE FROM account_identifiers WHERE kind = ? AND value = ?", (kind, value))
            self._add_step(db, action_id, "archive", "account_identifier", f"{kind}:{value}", before={"account_id": account_id, "origin": now[value]["origin"]})
        # what rules.json said of an account with this name, or of these numbers, is answered now
        self._stop_waiting(db, action_id, lambda k, value, theirs: k == kind and (theirs == name or value in values))
        for value in [v for v in dict.fromkeys(values) if v not in now]:
            other = _one(db, "SELECT a.name FROM account_identifiers i JOIN accounts a ON a.id = i.account_id WHERE i.kind = ? AND i.value = ?", kind, value)
            if other:
                raise Refused(f"The {what} {value} is already of '{other['name']}'. Take it out of there first.")
            _insert(db, "account_identifiers", kind=kind, value=value, account_id=account_id, origin="user")
            self._add_step(db, action_id, "create", "account_identifier", f"{kind}:{value}", after={"account_id": account_id, "origin": "user"})

    def archive(self, section, record_id, archived, request=None, sure=False, simulate=False):
        with self._writing(simulate) as db:
            entity = TABLES[section]
            row = _one(db, f"SELECT * FROM {section} WHERE id = ?", record_id)
            if not row:
                raise Refused(f"This {entity} no longer exists.")
            if bool(row["archived_at"]) == archived:
                return Result()                         # someone did it before from another device
            if not archived:
                return self._change_named(db, section, row, {"archived_at": None}, row["name"], f"{entity.capitalize()} brought back", request)
            cents = 0 if section == "categories" else _one(db, "SELECT balance_minor FROM account_balances WHERE account_id = ?", record_id)[0]
            if cents and not sure:
                raise NeedsConfirmation(f"'{row['name']}' still has {_euros(cents)}. If you archive it, that money leaves your net worth. "
                                        "To keep it, add a transfer to another account first. Archive it anyway?")
            action_id = self._start_action(db, entity, row["name"], request, what=f"{entity.capitalize()} archived")
            _update(db, section, "id", record_id, archived_at=_now())
            self._add_step(db, action_id, "archive", entity, record_id)
            return self._named_result(db, action_id, record_id)

    # ------------------------------------------------------------ undo
    def undo(self, action_id, simulate=False):
        with self._writing(simulate) as db:
            action = _one(db, "SELECT * FROM actions WHERE id = ?", action_id)
            if not action:
                raise StorageError("This change was not found.")
            if action["undone_at"]:
                raise StorageError("This change was already undone.")
            steps = db.execute("SELECT * FROM action_steps WHERE action_id = ? ORDER BY position DESC", (action_id,)).fetchall()
            moves, names = [s for s in steps if s["entity"] == "movement"], self._category_names(db)
            here = [(s, m) for s in moves if (m := self._movement(db, s["entity_id"]))]
            seen = [] if action["type"] == "keep" else [inverse(self._step(s, m, names)) for s, m in here]
            rows, made = self._named_rows(db), lambda s: action["type"] == "edit" and s["entity"] == "account" and s["op"] == "create"      # it goes when it is empty
            seen += [inverse(self._named_step(s, rows)) for s in steps if self._is_visible(action, s)]
            try:
                # what was created goes first: something archived may need its bank lines back
                with self._archived_accounts_stay(db):
                    for s in steps if action["type"] in ("move", "group") else sorted(steps, key=lambda s: 2 if made(s) else s["op"] != "create"):
                        if action["type"] in ("import", "edit") and s["entity"] == "account" and not made(s):
                            self._undo_columns(db, s, "accounts", "id")
                        elif action["type"] == "move" and s["entity"] == "category" and self._used_since(db, s, action["seq"]):
                            continue                    # you put something else in it since then
                        elif action["type"] in ("rules", "move") and s["entity"] == "movement":
                            self._undo_columns(db, s, "movements", "id")       # a category that you chose since then stays
                        else:
                            getattr(self, "_undo_" + s["entity"])(db, s)
            except (StorageError, sqlite3.Error) as ex:
                raise UndoIncomplete(len(moves), ex) from ex
            _update(db, "actions", "id", action_id, undone_at=_now())
        return Result(steps=seen, action_id=action_id)

    def _undo_movement(self, db, s):
        if s["op"] == "create":
            self._archive(db, s["entity_id"])           # already archived counts as undone
        elif s["op"] == "archive":
            taken = _one(db, "SELECT o.movement_id FROM movement_lines mine JOIN movement_lines o ON o.line_id = mine.line_id AND o.part = mine.part "
                             "AND o.active = 1 WHERE mine.movement_id = ? AND o.movement_id <> mine.movement_id", s["entity_id"])
            if taken:
                m = self._movement(db, taken["movement_id"])
                raise Refused(f"its bank row was imported again since then, as '{_join_text(m)}' ({m['date']}). Remove that one first")
            if not _update(db, "movements", "id", s["entity_id"], deleted_at=None, updated_at=_now()):
                raise StorageError("the movement no longer exists")
        else:
            before, after, m = json.loads(s["before"]), json.loads(s["after"]), self._movement(db, s["entity_id"])
            if not m and "income_confirmed" in after:
                return                                  # only a mark on something that is gone
            if not m or (m["deleted_at"] and "income_confirmed" not in after):
                raise StorageError("the movement no longer exists")
            if any(m[k] != v for k, v in after.items()):
                raise StorageError("it was changed again")
            _update(db, "movements", "id", m["id"], updated_at=_now(), **before)

    def _undo_category(self, db, s):
        group = json.loads(s["before"] or "{}").get("group_id")
        gone = group and _one(db, "SELECT name FROM category_groups WHERE id = ? AND archived_at IS NOT NULL", group)
        if gone:
            raise Refused(f"it was in the group '{gone['name']}', which was removed since then. Undo that first")
        self._undo_named(db, "categories", s)

    def _undo_account(self, db, s):
        self._undo_named(db, "accounts", s)

    def _undo_category_group(self, db, s):
        inside = s["op"] == "create" and _one(db, "SELECT g.name FROM category_groups g JOIN categories c ON c.group_id = g.id WHERE g.id = ?", s["entity_id"])
        if inside:
            raise Refused(f"'{inside['name']}' has other categories in it now. Remove the group instead")
        self._undo_named(db, "category_groups", s)

    def _undo_named(self, db, table, s):
        entity, rid = WORD.get(s["entity"], s["entity"]), s["entity_id"]
        row = _one(db, f"SELECT * FROM {table} WHERE id = ?", rid)
        if not row:
            raise Refused(f"the {entity} no longer exists")
        if s["op"] == "archive":
            _update(db, table, "id", rid, archived_at=None)
            return
        if s["op"] == "create":
            if entity == "account" and _one(db, "SELECT 1 FROM movements WHERE deleted_at IS NULL AND ? IN (from_account_id, to_account_id)", rid):
                raise Refused(f"'{row['name']}' already has movements. Archive the account instead")
            try:
                db.execute(f"DELETE FROM {table} WHERE id = ?", (rid,))
            except sqlite3.IntegrityError:              # something still talks about it
                _update(db, table, "id", rid, archived_at=_now())
            return
        before, after = json.loads(s["before"]), json.loads(s["after"])
        if any(row[k] != v for k, v in after.items()):
            raise Refused("it was changed again")
        if "name" in before:
            other = self._with_name(db, table, before["name"], but=rid)
            if other:
                raise Refused(f"there is already another {entity} called '{other['name']}'")
        if before.get("archived_at") and entity == "account" and _one(db, "SELECT balance_minor FROM account_balances WHERE account_id = ?", rid)[0]:
            raise Refused(f"'{row['name']}' has money in it now. Archive the account by hand if that is what you want")
        _update(db, table, "id", rid, **before)

    @staticmethod
    def _undo_columns(db, s, table, key):
        """Back to what it was, unless a later answer changed it: then that one stays."""
        (column, before), = json.loads(s["before"]).items()
        db.execute(f"UPDATE {table} SET {column} = ? WHERE {key} = ? AND {column} IS ?", (before, s["entity_id"], json.loads(s["after"])[column]))

    def _undo_trade(self, db, s):
        self._undo_columns(db, s, "trades", "id")

    @staticmethod
    def _undo_account_identifier(db, s):
        kind, _, value = s["entity_id"].partition(":")
        if s["op"] == "create":
            after = json.loads(s["after"])
            db.execute("DELETE FROM account_identifiers WHERE kind = ? AND value = ? AND account_id = ? AND origin = ?",
                       (kind, value, after["account_id"], after.get("origin", "learned")))
            return
        other = _one(db, "SELECT a.name FROM account_identifiers i JOIN accounts a ON a.id = i.account_id WHERE i.kind = ? AND i.value = ?", kind, value)
        if other:
            raise Refused(f"{value} is of '{other['name']}' now")
        _insert(db, "account_identifiers", kind=kind, value=value, **json.loads(s["before"]))
