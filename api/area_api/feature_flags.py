"""Server flags for features that wait on a privacy, legal or licence review (FLAGS.md).

"1" turns a flag on and "0" turns it off. Unset, a flag follows the site: on while the site is a private
preview (CLOSE_KNIT_ACCESS=private, owner decision, before release), off once it is public or
when CLOSE_KNIT_ACCESS is not set at all (tests, local runs).

Calls anyone can make without the preview login (the open /mcp endpoint) run inside `public_call()`, where
every flag reads as off while the site is a private preview, even one set to "1": a "1" in the preview is a
decision for the logged-in preview, not for strangers (owner decision, CLOSE_KNIT_AIR_QUALITY waits
on the GLA). Once the site is public, "1" is the owner's decision for everyone and applies here too."""
from __future__ import annotations

import contextvars
import hashlib
import hmac
import os
from contextlib import contextmanager
from typing import Iterator

# True for the length of one public call (see `public_call`); per request, so site requests keep the preview.
_public_call: contextvars.ContextVar[bool] = contextvars.ContextVar("close_knit_public_call", default=False)
# The flags the owner's preview turns on for this one request (see `preview_flags`); empty for everyone else.
_preview: contextvars.ContextVar[frozenset[str]] = contextvars.ContextVar("close_knit_preview", default=frozenset())
PREVIEW_HEADER = b"x-close-knit-preview"
PREVIEW_KEY_MIN_LENGTH = 32


def preview() -> bool:
    """The site is a private preview, so withheld features are on unless a flag says "0"."""
    if _public_call.get():
        return False
    return os.environ.get("CLOSE_KNIT_ACCESS", "").strip() == "private"


@contextmanager
def public_call() -> Iterator[None]:
    """Flags read as on the public site inside this block: unset is off, and while the site is a private
    preview a "1" is off too (see the module docstring).
    CLOSE_KNIT_MCP_ACCESS=site lets these calls follow the site instead (local testing only)."""
    token = _public_call.set(os.environ.get("CLOSE_KNIT_MCP_ACCESS", "").strip() != "site")
    try:
        yield
    finally:
        _public_call.reset(token)


def preview_flags(sent: str | None) -> frozenset[str]:
    """The owner's preview on a public site (FLAGS.md CLOSE_KNIT_PREVIEW_KEY): a request whose X-Close-Knit-Preview
    is CLOSE_KNIT_PREVIEW_KEY sees the flags named in CLOSE_KNIT_PREVIEW_FLAGS on, and nobody else does. A key under
    32 characters, or none, turns the preview off. Only flags read through `_on`, never the open /mcp endpoint's."""
    key = os.environ.get("CLOSE_KNIT_PREVIEW_KEY", "").strip()
    if len(key) < PREVIEW_KEY_MIN_LENGTH or not sent:
        return frozenset()
    digest = lambda value: hashlib.sha256(value.encode()).digest()  # noqa: E731 - constant time whatever the lengths
    if not hmac.compare_digest(digest(sent.strip()), digest(key)):
        return frozenset()
    names = os.environ.get("CLOSE_KNIT_PREVIEW_FLAGS", "").split(",")
    return frozenset(name.strip() for name in names if name.strip().startswith("CLOSE_KNIT_"))


@contextmanager
def previewing(flags: frozenset[str]) -> Iterator[None]:
    """These flags read as on inside this block, except inside `public_call()`."""
    token = _preview.set(flags)
    try:
        yield
    finally:
        _preview.reset(token)


def _on(name: str) -> bool:
    if _public_call.get() and os.environ.get("CLOSE_KNIT_ACCESS", "").strip() == "private":
        return False
    if not _public_call.get() and name in _preview.get():
        return True
    value = os.environ.get(name, "").strip()
    if value in ("0", "1"):
        return value == "1"
    return preview()


def mcp_data() -> bool:
    """The open /mcp endpoint answers tool calls with data; off, every data tool answers "coming soon".
    Only "1" turns it on, in the preview too: the flag is about strangers, so it never follows the site
    (FLAGS.md has the owner's decision)."""
    return os.environ.get("CLOSE_KNIT_MCP_DATA", "").strip() == "1"


def mcp_request_notes() -> bool:
    """Open /mcp tools take `intent` and `rate_previous`, answers carry a callId, and both are stored
    (call_notes.py). Only "1" turns it on, as `mcp_data`: it collects text from strangers' agents."""
    return os.environ.get("CLOSE_KNIT_MCP_REQUEST_NOTES", "").strip() == "1"


