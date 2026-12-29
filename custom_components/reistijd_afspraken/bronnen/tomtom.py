"""Rijtijd met verwacht verkeer via de TomTom Routing API.

De sleutel komt nooit in een foutmelding of log terecht: aiohttp zet de volledige
URL (met ?key=...) in zijn uitzonderingen, dus die vangen we af en vervangen we.
"""

from __future__ import annotations

import itertools
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import aiohttp

ROUTE_URL = "https://api.tomtom.com/routing/1/calculateRoute/{van}:{naar}/json"


class TomTomFout(Exception):
    """Route ophalen mislukt (zonder sleutel in de tekst)."""

    def __init__(self, melding: str, status: int | None = None) -> None:
        super().__init__(melding)
        self.status = status


class TomTomSleutelFout(TomTomFout):
    """De sleutel is ongeldig of heeft geen rechten (403/401)."""


@dataclass
class Route:
    """Wat we van een TomTom-route gebruiken."""

    minuten: int
    rustig: int
    km: float
    wegen: list[str]
    punten: list[tuple[float, float]] = field(default_factory=list)
    voortgang: list[tuple[int, int]] = field(default_factory=list)
    secties: list[dict[str, Any]] = field(default_factory=list)
    # (pointIndex, wegnummer of straat) per instructie: welke weg vanaf welk routepunt.
    wegnummers: list[tuple[int, str]] = field(default_factory=list)
    # Welke dienst de route gaf (TomTom, Valhalla voor de fiets, Transitous voor het OV).
    bron: str = "TomTom"
    # Alleen OV: echte vertrek- en aankomsttijd van de reis en de delen (lopen, bus, trein).
    vertrek: datetime | None = None
    aankomst: datetime | None = None
    delen: list[dict[str, Any]] = field(default_factory=list)
    veer: bool = False  # een stuk van de route gaat met een veer
    zonder_veren: bool = False  # gevraagd om veren te vermijden (lukt niet altijd, bijv. naar Texel)

    def weg_bij_index(self, index: int) -> str:
        """Wegnummer (A12, N317) of straat op routepunt `index`."""
        weg = ""
        for i, w in self.wegnummers:
            if i > index:
                break
            weg = w
        return weg

    def tijd_bij_index(self, index: int) -> float:
        """Reistijd in seconden vanaf de start tot routepunt `index` (geïnterpoleerd)."""
        v = self.voortgang
        if not v:
            return 0.0
        if index <= v[0][0]:
            return float(v[0][1])
        for (i0, t0), (i1, t1) in itertools.pairwise(v):
            if i0 <= index <= i1:
                if i1 == i0:
                    return float(t1)
                return t0 + (t1 - t0) * (index - i0) / (i1 - i0)
        return float(v[-1][1])


def _weg_van_instructie(instr: dict[str, Any]) -> str:
    nummers = [str(n).strip() for n in instr.get("roadNumbers") or [] if str(n).strip()]
    # Een A- of N-nummer gaat voor een Europees nummer (E35), zodat Duitse snelwegen herkend worden.
    nummer = next((n for n in nummers if n[:1] in "AN"), nummers[0] if nummers else "")
    return str(nummer or instr.get("street") or "").strip()


