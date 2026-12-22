"""Laadpalen langs de route: snelladers onderweg en gewone laadpalen bij de afspraak.

Nederland: open data van NDW (alle openbare laadpalen, met hoeveel er nu vrij zijn).
Duitsland, Vlaanderen en Frankrijk: eigen open data (laadpalen_eu.py).
De rest van het buitenland: TomTom, met de eigen sleutel.
"""

from __future__ import annotations

import gzip
import io
import itertools
import json
from collections import Counter, defaultdict
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import aiohttp

from .geo import Punt, afstand_km
from .ndw import _Raster

NDW_URL = "https://opendata.ndw.nu/charging_point_locations.geojson.gz"
TOMTOM_URL = "https://api.tomtom.com/search/2/searchAlongRoute/electric%20vehicle%20station.json"
TOMTOM_DICHTBIJ_URL = "https://api.tomtom.com/search/2/nearbySearch/.json"
TOMTOM_LAADSTATION = "7309"  # categorie "electric vehicle station"
TOMTOM_MAX_PUNTEN = 200

BLOK = 1 << 18  # tekens per keer uitpakken
SNEL_KW = 50  # vanaf hier noemen we het een snellader
SNEL_MAX_KM = 1.5  # zo ver van de route mag een snellader liggen
DOEL_MAX_KM = 0.6  # zo ver mag een laadpaal van de afspraak liggen (lopen)
MAX_SNEL = 24
MAX_DOEL = 8
SAMEN_KM = 0.075  # palen van dezelfde aanbieder zo dicht bij elkaar zijn één plek
DUBBEL_KM = 0.15  # dezelfde plek uit twee bronnen
NL_VAK = 0.05  # graden; vakjes met een laadpaal van NDW horen bij Nederland
HUIS_KM = 3  # zo dicht bij huis sturen we geen punten naar de open data van de buurlanden
DOEL_NL_KM = 1.2  # Nederlandse laadpalen zo dichtbij: de bestemming ligt in Nederland
# In het NDW-bestand staan een paar buitenlandse palen als Nederlands (drie in Antwerpen), dus één
# paal zegt niets: minimaal zoveel in de buurt (per grof vak, per fijn vak, bij de bestemming).
MIN_GROF, MIN_FIJN, MIN_DOEL = 10, 4, 2
GRENS_VAK = 0.02  # fijner, voor de open data: ook vlak over de grens zoeken
BUITENLAND_MIN_KM = 10
RESERVE = 0.1  # zelfde reserve als de laadcheck
LADEN_TOT = 0.8  # onderweg laden tot 80 %
ONBEKEND_VOL_KM = 250  # alleen een sensor met kilometers: hoe ver je met een volle accu komt is niet bekend
OM_DE_KM = 200  # zonder actieradius: zo vaak een laadplek aanraden
MAX_STOPS = 9


class _Ruim(_Raster):
    """Grotere vakjes dan bij de meldingen: een snellader ligt vaak even van de weg af."""

    STAP = 0.025


async def haal(sessie: aiohttp.ClientSession, timeout: float = 30) -> bytes:
    """Alle laadpalen in Nederland (± 5 MB ingepakt)."""
    async with sessie.get(NDW_URL, timeout=aiohttp.ClientTimeout(total=timeout)) as resp:
        resp.raise_for_status()
        return await resp.read()


def _stuks(data: bytes) -> Iterator[dict[str, Any]]:
    """Eén laadpaal tegelijk uit het bestand: uitgepakt is het 40 MB, dus nooit alles in het geheugen."""
    lezer = json.JSONDecoder()
    with gzip.open(io.BytesIO(data), "rt", encoding="utf-8") as bestand:
        tekst, i, gevonden = "", 0, False
        while blok := bestand.read(BLOK):
            tekst, i = tekst[i:] + blok, 0
            if not gevonden:
                if (i := tekst.find('"features"')) < 0 or (i := tekst.find("[", i)) < 0:
                    i = 0
                    continue
                gevonden = True
            while (begin := tekst.find("{", i)) >= 0:
                try:
                    stuk, i = lezer.raw_decode(tekst, begin)
                except ValueError:
                    i = begin  # nog niet compleet: verder met het volgende blok
                    break
                if isinstance(stuk, dict) and stuk.get("geometry"):
                    yield stuk


