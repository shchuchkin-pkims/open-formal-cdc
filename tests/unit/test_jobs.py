# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
from pathlib import Path

import pytest

from open_formal_cdc.config import parse_config
from open_formal_cdc.jobs import build_job, vid
from open_formal_cdc.netlist import Netlist
from open_formal_cdc.templates import TemplateError

NETLIST = {"modules": {"top": {
    "ports": {
        "clk_a": {"direction": "input", "bits": [2]},
        "clk_b": {"direction": "input", "bits": [3]},
        "rst_n": {"direction": "input", "bits": [4]},
        "go": {"direction": "input", "bits": [5]},
        "async_in": {"direction": "input", "bits": [6]},
        "q": {"direction": "output", "bits": [7, 8]},
    },
    "netnames": {"u.ptr": {"bits": [9, 10, 11, 12]}, "u.en": {"bits": [13]}, "q": {"bits": [7, 8]}},
}}}


def test_fifo_ready_valid_and_width_validation(tmp_path):
    spec = dict(name="fifo", template="fifo", wr_clock="a", rd_clock="b",
                wr_data="q", rd_data="q", wr_en="go", rd_en="u.en",
                wr_ready="async_in", rd_valid="go", depth=7)
    job = make(tmp_path, spec)
    assert ".wr_full(!ofcdc_in_async_in)" in job.instance.verilog
    assert ".rd_empty(!ofcdc_in_go)" in job.instance.verilog
    slot = make(tmp_path, dict(spec, depth=1, single_slot=True))
    assert slot.instance.lib_files == ["ofcdc_slot.v"]
    assert ".DEPTH(" not in slot.instance.verilog
    guided = make(tmp_path, dict(spec, depth=1, single_slot=True), ["clk2ff"],
                  dict(indexed_capture=dict(witness_bmc=True, cover_inputs={"clk_a": "toggle"})))
    assert guided.witness_bmc and guided.guided_cover and not guided.proof_cutpoints
    assert "ofcdc_step" not in (guided.dir / "wrapper_clk2ff.v").read_text()
    assert "ofcdc_step" in (guided.dir / "wrapper_clk2ff_cover.v").read_text()
    with pytest.raises(TemplateError, match="single_slot"):
        make(tmp_path, dict(spec, single_slot=True))
    with pytest.raises(TemplateError, match="single_slot"):
        make(tmp_path, dict(spec, depth=1, single_slot=1))
    for extra in ({"wr_full": "go"}, {"rd_empty": "go"}, {"rd_valid": "q"},
                  {"wr_en": "q"}, {"rd_en": "q"}, {"depth": 0}, {"depth": True},
                  {"depth": 2.5}, {"read_latency": 0.5}):
        with pytest.raises(TemplateError):
            make(tmp_path, {**spec, **extra})


def test_msi_sampling_register_must_match_all_pins():
    from copy import deepcopy

    data = deepcopy(NETLIST)
    top = data["modules"]["top"]
    top["netnames"]["payload"] = {"bits": [20, 21]}
    top["netnames"]["reversed"] = {"bits": [21, 20]}
    ff = {"type": "$aldff", "parameters": {"CLK_POLARITY": "1"},
          "connections": {"Q": [7, 8], "D": [20, 21], "CLK": [2]}}
    top["cells"] = {"ff": ff}
    nl = Netlist(data, "top")
    assert nl.sampling_register("q", "payload", "clk_a") == ("ff", 2)
    for q, d, clock in (("q", "reversed", "clk_a"), ("q", "payload", "clk_b"),
                        ("u.en", "payload", "clk_a"), ("missing", "payload", "clk_a")):
        with pytest.raises(ValueError):
            nl.sampling_register(q, d, clock)
    top["cells"]["ff2"] = ff
    with pytest.raises(ValueError):
        nl.sampling_register("q", "payload", "clk_a")
    del top["cells"]["ff2"]
    ff["parameters"]["CLK_POLARITY"] = "0"
    with pytest.raises(ValueError):
        nl.sampling_register("q", "payload", "clk_a")


def make(tmp_path, check, models=("ticks", "clk2ff"), options=None):
    raw = {
        "design": {"top": "top", "files": ["t.sv"], "params": {"MODE": 1}},
        "clocks": [{"name": "a", "port": "clk_a"}, {"name": "b", "port": "clk_b"}],
        "resets": [{"port": "rst_n", "clock": "a"}],
        "inputs": [{"port": "go", "clock": "a"}],
        "checks": [check],
        "options": {"time_models": list(models), **(options or {})},
    }
    cfg = parse_config(raw, tmp_path / "ofcdc.yaml")
    nl = Netlist(NETLIST, "top")
    return build_job(cfg, cfg.design, nl, cfg.checks[0], ["t.sv"], tmp_path / "job", "../rtl")


