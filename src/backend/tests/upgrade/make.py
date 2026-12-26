"""Only runs in the version before accounts had a type: see session.py."""
import json
import os
import re
import shutil
import sqlite3

from tests.test_notion_import import used  # noqa: F401 (fixture)
from tests.upgrade.session import visit

HERE = os.path.dirname(os.path.abspath(__file__))


def test_make(used, tmp_path):  # noqa: F811
    assert used.migrate("--ejecutar")[0] == 0
    db = sqlite3.connect(used.base)
    assert db.execute("PRAGMA user_version").fetchone() == (2,)
    text = "\n".join(db.iterdump())
    db.close()
    known = {}
    short = lambda m: known.setdefault(m[0], f"x{len(known) + 1:04d}")
    text = re.sub(r"\b[0-9a-f]{8}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{12}\b", short, text)
    with open(os.path.join(HERE, "from_notion.sql"), "w", encoding="utf-8") as f:
        f.write(text + "\nPRAGMA user_version = 2;\n")
    shutil.copy(used.folder / "rules.json", HERE)
    # the same database as the test will use, and not the one it comes from
    os.remove(used.base)
    db = sqlite3.connect(used.base)
    db.executescript(open(os.path.join(HERE, "from_notion.sql"), encoding="utf-8").read())
    db.close()
    answers = visit(used.app("sqlite").app.test_client())
    with open(os.path.join(HERE, "answers.json"), "w", encoding="utf-8") as f:
        f.write("[\n" + ",\n".join(json.dumps(a, ensure_ascii=False, sort_keys=True) for a in answers) + "\n]\n")
