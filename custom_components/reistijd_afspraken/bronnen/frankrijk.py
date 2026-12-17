"""Meldingen op Franse rijkswegen via de open DATEX II-feed van Bison Futé (zonder sleutel).

Alleen het net van de staat (DIR): N-wegen en snelwegen zonder tol, zoals de A31, A20, A75 en de
snelwegen rond Parijs. De tolsnelwegen delen hun meldingen niet openlijk. De feed geeft
wegwerkzaamheden, afsluitingen, ongevallen, obstakels en gladheid (geen files) en wordt eens per
uur bijgewerkt. De meldingen krijgen dezelfde vorm als de NDW-meldingen, zodat
`meldingen.op_route` ze op de route zet.
"""

from __future__ import annotations

import io
import logging
import re
from collections.abc import Sequence
from datetime import datetime
from typing import Any
from xml.etree.ElementTree import Element, ParseError, iterparse

import aiohttp

_LOGGER = logging.getLogger(__name__)

URL = "http://tipi.bison-fute.gouv.fr/bison-fute-ouvert/publicationsDIR/Evenementiel-DIR/grt/RRN/content.xml"
KOP = {"User-Agent": "ha-reistijd-afspraken (https://github.com/sanderabbink/ha-reistijd-afspraken)"}
BRON = "Bison Futé"

# Grove omtrek van Frankrijk zonder Corsica (lat, lon). Alleen als de route hierdoor gaat, halen we de feed op.
_FRANKRIJK = (
    (51.09, 2.54),
    (50.80, 2.90),
    (50.70, 3.20),
    (50.50, 3.65),
    (50.30, 4.05),
    (49.95, 4.20),
    (50.15, 4.85),
    (49.80, 4.90),
    (49.55, 5.80),
    (49.50, 6.30),
    (49.15, 6.75),
    (48.95, 8.20),
    (48.55, 7.80),
    (47.60, 7.55),
    (47.45, 7.00),
    (46.95, 6.45),
    (46.40, 6.05),
    (46.45, 6.80),
    (46.10, 6.95),
    (45.90, 7.05),
    (45.60, 7.00),
    (45.15, 6.65),
    (44.85, 7.00),
    (44.25, 7.65),
    (43.78, 7.53),
    (43.20, 6.70),
    (43.00, 5.50),
    (43.40, 4.50),
    (43.10, 3.20),
    (42.45, 3.20),
    (42.45, 1.70),
    (42.65, 0.70),
    (42.80, -0.40),
    (43.05, -1.40),
    (43.35, -1.80),
    (44.50, -1.30),
    (45.70, -1.30),
    (46.30, -1.90),
    (47.10, -2.60),
    (47.60, -3.20),
    (47.80, -4.50),
    (48.50, -4.90),
    (48.80, -3.20),
    (48.65, -1.60),
    (49.75, -1.95),
    (49.40, 0.10),
    (50.10, 1.40),
    (50.95, 1.60),
)


def in_frankrijk(lat: float, lon: float) -> bool:
    """Ligt het punt (grofweg) in Frankrijk? Straal-test op de omtrek hierboven."""
    binnen = False
    n = len(_FRANKRIJK)
    for i in range(n):
        (y1, x1), (y2, x2) = _FRANKRIJK[i], _FRANKRIJK[(i + 1) % n]
        if (y1 > lat) != (y2 > lat) and lon < x1 + (lat - y1) * (x2 - x1) / (y2 - y1):
            binnen = not binnen
    return binnen


def route_door_frankrijk(punten: Sequence[tuple[float, float]]) -> bool:
    return any(in_frankrijk(lat, lon) for lat, lon in punten[::10] or punten)


