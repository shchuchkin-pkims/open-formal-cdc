# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
"""T-EN: source data is stable while the destination capture enable is active."""

from __future__ import annotations

from typing import Any

from . import Context, Instance, TemplateError, need, register


@register("en_stable")
def build(check: str, params: dict[str, Any], ctx: Context) -> Instance:
    """Parameters: data - source data; enable - capture enable (1 bit, destination
    domain); clock - destination clock; enable_active - high (default) or low."""
    data, width = ctx.signal(str(need(params, "data", check)))
    if "enable_table" in params:
        table = params["enable_table"]
        if not isinstance(table, dict) or {"enable", "enable_terms", "enable_active",
                                          "word_select", "word_index", "enable_compare"} & params.keys():
            raise TemplateError(f"check '{check}': ambiguous enable table")
        controls, value = table.get("controls"), table.get("value")
        if not isinstance(controls, list) or not 1 <= len(controls) <= 8:
            raise TemplateError(f"check '{check}': expected 1 to 8 table inputs")
        rows = 1 << len(controls)
        signals = [ctx.signal(name) for name in reversed(controls)]
        if (any(w != 1 for _, w in signals) or len(set(signals)) != len(signals)
                or type(value) is not int or not 0 < value < (1 << rows) - 1):
            raise TemplateError(f"check '{check}': invalid enable table")
        select = "{" + ", ".join(sig for sig, _ in signals) + "}"
        en = f"(|(({rows}'h{value:x} >> {select}) & {rows}'d1))"
    else:
        en, ew = ctx.signal(str(need(params, "enable", check)))
        if ew != 1:
            raise TemplateError(f"check '{check}': enable must be 1 bit wide, not {ew}")
        if params.get("enable_active", "high") not in ("low", "high"):
            raise TemplateError(f"check '{check}': invalid enable polarity")
        if params.get("enable_active") == "low":
            en = f"~{en}"
    for term in params.get("enable_terms", []):
        if not isinstance(term, dict) or term.get("active") not in ("high", "low"):
            raise TemplateError(f"check '{check}': expected a capture term with high or low polarity")
        signal, term_width = ctx.signal(str(need(term, "signal", check)))
        if term_width != 1:
            raise TemplateError(f"check '{check}': capture term must be 1 bit wide")
        if term["active"] == "low":
            signal = f"~{signal}"
        en = f"({en} && {signal})"
    if "enable_compare" in params:
        comparison = params["enable_compare"]
        if (not isinstance(comparison, dict) or set(comparison) != {"counter", "limit", "width", "offset"}
                or {"word_select", "word_index"} & params.keys()):
            raise TemplateError(f"check '{check}': invalid reload comparison")
        size, offset = comparison["width"], comparison["offset"]
        if (type(size) is not int or size < 1 or type(offset) is not int
                or offset < 1 or offset.bit_length() > size):
            raise TemplateError(f"check '{check}': invalid unsigned comparison width or offset")

        def operand(key):
            net = comparison[key]
            if not isinstance(net, str):
                raise TemplateError(f"check '{check}': expected a signal for {key}")
            signal, bits = ctx.signal(net)
            if bits > size:
                raise TemplateError(f"check '{check}': {key} would be truncated")
            return signal if bits == size else f"{{{size-bits}'d0, {signal}}}"

        # Extend before subtraction. For a zero limit, reducing the operation
        # to the register width can spuriously admit the maximum counter.
        en = f"({en} && ({operand('counter')} == ({operand('limit')} - {size}'d{offset})))"
    if "word_select" in params or "word_index" in params:
        select, sw = ctx.signal(str(need(params, "word_select", check)))
        index = need(params, "word_index", check)
        if type(index) is not int or not 0 <= index < (1 << sw):
            raise TemplateError(f"check '{check}': word_index does not fit word_select")
        en = f"({en} && ({select} == {sw}'d{index}))"
    clk = str(need(params, "clock", check))
    inst = f"chk_{check}"
    verilog = (f"  ofcdc_en_stable #(.W({width})) {inst} (.clk({ctx.clock(clk)}), "
               f".act({ctx.act(clk)}), .en({en}), .data({data}));")
    return Instance(["ofcdc_en_stable.v"], verilog, [f"{inst}.p_stable"],
                    [f"{inst}.c_capture", f"{inst}.c_data_change"])


@register("consume_valid")
def consume_valid(check: str, params: dict[str, Any], ctx: Context) -> Instance:
    """Require data availability at a committed consume event in the receiver."""
    def bit(name):
        signal, width = ctx.signal(str(name))
        if width != 1:
            raise TemplateError(f"check '{check}': {name} must be a single bit")
        return signal

    clock = str(need(params, "clock", check))
    take = bit(need(params, "consume", check))
    valid = bit(need(params, "valid", check))
    for term in params.get("enable_terms", []):
        if not isinstance(term, dict) or term.get("active") not in ("high", "low"):
            raise TemplateError(f"check '{check}': expected a qualified consume signal")
        sig = bit(need(term, "signal", check))
        take += " && " + ("!" if term["active"] == "low" else "") + sig
    inst = f"chk_{check}"
    verilog = (f"  ofcdc_consume_valid {inst} (.clk({ctx.clock(clock)}), .act({ctx.act(clock)}), "
               f".consume({take}), .valid({valid}));")
    return Instance(["ofcdc_consume_valid.v"], verilog, [f"{inst}.p_available"], [f"{inst}.c_transfer"])
