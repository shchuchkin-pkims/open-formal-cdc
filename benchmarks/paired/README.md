# Paired CDC experiments

This suite tests one 8-bit toggle channel in twelve configurations. Each run uses a fresh directory. The two OFCDC modes, Jasper and OpenCDC see the same SystemVerilog bytes for each case. Parameters are materialized before invoking any tool. The [case table](results.csv) lists the source SHA-256, independent load identity, number of receiver bits with EN after Yosys opt_dff, OFCDC data verdicts, the native Jasper datapath property and violations, and the count of OpenCDC errors.

## Reproduction

Use the project virtual environment with PyYAML and a Yosys installation with slang, SBY, ABC and SMT solvers. Run from the repository root on the compute host.

```sh
export PYTHONPATH="$PWD/src"
python benchmarks/paired/run_pairs.py build/paired
python benchmarks/paired/check_load.py build/paired
python benchmarks/paired/verify.py build/paired --csv build/paired/table.csv
```

For native comparisons add `--jasper --opencdc /path/to/opencdc` to the first command. The flags are independent and optional. Jasper uses the directed Tcl runner, two clocks, initial resets and input rates. OpenCDC runs on the RTL with its default clock inference. An OpenCDC exit of 1 is accepted only for a complete JSON report with failed signoff. A local result directory contains native reports and paths. Do not publish it without reviewing its contents.

For a repeat using the same designs, pass the new output directory to the verifier and `--native-root earlier_directory` to compare with a previous run. The verifier requires the same RTL hashes and checks the previous per-model proof, cover, counterexample step and trace hashes. Identical witness bytes depend on the particular toolchain. If an engine returns another witness, inspect it before reporting repeatability.

## Scoring

- The primary contrast uses four control/mutant pairs. The mux, sum of products, XOR feedback and De Morgan implementations share the same source protocol. The fault toggles bit 7 on another push while the transaction is outstanding. Each pair requires proof with the named covers on its control, a failed assertion and a trace on its mutant in both time models. The verifier checks the bit difference directly in VCD.
- The early launch test uses a separate assertion on the previously consumed phase. A receiver phase is observable after the returning ACK chain disappears. This is a necessary safety check for this interface. It cannot establish bounded delivery or prove that ACK was returned.
- Split enable, swapped bits and synchronizer bypass are negative controls. The generator must decline an ordinary word-wide binding. A no_scheme result alone does not diagnose the root cause.
- The SAT experiment cuts FF outputs into independent inputs, exposes the D vector and proves equality to `(sync != seen) ? word : received` in the absence of reset. It does not depend on the OFCDC implementation of the enable. The EN count is a separate observation after synthesis. In particular the bypass has eight EN bits and fails the specified identity.

Jasper comparisons use the property `CDC_received_datapath_stable` and separately list all native violations. A dash indicates absence. OpenCDC signatures compare error rule, source and destination. These signatures do not have the semantics of a temporal proof. The four pairs are representations of one design, not independent projects.

## Other tests

| Purpose | Inputs | Runner |
|---|---|---|
| Directed root causes and controls | [19 variants](../suite.json) | [run.py](../run.py), [score.py](../score.py) |
| Paired structural and formal classification | [Pinned CRT reader](../../tests/external/crt.py) | [crt_pair.py](../paper/crt_pair.py) |
| External mutations | [Gray](../../tests/external/gray_transfer.py), [data](../../tests/external/hold_transfer.py) | Run each reader with its pinned cache and a new output directory |
| Array scaling and real IP | [RISC-V DMI and AXI SPI](../real_ip/README.md) | [large runner](../large/run.py) |

For an AXI SPI run that timed out with the configured rIC3 engine, run `python benchmarks/paired/retry_bmc.py benchmarks/large/build/axi_spi__base/ofcdc` once on a fresh result. The script adds a separate 80-step Boolector search. A bounded pass remains unknown. The original SBY files and verdicts are retained.
