# SPDX-License-Identifier: Apache-2.0
"""P1.9b post-hoc diagnostic: explicit nested capture conditions, unchanged RTL."""
import argparse
import json
from pathlib import Path

from open_formal_cdc.config import parse_config
from open_formal_cdc.executor import make_executor
from open_formal_cdc.flow import run


def checks():
    return [dict(name="address", template="en_stable", data="s_axil_araddr_reg",
                 enable="s_flag_sync_reg_2", word_select="m_state_reg", word_index=0, clock="m"),
            dict(name="response", template="en_stable", data="m_axil_rdata_reg",
                 enable="m_flag_sync_reg_2", word_select="s_state_reg", word_index=1, clock="s")]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("hold", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    args.out.mkdir(parents=True)
    for case in ("control", "s_axil_araddr_reg", "m_axil_rdata_reg"):
        original = args.hold.resolve() / "axil_cdc_rd" / case
        raw = json.loads((original / "config.json").read_text())
        raw["design"]["files"] = [str(original / "input" / "axil_cdc_rd.v")]
        raw["checks"] = checks()
        raw["options"]["structural"] = False
        dest = args.out.resolve() / case
        dest.mkdir()
        path = dest / "config.json"
        path.write_text(json.dumps(raw, indent=2))
        result = run(parse_config(raw, path), dest / "run", make_executor("local"), parallel=4)
        print(case, [(o.check, o.status) for o in result.outcomes], flush=True)


if __name__ == "__main__":
    main()
