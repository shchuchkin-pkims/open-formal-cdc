# SPDX-License-Identifier: Apache-2.0
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "benchmarks/paper"))
sys.path.insert(0, str(ROOT / "tests/external"))
from score_transfer import detected  # noqa: E402
from hold_transfer import mutate  # noqa: E402


def test_transfer_requires_both_models_and_clean_control():
    clean = {"ticks": "proven", "clk2ff": "proven"}
    fail = {"ticks": "cex", "clk2ff": "cex"}
    assert detected(clean, fail)
    assert not detected(fail, fail)
    assert not detected(clean, {"ticks": "cex"})
    assert not detected(clean, dict(fail, ticks="unknown"))
    assert not detected(dict(clean, clk2ff="cex"), fail)


def test_hold_mutant_keeps_control_and_moves_only_data():
    source = ("always @(posedge clk) begin\n  if (gate) begin\n"
              "    data_q <= din;\n    req <= ~req;\n  end\nend\n")
    changed = mutate(source, "data_q", "clk", "din")
    assert changed == ("always @(posedge clk) begin\n  data_q <= din;\n"
                       "  if (gate) begin\n    req <= ~req;\n  end\nend\n")
