"""Semente — multi-agent AI chat framework for land use and agriculture.

Extracted from Pasto Legal (LAPIG/UFG). The domain-neutral engine lives here;
each application supplies a :class:`semente.domain.DomainSpec` (tools, knowledge,
skills) plus a ``semente.yaml`` manifest.

The public API below is the stable surface domains import from. Domains never
import the underlying agent engine (Agno) directly — see `docs/architecture/index.md`.
"""

__version__ = "0.4.0"

from semente.channels import Channel
from semente.context import Context
from semente.domain import DomainSpec
from semente.gates import Gate, GateChain, GateContext, GatePhase, GateResult
from semente.interfaces import Interface
from semente.logging import log_debug, log_error, log_info, log_warning
from semente.skills import load_skills
from semente.tools import (
    Audio,
    Calculator,
    File,
    GeoInput,
    Image,
    Input,
    ToolResult,
    Video,
    tool,
)

__all__ = [
    "DomainSpec",
    "Channel",
    "Interface",
    "Gate",
    "GateChain",
    "GateContext",
    "GatePhase",
    "GateResult",
    "Context",
    "tool",
    "ToolResult",
    "Image",
    "Video",
    "File",
    "Audio",
    "GeoInput",
    "Input",
    "Calculator",
    "load_skills",
    "log_debug",
    "log_info",
    "log_warning",
    "log_error",
    "__version__",
]