INDEXED = dict(name="word", template="en_stable", clock="b", enable="go",
               data="u.ptr[1:0]", word_select="u.en", word_index=0)


def test_repeat_value_job(tmp_path):
    spec = dict(name="field", template="rv_repeat", clock="b", valid="go", ready="async_in",
                start="u.en", data="q", mode_signal="u.ptr", mode_value=1)
    job = make(tmp_path, spec)
    assert " == 4'd1)" in job.instance.verilog
    assert job.instance.asserts == ["chk_field.p_repeat"]
    assert job.instance.covers == ["chk_field.c_accept", "chk_field.c_pair"]
    for changes in (dict(mode_value=-1), dict(mode_value=True), dict(mode_value=16),
                    dict(ready="q"), dict(start="q"), dict(valid="q")):
        with pytest.raises(TemplateError):
            make(tmp_path, {**spec, **changes})
    with pytest.raises(ValueError, match="reload_checks"):
        make(tmp_path, spec, options=dict(reload_checks="false"))


def test_stability_search_and_widened_comparison(tmp_path):
    spec = dict(name="reload", template="en_stable", clock="b", data="async_in", enable="go",
                enable_compare=dict(counter="q", limit="u.ptr", width=5, offset=1))
    job = make(tmp_path, spec, options=dict(stability_bmc_depth=41))
    assert job.witness_bmc and not job.guided_cover
    script = (job.dir / "job.sby").read_text().splitlines()
    for model in ("ticks", "clk2ff"):
        assert f"{model}_witness: mode bmc" in script
        assert f"{model}_witness: depth 41" in script
        assert any(s.startswith(model + "_witness: read_verilog") and s.endswith(f" wrapper_{model}.v")
                   for s in script)
    assert "ticks_witness: formalff -declockgate" in script
    assert "clk2ff_witness: multiclock on" in script
    assert "({3'd0, ofcdc_out_q} == ({1'd0, ofcdc_s0} - 5'd1))" in job.instance.verilog
    for changes in (dict(width=3), dict(width=True), dict(offset=0), dict(offset=32),
                    dict(offset=True), dict(limit=None), dict(unknown="key")):
        with pytest.raises(TemplateError):
            make(tmp_path, dict(spec, enable_compare={**spec["enable_compare"], **changes}))
    for depth in (0, -1, True, 2.5):
        with pytest.raises(ValueError, match="stability_bmc_depth"):
            make(tmp_path, spec, options=dict(stability_bmc_depth=depth))
    with pytest.raises(ValueError, match="stability_bmc_depth"):
        make(tmp_path, dict(spec, cut=["u.ptr"]), options=dict(stability_bmc_depth=8))
    with pytest.raises(ValueError, match="stability_bmc_depth"):
        make(tmp_path, INDEXED, ["clk2ff"], dict(stability_bmc_depth=8,
             indexed_capture=dict(cover_inputs={"go": 0})))


def test_indexed_job_separates_inputs_and_search(tmp_path):
    settings = dict(proof_cutpoints=["u.ptr"],
                    cover_inputs={"clk_a": "toggle", "go": {0: 1, 8: 0}})
    job = make(tmp_path, INDEXED, ["clk2ff"], dict(indexed_capture=settings))
    script = (job.dir / "job.sby").read_text().splitlines()
    assert [s for s in script if "cutpoint" in s] == ["clk2ff_prove: cutpoint w:u.ptr"]
    assert [s for s in script if s.startswith("clk2ff_prove: read_verilog")][0].endswith(" wrapper_clk2ff.v")
    assert [s for s in script if s.startswith("clk2ff_cover: read_verilog")][0].endswith(" wrapper_clk2ff_cover.v")
    assert "ofcdc_step" not in (job.dir / "wrapper_clk2ff.v").read_text()
    guided = (job.dir / "wrapper_clk2ff_cover.v").read_text()
    assert "assume (clk_a == ofcdc_step[0])" in guided
    assert "assume (in_go == (ofcdc_step >= 8 ? 1'b0 : 1'b1))" in guided
    assert job.proof_cutpoints == ["u.ptr"] and job.guided_cover


@pytest.mark.parametrize("settings", [
    dict(proof_cutpoints=["clk_b"]), dict(proof_cutpoints=["*"]), dict(proof_cutpoints="u.ptr"),
    dict(cover_inputs={"q": 1}), dict(cover_inputs={"rst_n": 0}), dict(cover_inputs={"go": {2: 1}}),
    dict(cover_inputs={"go": 2}), dict(cover_inputs={"go": {0: 0, 40: 1}}),
])
def test_indexed_invalid_options(tmp_path, settings):
    with pytest.raises(ValueError):
        make(tmp_path, INDEXED, ["clk2ff"], dict(indexed_capture=settings))


def test_indexed_reject_other_abstractions(tmp_path):
    with pytest.raises(ValueError, match="plain clk2ff"):
        make(tmp_path, dict(INDEXED, cut=["u.ptr"]), ["clk2ff"],
             dict(indexed_capture=dict(cover_inputs={"go": 1})))


