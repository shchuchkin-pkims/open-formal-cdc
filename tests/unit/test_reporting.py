# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
import json

from open_formal_cdc.cli import main


def test_html_and_sarif_from_results(tmp_path):
    trace = tmp_path / "trace.vcd"
    trace.write_text("$scope module ofcdc_top $end\n")
    results = tmp_path / "results.json"
    results.write_text(json.dumps({
        "tool": "open-formal-cdc", "version": "test", "config": "demo", "time_models": ["ticks"],
        "results": [
            {"variant": "base", "check": "<bad>", "kind": "check", "template": "gray", "status": "cex",
             "expect": "cex", "ok": True, "assumes": [], "baseline_of": None,
             "models": [{"model": "ticks", "status": "cex", "step": 6, "trace": str(trace),
                         "detail": "failed p", "seconds": 0}]},
            {"variant": "base", "check": "good", "kind": "check", "template": "gray", "status": "proven",
             "expect": "proven", "ok": True, "assumes": [], "baseline_of": None,
             "models": [{"model": "ticks", "status": "proven", "step": None, "trace": None,
                         "detail": "", "seconds": 0}]},
        ],
        "crossings": [{"variant": "base", "crossing": "a->b", "scheme": "ndff", "verdict": "unsafe",
                       "reasons": ["counterexample in <bad>"], "relies_on": [], "expect": "unsafe", "ok": True}],
        "cells": {},
    }))
    (tmp_path / "cdc_model.json").write_text(json.dumps({"variants": {"base": {
        "assumptions": [{"name": "env", "kind": "constant", "state": "environment", "params": {"value": 0}}]
    }}}))
    html_path = tmp_path / "report" / "index.html"
    sarif_path = tmp_path / "report" / "results.sarif"
    assert main(["report", str(results), "--html", str(html_path), "--sarif", str(sarif_path)]) == 0

    text = html_path.read_text()
    assert "&lt;bad&gt;" in text and "<bad>" not in text
    assert "../trace.vcd" in text and "environment" in text
    assert "data-status=\"cex\"" in text and "<script src=" not in text

    sarif = json.loads(sarif_path.read_text())
    assert sarif["version"] == "2.1.0"
    run = sarif["runs"][0]
    assert {rule["id"] for rule in run["tool"]["driver"]["rules"]} == {"check/gray", "cdc/ndff"}
    assert len(run["results"]) == 2
    assert all(result["level"] == "error" for result in run["results"])
    assert run["artifacts"][0]["location"]["uri"] == "../trace.vcd"
