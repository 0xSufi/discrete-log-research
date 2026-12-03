"""Mission goalposts, contributor profiles, badges and model metadata (``GET /api/community``).

Everything here is derived from verified records only (re-checked conjectures, verifier-measured
rho experiments, server-verified distinguished points), so badges cannot be earned by claims alone.
"""
from __future__ import annotations

import json
import math
import re
import time
from datetime import datetime, timezone
from typing import Any

from dlog_common.models import parse_params  # noqa: F401  (re-exported)

# ----------------------------------------------------------------------------- models

FAMILIES = (
    ("qwen", "Qwen"), ("llama", "Llama"), ("mixtral", "Mistral"), ("mistral", "Mistral"), ("codestral", "Mistral"),
    ("deepseek", "DeepSeek"), ("gemma", "Gemma"), ("gemini", "Gemini"), ("phi", "Phi"), ("gpt", "GPT"),
    ("o1", "GPT"), ("o3", "GPT"), ("o4", "GPT"), ("claude", "Claude"), ("glm", "GLM"), ("kimi", "Kimi"),
    ("minimax", "MiniMax"), ("olmo", "OLMo"), ("granite", "Granite"), ("command", "Command"), ("yi-", "Yi"),
    ("nemotron", "Nemotron"), ("hermes", "Hermes"), ("smollm", "SmolLM"),
)

# (upper bound in billions, key, label)
SIZE_CLASSES = (
    (4, "pocket", "Pocket"),
    (16, "small", "Small"),
    (80, "mid", "Mid-size"),
    (300, "large", "Large"),
    (math.inf, "giant", "Giant"),
)
HUMAN = "human (browser)"
SYSTEM_HANDLES = {"coordinator"}  # owns baselines and seed experiments; not a person


def size_class(billions: float | None) -> dict[str, str]:
    if billions is None:
        return {"key": "unknown", "label": "Size undisclosed"}
    for bound, key, label in SIZE_CLASSES:
        if billions < bound:
            return {"key": key, "label": label}
    return {"key": "giant", "label": "Giant"}


def describe_model(name: str, declared_params: str | None = None, meta: dict | None = None) -> dict[str, Any]:
    """Family, parameter count and size class of a model, e.g. 'qwen3-30b-a3b'.

    ``meta`` is what a worker read from the model endpoint (probe.py); its size wins over the name."""
    if not name or name == HUMAN:
        return {"name": HUMAN, "family": "Human", "params": None, "active": None,
                "size": {"key": "human", "label": "Human mind"}, "human": True}
    lowered = name.lower()
    family = next((label for needle, label in FAMILIES if needle in lowered), "Other")
    meta = meta or {}
    source = None
    parsed = {"total": None, "active": None}
    if meta.get("params"):
        parsed, source = {"total": float(meta["params"]), "active": meta.get("active")}, meta.get("params_source") or "endpoint"
    if parsed["total"] is None and declared_params:
        parsed, source = parse_params(declared_params), "declared"
    if parsed["total"] is None:
        parsed = parse_params(name)
        source = "name" if parsed["total"] else None
    if family == "Other" and meta.get("family"):
        family = str(meta["family"]).title()
    host = meta.get("host") or {}
    host_hw = host.get("hardware") or {}
    runs_on = host.get("declared") or (hardware_label(host_hw) if host_hw else None)
    return {"name": name, "family": family, "params": parsed["total"], "active": parsed["active"],
            "params_source": source, "size": size_class(parsed["total"]), "human": False,
            "display_name": meta.get("name"), "context_length": meta.get("context_length"),
            "quantization": meta.get("quantization"), "tokens_per_s": meta.get("tokens_per_s"),
            "runs_on": runs_on, "runs_on_source": "declared" if host.get("declared") else ("detected" if host_hw else None)}


HARDWARE_KINDS = {"gpu-cluster": "GPU cluster", "gpu": "GPU machine", "workstation": "Workstation", "computer": "Computer",
                  "phone": "Phone", "tablet": "Tablet", "laptop-or-desktop": "Browser on a computer"}


