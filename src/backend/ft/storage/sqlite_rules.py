"""The rules and what the app has learned, in the database: read them, change them, and bring once the ones of rules.json.
The database is in ft/migrations.

In the table `rules` there are three kinds of rows:

  bank IS NULL, origin 'user'       written in the app. ft/user_rules.py applies them, in their order
  bank IS NOT NULL                  brought from rules.json, or the one that the app comes with. The reader of that bank applies them
  origin 'learned'                  an answer with "remember"
"""
import hashlib
import json
import re

from ..backup import BackupError, make_backup
from ..rules import read_own_rules, with_learned
from ..rules_file import DAYS, read as read_file, why_not
from ..user_rules import DIRECTION, MATCHES, RESULTS, first, fits, plain
from ..util import norm
from .base import Refused, Result, StorageError
from .sql import _insert, _new_id, _now, _one, _update

FILE, WAITING, NAMES, WINDOW, REVOLUT_FEES, ORDER = "rules_file", "identifiers_waiting", "own_names", "match_window_days", "revolut_fees", "rules_order"
SHOWN = 60                                          # movements in a preview
_RULES = """SELECT r.*, s.name AS source, s.archived_at AS source_away, c.name AS counter, c.archived_at AS counter_away, k.name AS category,
                   k.archived_at AS category_away FROM rules r LEFT JOIN accounts s ON s.id = r.account_id LEFT JOIN accounts c ON c.id = r.counter_account_id
            LEFT JOIN categories k ON k.id = r.category_id """
_MINE = "r.bank IS NULL AND r.origin = 'user'"
GONE = "This rule no longer exists. Reload the page."


def _digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _title(r, to, category):
    """'holidays' → Transfer with Savings"""
    what = RESULTS[r["result"]]
    if r["result"] == "transfer":
        what = f"Transfer with {to}" if to else what
    elif category:
        what = category if r["result"] == "expense" else f"{what} in {category}"
    return f"“{r['pattern']}” → {what}"


def rule_step(s, rows):
    """A stored step about a rule, a person or a setting, for the history and the simulations."""
    def told(text):
        kept = json.loads(text) if text else None
        if kept is None:
            return None
        if s["entity"] == "rule":
            name = lambda entity, i: rows[entity][i]["name"] if i in rows[entity] else None
            return _title(kept, name("account", kept["counter_account_id"]) or kept["counter_name"], name("category", kept["category_id"])) + (
                "" if kept["enabled"] else " (off)")
        if s["entity"] == "person":
            return f"{kept['label']}: {kept['written'] or 'answer'}{', ' + RESULTS[kept['incoming_as']].lower() if kept['incoming_as'] else ''}"
        return f"{s['entity_id']}: {json.dumps(kept['value'], ensure_ascii=False)}"
    before, after = told(s["before"]), told(s["after"])
    rid = f"{s['entity']}:{s['entity_id']}"
    if s["op"] == "update":
        return {"op": "updated", "section": "rules", "id": rid, "before": {"rule": before}, "after": {"rule": after}}
    return {"op": {"create": "created", "archive": "archived"}[s["op"]], "section": "rules", "record": {"id": rid, "rule": after or before}}


