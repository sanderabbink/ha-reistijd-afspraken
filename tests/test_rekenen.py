from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from bronnen import rekenen
from bronnen.tomtom import Route

TZ = ZoneInfo("Europe/Amsterdam")
VENSTERS = rekenen.parse_spitstijden("07:00-09:00, 16:00-18:30")


def test_spitstijden_lezen():
    assert VENSTERS == [(420, 540), (960, 1110)]
    with pytest.raises(ValueError):
        rekenen.parse_spitstijden("7-9")
    with pytest.raises(ValueError):
        rekenen.parse_spitstijden("09:00-07:00")


def test_spits_grenzen_en_weekend():
    vr = datetime(2026, 12, 18, 9, 0, tzinfo=TZ)  # vrijdag
    assert rekenen.is_spits(vr, VENSTERS)
    assert not rekenen.is_spits(vr + timedelta(minutes=1), VENSTERS)
    assert not rekenen.is_spits(datetime(2026, 12, 19, 8, 0, tzinfo=TZ), VENSTERS)  # zaterdag


def test_spits_extra_begrensd():
    vr = datetime(2026, 12, 18, 8, 0, tzinfo=TZ)
    assert rekenen.spits_extra(47, 32, vr, VENSTERS, None) == 15  # factor 2
    assert rekenen.spits_extra(47, 32, vr, VENSTERS, 2.5) == 22
    assert rekenen.spits_extra(120, 40, vr, VENSTERS, 3) == 30  # max 30
    assert rekenen.spits_extra(30, 32, vr, VENSTERS, 2) == 0
    assert rekenen.spits_extra(47, 32, vr.replace(hour=11), VENSTERS, 2) == 0


def test_kerstdiner_gelijk_aan_huidige_sensor():
    """Echte afspraak uit sensor.reistijd_volgende_afspraak (13-12-2026)."""
    nu = datetime(2026, 12, 13, 20, 0, 0, 464760, tzinfo=TZ)
    k = {
        "titel": "Kerstdiner Stadsvilla Sonsbeek",
        "start": "2026-12-18T17:00:00+01:00",
        "locatie": "Tellegenlaan 3, 6814 BT Arnhem, Nederland",
    }
    route = Route(32, 25, 35.5, ["Dorpsstraat", "Kerkweg", "N317", "N316", "A18", "A12", "N784", "Tellegenlaan"])
    a = rekenen.bouw_afspraak(
        k,
        route,
        nu=nu,
        marge=10,
        van=(52.0907, 5.1214),
        naar={"lat": 51.98962, "lon": 5.90529, "naam": "Tellegenlaan 3, 6814BT Arnhem"},
        vensters=VENSTERS,
        spitsfactor=None,
        tijdzone=TZ,
    )
    assert a["minuten"] == 39
    assert a["spits_extra"] == 7
    assert a["ndw_extra"] == 0 and a["regen_extra"] == 0
    assert a["route"] == "A18; A12"
    assert a["aankomst"] == "2026-12-18T16:50:00+01:00"
    assert a["vertrek"] == "2026-12-18T16:11:00+01:00"
    assert a["vanaf_huis"] is True
    assert a["minuten_rustig"] == 25
    assert list(a) == [
        "titel",
        "start",
        "locatie",
        "minuten",
        "regen_extra",
        "minuten_tomtom",
        "spits_extra",
        "ndw_extra",
        "ndw_km",
        "meetbron",
        "minuten_rustig",
        "berekend",
        "bron",
        "voorspeld",
        "vanaf_huis",
        "km",
        "route",
        "marge",
        "van",
        "naar",
        "adres",
        "straten",
        "aankomst",
        "vertrek",
        "vervoer",
    ]


def test_ndw_wint_van_spits_als_groter():
    nu = datetime(2026, 12, 18, 7, 0, tzinfo=TZ)
    k = {"titel": "Werk", "start": "2026-12-18T08:30:00+01:00", "locatie": "x"}
    a = rekenen.bouw_afspraak(
        k,
        Route(40, 30, 50.0, ["A12"]),
        nu=nu,
        marge=10,
        van=(52, 6),
        naar={"lat": 52.1, "lon": 5.9},
        vensters=VENSTERS,
        spitsfactor=1.5,
        ndw={"ok": True, "extra": 12, "km": 8},
        tijdzone=TZ,
    )
    assert a["spits_extra"] == 5 and a["ndw_extra"] == 12 and a["ndw_km"] == 8
    assert a["meetbron"] == "NDW"  # zonder bronnen: NDW, zoals voorheen
    assert a["minuten"] == 52
    assert a["vanaf_huis"] is False  # binnen 2 uur en niets meegegeven: zoals het oude script
    b = rekenen.bouw_afspraak(
        k,
        Route(40, 30, 50.0, ["A12"]),
        nu=nu,
        marge=10,
        van=(52, 6),
        naar={"lat": 52.1, "lon": 5.9},
        vensters=VENSTERS,
        spitsfactor=1.5,
        tijdzone=TZ,
        vanaf_huis=True,
    )
    assert b["vanaf_huis"] is True
    assert b["meetbron"] is None
    c = rekenen.bouw_afspraak(
        k,
        Route(40, 30, 50.0, ["A12"]),
        nu=nu,
        marge=10,
        van=(52, 6),
        naar={"lat": 52.1, "lon": 5.9},
        vensters=VENSTERS,
        spitsfactor=1.5,
        ndw={"ok": True, "extra": 9, "km": 20, "bronnen": ["NDW", "Verkeerscentrum"]},
        tijdzone=TZ,
    )
    assert c["meetbron"] == "NDW en Verkeerscentrum"


