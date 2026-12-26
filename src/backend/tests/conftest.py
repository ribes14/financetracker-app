import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _no_fsync(monkeypatch):
    """Waiting for the disk protects from power cuts, which tests do not have, and makes them very slow."""
    monkeypatch.setattr(os, "fsync", lambda fd: None)
    from ft import backup, migrate
    from ft.storage import sqlite
    connect = migrate.connect

    def quick(path):
        db = connect(path)
        db.execute("PRAGMA synchronous = OFF")
        return db
    for module in (backup, migrate, sqlite):
        monkeypatch.setattr(module, "connect", quick)
