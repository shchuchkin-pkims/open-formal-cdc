# SPDX-License-Identifier: Apache-2.0
"""Reproduce the loss of a protocol check when the ACK path becomes unused."""
import argparse
import json
from pathlib import Path

import yaml
from mutations import ROOT, BATCHES, parse_config, run, make_executor
from audit import _raw_model_status


def experiment(out):
    src = ROOT / "examples/handshake_mux"
    rows = []
    for stage in ("auto", "keep", "transfer"):
        for case in ("control", "early_req"):
            folder = out / stage / case
            folder.mkdir(parents=True)
            rtl = (src / "handshake_mux.sv").read_text()
            if case == "early_req":
                old, new = BATCHES[case][2]
                if rtl.count(old) != 1:
                    raise ValueError(old)
                rtl = rtl.replace(old, new)
            if stage != "auto":
                decl = "logic req, req_s, ack, ack_s, cap;"
                if rtl.count(decl) != 1:
                    raise ValueError(decl)
                rtl = rtl.replace(decl, "logic req, req_s, ack, cap;\n  (* keep *) logic ack_s;")
            (folder / "handshake_mux.sv").write_text(rtl)
            raw = yaml.safe_load((src / "ofcdc.yaml").read_text())
            raw["variants"] = {"base": {}}
            raw["options"].update(provenance=True, timeout=120)
            if stage == "transfer":
                ref = json.loads((out / "auto/control/run/provenance.json").read_text())
                prop, = [x for x in ref["variants"]["base"]["selected"]["checks"]
                         if x["template"] == "hs_req" and x["origin"] == "automatic"]
                raw["checks"] = [dict(name="ref_protocol", template="hs_req", **prop["params"])]
            cfg = folder / "config.yaml"
            cfg.write_text(yaml.safe_dump(raw))
            result = run(parse_config(raw, cfg), folder / "run", make_executor("local"), parallel=4)
            nets = json.loads((folder / "run/base/frontend/netlist.json").read_text())["modules"]["handshake_mux"]["netnames"]
            checks = {}
            for outcome in result.outcomes:
                checks[outcome.check] = {}
                for model in ("ticks", "clk2ff"):
                    status, complete = _raw_model_status(folder / "run", "base", outcome.check, model)
                    if not complete:
                        raise ValueError((folder, model))
                    checks[outcome.check][model] = status
            row = dict(stage=stage, case=case, ack_present="u_ack_sync.q" in nets, checks=checks)
            print(row, flush=True)
            rows.append(row)
            (out / "summary.json").write_text(json.dumps(rows, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    experiment(parser.parse_args().out.resolve())
