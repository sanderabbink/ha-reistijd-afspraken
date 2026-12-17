"""Wegwerkzaamheden, afsluitingen en andere meldingen langs de route.

Bronnen (open data van NDW, DATEX II versie 3):
- actueel_beeld: actuele situaties van Rijkswaterstaat, provincies en gemeenten;
- tijdelijke_verkeersmaatregelen_afsluitingen: de afsluitingen uit Melvin (ook gepland);
- planningsfeed_brugopeningen: geplande brugopeningen voor het komende etmaal (ook voor de fiets).
Daarnaast de TomTom-meldingen (Traffic Incident Details) in een vak rond de route.

Een melding komt op de kaart als hij op de route ligt (begin en eind binnen 40 m), in jouw
rijrichting, en geldt tussen vertrek en aankomst.
"""

from __future__ import annotations

import io
import logging
import math
from collections.abc import Iterable, Sequence
from datetime import datetime
from typing import Any
from xml.etree.ElementTree import iterparse

import aiohttp

_LOGGER = logging.getLogger(__name__)

NDW_URLS = {
    "actueel": "https://opendata.ndw.nu/actueel_beeld.xml.gz",
    "melvin": "https://opendata.ndw.nu/tijdelijke_verkeersmaatregelen_afsluitingen.xml.gz",
    "bruggen": "https://opendata.ndw.nu/planningsfeed_brugopeningen.xml.gz",
}
BRUG_ICOON = "mdi:bridge"
TOMTOM_URL = "https://api.tomtom.com/traffic/services/5/incidentDetails"
TOMTOM_VELDEN = (
    "{incidents{type,geometry{type,coordinates},properties{iconCategory,magnitudeOfDelay,"
    "events{description,code},startTime,endTime,from,to,length,delay,roadNumbers}}}"
)
TOMTOM_MAX_KM2 = 9500  # TomTom staat hooguit 10.000 km² per vraag toe

OP_ROUTE_M = 40
KORT_ZONDER_EIND_S = 7200  # melding van nu zonder eindtijd (pech, ongeluk): alleen bij een rit binnen 2 uur
DUBBEL_M = 300

XSI_TYPE = "{http://www.w3.org/2001/XMLSchema-instance}type"

# Soort maatregel (roadOrCarriagewayOrLaneManagementType e.d.) → tekst, niveau, icoon
MAATREGEL: dict[str, tuple[str, int, str]] = {
    "carriagewayClosures": ("Afgesloten", 3, "mdi:cancel"),
    "roadClosed": ("Afgesloten", 3, "mdi:cancel"),
    "laneClosures": ("Rijstrook dicht", 1, "mdi:cone"),
    "narrowLanes": ("Versmalde rijstroken", 1, "mdi:cone"),
    "contraflow": ("Verkeer via andere rijbaan", 1, "mdi:cone"),
    "lanesDeviated": ("Rijstroken verlegd", 1, "mdi:cone"),
    "stationaryTraffic": ("Stilstaand verkeer", 3, "mdi:car-multiple"),
    "queuingTraffic": ("File", 2, "mdi:car-multiple"),
    "slowTraffic": ("Langzaam verkeer", 1, "mdi:car-multiple"),
    "heavyTraffic": ("Druk verkeer", 1, "mdi:car-multiple"),
    "brokenDownVehicle": ("Pechgeval", 1, "mdi:car-emergency"),
    "bridgeSwingInOperation": ("Brug open", 2, "mdi:bridge"),
}
# Soort situatie (xsi:type) → tekst, niveau, icoon
SITUATIE: dict[str, tuple[str, int, str]] = {
    "MaintenanceWorks": ("Wegwerkzaamheden", 1, "mdi:cone"),
    "ConstructionWorks": ("Wegwerkzaamheden", 1, "mdi:cone"),
    "Accident": ("Ongeval", 2, "mdi:car-emergency"),
    "AbnormalTraffic": ("File", 2, "mdi:car-multiple"),
    "VehicleObstruction": ("Pechgeval", 1, "mdi:car-emergency"),
    "GeneralObstruction": ("Obstakel op de weg", 1, "mdi:alert"),
    "AnimalPresenceObstruction": ("Dieren op de weg", 1, "mdi:alert"),
    "SpeedManagement": ("Snelheidsbeperking", 1, "mdi:speedometer"),
    "PoorEnvironmentConditions": ("Slecht zicht of weer", 1, "mdi:weather-fog"),
    "WeatherRelatedRoadConditions": ("Gladheid of water op de weg", 1, "mdi:snowflake-alert"),
    "RoadOrCarriagewayOrLaneManagement": ("Verkeersmaatregel", 1, "mdi:cone"),
    "ReroutingManagement": ("Omleiding", 1, "mdi:sign-direction"),
}
# TomTom iconCategory → icoon
TT_ICOON = {
    1: "mdi:car-emergency",
    2: "mdi:weather-fog",
    3: "mdi:alert",
    5: "mdi:snowflake-alert",
    6: "mdi:car-multiple",
    7: "mdi:cone",
    8: "mdi:cancel",
    9: "mdi:cone",
    10: "mdi:weather-windy",
    11: "mdi:waves",
    14: "mdi:car-emergency",
}


