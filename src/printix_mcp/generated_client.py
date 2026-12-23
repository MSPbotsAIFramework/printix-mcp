"""Adapter for the spec-generated tools (``tools_generated.py``): one generic HTTP request per tool call.

Credentials come from the per-request ContextVar (``auth_middleware.get_credentials``) unless given explicitly. A fresh
OAuth2 access token is fetched for every call and discarded afterwards (nothing is cached across requests). Every API
request is sent exactly once -- no retries -- so a write can never run twice. Errors carry ``status_code`` for the
tool-level error envelope.
"""

from __future__ import annotations

from typing import Any

from urllib.parse import unquote

import httpx

from .auth_middleware import PrintixCredentials, get_credentials
from .printix_client import PrintixClient, PrintixError
from .settings import settings

_CODE_TO_STATUS = {"unauthorized": 401, "not_found": 404, "invalid_argument": 400, "rate_limited": 429, "not_configured": 401}


class GeneratedApiError(Exception):
    def __init__(self, status_code: int | None, message: str, *, refused: bool | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.refused = refused  # True: nothing was sent to the API


def _api_origin() -> str:
    base = settings.printix_api_base_url.rstrip("/")
    return base[: -len("/cloudprint")] if base.endswith("/cloudprint") else base


def _message(resp: httpx.Response, path: str = "") -> str:
    try:
        body = resp.json()
    except ValueError:
        return f"Printix returned HTTP {resp.status_code}."
    if isinstance(body, dict) and isinstance(body.get("message"), str) and body["message"]:
        text = body["message"]
        for seg in {s for s in path.split("/") if len(s) > 3} | {unquote(s) for s in path.split("/") if len(s) > 3}:
            text = text.replace(seg, "***")  # a path value may be a secret (card number)
        return text[:300]
    return f"Printix returned HTTP {resp.status_code}."


class GeneratedClient:
    def __init__(self, creds: PrintixCredentials | None = None) -> None:
        self._creds = creds

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        json_body: Any = None,
        form_body: Any = None,
        **_unused: Any,
    ) -> Any:
        if not path.startswith("/cloudprint"):
            raise GeneratedApiError(400, "Invalid path")
        try:
            creds = self._creds or get_credentials()
        except LookupError as exc:
            raise GeneratedApiError(401, "No Printix credentials bound to this request") from exc
        async with PrintixClient(creds.client_id, creds.client_secret, creds.tenant_id) as client:
            try:
                await client._ensure_token()  # noqa: SLF001 - same package
            except PrintixError as exc:
                raise GeneratedApiError(
                    _CODE_TO_STATUS.get(exc.code, 502), "Printix authentication failed (nothing was sent).", refused=True
                ) from exc
            send_headers = {"Authorization": f"Bearer {client._token}", "Accept": "application/json", **(headers or {})}  # noqa: SLF001
            resp = await client._http.request(  # noqa: SLF001
                method, _api_origin() + path, params=params, headers=send_headers, json=json_body, data=form_body
            )
        if resp.status_code >= 300:
            raise GeneratedApiError(resp.status_code, _message(resp, path))
        if resp.status_code == 204:
            return {"ok": True, "status": 204}
        if not resp.content:
            return None
        try:
            return resp.json()
        except ValueError:
            if method.upper() != "GET":  # a change answered with something that is not JSON confirms nothing
                raise GeneratedApiError(resp.status_code, "Printix answered a change with a non-JSON body.") from None
            return {"raw_response": resp.text[:2000]}