def test_regenmarge():
    vertrek = datetime(2026, 12, 18, 16, 11, tzinfo=TZ)
    aankomst = datetime(2026, 12, 18, 16, 50, tzinfo=TZ)
    uur = lambda h, **kw: {"datetime": datetime(2026, 12, 18, h, 0, tzinfo=TZ).isoformat(), **kw}  # noqa: E731
    assert rekenen.regen_extra([uur(16, precipitation=0.1)], vertrek, aankomst, 32, 25) == 0
    assert rekenen.regen_extra([uur(16, precipitation=0.5)], vertrek, aankomst, 32, 25) == 4  # ceil(3,75)
    assert rekenen.regen_extra([uur(16, condition="pouring")], vertrek, aankomst, 10, 8) == 3  # minimaal 3
    assert rekenen.regen_extra([uur(16, condition="snowy")], vertrek, aankomst, 32, 25) == 8
    assert rekenen.regen_extra([uur(14, precipitation=5)], vertrek, aankomst, 32, 25) == 0  # te vroeg
    assert rekenen.regen_extra([uur(17, precipitation=5)], vertrek, aankomst, 32, 25) == 0  # na aankomst
    assert rekenen.regen_extra([uur(16, condition="hail")], vertrek, aankomst, 200, 150) == 25  # max


def test_kandidaten():
    nu = datetime(2026, 12, 13, 12, 0, tzinfo=TZ)
    agenda = {
        "calendar.a": {
            "events": [
                {"summary": "B", "start": "2026-12-15T10:00:00+01:00", "location": "Arnhem"},
                {"summary": "A", "start": "2026-12-14T10:00:00+01:00", "location": "Doetinchem"},
                {"summary": "Hele dag", "start": "2026-12-14", "location": "Ergens"},
                {"summary": "Zonder plek", "start": "2026-12-14T11:00:00+01:00", "location": ""},
                {"summary": "Thuis werken", "start": "2026-12-14T09:00:00+01:00", "location": "Thuis"},
                {"summary": "Al geweest", "start": "2026-12-13T09:00:00+01:00", "location": "Thuis"},
            ]
        },
        "calendar.b": {"events": [{"summary": "A", "start": "2026-12-14T10:00:00+01:00", "location": "Doetinchem"}]},
    }
    k = rekenen.kandidaten(agenda, nu, ["thuis werken", "thuiswerken"])
    assert [x["titel"] for x in k] == ["A", "B"]


def test_hergebruik():
    nu = datetime(2026, 12, 13, 12, 0, tzinfo=TZ)
    basis = {"bron": "TomTom", "straten": ["A12"]}

    def vorig(start_over, leeftijd):
        return {**basis, "start": (nu + start_over).isoformat(), "berekend": (nu - leeftijd).isoformat()}

    assert rekenen.mag_hergebruiken(vorig(timedelta(days=8), timedelta(hours=20)), nu)
    assert not rekenen.mag_hergebruiken(vorig(timedelta(days=8), timedelta(hours=24)), nu)
    assert rekenen.mag_hergebruiken(vorig(timedelta(hours=7), timedelta(minutes=30)), nu)
    assert not rekenen.mag_hergebruiken(vorig(timedelta(hours=7), timedelta(minutes=56)), nu)
    assert not rekenen.mag_hergebruiken(vorig(timedelta(hours=5), timedelta(minutes=1)), nu)
    assert not rekenen.mag_hergebruiken({**vorig(timedelta(days=8), timedelta(1)), "straten": []}, nu)
    assert not rekenen.mag_hergebruiken(None, nu)


def test_live_venster():
    nu = datetime(2026, 12, 13, 12, 0, tzinfo=TZ)
    assert rekenen.live_rekenen(nu + timedelta(minutes=100), 10, nu)
    assert not rekenen.live_rekenen(nu + timedelta(minutes=101), 10, nu)
    # Een rit van 150 min: al vanaf een uur voor vertrek; een korte rit blijft op 90 min.
    assert rekenen.live_rekenen(nu + timedelta(minutes=220), 10, nu, 150)
    assert not rekenen.live_rekenen(nu + timedelta(minutes=221), 10, nu, 150)
    assert not rekenen.live_rekenen(nu + timedelta(minutes=101), 10, nu, 20)
    # Een rit van 6,5 uur mag in dat laatste uur ook niet hergebruikt worden.
    lang = {
        "start": (nu + timedelta(hours=7)).isoformat(),
        "berekend": (nu - timedelta(minutes=10)).isoformat(),
        "bron": "TomTom",
        "straten": ["A2"],
        "marge": 10,
        "minuten": 390,
    }
    assert not rekenen.mag_hergebruiken(lang, nu)
    assert rekenen.mag_hergebruiken({**lang, "minuten": 60}, nu)