def test_concrete_witness_does_not_inherit_cut(tmp_path):
    job = make(tmp_path, INDEXED, ["clk2ff"],
               dict(indexed_capture=dict(proof_cutpoints=["u.ptr"], cover_inputs={"go": 1}, witness_bmc=True)))
    script = (job.dir / "job.sby").read_text().splitlines()
    assert job.witness_bmc
    assert "clk2ff_witness: mode bmc" in script
    assert "clk2ff_witness: read_verilog -formal ofcdc_en_stable.v wrapper_clk2ff_cover.v" in script
    assert [s for s in script if "cutpoint" in s] == ["clk2ff_prove: cutpoint w:u.ptr"]


def test_consume_valid_is_edge_qualified(tmp_path):
    check = dict(name="take", template="consume_valid", clock="b", consume="go", valid="u.en",
                 enable_terms=[dict(signal="async_in", active="low")])
    job = make(tmp_path, check)
    assert job.instance.asserts == ["chk_take.p_available"]
    assert job.instance.covers == ["chk_take.c_transfer"]
    assert ".consume(ofcdc_in_go && !ofcdc_in_async_in)" in job.instance.verilog
    with pytest.raises(TemplateError, match="single bit"):
        make(tmp_path, dict(check, valid="u.ptr"))
    with pytest.raises(TemplateError, match="qualified consume"):
        make(tmp_path, dict(check, enable_terms=[dict(signal="go", active="negative")]))


@pytest.mark.parametrize("signal", ["u.ptr[4]", "u.ptr[0:1]", "u.ptr[5:2]"])
def test_reject_invalid_slices(tmp_path, signal):
    with pytest.raises(ValueError, match="invalid slice"):
        make(tmp_path, {"name": "g", "template": "gray", "signal": signal, "clock": "a"})


def test_gray_job(tmp_path):
    job = make(tmp_path, {"name": "g", "template": "gray", "signal": "u.ptr", "clock": "a"})
    sby = (tmp_path / "job" / "job.sby").read_text()
    assert "read_slang t.sv --top top -G MODE=1" in sby
    assert "rename -output u.ptr ofcdc_s0" in sby
    assert "ticks_prove: formalff -declockgate" in sby
    assert "clk2ff_prove: multiclock on" in sby
    assert "ticks_prove: multiclock on" not in sby
    script = sby.splitlines()
    script = script[script.index("[script]") + 1:script.index("[files]")]
    assert script[-3:] == ["opt_clean", "opt -full", ""]
    assert script.index("opt -full") > script.index("ticks_prove: formalff -declockgate")
    assert script.index("opt -full") > script.index("ticks_cover: formalff -declockgate")
    assert job.exposures == {"u.ptr": "ofcdc_s0"}
    w = (tmp_path / "job" / "wrapper_ticks.v").read_text()
    assert "assume (tick_a | tick_b)" in w
    assert "always @* if (!gclk) ofcdc_en_a = tick_a;" in w
    assert "always @(posedge ofcdc_clk_a) ofcdc_in_go <= in_go;" in w     # synchronous input
    assert "wire ofcdc_in_async_in = in_async_in;" in w                  # asynchronous input
    assert ".rst_n(ofcdc_rstport_rst_n)" in w
    assert "ofcdc_gray #(.W(4)) chk_g (.clk(ofcdc_clk_a), .act(ofcdc_act_a), .v(ofcdc_s0));" in w
    w2 = (tmp_path / "job" / "wrapper_clk2ff.v").read_text()
    assert "$global_clock" in w2 and "gclk" not in w2


def test_port_signal_not_exposed(tmp_path):
    job = make(tmp_path, {"name": "g", "template": "gray", "signal": "q", "clock": "b"}, ["ticks"])
    assert job.exposures == {}
    assert "ofcdc_gray #(.W(2)) chk_g (.clk(ofcdc_clk_b), .act(ofcdc_act_b), .v(ofcdc_out_q));" in \
        (tmp_path / "job" / "wrapper_ticks.v").read_text()


def test_cut_job(tmp_path):
    make(tmp_path, {"name": "g", "template": "gray", "signal": "u.ptr", "clock": "a",
                    "cut": ["u.en"], "cut_mode": "state"})
    sby = (tmp_path / "job" / "job.sby").read_text()
    assert "abstract -state w:u.en" in sby
    with pytest.raises(ValueError, match="cannot be cut"):
        make(tmp_path, {"name": "g", "template": "gray", "signal": "u.ptr", "clock": "a",
                        "cut": ["clk_a"], "cut_mode": "state"})
    with pytest.raises(ValueError, match="cut_mode"):
        make(tmp_path, {"name": "g", "template": "gray", "signal": "u.ptr", "clock": "a",
                        "cut": ["u.en"], "cut_mode": "free"})


