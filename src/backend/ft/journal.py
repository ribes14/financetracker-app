"""Everything the app writes to Notion, so that it can be taken back.

An action is a list of steps:
  {"op": "created",  "section", "record"}              page added          -> undo archives it
  {"op": "archived", "section", "record"}              page retired        -> undo restores it
  {"op": "updated",  "section", "id", "before", "after"}  fields changed   -> undo writes `before` back
A finished undo leaves the action in the list, marked `undone`. An undo that fails half-way keeps only the steps
that are still to be done, so pressing the button again continues where it stopped.
"""
import json
import os
import uuid
from datetime import datetime


def _path(data_dir):
    return os.path.join(data_dir, "journal.json")


def load_journal(data_dir: str) -> list:
    try:
        with open(_path(data_dir), encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:            # a corrupt journal must be noticed, not silently replaced
        return []


def save_journal(data_dir: str, actions: list) -> None:
    tmp = _path(data_dir) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(actions, f, indent=1, ensure_ascii=False)
    os.replace(tmp, _path(data_dir))


def new_action(kind: str, title: str, **extra) -> dict:
    return {"id": uuid.uuid4().hex[:12], "at": datetime.now().isoformat(timespec="seconds"), "type": kind,
            "title": title, "steps": [], "undone": False, **extra}


def record_action(data_dir: str, action: dict) -> None:
    """Add the action, or replace the stored copy of it (called again while an import advances)."""
    actions = load_journal(data_dir)
    for i, a in enumerate(actions):
        if a["id"] == action["id"]:
            actions[i] = action
            break
    else:
        actions.append(action)
    save_journal(data_dir, actions)


NAMED = ("categories", "groups", "accounts", "rules")         # sections whose records are not movements


def _ids(action, *ops):
    return {s["id"] if s["op"] == "updated" else s["record"]["id"] for s in action["steps"] if s["op"] in ops}


def _same_fields(action, later):
    """Did the later one change again something of what this one changed? In a category or a group, its name is one thing and its place another."""
    mine = {s["id"]: s for s in action["steps"] if s["op"] == "updated"}
    return any(s["op"] == "updated" and s["id"] in mine and (s["section"] not in ("categories", "groups") or s["after"].keys() & mine[s["id"]]["after"].keys())
               for s in later["steps"])


def blocked_by(actions: list, action: dict):
    """A later change built on top of this one has to be undone first. Returns that action or None."""
    if action["type"] == "rules":               # what a rule filled in and you changed later stays as you left it: only the rule itself counts
        action = dict(action, steps=[s for s in action["steps"] if s["section"] == "rules"])
    if action["type"] == "move":                # the same, for a category that was divided: a later change of a movement stays
        action = dict(action, steps=[s for s in action["steps"] if s["section"] in NAMED])
    created, updated = _ids(action, "created"), _ids(action, "updated")
    made = created if any(s["section"] in NAMED for s in action["steps"]) else set()    # undoing it would take the later change away
    later = actions[next(i for i, a in enumerate(actions) if a["id"] == action["id"]) + 1:]
    for a in reversed(later):
        if a["undone"]:
            continue
        if created & _ids(a, "archived") or updated & _ids(a, "archived") or _same_fields(action, a) or made & _ids(a, "updated"):
            return a
    return None


def reviewed_ids(actions: list) -> set:
    """Incomes you confirmed as real income: never asked about again."""
    return {a["keep"] for a in actions if a.get("keep") and not a["undone"]}


def public(action: dict) -> dict:
    """What the history screen needs (no Notion records)."""
    count = {op: sum(1 for s in action["steps"] if s["op"] == op) for op in ("created", "archived", "updated")}
    return {k: action.get(k) for k in ("id", "at", "type", "title", "undone", "files", "total", "what")} | {"count": count}


# ---------------------------------------------------------------- the same steps, told to a person (simulations)
_TITLE = {"expenses": "expense", "incomes": "income", "transfers": "transaction"}
_VERB = {"created": "create", "updated": "update", "archived": "archive", "restored": "restore"}


def inverse(step: dict) -> dict:
    """What undoing a step does, as a step."""
    if step["op"] == "updated":
        return dict(step, before=step["after"], after=step["before"])
    return dict(step, op="archived" if step["op"] == "created" else "restored")


def _seen(section, rec):
    if section in NAMED:
        return {k: v for k, v in rec.items() if k != "id"}
    own = ("from", "to") if section == "transfers" else ("account", "category") if section == "expenses" else ("account",)
    return {"description": rec.get(_TITLE[section]), "date": (rec.get("date") or "")[:10], "amount": rec.get("amount"),
            **{k: rec.get(k) for k in own}}


def changes(steps: list) -> list:
    """Steps as {action, section, id, before, after}, the same whatever database is behind.
    `before` is None for what appears and `after` for what goes away; an update only lists the changed fields."""
    out = []
    for s in steps:
        if s["op"] == "updated":
            before, after = ({"description" if k == "text" else k: v for k, v in s[side].items()} for side in ("before", "after"))
            rid = s["id"]
        else:
            seen = _seen(s["section"], s["record"])
            before, after = (seen, None) if s["op"] == "archived" else (None, seen)
            rid = None if s["op"] == "created" else s["record"].get("id")
        out.append({"action": _VERB[s["op"]], "section": s["section"], "id": rid, "before": before, "after": after})
    return out
