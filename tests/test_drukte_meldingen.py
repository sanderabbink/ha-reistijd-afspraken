"""Drukte per stuk route en meldingen langs de route (zonder Home Assistant)."""

import gzip
from datetime import UTC, datetime

from bronnen import drukte, meldingen
from bronnen.tomtom import Route

PUNTEN = [(52.0, 5.0 + i * 0.01) for i in range(41)]  # ± 27 km naar het oosten


def _route(seconden_per_punt, wegnummers=None, secties=None):
    voortgang = [(i, round(sum(seconden_per_punt[:i]))) for i in range(len(PUNTEN))]
    return Route(20, 15, 27.4, ["A12"], PUNTEN, voortgang, secties or [], wegnummers or [(0, "A12")])


def test_snelheid_op_snelweg():
    # Punt 0-19 met 100 km/u, 20-39 met 35 km/u (± 685 m per stuk).
    tijden = [25] * 20 + [70] * 20
    lv = drukte.niveaus(_route(tijden))
    assert lv[5] == 0 and lv[30] == 2  # A-weg onder 45 km/u = druk
    assert drukte.stukken([0, 1, 1, 0, 3]) == [{"van": 1, "tot": 3, "niveau": 1}, {"van": 4, "tot": 4, "niveau": 3}]
    assert drukte.per_weg(_route(tijden), lv) == {"A12": 2}


def test_stad_telt_niet_maar_nacht_wel():
    tijden = [70] * 40  # langzaam, maar het is een stadsstraat
    r = _route(tijden, wegnummers=[(0, "Dorpsstraat")])
    assert max(drukte.niveaus(r)) == 0
    nacht = drukte.tijdcurve(_route([30] * 40))
    assert set(drukte.niveaus(r, nacht)[1:-1]) == {3}  # 2,3× zo lang als 's nachts
    andere_route = [(d * 1.5, t) for d, t in nacht]  # 's nachts andere (langere) route: niet vergelijken
    assert max(drukte.niveaus(r, andere_route)) == 0


def test_tomtom_secties():
    r = _route([25] * 40, secties=[{"van": 3, "tot": 6, "soort": "JAM", "niveau": 3, "vertraging": 300}])
    assert drukte.stukken(drukte.niveaus(r)) == [{"van": 3, "tot": 6, "niveau": 3}]


XML = b"""<?xml version="1.0"?>
<mc:messageContainer xmlns:sit="http://datex2.eu/schema/3/situation" xmlns:mc="http://datex2.eu/schema/3/messageContainer"
 xmlns:com="http://datex2.eu/schema/3/common" xmlns:loc="http://datex2.eu/schema/3/locationReferencing"
 xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"><mc:payload><sit:situation id="s1">
<sit:situationRecord xsi:type="sit:RoadOrCarriagewayOrLaneManagement" id="r1">
 <sit:validity><com:validityTimeSpecification><com:overallStartTime>2026-12-01T00:00:00Z</com:overallStartTime>
 <com:overallEndTime>2027-01-31T00:00:00Z</com:overallEndTime></com:validityTimeSpecification></sit:validity>
 <sit:impact><sit:numberOfLanesRestricted>1</sit:numberOfLanesRestricted><sit:numberOfOperationalLanes>1</sit:numberOfOperationalLanes></sit:impact>
 <sit:cause><sit:causeType>roadMaintenance</sit:causeType></sit:cause>
 <sit:roadOrCarriagewayOrLaneManagementType>laneClosures</sit:roadOrCarriagewayOrLaneManagementType>
 <sit:locationReference><loc:gmlLineString><loc:posList>52.0 5.1 52.0 5.12 52.0 5.15</loc:posList></loc:gmlLineString></sit:locationReference>
</sit:situationRecord>
<sit:situationRecord xsi:type="sit:Accident" id="r2">
 <sit:validity><com:validityTimeSpecification><com:overallStartTime>2026-12-14T10:00:00Z</com:overallStartTime></com:validityTimeSpecification></sit:validity>
 <sit:locationReference><loc:pointByCoordinates><loc:bearing>270</loc:bearing><loc:pointCoordinates>
 <loc:latitude>52.0</loc:latitude><loc:longitude>5.3</loc:longitude></loc:pointCoordinates></loc:pointByCoordinates></sit:locationReference>
</sit:situationRecord></sit:situation></mc:payload></mc:messageContainer>"""


def test_ndw_meldingen_lezen_en_op_route():
    lijst = meldingen.lees_situaties(gzip.decompress(gzip.compress(XML)), "melvin")
    assert [m["tekst"] for m in lijst] == ["Rijstrook dicht, wegwerkzaamheden", "Ongeval"]
    assert lijst[0]["bron"] == "Melvin" and lijst[0]["werk"] and lijst[1]["koers"] == 270.0
    vertrek = datetime(2026, 12, 14, 11, 0, tzinfo=UTC).timestamp()  # een uur na het ongeval
    op = meldingen.op_route(lijst, PUNTEN, vertrek, vertrek + 1800, vertrek - 600, lambda k: "A12")
    # Het ongeval rijdt naar het westen (270°), de route gaat naar het oosten: niet tonen.
    assert [(m["tekst"], m["van"], m["tot"], m["weg"]) for m in op] == [
        ("Rijstrook dicht, wegwerkzaamheden", 9, 14, "A12")
    ]
    terug = list(reversed(PUNTEN))
    assert [m["tekst"] for m in meldingen.op_route(lijst, terug, vertrek, vertrek + 1800, vertrek - 600)] == ["Ongeval"]
    # Na afloop van de werkzaamheden: niets.
    later = datetime(2027, 2, 1, tzinfo=UTC).timestamp()
    assert meldingen.op_route(lijst[:1], PUNTEN, later, later + 1800, later) == []


def test_tomtom_meldingen():
    data = {
        "incidents": [
            {
                "geometry": {"type": "LineString", "coordinates": [[5.2, 52.0], [5.25, 52.0]]},
                "properties": {
                    "iconCategory": 9,
                    "magnitudeOfDelay": 2,
                    "delay": 420,
                    "roadNumbers": ["A12"],
                    "events": [{"description": "Wegwerkzaamheden"}],
                },
            }
        ]
    }
    (m,) = meldingen.lees_tomtom(data)
    assert m["werk"] and m["niveau"] == 2 and m["vertraging"] == 7 and m["lijn"][0] == (52.0, 5.2)
    assert meldingen.vak_rond(PUNTEN) is not None
    assert meldingen.vak_rond([(50.0, 3.0), (53.5, 7.2)]) is None  # heel NL: te groot voor één vraag


class _Antwoord:
    def __init__(self, status):
        self.status = status

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


class _Sessie:
    def __init__(self, status):
        self.status = status

    def get(self, *a, **k):
        return _Antwoord(self.status)


async def test_tomtom_zonder_traffic_api_waarschuwt_een_keer(caplog):
    meldingen._GEEN_TRAFFIC_GEMELD = False
    vak = (5.0, 52.0, 5.4, 52.2)
    assert await meldingen.haal_tomtom(_Sessie(403), "geheim", vak) == []
    assert await meldingen.haal_tomtom(_Sessie(403), "geheim", vak) == []
    berichten = [r.getMessage() for r in caplog.records if "Traffic API" in r.getMessage()]
    assert len(berichten) == 1 and "geheim" not in berichten[0]
