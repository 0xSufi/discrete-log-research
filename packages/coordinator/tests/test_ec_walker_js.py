"""The in-browser curve walker (dp-ec-worker.js) against the Python definitions."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from dlog_rho.curves import CURVES
from dlog_rho.distributed import ec_step_table

JS = Path(__file__).resolve().parents[1] / "src/dlog_research/static/dp-ec-worker.js"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not available")


def _curve_params(curve):
    return {"p": str(curve.P), "a": str(curve.A if curve.A < curve.P // 2 else curve.A - curve.P),
            "b": str(curve.B), "n": str(curve.N), "gx": str(curve.G[0]), "gy": str(curve.G[1])}


def _run_node(payload, tmp_path):
    script = """
const fs = require("fs");
const walker = require(process.argv[1]);
const data = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const out = {};
for (const [key, job] of Object.entries(data)) {
  if (key === "__prims") continue;
  const r = walker.runEcWalks(job.curve, job.task, job.walk, job.seconds, 50, 16);
  out[key] = { points: r.points, steps: r.steps, ms: r.ms };
}
// primitive checks: 2*G on secp256k1 against the well-known coordinates
const c = walker.makeCurve(data.__prims.curve);
const dbl = c.add(c.G, c.G);
const viaMul = c.mulScalar(2n, c.G);
out.__prims = { doubleOk: dbl.x === viaMul.x && dbl.y === viaMul.y,
                knownX: dbl.x.toString(16) === data.__prims.double_x,
                roundtrip: (() => { const d = c.decode(c.encode(dbl)); return d.x === dbl.x && d.y === dbl.y; })(),
                onCurve: c.onCurve(dbl) };
console.log(JSON.stringify(out));
"""
    payload_file = tmp_path / "payload.json"
    payload_file.write_text(json.dumps(payload))
    out = subprocess.run(["node", "-e", script, str(JS), str(payload_file)],
                         capture_output=True, text=True, timeout=300)
    assert out.returncode == 0, f"node failed: {out.stderr[-800:]}"
    return json.loads(out.stdout)


def test_js_walker_matches_python(tmp_path):
    jobs = {}
    curves = {}
    for key in ("secp256k1", "p256"):
        curve = CURVES[key]
        curves[key] = _curve_params(curve)
        task = curve.make_case(f"js-walk-{key}", __import__("random").Random(7))
        task = {**task, "r": 16, "theta_bits": 8, "walk_seed": "1234567"}
        # the API serves big integers as strings; mirror that (JSON numbers lose precision)
        task = {k: (str(v) if isinstance(v, int) else v) for k, v in task.items()}
        sa, sb, table = ec_step_table(task)
        walk = {"r": 16, "theta_bits": 8, "steps_a": [str(v) for v in sa],
                "steps_b": [str(v) for v in sb], "table": [str(v) for v in table]}
        jobs[key] = {"curve": curves[key], "task": task, "walk": walk, "seconds": 2}
    jobs["__prims"] = {"curve": curves["secp256k1"],
                       "double_x": "c6047f9441ed7d6d3045406e95c07cd85c778e4b8cef3ca7abac09b95c709ee5"}
    result = _run_node(jobs, tmp_path)
    assert result["__prims"] == {"doubleOk": True, "knownX": True, "roundtrip": True, "onCurve": True}
    for key in ("secp256k1", "p256"):
        curve = CURVES[key]
        walk_result = result[key]
        assert walk_result["steps"] > 500, walk_result
        assert walk_result["points"], f"no distinguished points on {key}: {walk_result}"
        task_h = int(jobs[key]["task"]["h"])
        mask = (1 << 8) - 1
        for x, a, b in walk_result["points"]:
            x, a, b = int(x), int(a), int(b)
            assert x & mask == 0, "point is not distinguished"
            assert curve.verify_point(x, a, b, task_h), f"forged/incorrect point on {key}"
