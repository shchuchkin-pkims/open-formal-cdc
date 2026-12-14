# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
import json
import runpy
from pathlib import Path

from open_formal_cdc.cli import main
from open_formal_cdc.compare import compare_suite

ROOT = Path(__file__).parents[2]


def test_compare_matches_existing_benchmark_scorer():
    summary = compare_suite(ROOT, ROOT / "benchmarks" / "suite.json")
    legacy = runpy.run_path(str(ROOT / "benchmarks" / "score.py"))["score_all"]()
    assert summary["totals"] == legacy["totals"]
    assert summary["totals"]["ofcdc"]["detected"] == 13
    assert summary["totals"]["ofcdc"]["known"] == 13 and summary["totals"]["ofcdc"]["unscored"] == 0
    assert summary["totals"]["jasper"]["detected"] == 8
    assert summary["totals"]["jasper"]["known"] == 13 and summary["totals"]["jasper"]["unscored"] == 0
    assert summary["totals"]["ofcdc"]["seconds"] > 0 and summary["totals"]["jasper"]["seconds"] > 0
    for case in summary["cases"]:
        for tool in ("ofcdc", "jasper"):
            for fault in case["tools"][tool]["faults"]:
                assert fault["detected"] is not None
                assert fault["claim"] in ("property", "sufficient_condition", "functional")


def test_compare_cli_writes_json_and_html(tmp_path):
    output = tmp_path / "comparison.json"
    html_path = tmp_path / "index.html"
    assert main(["compare", str(ROOT / "benchmarks" / "suite.json"), "--root", str(ROOT),
                 "--out", str(output), "--html", str(html_path)]) == 0
    summary = json.loads(output.read_text())
    assert summary["totals"]["ofcdc"]["detected"] == 13
    assert summary["totals"]["jasper"]["detected"] == 8
    text = html_path.read_text()
    assert "Open Formal CDC" in text and "Jasper CDC" in text
    assert "M5-RECONVERGE" in text and "sufficient_condition" in text
