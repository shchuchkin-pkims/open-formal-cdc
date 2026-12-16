#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Replay the reload bindings, formal witnesses and sampled external addresses."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

from open_formal_cdc.binding_guard import audit_bindings
from open_formal_cdc.config import load_config
from open_formal_cdc.obligations import compare
from open_formal_cdc.results import parse_task
from sweep_reload import sweep
from verify import check_inputs, read, require
from verify_receiver import trace
from verify_tx import regenerate


def manual_delta(run, provenance):
    cfg = load_config(Path(__file__).with_name("address.yaml"))
    manual = [dict(name=c.name, template=c.template, params=c.params)
              for c in cfg.checks if c.template == "en_stable"]
    require({c["name"] for c in manual} == {"addr_init", "wrap_write", "wrap_read"}, manual)
    nets = read(run / "base/frontend/netlist.json")["modules"][cfg.design.top]["netnames"]
    alias = "u_slave_sm.addr_reg"
    require(nets["ctrl_addr"]["bits"] == nets[alias]["bits"], alias)
    before = dict(variants=dict(base=dict(selected=dict(checks=manual))))
    delta = compare(before, provenance, {"ctrl_addr": alias})
    require(delta["retained"] == 3 and not delta["removed"] and len(delta["added"]) == 2, delta)
    for extra in delta["added"]:
        require(extra["template"] == "en_stable" and extra["count"] == 1, extra)
        params = extra["params"]
        require(params["data"] == alias and params["enable_compare"] == dict(
            counter="u_axiplug.tx_counter", limit="wrap_length", width=32, offset=1), extra)
    require({c["params"]["enable"] for c in delta["added"]} ==
            {"u_axiplug.incr_addr_r", "u_axiplug.incr_addr_w"}, delta)
    return delta


def evidence(run, result, covers, guided=False):
    name = result["check"]
    root = run / "base/jobs" / name
    tasks = {t: root / f"job_clk2ff_{t}" for t in ("prove", "cover", "witness")}
    p, c, w = map(parse_task, tasks.values())
    prefix = f"ofcdc_top.chk_{name}."
    require(result["status"] == "cex" and not result["assumes"], root)
    require(p.status in ("FAIL", "TIMEOUT", "UNKNOWN") and w.status == "FAIL", root)
    require(c.status == "PASS" and {n for n, _ in c.reached} == {prefix + k for k in covers}, root)
    require(c.traces and all(Path(v).is_file() for v in c.traces), root)
    for kind, task in tasks.items():
        script = (task / "model/design.ys").read_text()
        directed = guided and kind != "prove"
        wrapper = "wrapper_clk2ff_cover.v" if directed else "wrapper_clk2ff.v"
        require(wrapper in script and "cutpoint" not in script and "abstract -" not in script, task)
        require(("ofcdc_step" in (root / wrapper).read_text()) == directed, task)
        for item in (task / "src").iterdir():
            source = root / item.name if (root / item.name).exists() else run / "base/rtl" / item.name
            require(source.read_bytes() == item.read_bytes(), item)
    model, = result["models"]
    require(model["model"] == "clk2ff" and model["status"] == "cex", root)
    require(len(w.failed) == len(w.traces) == 1 and w.failed[0][1] == model["step"], root)
    require("unrestricted task: " + p.status in model["detail"], root)
    return tasks["witness"], dict(check=name, pdr=p.status, step=model["step"],
                                  coverage={n.removeprefix(prefix): i for n, i in c.reached})


def stability(run, result):
    task, info = evidence(run, result, {"c_capture", "c_data_change"})
    name = info["check"]
    prefix = f"chk_{name}."
    reload = "__reload_" in name
    count = 5 if reload else 2 if name.endswith("__load") else 3
    keys = [prefix + k for k in ("act", "valid", "en", "data", "d_last")]
    keys += [f"ofcdc_s{i}" for i in range(count)]
    step, t = trace(task, prefix + "p_stable", keys + ["ofcdc_in_test_mode", "clk_axi"])
    at = t[step]
    require(all(at[prefix + k] for k in ("act", "valid", "en")), task)
    require(at["ofcdc_s1"] and (count == 2 or not at["ofcdc_s2"]), task)
    if reload:
        require(at["ofcdc_s3"] == ((at["ofcdc_s4"] - 1) & 0xffffffff), task)
        info.update(counter=at["ofcdc_s3"], limit=at["ofcdc_s4"])
    prev = max(i - 1 for i in range(5, step+1) if not t[i-1]["clk_axi"] and t[i]["clk_axi"])
    old, new = at[prefix + "d_last"], at[prefix + "data"]
    require(t[prev]["ofcdc_s0"] == old and old != new == at["ofcdc_s0"], task)
    info.update(previous_sample=prev, previous=hex(old), current=hex(new),
                test_mode_values=sorted({r["ofcdc_in_test_mode"] for r in t.values()}))
    return info


