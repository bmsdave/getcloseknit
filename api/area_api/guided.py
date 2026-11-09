"""The guided search for agents: the site's questions (guided_questions.json, written from web's
lib/guided-questions.ts), describe_data(kind: "questions") to read them and find_areas(answers: ...) to run them, so an
answer means the same search on the site and in a conversation. The arguments stay here: an agent that assembles
ranges by hand from a list gets them subtly wrong.
"""
from __future__ import annotations

import difflib
import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Mapping

from .data_envelope import DataError

USE = ('Ask one or two at a time, in order, in your own words, and only what they have not said; every question can be '
       'skipped; a question with `when` follows that answer, and `coverage: london` only if they look in London. Then call '
       'find_areas(answers: {question id: [answer ids]}) with max_budget, bedrooms and places for budget and trips.')
# Fewer criteria than this and the shortlist says more about the defaults than about the person.
THIN_SEARCH = 3
OFFER = ('Few criteria were given, so this list is broad. Offer the guided questions (describe_data(kind: "questions")) '
         'to narrow it: green space, parks, quiet, schools, safety, and street trees in London.')


@lru_cache(maxsize=1)
def questions() -> tuple[dict, ...]:
    with (Path(__file__).parent / "guided_questions.json").open(encoding="utf-8") as handle:
        return tuple(json.load(handle))


def listing() -> dict:
    """The questions as an agent asks them: no `find`, which find_areas(answers) applies."""
    rows = []
    for question in questions():
        row = {key: value for key, value in question.items() if key != "answers"}
        if question.get("answers"):
            row["answers"] = [{key: value for key, value in answer.items() if key != "find"}
                              for answer in question["answers"]]
        rows.append(row)
    return {"kind": "questions", "use": USE, "questions": rows}


def _answer(question_id: str, answer_id: str) -> Mapping[str, Any]:
    question = next((item for item in questions() if item["id"] == question_id), None)
    if question is None:
        near = difflib.get_close_matches(question_id, [item["id"] for item in questions()], n=3)
        raise DataError("not-found", id=question_id, didYouMean=near, hint='describe_data(kind: "questions") lists them')
    answers = {answer["id"]: answer for answer in question.get("answers") or []}
    if answer_id not in answers:
        raise DataError("not-found", id=f"{question_id}: {answer_id}", didYouMean=list(answers),
                        hint='describe_data(kind: "questions") lists them')
    return answers[answer_id]


def apply(args: Any) -> Any:
    """find_areas' arguments with its answers turned into criteria, after whatever the caller set itself."""
    if not args.answers:
        return args
    data = args.model_dump(exclude={"answers"}, exclude_unset=True)
    for question_id, answer_ids in args.answers.items():
        for answer_id in answer_ids:
            for key, value in _answer(question_id, answer_id).get("find", {}).items():
                if isinstance(value, list):
                    data[key] = [*(data.get(key) or []), *value]
                else:
                    data.setdefault(key, value)
    return type(args).model_validate(data)


def usage_mark(name: str, arguments: Mapping[str, Any]) -> dict[str, str]:
    """For the tool_call event, so reach is countable: that the questions were read or answered, never what was said."""
    if name == "describe_data" and arguments.get("kind") == "questions":
        return {"guided": "questions"}
    return {"guided": "answers"} if name == "find_areas" and arguments.get("answers") else {}


def offer(args: Any) -> list[str]:
    """The caveat that offers the questions: on a thin search, and never on one that came from them."""
    if args.answers is not None:
        return []
    criteria = sum(len(items) for items in (args.priorities, args.ranges, args.places, args.custom))
    return [OFFER] if criteria < THIN_SEARCH else []
