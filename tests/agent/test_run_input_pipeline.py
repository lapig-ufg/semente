"""End-to-end run-input plumbing tests — no engine, no network."""

import json

from semente.core.harness import Harness
from semente.manifest import Manifest
from semente.tools.types import Input


class _FakeTurn:
    content = "ok"
    images = None
    videos = None
    audio = None
    files = None
    metrics = None


class _FakeAgent:
    name = "fake"

    def __init__(self):
        self.seen = None
        self.geo_context_seen = None

    def run(self, agent_input):
        self.seen = agent_input
        self.geo_context_seen = (agent_input.session_state or {}).get(
            "geo_input_context"
        )
        return _FakeTurn()


class _FakeStore:
    def __init__(self):
        self.saved = None

    def get(self, user_id, session_id):
        return None

    def save(self, user_id, session_id, session_state, runs, interaction_assessment=None):
        self.saved = {
            "session_state": session_state,
            "runs": runs,
            "interaction_assessment": interaction_assessment,
        }


def _harness(store=None) -> Harness:
    harness = Harness(
        agent=_FakeAgent(),
        welcoming_agent=object(),
        manifest=Manifest(name="test-app"),
        store=store,
    )
    # Keep the test focused on input plumbing: skip the surrounding agents.
    harness._needs_onboarding = lambda state, user_id: False
    harness._summarize_conversation = lambda *args, **kwargs: None
    harness._interaction_assessment_enabled = lambda: False
    harness._finalize_output = lambda response, user_id: response
    harness._finalize_pending_history = lambda *args, **kwargs: None
    return harness


def test_run_passes_input_bundle_to_agent():
    harness = _harness()
    geojson = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {},
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[0, 0], [0, 1], [1, 1], [1, 0], [0, 0]]],
                },
            }
        ],
    }

    out = harness.run(
        user_id="u",
        session_id="s",
        input=f"Register: {json.dumps(geojson)}",
        session_state={"terms_accepted": True},
    )

    assert out.content == "ok"
    seen = harness.agent.seen
    assert seen.run_input is not None
    assert isinstance(seen.run_input, Input)
    assert seen.run_input.geo is not None
    assert seen.run_input.geo.id == "geojson"
    assert seen.run_input.files == []
    assert '<geo_input id="geojson"/>' in seen.text
    assert harness.agent.geo_context_seen is not None
    assert "<geo_input" in harness.agent.geo_context_seen


def test_run_persists_clean_text_not_raw_geojson():
    store = _FakeStore()
    harness = _harness(store=store)
    geojson = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {},
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[0, 0], [0, 1], [1, 1], [1, 0], [0, 0]]],
                },
            }
        ],
    }

    harness.run(
        user_id="u",
        session_id="s",
        input=f"Register: {json.dumps(geojson)}",
        session_state={"terms_accepted": True},
    )

    saved_user_text = store.saved["runs"][0]["user"]
    assert '<geo_input id="geojson"/>' in saved_user_text
    assert '"coordinates"' not in saved_user_text
    assert "geo_input_context" not in store.saved["session_state"]


def test_run_id_is_threaded_to_the_output():
    harness = _harness()
    out = harness.run(user_id="u", session_id="s", input="hi", run_id="caller-run-id")

    assert out.run_id == "caller-run-id"
