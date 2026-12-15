# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
"""Depth/width scaling with the explicit source-state abstraction."""

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
sys.path.insert(0, str(ROOT / "tests" / "external"))

from plassan_fifo import run_case  # noqa: E402

EXECUTOR = os.environ.get("OFCDC_EXECUTOR")


@pytest.mark.skipif(not EXECUTOR, reason="OFCDC_EXECUTOR not set")
def test_plassan_fifo_depth_and_width_scaling():
    out = ROOT / "build" / "plassan_fifo_regression"
    narrow = run_case(3, 8, EXECUTOR, out)
    wide = run_case(3, 128, EXECUTOR, out)
    assert narrow["ok"] and wide["ok"]
    assert [v["cuts"] for v in narrow["variants"]] == [v["cuts"] for v in wide["variants"]]
    assert all(v["cuts"] == ["counter"] and v["rounds"] == 2
               for v in narrow["variants"] + wide["variants"])
