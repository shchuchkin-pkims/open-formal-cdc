# SPDX-License-Identifier: Apache-2.0
"""Mutation scoring must not count an unrelated failure as detection."""
from copy import deepcopy
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).parents[2] / "benchmarks/paper"))
from mutations import BATCHES, prepare
from score_mutations import CASES, GRAY, evaluate


def test_mutation_protocol(tmp_path):
    inputs = {(k, v) for k, (_, variants, _) in BATCHES.items() for v in variants}
    assert len(inputs) == 24
    assert {(k, v) for k, v in inputs if v != "base"} == {(c[0], c[1]) for c in CASES}
    assert len(CASES) == 19
    for batch in BATCHES:
        cfg, _ = prepare(batch, tmp_path / batch)
        assert not cfg.checks and all(not v.expect for v in cfg.variants)
        assert cfg.options.time_models == ["ticks", "clk2ff"]


def example():
    check = {"name": "gray_u_tx_ptr", "status": "proven",
             "models": [{"model": m, "status": "proven"} for m in ("ticks", "clk2ff")]}
    data = {"checks": [check], "audit": {GRAY: {"checks": check["name"], "static_twins": "",
            "audit_ok": True, "positive": True, "reported_verdict": "safe"}}, "sha256": "test"}
    mutant = deepcopy(data)
    mutant["audit"][GRAY].update(positive=False, reported_verdict="unsafe")
    mutant["checks"][0]["status"] = "cex"
    for model in mutant["checks"][0]["models"]:
        model["status"] = "cex"
    return {"gray": {"base": data, "binary": mutant}}


def test_pair_requires_both_models_and_valid_control():
    runs = example()
    assert evaluate(CASES[0], runs)["passed"]
    runs["gray"]["binary"]["checks"][0]["models"].pop()
    assert not evaluate(CASES[0], runs)["passed"]
    runs = example()
    runs["gray"]["base"]["audit"][GRAY]["audit_ok"] = False
    assert evaluate(CASES[0], runs)["result"] == "invalid_control"


@pytest.mark.parametrize("verdict", ["safe", "safe_assuming"])
def test_suspicious_positive_distinct_from_missing_evidence(verdict):
    runs = example()
    mutant = runs["gray"]["binary"]
    mutant["checks"][0]["name"] = "unrelated"
    assert evaluate(CASES[0], runs)["result"] == "missing_property"
    mutant["audit"][GRAY]["reported_verdict"] = verdict
    assert evaluate(CASES[0], runs)["result"] == "positive_requires_review"
    mutant["audit"].clear()
    assert evaluate(CASES[0], runs)["result"] == "missing_path"