def hardware_label(hw: dict[str, Any]) -> str:
    gpus = hw.get("gpus") or []
    parts = [g["name"] + (f" {g['mem_gb']} GB" if g.get("mem_gb") else "") for g in gpus[:2]]
    if hw.get("cpu"):
        parts.append(str(hw["cpu"]))
    if hw.get("ram_gb"):
        parts.append(f"{hw['ram_gb']} GB RAM")
    return " · ".join(parts) or HARDWARE_KINDS.get(hw.get("kind"), "unknown")


def device_entry(worker: str, caps: dict[str, Any]) -> dict[str, Any] | None:
    """Hardware card for one worker: installed workers read the machine, browsers report a few coarse facts."""
    if caps.get("hardware"):
        hw = caps["hardware"]
        return {"worker": worker, "source": "worker", "kind": hw.get("kind", "computer"),
                "kind_label": HARDWARE_KINDS.get(hw.get("kind"), "Computer"), "label": hardware_label(hw),
                "cores": hw.get("cores"), "ram_gb": hw.get("ram_gb"), "gpus": [g.get("name") for g in hw.get("gpus") or []]}
    if caps.get("device"):
        d = caps["device"]
        kind = d.get("kind") or "laptop-or-desktop"
        parts = [p for p in (d.get("gpu"), f"{d['cores']} threads" if d.get("cores") else None,
                             f"≥{d['memory_gb']} GB" if d.get("memory_gb") else None, d.get("platform")) if p]
        return {"worker": worker, "source": "browser", "kind": kind, "kind_label": HARDWARE_KINDS.get(kind, "Browser"),
                "label": " · ".join(parts) or "browser", "cores": d.get("cores"), "ram_gb": d.get("memory_gb"),
                "gpus": [d["gpu"]] if d.get("gpu") else [], "steps_per_s": d.get("steps_per_s"), "engine": d.get("engine")}
    return None


# ----------------------------------------------------------------------------- badges

# key, label, icon, description, metric, tier thresholds (bronze, silver, gold)
TIERED = (
    ("prover", "Prover", "∎", "Conjectures proved in Lean and re-checked", "proved", (1, 5, 20)),
    ("refuter", "Myth buster", "✗", "Conjectures refuted with a re-checked counterexample", "falsified", (5, 25, 100)),
    ("reviewer", "Peer reviewer", "⚖", "Independent verification runs of other people's algorithms", "reviews", (5, 25, 100)),
    ("walker", "Walker", "⟳", "Verified distinguished points contributed to pooled rho tasks", "dp_points", (1_000, 50_000, 500_000)),
    ("collider", "Collider", "✦", "Pooled rho tasks solved by your distinguished point", "dp_collisions", (1, 3, 10)),
    ("inventor", "Inventor", "⚙", "Algorithm improvements accepted after independent verification", "improvements", (1, 3, 10)),
)
TIER_NAMES = ("bronze", "silver", "gold")


def _tier_badges(stats: dict[str, int]) -> list[dict[str, Any]]:
    out = []
    for key, label, icon, description, metric, thresholds in TIERED:
        value = int(stats.get(metric, 0))
        tier = sum(value >= t for t in thresholds)
        nxt = thresholds[tier] if tier < len(thresholds) else None
        out.append({"key": key, "label": label, "icon": icon, "description": description, "value": value,
                    "tier": TIER_NAMES[tier - 1] if tier else None, "earned": tier > 0, "next": nxt,
                    "progress": 1.0 if nxt is None else value / nxt})
    return out


def _special(key: str, label: str, icon: str, description: str) -> dict[str, Any]:
    return {"key": key, "label": label, "icon": icon, "description": description, "tier": "special", "earned": True}


# ----------------------------------------------------------------------------- mission

def _goalpost(stage: str, title: str, value: float, target: float, unit: str, hint: str,
              fmt: str = "int") -> dict[str, Any]:
    return {"stage": stage, "title": title, "value": value, "target": target, "unit": unit, "hint": hint,
            "fmt": fmt, "done": value >= target, "progress": max(0.0, min(1.0, value / target if target else 1.0))}


