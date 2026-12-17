"""Meldingen op Vlaamse wegen via de open DATEX II-feed van het Verkeerscentrum Vlaanderen (zonder sleutel).

Files, ongevallen, wegwerkzaamheden en afsluitingen op de snelwegen en een deel van de gewestwegen.
Ze krijgen dezelfde vorm als de NDW-meldingen, zodat `meldingen.op_route` ze op de route zet. De
feed geeft plaatsen in Belgische coördinaten (Lambert 72); die rekenen we om naar GPS (WGS84).
"""

from __future__ import annotations

import io
import logging
import math
from collections.abc import Sequence
from datetime import datetime
from typing import Any
from xml.etree.ElementTree import Element, ParseError, iterparse

import aiohttp

_LOGGER = logging.getLogger(__name__)

URL = "https://www.verkeerscentrum.be/uitwisseling/datex2v3full"
KOP = {"User-Agent": "ha-reistijd-afspraken (https://github.com/sanderabbink/ha-reistijd-afspraken)"}
BRON = "Verkeerscentrum"

# Grove omtrek van Vlaanderen met Brussel (lat, lon). Alleen als de route hierdoor gaat, halen we de feed op.
_VLAANDEREN = (
    (51.10, 2.54),
    (51.37, 3.37),
    (51.27, 3.80),
    (51.33, 4.25),
    (51.50, 4.40),
    (51.45, 4.85),
    (51.50, 5.05),
    (51.30, 5.25),
    (51.27, 5.55),
    (51.15, 5.85),
    (51.00, 5.77),
    (50.75, 5.70),
    (50.73, 5.20),
    (50.70, 4.60),
    (50.68, 4.00),
    (50.73, 3.50),
    (50.70, 3.10),
    (50.78, 2.85),
    (50.85, 2.60),
)


def in_vlaanderen(lat: float, lon: float) -> bool:
    """Ligt het punt (grofweg) in Vlaanderen of Brussel? Straal-test op de omtrek hierboven."""
    binnen = False
    n = len(_VLAANDEREN)
    for i in range(n):
        (y1, x1), (y2, x2) = _VLAANDEREN[i], _VLAANDEREN[(i + 1) % n]
        if (y1 > lat) != (y2 > lat) and lon < x1 + (lat - y1) * (x2 - x1) / (y2 - y1):
            binnen = not binnen
    return binnen


def route_door_vlaanderen(punten: Sequence[tuple[float, float]]) -> bool:
    # Elk tiende punt is genoeg: een route ligt nooit maar een paar meter in Vlaanderen.
    return any(in_vlaanderen(lat, lon) for lat, lon in punten[::10] or punten)


# --- Lambert 72 (EPSG:31370) → WGS84 -------------------------------------------------------------

_A1, _F1 = 6378388.0, 1 / 297.0  # Internationaal 1924 (BD72)
_E1 = 2 * _F1 - _F1 * _F1
_A2, _F2 = 6378137.0, 1 / 298.257223563  # WGS84
_E2 = 2 * _F2 - _F2 * _F2


def _m(p: float) -> float:
    return math.cos(p) / math.sqrt(1 - _E1 * math.sin(p) ** 2)


def _t(p: float) -> float:
    e = math.sqrt(_E1)
    return math.tan(math.pi / 4 - p / 2) / ((1 - e * math.sin(p)) / (1 + e * math.sin(p))) ** (e / 2)


_P1 = math.radians(51 + 10 / 60 + 0.00204 / 3600)
_P2 = math.radians(49 + 50 / 60 + 0.00204 / 3600)
_L0 = math.radians(4 + 22 / 60 + 2.952 / 3600)
_X0, _Y0 = 150000.013, 5400088.438
_N = (math.log(_m(_P1)) - math.log(_m(_P2))) / (math.log(_t(_P1)) - math.log(_t(_P2)))
_FF = _m(_P1) / (_N * _t(_P1) ** _N)
# BD72 → WGS84 (EPSG:15929), zeven parameters, rotaties in boogseconden.
_TX, _TY, _TZ = -106.8686, 52.2978, -103.7239
_S = math.radians(1 / 3600)
_RX, _RY, _RZ = 0.3366 * _S, -0.457 * _S, 1.8422 * _S
_K = 1 - 1.2747e-6


