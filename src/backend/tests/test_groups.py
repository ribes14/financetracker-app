"""Groups of categories: grouping never changes a movement nor a total, and everything can be undone. Synthetic data only."""
import io
import json
import zipfile

import pytest

from ft import looks
from tests.test_api import api, sqlite_only  # noqa: F401 (fixture)
from tests.test_by_hand import ids, post, rid, undo
from tests.test_review import DATA, client
from tests.test_sqlite import dump, sql
from tests.test_storage import state

NAMES = ("Entertainment", "Shopping", "Fuel", "Transit", "Flights")
SPENT = [("e4", "REPSOL 1234 MADRID", 50.0, "Fuel"), ("e5", "REPSOL 99 VALENCIA", 30.0, "Fuel"), ("e6", "Metro Card", 12.5, "Transit"), ("e7", "Refund - Skyline Air", -80.0, "Flights"),
         ("e8", "Skyline Air", 200.0, "Flights"), ("e9", "Something odd", 7.0, "")]
LIVED = {**DATA, "categories": [{"id": f"c{n}", "category": name, "monthlyBudget": 100 if name == "Fuel" else 0} for n, name in enumerate(NAMES, 1)],
         "expenses": DATA["expenses"] + [{"id": i, "expense": t, "amount": a, "date": "2026-05-20T00:00:00", "account": "Revolut", "category": c} for i, t, a, c in SPENT]}
CATS = {name: f"c{n}" for n, name in enumerate(NAMES, 1)}

pytestmark = sqlite_only


@pytest.fixture
def c(api):  # noqa: F811
    return client(api, LIVED)


def group(c, name, *cats, code=200, **kw):
    return post(c, "groups/save", code, name=name, categories=[CATS.get(x, x) for x in cats], **kw)


def shown(c):
    """{group: its categories, in order}, as the screen puts them."""
    d = c.get("/api/data").json
    key = lambda x: (x.get("position", 0), x["category"].lower())
    of = lambda g: [x["category"] for x in sorted(d["categories"], key=key) if x.get("group") == g]
    return {**{g["group"]: of(g["id"]) for g in d["groups"]}, None: of(None)}


def places(folder):
    """What can be seen of the categories and groups: a group that is undone leaves nothing."""
    return sql(folder, "SELECT * FROM categories ORDER BY id"), sql(folder, "SELECT * FROM category_groups WHERE archived_at IS NULL ORDER BY id")


# ------------------------------------------------------------------ grouping
def test_grouping_changes_no_movement_and_no_total(c, api, tmp_path):  # noqa: F811
    money = lambda: (sql(tmp_path, "SELECT * FROM movements ORDER BY id"), sql(tmp_path, "SELECT * FROM account_balances ORDER BY 1"),
                     {k: c.get(f"/api/{k}").json for k in ("status", "predictions", "portfolio", "settings", "suggest-categories")})
    was = money()
    done = [group(c, "Transport", "Fuel", "Transit", budget="150"), group(c, "Free time", "Entertainment")]
    d = c.get("/api/data").json
    done.append(post(c, "groups/arrange", groups=[{"id": d["groups"][1]["id"], "name": "Free time", "categories": [{"id": CATS["Shopping"]}, {"id": CATS["Entertainment"]}]},
                                                  {"id": d["groups"][0]["id"], "name": "Transport", "categories": [{"id": CATS["Transit"]}, {"id": CATS["Fuel"]}]}], loose=[{"id": CATS["Flights"]}]))
    assert shown(c) == {"Free time": ["Shopping", "Entertainment"], "Transport": ["Transit", "Fuel"], None: ["Flights"]}
    assert money() == was
    for r in reversed(done):
        undo(c, r)
    assert shown(c) == {None: sorted(NAMES)} and money() == was


def test_without_groups_the_data_is_as_before(c):
    d = c.get("/api/data").json
    assert d["groups"] == [] and all(set(x) == {"id", "category", "monthlyBudget", "expenseThisMonth", "usage"} for x in d["categories"])