def test_rdc_capture_job(tmp_path):
    make(tmp_path, {"name": "r", "template": "rdc_capture", "src_reset": "rst_n",
                    "dst_valid": "go", "dst_clock": "b", "release_cycles": 2})
    w = (tmp_path / "job" / "wrapper_ticks.v").read_text()
    assert "ofcdc_rdc_capture #(.RELEASE_CYCLES(2)) chk_r" in w
    assert ".src_rst_n(ofcdc_rstport_rst_n), .dst_valid(ofcdc_in_go));" in w
    assert ".act(ofcdc_act_b & ofcdc_init_done), .cap(ofcdc_edge_b & ofcdc_init_done)" in w
    make(tmp_path, {"name": "ra", "template": "rdc_capture", "src_reset": "u.en",
                    "reset_active": "high", "dst_reset": "rst_n", "dst_clock": "b"})
    active = (tmp_path / "job" / "wrapper_ticks.v").read_text()
    assert ".act(ofcdc_init_done & ofcdc_rstport_rst_n)" in active
    assert ".src_rst_n(~ofcdc_s0)" in active
    with pytest.raises(TemplateError, match="positive"):
        make(tmp_path, {"name": "r0", "template": "rdc_capture", "src_reset": "rst_n",
                        "dst_valid": "go", "dst_clock": "b", "release_cycles": 0})


def test_reset_sync_job(tmp_path):
    make(tmp_path, {"name": "r", "template": "reset_sync", "signal": "q", "reset": "rst_n", "clock": "a"})
    w = (tmp_path / "job" / "wrapper_ticks.v").read_text()
    assert "ofcdc_reset_sync #(.N(2)) chk_r (.clk(ofcdc_clk_a), .rst_n(ofcdc_rstport_rst_n), .v(ofcdc_out_q));" in w
    with pytest.raises(TemplateError, match="at least two"):
        make(tmp_path, {"name": "r1", "template": "reset_sync", "signal": "u.en", "reset": "rst_n", "clock": "a"})


def test_reset_release_job(tmp_path):
    make(tmp_path, {"name": "r", "template": "reset_release", "signal": "rst_n", "clock": "a"})
    w = (tmp_path / "job" / "wrapper_ticks.v").read_text()
    assert "ofcdc_reset_release #(.ACTIVE_LOW(1)) chk_r" in w
    assert ".act(ofcdc_init_done), .cap(ofcdc_edge_a), .rst(ofcdc_rstport_rst_n));" in w
    make(tmp_path, {"name": "rh", "template": "reset_release", "signal": "u.en", "clock": "b",
                    "reset_active": "high"})
    high = (tmp_path / "job" / "wrapper_ticks.v").read_text()
    assert "ofcdc_reset_release #(.ACTIVE_LOW(0)) chk_rh" in high


def test_clock_mux_job(tmp_path):
    make(tmp_path, {"name": "cm", "template": "clock_mux", "signal": "u.en", "min_steps": 2,
                    "clocks": ["a", "b"]})
    w = (tmp_path / "job" / "wrapper_ticks.v").read_text()
    assert "ofcdc_clock_mux #(.MIN_STEPS(2)) chk_cm" in w
    assert ".act(ofcdc_init_done), .v(ofcdc_s0));" in w
    assert "ofcdc_clock_leg #(.MIN_STEPS(2)) leg_0" in w
    assert "ofcdc_clock_leg #(.MIN_STEPS(2)) leg_1" in w
    with pytest.raises(TemplateError, match="at least 2"):
        make(tmp_path, {"name": "cm1", "template": "clock_mux", "signal": "u.en", "min_steps": 1})


def test_clock_select_assumption_job(tmp_path):
    make(tmp_path, {"name": "cs", "template": "env_clock_select", "select_d": "go", "select": "u.en",
                    "on": "q", "on0": 1, "on1": 2})
    w = (tmp_path / "job" / "wrapper_ticks.v").read_text()
    assert "ofcdc_env_clock_select #(.W(2), .ON0(1), .ON1(2), .ASSERT(0), .INIT(0)) env_cs" in w
    assert ".sel_d(ofcdc_in_go), .sel(ofcdc_s0), .on(ofcdc_out_q));" in w


def test_reset_value_job(tmp_path):
    make(tmp_path, {"name": "rv", "template": "reset_value", "reset": "rst_n", "dst": "u.en", "value": 0})
    w = (tmp_path / "job" / "wrapper_ticks.v").read_text()
    assert "ofcdc_reset_value #(.VALUE(0), .ACTIVE_LOW(1)) chk_rv" in w
    assert ".reset(ofcdc_rstport_rst_n), .dst(ofcdc_s0));" in w


