"""get: everything about 1-10 things by typed id (docs/architecture/mcp-data-api.md §5).

No select or sections: each item's summary and an index of its sections. `select` takes plain dotted paths
(data_select), `sections` whole sections ("all": every section's headline; detail "full": series, by year, longer
lists). `layers` is the 54 headline map layers; Census joins only with a theme or a query. Two or more ids of one
kind add a compare view: one row per path with the value per id, the scope and who leads. Every number comes from
the web route's own call (data_sections), so the site and the chat show the same figure.
"""
from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from typing import Any, Literal

from pydantic import Field

from . import answer_cache, data_catalogue, data_guides, data_ids, data_nav, data_sections, data_select, errors, evidence, matching, \
    share_links, tool_links, verify_links
from .data_envelope import DataError, compact, fit, sources, wrap
from .data_ids import Named
from .toolspec import StrictInput, ToolContext

SCHEMA_VERSION = "tool-get.v2"
MAX_IDS, MAX_SELECT, MAX_SECTIONS = 10, 40, 12
BUDGET_SUMMARY, BUDGET_ALL, BUDGET_FULL, BUDGET_MANY = 8192, 24576, 61440, 30720
CRIME_TYPE_PREFIX = "crime-"  # crime-<category> (migration 148): read with theme 'crime', a query or a select path
COMPARE_ROWS = 20
# Work limits (§10): a call reads at most MAX_SECTION_READS sections over all its ids (one area's sections "all" is
# 32), and stops reading sections once DEADLINE_S has passed (the cold limit is 15 s); what is left is named.
MAX_SECTION_READS = 40
DEADLINE_S = 10.0
_clock = time.monotonic
LETTERS = "ABCDEFGHIJ"
NEAR_SHARE = 0.05  # values within 5% read as level (≈)
# The section whose headline is an item's summary; pc reads its LSOA's.
SUMMARY = {"lsoa": "standouts", "msoa": "standouts", "lad": "standouts", "pc": "standouts", "sector": "sector",
           "uprn": "property", "school": "card", "place": "place", "rgn": "inside"}


class GetInput(StrictInput):
    ids: list[str] = Field(min_length=1, description="[id] 1-10 typed ids: uk:lsoa:…, uk:msoa:…, uk:lad:…, uk:rgn:…, "
                                                     "sector:…, pc:…, uprn:…, school:…, place:…, or guide:… in a call "
                                                     "of their own")
    select: list[str] | None = Field(default=None, description="[select fields] plain dotted paths, e.g. safety.rate, layers.air-no2")
    sections: Literal["all"] | list[str] | None = Field(default=None, description='[select fields] "all" or section names')
    detail: Literal["compact", "full"] = Field(default="compact", description="[option] full adds series by year.")
    theme: str | None = Field(default=None, max_length=60, description="[filter: exact] narrow layers to one theme (census too)")
    query: str | None = Field(default=None, max_length=80, description=(
        "[search: contains] narrow layers to metrics with any of the words, any case"))
    period: str | None = Field(default=None, pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$", description=(
        "[input value] YYYY-MM for the profile section: each figure's latest on or before it. Default: this month."))


@dataclass
class Answer:
    """What the items add to the envelope: defs once, withheld flags, caveats and source rows."""
    catalogue: dict
    defs: dict[str, dict] = field(default_factory=dict)
    withheld: set[str] = field(default_factory=set)
    caveats: list[str] = field(default_factory=list)
    releases: list[str] = field(default_factory=list)
    sources: list[dict] = field(default_factory=list)
    scopes: dict[str, str] = field(default_factory=dict)  # public id -> the region its ratings are within
    deadline: float = float("inf")
    late: dict[str, list[str]] = field(default_factory=dict)  # public id -> sections not read before the deadline

    def past_deadline(self) -> bool:
        return _clock() > self.deadline


