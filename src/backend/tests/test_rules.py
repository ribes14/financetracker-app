"""Rules written in the app, and the ones of an old rules.json. Synthetic data only."""
import copy
import json
import sqlite3
import threading
from collections import Counter

import pytest

from ft.backup import list_backups
from ft.planner import build_plan
from ft.rules import DEFAULT_RULES, parse_own_rules, with_learned
from ft.rules_file import read, why_not, words_of
from ft.storage.sqlite import SqliteStorage
from ft.user_rules import fits
from tests.test_api import api, sqlite_only  # noqa: F401 (fixture)
from tests.test_by_hand import add, cat, ids, post, undo
from tests.test_engine import IMAGIN, REVOLUT, TR
from tests.test_review import client
from tests.test_sqlite import I_HEAD, R_HEAD, TR_HEAD, card, revolut, save, send, sql

pytestmark = sqlite_only
OWN, OTHER = "ES0000000000000000000000", "ES1100000000000000000001"

# One of each thing that a rules.json can have, also the odd ones
FULL = {
    "_comment": "mine", "own_names": ["Jane Doe", "DOE JANE"], "match_window_days": 2,
    "own_ibans": {OTHER: "Revolut", OWN: "ImaginBank", "ES2200000000000000000003": "Nowhere bank"},
    "revolut": {"card_topups": {"1111": "ImaginBank", "2222": "Not here yet"},
                "pockets": [{"match": "holidays|vacaciones", "account": "MyInvestor"}, {"match": "^to (eur )?rainy", "account": "Rainy day"},
                            {"match": "CAPITALS", "account": "MyInvestor"}, {"match": "to holidays too", "account": "Rainy day"}],
                "self_transfer_hints": {"To Jane Doe": "Trade Republic", "To JANE DOE": "MyInvestor"}, "fees_as_expense": False},
    "imaginbank": {"links": [{"match": "Revolut**9999", "account": "Revolut"}, {"match": "HUCHA", "account": "Rainy day"}],
                   "income_labels": {"TRANSFER. EN DIV.": "Dividend", "Abono": "x"}, "ambiguous": ["UNCLEAR", "bizum recibido"]},
    "people": {"PAT PARTNER": {"label": "Pat"}, "Sam Friend": {}, "Pat Partner": {"label": "Second"}},
}
MORE_R = R_HEAD + "".join(revolut(day, text, amount, "0", kind=kind, fee=fee) for day, text, amount, kind, fee in (
    ("09-01", "To Holidays", "-10", "Transfer", "0"), ("09-01", "To vacaciones 2026", "-11", "Transfer", "0"), ("09-02", "To EUR Rainy", "-12", "Transfer", "0.5"),
    ("09-02", "To holidays too", "-13", "Transfer", "0"), ("09-03", "To CAPITALS", "-14", "Transfer", "0"), ("09-03", "Holidays shop", "-15", "Card Payment", "0.25"),
    ("09-04", "Top-Up by *1111", "16", "Topup", "0"), ("09-04", "Top-Up by *2222", "17", "Topup", "0"), ("09-04", "Top-Up by *3333", "18", "Topup", "0"),
    ("09-05", "To DOE JANE", "-19", "Transfer", "0"), ("09-05", "To Jane Doe", "-20", "Transfer", "0"), ("09-06", "From Pat Partner", "21", "Transfer", "0"),
    ("09-06", "To Sam Friend", "-22", "Transfer", "0"), ("09-07", "To Somebody", "-23", "Transfer", "0"), ("09-10", "To JANE DOE", "-44", "Transfer", "0")))
MORE_I = I_HEAD + ("TRANSFER. EN DIV.;01/09/2026;3,00EUR;0,00EUR\nABONO X;01/09/2026;4,00EUR;0,00EUR\nBIZUM RECIBIDO;02/09/2026;5,00EUR;0,00EUR\nUnclear thing;02/09/2026;-6,00EUR;0,00EUR\n"
                   "A LA HUCHA;03/09/2026;-7,00EUR;0,00EUR\nrevolut**9999;04/09/2026;-16,00EUR;0,00EUR\nTRANSFER INMEDIATA;12/09/2026;44,00EUR;0,00EUR\nTRANSFER INMEDIATA;15/09/2026;-23,00EUR;0,00EUR\n")
