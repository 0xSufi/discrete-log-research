#!/usr/bin/env python3
"""Compare rho-v1 solvers by mean group operations with 95% confidence intervals.

Usage: rho_benchmark.py [--label L] [--groups G] [--targets T] [--server URL] SOLVER...
SOLVER is a path to a solver file, a packaged name (baseline_rho, bsgs_generic), or
``exp:<id>`` for a rho experiment stored on the coordinator (--server).
All solvers run on the same deterministic cases (label L); the first solver is the reference
for the ratio CIs.
"""
from __future__ import annotations

import argparse
import json
import math
import urllib.request
from importlib.resources import files
from pathlib import Path

from dlog_rho.groups import make_cases
from dlog_rho.runner import run_generic
from dlog_rho.stats import mean_ci, ratio_ci


def load(spec: str, server: str) -> tuple[str, str]:
    if spec.startswith("exp:"):
        item = json.load(urllib.request.urlopen(f"{server}/api/rho/experiments/{spec[4:]}"))
        return f"#{item['id']} {item['description'][:60]}", item["source"]
    if Path(spec).exists():
        return spec, Path(spec).read_text()
    return spec, files("dlog_rho.solvers").joinpath(spec + ".py").read_text()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("solvers", nargs="+")
    parser.add_argument("--label", default="report-v1")
    parser.add_argument("--bits", type=int, default=40)
    parser.add_argument("--groups", type=int, default=6)
    parser.add_argument("--targets", type=int, default=16)
    parser.add_argument("--server", default="http://127.0.0.1:8010")
    parser.add_argument("--sandbox", action="store_true", help="run inside Docker (default: subprocess)")
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    cases = make_cases(args.label, bits=args.bits, groups=args.groups, targets=args.targets)
    expected = sum(math.sqrt(math.pi * c["q"] / 2) for c in cases) / len(cases)
    print(f"{len(cases)} cases, {args.bits}-bit safe-prime subgroups, label {args.label!r}; "
          f"mean sqrt(pi q / 2) = {expected:,.0f}")
    rows = []
    reference = None
    for spec in args.solvers:
        name, source = load(spec, args.server)
        result = run_generic(source, cases, sandbox=args.sandbox, timeout=3600)
        if not result.get("ok"):
            print(f"{name}: FAILED {result.get('error')}")
            continue
        ops = [float(c["ops"]) for c in result["cases"]]
        ms = [float(c["ms"]) for c in result["cases"]]
        mean, low, high = mean_ci(ops)
        row = {"solver": name, "correct": result["correct"], "total": result["total"], "mean_ops": mean,
               "ops_ci95": [low, high], "mean_ms": sum(ms) / len(ms), "ops_over_sqrt": mean / expected}
        if reference is None:
            reference = ops
        else:
            stats = ratio_ci(reference, ops)
            row["ratio_vs_first"] = [stats["ratio"], stats["ci_low"], stats["ci_high"]]
        rows.append(row)
        ratio = row.get("ratio_vs_first")
        print(f"{name:<62} {row['correct']}/{row['total']} correct  mean ops {mean:>11,.0f} "
              f"[{low:,.0f}, {high:,.0f}]  = {row['ops_over_sqrt']:.2f}·sqrt(pi q/2)  {row['mean_ms']:.0f} ms"
              + (f"  ratio vs first {ratio[0]:.3f} [{ratio[1]:.3f}, {ratio[2]:.3f}]" if ratio else ""))
    if args.json:
        args.json.write_text(json.dumps({"cases": len(cases), "bits": args.bits, "label": args.label,
                                         "rows": rows}, indent=1))


if __name__ == "__main__":
    main()
