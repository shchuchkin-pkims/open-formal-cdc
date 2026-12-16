#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Align saved AXI SPI results by endpoint. No claim of property equivalence."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

from verify import check_inputs, read, require


def align(jasper, tx, rings, rx=None):
    record = read(jasper)
    require(record["tool"] == "jasper" and record["case"] == "axi_spi/base"
            and record["status"] == "completed", jasper)
    run = record["runs"][-1]
    require(run["status"] == "completed" and run["raw"]["returncode"] == 0, jasper)
    names = [Path(path).name for path in run["sources"]]
    require(len(names) == len(set(names)) > 0, "ambiguous Jasper input names")
    props = {p["name"]: p["status"] for p in run["raw"]["properties"]}
    require(len(props) == len(run["raw"]["properties"]), "ambiguous Jasper property names")

    def load(directory):
        fingerprint = check_inputs(directory)
        paths = [f"rtl/{name}" for name in names]
        require({n for n in fingerprint if n.startswith("rtl/")} == set(paths), directory)
        # large/run.py hashes all files in compilation order, without separators.
        digest = hashlib.sha256()
        for path in paths:
            digest.update((directory / "base" / path).read_bytes())
        require(digest.hexdigest() == record["source_sha256"], f"RTL mismatch in {directory}")
        rows = read(directory / "results.json")["results"]
        status = {row["check"]: row["status"] for row in rows}
        require(len(status) == len(rows), directory)
        return status

    groups = []
    for side, endpoint, directory in (("tx", "u_slave_sm.tx_data", tx),
                                      ("rx", "u_axiplug.curr_data_rx", rx)):
        if directory is None:
            continue
        data = load(directory)
        keys = [f"en_u_dcfifo_{side}_u_din_buffer_data_{lo+31}_{lo}__{endpoint.replace('.', '_')}"
                for lo in range(0, 256, 32)]
        prop = f"CDC_{endpoint}_datapath_stable"
        groups.append(dict(jasper_property=prop, jasper_status=props[prop],
                           ofcdc_check="indexed en_stable", outcomes=Counter(data[k] for k in keys)))
        if side == "tx":
            groups.append(dict(jasper_property=None, jasper_status=None,
                               ofcdc_check="tx_pop", outcomes={data["tx_pop"]: 1}))
    codes = load(rings)
    for side in ("rx", "tx"):
        prop = f"CDC_u_dcfifo_{side}.u_dout.empty_synch.d_out_bus_gray_coded"
        check = f"ring_u_dcfifo_{side}_u_din_write_tr_state"
        groups.append(dict(jasper_property=prop, jasper_status=props[prop],
                           ofcdc_check=check, outcomes={codes[check]: 1}))
    return dict(source_sha256=record["source_sha256"], files=len(names),
                scope="Related paths only. Different properties and constraints. No scoring.",
                groups=groups)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("jasper", type=Path)
    parser.add_argument("tx", type=Path)
    parser.add_argument("rings", type=Path)
    parser.add_argument("--rx", type=Path)
    args = parser.parse_args()
    print(json.dumps(align(args.jasper, args.tx, args.rings, args.rx), indent=2))
