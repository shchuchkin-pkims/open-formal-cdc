# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
from open_formal_cdc.results import TaskResult, combine, overall, parse_task, ModelResult

LOG_FAIL = """SBY 1:00:00 [job_ticks_prove] engine_0: Status returned by engine: FAIL
SBY 1:00:00 [job_ticks_prove] summary: Elapsed clock time [H:MM:SS (secs)]: 0:00:03 (3)
SBY 1:00:00 [job_ticks_prove] summary: counterexample trace: job_ticks_prove/engine_0/trace.vcd
SBY 1:00:00 [job_ticks_prove] summary:   failed assertion ofcdc_top.chk_g.p_gray at ofcdc_gray.v:20.7-20.51 step 6
"""
LOG_COVER = """SBY 1:00:00 [job_ticks_cover] summary:   reached cover statement ofcdc_top.chk_g.c_change at x.v:1 step 4
SBY 1:00:00 [job_ticks_cover] summary:   unreached cover statement ofcdc_top.chk_g.c_other
SBY 1:00:00 [job_ticks_cover] summary: unreached cover statements:
SBY 1:00:00 [job_ticks_cover] summary:   ofcdc_top.chk_g.c_last at x.v:2
SBY 1:00:00 [job_ticks_cover] DONE (FAIL, rc=2)
"""


def write(d, status, log):
    d.mkdir(parents=True)
    (d / "status").write_text(status)
    (d / "logfile.txt").write_text(log)
    return d


def test_indexed_proof_needs_concrete_evidence(tmp_path):
    from open_formal_cdc.results import job_results
    prove = write(tmp_path / "job_clk2ff_prove", "FAIL", LOG_FAIL)
    cover = write(tmp_path / "job_clk2ff_cover", "PASS", "")
    options = dict(proof_cutpoints=["producer"], guided_cover=True)

    def status(**kw):
        item, = job_results(tmp_path, ["clk2ff"], ["chk_g.c_change"], **kw)
        return item

    assert status().status == "cex"
    assert status(**options).status == "unknown"
    assert "requires concrete replay" in status(**options).detail
    (prove / "status").write_text("PASS")
    (prove / "logfile.txt").write_text("")
    assert status(**options).status == "unknown"
    (cover / "logfile.txt").write_text(LOG_COVER.splitlines()[0])
    assert status(**options).status == "proven"
    assert "free wires producer" in status(**options).detail
    (cover / "status").write_text("TIMEOUT")
    assert status(**options).status == "unknown"


def test_parse_fail(tmp_path):
    r = parse_task(write(tmp_path / "job_ticks_prove", "FAIL 0 1\n", LOG_FAIL))
    assert r.status == "FAIL"
    assert r.failed == [("ofcdc_top.chk_g.p_gray", 6)]
    assert r.seconds == 3
    assert r.traces[0].endswith("job_ticks_prove/engine_0/trace.vcd")


def test_smt_basecase_trace_excludes_induction(tmp_path):
    log = ("summary: counterexample trace [induction]: induction.vcd\n" +
           LOG_FAIL.replace("counterexample trace:", "counterexample trace [basecase]:"))
    result = parse_task(write(tmp_path / "job_ticks_prove", "FAIL", log))
    assert result.traces == [str(tmp_path / "job_ticks_prove/engine_0/trace.vcd")]


def test_unconstrained_bmc_pass_is_not_a_proof(tmp_path):
    from open_formal_cdc.results import job_results
    prove = write(tmp_path / "job_ticks_prove", "TIMEOUT", "")
    write(tmp_path / "job_ticks_cover", "PASS", LOG_COVER.splitlines()[0])
    write(tmp_path / "job_ticks_witness", "PASS", "")

    def outcome():
        return job_results(tmp_path, ["ticks"], ["chk_g.c_change"], witness_asserts=["chk_g.p_gray"])[0]

    assert outcome().status == "unknown" and "BMC: PASS" in outcome().detail
    (prove / "status").write_text("PASS")
    assert outcome().status == "proven"


