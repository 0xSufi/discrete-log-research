# Getting started

## 1. Requirements

- Python 3.10 or newer.
- A C/C++ runtime compatible with the pinned `python-sat` wheel for MiniSat.
- Docker only if you also want the isolated solver workers or coordinator container. The local algebra CLI does not require Docker.

Use a project checkout as the working directory.

## 2. Create an isolated installation

```bash
python3 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -e packages/common -e 'packages/algebra[sat]' -e packages/discovery -e packages/rho -e packages/coordinator -e packages/worker
```

The `algebra` extra installs the tested `python-sat==1.9.dev25` build. The coordinator and safe-prime worker dependencies are installed at the same time.

Upgrading pip first is important: older pip releases may not support editable PEP 660 installs or may ignore the prerelease MiniSat package.

Check the installation:

```bash
.venv/bin/dlog-algebra --list-plugins
```

Expected plugin names:

```text
term_order:       graded-lex
degree_scheduler: fixed-degree, increasing-degree
elimination:      bitset-gf2
nonlinear:        minisat22
```

## 3. Run the first exact experiment

```bash
.venv/bin/dlog-algebra \
  --attempts 32 \
  --output data/algebra/note7-result.json
```

The command prints the same JSON that it writes to `data/algebra/note7-result.json`. With the default seed, it finds a certified relation on attempt 17. Runtime is machine-dependent and includes earlier unsatisfiable targets.

Inspect the summary without reading the entire report:

```bash
python3 - <<'PY'
import json

result = json.load(open('data/algebra/note7-result.json'))
attempt = result['attempt']
print('Status:', result['status'])
print('Assignment:', attempt['decoded'])
print('Matrix:', attempt['strategy']['macaulay'])
print('Rank:', attempt['strategy']['elimination']['rank'])
print('Certificates:', {
    'coordinates': attempt['coordinate_valid'],
    'macaulay': attempt['macaulay_certificate']['valid'],
    'curve': attempt['curve_certificate']['valid'],
})
PY
```

All three certificate fields should be `True` and both entries in `attempt['direct_s3']` should be zero.

## 4. Start the optional dashboard

Use a separate tutorial database unless you want to modify the existing campaign:

```bash
DLOG_DATABASE=data/tutorial.db \
  .venv/bin/dlog-server --host 127.0.0.1 --port 8000
```

Open:

- Web interface: http://127.0.0.1:8000 (tabs: Overview, Conjectures, Rho, Solver, Proofs, People, Join; research notes are under Conjectures)
- OpenAPI UI: http://127.0.0.1:8000/docs

The Proofs tab reads `data/lean-status.json`; refresh it with `scripts/lean_status.py` (builds `lean/` and prints axioms).

The algebra CLI does not require the server. Publication to the research-note API requires a registered worker bearer token.

## 5. Run a packaged container

The image includes the SAT extra:

```bash
docker build -t dlog-research .
docker run --rm dlog-research dlog-algebra --list-plugins
```

Run the coordinator instead with a persistent volume:

```bash
docker run --rm -p 8000:8000 -v dlog-data:/data dlog-research
```

## Next steps

- [Understand the mathematical pipeline](architecture.md)
- [Change and verify experiments](experiments.md)
- [Register a new strategy primitive](plugins.md)