MORE_T = TR_HEAD + card("09-08", "", "-30", "a1", type="TRANSFER_OUTBOUND", who="Somebody", iban=OTHER) + card("09-08", "", "31", "a2", type="TRANSFER_INBOUND", who="Jane Doe") + \
    card("09-09", "", "32", "a3", type="TRANSFER_INBOUND", who="PAT PARTNER") + card("09-09", "", "33", "a4", type="TRANSFER_INBOUND", who="Other", iban="ES2200000000000000000003")


@pytest.fixture
def c(api):  # noqa: F811
    c = client(api)
    post(c, "categories/save", name="Grocery")
    return c


def rule(c, text, code=200, **fields):
    return post(c, "rules/save", code, **{"text": text, "result": "expense", **fields})


def rules(c):
    return c.get("/api/rules").json


def texts(c, what="rules"):
    return [r["text"] for r in rules(c)[what]]


def one(p, text):
    e, = [e for e in p["entries"] if e["description"] == text]
    return e


def kind(e):
    return e["kind"], e["account"], e["from"], e["to"], e["category"]


def shops(*names, day="09-01"):
    return R_HEAD + "".join(revolut(day, n, f"-{i}", "0") for i, n in enumerate(names, 1))


# ------------------------------------------------------------------ rules.json goes into the database
def store_in(folder, raw=None):
    if raw is not None:
        (folder / "rules.json").write_text(raw if isinstance(raw, str) else json.dumps(raw))
    return SqliteStorage(str(folder), threading.RLock())


def plan_with(rules_, texts_, existing=None):
    p = build_plan([(f"{i}.csv", t.encode()) for i, t in enumerate(texts_)], copy.deepcopy(rules_), existing or {})
    p.pop("batch_id")
    return p


@pytest.mark.parametrize("raw", [FULL, "{}", {"revolut": {"fees_as_expense": True}}, open(DEFAULT_RULES, encoding="utf-8").read()], ids=["full", "empty", "short", "default"])
@pytest.mark.parametrize("have", [(), ("MyInvestor", "Rainy day", "Revolut", "ImaginBank", "Trade Republic")], ids=["no accounts", "accounts"])
def test_the_same_statements_are_read_the_same_as_with_the_file(api, tmp_path, raw, have):  # noqa: F811
    folder = tmp_path / "x"
    folder.mkdir()
    s = store_in(folder)
    for n in have:
        s.save_account(None, {"name": n, "type": "checking", "opening_balance": 0.0, "bank": None})
    learned = {"ibans": {}, "hints": [], "people": {}, "cards": {}}
    if have:            # what it had learned before, also against the file
        i = s.accounts()
        s.save_account(i["MyInvestor"], {"name": "MyInvestor", "opening_balance": 0.0, "ibans": [OWN, OTHER], "cards": ["1111", "3333"]})
        learned.update(ibans={OWN: "MyInvestor", OTHER: "MyInvestor"}, cards={"1111": "MyInvestor", "3333": "MyInvestor"})
    s = store_in(folder, raw)
    with_file = with_learned(parse_own_rules((folder / "rules.json").read_bytes()), learned)
    statements = [(REVOLUT, IMAGIN, TR), (MORE_R, MORE_I, MORE_T), (MORE_R,), (MORE_I,), (MORE_T,)]
    for t in statements:
        a, b = plan_with(with_file, t), plan_with(s.rules(), t)
        assert a == b
    if raw is FULL:
        kinds = Counter(e["conf"] for t in statements for e in plan_with(with_file, t)["entries"])
        assert {"certain", "rule", "check", "matched", "needs_input"} <= kinds.keys()       # the statements touch everything


def test_it_is_brought_once_after_a_copy_and_the_file_is_not_touched(api, tmp_path):  # noqa: F811
    folder = tmp_path / "x"
    folder.mkdir()
    raw = json.dumps(FULL, indent=3)
    s = store_in(folder, raw)
    first = s.export()["tables"]
    assert len(first["rules"]["rows"]) == 13 and [n.split("_")[1] for n in list_backups(str(folder))] == ["rules.tar.gz"]
    for _ in range(3):
        s = store_in(folder)
        s.rules()
    assert s.export()["tables"] == first and len(list_backups(str(folder))) == 1
    assert (folder / "rules.json").read_text() == raw and s.history() == []