def test_the_budget_of_a_group_is_its_own(c):
    group(c, "Transport", "Fuel", budget="1.250,50")
    d = c.get("/api/data").json
    assert d["groups"][0]["monthlyBudget"] == 1250.5 and c.get("/api/settings").json["budgets"] == {"Fuel": 100.0}
    gid = d["groups"][0]["id"]
    r = post(c, "groups/budgets", budgets={gid: ""})
    assert c.get("/api/data").json["groups"][0]["monthlyBudget"] is None
    undo(c, r)
    c.post("/api/settings", json={"budgets": {"Fuel": 60}})             # what is saved of the categories does not touch it
    assert c.get("/api/data").json["groups"][0]["monthlyBudget"] == 1250.5
    post(c, "groups/budgets", 400, budgets={gid: "-5"})


def test_every_change_can_be_undone_simulated_and_sent_once(c, api, tmp_path):  # noqa: F811
    gid = group(c, "Transport", "Fuel", "Transit", color="blue", icon="car")["record"]["id"]
    layout = {"groups": [{"id": gid, "name": "Moving", "categories": [{"id": CATS["Transit"]}]}, {"name": "New one", "color": "red", "icon": "star", "categories": [
        {"id": CATS["Fuel"]}, {"name": "Coffee", "color": "brown", "icon": "cup"}]}], "loose": [{"id": CATS[n]} for n in ("Shopping", "Flights", "Entertainment")]}
    for url, body in (("groups/save", {"id": gid, "name": "Trips", "color": "red", "icon": "plane", "budget": "20", "categories": [CATS["Flights"], CATS["Fuel"]]}),
                      ("groups/save", {"name": "Other", "categories": [CATS["Fuel"]]}), ("groups/remove", {"id": gid}), ("groups/budgets", {"budgets": {gid: 5}}),
                      ("groups/arrange", layout), ("categories/save", {"id": CATS["Fuel"], "name": "Petrol", "group": None, "color": "pink", "icon": "fuel"}),
                      ("categories/save", {"name": "Bikes", "group": gid}),
                      ("categories/move", {"from": CATS["Fuel"], "ids": ["e4"], "new": {"name": "Car", "group": gid}, "rules": ["repsol 1234"]})):
        was, all_ = places(tmp_path), dump(tmp_path)
        assert post(c, url, dry_run=True, **body)["changes"] and dump(tmp_path) == all_, url
        one = rid()
        done = post(c, url, request_id=one, **body)
        assert done["action_id"] and post(c, url, request_id=one, **body)["repeated"] and places(tmp_path) != was, url
        a = c.get("/api/history").json["actions"][0]
        assert a["title"] and a["what"], url
        undo(c, done)
        assert places(tmp_path) == was, url


def test_removing_a_group_keeps_its_categories(c, tmp_path):
    gid = group(c, "Transport", "Fuel", "Transit", budget="50")["record"]["id"]
    post(c, "categories/archive", id=CATS["Transit"], archived=True)
    assert c.get("/api/data").json["archived"]["categories"][0]["group"] == gid        # its past is still of the group
    done = post(c, "groups/remove", id=gid)
    assert shown(c) == {None: ["Entertainment", "Flights", "Fuel", "Shopping"]} and post(c, "groups/remove", id=gid)["action_id"] is None
    post(c, "categories/archive", id=CATS["Transit"], archived=False)
    assert "Transit" in shown(c)[None]
    again = group(c, "transport", "Fuel")                                              # the name is free, and it starts again
    assert again["record"]["id"] == gid and c.get("/api/data").json["groups"][0]["monthlyBudget"] is None
    assert "Undo that first" in post(c, "history/undo", 409, id=done["action_id"])["message"]


def test_what_makes_no_sense_is_refused(c):
    gid = group(c, "Transport", "Fuel")["record"]["id"]
    assert "already a group" in group(c, "TRANSPORT", code=409)["message"]
    post(c, "groups/save", 400, name=" ")
    post(c, "groups/save", 400, name="X", color="#ff0000")
    post(c, "groups/save", 400, name="X", icon="<svg>")
    post(c, "groups/save", 409, name="X", categories=["nope"])
    post(c, "groups/save", 409, id="nope", name="X")
    post(c, "categories/save", 409, name="X", group="nope")
    every = [{"id": i} for i in CATS.values()]
    for body in ({"groups": [], "loose": every}, {"groups": [{"id": gid, "name": "T", "categories": []}], "loose": every[1:]},
                 {"groups": [{"id": gid, "name": "T", "categories": [every[0]]}], "loose": every}):
        assert "changed meanwhile" in post(c, "groups/arrange", 409, **body)["message"]
    assert shown(c)["Transport"] == ["Fuel"]


