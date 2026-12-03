"""Topic map: one row per search intent, with every URL found for it and a decision.

Inputs are sitemaps (an inventory of what exists, not proof of demand) and a small config:
the brand, the aliases of vendor slugs, display names, and the editor's grouping of vendors
into product families. Search data (Search Console export or a keyword tool) plugs in through
join_search(): it never decides alone, it adds evidence to each row.

Intents kept apart: brand vs competitor, competitor vs competitor, across categories, alternatives.
Decisions: enrich (one page of yours matches it), review related URLs (several of yours match it),
potential new topic (others publish it, you do not, and the vendors share a family with your
brand), check intent (the vendors sit in different groups, or outside your brand's families, or
a family is unknown, or the query is about your own brand). Names come from URL slugs: whether a
brand was renamed, merged or acquired is not checked.
"""
from __future__ import annotations

import csv
import io
import re
import xml.etree.ElementTree as ET

ENRICH, ATTACH, CREATE, CHECK = "Enrich existing page", "Review related URLs", "Potential new topic", "Check intent"
INTENTS = ("Brand vs competitor", "Competitor vs competitor", "Across categories", "Alternatives")


def parse_sitemap(xml_text: str) -> list[tuple[str, str | None]]:
    root = ET.fromstring(xml_text.encode("utf-8") if isinstance(xml_text, str) else xml_text)
    out = []
    for el in root.iter():
        if el.tag.endswith("}url") or el.tag == "url":
            loc = lastmod = None
            for c in el:
                if c.tag.endswith("loc"):
                    loc = (c.text or "").strip()
                elif c.tag.endswith("lastmod"):
                    lastmod = (c.text or "").strip()[:10] or None
            if loc:
                out.append((loc, lastmod))
    return out


def classify(url: str, patterns: list[dict]):
    """Return (kind, [vendor slugs]) for the first matching pattern, or None."""
    for p in patterns:
        m = re.search(p["regex"], url)
        if m:
            g = m.groupdict()
            if p["kind"] == "pair":
                return "pair", [g["a"], g["b"]]
            if p["kind"] == "pair_with_brand":
                return "pair", [p["brand"], g["b"]]
            if p["kind"] == "alternatives":
                return "alternatives", [g["a"]]
    return None


def _fams(value):
    if value is None:
        return None
    return [value] if isinstance(value, str) else list(value)


def _family_text(fam):
    if None in fam:
        return " / ".join(", ".join(f) if f else "family not set" for f in fam)
    shared = [f for f in fam[0] if all(f in other for other in fam[1:])]
    if shared:
        return ", ".join(shared)
    return " / ".join(", ".join(f) for f in fam)


def build_topics(inventory: list[dict], cfg: dict) -> list[dict]:
    """inventory: [{site, url, lastmod}] already filtered to relevant URLs; cfg: brand, aliases, names, families, sites."""
    brand = cfg["brand"]
    owner = cfg.get("owner_label", "your site")
    aliases = cfg.get("aliases", {})
    names = cfg.get("names", {})
    families = cfg.get("families", {})
    sites = {s["id"]: s for s in cfg["sites"]}
    canon = lambda v: aliases.get(v, v)
    brand_fam = set(_fams(families.get(brand)) or [])
    name = lambda v: names.get(v) or " ".join(w.capitalize() for w in v.split("-"))

    topics: dict = {}
    for item in inventory:
        c = classify(item["url"], sites[item["site"]]["patterns"])
        if not c:
            continue
        kind, vs = c
        vs = sorted({canon(v) for v in vs})
        if kind == "pair" and len(vs) != 2:
            continue
        key = (kind, tuple(vs))
        t = topics.setdefault(key, {"kind": kind, "vendors": vs, "urls": []})
        t["urls"].append({"site": item["site"], "url": item["url"], "lastmod": item.get("lastmod")})

    rows = []
    for (kind, vs), t in sorted(topics.items(), key=lambda kv: (kv[0][0], kv[0][1])):
        own = [u for u in t["urls"] if sites[u["site"]].get("own")]
        others = sorted({sites[u["site"]]["name"] for u in t["urls"] if not sites[u["site"]].get("own")})
        if kind == "pair" and brand in vs:
            vs = [brand] + [x for x in vs if x != brand]
        fam = [_fams(families.get(v)) for v in vs]
        if kind == "alternatives":
            v = vs[0]
            question = f"What are the alternatives to {name(v)}?"
            intent = "Alternatives"
        else:
            a, b = vs
            question = f"How do {name(a)} and {name(b)} differ?"
            if None not in fam and not (set(fam[0]) & set(fam[1])):
                intent = "Across categories"
            elif brand in vs:
                intent = "Brand vs competitor"
            else:
                intent = "Competitor vs competitor"

        shared = set(fam[0]).intersection(*fam[1:]) if None not in fam else set()
        if len(own) >= 2:
            decision = ATTACH
            why = f"{len(own)} URLs on {owner} match this intent; review whether they serve different searches before merging or linking them."
        elif len(own) == 1:
            decision = ENRICH
            why = f"A page on {owner} already matches this intent; add sources and dates to it rather than a second page."
        elif kind == "alternatives" and vs[0] == brand:
            decision = CHECK
            why = "The query is about the brand itself; decide with the team whether and where to answer it."
        elif None in fam:
            decision = CHECK
            why = "Product family not set for " + ", ".join(name(v) for v, f in zip(vs, fam) if f is None) + "; set it before writing."
        elif intent == "Across categories":
            decision = CHECK
            why = f"The vendors sit in different groups ({', '.join(fam[0])} / {', '.join(fam[1])}); confirm with search data that buyers compare them."
        elif not (shared & brand_fam):
            decision = CHECK
            why = f"Outside the families set for {name(brand)} ({', '.join(sorted(brand_fam)) or 'none set'}); confirm with search data that its buyers ask this."
        else:
            decision = CREATE
            why = f"Published by {', '.join(others)}; no page on {owner}; shares the {', '.join(sorted(shared & brand_fam))} family with {name(brand)}."
        rows.append({
            "question": question,
            "intent": intent,
            "family": _family_text(fam),
            "vendors": [name(v) for v in vs],
            "your_urls": [u["url"] for u in own],
            "elsewhere": [u for u in t["urls"] if not sites[u["site"]].get("own")],
            "decision": decision,
            "why": why,
        })
    return rows


def join_search(rows: list[dict], search_csv: str) -> list[dict]:
    """Attach search evidence (columns: page, query, clicks, impressions) to each row's own URLs.

    Flags a row when the same query brings impressions to two or more of your URLs in that row;
    that is the measured overlap. No threshold is applied here: the rows carry the numbers.
    """
    by_page: dict = {}
    for r in csv.DictReader(io.StringIO(search_csv)):
        by_page.setdefault(r["page"].strip(), []).append(r)
    for row in rows:
        seen: dict = {}
        ev = []
        for u in row["your_urls"]:
            for r in by_page.get(u, []):
                ev.append({"page": u, "query": r["query"], "clicks": int(r.get("clicks") or 0), "impressions": int(r.get("impressions") or 0)})
                seen.setdefault(r["query"], set()).add(u)
        row["search"] = ev
        row["shared_queries"] = sorted(q for q, pages in seen.items() if len(pages) > 1)
    return rows


def to_csv(rows: list[dict]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["question", "intent", "family", "decision", "why", "your_urls", "published_elsewhere"])
    for r in rows:
        w.writerow([r["question"], r["intent"], r["family"], r["decision"], r["why"], " ".join(r["your_urls"]),
                    " ".join(u["url"] for u in r["elsewhere"])])
    return buf.getvalue()
