"""Data extraction helpers for the Streamlit debug panel.

Converts the current ``StepOutput`` turn envelope into plain dicts/lists that
Streamlit can safely serialize and keep in ``st.session_state`` across reruns.
"""

from time import time
from typing import Any, Dict, List


def truncate_string(s: Any, max_len: int = 500) -> str:
    """Convert any value to a string and truncate it when too long."""
    if s is None:
        return "None"
    text = str(s)
    if len(text) > max_len:
        return text[:max_len] + f"... (truncated, {len(text)} chars total)"
    return text


def extract_session_state(session_state: Dict[str, Any]) -> Dict[str, Any]:
    """Format a session_state dict with human-readable values for known keys."""
    if not session_state:
        return {}

    result: Dict[str, Any] = {}
    for key, value in session_state.items():
        try:
            result[key] = _format_state_value(key, value)
        except Exception:
            result[key] = truncate_string(value, 200)
    return result


def _format_state_value(key: str, value: Any) -> Any:
    """Format a single session state value based on its key."""
    if value is None:
        return None

    if key in ("is_greeted", "terms_accepted"):
        return bool(value)

    if key == "user_persona":
        if isinstance(value, dict):
            return {k: truncate_string(v, 100) for k, v in value.items()}
        return truncate_string(value, 200)

    if key in ("all_properties", "candidate_properties"):
        if isinstance(value, list):
            return [
                {k: truncate_string(v, 100) for k, v in prop.items()}
                if isinstance(prop, dict)
                else truncate_string(prop, 200)
                for prop in value
            ]
        return truncate_string(value, 300)

    if key == "delivered_media":
        if isinstance(value, (dict, list)):
            return f"{len(value)} entries"
        return truncate_string(value, 200)

    if isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return truncate_string(value, 200)
    if isinstance(value, (list, dict)):
        return truncate_string(value, 500)
    return truncate_string(value, 300)


def extract_metrics(metrics: Any) -> Dict[str, Any]:
    """Flatten a Semente/engine metrics object or dict into plain values."""
    if metrics is None:
        return {}

    getter = metrics.get if isinstance(metrics, dict) else lambda k, default=None: getattr(metrics, k, default)
    result: Dict[str, Any] = {}

    for field in (
        "provider",
        "model_id",
        "provider_rounds",
        "input_tokens",
        "output_tokens",
        "total_tokens",
        "audio_input_tokens",
        "audio_output_tokens",
        "audio_total_tokens",
        "cache_read_tokens",
        "cache_write_tokens",
        "reasoning_tokens",
        "cost",
        "duration",
        "time_to_first_token",
    ):
        value = getter(field)
        if value is not None:
            result[field] = value

    # Agno-style per-model breakdowns.
    details = getter("details")
    if details:
        breakdowns: List[Dict[str, Any]] = []
        for model_type, model_metrics_list in details.items():
            for item in model_metrics_list:
                # Items are objects (agno) or dicts (after the router flattened them).
                get = item.get if isinstance(item, dict) else lambda k, d=None, _i=item: getattr(_i, k, d)
                breakdowns.append(
                    {
                        "model_type": model_type,
                        "model_id": get("id", "unknown"),
                        "provider": get("provider", "unknown"),
                        "input_tokens": get("input_tokens", 0),
                        "output_tokens": get("output_tokens", 0),
                        "total_tokens": get("total_tokens", 0),
                        "cost": get("cost", None),
                    }
                )
        result["model_breakdowns"] = breakdowns

    return result


def extract_tool_calls(metrics: Any) -> List[Dict[str, Any]]:
    """Extract tool-call records from a metrics object/dict."""
    if metrics is None:
        return []
    raw = metrics.get("tools") if isinstance(metrics, dict) else getattr(metrics, "tools", None)
    if not raw:
        return []

    calls: List[Dict[str, Any]] = []
    for item in raw:
        if isinstance(item, dict):
            name = item.get("name") or item.get("tool_name") or "unknown"
            duration = item.get("duration")
            is_error = bool(item.get("is_error") or item.get("error"))
            args = item.get("args") or item.get("tool_args") or {}
            result = item.get("result")
        else:
            name = getattr(item, "name", None) or getattr(item, "tool_name", "unknown")
            duration = getattr(item, "duration", None)
            is_error = bool(getattr(item, "is_error", False))
            args = getattr(item, "args", None) or getattr(item, "tool_args", None) or {}
            result = getattr(item, "result", None)
        calls.append(
            {
                "tool_name": name,
                "tool_args": args if isinstance(args, dict) else truncate_string(args, 300),
                "result": truncate_string(result, 500) if result is not None else None,
                "status": "error" if is_error else "success",
                "duration": duration,
                "agent_name": "assistant",
            }
        )
    return calls


def extract_step_results(response: Any) -> List[Dict[str, Any]]:
    """Extract nested step summaries from a current ``StepOutput``."""
    summaries: List[Dict[str, Any]] = []
    raw_steps = getattr(response, "steps", None)
    if not raw_steps:
        return summaries
    for step in raw_steps:
        if isinstance(step, list):
            summaries.extend(_extract_single_step(sub) for sub in step)
        else:
            summaries.append(_extract_single_step(step))
    return summaries


def _extract_single_step(step: Any) -> Dict[str, Any]:
    return {
        "step_name": getattr(step, "step_name", None),
        "content": truncate_string(getattr(step, "content", None), 300),
        "success": getattr(step, "success", None),
        "run_id": getattr(step, "run_id", None),
    }


def extract_turn_debug_data(
    response: Any,
    session_id: str,
    user_query: str,
    *,
    session_state: Dict[str, Any] | None = None,
    agent_name: str = "assistant",
) -> Dict[str, Any]:
    """Build the debug payload for one completed harness turn."""
    metrics = extract_metrics(getattr(response, "metrics", None))
    tool_calls = extract_tool_calls(getattr(response, "metrics", None))
    success = getattr(response, "success", True)
    status = "success" if success else "error"
    content = truncate_string(getattr(response, "content", None), 500)
    run_id = getattr(response, "run_id", None)

    trace = [
        {
            "agent_name": agent_name,
            "model": metrics.get("model_id", "?"),
            "model_provider": metrics.get("provider", ""),
            "status": status,
            "content": content,
            "run_id": run_id,
            "tool_calls": tool_calls,
        }
    ]

    return {
        "timestamp": int(time()),
        "session_id": session_id,
        "user_query": truncate_string(user_query, 300),
        "run_id": run_id,
        "status": status,
        "content": content,
        "session_state": extract_session_state(session_state or {}),
        "agent_routing_trace": trace,
        "tool_calls_log": tool_calls,
        "metrics_summary": metrics,
        "step_results_summary": extract_step_results(response),
    }
