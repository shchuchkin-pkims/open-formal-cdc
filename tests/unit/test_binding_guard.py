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


@pytest.mark.parametrize("op,constant", [("$logic_and", "1"), ("$logic_or", "0")])
def test_logical_vector_operand_in_capture(op, constant):
    from open_formal_cdc.next_state import verify_capture

    module = {
        "ports": {"inputs": dict(direction="input", bits=[2, 3, 7])},
        "netnames": {"a": dict(bits=[2]), "q": dict(bits=[4]), "en": dict(bits=[6])},
        "cells": {
            "ff": dict(type="$dff", connections={"Q": [4], "D": [5]}),
            "m": dict(type="$mux", connections={"A": [4], "B": [2], "S": [8], "Y": [5]}),
            "g": dict(type=op, connections={"A": [3, 7], "B": [constant, "0"], "Y": [8]}),
            "e": dict(type="$or", connections={"A": [3], "B": [7], "Y": [6]}),
        },
    }
    path = {"to": {"signal": "q"}, "structure": {"bits": [[0, 0]]}}
    params = dict(data="a", enable="en")
    assert verify_capture(module, [], path, params) is None
    module["cells"]["g"]["connections"]["A"] = [3, "0"]
    assert verify_capture(module, [], path, params)["inputs"][7] == 1


def test_audit_indexed_capture(tmp_path):
    import json
    from open_formal_cdc.binding_guard import audit_bindings

    nets = {k: {"bits": v} for k, v in dict(bank=list(range(10, 18)), addr=[2, 3],
                                            en=[4], q=[5, 6]).items()}
    cells = {
        "src": dict(type="$dff", connections=dict(Q=nets["bank"]["bits"], D=["0"] * 8)),
        "dst": dict(type="$dff", connections=dict(Q=[5, 6], D=[7, 8])),
        "read": dict(type="$bmux", connections=dict(Y=[20, 21], A=list(range(10, 18)), S=[2, 3])),
        "hold": dict(type="$mux", connections=dict(Y=[7, 8], A=[20, 21], B=[5, 6], S=[4])),
    }
    params = dict(data="bank[5:4]", enable="en", enable_active="low", clock="d", word_select="addr", word_index=2)
    structure = dict(params, bits=[[0, 0], [1, 1]])
    path = {"from": {"signal": params["data"]}, "to": {"signal": "q", "clock": "d"},
            "scheme": "mux_enable", "name": "p", "checks": ["c"], "structure": structure}
    check = dict(params=params, origin="automatic", template="en_stable", name="c", crossings=["p"])
    model = {"variants": {"base": dict(design={"top": "t"}, resets=[], crossings=[path])}}
    provenance = {"variants": {"base": dict(selected={"checks": [check]})}}
    fe = tmp_path / "base/frontend"
    fe.mkdir(parents=True)

    def audit():
        mod = dict(ports={}, netnames=nets, cells=cells)
        (fe / "netlist.json").write_text(json.dumps({"modules": {"t": mod}}))
        row, = audit_bindings(model, provenance, tmp_path)
        return row

    assert audit()["next_state"] == "match"
    check["origin"] = "automatic_option"
    params["word_index"] = 2.0
    assert audit()["errors"] == ["word_index"]
    params["word_index"] = 1
    assert audit()["errors"] == ["word_index"]
    structure["word_index"] = 1
    assert audit()["errors"] == ["next_state"]
    structure["word_index"] = params["word_index"] = 2
    read = cells["read"]["connections"]
    read["S"].reverse()
    assert audit()["errors"] == ["next_state"]
    read["S"].reverse()
    read["A"][5] = 17
    assert audit()["witness"]["dst_index"] == 1
    read["A"][5] = 15
    read["A"][0] = 15
    assert audit()["witness"]["address"] == 0
    read["A"][0] = 10
    cells["hold"]["connections"]["B"][1] = 5
    assert audit()["witness"]["enable"] == 1
    cells["hold"]["connections"]["B"][1] = 6
    nets["addr"]["bits"] = [2, 2]
    assert "unsupported" in audit()
