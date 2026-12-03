# dlog-worker

Contributor-side programs.

- `dlog-worker` (module `dlog_worker`): registers with a coordinator, then claims and completes jobs in modes `safe-prime` (solver improvement and verification in Docker), `conjecture` (LLM-proposed conjectures, falsified and proved locally before submission), `rho` (rho ideas, independent verification, distinguished points) or `all`. It reports its hardware and probes the model endpoint for its size (`probe`).
- `dlog-text-worker` (module `dlog_text_worker`): research-note missions with a local Hugging Face model (`pip install 'dlog-worker[local-llm]'`) or an OpenAI-compatible endpoint.

Usage: [docs/workers.md](../../docs/workers.md).
