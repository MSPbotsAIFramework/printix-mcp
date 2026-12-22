"""Process entry point: run the Streamable HTTP server with uvicorn."""

from __future__ import annotations

import uvicorn

from .generated_tools import explicit
from .server import create_app
from .settings import settings


def main() -> None:
    uvicorn.run(create_app(check_grant=explicit.opened), host=settings.mcp_http_host, port=settings.mcp_http_port)


if __name__ == "__main__":
    main()
