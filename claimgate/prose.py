"""Prose check: every number, every name and every claim of the page must come from an accepted fact.

The writer (a model or a person) never types a figure: it writes {{f:fact_id}} and the code
puts the fact's value there, and {{v:vendor_id}} for a vendor name. The check then runs on the
expanded text, so it also catches an edit made after expansion (in a CMS, by hand).

Blocks: title, meta, question, answer (sentences), table (rows of cells), faq (q + sentences).
A sentence is either a claim (refs required) or editorial (no refs, then no number and no name).

Checks on each sentence, after expansion:
  refs        every cited fact exists and was ACCEPTED by the gate;
  unsourced   a claim sentence cites at least one fact;
  numbers     every number belongs to the value of a cited fact, and stands inside that value
              where it occurs in the text (so two cited ranges cannot be recombined);
  owner       the fact that supplies a number, and every cited value, belongs to the vendor
              named closest before it;
  names       every capitalised name (except the first word) is a vendor name or occurs in
              the quote of a cited fact, and a run of such names occurs there as written.
Any failure blocks the export.
"""
from __future__ import annotations

import re

from .gate import numbers

PLACEHOLDER = re.compile(r"\{\{(f|v):([A-Za-z0-9_\-]+)\}\}")
_CAP = re.compile(r"(?<![\w'])([A-Z][A-Za-z0-9&]*(?:[-'][A-Za-z0-9]+)*)")
STOPWORDS = {"I", "Q", "FAQ", "Exhibit", "PDF", "API"}


def expand(text: str, facts: dict, vendors: dict) -> str:
    def sub(m):
        kind, key = m.group(1), m.group(2)
        if kind == "v":
            return vendors[key]["name"] if key in vendors else m.group(0)
        return facts[key]["value"] if key in facts else m.group(0)

    return PLACEHOLDER.sub(sub, text)


def iter_sentences(prose: dict):
    """Yield (where, sentence dict) for every checkable piece of text in the prose."""
    for b in prose["blocks"]:
        t = b["type"]
        if t in ("title", "meta", "question", "heading"):
            yield f"{b['id']}", {"text": b["text"], "refs": b.get("refs", []), "editorial": not b.get("refs")}
        elif t == "answer":
            for i, s in enumerate(b["sentences"]):
                yield f"{b['id']}.{i + 1}", s
        elif t == "table":
            yield f"{b['id']}.caption", {"text": b["caption"], "refs": b.get("caption_refs", []), "editorial": not b.get("caption_refs")}
            for r in b["rows"]:
                yield f"{b['id']}.{r['id']}.label", {"text": r["label"], "refs": [], "editorial": True}
                for vendor, cell in r["cells"].items():
                    if cell:
                        yield f"{b['id']}.{r['id']}.{vendor}", cell
                if r.get("ask"):
                    yield f"{b['id']}.{r['id']}.ask", {"text": r["ask"], "refs": [], "editorial": True}
        elif t == "faq":
            yield f"{b['id']}.heading", {"text": b["heading"], "refs": [], "editorial": True}
            for j, it in enumerate(b["items"]):
                yield f"{b['id']}.{j + 1}.q", {"text": it["q"], "refs": [], "editorial": True}
                for i, s in enumerate(it["a"]):
                    yield f"{b['id']}.{j + 1}.{i + 1}", s


def _vendor_spans(text: str, vendors: dict):
    spans = []
    for vid, v in vendors.items():
        for m in re.finditer(re.escape(v["name"]), text):
            spans.append((m.start(), vid))
    return sorted(spans)


