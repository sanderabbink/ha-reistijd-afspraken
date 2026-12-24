"""Laadpalen langs de route (NDW en TomTom)."""

import gzip
import json
from unittest.mock import MagicMock

import aiohttp
import pytest
from bronnen import laadpalen as lp
from bronnen import laadpalen_eu as eu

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


def langs(data, bij_doel=True):
    lijn = lp.Lijn(ROUTE, bij_doel)
    palen, grens = lp.langs_route(data, lijn)
    return lp.kies(palen, lijn.km[-1]), grens.buiten, grens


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
    palen, _, _ = langs(data)
    assert [(p["naam"], p["bij_doel"]) for p in palen] == [("Snel", False), ("Bij doel", True)]
    assert palen[0]["km"] == pytest.approx(22.2, abs=0.2) and palen[0]["adres"] == "Straat é 1"
    assert 200 < palen[1]["lopen"] < 350
    # Terug naar huis: geen gewone laadpalen bij de bestemming.
    assert [p["naam"] for p in langs(data, False)[0]] == ["Snel"]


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
    palen, _, _ = langs(pak(paal(52.0), paal(52.0002, kw=350)))
    assert [(p["totaal"], p["vrij"], p["kw"]) for p in palen] == [(8, 4, 350)]
    # Een andere aanbieder op dezelfde plek blijft apart.
    a, b = ({"lat": 52.0, "lon": 5.0, "naam": n, "kw": 300, "totaal": 2, "vrij": 1} for n in ("X", "Y"))
    assert len(lp._samen([a, b])) == 2


def test_verspreid_over_de_route():
    palen, _, _ = langs(pak(*(paal(51.8 + i * 0.005, naam=f"P{i}") for i in range(200))), False)
    assert len(palen) == lp.MAX_SNEL
    assert palen[0]["km"] < 10 and palen[-1]["km"] > 100


def _onderweg():
    return [
        {"naam": f"{km}", "km": km, "kw": 300, "totaal": 4, "vrij": vrij, "bij_doel": False, "lopen": None}
        for km, vrij in ((10, 4), (60, 0), (65, 2), (90, 4), (120, 4))
    ] + [{"naam": "doel", "km": 200, "kw": 11, "totaal": 2, "vrij": 1, "bij_doel": True, "lopen": 90}]


def _plan(laden, km=200, terug=False, nu=True, palen=None):
    uit, plan = lp.markeer(palen or _onderweg(), laden, km, terug, nu)
    return [x for _, x in sorted((p["stop"], p["km"]) for p in uit if p["stop"])], plan


def _tips(laden):
    return {p["naam"] for p in lp.markeer(_onderweg(), laden, 200, False, True)[0] if p["tip"]}


def _snelladers(*kms, **x):
    basis = {"kw": 300, "totaal": 4, "vrij": None, "bij_doel": False, "lopen": None}
    return [{"naam": str(k), "km": k, **basis, **x} for k in kms]


def test_beste_plekken_als_je_moet_laden():
    assert _tips(None) == set() and _plan({"status": "niet_nodig", "bereik": 600, "heen": 200}) == ([], None)
    # 100 km actieradius, 90 bruikbaar: niet te vroeg en niet te ver. Het alternatief is vrij.
    assert _tips({"status": "heenreis", "bereik": 100, "vol": 200, "heen": 200}) == {"90", "65", "doel"}
    # Alleen te weinig voor de terugreis: laden bij de afspraak of op de tweede helft, zonder stops.
    laden = {"status": "terugreis", "bereik": 250, "vol": 250, "heen": 200}
    assert _tips(laden) == {"120", "doel"}
    assert _plan(laden) == ([], {"stops": 0, "compleet": True, "om_de": None})
    # Terug: 270 bruikbaar min 200 heen = nog 70 km.
    assert _plan({"status": "terugreis", "bereik": 300, "vol": 300, "heen": 200}, terug=True)[0] == [65]
    # Eerder in de reeks al 150 km gereden: nog 75 km.
    assert _plan({"status": "heenreis", "bereik": 250, "vol": 250, "heen": 350})[0] == [65]
    # Lege accu: geen plek die je haalt.
    leeg = {"stops": 0, "compleet": False, "om_de": None}
    assert _plan({"status": "heenreis", "bereik": 0, "vol": 300, "heen": 200}) == ([], leeg)


