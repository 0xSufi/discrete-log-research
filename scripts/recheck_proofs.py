#!/usr/bin/env python3
"""Re-check every proved conjecture from scratch and write data/proof-checks.json for the site.

For each proof the stored Lean file is compiled again against the built Semaev library, its axioms
are read back, and the compiled module is replayed through ``leanchecker``. A proof that fails
either step is reported (it is not demoted automatically: a failure after an upgrade needs a look
by a person first). Run nightly at low priority, e.g. from cron:

    nice -n 15 python scripts/recheck_proofs.py data/demo/tracks-demo.db data/proof-checks.json
"""
from __future__ import annotations

import json
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from dlog_discovery.lean_gen import lake_check


def main() -> None:
    database = sys.argv[1] if len(sys.argv) > 1 else "data/dlog.db"
    out = Path(sys.argv[2] if len(sys.argv) > 2 else "data/proof-checks.json")
    connection = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
    rows = connection.execute("SELECT id, proof_file FROM conjectures WHERE status = 'proved' AND proof_file IS NOT NULL ORDER BY id").fetchall()
    results = {}
    for conjecture_id, proof_file in rows:
        started = time.monotonic()
        check = lake_check(proof_file, timeout=900)
        results[str(conjecture_id)] = {
            "ok": bool(check["ok"]), "replayed": bool(check.get("replayed")), "axioms": check.get("axioms", []),
            "seconds": round(time.monotonic() - started, 1),
            **({} if check["ok"] else {"error": check.get("output", "")[-600:]}),
        }
        print(f"#{conjecture_id}: {'ok' if check['ok'] else 'FAILED'} ({results[str(conjecture_id)]['seconds']}s)", flush=True)
    report = {"checked_at": datetime.now(timezone.utc).isoformat(), "checker": "lean + leanchecker",
              "total": len(results), "passed": sum(r["ok"] for r in results.values()), "results": results}
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp")
    tmp.write_text(json.dumps(report, indent=1))
    tmp.replace(out)
    print(f"wrote {out}: {report['passed']}/{report['total']} proofs re-checked")


if __name__ == "__main__":
    main()