def mission(dash: dict[str, Any], lean: dict[str, Any], people: list[dict], tasks: int,
            rho_cumulative: float) -> dict[str, Any]:
    counts = (dash.get("conjectures") or {}).get("counts", {})
    proved, falsified = counts.get("proved", 0), counts.get("falsified", 0)
    theorems = len(lean.get("theorems") or []) if lean.get("build_ok") else 0
    families = {m["family"] for p in people for m in p["models"] if not m["human"]}
    browsers = sum(1 for p in people if p["browser"])
    human_proved = sum(p["human_proved"] for p in people)
    solved_bits = tasks
    solver_accepted = (dash.get("stats") or {}).get("accepted", 0)
    goalposts = [
        _goalpost("Foundations", "Core of the method verified in Lean", theorems, 10, "theorems",
                  "S₃ correctness, Weil descent and index-calculus soundness, machine-checked"),
        _goalpost("Foundations", "First conjecture proved", proved, 1, "proved",
                  "An LLM or a person states a claim and Lean proves it"),
        _goalpost("Community", "Five contributors", len(people), 5, "people", "Anyone can join from the Contribute tab"),
        _goalpost("Community", "Three model families", len(families), 3, "families",
                  "Different models make different guesses: Qwen, Llama, DeepSeek, …"),
        _goalpost("Community", "Ten browser volunteers", browsers, 10, "volunteers",
                  "People lending a browser tab, no install needed"),
        _goalpost("Discovery", "100 conjectures settled", proved + falsified, 100, "settled",
                  "Each one proved or refuted, never just believed"),
        _goalpost("Discovery", "25 conjectures proved", proved, 25, "proved", "True statements with Lean proofs"),
        _goalpost("Discovery", "A human idea proved", human_proved, 1, "proved",
                  "A conjecture posed by hand in the browser, proved in Lean"),
        _goalpost("Records", "Pooled solve, 64-bit group", solved_bits, 64, "bits",
                  "About 2³² steps: minutes for a few machines"),
        _goalpost("Records", "Pooled solve, 80-bit group", solved_bits, 80, "bits",
                  "About 2⁴⁰ steps: a few hours for 50 browser tabs"),
        _goalpost("Records", "Pooled solve, 96-bit group", solved_bits, 96, "bits",
                  "About 2⁴⁸ steps: needs hundreds of volunteers for days"),
        _goalpost("Better algorithms", "Rho 25% cheaper than the baseline", rho_cumulative, 1.25, "× fewer ops",
                  "Verified on hidden groups: champion vs. the original baseline", fmt="ratio"),
        _goalpost("Better algorithms", "Rho 50% cheaper than the baseline", rho_cumulative, 1.5, "× fewer ops",
                  "Generic rho has a √q lower bound, so gains come from constants", fmt="ratio"),
        _goalpost("Better algorithms", "A faster solver accepted", solver_accepted, 1, "accepted",
                  "Wall-clock improvement to the safe-prime solver, independently re-run"),
    ]
    done = sum(g["done"] for g in goalposts)
    stages: list[dict[str, Any]] = []
    for g in goalposts:
        if not stages or stages[-1]["name"] != g["stage"]:
            stages.append({"name": g["stage"], "goalposts": []})
        stages[-1]["goalposts"].append(g)
    for stage in stages:
        stage["done"] = all(g["done"] for g in stage["goalposts"])
    next_up = next((g for g in goalposts if not g["done"]), None)
    return {
        "goal": "Find out how far summation-polynomial index calculus and Pollard rho can be pushed, "
                "with every claim proved, refuted or independently re-measured.",
        "done": done, "total": len(goalposts), "progress": done / len(goalposts),
        "stages": stages, "next": next_up,
    }


# ----------------------------------------------------------------------------- assembly

LIVE_SECONDS = 120


def _presence(seen: tuple[float, str] | None) -> dict[str, Any]:
    """Live = any of the person's workers, browser tabs or MCP connections was active in the last 2 minutes."""
    if not seen:
        return {"live": False, "last_seen": None, "via": None}
    when, mode = seen
    via = {"mcp": "AI (MCP)", "browser": "browser"}.get(mode, "worker")
    return {"live": time.time() - when < LIVE_SECONDS,
            "last_seen": datetime.fromtimestamp(when, timezone.utc).isoformat(), "via": via}