def test_extra_marge():
    for titel, minuten in {
        "Museum +15": 15,
        "+20 Ziekenhuis": 20,
        "Museum +15 min": 15,
        "Museum (+30 minuten)": 30,
        "Museum +15, daarna eten": 15,
        "Feest +1 en +15": 15,
        "Feest +1": 0,
        "Museum +150": 0,
        "Bellen +31 6 12345678": 0,
        "Bellen +31612345678": 0,
        "Som 10+15": 0,
        "Korting +15%": 0,
        "Rond +15:30": 0,
        "Feest 50+": 0,
        "Museum": 0,
    }.items():
        assert rekenen.extra_marge(titel) == minuten, titel


def test_vertrek_verschoven():
    nu = datetime(2026, 12, 14, 9, 0, tzinfo=TZ)

    def a(vertrek_over, van=(52.0, 5.0), marge=10):
        return {
            "vertrek": (nu + timedelta(minutes=vertrek_over)).isoformat(),
            "van": {"lat": van[0], "lon": van[1]},
            "marge": marge,
        }

    v = rekenen.vertrek_verschoven
    assert v(None, a(60), nu, 5) == (a(60), 0)  # eerste keer: alleen onthouden
    assert v(a(60), a(52), nu, 5) == (a(52), -8)
    assert v(a(60), a(67), nu, 5) == (a(67), 7)
    # Kleine stappen tellen op: het ijkpunt blijft staan.
    ijk, verschil = v(a(60), a(57), nu, 5)
    assert (ijk, verschil) == (a(60), 0)
    assert v(ijk, a(54), nu, 5) == (a(54), -6)
    assert v(a(300), a(280), nu, 5) == (a(280), 0)  # nog te ver weg
    assert v(a(-1), a(-9), nu, 5) == (a(-9), 0)  # je had al weg gemoeten
    assert v(a(4), a(-6), nu, 5) == (a(-6), -10)  # opeens al voorbij
    assert v(a(60), a(40, van=(52.1, 5.0)), nu, 5)[1] == 0  # ander startpunt
    assert v(a(60), a(40, marge=30), nu, 5)[1] == 0  # andere marge


def test_fietswoorden():
    w = ["fiets", "🚲"]
    assert rekenen.is_fiets("Tennis (fiets)", w)
    assert rekenen.is_fiets("Tennis 🚲", w)
    assert rekenen.is_fiets("Met de Fiets naar de markt", w)
    assert not rekenen.is_fiets("Fietsenmaker", w)
    assert not rekenen.is_fiets("Tandarts", w)


def test_kandidaten_vervoer_en_uitgesloten():
    nu = datetime(2026, 12, 14, 12, 0, tzinfo=TZ)
    agenda = {
        "calendar.prive": {
            "events": [
                {
                    "summary": "Tennis",
                    "start": "2026-12-15T20:00:00+01:00",
                    "location": "Sportlaan 10",
                    "description": "op de fiets",
                },
                {"summary": "Thuiswerken", "start": "2026-12-16T09:00:00+01:00", "location": "Thuis"},
                {"summary": "Tandarts", "start": "2026-12-17T09:00:00+01:00", "location": "Hof 1"},
            ]
        }
    }
    k = rekenen.kandidaten(agenda, nu, ["thuiswerken"], fiets_woorden=["fiets"])
    assert [(x["titel"], x["vervoer"]) for x in k] == [("Tennis", "fiets"), ("Tandarts", "auto")]
    alle = rekenen.kandidaten(agenda, nu, ["thuiswerken"], None, ["fiets"], met_uitgesloten=True)
    assert [x["titel"] for x in alle] == ["Tennis", "Thuiswerken", "Tandarts"]
    assert alle[1]["uitgesloten"] is True


def test_fiets_zonder_spits_en_regen():
    nu = datetime(2026, 12, 13, 20, 0, tzinfo=TZ)
    k = {"titel": "Tennis", "start": "2026-12-18T17:00:00+01:00", "locatie": "Sportlaan 10", "vervoer": "fiets"}
    route = Route(95, 95, 28.7, ["Fietspad"])
    regen = [{"datetime": "2026-12-18T15:00:00+01:00", "precipitation": 5}]
    a = rekenen.bouw_afspraak(
        k,
        route,
        nu=nu,
        marge=10,
        van=(52.0907, 5.1214),
        naar={"lat": 52.15, "lon": 5.38},
        vensters=VENSTERS,
        spitsfactor=2.5,
        verwachting=regen,
        tijdzone=TZ,
    )
    assert a["vervoer"] == "fiets"
    assert a["minuten"] == 95 and a["spits_extra"] == 0 and a["regen_extra"] == 0
    assert a["minuten_rustig"] is None
    assert a["vertrek"] == "2026-12-18T15:15:00+01:00"


