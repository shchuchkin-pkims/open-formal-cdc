# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
"""T-HS: the handshake request changes only after the acknowledge caught up."""

from __future__ import annotations

from typing import Any

from . import Context, Instance, TemplateError, need, register


@register("rv_repeat")
def rv_repeat(check: str, params: dict[str, Any], ctx: Context) -> Instance:
    """Check a field across accepted transfers while a mode stays active."""
    clock = str(need(params, "clock", check))
    valid, vw = ctx.signal(str(need(params, "valid", check)))
    ready, rw = ctx.signal(str(need(params, "ready", check)))
    data, width = ctx.signal(str(need(params, "data", check)))
    start, sw = ctx.signal(str(need(params, "start", check)))
    mode, mw = ctx.signal(str(need(params, "mode_signal", check)))
    value = need(params, "mode_value", check)
    if (vw, rw, sw) != (1, 1, 1):
        raise TemplateError(f"check '{check}': valid, ready and start must be single bits")
    if type(value) is not int or not 0 <= value < (1 << mw):
        raise TemplateError(f"check '{check}': mode_value does not fit mode_signal")
    inst = f"chk_{check}"
    verilog = (f"  ofcdc_rv_repeat #(.WIDTH({width})) {inst} (\n"
               f"    .clk_i({ctx.clock(clock)}), .rst_i(!{ctx.act(clock)}),\n"
               f"    .start_i({start}), .repeat_i({mode} == {mw}'d{value}),\n"
               f"    .valid_i({valid}), .ready_i({ready}), .data_i({data}));")
    return Instance(["ofcdc_rv_repeat.v"], verilog, [f"{inst}.p_repeat"],
                    [f"{inst}.c_accept", f"{inst}.c_pair"])


@register("rv_hold")
def rv_hold(check: str, params: dict[str, Any], ctx: Context) -> Instance:
    """A valid offer must stay unchanged while the destination is stalled."""
    clock = str(need(params, "clock", check))
    valid, vw = ctx.signal(str(need(params, "valid", check)))
    ready, rw = ctx.signal(str(need(params, "ready", check)))
    data, width = ctx.signal(str(need(params, "data", check)))
    if vw != 1 or rw != 1:
        raise TemplateError(f"check '{check}': valid and ready must be single bits")
    inst = f"chk_{check}"
    verilog = (f"  ofcdc_rv_hold #(.WIDTH({width})) {inst} (\n"
               f"    .clk_i({ctx.clock(clock)}), .rst_i(!{ctx.act(clock)}),\n"
               f"    .valid_i({valid}), .ready_i({ready}), .data_i({data}));")
    return Instance(["ofcdc_rv_hold.v"], verilog, [f"{inst}.p_valid", f"{inst}.p_hold"],
                    [f"{inst}.c_stall", f"{inst}.c_resume"])


@register("hs_req")
def build(check: str, params: dict[str, Any], ctx: Context) -> Instance:
    """Parameters: req - request register; ack - acknowledge synchronized into the
    source domain; clock - source clock."""
    req, rw = ctx.signal(str(need(params, "req", check)))
    ack, aw = ctx.signal(str(need(params, "ack", check)))
    if rw != 1 or aw != 1:
        raise TemplateError(f"check '{check}': req and ack must be single bits")
    clk = str(need(params, "clock", check))
    inst = f"chk_{check}"
    verilog = (f"  ofcdc_hs_req {inst} (.clk({ctx.clock(clk)}), .act({ctx.act(clk)}), "
               f".req({req}), .ack_s({ack}));")
    return Instance(["ofcdc_hs_req.v"], verilog, [f"{inst}.p_req"], [f"{inst}.c_req"])


@register("toggle_consumed")
def build_consumed(check: str, params: dict[str, Any], ctx: Context) -> Instance:
    """Same phase comparison as hs_req, against the receiver's stored phase.

    This necessary condition cannot establish the existence of a return path.
    """
    return build(check, {**params, "ack": need(params, "consumed", check)}, ctx)


@register("req_fall")
def build_req_fall(check: str, params: dict[str, Any], ctx: Context) -> Instance:
    """GenBuf R0.4: an acknowledge clears the request on the next clock edge."""
    req, rw = ctx.signal(str(need(params, "req", check)))
    ack, aw = ctx.signal(str(need(params, "ack", check)))
    if rw != 1 or aw != 1:
        raise TemplateError(f"check '{check}': req and ack must be single bits")
    clk = str(need(params, "clock", check))
    inst = f"chk_{check}"
    verilog = (f"  ofcdc_req_fall {inst} (.clk({ctx.clock(clk)}), .act({ctx.act(clk)}), "
               f".req({req}), .ack_s({ack}));")
    return Instance(["ofcdc_req_fall.v"], verilog, [f"{inst}.p_fall"],
                    [f"{inst}.c_ack", f"{inst}.c_req"])
