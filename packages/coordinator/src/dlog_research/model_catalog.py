"""The model list behind the Lite tab's "model you connect" picker (``GET /api/models``).

Pulled once a day from OpenRouter's public model directory (no key needed), which lists current
commercial models and hosted open-weight ones. Only the coordinator talks to OpenRouter; visitors'
browsers get the cached copy. The last good copy is kept on disk next to the database, so a restart
while offline still has a list, and a short built-in list covers a coordinator that has never
reached the directory.

"Popular" (shown before the visitor types anything) is the newest few models of the major labs;
the directory publishes no usage ranking. Typing searches everything. Sizes come from the model
name (``…-235b-a22b``) or a small table of published counts; closed models have none.

Set ``DLOG_MODEL_DIRECTORY=""`` to never fetch (tests, air-gapped coordinators).
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

DIRECTORY = "https://openrouter.ai/api/v1/models"
REFRESH_SECONDS = 24 * 3600
RETRY_SECONDS = 3600

# lab prefix in the directory -> display name, in the order the picker groups them; the number is
# how many of the lab's newest models count as popular
LABS: dict[str, tuple[str, int]] = {
    "anthropic": ("Anthropic", 10), "openai": ("OpenAI", 8), "google": ("Google", 7), "x-ai": ("xAI", 4),
    "z-ai": ("Z.ai", 6), "moonshotai": ("Moonshot", 4), "deepseek": ("DeepSeek", 5), "qwen": ("Qwen", 7),
    "amazon": ("Amazon", 3), "thinkingmachines": ("Thinking Machines", 4), "minimax": ("MiniMax", 4),
    "mistralai": ("Mistral", 5), "meta-llama": ("Meta", 4),
}
# published parameter counts the names don't carry (total-Aactive for mixture-of-experts)
KNOWN_SIZES = {
    "amazon/ergo-1.0": "1.1T-A55B", "thinkingmachines/inkling": "975B-A41B", "thinkingmachines/inkling-small": "276B-A12B",
    "thinkingmachines/inkling-2-small": "594B-A17B", "moonshotai/kimi-k2": "1T-A32B", "meta-llama/llama-4-maverick": "400B-A17B",
    "meta-llama/llama-4-scout": "109B-A17B", "deepseek/deepseek-v3": "671B-A37B", "deepseek/deepseek-r1": "671B-A37B",
    "z-ai/glm-4.5": "355B-A32B", "z-ai/glm-4.5-air": "106B-A12B", "minimax/minimax-m2": "230B-A10B",
}
# kept searchable but left out of "popular": dated snapshots, experiments, safety classifiers, niche variants
NOT_POPULAR = re.compile(r"[-\s]\d{4}(?:\d{2})?$|\(\d{4}\)|-exp\b|vision-exp|guard|legal|-preview$", re.I)
HF_API = "https://huggingface.co/api/models/{}?expand=safetensors"
SIZE_IN_NAME = re.compile(r"(?<![a-z0-9.])(\d+(?:\.\d+)?)([tbm])(?:-a(\d+(?:\.\d+)?)b)?(?![a-z0-9])")

FALLBACK = [  # used only until the directory has been reached once
    ("anthropic", "claude-opus-5.5", "Claude Opus 5.5"), ("anthropic", "claude-fable-5.2", "Claude Fable 5.2"),
    ("anthropic", "claude-sonnet-5.5", "Claude Sonnet 5.5"), ("anthropic", "claude-haiku-5.5", "Claude Haiku 5.5"),
    ("openai", "gpt-6.2-astra", "GPT-6.2 Astra"), ("google", "gemini-4-neon", "Gemini 4 Neon"), ("x-ai", "grok-4.7", "Grok 4.7"),
    ("z-ai", "glm-5.4", "GLM 5.4"), ("amazon", "ergo-1.0", "Ergo"), ("thinkingmachines", "inkling", "Inkling"),
]


def _size(slug: str) -> str | None:
    """'qwen/qwen3.8-2.4t-a95b' -> '2.4T-A95B'; 'amazon/ergo-1.0' -> '1.1T-A55B' (table, exact names only)."""
    base = re.sub(r"-\d{4}(?:\d{2})?$", "", slug)  # dated snapshots share their model's size
    if base in KNOWN_SIZES:
        return KNOWN_SIZES[base]
    match = SIZE_IN_NAME.search(slug.split("/", 1)[1])
    if not match:
        return None
    total = f"{match.group(1)}{match.group(2).upper()}"
    return f"{total}-A{match.group(3)}B" if match.group(3) else total


def _billions(n: float) -> str:
    """Parameter count -> '753B', '2.8T', '27B', '1.5B'."""
    b = n / 1e9
    if b >= 1000:
        return f"{b / 1000:.1f}".rstrip("0").rstrip(".") + "T"
    return (f"{b:.0f}" if b >= 10 else f"{b:.1f}".rstrip("0").rstrip(".")) + "B"


def _name(entry: dict[str, Any]) -> str:
    return re.sub(r"^[^:]{1,40}:\s*", "", entry.get("name") or entry["id"])  # "Anthropic: Claude Opus 5.5" -> "Claude Opus 5.5"


def build(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Directory entries -> picker models: aliases (~…-latest) and variants (:batch, :free) dropped."""
    models = []
    for e in entries:
        slug = str(e.get("id", ""))
        if not slug or "/" not in slug or slug.startswith("~") or ":" in slug:
            continue
        lab = slug.split("/", 1)[0]
        vendor = LABS[lab][0] if lab in LABS else (e.get("name", "").split(":", 1)[0].strip() if ":" in e.get("name", "") else lab)
        is_open = bool(e.get("is_open_weight"))
        models.append({"id": slug.split("/", 1)[1], "name": _name(e), "vendor": vendor, "lab": lab, "open": is_open,
                       "size": _size(slug) if is_open else None, "created": int(e.get("created") or 0),
                       "hf": e.get("hugging_face_id") or None if is_open else None})
    newest: dict[str, list[dict[str, Any]]] = {}
    for m in sorted(models, key=lambda m: -m["created"]):
        if NOT_POPULAR.search(m["id"]) or NOT_POPULAR.search(m["name"]):
            continue
        newest.setdefault(m["lab"], []).append(m)
    for lab, (_, count) in LABS.items():
        for m in newest.get(lab, [])[:count]:
            m["popular"] = True
    order = {lab: i for i, lab in enumerate(LABS)}
    models.sort(key=lambda m: (order.get(m["lab"], len(order)), m["vendor"].lower(), -m["created"]))
    return models


