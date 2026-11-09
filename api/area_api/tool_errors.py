"""The teaching error: a wrong call answers what went wrong, this tool's fields and a valid example, as JSON.

One shape on MCP and /api/v2/tools. A caller that sent a wrong call learns the fix from the answer, not from a second
guess: {"error", "tool", "problems": [{"field", "problem", "didYouMean", "got"}], "fields": {name: {type, required,
use, allowed, findWith}}, "example"}. It covers schema refusals and the refusals handlers raise (a bad profile, an
unknown borough, an area that does not exist). A DataError already teaches and passes through; a failure that is not
the caller's stays as errors.classify words it, and internal-error says nothing.
"""
from __future__ import annotations

import difflib
import json
import re
from functools import lru_cache
from typing import Any, Mapping, Sequence

from pydantic import BaseModel, ValidationError

from . import errors, tool_guide
from .call_notes import RateAnswerInput
from .data_envelope import SEPARATORS, DataError
from .tools import TOOLS, _models_in
from .toolspec import InvalidToolArguments, ToolNotFound

MAX_BYTES = 3000
MAX_PROBLEMS = 10
MAX_PROBLEM_TEXT = 400
MAX_FIELD_TEXT = 60
MAX_GOT_TEXT = 40
MAX_ALLOWED = 8
CLOSE_NAME = 0.5
# Where a refusal is about the call as a whole, or names no field.
WHOLE_CALL = "arguments"
UNKNOWN = "unknown field"
# A union's branch in a validator's location: "scope.str" and "scope.list[str].0" are about scope.
_TYPE_TAG = re.compile(r"^(?:str|int|float|bool|dict|list|literal|constrained|function|tuple|json)\b|\[.*\]$")
_WORD = re.compile(r"[a-z_]+")
_ECHOED = re.compile(rf"'[^']{{{MAX_GOT_TEXT + 1},}}'|\S{{{MAX_GOT_TEXT + 1},}}")


class Refusal(DataError):
    """A DataError whose status is the original error's: an unknown area stays a 404 on REST."""

    def __init__(self, code: str, status: int, **fields: Any) -> None:
        super().__init__(code, **fields)
        self._status = status

    @property
    def status(self) -> int:
        return self._status


def model_of(tool: str) -> type[BaseModel]:
    """The tool's input model; rate_answer is not in the registry, the MCP server alone serves it."""
    spec = TOOLS.get(tool)
    return spec.input_model if spec is not None else RateAnswerInput


def refusal(tool: str, error: Exception) -> Refusal | None:
    """The teaching answer for a failed call the caller can fix. None for what teaches already (a DataError) and for
    what is not the caller's doing (a timeout, a bug), which stay as errors.classify words them."""
    if isinstance(error, ToolNotFound):
        return unknown_tool(tool)
    status, code = errors.status_and_code(error)
    if isinstance(error, DataError) or not 400 <= status < 500:
        return None
    if isinstance(error, InvalidToolArguments) and error.validation is not None:
        return refused_arguments(tool, error.validation)
    model = model_of(tool)
    text = str(error)
    # A not-found's text is often the bare id, so the code says what is missing and which field that is.
    missing = code.removesuffix("-not-found") if code.endswith("-not-found") else ""
    wording = f"{missing} not found: {text}" if missing and " " not in text else text
    problem = {"field": _named_field(f"{missing} {text}", model), "problem": _quoted(wording)}
    return _refusal(code, status, tool, model, [problem], getattr(error, "candidates", None))


def refused_arguments(tool: str, validation: ValidationError, unknown: Mapping[str, Any] | None = None,
                      model: type[BaseModel] | None = None) -> Refusal:
    """A schema refusal. `unknown` holds keys the validator never saw (the MCP SDK drops them before it validates)."""
    model = model or model_of(tool)
    problems = [_unknown_problem(key, model) for key in unknown or ()] + _problems(validation, model)
    # A wrong name's own didYouMean already says the right one is needed.
    pointed_at = {problem.get("didYouMean") for problem in problems}
    problems = [item for item in problems if not (item["problem"] == "required"
                                                  and item["field"].rsplit(".", 1)[-1] in pointed_at)]
    return _refusal("invalid-arguments", 400, tool, model, sorted(problems, key=lambda item: item["problem"] != UNKNOWN))


def unknown_tool(tool: str) -> Refusal:
    near = difflib.get_close_matches(tool, sorted(tool_guide.EXAMPLES), n=1, cutoff=CLOSE_NAME)
    return Refusal("tool-not-found", 404, tool=_short(tool, MAX_FIELD_TEXT), problem="no such tool; tools/list names "
                   "every tool", didYouMean=near[0] if near else None)


@lru_cache(maxsize=64)
def field_lines(tool: str, model: type[BaseModel]) -> dict[str, dict]:
    """Every top-level field in compact form, from the same schema tools/list shows."""
    schema = model.model_json_schema()
    required = set(schema.get("required") or ())
    return {name: _line(tool, name, prop, name in required) for name, prop in (schema.get("properties") or {}).items()}


def _line(tool: str, name: str, prop: Mapping[str, Any], required: bool) -> dict:
    line: dict[str, Any] = {"type": _type(prop)}
    if required:
        line["required"] = True
    line["use"] = tool_guide.usage_of(prop.get("description"))
    if allowed := _allowed(prop):
        line["allowed"] = allowed
    if where := tool_guide.find_with(tool, name):
        line["findWith"] = where
    return line


