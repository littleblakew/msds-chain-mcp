"""Baseline security headers on every HTTP response of the hosted server.

The public endpoint (mcp.lagentbot.com) is served by this process directly, so the
transport-level headers a browser relies on have to come from here: HSTS, ``nosniff``
and a framing policy.

Framing: nothing this origin serves is meant to be framed. Card templates reach the
client as MCP resources inside JSON-RPC responses, and the client renders them in its
own sandboxed frame; no page of this origin is loaded into an iframe. So
``frame-ancestors 'none'`` only removes clickjacking surface.

A header the response already carries is left alone: OAuth paths are proxied to the
backend (``edge.py``), which sets its own, and a route that needs a different policy
can still state it.

Pure ASGI rather than ``BaseHTTPMiddleware``: it only rewrites the
``http.response.start`` message and must not buffer streamed SSE bodies. Registered
outermost in ``server_remote.py`` so the edge's 401/413 responses carry the headers too.
"""
from __future__ import annotations

SECURITY_HEADERS: tuple[tuple[bytes, bytes], ...] = (
    (b"strict-transport-security", b"max-age=31536000; includeSubDomains"),
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"content-security-policy", b"frame-ancestors 'none'"),
)


class SecurityHeadersMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def _send(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                present = {k.lower() for k, _ in headers}
                for name, value in SECURITY_HEADERS:
                    if name not in present:
                        headers.append((name, value))
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, _send)
