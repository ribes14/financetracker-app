import io
import json

from tests.test_api import ACCOUNTS, FakeNotion, api, upload  # noqa: F401  (fixture re-export)
from tests.test_engine import IMAGIN, REVOLUT, TR


def share(client, name, content, **kw):
    return client.post("/share-target", data={"files": (io.BytesIO(content.encode()), name), **kw},
                       content_type="multipart/form-data")


def test_share_stages_file_and_redirects_to_review(api):
    c = api.app.test_client()
    r = share(c, "account-statement.csv", REVOLUT)
    assert r.status_code == 303 and "staged=1" in r.headers["Location"] and r.headers["Location"].endswith("#upload")
    st = c.get("/api/import/staged").json
    assert st["count"] == 1
    plan = c.post("/api/import/preview", data={}, content_type="multipart/form-data").json      # no files: uses the shelf
    assert plan["success"] and plan["files"][0]["bank"] == "Revolut"
    assert api.notion.created == []                                                              # share never writes to Notion


def test_files_shared_one_by_one_are_analysed_together(api):
    c = api.app.test_client()
    share(c, "r.csv", REVOLUT)
    share(c, "t.csv", TR)
    plan = c.post("/api/import/preview", data={}, content_type="multipart/form-data").json
    assert {f["bank"] for f in plan["files"]} == {"Revolut", "Trade Republic"}
    t = [e for e in plan["entries"] if e["kind"] == "transfer" and e["amount"] == 5220.0]
    assert len(t) == 1 and t[0]["conf"] == "matched" and (t[0]["from"], t[0]["to"]) == ("Revolut", "Trade Republic")


def test_sharing_the_same_file_twice_stages_it_once(api):
    c = api.app.test_client()
    share(c, "r.csv", REVOLUT)
    share(c, "again.csv", REVOLUT)
    assert c.get("/api/import/staged").json["count"] == 1


def test_unstage_and_clear(api):
    c = api.app.test_client()
    share(c, "r.csv", REVOLUT)
    share(c, "i.csv", IMAGIN)
    plan = c.post("/api/import/preview", data={}, content_type="multipart/form-data").json
    rid = next(f["id"] for f in plan["files"] if f["bank"] == "Revolut")
    plan2 = c.post("/api/import/unstage", json={"id": rid}).json
    assert [f["bank"] for f in plan2["files"]] == ["ImaginBank"]
    c.post("/api/import/clear")
    assert c.get("/api/import/staged").json["count"] == 0
    assert c.post("/api/import/preview", data={}, content_type="multipart/form-data").status_code == 400


def test_csv_shared_as_plain_text_is_accepted(api):
    c = api.app.test_client()
    r = c.post("/share-target", data={"text": IMAGIN, "title": "x"}, content_type="multipart/form-data")
    assert r.status_code == 303 and c.get("/api/import/staged").json["count"] == 1


def test_commit_clears_the_shelf_only_when_everything_succeeded(api):
    c = api.app.test_client()
    api.notion.fail_on = "Decathlon"
    share(c, "r.csv", REVOLUT)
    plan = c.post("/api/import/preview", data={}, content_type="multipart/form-data").json
    answers = {e["id"]: {"kind": "income"} for e in plan["entries"] if e["ask"]}
    assert c.post("/api/import/commit", json={"batch_id": plan["batch_id"], "overrides": answers}).status_code == 207
    assert c.get("/api/import/staged").json["count"] == 1                    # kept, so the failed row can be retried
    api.notion.fail_on = None
    # (the fake Notion returns empty databases on re-sync, so use the local cache that commit just updated)
    plan = c.post("/api/import/preview", data={"refresh": "0"}, content_type="multipart/form-data").json
    new = [e for e in plan["entries"] if e["status"] == "new"]
    if api.store.keeps_lines:
        assert len(new) == plan["summary"]["total"]                          # all or nothing
    else:
        assert [e["description"] for e in new] == ["Decathlon", "Fee - Decathlon"]              # everything else is already in Notion now
    assert c.post("/api/import/commit", json={"batch_id": plan["batch_id"], "overrides": answers}).status_code == 200
    assert c.get("/api/import/staged").json["count"] == 0


# ------------------------------------------------------------------ login cookie
def test_cookie_login_flow(api):
    api.APP_PASSWORD = "s3cret"
    c = api.app.test_client()
    r = c.get("/")                                                            # HTML page -> login form, not a browser popup
    assert r.status_code == 303 and r.headers["Location"].startswith("/login")
    assert "WWW-Authenticate" not in r.headers
    r = c.get("/api/data")
    assert r.status_code == 401 and "WWW-Authenticate" not in r.headers and r.json["error"]
    assert c.get("/login").status_code == 200
    assert c.post("/login", data={"password": "nope"}).status_code == 401
    r = c.post("/login", data={"password": "s3cret", "next": "/#upload"})
    assert r.status_code == 303 and r.headers["Location"] == "/#upload"
    cookie = r.headers["Set-Cookie"]
    assert "ft_session=" in cookie and "HttpOnly" in cookie and "SameSite=Lax" in cookie
    assert c.get("/api/data").status_code == 200                              # cookie now authenticates
    assert share(c, "r.csv", REVOLUT).status_code == 303                      # ...including the share-target POST


def test_login_cookie_is_invalidated_by_password_change(api):
    api.APP_PASSWORD = "old"
    c = api.app.test_client()
    c.post("/login", data={"password": "old"})
    assert c.get("/api/data").status_code == 200
    api.APP_PASSWORD = "new"
    assert c.get("/api/data").status_code == 401


def test_forged_cookie_and_open_redirect_are_rejected(api):
    api.APP_PASSWORD = "s3cret"
    c = api.app.test_client()
    c.set_cookie("ft_session", "forged.value.here")
    assert c.get("/api/data").status_code == 401
    r = c.post("/login", data={"password": "s3cret", "next": "//evil.example"})
    assert r.headers["Location"] == "/"


def test_pwa_files_are_public_but_share_target_is_not(api):
    api.APP_PASSWORD = "s3cret"
    c = api.app.test_client()
    assert c.get("/api/health").status_code == 200
    r = share(c, "r.csv", REVOLUT)
    assert r.status_code == 303 and r.headers["Location"].startswith("/login")
    assert c.get("/api/import/staged").status_code == 401
