"""Fietsroutes via OSRM op OpenStreetMap (openbare server van FOSSGIS, geen sleutel).

Alleen als terugval: Valhalla (zelfde server-beheerder) rekent fietsroutes tot 150 km en houdt
rekening met het soort fiets; OSRM rekent ook langere ritten. De tijd van OSRM gaat uit van één
vaste snelheid die niet bij een gewone fiets past, dus de tijd rekenen we zelf uit de afstand en
de snelheid van het gekozen soort fiets.
"""

from __future__ import annotations

import bisect
import itertools
from typing import Any

import aiohttp

from .geo import afstand_km, ontcijfer_polyline
from .tomtom import Route
from .valhalla import FIETSTYPES, wegnaam

URL = "https://routing.openstreetmap.de/routed-bike/route/v1/driving/{van};{naar}"
KOP = {"User-Agent": "ha-reistijd-afspraken (https://github.com/sanderabbink/ha-reistijd-afspraken)"}
BRON = "OSRM"


class OsrmFout(Exception):
    """Geen fietsroute van OSRM."""


def lees_route(data: Any, snelheid: float) -> Route | None:
    """OSRM-antwoord → Route; minuten uit de afstand en `snelheid` (km/u)."""
    if not isinstance(data, dict) or data.get("code") != "Ok" or not data.get("routes"):
        return None
    route = data["routes"][0]
    punten = ontcijfer_polyline(route.get("geometry", ""), 6)
    if len(punten) < 2:
        return None
    km = float(route.get("distance", 0)) / 1000
    # Afgelegde afstand bij elk routepunt, om de stappen op de lijn terug te vinden.
    bij: list[float] = [0.0]
    for a, b in itertools.pairwise(punten):
        bij.append(bij[-1] + afstand_km(a, b))
    schaal = km / bij[-1] if bij[-1] > 0 else 1.0
    wegen: list[str] = []
    wegnummers: list[tuple[int, str]] = []
    voortgang: list[tuple[int, int]] = []
    gereden = 0.0
    veer = False
    for been in route.get("legs") or []:
        for stap in been.get("steps") or []:
            veer = veer or stap.get("mode") == "ferry"
            # Laatste routepunt waar deze stap al begonnen is.
            i = max(0, min(len(punten) - 1, bisect.bisect_right(bij, gereden / schaal) - 1))
            voortgang.append((i, round(gereden / snelheid * 3600)))
            refs = [wegnaam(r) for r in str(stap.get("ref") or "").split(";") if r.strip()]
            ref = next((r for r in refs if r[:1] in "AN"), refs[0] if refs else "")
            naam = ref or str(stap.get("name") or "").strip()
            if naam:
                wegnummers.append((i, naam))
                if naam not in wegen:
                    wegen.append(naam)
            gereden += float(stap.get("distance", 0)) / 1000
    sec = km / snelheid * 3600
    voortgang.append((len(punten) - 1, round(sec)))
    minuten = max(1, round(sec / 60))
    return Route(minuten, minuten, round(km, 1), wegen, punten, voortgang, [], wegnummers, bron=BRON, veer=veer)


async def bereken_fietsroute(
    sessie: aiohttp.ClientSession,
    van: tuple[float, float],
    naar: tuple[float, float],
    *,
    fietstype: str = "gewoon",
    timeout: float = 30,
) -> Route:
    _, snelheid = FIETSTYPES.get(fietstype, FIETSTYPES["gewoon"])
    url = URL.format(van=f"{van[1]:.6f},{van[0]:.6f}", naar=f"{naar[1]:.6f},{naar[0]:.6f}")
    params = {"overview": "full", "geometries": "polyline6", "steps": "true"}
    try:
        async with sessie.get(url, params=params, headers=KOP, timeout=aiohttp.ClientTimeout(total=timeout)) as resp:
            data = await resp.json(content_type=None)
    except (TimeoutError, aiohttp.ClientError, ValueError) as err:
        raise OsrmFout(f"OSRM niet bereikbaar ({type(err).__name__})") from None
    route = lees_route(data, snelheid)
    if route is None:
        code = data.get("code") if isinstance(data, dict) else None
        raise OsrmFout(f"OSRM gaf geen fietsroute ({code or 'leeg antwoord'})")
    return route