def test_ov_woorden_en_ov_afspraak():
    nu = datetime(2026, 12, 14, 12, 0, tzinfo=TZ)
    agenda = {
        "calendar.prive": {
            "events": [
                {"summary": "Overleg", "start": "2026-12-15T10:00:00+01:00", "location": "Hof 1"},
                {"summary": "Met de trein naar Arnhem", "start": "2026-12-15T11:00:00+01:00", "location": "A"},
                {"summary": "Tennis 🚲", "start": "2026-12-15T12:00:00+01:00", "location": "B"},
            ]
        }
    }
    k = rekenen.kandidaten(agenda, nu, [], fiets_woorden=["🚲"], ov_woorden=["ov", "trein"])
    # "Overleg" bevat "ov" niet als heel woord.
    assert [x["vervoer"] for x in k] == ["auto", "ov", "fiets"]

    aankomst = datetime(2026, 12, 15, 10, 43, tzinfo=TZ)
    route = Route(
        55,
        55,
        25.5,
        ["bus 8", "IC6"],
        bron="Transitous",
        vertrek=aankomst - timedelta(minutes=55),
        aankomst=aankomst,
        delen=[{"soort": "trein"}],
    )
    a = rekenen.bouw_afspraak(
        k[1],
        route,
        nu=nu,
        marge=10,
        van=(52.09, 5.12),
        naar={"lat": 51.98, "lon": 5.9},
        vensters=VENSTERS,
        spitsfactor=2.0,
        tijdzone=TZ,
    )
    # Echte tijden van de reis, geen spitsmarge, de lijnen als route.
    assert a["aankomst"] == aankomst.isoformat() and a["vertrek"] == (aankomst - timedelta(minutes=55)).isoformat()
    assert a["spits_extra"] == 0 and a["minuten"] == 55 and a["route"] == "bus 8 · IC6"
    assert a["bron"] == "Transitous" and a["vervoer"] == "ov" and a["delen"] == [{"soort": "trein"}]
    assert rekenen.mag_hergebruiken(a, nu + timedelta(minutes=20))
    assert not rekenen.mag_hergebruiken(a, nu + timedelta(minutes=31))


def test_spits_geschat_zonder_tomtom():
    nu = datetime(2026, 12, 14, 12, 0, tzinfo=TZ)
    k = {"titel": "Werk", "start": "2026-12-15T09:00:00+01:00", "locatie": "A", "vervoer": "auto"}
    route = Route(40, 40, 30.0, ["A28"], bron="Valhalla")
    kw = dict(
        nu=nu,
        marge=10,
        van=(52.09, 5.12),
        naar={"lat": 52.15, "lon": 5.38},
        vensters=VENSTERS,
        spitsfactor=2.0,
        tijdzone=TZ,
    )
    a = rekenen.bouw_afspraak(k, route, **kw)
    assert a["verkeer_geschat"] and (a["minuten_tomtom"], a["spits_extra"], a["minuten"]) == (48, 8, 56)
    # Buiten de spits: gewoon de rustige rijtijd.
    a = rekenen.bouw_afspraak({**k, "start": "2026-12-15T13:00:00+01:00"}, route, **kw)
    assert "verkeer_geschat" not in a and a["minuten"] == 40


def test_hele_dag_afspraken():
    from datetime import time

    nu = datetime(2026, 12, 14, 12, 0, tzinfo=TZ)
    agenda = {
        "calendar.x": {
            "events": [
                {"summary": "Beurs", "start": "2026-12-16", "end": "2026-12-17", "location": "Jaarbeurs, Utrecht"},
                {"summary": "Vandaag", "start": "2026-12-14", "end": "2026-12-15", "location": "Arnhem"},
                {"summary": "Zonder plek", "start": "2026-12-16", "end": "2026-12-17"},
            ]
        }
    }
    assert rekenen.kandidaten(agenda, nu, []) == []  # standaard overgeslagen
    (k,) = rekenen.kandidaten(agenda, nu, [], hele_dag=time(9, 0))  # 'Vandaag' 09:00 is al voorbij
    assert k["titel"] == "Beurs" and k["hele_dag"] is True
    assert datetime.fromisoformat(k["start"]) == datetime(2026, 12, 16, 9, 0, tzinfo=TZ)
    assert rekenen.tijd_uit_tekst("09:30:00") == time(9, 30)
    assert rekenen.tijd_uit_tekst("") is None and rekenen.tijd_uit_tekst("geen") is None


def test_vervoer_per_agenda():
    nu = datetime(2026, 12, 14, 12, 0, tzinfo=TZ)

    def afspraak(titel, uur):
        return {"summary": titel, "start": f"2026-12-15T{uur:02d}:00:00+01:00", "location": "Arnhem"}

    agenda = {
        "calendar.club": {
            "events": [afspraak("Training", 10), afspraak("Uitwedstrijd 🚗", 11), afspraak("Toernooi met de trein", 12)]
        },
        "calendar.prive": {"events": [afspraak("Tandarts", 13), afspraak("Lunch 🚲", 14)]},
    }
    k = rekenen.kandidaten(
        agenda,
        nu,
        [],
        fiets_woorden=["fiets", "🚲"],
        ov_woorden=["trein", "🚆"],
        agenda_vervoer={"calendar.club": "fiets"},
        auto_woorden=["auto", "🚗"],
    )
    assert {x["titel"]: x["vervoer"] for x in k} == {
        "Training": "fiets",  # standaard van de agenda
        "Uitwedstrijd 🚗": "auto",  # autowoord gaat voor
        "Toernooi met de trein": "ov",  # OV-woord gaat voor
        "Tandarts": "auto",
        "Lunch 🚲": "fiets",  # emoji in de titel
    }


# ---------- terugreis ----------

TZ = ZoneInfo("Europe/Amsterdam")


def _agenda(start, eind):
    return {
        "calendar.a": {
            "events": [{"summary": "Tandarts", "start": start, "end": eind, "location": "Hof 1, Amersfoort"}]
        }
    }


