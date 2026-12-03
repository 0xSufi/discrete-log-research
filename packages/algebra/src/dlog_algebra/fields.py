from __future__ import annotations

from dataclasses import dataclass
from functools import cached_property


@dataclass
class LinearSolution:
    consistent: bool
    particular: int | None
    nullspace: list[int]
    rank: int


def solve_binary_linear(rows: list[int], variables: int) -> LinearSolution:
    """Solve bit-packed rows with the right-hand side in bit `variables`."""
    mask = (1 << variables) - 1
    basis: dict[int, int] = {}
    inconsistent = False
    for initial in rows:
        row = initial
        left = row & mask
        while left:
            pivot = left.bit_length() - 1
            if pivot in basis:
                row ^= basis[pivot]
                left = row & mask
            else:
                basis[pivot] = row
                break
        else:
            if (row >> variables) & 1:
                inconsistent = True
                break
    rank = len(basis)
    if inconsistent:
        return LinearSolution(False, None, [], rank)

    particular = 0
    for pivot in sorted(basis):
        row = basis[pivot]
        rhs = (row >> variables) & 1
        lower = (row & particular & mask).bit_count() & 1
        if rhs ^ lower:
            particular |= 1 << pivot

    free = [column for column in range(variables) if column not in basis]
    nullspace = []
    for column in free:
        vector = 1 << column
        for pivot in sorted(basis):
            if (basis[pivot] & vector & mask).bit_count() & 1:
                vector |= 1 << pivot
        nullspace.append(vector)
    return LinearSolution(True, particular, nullspace, rank)


class GF2Extension:
    def __init__(self, modulus: int, check_irreducible: bool = True):
        self.modulus = modulus
        self.degree = modulus.bit_length() - 1
        if self.degree < 2 or not (modulus & 1):
            raise ValueError("modulus must have constant term and degree at least two")
        self.size = 1 << self.degree
        self.mask = self.size - 1
        if check_irreducible and not self.is_irreducible():
            raise ValueError(f"polynomial {modulus:#x} is reducible over GF(2)")

    def reduce(self, value: int) -> int:
        while value.bit_length() > self.degree:
            value ^= self.modulus << (value.bit_length() - self.degree - 1)
        return value & self.mask

    def add(self, left: int, right: int) -> int:
        return left ^ right

    def multiply(self, left: int, right: int) -> int:
        product = 0
        while right:
            if right & 1:
                product ^= left
            left <<= 1
            right >>= 1
        return self.reduce(product)

    def square(self, value: int) -> int:
        return self.multiply(value, value)

    def power(self, value: int, exponent: int) -> int:
        result = 1
        while exponent:
            if exponent & 1:
                result = self.multiply(result, value)
            value = self.square(value)
            exponent >>= 1
        return result

    def inverse(self, value: int) -> int:
        if value == 0:
            raise ZeroDivisionError("zero has no field inverse")
        return self.power(value, self.size - 2)

    def divide(self, left: int, right: int) -> int:
        return self.multiply(left, self.inverse(right))

    def sqrt(self, value: int) -> int:
        return self.power(value, 1 << (self.degree - 1))

    def frobenius(self, value: int, power: int = 1) -> int:
        for _ in range(power % self.degree):
            value = self.square(value)
        return value

    def trace(self, value: int) -> int:
        total = 0
        current = value
        for _ in range(self.degree):
            total ^= current
            current = self.square(current)
        if total not in (0, 1):
            raise ArithmeticError("trace did not land in GF(2)")
        return total

    def basis(self, index: int) -> int:
        if not 0 <= index < self.degree:
            raise IndexError(index)
        return 1 << index

    def subspace(self, dimension: int) -> list[int]:
        if not 0 <= dimension <= self.degree:
            raise ValueError("invalid subspace dimension")
        return list(range(1 << dimension))

    def is_irreducible(self) -> bool:
        x = 2
        for prime in sorted(self._prime_factors(self.degree)):
            if self._gcd(self.power(x, 1 << (self.degree // prime)) ^ x, self.modulus) != 1:
                return False
        return self.power(x, 1 << self.degree) == x

    @staticmethod
    def _prime_factors(value: int) -> set[int]:
        factors = set()
        divisor = 2
        while divisor * divisor <= value:
            while value % divisor == 0:
                factors.add(divisor)
                value //= divisor
            divisor += 1
        if value > 1:
            factors.add(value)
        return factors

    def _gcd(self, left: int, right: int) -> int:
        while right:
            left, right = right, self._polynomial_mod(left, right)
        return left

    @staticmethod
    def _polynomial_mod(left: int, right: int) -> int:
        while left and left.bit_length() >= right.bit_length():
            left ^= right << (left.bit_length() - right.bit_length())
        return left

    def solve_quadratic(self, a: int, b: int, c: int) -> list[int]:
        """Solve a*x^2 + b*x + c = 0 without leaving the base field."""
        if a == 0:
            if b == 0:
                return [] if c else list(range(self.size))
            return [self.divide(c, b)]
        if b == 0:
            return [self.sqrt(self.divide(c, a))]
        ratio = self.divide(b, a)
        delta = self.divide(self.multiply(a, c), self.square(b))
        columns = [self.square(self.basis(index)) ^ self.basis(index) for index in range(self.degree)]
        rows = []
        for bit in range(self.degree):
            coefficients = sum(1 << column for column, value in enumerate(columns) if (value >> bit) & 1)
            rows.append(coefficients | (((delta >> bit) & 1) << self.degree))
        solution = solve_binary_linear(rows, self.degree)
        if not solution.consistent:
            return []
        roots = []
        candidates = [solution.particular] + [solution.particular ^ vector for vector in solution.nullspace]
        for candidate in candidates:
            roots.append(self.multiply(ratio, candidate))
        return sorted(set(roots))

    def solve_s3_third(self, first: int, second: int, curve_b: int) -> list[int]:
        product = self.multiply(first, second)
        quadratic = self.square(first) ^ self.square(second)
        linear = product
        constant = self.square(product) ^ curve_b
        return self.solve_quadratic(quadratic, linear, constant)

    def multiplication_tensor(self) -> list[list[list[int]]]:
        tensor = []
        for left in range(self.degree):
            row = []
            for right in range(self.degree):
                product = self.multiply(self.basis(left), self.basis(right))
                row.append([bit for bit in range(self.degree) if (product >> bit) & 1])
            tensor.append(row)
        return tensor

    @cached_property
    def squaring_map(self) -> list[list[int]]:
        columns = []
        for index in range(self.degree):
            value = self.square(self.basis(index))
            columns.append([bit for bit in range(self.degree) if (value >> bit) & 1])
        return columns
