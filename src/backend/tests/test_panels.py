"""Month and Year add up the same with groups and without them. It runs the code of the page. Synthetic data only."""
import json
import os
import shutil
import subprocess

import pytest

from tests.test_api import api, sqlite_only  # noqa: F401 (fixture)
from tests.test_by_hand import post
from tests.test_groups import CATS, LIVED, group
from tests.test_review import client

pytestmark = [sqlite_only, pytest.mark.skipif(not shutil.which("node"), reason="it needs node")]


def page(*cases):
    here = os.path.dirname(os.path.abspath(__file__))
    r = subprocess.run(["node", os.path.join(here, "panels.js")], input=json.dumps({"cases": cases}), capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def shown(c, account="ALL"):
    data = c.get("/api/data").json
    return {"data": {**data, "budgets": c.get("/api/settings").json.get("budgets", {})}, "account": account}


@pytest.fixture
def c(api):  # noqa: F811
    more = [{"id": "o1", "expense": "City Metro", "amount": 9.99, "date": "2025-12-31T00:00:00", "account": "ImaginBank", "category": "Transit"},
            {"id": "o2", "expense": "Refund - Skyline Air", "amount": -300, "date": "2026-06-01T00:00:00", "account": "Revolut", "category": "Flights"}]
    return client(api, {**LIVED, "expenses": LIVED["expenses"] + more})


def test_the_totals_are_the_same_with_and_without_groups(c):
    accounts = ("ALL", "Revolut", "ImaginBank")
    without = [shown(c, a) for a in accounts]
    group(c, "Transport", "Fuel", "Transit", "Flights")
    group(c, "Free time", "Entertainment", budget="70")
    post(c, "categories/archive", id=CATS["Transit"], archived=True)                    # its past is still counted, in its group
    found = page(*without, *[shown(c, a) for a in accounts])
    for before, after in zip(found[:3], found[3:]):
        assert not before["groups"] and after["groups"] and before["periods"].keys() == after["periods"].keys()
        for p, was in before["periods"].items():
            now = after["periods"][p]
            assert now["spent"] == now["flat"] == was["spent"] == was["flat"] and now["leaves"] == was["leaves"], p
            assert now["river"] == was["river"] and set(now["rivers"]) == {was["river"]}, p
    everything = found[3]["periods"]
    assert everything["2026"]["spent"] == round(sum(e["amount"] for e in c.get("/api/data").json["expenses"] if e["date"] > "2026") * 100)
    assert "Transport" in everything["2026"]["ends"] and "Fuel" not in everything["2026"]["ends"]


def test_no_budget_is_counted_twice(c):
    c.post("/api/settings", json={"budgets": {"Fuel": 60, "Transit": 40, "Shopping": 30}})
    first = shown(c)
    group(c, "Transport", "Fuel", "Transit", "Flights")
    second = shown(c)
    post(c, "groups/budgets", budgets={second["data"]["groups"][0]["id"] if second["data"]["groups"] else "": 75})
    assert [x["budgets"] for x in page(first, second, shown(c))] == [13000, 13000, 10500]
