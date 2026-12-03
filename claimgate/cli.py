"""Command line: collect, import, verify, gate, check, build, topics.

    python -m claimgate collect RUN.json         fetch the run's URLs, politely and at most once
    python -m claimgate import  RUN.json         freeze local copies listed under "imports"
    python -m claimgate verify  RUN.json         re-hash every frozen source against its fingerprint
    python -m claimgate gate    RUN.json         one verdict per fact
    python -m claimgate check   RUN.json         gate, then prose check; exit 2 if anything blocks
    python -m claimgate build   RUN.json OUTDIR  check, then write the page parts (refuses when blocked)
    python -m claimgate topics  RUN.json OUTDIR [--search export.csv]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from .collect import CollectionRefused, Collector, counts_by_domain
from .gate import run_gate
from .prose import check_prose
from .sources import extract_text
from .template import jsonld_script, render
from .topics import build_topics, join_search, parse_sitemap, to_csv


def load(run_path: str) -> tuple[dict, Path]:
    p = Path(run_path).resolve()
    if not p.is_file():
        sys.exit(f"claimgate: run file not found: {run_path}")
    try:
        run = json.loads(p.read_text())
    except json.JSONDecodeError as e:
        sys.exit(f"claimgate: run file is not valid JSON: {run_path}: {e}")
    return run, p.parent


def cache_of(run: dict, base: Path) -> Path:
    return (base / run.get("cache_dir", "cache")).resolve()


def read_json(path: Path, default):
    return json.loads(path.read_text()) if path.exists() else default


def cmd_collect(run, base, args):
    c = run["collect"]
    col = Collector(cache_of(run, base), c["user_agent"], c["scopes"], delay=c.get("delay", 4.0), cap=c.get("cap", 40))
    urls = [s["url"] for s in run["sources"]] + [s["url"] for s in run.get("topics", {}).get("sitemaps", [])]
    for u in urls:
        try:
            cached = u in col.index
            col.fetch(u)
            print("cached " if cached else "frozen ", u)
        except CollectionRefused as e:
            print("refused", e.reason, u)
    print(json.dumps({"requests": counts_by_domain(col.requests_sent()), "stopped": col.stopped}, indent=1))
    return 0


def cmd_import(run, base, args):
    cache = cache_of(run, base)
    (cache / "raw").mkdir(parents=True, exist_ok=True)
    index = read_json(cache / "index.json", {})
    for imp in run.get("imports", []):
        path = base / imp["path"]
        if not path.is_file():
            sys.exit(f"claimgate: import file not found: {imp['path']} (listed for {imp['url']})")
        raw = path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        (cache / "raw" / f"{digest}.bin").write_bytes(raw)
        # two moments kept apart: the day the reviewer saved the copy (from the run file) and the import
        saved = imp.get("saved_on") or (imp.get("retrieved_at") or "")[:10] or None
        index[imp["url"]] = {
            "url": imp["url"], "final_url": imp["url"], "status": 200, "sha256": digest, "bytes": len(raw),
            "content_type": imp.get("content_type", "text/html"), "http_last_modified": None,
            "saved_on": saved, "imported_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "file": f"raw/{digest}.bin", "provenance": imp.get("provenance", "local copy"),
        }
        print("frozen ", imp["url"], digest[:12])
    (cache / "index.json").write_text(json.dumps(index, indent=1, sort_keys=True))
    return 0


def cmd_verify(run, base, args):
    cache = cache_of(run, base)
    index = read_json(cache / "index.json", {})
    bad = 0
    for url, rec in index.items():
        if url.startswith("robots:"):
            continue
        got = hashlib.sha256((cache / rec["file"]).read_bytes()).hexdigest()
        ok = got == rec["sha256"]
        bad += not ok
        print("ok     " if ok else "CHANGED", rec["sha256"][:12], url)
    return 2 if bad else 0


def sitemap_lastmods(run, cache, index) -> dict:
    out = {}
    for sm in run.get("topics", {}).get("sitemaps", []):
        rec = index.get(sm["url"])
        if rec:
            for loc, lastmod in parse_sitemap((cache / rec["file"]).read_text()):
                if lastmod:
                    out[loc] = lastmod
    return out


def gate_and_check(run, base):
    cache = cache_of(run, base)
    index = read_json(cache / "index.json", {})
    stopped = read_json(cache / "stopped.json", {})
    lastmods = sitemap_lastmods(run, cache, index)
    for s in run["sources"]:
        if not s.get("lastmod") and s["url"] in lastmods:
            s["lastmod"] = lastmods[s["url"]]
    report = run_gate(run, index, cache, stopped)
    prose = json.loads((base / run["prose"]).read_text())
    facts = {f["id"]: f for f in run["facts"]}
    problems = check_prose(prose, facts, report["verdicts"], run["vendors"])
    return report, prose, problems, stopped


def cmd_gate(run, base, args):
    report, *_ = gate_and_check(run, base)
    for v in report["verdicts"].values():
        print(f'{v["status"]:9} {v["fact"]:28} {v["reason"]}')
    return 0


def print_problems(problems):
    for p in problems:
        print(f'BLOCKED {p["where"]}: {p["code"]}: {p["detail"]}\n        "{p["text"]}"')


def cmd_check(run, base, args):
    report, prose, problems, _ = gate_and_check(run, base)
    print_problems(problems)
    n = sum(1 for v in report["verdicts"].values() if v["status"] == "accepted")
    print(f"{n} facts accepted, {len(report['verdicts']) - n} held or excluded, {len(problems)} prose problems")
    return 2 if problems else 0


def cmd_build(run, base, args):
    report, prose, problems, stopped = gate_and_check(run, base)
    if problems:
        print_problems(problems)
        print("export blocked: nothing written")
        return 2
    cache = cache_of(run, base)
    texts = {sid: extract_text((cache / s["file"]).read_bytes(), s.get("content_type", ""))
             for sid, s in report["sources"].items() if "file" in s}
    not_collected, imported = {}, {}
    for vid, v in run["vendors"].items():
        hits = [(site, info) for site, info in sorted(stopped.items()) if any(d.endswith(site) for d in v.get("domains", []))]
        own = [s for s in report["sources"].values() if s["publisher"] == vid]
        copies = [s for s in own if s.get("provenance") and "file" in s]
        refusal = ""
        if hits:
            hosts = " and ".join(urlsplit(info["url"]).netloc for _, info in hits)
            codes = "/".join(sorted({str(info["status"]) for _, info in hits}))
            day = datetime.fromisoformat(hits[0][1]["at"]).strftime("%-d %b %Y")
            verb = "answered" if len(hits) == 1 else "both answered"
            refusal = f"{hosts} {verb} HTTP {codes} to the collector"
        if copies:
            by_prov: dict = {}
            for s in copies:
                by_prov.setdefault(s["provenance"], []).append(s)
            said = []
            for prov, group in by_prov.items():
                n = len(group)
                said.append(f"{'the page' if n == 1 else f'the {n} pages'} cited here {'was' if n == 1 else 'were'} {prov}")
            note = "; ".join(said)
            note = note[0].upper() + note[1:] + (f" ({refusal})." if refusal else ".")
            imported[vid] = note + " Each copy was frozen on import with its own fingerprint, the day it was saved and the day it was imported, then checked by the same gate."
        elif hits and not any("file" in s for s in own):
            not_collected[vid] = {
                "short": f"Not collected (HTTP {codes}, {day})",
                "long": f"not collected. {refusal} on {day}, so every claim about this vendor is held until a source is frozen.",
            }
    page = render(prose, run, report, texts, not_collected)
    out = Path(args.outdir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "article.html").write_text(page["html"])
    (out / "faq.jsonld.html").write_text(jsonld_script(page["jsonld"]))
    (out / "page.json").write_text(json.dumps({**{k: page[k] for k in ("title", "meta", "exhibits", "held", "jsonld")}, "imported": imported, "not_collected": not_collected}, indent=1))
    (out / "report.json").write_text(json.dumps(report, indent=1, default=str))
    print(f"written to {out}: {len(page['exhibits'])} exhibits, {len(page['held'])} held or excluded facts")
    return 0


def cmd_topics(run, base, args):
    cache = cache_of(run, base)
    index = read_json(cache / "index.json", {})
    cfg = run["topics"]
    inventory = []
    for sm in cfg["sitemaps"]:
        rec = index.get(sm["url"])
        if not rec:
            print("not collected", sm["url"])
            continue
        for loc, lastmod in parse_sitemap((cache / rec["file"]).read_text()):
            inventory.append({"site": sm["site"], "url": loc, "lastmod": lastmod})
    rows = build_topics(inventory, cfg)
    if args.search:
        rows = join_search(rows, Path(args.search).read_text())
    out = Path(args.outdir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "topics.json").write_text(json.dumps(rows, indent=1))
    (out / "topics.csv").write_text(to_csv(rows))
    by = {}
    for r in rows:
        by[r["decision"]] = by.get(r["decision"], 0) + 1
    print(f"{len(inventory)} sitemap URLs read, {len(rows)} topics: {json.dumps(by)}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="claimgate")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("collect", "import", "verify", "gate", "check"):
        sub.add_parser(name).add_argument("run")
    b = sub.add_parser("build")
    b.add_argument("run")
    b.add_argument("outdir")
    t = sub.add_parser("topics")
    t.add_argument("run")
    t.add_argument("outdir")
    t.add_argument("--search", help="CSV with columns page, query, clicks, impressions")
    args = ap.parse_args(argv)
    run, base = load(args.run)
    fn = {"collect": cmd_collect, "import": cmd_import, "verify": cmd_verify, "gate": cmd_gate,
          "check": cmd_check, "build": cmd_build, "topics": cmd_topics}[args.cmd]
    return fn(run, base, args)


if __name__ == "__main__":
    sys.exit(main())