class RulesPart:
    # ------------------------------------------------------------ small pieces
    @staticmethod
    def _setting(db, key, default=None):
        row = _one(db, "SELECT value FROM settings WHERE key = ?", key)
        return json.loads(row["value"]) if row else default

    @staticmethod
    def _put_setting(db, key, value):
        db.execute("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value", (key, json.dumps(value, ensure_ascii=False)))

    def _change_setting(self, db, action_id, key, value, default):
        """With its step in the history. Nothing if it is already like that."""
        now = self._setting(db, key, default)
        if now != value:
            self._put_setting(db, key, value)
            self._add_step(db, action_id, "update", "setting", key, {"value": now}, {"value": value})

    @staticmethod
    def _row(db, table, key, value):
        found = _one(db, f"SELECT * FROM {table} WHERE {key} = ?", value)
        return dict(found) if found else None

    def _rules_result(self, db, action_id):
        """What an action about rules did, or nothing: then it is not in the history either."""
        steps = db.execute("SELECT * FROM action_steps WHERE action_id = ? ORDER BY position", (action_id,)).fetchall()
        if not steps:
            db.execute("DELETE FROM actions WHERE id = ?", (action_id,))
            return Result()
        rows, names = self._named_rows(db), self._category_names(db)
        return Result(action_id=action_id, steps=[self._step(s, self._movement(db, s["entity_id"]), names) if s["entity"] == "movement"
                                                  else self._named_step(s, rows) for s in steps])

    # ------------------------------------------------------------ what rules.json said, once
    def _bring_at_start(self, copied):
        """An app that does not start would be worse than one that says what is wrong when it needs the rules."""
        try:
            self._bring_file(copied)
        except (StorageError, BackupError) as ex:
            print(f"WARNING: rules.json was not read: {ex}", flush=True)

    def _file_state(self):
        with self._reading() as db:
            return self._setting(db, FILE)

    def _bring_file(self, copied=False):
        """The first time that there is a rules.json, what it says goes into the database, after a safety copy. All in one transaction with the
        note of having done it, so it is done once. The file is only read."""
        if self._file_state():
            return
        raw = read_own_rules(self._dir)
        if raw is None:
            return
        found = read_file(raw)
        if not copied:
            with self._lock:
                make_backup(self._dir, "rules")
        with self._writing() as db:
            if self._setting(db, FILE):
                return                              # another request did it meanwhile
            from ..notion_import.build import mark, replaceable         # (that module builds on the storage)
            unused = replaceable(db)
            self._add_from_file(db, found)
            self._put_setting(db, FILE, {"sha256": _digest(raw), "at": _now(), "state": "read", "left": found.left})
            if unused:                              # reading its own rules is not using the database: the migration can still be repeated
                mark(db, _now())

    def _add_from_file(self, db, found):
        """The first time the file wins over what was learned, as it always did."""
        renamed = self._new_names(db)
        now = lambda name: renamed.get(name, name)
        accounts = {a["name"]: a["id"] for a in db.execute("SELECT id, name FROM accounts")}
        if found.names:
            self._put_setting(db, NAMES, list(dict.fromkeys([*found.names, *self._setting(db, NAMES, [])])))
        if found.days != DAYS:
            self._put_setting(db, WINDOW, found.days)
        if not found.fees:
            self._put_setting(db, REVOLUT_FEES, False)
        waiting = []
        for kind, value, name in found.identifiers:
            if now(name) in accounts:
                db.execute("INSERT INTO account_identifiers (kind, value, account_id, origin) VALUES (?, ?, ?, 'user') ON CONFLICT (kind, value) "
                           "DO UPDATE SET account_id = excluded.account_id, origin = 'user'", (kind, value, accounts[now(name)]))
            else:
                waiting.append([kind, value, name])
        if waiting:
            self._put_setting(db, WAITING, waiting)
        for written, label in found.people:
            db.execute("INSERT INTO people (name_key, label, written) VALUES (?, ?, ?) ON CONFLICT (name_key) DO UPDATE SET label = excluded.label, "
                       "written = excluded.written", (norm(written), label, written))
        ours = {(r["bank"], r["match"], r["pattern"]) for r in db.execute("SELECT * FROM rules WHERE origin = 'default'")}
        db.execute("DELETE FROM rules WHERE origin = 'default'")
        for n, r in enumerate(found.rules):
            self._insert_file_rule(db, r, n, accounts, now, "default" if (r["bank"], r["match"], r["pattern"]) in ours else "user")

    @staticmethod
    def _insert_file_rule(db, r, priority, accounts, now, origin="user"):
        r, name, rid = dict(r), r["account"] and now(r["account"]), _new_id()
        r.pop("account")
        _insert(db, "rules", id=rid, priority=priority, origin=origin, counter_account_id=accounts.get(name), counter_name=None if name in accounts else name, **r)
        return rid

    def rules_file(self, what):
        """What to do with a file that changed after it was read, or that is damaged: "read" adds what is not here yet, "ignore" goes on without it."""
        raw = read_own_rules(self._dir)
        if raw is None:
            raise Refused("There is no rules.json any more.")
        if what == "read" and not self._file_state():
            self._bring_file(copied=True)           # the app made the copy
            return Result()
        found = read_file(raw) if what == "read" else None
        with self._writing() as db:
            self._put_setting(db, FILE, {"sha256": _digest(raw), "at": _now(), "state": "read" if found else "ignored", "left": found.left if found else []})
            if not found:
                return Result()
            action_id = self._start_action(db, "rules", "rules.json", what="Added what was new in it")
            renamed = self._new_names(db)
            now = lambda name: renamed.get(name, name)
            accounts = {a["name"]: a["id"] for a in db.execute("SELECT id, name FROM accounts")}
            names = self._setting(db, NAMES, [])
            self._change_setting(db, action_id, NAMES, names + [n for n in found.names if norm(n) not in {norm(x) for x in names}], [])
            waiting = self._setting(db, WAITING, [])
            known = {(k, v) for k, v, _ in waiting} | {(r["kind"], r["value"]) for r in db.execute("SELECT kind, value FROM account_identifiers")}
            fresh = [(k, v, n) for k, v, n in found.identifiers if (k, v) not in known]
            for kind, value, name in fresh:
                if now(name) in accounts:
                    row = {"account_id": accounts[now(name)], "origin": "user"}
                    _insert(db, "account_identifiers", kind=kind, value=value, **row)
                    self._add_step(db, action_id, "create", "account_identifier", f"{kind}:{value}", after=row)
            self._change_setting(db, action_id, WAITING, waiting + [[k, v, n] for k, v, n in fresh if now(n) not in accounts], [])
            for written, label in found.people:
                old = self._row(db, "people", "name_key", norm(written))
                if not old or not old["written"]:
                    self._save_person_row(db, action_id, {"name_key": norm(written), "label": label, "written": written, "incoming_as": old and old["incoming_as"]})
            have = {(r["bank"], r["applies_to"], r["match"], r["pattern"]) for r in db.execute("SELECT * FROM rules WHERE bank IS NOT NULL")}
            last = _one(db, "SELECT COALESCE(MAX(priority), 0) FROM rules WHERE bank IS NOT NULL")[0]
            for n, r in enumerate(found.rules, last + 1):
                if (r["bank"], r["applies_to"], r["match"], r["pattern"]) not in have:
                    rid = self._insert_file_rule(db, r, n, accounts, now)
                    self._add_step(db, action_id, "create", "rule", rid, after=self._row(db, "rules", "id", rid))
            return self._rules_result(db, action_id)

    # ------------------------------------------------------------ for the statements
    def _waiting_identifiers(self, db) -> dict:
        """{(kind, value): account} of the ones that rules.json gave to an account that did not exist then."""
        renamed = self._new_names(db)
        return {(k, v): renamed.get(name, name) for k, v, name in self._setting(db, WAITING, [])}

    def _stop_waiting(self, db, action_id, which):
        now = self._setting(db, WAITING, [])
        names = self._waiting_identifiers(db)
        self._change_setting(db, action_id, WAITING, [w for w in now if not which(w[0], w[1], names[(w[0], w[1])])], [])

    def rules(self):
        """The same dictionary as with a rules.json, which is what the readers understand, and "_rules" with the ones written in the app."""
        self._bring_file()
        with self._reading() as db:
            renamed, waiting = self._new_names(db), self._waiting_identifiers(db)
            mine = {"iban": {}, "card_last4": {}}
            for r in db.execute("SELECT i.kind, i.value, a.name FROM account_identifiers i JOIN accounts a ON a.id = i.account_id ORDER BY i.origin = 'learned', i.rowid"):
                mine[r["kind"]][r["value"]] = r["name"]
            of = lambda kind: {v: name for (k, v), name in waiting.items() if k == kind}
            other = lambda r: r["counter"] or renamed.get(r["counter_name"], r["counter_name"])
            kept = db.execute(_RULES + "WHERE r.bank IS NOT NULL AND r.enabled = 1 ORDER BY r.priority, r.rowid").fetchall()
            some = lambda bank, **want: [r for r in kept if r["bank"] == bank and all(r[k] == v for k, v in want.items())]
            regex = lambda r: r["pattern"] if r["match"] == "regex" else re.escape(r["pattern"].lower())
            out = {
                "own_names": self._setting(db, NAMES, []), "own_ibans": {**of("iban"), **{k: v for k, v in mine["iban"].items() if k not in of("iban")}},
                "revolut": {"card_topups": of("card_last4"), "fees_as_expense": self._setting(db, REVOLUT_FEES, True),
                            "pockets": [{"match": regex(r), "account": other(r)} for r in some("revolut", applies_to="transfer") if r["match"] != "regex" or not why_not(r["pattern"])],
                            "self_transfer_hints": {r["pattern"]: other(r) for r in some("revolut", applies_to="own_transfer")}},
                "imaginbank": {"links": [{"match": r["pattern"], "account": other(r)} for r in some("imaginbank", result="transfer")],
                               "income_labels": {r["pattern"]: "" for r in some("imaginbank", result="income")},
                               "ambiguous": [r["pattern"] for r in some("imaginbank", result="check")]},
                "people": {r["written"]: {"label": r["label"]} for r in db.execute("SELECT * FROM people WHERE written IS NOT NULL ORDER BY rowid")},
                "match_window_days": self._setting(db, WINDOW, DAYS)}
            learned = {
                "cards": mine["card_last4"],
                "hints": [{"source": r["source"], "description": r["pattern"], "direction": r["direction"], "account": r["counter"]}
                          for r in db.execute(_RULES + "WHERE r.origin = 'learned' AND r.enabled = 1 AND r.counter_account_id IS NOT NULL ORDER BY r.rowid")],
                "people": {r["name_key"]: r["incoming_as"] for r in db.execute("SELECT name_key, incoming_as FROM people WHERE incoming_as IS NOT NULL ORDER BY rowid")},
                "shop_types": {r["merchant"]: r["mcc"] for r in db.execute("SELECT merchant, mcc FROM merchant_types ORDER BY rowid")}}
            return dict(with_learned(out, learned), _rules=self._in_force(db))

    @staticmethod
    def _problem(r):
        """Why a rule cannot be used now, or None."""
        if r["source_away"]:
            return f"'{r['source']}' is archived"
        if r["result"] == "transfer" and r["counter_away"]:
            return f"'{r['counter']}' is archived"
        return None

    @staticmethod
    def _as_rule(r):
        return {"id": r["id"], "account": r["source"], "direction": r["direction"], "match": r["match"], "text": r["pattern"], "result": r["result"],
                "category": None if r["category_away"] else r["category"], "to": r["counter"]}

    def _in_force(self, db):
        return [self._as_rule(r) for r in db.execute(_RULES + f"WHERE {_MINE} AND r.enabled = 1 ORDER BY r.priority, r.rowid") if not self._problem(r)]

    # ------------------------------------------------------------ for the screen
    def rules_for_screens(self):
        problem = None
        try:
            self._bring_file()
        except StorageError as ex:
            problem = str(ex)
        raw = read_own_rules(self._dir)
        with self._reading() as db:
            renamed = self._new_names(db)
            state = self._setting(db, FILE)
            seen = lambda r: {**self._as_rule(r), "accountId": r["account_id"], "categoryId": r["category_id"], "toId": r["counter_account_id"] or names.get(renamed.get(r["counter_name"], r["counter_name"])), "enabled": bool(r["enabled"]),
                              "to": r["counter"] or renamed.get(r["counter_name"], r["counter_name"]), "bank": r["bank"], "origin": r["origin"], "category": r["category"],
                              "problem": self._problem(r) or (f"'{r['category']}' is archived" if r["category_away"] else None) or (
                                  f"There is no account called '{r['counter_name']}'" if r["counter_name"] and renamed.get(r["counter_name"], r["counter_name"]) not in names else None)}
            names = {a["name"]: a["id"] for a in db.execute("SELECT id, name FROM accounts")}
            rows = lambda where, order="r.priority, r.rowid": [seen(r) for r in db.execute(f"{_RULES} WHERE {where} ORDER BY {order}")]
            answers, people = {}, {}
            for p in db.execute("SELECT * FROM people ORDER BY label COLLATE NOCASE, rowid").fetchall():
                answers[p["name_key"]] = p["incoming_as"]
                if p["written"]:
                    people.setdefault(norm(p["label"]), {"label": p["label"], "names": []})["names"].append(p["written"])
                elif p["incoming_as"]:
                    people.setdefault(p["name_key"], {"label": p["label"], "names": []})
            if problem:
                notice = {"state": "damaged", "text": problem}
            elif raw is not None and state and state["sha256"] != _digest(raw):
                notice = {"state": "changed", "text": "rules.json has changed since the app read it. The app does not follow that file any more: what counts is what you see here."}
            else:
                notice = {"state": "left", "text": "This of your rules.json could not be brought: " + "; ".join(state["left"]) + "."} if state and state["left"] else None
            return {
                "rules": rows(_MINE), "file": rows("r.bank IS NOT NULL"), "learned": rows("r.origin = 'learned'", "r.rowid"),
                "people": [{"id": key, "answer": answers.get(key), **p} for key, p in people.items()],
                "you": {"names": self._setting(db, NAMES, []), "days": self._setting(db, WINDOW, DAYS), "fees": self._setting(db, REVOLUT_FEES, True)},
                "identifiers": [dict(r) for r in db.execute("SELECT i.kind, i.value, a.name AS account, a.id AS accountId FROM account_identifiers i JOIN accounts a "
                                                            "ON a.id = i.account_id WHERE i.origin = 'learned' ORDER BY a.name, i.rowid")],
                "waiting": [{"kind": k, "value": v, "account": name} for (k, v), name in self._waiting_identifiers(db).items() if name not in names],
                "shops": _one(db, "SELECT count(*) FROM merchant_types")[0], "notice": notice}

    # ------------------------------------------------------------ rules written in the app
    def _read_rule(self, db, rule_id, fields):
        """The columns of what the form says, checked against what there is."""
        new = {"account_id": fields.get("account"), "direction": DIRECTION.get(fields["result"], fields.get("direction")), "match": fields["match"],
               "pattern": fields["text"], "result": fields["result"], "category_id": None, "counter_account_id": None}
        if new["account_id"]:
            self._active(db, "accounts", new["account_id"])
        if new["result"] == "transfer":
            new["counter_account_id"] = self._active(db, "accounts", fields["to"])["id"]
            if new["counter_account_id"] == new["account_id"]:
                raise Refused("The money would leave and enter the same account. Choose two different ones.")
        elif new["result"] != "income" and fields.get("category"):
            new["category_id"] = self._active(db, "categories", fields["category"])["id"]
        for r in db.execute(f"{_RULES} WHERE {_MINE}"):
            if r["id"] != rule_id and plain(r["pattern"]) == plain(new["pattern"]) and all(r[k] == new[k] for k in ("account_id", "direction", "match")):
                raise Refused(f"You already have a rule for this: {_title(r, r['counter'], r['category'])}. Change that one.")
        return new

    def _mine(self, db, rule_id):
        row = self._row(db, "rules", "id", rule_id)
        if not row:
            raise Refused(GONE)
        return row

    def _change_rule(self, db, action_id, row, new):
        new = {k: v for k, v in new.items() if row[k] != v}
        if new:
            _update(db, "rules", "id", row["id"], **new)
            self._add_step(db, action_id, "update", "rule", row["id"], row, dict(row, **new))

    def save_rule(self, rule_id, fields, request=None, fill=False, simulate=False):
        with self._writing(simulate) as db:
            row = self._mine(db, rule_id) if rule_id else None
            if row and (row["bank"] or row["origin"] == "learned"):
                new = self._correct(db, row, fields)
            else:
                new = self._read_rule(db, rule_id, fields)
            text = _title({**(row or {}), **new}, *self._names_of(db, {**(row or {}), **new}))
            found = [m for m in self._look(db, rule_id, new) if m["state"] == "fills"] if fill and not (row and (row["bank"] or row["origin"] == "learned")) else []
            what = f"{'Rule changed' if row else 'New rule'}{f', and used in {len(found)} older movement' + 's' * (len(found) > 1) if found else ''}"
            action_id = self._start_action(db, "rules", text, request, what=what)
            if row:
                self._change_rule(db, action_id, row, new)
            else:                                   # at the top: the last one that you write is the one you are thinking of
                rule_id = _new_id()
                top, = _one(db, f"SELECT COALESCE(MIN(r.priority), 1) - 1 FROM rules r WHERE {_MINE}")
                _insert(db, "rules", id=rule_id, priority=top, origin="user", **new)
                self._add_step(db, action_id, "create", "rule", rule_id, after=self._row(db, "rules", "id", rule_id))
            for m in found:
                _update(db, "movements", "id", m["id"], category_id=new["category_id"], updated_at=_now())
                self._add_step(db, action_id, "update", "movement", m["id"], {"category_id": None}, {"category_id": new["category_id"]})
            return self._rules_result(db, action_id)

    @staticmethod
    def _names_of(db, r):
        name = lambda table, i: i and _one(db, f"SELECT name FROM {table} WHERE id = ?", i)["name"]
        return name("accounts", r["counter_account_id"]) or r.get("counter_name"), name("categories", r["category_id"])

    def _correct(self, db, row, fields):
        """A rule that came from the file, or an answer: what it looks for and its account. The rest is part of how that bank is read."""
        new = {"category_id": row["category_id"], "counter_account_id": row["counter_account_id"]}
        if row["result"] == "transfer" and fields.get("to") and fields["to"] != row["counter_account_id"]:
            new.update(counter_account_id=self._active(db, "accounts", fields["to"])["id"], counter_name=None)
            if new["counter_account_id"] == row["account_id"]:
                raise Refused("The money would leave and enter the same account. Choose two different ones.")
        if row["bank"] and fields["text"] != row["pattern"]:
            new["pattern"] = fields["text"]
            if row["match"] == "regex":
                new.update(match="contains", enabled=1)
        return new

    def switch_rule(self, rule_id, enabled, request=None, simulate=False):
        with self._writing(simulate) as db:
            row = self._mine(db, rule_id)
            problem = why_not(row["pattern"]) if enabled and row["match"] == "regex" else None
            if problem:
                raise Refused(f"This rule cannot be used: {problem}. Edit it and write the words that it looks for.")
            action_id = self._start_action(db, "rules", _title(row, *self._names_of(db, row)), request, what=f"Rule turned {'on' if enabled else 'off'}")
            self._change_rule(db, action_id, row, {"enabled": int(enabled)})
            return self._rules_result(db, action_id)

    def remove_rule(self, rule_id, request=None, simulate=False):
        with self._writing(simulate) as db:
            row = self._mine(db, rule_id)
            action_id = self._start_action(db, "rules", _title(row, *self._names_of(db, row)), request, what="Answer forgotten" if row["origin"] == "learned" else "Rule removed")
            db.execute("DELETE FROM rules WHERE id = ?", (rule_id,))
            self._add_step(db, action_id, "archive", "rule", rule_id, before=row)
            return self._rules_result(db, action_id)

    def _put_in_order(self, db, ids):
        for n, rid in enumerate(ids, 1):
            _update(db, "rules", "id", rid, priority=n)

    def _order_now(self, db):
        return [r["id"] for r in db.execute(f"SELECT r.id FROM rules r WHERE {_MINE} ORDER BY r.priority, r.rowid")]

    def order_rules(self, ids, request=None, simulate=False):
        with self._writing(simulate) as db:
            now = self._order_now(db)
            if sorted(ids) != sorted(now):
                raise Refused("Your rules have changed meanwhile. Reload the page.")
            action_id = self._start_action(db, "rules", "Your rules", request, what="Order changed")
            if ids != now:
                self._put_in_order(db, ids)
                self._add_step(db, action_id, "update", "setting", ORDER, {"value": now}, {"value": ids})
            return self._rules_result(db, action_id)

    # ------------------------------------------------------------ what a rule would do with what there is
    def preview_rule(self, rule_id, fields):
        with self._reading() as db:
            found = self._look(db, rule_id, self._read_rule(db, rule_id, fields))
            total, = _one(db, "SELECT count(*) FROM movements WHERE deleted_at IS NULL")
        count = {s: sum(1 for m in found if m["state"] == s) for s in ("fills", "differs", "same", "earlier")}
        first_ones = sorted(found, key=lambda m: ("fills", "differs", "earlier", "same").index(m["state"]))       # the newest first in each group
        return {"count": len(found), "total": total, **count, "rows": first_ones[:SHOWN]}

    def _look(self, db, rule_id, new):
        """The stored movements that fit, the newest first: {"id", "date", "text", "amount", "section", "now", "then", "state"}.
        fills: spending without a category that would get one. differs: it would be something else. same: it already is like that.
        earlier: another rule of yours goes before. What you typed by hand has no text of a bank, but it is shown too."""
        to, category = self._names_of(db, new)
        account = new["account_id"] and _one(db, "SELECT name FROM accounts WHERE id = ?", new["account_id"])["name"]
        rule = {"id": rule_id, "account": account, "direction": new["direction"], "match": new["match"], "text": new["pattern"], "result": new["result"], "category": category, "to": to}
        order, ahead = self._order_now(db), self._in_force(db)
        ahead = [r for r in ahead if rule_id and r["id"] in order[:order.index(rule_id)]] if rule_id in order else []
        lines = {}
        for r in db.execute("SELECT ml.movement_id, l.description, l.amount_minor, a.name FROM movement_lines ml JOIN statement_lines l ON l.id = ml.line_id "
                            "JOIN accounts a ON a.id = l.account_id WHERE ml.active = 1 AND ml.part = 'main'"):
            lines.setdefault(r["movement_id"], []).append((r["name"], r["amount_minor"] < 0, r["description"]))
        out = []
        for m in db.execute("SELECT m.*, f.name AS from_name, t.name AS to_name, c.name AS category FROM movements m LEFT JOIN accounts f ON f.id = m.from_account_id "
                            "LEFT JOIN accounts t ON t.id = m.to_account_id LEFT JOIN categories c ON c.id = m.category_id WHERE m.deleted_at IS NULL AND m.trade_id IS NULL "
                            "AND COALESCE(m.subtype, '') NOT IN ('purchase', 'sale', 'realized_result', 'fee', 'tax') ORDER BY m.date DESC, m.rowid DESC"):
            if m["import_id"] and m["description"].startswith(("Fee - ", "Tax - ", "Buy ", "Sell ", "Realized ")) and m["id"] not in lines:
                continue                            # from Notion: the bank wrote these in the row of another movement
            back = m["kind"] == "expense" and m["amount_minor"] < 0
            sides = lines.get(m["id"]) or [(name, out_, m["description"]) for name, out_ in ((m["from_name"], not back), (m["to_name"], False)) if name]
            side = next((s for s in sides if fits(rule, *s)), None)
            if not side:
                continue
            now = f"{m['from_name'] or '?'} → {m['to_name'] or '?'}" if m["kind"] == "transfer" else "Income" if m["kind"] == "income" else \
                ("Money back, " if back else "") + (m["category"] or "No category")
            then = f"{side[0]} → {to}" if side[1] else f"{to} → {side[0]}"
            if rule["result"] != "transfer":
                then = {"income": "Income", "refund": f"Money back, {category or 'No category'}", "expense": category or "No category"}[rule["result"]]
            state = "earlier" if first(ahead, *side) else "same" if now == then else \
                "differs" if m["kind"] != "expense" or back or rule["result"] != "expense" or m["category_id"] or m["import_id"] is None else "fills"
            if state == "differs" and rule["result"] == "expense" and not category:
                state = "same" if m["kind"] == "expense" and not back else state           # without a category the app goes on suggesting one
            out.append({"id": m["id"], "date": m["date"], "text": m["description"], "amount": m["amount_minor"] / 100, "section": {"expense": "expenses", "income": "incomes",
                        "transfer": "transfers"}[m["kind"]], "now": now, "then": then, "state": state})
        return out

    # ------------------------------------------------------------ you and the people that you know
    def save_you(self, names, days=None, fees=None, request=None, simulate=False):
        with self._writing(simulate) as db:
            action_id = self._start_action(db, "rules", ", ".join(names) or "No name", request, what="How you are recognised")
            for key, value, default in ((NAMES, names, []), (WINDOW, days, DAYS), (REVOLUT_FEES, fees, True)):
                if value is not None:
                    self._change_setting(db, action_id, key, value, default)
            return self._rules_result(db, action_id)

    def _save_person_row(self, db, action_id, new):
        old = self._row(db, "people", "name_key", new["name_key"])
        if old == new:
            return
        if old:
            _update(db, "people", "name_key", new["name_key"], **new)
        else:
            _insert(db, "people", **new)
        self._add_step(db, action_id, "update" if old else "create", "person", new["name_key"], old, new)

    @staticmethod
    def _person_rows(db, key):
        """The rows about somebody: each way of writing the name, and the answer, that goes by the name on the screen."""
        return [dict(p) for p in db.execute("SELECT * FROM people ORDER BY rowid").fetchall() if (norm(p["label"]) if p["written"] else p["name_key"]) == key or p["name_key"] == key]

    def save_person(self, person_id, label, names, answer, request=None, simulate=False):
        """`names`: how the banks write it. `answer`: what the money they send you is, or None to ask each time."""
        with self._writing(simulate) as db:
            old = self._person_rows(db, person_id) if person_id else []
            if person_id and not old:
                raise Refused("This person is no longer in the list. Reload the page.")
            key, mine = norm(label), {p["name_key"] for p in old}
            if key != person_id and self._person_rows(db, key):
                raise Refused(f"'{label}' is already in the list. Change that one.")
            rows = {norm(n): {"name_key": norm(n), "label": label, "written": n, "incoming_as": None} for n in names}
            for k in rows.keys() - mine:
                other = self._row(db, "people", "name_key", k)
                if other and other["written"]:
                    raise Refused(f"'{rows[k]['written']}' is already another way of writing '{other['label']}'.")
            if answer or not rows:
                rows.setdefault(key, {"name_key": key, "label": label, "written": None, "incoming_as": None})["incoming_as"] = answer
            action_id = self._start_action(db, "rules", label, request, what="Person changed" if old else "New person")
            for p in old:
                if p["name_key"] not in rows:
                    self._drop_person(db, action_id, p)
            for p in rows.values():
                self._save_person_row(db, action_id, p)
            return self._rules_result(db, action_id)

    def _drop_person(self, db, action_id, p):
        db.execute("DELETE FROM people WHERE name_key = ?", (p["name_key"],))
        self._add_step(db, action_id, "archive", "person", p["name_key"], before=p)

    def remove_person(self, person_id, request=None, simulate=False):
        with self._writing(simulate) as db:
            old = self._person_rows(db, person_id)
            if not old:
                raise Refused("This person is no longer in the list. Reload the page.")
            action_id = self._start_action(db, "rules", old[0]["label"], request, what="Person removed")
            for p in old:
                self._drop_person(db, action_id, p)
            return self._rules_result(db, action_id)

    # ------------------------------------------------------------ undo
    def _undo_row(self, db, s, table, key, what):
        now, before, after = self._row(db, table, key, s["entity_id"]), json.loads(s["before"] or "null"), json.loads(s["after"] or "null")
        same = lambda: now and {k: v for k, v in now.items() if k != "priority"} == {k: v for k, v in after.items() if k != "priority"}
        if s["op"] == "archive":
            if now:
                raise Refused(f"there is already another {what} like that")
            _insert(db, table, **before)
        elif not now and s["op"] == "create":
            return                                  # already gone
        elif not same():
            raise Refused(f"this {what} was changed again")
        elif s["op"] == "create":
            db.execute(f"DELETE FROM {table} WHERE {key} = ?", (s["entity_id"],))
        else:
            _update(db, table, key, s["entity_id"], **{k: v for k, v in before.items() if k != "priority"})

    def _undo_rule(self, db, s):
        if s["op"] == "create" and not s["after"]:  # an answer of an import, even if you corrected it later
            db.execute("DELETE FROM rules WHERE id = ? AND origin = 'learned'", (s["entity_id"],))
        else:
            self._undo_row(db, s, "rules", "id", "rule")

    def _undo_person(self, db, s):
        if s["op"] == "update" and set(json.loads(s["before"])) == {"incoming_as"}:
            self._undo_columns(db, s, "people", "name_key")         # an answer of an import
        else:
            self._undo_row(db, s, "people", "name_key", "person")

    def _undo_setting(self, db, s):
        before, after = json.loads(s["before"])["value"], json.loads(s["after"])["value"]
        if s["entity_id"] == ORDER:                 # the ones written since then stay where they are, on top
            now = self._order_now(db)
            self._put_in_order(db, [i for i in now if i not in before] + [i for i in before if i in now])
        elif s["entity_id"].startswith("start:") and self._setting(db, s["entity_id"]) != after:
            return                                  # an older statement moved it since then
        elif self._setting(db, s["entity_id"], before) != after:
            raise Refused("it was changed again")
        else:
            self._put_setting(db, s["entity_id"], before)
