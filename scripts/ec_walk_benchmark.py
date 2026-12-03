#!/usr/bin/env python3
"""Compare curve walk solvers by group operations on a fixed step budget.

Usage: ec_walk_benchmark.py [--curve C] [--label L] [--targets T] [--sandbox] [--json PATH] SOLVER...
SOLVER is a path to a solver file or a packaged name (ec_baseline).  All solvers run on the
same deterministic self-generated challenges (label L, one curve); the first solver is the
reference for the ratio CIs.

A full solve of a registered-curve challenge (secp256k1, P-256/secp256r1, P-384/secp384r1) is
~2^128-2^192 group operations, so correctness is never
the metric.  Each solver walks a fixed step budget and returns (steps << 32) | dps as
telemetry; this script reports ops per step, steps per second, the distinguished-point rate
against its 2^-8 expectation, and each run's fraction of the expected full-solve work.  That
fraction measures how much *walking* was done, not progress toward solving anything.
"""
from __future__ import annotations

import argparse
import json
import math
from importlib.resources import files
from pathlib import Path

from dlog_rho.curves import get_curve
from dlog_rho.runner import run_generic
from dlog_rho.stats import mean_ci, ratio_ci


def load(spec: str) -> tuple[str, str]:
    if Path(spec).exists():
        return spec, Path(spec).read_text()
    return spec, files("dlog_rho.solvers").joinpath(spec + ".py").read_text()


def telemetry(case: dict) -> tuple[int, int]:
    value = int(case["answer"])
    return value >> 32, value & 0xFFFFFFFF


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("solvers", nargs="+")
    parser.add_argument("--curve", default="secp256k1", help="secp256k1, p256/secp256r1, p384/secp384r1")
    parser.add_argument("--label", default="report-ec-v1")
    parser.add_argument("--targets", type=int, default=4)
    parser.add_argument("--sandbox", action="store_true", help="run inside Docker (default: subprocess)")
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    curve = get_curve(args.curve)
    cases = curve.make_cases(args.label, targets=args.targets)
    expected = curve.expected_steps()
    print(f"{len(cases)} self-generated {curve.display} challenges, label {args.label!r}; "
          f"expected full-solve work sqrt(pi N / 2) ~ 2^{math.log2(expected):.1f}")
    rows = []
    reference = None
    for spec in args.solvers:
        name, source = load(spec)
        result = run_generic(source, cases, sandbox=args.sandbox, timeout=3600)
        if not result.get("ok"):
            print(f"{name}: FAILED {result.get('error')}")
            continue
        ops = [float(c["ops"]) for c in result["cases"]]
        ms = [float(c["ms"]) for c in result["cases"]]
        steps_dps = [telemetry(c) for c in result["cases"]]
        steps = sum(s for s, _ in steps_dps)
        dps = sum(d for _, d in steps_dps)
        if steps == 0:
            print(f"{name}: no walk telemetry in answers (expected (steps << 32) | dps)")
            continue
        if steps > sum(ops):
            print(f"{name}: claims {steps:,} steps with only {sum(ops):,.0f} oracle ops — rejected")
            continue
        mean, low, high = mean_ci(ops)
        total_ms = sum(ms)
        row = {"solver": name, "mean_ops": mean, "ops_ci95": [low, high],
               "ops_per_step": sum(ops) / steps, "steps": steps, "dps": dps,
               "dp_rate": dps / steps, "steps_per_s": steps / (total_ms / 1000) if total_ms else None,
               "fraction_of_expected": steps / expected}
        if reference is None:
            reference = ops
        else:
            stats = ratio_ci(reference, ops)
            row["ratio_vs_first"] = [stats["ratio"], stats["ci_low"], stats["ci_high"]]
        rows.append(row)
        ratio = row.get("ratio_vs_first")
        print(f"{name:<40} mean ops {mean:>9,.0f} [{low:,.0f}, {high:,.0f}]  "
              f"{row['ops_per_step']:.2f} ops/step  {row['steps_per_s']:,.0f} steps/s  "
              f"DP rate 2^{math.log2(row['dp_rate']):.2f} (expect 2^-8)"
              + (f"  ratio vs first {ratio[0]:.3f} [{ratio[1]:.3f}, {ratio[2]:.3f}]" if ratio else ""))
        print(f"{'':<40} walked {steps:,} steps = {row['fraction_of_expected']:.2e} of expected "
              f"full-solve work (walk quality metric, not solving progress)")
    if args.json:
        args.json.write_text(json.dumps({"cases": len(cases), "label": args.label, "rows": rows}, indent=1))


if __name__ == "__main__":
    main()
