from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import resource
import statistics
import sys
import time
from pathlib import Path


class LimitedOutput(io.TextIOBase):
    def __init__(self, limit: int = 16384):
        self.remaining = limit

    def write(self, text: str) -> int:
        self.remaining -= len(text)
        if self.remaining < 0:
            raise RuntimeError("solver output limit exceeded")
        return len(text)


def check_answer(case: dict, answer: object) -> bool:
    if isinstance(answer, bool) or not isinstance(answer, int):
        return False
    return 0 <= answer < case["p"] - 1 and pow(case["g"], answer, case["p"]) == case["h"]


def emit(payload: dict) -> None:
    sys.__stdout__.write(json.dumps(payload, separators=(",", ":")) + "\n")


def main() -> None:
    solver_path, cases_path, repeat_text, memory_text, cpu_text = sys.argv[1:6]
    repeats = max(1, min(int(repeat_text), 9))
    memory_mb = max(64, min(int(memory_text), 4096))
    cpu_seconds = max(1, min(int(cpu_text), 300))
    memory_bytes = memory_mb * 1024 * 1024
    resource.setrlimit(resource.RLIMIT_AS, (memory_bytes, memory_bytes))
    resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds + 1))
    resource.setrlimit(resource.RLIMIT_FSIZE, (1024 * 1024, 1024 * 1024))
    resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))

    cases = json.loads(Path(cases_path).read_text())
    if not isinstance(cases, list) or not 1 <= len(cases) <= 40:
        raise ValueError("invalid benchmark case list")
    output = LimitedOutput()
    with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
        spec = importlib.util.spec_from_file_location("candidate_solver", solver_path)
        if spec is None or spec.loader is None:
            raise ImportError("could not load solver")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        solve = getattr(module, "solve")
        first = cases[0]
        warmup = solve(int(first["p"]), int(first["g"]), int(first["h"]))
        if not check_answer(first, warmup):
            raise ValueError("warmup returned an incorrect answer")

        details = []
        all_times = []
        correct = 0
        for case in cases:
            timings = []
            case_correct = True
            for _ in range(repeats):
                started = time.perf_counter_ns()
                answer = solve(int(case["p"]), int(case["g"]), int(case["h"]))
                elapsed_ms = (time.perf_counter_ns() - started) / 1_000_000
                if not check_answer(case, answer):
                    case_correct = False
                timings.append(elapsed_ms)
                all_times.append(elapsed_ms)
            correct += int(case_correct)
            details.append({"id": case["id"], "correct": case_correct, "median_ms": statistics.median(timings)})
    emit(
        {
            "ok": True,
            "correct": correct,
            "total": len(cases),
            "all_correct": correct == len(cases),
            "median_ms": statistics.median(all_times),
            "total_ms": sum(all_times) / repeats,
            "cases": details,
            "repeats": repeats,
        }
    )


if __name__ == "__main__":
    try:
        main()
    except BaseException as error:
        emit({"ok": False, "error": f"{type(error).__name__}: {error}"[:2000]})
        sys.exit(2)
