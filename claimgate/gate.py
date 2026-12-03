"""The gate: decides, fact by fact, what a page may say.

Input: a run (vendors, sources, facts) and the frozen sources of the collector.
Output: one verdict per fact, ACCEPTED, HELD or EXCLUDED, with a reason code. Reason
texts are written here, by code, never by a model.

Checks, in order, for each fact:
  1. its source was frozen, by the collector or by `import` of a copy a reviewer saved; a source
     on a domain the collector stopped on, with no frozen copy, is "not collected";
  2. its source carries at least one date (published, updated, sitemap lastmod, retrieval, or the
     saved and imported days of a reviewer's copy); a copyright year alone dates nothing;
  3. the frozen bytes still hash to the fingerprint recorded at freeze time;
  4. the quote is found verbatim in the frozen text;
  5. the source is published by the vendor the fact is about (otherwise third-party: excluded);
  6. every number of the value is in the quote (or, for text values, the value is in the quote);
  7. for an absence fact, the pattern does not occur anywhere in the frozen text.
Then, field by field over the facts still standing:
  8. two values for the same vendor and attribute from documents of different versions:
     the older is EXCLUDED as superseded. A version is a label ("Scoring 3.0"), with an optional
     `version_rank` to order labels that do not sort as text, and an optional `version_evidence`
     that must be found in the fact's own source, else the version is ignored;
  9. two values for the same vendor and attribute with no version to order them: all HELD.
Facts about features, prices or absences whose source shows no published or updated date of its
own are flagged "recheck before publishing"; a copyright year does not clear the flag.
"""
from __future__ import annotations

import re
from pathlib import Path

from .sources import contains, extract_text, normalize, sha256, source_dates

ACCEPTED, HELD, EXCLUDED = "accepted", "held", "excluded"

REASONS = {
    "ok": "Quote found verbatim in the frozen official source.",
    "not_collected": "Source not collected: the collector stopped on this domain after HTTP {http}.",
    "not_frozen": "Source was never frozen by the collector.",
    "no_date": "Source has no date: no published date, no sitemap lastmod, no retrieval date.",
    "changed_after_freeze": "Source bytes changed after freeze: fingerprint {got} does not match {want}.",
    "quote_missing": "Quote not found in the frozen source.",
    "value_not_in_quote": "Value {value} is not in the quoted words.",
    "third_party": "Third-party claim excluded: {publisher} is not the vendor it describes.",
    "third_party_price": "Third-party price estimate excluded; the figure is not reproduced.",
    "absence_contradicted": "Absence not confirmed: the pattern occurs in the frozen source.",
    "superseded": "Superseded by {newer}, version {version}, which gives {newer_value} for the same field.",
    "conflict": "Held: the official sources give {values} for the same field.",
}

_NUM = re.compile(r"\d+(?:[.,]\d+)*")
_WORDS = {"zero": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7",
          "eight": "8", "nine": "9", "ten": "10", "eleven": "11", "twelve": "12", "thirteen": "13", "fourteen": "14",
          "fifteen": "15", "sixteen": "16", "seventeen": "17", "eighteen": "18", "nineteen": "19", "twenty": "20",
          "thirty": "30", "forty": "40", "fifty": "50", "sixty": "60", "seventy": "70", "eighty": "80", "ninety": "90",
          "hundred": "100", "thousand": "1000", "million": "1000000", "billion": "1000000000", "dozen": "12"}
_WORD_RE = re.compile(r"\b(" + "|".join(_WORDS) + r")\b", re.I)


def numbers(text: str) -> list[str]:
    """Every number in a text, digits and number words, as canonical strings (thousands commas removed)."""
    out = []
    for m in _NUM.finditer(normalize(text)):
        tok = m.group(0)
        tok = re.sub(r",(?=\d{3}(?!\d))", "", tok).replace(",", ".")
        if re.fullmatch(r"\d+\.\d+", tok):
            whole, frac = tok.split(".")
            frac = frac.rstrip("0")
            tok = str(int(whole)) + ("." + frac if frac else "")
        elif re.fullmatch(r"\d+", tok):
            tok = str(int(tok))
        out.append(tok)
    out += [_WORDS[w.lower()] for w in _WORD_RE.findall(text)]
    return out


def _plain(text: str) -> str:
    """Lower case, punctuation that does not carry meaning (commas, semicolons) folded to spaces."""
    return re.sub(r"\s+", " ", re.sub(r"[,;]", " ", normalize(text).lower())).strip()


def _render(template: str, values: dict) -> str:
    return template.format(**values)


def frozen_text(src: dict, cache_dir: Path) -> str:
    raw = (Path(cache_dir) / src["file"]).read_bytes()
    return extract_text(raw, src.get("content_type", ""))


