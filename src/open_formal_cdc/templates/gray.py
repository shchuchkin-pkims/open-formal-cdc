# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
"""T-GRAY: Gray code on the source registers."""

from __future__ import annotations

from typing import Any

from . import Context, Instance, TemplateError, need, register


@register("gray")
def build(check: str, params: dict[str, Any], ctx: Context) -> Instance:
    """Parameters: signal - source bus; clock - source clock."""
    sig, width = ctx.signal(str(need(params, "signal", check)))
    clk = str(need(params, "clock", check))
    inst = f"chk_{check}"
    verilog = (f"  ofcdc_gray #(.W({width})) {inst} (.clk({ctx.clock(clk)}), "
               f".act({ctx.act(clk)}), .v({sig}));")
    return Instance(["ofcdc_gray.v"], verilog, [f"{inst}.p_gray"], [f"{inst}.c_change"])


@register("ring_step")
def ring_step(check: str, params: dict[str, Any], ctx: Context) -> Instance:
    """Check adjacent two-hot source coding and conditional left rotation."""
    sig, width = ctx.signal(str(need(params, "signal", check)))
    clock = str(need(params, "clock", check))
    if width < 4:
        raise TemplateError(f"check '{check}': ring width must be at least four")

    def control(key):
        name, bits = ctx.signal(str(need(params, key, check)))
        active = params.get(key + "_active", "high")
        if bits != 1 or active not in ("high", "low"):
            raise TemplateError(f"check '{check}': invalid {key} or polarity")
        return ("!" if active == "low" else "") + name

    advance = control("advance")
    reset = control("reset")
    inst = f"chk_{check}"
    verilog = (f"  ofcdc_ring_step #(.W({width})) {inst} (.clk({ctx.clock(clock)}), "
               f".act({ctx.act(clock)} && !({reset})), .advance({advance}), .state({sig}));")
    return Instance(["ofcdc_ring_step.v"], verilog, [f"{inst}.p_code", f"{inst}.p_step"],
                    [f"{inst}.c_hold", f"{inst}.c_move"])
