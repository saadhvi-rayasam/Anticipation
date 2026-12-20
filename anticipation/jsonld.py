"""Pull schema.org Event objects out of an HTML page.

This is why the pipeline needs no language model for most sources. Sites that
publish events for search engines embed them as JSON-LD, already structured:
name, startDate, location, and often an explicit ``isAccessibleForFree``
boolean. Measured on the configured sources: one clubfreetime page carries
~199 ``MusicEvent`` objects, and Luma and Eventbrite listing pages carry 20
each. Parsing that is exact and free; asking a model to read the rendered page
would be neither.

Event objects can be nested anywhere inside a blob (inside ``@graph``, inside
an ``itemListElement``), so every node is walked rather than only the top
level.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from typing import Any

SCRIPT_RE = re.compile(
    r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
    re.I | re.S,
)

# schema.org subtypes we accept. Matching on the "event" substring would also
# catch unrelated types such as "EventVenue", so the set is explicit.
EVENT_TYPES = frozenset(
    {
        "event",
        "musicevent",
        "festival",
        "socialevent",
        "theaterevent",
        "danceevent",
        "comedyevent",
        "screeningevent",
        "exhibitionevent",
        "foodevent",
        "sportsevent",
        "educationevent",
        "literaryevent",
        "visualartsevent",
        "childrensevent",
        "businessevent",
    }
)


def _walk(node: Any) -> Iterator[dict]:
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from _walk(value)
    elif isinstance(node, list):
        for value in node:
            yield from _walk(value)


def _is_event(node: dict) -> bool:
    raw = node.get("@type")
    types = raw if isinstance(raw, list) else [raw]
    # removeprefix, not lstrip: lstrip strips any leading character in the
    # given set, which turns "event" into "vent" and matches nothing.
    return any(
        isinstance(t, str)
        and t.strip().lower().removeprefix("schema:").removeprefix("http://schema.org/")
        in EVENT_TYPES
        for t in types
        if t
    )


def iter_event_nodes(html: str) -> Iterator[dict]:
    """Yield every JSON-LD node on the page that is an Event subtype.

    Malformed blobs are skipped rather than raised: one site shipping broken
    JSON must not take down a run that has three other working sources.
    """
    for blob in SCRIPT_RE.findall(html):
        try:
            parsed = json.loads(blob.strip())
        except json.JSONDecodeError:
            continue
        for node in _walk(parsed):
            if _is_event(node):
                yield node


def count_events(html: str) -> int:
    return sum(1 for _ in iter_event_nodes(html))
