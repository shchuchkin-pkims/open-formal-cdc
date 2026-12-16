#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check the receiver D pins against an independent specification using Yosys SAT."""
import argparse
import json
from pathlib import Path
import subprocess


def check(case):
    # Disconnect register outputs to quantify over all current states, including
    # unreachable ones. Only synchronous next data (inactive reset) is considered.
    path = case / "extended/base/frontend/netlist.json"
    data = json.loads(path.read_text())
    m = data["modules"]["channel"]
    ports, nets = m["ports"], m["netnames"]
    for name, cell in list(m["cells"].items()):
        if cell["type"] != "$aldff":
            continue
        del m["cells"][name]
        key = name.removeprefix("$driver$")
        assert nets[key]["bits"] == cell["connections"]["Q"]
        ports[key] = {"direction": "input", "bits": nets[key]["bits"]}
        if key == "received":
            bits = cell["connections"]["D"]
            assert len(bits) == 8
            ports["actual"] = {"direction": "output", "bits": bits}
            nets["actual"] = {"bits": bits, "hide_name": 0, "attributes": {}}
    assert all(k in ports for k in ("actual", "seen", "sync", "word", "received"))
    (case / "cut.json").write_text(json.dumps(data))
    inputs = [f"input [{len(p['bits'])-1}:0] {key}" for key, p in ports.items() if p["direction"] == "input"]
    connections = ", ".join(f".{key}({key})" for key in ports)
    (case / "spec.v").write_text(
        f"module spec({', '.join(inputs)}, output mismatch);\n"
        "  wire [7:0] actual;\n"
        f"  channel dut({connections});\n"
        "  assign mismatch = actual != ((sync != seen) ? word : received);\nendmodule\n")
    script = """
read_slang channel.sv --top channel
proc
flatten
opt_clean
opt_dff
opt_clean
write_json opt.json
design -reset
read_json cut.json
read_verilog spec.v
prep -flatten -top spec
check -assert
sat -prove mismatch 0 -show-inputs
"""
    (case / "identity.ys").write_text(script)
    subprocess.run(["yosys", "-q", "-l", "identity.log", "identity.ys"], cwd=case, check=True, timeout=30)
    log = (case / "identity.log").read_text()
    success = "SAT proof finished - no model found: SUCCESS!" in log
    failure = "SAT proof finished - model found: FAIL!" in log
    if success == failure:
        raise RuntimeError(f"{case}: missing or contradictory SAT evidence")
    opt = json.loads((case / "opt.json").read_text())["modules"]["channel"]
    out = set(opt["netnames"]["received"]["bits"])
    enabled = {b for cell in opt["cells"].values() if "EN" in cell["connections"]
               for b in cell["connections"].get("Q", [])}
    return dict(case=case.name, identity=success, opt_dff_en_bits=len(out & enabled))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    root = parser.parse_args().root.resolve()
    rows = [check(root / r["case"]) for r in json.loads((root / "pairs.json").read_text())]
    (root / "sat.json").write_text(json.dumps(rows, indent=2) + "\n")
    print(rows)
    return int({r["case"] for r in rows if not r["identity"]} != {"split", "swap", "bypass"})


if __name__ == "__main__":
    raise SystemExit(main())