def test_kandidaten_eindtijd():
    nu = datetime(2026, 12, 14, 9, 0, tzinfo=TZ)
    k = rekenen.kandidaten(_agenda("2026-12-14T10:00:00+01:00", "2026-12-14T11:00:00+01:00"), nu, [])
    assert k[0]["eind"] == "2026-12-14T11:00:00+01:00"
    # Geen eindtijd, of een eind gelijk aan het begin: geen terugreis.
    for eind in ("", "2026-12-14T10:00:00+01:00", "2026-12-14"):
        assert "eind" not in rekenen.kandidaten(_agenda("2026-12-14T10:00:00+01:00", eind), nu, [])[0]


def test_terug_vertrek_en_lopend():
    nu = datetime(2026, 12, 14, 9, 0, tzinfo=TZ)
    eind = datetime(2026, 12, 14, 11, 0, tzinfo=TZ)
    assert rekenen.terug_vertrek(eind, nu) == eind + timedelta(minutes=5)
    assert rekenen.terug_vertrek(eind, eind + timedelta(minutes=20)) == eind + timedelta(minutes=20)
    a = {
        "start": "2026-12-14T10:00:00+01:00",
        "eind": eind.isoformat(),
        "terug": {"thuis": "2026-12-14T11:40:00+01:00"},
    }
    assert not rekenen.lopend(a, nu)  # nog niet begonnen
    assert rekenen.lopend(a, datetime(2026, 12, 14, 10, 30, tzinfo=TZ))
    assert rekenen.lopend(a, datetime(2026, 12, 14, 11, 50, tzinfo=TZ))  # nog een kwartier na thuiskomst
    assert not rekenen.lopend(a, datetime(2026, 12, 14, 12, 0, tzinfo=TZ))
    assert not rekenen.lopend({"start": a["start"]}, datetime(2026, 12, 14, 10, 30, tzinfo=TZ))  # zonder eindtijd
    # Na het einde schuift 'thuis' mee met de terugreis vanaf nu: dan toch weg na einde + reis + kwartier.
    later = datetime(2026, 12, 14, 18, 30, tzinfo=TZ)
    schuift = dict(a, terug={"thuis": (later + timedelta(minutes=13)).isoformat(), "minuten": 13})
    assert rekenen.lopend(schuift, datetime(2026, 12, 14, 11, 30, tzinfo=TZ))  # 11:05 weg, 11:18 thuis, +15
    assert not rekenen.lopend(schuift, datetime(2026, 12, 14, 11, 35, tzinfo=TZ))
    assert not rekenen.lopend(schuift, later)


def test_bouw_terug_spits_en_thuis():
    nu = datetime(2026, 12, 14, 9, 0, tzinfo=TZ)
    eind = datetime(2026, 12, 14, 16, 25, tzinfo=TZ)
    vertrek = rekenen.terug_vertrek(eind, nu)
    route = Route(40, 30, 50.0, ["Hof", "A28", "Domplein"])
    t = rekenen.bouw_terug(
        route,
        eind=eind,
        vertrek=vertrek,
        nu=nu,
        vensters=rekenen.parse_spitstijden("16:00-18:30"),
        spitsfactor=2.0,
        tijdzone=TZ,
    )
    assert t["vertrek"] == "2026-12-14T16:30:00+01:00"
    assert t["spits_extra"] == 10  # (40 - 30) × (2 − 1)
    assert t["minuten"] == 50
    assert t["thuis"] == "2026-12-14T17:20:00+01:00"
    assert t["voorspeld"] and not t["live"]
    assert t["route"] == "A28"


def test_bouw_terug_zonder_tomtom_en_ov():
    nu = datetime(2026, 12, 14, 16, 0, tzinfo=TZ)
    eind = datetime(2026, 12, 14, 16, 25, tzinfo=TZ)
    vensters = rekenen.parse_spitstijden("16:00-18:30")
    v = rekenen.bouw_terug(
        Route(30, 30, 40.0, ["A28"], bron="Valhalla"),
        eind=eind,
        vertrek=eind,
        nu=nu,
        vensters=vensters,
        spitsfactor=None,
        tijdzone=TZ,
    )
    assert v["verkeer_geschat"] and v["minuten_tomtom"] == 36 and v["live"]
    ov_vertrek = datetime(2026, 12, 14, 16, 41, tzinfo=TZ)
    ov = rekenen.bouw_terug(
        Route(
            50, 50, 40.0, ["Trein"], bron="Transitous", vertrek=ov_vertrek, aankomst=ov_vertrek + timedelta(minutes=50)
        ),
        eind=eind,
        vertrek=eind,
        nu=nu,
        vensters=vensters,
        spitsfactor=2.0,
        vervoer="ov",
        tijdzone=TZ,
    )
    assert ov["vertrek"] == ov_vertrek.isoformat() and ov["thuis"] == "2026-12-14T17:31:00+01:00"
    assert ov["spits_extra"] == 0 and ov["minuten_rustig"] is None


