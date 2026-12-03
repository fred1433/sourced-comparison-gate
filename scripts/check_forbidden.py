"""Fail if a tracked file or a commit message contains a forbidden term.

The terms live in .forbidden.local (one per line, ignored by git), so the list itself is never
published. A line starting with "re:" is a regular expression; other lines match as whole words,
case ignored.
"""
import re
import subprocess
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
lst = root / ".forbidden.local"
if not lst.exists():
    sys.exit("no .forbidden.local: nothing to check against")
pats = []
for line in lst.read_text().splitlines():
    line = line.strip()
    if not line or line.startswith("#"):
        continue
    pats.append(re.compile(line[3:]) if line.startswith("re:") else re.compile(r"(?<![\w])" + re.escape(line) + r"(?![\w])", re.I))
files = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"], cwd=root, capture_output=True, text=True).stdout.split()
log = subprocess.run(["git", "log", "--all", "--format=%an %ae %s %b"], cwd=root, capture_output=True, text=True).stdout
hits = 0
for f in files + ["(commit messages)"]:
    text = log if f == "(commit messages)" else (root / f).read_text(errors="replace")
    for i, line in enumerate(text.splitlines(), 1):
        for p in pats:
            if p.search(line):
                hits += 1
                print(f"{f}:{i}: forbidden term")
print(f"{len(files)} files and the commit log checked, {hits} hits")
sys.exit(1 if hits else 0)
