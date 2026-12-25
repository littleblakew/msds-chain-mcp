"""Correlate a single HTTP request without recording its URL, credentials or body."""
import logging
import os
from functools import lru_cache
import re
import time
from contextvars import ContextVar
from uuid import uuid4

from starlette.datastructures import MutableHeaders
from starlette.responses import PlainTextResponse

logger = logging.getLogger("msds_mcp.edge.request_id")
request_id: ContextVar[str | None] = ContextVar("request_id", default=None)
_ID = re.compile(r"[a-fA-F0-9]{32}|[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}")


@lru_cache(maxsize=1)
def _tracer():
    connection = os.environ.get("APPLICATIONINSIGHTS_CONNECTION_STRING")
    if not connection:
        return None
    try:
        from azure.monitor.opentelemetry.exporter import AzureMonitorTraceExporter
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        provider = TracerProvider(resource=Resource.create({"service.name": "msds-chain-mcp"}))
        exporter = AzureMonitorTraceExporter(connection_string=connection)
        provider.add_span_processor(BatchSpanProcessor(exporter))
        return provider.get_tracer(__name__)
    except Exception as exc:
        logger.warning("APPINSIGHTS_CONFIG_FAILED type=%s", type(exc).__name__)
        return None


async def server_error(request, exc):
    # Starlette renders uncaught errors outside user middleware, after the context has reset.
    response = PlainTextResponse("Internal Server Error", status_code=500)
    if value := request.scope.get("request_id"):
        response.headers["X-Request-Id"] = value
    return response


class RequestIdMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        values = [v for k, v in scope["headers"] if k.lower() == b"x-request-id"]
        candidate = values[0].decode("latin-1") if len(values) == 1 else ""
        if not _ID.fullmatch(candidate):
            candidate = uuid4().hex
        scope["request_id"] = candidate
        token = request_id.set(candidate)
        tracer = _tracer()
        if tracer:
            from opentelemetry.trace import SpanKind
        span = tracer.start_span("HTTP request", kind=SpanKind.SERVER) if tracer else None
        started = time.monotonic()
        status = 500

        async def send_with_id(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                MutableHeaders(scope=message)["X-Request-Id"] = candidate
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        finally:
            elapsed = round((time.monotonic() - started) * 1000)
            kind = scope.get("mcp_request_kind", "request")
            logger.info("HTTP_REQUEST request_id=%s status=%d elapsed_ms=%d mcp_request_kind=%s",
                        candidate, status, elapsed, kind)
            request_id.reset(token)
            if span:
                from opentelemetry.trace import StatusCode

                span.set_attribute("request_id", candidate)
                span.set_attribute("mcp_request_kind", kind)
                span.set_attribute("http.request.method", scope["method"])
                span.set_attribute("http.response.status_code", status)
                span.set_status(StatusCode.ERROR if status >= 500 else StatusCode.OK)
                span.end()
