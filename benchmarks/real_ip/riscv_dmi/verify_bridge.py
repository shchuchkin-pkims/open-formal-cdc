#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Replay the two bridge directions from interface pins and compare saved runs."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from open_formal_cdc.binding_guard import audit_bindings
from open_formal_cdc.config import load_config
from open_formal_cdc.flow import structural
from open_formal_cdc.frontend import frontend_script, source_names, stage_includes
from open_formal_cdc.jobs import build_job
from open_formal_cdc.netlist import Netlist
from open_formal_cdc.results import parse_task
from open_formal_cdc.vcdtab import read_vcd
from run_bridge import CAPTURE, CELL, IP, SKIP, lockstep, prepare


def require(value, label):
    if not value:
        raise ValueError(label)


def read(path):
    return json.loads(path.read_text())


def reconstruct(task, check, model, step):
    """Evaluate ready/valid transfers without consulting the checker state."""
    p = check.params
    tick = model == "ticks"
    clock = "tick_" if tick else "clk_"
    wc, rc = (clock + p[k + "_clock"] for k in ("wr", "rd"))
    clear = "ofcdc_in_jtag_dmi_cdc_clear_i"
    keys = {k: ("ofcdc_in_" if k in ("wr_data", "wr_en", "rd_en") else "ofcdc_out_") + p[k]
            for k in ("wr_data", "wr_en", "wr_ready", "rd_data", "rd_en", "rd_valid")}
    (label, failed), = task.failed
    trace, = task.traces
    require(label == f"ofcdc_top.chk_{check.name}.p_data" and step == failed, trace)
    _, changes = read_vcd(trace, ["smt_step", wc, rc, clear, *keys.values()])
    rows = {}
    for _, row in changes:
        rows.setdefault(int(row["smt_step"], 0), row)
    events = []
    pending = None
    for i in range(4, step + 1):
        row = rows[i if tick else i-1]

        def edge(c):
            return int(rows[i][c], 0) and (tick or not int(row[c], 0))

        def value(k):
            return int(row[keys[k]], 0)

        require(not int(rows[i][clear], 0), (trace, i))
        if edge(rc) and value("rd_valid") and value("rd_en"):
            require(pending is not None, ("underflow", trace, i))
            sent, data = pending
            actual = value("rd_data")
            events.append(dict(write=sent, read=i, sent=hex(data), received=hex(actual)))
            require((data != actual) == (i == step), (trace, i))
            pending = None
        if edge(wc) and value("wr_en") and value("wr_ready"):
            require(pending is None, ("overflow", trace, i))
            pending = (i, value("wr_data"))
    require(len(events) >= 2 and events[-1]["read"] == step and
            events[-1]["received"] == events[-2]["received"], events)
    return events


def check_sources(root, cfg, mutated):
    base = root / "base"
    fingerprint = read(base / "frontend/fingerprint.json")
    for name, digest in fingerprint.items():
        require(hashlib.sha256((base / name).read_bytes()).hexdigest() == digest, name)
    d = stage_includes(cfg.design, reuse=True)
    files = source_names(d)
    original = load_config(IP / "ofcdc.yaml").design
    source = {f.name: f for f in original.files}
    require(set(files) == (set(source) - {"dmi_jtag_tap.sv", "dmi_jtag.sv"}
                           if d.top == "dmi_cdc" else set(source)), files)
    require(set(d.headers) == {"ofcdc_inc/0/common_cells/registers.svh"}, d.headers)
    require(set(fingerprint) == {"frontend/netlist.json", "frontend/frontend.ys",
                                 *("rtl/" + n for n in [*files, *d.headers])}, root)
    for name in files:
        data = source[name].read_bytes()
        if mutated and name == CELL:
            require(data.count(CAPTURE.encode()) == 1, name)
            data = data.replace(CAPTURE.encode(), SKIP.encode())
        require(data == (base / "rtl" / name).read_bytes(), name)
    for name, src in d.headers.items():
        require(src.read_bytes() == (base / "rtl" / name).read_bytes(), name)
    script = frontend_script(d, ["../rtl/" + f for f in files])
    require((base / "frontend/frontend.ys").read_text() == script, root)
    return d, files


