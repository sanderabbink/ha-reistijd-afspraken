"""Meldingen uit Wallonië (Trafiroutes) en Brussel (Brussel Mobiliteit)."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from bronnen import brussel, meldingen, wallonie


def test_in_wallonie_en_brussel():
    for p in [(50.63, 5.57), (50.47, 4.87), (50.41, 4.44), (49.68, 5.82)]:
        assert wallonie.in_wallonie(*p), p  # Luik, Namen, Charleroi, Aarlen
    for p in [(51.22, 4.40), (50.85, 4.35), (51.05, 3.72), (52.09, 5.12), (48.86, 2.34)]:
        assert not wallonie.in_wallonie(*p), p  # Antwerpen, Brussel, Gent, Utrecht, Parijs
    assert brussel.in_brussel(50.85, 4.35)
    assert not brussel.in_brussel(51.22, 4.40)
    assert wallonie.route_door_wallonie([(51.22, 4.40)] * 5 + [(50.63, 5.57)] * 20)
    assert not wallonie.route_door_wallonie([(52.09, 5.12), (51.22, 4.40)])
    assert brussel.route_door_brussel([(51.22, 4.40)] * 3 + [(50.85, 4.35)] * 10)
    assert not brussel.route_door_brussel([(51.22, 4.40), (50.63, 5.57)])


_WERK = {
    "x": 237439.104942511,
    "y": 149090.331153661,
    "id": 47971189,
    "idEvenement": "202612200083",
    "nameSymboleEvt": "CHANIV1",
    "evtTitle": "Balisage Fermeture de voie sur la E25 (A602) à Chênée vers LONCIN",
    "libelleTypeEvtTrf": "Balisage Fermeture de voie",
}
_FILE = {
    "x": 234782.898305342,
    "y": 146681.076875,
    "id": 47960141,
    "idEvenement": "202612180062",
    "nameSymboleEvt": "INCNIV3",
    "evtTitle": "Trafic Bouchon sur la E25 (A602) à sortie A602/E25 Guillemin n°36 vers NEUFCHATEAU",
    "libelleTypeEvtTrf": "Trafic Bouchon",
}


def test_wallonie_lezen():
    uit = wallonie.lees({"CHANTIER": [_WERK, _WERK], "INCIDENT": [_FILE, {"x": "?"}], "kapot": None})
    assert [m["tekst"] for m in uit] == ["Rijstrook dicht · E25 Chênée", "File · E25 sortie A602/E25 Guillemin n°36"]
    werk, file = uit
    assert (werk["niveau"], werk["icoon"], werk["werk"], werk["bron"]) == (1, "mdi:cone", True, "Trafiroutes")
    # INCNIV3: Trafiroutes vindt hem ernstig, dat wint van het niveau van een gewone file.
    assert (file["niveau"], file["icoon"], file["werk"]) == (3, "mdi:car-multiple", False)
    # Lambert 72 → GPS: Coronmeuse/Chênée ligt in Luik.
    lat, lon = werk["lijn"][0]
    assert 50.55 < lat < 50.70 and 5.5 < lon < 5.7
    assert werk["begin"] is None and werk["eind"] is None and not werk["voorkeur"]


def test_wallonie_onbekende_soort():
    e = {**_FILE, "libelleTypeEvtTrf": "Iets nieuws", "evtTitle": "zonder plaats", "nameSymboleEvt": "X"}
    (m,) = wallonie.lees({"INCIDENT": [e]})
    assert (m["tekst"], m["niveau"], m["icoon"]) == ("Verkeershinder", 1, "mdi:alert")
    (m,) = wallonie.lees({"CHANTIER": [{**_WERK, "libelleTypeEvtTrf": "Fermeture de route"}]})
    assert (m["tekst"].split(" · ")[0], m["niveau"], m["icoon"]) == ("Afgesloten", 3, "mdi:cancel")


def test_wallonie_alleen_bij_een_rit_van_nu():
    (m,) = wallonie.lees({"INCIDENT": [_FILE]})
    lat, lon = m["lijn"][0]
    route = [(lat - 0.01 + i * 0.001, lon) for i in range(21)]
    nu = 1_800_000_000.0
    assert meldingen.op_route([m], route, nu + 600, nu + 1800, nu)
    assert not meldingen.op_route([m], route, nu + 5 * 3600, nu + 6 * 3600, nu)


def _bru(gevolgen: str, start: str = "2026-12-07 06:00", eind: str = "2026-12-18 18:00") -> dict:
    return {
        "type": "Feature",
        "id": "events.B4AE",
        "geometry": {"type": "Point", "coordinates": [4.3667, 50.8263]},
        "properties": {
            "type_nl": "wegenwerken",
            "location_nl": "Louizalaan",
            "location_fr": "Avenue Louise",
            "importance": 3,
            "consequences_nl": gevolgen,
            "start_time": start,
            "end_time": eind,
        },
    }


def test_brussel_lezen():
    data = {
        "features": [
            _bru("Beide rijrichtingen afgesloten | Voetpad versperd"),
            _bru("Voetpad versperd | Een afgesloten rijrichting"),
            _bru("Een of meerdere afgesloten rijstroken"),
            _bru("Versmalde rijstroken"),
            _bru("Voetpad versperd | Parkeerstrook versperd | Fietspad versperd"),
            {"geometry": {"type": "LineString"}, "properties": {"consequences_nl": "Versmalde rijstroken"}},
        ]
    }
    uit = brussel.lees(data)
    assert [(m["tekst"], m["niveau"]) for m in uit] == [
        ("Afgesloten · Louizalaan", 3),
        ("Eén rijrichting afgesloten · Louizalaan", 2),
        ("Rijstrook dicht · Louizalaan", 1),
        ("Versmalde rijstroken · Louizalaan", 1),
    ]
    m = uit[0]
    assert m["lijn"] == [(50.8263, 4.3667)] and m["werk"] and m["voorkeur"] and m["bron"] == "Brussel Mobiliteit"
    tz = ZoneInfo("Europe/Brussels")
    assert m["begin"] == datetime(2026, 12, 7, 6, 0, tzinfo=tz).timestamp()
    assert m["eind"] == datetime(2026, 12, 18, 18, 0, tzinfo=tz).timestamp()
    assert brussel.lees({}) == [] and brussel.lees({"features": None}) == []


def test_brussel_alleen_tijdens_de_werken():
    (m,) = brussel.lees({"features": [_bru("Versmalde rijstroken")]})
    route = [(50.8163 + i * 0.001, 4.3667) for i in range(21)]
    tijdens = datetime(2026, 12, 10, 8, 0, tzinfo=ZoneInfo("Europe/Brussels")).timestamp()
    assert meldingen.op_route([m], route, tijdens, tijdens + 1200, tijdens - 86400)
    na = datetime(2026, 12, 19, 8, 0, tzinfo=ZoneInfo("Europe/Brussels")).timestamp()
    assert not meldingen.op_route([m], route, na, na + 1200, na - 3600)
