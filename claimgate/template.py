"""Comparison page template: semantic HTML, exhibits and FAQPage JSON-LD, from checked prose.

Everything a reader sees as a figure, a name, a date or a reason is written here from data:
fact values, vendor names, source dates and gate reasons. The prose only supplies the words
around them, and it has passed check_prose() before this module is called.
"""
from __future__ import annotations

import html
import json

from .gate import ACCEPTED
from .prose import expand
from .sources import excerpt_bounds, normalize, sha256

NOT_DOCUMENTED = "Not documented in the sources reviewed."


def _esc(s: str) -> str:
    return html.escape(s, quote=True)


class Exhibits:
    def __init__(self, facts, report, vendors, texts):
        self.facts, self.report, self.vendors, self.texts = facts, report, vendors, texts
        self.order: list[str] = []

    def number(self, fact_id: str) -> int:
        if fact_id not in self.order:
            self.order.append(fact_id)
        return self.order.index(fact_id) + 1

    def record(self, fact_id: str) -> dict:
        f = self.facts[fact_id]
        src = self.report["sources"][f["source"]]
        v = self.report["verdicts"][fact_id]
        third_party_price = v["code"] == "third_party_price"
        cut = (False, False)
        if v["code"] in ("not_collected", "not_frozen", "no_date", "quote_missing", "changed_after_freeze") or f["source"] not in self.texts:
            ex = None
        elif third_party_price or f.get("kind") == "absence":
            ex = normalize(f["quote"])
        else:
            ex, *cut = excerpt_bounds(self.texts[f["source"]], f["quote"])
        return {
            "n": self.number(fact_id) if v["status"] == ACCEPTED else None,
            "fact": fact_id,
            "vendor": self.vendors[f["vendor"]]["name"],
            "attribute": f["attribute"],
            "value": None if third_party_price else f["value"],
            "status": v["status"],
            "reason": v["reason"],
            "recheck_before_publishing": v.get("recheck_before_publishing", False),
            "quote": normalize(f["quote"]) or None,
            "pattern": f.get("pattern"),
            "excerpt": ex,
            # the excerpt was cut inside a sentence (show an ellipsis there); not part of the hashed text
            "excerpt_cut": {"before": bool(cut[0]), "after": bool(cut[1])},
            # two fingerprints: the whole frozen file (re-hashed by the gate at build), and the excerpt
            # (re-hashed wherever gate.js runs)
            "excerpt_sha256": sha256(ex) if ex is not None else None,
            "source": {
                "id": f["source"], "title": src["title"], "url": src["url"],
                "publisher": self.vendors.get(src["publisher"], {}).get("name", src["publisher"]),
                "sha256": src.get("sha256"), "dates": src.get("dates", {}),
                "evidence": {k: src.get(f"{k}_evidence") for k in ("published", "updated", "document_year") if k in src.get("dates", {})},
                "provenance": src.get("provenance"),
            },
        }


def _sentence_html(s: dict, ctx) -> str:
    text = _esc(expand(s["text"], ctx["accepted"], ctx["vendors"]))
    if s.get("editorial") or not s.get("refs"):
        return f'<span class="editorial" data-kind="editorial">{text}</span>'
    nums = [ctx["ex"].number(r) for r in s["refs"]]
    refs = " ".join(str(n) for n in nums)
    marks = "".join(f'<a class="exref" href="#exhibit-{n}" data-ex="{n}">Ex.&nbsp;{n}</a>' for n in nums)
    return f'<span class="claim" tabindex="0" role="button" aria-expanded="false" data-ex="{refs}">{text}{marks}</span>'


def _cites_vendor(sentences, facts, vid) -> bool:
    return any(facts.get(r, {}).get("vendor") == vid for s in sentences for r in s.get("refs", []))


