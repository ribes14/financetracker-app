"""The login: who counts as the same client, how long a block lasts, where it goes afterwards. Synthetic data only."""
import base64
import hashlib
import html
import importlib
import re

import pytest
from itsdangerous import URLSafeTimedSerializer

from tests.test_api import api, sqlite_only  # noqa: F401 (fixture)

pytestmark = sqlite_only            # the login does not depend on the storage
GATEWAY = "172.18.0.1"              # what the app may see for everybody inside Docker


@pytest.fixture
def web(api):  # noqa: F811
    api.APP_PASSWORD = "s3cret"
    return api


def client(web, address=GATEWAY):
    c = web.app.test_client()
    c.environ_base["REMOTE_ADDR"] = address
    return c


def enter(c, password="nope", forwarded=None, **data):
    return c.post("/login", data={"password": password, **data}, headers={"X-Forwarded-For": forwarded} if forwarded else {})


def basic(password):
    return {"Authorization": "Basic " + base64.b64encode(f"me:{password}".encode()).decode()}


def block(web, c, **kw):
    codes = [enter(c, **kw).status_code for _ in range(web.MAX_FAILURES + 1)]
    assert codes == [401] * web.MAX_FAILURES + [429]


def trust(web, value):
    from ft.attempts import read_proxies
    web.TRUSTED_PROXIES = read_proxies(value)


# ------------------------------------------------------------------ who is asking
def test_changing_the_header_does_not_avoid_the_block(web):
    c = client(web)
    codes = [enter(c, forwarded=f"203.0.113.{n}").status_code for n in range(web.MAX_FAILURES + 1)]
    assert codes == [401] * web.MAX_FAILURES + [429]
    assert enter(c, "s3cret", forwarded="198.51.100.1").status_code == 429


def test_basic_cannot_go_on_guessing_while_blocked(web):
    c = client(web)
    codes = [c.get("/api/data", headers=basic("nope")).status_code for _ in range(web.MAX_FAILURES + 1)]
    assert codes == [401] * web.MAX_FAILURES + [429]
    # answering 200 here would tell an attacker which guess is the right one
    assert c.get("/api/data", headers=basic("s3cret")).status_code == 429
    assert enter(c, "s3cret").status_code == 429            # both ways of entering share the count


def test_a_configured_proxy_tells_the_clients_apart(web):
    trust(web, "172.18.0.0/16, 10.0.0.5")
    c = client(web)
    block(web, c, forwarded="203.0.113.7")
    assert enter(c, forwarded="1.2.3.4, 203.0.113.7").status_code == 429            # what the client wrote itself does not count
    assert enter(c, forwarded="203.0.113.7, 10.0.0.5").status_code == 429           # two proxies of ours, one after the other
    assert enter(c, "s3cret", forwarded="203.0.113.8").status_code == 303
    assert enter(client(web, "192.0.2.9"), forwarded="203.0.113.7").status_code == 401      # not our proxy: its own address


@pytest.mark.parametrize("header", ["", "nonsense", "203.0.113.7, <b>", "," * 50])
def test_a_header_without_an_address_counts_as_the_proxy(web, header):
    trust(web, GATEWAY)
    with web.app.test_request_context(environ_base={"REMOTE_ADDR": GATEWAY}, headers={"X-Forwarded-For": header}):
        assert web._client_key() == GATEWAY


def test_addresses_of_one_ipv6_network_are_one_client(web):
    block(web, client(web, "2001:db8:1:2::1"))
    assert enter(client(web, "2001:db8:1:2:ffff::9")).status_code == 429
    assert enter(client(web, "2001:db8:1:3::1")).status_code == 401
    block(web, client(web, "192.0.2.1"))
    assert enter(client(web, "::ffff:192.0.2.1")).status_code == 429


def test_the_proxies_come_from_the_environment_and_a_mistake_trusts_nobody(web, monkeypatch, capsys):
    monkeypatch.setenv("TRUSTED_PROXIES", "10.0.0.5, everyone")
    module = importlib.reload(web.module)
    assert [str(n) for n in module.TRUSTED_PROXIES] == ["10.0.0.5/32"]
    assert "everyone" in capsys.readouterr().out
    monkeypatch.delenv("TRUSTED_PROXIES")
    assert importlib.reload(web.module).TRUSTED_PROXIES == []


# ------------------------------------------------------------------ everybody behind the same address
def test_an_attacker_does_not_leave_out_who_had_entered_before(web):
    owner = client(web)
    assert enter(owner, "s3cret").status_code == 303
    block(web, client(web))
    assert owner.get("/api/data").status_code == 200        # the session goes on
    owner.get("/logout")
    assert owner.get("/api/data").status_code == 401
    assert enter(owner, "s3cret").status_code == 303        # and it can enter again, also after closing it
    web.APP_PASSWORD = "changed"
    assert owner.get("/api/data").status_code == 401
    assert enter(owner, "changed").status_code == 303       # or after changing the password because of the attack


def test_a_known_browser_has_its_own_limit(web):
    c = client(web)
    enter(c, "s3cret")
    c.get("/logout")
    block(web, c)
    assert enter(client(web), "s3cret").status_code == 303  # the others are not affected


