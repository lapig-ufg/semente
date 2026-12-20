"""Wire schemas for the base HTTP API (``/v1``)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, model_validator


class ErrorDetail(BaseModel):
    code: str = Field(description="Stable machine-readable error code.")
    message: str = Field(description="Human-readable error message.")
    details: Any = Field(default=None, description="Optional structured details.")


class ErrorResponse(BaseModel):
    """The ``/v1`` error envelope."""

    error: ErrorDetail


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    name: str
    version: str
    api_version: str = "v1"


class MediaInput(BaseModel):
    """One base64-encoded input attachment."""

    data: str = Field(description="Base64-encoded bytes (a data: URL is accepted).")
    mime_type: str = Field(min_length=1, description="MIME type, e.g. image/png.")
    name: Optional[str] = Field(default=None, description="File name (files only).")


class MediaOutput(BaseModel):
    """One output attachment: base64 content and/or a URL, plus metadata."""

    data: Optional[str] = None
    url: Optional[str] = None
    mime_type: Optional[str] = None
    name: Optional[str] = None
    transcript: Optional[str] = None


class RunRequest(BaseModel):
    user_id: str = Field(min_length=1)
    session_id: Optional[str] = Field(default=None, min_length=1)
    message: str = ""
    images: list[MediaInput] = Field(default_factory=list)
    videos: list[MediaInput] = Field(default_factory=list)
    audio: list[MediaInput] = Field(default_factory=list)
    files: list[MediaInput] = Field(default_factory=list)

    @model_validator(mode="after")
    def _require_message_or_media(self) -> "RunRequest":
        if not self.message.strip() and not (
            self.images or self.videos or self.audio or self.files
        ):
            raise ValueError("message or at least one media item is required")
        return self


class RunOutput(BaseModel):
    content: str = ""
    images: list[MediaOutput] = Field(default_factory=list)
    videos: list[MediaOutput] = Field(default_factory=list)
    audio: list[MediaOutput] = Field(default_factory=list)
    files: list[MediaOutput] = Field(default_factory=list)
    metrics: Optional[dict[str, Any]] = None
    success: bool = True
    stop: bool = False


class RunResponse(BaseModel):
    id: str
    status: Literal["completed"] = "completed"
    user_id: str
    session_id: str
    created_at: datetime
    output: RunOutput


class SessionStateResponse(BaseModel):
    user_id: str
    session_id: str
    state: dict[str, Any] = Field(default_factory=dict)
