# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
"""Tests for paper report aggregation."""

import sys
from pathlib import Path

ROOT = Path(__file__).parents[2]
sys.path.insert(0, str(ROOT / "benchmarks" / "paper"))

from report import automation_totals  # noqa: E402


def test_automation_totals_sum_counters_not_percentages():
    records = []
    for example, mode, total, assigned, found in (("gray_sync", "A", 1, 1, 1),
                                                  ("gray_sync", "H", 1, 1, 1),
                                                  ("async_fifo", "A", 2, 2, 0),
                                                  ("async_fifo", "H", 2, 2, 1)):
        records.append({"status": "completed", "example": example, "mode": mode, "seconds": 1.0,
                        "counts": {"structural_crossings": total, "crossings_with_auto": assigned,
                                   "auto_checks": 2, "explicit_checks": 0, "auto_executed": 2,
                                   "explicit_executed": 0, "standalone_auto": 0, "standalone_explicit": 0},
                        "faults": [{"detected": found == 1}]})
    totals = automation_totals(records)
    assert totals["all"]["structural_crossings"] == 3
    assert totals["all"]["crossings_with_auto"] == 3
    assert totals["all"]["auto_checks"] == 4
    assert totals["all"]["found_A"] == 1 and totals["all"]["found_H"] == 2
    assert totals["async_fifo"]["found_A"] == 0 and totals["async_fifo"]["found_H"] == 1
