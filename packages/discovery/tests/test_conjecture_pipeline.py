"""Discovery loop: a known-false conjecture is falsified, a trivial true one is Lean-proved."""
import pytest

from conftest import HAVE_LEAN, register
from dlog_discovery.falsify import falsify
from dlog_discovery.pipeline import run_conjecture
from dlog_discovery.quantities import decomp2_count, fb_size
from dlog_discovery.schema import ConjectureError, validate

FALSE_CONJ = {  # "every x-coordinate decomposes over the paper's factor base" – false
    "title": "Every target decomposes over V = span(1..α^{k-1})",
    "statement": "For k = ceil(n/2), every z in F_{2^n} has S3(x1, x2, z) = 0 for some x1, x2 in V.",
    "quantity": "decomp2_count", "factor_base": {"kind": "lowdeg", "k": "ceil(n/2)"},
    "relation": "==", "rhs": {"expr": "pow2(n)"}, "n_range": [8, 10]}

TRUE_CONJ = {  # trivial: the low-degree factor base has 2^k elements
    "title": "The low-degree factor base has 2^k elements",
    "statement": "|span(1, α, α²)| = 8 in F_{2^8} and F_{2^9}.",
    "quantity": "fb_size", "factor_base": {"kind": "lowdeg", "k": 3},
    "relation": "==", "rhs": {"expr": "pow2(k)"}, "n_range": [8, 9]}


def test_schema_rejects_bad_input():
    with pytest.raises(ConjectureError):
        validate({"quantity": "nonsense", "relation": "==", "rhs": {"expr": "1"}})
    with pytest.raises(ConjectureError):
        validate({**FALSE_CONJ, "rhs": {"expr": "__import__('os')"}})
    with pytest.raises(ConjectureError):
        validate({**FALSE_CONJ, "n_range": [4, 30]})


def test_python_quantities_match_lean_reference_values():
    # values independently computed by `#eval` on Semaev.Finite (see lean/README.md)
    assert decomp2_count(8, {"kind": "lowdeg", "k": 3}) == 30
    assert fb_size(9, {"kind": "power_image", "k": 3, "exponent": 3}) == 8


def test_known_false_conjecture_is_falsified():
    result = falsify(validate(FALSE_CONJ))
    assert result["status"] == "falsified"
    cx = result["counterexample"]
    assert cx["n"] == 8 and cx["lhs"] < cx["rhs"] == 256


@pytest.mark.skipif(not HAVE_LEAN, reason="Lean toolchain / built lean/ project not available")
def test_trivial_true_statement_is_proved():
    record = run_conjecture(TRUE_CONJ, None)
    assert record["status"] == "proved", record.get("proof_attempts")
    assert "sorry" not in record["proof_file"]
    assert set(record["axioms"]) <= {"propext", "Classical.choice", "Quot.sound"}


@pytest.mark.skipif(not HAVE_LEAN, reason="Lean toolchain / built lean/ project not available")
def test_lean_rejects_a_false_statement():
    from dlog_discovery.lean_gen import lake_check, render

    wrong = validate({**TRUE_CONJ, "rhs": {"expr": "pow2(k) + 1"}})
    assert not lake_check(render(wrong, "decide +kernel"), timeout=300)["ok"]


def test_coordinator_rechecks_and_awards_points(app_client):
    headers = register(app_client, "alice", "w1")
    record = run_conjecture(FALSE_CONJ, None)
    response = app_client.post("/api/conjectures", json={**record, "model": "test"}, headers=headers)
    assert response.status_code == 201, response.text
    assert response.json()["status"] == "falsified" and response.json()["points"] > 0
    detail = app_client.get(f"/api/conjectures/{response.json()['id']}").json()
    assert detail["statement_latex"] and detail["statement_latex"].startswith(r"\forall\, n \in \{")
    # a forged counterexample is not accepted
    forged = {**record, "conjecture": None, "raw": {**FALSE_CONJ, "relation": "<="},
              "counterexample": record["counterexample"]}
    assert app_client.post("/api/conjectures", json=forged, headers=headers).json()["status"] == "open"
    # a survived-but-unproved conjecture earns nothing
    survived = app_client.post("/api/conjectures", headers=headers, json={
        "status": "survived", "raw": {**FALSE_CONJ, "relation": "<="}}).json()
    assert survived["points"] == 0
    if HAVE_LEAN:
        proved = run_conjecture(TRUE_CONJ, None)
        tactic = next(a["tactic"] for a in proved["proof_attempts"] if a["ok"])
        body = {"status": "proved", "raw": TRUE_CONJ, "proof_tactic": tactic}
        assert app_client.post("/api/conjectures", json=body, headers=headers).json()["status"] == "proved"
        cheat = {"status": "proved", "raw": TRUE_CONJ, "proof_tactic": "sorry"}
        assert app_client.post("/api/conjectures", json=cheat, headers=headers).json()["status"] == "open"
    listing = app_client.get("/api/conjectures").json()
    assert listing["counts"]["falsified"] == 1
    ranking = {row["handle"]: row for row in app_client.get("/api/dashboard").json()["contributors"]}
    assert ranking["alice"]["tracks"]["falsified"] == 1
