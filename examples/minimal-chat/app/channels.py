"""Example channel — run the agent and read session state over HTTP.

Two routes:

* ``POST /simple/run`` — run one harness turn.
* ``GET  /simple/session/{user_id}`` — read the persisted session state.

The channel is registered by ``main.py`` and enabled by name in
``semente.yaml``/``DomainSpec``.
"""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel

from semente.channels import Channel


class RunRequest(BaseModel):
    user_id: str
    message: str
    session_id: str | None = None


class RunResponse(BaseModel):
    user_id: str
    session_id: str
    content: str


class SimpleChannel(Channel):
    """Minimal HTTP surface for manual testing."""

    type = "simple"

    def __init__(self, prefix: str = "/simple", tags: list[str] | None = None) -> None:
        self.prefix = prefix
        self.tags = tags or ["simple"]

    def mount(self, app, *, harness, manifest) -> None:
        router = APIRouter(prefix=self.prefix, tags=self.tags)

        @router.post("/run", response_model=RunResponse)
        async def run(payload: RunRequest) -> RunResponse:
            session_id = payload.session_id or payload.user_id
            result = await harness.arun(
                user_id=payload.user_id,
                session_id=session_id,
                input=payload.message,
                channel=self.type,
            )
            return RunResponse(
                user_id=payload.user_id,
                session_id=session_id,
                content=result.content or "",
            )

        @router.get("/session/{user_id}")
        async def session(user_id: str, session_id: str | None = None):
            sid = session_id or user_id
            return jsonable_encoder(
                {
                    "user_id": user_id,
                    "session_id": sid,
                    "state": await harness.aget_session_state(user_id=user_id, session_id=sid),
                }
            )

        app.include_router(router)
