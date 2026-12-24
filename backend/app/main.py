"""The API process. Run: uvicorn app.main:app --port 8100"""
import logging
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api import ops, public
from app.api.body_limit import BodyLimit
from app.core import logs
from app.core.config import get_settings
from app.orders.states import IllegalMove

log = logging.getLogger("api")
FRONTEND = Path(__file__).resolve().parents[2] / "frontend" / "dist"


def create_app() -> FastAPI:
    logs.setup()
    s = get_settings()
    s.check_safe()
    app = FastAPI(title="FileCheck API", version="1.0.0",
                  docs_url="/api/docs" if s.env != "prod" else None, openapi_url="/api/openapi.json")
    app.include_router(public.router)
    app.include_router(ops.router)
    app.add_middleware(BodyLimit)  # an oversized upload is refused before it is read

    @app.exception_handler(IllegalMove)
    def illegal(_: Request, e: IllegalMove) -> JSONResponse:
        log.warning("illegal move: %s", e)
        return JSONResponse({"detail": "This action is not possible in the current state."}, status_code=409)

    @app.middleware("http")
    async def headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")  # order tokens are in URLs
        response.headers.setdefault("X-Frame-Options", "DENY")
        return response

    if FRONTEND.exists():  # one-process mode (dev, e2e). In Docker, Caddy serves the site.
        app.mount("/assets", StaticFiles(directory=FRONTEND / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str) -> FileResponse:
            target = (FRONTEND / path).resolve()
            if path and target.is_file() and FRONTEND in target.parents:
                return FileResponse(target)
            return FileResponse(FRONTEND / "index.html")

    return app


app = create_app()
