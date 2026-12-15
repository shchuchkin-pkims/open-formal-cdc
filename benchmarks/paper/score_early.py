# SPDX-License-Identifier: Apache-2.0
"""Recompute P1.13 from archived Yosys and SBY output."""
import argparse
import json
from pathlib import Path

from audit import _raw_model_status


def score(root):
    rows = []
    for stage in ("auto", "keep", "transfer"):
        for case in ("control", "early_req"):
            folder = root / stage / case / "run"
            selected = json.loads((folder / "provenance.json").read_text())["variants"]["base"]["selected"]
            nets = json.loads((folder / "base/frontend/netlist.json").read_text())["modules"]["handshake_mux"]["netnames"]
            if stage == "auto" and case == "control":
                reference, = [p["params"] for p in selected["checks"]
                              if p["template"] == "hs_req" and p["origin"] == "automatic"]
            if stage == "transfer":
                transferred, = [p["params"] for p in selected["checks"] if p["name"] == "ref_protocol"]
                if transferred != reference:
                    raise ValueError("transfer mismatch")
            checks = {}
            for prop in selected["checks"]:
                name = prop["name"]
                checks[name] = {}
                for model in ("ticks", "clk2ff"):
                    status, complete = _raw_model_status(folder, "base", name, model)
                    task = folder / "base/jobs" / name / f"job_{model}_prove"
                    if not complete or (status == "cex" and not list(task.glob("engine_*/trace.vcd"))):
                        raise ValueError(task)
                    checks[name][model] = status
            rows.append(dict(stage=stage, case=case, ack_present="u_ack_sync.q" in nets, checks=checks))
    if rows != json.loads((root / "summary.json").read_text()):
        raise ValueError("summary mismatch")
    print(f"{len(rows)} runs, {sum(len(r['checks']) for r in rows)} checks verified")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    score(parser.parse_args().root)
