"""Laadpalen over de grens uit open data, zonder sleutel: Duitsland, Vlaanderen en Frankrijk.

Elke bron kan op plek zoeken, dus we vragen alleen wat langs de route ligt. Alle drie geven een
rij per laadpunt of paal; `laadpalen.py` voegt die samen tot één plek.
"""

from __future__ import annotations

import itertools
import json
import re
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from typing import Any

import aiohttp

from .geo import Punt, afstand_km

DUITSLAND_URL = "https://services2.arcgis.com/jUpNdisbWqRpMo35/arcgis/rest/services/Ladesaeulen_in_Deutschland/FeatureServer/0/query"
VLAANDEREN_URL = "https://geoserver.gis.cloud.mow.vlaanderen.be/geoserver/beleid/wfs"
FRANKRIJK_URL = "https://public.opendatasoft.com/api/explore/v2.1/catalog/datasets/mobilityref-france-irve-220/records"
# Losse rijen gaan per 100; gegroepeerd op dezelfde velden mogen het er 20.000 in één vraag zijn.
FRANKRIJK_VELDEN = (
    "nom_enseigne,nom_operateur,adresse_station,puissance_nominale,id_pdc_itinerance,condition_acces,"
    "consolidated_latitude,consolidated_longitude"
)
FRANKRIJK_MAX = 20000

# Ruwe kaders (zuid, noord, west, oost): te ruim kost hooguit een lege zoekvraag.
KADERS = {
    "duitsland": (47.2, 55.1, 5.86, 15.1),
    "vlaanderen": (50.67, 51.51, 2.5, 5.93),
    "frankrijk": (42.3, 51.1, -5.2, 8.3),
}
VAK_KM = 12  # per zoveel kilometer route één zoekvak
MAX_VAKKEN = 40
MAX_PUNTEN = 200

Rij = dict[str, Any]


def landen(punten: Iterable[Punt]) -> list[str]:
    """Door welke landen (ruw) deze punten gaan."""
    lijst = list(punten)
    return [land for land, (z, n, w, o) in KADERS.items() if any(z <= lat <= n and w <= lon <= o for lat, lon in lijst)]


def _in_land(punten: Sequence[Punt], land: str) -> list[Punt]:
    z, n, w, o = KADERS[land]
    return [p for p in punten if z <= p[0] <= n and w <= p[1] <= o]


def vakken(punten: Sequence[Punt], marge_km: float) -> list[tuple[float, float, float, float]]:
    """De route als rij kleine vakken (zuid, noord, west, oost)."""
    if not punten:
        return []
    lengte = sum(afstand_km(a, b) for a, b in itertools.pairwise(punten))
    stap = max(VAK_KM, lengte / MAX_VAKKEN * 1.05)
    lat_m, lon_m = marge_km / 111, marge_km / 68
    uit, groep, km = [], [punten[0]], 0.0
    for a, b in zip(punten, [*punten[1:], None], strict=True):
        if b is not None:
            groep.append(b)
            km += afstand_km(a, b)
        if b is None or km >= stap:
            lats, lons = [p[0] for p in groep], [p[1] for p in groep]
            uit.append((min(lats) - lat_m, max(lats) + lat_m, min(lons) - lon_m, max(lons) + lon_m))
            groep, km = groep[-1:], 0.0
    return uit


def _net(tekst: Any) -> str:
    return " ".join(str(tekst or "").split())


def _rij(lat: Any, lon: Any, naam: Any, adres: str, kw: Any, aantal: Any, bron: str) -> Rij | None:
    try:
        vermogen = float(kw or 0)
        uit = {"lat": float(lat), "lon": float(lon), "totaal": int(aantal or 0)}
    except (TypeError, ValueError):
        return None
    if vermogen > 1000:  # soms in watt ingevuld
        vermogen /= 1000
    if uit["totaal"] <= 0:
        return None
    return {
        **uit,
        "naam": _net(naam) or "Laadpaal",
        "adres": _net(adres).replace(" ,", ",").strip(" ,"),
        "kw": round(vermogen),
        "bron": bron,
    }


async def _json(sessie: aiohttp.ClientSession, methode: str, url: str, **kw: Any) -> Any:
    async with sessie.request(methode, url, timeout=aiohttp.ClientTimeout(total=20), **kw) as resp:
        resp.raise_for_status()
        return await resp.json(content_type=None)


