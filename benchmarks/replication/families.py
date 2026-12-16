#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Preselected external channels, two control/mutation pairs per repository."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import urllib.request

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "paired"))
from run_pairs import collect, directed, digest
from open_formal_cdc.config import parse_config


def once(text, old, new):
    if text.count(old) != 1:
        raise ValueError((old, text.count(old)))
    return text.replace(old, new)


def load_spec(cache, family, entry, fetch, supplement=False):
    headers = {}
    units = ["`define SYNTHESIS 1"]
    for name, sha in entry["files"].items():
        path = cache / entry["root"] / Path(name).name
        if fetch and not path.exists():
            url = "https://raw.githubusercontent.com/{repo}/{rev}/".format(**entry) + name
            data = urllib.request.urlopen(url, timeout=30).read()
            if hashlib.sha256(data).hexdigest() != sha:
                raise ValueError(url)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        if digest(path) != sha:
            raise ValueError(path)
        text = path.read_text()
        if supplement:
            if family == "raj" and path.name in ("sender_domain.v", "sync_2ff.v"):
                text += "\nendmodule\n"
            if family in ("long", "four") and path.name != "sync_2ff.v":
                decl, marker = {
                    "long": ("reg ack, ackSync0, ackSync1;", "reg req, reqSync0, reqSync1;"),
                    "four": ("wire [DATA_WIDTH-1:0] data_hold_b = data_hold;", "reg [DATA_WIDTH-1:0]  data_hold;")
                }[family]
                text = once(once(text, decl, ""), marker, marker + "\n    " + decl)
            if family == "sai":
                text = "module handshake_cdc" + text.split("module handshake_cdc")[1].split("endmodule")[0] + "endmodule\n"
        if path.suffix == ".svh":
            headers[path.name] = text
        else:
            units.append(re.sub(r'`include\s+"([^"]+)"', lambda m: headers[m[1]], text))
    if family == "dpretet":
        units.append((HERE / "adapter.sv").read_text())
    return "\n".join(units) + "\n"


def use_mask(name, text):
    # Replace only the next-data expression. Keep the original control FSM.
    dst, src, enable = {
        "moaz": ("o_dst_data", "data_hold", "req_sync != req_sync_prev"),
        "raj": ("data_out", "data_in", "req_sync && !ack"),
        "naik": ("data_B", "data_hold", "state == CAPTURE"),
        "sherpa": ("r_dst_data", "r_src_data_hold", "(r_dst_state == D_IDLE) && w_req_event"),
        "long": ("o_data", "data_sync", "reqSync1"),
        "dpretet": ("tdata_o", "tdata_i", "tvalid_o"),
        "four": ("data_out", "data_hold_b", "(reg_state_b == R_IDLE) && req_b_sync"),
        "sai": ("dst_data", "data_hold", "(dst_state == DST_IDLE) && req_sync2"),
    }[name]
    gate = "{8{" + enable + "}}"
    equation = f"{dst} <= ({gate} & {src}) | (~{gate} & {dst});"
    if name in ("moaz", "raj", "sherpa", "four", "sai"):
        marker = {"moaz": "if (req_sync != req_sync_prev) begin",
                  "four": "case (reg_state_b)", "sai": "case (dst_state)",
                  "raj": "if(req_sync && !ack) begin", "sherpa": "unique case (r_dst_state)"}[name]
        text, n = re.subn(r"\b"+dst+r"\s*<=\s*"+src+";", "", text)
        if n != 1:
            raise ValueError(dst)
        return once(text, marker, equation + "\n            " + marker)
    pattern = {"naik": r"if\s*\(state\s*==\s*CAPTURE\)\s*data_B\s*<=\s*data_hold;",
               "long": r"if\s*\(reqSync1\)\s*begin\s*o_data\s*<=\s*data_sync;\s*end",
               "dpretet": r"if\s*\(tvalid_o\s*==\s*1'b1\)\s*tdata_o\s*<=\s*tdata_i;\s*else\s*tdata_o\s*<=\s*tdata_o;"}[name]
    text, n = re.subn(pattern, equation, text)
    if n != 1:
        raise ValueError(name)
    return text


