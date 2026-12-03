"""Frozen sources: text extraction, normalisation, fingerprints and the three dates.

A frozen source is the exact bytes the collector received, named by their SHA-256.
Three dates are kept apart, because they mean different things:
- published: a date the document itself displays (with the words that show it);
- lastmod: the date the publisher's sitemap gives for the URL;
- retrieved: when the collector froze the bytes.
A source with none of the three has no date, and the gate holds what rests on it.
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


def excerpt(text: str, quote: str, around: int = 70) -> str:
    """The sentence that holds the quote, with at most `around` characters of context each side,
    cut at sentence ends when there are any, else at word boundaries. Raises if the quote is absent."""
    t, q = normalize(text), normalize(quote)
    i = t.find(q)
    if i < 0:
        raise ValueError("quote not in text")
    j = i + len(q)
    a = max(0, i - around)
    head = t[a:i]
    k = max(head.rfind(". "), head.rfind("? "), head.rfind("! "))
    if k >= 0:
        a += k + 2
    else:
        while a > 0 and t[a - 1] != " ":
            a -= 1
    window = t[j:j + around * 3]
    ends = [m.start() for m in re.finditer(r"[.?!](?= |$)", window)]
    if q.endswith((".", "?", "!")):
        b = j
    elif ends:
        b = j + ends[0] + 1
    else:
        b = min(len(t), j + around)
        while b < len(t) and t[b] != " ":
            b += 1
    return t[a:b].strip()


def source_dates(src: dict) -> dict:
    """The dates a source carries, by kind; missing kinds are absent from the result."""
    out = {}
    if src.get("published"):
        out["published"] = src["published"]
    if src.get("lastmod"):
        out["lastmod"] = src["lastmod"]
    if src.get("retrieved_at"):
        out["retrieved"] = src["retrieved_at"][:10]
    return out