def test_a_failure_half_way_brings_nothing_and_the_next_start_does(api, tmp_path, monkeypatch, capsys):  # noqa: F811
    folder = tmp_path / "x"
    folder.mkdir()
    with monkeypatch.context() as m:
        m.setattr(SqliteStorage, "_insert_file_rule", lambda *a: (_ for _ in ()).throw(RuntimeError("boom")))
        with pytest.raises(RuntimeError):
            store_in(folder, FULL)
    assert sql(folder, "SELECT count(*) FROM settings") == [(0,)] and sql(folder, "SELECT count(*) FROM people") == [(0,)]
    assert len(store_in(folder).rules()["revolut"]["pockets"]) == 5


def test_an_account_that_did_not_exist_gets_its_rules_when_it_is_created(c, api, tmp_path):  # noqa: F811
    (tmp_path / "rules.json").write_text(json.dumps(FULL))
    assert {(w["value"], w["account"]) for w in rules(c)["waiting"]} == {("2222", "Not here yet"), ("ES2200000000000000000003", "Nowhere bank")}
    assert "no account called 'Rainy day'" in next(r for r in rules(c)["file"] if r["text"] == "HUCHA")["problem"]
    post(c, "accounts/save", name="Rainy day", type="savings")
    new = post(c, "accounts/save", name="Not here yet", type="checking")["record"]["id"]
    assert not next(r for r in rules(c)["file"] if r["text"] == "HUCHA")["problem"] and len(rules(c)["waiting"]) == 1
    shown = next(a for a in c.get("/api/data").json["accounts"] if a["id"] == new)["identifiers"]
    assert [(i["value"], i["origin"]) for i in shown] == [("2222", "rules")]
    done = post(c, "accounts/save", id=new, name="Not here yet", type="checking", cards="", ibans="")       # and it can be taken out
    assert api.store.rules()["revolut"]["card_topups"] == {}
    undo(c, done)
    assert api.store.rules()["revolut"]["card_topups"] == {"2222": "Not here yet"}


# ------------------------------------------------------------------ the file later: changed, damaged, or back with an old copy
def test_a_file_that_changes_later_does_not_count_until_you_say_so(c, api, tmp_path):  # noqa: F811
    (tmp_path / "rules.json").write_text(json.dumps({"own_names": ["Jane Doe"], "imaginbank": {"links": [{"match": "one", "account": "Revolut"}]}}))
    assert rules(c)["notice"] is None
    post(c, "rules/remove", id=rules(c)["file"][0]["id"])
    (tmp_path / "rules.json").write_text(json.dumps({"own_names": ["Jane Doe", "J. Doe"], "imaginbank": {"links": [{"match": "two", "account": "Revolut"}]}}))
    assert rules(c)["notice"]["state"] == "changed" and rules(c)["you"]["names"] == ["Jane Doe"] and texts(c, "file") == []
    done = post(c, "rules/file", what="read")
    assert rules(c)["notice"] is None and rules(c)["you"]["names"] == ["Jane Doe", "J. Doe"] and texts(c, "file") == ["two"]
    assert post(c, "rules/file", what="read")["action_id"] is None          # nothing twice
    undo(c, done)
    assert rules(c)["you"]["names"] == ["Jane Doe"] and texts(c, "file") == []


def test_a_damaged_file_stops_the_import_until_it_is_corrected_or_left_out(c, api, tmp_path):  # noqa: F811
    (tmp_path / "rules.json").write_text("{ nope")
    api.app.config["PROPAGATE_EXCEPTIONS"] = False
    assert c.get("/api/data").status_code == 200 and rules(c)["notice"]["state"] == "damaged"
    assert "rules.json" in post(c, "rules/file", 409, what="read")["message"]
    post(c, "rules/file", what="ignore")
    assert rules(c)["notice"] is None and send(c, shops("Shop"))["summary"]["new"] == 1
    assert (tmp_path / "rules.json").read_text() == "{ nope"


