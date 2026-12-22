"""Laadpalen langs de route (NDW en TomTom)."""

import gzip
import json
from unittest.mock import MagicMock

import aiohttp
import pytest
from bronnen import laadpalen as lp

# Recht naar het noorden: 101 punten, ± 111 km.
ROUTE = [(51.8 + i * 0.01, 5.0) for i in range(101)]
DOEL = ROUTE[-1]


def paal(lat, lon=5.0, kw=300, totaal=4, vrij=2, naam="Snel", land="NLD", soort="CCS", **extra):
    rij = {"total": totaal, "available": vrij, "power_max": kw * 1000.0, "connector_type": soort}
    return {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [lon, lat]},
        "properties": {
            "country": land,
            "operator_name": naam,
            "address": "Straat é 1",
            "availabilities": [rij],
            **extra,
        },
    }


def pak(*palen, **boven):
    return gzip.compress(json.dumps({"type": "FeatureCollection", **boven, "features": list(palen)}).encode())


def test_snelladers_en_laadpalen_bij_de_afspraak():
    data = pak(
        paal(52.0),
        paal(52.1, lon=5.05),  # 3,4 km van de weg
        paal(52.2, kw=11, naam="Straat"),  # gewone paal onderweg
        paal(DOEL[0], lon=5.004, kw=11, naam="Bij doel"),
        paal(52.3, totaal=0),
        {"type": "Feature", "geometry": None, "properties": {}},
    )
    palen, _ = lp.langs_route(data, ROUTE)
    assert [(p["naam"], p["bij_doel"]) for p in palen] == [("Snel", False), ("Bij doel", True)]
    assert palen[0]["km"] == pytest.approx(22.2, abs=0.2) and palen[0]["adres"] == "Straat é 1"
    assert 200 < palen[1]["lopen"] < 350
    # Terug naar huis: geen gewone laadpalen bij de bestemming.
    assert [p["naam"] for p in lp.langs_route(data, ROUTE, bij_doel=False)[0]] == ["Snel"]


@pytest.mark.parametrize("blok", [7, 100, 1 << 18])
def test_lezen_in_blokken(monkeypatch, blok):
    monkeypatch.setattr(lp, "BLOK", blok)
    stukken = list(lp._stuks(pak(*(paal(52 + i / 100) for i in range(20)), crs={"type": "name"})))
    assert len(stukken) == 20
    assert list(lp._stuks(gzip.compress(b"{}"))) == []


def test_stekkers_en_samenvoegen():
    # CCS en CHAdeMO op dezelfde palen niet dubbel tellen; de trage aansluiting telt niet mee.
    rijen = [
        {"total": 4, "available": 1, "power_max": 300000.0, "connector_type": "CCS"},
        {"total": 2, "available": 1, "power_max": 50000.0, "connector_type": "CHADEMO"},
        {"total": 10, "available": 9, "power_max": 11000.0, "connector_type": "T2"},
    ]
    assert lp._aansluiting(rijen) == (300, 4, 1)
    assert lp._aansluiting([]) is None
    palen, _ = lp.langs_route(pak(paal(52.0), paal(52.0002, kw=350)), ROUTE)
    assert [(p["totaal"], p["vrij"], p["kw"]) for p in palen] == [(8, 4, 350)]
    # Een andere aanbieder op dezelfde plek blijft apart.
    a, b = ({"lat": 52.0, "lon": 5.0, "naam": n, "kw": 300, "totaal": 2, "vrij": 1} for n in ("X", "Y"))
    assert len(lp._samen([a, b])) == 2


def test_verspreid_over_de_route():
    palen, _ = lp.langs_route(pak(*(paal(51.8 + i * 0.005, naam=f"P{i}") for i in range(200))), ROUTE, False)
    assert len(palen) == lp.MAX_SNEL
    assert palen[0]["km"] < 10 and palen[-1]["km"] > 100


