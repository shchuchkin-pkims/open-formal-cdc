# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
"""open-formal-cdc command line."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from . import __version__
from .config import ConfigError, load_config
from .executor import make_executor
from .flow import FlowError, run
from .report import text


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="open-formal-cdc",
                                 description="Formal verification of clock domain crossings")
    ap.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = ap.add_subparsers(dest="cmd")
    r = sub.add_parser("run", help="run the checks from a configuration file")
    r.add_argument("config", type=Path)
    r.add_argument("-o", "--out", type=Path,
                   help="output directory (default: build/<name> next to the configuration)")
    r.add_argument("-x", "--executor", default=os.environ.get("OFCDC_EXECUTOR", "local"),
                   help="local or ssh:user@host[:keyfile] (environment variable OFCDC_EXECUTOR)")
    r.add_argument("-j", "--parallel", type=int, default=8, help="SBY jobs in parallel")
    r.add_argument("--check", action="append", help="run only this check (repeatable)")
    r.add_argument("--models", help="comma-separated time models: ticks,clk2ff")
    g = sub.add_parser("cegar", help="refine explicit cut nets and confirm results on the full model")
    g.add_argument("config", type=Path)
    g.add_argument("-o", "--out", type=Path)
    g.add_argument("-x", "--executor", default=os.environ.get("OFCDC_EXECUTOR", "local"))
    g.add_argument("-j", "--parallel", type=int, default=8)
    g.add_argument("--check", action="append", required=True,
                   help="check with cuts or automatic en_stable/gray focus (exactly one)")
    g.add_argument("--models", help="comma-separated time models: ticks,clk2ff")
    g.add_argument("--rounds", type=int, default=6, help="maximum refinement runs before the full model")
    b = sub.add_parser("ablate", help="measure whether each assumption is necessary")
    b.add_argument("config", type=Path)
    b.add_argument("-o", "--out", type=Path)
    b.add_argument("-x", "--executor", default=os.environ.get("OFCDC_EXECUTOR", "local"))
    b.add_argument("-j", "--parallel", type=int, default=8)
    b.add_argument("--check", action="append", help="run only this check (repeatable)")
    b.add_argument("--models", help="comma-separated time models: ticks,clk2ff")
    i = sub.add_parser("infer", help="infer and formally filter environment assumptions")
    i.add_argument("config", type=Path)
    i.add_argument("-o", "--out", type=Path)
    i.add_argument("-x", "--executor", default=os.environ.get("OFCDC_EXECUTOR", "local"))
    i.add_argument("-j", "--parallel", type=int, default=8)
    i.add_argument("--check", action="append", required=True, help="check to analyze (exactly one)")
    i.add_argument("--models", help="comma-separated time models: ticks,clk2ff")
    i.add_argument("--max-limit", type=int, default=10, help="maximum distinct counterexamples")
    i.add_argument("--common-threshold", type=float, default=1.0,
                   help="fraction of counterexamples that must contain a candidate")
    a = sub.add_parser("analyze", help="structural analysis only: crossings and proposed checks")
    a.add_argument("config", type=Path)
    a.add_argument("-o", "--out", type=Path)
    a.add_argument("-x", "--executor", default=os.environ.get("OFCDC_EXECUTOR", "local"))
    t = sub.add_parser("trace", help="table of signal values per step from a VCD trace")
    t.add_argument("vcd", type=Path)
    t.add_argument("signals", nargs="*", help="signal names (full or last component); all if omitted")
    rep = sub.add_parser("report", help="write standalone HTML and SARIF from an existing results.json")
    rep.add_argument("results", type=Path)
    rep.add_argument("--html", type=Path, help="HTML output path")
    rep.add_argument("--sarif", type=Path, help="SARIF 2.1.0 output path")
    rep.add_argument("--from", dest="external", choices=("auto", "rtl-buddy", "icarium", "clockguard", "opencdc"),
                     help="import an external CDC report instead of Open Formal CDC results.json")
    rep.add_argument("--accellera", type=Path, help="export proof-backed Accellera Tcl attributes")
    rep.add_argument("--variant", help="variant for Accellera export (required when there are several)")
    cmp = sub.add_parser("compare", help="compare normalized OFCDC and Jasper results by fault ID")
    cmp.add_argument("suite", type=Path, help="fault-ledger YAML/JSON suite")
    cmp.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2],
                     help="repository root containing benchmarks/results")
    cmp.add_argument("--out", type=Path, required=True, help="comparison JSON output")
    cmp.add_argument("--html", type=Path, help="standalone comparison HTML")
    args = ap.parse_args(argv)
    if args.cmd == "compare":
        from .compare import TOOL_NAMES, write_comparison
        try:
            summary, paths = write_comparison(args.root, args.suite, args.out, args.html)
        except (OSError, ValueError, KeyError) as e:
            print(f"error: {e}", file=sys.stderr)
            return 2
        for group, v in summary["rtl_pairs"]["groups"].items():
            print(f"RTL pairs ({group}): OFCDC {v['ofcdc']}/{v['known']}, Jasper {v['jasper']}/{v['known']}")
        for key, reason in summary["rtl_pairs"]["excluded"].items():
            print(f"Excluded from RTL pairs: {key} ({reason})")
        print("Full suite including environment variants:")
        for tool, values in summary["totals"].items():
            print(f"{TOOL_NAMES[tool]}: {values['detected']}/{values['known']}, unscored={values['unscored']}")
        for path in paths:
            print(f"Comparison: {path}")
        return 0
    if args.cmd == "report":
        if not args.html and not args.sarif and not args.accellera:
            ap.error("report requires --html, --sarif and/or --accellera")
        from .reporting import write_reports
        try:
            paths = write_reports(args.results, args.html, args.sarif, args.external,
                                  args.accellera, args.variant)
        except (OSError, ValueError) as e:
            print(f"error: {e}", file=sys.stderr)
            return 2
        for path in paths:
            print(f"Report: {path}")
        return 0
    if args.cmd == "trace":
        from .vcdtab import table
        print(table(args.vcd, args.signals or None))
        return 0
    if args.cmd is None:
        ap.print_help()
        return 0
    if args.cmd == "analyze":
        return _analyze(args)
    try:
        cfg = load_config(args.config)
        if args.models:
            cfg.options.time_models = [m.strip() for m in args.models.split(",") if m.strip()]
        out = args.out or (cfg.path.parent / "build" / cfg.path.stem)
        if args.cmd == "infer":
            from .inference import infer
            reports = infer(cfg, out, make_executor(args.executor), args.parallel, args.check,
                            max_limit=args.max_limit, common_threshold=args.common_threshold,
                            log=lambda s: print(s, file=sys.stderr))
            for report in reports:
                candidates = [c for c in report["candidates"]
                              if c["status"] == "candidate" and c["quality"]]
                candidates.sort(key=lambda c: -(c["quality"] or 0))
                for candidate in candidates:
                    quality = "?" if candidate["quality"] is None else f"{candidate['quality']:.3f}"
                    print(f"{report['variant']}/{report['check']}: mu={quality} {candidate['expression']}")
            print(f"\nAssumptions: {out.resolve() / 'assumptions.yaml'}")
            print(f"Details:     {out.resolve() / 'assumptions.json'}")
            return 0
        if args.cmd == "cegar":
            from .cegar import cegar
            reports = cegar(cfg, out, make_executor(args.executor), args.parallel, args.check,
                            max_rounds=args.rounds, log=lambda s: print(s, file=sys.stderr))
            for r in reports:
                print(f"{r.variant}/{r.check}: {r.status}; abstract_cex={r.abstract_cex}; {r.detail}")
            print(f"\nCEGAR: {out.resolve() / 'cegar.json'}")
            return int(any(r.status in ("unknown", "error") for r in reports))
        if args.cmd == "ablate":
            from .ablate import ablate
            effects = ablate(cfg, out, make_executor(args.executor), args.parallel, args.check,
                             log=lambda s: print(s, file=sys.stderr))
            for e in effects:
                print(f"{e.assumption}: {e.classification}")
            print(f"\nAblation: {out.resolve() / 'ablation.json'}")
            return 0
        result = run(cfg, out, make_executor(args.executor), args.parallel, args.check,
                       log=lambda s: print(s, file=sys.stderr))
    except (ConfigError, FlowError, FileNotFoundError, KeyError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(text(result, cfg.options.time_models))
    print(f"\nResults: {out.resolve() / 'results.json'}\nModel:   {out.resolve() / 'cdc_model.json'}")
    if any(o.status in ("error", "model_mismatch") for o in result.outcomes):
        return 2
    return 1 if result.mismatches else 0


def _analyze(args) -> int:
    from .flow import frontend, structural
    from .report import structure_text
    try:
        cfg = load_config(args.config)
        out = args.out or (cfg.path.parent / "build" / cfg.path.stem)
        frontend(cfg, out, make_executor(args.executor), log=lambda s: print(s, file=sys.stderr))
        structures, crossings_v, checks_v, assumptions_v = structural(cfg, out.resolve(), cfg.variants)
    except (ConfigError, FlowError, FileNotFoundError, KeyError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    for v in cfg.variants:
        print(f"== variant {v.name}")
        print(structure_text(structures.get(v.name), checks_v[v.name], assumptions_v[v.name]))
    print(f"\nStructure: {out.resolve()}/<variant>/structure.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
