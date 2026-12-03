from __future__ import annotations

import ast
import re
from importlib.resources import files
from typing import Any

import httpx


def validate_solver_source(source: str) -> str:
    source = source.strip()
    match = re.fullmatch(r"```(?:python)?\s*\n(.*?)\n```", source, re.DOTALL | re.IGNORECASE)
    if match:
        source = match.group(1).strip()
    if not source or len(source.encode()) > 65536:
        raise ValueError("solver source is empty or exceeds 65,536 bytes")
    tree = ast.parse(source)
    if not any(isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "solve" for node in tree.body):
        raise ValueError("response does not define a top-level solve function")
    compile(source, "solver.py", "exec")
    return source + "\n"


class OpenAIAgent:
    def __init__(self, base_url: str, model: str, api_key: str = "", timeout: float = 180):
        self.model = model
        self.endpoint = base_url.rstrip("/") + "/chat/completions"
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self.client = httpx.Client(timeout=timeout, headers=headers)

    def close(self) -> None:
        self.client.close()

    def propose(self, parent_source: str, brief: str, metrics: dict[str, Any] | None = None) -> tuple[str, str]:
        prompt = (
            f"{brief}\n\nParent solver:\n```python\n{parent_source}\n```\n\n"
            f"Most recent local measurements: {metrics or {}}\n\n"
            "Propose one experiment now. Output only the complete replacement Python source."
        )
        response = self.client.post(
            self.endpoint,
            json={
                "model": self.model,
                "messages": [
                    {"role": "system", "content": "You are an autonomous algorithms researcher. Return only valid Python."},
                    {"role": "user", "content": prompt},
                ],
                "temperature": 0.2,
            },
        )
        response.raise_for_status()
        payload = response.json()
        content = payload["choices"][0]["message"]["content"]
        if isinstance(content, list):
            content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
        if not isinstance(content, str):
            raise ValueError("model returned no text content")
        source = validate_solver_source(content)
        return source, f"LLM proposal from {self.model}"


class DeterministicAgent:
    def propose(self, parent_source: str, brief: str, metrics: dict[str, Any] | None = None) -> tuple[str, str]:
        source = files("dlog_worker").joinpath("reference_solver.py").read_text()
        return source, "Optimized BSGS with one precomputed giant-step inverse"
