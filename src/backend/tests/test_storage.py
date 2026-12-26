"""The contract of the storage layer: what any storage must do, whatever is behind. Synthetic data only.

To check another one, add it to STORAGES (tests/storages.py): a function that gets a folder and the data to start with,
and returns the storage and a function that makes saving any movement with a given text fail (None = works again).
Nothing here looks at files, pages or tables. How Notion does it, step by step, is in test_behaviour.py."""
import ast
import copy
import inspect
import json
import os

import pytest

from ft.storage import ReviewedImport, Storage, StorageError, UndoIncomplete
from tests.memory_storage import MemoryStorage
from tests.storages import STORAGES
from tests.test_api import ACCOUNTS, answers, api, upload  # noqa: F401 (fixture)
from tests.test_review import DATA

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OLD = {"id": "t1", "transaction": "Old", "amount": 5.0, "date": "2026-02-01T00:00:00", "account": "", "from": "", "to": "Revolut"}
START = dict(DATA, transfers=[OLD])


@pytest.fixture(params=STORAGES)
def opened(request, tmp_path):
    return STORAGES[request.param](tmp_path, START)


@pytest.fixture
def store(opened):
    return opened[0]


def state(s):
    """All that can be read."""
    return json.loads(json.dumps([s.load(), s.history(), s.trades(), s.rules(), s.settings(), s.covered()]))


def entry(eid, kind="expense", **kw):
    where = {"from": "Revolut", "to": "ImaginBank", "account": None} if kind == "transfer" else {"account": "Revolut"}
    return {"id": eid, "kind": kind, "status": "new", "description": f"Text {eid}", "amount": 3.0, "date": "2026-02-03",
            "sources": [{"file": "r.csv", "row": 1, "bank": "Revolut"}], **where, **kw}


FILES = [{"file": "r.csv", "bank": "Revolut", "from": "2026-02-01", "to": "2026-02-05"}]


def reviewed(s, *units, plan=None, **kw):
    entries = [e for u in units for e in u]
    return ReviewedImport(plan={"batch_id": "b", "entries": entries, "files": FILES, "repairs": [], "learn_ibans": {}, **(plan or {})},
                          units=[list(u) for u in units], accounts=s.accounts(), **kw)


def texts(s):
    d = s.load()
    return sorted([r["income"] for r in d["incomes"]] + [r["expense"] for r in d["expenses"]] + [r["transaction"] for r in d["transfers"]])


# ------------------------------------------------------------------ reading
def test_reading_gives_copies_with_ids(store):
    d = store.load()
    # a storage may add what it calculates, such as the balance of each account
    for section, rows in START.items():
        assert [{k: got[k] for k in row} for got, row in zip(d[section], rows, strict=True)] == \
            [dict(row, **({"balance": got["balance"]} if "balance" in row else {})) for got, row in zip(d[section], rows)]
    for part in d.values():
        part.clear() if isinstance(part, list) else None
    assert [i["id"] for i in store.load()["incomes"]] == ["i1", "i2", "i3", "i4"]
    assert set(store.accounts()) == set(ACCOUNTS) and all(store.accounts().values())
    assert "last_synced" in store.load_for_screens()
    assert (store.history(), store.trades(), store.settings(), store.covered()) == ([], {}, {}, {})
    assert store.check_ready() is None and isinstance(store.can_sync, bool)
    assert {"own_names", "own_ibans", "revolut", "imaginbank", "people", "match_window_days", "_learned_hints", "_learned_people",
            "_shop_types"} <= store.rules().keys()


def test_empty_storage(tmp_path):
    for name, make in STORAGES.items():
        s, _ = make(tmp_path / name, {})
        assert all(s.load()[k] == [] for k in START) and s.history() == []


# ------------------------------------------------------------------ what is outside the history
def test_replacing_some_sections_keeps_the_others(store):
    store.replace_sections([("incomes", [{"income": "New", "amount": 1.0, "date": "2026-01-01T00:00:00", "account": "Revolut"}])])
    d = store.load()
    assert [i["income"] for i in d["incomes"]] == ["New"] and len(d["expenses"]) == 3


