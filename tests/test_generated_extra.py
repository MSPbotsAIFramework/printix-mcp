"""Printix-specific checks for the generated tools: redaction, token handling, default-off catalogue. Offline (httpx patched)."""
import json

import httpx
import pytest
from mcp.server.fastmcp import FastMCP

from printix_mcp.auth_middleware import PrintixCredentials
from printix_mcp.generated_client import GeneratedClient
from printix_mcp.generated_tools import generated as G
from printix_mcp.generated_tools.generated_ops import OPS
from printix_mcp.server import create_app

T = "11111111-1111-1111-1111-111111111111"
CALLS: list[httpx.Request] = []


@pytest.fixture
def transport(monkeypatch):
    CALLS.clear()
    state = {"body": {}, "status": 200}

    async def send(client, request, **kw):
        await request.aread()
        CALLS.append(request)
        assert request.url.host in ("api.printix.net", "auth.printix.net"), request.url  # never a real/other host
        if request.url.path == "/oauth/token":
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3599}, request=request)
        return httpx.Response(state["status"], json=state["body"], request=request)

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    return state


def _app(grant=lambda n: True):
    app = FastMCP("t")
    G.register(app, lambda: GeneratedClient(PrintixCredentials("cid", "sec", None)), check_grant=grant,
               served=("read", "restricted_read", "write", "high_risk"))
    return app


def _text(res):
    content = res[0] if isinstance(res, tuple) else res
    return "\n".join(getattr(c, "text", str(c)) for c in content)


@pytest.mark.asyncio
async def test_create_user_secrets_redacted(transport):
    transport["body"] = {"success": True, "users": [{"id": "u1", "email": "a@b.c", "pin": "8435", "password": "EeGahqu7", "idCode": "123456", "role": "GUEST_USER"}]}
    out = _text(await _app().call_tool("printix_create_user", {"tenant_id": T, "body": {"email": "a@b.c", "fullName": "A", "role": "GUEST_USER"}}))
    for secret in ("8435", "EeGahqu7", "123456"):
        assert secret not in out
    assert "a@b.c" in out
    api = [c for c in CALLS if c.url.path != "/oauth/token"]
    assert len(api) == 1 and api[0].method == "POST" and api[0].url.path == f"/cloudprint/tenants/{T}/users/create"
    assert json.loads(api[0].content)["email"] == "a@b.c"


@pytest.mark.asyncio
async def test_snmp_community_and_keys_redacted(transport):
    transport["body"] = {"name": "s", "getCommunityName": "pub", "setCommunityName": "priv", "authenticationKey": "k1", "privacyKey": "k2", "version": "V1"}
    out = _text(await _app().call_tool("printix_get_snmp_configuration", {"tenant_id": T, "snmp_id": "s1"}))
    for secret in ("pub", "priv", "k1", "k2"):
        assert f'"{secret}"' not in out
    assert '"version":"V1"' in out


@pytest.mark.asyncio
async def test_submit_upload_link_returned_whole_and_version_header(transport):
    transport["body"] = {"job": {"id": "j1"}, "uploadLinks": [{"url": "https://blob.example/x?sig=SECRETSIG", "headers": {"x-ms-blob-type": "BlockBlob"}}]}
    out = _text(await _app().call_tool("printix_submit_job", {"tenant_id": T, "printer_id": "p", "queue_id": "q", "title": "t", "version": "1.1", "body": {"copies": 1}}))
    assert "SECRETSIG" in out and "j1" in out  # submit is a secret tool: the signed link is its answer
    api = [c for c in CALLS if c.url.path != "/oauth/token"][0]
    assert api.headers["version"] == "1.1" and api.url.params["title"] == "t"


@pytest.mark.asyncio
async def test_token_fetched_once_per_call_and_no_retry_on_500(transport):
    transport["status"], transport["body"] = 500, {"message": "boom"}
    out = _text(await _app().call_tool("printix_delete_site", {"tenant_id": T, "site_id": "s"}))
    assert "upstream_error" in out and "may already have been carried out" in out and '"retryable": false' in out
    assert sum(1 for c in CALLS if c.url.path == "/oauth/token") == 1
    assert sum(1 for c in CALLS if c.method == "DELETE") == 1  # sent exactly once


@pytest.mark.asyncio
async def test_default_catalogue_has_no_generated_tools():
    import asyncio

    app = create_app()  # no check_grant
    mcp_tools = app.routes  # smoke: app builds
    assert mcp_tools
    plain = FastMCP("p")
    G.register(plain, lambda: GeneratedClient(PrintixCredentials("c", "s", None)))  # check_grant=None
    assert plain._tool_manager.list_tools() == []


@pytest.mark.asyncio
async def test_grant_denied_sends_nothing(transport):
    out = _text(await _app(lambda n: False).call_tool("printix_list_users", {"tenant_id": T}))
    assert "unauthorized" in out and CALLS == []


def test_every_generated_tool_requires_grant_and_names_do_not_clash():
    names = [o["name"] for o in OPS]
    assert len(names) == len(set(names))
    for n in ("printix_list_printers", "printix_get_printer", "printix_list_sites", "printix_get_site", "printix_list_workstations", "printix_get_workstation"):
        assert n not in names
    app = _app()
    for t in app._tool_manager.list_tools():
        assert t.meta["requiresExplicitGrant"] is True
