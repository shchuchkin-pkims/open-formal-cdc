# SPDX-License-Identifier: Apache-2.0
"""Check both polarities of the result, including a non-vacuous positive case."""
import os

import pytest

from open_formal_cdc.config import parse_config
from open_formal_cdc.executor import make_executor
from open_formal_cdc.flow import run
from open_formal_cdc.results import parse_task


@pytest.mark.skipif(not os.environ.get("OFCDC_EXECUTOR"), reason="OFCDC_EXECUTOR not set")
def test_commit_with_and_without_availability(tmp_path):
    (tmp_path / "sink.sv").write_text("""
module sink #(parameter BUG=0)
  (input clk, input available, input request, output take);
  assign take = request && (available || BUG);
endmodule
""")
    cfg = parse_config({
        "design": {"top": "sink", "files": ["sink.sv"]},
        "clocks": [{"name": "d", "port": "clk"}],
        "inputs": [{"port": p, "clock": "d"} for p in ("request", "available")],
        "options": {"structural": False, "time_models": ["clk2ff"], "cover_depth": 18,
                    "indexed_capture": {"witness_bmc": True, "cover_inputs": {
                        "clk": "toggle", "request": 1, "available": {0: 1, 8: 0}}}},
        "checks": [{"name": "read", "template": "consume_valid", "clock": "d",
                    "consume": "take", "valid": "available"}],
        "variants": {"bad": {"params": {"BUG": 1}}},
    }, tmp_path / "sink.yaml")
    output = tmp_path / "out"
    result = run(cfg, output, make_executor(os.environ["OFCDC_EXECUTOR"]), 1)
    assert {o.variant: o.status for o in result.outcomes} == {"base": "proven", "bad": "cex"}
    for name, expected in (("base", "PASS"), ("bad", "FAIL")):
        root = output / name / "jobs/read"
        assert parse_task(root / "job_clk2ff_prove").status == expected
        assert parse_task(root / "job_clk2ff_cover").status == "PASS"
        assert parse_task(root / "job_clk2ff_witness").status == expected
