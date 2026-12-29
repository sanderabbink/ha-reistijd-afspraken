"""Routes via Valhalla op OpenStreetMap (openbare server van FOSSGIS, geen sleutel).

Fiets: OpenStreetMap kent de Nederlandse fietspaden heel precies; TomTom rekent een fietsroute
vooral over de weg. Auto: zonder TomTom-sleutel, zonder verkeer (de rijtijd als het rustig is).
Een route zonder verkeer verandert zelden en wordt lang bewaard, dus de server krijgt maar weinig
vragen (eerlijk gebruik).
"""

from __future__ import annotations

import json
import re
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
    """Geen route van Valhalla. `te_ver`: de route is langer dan de server rekent."""

    def __init__(self, tekst: str, *, te_ver: bool = False) -> None:
        super().__init__(tekst)
        self.te_ver = te_ver


def foutmelding(data: Any, status: int) -> str:
    """Leesbare reden uit een Valhalla-fout; de bekendste: de route is te lang voor de server."""
    if isinstance(data, dict):
        tekst = str(data.get("error") or "")
        if data.get("error_code") == 154 and (m := re.search(r"(\d+)\s*meters", tekst)):
            return f"te ver voor de gratis routeplanner (max. {int(m.group(1)) // 1000} km)"
        if data.get("error_code") in (170, 171, 442, 443):
            return "geen route te vinden tussen deze punten"
    return f"Valhalla gaf HTTP {status}"


def wegnaam(naam: str) -> str:
    """'A 3' en 'B 8' (zo staan Duitse wegen in OpenStreetMap) → 'A3', 'B8'."""
    return re.sub(r"^([ABEN])\s+(\d+)$", r"\1\2", naam.strip())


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
    # Bij een snelweg staan zowel 'A28' als 'Rijksweg 28' erin: het wegnummer gaat voor.
    voortgang: list[tuple[int, int]] = []
    tijd = 0.0
    for m in been.get("maneuvers", []) or []:
        i = int(m.get("begin_shape_index", 0))
        namen = [wegnaam(str(n)) for n in (m.get("street_names") or []) if n]
        # Wegnummer gaat voor de straatnaam, en een A- of N-nummer voor een Europees nummer (E35).
        naam = next(
            (n for patroon in (r"^[AN]\d+$", r"^E\d+$") for n in namen if re.match(patroon, n)),
            namen[0] if namen else "",
        )
        voortgang.append((i, round(tijd)))
        tijd += float(m.get("time", 0))
        if naam:
            wegnummers.append((i, naam))
            if naam not in wegen:
                wegen.append(naam)
    voortgang.append((len(punten) - 1, round(sec)))
    minuten = max(1, round(sec / 60))
    veer = bool(trip.get("summary", {}).get("has_ferry"))
    return Route(minuten, minuten, round(km, 1), wegen, punten, voortgang, [], wegnummers, bron=BRON, veer=veer)


def _veren(zonder: bool) -> dict[str, float]:
    """0 = liever omrijden; is er geen andere weg (Texel), dan komt er toch een veer in de route."""
    return {"use_ferry": 0.0} if zonder else {}


async def bereken_fietsroute(
    sessie: aiohttp.ClientSession,
    van: tuple[float, float],
    naar: tuple[float, float],
    *,
    fietstype: str = "gewoon",
    zonder_veren: bool = False,
    taal: str = "nl-NL",
    timeout: float = 20,
) -> Route:
    soort, snelheid = FIETSTYPES.get(fietstype, FIETSTYPES["gewoon"])
    vraag = {
        "locations": [{"lat": van[0], "lon": van[1]}, {"lat": naar[0], "lon": naar[1]}],
        "costing": "bicycle",
        "costing_options": {"bicycle": {"bicycle_type": soort, "cycling_speed": snelheid, **_veren(zonder_veren)}},
        "directions_type": "maneuvers",
        "language": taal,
        "units": "kilometers",
    }
    return await _vraag_veren(sessie, vraag, zonder_veren, timeout)


async def bereken_autoroute(
    sessie: aiohttp.ClientSession,
    van: tuple[float, float],
    naar: tuple[float, float],
    *,
    zonder_veren: bool = False,
    taal: str = "nl-NL",
    timeout: float = 20,
) -> Route:
    """Autoroute zonder verkeer (minuten = rustig)."""
    vraag = {
        "locations": [{"lat": van[0], "lon": van[1]}, {"lat": naar[0], "lon": naar[1]}],
        "costing": "auto",
        "costing_options": {"auto": _veren(zonder_veren)},
        "directions_type": "maneuvers",
        "language": taal,
        "units": "kilometers",
    }
    return await _vraag_veren(sessie, vraag, zonder_veren, timeout)


async def _vraag_veren(sessie: aiohttp.ClientSession, vraag: dict[str, Any], zonder: bool, timeout: float) -> Route:
    route = await _vraag(sessie, vraag, timeout)
    if zonder and route.veer:
        # Zonder veer kom je er niet. Valhalla rijdt dan soms ver om voor een ander veer: neem de gewone route.
        for opties in vraag["costing_options"].values():
            opties.pop("use_ferry", None)
        route = await _vraag(sessie, vraag, timeout)
    route.zonder_veren = zonder
    return route


async def _vraag(sessie: aiohttp.ClientSession, vraag: dict[str, Any], timeout: float) -> Route:
    try:
        async with sessie.get(
            URL,
            params={"json": json.dumps(vraag, separators=(",", ":"))},
            headers=KOP,
            timeout=aiohttp.ClientTimeout(total=timeout),
        ) as resp:
            if resp.status >= 400:
                try:
                    fout = await resp.json(content_type=None)
                except (aiohttp.ClientError, ValueError):
                    fout = None
                raise ValhallaFout(
                    foutmelding(fout, resp.status), te_ver=isinstance(fout, dict) and fout.get("error_code") == 154
                )
            data = await resp.json(content_type=None)
    except ValhallaFout:
        raise
    except (TimeoutError, aiohttp.ClientError, ValueError) as err:
        raise ValhallaFout(f"Valhalla niet bereikbaar ({type(err).__name__})") from None
    route = lees_route(data)
    if route is None:
        raise ValhallaFout("Valhalla gaf geen route")
    return route
