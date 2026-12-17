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

# Grove omtrek van Duitsland (lat, lon), ruim aan de zeekant; wat daarbuiten ligt, vragen we niet op.
# Een vak was te ruim: de oostkant van Nederland (A1, A12, A18 …) viel er ook in.
_DUITSLAND = (
    (55.1, 8.3),
    (54.8, 9.5),
    (54.9, 10.2),
    (54.5, 11.3),
    (54.8, 13.6),
    (53.9, 14.3),
    (53.3, 14.45),
    (52.6, 14.65),
    (51.8, 14.75),
    (51.05, 15.05),
    (50.85, 14.8),
    (50.95, 14.25),
    (50.3, 12.15),
    (49.35, 12.65),
    (48.6, 13.85),
    (48.2, 13.0),
    (47.6, 13.05),
    (47.55, 12.2),
    (47.6, 10.5),
    (47.25, 10.2),
    (47.55, 9.55),
    (47.65, 8.6),
    (47.55, 7.55),
    (48.05, 7.6),
    (48.95, 8.2),
    (49.15, 6.75),
    (49.5, 6.35),
    (50.1, 6.15),
    (50.75, 6.02),
    (51.0, 5.98),
    (51.25, 6.2),
    (51.55, 6.22),
    (51.85, 5.98),
    (51.85, 6.7),
    (52.0, 6.85),
    (52.25, 7.05),
    (52.65, 7.05),
    (53.2, 7.2),
    (53.6, 7.05),
    (53.75, 6.9),
    (54.2, 7.5),
)


def in_duitsland(lat: float, lon: float) -> bool:
    """Ligt het punt (grofweg) in Duitsland? Straal-test op de omtrek hierboven."""
    binnen = False
    n = len(_DUITSLAND)
    for i in range(n):
        (y1, x1), (y2, x2) = _DUITSLAND[i], _DUITSLAND[(i + 1) % n]
        if (y1 > lat) != (y2 > lat) and lon < x1 + (lat - y1) * (x2 - x1) / (y2 - y1):
            binnen = not binnen
    return binnen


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
    """Snelwegen (A1, A3 …) waarvan een stuk route in Duitsland ligt."""
    uit: list[str] = []
    for i, weg in wegnummers:
        if not _SNELWEG.match(weg) or weg in uit or not 0 <= i < len(punten):
            continue
        lat, lon = punten[i]
        if in_duitsland(lat, lon):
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
