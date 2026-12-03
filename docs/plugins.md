# Plugin development tutorial

## Plugin model

`dlog_algebra.plugins.registry` stores zero-argument factories. A factory returns an object implementing one of four interfaces:

| Kind | Required method |
| --- | --- |
| `term_order` | `up_to(variables, degree)` plus a `name` attribute |
| `degree_scheduler` | `degrees(maximum)` |
| `elimination` | `eliminate(matrix)` |
| `nonlinear` | `solve(system)` |

Registration is process-local. After registering a plugin in a Python script, construct `Strategy` with its name. The stock CLI lists built-ins; custom plugins are normally selected through the Python API in the script that registers them.

## Example: custom term order

This example defines a reverse presentation of the same graded monomials. It is useful for testing that changing column presentation does not change rank or correctness:

```python
from itertools import combinations_with_replacement
from dlog_algebra.plugins import Strategy, registry


class ReverseGradedLex:
    name = 'reverse-graded-lex'

    def up_to(self, variables, degree):
        monomials = [()]
        for current in range(1, degree + 1):
            monomials.extend(combinations_with_replacement(range(variables), current))
        return list(reversed(monomials))


registry.register('term_order', ReverseGradedLex.name, ReverseGradedLex)
strategy = Strategy(degree=4, term_order=ReverseGradedLex.name)
```

`up_to()` must include the empty monomial and return monomials as repeated-variable tuples. Every product produced by matrix construction must be present in the resulting column list.

## Example: custom degree scheduler

```python
from dlog_algebra.plugins import Strategy, registry


class EvenDegrees:
    def degrees(self, maximum):
        return list(range(2, maximum + 1, 2))


registry.register('degree_scheduler', 'even-degrees', EvenDegrees)
strategy = Strategy(degree=6, scheduler='even-degrees')
```

The scheduler controls Macaulay degrees, not the nonlinear solver. Degrees below the coordinate system's maximum are skipped. An empty effective schedule is an error. Degree growth can make matrices very large, so bound experimental schedules explicitly.

Built-ins are:

- `fixed-degree`: `[maximum]`
- `increasing-degree`: `2..maximum`

## Example: instrumented elimination backend

A backend receives a `MacaulayMatrix` and returns an `EliminationResult`. This wrapper adds no numerical behavior; it demonstrates the extension point:

```python
from dlog_algebra.macaulay import eliminate_bitset
from dlog_algebra.plugins import Strategy, registry


class LoggingElimination:
    name = 'logging-bitset'

    def eliminate(self, matrix):
        print(f"Eliminating {len(matrix.rows)} x {matrix.columns}")
        return eliminate_bitset(matrix)


registry.register('elimination', LoggingElimination.name, LoggingElimination)
strategy = Strategy(degree=4, elimination=LoggingElimination.name)
```

A GPU backend should implement the same method and preserve `consistent`, `rank`, `nullity`, `basis`, and residual behavior. If its internal representation differs, convert the final basis to the expected `{pivot: bitset}` mapping.

## Example: wrapped nonlinear backend

The current nonlinear protocol returns `SatResult`:

```python
from dlog_algebra.plugins import Strategy, registry
from dlog_algebra.sat import solve_minisat


class LoggingNonlinear:
    name = 'logging-minisat'

    def solve(self, system):
        result = solve_minisat(system)
        print(result.metadata())
        return result


registry.register('nonlinear', LoggingNonlinear.name, LoggingNonlinear)
strategy = Strategy(degree=4, nonlinear=LoggingNonlinear.name)
```

A new solver may use SAT, exhaustive search, F4/F5, XL with actual solution extraction, or another exact method. Returning an assignment still triggers all independent checks. If a backend cannot produce a `SatResult`, adapt its output to that protocol in the wrapper rather than weakening verification.

## Run a custom strategy

```python
from dlog_algebra.experiment import Note7Experiment
from dlog_algebra.plugins import Strategy

# Register custom plugins in this module first.
result = Note7Experiment(
    seed=150401175,
    attempts=32,
    strategy=Strategy(
        degree=4,
        term_order='reverse-graded-lex',
        scheduler='fixed-degree',
        elimination='logging-bitset',
        nonlinear='logging-minisat',
    ),
).run()

assert result['status'] == 'certified-relation'
print(result['attempt']['decoded'])
```

Save with `json.dump(result, stream, indent=2, sort_keys=True)` just as the CLI does.

## Required verification checklist

For every new primitive:

1. **Determinism:** compare repeated assignment and fingerprint output when the algorithm is intended to be deterministic.
2. **Linear algebra:** compare rank and residuals with the bitset baseline on small matrices.
3. **Coordinates:** require `system.verify(assignment)` to pass.
4. **Direct S3:** require both direct field evaluations to be zero.
5. **Macaulay:** require original and eliminated residual checks to pass.
6. **Curve:** require both chained group sums to be infinity.
7. **Negative controls:** test unsatisfiable systems, constant contradiction equations, zero rows, duplicate relations, infinity targets, and undersized degree schedules.
8. **Reporting:** distinguish a Macaulay rank/nullity result from a nonlinear solution recovered by another backend.

## Performance guidance

Do not begin with a GPU kernel. First record matrix dimensions, density, elimination time, memory, and residual correctness. GPU backends must additionally account for host/device transfers, GF(2) packing layout, synchronization, and numerical determinism. A faster result that fails any certificate is a rejected experiment, not a benchmark win.