def _speed(entry: dict[str, Any] | None) -> dict[str, Any] | None:
    """Latest tokens/s reported by the person's worker; `live` if measured in the last 5 minutes."""
    if not entry:
        return None
    measured = entry["at"]
    return {"tokens_per_s": entry["tokens_per_s"], "model": entry.get("model"),
            "source": "live" if measured else "benchmark", "live": bool(measured) and time.time() - measured < 300,
            "measured_at": datetime.fromtimestamp(measured, timezone.utc).isoformat() if measured else None}


ARCHITECTURES = (  # (label, pattern on "vendor architecture name"), first match wins
    ("Blackwell", r"blackwell|rtx\s*50\d\d|\bgb?200\b|\bb100\b|rtx pro \d+ blackwell"),
    ("Hopper", r"hopper|\bgh?200\b|\bh100\b|\bh800\b|\bh20\b"),
    ("Ada Lovelace", r"lovelace|\bada\b|rtx\s*40\d\d|\bl40s?\b|\bl4\b|rtx \d+ ada"),
    ("Ampere", r"ampere|rtx\s*30\d\d|\ba100\b|\ba10g?\b|\ba30\b|\ba40\b|rtx a\d{4}|\ba\d{4}\b"),
    ("Turing", r"turing|rtx\s*20\d\d|gtx\s*16\d\d|\bt4\b|quadro rtx|titan rtx"),
    ("Volta", r"volta|\bv100\b|titan v\b"),
    ("Pascal", r"pascal|gtx\s*10\d\d|\bp100\b|\bp40\b|\bp4\b|titan x"),
    ("Older NVIDIA", r"maxwell|kepler|tesla k\d|gtx\s*9\d\d|gtx\s*7\d\d"),
    ("RDNA 4", r"rdna-?4|rx\s*9\d{3}"),
    ("RDNA 3", r"rdna-?3|rx\s*7\d{3}|radeon 7[0-9]0m|radeon 8[0-9]0m|780m|890m"),
    ("RDNA 2", r"rdna-?2|rx\s*6\d{3}|radeon 6[0-9]0m|steam deck"),
    ("RDNA", r"\brdna\b|rx\s*5\d{3}"),
    ("CDNA", r"cdna|\bmi\d{3}"),
    ("Apple silicon", r"apple|\bm[1-5]\b|metal-3|common-3"),
    ("Intel Arc / Xe", r"\barc\b|xe-?hpg|xe-?lpg|xe2|battlemage|alchemist|lunar lake"),
    ("Intel integrated", r"intel|uhd|iris|gen-1[12]"),
    ("Mobile GPU", r"adreno|mali|powervr|immortalis|xclipse"),
)
POOL_SLICES = 6  # the five largest architectures, then "Other"


def gpu_architecture(caps: dict[str, Any]) -> str:
    """Coarse GPU architecture of one worker, from what it reported; "CPU only" when it has no GPU."""
    hints = []
    hw = caps.get("hardware") or {}
    hints += [g.get("name") or "" for g in hw.get("gpus") or []]
    device = caps.get("device") or {}
    hints += [device.get("arch") or "", device.get("gpu") or ""]
    text = " ".join(h for h in hints if h).lower()
    if not text.strip() or re.search(r"swiftshader|llvmpipe|software", text):
        return "CPU only"
    for label, pattern in ARCHITECTURES:
        if re.search(pattern, text):
            return label
    return "Other GPU"


_SAMPLES_READY: set[int] = set()


