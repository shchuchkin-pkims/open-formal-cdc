# SPDX-License-Identifier: Apache-2.0
"""Compare selected checks in two provenance exports, independent of check names."""
import argparse
from collections import Counter
import json
from pathlib import Path

# Deliberately restrict renaming to known signal fields.
SIGNALS = {"hs_req": {"req", "ack"}, "toggle_consumed": {"req", "consumed"},
           "ring_step": {"signal", "advance", "reset"},
           "rv_repeat": {"valid", "ready", "data", "start", "mode_signal"},
           "consume_valid": {"consume", "valid"}, "en_stable": {"data", "enable", "word_select"}}


def inventory(document, aliases):
    result = Counter()
    for variant, record in document["variants"].items():
        for check in record["selected"]["checks"]:
            template = check["template"]
            params = dict(check["params"])
            for field in SIGNALS.get(template, ()):
                if field in params:
                    params[field] = aliases.get(params[field], params[field])
            if template in ("en_stable", "consume_valid"):
                if "enable_compare" in params:
                    term = dict(params["enable_compare"])
                    for key in ("counter", "limit"):
                        term[key] = aliases.get(term[key], term[key])
                    params["enable_compare"] = term
                if "enable_table" in params:
                    table = params["enable_table"]
                    params["enable_table"] = dict(table, controls=[aliases.get(k, k) for k in table["controls"]])
                terms = [dict(t, signal=aliases.get(t["signal"], t["signal"]))
                         for t in params.get("enable_terms", [])]
                params["enable_terms"] = sorted(terms, key=lambda t: (t["signal"], t["active"]))
                if template == "en_stable":
                    params.setdefault("enable_active", "high")
            result[variant, template, json.dumps(params, sort_keys=True)] += 1
    return result


def compare(reference, candidate, aliases=None):
    aliases = aliases or {}
    if len(set(aliases.values())) != len(aliases):
        raise ValueError("Signal renaming must be one-to-one")
    before, after = inventory(reference, aliases), inventory(candidate, {})

    def rows(delta):
        return [dict(variant=v, template=t, params=json.loads(p), count=count)
                for (v, t, p), count in sorted(delta.items())]

    return dict(retained=sum((before & after).values()),
                lost=rows(Counter({k: v for k, v in before.items() if k not in after})),
                removed=rows(before - after),
                added=rows(after - before),
                missing_variants=sorted(reference["variants"].keys() - candidate["variants"].keys()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--aliases", type=Path, help="JSON mapping old signal names to new ones")
    args = parser.parse_args()
    output = compare(json.loads(args.reference.read_text()), json.loads(args.candidate.read_text()),
                     json.loads(args.aliases.read_text()) if args.aliases else {})
    print(json.dumps(output, indent=2))
    return int(bool(output["removed"] or output["missing_variants"]))


if __name__ == "__main__":
    raise SystemExit(main())
