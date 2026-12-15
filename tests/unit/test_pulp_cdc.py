# SPDX-License-Identifier: Apache-2.0
import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("pulp_cdc", Path(__file__).parents[1] / "external/pulp_cdc.py")
pulp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pulp)


def test_paired_score_rejects_missing_control_unrelated_cex_and_disagreement():
    rows = []
    for top, (template, name) in pulp.TARGETS.items():
        for suffix, status in [("control", "proven"), ("mutant", "cex")]:
            rows.append({"case": top + "_" + suffix,
                         "checks": [{"name": name, "template": template,
                                     "models": {"ticks": status, "clk2ff": status}}]})
    assert all(r["detected"] for r in pulp.score(rows).values())
    rows[0]["checks"] = []
    rows[3]["checks"][0]["models"]["ticks"] = "unknown"
    assert not any(r["detected"] for r in pulp.score(rows).values())
    rows[3]["checks"][0].update(name="other", models={"ticks": "cex", "clk2ff": "cex"})
    assert not pulp.score(rows)["cdc_fifo_gray"]["detected"]


def test_mutation_site_must_be_unique():
    for count in (0, 2):
        with pytest.raises(ValueError):
            pulp.mutate("cdc_2phase", "      data_src_q <= data_i;" * count)
