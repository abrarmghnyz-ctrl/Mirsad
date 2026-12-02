import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.middleware.cors import CORSMiddleware

from backend.app.api.routes.audio_validation import (
    AudioRequestBodyLimitMiddleware,
    router as audio_validation_router,
)
from backend.app.api.routes.health import router as health_router
from backend.app.api.routes.image_analysis import router as image_analysis_router
from backend.app.api.routes.text_analysis import router as text_analysis_router
from backend.app.api.routes.url_analysis import router as url_analysis_router


logger = logging.getLogger(__name__)

fastapi_app = FastAPI(
    title="Mirsad API",
    version="0.1.0",
    description="Mirsad rule-based cybersecurity analysis foundation.",
)

fastapi_app.include_router(health_router)
fastapi_app.include_router(audio_validation_router)
fastapi_app.include_router(image_analysis_router)
fastapi_app.include_router(text_analysis_router)
fastapi_app.include_router(url_analysis_router)
fastapi_app.add_middleware(AudioRequestBodyLimitMiddleware)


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
