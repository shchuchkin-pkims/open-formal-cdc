# SPDX-License-Identifier: Apache-2.0
"""P1.12. PULP four-phase channel with default decoupling."""
import hashlib
import json
import subprocess
import sys
from pathlib import Path

from open_formal_cdc.config import parse_config
from open_formal_cdc.executor import make_executor
from open_formal_cdc.flow import run

REV = "c27bce39ebb2e6bae52f60960814a2afca7bd4cb"


def prepare(cache, dest, mutant):
    dest.mkdir(parents=True)
    files, hashes = [], {}
    for name in ("sync", "spill_register_flushable", "spill_register", "cdc_4phase"):
        path = dest / (name + ".sv")
        source = subprocess.check_output(["git", "-C", cache, "show", REV + ":src/" + path.name], text=True)
        if mutant and name == "cdc_4phase":
            old = "data_src_q <= data_src_d;"
            if source.count(old) != 1:
                raise ValueError(old)
            source = source.replace(old, "data_src_q <= data_i;")
        path.write_text(source)
        files.append(str(path.resolve()))
        hashes[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
    (dest.parent / "hashes.json").write_text(json.dumps(hashes, indent=2))
    return {"design": {"top": "cdc_4phase", "files": files, "slang_args": ["-DCOMMON_CELLS_ASSERTS_OFF"]},
            "clocks": [{"name": d, "port": d + "_clk_i"} for d in ("src", "dst")],
            "resets": [{"port": d + "_rst_ni", "active": "low", "clock": d} for d in ("src", "dst")],
            "inputs": [{"port": n, "clock": n[:3]} for n in ("src_data_i", "src_valid_i", "dst_ready_i")],
            "options": {"provenance": True, "time_models": ["ticks", "clk2ff"], "timeout": 120}}


if __name__ == "__main__":
    for variant in ("control", "mutant"):
        dest = Path(sys.argv[2]).resolve() / variant
        raw = prepare(sys.argv[1], dest / "input", variant == "mutant")
        config = dest / "config.json"
        config.write_text(json.dumps(raw, indent=2))
        result = run(parse_config(raw, config), dest / "run", make_executor("local"), parallel=4)
        print(variant, [(o.check, o.status) for o in result.outcomes])
