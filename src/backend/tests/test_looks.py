"""The names that go together, the looks that the page draws, and the text of the rule of a shop."""
import os
import re

import pytest

from ft import groups, looks
from ft.storage.sqlite_groups import _common_text


def test_the_page_draws_every_colour_and_icon():
    with open(os.path.join(os.path.dirname(looks.__file__), "..", "..", "frontend", "looks.js"), encoding="utf-8") as f:
        text = f.read()
    keys = lambda name: re.findall(r"^  (\w+):", re.search(rf"const {name} = \{{\n(.*?)\n\}};", text, re.S).group(1), re.M)
    assert tuple(keys("COLORS")) == looks.COLORS and ("letter", *keys("ICONS")) == looks.ICONS
    named = {n: (a, b) for n, a, b in re.findall(r"^  (\w+): \['(\w+)', '(\w+)'\]", text, re.M)}
    assert named == looks.NAMED and tuple(re.findall(r"'(\w+)'", re.search(r"const TINTS = \[(.*?)\]", text).group(1))) == looks.TINTS


@pytest.mark.parametrize("key,texts,rule", [
    ("repsol", ["REPSOL 1234 MADRID", "Repsol 99"], "repsol"), ("amazon", ["WWW.AMAZON*AB12", "Amazon.es*Z9"], "amazon"),
    ("cafe sol", ["CAFE 12 SOL", "CAFE 9 SOL"], "cafe"), ("ab", ["AB 1", "AB 2"], None), ("repsol 1234 madrid", ["REPSOL 1234 MADRID"], "repsol")])
def test_the_text_of_the_rule_of_a_shop(key, texts, rule):
    assert _common_text(key, texts) == rule


@pytest.mark.parametrize("names,together", [
    (("Travel", "Transportation", "Bills", "Home", "Gym", "Wellness", "Debts", "Investment", "Grocery"), [{"Travel", "Transportation"}, {"Bills", "Home"}, {"Gym", "Wellness"}, {"Debts", "Investment"}]),
    (("Supermercado", "Restaurantes", "Gasolina", "Vuelos", "Ropa"), [{"Supermercado", "Restaurantes"}, {"Gasolina", "Vuelos"}]), (("Pets", "Kids"), [])])
def test_the_names_that_go_together(names, together):
    p = groups.suggest([{"id": n, "category": n} for n in names])
    found = [{c["id"] for c in g["categories"]} for g in p["groups"]]
    assert sorted(map(sorted, found)) == sorted(map(sorted, together))
    assert sorted(names) == sorted([c["id"] for g in p["groups"] for c in g["categories"]] + [c["id"] for c in p["loose"]])
