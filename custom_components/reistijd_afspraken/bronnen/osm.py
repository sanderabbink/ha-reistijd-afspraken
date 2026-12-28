"""Vaste flitspalen en trajectcontroles uit OpenStreetMap (Overpass, open)."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

import aiohttp

from .geo import Punt
from .ndw import _Raster

OVERPASS_URL = "https://overpass-api.de/api/interpreter"
QUERY = """
[out:json][timeout:180];
area["ISO3166-1"="NL"][admin_level=2]->.nl;
(
  node["highway"="speed_camera"](area.nl);
  relation["type"="enforcement"]["enforcement"~"maxspeed|average_speed"](area.nl);
);
out center tags;
"""


def snelheid(waarde: Any) -> str | None:
    """Alleen een gewoon getal: iedereen kan OpenStreetMap bewerken, dus andere tekst gaat niet mee."""
    tekst = str(waarde or "").strip()
    return tekst if re.fullmatch(r"[0-9]{1,3}", tekst) else None


def lees_flitsers(data: Any) -> list[dict[str, Any]]:
    """Overpass-antwoord naar [{lat, lon, soort, max}]."""
    uit: list[dict[str, Any]] = []
    for el in (data or {}).get("elements", []) if isinstance(data, dict) else []:
        tags = el.get("tags") or {}
        if el.get("type") == "node":
            lat, lon = el.get("lat"), el.get("lon")
        else:
            c = el.get("center") or {}
            lat, lon = c.get("lat"), c.get("lon")
        if lat is None or lon is None:
            continue
        soort = "traject" if tags.get("enforcement") == "average_speed" else "flitser"
        uit.append(
            {
                "lat": round(float(lat), 6),
                "lon": round(float(lon), 6),
                "soort": soort,
                "max": snelheid(tags.get("maxspeed")),
            }
        )
    return uit


async def haal_flitsers(sessie: aiohttp.ClientSession, timeout: float = 240) -> list[dict[str, Any]]:
    """Alle flitsers in Nederland (eens per week ophalen is ruim genoeg)."""
    async with sessie.post(
        OVERPASS_URL,
        data={"data": QUERY},
        timeout=aiohttp.ClientTimeout(total=timeout),
        headers={"User-Agent": "ha-reistijd-afspraken"},
    ) as resp:
        resp.raise_for_status()
        return lees_flitsers(await resp.json(content_type=None))


def langs_route(
    flitsers: Iterable[Mapping[str, Any]], punten: list[Punt], max_km: float = 0.04
) -> list[dict[str, Any]]:
    """Flitsers binnen ± 40 m van de route, met de index van het routepunt."""
    if not punten:
        return []
    raster = _Raster(punten)
    uit = []
    for f in flitsers:
        i = raster.dichtstbij((f["lat"], f["lon"]), max_km)
        if i is not None:
            uit.append({**f, "index": i})
    uit.sort(key=lambda f: f["index"])
    return uit