def lambert72(x: float, y: float) -> tuple[float, float]:
    """Belgische Lambert 72-coördinaten (meters) → (lat, lon) in WGS84, op centimeters nauwkeurig."""
    e = math.sqrt(_E1)
    dx, dy = x - _X0, -(y - _Y0)
    r = math.copysign(math.hypot(dx, dy), _N)
    tt = (r / (_A1 * _FF)) ** (1 / _N)
    lon = math.atan2(dx, dy) / _N + _L0
    lat = math.pi / 2 - 2 * math.atan(tt)
    for _ in range(6):
        lat = math.pi / 2 - 2 * math.atan(tt * ((1 - e * math.sin(lat)) / (1 + e * math.sin(lat))) ** (e / 2))
    # BD72-ellipsoïde → geocentrisch → verschuiven en draaien → WGS84.
    nn = _A1 / math.sqrt(1 - _E1 * math.sin(lat) ** 2)
    gx = nn * math.cos(lat) * math.cos(lon)
    gy = nn * math.cos(lat) * math.sin(lon)
    gz = nn * (1 - _E1) * math.sin(lat)
    x2 = _TX + _K * (gx - _RZ * gy + _RY * gz)
    y2 = _TY + _K * (_RZ * gx + gy - _RX * gz)
    z2 = _TZ + _K * (-_RY * gx + _RX * gy + gz)
    lon2 = math.atan2(y2, x2)
    p = math.hypot(x2, y2)
    lat2 = math.atan2(z2, p * (1 - _E2))
    for _ in range(5):
        n2 = _A2 / math.sqrt(1 - _E2 * math.sin(lat2) ** 2)
        lat2 = math.atan2(z2 + _E2 * n2 * math.sin(lat2), p)
    return math.degrees(lat2), math.degrees(lon2)


# --- De feed lezen ---------------------------------------------------------------------------------

# soort → tekst, niveau, icoon, werk
VERKEER: dict[str, tuple[str, int, str]] = {
    "stationaryTraffic": ("Stilstaand verkeer", 3, "mdi:car-multiple"),
    "queuingTraffic": ("File", 2, "mdi:car-multiple"),
    "slowTraffic": ("Langzaam verkeer", 1, "mdi:car-multiple"),
    "heavyTraffic": ("Druk verkeer", 1, "mdi:car-multiple"),
}
AFSLUITING: dict[str, tuple[str, int]] = {
    "roadClosed": ("Afgesloten", 3),
    "carriagewayClosures": ("Rijbaan afgesloten", 3),
    "laneClosures": ("Rijstrook dicht", 1),
    "narrowLanes": ("Versmalde rijstroken", 1),
    "newRoadworksLayout": ("Gewijzigde rijstroken", 1),
    "doNotUseSpecifiedLanesOrCarriageways": ("Rijstrook dicht", 1),
    "singleAlternateLineTraffic": ("Om en om verkeer", 2),
    "contraflow": ("Verkeer op de andere rijbaan", 1),
}


def _naam(el: Element) -> str:
    return el.tag.rsplit("}", 1)[-1]


def _kind(el: Element, naam: str) -> Element | None:
    return next((c for c in el.iter() if _naam(c) == naam), None)


def _tekst(el: Element, naam: str) -> str | None:
    c = _kind(el, naam)
    return (c.text or "").strip() or None if c is not None else None