def test_an_invented_device_is_not_a_known_browser(web):
    block(web, client(web))
    c = client(web)
    for value in ("x", "forged.value.here", URLSafeTimedSerializer("other key", salt="ft-device").dumps({"d": "1"})):
        c.set_cookie("ft_device", value)
        assert enter(c, "s3cret").status_code == 429
    # a cookie of the session does not work as one of the device, nor the other way round
    owner = client(web, "192.0.2.1")
    enter(owner, "s3cret")
    c.set_cookie("ft_session", owner.get_cookie("ft_device").value)
    assert c.get("/api/data").status_code == 401


def test_sessions_from_before_the_update_go_on_and_become_known(web, tmp_path):
    web._secret()
    # exactly what the previous version stored in the browser
    old = URLSafeTimedSerializer((tmp_path / "secret_key").read_text().strip(), salt="ft-session").dumps(
        {"p": hashlib.sha256(b"ft|s3cret").hexdigest()[:16]})
    c = client(web)
    c.set_cookie("ft_session", old)
    block(web, client(web))
    assert c.get("/api/data").status_code == 200
    assert c.get("/").status_code == 200 and c.get_cookie("ft_device")
    assert "Set-Cookie" not in c.get("/").headers           # only once
    c.get("/logout")
    assert enter(c, "s3cret").status_code == 303


def test_the_block_ends_and_says_when(web, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr("ft.attempts.monotonic", lambda: now[0])
    c = client(web)
    for _ in range(web.MAX_FAILURES):
        enter(c)
        now[0] += 10
    r = enter(c, "s3cret")
    assert r.status_code == 429 and r.headers["Retry-After"] == str(web.FAIL_WINDOW - 80) and "14 minutes" in r.text
    now[0] += web.FAIL_WINDOW - 81
    assert enter(c, "s3cret").status_code == 429            # trying while blocked does not make it longer...
    now[0] += 1
    assert enter(c, "s3cret").status_code == 303            # ...so it ends when it said


def test_looking_at_the_login_page_is_never_blocked(web):
    c = client(web)
    block(web, c)
    assert c.get("/").status_code == 303 and c.get("/login").status_code == 200 and c.get("/api/data").status_code == 401


def test_the_memory_of_failures_has_a_limit(web):
    from ft.attempts import Attempts
    a = Attempts(limit=2, window=60, max_clients=50)
    for n in range(500):
        a.failed(f"client {n}")
        a.failed("busy")
    assert len(a._failures) == 50 and a.wait("busy") > 0 and not a.wait("client 0")
    assert len(a._failures["busy"]) == 2
    for n in range(20):                                     # asking stores nothing
        a.wait(f"new {n}")
    assert len(a._failures) == 50


# ------------------------------------------------------------------ cookies
@pytest.mark.parametrize("proto, secure", [("https", True), ("http", False), (None, False)])
def test_cookies_are_only_for_https_when_it_is_used(web, proto, secure):
    r = client(web).post("/login", data={"password": "s3cret"}, headers={"X-Forwarded-Proto": proto} if proto else {})
    cookies = r.headers.getlist("Set-Cookie")
    assert [c.split("=")[0] for c in cookies] == ["ft_session", "ft_device"]
    assert all("HttpOnly" in c and "SameSite=Lax" in c and ("Secure" in c) == secure for c in cookies)


# ------------------------------------------------------------------ where it goes afterwards
@pytest.mark.parametrize("value", [
    "//evil.example", "///evil.example", "https://evil.example", "javascript:alert(1)", "evil.example", "", " //evil.example",
    "/\\evil.example", "\\\\evil.example", "/\t/evil.example", "/\n/evil.example", "/\r\nX-Test: 1", "/\x00/evil.example",
    "/\x7f/evil.example", "/%2Fevil.example", "/%5Cevil.example", "/%09/evil.example", "/%0d%0aX-Test: 1"])
def test_the_login_never_sends_to_another_site(web, value):
    r = enter(client(web), "s3cret", next=value)
    assert r.status_code == 303 and r.headers["Location"] == "/" and "X-Test" not in r.headers


@pytest.mark.parametrize("value, location", [
    ("/#upload", "/#upload"), ("/?staged=1&x=2#upload", "/?staged=1&x=2#upload"), ("/a b", "/a%20b"), ("/?q=ñ", "/?q=%C3%B1")])
def test_a_page_of_the_app_is_kept(web, value, location):
    c = client(web)
    page = c.get("/login", query_string={"next": value}).text
    field = html.unescape(re.search(r'name="next" value="([^"]*)"', page).group(1))
    assert field == value                                   # what the browser will send
    assert enter(c, "s3cret", next=field).headers["Location"] == location


@pytest.mark.parametrize("value", ['/"><script>alert(1)</script>', "/__ERR__<script>alert(1)</script>", "/&quot;&gt;<b>", "/'<b>"])
def test_the_address_cannot_put_html_in_the_page(web, value):
    c = client(web)
    for r in (c.get("/login", query_string={"next": value}), enter(c, next=value)):
        assert "<script" not in r.text and "<b>" not in r.text
        assert r.text.count("<input") == 3 and html.unescape(re.search(r'name="next" value="([^"]*)"', r.text).group(1)) == value
