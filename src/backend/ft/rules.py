import copy
import json
import os
import shutil

from .storage.base import StorageError

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_RULES = os.path.join(HERE, "rules.default.json")
_EMPTY = {"own_names": list, "own_ibans": dict, "revolut": dict, "imaginbank": dict, "people": dict, "match_window_days": lambda: 3}


def load_rules(data_dir: str) -> dict:
    """The rules of the user, merged with learned data."""
    return with_learned(load_own_rules(data_dir), load_learned(data_dir))


def load_own_rules(data_dir: str) -> dict:
    """Load user rules from the data volume (seeding from defaults on first run). A file that exists is never written:
    what it lacks counts as empty, and if it cannot be understood the error says so."""
    path = os.path.join(data_dir, "rules.json")
    if not os.path.exists(path):
        os.makedirs(data_dir, exist_ok=True)
        shutil.copyfile(DEFAULT_RULES, path + ".tmp")
        os.replace(path + ".tmp", path)         # in one step: cut off half-way it would leave a damaged file
    with open(path, "rb") as f:
        return parse_own_rules(f.read())


def parse_own_rules(raw: bytes) -> dict:
    """What a rules.json says, with what it lacks as empty. StorageError if it is damaged."""
    try:
        rules = json.loads(raw.decode("utf-8"))
    except json.JSONDecodeError as ex:
        raise _damaged(f"line {ex.lineno}, column {ex.colno}: {ex.msg}") from ex
    except UnicodeDecodeError as ex:
        raise _damaged("it is not UTF-8 text") from ex
    if not isinstance(rules, dict):
        raise _damaged("it has to be a JSON object: { ... }")
    for key, empty in _EMPTY.items():
        if rules.get(key) is None:
            rules[key] = empty()
        elif empty is dict and not isinstance(rules[key], dict):
            raise _damaged(f'"{key}" has to be a JSON object: {{ ... }}')
    for bank in ("revolut", "imaginbank"):
        rules[bank] = {k: v for k, v in rules[bank].items() if v is not None}
    return rules


def _damaged(why):
    return StorageError(f"Your rules cannot be read, so nothing was done. Correct rules.json in the data volume, or bring it back "
                        f"from a backup ({why})")


def read_own_rules(data_dir: str):
    """The file of the user, as it is, or None."""
    try:
        with open(os.path.join(data_dir, "rules.json"), "rb") as f:
            return f.read()
    except FileNotFoundError:
        return None


def with_learned(rules: dict, learned: dict) -> dict:
    rules = copy.deepcopy(rules)
    for iban, acc in learned.get("ibans", {}).items():
        rules["own_ibans"].setdefault(iban, acc)
    rules["_cards"] = learned.get("cards", {})
    rules["_learned_hints"] = learned.get("hints", [])
    rules["_learned_people"] = learned.get("people", {})
    rules["_shop_types"] = learned.get("shop_types", {})
    return rules


def _learned_path(data_dir):
    return os.path.join(data_dir, "learned.json")


def load_learned(data_dir: str) -> dict:
    try:
        with open(_learned_path(data_dir), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"ibans": {}, "hints": []}


def save_learned(data_dir: str, learned: dict) -> None:
    os.makedirs(data_dir, exist_ok=True)
    tmp = _learned_path(data_dir) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(learned, f, indent=2, ensure_ascii=False)
    os.replace(tmp, _learned_path(data_dir))
