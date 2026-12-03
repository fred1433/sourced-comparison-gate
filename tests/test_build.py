"""Export: written when everything passes, refused (nothing written) when anything blocks."""
import json
import subprocess
import sys

from conftest import ROOT


def build(example, out):
    return subprocess.run([sys.executable, "-m", "claimgate", "build", str(example / "run.json"), str(out)], cwd=ROOT, capture_output=True, text=True)


def test_build_writes_page_parts(example, tmp_path):
    r = build(example, tmp_path / "out")
    assert r.returncode == 0, r.stdout + r.stderr
    page = json.loads((tmp_path / "out" / "page.json").read_text())
    assert page["jsonld"]["@type"] == "FAQPage" and page["jsonld"]["mainEntity"]
    html = (tmp_path / "out" / "article.html").read_text()
    assert "<table" in html and "<caption>" in html and 'scope="row"' in html
    assert "Not documented in the sources reviewed." in html
    assert {e["fact"] for e in page["exhibits"]} >= {"lf_grades", "cv_scale"}
    held = {h["fact"]: h for h in page["held"]}
    assert held["cv_price_estimate"]["value"] is None and "900" not in held["cv_price_estimate"]["excerpt"]


def test_changed_number_blocks_the_export(example, tmp_path):
    p = example / "prose.json"
    p.write_text(p.read_text().replace("show a {{f:lf_ratio_2026}} higher", "show a 9.8x higher"))
    r = build(example, tmp_path / "out")
    assert r.returncode == 2 and "export blocked" in r.stdout
    assert not (tmp_path / "out").exists()


def test_check_command_exit_codes(example):
    ok = subprocess.run([sys.executable, "-m", "claimgate", "check", str(example / "run.json")], cwd=ROOT, capture_output=True, text=True)
    assert ok.returncode == 0
    p = example / "prose.json"
    p.write_text(p.read_text().replace("{{v:cv}} ratings run from", "{{v:cv}} Prism ratings run from"))
    bad = subprocess.run([sys.executable, "-m", "claimgate", "check", str(example / "run.json")], cwd=ROOT, capture_output=True, text=True)
    assert bad.returncode == 2 and "Prism" in bad.stdout


def test_verify_detects_a_changed_source(example):
    ok = subprocess.run([sys.executable, "-m", "claimgate", "verify", str(example / "run.json")], cwd=ROOT, capture_output=True, text=True)
    assert ok.returncode == 0
    index = json.loads((example / "cache" / "index.json").read_text())
    f = example / "cache" / index["https://lanternfish.example/plans/"]["file"]
    f.write_bytes(f.read_bytes() + b" ")
    bad = subprocess.run([sys.executable, "-m", "claimgate", "verify", str(example / "run.json")], cwd=ROOT, capture_output=True, text=True)
    assert bad.returncode == 2 and "CHANGED" in bad.stdout


def test_missing_argument_prints_usage(example):
    r = subprocess.run([sys.executable, "-m", "claimgate", "build", str(example / "run.json")], cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 2 and "usage" in r.stderr