class ModelCatalog:
    def __init__(self, cache_file: Path | None = None) -> None:
        self.url = os.getenv("DLOG_MODEL_DIRECTORY", DIRECTORY)
        self.cache_file = cache_file
        self._lock = threading.Lock()
        self._models: list[dict[str, Any]] | None = None
        self._updated: float | None = None
        self._next_try = 0.0
        self._fetching = False
        self._hf_sizes: dict[str, str | None] = {}  # Hugging Face repo -> total size, looked up once
        if cache_file and cache_file.exists():
            try:
                saved = json.loads(cache_file.read_text())
                self._models, self._updated = saved["models"], saved["updated"]
                self._hf_sizes = saved.get("hf_sizes", {})
                self._next_try = self._updated + REFRESH_SECONDS
            except Exception:
                pass

    def _fetch(self) -> None:
        try:
            request = urllib.request.Request(self.url, headers={"User-Agent": "dlog-coordinator", "Accept": "application/json"})
            with urllib.request.urlopen(request, timeout=30) as response:
                models = build(json.load(response)["data"])
            if len(models) < 20:
                raise ValueError("directory returned too few models")
            self._fill_sizes(models)
            with self._lock:
                self._models, self._updated = models, time.time()
                self._next_try = self._updated + REFRESH_SECONDS
            if self.cache_file:
                tmp = self.cache_file.with_suffix(".tmp")
                tmp.write_text(json.dumps({"updated": self._updated, "models": models, "hf_sizes": self._hf_sizes}))
                tmp.replace(self.cache_file)
        except Exception:
            with self._lock:
                self._next_try = time.time() + RETRY_SECONDS
        finally:
            self._fetching = False

    def _fill_sizes(self, models: list[dict[str, Any]]) -> None:
        """Open-weight models whose name gives no size: total parameters from Hugging Face (popular ones
        only, each repository asked once, a request every half second)."""
        for m in models:
            repo = m.get("hf")
            if m["size"] or not repo or not m.get("popular"):
                continue
            if repo not in self._hf_sizes:
                try:
                    request = urllib.request.Request(HF_API.format(repo), headers={"User-Agent": "dlog-coordinator"})
                    with urllib.request.urlopen(request, timeout=15) as response:
                        total = (json.load(response).get("safetensors") or {}).get("total")
                    self._hf_sizes[repo] = _billions(total) if total else None
                except Exception:
                    continue  # try again at the next refresh
                time.sleep(0.5)
            m["size"] = self._hf_sizes.get(repo)
        for m in models:  # the rest reuse sizes already known for the same repository
            if not m["size"] and m.get("hf"):
                m["size"] = self._hf_sizes.get(m["hf"])

    def get(self) -> dict[str, Any]:
        with self._lock:
            due = bool(self.url) and time.time() >= self._next_try and not self._fetching
            if due:
                self._fetching = True
            models, updated = self._models, self._updated
        if due:  # refresh in the background; this request gets the current copy
            threading.Thread(target=self._fetch, daemon=True, name="model-directory").start()
        if models is None:
            models = [{"id": slug, "name": name, "vendor": LABS[lab][0], "lab": lab, "open": lab in ("z-ai", "amazon", "thinkingmachines"),
                       "size": _size(f"{lab}/{slug}") if lab in ("z-ai", "amazon", "thinkingmachines") else None, "created": 0, "popular": True}
                      for lab, slug, name in FALLBACK]
        return {"updated": updated, "source": "OpenRouter model directory" if updated else "built-in list", "models": models}
