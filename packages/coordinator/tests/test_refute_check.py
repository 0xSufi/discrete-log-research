"""The browser's independent refutation checker (static/refute-check.js) must agree with the
coordinator's Python on every factor-base kind, quantity, Python RNG stream and expression form."""
import json
import random
import shutil
import subprocess
from pathlib import Path

import pytest

JS = Path(__file__).resolve().parents[1] / "src" / "dlog_research" / "static" / "refute-check.js"


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node.js")
def test_browser_checker_matches_python(tmp_path):
    from dlog_discovery.falsify import OPS
    from dlog_discovery.quantities import QUANTITIES, eval_int_expr

    cases = []
    for seed in (0, 1, 2, 2016, 123456789012):
        rng = random.Random(seed)
        cases.append({"t": "rng", "seed": seed, "size": 1 << 12, "out": [rng.randrange(1, 1 << 12) for _ in range(30)]})
    kinds = [{"kind": "lowdeg"}, {"kind": "shifted", "shift": 3}, {"kind": "random", "seed": 2},
             {"kind": "frobenius", "power": 2}, {"kind": "power_image", "exponent": 5}]
    for kind in kinds:
        for n in (8, 9, 11):
            for k in (2, 3, "ceil(n/3)"):
                for q in ("fb_size", "decomp2_count", "decomp3_count"):
                    if q == "decomp3_count" and n > 9:
                        continue
                    fb = {**kind, "k": k}
                    cases.append({"t": "q", "q": q, "n": n, "fb": fb, "B": 7, "out": QUANTITIES[q](n, fb, 7)})
    for expr in ("pow2(k)", "ceil(n/2) * 3 - 40", "n ** 2 // 3 - k % 4", "(n - 20) // 3", "(n - 20) % 7", "2 ** 3 ** 2", "max(n, k) - min(n * 2, 3) ** 2"):
        cases.append({"t": "e", "e": expr, "env": {"n": 13, "k": 3}, "out": eval_int_expr(expr, {"n": 13, "k": 3})})
    # a full refutation: the browser must find the relation false with the coordinator's numbers
    spec = {"quantity": "decomp3_count", "factor_base": {"kind": "lowdeg", "k": 4}, "B": 1, "relation": "==",
            "rhs": {"expr": "2 * ((n - 8) + 1) * 110 + 15"}, "n_range": [8, 16]}
    lhs = QUANTITIES["decomp3_count"](8, spec["factor_base"], 1)
    rhs = eval_int_expr(spec["rhs"]["expr"], {"n": 8, "k": 4})
    assert not OPS["=="](lhs, rhs)
    cases.append({"t": "r", "spec": spec, "cx": {"n": 8, "factor_base": spec["factor_base"], "lhs": lhs, "rhs": rhs}})
    (tmp_path / "cases.json").write_text(json.dumps(cases))
    script = """
const R = require(process.argv[1]), cases = require(process.argv[2]); const bad = [];
for (const c of cases) {
  let got, want = c.out;
  if (c.t === "rng") { const g = R.pythonRandom(c.seed); got = Array.from({ length: 30 }, () => g.randrange(1, c.size)); }
  else if (c.t === "q") got = R.quantity({ quantity: c.q, B: c.B }, c.n, c.fb);
  else if (c.t === "e") got = Number(R.evalExpr(c.e, c.env));
  else { const r = R.recheck(c.spec, c.cx); got = [r.ok, r.refuted, r.agrees]; want = [true, true, true]; }
  if (JSON.stringify(got) !== JSON.stringify(want)) bad.push({ c, got });
}
console.log(JSON.stringify({ n: cases.length, bad: bad.slice(0, 5) }));
"""
    out = subprocess.run(["node", "-e", script, str(JS), str(tmp_path / "cases.json")], capture_output=True, text=True, timeout=120, check=True)
    result = json.loads(out.stdout)
    assert result["bad"] == [], result["bad"]
    assert result["n"] == len(cases)


def test_proof_endpoints(app_client):
    assert app_client.get("/api/proof-checks").json()["results"] == {}
    assert app_client.get("/api/conjectures/999999/proof.lean").status_code == 404