def test_laadstops_op_afstand():
    """Elk stuk moet te halen zijn: eerst met de accu van nu, daarna met 80 % min de reserve."""
    palen = _snelladers(*range(20, 900, 20))
    laden = {"status": "heenreis", "bereik": 300, "vol": 400, "heen": 900}
    assert _plan(laden, 900, palen=palen) == ([260, 540, 820], {"stops": 3, "compleet": True, "om_de": None})
    # Een gat van ruim 400 km zonder snellader: dat zegt hij erbij.
    stops, plan = _plan(laden, 900, palen=_snelladers(100, 240, 700))
    assert stops == [240] and plan["compleet"] is False
    # Terug met een onbekende accu: van een geladen auto uitgaan.
    assert _plan(laden, 900, terug=True, palen=palen)[0] == [280, 560, 840]
    # Alleen een sensor met kilometers: hoe ver je met een volle accu komt is niet bekend.
    assert _plan({**laden, "vol": None}, 900, palen=palen)[0][:2] == [260, 440]


def test_laadstop_kiezen():
    laden = {"status": "heenreis", "bereik": 200, "vol": 400, "heen": 300}
    # Snel gaat voor groot en voor verder rijden, maar een losse paal met één laadpunt niet.
    palen = [*_snelladers(150, totaal=2), *_snelladers(170, totaal=1), *_snelladers(175, kw=50, totaal=20)]
    assert _plan(laden, 300, palen=palen)[0] == [150]
    # Even snel: dan de grotere plek.
    assert _plan(laden, 300, palen=[*_snelladers(150), *_snelladers(170, totaal=2)])[0] == [150]
    # Vol telt alleen als je zo vertrekt.
    palen = [*_snelladers(150), *_snelladers(170, vrij=0)]
    assert _plan(laden, 300, palen=palen)[0] == [150]
    assert _plan(laden, 300, nu=False, palen=palen)[0] == [170]


def test_snelste_bij_de_afspraak():
    def bij(naam, kw, lopen, **x):
        return {"naam": naam, "km": 200, "kw": kw, "totaal": 2, "vrij": 1, "bij_doel": True, "lopen": lopen, **x}

    palen = [
        bij("traag", 7, 20),
        bij("snel", 150, 500),
        bij("elf", 11, 90),
        bij("tweede", 11, 200),
        bij("vol", 300, 50, vrij=0),
    ]
    laden = {"status": "terugreis", "bereik": 250, "vol": 250, "heen": 200}

    def gekozen(nu):
        return {p["naam"] for p in lp.markeer(palen, laden, 200, False, nu)[0] if p["tip"]}

    assert gekozen(True) == {"snel", "elf"}
    assert gekozen(False) == {"snel", "vol"}  # pas later weg: of hij nu vol is zegt niets


def test_zonder_actieradius_om_de_200_km():
    palen = _snelladers(*range(20, 600, 20))
    assert _plan(None, 180, palen=palen) == ([], None)
    assert _plan(None, 550, palen=palen) == ([200, 400], {"stops": 2, "compleet": True, "om_de": 200})


def test_buitenland():
    # Alleen palen in de zuidelijke helft: de rest ligt "over de grens".
    _, buiten, grens = langs(pak(*(paal(51.8 + i * 0.002) for i in range(200))))
    # Aan de buurlanden vragen we alleen het stuk over de grens, nooit het Nederlandse deel.
    assert len(grens.stuk) >= len(buiten) and grens.stuk[0][0] > 52.15 and grens.doel == DOEL
    # Nederlandse laadpalen bij de bestemming: die ligt dus niet over de grens. Eén is een invoerfout.
    assert langs(pak(paal(DOEL[0] + 0.005), paal(DOEL[0] + 0.006)))[2].doel is None
    assert langs(pak(paal(DOEL[0] + 0.005)))[2].doel == DOEL
    # Zonder gegevens van NDW is alles onbekend, maar de eerste kilometers vanaf (of tot) huis gaan niet mee.
    assert langs(b"")[2].stuk[0] == ROUTE[3]
    terug = langs(b"", False)[2]
    assert terug.stuk[-1] == ROUTE[-4] and terug.doel is None
    stuk = lp.buitenland(buiten)
    assert stuk and stuk[-1][0] == DOEL and stuk[0][1] > 40
    assert lp.buitenland(buiten[:3]) == [] and lp.buitenland([]) == []
    assert len(lp.buitenland([((50 + i / 1000, 5.0), i / 10) for i in range(5000)])) <= lp.TOMTOM_MAX_PUNTEN + 1


