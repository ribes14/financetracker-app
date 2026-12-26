"""Creating and updating finance.db, and its safety copies. Made-up data only."""
import os
import shutil
import sqlite3
import tarfile

import pytest

from ft import backup, migrate
from ft.migrate import MigrationError


def never():
    raise AssertionError("no copy was expected")


@pytest.fixture
def scripts(tmp_path):
    folder = tmp_path / "migrations"
    shutil.copytree(migrate.FOLDER, folder)
    return folder


def content(path):
    db = sqlite3.connect(path)
    try:
        return list(db.iterdump()), db.execute("PRAGMA user_version").fetchone()[0]
    finally:
        db.close()


def add_category(path):
    db = migrate.connect(path)
    db.execute("INSERT INTO categories (id, name) VALUES ('c1', 'Food')")
    db.close()


def test_a_new_database_needs_no_copy_and_starting_again_changes_nothing(tmp_path):
    path = str(tmp_path / "finance.db")
    latest = len(os.listdir(migrate.FOLDER))
    assert migrate.migrate(path, never) == latest
    assert os.stat(path).st_mode & 0o777 == 0o600
    add_category(path)
    before = content(path)
    assert migrate.migrate(path, never) == latest and content(path) == before


def test_an_update_copies_first_and_keeps_the_data(tmp_path, scripts):
    path = str(tmp_path / "finance.db")
    v = migrate.migrate(path, never, str(scripts))
    add_category(path)
    (scripts / f"{v + 1:04d}_color.sql").write_text("ALTER TABLE categories ADD COLUMN shade TEXT")
    made = []
    assert migrate.migrate(path, lambda: made.append(backup.make_backup(str(tmp_path), "migration")), str(scripts)) == v + 1
    db = migrate.connect(path)
    assert db.execute("SELECT name, shade FROM categories").fetchall() == [("Food", None)]
    db.close()
    with tarfile.open(tmp_path / "backups" / made[0]) as tar:
        assert tar.getnames() == ["finance.db"]


@pytest.mark.parametrize("second", ["CREATE TABLE broken (;", "INSERT INTO account_identifiers VALUES ('iban', 'x', 'nobody', 'user')"])
def test_a_failed_update_changes_nothing_not_even_the_steps_that_worked(tmp_path, scripts, second):
    path = str(tmp_path / "finance.db")
    v = migrate.migrate(path, never, str(scripts))
    add_category(path)
    before = content(path)
    (scripts / f"{v + 1:04d}_good.sql").write_text("CREATE TABLE good (x TEXT) STRICT; -- no line end")
    (scripts / f"{v + 2:04d}_bad.sql").write_text(second)
    with pytest.raises(MigrationError, match="left as it was"):
        migrate.migrate(path, lambda: None, str(scripts))
    assert content(path) == before


def test_no_copy_no_update(tmp_path, scripts):
    path = str(tmp_path / "finance.db")
    v = migrate.migrate(path, never, str(scripts))
    before = content(path)
    (scripts / f"{v + 1:04d}_more.sql").write_text("CREATE TABLE more (x TEXT) STRICT;")

    def full():
        raise backup.BackupError("disk full")
    with pytest.raises(backup.BackupError):
        migrate.migrate(path, full, str(scripts))
    assert content(path) == before


def test_a_failed_creation_leaves_no_file(tmp_path, scripts):
    (scripts / "0001_initial.sql").write_text("CREATE TABLE broken (;")
    with pytest.raises(MigrationError):
        migrate.migrate(str(tmp_path / "finance.db"), never, str(scripts))
    assert not (tmp_path / "finance.db").exists()


def test_a_database_from_a_newer_app_is_refused_and_untouched(tmp_path):
    path = str(tmp_path / "finance.db")
    migrate.migrate(path, never)
    db = migrate.connect(path)
    db.execute("PRAGMA user_version = 99")
    db.close()
    before = content(path)
    with pytest.raises(MigrationError, match="newer version of the app"):
        migrate.migrate(path, never)
    assert content(path) == before


def test_a_file_that_is_not_ours_is_refused(tmp_path):
    path = tmp_path / "finance.db"
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE other (x)")
    db.close()
    with pytest.raises(MigrationError, match="not a database of this app"):
        migrate.migrate(str(path), never)
    path.write_text("this is just text, long enough to be read as a header" * 5)
    with pytest.raises(MigrationError):
        migrate.migrate(str(path), never)


def test_gaps_in_the_migrations_are_noticed(tmp_path, scripts):
    (scripts / "0009_far.sql").write_text("SELECT 1;")
    with pytest.raises(MigrationError, match="missing or repeated"):
        migrate.migrate(str(tmp_path / "finance.db"), never, str(scripts))


# ------------------------------------------------------------------ copies
def test_the_copy_has_the_database_as_it_was_before_an_unfinished_change(tmp_path):
    path = str(tmp_path / "finance.db")
    migrate.migrate(path, never)
    add_category(path)
    busy = migrate.connect(path)
    busy.execute("BEGIN IMMEDIATE")
    busy.execute("INSERT INTO categories (id, name) VALUES ('c2', 'Half')")
    (tmp_path / "rules.json").write_text("{}")
    name = backup.make_backup(str(tmp_path), "edit")
    busy.execute("ROLLBACK")
    busy.close()
    out = tmp_path / "out"
    with tarfile.open(tmp_path / "backups" / name) as tar:
        assert sorted(tar.getnames()) == ["finance.db", "rules.json"]
        tar.extractall(out, filter="data")
    assert content(out / "finance.db") == content(path)
    assert os.listdir(tmp_path / "backups") == [name]


@pytest.mark.parametrize("damage", ["text", "page"])
def test_a_damaged_database_gives_no_copy(tmp_path, damage):
    path = tmp_path / "finance.db"
    migrate.migrate(str(path), never)
    raw = bytearray(path.read_bytes())
    if damage == "text":
        raw = b"not a database at all" * 100
    else:
        raw[4096 * 3:4096 * 5] = b"\xff" * 8192
    path.write_bytes(raw)
    with pytest.raises(backup.BackupError, match="Nothing was changed"):
        backup.make_backup(str(tmp_path), "edit")
    assert os.listdir(tmp_path / "backups") == []
