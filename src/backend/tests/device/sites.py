"""Builds the sites of the tests: `site`, as it is published, and `newer`, as if the app had been updated, also its database.

    python sites.py [folder, build/tests by default]
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, BACKEND)

from device import build  # noqa: E402

folder = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.dirname(BACKEND)), "build", "tests")
about = {"url": "", "source": "https://example.com/code"}
cache = os.path.join(folder, "cache")


def make(name):
    files, version = build.site(about, cache)
    build.write(files, os.path.join(folder, name))
    print(f"{name}: {version}")


make("site")
read, code = build.read, build.code
build.read = lambda *path: read(*path) + (b"\n/* newer */" if path[-1] == "style.css" else b"")
last = max(int(n.rpartition("/")[2][:4]) for n in code() if n.endswith(".sql"))
build.code = lambda: code() | {f"ft/migrations/{last + 1:04d}_test.sql": b"CREATE TABLE only_for_tests (id INTEGER PRIMARY KEY) STRICT;\n"}
make("newer")