def test_terug_nodig():
    nu = datetime(2026, 12, 14, 9, 0, tzinfo=TZ)
    eind = datetime(2026, 12, 14, 16, 0, tzinfo=TZ)
    vertrek = rekenen.terug_vertrek(eind, nu)
    oud = {"bron": "TomTom", "eind": eind.isoformat(), "berekend": (nu - timedelta(minutes=20)).isoformat()}
    assert rekenen.terug_nodig(None, vertrek, nu)
    assert not rekenen.terug_nodig(oud, vertrek, nu)  # ver vooruit: eens per uur
    assert rekenen.terug_nodig({**oud, "berekend": (nu - timedelta(hours=1)).isoformat()}, vertrek, nu)
    # Eindtijd verschoven: meteen opnieuw.
    assert rekenen.terug_nodig(oud, vertrek + timedelta(minutes=30), nu)
    # Binnen anderhalf uur voor vertrek: elke ronde (na 4 minuten).
    dichtbij = vertrek - timedelta(minutes=30)
    assert rekenen.terug_nodig({**oud, "berekend": (dichtbij - timedelta(minutes=5)).isoformat()}, vertrek, dichtbij)
    assert not rekenen.terug_nodig(
        {**oud, "berekend": (dichtbij - timedelta(minutes=2)).isoformat()}, vertrek, dichtbij
    )


# ---------- afspraken achter elkaar ----------


def _a(titel, start, eind, lat=52.0):
    return {"titel": titel, "start": start, "eind": eind, "naar": {"lat": lat, "lon": 5.0}}


def test_vorige_in_keten():
    k = {"titel": "Klant B", "start": "2026-12-14T13:00:00+01:00"}
    lijst = [
        _a("Ontbijt", "2026-12-14T08:00:00+01:00", "2026-12-14T09:00:00+01:00"),
        _a("Klant A", "2026-12-14T10:00:00+01:00", "2026-12-14T12:00:00+01:00"),
        _a("Overlap", "2026-12-14T12:30:00+01:00", "2026-12-14T13:30:00+01:00"),  # eindigt na het begin
        _a("Gisteren", "2026-12-13T20:00:00+01:00", "2026-12-13T21:00:00+01:00"),
        {**_a("Zonder adres", "2026-12-14T11:00:00+01:00", "2026-12-14T12:30:00+01:00"), "naar": None},
    ]
    assert rekenen.vorige_in_keten(lijst, k, TZ)["titel"] == "Klant A"
    assert rekenen.vorige_in_keten(lijst[3:], k, TZ) is None  # alleen op dezelfde dag


def test_doorrijden_of_naar_huis():
    start = datetime(2026, 12, 14, 13, 0, tzinfo=TZ)
    p = {"eind": "2026-12-14T12:00:00+01:00"}
    # 50 min tussen einde en aankomst, 2 × 20 min naar huis en terug: 10 min thuis → door.
    assert rekenen.doorrijden(p, start, 10, 20, 20)
    # Dichtbij huis: 2 × 5 min → 40 min thuis → naar huis.
    assert not rekenen.doorrijden(p, start, 10, 5, 5)
    assert rekenen.schat_minuten(10) == 14 and rekenen.schat_minuten(10, "fiets") == 49


def test_keten_toepassen_te_krap():
    a = {
        "vertrek": "2026-12-14T11:40:00+01:00",
        "aankomst": "2026-12-14T12:50:00+01:00",
        "vanaf_eind": "2026-12-14T12:00:00+01:00",
    }
    rekenen.keten_toepassen(a)
    assert a["krap"] == 20
    assert a["vertrek"] == "2026-12-14T12:00:00+01:00" and a["aankomst"] == "2026-12-14T13:10:00+01:00"
    # Nog een keer (hergebruikt in de volgende ronde): zelfde uitkomst.
    rekenen.keten_toepassen(a)
    assert a["krap"] == 20 and a["vertrek"] == "2026-12-14T12:00:00+01:00"
    # De vorige afspraak eindigt eerder: niet meer te krap.
    a["vanaf_eind"] = "2026-12-14T11:30:00+01:00"
    rekenen.keten_toepassen(a)
    assert "krap" not in a and a["vertrek"] == "2026-12-14T11:40:00+01:00"


def test_zonder_adres():
    nu = datetime(2026, 12, 21, 10, 0, tzinfo=TZ)
    agenda = {
        "calendar.prive": {
            "events": [
                {
                    "summary": "Bellen met Kees",
                    "start": "2026-12-21T14:00:00+01:00",
                    "end": "2026-12-21T14:30:00+01:00",
                },
                {"summary": "Verjaardag oma", "start": "2026-12-22", "end": "2026-12-23"},
                {"summary": "Vandaag vrij", "start": "2026-12-21", "end": "2026-12-22"},
                {"summary": "Gisteren", "start": "2026-12-20", "end": "2026-12-21"},
                {"summary": "Al voorbij", "start": "2026-12-21T09:00:00+01:00", "end": "2026-12-21T09:30:00+01:00"},
                {"summary": "Tandarts", "start": "2026-12-21T15:00:00+01:00", "location": "Hof 1, Amersfoort"},
                {"summary": "Thuiswerken", "start": "2026-12-22T09:00:00+01:00"},
                {"summary": "Bellen met Kees", "start": "2026-12-21T14:00:00+01:00"},  # dubbel
            ]
        },
        "calendar.werk": {"events": [{"summary": "Overleg", "start": "2026-12-21T11:00:00+01:00", "location": "  "}]},
    }
    lijst = rekenen.zonder_adres(agenda, nu, ["thuiswerken"])
    assert [(x["titel"], x["start"]) for x in lijst] == [
        ("Vandaag vrij", "2026-12-21"),  # hele dag bovenaan de dag
        ("Overleg", "2026-12-21T11:00:00+01:00"),  # alleen spaties = geen adres
        ("Bellen met Kees", "2026-12-21T14:00:00+01:00"),
        ("Verjaardag oma", "2026-12-22"),
    ]
    assert lijst[0]["hele_dag"] is True and "eind" not in lijst[0]
    assert lijst[2]["eind"] == "2026-12-21T14:30:00+01:00" and lijst[2]["agenda"] == "calendar.prive"
    assert len(rekenen.zonder_adres(agenda, nu, [], maximum=2)) == 2


