"""Frozen sources: text extraction, normalisation, fingerprints and the three dates.

A frozen source is the exact bytes the collector received, named by their SHA-256.
Dates are kept apart by kind, because they mean different things:
- published: a publication date the document itself displays (with the words that show it);
- updated: an update date the document displays ("Updated: ..."), never read as a publication date;
- document_year: a copyright year printed on the document; shown, but it dates nothing else;
- lastmod: the date the publisher's sitemap gives for the URL;
- retrieved: when the collector froze the bytes;
- saved / imported: for a copy a reviewer saved, the day it was saved and the day it was imported.
A source with no published, updated, lastmod, retrieved, saved or imported date has no date,
and the gate holds what rests on it.
"""
from __future__ import annotations

import hashlib
import html
import io
import re
from html.parser import HTMLParser

_QUOTES = {"\u2018": "'", "\u2019": "'", "\u201b": "'", "\u2032": "'", "\u201c": '"', "\u201d": '"', "\u201f": '"', "\u2033": '"'}
_DASHES = {"\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2014": "-", "\u2212": "-"}
_SPACES = {"\u00a0": " ", "\u2009": " ", "\u202f": " ", "\u200b": "", "\ufeff": "", "\u00ad": ""}
_TRANS = str.maketrans({**_QUOTES, **_DASHES, **_SPACES})


def normalize(text: str) -> str:
    """Same text, typographic variants folded: curly quotes, dashes, odd spaces, runs of whitespace."""
    text = text.translate(_TRANS)
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)  # PDF line-end hyphenation
    return re.sub(r"\s+", " ", text).strip()


class _TextParser(HTMLParser):
    BLOCK = {"p", "div", "li", "tr", "td", "th", "h1", "h2", "h3", "h4", "h5", "h6", "br", "section", "article", "header", "footer", "table", "ul", "ol", "dt", "dd", "blockquote"}
    SKIP = {"script", "style", "noscript", "svg", "template", "iframe"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self._skip = [], 0
        self.links = []

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self._skip += 1
        elif tag in self.BLOCK:
            self.out.append("\n")
        if tag == "a":
            href = dict(attrs).get("href")
            if href:
                self.links.append(href)

    def handle_endtag(self, tag):
        if tag in self.SKIP and self._skip:
            self._skip -= 1
        elif tag in self.BLOCK:
            self.out.append("\n")

    def handle_data(self, data):
        if not self._skip:
            self.out.append(data)


def html_text(raw: bytes) -> tuple[str, list[str]]:
    p = _TextParser()
    p.feed(raw.decode("utf-8", "replace"))
    text = html.unescape("".join(p.out))
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in text.splitlines()]
    return "\n".join(ln for ln in lines if ln), p.links


def pdf_text(raw: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(raw))
    return "\n".join((page.extract_text() or "") for page in reader.pages)


def extract_text(raw: bytes, content_type: str = "") -> str:
    if raw[:5] == b"%PDF-" or "pdf" in content_type:
        return pdf_text(raw)
    if raw.lstrip()[:5] in (b"<?xml", b"<urls", b"<site"):
        return raw.decode("utf-8", "replace")
    return html_text(raw)[0]


def sha256(data: bytes | str) -> str:
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def contains(haystack: str, needle: str) -> bool:
    """Verbatim match after typographic normalisation (case kept)."""
    return normalize(needle) in normalize(haystack)


def excerpt_bounds(text: str, quote: str, around: int = 70) -> tuple[str, bool, bool]:
    """The sentence that holds the quote, and whether it was cut before or after.

    The start goes back to the beginning of the sentence when one begins within 3 x `around`
    characters, else to a word boundary `around` characters before (cut). The end stops at the
    first sentence end within 3 x `around` characters after the quote, else at a word boundary
    (cut). Raises if the quote is absent."""
    t, q = normalize(text), normalize(quote)
    i = t.find(q)
    if i < 0:
        raise ValueError("quote not in text")
    j = i + len(q)
    a = max(0, i - around * 3)
    head = t[a:i]
    # a sentence end is a stop followed by a space and a capital, digit or opening quote (not a dot leader)
    starts = [m.end() for m in re.finditer(r"[.?!] (?=[A-Z0-9\"'(])", head)]
    k = starts[-1] if starts else -1
    cut_before = False
    if k >= 0:
        a += k
    elif a == 0:
        pass
    else:
        a = max(0, i - around)
        while a > 0 and t[a - 1] != " ":
            a -= 1
        # skip leading tokens with no letter in them (dot leaders, page numbers, separators)
        while a < i:
            nxt = t.find(" ", a)
            if nxt < 0 or nxt >= i or re.search(r"[A-Za-z]", t[a:nxt]):
                break
            a = nxt + 1
        cut_before = a > 0
    window = t[j:j + around * 3]
    ends = [m.start() for m in re.finditer(r"[.?!](?= |$)", window)]
    cut_after = False
    if q.endswith((".", "?", "!")):
        b = j
    elif ends:
        b = j + ends[0] + 1
    else:
        b = min(len(t), j + around)
        while b < len(t) and t[b] != " ":
            b += 1
        cut_after = b < len(t)
    return t[a:b].strip(), cut_before, cut_after


def excerpt(text: str, quote: str, around: int = 70) -> str:
    return excerpt_bounds(text, quote, around)[0]


DATE_KINDS = ("published", "updated", "document_year", "lastmod")


def source_dates(src: dict) -> dict:
    """The dates a source carries, by kind; missing kinds are absent from the result."""
    out = {k: src[k] for k in DATE_KINDS if src.get(k)}
    if src.get("retrieved_at"):
        out["retrieved"] = src["retrieved_at"][:10]
    if src.get("saved_on"):
        out["saved"] = src["saved_on"][:10]
    if src.get("imported_at"):
        out["imported"] = src["imported_at"][:10]
    return out
