"""Laadpalen langs de route: snelladers onderweg en gewone laadpalen bij de afspraak.

Nederland: open data van NDW (alle openbare laadpalen, met hoeveel er nu vrij zijn).
Daarbuiten: TomTom zoekt snelladers langs het stuk route in het buitenland.
"""

from __future__ import annotations

import gzip
import io
import itertools
import json
from collections import defaultdict
from collections.abc import Callable, Iterator, Mapping, Sequence
from typing import Any

import aiohttp

from .geo import Punt, afstand_km
from .ndw import _Raster

NDW_URL = "https://opendata.ndw.nu/charging_point_locations.geojson.gz"
TOMTOM_URL = "https://api.tomtom.com/search/2/searchAlongRoute/electric%20vehicle%20station.json"
TOMTOM_LAADSTATION = "7309"  # categorie "electric vehicle station"
TOMTOM_MAX_PUNTEN = 200

BLOK = 1 << 18  # tekens per keer uitpakken
SNEL_KW = 50  # vanaf hier noemen we het een snellader
SNEL_MAX_KM = 1.5  # zo ver van de route mag een snellader liggen
DOEL_MAX_KM = 0.6  # zo ver mag een laadpaal van de afspraak liggen (lopen)
MAX_SNEL = 24
MAX_DOEL = 8
SAMEN_KM = 0.075  # palen van dezelfde aanbieder zo dicht bij elkaar zijn één plek
NL_VAK = 0.05  # graden; vakjes met een laadpaal van NDW horen bij Nederland
BUITENLAND_MIN_KM = 10
RESERVE = 0.1  # zelfde reserve als de laadcheck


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


def langs_route(
    data: bytes, punten: Sequence[Punt], bij_doel: bool = True
) -> tuple[list[dict[str, Any]], list[tuple[Punt, float]]]:
    """Laadpalen van NDW langs de route, en de routepunten (met km) die buiten Nederland liggen."""
    if len(punten) < 2:
        return [], []
    route = list(punten)
    km = _afstanden(route)
    raster = _Ruim(route)
    marge = 0.03
    zuid, noord = min(p[0] for p in route) - marge, max(p[0] for p in route) + marge
    west, oost = min(p[1] for p in route) - marge, max(p[1] for p in route) + marge
    snel: list[dict[str, Any]] = []
    doel: list[dict[str, Any]] = []
    nederland: set[tuple[int, int]] = set()
    for f in _stuks(data):
        try:
            lon, lat = (float(x) for x in f["geometry"]["coordinates"][:2])
            eig = f.get("properties") or {}
            if eig.get("country") == "NLD":
                nederland.add((int(lat / NL_VAK), int(lon / NL_VAK)))
            if not (zuid <= lat <= noord and west <= lon <= oost):
                continue
            if (stekker := _aansluiting(eig.get("availabilities"))) is None or not stekker[1]:
                continue
        except (KeyError, TypeError, ValueError):
            continue
        tot_doel = afstand_km((lat, lon), route[-1])
        dichtbij = bij_doel and tot_doel <= DOEL_MAX_KM
        if not dichtbij and stekker[0] < SNEL_KW:
            continue
        i = raster.dichtstbij((lat, lon), SNEL_MAX_KM)
        if i is None:
            continue
        paal = {
            "lat": round(lat, 5),
            "lon": round(lon, 5),
            "naam": eig.get("operator_name") or eig.get("owner_name") or "Laadpaal",
            "adres": eig.get("address") or "",
            "kw": stekker[0],
            "totaal": stekker[1],
            "vrij": stekker[2],
            "km": round(km[-1] if dichtbij else km[i], 1),
            "bij_doel": dichtbij,
            "lopen": round(tot_doel * 1000) if dichtbij else None,
            "bron": "NDW",
        }
        (doel if dichtbij else snel).append(paal)

    def in_nederland(p: Punt) -> bool:
        i, j = int(p[0] / NL_VAK), int(p[1] / NL_VAK)
        return any((i + a, j + b) in nederland for a in (-1, 0, 1) for b in (-1, 0, 1))

    buiten = [(p, km[i]) for i, p in enumerate(route) if not in_nederland(p)] if nederland else []
    doel = sorted(_samen(doel), key=lambda p: p["lopen"])[:MAX_DOEL]
    snel = _verspreid(_samen(snel), MAX_SNEL, 0, km[-1], lambda p: (p["vrij"] > 0, min(p["kw"], 300), p["totaal"]))
    return [*snel, *doel], buiten


