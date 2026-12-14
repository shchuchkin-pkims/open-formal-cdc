# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
import json

import pytest

from open_formal_cdc.accellera import write_accellera
from open_formal_cdc.cli import main
from open_formal_cdc.reporting import write_reports


def _model():
    return {"variants": {"base": {
        "design": {"top": "demo", "files": ["demo.sv"]},
        "clocks": [{"name": "a", "port": "clk_a", "period": 10.0}],
        "resets": [{"port": "rst_n", "active_low": True, "clock": "a", "mode": "init"}],
        "inputs": [{"port": "req", "clock": "a"}, {"port": "ptr_a", "clock": "a"},
                   {"port": "cfg", "clock": "a"}],
        "outputs": {"ptr_b": "a", "cap": "a"},
        "clock_domains": {},
        "assumptions": [{"name": "cfg_static", "kind": "static", "state": "proven",
                         "params": {"signal": "cfg"}}],
        "crossings": [
            {"name": "ptr", "from": {"signal": "ptr_a", "clock": "a"},
             "to": {"signal": "ptr_b", "clock": "a"}, "scheme": "ndff_bus", "checks": ["gray_ptr"],
             "verdict": "safe", "reasons": [], "relies_on": [], "structure": {}},
            {"name": "data", "from": {"signal": "req", "clock": "a"},
             "to": {"signal": "cap", "clock": "a"}, "scheme": "mux_enable", "checks": ["en_data"],
             "verdict": "safe_assuming", "reasons": [], "relies_on": ["env"],
             "structure": {"enable": "cap"}},
            {"name": "static", "from": {"signal": "cfg", "clock": "a"},
             "to": {"signal": "ptr_b", "clock": "a"}, "scheme": "static", "checks": [],
             "verdict": "safe", "reasons": [], "relies_on": [], "structure": {}},
        ],
        "checks": [{"name": "gray_ptr", "template": "gray", "status": "proven", "models": []},
                   {"name": "en_data", "template": "en_stable", "status": "proven", "models": []}],
    }}}


def _ports():
    return {"modules": {"demo": {"ports": {
        "clk_a": {"direction": "input", "bits": [1]}, "rst_n": {"direction": "input", "bits": [2]},
        "req": {"direction": "input", "bits": [3]}, "ptr_a": {"direction": "input", "bits": [4, 5]},
        "ptr_b": {"direction": "output", "bits": [6, 7]}, "cfg": {"direction": "input", "bits": [8]},
        "cap": {"direction": "output", "bits": [9]},
    }}}}


def test_accellera_export_and_variant(tmp_path):
    results = tmp_path / "results.json"
    results.write_text(json.dumps({"tool": "open-formal-cdc", "version": "test", "results": []}))
    (tmp_path / "cdc_model.json").write_text(json.dumps(_model()))
    (tmp_path / "base" / "frontend").mkdir(parents=True)
    (tmp_path / "base" / "frontend" / "netlist.json").write_text(json.dumps(_ports()))
    output = tmp_path / "out" / "model.tcl"
    assert main(["report", str(results), "--accellera", str(output)]) == 0
    text = output.read_text()
    assert "accellera_cdc::set_module -name demo" in text
    assert "accellera_cdc::set_clock_group -name a -clocks {clk_a}" in text
    assert "-type clock -clock_period 10.0" in text
    assert "-type async_reset -polarity low" in text
    assert "-name ptr_b -direction output -type data -associated_to_clocks a -logic internal_sync" in text
    assert "-name ptr_a -direction input -type data -associated_from_clocks a -hamming1" in text
    assert "-name cfg -direction input -type data -associated_from_clocks a -cdc_static a" in text
    assert "-name cap -direction output -type cdc_control -associated_to_clocks a" in text
    assert "-type data -type cdc_control" not in text
    assert "verdict=safe_assuming" in text
    assert "cfg_static" in text and "state=proven" in text

    model = _model()
    model["variants"]["separate_resets"] = {}
    (tmp_path / "cdc_model.json").write_text(json.dumps(model))
    with pytest.raises(ValueError, match="--variant"):
        write_accellera(results, output)
    write_reports(results, accellera_path=output, accellera_variant="base")
    assert output.is_file()