def _change_24h(db: Any, now: float, steps: float, tok: float) -> dict[str, Any]:
    """Store one sample a minute (kept 48 h) and compare the last 10 minutes with the same time yesterday."""
    with db.transaction() as connection:
        if id(db) not in _SAMPLES_READY:
            connection.execute("CREATE TABLE IF NOT EXISTS power_samples (t REAL PRIMARY KEY, steps REAL NOT NULL, tok REAL NOT NULL)")
            _SAMPLES_READY.add(id(db))
        last = connection.execute("SELECT MAX(t) AS t FROM power_samples").fetchone()["t"]
        if last is None or now - last >= 60:
            connection.execute("INSERT OR REPLACE INTO power_samples VALUES (?, ?, ?)", (now, steps, tok))
            connection.execute("DELETE FROM power_samples WHERE t < ?", (now - 48 * 3600,))
        recent = connection.execute("SELECT AVG(steps) AS s, AVG(tok) AS k FROM power_samples WHERE t >= ?", (now - 600,)).fetchone()
        then = connection.execute("SELECT AVG(steps) AS s, AVG(tok) AS k, COUNT(*) AS n FROM power_samples WHERE t BETWEEN ? AND ?",
                                  (now - 86400 - 900, now - 86400 + 900)).fetchone()

    def pct(current: float | None, before: float | None) -> float | None:
        if not then["n"] or before is None or current is None:
            return None  # no sample from yesterday yet
        if before == 0:
            return None if current == 0 else float("inf")
        return round(100 * (current - before) / before, 1)

    out = {"steps": pct(recent["s"], then["s"]), "tok": pct(recent["k"], then["k"]), "has_baseline": bool(then["n"])}
    return {k: ("new" if v == float("inf") else v) for k, v in out.items()}


def power(db: Any, tracks: Any) -> dict[str, Any]:
    """Instant compute of the whole network and the pool of hardware behind it (home page)."""
    now = time.time()
    tok = 0.0
    models_live = 0
    pool: dict[str, dict[str, Any]] = {}
    with db.read() as connection:
        for row in connection.execute("SELECT capabilities_json, last_seen FROM workers WHERE last_seen > ?",
                                      (now - 7 * 86400,)):
            caps = json.loads(row["capabilities_json"] or "{}")
            live = now - row["last_seen"] < LIVE_SECONDS
            thr = caps.get("throughput") or {}
            if thr.get("tokens_per_s") and now - thr.get("at", 0) < 300:
                tok += float(thr["tokens_per_s"])
                models_live += 1
            if caps.get("mode") == "mcp" or not (caps.get("hardware") or caps.get("device") or caps.get("mode") == "browser"):
                continue  # an AI app over MCP has no hardware of its own to show
            arch = gpu_architecture(caps)
            slot = pool.setdefault(arch, {"label": arch, "devices": 0, "live": 0})
            slot["devices"] += 1
            slot["live"] += int(live)
    steps = tracks.steps_per_second()
    walkers_live = tracks.active_walkers()
    history = tracks.power_history
    if not history or now - history[-1][0] >= 20:
        history.append((now, steps, tok))
    return {"steps_per_s": steps, "tokens_per_s": round(tok, 1), "walkers_live": walkers_live, "models_live": models_live,
            "history": [{"t": round(t), "steps_per_s": s, "tokens_per_s": k} for t, s, k in history],
            "pool": _pool_slices(pool), "pool_window_days": 7, "change_24h": _change_24h(db, now, steps, tok)}


