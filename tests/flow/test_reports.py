# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
"""HTML and SARIF generated from a real SBY result with a counterexample."""

import json
import os
from pathlib import Path

import pytest

from open_formal_cdc.config import load_config
from open_formal_cdc.executor import make_executor
from open_formal_cdc.flow import run as run_flow
from open_formal_cdc.reporting import write_reports

EXECUTOR = os.environ.get("OFCDC_EXECUTOR")


@pytest.mark.skipif(not EXECUTOR, reason="OFCDC_EXECUTOR not set")
def test_reports_from_real_result():
    root = Path(__file__).parents[2] / "examples" / "trace_block"
    out = root / "build" / "reporting"
    result = run_flow(load_config(root / "ofcdc.yaml"), out, make_executor(EXECUTOR), log=lambda _: None)
    assert result.mismatches == 0
    html_path = out / "report" / "index.html"
    sarif_path = out / "report" / "results.sarif"
    write_reports(out / "results.json", html_path, sarif_path)

    text = html_path.read_text()
    assert "repeat" in text and "exact" in text and "cex" in text and "proven" in text
    assert "../base/jobs/repeat/job_ticks_prove/engine_0/trace.vcd" in text
    sarif = json.loads(sarif_path.read_text())
    run = sarif["runs"][0]
    assert any(result["ruleId"] == "check/env_trace_block" and result["level"] == "error"
               for result in run["results"])
    assert all(result["message"]["text"].find("exact") == -1 for result in run["results"])
    assert run["artifacts"]
    assert run["artifacts"][0]["location"]["uri"].endswith("trace.vcd")
