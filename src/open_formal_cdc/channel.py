# SPDX-License-Identifier: Apache-2.0
"""Attach one-word interface checks to an exact partition of a captured bus."""
from dataclasses import replace

from .next_state import Unsupported, _bits


def _loads(module, clock_bits):
    """Resolve each D pin to its only possible non-hold input, if any.

    Treat select wires as independent except for repeated tests of the
    very same bit. This also handles dead X branches left by elaboration.
    """
    drivers = {}
    for cell in module["cells"].values():
        pins = cell["connections"]
        if cell["type"] == "$mux":
            for i, b in enumerate(pins["Y"]):
                drivers[b] = (pins, i)
    flops = {}
    for cell in module["cells"].values():
        pins = cell["connections"]
        if (cell["type"] in ("$dff", "$adff", "$aldff") and pins["CLK"] == clock_bits
                and not (set(pins.get("AD", [])) - {"0", "1"})
                and int(str(cell["parameters"]["CLK_POLARITY"]), 2) == 1):
            flops.update(zip(pins["Q"], pins["D"], strict=True))

    def load(q):
        if q not in flops:
            return None
        pending = [(flops[q], {})]
        leaves = set()
        for _ in range(128):
            if not pending:
                return next(iter(leaves - {q})) if q in leaves and len(leaves) == 2 else None
            b, fixed = pending.pop()
            if b not in drivers:
                leaves.add(b)
                continue
            mux, i = drivers[b]
            sel, = mux["S"]
            if type(sel) is not int:
                return None
            for value, key in enumerate(("A", "B")):
                if sel not in fixed or fixed[sel] == value:
                    pending.append((mux[key][i], {**fixed, sel: value}))
        return None

    return load


def bind_channels(module, clocks, crossings, checks):
    """Bind only proven lane identities, without assigning a bus fault to a bit."""
    groups = {}
    for check in checks:
        p = check.params
        bind = p.get("bind_paths", False)
        if type(bind) is not bool or (bind and check.template != "fifo"):
            raise ValueError(f"check '{check.name}': bind_paths requires a boolean on a fifo check")
        if not bind:
            continue

        def require(condition):
            if not condition:
                raise ValueError(f"check '{check.name}': cannot bind a complete one-word channel")

        require(p.get("depth") == 1 and p.get("wr_ready") and p.get("rd_valid"))
        nets = module["netnames"]
        wr, rd = p["wr_clock"], p["rd_clock"]
        ports = module["ports"]
        require(wr != rd and wr in clocks and rd in clocks and p["wr_data"] in ports and p["rd_data"] in ports)
        inp, out = ports[p["wr_data"]], ports[p["rd_data"]]
        require(inp["direction"] == "input" and out["direction"] == "output")
        source, target = inp["bits"], out["bits"]
        require(len(source) == len(target) > 0 and len(set(source + target)) == 2 * len(source)
                and all(type(b) is int for b in source + target))
        load_src = _loads(module, ports[clocks[wr]]["bits"])
        load_dst = _loads(module, ports[clocks[rd]]["bits"])
        middle = [load_dst(b) for b in target]
        require(all(type(b) is int for b in middle) and [load_src(b) for b in middle] == source)
        expected = dict(zip(target, middle))
        matched = set()
        linked = [check.name]
        for c in checks:
            if c.template == "rv_hold" and all(c.params.get(k) == p[v] for k, v in (
                    ("data", "rd_data"), ("clock", "rd_clock"), ("valid", "rd_valid"), ("ready", "rd_en"))):
                linked.append(c.name)
        for x in crossings:
            if x.scheme != "mux_enable" or (x.src.clock, x.dst.clock) != (wr, rd):
                continue
            try:
                dst = _bits(nets, x.dst.signal)
            except (Unsupported, KeyError):
                continue
            if not set(dst).intersection(expected):
                continue
            try:
                src = _bits(nets, x.src.signal)
            except (Unsupported, KeyError) as exc:
                raise ValueError(f"check '{check.name}': unresolved capture source {x.src.signal}") from exc
            require(len(set(dst)) == len(dst) and not matched.intersection(dst)
                    and [expected.get(b) for b in dst] == src)
            matched.update(dst)
            groups.setdefault(x.name, []).extend(linked)
        require(matched == set(target))
    # Keep the unmodified structural proposals in provenance.json.
    return [replace(x, checks=list(dict.fromkeys(x.checks + groups[x.name])),
                    channel_checks=list(dict.fromkeys(groups[x.name]))) if x.name in groups else x
            for x in crossings]
