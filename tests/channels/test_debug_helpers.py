"""Tests of the Streamlit debug-panel extractors (no Streamlit import)."""

from semente.channels.ui.streamlit.debug_helpers import (
    extract_metrics,
    extract_session_state,
    extract_turn_debug_data,
)
from semente.core.types import StepOutput


def test_extract_turn_debug_data_uses_the_current_step_output():
    response = StepOutput(
        content="the answer",
        run_id="run-123",
        success=True,
        metrics={
            "provider": "fake",
            "model_id": "model",
            "input_tokens": 3,
            "output_tokens": 4,
            "total_tokens": 7,
            "tools": [{"name": "echo", "duration": 0.1, "is_error": False}],
        },
        steps=[StepOutput(content="child", step_name="tool", run_id="run-123")],
    )

    data = extract_turn_debug_data(
        response,
        session_id="s1",
        user_query="hi",
        session_state={"user_persona": {"name": "Ana"}},
    )

    assert data["run_id"] == "run-123"
    assert data["status"] == "success"
    assert data["content"] == "the answer"
    assert data["metrics_summary"]["total_tokens"] == 7
    assert data["tool_calls_log"][0]["tool_name"] == "echo"
    assert data["agent_routing_trace"][0]["run_id"] == "run-123"
    assert data["step_results_summary"][0]["step_name"] == "tool"
    assert data["session_state"]["user_persona"]["name"] == "Ana"


def test_extract_metrics_accepts_objects():
    class Metrics:
        input_tokens = 1
        output_tokens = 2
        total_tokens = 3
        duration = 0.5

    assert extract_metrics(Metrics()) == {
        "input_tokens": 1,
        "output_tokens": 2,
        "total_tokens": 3,
        "duration": 0.5,
    }


def test_extract_session_state_formats_known_values():
    state = extract_session_state(
        {"terms_accepted": 1, "user_persona": {"name": "Ana"}, "other": "x"}
    )

    assert state["terms_accepted"] is True
    assert state["user_persona"] == {"name": "Ana"}
    assert state["other"] == "x"
