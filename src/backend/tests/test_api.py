import importlib
import io
import json
import sqlite3

import pytest

from tests.storages import break_saving
from tests.test_engine import IMAGIN, REVOLUT, TR  # synthetic statements


class FakeNotion:
    def __init__(self, accounts, fail_on=None):
        self.created, self.archived = [], []
        self.fail_on = fail_on
        self._acc = [{"id": f"acc-{n}", "properties": {"Account": {"type": "title", "title": [{"plain_text": n}]},
                                                       "Balance": {"type": "number", "number": 0.0}}} for n in accounts]
        outer = self

        class DB:
            def query(self, database_id, start_cursor=None):
                res = outer._acc if database_id == "ACCOUNTS" else []
                return {"results": res, "has_more": False}

        class Pages:
            def create(self, parent, properties):
                title = next((v for v in properties.values() if "title" in v), None)
                text = title["title"][0]["text"]["content"] if title else ""
                if outer.fail_on and outer.fail_on in text:
                    raise RuntimeError("boom")
                outer.created.append((parent["database_id"], properties))
                return {"id": f"page-{len(outer.created)}"}

            def update(self, page_id, **kw):
                outer.archived.append(page_id)

        self.databases, self.pages = DB(), Pages()


ACCOUNTS = ["Revolut", "ImaginBank", "Trade Republic", "Trade Republic - Wallet", "MyInvestor", "Liquidity (Paid Account)"]


class Api:
    """The app module, plus the names that moved behind the storage layer: the tests fake Notion where it lives now."""
    MOVED = {"notion": "client", "load_data": "load", "save_data": "_save", "_write_json": "_write_json"}

    def __init__(self, module):
        object.__setattr__(self, "module", module)

    def __getattr__(self, name):
        return getattr(self.module.store, self.MOVED[name]) if name in self.MOVED else getattr(self.module, name)

    def __setattr__(self, name, value):
        if name in self.MOVED:
            setattr(self.module.store, self.MOVED[name], value)
        else:
            assert hasattr(self.module, name), f"the app has no {name}: replacing it would test nothing"
            setattr(self.module, name, value)


class Saved:
    """What the database has, told as FakeNotion does, so that the same tests check both storages."""

    def __init__(self, store, path):
        object.__setattr__(self, "_store", store)
        object.__setattr__(self, "_path", path)
        object.__setattr__(self, "_seen", 0)

    def __setattr__(self, name, value):
        assert name == "fail_on"
        break_saving(self._path, value)

    def _query(self, sql):
        db = sqlite3.connect(self._path)
        try:
            return db.execute(sql).fetchall()
        finally:
            db.close()

    @property
    def created(self):
        """Every movement that an operation added, with the data it has now."""
        outer, out = self, []
        for kind, text, note, sub, amount, category in self._query(
                "SELECT m.kind, m.description, m.note, m.subtype, m.amount_minor, m.category_id FROM action_steps s "
                "JOIN actions a ON a.id = s.action_id JOIN movements m ON m.id = s.entity_id WHERE s.op = 'create' AND s.entity = 'movement' "
                "ORDER BY a.seq, s.position"):
            text = {"refund": "Refund - ", "payback": "Paid back - "}.get(sub, "") + text + (f" — {note}" if note else "")
            out.append(({"expense": "EXPENSES", "income": "INCOMES", "transfer": "TRANSFERS"}[kind],
                        {"Amount": {"number": amount / 100}, kind.capitalize(): {"title": [{"text": {"content": text}}]},
                         **({"Category": {"relation": [{"id": category}]}} if category else {})}))

        class Created(list):
            def clear(self):
                object.__setattr__(outer, "_seen", len(out))
        return Created(out[self._seen:])

    @property
    def archived(self):
        return [i for i, in self._query("SELECT id FROM movements WHERE deleted_at IS NOT NULL")]


class SqliteApi(Api):
    """The same for the database. There is no outside to go away, so `api.notion = None` changes nothing."""
    MOVED = {"notion": None, "load_data": "load", "save_data": None, "_write_json": None}

    def __getattr__(self, name):
        store = self.module.store
        if name == "notion":
            return self._saved
        if name == "save_data":
            return lambda data: store.replace_sections(json.loads(json.dumps(data)).items())
        if name == "_write_json":
            return lambda file, value: store.mark_covered([{"bank": b, "to": d} for b, d in value.items()])
        return super().__getattr__(name)

    def __setattr__(self, name, value):
        if name != "notion":
            super().__setattr__(name, value)


