# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
"""Automatic asynchronous FWFT FIFO recognition without authored checks or oracles."""

import os
import re
from pathlib import Path

import pytest

from open_formal_cdc.config import parse_config
from open_formal_cdc.executor import make_executor
from open_formal_cdc.flow import run

ROOT = Path(__file__).parents[2]
EXECUTOR = os.environ.get("OFCDC_EXECUTOR")


def auto_raw(source: Path, top: str = "async_fifo", parameter: str = "BUG") -> tuple[dict, dict]:
    names = {"wclk": "wclk", "rclk": "rclk", "wrst_n": "wrst_n", "rrst_n": "rrst_n",
             "winc": "winc", "wdata": "wdata", "rinc": "rinc"}
    if top != "async_fifo":
        names = {"wclk": "clock_a", "rclk": "clock_b", "wrst_n": "clear_a", "rrst_n": "clear_b",
                 "winc": "push", "wdata": "word_in", "rinc": "pop"}
    raw = {
        "design": {"top": top, "files": [str(source)], "params": {parameter: 0}},
        "clocks": [{"name": "w", "port": names["wclk"]}, {"name": "r", "port": names["rclk"]}],
        "resets": [{"port": names["wrst_n"], "active": "low", "clock": "w"},
                   {"port": names["rrst_n"], "active": "low", "clock": "r"}],
        "inputs": [{"port": names["winc"], "clock": "w"},
                   {"port": names["wdata"], "clock": "w"},
                   {"port": names["rinc"], "clock": "r"}],
        "options": {"time_models": ["ticks", "clk2ff"]},
        "variants": {"base": {"params": {parameter: 0}},
                     "binary": {"params": {parameter: 1}},
                     "overflow": {"params": {parameter: 2}},
                     "read_reset": {"resets": {names["rrst_n"]: {"mode": "free"}}}},
    }
    return raw, names


@pytest.mark.skipif(not EXECUTOR, reason="OFCDC_EXECUTOR not set")
def test_async_fifo_without_checks_or_expectations():
    example = ROOT / "examples" / "async_fifo"
    raw, _ = auto_raw(example / "async_fifo.sv")
    cfg = parse_config(raw, example / "auto.yaml")
    assert cfg.checks == [] and all(not v.expect for v in cfg.variants)
    result = run(cfg, ROOT / "build" / "p11_async_fifo_auto", make_executor(EXECUTOR),
                 parallel=4, log=lambda _: None)
    fifo_outcomes = [o for o in result.outcomes if o.template == "fifo"]
    assert {o.check for o in fifo_outcomes} == {"fifo_mem"}
    actual = {o.variant: o.status for o in fifo_outcomes}
    assert actual == {"base": "proven", "binary": "proven", "overflow": "cex", "read_reset": "cex"}
    gray = {(o.variant, o.check): o.status for o in result.outcomes if o.template == "gray"}
    assert len(gray) == 8
    assert gray["base", "gray_wptr"] == gray["base", "gray_rptr"] == "proven"
    assert gray["binary", "gray_wptr"] == gray["binary", "gray_rptr"] == "cex"
    assert gray["read_reset", "gray_rptr"] == "cex"
    for variant in actual:
        assert len(result.structures[variant].fifos) == 1
        fifo_crossing = next(x for x in result.crossings[variant] if x.scheme == "async_fifo")
        assert fifo_crossing.checks == ["fifo_mem"]


@pytest.mark.skipif(not EXECUTOR, reason="OFCDC_EXECUTOR not set")
def test_async_fifo_renamed_rtl_still_proves_and_detects_overflow(tmp_path):
    renames = {
        "async_fifo": "engine", "afifo_sync": "pipe", "BUG": "MODE", "AW": "ADDR_WIDTH",
        "DW": "DATA_WIDTH", "W": "WIDTH", "wclk": "clock_a", "wrst_n": "clear_a",
        "winc": "push", "wdata": "word_in", "wfull": "blocked", "rclk": "clock_b",
        "rrst_n": "clear_b", "rinc": "pop", "rdata": "word_out", "rempty": "vacant",
        "mem": "store", "wbin_nx": "next_a", "rbin_nx": "next_b", "wbin": "counter_a",
        "rbin": "counter_b", "wptr": "code_a", "rptr": "code_b", "wq2_rptr": "remote_b",
        "rq2_wptr": "remote_a", "b2g": "encode", "g2b": "decode", "do_write": "take_a",
        "do_read": "take_b", "wrbin": "peer_a", "u_wsync": "link_a", "u_rsync": "link_b",
        "clk": "clock", "rst_n": "clear", "d": "input_value", "q": "output_value",
        "s1": "middle", "b": "value", "g": "code", "i": "index",
    }
    pattern = re.compile(r"\b(" + "|".join(map(re.escape, sorted(renames, key=len, reverse=True))) + r")\b")
    source_text = (ROOT / "examples" / "async_fifo" / "async_fifo.sv").read_text()
    source = tmp_path / "renamed.sv"
    source.write_text(pattern.sub(lambda m: renames[m.group(0)], source_text))
    raw, names = auto_raw(source, "engine", "MODE")
    raw["variants"] = {"base": {"params": {"MODE": 0}}, "overflow": {"params": {"MODE": 2}}}
    cfg = parse_config(raw, tmp_path / "renamed.yaml")
    result = run(cfg, ROOT / "build" / "p11_async_fifo_renamed", make_executor(EXECUTOR),
                 parallel=2, log=lambda _: None)
    fifo = [o for o in result.outcomes if o.template == "fifo"]
    assert {o.check for o in fifo} == {"fifo_store"}
    assert {o.variant: o.status for o in fifo} == {"base": "proven", "overflow": "cex"}
    base = result.structures["base"].fifos[0]
    assert base.wr_en == names["winc"] and base.rd_en == names["rinc"]
    assert base.memory == "store" and base.wr_binary == "counter_a" and base.rd_gray == "code_b"