def test_directed_bmc_only_refutes(tmp_path):
    from open_formal_cdc.results import job_results
    prove = write(tmp_path / "job_clk2ff_prove", "TIMEOUT", "")
    write(tmp_path / "job_clk2ff_cover", "PASS", LOG_COVER.splitlines()[0])
    witness = write(tmp_path / "job_clk2ff_witness", "PASS", "")

    def result(name="chk_g.p_gray"):
        return job_results(tmp_path, ["clk2ff"], ["chk_g.c_change"], guided_cover=True,
                           proof_cutpoints=["producer"], witness_asserts=[name])[0]

    assert result().status == "unknown"
    (witness / "status").write_text("FAIL")
    (witness / "logfile.txt").write_text(LOG_FAIL.replace("job_ticks_prove", witness.name))
    assert result().status == "error"
    trace = witness / "engine_0/trace.vcd"
    trace.parent.mkdir()
    trace.write_text("$enddefinitions $end\n")
    assert result("chk_other.p_gray").status == "error"
    status = result()
    assert status.status == "cex" and status.step == 6 and status.trace == str(trace)
    (prove / "status").write_text("PASS")
    assert result().status == "error" and "contradicts" in result().detail


def test_parse_fail_without_step(tmp_path):
    log = LOG_FAIL.replace(" step 6", "")
    r = parse_task(write(tmp_path / "job_ticks_prove", "FAIL 0 1\n", log))
    assert r.status == "FAIL" and r.failed == [("ofcdc_top.chk_g.p_gray", None)]
    result = combine("ticks", r, TaskResult("PASS"))
    assert result.status == "cex" and result.step is None
    assert result.trace.endswith("job_ticks_prove/engine_0/trace.vcd")


def test_parse_cover(tmp_path):
    r = parse_task(write(tmp_path / "c", "FAIL 0 1\n", LOG_COVER))
    assert r.reached == [("ofcdc_top.chk_g.c_change", 4)]
    assert r.unreached == ["ofcdc_top.chk_g.c_last", "ofcdc_top.chk_g.c_other"]


def test_missing(tmp_path):
    assert parse_task(tmp_path / "none").status == "MISSING"


def test_combine():
    ok = TaskResult("PASS")
    assert combine("ticks", ok, ok).status == "proven"
    assert combine("ticks", TaskResult("FAIL", failed=[("p", 5)]), ok).status == "cex"
    assert combine("ticks", TaskResult("FAIL", failed=[("p", 5)]), ok).step == 5
    bounded = combine("ticks", ok, TaskResult("FAIL", unreached=["c"]))
    assert bounded.status == "unknown" and "bounded search" in bounded.detail
    assert combine("ticks", ok, TaskResult("TIMEOUT", unreached=["c"])).status == "unknown"
    assert combine("ticks", TaskResult("UNKNOWN"), ok).status == "unknown"
    assert combine("ticks", TaskResult("ERROR", error="boom"), ok).status == "error"
    no_assertion = combine("ticks", TaskResult("FAIL", error="model error"), ok)
    assert no_assertion.status == "error" and no_assertion.detail == "model error"


def test_overall():
    assert overall([ModelResult("ticks", "proven"), ModelResult("clk2ff", "proven")]) == "proven"
    assert overall([ModelResult("ticks", "proven"), ModelResult("clk2ff", "cex")]) == "model_mismatch"


def test_fail_without_trace(tmp_path):
    log = ("SBY 1:00:00 [j] summary: engine_0 (abc pdr) returned FAIL\n"
           "SBY 1:00:00 [j] summary:   failed assertion ofcdc_top.chk_g.p_gray at x.v:1 step 6\n"
           "SBY 1:00:00 [j] ERROR: engine_0: Could not determine aigsmt status.\n")
    r = parse_task(write(tmp_path / "j", "ERROR 16\n", log))
    assert r.status == "FAIL" and r.failed == [("ofcdc_top.chk_g.p_gray", 6)]
    assert "without trace" in r.error
    result = combine("ticks", r, TaskResult("PASS"))
    assert result.status == "cex" and result.step == 6 and result.trace is None


def test_logic_loop_is_not_counterexample(tmp_path):
    log = ("SBY 1:00:00 [j] summary: engine_0 (abc pdr) returned FAIL\n"
           "SBY 1:00:00 [j] ERROR: Found logic loop in module ofcdc_top!\n")
    r = parse_task(write(tmp_path / "j", "ERROR 16\n", log))
    assert r.status == "ERROR" and r.error == "Found logic loop in module ofcdc_top!"
    result = combine("ticks", r, TaskResult("PASS"))
    assert result.status == "error" and result.step is None and result.trace is None