def test_reset_latency_with_msi_reset(tmp_path):
    make(tmp_path, {"name": "rl", "template": "reset_latency", "src_reset": "rst_n", "tail_reset": "u.en",
                    "clock": "a", "max_cycles": 2,
                    "msi_reset": [{"cell": "$driver$u.en", "d": "rst_n", "port": "ARST", "active": "low"}]})
    sby = (tmp_path / "job" / "job.sby").read_text()
    assert "rename $driver$u.en ofcdc_msi_rst_ff0" in sby
    assert "connect -port ofcdc_msi_rst_ff0 ARST ofcdc_mri0" in sby
    w = (tmp_path / "job" / "wrapper_ticks.v").read_text()
    assert "ofcdc_reset_latency #(.MAX_CYCLES(2), .ACTIVE_LOW(1)) chk_rl" in w
    assert "ofcdc_msi_reset #(.ACTIVE_LOW(1)) msi_reset_0" in w
    assert ".rst(ofcdc_mro0), .rst_seen(ofcdc_mri0), .msi_alt(ofcdc_msi_alt0), .msi_skip(ofcdc_msi_skip0));" in w
    assert "c_msi_reset_skip0: cover (ofcdc_msi_skip0);" in w
    assert "wire pick = $anyseq;" in (tmp_path / "job" / "ofcdc_msi_reset.v").read_text()


def test_async_nonew_skew_drives_receiver(tmp_path):
    make(tmp_path, {"name": "an", "template": "async_nonew", "src": "u.ptr[1:0]", "dst": "q",
                    "clock": "b",
                    "skew": [{"cell": "$driver$u.s1", "d": "u.d", "width": 4}]})
    sby = (tmp_path / "job" / "job.sby").read_text()
    assert "rename $driver$u.s1 ofcdc_skew_ff0" in sby
    assert "connect -set ofcdc_sko0 u.d" in sby
    assert "connect -port ofcdc_skew_ff0 D ofcdc_ski0" in sby
    w = (tmp_path / "job" / "wrapper_ticks.v").read_text()
    assert "ofcdc_skew_cap #(.W(4)) skew_0 (.cap(ofcdc_edge_b & ofcdc_act_b)" in w
    assert ".d(ofcdc_sko0), .d_seen(ofcdc_ski0), .alt(ofcdc_skew_alt0));" in w
    assert ".src(ofcdc_s0[1:0]), .dst(ofcdc_out_q));" in w
    assert "c_skew0: cover (ofcdc_skew_alt0);" in w
    with pytest.raises(TemplateError, match="must list receiving stages"):
        make(tmp_path, {"name": "an0", "template": "async_nonew", "src": "u.ptr[1:0]", "dst": "q",
                        "clock": "b"})


def test_m5_propagation_drives_second_stage(tmp_path):
    make(tmp_path, {"name": "m5", "template": "rise_latency", "src": "go", "dst": "u.en",
                    "clock": "b", "max_cycles": 3,
                    "m5": [{"first_cell": "$driver$meta", "first_d": "u.en",
                            "second_cell": "$driver$sync", "second_d": "u.en", "width": 1}]})
    sby = (tmp_path / "job" / "job.sby").read_text()
    assert "rename $driver$meta ofcdc_m5_first_ff0" in sby
    assert "connect -port ofcdc_m5_first_ff0 D ofcdc_m5fi0" in sby
    assert "rename $driver$sync ofcdc_m5_second_ff0" in sby
    assert "connect -port ofcdc_m5_second_ff0 D ofcdc_m5si0" in sby
    w = (tmp_path / "job" / "wrapper_ticks.v").read_text()
    assert "ofcdc_rise_latency #(.MAX_CYCLES(3)) chk_m5" in w
    assert "ofcdc_msi_d #(.W(1), .TICKS(OFCDC_TICKS)) m5_first_0" in w
    assert "ofcdc_msi_propagate #(.W(1), .TICKS(OFCDC_TICKS)) m5_second_0" in w
    assert ".cap(ofcdc_edge_b), .act(ofcdc_act_b), .trigger(ofcdc_m5fi0 ^ ofcdc_m5fo0)" in w
    assert "pending <= (pending | trigger) & ~propagate;" in \
        (tmp_path / "job" / "ofcdc_msi_propagate.v").read_text()
    assert "c_m5_second0: cover (ofcdc_m5_second_alt0);" in w
    with pytest.raises(TemplateError, match="must be positive"):
        make(tmp_path, {"name": "m50", "template": "rise_latency", "src": "go", "dst": "u.en",
                        "clock": "b", "max_cycles": 0})
    with pytest.raises(TemplateError, match="must be positive"):
        make(tmp_path, {"name": "st0", "template": "settled", "data": "u.en", "dst": "u.en",
                        "clock": "b", "stable_edges": 0})


