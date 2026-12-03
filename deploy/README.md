# Deployment

| File | Purpose |
| --- | --- |
| `Dockerfile` | Coordinator image (no Lean toolchain; see the comment at the top) |
| `coordinator.env.example` | Environment for the systemd unit; copy to `coordinator.env` |
| `dlog-coordinator.service` | systemd user unit running the coordinator on `127.0.0.1:8000` |
| `cloudflared.service` | systemd user unit for a Cloudflare Tunnel in front of it |

## Public instance with Cloudflare Tunnel

1. Create a remotely managed tunnel in the Cloudflare dashboard (Zero Trust → Networks → Tunnels) with a public hostname routed to `http://127.0.0.1:8000`.
2. Put its connector token in `deploy/tunnel.env` as `TUNNEL_TOKEN=…`, with mode `600`.
3. Set a long random `DLOG_ADMIN_KEY` in `deploy/coordinator.env`.
4. Install both units with `systemctl --user enable --now dlog-coordinator cloudflared` and run `loginctl enable-linger "$USER"`.

The coordinator takes the visitor address from `CF-Connecting-IP` for its per-IP limits, and `/` is served with `Cache-Control: no-cache` while static assets carry a version query, so redeploys show up without purging the Cloudflare cache.

Before opening a coordinator to the public, read [Security and trust limits](../docs/coordinator.md#security-and-trust-limits).