def _onderweg():
    return [
        {"naam": f"{km}", "km": km, "kw": 300, "totaal": 4, "vrij": vrij, "bij_doel": False, "lopen": None}
        for km, vrij in ((10, 4), (60, 0), (65, 2), (90, 4), (120, 4))
    ] + [{"naam": "doel", "km": 200, "kw": 11, "totaal": 2, "vrij": 1, "bij_doel": True, "lopen": 90}]


def _tips(laden, terug=False, nu=True):
    return [p["naam"] for p in lp.markeer(_onderweg(), laden, 200, terug, nu) if p["tip"]]


def test_beste_plekken_als_je_moet_laden():
    assert _tips(None) == [] and _tips({"status": "niet_nodig", "bereik": 600, "heen": 200}) == []
    # 100 km actieradius, 90 bruikbaar: niet te vroeg, niet te ver, en liever een plek die vrij is.
    heen = _tips({"status": "heenreis", "bereik": 100, "heen": 200})
    assert "120" not in heen and "10" not in heen and "90" in heen and "65" in heen
    # Alleen te weinig voor de terugreis: ook laden bij de afspraak.
    assert "doel" in _tips({"status": "terugreis", "bereik": 250, "heen": 200})
    # Terug: 270 bruikbaar min 200 heen = nog 70 km.
    terug = _tips({"status": "terugreis", "bereik": 300, "heen": 200}, terug=True)
    assert terug and set(terug) <= {"60", "65"}
    # Eerder in de reeks al 150 km gereden.
    assert set(_tips({"status": "heenreis", "bereik": 250, "heen": 350})) <= {"60", "65"}
    # Lege accu: geen plek die je haalt.
    assert _tips({"status": "heenreis", "bereik": 0, "heen": 200}) == []


def test_buitenland():
    # Alleen palen in de zuidelijke helft: de rest ligt "over de grens".
    _, buiten = lp.langs_route(pak(*(paal(51.8 + i * 0.02) for i in range(20))), ROUTE)
    stuk = lp.buitenland(buiten)
    assert stuk and stuk[-1][0] == DOEL and stuk[0][1] > 40
    assert lp.buitenland(buiten[:3]) == [] and lp.buitenland([]) == []
    assert len(lp.buitenland([((50 + i / 1000, 5.0), i / 10) for i in range(5000)])) <= lp.TOMTOM_MAX_PUNTEN + 1


def test_tomtom_lezen():
    stuk = [(p, i * 1.11) for i, p in enumerate(ROUTE)]

    def res(lat, kw, park=dict, **poi):
        c = {"connectors": [{"ratedPowerKW": 11}, {"ratedPowerKW": kw}]}
        return {
            "poi": poi,
            "position": {"lat": lat, "lon": 5.0},
            "address": {"freeformAddress": "E19"},
            "chargingPark": c if park is dict else [c],
        }

    data = {
        "results": [res(52.3, 150, name="Total A", brands=[{"name": "Total"}]), res(DOEL[0], 350, list), res(52, 22)]
    }
    a, b = lp.lees_tomtom(data, stuk, DOEL)
    assert (a["naam"], a["kw"], a["totaal"], a["bij_doel"], a["bron"]) == ("Total", 150, None, False, "TomTom")
    assert a["km"] == pytest.approx(55.5, abs=1)
    assert (b["naam"], b["bij_doel"], b["lopen"]) == ("Snellader", True, 0)
    assert lp.lees_tomtom(None, stuk, None) == [] and lp.lees_tomtom({"results": [{}]}, stuk, None) == []


async def test_tomtom_fout_zonder_sleutel():
    sessie = MagicMock()
    sessie.post.side_effect = aiohttp.ClientError("https://api.tomtom.com/?key=GEHEIM")
    with pytest.raises(RuntimeError) as fout:
        await lp.haal_tomtom(sessie, "GEHEIM", [(ROUTE[0], 0.0), (DOEL, 111.0)], DOEL)
    assert "GEHEIM" not in str(fout.value) and fout.value.__cause__ is None
