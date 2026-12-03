# Security

A coordinator accepts work from anyone who can reach it, compiles their Lean proofs and runs a
Python falsifier on their conjectures. Workers run contributed solver code in Docker. If you find
a way to execute code on a coordinator or escape a worker sandbox, please report it privately
through GitHub's "Report a vulnerability" (Security tab of this repository) rather than in a
public issue.

Known, documented limits are listed in
[docs/coordinator.md](docs/coordinator.md#security-and-trust-limits).
