from datetime import datetime
from zoneinfo import ZoneInfo

from bronnen import autobahn, meldingen, rekenen

BERLIJN = ZoneInfo("Europe/Berlin")

# Ingekort uit een echt antwoord van verkehr.autobahn.de (A3, 17-12-2026).
DATA = {
    "warning": [
        {
            "identifier": "INRIX--vi-avl.2026-12-17_19-32-00-000_004.de0",
            "display_type": "WARNING",
            "title": "A3 | Isarblick - Manzing",
            "subtitle": " Nürnberg -> Passau",
            "startTimestamp": "2026-12-17T19:32:00Z",
            "delayTimeValue": "15",
            "abnormalTrafficType": "QUEUING_TRAFFIC",
            "coordinate": {"lat": 48.78910055773073, "long": 13.00829020343272},
            "description": ["Beginn: 17.12.26 um 20:32 Uhr", "", "Angespannte Verkehrslage, seit 17.12.2026, 19:32"],
            "geometry": {
                "type": "LineString",
                "coordinates": [[13.008290203, 48.789100558], [13.0083248, 48.789085901], [13.0097127, 48.788506301]],
            },
        }
    ],
    "roadworks": [
        {
            "identifier": "2026-019225",
            "display_type": "ROADWORKS",
            "isBlocked": "false",
            "title": "A3 | Passau-Mitte - Donautal",
            "startTimestamp": "2026-08-24T09:00:00+02:00",
            "coordinate": {"lat": 48.57047393178246, "long": 13.375202425980646},
            "description": [
                "Zeitraum dieser Bauphase:",
                "Beginn: 24.08.26 um 09:00 Uhr",
                "Ende: 19.12.26 um 00:00 Uhr",
            ],
            "geometry": "{'type': 'LineString', 'coordinates': [[13.375202426, 48.570473932], [13.373506, 48.571443801]]}",
        }
    ],
    "closure": [
        {
            "identifier": "2026-025083",
            "display_type": "CLOSURE_ENTRY_EXIT",
            "title": "Ersatzneubau BW Alsfeldstraße ",
            "coordinate": {"lat": 51.53526126419032, "long": 6.829038492294133},
            "description": [],
        }
    ],
}


def test_lees_file():
    (m,) = autobahn.lees(DATA, "warning", "A3")
    assert m["tekst"] == "File · A3 Isarblick – Manzing"
    assert (m["niveau"], m["vertraging"], m["werk"], m["weg"], m["bron"]) == (3, 15, False, "A3", "Autobahn")
    assert m["lijn"][0] == (48.7891, 13.00829) and len(m["lijn"]) == 3
    assert m["begin"] == datetime(2026, 12, 17, 19, 32, tzinfo=ZoneInfo("UTC")).timestamp()
    assert m["eind"] is None and m["voorkeur"] is False  # file van nu: alleen voor een rit binnen 2 uur


def test_lees_werk_en_afsluiting():
    (w,) = autobahn.lees(DATA, "roadworks", "A3")
    assert w["tekst"] == "Wegwerkzaamheden · A3 Passau-Mitte – Donautal" and w["werk"] and w["voorkeur"]
    assert w["eind"] == datetime(2026, 12, 19, 0, 0, tzinfo=BERLIJN).timestamp()
    assert len(w["lijn"]) == 2  # lijn als tekst wordt ook gelezen
    assert autobahn.lees(DATA, "closure", "A3") == []  # afgesloten afrit: niet op de route
    assert autobahn.lees({"warning": None}, "warning", "A3") == [] and autobahn.lees("x", "warning", "A3") == []


def test_snelwegen_in_duitsland():
    punten = [(51.96, 6.27), (51.5, 6.8), (50.1, 8.6), (45.0, 4.8)]  # Doetinchem, Oberhausen, Frankfurt, Lyon
    wegnummers = [(0, "N317"), (1, "A3"), (2, "A3"), (2, "A66"), (3, "A7"), (9, "A1")]
    assert autobahn.snelwegen_in_duitsland(wegnummers, punten) == ["A3", "A66"]


def test_file_op_route():
    route = [(48.7895, 13.0075), (48.7880, 13.0105)]  # rijdt mee met de file, richting Passau
    (m,) = autobahn.lees(DATA, "warning", "A3")
    nu = datetime(2026, 12, 17, 21, 0, tzinfo=BERLIJN).timestamp()
    op = meldingen.op_route([m], route, nu + 600, nu + 3600, nu)
    assert len(op) == 1 and op[0]["vertraging"] == 15
    assert meldingen.op_route([m], route, nu + 86400, nu + 90000, nu) == []  # rit morgen: file van nu telt niet
    assert meldingen.op_route([m], list(reversed(route)), nu + 600, nu + 3600, nu) == []  # andere richting


def test_pauzes():
    assert [rekenen.pauze_extra(m) for m in (0, 90, 120, 121, 240, 241, 1119)] == [0, 0, 0, 15, 15, 30, 135]


def test_achterhoek_is_geen_duitsland():
    from bronnen import autobahn

    assert not autobahn.in_duitsland(51.96, 6.29)  # Doetinchem (A18)
    assert not autobahn.in_duitsland(52.22, 6.89)  # Enschede (A35)
    assert not autobahn.in_duitsland(51.37, 6.17)  # Venlo (A67)
    assert autobahn.in_duitsland(51.43, 6.76)  # Duisburg
    assert autobahn.in_duitsland(50.11, 8.68)  # Frankfurt
    assert autobahn.in_duitsland(48.14, 11.58)  # München
    assert not autobahn.in_duitsland(48.58, 7.75)  # Straatsburg
    assert autobahn.snelwegen_in_duitsland([(0, "A18"), (1, "A3")], [(51.96, 6.29), (51.43, 6.76)]) == ["A3"]
