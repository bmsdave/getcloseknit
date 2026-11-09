"""Shared types for agent tools (kept apart from the registry so tool
modules can be imported without a cycle)."""
from dataclasses import dataclass, field
from functools import partial
from typing import Any, Callable

from pydantic import BaseModel, ConfigDict

from .evidence import EvidenceReader
from .repository import load_fact_values, load_match_evidence, load_zone_distances, load_zone_lsoas, type_figure


class ToolNotFound(KeyError):
    pass


class InvalidToolArguments(ValueError):
    """`validation` is the schema's refusal of the call, when that is what failed; a handler's own check leaves it None."""
    validation = None


@dataclass(frozen=True)
class ToolContext:
    reader: EvidenceReader
    # (profile, served=None): the match evidence rows, for the request's scope (scope.Scope) when given. Assistants
    # read an own criterion's share on too few places as null (round 3 row 7); the web map calls it unbound.
    load_match_rows: Callable[..., list[dict]] = partial(load_match_evidence, strict_shares=True)
    # repository.type_figure for assistants: an implausibly low typical price steps up (round 3 row 15).
    type_figure: Callable[..., dict | None] = partial(type_figure, plausibility_guard=True)
    load_zone_lsoas: Callable[[Any], set[str] | None] = load_zone_lsoas
    # Metres from every area to the zones (the Where criterion); None falls back to inside/outside.
    load_zone_distances: Callable[[Any, float], dict | None] = load_zone_distances
    # (layers, served=None): every LSOA's value of each map layer, for find_areas' facts (area_levels).
    load_fact_values: Callable[..., dict] = load_fact_values
    cancel: Callable[[], bool] | None = None
    # The MCP session's usage tag (area_api.usage.session_tag): /go links carry it so a click-out is
    # counted against the conversation that produced it.
    session: str | None = None
    # Whose call this is (area_api.usage.traffic): live, team or tech, stored with any feedback it sends.
    traffic: str = "live"


class StrictInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NoArguments(StrictInput):
    pass


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_model: type[BaseModel]
    handler: Callable[[ToolContext, Any], dict]
    schema_version: str
    tags: tuple[str, ...] = field(default=())
