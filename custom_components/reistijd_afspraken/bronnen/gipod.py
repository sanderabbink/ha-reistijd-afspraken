"""Geplande hinder in heel Vlaanderen via GIPOD (Digitaal Vlaanderen; open data, zonder sleutel).

Alle gemeenten en wegbeheerders zetten hun werken en de hinder daarvan in GIPOD: ook in de straten
van Antwerpen, Gent of Leuven, waar het Verkeerscentrum niet kijkt. We vragen alleen de hinder op
die de rijbaan raakt (afgesloten, één rijrichting, rijstroken dicht of versmald, wisselend
verkeer) en die de komende dagen geldt, voor heel Vlaanderen tegelijk: er gaat niets van de route
mee. Elke hinderzone is een vlak (de straat of het stuk weg waar de werf ligt), met begin- en
eindtijd. Een zone telt pas als de route er echt door rijdt (minstens 10 m), niet als hij er
alleen langs of overheen gaat: in een stad ligt de afgesloten zijstraat vaak vlak naast je route.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode

import aiohttp

_LOGGER = logging.getLogger(__name__)

URL = "https://geo.api.vlaanderen.be/GIPOD/ogc/features/v1/collections/HINDER/items"
KOP = {"User-Agent": "ha-reistijd-afspraken (https://github.com/sanderabbink/ha-reistijd-afspraken)"}
BRON = "GIPOD"
DAGEN_VOORUIT = 8
MAX_PAGINAS = 5
_PER_PAGINA = 10000

# Gevolg → tekst, niveau, icoon. Het ernstigste gevolg van een zone telt (de volgorde hier).
_GEVOLG: tuple[tuple[str, tuple[str, int, str]], ...] = (
    (
        "geen doorgang voor gemotoriseerd verkeer uitgezonderd plaatselijk",
        ("Afgesloten, behalve plaatselijk verkeer", 3, "mdi:cancel"),
    ),
    ("geen doorgang voor gemotoriseerd verkeer", ("Afgesloten", 3, "mdi:cancel")),
    ("afgesloten in 1 rijrichting", ("Eén rijrichting afgesloten", 2, "mdi:cone")),
    ("rijrichting omgekeerd", ("Rijrichting omgekeerd", 2, "mdi:sign-direction")),
    ("wisselend verkeer via verkeerslichten", ("Tijdelijke verkeerslichten", 1, "mdi:traffic-light")),
    ("wisselend verkeer via verkeersborden", ("Om en om verkeer", 1, "mdi:cone")),
    ("vermindering van rijstroken", ("Rijstrook dicht", 1, "mdi:cone")),
    ("versmalde rijstroken", ("Versmalde rijstroken", 1, "mdi:cone")),
)
# Dezelfde gevolgen, zoals GIPOD ze filtert (hoofdletters als in de data).
_FILTER_GEVOLG = ("%gemotoriseerd%", "%rijrichting%", "%rijstroken%", "%Wisselend%")


def adres(nu: datetime | None = None) -> str:
    """De vraag aan GIPOD: hinder voor auto's die nu of in de komende dagen geldt."""
    nu = (nu or datetime.now(UTC)).astimezone(UTC).replace(microsecond=0)
    tot = nu + timedelta(days=DAGEN_VOORUIT)
    iso = lambda t: t.strftime("%Y-%m-%dT%H:%M:%SZ")  # noqa: E731
    gevolg = " OR ".join(f"Consequences LIKE '{g}'" for g in _FILTER_GEVOLG)
    filt = f"HindranceStart < TIMESTAMP('{iso(tot)}') AND HindranceEnd > TIMESTAMP('{iso(nu)}') AND ({gevolg})"
    return (
        URL
        + "?"
        + urlencode({"f": "application/json", "limit": _PER_PAGINA, "filter-lang": "cql2-text", "filter": filt})
    )


