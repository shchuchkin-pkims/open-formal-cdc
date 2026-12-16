# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
import json
import runpy
from pathlib import Path

from open_formal_cdc.cli import main
from open_formal_cdc.compare import compare_suite
from open_formal_cdc.compare import rtl_pairs

ROOT = Path(__file__).parents[2]


def test_control_must_be_stable_and_sources_match(tmp_path):
    suite = json.loads((ROOT / "benchmarks/suite.json").read_text())
    suite["cases"] = [case for case in suite["cases"] if case["id"] == "gray_sync/binary"]
    for key in ("gray_sync__base", "gray_sync__binary"):
        (tmp_path / key).mkdir()
        for tool in ("ofcdc", "jasper"):
            src = ROOT / "benchmarks/results" / key / f"{tool}.json"
            (tmp_path / key / src.name).write_bytes(src.read_bytes())
    assert rtl_pairs(tmp_path, suite)["groups"]["all"]["known"] == 1
    path = tmp_path / "gray_sync__base/ofcdc.json"
    doc = json.loads(path.read_text())
    doc["runs"][0]["raw"]["results"][0]["status"] = "cex"
    path.write_text(json.dumps(doc))
    assert "unstable" in rtl_pairs(tmp_path, suite)["excluded"]["GRAY-BINARY"]
    doc["source_sha256"] = "0" * 64
    path.write_text(json.dumps(doc))
    assert "hashes" in rtl_pairs(tmp_path, suite)["excluded"]["GRAY-BINARY"]


def test_compare_matches_existing_benchmark_scorer():
    summary = compare_suite(ROOT, ROOT / "benchmarks" / "suite.json")
    legacy = runpy.run_path(str(ROOT / "benchmarks" / "score.py"))["score_all"]()
    assert summary["totals"] == legacy["totals"]
    assert summary["rtl_pairs"] == legacy["rtl_pairs"]
    pairs = summary["rtl_pairs"]
    assert pairs["groups"]["property"] == {"known": 6, "ofcdc": 6, "jasper": 6}
    assert pairs["groups"]["all"] == {"known": 12, "ofcdc": 12, "jasper": 8}
    assert set(pairs["excluded"]) == {"FIFO-RESET"}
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
