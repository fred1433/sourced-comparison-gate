"""The browser check (gate.js) and the Python check must agree, sentence by sentence."""
import json
import shutil
import subprocess

import pytest

from claimgate.prose import check_sentence
from claimgate.sources import excerpt, sha256
from conftest import ROOT, gate_of, prose_of

node = shutil.which("node")
pytestmark = pytest.mark.skipif(node is None, reason="node not installed")

CASES = [
    ("{{v:lf}} gives a letter grade from {{f:lf_grades}}.", ["lf_grades"], False),
    ("Organizations graded F at Lanternfish show a 9.8x higher likelihood.", ["lf_ratio_2026"], False),
    ("Lanternfish Vendor Shield gives a letter grade from {{f:lf_grades}}.", ["lf_grades"], False),
    ("Lanternfish ratings run from {{f:cv_scale}}, while Corvid Assure uses {{f:lf_scale}}.", ["cv_scale", "lf_scale"], False),
    ("Corvid Assure uses eleven signal groups.", ["cv_categories"], False),
    ("Organizations graded F were {{f:lf_ratio_2022}} more likely.", ["lf_ratio_2022"], False),
    ("Corvid Assure updates its algorithm once per year.", [], False),
    ("Ask for the last 3 audits.", [], True),
    ("Lanternfish's free plan gives {{f:lf_free}}.", ["lf_free"], False),
    ("It costs 1,200 a year.", ["cv_scale"], False),
    ("Lanternfish ratings run from 0 to 60.", ["lf_scale", "lf_grades"], False),
    ("Corvid Assure gives {{f:lf_free}}.", ["lf_free"], False),
    ("The Forever Free plan gives {{f:lf_free}}.", ["lf_free"], False),
    ("The Free Forever plan gives {{f:lf_free}}.", ["lf_free"], False),
    ("{{v:lf}} is {{f:lf_ratio_2026}} more accurate than {{v:cv}}.", ["lf_ratio_2026"], False),
    ("{{v:lf}} is checked by the Halden Risk Institute.", ["cv_verifier"], False),
    ("Halvorsen ranks {{v:cv}} first.", [], True),
    ("Halvorsen ranks {{v:cv}} ratings from {{f:cv_scale}}.", ["cv_scale"], False),
    ("Ratings at {{v:cv}} run from {{f:cv_scale}}.", ["cv_scale"], False),
]


def test_sentences_agree(example):
    run, rep = gate_of(example)
    facts = {f["id"]: f for f in run["facts"]}
    js_in = {"facts": facts, "verdicts": rep["verdicts"], "vendors": run["vendors"], "prose": prose_of(example),
             "cases": [{"text": t, "refs": r, "editorial": e} for t, r, e in CASES]}
    script = """
const G = require(process.argv[1]);
let s = ''; process.stdin.on('data', d => s += d).on('end', () => {
  const x = JSON.parse(s);
  const out = x.cases.map(c => G.checkSentence('t', c, x.facts, x.verdicts, x.vendors));
  out.push(G.checkProse(x.prose, x.facts, x.verdicts, x.vendors));
  process.stdout.write(JSON.stringify(out));
});"""
    r = subprocess.run([node, "-e", script, str(ROOT / "claimgate" / "gate.js")], input=json.dumps(js_in), capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    js = json.loads(r.stdout)
    py = [check_sentence("t", c, facts, rep["verdicts"], run["vendors"]) for c in js_in["cases"]] + [[]]
    for (text, *_), a, b in zip(CASES + [("whole prose",)], py, js):
        assert [(p["code"], p["detail"]) for p in a] == [(p["code"], p["detail"]) for p in b], text


def test_exhibit_fingerprint_agrees(example):
    text = "Corvid Assure ratings run from 200 to 800 and are recalculated every day."
    ex = excerpt(text, "run from 200 to 800")
    script = """
const G = require(process.argv[1]);
G.verifyExhibit(JSON.parse(process.argv[2])).then(r => process.stdout.write(JSON.stringify(r)));"""
    good = {"excerpt": ex, "quote": "run from 200 to 800", "excerpt_sha256": sha256(ex)}
    r = subprocess.run([node, "-e", script, str(ROOT / "claimgate" / "gate.js"), json.dumps(good)], capture_output=True, text=True)
    assert json.loads(r.stdout)["fingerprint"] is True and json.loads(r.stdout)["quote"] is True
    bad = dict(good, excerpt=ex.replace("800", "900"))
    r = subprocess.run([node, "-e", script, str(ROOT / "claimgate" / "gate.js"), json.dumps(bad)], capture_output=True, text=True)
    assert json.loads(r.stdout)["fingerprint"] is False
