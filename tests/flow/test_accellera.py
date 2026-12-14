# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
"""Accellera attributes exported from a real Gray-code proof."""

import os
from pathlib import Path

import pytest

from open_formal_cdc.cli import main
from open_formal_cdc.config import load_config
from open_formal_cdc.executor import make_executor
from open_formal_cdc.flow import run

EXECUTOR = os.environ.get("OFCDC_EXECUTOR")


@pytest.mark.skipif(not EXECUTOR, reason="OFCDC_EXECUTOR not set")
def test_accellera_from_gray_sync():
    root = Path(__file__).parents[2] / "examples" / "gray_sync"
    out = root / "build" / "accellera"
    result = run(load_config(root / "ofcdc.yaml"), out, make_executor(EXECUTOR), log=lambda _: None)
    assert result.mismatches == 0
    output = out / "report" / "model.tcl"
    assert main(["report", str(out / "results.json"), "--accellera", str(output),
                 "--variant", "base"]) == 0
    text = output.read_text()
    assert "accellera_cdc::set_module -name gray_sync" in text
    assert "accellera_cdc::set_clock_group -name a -clocks {clk_a}" in text
    assert "accellera_cdc::set_clock_group -name b -clocks {clk_b}" in text
    assert "-name ptr_b -direction output -type data -logic internal_sync" in text
    assert "-hamming1" not in text
    assert "-type cdc_control" not in text
