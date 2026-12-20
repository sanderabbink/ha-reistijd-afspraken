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


# Lopen tussen twee ritten in (overstappen) mag hoogstens zo lang; echt lopen alleen aan begin en eind.
MAX_OVERSTAP_LOPEN_S = 5 * 60
# Even kort (binnen zoveel seconden): dan liever minder overstappen en later vertrekken.
GELIJK_S = 120


def _duur(r: dict[str, Any]) -> float:
    b, e = _tijd(r.get("startTime")), _tijd(r.get("endTime"))
    return (e - b).total_seconds() if b and e else float(r.get("duration") or 1e9)


def _langste_overstap(r: dict[str, Any]) -> float:
    """Langste stuk lopen tussen twee ritten (niet het eerste of laatste deel)."""
    benen = r.get("legs") or []
    return max((float(b.get("duration") or 0) for b in benen[1:-1] if b.get("mode") == "WALK"), default=0.0)


def kies_reis(reizen: list[dict[str, Any]], aankomst: datetime | None) -> dict[str, Any] | None:
    """De kortste reis die op tijd is (ook alleen lopen telt mee; tussendoor alleen kort lopen
    om over te stappen). Zijn er meer even kort, dan die
    met de minste overstappen en daarna de laatste vertrektijd. Zonder gewenste aankomst: de reis
    die het eerst aankomt. Is niets op tijd, dan de reis die het eerst aankomt."""
    reizen = [r for r in reizen if _tijd(r.get("startTime")) and _tijd(r.get("endTime"))]
    if not reizen:
        return None
    # Tussendoor alleen korte stukjes lopen om over te stappen. Valt alles af, dan de reis
    # met het kortste stuk lopen tussendoor.
    goed = [r for r in reizen if _langste_overstap(r) <= MAX_OVERSTAP_LOPEN_S]
    reizen = goed or [min(reizen, key=_langste_overstap)]
    eerst = min(reizen, key=lambda r: (_tijd(r.get("endTime")), _duur(r)))
    if aankomst is None:
        return eerst
    op_tijd = [r for r in reizen if _tijd(r.get("endTime")) <= aankomst]
    if not op_tijd:
        return eerst
    kortst = min(_duur(r) for r in op_tijd)
    bijna = [r for r in op_tijd if _duur(r) <= kortst + GELIJK_S]
    return min(bijna, key=lambda r: (int(r.get("transfers") or 0), -_tijd(r.get("startTime")).timestamp()))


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
    if not lijnen:  # alleen lopen
        lijnen = ["lopen"]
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
    vertrek: datetime | None = None,
    timeout: float = 30,
) -> Route:
    """Met `aankomst`: aankomen vóór dat tijdstip; met `vertrek`: vertrekken vanaf dat tijdstip;
    zonder allebei: zo snel mogelijk vanaf nu."""
    params = {
        "fromPlace": f"{van[0]:.6f},{van[1]:.6f}",
        "toPlace": f"{naar[0]:.6f},{naar[1]:.6f}",
        "time": (aankomst or vertrek or datetime.now(UTC)).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "arriveBy": "true" if aankomst is not None else "false",
        # Wat verder lopen mag (tot 30 min naar en van de halte), en helemaal lopen telt ook mee:
        # zo komt de kortste reis er ook uit als een stuk lopen sneller is dan een bus.
        "maxPreTransitTime": "1800",
        "maxPostTransitTime": "1800",
        "directModes": "WALK",
        "maxDirectTime": "3600",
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
    reis = kies_reis([*((data or {}).get("itineraries") or []), *((data or {}).get("direct") or [])], aankomst)
    route = lees_reis(reis) if reis else None
    if route is None:
        raise TransitousFout("Geen OV-reis gevonden")
    return route
