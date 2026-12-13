"""Hoe druk is het per stuk route?

TomTom geeft alleen verkeersstukken (files, meldingen) voor *nu*. Voor een rit later die dag
of later in de week rekenen we de drukte zelf uit, net als de oude routepopup:

1. Verwachte snelheid per kilometer op A- en N-wegen (uit de reistijd per routepunt).
   A-weg onder 70/45/25 km/u, N-weg onder 45/28/15 km/u = iets drukker / druk / erg druk.
   Stadsstraten niet: daar zegt een lage snelheid niets (rotondes, stoplichten).
2. Dezelfde route 's nachts (rustig) naast de route op het rittijdstip: hoeveel keer zo lang
   duurt elke kilometer? 1,25× / 1,6× / 2,2× = iets drukker / druk / erg druk.
3. De verkeersstukken van TomTom zelf.

Het drukste van de drie telt. Niveaus: 0 rustig, 1 iets drukker, 2 druk, 3 erg druk.
Is de hele rit volgens TomTom rustig (minder dan 3 min extra), dan tellen 1 en 2 niet: anders
kleuren rotondes en stoplichten op een korte rit door de stad ten onrechte oranje.
"""

from __future__ import annotations

import bisect
import itertools
import math
import re
from collections.abc import Sequence
from typing import Any

from .tomtom import Route

VENSTER_M = 500  # halve breedte van het stuk waarover de snelheid wordt bepaald
GRENZEN = {"A": (70, 45, 25), "N": (45, 28, 15)}
FACTOREN = (1.25, 1.6, 2.2)
RUSTIG_EXTRA_MIN = 3  # minder extra over de hele rit: geen geschatte drukte (zoals 'Rustig' op de kaart)
WEG_MIN_M = 1000  # een weg krijgt een drukte-niveau als dat over minstens 1 km voorkomt


def afstanden(punten: Sequence[tuple[float, float]]) -> list[float]:
    """Afstand in meters vanaf het begin, per routepunt."""
    uit = [0.0]
    for (la0, lo0), (la1, lo1) in itertools.pairwise(punten):
        dx = (lo1 - lo0) * math.cos(math.radians(la0)) * 111320
        dy = (la1 - la0) * 110540
        uit.append(uit[-1] + math.hypot(dx, dy))
    return uit


def tijdcurve(route: Route, afst: list[float] | None = None) -> list[tuple[float, float]]:
    """[(meters vanaf start, seconden vanaf start)] uit de voortgang van TomTom."""
    afst = afst or afstanden(route.punten)
    if not afst:
        return []
    return [(afst[min(i, len(afst) - 1)], float(t)) for i, t in route.voortgang]


def _tijd_op(curve: list[tuple[float, float]], meter: float) -> float:
    if not curve:
        return 0.0
    ms = [c[0] for c in curve]
    j = bisect.bisect_left(ms, meter)
    if j <= 0:
        return curve[0][1]
    if j >= len(curve):
        return curve[-1][1]
    (d0, t0), (d1, t1) = curve[j - 1], curve[j]
    return t0 + (t1 - t0) * ((meter - d0) / (d1 - d0) if d1 > d0 else 0)


def wegsoort(weg: str) -> str:
    if re.match(r"^A\d", weg or ""):
        return "A"
    if re.match(r"^N\d", weg or ""):
        return "N"
    return ""


def _niveau_snelheid(v_kmh: float, soort: str) -> int:
    g = GRENZEN[soort]
    return 3 if v_kmh < g[2] else 2 if v_kmh < g[1] else 1 if v_kmh < g[0] else 0


def _niveau_factor(f: float) -> int:
    return 3 if f >= FACTOREN[2] else 2 if f >= FACTOREN[1] else 1 if f >= FACTOREN[0] else 0


