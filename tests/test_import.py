"""Copies saved by a reviewer: frozen by `import`, then gated like collected sources."""
import json
import subprocess
import sys

from conftest import ROOT, gate_of, load_run

CORVID = "https://corvid.example/guides/complete-guide-to-ratings"
PROVENANCE = "saved from a browser by a reviewer on 1 Dec 2026 after the collector was refused"
REFUSED = {"corvid.example": {"at": "2026-12-01T08:59:00+00:00", "status": 403, "url": CORVID}}


def cli(*args):
    return subprocess.run([sys.executable, "-m", "claimgate", *args], cwd=ROOT, capture_output=True, text=True)


def with_provenance(example):
    run = load_run(example)
    for imp in run["imports"]:
        if imp["url"] == CORVID:
            imp["provenance"] = PROVENANCE
    (example / "run.json").write_text(json.dumps(run, indent=1))
    r = cli("import", str(example / "run.json"))
    assert r.returncode == 0, r.stderr
    return run


def test_import_records_provenance_and_keeps_saved_and_imported_apart(example):
    with_provenance(example)
    rec = json.loads((example / "cache" / "index.json").read_text())[CORVID]
    assert rec["provenance"] == PROVENANCE and rec["saved_on"] == "2026-12-01"
    assert "retrieved_at" not in rec and rec["imported_at"][:4].isdigit()
    _, rep = gate_of(example)
    assert rep["sources"]["cvguide"]["provenance"] == PROVENANCE


def test_imported_copy_on_a_refused_domain_goes_through_the_gate(example):
    run = with_provenance(example)
    _, rep = gate_of(example, run, REFUSED)
    assert rep["verdicts"]["cv_scale"]["status"] == "accepted"
    assert rep["verdicts"]["cv_groups_body"]["code"] == "conflict"
    run["sources"].append({"id": "cv_help", "url": "https://help.corvid.example/articles/1", "publisher": "cv", "title": "Help article"})
    run["facts"].append({"id": "cv_help_x", "vendor": "cv", "attribute": "x", "value": "daily", "quote": "daily", "source": "cv_help"})
    _, rep = gate_of(example, run, {**REFUSED, "help.corvid.example": REFUSED["corvid.example"]})
    assert rep["verdicts"]["cv_help_x"]["code"] == "not_collected"


def test_build_replaces_the_not_collected_banner_with_a_provenance_note(example, tmp_path):
    with_provenance(example)
    (example / "cache" / "stopped.json").write_text(json.dumps(REFUSED))
    r = cli("build", str(example / "run.json"), str(tmp_path / "out"))
    assert r.returncode == 0, r.stdout + r.stderr
    html = (tmp_path / "out" / "article.html").read_text()
    page = json.loads((tmp_path / "out" / "page.json").read_text())
    assert "Not collected" not in html and "not-collected" not in html
    assert "cv" in page["imported"] and "cv" not in page["not_collected"]
    assert PROVENANCE in page["imported"]["cv"] and "corvid.example answered HTTP 403" in page["imported"]["cv"]
    assert PROVENANCE not in html  # the note goes to the method section, not into the draft
    assert any(e["source"]["provenance"] == PROVENANCE for e in page["exhibits"])


def test_import_of_a_missing_file_is_reported(example):
    run = load_run(example)
    run["imports"][0]["path"] = "sources/absent.html"
    (example / "run.json").write_text(json.dumps(run))
    r = cli("import", str(example / "run.json"))
    assert r.returncode == 1 and "import file not found: sources/absent.html" in r.stderr and "Traceback" not in r.stderr
