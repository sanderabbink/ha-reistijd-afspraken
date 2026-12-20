"""Gemeten snelheden op de Vlaamse snelwegen (MIV, Verkeerscentrum Vlaanderen; open data, zonder sleutel).

Het meetnet (meetlussen in de weg, ± 5000 meetpunten, één per rijstrook) geeft elke minuut de
gemiddelde snelheid per voertuigklasse. Daaruit rekenen we de reistijd uit tussen opeenvolgende
meetpunten op de route, en leggen die naast de routetijd, net als `ndw.vergelijk` met de NDW-
reistijden. Meet het meetnet meer, dan komt het verschil erbij en kleurt dat stuk op de kaart.

- configuratie (± 3 MB): plaats, weg en kilometerpunt van elk meetpunt; eens per dag.
- verkeersdata (± 10 MB, ingepakt ± 1 MB): de snelheden van nu; hooguit eens per 4,5 minuut.

Alleen meetpunten op de hoofdrijbaan tellen (code als A0120001: weg A12, richting 1 of 2), geen
op- en afritten. Welke richting bij de route hoort, volgt uit de plaats: de meetpunten van de eigen
rijbaan liggen op de route, die van de andere rijbaan 10 tot 40 m links ervan.
"""

from __future__ import annotations

import io
import itertools
import logging
import math
import re
from collections import defaultdict
from collections.abc import Mapping
from datetime import datetime
from typing import Any
from xml.etree.ElementTree import ParseError, iterparse

import aiohttp

from .tomtom import Route

_LOGGER = logging.getLogger(__name__)

CONFIG_URL = "http://miv.opendata.belfla.be/miv/configuratie/xml"
DATA_URL = "http://miv.opendata.belfla.be/miv/verkeersdata"
KOP = {"User-Agent": "ha-reistijd-afspraken (https://github.com/sanderabbink/ha-reistijd-afspraken)"}
BRON = "Verkeerscentrum"

_HOOFDRIJBAAN = re.compile(r"^[A-Z]\d{3}000[12]$")
MAX_AFSTAND_M = 15  # een meetpunt telt als het hooguit zo ver van de route ligt
MAX_MIDDEN_M = 6  # en de meetpunten van die weg en richting liggen gemiddeld (mediaan) op de route
MIN_STUK_M = 150
MAX_STUK_M = 3000  # verder uit elkaar: niet genoeg gemeten om iets over het stuk ertussen te zeggen
MARGE = 1.1  # pas als het meetnet 10 % langzamer meet dan de route, telt het verschil mee
MAX_OUDERDOM_S = 600
_KLASSEN = ("2", "3")  # personenwagens en bestelwagens

# Meetpunt: (code, kilometerpunt, lat, lon)
Meetpunt = tuple[str, float, float, float]


def _getal(tekst: str | None) -> float | None:
    try:
        return float((tekst or "").replace(",", "."))
    except ValueError:
        return None


def lees_config(xml: bytes) -> dict[str, Meetpunt]:
    """Configuratie → {unieke_id: (code, kmpt, lat, lon)}, alleen de hoofdrijbanen."""
    uit: dict[str, Meetpunt] = {}
    try:
        for _, el in iterparse(io.BytesIO(xml), events=("end",)):
            if el.tag != "meetpunt":
                continue
            code = el.findtext("Ident_8") or ""
            lat, lon = _getal(el.findtext("breedtegraad_EPSG_4326")), _getal(el.findtext("lengtegraad_EPSG_4326"))
            kmpt = _getal(el.findtext("Kmp_Rsys"))
            if _HOOFDRIJBAAN.match(code) and lat and lon and kmpt is not None and el.get("unieke_id"):
                uit[el.get("unieke_id", "")] = (code, kmpt, lat, lon)
            el.clear()
    except ParseError as err:
        _LOGGER.debug("MIV-configuratie onleesbaar: %s", err)
    return uit