def _tijd(tekst: Any) -> float | None:
    try:
        return datetime.fromisoformat(str(tekst).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def lees(paginas: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """GeoJSON-pagina's van GIPOD → hinderzones: melding zonder plaats, met de buitenranden en een kader."""
    uit: list[dict[str, Any]] = []
    for data in paginas:
        for f in data.get("features") or []:
            p = f.get("properties") or {}
            geo = f.get("geometry") or {}
            gevolgen = str(p.get("Consequences") or "").lower()
            wat = next((w for sleutel, w in _GEVOLG if sleutel in gevolgen), None)
            if wat is None:
                continue
            vlakken = geo.get("coordinates") if geo.get("type") == "MultiPolygon" else [geo.get("coordinates")]
            ringen: list[list[tuple[float, float]]] = []
            try:
                for vlak in vlakken or []:
                    if vlak and len(vlak[0]) >= 3:
                        ring = [(float(c[1]), float(c[0])) for c in vlak[0]]  # buitenrand, (lat, lon)
                        if _breedte(ring) <= MAX_BREEDTE_M:
                            ringen.append(ring)
            except (TypeError, ValueError, IndexError):
                continue
            if not ringen:
                continue
            lats = [q[0] for r in ringen for q in r]
            lons = [q[1] for r in ringen for q in r]
            tekst, niveau, icoon = wat
            uit.append(
                {
                    "id": f"gipod-{p.get('ZoneId') or f.get('id') or len(uit)}",
                    "bron": BRON,
                    "tekst": tekst,
                    "niveau": niveau,
                    "icoon": icoon,
                    "werk": True,
                    "begin": _tijd(p.get("HindranceStart")),
                    "eind": _tijd(p.get("HindranceEnd")),
                    "vertraging": 0,
                    # Officiële, geplande hinder met tijden wint van TomTom bij een dubbele.
                    "voorkeur": True,
                    "ringen": ringen,
                    "kader": (min(lats), max(lats), min(lons), max(lons)),
                    "maat": max((max(lats) - min(lats)) * 111_320, (max(lons) - min(lons)) * 71_000),
                }
            )
    return uit


MAX_BREEDTE_M = 40


def _breedte(ring: list[tuple[float, float]]) -> float:
    """Gemiddelde breedte van een vlak (2 × oppervlak / omtrek): een straat is smal, een wijk breed.

    Sommige hinderzones beslaan een hele wijk ('ergens hier een rijstrook minder'); die zeggen
    niets over jouw straat en laten we weg.
    """
    kx = 111_320 * math.cos(math.radians(ring[0][0]))
    opp, omtrek = 0.0, 0.0
    for (y1, x1), (y2, x2) in zip(ring, ring[1:] + ring[:1], strict=True):
        opp += x1 * kx * y2 * 111_320 - x2 * kx * y1 * 111_320
        omtrek += math.hypot((x2 - x1) * kx, (y2 - y1) * 111_320)
    return abs(opp) / omtrek if omtrek else 0.0


def _binnen(lat: float, lon: float, ring: list[tuple[float, float]]) -> bool:
    binnen = False
    for (y1, x1), (y2, x2) in zip(ring, ring[1:] + ring[:1], strict=True):
        if (y1 > lat) != (y2 > lat) and lon < x1 + (lat - y1) * (x2 - x1) / (y2 - y1):
            binnen = not binnen
    return binnen


STAP_M = 5
MIN_DOOR_M = 10
_VAK = 0.005  # ± 500 m


def op_route(zones: list[dict[str, Any]], punten: list[tuple[float, float]]) -> list[dict[str, Any]]:
    """De zones waar de route minstens 10 m door rijdt, als melding met een lijn van in- tot uitrijpunt.

    Die lijn ligt op de route en in de rijrichting, zodat `meldingen.op_route` hem daarna net zo
    behandelt als de andere meldingen (tijd, dubbele, plaats op de route).
    """
    if len(punten) < 2:
        return []
    # Stukken route per vakje, om per zone alleen de stukken in de buurt te bekijken.
    vakken: dict[tuple[int, int], set[int]] = {}
    for i in range(len(punten) - 1):
        (a0, b0), (a1, b1) = punten[i], punten[i + 1]
        for vi in range(int(min(a0, a1) // _VAK), int(max(a0, a1) // _VAK) + 1):
            for vj in range(int(min(b0, b1) // _VAK), int(max(b0, b1) // _VAK) + 1):
                vakken.setdefault((vi, vj), set()).add(i)
    uit: list[dict[str, Any]] = []
    for z in zones:
        s, n, w, o = z["kader"]
        stukken: set[int] = set()
        for vi in range(int(s // _VAK), int(n // _VAK) + 1):
            for vj in range(int(w // _VAK), int(o // _VAK) + 1):
                stukken |= vakken.get((vi, vj), set())
        if not stukken:
            continue
        # Langs die stukken in stapjes van 5 m: het langste aaneengesloten deel binnen de zone.
        beste: tuple[float, tuple[float, float], tuple[float, float]] | None = None
        loop: list[Any] | None = None  # [lengte, inrijpunt, laatste punt]
        vorige = -2
        for i in sorted(stukken):
            if i != vorige + 1:
                loop = None  # een gat in de route: opnieuw beginnen
            vorige = i
            (a0, b0), (a1, b1) = punten[i], punten[i + 1]
            k = max(1, int(math.hypot((a1 - a0) * 111_320, (b1 - b0) * 71_000) / STAP_M))
            for j in range(k + 1):
                lat, lon = a0 + (a1 - a0) * j / k, b0 + (b1 - b0) * j / k
                if not (s <= lat <= n and w <= lon <= o and any(_binnen(lat, lon, r) for r in z["ringen"])):
                    loop = None
                    continue
                if loop is None:
                    loop = [0.0, (lat, lon), (lat, lon)]
                else:
                    loop[0] += math.hypot((lat - loop[2][0]) * 111_320, (lon - loop[2][1]) * 71_000)
                    loop[2] = (lat, lon)
                if beste is None or loop[0] > beste[0]:
                    beste = (loop[0], loop[1], loop[2])
        # Een lange zone (een spoorlijn, een straat) die de route alleen kruist, onder- of overgaat:
        # dan rijdt de route er maar zo breed als de zone doorheen. Pas bij 40 m (of 40 % van een
        # kleine zone) rijdt hij er echt door.
        if beste and beste[0] >= max(MIN_DOOR_M, min(40.0, 0.4 * z.get("maat", 0.0))):
            m = {k: v for k, v in z.items() if k not in ("ringen", "kader", "maat")}
            m["lijn"] = [(round(beste[1][0], 6), round(beste[1][1], 6)), (round(beste[2][0], 6), round(beste[2][1], 6))]
            uit.append(m)
    return uit


async def haal(sessie: aiohttp.ClientSession, timeout: float = 90) -> list[dict[str, Any]] | None:
    """Alle pagina's (samen ± 1,5 MB ingepakt); None als GIPOD niet bereikbaar is."""
    paginas: list[dict[str, Any]] = []
    url: str | None = adres()
    while url and len(paginas) < MAX_PAGINAS:
        try:
            async with sessie.get(url, headers=KOP, timeout=aiohttp.ClientTimeout(total=timeout)) as resp:
                if resp.status >= 400:
                    _LOGGER.debug("GIPOD gaf HTTP %s", resp.status)
                    return None
                ruw = await resp.read()
            # ± 13 MB uitgepakt: lezen buiten de event loop.
            data = await asyncio.to_thread(json.loads, ruw)
        except (TimeoutError, aiohttp.ClientError, ValueError) as err:
            _LOGGER.debug("GIPOD niet bereikbaar: %s", err)
            return None
        paginas.append(data)
        url = next((link.get("href") for link in data.get("links") or [] if link.get("rel") == "next"), None)
    return paginas
