"""Bounded, polite collection of public source documents.

Rules the collector enforces on itself:
- robots.txt is read once per domain before any other request there, and obeyed;
- an honest User-Agent is sent with every request;
- a fixed delay separates two requests to the same domain;
- every response is cached, so a second run sends nothing for a URL already held;
- only the path prefixes declared for a domain are fetched;
- a hard cap bounds the total number of requests of a run;
- the first 403, 429 or 503 from a domain stops all further requests to it, for good
  (the stop is written to disk and survives later runs);
- redirects are never followed blindly: each hop is checked again (stop, scope, robots.txt)
  before it is requested, and a hop that fails any check refuses the whole fetch;
- a robots.txt that answers 5xx, or cannot be reached, counts as a refusal (RFC 9309: an
  unreachable robots.txt means complete disallow); a 4xx robots.txt means no rules.
No form is ever submitted and no protection is ever worked around: the collector only
sends plain GET requests.
"""
from __future__ import annotations

import hashlib
import json
import time
import urllib.error
import urllib.request
import urllib.robotparser
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, urlsplit

STOP_STATUSES = (403, 429, 503)
REDIRECTS = (301, 302, 303, 307, 308)
MAX_HOPS = 5
_TWO_PART_SUFFIXES = {"co.uk", "org.uk", "ac.uk", "com.au", "co.jp", "com.br", "co.nz", "co.in"}


def site_key(host: str) -> str:
    """Registrable domain of a host: a refusal from www.example.com stops example.com and every subdomain."""
    labels = host.lower().split(":")[0].strip(".").split(".")
    n = 3 if ".".join(labels[-2:]) in _TWO_PART_SUFFIXES else 2
    return ".".join(labels[-n:])


@dataclass
class Response:
    status: int
    headers: dict
    body: bytes
    final_url: str


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Hand every 3xx back to the collector, which checks the next hop itself."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def urllib_opener(url: str, headers: dict, timeout: float = 30.0) -> Response:
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with _OPENER.open(req, timeout=timeout) as r:
            return Response(r.status, {k.lower(): v for k, v in r.headers.items()}, r.read(), r.geturl())
    except urllib.error.HTTPError as e:
        body = e.read() if hasattr(e, "read") else b""
        return Response(e.code, {k.lower(): v for k, v in (e.headers or {}).items()}, body, url)
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        return Response(0, {"x-error": str(getattr(e, "reason", e))}, b"", url)


class CollectionRefused(Exception):
    """Raised when the collector declines to send a request; the reason says why."""

    def __init__(self, url: str, reason: str):
        super().__init__(f"{reason}: {url}")
        self.url = url
        self.reason = reason


