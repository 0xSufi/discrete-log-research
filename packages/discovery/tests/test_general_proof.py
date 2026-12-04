"""General-proof mode: universally quantified Lean statements, coordinator-rendered."""
import pytest

from conftest import HAVE_LEAN, register
from dlog_discovery.lean_gen import (general_statement, proof_is_admissible, render_general)
from dlog_discovery.schema import validate

F2N_GENERAL = {"quantity": "fb_size", "factor_base": {"kind": "lowdeg", "k": "ceil(n/2)"},
               "relation": "==", "rhs": {"expr": "pow2(ceil_div(n, 2))"}, "n_range": [8, 12]}
FP_GENERAL = {"quantity": "decomp2_count", "field": "Fp", "factor_base": {"kind": "interval", "k": 4},
              "relation": "==", "rhs": {"expr": "71"}, "n_range": [8, 8]}


def test_general_statement_shapes():
    stmt = general_statement(validate(F2N_GENERAL))
    assert stmt.startswith("∀ n : Nat, 8 ≤ n → n ≤ 12 →")
    assert "lowdegFB" in stmt and "modulusOf n" in stmt
    fp = general_statement(validate(FP_GENERAL))
    assert "primeOf n" in fp and "intervalFB" in fp
    # random factor bases have no parametric form
    random_spec = validate({"quantity": "fb_size", "factor_base": {"kind": "random", "k": 3},
                            "relation": "==", "rhs": {"expr": "8"}, "n_range": [8, 8]})
    assert general_statement(random_spec) is None
    # shifted bases must keep s + k - 1 < n over the whole range
    wide = validate({"quantity": "fb_size", "factor_base": {"kind": "shifted", "k": "n", "shift": 2},
                     "relation": "==", "rhs": {"expr": "pow2(n)"}, "n_range": [8, 8]})
    assert general_statement(wide) is None


def test_general_proof_tokens_admissible():
    assert proof_is_admissible("intro n h1 h2\n  interval_cases n <;> decide") is None
    # identifiers outside the bound-variable allowlist are still refused
    assert proof_is_admissible("exact evil_lemma") is not None
    assert proof_is_admissible("intro n\n  sorry") is not None


@pytest.mark.skipif(not HAVE_LEAN, reason="Lean toolchain / built lean/ project not available")
def test_general_proof_accepted_with_higher_tier(app_client):
    headers = register(app_client, "alice", "w1")
    body = {"status": "proved", "raw": F2N_GENERAL, "proof_scope": "general",
            "proof_tactic": "intro n h1 h2\n  interval_cases n <;> decide"}
    response = app_client.post("/api/conjectures", json=body, headers=headers).json()
    assert response["status"] == "proved", response
    assert response["points"] == 60
    detail = app_client.get(f"/api/conjectures/{response['id']}").json()
    assert detail["proof_scope"] == "general"
    assert detail["lean_statement"].startswith("∀ n : Nat")
    assert detail["server_note"].startswith("general (universally quantified) proof")
    assert all(a in {"propext", "Classical.choice", "Quot.sound"} or "native_decide" in a
               for a in detail["axioms"])
    listing = app_client.get("/api/conjectures").json()["conjectures"]
    assert next(c for c in listing if c["id"] == response["id"])["proof_scope"] == "general"


@pytest.mark.skipif(not HAVE_LEAN, reason="Lean toolchain / built lean/ project not available")
def test_general_proof_of_a_false_claim_fails(app_client):
    headers = register(app_client, "alice", "w1")
    false_spec = {**F2N_GENERAL, "rhs": {"expr": "pow2(ceil_div(n, 2)) + 1"}}
    body = {"status": "proved", "raw": false_spec, "proof_scope": "general",
            "proof_tactic": "intro n h1 h2\n  interval_cases n <;> decide"}
    response = app_client.post("/api/conjectures", json=body, headers=headers).json()
    assert response["status"] == "open"
    assert "lake check failed" in response["note"]


@pytest.mark.skipif(not HAVE_LEAN, reason="Lean toolchain / built lean/ project not available")
def test_general_fp_proof_accepted(app_client):
    headers = register(app_client, "alice", "w1")
    body = {"status": "proved", "raw": FP_GENERAL, "proof_scope": "general",
            "proof_tactic": "intro n h1 h2\n  interval_cases n <;> native_decide"}
    response = app_client.post("/api/conjectures", json=body, headers=headers).json()
    assert response["status"] == "proved" and response["points"] == 60
    detail = app_client.get(f"/api/conjectures/{response['id']}").json()
    assert "fpDecomp2Count" in detail["lean_statement"]
    assert "import Semaev.FiniteP" in detail["proof_file"]


def test_general_scope_with_unrenderable_spec_is_open(app_client):
    headers = register(app_client, "alice", "w1")
    body = {"status": "proved", "raw": {"quantity": "fb_size",
                                        "factor_base": {"kind": "random", "k": 3}, "relation": "==",
                                        "rhs": {"expr": "8"}, "n_range": [8, 8]},
            "proof_scope": "general", "proof_tactic": "intro n h1 h2\n  decide"}
    response = app_client.post("/api/conjectures", json=body, headers=headers).json()
    assert response["status"] == "open"
    assert "no general" in response["note"]
