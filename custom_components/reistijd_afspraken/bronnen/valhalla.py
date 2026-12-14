"""Fietsroutes via Valhalla op OpenStreetMap (openbare server van FOSSGIS, geen sleutel).

OpenStreetMap kent de Nederlandse fietspaden heel precies; TomTom rekent een fietsroute vooral
over de weg. Een fietsroute verandert zelden en wordt lang bewaard, dus de server krijgt maar
weinig vragen (eerlijk gebruik).
"""

from __future__ import annotations

import json
from typing import Any

import aiohttp

from .geo import ontcijfer_polyline
from .tomtom import Route

URL = "https://valhalla1.openstreetmap.de/route"
KOP = {"User-Agent": "ha-reistijd-afspraken (https://github.com/sanderabbink/ha-reistijd-afspraken)"}
BRON = "Valhalla"

# Fietstype → (Valhalla bicycle_type, snelheid in km/u).
FIETSTYPES: dict[str, tuple[str, float]] = {
    "gewoon": ("Hybrid", 16.0),
    "e-bike": ("Hybrid", 23.0),
    "racefiets": ("Road", 25.0),
}


class ValhallaFout(Exception):
    """Geen fietsroute van Valhalla."""


def lees_route(data: Any) -> Route | None:
    """Valhalla-antwoord → Route (zonder verkeer: rustig = minuten)."""
    trip = (data or {}).get("trip") if isinstance(data, dict) else None
    if not trip or not trip.get("legs"):
        return None
    been = trip["legs"][0]
    punten = ontcijfer_polyline(been.get("shape", ""), 6)
    if len(punten) < 2:
        return None
    sec = float(trip.get("summary", {}).get("time", 0))
    km = float(trip.get("summary", {}).get("length", 0))
    wegen: list[str] = []
    wegnummers: list[tuple[int, str]] = []
    voortgang: list[tuple[int, int]] = []
    tijd = 0.0
    for m in been.get("maneuvers", []) or []:
        i = int(m.get("begin_shape_index", 0))
        naam = ((m.get("street_names") or [""])[0] or "").strip()
        voortgang.append((i, round(tijd)))
        tijd += float(m.get("time", 0))
        if naam:
            wegnummers.append((i, naam))
            if naam not in wegen:
                wegen.append(naam)
    voortgang.append((len(punten) - 1, round(sec)))
    minuten = max(1, round(sec / 60))
    return Route(minuten, minuten, round(km, 1), wegen, punten, voortgang, [], wegnummers, bron=BRON)


async def bereken_fietsroute(
    sessie: aiohttp.ClientSession,
    van: tuple[float, float],
    naar: tuple[float, float],
    *,
    fietstype: str = "gewoon",
    timeout: float = 20,
) -> Route:
    soort, snelheid = FIETSTYPES.get(fietstype, FIETSTYPES["gewoon"])
    vraag = {
        "locations": [{"lat": van[0], "lon": van[1]}, {"lat": naar[0], "lon": naar[1]}],
        "costing": "bicycle",
        "costing_options": {"bicycle": {"bicycle_type": soort, "cycling_speed": snelheid}},
        "directions_type": "maneuvers",
        "language": "nl-NL",
        "units": "kilometers",
    }
    try:
        async with sessie.get(
            URL,
            params={"json": json.dumps(vraag, separators=(",", ":"))},
            headers=KOP,
            timeout=aiohttp.ClientTimeout(total=timeout),
        ) as resp:
            if resp.status >= 400:
                raise ValhallaFout(f"Valhalla gaf HTTP {resp.status}")
            data = await resp.json(content_type=None)
    except ValhallaFout:
        raise
    except (TimeoutError, aiohttp.ClientError, ValueError) as err:
        raise ValhallaFout(f"Valhalla niet bereikbaar ({type(err).__name__})") from None
    route = lees_route(data)
    if route is None:
        raise ValhallaFout("Valhalla gaf geen route")
    return route