def test_tomtom_lezen():
    def res(lat, kw, lijst=False, **poi):
        c = {"connectors": [{"ratedPowerKW": 3.7}, {"ratedPowerKW": kw}]}
        return {
            "poi": poi,
            "position": {"lat": lat, "lon": 5.0},
            "address": {"freeformAddress": "E19"},
            "chargingPark": [c] if lijst else c,
        }

    data = {
        "results": [res(52.3, 150, name="Total A", brands=[{"name": "Total"}]), res(DOEL[0], 350, True), res(52, 22)]
    }
    a, b = lp.lees_tomtom(data)
    assert (a["naam"], a["kw"], a["totaal"], a["bron"]) == ("Total", 150, None, "TomTom")
    assert (b["naam"], b["kw"]) == ("Laadpaal", 350)
    assert len(lp.lees_tomtom(data, 0)) == 3  # rond de bestemming ook de gewone
    a = lp.Lijn(ROUTE).plaats(a)
    assert a["km"] == pytest.approx(55.6, abs=1) and not a["bij_doel"]
    assert lp.lees_tomtom(None) == [] and lp.lees_tomtom({"results": [{}]}) == []


@pytest.mark.parametrize("doe", ["route", "doel"])
async def test_tomtom_fout_zonder_sleutel(doe):
    sessie = MagicMock()
    sessie.request.side_effect = aiohttp.ClientError("https://api.tomtom.com/?key=GEHEIM")
    with pytest.raises(RuntimeError) as fout:
        if doe == "route":
            await lp.haal_tomtom(sessie, "GEHEIM", [(ROUTE[0], 0.0), (DOEL, 111.0)])
        else:
            await lp.haal_tomtom_doel(sessie, "GEHEIM", DOEL)
    assert "GEHEIM" not in str(fout.value) and fout.value.__cause__ is None


# -- Buurlanden ---------------------------------------------------------------------------------


def _duits(aantal=2, kw=44, stekkers=("22", "22"), naam="Stadtwerke GmbH & Co. KG", status="In Betrieb", lat=52.0):
    a = {
        "Betreiber": naam,
        "Status": status,
        "Anzahl_Ladepunkte": aantal,
        "Nennleistung_Ladeeinrichtung__kW_": kw,
        "Straße": "Markt ",
        "Hausnummer": "0",
        "Ort": "Bocholt",
        **{f"Nennleistung_Stecker{i + 1}": s for i, s in enumerate(stekkers)},
    }
    return {"attributes": a, "geometry": {"x": 5.0, "y": lat}}


def test_duitsland_lezen():
    a, b = eu.lees_duitsland(
        {"features": [_duits(), _duits(kw=400, stekkers=("200; 50,5", None)), _duits(status="Außer Betrieb")]}
    )
    # 44 kW voor de paal is 22 kW per stekker; de rechtsvorm en huisnummer 0 vallen weg.
    assert (a["naam"], a["adres"], a["kw"], a["totaal"]) == ("Stadtwerke", "Markt, Bocholt", 22, 2)
    assert b["kw"] == 200
    assert eu.lees_duitsland({"features": [_duits(stekkers=())]})[0]["kw"] == 44
    assert eu.lees_duitsland(None) == []


def test_geen_wallbox_van_particulieren():
    rijen = [_duits(1, 11, ("11",), "Jan Voorbeeld", lat=DOEL[0]), _duits(2, 22, ("11", "11"), "Stad", lat=DOEL[0])]
    lijn = lp.Lijn(ROUTE)
    palen = [lijn.plaats(r) for r in eu.lees_duitsland({"features": rijen})]
    assert [p["naam"] for p in lp.kies(palen, 111)] == ["Stad"]


def test_vlaanderen_lezen():
    def punt(uniek, kw, **x):
        return {
            "id": uniek,
            "properties": {
                "uniek_identificatienummer": uniek,
                "uitbater": "Allego",
                "maximaal_vermogen_kw": kw,
                "adres": "Meir 1",
                "gemeente": "Antwerpen",
                "latitude": 52.0,
                "longitude": 5.0,
                "voorbehouden": "Nee",
                **x,
            },
        }

    data = {"features": [punt("A*1", 50), punt("A*1", 300), punt("A*2", 300), punt("B", 300, voorbehouden="Ja")]}
    rijen = eu.lees_vlaanderen(data)
    assert [(r["kw"], r["totaal"], r["adres"]) for r in rijen] == [(300, 1, "Meir 1, Antwerpen")] * 2
    (samen,) = lp.kies([lp.Lijn(ROUTE).plaats(r) for r in rijen], 111)
    assert (samen["totaal"], samen["vrij"], samen["bron"]) == (2, None, "MOW")


