"""The MCP endpoint behaves like an MCP server and lets an agent contribute end to end."""
import json


def rpc(client, method, params=None, key=None, rid=1):
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    response = client.post("/mcp", json={"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}}, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def call(client, name, args=None, key=None):
    result = rpc(client, "tools/call", {"name": name, "arguments": args or {}}, key)["result"]
    text = result["content"][0]["text"]
    try:
        return json.loads(text), result.get("isError", False)
    except ValueError:
        return text, result.get("isError", False)


def test_handshake_and_tools(app_client):
    init = rpc(app_client, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}})["result"]
    assert init["protocolVersion"] == "2025-06-18" and "tools" in init["capabilities"] and "get_briefing" in init["instructions"]
    assert app_client.post("/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"}).status_code == 202
    names = {t["name"] for t in rpc(app_client, "tools/list")["result"]["tools"]}
    assert {"get_briefing", "join", "explore", "submit_conjecture", "submit_rho_idea", "my_stats"} <= names
    assert rpc(app_client, "nope")["error"]["code"] == -32601
    briefing, error = call(app_client, "get_briefing")
    assert not error and "Problem 1" in briefing and "Problem 2" in briefing
    assert app_client.get("/mcp").status_code == 405


def test_agent_contributes(app_client):
    joined, error = call(app_client, "join", {"handle": "agent-zed", "model": "qwen3-30b-a3b"})
    assert not error, joined
    key = joined["key"]
    value, error = call(app_client, "explore", {"quantity": "decomp2_count", "factor_base": {"kind": "lowdeg", "k": 3}, "n": 8})
    assert not error and value["value"] == 30
    _, error = call(app_client, "explore", {"quantity": "decomp2_count", "factor_base": {"kind": "lowdeg"}, "n": 20})
    assert error
    _, error = call(app_client, "submit_conjecture", {"conjecture": {}})  # no key
    assert error
    spec = {"title": "all decompose", "quantity": "decomp2_count", "factor_base": {"kind": "lowdeg"}, "relation": "==",
            "rhs": {"expr": "pow2(n)"}, "n_range": [8, 8]}
    verdict, error = call(app_client, "submit_conjecture", {"conjecture": spec}, key=key)
    assert not error and verdict["status"] == "falsified" and verdict["points"] == 15
    record, _ = call(app_client, "get_conjecture", {"id": verdict["id"]})
    assert record["model"] == "qwen3-30b-a3b" and record["contributor"] == "agent-zed"
    champion, _ = call(app_client, "get_rho_champion")
    assert "def solve" in champion["champion"]["source"] and "Contract" in champion["contract"]
    rejected, error = call(app_client, "submit_rho_idea", {"source": "import os\ndef solve(G, g, h):\n    return 0", "description": "x"}, key=key)
    assert error and "policy" in rejected
    pending, error = call(app_client, "submit_rho_idea", {"source": champion["champion"]["source"].replace("THETA_BITS = 8", "THETA_BITS = 7"),
                                                          "description": "denser distinguished points", "key": key})
    assert not error and pending["status"] == "pending", pending
    stats, _ = call(app_client, "my_stats", {"key": key})
    assert stats["points"] == 15
    people = app_client.get("/api/community").json()
    zed = next(p for p in people["models"] if p["name"] == "qwen3-30b-a3b")
    assert zed["params"] == 30 and zed["falsified"] == 1