def audit(root, *, mutated=False, guided=False, full=False):
    model = read(root / "cdc_model.json")
    record = model["variants"]["base"]
    rows = read(root / "results.json")["results"]
    names = [o["check"] for o in rows]
    require(len(names) == len(set(names)), names)
    report = dict(checks={}, verdicts=Counter(x["verdict"] for x in record["crossings"]))
    if not full:
        provenance = read(root / "provenance.json")
        bindings = list(audit_bindings(model, provenance, root, selected_only=True))
        require(all(not b["errors"] and b.get("next_state") == "match" for b in bindings), root)
        report["checked_bindings"] = len(bindings)
        for side, count in (("req", 3), ("resp", 2)):
            paths = [p for p in record["crossings"] if side + "_data" in p.get("channel_checks", [])]
            require(len(paths) == count and all(p["channel_checks"] == [side+"_data", side+"_hold"]
                                               for p in paths), side)
            if not mutated:
                require(all(p["verdict"] == "safe_assuming" and p["relies_on"] == ["no_clear"]
                            for p in paths), side)
            else:
                require(all(p["verdict"] in ("warning", "unresolved") for p in paths), side)
    with TemporaryDirectory() as directory:
        temp = Path(directory)
        cfg = load_config(IP / "ofcdc.yaml") if full else prepare(temp, mutated)
        if guided:
            lockstep(cfg)
        design, files = check_sources(root, cfg, mutated)
        fe = temp / "base/frontend"
        fe.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / "base/frontend/netlist.json", fe / "netlist.json")
        nl = Netlist.load(fe / "netlist.json", design.top)
        _, _, checks, assumptions = structural(cfg, temp, cfg.variants, names)
        require(set(names) == {c.name for c in checks["base"]}, names)
        for check in checks["base"]:
            row, = (o for o in rows if o["check"] == check.name)
            require(row["assumes"] == ([] if full else ["no_clear"]), check.name)
            job = build_job(cfg, design, nl, check, files, temp / check.name, "../../rtl", assumptions["base"])
            saved = root / "base/jobs" / check.name
            for generated in job.dir.iterdir():
                require(generated.read_bytes() == (saved / generated.name).read_bytes(), generated)
            info = report["checks"][check.name] = {}
            require([m["model"] for m in row["models"]] == job.time_models, row)
            statuses = {m["status"] for m in row["models"]}
            aggregate = next(iter(statuses)) if len(statuses) == 1 else "model_mismatch"
            require(row["status"] == aggregate, row)
            for outcome in row["models"]:
                m, status = outcome["model"], outcome["status"]
                tasks = {t: saved / f"job_{m}_{t}" for t in ("prove", "cover")}
                if guided:
                    tasks["witness"] = saved / f"job_{m}_witness"
                for kind, task in tasks.items():
                    wrapper = f"wrapper_{m}" + ("_cover" if guided and kind != "prove" else "") + ".v"
                    require((task / "src" / wrapper).read_bytes() == (saved / wrapper).read_bytes(), task)
                    for f in [*files, *design.headers]:
                        require((task / "src" / f).read_bytes() == (root / "base/rtl" / f).read_bytes(), f)
                    for f in job.instance.lib_files:
                        require((task / "src" / f).read_bytes() == (saved / f).read_bytes(), f)
                proof, cover = (parse_task(tasks[t]) for t in ("prove", "cover"))
                reached = {n.removeprefix("ofcdc_top."): i for n, i in cover.reached}
                detail = info[m] = dict(status=status, prove=proof.status, cover=cover.status, goals=reached)
                if cover.status == "PASS":
                    require(set(reached) == set(job.instance.covers) and cover.traces
                            and all(Path(v).is_file() for v in cover.traces), detail)
                if status == "proven":
                    require(proof.status == cover.status == "PASS", detail)
                elif status == "cex":
                    require(mutated and check.template == "fifo" and proof.status in ("FAIL", "TIMEOUT"), detail)
                    witness = parse_task(tasks["witness"]) if guided else proof
                    require(witness.status == "FAIL", detail)
                    detail["events"] = reconstruct(witness, check, m, outcome["step"])
                else:
                    require(status == "unknown" and "TIMEOUT" in (proof.status, cover.status), detail)
    return report


