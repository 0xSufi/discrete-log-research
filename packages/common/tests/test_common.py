from dlog_common.models import parse_params
from dlog_common.primes import is_probable_prime


def test_primes_beyond_64_bits():
    assert is_probable_prime(2**89 - 1) and is_probable_prime(2**61 - 1)
    assert not is_probable_prime((2**61 - 1) * (2**31 - 1))
    # 3215031751 = 151*751*28351 is a strong pseudoprime to bases 2, 3, 5 and 7
    assert not is_probable_prime(3215031751)
    assert not is_probable_prime(2**89 + 1)


def test_parse_params():
    assert parse_params("Qwen3-30B-A3B") == {"total": 30.0, "active": 3.0}
    assert parse_params("mixtral-8x7b")["total"] == 56.0
    assert parse_params("qwen3.8-flash") == {"total": None, "active": None}
