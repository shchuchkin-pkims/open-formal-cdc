# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
"""Backward justification of counterexample values on a flattened design graph."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .structural import Graph
from .structural.analysis import Analyzer
from .structural.graph import INV_TYPES, PASS_TYPES, Bit, Cell
from .vcdtab import read_vcd


def _raw_bit(raw: str | None, index: int = 0) -> int | None:
    if raw is None:
        return None
    try:
        value = int(raw, 16) if raw.startswith("0x") else int(raw, 2)
    except ValueError:
        return None
    return (value >> index) & 1


def _one(row: dict, name: str) -> bool:
    return _raw_bit(row.get(name)) == 1


@dataclass
class JustifiedTrace:
    inputs: set[tuple[str, int]]
    step: int
    history_step: int
    outputs: set[tuple[str, int]] = field(default_factory=set)

    @property
    def signals(self) -> set[tuple[str, int]]:
        return self.inputs | self.outputs


class TraceValues:
    def __init__(self, path: str | Path, graph: Graph):
        self.graph = graph
        self.names, self.rows = read_vcd(path)
        self.aliases = {}
        for name in graph.netnames:
            candidates = [n for n in self.names if n == name or n == f"u_dut.{name}"
                          or n.endswith("." + name)]
            if candidates:
                self.aliases[name] = min(candidates, key=lambda n: (len(n), n))

    def value(self, bit: Bit, time: int) -> int | None:
        if not isinstance(bit, int):
            return int(bit) if bit in ("0", "1") else None
        if time < 0 or time >= len(self.rows):
            return None
        row = self.rows[time][1]
        for name, index in self.graph.bit_names.get(bit, []):
            alias = self.aliases.get(name)
            if alias is not None:
                value = _raw_bit(row.get(alias), index)
                if value is not None:
                    return value
        return None

    def bits(self, net: str) -> list[Bit]:
        if net in self.graph.netnames:
            return self.graph.netnames[net][0]
        if net in self.graph.ports:
            return self.graph.ports[net][1]
        match = re.match(r"^(.*)\[(\d+)(?::(\d+))?\]$", net)
        if not match:
            return []
        base, first, last = match.group(1), int(match.group(2)), match.group(3)
        bits = self.bits(base)
        last = int(last) if last is not None else first
        indices = range(first, last + 1) if first <= last else range(first, last - 1, -1)
        return [bits[i] for i in indices if 0 <= i < len(bits)]

    def values(self, net: str, time: int) -> list[int | None]:
        return [self.value(bit, time) for bit in self.bits(net)]

    def history(self, now: int, clock: str) -> int:
        edge = f"ofcdc_edge_{clock}"
        indices = [i for i in range(now + 1) if _one(self.rows[i][1], edge)]
        return indices[-1] - 1 if indices else now - 1

    def active(self, time: int, clock: str | None = None) -> bool:
        row = self.rows[time][1]
        if clock is not None and f"ofcdc_act_{clock}" in row:
            return _one(row, f"ofcdc_act_{clock}")
        return "ofcdc_init_done" not in row or _one(row, "ofcdc_init_done")


class Justifier:
    def __init__(self, graph: Graph, cfg, trace: str | Path):
        self.graph = graph
        self.cfg = cfg
        self.trace = TraceValues(trace, graph)
        resets = {r.port for r in cfg.resets}
        self.analyzer = Analyzer(graph, cfg.clocks, cfg.inputs, resets, cfg.clock_domains,
                                 cfg.outputs)

    @staticmethod
    def _port_bit(cell: Cell, port: str, index: int) -> Bit | None:
        bits = cell.conns.get(port, [])
        if not bits:
            return None
        return bits[index] if index < len(bits) else bits[-1]

    def _mapped_inputs(self, cell: Cell, port: str, index: int) -> list[Bit]:
        return [bit for _, _, bit in self.analyzer._input_bits(cell, port, index)]

    def _all_inputs(self, cell: Cell, port: str, index: int) -> list[Bit]:
        if port == "Y" and cell.type in ("$mux", "$_MUX_"):
            return [self._port_bit(cell, "A", index), self._port_bit(cell, "B", index),
                    cell.conns["S"][0]]
        return self._mapped_inputs(cell, port, index) or [b for _, _, b in cell.inputs()]

    def _combinational_inputs(self, cell: Cell, port: str, index: int,
                              time: int) -> list[Bit]:
        inputs = self._all_inputs(cell, port, index)
        if cell.type in PASS_TYPES | INV_TYPES:
            return inputs
        output = self.value(self._port_bit(cell, port, index), time)
        values = [self.value(bit, time) for bit in inputs]
        if cell.type in ("$mux", "$_MUX_"):
            select = cell.conns["S"][0]
            chosen = "B" if self.value(select, time) == 1 else "A" if self.value(select, time) == 0 else None
            if chosen is not None:
                selected = self._port_bit(cell, chosen, index)
                other = self._port_bit(cell, "A" if chosen == "B" else "B", index)
                related = [selected]
                if self.value(selected, time) != self.value(other, time):
                    related.append(select)
                return related
            return inputs
        if cell.type in ("$and", "$_AND_", "$logic_and") and output == 0:
            controlling = [bit for bit, value in zip(inputs, values) if value == 0]
            return controlling or inputs
        if cell.type in ("$or", "$_OR_", "$logic_or") and output == 1:
            controlling = [bit for bit, value in zip(inputs, values) if value == 1]
            return controlling or inputs
        return inputs

    def _reset_active(self, cell: Cell, port: str, time: int) -> bool:
        bits = cell.conns.get(port, [])
        if not bits:
            return False
        polarity = str(cell.params.get(f"{port}_POLARITY", "1")).lstrip("0")
        value = self.value(bits[0], time)
        return value is not None and bool(value) == (polarity == "1")

    def _sequential_inputs(self, cell: Cell, index: int, time: int) -> list[tuple[Bit, int]]:
        if any(self._reset_active(cell, port, time) for port in ("ARST", "ALOAD", "SET", "CLR")):
            return [(bit, time) for port in ("ARST", "ALOAD", "SET", "CLR")
                    for bit in cell.conns.get(port, []) if self._reset_active(cell, port, time)]
        previous = time - 1
        if previous < 0:
            return []
        if self._reset_active(cell, "SRST", previous):
            return [(bit, previous) for bit in cell.conns.get("SRST", [])]
        q = self._port_bit(cell, "Q", index)
        d = self._port_bit(cell, "D", index)
        q_now = self.value(q, time)
        q_before = self.value(q, previous)
        en = cell.conns.get("EN", [None])[0]
        en_value = self.value(en, previous) if en is not None else None
        en_polarity = str(cell.params.get("EN_POLARITY", "1")).lstrip("0")
        disabled = en_value is not None and bool(en_value) != (en_polarity == "1")
        out = []
        if disabled:
            out += [(en, previous), (q, previous)]
        else:
            d_value = self.value(d, previous)
            if d_value is not None and d_value == q_now:
                out.append((d, previous))
            elif q_before is not None and q_before == q_now:
                out.append((q, previous))
                if en is not None and en_value is None:
                    out.append((en, previous))
            else:
                out.append((d, previous))
                if en is not None and en_value is None:
                    out.append((en, previous))
        return [(bit, at) for bit, at in out if bit is not None]

    def justify(self, seeds: list[tuple[Bit, int]]) -> set[tuple[str, int]]:
        work = sorted(set(seeds), key=lambda item: (-item[1], item[0]))
        seen = set()
        inputs = set()
        self.outputs = set()
        while work:
            bit, time = work.pop(0)
            if not isinstance(bit, int) or (bit, time) in seen or time < 0:
                continue
            seen.add((bit, time))
            if bit in self.graph.out_bits:
                for name, (direction, bits) in self.graph.ports.items():
                    if direction == "output" and bit in bits:
                        index = bits.index(bit)
                        output = name if len(bits) == 1 else f"{name}[{index}]"
                        self.outputs.add((output, time))
            driver = self.graph.driver.get(bit)
            if driver is None:
                continue
            if driver.kind == "port":
                width = len(self.graph.ports[driver.name][1])
                name = driver.name if width == 1 else f"{driver.name}[{driver.index}]"
                inputs.add((name, time))
                continue
            if driver.kind != "cell":
                continue
            cell = self.graph.cells[driver.name]
            if cell.is_ff:
                related = self._sequential_inputs(cell, driver.index, time)
            elif cell.type in ("$memrd_v2", "$memrd"):
                related = [(b, time - 1) for _, _, b in cell.inputs()]
            else:
                related = [(b, time) for b in self._combinational_inputs(cell, driver.port,
                                                                         driver.index, time)]
            for other, at in related:
                if isinstance(other, int) and at >= 0 and (other, at) not in seen:
                    work.append((other, at))
            work.sort(key=lambda item: (-item[1], item[0]))
        return inputs

    def value(self, bit: Bit, time: int) -> int | None:
        return self.trace.value(bit, time)

    def _different(self, net: str, now: int, history: int) -> list[Bit]:
        out = []
        for bit in self.trace.bits(net):
            current, previous = self.value(bit, now), self.value(bit, history)
            if current is not None and previous is not None and current != previous:
                out.append(bit)
        return out

    @staticmethod
    def _changed(bits: list[Bit], current: list[int | None],
                 previous: list[int | None]) -> list[Bit]:
        return [bit for bit, a, b in zip(bits, current, previous)
                if a is not None and b is not None and a != b]

    def _checker_values(self, check, port: str, time: int, width: int) -> list[int | None] | None:
        raw = self.trace.rows[time][1].get(f"chk_{check.name}.{port}")
        if raw is None:
            return None
        return [_raw_bit(raw, index) for index in range(width)]

    def justify_check(self, check) -> JustifiedTrace:
        clock = str(check.params["clock"])
        for now in range(1, len(self.trace.rows)):
            if not self.trace.active(now, clock):
                continue
            history = self.trace.history(now, clock)
            if history < 0 or not self.trace.active(history, clock):
                continue
            seeds = []
            if check.template == "gray":
                bits = self.trace.bits(str(check.params["signal"]))
                current = self._checker_values(check, "v", now, len(bits))
                previous = self._checker_values(check, "prev", now, len(bits))
                changed = (self._changed(bits, current, previous) if current is not None and previous is not None
                           else self._different(str(check.params["signal"]), now, history))
                if len(changed) >= 2:
                    seeds = [(bit, at) for bit in changed for at in (now, history)]
            elif check.template == "en_stable":
                enable = str(check.params["enable"])
                data = str(check.params["data"])
                active = str(check.params.get("enable_active", "high"))
                enabled_value = self._checker_values(check, "en", now, 1)
                enabled = (enabled_value == [1] if enabled_value is not None else
                           self.trace.values(enable, now) == [0 if active == "low" else 1])
                terms = check.params.get("enable_terms", [])
                if enabled_value is None:
                    enabled = enabled and all(self.trace.values(t["signal"], now) ==
                                              [int(t["active"] == "high")] for t in terms)
                bits = self.trace.bits(data)
                current = self._checker_values(check, "data", now, len(bits))
                previous = self._checker_values(check, "d_last", now, len(bits))
                changed = (self._changed(bits, current, previous) if current is not None and previous is not None
                           else self._different(data, now, history))
                if enabled and changed:
                    seeds = [(bit, at) for bit in changed for at in (now, history)]
                    seeds += [(bit, now) for bit in self.trace.bits(enable)]
                    for term in terms:
                        seeds += [(bit, now) for bit in self.trace.bits(term["signal"])]
            elif check.template == "hs_req":
                req, ack = str(check.params["req"]), str(check.params["ack"])
                bits = self.trace.bits(req)
                current = self._checker_values(check, "req", now, len(bits))
                previous = self._checker_values(check, "prev_req", now, len(bits))
                changed = (self._changed(bits, current, previous) if current is not None and previous is not None
                           else self._different(req, now, history))
                if changed:
                    req_before = previous[0] if previous is not None else self.value(changed[0], history)
                    ack_before = self._checker_values(check, "prev_ack", now, 1)
                    mismatch = (ack_before[0] != req_before if ack_before is not None else
                                any(self.value(bit, history) != req_before for bit in self.trace.bits(ack)))
                    if mismatch:
                        seeds = [(bit, now) for bit in changed]
                        seeds += [(bit, history) for bit in changed]
                        seeds += [(bit, history) for bit in self.trace.bits(ack)]
            elif check.template == "req_fall":
                req, ack = str(check.params["req"]), str(check.params["ack"])
                ack_before = self._checker_values(check, "prev_ack", now, 1)
                req_now = self._checker_values(check, "req", now, 1)
                if ack_before is None:
                    ack_before = [self.value(self.trace.bits(ack)[0], history)]
                if req_now is None:
                    req_now = [self.value(self.trace.bits(req)[0], now)]
                if ack_before[0] == 1 and req_now[0] == 1:
                    seeds = [(bit, history) for bit in self.trace.bits(ack)]
                    seeds += [(bit, now) for bit in self.trace.bits(req)]
                    seeds += [(bit, history) for bit in self.trace.bits(req)]
            if seeds:
                return JustifiedTrace(self.justify(seeds), now, history, self.outputs)
        raise ValueError(f"no {check.template} violation found in counterexample")


def justify_check(graph: Graph, cfg, check, trace: str | Path) -> JustifiedTrace:
    return Justifier(graph, cfg, trace).justify_check(check)
