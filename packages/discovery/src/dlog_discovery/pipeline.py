"""End-to-end conjecture pipeline: propose → parse → falsify → Lean statement → prove → lake check."""
from __future__ import annotations

import json
import re
import time
from importlib.resources import files
from typing import Any

from .falsify import falsify
from .lean_gen import PORTFOLIO, lake_check, lean_supported, proof_is_admissible, render, statement, theorem_name
from .schema import ConjectureError, extract_json, validate

MAX_LLM_PROOF_ATTEMPTS = 2
PROVER_SYSTEM = ("You are a Lean 4 + Mathlib expert. Reply with only the tactic block that proves the theorem "
                 "(the text after `:= by`), no markdown, no explanation.")


def brief() -> str:
    return files("dlog_discovery").joinpath("brief.md").read_text()


def propose(model: Any, previous: list[str], temperature: float = 0.9) -> tuple[dict, str]:
    prior = "\n".join(f"- {title}" for title in previous[-40:]) or "- (none yet)"
    reply = model.chat("You are a research mathematician working on elliptic-curve discrete logarithms. "
                       "Reply with JSON only.", brief() + "\n\nPrevious conjectures:\n" + prior,
                       temperature=temperature)
    return extract_json(reply), reply


def _clean_tactic(text: str) -> str:
    text = re.sub(r"^```(?:lean4?|)\s*\n?|\n?```\s*$", "", text.strip(), flags=re.MULTILINE).strip()
    text = re.sub(r"^.*?:=\s*by\s*", "", text, count=1, flags=re.DOTALL) if ":= by" in text else text
    return "\n  ".join(line.strip() for line in text.splitlines() if line.strip())


def prove(conj: dict, model: Any | None, *, llm_attempts: int = MAX_LLM_PROOF_ATTEMPTS) -> dict:
    """LLM proof attempts (capped), then the built-in evaluation portfolio; every proof is lake-checked."""
    attempts: list[dict] = []
    stmt = statement(conj)
    if model is not None:
        for attempt in range(llm_attempts):
            prompt = (f"Prove this Lean 4 theorem. The functions are computable definitions over ℕ from "
                      f"`Semaev.Finite` (bit-mask arithmetic in F₂[α]/(f)); evaluation tactics such as `decide +kernel` "
                      f"or `native_decide` are allowed.\n\n"
                      f"theorem {theorem_name(conj)} :\n    {stmt} := by\n  ?\n\n"
                      + (f"Previous attempt failed with:\n{attempts[-1]['output'][-1500:]}\n" if attempts else ""))
            try:
                tactic = _clean_tactic(model.chat(PROVER_SYSTEM, prompt, temperature=0.3, max_tokens=2048))
            except Exception as error:  # noqa: BLE001
                attempts.append({"prover": "llm", "tactic": "", "ok": False, "output": f"LLM error: {error}"})
                continue
            problem = proof_is_admissible(tactic) if tactic else "empty proof"
            if problem:
                attempts.append({"prover": "llm", "tactic": tactic, "ok": False, "output": problem})
                continue
            text = render(conj, tactic)
            started = time.monotonic()
            check = lake_check(text, timeout=600)
            attempts.append({"prover": "llm", "tactic": tactic, "ok": check["ok"], "output": check["output"][-2000:],
                             "axioms": check["axioms"], "seconds": round(time.monotonic() - started, 1)})
            if check["ok"]:
                return {"proved": True, "proof_file": text, "check": check, "attempts": attempts}
    for tactic, timeout in PORTFOLIO:
        text = render(conj, tactic)
        started = time.monotonic()
        check = lake_check(text, timeout=timeout)
        attempts.append({"prover": "portfolio", "tactic": tactic, "ok": check["ok"], "output": check["output"][-2000:],
                         "axioms": check["axioms"], "seconds": round(time.monotonic() - started, 1)})
        if check["ok"]:
            return {"proved": True, "proof_file": text, "check": check, "attempts": attempts}
    return {"proved": False, "proof_file": None, "check": None, "attempts": attempts}


def run_conjecture(raw: Any, model: Any | None, *, seeds: tuple[int, ...] = (0, 1, 2),
                   falsify_budget: float = 120.0) -> dict:
    """Process one raw conjecture; returns a record ready for the coordinator."""
    record: dict[str, Any] = {"raw": raw, "seeds": list(seeds), "model": getattr(model, "model", None)}
    try:
        conj = validate(raw)
    except ConjectureError as error:
        record.update(status="invalid", error=str(error))
        return record
    record["conjecture"] = conj
    started = time.monotonic()
    result = falsify(conj, budget_seconds=falsify_budget)
    record["falsification"] = {**result, "seconds": round(time.monotonic() - started, 2)}
    if result["status"] == "falsified":
        record.update(status="falsified", counterexample=result["counterexample"])
        return record
    if not lean_supported(conj) or statement(conj) is None:
        record.update(status="survived", note="no Lean-evaluable instance (empirical quantity or n beyond Lean limit)")
        return record
    record["lean_statement"] = statement(conj)
    proof = prove(conj, model)
    record["proof_attempts"] = proof["attempts"]
    if proof["proved"]:
        record.update(status="proved", proof_file=proof["proof_file"], axioms=proof["check"]["axioms"],
                      uses_native=proof["check"]["uses_native"])
    else:
        record.update(status="open")
    return record


def summary_line(record: dict) -> str:
    conj = record.get("conjecture") or {}
    return f"[{record['status']}] {conj.get('title', record.get('error', '?'))}"


if __name__ == "__main__":  # pragma: no cover - manual smoke test
    print(json.dumps(run_conjecture({"title": "smoke", "quantity": "fb_size", "factor_base": {"kind": "lowdeg", "k": 3},
                                     "relation": "==", "rhs": {"expr": "pow2(k)"}, "n_range": [8, 9]}, None),
                     indent=1, default=str)[:3000])