def test_frankrijk_lezen():
    rij = {
        "nom_enseigne": None,
        "nom_operateur": "Izivia",
        "adresse_station": "Aire  A1",
        "puissance_nominale": 150000,  # in watt ingevuld
        "id_pdc_itinerance": "FR1",
        "consolidated_latitude": 49.0,
        "consolidated_longitude": 2.5,
    }
    rijen = eu.lees_frankrijk(
        {"results": [rij, dict(rij), {**rij, "id_pdc_itinerance": "FR2"}, {**rij, "consolidated_latitude": None}]}
    )
    assert [(r["naam"], r["adres"], r["kw"]) for r in rijen] == [("Izivia", "Aire A1", 150)] * 2
    assert eu.lees_frankrijk({"results": [{**rij, "condition_acces": "Accès réservé"}]}) == []
    assert eu.lees_frankrijk({"error_code": "X"}) == [] and eu.lees_frankrijk(None) == []


def test_landen_en_vakken():
    assert eu.landen([(51.84, 6.61)]) == ["duitsland"] and eu.landen([(51.22, 4.4)]) == ["vlaanderen"]
    assert eu.landen([(48.86, 2.34)]) == ["frankrijk"] and eu.landen([(41.0, 2.0)]) == []
    v = eu.vakken(ROUTE, 1.5)
    assert 8 <= len(v) <= 12
    assert all(any(z <= lat <= n and w <= lon <= o for z, n, w, o in v) for lat, lon in ROUTE)
    assert len(eu.vakken([(43 + i / 100, 2.0) for i in range(800)], 1.5)) <= eu.MAX_VAKKEN
    assert len(eu.vakken([DOEL], 0.6)) == 1 and eu.vakken([], 1) == []


def test_zelfde_plek_uit_twee_bronnen():
    lijn = lp.Lijn(ROUTE)
    p = {"lat": 52.0, "lon": 5.0, "naam": "X", "adres": "", "kw": 300, "totaal": 4, "vrij": None, "bron": "MOW"}
    dubbel = [lijn.plaats(p), lijn.plaats({**p, "lat": 52.0005, "naam": "Y", "bron": "TomTom", "totaal": None})]
    assert [q["bron"] for q in lp.kies(dubbel, 111)] == ["MOW"]


async def test_vragen_per_land(monkeypatch):
    """Alleen het stuk in het land, en rond de bestemming alleen als die er ook ligt."""
    vragen = []

    async def json_(_sessie, methode, url, **kw):
        vragen.append((methode, url, kw.get("data") or kw.get("params")))
        return {"features": []}

    monkeypatch.setattr(eu, "_json", json_)
    maten = {"snel_kw": 50, "snel_km": 1.5, "doel_km": 0.6}
    keulen = [(51.8, 6.3), (51.8, 6.6), (50.94, 6.96)]
    await eu.haal_land(None, "duitsland", keulen, keulen[-1], **maten)
    assert [v[2]["geometryType"] for v in vragen] == ["esriGeometryPolyline", "esriGeometryPoint"]
    vragen.clear()
    await eu.haal_land(None, "duitsland", keulen, None, **maten)
    assert len(vragen) == 1
    vragen.clear()
    # Alleen een bestemming vlak over de grens.
    await eu.haal_land(None, "duitsland", [], keulen[-1], **maten)
    assert [v[2]["geometryType"] for v in vragen] == ["esriGeometryPoint"]
    vragen.clear()
    parijs = [(51.2, 4.4), (50.8, 3.2), (48.86, 2.34)]
    await eu.haal_land(None, "vlaanderen", parijs, parijs[-1], **maten)
    await eu.haal_land(None, "frankrijk", parijs, parijs[-1], **maten)
    vl, fr = vragen[0][2]["cql_filter"], vragen[1][2]["where"]
    assert vl.startswith("(maximaal_vermogen_kw>=50") and ") OR (longitude" not in vl.split("))")[-1]
    assert " or (consolidated_longitude>=2.33" in fr
    # Zonder groeperen weigert de bron meer dan 100 rijen.
    assert vragen[1][1].endswith("/records") and vragen[1][2]["group_by"] == vragen[1][2]["select"]
    vragen.clear()
    assert await eu.haal_land(None, "frankrijk", [(52.0, 5.0)], None, **maten) == [] and not vragen
