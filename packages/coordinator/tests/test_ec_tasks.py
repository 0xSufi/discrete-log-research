"""Coordinator side of the secp256k1 real-parameter track: tasks, points, walk tables."""
import hashlib

from conftest import register
from dlog_rho import secp256k1 as ec
from dlog_rho.distributed import run_walks_ec

ADMIN = {"X-Admin-Key": "test-admin-key"}


def _sampled(x: int) -> bool:
    return int.from_bytes(hashlib.sha256(str(x).encode()).digest()[:2], "big") % 32 == 0


def test_create_secp256k1_task(app_client):
    task = app_client.post("/api/rho/tasks", json={"kind": "secp256k1", "seed": 7}, headers=ADMIN).json()
    assert task["kind"] == "secp256k1" and task["bits"] == 256
    assert int(task["q"]) == ec.N and int(task["g"]) == ec.encode(ec.G)
    assert task["p"] == "0" and task["theta_bits"] == 16
    assert ec.decode(int(task["h"])) is not None  # a real curve point; the exponent is not stored
    listing = app_client.get("/api/rho/tasks").json()[0]
    assert listing["kind"] == "secp256k1"
    assert listing["expected_steps"] == round(ec.expected_steps())


def test_secp256k1_task_requires_no_bits_but_safe_prime_still_does(app_client):
    assert app_client.post("/api/rho/tasks", json={}, headers=ADMIN).status_code == 422
    assert app_client.post("/api/rho/tasks", json={"kind": "secp256k1", "bits": 64},
                           headers=ADMIN).status_code == 201  # bits ignored for EC


def test_secp256k1_walk_table_decodes(app_client):
    task = app_client.post("/api/rho/tasks", json={"kind": "secp256k1", "seed": 11}, headers=ADMIN).json()
    walk = app_client.get(f"/api/rho/tasks/{task['id']}/walk").json()
    assert walk["kind"] == "secp256k1" and walk["r"] == 32
    target = ec.decode(int(task["h"]))
    for a, b, entry in list(zip(walk["steps_a"], walk["steps_b"], walk["table"]))[:4]:
        expected = ec.add(ec.mul_scalar(int(a)), ec.mul_scalar(int(b), target))
        assert int(entry) == ec.encode(expected)


def test_secp256k1_points_accepted_and_duplicates_detected(app_client):
    admin_task = app_client.post("/api/rho/tasks", json={"kind": "secp256k1", "theta_bits": 4, "seed": 3},
                                 headers=ADMIN).json()
    worker = register(app_client, "alice", "ec-walker")
    points, steps = run_walks_ec(admin_task, seconds=1.0, max_points=25)
    assert points, "the walker found no distinguished points in 1 s"
    result = app_client.post(f"/api/rho/tasks/{admin_task['id']}/points", headers=worker,
                             json={"points": points, "steps": steps}).json()
    assert result["rejected"] == 0 and result["accepted"] == len(points)
    assert not result["solved"]
    again = app_client.post(f"/api/rho/tasks/{admin_task['id']}/points", headers=worker,
                            json={"points": points, "steps": 0}).json()
    assert again["duplicates"] == len(points) and again["accepted"] == 0
    listing = app_client.get("/api/rho/tasks").json()[0]
    assert listing["points_count"] == len(points) and listing["status"] == "open"


def test_secp256k1_forged_points_rejected(app_client):
    task = app_client.post("/api/rho/tasks", json={"kind": "secp256k1", "theta_bits": 2, "seed": 5},
                           headers=ADMIN).json()
    worker = register(app_client, "bob", "forger")
    # not a curve point at all: caught by the cheap decode check
    bad_encoding = 2 * 3  # x = 3 is not on the curve... ensure by decoding
    while True:
        try:
            ec.decode(bad_encoding)
            bad_encoding += 2
        except ValueError:
            break
    # a genuine curve point, distinguished, in the verified sample, but with wrong scalars
    forged = None
    k = 1
    while forged is None:
        x = ec.encode(ec.mul_scalar(k))
        if x & 3 == 0 and _sampled(x):
            forged = x
        k += 1
    result = app_client.post(f"/api/rho/tasks/{task['id']}/points", headers=worker,
                             json={"points": [[str(bad_encoding), "1", "1"], [str(forged), "1", "1"]],
                                   "steps": 100}).json()
    assert result["rejected"] == 2 and result["accepted"] == 0


def test_collision_solution_unit():
    """The collision algebra on known scalars: two representations of 6*G give the log of 5*G."""
    h = ec.encode(ec.mul_scalar(5))
    # 1*G + 1*H = 6*G and 6*G + 0*H = 6*G
    assert ec.collision_solution(1, 1, 6, 0, h) == 5
    assert ec.collision_solution(6, 0, 1, 1, h) == 5
    # b difference zero: useless collision
    assert ec.collision_solution(1, 1, 2, 1, h) is None
    # a "collision" between inconsistent points never yields a solution
    assert ec.collision_solution(1, 1, 2, 0, h) is None


def test_verify_point_unit():
    h = ec.encode(ec.mul_scalar(5))
    x = ec.encode(ec.mul_scalar(6))
    assert ec.verify_point(x, 1, 1, h)
    assert ec.verify_point(x, 6, 0, h)
    assert not ec.verify_point(x, 2, 1, h)
    assert not ec.verify_point(2 * 3, 1, 1, h)  # invalid encoding