def _naam(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _tijd(tekst: str | None) -> float | None:
    if not tekst:
        return None
    try:
        return datetime.fromisoformat(tekst.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def lees_situaties(data: bytes, bron: str) -> list[dict[str, Any]]:
    """Situatierecords uit een DATEX II-bestand (al uitgepakt)."""
    uit: list[dict[str, Any]] = []
    for _, el in iterparse(io.BytesIO(data), events=("end",)):
        if _naam(el.tag) != "situationRecord":
            continue
        soort = (el.get(XSI_TYPE) or "").split(":")[-1]
        m: dict[str, Any] = {"id": el.get("id"), "soort": soort, "bron": bron, "lijnen": [], "punt": None}
        lat = lon = None
        for sub in el.iter():
            n = _naam(sub.tag)
            t = (sub.text or "").strip()
            if n == "overallStartTime":
                m["begin"] = _tijd(t)
            elif n == "overallEndTime":
                m["eind"] = _tijd(t)
            elif n == "causeType":
                m["oorzaak"] = t
            elif (n.endswith("ManagementType") or n in ("abnormalTrafficType", "obstructionType")) and t:
                m.setdefault("maatregel", t)
            elif n == "numberOfOperationalLanes":
                m["open_stroken"] = t
            elif n == "posList" and t:
                getallen = [float(x) for x in t.split()]
                m["lijnen"].append(list(zip(getallen[0::2], getallen[1::2], strict=False)))
            elif n == "latitude" and t:
                lat = float(t)
            elif n == "longitude" and t:
                lon = float(t)
            elif n == "bearing" and t:
                m["koers"] = float(t)
        if lat is not None and lon is not None:
            m["punt"] = (lat, lon)
        if m["lijnen"] or m["punt"]:
            uit.append(_ndw_tekst(m))
        el.clear()
    return uit


def _ndw_tekst(m: dict[str, Any]) -> dict[str, Any]:
    tekst, niveau, icoon = MAATREGEL.get(m.get("maatregel", ""), SITUATIE.get(m["soort"], ("Melding", 1, "mdi:alert")))
    if m.get("open_stroken") == "0":
        tekst, niveau, icoon = "Afgesloten", 3, "mdi:cancel"
    if m.get("oorzaak") == "roadMaintenance":
        if tekst == "Verkeersmaatregel":
            tekst = "Wegwerkzaamheden"
        elif "werk" not in tekst.lower():
            tekst += ", wegwerkzaamheden"
    lijn = max(m["lijnen"], key=len) if m["lijnen"] else [m["punt"]]
    return {
        "id": m["id"],
        "bron": "Melvin" if m["bron"] == "melvin" else "NDW",
        "tekst": tekst,
        "niveau": niveau,
        "icoon": icoon,
        "werk": m.get("oorzaak") == "roadMaintenance" or icoon == "mdi:cone",
        **({"tekst": "Brug open (gepland)"} if m["bron"] == "bruggen" and icoon == BRUG_ICOON else {}),
        "begin": m.get("begin"),
        "eind": m.get("eind"),
        "lijn": [(round(a, 5), round(b, 5)) for a, b in lijn],
        "koers": m.get("koers") if len(lijn) == 1 else None,
        "voorkeur": True,  # officiële tijden: wint van TomTom bij een dubbele
    }


async def haal_ndw(sessie: aiohttp.ClientSession, soort: str, timeout: float = 60) -> bytes:
    """Een NDW-meldingenbestand ophalen (klein: ± 100-200 kB ingepakt); geeft de gz-bytes."""
    async with sessie.get(NDW_URLS[soort], timeout=aiohttp.ClientTimeout(total=timeout)) as resp:
        resp.raise_for_status()
        return await resp.read()


def lees_tomtom(data: Any) -> list[dict[str, Any]]:
    """TomTom Incident Details → zelfde vorm als de NDW-meldingen."""
    uit: list[dict[str, Any]] = []
    for x in (data or {}).get("incidents", []) or []:
        p = x.get("properties") or {}
        g = x.get("geometry") or {}
        cs = [g.get("coordinates")] if g.get("type") == "Point" else (g.get("coordinates") or [])
        lijn = [(round(float(c[1]), 5), round(float(c[0]), 5)) for c in cs if c and len(c) >= 2]
        if not lijn:
            continue
        teksten: list[str] = []
        for e in p.get("events") or []:
            if (d := e.get("description")) and d not in teksten:
                teksten.append(d)
        vt = round((p.get("delay") or 0) / 60)
        md = p.get("magnitudeOfDelay")
        cat = p.get("iconCategory")
        niveau = 3 if cat == 8 else md if md in (1, 2, 3) else 3 if vt >= 5 else 2 if vt > 0 else 1
        icoon = TT_ICOON.get(cat, "mdi:alert")
        uit.append(
            {
                "id": f"tt-{len(uit)}",
                "bron": "TomTom",
                "tekst": ", ".join(teksten) or "Melding",
                "niveau": niveau,
                "icoon": icoon,
                "werk": cat in (7, 9),
                "begin": _tijd(p.get("startTime")),
                "eind": _tijd(p.get("endTime")),
                "lijn": lijn,
                "vertraging": vt,
                "weg": (p.get("roadNumbers") or [""])[0],
                "voorkeur": False,
            }
        )
    return uit


def vak_rond(punten: Sequence[tuple[float, float]], marge: float = 0.01) -> tuple[float, float, float, float] | None:
    """(west, zuid, oost, noord) rond de route, of None als het vak te groot is voor TomTom."""
    if not punten:
        return None
    zuid = min(p[0] for p in punten) - marge
    noord = max(p[0] for p in punten) + marge
    west = min(p[1] for p in punten) - marge
    oost = max(p[1] for p in punten) + marge
    km2 = (oost - west) * 111.32 * math.cos(math.radians((zuid + noord) / 2)) * (noord - zuid) * 110.54
    return (west, zuid, oost, noord) if km2 < TOMTOM_MAX_KM2 else None


_GEEN_TRAFFIC_GEMELD = False


async def haal_tomtom(
    sessie: aiohttp.ClientSession,
    sleutel: str,
    vak: tuple[float, float, float, float],
    timeout: float = 15,
    *,
    taal: str = "nl-NL",
) -> list[dict[str, Any]]:
    params = {
        "key": sleutel,
        "bbox": ",".join(f"{x:.5f}" for x in vak),
        "fields": TOMTOM_VELDEN,
        "language": taal,
        "timeValidityFilter": "present,future",
    }
    try:
        async with sessie.get(TOMTOM_URL, params=params, timeout=aiohttp.ClientTimeout(total=timeout)) as resp:
            if resp.status in (401, 403):
                global _GEEN_TRAFFIC_GEMELD
                if not _GEEN_TRAFFIC_GEMELD:
                    _GEEN_TRAFFIC_GEMELD = True
                    _LOGGER.warning(
                        "TomTom weigert de meldingen (HTTP %s): zet de Traffic API aan voor je sleutel op "
                        "my.tomtom.com. Rijtijden werken wel; NDW-meldingen ook",
                        resp.status,
                    )
                return []
            if resp.status >= 400:
                return []
            return lees_tomtom(await resp.json(content_type=None))
    except (TimeoutError, aiohttp.ClientError):
        return []  # zonder `from err`: de fout bevat de URL met sleutel


# ---------- op de route ----------


class _Route:
    """Routepunten in meters, met een raster om snel het dichtstbijzijnde stukje te vinden."""

    CEL = 500.0

    def __init__(self, punten: Sequence[tuple[float, float]]) -> None:
        self.cos = math.cos(math.radians(punten[0][0])) if punten else 1.0
        self.xy = [self._xy(p) for p in punten]
        self.raster: dict[tuple[int, int], list[int]] = {}
        for k in range(1, len(self.xy)):
            (ax, ay), (bx, by) = self.xy[k - 1], self.xy[k]
            for cx in range(int(min(ax, bx) // self.CEL), int(max(ax, bx) // self.CEL) + 1):
                for cy in range(int(min(ay, by) // self.CEL), int(max(ay, by) // self.CEL) + 1):
                    self.raster.setdefault((cx, cy), []).append(k)

    def _xy(self, p: tuple[float, float]) -> tuple[float, float]:
        return (p[1] * self.cos * 111320, p[0] * 110540)

    def dichtbij(self, p: tuple[float, float]) -> tuple[float, int]:
        """(afstand in m, index van het routepunt aan het begin van het dichtste stukje)."""
        qx, qy = self._xy(p)
        cx, cy = int(qx // self.CEL), int(qy // self.CEL)
        best = (1e9, 0)
        for i in (-1, 0, 1):
            for j in (-1, 0, 1):
                for k in self.raster.get((cx + i, cy + j), []):
                    (ax, ay), (bx, by) = self.xy[k - 1], self.xy[k]
                    dx, dy = bx - ax, by - ay
                    l2 = dx * dx + dy * dy
                    u = max(0.0, min(1.0, ((qx - ax) * dx + (qy - ay) * dy) / l2)) if l2 else 0.0
                    d = math.hypot(qx - ax - u * dx, qy - ay - u * dy)
                    if d < best[0]:
                        best = (d, k - 1)
        return best


def _hoek(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.atan2(b[1] - a[1], b[0] - a[0])


def op_route(
    meldingen: Iterable[dict[str, Any]],
    punten: Sequence[tuple[float, float]],
    vertrek: float,
    aankomst: float,
    nu: float,
    weg_bij_index: Any = None,
) -> list[dict[str, Any]]:
    """Meldingen die op de route liggen (in de rijrichting) en gelden tijdens de rit."""
    if len(punten) < 2:
        return []
    rt = _Route(punten)
    zuid = min(p[0] for p in punten) - 0.004
    noord = max(p[0] for p in punten) + 0.004
    west = min(p[1] for p in punten) - 0.006
    oost = max(p[1] for p in punten) + 0.006
    uit: list[dict[str, Any]] = []
    for m in meldingen:
        lijn = m.get("lijn") or []
        if not lijn:
            continue
        b0, b1 = m.get("begin"), m.get("eind")
        # Geldt hij tijdens de rit?
        if (b0 and b0 > aankomst) or (b1 and b1 < vertrek):
            continue
        if not b1 and (not b0 or b0 <= nu) and not m.get("voorkeur") and vertrek - nu > KORT_ZONDER_EIND_S:
            continue
        a, z = lijn[0], lijn[-1]
        if not (zuid <= a[0] <= noord and west <= a[1] <= oost):
            continue
        d0, k0 = rt.dichtbij(a)
        d1, k1 = rt.dichtbij(z)
        if d0 > OP_ROUTE_M or d1 > OP_ROUTE_M:
            continue
        if len(lijn) > 1:
            if k1 < k0:
                continue
            ri = _hoek(rt._xy(a), rt._xy(z))
            rr = _hoek(rt.xy[k0], rt.xy[max(k1, k0 + 1)])
            if abs(math.atan2(math.sin(ri - rr), math.cos(ri - rr))) > 1.2:
                continue
        elif m.get("koers") is not None:
            # Punt met kompasrichting (0 = noord, met de klok mee): moet met de route meegaan.
            (ax_, ay_), (bx_, by_) = rt.xy[k0], rt.xy[min(k0 + 1, len(rt.xy) - 1)]
            route_koers = math.degrees(math.atan2(bx_ - ax_, by_ - ay_)) % 360
            if abs((m["koers"] - route_koers + 180) % 360 - 180) > 90:
                continue
        # Dubbele (binnen 300 m): de bron met officiële tijden wint.
        ax, ay = rt._xy(a)
        dubbel = next(
            (
                i
                for i, u in enumerate(uit)
                if math.hypot(*(x - y for x, y in zip(rt._xy(u["lijn"][0]), (ax, ay), strict=True))) < DUBBEL_M
            ),
            None,
        )
        if dubbel is not None:
            if not m.get("voorkeur") or uit[dubbel].get("voorkeur"):
                uit[dubbel]["niveau"] = max(uit[dubbel]["niveau"], m["niveau"])
                continue
            m = {**m, "niveau": max(m["niveau"], uit[dubbel]["niveau"])}
            uit.pop(dubbel)
        weg = m.get("weg") or (weg_bij_index(k0) if weg_bij_index else "")
        uit.append({**m, "van": k0, "tot": max(k1, k0), "weg": weg, "nu": bool(not b0 or b0 <= nu)})
    uit.sort(key=lambda u: u["van"])
    return uit
