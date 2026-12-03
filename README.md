# sourced-comparison-gate

A small engine for vendor comparison pages where every claim must come from a dated, official source.

It does four things, in order:

1. **Collect** public source documents politely: robots.txt read first and obeyed (a robots.txt that answers 5xx or cannot be reached counts as a refusal, as RFC 9309 asks), an honest User-Agent, a delay between requests, a cache so a URL is fetched once, an explicit path scope per domain, a hard cap on the number of requests, and a permanent stop on a domain (subdomains included) at its first 403, 429 or 503. Redirects are not followed automatically: each hop passes the stop, scope and robots.txt checks again before it is requested. Only plain GET requests; no form, no workaround.
2. **Freeze and gate** a table of facts. Each fact names its vendor, attribute, value, the exact quote and the source. The gate accepts it only if the source was frozen and still hashes to its fingerprint, carries a date, contains the quote verbatim, contains the value inside the quote, and is published by the vendor the fact is about. Then it compares facts field by field: an older document's value is excluded as superseded when versions say so (a version label such as "Scoring 3.0", an optional rank, and optional evidence that must be found in the fact's own source); two values with no version to order them are both held.
3. **Check the prose** written from the accepted facts. Writers never type figures: they write `{{f:fact_id}}` and `{{v:vendor_id}}`, and the code puts values and names in. The check then runs on the expanded text of every place a reader sees (title, meta description, questions, answers, table caption, cells, row labels, FAQ): each number must belong to a cited fact, stand inside that fact's value where it occurs in the text (two cited ranges cannot be recombined), and belong to the vendor named closest before it; each cited value, with or without a number, must belong to the vendor named closest before it; each capitalised name must be a vendor name or occur in a quote cited for the vendor named closest before it, and a run of such names must occur there as written; a claim that names a vendor must cite a fact about that vendor; a word opening a sentence is exempt only when it is an ordinary word (a short list of function words, or a word the quotes or the prose also write in lower case); each claim must cite something; editorial sentences carry no number and no name. Any failure blocks the export.
4. **Map topics** from sitemaps: one URL per search intent, one row per intent with every matching URL found in the sitemaps, the intent type (brand vs competitor, competitor vs competitor, across categories, alternatives) and a decision (enrich existing page, review related URLs, potential new topic, check intent). A potential new topic needs the two vendors to share a family with the brand; otherwise the decision is check intent. Search data plugs in per URL; no overlap threshold is assumed.

Dates stay separate by kind for every source: a publication date the document displays, an update date it displays ("Updated: ..."), a copyright year printed on it (shown as the document year, never as a publication date), the sitemap lastmod, and the retrieval date; a copy saved by a reviewer carries the day it was saved and the day it was imported instead. A displayed date is kept only if its words are found in the frozen copy. Facts about features, prices or absences whose source shows no publication or update date of its own are flagged "recheck before publishing"; a copyright year does not clear the flag.

## Try it on the fictional example

Everything below runs offline on invented vendors (Lanternfish, Corvid Assure, Meridian Compare). No third-party page is stored in this repository.

```bash
python3 -m pip install -r requirements.txt
python3 -m claimgate import examples/fictional/run.json     # freeze the local fixture copies
python3 -m claimgate verify examples/fictional/run.json     # re-hash every frozen file
python3 -m claimgate gate examples/fictional/run.json       # one verdict per fact
python3 -m claimgate check examples/fictional/run.json      # gate + prose check, exit 2 if blocked
python3 -m claimgate build examples/fictional/run.json out  # page parts: article.html, faq.jsonld.html, page.json
python3 -m claimgate topics examples/fictional/run.json out --search examples/fictional/search.csv
python3 -m pytest -q
```

On the example, the gate accepts eleven facts, excludes the 2022 incident ratio as superseded by the 2026 handbook, holds both signal-group counts (17 and 18 in the same guide), and excludes the third-party price estimate without reproducing its figure. Change `{{f:lf_ratio_2026}}` in `examples/fictional/prose.json` to a typed `9.8x` and `check` exits with code 2.

`collect` fetches the URLs of a real run (`sources` and `topics.sitemaps`) under the `collect` settings of the run file, and prints the number of requests per domain. On the fictional run, after `import`, every URL is already in the cache, so `collect` prints `cached` for each and sends nothing; without `import`, the `.example` domains do not resolve and every URL is refused with a network error.

## Run file