def test_laadcheck():
    nu = datetime(2026, 12, 14, 8, 0, tzinfo=TZ)
    thuis = (52.0, 5.0)

    def a(titel="Antwerpen", km=150, dagen=0, uur=12, **x):
        start = nu.replace(hour=uur) + timedelta(days=dagen)
        return {
            "titel": titel,
            "start": start.isoformat(),
            "vertrek": (start - timedelta(hours=2)).isoformat(),
            "km": km,
            "vervoer": "auto",
            "vanaf_huis": True,
            "naar": {"lat": 51.2, "lon": 4.4},
            **x,
        }

    def check(lijst, auto=(None, None), fiets=(None, None)):
        rekenen.laadcheck(lijst, {"auto": auto, "fiets": fiets}, nu, thuis, TZ)
        return [x.get("laden") for x in lijst]

    assert check([a()]) == [None]  # niets ingesteld
    ok = check([a()], (400, None))[0]
    assert ok == {
        "status": "niet_nodig",
        "bereik": 400,
        "vol": 400,
        "bron": "ingesteld",
        "heen": 150,
        "terug": 150,
        "over": 100,
    }
    assert check([a()], (320, None))[0]["status"] == "terugreis"  # 300 km kan net, maar niet met 10 % reserve
    assert check([a()], (160, None))[0]["status"] == "heenreis"
    # De sensor telt alleen vandaag; morgen een volle accu.
    vandaag, morgen = check([a(), a(dagen=1)], (400, 200))
    assert (vandaag["status"], vandaag["bron"]) == ("terugreis", "sensor")
    assert (morgen["status"], morgen["bron"]) == ("niet_nodig", "ingesteld")
    # Alleen een sensor: die telt ook voor latere dagen, zodat je de check altijd ziet.
    later = check([a(dagen=3)], (None, 200))[0]
    assert (later["status"], later["bron"], later["bereik"]) == ("terugreis", "sensor", 200)
    assert check([a()], (None, 0.0))[0]["status"] == "heenreis"  # lege accu
    # Ben je er al, dan telt met de sensor alleen de terugreis.
    er_al = check([a(uur=7, terug={"km": 148.6, "vervoer": "auto"})], (400, 200))[0]
    assert (er_al["heen"], er_al["terug"], er_al["status"]) == (0, 149, "niet_nodig")
    # Doorrijden: de kilometers van de reeks tellen op; terug pas na de laatste.
    eerste = a("Eerste", 100, uur=10, door_naar="Tweede")
    tweede = a("Tweede", 60, uur=14, vanaf="Eerste", vanaf_start=eerste["start"], vanaf_huis=False)
    l1, l2 = check([eerste, tweede], (400, None))
    assert l1["terug"] is None and l1["heen"] == 100
    assert l2["heen"] == 160 and 100 < l2["terug"] < 150
    # Per vervoer; OV nooit. En een oude uitkomst verdwijnt.
    fiets, ov = check([a(km=20, vervoer="fiets"), a(vervoer="ov", laden={"status": "x"})], (400, None), (None, 35))
    assert fiets["status"] == "terugreis" and ov is None


def _laden(status, bereik, heen, vol=280):
    return {"status": status, "bereik": bereik, "vol": vol, "heen": heen}


def test_laadtijd():
    lt = rekenen.laadtijd
    # 471 km met 252 km bruikbaar: 219 km bijladen (44 kWh met gemiddeld 70 kW) en twee stops.
    assert lt(_laden("heenreis", 280, 471), 471, False, 100) == (50, 2)
    assert lt(_laden("heenreis", 280, 471), 471, False, 50)[0] > 80  # een tragere auto laadt langer
    assert lt(_laden("niet_nodig", 280, 100), 100, False, 100) == (0, 0)
    assert lt(None, 471, False, 100) == (0, 0)
    # Alleen de terugreis lukt niet: heen niets, terug wel.
    assert lt(_laden("terugreis", 280, 200), 200, False, 100) == (0, 0)
    assert lt(_laden("terugreis", 280, 200), 200, True, 100) == (35, 1)
    # Alleen een sensor, bijna leeg.
    assert lt(_laden("heenreis", 0, 100, None), 100, False, 100) == (25, 1)


