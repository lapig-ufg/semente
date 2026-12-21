"""WhatsApp channel — a FastAPI router factory (engine-free).

Wraps the Harness behind the WhatsApp Business API webhook; the router is
mounted directly on the app by ``build_app``.
"""

from __future__ import annotations

from os import getenv
from typing import List, Optional

from fastapi.routing import APIRouter

from semente.channels.base import Channel
from semente.channels.messaging.whatsapp.location import LocationPin, resolve_location_pin, validate_location_texts
from semente.channels.messaging.whatsapp.router import attach_routes
from semente.property_sources import set_pinned_source


class Whatsapp(Channel):
    type = "whatsapp"

    def __init__(
        self,
        agent=None,
        prefix: str = "/whatsapp",
        tags: Optional[List[str]] = None,
        show_reasoning: bool = False,
        send_user_number_to_context: bool = False,
        access_token: Optional[str] = None,
        phone_number_id: Optional[str] = None,
        verify_token: Optional[str] = None,
        media_timeout: int = 30,
        enable_encryption: bool = False,
        encryption_key: Optional[str] = None,
        location_source: Optional[str] = None,
        location_feature_type: Optional[str] = None,
    ):
        """``location_source`` / ``location_feature_type`` make a location pin register a feature of that
        type through that ``FeatureSource`` key; they override the manifest's ``whatsapp.location_pin``.
        Without either, a pin keeps the default behavior."""
        self.agent = agent
        self.prefix = prefix
        self.tags = tags or ["Whatsapp"]
        self.show_reasoning = show_reasoning
        self.send_user_number_to_context = send_user_number_to_context
        self.access_token = access_token
        self.phone_number_id = phone_number_id
        self.verify_token = verify_token
        self.media_timeout = media_timeout
        self.enable_encryption = enable_encryption
        self.location_source = location_source
        self.location_feature_type = location_feature_type
        self._location_pin: Optional[LocationPin] = None

        self._encryption_key: Optional[bytes] = None
        if enable_encryption:
            raw_key = encryption_key or getenv("WHATSAPP_ENCRYPTION_KEY")
            if not raw_key:
                raise ValueError(
                    "WHATSAPP_ENCRYPTION_KEY is not set. Set the environment variable or pass encryption_key."
                )
            self._encryption_key = bytes.fromhex(raw_key)
            if len(self._encryption_key) != 32:
                raise ValueError("encryption_key must be exactly 32 bytes (64 hex chars)")

    def mount(self, app, *, harness, manifest) -> None:
        """Bind the harness (when not supplied) and mount the webhook router."""
        if self.agent is None:
            self.agent = harness
        validate_location_texts()
        configured = (getattr(manifest, "whatsapp", None) or {}).get("location_pin") or {}
        # The constructor argument wins over the manifest, key by key.
        self._location_pin = resolve_location_pin(
            self.location_source or configured.get("source"),
            self.location_feature_type or configured.get("feature_type"),
            manifest,
        )
        set_pinned_source(self._location_pin.source if self._location_pin else None)
        app.include_router(self.get_router())

    def get_router(self) -> APIRouter:
        if self.agent is None:
            raise ValueError("Whatsapp is not bound to a harness (pass agent= or mount it via build_app).")
        router = APIRouter(prefix=self.prefix, tags=self.tags)
        location_pin = self._location_pin
        if location_pin is None and self.location_source:
            # Called directly (not through mount): there is no manifest to check against.
            location_pin = resolve_location_pin(self.location_source, self.location_feature_type, None)
        return attach_routes(
            router=router,
            agent=self.agent,
            show_reasoning=self.show_reasoning,
            send_user_number_to_context=self.send_user_number_to_context,
            access_token=self.access_token,
            phone_number_id=self.phone_number_id,
            verify_token=self.verify_token,
            media_timeout=self.media_timeout,
            enable_encryption=self.enable_encryption,
            encryption_key=self._encryption_key,
            location_pin=location_pin,
        )
