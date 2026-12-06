"""Baseline security headers (`security_headers.py`) on the hosted HTTP app.

The assertions run against the real `server_remote.app` (through the session-level
`live_client`), so they fail if the middleware is written but not registered.

Mutations (each turns at least one test red):
  · drop the `app.add_middleware(SecurityHeadersMiddleware)` line   → test_health_carries_baseline_headers
  · register it before CORS instead of last                         → test_cors_preflight_carries_baseline_headers
  · always overwrite instead of skipping present headers            → test_endpoint_set_header_is_not_overwritten
  · remove the `x-content-type-options` entry                       → test_health_carries_baseline_headers
"""
import asyncio

from security_headers import SECURITY_HEADERS, SecurityHeadersMiddleware

_EXPECTED = {k.decode(): v.decode() for k, v in SECURITY_HEADERS}


def _assert_baseline(headers):
    for name, value in _EXPECTED.items():
        assert headers.get(name) == value, f"{name} missing or wrong: {headers.get(name)!r}"


def test_baseline_covers_b5():
    assert "max-age=" in _EXPECTED["strict-transport-security"]
    assert _EXPECTED["x-content-type-options"] == "nosniff"
    assert "frame-ancestors" in _EXPECTED["content-security-policy"]


def test_health_carries_baseline_headers(live_client):
    r = live_client.get("/health")
    assert r.status_code == 200
    _assert_baseline(r.headers)


def test_mcp_error_response_carries_baseline_headers(live_client):
    r = live_client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    _assert_baseline(r.headers)


def test_cors_preflight_carries_baseline_headers(live_client):
    # CORSMiddleware answers preflight itself without calling inner layers, so this only
    # passes when the security middleware sits outside CORS.
    r = live_client.options(
        "/mcp",
        headers={"Origin": "https://example.com", "Access-Control-Request-Method": "POST"},
    )
    assert r.status_code == 200
    _assert_baseline(r.headers)


def test_endpoint_set_header_is_not_overwritten():
    async def inner(scope, receive, send):
        await send({
            "type": "http.response.start",
            "status": 200,
            "headers": [(b"Content-Security-Policy", b"frame-ancestors https://a.example")],
        })
        await send({"type": "http.response.body", "body": b""})

    sent = []

    async def send(message):
        sent.append(message)

    async def receive():
        return {"type": "http.request"}

    asyncio.run(SecurityHeadersMiddleware(inner)({"type": "http"}, receive, send))
    headers = sent[0]["headers"]
    csp = [v for k, v in headers if k.lower() == b"content-security-policy"]
    assert csp == [b"frame-ancestors https://a.example"]
    assert (b"x-content-type-options", b"nosniff") in headers


def test_non_http_scope_passes_through():
    seen = []

    async def inner(scope, receive, send):
        seen.append(scope["type"])

    asyncio.run(SecurityHeadersMiddleware(inner)({"type": "lifespan"}, None, None))
    assert seen == ["lifespan"]
