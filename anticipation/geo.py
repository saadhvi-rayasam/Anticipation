"""Distance arithmetic.

Geography in this project is a calculation, never a judgement: an event is in
an allowed area if it is within a radius of an anchor, and a place is walkable
from a venue if it is within a threshold. Both are the same function.
"""

from __future__ import annotations

import math

EARTH_RADIUS_KM = 6371.0088


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle distance in kilometres between two WGS84 points."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def parse_coordinates(raw: str | None) -> tuple[float, float] | None:
    """Parse a ``"lat, lng"`` string, as NYC Open Data feeds provide.

    Returns None for anything unparseable or outside valid bounds, so a bad
    value is dropped rather than silently treated as (0, 0) off West Africa.
    """
    if not raw:
        return None
    parts = str(raw).replace("(", "").replace(")", "").split(",")
    if len(parts) != 2:
        return None
    try:
        lat, lng = float(parts[0].strip()), float(parts[1].strip())
    except ValueError:
        return None
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lng <= 180.0):
        return None
    if lat == 0.0 and lng == 0.0:
        return None
    return lat, lng
