#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Compare the RTL with its flattened Yosys model using a fixed SPI write.
set -euo pipefail
tb="$(realpath "$(dirname "$0")/tb_rx.sv")"
original="$(realpath "${1:?expected the indexed run directory}")"
mutant="$(realpath "${2:?expected the mutation directory}")/concrete"

for case_dir in "$original" "$mutant"; do
  out="$case_dir/sim"
  mkdir -p "$out"
  args=()
  if [[ "$case_dir" == "$mutant" ]]; then args+=(+expect_loss); fi
  cd "$case_dir/base/rtl"
  iverilog -g2012 -gsupported-assertions -s tb_rx -o "$out/rtl.vvp" *.sv *.v "$tb" >"$out/iverilog.log" 2>&1
  vvp "$out/rtl.vvp" "${args[@]}" >"$out/rtl.log" 2>&1
  yosys -q -m slang -p "read_slang *.sv *.v --top axi_spi_slave; hierarchy -top axi_spi_slave; proc; flatten; opt_clean; techmap t:\$bwmux; opt_clean; write_verilog -noattr \"$out/net.v\"" >"$out/yosys.log" 2>&1
  iverilog -g2012 -s tb_rx -o "$out/net.vvp" "$out/net.v" "$tb" >"$out/iverilog-net.log" 2>&1
  vvp "$out/net.vvp" "${args[@]}" >"$out/net.log" 2>&1

  for mode in public net; do
    inputs=(--public-flat-rw *.sv *.v)
    if [[ "$mode" == net ]]; then inputs=("$out/net.v"); fi
    verilator -j 2 --binary --timing --top-module tb_rx -Wno-fatal -Wno-PINMISSING \
      --Mdir "$out/obj$mode" "${inputs[@]}" "$tb" >"$out/compile-$mode.log" 2>&1
    "$out/obj$mode/Vtb_rx" "${args[@]}" >"$out/verilator-$mode.log" 2>&1
  done
  for log in "$out"/{rtl,net,verilator-public,verilator-net}.log; do
    grep -H '^PASS transfers=8 ' "$log"
    diff -u <(grep '^transfer=' "$out/rtl.log") <(grep '^transfer=' "$log")
  done
done