def get(context: ToolContext, args: GetInput, related: Callable[[dict], list] | None = None) -> dict:
    guides = [text for text in args.ids if data_guides.is_guide(text)]
    if guides and len(guides) < len(args.ids):
        raise DataError("bad-id", id=guides[0], hint="read a guide in its own get call: it has no sections to compare")
    if guides:
        return data_guides.read(guides, narrowed=bool(args.select or args.sections))
    refs, failed = _refs(args.ids)
    reader, cancel = context.reader, context.cancel
    catalogue = reader.list_metrics(cancel=cancel)
    answer = Answer(catalogue, deadline=_clock() + DEADLINE_S)
    answer.caveats.extend(ref.read_as for ref in refs if ref.read_as)
    named, missing = data_ids.resolve_each(refs, reader, cancel)
    failed = _in_order(args.ids, failed + missing)
    if not named:  # nothing to answer: the first id's error, as a one-id call
        raise failed[0]
    if args.period:
        named = [replace(item, extra={**(item.extra or {}), "period": args.period}) for item in named]
    wanted, capped = _capped(_wanted(args, named), args)
    ids = [item.ref.public_id for item in named]
    items = [_item(context, item, args, wanted, ids, answer) for item in named]
    value: dict[str, Any] = {"items": items}
    if compare := _compare(items, named, args, answer):
        value["compare"] = compare
    defs = {key: answer.defs[key] for key in sorted(_used_keys(value)) if key in answer.defs}
    body = wrap(value, schema_version=SCHEMA_VERSION, defs=defs, withheld=answer.withheld,
                sources_=_sources(answer), caveats=answer.caveats)
    if failed:  # the found ids are answered; each other id says why it is not
        body["errors"] = [error.payload() for error in failed]
        body["caveats"].append(f"Answered {len(named)} of {len(named) + len(failed)} ids; not answered: "
                               + ", ".join(f"{error.fields['id']} ({error.code})" for error in failed)
                               + ": see errors.")
    if capped or answer.late:
        body["truncated"] = True
    if capped:
        body["caveats"].append(f"at most {MAX_SECTION_READS} sections per call ({len(ids)} ids): left out "
                               f"{', '.join(capped)}; get(ids, sections: [{', '.join(repr(n) for n in capped[:3])}]) "
                               "or fewer ids")
    if answer.late:
        late = "; ".join(f"{public_id}: {', '.join(names)}" for public_id, names in answer.late.items())
        body["caveats"].append(f"not read within {DEADLINE_S:.0f} s: {late}; get them in a second call")
    if related is not None:
        body["related"] = list(related(body))[:3]
    return fit(body, _budget(args, len(items)), _cuts(args))


def _capped(wanted: dict[str, dict[str, list[str]]], args: GetInput) -> tuple[dict, list[str]]:
    """At most MAX_SECTION_READS section reads in all: sections named by select come first, then the listed
    sections, then sections "all" in card order; a section is read for every id that wants it or for none.
    Returns the wanted sections that fit and the names of those left out."""
    if sum(len(wants) for wants in wanted.values()) <= MAX_SECTION_READS:
        return wanted, []
    order = [data_select.split(path)[0] for path in args.select or []]
    order += [name.lower() for name in args.sections] if isinstance(args.sections, list) else []
    order += list(data_sections.REGISTRY)
    kept, left, reads = set(), [], 0
    for name in dict.fromkeys(order):
        count = sum(1 for wants in wanted.values() if name in wants)
        if not count:
            continue
        if reads + count <= MAX_SECTION_READS:
            kept.add(name)
            reads += count
        else:
            left.append(name)
    return {public_id: {name: rests for name, rests in wants.items() if name in kept}
            for public_id, wants in wanted.items()}, left


def _refs(texts: list[str]) -> tuple[list[data_ids.Ref], list[DataError]]:
    """The ids that parse (once each) and a bad-id error for each that does not."""
    if len(texts) > MAX_IDS:
        raise DataError("too-many-ids", max=MAX_IDS)
    refs: dict[str, data_ids.Ref] = {}
    failed = []
    for text in texts:
        try:
            ref = data_ids.parse(text)
        except DataError as error:
            failed.append(error)
            continue
        refs.setdefault(ref.public_id, ref)
    return list(refs.values()), failed