# -- Duitsland: Ladesäulenregister van de Bundesnetzagentur -------------------------------------


_RECHTSVORM = re.compile(r"\s+(GmbH|gGmbH|mbH|AG|SE|KG|KGaA|AöR|AdöR|e\.\s?K)\b.*$")


def _stekker_kw(a: Mapping[str, Any]) -> float:
    """Vermogen van de snelste stekker. Het register geeft voor de paal het totaal: 44 kW is 2 x 22."""
    getallen = [
        float(x.replace(",", "."))
        for i in range(1, 7)
        for x in re.findall(r"\d+(?:[.,]\d+)?", str(a.get(f"Nennleistung_Stecker{i}") or ""))
    ]
    return max(getallen, default=0) or float(a.get("Nennleistung_Ladeeinrichtung__kW_") or 0)


def lees_duitsland(data: Any) -> list[Rij]:
    uit = []
    for f in (data or {}).get("features") or []:
        a, g = f.get("attributes") or {}, f.get("geometry") or {}
        if a.get("Status") not in (None, "In Betrieb"):
            continue
        nummer = str(a.get("Hausnummer") or "")
        adres = f"{a.get('Straße') or ''} {'' if nummer == '0' else nummer}, {a.get('Ort') or ''}"
        rij = _rij(
            g.get("y"),
            g.get("x"),
            _RECHTSVORM.sub("", _net(a.get("Anzeigename__Karte_") or a.get("Betreiber"))),
            adres,
            _stekker_kw(a),
            a.get("Anzahl_Ladepunkte"),
            "Bundesnetzagentur",
        )
        if rij:
            uit.append(rij)
    return uit


