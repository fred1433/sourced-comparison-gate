# sourced-comparison-gate

A small engine for vendor comparison pages where every claim must come from a current, official source.

It does four things, in order:

1. **Collect** public source documents politely: robots.txt read first and obeyed, an honest User-Agent, a delay between requests, a cache so a URL is fetched once, an explicit path scope per domain, a hard cap on the number of requests, and a permanent stop on a domain (subdomains included) at its first 403, 429 or 503. Only plain GET requests; no form, no workaround.
2. **Freeze and gate** a table of facts. Each fact names its vendor, attribute, value, the exact quote and the source. The gate accepts it only if the source was frozen and still hashes to its fingerprint, carries a date, contains the quote verbatim, contains the value inside the quote, and is published by the vendor the fact is about. Then it compares facts field by field: an older document's value is excluded as superseded when versions say so; two values with no version to order them are both held.
3. **Check the prose** written from the accepted facts. Writers never type figures: they write `{{f:fact_id}}` and `{{v:vendor_id}}`, and the code puts values and names in. The check then runs on the expanded text of every place a reader sees (title, meta description, questions, answers, table caption, cells, row labels, FAQ): each number must belong to a cited fact, stand inside that fact's value where it occurs in the text (two cited ranges cannot be recombined), and belong to the vendor named closest before it; each cited value, with or without a number, must belong to the vendor named closest before it; each capitalised name must be a vendor name or occur in a cited quote, and a run of such names must occur there as written; each claim must cite something; editorial sentences carry no number and no name. Any failure blocks the export.
4. **Map topics** from sitemaps: one row per buyer question, with every URL that already answers it, the intent (brand vs competitor, competitor vs competitor, across categories, alternatives) and a decision (enrich, attach to one canonical URL, create, check intent). Search data plugs in per URL; no overlap threshold is assumed.

Three dates stay separate for every source: the date the document displays (kept only if its words are found in the frozen copy), the sitemap lastmod, and the retrieval date. Facts about features, prices or absences whose source shows no date of its own are flagged "recheck before publishing".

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

On the example, the gate accepts ten facts, excludes the 2022 incident ratio as superseded by the 2026 handbook, holds both signal-group counts (17 and 18 in the same guide), and excludes the third-party price estimate without reproducing its figure. Change `{{f:lf_ratio_2026}}` in `examples/fictional/prose.json` to a typed `9.8x` and `check` exits with code 2.

`collect` fetches the URLs of a real run (`sources` and `topics.sitemaps`) under the `collect` settings of the run file, and prints the number of requests per domain. On the fictional run, after `import`, every URL is already in the cache, so `collect` prints `cached` for each and sends nothing; without `import`, the `.example` domains do not resolve and every URL is refused with a network error.

## Run file

```json
{
  "cache_dir": "cache",
  "prose": "prose.json",
  "collect": {"user_agent": "...", "delay": 4.0, "cap": 40, "scopes": {"vendor.example": ["/docs/"]}},
  "vendors": {"lf": {"name": "Lanternfish", "domains": ["lanternfish.example"]}},
  "sources": [{"id": "lf26", "url": "...", "publisher": "lf", "title": "...", "published": "2026", "published_evidence": "©2026 Lanternfish Inc."}],
  "facts": [{"id": "lf_ratio_2026", "vendor": "lf", "attribute": "F vs A incident likelihood", "value": "9.4x", "version": "2026",
             "quote": "Organizations graded F show a 9.4x higher likelihood ...", "source": "lf26", "kind": "methodology"}],
  "topics": {"brand": "...", "aliases": {}, "names": {}, "families": {}, "sitemaps": [], "sites": []}
}
```

Fact kinds: `methodology`, `feature`, `price`, `absence` (with a `pattern` that must not occur anywhere in the frozen source, for statements such as "no list price on the page"). A copy saved by a reviewer goes under `imports` and is frozen by `claimgate import` with its own retrieval date and provenance:

```json
"imports": [{"url": "https://vendor.example/guide", "path": "imports/guide.html",
             "retrieved_at": "2026-12-01T09:00:00+00:00", "provenance": "saved from a browser by a reviewer on 1 Dec 2026, the collector was refused"}]
```

The gate then treats the copy like a collected page, also on a domain where the collector was stopped: the fingerprint, date, quote and publisher checks all apply, each exhibit carries the provenance, and `build` writes a note in the draft saying where the copies came from instead of marking the vendor "not collected". A page on that domain with no copy stays "not collected". A missing file stops `import` with a plain message.

## Browser mirror

`claimgate/gate.js` runs the same prose check and the exhibit check (quote found in the stored excerpt, excerpt still hashing to its recorded SHA-256) in a browser, so a published page can recompute them on each visit. `tests/test_js_parity.py` runs both implementations on the same sentences and fails if they disagree (needs Node).

## Layout

```
claimgate/collect.py   bounded, polite fetching with cache, scope, cap and permanent stop on refusal
claimgate/sources.py   text extraction (HTML, PDF), normalisation, excerpts, the three dates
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
- Families of vendors are an editorial input in the run file. Where none is set, the decision is "check intent".
- Sitemaps list what exists, not what people search for. The search join adds clicks and impressions per URL and lists queries that land on two URLs of the same row; deciding what to merge stays a human call.
- PDF text extraction can break words across lines; the normaliser rejoins hyphenated line ends, and a quote that still does not match is held, never guessed.
