from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Iterable

from .fields import GF2Extension

Monomial = frozenset[int]


class BooleanPolynomial:
    """A sparse Boolean function in algebraic normal form."""

    def __init__(self, terms: Iterable[Iterable[int]] = ()):
        self.terms: dict[Monomial, int] = {}
        for term in terms:
            monomial = frozenset(term)
            if monomial in self.terms:
                del self.terms[monomial]
            else:
                self.terms[monomial] = 1

    @classmethod
    def zero(cls) -> BooleanPolynomial:
        return cls()

    @classmethod
    def one(cls) -> BooleanPolynomial:
        return cls([()])

    @classmethod
    def variable(cls, index: int) -> BooleanPolynomial:
        return cls([(index,)])

    def is_zero(self) -> bool:
        return not self.terms

    def __add__(self, other: BooleanPolynomial) -> BooleanPolynomial:
        result = BooleanPolynomial(self.terms)
        for monomial in other.terms:
            if monomial in result.terms:
                del result.terms[monomial]
            else:
                result.terms[monomial] = 1
        return result

    def __mul__(self, other: BooleanPolynomial) -> BooleanPolynomial:
        if self.is_zero() or other.is_zero():
            return BooleanPolynomial.zero()
        terms = []
        for left in self.terms:
            for right in other.terms:
                terms.append(left | right)
        return BooleanPolynomial(terms)

    def scale(self, coefficient: int) -> BooleanPolynomial:
        return self if coefficient & 1 else BooleanPolynomial.zero()

    @property
    def degree(self) -> int:
        return max((len(monomial) for monomial in self.terms), default=0)

    def evaluate(self, assignment: int) -> int:
        value = 0
        for monomial in self.terms:
            mask = sum(1 << variable for variable in monomial)
            if mask & ~assignment == 0:
                value ^= 1
        return value

    def monomials(self) -> list[list[int]]:
        return [list(sorted(monomial)) for monomial in sorted(self.terms, key=lambda term: (len(term), sorted(term)))]

    def __len__(self) -> int:
        return len(self.terms)


PolynomialVector = list[BooleanPolynomial]


def zero_vector(field: GF2Extension) -> PolynomialVector:
    return [BooleanPolynomial.zero() for _ in range(field.degree)]


def constant_vector(field: GF2Extension, value: int) -> PolynomialVector:
    return [BooleanPolynomial.one() if (value >> bit) & 1 else BooleanPolynomial.zero() for bit in range(field.degree)]


def variable_vector(field: GF2Extension, start: int, dimension: int) -> PolynomialVector:
    vector = zero_vector(field)
    for bit in range(dimension):
        vector[bit] = BooleanPolynomial.variable(start + bit)
    return vector


def vector_add(left: PolynomialVector, right: PolynomialVector) -> PolynomialVector:
    return [a + b for a, b in zip(left, right)]


def vector_square(field: GF2Extension, vector: PolynomialVector) -> PolynomialVector:
    result = zero_vector(field)
    for input_bit, outputs in enumerate(field.squaring_map):
        for output_bit in outputs:
            result[output_bit] = result[output_bit] + vector[input_bit]
    return result


def vector_multiply(
    field: GF2Extension,
    left: PolynomialVector,
    right: PolynomialVector,
    tensor: list[list[list[int]]] | None = None,
) -> PolynomialVector:
    tensor = tensor or field.multiplication_tensor()
    result = zero_vector(field)
    for left_bit in range(field.degree):
        if left[left_bit].is_zero():
            continue
        for right_bit in range(field.degree):
            if right[right_bit].is_zero():
                continue
            product = left[left_bit] * right[right_bit]
            for output_bit in tensor[left_bit][right_bit]:
                result[output_bit] = result[output_bit] + product
    return result


def s3_polynomial(
    field: GF2Extension,
    first: PolynomialVector,
    second: PolynomialVector,
    third: PolynomialVector,
    curve_b: int,
    tensor: list[list[list[int]]] | None = None,
) -> PolynomialVector:
    tensor = tensor or field.multiplication_tensor()
    first_second = vector_multiply(field, first, second, tensor)
    first_third = vector_multiply(field, first, third, tensor)
    second_third = vector_multiply(field, second, third, tensor)
    pairwise = vector_add(vector_add(first_second, first_third), second_third)
    squared = vector_square(field, pairwise)
    triple = vector_multiply(field, first, second_third, tensor)
    return vector_add(vector_add(squared, triple), constant_vector(field, curve_b))


@dataclass
class ChainedS3System:
    field: GF2Extension
    curve_b: int
    target_x: int
    equations: PolynomialVector
    variable_names: list[str]
    n: int = 12
    m: int = 3
    t: int = 3
    k: int = 4

    @property
    def variables(self) -> int:
        return self.n * (self.t - 2) + self.k * self.t

    @property
    def coordinate_equations(self) -> int:
        return self.n * (self.t - 1)

    @property
    def field_equation_variables(self) -> list[int]:
        return list(range(self.variables))

    def decode(self, assignment: int) -> dict[str, int]:
        mask = (1 << self.k) - 1
        return {
            "u1": assignment & self.field.mask,
            "x1": (assignment >> 12) & mask,
            "x2": (assignment >> 16) & mask,
            "x3": (assignment >> 20) & mask,
        }

    def verify(self, assignment: int) -> bool:
        if not 0 <= assignment < (1 << self.variables):
            return False
        return all(polynomial.evaluate(assignment) == 0 for polynomial in self.equations)

    def fingerprint(self) -> str:
        payload = {
            "n": self.n,
            "m": self.m,
            "t": self.t,
            "k": self.k,
            "modulus": self.field.modulus,
            "curve_b": self.curve_b,
            "target_x": self.target_x,
            "variable_names": self.variable_names,
            "equations": [polynomial.monomials() for polynomial in self.equations],
            "field_equations": "z^2-z for all 24 variables",
        }
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        return hashlib.sha256(encoded).hexdigest()

    def metadata(self) -> dict:
        return {
            "n": self.n,
            "m": self.m,
            "t": self.t,
            "k": self.k,
            "boolean_variables": self.variables,
            "coordinate_equations": self.coordinate_equations,
            "field_equations": len(self.field_equation_variables),
            "max_coordinate_degree": max(polynomial.degree for polynomial in self.equations),
            "coordinate_nonzero_terms": sum(len(polynomial) for polynomial in self.equations),
            "fingerprint": self.fingerprint(),
        }


def make_note7_system(field: GF2Extension, curve_b: int, target_x: int) -> ChainedS3System:
    if field.degree != 12:
        raise ValueError("note #7 requires degree 12")
    tensor = field.multiplication_tensor()
    intermediate = variable_vector(field, 0, 12)
    x1 = variable_vector(field, 12, 4)
    x2 = variable_vector(field, 16, 4)
    x3 = variable_vector(field, 20, 4)
    target = constant_vector(field, target_x)
    first = s3_polynomial(field, intermediate, x1, x2, curve_b, tensor)
    second = s3_polynomial(field, intermediate, x3, target, curve_b, tensor)
    names = [f"u1_{bit}" for bit in range(12)]
    names += [f"x{point}_{bit}" for point in range(1, 4) for bit in range(4)]
    system = ChainedS3System(field, curve_b, target_x, first + second, names)
    if (system.variables, system.coordinate_equations, len(system.field_equation_variables)) != (24, 24, 24):
        raise ArithmeticError("note #7 dimensions changed unexpectedly")
    return system
