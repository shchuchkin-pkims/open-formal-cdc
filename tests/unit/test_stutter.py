# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
import pytest

from open_formal_cdc.stutter import StutterSet, compress, repeat_mask


def test_compress_and_repeat_mask():
    a = [{"req": 1}, {"req": 1}, {"req": 0}, {"req": 1}]
    b = [{"req": 1}, {"req": 0}, {"req": 0}, {"req": 1}]
    signature, indices = compress(a)
    assert signature == [{"req": 1}, {"req": 0}, {"req": 1}]
    assert indices == [0, 0, 1, 2]
    assert repeat_mask([a, b]) == {0, 1}
    with pytest.raises(ValueError, match="equal compressed"):
        repeat_mask([a, [{"req": 0}]])


def test_stutter_set_generalizes_only_matching_group():
    full_a = [{"req": 1}, {"req": 1}, {"req": 0}]
    full_b = [{"req": 1}, {"req": 0}]
    blocks = StutterSet(max_td=2)
    assert blocks.add("a", full_a, [{}, {"req": 1}, {"req": 0}])
    assert [a.params.get("repeat", []) for a in blocks.assumptions()] == [[]]
    assert blocks.add("b", full_b, [{}, {"req": 1}, {"req": 0}])
    assumptions = blocks.assumptions()
    assert len(assumptions) == 2
    for assumption in assumptions:
        assert assumption.params["repeat"] == [True, False]
        assert len(assumption.params["steps"]) == 2
    assert blocks.report()[0]["generalized"]


def test_stutter_set_keeps_different_causes_and_duplicates():
    blocks = StutterSet()
    assert blocks.add("a", [{"req": 1}], [{"req": 1}])
    assert not blocks.add("a", [{"req": 1}], [{"req": 1}])
    assert blocks.add("b", [{"req": 0}], [{"req": 0}])
    assert len(blocks.assumptions()) == 2
    assert all("repeat" not in a.params for a in blocks.assumptions())
    assert blocks.count == 2


def test_stutter_set_does_not_generalize_without_repeats():
    blocks = StutterSet()
    assert blocks.add("a", [{"req": 1}, {"req": 0}], [{}, {"req": 1}])
    assert not blocks.add("b", [{"req": 1}, {"req": 0}], [{}, {"req": 0}])
    assert len(blocks.assumptions()) == 1
    assert all("repeat" not in a.params for a in blocks.assumptions())