def _aansluiting(rijen: Any) -> tuple[int, int, int] | None:
    """(kW, aantal, vrij) van de snelste soort. Een paal met twee stekkers staat er dubbel in,
    dus tellen we per soort stekker en nemen we de grootste groep."""
    groepen: dict[tuple[bool, str], list[int]] = defaultdict(lambda: [0, 0, 0])
    for r in rijen or []:
        kw = min(1000, round((r.get("power_max") or 0) / 1000))
        g = groepen[kw >= SNEL_KW, str(r.get("connector_type"))]
        g[0] = max(g[0], kw)
        g[1] += int(r.get("total") or 0)
        g[2] += int(r.get("available") or 0)
    if not groepen:
        return None
    snel = any(s for s, _ in groepen)
    kw, totaal, vrij = max((g for (s, _), g in groepen.items() if s == snel), key=lambda g: (g[1], g[0]))
    return kw, totaal, min(vrij, totaal)


def _afstanden(punten: Sequence[Punt]) -> list[float]:
    uit = [0.0]
    for a, b in itertools.pairwise(punten):
        uit.append(uit[-1] + afstand_km(a, b))
    return uit


def _samen(palen: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Palen van dezelfde aanbieder op dezelfde plek worden één plek."""
    uit: list[dict[str, Any]] = []
    for p in palen:
        for q in uit:
            if (
                q["naam"] == p["naam"]
                and (q["kw"] >= SNEL_KW) == (p["kw"] >= SNEL_KW)
                and afstand_km((q["lat"], q["lon"]), (p["lat"], p["lon"])) <= SAMEN_KM
            ):
                q["kw"] = max(q["kw"], p["kw"])
                if q["totaal"] is not None and p["totaal"] is not None:
                    q["totaal"] += p["totaal"]
                if q["vrij"] is not None and p["vrij"] is not None:
                    q["vrij"] += p["vrij"]
                break
        else:
            uit.append(dict(p))
    return uit


def _verspreid(
    palen: list[dict[str, Any]], aantal: int, van: float, tot: float, beste: Callable[[dict[str, Any]], Any]
) -> list[dict[str, Any]]:
    """Hooguit `aantal`, verdeeld over de route: per stuk weg de beste."""
    vakken: dict[int, dict[str, Any]] = {}
    for p in palen:
        v = min(aantal - 1, max(0, int((p["km"] - van) / max(tot - van, 0.1) * aantal)))
        if v not in vakken or beste(p) > beste(vakken[v]):
            vakken[v] = p
    return [vakken[v] for v in sorted(vakken)]


class Lijn:
    """De route, om laadpalen op hun plek te zetten: hoever onderweg en of je er kunt lopen."""

    def __init__(self, punten: Sequence[Punt], bij_doel: bool = True) -> None:
        self.punten = list(punten)
        self.km = _afstanden(self.punten)
        self.bij_doel = bij_doel
        self._raster = _Ruim(self.punten)

    @property
    def doel(self) -> Punt | None:
        return self.punten[-1] if self.bij_doel else None

    def plaats(self, paal: Mapping[str, Any]) -> dict[str, Any] | None:
        """De paal met km, bij_doel en lopen erbij; None als hij niet op de kaart hoort."""
        plek = (paal["lat"], paal["lon"])
        tot_doel = afstand_km(plek, self.punten[-1])
        dichtbij = self.bij_doel and tot_doel <= DOEL_MAX_KM
        if not dichtbij and paal["kw"] < SNEL_KW:
            return None
        i = len(self.punten) - 1 if dichtbij else self._raster.dichtstbij(plek, SNEL_MAX_KM)
        if i is None:
            return None
        return {
            "vrij": None,
            **paal,
            "lat": round(plek[0], 5),
            "lon": round(plek[1], 5),
            "km": round(self.km[i], 1),
            "bij_doel": dichtbij,
            "lopen": round(tot_doel * 1000) if dichtbij else None,
        }


@dataclass
class Grens:
    """Wat er van de route (misschien) buiten Nederland ligt."""

    buiten: list[tuple[Punt, float]]  # zeker buiten Nederland, met km onderweg (voor TomTom)
    stuk: list[Punt]  # ruimer, voor de open data: zonder het Nederlandse deel en zonder je huis
    doel: Punt | None  # de bestemming, als die over de grens ligt


def langs_route(data: bytes, lijn: Lijn) -> tuple[list[dict[str, Any]], Grens]:
    """Laadpalen van NDW langs de route, en welk stuk van de route over de grens ligt."""
    route = lijn.punten
    marge = 0.03
    zuid, noord = min(p[0] for p in route) - marge, max(p[0] for p in route) + marge
    west, oost = min(p[1] for p in route) - marge, max(p[1] for p in route) + marge
    uit: list[dict[str, Any]] = []
    grof: Counter[tuple[int, int]] = Counter()
    fijn: Counter[tuple[int, int]] = Counter()
    doel, bij_doel = lijn.doel, 0
    for f in _stuks(data) if data else ():
        try:
            lon, lat = (float(x) for x in f["geometry"]["coordinates"][:2])
            eig = f.get("properties") or {}
            if eig.get("country") == "NLD":
                grof[int(lat / NL_VAK), int(lon / NL_VAK)] += 1
                fijn[int(lat / GRENS_VAK), int(lon / GRENS_VAK)] += 1
                if doel and abs(lat - doel[0]) < 0.02 and afstand_km((lat, lon), doel) <= DOEL_NL_KM:
                    bij_doel += 1
            if not (zuid <= lat <= noord and west <= lon <= oost):
                continue
            if (stekker := _aansluiting(eig.get("availabilities"))) is None or not stekker[1]:
                continue
        except (KeyError, TypeError, ValueError):
            continue
        paal = lijn.plaats(
            {
                "lat": lat,
                "lon": lon,
                "naam": eig.get("operator_name") or eig.get("owner_name") or "Laadpaal",
                "adres": eig.get("address") or "",
                "kw": stekker[0],
                "totaal": stekker[1],
                "vrij": stekker[2],
                "bron": "NDW",
            }
        )
        if paal:
            uit.append(paal)

    def in_nederland(p: Punt, vakjes: Counter[tuple[int, int]], maat: float, minimaal: int) -> bool:
        i, j = int(p[0] / maat), int(p[1] / maat)
        return sum(vakjes[i + a, j + b] for a in (-1, 0, 1) for b in (-1, 0, 1)) >= minimaal

    buiten = [(p, lijn.km[i]) for i, p in enumerate(route) if not in_nederland(p, grof, NL_VAK, MIN_GROF)]
    # Aaneengesloten, van het eerste tot het laatste punt over de grens.
    eind = lijn.km[-1] - (0 if lijn.bij_doel else HUIS_KM)
    over = [
        i
        for i, p in enumerate(route)
        if HUIS_KM <= lijn.km[i] <= eind and not in_nederland(p, fijn, GRENS_VAK, MIN_FIJN)
    ]
    return uit, Grens(buiten, route[over[0] : over[-1] + 1] if over else [], doel if bij_doel < MIN_DOEL else None)


def kies(palen: Sequence[Mapping[str, Any]], lengte: float) -> list[dict[str, Any]]:
    """Wat er op de kaart komt: per plek één, geen dubbele uit twee bronnen, en niet te veel.
    De volgorde van de bronnen telt: de eerste wint."""
    uit: list[dict[str, Any]] = []
    for p in _samen([dict(p) for p in palen]):
        # In het Duitse register staan ook particulieren met hun eigen wallbox: één punt, op naam.
        if p["bron"] == "Bundesnetzagentur" and p["totaal"] == 1 and p["kw"] <= 22:
            continue
        plek = (p["lat"], p["lon"])
        if not any(q["bron"] != p["bron"] and afstand_km(plek, (q["lat"], q["lon"])) <= DUBBEL_KM for q in uit):
            uit.append(p)
    doel = sorted((p for p in uit if p["bij_doel"]), key=lambda p: p["lopen"])
    # Een snellader bij de afspraak mag niet wegvallen achter een rij gewone palen.
    doel = sorted(doel[:MAX_DOEL] + [p for p in doel[MAX_DOEL:] if p["kw"] >= SNEL_KW][:2], key=lambda p: p["lopen"])
    snel = _verspreid(
        [p for p in uit if not p["bij_doel"]],
        MAX_SNEL,
        0,
        lengte,
        lambda p: (p["vrij"] is None or p["vrij"] > 0, min(p["kw"], 300), p["totaal"] or 0),
    )
    return [*snel, *doel]


def buitenland(buiten: Sequence[tuple[Punt, float]]) -> list[tuple[Punt, float]]:
    """Het stuk route buiten Nederland, uitgedund voor TomTom; leeg als het te kort is."""
    if len(buiten) < 2 or buiten[-1][1] - buiten[0][1] < BUITENLAND_MIN_KM:
        return []
    stap = max(1, -(-len(buiten) // (TOMTOM_MAX_PUNTEN - 1)))
    uit = list(buiten[::stap])
    return uit if uit[-1] == buiten[-1] else [*uit, buiten[-1]]


def lees_tomtom(data: Any, min_kw: int = SNEL_KW) -> list[dict[str, Any]]:
    """Antwoord van TomTom (Search API) naar dezelfde vorm als de andere bronnen."""
    uit = []
    for r in (data or {}).get("results") or [] if isinstance(data, dict) else []:
        plek = r.get("position") or {}
        if plek.get("lat") is None or plek.get("lon") is None:
            continue
        park = r.get("chargingPark") or {}
        park = park[0] if isinstance(park, list) and park else park
        stekkers = (park.get("connectors") if isinstance(park, dict) else None) or []
        kw = max((float(c.get("ratedPowerKW") or 0) for c in stekkers), default=0)
        if kw < min_kw:
            continue
        poi = r.get("poi") or {}
        merk = next((b.get("name") for b in poi.get("brands") or [] if b.get("name")), None)
        uit.append(
            {
                "lat": float(plek["lat"]),
                "lon": float(plek["lon"]),
                "naam": merk or poi.get("name") or "Laadpaal",
                "adres": (r.get("address") or {}).get("freeformAddress") or "",
                "kw": round(kw),
                "totaal": None,
                "vrij": None,
                "bron": "TomTom",
            }
        )
    return uit


async def _tomtom(sessie: aiohttp.ClientSession, methode: str, url: str, **kw: Any) -> Any:
    try:
        async with sessie.request(methode, url, timeout=aiohttp.ClientTimeout(total=15), **kw) as resp:
            if resp.status >= 400:
                raise RuntimeError(f"TomTom gaf HTTP {resp.status}")
            return await resp.json(content_type=None)
    except (TimeoutError, aiohttp.ClientError, ValueError) as err:
        # Bewust zonder `from err`: de oorspronkelijke fout bevat de URL met sleutel.
        raise RuntimeError(f"TomTom niet bereikbaar ({type(err).__name__})") from None


async def haal_tomtom(
    sessie: aiohttp.ClientSession, sleutel: str, stuk: Sequence[tuple[Punt, float]]
) -> list[dict[str, Any]]:
    """Snelladers langs een stuk route. Fouten zonder sleutel in de tekst."""
    params = {
        "key": sleutel,
        "maxDetourTime": "420",
        "limit": "20",
        "categorySet": TOMTOM_LAADSTATION,
        "minPowerKW": str(SNEL_KW),
        "spreadingMode": "plan",
    }
    punten = [{"lat": round(p[0], 5), "lon": round(p[1], 5)} for p, _ in stuk]
    return lees_tomtom(await _tomtom(sessie, "POST", TOMTOM_URL, params=params, json={"route": {"points": punten}}))


async def haal_tomtom_doel(sessie: aiohttp.ClientSession, sleutel: str, doel: Punt) -> list[dict[str, Any]]:
    """Alle laadpalen rond de bestemming, voor landen zonder eigen open data."""
    params = {
        "key": sleutel,
        "lat": f"{doel[0]:.5f}",
        "lon": f"{doel[1]:.5f}",
        "radius": str(round(DOEL_MAX_KM * 1000)),
        "limit": "20",
        "categorySet": TOMTOM_LAADSTATION,
    }
    return lees_tomtom(await _tomtom(sessie, "GET", TOMTOM_DICHTBIJ_URL, params=params), 0)


def _snelheid(kw: float) -> int:
    """Klasse van een laadplek: binnen een klasse maakt het vermogen voor de meeste auto's weinig uit."""
    return sum(kw >= grens for grens in (7, 11, 22, 50, 100, 150, 300))


def _voorkeur(p: Mapping[str, Any], nu: bool) -> tuple[Any, ...]:
    """Vrij, geen losse paal met één laadpunt, en dan zo snel mogelijk; daarna liever een grote plek."""
    aantal = p["totaal"] or 4
    return (not nu or p["vrij"] != 0, aantal >= 2, _snelheid(p["kw"]), aantal >= 4)


def _stops(
    palen: Sequence[dict[str, Any]], bereik: float, etappe: float, einde: float, nu: bool
) -> tuple[list[tuple[dict[str, Any], dict[str, Any] | None]], bool]:
    """Laadstops op afstand: zo ver mogelijk rijden, maar altijd op tijd laden.

    `bereik` is hoe ver je zonder laden komt, `etappe` hoe ver na elke stop. Geeft per stop de beste
    plek en een alternatief, en of je er zo komt.
    """
    uit: list[tuple[dict[str, Any], dict[str, Any] | None]] = []
    plek = 0.0
    while bereik < einde and len(uit) < MAX_STOPS:
        # In de laatste helft van wat je haalt: eerder laden kost een extra stop.
        haalbaar = [p for p in palen if plek < p["km"] <= bereik]
        keuze = [p for p in haalbaar if p["km"] >= plek + (bereik - plek) / 2] or haalbaar[-3:]
        if not keuze:
            return uit, False
        eerste = nu and not uit  # hoeveel er nu vrij zijn zegt alleen iets over de eerste stop

        def score(p: Mapping[str, Any], eerste: bool = eerste) -> tuple[Any, ...]:
            return (*_voorkeur(p, eerste), p["km"])

        stop = max(keuze, key=score)
        # Het alternatief ligt ergens anders: is de stop vol of kapot, dan heb je daar iets aan.
        ander = [p for p in keuze if abs(p["km"] - stop["km"]) >= 5]
        uit.append((stop, max(ander, key=score) if ander else None))
        plek = stop["km"]
        bereik = plek + etappe
    return uit, bereik >= einde


def markeer(
    palen: Sequence[Mapping[str, Any]], laden: Mapping[str, Any] | None, km: float, terug: bool, nu: bool
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """Kies de laadstops op afstand. Zet `stop` (1, 2, ...) en `tip` (ook de alternatieven en de
    laadpalen bij de afspraak), en geeft het plan: {stops, compleet, om_de}.

    `nu`: je vertrekt zo, dus hoeveel er nu vrij zijn telt mee in de keuze.
    """
    uit = [{**p, "tip": False, "stop": None} for p in palen]
    snel = sorted((p for p in uit if not p["bij_doel"] and p["kw"] >= SNEL_KW), key=lambda p: p["km"])
    if not laden:
        # Geen actieradius bekend: bij een lange rit om de zoveel kilometer.
        if km <= OM_DE_KM:
            return uit, None
        stops, compleet = _stops(snel, OM_DE_KM, OM_DE_KM, km, nu)
        om_de: int | None = OM_DE_KM
    else:
        status = laden.get("status")
        if status not in ("heenreis", "terugreis"):
            return uit, None
        om_de = None
        bereik, heen = float(laden["bereik"]) * (1 - RESERVE), float(laden.get("heen") or 0)
        # Onderweg laad je tot zo'n 80 %: het laatste stuk gaat langzaam.
        etappe = float(laden.get("vol") or max(bereik, ONBEKEND_VOL_KM)) * (LADEN_TOT - RESERVE)
        # Heen: wat je in deze reeks al gereden hebt gaat eraf. Terug: de hele heenreis.
        bereik -= heen if terug else max(0.0, heen - km)
        if terug and (status == "heenreis" or bereik <= 0):
            bereik = etappe  # onderweg of bij de afspraak geladen
        stops, compleet = _stops(snel, bereik, etappe, km, nu)
        if status == "terugreis" and not terug:
            # De heenreis lukt: laden kan bij de afspraak, of onderweg op de tweede helft.
            helft = [p for p in snel if km / 2 <= p["km"] <= bereik]

            def beste(p: Mapping[str, Any]) -> tuple[Any, ...]:
                return (*_voorkeur(p, nu), p["km"])

            for p in _verspreid(helft, 2, km / 2, km, beste):
                p["tip"] = True
        if not terug:
            # Alles hier is te lopen, dus ook bij de afspraak gaat snel voor dichtbij.
            bij_doel = [p for p in uit if p["bij_doel"]]
            for p in sorted(bij_doel, key=lambda p: (*_voorkeur(p, nu), -(p["lopen"] or 0)), reverse=True)[:2]:
                p["tip"] = True
    for i, (stop, ander) in enumerate(stops, 1):
        stop["tip"], stop["stop"] = True, i
        if ander:
            ander["tip"] = True
    return uit, {"stops": len(stops), "compleet": compleet, "om_de": om_de}