def _in_order(texts: list[str], failed: list[DataError]) -> list[DataError]:
    """The failed ids' errors in the order the ids were asked, each id once."""
    position = {str(text): index for index, text in reversed(list(enumerate(texts)))}
    unique = {str(error.fields.get("id")): error for error in failed}
    return sorted(unique.values(), key=lambda error: position.get(str(error.fields.get("id")), len(texts)))


def _wanted(args: GetInput, named: list[Named]) -> dict[str, dict[str, list[str]]]:
    """Per public id: section name -> the select rests ("" = the section's headline). Checked before any data is
    read: an unknown section is unknown-field, one the kind lacks unsupported."""
    if args.select is not None and len(args.select) > MAX_SELECT:
        raise DataError("unknown-field", field="select", didYouMean=[], valid=f"at most {MAX_SELECT} paths")
    if isinstance(args.sections, list) and len(args.sections) > MAX_SECTIONS:
        raise DataError("unknown-field", field="sections", didYouMean=[], valid=f"at most {MAX_SECTIONS} sections")
    out: dict[str, dict[str, list[str]]] = {}
    for item in named:
        kind, public_id = item.ref.kind, item.ref.public_id
        own = [section.name for section in data_sections.for_kind(kind)]
        wants: dict[str, list[str]] = {}
        if args.sections == "all":
            wants.update({name: [""] for name in own if not data_sections.REGISTRY[name].descriptive})
        for name in args.sections if isinstance(args.sections, list) else []:
            _check_section(name.lower(), own, item)
            wants.setdefault(name.lower(), []).append("")
        for path in args.select or []:
            section, rest = data_select.split(path)
            _check_section(section, own, item, rest)
            wants.setdefault(section, []).append(rest)
        out[public_id] = wants
    return out


def _check_section(name: str, own: list[str], item: Named, rest: str = "") -> None:
    if name in own:
        return
    if name in data_sections.REGISTRY:
        raise DataError("unsupported", id=item.ref.public_id, section=name, kinds=list(data_sections.REGISTRY[name].kinds))
    raise data_select.unknown_field(name, own, listed_by=f"describe_data(kind: '{item.ref.kind}') lists every section",
                                    rest=rest)


def _url(item: Named) -> str | None:
    kind, key = item.ref.kind, item.ref.key
    site = share_links.site_url()
    if kind in data_ids.AREA_KINDS:
        return share_links.area_url(key)
    return {"pc": lambda: tool_links.postcode_url(key), "uprn": lambda: f"{site}/property/{key}",
            "school": lambda: f"{site}/school/{key}", "sector": lambda: f"{site}/sector/{key}",
            "rgn": lambda: f"{site}/area/london" if key.endswith("E12000007") else None}.get(kind, lambda: None)()


def _payload(context: ToolContext, name: str, item: Named, answer: Answer) -> dict | None:
    """One section's payload, or None (with a caveat) when the route answers an error for this id."""
    try:
        if item.ref.kind == "pc" and name == "standouts":
            payload = data_sections.REGISTRY[name].calls["lsoa"](context.reader, item, context.cancel)
        else:
            payload = data_sections.run(name, context.reader, item, context.cancel)
    except evidence.EvidenceError as error:
        status, code = errors.status_and_code(error)
        if status >= 500:
            answer_cache.spoil()
        answer.caveats.append(f"{item.ref.public_id} {name}: {code}")
        return None
    answer.withheld.update(payload.get("withheld") or [])
    if isinstance(payload.get("rankScope"), dict) and payload["rankScope"].get("name"):
        answer.scopes.setdefault(item.ref.public_id, payload["rankScope"]["name"])
    _collect_sources(payload, answer)
    return payload


def _collect_sources(payload: Mapping[str, Any], answer: Answer) -> None:
    rows = payload.get("sources") if isinstance(payload.get("sources"), list) else [payload.get("source")]
    for row in rows:
        if isinstance(row, dict):
            answer.sources.append(compact({"name": row.get("name") or row.get("publisher") or row.get("attribution"),
                                           "url": row.get("url"), "release": row.get("release") or row.get("releaseId")}))