def render(prose: dict, run: dict, report: dict, texts: dict, not_collected: dict) -> dict:
    """not_collected: vendor id -> {"short", "long"} code-written texts for vendors whose sources were refused
    and never frozen. Copies a reviewer saved carry their provenance on each exhibit; the note that sums
    them up goes to page.json, for the page's method section, not into the draft."""
    vendors = run["vendors"]
    facts = {f["id"]: f for f in run["facts"]}
    accepted = {k: f for k, f in facts.items() if report["verdicts"][k]["status"] == ACCEPTED}
    ex = Exhibits(facts, report, vendors, texts)
    ctx = {"accepted": accepted, "vendors": vendors, "ex": ex}
    exp = lambda t: expand(t, accepted, vendors)

    parts, faq_ld, title, meta = [], [], "", ""
    blocks = prose["blocks"]
    for b in blocks:
        t = b["type"]
        if t == "title":
            title = exp(b["text"])
            parts.append(f'<h1 class="draft-title">{_esc(title)}</h1>')
        elif t == "meta":
            meta = exp(b["text"])
            parts.append(f'<p class="draft-dek">{_esc(meta)}</p>')
            for vid, note in not_collected.items():
                parts.append(f'<p class="held-note held-lead" data-vendor="{_esc(vid)}"><b>{_esc(vendors[vid]["name"])}:</b> {_esc(note["long"])}</p>')
        elif t == "question":
            parts.append(f'<h2 class="q" id="{_esc(b["id"])}">{_esc(exp(b["text"]))}</h2>')
        elif t == "answer":
            parts.append('<p class="answer">' + " ".join(_sentence_html(s, ctx) for s in b["sentences"]) + "</p>")
            av = b.get("also_vendor")
            if av and av in not_collected:
                parts.append(f'<p class="held-note" data-vendor="{_esc(av)}"><b>{_esc(vendors[av]["name"])}:</b> '
                             f'{_esc(not_collected[av]["short"][0].lower() + not_collected[av]["short"][1:])}.</p>')
            elif av and not _cites_vendor(b["sentences"], facts, av):
                parts.append(f'<p class="held-note undocumented-note" data-vendor="{_esc(av)}"><b>{_esc(vendors[av]["name"])}:</b> '
                             f'{NOT_DOCUMENTED[0].lower() + NOT_DOCUMENTED[1:]}</p>')
        elif t == "table":
            cols = b["vendors"]
            head = "".join(f'<th scope="col">{_esc(vendors[v]["name"])}</th>' for v in cols)
            rows = []
            for r in b["rows"]:
                cells = []
                for v in cols:
                    cell = r["cells"].get(v)
                    label = f' data-label="{_esc(vendors[v]["name"])}"'
                    if v in not_collected:
                        cells.append(f'<td class="not-collected"{label}>{_esc(not_collected[v]["short"])}</td>')
                    elif cell:
                        cells.append(f"<td{label}>{_sentence_html(cell, ctx)}</td>")
                    else:
                        cells.append(f'<td class="undocumented"{label}>{NOT_DOCUMENTED}</td>')
                ask = f'<td class="ask" data-label="Still to ask each vendor">{_esc(r["ask"])}</td>' if r.get("ask") else "<td></td>"
                rows.append(f'<tr><th scope="row">{_esc(r["label"])}</th>{"".join(cells)}{ask}</tr>')
            parts.append(
                f'<table class="compare"><caption>{_esc(exp(b["caption"]))}</caption>'
                f'<thead><tr><th scope="col">What a buyer compares</th>{head}<th scope="col">Still to ask each vendor</th></tr></thead>'
                f'<tbody>{"".join(rows)}</tbody></table>')
        elif t == "faq":
            items = []
            for it in b["items"]:
                q = exp(it["q"])
                a_html = " ".join(_sentence_html(s, ctx) for s in it["a"])
                a_txt = " ".join(exp(s["text"]) for s in it["a"])
                items.append(f'<div class="faq-item"><h3>{_esc(q)}</h3><p>{a_html}</p></div>')
                faq_ld.append({"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a_txt}})
            parts.append(f'<section class="faq"><h2 class="q">{_esc(exp(b["heading"]))}</h2>{"".join(items)}</section>')

    jsonld = {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": faq_ld}
    exhibits = [ex.record(fid) for fid in list(ex.order)]
    held = [ex.record(fid) for fid in facts if report["verdicts"][fid]["status"] != ACCEPTED]
    return {"title": title, "meta": meta, "html": "\n".join(parts), "jsonld": jsonld, "exhibits": exhibits, "held": held}


def jsonld_script(jsonld: dict) -> str:
    return '<script type="application/ld+json">' + json.dumps(jsonld, ensure_ascii=False).replace("</", "<\\/") + "</script>"
