# SPDX-License-Identifier: Apache-2.0
import json

import pytest

from open_formal_cdc.config import parse_config
from open_formal_cdc.executor import LocalExecutor, RunResult
from open_formal_cdc.flow import FlowError, _reuse_frontend, frontend, run
from open_formal_cdc.frontend import source_names


class Stub(LocalExecutor):
    def __init__(self, status="0"):
        super().__init__()
        self.status = status

    def run(self, command, cwd, timeout):
        fe = cwd / "base/frontend"
        if self.status is not None:
            (fe / "netlist.json").write_text(json.dumps({"modules": {"t": {}}}))
            (fe / "rc").write_text(self.status)
        return RunResult(0, "")


def config(tmp_path):
    (tmp_path / "t.sv").write_text("module t; endmodule")
    return parse_config({"design": {"top": "t", "files": ["t.sv"]},
                         "clocks": [{"name": "a", "port": "clk"}]}, tmp_path / "c.yaml")


@pytest.mark.parametrize("status", ["1", None])
def test_failed_frontend_cannot_reuse_old_result(tmp_path, status):
    cfg = config(tmp_path)
    root = tmp_path / "out"
    run(cfg, root, Stub())
    with pytest.raises(FlowError, match="valid netlist"):
        run(cfg, root, Stub(status))
    assert not (root / "results.json").exists()
    assert not (root / "base/frontend/fingerprint.json").exists()


def test_changed_source_or_netlist_rejected(tmp_path):
    cfg = config(tmp_path)
    root = tmp_path / "out"
    frontend(cfg, root, Stub())
    _reuse_frontend(cfg, root, tmp_path / "reuse")
    rtl = tmp_path / "t.sv"
    original = rtl.read_bytes()
    rtl.write_text("module t; wire changed; endmodule")
    with pytest.raises(FlowError, match="changed RTL"):
        _reuse_frontend(cfg, root, root)
    rtl.write_bytes(original)
    (root / "base/frontend/netlist.json").write_text("{}")
    with pytest.raises(FlowError, match="changed RTL"):
        _reuse_frontend(cfg, root, tmp_path / "reuse")


def test_missing_expected_check_fails_regression(tmp_path):
    cfg = config(tmp_path)
    cfg.variants[0].expect = {"lost": "proven"}
    root = tmp_path / "out"
    result = run(cfg, root, Stub())
    assert result.mismatches == 1
    assert json.loads((root / "results.json").read_text())["missing_expected"] == [["base", "lost"]]


def test_duplicate_filenames_are_unique(tmp_path):
    design = config(tmp_path).design
    design.files = [tmp_path / x for x in ("a.sv", "2_a.sv", "other/a.sv")]
    assert len(set(source_names(design))) == 3


def test_include_snapshot_and_nested_reuse(tmp_path):
    cfg = config(tmp_path)
    rtl, = cfg.design.files
    rtl.write_text('`include "pkg/defs.svh"\nmodule t; endmodule')
    parent = tmp_path / "headers/pkg"
    parent.mkdir(parents=True)
    (parent / "defs.svh").write_text('`include "bits.vh"\n')
    nested = parent / "bits.vh"
    nested.write_text("`define WIDTH 2\n")
    cfg.design.slang_args = ["-DTEST", "-I" + str(parent.parent)]
    root = tmp_path / "out"
    frontend(cfg, root, Stub())
    fe = root / "base/frontend"
    assert "-I../rtl/ofcdc_inc/1" in (fe / "frontend.ys").read_text()
    assert "rtl/ofcdc_inc/1/pkg/bits.vh" in json.loads((fe / "fingerprint.json").read_text())
    _reuse_frontend(cfg, root, tmp_path / "reuse")
    staged = root / "base/rtl/ofcdc_inc/1/pkg/bits.vh"
    assert staged.read_bytes() == nested.read_bytes()
    nested.write_text("`define WIDTH 3\n")
    with pytest.raises(FlowError, match="changed RTL"):
        _reuse_frontend(cfg, root, tmp_path / "reuse")
    nested.write_text("`define WIDTH 2\n")
    staged.write_text("`define WIDTH 4\n")
    with pytest.raises(FlowError, match="changed RTL"):
        _reuse_frontend(cfg, root, tmp_path / "reuse")


@pytest.mark.parametrize("header", ['"missing.svh"', '`USER_HEADER'])
def test_unresolved_include_disables_reuse(tmp_path, header):
    cfg = config(tmp_path)
    cfg.design.files[0].write_text(f"`include {header}\nmodule t; endmodule")
    root = tmp_path / "out"
    frontend(cfg, root, Stub())
    with pytest.raises(FlowError, match="unresolved include"):
        _reuse_frontend(cfg, root, tmp_path / "reuse")


def test_previous_include_root_cannot_shadow_new_header(tmp_path):
    cfg = config(tmp_path)
    cfg.design.files[0].write_text('`include "bit.svh"\nmodule t; endmodule')
    roots = [tmp_path / name for name in ("first", "second")]
    cfg.design.slang_args = ["-I" + str(root) for root in roots]
    for i, root in enumerate(roots):
        root.mkdir()
        (root / "bit.svh").write_text(f"`define VALUE {i}\n")
    out = tmp_path / "out"
    frontend(cfg, out, Stub())
    (roots[0] / "bit.svh").rename(roots[0] / "old.svh")
    with pytest.raises(ValueError, match="stale header"):
        frontend(cfg, out, Stub())
    frontend(cfg, tmp_path / "fresh", Stub())


def test_variant_expectations_do_not_depend_on_yaml_order(tmp_path):
    cfg = parse_config({"design": {"top": "t", "files": ["t.sv"]},
                        "clocks": [{"name": "a", "port": "clk"}],
                        "variants": {"alt": {"expect": {"x": "absent"}},
                                     "base": {"expect": {"x": "proven", "y": "cex"}}}}, tmp_path / "cfg")
    assert cfg.variants[1].expect == {"x": "absent", "y": "cex"}


def test_unknown_requested_check_is_an_error(tmp_path):
    with pytest.raises(FlowError, match="requested checks"):
        run(config(tmp_path), tmp_path / "out", Stub(), only=["typo"])


@pytest.mark.parametrize("states,expected", [
    ([], "unresolved"), (["safe", "structural"], "structural"),
    (["warning"], "unresolved"), (["safe", "safe_assuming"], "safe_assuming"),
    (["no_scheme"], "unsafe"), (["safe"], "safe")])
def test_cell_requires_positive_evidence(states, expected):
    from types import SimpleNamespace
    from open_formal_cdc.flow import _cell_status
    assert _cell_status(SimpleNamespace(verdicts=[SimpleNamespace(verdict=s) for s in states])) == expected


def test_cover_pass_without_required_named_goal(tmp_path):
    from open_formal_cdc.results import job_results
    for mode in ("prove", "cover"):
        root = tmp_path / ("job_ticks_" + mode)
        root.mkdir()
        (root / "status").write_text("PASS 0 1")
    (root / "logfile.txt").write_text("reached cover statement ofcdc_top.chk_x.c_capture at x:2 step 5")
    assert job_results(tmp_path, ["ticks"], ["chk_x.c_capture"])[0].status == "proven"
    assert job_results(tmp_path, ["ticks"], ["chk_x.c_capture", "chk_x.c_data_change"])[0].status == "unknown"