def _defs_from(payload: Mapping[str, Any], answer: Answer) -> None:
    """defs for the tile facts of a payload: a catalogue metric's def, else the tile's own label and period."""
    metrics = {metric["id"]: metric for metric in answer.catalogue["metrics"]}
    for key in data_select.HOISTED:
        for tile in payload.get(key) or [] if data_select.is_tiles(payload.get(key)) else []:
            if tile["id"] in answer.defs:
                continue
            metric = metrics.get(tile["id"])
            if metric is not None:
                answer.releases.append((metric.get("provenance") or {}).get("release"))
                # measures / not stay in describe_data and query: on a whole layers section they would double it.
                answer.defs[tile["id"]] = {key: value for key, value in data_catalogue.metric_def(metric).items()
                                           if key not in ("id", "measures", "not")}
            else:
                answer.defs[tile["id"]] = compact({"label": tile.get("label"), "detail": tile.get("detail"),
                                                   "period": tile.get("period")})
            if tile.get("method"):  # a region's or council's own figure says how it is made (data_query.group_row)
                answer.defs[tile["id"]]["method"] = tile["method"]


def _layers_kept(facts: dict, args: GetInput, answer: Answer, full: bool) -> dict:
    """The layers facts: the headline map layers, Census and the per-category crime rates (crime-<category>; the
    safety section has the mix) only with theme or query; presets and chips with full."""
    metrics = {metric["id"]: metric for metric in answer.catalogue["metrics"]}

    def keep(key: str) -> bool:
        metric = metrics.get(key)
        if metric is None:
            return full
        if args.theme:
            return data_catalogue.theme_of(metric) == args.theme.lower()
        if args.query:
            return bool(data_catalogue._matches(args.query, key, metric["label"], metric.get("shortLabel"),
                                                metric.get("description")))
        return not matching.is_descriptive_layer(key) and not key.startswith(CRIME_TYPE_PREFIX)
    return {key: value for key, value in facts.items() if keep(key)}


def _section_value(context: ToolContext, name: str, rests: list[str], item: Named, args: GetInput,
                   answer: Answer) -> dict | None:
    payload = _payload(context, name, item, answer)
    if payload is None:
        return None
    keep_null = data_sections.withheld_keys(payload)
    section = data_sections.REGISTRY[name]
    full = args.detail == "full"
    facts: dict[str, Any] = {}
    if "" in rests:
        if name == "layers":  # the area route says nothing here; a region's or council's figures say how they are made
            answer.caveats.extend(caveat for caveat in payload.get("caveats") or [] if isinstance(caveat, str))
            facts.update(_layers_kept(data_select.flatten(payload, full=full, keep_null=keep_null, depth=3 if full else 0),
                                      args, answer, full))
        elif full:
            facts.update(data_select.flatten(data_select.unwrap(payload), full=True, keep_null=keep_null))
            answer.caveats.extend(caveat for caveat in payload.get("caveats") or [] if isinstance(caveat, str))
        else:
            facts.update(data_select.headline(payload, section.headline, keep_null=keep_null))
    for rest in (rest for rest in rests if rest):
        facts.update(data_select.pick(name, payload, rest, keep_null=keep_null))
    _defs_from(payload, answer)
    return facts


def _summary(context: ToolContext, item: Named, args: GetInput, answer: Answer) -> dict:
    name = SUMMARY.get(item.ref.kind)
    if name is None:
        return {}
    payload = _payload(context, name, item, answer)
    if payload is None:
        return {}
    keep_null = data_sections.withheld_keys(payload)
    facts = data_select.headline(payload, data_sections.REGISTRY[name].headline, keep_null=keep_null)
    _defs_from(payload, answer)
    summary: dict[str, Any] = {"facts": {key: value for key, value in facts.items() if key != "tags"}}
    tags = payload.get("tags") or []
    for kind, label in (("pro", "pros"), ("con", "cons")):
        if texts := [tag["text"] for tag in tags if tag.get("kind") == kind and tag.get("text")]:
            summary[label] = texts
    if item.ref.kind == "pc":
        homes = _payload(context, "homes", item, answer)
        if homes is not None:
            summary["facts"]["homes"] = len(homes.get("homes") or [])
    return summary


def _late(answer: Answer, public_id: str, name: str) -> None:
    """The caveat sends the caller back for this section, so a second call has to read it, not repeat this answer."""
    answer.late.setdefault(public_id, []).append(name)
    answer_cache.spoil()


