#!/usr/bin/env python3
"""Render the conjecture and rho-v1 results stored on a coordinator as Markdown tables."""
import json
import sys
import urllib.request

base = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8010"
get = lambda path: json.load(urllib.request.urlopen(base + path))  # noqa: E731
conj = get("/api/conjectures?limit=500")
print(f"### Conjectures ({conj['total']} run end to end: {json.dumps(conj['counts'])})\n")
print("| # | Status | Quantity / relation | Evidence | Title |\n|---|---|---|---|---|")
for c in conj["conjectures"][::-1]:
    d = get(f"/api/conjectures/{c['id']}")
    spec = d["spec"]
    rel = f"`{spec.get('quantity', '?')} {spec.get('relation', '')} {json.dumps(spec.get('rhs', ''))[:60]}`, n∈{spec.get('n_range')}"
    if c["status"] == "falsified":
        cx = c["counterexample"]
        ev = f"n={cx['n']}: lhs={cx['lhs']}, rhs={cx['rhs']}"
    elif c["status"] == "proved":
        ev = "Lean: " + ", ".join(a if "native" not in a else "native_decide aux" for a in c["axioms"])
    else:
        ev = (c["server_note"] or "Python checks passed on the evaluable range; no Lean statement")[:90]
    print(f"| {c['id']} | {c['status']} | {rel} | {ev} | {c['title'][:70]} |")
rho = get("/api/rho")
print(f"\n### rho-v1 experiments (champion #{rho['champion_id']})\n")
print("| # | Status | Hidden-suite ops ratio (95% CI) | Idea (model's own description) |\n|---|---|---|---|")
for e in rho["experiments"][::-1]:
    ratio = f"{e['ops_ratio']:.3f} ({e['ci_low']:.3f}–{e['ci_high']:.3f})" if e["ops_ratio"] else "—"
    print(f"| {e['id']} | {e['status']} | {ratio} | {e['description'][:110]} |")
print("\n### Distributed distinguished-point tasks\n")
print("| Task | Group | Status | DPs | Steps | Expected √(πq/2) | Workers |\n|---|---|---|---|---|---|---|")
for t in rho["tasks"][::-1]:
    import math
    exp = math.sqrt(math.pi * int(t["q"]) / 2)
    workers = ", ".join(f"{w['worker']} ({w['points']})" for w in t["contributors"])
    print(f"| {t['id']} | {t['bits']}-bit, r={t['r']}, θ=2^-{t['theta_bits']} | {t['status']} | {t['points_count']} | "
          f"{t['steps_total']:,} | {exp:,.0f} | {workers} |")
