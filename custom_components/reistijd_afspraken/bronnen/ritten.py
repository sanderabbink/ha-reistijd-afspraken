"""Leren van eigen ritten: welke afspraak is een rit, en de spitsfactor.

Overgenomen uit de automation 'Ritten naar afspraken bijhouden' en sensor.rit_ervaring.
"""

from __future__ import annotations

import statistics
from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta
from typing import Any

from .rekenen import Venster, _als_datetime, is_spits

MIN_RITTEN_VOOR_FACTOR = 3
LAATSTE_RITTEN = 10


def rit_voor_vertrek(
    afspraken: Iterable[Mapping[str, Any]], nu: datetime, venster_min: int = 30
) -> dict[str, Any] | None:
    """De afspraak waarvoor je vanaf huis rond de berekende vertrektijd (± 30 min) weggaat."""
    for a in afspraken:
        if not a.get("vanaf_huis") or not isinstance(a.get("naar"), Mapping):
            continue
        if a["naar"].get("lat") is None:
            continue
        v = _als_datetime(a.get("vertrek"))
        if v is not None and abs(v - nu) <= timedelta(minutes=venster_min):
            return dict(a)
    return None


def maak_rit(
    afspraak: Mapping[str, Any],
    vertrokken: datetime,
    aangekomen: datetime,
    vensters: Iterable[Venster],
) -> dict[str, Any] | None:
    """Rit-record zoals in sensor.rit_ervaring; None als de rit niet geloofwaardig is."""
    werkelijk = round((aangekomen - vertrokken).total_seconds() / 60)
    tomtom = int(afspraak.get("minuten_tomtom") or afspraak.get("minuten") or 0)
    rustig = int(afspraak.get("minuten_rustig") or afspraak.get("minuten") or 0)
    # Zelfde grenzen als de automation: tussen 0,6× en 4× + 15 min de rustige rijtijd.
    if rustig <= 0 or not (rustig * 0.6 <= werkelijk <= rustig * 4 + 15):
        return None
    return {
        "datum": vertrokken.strftime("%Y-%m-%d"),
        "vertrek": vertrokken.strftime("%H:%M"),
        "spits": is_spits(vertrokken, vensters),
        "km": afspraak.get("km", 0),
        "rustig": rustig,
        "tomtom": tomtom,
        "werkelijk": werkelijk,
        "spits_extra": int(afspraak.get("spits_extra") or 0),
        "ndw_extra": int(afspraak.get("ndw_extra") or 0),
        "voorspeld": int(afspraak.get("minuten") or 0),
    }


def spitsfactor(ritten: Iterable[Mapping[str, Any]]) -> float | None:
    """Hoeveel meer vertraging je echt hebt dan TomTom verwacht, in de spits.

    Per spitsrit: (werkelijk − rustig) / (tomtom − rustig). Mediaan van de laatste
    10 spitsritten met minstens 3 min verwachte vertraging, begrensd op 1–3.
    Te weinig ritten (< 3): None, dan rekent de integratie met 2.
    """
    factoren = []
    for r in ritten:
        try:
            rustig, tomtom, echt = int(r["rustig"]), int(r["tomtom"]), int(r["werkelijk"])
        except (KeyError, TypeError, ValueError):
            continue
        if not r.get("spits") or tomtom - rustig < 3:
            continue
        factoren.append((echt - rustig) / (tomtom - rustig))
    factoren = factoren[-LAATSTE_RITTEN:]
    if len(factoren) < MIN_RITTEN_VOOR_FACTOR:
        return None
    return round(min(max(statistics.median(factoren), 1.0), 3.0), 2)