def lees_snelheden(xml: bytes) -> dict[str, tuple[float, int]]:
    """Verkeersdata → {unieke_id: (snelheid km/u, aantal voertuigen)} van betrouwbare meetpunten van nu.

    De snelheid is het harmonisch gemiddelde over personen- en bestelwagens. Een meetpunt zonder
    voertuigen in de laatste minuut zegt niets over de snelheid en komt er niet in.
    """
    uit: dict[str, tuple[float, int]] = {}
    publicatie: float | None = None
    try:
        for _, el in iterparse(io.BytesIO(xml), events=("end",)):
            if el.tag == "tijd_publicatie":
                publicatie = _tijd(el.text)
                continue
            if el.tag != "meetpunt":
                continue
            ok = el.findtext("beschikbaar") == "1" and el.findtext("defect") == "0" and el.findtext("geldig") == "0"
            waarneming = _tijd(el.findtext("tijd_waarneming"))
            if ok and publicatie and waarneming and publicatie - waarneming > MAX_OUDERDOM_S:
                ok = False
            n_tot, som = 0, 0.0
            for md in el.findall("meetdata") if ok else []:
                if md.get("klasse_id") not in _KLASSEN:
                    continue
                n = int(_getal(md.findtext("verkeersintensiteit")) or 0)
                v = _getal(md.findtext("voertuigsnelheid_harmonisch")) or 0
                if n > 0 and 0 < v <= 200:  # 251, 252, 254: geen waarde
                    n_tot += n
                    som += n / v
            if n_tot and som:
                uit[el.get("unieke_id", "")] = (n_tot / som, n_tot)
            el.clear()
    except ParseError as err:
        _LOGGER.debug("MIV-verkeersdata onleesbaar: %s", err)
    return uit


def _tijd(tekst: str | None) -> float | None:
    try:
        return datetime.fromisoformat((tekst or "").strip()).timestamp()
    except ValueError:
        return None


class _Lijn:
    """De route in meters (vlak, rond het midden), om afstanden en de kant van een punt te bepalen."""

    STAP = 0.01

    def __init__(self, punten: list[tuple[float, float]]) -> None:
        self.lat0 = punten[0][0]
        self.kx = 111_320 * math.cos(math.radians(self.lat0))
        self.xy = [self._xy(p) for p in punten]
        self.langs = [0.0]
        for (ax, ay), (bx, by) in zip(self.xy, self.xy[1:], strict=False):
            self.langs.append(self.langs[-1] + math.hypot(bx - ax, by - ay))
        self.vakken: dict[tuple[int, int], list[int]] = defaultdict(list)
        # Elk stuk route staat in de vakjes van zijn begin- en eindpunt.
        for i in range(len(punten) - 1):
            for lat, lon in (punten[i], punten[i + 1]):
                vak = self.vakken[(math.floor(lat / self.STAP), math.floor(lon / self.STAP))]
                if not vak or vak[-1] != i:
                    vak.append(i)

    def _xy(self, p: tuple[float, float]) -> tuple[float, float]:
        return (p[1] * self.kx, p[0] * 111_320)

    def plek(self, lat: float, lon: float) -> tuple[float, float, float] | None:
        """(afstand tot de route in m, kant: + is links, positie als fractionele index) of None."""
        px, py = self._xy((lat, lon))
        vi, vj = math.floor(lat / self.STAP), math.floor(lon / self.STAP)
        beste: tuple[float, float, float] | None = None
        for di in (-1, 0, 1):
            for dj in (-1, 0, 1):
                for i in self.vakken.get((vi + di, vj + dj), ()):
                    (ax, ay), (bx, by) = self.xy[i], self.xy[i + 1]
                    dx, dy = bx - ax, by - ay
                    lengte2 = dx * dx + dy * dy
                    t = 0.0 if not lengte2 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / lengte2))
                    d = math.hypot(px - ax - t * dx, py - ay - t * dy)
                    if beste is None or d < beste[0]:
                        kant = 1.0 if dx * (py - ay) - dy * (px - ax) > 0 else -1.0
                        beste = (d, kant, i + t)
        return beste

    def meter(self, index: float) -> float:
        i = min(int(index), len(self.langs) - 2)
        return self.langs[i] + (self.langs[i + 1] - self.langs[i]) * (index - i)


