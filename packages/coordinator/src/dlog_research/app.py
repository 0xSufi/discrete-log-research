import base64
import json
import os
import time
from html import escape as html_escape
from pathlib import Path
from typing import Annotated, Any

from .analytics import Analytics, classify_path
from .model_catalog import ModelCatalog
from .version import VersionInfo
from .admin import AdminError, AdminService
from fastapi import Depends, FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles

from .schemas import (
    ConjectureSubmission,
    DistinguishedPoints,
    JobResult,
    ResearchNoteSubmission,
    RhoTaskRequest,
    WorkerRegistration,
)
from .service import ResearchService, ServiceError

bearer = HTTPBearer(auto_error=False)
static_path = Path(__file__).with_name("static")


def create_app(database_path: str | None = None, service: ResearchService | None = None) -> FastAPI:
    research = service or ResearchService(
        database_path or os.getenv("DLOG_DATABASE", "data/dlog.db"),
        registration_key=os.getenv("DLOG_REGISTRATION_KEY") or None,
        min_speedup=float(os.getenv("DLOG_MIN_SPEEDUP", "1.03")),
        lease_seconds=int(os.getenv("DLOG_LEASE_SECONDS", "900")),
        program_path=os.getenv("DLOG_PROGRAM_PATH", str(Path(__file__).with_name("program.md"))),
    )
    admin = AdminService(research)
    research.admin = admin
    analytics = Analytics(research.db)
    version = VersionInfo()
    db_file = Path(research.db.path)
    models = ModelCatalog(db_file.with_name(db_file.stem + ".models.json") if db_file.parent.exists() else None)
    app = FastAPI(
        title="Discrete-log research coordinator",
        summary="Distributed, independently verified discrete-log algorithm research",
        version="0.1.0",
    )
    app.state.service = research

    @app.exception_handler(ServiceError)
    async def service_error(_: Request, error: ServiceError) -> JSONResponse:
        return JSONResponse(status_code=error.status_code, content={"detail": error.detail})

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, error: RequestValidationError) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": error.errors()})

    # Optional landing page for other hostnames that reach this coordinator (e.g. the bare domain):
    # DLOG_SPLASH_HOSTS="example.org,www.example.org" and DLOG_PUBLIC_URL="https://app.example.org".
    # "/" shows a short page about the experiment; any other path redirects to the same path on the app.
    splash_hosts = {h.strip().lower() for h in os.getenv("DLOG_SPLASH_HOSTS", "").split(",") if h.strip()}
    public_url = os.getenv("DLOG_PUBLIC_URL", "").rstrip("/")

    @app.middleware("http")
    async def splash(request: Request, call_next: Any) -> Response:
        host = request.headers.get("host", "").split(":")[0].lower()
        if not splash_hosts or host not in splash_hosts or not public_url:
            return await call_next(request)
        if request.url.path in ("/", "/index.html"):
            page = (static_path / "splash.html").read_text()
            logo = static_path / "logo.png"
            data = f"data:image/png;base64,{base64.b64encode(logo.read_bytes()).decode()}" if logo.exists() else ""
            for key, value in (("{{HOST}}", html_escape(host)), ("{{APP_URL}}", html_escape(public_url)), ("{{LOGO}}", data)):
                page = page.replace(key, value)
            return Response(page, media_type="text/html", headers={"Cache-Control": "public, max-age=300"})
        query = f"?{request.url.query}" if request.url.query else ""
        return RedirectResponse(f"{public_url}{request.url.path}{query}", status_code=301)

    @app.middleware("http")
    async def security_headers(request: Request, call_next: Any) -> Response:
        response = await call_next(request)
        kind = classify_path(request.method, request.url.path)
        if kind:
            try:
                analytics.record(kind, client_ip(request), request.headers.get("user-agent", ""), request.headers.get("cf-ipcountry"))
            except Exception:  # statistics must never break a request
                pass
        # cross-origin isolation lets the in-browser CPU model use several threads (SharedArrayBuffer);
        # worker scripts must carry the same headers or an isolated page may not start them
        response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
        response.headers["Cross-Origin-Embedder-Policy"] = "credentialless"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        return response

    def current_worker(
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    ) -> dict[str, Any]:
        if credentials is None or credentials.scheme.lower() != "bearer":
            raise ServiceError(401, "a bearer worker token is required")
        worker = research.authenticate(credentials.credentials)
        reason = admin.is_banned(worker["handle"])
        if reason:
            raise ServiceError(403, f"this contributor is banned: {reason}")
        return worker

    def client_ip(request: Request) -> str:
        # behind Cloudflare the visitor address is in CF-Connecting-IP; otherwise use the socket peer
        return request.headers.get("cf-connecting-ip") or (request.client.host if request.client else "?")

    def require_admin(request: Request) -> str:
        try:
            admin.check(request.headers.get("X-Admin-Key"), client_ip(request))
        except AdminError as error:
            raise ServiceError(error.status, error.detail) from error
        return client_ip(request)

    def admin_call(fn, *args):
        try:
            return fn(*args)
        except AdminError as error:
            raise ServiceError(error.status, error.detail) from error

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "service": "dlog-research", "version": "0.1.0"}

    @app.get("/api/dashboard")
    def dashboard() -> dict[str, Any]:
        return research.dashboard() | {"announcement": admin.setting("announcement")}

    @app.get("/api/research-brief")
    def research_brief() -> dict[str, Any]:
        champion = research.dashboard()["champion"]
        return {"suite_id": "safe-prime-v1", "brief": research.research_brief(), "champion": champion}

    @app.get("/api/grobner-brief/{topic}")
    def grobner_brief(topic: str) -> dict[str, Any]:
        return research.grobner_brief(topic)

    @app.get("/api/research-notes")
    def research_notes(limit: int = 50, topic: str | None = None) -> list[dict[str, Any]]:
        return research.list_research_notes(limit, topic)

    @app.get("/api/experiments/{experiment_id}")
    def experiment(experiment_id: int) -> dict[str, Any]:
        return research.get_experiment(experiment_id)

    registrations: dict[str, list[float]] = {}

    @app.post("/api/workers/register", status_code=201)
    def register(registration: WorkerRegistration, request: Request) -> dict[str, Any]:
        return do_register(registration, client_ip(request))

    def do_register(registration: WorkerRegistration, ip: str) -> dict[str, Any]:
        """Shared by the REST API and the MCP `join` tool: open sign-ups, bans, per-IP limit."""
        if not admin.setting("registration_open"):
            raise ServiceError(403, "sign-ups are closed on this coordinator right now")
        if admin.is_banned(registration.contributor):
            raise ServiceError(403, "this contributor is banned")
        now = time.time()
        recent = [t for t in registrations.get(ip, []) if now - t < 3600]
        if len(recent) >= admin.setting("registrations_per_ip_hour"):
            raise ServiceError(429, "too many registrations from this address; try again later")
        registrations[ip] = recent + [now]
        if len(registrations) > 50_000:
            registrations.clear()
        return research.register_worker(registration)

    @app.post("/api/research-notes", status_code=201)
    def create_research_note(
        note: ResearchNoteSubmission,
        worker: Annotated[Any, Depends(current_worker)],
    ) -> dict[str, Any]:
        return research.create_research_note(worker, note)

    @app.post("/api/workers/profile")
    def worker_profile(body: dict[str, Any], worker: Annotated[Any, Depends(current_worker)]) -> dict[str, Any]:
        """Hardware and model description a worker (or browser) reports about itself."""
        return research.update_profile(worker, body)

    @app.post("/api/workers/heartbeat")
    def heartbeat(worker: Annotated[Any, Depends(current_worker)]) -> dict[str, Any]:
        return research.heartbeat(worker)

    @app.post("/api/jobs/claim")
    def claim(worker: Annotated[Any, Depends(current_worker)]) -> dict[str, Any]:
        job = research.claim_job(worker)
        return {"job": job}

    @app.post("/api/jobs/{job_id}/complete")
    def complete(
        job_id: str,
        result: JobResult,
        worker: Annotated[Any, Depends(current_worker)],
    ) -> dict[str, Any]:
        return research.complete_job(worker, job_id, result)

    # ----------------------------------------------------------------- track B: discovery loop
    @app.post("/api/conjectures/claim")
    def conjecture_claim(worker: Annotated[Any, Depends(current_worker)]) -> dict[str, Any]:
        research.heartbeat(worker)
        return {"job": research.tracks.conjecture_job()}

    @app.post("/api/conjectures", status_code=201)
    def conjecture_submit(
        submission: ConjectureSubmission, worker: Annotated[Any, Depends(current_worker)]
    ) -> dict[str, Any]:
        try:
            return research.tracks.submit_conjecture(worker, submission.model_dump())
        except ValueError as error:
            raise ServiceError(422, str(error)) from error

    @app.post("/api/conjectures/evaluate", status_code=201)
    def conjecture_evaluate(body: dict[str, Any], worker: Annotated[Any, Depends(current_worker)]) -> dict[str, Any]:
        """Hand-written conjecture: the coordinator refutes it in Python or proves it in Lean."""
        if len(json.dumps(body)) > 8192:
            raise ServiceError(413, "conjecture too large")
        try:
            return research.tracks.evaluate_conjecture(worker, body.get("conjecture", body))
        except PermissionError as error:
            raise ServiceError(429, str(error)) from error
        except ValueError as error:
            raise ServiceError(422, str(error)) from error

    @app.get("/api/conjectures")
    def conjectures(limit: int = 100, status: str | None = None) -> dict[str, Any]:
        return research.tracks.list_conjectures(limit, status)

    @app.get("/api/conjectures/{conjecture_id}")
    def conjecture(conjecture_id: int) -> dict[str, Any]:
        item = research.tracks.get_conjecture(conjecture_id)
        if not item:
            raise ServiceError(404, "conjecture not found")
        return item

    @app.get("/api/conjectures/{conjecture_id}/proof.lean", include_in_schema=False)
    def conjecture_proof(conjecture_id: int) -> Response:
        """The exact Lean file the coordinator checked, with instructions to check it yourself."""
        item = research.tracks.get_conjecture(conjecture_id)
        if not item or not item.get("proof_file"):
            raise ServiceError(404, "no Lean proof for this conjecture")
        header = (f"-- Conjecture #{conjecture_id}: {str(item.get('title', ''))[:120]}\n"
                  "-- Check it yourself, with no trust in this site:\n"
                  "--   1. clone the project repository and enter its lean/ folder\n"
                  "--   2. lake exe cache get && lake build        (Mathlib + the Semaev library)\n"
                  f"--   3. lake env lean --root=. -o Conj{conjecture_id}.olean Conj{conjecture_id}.lean\n"
                  "--      the #print axioms line must list only propext, Classical.choice, Quot.sound\n"
                  "--      (and a native_decide auxiliary axiom if the proof uses native_decide)\n"
                  f"--   4. LEAN_PATH=.:$(lake env printenv LEAN_PATH) lake env leanchecker Conj{conjecture_id}\n\n")
        return Response(header + item["proof_file"], media_type="text/plain; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="Conj{conjecture_id}.lean"'})

    @app.get("/api/proof-checks")
    def proof_checks() -> dict[str, Any]:
        """Nightly re-check of every proof (scripts/recheck_proofs.py): Lean again, then leanchecker."""
        try:
            return json.loads(Path(os.getenv("DLOG_PROOF_CHECKS", "data/proof-checks.json")).read_text())
        except (OSError, ValueError):
            return {"checked_at": None, "results": {}}

    @app.get("/api/lean")
    def lean_status() -> dict[str, Any]:
        """Lean foundation status, produced by scripts/lean_status.py (build + #print axioms)."""
        return _read_lean_status()

    @app.get("/api/community")
    def community() -> dict[str, Any]:
        """Mission goalposts, contributor profiles with badges, and the model leaderboard."""
        from .social import community as build

        return build(research.db, research.dashboard(), research.tracks, _read_lean_status())

    # ----------------------------------------------------------------- track C: rho-v1
    @app.get("/api/rho")
    def rho_summary() -> dict[str, Any]:
        return research.tracks.rho_summary()

    @app.get("/api/rho/brief")
    def rho_brief() -> dict[str, Any]:
        return {"suite_id": "rho-v1", "brief": research.tracks.rho_brief()}

    @app.get("/api/rho/experiments/{experiment_id}")
    def rho_experiment(experiment_id: int) -> dict[str, Any]:
        item = research.tracks.get_rho_experiment(experiment_id)
        if not item:
            raise ServiceError(404, "rho experiment not found")
        return item

    @app.get("/api/rho/tasks")
    def rho_tasks(status: str | None = None, limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
        """Open tasks first (smallest first), then solved ones newest first; each with its top 10 contributors."""
        return research.tracks.list_tasks(status, limit, offset)

    @app.get("/api/rho/tasks/page")
    def rho_tasks_page(status: str | None = None, limit: int = 20, offset: int = 0) -> dict[str, Any]:
        """Same as /api/rho/tasks with the total count, for paging through task history."""
        return research.tracks.tasks_page(status, limit, offset)

    @app.get("/api/rho/tasks/{task_id}")
    def rho_task(task_id: int, limit: int = 25, offset: int = 0) -> dict[str, Any]:
        """One task with a page of its contributors (largest first)."""
        try:
            return research.tracks.task_detail(task_id, limit, offset)
        except LookupError as error:
            raise ServiceError(404, str(error)) from error

    @app.get("/api/rho/tasks/{task_id}/walk")
    def rho_walk(task_id: int) -> dict[str, Any]:
        try:
            return research.tracks.walk_table(task_id)
        except LookupError as error:
            raise ServiceError(404, str(error)) from error

    @app.get("/api/curves")
    def curves_list() -> dict[str, Any]:
        """The registered real curves with their defining parameters (for the dashboard)."""
        import math

        from dlog_rho.curves import CURVES

        def signed(a: int, p: int) -> int:
            return a - p if a > p // 2 else a

        return {"curves": [{"key": c.key, "display": c.display,
                            "p": hex(c.P), "a": signed(c.A, c.P), "b": hex(c.B), "n": hex(c.N),
                            "gx": hex(c.G[0]), "gy": hex(c.G[1]),
                            "expected_steps_log2": round(math.log2(c.expected_steps()), 2)}
                           for c in CURVES.values()]}

    @app.post("/api/rho/tasks", status_code=201)
    def rho_create_task(request: RhoTaskRequest, http: Request) -> dict[str, Any]:
        ip = require_admin(http)
        try:
            task = research.tracks.create_task(request.bits, request.r, request.theta_bits, request.seed,
                                               kind=request.kind)
        except ValueError as error:
            raise ServiceError(422, str(error)) from error
        admin.log(ip, "create task", id=task["id"], bits=task["bits"])
        return task

    # ----------------------------------------------------------------- MCP (lite mode)
    from .mcp_server import McpServer
    from .social import community as build_community

    def mcp_register(payload: dict[str, Any], ip: str) -> dict[str, Any]:
        try:
            registration = WorkerRegistration(**payload)
        except Exception as error:  # pydantic validation
            raise ValueError(f"invalid handle or name: {error}") from error
        return do_register(registration, ip)

    def mcp_authenticate(token: str) -> dict[str, Any]:
        worker = research.authenticate(token)
        if admin.is_banned(worker["handle"]):
            raise ServiceError(403, "this contributor is banned")
        return worker

    mcp = McpServer(research, mcp_register, mcp_authenticate,
                    lambda: build_community(research.db, research.dashboard(), research.tracks, _read_lean_status()))

    @app.post("/mcp")
    async def mcp_endpoint(request: Request) -> Response:
        """MCP Streamable HTTP endpoint (stateless, JSON responses)."""
        from starlette.concurrency import run_in_threadpool

        auth = request.headers.get("authorization", "")
        key = auth[7:].strip() if auth.lower().startswith("bearer ") else request.query_params.get("key")
        try:
            body = await request.json()
        except ValueError:
            return JSONResponse({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}, 400)
        ip = client_ip(request)
        if isinstance(body, list):
            replies = [r for r in [await run_in_threadpool(mcp.handle, m, key, ip) for m in body[:20]] if r]
            return JSONResponse(replies) if replies else Response(status_code=202)
        reply = await run_in_threadpool(mcp.handle, body, key, ip)
        return JSONResponse(reply) if reply is not None else Response(status_code=202)

    @app.get("/mcp")
    def mcp_get() -> Response:
        # no server-initiated stream: clients fall back to plain POST request/response
        return Response(status_code=405, headers={"Allow": "POST"})

    # ----------------------------------------------------------------- administration
    @app.get("/api/models")
    def get_models() -> dict[str, Any]:
        """The picker's model list: current commercial and hosted open-weight models, refreshed daily."""
        return models.get()

    @app.get("/api/version")
    def get_version() -> dict[str, Any]:
        return version.get()

    @app.get("/api/admin/analytics")
    def admin_analytics(ip: Annotated[str, Depends(require_admin)], days: int = 30) -> dict[str, Any]:
        return analytics.report(days)

    @app.get("/api/admin/overview")
    def admin_overview(ip: Annotated[str, Depends(require_admin)]) -> dict[str, Any]:
        return admin.overview()

    @app.put("/api/admin/settings")
    def admin_settings(body: dict[str, Any], ip: Annotated[str, Depends(require_admin)]) -> dict[str, Any]:
        changed = admin_call(admin.update_settings, body)
        admin.log(ip, "settings", **changed)
        return {"settings": admin.settings()}

    @app.get("/api/admin/contributors")
    def admin_contributors(ip: Annotated[str, Depends(require_admin)]) -> list[dict[str, Any]]:
        return admin.contributors()

    @app.post("/api/admin/contributors/{handle}/ban")
    def admin_ban(handle: str, body: dict[str, Any], ip: Annotated[str, Depends(require_admin)]) -> dict[str, Any]:
        admin_call(admin.ban, handle, str(body.get("reason", "")))
        admin.log(ip, "ban", handle=handle, reason=body.get("reason", ""))
        return {"ok": True}

    @app.post("/api/admin/contributors/{handle}/unban")
    def admin_unban(handle: str, ip: Annotated[str, Depends(require_admin)]) -> dict[str, Any]:
        admin_call(admin.unban, handle)
        admin.log(ip, "unban", handle=handle)
        return {"ok": True}

    @app.delete("/api/admin/contributors/{handle}")
    def admin_purge(handle: str, ip: Annotated[str, Depends(require_admin)]) -> dict[str, Any]:
        removed = admin_call(admin.purge, handle)
        admin.log(ip, "erase contributor", handle=handle, **removed)
        return {"removed": removed}

    @app.post("/api/admin/workers/{worker_id}/revoke")
    def admin_revoke(worker_id: str, ip: Annotated[str, Depends(require_admin)]) -> dict[str, Any]:
        admin_call(admin.revoke_worker, worker_id)
        admin.log(ip, "revoke worker", worker=worker_id)
        return {"ok": True}

    @app.delete("/api/admin/conjectures/{conjecture_id}")
    def admin_delete_conjecture(conjecture_id: int, ip: Annotated[str, Depends(require_admin)]) -> dict[str, Any]:
        admin_call(admin.delete_conjecture, conjecture_id)
        admin.log(ip, "delete conjecture", id=conjecture_id)
        return {"ok": True}

    @app.delete("/api/admin/tasks/{task_id}")
    def admin_delete_task(task_id: int, ip: Annotated[str, Depends(require_admin)]) -> dict[str, Any]:
        removed = admin_call(admin.delete_task, task_id)
        admin.log(ip, "delete task", id=task_id, **removed)
        return {"removed": removed}

    @app.post("/api/rho/claim")
    def rho_claim(worker: Annotated[Any, Depends(current_worker)], kinds: str = "verify,dp,improve") -> dict[str, Any]:
        wanted = {kind.strip() for kind in kinds.split(",") if kind.strip()}
        return {"job": research.tracks.rho_claim(worker, wanted)}

    @app.post("/api/rho/jobs/{job_id}/complete")
    def rho_complete(job_id: str, result: JobResult, worker: Annotated[Any, Depends(current_worker)]) -> dict[str, Any]:
        try:
            return research.tracks.rho_complete(worker, job_id, result)
        except LookupError as error:
            raise ServiceError(404, str(error)) from error
        except PermissionError as error:
            raise ServiceError(409, str(error)) from error
        except ValueError as error:
            raise ServiceError(422, str(error)) from error

    @app.post("/api/rho/tasks/{task_id}/points")
    def rho_points(
        task_id: int, submission: DistinguishedPoints, worker: Annotated[Any, Depends(current_worker)]
    ) -> dict[str, Any]:
        try:
            return research.tracks.submit_points(worker, task_id, submission.points, submission.steps)
        except LookupError as error:
            raise ServiceError(404, str(error)) from error
        except ValueError as error:
            raise ServiceError(422, str(error)) from error

    if static_path.exists():
        app.mount("/static", StaticFiles(directory=static_path), name="static")

    @app.get("/", include_in_schema=False)
    def index() -> Response:
        # stamp asset URLs with their modification time so CDN caches (Cloudflare) never serve a stale
        # app.js/app.css after an update; the page itself is never cached
        html = (static_path / "index.html").read_text()
        for asset in ("app.css", "app.js", "logo.png", "favicon.png"):
            path = static_path / asset
            if path.exists():
                html = html.replace(f"/static/{asset}\"", f"/static/{asset}?v={int(path.stat().st_mtime)}\"")
        return Response(html, media_type="text/html", headers={"Cache-Control": "no-cache"})

    return app


def _read_lean_status() -> dict[str, Any]:
    path = Path(os.getenv("DLOG_LEAN_STATUS", "data/lean-status.json"))
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {"available": False, "hint": "run scripts/lean_status.py on the coordinator"}
