from __future__ import annotations

import argparse
import json
import os
import platform
import time
from pathlib import Path
from typing import Any

import httpx

from .agent import DeterministicAgent, OpenAIAgent
from .client import CoordinatorClient
from .runner import compare_solvers


def save_credentials(path: Path, server: str, credentials: dict[str, Any]) -> None:
    payload = {"server": server.rstrip("/"), **credentials}
    path.parent.mkdir(parents=True, exist_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
    descriptor = os.open(path, flags, 0o600)
    with os.fdopen(descriptor, "w") as stream:
        json.dump(payload, stream)
        stream.write("\n")


def load_credentials(path: Path, server: str) -> dict[str, Any] | None:
    try:
        credentials = json.loads(path.read_text())
    except FileNotFoundError:
        return None
    if credentials.get("server") != server.rstrip("/"):
        raise ValueError(f"credentials in {path} belong to {credentials.get('server')}")
    return credentials


class ResearchWorker:
    def __init__(
        self,
        client: CoordinatorClient,
        agent: Any,
        *,
        sandbox: bool = True,
        timeout: float = 60,
        repeats: int = 3,
    ):
        self.client = client
        self.agent = agent
        self.sandbox = sandbox
        self.timeout = timeout
        self.repeats = repeats

    def process(self, job: dict[str, Any]) -> dict[str, Any]:
        if job["kind"] == "verify":
            return self._verify(job)
        return self._improve(job)

    def _improve(self, job: dict[str, Any]) -> dict[str, Any]:
        payload = job["payload"]
        try:
            source, description = self.agent.propose(
                payload["parent_source"], payload["research_brief"], payload.get("parent_metrics")
            )
            metrics, raw = compare_solvers(
                payload["parent_source"],
                source,
                payload["public_cases"],
                sandbox=self.sandbox,
                timeout=self.timeout,
                repeats=self.repeats,
            )
            if not raw.get("ok"):
                return {
                    "outcome": "failed",
                    "description": description,
                    "source": source,
                    "metrics": {},
                    "error": raw.get("error", "evaluation failed"),
                }
            if not metrics["all_correct"]:
                return {
                    "outcome": "failed",
                    "description": description,
                    "source": source,
                    "metrics": metrics,
                    "error": f"public evaluation passed {metrics['correct']}/{metrics['total']} cases",
                }
            return {"outcome": "completed", "description": description, "source": source, "metrics": metrics}
        except Exception as error:
            return {
                "outcome": "failed",
                "description": "Solver proposal failed",
                "metrics": {},
                "error": f"{type(error).__name__}: {error}"[:4000],
            }

    def _verify(self, job: dict[str, Any]) -> dict[str, Any]:
        payload = job["payload"]
        try:
            metrics, raw = compare_solvers(
                payload["parent_source"],
                payload["candidate_source"],
                payload["hidden_cases"],
                sandbox=self.sandbox,
                timeout=self.timeout,
                repeats=self.repeats,
            )
            if not raw.get("ok"):
                return {"outcome": "failed", "metrics": {}, "error": raw.get("error", "verification failed")}
            return {"outcome": "completed", "description": "Independent hidden-suite verification", "metrics": metrics}
        except Exception as error:
            return {"outcome": "failed", "metrics": {}, "error": f"{type(error).__name__}: {error}"[:4000]}


def main() -> None:
    parser = argparse.ArgumentParser(description="Contribute autonomous discrete-log research compute")
    parser.add_argument("--server", default=os.getenv("DLOG_SERVER", "http://127.0.0.1:8000"))
    parser.add_argument("--contributor", default=os.getenv("DLOG_CONTRIBUTOR"))
    parser.add_argument("--name", default=os.getenv("DLOG_WORKER_NAME", platform.node() or "worker"))
    parser.add_argument("--credentials", type=Path, default=Path(os.getenv("DLOG_CREDENTIALS", ".dlog-worker.json")))
    parser.add_argument("--registration-key", default=os.getenv("DLOG_REGISTRATION_KEY"))
    parser.add_argument("--llm-base-url", default=os.getenv("OPENAI_BASE_URL", "http://127.0.0.1:8001/v1"))
    parser.add_argument("--model", default=os.getenv("DLOG_MODEL", "qwen3.8-flash-next"))
    parser.add_argument("--llm-hardware", default=os.getenv("DLOG_LLM_HARDWARE"),
                        help="what the model runs on if the endpoint is another machine, e.g. 'DGX Spark (GB10, 128 GB)'")
    parser.add_argument("--no-probe", action="store_true", help="do not report hardware or query/benchmark the model endpoint")
    parser.add_argument("--model-params", default=os.getenv("DLOG_MODEL_PARAMS"),
                        help="model size shown on your profile, e.g. 32B or 30B-A3B (parsed from --model if omitted)")
    parser.add_argument("--no-llm", action="store_true", help="use the deterministic BSGS optimization instead of an LLM")
    parser.add_argument("--unsafe-subprocess", action="store_true", help="development only: disable Docker isolation")
    parser.add_argument("--timeout", type=float, default=float(os.getenv("DLOG_EVAL_TIMEOUT", "60")))
    parser.add_argument("--repeats", type=int, default=int(os.getenv("DLOG_EVAL_REPEATS", "3")))
    parser.add_argument("--poll-interval", type=float, default=5)
    parser.add_argument("--once", action="store_true", help="exit after completing one job")
    parser.add_argument("--mode", choices=("safe-prime", "conjecture", "rho", "all"),
                        default=os.getenv("DLOG_MODE", "safe-prime"),
                        help="research track: safe-prime solver speed, conjecture discovery, rho-v1, or rotate all")
    parser.add_argument("--rho-kinds", default="verify,dp,improve", help="rho job kinds this worker accepts")
    parser.add_argument("--dp-seconds", type=float, default=20.0, help="seconds per distinguished-point batch")
    parser.add_argument("--max-jobs", type=int, default=0, help="stop after this many jobs (0 = no limit)")
    args = parser.parse_args()

    try:
        credentials = load_credentials(args.credentials, args.server)
        client = CoordinatorClient(args.server, credentials["token"] if credentials else None)
        if credentials is None:
            if not args.contributor:
                parser.error("--contributor is required for first registration")
            credentials = client.register(
                args.contributor,
                args.name,
                args.registration_key,
                capabilities={
                    "sandbox": "subprocess" if args.unsafe_subprocess else "docker",
                    "mode": args.mode,
                    "llm": None if args.no_llm else args.model,
                    "llm_params": None if args.no_llm else args.model_params,
                },
            )
            save_credentials(args.credentials, args.server, credentials)
            print(f"Registered {credentials['contributor']} as worker {credentials['worker_id']}")
    except (OSError, ValueError, httpx.HTTPError) as error:
        parser.exit(1, f"worker setup failed: {error}\n")
    if not args.no_probe:
        report_profile(client, args)

    agent = (
        DeterministicAgent()
        if args.no_llm
        else OpenAIAgent(args.llm_base_url, args.model, os.getenv("OPENAI_API_KEY", ""))
    )
    if args.unsafe_subprocess:
        print("WARNING: candidates run without filesystem/network isolation; use only with trusted input")
    worker = ResearchWorker(
        client,
        agent,
        sandbox=not args.unsafe_subprocess,
        timeout=args.timeout,
        repeats=args.repeats,
    )
    if args.mode != "safe-prime":
        try:
            run_tracks(client, args)
        finally:
            client.close()
            if hasattr(agent, "close"):
                agent.close()
        return
    try:
        while True:
            try:
                job = client.claim()
                if job is None:
                    if args.once:
                        print("No job available")
                        return
                    time.sleep(args.poll_interval)
                    continue
                print(f"Claimed {job['kind']} job {job['job_id']}")
                result = worker.process(job)
                response = client.complete(job["job_id"], result)
                print(f"Completed job {job['job_id']}: {response}")
                if args.once:
                    return
            except httpx.HTTPStatusError as error:
                detail = error.response.text[:500]
                print(f"Coordinator rejected request: {error.response.status_code} {detail}")
                if args.once:
                    raise SystemExit(1)
                time.sleep(args.poll_interval)
            except httpx.HTTPError as error:
                print(f"Coordinator unavailable: {error}")
                if args.once:
                    raise SystemExit(1)
                time.sleep(args.poll_interval)
    except KeyboardInterrupt:
        print("Worker stopped")
    finally:
        client.close()
        if hasattr(agent, "close"):
            agent.close()


def run_tracks(client: CoordinatorClient, args: argparse.Namespace) -> None:
    """Loop over the discovery (conjecture) and rho-v1 tracks."""
    from dlog_discovery.llm import ChatModel

    from .tracks import ConjectureAgent, RhoAgent, process_conjecture, process_rho

    model = None if args.no_llm else ChatModel(args.llm_base_url, args.model, os.getenv("OPENAI_API_KEY", ""))
    if model is not None:
        model.on_measure = throughput_reporter(client)
    modes = ["conjecture", "rho"] if args.mode == "all" else [args.mode]
    done = 0
    turn = 0
    while True:
        mode = modes[turn % len(modes)]
        turn += 1
        try:
            if mode == "conjecture":
                if model is None:
                    print("conjecture mode needs an LLM; skipping")
                    if len(modes) == 1:
                        return
                    continue
                job = client.conjecture_claim()
                result = process_conjecture(job, ConjectureAgent(model), model)
                response = client.submit_conjecture(result)
                title = (result.get("conjecture") or {}).get("title", "unparseable")
                print(f"conjecture #{response['id']} [{response['status']}] {title} (+{response['points']} pts)")
            else:
                kinds = args.rho_kinds if model is not None else ",".join(
                    k for k in args.rho_kinds.split(",") if k != "improve")
                job = client.rho_claim(kinds)
                if job is None:
                    if args.once:
                        print("No rho job available")
                        return
                    time.sleep(args.poll_interval)
                    continue
                result = process_rho(job, RhoAgent(model) if model else None, sandbox=not args.unsafe_subprocess,
                                     client=client, dp_seconds=args.dp_seconds)
                if job["kind"] == "dp-walk":
                    print(f"dp-walk task {job['payload']['task']['id']}: {result['points']} points, "
                          f"{result['steps']} steps -> {result['dp']}")
                else:
                    response = client.rho_complete(job["job_id"], result)
                    print(f"{job['kind']} job {job['job_id']}: {response}")
            done += 1
            if args.once or (args.max_jobs and done >= args.max_jobs):
                return
        except httpx.HTTPStatusError as error:
            print(f"Coordinator rejected request: {error.response.status_code} {error.response.text[:500]}")
            if args.once:
                raise SystemExit(1)
            time.sleep(args.poll_interval)
        except httpx.HTTPError as error:
            print(f"Coordinator/LLM unavailable: {error}")
            if args.once:
                raise SystemExit(1)
            time.sleep(args.poll_interval)
        except KeyboardInterrupt:
            print("Worker stopped")
            return


def throughput_reporter(client, every: float = 15.0):
    """Send the model's measured tokens/s to the coordinator (live on the leaderboard), at most every 15 s."""
    import time
    from datetime import datetime, timezone

    last = [0.0]

    def report(tokens_per_s: float, tokens: int) -> None:
        if time.time() - last[0] < every:
            return
        last[0] = time.time()
        client.update_profile({"throughput": {"tokens_per_s": tokens_per_s, "tokens": tokens,
                                              "measured_at": datetime.now(timezone.utc).isoformat()}})
    return report


def report_profile(client, args) -> None:
    """Tell the coordinator what this worker runs on (shown on the contributor's profile)."""
    from .probe import probe_hardware, probe_model

    profile = {"hardware": probe_hardware()}
    if not args.no_llm:
        profile["llm_meta"] = probe_model(args.llm_base_url, args.model, os.getenv("OPENAI_API_KEY"),
                                          declared_params=args.model_params, declared_host=args.llm_hardware)
    try:
        client.update_profile(profile)
        meta = profile.get("llm_meta") or {}
        hw = profile["hardware"]
        print(f"Profile: {hw.get('cpu')} · {hw.get('cores')} cores · {hw.get('ram_gb')} GB"
              + "".join(f" · {g['name']}" for g in hw.get("gpus", []))
              + (f" | model {meta.get('id')}: {meta.get('params') or '?'}B ({meta.get('params_source') or 'size unknown'})"
                 f", {meta.get('tokens_per_s', '?')} tok/s" if meta else ""))
    except Exception as error:  # profile is cosmetic; never stop the worker over it
        print(f"profile not reported: {error}")


if __name__ == "__main__":
    main()