```json
{
  "cache_dir": "cache",
  "prose": "prose.json",
  "collect": {"user_agent": "...", "delay": 4.0, "cap": 40, "scopes": {"vendor.example": ["/docs/"]}},
  "vendors": {"lf": {"name": "Lanternfish", "domains": ["lanternfish.example"]}},
  "sources": [{"id": "lf26", "url": "...", "publisher": "lf", "title": "...", "document_year": "2026", "document_year_evidence": "©2026 Lanternfish Inc."},
              {"id": "cvguide", "url": "...", "publisher": "cv", "title": "...", "updated": "2026-05-04", "updated_evidence": "Updated: May 4, 2026"}],
  "facts": [{"id": "lf_ratio_2026", "vendor": "lf", "attribute": "F vs A incident likelihood", "value": "9.4x",
             "version": "Handbook 2026", "version_rank": 2026, "version_evidence": "Methodology Handbook",
             "quote": "Organizations graded F show a 9.4x higher likelihood ...", "source": "lf26", "kind": "methodology"}],
  "topics": {"brand": "...", "aliases": {}, "names": {}, "families": {}, "sitemaps": [], "sites": []}
}
```

Source dates: `published` is for a publication date the document shows, `updated` for an update date, `document_year` for a copyright year; each needs its `*_evidence` words in the frozen copy, else it is set aside as unverified. Fact kinds: `methodology`, `feature`, `price`, `absence` (with a `pattern` that must not occur anywhere in the frozen source; a pattern only shows that one written form is missing, so prefer a positive quote where the page offers one). A copy saved by a reviewer goes under `imports` and is frozen by `claimgate import`; the day it was saved and the day it was imported are kept apart, with the provenance:

```json
"imports": [{"url": "https://vendor.example/guide", "path": "imports/guide.html",
             "saved_on": "2026-12-01", "provenance": "saved from a browser by a reviewer on 1 Dec 2026 after the collector was refused"}]
```

The gate then treats the copy like a collected page, also on a domain where the collector was stopped: the fingerprint, date, quote and publisher checks all apply, each exhibit carries the provenance, and `build` writes a note in `page.json` saying where the copies came from (for the page's method section) instead of marking the vendor "not collected". A page on that domain with no copy stays "not collected". A missing file stops `import` with a plain message.

## Browser mirror

`claimgate/gate.js` runs the same prose check and the exhibit check (quote found in the stored excerpt, excerpt still hashing to its recorded SHA-256) in a browser, so a published page can recompute them on each visit. Two fingerprints are kept apart: the whole frozen file is re-hashed by the gate at build time; the excerpt shipped with the page is re-hashed wherever `gate.js` runs. Neither re-fetches the live page. `tests/test_js_parity.py` runs both implementations on the same sentences and fails if they disagree (needs Node).

## Layout

```
claimgate/collect.py   bounded, polite fetching with cache, scope, cap and permanent stop on refusal
claimgate/sources.py   text extraction (HTML, PDF), normalisation, excerpts, dates by kind
claimgate/gate.py      fact verdicts with reason codes; reason texts are written by code
claimgate/prose.py     prose check on expanded text
claimgate/template.py  semantic comparison HTML, exhibits, FAQPage JSON-LD
claimgate/topics.py    topic rows, decisions, search-data join, CSV
claimgate/gate.js      browser mirror of the prose and exhibit checks
examples/fictional/    invented vendors, fixtures and prose
tests/                 collector limits, imports, gate verdicts, prose cases, topics, build, JS parity
```

## Limits

- A quote match proves the words exist in the source, not that a reader will interpret them the same way; a person still reads the draft, and legal review stays with the publisher.
- The prose check sees figures, names and who they belong to, not the relation a sentence draws between two cited facts: "X is built from Y", "X predicts better than Y" or a ranking passes when each figure and name sits where it belongs. A reviewer reads for that.
- A word opening a sentence is treated as ordinary when it is a function word or appears in lower case in the quotes or the prose; a name that is also written in lower case somewhere would slip through there.
- Families of vendors are an editorial input in the run file. Where none is set, the decision is "check intent". Vendor names are read from URL slugs; whether a brand was renamed, merged or acquired is not checked.
- Sitemaps list what exists, not what people search for. The search join adds clicks and impressions per URL and lists queries that land on two URLs of the same row; deciding what to merge stays a human call.
- PDF text extraction can break words across lines; the normaliser rejoins hyphenated line ends, and a quote that still does not match is held, never guessed.