def test_m5_shared_vector_cell(tmp_path):
    make(tmp_path, {"name": "m5s", "template": "settled", "data": "u.en", "dst": "u.en",
                    "clock": "b", "stable_edges": 2,
                    "m5": [{"first_cell": "$driver$same", "first_d": "u.en",
                            "second_cell": "$driver$same", "second_d": "u.en", "width": 1}]})
    sby = (tmp_path / "job" / "job.sby").read_text()
    assert sby.count("rename $driver$same ofcdc_m5_first_ff0") == 1
    assert "ofcdc_m5_second_ff0" not in sby
    assert "add -input ofcdc_m5di0 2" in sby
    assert "connect -port ofcdc_m5_first_ff0 D ofcdc_m5di0" in sby
    w = (tmp_path / "job" / "wrapper_ticks.v").read_text()
    assert "assign ofcdc_m5di0 = {ofcdc_m5si0, ofcdc_m5fi0};" in w
    make(tmp_path, {"name": "m5s3", "template": "settled", "data": "u.en", "dst": "u.en",
                    "clock": "b", "stable_edges": 2,
                    "m5": [{"first_cell": "$driver$same", "first_d": "u.en",
                            "second_cell": "$driver$same", "second_d": "u.en", "width": 1,
                            "cell_width": 3, "remaining_d": "u.ptr"}]})
    sby = (tmp_path / "job" / "job.sby").read_text()
    assert "add -output ofcdc_m5full0 1" in sby and "add -input ofcdc_m5di0 3" in sby
    w = (tmp_path / "job" / "wrapper_ticks.v").read_text()
    assert "assign ofcdc_m5di0 = {ofcdc_m5full0, ofcdc_m5si0, ofcdc_m5fi0};" in w


def test_m5_engine_overrides(tmp_path):
    options = {"m5_prove_engine": "aiger rIC3", "m5_cover_engine": "smtbmc boolector",
               "m5_cover_depth": 123}
    make(tmp_path, {"name": "m5e", "template": "settled", "data": "u.en", "dst": "u.en",
                    "clock": "b", "stable_edges": 2,
                    "m5": [{"first_cell": "$driver$meta", "first_d": "u.en",
                            "second_cell": "$driver$q", "second_d": "u.en", "width": 1}]}, options=options)
    sby = (tmp_path / "job" / "job.sby").read_text()
    assert "ticks_cover: depth 123" in sby and "clk2ff_cover: depth 123" in sby
    assert "ticks_prove: aiger rIC3" in sby and "clk2ff_prove: aiger rIC3" in sby
    assert "ticks_cover: smtbmc boolector" in sby and "clk2ff_cover: smtbmc boolector" in sby
    options["m5_cover_depth"] = 0
    with pytest.raises(ValueError, match="m5_cover_depth"):
        make(tmp_path, {"name": "m5e0", "template": "settled", "data": "u.en", "dst": "u.en",
                        "clock": "b", "stable_edges": 2,
                        "m5": [{"first_cell": "$driver$meta", "first_d": "u.en",
                                "second_cell": "$driver$q", "second_d": "u.en", "width": 1}]}, options=options)


def test_nonew_vector_signals(tmp_path):
    make(tmp_path, {"name": "cn", "template": "nonew", "src": ["u.en", "go"],
                    "dst": ["u.en", "go"], "clocks": ["a", "b"]})
    w = (tmp_path / "job" / "wrapper_ticks.v").read_text()
    assert "ofcdc_nonew #(.W(2)) chk_cn" in w
    assert ".src({ofcdc_s0, ofcdc_in_go}), .dst({ofcdc_s0, ofcdc_in_go}));" in w
    assert ".act(ofcdc_init_done & ofcdc_act_a & ofcdc_act_b)" in w
    with pytest.raises(TemplateError, match="must not be empty"):
        make(tmp_path, {"name": "cn0", "template": "nonew", "src": [], "dst": ["go"],
                        "clocks": ["b"]})


def test_settled_grouped_checks(tmp_path):
    make(tmp_path, {"name": "sg", "template": "settled", "data": ["u.en", "go"],
                    "dst": ["u.en", "go"], "clock": "b", "stable_edges": 2,
                    "m5": [{"first_cell": "$driver$meta", "first_d": "u.en",
                            "second_cell": "$driver$q0", "second_d": "u.en", "width": 1},
                           {"first_cell": "$driver$meta", "first_d": "u.en",
                            "second_cell": "$driver$q1", "second_d": "u.en", "width": 1}]})
    sby = (tmp_path / "job" / "job.sby").read_text()
    assert sby.count("rename $driver$meta ofcdc_m5_first_ff0") == 1
    assert "ofcdc_m5fo1" not in sby and "m5_first_1" not in sby
    w = (tmp_path / "job" / "wrapper_ticks.v").read_text()
    assert "m5_second_0" in w and "m5_second_1" in w
    assert "ofcdc_settled #(.W(1), .STABLE_EDGES(2)) chk_sg_0" in w
    assert "ofcdc_settled #(.W(1), .STABLE_EDGES(2)) chk_sg_1" in w
    with pytest.raises(TemplateError, match="equal nonzero length"):
        make(tmp_path, {"name": "sg0", "template": "settled", "data": ["u.en", "go"],
                        "dst": ["u.en"], "clock": "b", "stable_edges": 2})


