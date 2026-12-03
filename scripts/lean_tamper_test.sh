#!/usr/bin/env bash
# Negative test for the Lean certificate: a relation with x2 changed from 11 to 12 must NOT build.
# Regenerates the genuine certificate afterwards and checks that it builds again.
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
export PATH="$HOME/.elan/bin:$PATH"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

python3 - "$ROOT/lean/certificates/note7-result.json" "$TMP/tampered.json" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
attempt = data["attempt"]
attempt["decoded"]["x2"] = 12
attempt["curve_certificate"]["factor_points"][1]["x"] = 12
json.dump(data, open(sys.argv[2], "w"), indent=2)
print("tampered copy: decoded.x2 = 12 (factor point P2.x = 12)")
PY

python3 "$ROOT/scripts/export_lean_cert.py" "$TMP/tampered.json" "$ROOT/lean/Semaev/Certificates.lean"
echo "== lake build with TAMPERED certificate (expected to FAIL) =="
( cd "$ROOT/lean" && lake build Semaev.Certificates 2>&1 ) | grep -E "^error" | head -12
status=${PIPESTATUS[0]}
( cd "$ROOT/lean" && lake build Semaev.Certificates >/dev/null 2>&1 )
tampered_rc=$?

echo "== restoring the genuine certificate =="
python3 "$ROOT/scripts/export_lean_cert.py"
( cd "$ROOT/lean" && lake build 2>&1 | tail -1 )
( cd "$ROOT/lean" && lake build >/dev/null 2>&1 )
genuine_rc=$?

echo "tampered build exit code: $tampered_rc (non-zero expected)"
echo "genuine build exit code:  $genuine_rc (zero expected)"
if [ "$tampered_rc" -ne 0 ] && [ "$genuine_rc" -eq 0 ]; then
  echo "TAMPER TEST PASSED: Lean rejects the forged relation and accepts the genuine one"
else
  echo "TAMPER TEST FAILED"; exit 1
fi
