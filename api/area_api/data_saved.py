"""Named queries (§7.8): the site's saved rankings as query parameters.

    metric:<id>       rank areas by one metric (rank_areas_by_metric)
    custom:<preset>   a ready-made place criterion (evaluate_custom_criterion), sorted by it
    lens:<preset>     a rank-worthy preset per MSOA or LAD (/api/v1/area-values/lens/{preset})
    school:<axis>     the site's school ranking (/api/v1/school-rankings/{axis}); data_query_schools reads it

`expand` merges the call's own parameters over the named parts, so `scope`, `filters` or `sort.dir` refine one.
"""
from __future__ import annotations

import difflib
from typing import Any, Mapping

from . import custom_criteria, schools
from .data_envelope import DataError

KINDS = ("metric", "custom", "lens", "school")


def _names() -> list[str]:
    presets = [entry["criterion"]["id"] for entry in custom_criteria.presets()["presets"]]
    return ([f"custom:{preset}" for preset in presets] + [f"lens:{preset}" for preset in custom_criteria.LENS_PRESETS]
            + [f"school:{axis}" for axis in schools.RANKING_CAVEATS])


def _unknown(name: str) -> DataError:
    return DataError("unknown-field", field=name, didYouMean=difflib.get_close_matches(name, _names(), n=3),
                     valid="describe_data(kind: 'ranking') lists the named queries")


def expand(args: Mapping[str, Any]) -> dict:
    """The call with its `saved` name expanded (school:<axis> stays named: there is nothing to expand it into)."""
    args = {key: value for key, value in args.items() if value is not None}
    name = args.pop("saved", None)
    if name is None:
        return args
    kind, _, key = name.partition(":")
    if kind == "metric" and key:
        named = {"kind": "area", "sort": {"metric": key}, "fields": [key]}
    elif kind == "custom" and custom_criteria.preset_criterion(key) is not None:
        named = {"kind": "area", "sort": {"metric": name}}
    elif kind == "lens" and key in custom_criteria.LENS_PRESETS:
        named = {"kind": "area", "level": "msoa", "sort": {"metric": name}}
    elif kind == "school" and key in schools.RANKING_CAVEATS:
        named = {"kind": "school", "saved": name}
    else:
        raise _unknown(name)
    return {**named, **args}


def list_saved() -> list[dict]:
    """The named query kinds for describe_data(kind: "ranking"): name, what it expands to, and the ids it takes."""
    return [
        {"name": "metric:<id>", "expandsTo": {"sort": {"metric": "<id>"}, "level": "the metric's carrier"},
         "ids": "describe_data() metric ids", "was": "rank_areas_by_metric"},
        {"name": "custom:<preset>", "expandsTo": {"sort": {"metric": "custom:<preset>"}},
         "ids": [entry["criterion"]["id"] for entry in custom_criteria.presets()["presets"]],
         "was": "evaluate_custom_criterion"},
        {"name": "lens:<preset>", "expandsTo": {"level": "msoa", "sort": {"metric": "lens:<preset>"}},
         "ids": list(custom_criteria.LENS_PRESETS), "was": "/api/v1/area-values/lens/{preset}"},
        {"name": "school:<axis>", "expandsTo": {"kind": "school", "ranking": "<axis>"},
         "ids": list(schools.RANKING_CAVEATS), "was": "/api/v1/school-rankings/{axis}"},
    ]
