# SPDX-License-Identifier: Apache-2.0
"""P1.9: paired pointer mutations on pinned public FIFO implementations."""
import argparse
import hashlib
import json
import subprocess
import traceback
from pathlib import Path

SPECS = {
    "async_fifo": ("606b27ebf9e3c754205d5b6b044c027cd2e84f14", "async_fifo",
                   {"ASIZE": 2, "DSIZE": 8}, ("wclk", "rclk"), ("wrst_n", "rrst_n"),
                   ("winc wdata", "rinc"),
                   ["rtl/" + n + ".v" for n in ("async_fifo", "fifomem", "sync_r2w",
                                                 "sync_w2r", "wptr_full", "rptr_empty")]),
    "verilog-axis": ("48ff7a7e2ef782cf778d47910cf85835c64b1bce", "axis_async_fifo",
                     {"DEPTH": 4, "DATA_WIDTH": 8, "FRAME_FIFO": 0}, ("s_clk", "m_clk"),
                     ("s_rst", "m_rst"), ("s_axis_tdata s_axis_tkeep s_axis_tvalid s_axis_tlast "
                                          "s_axis_tid s_axis_tdest s_axis_tuser s_pause_req",
                                          "m_axis_tready m_pause_req"), ["rtl/axis_async_fifo.v"]),
    "hdl": ("8af12044e2c385f57209fae243e5514804b29a5e", "util_axis_fifo_address_generator",
            {"ASYNC_CLK": 1, "ADDRESS_WIDTH": 2, "ALMOST_EMPTY_THRESHOLD": 1, "ALMOST_FULL_THRESHOLD": 1},
            ("s_axis_aclk", "m_axis_aclk"), ("s_axis_aresetn", "m_axis_aresetn"),
            ("s_axis_valid", "m_axis_ready"), ["library/util_cdc/sync_gray.v",
            "library/util_axis_fifo/util_axis_fifo_address_generator.v"])
}


def edit(text, old, new, count=1):
    if text.count(old) != count:
        raise ValueError(f"Unexpected mutation site count for {old}: {text.count(old)}")
    return text.replace(old, new)


def mutate(project, direction, sources):
    result = sources.copy()
    if project == "async_fifo":
        name = "wptr_full.v" if direction == "w" else "rptr_empty.v"
        b = direction + "binnext"
        result[name] = edit(result[name], "{" + b + ", " + direction + "graynext}", "{" + b + ", " + b + "}")
    elif project == "verilog-axis":
        name = "axis_async_fifo.v"
        if direction == "w":
            result[name] = edit(result[name], "wr_ptr_gray_reg <= bin2gray(wr_ptr_temp);",
                                "wr_ptr_gray_reg <= wr_ptr_temp;", 8)
        else:
            result[name] = edit(result[name], "rd_ptr_gray_reg <= rd_ptr_temp ^ (rd_ptr_temp >> 1);",
                                "rd_ptr_gray_reg <= rd_ptr_temp;")
    else:
        name = "util_axis_fifo_address_generator.v"
        prefix = result[name].split(") i_" + direction + "addr_sync_gray (")[0]
        pos = prefix.rindex("sync_gray #(")
        result[name] = result[name][:pos] + result[name][pos:].replace("sync_gray #(", "sync_binary #(", 1)
        clone = edit(result["sync_gray.v"], "module sync_gray #(", "module sync_binary #(")
        result["sync_binary.v"] = edit(clone, "cdc_sync_stage0 <= b2g(in_count);",
                                      "cdc_sync_stage0 <= in_count;")
    return result


def prepare(cache, project, direction, dest):
    revision, top, params, clocks, resets, inputs, paths = SPECS[project]
    sources = {Path(p).name: subprocess.check_output(
        ["git", "-C", cache / project, "show", revision + ":" + p]).decode() for p in paths}
    if direction != "control":
        sources = mutate(project, direction, sources)
    dest.mkdir(parents=True)
    for name, source in sources.items():
        (dest / name).write_text(source)
    domains = ("w", "r")
    return {"design": {"top": top, "files": [str(dest / name) for name in sources], "params": params},
            "clocks": [{"name": d, "port": p} for d, p in zip(domains, clocks)],
            "resets": [{"clock": d, "port": p, "active": "high" if project == "verilog-axis" else "low"}
                       for d, p in zip(domains, resets)],
            "inputs": [{"port": name, "clock": d} for d, names in zip(domains, inputs) for name in names.split()],
            "options": {"time_models": ["ticks", "clk2ff"], "timeout": 120, "provenance": True}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cache", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--prepare-only", action="store_true")
    args = parser.parse_args()
    args.out = args.out.resolve()
    args.out.mkdir(parents=True)
    if not args.prepare_only:
        from open_formal_cdc.config import parse_config
        from open_formal_cdc.executor import make_executor
        from open_formal_cdc.flow import run
    failures = 0
    for project in SPECS:
        for direction in ("control", "w", "r"):
            folder = args.out / project / direction
            raw = prepare(args.cache, project, direction, folder / "input")
            config = folder / "config.json"
            config.write_text(json.dumps(raw, indent=2))
            hashes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (folder / "input").iterdir()}
            (folder / "hashes.json").write_text(json.dumps(hashes, sort_keys=True, indent=2))
            if args.prepare_only:
                continue
            try:
                result = run(parse_config(raw, config), folder / "run", make_executor("local"), parallel=4)
                print(project, direction, [(o.check, o.status) for o in result.outcomes], flush=True)
            except Exception:
                failures += 1
                (folder / "error.txt").write_text(traceback.format_exc())
                print(project, direction, "ERROR", flush=True)
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