def run_gate(run: dict, frozen: dict, cache_dir: Path, stopped: dict | None = None) -> dict:
    """run: {vendors, sources, facts}; frozen: collector index (url -> record); stopped: site -> {status}."""
    stopped = stopped or {}
    vendors = run["vendors"]
    sources = {s["id"]: dict(s) for s in run["sources"]}
    texts: dict = {}
    verdicts = {}

    def text_of(sid):
        if sid not in texts:
            src = sources[sid]
            texts[sid] = extract_text((Path(cache_dir) / src["file"]).read_bytes(), src.get("content_type", ""))
        return texts[sid]

    for sid, s in sources.items():
        rec = frozen.get(s["url"])
        if rec:
            s.update({k: rec[k] for k in ("sha256", "retrieved_at", "saved_on", "imported_at", "file", "content_type", "http_last_modified", "provenance") if k in rec})
        for kind in ("published", "updated", "document_year"):
            # a date the document displays counts only if the words that show it are in the frozen copy
            if s.get(kind) and ("file" not in s or not contains(text_of(sid), s.get(f"{kind}_evidence", "\x00"))):
                s[f"{kind}_unverified"] = s.pop(kind)
        s["dates"] = source_dates(s)

    def verdict(f, status, code, **kw):
        verdicts[f["id"]] = {"fact": f["id"], "status": status, "code": code, "reason": _render(REASONS[code], kw)}

    for f in run["facts"]:
        s = sources.get(f["source"])
        if s is None:
            verdict(f, HELD, "not_frozen")
            continue
        site = None if "file" in s else next((k for k in stopped if s["url"].split("/")[2].endswith(k)), None)
        if site:
            verdict(f, HELD, "not_collected", http=stopped[site]["status"])
            continue
        if not set(s.get("dates", {})) - {"document_year"}:
            verdict(f, HELD, "no_date")
            continue
        if "file" not in s:
            verdict(f, HELD, "not_frozen")
            continue
        raw = (Path(cache_dir) / s["file"]).read_bytes()
        got = sha256(raw)
        if got != s["sha256"]:
            verdict(f, HELD, "changed_after_freeze", got=got[:12], want=s["sha256"][:12])
            continue
        text = text_of(f["source"])
        if f.get("kind") == "absence":
            if re.search(f["pattern"], normalize(text)):
                verdict(f, HELD, "absence_contradicted")
                continue
        if not contains(text, f["quote"]):
            verdict(f, HELD, "quote_missing")
            continue
        if s["publisher"] != f["vendor"]:
            pub = vendors.get(s["publisher"], {}).get("name", s["publisher"])
            if f.get("kind") == "price":
                verdict(f, EXCLUDED, "third_party_price")
            else:
                verdict(f, EXCLUDED, "third_party", publisher=pub)
            continue
        if f.get("kind") != "absence":
            vnums = numbers(f["value"])
            if vnums:
                qnums = numbers(f["quote"])
                if any(n not in qnums for n in vnums):
                    verdict(f, HELD, "value_not_in_quote", value=f["value"])
                    continue
            elif _plain(f["value"]) not in _plain(f["quote"]):
                verdict(f, HELD, "value_not_in_quote", value=f["value"])
                continue
        verdict(f, ACCEPTED, "ok")

    # versions: a label, an optional rank, and evidence that must be in the fact's own source
    def version_key(f):
        if not f.get("version"):
            return None
        if f.get("version_evidence") and not contains(text_of(f["source"]), f["version_evidence"]):
            return None
        return float(f["version_rank"]) if f.get("version_rank") is not None else str(f["version"])

    # field by field: same vendor, same attribute, different values
    by_field: dict = {}
    for f in run["facts"]:
        if verdicts[f["id"]]["status"] == ACCEPTED:
            by_field.setdefault((f["vendor"], f["attribute"]), []).append(f)
    for (_vendor, _attr), group in by_field.items():
        by_value: dict = {}
        for f in group:
            by_value.setdefault(normalize(f["value"]).lower(), []).append(f)
        if len(by_value) < 2:
            continue
        newest_of = {}
        for val, fs in by_value.items():
            keys = [(version_key(f), f) for f in fs if version_key(f) is not None]
            newest_of[val] = max(keys, key=lambda kf: kf[0]) if keys and len({type(k) for k, _ in keys}) == 1 else None
        stamps = [nf[0] if nf else None for nf in newest_of.values()]
        if None not in stamps and len({type(x) for x in stamps}) == 1 and len(set(stamps)) == len(stamps):
            winner = max(by_value, key=lambda val: newest_of[val][0])
            ref = newest_of[winner][1]
            for val, fs in by_value.items():
                if val != winner:
                    for f in fs:
                        verdict(f, EXCLUDED, "superseded", newer=sources[ref["source"]]["title"], version=ref["version"], newer_value=ref["value"])
        else:
            listed = " and ".join(sorted({f["value"] for f in group}))
            for f in group:
                verdict(f, HELD, "conflict", values=listed)

    for f in run["facts"]:
        v = verdicts[f["id"]]
        dates = sources.get(f["source"], {}).get("dates", {})
        v["recheck_before_publishing"] = f.get("kind") in ("price", "feature", "absence") and not ({"published", "updated"} & set(dates))
    return {"verdicts": verdicts, "sources": sources}


def accepted_facts(run: dict, report: dict) -> dict:
    return {f["id"]: f for f in run["facts"] if report["verdicts"][f["id"]]["status"] == ACCEPTED}
