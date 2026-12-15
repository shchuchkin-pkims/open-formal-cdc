# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
"""Structural and M4 checks on pinned public crux/OpenTitan cases."""

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
sys.path.insert(0, str(ROOT / "tests" / "external"))

from crux import GRAY, HAZARD, run_case  # noqa: E402

EXECUTOR = os.environ.get("OFCDC_EXECUTOR")


@pytest.mark.skipif(not EXECUTOR, reason="OFCDC_EXECUTOR not set")
def test_crux_public_cases(tmp_path):
    records = {}
    for case in ("small", "b1", "b3"):
        only = [GRAY, HAZARD[case]] if case == "small" else [HAZARD[case]]
        records[case] = run_case(case, EXECUTOR, tmp_path, only=only)

    for case, record in records.items():
        assert record["ok"], record
        assert all(record["expected"].values())
        assert record["m4"][HAZARD[case]] == "cex"
        assert record["warnings"] == []

    small = records["small"]
    assert small["formal"][GRAY]["status"] == "proven"
    assert small["additional"] == ["gpio_in->cpu_status"]
    assert small["safe_optimized_away"] == ["S4", "S5", "S8"]
    assert set(records["b1"]["additional"]) == {"state_q->fsm_err_o", "token_hash_req->state_q"}
    assert records["b3"]["additional"] == []
