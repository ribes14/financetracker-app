"""The groups of categories, their order and their looks, and dividing a category in two."""
import os
import re

from ..categories import merchant
from ..looks import of_name
from ..user_rules import plain
from .base import Refused, Result
from .sql import _insert, _new_id, _now, _one, _update

RELOAD = "Your categories have changed meanwhile. Reload the page."
RULE_MIN = 3                                        # letters: a shorter text would fit almost anything


def look_was_written(before, after):
    """Is this a change of name that also wrote down the look that went with the old name?"""
    return "name" in before and before.get("color", "") is None and (after.get("color"), after.get("icon")) == of_name(before["name"])


def _common_text(key, texts):
    """What a rule can look for to find all these texts of a shop, or None. The bank writes other things around it."""
    texts = [plain(t) for t in texts]
    found = key if all(key in t for t in texts) else os.path.commonprefix(texts)
    if found != key and any(t != found and t[len(found):len(found) + 1] not in ("", " ") for t in texts):
        found = found.rpartition(" ")[0]            # not half a word
    found = re.split(r"\s\S*\d", found.strip())[0].strip()        # what follows a number is that day's branch or receipt
    return found if len(found) >= RULE_MIN else None


class GroupsPart:
    # ------------------------------------------------------------ reading
    @staticmethod
    def _place(c):
        """What a category says of its group and its look. Nothing if it has none: then all is as before."""
        out = {"group": c["group_id"], "position": c["position"], "color": c["color"], "icon": c["icon"]}
        return {k: v for k, v in out.items() if v}

    @staticmethod
    def _groups(db):
        return [{"id": g["id"], "group": g["name"], "color": g["color"], "icon": g["icon"],
                 "monthlyBudget": None if g["monthly_budget_minor"] is None else g["monthly_budget_minor"] / 100}
                for g in db.execute("SELECT * FROM category_groups WHERE archived_at IS NULL ORDER BY position, name COLLATE NOCASE")]

    @staticmethod
    def _look_of(c):
        """The colour and icon with which it is seen now."""
        color, icon = of_name(c["name"])
        return c["color"] or color, c["icon"] or icon

    @staticmethod
    def _members(db, group_id):
        return [c["id"] for c in db.execute("SELECT id FROM categories WHERE group_id IS ? AND archived_at IS NULL ORDER BY position, name COLLATE NOCASE", (group_id,))]

    @staticmethod
    def _last_place(db, group_id):
        """Where a new one goes: at the end, or by its name if nobody has put them in order."""
        last, = _one(db, "SELECT COALESCE(MAX(position), 0) FROM categories WHERE group_id IS ? AND archived_at IS NULL", group_id)
        return last + 1 if last else 0

    # ------------------------------------------------------------ small changes, each one with its step
    def _set(self, db, action_id, table, entity, rid, **new):
        row = _one(db, f"SELECT * FROM {table} WHERE id = ?", rid)
        new = {k: v for k, v in new.items() if row[k] != v}
        if new:
            _update(db, table, "id", rid, **new)
            self._add_step(db, action_id, "update", entity, rid, {k: row[k] for k in new}, new)

    def _create_category(self, db, action_id, name, about=None):
        cid, about = _new_id(), dict(about or {})
        about = {k: v for k, v in about.items() if v is not None}
        _insert(db, "categories", id=cid, name=name, position=self._last_place(db, about.get("group_id")), **about)
        self._adopt_budget(db, cid, name)
        self._add_step(db, action_id, "create", "category", cid)
        return cid

    def _category_for(self, db, action_id, new):
        """The id of a category that is asked for by name: a new one, or the archived one that had it."""
        self._free_category_name(db, new["name"])
        other = self._with_name(db, "categories", new["name"])
        about = {k: new.get(k) for k in ("group_id", "color", "icon") if new.get(k)}
        if other:
            self._set(db, action_id, "categories", "category", other["id"], archived_at=None, **about)
            return other["id"]
        return self._create_category(db, action_id, new["name"], about)

    def _free_category_name(self, db, name):
        if " ".join(name.split()).casefold() == "uncategorized":
            raise Refused("'Uncategorized' is what has no category, so it cannot be the name of one.")
        other = self._with_name(db, "categories", name)
        if other and not other["archived_at"]:
            raise Refused(f"There is already a category called '{other['name']}'.")

    def _put_group(self, db, action_id, group_id, new):
        """Create or change the row of a group. `new` has columns. Returns its id."""
        other = self._with_name(db, "category_groups", new["name"], but=group_id) if "name" in new else None
        if other and not other["archived_at"]:
            raise Refused(f"There is already a group called '{other['name']}'.")
        if other and group_id:                      # the name of one that was removed is free again
            self._set(db, action_id, "category_groups", "category_group", other["id"], name=self._old_name(db, other["name"]))
        elif other:
            self._set(db, action_id, "category_groups", "category_group", other["id"], archived_at=None, **{"monthly_budget_minor": None, **new})
            return other["id"]
        if group_id:
            self._active(db, "category_groups", group_id)
            self._set(db, action_id, "category_groups", "category_group", group_id, **new)
            return group_id
        gid = _new_id()
        last, = _one(db, "SELECT COALESCE(MAX(position), 0) + 1 FROM category_groups WHERE archived_at IS NULL")
        _insert(db, "category_groups", **{"id": gid, "position": last, **new})
        self._add_step(db, action_id, "create", "category_group", gid)
        return gid

    def _old_name(self, db, name):
        n = 2
        while self._with_name(db, "category_groups", f"{name} (old {n})"):
            n += 1
        return f"{name} (old {n})"

    def _put_in(self, db, action_id, group_id, ids):
        """These categories are in this group (or in none), in this order. The order is only written if it is not the one they have."""
        for cid in ids:
            self._active(db, "categories", cid)
            self._set(db, action_id, "categories", "category", cid, group_id=group_id)
        if self._members(db, group_id) != ids:
            for n, cid in enumerate(ids, 1):
                self._set(db, action_id, "categories", "category", cid, position=n)

    def _release(self, db, action_id, group_id):
        """No category is in this group any more, archived ones included."""
        for c in db.execute("SELECT id FROM categories WHERE group_id = ? ORDER BY position, name COLLATE NOCASE", (group_id,)).fetchall():
            self._set(db, action_id, "categories", "category", c["id"], group_id=None, position=0)

    def _finish(self, db, action_id, record=None):
        """The result of an action, or nothing if everything was already like that: then it is not in the history either."""
        done = self._rules_result(db, action_id)
        done.record = record if done.steps else None
        return done

    # ------------------------------------------------------------ groups
    def save_group(self, group_id, fields, request=None, simulate=False):
        with self._writing(simulate) as db:
            row = self._active(db, "category_groups", group_id) if group_id else None
            new = {k: fields[k] for k in ("name", "color", "icon") if k in fields}
            if "budget" in fields:
                new["monthly_budget_minor"] = self._cents(fields["budget"], fields.get("name") or row["name"])
            name = new.get("name") or row["name"]
            what = "New group" if not row else f"Renamed from {row['name']}" if row["name"] != name else "Group changed"
            action_id = self._start_action(db, "group", name, request, what=what)
            gid = self._put_group(db, action_id, group_id, new)
            if "categories" in fields:
                ids = list(dict.fromkeys(fields["categories"]))
                out = [c for c in self._members(db, gid) if c not in ids]
                for cid in out:
                    self._set(db, action_id, "categories", "category", cid, group_id=None, position=self._last_place(db, None))
                self._put_in(db, action_id, gid, ids)
            return self._finish(db, action_id, {"id": gid, "group": name})

    @staticmethod
    def _cents(amount, name):
        if amount is None:
            return None
        cents = round(amount * 100)
        if cents < 0 or abs(cents / 100 - amount) > 1e-9:
            raise Refused(f"The budget of '{name}' is not valid.")
        return cents

    def remove_group(self, group_id, request=None, simulate=False):
        with self._writing(simulate) as db:
            row = _one(db, "SELECT * FROM category_groups WHERE id = ?", group_id)
            if not row:
                raise Refused("This group no longer exists.")
            if row["archived_at"]:
                return Result()                     # someone did it before from another device
            action_id = self._start_action(db, "group", row["name"], request, what="Group removed")
            self._remove(db, action_id, group_id)
            return self._finish(db, action_id)

    def _remove(self, db, action_id, group_id):
        self._release(db, action_id, group_id)
        _update(db, "category_groups", "id", group_id, archived_at=_now())
        self._add_step(db, action_id, "archive", "category_group", group_id)

    def save_group_budgets(self, budgets, request=None, simulate=False):
        with self._writing(simulate) as db:
            rows = [self._active(db, "category_groups", gid) for gid in budgets]
            action_id = self._start_action(db, "group", ", ".join(r["name"] for r in rows) or "Groups", request, what="Budget changed")
            for r in rows:
                self._set(db, action_id, "category_groups", "category_group", r["id"], monthly_budget_minor=self._cents(budgets[r["id"]], r["name"]))
            return self._finish(db, action_id)

    def arrange(self, groups, loose, removed=(), request=None, simulate=False):
        with self._writing(simulate) as db:
            now = {g["id"] for g in db.execute("SELECT id FROM category_groups WHERE archived_at IS NULL")}
            said = [g["id"] for g in groups if g.get("id")] + list(removed)
            mine = {c["id"] for c in db.execute("SELECT id FROM categories WHERE archived_at IS NULL")}
            put = [c["id"] for part in (*[g["categories"] for g in groups], loose) for c in part if c.get("id")]
            if sorted(said) != sorted(now) or sorted(put) != sorted(mine):
                raise Refused(RELOAD)
            fresh = sum(1 for g in groups if not g.get("id"))
            action_id = self._start_action(db, "group", "Your categories", request, what=f"{fresh} new group{'s' * (fresh != 1)}" if fresh else "Put in order")
            for gid in removed:
                self._remove(db, action_id, gid)
            order = []
            for g in groups:
                gid = self._put_group(db, action_id, g.get("id"), {k: g[k] for k in ("name", "color", "icon") if g.get(k)})
                order.append((gid, g["categories"]))
            if [gid for gid, _ in order] != [g["id"] for g in self._groups(db)]:
                for n, (gid, _) in enumerate(order, 1):
                    self._set(db, action_id, "category_groups", "category_group", gid, position=n)
            for gid, cats in [*order, (None, loose)]:
                ids = [c["id"] if c.get("id") else self._category_for(db, action_id, {**c, "group_id": gid}) for c in cats]
                self._put_in(db, action_id, gid, ids)
            return self._finish(db, action_id)

    # ------------------------------------------------------------ dividing a category
    @staticmethod
    def _used_since(db, step, seq):
        """Is there something in this category that you put after that action? One that was archived may also have old movements, which do not count."""
        mine = "SELECT 1 FROM movements m WHERE m.category_id = ? AND m.deleted_at IS NULL"
        if step["op"] == "create":
            return bool(_one(db, mine, step["entity_id"]))
        return bool(_one(db, mine + " AND EXISTS (SELECT 1 FROM action_steps s JOIN actions a ON a.id = s.action_id WHERE s.entity = 'movement' AND s.entity_id = m.id "
                             "AND a.seq > ? AND a.undone_at IS NULL)", step["entity_id"], seq))

    def shops(self, category_id):
        with self._reading() as db:
            if not _one(db, "SELECT 1 FROM categories WHERE id = ?", category_id):
                raise Refused("This category no longer exists.")
            found, alone = {}, []
            for m in db.execute("SELECT id, description, amount_minor FROM movements WHERE category_id = ? AND deleted_at IS NULL ORDER BY date DESC, rowid DESC", (category_id,)):
                key = merchant(m["description"])
                shop = found.setdefault(key, {"key": key, "ids": [], "total": 0, "texts": []}) if key else {"key": "", "ids": [], "total": 0, "texts": []}
                if not key:
                    alone.append(shop)
                shop["ids"].append(m["id"])
                shop["total"] += m["amount_minor"]
                shop["texts"].append(m["description"])
        out = []
        for shop in [*found.values(), *alone]:
            texts = shop.pop("texts")
            out.append({**shop, "total": shop["total"] / 100, "rule": _common_text(shop["key"], texts) if shop["key"] else None})
        return sorted(out, key=lambda s: (not s["key"], -s["total"]))

    def move_expenses(self, ids, source, target, rules=(), request=None, simulate=False):
        with self._writing(simulate) as db:
            was = _one(db, "SELECT * FROM categories WHERE id = ?", source) if source else {"name": "No category"}
            if not was:
                raise Refused("This category no longer exists.")
            name = target.get("name") or self._active(db, "categories", target["id"])["name"]
            if target.get("id") == source:
                raise Refused("It is the same category. Choose another one.")
            if target.get("group_id"):
                self._active(db, "category_groups", target["group_id"])
            ids = list(dict.fromkeys(ids))
            action_id = self._start_action(db, "move", f"{was['name']} → {name}", request, what=f"{len(ids)} movement{'s' * (len(ids) != 1)} moved")
            cid = target.get("id") or self._category_for(db, action_id, target)
            for text in dict.fromkeys(rules):
                self._send_to(db, action_id, text, cid)
            for mid in ids:
                m = _one(db, "SELECT * FROM movements WHERE id = ?", mid)
                if not m or m["deleted_at"] or m["kind"] != "expense" or m["category_id"] != source:
                    raise Refused("One of these movements has changed meanwhile. Reload the page.")
                _update(db, "movements", "id", mid, category_id=cid, updated_at=_now())
                self._add_step(db, action_id, "update", "movement", mid, {"category_id": source}, {"category_id": cid})
            return self._finish(db, action_id, {"id": cid, "category": name})

    def _send_to(self, db, action_id, text, category_id):
        """From now on this text is this category. If there is a rule for the same text, it is the one that changes."""
        same = next((r for r in db.execute("SELECT * FROM rules WHERE bank IS NULL AND origin = 'user' AND account_id IS NULL AND direction = 'out' AND match = 'contains'")
                     if plain(r["pattern"]) == plain(text)), None)
        if same:
            self._change_rule(db, action_id, dict(same), {"result": "expense", "category_id": category_id, "counter_account_id": None, "enabled": 1})
            return
        rid = _new_id()
        top, = _one(db, "SELECT COALESCE(MIN(priority), 1) - 1 FROM rules WHERE bank IS NULL AND origin = 'user'")
        _insert(db, "rules", id=rid, priority=top, origin="user", direction="out", match="contains", pattern=text, result="expense", category_id=category_id)
        self._add_step(db, action_id, "create", "rule", rid, after=self._row(db, "rules", "id", rid))
