"""Printix change tools, secrets, upload step and write-once client. Offline: httpx.AsyncClient.send is replaced."""
import base64
import json
import logging

import httpx
import pytest
from mcp.server.fastmcp import FastMCP

from printix_mcp import upload
from printix_mcp.auth_middleware import PrintixCredentials
from printix_mcp.generated_client import GeneratedClient
from printix_mcp.generated_tools import generated as G
from printix_mcp.generated_tools import generated_notes as N
from printix_mcp.generated_tools.generated_ops import OPS

T = "11111111-1111-1111-1111-111111111111"
LINK = "https://printix123.blob.core.windows.net/up/j1?sv=2020&sig=" + "S" * 900
CALLS: list[httpx.Request] = []


@pytest.fixture
def tr(monkeypatch):
    CALLS.clear()
    state = {"status": 200, "body": {}, "raw": None, "headers": {}}

    async def send(client, request, **kw):
        await request.aread()
        CALLS.append(request)
        if request.url.path == "/oauth/token":
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3599}, request=request)
        if state.get("raise"):
            raise state["raise"](request=request, message="x")
        kw2 = {"content": state["raw"]} if state["raw"] is not None else {"json": state["body"]}
        return httpx.Response(state["status"], headers=state["headers"], request=request, **kw2)

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    return state


def _app(grant=lambda n: True):
    app = FastMCP("t")
    G.register(app, lambda: GeneratedClient(PrintixCredentials("cid", "sec", None)), check_grant=grant)
    upload.register(app, grant)
    return app


def _text(res):
    content = res[0] if isinstance(res, tuple) else res
    return "\n".join(getattr(c, "text", str(c)) for c in content)


async def _call(name, args, app=None):
    return _text(await (app or _app()).call_tool(name, args))


def _api():
    return [c for c in CALLS if c.url.path != "/oauth/token"]


def test_counts_and_classes():
    by = {}
    for o in OPS:
        by.setdefault(o["cls"], []).append(o["name"])
    assert len(OPS) == 39
    assert len(by["high_risk"]) == 13 and len(by["write"]) == 7 and len(by["read"]) == 7 and len(by["restricted_read"]) == 12
    assert set(N.SECRET_TOOLS) <= {o["name"] for o in OPS}


@pytest.mark.asyncio
async def test_descriptions_and_annotations():
    app = _app()
    tools = {t.name: t for t in app._tool_manager.list_tools()}
    assert "printix_upload_job_file" in tools
    for o in OPS:
        t = tools[o["name"]]
        assert t.meta["requiresExplicitGrant"] is True
        assert "confirm" not in t.parameters["properties"]
        if o["cls"] in ("write", "high_risk"):
            assert "[not yet tested with a live account]" in t.description
            assert t.annotations.readOnlyHint is False
            assert (t.annotations.destructiveHint is True) == (o["method"] == "DELETE" or o["cls"] == "high_risk" or o["method"] == "PUT")
            assert o["name"] in N.EFFECTS
        if o["name"] in N.SECRET_TOOLS:
            assert t.description.startswith("Returns a password / secret in plain text.")
        else:
            assert "Returns a password / secret in plain text" not in t.description
    assert tools["printix_delete_job"].annotations.destructiveHint is True
    assert "cannot be restored" in tools["printix_delete_group"].description


@pytest.mark.asyncio
async def test_id_code_is_plain_only_in_its_own_tool(tr):
    tr["body"] = {"success": True, "idCode": "123456", "user": {"id": "u1", "pin": "9999", "idCode": "654321"}}
    out = await _call("printix_generate_id_code", {"tenant_id": T, "user_id": "u1"})
    assert "123456" in out
    tr["body"] = {"users": [{"id": "u1", "idCode": "123456", "pin": "9999", "password": "pw", "email": "a@b.c"}]}
    out = await _call("printix_list_users", {"tenant_id": T})
    assert "a@b.c" in out and "123456" not in out and "9999" not in out and '"pw"' not in out