def live_tfl() -> bool:
    """A short list's commute minutes are checked live with TfL's Journey Planner (live_tfl.py): the area's public
    point and the station hub a place snaps to go to api.tfl.gov.uk, never the pin. Only "1" turns it on, in the
    preview too: it sends requests to a third party for every visitor (FLAGS.md: the owner's yes, a /privacy line,
    TfL's anonymous quota and caching terms)."""
    return os.environ.get("CLOSE_KNIT_LIVE_TFL", "").strip() == "1"


def visitor_country() -> bool:
    """A page view keeps the country of the visitor's IP address (usage.store; the address is not kept).
    Only "1" turns it on, as `mcp_request_notes`: it reads every visitor's address."""
    return os.environ.get("CLOSE_KNIT_VISITOR_COUNTRY", "").strip() == "1"


def address_match() -> bool:
    """Match a portal listing to a full address."""
    return _on("CLOSE_KNIT_ADDRESS_MATCH")


def home_value() -> bool:
    """A value range for a matched home; needs address matching."""
    return address_match() and _on("CLOSE_KNIT_HOME_VALUE")



def epc_per_home() -> bool:
    """Per-home EPC facts (floor area, ratings, certificate fields)."""
    return _on("CLOSE_KNIT_EPC_PER_HOME")


def per_home_price_per_sqm() -> bool:
    """£/m² per home and per sale; needs per-home EPC floor areas."""
    return epc_per_home() and _on("CLOSE_KNIT_PER_HOME_PRICE_PER_SQM")


def per_home_valuation() -> bool:
    """An estimated price for a home."""
    return _on("CLOSE_KNIT_PER_HOME_VALUATION")


def epc_addresses() -> bool:
    """Homes with no recorded sale, addressed from EPC."""
    return _on("CLOSE_KNIT_EPC_ADDRESSES")


def council_tax_band() -> bool:
    """Council tax band per home."""
    return _on("CLOSE_KNIT_COUNCIL_TAX_BAND")


def ownership() -> bool:
    """Company and overseas ownership on the area card (HMLR CCOD/OCOD); off until the owner loads the files."""
    return _on("CLOSE_KNIT_OWNERSHIP")


# The `air-no2` map layer is the LAEI's; hidden with the rest of it while the flag is off.
AIR_METRICS = frozenset({"air-no2"})


def air_quality() -> bool:
    """GLA LAEI air pollution: the Health "Clean air" rating and row, the Air tile and the `air-no2` layer.
    Off until the GLA confirms OGL v3 for LAEI 2022 (FLAGS.md)."""
    return _on("CLOSE_KNIT_AIR_QUALITY")


def hidden_metrics() -> frozenset[str]:
    """Published metrics the API leaves out (metrics list, metric, packs, range criteria)."""
    return frozenset() if air_quality() else AIR_METRICS


def census_ranked() -> bool:
    """Census layers as a London rating (rank, filter, weight or criterion); off, they are descriptive only."""
    return _on("CLOSE_KNIT_CENSUS_RANKED")


def school_pupil_mix_ranked() -> bool:
    """Pupil-mix school measures (free school meals, EAL, SEN support, EHC plans, the girls/boys shares) as criteria of
    a custom school ranking (school_rank.py); off, they stay descriptive on the school card."""
    return _on("CLOSE_KNIT_SCHOOL_PUPIL_MIX_RANKED")


def england() -> bool:
    """Coverage is all of England (any English LAD, ranks within the area's region); off, exactly the London
    behaviour of before. London-only sources stay London-only either way (FLAGS.md, area_api.coverage)."""
    return _on("CLOSE_KNIT_ENGLAND")


def flights_caa() -> bool:
    """Direct-flight routes from CAA Table 12.1 (last 12 published months, every destination); off, the flight
    criterion runs on Eurostat avia_par routes (EU/EEA destinations, an older period) and says so (FLAGS.md,
    area_api.flights). CAA terms forbid republishing without its approval."""
    return _on("CLOSE_KNIT_FLIGHTS_CAA")


def google_route_embed() -> bool:
    """Google Maps' own route in a frame under a place's trip row (Maps Embed API), loaded only on a click; off, the
    rows keep the plain "Exact route in Google" link. Google's time is shown, never stored or ranked by (FLAGS.md)."""
    return _on("CLOSE_KNIT_GOOGLE_ROUTE_EMBED")


def google_embed_key() -> str | None:
    """The Maps Embed API key (CLOSE_KNIT_GOOGLE_EMBED_KEY) while google_route_embed is on; None otherwise or unset."""
    if not google_route_embed():
        return None
    return os.environ.get("CLOSE_KNIT_GOOGLE_EMBED_KEY", "").strip() or None


