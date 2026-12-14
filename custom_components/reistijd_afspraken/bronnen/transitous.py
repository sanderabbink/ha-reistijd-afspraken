"""Openbaar vervoer via Transitous (open reisplanner op MOTIS met de dienstregeling van heel
Nederland, geen sleutel). We vragen één reis per afspraak op: aankomen vóór de afspraak min marge.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import aiohttp

from .geo import lijn_lengte_km, ontcijfer_polyline
from .tomtom import Route

URL = "https://api.transitous.org/api/v5/plan"
KOP = {"User-Agent": "ha-reistijd-afspraken (https://github.com/sanderabbink/ha-reistijd-afspraken)"}
BRON = "Transitous"

# MOTIS-soort → korte Nederlandse naam.
SOORTEN = {
    "WALK": "lopen",
    "BIKE": "fiets",
    "BUS": "bus",
    "COACH": "bus",
    "TRAM": "tram",
    "SUBWAY": "metro",
    "METRO": "metro",
    "FERRY": "veer",
    "RAIL": "trein",
    "REGIONAL_RAIL": "trein",
    "REGIONAL_FAST_RAIL": "trein",
    "LONG_DISTANCE": "trein",
    "HIGHSPEED_RAIL": "trein",
    "NIGHT_RAIL": "trein",
    "SUBURBAN": "trein",
}


class TransitousFout(Exception):
    """Geen OV-reis van Transitous."""


def _tijd(t: str | None) -> datetime | None:
    if not t:
        return None
    try:
        return datetime.fromisoformat(t.replace("Z", "+00:00"))
    except ValueError:
        return None


def kies_reis(reizen: list[dict[str, Any]], aankomst: datetime | None) -> dict[str, Any] | None:
    """Met een gewenste aankomst: de reis die het laatst vertrekt en op tijd is; anders de eerste."""
    if not reizen:
        return None
    if aankomst is None:
        return min(reizen, key=lambda r: _tijd(r.get("endTime")) or datetime.max.replace(tzinfo=UTC))
    op_tijd = [r for r in reizen if (e := _tijd(r.get("endTime"))) is not None and e <= aankomst]
    if op_tijd:
        return max(op_tijd, key=lambda r: _tijd(r.get("startTime")) or datetime.min.replace(tzinfo=UTC))
    return min(reizen, key=lambda r: _tijd(r.get("endTime")) or datetime.max.replace(tzinfo=UTC))


def lees_reis(reis: dict[str, Any]) -> Route | None:
    """Eén MOTIS-reis → Route met de delen (lopen, bus 350, IC5, …) en hun stuk van de lijn."""
    vertrek, aankomst = _tijd(reis.get("startTime")), _tijd(reis.get("endTime"))
    if vertrek is None or aankomst is None:
        return None
    punten: list[tuple[float, float]] = []
    delen: list[dict[str, Any]] = []
    lijnen: list[str] = []
    meter = 0.0
    for been in reis.get("legs", []) or []:
        geo = been.get("legGeometry") or {}
        stuk = ontcijfer_polyline(geo.get("points", ""), int(geo.get("precision", 6) or 6))
        if punten and stuk and stuk[0] == punten[-1]:
            stuk = stuk[1:]
        begin = max(0, len(punten) - 1)
        punten.extend(stuk)
        soort = SOORTEN.get(str(been.get("mode", "")), str(been.get("mode", "")).lower())
        lijn = str(been.get("routeShortName") or been.get("displayName") or "").strip()
        if soort != "lopen" and lijn and lijn not in lijnen:
            lijnen.append(f"{soort} {lijn}" if soort in ("bus", "tram", "metro") else lijn)
        meter += float(been.get("distance") or geo.get("length") or 0)
        delen.append(
            {
                "soort": soort,
                "lijn": lijn,
                "richting": str(been.get("headsign") or ""),
                "van": str((been.get("from") or {}).get("name") or ""),
                "naar": str((been.get("to") or {}).get("name") or ""),
                "vertrek": (_tijd(been.get("startTime")) or vertrek).isoformat(),
                "aankomst": (_tijd(been.get("endTime")) or aankomst).isoformat(),
                "begin": begin,
                "eind": max(begin, len(punten) - 1),
            }
        )
    if len(punten) < 2:
        return None
    for d in delen:
        if d["van"] == "START":
            d["van"] = ""
        if d["naar"] == "END":
            d["naar"] = ""
    minuten = max(1, round((aankomst - vertrek).total_seconds() / 60))
    km = round(lijn_lengte_km(punten), 1)
    return Route(minuten, minuten, km, lijnen, punten, bron=BRON, vertrek=vertrek, aankomst=aankomst, delen=delen)


async def bereken_ov(
    sessie: aiohttp.ClientSession,
    van: tuple[float, float],
    naar: tuple[float, float],
    *,
    aankomst: datetime | None = None,
    timeout: float = 30,
) -> Route:
    """Met `aankomst`: aankomen vóór dat tijdstip; zonder: zo snel mogelijk vanaf nu."""
    params = {
        "fromPlace": f"{van[0]:.6f},{van[1]:.6f}",
        "toPlace": f"{naar[0]:.6f},{naar[1]:.6f}",
        "time": (aankomst or datetime.now(UTC)).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "arriveBy": "true" if aankomst is not None else "false",
    }
    try:
        async with sessie.get(URL, params=params, headers=KOP, timeout=aiohttp.ClientTimeout(total=timeout)) as resp:
            if resp.status >= 400:
                raise TransitousFout(f"Transitous gaf HTTP {resp.status}")
            data = await resp.json(content_type=None)
    except TransitousFout:
        raise
    except (TimeoutError, aiohttp.ClientError, ValueError) as err:
        raise TransitousFout(f"Transitous niet bereikbaar ({type(err).__name__})") from None
    reis = kies_reis((data or {}).get("itineraries") or [], aankomst)
    route = lees_reis(reis) if reis else None
    if route is None:
        raise TransitousFout("Geen OV-reis gevonden")
    return route
