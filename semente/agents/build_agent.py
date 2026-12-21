"""Agent factory — builds the single agent from a DomainSpec.

The neutral shell: the generic instruction builder (persona + history/summary
context blocks) and the engine-port call. Domain-specific dynamic instructions
and tool selection are supplied by the domain via ``DomainSpec.instructions``
and ``DomainSpec.tools``. The actual agent is built by the selected engine
backend (see ``semente.backends``).
"""

import textwrap
from dataclasses import replace
from typing import Any, Callable

from semente.backends.base import AgentSpec, FallbackAgent, ModelSpec
from semente.backends.registry import get_backend
from semente.configs.config import config
from semente.configs.prompts import get_agent_config
from semente.domain import DomainSpec
from semente.logging import log_debug, log_warning
from semente.models import (
    RouterAgent,
    UnknownProviderError,
    UnsupportedEngineError,
    get_evaluator,
)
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


def _resolve_route_specs(manifest) -> dict[str, ModelSpec]:
    """Extra routed models from ``models.routes`` (empty -> routing is off)."""
    routes = (manifest.models or {}).get("routes") if manifest else None
    return {
        name: ModelSpec(
            provider=entry["provider"],
            model_id=entry["id"],
            thinking=entry.get("thinking"),
        )
        for name, entry in (routes or {}).items()
    }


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
    def allowed_sources() -> list[str]:
        """Enabled property sources, plus the WhatsApp location pin's own source (it is configured, not model-chosen)."""
        from semente.property_sources import enabled_keys, pinned_source

        keys = list(enabled_keys(manifest))
        # The channel publishes the effective pin source at mount (constructor over manifest); before
        # any mount, fall back to the manifest block.
        pin = pinned_source() or ((getattr(manifest, "whatsapp", None) or {}).get("location_pin") or {}).get("source")
        return keys + [pin] if pin and pin not in keys else keys

    crud_tools = feature_tools(manager, allowed_sources)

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


def _build(backend, spec: AgentSpec, role: str, where: str | None = None):
    """Build one agent; registry errors name where the model was configured.

    ``where`` defaults to the manifest key ``models.<role>``; a value that came from the environment
    passes its own label so the message does not point at a manifest block that is not there.
    """
    try:
        return backend.build_agent(spec)
    except (UnknownProviderError, UnsupportedEngineError) as exc:
        raise ValueError(f"{where or f'models.{role}'}: {exc}") from exc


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
    primary_raw = _build(backend, spec, "primary")

    fallback_spec = _resolve_fallback_model_spec(manifest)
    fallback = None
    if fallback_spec is not None:
        log_debug(
            f"build_agent fallback model={fallback_spec.provider}/{fallback_spec.model_id}"
        )
        from_manifest = bool((getattr(manifest, "models", None) or {}).get("fallback"))
        fallback = _build(
            backend, replace(spec, model=fallback_spec), "fallback",
            None if from_manifest else "fallback model (from env FALLBACK_MODEL_PROVIDER/FALLBACK_MODEL_ID)",
        )

    def wrap(agent):
        return FallbackAgent(agent, fallback) if fallback is not None else agent

    primary = wrap(primary_raw)

    route_specs = _resolve_route_specs(manifest)
    if backend.name == "adk" and any(
        s.thinking is not None for s in [spec.model, fallback_spec, *route_specs.values()] if s
    ):
        log_warning("thinking is ignored on engine adk")
    if not route_specs:
        return primary

    routes = {"primary": primary}
    for name, route_spec in route_specs.items():
        routes[name] = wrap(_build(backend, replace(spec, model=route_spec), f"routes.{name}"))

    router_cfg = (manifest.models or {}).get("router") or {}
    evaluator = get_evaluator(
        router_cfg.get("evaluator", "heuristic"), **(router_cfg.get("options") or {})
    )
    missing = [r for r in evaluator.routes if r not in routes]
    if missing:
        raise ValueError(
            f"models.router: evaluator {evaluator.name!r} needs route(s) {missing} "
            f"(declared: {sorted(routes)}); add them under models.routes"
        )
    log_debug(
        f"build_agent routing evaluator={evaluator.name} routes={sorted(routes)}"
    )
    return RouterAgent(routes, evaluator)