def test_a_later_change_is_not_lost_when_undoing(c):
    first = group(c, "Transport", "Fuel")
    second = post(c, "categories/save", id=CATS["Transit"], name="Transit", group=first["record"]["id"])
    assert "other categories in it" in post(c, "history/undo", 409, id=first["action_id"])["message"]
    undo(c, second)
    undo(c, first)
    # the name of a category and its place are different things: one does not wait for the other
    renamed = post(c, "categories/save", id=CATS["Fuel"], name="Petrol")
    group(c, "Transport", "Fuel")
    undo(c, renamed)
    assert shown(c)["Transport"] == ["Fuel"]


def test_the_losses_of_investments_can_be_in_a_group(c, api, tmp_path):  # noqa: F811
    loss = post(c, "categories/save", name="Investment")["record"]["id"]
    group(c, "Money", loss)
    post(c, "categories/save", id=loss, name="Bad days")
    d = c.get("/api/data").json
    assert next(x for x in d["categories"] if x["id"] == loss)["role"] == "investment_loss" and shown(c)["Money"] == ["Bad days"]


# ------------------------------------------------------------------ looks
def test_a_category_goes_on_looking_the_same_with_another_name(c):
    find = lambda i: next(x for x in c.get("/api/data").json["categories"] if x["id"] == i)
    done = post(c, "categories/save", id=CATS["Shopping"], name="Things")
    assert (find(CATS["Shopping"])["color"], find(CATS["Shopping"])["icon"]) == looks.NAMED["Shopping"]
    undo(c, done)
    assert "color" not in find(CATS["Shopping"])
    mine = post(c, "categories/save", name="Errands")["record"]["id"]       # a name without a look of its own
    color, icon = looks.of_name("Errands")
    post(c, "categories/save", id=mine, name="Odds and ends")
    assert (find(mine)["color"], find(mine)["icon"], icon) == (color, "letter", "letter")
    color, icon = looks.of_name("Transit")
    r = post(c, "categories/save", id=CATS["Transit"], name="Transit", color=color, icon=icon)
    assert r["action_id"] is None                                       # the form says how it already looks


# ------------------------------------------------------------------ dividing a category
def test_dividing_a_category_by_shop(c, tmp_path):
    shops = c.get(f"/api/categories/shops?id={CATS['Fuel']}").json["shops"]
    assert [(s["ids"], s["total"], s["rule"]) for s in shops] == [(["e4"], 50.0, "repsol"), (["e5"], 30.0, "repsol")]
    r = post(c, "categories/move", **{"from": CATS["Fuel"]}, ids=["e4", "e5"], new={"name": "Car", "color": "red", "icon": "car"}, rules=["repsol"])
    new = r["record"]["id"]
    kept = {e["id"]: e["category"] for e in c.get("/api/data").json["expenses"]}
    assert (kept["e4"], kept["e5"]) == ("Car", "Car")
    rule = c.get("/api/rules").json["rules"][0]
    assert (rule["text"], rule["category"], rule["direction"], rule["match"]) == ("repsol", "Car", "out", "contains")
    a = c.get("/api/history").json["actions"][0]
    assert (a["type"], a["title"], a["what"]) == ("move", "Fuel → Car", "2 movements moved")
    # what you change by hand afterwards stays when it is undone
    post(c, "transactions/edit", section="expenses", id="e4", category="Shopping")
    undo(c, r)
    kept = {e["id"]: e["category"] for e in c.get("/api/data").json["expenses"]}
    assert (kept["e4"], kept["e5"]) == ("Shopping", "Fuel")
    assert c.get("/api/rules").json["rules"] == [] and "Car" not in shown(c)[None]


def test_a_new_category_that_you_go_on_using_stays_after_the_undo(c):
    r = post(c, "categories/move", **{"from": CATS["Fuel"]}, ids=["e4"], new={"name": "Car"})
    post(c, "transactions/edit", section="expenses", id="e6", category="Car")
    undo(c, r)
    kept = {e["id"]: e["category"] for e in c.get("/api/data").json["expenses"]}
    assert (kept["e4"], kept["e6"]) == ("Fuel", "Car") and "Car" in shown(c)[None]


