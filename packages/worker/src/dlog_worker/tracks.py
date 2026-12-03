"""Worker modes for the discovery (conjecture) and rho-v1 tracks."""
from __future__ import annotations

import json
import re
from typing import Any

from dlog_discovery.pipeline import MAX_LLM_PROOF_ATTEMPTS, brief, prove, run_conjecture
from dlog_discovery.schema import ConjectureError, extract_json, validate
from dlog_rho.distributed import run_walks, run_walks_ec
from dlog_rho.policy import check_generic_source
from dlog_rho.runner import compare_generic


class ConjectureAgent:
    """Asks an LLM for one conjecture (JSON) given the coordinator's brief and previous titles."""

    def __init__(self, model: Any):
        self.model = model

    def propose(self, job: dict[str, Any], attempts: int = 2) -> tuple[Any, str]:
        """Ask for a conjecture; on a parse/schema error, ask once more with the validator's message."""
        prior = "\n".join(f"- {title}" for title in job.get("previous", [])[-40:]) or "- (none yet)"
        prompt = (job.get("brief") or brief()) + "\n\nPrevious conjectures:\n" + prior
        system = "You are a research mathematician working on elliptic-curve discrete logarithms. Reply with JSON only."
        raw: Any = None
        reply = ""
        for _ in range(attempts):
            reply = self.model.chat(system, prompt, temperature=0.9)
            try:
                raw = extract_json(reply)
                validate(raw)
                return raw, reply
            except ConjectureError as error:
                raw = raw if raw is not None else {"unparseable_reply": reply[:2000]}
                prompt += (f"\n\nYour previous reply was rejected: {error}. Reply again with one valid JSON object "
                           "(plain text, no LaTeX, integers where integers are required).")
        return raw, reply


def process_conjecture(job: dict[str, Any], agent: ConjectureAgent, prover_model: Any | None) -> dict[str, Any]:
    raw, _ = agent.propose(job)
    record = run_conjecture(raw, prover_model, seeds=tuple(job.get("seeds", (0, 1, 2))))
    tactic = None
    if record["status"] == "proved":
        tactic = next(a["tactic"] for a in reversed(record["proof_attempts"]) if a["ok"])
    return {"status": record["status"], "raw": raw, "conjecture": record.get("conjecture"),
            "counterexample": record.get("counterexample"), "falsification": record.get("falsification", {}),
            "proof_tactic": tactic, "proof_attempts": record.get("proof_attempts", []),
            "model": getattr(agent.model, "model", None), "seeds": record.get("seeds", [])}


RHO_SYSTEM = ("You are an expert in generic-group discrete logarithm algorithms. Return only a complete Python "
              "file defining solve(G, g, h). Start the file with a one-line comment '# idea: <what you changed>'.")


class RhoAgent:
    def __init__(self, model: Any, attempts: int = 2):
        self.model = model
        self.attempts = attempts

    def propose(self, payload: dict[str, Any]) -> tuple[str, str]:
        history = "\n".join(
            f"- #{h['id']} [{h['status']}] {h['description']} ratio={h['ops_ratio']} CI=({h['ci_low']}, {h['ci_high']})"
            for h in payload.get("history", [])) or "- none yet"
        prompt = (f"{payload['research_brief']}\n\nCurrent champion ({payload.get('parent_description', '')}):\n"
                  f"```python\n{payload['parent_source']}\n```\n\nChampion hidden-suite metrics: "
                  f"{json.dumps(payload.get('parent_metrics') or {})}\n\nPrevious experiments (avoid repeating):\n"
                  f"{history}\n\nPropose ONE concrete heuristic change and output the full file.")
        feedback = ""
        for _ in range(self.attempts):
            reply = self.model.chat(RHO_SYSTEM, prompt + feedback, temperature=0.8, max_tokens=6000)
            match = re.search(r"```(?:python)?\s*\n(.*?)```", reply, re.DOTALL)
            source = (match.group(1) if match else reply).strip() + "\n"
            problems = check_generic_source(source)
            if not problems:
                idea = re.search(r"#\s*idea:\s*(.+)", source)
                return source, (idea.group(1).strip() if idea else "LLM rho heuristic")[:300]
            feedback = "\n\nYour previous file was rejected by the static policy: " + "; ".join(problems)
        raise ValueError("candidate violates the generic-group policy: " + "; ".join(problems))


def process_rho(job: dict[str, Any], agent: RhoAgent | None, *, sandbox: bool, client: Any,
                dp_seconds: float = 20.0) -> dict[str, Any] | None:
    payload = job["payload"]
    if job["kind"] == "dp-walk":
        task = payload["task"]
        if task.get("kind", "safe-prime") != "safe-prime":
            points, steps = run_walks_ec(task, seconds=dp_seconds)
        else:
            points, steps = run_walks(task, seconds=dp_seconds)
        return {"dp": client.submit_points(task["id"], points, steps), "points": len(points), "steps": steps}
    if job["kind"] == "rho-verify":
        metrics, raw = compare_generic(payload["parent_source"], payload["candidate_source"], payload["hidden_cases"],
                                       sandbox=sandbox, timeout=1800)
        if not raw.get("ok"):
            return {"outcome": "failed", "metrics": {}, "error": raw.get("error", "verification failed")[:4000]}
        return {"outcome": "completed", "description": "Independent hidden rho-v1 verification", "metrics": metrics}
    try:
        if agent is None:
            raise ValueError("rho improvement jobs need an LLM (--no-llm workers only verify and walk)")
        source, description = agent.propose(payload)
        metrics, raw = compare_generic(payload["parent_source"], source, payload["public_cases"], sandbox=sandbox,
                                       timeout=900)
        metrics["model"] = getattr(agent.model, "model", "")
        if not raw.get("ok"):
            return {"outcome": "failed", "description": description, "source": source, "metrics": metrics,
                    "error": raw.get("error", "evaluation failed")[:4000]}
        if not metrics["all_correct"]:
            return {"outcome": "failed", "description": description, "source": source, "metrics": metrics,
                    "error": f"public evaluation passed {metrics['correct']}/{metrics['total']} cases"}
        return {"outcome": "completed", "description": description, "source": source, "metrics": metrics}
    except Exception as error:  # noqa: BLE001
        return {"outcome": "failed", "description": "rho proposal failed", "metrics": {},
                "error": f"{type(error).__name__}: {error}"[:4000]}


__all__ = ["ConjectureAgent", "RhoAgent", "process_conjecture", "process_rho", "prove", "MAX_LLM_PROOF_ATTEMPTS"]