def config(entry, rtl):
    clocks = [dict(name=key, port=port) for key, port in zip("ab", entry["clocks"])]
    resets = [dict(port=s[1:], active="low" if s[0] == "-" else "high",
                   clock="ab"[i] if len(entry["resets"]) == 2 else None)
              for i, s in enumerate(entry["resets"])]
    inputs = [dict(port=s.split(":")[-1], clock="b" if ":" in s else "a") for s in entry["inputs"]]
    return parse_config(dict(design=dict(top=entry["top"], files=[str(rtl)]),
                             clocks=clocks, resets=resets, inputs=inputs,
                             options=dict(time_models=["ticks", "clk2ff"], timeout=45,
                                          cover_depth=50, provenance=True)), rtl.with_suffix(".yaml"))


def equiv(folder, top):
    pieces = []
    for side in ("original", "mask"):
        pieces += [f"read_slang {side}/dut.sv --top {top}", f"prep -top {top} -flatten",
                   "async2sync", "opt_clean", f"rename {top} {side}", f"design -stash {side}"]
    pieces += ["design -copy-from original original", "design -copy-from mask mask",
               "equiv_make original mask miter", "hierarchy -top miter", "equiv_simple -seq 1",
               "equiv_status -assert"]
    (folder / "check.ys").write_text("\n".join(pieces) + "\n")
    with (folder / "check.log").open("w") as f:
        rc = subprocess.run(["yosys", "-m", "slang", "check.ys"], cwd=folder, stdout=f,
                            stderr=subprocess.STDOUT, timeout=45).returncode
    log = (folder / "check.log").read_text()
    return rc == 0 and "Equivalence successfully proven!" in log


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("cache", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--fetch", action="store_true")
    ap.add_argument("--jasper", action="store_true")
    ap.add_argument("--prepare-only", action="store_true")
    ap.add_argument("--supplement", action="store_true")
    args = ap.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    cases = json.loads((HERE / ("supplement.json" if args.supplement else "families.json")).read_text())
    rows = []
    for name, spec in cases.items():
        original = load_spec(args.cache, name, spec, args.fetch, args.supplement)
        for fault in (False, True):
            folder = out / name / ("mutation" if fault else "control")
            design = once(original, spec["before"], spec["after"]) if fault else original
            for style, text in (("original", design), ("mask", use_mask(name, design))):
                work = folder / style
                work.mkdir(parents=True)
                (work / "dut.sv").write_text(text)
                rows.append(dict(family=name, mutation=fault, style=style,
                                 sha256=digest(work / "dut.sv")))
    (out / "frozen.json").write_text(json.dumps(rows, indent=2) + "\n")
    if args.prepare_only:
        return
    for row in rows:
        name = row["family"]
        folder = out / name / ("mutation" if row["mutation"] else "control")
        work = folder / row["style"]
        rtl = work / "dut.sv"
        cfg = config(cases[name], rtl)
        if row["style"] == "mask":
            row["equiv"] = equiv(folder, cfg.design.top)
        for mode in ("standard", "extended"):
            try:
                row[mode] = collect(cfg, work / mode, mode == "extended")
            except (ValueError, RuntimeError, KeyError, OSError) as e:
                row[mode] = dict(error=type(e).__name__)
                (work / (mode + ".txt")).write_text(str(e))
        if args.jasper:
            try:
                raw = directed.run_jasper({}, cfg, work, rtl, 120)["raw"]
                files = ("summary.rpt", "violations.csv")
                row["jasper"] = dict(rc=raw["returncode"], properties=raw["properties"],
                                     complete=not raw["returncode"] and all(
                                         (work / "jasper" / f).is_file() for f in files),
                                     alerts=sorted(v["Check"] for v in raw["violations"]))
            except subprocess.TimeoutExpired:
                row["jasper"] = dict(complete=False, timeout=True)
        if digest(rtl) != row["sha256"]:
            raise ValueError(work)
        (out / "results.json").write_text(json.dumps(rows, indent=2) + "\n")
        print(name, row["mutation"], row["style"], row.get("equiv"),
              row.get("jasper", {}).get("complete"), row["extended"].get("paths", "error"), flush=True)


if __name__ == "__main__":
    main()