def lees_route(data: Any) -> Route | None:
    """Zet een TomTom-antwoord om naar een Route; None als er geen route in zit."""
    if not isinstance(data, dict):
        return None
    routes = data.get("routes") or []
    if not routes:
        return None
    rt = routes[0]
    s = rt.get("summary") or {}
    minuten = round(float(s.get("travelTimeInSeconds", 0) or 0) / 60)
    if minuten <= 0:
        return None
    rustig = round(float(s.get("noTrafficTravelTimeInSeconds", 0) or 0) / 60)
    km = round(float(s.get("lengthInMeters", 0) or 0) / 1000, 1)

    wegen: list[str] = []
    wegnummers: list[tuple[int, str]] = []
    for instr in (rt.get("guidance") or {}).get("instructions", []) or []:
        w = _weg_van_instructie(instr)
        if w and w not in wegen:
            wegen.append(w)
        wegnummers.append((int(instr.get("pointIndex", 0) or 0), w))

    punten = [
        (float(p["latitude"]), float(p["longitude"]))
        for leg in rt.get("legs", []) or []
        for p in leg.get("points", []) or []
    ]
    voortgang = [
        (int(x.get("pointIndex", 0)), int(x.get("travelTimeInSeconds", 0))) for x in rt.get("progress", []) or []
    ]
    secties = [
        {
            "van": int(x.get("startPointIndex", 0)),
            "tot": int(x.get("endPointIndex", 0)),
            "soort": x.get("simpleCategory", "OTHER"),
            "vertraging": int(x.get("delayInSeconds", 0) or 0),
            "niveau": int(x.get("magnitudeOfDelay", 0) or 0),
            "snelheid": x.get("effectiveSpeedInKmh"),
        }
        for x in rt.get("sections", []) or []
        if x.get("sectionType") == "TRAFFIC"
    ]
    veer = any(x.get("sectionType") == "FERRY" for x in rt.get("sections", []) or [])
    return Route(minuten, rustig, km, wegen[:12], punten, voortgang, secties, wegnummers, veer=veer)


def grote_wegen(wegen: list[str], aantal: int = 3) -> str:
    """'A18; A12' — eerst A-wegen, anders N-wegen (zoals in het oude script)."""
    a = [w for w in wegen if re.match(r"^A[0-9]", w)]
    n = [w for w in wegen if re.match(r"^N[0-9]", w)]
    return "; ".join((a or n)[:aantal])


async def bereken_route(
    sessie: aiohttp.ClientSession,
    sleutel: str,
    van: tuple[float, float],
    naar: tuple[float, float],
    *,
    aankomst: datetime | None = None,
    vertrek: datetime | None = None,
    vervoer: str = "auto",
    verkeer: bool = True,
    zonder_veren: bool = False,
    taal: str = "nl-NL",
    timeout: float = 20,
) -> Route:
    """Vraag een route op. Met `aankomst` rekent TomTom terug (arriveAt), met `vertrek` vooruit
    (departAt), anders vertrek nu."""
    url = ROUTE_URL.format(van=f"{van[0]:.6f},{van[1]:.6f}", naar=f"{naar[0]:.6f},{naar[1]:.6f}")
    fiets = vervoer == "fiets"
    params: dict[str, Any] = {
        "key": sleutel,
        # Voor de fiets geen verkeer: files gelden niet voor fietsers.
        "traffic": "false" if fiets or not verkeer else "true",
        "travelMode": "bicycle" if fiets else "car",
        "routeType": "fastest",
        "computeTravelTimeFor": "all",
        "instructionsType": "coded",
        "language": taal,
        "extendedRouteRepresentation": "travelTime",
        "routeRepresentation": "polyline",
    }
    params["sectionType"] = ["ferry"] if fiets else ["traffic", "ferry"]
    if zonder_veren:
        params["avoid"] = "ferries"
    if aankomst is not None:
        params["arriveAt"] = aankomst.isoformat(timespec="seconds")
    elif vertrek is not None:
        params["departAt"] = vertrek.isoformat(timespec="seconds")
    else:
        params["departAt"] = "now"
    try:
        async with sessie.get(url, params=params, timeout=aiohttp.ClientTimeout(total=timeout)) as resp:
            if resp.status in (401, 403):
                raise TomTomSleutelFout("TomTom weigert de sleutel", resp.status)
            if resp.status >= 400:
                raise TomTomFout(f"TomTom gaf HTTP {resp.status}", resp.status)
            data = await resp.json(content_type=None)
    except TomTomFout:
        raise
    except (TimeoutError, aiohttp.ClientError) as err:
        # Bewust zonder `from err`: de oorspronkelijke fout bevat de URL met sleutel.
        raise TomTomFout(f"TomTom niet bereikbaar ({type(err).__name__})") from None
    except ValueError:
        raise TomTomFout("TomTom gaf een onleesbaar antwoord") from None
    try:
        route = lees_route(data)
    except (KeyError, TypeError, ValueError, IndexError):
        raise TomTomFout("TomTom gaf een onverwacht antwoord") from None
    if route is None:
        raise TomTomFout("TomTom gaf geen route")
    route.zonder_veren = zonder_veren
    return route
