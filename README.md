# Open Formal CDC

**Open-source structural and formal verification of clock-domain crossings in SystemVerilog RTL.**

[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
[![Project status](https://img.shields.io/badge/status-research%20prototype-orange.svg)](#project-status)

Open Formal CDC finds clock-domain crossings, recognizes synchronization schemes, generates formal properties, and proves them with **Yosys** and **SymbiYosys**. The report records the failing assertion, its step and the VCD trace when the solver supplies one.

It is designed for open-source ASIC/FPGA verification flows, CDC research, and regression testing of RTL blocks.

<p align="center">
  <img src="docs/assets/cdc-hazards.svg" alt="CDC hazards checked by Open Formal CDC" width="800">
</p>

## What it detects

- **Unsynchronized crossings** and incomplete or incorrectly connected synchronizer chains.
- **Unsafe multi-bit transfers**, including non-Gray source transitions and independently synchronized bus bits.
- **Handshake and enable violations**, such as data changing while the destination is allowed to capture it.
- **Asynchronous FIFO errors** including overflow, underflow and incorrect data, even while the opposite endpoint is in reset.
- **Single-entry channel failures** such as repeating a previous word even though the bus was stable at every capture.
- **Pulse, glitch, divergence, and reconvergence risks**, including combinational logic before a synchronizer.
- **Selected metastability and reset-domain failures**, using an explicit old-or-new-value metastability model.

Formal checks can run in two independent time models: a compact tick-based model and `clk2fflogic`. YAML/SDC assumptions constrain clocks, resets, and inputs; internal assumptions can have formal checker twins. For under-constrained properties, `open-formal-cdc infer` mines protocol assumptions from justified counterexamples with stuttering-aware blocking and applies Plassan's eight filters. It currently supports `en_stable`, `gray`, `hs_req`, and `req_fall`; inferred assumptions are reported for user review, never accepted automatically.

## How it works

```mermaid
flowchart LR
    A["SystemVerilog RTL"] --> B["Yosys + yosys-slang"]
    C["YAML / SDC constraints"] --> D["Structural CDC analysis"]
    B --> D
    D --> E["Scheme-specific property templates"]
    E --> F["SymbiYosys<br/>ABC PDR / SMT-BMC"]
    F --> G["Proofs and VCD counterexamples"]
    F --> H["Text and JSON reports"]
```

The Python and Verilog property templates are part of the repository, so checks can be inspected, extended, and reproduced without a commercial formal-verification license.

## Quick start

### Requirements

- Linux, Python 3.12 or newer.
- A recent [OSS CAD Suite](https://github.com/YosysHQ/oss-cad-suite-build) with Yosys, the `slang` plugin, SymbiYosys, ABC and SMT solvers. The DMI experiments also use rIC3, Boolector, Verilator, a C++ compiler and Icarus Verilog.
- SSH and rsync only if jobs are executed on a remote machine.

From a project checkout:

```bash
python3 -m venv .venv
.venv/bin/pip install -e .
export PATH="/path/to/oss-cad-suite/bin:$PATH"

.venv/bin/open-formal-cdc run examples/gray_sync/ofcdc.yaml
```

The example checks a correct Gray-code synchronizer and two faulty variants. An abridged report looks like this:

```text
variant  check          template  ticks   clk2ff  outcome  expected
base     gray_u_tx_ptr  gray      proven  proven  proven   proven    ok
base     meta_u_tx_ptr  nonew     proven  proven  proven   proven    ok
binary   gray_u_tx_ptr  gray      cex@6   cex@7   cex      cex       ok
```

Results are written to `examples/gray_sync/build/ofcdc/`:

- `results.json`: check outcomes and counterexample depths;
- `cdc_model.json`: crossings, schemes, assumptions, and verdicts;
- `<variant>/jobs/`: generated SBY jobs and VCD traces.

Generate a standalone HTML report and SARIF without rerunning proofs:

```bash
.venv/bin/open-formal-cdc report examples/gray_sync/build/ofcdc/results.json \
  --html examples/gray_sync/build/ofcdc/report/index.html \
  --sarif examples/gray_sync/build/ofcdc/report/results.sarif
```

Proof-backed Accellera Tcl attributes can be exported with `--accellera <path> --variant <name>`; external reports and unverified assumptions are not treated as proofs.

External rtl-buddy, Icarium, clockguard, OpenCDC, and SARIF reports can be converted to the same HTML/SARIF views with `--from auto` or an explicit `--from <tool>`.

Compare normalized OFCDC and Jasper results by independent fault IDs with `open-formal-cdc compare benchmarks/suite.json --out build/comparison.json --html build/comparison.html`.

To run only structural analysis:

```bash
.venv/bin/open-formal-cdc analyze examples/glitch_conv/ofcdc.yaml
```

For your own RTL, copy an example from [`examples/`](examples/) and describe the top module, clocks, resets, and input domains in YAML. The full format is documented in [`docs/config.md`](docs/config.md). Remote execution is available with `-x ssh:user@host:~/.ssh/key`.

## Check a complete transaction

Run the [eight-bit channel](examples/one_slot/ofcdc.yaml) to see why stable data alone can miss a failed transfer.

```bash
.venv/bin/open-formal-cdc run examples/one_slot/ofcdc.yaml -j 2 -o build/one-slot
```

| Variant | Capture stability | Output held while stalled | Accepted words | Path |
|---|---|---|---|---|
| `base` | proven | proven | proven | safe |
| `stale` | proven | proven | counterexample | warning |

The receiver in `stale` skips alternate data loads while still acknowledging requests. The `fifo` template with `depth: 1` and `single_slot: true` compares each accepted output with its input. With `bind_paths: true`, a failure is reported on all matching fields without guessing which bit caused it. A one-sided reset preserves the strict FIFO history. Protocols allowing cancellation need a separate recovery check.

The [PULP DMI benchmark](benchmarks/real_ip/riscv_dmi/README.md) extends this example to a 41-bit request and a 34-bit response. The two experiments answer different questions.

| Experiment | Original RTL | Copy with a skipped load |
|---|---|---|
| [Formal checks](benchmarks/real_ip/riscv_dmi/bridge_current.json), joint startup and no later clear | 9/9 checks proven in each time model | All 7 local checks pass. Both word checks fail in each model |
| [Recovery simulations](benchmarks/real_ip/riscv_dmi/recovery.json), with and without clear or one-sided reset | 72/72 scenarios match the expected transfers | Both directions repeat a word in 72/72 scenarios |

Verilator on the source RTL and Icarus on the flattened Yosys netlist agreed on all 144 paired runs. These simulations cover selected periods, phases and reset timings. The injected change affects a shared receiver module and counts as a single mutation.

See the [validation report](docs/validation-dmi-bridge.md) for assumptions, coverage and the comparison with archived Jasper results on the full `dmi_jtag` top. The [AXI SPI experiments](benchmarks/real_ip/axi_spi/README.md) separately check FIFO contents, pointer sampling and address stability.

## Comparison with commercial CDC tools

| Aspect | Open Formal CDC | Cadence Jasper CDC |
|---|---|---|
| Distribution | Apache-2.0, open Python and Verilog sources | Commercial |
| Verification engine | Yosys, SymbiYosys, ABC and SMT solvers | Cadence static and formal engines |
| CDC workflow | Structural analysis plus generated formal checks | Integrated structural and formal CDC analysis |
| Customization | Editable templates, user checks, synchronizer-cell descriptions, YAML/SDC | Vendor features and user configuration |
| Current scope | Regression-tested CDC templates; selected reset and metastability checks; explicit-cut and property-directed CEGAR; advanced RDC/MSI work in progress | Mature commercial CDC/RDC and metastability solution |
| Typical use | Open flows, research, customization, CI | Cadence-based verification and signoff |

Open Formal CDC is a research prototype. The comparisons below describe the recorded check sets and environments. They do not establish signoff equivalence.

## Benchmarks

The [capture experiments](benchmarks/README.md#capture-experiments) test automatic property generation on eight public RTL projects. A separate driver compares Jasper FPV and SymbiYosys on a shared event model with an explicit stability requirement. The requirement observes the source word and capture condition, so it does not check the receiver's implementation or prove delivery.

For the [paired RTL experiment](benchmarks/paired/README.md) run the same eight-bit channel in four Boolean implementations with and without an MSB fault. The new options `functional_capture` and `toggle_checks` are opt-in. A SAT check of the next-state equation is separate from the temporal proof.

The [directed comparison](benchmarks/results/summary.md) scores **12 fault labels across 11 distinct RTL pairs**. The `glitch_conv/binary` pair has two labels. The environment-only case `async_fifo/read_reset` uses the same RTL as its control. Only the open runner allows a subsequent read reset.

| Fault labels for distinct RTL pairs | Open Formal CDC | Jasper CDC |
|---|---:|---:|
| Property violation | 6/6 | 6/6 |
| Functional category | 3/3 | 2/3 |
| Sufficient condition violated | 3/3 | 0/3 |

The [scoring rules](benchmarks/suite.json) accept different kinds of evidence. For two functional labels, Jasper CDC produced structural reconvergence warnings and Open Formal CDC produced counterexamples in a digital delay model. A sufficient-condition failure alone does not establish a functional defect. The historical totals below include the environment-only case.

The directed v2 suite contains 19 variants: 7 known-good controls and 12 faulty variants with 13 independent CDC/RDC faults. Both tools processed the same generated RTL in three fresh-directory runs. Each cell below shows **faults found; total median time for all variants of that design**.

| Design | Open Formal CDC | Jasper CDC |
|---|---:|---:|
| Gray-code synchronizer | **2/2; 2.14 s** | **2/2; 14.78 s** |
| Handshake data transfer | **1/1; 1.52 s** | **1/1; 9.86 s** |
| Asynchronous FIFO | **3/3; 31.33 s** | 1/3; 22.47 s |
| Pulse-width check | **1/1; 0.95 s** | **1/1; 9.76 s** |
| Glitch and reconvergence | **3/3; 1.54 s** | 0/3; 14.78 s |
| M5 shared-source reconvergence | **2/2; 2.74 s** | **2/2; 15.62 s** |
| Static configuration | **1/1; 0.79 s** | **1/1; 9.46 s** |
| **Overall** | **13/13; 41.01 s** | **8/13; 96.73 s** |

Measured with Open Formal CDC 0.0.1 and Jasper CDC 2019.06p001 on the same 16-core host. This is a comparison of automatic CDC flows, without hand-written design-specific SVA for the commercial tools. A warning present in both the good and faulty variants does not count as detection of the mutation. The detailed report preserves the exact evidence for every score.

The [detailed per-case results](benchmarks/results/summary.md) include the exact property or rule behind every score. See [benchmark methodology and reproduction commands](benchmarks/README.md). The M4 ablation reports `hazard_candidate` for both Gray and binary cases and `discharged` for the paired `00 <-> 11` case: `onechange` fails there, but M4 proves no function hazard. The Gray result is a function-hazard candidate under free clock relations, not a claim that Gray encoding itself is broken. Separately, the public `cdc-rdc-tests` run covers 213 directed cases, with 209 exact matches in 41 s.

### Larger designs

A separate seven-case suite compares larger synthetic and real-IP runs. Times below are from one recorded run per case.

| Case | Open Formal CDC | Jasper CDC |
|---|---:|---:|
| 64-channel CDC array | 14.84 s | 5.38 s |
| RISC-V JTAG debug transport | 42.86 s | 244.90 s |
| AXI SPI slave | 151.66 s | 125.02 s, protocol checks only |

For the two known synthetic mutations, Open Formal CDC detected **2/2** and Jasper **0/2**. Jasper's Gray signature also fails on the known-good array and therefore does not count as mutation detection. The real-IP cases have no reviewed fault ledger yet, so their reports are not presented as confirmed bug counts. AXI SPI uses `clk2fflogic` in Open Formal CDC; Jasper omits its unsupported conditional-waiver proof phase. The current large-suite total is 217.74 s. The rIC3 proof engine reduced AXI SPI unknown checks from two to one. An isolated CEGAR run confirmed an AXI SPI counterexample on the full model in 63 s. Reducing the standard large-run from eight to four parallel jobs resolved the remaining timeout: all 18 AXI SPI checks now produce counterexamples in 151.66 s. The parallel-8 result is preserved separately for comparison. A Boolector cover search at depth 100 closed all five RISC-V DMI checks on the full model, with data-change and capture witnesses at steps 60 and 63.

See the [full large-design results](benchmarks/large/results/summary.md) and [execution conditions](benchmarks/large/README.md).

[Real-IP configurations](benchmarks/real_ip/) cover a RISC-V JTAG debug transport and an AXI SPI slave with dual-clock FIFOs. A [scalable synthetic array](benchmarks/synthetic/) provides 4 to 64 channels and up to 128 crossings. Larger OpenTitan/PULP-based SoC designs remain future work.

### Plassan FIFO scaling

All **35/35** combinations of `DEPTH=3…9` and `DW=8…128` are proven with the same explicit `state` cut on `counter`, followed by full proofs and covers with no cuts. The sequential run takes 1218.89 s, with 9.94–112.97 s per case. The control model is inspired by Plassan's experiment and is not the original IBM RTL. See the [35-case summary](benchmarks/results/plassan_fifo_summary.md), [normalized results](benchmarks/results/plassan_fifo_results.json), and [reproduction instructions](benchmarks/README.md#8-plassan-fifo-scaling).

### OpenSPARC generated-clock modes

All **32/32** `DIV` modes of the public OpenSPARC T2 `ccu_divider` are elaborated with an unchanged divider and a minimal clock-consumer wrapper. Structural analysis recognizes one generated-clock source, assigns every flip-flop to domain `a`, and reports no crossings or domain warnings. The sequential run takes 69.51 s. This checks clock-mode recognition, not the division ratio or duty cycle. See the [mode summary](benchmarks/results/ccu_divider_summary.md) and [reproduction instructions](benchmarks/README.md#9-opensparc-generated-clock-modes).

### Public crux/OpenTitan cases

The pinned public crux suite finds **6/6 labeled root causes**: four in `small`, plus the OpenTitan-derived `hash_done` and `cnt_err` cases. All three targeted M4 checks produce function-hazard counterexamples, and the small Gray crossing is proven. The sequential run takes 80.66 s. Additional paths and protocol-dependent counterexamples are reported separately rather than hidden or counted as confirmed bugs. See the [case summary](benchmarks/results/crux_summary.md), [JSON results](benchmarks/results/crux_results.json), and [reproduction instructions](benchmarks/README.md#10-public-cruxopentitan-cases).

## Project status

The extended capture decoder passed **380 tests** on Python 3.12.3, Yosys 0.71+50 and SBY v0.71-7-gb21f778. This includes 309 unit tests and 71 flow tests. The initial benchmark runs used the earlier e348573 revision. The [peer-reset tests](tests/flow/test_fifo_peer_reset.py) exercise both FIFO monitors in both sampling modes. Eight legal schedules pass and twelve illegal schedules produce the expected assertion and a trace at step 8.

The [external validation log](docs/validation.md) records the separate CDC, RDC and clock-mux suites. Run both commands below to include the flow tests. They are skipped unless `OFCDC_EXECUTOR` is set.

```bash
.venv/bin/pip install -e '.[dev]'
.venv/bin/pytest -q tests/unit
OFCDC_EXECUTOR=local .venv/bin/pytest -q tests/flow
```

## Documentation

- [Architecture and correctness policy](docs/architecture.md)
- [YAML/SDC configuration and property templates](docs/config.md)
- [Development plan](docs/plan.md)
- [DMI transfer and reset experiments](benchmarks/real_ip/riscv_dmi/README.md)
- [Public benchmark results and reproduction commands](benchmarks/README.md)
- [Validation on external CDC/RDC cases](docs/validation.md)
- [Examples with correct and faulty RTL](examples/)

## License

Released under [Apache-2.0](LICENSE). Generated properties, SBY jobs, and reports are not restricted by the tool license. External contributions require a DCO `Signed-off-by` line.

Cadence and Jasper are trademarks of their respective owners.
