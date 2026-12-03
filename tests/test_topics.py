"""Topic map on the fictional sitemaps: aliases merged, intents kept apart, one decision per row."""
import json
import subprocess
import sys

from claimgate.topics import ATTACH, CHECK, CREATE, ENRICH, join_search
from conftest import ROOT


def rows_of(example, tmp_path, search=None):
    cmd = [sys.executable, "-m", "claimgate", "topics", str(example / "run.json"), str(tmp_path / "out")]
    if search:
        cmd += ["--search", str(search)]
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return {row["question"]: row for row in json.loads((tmp_path / "out" / "topics.json").read_text())}


def test_aliases_and_reversed_pairs_merge(example, tmp_path):
    rows = rows_of(example, tmp_path)
    row = rows["How do Corvid Assure and Pinecrest differ?"]
    assert len(row["elsewhere"]) == 2  # corvidassure-vs-pinecrest and pinecrest-vs-corvid-assure


def test_decisions(example, tmp_path):
    rows = rows_of(example, tmp_path)
    assert rows["How do Lanternfish and Corvid Assure differ?"]["decision"] == ATTACH
    assert rows["How do Lanternfish and Pinecrest differ?"]["decision"] == ENRICH
    assert rows["How do Corvid Assure and Pinecrest differ?"]["decision"] == CREATE
    assert rows["How do Lanternfish and Gullwing differ?"]["decision"] == CHECK
    assert rows["How do Lanternfish and Tidewater differ?"]["decision"] == CHECK
    assert rows["What are the alternatives to Lanternfish?"]["decision"] == CHECK


def test_intents_kept_apart(example, tmp_path):
    rows = rows_of(example, tmp_path)
    assert rows["How do Lanternfish and Corvid Assure differ?"]["intent"] == "Brand vs competitor"
    assert rows["How do Corvid Assure and Pinecrest differ?"]["intent"] == "Competitor vs competitor"
    assert rows["How do Lanternfish and Gullwing differ?"]["intent"] == "Across categories"
    assert rows["What are the alternatives to Corvid Assure?"]["intent"] == "Alternatives"


def test_search_export_plugs_in_and_flags_shared_queries(example, tmp_path):
    csv = tmp_path / "gsc.csv"
    csv.write_text("page,query,clicks,impressions\n"
                   "https://lanternfish.example/compare-lanternfish-vs-corvid-assure/,lanternfish vs corvid,12,340\n"
                   "https://lanternfish.example/blog/why-teams-pick-lanternfish-over-corvid-assure/,lanternfish vs corvid,3,210\n")
    rows = rows_of(example, tmp_path, csv)
    row = rows["How do Lanternfish and Corvid Assure differ?"]
    assert row["shared_queries"] == ["lanternfish vs corvid"]
    assert rows["How do Lanternfish and Pinecrest differ?"]["shared_queries"] == []


def test_csv_written(example, tmp_path):
    rows_of(example, tmp_path)
    head = (tmp_path / "out" / "topics.csv").read_text().splitlines()[0]
    assert head == "question,intent,family,decision,why,your_urls,published_elsewhere"


def test_vendors_in_two_families_share_ground(example, tmp_path):
    run = json.loads((example / "run.json").read_text())
    run["topics"]["families"]["gullwing"] = ["Threat intelligence", "Security ratings"]
    (example / "run.json").write_text(json.dumps(run))
    rows = rows_of(example, tmp_path)
    assert rows["How do Lanternfish and Gullwing differ?"]["intent"] == "Brand vs competitor"
    assert rows["How do Lanternfish and Gullwing differ?"]["decision"] == CREATE
