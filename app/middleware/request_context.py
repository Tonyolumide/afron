"""Request-id middleware: bind request_id into structlog context for every line."""

from __future__ import annotations

from collections.abc import Callable

import structlog
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from app.core.logging import (
    clear_transaction_id,
    get_logger,
    new_request_id,
    set_request_id,
)

logger = get_logger(__name__)

REQUEST_ID_HEADER = "X-Request-Id"


class RequestContextMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        incoming = request.headers.get(REQUEST_ID_HEADER)
        request_id = incoming.strip() if incoming else new_request_id()

        set_request_id(request_id)
        clear_transaction_id()
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(request_id=request_id)

        request.state.request_id = request_id

        try:
            response = await call_next(request)
        except Exception:
            logger.exception("unhandled_request_error", path=request.url.path)
            set_request_id(None)
            structlog.contextvars.clear_contextvars()
            raise

        response.headers[REQUEST_ID_HEADER] = request_id
        set_request_id(None)
        clear_transaction_id()
        structlog.contextvars.clear_contextvars()
        return response