def compare_saved(top, path):
    record = read(path)
    run = record["runs"][-1]
    require(record["tool"] == "jasper" and record["case"] == "riscv_dmi/base"
            and record["status"] == run["status"] == "completed" and run["raw"]["returncode"] == 0, path)
    names = [Path(f).name for f in run["sources"]]
    require(len(names) == len(set(names)) == 11 and set(names) ==
            set(source_names(load_config(IP / "ofcdc.yaml").design)), path)
    digest = hashlib.sha256()
    for name in names:
        digest.update((top / "base/rtl" / name).read_bytes())
    require(digest.hexdigest() == record["source_sha256"], path)
    props = run["raw"]["properties"]
    mapping = {}
    for side, fields in (("req", {"addr": "40_34", "op": "33_32", "data": "31_0"}),
                         ("resp", {"data": "33_2", "resp": "1_0"})):
        for field, bits in fields.items():
            label = f"CDC_i_dmi_cdc.i_cdc_{side}.i_dst.data_dst_q.{field}_datapath_stable"
            item, = (p for p in props if p["name"] == label)
            check, = (r for r in read(top / "results.json")["results"]
                      if f"_cdc_{side}_async_data_{bits}__" in r["check"])
            mapping[label] = dict(jasper=item["status"], check=check["check"], ofcdc=check["status"])
    return dict(files=11, source_sha256=digest.hexdigest(), fields=mapping,
                scope="Endpoints only. Header hash and property equivalence not available from Jasper.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("control", type=Path)
    parser.add_argument("mutant", type=Path)
    parser.add_argument("--confirm", type=Path)
    parser.add_argument("--retry", type=Path)
    parser.add_argument("--top", type=Path)
    parser.add_argument("--jasper", type=Path)
    args = parser.parse_args()
    results = dict(control=audit(args.control), mutant=audit(args.mutant, mutated=True))
    for case in ("control", "mutant"):
        run = results[case]
        require(len(run["checks"]) == 9 and run["checked_bindings"] == 5, case)
        for name, models in run["checks"].items():
            expected = "cex" if case == "mutant" and name.endswith("_data") else "proven"
            require(models["ticks"]["status"] == expected, name)
            require(models["clk2ff"]["status"] in ([expected, "unknown"] if case == "mutant" else [expected]), name)
    for case in ("confirm", "retry"):
        if root := getattr(args, case):
            extra = results[case] = audit(root, mutated=True, guided=case == "confirm")
            require(set(extra["checks"]).issubset(results["mutant"]["checks"]), root)
            if case == "confirm":
                require(set(extra["checks"]) == {"req_data", "resp_data"}
                        and all(c["clk2ff"]["status"] == "cex" for c in extra["checks"].values()), root)
            else:
                require(set(extra["checks"]) == {"req_hold", "req_data", "resp_data"}, root)
                for name, models in extra["checks"].items():
                    expected = "proven" if name == "req_hold" else "cex"
                    require(all(m["status"] == expected for m in models.values()), name)
            require(extra["verdicts"]["warning"] == 5, root)
    if args.top:
        results["top"] = audit(args.top, full=True)
        checks = results["top"]["checks"]
        require(len(checks) == 5 and all(c["ticks"]["status"] == "proven" for c in checks.values()), args.top)
    if args.jasper:
        require(args.top, "pass --top alongside --jasper")
        results["saved"] = compare_saved(args.top, args.jasper)
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
