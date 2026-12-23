"""printix_upload_job_file: the document upload step of a Cloud Print job (PUT to the signed storage link).

The link comes from printix_submit_job. It is a credential, so it is never logged or echoed. The PUT is sent once and
redirects are not followed. Only HTTPS links to Printix's document storage hosts are accepted.
"""
from __future__ import annotations

import base64
import binascii
import re
from typing import Annotated, Any
from urllib.parse import urlsplit

import httpx
from mcp.types import ToolAnnotations
from pydantic import Field

from .generated_tools import explicit
from .generated_tools.generated import NOT_RUN, UNKNOWN, error_envelope

NAME = "printix_upload_job_file"
ALLOWED_HOSTS = (".blob.core.windows.net", "storage.googleapis.com")
MAX_BYTES = 8 * 1024 * 1024
_BLOCKED_HEADERS = frozenset(("host", "authorization", "content-length", "transfer-encoding", "connection", "cookie"))
_CODE = re.compile(r"<Code>([A-Za-z0-9]{1,60})</Code>")

DESCRIPTION = (
    "Uploads the document of a print job to the signed upload link that printix_submit_job returned (PUT, sent once). "
    "Pass the link as upload_url and the document bytes base64-encoded (max 8 MB); copy any headers the link came with. "
    "Replaces anything already uploaded to that link; it cannot be undone, but the job can be deleted with printix_delete_job. "
    "Then call printix_complete_upload. [write: changes data] [not yet tested with a live account]"
)


def _check_url(url: str) -> str | None:
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
        port = parts.port
    except ValueError:
        return "upload_url is not a valid URL."
    if parts.scheme != "https" or parts.username or parts.password or port not in (None, 443):
        return "upload_url must be an https link without credentials."
    if not any(host == h.lstrip(".") or (h.startswith(".") and host.endswith(h)) for h in ALLOWED_HOSTS):
        return "upload_url is not a Printix document storage link."
    return None


async def upload(upload_url: str, content_base64: str, headers: dict[str, str] | None, content_type: str | None) -> str:
    bad = _check_url(upload_url)
    if bad:
        return error_envelope("invalid_argument", bad)
    try:
        data = base64.b64decode(content_base64, validate=True)
    except (binascii.Error, ValueError):
        return error_envelope("invalid_argument", "content_base64 is not valid base64.")
    if len(data) > MAX_BYTES:
        return error_envelope("invalid_argument", f"The document is larger than {MAX_BYTES // (1024 * 1024)} MB.")
    send = {str(k): str(v) for k, v in (headers or {}).items() if str(k).lower() not in _BLOCKED_HEADERS}
    if content_type and not any(k.lower() == "content-type" for k in send):
        send["Content-Type"] = content_type
    try:
        for k, v in send.items():
            (k + v).encode("ascii")
            if any(c in k + v for c in "\r\n\x00"):
                raise ValueError(k)
    except ValueError:
        return error_envelope("invalid_argument", "A header name or value is not valid; nothing was sent.")
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(connect=10, read=120, write=120, pool=10), follow_redirects=False) as http:
            resp = await http.put(upload_url, content=data, headers=send)
    except httpx.HTTPError:
        return error_envelope("upstream_error", UNKNOWN, False)
    st = resp.status_code
    if 200 <= st < 300:
        return '{"ok":true,"status":%d}' % st
    if st == 429:
        return error_envelope("rate_limited", NOT_RUN, True, st)
    if 400 <= st < 500 and st != 408:
        m = _CODE.search(resp.text[:2000])
        reason = f" Storage error code: {m.group(1)}." if m else ""
        return error_envelope("invalid_argument" if st != 403 else "unauthorized",
                              f"The storage refused the upload (HTTP {st}); the link may have expired.{reason}", False, st)
    return error_envelope("upstream_error", UNKNOWN, False, st)


def register(mcp, check_grant) -> None:
    if check_grant is None:
        return

    async def printix_upload_job_file(
        upload_url: Annotated[str, Field(description="uploadLinks[].url from printix_submit_job (https, Printix storage only)")],
        content_base64: Annotated[str, Field(description="The document bytes, base64-encoded (max 8 MB)")],
        headers: Annotated[dict[str, Any], Field(description="Headers that came with the link (for example x-ms-blob-type)")] | None = None,
        content_type: Annotated[str, Field(description="Content-Type of the document, e.g. application/pdf")] | None = None,
    ) -> str:
        if check_grant(NAME) is not True:
            return error_envelope("unauthorized", "Explicit grant required")
        return await upload(upload_url, content_base64, headers, content_type)

    mcp.add_tool(
        printix_upload_job_file,
        name=NAME,
        description=DESCRIPTION,
        annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=True),
        meta={"category": "generated", "tags": ["generated", "write"], "requiresExplicitGrant": True},
    )
    explicit.install(mcp, [NAME])