def test_en_stable_width_check(tmp_path):
    with pytest.raises(TemplateError, match="1 bit"):
        make(tmp_path, {"name": "e", "template": "en_stable", "data": "u.en", "enable": "u.ptr",
                        "clock": "b"})


def test_unknown_net(tmp_path):
    with pytest.raises(KeyError, match="not found"):
        make(tmp_path, {"name": "g", "template": "gray", "signal": "u.nope", "clock": "a"})


def test_vid():
    assert vid("abc") == "abc"
    assert vid("u.x") == "\\u.x "


def test_assumptions_and_twin(tmp_path):
    from open_formal_cdc.config import Assumption
    from open_formal_cdc.jobs import is_environment, twin_check
    nl = Netlist(NETLIST, "top")
    env = Assumption("e", "constant", {"signal": "go", "value": 0})
    des = Assumption("s", "static", {"signal": "u.ptr"})
    assert is_environment(env, nl) and not is_environment(des, nl)
    job = make(tmp_path, {"name": "g", "template": "gray", "signal": "u.ptr", "clock": "a"})
    cfg_job_dir = tmp_path / "job2"
    raw_cfg = parse_config({"design": {"top": "top", "files": ["t.sv"]},
                            "clocks": [{"name": "a", "port": "clk_a"}, {"name": "b", "port": "clk_b"}],
                            "resets": [{"port": "rst_n", "clock": "a"}]}, tmp_path / "c.yaml")
    twin = build_job(raw_cfg, raw_cfg.design, nl, twin_check(des), ["t.sv"], cfg_job_dir, "../rtl",
                     [env], twin_of="s")
    w = (cfg_job_dir / "wrapper_ticks.v").read_text()
    assert "ofcdc_env_static #(.W(4), .ASSERT(1)) env_s (.act(ofcdc_init_done), .v(ofcdc_s0));" in w
    assert "ofcdc_env_constant #(.W(1), .ASSERT(0), .VALUE(1'd0)) env_e (.act(ofcdc_init_done), .v(ofcdc_in_go));" in w
    assert twin.assumes == ["e"] and twin.twin_of == "s"
    assert twin.instance.asserts == ["env_s.g_assert.p_env"]
    assert job.assumes == []


def test_quasi_static_match_and_verify(tmp_path):
    from open_formal_cdc.config import Assumption
    from open_formal_cdc.jobs import is_environment
    nl = Netlist(NETLIST, "top")
    a = Assumption("q", "quasi_static", {"signals_match": "u.*", "exclude": ["u.en"], "allow": "go",
                                         "allow_value": 0, "verify": False})
    assert is_environment(a, nl)
    raw = parse_config({"design": {"top": "top", "files": ["t.sv"]},
                        "clocks": [{"name": "a", "port": "clk_a"}, {"name": "b", "port": "clk_b"}],
                        "checks": [{"name": "g", "template": "gray", "signal": "q", "clock": "b"}]},
                       tmp_path / "c.yaml")
    build_job(raw, raw.design, nl, raw.checks[0], ["t.sv"], tmp_path / "j", "../rtl", [a])
    w = (tmp_path / "j" / "wrapper_ticks.v").read_text()
    assert "ofcdc_env_quasi_static #(.W(4), .ASSERT(0), .ALLOW_VAL(0)) env_q" in w
    assert ".allow(ofcdc_in_go), .v(ofcdc_s0)" in w


def test_nohazard_job_keeps_cone_script_with_assumption(tmp_path):
    from open_formal_cdc.config import Assumption
    module = NETLIST["modules"]["top"]
    data = {"modules": {"top": {"ports": module["ports"],
                                "netnames": {**module["netnames"], "u_and.d": {"bits": [14]}}}}}
    raw = parse_config({"design": {"top": "top", "files": ["t.sv"]},
                        "clocks": [{"name": "a", "port": "clk_a"}, {"name": "b", "port": "clk_b"}],
                        "inputs": [{"port": "go", "clock": "a"}],
                        "checks": [{"name": "h", "template": "nohazard", "d": "u_and.d",
                                    "inputs": ["u.ptr"], "clock": "b"}]}, tmp_path / "c.yaml")
    env = Assumption("e", "constant", {"signal": "go", "value": 1})
    job = build_job(raw, raw.design, Netlist(data, "top"), raw.checks[0], ["t.sv"],
                    tmp_path / "j", "../rtl", [env])
    sby = (tmp_path / "j" / "job.sby").read_text()
    assert "copy top ofcdc_hazard_dut_h" in sby
    assert "submod -name ofcdc_cone_h @ofcdc_cone_h" in sby
    assert sby.index("memory_collect") < sby.index("submod -name")
    assert "rename -output u_and.d ofcdc_s0" in sby
    assert "connect -port ofcdc_cone_h ofcdc_s1 hz_h_in0" in sby
    assert "select -assert-none %" in sby
    w = (tmp_path / "j" / "wrapper_ticks.v").read_text()
    assert "ofcdc_hazard_dut_h u_ofcdc_hazard_dut_h" in w
    assert ".ofcdc_s0(hz_h_f)" in w and ".hz_h_in0(hz_h_in0)" in w
    assert "c_skew: cover (f != d);" in (tmp_path / "j" / "ofcdc_nohazard.v").read_text()
    assert job.instance.covers == ["chk_h.c_change", "chk_h.c_skew"]


