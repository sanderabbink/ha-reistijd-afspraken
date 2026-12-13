"""Gemeten reistijden van NDW (open data, zonder sleutel).

- measurement.xml.gz: de meetlocatietabel (± 13 MB, uitgepakt ± 420 MB). Daaruit halen we
  eens per dag alleen de reistijd-trajecten: begin- en eindpunt en lengte.
- traveltime.xml.gz: de actuele reistijden per traject (± 2 MB, elke minuut nieuw).

`vergelijk` legt de gemeten tijden naast de TomTom-tijd voor dezelfde stukken route.
Meet NDW meer, dan komt het verschil erbij (liever te vroeg dan te laat).
"""

from __future__ import annotations

import asyncio
import gzip
import io
import math
from collections import defaultdict
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import IO, Any
from xml.etree.ElementTree import iterparse

import aiohttp

from .geo import Punt, afstand_km
from .tomtom import Route

MEETLOCATIES_URL = "https://opendata.ndw.nu/measurement.xml.gz"
REISTIJDEN_URL = "https://opendata.ndw.nu/traveltime.xml.gz"

MATCH_KM = 0.06  # begin- en eindpunt moeten binnen 60 m van de route liggen
LENGTE_TOLERANTIE = 0.35  # routelengte tussen de punten mag 35 % afwijken
MIN_LENGTE_M = 150  # korte stukjes zeggen te weinig

# Traject: (lat_begin, lon_begin, lat_eind, lon_eind, lengte_m)
Traject = tuple[float, float, float, float, float]