def vergelijk(
    route: Route,
    config: Mapping[str, Meetpunt],
    snelheden: Mapping[str, tuple[float, int]],
    max_extra: int = 45,
) -> dict[str, Any]:
    """Leg de gemeten snelheden naast de route, in dezelfde vorm als `ndw.vergelijk`.

    Geeft {ok, extra (min), km, stukken: [{van, tot, ndw (s gemeten), tomtom (s volgens de route)}]}.
    """
    leeg = {"ok": False, "extra": 0, "km": 0, "stukken": []}
    if len(route.punten) < 2 or not route.voortgang or not snelheden:
        return leeg
    lijn = _Lijn(route.punten)
    lats = [p[0] for p in route.punten]
    lons = [p[1] for p in route.punten]
    kader = (min(lats) - 0.005, max(lats) + 0.005, min(lons) - 0.008, max(lons) + 0.008)

    # 1. Meetpunten vlak bij de route, per weg en richting.
    per_code: dict[str, list[tuple[str, float, float, float]]] = defaultdict(list)
    for uid, (code, kmpt, lat, lon) in config.items():
        if not (kader[0] <= lat <= kader[1] and kader[2] <= lon <= kader[3]):
            continue
        plek = lijn.plek(lat, lon)
        if plek and plek[0] <= MAX_AFSTAND_M:
            per_code[code].append((uid, kmpt, plek[0] * plek[1], plek[2]))

    # 2. Alleen de richting die op de route ligt (de andere rijbaan ligt er links naast).
    plaatsen: dict[tuple[str, float], list[tuple[str, float]]] = defaultdict(list)
    for code, lijst in per_code.items():
        kanten = sorted(x[2] for x in lijst)
        if len(lijst) < 2 or abs(kanten[len(kanten) // 2]) > MAX_MIDDEN_M:
            continue
        for uid, kmpt, _, index in lijst:
            plaatsen[(code, round(kmpt, 1))].append((uid, index))

    # 3. Per meetplaats (alle rijstroken samen): positie en snelheid.
    meet: list[tuple[float, float]] = []  # (index, snelheid m/s)
    for stroken in plaatsen.values():
        n_tot, som = 0, 0.0
        for uid, _ in stroken:
            if uid in snelheden:
                v, n = snelheden[uid]
                n_tot += n
                som += n / v
        if n_tot:
            meet.append((sum(i for _, i in stroken) / len(stroken), n_tot / som / 3.6))
    meet.sort()

    # 4. Reistijd tussen opeenvolgende meetplaatsen: elke helft met de snelheid van zijn kant.
    stukken: list[dict[str, Any]] = []
    for (i0, v0), (i1, v1) in itertools.pairwise(meet):
        m = lijn.meter(i1) - lijn.meter(i0)
        if not MIN_STUK_M <= m <= MAX_STUK_M:
            continue
        gemeten = m / 2 / v0 + m / 2 / v1
        verwacht = route.tijd_bij_index(i1) - route.tijd_bij_index(i0)  # type: ignore[arg-type]
        if verwacht <= 0:
            continue
        stukken.append({"van": int(i0), "tot": max(int(i0) + 1, round(i1)), "m": m, "ndw": gemeten, "tomtom": verwacht})

    if not stukken:
        return leeg
    extra_s = sum(max(0.0, s["ndw"] - s["tomtom"] * MARGE) for s in stukken)
    return {
        "ok": True,
        "extra": min(math.ceil(extra_s / 60), max_extra) if extra_s >= 30 else 0,
        "km": round(sum(s["m"] for s in stukken) / 1000),
        "stukken": [
            {"van": s["van"], "tot": s["tot"], "ndw": round(s["ndw"]), "tomtom": round(s["tomtom"])} for s in stukken
        ],
    }


async def haal(sessie: aiohttp.ClientSession, url: str, timeout: float = 60) -> bytes | None:
    """Configuratie of verkeersdata; None als het meetnet niet bereikbaar is."""
    try:
        async with sessie.get(url, headers=KOP, timeout=aiohttp.ClientTimeout(total=timeout)) as resp:
            if resp.status >= 400:
                _LOGGER.debug("MIV gaf HTTP %s voor %s", resp.status, url)
                return None
            return await resp.read()
    except (TimeoutError, aiohttp.ClientError) as err:
        _LOGGER.debug("MIV niet bereikbaar: %s", err)
        return None