@dataclass
class Collector:
    cache_dir: Path
    user_agent: str
    scopes: dict  # domain -> list of allowed path prefixes ("/" for the whole domain)
    delay: float = 4.0
    cap: int = 40
    opener: callable = urllib_opener
    sleep: callable = time.sleep
    now: callable = lambda: datetime.now(timezone.utc)
    _last_hit: dict = field(default_factory=dict)
    _robots: dict = field(default_factory=dict)

    def __post_init__(self):
        self.cache_dir = Path(self.cache_dir)
        (self.cache_dir / "raw").mkdir(parents=True, exist_ok=True)
        self._index_path = self.cache_dir / "index.json"
        self._stopped_path = self.cache_dir / "stopped.json"
        self._log_path = self.cache_dir / "requests.jsonl"
        self.index = json.loads(self._index_path.read_text()) if self._index_path.exists() else {}
        self.stopped = json.loads(self._stopped_path.read_text()) if self._stopped_path.exists() else {}

    # ---- bookkeeping -------------------------------------------------------------
    def requests_sent(self) -> list[dict]:
        if not self._log_path.exists():
            return []
        return [json.loads(line) for line in self._log_path.read_text().splitlines() if line.strip()]

    def _log(self, url: str, status, kind: str):
        rec = {"at": self.now().isoformat(timespec="seconds"), "url": url, "status": status, "kind": kind}
        with self._log_path.open("a") as fh:
            fh.write(json.dumps(rec) + "\n")

    def _save(self):
        self._index_path.write_text(json.dumps(self.index, indent=1, sort_keys=True))
        self._stopped_path.write_text(json.dumps(self.stopped, indent=1, sort_keys=True))

    # ---- one HTTP request, with every guard -------------------------------------
    def _send(self, url: str, kind: str) -> Response:
        host = urlsplit(url).netloc.lower()
        site = site_key(host)
        if site in self.stopped:
            raise CollectionRefused(url, f"domain stopped after HTTP {self.stopped[site]['status']}")
        if len(self.requests_sent()) >= self.cap:
            raise CollectionRefused(url, f"request cap of {self.cap} reached")
        wait = self.delay - (time.monotonic() - self._last_hit.get(host, -1e9))
        if wait > 0:
            self.sleep(wait)
        resp = self.opener(url, {"User-Agent": self.user_agent, "Accept": "text/html,application/xml,application/pdf;q=0.9,*/*;q=0.5"})
        self._last_hit[host] = time.monotonic()
        self._log(url, resp.status, kind)
        if resp.status in STOP_STATUSES:
            self.stopped[site] = {"status": resp.status, "url": url, "at": self.now().isoformat(timespec="seconds")}
            self._save()
            raise CollectionRefused(url, f"HTTP {resp.status}, domain stopped")
        return resp

    def _robots_for(self, host: str, scheme: str) -> urllib.robotparser.RobotFileParser:
        if host in self._robots:
            return self._robots[host]
        cached = self.index.get(f"robots:{host}")
        if cached is None:
            url = f"{scheme}://{host}/robots.txt"
            resp = self._send(url, "robots")
            hops = 0
            # RFC 9309: follow up to five redirects for robots.txt itself (each hop still passes _send)
            while resp.status in REDIRECTS and resp.headers.get("location") and hops < MAX_HOPS:
                hops += 1
                resp = self._send(urljoin(url, resp.headers["location"]), "robots")
            if resp.status == 0:
                raise CollectionRefused(url, f"network error on robots.txt ({resp.headers.get('x-error', 'unknown')}); treated as a refusal")
            if resp.status // 100 == 5 or resp.status in REDIRECTS:
                # unreachable robots.txt: complete disallow; not cached, so a later run asks again
                raise CollectionRefused(url, f"robots.txt answered HTTP {resp.status}; treated as a refusal (RFC 9309)")
            text = resp.body.decode("utf-8", "replace") if resp.status == 200 else ""
            cached = {"status": resp.status, "text": text}
            self.index[f"robots:{host}"] = cached
            self._save()
        rp = urllib.robotparser.RobotFileParser()
        rp.parse(cached["text"].splitlines() if cached["status"] == 200 else [])
        self._robots[host] = rp
        return rp

    def in_scope(self, url: str) -> bool:
        parts = urlsplit(url)
        prefixes = self.scopes.get(parts.netloc.lower())
        return bool(prefixes) and any(parts.path.startswith(p) for p in prefixes)

    # ---- public API ------------------------------------------------------------
    def _admit(self, url: str, hop: int):
        """Every check that must pass before a request to url is sent; hop > 0 for a redirect target."""
        parts = urlsplit(url)
        host = parts.netloc.lower()
        what = "redirect target " if hop else ""
        if parts.scheme not in ("http", "https"):
            raise CollectionRefused(url, f"{what}is not an http(s) URL")
        if site_key(host) in self.stopped:
            raise CollectionRefused(url, f"{what}domain stopped after HTTP {self.stopped[site_key(host)]['status']}")
        if not self.in_scope(url):
            raise CollectionRefused(url, f"{what}outside the declared path scope")
        rp = self._robots_for(host, parts.scheme)
        if not rp.can_fetch(self.user_agent, url):
            raise CollectionRefused(url, f"{what}disallowed by robots.txt")

    def fetch(self, url: str) -> dict:
        """Return the cached record for url, fetching it at most once. Redirects are checked hop by hop."""
        if url in self.index:
            return self.index[url]
        current, hop = url, 0
        while True:
            self._admit(current, hop)
            resp = self._send(current, "page" if hop == 0 else "redirect")
            if resp.status not in REDIRECTS:
                break
            location = resp.headers.get("location")
            if not location:
                raise CollectionRefused(current, f"HTTP {resp.status} without a Location header")
            hop += 1
            if hop > MAX_HOPS:
                raise CollectionRefused(url, f"more than {MAX_HOPS} redirects")
            current = urljoin(current, location)
        if resp.status == 0:
            raise CollectionRefused(current, f"network error ({resp.headers.get('x-error', 'unknown')})")
        if resp.status != 200:
            raise CollectionRefused(current, f"HTTP {resp.status}")
        digest = hashlib.sha256(resp.body).hexdigest()
        path = self.cache_dir / "raw" / f"{digest}.bin"
        path.write_bytes(resp.body)
        rec = {
            "url": url,
            "final_url": current,
            "status": resp.status,
            "sha256": digest,
            "bytes": len(resp.body),
            "content_type": resp.headers.get("content-type", ""),
            "http_last_modified": resp.headers.get("last-modified"),
            "retrieved_at": self.now().isoformat(timespec="seconds"),
            "file": f"raw/{digest}.bin",
        }
        self.index[url] = rec
        self._save()
        return rec

    def raw(self, rec: dict) -> bytes:
        return (self.cache_dir / rec["file"]).read_bytes()


def counts_by_domain(requests: list[dict]) -> dict:
    out: dict = {}
    for r in requests:
        host = urlsplit(r["url"]).netloc.lower()
        out[host] = out.get(host, 0) + 1
    return out
