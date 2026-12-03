from __future__ import annotations

import argparse
import json
from pathlib import Path

from .experiment import Note7Experiment
from .plugins import Strategy, registry


def main() -> None:
    parser = argparse.ArgumentParser(description="Run exact binary-field Grobner/SAT experiments")
    parser.add_argument("--seed", type=int, default=150401175)
    parser.add_argument("--attempts", type=int, default=32)
    parser.add_argument("--degree", type=int, default=4)
    parser.add_argument("--term-order", default="graded-lex")
    parser.add_argument("--elimination", default="bitset-gf2")
    parser.add_argument("--nonlinear", default="minisat22")
    parser.add_argument("--scheduler", default="fixed-degree")
    parser.add_argument("--list-plugins", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.list_plugins:
        print(json.dumps(registry.available(), indent=2))
        return
    strategy = Strategy(args.degree, args.term_order, args.elimination, args.nonlinear, args.scheduler)
    result = Note7Experiment(args.seed, args.attempts, strategy=strategy).run()
    encoded = json.dumps(result, indent=2, sort_keys=True)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(encoded + "\n")
    print(encoded)
    if result["status"] != "certified-relation":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
