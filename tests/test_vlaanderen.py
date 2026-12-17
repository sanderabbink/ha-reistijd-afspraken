"""Vlaamse meldingen: Lambert 72 omrekenen en de DATEX II-feed van het Verkeerscentrum lezen."""

from __future__ import annotations

import math

from bronnen import vlaanderen


def _afstand_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    dy = (a[0] - b[0]) * 111_320
    dx = (a[1] - b[1]) * 111_320 * math.cos(math.radians(a[0]))
    return math.hypot(dx, dy)


def test_lambert72_naar_gps():
    # Referentie: pyproj, EPSG:31370 → EPSG:4326.
    for (x, y), verwacht in [
        ((156846.7, 165784.7), (50.802477, 4.465879)),
        ((30000, 200000), (51.097652, 2.655538)),
        ((250000, 220000), (51.281172, 5.802028)),
        ((150000, 150000), (50.660617, 4.36875)),
    ]:
        assert _afstand_m(vlaanderen.lambert72(x, y), verwacht) < 0.5


def test_in_vlaanderen():
    for p in [(51.22, 4.40), (50.85, 4.35), (51.05, 3.72), (50.93, 5.33), (51.21, 2.92)]:
        assert vlaanderen.in_vlaanderen(*p), p  # Antwerpen, Brussel, Gent, Hasselt, Oostende
    for p in [(50.63, 5.57), (50.47, 4.87), (51.44, 5.48), (51.60, 4.78), (52.09, 5.12)]:
        assert not vlaanderen.in_vlaanderen(*p), p  # Luik, Namen, Eindhoven, Breda, Utrecht
    assert vlaanderen.route_door_vlaanderen([(51.6, 4.78)] * 5 + [(51.22, 4.40)] * 20)
    assert not vlaanderen.route_door_vlaanderen([(52.09, 5.12), (51.44, 5.48)])


_KOP = (
    '<?xml version="1.0" encoding="UTF-8"?><ns4:payload xmlns="http://datex2.eu/schema/3/common"'
    ' xmlns:ns2="http://datex2.eu/schema/3/situation" xmlns:ns4="http://datex2.eu/schema/3/d2Payload"'
    ' xmlns:ns3="http://datex2.eu/schema/3/locationReferencing"'
    ' xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
)


def _rec(soort: str, binnen: str, plek: str, status: str = "active", rid: str = "1") -> str:
    return (
        f'<ns2:situationRecord xsi:type="ns2:{soort}" id="{rid}"><ns2:validity><validityStatus>{status}'
        "</validityStatus><validityTimeSpecification><overallStartTime>2026-12-17T21:18:00+01:00"
        "</overallStartTime><overallEndTime>2026-12-18T18:00:00+01:00</overallEndTime>"
        f"</validityTimeSpecification></ns2:validity>{plek}{binnen}</ns2:situationRecord>"
    )


_LIJN = (
    '<ns2:locationReference><ns3:gmlLineString srsName="EPSG:31370"><ns3:posList>'
    "156846.7 165784.7 157247.45 166785.11</ns3:posList></ns3:gmlLineString></ns2:locationReference>"
)
_PUNT = (
    "<ns2:locationReference><ns3:pointByCoordinates><ns3:pointCoordinates><ns3:latitude>165784.7"
    "</ns3:latitude><ns3:longitude>156846.7</ns3:longitude></ns3:pointCoordinates></ns3:pointByCoordinates>"
    "</ns2:locationReference>"
)


def test_feed_lezen():
    xml = (
        _KOP
        # Werk + rijstrook dicht op dezelfde plek: één melding, de ernstigste.
        + '<ns4:situation id="A">'
        + _rec("MaintenanceWorks", "<ns2:roadMaintenanceType>roadworks</ns2:roadMaintenanceType>", _LIJN, rid="a1")
        + _rec(
            "RoadOrCarriagewayOrLaneManagement",
            "<ns2:roadOrCarriagewayOrLaneManagementType>roadClosed</ns2:roadOrCarriagewayOrLaneManagementType>",
            _LIJN,
            rid="a2",
        )
        + "</ns4:situation>"
        + '<ns4:situation id="B">'
        + _rec(
            "AbnormalTraffic",
            "<ns2:abnormalTrafficType>queuingTraffic</ns2:abnormalTrafficType><ns2:queueLength>1083</ns2:queueLength>",
            _LIJN,
            rid="b1",
        )
        + "</ns4:situation>"
        + '<ns4:situation id="C">'
        + _rec("Accident", "<ns2:accidentType>accident</ns2:accidentType>", _PUNT, rid="c1")
        + "</ns4:situation>"
        # Opgeschort en onbekend: overslaan.
        + '<ns4:situation id="D">'
        + _rec("Accident", "", _PUNT, status="suspended", rid="d1")
        + _rec("PoorEnvironmentConditions", "", _PUNT, rid="d2")
        + "</ns4:situation></ns4:payload>"
    ).encode()
    uit = vlaanderen.lees(xml)
    assert [(m["id"], m["tekst"], m["niveau"], m["werk"], m["voorkeur"]) for m in uit] == [
        ("vl-a2", "Afgesloten", 3, True, True),
        ("vl-b1", "File · 1,1 km", 2, False, False),
        ("vl-c1", "Ongeval", 2, False, False),
    ]
    assert all(m["bron"] == "Verkeerscentrum" for m in uit)
    # Omgedraaid: de feed tekent tegen de rijrichting in.
    assert uit[0]["lijn"][-1] == (50.80248, 4.46588) and len(uit[0]["lijn"]) == 2
    assert uit[2]["lijn"] == [(50.80248, 4.46588)]
    assert uit[0]["begin"] < uit[0]["eind"]


def test_onleesbare_feed():
    assert vlaanderen.lees(b"<html>Onderhoud</html") == []
    assert vlaanderen.lees(b"") == []
