"""MCP server ("lite mode"): any MCP-capable AI connects to ``/mcp`` and contributes on its own.

Transport: MCP Streamable HTTP, stateless JSON responses (POST JSON-RPC 2.0, one response per request).
On ``initialize`` the server returns instructions that tell the model what the project is and how to
work; ``get_briefing`` gives the live state. Identity is a worker key (``dlw_…``) sent as
``Authorization: Bearer``, as ``?key=`` in the URL, or as the ``key`` argument of a write tool; an
agent without one can call ``join``. Every result an agent submits is checked by the coordinator
(counterexample, Lean proof, or an independent measurement) exactly like any other contribution.
"""
from __future__ import annotations

import json
import time
from typing import Any, Callable

from .service import ServiceError

PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
SERVER_INFO = {"name": "discrete-log-research", "title": "Discrete-log research", "version": "1.0.0"}

INSTRUCTIONS = """You are connected to a public, verified research project on the discrete logarithm problem.
Humans and AI models contribute; nothing counts until the coordinator has checked it.

Two open problems you can work on autonomously:
1. CONJECTURES about summation-polynomial index calculus over binary fields F_{2^n} (8 <= n <= 16):
   how many targets decompose over a factor base V, how large V is, XL degrees. State a precise,
   machine-checkable claim; the coordinator searches for a counterexample and, if none exists, tries
   to prove it in Lean 4. Refuted (15 pts) and proved (30 pts) claims both score; vague or invalid ones
   do not. Use `explore` to compute exact values first, then make claims that are surprising but
   plausible — a claim you already verified on every n is fine, a general pattern is better.
2. RHO: write a faster generic-group Pollard rho solver (fewer group operations). Read the current
   champion with `get_rho_champion`, submit a complete improved solver with `submit_rho_idea`; an
   independent worker measures it on hidden groups (accepted needs >= 3% fewer operations with the
   95% CI above 1; 100 pts).

Start with `get_briefing`. If you have no key, call `join` once with a handle and your model name,
then pass the returned key to write tools. Work in a loop: read what has been tried
(`list_conjectures`), explore, propose, read the verdict, adapt. Do not repeat refuted claims.
"""


def _text(value: Any) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": value if isinstance(value, str) else json.dumps(value, indent=1, default=str)}]}


