from __future__ import annotations

import hashlib
from dataclasses import dataclass
from itertools import combinations_with_replacement

from .boolean import ChainedS3System

Monomial = tuple[int, ...]


def multiply_monomial(left: Monomial, right: Monomial) -> Monomial:
    return tuple(sorted(left + right))


class GradedLexOrder:
    name = "graded-lex"

    def up_to(self, variables: int, degree: int) -> list[Monomial]:
        monomials = [()]
        for current in range(1, degree + 1):
            monomials.extend(combinations_with_replacement(range(variables), current))
        return monomials


@dataclass
class MacaulayRow:
    bits: int
    provenance: str


@dataclass
class MacaulayMatrix:
    variables: int
    degree: int
    monomials: list[Monomial]
    rows: list[MacaulayRow]
    order_name: str

    @classmethod
    def from_system(
        cls,
        system: ChainedS3System,
        degree: int,
        order: GradedLexOrder | None = None,
    ) -> MacaulayMatrix:
        required_degree = max(polynomial.degree for polynomial in system.equations)
        if degree < max(2, required_degree):
            raise ValueError(f"Macaulay degree must be at least {max(2, required_degree)} for this system")
        order = order or GradedLexOrder()
        monomials = order.up_to(system.variables, degree)
        indices = {monomial: index for index, monomial in enumerate(monomials)}
        rows: list[MacaulayRow] = []

        def add_base(base: list[Monomial], label: str) -> None:
            polynomial_degree = max((len(monomial) for monomial in base), default=0)
            for multiplier in order.up_to(system.variables, degree - polynomial_degree):
                bits = 0
                for monomial in base:
                    product = multiply_monomial(monomial, multiplier)
                    bits ^= 1 << indices[product]
                if bits:
                    rows.append(MacaulayRow(bits, f"{label} * {multiplier}"))

        for index, polynomial in enumerate(system.equations):
            add_base([tuple(sorted(monomial)) for monomial in polynomial.terms], f"coordinate_{index}")
        for variable in system.field_equation_variables:
            add_base([(variable, variable), (variable,)], f"field_{variable}")
        return cls(system.variables, degree, monomials, rows, order.name)

    @property
    def columns(self) -> int:
        return len(self.monomials)

    @property
    def nonzeros(self) -> int:
        return sum(row.bits.bit_count() for row in self.rows)

    def lifted_assignment(self, assignment: int) -> int:
        lifted = 0
        for index, monomial in enumerate(self.monomials):
            variables = set(monomial)
            mask = sum(1 << variable for variable in variables)
            if mask & ~assignment == 0:
                lifted |= 1 << index
        return lifted

    def residuals(self, assignment: int, eliminated: bool = False) -> list[int]:
        lifted = self.lifted_assignment(assignment)
        rows = self.rows if not eliminated else []
        return [index for index, row in enumerate(rows) if (row.bits & lifted).bit_count() & 1]

    def metadata(self) -> dict:
        return {
            "degree": self.degree,
            "order": self.order_name,
            "rows": len(self.rows),
            "columns": self.columns,
            "nonzeros": self.nonzeros,
            "density": self.nonzeros / (len(self.rows) * self.columns),
        }


@dataclass
class EliminationResult:
    consistent: bool
    rank: int
    nullity: int
    basis: dict[int, int]
    elapsed_seconds: float

    @property
    def status(self) -> str:
        if not self.consistent:
            return "inconsistent"
        return "unique-linear-solution" if self.nullity == 0 else "underdetermined"

    def residuals(self, lifted_assignment: int) -> list[int]:
        return [pivot for pivot, row in self.basis.items() if (row & lifted_assignment).bit_count() & 1]

    def fingerprint(self) -> str:
        digest = hashlib.sha256()
        for pivot in sorted(self.basis):
            digest.update(pivot.to_bytes(4, "big"))
            digest.update(self.basis[pivot].to_bytes((self.basis[pivot].bit_length() + 7) // 8, "big"))
        return digest.hexdigest()

    def metadata(self) -> dict:
        return {
            "consistent": self.consistent,
            "status": self.status,
            "rank": self.rank,
            "nullity": self.nullity,
            "elapsed_seconds": self.elapsed_seconds,
            "row_fingerprint": self.fingerprint(),
        }


def eliminate_bitset(matrix: MacaulayMatrix) -> EliminationResult:
    import time

    started = time.perf_counter()
    basis: dict[int, int] = {}
    consistent = True
    for matrix_row in matrix.rows:
        row = matrix_row.bits
        while row:
            pivot = row.bit_length() - 1
            if pivot == 0:
                consistent = False
                break
            if pivot in basis:
                row ^= basis[pivot]
            else:
                basis[pivot] = row
                break
        if not consistent:
            break
    elapsed = time.perf_counter() - started
    return EliminationResult(consistent, len(basis), matrix.columns - len(basis), basis, elapsed)


def verify_lifted_assignment(
    matrix: MacaulayMatrix,
    elimination: EliminationResult,
    assignment: int,
) -> dict:
    lifted = matrix.lifted_assignment(assignment)
    original_failures = [index for index, row in enumerate(matrix.rows) if (row.bits & lifted).bit_count() & 1]
    eliminated_failures = elimination.residuals(lifted)
    return {
        "valid": not original_failures and not eliminated_failures,
        "original_rows_checked": len(matrix.rows),
        "eliminated_rows_checked": len(elimination.basis),
        "original_failures": original_failures,
        "eliminated_failures": eliminated_failures,
    }
