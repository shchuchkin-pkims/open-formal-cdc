"""Replay cdc_array output grouping on saved frontend graphs without changing RTL or verdicts."""
import argparse
import json
from pathlib import Path

from open_formal_cdc.config import load_config
from open_formal_cdc.structural import Graph, analyze, to_config


def inspect(out: Path, variant: str) -> dict:
    cfg = load_config(Path(__file__).resolve().parents[1] / "synthetic/ofcdc.yaml")
    raw = json.loads((out / variant / "frontend/netlist.json").read_text())
    graph = Graph.from_json(raw, cfg.design.top)

    def structure():
        return analyze(graph, cfg.clocks, cfg.inputs, {r.port for r in cfg.resets})

    original = structure()
    # Counterfactual at the graph boundary only. Net names, bit IDs and logic are preserved.
    for name, (direction, bits) in list(graph.ports.items()):
        if direction == "output" and len(bits) > 1:
            del graph.ports[name]
            for i, bit in enumerate(bits):
                key = f"{name}__observed_{i}"
                if key in graph.ports:
                    raise ValueError(key)
                graph.ports[key] = ("output", [bit])
    separate = structure()
    paths, checks, _ = to_config(original, {"a", "b"})
    paths2, checks2, _ = to_config(separate, {"a", "b"})
    if {x.name for x in paths} != {x.name for x in paths2}:
        raise ValueError("Port partition changed crossing identities")
    kept = {c.name: c for c in checks2}
    removed = [c for c in checks if c.name not in kept]
    if any(c.params.get("role") != "convergence" for c in removed):
        raise ValueError("Unexpected change in primary obligations")
    if {c.name: c for c in checks if c.name in kept} != kept:
        raise ValueError("Changed parameters or additional obligations")
    results = json.loads((out / "results.json").read_text())
    actual = {r["check"]: r["status"] for r in results["results"] if r["variant"] == variant}
    if set(actual) != {c.name for c in checks}:
        raise ValueError("Saved job list and replay differ")
    affected = {x.name for x in paths if any(c.name in x.checks for c in removed)}
    return {"variant": variant, "paths": len(paths), "affected": len(affected),
            "outputs": {g["at"]: g["output_relation"] for g in original.convergence if "output_relation" in g},
            "vector_groups": len(original.convergence), "partitioned_groups": len(separate.convergence),
            "removed_advisory": {c.name: actual[c.name] for c in removed},
            "retained_proven": sum(actual[n] == "proven" for n in kept), "retained": len(kept),
            "original_unresolved": sum(v["variant"] == variant and v["verdict"] == "unresolved"
                                       for v in results["crossings"])}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path, help="P0 scaling_v2/work directory")
    work = parser.parse_args().work
    rows = [dict(inspect(work / f"cdc_array__{v}" / f"run_{i}" / "ofcdc", v), repetition=i)
            for v in ("small", "base", "large") for i in range(1, 4)]
    print(json.dumps(rows, indent=2))