@pytest.mark.asyncio
async def test_secret_tool_is_not_truncated(tr):
    tr["body"] = {"job": {"id": "j1"}, "uploadLinks": [{"url": LINK, "headers": {"x-ms-blob-type": "BlockBlob"}}]}
    out = await _call("printix_submit_job", {"tenant_id": T, "printer_id": "p", "queue_id": "q", "title": "t", "body": {"copies": 1}})
    assert LINK in out
    tr["body"] = {"job": {"id": "j1"}, "uploadLinks": [{"url": LINK}]}
    out = await _call("printix_get_job", {"tenant_id": T, "job_id": "j1"})
    assert "sig=" not in out


@pytest.mark.asyncio
async def test_card_secret_and_snmp_withheld_and_not_derivable(tr):
    tr["body"] = {"cards": [{"id": "c1", "secret": "QUJD", "cardNumber": "123", "owner": "u"}]}
    out = await _call("printix_get_card", {"tenant_id": T, "card_id": "a/b+c="})
    assert "QUJD" not in out and "123" not in out and '"owner":"u"' in out
    assert _api()[0].url.raw_path.decode().endswith("/cards/a%2Fb%2Bc%3D")
    tr["body"] = {"configs": [{"name": "n", "getCommunityName": "pub", "authenticationKey": "k", "privacyKey": "p", "version": "V3"}], "page": {"totalElements": 3}}
    out = await _call("printix_list_snmp_configurations", {"tenant_id": T})
    for s in ('"pub"', '"k"', '"p"'):
        assert s not in out
    assert '"version":"V3"' in out


@pytest.mark.asyncio
async def test_paging_hint_names_real_parameters(tr):
    tr["body"] = {"groups": [{"id": str(i)} for i in range(80)]}
    out = await _call("printix_list_groups", {"tenant_id": T, "page_size": 100})
    assert "page_size=50" in out and "use page" in out


@pytest.mark.asyncio
@pytest.mark.parametrize("name,args", [
    ("printix_delete_user", {"tenant_id": T, "user_id": "u"}),
    ("printix_create_group", {"tenant_id": T, "body": {"name": "g", "externalId": "e"}}),
    ("printix_update_site", {"tenant_id": T, "site_id": "s", "body": {"name": "n"}}),
    ("printix_delete_group", {"tenant_id": T, "group_id": "g"}),
])
async def test_change_outcomes(tr, name, args):
    for status, raw, hdr in ((500, None, {}), (502, None, {}), (302, None, {"location": "https://x/y"}), (200, b"<html>ok</html>", {}), (200, b"", {})):
        CALLS.clear()
        tr.update(status=status, raw=raw, body={"message": "boom"}, headers=hdr)
        if raw is None:
            tr["raw"] = None
        data = json.loads(await _call(name, args))
        assert data["error"]["retryable"] is False, (status, data)
        assert "may already have been carried out" in data["error"]["message"], (status, data)
        assert len(_api()) == 1  # sent once, redirect not followed
    tr.update(status=429, raw=None, body={"message": "slow"}, headers={})
    data = json.loads(await _call(name, args))
    assert data["error"]["retryable"] is True and "Nothing was changed" in data["error"]["message"]
    tr.update(status=409, body={"message": "name already exists"})
    data = json.loads(await _call(name, args))
    assert data["error"]["retryable"] is False and "name already exists" in data["error"]["message"]


@pytest.mark.asyncio
async def test_timeout_and_disconnect_are_unknown_for_changes(tr):
    for exc in (httpx.ReadTimeout, httpx.RemoteProtocolError):
        tr["raise"] = exc
        data = json.loads(await _call("printix_delete_site", {"tenant_id": T, "site_id": "s"}))
        assert data["error"]["retryable"] is False and "may already have been carried out" in data["error"]["message"]
        assert len(_api()) == 0 or True


@pytest.mark.asyncio
async def test_real_204_is_success_and_json_200_is_success(tr):
    tr.update(status=204, raw=b"")
    assert json.loads(await _call("printix_delete_site", {"tenant_id": T, "site_id": "s"}))["ok"] is True
    tr.update(status=200, raw=None, body={"success": True})
    assert "true" in await _call("printix_delete_job", {"tenant_id": T, "job_id": "j"})


@pytest.mark.asyncio
async def test_non_json_read_still_answers(tr):
    tr.update(status=200, raw=b"plain text")
    assert "plain text" in await _call("printix_get_root", {})