def check_sentence(where: str, s: dict, facts_all: dict, verdicts: dict, vendors: dict) -> list[dict]:
    problems = []
    refs = s.get("refs", [])
    editorial = s.get("editorial", False)
    accepted = {k: f for k, f in facts_all.items() if verdicts.get(k, {}).get("status") == "accepted"}
    text = expand(s["text"], accepted, vendors)

    def bad(code, detail):
        problems.append({"where": where, "code": code, "detail": detail, "text": text})

    for m in PLACEHOLDER.finditer(text):
        bad("refs", f"placeholder {m.group(0)} has no accepted fact or vendor behind it")
    for r in refs:
        if r not in facts_all:
            bad("refs", f"cites {r}, which is not in the fact table")
        elif r not in accepted:
            bad("refs", f"cites {r}, which the gate {verdicts.get(r, {}).get('status', 'did not see')}")
    if not editorial and not refs:
        bad("unsourced", "claim cites no fact")

    cited = [accepted[r] for r in refs if r in accepted]
    nums_ok = {}
    for f in cited:
        for n in numbers(f["value"]):
            nums_ok.setdefault(n, set()).add(f["vendor"])
    spans = _vendor_spans(text, vendors)
    from .gate import _NUM, _WORD_RE  # same tokeniser as the gate

    # where each cited value stands in the text, verbatim (the writer only ever inserts it whole)
    value_spans = []
    for f in cited:
        if f["value"]:
            for m in re.finditer(re.escape(f["value"]), text):
                value_spans.append((m.start(), m.end(), f))
    value_spans.sort(key=lambda v: (v[0], v[2]["id"]))

    tokens = [(m.start(), m.group(0)) for m in _NUM.finditer(text)] + [(m.start(), m.group(0)) for m in _WORD_RE.finditer(text)]
    for pos, tok in sorted(tokens):
        n = numbers(tok)[0]
        if editorial:
            bad("numbers", f"editorial text carries the number {tok}")
            continue
        if n not in nums_ok:
            bad("numbers", f"{tok} is not in any cited fact")
            continue
        if not any(a <= pos < b for a, b, _ in value_spans):
            bad("numbers", f"{tok} matches a cited fact but stands outside its value")
            continue
        before = [vid for p, vid in spans if p < pos]
        owner = before[-1] if before else None
        if owner and owner not in nums_ok[n]:
            bad("owner", f"{tok} comes from a fact about {', '.join(vendors[v]['name'] for v in sorted(nums_ok[n]))}, but the sentence gives it to {vendors[owner]['name']}")

    for a, _b, f in value_spans:
        before = [vid for p, vid in spans if p < a]
        if before and before[-1] != f["vendor"]:
            bad("owner", f"the value of {f['id']} is about {vendors[f['vendor']]['name']}, but the sentence gives it to {vendors[before[-1]]['name']}")

    vendor_words = {w for v in vendors.values() for w in v["name"].split()}
    quote_text = " ".join(f["quote"] + " " + f["value"] for f in cited)
    # a run of capitalised words (one space apart) must also occur as written in a cited quote,
    # so two real names cannot be glued into a third one
    run: list = []

    def flush():
        if len(run) >= 2:
            joined = text[run[0][0]:run[-1][1]]
            if joined not in quote_text:
                bad("names", f"{joined} is not in a cited quote as written")
        run.clear()

    first = True
    for m in _CAP.finditer(text):
        word = re.sub(r"'s$", "", m.group(1))
        # first word of the text, or first word after a sentence end / colon
        start = m.start()
        pre = text[:start].rstrip()
        if first or pre.endswith((".", "?", "!", ":")) or pre == "":
            first = False
            if word not in vendor_words and not re.search(r"[A-Z].*[A-Z]|\d", word):
                flush()
                continue
        first = False
        if word in STOPWORDS or word in vendor_words:
            flush()
            continue
        if len(word) == 1 and word in quote_text:
            flush()
            continue
        if editorial or not re.search(r"(?<![\w])" + re.escape(word) + r"(?![\w])", quote_text):
            bad("names", f"{word} is not a vendor name and is not in a cited quote")
            flush()
            continue
        if run and text[run[-1][1]:start] != " ":
            flush()
        run.append((start, start + len(word)))
    flush()
    return problems


def check_prose(prose: dict, facts_all: dict, verdicts: dict, vendors: dict) -> list[dict]:
    out = []
    for where, s in iter_sentences(prose):
        out += check_sentence(where, s, facts_all, verdicts, vendors)
    return out