@pytest.mark.parametrize("pattern,words", [("holidays|trip", ["holidays", "trip"]), ("to eur", ["to eur"]), ("Trip", None), ("a.b", None), ("a||b", None), ("^x", None)])
def test_what_is_only_words_is_kept_as_words(api, pattern, words):  # noqa: F811
    assert words_of(pattern) == words


@pytest.mark.parametrize("pattern,ok", [("^to (eur )?rainy", True), ("a.*b", True), (r"\d{4}", True), ("(", False), ("(a+)+$", False), ("(a|a)*b", False), ("(.*x){20}", False),
                                        (".*.*.*.*x", False)])
def test_an_expression_that_could_block_the_app_is_left_off(api, tmp_path, pattern, ok):  # noqa: F811
    assert (why_not(pattern) is None) == ok
    found = read(json.dumps({"revolut": {"pockets": [{"match": pattern, "account": "MyInvestor"}]}}).encode())
    assert found.rules[0]["enabled"] == int(ok) and bool(found.left) != ok


def test_a_rule_that_was_left_off_is_told_and_repaired(c, api, tmp_path):  # noqa: F811
    (tmp_path / "rules.json").write_text(json.dumps({"own_names": "Jane", "people": {"X": 3}, "revolut": {"pockets": [{"match": "(a+)+$", "account": "MyInvestor"}, {"match": "x"}]}}))
    p = send(c, R_HEAD + revolut("09-01", "To aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa!", "-1", "0", kind="Transfer"))
    assert p["entries"][0]["kind"] == "expense"
    said = rules(c)["notice"]
    assert said["state"] == "left" and all(t in said["text"] for t in ("own_names", "people", "pockets", "block the app"))
    r, = rules(c)["file"]
    assert not r["enabled"] and "Edit it" in post(c, "rules/switch", 409, id=r["id"], enabled=True)["message"]
    post(c, "rules/save", id=r["id"], fixed=True, text="aaaa!", to=r["toId"])
    assert c.post("/api/import/preview").json["entries"][0]["to"] == "MyInvestor"


# ------------------------------------------------------------------ what a rule decides
@pytest.mark.parametrize("text,match,have,yes", [("café", "contains", "GRAN CAFE  SOL", True), ("sol", "prefix", "GRAN SOL", False), ("gran", "prefix", "Gran sol", True),
                                                 ("gran sol", "exact", "GRAN  SÓL", True), ("gran", "exact", "gran sol", False), (".*", "contains", "x", False)])
def test_the_text(api, text, match, have, yes):  # noqa: F811
    assert fits({"account": None, "direction": None, "match": match, "text": text, "result": "income", "to": None}, "A", False, have) == yes


def test_each_result(c, api):  # noqa: F811
    (a, _), shopping = ids(api), cat(api, "Shopping")
    for r in ({"text": "landlord", "category": shopping}, {"text": "from pat", "result": "refund", "category": shopping}, {"text": "from sam", "result": "income"},
              {"text": "my box", "result": "transfer", "to": a["MyInvestor"]}):
        rule(c, **r)
    p = send(c, R_HEAD + revolut("09-01", "To Landlord", "-10", "0", kind="Transfer", fee="1") + revolut("09-02", "From Pat", "5", "0", kind="Transfer")
             + revolut("09-03", "From Sam", "6", "0", kind="Transfer") + revolut("09-04", "My box", "-7", "0") + revolut("09-05", "My box", "8", "0"))
    assert kind(one(p, "To Landlord")) == ("expense", "Revolut", None, None, "Shopping") and one(p, "Fee - To Landlord")["amount"] == 1
    assert kind(one(p, "From Pat")) == ("refund", "Revolut", None, None, "Shopping") and kind(one(p, "From Sam")) == ("income", "Revolut", None, None, None)
    assert [(e["from"], e["to"]) for e in p["entries"] if e["description"] == "My box"] == [("MyInvestor", "Revolut"), ("Revolut", "MyInvestor")]
    assert not p["summary"]["needs_input"] and all(e["why"][0].startswith("Your rule") for e in p["entries"] if not e["description"].startswith("Fee"))
    save(c, p)
    assert "Paid back - From Pat" in [e["expense"] for e in api.load_data()["expenses"]]


