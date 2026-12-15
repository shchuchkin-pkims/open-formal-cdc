# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
"""Unit tests for the paper automation collector (no solver required)."""

import json
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).parents[2]
sys.path.insert(0, str(ROOT / "benchmarks" / "paper"))

from automation import _automation_counts, _score, prepare_case  # noqa: E402


def test_a_h_configs_differ_only_in_explicit_checks_and_oracle(tmp_path):
    case = {"id": "async_fifo/overflow", "example": "async_fifo", "variant": "overflow",
            "faults": ["FIFO-OVERFLOW"]}
    a, ma = prepare_case(case, tmp_path, "A")
    h, mh = prepare_case(case, tmp_path, "H")
    assert not a.checks and not a.crossings
    assert [c.name for c in h.checks] == ["fifo"]
    assert a.clocks == h.clocks and a.inputs == h.inputs and a.resets == h.resets
    assert a.options.time_models == h.options.time_models
    assert a.options.provenance and h.options.provenance
    assert not a.variants[0].expect and not h.variants[0].expect
    assert ma["oracle"]["variant_expect"]["overflow"]["fifo"] == "cex"
    assert ma["comparable"] and mh["comparable"]
    saved_a = yaml.safe_load((tmp_path / "configs" / "async_fifo__overflow" / "A.yaml").read_text())
    assert "expect" not in saved_a and "checks" not in saved_a and "crossings" not in saved_a


def test_automation_counts_shared_monitor_once_and_no_scheme_in_denominator():
    checks = [
        {"name": "auto", "kind": "check", "origin": "automatic", "crossings": ["x1", "x2"],
         "executed": True},
        {"name": "manual", "kind": "check", "origin": "explicit_yaml", "crossings": [],
         "executed": False},
    ]
    crossings = []
    for name, scheme, assigned in (("x1", "ndff_bus", True), ("x2", "none", True),
                                   ("x3", "none", False), ("reset", "reset_domain", False)):
        crossings.append({"crossing": {"name": name, "scheme": scheme,
                                      "checks": ["auto"] if assigned else []}})
    data = {"variants": {"v": {"selected": {"crossings": crossings, "checks": checks}}}}
    counts = _automation_counts(data, "v")
    assert counts["structural_crossings"] == 3
    assert counts["crossings_with_auto"] == 2
    assert counts["auto_checks"] == 1 and counts["explicit_checks"] == 1
    assert counts["auto_executed"] == 1 and counts["explicit_executed"] == 0
    assert counts["standalone_explicit"] == 1


def test_fifo_interface_monitor_is_required_for_overflow_score():
    suite = json.loads((ROOT / "benchmarks" / "suite.json").read_text())
    case = next(c for c in suite["cases"] if c["id"] == "async_fifo/overflow")
    without = {"results": [{"check": "gray_wptr", "status": "proven"}]}
    with_fifo = {"results": [{"check": "fifo", "status": "cex"}]}
    assert _score(case, suite, without, None)[0]["detected"] is False
    assert _score(case, suite, with_fifo, None)[0]["detected"] is True
    auto = {"results": [{"check": "fifo_mem", "status": "cex"}]}
    assert _score(case, suite, auto, None)[0]["detected"] is True
    assert not _score(case, suite, auto, auto)[0]["detected"]