def test_laadtijd_toepassen_en_terugdraaien():
    rit = {"vertrek": "2026-12-16T09:00:00+01:00", "aankomst": "2026-12-16T15:00:00+01:00", "minuten": 360}
    rit["pauze_extra"] = 30
    met = dict(rit)
    rekenen.laadtijd_toepassen(met, 50, 2)
    # Twee stops vervangen de twee pauzes: netto 20 minuten langer.
    assert met["minuten"] == 380 and met["laadtijd"] == 50 and "pauze_extra" not in met
    assert met["vertrek"] == "2026-12-16T08:40:00+01:00"
    weer = rekenen.zonder_laadtijd(met)
    assert {k: weer[k] for k in rit} == rit and "laad_basis" not in weer
    # Een korte laadstop is nooit korter dan de pauze die hij vervangt.
    kort = dict(rit)
    rekenen.laadtijd_toepassen(kort, 10, 1)
    assert (kort["minuten"], kort["laadtijd"], kort["pauze_extra"]) == (360, 15, 15)
    # Terug: later thuis.
    terug = {"vertrek": rit["vertrek"], "thuis": rit["aankomst"], "minuten": 360}
    rekenen.laadtijd_toepassen(terug, 25, 1, True)
    assert terug["thuis"] == "2026-12-16T15:25:00+01:00" and terug["vertrek"] == rit["vertrek"]
    assert rekenen.zonder_laadtijd({**rit, "terug": terug})["terug"]["thuis"] == rit["aankomst"]


def test_zonder_laadtijd_na_doorrijden():
    a = {"vertrek": "2026-12-16T12:00:00+01:00", "aankomst": "2026-12-16T13:00:00+01:00", "minuten": 60}
    b = {**a, "vanaf_eind": "2026-12-16T12:10:00+01:00"}
    rekenen.laadtijd_toepassen(b, 20, 1)
    rekenen.keten_toepassen(b)
    assert b["krap"] == 30 and b["vertrek"] == "2026-12-16T12:10:00+01:00"
    c = rekenen.zonder_laadtijd(b)
    assert (c["vertrek"], c["aankomst"], c["minuten"]) == (a["vertrek"], a["aankomst"], 60)


def test_naar_huis_tijden():
    ma = datetime(2026, 12, 14, 8, 0, tzinfo=TZ)  # maandag
    werk = range(5)
    assert rekenen.binnen_tijden(ma, werk, "08:00:00", "18:00:00")
    assert not rekenen.binnen_tijden(ma - timedelta(minutes=1), werk, "08:00:00", "18:00:00")
    assert not rekenen.binnen_tijden(ma.replace(hour=18), werk, "08:00:00", "18:00:00")
    assert not rekenen.binnen_tijden(ma + timedelta(days=5), werk, "08:00:00", "18:00:00")  # zaterdag
    # Nachtdienst: de vroege zaterdag hoort bij vrijdag, de vroege maandag bij zondag.
    za = datetime(2026, 12, 19, 3, 0, tzinfo=TZ)
    assert rekenen.binnen_tijden(za, werk, "22:00:00", "06:00:00")
    assert not rekenen.binnen_tijden(za + timedelta(days=2), werk, "22:00:00", "06:00:00")


@pytest.mark.parametrize(
    ("reis", "uit"),
    [
        ({"minuten": 42, "minuten_rustig": 30, "bron": "TomTom"}, (12, 40)),
        ({"minuten": 57, "minuten_rustig": 30, "bron": "TomTom", "pauze_extra": 15}, (12, 40)),
        ({"minuten": 29, "minuten_rustig": 30, "bron": "TomTom"}, (0, 0)),
        # Omrijden over een rustige weg is ook vertraging; een langzamere gewone route telt niet.
        ({"minuten": 45, "minuten_rustig": 45, "minuten_normaal": 30, "bron": "TomTom"}, (15, 50)),
        ({"minuten": 42, "minuten_rustig": 30, "minuten_normaal": 33, "bron": "TomTom"}, (12, 40)),
        # Zonder TomTom: alleen iets zeggen als er gemeten is.
        ({"minuten": 30, "minuten_rustig": 30, "bron": "Valhalla", "ndw_km": 0}, (None, None)),
        ({"minuten": 36, "minuten_rustig": 30, "bron": "Valhalla", "ndw_km": 9}, (6, 20)),
        ({"minuten": 80, "minuten_rustig": None, "bron": "Valhalla"}, (None, None)),  # fiets
    ],
)
def test_vertraging(reis, uit):
    assert rekenen.vertraging(reis) == uit


def test_meld_vertraging():
    def reeks(waarden, grens_min, grens_pct=0, rustig=40):
        gemeld, uit = None, []
        for m in waarden:
            gemeld, soort = rekenen.meld_vertraging(gemeld, m, round(m / rustig * 100), grens_min, grens_pct)
            uit.append(soort)
        return uit

    # Eén melding, ook als het rond de grens schommelt; daarna alleen als het duidelijk erger is.
    assert reeks([9, 10, 9, 11, 19, 20, 25, 6, 4, 10], 10) == [
        None, "vertraging", None, None, None, "erger", None, None, "voorbij", "vertraging",
    ]  # fmt: skip
    # Beide grenzen: allebei nodig. 12 min op 40 is 30 %.
    assert reeks([12, 20], 10, 50) == [None, "vertraging"]
    # Alleen een percentage, of niets: dan nooit op minuten.
    assert reeks([7, 8], 0, 20) == [None, "vertraging"]
    assert reeks([90], 0, 0) == [None]
