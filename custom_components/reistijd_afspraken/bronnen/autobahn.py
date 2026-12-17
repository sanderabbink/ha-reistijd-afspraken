"""Meldingen op Duitse snelwegen via de open Autobahn-dienst van de Bondsrepubliek (zonder sleutel).

Per snelweg: files en waarschuwingen (met vertraging in minuten), wegwerkzaamheden en
afsluitingen. Ze krijgen dezelfde vorm als de NDW-meldingen, zodat `meldingen.op_route` ze op de
route zet. We vragen alleen snelwegen op die de route in Duitsland neemt.
"""

from __future__ import annotations

import ast
import asyncio
import logging
import re
from collections.abc import Sequence
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import aiohttp

_LOGGER = logging.getLogger(__name__)

URL = "https://verkehr.autobahn.de/o/autobahn/{weg}/services/{dienst}"
DIENSTEN = {"warning": "warning", "roadworks": "roadworks", "closure": "closure"}
KOP = {"User-Agent": "ha-reistijd-afspraken (https://github.com/sanderabbink/ha-reistijd-afspraken)"}
BRON = "Autobahn"
MAX_WEGEN = 12
TZ = ZoneInfo("Europe/Berlin")

# Ruim vak om Duitsland; wat daarbuiten ligt, vragen we niet op.
_DUITSLAND = (47.2, 55.1, 5.85, 15.05)  # zuid, noord, west, oost
_SNELWEG = re.compile(r"^A\d{1,3}$")
_EINDE = re.compile(r"Ende:\s*(\d{2})\.(\d{2})\.(\d{2})\s*um\s*(\d{1,2}):(\d{2})")

# abnormalTrafficType → tekst, niveau, icoon
VERKEER: dict[str, tuple[str, int, str]] = {
    "STATIONARY_TRAFFIC": ("Stilstaand verkeer", 3, "mdi:car-multiple"),
    "QUEUING_TRAFFIC": ("File", 2, "mdi:car-multiple"),
    "SLOW_TRAFFIC": ("Langzaam verkeer", 1, "mdi:car-multiple"),
    "HEAVY_TRAFFIC": ("Druk verkeer", 1, "mdi:car-multiple"),
}


def snelwegen_in_duitsland(wegnummers: Sequence[tuple[int, str]], punten: Sequence[tuple[float, float]]) -> list[str]:
    """Snelwegen (A1, A3 …) waarvan een stuk route in het vak om Duitsland ligt."""
    zuid, noord, west, oost = _DUITSLAND
    uit: list[str] = []
    for i, weg in wegnummers:
        if not _SNELWEG.match(weg) or weg in uit or not 0 <= i < len(punten):
            continue
        lat, lon = punten[i]
        if zuid <= lat <= noord and west <= lon <= oost:
            uit.append(weg)
    return uit[:MAX_WEGEN]


def _lijn(item: dict[str, Any]) -> list[tuple[float, float]]:
    geo = item.get("geometry")
    if isinstance(geo, str):
        try:
            geo = ast.literal_eval(geo)  # voor het geval de dienst de lijn als tekst geeft
        except (ValueError, SyntaxError):
            geo = None
    coords = (geo or {}).get("coordinates") if isinstance(geo, dict) else None
    if coords and isinstance(coords[0], (list, tuple)):
        return [(round(float(c[1]), 5), round(float(c[0]), 5)) for c in coords if len(c) >= 2]
    punt = item.get("coordinate") or {}
    try:
        return [(round(float(punt["lat"]), 5), round(float(punt["long"]), 5))]
    except (KeyError, TypeError, ValueError):
        return []


def _tijd(tekst: str | None) -> float | None:
    if not tekst:
        return None
    try:
        return datetime.fromisoformat(tekst.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _einde(beschrijving: Sequence[str]) -> float | None:
    for regel in beschrijving:
        if m := _EINDE.search(regel or ""):
            d, mnd, j, u, mi = (int(x) for x in m.groups())
            return datetime(2000 + j, mnd, d, u, mi, tzinfo=TZ).timestamp()
    return None


def _plek(item: dict[str, Any]) -> str:
    """'A3 | Isarblick - Manzing' → 'A3 Isarblick – Manzing'."""
    titel = " ".join(str(item.get("title") or "").split())
    return titel.replace(" | ", " ").replace(" - ", " – ")


def lees(data: Any, dienst: str, weg: str) -> list[dict[str, Any]]:
    """Antwoord van één dienst → meldingen in de vorm van `meldingen.op_route`."""
    lijst = (data or {}).get(dienst) if isinstance(data, dict) else None
    uit: list[dict[str, Any]] = []
    for item in lijst or []:
        if not isinstance(item, dict):
            continue
        soort = str(item.get("display_type") or "")
        if soort == "CLOSURE_ENTRY_EXIT":
            continue  # afgesloten op- of afrit: ligt zelden op je route en zit vaak vlak naast een knooppunt
        lijn = _lijn(item)
        if not lijn:
            continue
        vertraging = 0
        try:
            vertraging = int(float(item.get("delayTimeValue") or 0))
        except ValueError:
            vertraging = 0
        if dienst == "warning":
            tekst, niveau, icoon = VERKEER.get(
                str(item.get("abnormalTrafficType") or ""), ("Waarschuwing", 1, "mdi:alert")
            )
            if vertraging >= 15:
                niveau = 3
            werk = False
        elif dienst == "roadworks":
            tekst, niveau, icoon, werk = "Wegwerkzaamheden", 1, "mdi:cone", True
            if str(item.get("isBlocked")).lower() == "true":
                tekst, niveau, icoon = "Afgesloten (wegwerkzaamheden)", 3, "mdi:cancel"
        else:
            tekst, niveau, icoon, werk = "Afgesloten", 3, "mdi:cancel", False
        beschrijving = [str(r) for r in item.get("description") or []]
        uit.append(
            {
                "id": f"ab-{item.get('identifier') or len(uit)}",
                "bron": BRON,
                "tekst": f"{tekst} · {_plek(item)}" if _plek(item) else tekst,
                "niveau": niveau,
                "icoon": icoon,
                "werk": werk,
                "begin": _tijd(item.get("startTimestamp")),
                "eind": _einde(beschrijving),
                "lijn": lijn,
                "vertraging": vertraging,
                "weg": weg,
                # Officiële werkzaamheden en afsluitingen winnen van TomTom bij een dubbele. Een file
                # van nu heeft geen eindtijd: die telt (net als bij TomTom) alleen voor een rit
                # binnen 2 uur.
                "voorkeur": dienst != "warning",
            }
        )
    return uit


async def haal_weg(sessie: aiohttp.ClientSession, weg: str, timeout: float = 20) -> list[dict[str, Any]]:
    """Alle meldingen van één snelweg; een dienst die niet antwoordt, slaan we over."""

    async def een(dienst: str) -> list[dict[str, Any]]:
        try:
            async with sessie.get(
                URL.format(weg=weg, dienst=dienst), headers=KOP, timeout=aiohttp.ClientTimeout(total=timeout)
            ) as resp:
                if resp.status >= 400:
                    return []
                return lees(await resp.json(content_type=None), dienst, weg)
        except (TimeoutError, aiohttp.ClientError, ValueError) as err:
            _LOGGER.debug("Autobahn %s/%s niet op te halen: %s", weg, dienst, err)
            return []

    delen = await asyncio.gather(*(een(d) for d in DIENSTEN))
    return [m for deel in delen for m in deel]