def test_settings_and_covered_days(store):
    store.save_settings({"budgets": {"Shopping": 10.0}})
    store.save_settings({"savings_target": 5.0})
    assert store.settings() == {"savings_target": 5.0}
    store.mark_covered([{"bank": "Revolut", "to": "2026-02-05"}, {"bank": "ImaginBank", "to": None}])
    store.mark_covered([{"bank": "Revolut", "to": "2026-01-01"}])           # an older statement does not go back
    assert store.covered() == {"Revolut": "2026-02-05"}


def trade(tid, side="SELL", **kw):
    return {"id": tid, "date": "2026-02-01T10:00:00", "side": side, "asset": "XX1", "name": "ACME", "shares": 2.0, "price": 5.0,
            "amount": 10.0, "fee": 0.0, "tax": 0.0, **kw}


def test_analysis_adds_trades_and_never_loses_a_typed_cost(store):
    store.save_analysis({"a": trade("a")}, {"bar": "5812"})
    sold = entry("x", "transfer", trade={"id": "a", "role": "sale"})
    assert store.commit_import(reviewed(store, [sold], costs={"a": 4.0})).saved == ["x"]
    store.save_analysis({"a": trade("a"), "b": trade("b", "BUY")}, {"bar": "5812", "shop": "5999"})
    trades = {k: {n: v for n, v in t.items() if n != "account"} for k, t in store.trades().items()}        # only the database says it
    assert trades == {"a": trade("a", manual_cost=4.0), "b": trade("b", "BUY")}
    assert store.rules()["_shop_types"] == {"bar": "5812", "shop": "5999"} and texts(store).count("Text x") == 1


def test_categorize_is_not_in_the_history(store):
    before = state(store)
    sim = store.categorize([("e1", "c2"), ("e2", "c1")], simulate=True)
    assert state(store) == before
    done = store.categorize([("e1", "c2"), ("e2", "c1")])
    assert done.steps == sim.steps == [
        {"op": "updated", "section": "expenses", "id": i, "before": {"category": a}, "after": {"category": b}}
        for i, a, b in (("e1", "Entertainment", "Shopping"), ("e2", "Shopping", "Entertainment"))]
    assert done.action_id is None and store.history() == []


# ------------------------------------------------------------------ import
def test_import_saves_every_kind_of_entry(store):
    r = store.commit_import(reviewed(
        store, [entry("a", category="Shopping", note="mine")], [entry("b", "refund", category="Shopping")],
        [entry("c", "refund", ask=True, category="Shopping")], [entry("d", "transfer")],
        [entry("e", "income", gross_amount=5.0, withholding_tax=2.0)], [entry("f", category="Unknown")]))
    assert (r.saved, r.failed, r.retired) == (["a", "b", "c", "d", "e", "f"], [], [])
    d = store.load()
    ids = [s["record"]["id"] for s in r.steps]
    assert len(set(ids)) == 6 and all(ids)
    got = lambda section: [{k: v for k, v in x.items() if k != "id"} for x in d[section] if x["id"] in ids]
    row = lambda text, amount, category: {"expense": text, "amount": amount, "date": "2026-02-03", "category": category, "account": "Revolut"}
    assert got("expenses") == [row("Text a — mine", 3.0, "Shopping"), row("Refund - Text b", -3.0, "Shopping"),
                               row("Paid back - Text c", -3.0, "Shopping"), row("Text f", 3.0, "Uncategorized")]
    assert got("transfers") == [{"transaction": "Text d", "amount": 3.0, "date": "2026-02-03", "account": "Revolut", "from": "Revolut", "to": "ImaginBank"}]
    assert got("incomes") == [{"income": "Text e", "amount": 3.0, "grossAmount": 5.0, "withholdingTax": 2.0, "netAmount": 3.0,
                               "date": "2026-02-03", "account": "Revolut"}]
    (a,) = store.history()
    assert (a["id"], a["type"], a["total"], a["files"], a["undone"]) == (r.action_id, "import", 6, ["Revolut 2026-02-01 to 2026-02-05"], False)
    assert a["steps"] == r.steps and [s["op"] for s in r.steps] == ["created"] * 6 and store.covered() == {"Revolut": "2026-02-05"}


