"""Request limits and error responses shared by the customer and operations APIs."""

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

MAX_BODY = 16 * 1024  # every request this service accepts is a small JSON object


class BodyLimit:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        messages, size, more = [], 0, True
        # Count what actually arrives: a chunked request declares no length.
        while more:
            message = await receive()
            messages.append(message)
            size += len(message.get("body", b""))
            if size > MAX_BODY:
                return await JSONResponse({"detail": "request_too_large"}, status_code=413)(scope, receive, send)
            more = message["type"] == "http.request" and message.get("more_body", False)
        pending = iter(messages)

        async def replay():
            message = next(pending, None)
            return message if message is not None else await receive()

        await self.app(scope, replay, send)


async def invalid_request(_request, error):
    # FastAPI's default echoes the submitted value, which can be a password.
    return JSONResponse({"detail": [{key: item[key] for key in ("type", "loc", "msg")}
                                    for item in error.errors()]}, status_code=422)


async def number_out_of_range(_request, _error):
    return JSONResponse({"detail": "invalid"}, status_code=422)


def harden(app: FastAPI):
    app.add_middleware(BodyLimit)
    app.add_exception_handler(RequestValidationError, invalid_request)
    app.add_exception_handler(OverflowError, number_out_of_range)