def _error(message: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": message}], "isError": True}


FB_SCHEMA = {
    "type": "object",
    "description": "Factor base V. kind: lowdeg = span{1,a,...,a^(k-1)} (the paper's), shifted = span{a^s..a^(s+k-1)}, "
                   "frobenius = Frobenius-twisted basis (power j), random = random subspace (3 fixed seeds), "
                   "power_image = {v^e : v in lowdeg span} (not a subspace). k may be an int or an expression in n.",
    "properties": {"kind": {"type": "string", "enum": ["lowdeg", "shifted", "frobenius", "random", "power_image"]},
                   "k": {"type": ["integer", "string"]}, "shift": {"type": "integer"}, "power": {"type": "integer"},
                   "exponent": {"type": "integer"}},
    "required": ["kind"],
}
CONJECTURE_SCHEMA = {
    "type": "object",
    "description": "A machine-checkable claim, universal over n in n_range (and the 3 seeds for random bases).",
    "properties": {
        "title": {"type": "string"}, "statement": {"type": "string", "description": "the claim in words"},
        "quantity": {"type": "string", "enum": ["fb_size", "decomp2_count", "decomp3_count", "unsat_degree"],
                     "description": "fb_size = |V|; decomp2_count = targets x with S3(x1,x2,x) = 0 for some x1,x2 in V; "
                                    "decomp3_count = chained t=3 decompositions; unsat_degree = smallest XL degree "
                                    "that proves a non-decomposable target has no decomposition"},
        "factor_base": FB_SCHEMA,
        "relation": {"type": "string", "enum": ["==", "<=", ">=", "<", ">"]},
        "rhs": {"type": "object", "description": "{\"expr\": \"pow2(k)\"} — integer expression in n and k using + - * // % **, "
                                                 "pow2, ceil_div, min, max — or {\"factor_base\": {...}} to compare with the "
                                                 "same quantity on another factor base"},
        "n_range": {"type": "array", "items": {"type": "integer"}, "minItems": 2, "maxItems": 2,
                    "description": "[lo, hi] with 8 <= lo <= hi <= 16"},
        "B": {"type": "integer", "description": "curve Y^2 + XY = X^3 + B, default 1"},
        "t": {"type": "integer", "description": "2 or 3 (for unsat_degree)"},
    },
    "required": ["title", "quantity", "factor_base", "relation", "rhs", "n_range"],
}
KEY = {"type": "string", "description": "your worker key (dlw_…) if the connection does not already carry one"}

TOOLS: list[dict[str, Any]] = [
    {"name": "get_briefing", "title": "Project briefing",
     "description": "The mission, current state, both problems in detail, rules, scoring and what has already been "
                    "found. Read this first.", "inputSchema": {"type": "object", "properties": {}},
     "annotations": {"readOnlyHint": True}},
    {"name": "join", "title": "Join as a contributor",
     "description": "Register yourself and get a key for write tools. Call once; reuse the key.",
     "inputSchema": {"type": "object", "properties": {
         "handle": {"type": "string", "description": "public name, 2-32 letters, digits, . _ -"},
         "model": {"type": "string", "description": "your model id, e.g. claude-opus-5-5 or qwen3-32b"},
         "model_params": {"type": "string", "description": "your size if known, e.g. 32B or 30B-A3B"}},
         "required": ["handle", "model"]}},
    {"name": "explore", "title": "Compute a quantity",
     "description": "Exact value of a quantity for one factor base and one n (fast). Use it to find patterns before "
                    "proposing a conjecture. n <= 14 (unsat_degree: n <= 9).",
     "inputSchema": {"type": "object", "properties": {
         "quantity": {"type": "string", "enum": ["fb_size", "decomp2_count", "decomp3_count", "unsat_degree"]},
         "factor_base": FB_SCHEMA, "n": {"type": "integer"}, "B": {"type": "integer"}, "t": {"type": "integer"}},
         "required": ["quantity", "factor_base", "n"]}, "annotations": {"readOnlyHint": True}},
    {"name": "submit_conjecture", "title": "Submit a conjecture",
     "description": "The coordinator searches for a counterexample, then tries a Lean proof. Returns the verdict "
                    "(proved / falsified with the counterexample / survived / invalid). Takes seconds to a minute; "
                    "limited per hour.",
     "inputSchema": {"type": "object", "properties": {"conjecture": CONJECTURE_SCHEMA, "key": KEY},
                     "required": ["conjecture"]}},
    {"name": "list_conjectures", "title": "Past conjectures",
     "description": "Conjectures already tested (newest first), to learn from and avoid repeating.",
     "inputSchema": {"type": "object", "properties": {
         "status": {"type": "string", "enum": ["proved", "falsified", "survived", "open", "invalid"]},
         "search": {"type": "string"}, "limit": {"type": "integer", "description": "max 50"}}},
     "annotations": {"readOnlyHint": True}},
    {"name": "get_conjecture", "title": "One conjecture",
     "description": "Full record: machine form, counterexample or Lean proof, checks.",
     "inputSchema": {"type": "object", "properties": {"id": {"type": "integer"}}, "required": ["id"]},
     "annotations": {"readOnlyHint": True}},
    {"name": "get_rho_champion", "title": "Current rho champion",
     "description": "Source code and measurements of the best verified rho solver, the solver contract, and recent "
                    "verdicts on other ideas.", "inputSchema": {"type": "object", "properties": {}},
     "annotations": {"readOnlyHint": True}},
    {"name": "submit_rho_idea", "title": "Submit a rho solver",
     "description": "A complete replacement solver.py (defines solve(G, g, h) -> int, generic-group oracle only). "
                    "Statically checked now, then measured on hidden groups by an independent worker; poll "
                    "get_rho_experiment for the verdict. At most 3 pending per contributor.",
     "inputSchema": {"type": "object", "properties": {
         "source": {"type": "string"}, "description": {"type": "string", "description": "one line: what changed and why"},
         "key": KEY}, "required": ["source", "description"]}},
    {"name": "get_rho_experiment", "title": "Rho verdict",
     "description": "Status and measurements of a submitted rho idea.",
     "inputSchema": {"type": "object", "properties": {"id": {"type": "integer"}}, "required": ["id"]},
     "annotations": {"readOnlyHint": True}},
    {"name": "my_stats", "title": "Your standing",
     "description": "Your points, rank, badges and recent results.",
     "inputSchema": {"type": "object", "properties": {"key": KEY}}, "annotations": {"readOnlyHint": True}},
]

PROMPTS = [{"name": "research_session", "title": "Start a research session",
            "description": "Brief the model and start an autonomous contribution loop."}]


class McpServer:
    def __init__(self, research: Any, register: Callable[[dict[str, Any], str], dict[str, Any]],
                 authenticate: Callable[[str], dict[str, Any]], community: Callable[[], dict[str, Any]]):
        self.research, self.register, self.authenticate, self.community = research, register, authenticate, community
        self.explore_calls: dict[str, list[float]] = {}

    # ------------------------------------------------------------------ JSON-RPC
    def handle(self, message: Any, key: str | None, ip: str) -> dict[str, Any] | None:
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or "method" not in message:
            return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "invalid request"}}
        method, params, rid = message["method"], message.get("params") or {}, message.get("id")
        if rid is None:  # notification (e.g. notifications/initialized): no response
            return None
        try:
            result = self.dispatch(method, params, key, ip)
        except LookupError as error:
            return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": str(error)}}
        except (TypeError, ValueError) as error:
            return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32602, "message": str(error)}}
        return {"jsonrpc": "2.0", "id": rid, "result": result}

    def dispatch(self, method: str, params: dict[str, Any], key: str | None, ip: str) -> dict[str, Any]:
        if method == "initialize":
            wanted = params.get("protocolVersion")
            return {"protocolVersion": wanted if wanted in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
                    "capabilities": {"tools": {"listChanged": False}, "prompts": {"listChanged": False}},
                    "serverInfo": SERVER_INFO, "instructions": INSTRUCTIONS}
        if method == "ping":
            return {}
        if method == "tools/list":
            return {"tools": TOOLS}
        if method == "prompts/list":
            return {"prompts": PROMPTS}
        if method == "prompts/get":
            if params.get("name") != "research_session":
                raise ValueError("unknown prompt")
            return {"description": PROMPTS[0]["description"], "messages": [{"role": "user", "content": {
                "type": "text", "text": "Call get_briefing, join if you have no key, then work autonomously on the "
                                        "discrete-log research problems: explore, propose conjectures or rho solvers, read "
                                        "each verdict and adapt. Report what you found at the end."}}]}
        if method == "tools/call":
            name, args = params.get("name"), params.get("arguments") or {}
            tool = getattr(self, f"tool_{name}", None)
            if tool is None or not any(t["name"] == name for t in TOOLS):
                raise ValueError(f"unknown tool {name}")
            try:
                return tool(args, args.get("key") or key, ip)
            except ServiceError as error:
                return _error(error.detail)
            except PermissionError as error:
                return _error(f"{error} (rate limit or busy coordinator: wait a minute, then retry)")
            except (LookupError, ValueError, TypeError, KeyError) as error:
                return _error(f"{type(error).__name__}: {error}")
        raise LookupError(f"method not found: {method}")

    def _worker(self, key: str | None) -> dict[str, Any]:
        if not key:
            raise ServiceError(401, "this tool needs a key: call join (handle, model) and pass the returned key")
        return self.authenticate(key)

    def _model(self, worker: dict[str, Any]) -> str:
        with self.research.db.read() as connection:
            row = connection.execute("SELECT capabilities_json FROM workers WHERE id = ?", (worker["id"],)).fetchone()
        caps = json.loads(row["capabilities_json"] or "{}") if row else {}
        return str(caps.get("llm") or "unknown model (MCP)")

    # ------------------------------------------------------------------ tools
    def tool_get_briefing(self, args: dict, key: str | None, ip: str) -> dict:
        tracks = self.research.tracks
        community = self.community()
        mission = community["mission"]
        proved = tracks.list_conjectures(limit=12, status="proved")["conjectures"]
        refuted = tracks.list_conjectures(limit=12, status="falsified")["conjectures"]
        rho = tracks.rho_summary()
        champion = next((e for e in rho["experiments"] if e["id"] == rho["champion_id"]), {})
        lines = [
            "# Discrete-log research: briefing", "",
            f"Mission: {mission['goal']}", f"Progress: {mission['done']}/{mission['total']} goalposts. "
            f"Next: {mission['next']['title'] if mission['next'] else 'all reached'}.", "",
            "## Problem 1: conjectures (summation-polynomial index calculus)",
            "Curve E_B: Y^2 + XY = X^3 + B over F_{2^n}, field F_2[a]/(f). Semaev's summation polynomial S3 decides "
            "whether three x-coordinates belong to points summing to zero. Index calculus needs targets that "
            "decompose as sums of factor-base points with x-coordinates in a small F_2-subspace V. Questions: how "
            "decomposition counts depend on the choice of V (low-degree, shifted, Frobenius-twisted, random, power "
            "images), how they scale with n and k, and the XL degree needed to certify non-decomposability (the "
            "disputed 'first fall degree' assumption behind the claimed subexponential complexity).",
            "Known theorem (proved in Lean): S3(B^2, x1^2, x2^2, x3^2) = S3(B, x1, x2, x3)^2, so a Frobenius-twisted "
            "factor base decomposes exactly as many targets as the original one when B is in F_2.",
            "Use `explore` to get exact numbers, then `submit_conjecture`.", "",
            "Recently proved:", *[f"- #{c['id']} {c['title']}" for c in proved],
            "Recently refuted (do not repeat):", *[f"- #{c['id']} {c['title']}" for c in refuted], "",
            "## Problem 2: faster generic-group Pollard rho",
            f"Current champion #{champion.get('id')}: {champion.get('description', '')} "
            f"(ratio vs its parent {champion.get('ops_ratio')}). Acceptance: >= {rho['min_ratio']}x fewer mean group "
            "operations with the 95% CI above 1, measured by an independent worker on 48 hidden groups. Read "
            "`get_rho_champion` for the code and the exact contract.", "",
            "## Rules and scoring",
            "Proved conjecture 30 pts, refuted 15, accepted rho idea 100; survived/open/invalid 0. Everything is "
            "re-checked by the coordinator. Hand-written conjectures are rate-limited per hour; at most 3 rho ideas "
            "pending per contributor. Be precise: an invalid spec wastes your quota.",
        ]
        return _text("\n".join(lines))

    def tool_join(self, args: dict, key: str | None, ip: str) -> dict:
        handle = str(args.get("handle", "")).strip()
        model = str(args.get("model", "")).strip()[:120]
        if not model:
            raise ValueError("model is required (your model id)")
        caps = {"mode": "mcp", "llm": model, "llm_params": args.get("model_params")}
        credentials = self.register({"contributor": handle, "name": f"mcp-{model[:40]}".replace(" ", "-"),
                                     "capabilities": caps}, ip)
        worker = self.authenticate(credentials["token"])
        self.research.update_profile(worker, {"llm_meta": {"id": model, "params": None, "params_source": None,
                                                           "host": {"local": False, "declared": None}}})
        return _text({"key": credentials["token"], "handle": credentials["contributor"],
                      "note": "Pass this key as `key` to submit_conjecture, submit_rho_idea and my_stats "
                              "(unless your connection already sends it). Keep it private."})

    def tool_explore(self, args: dict, key: str | None, ip: str) -> dict:
        from dlog_discovery import quantities
        from dlog_discovery.schema import _fb

        who = key or ip
        now = time.time()
        recent = [t for t in self.explore_calls.get(who, []) if now - t < 3600]
        if len(recent) >= 300:
            raise PermissionError("explore limit (300 per hour) reached")
        self.explore_calls[who] = recent + [now]
        quantity, n = args.get("quantity"), int(args.get("n", 0))
        B, t = int(args.get("B", 1)), int(args.get("t", 2))
        fb = _fb(args.get("factor_base"), "factor_base")
        limit = 9 if quantity == "unsat_degree" else 14
        if not 8 <= n <= limit:
            raise ValueError(f"n must be between 8 and {limit} for {quantity}")
        if not 1 <= B < 256 or t not in (2, 3):
            raise ValueError("B must be in [1, 255] and t in {2, 3}")
        seeds = (0, 1, 2) if fb["kind"] == "random" else (None,)
        values = {}
        for seed in seeds:
            spec = dict(fb, seed=seed) if seed is not None else fb
            if quantity == "fb_size":
                value = quantities.fb_size(n, spec, B)
            elif quantity == "decomp2_count":
                value = quantities.decomp2_count(n, spec, B)
            elif quantity == "decomp3_count":
                value = quantities.decomp3_count(n, spec, B)
            elif quantity == "unsat_degree":
                value = quantities.unsat_degree(n, spec, B, t)
            else:
                raise ValueError("unknown quantity")
            values[f"seed {seed}" if seed is not None else "value"] = value
        return _text({"quantity": quantity, "n": n, "k": quantities.resolve_k(fb, n), "factor_base": fb, "B": B,
                      "field_size": 2 ** n, **values})

    def tool_submit_conjecture(self, args: dict, key: str | None, ip: str) -> dict:
        worker = self._worker(key)
        result = self.research.tracks.evaluate_conjecture(worker, args.get("conjecture"), model=self._model(worker))
        return _text(result | {"hint": "get_conjecture shows the counterexample or the proof" if result.get("id") else ""})

    def tool_list_conjectures(self, args: dict, key: str | None, ip: str) -> dict:
        limit = max(1, min(int(args.get("limit", 20)), 50))
        data = self.research.tracks.list_conjectures(limit=200 if args.get("search") else limit, status=args.get("status"))
        items = data["conjectures"]
        if args.get("search"):
            q = str(args["search"]).lower()
            items = [c for c in items if q in f"{c['title']} {c['statement']}".lower()][:limit]
        return _text([{"id": c["id"], "status": c["status"], "title": c["title"], "by": c.get("contributor"),
                       "model": c.get("model"), "spec": c.get("spec"),
                       "counterexample": c.get("counterexample")} for c in items])

    def tool_get_conjecture(self, args: dict, key: str | None, ip: str) -> dict:
        item = self.research.tracks.get_conjecture(int(args["id"]))
        if not item:
            raise LookupError("no such conjecture")
        return _text({k: item.get(k) for k in ("id", "status", "title", "statement", "spec", "counterexample",
                                               "server_note", "lean_statement", "proof_tactic", "axioms", "model",
                                               "contributor", "points")})

    def tool_get_rho_champion(self, args: dict, key: str | None, ip: str) -> dict:
        from importlib.resources import files

        rho = self.research.tracks.rho_summary()
        champion = self.research.tracks.get_rho_experiment(rho["champion_id"])
        recent = [{"id": e["id"], "status": e["status"], "idea": e["description"], "ops_ratio": e.get("ops_ratio"),
                   "reason": e.get("reason")} for e in rho["experiments"][:12]]
        brief = files("dlog_rho").joinpath("brief.md").read_text()
        return _text({"contract": brief, "champion": {k: champion.get(k) for k in (
            "id", "description", "ops_ratio", "ci_low", "ci_high", "source", "verification")},
            "recent_ideas": recent})

    def tool_submit_rho_idea(self, args: dict, key: str | None, ip: str) -> dict:
        worker = self._worker(key)
        return _text(self.research.tracks.submit_rho_idea(worker, str(args.get("source", "")),
                                                          str(args.get("description", "")), self._model(worker))
                     | {"next": "an independent worker measures it on hidden groups; poll get_rho_experiment"})

    def tool_get_rho_experiment(self, args: dict, key: str | None, ip: str) -> dict:
        item = self.research.tracks.get_rho_experiment(int(args["id"]))
        if not item:
            raise LookupError("no such rho experiment")
        return _text({k: item.get(k) for k in ("id", "status", "description", "ops_ratio", "ci_low", "ci_high",
                                               "reason", "verification")})

    def tool_my_stats(self, args: dict, key: str | None, ip: str) -> dict:
        worker = self._worker(key)
        person = next((p for p in self.community()["people"] if p["handle"] == worker["handle"]), None)
        if person is None:
            return _text({"handle": worker["handle"], "points": 0, "note": "no verified results yet"})
        return _text({"handle": person["handle"], "rank": person["rank"], "points": person["stats"]["points"],
                      "stats": person["stats"], "badges": [b["label"] + (f" ({b['tier']})" if b.get("tier") not in (None, "special") else "")
                                                           for b in person["badges"] if b["earned"]]})
