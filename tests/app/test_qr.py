"""static/app/qr.js run under Node: structure of the generated QR matrices.

Whether the codes actually scan is checked by hand with an independent
decoder; these tests guard the fixed patterns, version growth and determinism.
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
QR_JS = ROOT / "static" / "app" / "qr.js"

# Loads qr.js with a stub App (it only needs App and TextEncoder for matrices)
# and prints the matrix of every input as rows of "0"/"1", or the error message.
RUNNER = r"""
const fs = require("fs"), vm = require("vm");
const [file, inputsJson] = process.argv.slice(1);
const context = vm.createContext({ App: {}, Core: {}, TextEncoder });
vm.runInContext(fs.readFileSync(file, "utf8"), context, { filename: file });
const out = JSON.parse(inputsJson).map((text) => {
  try {
    const m = context.App.qr.matrix(text);
    const rows = [];
    for (let r = 0; r < m.size; r++) {
      let row = "";
      for (let c = 0; c < m.size; c++) row += m.get(r, c) ? "1" : "0";
      rows.push(row);
    }
    return { size: m.size, rows };
  } catch (e) {
    return { error: String(e.message) };
  }
});
process.stdout.write(JSON.stringify(out));
"""


def run_qr(*texts):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not on PATH")
    proc = subprocess.run([node, "-e", RUNNER, str(QR_JS), json.dumps(list(texts))],
                          capture_output=True, text=True, timeout=60, check=True)
    return json.loads(proc.stdout)


SHORT = "https://pubgolf.example/#/join/AB12"
MEDIUM = "https://pubgolf.example/#/join/" + "x" * 60 + "?query=1"
LONG = "https://pubgolf.example/#/join?code=" + "a1b2c3d4e5" * 26 + "zzzz"  # 300 characters


def finder_ok(rows, top, left):
    for dr in range(-1, 8):
        for dc in range(-1, 8):
            r, c = top + dr, left + dc
            if not (0 <= r < len(rows) and 0 <= c < len(rows)):
                continue
            ring = max(abs(dr - 3), abs(dc - 3))
            expected = ring in (0, 1, 3)   # 3x3 core, gap ring 2, outer ring 3, separator 4
            if (rows[r][c] == "1") != expected:
                return False
    return True


def test_finder_patterns_in_three_corners():
    for m in run_qr(SHORT, MEDIUM, LONG):
        rows, n = m["rows"], m["size"]
        assert finder_ok(rows, 0, 0)
        assert finder_ok(rows, 0, n - 7)
        assert finder_ok(rows, n - 7, 0)
        # ...and not in the fourth corner.
        assert not finder_ok(rows, n - 7, n - 7)


def test_timing_patterns_alternate():
    for m in run_qr(SHORT, LONG):
        rows, n = m["rows"], m["size"]
        for i in range(8, n - 8):
            assert rows[6][i] == ("1" if i % 2 == 0 else "0")
            assert rows[i][6] == ("1" if i % 2 == 0 else "0")
        assert rows[n - 8][8] == "1"   # the always-dark module


def test_version_grows_with_length():
    sizes = [m["size"] for m in run_qr("a", SHORT, MEDIUM, LONG)]
    assert sizes == sorted(sizes) and len(set(sizes)) == 4
    assert sizes[0] == 21                       # version 1
    assert all((s - 17) % 4 == 0 for s in sizes)
    assert sizes[-1] <= 4 * 13 + 17             # 300 characters fit in version 13 at level M


def test_deterministic():
    a, b = run_qr(MEDIUM, MEDIUM)
    assert a == b
    c, = run_qr(MEDIUM)
    assert a == c
    d, = run_qr(MEDIUM + "!")
    assert d["rows"] != a["rows"]


def test_too_long_text_is_a_clear_error():
    ok, too_long = run_qr("x" * 2331, "x" * 2332)
    assert ok["size"] == 177
    assert "too long" in too_long["error"]
