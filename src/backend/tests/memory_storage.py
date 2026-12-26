"""A second storage, only for tests: everything in memory, and each operation is saved whole or not at all, as a database
does. It shows that the contract can be met without Notion, and that the routes work on it unchanged."""
import copy
from contextlib import contextmanager

from ft.categories import original_description
from ft.journal import inverse, new_action
from ft.storage import Result, Storage, StorageError, UndoIncomplete
from ft.storage.records import category_ids, find, get_fields, set_fields, to_record
from ft.trades import merge_trades

SECTIONS = ("incomes", "expenses", "transfers", "categories", "accounts")


class MemoryStorage(Storage):
    can_sync = False
    fail_on = None                  # text of a movement that cannot be saved

    def __init__(self, data=None):
        self._now = {"data": {**{s: [] for s in SECTIONS}, **copy.deepcopy(data or {})}, "trades": {}, "history": [], "settings": {},
                     "covered": {}, "learned": {}, "ids": 0}

    @contextmanager
    def _transaction(self, simulate=False):
        new = copy.deepcopy(self._now)
        yield new
        if not simulate:
            self._now = new

    def check_ready(self):
        pass

    def _read(self, name):
        return copy.deepcopy(self._now[name])

    def load(self):
        return self._read("data")

    def load_for_screens(self):
        return {"last_synced": None, **self.load()}

    def accounts(self):
        return {a["account"]: a["id"] for a in self.load()["accounts"]}

    def rules(self):
        learned = self._read("learned")
        return {"own_names": [], "own_ibans": learned.get("ibans", {}), "revolut": {}, "imaginbank": {}, "people": {}, "match_window_days": 3,
                "_learned_hints": learned.get("hints", []), "_learned_people": learned.get("people", {}),
                "_shop_types": learned.get("shop_types", {})}

    def trades(self):
        return self._read("trades")

    def history(self):
        return self._read("history")

    def settings(self):
        return self._read("settings")

    def covered(self):
        return self._read("covered")

    def sync(self, before_save):
        raise StorageError("there is nothing to sync with")

    def replace_sections(self, sections):
        with self._transaction() as t:
            t["data"].update(sections)
        return self.load()

    def save_analysis(self, trades, shop_types, accounts=()):
        with self._transaction() as t:
            t["trades"] = merge_trades(t["trades"], trades)
            t["learned"]["shop_types"] = shop_types

    def _cover(self, t, files):
        for f in files:
            if f.get("to"):
                t["covered"][f["bank"]] = max(t["covered"].get(f["bank"], ""), f["to"])

    def mark_covered(self, files, statement=None):
        with self._transaction() as t:
            self._cover(t, files)

    def save_settings(self, settings):
        with self._transaction() as t:
            t["settings"] = copy.deepcopy(settings)

    def categorize(self, pairs, simulate=False):
        steps = []
        with self._transaction(simulate) as t:
            names = {c["id"]: c["category"] for c in t["data"]["categories"]}
            for rid, cid in pairs:
                rec = self._stored(t, "expenses", rid)
                steps.append({"op": "updated", "section": "expenses", "id": rid, "before": {"category": rec["category"]},
                              "after": {"category": names[cid]}})
                rec["category"] = names[cid]
        return Result(steps=steps)

    def _stored(self, t, section, rid):
        rec = find(t["data"], section, rid)
        if not rec:
            raise StorageError("the movement no longer exists")
        return rec

    def _insert(self, t, entry):
        if self.fail_on and self.fail_on in entry["description"]:
            raise StorageError("boom")
        t["ids"] += 1
        section, rec = to_record(entry, f"m{t['ids']}", category_ids(t["data"]))
        t["data"][section].append(rec)
        return {"op": "created", "section": section, "record": rec}

    def _archive(self, t, section, rid):
        rec = self._stored(t, section, rid)
        t["data"][section].remove(rec)
        return {"op": "archived", "section": section, "record": rec}

    def commit_import(self, reviewed, simulate=False):
        plan, entries = reviewed.plan, [e for unit in reviewed.units for e in unit]
        saved, retired = [e["id"] for e in entries], []
        action = new_action("import", "Statement import", files=[f"{f['bank']} {f['from']} to {f['to']}" for f in plan["files"] if f.get("to")],
                            total=len(entries))
        try:
            with self._transaction(simulate) as t:
                for e in entries:
                    action["steps"].append(self._insert(t, e))
                    for r in plan.get("repairs", []):
                        if r["entry_id"] == e["id"] and e["id"] in reviewed.retire_for:
                            action["steps"].append(self._archive(t, "transfers", r["transfer_id"]))
                            retired.append({"id": e["id"], "retired": r["transfer"]})
                learned = t["learned"]
                before = copy.deepcopy(learned)
                if saved:
                    learned["ibans"] = {**learned.get("ibans", {}), **(plan.get("learn_ibans") or {})}
                learned["people"] = {**learned.get("people", {}), **{p: k for i, p, k in reviewed.people if i in saved}}
                hints = [h for i, h in reviewed.hints if i in saved]
                learned["hints"] = learned.get("hints", []) + hints
                costs = sorted({e["trade"]["id"] for e in entries if e.get("trade")} & reviewed.costs.keys() & t["trades"].keys())
                for tid in costs:
                    t["trades"][tid]["manual_cost"] = reviewed.costs[tid]
                self._cover(t, plan["files"])
                action["learned"] = {
                    "ibans": [k for k in learned.get("ibans", {}) if k not in before.get("ibans", {})], "hints": hints, "costs": costs,
                    "people": {p: before.get("people", {}).get(p) for p, k in learned["people"].items() if before.get("people", {}).get(p) != k}}
                if saved:
                    t["history"].append(copy.deepcopy(action))
        except StorageError as ex:
            return Result(failed=[{"id": e["id"], "description": e["description"], "error": str(ex)} for e in entries])
        return Result(steps=action["steps"], action_id=action["id"] if saved else None, saved=saved, retired=retired)

    def _record(self, t, action, steps=()):
        action["steps"] = list(steps)
        t["history"].append(copy.deepcopy(action))
        return Result(steps=action["steps"], action_id=action["id"])

    def confirm_income(self, income_id, simulate=False):
        with self._transaction(simulate) as t:
            inc = self._stored(t, "incomes", income_id)
            return self._record(t, new_action("keep", inc["income"], keep=income_id, total=inc["amount"]))

    def replace_income(self, income_id, entry, simulate=False):
        with self._transaction(simulate) as t:
            gone = self._archive(t, "incomes", income_id)
            new = self._insert(t, entry)
            return self._record(t, new_action("refund", gone["record"]["income"], total=gone["record"]["amount"]), [gone, new])

    def edit(self, section, movement_id, fields, simulate=False):
        with self._transaction(simulate) as t:
            rec = self._stored(t, section, movement_id)
            step = {"op": "updated", "section": section, "id": movement_id, "before": get_fields(section, rec, fields), "after": fields}
            set_fields(section, rec, fields)
            done = self._record(t, new_action("edit", original_description(get_fields(section, rec, ["text"])["text"])), [step])
            done.record = rec
            return done

    def undo(self, action_id, simulate=False):
        undone = []
        with self._transaction(simulate) as t:
            action = next((a for a in t["history"] if a["id"] == action_id), None)
            if not action:
                raise StorageError("This change was not found.")
            for step in reversed(action["steps"]):
                try:
                    if step["op"] == "updated":
                        rec = self._stored(t, step["section"], step["id"])
                        if get_fields(step["section"], rec, step["after"]) != step["after"]:
                            raise StorageError("it was changed again")
                        set_fields(step["section"], rec, step["before"])
                    elif step["op"] == "created":
                        self._archive(t, step["section"], step["record"]["id"])
                    else:
                        t["data"][step["section"]].append(step["record"])
                except StorageError as ex:
                    raise UndoIncomplete(len(action["steps"]), ex) from ex
                undone.append(inverse(step))
            action.update(undone=True, steps=[])
            forget, learned = action.get("learned") or {}, t["learned"]
            for iban in forget.get("ibans", []):
                learned["ibans"].pop(iban, None)
            for person, old in forget.get("people", {}).items():
                learned["people"].pop(person, None)
                if old:
                    learned["people"][person] = old
            for hint in forget.get("hints", []):
                learned["hints"].remove(hint)
            for tid in forget.get("costs", []):
                t["trades"][tid].pop("manual_cost", None)
            if action["type"] == "import":
                t["covered"] = {}
        return Result(steps=undone, action_id=action_id)