notion_only = pytest.mark.parametrize("api", ["notion"], indirect=True)         # about pages, tokens or its local files
sqlite_only = pytest.mark.parametrize("api", ["sqlite"], indirect=True)


@pytest.fixture(params=["notion", "sqlite"])
def api(request, tmp_path, monkeypatch):
    """The app on each storage."""
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("STORAGE", request.param)
    monkeypatch.setenv("NOTION_TOKEN", "test")
    monkeypatch.setenv("PUSH_DELAY", "0")
    monkeypatch.setenv("AUTH_FAIL_DELAY", "0")
    monkeypatch.delenv("APP_PASSWORD", raising=False)
    for k in ("INCOMES", "CATEGORIES", "ACCOUNTS", "EXPENSES", "TRANSFERS"):
        monkeypatch.setenv(f"NOTION_DB_{k}", k)
    import app as appmod
    appmod = importlib.reload(appmod)
    if request.param == "sqlite":
        appmod = SqliteApi(appmod)
        object.__setattr__(appmod, "_saved", Saved(appmod.store, tmp_path / "finance.db"))
        appmod.store.replace_sections([("accounts", [{"id": f"acc-{n}", "account": n, "balance": 0.0} for n in ACCOUNTS])])
    else:
        appmod = Api(appmod)
        appmod.notion = FakeNotion(ACCOUNTS)
    (tmp_path / "rules.json").write_text(json.dumps({
        "own_names": ["Jane Doe"],
        "revolut": {"card_topups": {"1111": "ImaginBank"}, "pockets": [{"match": "liquidez", "account": "Liquidity (Paid Account)"}],
                    "self_transfer_hints": {"To JANE DOE": "MyInvestor", "To Jane Doe": "Trade Republic"}},
        "imaginbank": {"links": [{"match": "Revolut**9999", "account": "Revolut"}]}, "people": {}}))
    return appmod


def upload(client, **extra):
    data = {"files": [(io.BytesIO(REVOLUT.encode()), "r.csv"), (io.BytesIO(IMAGIN.encode()), "i.csv"), (io.BytesIO(TR.encode()), "t.csv")]}
    data.update(extra)
    return client.post("/api/import/preview", data=data, content_type="multipart/form-data")


def answers(plan):
    """Money from other people is plain income in these tests."""
    return {e["id"]: {"kind": "income"} for e in plan["entries"] if e.get("ask") and e["status"] == "new"}


def test_preview_does_not_write_to_notion(api):
    r = upload(api.app.test_client())
    assert r.status_code == 200 and r.json["summary"]["new"] > 10
    assert api.notion.created == []


def test_commit_pushes_everything_and_second_run_is_all_duplicates(api):
    c = api.app.test_client()
    plan = upload(c).json
    r = c.post("/api/import/commit", json={"batch_id": plan["batch_id"], "overrides": answers(plan)})
    assert r.status_code == 200 and r.json["success"], r.json
    assert len(api.notion.created) == r.json["pushed"] == plan["summary"]["new"]
    # the fake Notion is empty on re-sync, so feed the local cache back as 'existing' (commit saved it)
    api.notion = None  # force 'no refresh' path -> uses cached finance_data.json written by commit
    plan2 = upload(c).json
    assert plan2["summary"]["new"] == 0