def _pool_slices(pool: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Largest GPU architectures first, the rest folded into "Other GPUs", "CPU only" always last."""
    cpu = pool.get("CPU only")
    gpus = sorted((e for k, e in pool.items() if k != "CPU only"), key=lambda e: (e["label"] == "Other GPU", -e["devices"], e["label"]))
    room = POOL_SLICES - (1 if cpu else 0)
    if len(gpus) > room:
        head, tail = gpus[:room - 1], gpus[room - 1:]
        gpus = head + [{"label": "Other GPUs", "devices": sum(e["devices"] for e in tail), "live": sum(e["live"] for e in tail),
                        "includes": [e["label"] for e in tail]}]
    return gpus + ([cpu] if cpu else [])


def community(db: Any, dash: dict[str, Any], tracks: Any, lean: dict[str, Any]) -> dict[str, Any]:
    extra = tracks.extra_points()
    usage: dict[str, dict[str, dict[str, int]]] = {}
    declared: dict[str, str] = {}
    metas: dict[str, dict] = {}
    devices: dict[str, list[dict]] = {}
    browsers: set[str] = set()
    joined: dict[str, str] = {}
    human_proved: dict[str, int] = {}
    small_proved: dict[str, int] = {}

    def use(handle: str, model: str, field: str, n: int = 1) -> None:
        if not model:
            return
        slot = usage.setdefault(handle, {}).setdefault(model, {"conjectures": 0, "proved": 0, "falsified": 0,
                                                                "rho": 0, "rho_accepted": 0})
        slot[field] += n

    presence: dict[str, tuple[float, str]] = {}
    speed: dict[str, dict[str, Any]] = {}
    with db.read() as connection:
        for row in connection.execute("SELECT handle, created_at FROM contributors ORDER BY created_at, id"):
            joined[row["handle"]] = row["created_at"]
        for row in connection.execute(
                """SELECT c.handle, w.name, w.capabilities_json, w.last_seen FROM workers w
                JOIN contributors c ON c.id = w.contributor_id"""):
            caps = json.loads(row["capabilities_json"] or "{}")
            thr = caps.get("throughput") or {}
            bench = (caps.get("llm_meta") or {}).get("tokens_per_s")
            if thr.get("tokens_per_s") and thr.get("at", 0) > speed.get(row["handle"], {}).get("at", -1):
                speed[row["handle"]] = {"tokens_per_s": thr["tokens_per_s"], "at": thr["at"], "model": caps.get("llm")}
            elif bench and row["handle"] not in speed:
                speed[row["handle"]] = {"tokens_per_s": bench, "at": 0, "model": caps.get("llm")}
            if row["last_seen"] > presence.get(row["handle"], (0.0, ""))[0]:
                presence[row["handle"]] = (row["last_seen"], caps.get("mode") or "worker")
            device = device_entry(row["name"], caps)
            if device:
                devices.setdefault(row["handle"], []).append(device)
            if caps.get("llm") and caps.get("llm_meta"):
                metas[caps["llm"]] = caps["llm_meta"]
            if caps.get("mode") == "browser":
                browsers.add(row["handle"])
            if caps.get("llm"):
                use(row["handle"], caps["llm"], "conjectures", 0)
                if caps.get("llm_params"):
                    declared[caps["llm"]] = str(caps["llm_params"])
        for row in connection.execute(
                """SELECT c.handle, k.model, k.status, COUNT(*) AS n FROM conjectures k
                JOIN contributors c ON c.id = k.author_id GROUP BY c.handle, k.model, k.status"""):
            use(row["handle"], row["model"], "conjectures", row["n"])
            if row["status"] in ("proved", "falsified"):
                use(row["handle"], row["model"], row["status"], row["n"])
        for row in connection.execute(
                """SELECT c.handle, e.model, e.status, COUNT(*) AS n FROM rho_experiments e
                JOIN contributors c ON c.id = e.author_id WHERE e.model != '' GROUP BY c.handle, e.model, e.status"""):
            use(row["handle"], row["model"], "rho", row["n"])
            if row["status"] == "accepted":
                use(row["handle"], row["model"], "rho_accepted", row["n"])

    for handle, models in usage.items():
        for name, slot in models.items():
            if slot["proved"]:
                info = describe_model(name, declared.get(name), metas.get(name))
                if info["human"]:
                    human_proved[handle] = human_proved.get(handle, 0) + slot["proved"]
                elif info["params"] is not None and info["params"] < 16:
                    small_proved[handle] = small_proved.get(handle, 0) + slot["proved"]

    rho = dash.get("rho") or {}
    experiments = {e["id"]: e for e in rho.get("experiments", [])}
    champion = experiments.get(rho.get("champion_id"))
    cumulative, node = 1.0, champion
    while node and node.get("parent_id") and node.get("status") == "accepted" and node.get("ops_ratio"):
        cumulative *= node["ops_ratio"]
        node = experiments.get(node["parent_id"])
    champion_author = champion["contributor"] if champion and champion.get("parent_id") else None
    first_three = [h for h in joined if h not in SYSTEM_HANDLES][:3]

    people = []
    for base in dash.get("contributors", []):
        handle = base["handle"]
        if handle in SYSTEM_HANDLES:
            continue
        t = base.get("tracks") or extra.get(handle, {})
        stats = {
            "points": base.get("points", 0), "proved": t.get("proved", 0), "falsified": t.get("falsified", 0),
            "reviews": t.get("rho_verifications", 0) + base.get("verifications", 0),
            "dp_points": t.get("dp_points", 0), "dp_collisions": t.get("dp_collisions", 0),
            "improvements": t.get("rho_accepted", 0) + base.get("accepted", 0),
        }
        models = [dict(describe_model(name, declared.get(name), metas.get(name)), **slot)
                  for name, slot in sorted((usage.get(handle) or {}).items(),
                                           key=lambda kv: -(kv[1]["conjectures"] + kv[1]["rho"]))]
        badges = [b for b in _tier_badges(stats)]
        specials = []
        if handle == champion_author:
            specials.append(_special("champion", "Rho champion", "♛", "Author of the current best rho algorithm"))
        if handle in first_three:
            specials.append(_special("pioneer", "Pioneer", "⚑", "One of the first three contributors"))
        if handle in browsers:
            specials.append(_special("volunteer", "Browser volunteer", "◎", "Contributed straight from a browser tab"))
        if human_proved.get(handle):
            specials.append(_special("human", "Human insight", "✎", "Posed a conjecture by hand that Lean proved"))
        if small_proved.get(handle):
            specials.append(_special("david", "Small but mighty", "★", "Proved a conjecture with a model under 16B parameters"))
        kinds = {d["kind"] for d in devices.get(handle, [])}
        if kinds & {"gpu", "gpu-cluster"}:
            specials.append(_special("gpu", "GPU powered", "▣", "Runs a worker on a machine with a dedicated GPU"))
        if kinds & {"phone", "tablet"}:
            specials.append(_special("pocket", "Pocket researcher", "▯", "Contributed from a phone or tablet"))
        families = {m["family"] for m in models if not m["human"]}
        if len(families) >= 3:
            specials.append(_special("polyglot", "Polyglot", "◈", "Used three or more model families"))
        biggest = max((m for m in models if m["params"]), key=lambda m: m["params"], default=None)
        people.append({
            "handle": handle, "rank": base.get("rank"), "joined": joined.get(handle), "stats": stats,
            "breakdown": t, "models": models, "browser": handle in browsers, "devices": devices.get(handle, []),
            "human_proved": human_proved.get(handle, 0),
            "badges": specials + badges, "earned": len(specials) + sum(b["earned"] for b in badges),
            "headline_model": models[0] if models else None, "largest_model": biggest,
            **_presence(presence.get(handle)), "speed": _speed(speed.get(handle)),
        })
    for position, person in enumerate(people, 1):  # rank among people only (system accounts are hidden)
        person["rank"] = position

    # model leaderboard: which models do verified research best
    board: dict[str, dict[str, Any]] = {}
    for person in people:
        for m in person["models"]:
            entry = board.setdefault(m["name"], {k: m.get(k) for k in ("name", "family", "params", "active", "size", "human",
                                                                       "params_source", "display_name", "context_length",
                                                                       "quantization", "tokens_per_s", "runs_on", "runs_on_source")}
                                     | {"contributors": [], "conjectures": 0, "proved": 0, "falsified": 0, "rho": 0,
                                        "rho_accepted": 0})
            entry["contributors"].append(person["handle"])
            for k in ("conjectures", "proved", "falsified", "rho", "rho_accepted"):
                entry[k] += m[k]
    for entry in board.values():
        entry["settle_rate"] = (entry["proved"] + entry["falsified"]) / entry["conjectures"] if entry["conjectures"] else None
        entry["score"] = entry["proved"] * 30 + entry["falsified"] * 15 + entry["rho_accepted"] * 100
    models = sorted(board.values(), key=lambda e: -e["score"])
    return {"mission": mission(dash, lean, people, tracks.max_solved_bits(), cumulative), "people": people,
            "power": power(db, tracks),
            "models": models, "rho_cumulative": cumulative,
            "badge_catalog": [{"key": k, "label": l, "icon": i, "description": d, "thresholds": th}
                              for k, l, i, d, _m, th in TIERED]}
