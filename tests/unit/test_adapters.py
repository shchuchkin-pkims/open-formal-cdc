# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
import json

from open_formal_cdc.adapters import import_external
from open_formal_cdc.cli import main
from open_formal_cdc.reporting import write_reports


def test_rtl_buddy_adapter_and_cli(tmp_path):
    path = tmp_path / "buddy.json"
    path.write_text(json.dumps({"generator": {"name": "rtl-buddy-cdc", "version": "0.8.1"},
                                "violations": [{"rule_id": "CDC-001", "severity": "error",
                                                "message": "unsynchronized", "instance_path": "top.u_q"}]}))
    data = import_external(path)
    assert data["version"] == "0.8.1"
    outcome = data["results"][0]
    assert outcome["template"] == "CDC-001" and outcome["status"] == "cex"
    assert outcome["origin"]["tool"] == "rtl-buddy"
    html_path = tmp_path / "out" / "index.html"
    sarif_path = tmp_path / "out" / "results.sarif"
    assert main(["report", str(path), "--from", "auto", "--html", str(html_path),
                 "--sarif", str(sarif_path)]) == 0
    assert "unsynchronized" in html_path.read_text()
    run = json.loads(sarif_path.read_text())["runs"][0]
    assert run["results"][0]["ruleId"] == "check/CDC-001"
    assert run["results"][0]["level"] == "error"


def test_clockguard_adapter(tmp_path):
    path = tmp_path / "guard.json"
    path.write_text(json.dumps({"top": "demo", "violations": [
        {"rule": "CDC_BUS", "severity": "warning", "from": "a", "to": "b"}]}))
    outcome = import_external(path)["results"][0]
    assert outcome["variant"] == "clockguard"
    assert outcome["template"] == "CDC_BUS" and outcome["status"] == "unknown"
    assert outcome["models"][0]["detail"] == "a -> b"


def test_opencdc_waiver_adapter(tmp_path):
    path = tmp_path / "opencdc.json"
    path.write_text(json.dumps({"findings": [{"rule_id": "CDC002", "severity": "warning",
                                             "reason": "bus", "waived": True}]}))
    outcome = import_external(path)["results"][0]
    assert outcome["status"] == "note"
    assert outcome["models"][0]["detail"].endswith("(waived)")


def test_icarium_adapter(tmp_path):
    path = tmp_path / "icarium.json"
    path.write_text(json.dumps({"schema_version": "1.0", "groups": [
        {"rule": "CDC-001", "severity": "error", "title": "Unsynchronized control crossing",
         "items": [{"severity": "error", "message": "m1", "waiver": None},
                   {"severity": "warning", "message": "m2", "waiver": {"reason": "reviewed"}}]}]}))
    data = import_external(path)
    assert [o["status"] for o in data["results"]] == ["cex", "note"]
    assert data["results"][0]["template"] == "CDC-001"


def test_sarif_adapter_preserves_trace(tmp_path):
    trace = tmp_path / "trace.vcd"
    trace.write_text("$scope module ofcdc_top $end\n")
    path = tmp_path / "input.sarif"
    path.write_text(json.dumps({"version": "2.1.0", "runs": [{
        "tool": {"driver": {"name": "icarium", "version": "0.1.0", "rules": []}},
        "artifacts": [{"location": {"uri": "trace.vcd"}}],
        "results": [{"ruleId": "CDC-001", "level": "error",
                     "message": {"text": "failure"}, "artifacts": [0]}],
    }]}))
    sarif_path = tmp_path / "out" / "results.sarif"
    write_reports(path, sarif_path=sarif_path, external="auto")
    run = json.loads(sarif_path.read_text())["runs"][0]
    assert run["artifacts"][0]["location"]["uri"] == "../trace.vcd"