def niveaus(route: Route, nacht: list[tuple[float, float]] | None = None, extra_min: float | None = None) -> list[int]:
    """Drukte-niveau (0-3) per routepunt.

    `nacht` is de tijdcurve van dezelfde route 's nachts (zie `tijdcurve`), of None.
    `extra_min` is de verwachte vertraging over de hele rit (rijtijd − rustig); onder de 3 min
    rekenen we geen eigen drukte uit, alleen de files van TomTom tellen dan.
    """
    n = len(route.punten)
    lv = [0] * n
    if n < 2:
        return lv
    afst = afstanden(route.punten)
    totaal = afst[-1]
    curve = tijdcurve(route, afst)
    schatten = extra_min is None or extra_min >= RUSTIG_EXTRA_MIN

    if schatten and len(curve) > 1:
        # 1. snelheid op A- en N-wegen
        for k in range(n):
            soort = wegsoort(route.weg_bij_index(k))
            if not soort:
                continue
            a, b = max(0.0, afst[k] - VENSTER_M), min(totaal, afst[k] + VENSTER_M)
            dt = _tijd_op(curve, b) - _tijd_op(curve, a)
            if dt <= 0 or b - a < 300:
                continue
            lv[k] = max(lv[k], _niveau_snelheid((b - a) / dt * 3.6, soort))

        # 2. vergelijken met dezelfde route 's nachts (alleen als die even lang is)
        if nacht and len(nacht) > 1 and abs(nacht[-1][0] - totaal) <= totaal * 0.03:
            schaal = totaal / nacht[-1][0] if nacht[-1][0] else 1.0
            nacht_s = [(d * schaal, t) for d, t in nacht]
            for k in range(n):
                a, b = max(0.0, afst[k] - VENSTER_M), min(totaal, afst[k] + VENSTER_M)
                dn = _tijd_op(nacht_s, b) - _tijd_op(nacht_s, a)
                if dn <= 0:
                    continue
                ds = _tijd_op(curve, b) - _tijd_op(curve, a)
                lv[k] = max(lv[k], _niveau_factor(ds / dn))

    # 3. verkeersstukken van TomTom
    for s in route.secties:
        m = int(s.get("niveau") or 0)
        vt = int(s.get("vertraging") or 0)
        if m in (1, 2, 3):
            niveau = m
        elif m == 4:  # 'onbekend' bij TomTom: op de vertraging af
            niveau = 3 if vt >= 300 else 2 if vt > 0 else 1
        else:
            niveau = 2 if s.get("soort") == "JAM" else 1
        for k in range(max(0, s.get("van", 0)), min(n, s.get("tot", 0))):
            lv[k] = max(lv[k], niveau)
    return lv


def stukken(lv: Sequence[int]) -> list[dict[str, int]]:
    """Aaneengesloten stukken met hetzelfde niveau (≥ 1): [{van, tot, niveau}]."""
    uit: list[dict[str, int]] = []
    k = 0
    while k < len(lv):
        if lv[k] <= 0:
            k += 1
            continue
        j = k
        while j + 1 < len(lv) and lv[j + 1] == lv[k]:
            j += 1
        uit.append({"van": k, "tot": min(j + 1, len(lv) - 1), "niveau": lv[k]})
        k = j + 1
    return uit


def per_weg(route: Route, lv: Sequence[int]) -> dict[str, int]:
    """Per weg (A12, N317) het hoogste niveau dat over minstens 1 km voorkomt."""
    afst = afstanden(route.punten)
    lengte: dict[str, list[float]] = {}
    for k in range(1, min(len(lv), len(afst))):
        w = route.weg_bij_index(k - 1)
        if not w:
            continue
        lengte.setdefault(w, [0.0, 0.0, 0.0, 0.0])[lv[k - 1]] += afst[k] - afst[k - 1]
    uit: dict[str, int] = {}
    for w, ls in lengte.items():
        for q in (3, 2, 1):
            if sum(ls[q:]) >= WEG_MIN_M:
                uit[w] = q
                break
    return uit


def samenvatting(
    route: Route, nacht: list[tuple[float, float]] | None, extra_min: float | None = None
) -> dict[str, Any]:
    lv = niveaus(route, nacht, extra_min)
    return {"stukken": stukken(lv), "wegen": per_weg(route, lv), "nacht": bool(nacht)}
