"""ASGI middleware: copy the inbound caller credential and User-Agent into request contextvars."""
from starlette.datastructures import Headers
from starlette.types import ASGIApp, Receive, Scope, Send

from edge import presented_credential
from request_identity import set_caller_credential, set_caller_user_agent


class IdentityMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            headers = Headers(scope=scope)
            # 🔴 Same extraction the edge authenticates with. Two readers of the same
            # headers can disagree when a header is sent twice (one takes the first, a
            # dict built from the list keeps the last), and then the credential that was
            # checked is not the one the tools forward to the backend.
            cred, _ = presented_credential(headers)
            set_caller_credential(cred)
            set_caller_user_agent(headers.get("user-agent"))
        await self.app(scope, receive, send)
