"""Franse meldingen: de DATEX II-feed van Bison Futé lezen."""

from __future__ import annotations

from bronnen import frankrijk

_KOP = (
    '<?xml version="1.0" encoding="UTF-8"?><soap:Envelope xmlns:soap="http://www.w3.org/2003/05/soap-envelope">'
    '<soap:Body><d2LogicalModel xmlns:ns2="http://datex2.eu/schema/2/2_0"'
    ' xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"><ns2:payloadPublication>'
)
_EIND = "</ns2:payloadPublication></d2LogicalModel></soap:Body></soap:Envelope>"


def _punt(lat: float, lon: float, plaats: str) -> str:
    return (
        f"<ns2:pointCoordinates><ns2:latitude>{lat}</ns2:latitude><ns2:longitude>{lon}</ns2:longitude>"
        f'</ns2:pointCoordinates><ns2:name><ns2:descriptor><ns2:values><ns2:value lang="fr">{plaats}'
        "</ns2:value></ns2:values></ns2:descriptor><ns2:tpegOtherPointDescriptorType>townName"
        "</ns2:tpegOtherPointDescriptorType></ns2:name>"
    )


def _rec(rid: str, soort: str, binnen: str, plek: str, status: str = "definedByValidityTimeSpec") -> str:
    return (
        f'<ns2:situationRecord xsi:type="ns2:{soort}" id="{rid}"><ns2:validity><ns2:validityStatus>{status}'
        "</ns2:validityStatus><ns2:validityTimeSpecification><ns2:overallStartTime>2026-12-17T08:00:00+01:00"
        "</ns2:overallStartTime><ns2:overallEndTime>2026-12-19T17:00:00+01:00</ns2:overallEndTime>"
        f"</ns2:validityTimeSpecification></ns2:validity>{binnen}<ns2:groupOfLocations>{plek}"
        "<ns2:linearElement><ns2:roadNumber>N0024</ns2:roadNumber></ns2:linearElement>"
        "</ns2:groupOfLocations></ns2:situationRecord>"
    )


def _lijn(richting: str) -> str:
    return (
        f"<ns2:tpegLinearLocation><ns2:tpegDirection>{richting}</ns2:tpegDirection>"
        f'<ns2:to xsi:type="ns2:TpegNonJunctionPoint">{_punt(48.10497, -1.74772, "Vezin-le-Coquet")}</ns2:to>'
        f'<ns2:from xsi:type="ns2:TpegNonJunctionPoint">{_punt(48.10221, -1.75279, "Le Rheu")}</ns2:from>'
        "</ns2:tpegLinearLocation>"
    )


_PUNT = (
    "<ns2:tpegPointLocation><ns2:tpegDirection>northBound</ns2:tpegDirection>"
    f'<ns2:point xsi:type="ns2:TpegNonJunctionPoint">{_punt(42.54981, 1.83971, "Porté-Puymorens")}</ns2:point>'
    "</ns2:tpegPointLocation>"
)


def test_feed_lezen():
    xml = (
        _KOP
        + "<ns2:situation>"
        + _rec(
            "a",
            "RoadOrCarriagewayOrLaneManagement",
            "<ns2:roadOrCarriagewayOrLaneManagementType>laneClosures</ns2:roadOrCarriagewayOrLaneManagementType>",
            _lijn("eastBound"),
        )
        + _rec(
            "b", "MaintenanceWorks", "<ns2:roadMaintenanceType>roadworks</ns2:roadMaintenanceType>", _lijn("bothWays")
        )
        + _rec("c", "GeneralObstruction", "", _PUNT)
        + _rec(
            "d",
            "WeatherRelatedRoadConditions",
            "<ns2:weatherRelatedRoadConditionType>snowOnTheRoad</ns2:weatherRelatedRoadConditionType>",
            _PUNT,
        )
        # Overslaan: opgeschort, snelheidsbeperking, afgesloten afrit, gewichtsbeperking.
        + _rec("e", "Accident", "", _PUNT, status="suspended")
        + _rec("f", "SpeedManagement", "", _PUNT)
        + _rec(
            "g", "ReroutingManagement", "<ns2:reroutingManagementType>doNotUseExit</ns2:reroutingManagementType>", _PUNT
        )
        + _rec(
            "h",
            "RoadOrCarriagewayOrLaneManagement",
            "<ns2:roadOrCarriagewayOrLaneManagementType>weightRestrictionInOperation"
            "</ns2:roadOrCarriagewayOrLaneManagementType>",
            _PUNT,
        )
        + "</ns2:situation>"
        + _EIND
    ).encode()
    uit = frankrijk.lees(xml)
    assert [(m["id"], m["tekst"], m["niveau"], m["voorkeur"]) for m in uit] == [
        ("bf-a", "Rijstrook dicht · N24 Le Rheu – Vezin-le-Coquet", 1, True),
        ("bf-b", "Wegwerkzaamheden · N24 Le Rheu – Vezin-le-Coquet", 1, True),
        ("bf-b-t", "Wegwerkzaamheden · N24 Le Rheu – Vezin-le-Coquet", 1, True),  # beide richtingen
        ("bf-c", "Obstakel op de weg · N24 Porté-Puymorens", 2, False),
        ("bf-d", "Sneeuw op de weg · N24 Porté-Puymorens", 2, False),
    ]
    # Lijn van 'from' naar 'to': in de rijrichting.
    assert uit[0]["lijn"] == [(48.10221, -1.75279), (48.10497, -1.74772)]
    assert uit[2]["lijn"] == uit[1]["lijn"][::-1]
    assert uit[3]["lijn"] == [(42.54981, 1.83971)] and uit[3]["koers"] == 0
    assert uit[0]["weg"] == "N24" and uit[0]["begin"] < uit[0]["eind"]
    assert all(m["bron"] == "Bison Futé" for m in uit)


def test_in_frankrijk():
    for p in [(48.85, 2.35), (43.30, 5.40), (48.58, 7.75), (49.12, 6.18), (51.00, 2.40), (45.76, 4.83), (43.60, 1.44)]:
        assert frankrijk.in_frankrijk(*p), p  # Parijs, Marseille, Straatsburg, Metz, Duinkerken, Lyon, Toulouse
    for p in [(50.85, 4.35), (49.61, 6.13), (47.56, 7.59), (43.26, -2.93), (52.09, 5.12), (49.45, 8.0)]:
        assert not frankrijk.in_frankrijk(*p), p  # Brussel, Luxemburg, Bazel, Bilbao, Utrecht, Pfalz
    assert frankrijk._wegnummer("A0031") == "A31" and frankrijk._wegnummer(None) is None


def test_onleesbare_feed():
    assert frankrijk.lees(b"<html>Maintenance</html") == []
