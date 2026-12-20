"""Wegenwerken in Brussel via de open feed van Brussel Mobiliteit (Mobiris, zonder sleutel).

Het Verkeerscentrum Vlaanderen dekt de Brusselse ring, maar niet de straten van het Brussels
Gewest. Die komen hier vandaan: werken met begin- en eindtijd en wat ze voor het verkeer
betekenen (rijstrook dicht, één rijrichting of de hele straat afgesloten). Werken die alleen het
voetpad, de parkeerstrook of het fietspad raken, laten we weg. Elke melding is één punt (WGS84).
"""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import aiohttp

_LOGGER = logging.getLogger(__name__)

URL = "https://data.mobility.brussels/mobiris/events/?events=all"
KOP = {"User-Agent": "ha-reistijd-afspraken (https://github.com/sanderabbink/ha-reistijd-afspraken)"}
BRON = "Brussel Mobiliteit"
_TZ = ZoneInfo("Europe/Brussels")


def in_brussel(lat: float, lon: float) -> bool:
    """Ligt het punt in (een kader rond) het Brussels Gewest?"""
    return 50.76 <= lat <= 50.92 and 4.24 <= lon <= 4.49


def route_door_brussel(punten: Sequence[tuple[float, float]]) -> bool:
    return any(in_brussel(lat, lon) for lat, lon in punten[::5] or punten)


# Gevolg (Nederlandse tekst in de feed) → tekst, niveau, icoon. Het ernstigste gevolg telt.
_GEVOLG: tuple[tuple[str, tuple[str, int, str]], ...] = (
    ("beide rijrichtingen afgesloten", ("Afgesloten", 3, "mdi:cancel")),
    ("een afgesloten rijrichting", ("Eén rijrichting afgesloten", 2, "mdi:cone")),
    ("afgesloten rijstroken", ("Rijstrook dicht", 1, "mdi:cone")),
    ("versmalde rijstroken", ("Versmalde rijstroken", 1, "mdi:cone")),
)


def _tijd(tekst: Any) -> float | None:
    """'2026-12-18 18:00' (Brusselse tijd) → Unix-tijd."""
    try:
        return datetime.strptime(str(tekst), "%Y-%m-%d %H:%M").replace(tzinfo=_TZ).timestamp()
    except ValueError:
        return None


def lees(data: dict[str, Any]) -> list[dict[str, Any]]:
    """De feed (GeoJSON) → meldingen in de vorm van `meldingen.op_route`."""
    uit: list[dict[str, Any]] = []
    for f in data.get("features") or []:
        p = f.get("properties") or {}
        geo = f.get("geometry") or {}
        gevolgen = str(p.get("consequences_nl") or "").lower()
        wat = next((w for sleutel, w in _GEVOLG if sleutel in gevolgen), None)
        if wat is None or geo.get("type") != "Point":
            continue  # alleen voetpad, parkeerstrook, fietspad of busbaan: niet voor de auto
        try:
            lon, lat = float(geo["coordinates"][0]), float(geo["coordinates"][1])
        except (KeyError, IndexError, TypeError, ValueError):
            continue
        tekst, niveau, icoon = wat
        straat = str(p.get("location_nl") or p.get("location_fr") or "").strip()
        uit.append(
            {
                "id": f"bru-{f.get('id') or len(uit)}",
                "bron": BRON,
                "tekst": f"{tekst} · {straat}" if straat else tekst,
                "niveau": niveau,
                "icoon": icoon,
                "werk": True,
                "begin": _tijd(p.get("start_time")),
                "eind": _tijd(p.get("end_time")),
                "lijn": [(round(lat, 5), round(lon, 5))],
                "vertraging": 0,
                # Officiële werken met tijden winnen van TomTom bij een dubbele.
                "voorkeur": True,
            }
        )
    return uit


async def haal(sessie: aiohttp.ClientSession, timeout: float = 30) -> dict[str, Any] | None:
    """De feed (± 150 kB); None als hij niet bereikbaar is."""
    try:
        async with sessie.get(URL, headers=KOP, timeout=aiohttp.ClientTimeout(total=timeout)) as resp:
            if resp.status >= 400:
                _LOGGER.debug("Brussel Mobiliteit gaf HTTP %s", resp.status)
                return None
            return json.loads(await resp.read())
    except (TimeoutError, aiohttp.ClientError, ValueError) as err:
        _LOGGER.debug("Brussel Mobiliteit niet bereikbaar: %s", err)
        return None
