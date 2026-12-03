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
              named closest before it; the same holds for capitalised names: a name taken from a
              quote about one vendor cannot be given to another;
  names       a claim that names a vendor cites at least one fact about that vendor; every
              capitalised word is a vendor name or occurs in the quote of a cited fact (editorial
              text: none at all), and a run of such words occurs there as written. A word at the
              start of a sentence is exempt only when it is an ordinary word: in the short list of
              function words, or written in lower case somewhere in the accepted quotes or the prose.
Any failure blocks the export. What the check does not see: the relation the prose draws between
two cited facts (cause, comparison, ranking), as long as each figure and name sits where it belongs.
"""
from __future__ import annotations

import re

from .gate import numbers

PLACEHOLDER = re.compile(r"\{\{(f|v):([A-Za-z0-9_\-]+)\}\}")
_CAP = re.compile(r"(?<![\w'])([A-Z][A-Za-z0-9&]*(?:[-'][A-Za-z0-9]+)*)")
STOPWORDS = {"I", "Q", "FAQ", "Exhibit", "PDF", "API"}
_LOWER = re.compile(r"(?<![\w'])([a-z][A-Za-z0-9&]*(?:[-'][A-Za-z0-9]+)*)")
# ordinary words that may start a sentence without being read as a name
COMMON = set("""a about according across after against all along also although among an and another any are around
as ask at be because been before being between beyond both but by can could despite did do does during each either
even every few for from had has have he her here his how however i if in instead into is it its just less like many
may might more most must neither no none nor not now of on one only onto or other others our over per same several
she should since so some still such than that the their them then there therefore these they this those though
through thus to today toward towards under unlike until upon us via was we were what whereas when where whether
which while who whom whose why will with within without would yet you your""".split())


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


def check_sentence(where: str, s: dict, facts_all: dict, verdicts: dict, vendors: dict, vocab: set | None = None) -> list[dict]:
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
    quote_of = {}
    for f in cited:
        quote_of[f["vendor"]] = quote_of.get(f["vendor"], "") + " " + f["quote"] + " " + f["value"]
    quote_text = " ".join(f["quote"] + " " + f["value"] for f in cited)
    if vocab is None:
        vocab = ordinary_words([f["quote"] + " " + f["value"] for f in accepted.values()] + [text])

    # a claim that names a vendor must cite something about that vendor
    if not editorial and refs:
        firsts = {}
        for p, vid in spans:
            firsts.setdefault(vid, p)
        about = {f["vendor"] for f in cited}
        for vid in sorted(firsts, key=lambda v: firsts[v]):
            if vid not in about:
                name = vendors[vid]["name"]
                bad("names", f"{name} is named, but no cited fact is about {name}")

    def has_word(word, pool):
        return re.search(r"(?<![\w])" + re.escape(word) + r"(?![\w])", pool) is not None

    # classify each capitalised word, then report runs of words of the same class together
    run: list = []  # [(start, end, cls, owner)]

    def flush():
        if run:
            cls, owner = run[0][2], run[0][3]
            joined = text[run[0][0]:run[-1][1]]
            if cls == "unknown":
                bad("names", f"{joined} is not a vendor name and is not in a cited quote")
            elif cls == "foreign":
                whose = sorted({f["vendor"] for f in cited if has_word(run[0][4], f["quote"] + " " + f["value"])})
                bad("owner", f"{joined} comes from a quote about {', '.join(vendors[v]['name'] for v in whose)}, but the sentence gives it to {vendors[owner]['name']}")
            elif len(run) >= 2 and joined not in (quote_of.get(owner, "") if owner else quote_text):
                bad("names", f"{joined} is not in a cited quote as written")
        run.clear()

    for m in _CAP.finditer(text):
        word = re.sub(r"'s$", "", m.group(1))
        start = m.start()
        pre = text[:start].rstrip()
        at_start = pre == "" or pre.endswith((".", "?", "!", ":"))
        if word in STOPWORDS or word in vendor_words or (at_start and word.lower() in vocab):
            flush()
            continue
        if len(word) == 1 and word in quote_text:
            flush()
            continue
        before = [vid for p, vid in spans if p < start]
        owner = before[-1] if before else None
        pool = quote_of.get(owner, "") if owner else quote_text
        if editorial or not has_word(word, quote_text):
            cls = "unknown"
        elif has_word(word, pool):
            cls = "ok"
        else:
            cls = "foreign"
        if run and (text[run[-1][1]:start] != " " or run[-1][2] != cls):
            flush()
        run.append((start, start + len(word), cls, owner, word))
    flush()
    return problems


def ordinary_words(texts) -> set:
    """Words a writer may use to open a sentence: the function words, plus every word that occurs
    in lower case in the given texts (so "Rating" is ordinary if "rating" occurs, a name is not)."""
    out = set(COMMON)
    for t in texts:
        out.update(m.group(1).lower() for m in _LOWER.finditer(t))
    return out


def check_prose(prose: dict, facts_all: dict, verdicts: dict, vendors: dict) -> list[dict]:
    accepted = {k: f for k, f in facts_all.items() if verdicts.get(k, {}).get("status") == "accepted"}
    sentences = list(iter_sentences(prose))
    vocab = ordinary_words([f["quote"] + " " + f["value"] for f in accepted.values()]
                           + [expand(s["text"], accepted, vendors) for _, s in sentences])
    out = []
    for where, s in sentences:
        out += check_sentence(where, s, facts_all, verdicts, vendors, vocab)
    return out