def test_the_account_and_the_direction_and_the_first_one_wins(c, api):  # noqa: F811
    a = ids(api)[0]
    rule(c, "shop", category=cat(api, "Shopping"))
    rule(c, "shop", category=cat(api, "Grocery"), account=a["ImaginBank"])           # a new one goes on top
    assert [r["category"] for r in rules(c)["rules"]] == ["Grocery", "Shopping"]
    files = (R_HEAD + revolut("09-01", "Shop", "-1", "0") + revolut("09-01", "Shop back", "2", "0"), I_HEAD + "Shop;01/09/2026;-3,00EUR;0,00EUR\n")
    seen = lambda: {(e["account"], e["amount"]): e["category"] for e in send(c, *files)["entries"]}
    assert seen() == {("Revolut", 1): "Shopping", ("Revolut", 2): None, ("ImaginBank", 3): "Grocery"}
    order = [r["id"] for r in rules(c)["rules"]]
    done = post(c, "rules/order", ids=order[::-1])
    assert seen()[("ImaginBank", 3)] == "Shopping"
    undo(c, done)
    assert seen()[("ImaginBank", 3)] == "Grocery"
    post(c, "rules/switch", id=order[0], enabled=False)
    assert seen()[("ImaginBank", 3)] == "Shopping"
    assert "Reload" in post(c, "rules/order", 409, ids=order[:1])["message"]


def test_both_statements_count_more_than_a_rule(c, api):  # noqa: F811
    a = ids(api)[0]
    rule(c, "jane doe", category=cat(api, "Shopping"))
    rule(c, "nomina", result="transfer", to=a["MyInvestor"])
    out = R_HEAD + revolut("09-01", "To Jane Doe", "-50", "0", kind="Transfer") + revolut("09-03", "Nomina", "-60", "0")
    alone = send(c, out)
    assert kind(one(alone, "To Jane Doe")) == ("expense", "Revolut", None, None, "Shopping") and one(alone, "Nomina")["to"] == "MyInvestor"
    c.post("/api/import/clear")
    p = send(c, out, I_HEAD + "TRANSFER INMEDIATA;02/09/2026;50,00EUR;0,00EUR\nTRANSFER INMEDIATA;03/09/2026;60,00EUR;0,00EUR\n")
    assert [(e["kind"], e["from"], e["to"], e["conf"], e["category"]) for e in p["entries"]] == [("transfer", "Revolut", "ImaginBank", "matched", None)] * 2
    assert all("both statements" in e["why"][0] and "rule" in e["why"][1] and "rule" not in e for e in p["entries"])


def test_a_rule_goes_before_what_was_learned_and_the_rules_of_the_file(c, api):  # noqa: F811
    text = R_HEAD + revolut("09-01", "To EUR Liquidez", "-10", "0", kind="Transfer")
    assert one(send(c, text), "To EUR Liquidez")["kind"] == "transfer"
    rule(c, "liquidez", category=cat(api, "Shopping"))
    assert one(send(c, text), "To EUR Liquidez")["kind"] == "expense"


def test_investments_are_never_touched(c, api):  # noqa: F811
    rule(c, "world", category=cat(api, "Shopping"))
    p = send(c, TR)
    assert one(p, "Buy World ETF")["kind"] == "transfer" and one(p, "Fee - World ETF")["category"] is None


def test_a_new_rule_does_not_bring_again_what_you_have(c, api, tmp_path):  # noqa: F811
    save(c, send(c, shops("Box", "Other")))
    db = sqlite3.connect(tmp_path / "finance.db")                           # as what came from Notion: nothing says which row it was
    db.executescript("DELETE FROM movement_lines; DELETE FROM statement_lines")
    db.close()
    rule(c, "box", result="transfer", to=ids(api)[0]["MyInvestor"])
    p = send(c, shops("Box", "Other"))
    assert p["summary"]["new"] == 0


def test_an_archived_account_or_category_is_told(c, api):  # noqa: F811
    a = post(c, "accounts/save", name="Box", type="pocket")["record"]["id"]
    rule(c, "box", result="transfer", to=a)
    rule(c, "shop", category=cat(api, "Shopping"))
    post(c, "accounts/archive", id=a, archived=True)
    post(c, "categories/archive", id=cat(api, "Shopping"), archived=True)
    assert all("is archived" in r["problem"] for r in rules(c)["rules"])
    p = send(c, shops("box", "shop"))
    assert [(e["kind"], e["category"]) for e in p["entries"]] == [("expense", None)] * 2


