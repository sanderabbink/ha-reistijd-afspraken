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


def ontcijfer_polyline(tekst: str, precisie: int = 6) -> list[Punt]:
    """Google-polyline (Valhalla: precisie 6, Transitous/MOTIS: 7 of 6) naar (lat, lon)."""
    schaal = 10.0**precisie
    uit: list[Punt] = []
    i = lat = lon = 0
    while i < len(tekst):
        waarden = []
        for _ in range(2):
            verschuiving = resultaat = 0
            while True:
                b = ord(tekst[i]) - 63
                i += 1
                resultaat |= (b & 0x1F) << verschuiving
                verschuiving += 5
                if b < 0x20:
                    break
            waarden.append(~(resultaat >> 1) if resultaat & 1 else resultaat >> 1)
        lat += waarden[0]
        lon += waarden[1]
        uit.append((lat / schaal, lon / schaal))
    return uit