def _tijd(tekst: str | None) -> float | None:
    if not tekst:
        return None
    try:
        return datetime.fromisoformat(tekst.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _lijn(rec: Element) -> list[tuple[float, float]]:
    """De plaats van een melding als lijn in de rijrichting (of één punt)."""
    pos = _tekst(rec, "posList")
    if pos:
        getallen = [float(v) for v in pos.split()]
        # De feed tekent een melding vanaf de kop (waar de file eindigt) terug naar achteren: tegen
        # de rijrichting in. Omdraaien, want `op_route` verwacht de lijn in de rijrichting.
        paren = list(zip(getallen[::2], getallen[1::2], strict=False))[::-1]
    else:
        # Punt: de feed zet de Lambert-coördinaten in 'latitude' (y) en 'longitude' (x).
        y, x = _tekst(rec, "latitude"), _tekst(rec, "longitude")
        if not (y and x):
            return []
        paren = [(float(x), float(y))]
    uit = []
    for x, y in paren:
        lat, lon = lambert72(x, y)
        uit.append((round(lat, 5), round(lon, 5)))
    return uit


def _soort(rec: Element) -> str:
    return next((v.rsplit(":", 1)[-1] for k, v in rec.attrib.items() if k.endswith("}type")), "")


def _record(rec: Element) -> tuple[str, int, str, bool, bool] | None:
    """tekst, niveau, icoon, werk, voorkeur — of None voor wat niet op de kaart hoeft."""
    soort = _soort(rec)
    if soort == "AbnormalTraffic":
        tekst, niveau, icoon = VERKEER.get(_tekst(rec, "abnormalTrafficType") or "", ("Verkeershinder", 1, "mdi:alert"))
        lengte = _tekst(rec, "queueLength")
        if lengte and lengte.isdigit() and int(lengte) >= 100:
            km = int(lengte) / 1000
            tekst += f" · {km:.1f} km".replace(".", ",")
            if int(lengte) >= 5000:
                niveau = 3
        return tekst, niveau, icoon, False, False
    if soort == "Accident":
        return "Ongeval", 2, "mdi:car-emergency", False, False
    if soort == "MaintenanceWorks":
        return "Wegwerkzaamheden", 1, "mdi:cone", True, True
    if soort == "RoadOrCarriagewayOrLaneManagement":
        tekst, niveau = AFSLUITING.get(
            _tekst(rec, "roadOrCarriagewayOrLaneManagementType") or "", ("Wegwerkzaamheden", 1)
        )
        dicht = _tekst(rec, "numberOfLanesRestricted")
        if niveau == 1 and dicht and dicht.isdigit() and int(dicht) > 1:
            tekst = f"{dicht} rijstroken dicht"
        icoon = "mdi:cancel" if niveau == 3 else "mdi:cone"
        return tekst, niveau, icoon, True, True
    if soort == "GeneralNetworkManagement" and _tekst(rec, "generalNetworkManagementType") == "temporaryTrafficLights":
        return "Tijdelijke verkeerslichten", 1, "mdi:traffic-light", True, True
    if soort == "ReroutingManagement":
        return "Omleiding", 1, "mdi:sign-direction", True, True
    return None


def lees(xml: bytes) -> list[dict[str, Any]]:
    """De hele feed → meldingen in de vorm van `meldingen.op_route`. Eén per plek per situatie."""
    uit: list[dict[str, Any]] = []
    try:
        for _, el in iterparse(io.BytesIO(xml), events=("end",)):
            if _naam(el) != "situation":
                continue
            per_plek: dict[tuple[float, float], dict[str, Any]] = {}
            for rec in (c for c in el if _naam(c) == "situationRecord"):
                if _tekst(rec, "validityStatus") == "suspended":
                    continue
                wat = _record(rec)
                lijn = _lijn(rec) if wat else []
                if not wat or not lijn:
                    continue
                tekst, niveau, icoon, werk, voorkeur = wat
                oud = per_plek.get(lijn[0])
                # Meer records op dezelfde plek (werk + rijstrook dicht): de ernstigste telt.
                if oud and (oud["niveau"], not oud["werk"]) >= (niveau, not werk):
                    continue
                per_plek[lijn[0]] = {
                    "id": f"vl-{rec.get('id') or len(uit)}",
                    "bron": BRON,
                    "tekst": tekst,
                    "niveau": niveau,
                    "icoon": icoon,
                    "werk": werk,
                    "begin": _tijd(_tekst(rec, "overallStartTime")),
                    "eind": _tijd(_tekst(rec, "overallEndTime")),
                    "lijn": lijn,
                    "vertraging": 0,
                    # Officiële werkzaamheden en afsluitingen winnen van TomTom bij een dubbele.
                    "voorkeur": voorkeur,
                }
            uit.extend(per_plek.values())
            el.clear()
    except (ParseError, ValueError) as err:
        _LOGGER.debug("Verkeerscentrum-feed onleesbaar: %s", err)
    return uit


async def haal(sessie: aiohttp.ClientSession, timeout: float = 30) -> bytes | None:
    """De ruwe feed (± 1 MB); None als hij niet bereikbaar is."""
    try:
        async with sessie.get(URL, headers=KOP, timeout=aiohttp.ClientTimeout(total=timeout)) as resp:
            if resp.status >= 400:
                _LOGGER.debug("Verkeerscentrum gaf HTTP %s", resp.status)
                return None
            return await resp.read()
    except (TimeoutError, aiohttp.ClientError) as err:
        _LOGGER.debug("Verkeerscentrum niet bereikbaar: %s", err)
        return None
