"""The collector's own limits: robots.txt, scope, cap, cache, delay, honest User-Agent, stop on refusal."""
from claimgate.collect import CollectionRefused, Collector, Response, site_key

import pytest

ROBOTS = b"User-agent: *\nDisallow: /private/\n"


class FakeWeb:
    def __init__(self, pages):
        self.pages, self.calls = pages, []

    def __call__(self, url, headers):
        self.calls.append((url, headers))
        status, body, *extra = self.pages.get(url, (404, b""))
        return Response(status, {"content-type": "text/html", **(extra[0] if extra else {})}, body, url)


def make(tmp_path, web, **kw):
    scopes = kw.pop("scopes", {"vendor.example": ["/"], "www.blocked.example": ["/"], "help.blocked.example": ["/"]})
    return Collector(tmp_path / "cache", "test-agent/1.0 (honest)", scopes, delay=2.5, opener=web, sleep=kw.pop("sleep", lambda s: None), **kw)


def test_robots_read_first_and_obeyed(tmp_path):
    web = FakeWeb({"https://vendor.example/robots.txt": (200, ROBOTS), "https://vendor.example/a": (200, b"<p>a</p>")})
    c = make(tmp_path, web)
    c.fetch("https://vendor.example/a")
    assert web.calls[0][0] == "https://vendor.example/robots.txt"
    with pytest.raises(CollectionRefused, match="robots.txt"):
        c.fetch("https://vendor.example/private/x")
    assert [u for u, _ in web.calls] == ["https://vendor.example/robots.txt", "https://vendor.example/a"]


def test_user_agent_is_sent_unchanged(tmp_path):
    web = FakeWeb({"https://vendor.example/robots.txt": (200, b""), "https://vendor.example/a": (200, b"x")})
    make(tmp_path, web).fetch("https://vendor.example/a")
    assert all(h["User-Agent"] == "test-agent/1.0 (honest)" for _, h in web.calls)


def test_cache_means_one_request_per_url_even_across_runs(tmp_path):
    web = FakeWeb({"https://vendor.example/robots.txt": (200, b""), "https://vendor.example/a": (200, b"x")})
    make(tmp_path, web).fetch("https://vendor.example/a")
    make(tmp_path, web).fetch("https://vendor.example/a")
    assert len(web.calls) == 2


def test_scope_refuses_without_sending(tmp_path):
    web = FakeWeb({})
    c = make(tmp_path, web, scopes={"vendor.example": ["/docs/"]})
    with pytest.raises(CollectionRefused, match="scope"):
        c.fetch("https://vendor.example/pricing/")
    with pytest.raises(CollectionRefused, match="scope"):
        c.fetch("https://elsewhere.example/docs/")
    assert web.calls == []


def test_cap_bounds_the_run(tmp_path):
    pages = {"https://vendor.example/robots.txt": (200, b"")}
    pages.update({f"https://vendor.example/p{i}": (200, b"x") for i in range(10)})
    web = FakeWeb(pages)
    c = make(tmp_path, web, cap=4)
    for i in range(3):
        c.fetch(f"https://vendor.example/p{i}")
    with pytest.raises(CollectionRefused, match="cap of 4"):
        c.fetch("https://vendor.example/p3")
    assert len(web.calls) == 4


def test_delay_between_requests_to_one_domain(tmp_path):
    waits = []
    web = FakeWeb({"https://vendor.example/robots.txt": (200, b""), "https://vendor.example/a": (200, b"x"), "https://vendor.example/b": (200, b"y")})
    c = make(tmp_path, web, sleep=waits.append)
    c.fetch("https://vendor.example/a")
    c.fetch("https://vendor.example/b")
    assert len(waits) == 2 and all(0 < w <= 2.5 for w in waits)