def test_an_archived_category_that_comes_back_and_is_used_stays_after_the_undo(c):
    for used in (False, True):
        post(c, "categories/archive", id=CATS["Transit"], archived=True)
        r = post(c, "categories/move", **{"from": CATS["Fuel"]}, ids=["e4"], new={"name": "Transit"})
        if used:
            post(c, "transactions/edit", section="expenses", id="e5", category="Transit")
        undo(c, r)
        assert ("Transit" in shown(c)[None]) is used
        if not used:
            post(c, "categories/archive", id=CATS["Transit"], archived=False)


def test_a_rule_for_the_same_shop_changes_instead_of_repeating(c):
    old = post(c, "rules/save", text="Repsol", result="expense", category=CATS["Fuel"])
    r = post(c, "categories/move", **{"from": CATS["Fuel"]}, ids=["e4"], to=CATS["Transit"], rules=["repsol"])
    assert [(x["text"], x["category"]) for x in c.get("/api/rules").json["rules"]] == [("Repsol", "Transit")]
    undo(c, r)
    assert [x["category"] for x in c.get("/api/rules").json["rules"]] == ["Fuel"]
    undo(c, old)


def test_what_cannot_be_moved(c, api):  # noqa: F811
    before = state(api.store)
    for code, body in ((409, {"from": CATS["Fuel"], "ids": ["e6"], "to": CATS["Transit"]}), (409, {"from": CATS["Fuel"], "ids": ["e4"], "to": CATS["Fuel"]}),
                       (409, {"from": CATS["Fuel"], "ids": ["e4"], "new": {"name": "transit"}}), (400, {"from": CATS["Fuel"], "ids": [], "to": CATS["Transit"]}),
                       (400, {"from": CATS["Fuel"], "ids": ["e4"]}), (400, {"from": CATS["Fuel"], "ids": ["e4"], "to": CATS["Transit"], "rules": ["x"]}), (409, {"from": "nope", "ids": ["e4"], "to": CATS["Transit"]})):
        post(c, "categories/move", code, **body)
    assert state(api.store) == before
    assert c.get("/api/categories/shops?id=nope").status_code == 409


# ------------------------------------------------------------------ where to start
def test_a_proposal_for_what_you_have(c, tmp_path):
    before = dump(tmp_path)
    p = c.get("/api/groups/suggest").json
    assert dump(tmp_path) == before and not p["new"]
    assert [(g["name"], [x["id"] for x in g["categories"]]) for g in p["groups"]] == [("Transport", [CATS[n] for n in ("Fuel", "Transit", "Flights")])]
    done = post(c, "groups/arrange", groups=p["groups"], loose=p["loose"])
    assert shown(c) == {"Transport": ["Fuel", "Transit", "Flights"], None: ["Entertainment", "Shopping"]}
    undo(c, done)
    assert shown(c) == {None: sorted(NAMES)}


def test_an_empty_app_can_start_with_a_first_set(api, tmp_path):  # noqa: F811
    c = api.app.test_client()
    p = c.get("/api/groups/suggest").json
    assert p["new"] and all(g["color"] in looks.COLORS and g["icon"] in looks.ICONS for g in p["groups"] + [x for g in p["groups"] for x in g["categories"]])
    done = post(c, "groups/arrange", groups=p["groups"], loose=p["loose"])
    assert shown(c)["Food"] == ["Groceries", "Dining", "Coffee"] and not shown(c)[None]
    undo(c, done)
    assert shown(c) == {None: []} and sql(tmp_path, "SELECT count(*) FROM categories") == [(0,)]


# ------------------------------------------------------------------ taking it away
def test_the_groups_are_in_the_export(c):
    gid = group(c, "Transport", "Fuel", budget="150")["record"]["id"]
    z = zipfile.ZipFile(io.BytesIO(c.get("/api/export").data))
    t = json.loads(z.read("data.json"))["tables"]
    assert t["category_groups"][0]["monthly_budget_minor"] == 15000 and next(x for x in t["categories"] if x["name"] == "Fuel")["group_id"] == gid
    sheet = z.read("csv/categories.csv").decode("utf-8-sig").splitlines()
    assert "group_id,group," in sheet[0] and any(f"{gid},Transport" in line for line in sheet)