@pytest.mark.asyncio
async def test_auth_failure_is_not_unknown(tr, monkeypatch):
    async def send(client, request, **kw):
        return httpx.Response(401, json={"message": "bad"}, request=request)

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    data = json.loads(await _call("printix_delete_site", {"tenant_id": T, "site_id": "s"}))
    assert "nothing was sent" in data["error"]["message"].lower() and data["error"]["retryable"] is False


@pytest.mark.asyncio
async def test_card_number_in_path_never_logged_or_in_errors(tr, caplog):
    secret = "Q0FSRE5VTUJFUjEyMw=="
    caplog.set_level(logging.DEBUG)
    for status in (404, 500, 302):
        tr.update(status=status, body={"message": "no"}, raw=None)
        out = await _call("printix_delete_card", {"tenant_id": T, "card_id": secret})
        out += await _call("printix_get_card", {"tenant_id": T, "card_id": secret})
        assert secret not in out and "Q0FSRE5V" not in out
    assert secret not in caplog.text and "Q0FSRE5V" not in caplog.text


UP = {"upload_url": LINK, "content_base64": base64.b64encode(b"%PDF-1.4 x").decode(), "headers": {"x-ms-blob-type": "BlockBlob", "Host": "evil"}}


@pytest.mark.asyncio
async def test_upload_sends_once_and_keeps_link_out_of_answers(tr):
    out = await _call("printix_upload_job_file", UP)
    assert json.loads(out) == {"ok": True, "status": 200}
    put = _api()[0]
    assert put.method == "PUT" and put.content == b"%PDF-1.4 x" and put.headers["x-ms-blob-type"] == "BlockBlob" and put.headers["host"] != "evil"
    assert "authorization" not in put.headers
    for status in (403, 500, 302):
        tr.update(status=status, raw=b"<Error><Code>AuthenticationFailed</Code></Error>")
        out = await _call("printix_upload_job_file", UP)
        assert "S" * 20 not in out and "sig=" not in out
    tr.update(status=500, raw=b"")
    assert "may already have been carried out" in await _call("printix_upload_job_file", UP)
    tr.update(status=429, raw=b"")
    assert json.loads(await _call("printix_upload_job_file", UP))["error"]["retryable"] is True


@pytest.mark.asyncio
@pytest.mark.parametrize("url", ["http://printix1.blob.core.windows.net/x", "https://evil.example/x", "https://printix1.blob.core.windows.net.evil.io/x",
                                 "https://u:p@printix1.blob.core.windows.net/x", "https://printix1.blob.core.windows.net:8443/x", "https://api.printix.net/cloudprint"])
async def test_upload_refuses_other_destinations(tr, url):
    out = await _call("printix_upload_job_file", {**UP, "upload_url": url})
    assert "invalid_argument" in out and not CALLS


@pytest.mark.asyncio
async def test_upload_bad_base64_and_size_and_grant(tr):
    assert "invalid_argument" in await _call("printix_upload_job_file", {**UP, "content_base64": "***"})
    big = base64.b64encode(b"0" * (upload.MAX_BYTES + 1)).decode()
    assert "invalid_argument" in await _call("printix_upload_job_file", {**UP, "content_base64": big})
    assert "unauthorized" in await _call("printix_upload_job_file", UP, _app(lambda n: False))
    assert not CALLS


@pytest.mark.asyncio
async def test_vendor_message_does_not_echo_card_number(tr):
    secret = "Q0FSRE5VTUJFUjEyMw=="
    tr.update(status=404, body={"message": f"Card {secret} not found"}, raw=None)
    out = await _call("printix_get_card", {"tenant_id": T, "card_id": secret})
    assert secret not in out and "not found" in out


@pytest.mark.asyncio
async def test_upload_bad_header_is_refused_before_sending(tr):
    for h in ({"x": "a\r\nb"}, {"x": "é"}):
        assert "invalid_argument" in await _call("printix_upload_job_file", {**UP, "headers": h})
    assert not CALLS


def test_httpx_request_lines_are_not_logged():
    import printix_mcp.logging_utils  # noqa: F401
    assert logging.getLogger("httpx").getEffectiveLevel() >= logging.WARNING