def test_unresolved_transfer_blocks_commit_before_anything_is_pushed(api, tmp_path):
    rules = json.loads((tmp_path / "rules.json").read_text())
    rules["revolut"]["self_transfer_hints"] = {}
    (tmp_path / "rules.json").write_text(json.dumps(rules))
    c = api.app.test_client()
    plan = upload(c).json
    waiting = [e["id"] for e in plan["entries"] if e["status"] == "new" and e["kind"] == "transfer" and ("?" in (e["from"], e["to"]) or e["needs_input"])]
    assert waiting and (plan["summary"]["needs_input"] >= 1) != api.store.can_manage         # the database lets them wait for the other bank
    wrong = {i: {"from": "Revolut", "to": "Revolut"} for i in waiting} if api.store.can_manage else {}
    r = c.post("/api/import/commit", json={"batch_id": plan["batch_id"], "overrides": {**answers(plan), **wrong}})
    assert r.status_code == 400 and r.json["problems"] and api.notion.created == []
    # user picks the destination -> commit works
    overrides = {p["id"]: {"to": "MyInvestor", "from": "Revolut", "remember": True} for p in r.json["problems"]}
    overrides.update(answers(plan))
    r2 = c.post("/api/import/commit", json={"batch_id": plan["batch_id"], "overrides": overrides})
    assert r2.status_code == 200, r2.json
    hints = api.store.rules()["_learned_hints"]
    assert hints and hints[0]["account"] == "MyInvestor"


def test_notion_failure_is_reported_not_swallowed(api):
    api.notion.fail_on = "Decathlon"
    c = api.app.test_client()
    plan = upload(c).json
    r = c.post("/api/import/commit", json={"batch_id": plan["batch_id"], "overrides": answers(plan)})
    assert r.status_code == 207 and not r.json["success"]
    assert r.json["failed"][0]["description"] == "Decathlon"


def test_skip_and_expired_batch(api):
    c = api.app.test_client()
    plan = upload(c).json
    skip = [e["id"] for e in plan["entries"] if e["kind"] == "expense"]
    r = c.post("/api/import/commit", json={"batch_id": plan["batch_id"], "skip": skip, "overrides": answers(plan)})
    assert r.json["pushed"] == plan["summary"]["new"] - len(skip)
    assert c.post("/api/import/commit", json={"batch_id": plan["batch_id"]}).status_code == 410


def test_login_required_when_password_set(api, monkeypatch):
    api.APP_PASSWORD = "s3cret"
    c = api.app.test_client()
    assert c.get("/api/data").status_code == 401
    assert c.get("/api/health").status_code == 200
    import base64
    ok = {"Authorization": "Basic " + base64.b64encode(b"me:s3cret").decode()}
    bad = {"Authorization": "Basic " + base64.b64encode(b"me:nope").decode()}
    assert c.get("/api/data", headers=ok).status_code == 200
    assert c.get("/api/data", headers=bad).status_code == 401


def test_batch_id_cannot_traverse_paths(api):
    r = api.app.test_client().post("/api/import/commit", json={"batch_id": "../../etc/passwd"})
    assert r.status_code == 410


def test_repeated_wrong_passwords_get_blocked_but_not_the_other_clients(api):
    import base64
    api.APP_PASSWORD = "s3cret"
    c = api.app.test_client()
    bad = {"Authorization": "Basic " + base64.b64encode(b"x:nope").decode()}
    codes = [c.get("/api/data", headers=bad, environ_base={"REMOTE_ADDR": "6.6.6.6"}).status_code for _ in range(api.MAX_FAILURES + 2)]
    assert codes[:api.MAX_FAILURES] == [401] * api.MAX_FAILURES and codes[-1] == 429
    ok = {"Authorization": "Basic " + base64.b64encode(b"me:s3cret").decode()}
    assert c.get("/api/data", headers=ok, environ_base={"REMOTE_ADDR": "1.2.3.4"}).status_code == 200
    # the first credential-less request (browser probe) must not count as a failure
    for _ in range(api.MAX_FAILURES + 1):
        assert c.get("/api/data", environ_base={"REMOTE_ADDR": "9.9.9.9"}).status_code == 401
    assert c.get("/api/data", headers=ok, environ_base={"REMOTE_ADDR": "9.9.9.9"}).status_code == 200


@pytest.mark.parametrize("api", ["notion"], indirect=True)
def test_with_notion_the_rules_stay_in_their_file(api):
    c = api.app.test_client()
    for r in (c.get("/api/rules"), c.post("/api/rules/save", json={"text": "shop", "result": "income"}), c.post("/api/rules/file", json={"what": "read"})):
        assert r.status_code == 409 and "Notion" in r.json["message"]
    entries = upload(c).json["entries"]
    assert entries and not [e for e in entries if "why" in e or "rule" in e]
