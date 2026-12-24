"""Refuse a request body over the upload limit before it is read (docs/plan-ui-speed.md, phase 4).

FastAPI reads a whole multipart body into a temp file before the route runs, so the route's own size
check came after the bytes were already in. This refuses a declared Content-Length at once, and counts
the bytes of a body without one (chunked), stopping it when it passes the cap. The cap matches Caddy's
`request_body max_size 16MB`: the 15 MB file limit plus room for the form wrapping.
"""
import json

from fastapi import HTTPException

from app.core.config import get_settings

SLACK = 1024 * 1024


class BodyLimit:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] not in ("POST", "PUT", "PATCH"):
            return await self.app(scope, receive, send)
        cap = get_settings().max_upload_bytes + SLACK
        declared = dict(scope["headers"]).get(b"content-length")
        if declared is not None and declared.isdigit() and int(declared) > cap:
            return await _too_big(send, cap)
        seen = 0

        async def counted():
            nonlocal seen
            message = await receive()
            if message["type"] == "http.request":
                seen += len(message.get("body", b""))
                if seen > cap:
                    raise HTTPException(413, _detail(cap))
            return message

        return await self.app(scope, counted, send)


def _detail(cap: int) -> str:
    return f"The file is too big. The limit is {(cap - SLACK) // (1024 * 1024)} MB."


async def _too_big(send, cap: int) -> None:
    body = json.dumps({"detail": _detail(cap)}).encode()
    await send({"type": "http.response.start", "status": 413,
                "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()),
                            (b"connection", b"close")]})
    await send({"type": "http.response.body", "body": body})