HINT = {"source": "Revolut", "description": "Text a", "direction": "out", "account": "ImaginBank"}


def everything(s):
    """An import that touches all there is to touch."""
    s.save_analysis({"tr": trade("tr")}, {})
    return reviewed(s, [entry("a", "transfer", trade={"id": "tr", "role": "sale"}), entry("b", "income", trade={"id": "tr", "role": "result"})],
                    [entry("c")], [entry("d", "refund", ask=True, category="Shopping")],
                    plan={"learn_ibans": {"XX00": "Revolut"}, "repairs": [{"entry_id": "c", "transfer_id": "t1", "transfer": "Old"}]},
                    retire_for={"c"}, costs={"tr": 7.0}, people=[("d", "pat", "refund")], hints=[("a", HINT)])


def test_import_remembers_and_undo_forgets_everything(store):
    request = everything(store)
    before = state(store)
    sim = store.commit_import(copy.deepcopy(request), simulate=True)
    assert state(store) == before
    r = store.commit_import(request)
    strip = lambda steps: [(s["op"], s["section"], {k: v for k, v in s["record"].items() if k != "id"}) for s in steps]
    assert strip(sim.steps) == strip(r.steps) and (sim.saved, sim.failed, sim.retired) == (r.saved, r.failed, r.retired)
    assert r.retired == [{"id": "c", "retired": "Old"}] and "Old" not in texts(store)
    rules = store.rules()
    assert rules["own_ibans"]["XX00"] == "Revolut" and rules["_learned_people"] == {"pat": "refund"}
    assert rules["_learned_hints"] == [HINT] and store.trades()["tr"]["manual_cost"] == 7.0
    now = state(store)
    assert store.undo(r.action_id, simulate=True).steps and state(store) == now
    assert [s["op"] for s in store.undo(r.action_id).steps] == ["archived", "restored", "archived", "archived", "archived"]
    after = state(store)
    assert store.history()[0]["undone"] and after[0] == before[0] and after[2:] == before[2:]
    assert store.commit_import(everything(store)).saved == ["a", "b", "c", "d"]         # and it can be imported again


def test_a_unit_is_never_half_saved(opened):
    store, fail_on = opened
    request, before = everything(store), state(store)
    fail_on("Text b")
    r = store.commit_import(request)
    assert {"a", "b"} <= {f["id"] for f in r.failed} and all(f["description"] and f["error"] for f in r.failed)
    assert set(r.saved) | {f["id"] for f in r.failed} == {"a", "b", "c", "d"} and not set(r.saved) & {"a", "b"}
    # some storages save the other units and some save none: what is read, returned and recorded has to agree
    assert len(texts(store)) == len(before[0]["incomes"] + before[0]["expenses"]) + len(r.saved) + ("c" not in r.saved)
    assert "Text a" not in texts(store) and "manual_cost" not in store.trades()["tr"] and store.rules()["_learned_hints"] == []
    assert store.covered() == {}                                # not all of the statement is in
    assert bool(r.action_id) == bool(r.saved) == bool(store.history())
    if not r.saved:
        assert state(store) == before
    fail_on(None)
    if r.action_id:
        store.undo(r.action_id)
        assert state(store)[0] == before[0]


def test_import_of_nothing_leaves_no_action_but_covers_the_days(store):
    before = store.load()
    r = store.commit_import(reviewed(store))
    assert (r.action_id, r.saved, r.failed, r.steps) == (None, [], [], [])
    assert store.load() == before and store.history() == [] and store.covered() == {"Revolut": "2026-02-05"}


