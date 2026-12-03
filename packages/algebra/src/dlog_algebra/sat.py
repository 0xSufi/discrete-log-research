from __future__ import annotations

import time
from dataclasses import dataclass

from .boolean import BooleanPolynomial, ChainedS3System


class SatUnavailable(RuntimeError):
    pass


@dataclass
class SatResult:
    assignment: int | None
    status: str
    elapsed_seconds: float
    auxiliary_variables: int
    clauses: int
    and_gates: int
    xor_gates: int

    def metadata(self) -> dict:
        return {
            "backend": "minisat22",
            "status": self.status,
            "elapsed_seconds": self.elapsed_seconds,
            "auxiliary_variables": self.auxiliary_variables,
            "clauses": self.clauses,
            "and_gates": self.and_gates,
            "xor_gates": self.xor_gates,
        }


class CNFBuilder:
    def __init__(self, variables: int):
        self.variables = variables
        self.clauses: list[list[int]] = []
        self.and_gates = 0
        self.xor_gates = 0

    def new_variable(self) -> int:
        self.variables += 1
        return self.variables

    def conjunction(self, left: int, right: int) -> int:
        output = self.new_variable()
        self.clauses.extend(([-output, left], [-output, right], [output, -left, -right]))
        self.and_gates += 1
        return output

    def parity(self, left: int, right: int) -> int:
        output = self.new_variable()
        self.clauses.extend(
            (
                [left, right, -output],
                [-left, -right, -output],
                [left, -right, output],
                [-left, right, output],
            )
        )
        self.xor_gates += 1
        return output

    def monomial(self, monomial: frozenset[int]) -> tuple[int | None, bool]:
        if not monomial:
            return None, True
        literals = [variable + 1 for variable in sorted(monomial)]
        current = literals[0]
        for literal in literals[1:]:
            current = self.conjunction(current, literal)
        return current, False

    def equation(self, polynomial: BooleanPolynomial) -> None:
        literals: list[int] = []
        constant = False
        for monomial in polynomial.terms:
            literal, is_constant = self.monomial(monomial)
            if is_constant:
                constant = not constant
            else:
                literals.append(literal)
        if not literals:
            if constant:
                self.clauses.append([])
            return
        current = literals[0]
        for literal in literals[1:]:
            current = self.parity(current, literal)
        self.clauses.append([current if constant else -current])


def solve_minisat(system: ChainedS3System) -> SatResult:
    try:
        from pysat.solvers import Solver
    except ImportError as error:
        raise SatUnavailable("install the project with the 'algebra' extra to use MiniSat") from error
    started = time.perf_counter()
    builder = CNFBuilder(system.variables)
    for polynomial in system.equations:
        builder.equation(polynomial)
    with Solver(name="minisat22", bootstrap_with=builder.clauses) as solver:
        satisfiable = solver.solve()
        model = solver.get_model() if satisfiable else []
    elapsed = time.perf_counter() - started
    assignment = None
    if satisfiable:
        assignment = sum(1 << variable for variable in range(system.variables) if model[variable] > 0)
        if not system.verify(assignment):
            raise ArithmeticError("SAT model does not satisfy the coordinate polynomials")
    return SatResult(
        assignment,
        "satisfiable" if satisfiable else "unsatisfiable",
        elapsed,
        builder.variables - system.variables,
        len(builder.clauses),
        builder.and_gates,
        builder.xor_gates,
    )
