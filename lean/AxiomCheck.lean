import Semaev.S3
import Semaev.Descent
import Semaev.IndexCalculus
import Semaev.Hypothesis
import Semaev.Certificates

-- Theorem 1: S₃ correctness and symmetry
#print axioms Semaev.S3_iff
#print axioms Semaev.S3_symmetric
#print axioms Semaev.S3_frobenius_iff
-- Theorem 2: Weil descent
#print axioms Semaev.weil_descent
#print axioms Semaev.note7_descent
#print axioms Semaev.chain_solves_iff
-- Theorem 3: index-calculus soundness
#print axioms Semaev.index_calculus_sound
#print axioms Semaev.kernel_exists
-- Theorem 4: conditional sub-exponential complexity
#print axioms Semaev.Complexity.subexp_conditional
#print axioms Semaev.Complexity.subexp_asymptotic
-- Item 5: certificate
#print axioms Semaev.Cert.Note7.computed
#print axioms Semaev.Cert.Note7.relation_first
#print axioms Semaev.Cert.Note7.relation_second
#print axioms Semaev.Cert.Note7.assignment_solves
#print axioms Semaev.Cert.exists_root