def test_protocol_assumption_job(tmp_path):
    from open_formal_cdc.infer import Candidate, Literal
    candidate = Candidate("and_next", (Literal("q[0]", False), Literal("go", False)),
                          Literal("go", False))
    params = {**candidate.params("a"), "mode": "assert"}
    job = make(tmp_path, {"name": "p", "template": "env_protocol", **params})
    w = (tmp_path / "job" / "wrapper_ticks.v").read_text()
    assert "ofcdc_env_protocol #(.T(4), .ASSERT(1)) env_p" in w
    assert ".a1(!ofcdc_out_q[0]), .a2(!ofcdc_in_go), .a3(!ofcdc_in_go)" in w
    assert job.instance.asserts == ["env_p.g_assert.p_env"]
    assert job.instance.covers == ["env_p.g_assert.c_env_act"]


def test_trace_block_job(tmp_path):
    make(tmp_path, {"name": "b", "template": "env_trace_block", "mode": "assume",
                    "steps": [{"go": 0, "async_in": 1}, {"go": 1, "async_in": 1}]})
    w = (tmp_path / "job" / "wrapper_ticks.v").read_text()
    assert "wire block_b_0 = ofcdc_in_async_in && !ofcdc_in_go;" in w
    assert "block_b_matched_0 <= !block_b_started && block_b_0;" in w
    assert "block_b_matched_1 <= block_b_matched_0 && block_b_1;" in w
    assert "assume (!(block_b_matched_0 && block_b_1));" in w
    make(tmp_path, {"name": "single", "template": "env_trace_block", "mode": "assume",
                    "steps": [{"go": 1}]})
    w = (tmp_path / "job" / "wrapper_ticks.v").read_text()
    assert "assume (!(block_single_matched_0 && block_single_0));" in w
    make(tmp_path, {"name": "with_empty", "template": "env_trace_block", "mode": "assume",
                    "steps": [{}, {"go": 1}]})
    w = (tmp_path / "job" / "wrapper_ticks.v").read_text()
    assert "wire block_with_empty_0 = 1'b1;" in w


def test_vacuity_and_horizon_jobs(tmp_path):
    job = make(tmp_path, {"name": "g", "template": "gray", "signal": "go", "clock": "a",
                          "vacuity": [{"signal": "go", "clock": "a"}]})
    w = (tmp_path / "job" / "wrapper_ticks.v").read_text()
    assert "c_vacuity0: cover (ofcdc_in_go != ofcdc_vacuity_prev0);" in w
    assert "c_vacuity0" in job.instance.covers
    make(tmp_path, {"name": "h", "template": "horizon", "depth": 8})
    w = (tmp_path / "job" / "wrapper_ticks.v").read_text()
    assert "c_horizon: cover (horizon_h == 7);" in w


def test_trace_block_repeat_job(tmp_path):
    make(tmp_path, {"name": "r", "template": "env_trace_block", "mode": "assume",
                    "steps": [{"go": 0}, {"go": 0}, {"go": 1}],
                    "repeat": [True, True, False]})
    w = (tmp_path / "job" / "wrapper_ticks.v").read_text()
    assert "block_r_matched_0 <= (!block_r_started || block_r_matched_0) && block_r_0;" in w
    assert "block_r_matched_1 <= (block_r_matched_1 || block_r_matched_0) && block_r_1;" in w
    assert "block_r_matched_2 <= block_r_matched_1 && block_r_2;" in w


def test_req_fall_job(tmp_path):
    job = make(tmp_path, {"name": "f", "template": "req_fall", "req": "q[0]",
                          "ack": "async_in", "clock": "a"})
    w = (tmp_path / "job" / "wrapper_ticks.v").read_text()
    assert "ofcdc_req_fall chk_f (.clk(ofcdc_clk_a), .act(ofcdc_act_a), " in w
    assert ".req(ofcdc_out_q[0]), .ack_s(ofcdc_in_async_in));" in w
    assert job.instance.asserts == ["chk_f.p_fall"]
    assert job.instance.covers == ["chk_f.c_ack", "chk_f.c_req"]