def _item(context: ToolContext, item: Named, args: GetInput, wanted: dict, ids: list[str], answer: Answer) -> dict:
    public_id = item.ref.public_id
    out: dict[str, Any] = {"id": public_id, "name": item.name, "kind": item.ref.kind, "url": _url(item)}
    # The publisher's own pages for this place (ONS, police.uk, EA flood map, Land Registry, Ofsted, DfE).
    out["verifyUrls"] = verify_links.links(context.reader, item, context.cancel) or None
    if "crime" in (out["verifyUrls"] or {}) and verify_links.CRIME_CAVEAT not in answer.caveats:
        answer.caveats.append(verify_links.CRIME_CAVEAT)
    wants = wanted[public_id]
    if not wants:
        if answer.past_deadline():
            _late(answer, public_id, "summary")
        else:
            out["summary"] = _summary(context, item, args, answer)
        out["index"] = {section.name: list(section.headline) for section in data_sections.for_kind(item.ref.kind)}
    for name, rests in wants.items():
        if answer.past_deadline():
            _late(answer, public_id, name)
            continue
        value = _section_value(context, name, rests, item, args, answer)
        out[name] = value if value is not None else {"unavailable": True}
    children = None
    if item.ref.kind in data_nav.CHILD and item.ref.kind != "msoa":
        children = _payload(context, "inside", item, answer)
    out["nav"] = data_nav.nav(context.reader, item, ids, children, context.cancel)
    # Not compact(): a section's facts already leave nulls out, except a flag-withheld key's (kept, null).
    return {key: value for key, value in out.items() if value is not None}


def _row_values(item: dict) -> dict[str, Any]:
    """An item's comparable facts by full path: section.key -> fact (summary facts read as standouts.<key>)."""
    rows: dict[str, Any] = {}
    for key, value in (item.get("summary") or {}).get("facts", {}).items():
        rows[f"{SUMMARY.get(item['kind'], 'summary')}.{key}"] = value
    for name, facts in item.items():
        if name in data_sections.REGISTRY and isinstance(facts, dict):
            rows.update({f"{name}.{key}": value for key, value in facts.items()})
    return rows


def _number(fact: Any) -> tuple[Any, int | None]:
    if isinstance(fact, list) and fact and not isinstance(fact[0], dict):
        return fact[0], fact[1] if len(fact) > 1 and isinstance(fact[1], int) else None
    return (fact, None) if not isinstance(fact, (list, dict)) else (None, None)


def _leader(path: str, values: list[Any], ratings: list[int | None], answer: Answer) -> str:
    key = path.split(".", 1)[1] if "." in path else path
    if path.startswith("people.") or matching.is_descriptive_layer(key):
        return ""  # never rank people
    if all(rating is not None for rating in ratings):
        best = max(ratings)
        if best - min(ratings) == 0:
            return "≈"
        leaders = [LETTERS[index] for index, rating in enumerate(ratings) if rating == best]
        return leaders[0] if len(leaders) == 1 else "≈"
    better = (answer.defs.get(key) or {}).get("better")
    numbers = [value for value in values if isinstance(value, (int, float)) and not isinstance(value, bool)]
    if better is None or len(numbers) != len(values):
        return ""
    high, low = max(numbers), min(numbers)
    if high == low or (high and abs(high - low) / abs(high) <= NEAR_SHARE):
        return "≈"
    target = high if better == "high" else low
    return LETTERS[numbers.index(target)]


