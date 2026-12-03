# dlog-coordinator

The coordinator server (module `dlog_research`): one FastAPI process with a SQLite database.

| Module | Role |
| --- | --- |
| `app` | HTTP routes, the MCP endpoint `/mcp`, admin API, static web interface |
| `service` | Workers, jobs and the original solver track (`program.md`, `benchmarks`) |
| `tracks` | Conjecture, rho and pooled-rho tracks; every submission is re-checked here |
| `social` | Mission goalposts, badges, contributor profiles, model leaderboard |
| `mcp_server` | Lite mode: tools and instructions for AI contributors |
| `admin` | Live settings, bans, audit log |
| `static/` | Web interface (plain HTML, CSS and JS; no build step). The working name is set in `data-app-name` in `index.html` |
| `grobner/` | Briefs for research-note missions |

Run it: [docs/coordinator.md](../../docs/coordinator.md).
