"""Start-up warm-up (CLOSE_KNIT_WARM_UP=1, the mcp service): a few typical find_areas calls in a background thread
right after the process starts, so the first person after a deploy does not pay for the caches a process fills once
(the release's stored artifacts read into memory, the area hierarchy, the commute network, the same-type price
levels). The calls run offline (live_tfl.offline: TfL is asked nothing) and with public flag defaults, as /mcp
answers; call_tool records no usage, so nothing reaches the analytics. A failure is logged and the next one runs."""
from __future__ import annotations

import logging
import os
import threading
import time
from typing import Any, Callable

from . import feature_flags, live_tfl
from .tools import call_tool

logger = logging.getLogger(__name__)

LIVERPOOL_STREET = {"label": "Liverpool Street", "latitude": 51.5176, "longitude": -0.0864}
CANARY_WHARF = {"label": "Canary Wharf", "latitude": 51.5051, "longitude": -0.021}
CRIME = {"factor": "crime", "importance": 3}
# The searches people start with: a family house near a London terminus, a London rental near a job, and a family
# house anywhere in England near a top primary school and a park.
PROFILES: tuple[dict, ...] = (
    {"max_budget": 750_000, "bedrooms": 3, "property_type": "house", "regions": ["london"], "priorities": [CRIME],
     "places": [{**LIVERPOOL_STREET, "mode": "transit", "max_minutes": 40, "must": True}]},
    {"market": "rent", "max_budget": 2_300, "bedrooms": 1, "regions": ["london"], "priorities": [CRIME],
     "places": [{**CANARY_WHARF, "mode": "transit", "max_minutes": 40}]},
    {"max_budget": 1_000_000, "bedrooms": 3, "property_type": "house", "priorities": [CRIME],
     "places": [{"label": "Top primary", "top_school": 100, "school_phase": "primary", "mode": "walk",
                 "max_minutes": 15},
                {"label": "Park", "category": "park", "mode": "walk", "max_minutes": 10}]},
)


def enabled() -> bool:
    return os.environ.get("CLOSE_KNIT_WARM_UP", "").strip() == "1"


def run(context_factory: Callable[[], Any]) -> None:
    """Each profile in turn, offline; the time each took is logged (warm-up code=done)."""
    started = time.monotonic()
    for index, arguments in enumerate(PROFILES):
        began = time.monotonic()
        try:
            with live_tfl.offline(), feature_flags.public_call():
                call_tool("find_areas", context_factory(), arguments)
        except Exception as error:  # noqa: BLE001 - a warm-up never stops the process or the next profile
            logger.warning("warm-up code=failed profile=%d error=%s", index, type(error).__name__)
            continue
        logger.info("warm-up code=ok profile=%d ms=%d", index, round((time.monotonic() - began) * 1000))
    logger.info("warm-up code=done ms=%d", round((time.monotonic() - started) * 1000))


def start(context_factory: Callable[[], Any]) -> bool:
    """run() in a daemon thread when CLOSE_KNIT_WARM_UP=1, so start-up and the health check never wait for it."""
    if not enabled():
        return False
    threading.Thread(target=run, args=(context_factory,), name="warm-up", daemon=True).start()
    return True