@pytest.mark.parametrize("status", [403, 429, 503])
def test_first_refusal_stops_the_whole_domain_for_good(tmp_path, status):
    web = FakeWeb({"https://www.blocked.example/robots.txt": (200, b""), "https://www.blocked.example/guide": (status, b"no"),
                   "https://help.blocked.example/robots.txt": (200, b""), "https://help.blocked.example/a": (200, b"x")})
    c = make(tmp_path, web)
    with pytest.raises(CollectionRefused, match=f"HTTP {status}"):
        c.fetch("https://www.blocked.example/guide")
    sent = len(web.calls)
    with pytest.raises(CollectionRefused, match="stopped"):
        c.fetch("https://help.blocked.example/a")  # sibling subdomain: same site, not tried
    with pytest.raises(CollectionRefused, match="stopped"):
        make(tmp_path, web).fetch("https://www.blocked.example/other")  # a later run keeps the stop
    assert len(web.calls) == sent


def test_site_key():
    assert site_key("www.vendor-b.example") == "vendor-b.example"
    assert site_key("help.vendor.co.uk") == "vendor.co.uk"


def test_404_is_recorded_but_does_not_stop(tmp_path):
    web = FakeWeb({"https://vendor.example/robots.txt": (200, b""), "https://vendor.example/ok": (200, b"x")})
    c = make(tmp_path, web)
    with pytest.raises(CollectionRefused, match="HTTP 404"):
        c.fetch("https://vendor.example/missing")
    assert c.fetch("https://vendor.example/ok")["status"] == 200


def test_network_error_refuses_without_stopping(tmp_path):
    def down(url, headers):
        return Response(0, {"x-error": "name not resolved"}, b"", url)
    c = make(tmp_path, down)
    with pytest.raises(CollectionRefused, match="network error"):
        c.fetch("https://vendor.example/a")
    assert c.stopped == {}


def test_redirect_to_a_disallowed_path_is_refused(tmp_path):
    web = FakeWeb({"https://vendor.example/robots.txt": (200, ROBOTS),
                   "https://vendor.example/a": (302, b"", {"location": "/private/x"}),
                   "https://vendor.example/private/x": (200, b"secret")})
    c = make(tmp_path, web)
    with pytest.raises(CollectionRefused, match="redirect target disallowed by robots.txt"):
        c.fetch("https://vendor.example/a")
    assert "https://vendor.example/private/x" not in [u for u, _ in web.calls]
    assert "https://vendor.example/a" not in c.index


def test_redirect_out_of_scope_is_refused(tmp_path):
    web = FakeWeb({"https://vendor.example/robots.txt": (200, b""),
                   "https://vendor.example/docs/a": (301, b"", {"location": "https://vendor.example/pricing/"}),
                   "https://vendor.example/pricing/": (200, b"x")})
    c = make(tmp_path, web, scopes={"vendor.example": ["/docs/"]})
    with pytest.raises(CollectionRefused, match="redirect target outside the declared path scope"):
        c.fetch("https://vendor.example/docs/a")
    assert [u for u, _ in web.calls] == ["https://vendor.example/robots.txt", "https://vendor.example/docs/a"]


def test_redirect_inside_scope_is_followed_and_recorded(tmp_path):
    web = FakeWeb({"https://vendor.example/robots.txt": (200, ROBOTS),
                   "https://vendor.example/a": (302, b"", {"location": "/b"}),
                   "https://vendor.example/b": (200, b"<p>b</p>")})
    rec = make(tmp_path, web).fetch("https://vendor.example/a")
    assert rec["final_url"] == "https://vendor.example/b" and rec["status"] == 200


def test_robots_txt_server_error_is_a_refusal(tmp_path):
    web = FakeWeb({"https://vendor.example/robots.txt": (502, b"oops"), "https://vendor.example/a": (200, b"x")})
    c = make(tmp_path, web)
    with pytest.raises(CollectionRefused, match="robots.txt answered HTTP 502; treated as a refusal"):
        c.fetch("https://vendor.example/a")
    assert [u for u, _ in web.calls] == ["https://vendor.example/robots.txt"]
    assert "robots:vendor.example" not in c.index  # not cached: a later run asks again


def test_robots_txt_not_found_means_no_rules(tmp_path):
    web = FakeWeb({"https://vendor.example/a": (200, b"x")})
    assert make(tmp_path, web).fetch("https://vendor.example/a")["status"] == 200
