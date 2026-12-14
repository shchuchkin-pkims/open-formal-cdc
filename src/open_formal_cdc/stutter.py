# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
"""Equivalence classes of stuttering counterexamples and their blocking monitors."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .config import Assumption
from .infer import Signal, _bit, _one
from .vcdtab import read_vcd


def configuration_steps(path: str | Path, signals: list[Signal]) -> list[dict[str, int]]:
    """Full top-level I/O sequence used only for stuttering equivalence."""
    _, rows = read_vcd(path, ["ofcdc_init_done"] +
                       [f"ofcdc_{'in' if s.direction == 'input' else 'out'}_{s.name.split('[', 1)[0]}"
                        for s in signals])
    out = []
    for _, row in rows:
        if not _one(row, "ofcdc_init_done"):
            continue
        values = {s.name: value for s in signals if (value := _bit(row, s)) is not None}
        out.append(values)
    return out


def compress(steps: list[dict[str, int]]) -> tuple[list[dict[str, int]], list[int]]:
    """Consecutive duplicate configurations and the group index of every raw step."""
    signature = []
    indices = []
    for step in steps:
        if not signature or step != signature[-1]:
            signature.append(step)
        indices.append(len(signature) - 1)
    return signature, indices


def repeat_mask(sequences: list[list[dict[str, int]]]) -> set[int]:
    """Positions with an actually observed repeat in at least one equivalent trace."""
    compressed = [compress(sequence) for sequence in sequences]
    signatures = [signature for signature, _ in compressed]
    if not signatures or any(signature != signatures[0] for signature in signatures[1:]):
        raise ValueError("stuttering groups need equal compressed I/O signatures")
    repeat = set()
    for index in range(len(signatures[0])):
        if any(indices.count(index) > 1 for _, indices in compressed):
            repeat.add(index)
    return repeat


@dataclass
class Block:
    index: int
    trace: str
    full: list[dict[str, int]]
    justified: list[dict[str, int]]


@dataclass
class Group:
    signature: list[dict[str, int]]
    blocks: list[Block] = field(default_factory=list)
    repeat: set[int] = field(default_factory=set)


class StutterSet:
    def __init__(self, max_td: int = 2):
        if max_td < 1:
            raise ValueError("max_td must be positive")
        self.max_td = max_td
        self.groups: list[Group] = []
        self.seen: set[str] = set()
        self.count = 0

    def add(self, trace: str, full: list[dict[str, int]], justified: list[dict[str, int]]) -> bool:
        signature = json.dumps(full, sort_keys=True)
        if not full or not justified or not any(justified) or signature in self.seen:
            return False
        compressed, _ = compress(full)
        group = next((g for g in self.groups if g.signature == compressed), None)
        if group is None:
            group = Group(compressed)
            self.groups.append(group)
        group.blocks.append(Block(self.count, trace, full, justified))
        self.count += 1
        self.seen.add(signature)
        if len(group.blocks) >= self.max_td:
            group.repeat = repeat_mask([block.full for block in group.blocks])
        return True

    def assumptions(self) -> list[Assumption]:
        out = []
        for group in self.groups:
            for block in group.blocks:
                steps = block.justified
                params = {"steps": steps, "verify": False}
                if group.repeat:
                    signature, indices = compress(block.full)
                    steps = [block.justified[indices.index(index)] for index in range(len(signature))]
                    params = {"steps": steps,
                              "repeat": [index in group.repeat for index in range(len(signature))],
                              "verify": False}
                out.append(Assumption(f"inferred_block_{block.index}", "trace_block", params))
        return out

    def report(self) -> list[dict]:
        return [{"traces": [block.trace for block in group.blocks],
                 "repeat": sorted(group.repeat), "generalized": bool(group.repeat)}
                for group in self.groups]
