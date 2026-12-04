"""GPU curve-walker inputs: CPU-initialized walks and packed Barrett parameters."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from dlog_rho.curves import CURVES
from dlog_rho.distributed import ec_step_table

JS = Path(__file__).resolve().parents[1] / "src/dlog_research/static/dp-ec-gpu-worker-v2.js"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not available")


def test_gpu_inputs_initial_walks_are_valid(tmp_path):
    payload = tmp_path / "payload.json"
    job = tmp_path / "inputs.json"
    curve = CURVES["secp256k1"]
    task = curve.make_case("gpu-input-test", __import__("random").Random(19))
    task = {**task, "r": 32, "theta_bits": 8, "walk_seed": "42"}
    sa, sb, table = ec_step_table(task)
    task = {k: (str(v) if isinstance(v, int) else v) for k, v in task.items()}
    payload.write_text(json.dumps({
        "curve": {"p": str(curve.P), "a": "0", "b": str(curve.B), "n": str(curve.N),
                  "gx": str(curve.G[0]), "gy": str(curve.G[1])},
        "task": task,
        "walk": {"r": 32, "theta_bits": 8,
                 "steps_a": [str(v) for v in sa], "steps_b": [str(v) for v in sb],
                 "table": [str(v) for v in table]},
    }))
    script = """
const fs = require("fs");
const w = require(process.argv[1]);
const d = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const inputs = w.buildInputs(d.task, d.walk, d.curve);
fs.writeFileSync(process.argv[3], JSON.stringify({
  code: inputs.code, params: Array.from(inputs.params), initialState: Array.from(inputs.initialState),
  walks: inputs.walks, L: inputs.L, ENTRY: inputs.ENTRY,
}));
"""
    out = subprocess.run(["node", "-e", script, str(JS), str(payload), str(job)],
                         capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr[-800:]
    inputs = json.loads(job.read_text())
    assert "fn main(" in inputs["code"] and "alias Pt" in inputs["code"]
    L = inputs["L"]
    ca0 = 8 + 72 * L
    cb0 = 8 + 73 * L
    a0 = sum(inputs["params"][ca0 + k] << (16 * k) for k in range(L))
    b0 = sum(inputs["params"][cb0 + k] << (16 * k) for k in range(L))
    h = int(task["h"])
    state = inputs["initialState"]
    for g in range(16):
        base = g * (4 * L + 2)
        x = sum(state[base + k] << (16 * k) for k in range(L))
        y = sum(state[base + L + k] << (16 * k) for k in range(L))
        a = sum(state[base + 2 * L + k] << (16 * k) for k in range(L))
        b = sum(state[base + 3 * L + k] << (16 * k) for k in range(L))
        assert a == (a0 + g) % curve.N
        assert b == (b0 + g) % curve.N
        assert (y * y - (x * x * x + curve.A * x + curve.B)) % curve.P == 0
        assert curve.verify_point(2 * x + (y & 1), a, b, h)
    mu_off = 8 + (74 + 128) * L
    mu = sum(inputs["params"][mu_off + k] << (16 * k) for k in range(L + 1))
    assert mu == (1 << (32 * L)) // curve.P
