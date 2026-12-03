# dlog-common

Small, dependency-free helpers shared by the other packages:

- `dlog_common.primes.is_probable_prime`: Miller–Rabin, deterministic below about 2^81 and seeded (reproducible on every machine) above, for the safe primes of up to 96 bits used by pooled rho tasks.
- `dlog_common.models.parse_params`: reads total and active parameter counts out of model names and declared sizes (`32B`, `30B-A3B`, `8x7B`, `500M`).
