"""Agent factory — builds the single agent from a DomainSpec.

The neutral shell: the generic instruction builder (persona + history/summary
context blocks) and the engine-port call. Domain-specific dynamic instructions
and tool selection are supplied by the domain via ``DomainSpec.instructions``
and ``DomainSpec.tools``. The actual agent is built by the selected engine
backend (see ``semente.backends``).
"""

import textwrap
from typing import Any, Callable

from semente.backends.base import AgentSpec, ModelSpec
from semente.backends.registry import get_backend
from semente.configs.config import config
from semente.configs.prompts import get_agent_config
from semente.domain import DomainSpec
from semente.logging import log_debug
from semente.models import UnknownProviderError, UnsupportedEngineError
from semente.schemas.user_persona import UserPersona


def persona_text(session_state) -> str:
    user_persona = session_state.get("user_persona", None)
    if user_persona is None:
        return get_agent_config("single_agent")["persona_fallback"].strip()
    try:
        if isinstance(user_persona, dict):
            user_persona = UserPersona.model_validate(user_persona)
        return str(user_persona)
    except Exception:
        return str(user_persona)


def context_blocks(session_state) -> str:
    """Build the <history_context> and <conversation_summary> blocks read
    from session_state, to be prepended to the agent instructions.
    """
    parts: list[str] = []

    history_context = session_state.get("history_context") or ""
    if history_context:
        parts.append(f"<history_context>\n{history_context}\n</history_context>")

    conversation_summary = session_state.get("conversation_summary") or ""
    if conversation_summary:
        parts.append(
            f"<conversation_summary>\n{conversation_summary}\n</conversation_summary>"
        )

    geo_input_context = session_state.get("geo_input_context") or ""
    if geo_input_context:
        parts.append(
            f"<geo_input_context>\n{geo_input_context}\n</geo_input_context>"
        )

    return "\n".join(parts)


def _default_instructions(domain_spec: DomainSpec) -> Callable[[Any], str]:
    """Generic instruction builder: persona + context blocks + static default text."""
    agent_config = get_agent_config(domain_spec.agent_config)

    def instructions(run_context) -> str:
        session_state = run_context.session_state or {}
        ctx_blocks = context_blocks(session_state)
        persona = persona_text(session_state)

        return textwrap.dedent(f"""\
            {ctx_blocks}

            <user-persona>
            {persona}
            </user-persona>

            {agent_config['instructions_default'].strip()}
        """).strip()

    return instructions


def _resolve_model_spec(manifest) -> ModelSpec | None:
    """Manifest model override, or None (backend falls back to env config)."""
    primary = (manifest.models or {}).get("primary") if manifest else None
    if primary:
        return ModelSpec(
            provider=primary.get("provider", "google"),
            model_id=primary.get("id", "gemini-3.5-flash-lite"),
            thinking=primary.get("thinking"),
        )
    return None


def _resolve_fallback_model_spec(manifest) -> ModelSpec | None:
    """Fallback model from manifest ``models.fallback``, else env config."""
    fb = (manifest.models or {}).get("fallback") if manifest else None
    if fb:
        return ModelSpec(
            provider=fb.get("provider", "google"),
            model_id=fb.get("id"),
            thinking=fb.get("thinking"),
        )
    if config.FALLBACK_MODEL_PROVIDER and config.FALLBACK_MODEL_ID:
        return ModelSpec(
            provider=config.FALLBACK_MODEL_PROVIDER,
            model_id=config.FALLBACK_MODEL_ID,
        )
    return None


def _with_skills(spec: AgentSpec) -> AgentSpec:
    """Inject skills as a prompt snippet + access tools (engine-agnostic).

    Replaces agno's Skills system: every backend gets the same
    ``<skills_system>`` instructions and the three skill access tools, so
    skills work identically on agno, ADK, and bare.
    """
    skills = spec.skills
    if skills is None:
        return spec

    from dataclasses import replace

    snippet = skills.get_system_prompt_snippet()
    skill_tools = skills.get_tools()

    orig_instructions = spec.instructions

    def instructions(run_context=None):
        base = orig_instructions(run_context) if callable(orig_instructions) else str(orig_instructions)
        return base + "\n\n" + snippet

    orig_tools = spec.tools
    if callable(orig_tools) and not isinstance(orig_tools, list):

        def tools(run_context=None):
            return list(orig_tools(run_context)) + skill_tools

    else:
        tools = list(orig_tools or []) + skill_tools

    return replace(spec, instructions=instructions, tools=tools)


