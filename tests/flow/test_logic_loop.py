# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
"""The generated Yosys script must not leave an equivalent structural loop."""

import os
import re
import shutil
from pathlib import Path

import pytest

from open_formal_cdc.config import load_config
from open_formal_cdc.executor import make_executor
from open_formal_cdc.flow import run

EXECUTOR = os.environ.get("OFCDC_EXECUTOR")


@pytest.mark.skipif(not EXECUTOR, reason="OFCDC_EXECUTOR not set")
def test_generated_script_removes_equivalent_logic_loop():
    root = Path(__file__).parents[2] / "examples" / "logic_loop"
    out = root / "build" / "loop_regression"
    executor = make_executor(EXECUTOR)
    result = run(load_config(root / "ofcdc.yaml"), out, executor, log=lambda _: None)
    assert result.mismatches == 0
    assert [o.status for o in result.outcomes] == ["proven"]

    job = out / "base" / "jobs" / "loop_free_gray"
    sby = (job / "job.sby").read_text().splitlines()
    script = sby[sby.index("[script]") + 1:sby.index("[files]")]
    selected = []
    for line in script:
        match = re.match(r"^(?:ticks|clk2ff)_(?:prove|cover): (.*)$", line)
        if match:
            if line.startswith("ticks_prove:"):
                selected.append(match.group(1))
        else:
            selected.append(line)
    (job / "check.ys").write_text("\n".join(selected + ["check -assert", ""]))
    sync_root = job.parents[1]
    shutil.copy2(sync_root / "rtl" / "logic_loop.sv", job / "logic_loop.sv")
    executor.sync_up(sync_root)
    try:
        checked = executor.run("yosys -q -l check.log check.ys", job, timeout=120)
    finally:
        executor.sync_down(sync_root)
    assert checked.returncode == 0, (job / "check.log").read_text(errors="replace")[-2000:]
