import logging
import threading
from typing import Literal

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.middleware.cors import CORSMiddleware
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from backend.app.api.routes.audio_validation import (
    AudioRequestBodyLimitMiddleware,
    router as audio_validation_router,
)
from backend.app.api.routes.health import router as health_router
from backend.app.api.routes.image_analysis import router as image_analysis_router
from backend.app.api.routes.text_analysis import router as text_analysis_router
from backend.app.api.routes.url_analysis import router as url_analysis_router
from backend.app.api.routes.video_analysis import router as video_analysis_router
from backend.app.config import get_backend_settings


logger = logging.getLogger(__name__)

VIDEO_ANALYSIS_PATH = "/api/v1/analyze/media/video"
_VIDEO_DECODE_SLOTS = threading.BoundedSemaphore(1)


class _VideoRequestTooLarge(Exception):
    pass


class VideoRequestBodyLimitMiddleware:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] != "http"
            or scope.get("path") != VIDEO_ANALYSIS_PATH
            or scope.get("method") != "POST"
        ):
            await self.app(scope, receive, send)
            return

        maximum_bytes = get_backend_settings().max_video_request_body_bytes
        received_bytes = 0
        response_started = False

        async def limited_receive() -> Message:
            nonlocal received_bytes
            message = await receive()
            if message["type"] == "http.request":
                body = message.get("body", b"")
                received_bytes += len(body)
                if received_bytes > maximum_bytes:
                    raise _VideoRequestTooLarge
            return message

        async def tracked_send(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracked_send)
        except _VideoRequestTooLarge:
            if response_started:
                return
            response = JSONResponse(
                status_code=413,
                content={"detail": "Video request body is too large."},
            )
            await response(scope, receive, send)


fastapi_app = FastAPI(
    title="Mirsad API",
    version="0.1.0",
    description="Mirsad rule-based cybersecurity analysis foundation.",
)

fastapi_app.include_router(health_router)
fastapi_app.include_router(audio_validation_router)
fastapi_app.include_router(image_analysis_router)
fastapi_app.include_router(video_analysis_router)
fastapi_app.include_router(text_analysis_router)
fastapi_app.include_router(url_analysis_router)
fastapi_app.add_middleware(AudioRequestBodyLimitMiddleware)
fastapi_app.add_middleware(VideoRequestBodyLimitMiddleware)


@fastapi_app.exception_handler(RequestValidationError)
async def handle_request_validation_error(
    _request: Request, _exc: RequestValidationError
) -> JSONResponse:
    return JSONResponse(
        status_code=422,
        content={"detail": "Invalid request body."},
    )


@fastapi_app.exception_handler(Exception)
async def handle_unexpected_error(_request: Request, exc: Exception) -> JSONResponse:
    logger.error("Unhandled Mirsad API exception")
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error."},
    )


app = CORSMiddleware(
    app=fastapi_app,
    allow_origins=["http://127.0.0.1:5500"],
    allow_methods=["POST", "OPTIONS"],
    allow_headers=["Content-Type"],
    allow_credentials=False,
)
