"""Which storage this installation uses.

STORAGE decides, if it is written. Without it, a new installation keeps its data in its own database, and one that was
already working goes on with what it had: an update must never open an empty app. It is known by what is in the data
folder. Notion mode leaves JSON files that the database never writes, and before its first sync it at least has a token.
With a database and traces of Notion, the last one used counts: every start writes it down in `storage_in_use`, which
also goes in the safety copies. If it is not written, the app is older than this rule, when Notion was the default.
"""
import os
from dataclasses import dataclass

from ..backup import LAST_USED
from ..migrate import DB_NAME

NOTION, SQLITE = "notion", "sqlite"
# rules.json is not here: both write it
NOTION_FILES = (os.path.join("processed", "finance_data.json"), "journal.json", "trades.json", "learned.json", "coverage.json", "settings.json")


@dataclass
class Choice:
    name: str
    asked: bool         # was it written in STORAGE, or worked out?


def _last_used(data_dir):
    try:
        with open(os.path.join(data_dir, LAST_USED), encoding="utf-8") as f:
            return f.read().strip()
    except (OSError, ValueError):
        return ""


def choose(data_dir: str, env=os.environ) -> Choice:
    """Only looks: nothing is written. The name may not be valid if STORAGE is not."""
    asked = env.get("STORAGE", "").strip().lower()
    if asked:
        return Choice(asked, True)
    files = any(os.path.exists(os.path.join(data_dir, f)) for f in NOTION_FILES)
    token = bool(env.get("NOTION_TOKEN", "").strip())
    if not files and not token:
        return Choice(SQLITE, False)
    if not os.path.exists(os.path.join(data_dir, DB_NAME)):
        return Choice(NOTION, False)
    last = _last_used(data_dir)
    return Choice(last if last in (NOTION, SQLITE) else NOTION, False)


def remember(data_dir: str, name: str) -> None:
    if _last_used(data_dir) == name:
        return
    path = os.path.join(data_dir, LAST_USED)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        f.write(name + "\n")
    os.replace(path + ".tmp", path)
