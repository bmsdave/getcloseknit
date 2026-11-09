"""The owner's preview on the public site (FLAGS.md CLOSE_KNIT_PREVIEW_KEY).

A request carrying X-Close-Knit-Preview with the server's key sees the flags in CLOSE_KNIT_PREVIEW_FLAGS on
(feature_flags.preview_flags), and its answer says private, no-store, so no cache keeps it for anyone else.
The web sets the header from the ck_preview cookie (web/src/lib/preview.ts); every other request is unchanged."""
from __future__ import annotations

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from . import feature_flags


class PreviewMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        sent = None
        if scope["type"] == "http":
            sent = next((value.decode("latin-1") for name, value in scope.get("headers", ())
                         if name == feature_flags.PREVIEW_HEADER), None)
        flags = feature_flags.preview_flags(sent)
        if not flags:
            await self.app(scope, receive, send)
            return

        async def private(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = [(name, value) for name, value in message.get("headers", [])
                           if name.lower() != b"cache-control"]
                message = {**message, "headers": [*headers, (b"cache-control", b"private, no-store")]}
            await send(message)

        with feature_flags.previewing(flags):
            await self.app(scope, receive, private)
