"""Generated tools ship switched off: listed and run only for requests that carry the explicit header.

Everything is offline: httpx.AsyncClient.send is replaced, nothing reaches Printix.
"""
import json

import httpx
import pytest
from starlette.testclient import TestClient

from printix_mcp import __main__ as entry
from printix_mcp.generated_tools import explicit
from printix_mcp.generated_tools.generated_ops import OPS
from printix_mcp.server import create_app

OPEN = {explicit.HEADER: "1"}
CREDS = {"X-Printix-Client-Id": "cid", "X-Printix-Client-Secret": "sec"}


def _result(response):
    if response.headers["content-type"].startswith("text/event-stream"):
        data = [line[6:] for line in response.text.splitlines() if line.startswith("data: ")]
        return json.loads(data[-1])["result"]
    return response.json()["result"]


def _patch(monkeypatch, sent):
    async def send(client, request, **kw):
        if request.url.path.endswith("/oauth/token"):  # the per-call token mint is not a tool request
            return httpx.Response(200, json={"access_token": "t", "expires_in": 3600}, request=request)
        sent.append(request)
        return httpx.Response(200, json={"printers": [], "groups": [], "sites": []}, request=request)

    monkeypatch.setattr(httpx.AsyncClient, "send", send)


def _client(app, sent):
    client = TestClient(app)

    def call(method, params=None, headers=None):
        r = client.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
            headers={"Accept": "application/json, text/event-stream", **CREDS, **(headers or {})},
        )
        assert r.status_code == 200, r.text
        return _result(r)

    call.sent = sent
    return client, call


@pytest.fixture
def rpc(monkeypatch):
    sent = []
    _patch(monkeypatch, sent)
    client, call = _client(create_app(check_grant=explicit.opened), sent)
    with client:
        yield call


@pytest.fixture
def before(monkeypatch):
    """The same server as it was before the switch: built without check_grant."""
    _patch(monkeypatch, [])
    client, call = _client(create_app(), [])
    with client:
        yield {t["name"]: t for t in call("tools/list")["tools"]}


def tools(result):
    return {t["name"]: t for t in result["tools"]}


def _served(cls):
    return [op["name"] for op in OPS if op["cls"] == cls]


def _args(op):
    vals = {"string": "v1", "integer": 7, "number": 1.5, "boolean": True, "object": {}}
    args = {p["py"]: ([vals.get(p["item"], "v1")] if p["type"] == "array" else p["enum"][0] if p.get("enum") else vals.get(p["type"], "v1"))
            for p in op["params"] if p["req"]}
    if op.get("body") and op["body"].get("req"):
        args["body"] = {}
    return args


def test_listed_only_with_the_header(rpc, before):
    plain = tools(rpc("tools/list"))
    opened = tools(rpc("tools/list", headers=OPEN))
    assert plain == before  # without the header: exactly the tools there were before, listed identically
    new = set(opened) - set(plain)
    served = {o["name"] for o in OPS} | {"printix_upload_job_file"}
    assert new == served and new
    assert all(opened[n]["_meta"][explicit.MARK] is True for n in new)
    assert {n: opened[n] for n in plain} == plain
    assert set(tools(rpc("tools/list"))) == set(plain)


def test_a_new_tool_is_refused_without_the_header(rpc):
    op = next(o for o in OPS if o["cls"] == "read")
    refused = rpc("tools/call", {"name": op["name"], "arguments": _args(op)})
    assert refused["isError"] and "Unknown tool" in refused["content"][0]["text"]
    assert not rpc.sent  # nothing went to the vendor


def test_a_new_tool_runs_with_the_header(rpc):
    op = next(o for o in OPS if o["cls"] == "read")
    result = rpc("tools/call", {"name": op["name"], "arguments": _args(op)}, OPEN)
    assert not result.get("isError"), result
    assert len(rpc.sent) == 1


@pytest.mark.parametrize("cls", ["read", "restricted_read", "write", "high_risk"])
def test_every_class_is_refused_without_the_header_and_runs_with_it(rpc, cls):
    ops = [o for o in OPS if o["cls"] == cls]
    assert ops
    for op in ops:
        refused = rpc("tools/call", {"name": op["name"], "arguments": _args(op)})
        assert refused["isError"] and "Unknown tool" in refused["content"][0]["text"]
    assert not rpc.sent
    op = ops[0]
    assert not rpc("tools/call", {"name": op["name"], "arguments": _args(op)}, OPEN).get("isError")
    assert len(rpc.sent) == 1


def test_production_entry_passes_the_gate(monkeypatch):
    seen = {}

    class S:
        mcp_http_host = "127.0.0.1"
        mcp_http_port = 1

    def fake(check_grant=None):
        seen["check_grant"] = check_grant
        return object()

    monkeypatch.setattr(entry, "settings", S())
    monkeypatch.setattr(entry, "create_app", fake)
    monkeypatch.setattr("uvicorn.run", lambda *a, **k: None)
    entry.main()
    assert seen["check_grant"] is explicit.opened