def _load_geo_files(manifest) -> None:
    """Register the manifest's ``geo_files`` as sources whether or not ``feature_types`` is declared;
    a missing or corrupted file stops startup."""
    if manifest is not None and getattr(manifest, "geo_files", None):
        from semente.features.geo_files import load_geo_files

        load_geo_files(manifest)


def _with_features(spec: AgentSpec, manifest) -> AgentSpec:
    """Inject the feature CRUD tools and the ``<feature_types>`` description when the manifest declares
    ``feature_types``; otherwise the spec is returned untouched."""
    if manifest is None or not getattr(manifest, "feature_types", None):
        return spec

    from dataclasses import replace

    from semente.features.manager import configure
    from semente.features.tools import feature_tools

    manager = configure(manifest)
    snippet = manager.describe()
    crud_tools = feature_tools(manager)

    orig_instructions = spec.instructions

    def instructions(run_context=None):
        base = orig_instructions(run_context) if callable(orig_instructions) else str(orig_instructions)
        return base + "\n\n" + snippet

    orig_tools = spec.tools
    if callable(orig_tools) and not isinstance(orig_tools, list):

        def tools(run_context=None):
            return list(orig_tools(run_context)) + crud_tools

    else:
        tools = list(orig_tools or []) + crud_tools

    return replace(spec, instructions=instructions, tools=tools)


def _tools_summary(tools) -> str:
    if callable(tools) and not isinstance(tools, (list, tuple)):
        return "dynamic"
    names = [getattr(t, "name", None) or getattr(t, "__name__", None) for t in tools or []]
    names = [name for name in names if name]
    return f"{len(list(tools or []))}" + (f" names={','.join(names)}" if names else "")


def _build(backend, spec: AgentSpec, role: str):
    """Build one agent; registry errors name the manifest key (``models.<role>``)."""
    try:
        return backend.build_agent(spec)
    except (UnknownProviderError, UnsupportedEngineError) as exc:
        raise ValueError(f"models.{role}: {exc}") from exc


def build_agent(domain_spec: DomainSpec, manifest: Any = None):
    """Assemble the single agent for a domain via the selected engine backend.

    Args:
        domain_spec: The domain's tools/knowledge/skills/instructions.
        manifest: Optional :class:`semente.manifest.Manifest` for model/engine override.

    Returns:
        A backend ``Agent`` (port protocol) ready to be wired into the app.
    """
    agent_config = get_agent_config(domain_spec.agent_config)

    spec = AgentSpec(
        name=agent_config["name"],
        instructions=domain_spec.instructions or _default_instructions(domain_spec),
        tools=domain_spec.tools,
        knowledge=domain_spec.knowledge,
        skills=domain_spec.skills,
        model=_resolve_model_spec(manifest),
    )
    spec = _with_skills(spec)
    _load_geo_files(manifest)
    spec = _with_features(spec, manifest)

    engine = getattr(manifest, "engine", None) if manifest else None
    backend = get_backend(engine)
    log_debug(
        f"build_agent name={spec.name} backend={backend.name} "
        f"model={f'{spec.model.provider}/{spec.model.model_id}' if spec.model else 'default'} "
        f"tools=[{_tools_summary(spec.tools)}] "
        f"skills={'yes' if spec.skills is not None else 'no'} "
        f"knowledge={'yes' if spec.knowledge is not None else 'no'}"
    )
    primary = _build(backend, spec, "primary")

    fallback_spec = _resolve_fallback_model_spec(manifest)
    if fallback_spec is None:
        return primary

    from dataclasses import replace

    from semente.backends.base import FallbackAgent

    log_debug(
        f"build_agent fallback model={fallback_spec.provider}/{fallback_spec.model_id}"
    )
    fallback = _build(backend, replace(spec, model=fallback_spec), "fallback")
    return FallbackAgent(primary, fallback)
