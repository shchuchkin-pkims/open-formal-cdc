# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
"""T-FIFO: asynchronous FIFO protocol check (flags and data integrity) on its interface."""

from __future__ import annotations

from typing import Any

from . import Context, Instance, TemplateError, need, register


@register("fifo")
def build(check: str, params: dict[str, Any], ctx: Context) -> Instance:
    """Accept an inhibit flag or its positive ready/valid equivalent per side."""
    if params.get("read_latency", 0) != 0:
        raise TemplateError(f"check '{check}': only read_latency 0 is supported")

    def bit(key):
        wire, width = ctx.signal(str(need(params, key, check)))
        if width != 1:
            raise TemplateError(f"check '{check}': {key} must be a single bit")
        return wire

    def inhibit(negative, positive):
        if negative in params and positive in params:
            raise TemplateError(f"check '{check}': choose either {negative} or {positive}")
        if positive in params:
            return f"!{bit(positive)}"
        return bit(negative) if negative in params else "1'b0"

    wclk, rclk = str(need(params, "wr_clock", check)), str(need(params, "rd_clock", check))
    wen, ren = bit("wr_en"), bit("rd_en")
    wfull = inhibit("wr_full", "wr_ready")
    rempty = inhibit("rd_empty", "rd_valid")
    wdat, dw = ctx.signal(str(need(params, "wr_data", check)))
    rdat, rw = ctx.signal(str(need(params, "rd_data", check)))
    if dw != rw:
        raise TemplateError(f"check '{check}': wr_data is {dw} bits, rd_data {rw}")
    depth = need(params, "depth", check)
    if type(depth) is not int or depth < 1:
        raise TemplateError(f"check '{check}': depth must be a positive integer")
    slot = params.get("single_slot", False)
    if type(slot) is not bool or (slot and depth != 1):
        raise TemplateError(f"check '{check}': single_slot requires depth 1 and a boolean")
    module = "ofcdc_slot" if slot else "ofcdc_fifo"
    size = "" if slot else f".DEPTH({depth}), "
    inst = f"chk_{check}"
    verilog = (f"  {module} #(.DW({dw}), {size}.TICKS({ctx.model_param()})) {inst} (\n"
               f"    .act_w({ctx.act(wclk)}), .act_r({ctx.act(rclk)}),\n"
               f"    .edge_w({ctx.edge(wclk)}), .edge_r({ctx.edge(rclk)}),\n"
               f"    .wr_en({wen}), .wr_full({wfull}), .wr_data({wdat}),\n"
               f"    .rd_en({ren}), .rd_empty({rempty}), .rd_data({rdat}));")
    return Instance([module + ".v"], verilog,
                    [f"{inst}.p_no_overflow", f"{inst}.p_no_underflow", f"{inst}.p_data"],
                    [f"{inst}.c_full", f"{inst}.c_tracked"])
