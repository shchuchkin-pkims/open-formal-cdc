# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
"""Recognition of representative OpenSPARC ccu_divider clock modes."""

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
sys.path.insert(0, str(ROOT / "tests" / "external"))

from ccu_divider import run_mode  # noqa: E402

EXECUTOR = os.environ.get("OFCDC_EXECUTOR")


@pytest.mark.skipif(not EXECUTOR, reason="OFCDC_EXECUTOR not set")
def test_ccu_divider_representative_modes(tmp_path):
    for div in (0, 1, 10, 14):
        result = run_mode(div, EXECUTOR, tmp_path)
        assert result["ok"], result
        assert result["domains"] == ["a"]
        assert result["generated"]
        assert result["counts"] == {}
        assert result["warnings"] == []
