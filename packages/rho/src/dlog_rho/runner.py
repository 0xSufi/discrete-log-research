"""Run rho-v1 candidates in the same Docker sandbox as the safe-prime track."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path
from typing import Any

from .policy import check_generic_source
from .stats import mean_ci, ratio_ci

CHILD_PATH = Path(__file__).with_name("child.py")
CURVES_PATH = Path(__file__).with_name("curves.py")
DEFAULT_IMAGE = os.getenv("DLOG_SANDBOX_IMAGE", "python:3.11-slim")


def _docker(directory: Path, name: str, memory_mb: int) -> list[str]:
    docker = shutil.which("docker")
    if docker is None:
        raise RuntimeError("Docker is required; install it or explicitly use --unsafe-subprocess")
    return [docker, "run", "--rm", "--name", name, "--network", "none", "--read-only", "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges", "--user", "65534:65534", "--pids-limit", "64",
            "--memory", f"{memory_mb}m", "--memory-swap", f"{memory_mb}m", "--cpus", "1",
            "--tmpfs", "/tmp:rw,noexec,nosuid,size=16m",
            "--volume", f"{CHILD_PATH}:/child.py:ro", "--volume", f"{CURVES_PATH}:/curves.py:ro",
            "--volume", f"{directory / 'solver.py'}:/solver.py:ro",
            "--volume", f"{directory / 'cases.json'}:/cases.json:ro",
            DEFAULT_IMAGE, "python", "-I", "-B", "/child.py", "/solver.py", "/cases.json"]


def run_generic(source: str, cases: list[dict], *, sandbox: bool = True, timeout: float = 600,
                memory_mb: int = 512) -> dict[str, Any]:
    problems = check_generic_source(source)
    if problems:
        return {"ok": False, "error": "policy: " + "; ".join(problems)}
    with tempfile.TemporaryDirectory(prefix="dlog-rho-") as temporary:
        directory = Path(temporary)
        (directory / "solver.py").write_text(source)
        (directory / "cases.json").write_text(json.dumps(cases))
        arguments = [str(memory_mb), str(int(timeout))]
        name = "dlog-rho-" + uuid.uuid4().hex
        if sandbox:
            command = _docker(directory, name, memory_mb) + arguments
        else:
            command = [sys.executable, "-I", "-B", str(CHILD_PATH), str(directory / "solver.py"),
                       str(directory / "cases.json"), *arguments]
        try:
            process = subprocess.run(command, capture_output=True, text=True, timeout=timeout,
                                     env={"PATH": "/usr/bin:/bin", "PYTHONHASHSEED": "0"} if not sandbox else None)
        except subprocess.TimeoutExpired:
            if sandbox:
                subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=10)
            return {"ok": False, "error": f"evaluation exceeded {timeout:g}s"}
    try:
        return json.loads(process.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"ok": False, "error": "evaluator failed: " + (process.stderr.strip()[-1500:] or "no output")}


def summarize(result: dict[str, Any]) -> dict[str, Any]:
    ops = [float(case["ops"]) for case in result["cases"]]
    ms = [float(case["ms"]) for case in result["cases"]]
    mean, low, high = mean_ci(ops)
    return {"mean_ops": mean, "ops_ci95": [low, high], "mean_ms": sum(ms) / len(ms),
            "correct": result["correct"], "total": result["total"], "all_correct": result["all_correct"]}


def walk_telemetry(case: dict[str, Any]) -> tuple[int, int]:
    """(steps, distinguished_points) from an EC case's answer, or (0, 0) if missing."""
    try:
        value = int(case["answer"])
    except (KeyError, TypeError, ValueError):
        return 0, 0
    return value >> 32, value & 0xFFFFFFFF


def compare_generic(parent: str, candidate: str, cases: list[dict], *, sandbox: bool = True,
                    timeout: float = 900) -> tuple[dict[str, Any], dict[str, Any]]:
    parent_run = run_generic(parent, cases, sandbox=sandbox, timeout=timeout)
    if not parent_run.get("ok"):
        return {}, {"ok": False, "error": "parent evaluation failed: " + parent_run.get("error", "?")}
    candidate_run = run_generic(candidate, cases, sandbox=sandbox, timeout=timeout)
    if not candidate_run.get("ok"):
        return {}, candidate_run
    is_ec = bool(cases) and cases[0].get("kind", "safe-prime") != "safe-prime"
    if is_ec:
        # curve cases: correctness is unattainable; compare ops per walked step instead
        case_rows = []
        parent_rate, candidate_rate = [], []
        for a, b in zip(parent_run["cases"], candidate_run["cases"]):
            p_steps, p_dps = walk_telemetry(a)
            c_steps, c_dps = walk_telemetry(b)
            row = {"id": a["id"], "parent_ops": a["ops"], "candidate_ops": b["ops"],
                   "parent_steps": p_steps, "candidate_steps": c_steps,
                   "parent_dps": p_dps, "candidate_dps": c_dps,
                   "parent_ms": a["ms"], "candidate_ms": b["ms"]}
            if p_steps > 0 and c_steps > 0:
                parent_rate.append(a["ops"] / p_steps)
                candidate_rate.append(b["ops"] / c_steps)
            case_rows.append(row)
        if len(parent_rate) < len(case_rows):
            return {}, {"ok": False, "error": "walk telemetry missing: solvers must return (steps << 32) | dps"}
        stats = ratio_ci(parent_rate, candidate_rate)
        metrics = {
            "suite_id": f"rho-ec-{cases[0]['kind']}",
            "metric": "group operations per walk step (95% CI)",
            "correct": 0, "total": len(case_rows), "all_correct": False,
            "parent": {"mean_ops_per_step": sum(parent_rate) / len(parent_rate)},
            "candidate": {"mean_ops_per_step": sum(candidate_rate) / len(candidate_rate)},
            "ops_ratio": stats["ratio"],
            "ops_ratio_ci95": [stats["ci_low"], stats["ci_high"]],
            "welch_df": stats["welch_df"],
            "cases": case_rows,
        }
        return metrics, candidate_run
    p_ops = [float(c["ops"]) for c in parent_run["cases"]]
    c_ops = [float(c["ops"]) for c in candidate_run["cases"]]
    stats = ratio_ci(p_ops, c_ops)
    metrics = {
        "suite_id": "rho-v1",
        "correct": candidate_run["correct"],
        "total": candidate_run["total"],
        "all_correct": candidate_run["all_correct"],
        "parent": summarize(parent_run),
        "candidate": summarize(candidate_run),
        "ops_ratio": stats["ratio"],
        "ops_ratio_ci95": [stats["ci_low"], stats["ci_high"]],
        "welch_df": stats["welch_df"],
        "cases": [{"id": a["id"], "parent_ops": a["ops"], "candidate_ops": b["ops"], "correct": b["correct"],
                   "parent_ms": a["ms"], "candidate_ms": b["ms"]}
                  for a, b in zip(parent_run["cases"], candidate_run["cases"])],
    }
    return metrics, candidate_run
