"""Request body size limits."""

from fastapi import HTTPException
from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send


class UploadSizeLimit:
    """Abort uploads to one path once more than `max_bytes` have actually been received.

    Counting received bytes (rather than trusting `Content-Length`) also covers chunked uploads,
    which declare no length. The request body is cut off before Starlette finishes parsing and
    spooling it, and the client gets a 413 (raised as an HTTPException so that FastAPI's own body
    handling lets it through). A declared length over the limit is rejected up front.
    """

    def __init__(self, app: ASGIApp, *, path: str, max_bytes: int) -> None:
        self.app = app
        self.path = path
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] != self.path:
            await self.app(scope, receive, send)
            return

        declared = dict(scope["headers"]).get(b"content-length", b"")
        if declared.isdigit() and int(declared) > self.max_bytes:
            await JSONResponse({"detail": "The upload is too large"}, status_code=413)(
                scope, receive, send
            )
            return

        received = 0

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    raise HTTPException(413, "The upload is too large")
            return message

        await self.app(scope, limited_receive, send)
