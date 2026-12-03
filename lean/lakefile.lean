import Lake
open Lake DSL

package semaev where
  leanOptions := #[⟨`autoImplicit, false⟩]

-- pinned to the Mathlib commit the proofs were checked against (toolchain v4.35.0-rc3)
require mathlib from git
  "https://github.com/leanprover-community/mathlib4" @ "696364883ced7a851c9365688be38f405f352f90"

@[default_target]
lean_lib Semaev where
  globs := #[.submodules `Semaev]
