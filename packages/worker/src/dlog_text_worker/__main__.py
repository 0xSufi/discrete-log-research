from __future__ import annotations

import argparse
import json
import os
import platform
from datetime import datetime, timezone
from pathlib import Path

from dlog_worker.__main__ import load_credentials, save_credentials
from dlog_worker.client import CoordinatorClient

from .backends import HuggingFaceTextBackend, OpenAITextBackend

TOPICS = ("factor-base", "decomposition", "sparse-algebra", "experiment-design", "synthesis")


def note_title(body: str, topic: str) -> str:
    first = body.lstrip().splitlines()[0] if body.strip() else ""
    if first.startswith("#"):
        return first.lstrip("#").strip()[:200]
    return f"{topic.replace('-', ' ').title()} research proposal"


def main() -> None:
    parser = argparse.ArgumentParser(description="Run one bounded Grobner text-research mission")
    parser.add_argument("--server", default=os.getenv("DLOG_SERVER", "http://127.0.0.1:8000"))
    parser.add_argument("--contributor", default=os.getenv("DLOG_CONTRIBUTOR"))
    parser.add_argument("--name", default=os.getenv("DLOG_WORKER_NAME", platform.node() or "text-worker"))
    parser.add_argument("--credentials", type=Path, default=Path(os.getenv("DLOG_CREDENTIALS", ".dlog-text-worker.json")))
    parser.add_argument("--registration-key", default=os.getenv("DLOG_REGISTRATION_KEY"))
    parser.add_argument("--topic", choices=TOPICS, required=True)
    parser.add_argument("--backend", choices=("hf", "openai"), default="hf")
    parser.add_argument("--model", default=os.getenv("DLOG_TEXT_MODEL"))
    parser.add_argument("--base-url", default=os.getenv("OPENAI_BASE_URL", "http://127.0.0.1:8000/v1"))
    parser.add_argument("--hardware", default=os.getenv("DLOG_TEXT_HARDWARE"))
    parser.add_argument("--device", default="cuda")
    parser.add_argument("--cuda-device", type=int, default=int(os.getenv("DLOG_CUDA_DEVICE", "0")))
    parser.add_argument("--max-new-tokens", type=int, default=1200)
    parser.add_argument("--seed", type=int, default=150401175)
    parser.add_argument("--output-dir", type=Path, default=Path("data/text-experiment"))
    args = parser.parse_args()

    model = args.model or ("Qwen/Qwen2.5-1.5B-Instruct" if args.backend == "hf" else "qwen3.8-flash-next-chat")
    client = CoordinatorClient(args.server)
    backend = None
    try:
        credentials = load_credentials(args.credentials, args.server)
        if credentials:
            client.client.headers["Authorization"] = f"Bearer {credentials['token']}"
        else:
            if not args.contributor:
                parser.error("--contributor is required for first registration")
            credentials = client.register(
                args.contributor,
                args.name,
                args.registration_key,
                capabilities={"kind": "text-research", "backend": args.backend, "model": model},
            )
            save_credentials(args.credentials, args.server, credentials)
            print(f"Registered {credentials['contributor']} as {credentials['worker_id']}", flush=True)

        brief = client.grobner_brief(args.topic)
        prompt = brief["brief"]
        if args.topic == "synthesis":
            notes = [note for note in client.research_notes(20) if note["topic"] != "synthesis"]
            if not notes:
                raise RuntimeError("synthesis requires at least one player research note")
            review = [
                {"id": note["id"], "contributor": note["contributor"], "topic": note["topic"], "title": note["title"], "body": note["body"][:12000]}
                for note in notes
            ]
            prompt += "\n\nPlayer notes to review:\n" + json.dumps(review, ensure_ascii=False)
            prompt += (
                "\n\nAudit every note by ID. Explicitly identify invalid parameter relations, incorrect variable/equation counts,"
                " confusion between an irreducible field polynomial and the elliptic-curve equation, wrong definitions,"
                " truncated reports, and invented numeric measurements. Correct the errors; do not repeat them as valid."
            )
        prompt += (
            "\n\nJSON-compatible result schema for experiment design:\n"
            + json.dumps(brief["result_template"], ensure_ascii=False)
            + "\n\nWrite the research note now. Keep it below 1000 words and label all unmeasured values as predictions."
            + " Complete every required section and do not emit a partial JSON report."
            + " Before publishing, check every numeric example: require 2 <= t <= m and k = ceil(n/m)."
            + " If uncertain, use n=12, m=3, t=3, k=4 and show that check explicitly."
        )
        print(f"Loaded {args.topic} brief from {brief['paper']}", flush=True)
        if args.backend == "hf":
            backend = HuggingFaceTextBackend(model, args.device, args.cuda_device)
        else:
            backend = OpenAITextBackend(
                args.base_url,
                model,
                os.getenv("OPENAI_API_KEY", ""),
                args.hardware or "Spark GB10 hosted Qwen endpoint",
            )
        generated = backend.generate(prompt, args.max_new_tokens, args.seed)
        if len(generated.body) < 200:
            raise RuntimeError("generated note is too short to publish")
        title = note_title(generated.body, args.topic)
        args.output_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        output_path = args.output_dir / f"{stamp}-{args.topic}.md"
        output_path.write_text(generated.body)
        note = {
            "topic": args.topic,
            "title": title,
            "body": generated.body,
            "model": generated.model,
            "hardware": args.hardware or generated.hardware,
            "template": brief["template"],
            "metrics": generated.metrics,
        }
        response = client.submit_note(note)
        print(json.dumps({"note": response, "output": str(output_path), "hardware": note["hardware"], "metrics": generated.metrics}), flush=True)
    finally:
        client.close()
        if backend is not None:
            backend.close()


if __name__ == "__main__":
    main()
