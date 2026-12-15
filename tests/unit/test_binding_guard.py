# SPDX-License-Identifier: Apache-2.0
import pytest

from open_formal_cdc.binding_guard import binding_errors


@pytest.mark.parametrize("key,value", [("clock", "s"), ("data", "b"), ("enable", "x"),
                                       ("enable_active", "low"), ("enable_terms", [])])
def test_direct_binding(key, value):
    guard = dict(enable="e", enable_active="high", enable_terms=[dict(signal="x", active="low")])
    path = {"name": "a->b", "from": {"signal": "a"}, "to": {"clock": "d"}, "structure": guard}
    check = dict(template="en_stable", crossings=["a->b"], params=dict(guard, data="a", clock="d"))
    assert binding_errors(path, check) == []
    check["params"][key] = value
    assert binding_errors(path, check) == [key]


def test_transition_counterexample_and_limits():
    from open_formal_cdc.next_state import Unsupported, verify_capture

    module = {
        "ports": {"data": dict(direction="input", bits=[2]), "en": dict(direction="input", bits=[3])},
        "netnames": {n: dict(bits=[i]) for i, n in enumerate(["a", "en", "q"], 2)},
        "cells": {
            "ff": dict(type="$dff", connections={"Q": [4], "D": [5]}),
            "m": dict(type="$mux", connections={"A": [4], "B": [2], "S": [3], "Y": [5]}),
        },
    }
    path = {"to": {"signal": "q"}, "structure": {"bits": [[0, 0]]}}
    params = dict(data="a", enable="en")
    assert verify_capture(module, [], path, params) is None
    witness = verify_capture(module, [], path, dict(params, enable_active="low"))
    assert witness["actual"] != witness["expected"]
    with pytest.raises(Unsupported):
        verify_capture(module, [], path, params, budget=1)
    module["cells"]["m"]["connections"]["B"] = ["x"]
    with pytest.raises(Unsupported):
        verify_capture(module, [], path, params)
