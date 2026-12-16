#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compare two proof backends on one explicit event model. No CDC inference."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import run as runner
from open_formal_cdc.results import parse_task

EVENTS = """  // Each step selects the sender, the receiver, or both.
  wire send_tick = choose_send || ( !choose_recv );
  wire recv_tick = choose_recv;
  logic push;
  logic [7:0] payload;
  logic sampled;
  logic [7:0] previous;
  always_ff @( posedge step_clk ) begin
    if( rst ) begin
      push     <= 1'b0;
      payload  <= 8'b0;
      sampled  <= 1'b0;
      previous <= 8'b0;
    end else begin
      if( send_tick ) begin
        push    <= offer;
        payload <= data;
      end
      if( recv_tick ) begin
        sampled  <= 1'b1;
        previous <= word;
      end
    end
  end
  wire enabled = sampled && capture;
  wire changed = sampled && ( word != previous );
  wire correct = ( !enabled ) || ( !changed );
`ifdef JASPER
  p_word: assert property (@( posedge step_clk ) disable iff (rst)
                           correct);
  c_capture: cover property (@( posedge step_clk ) disable iff (rst)
                             enabled);
  c_change: cover property (@( posedge step_clk ) disable iff (rst)
                            changed);
`else
  reg first = 1'b1;
  always @( posedge step_clk ) begin
    first <= 1'b0;
    assume (rst == first);
    if( !rst ) begin
      p_word: assert (correct);
      c_capture: cover (enabled);
      c_change: cover (changed);
    end
  end
`endif
endmodule
"""

SBY = """[tasks]
prove
cover
[options]
prove: mode prove
cover: mode cover
cover: depth 30
timeout 60
[engines]
prove: abc pdr
cover: smtbmc boolector
[script]
read_verilog -sv -formal matched.sv
prep -top matched
[files]
matched.sv
"""

TCL = """clear -all
analyze -sv12 +define+JASPER matched.sv
elaborate -top matched
clock step_clk
reset rst
set_prove_time_limit 60s
set_prove_per_property_time_limit 30s
prove -all
report -summary -results -file summary.rpt -force
exit -force
"""


def transform(source):
    """Replace each of the two RTL edge events with its explicit enable."""
    head = source.index("module channel")
    ports = source.index("    input logic send_clk")
    end = source.index("    output logic")
    text = source[head:ports].replace("module channel", "module matched") + (
        "    input logic step_clk, rst, choose_send, choose_recv, offer,\n"
        "    input logic [7:0] data,\n") + source[end:]
    text = text.replace("    logic [7:0] word;", "    logic [7:0] word;\n"
                        "    wire send_tick;\n    wire recv_tick;\n"
                        "    logic push;\n    logic [7:0] payload;")
    for domain in ("send", "recv"):
        before = (f"always_ff @(posedge {domain}_clk or negedge {domain}_rst_n)\n"
                  f"        if (!{domain}_rst_n) begin")
        if text.count(before) != 1:
            raise ValueError(domain)
        text = text.replace(before, "always_ff @(posedge step_clk)\n        if (rst) begin")
        text = text.replace("        end else begin", f"        end else if ({domain}_tick) begin", 1)
    if text.count("_tick) begin") != 2:
        raise ValueError(text)
    tail = EVENTS.replace("wire send_tick =", "assign send_tick =").replace(
        "wire recv_tick =", "assign recv_tick =").replace("  logic push;\n  logic [7:0] payload;\n", "")
    return text.split("endmodule")[0] + tail


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paired", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--smoke", action="store_true")
    args = parser.parse_args()
    args.out.mkdir(parents=True)
    rows = []
    for row in json.loads((args.paired / "pairs.json").read_text())[:2 if args.smoke else 8]:
        case = row["case"]
        path = (args.out / case).resolve()
        path.mkdir()
        rtl = (args.paired / case / "channel.sv").read_text()
        if row["rtl"] != digest(rtl):
            raise ValueError(case)
        text = transform(rtl)
        (path / "matched.sv").write_text(text)
        (path / "job.sby").write_text(SBY)
        (path / "proof.tcl").write_text(TCL)
        command = runner.commercial_command(runner.JASPER_MODULE, "jg -batch proof.tcl -proj project")
        rc, _ = runner.run_command(command, path, 110)
        summary = path / "summary.rpt"
        statuses = {}
        if summary.exists():
            for line in summary.read_text().splitlines():
                m = re.search(r"\[\d+\]\s+\S*?(p_word|c_change|c_capture)\s+(\S+)", line)
                if m:
                    if m[1] in statuses:
                        raise ValueError("duplicate FPV property")
                    statuses[m[1]] = m[2]
        (path / "run.log").rename(path / "jasper.log")
        oss_rc, _ = runner.run_command("sby -f -j 2 job.sby", path, 135)
        proof, cover = [parse_task(path / ("job_" + t)) for t in ("prove", "cover")]
        targets = sorted(n.split(".")[-1] for n, _ in cover.reached)
        expected = "cex" if case.endswith("_msb") else "proven"
        valid = (rc == 0 and statuses == dict(p_word=expected, c_capture="covered", c_change="covered")
                 and cover.status == "PASS" and targets == ["c_capture", "c_change"]
                 and ((expected == "proven" and proof.status == "PASS" and oss_rc == 0)
                      or (expected == "cex" and proof.status == "FAIL" and len(proof.failed) == 1
                          and proof.failed[0][0].endswith(".p_word") and len(proof.traces) == 1
                          and Path(proof.traces[0]).is_file())))
        rows.append(dict(case=case, source=row["rtl"], model=digest(text), fpv=statuses,
                         fpv_rc=rc, sby_rc=oss_rc, proof=proof.status, covers=targets,
                         failed=proof.failed, validated=valid))
        (args.out / "matched.json").write_text(json.dumps(rows, indent=2) + "\n")
        print(case, statuses, proof.status, targets, valid, flush=True)
    return int(not all(row["validated"] for row in rows))


if __name__ == "__main__":
    raise SystemExit(main())
