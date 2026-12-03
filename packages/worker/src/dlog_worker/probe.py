"""What a worker reports about itself: local hardware and the language model it talks to.

Everything is read openly from the machine or from the model endpoint and sent to the coordinator
for display on the contributor's profile. A field that cannot be read is left out rather than guessed.

Model size: OpenAI-compatible servers differ in what they expose:
  * llama.cpp ``/v1/models`` → ``meta.n_params`` (exact)
  * Ollama ``/api/show`` → ``details.parameter_size``, ``quantization_level``
  * vLLM ``/v1/models`` → ``root`` (the Hugging Face path, e.g. ``Qwen/Qwen3-32B``)
  * others (e.g. a plain gateway) → only id/name/context length
The worker uses the first that is available, then the model name, then ``--model-params``.
The LLM *host's* hardware is invisible through the API unless the endpoint runs on this machine,
so it is declared (``--llm-hardware``) and backed by a measured generation speed.
"""
from __future__ import annotations

import ipaddress
import os
import platform
import re
import shutil
import socket
import subprocess
import time
from typing import Any
from urllib.parse import urlparse

import httpx


def _run(cmd: list[str], timeout: float = 5.0) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def probe_hardware() -> dict[str, Any]:
    info: dict[str, Any] = {"os": platform.system(), "arch": platform.machine(), "cores": os.cpu_count()}
    cpu = ""
    try:
        with open("/proc/cpuinfo", encoding="utf-8") as handle:
            cpu = next((line.split(":", 1)[1].strip() for line in handle if line.startswith("model name")), "")
    except OSError:
        pass
    if not cpu and platform.system() == "Darwin":
        cpu = _run(["sysctl", "-n", "machdep.cpu.brand_string"]).strip()
    if not cpu and os.path.exists("/proc/device-tree/model"):
        try:
            cpu = open("/proc/device-tree/model", encoding="utf-8").read().strip("\x00\n ")
        except OSError:
            pass
    info["cpu"] = cpu or platform.processor() or None
    try:
        info["ram_gb"] = round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30)
    except (ValueError, OSError, AttributeError):
        if platform.system() == "Darwin":
            mem = _run(["sysctl", "-n", "hw.memsize"]).strip()
            info["ram_gb"] = round(int(mem) / 2**30) if mem.isdigit() else None
    gpus = []
    if shutil.which("nvidia-smi"):
        for line in _run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"]).splitlines():
            name, _, mem = line.partition(",")
            if name.strip():
                gpus.append({"name": name.strip(), "mem_gb": round(float(mem) / 1024) if mem.strip().replace(".", "").isdigit() else None})
    if not gpus and platform.system() == "Darwin" and platform.machine() == "arm64":
        gpus.append({"name": f"{info['cpu']} (integrated)", "mem_gb": None, "unified": True})
    info["gpus"] = gpus
    info["kind"] = hardware_kind(info)
    return info


def hardware_kind(info: dict[str, Any]) -> str:
    gpus = info.get("gpus") or []
    vram = sum(g.get("mem_gb") or 0 for g in gpus)
    if len(gpus) >= 4 or vram >= 160:
        return "gpu-cluster"
    if gpus and not gpus[0].get("unified"):
        return "gpu"
    if (info.get("cores") or 0) >= 16 or (info.get("ram_gb") or 0) >= 64:
        return "workstation"
    return "computer"


def _is_local(url: str) -> bool:
    host = urlparse(url).hostname or ""
    if host in ("localhost", socket.gethostname(), socket.getfqdn()):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _params_from_count(value: Any) -> float | None:
    try:
        return round(float(value) / 1e9, 2) if float(value) > 1e6 else None
    except (TypeError, ValueError):
        return None


def probe_model(base_url: str, model: str, api_key: str | None = None, *, declared_params: str | None = None,
                declared_host: str | None = None, benchmark: bool = True) -> dict[str, Any]:
    """Ask the endpoint about the model; measure tokens/s with one short completion."""
    from dlog_common.models import parse_params

    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    out: dict[str, Any] = {"id": model, "endpoint_kind": "openai-compatible"}
    params: float | None = None
    source = None
    with httpx.Client(timeout=15, headers=headers) as client:
        try:
            listing = client.get(base_url.rstrip("/") + "/models").json()
            entry = next((m for m in listing.get("data", []) if m.get("id") == model), None) or {}
        except (httpx.HTTPError, ValueError, AttributeError):
            entry = {}
        for key in ("name", "context_length", "owned_by", "root", "max_model_len"):
            if entry.get(key) is not None:
                out[key] = entry[key]
        meta = entry.get("meta") or {}
        if meta.get("n_params"):
            params, source, out["endpoint_kind"] = _params_from_count(meta["n_params"]), "endpoint", "llama.cpp"
        if params is None:  # Ollama exposes its native API next to /v1
            root = base_url.rstrip("/").removesuffix("/v1")
            try:
                show = client.post(root + "/api/show", json={"model": model})
                details = show.json().get("details", {}) if show.status_code == 200 else {}
            except (httpx.HTTPError, ValueError):
                details = {}
            if details.get("parameter_size"):
                params, source, out["endpoint_kind"] = parse_params(details["parameter_size"])["total"], "endpoint", "ollama"
                out["quantization"] = details.get("quantization_level")
                out["family"] = details.get("family")
        if params is None and entry.get("root"):
            params = parse_params(entry["root"])["total"]
            source = "endpoint" if params else None
            out["endpoint_kind"] = "vllm"
        if params is None:
            for text in (entry.get("name"), model):
                params = parse_params(text)["total"]
                if params:
                    source = "name"
                    break
        if params is None and declared_params:
            params, source = parse_params(declared_params)["total"], "declared"
        active = parse_params(declared_params)["active"] if declared_params else parse_params(model)["active"]
        out.update({"params": params, "active": active, "params_source": source})
        if benchmark:
            try:
                started = time.perf_counter()
                reply = client.post(base_url.rstrip("/") + "/chat/completions", json={
                    "model": model, "max_tokens": 64, "temperature": 0,
                    "chat_template_kwargs": {"enable_thinking": False},
                    "messages": [{"role": "user", "content": "Count from 1 to 40, separated by spaces."}]}).json()
                elapsed = time.perf_counter() - started
                tokens = (reply.get("usage") or {}).get("completion_tokens")
                if tokens:
                    out["tokens_per_s"] = round(tokens / elapsed, 1)
                    out["latency_s"] = round(elapsed, 2)
            except (httpx.HTTPError, ValueError):
                pass
    local = _is_local(base_url)
    out["host"] = {"local": local, "declared": declared_host,
                   "hardware": probe_hardware() if local else None}
    return out
