"""Kleine geo-hulpjes: afstanden en punten op een route."""

from __future__ import annotations

import math
from collections.abc import Sequence

AARDSTRAAL_KM = 6371.0088

Punt = tuple[float, float]  # (lat, lon)


def afstand_km(a: Punt, b: Punt) -> float:
    """Afstand over de aarde (haversine) in kilometers."""
    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    d = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * AARDSTRAAL_KM * math.asin(min(1.0, math.sqrt(d)))


def dichtstbijzijnde_index(punt: Punt, lijn: Sequence[Punt], max_km: float, vanaf: int = 0) -> int | None:
    """Index van het dichtstbijzijnde routepunt binnen max_km, of None."""
    beste, beste_d = None, max_km
    # Snel voorfilter in graden (ruim genomen) voordat we exact rekenen.
    marge = max_km / 60.0
    for i in range(vanaf, len(lijn)):
        q = lijn[i]
        if abs(q[0] - punt[0]) > marge or abs(q[1] - punt[1]) > marge * 1.7:
            continue
        d = afstand_km(punt, q)
        if d <= beste_d:
            beste, beste_d = i, d
    return beste


def lijn_lengte_km(lijn: Sequence[Punt]) -> float:
    """Lengte van een lijn in kilometers."""
    return sum(afstand_km(lijn[i], lijn[i + 1]) for i in range(len(lijn) - 1))
