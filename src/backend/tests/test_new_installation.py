"""What anybody finds after installing the app, and what an installation that was already working keeps. Synthetic data only."""
import importlib
import json
import threading

import pytest

from ft import rules as own_rules
from ft.rules import DEFAULT_RULES, load_own_rules
from ft.storage import NotReady, StorageError, open_storage
from ft.storage.notion_ids import SECTIONS, databases_from_env, missing_databases
from tests.storages import notion
from tests.test_api import answers, upload
from tests.test_backup import tree
from tests.test_engine import IMAGIN, REVOLUT, TR
from tests.test_review import DATA
from tests.test_sqlite import save, send

STATEMENTS = {"Revolut": REVOLUT, "ImaginBank": IMAGIN, "Trade Republic": TR}
IDS = {f"NOTION_DB_{s.upper()}": f"{i}" * 32 for i, s in enumerate(SECTIONS)}


@pytest.fixture
def new(tmp_path, monkeypatch):
    """The app as it starts the first time, with nothing written in .env."""
    for k in ("NOTION_TOKEN", "APP_PASSWORD", "STORAGE", *IDS):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    import app
    return importlib.reload(app)


def accounts(app):
    return {a["account"] for a in app.app.test_client().get("/api/data").json["accounts"]}


# ------------------------------------------------------------------ a new installation
@pytest.mark.parametrize("bank", STATEMENTS)
def test_the_first_statement_of_each_bank_from_beginning_to_end(new, tmp_path, bank):
    c = new.app.test_client()
    assert accounts(new) == set()
    p = send(c, STATEMENTS[bank])
    assert not p["errors"] and [f["bank"] for f in p["files"]] == [bank]
    own = {bank, "Trade Republic - Wallet"} if bank == "Trade Republic" else {bank, "Revolut - Liquidez (X)"} if bank == "Revolut" else {bank}
    # no account that is not in the statement, and nobody is taken for the owner
    assert {e[k] for e in p["entries"] for k in ("account", "from", "to")} - {None, "?"} == own
    assert p["summary"]["needs_input"] == 0                         # nobody has to answer anything
    asked = [e for e in p["entries"] if e["kind"] == "transfer" and "?" in (e["from"], e["to"])]
    assert [e["description"] for e in asked] == (["Recarga de *1111"] if bank == "Revolut" else [])
    assert not [e for e in p["entries"] if "Jane" in e["description"] and e["kind"] == "transfer"]

    overrides = answers(p)
    if asked:                                                       # the card is of a bank that the app does not know: it is created and chosen
        assert c.post("/api/accounts/save", json={"name": "Other bank", "type": "checking"}).status_code == 200
        overrides[asked[0]["id"]] = {"from": "Other bank", "to": bank}
        own = own | {"Other bank"}
    save(c, p, overrides=overrides)
    assert accounts(new) == own
    signed = {"income": 1, "expense": -1, "refund": 1}
    moved = sum(signed.get(e["kind"], (e["to"] == bank) - (e["from"] == bank) if e["kind"] == "transfer" else 0) * e["amount"]
                for e in p["entries"] if e["id"] not in {a["id"] for a in asked}) + sum(e["amount"] for e in asked)
    assert next(a["balance"] for a in c.get("/api/data").json["accounts"] if a["account"] == bank) == pytest.approx(moved)
    assert send(c, STATEMENTS[bank])["summary"]["new"] == 0         # and the same file again adds nothing
    assert not (tmp_path / "rules.json").exists()                   # the rules are in the database


def test_writing_your_name_is_enough_to_recognise_your_transfers(new, tmp_path):
    c = new.app.test_client()
    p = send(c, REVOLUT)
    assert c.post("/api/rules/you", json={"names": ["Jane Doe"]}).status_code == 200
    again = c.post("/api/import/preview").json                      # without restarting
    kinds = lambda plan: {e["kind"] for e in plan["entries"] if "jane doe" in e["description"].lower()}
    assert kinds(p) == {"expense"} and kinds(again) == {"transfer"}


# ------------------------------------------------------------------ rules.json of somebody who already had one
def test_an_existing_file_is_never_written(tmp_path):
    for raw in (b'{"own_names": ["Jane Doe"],   "mine": 1}\r\n', b"{}", b"", b"{ not json", b"[]"):
        (tmp_path / "rules.json").write_bytes(raw)
        try:
            load_own_rules(str(tmp_path))
        except StorageError:
            pass
        assert (tmp_path / "rules.json").read_bytes() == raw and [p.name for p in tmp_path.iterdir()] == ["rules.json"]


@pytest.mark.parametrize("raw", ["{}", '{"own_names": null, "own_ibans": null, "revolut": null, "imaginbank": null, "people": null, "match_window_days": null}',
                                 '{"revolut": {"card_topups": null, "pockets": null, "self_transfer_hints": null}, "imaginbank": {"links": null, "income_labels": null, "ambiguous": null}}'])
