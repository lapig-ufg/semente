"""The base HTTP API (``/v1``) every Semente app mounts.

Routes:

* ``GET  /v1/health`` — liveness + app/API version.
* ``POST /v1/runs`` — run one harness turn.
* ``GET  /v1/users/{user_id}/session_state`` — persisted session state.

The API is always mounted by :func:`semente.build.build_app`; it is not a
manifest-toggleable interface. ``SEMENTE_API_KEY`` optionally enables Bearer
auth on the run/session routes (``/health`` stays public).
"""

from __future__ import annotations

import hmac
import os
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends, Header
from fastapi.encoders import jsonable_encoder

from semente import __version__
from semente.async_utils import aget_session_state, arun_harness
from semente.interfaces.base import Interface
from semente.interfaces.harness.errors import APIError, install_error_handlers
from semente.interfaces.harness.media import decode_media, encode_media
from semente.interfaces.harness.schemas import (
    ErrorResponse,
    HealthResponse,
    RunOutput,
    RunRequest,
    RunResponse,
    SessionStateResponse,
)
from semente.logging import log_error, log_info, log_warning

API_PREFIX = "/v1"

_AUTH_RESPONSES = {
    401: {"model": ErrorResponse, "description": "Missing or invalid Bearer token."},
}
_VALIDATION_RESPONSES = {
    422: {"model": ErrorResponse, "description": "Request validation failed."},
}
_RUN_RESPONSES = {
    **_AUTH_RESPONSES,
    **_VALIDATION_RESPONSES,
    500: {"model": ErrorResponse, "description": "The harness run failed."},
}
_SESSION_RESPONSES = {
    **_AUTH_RESPONSES,
    500: {"model": ErrorResponse, "description": "Could not read the session state."},
}


class HarnessAPI(Interface):
    """The always-on ``/v1`` HTTP surface."""

    type = "api"

    def __init__(self, prefix: str = API_PREFIX, api_key: str | None = None) -> None:
        self.prefix = prefix.rstrip("/") or "/"
        self.api_key = api_key if api_key is not None else os.getenv("SEMENTE_API_KEY")

    def mount(self, app, *, harness, manifest) -> None:
        if getattr(app.state, "_semente_base_api_mounted", False):
            return
        app.state._semente_base_api_mounted = True
        install_error_handlers(app, self.prefix)
        if self.api_key:
            log_info("base API: Bearer auth enabled (SEMENTE_API_KEY)")
        else:
            log_warning(
                "base API: SEMENTE_API_KEY is not set — /v1 runs and session_state are unauthenticated"
            )

        router = APIRouter(prefix=self.prefix, tags=["v1"])
        auth = [Depends(self._require_bearer)]

        @router.get(
            "/health",
            response_model=HealthResponse,
            summary="Liveness check",
            description="Public health probe; never requires the API key.",
        )
        def health() -> HealthResponse:
            return HealthResponse(name=manifest.name, version=__version__)

        @router.post(
            "/runs",
            response_model=RunResponse,
            status_code=201,
            dependencies=auth,
            summary="Create a run",
            description=(
                "Run one harness turn. Media is base64-encoded in the "
                "body; the response carries the same id used in the logs."
            ),
            responses=_RUN_RESPONSES,
        )
        async def create_run(payload: RunRequest) -> RunResponse:
            session_id = payload.session_id or payload.user_id
            run_id = uuid4().hex

            try:
                images = decode_media(payload.images, "images")
                videos = decode_media(payload.videos, "videos")
                audio = decode_media(payload.audio, "audio")
                files = decode_media(payload.files, "files")
            except ValueError as exc:
                raise APIError(422, "validation_error", str(exc)) from exc

            try:
                output = await arun_harness(
                    harness,
                    user_id=payload.user_id,
                    session_id=session_id,
                    input=payload.message,
                    images=images,
                    videos=videos,
                    audio=audio,
                    files=files,
                    channel="api",
                    run_id=run_id,
                )
            except Exception as exc:
                log_error("base API: run failed", exc_info=True)
                raise APIError(500, "internal_error", "The run failed.") from exc

            return RunResponse(
                id=output.run_id or run_id,
                status="completed",
                user_id=payload.user_id,
                session_id=session_id,
                created_at=datetime.now(timezone.utc),
                output=RunOutput(
                    content=output.content or "",
                    images=encode_media(output.images),
                    videos=encode_media(output.videos),
                    audio=encode_media(output.audio),
                    files=encode_media(output.files),
                    metrics=jsonable_encoder(output.metrics) if output.metrics else None,
                    success=bool(output.success),
                    stop=bool(output.stop),
                ),
            )

        @router.get(
            "/users/{user_id}/session_state",
            response_model=SessionStateResponse,
            dependencies=auth,
            summary="Get a user's session state",
            description=(
                "Return the persisted session state for ``user_id``. ``session_id`` "
                "defaults to the user id."
            ),
            responses=_SESSION_RESPONSES,
        )
        async def get_session_state(
            user_id: str,
            session_id: str | None = None,
        ) -> SessionStateResponse:
            sid = session_id or user_id
            try:
                state = await aget_session_state(harness, user_id=user_id, session_id=sid)
            except Exception as exc:
                log_error("base API: session_state failed", exc_info=True)
                raise APIError(500, "internal_error", "Could not read the session state.") from exc
            return SessionStateResponse(
                user_id=user_id,
                session_id=sid,
                state=jsonable_encoder(state or {}),
            )

        app.include_router(router)

    def _require_bearer(self, authorization: str | None = Header(default=None)) -> None:
        if not self.api_key:
            return
        scheme, _, token = (authorization or "").partition(" ")
        if scheme.lower() != "bearer" or not hmac.compare_digest(token, self.api_key):
            raise APIError(401, "unauthorized", "Missing or invalid Bearer token.")