# ------------------------------------------------------------------ clean-up, edits and undo
BACK = {"kind": "refund", "ask": True, "description": "BIZUM RECIBIDO", "amount": 21.3, "date": "2026-05-10", "account": "ImaginBank",
        "category": "Shopping"}
OPERATIONS = {
    "confirm": lambda s, **kw: s.confirm_income("i1", **kw),
    "refund": lambda s, **kw: s.replace_income("i1", dict(BACK), **kw),
    "edit": lambda s, **kw: s.edit("expenses", "e1", {"text": "Trattoria Roma — x", "category": "Shopping"}, **kw),
    "edit income": lambda s, **kw: s.edit("incomes", "i2", {"text": "Salary — y"}, **kw),
    "import": lambda s, **kw: s.commit_import(reviewed(s, [entry("a")]), **kw),
}


@pytest.mark.parametrize("op", OPERATIONS)
def test_simulate_do_and_undo(store, op):
    before = state(store)
    said = OPERATIONS[op](store, simulate=True)
    assert state(store) == before
    done = OPERATIONS[op](store)
    assert [(s["op"], s["section"]) for s in said.steps] == [(s["op"], s["section"]) for s in done.steps]
    (action,) = store.history()
    assert action["id"] == done.action_id and action["steps"] == done.steps and not action["undone"]
    assert (store.load() == before[0]) == (op == "confirm")
    store.undo(done.action_id)
    by_id = lambda d: {k: sorted(v, key=lambda r: r["id"]) for k, v in d.items() if isinstance(v, list)}
    assert store.history()[0]["undone"] and by_id(store.load()) == by_id(before[0])


def test_confirmed_income_is_marked_in_the_history(store):
    store.confirm_income("i1")
    assert (store.history()[0]["type"], store.history()[0]["keep"]) == ("keep", "i1")


def test_refund_takes_the_place_of_the_income(store):
    store.replace_income("i1", dict(BACK))
    d = store.load()
    assert "i1" not in [i["id"] for i in d["incomes"]]
    new = d["expenses"][-1]
    assert (new["expense"], new["amount"], new["category"], new["date"][:10]) == ("Paid back - BIZUM RECIBIDO", -21.3, "Shopping", "2026-05-10")


def test_edit_returns_the_movement_and_undo_checks_it(store):
    done = store.edit("expenses", "e1", {"category": "Shopping"})
    assert done.record == next(e for e in store.load()["expenses"] if e["id"] == "e1") and done.record["category"] == "Shopping"
    assert done.steps[0]["before"] == {"category": "Entertainment"}
    store.edit("expenses", "e1", {"category": "Uncategorized"})
    now = state(store)
    with pytest.raises(UndoIncomplete) as ex:
        store.undo(done.action_id)
    assert ex.value.left == 1 and str(ex.value) and state(store) == now


def test_failures_change_nothing(opened):
    store, fail_on = opened
    before = state(store)
    fail_on("BIZUM")
    with pytest.raises(StorageError):
        store.replace_income("i1", dict(BACK))
    for call in (lambda: store.edit("expenses", "nope", {"text": "x"}), lambda: store.confirm_income("nope"),
                 lambda: store.replace_income("nope", dict(BACK)), lambda: store.undo("nope")):
        with pytest.raises(StorageError):
            call()
    assert state(store) == before


