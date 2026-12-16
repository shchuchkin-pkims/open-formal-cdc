# SPDX-License-Identifier: Apache-2.0
from open_formal_cdc.obligations import compare


def export(*checks):
    return {"variants": {"base": {"selected": {"checks": list(checks)}}}}


def test_renaming_and_multiplicity():
    check = dict(name="a", template="hs_req", params=dict(req="r", ack="s", clock="a"))
    renamed = dict(check, name="b")
    assert compare(export(check), export(renamed))["retained"] == 1
    assert compare(export(check, check), export(renamed))["removed"][0]["count"] == 1
    changed = dict(renamed, params=dict(check["params"], ack="t"))
    assert compare(export(check), export(changed))["removed"]
    assert compare(export(check), export(changed), {"s": "t"})["retained"] == 1


def test_one_way_and_missing_variant():
    check = dict(name="x", template="en_stable", params=dict(data="d", enable="en", clock="c"))
    assert not compare(export(check), export(check))["removed"]
    assert compare(export(), {"variants": {}})["missing_variants"] == ["base"]
    changed = dict(check, params=dict(check["params"], enable_active="low"))
    assert compare(export(check), export(changed))["removed"]


def test_renaming_reload_operands_preserves_arithmetic():
    def spec(count, bound, width):
        return dict(name="value", template="en_stable",
                    params=dict(clock="a", data="x", enable="go",
                                enable_compare=dict(counter=count, limit=bound, width=width, offset=1)))

    before = export(spec("a0", "a1", 5))
    aliases = {"a0": "b0", "a1": "b1"}
    assert compare(before, export(spec("b0", "b1", 5)), aliases)["retained"] == 1
    assert compare(before, export(spec("b0", "b1", 4)), aliases)["lost"]


def test_redundant_instance_removed_but_obligation_retained():
    prop = dict(name="original", template="hs_req", params=dict(req="r", ack="s", clock="c"))
    other = dict(prop, name="transferred")
    delta = compare(export(prop, other), export(other))
    assert delta["removed"][0]["count"] == 1
    assert delta["lost"] == []
