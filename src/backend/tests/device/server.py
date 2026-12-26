"""The app of the server, as in production, with login and an empty folder: what the one of the device is compared with.

    python server.py <data folder>        (it says its port in the first line)
"""
import os
import sys

folder = sys.argv[1]
os.environ.update(DATA_DIR=folder, STORAGE="sqlite", APP_PASSWORD="only-for-tests", AUTH_FAIL_DELAY="0")
for name in ("NOTION_TOKEN", "TRUSTED_PROXIES"):
    os.environ.pop(name, None)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from werkzeug.serving import WSGIRequestHandler, make_server  # noqa: E402

from app import app  # noqa: E402


class Quiet(WSGIRequestHandler):
    def log(self, *args):
        pass


server = make_server("127.0.0.1", 0, app, threaded=True, request_handler=Quiet)
print(server.server_port, flush=True)
server.serve_forever()