def school_links_gsg() -> bool:
    """The Good Schools Guide name search under a school's Visit & links (their terms have no linking clause)."""
    return _on("CLOSE_KNIT_SCHOOL_LINKS_GSG")


def school_links_locrating() -> bool:
    """The Locrating school page under a school's Visit & links (their terms have no linking clause)."""
    return _on("CLOSE_KNIT_SCHOOL_LINKS_LOCRATING")


def trap_free_crawl() -> bool:
    """Crawlers may follow the link robots.txt disallows for everyone without a ban; off, the crawler trap bans the
    client for 24 hours (crawler_trap.py)."""
    return _on("CLOSE_KNIT_TRAP_FREE_CRAWL")


def crime_partial_year() -> bool:
    """Where a police force missed 1 or 2 of the 12 months, crime is estimated from the months present (rate x 12 /
    months), marked estimate with the force and its missing months; off, the area has no figure and says why
    (crime_gap, migration 151; safety.py, data_query)."""
    return _on("CLOSE_KNIT_CRIME_PARTIAL_YEAR")


def crime_last_known() -> bool:
    """A force area with no recent figure shows its last full 12-month window with that period, never as current;
    off, it has no figure and says why (crime_gap, migration 151; safety.py, data_query)."""
    return _on("CLOSE_KNIT_CRIME_LAST_KNOWN")


def reach_map() -> bool:
    """The reach map and the area matrix for pinned London places (docs/reach-map.md)."""
    return _on("CLOSE_KNIT_REACH_MAP")


def reach_weak_bands() -> bool:
    """The reach bands that under-report (late evening, Saturday); needs reach_map."""
    return reach_map() and _on("CLOSE_KNIT_REACH_WEAK_BANDS")


def reach_all_transport() -> bool:
    """The matrix with National Rail, the real Overground and Elizabeth line, BODS buses, coaches and ferries, in place
    of the TfL-only matrix; needs reach_map (docs/reach-map.md section 11)."""
    return reach_map() and _on("CLOSE_KNIT_REACH_ALL_TRANSPORT")


def reach_street_modes() -> bool:
    """Walking, cycling and driving on the reach map, and for pins with no hub; needs reach_map."""
    return reach_map() and _on("CLOSE_KNIT_REACH_STREET_MODES")


def reach_exact_pins() -> bool:
    """Minutes to the exact point of a pin, blended from its nearest area centres, in place of its area's centre;
    needs reach_map (docs/reach-map.md section 12)."""
    return reach_map() and _on("CLOSE_KNIT_REACH_EXACT_PINS")


def reach_england() -> bool:
    """The England reach matrix (reach_sparse, migration 163) for LSOAs outside London; needs reach_all_transport,
    since England's transit carries National Rail (docs/reach-map.md section 12)."""
    return reach_all_transport() and _on("CLOSE_KNIT_REACH_ENGLAND")


# Each withholding flag under the name clients read in a payload's `withheld` list, in that list's order.
_WITHHELD = (("epc", epc_per_home), ("pricePerSqm", per_home_price_per_sqm), ("valuation", per_home_valuation),
             ("epcAddresses", epc_addresses), ("councilTaxBand", council_tax_band), ("laeiAir", air_quality),
             ("censusRanked", census_ranked), ("pupilMixRanked", school_pupil_mix_ranked),
             ("crimeEstimate", crime_partial_year), ("crimeLastKnown", crime_last_known),
             ("reachMap", reach_map), ("reachWeakBands", reach_weak_bands),
             ("reachAllTransport", reach_all_transport), ("reachStreetModes", reach_street_modes),
             ("reachExactPins", reach_exact_pins), ("reachEngland", reach_england))
# What the crime figures withhold where a force did not publish (safety.py).
CRIME_FEATURES = ("crimeEstimate", "crimeLastKnown")
# What a home's payloads (property profile, postcode list, street home) withhold.
HOME_FEATURES = ("epc", "pricePerSqm", "valuation", "epcAddresses", "councilTaxBand", "laeiAir")


def withheld(names: tuple[str, ...] = HOME_FEATURES) -> list[str]:
    """Which of these features are off, for clients to render a fallback (default: a home's features)."""
    unknown = set(names) - {name for name, _ in _WITHHELD}
    if unknown:
        raise ValueError(f"unknown withheld features: {sorted(unknown)}")
    return [name for name, on in _WITHHELD if name in names and not on()]
