# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
"""Recover the removed GenBuf receiver assumption R0.1."""

import os
from pathlib import Path

import pytest
import yaml

from open_formal_cdc.config import load_config
from open_formal_cdc.executor import make_executor
from open_formal_cdc.flow import run
from open_formal_cdc.inference import infer

EXECUTOR = os.environ.get("OFCDC_EXECUTOR")
R01 = "always !dst_req[0] -> next !dst_ack[0]"


@pytest.mark.skipif(not EXECUTOR, reason="OFCDC_EXECUTOR not set")
def test_genbuf_assumption_inference():
    root = Path(__file__).parents[2] / "examples" / "genbuf"
    report = infer(load_config(root / "ofcdc.yaml"), root / "build" / "regression",
                   make_executor(EXECUTOR), parallel=8, only=["receiver0_r04"], max_limit=10,
                   log=lambda _: None)
    candidates = {c["expression"]: c for c in report[0]["candidates"]}
    assert R01 in candidates
    assert candidates[R01]["status"] == "candidate"
    assert candidates[R01]["quality"] == 1.0
    assert candidates[R01]["filters"] == {"triviality": "nontrivial", "consistency": "consistent",
                                          "vacuity": "nonvacuous", "assertion": "proven"}
    assert report[0]["justified"] and report[0]["stuttering"]
    exported = yaml.safe_load((root / "build" / "regression" / "assumptions.yaml").read_text())
    assert R01 in [a["expression"] for a in exported["assumptions"]]

    fixed = run(load_config(root / "fixed.yaml"), root / "build" / "regression_fixed",
                make_executor(EXECUTOR), log=lambda _: None)
    assert fixed.mismatches == 0
    assert len(fixed.outcomes) == 1
    assert [m.status for m in fixed.outcomes[0].models] == ["proven", "proven"]