# ------------------------------------------------------------------ the routes on another storage
def test_routes_work_on_a_storage_that_is_not_notion(api):  # noqa: F811
    api.module.store = MemoryStorage(DATA)
    c = api.app.test_client()
    assert c.get("/api/health").json["notion_configured"] is False
    p = upload(c).json
    ov = {**answers(p), **{e["id"]: {"from": "Revolut", "to": "MyInvestor"} for e in p["entries"] if e["kind"] == "transfer" and e["needs_input"]}}
    body = {"batch_id": p["batch_id"], "overrides": ov}
    assert c.post("/api/import/commit", json=dict(body, dry_run=True)).json["summary"]["create"] == p["summary"]["new"]
    done = c.post("/api/import/commit", json=body)
    assert done.status_code == 200 and done.json["pushed"] == p["summary"]["new"]
    ids = [c.post("/api/cleanup/decide", json={"id": "i1", "decision": "refund", "category": "Shopping"}).json["action_id"],
           c.post("/api/transactions/edit", json={"section": "expenses", "id": "e1", "note": "x"}).json["action_id"], done.json["action_id"]]
    assert c.post("/api/update-expense-category", json={"expense_id": "e2", "category_id": "c1"}).status_code == 200
    assert c.post("/api/settings", json={"savings_target": 30}).status_code == 200
    for url in ("data", "predictions", "cleanup", "history", "status", "settings", "portfolio", "suggest-categories", "audit"):
        assert c.get(f"/api/{url}").status_code == 200, url
    assert [c.post("/api/history/undo", json={"id": i}).status_code for i in ids] == [200] * 3
    assert len(c.get("/api/data").json["expenses"]) == len(DATA["expenses"])


# ------------------------------------------------------------------ nobody goes round the layer
def python_files():
    for folder, _, files in os.walk(BACKEND):
        rel = os.path.relpath(folder, BACKEND)
        # bringing the data from Notion has its own rule, in test_notion_import.py: it reads Notion and cannot write to it
        if rel.split(os.sep)[0] not in ("tests", ".venv") and rel not in (os.path.join("ft", "storage"), os.path.join("ft", "notion_import")):
            yield from (os.path.join(folder, f) for f in files if f.endswith(".py") and f != "migrate_notion.py")


def problems(source):
    """Uses of Notion, or of a storage by something that is not in the contract."""
    public = {n for n, _ in inspect.getmembers(Storage) if not n.startswith("_")}
    found = []
    for node in ast.walk(ast.parse(source)):
        names = {ast.Name: "id", ast.Attribute: "attr", ast.FunctionDef: "name", ast.ClassDef: "name", ast.arg: "arg", ast.keyword: "arg",
                 ast.ImportFrom: "module"}
        said = [getattr(node, names[type(node)]) or ""] if type(node) in names else []
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            said += [a.name for a in node.names]
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.startswith(("NOTION_", "notion_client", "ft.storage.")):
            said.append("notion: " + node.value)
        found += [f"line {node.lineno}: {n}" for n in said if "notion" in n.lower()]
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "store" and node.attr not in public:
            found.append(f"line {node.lineno}: store.{node.attr} is not in the contract")
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") in ("getattr", "setattr", "vars") and "store" in ast.dump(node):
            found.append(f"line {node.lineno}: reaches inside the storage")
    return found


LOCAL_FILES = {"finance_data.json", "trades.json", "journal.json", "settings.json", "learned.json", "rules.json", "coverage.json"}
FILE_READERS = {"load_trades", "save_trades", "load_journal", "save_journal", "record_action", "load_rules", "load_learned", "save_learned"}


def test_only_the_storage_uses_notion():
    checked = {os.path.relpath(p, BACKEND): problems(open(p, encoding="utf-8").read()) for p in python_files()}
    assert {"app.py", os.path.join("ft", "planner.py")} <= checked.keys() and {p: f for p, f in checked.items() if f} == {}


def test_the_app_does_not_open_the_files_of_the_storage():
    for node in ast.walk(ast.parse(open(os.path.join(BACKEND, "app.py"), encoding="utf-8").read())):
        if isinstance(node, ast.Constant):
            assert node.value not in LOCAL_FILES, f"line {node.lineno}"
        if isinstance(node, ast.ImportFrom):
            assert not FILE_READERS & {a.name for a in node.names}, f"line {node.lineno}"


@pytest.mark.parametrize("code", ["from notion_client import Client", "import notion_client.errors", "from ft.storage.notion import NotionStorage",
                                  "from ft.storage import notion", "store.client.pages.create()", "store._save(1)", "x = notion.pages",
                                  "os.environ['NOTION_TOKEN']", "getattr(store, 'client')", "importlib.import_module('notion_client')"])
def test_the_check_notices(code):
    assert problems(code)
