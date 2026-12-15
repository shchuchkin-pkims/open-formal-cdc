# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
"""Conservative recognition of Gray-pointer asynchronous FWFT FIFOs."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from .graph import INV_TYPES, PASS_TYPES, Bit, Cell

if TYPE_CHECKING:
    from .analysis import Analyzer


@dataclass
class Fifo:
    memory: str
    wr_clock: str
    wr_en: str
    wr_full: str
    wr_data: str
    rd_clock: str
    rd_en: str
    rd_empty: str
    rd_data: str
    depth: int
    wr_binary: str
    wr_gray: str
    rd_binary: str
    rd_gray: str
    wptr_in_read: str
    rptr_in_write: str
    read_latency: int = 0

    def params(self) -> dict:
        return {"wr_clock": self.wr_clock, "wr_en": self.wr_en, "wr_full": self.wr_full,
                "wr_data": self.wr_data, "rd_clock": self.rd_clock, "rd_en": self.rd_en,
                "rd_empty": self.rd_empty, "rd_data": self.rd_data, "depth": self.depth,
                "read_latency": self.read_latency}


def recognize_fifos(analyzer: Analyzer, crossings: list) -> tuple[list[Fifo], list[str]]:
    recognizer = _Recognizer(analyzer, crossings)
    return recognizer.run()


class _Recognizer:
    def __init__(self, analyzer: Analyzer, crossings: list):
        self.a = analyzer
        self.g = analyzer.g
        self.crossings = crossings
        self.rejections: list[str] = []

    def run(self) -> tuple[list[Fifo], list[str]]:
        fifos = []
        for memid in sorted(self._memory_ids()):
            fifo = self._memory(memid)
            if fifo:
                fifos.append(fifo)
        return fifos, self.rejections

    def _memory_ids(self) -> set[str]:
        out = set()
        for c in self.g.cells.values():
            if c.type in ("$memrd_v2", "$memrd", "$memwr_v2", "$memwr"):
                out.add(str(c.params.get("MEMID", "")).lstrip("\\"))
        return out

    def _reject(self, memid: str, reason: str) -> None:
        self.rejections.append(f"memory {memid or '<unnamed>'}: {reason}")

    def _memory(self, memid: str) -> Fifo | None:
        ports = [c for c in self.g.cells.values()
                 if str(c.params.get("MEMID", "")).lstrip("\\") == memid]
        writes = [c for c in ports if c.type in ("$memwr_v2", "$memwr")]
        reads = [c for c in ports if c.type in ("$memrd_v2", "$memrd")]
        if not writes and not reads:
            return None
        if len(writes) != 1 or len(reads) != 1:
            self._reject(memid, "expected exactly one write port and one read port")
            return None
        wr, rd = writes[0], reads[0]
        if memid not in self.g.memories:
            self._reject(memid, "memory geometry is unavailable")
            return None
        geometry = self.g.memories[memid]
        abits = self._param(wr, "ABITS")
        width = self._param(wr, "WIDTH")
        depth = 1 << abits if 0 < abits < 31 else 0
        if (not depth or int(geometry.get("size", -1)) != depth
                or int(geometry.get("start_offset", -1)) != 0
                or int(geometry.get("width", -1)) != width
                or self._param(rd, "ABITS") != abits or self._param(rd, "WIDTH") != width):
            self._reject(memid, "unsupported memory geometry")
            return None
        if (self._param(wr, "CLK_ENABLE") != 1 or self._param(wr, "CLK_POLARITY") != 1
                or self._param(rd, "CLK_ENABLE") != 0
                or self._const(rd.conns.get("EN", [])) != (1 << len(rd.conns.get("EN", []))) - 1
                or any(b != "0" for b in rd.conns.get("ARST", []) + rd.conns.get("SRST", []))):
            self._reject(memid, "expected a rising-edge write and an unconditional asynchronous read")
            return None
        wr_data = self._port_with_bits("input", wr.conns.get("DATA", []))
        rd_data = self._port_with_bits("output", rd.conns.get("DATA", []))
        if not wr_data or not rd_data or wr_data == rd_data:
            self._reject(memid, "data ports are not unique top-level ports")
            return None
        wr_clock = self._clock_name(wr.conns.get("CLK", [None])[0])
        if not wr_clock:
            self._reject(memid, "write clock is not a configured clock")
            return None
        wr_ptr = self._pointer(wr.conns.get("ADDR", []), wr_clock, abits)
        if not wr_ptr:
            self._reject(memid, "write address is not the low part of one local binary pointer")
            return None
        wr_accept = self._increment_condition(wr_ptr)
        if wr_accept is None or not self._same_control(self._write_enable(wr), wr_accept):
            self._reject(memid, "write enable and binary-pointer increment differ")
            return None
        rd_ptrs = [c for c in self.g.ffs() if c.name != wr_ptr.name
                   and c.conns.get("Q", [])[:abits] == rd.conns.get("ADDR", [])
                   and len(c.conns.get("Q", [])) == abits + 1
                   and self.a.domain(c) != self.a.domain(wr_ptr)
                   and not self.a.domain(c).startswith("unknown:")]
        rd_ptrs = [c for c in rd_ptrs if self._increment_condition(c) is not None]
        if len(rd_ptrs) != 1:
            self._reject(memid, "read binary pointer is missing or ambiguous")
            return None
        rd_ptr = rd_ptrs[0]
        rd_clock = self.a.ff_clock.get(rd_ptr.name)
        if not rd_clock or self.a.clock_domain.get(rd_clock) == self.a.clock_domain.get(wr_clock):
            self._reject(memid, "write and read clocks are not independent domains")
            return None
        wr_gray = self._gray_pointer(wr_ptr)
        rd_gray = self._gray_pointer(rd_ptr)
        if not wr_gray or not rd_gray:
            self._reject(memid, "Gray pointer is missing or ambiguous")
            return None
        wptr_in_read = self._synchronized(wr_gray, rd_ptr)
        rptr_in_write = self._synchronized(rd_gray, wr_ptr)
        if not wptr_in_read or not rptr_in_write:
            self._reject(memid, "opposite-domain pointer synchronizer is missing or ambiguous")
            return None
        empty = self._flags(lambda b: self._is_eq(b, rd_ptr.conns["Q"], wptr_in_read.conns["Q"], True))
        full = self._flags(lambda b: self._is_full(b, wr_ptr.conns["Q"], rptr_in_write.conns["Q"]))
        if len(empty) != 1 or len(full) != 1:
            self._reject(memid, "empty or full flag is missing or ambiguous")
            return None
        rd_empty, wr_full = empty[0], full[0]
        wr_en = self._request(wr_accept, wr_full, self.a.domain(wr_ptr))
        rd_en = self._request(self._increment_condition(rd_ptr), rd_empty, self.a.domain(rd_ptr))
        if not wr_en or not rd_en:
            self._reject(memid, "request input is not directly accepted or qualified by its flag")
            return None
        if (self.a.input_domain.get(wr_data) != self.a.domain(wr_ptr)
                or self.a.input_domain.get(wr_en) != self.a.domain(wr_ptr)
                or self.a.input_domain.get(rd_en) != self.a.domain(rd_ptr)):
            self._reject(memid, "input domains do not match the memory and pointer domains")
            return None
        return Fifo(memid, wr_clock, wr_en, wr_full, wr_data, rd_clock, rd_en, rd_empty, rd_data,
                    depth, self.g.ff_signal(wr_ptr), self.g.ff_signal(wr_gray),
                    self.g.ff_signal(rd_ptr), self.g.ff_signal(rd_gray),
                    self.g.ff_signal(wptr_in_read), self.g.ff_signal(rptr_in_write))

    @staticmethod
    def _param(c: Cell, name: str) -> int:
        value = c.params.get(name, 0)
        if isinstance(value, int):
            return value
        try:
            return int(str(value), 2)
        except ValueError:
            return -1

    @staticmethod
    def _const(bits: list[Bit]) -> int | None:
        if not bits or any(b not in ("0", "1") for b in bits):
            return None
        return sum(1 << i for i, b in enumerate(bits) if b == "1")

    def _unbuf(self, bit: Bit) -> Bit:
        seen = set()
        while isinstance(bit, int) and bit not in seen:
            seen.add(bit)
            d = self.g.driver.get(bit)
            c = self.g.cells.get(d.name) if d and d.kind == "cell" else None
            if not c or c.type not in PASS_TYPES or d.port != "Y":
                break
            bit = c.conns["A"][d.index]
        return bit

    def _whole_cell(self, bits: list[Bit], types: set[str]) -> Cell | None:
        if not bits or not isinstance(bits[0], int):
            return None
        d = self.g.driver.get(bits[0])
        c = self.g.cells.get(d.name) if d and d.kind == "cell" else None
        if c and c.type in types and d.port == "Y" and c.conns.get("Y") == bits:
            return c
        return None

    def _port_with_bits(self, direction: str, bits: list[Bit]) -> str | None:
        matches = [name for name, (d, pb) in self.g.ports.items() if d == direction and pb == bits]
        return matches[0] if len(matches) == 1 else None

    def _clock_name(self, bit: Bit) -> str | None:
        d = self.g.driver.get(self._unbuf(bit))
        return self.a.clock_of_port.get(d.name) if d and d.kind == "port" else None

    def _pointer(self, address: list[Bit], clock: str, abits: int) -> Cell | None:
        matches = []
        for c in self.g.ffs():
            q = c.conns.get("Q", [])
            if (len(q) == abits + 1 and q[:abits] == address
                    and self.a.ff_clock.get(c.name) == clock
                    and self._increment_condition(c) is not None):
                matches.append(c)
        return matches[0] if len(matches) == 1 else None

    def _increment_condition(self, c: Cell) -> Bit | None:
        # The FIFO monitor samples requests at rising edges of the configured clocks.
        if (self._param(c, "CLK_POLARITY") != 1
                or self._clock_name(c.conns["CLK"][0]) != self.a.ff_clock.get(c.name)):
            return None
        if "EN" in c.conns:
            active = "1" if str(c.params.get("EN_POLARITY", "1")).lstrip("0") else "0"
            if any(b != active for b in c.conns["EN"]):
                return None
        add = self._whole_cell(c.conns.get("D", []), {"$add"})
        if not add:
            return None
        q = c.conns.get("Q", [])
        for data, inc in ((add.conns.get("A", []), add.conns.get("B", [])),
                          (add.conns.get("B", []), add.conns.get("A", []))):
            if data != q:
                continue
            mux = self._whole_cell(inc, {"$mux"})
            if mux and self._const(mux.conns.get("A", [])) == 0 \
                    and self._const(mux.conns.get("B", [])) == 1:
                return mux.conns["S"][0]
        return None

    def _control(self, bit: Bit) -> tuple[Bit, bool]:
        inverted = False
        seen = set()
        while isinstance(bit, int) and bit not in seen:
            seen.add(bit)
            d = self.g.driver.get(bit)
            c = self.g.cells.get(d.name) if d and d.kind == "cell" else None
            if not c:
                break
            if c.type in PASS_TYPES and d.port == "Y":
                bit = c.conns["A"][d.index]
                continue
            if c.type == "$mux" and d.port == "Y":
                a, b = c.conns["A"][d.index], c.conns["B"][d.index]
                if {a, b} == {"0", "1"}:
                    inverted ^= a == "1"
                    bit = c.conns["S"][0]
                    continue
            break
        return self._unbuf(bit), inverted

    def _same_control(self, a: Bit | None, b: Bit | None) -> bool:
        return a is not None and b is not None and self._control(a) == self._control(b)

    def _write_enable(self, wr: Cell) -> Bit | None:
        bits = wr.conns.get("EN", [])
        if not bits:
            return None
        first = self._control(bits[0])
        return bits[0] if all(self._control(b) == first for b in bits[1:]) else None

    def _input_at(self, c: Cell, port: str, index: int) -> Bit:
        bits = c.conns.get(port, [])
        return bits[min(index, len(bits) - 1)]

    def _xor(self, bit: Bit, left: Bit, right: Bit) -> bool:
        d = self.g.driver.get(bit)
        c = self.g.cells.get(d.name) if d and d.kind == "cell" else None
        if not c or c.type not in ("$xor", "$_XOR_") or d.port != "Y":
            return False
        a, b = self._input_at(c, "A", d.index), self._input_at(c, "B", d.index)
        return ((self._same(a, left) and self._same(b, right))
                or (self._same(a, right) and self._same(b, left)))

    def _same(self, a: Bit, b: Bit) -> bool:
        return self._unbuf(a) == self._unbuf(b)

    def _gray_pointer(self, binary: Cell) -> Cell | None:
        matches = []
        for c in self.g.ffs():
            if (c.name == binary.name or len(c.conns.get("Q", [])) != len(binary.conns["Q"])
                    or self._param(c, "CLK_POLARITY") != 1
                    or c.conns.get("CLK") != binary.conns.get("CLK")
                    or self.a.domain(c) != self.a.domain(binary)
                    or self.a._reset_net(c) != self.a._reset_net(binary)):
                continue
            mode = self._gray_next_mode(c.conns.get("D", []), binary.conns["D"])
            if mode:
                matches.append(c)
        return matches[0] if len(matches) == 1 else None

    def _gray_next_mode(self, d: list[Bit], next_bin: list[Bit]) -> str | None:
        if len(d) != len(next_bin) or not d:
            return None
        if all(self._same(a, b) for a, b in zip(d, next_bin)):
            return "binary"
        last = len(d) - 1
        for i, bit in enumerate(d):
            other = next_bin[i + 1] if i < last else "0"
            if not self._xor(bit, next_bin[i], other):
                return None
        return "gray"

    def _synchronized(self, gray: Cell, destination_binary: Cell) -> Cell | None:
        src_domain = self.a.domain(gray)
        dst_domain = self.a.domain(destination_binary)
        matches = []
        for x in self.crossings:
            if (x.src != self.g.ff_signal(gray) or x.scheme != "ndff_bus"
                    or x.src_domain != src_domain or x.dst_domain != dst_domain
                    or x.logic != "direct" or len(x.stages) < 2
                    or len(x.bits) != len(gray.conns["Q"])
                    or {i for i, _ in x.bits} != set(range(len(gray.conns["Q"])))):
                continue
            stages = []
            for signal in x.stages:
                cells = [c for c in self.g.ffs() if self.g.ff_signal(c) == signal
                         and self.a.domain(c) == dst_domain and self._param(c, "CLK_POLARITY") == 1
                         and c.conns.get("CLK") == destination_binary.conns.get("CLK")]
                if len(cells) != 1:
                    stages = []
                    break
                stages.append(cells[0])
            if (stages and all(self.a._reset_net(c) == self.a._reset_net(destination_binary)
                               for c in stages)):
                matches.append(stages[-1])
        unique = {c.name: c for c in matches}
        return next(iter(unique.values())) if len(unique) == 1 else None

    def _decoded(self, bits: list[Bit], gray: list[Bit]) -> bool:
        if len(bits) != len(gray) or not bits:
            return False
        if all(self._same(a, b) for a, b in zip(bits, gray)):
            return True
        if not self._same(bits[-1], gray[-1]):
            return False
        return all(self._xor(bits[i], bits[i + 1], gray[i]) for i in range(len(bits) - 2, -1, -1))

    def _compare(self, bit: Bit, types: set[str], left: list[Bit], right: list[Bit]) -> Cell | None:
        bit = self._unbuf(bit)
        d = self.g.driver.get(bit)
        c = self.g.cells.get(d.name) if d and d.kind == "cell" else None
        if not c or c.type not in types or d.port != "Y" or d.index != 0:
            return None
        a, b = c.conns.get("A", []), c.conns.get("B", [])
        return c if (a == left and b == right) or (a == right and b == left) else None

    def _is_eq(self, bit: Bit, left: list[Bit], right: list[Bit], decode_right: bool = False) -> bool:
        c = self._compare(bit, {"$eq"}, left, right)
        if c:
            return True
        d = self.g.driver.get(self._unbuf(bit))
        c = self.g.cells.get(d.name) if d and d.kind == "cell" else None
        if not c or c.type != "$eq":
            return False
        a, b = c.conns.get("A", []), c.conns.get("B", [])
        return decode_right and ((a == left and self._decoded(b, right))
                                 or (b == left and self._decoded(a, right)))

    def _is_full(self, bit: Bit, local: list[Bit], remote_gray: list[Bit]) -> bool:
        bit = self._unbuf(bit)
        d = self.g.driver.get(bit)
        c = self.g.cells.get(d.name) if d and d.kind == "cell" else None
        if not c or c.type not in ("$logic_and", "$and"):
            return False
        for left, right in ((c.conns.get("A", []), c.conns.get("B", [])),
                            (c.conns.get("B", []), c.conns.get("A", []))):
            if len(left) != 1 or len(right) != 1:
                continue
            ne = self.g.drv_cell(left[0])
            if not ne or ne.type != "$ne":
                continue
            a, b = ne.conns.get("A", []), ne.conns.get("B", [])
            remote_msb = None
            if a == [local[-1]] and self._same(b[0], remote_gray[-1]):
                remote_msb = b[0]
            elif b == [local[-1]] and self._same(a[0], remote_gray[-1]):
                remote_msb = a[0]
            if remote_msb is None:
                continue
            eq = self.g.drv_cell(right[0])
            if eq and eq.type == "$eq":
                a, b = eq.conns.get("A", []), eq.conns.get("B", [])
                if ((a == local[:-1] and self._decoded(b + [remote_msb], remote_gray))
                        or (b == local[:-1] and self._decoded(a + [remote_msb], remote_gray))):
                    return True
        return False

    def _flags(self, predicate) -> list[str]:
        return [name for name, (direction, bits) in self.g.ports.items()
                if direction == "output" and len(bits) == 1 and predicate(bits[0])]

    def _is_not(self, bit: Bit, source: Bit) -> bool:
        d = self.g.driver.get(bit)
        c = self.g.cells.get(d.name) if d and d.kind == "cell" else None
        return bool(c and c.type in INV_TYPES | {"$logic_not"} and d.port == "Y"
                    and self._same(self._input_at(c, "A", d.index), source))

    def _direct_input(self, bit: Bit, domain: str) -> str | None:
        d = self.g.driver.get(self._unbuf(bit))
        if d and d.kind == "port" and self.a.input_domain.get(d.name) == domain:
            return d.name
        return None

    def _request(self, accept: Bit | None, flag: str, domain: str) -> str | None:
        if accept is None:
            return None
        direct = self._direct_input(accept, domain)
        if direct:
            return direct
        d = self.g.driver.get(accept)
        c = self.g.cells.get(d.name) if d and d.kind == "cell" else None
        if not c or c.type not in ("$logic_and", "$and") or d.port != "Y":
            return None
        a, b = self._input_at(c, "A", d.index), self._input_at(c, "B", d.index)
        for request, qualifier in ((a, b), (b, a)):
            port = self._direct_input(request, domain)
            flag_bits = self.g.ports.get(flag, (None, []))[1]
            if port and len(flag_bits) == 1 and self._is_not(qualifier, flag_bits[0]):
                return port
        return None
