"""Which storage the app opens. Above all: an update never shows an empty app to someone who had data. Synthetic data only."""
import importlib
import json
import tarfile
import threading

import pytest

from ft.backup import make_backup
from ft.storage import StorageError, open_storage
from ft.storage.choice import NOTION_FILES, choose
from ft.storage.notion import NotionStorage
from ft.storage.notion_ids import SECTIONS
from ft.storage.sqlite import SqliteStorage
from tests.storages import notion
from tests.test_backup import tree
from tests.test_review import DATA


@pytest.fixture(autouse=True)
def nothing_configured(monkeypatch):
    for k in ("STORAGE", "NOTION_TOKEN", "APP_PASSWORD"):
        monkeypatch.delenv(k, raising=False)


def start(folder):
    return open_storage(str(folder), threading.RLock())


def test_what_is_written_in_storage_always_counts(tmp_path, monkeypatch):
    notion(tmp_path, DATA)
    monkeypatch.setenv("NOTION_TOKEN", "x")
    for section in SECTIONS:
        monkeypatch.setenv(f"NOTION_DB_{section.upper()}", "x")
    for value, kind in ((" SQLite ", SqliteStorage), ("Notion", NotionStorage), ("sqlite", SqliteStorage)):
        monkeypatch.setenv("STORAGE", value)
        s = start(tmp_path)
        assert type(s) is kind and s.notice is None
    monkeypatch.setenv("STORAGE", "postgres")
    with pytest.raises(StorageError, match="use sqlite or notion"):
        start(tmp_path)


def test_a_new_installation_uses_the_database_and_goes_on_with_it(tmp_path, monkeypatch):
    for empty in (None, "", "  "):
        if empty is not None:
            monkeypatch.setenv("STORAGE", empty)
            monkeypatch.setenv("NOTION_TOKEN", empty)
        s = start(tmp_path)
        assert type(s) is SqliteStorage and s.notice is None
    monkeypatch.setenv("NOTION_TOKEN", "x")                         # added later, to bring the data from Notion
    assert type(start(tmp_path)) is SqliteStorage


@pytest.mark.parametrize("file", NOTION_FILES)
def test_an_installation_with_data_of_notion_goes_on_with_it_and_says_so(tmp_path, capsys, file):
    (tmp_path / "processed").mkdir()
    (tmp_path / file).write_text("{}")
    s = start(tmp_path)
    assert type(s) is NotionStorage and "STORAGE=notion" in s.notice and s.notice in capsys.readouterr().out
    assert not (tmp_path / "finance.db").exists()


def test_a_token_before_the_first_sync_is_enough(tmp_path, monkeypatch):
    monkeypatch.setenv("NOTION_TOKEN", "x")
    assert choose(str(tmp_path)).name == "notion"
    SqliteStorage(str(tmp_path), threading.RLock())                 # just migrated, or an old test: nobody uses it
    assert choose(str(tmp_path)).name == "notion"


def test_everything_notion_mode_writes_is_a_trace(tmp_path):
    """If it starts to write another file, it has to be recognised too."""
    s, _ = notion(tmp_path, DATA)
    s.edit("expenses", "e1", {"text": "x"})
    s.save_settings({"savings_target": 5.0})
    s.mark_covered([{"bank": "Revolut", "to": "2026-01-01"}])
    s.save_analysis({"a": {"id": "a", "date": "2026-02-01", "side": "BUY", "asset": "X", "name": "X", "shares": 1.0, "price": 1.0, "amount": 1.0,
                           "fee": 0.0, "tax": 0.0}}, {"bar": "1"})
    s.rules()
    assert set(tree(tmp_path)) - {"rules.json"} == set(NOTION_FILES)


def test_with_both_the_last_one_used_counts(tmp_path, monkeypatch):
    notion(tmp_path, DATA)
    SqliteStorage(str(tmp_path), threading.RLock())                 # migrated, but nobody has said to use it
    assert type(start(tmp_path)) is NotionStorage
    monkeypatch.setenv("STORAGE", "sqlite")
    start(tmp_path)
    monkeypatch.delenv("STORAGE")                                   # cleaning .env once Notion is not needed: nothing changes
    assert type(start(tmp_path)) is SqliteStorage
    monkeypatch.setenv("STORAGE", "notion")
    start(tmp_path)
    monkeypatch.delenv("STORAGE")
    assert type(start(tmp_path)) is NotionStorage


def test_a_copy_restored_in_an_empty_folder_opens_the_storage_it_was_made_with(tmp_path, monkeypatch):
    notion(tmp_path / "a", DATA)
    monkeypatch.setenv("STORAGE", "sqlite")
    start(tmp_path / "a")
    monkeypatch.delenv("STORAGE")
    name = make_backup(str(tmp_path / "a"), "manual")
    with tarfile.open(tmp_path / "a" / "backups" / name) as tar:
        tar.extractall(tmp_path / "b", filter="data")
    assert type(start(tmp_path / "b")) is SqliteStorage


def test_a_restored_copy_without_database_opens_what_it_has(tmp_path):
    start(tmp_path)
    (tmp_path / "finance.db").unlink()
    notion(tmp_path, DATA)
    s = start(tmp_path)
    assert type(s) is NotionStorage and len(s.load()["expenses"]) == 3


def test_looking_writes_nothing(tmp_path):
    notion(tmp_path, DATA)
    before = tree(tmp_path)
    choose(str(tmp_path))
    assert tree(tmp_path) == before


def test_the_app_tells_the_screens_where_the_data_is(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    notion(tmp_path, DATA)
    import app
    app = importlib.reload(app)
    said = app.app.test_client().get("/api/data").json
    assert len(said["expenses"]) == 3 and said["storage"]["kind"] == "notion" and "STORAGE=notion" in said["storage"]["notice"]
    monkeypatch.setenv("STORAGE", "notion")
    app = importlib.reload(app)
    assert app.app.test_client().get("/api/data").json["storage"] == {"kind": "notion", "notice": None}
    assert "finance.db" not in json.dumps(list(tree(tmp_path)))