def test_an_incomplete_file_is_completed_only_in_memory(new, tmp_path, raw):
    (tmp_path / "rules.json").write_text(raw)
    c = new.app.test_client()
    p = send(c, *STATEMENTS.values())
    assert len(p["entries"]) > 10 and c.get("/api/audit").status_code == 200
    assert (tmp_path / "rules.json").read_text() == raw


@pytest.mark.parametrize("raw,why", [(b"", "line 1, column 1"), (b'{\n "own_names": ["Jane Doe"\n}', "line 3, column 1"), (b"[]", "JSON object"), (b'{"x": "\xe9"}', "UTF-8"),
                                     (b'{"people": ["Jane Doe"]}', '"people"')])
def test_a_damaged_file_says_what_is_wrong_and_nothing_is_saved(new, tmp_path, raw, why):
    (tmp_path / "rules.json").write_bytes(raw)
    c = new.app.test_client()
    assert c.get("/api/data").status_code == 200                    # everything that does not need the rules goes on working
    for r in (upload(c), c.get("/api/audit")):
        assert r.status_code == 500 and "rules.json" in r.json["message"] and why in r.json["message"] and "Jane" not in r.json["message"]
    assert (tmp_path / "rules.json").read_bytes() == raw and accounts(new) == set()


def test_a_first_start_that_is_cut_off_leaves_no_damaged_file(tmp_path, monkeypatch):
    def cut(src, dst):
        with open(dst, "w") as f:
            f.write("{")
        raise OSError("no space left")
    with monkeypatch.context() as m, pytest.raises(OSError):
        m.setattr(own_rules.shutil, "copyfile", cut)
        load_own_rules(str(tmp_path))
    assert not (tmp_path / "rules.json").exists() and load_own_rules(str(tmp_path))["own_names"] == []


# ------------------------------------------------------------------ where the data is in Notion
def test_the_identifiers_only_come_from_the_configuration():
    assert databases_from_env({}) == {} and missing_databases({}) == list(IDS)
    assert databases_from_env({k: f" {v} " for k, v in IDS.items()}) == {s: f"{i}" * 32 for i, s in enumerate(SECTIONS)}
    some = dict(IDS, NOTION_DB_ACCOUNTS="  ", NOTION_DB_INCOMES="https://www.notion.invalid/x?v=1")
    assert missing_databases(databases_from_env(some)) == ["NOTION_DB_INCOMES", "NOTION_DB_ACCOUNTS"]


@pytest.mark.parametrize("asked", ["notion", ""])
def test_a_notion_installation_that_relied_on_the_fixed_ones_starts_and_says_what_to_write(tmp_path, monkeypatch, capsys, asked):
    notion(tmp_path, DATA)
    before = tree(tmp_path)
    for k in ("APP_PASSWORD", *IDS):
        monkeypatch.delenv(k, raising=False)
    for k, v in {"DATA_DIR": str(tmp_path), "NOTION_TOKEN": "x", "STORAGE": asked, "NOTION_DB_ACCOUNTS": "a" * 32}.items():
        monkeypatch.setenv(k, v)
    import app
    app = importlib.reload(app)
    log, c = capsys.readouterr().out, app.app.test_client()
    said = c.get("/api/data").json
    assert len(said["expenses"]) == 3                               # its data is still there to see
    for text in (said["storage"]["notice"], log):
        assert "NOTION_DB_INCOMES" in text and "NOTION_DB_ACCOUNTS" not in text
    assert ("STORAGE=notion" in said["storage"]["notice"]) == (not asked)

    class Untouched:
        def __getattr__(self, name):
            raise AssertionError("Notion was asked for something")
    app.store.client = Untouched()
    for r in (c.post("/api/sync-notion"), c.post("/api/transactions/edit", json={"section": "expenses", "id": "e1", "note": "x"})):
        assert r.status_code in (500, 502) and "NOTION_DB_INCOMES" in (r.json.get("message") or r.json["error"])
    r = upload(c)                                                   # it analyses with the local copy, and warns
    assert r.status_code == 200 and "NOTION_DB_INCOMES" in r.json["warning"]
    after = tree(tmp_path)
    assert after["processed/finance_data.json"] == before["processed/finance_data.json"]

    for k, v in IDS.items():
        monkeypatch.setenv(k, v)
    s = open_storage(str(tmp_path), threading.RLock())
    assert s.check_ready() is None and "NOTION_DB" not in (s.notice or "")


def test_without_a_token_the_token_is_the_first_thing_to_say(tmp_path, monkeypatch):
    for k in ("NOTION_TOKEN", *IDS):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("STORAGE", "notion")
    s = open_storage(str(tmp_path), threading.RLock())
    assert s.notice is None
    with pytest.raises(NotReady, match="NOTION_TOKEN"):
        s.check_ready()