# soort van de melding → (tekst, niveau, icoon, werk); None = niet op de kaart
_ONDERHOUD = {
    "grassCuttingWork": "Maaiwerkzaamheden",
    "repairWork": "Reparatiewerk",
}
_BEHEER: dict[str, tuple[str, int] | None] = {
    "roadClosed": ("Afgesloten", 3),
    "closedPermanentlyForTheWinter": ("Afgesloten (winter)", 3),
    "carriagewayClosures": ("Rijbaan afgesloten", 3),
    "laneClosures": ("Rijstrook dicht", 1),
    "narrowLanes": ("Versmalde rijstroken", 1),
    "singleAlternateLineTraffic": ("Om en om verkeer", 2),
    "contraflow": ("Verkeer op de andere rijbaan", 1),
    "weightRestrictionInOperation": None,
}
_HINDER = {
    "Accident": ("Ongeval", 2, "mdi:car-emergency"),
    "VehicleObstruction": ("Pechgeval", 1, "mdi:car-wrench"),
    "GeneralObstruction": ("Obstakel op de weg", 2, "mdi:alert"),
    "EnvironmentalObstruction": ("Obstakel op de weg", 2, "mdi:alert"),
    "InfrastructureDamageObstruction": ("Wegdek beschadigd", 1, "mdi:alert"),
}
_WEER = {
    "snowOnTheRoad": "Sneeuw op de weg",
    "iceOnTheRoad": "IJzel op de weg",
    "blackIce": "Gladheid",
    "freezingRain": "IJzel",
    "slipperyRoad": "Gladheid",
    "floodingOnRoad": "Water op de weg",
}
# Windrichting → kompaskoers (0 = noord); voor punten, zodat alleen jouw rijrichting telt.
_KOERS = {"northBound": 0, "eastBound": 90, "southBound": 180, "westBound": 270}


def _naam(el: Element) -> str:
    return el.tag.rsplit("}", 1)[-1]


def _kind(el: Element, naam: str) -> Element | None:
    return next((c for c in el.iter() if _naam(c) == naam), None)


def _tekst(el: Element | None, naam: str) -> str | None:
    c = _kind(el, naam) if el is not None else None
    return (c.text or "").strip() or None if c is not None else None


def _soort(rec: Element) -> str:
    return next((v.rsplit(":", 1)[-1] for k, v in rec.attrib.items() if k.endswith("}type")), "")


