# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
"""Tests for directed repeat scoring and common-model comparison."""

import sys
from pathlib import Path

ROOT = Path(__file__).parents[2]
sys.path.insert(0, str(ROOT / "benchmarks" / "paper"))

from directed import _score, _time_model_rows  # noqa: E402


def _result(statuses):
    return {"runs": [{"run": i + 1, "raw": {"results": [{"check": "c", "status": status}]}}
                     for i, status in enumerate(statuses)]}


def test_repeat_stability_and_known_good_control():
    case = {"id": "e/bad", "example": "e", "variant": "bad", "faults": ["F"]}
    suite = {"faults": {"F": {"class": "gray", "ofcdc": {"name": "c", "status": "cex"}}}}
    stable = _score(case, suite, _result(["cex", "cex", "cex"]), _result(["proven", "proven", "proven"]))
    assert stable[0]["detected"] is True
    unstable = _score(case, suite, _result(["cex", "proven", "cex"]), _result(["proven"] * 3))
    assert unstable[0]["detected"] is False and "unstable" in unstable[0]["reason"]
    suppressed = _score(case, suite, _result(["cex"] * 3), _result(["cex"] * 3))
    assert suppressed[0]["detected"] is False and "known-good" in suppressed[0]["reason"]


def test_time_models_use_only_common_checks():
    case = {"id": "e/base"}
    raw = {"results": [
        {"variant": "base", "check": "both", "template": "gray", "kind": "check", "status": "proven",
         "models": [{"model": "ticks", "status": "proven"}, {"model": "clk2ff", "status": "proven"}]},
        {"variant": "base", "check": "single", "template": "gray", "kind": "check", "status": "proven",
         "models": [{"model": "ticks", "status": "proven"}]},
        {"variant": "base", "check": "different", "template": "gray", "kind": "check", "status": "model_mismatch",
         "models": [{"model": "ticks", "status": "cex"}, {"model": "clk2ff", "status": "proven"}]}]}
    rows = _time_model_rows(case, {"runs": [{"run": 1, "raw": raw}]})
    assert [row["common_models"] for row in rows] == [True, False, True]
    assert [row["agree"] for row in rows] == [True, None, False]
