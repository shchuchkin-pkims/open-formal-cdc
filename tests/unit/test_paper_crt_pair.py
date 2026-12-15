# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
"""Tests for independent paired CRT metric recomputation."""

import sys
from pathlib import Path

ROOT = Path(__file__).parents[2]
sys.path.insert(0, str(ROOT / "benchmarks" / "paper"))

from crt_pair import change_records, exact, merge_records, paired_counts, rule_metrics  # noqa: E402


def record(case_id, expected, observed, netlist=True, formal=None):
    return {"case_id": case_id, "top": "top", "rtl_sha256": "r", "sdc_sha256": "s",
            "copied_rtl_sha256": "r", "netlist_sha256": "n",
            "build": {"netlist_exists": netlist},
            "expected_all": expected, "expected_supported": expected, "observed": observed,
            "structure_crossings": [], "warnings": [], "formal": formal}


def test_duplicates_empty_oracle_and_missing_netlist():
    expected = [{"rule": "CDC-001", "line": 1}, {"rule": "CDC-001", "line": 1}]
    incomplete = record("dup", expected, [{"rule": "CDC-001", "line": 1, "name": "x"}])
    complete = record("dup", expected, [{"rule": "CDC-001", "line": 1, "name": "x"},
                                        {"rule": "CDC-001", "line": 1, "name": "x"}])
    assert exact(incomplete) == (False, False)
    assert exact(complete) == (True, True)
    assert exact(record("empty", [], [])) == (True, True)
    assert exact(record("missing", [], [], netlist=False)) == (False, False)
    metrics = rule_metrics([record("empty", [], [])], "S")
    assert all(row["precision"] == "NA" and row["recall"] == "NA" for row in metrics)


def test_b_c_d_and_line_change_are_not_inferred_from_totals():
    s = [record("b", [], []),
         record("c", [{"rule": "CDC-001", "line": 1}], []),
         record("d", [{"rule": "CDC-001", "line": 1}], []),
         record("line", [], [])]
    f = [record("b", [], []),
         record("c", [{"rule": "CDC-001", "line": 1}], [{"rule": "CDC-001", "line": 1, "name": "x"}]),
         record("d", [{"rule": "CDC-001", "line": 1}], []),
         record("line", [], [])]
    s[0]["observed"] = [{"rule": "CDC-003", "line": 2, "name": "y"}]
    s[1]["observed"] = [{"rule": "CDC-001", "line": 1, "name": "x"}]
    f[1]["observed"] = []
    s[2]["observed"] = [{"rule": "CDC-003", "line": 2, "name": "y"}]
    f[2]["observed"] = [{"rule": "CDC-003", "line": 2, "name": "y"}]
    s[3]["observed"] = [{"rule": "CDC-001", "line": 10, "name": "x"}]
    f[3]["observed"] = [{"rule": "CDC-001", "line": 11, "name": "x"}]
    for record_ in (s[3], f[3]):
        record_["expected_all"] = record_["expected_supported"] = [{"rule": "CDC-001", "line": 10}]
    merged = merge_records(s, f)
    counts = paired_counts(merged)
    assert (counts["a"], counts["b"], counts["c"], counts["d"], counts["N"]) == (1, 1, 1, 1, 4)
    changes = change_records(merged)
    line = next(c for c in changes if c["case_id"] == "line")
    assert line["S_exact"] and line["F_exact"]
    assert line["changes"][0]["S_lines"] == {10: 1}
    assert line["changes"][0]["F_lines"] == {11: 1}