def _tijd(tekst: str | None) -> float | None:
    if not tekst:
        return None
    try:
        return datetime.fromisoformat(tekst.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _wegnummer(tekst: str | None) -> str | None:
    """'N0024' → 'N24', 'A0031' → 'A31'."""
    if m := re.fullmatch(r"([A-Z]+)0*(\d+\w*)", tekst or ""):
        return m.group(1) + m.group(2)
    return None


def _punt(el: Element | None) -> tuple[tuple[float, float] | None, str | None]:
    """(lat, lon) en de plaatsnaam van een TPEG-punt."""
    if el is None:
        return None, None
    try:
        p = (round(float(_tekst(el, "latitude") or ""), 5), round(float(_tekst(el, "longitude") or ""), 5))
    except ValueError:
        return None, None
    plaats = None
    for naam in (c for c in el.iter() if _naam(c) == "name"):
        if _tekst(naam, "tpegOtherPointDescriptorType") == "townName":
            plaats = _tekst(naam, "value")
    return p, plaats


def _plek(rec: Element) -> tuple[list[tuple[float, float]], str | None, int | None, str]:
    """Lijn in de rijrichting (of één punt), kompaskoers, richting en een korte omschrijving."""
    richting = _tekst(rec, "tpegDirection") or ""
    weg = _wegnummer(_tekst(rec, "roadNumber"))
    lin = _kind(rec, "tpegLinearLocation")
    if lin is not None:
        van, vnaam = _punt(next((c for c in lin if _naam(c) == "from"), None))
        tot, tnaam = _punt(next((c for c in lin if _naam(c) == "to"), None))
        lijn = [p for p in (van, tot) if p]
        namen = " – ".join(dict.fromkeys(n for n in (vnaam, tnaam) if n))
        return lijn, " ".join(x for x in (weg, namen) if x) or None, None, richting
    pt = _kind(rec, "tpegPointLocation")
    p, naam = _punt(pt)
    return ([p] if p else []), " ".join(x for x in (weg, naam) if x) or None, _KOERS.get(richting), richting


def _wat(rec: Element) -> tuple[str, int, str, bool, bool] | None:
    """tekst, niveau, icoon, werk, voorkeur — of None voor wat niet op de kaart hoeft."""
    soort = _soort(rec)
    if soort in ("MaintenanceWorks", "ConstructionWorks"):
        tekst = _ONDERHOUD.get(_tekst(rec, "roadMaintenanceType") or "", "Wegwerkzaamheden")
        return tekst, 1, "mdi:cone", True, True
    if soort == "RoadOrCarriagewayOrLaneManagement":
        wat = _BEHEER.get(_tekst(rec, "roadOrCarriagewayOrLaneManagementType") or "", ("Wegwerkzaamheden", 1))
        if wat is None:
            return None
        tekst, niveau = wat
        return tekst, niveau, "mdi:cancel" if niveau == 3 else "mdi:cone", True, True
    if soort in _HINDER:
        tekst, niveau, icoon = _HINDER[soort]
        return tekst, niveau, icoon, False, False
    if soort == "WeatherRelatedRoadConditions":
        tekst = _WEER.get(_tekst(rec, "weatherRelatedRoadConditionType") or "", "Gladheid")
        return tekst, 2, "mdi:snowflake-alert", False, False  # weer van nu: alleen voor een rit binnen 2 uur
    if soort == "ReroutingManagement" and _tekst(rec, "reroutingManagementType") == "followLocalDiversion":
        return "Omleiding", 1, "mdi:sign-direction", True, True
    # Snelheidsbeperking, afgesloten op- of afrit, gesloten tankstation, overige: niet op de kaart.
    return None


def lees(xml: bytes) -> list[dict[str, Any]]:
    """De hele feed → meldingen in de vorm van `meldingen.op_route`."""
    uit: list[dict[str, Any]] = []
    try:
        for _, el in iterparse(io.BytesIO(xml), events=("end",)):
            if _naam(el) != "situationRecord":
                continue
            wat = _wat(el) if _tekst(el, "validityStatus") != "suspended" else None
            lijn, omschrijving, koers, richting = _plek(el) if wat else ([], None, None, "")
            if wat and lijn:
                tekst, niveau, icoon, werk, voorkeur = wat
                basis = {
                    "id": f"bf-{el.get('id') or len(uit)}",
                    "bron": BRON,
                    "tekst": f"{tekst} · {omschrijving}" if omschrijving else tekst,
                    "niveau": niveau,
                    "icoon": icoon,
                    "werk": werk,
                    "begin": _tijd(_tekst(el, "overallStartTime")),
                    "eind": _tijd(_tekst(el, "overallEndTime")),
                    "lijn": lijn,
                    "koers": koers,
                    "vertraging": 0,
                    "weg": _wegnummer(_tekst(el, "roadNumber")),
                    # Officiële werkzaamheden en afsluitingen winnen van TomTom bij een dubbele.
                    "voorkeur": voorkeur,
                }
                uit.append(basis)
                if richting == "bothWays" and len(lijn) > 1:
                    # Geldt in beide richtingen: ook de omgekeerde lijn, anders valt één kant weg.
                    uit.append({**basis, "id": basis["id"] + "-t", "lijn": lijn[::-1]})
            el.clear()
    except (ParseError, ValueError) as err:
        _LOGGER.debug("Bison Futé-feed onleesbaar: %s", err)
    return uit


async def haal(sessie: aiohttp.ClientSession, timeout: float = 40) -> bytes | None:
    """De ruwe feed (± 1,5 MB); None als hij niet bereikbaar is."""
    try:
        async with sessie.get(URL, headers=KOP, timeout=aiohttp.ClientTimeout(total=timeout)) as resp:
            if resp.status >= 400:
                _LOGGER.debug("Bison Futé gaf HTTP %s", resp.status)
                return None
            return await resp.read()
    except (TimeoutError, aiohttp.ClientError) as err:
        _LOGGER.debug("Bison Futé niet bereikbaar: %s", err)
        return None
