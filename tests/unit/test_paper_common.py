# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
"""Tests for process measurement and scaling aggregation."""

import sys
from pathlib import Path

ROOT = Path(__file__).parents[2]
sys.path.insert(0, str(ROOT / "benchmarks" / "paper"))

from common import run_with_memory  # noqa: E402
from scaling import _median  # noqa: E402
from scaling_worker import structure_variant  # noqa: E402


def test_process_group_memory_is_sampled(tmp_path):
    code = ("import subprocess,time; "
            "p=subprocess.Popen(['/bin/sleep','0.2']); "
            "x=bytearray(4*1024*1024); time.sleep(0.3); p.wait()")
    result = run_with_memory([sys.executable, "-c", code], ROOT, tmp_path / "memory.log", 10)
    assert result["returncode"] == 0
    assert result["peak_rss_kib"] > 0 and result["memory_samples"] > 0
    assert "instantaneous VmRSS" in result["memory_method"]


def test_scaling_median_ignores_missing_values():
    records = [{"x": 1}, {"x": 3}, {"x": None}, {}]
    assert _median(records, "x") == 2
    assert _median([], "x") is None


def test_structure_uses_actual_variant_name():
    assert structure_variant({"variant": "small"}, [{"variant": "small"}]) == "small"
    assert structure_variant({"variant": "large"}, []) == "large"