# ------------------------------------------------------------------ the preview, and older movements
def test_the_preview_and_filling_what_had_no_category(c, api):  # noqa: F811
    p = send(c, shops("Zed one", "Zed two", "Zed three", "Other"))
    save(c, p, overrides={one(p, "Zed two")["id"]: {"category": "Grocery"}, one(p, "Zed three")["id"]: {"category": "Shopping"}})
    typed = add(c, api, "9", text="Zed by hand")
    before = api.load_data()
    draft = {"text": "zed", "result": "expense", "category": cat(api, "Shopping")}
    seen = post(c, "rules/preview", **draft)
    assert (seen["count"], seen["fills"], seen["differs"], seen["same"]) == (4, 1, 2, 1) and api.load_data() == before
    assert {(r["text"], r["now"], r["then"], r["state"]) for r in seen["rows"]} >= {("Zed one", "No category", "Shopping", "fills"), ("Zed two", "Grocery", "Shopping", "differs")}
    dry = post(c, "rules/save", **draft, fill=True, dry_run=True)
    assert dry["summary"] == {"create": 1, "update": 1, "archive": 0, "restore": 0} and api.load_data() == before and rules(c)["rules"] == []
    done = post(c, "rules/save", **draft, fill=True)
    now = lambda: {e["expense"]: e["category"] for e in api.load_data()["expenses"]}
    assert {k: now()[k] for k in ("Zed one", "Zed two", "Zed three", "Zed by hand")} == {
        "Zed one": "Shopping", "Zed two": "Grocery", "Zed three": "Shopping", "Zed by hand": "Uncategorized"}
    assert typed and c.get("/api/history").json["actions"][0]["what"] == "New rule, and used in 1 older movement"
    undo(c, done)
    assert now()["Zed one"] == "Uncategorized" and rules(c)["rules"] == []


def test_undoing_a_rule_respects_what_you_chose_later(c, api):  # noqa: F811
    save(c, send(c, shops("Zed one", "Zed two")))
    done = rule(c, "zed", category=cat(api, "Shopping"), fill=True)
    zed = next(e for e in api.load_data()["expenses"] if e["expense"] == "Zed one")
    post(c, "transactions/edit", section="expenses", id=zed["id"], category="Grocery")
    undo(c, done)
    assert {e["expense"]: e["category"] for e in api.load_data()["expenses"] if "Zed" in e["expense"]} == {"Zed one": "Grocery", "Zed two": "Uncategorized"}


def test_the_preview_knows_the_rules_that_go_before(c, api):  # noqa: F811
    save(c, send(c, shops("Zed one")))
    low = rule(c, "zed", category=cat(api, "Shopping"))
    rule(c, "zed one", category=cat(api, "Grocery"))
    rid = next(r["id"] for r in rules(c)["rules"] if r["text"] == "zed")
    assert low and post(c, "rules/preview", id=rid, text="zed", result="expense", category=cat(api, "Shopping"))["earlier"] == 1


# ------------------------------------------------------------------ forms, history and the rest of the screen
def test_what_makes_no_sense_is_refused(c, api):  # noqa: F811
    a = ids(api)[0]
    for body in ({"text": ""}, {"text": "x"}, {"text": "--"}, {"text": "y" * 300}, {"text": "shop", "result": "check"}, {"text": "shop", "match": "regex"}, {"text": "shop", "result": "refund"},
                 {"text": "shop", "result": "transfer"}, {"text": "shop", "direction": "up"}, {"text": 3}):
        for url in ("rules/save", "rules/preview"):
            assert post(c, url, 400, **{"result": "expense", **body})["message"]
    assert "same account" in rule(c, "box", 409, result="transfer", to=a["Revolut"], account=a["Revolut"])["message"]
    rule(c, "Shop")
    assert "already have a rule" in rule(c, "SHÓP", 409)["message"]
    for url, body in (("save", {"id": "no", "text": "shop", "result": "income"}), ("switch", {"id": "no", "enabled": True}), ("remove", {"id": "no"}), ("person/remove", {"id": "no"})):
        assert "no longer" in post(c, f"rules/{url}", 409, **body)["message"]
    assert len(rules(c)["rules"]) == 1