def repeated(run):
    regenerate(run, ["aw_repeat"], "repeat.yaml")
    result, = read(run / "results.json")["results"]
    task, info = evidence(run, result, {"c_accept", "c_pair"}, guided=True)
    addr, valid = "ofcdc_out_axi_master_aw_addr", "ofcdc_out_axi_master_aw_valid"
    ready, cs, sdi = "ofcdc_in_axi_master_aw_ready", "ofcdc_in_spi_cs", "ofcdc_in_spi_sdi0"
    base, advance = "u_dut.ctrl_addr", "u_dut.u_axiplug.incr_addr_w"
    end, t = trace(task, "chk_aw_repeat.p_repeat",
                   ["clk_spi", "clk_axi", cs, sdi, addr, ready, valid, base, advance,
                    "ofcdc_in_test_mode", "ofcdc_s0", "ofcdc_s1", "ofcdc_in_axi_master_b_valid"])
    require(not any(r["ofcdc_in_test_mode"] for r in t.values()), task)

    def edges(clk):
        return [i-1 for i in range(5, end+1) if t[i][clk] and not t[i-1][clk]]

    frames, selected = [], False
    for i in edges("clk_spi"):
        if not t[i][cs]:
            if not selected:
                frames.append("")
            frames[-1] += str(t[i][sdi])
        selected = not t[i][cs]
    require(not selected and frames == [f"{0x2001:016b}", f"{2:08b}{0x1000:032b}{1:032b}{2:032b}"], frames)
    axi = edges("clk_axi")
    start, = [i for i in axi if t[i]["ofcdc_s0"]]
    a, b = [i for i in axi if t[i][valid] and t[i][ready]]
    inc, = [i for i in axi if t[i][advance]]
    response, = [i for i in axi if t[i]["ofcdc_in_axi_master_b_valid"]]
    require(start < a < inc < response < b == end - 1, task)
    require(t[start][base] == 0x1000 and t[a][addr] == 0x1000 and t[b][addr] == 0, task)
    require(all(t[i]["ofcdc_s1"] == 1 for i in axi if start <= i <= b), task)
    require(all(t[i][cs] == 1 and t[i][base] == 0 for i in range(a, b+1)), task)
    require(all(t[j][valid] and t[j][addr] == t[i][addr] for i, j in zip(axi, axi[1:])
                if t[i][valid] and not t[i][ready]), task)
    info.update(frames=[hex(int(f, 2)) for f in frames], start=start, aw_samples=[a, b],
                addresses=[hex(t[i][addr]) for i in (a, b)], increment=inc, response=response)
    return info


def saved_jasper(run, path):
    export = read(path)
    record = export["runs"][-1]
    require(export["tool"] == "jasper" and export["case"] == "axi_spi/base"
            and export["status"] == record["status"] == "completed" and record["raw"]["returncode"] == 0, path)
    names = ["rtl/" + Path(p).name for p in record["sources"]]
    require(len(names) == len(set(names)) == 18, path)
    require(set(names) == {n for n in check_inputs(run) if n.startswith("rtl/")}, path)
    digest = hashlib.sha256()
    for name in names:
        digest.update((run / "base" / name).read_bytes())
    require(digest.hexdigest() == export["source_sha256"], path)
    props = record["raw"]["properties"]
    return dict(files=len(names), source_sha256=digest.hexdigest(), properties=len(props),
                named_curr_addr=[p["name"] for p in props if "curr_addr" in p["name"]])


def main(args):
    run = args.run
    require(check_inputs(run) == check_inputs(args.repeat), "different inputs")
    model, provenance = read(run / "cdc_model.json"), read(run / "provenance.json")
    paths = model["variants"]["base"]["crossings"]
    reloads = [p for p in paths if p["scheme"] == "mux_reload"]
    require(len(paths) == 36 and len(reloads) == 3, run)
    require(all(p["to"]["signal"] == "u_axiplug.curr_addr" and p["verdict"] == "warning"
                for p in reloads), run)
    checks = provenance["variants"]["base"]["selected"]["checks"]
    require(len(checks) == 5 and all(c["origin"] == "automatic_option" for c in checks), run)
    bindings = list(audit_bindings(model, provenance, run, selected_only=True))
    require(len(bindings) == 7 and all(not r["errors"] and r["next_state"] == "match" for r in bindings), run)
    require(sorted(Counter(r["check"] for r in bindings).values()) == [1, 1, 1, 2, 2], run)
    names = {c["name"] for c in checks}
    results = read(run / "results.json")["results"]
    require(len(results) == 5 and {r["check"] for r in results} == names, run)
    regenerate(run, sorted(names), "reload.yaml")
    report = dict(schemes=Counter(p["scheme"] for p in paths), bindings=len(bindings),
                  manual=manual_delta(run, provenance), stability=[stability(run, r) for r in results],
                  accepted=repeated(args.repeat), simulations=sweep(run, replay=True))
    if args.jasper:
        report["jasper"] = saved_jasper(run, args.jasper)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("repeat", type=Path)
    parser.add_argument("--jasper", type=Path)
    print(json.dumps(main(parser.parse_args()), indent=2))
