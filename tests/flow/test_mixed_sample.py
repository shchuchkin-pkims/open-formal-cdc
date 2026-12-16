# SPDX-License-Identifier: Apache-2.0
"""Exercise clock-qualified injection and partial crossing expectations."""
import os
from pathlib import Path

import pytest

from open_formal_cdc.config import Check, load_config
from open_formal_cdc.executor import make_executor
from open_formal_cdc.flow import run
from open_formal_cdc.results import parse_task

EXAMPLE = Path(__file__).parents[2] / "examples/gray_sync/ofcdc.yaml"
pytestmark = pytest.mark.skipif(not os.environ.get("OFCDC_EXECUTOR"), reason="OFCDC_EXECUTOR not set")


def test_partial_check_expectations(tmp_path):
    cfg = load_config(EXAMPLE)
    result = run(cfg, tmp_path, make_executor(os.environ["OFCDC_EXECUTOR"]), 2, ["gray_u_tx_ptr"])
    assert result.mismatches == 0
    assert {v.variant: (v.verdict, v.expect) for v in result.verdicts} == {
        "base": ("unresolved", None), "binary": ("unsafe", "unsafe"), "step2": ("unsafe", "unsafe")}
    assert all(o.ok for o in result.outcomes)


def test_mixture_sampled_on_the_receiver_clock(tmp_path):
    cfg = load_config(EXAMPLE)
    cfg.variants = [v for v in cfg.variants if v.name == "step2"]
    cfg.checks = [Check("mixed", "nonew", {
        "src": "ptr_a", "dst": "ptr_b", "clocks": ["a", "b"],
        "msi": [{"q": "u_sync.s1", "d": "ptr_a", "clock": "b", "cover_mixed": True}]})]
    result = run(cfg, tmp_path, make_executor(os.environ["OFCDC_EXECUTOR"]), 2, ["mixed"])
    assert {o.check: o.status for o in result.outcomes} == {"mixed": "cex", "mixed_noms": "proven"}
    for model in ("ticks", "clk2ff"):
        cover = parse_task(tmp_path / f"step2/jobs/mixed/job_{model}_cover")
        assert cover.status == "PASS"
        assert "ofcdc_top.c_mixed0" in {name for name, _ in cover.reached}