def test_every_change_can_be_undone_and_is_sent_once(c, api):  # noqa: F811
    look = lambda: rules(c)
    start = look()
    made = post(c, "rules/save", text="shop", result="expense", request_id="a" * 16)
    assert post(c, "rules/save", text="shop", result="expense", request_id="a" * 16)["repeated"] and len(texts(c)) == 1
    rid = rules(c)["rules"][0]["id"]
    seen = look()
    done = [post(c, "rules/save", id=rid, text="shops", result="income"), post(c, "rules/switch", id=rid, enabled=False), post(c, "rules/you", names="Jane Doe\nJ Doe", days="5", fees=False),
            post(c, "rules/person", label="Pat", names=["PAT PARTNER", "P PARTNER"], answer="refund"), post(c, "rules/person", id="pat", label="Patty", names=["PAT PARTNER"], answer=None),
            post(c, "rules/person/remove", id="patty"), post(c, "rules/remove", id=rid)]
    assert texts(c) == [] and rules(c)["you"] == {"names": ["Jane Doe", "J Doe"], "days": 5, "fees": False} and not rules(c)["people"]
    assert "Undo that first" in undo(c, made, 409)["message"]
    for d in reversed(done):
        undo(c, d)
    assert look() == seen
    undo(c, made)
    assert look() == start
    assert post(c, "rules/you", names=start["you"]["names"], days=3)["action_id"] is None


def test_people_and_their_answer(c, api):  # noqa: F811
    post(c, "rules/person", label="Pat", names="PAT PARTNER", answer="refund")
    text = R_HEAD + revolut("09-01", "From Pat Partner", "5", "0", kind="Transfer")
    e, = send(c, text)["entries"]
    assert (e["person"], e["kind"], e["needs_input"]) == ("Pat", "refund", False)
    post(c, "rules/person", id="pat", label="Patty", names="PAT PARTNER", answer="income")
    e, = send(c, text)["entries"]
    assert (e["person"], e["kind"]) == ("Patty", "income")
    assert "already another way" in post(c, "rules/person", 409, label="Sam", names="Pat partner")["message"]


def test_an_answer_that_was_remembered_is_seen_corrected_and_forgotten(c, api):  # noqa: F811
    text = lambda day: R_HEAD + revolut(day, "To Doe", "-5", "77", kind="Transfer")
    post(c, "rules/you", names=["Doe"])
    p = send(c, text("09-01"))
    done = save(c, p, overrides={p["entries"][0]["id"]: {"to": "MyInvestor", "remember": True}})
    r, = rules(c)["learned"]
    assert (r["text"], r["account"], r["to"]) == ("To Doe", "Revolut", "MyInvestor")
    post(c, "rules/save", id=r["id"], fixed=True, text="To Doe", to=ids(api)[0]["ImaginBank"])
    assert send(c, text("09-05"))["entries"][0]["to"] == "ImaginBank"
    post(c, "rules/remove", id=r["id"])
    assert send(c, text("09-05"))["entries"][0]["needs_input"]
    undo(c, done)
    assert rules(c)["learned"] == []


def test_the_rules_are_in_the_export_and_in_the_copy(c, api, tmp_path):  # noqa: F811
    rule(c, "shop")
    assert "rules" in [n.split("_")[1].split(".")[0] for n in list_backups(str(tmp_path))]
    assert [r["pattern"] for r in api.store.export()["tables"]["rules"]["rows"] if r["bank"] is None] == ["shop"]


def test_the_rule_that_the_app_comes_with_is_the_one_of_the_default_file(api, tmp_path):  # noqa: F811
    (tmp_path / "x").mkdir()
    with open(DEFAULT_RULES, encoding="utf-8") as f:
        want = with_learned(parse_own_rules(f.read().encode()), {})
    want.pop("_comment")
    want["imaginbank"]["income_labels"] = dict.fromkeys(want["imaginbank"]["income_labels"], "")        # its text was never used
    got = store_in(tmp_path / "x").rules()
    assert got.pop("_rules") == [] and got == want