def _branches(prop: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return [branch for branch in prop.get("anyOf", [prop]) if branch.get("type") != "null"]


def _type(prop: Mapping[str, Any]) -> str:
    def one(branch: Mapping[str, Any]) -> str:
        if "$ref" in branch:
            return "object"
        if branch.get("type") == "array":
            return f"array of {_type(branch['items'])}" if branch.get("items") else "array"
        return branch.get("type", "any")
    return " or ".join(dict.fromkeys(one(branch) for branch in _branches(prop)))


def _allowed(prop: Mapping[str, Any]) -> list | None:
    for branch in _branches(prop):
        values = branch.get("enum") or (branch.get("items") or {}).get("enum")
        if values and len(values) <= MAX_ALLOWED:
            return values
    return None


def _refusal(code: str, status: int, tool: str, model: type[BaseModel], problems: Sequence[dict],
             candidates: Any = None) -> Refusal:
    fields = dict(field_lines(tool, model))
    example = tool_guide.EXAMPLES.get(tool)
    body: dict[str, Any] = {"tool": tool, "problems": list(problems[:MAX_PROBLEMS]), "fields": fields,
                            "example": example, "more": None, "candidates": candidates}
    return Refusal(code, status, **_capped(body, len(problems)))


def _capped(body: dict[str, Any], problem_count: int) -> dict[str, Any]:
    """The body within MAX_BYTES, keeping the problems and the required and refused fields: optional fields go first,
    from the last, then the example. `more` says what went and where the rest is."""
    fields, tool = body["fields"], body["tool"]
    named = {problem["field"].split(".", 1)[0] for problem in body["problems"]}
    spare = [name for name in reversed(list(fields)) if not fields[name].get("required") and name not in named]
    hidden_problems = problem_count - len(body["problems"])
    left_out = 0

    def more() -> str | None:
        parts = [f"{hidden_problems} more problems" if hidden_problems else "",
                 f"{left_out} optional fields" if left_out else ""]
        said = " and ".join(part for part in parts if part)
        return f"{said} left out: tools/list (or GET /api/v2/tools) has the full inputSchema of {tool}" if said else None

    body["more"] = more()
    while _size(body) > MAX_BYTES and spare:
        del fields[spare.pop(0)]
        left_out += 1
        body["more"] = more()
    if _size(body) > MAX_BYTES:
        body["example"] = None
    return body


def _size(body: Mapping[str, Any]) -> int:
    return len(json.dumps(body, separators=SEPARATORS, ensure_ascii=False, default=str).encode())


def _problems(validation: ValidationError, model: type[BaseModel]) -> list[dict]:
    """One problem per field: a value that fails every branch of a union has one line, not one per branch."""
    merged: dict[str, dict] = {}
    for item in validation.errors():
        path = [step for step in item["loc"] if not (isinstance(step, str) and _TYPE_TAG.search(step))]
        field = _short(".".join(str(step) for step in path), MAX_FIELD_TEXT) or WHOLE_CALL
        if item["type"] == "extra_forbidden":
            merged[field] = {**_unknown_problem(str(path[-1]), _model_at(model, path[:-1])), "field": field}
        elif item["type"] == "missing":
            merged[field] = {"field": field, "problem": "required"}
        elif field in merged:
            merged[field]["problem"] = _short(f"{merged[field]['problem']} or {_wording(item)}", MAX_PROBLEM_TEXT)
        else:
            merged[field] = {"field": field, "problem": _wording(item), **_got(item.get("input"))}
    return list(merged.values())


def _wording(item: Mapping[str, Any]) -> str:
    text = str(item["msg"]).removeprefix("Value error, ").removeprefix("Input ")
    return _quoted(text)


def _got(value: Any) -> dict:
    if isinstance(value, bool) or isinstance(value, (int, float)):
        return {"got": value}
    if isinstance(value, str) and len(value) <= MAX_GOT_TEXT:
        return {"got": value}
    return {}


def _unknown_problem(key: str, model: type[BaseModel] | None) -> dict:
    problem = {"field": _short(key, MAX_FIELD_TEXT), "problem": UNKNOWN}
    near = _nearest(key, list(model.model_fields) if model is not None else [])
    return {**problem, "didYouMean": near} if near else problem


def _nearest(name: str, candidates: list[str]) -> str | None:
    """A longer or shorter spelling of the name first (query for q, lat for latitude), else the closest."""
    for candidate in candidates:
        if len(name) < 40 and (candidate.startswith(name) or name.startswith(candidate)):
            return candidate
    close = difflib.get_close_matches(name[:60], candidates, n=1, cutoff=CLOSE_NAME)
    return close[0] if close else None


def _model_at(model: type[BaseModel], path: Sequence[Any]) -> type[BaseModel] | None:
    """The nested model a validator's path ends in; list indexes and dict keys stay in the model they are under."""
    current = model
    for step in path:
        if isinstance(step, str) and step in current.model_fields:
            nested = _models_in(current.model_fields[step].annotation)
            if not nested:
                return None
            current = nested[0]
    return current


def _named_field(text: str, model: type[BaseModel]) -> str:
    """The top-level field a handler's refusal is about, from the words in it: its own name, or a singular of it
    ('unknown borough' is boroughs, 'each priority' is priorities, 'unknown area' is area_id)."""
    words = _WORD.findall(text.lower())
    for word in words:
        for name in model.model_fields:
            if word == name or name.startswith(f"{word}_") or name.endswith(f"_{word}s") \
                    or name in (f"{word}s", f"{word[:-1]}ies"):
                return name
    return WHOLE_CALL


def _short(text: str, limit: int) -> str:
    return text if len(text) <= limit else f"{text[:limit - 1]}…"


def _quoted(text: str) -> str:
    """A problem's words: a handler's message may quote what the caller sent, so a long quote or run of it is cut."""
    return _short(_ECHOED.sub(lambda run: _short(run[0], MAX_GOT_TEXT), text), MAX_PROBLEM_TEXT)