def _compare(items: list[dict], named: list[Named], args: GetInput, answer: Answer) -> dict | None:
    """The compare view of the first kind with 2+ items: rows [path, value per id…, scope, leader], leads by section."""
    by_kind: dict[str, list[int]] = {}
    for index, item in enumerate(items):
        by_kind.setdefault(item["kind"], []).append(index)
    group = next((indexes for indexes in by_kind.values() if len(indexes) > 1), None)
    if group is None:
        return None
    group = group[:len(LETTERS)]
    facts = [_row_values(items[index]) for index in group]
    paths = [path for path in facts[0] if all(path in row for row in facts[1:])]
    rows, leads = [], {}
    for path in paths:
        pairs = [_number(row[path]) for row in facts]
        if any(value is None for value, _ in pairs):
            continue
        values, ratings = [value for value, _ in pairs], [rating for _, rating in pairs]
        scope_name = answer.scopes.get(items[group[0]]["id"]) if any(r is not None for r in ratings) else None
        leader = _leader(path, values, ratings, answer)
        rows.append([path, *values, f"rated in {scope_name}" if scope_name else "", leader])
        if leader and leader != "≈":
            leads.setdefault(path.split(".", 1)[0], []).append(leader)
    by_letter: dict[str, list[str]] = {}
    for section, letters in leads.items():
        top = max(set(letters), key=letters.count)
        if letters.count(top) > len(letters) / 2:
            by_letter.setdefault(top, []).append(section)
    return {"ids": {LETTERS[position]: items[index]["id"] for position, index in enumerate(group)},
            "rows": rows, "leads": by_letter}


def _used_keys(value: Any) -> set[str]:
    """Every dict key in the answer (defs keep only the keys used)."""
    keys: set[str] = set()
    if isinstance(value, dict):
        for key, item in value.items():
            keys.add(key.rsplit(".", 1)[-1])
            keys.add(key)
            keys |= _used_keys(item)
    elif isinstance(value, list):
        for item in value:
            if isinstance(item, str) and "." in item:
                keys.add(item.split(".", 1)[1])
            keys |= _used_keys(item)
    return keys


def _sources(answer: Answer) -> list[dict]:
    rows = [*sources(answer.releases, answer.catalogue), *answer.sources]
    seen, out = set(), []
    for row in rows:
        key = (row.get("name"), row.get("release"), row.get("url"))
        if key not in seen and row.get("name"):
            seen.add(key)
            out.append(row)
    return out


def _budget(args: GetInput, count: int) -> int:
    if count > 1:
        return BUDGET_MANY if args.detail != "full" else BUDGET_FULL
    if args.detail == "full":
        return BUDGET_FULL
    if args.sections or args.select:
        return BUDGET_ALL
    return BUDGET_SUMMARY


def _cuts(args: GetInput) -> list[tuple[str, Callable[[dict], bool]]]:
    def index_names(body: dict) -> bool:
        cut = False
        for item in body["value"]["items"]:
            if isinstance(item.get("index"), dict):
                item["index"], cut = list(item["index"]), True
        return cut

    def nav_up(body: dict) -> bool:
        cut = False
        for item in body["value"]["items"]:
            nav = item.get("nav") or {}
            if set(nav) - {"up"}:
                item["nav"], cut = {"up": nav["up"]} if nav.get("up") else {}, True
        return cut

    def compare_rows(body: dict) -> bool:
        compare = body["value"].get("compare")
        if not compare or len(compare["rows"]) <= COMPARE_ROWS:
            return False
        compare["rows"] = compare["rows"][:COMPARE_ROWS]
        return True

    def lists_to_one(body: dict) -> bool:
        cut = False
        for item in body["value"]["items"]:
            for facts in item.values():
                if isinstance(facts, dict):
                    for key, value in list(facts.items()):
                        if isinstance(value, list) and len(value) > 1 and isinstance(value[0], dict):
                            facts[key], cut = value[:1], True
                            facts.setdefault(f"{key}.total", len(value))  # a cut list says how long it is
        return cut

    def drop_last_section(body: dict) -> bool:
        for name in reversed(list(data_sections.REGISTRY)):
            dropped = [item for item in body["value"]["items"] if name in item]
            if dropped:
                for item in dropped:
                    item.pop(name)
                body["caveats"].append(f"section {name} left out for size: get(ids, sections: ['{name}'])")
                return True
        return False

    cuts = [("index lists section names only: describe_data(kind) lists their paths", index_names),
            ("nav keeps up only", nav_up),
            (f"compare keeps its first {COMPARE_ROWS} rows: select fewer paths", compare_rows),
            ("lists keep their first item: get one section for more", lists_to_one)]
    cuts += [("sections left out for size", drop_last_section)] * len(data_sections.REGISTRY)
    return cuts
