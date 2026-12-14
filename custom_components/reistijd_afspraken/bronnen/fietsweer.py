"""Wind en regen voor een fietsrit.

- Wind: uit de weer-entiteit (uurverwachting, of de huidige stand vlak voor vertrek). Per stuk
  route de component tegen de rijrichting in; dat kost (of scheelt) snelheid.
- Regen: Buienradar (open, per 5 minuten voor de komende 2 uur, voor het startpunt); verder
  vooruit de neerslag uit de uurverwachting.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any

import aiohttp

from .geo import Punt, afstand_km

BUIENRADAR_URL = "https://gpsgadget.buienradar.nl/data/raintext"
KOP = {"User-Agent": "ha-reistijd-afspraken (https://github.com/sanderabbink/ha-reistijd-afspraken)"}

# Hoeveel km/u snelheid je verliest per km/u tegenwind (en wint met de wind mee).
# Op een e-bike vangt de motor veel op.
# Ongeveer: windkracht 4 (25 km/u) recht tegen kost op een gewone fiets 16 → 11 km/u.
WIND_GEVOELIG = {"gewoon": 0.2, "racefiets": 0.25, "e-bike": 0.08}
SNELHEID = {"gewoon": 16.0, "e-bike": 23.0, "racefiets": 25.0}
DROOG_MM = 0.1

# Eenheden van wind_speed → km/u
NAAR_KMH = {"km/h": 1.0, "m/s": 3.6, "mph": 1.609344, "kn": 1.852, "ft/s": 1.09728}


def beaufort(kmh: float) -> int:
    grenzen = (1, 6, 12, 20, 29, 39, 50, 62, 75, 89, 103, 118)
    return next((i for i, g in enumerate(grenzen) if kmh < g), 12)


def _koers(a: Punt, b: Punt) -> float:
    """Kompasrichting van a naar b (0 = noord, met de klok mee)."""
    dy = b[0] - a[0]
    dx = (b[1] - a[1]) * math.cos(math.radians((a[0] + b[0]) / 2))
    return math.degrees(math.atan2(dx, dy)) % 360


def wind_langs_route(
    punten: Sequence[Punt], kmh: float, van_graden: float, fietstype: str = "gewoon"
) -> dict[str, Any] | None:
    """Gemiddelde tegenwind (km/u, negatief = mee) en de factor op de fietstijd."""
    if len(punten) < 2 or kmh <= 0:
        return None
    v = SNELHEID.get(fietstype, 16.0)
    k = WIND_GEVOELIG.get(fietstype, 0.2)
    totaal = tijd = tijd_rustig = tegen_km = 0.0
    tegen_som = 0.0
    for a, b in itertools.pairwise(punten):
        km = afstand_km(a, b)
        if km <= 0:
            continue
        # Wind 'van' een richting: komt hij van voren (zelfde richting als de koers), dan tegen.
        tegen = kmh * math.cos(math.radians(van_graden - _koers(a, b)))
        eff = min(1.3 * v, max(0.55 * v, v - k * tegen))
        totaal += km
        tijd += km / eff
        tijd_rustig += km / v
        tegen_som += tegen * km
        if tegen > 5:
            tegen_km += km
    if totaal <= 0:
        return None
    return {
        "kmh": round(kmh),
        "bft": beaufort(kmh),
        "van": round(van_graden) % 360,
        "tegen": round(tegen_som / totaal, 1),
        "tegen_deel": round(tegen_km / totaal, 2),
        "factor": round(tijd / tijd_rustig, 3),
    }


def _getal(x: Any) -> float | None:
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


_KOMPAS = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]
_RICHTINGEN = {r: i * 22.5 for i, r in enumerate(_KOMPAS)}


def _richting(x: Any) -> float | None:
    if (g := _getal(x)) is not None:
        return g
    if isinstance(x, str):
        return _RICHTINGEN.get(x.strip().upper().replace("O", "E").replace("Z", "S"))
    return None


def wind_op(
    moment: datetime,
    verwachting: Iterable[Mapping[str, Any]],
    huidig: Mapping[str, Any] | None,
    eenheid: str | None,
    nu: datetime,
) -> tuple[float, float] | None:
    """(km/u, richting waar hij vandaan komt) rond `moment`: het dichtstbijzijnde uur van de
    verwachting, of vlak voor vertrek de huidige stand van de weer-entiteit."""
    factor = NAAR_KMH.get(eenheid or "km/h", 1.0)
    beste: tuple[float, Mapping[str, Any]] | None = None
    for uur in verwachting:
        try:
            t = datetime.fromisoformat(str(uur.get("datetime")))
        except ValueError:
            continue
        afstand = abs((t - moment).total_seconds())
        if afstand <= 5400 and (beste is None or afstand < beste[0]):
            beste = (afstand, uur)
    bron = beste[1] if beste else (huidig if huidig and abs((moment - nu).total_seconds()) < 5400 else None)
    if not bron:
        return None
    kmh, richting = _getal(bron.get("wind_speed")), _richting(bron.get("wind_bearing"))
    if kmh is None or richting is None:
        return None
    return kmh * factor, richting


def lees_buienradar(tekst: str, nu: datetime) -> list[tuple[datetime, float]]:
    """'waarde|HH:MM' per regel → [(tijd, mm/u)]. Tijden zijn Nederlandse tijd; over middernacht heen."""
    uit: list[tuple[datetime, float]] = []
    vorig: datetime | None = None
    for regel in tekst.splitlines():
        try:
            waarde, hm = regel.strip().split("|")
            u, m = (int(x) for x in hm.split(":"))
            w = int(waarde)
        except ValueError:
            continue
        t = nu.replace(hour=u, minute=m, second=0, microsecond=0)
        # Na middernacht (of een lijst die morgen begint): een dag verder.
        if (vorig is None and t < nu - timedelta(hours=1)) or (vorig is not None and t < vorig):
            t += timedelta(days=1)
        vorig = t
        uit.append((t, 0.0 if w <= 0 else round(10 ** ((w - 109) / 32), 2)))
    return uit


def regen_tijdens(
    vertrek: datetime,
    aankomst: datetime,
    radar: Sequence[tuple[datetime, float]],
    verwachting: Iterable[Mapping[str, Any]],
) -> dict[str, Any] | None:
    """Regen tijdens de rit: van Buienradar als die de rit dekt, anders uit de uurverwachting."""
    if radar and radar[0][0] <= vertrek + timedelta(minutes=5) and radar[-1][0] >= aankomst - timedelta(minutes=5):
        rit = [mm for t, mm in radar if vertrek - timedelta(minutes=5) <= t <= aankomst]
        if not rit:
            return None
        hoogst = max(rit)
        uit: dict[str, Any] = {"bron": "Buienradar", "mm": hoogst, "droog": hoogst < DROOG_MM}
        if hoogst >= DROOG_MM:
            # Wanneer is het lang genoeg droog voor de hele rit (binnen de 2 uur van Buienradar)?
            duur = aankomst - vertrek
            for t, _ in radar:
                if t <= vertrek:
                    continue
                if all(mm < DROOG_MM for s, mm in radar if t <= s <= t + duur) and radar[-1][0] >= t + duur:
                    uit["droog_vanaf"] = t.isoformat()
                    break
        return uit
    uren = []
    for uur in verwachting:
        try:
            t = datetime.fromisoformat(str(uur.get("datetime")))
        except ValueError:
            continue
        if t + timedelta(hours=1) > vertrek and t < aankomst:
            uren.append(uur)
    if not uren:
        return None
    mm = max((_getal(u.get("precipitation")) or 0.0) for u in uren)
    kans = max((_getal(u.get("precipitation_probability")) or 0.0) for u in uren)
    regenachtig = any(str(u.get("condition")) in ("rainy", "pouring", "snowy", "snowy-rainy", "hail", "lightning-rainy")
                      for u in uren)
    droog = mm < DROOG_MM and not regenachtig
    return {"bron": "verwachting", "mm": round(mm, 1), "droog": droog, **({"kans": round(kans)} if kans else {})}


async def haal_buienradar(sessie: aiohttp.ClientSession, punt: Punt, timeout: float = 10) -> str:
    async with sessie.get(
        BUIENRADAR_URL,
        params={"lat": f"{punt[0]:.2f}", "lon": f"{punt[1]:.2f}"},
        headers=KOP,
        timeout=aiohttp.ClientTimeout(total=timeout),
    ) as resp:
        resp.raise_for_status()
        return await resp.text()