def _naam(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _getal(el: Any) -> float | None:
    try:
        return float(el.text) if el is not None and el.text else None
    except ValueError:
        return None


def lees_meetlocaties(bestand: IO[bytes], middelpunt: Punt | None = None, straal_km: float = 200) -> dict[str, Traject]:
    """Reistijd-trajecten uit de meetlocatietabel (streamend, weinig geheugen)."""
    trajecten: dict[str, Traject] = {}
    for _, el in iterparse(bestand, events=("end",)):
        if _naam(el.tag) != "measurementSiteRecord":
            continue
        site_id = el.get("id")
        is_reistijd = any(
            _naam(x.tag) == "specificMeasurementValueType" and (x.text or "") == "travelTimeInformation"
            for x in el.iter()
        )
        if site_id and is_reistijd:
            begin = eind = None
            lengte = 0.0
            for x in el.iter():
                n = _naam(x.tag)
                if n == "lengthAffected":
                    lengte += _getal(x) or 0.0
                elif n in ("linearCoordinatesStartPoint", "linearCoordinatesEndPoint"):
                    lat = lon = None
                    for y in x.iter():
                        if _naam(y.tag) == "latitude":
                            lat = _getal(y)
                        elif _naam(y.tag) == "longitude":
                            lon = _getal(y)
                    if lat is not None and lon is not None:
                        if n == "linearCoordinatesStartPoint" and begin is None:
                            begin = (lat, lon)
                        elif n == "linearCoordinatesEndPoint":
                            eind = (lat, lon)  # laatste eindpunt van het itinerary
            binnen = middelpunt is None or (begin is not None and afstand_km(middelpunt, begin) <= straal_km)
            if begin and eind and lengte >= MIN_LENGTE_M and binnen:
                trajecten[site_id] = (begin[0], begin[1], eind[0], eind[1], lengte)
        el.clear()
    return trajecten


def lees_reistijden(bestand: IO[bytes]) -> dict[str, float]:
    """Actuele reistijd in seconden per traject; ontbrekende of foute waarden vallen weg."""
    tijden: dict[str, float] = {}
    for _, el in iterparse(bestand, events=("end",)):
        if _naam(el.tag) != "siteMeasurements":
            continue
        site_id = None
        duur = None
        for x in el:
            n = _naam(x.tag)
            if n == "measurementSiteReference":
                site_id = x.get("id")
            elif n == "measuredValue":
                # Alleen de gemeten waarde, niet de referentiewaarde in de extensie.
                for y in x.iter():
                    if _naam(y.tag) == "basicData":
                        for z in y.iter():
                            if _naam(z.tag) == "duration":
                                duur = _getal(z)
                                break
                        break
        if site_id and duur is not None and duur > 0:
            tijden[site_id] = duur
        el.clear()
    return tijden


def lees_gz_data(data: bytes, lezer: Any, *args: Any) -> Any:
    """Zelfde als lees_gz, maar voor een .gz-bestand dat al in het geheugen staat (blokkerend)."""
    with gzip.GzipFile(fileobj=io.BytesIO(data)) as f:
        return lezer(f, *args)


def lees_gz(pad: Path, lezer: Any, *args: Any) -> Any:
    """Open een .gz-bestand en geef het aan een van de lezers hierboven (blokkerend)."""
    with gzip.open(pad, "rb") as f:
        return lezer(f, *args)


async def download(sessie: aiohttp.ClientSession, url: str, pad: Path, timeout: float = 300) -> None:
    """Download naar een bestand in blokken; alle schijfacties lopen buiten de event loop."""
    lus = asyncio.get_running_loop()
    tijdelijk = pad.with_suffix(pad.suffix + ".tmp")
    async with sessie.get(url, timeout=aiohttp.ClientTimeout(total=timeout)) as resp:
        resp.raise_for_status()
        f = await lus.run_in_executor(None, tijdelijk.open, "wb")
        try:
            async for blok in resp.content.iter_chunked(1 << 18):
                await lus.run_in_executor(None, f.write, blok)
        finally:
            await lus.run_in_executor(None, f.close)
    await lus.run_in_executor(None, tijdelijk.replace, pad)


class _Raster:
    """Routepunten in vakjes van ± 1 km, om snel dichtbije punten te vinden."""

    STAP = 0.01

    def __init__(self, punten: list[Punt]) -> None:
        self.punten = punten
        self.vakken: dict[tuple[int, int], list[int]] = defaultdict(list)
        for i, (lat, lon) in enumerate(punten):
            self.vakken[self._vak(lat, lon)].append(i)

    def _vak(self, lat: float, lon: float) -> tuple[int, int]:
        return (math.floor(lat / self.STAP), math.floor(lon / self.STAP))

    def dichtstbij(self, p: Punt, max_km: float, vanaf: int = 0) -> int | None:
        vi, vj = self._vak(*p)
        beste, beste_d = None, max_km
        for di in (-1, 0, 1):
            for dj in (-1, 0, 1):
                for i in self.vakken.get((vi + di, vj + dj), ()):
                    if i < vanaf:
                        continue
                    d = afstand_km(p, self.punten[i])
                    if d <= beste_d:
                        beste, beste_d = i, d
        return beste


def vergelijk(
    route: Route,
    trajecten: Mapping[str, Traject],
    reistijden: Mapping[str, float],
    max_extra: int = 45,
) -> dict[str, Any]:
    """Leg NDW naast TomTom voor de stukken route waar NDW meet.

    Geeft {ok, extra (min, naar boven afgerond, max. 45), km, stukken}.
    """
    if not route.punten or not route.voortgang:
        return {"ok": False, "extra": 0, "km": 0, "stukken": []}
    raster = _Raster(route.punten)
    lats = [p[0] for p in route.punten]
    lons = [p[1] for p in route.punten]
    kader = (min(lats) - 0.01, max(lats) + 0.01, min(lons) - 0.015, max(lons) + 0.015)

    # Afstand langs de route tot elk punt (voor de lengtecontrole).
    langs = [0.0]
    for a, b in zip(route.punten, route.punten[1:], strict=False):
        langs.append(langs[-1] + afstand_km(a, b))

    kandidaten: list[dict[str, Any]] = []
    for site_id, duur in reistijden.items():
        t = trajecten.get(site_id)
        if t is None:
            continue
        lat1, lon1, lat2, lon2, lengte = t
        if not (kader[0] <= lat1 <= kader[1] and kader[2] <= lon1 <= kader[3]):
            continue
        i0 = raster.dichtstbij((lat1, lon1), MATCH_KM)
        if i0 is None:
            continue
        i1 = raster.dichtstbij((lat2, lon2), MATCH_KM, vanaf=i0 + 1)
        if i1 is None:
            continue
        route_m = (langs[i1] - langs[i0]) * 1000
        if not (1 - LENGTE_TOLERANTIE) * lengte <= route_m <= (1 + LENGTE_TOLERANTIE) * lengte:
            continue
        tt = route.tijd_bij_index(i1) - route.tijd_bij_index(i0)
        kandidaten.append({"id": site_id, "van": i0, "tot": i1, "m": lengte, "ndw": duur, "tomtom": tt})

    # Overlappende trajecten: houd de langste.
    kandidaten.sort(key=lambda k: -k["m"])
    gekozen: list[dict[str, Any]] = []
    for k in kandidaten:
        if all(k["tot"] <= g["van"] or k["van"] >= g["tot"] for g in gekozen):
            gekozen.append(k)
    gekozen.sort(key=lambda k: k["van"])

    extra_s = sum(max(0.0, g["ndw"] - g["tomtom"]) for g in gekozen)
    return {
        "ok": bool(gekozen),
        "extra": min(math.ceil(extra_s / 60), max_extra) if gekozen else 0,
        "km": round(sum(g["m"] for g in gekozen) / 1000),
        "stukken": [
            {
                "van": g["van"],
                "tot": g["tot"],
                "ndw": round(g["ndw"]),
                "tomtom": round(g["tomtom"]),
            }
            for g in gekozen
        ],
    }


def trajecten_als_lijst(trajecten: Mapping[str, Traject]) -> list[list[Any]]:
    """Compact opslaan: [[id, lat1, lon1, lat2, lon2, m], ...]."""
    return [[k, *(round(x, 6) for x in v)] for k, v in trajecten.items()]


def trajecten_uit_lijst(lijst: Iterable[list[Any]]) -> dict[str, Traject]:
    """Omgekeerde van trajecten_als_lijst."""
    return {r[0]: (r[1], r[2], r[3], r[4], r[5]) for r in lijst if len(r) == 6}
