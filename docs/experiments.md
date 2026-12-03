# Experiment tutorial

## Reproduce the reference relation

Run:

```bash
.venv/bin/dlog-algebra \
  --seed 150401175 \
  --attempts 32 \
  --degree 4 \
  --scheduler fixed-degree \
  --output data/algebra/note7-result.json
```

The deterministic target schedule finds a relation on attempt 17. Repeating the command reproduces the same assignment and system fingerprint, although elapsed timings can differ.

Expected decoded values:

```text
u1 = 303
x1 = 2
x2 = 11
x3 = 1
```

The target is `R=(487,2047)`. The full JSON records the factor points, intermediate point, target coefficients, system metadata, strategy metrics, and certificates.

## Understand the target loop

Each attempt selects deterministic curve points `P` and `Q`, scalars `u` and `v`, and computes `R=uP+vQ`. Infinite targets are skipped. Other attempts are classified as:

- `unsatisfiable`: MiniSat proved the coordinate system has no Boolean assignment.
- `certificate-failed`: a model was returned but at least one independent check failed.
- `certified-relation`: every check passed and the experiment stops.

If no relation is found within the bound, the top-level status is `exhausted` and the CLI exits nonzero. This is a bounded negative result, not an error in the mathematics and not proof that another target would fail.

Try a different schedule with:

```bash
.venv/bin/dlog-algebra \
  --seed 42 \
  --attempts 4 \
  --output data/algebra/seed42.json
```

## Use an increasing-degree schedule

```bash
.venv/bin/dlog-algebra \
  --attempts 32 \
  --degree 4 \
  --scheduler increasing-degree \
  --output data/algebra/increasing.json
```

For note #7, degree 2 is below the maximum coordinate degree, so the runnable Macaulay steps are degrees 3 and 4. A fixed degree below 3 raises a clear `ValueError` rather than constructing an incomplete matrix.

Inspect schedule metrics:

```bash
python3 - <<'PY'
import json
result = json.load(open('data/algebra/increasing.json'))
for step in result['attempt']['strategy']['schedule']:
    matrix = step['macaulay']
    elimination = step['elimination']
    print({
        'degree': matrix['degree'],
        'rows': matrix['rows'],
        'columns': matrix['columns'],
        'rank': elimination['rank'],
        'nullity': elimination['nullity'],
    })
PY
```

The nonlinear solver still runs once after the schedule. It must not be described as the output of any individual XL step.

## Inspect the main result fields

| Field | Meaning |
| --- | --- |
| `status` | `certified-relation` or `exhausted` |
| `scope` | Explicit limit on what was proved |
| `attempts_before_success` | One-based successful attempt number |
| `attempt.system` | Dimensions and deterministic system fingerprint |
| `attempt.decoded` | Field elements reconstructed from SAT bits |
| `attempt.strategy.schedule` | Every Macaulay degree and elimination result |
| `attempt.strategy.nonlinear` | SAT status, clauses, gates, and timing |
| `attempt.direct_s3` | Direct field evaluations; both must be zero |
| `attempt.macaulay_certificate` | Original/eliminated residual checks |
| `attempt.curve_certificate` | Reconstructed points and group-sum checks |

## Verify a saved result manually

The following rebuilds the coordinate system and curve certificate from the saved values:

```bash
python - <<'PY'
import json
from dlog_algebra.boolean import make_note7_system
from dlog_algebra.elliptic import BinaryCurve, Point
from dlog_algebra.fields import GF2Extension

result = json.load(open('data/algebra/note7-result.json'))
attempt = result['attempt']
values = attempt['decoded']
field = GF2Extension((1 << 12) | (1 << 3) | 1)
curve = BinaryCurve(field, 1, 1)
target = Point(attempt['target']['x'], attempt['target']['y'])
system = make_note7_system(field, 1, target.x)

assert system.verify(attempt['assignment'])
assert curve.s3(values['u1'], values['x1'], values['x2']) == 0
assert curve.s3(values['u1'], values['x3'], target.x) == 0
certificate = curve.certify_chained_relation(
    [values['x1'], values['x2'], values['x3']], values['u1'], target
)
assert certificate.valid
print('Coordinate, S3, and curve certificates passed')
print(certificate.as_dict())
PY
```

The saved Macaulay fingerprint and rank can be reproduced by constructing `MacaulayMatrix.from_system(system, 4)` and calling `eliminate_bitset()`. Use `verify_lifted_assignment()` to repeat those residual checks as well.

## Compare strategies fairly

Keep these fixed when changing one backend:

- seed and target schedule;
- field modulus, curve parameters, and factor-base dimension;
- coordinate-system fingerprint;
- correctness certificates.

Report more than runtime: rows, columns, nonzeros, rank, nullity, SAT clauses/gates, memory when available, and the number of unsatisfiable targets. Never compare a solver against a different target and call the result an algorithmic speedup.

## Read the reference result

The successful reference is also research note #8 in the dashboard. Earlier notes are unverified model drafts; note #7 is the editorial mathematical baseline, and note #8 contains measured execution data.
