import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
EXAMPLE = ROOT / "examples" / "fictional"


@pytest.fixture
def example(tmp_path):
    """A private copy of the fictional run, with its sources frozen into a fresh cache."""
    dst = tmp_path / "fictional"
    shutil.copytree(EXAMPLE, dst, ignore=shutil.ignore_patterns("cache", "out"))
    r = subprocess.run([sys.executable, "-m", "claimgate", "import", str(dst / "run.json")], cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return dst


def load_run(d):
    return json.loads((d / "run.json").read_text())


def gate_of(d, run=None, stopped=None):
    from claimgate.gate import run_gate

    run = run or load_run(d)
    index = json.loads((d / "cache" / "index.json").read_text())
    return run, run_gate(run, index, d / "cache", stopped or {})


def prose_of(d):
    return json.loads((d / "prose.json").read_text())
