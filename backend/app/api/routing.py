"""The router every API module uses: FastAPI's, with no response model taken from `-> dict`.

Why: for a plain `def` route with a response model, FastAPI checks the response in its thread pool, and
it closes the route's dependencies (the database session) only after that. In a burst of more requests
than pool threads, every thread could be waiting for a database connection that only a finished request
could give back, and a finished request needed a free thread to give it back: a deadlock until the
30 s pool timeout. risk-tests/load_upload.py found it with 50 orders at once.

With no response model, FastAPI turns the returned dict into JSON on the event loop, so a finished
request gives its connection back without waiting for a thread. Our routes return plain dicts; checking
them against `dict` added nothing.
"""
from typing import Any

from fastapi import APIRouter
from fastapi.datastructures import DefaultPlaceholder


class Router(APIRouter):
    def add_api_route(self, path: str, endpoint: Any, *, response_model: Any = None, **kwargs: Any) -> None:
        if isinstance(response_model, DefaultPlaceholder):  # not set on the route: none, not inferred
            response_model = None
        super().add_api_route(path, endpoint, response_model=response_model, **kwargs)
