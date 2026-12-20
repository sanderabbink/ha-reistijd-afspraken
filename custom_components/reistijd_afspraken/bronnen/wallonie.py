"""Meldingen op Waalse wegen via Trafiroutes, het verkeerscentrum van de Waalse overheid (SPW/Sofico).

De officiële DATEX II-feed van Wallonië werkt alleen met een account. De openbare kaart van
Trafiroutes (https://trafiroutes.wallonie.be) haalt de meldingen van nu op uit twee lijsten zonder
sleutel: werk (rijstroken dicht, afsluitingen) en incidenten (files, ongevallen, gladheid, slecht
wegdek). Die lezen we hier, op de snelwegen en N-wegen. Elke melding is één punt in Belgische
coördinaten (Lambert 72), zonder begin- en eindtijd: ze gelden nu, en staan dus (net als een file
van nu) alleen op de kaart bij een rit binnen 2 uur.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Sequence
from typing import Any

import aiohttp

from .vlaanderen import in_vlaanderen, lambert72

_LOGGER = logging.getLogger(__name__)

URL = "https://trafiroutes.wallonie.be/trafiroutes/Rest/api/viewer/event/EVENEMENT_REEL_{soort}/FR/"
SOORTEN = ("CHANTIER", "INCIDENT")
KOP = {"User-Agent": "ha-reistijd-afspraken (https://github.com/sanderabbink/ha-reistijd-afspraken)"}
BRON = "Trafiroutes"


def in_wallonie(lat: float, lon: float) -> bool:
    """Ligt het punt (grofweg) in Wallonië? Het zuiden van België, zonder Vlaanderen en Brussel.

    Het kader pakt ook een randje Frankrijk, Luxemburg en Duitsland mee; dan halen we de lijst
    voor niets op, maar `op_route` zet er toch alleen meldingen op de route uit.
    """
    return 49.45 <= lat <= 50.83 and 2.80 <= lon <= 6.45 and not in_vlaanderen(lat, lon)


def route_door_wallonie(punten: Sequence[tuple[float, float]]) -> bool:
    return any(in_wallonie(lat, lon) for lat, lon in punten[::10] or punten)


# Soort (Franse omschrijving, kleine letters) → tekst, niveau, icoon. De eerste die past, telt.
_INCIDENT: tuple[tuple[str, tuple[str, int, str]], ...] = (
    ("accident", ("Ongeval", 2, "mdi:car-emergency")),
    ("bouchon", ("File", 2, "mdi:car-multiple")),
    ("ralenti", ("Langzaam verkeer", 1, "mdi:car-multiple")),
    ("fermeture", ("Afgesloten", 3, "mdi:cancel")),
    ("fermé", ("Afgesloten", 3, "mdi:cancel")),
    ("neige", ("Sneeuw op de weg", 2, "mdi:snowflake-alert")),
    ("verglas", ("Gladheid", 2, "mdi:snowflake-alert")),
    ("inondation", ("Water op de weg", 2, "mdi:alert")),
    ("brouillard", ("Mist", 1, "mdi:weather-fog")),
    ("panne", ("Pechgeval", 1, "mdi:car-wrench")),
    ("piéton", ("Voetganger op de weg", 2, "mdi:alert")),
    ("animal", ("Dier op de weg", 2, "mdi:alert")),
    ("objet", ("Obstakel op de weg", 2, "mdi:alert")),
    ("obstacle", ("Obstakel op de weg", 2, "mdi:alert")),
    ("dégradation", ("Wegdek beschadigd", 1, "mdi:alert")),
    ("restriction", ("Verkeersbeperking", 1, "mdi:alert")),
)
_WERK: tuple[tuple[str, tuple[str, int, str]], ...] = (
    ("fermeture de voie", ("Rijstrook dicht", 1, "mdi:cone")),
    ("fermeture", ("Afgesloten", 3, "mdi:cancel")),
    ("rétrécissement", ("Versmalde rijstroken", 1, "mdi:cone")),
    ("basculement", ("Verkeer op de andere rijbaan", 1, "mdi:cone")),
)
# "… sur la E25 (A602) à Chênée vers LONCIN" → weg E25, plaats Chênée.
_PLEK = re.compile(r"\bsur la (\S+)(?: \([^)]*\))? à (.+?)(?:\s+(?:vers|dans|sens)\b.*)?$")


def _wat(soort: str, type_: str, symbool: str) -> tuple[str, int, str]:
    t = type_.strip().lower()
    lijst, anders = (_WERK, ("Wegwerkzaamheden", 1, "mdi:cone")) if soort == "CHANTIER" else (_INCIDENT, None)
    tekst, niveau, icoon = next(
        (w for sleutel, w in lijst if sleutel in t), anders or ("Verkeershinder", 1, "mdi:alert")
    )
    # Trafiroutes geeft zelf een niveau mee (CHANIV1…3, INCNIV1…3): het hoogste telt.
    if symbool[-1:].isdigit():
        niveau = min(3, max(niveau, int(symbool[-1])))
    return tekst, niveau, "mdi:cancel" if niveau == 3 and icoon == "mdi:cone" else icoon


def lees(lijsten: dict[str, Any]) -> list[dict[str, Any]]:
    """De lijsten per soort (zoals de kaart van Trafiroutes ze geeft) → meldingen voor `op_route`."""
    uit: list[dict[str, Any]] = []
    gezien: set[str] = set()
    for soort, lijst in lijsten.items():
        if not isinstance(lijst, list):
            continue
        for e in lijst:
            try:
                x, y = float(e["x"]), float(e["y"])
            except (KeyError, TypeError, ValueError):
                continue
            sleutel = str(e.get("idEvenement") or e.get("id") or len(uit))
            if sleutel in gezien:
                continue
            gezien.add(sleutel)
            tekst, niveau, icoon = _wat(
                soort, str(e.get("libelleTypeEvtTrf") or ""), str(e.get("nameSymboleEvt") or "")
            )
            if m := _PLEK.search(str(e.get("evtTitle") or "").strip()):
                tekst += f" · {m.group(1)} {m.group(2).strip()}"
            lat, lon = lambert72(x, y)
            uit.append(
                {
                    "id": f"wa-{sleutel}",
                    "bron": BRON,
                    "tekst": tekst,
                    "niveau": niveau,
                    "icoon": icoon,
                    "werk": soort == "CHANTIER",
                    # Geen tijden: de melding geldt nu (alleen voor een rit binnen 2 uur).
                    "begin": None,
                    "eind": None,
                    "lijn": [(round(lat, 5), round(lon, 5))],
                    "vertraging": 0,
                    "voorkeur": False,
                }
            )
    return uit


async def haal(sessie: aiohttp.ClientSession, timeout: float = 30) -> dict[str, Any] | None:
    """Beide lijsten (samen ± 30 kB); None als Trafiroutes niet bereikbaar is."""
    uit: dict[str, Any] = {}
    for soort in SOORTEN:
        try:
            async with sessie.get(
                URL.format(soort=soort), headers=KOP, timeout=aiohttp.ClientTimeout(total=timeout)
            ) as resp:
                if resp.status >= 400:
                    _LOGGER.debug("Trafiroutes gaf HTTP %s voor %s", resp.status, soort)
                    return None
                uit[soort] = json.loads(await resp.read())
        except (TimeoutError, aiohttp.ClientError, ValueError) as err:
            _LOGGER.debug("Trafiroutes niet bereikbaar: %s", err)
            return None
    return uit
