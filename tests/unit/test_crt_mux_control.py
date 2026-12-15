# SPDX-License-Identifier: Apache-2.0
import sys
from collections import Counter
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[2] / "benchmarks/paper"))
from crt_mux_control import mux_candidates, score  # noqa: E402


def test_mux_filter_needs_unambiguous_identity_and_line():
    path = dict(scheme="mux_enable", logic="direct", src_line=17, name="x")
    assert mux_candidates({"structure_crossings": [path, dict(path, logic="latch"),
                                                  dict(path, scheme="ndff")]}) == [path]
    for bad in ([path, path], [dict(path, src_line=None)]):
        with pytest.raises(ValueError):
            mux_candidates({"structure_crossings": bad})


def test_mux_score_respects_multiplicity_and_line():
    assert score(Counter([17, 17, 33]), Counter([17, 18, 33])) == dict(tp=2, fp=1, fn=1)
