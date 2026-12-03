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

CHILD_PATH = Path(__file__).with_name("sandbox_child.py")
DEFAULT_IMAGE = os.getenv("DLOG_SANDBOX_IMAGE", "python:3.11-slim")


class SandboxUnavailable(RuntimeError):
    pass


def _sandbox_command(directory: Path, container_name: str, memory_mb: int) -> list[str]:
    docker = shutil.which("docker")
    if docker is None:
        raise SandboxUnavailable("Docker is required; install it or explicitly use --unsafe-subprocess")
    return [
        docker,
        "run",
        "--rm",
        "--name",
        container_name,
        "--network",
        "none",
        "--read-only",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges",
        "--user",
        "65534:65534",
        "--pids-limit",
        "64",
        "--memory",
        f"{memory_mb}m",
        "--memory-swap",
        f"{memory_mb}m",
        "--cpus",
        "1",
        "--tmpfs",
        "/tmp:rw,noexec,nosuid,size=16m",
        "--volume",
        f"{CHILD_PATH}:/child.py:ro",
        "--volume",
        f"{directory / 'solver.py'}:/solver.py:ro",
        "--volume",
        f"{directory / 'cases.json'}:/cases.json:ro",
        DEFAULT_IMAGE,
        "python",
        "-I",
        "-B",
        "/child.py",
        "/solver.py",
        "/cases.json",
    ]


def run_solver(
    source: str,
    cases: list[dict[str, Any]],
    *,
    sandbox: bool = True,
    timeout: float = 60,
    memory_mb: int = 256,
    repeats: int = 3,
) -> dict[str, Any]:
    if len(source.encode()) > 65536:
        return {"ok": False, "error": "solver source exceeds 65,536 bytes"}
    with tempfile.TemporaryDirectory(prefix="dlog-eval-") as temporary:
        directory = Path(temporary)
        (directory / "solver.py").write_text(source)
        (directory / "cases.json").write_text(json.dumps(cases))
        arguments = [str(repeats), str(memory_mb), str(max(1, int(timeout)))]
        container_name = "dlog-eval-" + uuid.uuid4().hex
        if sandbox:
            command = _sandbox_command(directory, container_name, memory_mb) + arguments
        else:
            command = [
                sys.executable,
                "-I",
                "-B",
                str(CHILD_PATH),
                str(directory / "solver.py"),
                str(directory / "cases.json"),
                *arguments,
            ]
        environment = {"PATH": "/usr/bin:/bin", "PYTHONHASHSEED": "0"} if not sandbox else None
        try:
            process = subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=timeout,
                env=environment,
                check=False,
            )
        except subprocess.TimeoutExpired:
            if sandbox:
                subprocess.run(["docker", "rm", "-f", container_name], capture_output=True, timeout=10)
            return {"ok": False, "error": f"evaluation exceeded {timeout:g}s"}
        except OSError as error:
            return {"ok": False, "error": f"could not start evaluator: {error}"}
    if len(process.stdout) > 1024 * 1024 or len(process.stderr) > 65536:
        return {"ok": False, "error": "evaluator output limit exceeded"}
    try:
        result = json.loads(process.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        detail = process.stderr.strip()[-1500:] or process.stdout.strip()[-1500:]
        return {"ok": False, "error": f"evaluator failed: {detail or 'no output'}"}
    if process.returncode != 0 and result.get("ok"):
        return {"ok": False, "error": "evaluator exited unsuccessfully"}
    return result


def compare_solvers(
    parent_source: str,
    candidate_source: str,
    cases: list[dict[str, Any]],
    *,
    sandbox: bool = True,
    timeout: float = 60,
    memory_mb: int = 256,
    repeats: int = 3,
) -> tuple[dict[str, Any], dict[str, Any]]:
    parent = run_solver(
        parent_source, cases, sandbox=sandbox, timeout=timeout, memory_mb=memory_mb, repeats=repeats
    )
    if not parent.get("ok"):
        return {}, {"ok": False, "error": f"parent evaluation failed: {parent.get('error', 'unknown error')}"}
    candidate = run_solver(
        candidate_source, cases, sandbox=sandbox, timeout=timeout, memory_mb=memory_mb, repeats=repeats
    )
    if not candidate.get("ok"):
        return {}, candidate
    metrics = {
        "correct": candidate["correct"],
        "total": candidate["total"],
        "all_correct": candidate["all_correct"],
        "candidate_median_ms": candidate["median_ms"],
        "parent_median_ms": parent["median_ms"],
        "speedup": parent["median_ms"] / candidate["median_ms"] if candidate["median_ms"] > 0 else 0,
        "candidate_total_ms": candidate["total_ms"],
        "parent_total_ms": parent["total_ms"],
        "repeats": repeats,
        "cases": candidate["cases"],
    }
    return metrics, candidate