def buitenland(buiten: Sequence[tuple[Punt, float]]) -> list[tuple[Punt, float]]:
    """Het stuk route buiten Nederland, uitgedund voor TomTom; leeg als het te kort is."""
    if len(buiten) < 2 or buiten[-1][1] - buiten[0][1] < BUITENLAND_MIN_KM:
        return []
    stap = max(1, -(-len(buiten) // (TOMTOM_MAX_PUNTEN - 1)))
    uit = list(buiten[::stap])
    return uit if uit[-1] == buiten[-1] else [*uit, buiten[-1]]


def lees_tomtom(data: Any, stuk: Sequence[tuple[Punt, float]], doel: Punt | None) -> list[dict[str, Any]]:
    """Antwoord van TomTom (Along Route Search) naar dezelfde vorm als NDW."""
    uit = []
    for r in (data or {}).get("results") or [] if isinstance(data, dict) else []:
        plek = r.get("position") or {}
        lat, lon = plek.get("lat"), plek.get("lon")
        if lat is None or lon is None:
            continue
        lat, lon = float(lat), float(lon)
        park = r.get("chargingPark") or {}
        park = park[0] if isinstance(park, list) and park else park
        stekkers = (park.get("connectors") if isinstance(park, dict) else None) or []
        kw = max((float(c.get("ratedPowerKW") or 0) for c in stekkers), default=0)
        if kw < SNEL_KW:
            continue
        poi = r.get("poi") or {}
        merk = next((b.get("name") for b in poi.get("brands") or [] if b.get("name")), None)
        dichtbij = doel is not None and afstand_km((lat, lon), doel) <= DOEL_MAX_KM
        km = min(stuk, key=lambda s: afstand_km((lat, lon), s[0]))[1]
        uit.append(
            {
                "lat": round(lat, 5),
                "lon": round(lon, 5),
                "naam": merk or poi.get("name") or "Snellader",
                "adres": (r.get("address") or {}).get("freeformAddress") or "",
                "kw": round(kw),
                "totaal": None,
                "vrij": None,
                "km": round(km, 1),
                "bij_doel": dichtbij,
                "lopen": round(afstand_km((lat, lon), doel) * 1000) if dichtbij and doel else None,
                "bron": "TomTom",
            }
        )
    return uit


async def haal_tomtom(
    sessie: aiohttp.ClientSession,
    sleutel: str,
    stuk: Sequence[tuple[Punt, float]],
    doel: Punt | None,
    timeout: float = 15,
) -> list[dict[str, Any]]:
    """Snelladers langs een stuk route. Fouten zonder sleutel in de tekst."""
    try:
        async with sessie.post(
            TOMTOM_URL,
            params={
                "key": sleutel,
                "maxDetourTime": "420",
                "limit": "20",
                "categorySet": TOMTOM_LAADSTATION,
                "minPowerKW": str(SNEL_KW),
                "spreadingMode": "plan",
            },
            json={"route": {"points": [{"lat": round(p[0], 5), "lon": round(p[1], 5)} for p, _ in stuk]}},
            timeout=aiohttp.ClientTimeout(total=timeout),
        ) as resp:
            if resp.status >= 400:
                raise RuntimeError(f"TomTom gaf HTTP {resp.status}")
            data = await resp.json(content_type=None)
    except (TimeoutError, aiohttp.ClientError, ValueError) as err:
        # Bewust zonder `from err`: de oorspronkelijke fout bevat de URL met sleutel.
        raise RuntimeError(f"TomTom niet bereikbaar ({type(err).__name__})") from None
    return lees_tomtom(data, stuk, doel)


def markeer(
    palen: Sequence[Mapping[str, Any]], laden: Mapping[str, Any] | None, km: float, terug: bool, nu: bool
) -> list[dict[str, Any]]:
    """Zet `tip` bij de plekken waar je het best kunt laden, als de laadcheck zegt dat het moet.

    Alleen plekken die je met deze accu haalt (met reserve). `nu`: je vertrekt zo, dus hoeveel er
    nu vrij zijn telt mee in de keuze.
    """
    uit = [{**p, "tip": False} for p in palen]
    if not laden or laden.get("status") not in ("heenreis", "terugreis"):
        return uit
    bereik, heen = float(laden["bereik"]) * (1 - RESERVE), float(laden.get("heen") or 0)
    # Heen: wat je in deze reeks al gereden hebt gaat eraf. Terug: de hele heenreis.
    bereik -= heen if terug else max(0.0, heen - km)
    onderweg = [p for p in uit if not p["bij_doel"] and p["kw"] >= SNEL_KW]
    if terug and bereik <= 0:
        haalbaar, van, tot = onderweg, 0.0, km  # onderweg al geladen: hoe vol is dan niet bekend
    else:
        haalbaar, tot = [p for p in onderweg if p["km"] <= bereik], min(bereik, km)
        van = tot * 0.4  # niet meteen na vertrek laden: dan past er nog weinig bij
        haalbaar = [p for p in haalbaar if p["km"] >= van] or haalbaar[-2:]

    def beste(p: Mapping[str, Any]) -> tuple[Any, ...]:
        return (not nu or p["vrij"] is None or p["vrij"] > 0, min(p["kw"], 300), p["totaal"] or 0)

    bij_afspraak = laden["status"] == "terugreis" and not terug
    for p in _verspreid(haalbaar, 2 if bij_afspraak else 4, van, tot, beste):
        p["tip"] = True
    if bij_afspraak:
        for p in sorted(
            (p for p in uit if p["bij_doel"]), key=lambda p: (nu and p["vrij"] == 0, p["lopen"] if p["lopen"] else 0)
        )[:2]:
            p["tip"] = True
    return uit