async def duitsland(
    sessie: aiohttp.ClientSession,
    punten: Sequence[Punt],
    doel: Punt | None,
    snel_kw: int,
    snel_km: float,
    doel_km: float,
) -> list[Rij]:
    basis = {
        "inSR": "4326",
        "outSR": "4326",
        "units": "esriSRUnit_Meter",
        "outFields": "OBJECTID,Betreiber,Anzeigename__Karte_,Status,Anzahl_Ladepunkte,"
        "Nennleistung_Ladeeinrichtung__kW_,Straße,Hausnummer,Ort,"
        + ",".join(f"Nennleistung_Stecker{i}" for i in range(1, 7)),
        "f": "json",
    }
    vragen = []
    if punten:
        stap = max(1, -(-len(punten) // MAX_PUNTEN))
        lijn = [[round(lon, 5), round(lat, 5)] for lat, lon in [*punten[::stap], punten[-1]]]
        vragen.append(
            {
                **basis,
                "where": f"Nennleistung_Ladeeinrichtung__kW_>={snel_kw}",
                "geometry": json.dumps({"paths": [lijn], "spatialReference": {"wkid": 4326}}),
                "geometryType": "esriGeometryPolyline",
                "distance": str(round(snel_km * 1000 + 500)),  # de lijn is uitgedund: iets ruimer zoeken
            }
        )
    if doel is not None:
        vragen.append(
            {
                **basis,
                "where": "1=1",
                "geometry": f"{doel[1]:.5f},{doel[0]:.5f}",
                "geometryType": "esriGeometryPoint",
                "distance": str(round(doel_km * 1000)),
            }
        )
    # Een snellader bij de bestemming zit in beide antwoorden: op nummer ontdubbelen.
    samen: dict[Any, Any] = {}
    for vraag in vragen:
        for f in (await _json(sessie, "POST", DUITSLAND_URL, data=vraag) or {}).get("features") or []:
            samen.setdefault((f.get("attributes") or {}).get("OBJECTID"), f)
    return lees_duitsland({"features": list(samen.values())})


# -- Vlaanderen: laadpunten van het departement MOW ----------------------------------------------


def lees_vlaanderen(data: Any) -> list[Rij]:
    uit: dict[str, Rij] = {}
    for f in (data or {}).get("features") or []:
        a = f.get("properties") or {}
        if str(a.get("voorbehouden") or "Nee").lower() == "ja":
            continue
        adres = f"{a.get('adres') or ''}, {a.get('gemeente') or ''}"
        rij = _rij(
            a.get("latitude"), a.get("longitude"), a.get("uitbater"), adres, a.get("maximaal_vermogen_kw"), 1, "MOW"
        )
        # Een laadpunt met twee stekkers staat er dubbel in.
        if rij:
            sleutel = str(a.get("uniek_identificatienummer") or f.get("id"))
            if sleutel not in uit or rij["kw"] > uit[sleutel]["kw"]:
                uit[sleutel] = rij
    return list(uit.values())


async def vlaanderen(
    sessie: aiohttp.ClientSession,
    punten: Sequence[Punt],
    doel: Punt | None,
    snel_kw: int,
    snel_km: float,
    doel_km: float,
) -> list[Rij]:
    def vak(v: tuple[float, float, float, float]) -> str:
        z, n, w, o = v
        return f"(longitude>={w:.4f} AND longitude<={o:.4f} AND latitude>={z:.4f} AND latitude<={n:.4f})"

    delen = [vak(v) for v in vakken([doel] if doel else [], doel_km)]
    if punten:
        route = " OR ".join(vak(v) for v in vakken(punten, snel_km))
        delen.insert(0, f"(maximaal_vermogen_kw>={snel_kw} AND ({route}))")
    data = {
        "service": "WFS",
        "version": "2.0.0",
        "request": "GetFeature",
        "typeNames": "beleid:laadpunten_public",
        "outputFormat": "application/json",
        "srsName": "EPSG:4326",
        "count": "5000",
        "cql_filter": " OR ".join(delen),
    }
    return lees_vlaanderen(await _json(sessie, "POST", VLAANDEREN_URL, data=data))


# -- Frankrijk: IRVE-bestand van data.gouv.fr ----------------------------------------------------


def lees_frankrijk(data: Any) -> list[Rij]:
    uit: dict[str, Rij] = {}
    for i, a in enumerate((data or {}).get("results") or []):
        if "réserv" in str(a.get("condition_acces") or "").lower():
            continue  # alleen voor een bedrijf of bewoners
        rij = _rij(
            a.get("consolidated_latitude"),
            a.get("consolidated_longitude"),
            a.get("nom_enseigne") or a.get("nom_operateur"),
            str(a.get("adresse_station") or ""),
            a.get("puissance_nominale"),
            1,
            "data.gouv.fr",
        )
        # Hetzelfde laadpunt kan door meer partijen zijn aangeleverd.
        if rij:
            uit.setdefault(str(a.get("id_pdc_itinerance") or i), rij)
    return list(uit.values())


async def frankrijk(
    sessie: aiohttp.ClientSession,
    punten: Sequence[Punt],
    doel: Punt | None,
    snel_kw: int,
    snel_km: float,
    doel_km: float,
) -> list[Rij]:
    def vak(v: tuple[float, float, float, float]) -> str:
        z, n, w, o = v
        lat, lon = "consolidated_latitude", "consolidated_longitude"
        return f"({lon}>={w:.3f} and {lon}<={o:.3f} and {lat}>={z:.3f} and {lat}<={n:.3f})"

    delen = [vak(v) for v in vakken([doel] if doel else [], doel_km)]
    if punten:
        route = " or ".join(vak(v) for v in vakken(punten, snel_km))
        delen.insert(0, f"(puissance_nominale>={snel_kw} and ({route}))")
    params = {
        "where": " or ".join(delen),
        "select": FRANKRIJK_VELDEN,
        "group_by": FRANKRIJK_VELDEN,
        "limit": str(FRANKRIJK_MAX),
    }
    return lees_frankrijk(await _json(sessie, "GET", FRANKRIJK_URL, params=params))


_BRONNEN: Mapping[str, Callable[..., Awaitable[list[Rij]]]] = {
    "duitsland": duitsland,
    "vlaanderen": vlaanderen,
    "frankrijk": frankrijk,
}


async def haal_land(
    sessie: aiohttp.ClientSession,
    land: str,
    punten: Sequence[Punt],
    doel: Punt | None,
    *,
    snel_kw: int,
    snel_km: float,
    doel_km: float,
) -> list[Rij]:
    """Laadpalen in één land: snelladers langs de route en alles rond de bestemming."""
    stuk = _in_land(punten, land)
    if doel is not None and not _in_land([doel], land):
        doel = None
    if not stuk and doel is None:
        return []
    return await _BRONNEN[land](sessie, stuk, doel, snel_kw, snel_km, doel_km)
