"""Tests of the always-on base HTTP API (``/v1``)."""

from __future__ import annotations

import base64

from fastapi import FastAPI
from fastapi.testclient import TestClient

from semente.core.types import StepOutput
from semente.interfaces.harness import HarnessAPI
from semente.manifest import Manifest
from semente.tools.types import Audio, File, Image


class FakeHarness:
    name = "fake"

    def __init__(self):
        self.calls = []
        self.state = {}
        self.fail = False
        self.output = None

    def run(self, **kwargs):
        self.calls.append(kwargs)
        if self.fail:
            raise RuntimeError("boom")
        return self.output or StepOutput(content="ok", run_id=kwargs["run_id"])

    async def arun(self, **kwargs):
        return self.run(**kwargs)

    def get_session_state(self, user_id=None, session_id=""):
        return self.state

    async def aget_session_state(self, user_id=None, session_id=""):
        return self.state


def _client(harness=None, *, api_key="", manifest=None):
    harness = harness or FakeHarness()
    app = FastAPI()
    HarnessAPI(api_key=api_key).mount(
        app,
        harness=harness,
        manifest=manifest or Manifest(name="test-app"),
    )
    return TestClient(app), harness


def _b64(value: bytes) -> str:
    return base64.b64encode(value).decode("ascii")


def test_health_is_public():
    client, _ = _client(api_key="secret")
    response = client.get("/v1/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["name"] == "test-app"
    assert body["api_version"] == "v1"


def test_run_text_returns_completed_run_with_the_log_id():
    client, harness = _client()
    response = client.post("/v1/runs", json={"user_id": "u1", "message": "hello"})

    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "completed"
    assert body["user_id"] == "u1"
    assert body["session_id"] == "u1"
    assert body["output"]["content"] == "ok"

    call = harness.calls[0]
    assert call["user_id"] == "u1"
    assert call["session_id"] == "u1"
    assert call["input"] == "hello"
    assert call["channel"] == "api"
    assert call["run_id"] == body["id"]


def test_run_accepts_an_explicit_session_id():
    client, harness = _client()
    response = client.post(
        "/v1/runs",
        json={"user_id": "u1", "session_id": "s2", "message": "hello"},
    )

    assert response.status_code == 201
    assert response.json()["session_id"] == "s2"
    assert harness.calls[0]["session_id"] == "s2"


def test_run_decodes_media():
    client, harness = _client()
    response = client.post(
        "/v1/runs",
        json={
            "user_id": "u1",
            "images": [{"data": _b64(b"img"), "mime_type": "image/png"}],
            "audio": [{"data": _b64(b"aud"), "mime_type": "audio/ogg"}],
            "files": [
                {"data": _b64(b"doc"), "mime_type": "application/pdf", "name": "doc.pdf"}
            ],
        },
    )

    assert response.status_code == 201
    call = harness.calls[0]
    assert isinstance(call["images"][0], Image)
    assert call["images"][0].content == b"img"
    assert isinstance(call["audio"][0], Audio)
    assert call["audio"][0].content == b"aud"
    assert isinstance(call["files"][0], File)
    assert call["files"][0].name == "doc.pdf"
    assert call["files"][0].filename == "doc.pdf"


def test_run_encodes_output_media():
    client, harness = _client()
    harness.output = StepOutput(
        content="ok",
        images=[
            Image(content=b"img", mime_type="image/png"),
            Image(url="https://example.test/image.png"),
        ],
        audio=[Audio(content=b"aud", mime_type="audio/ogg", transcript="hi")],
        files=[File(content=b"doc", mime_type="application/pdf", name="doc.pdf")],
    )

    body = client.post("/v1/runs", json={"user_id": "u1", "message": "hello"}).json()

    assert body["output"]["images"][0]["data"] == _b64(b"img")
    assert body["output"]["images"][1]["url"] == "https://example.test/image.png"
    assert body["output"]["audio"][0]["transcript"] == "hi"
    assert body["output"]["files"][0]["name"] == "doc.pdf"


def test_validation_errors_use_the_envelope():
    client, _ = _client()

    missing_user = client.post("/v1/runs", json={"message": "hello"})
    assert missing_user.status_code == 422
    assert missing_user.json()["error"]["code"] == "validation_error"

    empty = client.post("/v1/runs", json={"user_id": "u1"})
    assert empty.status_code == 422
    assert empty.json()["error"]["code"] == "validation_error"


def test_bad_base64_is_a_validation_error():
    client, harness = _client()
    response = client.post(
        "/v1/runs",
        json={
            "user_id": "u1",
            "images": [{"data": "not-base64!", "mime_type": "image/png"}],
        },
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"
    assert harness.calls == []


def test_harness_failure_is_a_500_envelope():
    client, harness = _client()
    harness.fail = True

    response = client.post("/v1/runs", json={"user_id": "u1", "message": "hello"})

    assert response.status_code == 500
    body = response.json()
    assert body["error"]["code"] == "internal_error"
    assert "boom" not in body["error"]["message"]


def test_session_state_defaults_and_accepts_a_session_id():
    client, harness = _client()
    harness.state = {"step": "persona"}

    default = client.get("/v1/users/u1/session_state").json()
    assert default == {
        "user_id": "u1",
        "session_id": "u1",
        "state": {"step": "persona"},
    }

    explicit = client.get("/v1/users/u1/session_state?session_id=s2").json()
    assert explicit["session_id"] == "s2"


def test_bearer_auth_when_configured():
    client, _ = _client(api_key="secret")

    assert client.post("/v1/runs", json={"user_id": "u1", "message": "hi"}).status_code == 401
    assert (
        client.post(
            "/v1/runs",
            json={"user_id": "u1", "message": "hi"},
            headers={"Authorization": "Bearer wrong"},
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/v1/runs",
            json={"user_id": "u1", "message": "hi"},
            headers={"Authorization": "Bearer secret"},
        ).status_code
        == 201
    )
    assert client.get("/v1/users/u1/session_state").status_code == 401
    assert (
        client.get(
            "/v1/users/u1/session_state",
            headers={"Authorization": "Bearer secret"},
        ).status_code
        == 200
    )


def test_unknown_v1_route_uses_the_envelope():
    client, _ = _client()
    response = client.get("/v1/nope")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"
