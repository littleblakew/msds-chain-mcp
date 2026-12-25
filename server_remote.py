"""
MSDS Chain MCP Server — Remote (Streamable HTTP)

Runs as a web server (uvicorn) instead of stdio, so external clients can
connect over HTTPS without running the server locally.

Transport: Streamable HTTP on /mcp, stateless. No transport keeps a session in this
process, so any replica can answer any request and the app can run more than one replica.
    - Clients on the 2026-07-28 protocol are per-request by design.
    - Clients on the older handshake versions get `stateless_http=True`: initialize
      returns no `Mcp-Session-Id`, and every POST is served by a fresh transport.
      What that gives up: server-to-client requests (sampling, elicitation), and a
      `notifications/cancelled` sent in a later POST, which no longer reaches the call
      it names (that call runs to completion). No tool uses server-to-client requests;
      all per-call state lives in request-scoped contextvars (`request_identity`,
      `msds_mcp.calls`). A GET still opens a stream, as before, but nothing is ever
      sent on it.
    - The legacy SSE transport (/sse + /messages) is not served: its session lives in
      the process that opened the GET stream, which a second replica cannot reach.

    MSDS_MCP_TRANSPORT is kept for backward compatibility but is ignored.

Usage:
    MSDS_API_KEY=sk-msds-xxx python server_remote.py
    uvicorn server_remote:app --host 0.0.0.0 --port 8080

Environment Variables:
    MSDS_API_KEY       - API key for authenticating to MSDS Chain backend
    MSDS_API_URL       - Backend URL (defaults to production)
    MSDS_LANG          - Response language (en/zh/ja/de/id)
    MSDS_MCP_HOST      - Host to bind (default: 0.0.0.0)
    MSDS_MCP_PORT      - Port to listen on (default: 8080)
    MSDS_MCP_TRANSPORT - Kept for backward compat; ignored (both transports active)

Note: with MSDS_MCP_EDGE=1 (the hosted deployment) `edge.py` gates requests on a
      credential and passes OAuth paths through to the backend, which is the
      authorization server. Without it this is the plain MCP core.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from starlette.applications import Starlette
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from mcp.server.transport_security import TransportSecuritySettings

# Import everything from the main server module (all tools are registered on `mcp`)
import server as _srv  # noqa: F401 — registers tools on `mcp`
from server import mcp

from identity_middleware import IdentityMiddleware
from security_headers import SecurityHeadersMiddleware
from request_id import RequestIdMiddleware, server_error
import edge

_HOSTED_INSTRUCTIONS = Path(__file__).with_name("hosted_instructions.txt")

HOST = os.environ.get("MSDS_MCP_HOST", "0.0.0.0")
PORT = int(os.environ.get("MSDS_MCP_PORT", "8080"))
TRANSPORT = os.environ.get("MSDS_MCP_TRANSPORT", "streamable-http")  # kept for compat


async def health(request: Request) -> JSONResponse:
    """Health check endpoint for container orchestration.

    Tool count is read from the live MCPServer registry (tools are registered on
    `mcp` in server.py) so it never drifts when tools are added or removed.
    """
    tools = await mcp.list_tools()
    return JSONResponse({"status": "ok", "tools": len(tools)})


# ---------------------------------------------------------------------------
# Build the transport sub-app, then merge its routes into an outer Starlette app.
#
# We do NOT use mcp._custom_starlette_routes (which bakes routes into the
# transport app) because we need the custom routes on the outer app, and we
# do NOT use Mount() because Starlette's Mount strips path prefixes before
# dispatching, which breaks the transport app's internally-registered /mcp.
# The streamable-http lifespan drives startup so its task group initialises
# before any request arrives.
# ---------------------------------------------------------------------------
# mcp 2.x moved `transport_security` off the server ctor and onto each transport app,
# so it has to be passed here, and it is NOT optional. The builder takes
# `host="127.0.0.1"` as default and auto-enables DNS rebinding protection when `transport_security is None and host in (127.0.0.1, localhost, ::1)`, pinning
# allowed_hosts to localhost only. Behind the Container Apps ingress the inbound Host
# header is our public domain, so omitting this would reject every real request.
# Auth is at the gateway, not here.
_no_dns_rebinding = TransportSecuritySettings(enable_dns_rebinding_protection=False)

# 🔴 请求体上限必须显式给，不能吃 SDK 默认的 4 MiB。
# `upload_msds_pdf` 的 schema、描述和 `_MAX_INLINE_PDF_BYTES` 都对外承诺**内联 base64
# 最大 10 MB（解码后）**，而 10 MB 的 base64 是 ~13.4 MB，早就撞穿 4 MiB ⇒ 超过 ~3 MB 的
# PDF 在传输层就被 `RequestBodyLimitMiddleware` 以裸 413 拒掉，MCP 层根本不会执行，
# 用户看到的是一句没有上下文的错误（经网关还会变成 500）。
# ⚠️ 这**不是 mcp 2.x 带来的**：`DEFAULT_MAX_REQUEST_BODY_SIZE = 4 MiB` 在 1.29 里就有
# （1.x 只是没把这个参数暴露到 `streamable_http_app()`，所以想改也改不了），实测当前
# Prod 打 5 MiB 同样失败。2.x 把它变成了可传参数，所以这次顺手把承诺兑现。
# 上限从 `_MAX_INLINE_PDF_BYTES` 推导，避免和应用层的限制各说各话；应用层那道
# `_reject_oversize_encoded` 仍在，越过传输层之后照样按 10 MB 拒。
_MAX_BODY_BYTES = (_srv._MAX_INLINE_PDF_BYTES * 4) // 3 + 262_144  # base64 膨胀 + JSON-RPC 信封

_streamable_app = mcp.streamable_http_app(
    transport_security=_no_dns_rebinding,
    max_request_body_size=_MAX_BODY_BYTES,
    stateless_http=True,   # see the module docstring: any replica serves any request
)   # registers /mcp

_routes: list = [
    Route("/health", health, methods=["GET"]),
]

# Merge transport routes (preserves the handler references built by MCPServer).
_routes.extend(_streamable_app.router.routes)   # /mcp

# Build the combined application.
app = Starlette(
    routes=_routes,
    exception_handlers={500: server_error},
    lifespan=_streamable_app.router.lifespan_context,
)

# Hosted deployment only (MSDS_MCP_EDGE=1): this process faces the internet, so it serves
# the onboarding-oriented instructions and gates every MCP request on a credential the
# backend accepts. Added before CORS so CORS stays outermost and also decorates a 401.
if edge.enabled():
    edge.configure_logging()
    # The hosted copy is written for a first-time user of the connector; `server.py`'s
    # own instructions stay what stdio and self-hosted clients receive.
    mcp._lowlevel_server.instructions = _HOSTED_INSTRUCTIONS.read_text(encoding="utf-8")
    app.add_middleware(edge.EdgeMiddleware, max_body_bytes=_MAX_BODY_BYTES)

# IdentityMiddleware: extracts caller credentials (Bearer token / X-Api-Key)
# from inbound request headers and stores them in a request-scoped contextvar
# so all tool handlers can read the caller identity without threading state.
app.add_middleware(IdentityMiddleware)

# CORS: wildcard origin is safe because auth is via Authorization header
# (not cookies), so allow_credentials stays False.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Mcp-Session-Id", "X-Request-Id"],
)

app.add_middleware(RequestIdMiddleware)

# Outermost, so every response (edge 401/413, CORS preflight, /health) carries the
# baseline security headers. See security_headers.py for the framing policy.
app.add_middleware(SecurityHeadersMiddleware)


if __name__ == "__main__":
    print(f"MSDS Chain MCP Server (stateless streamable-http /mcp) on {HOST}:{PORT}",
          file=sys.stderr)

    # mcp 2.x dropped host/port from Settings; they were never read by the SDK on this
    # path anyway — uvicorn.run() below is what actually binds.
    import uvicorn

    uvicorn.run(app, host=HOST, port=PORT, log_level=mcp.settings.log_level.lower())
