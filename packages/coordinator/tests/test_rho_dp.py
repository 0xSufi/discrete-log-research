"""rho-v1: generic-group oracle, verification statistics, and distributed DP collisions."""
import random
from importlib.resources import files

from conftest import register
from dlog_rho.distributed import run_walks
from dlog_rho.policy import check_generic_source
from dlog_rho.runner import run_generic
from dlog_rho.stats import ratio_ci


def test_policy_blocks_oracle_bypass():
    assert check_generic_source("def solve(G, g, h):\n    return G.mul.__closure__[0]\n")
    assert check_generic_source("import os\ndef solve(G, g, h):\n    return 0\n")
    assert check_generic_source("def solve(G, g, h):\n    return getattr(G, 'p')\n")
    assert not check_generic_source(files("dlog_rho.solvers").joinpath("baseline_rho.py").read_text())


def test_baseline_rho_counts_operations():
    from dlog_rho.groups import make_cases

    cases = make_cases("unit", bits=32, groups=1, targets=4)
    result = run_generic(files("dlog_rho.solvers").joinpath("baseline_rho.py").read_text(), cases,
                         sandbox=False, timeout=120)
    assert result["all_correct"]
    assert all(case["ops"] > 1000 for case in result["cases"])


def test_ratio_ci_brackets_ratio():
    rng = random.Random(1)
    parent = [rng.gauss(1000, 100) for _ in range(40)]
    candidate = [rng.gauss(500, 50) for _ in range(40)]
    stats = ratio_ci(parent, candidate)
    assert stats["ci_low"] < stats["ratio"] < stats["ci_high"]
    assert stats["ci_low"] > 1.8


def test_distributed_dp_collision_40_bit(app_client):
    admin = {"X-Admin-Key": "test-admin-key"}
    assert app_client.post("/api/rho/tasks", json={"bits": 40}).status_code == 403
    task = app_client.post("/api/rho/tasks", json={"bits": 40, "theta_bits": 8, "seed": 7}, headers=admin).json()
    p, q, g, h = (int(task[k]) for k in ("p", "q", "g", "h"))
    assert p.bit_length() == 40 and q == (p - 1) // 2
    workers = [register(app_client, "alice", "w1"), register(app_client, "bob", "w2")]
    # a forged point is rejected
    forged = app_client.post(f"/api/rho/tasks/{task['id']}/points", headers=workers[0],
                             json={"points": [[str(256), "1", "1"]], "steps": 0}).json()
    assert forged["rejected"] == 1
    solved = None
    for round_ in range(200):
        headers = workers[round_ % 2]
        job = app_client.post("/api/rho/claim", params={"kinds": "dp"}, headers=headers).json()["job"]
        if job is None:
            break
        assert job["kind"] == "dp-walk"
        # small batches so both workers take turns (one 0.5 s batch is already ~sqrt(pi q / 2) steps)
        points, steps = run_walks(job["payload"]["task"], seconds=0.5, max_points=150)
        result = app_client.post(f"/api/rho/tasks/{task['id']}/points", headers=headers,
                                 json={"points": points, "steps": steps}).json()
        assert result["rejected"] == 0
        if result["solved"]:
            solved = int(result["solution"])
            break
    assert solved is not None, "no collision within the round budget"
    assert pow(g, solved, p) == h
    listing = app_client.get("/api/rho/tasks").json()[0]
    assert listing["status"] == "solved" and len(listing["contributors"]) == 2
    assert app_client.post("/api/rho/claim", params={"kinds": "dp"}, headers=workers[0]).json()["job"] is None


def test_rho_verification_rule(app_client):
    """Acceptance needs ratio >= threshold and the 95% CI above 1, recomputed from per-case counts."""
    author, verifier = register(app_client, "alice", "a"), register(app_client, "bob", "b")
    job = app_client.post("/api/rho/claim", params={"kinds": "improve"}, headers=author).json()["job"]
    candidate = job["payload"]["parent_source"].replace("THETA_BITS = 8", "THETA_BITS = 6")
    done = app_client.post(f"/api/rho/jobs/{job['job_id']}/complete", headers=author,
                           json={"outcome": "completed", "description": "theta 2^-6", "source": candidate,
                                 "metrics": {}}).json()
    assert done["status"] == "pending"
    assert app_client.post("/api/rho/claim", params={"kinds": "verify"}, headers=author).json()["job"] is None
    vjob = app_client.post("/api/rho/claim", params={"kinds": "verify"}, headers=verifier).json()["job"]
    cases = vjob["payload"]["hidden_cases"]
    fake = [{"id": c["id"], "parent_ops": 1000 + i, "candidate_ops": 990 + i, "correct": True}
            for i, c in enumerate(cases)]
    verdict = app_client.post(f"/api/rho/jobs/{vjob['job_id']}/complete", headers=verifier,
                              json={"outcome": "completed", "metrics": {"cases": fake}}).json()
    assert verdict["status"] == "rejected"  # 1.01x is below the 1.03 threshold
