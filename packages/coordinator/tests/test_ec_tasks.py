"""Coordinator side of the real-curve tracks: tasks, points, walk tables."""
import hashlib

import pytest
from conftest import register
from dlog_rho.curves import CURVES, get_curve
from dlog_rho.distributed import run_walks_ec

ec = CURVES["secp256k1"]
ADMIN = {"X-Admin-Key": "test-admin-key"}


def _sampled(x: int) -> bool:
    return int.from_bytes(hashlib.sha256(str(x).encode()).digest()[:2], "big") % 32 == 0


@pytest.mark.parametrize("kind", sorted(CURVES))
def test_create_curve_task(app_client, kind):
    curve = CURVES[kind]
    task = app_client.post("/api/rho/tasks", json={"kind": kind, "seed": 7}, headers=ADMIN).json()
    assert task["kind"] == kind and task["display"] == curve.display
    assert task["bits"] == curve.N.bit_length()
    assert int(task["q"]) == curve.N and int(task["g"]) == curve.encode(curve.G)
    assert task["p"] == "0" and task["theta_bits"] == 16
    assert curve.decode(int(task["h"])) is not None  # a real curve point; the exponent is not stored
    listing = app_client.get("/api/rho/tasks").json()[0]
    assert listing["kind"] == kind and listing["expected_steps"] == round(curve.expected_steps())


def test_curve_aliases_store_canonical_kind(app_client):
    task = app_client.post("/api/rho/tasks", json={"kind": "secp256r1", "seed": 7}, headers=ADMIN).json()
    assert task["kind"] == "p256" and task["display"] == "P-256 / secp256r1"


def test_unknown_curve_rejected(app_client):
    assert app_client.post("/api/rho/tasks", json={"kind": "curve1337"}, headers=ADMIN).status_code == 422


def test_curve_task_needs_no_bits_but_safe_prime_still_does(app_client):
    assert app_client.post("/api/rho/tasks", json={}, headers=ADMIN).status_code == 422
    assert app_client.post("/api/rho/tasks", json={"kind": "p256", "bits": 64},
                           headers=ADMIN).status_code == 201  # bits ignored for curves


def test_curve_walk_table_decodes(app_client):
    task = app_client.post("/api/rho/tasks", json={"kind": "p256", "seed": 11}, headers=ADMIN).json()
    walk = app_client.get(f"/api/rho/tasks/{task['id']}/walk").json()
    curve = get_curve(task["kind"])
    assert walk["kind"] == "p256" and walk["r"] == 32
    target = curve.decode(int(task["h"]))
    for a, b, entry in list(zip(walk["steps_a"], walk["steps_b"], walk["table"]))[:4]:
        expected = curve.add(curve.mul_scalar(int(a)), curve.mul_scalar(int(b), target))
        assert int(entry) == curve.encode(expected)


def test_curve_points_accepted_and_duplicates_detected(app_client):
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
    listing = next(t for t in app_client.get("/api/rho/tasks").json() if t["id"] == admin_task["id"])
    assert listing["points_count"] == len(points) and listing["status"] == "open"


def test_curve_forged_points_rejected(app_client):
    task = app_client.post("/api/rho/tasks", json={"kind": "secp256k1", "theta_bits": 2, "seed": 5},
                           headers=ADMIN).json()
    worker = register(app_client, "bob", "forger")
    # not a curve point at all: caught by the cheap decode check
    bad_encoding = 2 * 3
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


def test_curves_endpoint_lists_parameters(app_client):
    curves = {c["key"]: c for c in app_client.get("/api/curves").json()["curves"]}
    assert set(curves) == set(CURVES)
    for key, c in curves.items():
        curve = CURVES[key]
        assert int(c["p"], 16) == curve.P and int(c["n"], 16) == curve.N
        assert int(c["b"], 16) == curve.B
        assert int(c["gx"], 16) == curve.G[0] and int(c["gy"], 16) == curve.G[1]
        assert c["display"] == curve.display
    assert curves["secp256k1"]["a"] == 0
    assert curves["p256"]["a"] == -3 and curves["p384"]["a"] == -3
